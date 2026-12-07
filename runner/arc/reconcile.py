"""Read the result of an exact GitHub Actions job without changing provider state."""

import argparse
import json
import re
import subprocess
import sys

TERMINAL = {"success", "failure", "cancelled", "timed_out", "skipped", "neutral",
            "action_required", "stale", "startup_failure"}


def github(path):
    result = subprocess.run(["gh", "api", "--hostname", "github.com", "--method", "GET", path],
                            encoding="utf-8", capture_output=True, check=True, timeout=30)
    return json.loads(result.stdout)


def reconcile(args):
    endpoint = f"repos/{args.repo}/actions/runs/{args.run_id}/attempts/{args.attempt}"
    run = github(endpoint)
    if (run["id"] != args.run_id or run["run_attempt"] != args.attempt
            or run["head_sha"] != args.head_sha or run["path"] != args.workflow
            or run["event"] != "workflow_dispatch"
            or run["repository"]["full_name"] != args.repo
            or run["head_repository"]["full_name"] != args.repo):
        return {"state": "HOLD", "reason": "run_identity_mismatch"}

    result = github(f"{endpoint}/jobs?per_page=100")
    jobs = [job for job in result["jobs"] if job["id"] == args.job_id]
    if len(jobs) != 1 or result["total_count"] != len(result["jobs"]):
        return {"state": "HOLD", "reason": "job_missing_or_incomplete_read"}
    job, = jobs
    if job["run_id"] != args.run_id or job["head_sha"] != args.head_sha:
        return {"state": "HOLD", "reason": "job_identity_mismatch"}

    runner_id = job["runner_id"]
    facts = {"provider_status": job["status"], "conclusion": job["conclusion"],
             "runner_id": runner_id, "runner_name": job["runner_name"]}
    if args.assigned_runner_id is not None and runner_id != args.assigned_runner_id:
        return {**facts, "state": "HOLD", "reason": "assignment_changed"}
    if job["status"] == "completed" and job["conclusion"] in TERMINAL:
        return {**facts, "state": "PROVIDER_TERMINAL"}
    if job["status"] == "queued" and runner_id in (None, 0):
        return {**facts, "state": "PROVIDER_QUEUED"}
    return {**facts, "state": "HOLD", "reason": "job_effect_pending_or_unknown"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", help="exact approved owner/repository")
    parser.add_argument("workflow", help="exact .github/workflows path")
    parser.add_argument("head_sha")
    parser.add_argument("run_id", type=int)
    parser.add_argument("attempt", type=int)
    parser.add_argument("job_id", type=int)
    parser.add_argument("--assigned-runner-id", type=int, help="previously observed runner identity")
    args = parser.parse_args()
    if (not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", args.repo)
            or not re.fullmatch(r"\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml", args.workflow)
            or not re.fullmatch(r"[a-f0-9]{40}", args.head_sha)
            or min(args.run_id, args.attempt, args.job_id) <= 0
            or (args.assigned_runner_id is not None and args.assigned_runner_id <= 0)):
        parser.error("use the exact approved repository, workflow path, SHA and positive IDs")
    try:
        result = reconcile(args)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        result = {"state": "HOLD", "reason": "provider_read_unavailable"}

    result.update(repo=args.repo, workflow=args.workflow, head_sha=args.head_sha,
                  run_id=args.run_id, run_attempt=args.attempt, job_id=args.job_id)
    print(json.dumps(result, sort_keys=True))
    return 2 if result["state"] == "HOLD" else 0


if __name__ == "__main__":
    sys.exit(main())
