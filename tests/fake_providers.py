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


def _marked_region(markup_uri, size):
    """The area inside the outline drawn on the markup layer."""
    import cv2
    layer = Image.open(io.BytesIO(base64.b64decode(markup_uri.split(",", 1)[1])))
    assert layer.mode == "RGBA" and layer.size == size, "markup must be a transparent PNG the size of the photo"
    alpha = np.asarray(layer)[:, :, 3]
    assert alpha.min() == 0, "markup must keep transparent pixels"
    line = (alpha > 0).astype(np.uint8)
    contours, _ = cv2.findContours(line, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    region = np.zeros(line.shape, np.uint8)
    cv2.drawContours(region, contours, -1, 1, thickness=cv2.FILLED)
    return region > 0


def make(parts_by_prompt, edit_image=None, refuse_first_edit=False, scores=None, after_removal=None, removed_image=None, refuse_markup=False, shade=None, scan=None, scan_refuses=()):
    """parts_by_prompt: prompt text -> list of boolean masks. edit_image: PIL image the 'edit' returns.

    after_removal: the prompt -> masks answers to give once an object has been removed.
    removed_image: PIL image of the room without the object; the fake edit copies the marked
    area from it (or smears the area if none is given).
    shade: how the fake edit gets the tone wrong, the way a real one can: the filled area
    comes back this much darker (0.85 = 15% darker), strongest where the object stood.
    """
    state = {"edits": 0, "removed": False}

    def fake_post(url, headers=None, json=None, timeout=None, allow_redirects=None, **kw):
        CALLS.append((url, {k: v for k, v in (json or {}).items() if k not in ("image_url", "images", "markup")} | ({"markup": True} if (json or {}).get("markup") else {})))
        if url.endswith("/v1/responses"):
            # the vision model that sizes the room up: answers with `scan` (a dict, or raw text)
            if json["model"] in scan_refuses:
                return Reply(404, {"error": {"code": "model_not_found"}})
            import json as _json
            text = scan if isinstance(scan, str) else _json.dumps(scan)
            return Reply(200, {"output": [{"type": "reasoning"}, {"type": "message", "content": [{"type": "output_text", "text": text}]}]})
        if "fal.run" in url:
            table = after_removal if (state["removed"] and after_removal is not None) else parts_by_prompt
            masks = table.get(json["prompt"], [])
            sc = (scores or {}).get(json["prompt"], [0.9] * len(masks))
            return Reply(200, {"masks": [{"url": png_uri(m)} for m in masks], "scores": sc})
        if "api.openai.com" in url:
            state["edits"] += 1
            if refuse_first_edit and state["edits"] == 1:
                return Reply(404, {"error": {"code": "model_not_found"}})
            raw = base64.b64decode(json["images"][0]["image_url"].split(",", 1)[1])
            given = Image.open(io.BytesIO(raw)).convert("RGB")
            src = edit_image or given
            if json["prompt"].startswith("Edit this exact photograph"):
                # whole-photo removal: the entire room comes back redrawn, without the things
                if json.get("markup") and refuse_markup:
                    return Reply(400, {"error": {"code": "unsupported_parameter"}})
                src = Image.fromarray(np.clip(np.array(removed_image or given).astype(np.int16) + 2, 0, 255).astype(np.uint8))
                state["removed"] = True
            elif json["prompt"].startswith("Remove"):
                if json.get("markup"):
                    if refuse_markup:
                        return Reply(400, {"error": {"code": "unsupported_parameter"}})
                    import cv2
                    region = _marked_region(json["markup"]["image_url"], given.size)
                    arr = np.array(given)
                    if removed_image is not None:
                        arr[region] = np.array(removed_image.resize(given.size))[region]
                        if shade:
                            soft = cv2.GaussianBlur(region.astype(np.float32), (0, 0), 9)[:, :, None]
                            arr = np.clip(arr * (1 - (1 - shade) * soft), 0, 255).astype(np.uint8)
                    else:
                        arr = cv2.inpaint(arr, region.astype(np.uint8), 5, cv2.INPAINT_TELEA)
                    # like a real edit, the rest of the picture comes back slightly different
                    src = Image.fromarray(np.clip(arr.astype(np.int16) + 3, 0, 255).astype(np.uint8))
                elif removed_image is not None:
                    src = removed_image
                state["removed"] = True
            if json.get("size"):
                w, h = map(int, json["size"].split("x"))
                src = src.resize((w, h))
            out = io.BytesIO()
            src.save(out, "JPEG", quality=92)
            return Reply(200, {"data": [{"b64_json": base64.b64encode(out.getvalue()).decode()}]})
        return Reply(500)

    return fake_post
