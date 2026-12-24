"""What a session that nobody watches may do through the helper: only what the user approved before it started."""
from __future__ import annotations

import argparse
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import ExitStack, contextmanager
from itertools import pairwise
from operator import eq
import os
from pathlib import Path
import re
import shlex
from typing import Any

from ..core import headless as _headless
from ..core import storage as _storage
from ..core import wording as _wording

MARKER = "NICODEEN_UNATTENDED"  # In the environment of a run's sessions: the run's folder.
APPROVED = "approved.json"  # There: the policy, and the commands a session may give the helper to run, or null for any.
LOOK = .5  # Seconds: another look at the same lock is over long before.
# Names that say what they do to others or to data, as in `deploy:test`, `reset-test-db`, `DEPLOY` or `dockerPush`, by whose decision
# that is. But `assembleRelease` only builds one, and `PasswordResetTest` tests it.
UNSAFE = {topic: re.compile(rf"(?:^|[\s,;/:_-])(?:(?:{names}|{also})(?=[\sA-Z])|(?i:{names}|{also})(?:$|[,;:._-]))"
                            rf"|(?<=[a-z\d])(?:{names.title()})(?![a-z]|\S*(?i:test|spec))")
          for topic, names, also in (("publishing", "deploy|publish|upload|push", "release|prod|production"),
                                     ("data", "reset|drop|wipe|purge|destroy|prune|seed|migrate", "prod|production"))}
# Options that have a build publish what it made, unless they say not to. Docker's `--publish` opens a port.
SENDS = re.compile(r"--(?:push(?![a-z])[\w-]*|publish|deploy|upload)(?![= ](?:false|never|(?<=--publish[= ])\[?\d\S*)(?: |$))[= ].*"
                   r"|\S*(?:type=registry|push=true)\b.*")
# The words that make a command a check or a build. A script or program can have one among others, as in `test:unit`.
CHECKS = re.compile(r"(?:^|[/:_-])(?:test|lint|typecheck|check|types|build|compile|format|fmt|codegen|vet|clippy)(?:$|[:_-]|\.\w+$)"
                    r"|(?:^|/)(?:pytest|unittest|jest|vitest|mocha|ava|rspec|phpunit|ctest|tsc|eslint|prettier|biome|ruff|mypy|pyright"
                    r"|rubocop)$")
# What reaches others. The user's own settings may allow some of it for the hours when they are there.
PUBLISHING = ("git push", "gh pr", "gh release", "gh issue", "gh workflow", "gh api", "glab mr", "npm publish", "pnpm publish",
              "yarn publish", "yarn npm publish", "bun publish", "cargo publish", "uv publish", "poetry publish", "twine upload",
              "hatch publish", "flit publish", "pdm publish", "rye publish", "rush publish", "lerna publish", "lerna version", "gem push",
              "mix hex.publish", "dotnet nuget push", "docker push", "podman push", "vercel", "netlify", "wrangler", "firebase deploy",
              "fly deploy", "flyctl deploy", "eas submit", "eas update", "kubectl", "helm", "terraform")
# Programs whose arguments are all tasks: `make test deploy` does both. The first of them hand on to a task what stands behind `--`.
HAND_ON = ("turbo", "nx", "task", "nox", "tox", "invoke", "inv", "run-s", "run-p", "npm-run-all")
TASKS = (*HAND_ON, "make", "gmake", "gradle", "gradlew", "mvn", "mvnw", "ant", "rake", "just", "fab", "gulp", "grunt", "sbt", "cap",
         "fastlane")
# These take one, as their first word, and those that publish do so too. Nx takes several behind two of its own.
TASKED = {"composer", "nx", *(text.partition(" ")[0] for text in PUBLISHING if " " in text)}
SEVERAL = (["run-many"], ["affected"])
MANAGERS = ("npm", "pnpm", "yarn", "bun", "uv", "poetry", "deno", "mise")  # The ones that run a script or a program by its name.
RUNS = ("run", "run-script", "exec", "dlx", "xtask")  # Behind these stands what is run, and behind the next ones too.
RUNNERS = (*RUNS, "x", "npx", "bunx", "pnpx", "uvx", "corepack", "env", "cross-env", "env-cmd", "dotenv", "dotenvx", "time", "nice", "sudo")
LEADS = ("workspaces", "foreach", "tool", "compose", "image")  # They come before the task.
VALUED = re.compile(r"--(?:config|context|host|manifest-path|profile|registry|repo)|-[CFHRcw]")  # The next word may be a value.
# Here it says where a task runs or what it is about, and never which it is: with any program, and with some.
ABOUT = re.compile(r"\S* --(?:cwd|dir|directory|exclude(?:-task)?|extra|filter|from|group|ignore|include|prefix|scope|tests|with|workspace)"
                   r"|(?:npm|pnpm|poetry|g?make) -C|npm -w|pnpm -F|yarn workspace|(?:nx|poetry|uv) --project|uv --package"
                   r"|nx (?:-p|--projects)|mvnw? (?:-pl|--projects)|gradlew? (?:-[px]|--project-dir)")
IN_ONE = re.compile(r"(-[est]|--(?:targets?|sessions?))=(.+)|(docker)-(compose)")  # Here one word is two, and the second a task.
# What stands before a task in its own word: the project that it is in, or a mark.
PROJECT = {"nx": r"[^:]+:", "gradle": ".*:", "gradlew": ".*:", "bazel": ".*:", "sbt": r"\++"}
VERSION_OF = re.compile(r"(?:(?<=\w)-(?:cli|tools))?(?:(?<=.)@.*)?$")  # Behind a program in the name of the package that has it.
KNOWN = {*MANAGERS, *TASKS, *TASKED, *PROJECT}  # The programs that these speak of.
CONTAINED = re.compile(r"-[diqtPT]*[^-diqtPT]|--(?!(?:build|detach|init|interactive|no-\S+|oom-kill-disable|privileged|publish-all|quiet\S*"
                       r"|read-only|remove-orphans|rm|service-ports|sig-proxy|tty|use-\S+)$)[^=]+")  # For a container, with a value.
STATE, ROUNDS = "run.json", "rounds"  # There too: how far the run is, and a folder for each of its sessions.
VERSION = 1  # Of that state.
ANSWERS = "answers"  # And what the user answered while a session ran, which the runner takes in after it.


def folder(target: Path) -> Path:
    """Where a run over this checkout keeps its state: in Git's own folder, which both hosts keep a session from changing."""
    said = _storage.git(["rev-parse", "--absolute-git-dir"], target)
    if said.returncode:
        raise ValueError(f"{target} is not in a Git checkout.")
    return Path(said.stdout.removesuffix("\n")) / "nicodeen/overnight"


def running(target: Path) -> Path | None:
    """The folder of the run that is going on in this checkout."""
    try:
        place = folder(target)
    except (OSError, ValueError):  # Not a Git checkout, or no Git.
        return None
    if not (place / "run.lock").exists():
        return None
    try:
        with _storage.file_lock(place / "run", LOOK):
            return None
    except TimeoutError:
        return place
    except PermissionError:  # A sandbox can keep Git's folder as it is, such as that of a Codex session that someone watches.
        return place if _headless.held(place / "run.lock") else None


def load(folder: Path) -> dict[str, Any] | None:
    """The state of the last run over a checkout."""
    path = folder / STATE
    state = _storage.load_json(path) if path.is_file() else None
    if state is not None and state.get("version") != VERSION:
        raise ValueError(f"Another version of nicodeen wrote {path}. Go on with that one, or move the file away to start anew.")
    return state


def session_folder(folder: Path, number: int) -> Path:
    return folder / ROUNDS / f"{number:04d}"


def at_work(target: Path) -> bool:
    """Whether a session of a run builds here, or is about to, so that what the user says has to wait until it is over."""
    try:
        place = folder(target)
    except (OSError, ValueError):
        return False
    state = load(place)
    if state and state["ended"]:
        return False
    return bool(running(target) or state and _headless.running(session_folder(place, len(state["rounds"]))))  # It can outlive its run.


@contextmanager
def alone(target: Path, state: Path) -> Iterator[Path]:
    """One answer at a time, and none while a run takes some in: each would write the brief without the others. Gives the
    folder of the runs here; without Git, or where a sandbox closes its folder and no run is unfinished, one in `state`."""
    try:
        place: Path | None = folder(target)
    except (OSError, ValueError):
        place = None
    with ExitStack() as held:
        if place:
            try:
                held.enter_context(_storage.file_lock(place / "answer"))
            except PermissionError:
                if running(target) or (last := load(place)) and not last["ended"]:
                    raise PermissionError(f"The run here is not over, and takes answers in from {place}, where this sandbox lets "
                                          "nobody write: run the same command outside of it.") from None
                place = None
        if not place:
            place = Path(_storage.ignored_folder(str(state), ANSWERS))
            held.enter_context(_storage.file_lock(place / "answer"))
        yield place


def built_elsewhere(root: Path, project: Path) -> Path | None:
    """The same project in another checkout, where a run is building it."""
    name = project.relative_to(root).as_posix()
    return next((other for other in elsewhere(project) if (state := load(folder(other))) and state["asked"]["project"] == name), None)


def elsewhere(target: Path) -> list[Path]:
    """The same folder in each other checkout of this repository in which a run is going on."""
    try:
        said = [_storage.git(asked, target) for asked in (["rev-parse", "--show-toplevel"], ["worktree", "list", "--porcelain"])]
    except OSError:  # No Git.
        return []
    if any(answer.returncode for answer in said):
        return []
    own = Path(said[0].stdout.removesuffix("\n"))
    others = [Path(line.removeprefix("worktree ")) for line in said[1].stdout.split("\n") if line.startswith("worktree ")]
    inner = _storage.git(["rev-parse", "--show-prefix"], target).stdout.removesuffix("\n")  # As Git spells it, whatever this disk takes.
    return [other / inner for other in others if not _storage.same_file(other, own) and other.is_dir() and running(other)]


def approval() -> dict[str, Any] | None:
    """What the user approved for the run this session belongs to; None where someone watches. A mark that was changed does not
    make this session anyone else's."""
    if (folder := os.environ.get(MARKER)) is None:
        return None
    given = _storage.load_json(Path(folder) / APPROVED) if Path(folder).is_absolute() else None
    if not isinstance(given, dict) or not {"commands", "decisions"} <= given.keys():
        raise PermissionError(f"{MARKER} does not name the run that this session belongs to. Leave it as it was.")
    return given


def _beyond(args: argparse.Namespace) -> str | None:
    """What a command would do that only the user may: reach past the project, or lift what they said."""
    handler, given = ".".join(args.handler), vars(args)
    if (handler in ("install.installation.install_codex", "install.automatic_updates.run")
            or given.get("hooks_action") in ("install", "uninstall")):
        return "change what is installed"
    if handler in ("review.providers.provider_review", "design.design.pictures") or given.get("allow_provider"):
        return "send the project to another provider"
    if handler == "delivery.outcomes.run" and given["action"] == "reproduce":
        return "run a driver that has to be reviewed first"
    if handler == "team.team_commands.run" and given["team_action"] not in ("status", "inbox", "check"):
        return "write to the team's board"
    if given.get("allow_download"):
        return "download a tool"
    if given.get("question_action") == "answer":
        return "answer a question"
    if given.get("same_meaning") is not None:
        return "rule that a changed requirement means the same"
    if given.get("overnight_action") in ("start", "stop"):
        return "start or stop a run"
    return None


def refused(decisions: Mapping[str, str]) -> tuple[str, ...]:
    """The commands no session of this run gets, whatever the user's own settings allow."""
    return () if decisions["publishing"] == "decide" else PUBLISHING


def reaches_others(argv: Sequence[str], decisions: Mapping[str, str]) -> str | None:
    """Which of those commands this one can be, or bring along where it was approved, as `gh` does `gh pr`."""
    meant = [*_meant(in_folder([*argv])[1])]
    return next((text for text in refused(decisions) if any(all(map(eq, words, text.split())) for words in meant)), None)


def covers(allowed: list[str], argv: Sequence[str | None], decisions: Mapping[str, str], reads: Sequence[str] = ()) -> bool:
    """Whether an approved command, which stands for itself and whatever arguments follow it, covers this one. A further task
    that reaches others or throws data away does not come with it, nor does SQL that does so, which the command `reads`."""
    from ..guard.guard_data import emptied

    if argv[:len(allowed)] != allowed:
        return False
    words, more = ([word for word in part if word] for part in (argv, argv[len(allowed):]))
    sends = refused(decisions) and any(SENDS.match(f"{word} {after}") for word, after in pairwise([*more, ""]))
    lost = decisions["data"] != "decide" and emptied(words, reads)
    return not (sends or reaches_others(words, decisions) or lost and lost != emptied(allowed)
                or any(unsafe(task, decisions) for task in _tasks(words) - _tasks(allowed)))


def unsafe(word: str, decisions: Mapping[str, str]) -> bool:
    """Whether a name says that it does what waits for the user."""
    return any(name.search(word) for topic, name in UNSAFE.items() if decisions[topic] != "decide")


def _tasks(words: Sequence[str]) -> set[str]:
    return {task for program, *more in _meant(words)
            for task in (more[:1] if program in TASKED and more[:1] not in SEVERAL else more if program in TASKS else [program])}


def _meant(words: Sequence[str]) -> Iterator[list[str]]:
    """What a command can stand for: its program and the words that are no options, from each place where its task may begin,
    since nobody can tell from here whether an option takes the next word. What runs another program stands for that one."""
    words, starts = plain(words), [0]
    for start in starts:  # It grows on the way.
        program, named = words[start].rpartition("/")[2], False
        for index in range(start + 1, len(words)):
            before, word = words[index - 1:index + 1]
            if word.startswith(("-", "+")) or "=" in word:
                continue
            if program not in RUNNERS:
                yield [program, *(one for one in words[index:] if not one.startswith("-") and "=" not in one)]
            if index not in starts and (program in RUNNERS or program in MANAGERS or word in RUNS):
                starts.append(index)
            named = named or not VALUED.fullmatch(before)
            if word not in LEADS and (CHECKS.search(word) or not before.startswith("-") or "=" in before):
                break
        if not named and program not in RUNNERS:
            yield [program]


def plain(words: Sequence[str]) -> list[str]:
    """What a command says about what it does: its programs under their own names, and their tasks without the project that they are
    in. What says where or on what they run goes, and so does what is only handed on to them."""
    kept: list[str] = []
    program, at = "", 0
    while at < len(words):
        word, at = words[at], at + 1
        if ABOUT.fullmatch(f"{program} {word}"):
            at += 1
            continue
        if word == "--" and program in HAND_ON:
            break
        word = re.sub(rf"\A(?!-)(?:{PROJECT.get(program, '')})(?=.)", "", word)
        for part in filter(None, given.groups()) if (given := IN_ONE.fullmatch(word)) else [word]:
            kept.append(VERSION_OF.sub("", part))
            program = name if (name := kept[-1].rpartition("/")[2]) in KNOWN else program
        if program in ("docker", "podman") and word in ("run", "exec"):
            while words[at:] and words[at].startswith("-"):
                at += 2 if CONTAINED.fullmatch(words[at]) else 1
            at += len(words) > at + 1  # Of a container, only the name can say what it does, where no command follows.
    return kept


def words(text: str) -> list[str]:
    """The words of a command that someone wrote down. `cd web && npm test` stays one command for that folder."""
    given = shlex.split(text)
    return placed(given[1], given[3:]) if given[:1] == ["cd"] and given[2:3] == ["&&"] and given[3:] else given


def placed(folder: str, words: list[str]) -> list[str]:
    """A command for a folder of the checkout, or for any where that is empty, the way `in_folder` reads it."""
    return ["sh", "-c", f"cd {shlex.quote(folder)} && {shlex.join(words)}"] if folder else words


def in_folder(command: list[str]) -> tuple[str, list[str]]:
    """The folder of the checkout that an approved command is for, and its words there: a check of a subfolder reads
    `sh -c 'cd web && npm test'`, and a session that went there runs `npm test`."""
    if command[:2] == ["sh", "-c"] and len(command) == 3 and re.fullmatch(r"cd [^;&|<>$`]+ && [^;&|<>$`]+", command[2]):
        words = shlex.split(command[2])
        if words[2] == "&&":
            return words[1], words[3:]
    return "", command


def listed(commands: Iterable[list[str]]) -> str:
    """The commands in a line of text, each once with the folders of the checkout that it is for."""
    places: dict[str, list[str]] = {}
    for folder, words in map(in_folder, commands):
        places.setdefault(_wording.pretty_command(words), []).append(folder)
    return ", ".join(f"`{text}`" + _where(folders) for text, folders in places.items()) or "none"


def _where(folders: list[str]) -> str:
    below = [folder for folder in folders if folder]
    more = f" and {_wording.plural(len(below) - 3, 'more folder')}" if len(below) > 3 else ""
    return (" here and" if below and "" in folders else "") + (f" in {', '.join(below[:3])}{more}" if below else "")


def check(args: argparse.Namespace) -> None:
    """Refuse a command that is the user's, or that hands the helper another command which the session could not run
    itself: the host decides on `helper implement-verify -- ANYTHING` by its first words."""
    if (approved := approval()) is None:
        return
    if what := _beyond(args):
        raise PermissionError(f"Nobody watches this session, so it cannot {what}: only the user can. Go on with the rest.")
    given = getattr(args, "command_argv", None) or getattr(args, "argv", None) or []
    _check(approved, given[1:] if given[:1] == ["--"] else given)


def check_command(argv: list[str]) -> None:
    """Refuse a command from a record or a plan, which a session can write, unless the user approved it."""
    if (approved := approval()) is not None:
        _check(approved, argv)


def _check(approved: dict[str, Any], argv: list[str]) -> None:
    commands, (folder, given) = approved["commands"], in_folder(argv)
    if argv and commands is not None and not any(place in ("", folder) and covers(allowed, given, approved["decisions"])
                                                 for place, allowed in map(in_folder, commands)):
        raise PermissionError(f"`{_wording.pretty_command(argv)}` is not among the commands approved for this run: {listed(commands)}. "
                              "Use one of them, or go on without it and say so in your last message.")
