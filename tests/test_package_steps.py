"""`packages step`: the project's own checks before and after a step, so that what the step broke is told from what failed before."""

import json
import sys

import pytest
from forge_test_helpers import SCRIPT
from package_fixtures import Desk, files_of, npm_lock
from runtime_support import load_runtime
from test_undo import git

MANIFEST = {"name": "shop", "dependencies": {"helper": "^1.0.0"}}
# Ends with the exit code and the words that `NAME.txt` holds, as a test runner would.
RUNNER = "import pathlib, sys\ncode, _, said = pathlib.Path(sys.argv[1] + '.txt').read_text().partition(' ')\nprint(said)\nsys.exit(int(code))\n"


def runs(name):
    return f'"{sys.executable}" runner.py {name}'


@pytest.fixture(scope="module")
def forge():
    return load_runtime(SCRIPT)


@pytest.fixture
def desk(forge, tmp_path, monkeypatch, capsys):
    made = Desk(forge, tmp_path, monkeypatch, capsys)
    made.write({"package.json": MANIFEST, "package-lock.json": npm_lock(MANIFEST, {"helper": "1.0.0", "deep": "3.0.0"}), "runner.py": RUNNER, ".gitignore": "node_modules/\n*.txt\n",
                "node_modules/helper/package.json": {"name": "helper", "version": "1.0.0"}, "unit.txt": "0 12 passed in 0.10s", "lint.txt": "1 found 2 problems"})
    git(made.root, "init", "-q", "-b", "main")
    git(made.root, "add", "-A")
    git(made.root, "commit", "-qm", "first")
    return made


def move(desk, version="2.0.0", *, installed=None, wanted=None):
    """The step itself: a new range, a lockfile that follows it, and the package on the disk."""
    manifest = {"name": "shop", "dependencies": {"helper": wanted or f"^{version}"}}
    desk.write({"package.json": manifest, "package-lock.json": npm_lock(manifest, {"helper": version, "deep": "3.1.0", "fresh": "1.0.0"}),
                "node_modules/helper/package.json": {"name": "helper", "version": installed or version}})


def begin(desk, *names):
    return desk("step", "begin", *(part for name in names for part in ("--check", runs(name))))


def results(report):
    return {row["command"].split()[-1]: (row["result"], row.get("why", "")) for row in report["checks"]}


def test_a_check_this_step_broke_is_named(desk):
    first = begin(desk, "unit", "lint")
    assert first["success"] and results(first) == {"unit": ("passes", ""), "lint": ("fails now, before the step", "")} and first["checks"][1]["said"] == "found 2 problems"
    move(desk)
    desk.write({"unit.txt": "1 3 failed, 9 passed in 0.10s"})
    report = desk("step", "end")
    assert not report["success"] and results(report) == {
        "unit": ("broken", "it passed before the step and fails now"), "lint": ("failed before", "it failed before the step too, so it says nothing about the step")}
    assert report["checks"][0]["said"] == "3 failed, 9 passed in 0.10s" and report["checks"][0]["tests"] == {"passed": 9, "failed": 3, "skipped": 0} and "take a shorter step" in report["next_action"]


def test_what_moved_is_listed_with_what_came_along(desk):
    begin(desk, "unit")
    move(desk)
    report = desk("step", "end")
    assert report["success"] and report["moved"] == [{"package": "npm:helper", "from": ["1.0.0"], "to": "2.0.0"}, {"package": "npm:deep", "from": ["3.0.0"], "to": "3.1.0"},
                                                     {"package": "npm:fresh", "from": [], "to": "1.0.0"}]
    git(desk.root, "commit", "-qam", "step")  # Somebody who commits before the end still sees the step.
    assert desk("step", "end")["moved"] == report["moved"]


def test_the_end_of_one_step_is_the_start_of_the_next(desk):
    begin(desk, "unit", "lint")
    move(desk)
    desk.write({"lint.txt": "0 all good"})
    report = desk("step", "end")
    assert results(report)["lint"] == ("mended", "it failed before the step") and "needs no new `begin`" in report["next_action"]
    git(desk.root, "commit", "-qam", "step")
    move(desk, "3.0.0")
    desk.write({"lint.txt": "1 found 1 problem"})
    report = desk("step", "end")
    assert results(report)["lint"][0] == "broken" and report["moved"][0] == {"package": "npm:helper", "from": ["2.0.0"], "to": "3.0.0"}


@pytest.mark.parametrize("before,now,word,why", [
    ("1 2 failed, 9 passed in 0.10s", "1 5 failed, 6 passed in 0.10s", "worse", "2 tests failed before the step, and 5 now"),
    ("1 2 failed, 9 passed in 0.10s", "1 2 failed, 9 passed in 0.10s", "failed before", "it failed before the step too, so it says nothing about the step"),
    ("0 12 passed in 0.10s", "0 3 passed in 0.10s", "fewer tests", "it ran 3 tests, and 12 before the step"),
    ("0 12 passed in 0.10s", "0 no tests ran in 0.01s", "broken", "it passed before the step and fails now"),
    ("0 done", "0 12 passed in 0.10s", "passes", ""),
    # One failure from before may not hide that the rest is gone.
    ("1 1 failed, 100 passed in 0.10s", "1 ImportError while loading conftest", "worse", "it ran 101 tests before the step, and now it ends before it can say how many"),
    ("1 1 failed, 100 passed in 0.10s", "1 no tests ran in 0.01s", "worse", "it ran 0 tests, and 101 before the step"),
    ("1 1 failed, 100 passed in 0.10s", "1 1 failed, 3 passed in 0.10s", "worse", "it ran 4 tests, and 101 before the step"),
    ("1 1 failed, 100 passed in 0.10s", "0 3 passed in 0.10s", "fewer tests", "it ran 3 tests, and 101 before the step"),
    ("0 12 passed in 0.10s", "0 done", "passes", "it does not say how many tests it ran, and before the step it ran 12"),
    # Two failures without a count: only what they print tells them apart, but for the time it took.
    ("1 found 2 problems in 0.31s, 10:15:01 /tmp/a1/x", "1 found 2 problems in 12 ms, 10:16:44 /tmp/b2/x", "failed before", "it failed before the step too, so it says nothing about the step"),
    ("1 found 2 problems", "1 found 7 problems", "fails otherwise", "it failed before the step too, but printed something else then")])
def test_results_that_an_exit_code_hides(desk, before, now, word, why):
    desk.write({"odd.txt": before})
    begin(desk, "unit", "odd")
    move(desk)
    desk.write({"odd.txt": now})
    report = desk("step", "end")
    assert results(report)["odd"] == (word, why) and report["success"] == (word in ("passes", "failed before"))
    assert ("Name the tests that are gone or skipped" in report["next_action"]) == (word == "fewer tests")


def test_checks_never_run_with_the_old_packages(desk):
    begin(desk, "unit")
    move(desk, installed="1.0.0")
    report = desk("step", "end")
    assert not report["success"] and report["not_installed"] == ["helper 1.0.0 instead of 2.0.0"] and report["checks"] == [] and "old packages" in report["next_action"]
    move(desk, wanted="^3.0.0")
    report = desk("step", "end")
    assert report["disagree"] == ["package.json asks for helper ^3.0.0, and package-lock.json holds 2.0.0"] and report["checks"] == [] and "write the lockfile again" in report["next_action"]


def lagging(forge, desk, *names):
    """The packages that the disk holds in another version than the lockfile, and whether it holds any."""
    project = forge.package_projects.read(desk.root)
    return forge.installed_copies.behind(project, {lock.file: names for lock in project.locks})


def copy(name, version, folder="node_modules"):
    return {f"{folder}/{name}/package.json": {"name": name, "version": version}}


def test_a_step_does_not_begin_twice(desk):
    """To begin again after the packages moved would count what the step broke as broken before."""
    assert begin(desk, "unit")["success"] and begin(desk, "unit", "lint")["success"]  # Nothing moved in between.
    move(desk)
    report = begin(desk, "unit")
    assert not report["success"] and "is not done, and packages have moved since" in report["error"] and "`packages step end`" in report["error"]
    git(desk.root, "commit", "-qam", "step")
    assert begin(desk, "unit")["success"]  # What is committed was settled.


def test_a_step_starts_from_what_the_lockfile_holds(desk):
    """Else the upgrade of somebody else, which is not installed yet, would count as part of this one."""
    move(desk, installed="1.0.0")
    git(desk.root, "commit", "-qam", "somebody's upgrade")
    report = begin(desk, "unit")
    assert not report["success"] and report["not_installed"] == ["helper 1.0.0 instead of 2.0.0"] and report["checks"] == [] and "then begin" in report["next_action"]
    move(desk, "3.0.0")
    report = begin(desk, "unit")
    assert report["success"] and report["moved"][0] == {"package": "npm:helper", "from": ["2.0.0"], "to": "3.0.0"}
    assert "Moved before the step began, so what that broke counts as broken before (1): npm:helper 2.0.0 -> 3.0.0" in text_of(desk, "begin", "--check", runs("unit"))


def text_of(desk, *args):
    return desk("step", *args, text=True)


def test_the_end_says_when_and_where_the_step_began(desk):
    begin(desk, "unit")
    head = git(desk.root, "rev-parse", "HEAD").strip()
    report = desk("step", "end")
    assert report["began"]["commit"] == head[:12] and report["began"]["folder"] == str(desk.root) and report["began"]["at"].endswith(" UTC") and "The step began on 20" in text_of(desk, "end")
    git(desk.root, "switch", "-q", "--orphan", "other")
    git(desk.root, "commit", "-q", "--allow-empty", "-m", "another history")
    desk.write({"runner.py": RUNNER, "unit.txt": "0 12 passed in 0.10s"})
    assert "is not part of this branch" in desk("step", "end")["error"]


def test_a_step_may_end_from_a_folder_below(desk):
    """An agent's shell stays where the last command went."""
    begin(desk, "unit")
    move(desk)
    desk.write({"frontend/src/a.js": ""})
    report = desk("step", "end", folder="frontend/src")
    assert report["success"] and report["began"]["folder"] == str(desk.root) and len(report["moved"]) == 3


def test_long_lists_say_how_much_longer_they_are(forge, desk):
    names = [f"p{number}" for number in range(75)]
    manifest = {"name": "shop", "dependencies": dict.fromkeys(names, "^1.0.0")}
    desk.write({"package.json": manifest, "package-lock.json": npm_lock(manifest, dict.fromkeys(names, "1.1.0")), **{f"src/{number}.js": "" for number in range(65)}})
    for name in names:
        desk.write(copy(name, "1.1.0"))
    git(desk.root, "add", "-A")
    git(desk.root, "commit", "-qm", "many")
    desk.write({**{f"src/{number}.js": "1" for number in range(65)}, "writes.py": "import pathlib\npathlib.Path('runner.py').write_text('x')\n"})
    report = desk("step", "begin", "--check", f'"{sys.executable}" writes.py')
    assert report["success"] and len(report["uncommitted"]) == 60 and report["uncommitted_more"] == 5 and "runner.py" not in report["uncommitted"]  # Which the check wrote.
    assert " and 5 more" in "\n".join(forge.package_reports.step(report))
    desk.write({"package-lock.json": npm_lock(manifest, dict.fromkeys(names, "1.2.0"))})
    text = text_of(desk, "end")
    assert text.count("Not installed yet: ") == 60 and "and 15 more" in text


def test_a_second_lockfile_that_did_not_move_stops_nothing(desk):
    """One environment can only hold what one of them says, and one that was never installed here says nothing about the disk."""
    place = ".venv/lib/python3.12/site-packages/urllib3-%s.dist-info/METADATA"
    web, left = {"name": "site", "dependencies": {"helper": "^0.9.0"}}, {"name": "old", "dependencies": {"helper": "^0.8.0"}}
    pnpm = "lockfileVersion: '9.0'\nimporters:\n  .:\n    dependencies:\n      helper:\n        specifier: ^%s\n        version: %s\npackages:\n  helper@%s:\n    resolution: {integrity: sha512-x}\n"
    desk.write({"requirements.txt": "urllib3==2.0.7\n", "docs/requirements.txt": "urllib3==2.0.7\n", place % "2.0.7": "", ".gitignore": "node_modules/\n*.txt\n!requirements.txt\n.venv/\n",
                "website/package.json": web, "website/package-lock.json": npm_lock(web, {"helper": "0.9.0"}),
                "package-lock.json": npm_lock(left, {"helper": "0.8.0"}), "pnpm-lock.yaml": pnpm.replace("%s", "1.0.0")})  # The first of these two was left behind.
    git(desk.root, "add", "-A")
    git(desk.root, "commit", "-qm", "more lockfiles")
    assert begin(desk, "unit")["success"]
    desk.write({"package.json": {"name": "shop", "dependencies": {"helper": "^2.0.0"}}, "pnpm-lock.yaml": pnpm.replace("%s", "2.0.0"), **copy("helper", "2.0.0"),
                "requirements.txt": "urllib3==2.2.3\n", place % "2.2.3": ""})
    (desk.root / (place % "2.0.7")).unlink()
    (desk.root / (place % "2.0.7")).parent.rmdir()
    report = desk("step", "end")
    assert report["not_installed"] == [] and report["success"] and {moved["package"] for moved in report["moved"]} == {"npm:helper", "pypi:urllib3"}


@pytest.mark.skipif(sys.platform == "win32", reason="making links needs a right that Windows users lack")
def test_a_link_that_leads_to_itself_is_no_copy(forge, desk):
    (desk.root / "node_modules/helper/package.json").unlink()
    (desk.root / "node_modules/helper").rmdir()
    (desk.root / "node_modules/helper").symlink_to(desk.root / "node_modules/helper")
    assert lagging(forge, desk, ("npm", "helper")) == ([], False)


def test_each_manifest_of_a_workspace_has_its_own_copy(forge, desk):
    web = {"name": "web", "version": "1.0.0", "dependencies": {"helper": "^2.0.0", "old": "npm:deep@^3.0.0"}}
    lock = npm_lock(MANIFEST, {"helper": "1.0.0"})
    lock["packages"] |= {"packages/web": web, "node_modules/web": {"resolved": "packages/web", "link": True}, "packages/web/node_modules/helper": {"version": "2.0.0"},
                         "packages/web/node_modules/old": {"version": "3.1.0", "name": "deep"}}
    desk.write({"package.json": {**MANIFEST, "workspaces": ["packages/*"]}, "package-lock.json": lock, "packages/web/package.json": web, **copy("helper", "2.0.0", "packages/web/node_modules"),
                **copy("old", "3.1.0", "packages/web/node_modules")})
    assert lagging(forge, desk, ("npm", "helper"), ("npm", "deep")) == ([], True)
    desk.write({**copy("helper", "1.5.0", "packages/web/node_modules"), **copy("old", "3.0.0", "packages/web/node_modules")})
    assert lagging(forge, desk, ("npm", "helper"), ("npm", "deep")) == (["deep 3.0.0 instead of 3.1.0", "helper 1.5.0 instead of 2.0.0"], True)


@pytest.mark.parametrize("folder", ["node_modules", "node_modules/.pnpm/node_modules", "node_modules/.bun/node_modules"])
def test_a_package_that_came_along_can_lag_behind_too(desk, folder):
    begin(desk, "unit")
    desk.write({"package-lock.json": npm_lock(MANIFEST, {"helper": "1.0.0", "deep": "3.0.1"}), **copy("deep", "3.0.0", folder)})
    assert desk("step", "end")["not_installed"] == ["deep 3.0.0 instead of 3.0.1"]
    desk.write(copy("deep", "3.0.1", folder))
    report = desk("step", "end")
    assert report["success"] and report["gaps"] == []


def test_a_python_environment_that_lags_behind(forge, desk):
    row = '[[package]]\nname = "some-helper"\nversion = "%s"\nsource = { registry = "https://pypi.org/simple" }\n'
    place = "api/.venv/lib/python3.12/site-packages/Some_Helper-%s.dist-info/METADATA"
    desk.write({"api/pyproject.toml": '[project]\nname = "api"\ndependencies = ["some_helper>=1"]\n', "api/uv.lock": "version = 1\n" + row % "2.0", place % "1.0": ""})
    assert lagging(forge, desk, ("pypi", "some-helper")) == (["some-helper 1.0 instead of 2.0"], True)
    desk.write({"api/uv.lock": "version = 1\n" + row % "1.0.0" + row % "2.0"})  # One for each Python; 1.0 and 1.0.0 are the same.
    assert lagging(forge, desk, ("pypi", "some-helper")) == ([], True)
    desk.write({"api/uv.lock": "version = 1\n" + row % "2.0+cpu", place % "2.0+cpu": ""})
    (desk.root / (place % "1.0")).unlink()
    (desk.root / (place % "1.0")).parent.rmdir()
    assert lagging(forge, desk, ("pypi", "some-helper")) == ([], True) and lagging(forge, desk, ("pypi", "other")) == ([], False)


@pytest.mark.parametrize("tool", ["npm", "npm1", "pnpm", "pnpm7", "pnpm8", "pnpm13", "berry", "yarn1", "bun", "uv", "poetry"])
def test_what_a_real_tool_locked_agrees_with_the_manifests(forge, desk, tool):
    folder = desk.root / "copy"
    for name, body in files_of(tool).items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(body, encoding="utf-8")
    assert forge.locked_requests.Answers(forge.package_projects.read(folder)).lagging() == []


@pytest.mark.parametrize("files", [
    {**files_of("poetry"), "pyproject.toml": files_of("poetry")["pyproject.toml"] + '\n[build-system]\nrequires = ["poetry-core>=2.0.0,<3.0.0"]\nbuild-backend = "poetry.core.masonry.api"\n'},
    {**files_of("uv"), "pyproject.toml": files_of("uv")["pyproject.toml"] + '\n[build-system]\nrequires = ["hatchling"]\nbuild-backend = "hatchling.build"\n'},
    {"requirements.txt": "requests==2.31.0\ndjango>=4.2\n"},
    {"pyproject.toml": '[project]\nname = "a"\ndependencies = ["django>=4.2"]\n', "requirements-dev.txt": "pytest==8.0.0\n", "requirements.txt": "django==5.2.1\n"},
    {"package.json": {**MANIFEST, "workspaces": ["packages/*"]}, "package-lock.json": npm_lock(MANIFEST, {"helper": "1.0.0"}), "docs/package.json": {"dependencies": {"vitepress": "^1.0.0"}}},
    {"package.json": {"dependencies": {"helper": "^1.0.0"}}, "pnpm-workspace.yaml": "overrides:\n  helper: 2.0.0\n",
     "pnpm-lock.yaml": "lockfileVersion: '9.0'\nimporters:\n  .:\n    dependencies:\n      helper:\n        specifier: ^1.0.0\n        version: 2.0.0\npackages:\n  helper@2.0.0:\n    resolution: {integrity: sha512-x}\n"}],
    ids=["poetry-core", "hatchling", "a pin beside an open line", "requirements for development", "outside the workspace", "overrides of pnpm"])
def test_what_no_lockfile_answers_for_is_no_disagreement(forge, tmp_path, files):
    for name, body in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(body if isinstance(body, str) else json.dumps(body), encoding="utf-8")
    assert forge.locked_requests.Answers(forge.package_projects.read(tmp_path)).lagging() == []


def test_a_package_that_nobody_locked(desk):
    begin(desk, "unit")
    desk.write({"package.json": {"name": "shop", "dependencies": {"helper": "^1.0.0", "extra": "^2.0.0"}, "optionalDependencies": {"deep": "^4.0.0", "only-elsewhere": "1.0.0"},
                                 "peerDependencies": {"react": ">=18"}, "overrides": {"deeper": "3.0.0"}}})
    assert desk("step", "end")["disagree"] == ["package.json asks for extra ^2.0.0, and package-lock.json holds none", "package.json asks for deep ^4.0.0, and package-lock.json holds 3.0.0"]


def test_a_step_in_which_nothing_moved(desk):
    begin(desk, "unit")
    report = desk("step", "end")
    assert report["success"] and report["moved"] == [] and "No package has moved since the step began." in desk("step", "end", text=True)


def test_a_folder_without_git(desk, tmp_path):
    folder = tmp_path / "plain"
    folder.mkdir()
    (folder / "ok.py").write_text("print('1 passed in 0.10s')\n", encoding="utf-8")
    desk.root = folder
    assert desk("step", "begin", "--check", f'"{sys.executable}" ok.py')["success"]
    report = desk("step", "end")
    assert report["success"] and report["gaps"] == ["without a commit there is nothing to compare the packages with"]


def test_checks_that_never_pass_show_nothing(desk):
    report = begin(desk, "lint")
    assert not report["success"] and "none of them could show what it breaks" in report["next_action"]
    move(desk)
    report = desk("step", "end")
    assert not report["success"] and results(report)["lint"][0] == "failed before" and "nothing shows whether it works" in report["next_action"]


def test_a_check_that_does_not_finish_is_broken(desk):
    desk.write({"slow.py": "import pathlib, time\ntime.sleep(0 if pathlib.Path('unit.txt').read_text().startswith('0') else 60)\n"})
    assert desk("step", "begin", "--check", f'"{sys.executable}" slow.py', "--timeout", "3")["success"]
    move(desk)
    desk.write({"unit.txt": "1 "})
    assert results(desk("step", "end"))["slow.py"] == ("broken", "it passed before the step and fails now (it did not finish in time)")


def test_a_project_that_was_never_installed_here(desk):
    begin(desk, "unit")
    move(desk)
    (desk.root / "node_modules/helper/package.json").unlink()
    report = desk("step", "end")
    assert report["success"] and "not known which versions the checks ran with" in report["gaps"][0]


@pytest.mark.parametrize("args,words", [
    (("begin",), "Name the project's own checks, such as --check 'npm test'. Found here: npm run lint, npm run test."), (("end",), "No step has begun"),
    (("end", "--check", "x"), "The checks were named when the step began")])
def test_what_is_missing_is_said(desk, args, words):
    desk.write({"package.json": {**MANIFEST, "scripts": {"test": "x", "lint": "y", "dev": "z"}}})
    report = desk("step", *args)
    assert not report["success"] and words in report["error"]


@pytest.mark.parametrize("record", [[], {"version": 1}, {"version": 2, "checks": []}])
def test_a_record_of_another_shape_is_no_step(desk, record):
    desk.write({".nicodeen/packages/step.json": record})
    assert "No step has begun" in desk("step", "end")["error"] and begin(desk, "unit")["success"] and desk("step", "end")["success"]


def test_what_was_uncommitted_before_the_step_stays_out_of_its_commit(desk):
    desk.write({"runner.py": RUNNER + "# mine\n"})
    assert begin(desk, "unit")["uncommitted"] == ["runner.py"]


def test_saved_output_holds_no_secret(desk):
    secret = "ghp_" + "a1B2" * 9
    desk.write({"unit.txt": f"1 token {secret}"})
    report = begin(desk, "unit", "lint")
    kept = (desk.root / ".nicodeen/packages/step.json").read_text(encoding="utf-8")
    assert secret not in kept and secret not in json.dumps(report) and "token" in kept


def test_what_a_person_reads(desk):
    desk.write({"runner.py": RUNNER + "# mine\n"})
    text = desk("step", "begin", "--check", runs("unit"), "--check", runs("lint"), text=True)
    assert "passes: " in text and "12 tests)" in text and "\n  found 2 problems\n" in text and "Uncommitted before the step, so keep it out of its commit: runner.py" in text
    move(desk)
    desk.write({"unit.txt": "1 12 failed in 0.10s"})
    text = desk("step", "end", text=True)
    assert "Moved (3): npm:helper 1.0.0 -> 2.0.0; npm:deep 3.0.0 -> 3.1.0; npm:fresh new -> 1.0.0" in text and "broken: " in text and ": it passed before the step and fails now (" in text
    move(desk, installed="1.0.0")
    assert "Not installed yet: helper 1.0.0 instead of 2.0.0" in desk("step", "end", text=True)
