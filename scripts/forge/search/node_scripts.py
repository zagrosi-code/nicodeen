"""How the scripts of a package start its tests: with which runner, with what that one needs, and for which files."""

from __future__ import annotations

from collections.abc import Collection
import posixpath
import re
import shlex
from typing import NamedTuple

# What a script may add to its runner without changing what a test needs: it watches, counts, reports, stops early or looks into folders.
PLAIN = re.compile(r"(?:run|watch|dev|--?(?:run|watch\w*|no-watch|coverage\S*|ci|silent|verbose|runInBand|i|bail\S*|b|maxWorkers\S*|w|passWithNoTests|forceExit|detectOpenHandles|no-?cache|colou?rs?|logHeapUsage"
                   r"|reporters?\S*|ui|open|update\w*|u|only\w+|o|changed\w*|exit|inspect\S*|recursive))$")
# Those that pass over some tests, by what they are called or by what changed, so that a file may be left out without a word.
NARROWS = re.compile(r"--?(?:only\w+|o|changed\w*|shard|testNamePattern|testPathPatterns?|f?grep|g|f|match|m|findRelatedTests)$")
# Those that a value follows, and those of Jest after which it reads on until the next option. A word after any other is taken for a file.
VALUED = re.compile(r"--?(?:c|config|env\w*|testEnvironment|maxWorkers|minWorkers|maxConcurrency|concurrency|r|root|rootDir|dir|mode|project|pool|reporter|reporter-options?|R|O|outputFile|t|\w*[tT]imeout|T|seed|bail"
                    r"|retry|retries|slow|s|jobs|j|coverage[A-Z]\w+|collectCoverageFrom|testRunner|testSequencer|testResultsProcessor|moduleNameMapper|preset|resolver|transform|global[A-Z]\w+|cacheDirectory"
                    r"|workspace|exclude|require|import|loader|experimental-loader|file|extension|ignore|package|node-option|n|node-arguments|tsconfig)$")
LISTED = re.compile(r"--(?:selectProjects|ignoreProjects|projects|roots|\w+Patterns|setupFiles\w*|reporters|coverageReporters|testMatch|testRegex|moduleDirectories|moduleFileExtensions|modulePaths|snapshotSerializers)$")
LAUNCHERS = re.compile(r"(?:npx|bunx|yarn|pnpm|npm|exec|run|--)$")
COUNTS = re.compile(r"(?:c8|nyc|--?coverage\S*)$")
SHELLS = frozenset({"node", "tsx", "ts-node", "sh", "bash"})  # What starts a script of the project's own.
# A step that comes before the tests and makes nothing that they need, such as other tests.
CHECKS = re.compile(r"(?i)\b(?:\w*lint\w*|prettier|biome|format\w*|types?|typecheck|check\w*|tsc\b.*--?noEmit|rimraf|rm|del|clean\w*|echo|vitest|jest|mocha|ava|bun test)\b|\s--test\b")
STEPS = re.compile(r"&&|\|\||[;|]")  # What parts the commands of a script.
# The runners that come with Node and Bun: what starts them, and the word that tells it to run tests.
BUILT_IN = {"node": (re.compile(r"(?:.*/)?(?:node|tsx)$"), "--test"), "bun": (re.compile("bun$"), "test")}
AS_WRITTEN = re.compile(r"""(?:'[^']*'|"(?:\\.|[^"\\])*"|\\.|[^\s'"\\])+""")  # A word of a command with its quotes, and with what a shell fills in.
# Their options that report, count, watch or pass over tests, and those that a value follows.
IDLE = re.compile(r"--(?:test-(?:reporter\S*|concurrency|only|name-pattern|skip-pattern|shard|coverage\S*|rerun-failures|update-snapshots)|experimental-test-coverage|watch\S*|no-warnings|coverage\S*|reporter\S*"
                  r"|only\S*|todo|bail|rerun-each|concurrent|max-concurrency|silent|dots|randomize|seed|update-snapshots|pass-with-no-tests|shard)$|-[tu]$")
FOLLOWED = re.compile(r"--(?:import|require|loader|experimental-loader|env-file\S*|conditions|preload|tsconfig|test-(?:reporter\S*|concurrency|timeout|name-pattern|skip-pattern|shard|coverage-\w+|global-setup|isolation"
                      r"|rerun-failures)|experimental-test-isolation|disable-warning|watch-path|input-type|experimental-default-type|max-old-space-size|timeout|reporter\S*|coverage-(?:reporter|dir)|rerun-each"
                      r"|max-concurrency|seed|define|jsx-[\w-]+|shard|config|stack-trace-limit|title)$|-[rCtdcl]$")
WILD = re.compile(r"[*?\[\]{}()!]")
# What stands for more than itself in a pattern for files.
PATTERN = re.compile(r"(\*\*/)|(\*\*)|([?+@*]?\()|(\[[^\]]+\])|(.)", re.DOTALL)


class Call(NamedTuple):
    """How a script calls its runner."""
    needs: tuple[str, ...] = ()  # What it sets or gives the runner that a test may need.
    files: tuple[str, ...] = ()  # The files, folders and patterns it names, none where some word may be one or not.
    alone: bool = True  # Whether it takes one more file, and runs only that one then.
    built: bool = False  # Whether something is made before the tests run.
    direct: bool = True  # Whether the runner itself reads what is added to the script.
    counts: bool = False  # Whether it measures which lines run, and may fail for too few.
    line: str = ""  # What runs a test with one of the built-in runners when its path follows.


def calls(line: str, runner: str, scripts: Collection[str], front: str) -> Call | None:
    """How a script calls this runner, or None where it does not, or only by way of another script. `front` starts a program that the package has."""
    parts = STEPS.split(line)
    for number, part in enumerate(parts):
        if found := _built_in(part, runner, front) if runner in BUILT_IN else _installed(part, runner, scripts):
            compiles = "vitest" if runner == "bun" or re.search(r"\btsx\b", found.line) else runner
            return found._replace(alone=found.alone and len(parts) == 1, built=number > 0 and not checks("&&".join(parts[:number]), compiles))
    return None


def checks(line: str, runner: str) -> bool:
    """Whether these commands make nothing that the tests need. Vitest compiles what it reads, so that a compiler before it only checks."""
    return all(CHECKS.search(step) or runner == "vitest" and re.search(r"\btsc\b", step) for step in STEPS.split(line))


def _installed(part: str, runner: str, scripts: Collection[str]) -> Call | None:
    """How a command calls a runner that the package brings along."""
    if not re.search(rf"\b_?{runner}\b", part) or runner in scripts and re.search(rf"\b(?:run|yarn|npm|pnpm)\s+{runner}\b", part):
        return None
    try:
        words = shlex.split(part)
    except ValueError:
        return Call((part,), alone=False)
    program = next((at for at, word in enumerate(words) if re.fullmatch(rf"(?:.*/)?_?{runner}(?:\.[cm]?js)?", word)), -1)
    # Else a script of the project's own may be called after it. Other words only speak of it, such as the name of a rule for its files.
    own = next((at for at, word in enumerate(words) if word not in SHELLS), 0)
    if program < 0 and not re.search(rf"\b{runner}\b", words[own]):
        return None
    needs, files, alone = _given(words, max(program, own), runner)
    return Call(needs if program >= 0 else (words[own], *needs), files, alone, direct=program >= 0, counts=any(map(COUNTS.match, words)))


def _given(words: list[str], at: int, runner: str) -> tuple[tuple[str, ...], tuple[str, ...], bool]:
    """What a command sets or gives the runner that is its word `at` and that a test may need, the files it names, and whether one more file would be
    all that it runs."""
    def plain(word: str) -> bool:
        return bool(PLAIN.match(word) or COUNTS.match(word)) and not (runner == "mocha" and word in ("--ui", "-u"))  # Where they name the way tests are written.

    def narrows(option: str) -> bool:
        """Whether it passes over some tests, or starts a watcher that does not end; Vitest does end when it is told to run."""
        return bool(NARROWS.match(option) or re.match("-t$" if runner == "vitest" else "--watch|-t$" if runner == "jest" else "--watch|-w$", option))

    needs, files, alone, before = [word for word in words[:at] if not LAUNCHERS.match(word) and word not in SHELLS and not plain(word)], [], True, ""
    for word in words[at + 1:]:
        option = word.partition("=")[0]
        if word.startswith("-"):
            needs += [word] if word != "--" and not plain(word) else []
            alone = alone and not narrows(option)
            before = option if runner == "jest" and LISTED.match(option) else word
        elif VALUED.match(before) or NARROWS.match(before) or runner == "jest" and LISTED.match(before):
            needs += [word] if not plain(before) else []
            before = before if LISTED.match(before) else ""
        elif not plain(word):
            alone = False
            files.append(word if not before or plain(before) or "/" in word or "*" in word else "")  # After an option that nobody here knows it may be a value.
    return tuple(needs), tuple(files) if all(files) else (), alone


def _built_in(part: str, runner: str, front: str) -> Call | None:
    """How a command starts the tests of Node or Bun."""
    words, (starts, mark) = AS_WRITTEN.findall(part), BUILT_IN[runner]
    if words and words[0] == "glob":  # It starts the command that follows in quotes with the files it finds.
        return next((found for word in words if word[0] in "'\"" and (found := _built_in(word[1:-1], runner, front))), None)
    program = next((at for at, word in enumerate(words) if starts.match(word)), None)
    if program is None:
        return None
    kept, files, started, before = [], [], False, ""
    for word in words[program + 1:]:
        option, given, _ = word.partition("=")
        if before:
            kept += [word] if not IDLE.match(before) else []
            before = ""
        elif word == mark and not started:
            started = True
        elif word.startswith("-"):
            kept += [word] if not IDLE.match(option) else []
            before = option if not given and FOLLOWED.match(option) else ""
        elif started:
            files.append(word)
        else:
            return None  # A script of the project's own, which may take the same word.
    if not started:
        return None
    sets = [word for word in words[:program] if re.match(r"[A-Za-z_]\w*=", word)]
    around = [word for word in words[:program] if word not in sets and not LAUNCHERS.match(word) and word not in ("env", "cross-env")]
    if around and not COUNTS.match(around[0]) or "--cwd" in kept:
        return Call((*around, *kept), alone=not files and "--cwd" not in kept)  # Nobody here knows what that program does for the tests.
    name = posixpath.basename(words[program])
    own = f"bun {mark}" if runner == "bun" else name
    line = " ".join([*sets, *([front] if name == "tsx" else []), own, *kept, *([mark] if runner == "node" else [])])
    return Call((*sets, *kept), tuple(shlex.split(" ".join(files))), not files, line=line)


def takes(call: Call, runner: str, path: str) -> bool | None:
    """Whether a script names a test, or a folder or pattern for it; None where it names no files."""
    given = [posixpath.normpath(word) for word in call.files]
    if not given:
        return None
    if runner in ("jest", "vitest", "bun"):  # They take each word for a part of a path.
        return any(word.strip("^$") in path for word in given)
    return any(fits(word, path) if WILD.search(word) else word == "." or f"{path}/".startswith(f"{word}/") for word in given)


def fits(pattern: str, path: str) -> bool:
    """Whether a pattern for files, as runners read them, fits a path. One that would take long to try fits none."""
    if pattern.count("**/") > 4 or pattern.replace("**/", "").count("*") > 4:
        return False
    parts, ends = [], []
    for deep, all_, choice, one_of, other in PATTERN.findall(pattern.removeprefix("./")):
        if choice or other == "{":
            ends.append({"+(": "++", "*(": "*+", "?(": "?"}.get(choice, ""))
        elif other and other in ")}" and ends:
            parts.append(")" + ends.pop())
            continue
        parts.append("(?:.*/)?" if deep else ".*" if all_ else "(?:" if choice or other == "{" else one_of.replace("[!", "[^") if one_of else "|" if other in ("|", ",") and ends
                     else {"*": "[^/]*", "?": "[^/]"}.get(other) or re.escape(other))
    try:
        return bool(re.fullmatch("".join(parts), path))
    except re.error:
        return False
