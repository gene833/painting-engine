"""Stand-ins for Fal.ai and OpenAI so the whole app can be run without keys or cost.

fake_post() answers the two provider calls the backend makes. Detection masks
come from a test room with known outlines, roughened the way real masks are.
"""
import base64, io, json
import numpy as np
from PIL import Image

CALLS = []


class Reply:
    def __init__(self, status=200, body=None):
        self.status_code, self._body = status, body or {}

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            err = requests.HTTPError(f"HTTP {self.status_code}")
            err.response = self
            raise err


def png_uri(mask):
    out = io.BytesIO()
    Image.fromarray((mask * 255).astype(np.uint8)).save(out, "PNG")
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()


def make(parts_by_prompt, edit_image=None, refuse_first_edit=False, scores=None):
    """parts_by_prompt: prompt text -> list of boolean masks. edit_image: PIL image the 'edit' returns."""
    state = {"edits": 0}

    def fake_post(url, headers=None, json=None, timeout=None, allow_redirects=None, **kw):
        CALLS.append((url, {k: v for k, v in (json or {}).items() if k not in ("image_url", "images")}))
        if "fal.run" in url:
            masks = parts_by_prompt.get(json["prompt"], [])
            sc = (scores or {}).get(json["prompt"], [0.9] * len(masks))
            return Reply(200, {"masks": [{"url": png_uri(m)} for m in masks], "scores": sc})
        if "api.openai.com" in url:
            state["edits"] += 1
            if refuse_first_edit and state["edits"] == 1:
                return Reply(404, {"error": {"code": "model_not_found"}})
            src = edit_image
            if src is None:
                raw = base64.b64decode(json["images"][0]["image_url"].split(",", 1)[1])
                src = Image.open(io.BytesIO(raw)).convert("RGB")
            if json.get("size"):
                w, h = map(int, json["size"].split("x"))
                src = src.resize((w, h))
            out = io.BytesIO()
            src.save(out, "JPEG", quality=92)
            return Reply(200, {"data": [{"b64_json": base64.b64encode(out.getvalue()).decode()}]})
        return Reply(500)

    return fake_post
