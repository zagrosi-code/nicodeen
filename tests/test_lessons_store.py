"""The lessons store: `.nicodeen/lessons.md` (Forge-era `.forge/lessons.md`) and the `*.md` files directly in the
state folder's `lessons/` folder. Each file keeps its caps while the store grows, and receipts, exhibits and the rules
check's change skip exactly the store's files."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

import test_lessons as lesson_tests
import test_rules as rule_tests
import test_usertest_exhibits as exhibit_tests
from attestation_support import new_repository
from forge_test_helpers import ROOT, load_zagrosi_module
from test_compact_plan import make_plan

ENTRY = lesson_tests.ENTRY
NEXT = ("Move whole entries from each file over a cap into another .md file directly in {folder}/, such as one named "
        "for the area their paths cover, and retire entries whose retire_when holds; the store has no total cap.")


@pytest.fixture(scope="module")
def forge():
    return load_zagrosi_module()


write = rule_tests.write


def entry(title, fields="", when="changing the retry queue"):
    return f"## {title}\n{fields}applies_when: {when}\nretire_when: the queue deduplicates deliveries itself\n"


def area_files(root, count=10, per_file=30, state=".nicodeen"):
    """`count` folder files of `per_file` distinct lessons each, by name; their paths."""
    names = [f"{state}/lessons/area-{number:02d}.md" for number in range(count)]
    for number, name in enumerate(names):
        write(root, name, "".join(entry(f"Area {number} lesson {index}") for index in range(per_file)))
    return names


@pytest.fixture
def target(tmp_path):
    path = tmp_path / "repo"
    write(path, "src/labels.py", "def normalize(value):\n    return value.strip()\n")
    write(path, "tests/test_labels.py", "def test_trim_edges():\n    assert True\n")
    return path


# The store ----------------------------------------------------------------------------------------------------------

def test_a_store_keeps_hundreds_of_lessons_in_capped_files(forge, tmp_path):
    names = area_files(tmp_path)
    sizes = [len((tmp_path / name).read_bytes()) for name in names]
    assert forge.lessons.check(tmp_path) == {
        "path": ".nicodeen/lessons", "entries": 300, "bytes": sum(sizes),
        "files": [{"path": name, "entries": 30, "bytes": size} for name, size in zip(names, sizes)],
        "problems": [], "success": True}
    rules, warnings = forge.rule_sources.load(tmp_path)
    assert warnings == [] and [rule["source"] for rule in rules] == [name for name in names for _ in range(30)]

    write(tmp_path, ".nicodeen/lessons.md", entry("Pin the clock in tests"))
    report = forge.lessons.check(tmp_path)
    assert report["success"] and report["path"] == ".nicodeen/lessons.md" and report["entries"] == 301, report
    assert [item["path"] for item in report["files"]] == [".nicodeen/lessons.md", *names]
    rules, _ = forge.rule_sources.load(tmp_path)
    assert len(rules) == 301 and rules[0]["source"] == ".nicodeen/lessons.md" and rules[1]["source"] == names[0]


def test_a_store_of_lessons_md_alone_keeps_todays_report(forge, tmp_path):
    write(tmp_path, ".nicodeen/lessons.md", ENTRY)
    (tmp_path / ".nicodeen/lessons").mkdir()  # an empty folder adds no file
    assert forge.lessons.check(tmp_path) == {"path": ".nicodeen/lessons.md", "entries": 1, "bytes": len(ENTRY),
                                             "problems": [], "success": True}
    own = write(tmp_path / "own", ".nicodeen/lessons.md", (ROOT / ".nicodeen/lessons.md").read_bytes())
    report = forge.lessons.check(own.parent.parent)
    assert report["success"] and "files" not in report and report["path"] == ".nicodeen/lessons.md", report


@pytest.mark.parametrize("name", [".nicodeen/lessons.md", ".nicodeen/lessons/jobs.md", ".forge/lessons/jobs.md"])
def test_each_file_keeps_its_caps_and_a_full_one_says_where_entries_go(forge, tmp_path, name):
    folder = f"{name.split('/')[0]}/lessons"
    write(tmp_path, name, "".join(entry(f"Retry lesson {index}") for index in range(31)))
    report = forge.lessons.check(tmp_path)
    assert report["problems"] == [f"{name} has 31 entries; the cap is 30. Retire or merge entries."], report
    assert report["next_action"] == NEXT.format(folder=folder)
    # A full file still governs while its entries move.
    assert len(forge.lessons.rules(tmp_path)[0]) == 31

    text = entry("Retry lesson")
    write(tmp_path, name, text + "x" * (12_001 - len(text)))
    report = forge.lessons.check(tmp_path)
    assert report["problems"] == [f"{name} has 12001 bytes; the cap is 12000. Retire or merge entries."], report
    assert report["next_action"] == NEXT.format(folder=folder)

    write(tmp_path, name, "".join(entry(f"Retry lesson {index}") for index in range(30)))
    assert "next_action" not in forge.lessons.check(tmp_path)


def test_ids_stay_unique_across_the_store(forge, tmp_path):
    write(tmp_path, ".nicodeen/lessons.md", entry("Retry jobs once", "id: retry-once\n"))
    write(tmp_path, ".nicodeen/lessons/jobs.md", entry("Retry jobs twice", "id: retry-once\n"))
    assert forge.lessons.check(tmp_path)["problems"] == [
        ".nicodeen/lessons/jobs.md: Lesson 'Retry jobs twice' repeats the id 'retry-once' of lesson 'Retry jobs once' "
        "in .nicodeen/lessons.md."]
    rules, warnings = forge.lessons.rules(tmp_path)
    assert [rule["title"] for rule in rules] == ["Retry jobs once"]
    assert warnings == [".nicodeen/lessons/jobs.md: lesson 'Retry jobs twice' is skipped until the lessons gate's "
                        "problems with it are fixed."]
    # Between folder files, the file read first by name keeps the id.
    (tmp_path / ".nicodeen/lessons.md").unlink()
    write(tmp_path, ".nicodeen/lessons/a-jobs.md", entry("Retry jobs once", "id: retry-once\n"))
    assert forge.lessons.check(tmp_path)["problems"] == [
        ".nicodeen/lessons/jobs.md: Lesson 'Retry jobs twice' repeats the id 'retry-once' of lesson 'Retry jobs once' "
        "in .nicodeen/lessons/a-jobs.md."]


def test_problems_and_warnings_about_a_folder_entry_name_its_file(forge, tmp_path):
    write(tmp_path, ".nicodeen/lessons.md", "## Pin the clock\napplies_when: a test reads the time\n")
    write(tmp_path, ".nicodeen/lessons/jobs.md", "## Keep jobs small\nLevel: must\napplies_when: adding a job\n")
    report = forge.lessons.check(tmp_path)
    assert report["problems"] == ["Lesson 'Pin the clock' lacks retire_when.",
                                  ".nicodeen/lessons/jobs.md: Lesson 'Keep jobs small' lacks retire_when."], report
    warning = (".nicodeen/lessons/jobs.md: Lesson 'Keep jobs small' has Level: on line 2, which does not count; "
               "write level: in lowercase at the start of the line.")
    assert report["warnings"] == [warning] and forge.lessons.rules(tmp_path)[1] == [warning]


def test_a_subfolder_warns_that_its_lessons_are_not_read(forge, tmp_path):
    write(tmp_path, ".nicodeen/lessons/jobs.md", ENTRY)
    write(tmp_path, ".nicodeen/lessons/old/jobs.md", ENTRY)
    write(tmp_path, ".nicodeen/lessons/notes.txt", "Not a lesson.\n")
    warning = (".nicodeen/lessons/old is a folder inside .nicodeen/lessons, so its lessons are not read; move its "
               "files directly into .nicodeen/lessons.")
    report = forge.lessons.check(tmp_path)
    assert report["success"] and report["entries"] == 1 and report["warnings"] == [warning], report
    # Only the lessons gate warns; rules read the folder's own file and repeat nothing.
    rules, warnings = forge.lessons.rules(tmp_path)
    assert [rule["source"] for rule in rules] == [".nicodeen/lessons/jobs.md"] and warnings == []


@pytest.mark.parametrize("link", [".nicodeen/lessons", ".nicodeen/lessons/linked.md"])
def test_a_linked_folder_or_file_is_a_problem(forge, tmp_path, link):
    outside, target = tmp_path / "outside", tmp_path / "target"
    write(outside, "linked.md", ENTRY)
    write(target, ".nicodeen/lessons/jobs.md" if link.endswith(".md") else ".nicodeen/notes.md", ENTRY)
    try:
        (target / link).symlink_to(outside / "linked.md" if link.endswith(".md") else outside)
    except OSError as error:
        pytest.skip(f"symlinks unavailable: {error}")
    report = forge.lessons.check(target)
    assert not report["success"] and report["problems"] == [f"{link} is reached through a symbolic link."], report
    rules, warnings = forge.lessons.rules(target)
    assert warnings == [f"{link} is skipped: {link} is reached through a symbolic link."]
    assert [rule["source"] for rule in rules] == ([".nicodeen/lessons/jobs.md"] if link.endswith(".md") else [])


def test_the_store_reads_exactly_the_files_receipts_skip(forge, tmp_path):
    folder = ".nicodeen/lessons"
    for name in ("a.md", "B.MD", "c.py", "old/d.md"):
        write(tmp_path, f"{folder}/{name}", entry(f"Lesson in {name}"))
    found = [f"{folder}/{name}" for name in ("B.MD", "a.md", "c.py", "old/d.md")]
    try:
        (tmp_path / folder / "e.md").symlink_to(tmp_path / folder / "a.md")
        found.append(f"{folder}/e.md")
    except OSError:  # symlinks unavailable: the other names still show the rule
        pass
    report = forge.lessons.check(tmp_path)
    assert [item["path"] for item in report["files"]] == [path for path in found if forge.lessons.is_lesson_path(path)]
    assert {rule["source"] for rule in forge.lessons.rules(tmp_path)[0]} == {f"{folder}/B.MD", f"{folder}/a.md"}


def test_an_unusable_folder_file_skips_only_itself(forge, tmp_path):
    write(tmp_path, ".nicodeen/lessons/bad.md", b"## Bad bytes\n\xff\n")
    write(tmp_path, ".nicodeen/lessons/jobs.md", ENTRY)
    report = forge.lessons.check(tmp_path)
    assert report["entries"] == 1 and report["problems"] == [".nicodeen/lessons/bad.md is not UTF-8 text."], report
    rules, warnings = forge.lessons.rules(tmp_path)
    assert [rule["source"] for rule in rules] == [".nicodeen/lessons/jobs.md"]
    assert warnings == [".nicodeen/lessons/bad.md is skipped: .nicodeen/lessons/bad.md is not UTF-8 text."]


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="named pipes need POSIX")
def test_a_pipe_named_like_a_lesson_is_never_read(forge, tmp_path):
    write(tmp_path, ".nicodeen/lessons/jobs.md", ENTRY)
    os.mkfifo(tmp_path / ".nicodeen/lessons/pipe.md")
    report = forge.lessons.check(tmp_path)
    assert report["entries"] == 1 and report["problems"] == [".nicodeen/lessons/pipe.md is not a regular file."]


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="needs a POSIX user permissions bind")
def test_folders_out_of_reach_are_problems_never_crashes(forge, tmp_path):
    locked = write(tmp_path, "outside/locked/dir/a.md", ENTRY).parent.parent
    linked, beside, closed = (tmp_path / name for name in ("linked", "beside", "closed"))
    write(linked, ".nicodeen/lessons.md", ENTRY)
    write(beside, ".nicodeen/lessons/jobs.md", ENTRY)
    write(closed, ".nicodeen/lessons/jobs.md", ENTRY)
    try:
        (linked / ".nicodeen/lessons").symlink_to(locked / "dir")
        (beside / ".nicodeen/lessons/shared").symlink_to(locked / "dir")
    except OSError as error:
        pytest.skip(f"symlinks unavailable: {error}")
    locked.chmod(0)
    (closed / ".nicodeen/lessons").chmod(0)
    try:
        report = forge.lessons.check(linked)
        assert report["entries"] == 1, report
        assert report["problems"] == [".nicodeen/lessons is reached through a symbolic link."]
        # A link that is not a lesson is never followed, so the folder's lessons still count.
        assert forge.lessons.check(beside) == {"path": ".nicodeen/lessons", "entries": 1, "bytes": len(ENTRY),
                                               "files": [{"path": ".nicodeen/lessons/jobs.md", "entries": 1,
                                                          "bytes": len(ENTRY)}], "problems": [], "success": True}
        report = forge.lessons.check(closed)
        assert report["problems"] == [".nicodeen/lessons cannot be read: Permission denied."], report
        assert forge.lessons.rules(closed) == ([], [".nicodeen/lessons is skipped: .nicodeen/lessons cannot be read: "
                                                    "Permission denied."])
    finally:
        locked.chmod(0o755)
        (closed / ".nicodeen/lessons").chmod(0o755)


def test_rules_never_read_a_file_too_large_to_use(forge, tmp_path, monkeypatch):
    write(tmp_path, ".nicodeen/lessons.md", ENTRY + "x" * 256 * 1024)
    write(tmp_path, ".nicodeen/lessons/jobs.md", entry("Retry jobs once"))
    read, read_bytes = [], Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda path: read.append(path.name) or read_bytes(path))
    rules, warnings = forge.lessons.rules(tmp_path)
    assert [rule["source"] for rule in rules] == [".nicodeen/lessons/jobs.md"] and read == ["jobs.md"]
    assert warnings == [".nicodeen/lessons.md is skipped: it is over 256 KiB."]
    # The lessons gate still reads it whole, to count what it holds.
    assert forge.lessons.check(tmp_path)["entries"] == 2


def test_lessons_in_both_state_folders_are_one_problem(forge, tmp_path):
    write(tmp_path, ".forge/lessons/jobs.md", ENTRY)
    report = forge.lessons.check(tmp_path)
    assert report["success"] and report["path"] == ".forge/lessons", report
    assert [item["path"] for item in report["files"]] == [".forge/lessons/jobs.md"]

    write(tmp_path, ".nicodeen/lessons.md", ENTRY)
    problem = ".forge/lessons and .nicodeen/lessons.md both exist; move the lessons in .forge into .nicodeen."
    assert forge.lessons.check(tmp_path) == {"path": ".nicodeen/lessons.md", "entries": 0, "bytes": 0,
                                             "problems": [problem], "success": False}
    assert forge.lessons.rules(tmp_path) == ([], [f".nicodeen/lessons.md is skipped: {problem}"])


@pytest.mark.parametrize(("relative", "stored"), [
    (".nicodeen/lessons.md", True), (".forge/lessons.md", True), (".nicodeen/lessons/jobs.md", True),
    (".forge/lessons/Jobs.MD", True), (".nicodeen/lessons/jobs.py", False), (".nicodeen/lessons/old/jobs.md", False),
    (".nicodeen/notes.md", False), ("lessons/jobs.md", False), ("src/.nicodeen/lessons/jobs.md", False)])
def test_store_paths_are_exactly_its_files(forge, relative, stored):
    assert forge.lessons.is_lesson_path(relative) is stored


# What skips the store -----------------------------------------------------------------------------------------------

def test_receipts_skip_folder_lessons(forge, capsys, tmp_path, target):
    planning = make_plan(tmp_path / "plan")
    code, payload = lesson_tests.finish(forge, capsys, planning, target)
    assert code == 0 and "lessons" not in lesson_tests.gate_names(payload), payload["blocking_gates"]
    # Learn may add a folder lesson after the integration capture; the lessons gate then checks it.
    write(target, ".nicodeen/lessons/jobs.md", ENTRY)
    code, payload = lesson_tests.postflight(forge, capsys, planning, target)
    assert code == 0 and "lessons" in lesson_tests.gate_names(payload), payload["blocking_gates"]


@pytest.mark.parametrize("stray", [".nicodeen/lessons/jobs.py", ".nicodeen/lessons/old/jobs.md"])
def test_other_files_in_the_lessons_folder_still_stale_receipts(forge, capsys, tmp_path, target, stray):
    planning = make_plan(tmp_path / "plan")
    assert lesson_tests.finish(forge, capsys, planning, target)[0] == 0
    write(target, stray, ENTRY)
    code, payload = lesson_tests.postflight(forge, capsys, planning, target)
    assert code == 1 and payload["blocking_gates"] == ["integration-verification"], payload["blocking_gates"]


def test_exhibits_skip_exactly_the_store(forge, tmp_path):
    repo, evidence = new_repository(tmp_path / "repo"), tmp_path / "evidence"
    write(evidence, "home.png", exhibit_tests.PNG)
    write(repo, ".nicodeen/lessons/jobs.md", ENTRY)
    code, result = exhibit_tests.exhibit(forge, repo, evidence, "home.png", "REQ-001")
    assert code == 0 and result["exhibit"]["dirty"] is False, result
    write(repo, ".nicodeen/lessons/jobs.py", "VALUE = 1\n")
    code, result = exhibit_tests.exhibit(forge, repo, evidence, "home.png", "REQ-001")
    assert code == 0 and result["exhibit"]["dirty"] is True, result


def test_the_rules_change_leaves_out_exactly_the_store(forge, capsys, tmp_path):
    target, planning = rule_tests.labels_target(tmp_path / "repo"), make_plan(tmp_path / "plan")
    rule_tests.setup(forge, capsys, planning, target)
    for name in (".nicodeen/lessons.md", ".nicodeen/lessons/jobs.md", ".nicodeen/lessons/jobs.py",
                 ".nicodeen/lessons/old/jobs.md"):
        write(target, name, rule_tests.PLAIN)
    code, payload = rule_tests.select(forge, capsys, target, "--planning-dir", str(planning), "--stage", "finish")
    assert code == 0 and payload["touched"] == [".nicodeen/lessons/jobs.py", ".nicodeen/lessons/old/jobs.md"], payload


def test_rules_select_ranks_folder_lessons_as_lessons(forge, capsys, tmp_path):
    write(tmp_path, ".actual/rules/plain.md", "### Rules\n- **R-ALL-001** MUST: Keep labels pure.\n")
    write(tmp_path, ".nicodeen/lessons/labels.md", rule_tests.lesson("Labels log nothing", "labels-quiet", "**"))
    code, payload = rule_tests.select(forge, capsys, tmp_path, "--touched", "src/labels.py")
    assert code == 0 and rule_tests.ids(payload) == ["labels-quiet", "R-ALL-001"], payload


def test_rules_select_keeps_lessons_that_need_no_verdict_within_the_budget(forge, capsys, tmp_path):
    large_store(tmp_path)
    write(tmp_path, ".nicodeen/lessons/rules.md", rule_tests.lesson("Area 4 must", "area4-must", "area04/**"))
    write(tmp_path, ".actual/rules/areas.md", "### Rules\n- **R-AREA-001** SHOULD: Keep areas apart.\n")
    touched = ("--touched", "area03/a.py", "--touched", "area04/a.py")
    code, complete = rule_tests.select(forge, capsys, tmp_path, *touched, "--limit", "all")
    rows = complete["rules"]
    must = len(rows[0]["text"].encode())
    fit = (12_000 - must) // 360
    # The MUST lesson ranks first, the area lessons fill what is left of the budget, and rule files always stay.
    assert [row["id"] or row["source"] for row in rows] == ["area4-must", *[".nicodeen/lessons/area-03.md"] * 30,
                                                            *[".nicodeen/lessons/area-04.md"] * (fit - 30),
                                                            "R-AREA-001"], rows
    assert must + 360 * fit <= 12_000 < must + 360 * (fit + 1)
    assert complete["warnings"][-1] == (f"{60 - fit} more lessons match here but are left out past the 12,000-byte "
                                        "lessons budget, which never drops a MUST or MUST NOT lesson.")
    code, limited = rule_tests.select(forge, capsys, tmp_path, *touched)
    assert limited["rules"] == rows[:8] and limited["omitted"] == rows[8:]


def test_rules_select_never_leaves_out_a_must_lesson(forge, capsys, tmp_path):
    write(tmp_path, ".nicodeen/lessons.md", rule_tests.lesson("Huge must", "huge-must", "src/**") + "x" * 13_000 + "\n"
          + entry("Labels stay pure", "paths: src/**\n"))
    code, payload = rule_tests.select(forge, capsys, tmp_path, "--touched", "src/labels.py")
    assert code == 0 and rule_tests.ids(payload) == ["huge-must"], payload
    assert payload["warnings"] == ["1 more lesson matches here but is left out past the 12,000-byte lessons budget, "
                                   "which never drops a MUST or MUST NOT lesson."]


def test_a_binding_folder_lesson_written_after_the_check_waits_for_the_next_run(forge, capsys, tmp_path):
    target, planning = rule_tests.labels_target(tmp_path / "plain", repository=False), make_plan(tmp_path / "plan")
    write(target, ".nicodeen/lessons.md", rule_tests.RULES)
    rule_tests.setup(forge, capsys, planning, target)
    rule_tests.finish(forge, capsys, planning, target)
    verdicts = [rule_tests.verdict("labels-pure", "followed", "return value.strip()"),
                rule_tests.verdict("no-sleep", "not_applicable", "No test in this change waits.")]
    assert rule_tests.check(forge, capsys, planning, target, "finish", verdicts)[0] == 0
    write(target, ".nicodeen/lessons/labels.md", rule_tests.lesson("Labels log nothing", "labels-quiet", "src/**"))
    code, payload = rule_tests.postflight(forge, capsys, planning, target)
    assert code == 0 and rule_tests.rules_gate(payload)[1]["payload"]["state"] == "conforming: 2 MUST rules checked"
    assert "labels-quiet written after the check waits for the next run" in payload["warnings"], payload["warnings"]


# lessons select -----------------------------------------------------------------------------------------------------

def select_lessons(forge, capsys, target, *args):
    return lesson_tests.invoke(forge, capsys, "lessons", "select", "--target-dir", str(target), *args)


def sized(title, paths, size=360):
    """A lesson scoped to `paths` whose text, as `lessons select` loads it, takes `size` bytes."""
    head = f"{title}\npaths: {paths}\napplies_when: changing {paths}\nretire_when: the code under it is removed\n"
    return f"## {head}{'x' * (size - len(head))}\n"


def large_store(root):
    """300 lessons of 360 bytes in ten folder files of 30, each file scoped to its own area."""
    for number in range(10):
        write(root, f".nicodeen/lessons/area-{number:02d}.md",
              "".join(sized(f"Area {number} lesson {index}", f"area{number:02d}/**") for index in range(30)))
    # A scoped lesson in lessons.md loads only through its paths, never as a project-wide lesson.
    write(root, ".nicodeen/lessons.md", entry("Pin the clock in tests", when="a test reads the time")
          + entry("Keep commits small", when="committing work") + entry("Scoped wide lesson", "paths: area09/**\n"))
    write(root, ".nicodeen/lessons/jobs.md", entry("Retry jobs once", "paths: area03/jobs/**\n")
          + entry("Retry jobs twice", "superseded_by: retry-once\npaths: area03/**\n")
          + entry("Retry jobs thrice", "id: thrice\nlevel: maybe\npaths: area03/**\n"))


def loaded(payload):
    return [(lesson["title"], lesson["match"]["by"]) for lesson in payload["lessons"]]


def test_a_large_store_loads_the_lessons_for_the_touched_files_first_within_the_budget(forge, capsys, tmp_path):
    large_store(tmp_path)
    code, payload = select_lessons(forge, capsys, tmp_path, "--touched", "area03/jobs/retry.py")
    assert code == 0 and payload["status"] == "selected" and payload["budget"] == 12_000, payload["status"]
    assert payload["store"] == {"files": 12, "lessons": 304} and payload["touched"] == ["area03/jobs/retry.py"]
    # The deepest pattern ranks first, then the area's lessons in file order, then the project-wide lessons.
    assert loaded(payload) == [("Retry jobs once", "path"),
                               *((f"Area 3 lesson {index}", "path") for index in range(30)),
                               ("Pin the clock in tests", "root"), ("Keep commits small", "root")]
    assert payload["lessons"][0]["match"] == {"by": "path", "pattern": "area03/jobs/**", "file": "area03/jobs/retry.py",
                                              "depth": 2}
    assert payload["used"] == sum(len(lesson["text"].encode()) for lesson in payload["lessons"]) <= 12_000
    assert payload["omitted"] == 0 and "next_action" not in payload
    assert payload["warnings"] == [".nicodeen/lessons/jobs.md: lesson 'Retry jobs thrice' is skipped until the "
                                   "lessons gate's problems with it are fixed."]


def test_lessons_that_do_not_fit_are_counted_with_a_next_action(forge, capsys, tmp_path):
    large_store(tmp_path)
    code, payload = select_lessons(forge, capsys, tmp_path, "--touched", "area03/a.py", "--touched", "area04/a.py")
    assert code == 0 and payload["status"] == "selected" and payload["used"] <= 12_000, payload["status"]
    titles = [title for title, _ in loaded(payload)]
    assert titles[:30] == [f"Area 3 lesson {index}" for index in range(30)] and "Area 4 lesson 0" in titles
    omitted = 60 + 2 - len(titles)
    assert omitted > 1 and payload["omitted"] == omitted
    assert payload["next_action"] == (f"{omitted} lessons that apply here did not fit the 12,000-byte budget; work "
                                      "from the lessons returned and select once per start: a later start whose "
                                      "touched files and words match fewer lessons can load them.")


def test_a_lesson_too_large_for_what_is_left_is_passed_over_for_smaller_ones(forge, capsys, tmp_path):
    write(tmp_path, ".nicodeen/lessons/a.md", "".join(sized(f"Area lesson {index}", "area/**") for index in range(30)))
    write(tmp_path, ".nicodeen/lessons/b.md", sized("Large area lesson", "area/**", 1_500)
          + "".join(sized(f"Late area lesson {index}", "area/**") for index in range(3)))
    code, payload = select_lessons(forge, capsys, tmp_path, "--touched", "area/a.py")
    assert code == 0 and payload["status"] == "selected" and payload["used"] == 33 * 360, payload["status"]
    assert "Large area lesson" not in [title for title, _ in loaded(payload)] and len(payload["lessons"]) == 33
    assert payload["omitted"] == 1
    assert payload["next_action"] == ("1 lesson that applies here did not fit the 12,000-byte budget; work from the "
                                      "lessons returned and select once per start: a later start whose touched files "
                                      "and words match fewer lessons can load it.")


def test_a_store_under_the_budget_loads_whole_with_its_matches_first(forge, capsys, tmp_path):
    write(tmp_path, ".nicodeen/lessons.md", entry("Keep commits small", when="committing work")
          + entry("Old commits", "superseded_by: commits\n") + entry("Bad level", "id: bad\nlevel: maybe\n")
          + entry("Pin the queue", "paths: queue/**\n"))
    write(tmp_path, ".nicodeen/lessons/jobs.md", entry("Retry jobs once", "paths: jobs/**\n"))
    write(tmp_path, ".nicodeen/lessons/testing.md", entry("Clock skew breaks tokens", when="a test reads the time")
          + entry("Freeze the suite", when="a test reads the clock or the time"))
    code, payload = select_lessons(forge, capsys, tmp_path, "--words", "clock token")
    assert code == 0 and payload["status"] == "all" and payload["omitted"] == 0, payload
    assert loaded(payload) == [("Clock skew breaks tokens", "words"), ("Keep commits small", "root"),
                               ("Pin the queue", "store"), ("Retry jobs once", "store"), ("Freeze the suite", "store")]
    assert payload["lessons"][0]["match"] == {"by": "words", "words": ["clock", "token"]}
    assert payload["store"] == {"files": 3, "lessons": 5}
    assert payload["used"] == sum(len(lesson["text"].encode()) for lesson in payload["lessons"])
    # A lesson's applies_when counts as its words.
    code, payload = select_lessons(forge, capsys, tmp_path, "--words", "clock", "--words", "time")
    assert [title for title, by in loaded(payload) if by == "words"] == ["Clock skew breaks tokens",
                                                                         "Freeze the suite"]


def test_a_lesson_lacking_its_conditions_governs_but_never_loads(forge, capsys, tmp_path):
    write(tmp_path, ".nicodeen/lessons.md", entry("Keep commits small", when="committing work")
          + "## Pin the clock\nid: clock\nlevel: SHOULD\napplies_when: a test reads the time\n")
    write(tmp_path, ".nicodeen/lessons/jobs.md", "## Retry jobs once\npaths: jobs/**\nretire_when: never\n")
    code, payload = select_lessons(forge, capsys, tmp_path, "--touched", "jobs/a.py", "--words", "clock")
    assert code == 0 and loaded(payload) == [("Keep commits small", "root")], payload
    assert payload["store"] == {"files": 2, "lessons": 1}
    assert payload["warnings"] == [".nicodeen/lessons.md: lesson 'Pin the clock' never loads: it lacks retire_when.",
                                   ".nicodeen/lessons/jobs.md: lesson 'Retry jobs once' never loads: it lacks "
                                   "applies_when."]
    write(tmp_path, ".nicodeen/lessons/jobs.md", "## Retry jobs once\npaths: jobs/**\n")
    code, payload = select_lessons(forge, capsys, tmp_path, "--touched", "jobs/a.py")
    assert payload["warnings"][-1] == (".nicodeen/lessons/jobs.md: lesson 'Retry jobs once' never loads: it lacks "
                                       "applies_when and retire_when.")
    # As rules they govern as before, so a store of lessons.md alone keeps its rules exactly.
    assert [rule["title"] for rule in forge.lessons.rules(tmp_path)[0]] == ["Keep commits small", "Pin the clock",
                                                                           "Retry jobs once"]


def test_the_budget_counts_utf8_bytes(forge, capsys, tmp_path):
    # An arrow takes three bytes, so these lessons hold fewer than 12,000 characters but more than 12,000 bytes.
    write(tmp_path, ".nicodeen/lessons/area.md", "".join(
        f"## Arrow lesson {index}\npaths: area/**\napplies_when: changing area/\nretire_when: area/ is gone\n"
        f"{'→' * 1_500}\n" for index in range(3)))
    texts = [lesson["text"] for lesson in forge.lessons.loadable(tmp_path)[0]]
    assert sum(map(len, texts)) < 12_000 < sum(len(text.encode()) for text in texts)
    code, payload = select_lessons(forge, capsys, tmp_path, "--touched", "area/a.py")
    assert code == 0 and payload["status"] == "selected" and payload["omitted"] == 1, payload["status"]
    assert payload["used"] == sum(len(text.encode()) for text in texts[:2]) <= 12_000


def test_lessons_that_fill_the_budget_to_the_byte_all_load(forge, capsys, tmp_path):
    write(tmp_path, ".nicodeen/lessons/area.md", "".join(sized(f"Area lesson {index}", "area/**", 400)
                                                         for index in range(30)))
    code, payload = select_lessons(forge, capsys, tmp_path, "--touched", "area/a.py")
    assert (payload["status"], payload["used"], len(payload["lessons"])) == ("all", 12_000, 30)
    # With one more lesson elsewhere, the area's lessons still fill the budget to the byte.
    write(tmp_path, ".nicodeen/lessons/other.md", sized("Other lesson", "other/**", 400))
    code, payload = select_lessons(forge, capsys, tmp_path, "--touched", "area/a.py")
    assert (payload["status"], payload["used"], len(payload["lessons"]), payload["omitted"]) == (
        "selected", 12_000, 30, 0)


def test_binding_project_wide_lessons_fill_before_advisory_ones(forge, capsys, tmp_path):
    notes = "".join(entry(f"Project note {index}", when="changing anything") + "x" * 300 + "\n" for index in range(40))
    write(tmp_path, ".nicodeen/lessons.md", notes + entry("Never commit secrets", "id: secrets\nlevel: MUST NOT\n",
                                                          when="committing work")
          + entry("Pin versions", "id: pins\nlevel: SHOULD\n", when="adding a dependency"))
    code, payload = select_lessons(forge, capsys, tmp_path, "--touched", "src/app.py")
    assert code == 0 and payload["status"] == "selected" and payload["used"] <= 12_000, payload["status"]
    # A MUST or MUST NOT lesson that applies everywhere comes before the advisory ones, which keep file order; the
    # smaller lesson after them still fits.
    titles = [title for title, by in loaded(payload) if by == "root"]
    notes = [title for title in titles if title.startswith("Project note")]
    assert titles == ["Never commit secrets", *notes, "Pin versions"]
    assert notes == [f"Project note {index}" for index in range(len(notes))] and len(notes) < 40
    assert payload["omitted"] == 42 - len(titles) > 0


def test_a_lesson_larger_than_the_budget_never_loads_and_says_so(forge, capsys, tmp_path):
    write(tmp_path, ".nicodeen/lessons.md", entry("Keep commits small", when="committing work")
          + sized("Huge lesson", "huge/**", 13_000))
    code, payload = select_lessons(forge, capsys, tmp_path, "--touched", "huge/a.py")
    assert code == 0 and loaded(payload) == [("Keep commits small", "root")], payload["lessons"]
    assert payload["status"] == "selected" and payload["omitted"] == 0 and "next_action" not in payload
    assert payload["warnings"] == [".nicodeen/lessons.md: lesson 'Huge lesson' never loads: its 13,000 bytes exceed "
                                   "the 12,000-byte budget; split it into smaller lessons."]


def test_lessons_select_explains_its_options(forge, capsys):
    with pytest.raises(SystemExit):
        forge.entrypoint.main(["lessons", "select", "--help"])
    usage = " ".join(capsys.readouterr().out.split())
    for option in ("--target-dir TARGET_DIR The project folder that keeps the lessons; the current folder by default.",
                   "--touched TOUCHED A touched path; repeatable.", "--words WORDS Text whose words"):
        assert option in usage, usage


def test_binding_lessons_rank_first_as_rules_select_ranks_them(forge, capsys, tmp_path):
    write(tmp_path, ".nicodeen/lessons.md", entry("Retry jobs safely", "id: retry-safe\nlevel: MUST\n",
                                                  when="retrying jobs")
          + entry("Retry jobs with backoff", when="retrying jobs"))
    write(tmp_path, ".nicodeen/lessons/jobs.md", entry("Retry jobs once", "paths: jobs/**\n"))
    code, payload = select_lessons(forge, capsys, tmp_path, "--touched", "jobs/a.py", "--words", "retry jobs")
    assert loaded(payload) == [("Retry jobs safely", "words"), ("Retry jobs once", "path"),
                               ("Retry jobs with backoff", "words")], payload


def test_the_current_folder_is_the_default_target_and_touched_folders_match(forge, capsys, tmp_path, monkeypatch):
    large_store(tmp_path)
    (tmp_path / "area03").mkdir()
    monkeypatch.chdir(tmp_path)
    code, payload = lesson_tests.invoke(forge, capsys, "lessons", "select", "--touched", "area03")
    assert code == 0 and payload["touched"] == ["area03"] and payload["status"] == "selected", payload["status"]
    assert loaded(payload)[:31] == [("Retry jobs once", "path"),
                                    *((f"Area 3 lesson {index}", "path") for index in range(30))]
    assert payload["warnings"][-1].startswith("Rules match files, so these folders select each rule"), payload


def test_a_target_whose_link_loops_is_refused(forge, capsys, tmp_path):
    loop = tmp_path / "loop"
    try:
        loop.symlink_to(loop)
    except OSError as error:
        pytest.skip(f"symlinks unavailable: {error}")
    code, payload = select_lessons(forge, capsys, loop)
    assert code == 1 and payload["error_code"] == "rules-bad-arguments", payload


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="needs POSIX user permissions")
def test_a_touched_path_in_a_folder_out_of_reach_still_selects(forge, capsys, tmp_path):
    write(tmp_path, ".nicodeen/lessons/locked.md", entry("Locked lesson", "paths: locked/**\n"))
    (tmp_path / "locked").mkdir()
    (tmp_path / "locked").chmod(0)
    try:
        code, payload = select_lessons(forge, capsys, tmp_path, "--touched", "locked/x.py")
    finally:
        (tmp_path / "locked").chmod(0o755)
    assert code == 0 and loaded(payload) == [("Locked lesson", "path")], payload


def test_without_lessons_nothing_loads_and_outside_paths_are_refused(forge, capsys, tmp_path):
    code, payload = select_lessons(forge, capsys, tmp_path, "--touched", "src/labels.py")
    assert code == 0 and payload == {"success": True, "status": "none", "budget": 12_000, "used": 0,
                                     "store": {"files": 0, "lessons": 0}, "touched": ["src/labels.py"],
                                     "lessons": [], "omitted": 0, "warnings": []}
    code, payload = select_lessons(forge, capsys, tmp_path / "inner", "--touched", "src/labels.py")
    assert code == 1 and payload["error_code"] == "rules-bad-arguments", payload
    (tmp_path / "inner").mkdir()
    code, payload = select_lessons(forge, capsys, tmp_path / "inner", "--touched", "../labels.py")
    assert code == 1 and payload["success"] is False and payload["error_code"] == "rules-path-outside", payload
