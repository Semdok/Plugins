"""Loopback-only NitroGen inference for one active game at a time."""
import hmac
import io
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

from PIL import Image


def decode(prediction, tokens):
    """Convert the upstream action chunk into bounded browser control data."""
    actions = []
    for (x, y), vector in zip(prediction["j_left"], prediction["buttons"], strict=True):
        buttons = [key for key, value in zip(tokens, vector, strict=True) if value > 0.5]
        actions.append([float(x), float(y), buttons])
    return actions[:16]


class Inference(BaseHTTPRequestHandler):
    def do_POST(self):
        token = self.headers.get("Authorization", "")
        if not hmac.compare_digest(token.encode(), self.server.auth):
            self.send_error(403)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if size < 1 or size > 2_000_000 or self.path != "/predict":
                self.send_error(400)
                return
            with Image.open(io.BytesIO(self.rfile.read(size)), formats=["JPEG"]) as image:
                if image.width > 1280 or image.height > 1280:
                    self.send_error(413)
                    return
                if self.headers.get("X-Reset") == "1":
                    self.server.model.reset()
                result = self.server.model.predict(image.convert("RGB"))
            data = json.dumps(decode(result, self.server.tokens), allow_nan=False).encode()
        except Exception as error:
            print("Inference failed", type(error).__name__, file=sys.stderr)
            self.send_error(500)
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    from nitrogen.inference_session import InferenceSession
    from nitrogen.shared import BUTTON_ACTION_TOKENS

    token = os.environ.get("SEMDOK_NITROGEN_TOKEN", "")
    if len(token) < 24 or not token.isascii():
        sys.exit("Set SEMDOK_NITROGEN_TOKEN to a random ASCII string of at least 24 characters.")
    model = InferenceSession.from_ckpt(sys.argv[1], context_length=1)
    with HTTPServer(("127.0.0.1", 5587), Inference) as server:
        server.model = model
        server.tokens = BUTTON_ACTION_TOKENS
        server.auth = ("Bearer " + token).encode()
        print("NitroGen ready on loopback port 5587", flush=True)
        server.serve_forever()
