"""What an upgrade plan says of the packages around the one that moves: who holds it, what goes with it, what it newly needs, and what no command can move."""

import pytest
from forge_test_helpers import SCRIPT
from package_fixtures import (
    PYTHON,
    Desk,
    edits,
    flaw,
    made,
    made_for_python,
    npm_lock,
    step_of,
    uv_lock,
)
from runtime_support import load_runtime

TWO = {"1.0.0": "2020-01-01", "2.0.0": "2026-01-01"}
THREE = {**TWO, "3.0.0": "2026-06-01"}
NEVER, ALREADY = "no newer version of it fits yet", "that is so with the version in use too, so nothing changes for it"


@pytest.fixture(scope="module")
def forge():
    return load_runtime(SCRIPT)


@pytest.fixture
def desk(forge, tmp_path, monkeypatch, capsys):
    return Desk(forge, tmp_path, monkeypatch, capsys)


@pytest.fixture
def step(desk):
    return step_of(desk)


def shop(desk, *names, has=None, asks=None, **more):
    """A project that asks for these packages, all of them at 1.0.0 unless `has` says more."""
    versions = {**dict.fromkeys(names, "1.0.0"), **(has or {})}
    manifest = {"name": "shop", "license": "MIT", "dependencies": {name: f"^{versions[name]}" for name in names}, **more}
    desk.write({"package.json": manifest, "package-lock.json": npm_lock(manifest, versions, asks)})


def beside(name, versions, peers, records=None):
    """The answers about a package whose versions ask for these packages beside them."""
    return made(name, {number: (at, {"peerDependencies": peers[number]} if number in peers else {}) for number, at in versions.items()}, records)


ONE = {"1.0.0": {"helper": "^1"}}


def test_a_step_that_another_package_refuses_gets_no_command(desk):
    """npm refuses to lock it, and whoever forces it runs what nobody answers for."""
    shop(desk, "helper", "gadget")
    answers = made(versions=TWO) | beside("gadget", {"1.0.0": "2020-01-01", "1.1.0": "2026-01-01"}, {**ONE, "1.1.0": {"helper": "^1"}})
    report = desk("upgrade", "helper", answers=answers)
    holder = {"package": "npm:gadget", "has": "1.0.0", "range": "^1", "ready": None, "when": NEVER}
    assert report["steps"] == [] and report["target"] == "1.0.0" and report["held_back"] == [{"to": "2.0.0", "published": "2026-01-01", "held_by": [holder]}]
    assert "Tell the user" in report["next_action"] and "`packages upgrade helper --to 2.0.0`" in report["next_action"] and "newest version" not in report["next_action"]
    text = desk("upgrade", "helper", answers=answers, text=True)
    assert "npm:helper 1.0.0: no step to take\n" in text and f"Held back: 2.0.0, published 2026-01-01\n  held by npm:gadget 1.0.0, which works with ^1: {NEVER}\n" in text
    forced, = desk("upgrade", "helper", "--to", "2", answers=answers)["steps"]
    assert forced["holders"] == [holder] and edits(forced) == [("helper", "^1.0.0", "^2.0.0")]


@pytest.mark.parametrize("at,entry,why", [("2026-02-01", {"deprecated": "broken"}, "its publisher advises against it"), ("2026-12-24", {}, "it came out less than a day ago"),
                                          ("2026-02-01", {"engines": {"node": ">=26"}}, "it needs Node >=26")])
def test_a_version_of_the_holder_that_is_none_to_move_to_is_named(desk, at, entry, why):
    shop(desk, "helper", "gadget", engines={"node": ">=20"})
    gadget = made("gadget", {"1.0.0": ("2020-01-01", {"peerDependencies": {"helper": "^1"}}), "2.0.0": (at, {"peerDependencies": {"helper": "^2"}, **entry})})
    row, = desk("upgrade", "helper", answers=made(versions=TWO) | gadget)["held_back"]
    assert row["held_by"][0]["when"] == f"2.0.0 fits, but {why}"


@pytest.mark.parametrize("later,to,passes,shut", [("^1 || ^3", ["3.0.0"], ["2"], []), ("^1 || ^2", ["2.0.0"], None, ["3.0.0"])])
def test_the_way_passes_a_line_that_others_refuse_and_ends_where_none_is_open(desk, later, to, passes, shut):
    shop(desk, "helper", "gadget")
    answers = made(versions=THREE) | beside("gadget", TWO, {**ONE, "2.0.0": {"helper": later}})
    report = desk("upgrade", "helper", answers=answers)
    assert [row["to"] for row in report["steps"]] == to and report["steps"][0].get("passes") == passes and [row["to"] for row in report["held_back"]] == shut
    assert ("What is held back" in report["next_action"]) == bool(shut) and report["steps"][0]["holders"][0]["when"] == "before this step"
    assert "2.0.0 fits, move it before this step with `packages upgrade gadget --to 2.0.0`" in desk("upgrade", "helper", answers=answers, text=True)


def test_who_refuses_the_version_in_use_as_well_holds_nothing(desk):
    shop(desk, "helper", "gadget", has={"helper": "2.0.0"})
    answers = made(versions=THREE) | beside("gadget", {"1.0.0": "2020-01-01"}, ONE)
    row, = desk("upgrade", "helper", answers=answers)["steps"]
    assert row["to"] == "3.0.0" and [holder["when"] for holder in row["holders"]] == [ALREADY]
    text = desk("upgrade", "helper", answers=answers, text=True)
    assert "  not made for the version in use either, so nothing changes for gadget\n" in text and "held by" not in text


@pytest.mark.parametrize("web,held", [({"helper": "^1.0.0"}, False), ({"helper": "^1.0.0", "gadget": "^1.0.0"}, True)])
def test_another_part_of_a_workspace_keeps_its_own_copy(desk, web, held):
    """npm gives `gadget` in the one part the old `helper`, whatever the other part asks for."""
    root, parts = {"name": "shop", "workspaces": ["apps/*"]}, {"web": {"name": "web", "dependencies": web}, "admin": {"name": "admin", "dependencies": {"gadget": "^1.0.0"}}}
    lock = npm_lock(root, {"helper": "1.0.0", "gadget": "1.0.0"})
    lock["packages"] |= {f"apps/{name}": part for name, part in parts.items()}
    desk.write({"package.json": root, "package-lock.json": lock, **{f"apps/{name}/package.json": part for name, part in parts.items()}})
    report = desk("upgrade", "helper", answers=made(versions=TWO) | beside("gadget", {"1.0.0": "2020-01-01"}, ONE))
    assert (len(report["steps"]), len(report["held_back"])) == ((0, 1) if held else (1, 0)) and (held or "holders" not in report["steps"][0])


@pytest.mark.parametrize("later,ready", [({"1.5": ["helper>=2,<3"], "2.0": ["helper>=3"]}, "1.5"), ({"1.5": ["helper<2"], "2.0": ["helper>=3"]}, None)])
def test_every_line_of_a_python_holder_is_asked_about(desk, later, ready):
    """The newest one may ask for more than the step gives, and an older one still fit."""
    desk.write({"pyproject.toml": PYTHON % '"helper>=1,<2", "client>=1,<2"', "uv.lock": uv_lock(helper="1.0", client="1.0")})
    answers = made_for_python("helper", {"1.0": "2020-01-01", "2.0": "2026-01-01"})
    report = desk("upgrade", "helper", answers=answers | made_for_python("client", {"1.0": ("2020-01-01", ["helper<2"]), **{number: ("2026-01-01", needs) for number, needs in later.items()}}))
    assert [row["ready"] for row in (report["steps"] or [{"holders": report["held_back"][0]["held_by"]}])[0]["holders"]] == [ready] and bool(report["steps"]) == bool(ready)


def test_what_fits_only_together_moves_in_the_same_step(desk):
    shop(desk, "helper", "gadget", "base")
    peers = {**ONE, "2.0.0": {"helper": "^2", "base": "^2"}}
    answers = made(versions=TWO) | beside("gadget", TWO, peers) | made("base", TWO)
    row, = desk("upgrade", "helper", answers=answers)["steps"]
    assert row["along"] == {"gadget": "2.0.0", "base": "2.0.0"} and [name for name, _, _ in edits(row)] == ["helper", "gadget", "base"]
    assert row["holders"] == [{"package": "npm:gadget", "has": "1.0.0", "range": "^1", "ready": "2.0.0", "when": "together with this step"}]
    assert [(need["package"], need["for"], need["when"]) for need in row["needs"]] == [("npm:base", "gadget", "together with this step")]
    assert "which works with ^1: 2.0.0 fits, move it together with this step\n" in desk("upgrade", "helper", answers=answers, text=True)
    bad = answers | beside("gadget", TWO, peers, flaw("gadget", "2.0.0", known="MAL-2026-1"))
    why = "2.0.0 fits, but OSV lists it as malware"
    assert [holder["when"] for holder in desk("upgrade", "helper", "--fresh", answers=bad)["held_back"][0]["held_by"]] == [why]
    row, = desk("upgrade", "helper", "--to", "2", answers=bad)["steps"]  # What gadget alone would need stays as well.
    assert "along" not in row and edits(row) == [("helper", "^1.0.0", "^2.0.0")] and [holder["when"] for holder in row["holders"]] == [why]


def test_the_types_of_all_that_moves_go_along_and_all_uses_are_listed(desk):
    """`@types/react-dom` belongs to `react-dom`, which moves with `react`."""
    shop(desk, "helper", "gadget", "@types/gadget")
    desk.write({"app.ts": 'import { one } from "helper";\nimport { two } from "gadget/client";\n', "types.ts": 'import type { Three } from "@types/gadget";\n'})
    mine = {number: (at, {"repository": "acme/helper"}) for number, at in TWO.items()}
    report = desk("upgrade", "helper", answers=made(versions=TWO) | made("gadget", mine) | made("@types/gadget", {"1.0.0": "2020-01-01", "2.0.5": "2026-02-01"}))
    assert report["steps"][0]["along"] == {"gadget": "2.0.0", "@types/gadget": "2.0.5"} and [row["module"] for row in report["uses"]["modules"]] == ["gadget/client", "helper"]


YARN = {"yarn 4": '__metadata:\n  version: 8\n\n"helper@npm:^1.0.0":\n  version: 1.0.0\n  resolution: "helper@npm:1.0.0"\n  dependencies:\n    middle: "npm:^1.0.0"\n\n'
                  '"middle@npm:^1.0.0":\n  version: 1.0.0\n  resolution: "middle@npm:1.0.0"\n',
        "yarn 1": '# yarn lockfile v1\n\n\nhelper@^1.0.0:\n  version "1.0.0"\n  resolved "https://registry.yarnpkg.com/helper/-/helper-1.0.0.tgz#x"\n  dependencies:\n    middle "^1.0.0"\n\n'
                  'middle@^1.0.0:\n  version "1.0.0"\n  resolved "https://registry.yarnpkg.com/middle/-/middle-1.0.0.tgz#x"\n'}
PEER = made(versions={"1.0.0": "2020-01-01", "2.0.0": ("2026-01-01", {"peerDependencies": {"middle": "^1.0.0"}})}) | made("middle", {"1.0.0": "2020-01-01", "1.2.0": "2025-01-01", "2.0.0": "2026-01-01"})


@pytest.mark.parametrize("tool", YARN)
@pytest.mark.parametrize("kind", ["dependencies", "devDependencies"])
def test_a_peer_that_the_old_version_brought_itself_is_asked_for(desk, tool, kind):
    """yarn adds no peer, so without the edit the new version does not find it."""
    desk.write({"package.json": {"name": "shop", "license": "MIT", kind: {"helper": "^1.0.0"}}, "yarn.lock": YARN[tool]})
    row, = desk("upgrade", "helper", answers=PEER)["steps"]
    assert row["needs"] == [{"package": "npm:middle", "has": None, "range": "^1.0.0", "ready": "1.2.0", "when": "add it together with this step"}]
    assert row["do"][0]["edit"][1] == {"file": "package.json", "kind": kind, "name": "middle", "from": "", "to": "^1.2.0", "new": "beside helper"} and len(row["do"][0]["run"]) == 1
    text = desk("upgrade", "helper", answers=PEER, text=True)
    assert f"  edit package.json, {kind}: add middle ^1.2.0\n" in text and "needs npm:middle ^1.0.0, which no manifest here asks for: add it together with this step, in 1.2.0\n" in text
    assert ("puts the packages on the disk as well" in text) == (tool == "yarn 1")


def test_a_peer_that_others_supply_or_the_tool_adds_needs_no_edit(desk):
    desk.write({"package.json": {"name": "shop", "license": "MIT", "dependencies": {"helper": "^1.0.0"}},
                "yarn.lock": YARN["yarn 4"] + '\n"gadget@npm:^1.0.0":\n  version: 1.0.0\n  resolution: "gadget@npm:1.0.0"\n  dependencies:\n    middle: "npm:^1.0.0"\n'})
    assert "needs" not in desk("upgrade", "helper", answers=PEER)["steps"][0]
    (desk.root / "yarn.lock").unlink()
    shop(desk, "helper")
    row, = desk("upgrade", "helper", answers=PEER)["steps"]
    assert "should add it by itself" in row["needs"][0]["when"] and [name for name, _, _ in edits(row)] == ["helper"]


def test_a_peer_from_a_private_registry_is_not_looked_up(desk):
    desk.write({"package.json": {"name": "shop", "license": "MIT", "dependencies": {"helper": "^1.0.0"}}, ".npmrc": "@acme:registry=https://npm.acme.example/\n",
                "yarn.lock": YARN["yarn 4"].partition("\n  dependencies")[0] + "\n"})
    row, = desk("upgrade", "helper", answers=made(versions={"1.0.0": "2020-01-01", "2.0.0": ("2026-01-01", {"peerDependencies": {"@acme/dom": "^1"}})}))["steps"]
    assert row["needs"][0]["when"] == "add it together with this step. Its registry was not asked which version fits" and "@acme" not in desk.sent and [name for name, _, _ in edits(row)] == ["helper"]


def test_a_change_that_forgot_the_peer_says_so(step):
    before = {"package.json": {"name": "shop", "license": "MIT", "dependencies": {"helper": "^1.0.0"}}, "yarn.lock": YARN["yarn 4"]}
    after = {"package.json": {**before["package.json"], "dependencies": {"helper": "^2.0.0"}}, "yarn.lock": YARN["yarn 4"].partition("\n  dependencies")[0].replace("1.0.0", "2.0.0") + "\n"}
    row, = step(before, after, answers=PEER)["packages"]
    assert row["verdict"] == "look first" and row["reasons"] == ["it needs middle ^1.0.0 beside it, which this project does not have, and yarn leaves it to you to add it"]


@pytest.mark.parametrize("base,moves,waits", [
    ("2.0.0", {"helper": "1.0.0"}, {"gadget": "it asks for base ^1, and this project has 2.0.0"}),  # Like @types/react-dom 18.3, once @types/react is at 19.
    ("1.0.0", {"gadget": "1.1.0"}, {})])
def test_what_would_not_fit_the_others_does_not_move_with_them(desk, base, moves, waits):
    shop(desk, "gadget", "base", has={"base": base})
    answers = beside("gadget", {"1.0.0": "2020-01-01", "1.1.0": "2026-01-01"}, {"1.1.0": {"base": "^1"}}) | made("base", {number: at for number, at in TWO.items() if number <= base})
    report = desk("outdated", answers=answers)
    assert {row["package"].removeprefix("npm:"): row["to"] for row in report["together"].get("packages", [])} == ({} if waits else moves)
    assert {row["package"].removeprefix("npm:"): row["why"] for row in report["waiting"]} == waits


def test_a_package_stays_where_another_one_needs_it(desk):
    """`base` 1.1 is refused by `gadget`, which has no newer version, and `middle` 1.1 needs just that `base`."""
    shop(desk, "gadget", "base", "middle", "helper")
    more = {"1.0.0": "2020-01-01", "1.1.0": "2026-01-01"}
    answers = (beside("gadget", {"1.0.0": "2020-01-01"}, {"1.0.0": {"base": "~1.0.0"}}) | made("base", more) | beside("middle", more, {"1.0.0": {"base": "^1.0.0"}, "1.1.0": {"base": "^1.1.0"}})
               | beside("helper", more, {"1.0.0": {"gadget": "^3"}, "1.1.0": {"gadget": "^3"}}))
    report = desk("outdated", answers=answers)
    assert [row["package"] for row in report["together"]["packages"]] == ["npm:helper"]  # What did not fit before either is no reason to wait.
    assert [(row["package"], row["why"]) for row in report["waiting"]] == [("npm:base", "gadget 1.0.0 asks for ~1.0.0"), ("npm:middle", "it asks for base ^1.1.0, and this project has 1.0.0")]


def came(desk, asks, versions, records, **has):
    """What `upgrade helper` says of copies that others brought in."""
    shop(desk, *asks, has={"helper": "1.0.3", **has}, asks={name: {"dependencies": {"helper": wanted}} for name, wanted in asks.items()})
    return desk("upgrade", "helper", answers=made(versions=versions, records=records))


@pytest.mark.parametrize("asks,held,moves", [({"gadget": "~1.0.0"}, ["gadget 1.0.0"], False), ({"gadget": "~1.0.0", "middle": "^1.0.0"}, ["gadget 1.0.0"], True), ({"gadget": "^1.0.0"}, [], True)])
def test_a_copy_that_its_holders_never_let_go_gets_no_command(desk, asks, held, moves):
    """A renewal stays inside the ranges of those who ask, so it would move nothing, and nobody would hear why."""
    versions = {"1.0.3": "2020-01-01", "1.1.0": "2026-01-01"}
    along = came(desk, asks, versions, flaw("helper", mended="1.1.0"))["came_along"]
    assert [row["package"] for row in along["packages"][0].get("held_by", [])] == held and bool(along["do"]) == moves and along["brought_in_by"] == ["npm ls helper --package-lock-only"]
    text = desk("upgrade", "helper", answers=made(versions=versions, records=flaw("helper", mended="1.1.0")), text=True)
    assert ("-> 1.1.0, held by gadget 1.0.0 (~1.0.0)" in text) == bool(held) == ("no command moves that copy" in text) and ("npm update helper" in text) == moves


def test_a_copy_without_a_better_version_gets_no_command(desk):
    desk.write({"pyproject.toml": PYTHON % '"gadget>=1"', "uv.lock": uv_lock(gadget="1.0", helper="1.0")})
    answers = made_for_python("helper", {"1.0": "2020-01-01", "1.5": "2026-01-01"}, flaw("helper", mended="1.5", ecosystem="PyPI")) | made_for_python("gadget", {"1.0": "2020-01-01"})
    answers["pypi helper"]["releases"]["1.5"][0]["requires_python"] = ">=3.13"
    for args in (("upgrade", "helper"), ("outdated",)):
        report = desk(*args, answers=answers)
        assert report["came_along"]["do"] == [] and report["came_along"]["packages"][0]["waits"] == "1.5 is out, but it needs Python >=3.13" and "Renew" not in report["next_action"]
        assert "tell the user, who may decide on an override" in report["next_action"] and "; 1.5 is out, but it needs Python >=3.13" in desk(*args, answers=answers, text=True)


NODE = {"18.19.0": "2024-01-01", "18.20.0": "2025-01-01", "22.1.0": "2025-02-01", "22.9.0": "2026-01-01", "26.0.0": "2026-06-01"}


@pytest.mark.parametrize("has,together,waiting", [("18.19.0", ["18.20.0"], ["26.0.0"]), ("22.1.0", ["22.9.0"], ["26.0.0"])])
def test_the_types_of_node_follow_the_node_that_the_project_runs(desk, has, together, waiting):
    """They describe the functions of one Node, and newer ones let code through that fails at run time. Who has taken newer ones already still gets their patches."""
    shop(desk, "@types/node", has={"@types/node": has}, engines={"node": ">=18"})
    report = desk("outdated", answers=made("@types/node", NODE))
    assert [row["to"] for row in report["together"]["packages"]] == together and [row["newest"] for row in report["waiting"]] == waiting and report["one_at_a_time"] == []
    row = desk.check("@types/node@26.0.0", answers=made("@types/node", NODE))
    assert row["verdict"] == "fine" and any("describes the functions of Node >=26" in note for note in row["notes"])


def test_the_lines_up_to_the_newest_are_counted(desk):
    """Also those without a good version, and none where the newest stands on the same line."""
    shop(desk, "helper", "gadget")
    helper = made(versions={"1.0.0": "2020-01-01", "2.0.0": ("2021-01-01", {"deprecated": "broken"}), "3.0.0": "2026-01-01"})
    report = desk("outdated", answers=helper | made("gadget", {"1.0.0": "2020-01-01", "1.1.0": "2026-01-01"}))
    assert [(row["package"], row["lines"]) for row in report["one_at_a_time"]] == [("npm:helper", 2)]


def test_a_bound_that_was_named_stands_in_the_answer(desk):
    shop(desk, "helper")
    assert "helper 1.0.0 is the newest version for 1, so" in desk("upgrade", "helper", "--to", "1", answers=made(versions=TWO))["next_action"]


def test_the_files_beyond_the_examples_are_counted(desk):
    shop(desk, "helper")
    desk.write({f"{name}.js": 'import { one } from "helper";\n' for name in "abcde"})
    assert "  helper: one (5); a.js, b.js, c.js and 2 more\n" in desk("upgrade", "helper", answers=made(versions=TWO), text=True)


PAIR = {"package.json": {"name": "shop", "license": "MIT", "dependencies": {"helper": "^1.0.0"}}}


def locked(helper, wanted):
    """A project in which gadget, which came along, asks for a helper beside it."""
    manifest = {**PAIR["package.json"], "dependencies": {"helper": helper}}
    return {"package.json": manifest, "package-lock.json": npm_lock(manifest, {"helper": helper, "gadget": "1.0.0"}, {"gadget": {"peerDependencies": {"helper": wanted}}})}


@pytest.mark.parametrize("was,helper,wanted,speaks", [("1.0.0", "2.0.0", "^1", True), ("1.0.0", "2.0.0", "^1 || ^2", False), ("1.0.0", "2.0.0", "^3", False), ("1.0.0", "2.0.0-rc.1", "*", False)])
def test_a_change_that_leaves_another_package_with_a_peer_that_does_not_fit(step, was, helper, wanted, speaks):
    """What did not fit before is no news, and a pre-release that somebody chose suits whoever takes any version."""
    versions = {"1.0.0": "2020-01-01", "2.0.0-rc.1": "2025-01-01", "2.0.0": "2026-01-01"}
    row, = step(locked(was, wanted), locked(helper, wanted), answers=made(versions=versions))["packages"]
    told = [reason for reason in row["reasons"] if "suits those that need it beside them" in reason]
    assert told == ([f"no version of it in package-lock.json suits those that need it beside them: gadget 1.0.0 works with {wanted}"] if speaks else [])


def test_a_package_that_came_with_a_peer_that_does_not_fit(step):
    before = {**locked("1.0.0", "^1"), "package-lock.json": npm_lock(PAIR["package.json"], {"helper": "1.0.0"})}
    report = step(before, locked("1.0.0", "^2"), answers=made("gadget", {"1.0.0": "2020-01-01"}))
    row, = report["packages"]
    assert row["package"] == "npm:gadget" and row["reasons"] == ["it needs helper ^2, and package-lock.json has 1.0.0"]
