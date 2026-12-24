"""Where a file that is too big to read at once would split, in every language that is read by its lines."""

import json

import pytest

from forge_test_helpers import load_zagrosi_module, run_raw
from test_undo import git, write

KINDS = ["invoice", "stock", "letter"]


@pytest.fixture(scope="module")
def forge():
    return load_zagrosi_module()


def split(root, path, *args, code=0):
    run = run_raw("agent-ready", "--target-dir", str(root), "--split", path, *args)
    assert run.returncode == code, run.stdout + run.stderr
    return json.loads(run.stdout)


def families(kinds, body=60):
    """Python functions that each call the one before them in the same family, the families taking turns in the file."""
    pad = "".join(f"    total += {number}  # keeps this function as long as real ones are\n" for number in range(body))
    return "\n\n".join(f"def {kind}_{step}(total):\n{pad}    return {f'{kind}_{step - 1}(total)' if step else 'total'}\n" for step in range(5) for kind in kinds)


def test_a_file_splits_where_its_definitions_use_one_another(tmp_path):
    root = (tmp_path / "app").resolve()
    write(root, {"big.py": families(["invoice", "stock", "letter"])})
    git(root, "init", "-q")
    git(root, "add", "-A")
    plan = split(root, "big.py")
    assert [{name.partition("_")[0] for name in part["names"]} for part in plan["parts"]] == [{"invoice"}, {"stock"}, {"letter"}]
    assert plan["kept"] == 100 and all(part["bytes"] <= 40_000 for part in plan["parts"])


# What opens the file, a function with NAME, LINES and CALL to fill in, what one of its lines says, how the function before is called, and the end.
LANGUAGES = {
    "till.ts": ("export class Till {\n", "  private NAME = async (total: number) => {\nLINES    return CALL;\n  };\n", "    total += 1; //", "this.NAME(total)", "}\n"),
    "till.js": ("", "function NAME(total) {\nLINES  return CALL;\n}\n", "  total += 1; //", "NAME(total)", ""),
    "till.go": ("package shop\n\n", "func (t *Till) NAME(total int) int {\nLINES\treturn CALL\n}\n", "\ttotal += 1 //", "t.NAME(total)", ""),
    "Till.java": ("package shop;\n\npublic class Till {\n", "    public int NAME(int total) {\nLINES        return CALL;\n    }\n", "        total += 1; //", "NAME(total)", "}\n"),
    "Till.cs": ("namespace Shop\n{\n    public class Till\n    {\n", "        public int NAME(int total)\n        {\nLINES            return CALL;\n        }\n",
                "            total += 1; //", "NAME(total)", "    }\n}\n"),
    "till.rb": ("class Till\n", "  def NAME(total)\nLINES    CALL\n  end\n", "    total += 1 #", "NAME(total)", "end\n"),
    "Till.php": ("<?php\n\nclass Till\n{\n", "    public function NAME($total)\n    {\nLINES        return CALL;\n    }\n", "        $total += 1; //", "$this->NAME($total)", "}\n"),
    "till.rs": ("impl Till {\n", "    pub fn NAME(&self, mut total: i64) -> i64 {\nLINES        CALL\n    }\n", "        total += 1; //", "self.NAME(total)", "}\n"),
    "Till.swift": ("final class Till {\n", "    func NAME(_ total: Int) -> Int {\nLINES        return CALL\n    }\n", "        let more = total + 1 //", "NAME(total)", "}\n"),
    "Till.kt": ("class Till {\n", "    fun NAME(total: Int): Int {\nLINES        return CALL\n    }\n", "        println(total + 1) //", "NAME(total)", "}\n"),
}


@pytest.mark.parametrize("path", LANGUAGES)
def test_every_language_splits_by_its_calls(forge, path):
    opens, function, line, call, ends = LANGUAGES[path]
    lines = "".join(f"{line} {number}, which keeps this façade as long as real ones are\n" for number in range(60))
    made = [function.replace("LINES", lines).replace("CALL", call.replace("NAME", f"{kind}{step - 1}") if step else "total").replace("NAME", f"{kind}{step}")
            for step in range(5) for kind in KINDS]
    text = opens + "\n".join(made) + ends
    plan = forge.split_plan.plan(path, text)
    assert [{block.name[:-1] for block in part.blocks} for part in plan.parts] == [{kind} for kind in KINDS]
    assert plan.inside == ("" if path in ("till.js", "till.go") else "Till") and plan.kept == 1
    # Every line of a definition goes with it, and a place in the file is found again in its part.
    at = text.index("letter3")
    number, inside = plan.find(len(text[:at].encode()))
    assert plan.parts[number - 1].text.encode()[inside:].decode().startswith(text[text.rindex("\n", 0, at) + 1:at + 7])


def test_what_all_parts_use_ties_none_of_them_together(forge):
    text = "def money(total):\n    return round(total, 2)\n\n\n" + families(KINDS).replace("    return ", "    money(total)\n    return ")
    plan = forge.split_plan.plan("till.py", text)
    assert plan.shared == ["money"] and [{block.name.partition("_")[0] for block in part.blocks} - {"money"} for part in plan.parts] == [{kind} for kind in KINDS]


@pytest.mark.parametrize("text", ["", "VALUES = {\n" + "    1: 2,\n" * 9000 + "}\n", "def broken(:\n" * 3])
def test_a_file_without_seams_gets_no_plan(tmp_path, text):
    root = (tmp_path / "app").resolve()
    write(root, {"big.py": text})
    git(root, "init", "-q")
    report = split(root, "big.py")
    assert report["success"] and report["parts"] == [] and "no seam" in run_raw("agent-ready", "--target-dir", str(root), "--split", "big.py", "--pretty").stdout
    assert "missing.py" in split(root, "missing.py", code=1)["error"]
