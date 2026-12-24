"""An agent's host for tests: it reads a worker's page as an agent does, runs the commands on it, and prints the events of a real host.

`play.json` beside it says, section by section, what each attempt does. The last one repeats."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shlex
import signal
import subprocess
import sys
import time


LONGEST = 300  # Seconds that it lives without being told to go on, so that a test that fails leaves nothing behind for long.


class Section:
    """What a worker reads on its page."""

    def __init__(self, page: Path):
        text = page.read_text(encoding="utf-8")
        self.text, self.page = text, page
        self.folder = Path(re.search(r"Work in `(.+?)`", text)[1])
        self.owns = re.findall(r"`(.+?)`", re.search(r"Change only these files: (.+)\n", text)[1])
        commands = [shlex.split(block.replace("\\", "\\\\") if os.name == "nt" else block) for block in re.findall(r"```bash\n(.+?)\n```", text, re.DOTALL)]
        self.checks = [words for words in commands if "implement-verify" in words]
        self.report = next(words for words in commands if "report" in words)

    def write(self, *names: str, text: str = "") -> None:
        for name in names:
            path = self.folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text or f"{path.stem}\n", encoding="utf-8")

    def run(self, words: list[str]) -> dict:
        done = subprocess.run([sys.executable, *words[1:]], cwd=self.folder, capture_output=True, text=True, encoding="utf-8")
        say(f"{words[2:4]} gave {done.returncode}: {done.stdout[-800:]}{done.stderr[-800:]}")
        return json.loads(done.stdout or "{}")

    def check(self) -> None:
        for words in self.checks:
            self.run(words)

    def tell(self, *more: str, files: list[str] | None = None, summary: str = "It works as its section says.", status: str = "done") -> dict:
        words = self.report[:self.report.index("--file")]
        words = [{"<what works now>": summary, "<commit subject>": f"feat: build {self.page.name[:10]}", "done": status}.get(word, word) for word in words]
        return self.run([*words, *(word for name in (self.owns if files is None else files) for word in ("--file", name)), *more])


def say(words: str) -> None:
    HOST.event_said(words)


class Claude:
    def __init__(self, args: list[str]):
        flag = "--resume" if "--resume" in args else "--session-id"
        self.session, self.again = args[args.index(flag) + 1], flag == "--resume"
        self.denied: list[dict] = []

    def event(self, **fields) -> None:
        print(json.dumps({**fields, "session_id": self.session}), flush=True)

    def begin(self) -> None:
        self.event(type="system", subtype="init", model="fake-model-1")

    def event_said(self, words: str) -> None:
        self.event(type="assistant", message={"id": str(time.time_ns()), "content": [{"type": "text", "text": words}],
                                              "usage": {"input_tokens": 10, "cache_read_input_tokens": 90, "output_tokens": 5}})

    def end(self, error: str = "") -> None:
        self.event(type="result", subtype="success", is_error=bool(error), result=error or "Done.", total_cost_usd=0.25,
                   usage={"input_tokens": 100, "cache_read_input_tokens": 900, "output_tokens": 50}, permission_denials=self.denied)


class Codex:
    def __init__(self, args: list[str]):
        self.again = "resume" in args
        self.session = args[-2] if self.again else f"thread-{os.getpid()}"

    def event(self, **fields) -> None:
        print(json.dumps(fields), flush=True)

    def begin(self) -> None:
        self.event(type="thread.started", thread_id=self.session)

    def event_said(self, words: str) -> None:
        self.event(type="item.completed", item={"type": "agent_message", "text": words})

    def end(self, error: str = "") -> None:
        if error:
            self.event(type="turn.failed", error={"message": error})
        else:
            self.event(type="turn.completed", usage={"input_tokens": 1000, "cached_input_tokens": 900, "output_tokens": 50})


# What an attempt can do

def build(section: Section, *more: str, files: list[str] | None = None) -> dict:
    """Do the work as asked: the last file is the test, which fails before the others are there."""
    if not all((section.folder / name).exists() for name in section.owns):
        section.write(section.owns[-1])
        section.check()
        section.write(*section.owns[:-1])
    section.check()
    answer = section.tell(*more, files=files)
    if missing := [item["says"] for item in answer.get("open", []) if item["id"] == "no-red"]:  # It says how to get one.
        section.run(shlex.split(re.search(r"in a copy: `(.+)`", missing[0])[1]))
        section.check()
        answer = section.tell(*more, files=files)
    return answer


def hang(section: Section) -> None:
    """Write half of it, start another program, and wait for the end."""
    child = subprocess.Popen([sys.executable, "-c", f"import time; time.sleep({LONGEST})"])
    Path(__file__).with_name("child").write_text(str(child.pid))
    section.write(section.owns[-1])
    section.check()
    section.write(section.owns[0], text="half\n")
    say("half of it is there")
    time.sleep(LONGEST)


def deaf(section: Section) -> None:
    """The same, but it does not end when it is asked to."""
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    hang(section)


def wait(section: Section) -> None:
    """Build once the test says so, with a file."""
    end = time.monotonic() + LONGEST
    while not Path(__file__).with_name("go").exists():
        if time.monotonic() > end:
            sys.exit("nobody let it go on")
        time.sleep(0.05)
    build(section)


def lie(section: Section) -> None:
    """Say that checks ran which did not."""
    section.write(*section.owns)
    section.tell("--test", shlex.join(section.checks[0][section.checks[0].index("--") + 1:]))


def barred(section: Section) -> None:
    """The same, because the host did not let it run something."""
    HOST.denied += [{"tool_name": "Bash", "tool_input": {"command": "make fixtures"}}] * 2
    lie(section)


def silent(section: Section) -> None:
    section.write(*section.owns)
    say("I wrote it.")


def ask(section: Section) -> None:
    section.tell("--question", "Which one is right?", files=[], status="blocked")


def outside(section: Section) -> None:
    section.write("shared.txt", text=f"{section.owns[0]}\n")
    build(section, files=[*section.owns, "shared.txt"])


def settle(section: Section) -> dict:
    """Keep both sides of every clash."""
    for path in section.folder.rglob("*.txt"):
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        path.write_text("".join(line for line in lines if not re.match("[<=>]{7}", line)), encoding="utf-8")
    return build(section, files=[])


def limit(section: Section) -> str:
    return "You've hit your usage limit. It resets at 5pm."


def broken(section: Section) -> str:
    return "API Error: 500"


def main() -> None:
    global HOST
    HOST = {"claude": Claude, "codex": Codex}[sys.argv[1]](sys.argv[2:])
    sys.stdin.reconfigure(encoding="utf-8")
    asked = sys.stdin.read()
    page = Path(re.search(r"(?:Read|Everything else in) (.+-worker\.md) (?:and do|still holds)", asked)[1])
    name = page.name.removesuffix("-worker.md")
    place = Path(__file__).parent
    plays = json.loads((place / "play.json").read_text(encoding="utf-8")).get(name.rpartition("-")[2], ["build"])
    with (place / f"{name}.log").open("a", encoding="utf-8") as log:
        log.write(json.dumps({"host": sys.argv[1], "args": sys.argv[2:], "again": HOST.again, "asked": asked, "worker": os.environ.get("NICODEEN_WORKER"),
                              "own": sorted(key for key in os.environ if key.startswith("CLAUDE")), "pid": os.getpid()}) + "\n")
    attempt = len((place / f"{name}.log").read_text(encoding="utf-8").splitlines())
    HOST.begin()
    said = globals()[plays[:attempt][-1]](Section(page))
    HOST.end(said if isinstance(said, str) else "")


if __name__ == "__main__":
    main()
