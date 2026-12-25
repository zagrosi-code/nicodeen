"""The Python packages that a project asks for or locks, and the files that name packages in any language."""
import re
import tomllib

from ..core import storage

REQUIREMENTS = re.compile(r"(?:^|/)(?:[\w.-]*requirements[\w.-]*|requirements/[^/]+)\.(?:in|txt)$")
# Files that name packages too, and that nothing here reads.
OTHERS = re.compile(r"(?:^|/)(?:Cargo\.(?:toml|lock)|go\.(?:mod|sum)|Gemfile(?:\.lock)?|Pipfile(?:\.lock)?|composer\.(?:json|lock)|pom\.xml|setup\.(?:py|cfg)"
                    r"|(?:build|settings)\.gradle(?:\.kts)?|environment\.ya?ml|npm-shrinkwrap\.json|pnpm-(?:lock|workspace)\.yaml|(?:yarn|poetry|pdm|mix|pubspec)\.lock"
                    r"|bun\.lockb?|deno\.(?:jsonc?|lock)|pubspec\.yaml|mix\.exs|build\.sbt|Package\.(?:swift|resolved)|Podfile(?:\.lock)?|conanfile\.(?:py|txt)|vcpkg\.json"
                    r"|packages\.(?:config|lock\.json)|Directory\.Packages\.props|[^/]+\.(?:csproj|fsproj|vbproj|gemspec|versions\.toml|cabal))$")
LOCKED = re.compile(r'^name = "([^"]+)"', re.MULTILINE)
# The name in a line such as `requests[socks]>=2` or `tool @ https://example.org/tool.whl`. An option, a folder or an address alone has none.
ASKED = re.compile(r"^[^\S\n]*+([A-Za-z0-9][\w.-]*+)[^\S\n]*+(?:$|[\[(<>=!~;@#]|--)", re.MULTILINE)


def _python_name(name):
    return re.sub("[-_.]+", "-", name).lower()


def declared(root, names):
    """The Python packages that a project asks for or locks, as far as its files can be read, without those that it holds itself."""
    found, own = set(), set()
    for path in names:
        name = path.rpartition("/")[2]
        lock = name in ("uv.lock", "poetry.lock", "pdm.lock")
        if not lock and name != "pyproject.toml" and not REQUIREMENTS.search(path):
            continue
        try:
            text = storage.read_no_follow(str(root / path), 4 << 20).decode("utf-8-sig")
            if name != "pyproject.toml":
                found.update((LOCKED if lock else ASKED).findall(text))
                continue
            manifest = tomllib.loads(text)
            project, tools = manifest.get("project", {}), manifest.get("tool", {})
            poetry = tools.get("poetry", {})
            own |= {table["name"] for table in (project, poetry) if "name" in table}
            found.update(*(table.get(key, {}) for table in (poetry, *poetry.get("group", {}).values()) for key in ("dependencies", "dev-dependencies")))
            lists = [project.get("dependencies", []), *project.get("optional-dependencies", {}).values(), *manifest.get("dependency-groups", {}).values(),
                     tools.get("uv", {}).get("dev-dependencies", []), manifest.get("build-system", {}).get("requires", [])]
            found.update(ASKED.findall("\n".join(spec for specs in lists for spec in specs if isinstance(spec, str))))
        except (OSError, ValueError, TypeError, AttributeError, RecursionError):
            continue  # Its packages then count as possible users, which says too much and hides nothing.
    return {*map(_python_name, found)} - {"python", *map(_python_name, own)}
