"""Browser stress must read the first frames. Portfolio comparisons are advisory."""
import json
import os

import pytest

from forge_test_helpers import run_raw

if os.name == "nt" and os.environ.get("PYTEST_XDIST_WORKER"):
    pytestmark = pytest.mark.xdist_group(name="design-cli")


def test_scroll_before_settling_catches_a_transient_collision(tmp_path):
    page = tmp_path / "index.html"
    page.write_text("""<!doctype html><style>body{height:3000px} h1,h2{position:fixed;top:0;left:0;margin:0}
    h2{top:200px;transition:color 1s}</style><h1>Season tickets</h1><h2>Autumn fares</h2>
    <script>addEventListener('scroll', () => {document.querySelector('h2').style.top = scrollY ? '0' : '200px'})</script>""")
    done = run_raw("design", "stress", str(page), timeout=100)
    report = json.loads(done.stdout)
    assert done.returncode == 1 and any(row["rule"] == "overlap" for row in report["findings"]), done.stdout + done.stderr
    assert {frame["phase"] for frame in report["frames"]} >= {"early", "reverse", "resize"}
    assert [frame["width"] for frame in report["frames"]] == [390, 390, 390, 390, 820, 820]
    page.write_text("<h1>Season tickets</h1><p>One destination</p>")
    normal = run_raw("design", "stress", str(page), timeout=100)
    assert normal.returncode == 0 and json.loads(normal.stdout)["frames"], normal.stdout


def test_six_live_briefs_find_same_layout_even_if_copy_differs(tmp_path):
    pages = []
    for i in range(6):
        path = tmp_path / f"{i}.html"
        path.write_text(f"<body style='background:{'black' if i == 5 else 'white'}'><h1>Book {i}</h1></body>")
        pages.append(str(path))
    done = run_raw("design", "diversity", *pages, "--prefer", "enterprise", timeout=180)
    assert done.returncode == 0, done.stdout + done.stderr
    report = json.loads(done.stdout)
    assert len(report["pairs"]) == 15 and report["preference"] == "enterprise"
    assert any(row["similar"] for row in report["pairs"])
    assert not all(row["similar"] for row in report["pairs"])


@pytest.mark.parametrize("action", ["stress", "diversity"])
def test_error_response_never_counts_as_a_rendered_design(tmp_path, action):
    from forge_test_helpers import load_zagrosi_module

    with load_zagrosi_module().design._site(tmp_path) as site:
        urls = [site + "/missing.html"]
        if action == "diversity":
            (tmp_path / "index.html").write_text("<h1>Books</h1>")
            urls.extend([site + "/index.html"] * 5)
        done = run_raw("design", action, *urls, timeout=100)
        report = json.loads(done.stdout)
        assert done.returncode != 0 and "404" in report.get("error", ""), done.stdout
        assert "frames" not in report and "pairs" not in report
