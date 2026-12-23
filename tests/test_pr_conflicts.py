"""A merge held against both sides: what clashes, what a resolution lost, and that a good merge brings no finding."""

import base64
import json
import random
import subprocess

import pytest

from forge_test_helpers import run_raw
from test_undo import git, write

SHOP = {"shop.py": "import os\n\n\ndef total(rows):\n    result = sum(rows)\n    return result\n", "util.js": "const a = 1;\n"}
OURS = "\n\ndef tax(value):\n    result = value * RATE\n    return result\n"
THEIRS = "\n\ndef fee(value):\n    result = value + FLAT\n    return result\n"


def commit(root, name, files, *gone):
    write(root, files)
    if gone:
        git(root, "rm", "-q", *gone)
    git(root, "add", "-A")
    git(root, "commit", "-qm", name, "--allow-empty")


@pytest.fixture
def parted(tmp_path):
    """Two branches with a change each; `work` is checked out and `main` is to come in."""
    def build(ours, theirs, base=None, gone=((), ())):
        root = (tmp_path / "shop").resolve()
        write(root, base or SHOP)
        git(root, "init", "-q", "-b", "main")
        git(root, "add", "-A")
        git(root, "commit", "-qm", "first")
        git(root, "switch", "-qc", "work")
        commit(root, "ours", ours, *gone[0])
        git(root, "switch", "-q", "main")
        commit(root, "theirs", theirs, *gone[1])
        git(root, "switch", "-q", "work")
        return root
    return build


def merge(root, files=None, how=("merge", "--no-edit", "main")):
    """Merge, and settle what clashes with these files."""
    try:
        git(root, *how)
    except subprocess.CalledProcessError:
        assert files is not None
    write(root, files or {})


def conflicts(root, *args, code=0):
    run = run_raw("pr", "conflicts", "--target-dir", str(root), *(() if "--commit" in args else ("--base", "main")), *args)
    assert run.returncode == code, run.stdout + run.stderr
    return run.stdout if "--pretty" in args else json.loads(run.stdout)


def told(report):
    """Each finding: its kind, file, line and what it names."""
    rows = []
    for found in report["findings"]:
        parts = [(side["name"], kind, side[kind]) for side in found.get("sides", []) for kind in ("gone", "back") if side[kind]]
        parts += [(kind, found[kind]) for kind in ("dropped", "written") if found.get(kind)]
        rows.append((found["kind"], found["path"], found["line"], parts or found.get("lines") or found["text"]))
    return rows


def test_before_the_merge_it_shows_both_sides_whole(parted):
    root = parted({"shop.py": SHOP["shop.py"] + OURS}, {"shop.py": SHOP["shop.py"] + THEIRS})
    before = [git(root, *command) for command in (("show-ref",), ("status", "--porcelain"), ("ls-files", "--stage"))]
    report = conflicts(root)
    [clash] = report["clashes"]
    assert report["state"] == "planned" and (clash["path"], clash["line"], clash["before"]) == ("shop.py", 7, [])
    # Git's usual view shows `return result` once, below the markers.
    assert [(side["name"], side["lines"][2:], [line.split(" ", 1)[1] for line in side["commits"]]) for side in clash["sides"]] == [
        ("work", OURS.splitlines()[2:], ["ours"]), ("main", THEIRS.splitlines()[2:], ["theirs"])]
    assert before == [git(root, *command) for command in (("show-ref",), ("status", "--porcelain"), ("ls-files", "--stage"))]
    shown = conflicts(root, "--pretty")
    assert "They clash in 1 place" in shown and "    |     result = value * RATE" in shown and "Next: Merge main" in shown


def test_a_merge_that_keeps_both_brings_no_finding(parted):
    root = parted({"shop.py": SHOP["shop.py"] + OURS, "util.js": "const a = 1;\nconst b = 2;\n"},
                  {"shop.py": SHOP["shop.py"] + THEIRS, "new.py": "import os\n"})
    merge(root, {"shop.py": SHOP["shop.py"] + THEIRS + OURS})
    report = conflicts(root)
    assert report["state"] == "settled" and not report["findings"] and report["kept"] == report["wrote"] == 8 and report["unmerged"] == ["shop.py"]
    git(root, "add", "-A")
    git(root, "commit", "-qm", "Merge branch 'main' into work")
    report = conflicts(root)
    assert not report["findings"] and not report["unmerged"] and report["next_action"].startswith("Nothing is lost.")
    # Later work on the branch says nothing about the merge.
    commit(root, "later", {"shop.py": "x = 1\n"})
    assert not conflicts(root)["findings"] and [side["name"] for side in conflicts(root)["sides"]] == ["work", "main"]
    assert not conflicts(root, "--commit", "HEAD~1")["findings"]


BODY = SHOP["shop.py"]


@pytest.mark.parametrize("ours, theirs, now, found", [
    # The line of one of two functions, though the other one has the same.
    (BODY + OURS, BODY + THEIRS, BODY + OURS.replace("    return result\n", "") + THEIRS,
     [("lost", "shop.py", 7, [("work", "gone", ["    return result"])])]),
    # Taking one side whole.
    (BODY + OURS, BODY + THEIRS, BODY + OURS, [("lost", "shop.py", 7, [("main", "gone", THEIRS.splitlines()[2:])])]),
    # What one side took out is back.
    (BODY + OURS, "import os\n", BODY + OURS, [("lost", "shop.py", 2, [("main", "back", BODY.splitlines()[3:])])]),
    # A line that neither side touched.
    (BODY + OURS, "import re\n" + BODY, ("import re\n" + BODY + OURS).replace("import os\n", ""), [("lost", "shop.py", 1, [("dropped", ["import os"])])]),
    # Both sides brought the same function, and it stands twice.
    (BODY + OURS, OURS.lstrip() + "\n\n" + BODY, OURS.lstrip() + "\n\n" + BODY + OURS, [("twice", "shop.py", 1, [1, 14])]),
    (BODY + OURS, BODY + THEIRS, BODY + THEIRS + OURS + "DEBUG = True\n", [("written", "shop.py", 7, [("written", ["DEBUG = True"])])]),
    # One line that both changed, put together: nothing to look for.
    (BODY.replace("(rows)", "(rows, tax)"), BODY.replace("(rows)", "(rows, fee)"), BODY.replace("(rows)", "(rows, tax, fee)"),
     [("joined", "shop.py", 4, [("work", "gone", ["def total(rows, tax):", "    result = sum(rows, tax)"]),
                                ("main", "gone", ["def total(rows, fee):", "    result = sum(rows, fee)"]),
                                ("written", ["def total(rows, tax, fee):", "    result = sum(rows, tax, fee)"])])]),
    # Put together, but without what the other side brought in.
    (BODY.replace("sum(rows)", "sum(rows, 1)"), BODY.replace("sum(rows)", "max(rows)"), BODY.replace("sum(rows)", "sum(rows, 2)"),
     [("lost", "shop.py", 5, [("work", "gone", ["    result = sum(rows, 1)"]), ("main", "gone", ["    result = max(rows)"]),
                              ("written", ["    result = sum(rows, 2)"])])]),
    # Only indented anew.
    (BODY + OURS, BODY + THEIRS, BODY + OURS + THEIRS.replace("\n", "\n  ").rstrip() + "\n", []),
])
def test_what_a_resolution_lost(parted, ours, theirs, now, found):
    root = parted({"shop.py": ours}, {"shop.py": theirs})
    merge(root, {"shop.py": now})
    report = conflicts(root)
    assert told(report) == found
    lost = [finding for finding in report["findings"] if finding["kind"] == "lost"]
    assert report["wrote"] - report["kept"] == sum(side["lost"] for finding in lost for side in finding["sides"])
    assert ("Nothing is lost" in report["next_action"]) == (all(kind == "joined" for kind, *_ in found))


def test_one_closing_bracket_for_two_functions(parted):
    """Git's usual markers leave the shared bracket below them, and taking out the markers leaves it for one function of two."""
    start = "class Shop {\n  total() {\n    return 1;\n  }\n"
    ours, theirs = ("  {}() {{\n    return {};\n  }}\n".format(*row) for row in (("tax", 2), ("fee", 3)))
    root = parted({"shop.js": start + ours + "}\n"}, {"shop.js": start + theirs + "}\n"}, base={"shop.js": start + "}\n"})
    merge(root, {})
    text = (root / "shop.js").read_text(encoding="utf-8")
    assert conflicts(root)["state"] == "open" and "still hold conflict markers" in conflicts(root)["next_action"]
    write(root, {"shop.js": "".join(line for line in text.splitlines(True) if line[:7] not in ("<<<<<<<", "=======", ">>>>>>>"))})
    report = conflicts(root)
    assert told(report) == [("brackets", "shop.js", None, "1 } missing, or 1 { too many")] and report["kept"] == report["wrote"]
    write(root, {"shop.js": start + ours + theirs + "}\n"})
    assert not conflicts(root)["findings"]


def test_code_that_moved_to_another_file_is_not_lost(parted):
    root = parted({"money.py": "def total(rows):\n    result = sum(rows)\n    return result\n", "shop.py": "import os\n"},
                  {"shop.py": BODY.replace("sum(rows)", "sum(rows) + shipping(rows)")})
    merge(root, {"shop.py": "import os\n", "money.py": "def total(rows):\n    result = sum(rows) + shipping(rows)\n    return result\n"})
    assert told(conflicts(root)) == [("joined", "money.py", 1, [("work", "gone", ["    result = sum(rows)"]),
                                                                ("written", ["    result = sum(rows) + shipping(rows)"])])]


def test_a_finished_rebase_and_one_that_waits(parted):
    root = parted({"shop.py": BODY + OURS}, {"shop.py": BODY + THEIRS})
    old = git(root, "rev-parse", "HEAD").strip()
    merge(root, {}, how=("rebase", "main"))
    report = conflicts(root)
    assert report["state"] == "open" and [side["name"].split(" ")[0] for side in report["sides"]] == ["what", old[:12]]
    write(root, {"shop.py": BODY + THEIRS + OURS.replace("    return result\n", "")})
    assert [kind for kind, *_ in told(conflicts(root))] == ["lost"]
    git(root, "add", "-A")
    git(root, "-c", "core.editor=true", "rebase", "--continue")
    report = conflicts(root, "--before", old)
    assert told(report) == [("lost", "shop.py", 7, [("work before", "gone", ["    return result"])])]
    assert "--before" in conflicts(root, code=1)["error"]


@pytest.mark.parametrize("how, sides", [(("cherry-pick", "main"), ["work", "theirs"]), (("revert", "--no-edit", "HEAD~1"), ["work", "the revert of"])])
def test_a_commit_that_is_carried_over(parted, how, sides):
    root = parted({"shop.py": BODY + OURS}, {"shop.py": BODY + THEIRS})
    if how[0] == "revert":
        commit(root, "more", {"shop.py": BODY + OURS.replace("RATE", "RATE * 2")})
    merge(root, {}, how=how)
    write(root, {"shop.py": BODY + OURS})
    report = conflicts(root)
    assert all(part in side["name"] for part, side in zip(sides, report["sides"])) and any(kind == "lost" for kind, *_ in told(report))


@pytest.mark.parametrize("ours, theirs, gone, leads", [
    ({"shop.py": "import os\n\n\ndef grand_total(rows):\n    return sum(rows)\n"}, {"cart.py": "from shop import total\n\nprint(total([1]))\n"}, (),
     [("gone", "total", "work", "main", ["cart.py:1", "cart.py:3"])]),
    # A new parameter that a caller must give, and one that may be left out.
    ({"shop.py": BODY.replace("(rows):", "(rows, currency):")}, {"cart.py": "import shop\n\nshop.total([1])\n"}, (),
     [("changed", "total", "work", "main", ["cart.py:3"])]),
    ({"shop.py": BODY.replace("(rows):", "(rows, currency='EUR', *more):")}, {"cart.py": "import shop\n\nshop.total([1])\n"}, (), []),
    ({"src/util.js": "const a = 1;\n"}, {"cart.js": "import { a } from './util';\n"}, ("util.js",), [("moved", "util.js", "work", "main", ["cart.js:1"])]),
    # Another file that the import may mean, and one with only the same name.
    ({"util.ts": "const a = 1;\n"}, {"cart.js": "import { a } from './util';\n"}, ("util.js",), []),
    ({"src/util.js": "const a = 1;\n"}, {"cart.js": "import { a } from 'lib/util';\n"}, ("util.js",), []),
    ({"db/0007_tax.sql": "select 1;\n"}, {"db/0007_fee.sql": "select 2;\n"}, (), [("number", "0007", "work", "main", ["db/0007_fee.sql:1"])]),
    # A name in a comment or a string counts on nothing.
    ({"shop.py": "import os\n"}, {"cart.py": "# total(rows) was here\nprint('call total(rows)')\n"}, (), []),
])
def test_what_merges_cleanly_and_breaks(parted, ours, theirs, gone, leads):
    root = parted(ours, theirs, gone=(gone, ()))
    report = conflicts(root)
    assert not report["clashes"] and [(lead["kind"], lead["name"], lead["by"], lead["used_by"], lead["used_at"]) for lead in report["leads"]] == leads
    assert ("without a clash" in report["next_action"]) == (not leads)
    merge(root)
    assert [lead["kind"] for lead in conflicts(root)["leads"]] == [lead[0] for lead in leads]
    if leads:
        shown = conflicts(root, "--pretty")
        assert "No clash for Git, but look at these" in shown and leads[0][4][0] in shown


def test_files_that_no_one_merges_by_hand(parted):
    lock = "".join(f'"part-{number}": "1.0.{number}"\n' for number in range(9))
    ours, theirs = ({"package-lock.json": lock.replace("1.0.4", f"1.{number}.4"), "logo.png": b"\0%d" % number} for number in (1, 2))
    root = parted(ours, theirs, base=SHOP | {"package-lock.json": lock, "logo.png": b"\0"})
    report = conflicts(root)
    assert report["generated"] == ["package-lock.json"] and report["one_of_two"] == ["logo.png"] and not report["clashes"]
    assert report["clashing"] == ["logo.png", "package-lock.json"] and report["next_action"].startswith("Merge main")
    merge(root, {"package-lock.json": lock})
    report = conflicts(root)
    assert not report["findings"] and report["unmerged"] == ["logo.png", "package-lock.json"]
    assert "a tool writes them" in conflicts(root, "--pretty") and "only one version can stay" in conflicts(root, "--pretty")


def test_one_side_deleted_what_the_other_changed(parted):
    root = parted({"shop.py": BODY + OURS}, {}, gone=((), ("shop.py",)))
    assert "deleted in main" in conflicts(root)["other_clashes"][0]
    merge(root, {})
    git(root, "rm", "-qf", "shop.py")
    assert told(conflicts(root)) == [("lost", "shop.py", None, [("work", "gone", OURS.splitlines()[2:])])]


@pytest.mark.parametrize("size", [121, 1200])
def test_no_line_of_a_key_is_shown(parted, size):
    """Both sides share its header and footer, which stand outside the clash."""
    def pem(seed):
        body = base64.encodebytes(random.Random(seed).randbytes(size)).decode().replace("\n", "")
        return "\n".join(["-----BEGIN " + "PRIVATE KEY-----", *(body[at:at + 64] for at in range(0, len(body), 64)), "-----END " + "PRIVATE KEY-----\n"])

    keys = [pem(seed) for seed in range(3)]
    root = parted({"dev.pem": keys[1]}, {"dev.pem": keys[2]}, {**SHOP, "dev.pem": keys[0]})
    for state, files in (("planned", None), ("open", {}), ("settled", {"dev.pem": keys[1]})):
        if files is not None:
            merge(root, files) if state == "open" else write(root, files)
        said = json.dumps(report := conflicts(root)) + conflicts(root, "--pretty")
        assert report["state"] == state and "[REDACTED]" in said and not [line for key in keys for line in key.split("\n")[1:-2] if line in said]


def test_text_from_the_repository_is_shown_safely(parted):
    key = "sk_" + "live_" + "4242abcdefghijklmnop42"
    root = parted({"shop.py": f"{BODY}KEY = '{key}'\nCLEAR = '\x1b[2J'\n"}, {"shop.py": BODY + THEIRS})
    merge(root, {"shop.py": BODY + THEIRS})
    shown = conflicts(root, "--pretty")
    assert key not in shown and key not in json.dumps(conflicts(root)) and "\x1b" not in shown and "CLEAR" in shown


@pytest.mark.parametrize("args, said", [(("--base", "gone"), "gone names no commit here"), (("--commit", "main"), "is no merge of two branches"),
                                        (("--base", "alone"), "share no history")])
def test_what_it_cannot_compare(parted, args, said):
    root = parted({"shop.py": BODY + OURS}, {"shop.py": BODY + THEIRS})
    git(root, "switch", "-q", "--orphan", "alone")
    commit(root, "alone", {"a.txt": "a\n"})
    git(root, "switch", "-qf", "work")
    assert said in conflicts(root, *args, code=1)["error"]


@pytest.mark.parametrize("seed", range(8))
def test_random_merges(parted, seed):
    """What Git merges cleanly brings no finding, and a line of either side that is taken out afterwards is named."""
    chance = random.Random(seed)

    def function(name):
        body = "".join(f"    {chance.choice('abcd')}{number} = {chance.choice(['load', 'save'])}({chance.randint(0, 99)})\n"
                       for number in range(chance.randint(1, 3)))
        return f"def {name}(rows):\n{body}    return result\n\n\n"

    start = [function(f"start_{number}") for number in range(12)]

    def side(mine, name):
        """Changes in this side's own functions, so that nothing clashes."""
        parts = list(start)
        for index in mine:
            new = function(f"{name}_{index}")
            parts[index] = chance.choice(["", new, parts[index].replace("(rows)", f"(rows, {name}_{index})"), parts[index] + new])
        return "".join(parts)

    root = parted({"shop.py": side((1, 2, 8), "ours")}, {"shop.py": side((5, 11), "theirs")}, base={"shop.py": "".join(start)})
    merge(root)
    report = conflicts(root)
    assert not report["findings"] and report["kept"] == report["wrote"]
    text = (root / "shop.py").read_text(encoding="utf-8").splitlines(True)
    mine = [index for index, line in enumerate(text) if "ours_" in line or "theirs_" in line]
    if mine:
        line = text.pop(chance.choice(mine))
        write(root, {"shop.py": "".join(text)})
        assert line.rstrip() in [gone for found in conflicts(root)["findings"] for part in found["sides"] for gone in part["gone"]]
