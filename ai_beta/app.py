"""Private beta: server-side segmentation and optional generative photo cleanup."""
import base64, binascii, hmac, io, os, threading, datetime, warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse
import re
import cv2
import numpy as np
import requests
from PIL import Image, ImageOps, ImageEnhance, ImageFilter
from flask import Flask, request, jsonify, send_file, g

try:
    from . import refine, match, scan, lab, accounts, allow, proposals, pay, join, leadfee
except ImportError:  # run as a plain script
    import refine, match, scan, lab, accounts, allow, proposals, pay, join, leadfee

ROOT = Path(__file__).resolve().parent.parent
app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 16_000_000
warnings.simplefilter("error", Image.DecompressionBombWarning)
ORIGIN = "https://gene833.github.io"                                    # where the pages have been from the start
ORIGINS = frozenset((ORIGIN, "https://huequote.com", "https://www.huequote.com"))   # V49: and under the app's own name
LOCK = threading.Lock()
SLOT = threading.BoundedSemaphore(1)
COUNTER = {"day": "", "calls": 0}
FAL_ENDPOINT = "https://fal.run/fal-ai/sam-3-1/image"
EDIT_ENDPOINT = "https://api.openai.com/v1/images/edits"
FALLBACK_EDIT_MODEL = "gpt-image-2.6-flare"
PROMPTS = {
    "wall": "wall",
    "ceiling": "ceiling",
    "trim": "baseboard",
    "door_trim": "door frame",
    "window_trim": "window frame",
    "crown": "crown molding",
    "door": "door",
    "window": "window",
    "furniture": "furniture",
    "fixtures": "light fixture",
    "art": "picture frame",
    "curtain": "curtain",
    "blinds": "window blinds",
    "outlet": "electrical outlet",
    "tv": "television",
    "floor": "floor",
}
# What each detection is used for. Trim and doors can be painted on request;
# everything under PROTECT is never painted.
TRIM_KINDS = ("trim", "door_trim", "window_trim", "crown")
PROTECT_KINDS = ("window", "furniture", "fixtures", "art", "curtain", "blinds", "outlet", "tv")
# Only used to work out what is sitting on a piece of furniture. Never painted, never protected.
SUPPORT_KINDS = ("floor",)
# Things a customer can ask to have taken out of the photo, and what to call them.
REMOVABLE = {"furniture": "Furniture", "art": "Picture", "curtain": "Curtains", "blinds": "Blinds", "tv": "TV"}
WINDOW_COVERS = ("curtain", "blinds")       # what is behind these is a window, which stays protected
ERASE = ("Remove everything inside the red outline and fill that area with what would be behind it: continue the wall, baseboard, floor or window naturally, "
         "matching the color, texture and lighting around it. Change nothing outside the outline. Do not add any new objects. "
         "Keep the camera view, framing and every other part of the photo exactly the same.")
ERASE_PLAIN = ("Remove the {what} in the {where} of this photo and fill that area with what would be behind it: continue the wall, baseboard, floor or window naturally, "
               "matching the color, texture and lighting around it. Change nothing else. Do not add any new objects. Keep the camera view and framing exactly the same.")
# Crown molding is absent in most rooms; a false hit would leave a bare band
# under the ceiling, so it needs a confident detection.
MIN_SCORE = {"crown": .5}
RETOUCH = ("Retouch this exact photograph of a room the way a professional real-estate photo editor would. "
           "Correct exposure and white balance so whites read neutral, gently lift dark corners, reduce noise and haze, and keep colors true to life. "
           "Keep the camera position, framing and perspective exactly as they are: every wall, corner, ceiling line, window, door, casing, baseboard, outlet, vent and light fixture stays in the same place with the same shape and size. "
           "Do not change the color of the walls, ceiling or trim. Do not add anything, restyle anything, crop or widen the view.")
RETOUCH_KEEP = " Remove only small loose clutter such as cords, papers and items left on the floor. Leave all furniture exactly where it is."
RETOUCH_EMPTY = (" Remove all movable furniture, rugs, wall art and decor so the room is empty, and rebuild the wall, baseboard and floor that were hidden behind them so they continue naturally. "
                 "Keep everything built in: doors, windows, casings, baseboards, closets, radiators, vents, outlets, switches and ceiling lights.")
# Furniture is taken out by redrawing the whole photo: the model decides what belongs to a piece
# (bedding, lamps, what stands on it) and rebuilds the floor and wall as one picture.
SAME_ROOM = ("Everything else stays exactly as it is, in the same place with the same shape, size and color: the camera position, framing and perspective, "
             "every wall, corner, ceiling line, window, door, casing, baseboard, outlet, vent and light fixture, and every other piece of furniture and decoration. "
             "Do not add anything. Do not change the color of the walls, ceiling or trim.")
REBUILD = ("Show what would be behind and under them: continue the walls, baseboards, floor, rugs, windows and trim naturally, matching the color, texture and light of the room. ")
REMOVE_WHOLE = ("Edit this exact photograph of a room. Remove the things marked with a red outline, together with everything that is on, in or attached to them "
                "(bedding, pillows, cushions, lamps, plants and objects standing on them) and the shadows they cast. " + REBUILD + SAME_ROOM + " The red outline must not appear in the result.")
REMOVE_WHOLE_PLAIN = ("Edit this exact photograph of a room. Remove the {what} in the {where} of the photo, together with everything that is on, in or attached to it "
                      "(bedding, pillows, cushions, lamps, plants and objects standing on it) and the shadows it casts. " + REBUILD + SAME_ROOM)
EMPTY_ROOM = ("Edit this exact photograph of a room. Remove all movable furniture, rugs, lamps, plants, wall art and decor so the room is empty, with the shadows they cast. " + REBUILD +
              "Keep everything built in: doors, windows with their blinds and curtains, casings, baseboards, closets, radiators, vents, outlets, switches and ceiling lights. " + SAME_ROOM)


def cleanup_enabled():
    return os.getenv("MASK_CLEANUP", "on").strip().lower() not in ("0", "off", "false", "no")


@app.after_request
def headers(resp):
    allow.settle(resp.status_code)      # a free room or AI picture is counted once it has succeeded
    asking = request.headers.get("Origin")
    if asking in ORIGINS:
        resp.headers["Access-Control-Allow-Origin"] = asking       # one address, the one that asked: never a list, never a star
        resp.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization, X-Account"
        resp.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, OPTIONS"
        resp.headers["Vary"] = "Origin"
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"      # the site's name and nothing more: Google sign-in checks which site is asking
    resp.headers["X-Frame-Options"] = "DENY"
    return resp

@app.get("/")
def index():
    return send_file(ROOT / "index.html")

@app.get("/classic.html")
def classic():
    return send_file(ROOT / "classic.html")

# The main page (index.html) is the visualizer. paint-flow.html is the earlier paint-only customer flow, lab.html an old address that
# forwards to the main page. In production GitHub Pages serves the pages too.
@app.get("/<any('status.html', 'job.html', 'proposal.html', 'admin.html', 'terms.html', 'privacy.html', 'lab.html', 'paint-flow.html', 'match.css', 'estimate.js', 'palette.js', 'account.js', 'pro.js'):name>")
def match_page(name):
    return send_file(ROOT / name)

# The typeface, kept with the site so that no page fetches a font from anyone else.
@app.get("/vendor/geist/<any('geist-latin-wght-normal.woff2', 'geist-latin-ext-wght-normal.woff2'):name>")
def typeface(name):
    return send_file(ROOT / "vendor" / "geist" / name, mimetype="font/woff2", max_age=30 * 24 * 3600)

@app.get("/healthz")
def health():
    return jsonify(status="ok", version="65.0", lab=True, matching=match.configured(), accounts=accounts.status(), free=allow.on(), pay=pay.status(), lead_fee=leadfee.word(), google_list=match.places.configured(), owner_page=len(os.getenv("ADMIN_PASSWORD", "")) >= 12, daily_limit=daily_limit(), mask_cleanup=cleanup_enabled(), segmentation_configured=bool(os.getenv("FAL_KEY") and os.getenv("BETA_ACCESS_TOKEN")), edit_configured=bool(os.getenv("OPENAI_API_KEY") and os.getenv("BETA_ACCESS_TOKEN")))

def daily_limit():
    """Units of AI use allowed per UTC day. One unit is about one cent."""
    return max(1, min(500, int(os.getenv("BETA_DAILY_CALLS", "300"))))

def authorized():
    secret = os.getenv("BETA_ACCESS_TOKEN", "")
    value = request.headers.get("Authorization", "")
    return len(secret) >= 24 and hmac.compare_digest(value.encode(), ("Bearer " + secret).encode())

def refuse(kind):
    """None if this caller may make this kind of AI request (see allow.py), else the reply that says why not."""
    no = allow.check(kind)
    if not no:
        return None
    offer = g.pop("offer", None)      # V58: out of rooms or AI pictures, and more can be bought: the reply says which, so the page can offer it
    return (jsonify(error=no[0], pay=offer), no[1]) if offer else error(*no)

def reserve(units):
    with LOCK:
        day = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
        if COUNTER["day"] != day:
            COUNTER.update(day=day, calls=0)
        limit = daily_limit()
        if COUNTER["calls"] + units > limit:
            return False
        COUNTER["calls"] += units
        return True

def can_afford(units):
    """True if `units` more would fit in today's budget. Nothing is reserved."""
    with LOCK:
        day = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
        used = COUNTER["calls"] if COUNTER["day"] == day else 0
        return used + units <= daily_limit()

def clean_input():
    j = request.get_json(silent=True)
    if not isinstance(j, dict) or j.get("consent") is not True:
        raise ValueError("Explicit processing consent required")
    s = j.get("photo", "")
    if not isinstance(s, str) or not s.startswith(("data:image/jpeg;base64,", "data:image/png;base64,")):
        raise ValueError("Upload a JPEG or PNG image")
    raw = base64.b64decode(s.split(",", 1)[1], validate=True)
    if len(raw) > 3_500_000:
        raise ValueError("Image too large")
    with Image.open(io.BytesIO(raw)) as src:
        src = ImageOps.exif_transpose(src).convert("RGB")
        src.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
        if min(src.size) < 128:
            raise ValueError("Image too small")
        # Rebuild from pixels: do not pass EXIF, GPS, or image metadata.
        return Image.fromarray(np.array(src, dtype=np.uint8))

def data_uri(im, fmt="PNG"):
    out = io.BytesIO()
    im.save(out, format=fmt, **({"quality": 92} if fmt == "JPEG" else {}))
    return "data:image/" + fmt.lower() + ";base64," + base64.b64encode(out.getvalue()).decode()

def edit_size(w, h):
    """Output size for the image edit that keeps the photo's shape.

    The edit endpoint wants both sides as multiples of 16, an aspect ratio
    between 1:3 and 3:1, and at least 655,360 pixels.
    """
    if not 1 / 3 <= w / h <= 3:
        return None
    k = max(1.0, (655_360 / (w * h)) ** .5)
    W, H = max(16, round(w * k / 16) * 16), max(16, round(h * k / 16) * 16)
    while W * H < 655_360:
        if W / H <= w / h:
            W += 16
        else:
            H += 16
    if max(W, H) > 3840 or W * H > 8_294_400 or not 1 / 3 <= W / H <= 3:
        return None
    return f"{W}x{H}"

def gentle_cleanup(im):
    # Preserve exact geometry; do not generate or remove objects.
    gray = np.asarray(im.convert("L"), dtype=np.float32)
    factor = min(1.20, max(1.0, 120 / max(1, np.median(gray))))
    adjusted = ImageEnhance.Brightness(im).enhance(factor)
    contrast = ImageOps.autocontrast(adjusted, cutoff=0.5, preserve_tone=True)
    return Image.blend(adjusted, contrast, 0.20)

class MaskValidationError(ValueError):
    pass

def parse_mask(src, size):
    if not isinstance(src, str):
        raise MaskValidationError("Missing mask image URL")
    # Accept inline PNGs and only documented fal CDN HTTPS hosts.
    # No redirects, credentials, or arbitrary URLs; do not send API keys.
    if src.startswith("data:image/png;base64,"):
        if len(src) > 16_000_100:
            raise MaskValidationError("Inline mask too large")
        raw = base64.b64decode(src.split(",", 1)[1], validate=True)
    else:
        url = urlparse(src)
        if (url.scheme != "https" or url.netloc not in ("v3.fal.media", "v3b.fal.media", "v3a.fal.media", "v3c.fal.media", "fal.media") or not url.path.startswith("/files/") or url.fragment):
            raise MaskValidationError("Unsupported mask URL format")
        with requests.get(src, stream=True, timeout=(8, 20), allow_redirects=False) as response:
            if response.status_code != 200:
                raise MaskValidationError("Mask download failed")
            chunks = bytearray()
            for chunk in response.iter_content(65536):
                chunks.extend(chunk)
                if len(chunks) > 12_000_000:
                    raise MaskValidationError("Downloaded mask too large")
            raw = bytes(chunks)
    if len(raw) > 12_000_000:
        raise MaskValidationError("Mask too large")
    with Image.open(io.BytesIO(raw)) as mask:
        if mask.format != "PNG":
            raise MaskValidationError("Expected PNG mask")
        if mask.size != size:
            if abs(mask.width / mask.height - size[0] / size[1]) > .015:
                raise MaskValidationError("Mask dimensions do not match source")
            mask = mask.resize(size, Image.Resampling.NEAREST)
        rgba = np.asarray(mask.convert("RGBA"))
        alpha = rgba[:, :, 3]
        if alpha.min() < 128 and alpha.max() >= 128:
            return alpha >= 128
        if alpha.max() == 0:
            return np.zeros((size[1], size[0]), dtype=bool)
        rgb = rgba[:, :, :3].astype(np.int16)
        if np.max(np.abs(rgb[:, :, 0] - rgb[:, :, 1])) > 8 or np.max(np.abs(rgb[:, :, 0] - rgb[:, :, 2])) > 8:
            raise MaskValidationError("Expected binary grayscale or alpha mask")
        gray = rgb[:, :, 0]
        return gray >= (1 if gray.max() <= 1 else 128)

def segment(kind, image, size, prompt=None, endpoint=FAL_ENDPOINT):
    """One detection request. Returns (confident masks, weak masks, diagnostic).

    Weak masks (score .10 to the kind's cutoff) are too unsure to paint as trim,
    but sure enough to keep wall paint off that spot.
    """
    prompt = prompt or PROMPTS[kind]
    cutoff = MIN_SCORE.get(kind, .25)
    response = requests.post(endpoint, headers={"Authorization": "Key " + os.environ["FAL_KEY"], "X-Fal-Store-IO": "0", "X-Fal-Request-Start-Timeout": "20"}, json={"image_url": image, "prompt": prompt, "apply_mask": False, "sync_mode": True, "output_format": "png", "return_multiple_masks": True, "max_masks": 12 if kind == "wall" else 20, "include_scores": True}, timeout=(8, 40), allow_redirects=False)
    response.raise_for_status()
    j = response.json()
    masks = j.get("masks")
    if not isinstance(masks, list):
        if kind == "wall":
            raise MaskValidationError(f"{kind}: missing segmentation masks")
        masks = []          # nothing of this kind in the photo
    results, weak = [], []
    scores = j.get("scores") or []
    metadata = j.get("metadata") or []
    areas = []
    for i, item in enumerate(masks[:20]):
        score = scores[i] if i < len(scores) else (metadata[i].get("score") if i < len(metadata) and isinstance(metadata[i], dict) else None)
        try:
            score = float(score) if score is not None else None
        except (ValueError, TypeError):
            score = None
        # Decode even low-score wall candidates. The old cutoff discarded all
        # detections without telling us whether any actual masks existed.
        if kind != "wall" and score is not None and score < .10:
            continue
        try:
            mask = parse_mask(item.get("url") if isinstance(item, dict) else None, size)
        except (ValueError, OSError) as exc:
            if isinstance(exc, MaskValidationError):
                raise MaskValidationError(f"{kind}: {exc}") from None
            raise MaskValidationError(f"{kind}: mask could not be decoded") from None
        area = float(mask.mean())
        areas.append(round(area, 4))
        if mask.sum() < 6 or (kind == "wall" and not .005 <= area <= .85):
            continue
        if score is not None and score < cutoff:
            if kind == "wall":
                if score >= .10:
                    weak.append(mask)
            elif area <= .03:
                weak.append(mask)
            continue
        results.append(mask)
    if kind == "wall" and not results:
        results, weak = weak, []
    # Deduplicate nearly identical wall candidates. Retain distinct surfaces.
    if kind == "wall":
        unique = []
        for mask in results:
            if not any(np.count_nonzero(mask & other) / max(1, np.count_nonzero(mask | other)) > .85 for other in unique):
                unique.append(mask)
        results, weak = unique, []
    app.logger.info("segmentation category=%s prompt=%s returned=%d retained=%d guard=%d areas=%s", kind, prompt, len(masks), len(results), len(weak), areas)
    return results, weak, {"prompt": prompt, "returned": len(masks), "retained": len(results), "areas": areas}


def segment_optional(kind, image, size):
    """Detections that only protect or refine. One retry, then carry on without and say so."""
    for attempt in (1, 2):
        try:
            strong, weak, _ = segment(kind, image, size)
            return strong, weak, None
        except (requests.RequestException, MaskValidationError, ValueError) as exc:
            app.logger.warning("optional segmentation %s attempt %d failed: %s", kind, attempt, type(exc).__name__)
    return [], [], PROMPTS[kind]


def union(masks, shape):
    out = np.zeros(shape, dtype=bool)
    for mask in masks:
        out |= mask
    return out

def compose_masks(parts, size, guards=(), photo=None):
    w, h = size
    shape = (h, w)
    wall = union(parts["wall"], shape)
    ceiling = union(parts["ceiling"], shape)
    trim = union(parts["trim"], shape)
    doors = union(parts["door"], shape)
    protected = union([m for k in PROTECT_KINDS for m in parts.get(k, [])] + list(guards), shape)
    # Do not color pixels on boundaries or in detected protected objects.
    block = np.asarray(Image.fromarray((protected * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(3))) > 0
    labels = np.zeros(shape, dtype=np.uint8)
    walls = sorted(parts["wall"], key=lambda m: np.where(m)[1].mean())
    if len(walls) > 6:
        walls = [union(walls, shape)]
    for i, mask in enumerate(walls, 1):
        labels[mask & ~ceiling & ~trim & ~doors & ~block] = i
    labels[ceiling & ~trim & ~doors & ~block] = 7
    labels[trim & ~block] = 8
    labels[doors & ~trim & ~block] = 9
    labels[block] = 0
    # Preserve continuous shared wall/ceiling joints rather than eroding both sides.
    # Fill tiny holes only inside isolated detected regions, never across protected objects.
    for k in range(1, 8):
        inside = labels == k
        closed = np.asarray(Image.fromarray((inside * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.MinFilter(3))) > 0
        labels[closed & (labels == 0) & ~block & ~trim & ~doors & (wall if k <= 6 else ceiling)] = k
    cover = np.count_nonzero((labels >= 1) & (labels <= 6)) / (w*h)
    if cover < .015 and len(walls) > 1:
        # A single combined wall region avoids removing thin seams between instances.
        combined = wall & ~ceiling & ~trim & ~doors & ~block
        inner = np.asarray(Image.fromarray((combined * 255).astype(np.uint8)).filter(ImageFilter.MinFilter(3))) > 0
        if .015 <= float(inner.mean()) <= .85:
            labels[(labels >= 1) & (labels <= 6)] = 0
            labels[inner] = 1
            walls = [wall]
            cover = float(inner.mean())
    if not .015 <= cover <= .85:
        raise MaskValidationError(f"Wall coverage {cover:.1%} outside expected range; wall instances {len(walls)}")
    out = np.zeros((h, w, 3), dtype=np.uint8)
    out[:,:,0] = labels
    fmt, cleanup = 1, None
    if photo is not None and cleanup_enabled():
        # Edge clean-up: straight lines, trim kept off the walls, soft edges.
        # If anything about it looks wrong, fall back to the plain outline.
        try:
            cleaned, packed, cleanup = refine.refine(np.asarray(photo.convert("RGB"), dtype=np.uint8), labels, protected)
            cleaned_cover = np.count_nonzero((cleaned >= 1) & (cleaned <= 6)) / (w*h)
            if .015 <= cleaned_cover <= .85 and cleaned_cover >= cover * .6:
                labels, out, cover, fmt = cleaned, packed, cleaned_cover, 2
            else:
                cleanup = {"skipped": f"coverage moved from {cover:.1%} to {cleaned_cover:.1%}"}
        except Exception as exc:
            app.logger.warning("mask clean-up failed: %s", type(exc).__name__)
            cleanup = {"skipped": "clean-up error"}
    quality = {"wall_coverage": round(cover, 3), "detected_wall_instances": len(walls), "ceiling_detected": bool(np.any(labels == 7)), "trim_detected": bool(np.any(labels == 8)), "door_detected": bool(np.any(labels == 9)), "quality": "unverified; inspect boundaries"}
    if cleanup is not None:
        quality["cleanup"] = cleanup
    return Image.fromarray(out), quality, fmt, Image.fromarray(labels)

def attach_riders(ids, kinds, parts, other, labels):
    """Things sitting on a piece of furniture become part of that piece.

    A TV on a stand, a lamp on a nightstand, whatever is on a dresser: tapping the piece
    highlights them with it and removing the piece takes them too, instead of leaving them
    floating. Three sorts of thing can ride on a piece:
      - a TV or a light the detector found, standing on it;
      - anything nobody could name (not a room surface, not floor, not a known object) that
        touches it from above.
    A thing only counts when it is close to the piece, lies above the middle of it, does not
    stick out far past its sides and does not reach the top of the photo. Windows, pictures,
    curtains and doors never ride, however close they are.

    ids, other and kinds are changed in place. Returns the pixels that were attached without
    being named (the third sort above): they belong to the piece only loosely, and go with
    whatever is removed right next to them.
    """
    h, w = ids.shape
    s = max(h, w) / 1280
    reach = max(4, int(round(30 * s)))                    # how near counts as sitting on it (a TV on feet leaves a gap)
    whole = h * w
    tidy = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * max(1, int(round(3 * s))) + 1,) * 2)
    floor = union(parts.get("floor", []), ids.shape)
    spare = (labels == 0) & ~floor & ~other & (ids == 0)
    spare = cv2.morphologyEx(spare.astype(np.uint8), cv2.MORPH_OPEN, tidy) > 0     # thin slivers between outlines are not things
    ceiling_near = cv2.dilate((labels == 7).astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * reach + 1,) * 2)) > 0
    lights = [m & (ids == 0) for m in parts.get("fixtures", [])]
    unnamed = np.zeros(ids.shape, bool)
    for n in sorted((n for n, k in kinds.items() if k == "furniture"), key=lambda n: -np.count_nonzero(ids == n)):
        own = ids == n
        size = np.count_nonzero(own)
        if not size:
            continue
        ys, xs = np.nonzero(own)
        x0, x1, mid = int(xs.min()), int(xs.max()), int(round(ys.mean()))
        over = (x1 - x0 + 1) // 4
        zx0, zx1 = max(0, x0 - over), min(w - 1, x1 + over)
        biggest = min(2 * size, .15 * whole)
        for _ in range(2):                                  # second look: things sitting on the things just added
            near = cv2.distanceTransform((ids != n).astype(np.uint8), cv2.DIST_L2, 3) <= reach
            riders = np.zeros_like(own)
            loose_now = np.zeros_like(own)
            things = [(m, None) for m in lights] + [(ids == t, t) for t, k in list(kinds.items()) if k == "tv"]
            for m, tv in things:
                my, mx = np.nonzero(m)
                if not len(my) or len(my) > biggest or my.max() > mid or my.min() == 0 or mx.min() < zx0 or mx.max() > zx1:
                    continue
                if not (near & m).any() or (tv is None and (ceiling_near & m).any()):     # a ceiling light is never on the furniture
                    continue
                riders |= m
                if tv is not None:
                    del kinds[tv]
            loose = spare.copy()
            loose[mid:, :] = False
            loose[:, :zx0] = False
            loose[:, zx1 + 1:] = False
            count, comp, stats, _ = cv2.connectedComponentsWithStats(loose.astype(np.uint8), connectivity=8)
            for c in range(1, count):
                x, y, cw, ch, area = (int(v) for v in stats[c])
                if area < .0002 * whole or area > biggest or y == 0 or y + ch >= mid:
                    continue                                # a speck, too big, or it carries on past the top of the photo or the middle of the piece
                cut_left = x <= zx0 and not (zx0 == 0 and x0 == 0)
                cut_right = x + cw - 1 >= zx1 and not (zx1 == w - 1 and x1 == w - 1)
                if cut_left or cut_right:
                    continue                                # runs on past the sides: floor or background, not a thing on it
                piece = comp == c
                if (near & piece).any():
                    riders |= piece
                    loose_now |= piece
            riders &= ids != n
            if not riders.any():
                break
            ids[riders] = n
            other &= ~riders
            spare &= ~riders
            unnamed |= loose_now & riders
            lights = [m & ~riders for m in lights]
    return unnamed


def object_layers(parts, guards, shape, labels=None):
    """What can be tapped in the photo. Returns (map image, list of objects).

    Map: red = id of a removable object (1..60), green = 255 on anything else that is
    protected (windows, light fixtures, outlets, unsure trim), blue = 255 where a pixel was
    attached to an object without being named. With `labels` (the surface map), things
    sitting on furniture are made part of that furniture.
    """
    h, w = shape
    found = [(float(m.mean()), kind, m) for kind in REMOVABLE for m in parts.get(kind, [])]
    found = sorted((f for f in found if f[0] >= .0005), key=lambda f: -f[0])[:60]     # big first, so small things on top stay tappable
    ids = np.zeros(shape, np.uint8)
    for n, (_, _, m) in enumerate(found, 1):
        ids[m] = n
    kinds = {}
    for n, (area, kind, m) in enumerate(found, 1):
        own = ids == n
        if own.sum() < .3 * m.sum():        # almost entirely hidden behind something smaller
            ids[own] = 0
            continue
        kinds[n] = kind
    other = union([m for k in PROTECT_KINDS if k not in REMOVABLE for m in parts.get(k, [])] + list(guards), shape)
    for n, kind in kinds.items():
        if kind == "tv":                      # a dark screen is sometimes also read as a window; it is a TV
            other &= ids != n
    unnamed = np.zeros(shape, bool)
    if labels is not None:
        try:
            unnamed = attach_riders(ids, kinds, parts, other, np.asarray(labels))
        except Exception as exc:              # a nicety: the photo still works without it
            app.logger.warning("things-on-furniture step failed: %s", type(exc).__name__)
    objects = []
    for n, kind in kinds.items():
        ys, xs = np.nonzero(ids == n)
        if not len(ys):
            continue
        objects.append({"id": n, "kind": kind, "name": REMOVABLE[kind], "area": round(len(ys) / (h * w), 4), "box": [round(float(xs.min()) / w, 3), round(float(ys.min()) / h, 3), round(float(xs.max() + 1) / w, 3), round(float(ys.max() + 1) / h, 3)]})
    out = np.zeros((h, w, 3), np.uint8)
    out[:, :, 0] = ids
    out[:, :, 1] = np.where(other, 255, 0)
    out[:, :, 2] = np.where(unnamed & (ids > 0), 255, 0)
    return Image.fromarray(out), objects


def png_layer(src, size, what):
    """A map the page sends back with an edit request: PNG, same size as the photo."""
    if not isinstance(src, str) or not src.startswith("data:image/png;base64,") or len(src) > 6_000_000:
        raise ValueError(what + " missing")
    with Image.open(io.BytesIO(base64.b64decode(src.split(",", 1)[1], validate=True))) as layer:
        if layer.format != "PNG" or layer.size != size:
            raise ValueError(what + " does not match the photo")
        return np.asarray(layer.convert("RGB"))


def where_in_photo(region):
    ys, xs = np.nonzero(region)
    h, w = region.shape
    row = ("upper", "middle", "lower")[min(2, int(3 * ys.mean() / h))]
    col = ("left", "center", "right")[min(2, int(3 * xs.mean() / w))]
    return "center" if (row, col) == ("middle", "center") else f"{row} {col}" if row != "middle" else f"{col} side"


def outline_layer(mask, size):
    """Transparent layer with a red line around `mask`, for showing the model where."""
    s = max(size) / 1280
    line = max(3, int(round(4 * s)))
    edge = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_GRADIENT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * line + 1, 2 * line + 1))) > 0
    layer = np.zeros(mask.shape + (4,), np.uint8)
    layer[edge] = (255, 0, 0, 255)
    return {"image_url": data_uri(Image.fromarray(layer, "RGBA"), "PNG")}


def ask_image_model(im, tries):
    """Send the photo to the image model. tries: dicts with model, quality, prompt, and optionally
    markup and exact (ask for the photo's own shape). A refused model or setting moves on to the
    next try; billing, key and rate problems do not. Returns the model's picture, sized to match."""
    r = None
    for n, t in enumerate(tries):
        body = {"model": t["model"], "images": [{"image_url": data_uri(im, "JPEG")}], "prompt": t["prompt"], "store": False, "quality": t["quality"], "output_format": "jpeg", "n": 1}
        if t.get("markup"):
            body["markup"] = t["markup"]
        size = edit_size(*im.size) if t.get("exact", True) else None
        if size:
            body["size"] = size
        r = requests.post(EDIT_ENDPOINT, headers={"Authorization": "Bearer " + os.environ["OPENAI_API_KEY"]}, json=body, timeout=(10, 165), allow_redirects=False)
        if r.status_code in (400, 403, 404) and n + 1 < len(tries):
            app.logger.warning("OpenAI removal try %d refused (HTTP %s); trying the next way", n + 1, r.status_code)
            continue
        break
    r.raise_for_status()
    with Image.open(io.BytesIO(base64.b64decode(r.json()["data"][0]["b64_json"], validate=True))) as result:
        result = result.convert("RGB")
        if abs((result.width / result.height) / (im.width / im.height) - 1) > .03:
            raise MaskValidationError("The edit came back a different shape")
        return np.asarray(result.resize(im.size, Image.Resampling.LANCZOS), dtype=np.uint8)


def erase_with_ai(im, region, what):
    """Patch method: ask the image model to take out what is in `region`. Returns the model's whole picture."""
    model, quality = os.getenv("OPENAI_EDIT_MODEL", FALLBACK_EDIT_MODEL), os.getenv("OPENAI_EDIT_QUALITY", "high")
    # First show the model where with an outline layer; if that is refused, describe where in words.
    return ask_image_model(im, [
        {"model": model, "quality": quality, "prompt": ERASE, "markup": outline_layer(region, im.size)},
        {"model": model, "quality": quality, "prompt": ERASE_PLAIN.format(what=what, where=where_in_photo(region))},
    ])


def places(mask):
    """Where the separate things in `mask` are, in words: 'lower left, center and right'."""
    count, comp, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    big = sorted(range(1, count), key=lambda c: -stats[c, cv2.CC_STAT_AREA])[:5]
    words = []
    for c in big:
        w = where_in_photo(comp == c)
        if w not in words:
            words.append(w)
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1] if words else "middle"


def redraw_without(im, target, what, empty=False):
    """Whole-photo method: the model redraws the room without the marked things (or empty)."""
    model = os.getenv("OPENAI_REMOVE_MODEL") or os.getenv("OPENAI_IMAGE_MODEL", "gpt-image-2.6-sunburst")
    quality = os.getenv("OPENAI_IMAGE_QUALITY", "high")
    if empty:
        tries = [{"model": model, "quality": quality, "prompt": EMPTY_ROOM}]
        plain = EMPTY_ROOM
    else:
        s = max(im.size) / 1280
        # one loop around each thing, with nothing left inside it, and a little room for its edge
        contours, _ = cv2.findContours(target.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        solid = np.zeros(target.shape, np.uint8)
        cv2.drawContours(solid, contours, -1, 1, thickness=cv2.FILLED)
        grow = max(3, int(round(12 * s)))
        solid = cv2.dilate(solid, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * grow + 1, 2 * grow + 1))) > 0
        plain = REMOVE_WHOLE_PLAIN.format(what=what, where=places(target))
        tries = [{"model": model, "quality": quality, "prompt": REMOVE_WHOLE, "markup": outline_layer(solid, im.size)},
                 {"model": model, "quality": quality, "prompt": plain}]
    if (model, quality) != (FALLBACK_EDIT_MODEL, "medium"):
        tries.append({"model": FALLBACK_EDIT_MODEL, "quality": "medium", "prompt": plain, "exact": False})     # the plainest request, known to work
    return ask_image_model(im, tries)


def same_walls(old, new):
    """Which wall in the old outline each wall in the new one is: {new id: old id}.

    After a whole-photo change the walls are found afresh and may be numbered differently
    (a wall that was hidden can appear). The page uses this to keep paint on the right walls.
    """
    out = {}
    for k in range(1, 7):
        here = new == k
        n = np.count_nonzero(here)
        if not n:
            continue
        votes = np.bincount(old[here], minlength=10)[1:7]
        if votes.max() >= .3 * n:
            out[str(k)] = int(np.argmax(votes)) + 1
    return out


def error(message, code):
    return jsonify(error=message), code

def provider_failure(provider, exc):
    response = getattr(exc, "response", None)
    if response is not None:
        status = response.status_code
        # Never log raw provider bodies, images, or authentication headers.
        code = ""
        try:
            info = response.json().get("error", {})
            if isinstance(info, dict):
                value = info.get("code")
                if value in ("insufficient_quota", "organization_usage_limit_exceeded", "api_key_spend_limit_exceeded", "project_budget_exceeded", "billing_hard_limit_reached", "invalid_api_key", "model_not_found", "rate_limit_exceeded", "invalid_request_error", "organization_not_verified", "content_policy_violation", "unsupported_parameter"):
                    code = value
        except Exception:
            pass
        hints = {400: "Provider rejected the request parameters or image.", 401: "Check the provider API key in Railway.", 402: "Check provider billing and credits.", 403: "Check model permissions and organization verification.", 404: "Check model availability for this API project.", 422: "Provider could not process the image or parameters.", 429: "Check credits, quota and rate limits."}
        app.logger.warning("%s provider HTTP %s code=%s", provider, status, code or "unspecified")
        return error(f"{provider} HTTP {status}" + (f" ({code})" if code else "") + ": " + hints.get(status, "Provider returned an unexpected error."), 502)
    if isinstance(exc, requests.Timeout):
        return error(f"{provider} request timed out. Check provider usage before retrying.", 504)
    app.logger.warning("%s connection error: %s", provider, type(exc).__name__)
    return error(f"{provider} connection failed or response was not valid JSON.", 502)

def floor_layer(masks, plain, object_map, shape, packed=None):
    """The visible floor as a picture: white where floor shows, black everywhere else. It never
    covers a paintable surface or a thing. The customer page ignores it; the lab page uses it."""
    floor = union(masks or [], shape)
    labels = np.asarray(plain)
    labels = labels[:, :, 0] if labels.ndim == 3 else labels
    layers = np.asarray(object_map)
    floor &= ((labels == 0) | (labels > 9)) & (layers[:, :, 0] == 0) & (layers[:, :, 1] == 0)
    soft = np.asarray(packed) if packed is not None else None
    if soft is not None and soft.ndim == 3:        # the softened outline reaches a pixel or two past the hard one
        floor &= ~((soft[:, :, 0] >= 1) & (soft[:, :, 0] <= 9) & (soft[:, :, 1] >= 128))
    return Image.fromarray(np.where(floor, 255, 0).astype(np.uint8))


def analyze(im, encoded):
    """Find the surfaces and the things in a photo: everything the page needs to paint it.

    Reserves its own share of the daily budget (one per wall attempt, one per other detection).
    """
    attempts = []
    walls = []
    for prompt, endpoint in (("wall", FAL_ENDPOINT), ("interior wall", FAL_ENDPOINT), ("wall", "https://fal.run/fal-ai/sam-3/image")):
        if not reserve(1):
            raise MaskValidationError("Private beta daily usage limit reached")
        walls, _, diagnostic = segment("wall", encoded, im.size, prompt, endpoint)
        attempts.append(diagnostic)
        if walls:
            break
    if not walls:
        summary = "; ".join(f"{d['prompt']}: {d['returned']} returned, {d['retained']} usable" for d in attempts)
        raise MaskValidationError("No usable wall mask after fallback attempts (" + summary + ")")
    others = [k for k in PROMPTS if k != "wall"]
    if not reserve(len(others)):
        raise MaskValidationError("Private beta daily usage limit reached")
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {k: pool.submit(segment_optional, k, encoded, im.size) for k in others}
        found = {k: f.result() for k, f in futures.items()}
    parts = {k: v[0] for k, v in found.items()}
    missed = [v[2] for k, v in found.items() if v[2] and k not in SUPPORT_KINDS]
    # Unsure detections of baseboard and casing still keep wall paint off that spot:
    # they sit at a wall's edge, where being wrong costs a thin sliver at most.
    # Unsure objects and crown molding are ignored; a wrong guess there would
    # leave a bare patch or band in the middle of a wall.
    guards = [m for k in ("trim", "door_trim", "window_trim") for m in found[k][1]]
    parts["wall"] = walls
    parts["trim"] = [m for k in TRIM_KINDS for m in parts.pop(k)]
    mask, quality, fmt, plain = compose_masks(parts, im.size, guards, im)
    quality["wall_attempts"] = attempts
    quality["wall_model"] = endpoint.rsplit("/", 2)[-2]
    warnings_out = ["Could not check for: " + ", ".join(missed) + ". Look closely at those before trusting the preview."] if missed else []
    object_map, objects = object_layers(parts, guards, (im.height, im.width), plain)
    floor = floor_layer(parts.get("floor"), plain, object_map, (im.height, im.width), mask if fmt == 2 else None)
    return {"floor": floor, "mask": mask, "mask_format": fmt, "labels": plain, "object_map": object_map, "objects": objects, "quality": quality, "warnings": warnings_out, "model": endpoint.removeprefix("https://fal.run/")}


@app.route("/api/segment", methods=["POST", "OPTIONS"])
def segmentation():
    if request.method == "OPTIONS":
        return "", 204
    refused = refuse("segment")
    if refused:
        return refused
    if not os.getenv("FAL_KEY"):
        return error("Segmentation provider is not configured", 503)
    if not SLOT.acquire(blocking=False):
        return error("Another beta request is active", 429)
    try:
        im = clean_input()
        encoded = data_uri(im, "JPEG")
        found = analyze(im, encoded)
        return jsonify(photo=data_uri(gentle_cleanup(im), "JPEG"), original=encoded, mask=data_uri(found["mask"]), mask_format=found["mask_format"], labels=data_uri(found["labels"]), object_map=data_uri(found["object_map"]), floor=data_uri(found["floor"]), objects=found["objects"], quality=found["quality"], warnings=found["warnings"], model=found["model"], note="Review boundaries before using. Wall identities apply to this photograph only.")
    except requests.RequestException as exc:
        return provider_failure("Fal.ai", exc)
    except MaskValidationError as exc:
        return error(f"Mask validation: {exc}. Original retained.", 422)
    except (ValueError, binascii.Error, OSError, Image.DecompressionBombWarning) as exc:
        app.logger.warning("Segmentation validation: %s", type(exc).__name__)
        return error("Image or masks failed validation. Use manual outlines or try a clearer photo.", 422)
    except Exception:
        return error("AI processing failed. No automatic preview released.", 502)
    finally:
        SLOT.release()

@app.route("/api/retouch", methods=["POST", "OPTIONS"])
def retouch():
    if request.method == "OPTIONS":
        return "", 204
    if not authorized():
        return error("Private beta access token required", 401)
    if not os.getenv("OPENAI_API_KEY"):
        return error("Image editing provider is not configured", 503)
    if not SLOT.acquire(blocking=False):
        return error("Another beta request is active", 429)
    stage = "input"
    try:
        im = clean_input()
        if not reserve(7):
            return error("Beta daily usage limit reached", 429)
        j = request.get_json(silent=True) or {}
        empty_room = j.get("declutter") is True
        prompt = RETOUCH + (RETOUCH_EMPTY if empty_room else RETOUCH_KEEP)
        model = os.getenv("OPENAI_IMAGE_MODEL", "gpt-image-2.6-sunburst")
        quality = os.getenv("OPENAI_IMAGE_QUALITY", "high")
        # Ask for the photo's own shape back so the result lines up with the original.
        tries = [(model, quality, edit_size(*im.size))]
        if (model, quality) != (FALLBACK_EDIT_MODEL, "medium") or tries[0][2]:
            tries.append((FALLBACK_EDIT_MODEL, "medium", None))     # the V8 request, known to work
        stage = "OpenAI request"
        r = None
        for n, (m, q, size) in enumerate(tries):
            body = {"model": m, "images": [{"image_url": data_uri(im, "JPEG")}], "prompt": prompt, "store": False, "quality": q, "output_format": "jpeg", "n": 1}
            if size:
                body["size"] = size
            r = requests.post(EDIT_ENDPOINT, headers={"Authorization": "Bearer " + os.environ["OPENAI_API_KEY"]}, json=body, timeout=(10, 165), allow_redirects=False)
            # A rejected model or setting falls back once; billing, key and rate problems do not.
            if r.status_code in (400, 403, 404) and n + 1 < len(tries):
                app.logger.warning("OpenAI edit with %s/%s/%s refused (HTTP %s); retrying with fallback", m, q, size, r.status_code)
                continue
            break
        r.raise_for_status()
        stage = "OpenAI output"
        image = r.json()["data"][0]["b64_json"]
        with Image.open(io.BytesIO(base64.b64decode(image, validate=True))) as result:
            result = result.convert("RGB")
            same_shape = abs((result.width / result.height) / (im.width / im.height) - 1) <= .03
            if same_shape:
                result = result.resize(im.size, Image.Resampling.LANCZOS)
            else:
                result.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
            output = data_uri(Image.fromarray(np.asarray(result)), "JPEG")
        return jsonify(preview=output, model=m, same_shape=same_shape, furniture_removed=empty_room, note="Generative AI edit. Compare with the original; shapes are not guaranteed, so never use it for measurement.")
    except requests.RequestException as exc:
        return provider_failure("OpenAI", exc)
    except (ValueError, OSError, binascii.Error, Image.DecompressionBombWarning) as exc:
        app.logger.warning("Image edit validation stage=%s type=%s", stage, type(exc).__name__)
        return error(f"Image validation failed at {stage}.", 422 if stage == "input" else 502)
    except Exception as exc:
        app.logger.warning("Image edit failed stage=%s type=%s", stage, type(exc).__name__)
        return error(f"Image edit failed at {stage}.", 502)
    finally:
        SLOT.release()


@app.route("/api/edit", methods=["POST", "OPTIONS"])
def edit():
    """Take one or more objects out of a prepared photo.

    Only the area around the object is replaced; every other pixel of the photo
    comes back exactly as it was sent. Then the newly visible wall and baseboard
    are found and added to the paintable outline.
    """
    if request.method == "OPTIONS":
        return "", 204
    refused = refuse("empty" if (request.get_json(silent=True) or {}).get("empty") is True else "picture")      # the furniture-free picture goes with a room; any other redraw is an AI picture
    if refused:
        return refused
    if not (os.getenv("OPENAI_API_KEY") and os.getenv("FAL_KEY")):
        return error("Image editing is not configured", 503)
    if not SLOT.acquire(blocking=False):
        return error("Another beta request is active", 429)
    stage = "input"
    try:
        im = clean_input()
        j = request.get_json(silent=True) or {}
        size, shape = im.size, (im.height, im.width)
        plain = png_layer(j.get("labels"), size, "Outline")[:, :, 0]
        layers = png_layer(j.get("object_map"), size, "Object map")
        labels = np.where(plain <= 9, plain, 0).astype(np.uint8)
        obj_ids, other, unnamed = layers[:, :, 0].copy(), layers[:, :, 1] > 0, layers[:, :, 2] > 0
        encoded = data_uri(im, "JPEG")
        remove, find = j.get("remove"), j.get("find")
        kinds = j.get("kinds") if isinstance(j.get("kinds"), dict) else {}
        kind_of = lambda i: str(kinds.get(str(i), ""))
        empty = j.get("empty") is True
        named = False
        if empty:
            # Everything movable goes; the model is not shown outlines, it clears the room itself.
            removed_ids = [int(i) for i in np.unique(obj_ids) if i]
            target = obj_ids > 0
            what, window_behind, described = "room", np.zeros(shape, bool), "furniture"
        elif isinstance(find, str) and find.strip():
            # A thing the customer named that was not in our list: look for it, then remove it.
            noun = re.sub(r"\s+", " ", find.strip().lower())
            if not re.fullmatch(r"[a-z][a-z '\-]{1,29}", noun) or len(noun.split()) > 4:
                raise MaskValidationError("Name one thing to remove, in a few plain words")
            stage = "search"
            if not reserve(1):
                return error("Beta daily usage limit reached", 429)
            hits, _, _ = segment("object", encoded, size, noun)
            target = union(hits, shape)
            if not .0003 <= float(target.mean()) <= .5:
                raise MaskValidationError(f"Could not find a {noun} in this photo")
            if np.count_nonzero(target & (labels > 0)) > .6 * np.count_nonzero(target):
                raise MaskValidationError("That is part of the room itself, so it cannot be removed")
            # objects we already knew about that this covers are gone too
            removed_ids = [int(i) for i in np.unique(obj_ids[target]) if i and np.count_nonzero((obj_ids == i) & target) >= .6 * np.count_nonzero(obj_ids == i)]
            what, window_behind, described, named = noun, np.zeros(shape, bool), noun, True
        elif isinstance(remove, list) and remove and all(isinstance(i, int) and 1 <= i <= 60 for i in remove):
            removed_ids = sorted(set(remove))
            target = np.isin(obj_ids, removed_ids)
            if not target.any():
                raise MaskValidationError("That object is no longer in the photo")
            names = {str(kinds.get(str(i), "")) for i in removed_ids}
            what = "blinds" if names == {"blinds"} else "curtains" if names == {"curtain"} else "picture" if names == {"art"} else "television" if names == {"tv"} else "furniture" if names <= {"furniture", ""} else "things"
            # what is behind blinds and curtains is a window, which stays unpainted
            window_behind = np.isin(obj_ids, [i for i in removed_ids if str(kinds.get(str(i), "")) in WINDOW_COVERS])
            words = {"furniture": "furniture and everything sitting on it", "art": "picture on the wall", "curtain": "curtains", "blinds": "window blinds", "tv": "television"}
            described = " and the ".join(sorted(words[n] for n in names if n in words)) or words["furniture"]
        else:
            raise MaskValidationError("Nothing to remove was named")
        # Furniture, and anything big that was asked for by name, is taken out by redrawing the whole
        # photo; flat things on a wall (pictures, blinds, curtains, a TV) by patching just that spot.
        furniture = any(kind_of(i) == "furniture" for i in removed_ids)
        if empty or (os.getenv("FURNITURE_REMOVAL", "whole").strip().lower() != "patch" and (furniture or (named and float(target.mean()) >= .02))):
            if not can_afford(7 + len(PROMPTS)):
                return error("Beta daily usage limit reached", 429)
            reserve(7)
            stage = "OpenAI request"
            words = {"furniture": "furniture", "art": "picture on the wall", "curtain": "curtains", "blinds": "window blinds", "tv": "television"}
            listed = described if named else " and the ".join(sorted({words[kind_of(i)] for i in removed_ids if kind_of(i) in words})) or "furniture"
            photo = Image.fromarray(redraw_without(im, target, listed, empty))
            stage = "outline"
            sent = data_uri(photo, "JPEG")
            found = analyze(photo, sent)
            fresh = np.asarray(found["labels"])
            return jsonify(photo=sent, mask=data_uri(found["mask"]), mask_format=found["mask_format"], labels=data_uri(found["labels"]), object_map=data_uri(found["object_map"]), floor=data_uri(found["floor"]), objects=found["objects"],
                           removed=removed_ids, what=what, whole=True, same_walls=same_walls(labels, fresh), newly_paintable=round(float(((fresh > 0) & (labels == 0)).mean()), 4),
                           warnings=found["warnings"], note="AI redrew the photo without the removed things. Treat it as a sketch.")
        s = max(size) / 1280

        def margin_around(mask):
            """The thing plus room for its edge and the shadow where it touches the wall or floor."""
            out = np.zeros(shape, bool)
            flat = np.isin(obj_ids, [i for i in removed_ids if str(kinds.get(str(i), "")) in ("blinds", "curtain", "art", "tv")]) & mask
            for part, px in ((flat, 10), (mask & ~flat, 28)):
                if part.any():
                    grow = max(4, int(round(px * s)))
                    out |= cv2.dilate(part.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * grow + 1, 2 * grow + 1))) > 0
            return out

        region = margin_around(target)
        # Bits nobody could name that were counted with a neighbouring piece: if most of such a bit
        # lies in the area being redrawn, it goes too, rather than staying behind as a blank patch.
        neighbours = unnamed & (obj_ids > 0) & ~target
        if (neighbours & region).any():
            count, comp, stats, _ = cv2.connectedComponentsWithStats(neighbours.astype(np.uint8), connectivity=8)
            inside = np.bincount(comp[region], minlength=count)
            taken = [c for c in range(1, count) if inside[c] >= .5 * stats[c, cv2.CC_STAT_AREA]]
            if taken:
                target = target | np.isin(comp, taken)
                region = margin_around(target)
        # Everything else that is to stay keeps its own pixels, even inside the redrawn area.
        staying = ((obj_ids > 0) | other) & ~target
        grow = max(4, int(round(28 * s)))
        if region.mean() > .6:
            raise MaskValidationError("That would replace most of the photo")
        if not reserve(9):
            return error("Beta daily usage limit reached", 429)
        stage = "OpenAI request"
        redrawn = erase_with_ai(im, region, described)
        # Blend the redrawn area in softly; beyond the blend zone the photo is untouched.
        blend = max(3.0, min(grow, 12 * s) / 2.5)
        edge = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * int(3 * blend) + 1, 2 * int(3 * blend) + 1))
        outer = cv2.dilate(region.astype(np.uint8), edge) > 0
        alpha = cv2.GaussianBlur(region.astype(np.float32), (0, 0), blend)
        alpha[~outer] = 0
        alpha *= 1 - cv2.GaussianBlur(staying.astype(np.float32), (0, 0), 1.2)
        before = np.asarray(im, dtype=np.float32)
        patch = redrawn.astype(np.float32)
        ring = outer & ~region
        if ring.sum() > 200:
            patch += (before[ring].mean(axis=0) - patch[ring].mean(axis=0)).clip(-24, 24)
        after = np.clip(before + (patch - before) * alpha[:, :, None], 0, 255).round().astype(np.uint8)
        after[alpha == 0] = np.asarray(im)[alpha == 0]
        photo = Image.fromarray(after)
        stage = "outline"
        sent = data_uri(photo, "JPEG")
        with ThreadPoolExecutor(max_workers=2) as pool:
            wall_job = pool.submit(segment_optional, "wall", sent, size)
            base_job = pool.submit(segment_optional, "trim", sent, size)
            walls, weak_walls, wall_missed = wall_job.result()
            base, weak_base, _ = base_job.result()
        obj_ids[np.isin(obj_ids, removed_ids) | target] = 0      # also a named thing that was counted as part of a bigger piece
        filled = refine.fill_removed(labels, region, walls or weak_walls, union(base + weak_base, shape))
        other = other | (window_behind & (filled == 0))           # the window that was behind the blinds or curtains
        protected = (obj_ids > 0) | other
        filled[region & protected & (labels == 0)] = 0           # never fill onto something that is still there
        filled = refine.fill_wall_holes(filled, after, region, protected | union(base + weak_base, shape))
        # Even out the wall light where the object stood (its leftover shadow, an off-tone fill),
        # before the edge clean-up looks at colours. A nicety: the edit still stands without it.
        try:
            after = refine.even_wall_light(after, filled, region)
            photo = Image.fromarray(after)
        except Exception as exc:
            app.logger.warning("wall evening failed: %s", type(exc).__name__)
        final, packed_out = refine.reclean_region(after, filled, protected, region) if cleanup_enabled() else (filled, refine.encode(filled, protected))
        layers_out = np.zeros(shape + (3,), np.uint8)
        layers_out[:, :, 0] = obj_ids
        layers_out[:, :, 1] = np.where(other, 255, 0)
        layers_out[:, :, 2] = np.where(unnamed & (obj_ids > 0), 255, 0)
        warnings_out = ["The wall behind it could not be checked, so it may not take paint yet."] if wall_missed else []
        return jsonify(photo=data_uri(photo, "JPEG"), mask=data_uri(Image.fromarray(packed_out)), mask_format=2, labels=data_uri(Image.fromarray(final)), object_map=data_uri(Image.fromarray(layers_out)), removed=removed_ids, what=what, newly_paintable=round(float(((final > 0) & (labels == 0)).mean()), 4), warnings=warnings_out, note="AI redrew the area behind the removed object. Treat it as a sketch.")
    except requests.RequestException as exc:
        return provider_failure("OpenAI" if stage == "OpenAI request" else "Fal.ai", exc)
    except MaskValidationError as exc:
        return error(str(exc) if stage != "outline" else f"The room was redrawn, but its walls could not be found again ({exc}). Nothing was changed.", 422)
    except (ValueError, binascii.Error, OSError, KeyError, Image.DecompressionBombWarning) as exc:
        app.logger.warning("Edit validation stage=%s type=%s", stage, type(exc).__name__)
        return error("The photo or its outline could not be read. Try again." if stage == "input" else f"The edit failed at {stage}.", 422 if stage == "input" else 502)
    except Exception as exc:
        app.logger.warning("Edit failed stage=%s type=%s", stage, type(exc).__name__)
        return error(f"The edit failed at {stage}.", 502)
    finally:
        SLOT.release()


# Painter matching (its own module): customers send a job file to painters and get replies.
match.init(app, lambda: allow.check("light") is None)      # looking up and writing to local pros: for anyone once free use is on
accounts.init(app)
proposals.init(app)      # a business account's proposals to its own customers (V55)
allow.init(app)
pay.init(app)            # buying more rooms and AI pictures: a pack (V58) and a monthly plan (V60), test money only in this pass
join.init(app)           # a business account asks to be listed for leads, and the owner approves it (V62)
leadfee.init(app)        # what a listed business pays to see how to reach a homeowner who chose it (V65), test money only

# Room scan (its own module): one look at all the photos to size the room up for the estimate.
scan.init(app, lambda: allow.check("scan") is None, reserve)

# Lab (its own module): try-outs for the next visualizer, on a page apart from the customer flow.
@app.get("/vendor/model-viewer/model-viewer-umd.min.js")
def lab_viewer():
    return send_file(ROOT / "vendor" / "model-viewer" / "model-viewer-umd.min.js", mimetype="text/javascript")

import sys
lab.init(sys.modules[__name__])
