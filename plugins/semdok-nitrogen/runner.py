"""Isolated browser controller for Semdok Harness."""
import http.client
import io
import json
import os
import re
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image, ImageColor
from playwright.sync_api import sync_playwright

PRACTICE = Path(__file__).with_name("practice.html").resolve().as_uri()
INIT = """
(() => {
  let canvas, active = false, stopped = false
  window.addEventListener('pointerdown', e => {
    if (!e.isTrusted) return
    if (active && e.target !== canvas) stopped = true
    if (!active) canvas = e.target instanceof HTMLCanvasElement ? e.target : null
  }, true)
  window.addEventListener('keydown', e => {
    if (!e.isTrusted) return
    if (e.key === 'Escape') stopped = true
    if (e.key === 'F8' && canvas && !stopped) {
      e.preventDefault()
      active = true
    }
  }, true)
  window.addEventListener('blur', () => { if (active) stopped = true })
  Object.defineProperty(window, '__semdokGame', {value: () => stopped ? 'stop' : active ? canvas : null})
})()
"""


def movement(x, y, buttons, layout):
    """Map directional inputs and two face buttons, omitting menu controls."""
    left, right, up, down = ("a", "d", "w", "s") if layout == "wasd" else (
        "ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown")
    keys = set()
    for axis, negative, positive, low, high in [
        (x, "DPAD_LEFT", "DPAD_RIGHT", left, right),
        (y, "DPAD_UP", "DPAD_DOWN", up, down),
    ]:
        if negative in buttons or axis < -0.35:
            keys.add(low)
        elif positive in buttons or axis > 0.35:
            keys.add(high)
    if "SOUTH" in buttons:
        keys.add("Space")
    if "EAST" in buttons:
        keys.add("x")
    return keys


def paddle_direction(pixels, color):
    """Separate a bottom paddle from a small ball below the brick rows."""
    paddle, ball = [], []
    for y in range(38, 108):
        row = [x for x in range(192) if all(abs(a-b) < 30 for a, b in zip(pixels[y*192+x], color))]
        if y >= 105 and len(row) >= 14:
            paddle.extend(row)
        elif y < 105 and 2 <= len(row) <= 11:
            ball.extend(row)
    if not paddle or not ball:
        return 0
    delta = sum(ball)/len(ball) - sum(paddle)/len(paddle)
    return 0 if abs(delta) <= 8 else (1 if delta > 0 else -1)


def track(image, colors):
    """Find a paddle and ball, or the centers of two contrasting sprites."""
    image = image.convert("RGB").resize((192, 108), Image.Resampling.NEAREST)
    centers = []
    pixels = image.get_flattened_data() if hasattr(image, "get_flattened_data") else image.getdata()
    if colors[0] == colors[1]:
        return paddle_direction(pixels, colors[0])
    for color in colors:
        indices = [i % 192 for i, (r, g, b) in enumerate(pixels)
                   if abs(r-color[0]) < 30 and abs(g-color[1]) < 30 and abs(b-color[2]) < 30]
        if not indices:
            return 0
        centers.append(sum(indices) / len(indices))
    delta = centers[1] - centers[0]
    return 0 if abs(delta) < 6 else (1 if delta > 0 else -1)


def predict(image, token, reset):
    image.thumbnail((1280, 1280))
    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, "JPEG", quality=90)
    conn = http.client.HTTPConnection("127.0.0.1", 5587, timeout=10)
    try:
        conn.request("POST", "/predict", buffer.getvalue(), {
            "Authorization": "Bearer " + token, "X-Reset": str(int(reset)),
            "Content-Type": "image/jpeg"})
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError(f"NitroGen returned HTTP {response.status}. Check the token and GPU log.")
        chunk = json.loads(response.read(65536))
        if not isinstance(chunk, list) or not 1 <= len(chunk) <= 16:
            raise ValueError("Invalid NitroGen action count")
        return chunk
    except OSError as error:
        raise RuntimeError("NitroGen unavailable on port 5587. Start bridge.py or check your tunnel.") from error
    finally:
        conn.close()


def select_canvas(page, ready, cancel):
    deadline = time.monotonic() + ready
    while time.monotonic() < deadline and not cancel.is_set() and not page.is_closed():
        for frame in page.frames:
            if frame.is_detached():
                continue
            state = frame.evaluate("() => {const s=window.__semdokGame?.();return s==='stop'?'stop':s?'ready':''}")
            if state == "stop":
                return None
            if state == "ready":
                return frame.evaluate_handle("window.__semdokGame()").as_element()
        page.wait_for_timeout(80)
    if cancel.is_set() or page.is_closed():
        return None
    raise RuntimeError("No canvas selected. Click inside the game canvas and press F8.")


def run(options, cancel, *, headless=False, setup=None):
    mode = options["mode"]
    if mode == "polytrack":
        from polytrack import race
        return race(options, cancel)
    if mode not in ("practice", "track", "nitrogen"):
        raise ValueError("Unknown controller")
    practice = mode == "practice"
    url = PRACTICE if practice else options["url"]
    parsed = urlsplit(url)
    if not practice and (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password):
        raise ValueError("Only HTTPS game URLs without credentials are supported")
    token = os.environ.get("SEMDOK_NITROGEN_TOKEN", "")
    if mode == "nitrogen" and (len(token) < 24 or not token.isascii()):
        raise ValueError("Set SEMDOK_NITROGEN_TOKEN and start bridge.py first.")
    colors = ["#4debd5", "#ffbe55"] if practice else [options.get("player"), options.get("target")]
    if mode != "nitrogen":
        if not all(re.fullmatch("#[0-9a-fA-F]{6}", color or "") for color in colors):
            raise ValueError("Tracking requires player and target colors in #RRGGBB format.")
        colors = [ImageColor.getrgb(color) for color in colors]
        if colors[0] != colors[1] and max(abs(a-b) for a, b in zip(*colors)) < 60:
            raise ValueError("Choose more distinct player and target colors.")
    result = {"status": "Stopped", "frames": 0, "presses": 0, "score": -1}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=options["browser"], headless=headless,
                                     chromium_sandbox=True,
                                     env={k: v for k, v in os.environ.items() if k != "SEMDOK_NITROGEN_TOKEN"})
        try:
            context = browser.new_context(accept_downloads=False, viewport={"width": 1140, "height": 740})
            context.add_init_script(INIT)
            page = context.new_page()
            page.set_default_timeout(2000)
            context.on("page", lambda popup: popup.close())
            if setup:
                setup(page)
            page.goto(url, wait_until="domcontentloaded", timeout=25000)
            if practice:
                page.locator("canvas").click()
                page.keyboard.press("F8")
            canvas = select_canvas(page, options["readySeconds"], cancel)
            if canvas is None:
                return result
            frame = canvas.owner_frame()
            if frame is None or (not practice and any(urlsplit(u).scheme != "https" for u in [frame.url, page.url])):
                raise ValueError("Select a game on an HTTPS page and frame.")
            page.on("framenavigated", lambda f: cancel.set() if f in (frame, page.main_frame) else None)
            held = set()
            deadline = time.monotonic() + options["seconds"]

            def active():
                return (not cancel.is_set() and time.monotonic() < deadline and not page.is_closed()
                        and not frame.is_detached() and canvas.evaluate("""el => el.isConnected &&
                            window.__semdokGame() === el && document.hasFocus() && !document.hidden &&
                            !document.activeElement?.matches('input,textarea,select,[contenteditable]')"""))

            def send(keys):
                for key in sorted(held - keys):
                    page.keyboard.up(key)
                for key in sorted(keys - held):
                    page.keyboard.down(key)
                    result["presses"] += 1
                held.clear()
                held.update(keys)

            try:
                while active():
                    raw = canvas.screenshot(type="png", timeout=1800)
                    with Image.open(io.BytesIO(raw)) as image:
                        if mode == "nitrogen":
                            send(set())
                            actions = predict(image, token, result["frames"] == 0)
                        else:
                            actions = [(track(image, colors), 0, [])]
                    result["frames"] += 1
                    for x, y, buttons in actions:
                        if not active():
                            break
                        send(movement(x, y, buttons, options.get("layout", "arrows")))
                        page.wait_for_timeout(50 if mode == "nitrogen" else 18)
                if time.monotonic() >= deadline:
                    result["status"] = "Time limit reached"
                if practice and not page.is_closed():
                    result["score"] = int(page.locator("output").inner_text().split()[0])
            finally:
                if not page.is_closed():
                    send(set())
        finally:
            browser.close()
    return result


if __name__ == "__main__":
    try:
        request = json.loads(sys.stdin.readline())
        cancelled = threading.Event()
        def watch_parent():
            if not os.read(0, 1):
                cancelled.set()
        threading.Thread(target=watch_parent, daemon=True).start()
        print(json.dumps(run(request, cancelled)))
    except Exception as error:
        print(str(error).splitlines()[0][:450], file=sys.stderr)
        if request.get("mode") == "polytrack":
            print(str(error)[-960:], file=sys.stderr)
        sys.exit(1)
