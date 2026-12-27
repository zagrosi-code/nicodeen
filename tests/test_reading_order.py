"""The order and the parts in which `review-diff` shows a change, and what it leaves out by name."""
import json
import os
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
            self.record()

        def record(self):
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
        "package.json": '{\n  "name": "shop"\n}\n', "shop.cfg": "a = 1\n", "locales/de.json": rows("de", 900), "src/page.astro": "<p>Hello, whoever you are</p>\n", "e2e/pay.ts": "pay();\n"}
    shop.commit(before)
    shop.commit(after)
    reports = shop.parts()
    assert reports[0]["order"][0] == "1: database schema, sign-in or permissions, 2 files" and reports[0]["order"][-1] == "2-3: long, and data or written by a tool, 1 file"
    assert [(file["path"], file["why"]) for report in reports for file in report["files"] if file.get("piece", "1").startswith("1")] == [
        ("migrations/0002_drop.sql", "database schema"), ("src/auth/session.py", "sign-in or permissions"), ("src/small.py", "code"), ("src/page.astro", "code"),
        ("src/large.py", "code"), ("package.json", "dependencies"), ("shop.cfg", "settings and other files"), ("tests/test_small.py", "asks for less than before"),
        ("e2e/pay.ts", "tests"), ("tests/test_more.py", "tests"), ("docs/a.md", "docs"), ("locales/de.json", "long, and data or written by a tool")]


def test_code_that_dropped_a_check_comes_before_other_code(shop):
    guarded = "def total(cart):\n    if not isinstance(cart, list):\n        raise TypeError('list')\n    return cart.copy()\n"
    shop.commit({"src/total.py": guarded, "src/a.py": "A = 1\n"})
    shop.commit({"src/total.py": guarded.replace("    if not isinstance(cart, list):\n        raise TypeError('list')\n", ""), "src/a.py": "A = 2\n"})
    report = shop.review()
    assert [(file["path"], file["why"]) for file in report["files"]] == [("src/total.py", "a check may be gone"), ("src/a.py", "code")]
    assert "The list check at base line 2 was removed." in report["findings"][0]["reason"] and not {"part", "parts", "order", "next_command", "not_shown"} & report.keys()


def test_a_check_that_became_stricter_is_not_gone(shop):
    guarded = "def total(cart):\n    if not isinstance(cart, list):\n        raise TypeError('list')\n    return cart.copy()\n"
    shop.commit({"src/strict.py": guarded, "src/wide.py": guarded, "src/both.py": guarded.replace("if not", "if cart is None or not")})
    shop.commit({"src/strict.py": guarded.replace("if not", "if cart is None or not"), "src/wide.py": guarded.replace("cart, list", "cart, (list, tuple)"),
                 "src/both.py": guarded.replace("if not isinstance(cart, list)", "if cart is None")})
    said = {item["path"]: item["reason"].partition(".")[0] for item in shop.review()["findings"]}
    assert said == {"src/wide.py": "The list check at base line 2 is another one now", "src/both.py": "The list check at base line 2 was removed"}


def test_what_nobody_has_to_read_is_named_with_the_reason(shop):
    moved, secret = rows("moved", 30), "TOKEN=do-not-show"
    before = {"package-lock.json": "{}\n", "old/name.py": moved, "run.sh": "echo\n", "windows.txt": "a\r\nb\r\n", "third_party/kit.py": "A = 1\n", "old/tool.sh": rows("tool", 30)}
    after = {"package-lock.json": '{\n  "a": 1\n}\n', "old/name.py": None, "new/name.py": moved, "windows.txt": "a\nb\n", "third_party/kit.py": "A = 2\n",
             ".env.local": secret, "data.txt": b"\x00\x01", "huge.txt": "row\n" * 150_000, "empty.txt": "", "old/tool.sh": None, "bin/tool.sh": rows("tool", 30),
             "api.pb.go": "// Code generated by protoc-gen-go. DO NOT EDIT.\n\npackage api\n", "src/a.py": "A = 1\n"}
    shop.commit(before)
    outside = git_out(shop.root, "hash-object", "-w", "--stdin", stdin="/etc/hosts")
    shop.commit(after, ("update-index", "--chmod=+x", "run.sh", "bin/tool.sh"), ("update-index", "--add", "--cacheinfo", f"120000,{outside},docs/kit"))
    report = shop.review()
    assert [file["path"] for file in report["files"]] == ["src/a.py"] and secret not in json.dumps(report)
    assert sorted(report["not_shown"]) == [
        "1 file moved and otherwise the same: old/name.py → new/name.py", "1 file of more than 500,000 characters: huge.txt", "1 file that could not be read, such as a link out of the project: docs/kit",
        "1 file that may hold secrets: .env.local", "1 file without text: data.txt",
        "3 files written by a tool or taken from elsewhere, 9 lines: api.pb.go, third_party/kit.py, package-lock.json",
        "4 files without a changed line: empty.txt (new and empty), old/tool.sh → bin/tool.sh (a program now), run.sh (a program now), windows.txt (no longer with CRLF at its line ends)"]


def test_what_changed_beside_the_lines_is_said(shop):
    link = git_out(shop.root, "hash-object", "-w", "--stdin", stdin="a.py")
    shop.commit({"run.sh": "echo 1\n", "a.py": "A = 1\n", "bom.py": "A = 1\n", "end.py": "A = 1\n", "latin.php": "Größe = 1\n".encode("latin-1"), "ends.py": "A = 1\r\nB = 1\r\n",
                 "gone.py": "A = 1\n", "emptied.py": "B = 1\n", "old/tool.sh": rows("tool", 30), "real.py": "C = 1\n"}, ("update-index", "--chmod=+x", "run.sh"))
    shop.commit({"run.sh": "echo 2\n", "a.py": "A = 2\n", "bom.py": "\ufeffA = 2\n", "end.py": "A = 2", "latin.php": "Größe = 2\n".encode("latin-1"), "ends.py": "A = 2\nB = 1\n",
                 "gone.py": None, "emptied.py": "", "old/tool.sh": None, "bin/tool.sh": rows("tool", 30) + "last\n", "new.py": "D = 1\n"},
                ("update-index", "--chmod=-x", "run.sh"), ("update-index", "--chmod=+x", "bin/tool.sh"), ("update-index", "--add", "--cacheinfo", f"120000,{link},real.py"))
    report = shop.review()
    assert {file["path"]: file.get("state") for file in report["files"]} == {
        "run.sh": "no longer a program", "a.py": None, "bom.py": "with a byte order mark now", "end.py": "no longer with a line break at its end", "latin.php": None,
        "ends.py": "no longer with CRLF at its line ends", "gone.py": "gone", "emptied.py": "empty now", "bin/tool.sh": "a program now", "new.py": "new", "real.py": "a link now, no longer with a line break at its end"}
    assert patches([report])["latin.php"][1:] == ["-Größe = 1", "+Größe = 2"]


def test_what_only_the_disk_says_is_no_change(shop):
    """Git may end lines in CRLF there. Windows keeps no execute bits, and often a file with its target in place of a link."""
    link = git_out(shop.root, "hash-object", "-w", "--stdin", stdin="a.py").strip()
    shop.commit({"a.py": "A = 1\nB = 1\n", "run.sh": "echo 1\n", "same.txt": "C = 1\n"}, ("update-index", "--chmod=+x", "run.sh"), ("update-index", "--add", "--cacheinfo", f"120000,{link},link"))
    for name, value in {"core.autocrlf": "true", "core.fileMode": "false", "core.symlinks": "false", "diff.autoRefreshIndex": "false"}.items():
        git_out(shop.root, "config", name, value)
    shop.write({"a.py": "A = 2\r\nB = 1\r\n", "run.sh": "echo 2\n", "link": "run.sh"})
    os.utime(shop.root / "same.txt", (1, 1))
    report = shop.review("--base", "HEAD")
    assert "not_shown" not in report and {file["path"]: file["patch"] for file in report["files"] if "state" not in file} == {
        "a.py": "@@ -1,2 +1,2 @@\n-A = 1\n+A = 2\n B = 1", "run.sh": "@@ -1 +1 @@\n-echo 1\n+echo 2", "link": "@@ -1 +1 @@\n-a.py\n+run.sh"}


def test_who_still_imports_what_moved_or_is_gone_is_named(shop):
    """They did not change, so nobody would look at them."""
    def of(name):
        return f"def {name}():\n    return '{name}'\n" + rows(f"# {name}", 9)

    shop.commit({"shop/__init__.py": "", "shop/moved.py": of("moved"), "shop/dropped.py": of("dropped"), "shop/pack.py": of("pack"), "shop/right.py": of("right"), "shop/offered.py": of("offered"),
                 "shop/changed.py": of("changed"), "app.py": "import os\nfrom shop import moved\nimport shop.dropped as kit\nmoved.moved(), kit.dropped()\n", "ok.py": "from shop.right import right\nfrom shop import offered\nimport shop.pack\n",
                 "both.py": "import shop.dropped\n", "kit/__init__.py": "", "kit/helper.py": of("helper"), "kit/maybe.py": "import helper\n", "late.py": "from shop.changed import changed\nchanged()\n", "web/kit.ts": of("export const kit"), "web/app.ts": "import { kit } from './kit'\n",
                 "tsconfig.json": '{"compilerOptions": {"paths": {"@/*": ["./web/*"]}}}', "web/far.ts": "import { kit } from '@/kit'\n", "web/parts/index.ts": of("export const part"),
                 "web/parts/use.ts": "import { part } from '.'\n"})
    shop.commit({"shop/moved.py": None, "shop/new/moved.py": of("moved"), "shop/dropped.py": None, "both.py": None, "kit/helper.py": None, "shop/pack.py": None, "shop/pack/__init__.py": of("pack"), "shop/right.py": None,
                 "shop/new/right.py": of("right"), "shop/offered.py": None, "shop/__init__.py": "from shop.new.right import right as offered\n", "ok.py": "from shop.new.right import right\nfrom shop import offered\nimport shop.pack\n",
                 "shop/changed.py": None, "shop/new/changed.py": of("changed") + "LAST = 1\n", "web/kit.ts": None, "web/new/kit.ts": of("export const kit")})
    report = shop.review()
    named = {file["path"]: file.get("still_imported") for file in report["files"]}
    assert named == {"shop/new/moved.py": ["app.py:2"], "shop/dropped.py": ["app.py:3"], "shop/new/changed.py": ["late.py:1"], "web/new/kit.ts": ["web/app.ts:1", "web/far.ts:1"],
                     "shop/__init__.py": None, "ok.py": None, "shop/offered.py": None, "both.py": None, "kit/helper.py": None}
    assert not any("app.py" in place for row in report["impact"] for place in row.get("before", []))
    assert all(file["why"] == "still imported by its old name" for file in report["files"][:4])
    assert report["not_shown"] == ["2 files moved and otherwise the same: shop/pack.py → shop/pack/__init__.py, shop/right.py → shop/new/right.py"]
    shop.commit({"web/parts/index.ts": None})
    assert [file["still_imported"] for file in shop.review()["files"]] == [["web/parts/use.ts:1"]]
    shop.commit({"fast.py": of("fast"), "use.py": "import fast\nfrom shop import stars\n", "shop/stars.py": of("stars")})
    shop.commit({"fast.py": None, "fast.pyx": of("fast"), "shop/stars.py": None, "shop/new/stars.py": of("stars"), "shop/__init__.py": "from shop.new.stars import *\n"})
    assert not any("still_imported" in file for file in shop.review()["files"])


def test_a_test_that_moved_where_nothing_runs_it_is_shown(shop):
    test = "def test_a():\n    assert 1 == 1\n" + rows("# as", 9)
    shop.commit({"tests/test_old.py": test, "src/auth/check.py": rows("# was", 9), "a.py": "A = 1\n"})
    shop.commit({"tests/test_old.py": None, "attic/old_checks.py": test, "src/auth/check.py": None, "src/core/check.py": rows("# was", 9) + "last = 1\n"})
    assert [(file["path"], file["was"], file["why"]) for file in shop.review()["files"]] == [
        ("src/core/check.py", "src/auth/check.py", "sign-in or permissions"), ("attic/old_checks.py", "tests/test_old.py", "code, asks for less than before")]


def test_code_that_people_wrote_is_shown_whatever_its_folder_or_first_line_say(shop):
    """A marketplace calls its sellers `vendors`, and whoever writes `generated` on top of a file must not hide what else became of it."""
    paid = "def payout(vendor):\n    check(vendor)\n    return send(vendor)\n"
    lent = {"go/vendor/modules.txt": "# example.com/kit v1\n", "go/vendor/example.com/kit/kit.go": "package kit\n"}
    by_hand = {"nginx/redirects.map": "/old /new;\n", "prompts/system.txt": "Answer as a person would. " * 200 + "\n", "page.html": '<meta name="generator" content="kit">\n<p>Hello</p>\n'}
    shop.commit({"apps/vendor/views.py": paid, "src/pay.py": paid, "src/client.py": "# Code generated by paytool. DO NOT EDIT.\nA = 1\n", **lent})
    signed = "# Code generated by paytool. DO NOT EDIT.\n"
    unchecked = paid.replace("    check(vendor)\n", "")
    shop.commit({"apps/vendor/views.py": unchecked, "src/pay.py": signed + unchecked, "src/client.py": signed + "A = 2\n", "src/new.py": signed + "B = 1\n",
                 "go/vendor/example.com/kit/kit.go": "package kit // 2\n", **by_hand})
    report = shop.review()
    found = patches([report])
    assert found.keys() == {"apps/vendor/views.py", "src/pay.py", *by_hand} and all("-    check(vendor)" in found[name] for name in ("apps/vendor/views.py", "src/pay.py"))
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
        sorted(f"packages/{number}/settings.py → libs/{number}/settings.py" for number in range(30)))]


def test_every_file_that_is_not_shown_is_named_somewhere(shop):
    """The riskiest first. Where the first part has no room for them, the names come after the last patch."""
    names = {f"dist/chunk-{number:03}-{'x' * 60}.js" for number in range(400)} | {"dist/auth/login.js"}
    shop.commit({"src/a.py": "A = 1\n", **dict.fromkeys(names, "a\n")})
    shop.commit({"src/a.py": "A = 2\n", **dict.fromkeys(names, "b\n")})
    first, *later = shop.parts()
    row = "401 files written by a tool or taken from elsewhere, 802 lines: "
    assert first["not_shown"][0].startswith(f"{row}dist/auth/login.js, dist/chunk-000-") and first["not_shown"][0].endswith(" and 397 more")
    assert first["order"] == ["1: code, 1 file", "2-3: the names of all files that are not shown"] and not any(report["files"] for report in later)
    said = [name for report in later for told in report["not_shown"] for name in told.removeprefix(row).split(", ")]
    assert len(said) == 401 and set(said) == names


def test_what_a_tool_wrote_for_the_database_comes_after_what_people_wrote(shop):
    signed, long = "# Generated by Django 5.2 on 2026-12-01\n", rows("# field", 900)
    shop.commit({"src/a.py": "A = 1\n"})
    shop.commit({"src/a.py": "A = 2\n", "shop/migrations/0001_initial.py": signed + long, "shop/migrations/0002_price.py": signed + "price = 1\n", "drizzle/meta/0002_snapshot.json": long,
                 "db/migrate/0003_by_hand.sql": rows("-- field", 900)})
    order = [(file["path"], file["why"]) for report in shop.parts() for file in report["files"] if file.get("piece", "1").startswith("1")]
    assert order == [("shop/migrations/0002_price.py", "database schema"), ("db/migrate/0003_by_hand.sql", "database schema"), ("src/a.py", "code"),
                     *((name, "long, and data or written by a tool") for name in ("drizzle/meta/0002_snapshot.json", "shop/migrations/0001_initial.py"))]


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
    code, later = shop.run("review-diff", "--target-dir", str(shop.root), "--base", "HEAD", "--head", "topci")
    assert code == 1 and later["error"] == "topci names no commit here."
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
    shop.commit({"src/kit.py": kit.replace("return 1", "return 2").replace(f"def {names[59]}():\n    return 2\n", ""), "src/user_0.py": "A = 1\n"})
    [row] = [row for row in shop.review()["impact"] if row["symbol"] == names[59]]
    assert row["gone"] and row["before"] == ["src/user_0.py:1"] and len(row["callers"]) == 6
    page = "export const first = 1;\nexport const last = 1;\n"
    shop.commit({"web/kit.ts": page, "web/app.ts": "import { first, last } from './kit';\n"})
    shop.commit({"web/kit.ts": page.replace("last = 1", "last = 2")})
    assert [row["symbol"] for row in shop.review()["impact"]] == ["last", "first"]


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
    printed = "import sys; sys.stderr.buffer.write(('plain text ' * 60 + '┃ gröber 🪨 ' * 900).encode())"
    first = shop.review("--base", "HEAD~1", "--", sys.executable, "-c", printed)
    assert first["reproduction"]["diagnostic"].endswith("┃ gröber 🪨 ") and 2200 < len(json.dumps(first["reproduction"]["diagnostic"])) <= 2400 and len(first["findings"]) == 5 and first["findings"][-1]["reason"].endswith("So may 35 more functions here.")
    assert len(first["not_shown"]) == 4 and first["gaps"][-1].endswith(" more gaps.") and first["impact"] and len(shop.parts()) == first["parts"] > 5


def test_an_error_is_no_longer_than_an_answer(shop):
    outside = git_out(shop.root, "hash-object", "-w", "--stdin", stdin="/etc/hosts").strip()
    git_out(shop.root, "update-index", "--add", "--index-info", stdin="".join(f"120000 {outside}\tlink-out-of-the-project-{number}\n" for number in range(500)))
    shop.record()
    code, report = shop.run("review-diff", "--target-dir", str(shop.root), "--base", "HEAD", "--head", "HEAD")
    assert code == 1 and report["error"].startswith("Comparison incomplete. Skipped link link-out-of-the-project-0.") and report["error"].endswith(" more gaps.")


def test_what_was_found_in_a_file_takes_room_in_its_part(shop):
    guard = "    if not isinstance(cart, list):\n        raise TypeError('list')\n"
    names = [f"src/{'long' * 20}_{number}.py" for number in range(60)]
    shop.commit({name: f"def total(cart):\n{guard}    return cart.copy()\n" for name in names})
    shop.commit({name: "def total(cart):\n    return cart.copy()\n" for name in names})
    reports = shop.parts()
    assert sum(len(report["findings"]) for report in reports) == 60 and max(len(json.dumps([report["files"], report["findings"]])) for report in reports) <= 19_000


def test_the_page_says_what_is_in_the_parts_and_where_the_patches_are(shop, forge, capsys):
    kit = "def kit():\n    return 1\n" + rows("# as", 9)
    shop.commit({"src/kit.py": kit, "src/app.py": "from src.kit import kit\n", "yarn.lock": "a\n", "src/long.py": "A = 1\n"})
    shop.commit({"src/kit.py": None, "src/new/kit.py": kit, "yarn.lock": "b\n", "src/long.py": rows("# is", 900)})
    assert forge.entrypoint.main(["review-diff", "--target-dir", str(shop.root), "--base", "HEAD~1", "--pretty"]) == 0
    page = capsys.readouterr().out.splitlines()
    assert page[1:6] == ["Review of 3 changed files, part 1 of 3", "In the parts · 1: still imported by its old name, 1 file; 2-3: code, 1 file",
                         "Read in this order · src/new/kit.py (still imported by its old name)", "Still imported · src/kit.py in src/app.py:1",
                         "Not shown · 1 file written by a tool or taken from elsewhere, 2 lines: yarn.lock"]
    assert page[-1].startswith("The patches are in the JSON, without --pretty. The part after this one: ") and "--part 2" in page[-1]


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
    assert not order._weaker([order.File("Makefile", "", "test:\n" + "\tpytest\n" * 24_000, "A")])
    assert time.process_time() - begin < 12
