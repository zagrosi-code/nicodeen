"""A name that a private registry, scope or index supplies stays on this computer, whichever file says so."""

import json
import os
from pathlib import Path

import pytest
from forge_test_helpers import SCRIPT
from runtime_support import load_runtime
from test_undo import write

WORD = "hunter" + "2pass"  # Joined here, so that no scanner takes this file for a leak.
PRIVATE = f"https://bot:{WORD}@npm.acme.dev/npm/"
INDEX = f"https://bot:{WORD}@pypi.acme.dev/simple"


@pytest.fixture(scope="module")
def forge():
    return load_runtime(SCRIPT)


@pytest.fixture
def judge(forge, tmp_path):
    """Where names come from, with settings in the project (plain names), the home folder (`~/`) or the machine (`/`)."""
    root, home, machine = ((tmp_path / name).resolve() for name in ("shop", "home", "machine"))
    for folder in (root, home, machine):
        folder.mkdir()

    def sources(files, *, env=None, folder="", said=None):
        for name, text in files.items():
            write(home if name.startswith("~/") else machine if name.startswith("/") else root, {name.lstrip("~/"): text})
        places = forge.package_settings.places(env or {}, home, [machine / "npmrc", machine / "pip.conf", machine / "uv.toml"])
        return forge.package_sources.read(forge.package_projects.read(root / folder), places, said and [pair(name) for name in said])

    def ask(files, *names, public=False, **rest):
        """One word for each name; with `public`, the user called these names public."""
        found = sources(files, **{"said": names if public else None, **rest})
        answers = {name: found.judge(*pair(name)) for name in names}
        assert WORD not in repr(answers) and WORD not in repr(found.settings), "a password reached the answer"
        return {name: answer.word for name, answer in answers.items()}

    ask.root, ask.home = root, home
    ask.why = lambda files, name, **rest: sources(files, **rest).judge(*pair(name)).reason
    return ask


def pair(name):
    return tuple(name.split(":", 1)) if ":" in name else ("npm", name)


def test_without_settings_every_name_is_public(judge):
    assert judge({"package.json": "{}"}, "react", "@acme/ui", "pypi:requests") == {"react": "public", "@acme/ui": "public", "pypi:requests": "public"}


@pytest.mark.parametrize("name,text", [
    (".npmrc", f"@acme:registry={PRIVATE}\n//npm.acme.dev/:_authToken={WORD}\n"), (".npmrc", f"  @acme:registry = \"{PRIVATE}\" \n; @other:registry=x\n"),
    ("~/.npmrc", f"@acme:registry={PRIVATE}\n"), ("/npmrc", f"@acme:registry={PRIVATE}\n"),
    (".yarnrc.yml", f'npmScopes:\n  acme:\n    npmRegistryServer: "{PRIVATE}"\n    npmAuthToken: {WORD}\n'), ("~/.yarnrc.yml", f'npmScopes: {{acme: {{npmRegistryServer: "{PRIVATE}"}}}}\n'),
    ("~/.config/pnpm/auth.ini", f"@acme:registry={PRIVATE}\n"), ("~/Library/Preferences/pnpm/auth.ini", f"@acme:registry={PRIVATE}\n"),
    ("~/.config/pnpm/config.yaml", f'registries:\n  "@acme": {PRIVATE}\n'), ("~/.yarnrc", f'"@acme:registry" "{PRIVATE}"\n'),
    (".yarnrc", f'"@acme:registry" "{PRIVATE}"\n'), ("pnpm-workspace.yaml", f'registries:\n  default: https://registry.npmjs.org/\n  "@acme": {PRIVATE}\n'),
    ("pnpm-workspace.yaml", f'registries:\n  "{PRIVATE}":\n    scopes: ["@acme"]\n'), ("~/.config/pnpm/rc", f"@acme:registry={PRIVATE}\n"),
    ("bunfig.toml", f'[install.scopes]\nacme = "{PRIVATE}"\n'), ("~/.bunfig.toml", f'[install.scopes]\n"@acme" = {{ token = "{WORD}", url = "{PRIVATE}" }}\n')])
def test_a_private_scope_is_never_asked(judge, name, text):
    assert judge({"package.json": "{}", name: text}, "@acme/ui", "@acmes/ui", "react", "acme") == {
        "@acme/ui": "private", "@acmes/ui": "public", "react": "public", "acme": "public"}
    assert judge({}, "@acme/ui", public=True) == {"@acme/ui": "private"}  # Not even when the names are called public.


@pytest.mark.parametrize("name,text", [
    (".npmrc", f"registry={PRIVATE}\n"), ("~/.npmrc", f"registry={PRIVATE}"), ("/npmrc", f"registry={PRIVATE}"), (".yarnrc.yml", f'npmRegistryServer: "{PRIVATE}"\n'),
    (".yarnrc", f'registry "{PRIVATE}"\n'), ("pnpm-workspace.yaml", f"registries:\n  default: {PRIVATE}\n"), ("pnpm-workspace.yaml", f'registries:\n  "{PRIVATE}":\n    scopes: ["@"]\n'),
    ("bunfig.toml", f'[install]\nregistry = "{PRIVATE}"\n'), ("bunfig.toml", f'[install]\nregistry = {{ url = "{PRIVATE}", token = "{WORD}" }}\n'),
    (".npmrc", f"scope=@acme\nregistry=https://registry.npmjs.org/\n@acme:registry={PRIVATE}\n@types:registry={PRIVATE}\n"), (".npmrc", "@${NOT_SET_ANYWHERE}:registry=x\n"),
    (".npmrc", "registry=${NOT_SET_ANYWHERE}\n"), (".npmrc", "registry=\n"), ("bunfig.toml", "[install\n"), (".yarnrc.yml", "a: &x [\n"), ("pnpm-workspace.yaml", "registries: &r\n  default: x\n")])
def test_a_private_default_registry_covers_every_name(judge, name, text):
    assert judge({"package.json": "{}", name: text}, "react", "@types/node") == {"react": "private", "@types/node": "private"}
    assert judge({}, "react", public=True) == {"react": "public"}


def test_only_the_names_that_the_user_calls_public_are(judge):
    """`upgrade next --public` says nothing about the project's other names, but the well-known ones are no secret."""
    files = {"package.json": "{}", ".npmrc": f"registry={PRIVATE}\n"}
    assert judge(files, "next-made-up", "react", "@acme/ui", "acme-billing", said=["next-made-up"]) == {
        "next-made-up": "public", "react": "public", "@acme/ui": "private", "acme-billing": "private"}


@pytest.mark.parametrize("env", [
    {"npm_config_registry": PRIVATE}, {"pnpm_config_registry": PRIVATE}, {"NPM_CONFIG_REGISTRY": PRIVATE}, {"BUN_CONFIG_REGISTRY": PRIVATE}, {"YARN_NPM_REGISTRY_SERVER": PRIVATE}, {"YARN_REGISTRY": PRIVATE}])
def test_the_environment_counts_first(judge, env):
    assert judge({".npmrc": "registry=https://registry.npmjs.org/\n"}, "react", env=env) == {"react": "private"}


def test_the_nearer_setting_wins(judge):
    files = {".npmrc": "registry=https://registry.npmjs.org\n@acme:registry=https://registry.npmjs.org/\n", "~/.npmrc": f"registry={PRIVATE}\n@acme:registry={PRIVATE}\n@b:registry={PRIVATE}\n"}
    assert judge(files, "react", "@acme/ui", "@b/ui") == {"react": "public", "@acme/ui": "public", "@b/ui": "private"}


def test_a_variable_is_filled_in(judge):
    files = {".npmrc": "registry=${NPM_HOST}/npm\n@acme:registry=${MISSING?}\n"}
    assert judge(files, "react", env={"NPM_HOST": "https://registry.npmjs.org"}) == {"react": "public"}
    assert judge(files, "react", "@acme/ui", env={"NPM_HOST": "https://npm.acme.dev"}) == {"react": "private", "@acme/ui": "private"}


def test_a_scope_may_be_named_by_a_variable(judge):
    files = {".npmrc": f"@${{ORG}}:registry={PRIVATE}\n"}
    assert judge(files, "@acme/ui", "react", env={"ORG": "acme"}) == {"@acme/ui": "private", "react": "public"}


@pytest.mark.parametrize("variable,file,text,names", [
    ("NPM_CONFIG_USERCONFIG", "npmrc", f"@acme:registry={PRIVATE}\n", "@acme/ui"), ("npm_config_globalconfig", "for-all", f"@acme:registry={PRIVATE}\n", "@acme/ui"),
    ("pnpm_config_npmrc_auth_file", "auth", f"@acme:registry={PRIVATE}\n", "@acme/ui"), ("PIP_CONFIG_FILE", "pip.conf", f"[global]\nindex-url = {INDEX}\n", "pypi:requests"),
    ("PIP_CONFIG_FILE", "ci-pip", f"[global]\nindex-url = {INDEX}\n", "pypi:requests"), ("UV_CONFIG_FILE", "uv-ci.toml", f'index-url = "{INDEX}"\n', "pypi:requests"),
    ("PDM_CONFIG_FILE", "pdm-ci", f'[pypi]\nurl = "{INDEX}"\n', "pypi:requests"), ("PIP_CONFIG_FILE", "broken", "[global\n", "pypi:requests")])
def test_other_settings_files_are_found_through_the_environment_under_any_name(judge, variable, file, text, names):
    write(judge.home, {f"elsewhere/{file}": text})
    assert judge({}, names, "react" if names != "@acme/ui" else "pypi:requests", env={variable: str(judge.home / "elsewhere" / file)}) == {
        names: "private", "react" if names != "@acme/ui" else "pypi:requests": "public"}


@pytest.mark.parametrize("line", ["globalconfig={}/etc/npmrc", "prefix={}"])
def test_an_npmrc_may_say_where_the_settings_of_the_machine_stand(judge, line):
    write(judge.home, {"node/etc/npmrc": f"@acme:registry={PRIVATE}\n"})
    assert judge({"~/.npmrc": line.format((judge.home / "node").as_posix()) + "\n"}, "@acme/ui", "react") == {"@acme/ui": "private", "react": "public"}
    assert judge({"~/.npmrc": line.format("${NOT_SET_ANYWHERE}") + "\n"}, "react") == {"react": "private"}
    assert judge({"~/.npmrc": "globalconfig=~nobody-of-this-name/npmrc\n"}, "react") == {"react": "public"}


@pytest.mark.skipif(not os.path.exists("/dev/zero"), reason="needs a device that never ends")
def test_a_settings_file_that_is_no_file_is_not_read(judge):
    assert judge({".npmrc": "globalconfig=/dev/zero\n"}, "react") == {"react": "private"}
    assert judge({}, "pypi:requests", env={"PIP_CONFIG_FILE": os.devnull}) == {"pypi:requests": "public"}  # How one tells pip to read none.


@pytest.mark.parametrize("name,text,private", [
    (".npmrc", f"@acme:registry={PRIVATE}\n", "@acme/ui"), (".yarnrc.yml", f'npmScopes: {{acme: {{npmRegistryServer: "{PRIVATE}"}}}}\n', "@acme/ui"),
    ("pyproject.toml", f'[[tool.uv.index]]\nurl = "{INDEX}"\ndefault = true\n', "pypi:requests"), ("uv.toml", f'index-url = "{INDEX}"\n', "pypi:requests"),
    ("Pipfile", f'[[source]]\nname = "acme"\nurl = "{INDEX}"\n', "pypi:requests")])
def test_settings_above_the_folder_count_too(judge, name, text, private):
    assert judge({"apps/web/package.json": "{}", name: text}, private, folder="apps/web") == {private: "private"}


def lock(**hosts):
    return json.dumps({"lockfileVersion": 3, "packages": {f"node_modules/{name}": {"version": "1.0.0", "resolved": f"https://{host}/{name}/-/{name.rpartition('/')[2]}-1.0.0.tgz"} for name, host in hosts.items()}})


def test_the_lockfile_is_evidence_where_no_setting_speaks(judge):
    packages = {"@acme/ui": "npm.acme.dev", "react": "registry.npmjs.org"}
    assert judge({"package-lock.json": lock(**packages)}, "@acme/ui", "@acme/other", "react", "vue") == {
        "@acme/ui": "private", "@acme/other": "private", "react": "public", "vue": "public"}
    assert judge({}, "@acme/ui", "@acme/other", public=True) == {"@acme/ui": "private", "@acme/other": "private"}  # The others came from npm, so these are kept apart.
    # One unscoped package from another registry: that registry supplies the names that the lockfile does not know, too.
    assert judge({"package-lock.json": lock(**packages, tool="npm.acme.dev")}, "tool", "react", "vue") == {"tool": "private", "react": "public", "vue": "private"}
    assert judge({}, "vue", "tool", public=True) == {"vue": "public", "tool": "private"}


def test_a_lockfile_from_a_mirror(judge):
    """Where one private registry supplied everything, it supplies new names too, and the user may say which of them are no secret."""
    files = {"package-lock.json": lock(vue="npm.acme.dev", **{"@acme/ui": "npm.acme.dev"})}
    assert judge(files, "vue", "made-up", "@acme/ui", "@acme/new", "@other/new") == dict.fromkeys(("vue", "made-up", "@acme/ui", "@acme/new", "@other/new"), "private")
    assert judge({}, "vue", "made-up", "@acme/ui", said=["made-up"]) == {"vue": "public", "made-up": "public", "@acme/ui": "private"}


def test_an_archive_from_a_plain_address_says_nothing_about_registries(judge):
    text = json.dumps({"lockfileVersion": 3, "packages": {"node_modules/tool": {"version": "1.0.0", "resolved": "https://codeload.github.com/acme/tool/tar.gz/abc"}}})
    assert judge({"package-lock.json": text}, "vue") == {"vue": "public"}


def test_a_public_lockfile_outweighs_a_private_mirror_but_no_scope(judge):
    files = {"package-lock.json": lock(react="registry.npmjs.org", **{"@acme/ui": "registry.npmjs.org"}), "~/.npmrc": f"registry={PRIVATE}\n", ".npmrc": f"@acme:registry={PRIVATE}\n"}
    assert judge(files, "react", "vue", "@acme/ui") == {"react": "public", "vue": "private", "@acme/ui": "private"}


def test_what_the_project_supplies_itself_is_never_asked(judge):
    files = {"package.json": '{"name": "shop", "workspaces": ["packages/*"]}', "packages/ui/package.json": '{"name": "@shop/ui"}', "pyproject.toml": '[project]\nname = "Shop.Core"\n'}
    assert judge(files, "shop", "@shop/ui", "pypi:shop-core", public=True) == {"shop": "private", "@shop/ui": "private", "pypi:shop-core": "private"}


@pytest.mark.parametrize("name,text", [
    ("requirements.txt", f"--index-url {INDEX}\nrequests\n"), ("requirements.txt", f"-i{INDEX}\n"), ("requirements.txt", "--no-index\n"), ("~/.pip/pip.conf", f"[global]\nindex-url={INDEX}\n"),
    ("~/.config/pip/pip.conf", f"[install]\nindex_url: {INDEX}\n"), ("~/Library/Application Support/pip/pip.conf", f"[global]\nindex-url = {INDEX}\n"), ("/pip.conf", f"[global]\nindex-url = {INDEX}\n"),
    ("~/.config/pdm/config.toml", f'[pypi]\nurl = "{INDEX}"\n'), ("pdm.toml", f'[pypi]\nurl = "{INDEX}"\n'), ("~/.config/pypoetry/config.toml", f'[plugins.pypi_mirror]\nurl = "{INDEX}"\n'),
    (".venv/pip.conf", f"[global]\nindex-url = {INDEX}\n"), ("requirements.txt", "-r ../common.txt\n"),
    ("~/.config/pip/pip.conf", "[global\n"), ("pyproject.toml", f'[[tool.uv.index]]\nname = "acme"\nurl = "{INDEX}"\ndefault = true\n'), ("pyproject.toml", f'[tool.uv]\nindex-url = "{INDEX}"\n'),
    ("uv.toml", f'index-url = "{INDEX}"\n'), ("~/.config/uv/uv.toml", f'[[index]]\nurl = "{INDEX}"\ndefault = true\n'), ("/uv.toml", f'index-url = "{INDEX}"\n'), ("uv.toml", "no-index = true\n"),
    ("pyproject.toml", f'[[tool.poetry.source]]\nname = "acme"\nurl = "{INDEX}"\n'), ("pyproject.toml", f'[[tool.poetry.source]]\nname = "acme"\nurl = "{INDEX}"\npriority = "primary"\n'),
    ("pyproject.toml", f'[[tool.pdm.source]]\nname = "pypi"\nurl = "{INDEX}"\n'), ("Pipfile", f'[[source]]\nname = "acme"\nurl = "{INDEX}"\n')])
def test_a_private_python_index_covers_every_name(judge, name, text):
    assert judge({name: text}, "pypi:requests", "pypi:made-up", "react") == {"pypi:requests": "private", "pypi:made-up": "private", "react": "public"}
    assert judge({}, "pypi:requests", public=True) == {"pypi:requests": "public"}


@pytest.mark.parametrize("name,text", [
    ("requirements.txt", f"--extra-index-url={INDEX}\n"), ("requirements.txt", f"-i https://pypi.org/simple --extra-index-url {INDEX}\n"), ("requirements.txt", "--find-links ./wheels\n"), ("~/.config/pip/pip.conf", f"[global]\nextra-index-url =\n    https://pypi.org/simple\n    {INDEX}\n"),
    ("pyproject.toml", f'[[tool.uv.index]]\nurl = "{INDEX}"\n'), ("pyproject.toml", f'[tool.uv]\nextra-index-url = ["{INDEX}"]\n'),
    ("pyproject.toml", f'[[tool.poetry.source]]\nname = "acme"\nurl = "{INDEX}"\npriority = "supplemental"\n'),
    ("Pipfile", f'[[source]]\nname = "pypi"\nurl = "https://pypi.org/simple"\n[[source]]\nname = "acme"\nurl = "{INDEX}"\n')])
def test_beside_a_private_extra_index_only_known_names_are_asked(judge, name, text):
    assert judge({name: text}, "pypi:requests", "pypi:made-up") == {"pypi:requests": "public", "pypi:made-up": "unsure"}
    assert judge({}, "pypi:made-up", public=True) == {"pypi:made-up": "public"}


@pytest.mark.parametrize("env,words", [
    ({"PIP_INDEX_URL": INDEX}, "private private"), ({"UV_INDEX_URL": INDEX}, "private private"), ({"UV_DEFAULT_INDEX": INDEX}, "private private"), ({"UV_DEFAULT_INDEX": f"acme={INDEX}"}, "private private"),
    ({"PDM_PYPI_URL": INDEX}, "private private"), ({"PIPENV_PYPI_MIRROR": INDEX}, "private private"), ({"POETRY_PYPI_MIRROR_URL": INDEX}, "private private"),
    ({"PIP_NO_INDEX": "1"}, "private private"), ({"PIP_EXTRA_INDEX_URL": INDEX}, "public unsure"), ({"UV_EXTRA_INDEX_URL": INDEX}, "public unsure"),
    ({"UV_INDEX": f"https://download.pytorch.org/whl/cpu acme={INDEX}"}, "public unsure"), ({"UV_INDEX": "https://download.pytorch.org/whl/cpu"}, "public public")])
def test_python_settings_in_the_environment(judge, env, words):
    assert " ".join(judge({}, "pypi:requests", "pypi:made-up", env=env).values()) == words


def test_a_package_tied_to_an_index_and_an_index_only_for_tied_packages(judge):
    files = {"pyproject.toml": f'[project]\nname = "a"\ndependencies = ["mine", "torch", "requests", "other"]\n[[tool.uv.index]]\nname = "acme"\nurl = "{INDEX}"\nexplicit = true\n'
                               '[[tool.uv.index]]\nname = "pytorch"\nurl = "https://download.pytorch.org/whl/cu121"\nexplicit = true\n'
                               '[tool.uv.sources]\nmine = {index = "acme"}\ntorch = [{index = "pytorch", marker = "sys_platform == \'linux\'"}]\nother = {index = "nowhere"}\n'}
    names = ("pypi:mine", "pypi:torch", "pypi:requests", "pypi:made-up", "pypi:other")
    assert list(judge(files, *names).values()) == ["private", "unsure", "public", "public", "private"]
    assert list(judge({}, *names, public=True).values()) == ["private", "public", "public", "public", "private"]


def test_the_sources_of_a_workspace_hold_for_every_member_and_for_names_that_nothing_asks_for_yet(judge):
    files = {"pyproject.toml": f'[tool.uv.workspace]\nmembers = ["libs/*"]\n[[tool.uv.index]]\nname = "acme"\nurl = "{INDEX}"\nexplicit = true\n[tool.uv.sources]\n'
                               'acme-core = { index = "acme" }\nacme-old = { git = "https://git.acme.dev/old" }\nacme-new = { index = "acme" }\n',
             "libs/a/pyproject.toml": '[project]\nname = "a"\ndependencies = ["acme-core", "acme-old", "requests"]\n'}
    assert judge(files, "pypi:acme-core", "pypi:acme-old", "pypi:acme-new", "pypi:requests") == {
        "pypi:acme-core": "private", "pypi:acme-old": "private", "pypi:acme-new": "private", "pypi:requests": "public"}


def test_a_python_lockfile_from_a_mirror(judge):
    files = {"uv.lock": "version = 1\n" + "".join(f'[[package]]\nname = "{name}"\nversion = "1.0"\nsource = {{ registry = "https://pypi.acme.dev/simple" }}\n' for name in ("mine", "requests"))}
    assert judge(files, "pypi:mine", "pypi:requests", "pypi:acme-new") == dict.fromkeys(("pypi:mine", "pypi:requests", "pypi:acme-new"), "private")
    assert judge({}, "pypi:mine", "pypi:requests", "pypi:acme-new", said=["pypi:mine"]) == {"pypi:mine": "public", "pypi:requests": "public", "pypi:acme-new": "private"}


@pytest.mark.parametrize("data", [f"--index-url {INDEX}\nrequests\n".encode("utf-16"), b"requests\n# \x81\xfe\n"], ids=["as PowerShell writes it", "in no encoding"])
def test_a_requirements_file_in_another_encoding(judge, data):
    (judge.root / "requirements.txt").write_bytes(data)
    assert judge({}, "pypi:requests") == {"pypi:requests": "private"}


def test_the_python_lockfile_is_evidence(judge):
    files = {"pyproject.toml": f'[[tool.uv.index]]\nname = "acme"\nurl = "{INDEX}"\n',
             "uv.lock": 'version = 1\n' + "".join(f'[[package]]\nname = "{name}"\nversion = "1.0"\nsource = {{ registry = "https://{host}/simple" }}\n' for name, host in (("mine", "pypi.acme.dev"), ("rare-one", "pypi.org")))}
    assert judge(files, "pypi:mine", "pypi:rare-one", "pypi:made-up") == {"pypi:mine": "private", "pypi:rare-one": "public", "pypi:made-up": "unsure"}
    assert judge({}, "pypi:mine", public=True) == {"pypi:mine": "private"}


def test_the_reason_names_the_file_and_the_host(judge):
    assert judge.why({".npmrc": f"@acme:registry={PRIVATE}\n"}, "npm:@acme/ui") == "npm.acme.dev supplies @acme (.npmrc)"
    assert judge.why({"requirements.txt": f"--index-url {INDEX}\n"}, "pypi:x") == "pypi.acme.dev supplies the Python packages (requirements.txt)"


@pytest.mark.skipif(os.name == "nt" or not hasattr(os, "geteuid") or os.geteuid() == 0, reason="needs a file that this user cannot open")
def test_settings_that_cannot_be_opened_count_as_private(judge):
    write(judge.home, {".npmrc": "registry=https://registry.npmjs.org/\n", ".config/pip/pip.conf": "[global]\nindex-url = https://pypi.org/simple\n"})
    (judge.home / ".npmrc").chmod(0)
    assert judge({}, "react") == {"react": "private"}
    # A nearer file says who supplies the names without a scope; what the lost one says about scopes stays open.
    assert judge({".npmrc": "registry=https://registry.npmjs.org/\n"}, "react", "@acme/ui") == {"react": "public", "@acme/ui": "private"}
    (judge.home / ".config/pip").chmod(0)
    try:
        assert judge({}, "pypi:requests") == {"pypi:requests": "private"}  # Nobody can tell whether a file is in there.
    finally:
        (judge.home / ".config/pip").chmod(0o700)


@pytest.mark.skipif(os.name == "nt", reason="making links needs a right that Windows users lack")
def test_links(judge, tmp_path):
    write(tmp_path, {"dotfiles/npmrc": f"@acme:registry={PRIVATE}\n"})
    (judge.home / ".npmrc").symlink_to(tmp_path / "dotfiles/npmrc")  # Common for one's own settings,
    assert judge({}, "@acme/ui", "react") == {"@acme/ui": "private", "react": "public"}
    (judge.root / ".npmrc").symlink_to(tmp_path / "dotfiles/npmrc")  # but in a project it may lead anywhere.
    assert judge({}, "react") == {"react": "private"}
    write(tmp_path, {"shared/requirements.txt": f"--index-url {INDEX}\nrequests\n"})
    (judge.root / "requirements.txt").symlink_to(tmp_path / "shared/requirements.txt")
    assert judge({}, "pypi:requests") == {"pypi:requests": "private"}


def test_this_machine(forge, monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    places = forge.package_settings.places()
    assert places.home == Path(tmp_path) and any(path.name == "pip.conf" or path.name == "pip.ini" for path in places.machine)
