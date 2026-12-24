"""Where an import of Python leads, by the folders in which its project keeps modules."""
from __future__ import annotations

import posixpath
import re
import sys
from collections import defaultdict
from collections.abc import Collection, Iterable


def _plain(name: str) -> str:
    return re.sub("[-_.]", "", name).lower()


def guesses(files: Collection[str], loose: bool = False) -> dict[str, bool]:
    """Each file that an import may mean, and whether that is a guess, as it is when there are several."""
    return dict.fromkeys(files, loose or len(files) > 1)


class Modules:
    """The Python files of a project by the names that imports have for them. What an `installed` package brings is none of them."""

    def __init__(self, paths: Iterable[str], installed: Collection[str] = ()):
        self.files: dict[str, set[str]] = defaultdict(set)  # By the path from the top, such as shop/orders.
        self.below: dict[str, set[str]] = defaultdict(set)  # By the path from a src folder.
        self.stems: set[str] = set()
        self.folders: set[str] = set()
        self.packages: set[str] = set()
        self.installed = [*map(_plain, installed)]
        self.foreign: dict[str, bool] = {}
        self.ways: dict[str, list[str]] = {}
        seen = set()
        for path in paths:
            if not path.endswith(".py"):
                continue
            folder, filename = posixpath.split(path)
            module = folder if filename == "__init__.py" else path[:-3]
            self.files[module].add(path)
            self.stems.add(filename[:-3])
            if filename == "__init__.py":
                self.packages.add(folder)
            if folder not in seen:
                seen.add(folder)
                self.folders.update(folder.split("/"))
            if "src/" in module:
                self.below[("/" + module).rsplit("/src/", 1)[-1]].add(path)
        self.names = self.stems | self.folders

    def _ways(self, folder: str) -> list[str]:
        """Where an import may start from in a folder, the nearest first: at each one above it that is no package, or in its src."""
        if folder not in self.ways:
            if folder:
                self.ways[folder] = [*([folder + "/", folder + "/src/"] if folder not in self.packages else ()), *self._ways(posixpath.dirname(folder))]
            else:
                self.ways[folder] = ["", "src/"]
        return self.ways[folder]

    def exact(self, module: str) -> dict[str, bool]:
        """The files that have this path from the top."""
        return guesses(self.files.get(module, ()))

    def found(self, path: str, module: str) -> dict[str, bool]:
        """The files that an import without dots may mean. The nearest folder wins, so a file further up is a guess, and so is a loose
        one in the src folder of another part."""
        found: dict[str, bool] = {}
        if module.rpartition("/")[2] not in self.names:
            return found
        folder = posixpath.dirname(path)
        for way in self._ways(folder):
            if files := self.files.get(way + module):
                found = guesses(files, bool(found)) | found
                if way.rstrip("/") == folder:  # Whatever runs there has its own folder first.
                    return found
        files = self.below.get(module, ())
        return found or guesses(files, "/" not in module and not any(file.endswith("/__init__.py") for file in files))

    def outer(self, module: str) -> str:
        """What an import calls its module when it leads nowhere: nothing for Python's own and for an installed package, which may go by a
        longer or a shorter name, as djangorestframework and rest_framework do."""
        first = module.partition("/")[0]
        if first not in self.foreign:
            name = _plain(first)
            self.foreign[first] = first not in self.names and (first in sys.stdlib_module_names or any(
                name in (package, package.removeprefix("python").removeprefix("py")) or min(len(name), len(package)) > 3
                and (package.startswith(name) or package.endswith(name) or name.startswith(package)) for package in self.installed))
        return "" if self.foreign[first] else module

    def may_mean(self, module: str, path: str) -> bool:
        """Whether an import that leads nowhere may mean this file, as one from a folder that only a setting puts on the search path."""
        own = re.split(r"(?:^|/)(?:src|lib)/", path.removesuffix(".py").removesuffix("/__init__"))[-1].split("/")
        called = module.split("/")
        if called[1:] and called[0] not in self.folders:  # An installation may call the folder so.
            del called[0]
        shorter = min(len(own), len(called))
        return own[-shorter:] == called[-shorter:]
