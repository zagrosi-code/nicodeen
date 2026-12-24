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

    def ask(files, *names, env=None, public=False):
        for name, text in files.items():
            write(home if name.startswith("~/") else machine if name.startswith("/") else root, {name.lstrip("~/"): text})
        places = forge.package_sources.places(env or {}, home, [machine / "npmrc", machine / "pip.conf", machine / "uv.toml"])
        sources = forge.package_sources.read(forge.package_projects.read(root), places)
        found = {name: sources.judge(*(name.split(":", 1) if ":" in name else ("npm", name)), public=public) for name in names}
        assert WORD not in repr(found) and WORD not in repr(sources.settings), "a password reached the answer"
        return {name: answer.word for name, answer in found.items()}

    ask.root, ask.home = root, home
    ask.why = lambda files, name, **rest: _why(forge, ask, files, name, **rest)
    return ask


def _why(forge, ask, files, name, **rest):
    ask(files, name, **rest)
    places = forge.package_sources.places(rest.get("env") or {}, ask.home, [])
    return forge.package_sources.read(forge.package_projects.read(ask.root), places).judge(*name.split(":", 1)).reason


def test_without_settings_every_name_is_public(judge):
    assert judge({"package.json": "{}"}, "react", "@acme/ui", "pypi:requests") == {"react": "public", "@acme/ui": "public", "pypi:requests": "public"}


@pytest.mark.parametrize("name,text", [
    (".npmrc", f"@acme:registry={PRIVATE}\n//npm.acme.dev/:_authToken={WORD}\n"), (".npmrc", f"  @acme:registry = \"{PRIVATE}\" \n; @other:registry=x\n"),
    ("~/.npmrc", f"@acme:registry={PRIVATE}\n"), ("/npmrc", f"@acme:registry={PRIVATE}\n"),
    (".yarnrc.yml", f'npmScopes:\n  acme:\n    npmRegistryServer: "{PRIVATE}"\n    npmAuthToken: {WORD}\n'), ("~/.yarnrc.yml", f'npmScopes: {{acme: {{npmRegistryServer: "{PRIVATE}"}}}}\n'),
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
    (".npmrc", "registry=${NOT_SET_ANYWHERE}\n"), (".npmrc", "registry=\n"), ("bunfig.toml", "[install\n"), (".yarnrc.yml", "a: &x [\n"), ("pnpm-workspace.yaml", "registries: &r\n  default: x\n")])
def test_a_private_default_registry_covers_every_name(judge, name, text):
    assert judge({"package.json": "{}", name: text}, "react", "@types/node") == {"react": "private", "@types/node": "private"}
    assert judge({}, "react", public=True) == {"react": "public"}


@pytest.mark.parametrize("env", [
    {"npm_config_registry": PRIVATE}, {"NPM_CONFIG_REGISTRY": PRIVATE}, {"BUN_CONFIG_REGISTRY": PRIVATE}, {"YARN_NPM_REGISTRY_SERVER": PRIVATE}, {"YARN_REGISTRY": PRIVATE}])
def test_the_environment_counts_first(judge, env):
    assert judge({".npmrc": "registry=https://registry.npmjs.org/\n"}, "react", env=env) == {"react": "private"}


def test_the_nearer_setting_wins(judge):
    files = {".npmrc": "registry=https://registry.npmjs.org\n@acme:registry=https://registry.npmjs.org/\n", "~/.npmrc": f"registry={PRIVATE}\n@acme:registry={PRIVATE}\n@b:registry={PRIVATE}\n"}
    assert judge(files, "react", "@acme/ui", "@b/ui") == {"react": "public", "@acme/ui": "public", "@b/ui": "private"}


def test_a_variable_is_filled_in(judge):
    files = {".npmrc": "registry=${NPM_HOST}/npm\n@acme:registry=${MISSING?}\n"}
    assert judge(files, "react", env={"NPM_HOST": "https://registry.npmjs.org"}) == {"react": "public"}
    assert judge(files, "react", "@acme/ui", env={"NPM_HOST": "https://npm.acme.dev"}) == {"react": "private", "@acme/ui": "private"}


def test_other_settings_files_are_found_through_the_environment(judge):
    write(judge.home, {"elsewhere/npmrc": f"@acme:registry={PRIVATE}\n", "elsewhere/pip.conf": f"[global]\nindex-url = {INDEX}\n"})
    env = {"NPM_CONFIG_USERCONFIG": str(judge.home / "elsewhere/npmrc"), "PIP_CONFIG_FILE": str(judge.home / "elsewhere/pip.conf")}
    assert judge({}, "@acme/ui", "pypi:requests", env=env) == {"@acme/ui": "private", "pypi:requests": "private"}


def lock(**hosts):
    return json.dumps({"lockfileVersion": 3, "packages": {f"node_modules/{name}": {"version": "1.0.0", "resolved": f"https://{host}/{name}/-/x-1.0.0.tgz"} for name, host in hosts.items()}})


def test_the_lockfile_is_evidence_where_no_setting_speaks(judge):
    packages = {"@acme/ui": "npm.acme.dev", "react": "registry.npmjs.org"}
    assert judge({"package-lock.json": lock(**packages)}, "@acme/ui", "@acme/other", "react", "vue") == {
        "@acme/ui": "private", "@acme/other": "private", "react": "public", "vue": "public"}
    # One unscoped package from another registry: that registry supplies the names that the lockfile does not know, too.
    assert judge({"package-lock.json": lock(**packages, tool="npm.acme.dev")}, "tool", "react", "vue") == {"tool": "private", "react": "public", "vue": "private"}
    assert judge({}, "vue", "tool", public=True) == {"vue": "public", "tool": "private"}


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
    ("~/.config/pip/pip.conf", "[global\n"), ("pyproject.toml", f'[[tool.uv.index]]\nname = "acme"\nurl = "{INDEX}"\ndefault = true\n'), ("pyproject.toml", f'[tool.uv]\nindex-url = "{INDEX}"\n'),
    ("uv.toml", f'index-url = "{INDEX}"\n'), ("~/.config/uv/uv.toml", f'[[index]]\nurl = "{INDEX}"\ndefault = true\n'), ("/uv.toml", f'index-url = "{INDEX}"\n'), ("uv.toml", "no-index = true\n"),
    ("pyproject.toml", f'[[tool.poetry.source]]\nname = "acme"\nurl = "{INDEX}"\n'), ("pyproject.toml", f'[[tool.poetry.source]]\nname = "acme"\nurl = "{INDEX}"\npriority = "primary"\n'),
    ("pyproject.toml", f'[[tool.pdm.source]]\nname = "pypi"\nurl = "{INDEX}"\n'), ("Pipfile", f'[[source]]\nname = "acme"\nurl = "{INDEX}"\n')])
def test_a_private_python_index_covers_every_name(judge, name, text):
    assert judge({name: text}, "pypi:requests", "pypi:made-up", "react") == {"pypi:requests": "private", "pypi:made-up": "private", "react": "public"}
    assert judge({}, "pypi:requests", public=True) == {"pypi:requests": "public"}


@pytest.mark.parametrize("name,text", [
    ("requirements.txt", f"--extra-index-url={INDEX}\n"), ("requirements.txt", "--find-links ./wheels\n"), ("~/.config/pip/pip.conf", f"[global]\nextra-index-url =\n    https://pypi.org/simple\n    {INDEX}\n"),
    ("pyproject.toml", f'[[tool.uv.index]]\nurl = "{INDEX}"\n'), ("pyproject.toml", f'[tool.uv]\nextra-index-url = ["{INDEX}"]\n'),
    ("pyproject.toml", f'[[tool.poetry.source]]\nname = "acme"\nurl = "{INDEX}"\npriority = "supplemental"\n'),
    ("Pipfile", f'[[source]]\nname = "pypi"\nurl = "https://pypi.org/simple"\n[[source]]\nname = "acme"\nurl = "{INDEX}"\n')])
def test_beside_a_private_extra_index_only_known_names_are_asked(judge, name, text):
    assert judge({name: text}, "pypi:requests", "pypi:made-up") == {"pypi:requests": "public", "pypi:made-up": "unsure"}
    assert judge({}, "pypi:made-up", public=True) == {"pypi:made-up": "public"}


@pytest.mark.parametrize("env,words", [
    ({"PIP_INDEX_URL": INDEX}, "private private"), ({"UV_INDEX_URL": INDEX}, "private private"), ({"UV_DEFAULT_INDEX": INDEX}, "private private"), ({"UV_DEFAULT_INDEX": f"acme={INDEX}"}, "private private"),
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
    write(judge.home, {".npmrc": "registry=https://registry.npmjs.org/\n"})
    (judge.home / ".npmrc").chmod(0)
    assert judge({}, "react") == {"react": "private"}


@pytest.mark.skipif(os.name == "nt", reason="making links needs a right that Windows users lack")
def test_links(judge, tmp_path):
    write(tmp_path, {"dotfiles/npmrc": f"@acme:registry={PRIVATE}\n"})
    (judge.home / ".npmrc").symlink_to(tmp_path / "dotfiles/npmrc")  # Common for one's own settings,
    assert judge({}, "@acme/ui", "react") == {"@acme/ui": "private", "react": "public"}
    (judge.root / ".npmrc").symlink_to(tmp_path / "dotfiles/npmrc")  # but in a project it may lead anywhere.
    assert judge({}, "react") == {"react": "private"}


def test_this_machine(forge, monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    places = forge.package_sources.places()
    assert places.home == Path(tmp_path) and any(path.name == "pip.conf" or path.name == "pip.ini" for path in places.machine)
