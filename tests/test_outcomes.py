"""Behavioural checks for advisory reports, independent of the reviewer's judgement."""
import json

import pytest

from attestation_support import forge as load_forge, new_repository, run
from forge_test_helpers import git_out, run_raw
from test_review_packet import body, finished, packet


@pytest.fixture(scope="module")
def forge():
    return load_forge()


def save(tmp_path, name, value):
    path = tmp_path / name
    path.write_text(json.dumps(value), encoding="utf-8")
    return str(path)


def test_score_keeps_unknowns_and_reports_denominators(forge, tmp_path):
    changes = [{"id": "a", "reverted": False, "latency_ms": 100, "interventions": 0, "defects": ["retry"]},
               {"id": "b", "reverted": True, "defects": ["retry", "retry"], "reproduce_ms": 23},
               {"id": "c"}]
    file = save(tmp_path, "changes.json", changes)
    code, report = run(forge, "outcomes", "score", "--changes", file)
    assert code == 0, report
    assert report["changes"] == 3
    assert report["reverts"] == {"observed": 2, "count": 1, "rate": 0.5}
    assert report["defects"] == {"observed": 2, "recurring": 1, "affected": 2, "repeat_changes": 2, "repeat_rate": 1}
    assert report["latency_ms"] == {"observed": 1, "median": 100}
    assert report["interventions"] == {"observed": 1, "median": 0}
    assert report["reproduce_ms"] == {"observed": 1, "median": 23}
    assert "retry" not in json.dumps(report)
    for bad in (changes + [changes[0]], [], [{"id": "bad", "reverted": 0}],
                [{"id": "bad", "latency_ms": True}], [{"id": "bad", "interventions": -1}]):
        assert run(forge, "outcomes", "score", "--changes", save(tmp_path, "changes.json", bad))[0] == 1


def test_only_counts_reach_a_real_packet(forge, tmp_path):
    repo = finished(forge, tmp_path)
    file = save(tmp_path, "changes.json", [{"id": "private", "defects": ["never-copy-this"]}])
    code, result = packet(forge, repo, "--outcome-report", file)
    assert code == 0, result
    assert "## Outcomes (non-verifying)" in body(repo)
    assert "Revert rate unknown" in body(repo)
    assert "Latency (ms) median unknown" in body(repo)
    assert "never-copy-this" not in body(repo)
    save(tmp_path, "changes.json", [{"id": "a"}])
    assert packet(forge, repo, "--outcome-report", file)[0] == 0
    assert "Recurring causes unknown" in body(repo)


def test_event_rerun_same_id_other_source_and_bound_work(forge, tmp_path):
    repo = new_repository(tmp_path / "repo")
    head = git_out(repo, "rev-parse", "HEAD")
    event = {"kind": "issue", "key": "123", "revision": head, "body": "do not copy",
             "argv": ["do not run"], "approved": True}
    events = [event, event, event | {"kind": "alert"}, event | {"revision": "f" * 40}]
    path = save(tmp_path, "events.json", events)
    args = ("outcomes", "intake", "--events", path, "--target-dir", str(repo), "--limit", "1")
    code, report = run(forge, *args)
    assert code == 0 and report["deferred"] == 1 and report["stale"] == 1
    assert len(report["drafts"]) == 1 and report["duplicates"] == 1
    assert "do not" not in json.dumps(report) and "approved" not in json.dumps(report)
    draft, = report["drafts"]
    assert draft["revision"] == head and draft["kind"] == "issue"
    seen = save(tmp_path, "handled.json", [draft["fingerprint"]])
    code, report = run(forge, *args, "--handled", seen)
    assert code == 0 and [item["kind"] for item in report["drafts"]] == ["alert"]
    assert report["drafts"][0]["row"] == 3
    assert run(forge, *args, "--limit", "0")[0] == 1
    (repo / "dirty").write_text("not on this build")
    assert run(forge, *args)[0] == 1


def test_preview_links_to_a_discovered_feature_without_sharing(forge, tmp_path):
    repo = new_repository(tmp_path / "repo")
    folder = repo / ".nicodeen"
    folder.mkdir(exist_ok=True)
    (repo / "shop.py").touch()
    save(folder, "features.json", [{"name": "Cart", "entry": "shop.py", "driver": "shop.py", "aliases": []}])
    code, result = run(forge, "outcomes", "preview", "--target-dir", str(repo), "--feature", "Cart",
                       "--decision", "Keep empty rows?", "--request", "Issue 12")
    assert code == 0, result
    assert result["shared"] is False and result["status"] == "unverified"
    assert all(s in result["note"] for s in ("Cart", "shop.py", "Issue 12", "Keep empty rows?"))


def design():
    return {"model": "local", "budget": 300, "baseline": "a" * 64, "candidate": "b" * 64,
            "repeats": 2, "target": ["retry"], "unrelated": ["trivial"], "criterion": "preserves effects"}


def test_ablation_is_paired_and_detects_missing_runs_and_overtriggering(forge, tmp_path):
    config = save(tmp_path, "design.json", design())
    code, schedule = run(forge, "outcomes", "design", "--spec", config)
    assert code == 0 and len(schedule["runs"]) == 8
    rows = [row | {"passed": row["arm"] == "candidate" or row["task"] == "trivial",
                   "loaded": row["digest"], "seconds": 10, "tokens": 40} for row in schedule["runs"]]

    def compare(observed):
        return run(forge, "outcomes", "compare", "--spec", config,
                   "--runs", save(tmp_path, "results.json", observed))

    code, report = compare(rows)
    assert code == 0 and report["target"]["wins"] == 2 and report["status"] == "improved"
    assert report["assigned"] == 8 and report["unrelated"]["ties"] == 2
    idle = [row | {"loaded": []} if row["task"] == "trivial" else row for row in rows]
    assert compare(idle)[1]["status"] == "improved"
    activated = [row | {"loaded": row["digest"]} if row["arm"] == "candidate" else row for row in idle]
    assert compare(activated)[1]["unrelated"]["extra_activations"] == 2
    assert compare(activated)[1]["status"] == "inconclusive"
    assert compare([row | {"passed": False} if row["task"] == "trivial" else row
                    for row in rows])[1]["status"] == "inconclusive"
    mixed = [rows[0] | {"loaded": None}, rows[1] | {"tokens": 301}, *rows[2:-1]]
    partial = compare(mixed)[1]
    assert partial["status"] == "inconclusive" and partial["missing"] == 1
    assert partial["excluded"] == 2 and partial["over_budget"] == 1 and partial["unverified"] == 1
    assert compare(rows[:-1])[1]["status"] == "inconclusive"
    assert compare(rows + [rows[0]])[0] == 1
    assert compare([rows[0] | {"model": "different"}, *rows[1:]])[0] == 1
    assert compare([rows[0] | {"loaded": "c" * 64}, *rows[1:]])[1]["status"] == "inconclusive"
    assert compare([row | {"passed": False} if row["arm"] == "candidate" and row["task"] == "trivial"
                    else row for row in rows])[1]["status"] == "regression"
    pretty = run_raw("outcomes", "compare", "--spec", config, "--runs", str(tmp_path / "results.json"), "--pretty")
    assert pretty.returncode == 1 and "regression" in pretty.stdout and "PASS" not in pretty.stdout
    assert compare([row | {"seconds": 25} if row["arm"] == "candidate" and row["task"] == "trivial"
                    else row for row in rows])[1]["status"] == "inconclusive"
    save(tmp_path, "design.json", design() | {"criterion": "new criterion"})
    assert compare(rows)[0] == 1
