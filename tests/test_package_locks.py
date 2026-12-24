"""Every entry of a lockfile is read for what it is: a package of a registry, one from elsewhere, or something that nobody can take apart."""

import json

import pytest
from forge_test_helpers import SCRIPT
from runtime_support import load_runtime

EVIL = "https://evil.example"


@pytest.fixture(scope="module")
def forge():
    return load_runtime(SCRIPT)


@pytest.fixture(scope="module")
def read(forge):
    return lambda file, text: forge.package_locks.read_lock(file, (json.dumps(text) if isinstance(text, dict) else text).encode())


def rows(lock):
    return [(row.name, row.version, row.origin, row.local) for row in lock.held]


def npm(**entries):
    return {"lockfileVersion": 3, "packages": {"": {"name": "shop"}, **{f"node_modules/{name}": entry for name, entry in entries.items()}}}


# Of pnpm 6 to 8, which gave a package from Git or a plain address an id without a scheme.
@pytest.mark.parametrize("header", ["lockfileVersion: 5.4\n", "lockfileVersion: '6.0'\n"])
@pytest.mark.parametrize("key,resolution,local", [
    ("code.example/evil/tool/0123abc", "{type: git, repo: 'https://code.example/evil/tool.git', commit: 0123abc}", "git"),
    ("bitbucket.org/evil/tool/0123abc", "{type: git, repo: 'git@bitbucket.org:evil/tool.git', commit: 0123abc}", "git"),
    ("'@codeload.github.com/evil/tool/tar.gz/0123abc'", "{tarball: 'https://codeload.github.com/evil/tool/tar.gz/0123abc'}", "url"),
    ("'@evil.example/tool.tgz'", "{tarball: 'https://evil.example/tool.tgz'}", "url"),
    ("'file:packages/tool'", "{directory: packages/tool, type: directory}", "file"),
    ("'file:vendor/tool-1.0.0.tgz'", "{integrity: sha512-abc, tarball: 'file:vendor/tool-1.0.0.tgz'}", "archive")])
def test_an_id_of_pnpm_without_a_scheme(read, header, key, resolution, local):
    lock = read("pnpm-lock.yaml", f"{header}packages:\n  {key}:\n    resolution: {resolution}\n    name: tool\n    version: 1.0.0\n    dev: false\n")
    assert rows(lock) == [("tool", "", "", local)] and lock.held[0].mark


def test_an_entry_without_a_version_still_has_its_address(read):
    """npm writes a version only where the package.json of the package has one."""
    lock = read("package-lock.json", npm(evil={"resolved": f"{EVIL}/evil.tgz"}, tool={"resolved": "git+ssh://git@github.com/evil/tool.git#0123abc"}, nothing={"dev": True}, **{"bad name": {"version": "1.0.0"}}))
    assert rows(lock) == [("evil", "", "", "url"), ("tool", "", "", "git")] and lock.odd == ("nothing", "bad name")


@pytest.mark.parametrize("head,version,odd", [
    ("event-stream@^3.3.4: ", '  version "3.3.6"', ()), ("event-stream@^3.3.4:   # pinned", '  version "3.3.6"', ()), ('"event-stream@^3.3.4":', '  version   "3.3.6"', ()),
    ("event-stream@^3.3.4:", '  "version" "3.3.6"', ()), ("event-stream@^3.3.4:", '  other "3.3.6"', ("event-stream",))])
def test_spaces_and_comments_that_yarn_passes_over(read, head, version, odd):
    lock = read("yarn.lock", f'# yarn lockfile v1\n\n\n{head}\n{version}\n  resolved "https://registry.yarnpkg.com/event-stream/-/event-stream-3.3.6.tgz#abc"\n\nms@^2.0.0:\n  version "2.1.3"\n')
    expected = [("ms", "2.1.3", "", "")] if odd else [("event-stream", "3.3.6", "registry.yarnpkg.com", ""), ("ms", "2.1.3", "", "")]
    assert (rows(lock), lock.odd) == ((expected, odd) if not odd else ([("event-stream", "", "", "url"), *expected], ())) and (odd or lock.picks["event-stream", "^3.3.4"] == "3.3.6")


@pytest.mark.parametrize("folder", ["link:../my-lib", "file:../my-lib"])
def test_a_folder_in_a_lockfile_of_yarn_1(read, folder):
    lock = read("yarn.lock", f'# yarn lockfile v1\n\n\n"my-lib@{folder}":\n  version "0.0.0"\n  uid ""\n')
    assert rows(lock) == [("my-lib", "", "", "file")]


ACME = "https://gitlab.com/api/v4/projects/7/packages/npm/@acme/ui/-"


@pytest.mark.parametrize("address,local", [
    (f"{ACME}/@acme/ui-1.0.0.tgz", ""), (f"{ACME}/1.0.0/ui-1.0.0.tgz", ""), (f"{ACME}/ui-1.0.0.tgz", ""), (f"{ACME}/acme-ui-1.0.0.tgz", ""), (f"{ACME}/0123abcdef.tgz", ""),
    ("https://npm.pkg.github.com/download/@acme/ui/1.0.0/0123abc", ""),
    (f"{ACME}/@acme/evil-1.0.0.tgz", "another package"), (f"{ACME}/evil-1.0.0.tgz", "another package"), (f"{ACME}/@acme/ui-6.6.6.tgz", "another package"),
    ("https://gitlab.com/api/v4/projects/7/packages/npm/@acme/evil/-/0123abcdef.tgz", "another package")])
def test_how_registries_spell_the_address_of_an_archive(read, address, local):
    lock = read("package-lock.json", npm(**{"@acme/ui": {"version": "1.0.0", "resolved": address}}))
    host = address.split("/")[2]
    assert rows(lock) == [("@acme/ui", *(("", "", local) if local else ("1.0.0", host, "")))]


def bun(entry):
    return {"lockfileVersion": 1, "workspaces": {"": {"name": "shop"}}, "packages": {"tool": entry}}


@pytest.mark.parametrize("one,other", [
    (bun(["tool@github:acme/tool#aaa", {"dependencies": {"ms": "^2.0.0"}}, "acme-tool-aaa"]), bun(["tool@github:evil/tool#bbb", {"dependencies": {"ms": "^2.0.0"}}, "evil-tool-bbb"])),
    (npm(xlsx={"version": "0.20.2", "resolved": "https://cdn.sheetjs.com/xlsx-latest/xlsx-latest.tgz", "integrity": "sha512-aaa"}),
     npm(xlsx={"version": "0.20.3", "resolved": "https://cdn.sheetjs.com/xlsx-latest/xlsx-latest.tgz", "integrity": "sha512-bbb"})),
    (npm(tool={"version": "file:vendor/tool-1.0.0.tgz", "resolved": "file:vendor/tool-1.0.0.tgz", "integrity": "sha512-aaa"}),
     npm(tool={"version": "file:vendor/tool-1.0.0.tgz", "resolved": "file:vendor/tool-1.0.0.tgz", "integrity": "sha512-bbb"}))])
def test_other_code_behind_the_same_name(read, one, other):
    """Another repository, or another archive behind an address that stays the same."""
    file = "package-lock.json" if "packages" in one and "" in one["packages"] else "bun.lock"
    (before,), (now,) = read(file, one).held, read(file, other).held
    assert before.local == now.local != "" and before.mark and before.mark != now.mark and read(file, one).held == [before]


def test_the_part_that_npm_6_goes_by_counts_too(read):
    good = {"version": "1.0.3", "resolved": "https://registry.npmjs.org/helper/-/helper-1.0.3.tgz"}
    lock = {**npm(helper=good, ui={"resolved": "packages/ui", "link": True}), "lockfileVersion": 2, "dependencies": {"helper": good, "ui": {"version": "file:packages/ui"}}}
    assert rows(read("package-lock.json", lock)) == [("helper", "1.0.3", "registry.npmjs.org", ""), ("ui", "", "", "workspace")]
    lock["dependencies"]["helper"] = {**good, "resolved": f"{EVIL}/helper/-/helper-1.0.3.tgz"}
    assert ("helper", "1.0.3", "evil.example", "") in rows(read("package-lock.json", lock))
    lock["dependencies"]["helper"] = {**good, "dependencies": {"event-stream": {"version": "3.3.6"}}}
    assert ("event-stream", "3.3.6", "", "") in rows(read("package-lock.json", lock))


FILES = "https://files.pythonhosted.org/packages/x"


def uv(source='{ registry = "https://pypi.org/simple" }', name="requests", version="2.31.0", files=()):
    wheels = ", ".join(f'{{ url = "{address}", hash = "sha256:{number}" }}' for number, address in enumerate(files))
    return f'version = 1\n\n[[package]]\nname = "{name}"\nversion = "{version}"\nsource = {source}\nwheels = [{wheels}]\n'


@pytest.mark.parametrize("name,version,file,foreign", [
    ("requests", "2.31.0", "requests-2.31.0-py3-none-any.whl", False), ("requests", "2.31.0", "requests-2.31.0.tar.gz", False),
    ("requests", "2.31.0", "requests_evil-2.31.0-py3-none-any.whl", True), ("requests", "2.31.0", "requests-2.19.0-py3-none-any.whl", True), ("requests", "2.31.0", "requests-evil-2.31.0.tar.gz", True),
    ("requests", "2.31.0", "requests-2.19.0.tar.gz", True), ("ruamel-yaml-clib", "0.2.8", "ruamel.yaml.clib-0.2.8.tar.gz", False), ("ruamel-yaml", "0.18.5", "ruamel.yaml.clib-0.18.5.tar.gz", True),
    ("tool", "1.0", "tool-1.0.0.zip", False), ("torch", "2.1.0+cu121", "torch-2.1.0%2Bcu121-cp311-cp311-linux_x86_64.whl", False), ("pytz", "2013b0", "pytz-2013b.tar.bz2", False),
    ("tool", "1.0", "tool-1.0-1-py3-none-any.whl", False), ("tool", "1.0", "tool-1.0.win32-py2.7.exe", False)])
def test_a_python_file_has_the_name_and_the_version_of_its_entry(read, name, version, file, foreign):
    row, = read("uv.lock", uv(name=name, version=version, files=[f"{FILES}/{file}"])).held
    assert row.local == ("another package" if foreign else ""), row


@pytest.mark.parametrize("source,local", [
    ('{ path = "vendor/evil-1.0-py3-none-any.whl" }', "archive"), ('{ registry = "vendor/wheels" }', "archive"), ('{ directory = "libs/core" }', "file"),
    ('{ editable = "libs/core" }', "workspace"), ('{ git = "https://github.com/evil/tool?rev=v1#0123abc" }', "git"), ('{ url = "https://evil.example/evil-1.0-py3-none-any.whl" }', "url")])
def test_where_a_python_package_comes_from(read, source, local):
    lock = read("uv.lock", uv(source, "evil", "1.0"))
    assert [(row.name, row.version, row.local) for row in lock.held] == [("evil", "", local)] and lock.held[0].mark and ("libs/core" in lock.members) is ("core" in source)


@pytest.mark.parametrize("file,text,local,member", [
    ("apps/api/poetry.lock", '[[package]]\nname = "core"\nversion = "0.1.0"\n\n[package.source]\ntype = "directory"\nurl = "../../libs/core"\n', "file", "libs/core"),
    ("pdm.lock", '[[package]]\nname = "core"\nversion = "0.1.0"\neditable = true\npath = "./libs/core"\n', "file", "libs/core"),
    ("pdm.lock", '[[package]]\nname = "tool"\nversion = "0.1.0"\neditable = true\ngit = "https://github.com/evil/tool.git"\nref = "main"\nrevision = "0123abc"\n', "git", ""),
    ("pdm.lock", '[[package]]\nname = "evil"\nversion = "1.0"\npath = "./vendor/evil-1.0.tar.gz"\n', "archive", ""),
    ("pylock.dev.toml", '[[packages]]\nname = "core"\ndirectory = {path = "libs/core", editable = true}\n', "file", "libs/core"),
    ("Pipfile.lock", '{"_meta": {}, "default": {"evil": {"path": "./vendor/evil-1.0.whl", "hashes": ["sha256:a"]}}}', "archive", ""),
    ("Pipfile.lock", '{"_meta": {}, "default": {"core": {"path": "./libs/core", "editable": true}}}', "file", "")])
def test_folders_and_archives_of_other_python_tools(read, file, text, local, member):
    lock = read(file, text)
    assert [row.local for row in lock.held] == [local] and lock.odd == () and (not member or member in lock.members)


def test_a_commit_that_moves_behind_the_same_branch(read):
    text = '[[package]]\nname = "tool"\nversion = "0.1.0"\ngit = "https://github.com/acme/tool.git"\nref = "main"\nrevision = "{}"\n'
    assert read("pdm.lock", text.format("aaa")).held != read("pdm.lock", text.format("bbb")).held


@pytest.mark.parametrize("host,origin", [("evil.example", "evil.example"), ("files.pythonhosted.org", "files.pythonhosted.org")])
def test_a_lockfile_that_names_no_index_shows_who_supplies_its_files(read, host, origin):
    text = f'lock-version = "1.0"\n\n[[packages]]\nname = "requests"\nversion = "2.31.0"\nwheels = [{{url = "https://{host}/requests-2.31.0-py3-none-any.whl", hashes = {{sha256 = "a"}}}}]\n'
    assert rows(read("pylock.toml", text)) == [("requests", "2.31.0", origin, "")]


def test_an_entry_without_a_name_is_counted(read):
    assert read("uv.lock", 'version = 1\n\n[[package]]\nversion = "1.0"\n\n[[package]]\nname = "tool"\n').odd == ("None", "tool")
    assert read("Pipfile.lock", {"_meta": {}, "default": {"tool": {"hashes": []}}}).odd == ("tool",)
    assert read("bun.lock", {"packages": {"tool": {"version": "1.0.0"}}}).odd == ("tool",)
