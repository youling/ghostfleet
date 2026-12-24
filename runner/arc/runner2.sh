#!/usr/bin/env bash
set -euo pipefail

usage() {
  echo 'Usage: runner2.sh render CHART_DIR GITHUB_SCOPE SECRET_REF' >&2
  echo '       runner2.sh install CHART_DIR GITHUB_SCOPE SECRET_REF KUBE_CONTEXT' >&2
  echo 'Set RUNNER_GROUP to the approved GitHub Runner Group for organization scope.' >&2
  exit 2
}

case "${1-}:$#" in
  render:4|install:5) ;;
  *) usage ;;
esac

mode=$1
charts=$(cd -- "$2" && pwd)
scope=$3
secret_ref=$4
[[ $scope =~ ^[A-Za-z0-9-]+(/[A-Za-z0-9_.-]+)?$ ]] || usage
[[ $secret_ref =~ ^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$ ]] || usage

package=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
(cd -- "$charts" && sha256sum --strict --check "$package/charts.sha256") >&2
controller_chart="$charts/gha-runner-scale-set-controller-0.15.1.tgz"
scale_set_chart="$charts/gha-runner-scale-set-0.15.1.tgz"
control=ghostfleet-runner-system
runners=ghostfleet-runners
pool=ghostfleet-trusted-ci
github_origin=https://github.com
controller_values=(-n "$control" -f "$package/controller.yaml")
scale_set_values=(-n "$runners" -f "$package/scale-set.yaml" -f "$package/pool-static.yaml"
  --set-string "githubConfigUrl=$github_origin/$scope" --set-string "githubConfigSecret=$secret_ref")
if [[ $scope != */* ]]; then
  group=${RUNNER_GROUP-}
  group_pattern='^[A-Za-z0-9_-]+( [A-Za-z0-9_-]+)*$'
  [[ $group =~ $group_pattern ]] || usage
  scale_set_values+=(--set-string "runnerGroup=$group")
fi

if [[ $mode == render ]]; then
  cat "$package/isolation.yaml"
  printf '\n---\n'
  helm template "$control" "$controller_chart" "${controller_values[@]}" --include-crds
  printf '\n---\n'
  helm template "$pool" "$scale_set_chart" "${scale_set_values[@]}"
  exit
fi

context=$5
[[ -n $context ]] || usage

# The site owns connectivity. Keep access bound to the approved Secret.
kubectl --context "$context" -n "$runners" get secret "$secret_ref" -o name
kubectl --context "$context" apply -f "$package/isolation.yaml"
helm --kube-context "$context" upgrade --install "$control" "$controller_chart" \
  "${controller_values[@]}" --wait --timeout 3m
helm --kube-context "$context" upgrade --install "$pool" "$scale_set_chart" \
  "${scale_set_values[@]}" --wait --timeout 3m
