"""Advisory dependency inventory must distinguish unknown, stale and incompatible."""
from datetime import date
import json

from test_workflow_brief import shop as shop, workflow


def test_every_manifest_keeps_its_constraints_lock_and_migration(shop):
    (shop / "web").mkdir()
    (shop / "web/package.json").write_text(json.dumps({"dependencies": {"lib": "^1.0.0", "private": "workspace:*"}}))
    (shop / "web/package-lock.json").write_text(json.dumps({"packages": {"node_modules/lib": {"version": "1.2.0"}}}))
    (shop / "pyproject.toml").write_text('[project]\ndependencies=["Demo_Pkg>=1,<3"]\n')
    catalog = shop.parent / "versions.json"
    catalog.write_text(json.dumps({"as_of": date.today().isoformat(), "packages": {
        "npm:lib": {"versions": ["1.2.0", "1.4.0", "2.0.0", "3.0.0-rc1"], "deprecated": {"1.2.0": "retired"},
                    "migration": "https://example.org/upgrade"},
        "pypi:demo-pkg": {"versions": ["2.1.0", "3.0.0"]}}}))
    report = workflow(shop, "dependencies", "--catalog", str(catalog))
    rows = {row["name"]: row for row in report["packages"]}
    assert rows["npm:lib"]["current"] == "1.2.0" and rows["npm:lib"]["outdated"]
    assert rows["npm:lib"]["compatible"] == "1.4.0" and rows["npm:lib"]["latest"] == "2.0.0"
    assert rows["npm:lib"]["deprecated"] == "retired" and "upgrade" in rows["npm:lib"]["migration"]
    assert rows["npm:private"]["status"] == "unknown"
    assert rows["pypi:demo-pkg"]["compatible"] == "2.1.0"
    assert rows["pypi:demo-pkg"]["current"] is None
    catalog.write_text(catalog.read_text().replace(date.today().isoformat(), "2020-01-01"))
    assert workflow(shop, "dependencies", "--catalog", str(catalog))["stale"]


def test_short_npm_comparators_cover_the_whole_named_version_line(shop):
    cases = {">1": None, ">1.2": "1.3.1", "<=1.2": "1.2.4", "=1": "1.3.1",
             "=1.2": "1.2.4", ">1.2.0": "1.3.1", "~1.2.1": "1.2.4"}
    dependencies = {f"case-{i}": spec for i, spec in enumerate(cases)}
    (shop / "package.json").write_text(json.dumps({"dependencies": dependencies}))
    packages = {"npm:" + name: {"versions": ["1.2.0", "1.2.4", "1.3.1"]} for name in dependencies}
    catalog = shop.parent / "lines.json"
    catalog.write_text(json.dumps({"as_of": date.today().isoformat(), "packages": packages}))
    report = workflow(shop, "dependencies", "--catalog", str(catalog))
    assert {row["constraint"]: row["compatible"] for row in report["packages"]} == cases


def test_unsupported_disjunction_is_unknown_regardless_of_catalog_contents(shop):
    constraint = ">=9 <10 || ^1"
    (shop / "package.json").write_text(json.dumps({"dependencies": {"lib": constraint}}))
    catalog = shop.parent / "ranges.json"
    for versions in (["1.8.0"], ["1.8.0", "9.0.0"]):
        packages = {"npm:lib": {"versions": versions}}
        catalog.write_text(json.dumps(dict(as_of=date.today().isoformat(), packages=packages)))
        report = workflow(shop, "dependencies", "--catalog", str(catalog))
        assert report["packages"][0]["status"] == "unknown"
