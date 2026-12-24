"""Room scan: one look at all of a room's photos to size it up for the estimate.

A vision model is shown the photos together and asked for a rough size (judged against
things of known size), how many doors, windows and closets there are, the shape of the room
and ceiling, and visible wall damage. The page uses the answer to fill in the questions
screen; the customer confirms or corrects it. Nothing here is a measurement.

Everything the model returns is treated as untrusted: numbers are clamped to sane ranges,
choices are checked against fixed lists, and text is cut short and stripped.
"""
import base64, binascii, io, json, os, re

import requests
from flask import Blueprint, jsonify, request
from PIL import Image

bp = Blueprint("scan", __name__)
ENDPOINT = "https://api.openai.com/v1/responses"
DEFAULT_MODEL, FALLBACK_MODEL = "gpt-6.3-astra", "gpt-6-astra"
MAX_PHOTOS = 4
COST = 8                          # units of the daily budget: one call with up to four photos

KINDS = ("hole", "crack", "peeling", "water_stain", "nail_pops", "scuffs", "wallpaper", "other")
SIZES = ("small", "medium", "large")
SHAPES = ("rectangular", "L-shaped", "irregular")
CEILINGS = ("flat", "tray", "sloped", "vaulted", "other")
TEXTURES = ("smooth", "popcorn", "textured", "unknown")
TONES = ("light", "medium", "dark")
CONFIDENCE = ("low", "medium", "high")

PROMPT = (
    "These are a homeowner's phone photos of ONE room, taken from different spots, for an interior painting estimate. "
    "Look at all of them together and describe the room. The same door, window or damaged spot can appear in more than one photo: count each real one once.\n\n"
    "Size: estimate the floor length and width and the ceiling height in feet. Judge scale from things of known size: an interior door is about 80 inches tall and 30 to 36 inches wide, "
    "outlets sit about 12 to 16 inches above the floor, light switches about 48 inches, a queen bed is 60 by 80 inches, a standard ceiling is 8 feet. "
    "Say how confident you are (low, medium or high) and name what you judged the scale from. If furniture hides most of the room or there is only one narrow view, confidence is low.\n\n"
    "Count doors (each door leaf that would be painted or worked around, including closet doors), windows, and closets.\n\n"
    "Shape: is the floor plan a plain rectangle, L-shaped, or irregular; are any walls angled; what kind of ceiling (flat, tray, sloped, vaulted) and ceiling texture (smooth, popcorn, textured).\n\n"
    "Walls: are the current wall colors light, medium or dark; is there crown molding.\n\n"
    "Condition: list visible wall or ceiling damage a painter would have to fix before painting: holes, cracks, peeling paint, water stains, nail pops, heavy scuffs, wallpaper. "
    "For each give where it is in plain words (for example 'left wall near the window'), its size (small: under 2 inches; medium: up to a hand; large: bigger), how many, and which photo shows it best (1 for the first photo). "
    "Only list what you can actually see. A shadow, a reflection, a picture hook or a light switch is not damage. If you see none, return an empty list.\n\n"
    "Notes: one short sentence on anything else a painter should know (for example very high walls over a stairwell, built-in shelving, heavy furniture). Leave it empty if there is nothing."
)

_obj = lambda props: {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}
SCHEMA = _obj({
    "length_ft": {"type": "number"}, "width_ft": {"type": "number"}, "ceiling_ft": {"type": "number"},
    "size_confidence": {"type": "string", "enum": list(CONFIDENCE)}, "size_basis": {"type": "string"},
    "doors": {"type": "integer"}, "windows": {"type": "integer"}, "closets": {"type": "integer"},
    "shape": {"type": "string", "enum": list(SHAPES)}, "angled_walls": {"type": "boolean"},
    "ceiling_type": {"type": "string", "enum": list(CEILINGS)}, "ceiling_texture": {"type": "string", "enum": list(TEXTURES)},
    "wall_tone": {"type": "string", "enum": list(TONES)}, "crown_molding": {"type": "boolean"},
    "issues": {"type": "array", "items": _obj({"kind": {"type": "string", "enum": list(KINDS)}, "where": {"type": "string"}, "size": {"type": "string", "enum": list(SIZES)},
                                               "count": {"type": "integer"}, "photo": {"type": "integer"}})},
    "notes": {"type": "string"},
})

_access_ok = lambda: False
_reserve = lambda units: False


class ScanError(Exception):
    pass


def words(value, limit):
    """Model text made safe to show: one line, printable, no markup characters, cut short."""
    s = re.sub(r"\s+", " ", str(value if value is not None else "")).strip()
    s = "".join(ch for ch in s if ch.isprintable() and ch not in "<>{}`\\")
    return s[:limit].rstrip()


def number(value, lo, hi, step=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
        raise ScanError("a number is missing")
    v = min(hi, max(lo, float(value)))
    return round(v / step) * step if step else v


def pick(value, allowed, default):
    return value if value in allowed else default


def tidy(raw, photos):
    """The model's answer, reduced to what the page may use."""
    if not isinstance(raw, dict):
        raise ScanError("not an object")
    out = {
        "length_ft": number(raw.get("length_ft"), 5, 60, 0.5), "width_ft": number(raw.get("width_ft"), 5, 60, 0.5), "ceiling_ft": number(raw.get("ceiling_ft"), 6, 20, 0.5),
        "size_confidence": pick(raw.get("size_confidence"), CONFIDENCE, "low"), "size_basis": words(raw.get("size_basis"), 80),
        "doors": int(number(raw.get("doors"), 0, 8)), "windows": int(number(raw.get("windows"), 0, 12)), "closets": int(number(raw.get("closets"), 0, 4)),
        "shape": pick(raw.get("shape"), SHAPES, "rectangular"), "angled_walls": raw.get("angled_walls") is True,
        "ceiling_type": pick(raw.get("ceiling_type"), CEILINGS, "flat"), "ceiling_texture": pick(raw.get("ceiling_texture"), TEXTURES, "unknown"),
        "wall_tone": pick(raw.get("wall_tone"), TONES, "medium"), "crown_molding": raw.get("crown_molding") is True,
        "issues": [], "notes": words(raw.get("notes"), 160),
    }
    if out["length_ft"] < out["width_ft"]:                 # longer side first, so the page always reads the same way
        out["length_ft"], out["width_ft"] = out["width_ft"], out["length_ft"]
    for item in (raw.get("issues") if isinstance(raw.get("issues"), list) else [])[:8]:
        if not isinstance(item, dict) or item.get("kind") not in KINDS:
            continue
        try:
            out["issues"].append({"kind": item["kind"], "where": words(item.get("where"), 60), "size": pick(item.get("size"), SIZES, "small"),
                                  "count": int(number(item.get("count", 1), 1, 20)), "photo": int(number(item.get("photo", 1), 1, max(1, photos)))})
        except ScanError:
            continue
    return out


def read_photo(src):
    """A photo from the page, shrunk for the model: detail enough to see a nail hole, no more."""
    if not isinstance(src, str) or not src.startswith("data:image/jpeg;base64,"):
        raise ValueError("photo")
    raw = base64.b64decode(src.split(",", 1)[1], validate=True)
    if len(raw) > 1_500_000:
        raise ValueError("photo too large")
    with Image.open(io.BytesIO(raw)) as im:
        im = im.convert("RGB")
        im.thumbnail((1024, 1024))
        out = io.BytesIO()
        im.save(out, "JPEG", quality=85)
        return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode()


def answer_text(body):
    """The text of a Responses API reply."""
    if isinstance(body.get("output_text"), str) and body["output_text"].strip():
        return body["output_text"]
    for item in body.get("output") or []:
        if isinstance(item, dict) and item.get("type") == "message":
            for part in item.get("content") or []:
                if isinstance(part, dict) and part.get("type") == "output_text" and isinstance(part.get("text"), str):
                    return part["text"]
    raise ScanError("no text in the reply")


def look(images):
    """Ask the vision model about the room. Returns the tidied answer and the model used."""
    first = os.getenv("OPENAI_SCAN_MODEL", DEFAULT_MODEL)
    content = [{"type": "input_text", "text": PROMPT}] + [{"type": "input_image", "image_url": src, "detail": "high"} for src in images]
    r = None
    for model in dict.fromkeys((first, FALLBACK_MODEL)):
        body = {"model": model, "input": [{"role": "user", "content": content}], "store": False, "max_output_tokens": 4000,
                "text": {"format": {"type": "json_schema", "name": "room_scan", "strict": True, "schema": SCHEMA}}}
        r = requests.post(ENDPOINT, headers={"Authorization": "Bearer " + os.environ["OPENAI_API_KEY"]}, json=body, timeout=(10, 90), allow_redirects=False)
        if r.status_code in (400, 403, 404) and model != FALLBACK_MODEL:
            continue                                        # that model is not available to this key: try the other
        break
    r.raise_for_status()
    try:
        return tidy(json.loads(answer_text(r.json())), len(images)), model
    except (ValueError, KeyError, TypeError) as exc:
        raise ScanError(str(exc))


@bp.route("/api/scan", methods=["POST"])
def scan():
    from flask import current_app
    if not _access_ok():
        return jsonify(error="Private beta access token required"), 401
    j = request.get_json(silent=True) or {}
    if j.get("consent") is not True:
        return jsonify(error="Explicit consent is required before photos are sent for processing"), 422
    sent = j.get("photos")
    if not (isinstance(sent, list) and 1 <= len(sent) <= MAX_PHOTOS):
        return jsonify(error="Send one to four photos of the room"), 422
    try:
        images = [read_photo(src) for src in sent]
    except (ValueError, binascii.Error, OSError, Image.DecompressionBombWarning):
        return jsonify(error="A photo could not be read"), 422
    if not os.getenv("OPENAI_API_KEY"):
        return jsonify(error="The room scan is not set up"), 503
    if not _reserve(COST):
        return jsonify(error="Beta daily usage limit reached"), 429
    try:
        result, model = look(images)
    except requests.RequestException as exc:
        current_app.logger.warning("room scan request failed: %s", type(exc).__name__)
        return jsonify(error="The room scan service did not answer"), 502
    except ScanError as exc:
        current_app.logger.warning("room scan answer unusable: %s", exc)
        return jsonify(error="The room scan could not read these photos"), 502
    return jsonify(scan=result, model=model, note="An AI guess from photos. Nothing was measured.")


def init(app, access_ok, reserve):
    global _access_ok, _reserve
    _access_ok, _reserve = access_ok, reserve
    app.register_blueprint(bp)
