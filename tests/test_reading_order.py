"""The order and the parts in which `review-diff` shows a change, and what it leaves out by name."""
import json
import shlex
import sys
import time

import pytest
from forge_test_helpers import git_out, load_zagrosi_module

ANSWER = 30_000  # Characters past which Claude Code shows the start alone.
LICENCE = "# Copyright the shop's owners. You may use this file as the licence says.\n"


@pytest.fixture(scope="module")
def forge():
    return load_zagrosi_module()


@pytest.fixture
def shop(tmp_path, forge, capsys):
    """A project, what changes in it, and the answers about that."""

    class Shop:
        root = tmp_path / "my shop"

        def write(self, files):
            for name, text in files.items():
                path = self.root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                if text is None:
                    path.unlink()
                else:
                    path.write_bytes(text if isinstance(text, bytes) else text.encode())

        def commit(self, files, *also):
            self.write(files)
            git_out(self.root, "add", "-A")
            for args in also:
                git_out(self.root, *args)
            git_out(self.root, "-c", "user.name=Ada", "-c", "user.email=ada@example.invalid", "-c", "commit.gpgsign=false", "commit", "-qm", "change")

        def run(self, *args):
            code = forge.entrypoint.main(list(args))
            said = capsys.readouterr().out
            assert len(said) <= ANSWER
            return code, json.loads(said)

        def review(self, *args):
            code, report = self.run("review-diff", "--target-dir", str(self.root), *(args or ("--base", "HEAD~1", "--head", "HEAD")))
            assert code == 0, report
            return report

        def parts(self, *args):
            found = [self.review(*args)]
            while command := found[-1].get("next_command"):
                code, report = self.run(*shlex.split(command)[2:])
                assert code == 0, report
                found.append(report)
            assert [report.get("part", 1) for report in found] == [*range(1, found[0].get("parts", 1) + 1)]
            return found

    shop = Shop()
    shop.root.mkdir()
    git_out(shop.root, "init", "-q", "-b", "main")
    git_out(shop.root, "config", "core.autocrlf", "false")  # With it, Git on Windows sees no change where only line ends did.
    return shop


def rows(word, count=700):
    return "".join(f'{word} {number}: "as told", {number * 7919 % 1000}\n' for number in range(count))


def patches(reports):
    found = {}
    for file in (file for report in reports for file in report["files"]):
        found.setdefault(file["path"], []).extend(file["patch"].split("\n"))
    return found


def test_a_fault_in_the_last_file_is_read_first_and_no_line_is_left_out(shop):
    names = [*(f"docs/{name}.md" for name in "abc"), "src/a.py", "tests/test_a.py"]
    before = {name: rows("# was", 900) for name in names} | {"src/z.py": "def total(prices):\n    return sum(prices)\n"}
    after = {name: rows("# is", 900) for name in names} | {"src/z.py": "def total(prices):\n    return sum(prices[1:])\n"}
    shop.commit(before)
    shop.commit(after)
    reports = shop.parts()
    found = patches(reports)
    assert sum(len("\n".join(patch)) for patch in found.values()) > 200_000
    assert reports[0]["files"][0]["path"] == "src/z.py" and "+    return sum(prices[1:])" in found["src/z.py"]
    for name in names:
        for sign, side in (("-", before), ("+", after)):
            assert [line[1:] for line in found[name] if line.startswith(sign)] == side[name].splitlines(), name


def test_the_riskiest_comes_first_and_says_why(shop):
    test = "from src import small\n\n\ndef test_small():\n    assert small.one() == 1\n    assert small.two() == 2\n"
    before = {"docs/a.md": "Old\n", "tests/test_small.py": test, "tests/test_more.py": test}
    after = {
        "docs/a.md": "New\n", "tests/test_small.py": test.replace("    assert small.two() == 2\n", ""), "tests/test_more.py": test + "    assert small.three() == 3\n",
        "src/small.py": "def one():\n    return 1\n", "src/large.py": "".join(f"def f{number}():\n    return {number}\n" for number in range(9)),
        "src/auth/session.py": "".join(f"def g{number}():\n    return {number}\n" for number in range(9)), "migrations/0002_drop.sql": "DROP TABLE orders;\n",
        "package.json": "{}\n", "shop.cfg": "a = 1\n", "locales/de.json": rows("de", 900), "src/page.astro": "<p>Hello, whoever you are</p>\n", "e2e/pay.ts": "pay();\n"}
    shop.commit(before)
    shop.commit(after)
    reports = shop.parts()
    assert reports[0]["order"][0] == "1: database schema, sign-in or permissions, 2 files" and reports[0]["order"][-1] == "2-3: long, and neither code, tests nor docs, 1 file"
    assert [(file["path"], file["why"]) for report in reports for file in report["files"] if file.get("piece", "1").startswith("1")] == [
        ("migrations/0002_drop.sql", "database schema"), ("src/auth/session.py", "sign-in or permissions"), ("src/small.py", "code"), ("src/page.astro", "code"),
        ("src/large.py", "code"), ("package.json", "dependencies"), ("shop.cfg", "settings and other files"), ("tests/test_small.py", "asks for less than before"),
        ("e2e/pay.ts", "tests"), ("tests/test_more.py", "tests"), ("docs/a.md", "docs"), ("locales/de.json", "long, and neither code, tests nor docs")]


def test_code_that_dropped_a_check_comes_before_other_code(shop):
    guarded = "def total(cart):\n    if not isinstance(cart, list):\n        raise TypeError('list')\n    return cart.copy()\n"
    shop.commit({"src/total.py": guarded, "src/a.py": "A = 1\n"})
    shop.commit({"src/total.py": guarded.replace("    if not isinstance(cart, list):\n        raise TypeError('list')\n", ""), "src/a.py": "A = 2\n"})
    report = shop.review()
    assert [(file["path"], file["why"]) for file in report["files"]] == [("src/total.py", "a check is gone"), ("src/a.py", "code")]
    assert report["findings"][0]["path"] == "src/total.py" and not {"part", "parts", "order", "next_command", "not_shown"} & report.keys()


def test_what_nobody_has_to_read_is_named_with_the_reason(shop):
    moved, secret = rows("moved", 30), "TOKEN=do-not-show"
    before = {"package-lock.json": "{}\n", "old/name.py": moved, "run.sh": "echo\n", "windows.txt": "a\r\nb\r\n", "third_party/kit.py": "A = 1\n"}
    after = {"package-lock.json": '{\n  "a": 1\n}\n', "old/name.py": None, "new/name.py": moved, "windows.txt": "a\nb\n", "third_party/kit.py": "A = 2\n",
             ".env.local": secret, "data.txt": b"\x00\x01", "latin.txt": "Gr\xfc\xdfe".encode("latin-1"), "huge.txt": "row\n" * 150_000,
             "api.pb.go": "// Code generated by protoc-gen-go. DO NOT EDIT.\n\npackage api\n", "src/a.py": "A = 1\n"}
    shop.commit(before)
    shop.commit(after, ("update-index", "--chmod=+x", "run.sh"))
    report = shop.review()
    assert [file["path"] for file in report["files"]] == ["src/a.py"] and secret not in json.dumps(report)
    assert sorted(report["not_shown"]) == [
        "1 file moved and otherwise the same: old/name.py → new/name.py", "1 file of more than 500,000 characters: huge.txt", "1 file that may hold secrets: .env.local",
        "2 files that hold no text: data.txt, latin.txt",
        "2 files with no changed line, but another mode, link, encoding or line end, or empty: run.sh, windows.txt",
        "3 files written by a tool or taken from elsewhere, 9 lines: api.pb.go, package-lock.json, third_party/kit.py"]


def test_code_that_people_wrote_is_shown_whatever_its_folder_or_first_line_say(shop):
    """A marketplace calls its sellers `vendors`, and whoever writes `generated` on top of a file must not hide what else became of it."""
    paid = "def payout(vendor):\n    check(vendor)\n    return send(vendor)\n"
    lent = {"go/vendor/modules.txt": "# example.com/kit v1\n", "go/vendor/example.com/kit/kit.go": "package kit\n"}
    shop.commit({"apps/vendor/views.py": paid, "src/pay.py": paid, "src/client.py": "# Code generated by paytool. DO NOT EDIT.\nA = 1\n", **lent})
    signed = "# Code generated by paytool. DO NOT EDIT.\n"
    unchecked = paid.replace("    check(vendor)\n", "")
    shop.commit({"apps/vendor/views.py": unchecked, "src/pay.py": signed + unchecked, "src/client.py": signed + "A = 2\n", "src/new.py": signed + "B = 1\n",
                 "go/vendor/example.com/kit/kit.go": "package kit // 2\n"})
    report = shop.review()
    assert all("-    check(vendor)" in patch for patch in patches([report]).values()) and patches([report]).keys() == {"apps/vendor/views.py", "src/pay.py"}
    assert report["not_shown"] == ["3 files written by a tool or taken from elsewhere, 6 lines: go/vendor/example.com/kit/kit.go, src/client.py, src/new.py"]


def test_a_submodule_at_another_commit_is_named(shop):
    shop.commit({"a.py": "A = 1\n"})
    part = shop.root / "part"
    git_out(shop.root, "clone", "-q", ".", "part")
    shop.commit({"a.py": "A = 2\n"})
    named = ["1 submodule at another commit: part"]
    assert shop.review()["not_shown"] == named
    git_out(part, "-c", "user.name=Ada", "-c", "user.email=ada@example.invalid", "commit", "-q", "--allow-empty", "-m", "Go on")
    assert shop.review("--base", "HEAD")["not_shown"] == named
    git_out(shop.root, "add", "part")
    assert shop.review("--base", "HEAD")["file_count"] == 1


def test_a_file_that_moved_shows_what_changed_in_it_alone(shop):
    kept, copies = rows("kept", 60), {f"packages/{number}/settings.py": LICENCE + "A = 1\n" for number in range(30)}
    shop.commit({"old/orders.py": kept + "last = 1\n", "old/other.py": rows("other", 60)} | copies)
    shop.commit({"old/orders.py": None, "new/orders.py": kept + "last = 2\n", "old/other.py": None, "new/fresh.py": rows("fresh", 60)}
                | dict.fromkeys(copies) | {name.replace("packages", "libs"): text for name, text in copies.items()})
    report = shop.review()
    files = {file["path"]: file for file in report["files"]}
    assert files["new/orders.py"]["was"] == "old/orders.py" and files["new/orders.py"]["patch"].split("\n")[-2:] == ["-last = 1", "+last = 2"]
    assert files.keys() == {"new/orders.py", "new/fresh.py", "old/other.py"} and "was" not in files["new/fresh.py"]
    assert report["file_count"] == 33 and report["not_shown"] == ["30 files moved and otherwise the same: " + ", ".join(
        f"packages/{number}/settings.py → libs/{number}/settings.py" for number in (0, 1, 10, 11, 12)) + " and 25 more"]


def test_a_file_too_long_for_one_part_goes_on_at_the_right_lines(shop):
    old = rows("was", 1500).splitlines()
    new = [line.replace("was", "is") if number % 3 else line for number, line in enumerate(old)]
    shop.commit({"src/a.py": "\n".join(old), "src/b.py": "B = 1\n"})
    shop.commit({"src/a.py": "\n".join(new), "src/b.py": "B = 2\n"})
    reports = shop.parts()
    pieces = [file for report in reports for file in report["files"] if file["path"] == "src/a.py"]
    assert len(pieces) > 3 and [piece["piece"] for piece in pieces] == [f"{number} of {len(pieces)}" for number in range(1, len(pieces) + 1)]
    for piece in pieces:
        head, *lines = piece["patch"].split("\n")
        before, after = (int(side.split(",")[0]) - 1 for side in head.replace("@@", "").split()[0:2] for side in [side[1:]])
        for line in lines:
            if line[0] != "+":
                assert old[before] == line[1:]
                before += 1
            if line[0] != "-":
                assert new[after] == line[1:]
                after += 1


def test_the_parts_are_of_one_change(shop):
    shop.commit({"src/a.py": "A = 1\n", "src/b.py": "B = 1\n"})
    shop.write({"src/a.py": rows("# is", 900), "src/b.py": "B = 2\n"})
    report = shop.review("--base", "HEAD")
    assert report["order"] == [f"1-{report['parts']}: code, 2 files"]
    shop.write({"src/b.py": "B = 3\n"})
    code, later = shop.run(*shlex.split(report["next_command"])[2:])
    assert code == 1 and later["error"] == "The change is another one now than when you read its first part. Start again without --part and --digest."
    code, later = shop.run("review-diff", "--target-dir", str(shop.root), "--part", "99")
    assert code == 1 and later["error"] == f"This change has {report['parts']} parts."


def test_a_pull_request_is_another_change_once_its_base_took_a_part_of_it(shop):
    shop.commit({"src/a.py": "A = 1\n", "src/b.py": "B = 1\n"})
    shop.commit({"src/b.py": "B = 2\n"})
    shop.commit({"src/a.py": rows("# is", 900)})
    server = shop.root.parent / "server"
    git_out(shop.root, "clone", "-q", "--bare", ".", str(server))
    git_out(shop.root, "remote", "add", "origin", str(server))
    git_out(server, "update-ref", "refs/pull/7/head", "main")
    git_out(server, "update-ref", "refs/heads/main", "main~2")
    reports = shop.parts("--pr", "7", "--base", "main")
    assert patches(reports).keys() == {"src/a.py", "src/b.py"}
    git_out(server, "update-ref", "refs/heads/main", "refs/pull/7/head~1")
    code, later = shop.run(*shlex.split(reports[0]["next_command"])[2:])
    assert code == 1 and later["error"].startswith("The change is another one now")


def test_what_others_added_to_the_base_since_is_none_of_the_change(shop):
    shop.commit({"a.py": "A = 1\n", "b.py": "B = 1\n"})
    git_out(shop.root, "checkout", "-qb", "topic")
    shop.commit({"a.py": "A = 2\n"})
    git_out(shop.root, "checkout", "-q", "main")
    shop.commit({"b.py": "B = 2\n"})
    git_out(shop.root, "update-ref", "refs/remotes/origin/main", "main")
    git_out(shop.root, "checkout", "-q", "topic")
    git_out(shop.root, "branch", "-f", "main", "main~1")
    report = shop.review("--base", "main", "--head", "topic")
    assert [file["path"] for file in report["files"]] == ["a.py"] and "main here is 1 commit behind origin/main" in report["gaps"][1]


def test_an_answer_names_a_few_callers_and_says_how_many_more_there_are(shop):
    names = [f"price_of_a_very_long_name_{number}" for number in range(60)]
    kit = "".join(f"def {name}():\n    return 1\n" for name in names)
    users = {f"src/user_{number}.py": f"from src.kit import {', '.join(names)}\n" + "".join(f"{name}()\n" for name in names) for number in range(12)}
    shop.commit({"src/__init__.py": "", "src/kit.py": kit, **users})
    shop.commit({"src/kit.py": kit.replace("return 1", "return 2")})
    report = shop.review()
    first = report["impact"][0]
    assert first["symbol"] == names[0] and len(first["callers"]) == 6 and first["callers"][-1].endswith(" more")
    left = next(gap for gap in report["gaps"] if "`impact --file FILE --symbol NAME` lists it:" in gap)
    assert f"{names[len(report['impact'])]} in src/kit.py" in left


def test_no_answer_is_longer_than_a_host_shows(shop):
    """Not where all of it comes together: findings, callers, gaps, files left out and what a check printed, each with accents."""
    guard = "    if not isinstance(cart, list):\n        raise TypeError('list')\n"
    names = [f"überprüfe_die_bestellung_{number}" for number in range(40)]
    kit = "".join(f"def {name}(cart):\n{guard}    return cart.copy()\n" for name in names)
    users = {f"quelle/kunde_{number}.py": f"from quelle.kasse import {', '.join(names)}\n" + "".join(f"{name}([])\n" for name in names) for number in range(9)}
    shop.commit({"quelle/__init__.py": "", "quelle/kasse.py": kit, **users})
    unread = {f"quelle/änderung_{number}_ist_noch_nicht_fertig.py": f"def {number}(:\n" for number in range(90)}
    left_out = {f"übersetzung_{number}/{kind}": text for number in range(40) for kind, text in {"yarn.lock": "a\n", ".env.local": "A=1", "bild.txt": b"\0", "leer.txt": ""}.items()}
    shop.commit({"quelle/kasse.py": kit.replace(guard, ""), "doc/größe.md": "Größe\n" * 9000, **unread, **left_out})
    printed = "import sys; sys.stderr.buffer.write('┃ gröber '.encode() * 900)"
    first = shop.review("--base", "HEAD~1", "--", sys.executable, "-c", printed)
    assert first["reproduction"]["diagnostic"].endswith("┃ gröber ") and len(first["findings"]) == 5 and first["findings"][-1]["reason"].endswith("So may 35 more functions here.")
    assert len(first["not_shown"]) == 4 and first["gaps"][-1].endswith(" more gaps.") and first["impact"] and len(shop.parts()) == first["parts"] > 5


def test_a_long_line_shows_what_a_reader_can_use(shop):
    prose, picture = "So it goes on. " * 300, "data:image/png;base64," + "iVBORw0KGgo" * 9000
    shop.commit({"docs/a.md": f"{prose}old\n" * 9, "src/a.css": f"a {{ background: url({picture}) }}\n", "docs/b.md": "As told, " * 2000 + "old\n", "data.json": "[" + "1," * 9000 + "1]\n"})
    shop.commit({"docs/a.md": f"{prose}old\n" * 8 + f"{prose}new\n", "src/a.css": f"b {{ background: url({picture}) }}\n", "docs/b.md": "As told, " * 2000 + "new\n",
                 "data.json": "[" + "1," * 9000 + "2]\n"})
    reports = shop.parts()
    found = patches(reports)
    assert found["docs/a.md"][-1] == f"+{prose}new" and reports[0]["not_shown"] == ["1 file written by a tool or taken from elsewhere, 2 lines: data.json"]
    assert found["src/a.css"][-1] == f"+b {{ background: url(data:image/png;base64,{picture[22:122]}… 98,900 more characters …) }}"
    assert found["docs/b.md"][-1] == "+" + ("As told, " * 111)[:999] + "… 17,004 more characters"


@pytest.mark.parametrize("name, text", [("old mac.py", "first\rsecond\rthird\r"), ("my file.py", "first\r\nsecond\r\nthird\r\n"), ("[slug]/übung.py", "first\nsecond\nthird\n"), ("a.py", "\ufefffirst\nsecond\nthird")])
def test_names_and_line_ends_of_every_system(shop, name, text):
    shop.commit({name: text})
    shop.commit({name: text.replace("second", "Zweite")})
    [file] = shop.review()["files"]
    assert file == {"path": name, "why": "code", "patch": "@@ -1,3 +1,3 @@\n first\n-second\n+Zweite\n third"}


def test_the_work_grows_with_the_change_alone(forge):
    """Where every second line changed, `difflib` takes half a minute for as many lines, and so does comparing each file with each."""
    order, begin = forge.reading_order, time.process_time()
    old = [f"was {number}" if number % 2 else f"same {number}" for number in range(32_000)]
    file = order.File("a.py", "\n".join(old), "\n".join(line.replace("was", "is") for line in old))
    assert sum(line.startswith("+") for line in file.patch) == 16_000
    gone = {f"old/{number}.py": LICENCE + "".join(f"value_{number}_{row} = {row}\n" for row in range(40)) for number in range(3000)}
    moves = order._moves(gone, {name.replace("old", "new"): text + "last = 1\n" for name, text in gone.items()})
    assert moves == {name.replace("old", "new"): name for name in gone}
    assert time.process_time() - begin < 12
