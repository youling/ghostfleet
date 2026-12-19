#!/usr/bin/env bash
set -euo pipefail

usage() {
  echo 'Usage: runner2.sh render CHART_DIR GITHUB_SCOPE SECRET_REF' >&2
  echo '       runner2.sh install CHART_DIR GITHUB_SCOPE SECRET_REF KUBE_CONTEXT RUNNER_EGRESS CONTROL_EGRESS' >&2
  echo '       runner2.sh render-ha CHART_DIR PLAN_JSON SITE' >&2
  echo '       runner2.sh install-ha CHART_DIR PLAN_JSON SITE KUBE_CONTEXT RUNNER_EGRESS CONTROL_EGRESS' >&2
  echo 'Set RUNNER_GROUP to the approved GitHub Runner Group for organization scope.' >&2
  exit 2
}

case "${1-}:$#" in
  render:4|install:7|render-ha:4|install-ha:7) ;;
  *) usage ;;
esac

mode=$1
charts=$(cd -- "$2" && pwd)

package=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
(cd -- "$charts" && sha256sum --strict --check "$package/charts.sha256") >&2
controller_chart="$charts/gha-runner-scale-set-controller-0.15.1.tgz"
scale_set_chart="$charts/gha-runner-scale-set-0.15.1.tgz"
control=ghostfleet-runner-system
runners=ghostfleet-runners
pool=ghostfleet-trusted-ci
github_origin=https://github.com
controller_values=(-n "$control" -f "$package/controller.yaml")
scale_set_values=(-n "$runners" -f "$package/scale-set.yaml" -f "$package/pool-static.yaml")
kube_args=()
if [[ $mode == *-ha ]]; then
  pool=$4
  # Verify the local destination without contacting any other cluster.
  plan_args=()
  if [[ $mode == install-ha ]]; then
    [[ -n $5 ]] || usage
    # A Helm-only API, identity or TLS override would bypass the kubectl check.
    if [[ -n ${!HELM_KUBE*} ]]; then
      echo 'Remove HELM_KUBE* overrides before installing an independent pool' >&2
      exit 2
    fi
    umask 077
    scratch=$(mktemp -d)
    trap 'rm -f -- "$scratch/config"; rmdir -- "$scratch"' EXIT
    kubectl --context "$5" config view --raw --minify --flatten > "$scratch/config"
    [[ -s $scratch/config ]] || exit 2
    kube_args=(--kubeconfig "$scratch/config")
    export KUBECONFIG="$scratch/config"
    uid=$(kubectl "${kube_args[@]}" --context "$5" get namespace kube-system -o jsonpath='{.metadata.uid}')
    plan_args+=(--cluster-uid "$uid")
  fi
  options=$(python3 -B "$package/ha_pool.py" "${plan_args[@]}" -- "$3" "$pool")
  mapfile -t settings <<< "$options"
  secret_ref=${settings[0]}
  for option in "${settings[@]:1}"; do
    scale_set_values+=(--set-json "$option")
  done
  mode=${mode%-ha}
  helm template "$pool" "$scale_set_chart" "${scale_set_values[@]}" |
    python3 -B "$package/verify_pool.py" "${settings[@]:1}"
else
  scope=$3
  secret_ref=$4
  [[ $scope =~ ^[A-Za-z0-9-]+(/[A-Za-z0-9_.-]+)?$ ]] || usage
  [[ $secret_ref =~ ^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$ ]] || usage
  scale_set_values+=(--set-string "githubConfigUrl=$github_origin/$scope" --set-string "githubConfigSecret=$secret_ref")
  if [[ $scope != */* ]]; then
    group=${RUNNER_GROUP-}
    group_pattern='^[A-Za-z0-9_-]+( [A-Za-z0-9_-]+)*$'
    [[ $group =~ $group_pattern ]] || usage
    scale_set_values+=(--set-string "runnerGroup=$group")
  fi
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
runner_egress=$6
control_egress=$7
for policy in "$runner_egress" "$control_egress"; do
  [[ $policy =~ ^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$ && $policy != ghostfleet-runner-default-deny ]] || usage
done
[[ -n $context ]] || usage

# The cluster owner prepares namespaces, the Secret reference and both egress policies.
kubectl "${kube_args[@]}" --context "$context" -n "$runners" get networkpolicy "$runner_egress" -o name
kubectl "${kube_args[@]}" --context "$context" -n "$control" get networkpolicy "$control_egress" -o name
kubectl "${kube_args[@]}" --context "$context" -n "$runners" get secret "$secret_ref" -o name
kubectl "${kube_args[@]}" --context "$context" apply -f "$package/isolation.yaml"
helm "${kube_args[@]}" --kube-context "$context" upgrade --install "$control" "$controller_chart" \
  "${controller_values[@]}" --wait --timeout 3m
helm "${kube_args[@]}" --kube-context "$context" upgrade --install "$pool" "$scale_set_chart" \
  "${scale_set_values[@]}" --wait --timeout 3m
