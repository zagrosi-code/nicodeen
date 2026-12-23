#!/usr/bin/env python3
"""Check the guide and replay local examples without executing arbitrary Markdown."""

import json
import os
import plistlib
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
FIND_HELPER = "helper=$(command ls -t ~/.{}/plugins/cache/zagrosi/nicodeen/*/scripts/zagrosi_skills.py | head -1)"


def load_helper():
    sys.path.insert(0, str(ROOT / "tests"))
    try:
        from runtime_support import load_runtime

        return load_runtime(HELPER)
    finally:
        sys.path.pop(0)


def anchors(page):
    """The section names that links to a page can end with."""
    titles = re.findall(r"^#+ (.+)$", page, re.MULTILINE)
    return {re.sub(r"[^a-z0-9-]", "", title.lower().replace(" ", "-")) for title in titles}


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
                self.assertRegex(text, r"^---\ntitle: .+\nsidebarTitle: .+\ndescription: .+\n---\n")
                self.assertEqual(text.count("```") % 2, 0)
                for link in re.findall(r"\]\(([^)]+)\)", text):
                    if not link.startswith("https://"):
                        page, _, anchor = link.partition("#")
                        page = page.removeprefix("/") or ("index" if page else name)
                        self.assertIn(page, contents, link)
                        if anchor:
                            self.assertIn(anchor, anchors(contents[page]), link)
                for path in re.findall(r"/nicodeen/blob/main/([^#)]+)", text):
                    self.assertTrue((ROOT / path).is_file(), path)
        self.assertIn(f"]({releases}/latest)", contents["index"])
        self.assertIn("codex plugin add nicodeen@zagrosi", contents["index"])
        self.assertIn("claude plugin install nicodeen@zagrosi", contents["index"])
        for item in config["agentSetup"]:
            if "href" in item:
                self.assertIn(item["href"].removeprefix("/"), contents)
            for command in re.findall(r"^(?:codex|claude) .+", item.get("copy", ""), re.MULTILINE):
                self.assertIn(f"\n{command}\n", contents["index"])

    def test_links_to_the_guides(self):
        """The README, the release notes and the skills give full addresses, which no page's own check sees."""
        listed = subprocess.run(["git", "ls-files", "-z", "*.md", "*.mdx", "*.json"], cwd=ROOT, capture_output=True, encoding="utf-8", check=True).stdout
        for name in listed.split("\0")[:-1]:
            for page, anchor in re.findall(r"nicodeen\.docs7\.io/([a-z0-9-]++)(?!\.txt|\?)(?:#([a-z0-9-]+))?", (ROOT / name).read_text(encoding="utf-8")):
                with self.subTest(file=name, page=page, anchor=anchor):
                    self.assertTrue((guide := SITE / f"{page}.mdx").is_file())
                    if anchor:
                        self.assertIn(anchor, anchors(guide.read_text(encoding="utf-8")))

    def test_documented_arguments(self):
        parser = load_helper().cli.build_parser()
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
        expected = {"auto-update", "commands", "delivery", "help", "hooks", "review-diff", "route-model", "team"}
        self.assertEqual(expected - commands, set())

    def test_examples_define_their_variables(self):
        """Readers and agents copy one section at a time, so each section sets what its commands use."""
        finders = {FIND_HELPER.format(home) for home in ("c*", "claude", "codex")}
        for guide in SITE.glob("*.mdx"):
            for section in re.split(r"^## ", guide.read_text(encoding="utf-8"), flags=re.MULTILINE):
                defined = set()
                for line in "".join(re.findall(r"^```bash\n(.+?)^```", section, re.MULTILINE | re.DOTALL)).splitlines():
                    with self.subTest(page=guide.name, line=line):
                        self.assertEqual(set(re.findall(r'"\$\{?(helper|plan|plugin_root)\b', line)) - defined, set())
                        if line.startswith("helper="):
                            self.assertIn(line, finders)
                    defined.update(re.findall(r"^(\w+)=", line))

    def test_finding_the_helper(self):
        """The copy a host installed last wins, even over a higher version it replaced."""
        with tempfile.TemporaryDirectory() as home:
            for age, copy in enumerate((".claude/{}/0.9.8", ".codex/{}/0.9.2", ".claude/{}/0.9.9")):
                script = Path(home, copy.format("plugins/cache/zagrosi/nicodeen"), "scripts", HELPER.name)
                script.parent.mkdir(parents=True)
                script.touch()
                os.utime(script, (1e9 - age, 1e9 - age))
            for folder, version in (("c*", "0.9.8"), ("claude", "0.9.8"), ("codex", "0.9.2")):
                command = f'{FIND_HELPER.format(folder)}; printf %s "$helper"'
                found = subprocess.check_output(["sh", "-c", command], env={**os.environ, "HOME": home}, text=True)
                self.assertEqual(Path(found).parts[-3], version)

    def test_guardrails_guide(self):
        guardrails = load_helper().guardrails
        guide = (SITE / "guardrails.mdx").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"^\| `([a-z-]+)` \|", guide, re.MULTILINE), list(guardrails.RULES))
        examples = re.findall(r"^```json\n(.+?)^```", guide, re.MULTILINE | re.DOTALL)
        self.assertEqual(len(examples), 2)
        for example in examples:
            with self.subTest(config=example), tempfile.TemporaryDirectory() as project:
                path = Path(guardrails.config_path(project))
                path.parent.mkdir()
                path.write_text(example, encoding="utf-8")
                self.assertIsNone(guardrails.load_config(project).error)

    def test_update_guide(self):
        updates = load_helper().automatic_updates
        guide = (SITE / "update.mdx").read_text(encoding="utf-8")
        job = updates.Job.current()
        for path in (job.plist, job.log):
            self.assertIn(f"~/{path.relative_to(Path.home()).as_posix()}", guide)
        self.assertIn(f"/{updates.LABEL}", guide)
        for unit, value in plistlib.loads(job.definition())["StartCalendarInterval"].items():
            self.assertIn(f'`"{unit}" => {value}`', guide)

    def test_compaction_guide(self):
        """The hook prints the start of PLAN.md, within the 10,000 characters Claude Code passes on."""
        guide = (SITE / "plan-after-compaction.mdx").read_text(encoding="utf-8")
        (example,) = re.findall(r"^```json\n(.+?)^```", guide, re.MULTILINE | re.DOTALL)
        (entry,) = json.loads(example)["hooks"]["SessionStart"]
        self.assertEqual(entry["matcher"], "compact")
        with tempfile.TemporaryDirectory() as project:
            Path(project, "PLAN.md").write_text("Current step: 2\n" + "- [ ] a step\n" * 2000, encoding="utf-8")
            command = ["sh", "-c", entry["hooks"][0]["command"]]
            output = subprocess.check_output(command, env={**os.environ, "CLAUDE_PROJECT_DIR": project}, text=True)
        self.assertIn("PLAN.md:\nCurrent step: 2\n", output)
        self.assertLess(len(output), 10_000)

    def test_large_project_guide(self):
        """Status prints the guide's changed requirement once the brief of examples/saas says so, and the guide's
        command names that change: it waits for the spec, unless the user rules that the meaning is the same."""
        guide = (SITE / "large-projects.mdx").read_text(encoding="utf-8")
        (changed,) = re.findall(r"^```text\n(REQ-001 .+?)^```", guide, re.MULTILINE | re.DOTALL)
        was, now = re.findall(r"^  (?:was|now): (.+)$", changed, re.MULTILINE)
        (settle,) = re.findall(r'^python3 "\$helper" (project-settle .+)$', guide, re.MULTILINE)
        (same,) = re.findall(r"`(--same-meaning [^`]+)`", guide)
        with tempfile.TemporaryDirectory() as root:
            project = Path(root, "planning/shop")
            shutil.copytree(ROOT / "examples/saas", project)

            def run(*args, code=0):
                command = [sys.executable, "-B", HELPER, *args]
                result = subprocess.run(command, cwd=root, text=True, capture_output=True, check=False)
                self.assertEqual(result.returncode, code, result.stdout + result.stderr)
                return result.stdout

            run("postflight", "--phase", "project", "--planning-dir", project)
            run("implement-setup", "--sections-dir", project / "01-authentication/sections")
            brief = project / "requirements.md"
            brief.write_text(brief.read_text(encoding="utf-8").replace(was, now), encoding="utf-8")
            self.assertIn(changed, run("status", "--path", project, "--pretty"))
            self.assertIn("01-authentication/spec.md does not say it yet", run(*shlex.split(settle), code=1))
            run(*shlex.split(settle.replace("--respecified", same)))

    def test_hook_checker(self):
        """The guide's script tells deleted, replaced and current plugin folders apart, as its sample output shows."""
        guide = (SITE / "hooks-after-update.mdx").read_text(encoding="utf-8")
        script = re.search(r"^python3 - <<'PY'\n(.+?)^PY$", guide, re.MULTILINE | re.DOTALL)[1]
        expected = re.search(r"^```text\n(MISSING .+?)^```", guide, re.MULTILINE | re.DOTALL)[1]
        with tempfile.TemporaryDirectory() as home:
            for name in ("lint/2.0.0/run.sh", "lint/2.0.0/.orphaned_at", "notes/3.1.0/save.sh"):
                path = Path(home, ".claude/plugins/cache/acme", name)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            settings = Path(home, "project/.claude/settings.json")
            settings.parent.mkdir(parents=True)
            hooks = [{"type": "command", "command": f"{line.split()[1]} --quiet"} for line in expected.splitlines()]
            settings.write_text(json.dumps({"hooks": {"PreToolUse": [{"hooks": hooks}]}}), encoding="utf-8")
            quoted = '"$HOME"/.claude/plugins/cache/acme/notes/3.1.0/save.sh'
            local = {"statusLine": {"command": quoted}, "permissions": {"allow": [f"Bash({quoted}:*)"]}}
            settings.with_name("settings.local.json").write_text(json.dumps(local), encoding="utf-8")
            command = [sys.executable, "-c", script]
            output = subprocess.check_output(command, cwd=settings.parents[1], env={**os.environ, "HOME": home}, text=True)
        plain = quoted.replace('"', "")
        self.assertEqual(output, f"{expected}ok      {plain} in .claude/settings.local.json\n")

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
