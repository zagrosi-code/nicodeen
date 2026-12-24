"""The dependency report holds manifests against a dated list, and says what it cannot tell instead of guessing."""
import json
import tempfile
from datetime import date

import pytest

from forge_test_helpers import run_raw
from test_workflow_brief import shop as shop, workflow, write


@pytest.fixture
def compare(shop):
    """Write the list of versions outside the project and compare the manifests with it."""
    path = shop.parent / f"{shop.name}-versions.json"

    def run(packages, as_of=None, status=0):
        path.write_text(json.dumps({"as_of": as_of or date.today().isoformat(), "packages": packages}))
        report = workflow(shop, "dependencies", "--catalog", str(path), status=status)
        return report, {row["name"]: row for row in report.get("packages", [])}
    return run


def test_every_manifest_keeps_its_constraints_lock_and_migration(shop, compare):
    write(shop, {"web/package.json": json.dumps({"dependencies": {"lib": "^1.0.0", "early": "^0.2.3", "private": "workspace:*"}}),
                 "web/package-lock.json": json.dumps({"packages": {"node_modules/lib": {"version": "1.2.0"}}}),
                 "pyproject.toml": '[project]\ndependencies=["Demo_Pkg>=1,<3"]\n'})
    packages = {"npm:lib": {"versions": ["1.2.0", "1.4.0", "1.5.0", "2.0.0", "2.1.0", "3.0.0-rc1"],
                            "deprecated": {"1.2.0": "retired", "1.5.0": "broken", "2.1.0": "broken"}, "migration": "https://example.org/upgrade"},
                "npm:early": {"versions": ["0.2.4", "0.3.0"]}, "pypi:demo-pkg": {"versions": ["2.1.0", "3.0.0"]}}
    report, rows = compare(packages)
    lib = rows["npm:lib"]
    assert (lib["current"], lib["outdated"], lib["deprecated"], lib["migration"]) == ("1.2.0", True, "retired", "https://example.org/upgrade")
    assert (lib["compatible"], lib["latest"]) == ("1.4.0", "2.0.0")  # The newest that nobody withdrew.
    assert rows["npm:early"]["compatible"] == "0.2.4"  # Before 1.0, a caret stays within the minor version.
    assert rows["npm:private"]["status"] == "unknown"
    assert (rows["pypi:demo-pkg"]["compatible"], rows["pypi:demo-pkg"]["current"]) == ("2.1.0", None)
    assert not report["stale"] and compare(packages, "2020-01-01")[0]["stale"]
    said = run_raw("--pretty", "workflow", "dependencies", "--target-dir", str(shop), "--catalog", str(shop.parent / f"{shop.name}-versions.json")).stdout
    assert "web/package.json: npm:lib ^1.0.0, 1.2.0 in use, newest 2.0.0, newest that fits 1.4.0. 1.2.0 is deprecated: retired." in said


def test_no_address_and_no_token_of_a_manifest_is_printed(shop, compare):
    secret = "ghp_" + "a1B2" * 9
    write(shop, {"requirements.txt": f"--index-url https://user:{secret}@pypi.example.org/simple\n-r base.txt\n-e .\n./vendor/x\n"
                                     f"tool @ git+https://{secret}@example.org/tool.git\ndemo==1.0 --hash=sha256:00\n-c constraints.txt\n",
                 "package.json": json.dumps({"dependencies": {"lib": f"git+https://{secret}:x-oauth-basic@github.com/acme/lib.git", "kit": "git@example.org:acme/kit.git"}}),
                 "pyproject.toml": f'[project]\ndependencies=["other @ https://user:{secret}@example.org/other.whl"]\n'})
    report, rows = compare({"pypi:demo": {"versions": ["1.0"]}})
    assert secret not in json.dumps(report) and "example.org" not in json.dumps(report)
    assert {name: row["constraint"] for name, row in rows.items()} == {"pypi:demo": "==1.0", "npm:lib": "a URL", "npm:kit": "a URL", "pypi:other": "a URL"}
    assert "requirements.txt holds 5 requirements given as a file, a folder or an address, not read." in report["gaps"]


def test_short_and_long_python_versions_count_and_a_pin_beats_the_lock_of_another_manifest(shop, compare):
    write(shop, {"requirements/base.txt": "django==5.1  # pinned\n", "dev-requirements.txt": "Django>=5\nfour~=1.2.3\n", "pyproject.toml": '[project]\ndependencies=["django"]\n',
                 "uv.lock": '[[package]]\nname="django"\nversion="4.2.1"\n'})
    report, _ = compare({"pypi:django": {"versions": ["5.2", "5.1.9"]}, "pypi:four": {"versions": ["1.2.3.4", "1.3"]}})
    assert {(row["file"], row["name"]): (row["current"], row["latest"], row["compatible"]) for row in report["packages"]} == {
        ("requirements/base.txt", "pypi:django"): ("5.1", "5.2", None), ("pyproject.toml", "pypi:django"): ("4.2.1", "5.2", "5.2"),
        ("dev-requirements.txt", "pypi:django"): (None, "5.2", "5.2"), ("dev-requirements.txt", "pypi:four"): (None, "1.3", "1.2.3.4")}


def test_the_tools_of_a_python_project_count_and_a_short_pin_can_be_deprecated(shop, compare):
    write(shop, {"pyproject.toml": '[build-system]\nrequires=["builder>=2"]\n[tool.uv]\ndev-dependencies=["checker==2.32"]\n'})
    _, rows = compare({"pypi:builder": {"versions": ["2.1"]}, "pypi:checker": {"versions": ["2.32.0", "2.33.0"], "deprecated": {"2.32.0": "Loses data"}}})
    assert compare({"pypi:Builder": {"versions": ["2.1"]}})[1]["pypi:builder"]["latest"] == "2.1"  # As the manifest may write it.
    assert rows["pypi:builder"]["status"] == "compatible" and (rows["pypi:checker"]["deprecated"], rows["pypi:checker"]["latest"]) == ("Loses data", "2.33.0")


def test_what_cannot_be_read_is_named_and_the_rest_is_reported(shop, compare):
    write(shop, {"package.json": '{"dependencies": {"lib": "1.0.0"}}', "tests/broken/package.json": "{", "tests/odd/package.json": '{"dependencies": {"lib": 1}}',
                 "app/pyproject.toml": '[tool.poetry.dependencies]\ndjango = "^5"\n', "go.mod": "module shop\n", "setup.py": "",
                 "app/App.csproj": "", "app/pubspec.yaml": "", "gradle/libs.versions.toml": ""})
    with (shop / "tour.mp4").open("wb") as film:
        film.truncate(129 << 20)
    report, rows = compare({"npm:lib": {"versions": ["1.0.0"]}})
    assert rows["npm:lib"]["status"] == "compatible" and len(report["packages"]) == 1
    assert report["gaps"] == ["app/pyproject.toml lists packages for Poetry, which are not read.",
                              "tests/broken/package.json cannot be read as the file that its name says.", "tests/odd/package.json cannot be read as the file that its name says.",
                              "Not read: app/App.csproj, app/pubspec.yaml, go.mod, gradle/libs.versions.toml, setup.py.", "Which Python or Node a version needs is not compared."]


def test_short_npm_comparators_cover_the_whole_named_version_line(shop, compare):
    cases = {">1": None, ">1.2": "1.3.1", "<=1.2": "1.2.4", "=1": "1.3.1",
             "=1.2": "1.2.4", ">1.2.0": "1.3.1", "~1.2.1": "1.2.4", "1.2": "1.2.4"}
    dependencies = {f"case-{i}": spec for i, spec in enumerate(cases)}
    write(shop, {"package.json": json.dumps({"dependencies": dependencies})})
    report, rows = compare({"npm:" + name: {"versions": ["1.2.0", "1.2.4", "1.3.1"]} for name in dependencies})
    assert {row["constraint"]: row["compatible"] for row in report["packages"]} == cases
    assert rows["npm:case-7"]["current"] is None  # A range, though it looks like a version.


def test_unsupported_disjunction_is_unknown_regardless_of_catalog_contents(shop, compare):
    write(shop, {"package.json": json.dumps({"dependencies": {"lib": ">=9 <10 || ^1"}})})
    for versions in (["1.8.0"], ["1.8.0", "9.0.0"]):
        assert compare({"npm:lib": {"versions": versions}})[1]["npm:lib"]["status"] == "unknown"


@pytest.mark.parametrize("packages,as_of", [({"npm:lib": {"versions": 1}}, None), ({"npm:lib": {"versions": "3.1.2"}}, None), ([], None), ({}, "2999-01-01"), ({}, "soon")])
def test_a_list_of_another_shape_is_refused_by_name(shop, compare, packages, as_of):
    write(shop, {"package.json": '{"dependencies": {"lib": "1.0.0"}}'})
    assert "-versions.json must be JSON with as_of, a date that has passed, and packages" in compare(packages, as_of, status=1)[0]["error"]


def test_a_list_in_the_temporary_folder_of_the_system_is_read(shop):
    with tempfile.TemporaryDirectory() as folder:
        path = f"{folder}/versions.json"  # On macOS, a link leads there.
        with open(path, "w") as stream:
            json.dump({"as_of": date.today().isoformat(), "packages": {}}, stream)
        assert workflow(shop, "dependencies", "--catalog", path)["packages"] == []
