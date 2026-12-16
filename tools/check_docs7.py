#!/usr/bin/env python3
"""Check the guide and replay local examples without executing arbitrary Markdown."""

import json
import re
import runpy
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "docs7"
HELPER = ROOT / "scripts/zagrosi_skills.py"


class PublicDocs(unittest.TestCase):
    def test_docs_guides(self):
        config = json.loads((SITE / "docs.json").read_bytes())
        context = json.loads((ROOT / "context7.json").read_bytes())
        self.assertIn("docs7", context["folders"])
        self.assertIn("docs/development", context["excludeFolders"])
        self.assertIs(config["public"], True)
        releases = "https://github.com/zagrosi-code/nicodeen/releases"
        self.assertIn(releases, {link["href"] for link in config["navbar"]["links"]})
        pages = [p for g in config["navigation"]["groups"] for p in g["pages"]]
        self.assertEqual(pages[0], "index")
        self.assertCountEqual(pages, [path.stem for path in SITE.glob("*.mdx")])
        contents = {name: (SITE / f"{name}.mdx").read_text(encoding="utf-8") for name in pages}
        for name, text in contents.items():
            with self.subTest(page=name):
                self.assertRegex(text, r"^---\ntitle: .+\ndescription: .+\n---\n")
                self.assertEqual(text.count("```") % 2, 0)
                for link in re.findall(r"\]\(([^)]+)\)", text):
                    if link.startswith("/"):
                        self.assertIn(link[1:] or "index", contents)
                    else:
                        self.assertTrue(link.startswith("https://"), link)
                for path in re.findall(r"/nicodeen/blob/main/([^#)]+)", text):
                    self.assertTrue((ROOT / path).is_file(), path)
        self.assertIn(f"]({releases}/latest)", contents["index"])
        self.assertIn("codex plugin add nicodeen@zagrosi", contents["index"])
        self.assertIn("claude plugin install nicodeen@zagrosi", contents["index"])

    def test_documented_arguments(self):
        sys.path.insert(0, str(ROOT / "tests"))
        try:
            from runtime_support import load_runtime

            parser = load_runtime(HELPER).cli.build_parser()
        finally:
            sys.path.pop(0)
        commands = set()
        for guide in SITE.glob("*.mdx"):
            text = guide.read_text(encoding="utf-8").replace("\\\n", "")
            for line in text.splitlines():
                if line.startswith('python3 "$helper" '):
                    args = shlex.split(line)[2:]
                    commands.add(args[0])
                    with self.subTest(page=guide.name, command=line):
                        if args == ["--version"]:
                            version = subprocess.check_output(
                                [sys.executable, "-B", HELPER, "--version"], text=True
                            )
                            self.assertRegex(version, r"^nicodeen [0-9]+[.][0-9]+[.][0-9]+")
                            continue
                        # The entrypoint handles global display flags before dispatch.
                        parser.parse_args([arg for arg in args if arg != "--pretty"])
        self.assertTrue({"help", "team", "review-diff", "route-model", "delivery"} <= commands)

    def test_local_walkthrough(self):
        page = (SITE / "first-task.mdx").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "labels"
            shutil.copytree(ROOT / "examples/first-task", project)
            command = [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests"]
            self.assertIn("python3 -m unittest discover -s tests", page)
            failed = subprocess.run(command, cwd=project, text=True, capture_output=True, check=False)
            self.assertEqual(failed.returncode, 1)
            self.assertIn("FAIL: test_surrounding_whitespace_only", failed.stderr)
            self.assertIn("Ran 4 tests", failed.stderr)
            self.assertIn("failures=1", failed.stderr)
            source = project / "labels.py"
            original = source.read_text(encoding="utf-8")
            fixed = original.replace("isinstance(value, str)", "issubclass(type(value), str)").replace(
                "return value\n", "return str.strip(value)\n"
            )
            self.assertIn(f"```python\n{fixed}```", page)
            source.write_text(fixed, encoding="utf-8")
            subprocess.run(command, cwd=project, capture_output=True, check=True)

            class Label(str):
                def strip(self, chars=None):
                    raise AssertionError("called overridden strip")

            normalize = runpy.run_path(str(source))["normalize"]
            self.assertEqual(normalize(Label("  Ada  Lovelace  ")), "Ada  Lovelace")
            fake = Mock(spec=str)
            with self.assertRaises(TypeError) as error:
                normalize(fake)
            self.assertEqual(str(error.exception), "label must be a string")
            self.assertEqual(fake.mock_calls, [])

    def test_helper_examples(self):
        def example(page, *args):
            text = (SITE / f"{page}.mdx").read_text(encoding="utf-8").replace("\\\n  ", "")
            self.assertIn('python3 "$helper" ' + " ".join(args), text)
            result = subprocess.run(
                [sys.executable, "-B", HELPER, *args],
                cwd=ROOT / "examples/first-task",
                text=True,
                capture_output=True,
                check=True,
            )
            return json.loads(result.stdout)

        self.assertEqual(example("index", "help", "--topic", "verify")["topic"], "verify")
        self.assertTrue(example("verification", "mutation-plan", "--file", "labels.py")["ready"])
        route = example(
            "models",
            "route-model",
            "--role",
            "section-review",
            "--risk",
            "high",
            "--model",
            "exact",
            "--available-model",
            "exact",
        )
        self.assertEqual(route["selected_model"], "exact")


if __name__ == "__main__":
    unittest.main()
