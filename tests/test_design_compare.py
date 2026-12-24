"""`design compare` on real versions of a site: a branch, two folders and two addresses, what fails a gate, and what may never pass for an answer."""
import hashlib
import json
import os

import pytest

from design_support import FORGE, compare, held, server  # noqa: F401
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


def test_a_branch_tells_what_it_did_to_each_screen_and_first_what_lies_outside_its_pages(shop, compare, monkeypatch):
    visits, visit = [], FORGE.compare_screen.visit
    monkeypatch.setattr(FORGE.compare_screen, "visit", lambda browser, url, *args, **more: visits.append(url.rsplit("/", 1)[-1]) or visit(browser, url, *args, **more))
    write(shop, TALLER)
    commit(shop)
    write(shop, {"index.html": SHOP["index.html"].replace("<h1>Shop", "<h1>Our shop"), "notes.md": "Other words."})
    code, data = compare(shop, *WIDE)
    assert (code, data["changed"], data["same"], data["own"], data["through"]) == (0, ["index.html", "team.html"], ["terms.html"], ["index.html"], {"team.html": ["styles.css"]})
    assert says(data) == [(["index.html", "team.html"], "1 to 2 × button.button (such as “Buy”, “Invite” and “Ask”): height 40px → 48px, 8 px taller"), (["index.html"], "h1 “Our shop”: “Shop” → “Our shop”")]
    assert [data["looked_at"][name]["opened_before"] for name in ("index.html", "terms.html")] == [True, False] and visits.count("terms.html") == 1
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
    assert code == 0 and FORGE.compare_report.lines(data)[:4] == [f"Nothing changed on 3 screens, compared with {data['compared_with']}.", "", "Meant to change: nothing.", "Looked at index.html, team.html and terms.html at 800 px."]


def test_a_gate_takes_a_new_page_a_lost_one_and_a_name_that_fits_nothing_for_what_they_are(shop, compare):
    write(shop, {"about/index.html": SHOP["terms.html"].replace("Terms", "About")})
    commit(shop, "About")
    write(shop, {"help.html": SHOP["terms.html"].replace("Terms", "Help"), "about/index.html": SHOP["terms.html"].replace("Terms", "About us")})
    (shop / "team.html").unlink()
    code, data = compare(shop, "--before", "HEAD", "--meant", "about", "--meant", ".buton", *WIDE)
    first, second = FORGE.compare_report.lines(data)[:2]
    assert code == 1 and first == f"help.html is new, which was not meant, and team.html is gone, compared with {data['compared_with']}."
    assert second == "Meant, but no screen and no element here fits: .buton."
    # `index` is the start page alone, and no page of a folder.
    assert compare(shop, "--before", "HEAD", "--meant", "index", "--meant", "help", "--meant", "team", *WIDE)[1]["stray"] == ["about/index.html"]
    code, data = compare(shop, "--before", "HEAD", "--meant", "about", "--meant", "help", *WIDE)
    assert code == 1 and FORGE.compare_report.lines(data)[0].startswith("Only what was meant changed, but team.html is gone, ")
    assert compare(shop, "--before", "HEAD", "--meant", "about", "--meant", "help", "--meant", "team", *WIDE)[0] == 0
    code, data = compare(shop, "--meant", " ", *WIDE)
    assert code == 2 and data["error"].startswith("--meant names nothing.")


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
    old, new = write(tmp_path / "old", SHOP), write(tmp_path / "new", {**SHOP, **TALLER, "index.html.bak": SHOP["index.html"]})
    code, folders = compare(tmp_path, "--before", "old", "--after", "new", *WIDE)
    assert code == 0 and folders["changed"] == ["index.html", "team.html"] and folders["through"] == {"index.html": ["styles.css"], "team.html": ["styles.css"]}
    (new / "terms.html").unlink()
    code, gone = compare(tmp_path, "--before", "old", "--after", "new", *WIDE)
    assert (code, gone["lost"], gone["new"]) == (1, ["terms.html"], [])
    write(new, {"terms.html": SHOP["terms.html"]})
    with FORGE.design._site(old) as before, FORGE.design._site(new) as now:
        # From the start page to what it links to, but not to the address that logs a visitor out.
        code, running = compare(tmp_path, "--before", before, "--after", now, *WIDE)
        assert (code, running["changed"], running["same"]) == (0, ["/", "/team.html"], [])
        assert [text for _, text in says(running)] == [text for _, text in says(folders)] == ["1 to 2 × button.button (such as “Buy”, “Invite” and “Ask”): height 40px → 48px, 8 px taller"]
        code, one = compare(tmp_path, f"{now}/team.html", "--before", before, *WIDE)
        assert (code, one["changed"]) == (0, ["/team.html"]) and one["looked_at"]["/team.html"]["opened_before"]


def test_a_page_that_neither_version_shows_never_passes_for_one_that_did_not_change(compare, tmp_path):
    def answers(path):
        return None if path == "/broken" else "<!doctype html><title>Shop</title><h1>Shop</h1><a href=/broken>Broken</a><a href=/old>Old</a>" if path == "/" else ""

    with server(answers) as address:
        both = ("--before", address, "--after", address, *WIDE)
        code, data = compare(tmp_path, *both)
        assert (code, data["same"], data["blocked"], data["absent"]) == (1, ["/"], {"/broken": "cannot be opened: the server answers 500"}, ["/broken", "/old"])
        said = FORGE.compare_report.lines(data)
        assert said[0].startswith("Nothing changed, but /broken could not be compared, ") and "Opens in neither version: /old." in said and "Looked at / at 800 px." in said
        assert compare(tmp_path, "/", "/old", *both)[1]["blocked"] == {"/old": "cannot be opened: the server answers 404"}  # Somebody asked for it.
        for page, wanted in (("/broken", 126), ("/old", 2)):
            code, data = compare(tmp_path, page, *both)
            assert code == wanted and data["error"].startswith(f"Nothing was compared: in both versions {page} cannot be opened: the server answers "), data


def test_a_folder_within_a_site_takes_its_styles_from_above(shop, compare):
    write(shop, {"news/first.html": SHOP["team.html"].replace("styles.css", "../styles.css")})
    commit(shop, "News")
    write(shop, TALLER)
    for args in ((), ("first.html",)):
        code, data = compare(shop / "news", "--before", "HEAD", *args, *WIDE)
        assert (code, data.get("changed"), data.get("through")) == (0, ["news/first.html"], {"news/first.html": ["styles.css"]}), data


@pytest.mark.skipif(os.name == "nt", reason="Git makes no links on Windows by default")
def test_a_file_behind_a_link_out_of_the_site_counts_as_changed(tmp_path, compare):
    shop = write(tmp_path / "shop", {"shared/styles.css": SHOP["styles.css"], "site/index.html": SHOP["index.html"].replace("styles.css", "assets/styles.css")})
    (shop / "site/assets").symlink_to("../shared")
    git_out(shop, "init", "-q", "-b", "main")
    commit(shop)
    write(shop, {"shared/styles.css": TALLER["styles.css"]})
    code, data = compare(shop, "--root", "site", *WIDE)
    assert (code, data["changed"], data["through"], data["notes"]) == (0, ["index.html"], {"index.html": ["assets/styles.css"]}, [])


def test_a_large_project_and_a_clone_without_history(tmp_path, compare):
    shop = branched(write(tmp_path / "shop", {f"articles/a-long-name-for-an-article-{number}.txt": "Words." for number in range(400)}))
    write(shop, TALLER)
    commit(shop, "Taller")
    clone = tmp_path / "clone"
    git_out(tmp_path, "clone", "-q", "--depth", "1", "--branch", "change", shop.as_uri(), str(clone))
    git_out(clone, "checkout", "-q", "--detach")
    git_out(clone, "branch", "-D", "change")
    code, data = compare(clone, "team.html", *WIDE)
    assert (code, data["changed"]) == (0, []) and data["notes"][0].startswith("No remote branch, main or master is known here")
    code, data = compare(clone, "team.html", "--meant", "nothing", *WIDE)
    assert code == 2 and data["error"].endswith("A checkout in CI needs the whole history, which actions/checkout gets with fetch-depth: 0.")
    git_out(clone, "fetch", "-q", "--depth", "1", "origin", "main:refs/remotes/origin/main")
    code, data = compare(clone, "team.html", "--meant", "nothing", *WIDE)
    assert (code, data["changed"], data["stray"]) == (1, ["team.html"], ["team.html"])


def test_the_report_takes_the_place_of_nothing_but_an_earlier_one(shop, compare):
    write(shop, TALLER)
    code, data = compare(shop, "--out", ".", *WIDE)
    assert code == 2 and "holds something else, which the report could overwrite" in data["error"] and (shop / "index.html").read_text(encoding="utf-8") == SHOP["index.html"]
    assert compare(shop, "team.html", "--out", "compared", *WIDE)[0] == 0
    assert {path.name for path in (shop / "compared").iterdir()} == {".gitignore", "index.html", "pull-request.md", "team-before.png", "team-now.png"} and "compared" not in git_out(shop, "status", "--short")
    # A second run finds no page in the first one's report, not even where Git has nothing to say, and leaves none of its pictures.
    code, data = compare(shop, "--before", ".", "index.html", "terms.html", "--out", "compared", *WIDE)
    assert (code, data["same"]) == (0, ["index.html", "terms.html"]) and {path.name for path in (shop / "compared").iterdir()} == {".gitignore", "index.html", "pull-request.md"}
    assert list(compare(shop, "--before", ".", *WIDE)[1]["looked_at"]) == ["index.html", "team.html", "terms.html"]
    write(shop, {"styles.css": SHOP["styles.css"]})
    assert compare(shop, "--out", "compared", *WIDE)[1]["changed"] == [] and [path.name for path in (shop / "compared").iterdir()] == [".gitignore"]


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
    (shop / "css").mkdir()
    for folder, args, words in (
            (shop, ("css",), "css is a folder. Name the pages in it"),
            (shop, ("--before", "main", "--after", "change"), "change is no folder and no address. To look at another branch, check it out beside this one"),
            (shop, ("--meant", "a["), "--meant a[ is neither a screen here nor a CSS selector. The screens: index.html, team.html and terms.html."),
            (shop, ("--before", "nowhere"), "nowhere names no commit here."),
            (shop, ("--after", "."), "--after goes with a --before"),
            (shop, ("none.html",), "There is no none.html, neither now nor before."),
            (shop, ("http://localhost:1/",), "http://localhost:1/ shows one version only."),
            (shop, ("--width", 10), "Widths run from 200 to 3840 pixels."),
            (shop, ("--before", str(shop), "--serve", "true"), "--serve starts both versions from Git."),
            (tmp_path, (), "is in no Git repository, so say with --before where the old version is"),
            (tmp_path, ("--before", "bare", "--after", "bare"), "Found no page in ")):
        code, data = compare(folder, *args)
        assert code == 2 and words in data["error"], (args, data)


def test_the_command_starts_its_own_browser_and_answers_in_words(shop):
    write(shop, TALLER)
    done = run_raw("--pretty", "design", "compare", "team.html", "--width", "800", "--meant", "nothing", cwd=shop, timeout=120)
    if done.returncode == 126 and not os.environ.get("CI"):
        pytest.skip(done.stdout)
    assert done.returncode == 1, done.stdout + done.stderr
    assert "- 2 × button.button (such as “Invite” and “Ask”): height 40px → 48px, 8 px taller" in done.stdout
