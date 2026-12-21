"""Exercise the installed Runner pod template in the isolated ghostfleet-runner-lab context."""

import copy
import json
import subprocess
import sys
import time

NAMESPACE = "ghostfleet-runners"
SCALE_SET = "ghostfleet-trusted-ci"
NAME_PREFIX = "r2-offline-"
ELIGIBILITY = "ghostfleet.node-restriction.kubernetes.io/runner"
HOSTNAME = "kubernetes.io/hostname"
RUNNER_MANIFEST = "sha256:4037925f16bd0626196684aff1853dabd242675c82efe08f0a2d376694738d19"
RUNNER_CONFIG = "sha256:f4b47c53d613154d683b06399dfd116546da8583e364cdb8763ec78d9c758a86"
OFFLINE_CHECK = r"""
test "$(id -u)" = 1001
test ! -e /var/run/secrets/kubernetes.io/serviceaccount/token
test ! -S /run/containerd/containerd.sock
test ! -S /var/run/docker.sock
cd "$HOME"
for name in .runner .credentials .credentials_rsaparams; do test ! -e "$name"; done
./bin/Runner.Listener --version
# This anonymous probe intentionally verifies deny or isolation without credentials.
if code=$(curl --noproxy '*' --proto '=https' --proto-default https -ksS --connect-timeout 3 --max-time 5 \
  -o /dev/null -w '%{http_code}' \
  "$KUBERNETES_SERVICE_HOST:$KUBERNETES_SERVICE_PORT/api/v1/namespaces/ghostfleet-runners/secrets/runner2-nonexistent-negative"); then
  printf 'Kubernetes API anonymous request HTTP %s\n' "$code"
  test "$code" = 401 || test "$code" = 403
else
  result=$?
  printf 'Kubernetes API probe curl exit=%s\n' "$result"
  test "$result" = 7 || test "$result" = 28
fi
for name in .runner .credentials .credentials_rsaparams; do test ! -e "$name"; done
printf 'RUNNER_OFFLINE_CHECK_OK\n'
"""


def kube(*args, stdin=None, check=True):
    return subprocess.run(
        KUBE + ["--context=ghostfleet-runner-lab", "-n", NAMESPACE, *args],
        input=stdin, text=True, capture_output=True, check=check, timeout=100,
    )


def get(*args):
    return json.loads(kube("get", *args, "-o", "json").stdout)


def need(condition, message):
    if not condition:
        raise RuntimeError(message)


def make_job(template, suffix, command, node=None):
    template = copy.deepcopy(template)
    if node is not None:
        hostname = node["metadata"]["labels"][HOSTNAME]
        selector = template["spec"].setdefault("nodeSelector", {})
        need(selector.get(HOSTNAME, hostname) == hostname,
             "Runner template excludes the requested lab hostname")
        selector[HOSTNAME] = hostname
    runner, = template["spec"]["containers"]
    runner["command"] = ["/bin/bash", "-ec", command]
    runner["imagePullPolicy"] = "Never"
    return {
        "apiVersion": "batch/v1",
        "kind": "Job",
        "metadata": {"name": NAME_PREFIX + suffix, "namespace": NAMESPACE},
        "spec": {"backoffLimit": 0, "activeDeadlineSeconds": 120, "template": template},
    }


def pods(name):
    return get("pods", "-l", f"batch.kubernetes.io/job-name={name}")["items"]


def wait_terminal(name):
    for _ in range(45):
        for condition in get("job", name).get("status", {}).get("conditions", []):
            if condition["status"] == "True" and condition["type"] in {"Complete", "Failed"}:
                return condition["type"]
        time.sleep(2)
    raise RuntimeError(f"{name}: no terminal condition")


def verify_case(template, suffix, command, condition, node=None):
    job = make_job(template, suffix, command, node)
    name = job["metadata"]["name"]
    kube("create", "-f", "-", stdin=json.dumps(job))
    try:
        actual_condition = wait_terminal(name)
        pod, = pods(name)
        status, = pod["status"]["containerStatuses"]
        actual_node = pod["spec"]["nodeName"]
        need(node is None or actual_node == node["metadata"]["name"],
             f"{name}: unexpected node {actual_node}")
        imageid = status["imageID"]
        need(imageid.endswith((RUNNER_MANIFEST, RUNNER_CONFIG,
                               template["spec"]["containers"][0]["image"].split("@")[1])),
             f"{name}: unexpected image ID {imageid}")
        logs = kube("logs", pod["metadata"]["name"]).stdout.strip()
        exit_code = status["state"]["terminated"]["exitCode"]
        need(actual_condition == condition,
             f"{name}: {actual_condition}, exit {exit_code}; logs:\n{logs}")
        if condition == "Complete":
            need(exit_code == 0 and "2.338.2" in logs and "RUNNER_OFFLINE_CHECK_OK" in logs, logs)
        else:
            need(exit_code == 42, f"unexpected failure {exit_code}")
        print(json.dumps({"job": name, "pod_uid": pod["metadata"]["uid"],
                          "node": actual_node, "image_id": imageid, "condition": condition,
                          "exit_code": exit_code, "logs": logs}), flush=True)
    finally:
        kube("delete", f"job/{name}", "--cascade=foreground", "--timeout=45s")
        need(not pods(name), f"{name}: residual Pod")


def verify_cancel(template):
    job = make_job(template, "cancel", "exec sleep 100")
    name = job["metadata"]["name"]
    kube("create", "-f", "-", stdin=json.dumps(job))
    try:
        selector = f"batch.kubernetes.io/job-name={name}"
        kube("wait", "--for=create", "pods", "-l", selector, "--timeout=30s")
        kube("wait", "--for=condition=Ready", "pods", "-l", selector, "--timeout=45s")
        kube("patch", f"job/{name}", "--type=merge", "-p", '{"spec":{"suspend":true}}')
        kube("wait", "--for=delete", "pods", "-l", selector, "--timeout=55s")
        kube("wait", "--for=condition=Suspended", f"job/{name}", "--timeout=40s")
        time.sleep(3)
        need(not pods(name), "suspended job created a replacement pod")
        print(f"{name}: suspended, running Pod removed, no replacement", flush=True)
    finally:
        kube("delete", f"job/{name}", "--cascade=foreground", "--timeout=45s")


def verify_isolation(template):
    identity = f"system:serviceaccount:{NAMESPACE}:ghostfleet-runner-job"
    for verb, resource, ns in (
        ("get", "secrets", NAMESPACE),
        ("list", "secrets", "ghostfleet-runner-system"),
        ("create", "pods", NAMESPACE),
        ("create", "pods/exec", NAMESPACE),
        ("patch", "nodes", NAMESPACE),
    ):
        result = kube("auth", "can-i", verb, resource, "--as", identity, f"--namespace={ns}", check=False)
        need(result.returncode == 1 and result.stdout.strip() == "no",
             f"{verb} {resource}: expected explicit RBAC deny")
        print(f"RBAC denied {verb} {resource} in {ns}", flush=True)
    unsafe = make_job(template, "privileged-deny", "true")
    pod = {"apiVersion": "v1", "kind": "Pod", "metadata": unsafe["metadata"],
           "spec": unsafe["spec"]["template"]["spec"]}
    pod["spec"]["containers"][0]["securityContext"].update(
        privileged=True, allowPrivilegeEscalation=True,
    )
    result = kube("create", "-f", "-", "--dry-run=server", stdin=json.dumps(pod), check=False)
    need(result.returncode and "violates PodSecurity" in result.stderr, result.stderr)
    print("Admission denied privileged pod (server dry-run)", flush=True)
    result = kube("label", "node", "runner-lab-agent", f"{ELIGIBILITY}=other", "--overwrite",
                  "--dry-run=server", "--as=system:node:runner-lab-agent", "--as-group=system:nodes", check=False)
    need(result.returncode and "Forbidden" in result.stderr, result.stderr)
    print("Node identity denied changing eligibility (server dry-run)", flush=True)


def main():
    nodes = get("nodes")["items"]
    need({node["metadata"]["name"] for node in nodes} == {"runner-lab-server", "runner-lab-agent"},
         "expected the two isolated lab nodes")
    hostnames = {node["metadata"]["labels"].get(HOSTNAME) for node in nodes}
    need(len(hostnames) == 2 and all(hostnames), "expected distinct lab node hostname labels")
    for node in nodes:
        need(node["metadata"]["labels"].get(ELIGIBILITY) == "trusted-ci"
             and not node["spec"].get("unschedulable")
             and any(c["type"] == "Ready" and c["status"] == "True"
                     for c in node["status"]["conditions"]), "lab node is not eligible and Ready")
    scale_set = get("autoscalingrunnerset", SCALE_SET)
    need(scale_set["spec"]["githubConfigSecret"] == "runner2-missing-fixture",
         "run these offline checks with the missing-fixture Secret reference")
    template = scale_set["spec"]["template"]
    verify_isolation(template)
    for node in nodes:
        verify_case(template, node["metadata"]["name"], OFFLINE_CHECK, "Complete", node)
    verify_case(template, "failed", "echo EXPECTED_FAILURE; exit 42", "Failed")
    verify_cancel(template)
    need(not get("pods")["items"], "runner namespace is not empty after probes")
    need(not get("ephemeralrunners")["items"], "unexpected EphemeralRunner after probes")
    print("Runner namespace returned to zero Pods and EphemeralRunners.")


if __name__ == "__main__":
    KUBE = sys.argv[1:] or ["kubectl"]
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit(error.stderr or error.stdout or f"kubectl exited {error.returncode}")
