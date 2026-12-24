"""Which lines that two sections added at one place go there together, without anybody who looks at them."""

from __future__ import annotations

import pytest

from attestation_support import forge as load
from runtime_support import runtime_scope


@pytest.fixture(scope="module")
def runtime():
    with runtime_scope():
        yield load()


def joined(runtime, name: str, before: str, one: str, two: str, after: str) -> list[bool]:
    """Whether a merge gives the file both sides, when it takes in the second one and when it takes in the first."""
    env, base, sides = runtime.parallel_worktree.environment(), (before + after).replace("'", '"').encode(), []
    for first, then in ((one, two), (two, one)):
        ours, theirs, both = ((before + text + after).replace("'", '"').encode() for text in (first, then, first + then))
        made = runtime.parallel_join._both(base, ours, theirs, env, name)
        assert made in (None, both)
        sides.append(made == both)
    return sides


WEB, CLASS, SWITCH = "app = Web()\n\napp.include_router(a)\n", "class A:\n    def a(self):\n        x()\n", "switch (x) {\n  case A:\n    a();\n    break;\n"
KEYS, STEPS, RULE = "services:\n  web:\n    image: web\n", "steps:\n  - run: a\n", ".a {\n  color: red;\n"


@pytest.mark.parametrize(("name", "before", "one", "two", "after"), (
    # Imports
    ("a.py", "import a\n", "import b\n", "from c import d\n", "\n\nx = 1\n"),
    ("a.ts", "import a from 'a';\n", "import b from 'b';\n", "import { c } from 'c';\n", "\na();\n"),
    ("index.ts", "export * from './a';\n", "export * from './b';\n", "export * from './c';\n", ""),
    ("a.go", "import (\n\t'a'\n", "\t'b'\n", "\t'c'\n", ")\n"),
    ("a.rs", "use a::A;\n", "use b::B;\n", "use c::C;\n", "\nfn a() {}\n"),
    ("lib.rs", "pub mod a;\n", "pub mod b;\n", "pub mod c;\n", ""),
    ("a.c", "#include 'a.h'\n", "#include 'b.h'\n", "#include 'c.h'\n", "\nint x;\n"),
    ("a.rb", "require 'a'\n", "require 'b'\n", "require 'c'\n", ""),
    # Entries of a list, each with its comma
    ("a.py", "NAMES = [\n    'a',\n", "    'b',\n", "    'c',\n", "]\n"),
    ("a.py", "NAMES = {\n    'a': 1,\n", "    'b': x,\n", "    'c': y,\n", "}\n"),
    ("a.py", "from a import (\n    a,\n", "    b,\n", "    c,\n", ")\n"),
    ("a.py", "setup(\n    name='a',\n", "    version='b',\n", "    license='c',\n", ")\n"),
    ("a.py", "urls = [\n    path('a/', a),\n", "    path('b/', b),\n", "    path('c/', c),\n", "]\n"),
    ("a.js", "const routes = {\n  a: 1,\n", "  b: {\n    x: y,\n  },\n", "  c() {\n    z();\n  },\n", "};\n"),
    ("a.rs", "enum A {\n    A,\n", "    B,\n", "    C(u8),\n", "}\n"),
    ("a.rs", "match x {\n    X::A => a(),\n", "    X::B => b(),\n", "    X::C => c(),\n", "    _ => d(),\n}\n"),
    ("a.java", "enum A {\n  A,\n", "  B,\n", "  C,\n", "}\n"),
    ("a.json", "{\n  'a': 'x',\n", "  'b': 'y',\n", "  'c': 'z',\n", "  'd': 'w'\n}\n"),
    ("a.toml", "names = [\n  'a',\n", "  'b',\n", "  'c',\n", "]\n"),
    # Registrations, below or above one of their kind
    ("a.py", WEB, "app.include_router(b)\n", "app.include_router(c)\n", ""),
    ("a.js", "app.use(a);\n", "app.use(b);\n", "app.use(c, { x: y });\n", "app.listen();\n"),
    ("a.js", "app\n  .use(a)\n", "  .use(b)\n", "  .use(c)\n", "  .listen();\n"),
    ("a.js", "router.get('/a', a);\n", "router.post('/b', b);\n", "router.get('/c/:id', (x) => {\n  c(x);\n});\n", ""),
    ("a.go", "\tmux.HandleFunc('/a', a)\n", "\tmux.HandleFunc('/b', b)\n", "\tmux.HandleFunc('/c', c)\n", ""),
    # Cases that never run into the next one
    ("a.js", SWITCH, "  case B:\n    b();\n    break;\n", "  case C:\n    return c();\n", "}\n"),
    ("a.go", "switch x {\ncase A:\n\ta()\n", "case B:\n\tb()\n", "case C:\n\tc()\n", "}\n"),
    ("a.py", "match x:\n    case 'a':\n        a()\n", "    case 'b':\n        b()\n", "    case 'c':\n        c()\n", ""),
    # Whole functions, classes, tests and constants
    ("a.py", "def a():\n    x()\n", "\n\ndef b():\n    y()\n", "\n\ndef c():\n    z()\n", ""),
    ("a.py", CLASS, "\n    def b(self):\n        y()\n", "\n    @cached\n    def c(self):\n        z()\n", ""),
    ("a.py", "A = 'a'\n", "B = 'b'\n", "C = 'c'\n", ""),
    ("a.js", "a();\n", "\nfunction b() {\n  x();\n}\n", "\nfunction c() {\n  y();\n}\n", ""),
    ("a.go", "func a() {\n}\n", "\nfunc (x *A) B() {\n}\n", "\nfunc (x *C) B() {\n}\n", ""),
    ("a.test.ts", "describe('a', () => {\n", "  it('does b', () => {\n    b();\n  });\n", "  it('does c', () => {\n    c();\n  });\n", "});\n"),
    ("a.java", "class A {\n  void a() {\n  }\n", "\n  @Test\n  void b() {\n  }\n", "\n  @Test\n  void c() {\n  }\n", "}\n"),
    ("a_spec.rb", "  it 'a' do\n    x\n  end\n", "\n  it 'b' do\n    y\n  end\n", "\n  it 'c' do\n    z\n  end\n", "end\n"),
    ("a.graphql", "type A {\n  a: Int\n}\n", "\ntype B {\n  b: Int\n}\n", "\ntype C {\n  c: Int\n}\n", ""),
    # Pages and styles
    ("a.tsx", "<Routes>\n  <Route path='a' element={<A />} />\n", "  <Route path='b' element={<B />} />\n", "  <Route path='c' element={<C />} />\n", "</Routes>\n"),
    ("a.html", "<ul>\n  <li>a</li>\n", "  <li>b <b>c</b></li>\n", "  <li>\n    d\n  </li>\n", "</ul>\n"),
    ("styles.xml", "<resources>\n", "  <style name='b'>\n    <item>x</item>\n  </style>\n", "  <style name='c'>\n    <item>y</item>\n  </style>\n", "</resources>\n"),
    ("a.css", RULE, "  margin: auto;\n", "  padding: 1px;\n", "}\n"),
    ("a.css", f"{RULE}}}\n", "\n.b {\n  color: red;\n}\n", "\n.c {\n  color: red;\n}\n", ""),
    # Settings
    ("a.yml", KEYS, "  db:\n    image: postgres\n", "  redis:\n    image: redis\n", ""),
    ("a.yml", KEYS, "  db:\n    image: postgres\n", "  redis:\n    image: redis\n", "volumes:\n  data:\n"),
    ("a.yml", STEPS, "  - run: b\n    if: x\n", "  - run: c\n", ""),
    ("a.toml", "[a]\nx = 'p'\n", "\n[b]\ny = 'q'\n", "\n[c]\nz = 'r'\n", ""),
    ("a.toml", "[a]\nx = 'p'\n", "y = 'q'\n", "z = 'r'\n", ""),
    (".env.example", "A=x\n", "B=y\n", "C=z\n", ""),
    # Texts
    ("a.md", "- a\n", "- b\n", "- c\n  goes on\n", "\nThe end.\n"),
    ("a.md", "## A\n\n", "- b\n", "- c\n", "- d\n"),
    ("a.md", "| a | b |\n| - | - |\n", "| c | d |\n", "| e | f |\n", ""),
    ("requirements.txt", "flask==2.0\n", "django>=5\n", "requests\n", ""),
    (".gitignore", "dist/\n", "logs/\n", "tmp/\n", ""),
))
def test_whole_entries_of_one_list_stand_side_by_side(runtime, name, before, one, two, after):
    assert joined(runtime, name, before, one, two, after) == [True, True]


VIEW, ROUTES, DOC = "def a():\n    x()\n\n\n", "app.get('/a', a);\n", "x = '''\na\n"


@pytest.mark.parametrize(("name", "before", "one", "two", "after"), (
    # Statements, of which nobody can say here whether they get on
    ("a.py", "def a():\n    x = 1\n", "    y = 2\n", "    z = 3\n", "    return x\n"),
    ("a.py", "def a():\n    x()\n", "    return b\n", "    log(c)\n", ""),
    ("a.js", "a();\n", "b();\n", "c();\n", ""),
    ("a.py", "if a:\n    x()\n", "if b:\n    y()\n", "if c:\n    z()\n", ""),
    ("a.go", "\tx := 1\n", "\ty := 2\n", "\tz := 3\n", "\treturn x\n"),
    ("a.js", "a();\n", "\nfunction b() {\n}\nend = 5;\n", "\nfunction c() {\n}\n", ""),
    ("a.py", "api.get('/a')\n", "api.delete('/b')\n", "api.delete('/c')\n", ""),
    ("a.js", "function f() {\n  return g(x,\n  true,  // a\n", "  null,  // b\n", "  null,  // c\n", "  y);\n}\n"),
    ("a.sh", "run a\n", "run b\n", "run c\n", ""),
    # Inside a string, a comment or an example, where everything looks like something else
    ("a.py", "x = 'hello \\\n", "one \\\n", "two \\\n", "world'\n"),
    ("a.c", "char *x = 'hello \\\n", "one, \\\n", "two, \\\n", "world';\n"),
    ("a.py", f"{DOC}import a\n", "import b\n", "import c\n", "'''\n"),
    ("a.py", 'def a():\n    """Reads the\n', "    first,\n", "    last,\n", '    files."""\n'),
    ("a.ts", "const page = `\n  <p>a</p>\n", "  <p>b</p>\n", "  <p>c</p>\n", "`;\n"),
    ("a.js", "/*\nimport a from 'a';\n", "import b from 'b';\n", "import c from 'c';\n", "*/\n"),
    ("a.rs", "let x = r#'\nuse a::A;\n", "use b::B;\n", "use c::C;\n", "'#;\n"),
    ("a.rb", "x = <<~TEXT\n  def a\n  end\n", "  def b\n  end\n", "  def c\n  end\n", "  TEXT\n"),
    ("a.html", "<script>\n  x = `\n    <li>a</li>\n", "    <li>b</li>\n", "    <li>c</li>\n", "  `;\n</script>\n"),
    ("a.html", "<!--\n  <li>a</li>\n", "  <li>b</li>\n", "  <li>c</li>\n", "-->\n"),
    ("a.yml", "text: |\n  a: x\n", "  b: y\n", "  c: z\n", "  d: w\n"),
    ("a.yml", "- text: 'a\n    b: x\n", "    c: y\n", "    d: z\n", "    e'\n"),
    ("a.md", "```\n- a\n", "- b\n", "- c\n", "```\n"),
    # What one side says speaks of the line that comes next, or that line is one of its own
    ("a.py", VIEW, "@login_required\n", "def b():\n    y()\n\n\n", "def z():\n    w()\n"),
    ("a.py", VIEW, "def c():\n    y()\n\n\n# z ends it.\n", "def b():\n    y()\n\n\n", "def z():\n    w()\n"),
    ("a.py", f"{VIEW}@login_required\n", "@one\n", "@two\n", "def z():\n    w()\n"),
    ("a.py", f"{VIEW}# z ends it.\n", "def b():\n    y()\n\n\n", "def c():\n    y()\n\n\n", "def z():\n    w()\n"),
    ("a.java", "class A {\n  void a() {\n  }\n\n", "  @Transactional(readOnly = true)\n", "  void b() {\n  }\n\n", "  void z() {\n  }\n}\n"),
    ("a.cs", "class A {\n  void A() {\n  }\n\n", "  [Authorize]\n", "  void B() {\n  }\n\n", "  void Z() {\n  }\n}\n"),
    ("a.rs", "fn a() {}\n\n", "#[cfg(test)]\n", "fn b() {}\n\n", "fn z() {}\n"),
    ("a.rb", "def a\nend\n\n", "private\n\n", "def b\nend\n\n", "def z\nend\n"),
    ("a.py", "NAMES = [\n    'a',\n", "    'b',\n    # The last one ends it.\n", "    'c',\n", "    'z',\n]\n"),
    ("a.c", "int a;\n", "#ifdef SSL\n", "#include 'b.h'\n", "int z;\n"),
    ("a.yml", "a: b\n", "# Billing reads this one.\n", "c: d\n", "e: f\n"),
    ("a.yml", "a:\n  b: x\n", "  c:\n", "  d:\n", "  - e\n"),
    ("a.yml", "a:\n", "  b:\n", "  c:\n", "    d: e\n"),
    ("a.md", "- a\n", "- b\n", "- c\n", "and more of it.\n"),
    ("a.md", "How to go on:\n", "1. a\n", "2. b\n", "3. c\n"),
    ("a.md", "| a | b |\n", "| - | - |\n", "| c | d |\n", ""),
    # No whole entry, or two of different kinds
    ("a.py", "NAMES = [\n    'a',\n", "    'b'\n", "    'c'\n", "]\n"),  # Which would be one string there.
    ("a.json", "{\n", "  'b': 'x'\n", "  'c': 'y'\n", "}\n"),
    ("a.js", "f(\n  a,\n", "  b,\n", "  c,\n", ");\n"),
    ("a.rs", "println!(\n    'a',\n", "    b,\n", "    c,\n", ");\n"),
    ("a.py", "N = [\n    -a,  # left\n", "    -b\n", "    -c\n", "]\n"),
    ("a.py", "def a():\n    x()\n", "\n\ndef b():\n    y()\n", "    z()\n", ""),
    ("a.js", "try {\n  a();\n", "} catch (b) {\n  x();\n", "  c();\n", "}\n"),
    ("a.css", ".a {\n", "  margin: auto\n", "  padding: 1px\n", "}\n"),  # A browser drops both without a word.
    ("a.css", "@import 'a.css';\n", "@import 'b.css';\n", ".c {\n  color: red;\n}\n", ""),
    ("a.yml", KEYS, "  db:\n    image: postgres\nvolumes:\n  data:\n", "  redis:\n    image: redis\n", ""),
    ("a.yml", STEPS, "  - run: b\n", "env: c\n", ""),
    ("a.toml", "[a]\nx = 'p'\n", "\n[b]\ny = 'q'\n", "z = 'r'\n", ""),
    ("a.md", "- a\n", "\n## B\n\n- b\n", "- c\n", ""),
    ("a.md", "Run every test once more\n", "with npm test and\n", "with make check and\n", "then push it.\n"),
    ("a.tsx", "<nav>\n", "<Show when={() => admin}>\n", "<Link to='b' />\n", "<Link to='z' />\n</nav>\n"),
    ("a.html", "<nav>\n", "{% if admin %}\n", "<a href='b'>b</a>\n", "<a href='z'>z</a>\n</nav>\n"),
    # What counts only at its place, or takes what the other one is for
    ("a.js", SWITCH, "  case B:\n", "  case C:\n    c();\n    break;\n", "  case Z:\n    z();\n}\n"),
    ("a.js", SWITCH, "  case B:\n    b();\n", "  case C:\n    c();\n    break;\n", "  case Z:\n    z();\n}\n"),
    ("a.py", "match x:\n    case 'a':\n        a()\n", "    case b:\n        b()\n", "    case 'c':\n        c()\n", ""),
    ("a.rs", "match x {\n    X::A => a(),\n", "    _ => b(),\n", "    X::C => c(),\n", "}\n"),
    ("a.js", "const x = {\n  a: 1,\n", "  ...b,\n", "  c: 2,\n", "};\n"),
    ("a.py", "import a\n", "from b import *\n", "import c\n", ""),
    ("a.js", ROUTES, "app.get('/b/:id', b);\n", "app.get('/b/me', c);\n", ""),
    ("a.js", ROUTES, "app.get('*', b);\n", "app.get('/c', c);\n", ""),
    ("a.tsx", "", "import b from 'b';\n", "'use client';\n", "import a from 'a';\n"),
    (".gitignore", "dist/\n", "*.log\n", "!keep.log\n", ""),
    # One name twice, or two that may both be the next number
    ("a.py", "def a():\n    x()\n", "\n\ndef b():\n    y()\n", "\n\ndef b():\n    z()\n", ""),
    ("a.py", "urls = [\n    path('a/', a),\n", "    path('b/', b),\n", "    path('b/', c),\n", "]\n"),
    ("a.py", "import a\n", "from b import x\n", "from c import x\n", ""),
    ("a.py", "NAMES = [\n    'a',\n", "    'b',  # for one\n", "    'b',  # for the other\n", "]\n"),
    ("a.js", "const a = require('a');\n", "const x = require('b');\n", "const x = require('c');\n", ""),
    ("a.js", "a();\n", "\nexport default function b() {\n  x();\n}\n", "\nexport default function c() {\n  y();\n}\n", ""),
    ("a.go", "func a() {\n}\n", "\nfunc (x *A) B() {\n}\n", "\nfunc (x *A) B(y int) {\n}\n", ""),
    ("a.js", "plugins = [\n  a(),\n", "  b(),\n", "  b({ x: y }),\n", "];\n"),
    ("a.json", "{\n", "  'Sign in': 'a',\n", "  'Sign in': 'b',\n", "  'z': 'z'\n}\n"),
    ("a.css", RULE, "  margin: auto;\n", "  margin-top: 1px;\n", "}\n"),
    ("a.yml", "paths:\n", "  /users/{id}:\n    get: a\n", "  /users/{id}:\n    get: b\n", ""),
    ("a.yml", "a: x\n", "b: x\nend: y\n", "c: x\nend: z\n", ""),
    ("a.xml", "<resources>\n", "  <string name='save'>Save</string>\n", "  <string name='save'>Keep</string>\n", "</resources>\n"),
    ("requirements.txt", "flask==2.0\n", "django>=5\n", "django==4.2\n", ""),
    ("a.py", "A = 0x08\n", "B = 0x10\n", "C = 0x10\n", ""),
    ("a.proto", "message A {\n  int32 a = 1;\n", "  int32 b = 2;\n", "  int32 c = 2;\n", "}\n"),
    ("a.md", "1. a\n", "2. b\n", "2. c\n", ""),
    # Files that nobody reads here
    ("Makefile", "test:\n\tpytest\n", "\nlint:\n\truff check\n", "\ntypes:\n\tty check\n", ""),
    ("Dockerfile", "FROM a\n", "RUN b\n", "RUN c\n", ""),
    ("a.sql", "INSERT a;\n", "INSERT b;\n", "INSERT c;\n", ""),
    ("a.json", "{\n  'a': 'x',\n", f"  'b': '{'y' * 2000}',\n", "  'c': 'z',\n", "  'd': 'w'\n}\n"),
))
def test_everything_else_goes_to_somebody_who_looks(runtime, name, before, one, two, after):
    """Else the lines of one side get into the block, the string or the table that the other one began, and nobody hears of it."""
    assert joined(runtime, name, before, one, two, after) == [False, False]
