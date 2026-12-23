"""Private beta: server-side segmentation and optional generative photo cleanup."""
import base64, binascii, hmac, io, os, threading, datetime, warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse
import numpy as np
import requests
from PIL import Image, ImageOps, ImageEnhance, ImageFilter
from flask import Flask, request, jsonify, send_file

try:
    from . import refine
except ImportError:  # run as a plain script
    import refine

ROOT = Path(__file__).resolve().parent.parent
app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 16_000_000
warnings.simplefilter("error", Image.DecompressionBombWarning)
ORIGIN = "https://gene833.github.io"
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
    "outlet": "electrical outlet",
}
# What each detection is used for. Trim and doors can be painted on request;
# everything under PROTECT is never painted.
TRIM_KINDS = ("trim", "door_trim", "window_trim", "crown")
PROTECT_KINDS = ("window", "furniture", "fixtures", "art", "curtain", "outlet")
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


def cleanup_enabled():
    return os.getenv("MASK_CLEANUP", "on").strip().lower() not in ("0", "off", "false", "no")


@app.after_request
def headers(resp):
    if request.headers.get("Origin") == ORIGIN:
        resp.headers["Access-Control-Allow-Origin"] = ORIGIN
        resp.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
        resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        resp.headers["Vary"] = "Origin"
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["X-Frame-Options"] = "DENY"
    return resp

@app.get("/")
def index():
    return send_file(ROOT / "index.html")

@app.get("/classic.html")
def classic():
    return send_file(ROOT / "classic.html")

@app.get("/healthz")
def health():
    return jsonify(status="ok", version="9.0", mask_cleanup=cleanup_enabled(), segmentation_configured=bool(os.getenv("FAL_KEY") and os.getenv("BETA_ACCESS_TOKEN")), edit_configured=bool(os.getenv("OPENAI_API_KEY") and os.getenv("BETA_ACCESS_TOKEN")))

def authorized():
    secret = os.getenv("BETA_ACCESS_TOKEN", "")
    value = request.headers.get("Authorization", "")
    return len(secret) >= 24 and hmac.compare_digest(value.encode(), ("Bearer " + secret).encode())

def reserve(units):
    with LOCK:
        day = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
        if COUNTER["day"] != day:
            COUNTER.update(day=day, calls=0)
        limit = max(1, min(500, int(os.getenv("BETA_DAILY_CALLS", "100"))))
        if COUNTER["calls"] + units > limit:
            return False
        COUNTER["calls"] += units
        return True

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
    return Image.fromarray(out), quality, fmt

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

@app.route("/api/segment", methods=["POST", "OPTIONS"])
def segmentation():
    if request.method == "OPTIONS":
        return "", 204
    if not authorized():
        return error("Private beta access token required", 401)
    if not os.getenv("FAL_KEY"):
        return error("Segmentation provider is not configured", 503)
    if not SLOT.acquire(blocking=False):
        return error("Another beta request is active", 429)
    try:
        im = clean_input()
        encoded = data_uri(im, "JPEG")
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
        missed = [v[2] for v in found.values() if v[2]]
        # Unsure detections of baseboard and casing still keep wall paint off that spot:
        # they sit at a wall's edge, where being wrong costs a thin sliver at most.
        # Unsure objects and crown molding are ignored; a wrong guess there would
        # leave a bare patch or band in the middle of a wall.
        guards = [m for k in ("trim", "door_trim", "window_trim") for m in found[k][1]]
        parts["wall"] = walls
        parts["trim"] = [m for k in TRIM_KINDS for m in parts.pop(k)]
        mask, quality, fmt = compose_masks(parts, im.size, guards, im)
        quality["wall_attempts"] = attempts
        quality["wall_model"] = endpoint.rsplit("/", 2)[-2]
        warnings_out = ["Could not check for: " + ", ".join(missed) + ". Look closely at those before trusting the preview."] if missed else []
        return jsonify(photo=data_uri(gentle_cleanup(im), "JPEG"), original=encoded, mask=data_uri(mask), mask_format=fmt, quality=quality, warnings=warnings_out, model=endpoint.removeprefix("https://fal.run/"), note="Review boundaries before using. Wall identities apply to this photograph only.")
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
