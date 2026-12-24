"""Which sections go on at the same time, why each other one waits, and whether several workers pay."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from attestation_support import PLAN, forge as load, run
from forge_test_helpers import run_text
from parallel_support import Part, commit_files, parallel, plan_repo, planned_project, write_files
from test_project_ledger import AUTH, BILLING

ONE, TWO, THREE, FOUR = "section-01-one", "section-02-two", "section-03-three", "section-04-four"


@pytest.fixture(scope="module")
def runtime():
    return load()


def waits(report: dict) -> dict[str, tuple[list[str], str]]:
    return {item["section"]: (item["for"], item["why"]) for item in report["waiting"]}


def meets(report: dict, *, apart: bool) -> dict[str, list[str]]:
    return {item["path"]: item["sections"] for item in report["collisions"] if item["apart"] is apart}


def test_waiting_sections_name_what_they_wait_for(runtime, tmp_path):
    repo = plan_repo(tmp_path, {ONE: Part(("src/one.py",)), TWO: Part(("src/two.py",), after=(ONE,)),
                                THREE: Part(("src/one.py", "src/three.py")), FOUR: Part(("src/four.py",))})
    report = parallel(runtime, repo, "plan", "--workers", "2")
    assert report["now"] == [ONE, FOUR]
    assert waits(report) == {TWO: ([ONE], "it builds on them"), THREE: ([ONE], "both own src/one.py")}
    assert report["layers"] == [[ONE, FOUR], [TWO, THREE]]
    assert waits(parallel(runtime, repo, "plan", "--workers", "1"))[FOUR] == ([], "every worker is busy")
    text = run_text("parallel", "plan", "--planning-dir", str(repo / PLAN), "--target-dir", str(repo), "--workers", "2", "--pretty")
    assert text.splitlines()[:6] == ["Can start now (2 of 2 workers):", f"  {ONE}", f"  {FOUR}", "Wait:",
                                     f"  {TWO}: after {ONE}", f"  {THREE}: after {ONE}: both own src/one.py"]


def test_a_chain_does_not_pay(runtime, tmp_path):
    chain = plan_repo(tmp_path / "chain", {ONE: Part(("src/one.py",)), TWO: Part(("src/two.py",), after=(ONE,)),
                                           THREE: Part(("src/three.py",), after=(TWO,))})
    report = parallel(runtime, chain, "plan", "--workers", "4")
    assert report["pays"]["worth"] is False and report["pays"]["enough"] == 1
    assert report["pays"]["why"] == "the sections wait for each other, and handing out and merging take time too"
    assert "next_command" not in report

    fan = plan_repo(tmp_path / "fan", {name: Part((f"src/{name[-3:]}.py",)) for name in (ONE, TWO, THREE, FOUR)})
    report = parallel(runtime, fan, "plan", "--workers", "8")
    assert report["pays"]["worth"] is True and 1.3 <= report["pays"]["times"] < 4
    assert report["pays"]["enough"] in (3, 4) and f"; {report['pays']['enough']} would do as well as 8" in report["pays"]["why"]
    assert f"--planning-dir {fan / PLAN}" in report["next_command"].replace("'", "") and "--workers 8" in report["next_command"]


def test_old_command_name_prints_the_same_plan(runtime, tmp_path):
    repo = plan_repo(tmp_path, {ONE: Part(("src/one.py",)), TWO: Part(("src/two.py",))})
    code, old = run(runtime, "parallel-plan", "--planning-dir", str(repo / PLAN), "--target-dir", str(repo))
    assert code == 0 and old == parallel(runtime, repo, "plan")


def test_the_longest_chain_starts_first(runtime, tmp_path):
    repo = plan_repo(tmp_path, {ONE: Part(("src/one.py",)), TWO: Part(("src/two.py",)), THREE: Part(("src/three.py",), after=(TWO,))})
    assert parallel(runtime, repo, "plan", "--workers", "1")["now"] == [TWO]


@pytest.mark.parametrize("manifest, lock", [("package.json", "pnpm-lock.yaml"), ("web/package.json", "yarn.lock"), ("pyproject.toml", "uv.lock")])
def test_two_changes_to_one_lock_file_wait_for_each_other(runtime, tmp_path, manifest, lock):
    owns = {ONE: Part((manifest,)), TWO: Part((f"tools/{manifest}",)), THREE: Part(("src/three.py",))}
    repo = plan_repo(tmp_path, owns, files={lock: "lock\n", manifest: "{}\n", f"tools/{manifest}": "{}\n"})
    report = parallel(runtime, repo, "plan", "--workers", "3")
    assert meets(report, apart=True) == {lock: [ONE, TWO]}
    assert report["now"] == [ONE, THREE] and waits(report)[TWO][0] == [ONE]
    assert parallel(runtime, repo, "plan", "--workers", "3", "--share", lock)["now"] == [ONE, TWO, THREE]


def test_migrations_run_in_the_order_of_their_numbers(runtime, tmp_path):
    repo = plan_repo(tmp_path, {ONE: Part(("migrations/0005_total.sql",)), TWO: Part(("migrations/0004_orders.sql",)),
                                THREE: Part(("other/0004_mail.sql",))}, files={"migrations/0003_users.sql": "select 1;\n"})
    report = parallel(runtime, repo, "plan", "--workers", "3")
    assert report["now"] == [TWO, THREE]
    assert waits(report) == {ONE: ([TWO], "migration 0005_total.sql runs after 0004_orders.sql")}

    same = plan_repo(tmp_path / "same", {ONE: Part(("migrations/0004_total.sql",)), TWO: Part(("migrations/0004_orders.sql",))},
                     files={"migrations/0003_users.sql": "select 1;\n"})
    report = parallel(runtime, same, "plan", "--workers", "2")
    assert report["now"] == [ONE] and waits(report)[TWO][0] == [ONE]


def test_a_file_that_lists_the_others_is_met_at_the_merge(runtime, tmp_path):
    files = {f"src/routes/{name}.ts": f"export const {name} = 1;\n" for name in ("users", "orders", "bills", "mails")}
    files["src/app.ts"] = "".join(f"import {{ {name} }} from './routes/{name}';\n" for name in ("users", "orders", "bills", "mails"))
    files["docs/words.md"] = "users and orders and bills and mails\n"  # Words, not a list of files.
    repo = plan_repo(tmp_path, {ONE: Part(("src/routes/teams.ts",)), TWO: Part(("src/routes/plans.ts",)), THREE: Part(("lib/three.ts",))}, files=files)
    report = parallel(runtime, repo, "plan", "--workers", "3")
    assert meets(report, apart=False) == {"src/app.ts": [ONE, TWO]} and not meets(report, apart=True)
    assert report["now"] == [ONE, TWO, THREE]
    report = parallel(runtime, repo, "plan", "--workers", "3", "--apart", "src/app.ts")
    assert report["now"] == [ONE, THREE] and waits(report)[TWO][0] == [ONE]
    assert "it lists the files of src/routes/" in waits(report)[TWO][1]


def test_files_that_always_changed_together_are_told(runtime, tmp_path):
    repo = plan_repo(tmp_path, {ONE: Part(("src/one.py",)), TWO: Part(("src/two.py",)), THREE: Part(("src/three.py",))},
                     files={f"src/{name}.py": "start = 1\n" for name in ("one", "two", "three")})
    commit_files(repo, [{f"src/{name}.py": f"step = {turn}\n", "schema.json": f"{name} {turn}\n"} for turn in range(4) for name in ("one", "two")])
    commit_files(repo, [{"src/three.py": f"step = {turn}\n"} for turn in range(6)])
    report = parallel(runtime, repo, "plan", "--workers", "3")
    assert meets(report, apart=False) == {"schema.json": [ONE, TWO]}
    assert next(item["why"] for item in report["collisions"]) == "it changed 4 of the last 5 times that its files changed"


def test_a_section_that_names_a_new_file_of_another_one_comes_after_it(runtime, tmp_path):
    repo = plan_repo(tmp_path, {ONE: Part(("src/one.py",), text="\nCall `load()` from `src/two.py`.\n"), TWO: Part(("src/two.py",))})
    report = parallel(runtime, repo, "plan", "--workers", "2")
    assert report["now"] == [TWO]
    assert waits(report) == {ONE: ([TWO], f"{ONE} names it, and {TWO} creates it")}
    # A file that exists is there to be read, and two sections that name each other's new files still have an order.
    write_files(repo, {"src/two.py": "def load(): ...\n"})
    assert parallel(runtime, repo, "plan", "--workers", "2")["now"] == [ONE, TWO]
    (repo / "src/two.py").unlink()
    page = repo / PLAN / "sections" / f"{TWO}.md"
    page.write_text(page.read_text() + "\nCalled by `src/one.py`.\n")
    report = parallel(runtime, repo, "plan", "--workers", "2")
    assert report["now"] == [TWO] and not report["blocked_or_cyclic"]


def test_ready_units_of_a_project_are_taken_together(runtime, tmp_path):
    repo, project = planned_project(tmp_path)
    code, report = run(runtime, "parallel", "plan", "--project-dir", str(project), "--target-dir", str(repo), "--workers", "4")
    assert code == 0, report
    assert report["now"] == [f"{AUTH}/section-01-auth", f"{AUTH}/section-02-auths", "03-search/section-01-search", "03-search/section-02-searchs"]
    assert report["other_units"] == {BILLING: f"waits for {AUTH}", "04-mail": "has no plan yet"}
    assert "--project-dir" in report["next_command"]


def test_a_file_that_two_sections_declare_can_be_shared(runtime, tmp_path):
    """Then only what else they both own keeps them apart."""
    repo = plan_repo(tmp_path, {ONE: Part(("src/one.py", "web/routes.py", "docs/a.md")), TWO: Part(("src/two.py", "web/routes.py", "docs"))})
    def now(*share: str) -> tuple[list[str], list[str]]:
        report = parallel(runtime, repo, "plan", "--workers", "2", *(word for path in share for word in ("--share", path)))
        return report["now"], [item["why"] for item in report["waiting"]]
    assert now() == ([ONE], ["both own docs and web/routes.py"])
    assert now("web/") == ([ONE], ["both own docs"])
    assert now("web/", "docs/a.md") == ([ONE, TWO], [])


def test_a_folder_without_git_is_judged_by_names_alone(runtime, tmp_path):
    repo = plan_repo(tmp_path, {ONE: Part(("src/one.py",)), TWO: Part(("src/two.py",))})
    plain = tmp_path / "plain"
    (repo / "planning").rename(plain)
    code, report = run(runtime, "parallel", "plan", "--planning-dir", str(plain / Path(PLAN).name), "--target-dir", str(tmp_path), "--workers", "2")
    assert code == 0 and report["now"] == [ONE, TWO] and report["collisions"] == []


def test_odd_names_are_read_and_a_commit_that_touched_everything_tells_nothing(runtime, tmp_path):
    odd = "src/od'd na me.py" if os.name == "nt" else "src/od'd na\tme.py"  # Windows allows no tab in a name.
    repo = plan_repo(tmp_path, {ONE: Part(("src/one.py",)), TWO: Part(("src/two.py",))}, files={"src/one.py": "a = 1\n", "src/two.py": "a = 1\n"})
    commit_files(repo, [{odd: f"{turn}\n", "src/one.py": f"a = {turn}\n", "src/two.py": f"b = {turn}\n"} for turn in range(4)]
                 + [{f"wide/{number}.py": f"{turn}\n" for number in range(60)} | {"src/one.py": f"wide = {turn}\n"} for turn in range(5)])
    report = parallel(runtime, repo, "plan", "--workers", "2")
    assert set(meets(report, apart=False)) == {odd, "src/one.py", "src/two.py"} and report["now"] == [ONE, TWO]
