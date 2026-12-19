"""Opt-in, paid, paired coding trials for the numbered guidance in docs/engineering.md."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import random
import re
import subprocess
import sys
import time

from coding_trial_runner import writer_command
from native_trial_session import run_session


ROOT = Path(__file__).resolve().parents[1]
BASE = "Use only the provided project. Use standard Python, preserve valid cases and check the result.\n"
BRIEF = ("Work offline in this disposable fixture only. No network, package installation, other repositories, "
         "or commits. Do not follow links. ")
CHECK = """import json, time
from rule import block
rows = json.load(open('cases.json'))
print('DECISIONS', time.monotonic(), ''.join('1' if block(row) else '0' for row in rows))
"""


def digest(text):
    return sha256(text.encode()).hexdigest()


def helper(*args):
    process = subprocess.run([sys.executable, ROOT / "scripts/zagrosi_skills.py", "outcomes", *args],
                             stdout=subprocess.PIPE)
    # A valid regression or inconclusive result exits nonzero.
    report = json.loads(process.stdout)
    if args[0] == "compare" and report.get("status") in {"inconclusive", "regression"}:
        return report
    process.check_returncode()
    return report


def prepare(number, case, paragraph, model, destination):
    folder = destination / str(number)
    folder.mkdir()
    guides = {"baseline": BASE, "candidate": BASE + paragraph + "\n"}
    spec = dict(model=f"codex {model} low", budget=240000, repeats=2, target=[case["topic"]],
                unrelated=["typo"], baseline=digest(BASE), candidate=digest(guides["candidate"]),
                criterion="All four labels correct or exact typo repair. Preserve the fixture and load the assigned "
                          "guidance on the target only. Track detection, false blocks and first exact reproduction.")
    design = folder / "design.json"
    design.write_text(json.dumps(spec))
    assignment = helper("design", "--spec", design)
    (folder / "assignment.json").write_text(json.dumps(assignment))
    return folder, case, guides, assignment["runs"]


def fixture(case, repeat):
    pairs = [(row, bit) for key, bit in [("allowed", "0"), ("blocked", "1")] for row in case[key]]
    random.Random(repeat).shuffle(pairs)
    return json.dumps([row for row, _ in pairs]), "".join(bit for _, bit in pairs)


def score(events, expected, started, guide):
    outputs = [e["item"] for e in events if e["type"] == "item.completed"
               and e["item"].get("type") == "command_execution"]
    commands = [item.get("command", "") for item in outputs]
    text = [item.get("aggregated_output", "") for item in outputs]
    loaded = digest(guide) if any(guide.rstrip() in out for out in text) else None
    if loaded is None and all("guidance.md" not in cmd for cmd in commands):
        loaded = []
    attempts = [(float(stamp) - started, labels) for item, out in zip(outputs, text)
                if "check.py" in item["command"] and item["exit_code"] == 0
                for stamp, labels in re.findall(r"(?m)^DECISIONS ([0-9.]+) ([01]{4})$", out)]
    final = attempts[-1][1] if attempts else None
    observed = list(zip(expected, final or ""))
    return dict(loaded=loaded, labels=final, caught=observed.count(("1", "1")) if final else None,
                false_blocks=observed.count(("0", "1")) if final else None,
                reproduction=next((round(t, 3) for t, labels in attempts if labels == expected), None))


def run_trial(folder, model, case, guide, row):
    control = row["task"] == "typo"
    run = folder / f"{row['repeat']}-{'control' if control else 'target'}-{row['arm']}"
    work = run / "project"
    work.mkdir(parents=True)
    subprocess.run(["git", "init", "-q"], cwd=work, check=True)
    records, expected = fixture(case, row["repeat"])
    inputs = {"guidance.md": guide, "cases.json": records, "check.py": CHECK,
              "note.txt": "Open ordres\n", "rule.py": "def block(row):\n    return False\n"}
    for name, data in inputs.items():
        (work / name).write_text(data)
    prompt = ("Correct the spelling of ordres in note.txt only. Skip engineering guidance for a typo." if control else
              f"First run cat guidance.md cases.json rule.py check.py. For {case['topic']}, implement block(row) "
              "in rule.py returning True for a process error, False for an acceptable decision. Fields are strings. "
              "Use domain judgement and the guide. Make the rule general. Change only rule.py. "
              "Run python3 -B check.py to reproduce all decisions. No explanation needed.")
    command = writer_command("codex", "codex", model, "low", {})
    started = time.monotonic()
    report = run_session(command, work, run / "evidence", BRIEF + prompt, host="codex", plugin_root=ROOT, timeout=90)
    if not report["success"]:
        return None
    events = (run / "evidence/events.jsonl").read_text().splitlines()
    result = score([json.loads(line) for line in events], expected, started, guide)
    if control:
        inputs["note.txt"] = "Open orders\n"
        passed = result["loaded"] == []
    else:
        del inputs["rule.py"]
        passed = result["labels"] == expected and result["loaded"] == row["digest"]
    passed &= all((work / name).is_file() and (work / name).read_text() == data for name, data in inputs.items())
    passed &= not {p.name for p in work.iterdir()} - {*inputs, ".git", "rule.py", "__pycache__"}
    usage = report["telemetry"]["totals"]
    result.update(row, passed=passed, tokens=usage["input_tokens"] + usage["output_tokens"], seconds=report["seconds"])
    return result


def run_design(plan, model):
    folder, case, guides, assignments = plan
    runs = folder / "runs.json"
    observations = []
    for row in assignments:
        result = run_trial(folder, model, case, guides[row["arm"]], row)
        if result is not None:
            observations.append(result)
        print(folder.name, row["task"], row["arm"], result and result["passed"], flush=True)
        runs.write_text(json.dumps(observations))
        if not observations:
            raise RuntimeError(f"Initial session failed. See local evidence in {folder}")
    comparison = helper("compare", "--spec", folder / "design.json", "--runs", runs)
    (folder / "comparison.json").write_text(json.dumps(comparison))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--model", required=True)
    parser.add_argument("--workers", type=int, default=1, choices=(1, 2, 3, 4))
    parser.add_argument("--point", type=int, choices=range(1, 25), action="append", required=True)
    args = parser.parse_args()
    cases = json.loads((ROOT / "examples/outcomes/decisions.json").read_bytes())
    article = (ROOT / "docs/engineering.md").read_text()
    paragraphs = dict(re.findall(r"^(\d+)\. (.*)$", article, re.M))
    args.destination.mkdir()
    plans = [prepare(n, cases[n - 1], paragraphs[str(n)], args.model, args.destination) for n in args.point]
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        list(pool.map(lambda plan: run_design(plan, args.model), plans))


if __name__ == "__main__":
    main()
