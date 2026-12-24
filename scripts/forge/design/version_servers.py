"""Run a project's own server for both versions at once, each in a copy with a port of its own, for sites that no folder of files can show."""
from __future__ import annotations

from collections.abc import Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

from ..changes import provenance
from ..core import child_process, redaction, storage, wording
from ..core.throwaway import ThrowawayFolder
from . import browser as _browser
from . import installed_browser

START_SECONDS = 180  # For a server that builds the site first.
INSTALLED = {"node_modules", "vendor", "bower_components"}  # Folders of packages, which Git seldom keeps.
CACHES = {".cache", ".vite"}  # Of the packages. Two servers must not share one.
MADE = re.compile(r"[/\\]node_modules[/\\]\.(?!pnpm|bin)[^/\\]+[/\\]")  # What a build writes among the packages, such as the client of a database.
LOCKS = {"package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock", "bun.lockb", "composer.lock", "Gemfile.lock"}
# What a page could load. Git ignores such a file when it is built, so each version must build its own.
BUILT = re.compile(r"\.(?:css|[cm]?js|map|html?|svg|png|jpe?g|gif|webp|avif|ico|woff2?|wasm|log|tsbuildinfo)$", re.IGNORECASE)
MOST_BYTES = 256 << 20  # Of the files Git ignores that a server gets a copy of.
COLOURS = re.compile(r"\x1b\[[0-9;]*m")
LISTENS = re.compile(r"https?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1?\]):(\d+)")


def advice(folder: Path) -> str:
    """How to compare a site that needs a server, with the project's own command where package.json has one."""
    package = next((home / "package.json" for home in (folder, *folder.parents) if (home / "package.json").is_file()), None)
    scripts = {}
    with suppress(OSError, ValueError, AttributeError):
        scripts = json.loads(package.read_text(encoding="utf-8")).get("scripts", {}) if package else {}
    name = next((name for name in ("dev", "start", "serve") if name in scripts), None)
    command = f"--serve \"npm run {name} -- --port {{port}}\"" if name else "--serve with the command that starts it"
    return f"Add {command}, or start both versions yourself and give their addresses with --before and --after."


def beside(repo: Path) -> str | None:
    """A place for the copies on the same disk as the project, where its packages can be linked and need no copy."""
    for home in (Path(tempfile.gettempdir()), Path("/var/tmp"), Path.home() / ".cache"):
        with suppress(OSError):
            if home.stat().st_dev == repo.stat().st_dev and os.access(home, os.W_OK):
                return str(home)
    return None


@contextmanager
def both(repo: Path, before: Path, inside: str, command: str) -> Iterator[tuple[list[str], list[str]]]:
    """The addresses of the command's two servers, one in the old version's checkout and one in a copy of the files as they are now, and what was left out."""
    installed_browser.confined()
    with ThrowawayFolder(prefix="nicodeen-compare-", dir=beside(repo)) as folder:
        now = Path(folder).resolve() / "now"
        notes = _copied(repo, now, before)
        with _Server(command, before / inside, before.parent / "before.log") as first, _Server(command, now / inside, now.parent / "now.log") as second:
            yield _addresses(first, second), notes


def _copied(repo: Path, now: Path, before: Path) -> list[str]:
    """Copy the files as they are into `now`, and give both copies what a server needs and Git doesn't keep."""
    def names(*options: str) -> list[str]:
        return list(dict.fromkeys(name for name in (provenance.git(repo, "ls-files", *options, "--exclude-standard", "-z") or "").split("\0") if name))

    notes, budget = [], MOST_BYTES
    for name in names("--cached", "--others"):
        source = repo / name
        if source.is_dir() and not storage.linked(source):
            if not name.endswith("/"):  # A repository in this one. Git knows its commit, and the files are here only as they are now.
                notes.append(f"{name} is a submodule, so both versions got it as it is now.")
                for copy in (before, now):
                    shutil.copytree(source, copy / name, symlinks=True, ignore=shutil.ignore_patterns(".git", *INSTALLED), dirs_exist_ok=True)
        elif os.path.lexists(source):
            (now / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, now / name, follow_symlinks=False)
    for name in names("--others", "--ignored", "--directory"):
        source = repo / name
        if name.endswith("/"):
            if source.name in INSTALLED:
                for copy in (before, now):
                    _packages(source, copy / name)
        elif source.is_file() and not BUILT.search(name):
            if (budget := budget - source.stat().st_size) < 0:
                notes.append(f"{name} was left out of both copies, as the files Git ignores hold more than {MOST_BYTES >> 20} MB.")
            elif not all([_lent(source, copy / name) for copy in (before, now)]):
                notes.append(f"{name} was left out of both copies, as this system makes no links to it.")
    if moved := sorted(name for name in names("--cached") if Path(name).name in LOCKS and not _alike(repo / name, before / name)):
        notes.append(f"{', '.join(moved)} changed, and both versions ran with the packages that are installed now.")
    return notes


def _alike(one: Path, other: Path) -> bool:
    return one.is_file() == other.is_file() and (not one.is_file() or one.read_bytes() == other.read_bytes())


def _lent(source: Path, target: Path) -> bool:
    """Settings that Git ignores. Those that hold secrets are linked, so that no copy of one can stay behind."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if not source.name.startswith(".env"):
        shutil.copy2(source, target)
        return True
    for link in (os.symlink, os.link):
        with suppress(OSError, NotImplementedError):
            link(source, target)
            return True
    return False


def _packages(source: Path, target: Path) -> None:
    """Installed packages: the same files under other names, where the disk can do that. What a build writes among them is copied, or it would change the project's own."""
    def share(one: str, other: str) -> None:
        if not MADE.search(one):
            with suppress(OSError, NotImplementedError):
                return os.link(one, other, follow_symlinks=False)
        shutil.copy2(one, other, follow_symlinks=False)

    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, target, symlinks=True, copy_function=share, ignore=lambda *_: CACHES, dirs_exist_ok=True)


class _Server:
    """A command that was started to serve one version, with a port of its own in `{port}` and PORT."""

    def __init__(self, command: str, folder: Path, log: Path):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        self.log = log
        with log.open("wb") as said:
            self.process = subprocess.Popen(command.replace("{port}", str(self.port)), shell=True, cwd=folder, stdin=subprocess.DEVNULL, stdout=said, stderr=subprocess.STDOUT,
                                            env={**os.environ, "PORT": str(self.port), "BROWSER": "none", "NO_COLOR": "1"},
                                            start_new_session=os.name == "posix", creationflags=_browser.HIDDEN)

    def __enter__(self) -> _Server:
        return self

    def __exit__(self, *_: object) -> None:
        child_process._terminate(self.process)

    def said(self) -> str:
        return COLOURS.sub("", self.log.read_text(encoding="utf-8", errors="replace"))

    def listens(self) -> int | None:
        """Its port once something answers there, or another one that it names itself, as a server does that chooses its own."""
        return next((port for port in dict.fromkeys([self.port, *(int(found) for found in LISTENS.findall(self.said()))]) if _answers(port)), None)


def _answers(port: int) -> bool:
    for host in ("127.0.0.1", "::1"):  # Some servers take only one of the two.
        with suppress(OSError), socket.create_connection((host, port), 0.5):
            return True
    return False


def _addresses(*servers: _Server) -> list[str]:
    """The address of each server once all of them answer. A port that several name is a service they share."""
    deadline, ports = time.monotonic() + START_SECONDS, [None]
    while time.monotonic() < deadline and all(server.process.poll() is None for server in servers):
        ports = [server.listens() for server in servers]
        if None not in ports and len({*ports}) == len(ports):
            return [f"http://localhost:{port}" for port in ports]
        time.sleep(0.1)
    ended, silent = [server for server in servers if server.process.poll() is not None], [server for server, port in zip(servers, ports) if port is None]
    server = [*ended, *silent, *servers][0]
    how = f"answered at no port of its own within {START_SECONDS} seconds" if server.process.poll() is None else f"ended with code {server.process.returncode}"
    said = redaction.redact(wording.printable_text(server.said()[-1500:].strip()), cut=True)
    raise ValueError(f"The --serve command {how} in a copy of {'the old' if server is servers[0] else 'this'} version. Correct it, or start both versions yourself and give their "
                     f"addresses with --before and --after. It said:\n{said or 'nothing'}")


def warm(addresses: Iterable[str]) -> None:
    """Ask for each page once and wait for it: a server for developers builds it only then, which can take longer than a browser waits."""
    def ask(address: str) -> None:
        with suppress(HTTPError, URLError, OSError, ValueError), urlopen(address, timeout=START_SECONDS) as answer:  # The look that follows says what is wrong.
            answer.read()

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(ask, addresses))
