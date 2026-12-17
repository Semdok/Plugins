"""Offline integration checks with Edge and a deterministic prediction fixture."""
import os
import threading
import unittest
from http.server import HTTPServer
from unittest.mock import patch
from PIL import Image, ImageDraw

from bridge import Inference
from runner import run, movement, track


class Fixture:
    def reset(self):
        self.seen = 0

    def predict(self, image):
        assert image.mode == "RGB" and image.size == (400, 200)
        self.seen += 1
        return {"j_left": [[1, 0]], "buttons": [[1, 1]]}


class GameTest(unittest.TestCase):
    def test_same_color_paddle(self):
        blue = (0, 149, 221)
        for x, direction in [(40, -1), (240, 0), (430, 1), (None, 0)]:
            image = Image.new("RGB", (480, 320), "white")
            draw = ImageDraw.Draw(image)
            draw.rectangle((202, 310, 277, 319), fill=blue)
            draw.rectangle((25, 30, 100, 50), fill=blue)
            if x is not None:
                draw.ellipse((x-10, 160, x+10, 180), fill=blue)
            self.assertEqual(track(image, [blue, blue]), direction)

    def test_practice(self):
        result = run(dict(mode="practice", seconds=5, browser="msedge", readySeconds=4),
                     threading.Event(), headless=True)
        self.assertGreaterEqual(result["score"], 1)
        self.assertGreater(result["presses"], 0)

    def test_keys(self):
        self.assertEqual(movement(0, -1, ["START", "SOUTH", "GUIDE"], "wasd"), {"w", "Space"})
        self.assertEqual(movement(.1, 0, ["DPAD_LEFT"], "arrows"), {"ArrowLeft"})

    def test_browser_bridge(self):
        token = "test-only-no-external-service"
        with HTTPServer(("127.0.0.1", 5587), Inference) as server:
            server.auth = ("Bearer " + token).encode()
            server.tokens = ["START", "SOUTH"]
            server.model = Fixture()
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            received = []
            def setup(page):
                page.on("console", lambda msg: received.append(msg.text))
                def respond(route):
                    body = ('<iframe width="500" height="300" src="https://frame.invalid/game"></iframe>'
                            if "host.invalid" in route.request.url else
                            '<canvas width="400" height="200" tabindex="0"></canvas>'
                            '<script>onkeydown=e=>console.log(e.code)</script>')
                    route.fulfill(content_type="text/html", body=body)
                page.route("**/*", respond)
                def ready():
                    page.frame_locator("iframe").locator("canvas").click()
                    page.keyboard.press("F8")
                page.once("load", ready)
            try:
                with patch.dict(os.environ, SEMDOK_NITROGEN_TOKEN=token):
                    result = run(dict(mode="nitrogen", url="https://host.invalid/",
                                      seconds=2, browser="msedge", readySeconds=5),
                                 threading.Event(), headless=True, setup=setup)
                self.assertEqual(result["frames"], server.model.seen)
                self.assertGreater(result["presses"], 0)
                self.assertIn("ArrowRight", received)
                self.assertIn("Space", received)
                self.assertNotIn("Enter", received)
                self.assertEqual(result["presses"], received.count("ArrowRight") + received.count("Space"))
            finally:
                server.shutdown()
                thread.join()

    def test_stop(self):
        def setup(page):
            page.route("**/*", lambda route: route.fulfill(content_type="text/html", body="<canvas></canvas>"))
            page.once("load", lambda: page.keyboard.press("Escape"))
        result = run(dict(mode="track", url="https://game.invalid/", player="#ffffff", target="#000000",
                          browser="msedge", seconds=4, readySeconds=3), threading.Event(), headless=True, setup=setup)
        self.assertEqual(result["status"], "Stopped")
        self.assertEqual(result["frames"], 0)


if __name__ == "__main__":
    unittest.main()
