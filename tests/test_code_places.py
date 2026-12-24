"""A citation finds the code it names in any language, and its hash changes with what runs and with nothing else."""

from __future__ import annotations

import pytest

from forge_test_helpers import SCRIPT
from runtime_support import load_runtime
from test_undo import write

places = load_runtime(SCRIPT).code_places

TS = '''import { db } from "./db";

export const LIMIT = 10
const other = 2

/** Adds. */
@Audited()
export async function addItem(cart: Cart, id: string): Promise<Cart> {
  if (cart.size > LIMIT) throw new Error("full");
  return db.save(cart, id);
}

export class Cart {
  static empty = () => new Cart();
  @Get("/x")
  async add(id: string): Promise<void> {
    for (const one of this.items) { this.count(one); }
  }

  count(one) { return 1; }
}

export const router = t.router({
  list: publicProcedure.query(async () => {
    return db.all();
  }),
  drop: protectedProcedure
    .input(z.object({ id: z.string() }))
    .mutation(({ input }) => db.drop(input.id)),
});

export const total = (items) =>
  items.reduce((a, b) => a + b, 0)
module.exports.late = function () { return 3; };
'''
PY = '''import os

RATES = {
    "a": 1,
}


@app.route("/cart")
@login_required
def add(item):
    """Add it."""
    if item:
        return save(
            item)
    return None


class Cart:
    limit = 3

    def add(self, item):
        self.items.append(item)

    @property
    def total(self):
        return 1

    @total.setter
    def total(self, value):
        self.x = value
'''
GO = '''package cart

type Cart struct {
	items []string
}

func (c *Cart) Add(id string) error {
	c.items = append(c.items, id)
	return nil
}

func (o *Order) Add(id string) error {
	return nil
}

func TestAdd(t *testing.T) {
	t.Run("adds a product", func(t *testing.T) {
		check(t)
	})
}
'''
RS = '''pub struct Cart {
    items: Vec<String>,
}

impl Cart {
    pub fn add(&mut self, id: String) -> Result<()>
    where
        Self: Sized,
    {
        self.items.push(id);
        Ok(())
    }
}

impl Run for Order {
    fn add(&self) {}
}
'''
RB = '''class Cart < Base
  LIMIT = 3

  def add(item)
    if item
      save(item)
    end
  end

  def full? = items.size > LIMIT

  def self.empty; new; end
end

RSpec.describe Cart do
  it "adds a product" do
    expect(1).to eq(1)
  end
end
'''
JAVA = '''public class Cart {
    private final int limit = 3;

    public Cart(int limit) {
        this.limit = limit;
    }

    @Transactional
    public <T> List<T> add(String id, int count)
            throws CartFull {
        if (count > limit) { throw new CartFull(); }
        return repo.save(id);
    }

    int size() { return add("x", 1).size(); }
}
'''
SQL = '''create table if not exists public.orders (
  id int
);
CREATE OR REPLACE FUNCTION pay(order_id int) returns void language plpgsql as $$
begin
  update orders set paid = true;
  delete from carts;
end; $$;
create table "lines" (id int);
'''


@pytest.mark.parametrize("file,text,name,first,last", [
    ("a.ts", TS, "addItem", '@Audited()', '}'), ("a.ts", TS, "LIMIT", "export const LIMIT = 10", "export const LIMIT = 10"), ("a.ts", TS, "Cart", "export class Cart {", "}"),
    ("a.ts", TS, "Cart.add", '  @Get("/x")', "  }"), ("a.ts", TS, "add", '  @Get("/x")', "  }"), ("a.ts", TS, "count", "  count(one) { return 1; }", "  count(one) { return 1; }"),
    ("a.ts", TS, "empty", "  static empty = () => new Cart();", "  static empty = () => new Cart();"), ("a.ts", TS, "list", "  list: publicProcedure.query(async () => {", "  }),"),
    ("a.ts", TS, "drop", "  drop: protectedProcedure", "    .mutation(({ input }) => db.drop(input.id)),"), ("a.ts", TS, "router.drop", "  drop: protectedProcedure", "    .mutation(({ input }) => db.drop(input.id)),"),
    ("a.ts", TS, "total", "export const total = (items) =>", "  items.reduce((a, b) => a + b, 0)"), ("a.js", TS, "late", "module.exports.late = function () { return 3; };", "module.exports.late = function () { return 3; };"),
    ("a.ts", TS, "L3-L4", "export const LIMIT = 10", "const other = 2"), ("a.ts", TS, "L3", "export const LIMIT = 10", "export const LIMIT = 10"),
    ("a.py", PY, "add", '@app.route("/cart")', "    return None"), ("a.py", PY, "Cart.add", "    def add(self, item):", "        self.items.append(item)"), ("a.py", PY, "RATES", "RATES = {", "}"),
    ("a.py", PY, "Cart", "class Cart:", "        self.x = value"), ("a.py", PY, "limit", "    limit = 3", "    limit = 3"),
    ("a.go", GO, "Cart.Add", "func (c *Cart) Add(id string) error {", "}"), ("a.go", GO, "Order.Add", "func (o *Order) Add(id string) error {", "}"), ("a.go", GO, "Cart", "type Cart struct {", "}"),
    ("a_test.go", GO, "adds a product", '	t.Run("adds a product", func(t *testing.T) {', "	})"),
    ("a.rs", RS, "Cart.add", "    pub fn add(&mut self, id: String) -> Result<()>", "    }"), ("a.rs", RS, "Order.add", "    fn add(&self) {}", "    fn add(&self) {}"), ("a.rs", RS, "Cart", "pub struct Cart {", "}"),
    ("a.rb", RB, "add", "  def add(item)", "  end"), ("a.rb", RB, "Cart.full?", "  def full? = items.size > LIMIT", "  def full? = items.size > LIMIT"), ("a.rb", RB, "empty", "  def self.empty; new; end", "  def self.empty; new; end"),
    ("a_spec.rb", RB, "adds a product", '  it "adds a product" do', "  end"), ("a.rb", RB, "LIMIT", "  LIMIT = 3", "  LIMIT = 3"),
    ("Cart.java", JAVA, "add", "    @Transactional", "    }"), ("Cart.java", JAVA, "Cart", "public class Cart {", "}"), ("Cart.java", JAVA, "size", '    int size() { return add("x", 1).size(); }', '    int size() { return add("x", 1).size(); }'),
    ("a.sql", SQL, "orders", "create table if not exists public.orders (", ");"), ("a.sql", SQL, "pay", "CREATE OR REPLACE FUNCTION pay(order_id int) returns void language plpgsql as $$", "end; $$;"),
    ("a.sql", SQL, "lines", 'create table "lines" (id int);', 'create table "lines" (id int);'),
    ("a.php", "<?php\nclass Cart {\n  public function add(int $id): bool {\n    return true;\n  }\n}\n", "Cart.add", "  public function add(int $id): bool {", "  }"),
    ("a.kt", "class Cart {\n  fun add(id: Int) = items\n    .plus(id)\n  fun size(): Int {\n    return 1\n  }\n}\n", "add", "  fun add(id: Int) = items", "    .plus(id)"),
    ("a.kt", "class CartTest {\n  @Test\n  fun `adds a product`() {\n    check()\n  }\n}\n", "adds a product", "  @Test", "  }"),
    ("a.swift", "struct Cart {\n  func add(_ id: Int) -> Bool {\n    true\n  }\n  var size: Int { 1 }\n}\n", "Cart.add", "  func add(_ id: Int) -> Bool {", "  }"),
    ("a.cs", "class Cart\n{\n    public async Task<int> Add(int id)\n    {\n        return 1;\n    }\n    public int Size() => 1;\n}\n", "Cart.Add", "    public async Task<int> Add(int id)", "    }"),
    ("a.cs", "class Cart\n{\n    public int Size() => items.Count;\n    int x;\n}\n", "Size", "    public int Size() => items.Count;", "    public int Size() => items.Count;"),
    ("a.ex", "defmodule Cart do\n  def add(nil), do: :error\n  def add(id) do\n    {:ok, id}\n  end\nend\n", "add", "  def add(nil), do: :error", "  end"),
    ("a.exs", 'defmodule CartTest do\n  test "adds a product" do\n    assert 1\n  end\nend\n', "adds a product", '  test "adds a product" do', "  end"),
    ("schema.prisma", "model Order {\n  id Int @id\n}\n", "Order", "model Order {", "}"),
    ("a.ts", 'export const edit = (id, held) => {\n  save(id, held);\n};\nexport const pay = (from) => {\n  edit(get("id", from), { paid: true });\n  await edit(get("id", from), { paid: true });\n  return edit(from) ? { ok: true } : null;\n};\n',
     "edit", "export const edit = (id, held) => {", "};"),
    ("a.ts", "class Cart {\n  private async add({ id, count }: { id: string; count: number }): Promise<void> {\n    save(id, count);\n  }\n}\n", "Cart.add", "  private async add({ id, count }: { id: string; count: number }): Promise<void> {", "  }"),
    ("a.test.ts", 'describe("cart", () => {\n  it.each([1, 2])("adds %s", async (one) => {\n    expect(one);\n  });\n  test("adds a product", async () => {});\n});\n', "adds %s", '  it.each([1, 2])("adds %s", async (one) => {', "  });"),
])
def test_a_name_finds_its_code(tmp_path, file, text, name, first, last):
    write(tmp_path, {file: text})
    place = places.find(places.Files(tmp_path), f"{file}#{name}")
    lines = text.split("\n")
    assert (lines[place.first - 1], lines[place.last - 1]) == (first, last)


@pytest.mark.parametrize("cited,error", [
    ("gone.ts#add", "gone.ts is not there."), ("a.ts#nothing", "a.ts defines no nothing."), ("a.py#total", "a.py defines total 2 times (lines 24, 28): cite the lines, as in path#L10-L42."),
    ("a.go#Add", "a.go defines Add 2 times (lines 7, 12): cite a.go#Cart.Add or a.go#Order.Add."), ("b.rs#add", "b.rs defines add 2 times (lines 2, 6): cite b.rs#Store.add or b.rs#tests.add."), ("../a.ts#add", "../a.ts is no path from the project's top."), ("/etc/hosts", "/etc/hosts is no path from the project's top."),
    ("a.test.ts#cart adds a product", "a.test.ts holds nothing called “cart adds a product”. Near it: “adds a product”."), ("a.test.ts#Adds", "a.test.ts defines no Adds. Near it: “adds a product”."),
    ("a.test.ts#takes one out", "a.test.ts holds nothing called “takes one out”."), ("a.ts#L2", "a.ts#L2 holds no code."), ("a.ts#L90-L95", "a.ts has no line 95."), ("a.ts#L9-L3", "a.ts#L9-L3 spans no lines, or more than 400."),
    ("long.txt", "long.txt has more than 400 lines: write long.txt#name or long.txt#L10-L42."), ("", "'' is no citation: write path#name or path#L10-L42.")])
def test_code_that_is_not_clear_is_refused(tmp_path, cited, error):
    write(tmp_path, {"a.ts": TS, "a.py": PY, "a.go": GO, "a.test.ts": 'describe("cart", () => {\n  it("adds a product", () => {});\n});\n', "long.txt": "x\n" * 401, "b.rs": "impl<'a> Store<'a> {\n    fn add(&self) {}\n}\n#[cfg(test)]\nmod tests {\n    #[test]\n    fn add() {}\n}\n"})
    with pytest.raises(ValueError) as raised:
        places.find(places.Files(tmp_path), cited)
    assert str(raised.value) == error


def test_a_link_out_of_the_project_is_not_followed(tmp_path):
    write(tmp_path, {"in/a.ts": TS, "out/b.ts": TS})
    (tmp_path / "in/link.ts").symlink_to(tmp_path / "out/b.ts")
    with pytest.raises(ValueError, match="leads out of the project"):
        places.find(places.Files(tmp_path / "in"), "link.ts#addItem")


def sha(tmp_path, file, text, name="add"):
    write(tmp_path, {file: text})
    return places.find(places.Files(tmp_path), f"{file}#{name}").sha


@pytest.mark.parametrize("file,text,same,other", [
    ("a.ts", "function add(a, b) {\n  return a + b;\n}\n",
     ["function add(a,b){return a+b;}\n", "// new\nfunction add(\n  a, // one\n  b,\n) {\n\n  /* sum */\n  return a + b;\n}\n", "const x = 1;\r\n\r\nfunction add(a, b) {\r\n\treturn a + b;\r\n}\r\n"],
     ["function add(a, b) {\n  return a - b;\n}\n", "async function add(a, b) {\n  return a + b;\n}\n", "function add(a, b) {\n  return ab;\n}\n"]),
    ("a.ts", 'function add() {\n  say("a b");\n}\n', ['function add() { say( "a b" ); }\n'], ['function add() {\n  say("ab");\n}\n', 'function add() {\n  say("a  b");\n}\n', 'function add() {\n  // say("a b");\n}\n']),
    ("a.py", "def add(a):\n    if a:\n        log(a, 1)\n    return a\n",
     ['def add(a):\n  """Add."""\n  if a:  # why\n\n    log(\n        a,\n      1,\n    )\n  return a\n'],
     ["def add(a):\n    if a:\n        log(a, 1)\n        return a\n", "@cache\ndef add(a):\n    if a:\n        log(a, 1)\n    return a\n"]),
    ("a.py", "def add(a):\n    return (a,)\n", ["def add(a):\n    return (a, )\n"], ["def add(a):\n    return (a)\n"]),
    ("a.py", "def add(a):\n    return f(a)\n", ["def add(a):\n    return f(\n        a,\n    )\n"], ["def add(a):\n    return f(a, a)\n"]),
    ("a.go", "package a\n\nfunc add(a int) int {\n\treturn a\n}\n", ["package a\n\n// Add.\nfunc add(\n\ta int,\n) int {\n\treturn a // same\n}\n"], ["package a\n\nfunc add(a int) int {\n\treturn a + 1\n}\n"])])
def test_only_a_change_to_what_runs_counts(tmp_path, file, text, same, other):
    first = sha(tmp_path, file, text)
    assert [sha(tmp_path, file, one) for one in same] == [first] * len(same)
    assert first not in [sha(tmp_path, file, one) for one in other]


def test_a_hash_stays_the_same_from_one_release_to_the_next(tmp_path):
    """Every record in every project goes stale when one of these changes: raise the record's version then."""
    assert [sha(tmp_path, "a.ts", TS, "addItem"), sha(tmp_path, "a.py", PY), sha(tmp_path, "a.rb", RB)] == ["94b3b88b4fd7d0ba", "ababd34f448837d9", "6d12450d090bc784"]


def test_what_became_of_saved_code_is_said(tmp_path):
    write(tmp_path, {"src/a.ts": TS})
    files = places.Files(tmp_path)
    saved = {cited: places.find(files, cited).saved() for cited in ("src/a.ts#addItem", "src/a.ts#L23-L30", "src/a.ts#total")}

    def seen(cited):
        return places.compare(places.Files(tmp_path), cited, saved[cited])

    assert {seen(cited).state for cited in saved} == {"same"}
    write(tmp_path, {"src/a.ts": "// more\nconst one = 1;\n" + TS.replace("a + b", "a - b")})
    assert [seen(cited)[:2] for cited in saved] == [("same", ""), ("moved", "now src/a.ts#L25-L32"), ("changed", "")]
    write(tmp_path, {"src/a.ts": TS.replace("addItem", "addOne").replace("db.all()", "db.none()")})
    assert [seen(cited)[:2] for cited in saved] == [("gone", "src/a.ts defines no addItem."), ("changed", ""), ("same", "")]
    (tmp_path / "src/a.ts").unlink()
    assert [seen(cited)[:2] for cited in saved] == [("gone", "src/a.ts is not there.")] * 3


def test_a_line_that_stands_more_than_once_moved_to_the_nearest_one(tmp_path):
    text = "def add(a, b):\n    if a:\n        return None\n    return a + b\n\n\ndef take(a, b):\n    if b:\n        return None\n    return a - b\n"
    write(tmp_path, {"sums.py": text})
    saved = places.find(places.Files(tmp_path), "sums.py#L9").saved()
    write(tmp_path, {"sums.py": f"import math\n\n{text}"})
    assert places.compare(places.Files(tmp_path), "sums.py#L9", saved)[:2] == ("moved", "now sums.py#L11")


def test_code_that_moved_to_another_file_is_found_again(tmp_path):
    write(tmp_path, {"src/a.ts": TS})
    saved = {cited: places.find(places.Files(tmp_path), cited).saved() for cited in ("src/a.ts#addItem", "src/a.ts#L23-L30")}
    (tmp_path / "src/a.ts").unlink()
    write(tmp_path, {"lib/a.ts": "const first = 1;\n" + TS, "lib/b.ts": "export const addItem = 1;\n"})
    names = ["lib/a.ts", "lib/b.ts"]
    assert [places.elsewhere(places.Files(tmp_path), names, cited, saved[cited]) for cited in saved] == ["lib/a.ts#addItem", "lib/a.ts#L24-L31"]
    assert places.elsewhere(places.Files(tmp_path), names[1:], "src/a.ts#addItem", saved["src/a.ts#addItem"]) is None
