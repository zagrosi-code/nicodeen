"""Advisory dependency inventory must distinguish unknown, stale and incompatible."""
from datetime import date
import json

from test_workflow_brief import shop, workflow  # noqa: F401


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
