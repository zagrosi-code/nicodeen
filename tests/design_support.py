"""What the tests of the design skill share: a real browser, pictures made for a test, and patience with slow machines."""
import base64
import os
import time

import pytest

from forge_test_helpers import load_zagrosi_module

FORGE = load_zagrosi_module()
PHONE, TABLET, LAPTOP = FORGE.design_look.VIEWS


@pytest.fixture(scope="module")
def browser():
    try:
        with FORGE.browser.Browser() as running:
            yield running
    except FORGE.browser.BrowserError as exc:
        # Every CI runner has Chrome, so a missing one there is a broken job, not a reason to skip.
        if os.environ.get("CI"):
            raise
        pytest.skip(str(exc))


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


def until(browser, holds, seconds=15):
    """Ask again until the answer holds, for a machine that draws a few frames a second; returns the last answer."""
    deadline = time.monotonic() + seconds
    while not (answer := holds()) and time.monotonic() < deadline:
        browser.listen(0.15)
    return answer
