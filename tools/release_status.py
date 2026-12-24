"""Say how far a stable release has come: main, GitHub, npm, both marketplaces, the guides, Context7 and your installations."""
import argparse
import base64
from functools import lru_cache
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.request import Request, urlopen

from release_gate import ROOT, api, run, validated

sys.path.insert(0, str(ROOT / "scripts/forge"))
from stable_update import common

SURFACES = ("main", "github", "npm", "codex_market", "claude_market", "docs7", "context7", "codex", "claude")
DOCS = "https://zagrosi-code-nicodeen.docs7.io/"
GUIDE = """\
Run it in a checkout of the commit you release, as often as you like: it only reads. Run tools/release_gate.py first.
Once the owner agrees, run that again with --create: it makes the tag and the GitHub release, which starts npm.

  main           this commit is the tip of main, and its last push passed validation
  github         the tag leads to this commit, and its release is published and stable
  npm            the latest version is this one
  codex_market   the listing on main leads to the plugin, whose manifest has this version. The copy of the listing that a
  claude_market  host keeps can be older
  docs7          the first page of the guides names this release
  context7       your excerpt names it. Ask Context7 for "nicodeen release" in /zagrosi-code/nicodeen and save library, text
                 and source, the link to docs7/index.mdx, as a JSON file. Nothing proves where a file like that comes from
  codex, claude  the packaged files in the folder you name are those of this commit. Name the version's own folder, not the
                 cache above it. To see what a session loaded, restart the host and ask it

Each is verified, pending (not there yet, or you gave nothing to look at) or unavailable: a look failed or found something
wrong, and the error says what. The exit code is 1 until all are verified, and "next" lists the rest. Repeat only the step
that failed: a guide that is late is no reason to publish on npm again."""


def collect(checks):
    """A partial outage must leave every other observation visible."""
    results = {}
    for name in SURFACES:
        try:
            proof = checks[name]()
            results[name] = {"state": "verified" if proof else "pending", "evidence": proof}
        except (OSError, ValueError, KeyError, AttributeError, TypeError, subprocess.SubprocessError) as exc:
            said = getattr(exc, "output", None) or ""  # gh prints there what GitHub answered.
            results[name] = {"state": "unavailable", "error": f"{exc} {said}".strip()}
    missing = [name for name in SURFACES if results[name]["state"] != "verified"]
    return {"complete": not missing, "checks": results, "next": missing}


def _text(url):
    with urlopen(Request(url, headers={"User-Agent": "nicodeen-release-status"}), timeout=20) as response:  # Docs7 refuses Python's own name.
        return response.read(2 << 20).decode()


def _mentions(text, version):
    return re.search(r"nicodeen release " + re.escape(version) + r"(?!\.?[\w+-])", text) is not None  # A full stop may follow.


def indexed(path, version):
    if not path:
        return None
    item = json.loads(path.read_text(encoding="utf-8"))
    source = item["source"]
    if (item["library"] == "/zagrosi-code/nicodeen" and _mentions(item["text"], version)
            and re.fullmatch(r"https://github.com/zagrosi-code/nicodeen/blob/(?:main|[a-f0-9]{40})/docs7/index\.mdx", source)):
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
        try:
            release = api(f"/releases/tags/{tag}")
        except subprocess.CalledProcessError as exc:
            if '"404"' in (exc.output or ""):
                return None  # Nobody has made it yet.
            raise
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

    def installed(root):
        if root is None:
            return None
        if Path(root).name != version:  # An unset variable or this checkout would compare the release with itself, and a host's clone is no installation.
            raise ValueError(f"Name the folder of the installed copy, which is called {version}.")
        common.verify_package(root, package())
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
    parser = argparse.ArgumentParser(description=__doc__, epilog=GUIDE, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--context7", type=Path, metavar="FILE", help="what Context7 answered, saved as JSON")
    for host, name in (("codex", "Codex"), ("claude", "Claude Code")):
        parser.add_argument(f"--{host}-root", metavar="FOLDER", help=f"the plugin as {name} installed it")
    report = inspect(parser.parse_args())
    print(json.dumps(report, indent=2))
    sys.exit(0 if report["complete"] else 1)
