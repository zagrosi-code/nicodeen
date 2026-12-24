"""Projects that real package managers locked, and answers that npm, PyPI and OSV really gave, for the tests of `forge/packages`.

The answers are from 2026-12-24, cut to a few versions and without the names of people. Vulnerability records come from OSV, mostly
from the GitHub Advisory Database (CC BY 4.0). A `.project` file holds a whole folder, so that no tool takes its parts for this
repository's own manifests.
"""

import datetime
import json
import re
from pathlib import Path
from urllib.parse import unquote

HERE = Path(__file__).parent / "fixtures/packages"
SAVED = json.loads((HERE / "answers.json").read_text(encoding="utf-8"))
NOW = datetime.datetime(2026, 12, 24, 12, tzinfo=datetime.timezone.utc)


def files_of(tool):
    """The files of the small workspace as one package manager left them."""
    parts = re.split(r"(?m)^==== (.+)\n", (HERE / f"{tool}.project").read_text(encoding="utf-8"))
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def npm_answer(name, versions, **rest):
    """An answer of npm's for a made-up package: `versions` maps each one to its date, or to its date and its manifest."""
    rows = {number: (row, {}) if isinstance(row, str) else row for number, row in versions.items()}
    return {"name": name, "dist-tags": {"latest": list(rows)[-1]}, "time": {"created": rows[next(iter(rows))][0], **{number: f"{at}T10:00:00.000Z" for number, (at, _) in rows.items()}},
            "versions": {number: {"name": name, "version": number, "license": "MIT", "repository": f"acme/{name.rpartition('/')[2]}", "dist": {}, **entry} for number, (_, entry) in rows.items()}, **rest}


OLD = {"1.0.0": "2020-01-01", **{f"1.0.{patch}": f"2020-02-{patch:02d}" for patch in range(1, 11)}}  # A history that took years.
KEPT = {**OLD, "1.1.0": "2026-11-20"}


def made(name="helper", versions=KEPT, records=None, **rest):
    """npm's and OSV's answers about a made-up package."""
    return {f"npm {name}": npm_answer(name, versions, **rest), f"osv npm {name}": records or {}}


def made_for_python(name, versions, records=None, **info):
    """PyPI's and OSV's answers about a made-up package: `versions` maps each one to its date, or to its date and what it requires."""
    rows = {number: (row, []) if isinstance(row, str) else row for number, row in versions.items()}
    page = {"license": "MIT", "summary": "", "project_urls": {"Source": f"https://github.com/acme/{name}"}, **info}
    files = {number: [{"packagetype": "bdist_wheel", "filename": f"{name}-{number}.whl", "upload_time_iso_8601": f"{at}T10:00:00.000000Z", "yanked": False}] for number, (at, _) in rows.items()}
    return {f"pypi {name}": {"info": {"name": name, "version": list(rows)[-1], **page}, "releases": files}, f"simple {name}": {"name": name, "files": []}, f"osv pypi {name}": records or {},
            **{f"pypi {name} {number}": {"info": {"name": name, "version": number, "requires_dist": needs, **page}} for number, (_, needs) in rows.items()}}


def npm_lock(manifest, packages):
    """A package-lock.json with these versions."""
    rows = {f"node_modules/{name}": {"version": version, "resolved": f"https://registry.npmjs.org/{name}/-/{name.rpartition('/')[2]}-{version}.tgz"} for name, version in packages.items()}
    return {"lockfileVersion": 3, "packages": {"": manifest, **rows}}


def flaw(name, first="0", mended=None, *, weight="HIGH", ecosystem="npm", known="GHSA-aaaa-bbbb-cccc", **rest):
    """An answer of OSV's with one record."""
    events = [{"introduced": first}, *([{"fixed": mended}] if mended else [])]
    return {"vulns": [{"id": known, "summary": "A made-up flaw", "database_specific": {"severity": weight, "cwe_ids": []},
                       "affected": [{"package": {"name": name, "ecosystem": ecosystem}, "ranges": [{"type": "SEMVER", "events": events}]}], **rest}]}


class Registry:
    """npm, PyPI and OSV as they answered, or as a test wants them: None for a name that is not there, a text for why there is no
    answer. A question that no answer is saved for fails the test, unless it asks for a build record: most versions have none."""

    def __init__(self, forge, answers=None, *, public=lambda _ecosystem, _name: True, now=NOW, offline=False):
        self.answers, self.offline, self.asked = {**SAVED["answers"], **(answers or {})}, offline, []
        self.answer = forge.registry_client.Answer
        self.hits = {key: ids for key, ids in SAVED["hits"].items() if f"osv {key.rpartition(' ')[0]}" not in (answers or {})}
        self.flaw_of, self.names = forge.package_flaws._flaw, {"npm": "npm", "PyPI": "pypi"}
        self.client = forge.registry_client.Client(public, pause=0, now=now)
        self.client._once = self._once

    def _once(self, place, path, body, _accept, _wait):
        if place == "osv":
            keys = [f"osv {self.names[query['package']['ecosystem']]} {query['package']['name']}" for query in (body.get("queries") or [body])]
        elif match := re.fullmatch(r"/-/npm/v1/attestations/(.+)", path):
            keys = [f"proof npm {unquote(match[1])}"]
        elif place == "pypi" and (match := re.fullmatch(r"/(pypi|simple)/([^/]+)(?:/([^/]+))?/(?:json)?", path)):
            keys = [" ".join(filter(None, match.groups()))]
        else:
            keys = [f"proof https://pypi.org{path}" if place == "pypi" else f"npm {unquote(path[1:])}"]
        self.asked += keys if len(keys) == 1 else ["osv, many at once"]
        if self.offline:
            return self.answer(why=f"{place} could not be reached"), False
        if path == "/v1/querybatch":
            found = [self._hits(key, query["version"]) for key, query in zip(keys, body["queries"], strict=True)]
            why = next((self.answers[key] for key in keys if isinstance(self.answers.get(key), str)), "")
            return self.answer({"results": [{"vulns": [{"id": known} for known in ids]} if ids else {} for ids in found]} if not why else None, why), False
        data = self.answers.get(keys[0], {} if place == "osv" else None if keys[0].startswith("proof ") else self)
        assert data is not self, f"no answer is saved for {keys[0]!r}"
        return (self.answer(missing=True) if data is None else self.answer(why=data) if isinstance(data, str) else self.answer(data)), False

    def _hits(self, key, version):
        """What OSV said about this version; for a record that a test made up, what its own spans say."""
        _, ecosystem, name = key.split(" ")
        if key in SAVED["answers"] and self.answers[key] is SAVED["answers"][key]:
            return self.hits.get(f"{ecosystem} {name} {version}", [])
        records = [self.flaw_of(ecosystem, name, record) for record in (self.answers.get(key) or {"vulns": []})["vulns"]] if not isinstance(self.answers.get(key), str) else []
        return [record.id for record in records if record and record.hits(ecosystem, version)]


class Desk:
    """Runs `packages ...` in a small project, with saved answers in place of the registries and no setting of this computer's."""

    def __init__(self, forge, tmp_path, monkeypatch, capsys):
        self.forge, self.monkeypatch, self.capsys, self.client = forge, monkeypatch, capsys, forge.registry_client.Client
        self.root, self.home, self.saved = ((tmp_path / name).resolve() for name in ("shop", "home", "saved"))
        self.root.mkdir()
        self.home.mkdir()
        places = forge.package_sources.places
        monkeypatch.setattr(forge.package_sources, "places", lambda: places({}, self.home, []))
        monkeypatch.setattr(forge.package_facts, "cache_folder", lambda: self.saved)

    def write(self, files):
        for name, body in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body if isinstance(body, str) else json.dumps(body), encoding="utf-8")

    def __call__(self, *args, answers=None, text=False, **rest):
        """The report, or with `text` what a person reads. `self.asked` then holds what was sent."""
        self.monkeypatch.setattr(self.forge.registry_client, "Client", self.client)
        self.registry = Registry(self.forge, answers, **rest)

        def client(public):
            self.registry.client.public = public
            return self.registry.client

        self.monkeypatch.setattr(self.forge.registry_client, "Client", client)
        code = self.forge.entrypoint.main([*(["--pretty"] if text else []), "packages", *args, "--target-dir", str(self.root)])
        out = self.capsys.readouterr().out
        if text:
            return out
        report = json.loads(out)
        assert code == (0 if report["success"] else 1)
        return report

    @property
    def asked(self):
        return self.registry.asked

    def check(self, name, *args, **rest):
        """The one row about a name: its verdict, and the reasons in one text."""
        report = self("check", name, *args, **rest)
        row, = report["packages"]
        assert report["success"] == (row["verdict"] == "fine") and report["verdict"] == row["verdict"]
        return row | {"why": "; ".join(row["reasons"])}
