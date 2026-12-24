"""What the tests of the design skill share: a real browser, pictures made for a test, and patience with slow machines."""
import base64
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import threading
import time

import pytest

from forge_test_helpers import load_zagrosi_module

FORGE = load_zagrosi_module()
PHONE, TABLET, LAPTOP = FORGE.design_look.VIEWS


def _running(*flags):
    try:
        with FORGE.browser.Browser(more=flags) as running:
            yield running
    except FORGE.browser.BrowserError as exc:
        # Every CI runner has Chrome, so a missing one there is a broken job, not a reason to skip.
        if os.environ.get("CI"):
            raise
        pytest.skip(str(exc))


@pytest.fixture(scope="module")
def browser():
    yield from _running()


@pytest.fixture(scope="module")
def held():
    """A browser in which `design compare` can hold a page still."""
    yield from _running(*FORGE.held_page.FLAGS)


@pytest.fixture
def compare(held, monkeypatch, capsys):
    """Runs `design compare` in this process with the browser that the tests share, and gives its exit code and its answer."""
    @contextmanager
    def crew(*_, **__):
        yield lambda jobs: [job(held) for job in jobs]

    monkeypatch.setattr(FORGE.browser, "crew", crew)

    def run(folder, *args):
        monkeypatch.chdir(folder)
        capsys.readouterr()
        code = FORGE.entrypoint.main(["design", "compare", *map(str, args)])
        return code, json.loads(capsys.readouterr().out)
    return run


@contextmanager
def server(answers):
    """A server that gives what `answers` returns for a path."""
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = answers(self.path).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html" if self.path == "/" else "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    running = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    running.daemon_threads = True
    threading.Thread(target=running.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{running.server_port}/"
    finally:
        running.shutdown()
        running.server_close()


def painted(browser, body, size=(300, 200)):
    """A small picture of some markup."""
    page = browser.page()
    try:
        page.viewport(*size)
        page.evaluate("body => { document.body.style.margin = 0; document.body.innerHTML = body; }", body)
        page.frame()
        return page.capture()
    finally:
        page.close()


def dots(browser, picture, *places):
    """The colours of a picture at some places, by decoding it in the browser."""
    page = browser.page()
    try:
        return page.evaluate("""async (data, places) => { const image = await createImageBitmap(await (await fetch(`data:image;base64,${data}`)).blob()), c = new OffscreenCanvas(image.width, image.height).getContext("2d");
          c.drawImage(image, 0, 0); return places.map(([x, y]) => [...c.getImageData(x, y, 1, 1).data].slice(0, 3)); }""", base64.b64encode(picture).decode(), places)
    finally:
        page.close()


def until(browser, holds, seconds=60):
    """Ask again until the answer holds, for a machine that draws a few frames a second; returns the last answer."""
    deadline = time.monotonic() + seconds
    while not (answer := holds()) and time.monotonic() < deadline:
        browser.listen(0.15)
    return answer
