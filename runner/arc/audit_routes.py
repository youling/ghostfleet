"""Read-only routing inventory. Python 3.10+, PyYAML and authenticated gh."""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
import json
import re
import subprocess
import sys
from urllib.parse import quote


def api(path, pages=False):
    args = ["gh", "api", "--method", "GET"]
    if pages:
        args += ["--paginate", "--slurp"]
    result = subprocess.run(args + [path], stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, check=True, timeout=90)
    data = json.loads(result.stdout)
    return [r for page in data for r in page] if pages else data


def classify(raw, expected):
    import yaml
    doc = yaml.safe_load(raw)
    jobs = doc["jobs"]
    if not isinstance(jobs, dict) or not jobs:
        raise ValueError("jobs")
    result = {}
    for name, job in jobs.items():
        label = job.get("runs-on")
        if "uses" in job:
            status = "reusable"
        elif label == expected:
            status = "own"
        elif isinstance(label, str) and re.fullmatch(
                r"(?:ubuntu|windows|macos)-[a-zA-Z0-9.\-]+", label):
            status = "hosted"
        else:
            status = "review"
        result[str(name)] = status
    return result


def tree(path, sha):
    obj = api(path + "/git/trees/" + sha)
    if obj.get("truncated", True):
        raise ValueError("partial tree")
    return {x["path"]: x for x in obj["tree"]}


def inventory(repo, pool):
    path = "repos/" + repo["full_name"]
    branch = quote(repo["default_branch"], safe="")
    commit = api(path + "/commits/" + branch)
    sha = commit["commit"]["tree"]["sha"]
    out = dict(repo=repo["full_name"], id=repo["id"], sha=commit["sha"], workflows={})
    for part in (".github", "workflows"):
        entry = tree(path, sha).get(part)
        if entry is None:
            return out
        if entry["type"] != "tree":
            raise ValueError("unexpected directory")
        sha = entry["sha"]
    for name, entry in tree(path, sha).items():
        if not name.lower().endswith((".yaml", ".yml")):
            continue
        if entry["mode"] not in ("100644", "100755") or entry["size"] > 1_000_000:
            raise ValueError("unsupported workflow")
        blob = api(path + "/git/blobs/" + entry["sha"])
        if blob["encoding"] != "base64" or blob["sha"] != entry["sha"]:
            raise ValueError("invalid blob")
        raw = base64.b64decode(blob["content"])
        out["workflows"][name] = classify(raw, pool)
    return out


def read_one(pair):
    repo, pool = pair
    try:
        return inventory(repo, pool)
    except Exception as exc:
        # Never print workflow contents, YAML excerpts or authenticated requests.
        return dict(repo=repo["full_name"], error=type(exc).__name__)


def inspect_scope(owner, personal, pool):
    if not re.fullmatch(r"[a-zA-Z0-9-]+", owner):
        raise ValueError("owner")
    if personal:
        if api("user")["login"].casefold() != owner.casefold():
            raise ValueError("different account")
        url = "user/repos?affiliation=owner&visibility=private&per_page=100"
    else:
        url = f"orgs/{owner}/repos?type=all&per_page=100"
    rows = []
    for r in api(url, pages=True):
        if r["owner"]["login"].casefold() != owner.casefold():
            raise ValueError("owner mismatch")
        if r["visibility"] in ("private", "internal"):
            rows.append((r, pool.replace("{id}", str(r["id"]))))
    if not rows:
        raise ValueError("no visible private repositories")
    with ThreadPoolExecutor(max_workers=4) as executor:
        return sorted(executor.map(read_one, rows), key=lambda r: r["repo"])


def status(rows):
    if not rows or any("error" in r for r in rows):
        return 2
    return int(any(v != "own" for r in rows for jobs in r["workflows"].values()
                   for v in jobs.values()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("owner")
    parser.add_argument("pool", help="Expected scale set name, optional {id} for repository ID")
    parser.add_argument("--personal", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_.-]+(?:\{id\})?", args.pool):
        parser.error("invalid scale set name")
    try:
        rows = inspect_scope(args.owner, args.personal, args.pool)
    except Exception as exc:
        print("Inventory incomplete:", type(exc).__name__, file=sys.stderr)
        return 2
    print(json.dumps(rows, indent=2))
    return status(rows)


if __name__ == "__main__":
    sys.exit(main())
