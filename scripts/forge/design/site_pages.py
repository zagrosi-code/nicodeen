"""Which pages of a site to look at, and from which folder: those that were named, those of a plan, those Git keeps, or those the start page leads to."""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable
from functools import partial
import os
from pathlib import Path, PurePosixPath
import re
from typing import Any, NamedTuple
from urllib.parse import quote, urlsplit

from ..changes import provenance
from . import browser as _browser
from . import design_look as _look

MOST = 24  # Pages that are looked at when nobody named any.
ALIKE = 3  # Of the pages in one folder of a running site, such as the articles of a blog.
ASIDE = {"node_modules", "vendor", "bower_components", "test", "tests", "__tests__", "spec", "e2e", "fixtures", "__fixtures__", "coverage"}  # Folders whose pages no visitor sees.
PAGE = re.compile(r"<(?:!doctype html|html|head|body)\b", re.IGNORECASE)
TEMPLATE = re.compile(r"\{%|<%|<\?(?!xml)")  # A server fills these in first.
NAMED = re.compile(r"""\s(?:href|src|poster)\s*=\s*["']?(?![a-z]+:|//|#)([^"'\s>#?]+)""", re.IGNORECASE)  # Files of the same site.
# Where the links of a page lead on the same site. Those that end a visit or delete something are left alone.
LINKS = r"""() => [...document.querySelectorAll("a[href]")].filter(a => a.origin === location.origin && !a.hasAttribute("download") && !/\b(?:log|sign)-?out\b|\b(?:delete|remove|unsubscribe)\b/i.test(a.href)
  && !/\.(?!html?$|php$|aspx?$)[a-z]\w{1,4}$/i.test(a.pathname)).map(a => a.pathname + a.search)"""


class Place(NamedTuple):
    """One page, or one state of a screen."""
    label: str
    path: str  # What follows the address of a version.
    how: dict[str, Any] = {}
    whole: bool = True  # A later state is one screen, and all of its page is looked at as it opens.
    screen: str = ""  # Whose state it is.
    home: str = ""  # The folder it is served from, by its path from the versions' folder.
    own: str | None = None  # Its file, by the same path.


def path_of(address: str) -> str:
    """What follows the host in an address, so that a page can be opened in both versions."""
    parts = urlsplit(address)
    return (parts.path or "/") + (f"?{parts.query}" if parts.query else "") + (f"#{parts.fragment}" if parts.fragment else "")


def file_place(folder: Path, name: str, home: str | None = None) -> Place:
    """A page that is a file in `folder`, served from its `home` or from where its own links say that the site begins."""
    page = folder / name
    if home is None:
        home = _home(folder, page)
    inside = PurePosixPath(name).relative_to(home).as_posix()
    return Place(name, f"/{quote(inside)}", home=home, own=name)


def _home(folder: Path, page: Path) -> str:
    """The folder a site is served from: the lowest that holds all a page names, and the one where its absolute addresses lead somewhere."""
    try:
        names = NAMED.findall(page.read_text(encoding="utf-8", errors="replace"))
    except OSError:  # It is gone now.
        names = []
    near = [Path(os.path.normpath(page.parent / name)) for name in names if not name.startswith("/")]
    base = Path(os.path.commonpath([page.parent, *(path.parent for path in near if path.is_relative_to(folder) and path.is_file())]))
    homes = [home for home in (base, *base.parents) if home.is_relative_to(folder)]
    found = Counter({home: sum((home / name.lstrip("/")).exists() for name in names if name.strip("/") and name.startswith("/")) for home in homes})
    best = max(homes, key=lambda home: (found[home], len(home.parts)))
    return "" if best == folder else best.relative_to(folder).as_posix()


def kept(folder: Path, changed: Iterable[str]) -> list[str]:
    """The pages that Git keeps in a folder and those it lost since, the ones that changed first and then the ones nearest to the top."""
    changed = {name for name in changed if name.lower().endswith((".html", ".htm"))}
    names = {name for name in (provenance.git(folder, "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", "*.html", "*.htm") or "").split("\0") if name}

    def page(name: str) -> bool:
        if not ASIDE.isdisjoint(part.lower() for part in PurePosixPath(name).parts[:-1]):
            return False
        try:
            text = (folder / name).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return name in changed
        return bool(PAGE.search(text)) and not TEMPLATE.search(text)

    return sorted(filter(page, names | changed), key=lambda name: (name not in changed, name.count("/"), not name.endswith("index.html"), name))


def _linked(url: str, browser: _browser.Browser) -> list[str]:
    try:
        with _look.shown(browser, url, _look.VIEWS[-1], {}, settle=False) as page:
            return page.evaluate(LINKS)
    except _browser.BrowserError:  # The comparison itself says what is wrong with it.
        return []


def linked(share: Callable[..., list[Any]], sites: Iterable[str]) -> tuple[list[str], int]:
    """The pages a visitor reaches from the start page of either version, the nearest first, and how many more there are."""
    sites, found, more, near = list(sites), ["/"], set(), Counter()
    level = found
    while level:
        links = share([partial(_linked, f"{site}{path}") for path in level for site in sites])
        level = []
        for path in dict.fromkeys(link for links_there in links for link in links_there):
            folder = path.split("?")[0] if "?" in path else path.rstrip("/").rpartition("/")[0]
            if path in found or path.rstrip("/") in found or f"{path}/" in found or path in more:
                continue
            if len(found) >= MOST or folder and near[folder] >= ALIKE:
                more.add(path)
                continue
            near[folder] += 1
            found.append(path)
            level.append(path)
    return found, len(more)
