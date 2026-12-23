"""Private beta: server-side segmentation and optional generative photo cleanup."""
import base64, binascii, hmac, io, os, threading, datetime, warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse
import numpy as np
import requests
from PIL import Image, ImageOps, ImageEnhance, ImageFilter
from flask import Flask, request, jsonify, send_file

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
PROMPTS = {
    "wall": "wall",
    "ceiling": "ceiling",
    "trim": "baseboard",
    "door_trim": "door frame",
    "window_trim": "window frame",
    "door": "door",
    "window": "window",
    "furniture": "furniture",
    "fixtures": "light fixture",
}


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

@app.get("/healthz")
def health():
    return jsonify(status="ok", version="8.0", segmentation_configured=bool(os.getenv("FAL_KEY") and os.getenv("BETA_ACCESS_TOKEN")), edit_configured=bool(os.getenv("OPENAI_API_KEY") and os.getenv("BETA_ACCESS_TOKEN")))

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
    if not reserve(1):
        raise MaskValidationError("Private beta daily usage limit reached")
    prompt = prompt or PROMPTS[kind]
    response = requests.post(endpoint, headers={"Authorization": "Key " + os.environ["FAL_KEY"], "X-Fal-Store-IO": "0", "X-Fal-Request-Start-Timeout": "20"}, json={"image_url": image, "prompt": prompt, "apply_mask": False, "sync_mode": True, "output_format": "png", "return_multiple_masks": True, "max_masks": 12 if kind == "wall" else 20, "include_scores": True}, timeout=(8, 40), allow_redirects=False)
    response.raise_for_status()
    j = response.json()
    masks = j.get("masks")
    if not isinstance(masks, list):
        raise MaskValidationError(f"{kind}: missing segmentation masks")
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
        if kind != "wall" and score is not None and score < .25:
            continue
        try:
            mask = parse_mask(item.get("url"), size)
        except (ValueError, OSError) as exc:
            if isinstance(exc, MaskValidationError):
                raise MaskValidationError(f"{kind}: {exc}") from None
            raise MaskValidationError(f"{kind}: mask could not be decoded") from None
        area = float(mask.mean())
        areas.append(round(area, 4))
        if mask.sum() < 6 or (kind == "wall" and not .005 <= area <= .85):
            continue
        if kind == "wall" and score is not None and score < .25:
            if score >= .10:
                weak.append(mask)
            continue
        results.append(mask)
    if kind == "wall" and not results:
        results = weak
    # Deduplicate nearly identical wall candidates. Retain distinct surfaces.
    if kind == "wall":
        unique = []
        for mask in results:
            if not any(np.count_nonzero(mask & other) / max(1, np.count_nonzero(mask | other)) > .85 for other in unique):
                unique.append(mask)
        results = unique
    app.logger.info("segmentation category=%s prompt=%s returned=%d retained=%d areas=%s", kind, prompt, len(masks), len(results), areas)
    return results, {"prompt": prompt, "returned": len(masks), "retained": len(results), "areas": areas}


def union(masks, shape):
    out = np.zeros(shape, dtype=bool)
    for mask in masks:
        out |= mask
    return out

def compose_masks(parts, size):
    w, h = size
    shape = (h, w)
    wall = union(parts["wall"], shape)
    ceiling = union(parts["ceiling"], shape)
    trim = union(parts["trim"], shape)
    doors = union(parts["door"], shape)
    protected = union(parts["window"] + parts["furniture"] + parts["fixtures"], shape)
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
    return Image.fromarray(out), {"wall_coverage": round(cover, 3), "detected_wall_instances": len(walls), "ceiling_detected": bool(np.any(labels == 7)), "trim_detected": bool(np.any(labels == 8)), "door_detected": bool(np.any(labels == 9)), "quality": "unverified; inspect boundaries"}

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
            walls, diagnostic = segment("wall", encoded, im.size, prompt, endpoint)
            attempts.append(diagnostic)
            if walls:
                break
        if not walls:
            summary = "; ".join(f"{d['prompt']}: {d['returned']} returned, {d['retained']} usable" for d in attempts)
            raise MaskValidationError("No usable wall mask after fallback attempts (" + summary + ")")
        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = {k: pool.submit(segment, k, encoded, im.size) for k in PROMPTS if k != "wall"}
            parts = {k: f.result()[0] for k, f in futures.items()}
        parts["wall"] = walls
        parts["trim"] += parts.pop("door_trim") + parts.pop("window_trim")
        mask, quality = compose_masks(parts, im.size)
        quality["wall_attempts"] = attempts
        quality["wall_model"] = endpoint.rsplit("/", 2)[-2]
        return jsonify(photo=data_uri(gentle_cleanup(im), "JPEG"), original=encoded, mask=data_uri(mask), quality=quality, model=endpoint.removeprefix("https://fal.run/"), note="Review boundaries before using. Wall identities apply to this photograph only.")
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
        prompt = ("Polish this exact room photograph like a real estate photographer: improve exposure, neutral white balance and subtle contrast. Remove minor loose clutter only. Preserve the camera viewpoint, room layout, wall boundaries, windows, door openings, molding, fixtures, large furniture and all architectural details. Do not recolor the walls or redesign the room.")
        stage = "OpenAI request"
        r = requests.post(EDIT_ENDPOINT, headers={"Authorization": "Bearer " + os.environ["OPENAI_API_KEY"]}, json={"model": os.getenv("OPENAI_IMAGE_MODEL", "gpt-image-2.6-flare"), "images": [{"image_url": data_uri(im, "JPEG")}], "prompt": prompt, "store": False, "quality": "medium", "output_format": "jpeg", "n": 1}, timeout=(10, 150), allow_redirects=False)
        r.raise_for_status()
        stage = "OpenAI output"
        image = r.json()["data"][0]["b64_json"]
        with Image.open(io.BytesIO(base64.b64decode(image, validate=True))) as result:
            result = result.convert("RGB")
            result.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
            output = data_uri(Image.fromarray(np.asarray(result)), "JPEG")
        return jsonify(preview=output, note="Generative AI edit. Compare with the original; not validated for geometry and never used for measurement or recoloring.")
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
