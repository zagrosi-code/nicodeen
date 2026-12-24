"""Check the current nicodeen commit before a stable release and again before npm."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = "zagrosi-code/nicodeen"


def run(*args):
    return subprocess.check_output(args, cwd=ROOT, text=True, timeout=60).strip()


def api(path):
    return json.loads(run("gh", "api", f"repos/{REPOSITORY}{path}"))


def validated(sha, read=api):
    """Use the latest push run and its own final job, never an earlier green attempt."""
    path = f"/actions/workflows/validate.yml/runs?event=push&branch=main&head_sha={sha}&per_page=100"
    runs = read(path)["workflow_runs"]
    latest = max(runs, key=lambda entry: entry["id"], default={})
    expected = dict(path=".github/workflows/validate.yml", head_branch="main", head_sha=sha,
                    event="push", status="completed", conclusion="success")
    if any(latest.get(key) != value for key, value in expected.items()):
        raise ValueError(f"Need a successful validate.yml push on main at {sha}. Latest run: {latest.get('id', 'none')}.")
    jobs = read(f"/actions/runs/{latest['id']}/attempts/{latest['run_attempt']}/jobs?per_page=100")["jobs"]
    final = [job for job in jobs if job["name"] == "validate"]
    if len(final) != 1 or final[0]["status"] != "completed" or final[0]["conclusion"] != "success":
        raise ValueError(f"Missing successful validate job for {sha} on attempt {latest['run_attempt']}.")
    return latest


def verify(tag, sha, published, read=api):
    ref = f"refs/tags/{tag}" if published else "main"
    if read(f"/commits/{ref}")["sha"] != sha:
        raise ValueError(f"{ref} does not point to the checked-out commit {sha}.")
    return validated(sha, read)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--verify-tag", metavar="TAG", help="check a published tag before npm")
    mode.add_argument("--create", action="store_true", help="create the tag and GitHub release after verification")
    parser.add_argument("--notes-file", metavar="FILE", help="the release's text; without it GitHub lists the merged pull requests")
    args = parser.parse_args()
    version = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))["version"]
    tag = f"v{version}"
    if not re.fullmatch(r"v\d+\.\d+\.\d+", tag) or args.verify_tag not in (None, tag):
        raise ValueError(f"Expected stable release {tag}.")
    notes = ["--generate-notes"]
    if args.notes_file:  # Looked up before there is a tag.
        notes = ["--notes-file", str(Path(args.notes_file).resolve(strict=True))]
    sha = run("git", "rev-parse", "HEAD")
    if run("git", "status", "--porcelain", "--untracked-files=no"):
        raise ValueError("Commit tracked changes before checking a release.")
    evidence = verify(tag, sha, args.verify_tag is not None)
    print(f"{tag} at {sha} passed {evidence['html_url']} (attempt {evidence['run_attempt']}).")
    if args.create:
        # A previous attempt may have created just the tag. Never move it, even on retry.
        ref = f"refs/tags/{tag}"
        matches = api(f"/git/matching-refs/tags/{tag}")
        if not any(item["ref"] == ref for item in matches):
            run("gh", "api", f"repos/{REPOSITORY}/git/refs", "-f", f"ref={ref}", "-f", f"sha={sha}")
        verify(tag, sha, True)
        print(run("gh", "release", "create", tag, "--verify-tag", "--repo", REPOSITORY, "--title", f"nicodeen {version}", *notes))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"Cannot verify release. {exc}")
