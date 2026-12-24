"""Drive an installed Chromium-family browser over its DevTools protocol, with the standard library only.

The browser runs headless on an empty profile that is deleted afterwards, so none of the user's own sessions,
extensions or settings take part.
"""
from __future__ import annotations

import base64
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager, suppress
from fnmatch import fnmatchcase
import json
import os
from pathlib import Path
import queue
import re
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
from typing import Any
from urllib.parse import urlsplit

from ..core import child_process
from ..core.throwaway import ThrowawayFolder

# A browser named here wins; the second is the variable other tools already read.
OVERRIDES = ("NICODEEN_BROWSER", "CHROME_PATH")
MAC_APPS = ("Google Chrome", "Chromium", "Microsoft Edge", "Brave Browser")
COMMANDS = ("google-chrome-stable", "google-chrome", "chromium", "chromium-browser", "microsoft-edge-stable",
            "microsoft-edge", "brave-browser")
WINDOWS_PATHS = ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe",
                 "Chromium/Application/chrome.exe", "BraveSoftware/Brave-Browser/Application/brave.exe")
# Browsers that test tools download, by the folders and file names those tools use.
DOWNLOADS = ("chromium-*", "chrome/*", "chromium_headless_shell-*", "chrome-headless-shell/*")
EXECUTABLES = ("Google Chrome for Testing", "Chromium", "chrome", "chrome.exe", "headless_shell", "headless_shell.exe",
               "chrome-headless-shell", "chrome-headless-shell.exe")
FLAGS = ("--headless=new", "--remote-debugging-port=0", "--no-first-run", "--no-default-browser-check",
         "--disable-extensions", "--disable-background-networking", "--disable-component-update", "--disable-sync",
         "--disable-default-apps", "--disable-breakpad", "--disable-dev-shm-usage", "--disable-background-timer-throttling",
         "--disable-renderer-backgrounding", "--disable-features=Translate,MediaRouter", "--mute-audio",
         "--hide-scrollbars", "--force-color-profile=srgb", "--password-store=basic", "--use-mock-keychain",
         "--enable-unsafe-swiftshader")
START_SECONDS = 30.0
CALL_SECONDS = 60.0
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # On Windows, closing the terminal would take the watcher along with it.
BLUNDERS = {"TypeError", "ReferenceError", "SyntaxError", "RangeError", "URIError", "EvalError"}  # Nobody throws these to say that a server failed.
QUIET_SECONDS = 0.25  # No request for this long counts as a page that has finished loading.
PASSING = {"net::ERR_NETWORK_CHANGED", "net::ERR_NO_BUFFER_SPACE", "net::ERR_INSUFFICIENT_RESOURCES"}  # Docker has started, or the computer is busy.
# Waits for this program to end, however it ends, then stops the browser it left behind.
WATCH = """import os, shutil, signal, subprocess, sys, time
if not sys.stdin.buffer.read():
    pid = int(sys.argv[1])
    try:
        if os.name == "nt":
            system = os.environ.get("SystemRoot", "C:/Windows")
            subprocess.run([os.path.join(system, "System32", "taskkill.exe"), "/T", "/F", "/PID", str(pid)], capture_output=True)
        else:
            os.killpg(pid, signal.SIGKILL)
    except OSError:
        pass
    for _ in range(20):  # Windows lets go of a stopped program's files a moment later.
        shutil.rmtree(sys.argv[2], ignore_errors=True)
        if not os.path.exists(sys.argv[2]):
            break
        time.sleep(.1)"""


# The share of a screen that differs between two pictures of it. The same page drawn twice may differ by a shade here and there.
CHANGED = """async (...pngs) => {
  const [a, b] = await Promise.all(pngs.map(async png => { const image = await createImageBitmap(new Blob([Uint8Array.from(atob(png), c => c.charCodeAt(0))])), pen = new OffscreenCanvas(360, 225).getContext("2d", {willReadFrequently: true});
    pen.imageSmoothingQuality = "high"; pen.drawImage(image, 0, 0, 360, 225); return pen.getImageData(0, 0, 360, 225).data; }));
  let changed = 0;
  for (let i = 0; i < a.length; i += 4) if (Math.max(Math.abs(a[i] - b[i]), Math.abs(a[i + 1] - b[i + 1]), Math.abs(a[i + 2] - b[i + 2])) > 10) changed++;
  return changed / (a.length / 4);
}"""


class BrowserError(OSError):
    """The browser could not be found, started or driven; never a verdict on the page."""


class Unreachable(BrowserError):
    """The browser is well, but nothing answers at the page's address."""


def confined() -> None:
    """A host may run commands in a sandbox that refuses both the port a page is served from and the browser itself. Say so before either fails in its own words."""
    try:
        with socket.socket() as port:
            port.bind(("127.0.0.1", 0))
    except PermissionError as exc:
        raise BrowserError("This shell may open neither a port nor a browser, as in the sandbox some hosts run commands in. Run the same command outside it: "
                           "in Codex, ask for escalated permissions.") from exc


def _downloaded() -> list[Path]:
    """Browsers in the caches of Playwright and Puppeteer, newest first."""
    home = Path.home()
    caches = [Path(os.environ["PLAYWRIGHT_BROWSERS_PATH"])] if os.environ.get("PLAYWRIGHT_BROWSERS_PATH") else []
    caches += [home / "Library/Caches/ms-playwright", home / ".cache/ms-playwright", home / ".cache/puppeteer"]
    if local := os.environ.get("LOCALAPPDATA"):
        caches.append(Path(local, "ms-playwright"))

    def version(folder: Path) -> list[int]:
        return [int(part) for part in re.findall(r"\d+", folder.name)]

    found = []
    for pattern in DOWNLOADS:
        folders = sorted((folder for cache in caches for folder in cache.glob(pattern)), key=version, reverse=True)
        found += [path for folder in folders for path in folder.rglob("*") if path.name in EXECUTABLES and path.is_file()]
    return found


def locate(explicit: str | None = None) -> Path:
    """The browser to run: the one named, else an installed one, else one a test tool downloaded."""
    for source, value in (("--browser", explicit), *((name, os.environ.get(name)) for name in OVERRIDES)):
        if value:
            path = shutil.which(value) or value
            if not Path(path).is_file():
                raise BrowserError(f"{source} names no browser: {value}")
            return Path(path)
    if sys.platform == "darwin":
        installed = [root / f"{name}.app/Contents/MacOS/{name}" for name in MAC_APPS
                     for root in (Path("/Applications"), Path.home() / "Applications")]
    elif os.name == "nt":
        roots = [os.environ[name] for name in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA") if os.environ.get(name)]
        installed = [Path(root, path) for path in WINDOWS_PATHS for root in roots]
    else:
        installed = [Path(path) for name in COMMANDS if (path := shutil.which(name))]
    for path in installed:
        if path.is_file():
            return path
    if downloaded := _downloaded():
        return downloaded[0]
    raise BrowserError("No Chromium-family browser found. Install Chrome, Chromium, Edge or Brave, or name one with "
                       f"--browser or {OVERRIDES[0]}.")


def _meant(url: str, pattern: str) -> bool:
    """Whether a pattern such as `*/api/orders*` stands for an address, as the browser reads it: brackets are only brackets."""
    return fnmatchcase(url, pattern.replace("[", "[[]"))


class _Socket:
    """The part of a WebSocket client (RFC 6455) that DevTools needs: text messages, whole or in fragments."""

    def __init__(self, port: int, path: str):
        self._socket = socket.create_connection(("127.0.0.1", port), timeout=START_SECONDS)
        self._buffer, self._parts = bytearray(), bytearray()
        key = base64.b64encode(secrets.token_bytes(16)).decode()
        self._socket.sendall((f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\n"
                              f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        while (end := self._buffer.find(b"\r\n\r\n")) < 0:
            self._fill()
        status = bytes(self._buffer[:end]).split(b"\r\n", 1)[0]
        del self._buffer[:end + 4]
        if b" 101 " not in status:
            raise BrowserError(f"The browser refused the DevTools connection: {status.decode('latin-1')}")

    def _fill(self) -> None:
        chunk = self._socket.recv(1 << 20)
        if not chunk:
            raise BrowserError("The browser closed the DevTools connection.")
        self._buffer += chunk

    def _frame(self) -> tuple[int, bytes]:
        """The next frame's first byte and its data. Nothing leaves the buffer before all of it is there, so a wait may end halfway."""
        while True:
            size, start = (self._buffer[1] & 0x7F if len(self._buffer) > 1 else -1), 2
            if size > 125:
                start = 4 if size == 126 else 10
                size = int.from_bytes(self._buffer[2:start], "big") if len(self._buffer) >= start else -1
            if 0 <= size <= len(self._buffer) - start:
                first, data = self._buffer[0], bytes(self._buffer[start:start + size])
                del self._buffer[:start + size]
                return first, data
            self._fill()

    def send(self, text: str) -> None:
        data, mask = text.encode(), secrets.token_bytes(4)
        size = len(data)
        length = (bytes([0x80 | size]) if size < 126 else b"\xfe" + struct.pack(">H", size) if size < 1 << 16
                  else b"\xff" + struct.pack(">Q", size))
        pad = (mask * (size // 4 + 1))[:size]
        masked = (int.from_bytes(data, "big") ^ int.from_bytes(pad, "big")).to_bytes(size, "big")
        self._socket.settimeout(CALL_SECONDS)  # Not what was left of the last wait: half a message would end the conversation.
        self._socket.sendall(b"\x81" + length + mask + masked)

    def receive(self, deadline: float) -> str:
        while True:
            self._socket.settimeout(max(deadline - time.monotonic(), 0.001))
            first, data = self._frame()
            kind = first & 0x0F
            if kind == 8:
                raise BrowserError("The browser closed the DevTools connection.")
            if kind > 8:  # A ping or pong; the browser drops nobody for a missing answer on a local socket.
                continue
            self._parts += data
            if first & 0x80:
                text, self._parts = self._parts.decode(), bytearray()
                return text

    def close(self) -> None:
        """Wake a thread that waits for the browser, which closing alone would leave waiting. The last one to hold the socket frees it."""
        with suppress(OSError):
            self._socket.shutdown(socket.SHUT_RDWR)


def _profile_home(browser: Path) -> str | None:
    """Ubuntu's packaged browser has a /tmp of its own, so its profile must lie in a folder both sides see."""
    common = Path.home() / "snap" / browser.name / "common"
    return str(common) if (str(browser).startswith("/snap/") or str(browser.resolve()).startswith("/snap/")) and common.is_dir() else None


class Browser:
    """One headless browser for the length of a `with` block."""

    def __init__(self, explicit: str | None = None, more: Iterable[str] = ()):
        confined()
        self.path = locate(explicit)
        self._profile = ThrowawayFolder(prefix="nicodeen-browser-", dir=_profile_home(self.path))
        self._next = 0
        self.events: list[dict[str, Any]] = []
        self._answers: dict[str | None, dict[str, Any]] = {}  # By page, or for whoever asks.
        self._refused: dict[str | None, dict[str, int]] = {}  # Mock errors actually served, by page and address.
        self._since: dict[str | None, float] = {}  # When the first of them was, by page.
        self._held: set[str] = set()  # Requests a state leaves without an answer.
        self._socket: _Socket | None = None
        self._lab: Page | None = None
        flags = [*FLAGS, *more, f"--user-data-dir={self._profile.name}"]
        if sys.platform == "darwin":
            flags.append("--use-angle=metal")  # Some builds fall back to the processor when headless.
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            flags.append("--no-sandbox")  # Chromium refuses to start as root, the only user in many containers.
        try:
            self._process = subprocess.Popen([str(self.path), *flags, "about:blank"], stdin=subprocess.DEVNULL,
                                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                             start_new_session=os.name == "posix", creationflags=HIDDEN)
        except OSError as exc:
            self._profile.cleanup()
            raise BrowserError(f"Cannot start {self.path}: {exc}") from exc
        self._watch: subprocess.Popen | None = None
        try:
            self._watch = subprocess.Popen([sys.executable, "-I", "-c", WATCH, str(self._process.pid), self._profile.name], stdin=subprocess.PIPE,
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=os.name == "posix", creationflags=HIDDEN)
            self._socket = _Socket(*self._address())
        except BaseException:
            self.close()
            raise

    def _address(self) -> tuple[int, str]:
        """The port and path the browser writes once it listens."""
        file, deadline = Path(self._profile.name, "DevToolsActivePort"), time.monotonic() + START_SECONDS
        while time.monotonic() < deadline:
            try:
                port, path = file.read_text(encoding="ascii").splitlines()
                return int(port), path
            except (OSError, ValueError):  # Not written yet, or not whole.
                if self._process.poll() is not None:
                    raise BrowserError(f"{self.path} exited with code {self._process.returncode} at start.") from None
                time.sleep(0.02)
        raise BrowserError(f"{self.path} did not start within {START_SECONDS:.0f} seconds.")

    def __enter__(self) -> Browser:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _receive(self, deadline: float) -> dict[str, Any]:
        assert self._socket is not None
        try:
            message = json.loads(self._socket.receive(deadline))
        except TimeoutError:
            raise
        except OSError as exc:
            raise exc if isinstance(exc, BrowserError) else BrowserError(f"Lost the browser: {exc}") from exc
        if message.get("method") == "Page.javascriptDialogOpening":  # A page's dialog blocks every later call.
            self._send("Page.handleJavaScriptDialog", {"accept": False}, message.get("sessionId"))
        elif message.get("method") == "Fetch.requestPaused" and message.get("sessionId") in self._answers:
            self._reply(message["params"], message.get("sessionId"))
        return message

    def answer(self, answers: dict[str, Any], session: str | None = None) -> None:
        """Answer requests whose address matches a pattern, such as `*/api/orders*`, in place of the server: with an error status, with some JSON, `never`, or, for `read`, only those that would change something.
        Without a session it is for whoever asks in a page that opens afterwards: its frames, its workers, a window it opens, and what it sends while it closes."""
        self._answers[session] = answers
        self.call("Fetch.enable", {"patterns": [{"urlPattern": pattern} for pattern in answers]}, session)

    def _reply(self, request: dict[str, Any], session: str | None) -> None:
        """Answer a request the way the page's situation says: an error, some JSON, or nothing at all."""
        answer = next((answer for pattern, answer in self._answers[session].items() if _meant(request["request"]["url"], pattern)), None)
        asks = {name.lower(): value for name, value in request["request"].get("headers", {}).items()}
        if answer is not None and request["request"]["method"] == "OPTIONS" and "access-control-request-method" in asks:
            answer = {"json": {}}  # Whether it may ask at all; the request itself comes next, and gets the answer.
        elif answer == "read":  # Nothing is written, and the page is told that it was.
            answer = None if request["request"]["method"] in ("GET", "HEAD", "OPTIONS") else {"json": {}}
        if answer is None:
            self._send("Fetch.continueRequest", {"requestId": request["requestId"]}, session)
        elif answer == "never":
            self._held.add(request.get("networkId", ""))
        else:
            status, body = (answer, {}) if isinstance(answer, int) else (200, answer["json"])
            if status >= 400:
                self._refused.setdefault(session, {})[request["request"]["url"]] = status
                self._since.setdefault(session, time.time() * 1000)
            self._send("Fetch.fulfillRequest", {
                "requestId": request["requestId"], "responseCode": status, "body": base64.b64encode(json.dumps(body).encode()).decode(),
                # An API at another address, asked with the visitor's cookies, must allow this very page by its name.
                "responseHeaders": [{"name": name, "value": value} for name, value in {
                    "Content-Type": "application/json", "Access-Control-Allow-Origin": asks.get("origin", "*"), "Access-Control-Allow-Credentials": "true",
                    "Access-Control-Allow-Methods": asks.get("access-control-request-method", "*"),
                    "Access-Control-Allow-Headers": asks.get("access-control-request-headers", "*")}.items()]}, session)

    def _send(self, method: str, params: dict[str, Any], session: str | None) -> int:
        assert self._socket is not None
        self._next += 1
        self._socket.send(json.dumps({"id": self._next, "method": method, "params": params,
                                      **({"sessionId": session} if session else {})}))
        return self._next

    def call(self, method: str, params: dict[str, Any] | None = None, session: str | None = None,
             seconds: float = CALL_SECONDS) -> dict[str, Any]:
        number, deadline = self._send(method, params or {}, session), time.monotonic() + seconds
        while True:
            try:
                message = self._receive(deadline)
            except TimeoutError:
                raise BrowserError(f"{method} did not finish within {seconds:.0f} seconds.") from None
            if message.get("id") == number:
                if "error" in message:
                    raise BrowserError(f"{method}: {message['error'].get('message', message['error'])}")
                return message["result"]
            if "method" in message:
                self.events.append(message)

    def listen(self, seconds: float) -> None:
        """Collect events for a while."""
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                message = self._receive(deadline)
            except TimeoutError:
                return
            if "method" in message:
                self.events.append(message)

    def page(self) -> Page:
        return Page(self)

    def lab(self) -> Page:
        """A blank page that stays open, to work on pictures in. A window costs more than what most of them need."""
        self._lab = self._lab or Page(self)
        return self._lab

    def close(self) -> None:
        """Stop the browser at once: nothing on its throwaway profile is worth the seconds an orderly exit takes."""
        if self._socket is not None:
            self._socket.close()
            self._socket = None
        try:
            child_process._terminate(self._process)
            if self._watch is not None:
                # A timed-out tree stop can leave Chrome alive. EOF asks the watchdog to retry it.
                stopped = self._process.poll() is not None
                try:
                    self._watch.communicate(b"done" if stopped else b"", timeout=5)
                except (OSError, subprocess.TimeoutExpired):
                    self._watch.kill()
                    self._watch.wait(timeout=5)
            if self._process.poll() is None:
                self._process.kill()
                self._process.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise BrowserError(f"Could not finish stopping the browser: {exc}") from exc
        finally:
            self._profile.cleanup()


def _calls(function: str, args: Iterable[Any]) -> str:
    """The source of a call to a JavaScript function."""
    return f"({function})({','.join(json.dumps(arg) for arg in args)})"


class Page:
    """One window with storage of its own, as for a first visit, and the viewport and media features it was given."""

    def __init__(self, browser: Browser):
        self.browser = browser
        self._context = browser.call("Target.createBrowserContext", {"disposeOnDetach": True})["browserContextId"]
        browser.call("Browser.setDownloadBehavior", {"behavior": "deny", "browserContextId": self._context})
        # Its own window: a tab behind another one draws no frames.
        self.target = browser.call("Target.createTarget", {"url": "about:blank", "newWindow": True,
                                                           "browserContextId": self._context})["targetId"]
        self.session = browser.call("Target.attachToTarget", {"targetId": self.target, "flatten": True})["sessionId"]
        self._others: list[str] = []  # Frames of other sites, once the page is contained.
        for domain in ("Page", "Runtime", "Network", "Log"):
            self.call(f"{domain}.enable")
        self.call("Emulation.setFocusEmulationEnabled", {"enabled": True})
        self.media()

    def call(self, method: str, params: dict[str, Any] | None = None, seconds: float = CALL_SECONDS) -> dict[str, Any]:
        return self.browser.call(method, params, self.session, seconds)

    def close(self) -> None:
        self.browser.call("Target.disposeBrowserContext", {"browserContextId": self._context})
        gone = {self.session, *self._others}
        if None in self.browser._answers:
            self.browser.listen(0.2)  # A page may still send something as it goes.
            self.browser.call("Fetch.disable")
            gone.add(None)
        for session in gone:
            for kept in (self.browser._answers, self.browser._refused, self.browser._since):
                kept.pop(session, None)
        self.browser.events = [event for event in self.browser.events if event.get("sessionId") not in gone]

    def everywhere(self, function: str, *args: Any) -> None:
        """Call a JavaScript function in the page and each of its frames, also those of another site, which the browser keeps apart."""
        source = _calls(function, args)

        def inside(session: str) -> None:
            self.browser.call("Runtime.enable", session=session)
            self.browser.call("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": False, "flatten": True, "filter": [{"type": "iframe"}]}, session)
            told = [event for event in self.browser.events if event.get("sessionId") == session]
            for context in [event["params"]["context"] for event in told if event["method"] == "Runtime.executionContextCreated"]:
                if context["auxData"].get("isDefault"):
                    with suppress(BrowserError):  # The frame may be gone by now.
                        self.browser.call("Runtime.evaluate", {"expression": source, "contextId": context["id"]}, session)
            for frame in [event["params"]["sessionId"] for event in told if event["method"] == "Target.attachedToTarget"]:
                self._others.append(frame)
                with suppress(BrowserError):
                    inside(frame)

        inside(self.session)

    def before(self, function: str, *args: Any) -> None:
        """Call a JavaScript function in every page opened from now on, ahead of the page's own scripts."""
        self.call("Page.addScriptToEvaluateOnNewDocument", {"source": _calls(function, args)})

    def viewport(self, width: int, height: int, *, touch: bool = False, scale: float = 1) -> None:
        self.call("Emulation.setDeviceMetricsOverride",
                  {"width": width, "height": height, "deviceScaleFactor": scale, "mobile": touch})
        self.call("Emulation.setTouchEmulationEnabled", {"enabled": touch, "maxTouchPoints": 5 if touch else 1})

    def media(self, *, dark: bool = False, still: bool = False) -> None:
        """The dark colour scheme, or less motion. Both are off unless asked for, whatever this computer is set to."""
        self.call("Emulation.setEmulatedMedia", {"features": [
            {"name": "prefers-color-scheme", "value": "dark" if dark else "light"},
            {"name": "prefers-reduced-motion", "value": "reduce" if still else "no-preference"}]})

    def events(self, *methods: str) -> list[dict[str, Any]]:
        return [event["params"] for event in self.browser.events
                if event.get("sessionId") == self.session and event["method"] in methods]

    def open(self, url: str, seconds: float = 30) -> None:
        """Load a page and wait for its load event, its fonts and a pause in its requests, up to `seconds`."""
        deadline = time.monotonic() + seconds
        while True:
            self.browser.events = [event for event in self.browser.events if event.get("sessionId") != self.session]
            self.browser._refused.pop(self.session, None)
            self.browser._since.pop(self.session, None)
            error = self.call("Page.navigate", {"url": url}, seconds).get("errorText")
            if error not in PASSING or time.monotonic() > deadline:
                break
            self.browser.listen(QUIET_SECONDS)  # Until Chrome has shown its own page about the error.
        if error:
            raise Unreachable(f"Cannot open {url}: {error}. Is its server running?")
        while not self.events("Page.loadEventFired") and time.monotonic() < deadline:
            self.browser.listen(0.05)
        self.quiet(deadline)
        # A typeface that never comes must not hold up everything else.
        self.evaluate("most => Promise.race([document.fonts.ready, new Promise(done => setTimeout(done, most))]).then(() => 0)", max(0, deadline - time.monotonic()) * 1000)
        self.frame()

    def wait(self, seconds: float) -> None:
        """Let the page go on for a while."""
        self.browser.listen(seconds)

    def frame(self) -> None:
        """Wait for the page to draw what the last call changed."""
        self.evaluate("() => new Promise(done => { requestAnimationFrame(() => requestAnimationFrame(done)); "
                      "setTimeout(done, 500); })")

    def waiting(self) -> set[str]:
        """The requests that are still open. Streams do not count, nor do frames of other sites and the scripts of workers,
        whose end is told elsewhere, nor requests that are meant to go unanswered."""
        asked = {item["requestId"] for item in self.events("Network.requestWillBeSent")
                 if item.get("type") not in ("EventSource", "WebSocket", "Ping", "Media")
                 and not (item.get("type") == "Script" and item.get("loaderId") == "")
                 and (item.get("type") != "Document" or item.get("frameId") == self.target)}
        ended = {item["requestId"] for item in self.events("Network.loadingFinished", "Network.loadingFailed")}
        # A script may leave an answer half read, and then it never ends: its first words are enough.
        begun = {item["requestId"] for item in self.events("Network.responseReceived") if item.get("type") in ("Fetch", "XHR")}
        return asked - ended - begun - self.browser._held

    def quiet(self, deadline: float) -> None:
        """Wait until no request has been open for a moment, or the deadline."""
        while time.monotonic() < deadline:
            waiting, before = self.waiting(), len(self.browser.events)
            self.browser.listen(QUIET_SECONDS)
            if not waiting and not any(event["method"] == "Network.requestWillBeSent"
                                             for event in self.browser.events[before:]):
                return

    def evaluate(self, function: str, *args: Any, seconds: float = CALL_SECONDS, tools: bool = False) -> Any:
        """Call a JavaScript function in the page with JSON arguments and return its JSON result. With `tools` it may ask what the console can, such as who listens for a click."""
        return self._evaluate(function, args, seconds, includeCommandLineAPI=tools)

    def _evaluate(self, function: str, args: Iterable[Any], seconds: float = CALL_SECONDS, **options: Any) -> Any:
        result = self.call("Runtime.evaluate", {"expression": _calls(function, args), "awaitPromise": True, "returnByValue": True, "userGesture": True, **options}, seconds)
        if details := result.get("exceptionDetails"):
            raise BrowserError("Script error in the page: "
                               + str(details.get("exception", {}).get("description") or details.get("text"))[:500])
        return result["result"].get("value")

    def capture(self, box: tuple[float, float, float, float] | None = None, *, kind: str = "png",
                transparent: bool = False, small: bool = False, scale: float = 1) -> bytes:
        """An image of the viewport, or of a box given as x, y, width and height from the top of the page, `scale` pixels to one of the page.
        A PNG that is written to a file is worth the time that makes it `small`; one that is only read comes several times faster without."""
        params: dict[str, Any] = {"format": kind, **({"quality": 84} if kind != "png" else {"optimizeForSpeed": not small})}
        if box:
            x, y, width, height = box
            params |= {"clip": {"x": x, "y": y, "width": width, "height": height, "scale": scale}, "captureBeyondViewport": True}
        elif scale != 1:
            seen = self.call("Page.getLayoutMetrics")["cssVisualViewport"]
            params["clip"] = {"x": seen["pageX"], "y": seen["pageY"], "width": seen["clientWidth"], "height": seen["clientHeight"], "scale": scale * seen["scale"]}
        if transparent:
            self.call("Emulation.setDefaultBackgroundColorOverride", {"color": {"r": 0, "g": 0, "b": 0, "a": 0}})
        try:
            return base64.b64decode(self.call("Page.captureScreenshot", params)["data"])
        finally:
            if transparent:
                self.call("Emulation.setDefaultBackgroundColorOverride", {})

    def changed(self, before: bytes, after: bytes) -> float:
        """How much of the screen differs between two pictures of it, from 0 to 1."""
        return self.evaluate(CHANGED, *(base64.b64encode(picture).decode() for picture in (before, after)))

    def press(self, key: str, code: int, held: int = 0) -> None:
        """Press a key by its name, with others held. Enter, Space and characters also type, which a form or a button waits for."""
        text = "" if held & ~8 else {"Enter": "\r", "Space": " "}.get(key, key if len(key) == 1 else "")
        name = f"Key{key.upper()}" if len(key) == 1 and key.isalpha() else f"Digit{key}" if key.isdigit() else key
        code = code if len(key) > 1 or key.isascii() and key.isalnum() else 0  # The number of a full stop, taken for a key, is Delete.
        details = {"key": " " if key == "Space" else key, "code": name, "windowsVirtualKeyCode": code, "modifiers": held}
        self.call("Input.dispatchKeyEvent", {"type": "keyDown" if text else "rawKeyDown", **details, **({"text": text} if text else {})})
        self.call("Input.dispatchKeyEvent", {"type": "keyUp", **details})

    def drag(self, start: dict[str, float], end: dict[str, float], *, finger: bool = False, keep: bool = False) -> None:
        """Press at one place, move to another in small steps and let go there, or `keep` it in the hand. A finger rests first, as it must where a touch may also scroll."""
        def at(share: float) -> dict[str, float]:
            return {axis: start[axis] + (end[axis] - start[axis]) * share for axis in ("x", "y")}

        def touch(kind: str, *points: dict[str, float]) -> None:
            self.call("Input.dispatchTouchEvent", {"type": kind, "touchPoints": points})

        def mouse(kind: str, share: float, **more: Any) -> None:
            self.call("Input.dispatchMouseEvent", {"type": kind, **at(share), "button": "left", **more})

        if finger:
            touch("touchStart", at(0))
            self.wait(0.7)
        else:
            mouse("mouseMoved", 0, button="none")
            mouse("mousePressed", 0, clickCount=1)
        for step in range(1, 13):
            if finger:
                touch("touchMove", at(step / 12))
            else:
                mouse("mouseMoved", step / 12, buttons=1)
        if keep:
            return
        if finger:
            touch("touchEnd")
        else:
            mouse("mouseReleased", 1, clickCount=1)

    def point(self, x: float, y: float, *, click: bool = False) -> None:
        """Move the pointer to a viewport position, and click there when asked."""
        self.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
        for kind in ("mousePressed", "mouseReleased") if click else ():
            self.call("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "button": "left", "clickCount": 1})

    def problems(self) -> list[str]:
        """What a developer console would show since the page opened: exceptions, errors and requests that failed unasked."""
        found = []
        refused = self.browser._refused.get(self.session, {})
        for item in self.events("Runtime.exceptionThrown"):
            details = item["exceptionDetails"]
            found.append("Uncaught: " + str(details.get("exception", {}).get("description") or details["text"]).split("\n")[0])
        resources = {urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1] for url in refused} - {""}
        for item in self.events("Runtime.consoleAPICalled"):
            if item["type"] != "error":
                continue
            # A later console error can still be unrelated. Match the status, an error that was thrown on purpose, or a labelled one for a failed resource.
            if item["timestamp"] >= self.browser._since.get(self.session, float("inf")):
                args = item["args"]
                if any(arg["type"] == "number" and arg.get("value") in refused.values() for arg in args):
                    continue
                if any(arg.get("subtype") == "error" and arg.get("className") not in BLUNDERS for arg in args):
                    continue
                if any(arg.get("subtype") == "error" for arg in args) and any(
                        arg["type"] == "string" and arg.get("value") in resources for arg in args):
                    continue
            found.append("Console: " + " ".join(str(arg.get("value", arg.get("description", ""))) for arg in item["args"]))
        for item in self.events("Log.entryAdded"):
            url = item["entry"].get("url", "")
            # The browser itself asks for an icon, and a state that answers with an error means that request to fail.
            if item["entry"]["level"] == "error" and not url.endswith("/favicon.ico") and url not in refused:
                found.append(item["entry"]["text"] + (f" ({url})" if url and urlsplit(url).scheme != "data" else ""))
        return [text[:300] for text in dict.fromkeys(found)]


@contextmanager
def crew(explicit: str | None = None, most: int = 4, more: Iterable[str] = ()) -> Iterator[Callable[[Iterable[Callable[[Browser], Any]]], list[Any]]]:
    """Browsers that share a list of jobs, because nearly all of the work is waiting for a page. One starts when a job finds none idle.
    The answers keep the jobs' order."""
    idle: queue.SimpleQueue[Browser] = queue.SimpleQueue()
    turn, leaving, more = threading.Lock(), False, tuple(more)

    def start() -> Browser:
        own = Browser(explicit, more)
        with turn:
            if not leaving:
                return running.enter_context(own)
        own.close()
        raise BrowserError("The browsers were closed while this one started.")

    def work(job: Callable[[Browser], Any]) -> Any:
        try:
            own = idle.get_nowait()
        except queue.Empty:
            own = start()
        try:
            return job(own)
        finally:
            idle.put(own)

    # Leaving early closes the browsers first, which frees the threads that wait for them.
    with ThreadPoolExecutor(max(1, min(most, os.cpu_count() or 1))) as pool, ExitStack() as running:
        try:
            yield lambda jobs: list(pool.map(work, jobs))
        finally:
            with turn:
                leaving = True
