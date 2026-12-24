"""How easily an agent finds its way: past changes replayed as searches, what held them up, and what was not looked at."""

import json
import re
from types import SimpleNamespace

import pytest

from forge_test_helpers import load_zagrosi_module, run_raw
from test_undo import git, write

INVOICES = '''"""Invoices: what a customer owes and when to say so."""


def total(invoice):
    return sum(line.price for line in invoice.lines)


def remind(customer, invoice):
    return f"{customer}: invoice {invoice} is due"
'''
STOCK = '''"""Stock: what lies in the warehouse."""


def reserve(item, count):
    return item.free >= count
'''
MAIL = '''"""Letters to customers."""


def send(address, text):
    return address, text
'''


@pytest.fixture(scope="module")
def forge():
    return load_zagrosi_module()


def commit(root, files, message, author="Ada <ada@example.com>"):
    write(root, files)
    git(root, "add", "-A")
    git(root, "commit", "-qm", message, "--author", author)


@pytest.fixture
def shop(tmp_path):
    root = (tmp_path / "shop").resolve()
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    commit(root, {"shop/invoices.py": INVOICES, "shop/stock.py": STOCK, "shop/mail.py": MAIL, "shop/version.py": 'VERSION = "1.0.0"\n',
                  "tests/test_invoices.py": "from shop.invoices import remind, total\n\n\ndef test_total(): ...\n", "README.md": "# Shop\n"}, "Open the shop")
    commit(root, {"shop/invoices.py": INVOICES.replace("is due", "is overdue") + "    # sent again after two weeks\n"}, "Remind customers of overdue invoices")
    commit(root, {"shop/stock.py": STOCK.replace("item.free >= count", "item.free - item.held >= count")}, "fix(warehouse): reserve only free items (#12)")
    commit(root, {"shop/mail.py": MAIL + '\n\nthingamajig = "wholesalers get theirs first"\n'}, "Give wholesalers a faster thingamajig")
    commit(root, {"shop/version.py": 'VERSION = "1.1.0"\n'}, "Release 1.1.0")
    commit(root, {"shop/version.py": 'VERSION = "1.1.1"\n'}, "Pin the version of the shop", "dependabot[bot] <bot@example.com>")
    commit(root, {"README.md": "# Shop\n\nReminders go out twice.\n"}, "Explain how reminders go out")
    return root


def ask(root, *args, code=0):
    run = run_raw("agent-ready", "--target-dir", str(root), *args)
    assert run.returncode == code, run.stdout + run.stderr
    return json.loads(run.stdout)


def test_past_changes_are_replayed_as_searches(shop):
    report = ask(shop)
    measure = report["measure"]
    assert (measure["changes"], measure["search"]["within"], measure["search"]["first"]) == (3, 2, 2)
    # Its words stand in the lines that the change itself brought, which nobody could have searched for.
    assert [(item["asked"], item["files"]) for item in measure["failed"]] == [("Give wholesalers a faster thingamajig", ["shop/mail.py"])]
    assert "none of its words" in measure["failed"][0]["why"]
    assert measure["left_out"] == {"edits no code that was there before": 2, "a release, a merge or housekeeping": 1, "made by a bot": 1}
    assert report["answer"].startswith("For 2 of the last 3 changes")
    assert ask(shop) == report


def test_what_floods_a_search_comes_first(shop):
    words = "remind customers of overdue invoices, reserve only free items\n"
    write(shop, {f"shop/static/vendor/editor{number}.js": f"// {words}" + "var a = 1;\n" * 5000 for number in range(3)})
    git(shop, "add", "-A")
    git(shop, "commit", "-qm", "Add the editor")
    before = ask(shop)
    assert before["measure"]["search"]["within"] == 0
    first = before["obstacles"][0]
    assert (first["kind"], first["path"], first["files"], first["finds"]) == ("flood", "shop/static/vendor/", 3, 2)
    assert first["saves"] > 0 and ".ignore" in first["fix"]
    write(shop, {".ignore": "shop/static/vendor/\n"})
    after = ask(shop)
    assert after["measure"]["search"]["within"] == 2 and not [item for item in after["obstacles"] if item["kind"] == "flood"]


def test_it_says_what_it_did_not_look_at(shop):
    words = "# remind customers of overdue invoices\n"
    write(shop, {"shop/huge.py": words * 450_000, "shop/checker.py": words * 30_000})
    report = ask(shop)
    assert [item for item in report["not_looked_at"] if "shop/" in item] == ["shop/huge.py: over 16 MiB"]
    assert report["measure"]["search"]["first"] == 1  # The one of over a megabyte is read, and comes before the invoices.


def big(kinds, lines=130):
    """A file of functions that call one another within a family, the families taking turns."""
    rows = "".join(f"    total += {number}  # a line as long as the ones that people write\n" for number in range(lines))
    return "\n\n".join(f"def {kind}_{step}(total):\n{rows}    return {f'{kind}_{step - 1}(total)' if step else 'total'}\n" for step in range(6) for kind in kinds)


def test_a_file_too_big_for_one_read_is_listed_when_a_split_would_help(shop):
    kinds = ["receipt", "shelf", "parcel", "voucher"]
    commit(shop, {"shop/desk.py": big(kinds)}, "Open the desk")
    for kind in ("parcel", "voucher"):
        commit(shop, {"shop/desk.py": (shop / "shop/desk.py").read_text().replace(f"    return {kind}_4(total)", f"    total = whole_cents(total, {kind!r})\n    return {kind}_4(total)")},
               f"Round what a {kind} costs")
    report = ask(shop)
    first = report["obstacles"][0]
    assert (first["kind"], first["path"], first["helps"]) == ("big", "shop/desk.py", 2) and first["bytes"] > 100_000 and "--split shop/desk.py" in first["fix"]
    assert report["measure"]["with_fixes"]["within"] > report["measure"]["search"]["within"]
    late = next(item["why"] for item in report["measure"]["failed"] if "voucher" in item["asked"])
    assert late.startswith("its lines stand ") and late.endswith("into shop/desk.py")


def test_a_fix_is_listed_when_it_finds_more_or_saves_much(forge):
    def fix(path, saves, finds, helps=9):
        return forge.obstacles.Fix("flood", path, frozenset({path}), forge.code_search.Search([]), saves=saves, finds=finds, helps=helps)

    done = SimpleNamespace(search=None, changes=[], spent=1000)
    fixes = [fix("saves little", 40, 0), fix("finds one more", 20, 1), fix("saves much", 60, 0), fix("saves nearly nothing", 5, 3), fix("helps one odd commit", 90, 1, helps=1)]
    assert [item.path for item in forge.obstacles.worth(done, fixes)] == ["saves much", "finds one more"]


def test_code_that_moved_since_is_found_where_it_is_now(shop):
    commit(shop, {"shop/invoices.py": '"""Nothing here any more."""\n', "shop/billing/reminders.py": (shop / "shop/invoices.py").read_text()}, "Move the invoices")
    report = ask(shop)
    assert report["measure"]["search"]["within"] == 2
    commit(shop, {"shop/billing/reminders.py": '"""Gone."""\n'}, "Drop the reminders")
    report = ask(shop)
    assert report["measure"]["changes"] == 2 and report["measure"]["left_out"]["what it wrote is gone, or a tool wrote it"] == 1


def test_it_reads_what_agents_are_told(forge, shop):
    assert "agents-md writes" in run_raw("agent-ready", "--target-dir", str(shop), "--pretty").stdout
    commit(shop, {"package.json": '{"scripts": {"test": "node --test"}}', "AGENTS.md": "# Shop\n\nRun `npm run lint` first. See [the desk](desk.md).\n" + "Be kind.\n" * 220}, "Tell agents")
    told = ask(shop)["instructions"]
    assert told["files"] == ["AGENTS.md"] and [(item["kind"], item["line"]) for item in told["wrong"]] == [("broken-link", 3), ("no-such-command", 3)]
    assert told["long"] == [{"path": "AGENTS.md", "lines": 223}]
    write(shop, {"AGENTS.md": "# Shop\n" + "Be kind.\n" * 210})  # A few lines over the advised 200 are not worth a word.
    assert forge.agent_ready._instructions(shop, {"AGENTS.md"})["long"] == []


def test_files_changed_often_without_a_test_are_named(shop):
    tests = ask(shop)["tests"]
    assert [item["path"] for item in tests["none_found"]] == ["shop/mail.py", "shop/stock.py"]
    assert (tests["example"], tests["command"]) == ("tests/test_invoices.py", "python -m pytest tests/test_invoices.py")
    # A test that holds the file's name may be about it, and so may one that uses a name which the package passes on.
    commit(shop, {"tests/test_phone_and_mail.py": "def test_it(): ...\n", "shop/__init__.py": "from .stock import reserve\n"}, "Test the phone")
    assert ask(shop)["tests"]["none_found"] == []


def test_a_partial_clone_says_what_to_fetch(shop, tmp_path):
    git(shop, "config", "uploadpack.allowFilter", "true")
    git(tmp_path, "clone", "-q", "--filter=blob:none", shop.as_uri(), "partial")
    assert "git fetch --refetch --no-filter" in ask(tmp_path / "partial", code=1)["error"]


@pytest.mark.parametrize(("subject", "meets", "misses"), [
    ("fix(portal): show the user's OAuth2 tokens (#12)", ["getUser", "oauth_token", "OAuthClient"], ["portal", "show", "fix"]),
    ("[mail] Handle rate-limit errors in src/mail/send.py", ["RateLimit", "ratelimit", "errors"], ["mail", "send", "handle"]),
    ("feat!: parse GraphQL queries", ["parse_query", "GraphQL", "graphql"], ["feat"]), ("Make it work again", [], ["make", "work"])])
def test_the_words_somebody_would_search_for(forge, subject, meets, misses):
    words, stems = set(forge.request_words.asked(subject)), forge.request_words.stems
    assert [name for name in meets if words.isdisjoint(stems(name))] == [] and [name for name in misses if not words.isdisjoint(stems(name))] == []


@pytest.mark.parametrize(("path", "text", "made"), [
    ("a.go", "// Code generated by protoc-gen-go. DO NOT EDIT.\npackage a\n", True), ("A.cs", "\ufeff// <auto-generated />\nclass A {}\n", True), ("a_pb2.py", "# Generated by the protocol buffer compiler.\n", True),
    ("a.ts", "/* This file was automatically generated by the schema tool. */\n", True), ("dist/a.js", "var a;\n", True), ("vendor/a.php", "<?php\n", True), ("a.min.js", "var a;\n", True),
    ("a.js", "var a=1;" * 2000, True), ("docs/a.html", '<html><head><meta name="generator" content="x"></head></html>', True),
    ("a.rb", "# Dom ids are generated for each record\nclass A\nend\n", False), ("a.py", '"""Tell generated files from others."""\nMARK = "generated by"\n', False),
    ("vendors.py", "def vendors(): ...\n", False), ("shop/vendors/orders.py", "def order(): ...\n", False), ("migrations/0001_a.py", "class Migration: ...\n", False)])
def test_files_that_a_tool_wrote_are_told_from_others(forge, path, text, made):
    sources = forge.own_code.Sources({path}, forge.own_code._lent([path, "vendor/composer/installed.php", "vendor/a/composer.json"]))
    assert sources.add(path, forge.own_code._plain(text.encode())) is not made


def test_floods_are_named_by_folder_or_ending(forge):
    sources = forge.own_code.Sources()
    for path in ("db/1.Designer.cs", "db/2.Designer.cs", "db/one.cs", "web/lib/vendor/a/x.js", "web/lib/vendor/b/y.js", "web/app.js", "api/client.js"):
        sources.add(path, b"// Code generated by a tool. DO NOT EDIT.\n" if path != "db/one.cs" and path != "web/app.js" else b"class One {}\n")
    assert sorted((fix.path, len(fix.hides)) for fix in forge.obstacles.floods(sources, [])) == [("*.Designer.cs", 2), ("api/client.js", 1), ("web/lib/vendor/", 2)]


def test_what_people_wrote_among_generated_files_is_named(shop):
    page = '<html><head><meta name="generator" content="docs"></head><body>remind customers of overdue invoices, reserve only free items</body></html>\n'
    commit(shop, {**{f"site/{number}.html": page * 300 for number in range(20)}, "site/theme.js": "const colour = 1;\n", "site/CNAME": "shop.example\n", "site/start.md": "# Start\n"}, "Publish the pages")
    [flood] = ask(shop)["obstacles"]
    assert (flood["path"], flood["files"], flood["others"]) == ("site/", 20, ["site/theme.js", "site/CNAME", "site/start.md"])
    assert flood["fix"].startswith("Put /site/ into .ignore") and "no sign of that in site/theme.js, site/CNAME, site/start.md" in flood["why"]
    assert flood["but"] == "/site/*, !site/theme.js"


def test_a_file_far_down_can_stay_in_searches(shop, forge):
    write(shop, {".gitignore": forge.agent_ready._but("site/", "site/js/own/theme.js").replace(", ", "\n")})  # Which Git reads as rg does.
    assert git(shop, "check-ignore", "--no-index", "site/js/own/theme.js", "site/1.html", "site/js/a.js", "site/js/own/b.js").split() == ["site/1.html", "site/js/a.js", "site/js/own/b.js"]


def test_issue_titles_are_searched_as_well(forge, shop, monkeypatch, capsys):
    asked = []

    def gh(host, *args):
        asked.append(args)
        query = next(word for word in args if word.startswith("query="))
        titles = dict(zip(re.findall(r"(c[0-9a-f]{12}): object", query), ["A thing nobody can name", "Items are reserved twice", "Customers forget overdue invoices"]))
        return json.dumps({"data": {"repository": {name: {"associatedPullRequests": {"nodes": [{"closingIssuesReferences": {"nodes": [{"title": title}]}}]}} for name, title in titles.items()}}})

    monkeypatch.setattr(forge.pull_requests, "_gh", gh)
    git(shop, "remote", "add", "origin", "https://github.com/acme/shop")
    assert forge.entrypoint.main(["agent-ready", "--target-dir", str(shop), "--issues"]) == 0
    issues = json.loads(capsys.readouterr().out)["measure"]["issues"]
    assert (issues["changes"], issues["within"], issues["by_commit"]["within"]) == (3, 2, 2) and issues["answer"].startswith("3 of these changes closed an issue")
    assert len(asked) == 1 and "mutation" not in asked[0][-1]


@pytest.mark.parametrize(("subject", "routine"), [
    ("Release 1.2.0", True), ("release: v3", True), ("Merge branch 'main' into desk", True), ("Merged PR 12: totals", True), ("Revert \"Count the stock\"", True), ("Bump lodash from 4.1 to 4.2", True),
    ("docs: explain refunds", True), ("Address review comments", True), ("fix pr feedback", True), ("Sync with upstream", True), ("Update dependencies", True), ("chore(deps): pin the tools", True),
    ("Release reserved stock after an hour", False), ("Merge duplicate contacts of one customer", False), ("Fix comment count under an order", False), ("Sync calendars of the drivers", False),
    ("Revert button for an order that was sent", False), ("Version the price lists of wholesalers", False), ("Update snapshot when the stock changes", False)])
def test_only_what_asks_for_no_code_is_left_out(forge, subject, routine):
    assert bool(forge.past_changes.ROUTINE.search(subject)) is routine
