"""Which lines that two sections added at one place go there together, without anybody who looks at them."""

from __future__ import annotations

import ast
import json
import random
import tomllib

import pytest

from attestation_support import forge as load
from forge_test_helpers import ROOT
from runtime_support import runtime_scope


@pytest.fixture(scope="module")
def runtime():
    with runtime_scope():
        yield load()


def joined(runtime, name: str, before: str, one: str, two: str, after: str, quote: str = '"') -> list[bool]:
    """Whether a merge gives the file both sides, when it takes in the second one and when it takes in the first. `'` stands for a double quote."""
    env, base, sides = runtime.parallel_worktree.environment(), (before + after).replace("'", quote).encode(), []
    for first, then in ((one, two), (two, one)):
        ours, theirs, both = ((before + text + after).replace("'", quote).encode() for text in (first, then, first + then))
        made = runtime.parallel_join._both(base, ours, theirs, env, name)
        assert made in (None, both)
        sides.append(made == both)
    return sides


def stand(runtime, name: str, before: str, one: str, two: str, after: str) -> list[bool]:
    """What the rule says to a clash as it is here, without a merge that shows it a few lines further down. `´` stands for a single quote."""
    before, one, two, after = (text.replace("'", '"').replace("´", "'").encode() for text in (before, one, two, after))
    return [runtime.parallel_entries.together(before, *sides, after, name) for sides in ((one, two), (two, one))]


CLASS, VIEW = "class A:\n    def a(self):\n        x()\n", "def a():\n    x()\n\n\n"


@pytest.mark.parametrize(("name", "before", "one", "two", "after"), (
    # Imports
    ("a.py", "import a\n", "import b\n", "from c import d as e, f\n", "\n\nx = 1\n"),
    ("a.py", "'''Says what it is for.'''\n", "import b\n", "import c\n", "import d\n"),
    ("a.ts", "import a from 'a';\n", "import b, { c as d } from 'b';\n", "import type { c } from 'c';\n", "\na();\n"),
    ("index.ts", "export * from './a';\n", "export * from './b';\n", "export { c } from './c';\n", ""),
    ("a.rs", "#![allow(dead_code)]\nuse a::A;\n", "use b::{self, B};\n", "pub(crate) use c::C;\n", "\nfn a() {}\n"),
    ("lib.rs", "pub mod a;\n", "pub mod b;\n", "#[cfg(test)]\nmod c;\n", ""),
    # Names in a list of imports or exports
    ("a.py", "from a import (\n    a,\n", "    b,\n", "    c as d,\n", ")\n"),
    ("a.py", "__all__ = [\n    'a',\n", "    'b',\n", "    'c',\n", "]\n"),
    ("a.ts", "import {\n\ta,\n", "    b,\n", "    type c,\n", "} from 'a';\n"),
    ("a.rs", "use a::{\n", "    b,\n", "    c::d,\n", "};\n"),
    # Keys with what they stand for
    ("a.py", "NAMES = {\n    'a': 1,\n", "    'b': [\n        x,\n    ],\n", "    'c': y,  # and why\n", "}\n"),
    ("a.json", "{\n  'a': '^1',\n", "  'b': 'utf-8',\n", "  'c:d': 'utf-8',\n", "  'd': '^1'\n}\n"),
    ("tsconfig.json", "{\n  // the ' in it\n  'a': 'x',\n", "  'b': true,\n", "  'c': false,\n", "  'd': 'w'\n}\n"),
    ("a.toml", "[a]\nx = 'p'\n", "y = 'q'\n", "z = 'r'\n", ""),
    # Whole functions, classes, tests and constants
    ("a.py", "def a():\n    x()\n", "\n\ndef b():\n    return y(2), w\n", "\n\nasync def b_c():\n    z(2)\n", ""),
    ("a.py", CLASS, "\n    def b(self):\n        y()\n", "\n    @property\n    def c(self):\n        z()\n", ""),
    ("a.py", VIEW, "@pytest.mark.parametrize('b', [\n    1,\n])\ndef test_b(b):\n    y()\n\n\n", "# and why\ndef test_c():\n    z()\n\n\n", "def z():\n    w()\n"),
    ("a.py", "A = 'a'\n", "B = f('b')\n", "C: str = f('c')\n", ""),
    ("a.js", "a();\n", "\nfunction b() {\n  x();\n}\n", "\nexport const c = () => {\n  y();\n};\n", ""),
    ("a.test.ts", "describe('a', () => {\n", "  it('does b', () => {\n    b();\n  });\n", "  it('does c', () => {\n    c();\n  });\n", "});\n"),
    ("a.rs", "mod tests {\n", "    #[test]\n    fn b() {\n        y();\n    }\n\n", "    #[test]\n    fn c() {\n        z();\n    }\n\n", "    #[test]\n    fn z() {}\n}\n"),
    ("a.rs", "fn a() {}\n", "\nimpl A for B {\n    fn b() {}\n}\n", "\nimpl A for C {\n    fn b() {}\n}\n", ""),
    ("a.rs", "const A: &str = 'a';\n", "const B: &str = 'b';\n", "pub static C: &str = 'c';\n", ""),
    ("a.ts", "a();\n", "export const b: Map<string, X> = new Map();\n", "export const c = <T, U>(d: T, e: U) => [d, e];\n", ""),
    # Texts
    ("a.md", "---\ntitle: a\n---\n\n- a\n", "- b\n", "- c\n  goes on\n", "\nThe end.\n"),
    ("a.md", "## A\n\n", "- b\n", "- c\n", "- d\n"),
    ("a.md", "- a\n", "- b\n", "- c\n", "- d\n"),
    ("a.md", "| a | b |\n| - | - |\n", "| c | d |\n", "| e | |\n", ""),
))
def test_whole_entries_whose_order_says_nothing_stand_side_by_side(runtime, name, before, one, two, after):
    assert joined(runtime, name, before, one, two, after) == [True, True]


@pytest.mark.parametrize(("name", "before", "one", "two", "after"), (
    # Statements, of which nobody can say here whether they get on
    ("a.py", "def a():\n    x = 1\n", "    y = 2\n", "    z = 3\n", "    return x\n"),
    ("a.py", "def a():\n    import a\n", "    import b\n", "    import c\n", "    b()\n"),
    ("a.py", "if a:\n    x()\n", "if b:\n    y()\n", "if c:\n    z()\n", ""),
    ("a.js", "a();\n", "b();\n", "c();\n", ""),
    ("a.js", "a();\n", "\nfunction b() {\n}\nend = 5;\n", "\nfunction c() {\n}\n", ""),
    ("a.js", "a();\n", "const b = x(); b();\n", "const c = y;\n", ""),
    ("a.js", "a();\n", "const b = x,\n  c = y;\n", "const c = z;\n", ""),
    ("a.py", "import a\n", "import b; b.start()\n", "import c\n", ""),
    ("a.py", "A = a\n", "B = b; b.start()\n", "C = c\n", ""),
    ("a.js", "function a() {\n  x();\n", "  function b() {\n    y();\n  }\n", "  function c() {\n    z();\n  }\n", "}\n"),
    # What counts at its place: the first or the last one that fits, all that it goes through, or the next of a row
    ("a.js", "app.use('/a', a);\n", "app.use(errors);\n", "app.use('/b', b);\n", ""),
    ("a.js", "app\n  .use('/a', a)\n", "  .use('/b', b)\n", "  .use('/c', c)\n", "  .listen();\n"),
    ("a.py", "app.add_middleware(A)\n", "app.add_middleware(B)\n", "app.add_middleware(C)\n", ""),
    ("a.py", "p.add_argument('a')\n", "p.add_argument('b')\n", "p.add_argument('c')\n", ""),
    ("a.py", "PLUGINS = [\n    'a',\n", "    'b',\n", "    'c',\n", "]\n"),
    ("a.py", "STEPS = {\n    'a': a,\n", "    'b': b,\n", "    'c': c,\n", "}\n"),
    ("a.json", "{\n'steps': {\n'a': 'w',\n", "'b': 'x',\n", "'c': 'y',\n", "'d': 'z'\n}\n}\n"),
    ("a.py", "SHOWN = {\n    str: a,\n", "    int: b,\n", "    bool: c,\n", "}\n"),
    ("a.json", "{\n  'limits': {\n    '90': 'a',\n", "    '80': 'b',\n", "    '70': 'c',\n", "    '0': 'd'\n  }\n}\n"),
    ("a.toml", "[redirects]\na = 'b'\n", "'/*' = 'c'\n", "'/d' = 'd'\n", ""),
    ("a.py", "urls = [\n    path('a/', a),\n", "    re_path(r'^(?P<b>[a-z]+)/$', b),\n", "    re_path(r'^c/$', c),\n", "]\n"),
    ("a.py", VIEW, "@app.get('/{b}')\ndef b():\n    y()\n\n\n", "@app.get('/c')\ndef c():\n    z()\n\n\n", ""),
    ("a.ts", "a();\n\n", "@Module('b')\nclass B {\n}\n\n", "@Module('c')\nclass C {\n}\n\n", ""),
    ("a.ts", "class A {\n  @Get('a')\n  a() {\n  }\n", "\n  @Get(':b')\n  b() {\n  }\n", "\n  @Get('c')\n  c() {\n  }\n", "}\n"),
    ("a.py", "class A(Enum):\n    A = auto()\n", "    B = auto()\n", "    C = auto()\n", ""),
    ("a.py", "class A(NamedTuple):\n    a: int\n", "    b: int\n", "    c: int\n", ""),
    ("a.py", "f(\n    a,\n", "    b,\n", "    c,\n", ")\n"),
    ("a.py", "def f(\n    a: int,\n", "    b: int,\n", "    c: int,\n", "):\n    x()\n"),
    ("a.tsx", "<main>\n  <Hero />\n", "  <Footer />\n", "  <Pricing />\n", "</main>\n"),
    ("a.tsx", "<Switch>\n  <Route path='a' component={A} />\n", "  <Route component={Lost} />\n", "  <Route path='c' component={C} />\n", "</Switch>\n"),
    ("a.js", "switch (x) {\n  case a:\n    return x;\n", "  case b:\n    return y;\n", "  case c:\n    return z;\n", "}\n"),
    ("a.js", "const x = {\n  'a': 1,\n", "  'border-top': b,\n", "  'border-color': c,\n", "};\n"),
    ("a.ts", "export enum A {\n  A,\n", "  B,\n", "  C,\n", "}\n"),
    ("a.rs", "enum A {\n    A,\n", "    B,\n", "    C,\n", "}\n"),
    ("a.rs", "struct A {\n    a: u8,\n", "    b: u8,\n", "    c: u8,\n", "}\n"),
    ("a.rs", "let x = A {\n    a: r.u8()?,\n", "    b: r.u8()?,\n", "    c: r.u8()?,\n", "};\n"),
    ("a.rs", "match x {\n    X::A => a(),\n", "    _ => b(),\n", "    X::C => c(),\n", "}\n"),
    ("a.rs", "mod a;\n", "#[macro_use]\nmod b;\n", "mod c;\n", ""),
    ("a.py", "x = {\n    'a': a,\n", "    'b': (y := b),\n", "    'c': y,\n", "}\n"),
    ("a.py", "x = {\n    'a': f.read(1),\n", "    'b': f.read(2),\n", "    'c': f.read(3),\n", "}\n"),
    ("a.py", "x = {\n    'a': a,\n", "    '/b/{c}': b,\n", "    '/b/d': d,\n", "}\n"),
    ("a.json", "{\n", "  '/b/:c': 'b',\n", "  '/b/d': 'd',\n", "  'z': 'z'\n}\n"),
    ("a.json", "{\n  'names': {\n", "    'react': 'b',\n", "    'preact': 'c',\n", "    'z': 'z'\n  }\n}\n"),
    ("a.json", "{\n  'steps': {\n", "    'b': 'b',\n", "    'c': 'c',\n", "    'd': 'd'\n  }\n}\n"),
    ("package.json", "{\n  'exports': {\n    '.': {\n", "      'svelte': './b.js',\n", "      'import': './c.js',\n", "      'default': './d.js'\n    }\n  }\n}\n"),
    ("a.py", "", "from __future__ import annotations\n", "import c\n", "import d\n"),
    ("a.py", "import a\n", "from b import *\n", "import c\n", ""),
    ("a.js", "import 'a.css';\n", "import 'b.css';\n", "import 'c.css';\n", ""),
    ("a.toml", "[[a]]\nx = 'p'\n", "\n[[a]]\nx = 'q'\n", "\n[a.b]\ny = 'r'\n", ""),
    ("a.md", "1. a\n", "2. b\n", "3. c\n", ""),
    ("a.md", "---\npages:\n  - a\n", "  - b\n", "  - c\n", "  - d\n---\n"),
    # Inside a string, a comment or an example, where everything looks like something else, or with quotes and brackets that nobody reads here
    ("a.py", "x = '''\nimport a\n", "import b\n", "import c\n", "'''\n"),
    ("a.py", "x = {\n    'a': 'hello \\\n", "'b': one, \\\n", "'c': two, \\\n", "world',\n}\n"),
    ("a.js", "const x = `\nimport a from 'a';\n", "import b from 'b';\n", "import c from 'c';\n", "`;\n"),
    ("a.js", "/*\nimport a from 'a';\n", "import b from 'b';\n", "import c from 'c';\n", "*/\n"),
    ("a.tsx", "a();\n", "const b = <p>:(</p>;\n", "const c = d;\n", ""),
    ("a.rs", "const A: &str = a;\n", "const B: &str = r'D:\\';\n", "const C: &str = c;\n", ""),
    ("a.rs", "let x = r#'\nuse a::A;\n", "use b::B;\n", "use c::C;\n", "'#;\n"),
    ("a.md", "```\n- a\n", "- b\n", "- c\n", "- d\n```\n"),
    ("a.md", "~~~\n- a\n", "- b\n", "- c\n", "- d\n~~~\n"),
    ("a.md", "- a\n\n  ```\n  - b\n", "  - c\n", "  - d\n", "  - e\n  ```\n"),
    # What one side says speaks of the line that comes next, or that line is one of its own
    ("a.py", VIEW, "@login_required\n", "def b():\n    y()\n\n\n", "def z():\n    w()\n"),
    ("a.py", VIEW, "def c():\n    y()\n\n\n# z ends it.\n", "def b():\n    y()\n\n\n", "def z():\n    w()\n"),
    ("a.py", f"{VIEW}@app.get('/z')\n", "@staticmethod\ndef b():\n    y()\n\n\n", "@staticmethod\ndef c():\n    y()\n\n\n", "def z():\n    w()\n"),
    ("a.py", f"{VIEW}# z ends it.\n", "def b():\n    y()\n\n\n", "def c():\n    y()\n\n\n", "def z():\n    w()\n"),
    ("a.py", VIEW, "\n\ndef b():\n    y()\n", "\n\ndef c():\n    y()\n", "    # and more\n    z()\n"),
    ("a.test.ts", "", "import a from 'a';\n", "/** @jest-environment jsdom */\nimport b from 'b';\n", "import c from 'c';\n"),
    ("a.py", "x = {\n", "    'a': a,\n", "    # Those that ask for a name\n    'b': b,\n", "}\n"),
    ("a.rs", "#![allow(dead_code)]\n", "mod a;\n", "//! What it is for\nmod b;\n", "mod c;\n"),
    ("a.rs", "#![allow(dead_code)]\n", "mod a;\n", "/*! What it is for */\nmod b;\n", "mod c;\n"),
    ("a.rs", "fn a() {}\n\n", "#[cfg(test)]\n", "fn b() {}\n\n", "fn z() {}\n"),
    ("a.rs", "fn a() {}\n\n#[cfg(\n    test\n)]\n", "fn b() {}\n\n", "fn c() {}\n\n", "fn z() {}\n"),
    ("a.py", "NAMES = {\n    'a': a,\n", "    'b': b,\n    # The last one ends it.\n", "    'c': c,\n", "    'z': z,\n}\n"),
    ("a.rs", "fn a() {}\n\n", "fn b<F>(f: F, x: [u8; 2])\n", "fn c() {}\n\n", "where\n    F: Fn(),\n{\n}\n"),
    ("a.ts", "a();\n\n", "function b(x: string): { c: d }\n", "function c() {\n  z();\n}\n", "function b(x: any) {\n}\n"),
    ("a.js", "const a = 1;\n", "const b = x\n", "const c = y\n", "  .z();\n"),
    ("a.js", "const a = 1;\n", "const b = x\n", "const c = y\n", "(z || w)();\n"),
    ("a.js", "const a =\n", "const b = x;\n", "const c = y;\n", "1;\n"),
    ("a.toml", "[a]\nx = 'p'\n", "\n[b]\n", "\n[c]\n", "y = 'q'\n"),
    ("a.md", "- a\n", "- b\n", "- c\n", "and more of it.\n"),
    ("a.md", "- a\n", "- b\n", "- c\n", "\n  and more of it.\n"),
    ("a.md", "How to go on:\n", "- a\n", "- b\n", "- c\n"),
    ("a.md", "How to go on:\n\n", "- a\n", "- b\n", "\nThe end.\n"),
    ("a.md", "| a | b |\n", "| - | - |\n", "| c | d |\n", ""),
    ("a.md", "| a | b |\n", "| c | d |\n", "| e | f |\n", "| :-: | - |\n"),
    ("a.md", "The end.\n\n", "| c | d |\n", "| e | f |\n", ""),
    # No whole entry, or two of different kinds
    ("a.json", "{\n", "  'b': ['x', 'y']\n", "  'c': ['z', 'w']\n", "}\n"),
    ("a.json", "{\n  'a': 'x',\n", "  'b': 'y',\n", "    'c': 'z',\n", "  'd': 'w'\n}\n"),
    ("a.json", "{\n  'a': 'x'\n", "  ,'b': 'y',\n", "  'c': 'z',\n", "  'd': 'w'\n}\n"),
    ("a.py", "def a():\n    x()\n", "\n\ndef b():\n    y()\n", "    z()\n", ""),
    ("a.py", "class A:\n    a = 1\n", "    B = 2\n\n\ndef b():\n    y()\n", "\n\ndef c():\n    z()\n", ""),
    ("a.py", "A = {\n    'a': 1,\n", "    'b': f(\n", "    'c': 2,\n", "    3),\n}\n"),
    ("a.js", "const a = 1;\n", "const b =\n  1 +\n", "const c = 2;\n", "3;\n"),
    ("a.js", "try {\n  a();\n", "} catch (b) {\n  x();\n", "  c();\n", "}\n"),
    ("a.ts", "a();\n\n", "function b(x: string): void;\n", "function c() {\n  z();\n}\n", "function b(x: any) {\n}\n"),
    ("a.py", "import a\n", "import b\n", "\n\ndef c():\n    z()\n", ""),
    ("a.toml", "[a]\nx = 'p'\n", "\n[a.b]\ny = 'q'\n", "\n[a]\nb.z = 'r'\n", ""),
    ("a.md", "- a\n", "\n## B\n\n- b\n", "- c\n", ""),
    ("a.md", "- a\n", "- b\n\n", "- c\n", "- d\n"),
    ("a.md", "| a | b |\n| - | - |\n", "| c | d |\n\n", "| e | f |\n", "The end.\n"),
    ("a.md", "Run every test once more\n", "with npm test and\n", "with make check and\n", "then push it.\n"),
    # One name twice, or two that may both be the next number
    ("a.py", "def a():\n    x()\n", "\n\ndef b():\n    y()\n", "\n\ndef b(x):\n    z()\n", ""),
    ("a.py", CLASS, "\n    def list(self):\n        y()\n", "\n    def b(self) -> list[str]:\n        z()\n", ""),
    ("a.py", CLASS, "\n    def property(self):\n        y()\n", "\n    @property\n    def b(self):\n        z()\n", ""),
    ("a.py", "A = 'a'\n", "A = A + 'b'\n", "B = A + 'c'\n", ""),
    ("a.py", "A = 'a'\n", "A = 'b'\n", "B = f'{A}/c'\n", ""),
    ("a.js", "a();\n", "const b = [...c];\n", "const c = d;\n", ""),
    ("a.js", "a();\n", "const $b = c;\n", "const d = $b;\n", ""),
    ("a.py", "import a\n", "from b import x\n", "from c import x\n", ""),
    ("a.py", "import a\n", "from b import x\n", "import x.c\n", ""),
    ("__init__.py", "from .a import a\n", "from .b import c\n", "from .c import d\n", ""),
    ("a.py", "import a\n", "from b import (x)\n", "from c import y as x\n", ""),
    ("a.py", "from a import (\n    a,\n", "    b as c,\n", "    c,\n", ")\n"),
    ("a.ts", "import a from 'a';\n", "import $b from 'b';\n", "import { c as $b } from 'c';\n", ""),
    ("a.rs", "use a::A;\n", "use b::c::{B, self};\n", "use d::c;\n", ""),
    ("a.rs", "mod m0001_a;\n", "mod m0002_b;\n", "mod m0002_c;\n", ""),
    ("a.rs", "fn a() {}\n", "\nimpl A {\n    fn b() {}\n}\n", "\nimpl A {\n    fn c() {}\n}\n", ""),
    ("a.js", "a();\n", "\nexport default function b() {\n  x();\n}\n", "\nexport default function c() {\n  y();\n}\n", ""),
    ("a.js", "a();\n", "\nexport default class B {\n}\n", "\nexport default class C {\n}\n", ""),
    ("a.test.ts", "describe('a', () => {\n", "  it('does b', () => {\n    b();\n  });\n", "  it('does b', async () => {\n    c();\n  });\n", "});\n"),
    ("a.json", "{\n", "  'Sign in': 'a',\n", "  'Sign in': 'b',\n", "  'z': 'z'\n}\n"),
    ("a.json", "{\n  'a': 'a',\n", "  // c\n    'b': 'b',\n", "  'b': 'c',\n", "  'z': 'z'\n}\n"),
    ("a.toml", "[a]\n", "b = 'x'\n", "b.c = 'y'\n", ""),
    ("a.md", "| a | b |\n| - | - |\n", "| c | d |\n", "| c | e |\n", ""),
    ("a.md", "- ADR-1: a\n", "- ADR-2: b\n", "- ADR-2: c\n", ""),
    ("a.md", "- M4.2. a\n", "- M4.3. b\n", "- M4.3. c\n", ""),
    ("a.md", "| a | b |\n| - | - |\n", "| c | v2 |\n", "| d | v2 |\n", ""),
    ("a.py", "A = 0x1E\n", "B = 0x1F\n", "C = 0x1F\n", ""),
    ("a.py", "A = {\n    'a': 1,\n", "    'b': [\n        'm0002_b',\n    ],\n", "    'c': [\n        'm0002_c',\n    ],\n", "}\n"),
    ("a.py", "class A(E):\n    code = 1001\n", "\n\nclass B(E):\n    code = 1002\n", "\n\nclass C(E):\n    code = 1002\n", ""),
    ("a.py", "def migrate_1_a():\n    x()\n", "\n\ndef migrate_2_b():\n    y()\n", "\n\ndef migrate_2_c():\n    z()\n", ""),
    ("a.toml", "[a]\nport = 81\n", "\n[b]\nport = 82\n", "\n[c]\nport = 82\n", ""),
    # Lines that are too long to read, and kinds of files that nobody reads here
    ("a.json", "{\n  'a': 'x',\n", f"  'b': '{'y' * 2000}',\n", "  'c': 'z',\n", "  'd': 'w'\n}\n"),
    (".env", "A=x\n", "B=y\n", "C=z\n", ""),
    (".gitignore", "dist/\n", "*.log\n", "!keep.log\n", ""),
    ("CMakeLists.txt", "target_sources(a PRIVATE\n  a\n", "  b\n", "  PUBLIC\n  c\n", ")\n"),
    ("Makefile", "test:\n\tpytest\n", "\nlint:\n\truff check\n", "\ntypes:\n\tty check\n", ""),
    ("a.c", "#include 'a.h'\n", "#include 'b.h'\n", "#include 'c.h'\n", "\nint x;\n"),
    ("a.css", ".a {\n  color: red;\n", "  margin: auto;\n", "  margin-top: 1px;\n", "}\n"),
    ("a.go", "var x = A{\n\ta: a,\n", "\tb: b,\n", "\tc: c,\n", "}\n"),
    ("a.java", "class A {\n  void a() {\n  }\n", "\n  @Order(2)\n  void b() {\n  }\n", "\n  @Order(2)\n  void c() {\n  }\n", "}\n"),
    ("a.php", "<?php\nuse A;\n", "use B;\n", "use C;\n", ""),
    ("a.sql", "INSERT a;\n", "INSERT b;\n", "INSERT c;\n", ""),
    ("a.rb", "A = {\n  'a': a,\n", "  'b': b,\n", "  'c': c,\n", "}\n"),
    ("a.svelte", "<script>\nimport a from 'a';\n", "import b from 'b';\n", "import c from 'c';\n", "\na();\n</script>\n"),
    ("a.vue", "<script>\nimport a from 'a';\n", "import b from 'b';\n", "import c from 'c';\n", "\na();\n</script>\n"),
    ("a.yml", "steps:\n  - run: a\n", "  - run: b\n", "  - run: c\n", ""),
))
def test_everything_else_goes_to_somebody_who_looks(runtime, name, before, one, two, after):
    """Else the lines of one side count where nobody wanted them, or get into the block, the string or the table that the other one began, and nobody hears of it."""
    assert joined(runtime, name, before, one, two, after) == [False, False]


@pytest.mark.parametrize(("name", "before", "one", "two", "after"), (
    ("a.js", "x = '\"';\n", "import b from 'b';\n", "import c from 'c';\n", ""),
    ("a.rs", "use a::A;\n", "const B: char = '\"';\n", "const C: char = '\\'';\n", ""),
    ("a.rs", "fn a() {}\n", "\nfn b<'a>(x: &'a str) {}\n", "\nfn c<'a>(x: &'a str) {}\n", ""),
))
def test_a_single_quote_is_read_as_the_language_reads_it(runtime, name, before, one, two, after):
    assert joined(runtime, name, before, one, two, after, quote="'") == [True, True]


@pytest.mark.parametrize(("name", "before", "beside", "after", "texts"), (
    ("a.py", "import a\n", "import y.z\n", "", ("import b.c\n", "import y.b\n", "import b as c, d\n", "from .b import c\n", "from b.c import (\n    d,\n    e as f,\n)\n")),
    ("a.py", CLASS, "\n    def z(self):\n        x()\n", "", [f"\n    @{mark}\n    def b(self):\n        y()\n" for mark in (
        "abstractmethod", "classmethod", "contextmanager", "dataclass(frozen=True)", "property", "staticmethod", "NEEDS_2_X", "pytest.fixture", "pytest.fixture(scope='b')",
        "pytest.mark.asyncio", "pytest.mark.skip", "pytest.mark.skipif(b, reason='c')", 'pytest.mark.usefixtures("b")', "pytest.mark.xfail(strict=True)")]),
    ("a.py", CLASS, "\n    def z(self):\n        x()\n", "", (
        "\n    def b(self):  # not as z\n        self.z.yz()\n", "\n    def b(self):\n        '''Says\nmore of it.'''\n        y()\n")),
    ("a.py", "a()\n", "\nZ = 'z'\n", "", ("\nB_2X = 'b'\n", "\nB: dict[str, str] = {\n    'b': 'c',\n}\n", "\nB = [\n    b,\n]\n", "\nB = C == D\n", "\n\nclass B(A):\n    b = 1\n")),
    ("a.py", "a()\n", "\n\ndef z():\n    x()\n", "\n\n@a\ndef c():\n    x()\n", ("\n\ndef b():\n    y()\n",)),
    ("a.py", "__all__: tuple[str, ...] = (\n    'a',\n", "    'z',\n", ")\n", ("    'b',\n",)),
    ("a.py", "__all__ += [\n    'a',\n", "    'z',\n", "]\n", ("    'b',\n",)),
    ("a.py", "from .a.b import (\n    a,\n", "    z,\n", ")\n", ("    b,\n", "    b as c,\n")),
    ("a.ts", "import a from 'a';\n", "import z from 'z';\n", "", ("import * as b from 'b'\n", "import { $z, c as d } from 'b';\n", "import type { B } from 'b';\n", "export * from 'b';\n",
        "export * as $b from 'b';\n", "export type { B } from 'b';\n", "export { $b, c as d } from 'b'\n")),
    ("a.ts", "a();\n", "\nconst z = x;\n", "", ("\nclass $B {\n}\n", "\nexport abstract class B<T> extends C {\n}\n", "\ndeclare enum B {\n  C,\n}\n", "\nconst enum B {\n  C,\n}\n",
        "\ninterface B {\n  c: d;\n}\n", "\nexport type B = C & D;\n", "\nexport async function $b() {\n}\n", "\nfunction* b(): C {\n}\n", "\nconst $b = c.$z\n", "\nexport const b: C<D, E> = [\n  d,\n];\n",
        "\nconst b = c => d;\n", "\nconst b = c == d;\n", "\ndescribe('b', () => {\n  c();\n});\n", "\ntest.only('b', () => {\n  c();\n});\n")),
    ("a.js", "a();\n", "const z = x;\n", "$();\n", ("const b = c$\n",)),
    *(("a.ts", f"{line}\n  a,\n", "  z,\n", "} from 'a';\n", ("  $b,\n", "  b as c,\n")) for line in ("import {", "import a, {", "import type {", "export {", "export type {")),
    ("a.rs", "use a::A;\n", "use z::{Y, Z};\n", "", ("use z::{B, C as D};\n", "mod b;\n", "pub(in a::b) mod b;\n", "pub use b::*;\n")),
    ("a.rs", "unsafe impl A for B {\n    fn a() {}\n", "\n    fn z() {}\n", "}\n", [f"\n    #[{mark}]\n    fn b() {{\n    }}\n" for mark in (
        "allow(b)", "cfg(b)", "doc = 'b'", "ignore", "inline", "must_use", "should_panic", "test", "tokio::test")]),
    ("a.rs", "fn a() {}\n", "\nfn z() {}\n", "", ("\n#[derive(B)]\npub struct B(u8);\n", "\nenum B {\n    C,\n}\n", "\nmod b {\n}\n", "\ntrait B {\n}\n", "\npub type B = C;\n", "\npub(crate) const unsafe fn b() {\n}\n",
        "\nextern 'C' fn b() {\n}\n", "\nunsafe impl B {\n}\n", "\nconst B: C = d;\n")),
    ("a.toml", "[a]\n  a = 'a'\n", "  z = 'z'\n", "", ("  b-c = 'b'\n", "  b . c.d-e = 'b'  # and why\n")),
    ("a.toml", "[a]\na = 'a'\n", "z = 'z'\n", "\n[b]\n", ("b = [\n  'b',\n]\n",)),
    ("a.json", "{\n  'a': 'a',\n", "  'z': '^1.20 120x 7s md5',\n", "  'c': 'c'\n}\n", (
        "  '@b/c-d': '^1.20 121x 7s md5',\n", "  'b c': 'b',\n", "  'b.c:d': 'b',\n", "  // and why\n  'b': {\n    'z': [1, 2],\n    'c': 3\n  },\n", "  'b': { 'c': { 'd': 'e' }, 'f': 'g' },\n")),
    ("a.py", "x = {\n# and why\n    'a': a,\n", "    'z': z,\n", "}\n", ("    'b': z,\n",)),
    ("a.MD", "* a\n", "* z on docs7.io in 5s\n", "", ("* b on docs7.io in 5s\n", "+ b\n", "- [ ] b\n  - c\n", "* say 'b\n")),
    ("a.mdx", "- a\n", "- z\n", "", ("- b\n",)),
))
def test_each_of_these_is_one_whole_entry(runtime, name, before, beside, after, texts):
    assert [text for text in texts if stand(runtime, name, before, text, beside, after) != [True, True]] == []


@pytest.mark.parametrize(("name", "before", "beside", "after", "texts"), (
    ("a.json", "{\n  'a': 'a',\n", "  'y': 'y',\n", "  'z': 'z'\n}\n", [f"  '{key}': 'b',\n" for key in ("b*", "b?", "^b", "b$", "b|c", "b+", "(b)", "{b}", "[b]", "<b>", "\\\\b", "b,c", "/b/:c", "90")]),
    ("a.py", "x = {\n    'a': a,\n", "    'z': z,\n", "}\n", [f"    'b': {value},\n" for value in ("b()", "await b", "(yield)", "(c := b)", "80", "-1.5", ".5", "1_000", "b, 'c': c")]),
    *(("a.json", f"{{\n  '{key}': {{\n    'a': 'a',\n", "    'y': 'y',\n", "    'z': 'z'\n  }\n}\n", ("    'b': 'b',\n",)) for key in (
        "exports", "imports", "middleware", "middlewares", "migrations", "phases", "pipeline", "pipelines", "plugins", "repositories", "stages", "steps", "orderedBy")),
    ("a.py", "a()\n", "Z = z\n", "", ("B = C = b\n", "B = a.c = b\n", "B = [c := b]\n")),
    ("a.py", "from a import (\n    a,\n", "    y, z\n", ")\n", ("    b, c\n",)),
    ("a.py", "__all__ = [*x(\n    'a',\n", "    'z',\n", ")]\n", ("    'b',\n",)),
    ("a.js", "a();\n", "const z = x;\n", "", ("const b = a.$c = b;\n", "const b = c, d = e;\n", "const b = <p>'</p>;\n", "const b = <p>`</p>;\n", "const b = <p>it´ </p>;\n")),
    ("a.ts", "a();\n", "const z = x;\n", "", ("function b(): { c: d }\n", "function b(): C | { d: e }\n", "function b(): C & { d: e }\n")),
    ("a.py", CLASS, "\n    def z(self):\n        x()\n", "", [f"\n    @{mark}\n    def b(self):\n        y()\n" for mark in ("b", "a.property", "propertyless", "pytest.mark.b", "pytest.fixture.b")]),
    ("a.rs", "mod a;\n", "mod z;\n", "", ("#[cfg(b)] c!();\nmod b;\n", "#[path = 'z.rs']\nmod b;\n")),
    ("a.md", "- a\n", "- a\n", "- a", ("- a\n",)),
    ("a.md", "* a\n", "* z\n", "", ("* * *\n",)),
    ("a.py", "x = OrderedDict({\n    'a': a,\n", "    'z': z,\n", "})\n", ("    'b': b,\n",)),
    ("a.json", "{\n  'exports':\n  {\n    'a': 'a',\n", "    'y': 'y',\n", "    'z': 'z'\n  }\n}\n", ("    'b': 'b',\n",)),
    ("a.toml", "[a]\na = {\n  a = 'a',\n", "  z = 'z'\n", "}\n", ("  b = 'b'\n",)),
))
def test_none_of_these_stands_beside_another_one(runtime, name, before, beside, after, texts):
    assert [text for text in texts if stand(runtime, name, before, text, beside, after) != [False, False]] == []


def free(node: ast.stmt, where: ast.AST) -> bool:
    """Whether the place of a statement says nothing."""
    if isinstance(where, ast.Module) and isinstance(node, (ast.Assign, ast.AnnAssign)):
        return ast.unparse(node.targets[0] if isinstance(node, ast.Assign) else node.target).isupper()
    return isinstance(node, (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))


class Sorted(ast.NodeTransformer):
    """A file with its imports, definitions, constants, keys and names in one order, and all else as it stands."""

    def generic_visit(self, node):
        super().generic_visit(node)
        if isinstance(node, (ast.Module, ast.ClassDef)):
            node.body = [item for item in node.body if not free(item, node)] + sorted((item for item in node.body if free(item, node)), key=ast.dump)
        elif isinstance(node, ast.ImportFrom):
            node.names.sort(key=ast.dump)
        elif isinstance(node, ast.Dict) and None not in node.keys:
            pairs = sorted(zip(node.keys, node.values, strict=True), key=lambda pair: ast.dump(pair[0]))
            node.keys, node.values = [key for key, _ in pairs], [value for _, value in pairs]
        return node


READS = {".py": lambda text: ast.dump(Sorted().visit(ast.parse(text))), ".json": json.loads, ".toml": tomllib.loads}


def test_the_languages_own_parser_reads_a_join_as_both_sides_together(runtime):
    """In files of this repository two neighbouring runs of lines change places, wherever the rule lets both stand there."""
    chance, found = random.Random(7), []
    for folder in ("scripts/forge/parallel", "scripts/forge/hooks", "tests", "."):
        names = sorted(path for path in (ROOT / folder).iterdir() if path.suffix in READS)
        for path in chance.sample(names, min(len(names), 6)):
            read, lines = READS[path.suffix], path.read_bytes().splitlines(keepends=True)
            whole = read(b"".join(lines).decode())
            for _ in range(60):
                start = chance.randrange(len(lines))
                middle, stop = start + chance.choice((1, 1, 1, 2, 3, 6)), start + chance.choice((2, 4, 7, 9))
                before, one, other, after = (b"".join(part) for part in (lines[:start], lines[start:middle], lines[middle:stop], lines[stop:]))
                if one and other and runtime.parallel_entries.together(before, other, one, after, path.name):
                    assert read((before + other + one + after).decode()) == whole, (path.name, one, other)
                    found.append(path.suffix)
    assert len(found) > 9, found
