"""`design compare` on real versions of a site: a branch, two folders, two addresses, and a server started in a copy of each."""
import hashlib
import json
import os
import sys

import pytest

from design_support import FORGE, compare, held  # noqa: F401
from forge_test_helpers import git_out, run_raw

HEAD = "<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content=\"width=device-width\"><title>Shop</title><link rel=stylesheet href=styles.css>"
SHOP = {
    "index.html": f"{HEAD}<h1>Shop</h1><button class=button>Buy</button><p><a href=team.html>Team</a> <a href=/logout>Log out</a></p>",
    "team.html": f"{HEAD}<h1>Team</h1><button class=button>Invite</button> <button class=button>Ask</button>",
    "terms.html": "<!doctype html><html lang=en><meta charset=utf-8><title>Terms</title><h1>Terms</h1><p>Plain words.</p>",
    "styles.css": "body{margin:24px;font:16px/24px sans-serif}h1{font-size:32px;line-height:40px}.button{width:120px;height:40px;background:#1f6feb;color:#fff}",
    "notes.md": "Not a page.",
}
TALLER = {"styles.css": SHOP["styles.css"].replace("120px;height:40px", "120px;height:48px")}
WIDE = ("--width", 800)


def write(folder, files):
    for name, body in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(body, encoding="utf-8")
    return folder


def commit(folder, message="More"):
    git_out(folder, "add", "-A")
    git_out(folder, "-c", "user.name=Ada", "-c", "user.email=ada@example.invalid", "-c", "commit.gpgsign=false", "commit", "-qm", message)


def branched(folder):
    """A repository of a small site, on a branch that has not changed it yet."""
    write(folder, SHOP)
    git_out(folder, "init", "-q", "-b", "main")
    commit(folder, "Start")
    git_out(folder, "checkout", "-q", "-b", "change")
    return folder


@pytest.fixture
def shop(tmp_path):
    return branched(tmp_path / "shop")


def says(data):
    return [(change["screens"], f"{change['element']}: {change['says']}") for change in data["changes"]]


def test_a_branch_tells_what_it_did_to_each_screen_and_first_what_lies_outside_its_pages(shop, compare):
    write(shop, TALLER)
    commit(shop)
    write(shop, {"index.html": SHOP["index.html"].replace("<h1>Shop", "<h1>Our shop"), "notes.md": "Other words."})
    code, data = compare(shop, *WIDE)
    assert (code, data["changed"], data["same"], data["own"], data["through"]) == (0, ["index.html", "team.html"], ["terms.html"], ["index.html"], {"team.html": ["styles.css"]})
    assert says(data) == [(["index.html", "team.html"], "1 to 2 × button.button (such as “Buy”, “Invite” and “Ask”): height 40px → 48px, 8 px taller"), (["index.html"], "h1 “Our shop”: “Shop” → “Our shop”")]
    assert [data["looked_at"][name]["opened_before"] for name in ("index.html", "terms.html")] == [True, False]
    told = FORGE.compare_report.lines(data)
    assert told[0].startswith("2 of 3 screens changed, compared with ") and told[0].endswith(", where this branch left main.")
    assert told[1] == "Outside the pages that were edited: team.html changed too, through styles.css." and "No file that changed is loaded by terms.html." in told


def test_a_gate_fails_on_what_nobody_meant(shop, compare):
    write(shop, TALLER)
    code, data = compare(shop, "--meant", "Index", *WIDE)
    assert code == 1 and FORGE.compare_report.lines(data)[0].startswith("team.html changed in ways that were not meant, through styles.css, compared with ")
    assert [(change["screens"], change["meant"]) for change in data["changes"]] == [(["team.html"], False), (["index.html"], True)]
    code, data = compare(shop, "--meant", "index.html", "--meant", ".button", *WIDE)
    assert code == 0 and FORGE.compare_report.lines(data)[0].startswith("Only what was meant changed, compared with ")
    assert compare(shop, "--meant", "nothing", "team.html", *WIDE)[0] == 1
    write(shop, {"styles.css": SHOP["styles.css"] + "/* Only a note. */"})
    code, data = compare(shop, "--meant", "nothing", *WIDE)
    assert code == 0 and FORGE.compare_report.lines(data)[:3] == [f"Nothing changed on 3 screens, compared with {data['compared_with']}.", "", "Looked at index.html, team.html and terms.html at 800 px."]


def test_what_is_wrong_now_fails_without_a_gate(shop, compare):
    write(shop, {"styles.css": SHOP["styles.css"] + "h1{min-width:500px}", "help.html": SHOP["terms.html"].replace("Terms", "Help"), "index.html": SHOP["index.html"] + "<script>undefined.shop</script>"})
    (shop / "terms.html").unlink()
    code, data = compare(shop, "--width", 390)
    assert (code, data["new"], data["lost"]) == (1, ["help.html"], ["terms.html"])
    wrong = {(row["screen"], row["says"].split(":")[0].split(" px")[0]) for row in data["wrong"]}
    assert {("index.html", "runs 134"), ("team.html", "runs 134"), ("index.html", "logs Uncaught"), ("terms.html", "can no longer be opened")} == wrong
    assert compare(shop, "--width", 390, "--meant", "terms", "terms.html")[0] == 0  # It was meant to go.


def test_only_the_dark_look_changed(shop, compare):
    write(shop, {"styles.css": SHOP["styles.css"] + "@media(prefers-color-scheme:dark){body{background:#111;color:#eee}}"})
    commit(shop, "Dark")
    write(shop, {"styles.css": SHOP["styles.css"] + "@media(prefers-color-scheme:dark){body{background:#111;color:#9cf}}"})
    code, data = compare(shop, "--before", "HEAD", "index.html", "--width", 390, *WIDE)
    assert code == 0 and says(data) == [(["index.html"], "body: color #eeeeee → #99ccff in the dark at 800 px")]
    assert data["compared_with"].endswith(", the last commit") or "HEAD" in data["compared_with"]


def test_folders_and_addresses_give_the_answer_that_git_gives(tmp_path, compare):
    old, new = write(tmp_path / "old", SHOP), write(tmp_path / "new", {**SHOP, **TALLER})
    code, folders = compare(tmp_path, "--before", "old", "--after", "new", *WIDE)
    assert code == 0 and folders["changed"] == ["index.html", "team.html"] and folders["through"] == {"index.html": ["styles.css"], "team.html": ["styles.css"]}
    with FORGE.design._site(old) as before, FORGE.design._site(new) as now:
        # From the start page to what it links to, but not to the address that logs a visitor out.
        code, running = compare(tmp_path, "--before", before, "--after", now, *WIDE)
        assert (code, running["changed"], running["same"]) == (0, ["/", "/team.html"], [])
        assert [text for _, text in says(running)] == [text for _, text in says(folders)] == ["1 to 2 × button.button (such as “Buy”, “Invite” and “Ask”): height 40px → 48px, 8 px taller"]
        code, one = compare(tmp_path, f"{now}/team.html", "--before", before, *WIDE)
        assert (code, one["changed"]) == (0, ["/team.html"]) and one["looked_at"]["/team.html"]["opened_before"]


SERVE = """import http.server, os, pathlib, sys
here = pathlib.Path.cwd()
(here / "built.txt").write_text("built")
class Shop(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        page = {"/": "index.html", "/team": "team.html"}.get(self.path)
        body = (here / (page or "none")).read_text().replace("{{owner}}", (here / ".env").read_text()) if page else ""
        self.send_response(200 if page else 404); self.send_header("Content-Type", "text/html"); self.end_headers(); self.wfile.write(body.encode())
    def log_message(self, *_): pass
http.server.ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Shop).serve_forever()
"""


def test_a_server_runs_in_a_copy_of_each_version_and_leaves_the_project_as_it_is(tmp_path, compare):
    page = "<!doctype html><title>Shop</title><h1>Shop of {{owner}}</h1><a href=/team>Team</a>"
    shop = write(tmp_path / "shop", {"serve.py": SERVE, "index.html": page, "team.html": "<!doctype html><title>Team</title><h1>Team</h1>", ".gitignore": ".env\n"})
    git_out(shop, "init", "-q", "-b", "main")
    commit(shop)
    write(shop, {".env": "Ada", "index.html": page.replace("<h1>", "<h1 style='color:#c00'>")})
    code, data = compare(shop, "--serve", f'"{sys.executable}" serve.py {{port}}', *WIDE)
    assert (code, data["changed"], data["same"], data["notes"]) == (0, ["/"], ["/team"], [])
    assert says(data) == [(["/"], "h1 “Shop of Ada”: color #000000 → #cc0000")]
    assert sorted(path.name for path in shop.iterdir()) == [".env", ".git", ".gitignore", "index.html", "serve.py", "team.html"] and (shop / ".env").read_text() == "Ada"
    write(shop, {"serve.py": "print('No table of prices'); raise SystemExit(3)"})
    code, data = compare(shop, "--serve", f'"{sys.executable}" serve.py {{port}}', *WIDE)
    assert code == 2 and "ended with code 3 in a copy of this version" in data["error"] and "No table of prices" in data["error"]


def test_a_plan_gives_the_screens_and_their_states(shop, compare):
    menu = "<button id=menu onclick='list.hidden = !list.hidden'>Menu</button><ul id=list hidden><li class=choice>Bread</li></ul>"
    screens = {"home": {"open": "index.html", "states": {"menu open": {"do": [{"click": "#menu"}]}}}, "team": {"open": "team.html"}}
    write(shop, {"index.html": SHOP["index.html"] + menu, "design.json": json.dumps({"version": 1, "screens": screens})})
    commit(shop, "Menu")
    write(shop, {"styles.css": SHOP["styles.css"] + ".choice{color:#c00}"})
    code, data = compare(shop, "--before", "HEAD", *WIDE)
    assert (code, data["changed"], data["same"]) == (0, ["home (menu open)"], ["home", "team"]) and says(data) == [(["home (menu open)"], "li.choice “Bread”: color #000000 → #cc0000")]
    write(shop, {"index.html": SHOP["index.html"] + menu.replace("id=menu", "id=other")})
    code, data = compare(shop, "--before", "HEAD", "--screen", "home (menu open)", *WIDE)
    assert (code, data["lost"], list(data["looked_at"])) == (1, ["home (menu open)"], ["home (menu open)"]) and "can no longer be reached" in data["wrong"][0]["says"]
    code, data = compare(shop, "--screen", "till")
    assert code == 2 and data["error"].endswith("has no screen named till.")


def test_a_file_that_git_does_not_have_is_named_and_never_passed_over(shop, compare):
    write(shop, {".gitignore": "dist\n", "index.html": SHOP["index.html"].replace("styles.css", "dist/app.css"), "team.html": SHOP["team.html"].replace("styles.css", "gone.css")})
    commit(shop)
    write(shop, {"dist/app.css": SHOP["styles.css"], "index.html": SHOP["index.html"].replace("styles.css", "dist/app.css") + "<p>More</p>"})
    code, data = compare(shop, "--before", "HEAD", "index.html", *WIDE)
    assert code == 2 and data["error"].startswith("Git keeps no dist/app.css, so there is no old one to compare with. If it is built, give the command")
    write(shop, {"team.html": SHOP["team.html"].replace("styles.css", "gone.css") + "<p>More</p>"})
    code, data = compare(shop, "--before", "HEAD", "team.html", *WIDE)
    assert code == 0 and "Neither version has gone.css, which a page asks for. If they lie elsewhere, name the folder the site is served from with --root." in data["notes"]
    write(shop, {"team.html": "<!doctype html><title>Team</title><script type=module src=main.ts></script>", "main.ts": "const one: number = 1"})
    code, data = compare(shop, "--before", "HEAD", "team.html", *WIDE)
    assert code == 2 and data["error"].startswith("A browser cannot run main.ts before it is built, so this site needs its server. Add --serve")


def test_a_picture_that_git_lfs_holds_comes_from_its_store(shop, compare):
    red, blue = (f'<svg xmlns="http://www.w3.org/2000/svg" width="80" height="60"><rect width="80" height="60" fill="{ink}"/></svg>' for ink in ("#c00", "#00c"))
    oid = hashlib.sha256(red.encode()).hexdigest()
    write(shop, {".gitattributes": "*.svg filter=lfs\n", "sign.svg": f"version https://git-lfs.github.com/spec/v1\noid sha256:{oid}\nsize {len(red)}\n", "terms.html": SHOP["terms.html"] + "<img src=sign.svg alt=Sign>"})
    commit(shop, "Sign")
    write(shop, {"sign.svg": blue})
    code, data = compare(shop, "--before", "HEAD", "terms.html", *WIDE)
    assert code == 2 and data["error"] == "The old version of sign.svg is out of reach: Git LFS has it elsewhere. Fetch it with `git lfs fetch --all`."
    write(shop, {f".git/lfs/objects/{oid[:2]}/{oid[2:4]}/{oid}": red})
    code, data = compare(shop, "--before", "HEAD", "terms.html", *WIDE)
    assert code == 0 and says(data) == [(["terms.html"], "img “Sign”: drawn differently")]


def test_what_cannot_be_compared_is_said_before_a_page_is_opened(shop, compare, tmp_path):
    code, data = compare(shop)
    assert code == 0 and FORGE.compare_report and data["changed"] == []
    write(shop, TALLER)
    (tmp_path / "bare").mkdir()
    for folder, args, words in (
            (shop, ("--meant", "a["), "--meant a[ is neither a screen here nor a CSS selector. The screens: index.html, team.html and terms.html."),
            (shop, ("--before", "nowhere"), "nowhere names no commit here."),
            (shop, ("--after", "."), "--after goes with a --before"),
            (shop, ("none.html",), "There is no none.html, neither now nor before."),
            (shop, ("http://localhost:1/",), "http://localhost:1/ shows one version only."),
            (shop, ("--width", 10), "Widths run from 200 to 3840 pixels."),
            (shop, ("--before", str(shop), "--serve", "true"), "--serve starts both versions from Git."),
            (tmp_path, (), "is in no Git repository, so say with --before where the old version is"),
            (tmp_path, ("--before", "shop", "--after", "bare"), "Found no page in ")):
        code, data = compare(folder, *args)
        assert code == 2 and words in data["error"], (args, data)


def test_the_command_starts_its_own_browser_and_answers_in_words(shop):
    write(shop, TALLER)
    done = run_raw("--pretty", "design", "compare", "team.html", "--width", "800", "--meant", "nothing", cwd=shop, timeout=120)
    if done.returncode == 126 and not os.environ.get("CI"):
        pytest.skip(done.stdout)
    assert done.returncode == 1, done.stdout + done.stderr
    assert "- 2 × button.button (such as “Invite” and “Ask”): height 40px → 48px, 8 px taller" in done.stdout
