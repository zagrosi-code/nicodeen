"""What a project asks for and holds is read from its own files, whichever package manager wrote them, and nothing of them runs."""

import json

import pytest
from forge_test_helpers import SCRIPT
from package_fixtures import files_of
from runtime_support import load_runtime
from test_undo import write

WORD = "hunter" + "2pass"  # Joined here, so that no scanner takes this file for a leak.


@pytest.fixture(scope="module")
def forge():
    return load_runtime(SCRIPT)


@pytest.fixture
def project(forge, tmp_path):
    root = (tmp_path / "shop").resolve()
    root.mkdir()

    def read(files):
        write(root, files)
        return forge.package_projects.read(root)

    read.root = root
    return read


def asked(found):
    return sorted((row.name, row.range, row.kind, row.file) for row in found.wanted if not row.local)


NPM_ROWS = [
    ("@types/ms", "~0.7.31", "devDependencies", "package.json"),
    ("fsevents", "^2.3.0", "optionalDependencies", "packages/web/package.json"),
    ("is-number", ">=6", "peerDependencies", "packages/ui/package.json"),
    ("is-number", "^7.0.0", "dependencies", "packages/web/package.json"),
    ("is-odd", "^3.0.0", "dependencies", "packages/web/package.json"),
    ("left-pad", "1.1.3", "dependencies", "packages/web/package.json"),
]


@pytest.mark.parametrize("tool", ["npm", "npm1", "pnpm7", "pnpm8", "pnpm", "pnpm13", "yarn1", "berry", "bun"])
def test_a_workspace_gives_what_it_asks_for_and_what_is_installed(project, tool):
    found = project(files_of(tool))
    assert asked(found) == NPM_ROWS and not found.gaps
    installed = {(row.name, row.file.split("/")[-2] if "/" in row.file else ""): found.installed(row).version for row in found.wanted if not row.local}
    assert installed == {("@types/ms", ""): "0.7.34", ("fsevents", "web"): "2.3.3", ("is-number", "ui"): "7.0.0", ("is-number", "web"): "7.0.0",
                         ("is-odd", "web"): "3.0.1", ("left-pad", "web"): "1.1.3"}
    held = {(row.name, row.version) for row in found.held if not row.local}
    assert {("is-number", "6.0.0"), ("is-number", "7.0.0"), ("is-odd", "3.0.1"), ("left-pad", "1.1.3")} <= held
    assert not {name for name, _ in held} & {"@shop/ui", "@shop/web", "shop", "left"}
    assert [row.local for row in found.wanted if row.name == "@shop/ui"] == ["workspace"]


@pytest.mark.parametrize("tool,host", [("npm", "registry.npmjs.org"), ("yarn1", "registry.yarnpkg.com"), ("uv", "pypi.org")])
def test_a_lockfile_says_who_supplied_a_package(project, tool, host):
    found = project(files_of(tool))
    assert {row.origin for row in found.held if not row.local} == {host}


def test_a_uv_workspace(project):
    found = project(files_of("uv"))
    assert asked(found) == [
        ("idna", "", "dependencies", "packages/core/pyproject.toml"), ("iniconfig", "~=2.0", "optional-dependencies.fast", "pyproject.toml"),
        ("pluggy", "==1.5.0", "dependency-groups.test", "pyproject.toml"), ("requests", ">=2.31,<3", "dependencies", "pyproject.toml"),
        ("tomli", ">=2", "dependencies", "pyproject.toml"), ("typing-extensions", "", "dependency-groups.lint", "pyproject.toml")]
    by_name = {row.name: row for row in found.wanted}
    assert by_name["tomli"].marker == "python_version < '3.11'" and by_name["shop-core"].local == "workspace"
    assert found.installed(by_name["requests"]).version == "2.34.2" and found.installed(by_name["pluggy"]).version == "1.5.0"
    assert found.runtimes["pypi"] == {"pyproject.toml": ">=3.11", "packages/core/pyproject.toml": ">=3.11"}
    assert "pysocks" in {row.name for row in found.held}


def test_a_poetry_project(project):
    found = project(files_of("poetry"))
    assert asked(found) == [("idna", "<3.8", "dependencies", "pyproject.toml"), ("idna", "^3.8", "dependencies", "pyproject.toml"),
                            ("iniconfig", "~2.0", "dependencies", "pyproject.toml"), ("pluggy", "1.5.0", "group.test", "pyproject.toml"),
                            ("requests", "^2.31", "dependencies", "pyproject.toml")]
    assert {row.grammar for row in found.wanted} == {"poetry"}
    # Two versions of one package, each for another Python: the row whose range allows it gets it.
    held = {row.range: found.installed(row).version for row in found.wanted}
    assert held["<3.8"].startswith("3.7") and held["^3.8"].startswith("3.") and held["~2.0"] == "2.0.0"
    assert found.runtimes["pypi"] == {"pyproject.toml": "^3.11"}


def test_requirements_files(project):
    found = project({
        "requirements.txt": "-r requirements/base.txt\n--extra-index-url https://user:" + WORD + "@pypi.acme.dev/simple\n"
                            "Django[argon2]>=4.2,<5 ; python_version >= '3.8'  # the framework\n"
                            "requests==2.31.0 \\\n    --hash=sha256:" + "a" * 64 + " \\\n    --hash=sha256:" + "b" * 64 + "\n"
                            "-e .\n./vendor/thing\ngit+https://" + WORD + "@github.com/acme/tool.git#egg=tool\nmine @ https://x.dev/mine.whl\n",
        "requirements/base.txt": "attrs\n", "requirements-dev.in": "pytest>=8\n",
    })
    assert asked(found) == [("attrs", "", "requirements", "requirements/base.txt"), ("django", ">=4.2,<5", "requirements", "requirements.txt"),
                            ("pytest", ">=8", "requirements", "requirements-dev.in"), ("requests", "==2.31.0", "requirements", "requirements.txt")]
    rows = {row.name: row for row in found.wanted}
    assert rows["django"].marker == "python_version >= '3.8'" and rows["mine"].local == "url"
    assert found.installed(rows["requests"]).version == "2.31.0" and found.installed(rows["django"]) is None
    assert WORD not in repr(found)


def test_other_python_files(project):
    found = project({
        "pyproject.toml": '[project]\nname = "a"\nversion = "1"\n[build-system]\nrequires = ["hatchling>=1.20"]\n[tool.uv]\ndev-dependencies = ["ruff"]\n'
                          'constraint-dependencies = ["numpy<2"]\n[tool.pdm.dev-dependencies]\ntest = ["pytest"]\n',
        "setup.cfg": "[options]\ninstall_requires =\n    attrs>=20\n    six\n[options.extras_require]\nfast = orjson>=3\n",
        "setup.py": "from setuptools import setup\nsetup(install_requires=['evil'])\n",
        "Pipfile": '[packages]\nflask = "*"\nmine = {version = ">=1", index = "acme"}\n[dev-packages]\nblack = "==24.1.0"\n',
        "Pipfile.lock": json.dumps({"_meta": {"sources": [{"name": "pypi", "url": "https://pypi.org/simple"}, {"name": "acme", "url": "https://pypi.acme.dev/simple"}]},
                                    "default": {"flask": {"version": "==3.0.0", "index": "pypi"}, "mine": {"version": "==1.2", "index": "acme"}}, "develop": {"black": {"version": "==24.1.0"}}}),
    })
    assert asked(found) == [
        ("attrs", ">=20", "install_requires", "setup.cfg"), ("black", "==24.1.0", "dev-packages", "Pipfile"), ("flask", "", "packages", "Pipfile"),
        ("hatchling", ">=1.20", "build-system", "pyproject.toml"), ("mine", ">=1", "packages", "Pipfile"), ("numpy", "<2", "constraint-dependencies", "pyproject.toml"),
        ("orjson", ">=3", "extras_require.fast", "setup.cfg"), ("pytest", "", "dev-dependencies.test", "pyproject.toml"), ("ruff", "", "dev-dependencies", "pyproject.toml"),
        ("six", "", "install_requires", "setup.cfg")]
    assert {(row.name, row.version, row.origin) for row in found.held} == {("flask", "3.0.0", "pypi.org"), ("mine", "1.2", "pypi.acme.dev"), ("black", "24.1.0", "")}
    assert [gap for gap in found.gaps if "setup.py" in gap] and "evil" not in repr(found)


@pytest.mark.parametrize("spec,row", [
    ("^1.2", ("thing", "^1.2", "")), ("", ("thing", "*", "")), ("latest", ("thing", "latest", "")), ("npm:other@^2", ("other", "^2", "")),
    ("npm:@acme/other", ("@acme/other", "*", "")), ("npm:^3", ("thing", "^3", "")), ("workspace:^", ("thing", "workspace:^", "workspace")),
    ("file:../thing", ("thing", "", "file")), ("link:../thing", ("thing", "", "file")), ("../thing", ("thing", "", "file")), ("~/thing", ("thing", "", "file")),
    ("acme/thing#main", ("thing", "", "git")), ("github:acme/thing", ("thing", "", "git")), ("git+ssh://git@github.com/acme/thing.git", ("thing", "", "git")),
    ("git@github.com:acme/thing.git", ("thing", "", "git")), ("https://x.dev/thing.tgz", ("thing", "", "url")), ("jsr:^1", ("thing", "", "another registry")),
    ("work:@acme/thing@^1", ("thing", "", "another registry")), ("patch:thing@npm%3A1.3.0#~/.yarn/patches/thing.patch", ("thing", "1.3.0", "")),
    ("catalog:", ("thing", "", "catalog")), ("^", ("thing", "", "unreadable"))])
def test_every_kind_of_npm_entry(project, spec, row):
    found = project({"package.json": json.dumps({"dependencies": {"thing": spec}})})
    assert [(item.name, item.range, item.local) for item in found.wanted] == [row]


@pytest.mark.parametrize("files", [
    {"pnpm-workspace.yaml": "packages: ['apps/*']\ncatalog:\n  react: ^19.0.0\ncatalogs:\n  old:\n    react: ^18.2.0\n"},
    {"package.json": json.dumps({"workspaces": {"packages": ["apps/*"], "catalog": {"react": "^19.0.0"}, "catalogs": {"old": {"react": "^18.2.0"}}}})},
    {".yarnrc.yml": "catalog:\n  react: ^19.0.0\ncatalogs:\n  old:\n    react: ^18.2.0\n"}])
def test_a_version_kept_in_a_catalog(project, files):
    found = project({"package.json": "{}", "apps/a/package.json": '{"dependencies": {"react": "catalog:"}}', "apps/b/package.json": '{"dependencies": {"react": "catalog:old"}}', **files})
    assert asked(found) == [("react", "^18.2.0", "dependencies", "apps/b/package.json"), ("react", "^19.0.0", "dependencies", "apps/a/package.json")]


def test_a_row_knows_what_pins_or_softens_it(project):
    found = project({"package.json": json.dumps({
        "dependencies": {"a": "1"}, "overrides": {"b": "2.0.1", "c": {"d": "1"}}, "pnpm": {"overrides": {"e@<2": "2"}}, "resolutions": {"**/f": "3"},
        "peerDependencies": {"g": "4"}, "peerDependenciesMeta": {"g": {"optional": True}}})})
    assert asked(found) == [("a", "1", "dependencies", "package.json"), ("b", "2.0.1", "overrides", "package.json"), ("d", "1", "overrides", "package.json"),
                            ("e", "2", "overrides", "package.json"), ("f", "3", "overrides", "package.json"), ("g", "4", "peerDependencies", "package.json")]


def test_files_that_stand_for_other_projects_are_left_out(project):
    found = project({"package.json": '{"dependencies": {"a": "1"}}', "tests/fixtures/app/package.json": '{"dependencies": {"b": "1"}}',
                     "examples/next/package.json": '{"dependencies": {"c": "1"}}', "node_modules/d/package.json": '{"dependencies": {"e": "1"}}',
                     "services/api/requirements.txt": "flask\n", "docs/requirements.txt": "sphinx\n"})
    assert [row[0] for row in asked(found)] == ["a", "flask", "sphinx"]
    assert any("2 manifests" in gap and "examples" in gap for gap in found.gaps)


def test_the_nearest_lockfile_counts(project):
    found = project({"package.json": '{"dependencies": {"a": "1"}}', "package-lock.json": lock_of(a="1.0.0"),
                     "site/package.json": '{"dependencies": {"a": "2"}}', "site/package-lock.json": lock_of(a="2.0.0")})
    assert {row.file: found.installed(row).version for row in found.wanted} == {"package.json": "1.0.0", "site/package.json": "2.0.0"}


def lock_of(host="registry.npmjs.org", **packages):
    return json.dumps({"lockfileVersion": 3, "packages": {"": {}, **{
        f"node_modules/{name}": {"version": version, "resolved": f"https://{host}/{name}/-/{name}-{version}.tgz"} for name, version in packages.items()}}})


def test_two_lockfiles_in_one_folder(project):
    files = {"package.json": json.dumps({"packageManager": "npm@11.0.0", "dependencies": {"a": "1"}}), "package-lock.json": lock_of(a="1.0.0"),
             "yarn.lock": '# yarn lockfile v1\n\n\na@1:\n  version "1.0.1"\n'}
    found = project(files)
    assert found.installed(found.wanted[0]).version == "1.0.0" and any("yarn.lock" in gap and "package-lock.json" in gap for gap in found.gaps)


@pytest.mark.parametrize("name,text", [
    ("package.json", "{"), ("package.json", "[]"), ("package-lock.json", '{"packages": {"node_modules/a": 1}'), ("pyproject.toml", "[project"), ("pnpm-lock.yaml", "a: [1\n"),
    ("pnpm-lock.yaml", "a:\n\t- b\n"), ("bun.lock", "{"), ("yarn.lock", "\0"), ("uv.lock", "x"), ("package.json", "[" * 100_000), ("pnpm-lock.yaml", "{" * 100_000),
    ("pnpm-lock.yaml", "".join(" " * depth + "a:\n" for depth in range(3_000))), ("bun.lockb", "binary"),
    ("yarn.lock", "# yarn lockfile v1\n" + "<" * 7 + ' HEAD\nms@2:\n  version "2.0.0"\n')])
def test_a_file_that_cannot_be_read_is_a_gap(project, name, text):
    found = project({"requirements.txt": "attrs\n", name: text})
    assert [row[0] for row in asked(found)] == ["attrs"] and any(name in gap for gap in found.gaps)


def test_odd_values_in_good_files_break_nothing(project):
    found = project({
        "package.json": json.dumps({"name": 5, "workspaces": "x", "dependencies": {"a": 1, "b": None, "c": {"d": "1"}, "../../etc": "1", "ok": "1"}, "devDependencies": ["x"], "engines": "node"}),
        "package-lock.json": json.dumps({"packages": {"node_modules/ok": 3, "node_modules/x": {"version": 4}, "node_modules/y": {"version": "1.0.0", "resolved": 7}}}),
        "pyproject.toml": 'project = 3\ntool = "x"\n[dependency-groups]\na = [{include-group = "a"}, 4]\n',
        "uv.lock": 'package = [1, {name = "z"}, {name = "k", version = "1"}]\n'})
    assert [row[0] for row in asked(found)] == ["ok"]
    assert {(row.name, row.version) for row in found.held} == {("y", "1.0.0"), ("k", "1")}


def test_links_and_folders_outside_the_project_are_not_followed(project, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("secretthing\n")
    write(project.root, {"requirements.txt": f"-r ../outside.txt\n-r {outside.as_posix()}\nattrs\n"})
    assert [row[0] for row in asked(project({}))] == ["attrs"]


def test_a_line_that_somebody_made_up_takes_no_time(forge):
    import time
    started = time.monotonic()
    for middle in (" ", "\t", "[", "-", ".", "("):
        forge.python_manifests.requirement("a" + middle * 1_900 + "@@", "", "")
    assert time.monotonic() - started < 4
    found = forge.python_manifests.requirement('a  [x, y]   >=1 ,  <2  ;   python_version  <  "4"', "", "")
    assert (found.name, found.range, found.marker) == ("a", ">=1 , <2", 'python_version < "4"')


def test_a_large_lockfile_is_read_quickly(forge):
    import time
    entry = "  'pkg{0}@1.0.{0}(react@19.0.0)':\n    resolution: {{integrity: sha512-{0}==}}\n    engines: {{node: '>=18'}}\n    peerDependencies:\n      react: ^18 || ^19\n\n"
    text = "lockfileVersion: '9.0'\n\nimporters:\n\n  .: {}\n\npackages:\n\n" + "".join(entry.format(number) for number in range(6_000))
    started = time.monotonic()
    lock = forge.package_locks.read_lock("pnpm-lock.yaml", text.encode())
    assert len(lock.held) == 6_000 and time.monotonic() - started < 8
