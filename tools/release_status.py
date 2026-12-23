"""One read-only checklist for a stable release, its discovery paths and installed copies."""
import argparse
import base64
from functools import lru_cache
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.request import urlopen

from release_gate import ROOT, api, run, validated

sys.path.insert(0, str(ROOT / "scripts/forge"))
from stable_update import common

SURFACES = ("main", "github", "npm", "codex_market", "claude_market", "docs7", "context7", "codex", "claude")
DOCS = "https://zagrosi-code-nicodeen.docs7.io/workflow"


def collect(checks):
    """A partial outage must leave every other observation visible."""
    results = {}
    for name in SURFACES:
        try:
            proof = checks[name]()
            results[name] = {"state": "verified" if proof else "pending", "evidence": proof}
        except (OSError, ValueError, KeyError, AttributeError, TypeError, subprocess.SubprocessError) as exc:
            results[name] = {"state": "unavailable", "error": str(exc)}
    missing = [name for name in SURFACES if results[name]["state"] != "verified"]
    return {"complete": not missing, "checks": results, "next": missing}


def _text(url):
    with urlopen(url, timeout=20) as response:
        return response.read(2 << 20).decode()


def _mentions(text, version):
    return re.search(r"nicodeen release " + re.escape(version) + r"(?![\w.+-])", text) is not None


def indexed(path, version):
    if not path:
        return None
    item = json.loads(path.read_text(encoding="utf-8"))
    source = item["source"]
    if (item["library"] == "/zagrosi-code/nicodeen" and _mentions(item["text"], version)
            and re.fullmatch(r"https://github.com/zagrosi-code/nicodeen/blob/(?:main|[a-f0-9]{40})/docs7/workflow\.mdx", source)):
        return {"source": source, "method": "operator-supplied Context7 excerpt"}
    return None


def market(host, version, read):
    listing = ".agents/plugins/marketplace.json" if host == "codex" else ".claude-plugin/marketplace.json"
    document = read(listing)
    expected = {"source": "local", "path": "./"} if host == "codex" else "./"
    if document.get("name") == "zagrosi" and any(entry.get("name") == "nicodeen" and entry.get("source") == expected
                                                for entry in document["plugins"]):
        manifest = read(f".{host}-plugin/plugin.json")
        if manifest["name"] == "nicodeen" and manifest["version"] == version:
            return {"listing": listing, "version": version}
    return None


def inspect(args):
    version = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))["version"]
    tag = f"v{version}"
    sha = run("git", "rev-parse", "HEAD")

    def github():
        release = api(f"/releases/tags/{tag}")
        if (release["tag_name"] == tag and release["published_at"] and not release["draft"] and not release["prerelease"]
                and api(f"/commits/refs/tags/{tag}")["sha"] == sha):
            return release["html_url"]

    def npm():
        data = json.loads(_text("https://registry.npmjs.org/nicodeen/latest"))
        if data["name"] == "nicodeen" and data["version"] == version and data["dist"]["integrity"]:
            return {"version": version, "integrity": data["dist"]["integrity"]}

    @lru_cache(maxsize=1)
    def main():
        return api("/commits/main")["sha"]

    def current_main():
        if main() != sha:
            return None
        return validated(sha)["html_url"]

    def read(path):
        result = api(f"/contents/{path}?ref={main()}")
        return json.loads(base64.b64decode(result["content"]))

    @lru_cache(maxsize=1)
    def package():
        versions, hashes = common.release_files(sha, ROOT)
        if versions != {version}:
            raise ValueError("Release manifests disagree with package.json.")
        return common.Release(tag, version, sha, hashes)

    def installed(path):
        if path is not None:
            common.verify_package(path, package())
            return {"files": len(package().hashes), "commit": sha, "method": "installation bytes"}

    report = collect({
        "main": current_main,
        "github": github,
        "npm": npm,
        "codex_market": lambda: market("codex", version, read),
        "claude_market": lambda: market("claude", version, read),
        "docs7": lambda: DOCS if _mentions(_text(DOCS), version) else None,
        "context7": lambda: indexed(args.context7, version),
        "codex": lambda: installed(args.codex_root),
        "claude": lambda: installed(args.claude_root),
    })
    return {"tag": tag, "commit": sha, **report}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context7", type=Path, help="Saved Context7 snippet with library, text and source.")
    for host in ("codex", "claude"):
        parser.add_argument(f"--{host}-root", type=Path, help="Root of the installed plugin reported by this host.")
    report = inspect(parser.parse_args())
    print(json.dumps(report, indent=2))
    sys.exit(0 if report["complete"] else 1)
