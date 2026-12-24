"""`packages upgrade` and `packages outdated`: the steps from one version to another, who holds them back, what to edit and run, and what the project uses."""

import json

import pytest
from forge_test_helpers import SCRIPT
from package_fixtures import KEPT, Desk, files_of, flaw, made, made_for_python, npm_lock
from runtime_support import load_runtime

NEXT = {"name": "shop", "license": "MIT", "engines": {"node": ">=20.9"}, "dependencies": {"next": "14.2.30", "react": "^18.2.0", "react-dom": "^18.2.0", "next-auth": "^4.24.0"}}
HELD = {"next": "14.2.30", "react": "18.3.1", "react-dom": "18.3.1", "next-auth": "4.24.7"}
AUTH = made("next-auth", {"4.24.7": ("2024-03-19", {"peerDependencies": {"next": "^12.2.5 || ^13 || ^14", "react": "^17.0.2 || ^18"}}),
                          "4.24.13": ("2025-10-30", {"peerDependencies": {"next": "^12.2.5 || ^13 || ^14 || ^15 || ^16", "react": "^17.0.2 || ^18 || ^19"}})})
PYTHON = '[project]\nname = "shop"\nrequires-python = ">=3.11"\nlicense = "MIT"\ndependencies = [%s]\n'


@pytest.fixture(scope="module")
def forge():
    return load_runtime(SCRIPT)


@pytest.fixture
def desk(forge, tmp_path, monkeypatch, capsys):
    return Desk(forge, tmp_path, monkeypatch, capsys)


@pytest.fixture
def shop(desk):
    desk.write({"package.json": NEXT, "package-lock.json": npm_lock(NEXT, HELD)})
    return desk


def one(desk, versions, *args, has=None, wanted="^1.0.0", records=None, manifest=None, **rest):
    """`packages upgrade helper` in a project that has one made-up package."""
    manifest = {"name": "shop", "license": "MIT", "dependencies": {"helper": wanted}, **(manifest or {})}
    desk.write({"package.json": manifest, "package-lock.json": npm_lock(manifest, {"helper": has or next(iter(versions))})})
    return desk("upgrade", "helper", "--fresh", *args, answers=made("helper", versions, records), **rest)


def uv_lock(**versions):
    """A uv.lock with these versions."""
    rows = "".join(f'\n[[package]]\nname = "{name}"\nversion = "{version}"\nsource = {{ registry = "https://pypi.org/simple" }}\n' for name, version in versions.items())
    return f'version = 1\nrequires-python = ">=3.11"\n{rows}\n[[package]]\nname = "shop"\nversion = "1.0"\nsource = {{ virtual = "." }}\n'


def test_next_goes_one_major_at_a_time(shop):
    report = shop("upgrade", "next", answers=AUTH)
    assert (report["now"], report["target"]) == ("14.2.30", "16.5.3") and [step["to"] for step in report["steps"]] == ["14.2.35", "15.5.29", "16.5.3"]
    first, second, third = report["steps"]
    assert first["do"] == [{"lockfile": "package-lock.json", "edit": [{"file": "package.json", "kind": "dependencies", "name": "next", "from": "14.2.30", "to": "14.2.35"}],
                            "run": ["npm install --package-lock-only --ignore-scripts"], "then_install": "npm ci"}]
    assert "do" not in second and "holders" not in first  # The later steps start from what the first one leaves behind.
    assert second["holders"] == third["holders"] == [
        {"package": "npm:next-auth", "has": "4.24.7", "range": "^12.2.5 || ^13 || ^14", "ready": "4.24.13", "when": "before this step"}]
    assert first["mends"]["count"] == 5 and "still has" in first["look_first"][0] and second["mends"]["worst"] == "critical" and "look_first" not in second
    assert report["notes"] == ["https://github.com/vercel/next.js/releases"] and report["success"] and "14.2.30 has 31 known vulnerabilities" in report["in_use"][0]
    assert report["asked_by"] == [{"file": "package.json", "kind": "dependencies", "range": "14.2.30", "has": "14.2.30"}]


def test_packages_of_one_project_move_together(shop):
    step, = shop("upgrade", "react", answers=AUTH)["steps"]
    assert step["to"] == "19.3.1" and step["along"] == {"react-dom": "19.3.1"}
    assert [(edit["name"], edit["to"]) for edit in step["do"][0]["edit"]] == [("react", "^19.3.1"), ("react-dom", "^19.3.1")]
    assert [(row["package"], row["ready"], row["when"]) for row in step["holders"]] == [
        ("npm:next", "15.5.29", "before this step"), ("npm:next-auth", "4.24.13", "before this step")]


def test_types_move_with_their_package(desk):
    manifest = {"dependencies": {"helper": "^1.0.0"}, "devDependencies": {"@types/helper": "^1.0.0"}}
    desk.write({"package.json": manifest, "package-lock.json": npm_lock(manifest, {"helper": "1.0.0", "@types/helper": "1.0.0"})})
    types = made("@types/helper", {"1.0.0": "2020-01-01", "2.0.3": "2026-01-01", "3.0.0": "2026-02-01"})
    step, = desk("upgrade", "helper", answers=made("helper", {"1.0.0": "2020-01-01", "2.4.0": "2026-01-01"}) | types)["steps"]
    assert step["along"] == {"@types/helper": "2.0.3"} and len(step["do"][0]["edit"]) == 2


@pytest.mark.parametrize("to,stops", [("15", ["14.2.35", "15.5.29"]), ("15.5.20", ["14.2.35", "15.5.20"]), ("14", ["14.2.35"]), (">=15 <15.5.25", ["14.2.35", "15.5.24"]),
                                      ("16.6.0-canary.3", ["14.2.35", "15.5.29", "16.6.0-canary.3"])])
def test_the_way_ends_where_the_user_says(shop, to, stops):
    report = shop("upgrade", "next", "--to", to, answers=AUTH)
    assert [step["to"] for step in report["steps"]] == stops and report["target"] == stops[-1]


@pytest.mark.parametrize("to,words", [("13", "newer than 13.5.11"), ("99", "npm has no version of next for 99. The newest is 16.5.3")])
def test_a_way_that_leads_nowhere_is_an_error(shop, to, words):
    report = shop("upgrade", "next", "--to", to, answers=AUTH)
    assert not report["success"] and words in report["error"]


def test_a_python_line_is_named_in_two_parts(desk):
    desk.write({"pyproject.toml": PYTHON % '"helper>=1"', "uv.lock": uv_lock(helper="1.0")})
    answers = made_for_python("helper", {"1.0": "2020-01-01", "5.1.9": "2026-01-01", "5.2.4": "2026-02-01", "6.0": "2026-03-01"})
    assert [step["to"] for step in desk("upgrade", "helper", "--to", "5.2", answers=answers)["steps"]] == ["5.2.4"]


def test_many_lines_before_one_are_passed_in_a_few_steps(desk):
    versions = {f"0.{minor}.0": f"2021-{minor:02d}-01" for minor in range(1, 13)} | {f"{major}.0.0": f"2023-{major:02d}-01" for major in range(1, 4)}
    report = one(desk, versions, wanted="^0.1.0")
    assert [(step["to"], step.get("passes")) for step in report["steps"]] == [
        ("0.3.0", ["0.2"]), ("0.6.0", ["0.4", "0.5"]), ("0.9.0", ["0.7", "0.8"]), ("0.12.0", ["0.10", "0.11"]), ("1.0.0", None), ("2.0.0", None), ("3.0.0", None)]


def test_no_whole_line_is_skipped(desk):
    versions = {f"{major}.{minor}.0": f"20{major + 10}-0{minor + 1}-01" for major in range(1, 11) for minor in range(3)}
    assert [step["to"] for step in one(desk, versions)["steps"]] == ["1.2.0", *(f"{major}.2.0" for major in range(2, 11))]


def test_a_bad_newest_version_is_no_step(desk):
    versions = {"1.0.0": "2020-01-01", "2.0.0": "2026-01-01", "2.1.0": "2026-12-24"}
    report = one(desk, versions)
    assert [step["to"] for step in report["steps"]] == ["2.0.0"]
    assert report["left_out"] == ["2.1.0 is newer than 2.0.0, but not yet a version to move to: it came out less than a day ago"]
    report = one(desk, {**versions, "2.1.0": ("2026-02-01", {"deprecated": "broken"})})
    assert "its publisher advises against it" in report["left_out"][0]
    report = one(desk, {**versions, "2.1.0": ("2026-02-01", {"engines": {"node": ">=26"}})}, manifest={"engines": {"node": ">=20"}})
    assert "it needs Node >=26" in report["left_out"][0]


def test_versions_beyond_the_latest_tag_are_left_alone(desk):
    versions = {"1.0.0": "2020-01-01", "3.0.0": "2026-02-01", "4.0.0-beta.1": "2026-03-01", "2.0.0": "2026-01-01"}  # The last one is the one marked latest.
    assert [step["to"] for step in one(desk, versions)["steps"]] == ["2.0.0"]


def test_a_step_that_brings_a_script_or_another_licence_says_so(desk):
    step, = one(desk, {**KEPT, "2.0.0": ("2026-01-01", {"scripts": {"postinstall": "node x.js"}, "license": "BUSL-1.1"})}, has="1.1.0")["steps"]
    assert any("runs a script when it is installed (postinstall), which 1.1.0 did not" in reason for reason in step["look_first"])
    assert 'its licence changes from "MIT" to "BUSL-1.1"' in step["look_first"]


def test_the_same_licence_in_other_words_is_no_change(forge):
    same = forge.package_verdicts.same_licence
    assert same("BSD License", "BSD-3-Clause") and same("MIT License", "MIT") and same("Apache Software License", "Apache-2.0") and same("(MIT OR Apache-2.0)", "Apache 2.0 OR MIT")
    assert not same("MIT", "BUSL-1.1") and not same("Apache-2.0", "AGPL-3.0-only") and not same("LGPL-3.0", "GPL-3.0") and same("GNU Lesser General Public License v3", "LGPL-3.0-only")


def test_what_a_step_needs_is_named_with_the_version_that_fits(desk):
    manifest = {"dependencies": {"helper": "^1.0.0", "base": "^1.0.0"}}
    desk.write({"package.json": manifest, "package-lock.json": npm_lock(manifest, {"helper": "1.0.0", "base": "1.0.0"})})
    answers = made("base", {"1.0.0": "2020-01-01", "2.0.0": "2025-01-01", "2.5.0": "2025-06-01", "3.0.0": "2026-01-01"})
    peers = {"1.0.0": ("2020-01-01", {"peerDependencies": {"base": "^1 || ^2"}}), "2.0.0": ("2026-01-01", {"peerDependencies": {"base": "^2.5"}})}
    step, = desk("upgrade", "helper", answers=answers | made("helper", peers))["steps"]
    assert step["needs"] == [{"package": "npm:base", "has": "1.0.0", "range": "^2.5", "ready": "2.5.0", "when": "before this step"}] and "look_first" not in step
    peers["1.0.0"] = ("2020-01-01", {"peerDependencies": {"base": "^1"}})
    assert desk("upgrade", "helper", "--fresh", answers=answers | made("helper", peers))["steps"][0]["needs"][0]["when"] == "together with this step"


def test_an_override_that_holds_a_package_is_named(desk):
    report = one(desk, {"1.0.0": "2020-01-01", "2.0.0": "2026-01-01"}, manifest={"overrides": {"helper": "1.0.0"}})
    assert report["steps"][0]["pinned_by"] == [{"file": "package.json", "kind": "overrides", "range": "1.0.0"}] and len(report["steps"][0]["do"][0]["edit"]) == 1


def test_a_package_that_came_along_is_renewed_inside_the_ranges_of_others(desk):
    manifest = {"dependencies": {"react": "^18.2.0"}}
    desk.write({"package.json": manifest, "package-lock.json": npm_lock(manifest, {"react": "18.3.1", "helper": "1.0.3"})})
    report = desk("upgrade", "helper", answers=made(records=flaw("helper", mended="1.1.0")))
    row, = report["came_along"]["packages"]
    assert row["has"] == "1.0.3" and row["mended_by"] == "1.1.0" and "mended in 1.1.0" in row["why"][0] and report["success"]
    assert report["came_along"]["do"][0]["run"] == ["npm update helper --package-lock-only --ignore-scripts"] and report["came_along"]["brought_in_by"] == ["npm ls helper --package-lock-only"]
    assert "ranges decide its version" in desk("upgrade", "helper", "--to", "2", answers=made())["error"]


@pytest.mark.parametrize("name,words", [("vue", "run `packages check vue`"), ("next@15", "without a version"), ("../x", "")])
def test_what_cannot_be_upgraded_is_said(shop, name, words):
    report = shop("upgrade", name, answers=AUTH)
    assert not report["success"] and words in report["error"] and shop.asked == []


def test_a_project_without_a_lockfile_starts_where_an_install_would(desk):
    desk.write({"package.json": {"dependencies": {"helper": "^1.0.0"}}})
    report = desk("upgrade", "helper", answers=made(versions={**KEPT, "2.0.0": "2026-01-01"}))
    assert report["now"] == "1.1.0" and "no lockfile says which version is in use" in report["gaps"][0] and "No lockfile could be read here" in report["steps"][0]["do"][0]["by_hand"]


def test_a_private_neighbour_is_never_asked_about_and_speaks_through_its_installed_copy(shop):
    manifest = {**NEXT, "dependencies": {**NEXT["dependencies"], "@acme/ui": "^2.0.0", "@acme/data": "^1.0.0"}}
    shop.write({".npmrc": "@acme:registry=https://npm.acme.example/\n", "package.json": manifest, "package-lock.json": npm_lock(manifest, {**HELD, "@acme/ui": "2.1.0", "@acme/data": "1.0.0"}),
                "node_modules/@acme/ui/package.json": {"name": "@acme/ui", "version": "2.1.0", "peerDependencies": {"react": "^18"}}})
    report = shop("upgrade", "react", answers=AUTH)
    assert report["steps"][0]["holders"][0] == {"package": "npm:@acme/ui", "has": "2.1.0", "range": "^18", "ready": None, "when": "its registry was not asked"}
    assert report["gaps"] == ["not known whether 1 other package of this project would work with it: @acme/data"] and not any("acme" in line for line in shop.asked)
    assert "was not looked up" in shop("upgrade", "@acme/ui", answers=AUTH)["error"] and shop.asked == []


def test_without_a_network_nothing_is_planned(shop):
    report = shop("upgrade", "next", offline=True)
    assert not report["success"] and "npm gave no answer about next: npm could not be reached" in report["error"]


def test_a_python_package_has_its_holders_and_needs(desk):
    desk.write({"pyproject.toml": PYTHON % '"helper>=1,<2", "client~=1.0", "base>=1"', "uv.lock": uv_lock(helper="1.0", client="1.0", base="1.0")})
    answers = (made_for_python("helper", {"1.0": ("2020-01-01", ["base>=1"]), "2.0": ("2026-01-01", ["base>=2", 'other>=9; extra == "x"'])})
               | made_for_python("client", {"1.0": ("2020-01-01", ["helper<2"]), "1.5": ("2026-02-01", ['helper<2; python_version < "3.9"', "helper>=2"])})
               | made_for_python("base", {"1.0": "2020-01-01", "2.0": "2025-01-01"}))
    step, = desk("upgrade", "helper", answers=answers)["steps"]
    assert step["holders"] == [{"package": "pypi:client", "has": "1.0", "range": "<2", "ready": "1.5", "when": "before this step"}]
    assert step["needs"] == [{"package": "pypi:base", "has": "1.0", "range": ">=2", "ready": "2.0", "when": "before this step"}]
    assert step["do"] == [{"lockfile": "uv.lock", "edit": [{"file": "pyproject.toml", "kind": "dependencies", "name": "helper", "from": ">=1,<2", "to": ">=2,<3"}],
                           "run": ["uv lock --upgrade-package helper==2.0"], "then_install": "uv sync --locked"}]


@pytest.mark.parametrize("grammar,text,version,newest,kind,raised", [
    ("npm", "^14.0.0", "15.5.29", "", "", "^15.5.29"), ("npm", "~14.2.0", "15.5.29", "", "", "~15.5.29"), ("npm", "14.2.3", "15.5.29", "", "", "15.5.29"), ("npm", "14.x", "15.5.29", "", "", "15.x"),
    ("npm", "14.2.x", "15.5.29", "", "", "15.5.x"), ("npm", ">=14 <15", "15.5.29", "", "", "^15.5.29"), ("npm", "<15", "15.5.29", "", "", "<16"), ("npm", "*", "15.5.29", "16.0.0", "", "^15.5.29"),
    ("npm", ">=14", "15.5.29", "16.0.0", "", "^15.5.29"), ("npm", "^17 || ^18", "19.3.1", "", "peerDependencies", "^17 || ^18 || ^19"), ("npm", "latest", "4.0.0", "", "", "^4.0.0"),
    ("pypi", "==2.31.0", "2.34.2", "", "", "==2.34.2"), ("pypi", ">=2.31,<3", "3.1.4", "", "", ">=3.1,<4"), ("pypi", ">=2.31, !=2.32.0, <3.0.0", "3.1.4", "", "", ">=3.1, !=2.32.0, <4.0.0"),
    ("pypi", "~=1.4.2", "2.0.45", "", "", "~=2.0.45"), ("pypi", ">=1.2,<1.5", "1.26.4", "", "", ">=1.26,<1.27"), ("pypi", "==1.2.*", "2.34.2", "", "", "==2.34.*"), ("pypi", "", "3.1", "4.0", "", ">=3.1,<4"),
    ("poetry", "^1.4", "2.0.45", "", "", "^2.0"), ("poetry", "1.*", "2.0.45", "", "", "2.*"), ("poetry", "^1.4 || ^2", "3.0", "", "", "^3.0"), ("poetry", "1.4.2", "2.0.45", "", "", "2.0.45")])
def test_a_range_keeps_its_style(forge, grammar, text, version, newest, kind, raised):
    row = forge.package_rows.Wanted("npm" if grammar == "npm" else "pypi", "x", text, grammar, "file", kind or "dependencies")
    assert forge.manager_commands.raised(row, version, newest) == raised and forge.version_ranges.allows(grammar, raised, version)
    assert not newest or not forge.version_ranges.allows(grammar, raised, newest)


@pytest.mark.parametrize("tool,name,version,edited,run,install", [
    ("npm", "is-odd", "4.0.0", ("packages/web/package.json", "^4.0.0"), ["npm install --package-lock-only --ignore-scripts"], "npm ci"),
    ("npm", "@types/ms", "0.7.99", None, ["npm update @types/ms --package-lock-only --ignore-scripts"], "npm ci"),
    ("pnpm", "is-odd", "4.0.0", ("pnpm-workspace.yaml", "^4.0.0"), ["pnpm install --lockfile-only --ignore-scripts"], "pnpm install --frozen-lockfile"),
    ("pnpm", "@types/ms", "0.7.99", None, ["pnpm update -r @types/ms --lockfile-only --ignore-scripts --no-save"], "pnpm install --frozen-lockfile"),
    ("berry", "is-odd", "4.0.0", ("packages/web/package.json", "^4.0.0"), ["yarn install --mode=update-lockfile"], "yarn install --immutable"),
    ("berry", "@types/ms", "0.7.99", None, ["yarn up -R @types/ms --mode=update-lockfile"], "yarn install --immutable"),
    ("yarn1", "@types/ms", "0.7.99", ("package.json", "~0.7.99"), ["yarn install --ignore-scripts"], "yarn install --frozen-lockfile"),
    ("bun", "@types/ms", "0.7.99", ("package.json", "~0.7.99"), ["bun install --lockfile-only --ignore-scripts"], "bun install --frozen-lockfile"),
    ("uv", "requests", "3.1.0", ("pyproject.toml", ">=3.1,<4"), ["uv lock --upgrade-package requests==3.1.0"], "uv sync --locked"),
    ("uv", "iniconfig", "2.5", None, ["uv lock --upgrade-package iniconfig==2.5"], "uv sync --locked"),
    ("poetry", "requests", "3.1.0", ("pyproject.toml", "^3.1"), ["poetry lock"], "poetry install")])
def test_the_real_package_manager_writes_the_lockfile(forge, desk, tool, name, version, edited, run, install):
    desk.write(files_of(tool))
    ecosystem = "pypi" if tool in ("uv", "poetry") else "npm"
    move, = forge.manager_commands.moves(forge.package_projects.read(desk.root), {(ecosystem, name): version})
    assert [(edit["file"], edit["to"]) for edit in move.get("edit", [])] == ([edited] if edited else []) and move["run"] == run and move["then_install"] == install


def test_commands_for_older_tools_and_other_folders(forge, desk):
    manifest = {"dependencies": {"helper": "^1.0.0"}}
    desk.write({"my web/package.json": manifest, "my web/package-lock.json": npm_lock(manifest, {"helper": "1.0.0"}), "requirements.in": "client>=1\n", "requirements.txt": "client==1.0\n"})
    project = forge.package_projects.read(desk.root)
    moves = {move["lockfile"]: move for move in forge.manager_commands.moves(project, {("npm", "helper"): "2.0.0", ("pypi", "client"): "2.0"})}
    assert moves["my web/package-lock.json"]["run"] == ["cd 'my web' && npm install --package-lock-only --ignore-scripts"]
    assert moves["requirements.txt"]["by_hand"] == "Write requirements.txt again with the command in its header, and add --upgrade-package client==2.0"
    desk.write({"poetry/pyproject.toml": '[tool.poetry]\nname = "x"\n[tool.poetry.dependencies]\nclient = "^1.0"\n',
                "poetry/poetry.lock": '# This file is automatically @generated by Poetry 1.8.3 and should not be changed by hand.\n[[package]]\nname = "client"\nversion = "1.0"\n'})
    project = forge.package_projects.read(desk.root)
    assert next(move for move in forge.manager_commands.moves(project, {("pypi", "client"): "2.0"}) if move["lockfile"].startswith("poetry"))["run"] == ["cd poetry && poetry lock --no-update"]


@pytest.fixture
def uses(forge, desk):
    """What the project on the desk uses of a package."""
    def search(ecosystem, name, commands=(), file=""):
        row = forge.package_rows.Wanted(ecosystem, name, "", ecosystem, file or {"npm": "package.json", "pypi": "pyproject.toml"}[ecosystem], "dependencies")
        return forge.package_uses.uses(desk.root, [row], commands)
    return search


def test_what_a_project_uses_of_an_npm_package(desk, uses):
    desk.write({
        "app/page.tsx": '// import { gone } from "helper"\nimport React, { useState as state, type FC } from "react";\nimport {\n  one,\n  two as three,\n} from "helper";\nimport "helper/style.css";\n'
                        'import { other } from "helpers";\nconst { four, five: six } = await import("helper/more");\nexport { seven } from "helper";\nReact.forwardRef(); text.React.nothing;\n',
        "lib/a.vue": '<script setup lang="ts">\nimport * as h from "helper"\nh.eight(); vi.mock("helper/more")\n</script>\n<template>helper</template>\n', "helper.config.mjs": "export default {}\n",
        "package.json": {"scripts": {"dev": "help-me --watch", "lint": "eslint ."}}, ".github/workflows/ci.yml": "jobs:\n  a:\n    steps:\n      - run: npx help-me check\n      # help-me too\n",
        ".eslintrc.json": {"extends": ["helper/rules"]}, "node_modules/helper/index.js": 'import "helper"'})
    found = uses("npm", "helper", ["help-me"])
    rows = {row["module"]: row for row in found["modules"]}
    assert found["files"] == 2 and rows["helper"]["names"] == {"eight": 1, "one": 1, "seven": 1, "two": 1} and rows["helper"]["for_example"] == ["app/page.tsx", "lib/a.vue"]
    assert rows["helper/more"]["names"] == {"five": 1, "four": 1} and rows["helper/more"]["files"] == 2 and "names" not in rows["helper/style.css"]
    assert found["commands"] == [".github/workflows/ci.yml:4: - run: npx help-me check", 'package.json: "dev": "help-me --watch"'] and found["settings"] == [".eslintrc.json", "helper.config.mjs"]
    assert uses("npm", "react")["modules"][0]["names"] == {"FC": 1, "default": 1, "forwardRef": 1, "useState": 1}


def test_what_a_project_uses_of_a_python_package(desk, uses):
    desk.write({"app/a.py": "import yaml\nimport requests as r\nfrom requests.adapters import HTTPAdapter\nimport requests.exceptions\n\ndef f():\n    r.get('x').json()\n    raise requests.exceptions.HTTPError\n"
                            "    return yaml.safe_load('')\n", "app/broken.py": "import requests\nprint 'x'\n", "pyproject.toml": "[tool.requests]\nx = 1\n"})
    found = uses("pypi", "requests")
    assert {row["module"]: row.get("names") for row in found["modules"]} == {"requests": {"get": 1}, "requests.adapters": {"HTTPAdapter": 1}, "requests.exceptions": {"HTTPError": 1}}
    assert found["gaps"] == ["1 file could not be read"] and found["settings"] == ["pyproject.toml [tool.requests]"]
    assert uses("pypi", "pyyaml")["modules"][0]["names"] == {"safe_load": 1}
    assert "may be another one than the package's" in uses("pypi", "helper")["gaps"][-1]


@pytest.mark.parametrize("inside", ["lib/python3.12/site-packages", "Lib/site-packages"])
def test_the_environment_says_how_a_python_package_is_imported(desk, uses, inside):
    desk.write({f"api/.venv/{inside}/Some_Helper-1.0.dist-info/RECORD": "helpme/__init__.py,sha256=x,1\nhelpme/sub/__init__.py,,\n_fast.cpython-312-darwin.so,,\nSome_Helper-1.0.dist-info/METADATA,,\n"
                                                                        "tests/__init__.py,,\n../../../bin/helpme,,\n", "api/app/a.py": "import _fast\nfrom helpme.sub import one\n"})
    found = uses("pypi", "some-helper", file="api/app/pyproject.toml")
    assert {row["module"]: row.get("names") for row in found["modules"]} == {"_fast": None, "helpme.sub": {"one": 1}}


@pytest.fixture
def behind(shop):
    """A project with a flawed package, one that can move inside its line, one that needs a step, and a flawed one that came along."""
    manifest = {**NEXT, "dependencies": {"next": "14.2.30", "react": "^18.2.0", "react-dom": "^18.2.0", "helper": "^1.0.0", "@acme/ui": "^1.0.0"}}
    held = {"next": "14.2.30", "react": "18.2.0", "react-dom": "18.2.0", "helper": "1.0.3", "@acme/ui": "1.0.0", "event-stream": "3.3.6", "brought": "1.0.0"}
    shop.write({"package.json": manifest, "package-lock.json": npm_lock(manifest, held), ".npmrc": "@acme:registry=https://npm.acme.example/\n"})
    shop.answers = made(versions={**KEPT, "2.0.0": "2026-01-01"}) | made("brought", records=flaw("brought", mended="1.0.5"))
    return shop


def test_outdated_packages_stand_in_the_order_in_which_to_renew_them(behind):
    report = behind("outdated", answers=behind.answers)
    assert [(row["package"], row["mended_by"], row["how"]) for row in report["fix_first"]] == [("npm:next", "15.5.29", "one at a time")] and report["success"]
    along = report["came_along"]
    assert [(row["package"], row["verdict"], row["mended_by"]) for row in along["packages"]] == [("npm:brought", "stop", "1.1.0"), ("npm:event-stream", "stop", "4.0.1")]
    assert along["do"][0]["run"] == ["npm update brought event-stream --package-lock-only --ignore-scripts"] and along["brought_in_by"] == ["npm ls brought event-stream --package-lock-only"]
    assert report["together"]["packages"] == [{"package": "npm:helper", "has": "1.0.3", "to": "1.1.0"}, {"package": "npm:react", "has": "18.2.0", "to": "18.3.1"},
                                              {"package": "npm:react-dom", "has": "18.2.0", "to": "18.3.1"}]
    assert report["together"]["do"][0]["run"] == ["npm update helper react react-dom --package-lock-only --ignore-scripts"]
    assert report["one_at_a_time"] == [{"package": "npm:helper", "has": "1.0.3", "newest": "2.0.0", "lines": 1}, {"package": "npm:next", "has": "14.2.30", "newest": "16.5.3", "lines": 2},
                                       {"package": "npm:react", "has": "18.2.0", "newest": "19.3.1", "lines": 1, "held_by": ["next"]},
                                       {"package": "npm:react-dom", "has": "18.2.0", "newest": "19.3.1", "lines": 1, "held_by": ["next"]}]
    assert report["current"] == 0 and [row["package"] for row in report["not_checked"]] == ["npm:@acme/ui"] and not any("acme" in line for line in behind.asked)


def test_a_flawed_copy_of_a_package_that_the_project_asks_for_too(desk):
    manifest = {"dependencies": {"helper": "^1.1.0"}}
    lock = npm_lock(manifest, {"helper": "1.1.0", "react": "18.3.1"})
    lock["packages"]["node_modules/react/node_modules/helper"] = {"version": "1.0.3", "resolved": "https://registry.npmjs.org/helper/-/helper-1.0.3.tgz"}
    desk.write({"package.json": manifest, "package-lock.json": lock})
    report = desk("outdated", answers=made(records=flaw("helper", mended="1.1.0")))
    assert report["fix_first"] == [] and [(row["package"], row["has"]) for row in report["came_along"]["packages"]] == [("npm:helper", "1.0.3")] and report["current"] == 1


def test_the_catalogue_is_dated_and_holds_stable_versions(behind, forge):
    versions = {**KEPT, "2.0.0": ("2026-01-01", {"deprecated": "Use 2.0.1"}), "2.1.0-rc.1": "2026-01-02", "2.0.1": "2026-01-03"}
    report = behind("outdated", "helper", "--catalog", str(behind.root / "catalog.json"), answers=behind.answers | made(versions=versions))
    assert json.loads((behind.root / "catalog.json").read_text(encoding="utf-8")) == {"as_of": "2026-12-24", "packages": {"npm:helper": {
        "versions": [*(f"1.0.{patch}" for patch in range(3, 11)), "1.1.0", "2.0.0", "2.0.1"], "deprecated": {"2.0.0": "Use 2.0.1"}, "migration": "https://github.com/acme/helper/releases"}}}
    assert report["catalog"].endswith("catalog.json") and report["fix_first"] == [] and "No manifest of this project names vue" in behind("outdated", "vue", answers=behind.answers)["error"]


def test_outdated_without_a_network_is_no_good_news(behind):
    report = behind("outdated", offline=True)
    assert not report["success"] and report["current"] == 0 and "this list is not whole" in report["next_action"] and len(report["not_checked"]) >= 5


def test_what_a_person_reads(shop, behind):
    text = behind("outdated", answers=behind.answers, text=True)
    for line in ("Fix first (1):", "  npm:next 14.2.30: has ", "Came along, with known faults (2):", "  brought in by: npm ls brought event-stream --package-lock-only", "Move together (3):",
                 "  npm:react 18.2.0 -> 19.3.1, 1 line further, held by next", "Not checked: npm:@acme/ui: it was not looked up", "0 packages at the newest good version."):
        assert line in text, line
    text = behind("upgrade", "react", answers=behind.answers, text=True)
    for line in ("npm:react: 18.2.0 -> 19.3.1 in 2 steps", "2. 19.3.1, published 2026-10-14", "  held by npm:next 14.2.30, which works with ^18.2.0: 15.5.29 fits, move it before this step",
                 "  moves along: react-dom 18.3.1", "  run  npm update react react-dom --package-lock-only --ignore-scripts", "  then npm ci", "Used in 0 files.", "Notes: https://github.com/", "run this command again"):
        assert line in text, line


def test_a_long_list_says_how_much_longer_it_is(forge):
    rows = [{"package": f"npm:n{number}", "has": "1.0.0", "newest": "2.0.0", "lines": 1, "why": "x"} for number in range(75)]
    report = {"fix_first": [], "came_along": {}, "together": {}, "one_at_a_time": rows, "not_checked": rows[:60], "current": 0, "gaps": [], "asked": None}
    lines = forge.package_reports.outdated(report)
    assert lines[0] == "One at a time (75):" and lines[61] == "  and 15 more" and lines[62:122] == [f"Not checked: npm:n{number}: x" for number in range(60)]


def test_saved_answers_of_another_shape_are_asked_for_again(shop, forge, monkeypatch):
    shop("upgrade", "react", answers=AUTH)
    shop("upgrade", "react", answers=AUTH)
    assert not any(line.startswith("npm ") for line in shop.asked)
    monkeypatch.setattr(forge.package_facts, "FORMAT", forge.package_facts.FORMAT + " more")
    shop("upgrade", "react", answers=AUTH)
    assert "npm react" in shop.asked


def test_the_newest_version_needs_no_step(desk):
    report = one(desk, KEPT, has="1.1.0")
    assert report["success"] and report["steps"] == [] and "Nothing to do" in report["next_action"] and report["in_use"] == []
    report = one(desk, {**KEPT, "1.1.0": ("2026-01-01", {"deprecated": "Use another"})}, has="1.1.0")
    assert report["steps"] == [] and report["in_use"] == ["its publisher gave it up (deprecated)"] and "another package" in report["next_action"]
