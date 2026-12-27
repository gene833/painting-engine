"""Lab: try-outs for the next visualizer, kept apart from the customer flow.

The lab page (lab.html) builds a "room model" from one photo with the app's ordinary steps:
find the surfaces and things, then empty the room. Two more steps live here:

  POST /api/lab/3d       one object from the photo, rebuilt as a 3D model (Fal: SAM 3D Objects)
  POST /api/lab/finish   a hand-arranged picture of the room, re-rendered as one natural photograph;
                         changes the customer asked for in words are made in the same pass, and with
                         nothing arranged by hand it is a plain edit of the picture in the customer's words

Both need the access code and the customer's consent flag, count against the same daily budget,
and say how long they took. They do not take the one-at-a-time slot the room analysis uses, so a
render can run while the room is still being emptied in the background. Nothing is stored: the
3D file is fetched from Fal's file host once and passed straight to the page.
"""
import base64, io, os, re, time
from urllib.parse import urlparse

import numpy as np
import requests
from PIL import Image

MODEL_3D = "https://fal.run/fal-ai/sam-3/3d-objects"
FAL_HOSTS = ("v3.fal.media", "v3a.fal.media", "v3b.fal.media", "v3c.fal.media", "fal.media")
COST_3D, COST_FINISH = 2, 7            # units of the daily budget; one unit is about one cent
MAX_GLB = 24_000_000

FINISH = ("This is a real photograph of a room that has been rearranged by hand: some things were cut out and set down in a new spot, "
          "and some surfaces were given a new color or new flooring. Turn it into one natural photograph of exactly this arrangement. "
          "Keep the camera, the framing, the room and every object exactly where they are now. Keep the wall colors and the flooring exactly as they are now. "
          "Give each thing a soft, natural contact shadow where it stands, match its lighting to the room, and clean up cut-out edges, halos and seams. "
          "Do not add, remove, move, resize, rotate or restyle anything.")
# Nothing was arranged by hand and the customer only said what they want: a plain edit of the picture as it is.
EDIT = ("This is a photograph of a room, and the customer has asked for changes to it. Make the changes listed next so they look real in this room, with natural light and shadows. "
        "Keep everything else exactly as it is: the camera, the framing, the room, every other object, the wall colors and the flooring. Changes: ")
# When the customer has also said what they want in words, the same pass carries those out.
ASKED = (" One exception: the customer asked for the changes listed next. Make each of them so it looks real in this room, "
         "and change nothing else: ")


def fal_file(value):
    """The bytes of a file Fal made. Only Fal's own file hosts, https, no redirects, and a size cap."""
    src = value.get("url") if isinstance(value, dict) else value
    if not isinstance(src, str):
        return None
    if src.startswith("data:") and ";base64," in src[:80]:
        raw = base64.b64decode(src.split(",", 1)[1], validate=True)
        return raw if len(raw) <= MAX_GLB else None
    url = urlparse(src)
    if url.scheme != "https" or url.netloc not in FAL_HOSTS or not url.path.startswith("/files/") or url.fragment:
        return None
    with requests.get(src, stream=True, timeout=(8, 60), allow_redirects=False) as response:
        if response.status_code != 200:
            return None
        chunks = bytearray()
        for chunk in response.iter_content(65536):
            chunks.extend(chunk)
            if len(chunks) > MAX_GLB:
                return None
        return bytes(chunks)


def init(A):
    """Attach the lab's routes. A is the main app module, whose guards and helpers are reused as they are."""
    app, jsonify, request = A.app, A.jsonify, A.request

    def gate(*keys, kind="other"):
        refused = A.refuse(kind)      # the access code, or free use of this kind of step (allow.py)
        if refused:
            return refused
        if not all(os.getenv(k) for k in keys):
            return A.error("That step is not set up on the server", 503)
        return None

    @app.route("/api/lab/3d", methods=["POST", "OPTIONS"])
    def lab_3d():
        if request.method == "OPTIONS":
            return "", 204
        refused = gate("FAL_KEY", kind="light")
        if refused:
            return refused
        try:
            im = A.clean_input()
            j = request.get_json(silent=True) or {}
            thing = A.png_layer(j.get("mask"), im.size, "Object outline")[:, :, 0] >= 128
            share = float(thing.mean())
            if not .002 <= share <= .7:
                return A.error("Pick one object. That outline is too small or covers most of the photo.", 422)
            name = re.sub(r"[^a-z ]", "", str(j.get("name") or "").lower())[:30].strip() or "furniture"
            if not A.reserve(COST_3D):
                return A.error("Beta daily usage limit reached", 429)
            started = time.time()
            outline = Image.fromarray(np.where(thing, 255, 0).astype(np.uint8))
            headers = {"Authorization": "Key " + os.environ["FAL_KEY"], "X-Fal-Store-IO": "0", "X-Fal-Request-Start-Timeout": "90",
                       "X-Fal-Object-Lifecycle-Preference": '{"expiration_duration_seconds": 3600}'}
            body = {"image_url": A.data_uri(im, "JPEG"), "mask_urls": [A.data_uri(outline)], "export_textured_glb": True, "seed": 7}
            r = requests.post(MODEL_3D, headers=headers, json=body, timeout=(10, 170), allow_redirects=False)
            how = "outline"
            if r.status_code in (400, 422):      # the outline was not taken as sent: let the service find the thing by name instead
                app.logger.warning("SAM 3D refused the outline (HTTP %s); asking by name", r.status_code)
                body = {"image_url": body["image_url"], "prompt": name, "export_textured_glb": True, "seed": 7}
                r = requests.post(MODEL_3D, headers=headers, json=body, timeout=(10, 170), allow_redirects=False)
                how = "name"
            r.raise_for_status()
            out = r.json()
            singles = out.get("individual_glbs") if isinstance(out.get("individual_glbs"), list) else []
            glb = fal_file(out.get("model_glb")) or next((b for b in map(fal_file, singles[:1]) if b), None)
            if not glb or glb[:4] != b"glTF":
                return A.error("The 3D service did not return a model that could be used for that object.", 502)
            return jsonify(glb="data:model/gltf-binary;base64," + base64.b64encode(glb).decode(), bytes=len(glb), found_by=how,
                           seconds=round(time.time() - started, 1), units=COST_3D, model="fal-ai/sam-3/3d-objects")
        except requests.RequestException as exc:
            return A.provider_failure("Fal.ai", exc)
        except (ValueError, OSError) as exc:
            app.logger.warning("Lab 3D validation: %s", type(exc).__name__)
            return A.error("The photo or the object outline could not be read.", 422)
        except Exception:
            return A.error("The 3D step failed. Nothing was changed.", 502)

    @app.route("/api/lab/finish", methods=["POST", "OPTIONS"])
    def lab_finish():
        if request.method == "OPTIONS":
            return "", 204
        refused = gate("OPENAI_API_KEY", kind="picture")
        if refused:
            return refused
        try:
            im = A.clean_input()
            j = request.get_json(silent=True) or {}
            notes = [re.sub(r"[^A-Za-z0-9 ,'-]", "", str(n))[:60].strip() for n in (j.get("changes") if isinstance(j.get("changes"), list) else [])[:8]]
            notes = [n for n in notes if n]
            asked = [re.sub(r"\s+", " ", re.sub(r"[^A-Za-z0-9 ,'-]", "", n)).strip()[:120] for n in (j.get("requests") if isinstance(j.get("requests"), list) else [])[:20] if isinstance(n, str)]
            asked = [n for n in asked if len(n) >= 3][:5]
            listed = " ".join(f"({i}) {n}." for i, n in enumerate(asked, 1))
            if asked and not notes:
                prompt = EDIT + listed
            else:
                prompt = FINISH + (" What was changed by hand: " + "; ".join(notes) + "." if notes else "") + (ASKED + listed if asked else "")
            if not A.reserve(COST_FINISH):
                return A.error("Beta daily usage limit reached", 429)
            model = os.getenv("OPENAI_FINISH_MODEL") or os.getenv("OPENAI_IMAGE_MODEL", "gpt-image-2.6-sunburst")
            quality = os.getenv("OPENAI_IMAGE_QUALITY", "high")
            tries = [{"model": model, "quality": quality, "prompt": prompt}]
            if (model, quality) != (A.FALLBACK_EDIT_MODEL, "medium"):
                tries.append({"model": A.FALLBACK_EDIT_MODEL, "quality": "medium", "prompt": prompt, "exact": False})
            started = time.time()
            done = A.ask_image_model(im, tries)
            return jsonify(photo=A.data_uri(Image.fromarray(done), "JPEG"), seconds=round(time.time() - started, 1), units=COST_FINISH, model=model, requests=len(asked))
        except requests.RequestException as exc:
            return A.provider_failure("OpenAI", exc)
        except A.MaskValidationError as exc:
            return A.error(str(exc) + ". Nothing was changed.", 422)
        except (ValueError, OSError, KeyError) as exc:
            app.logger.warning("Lab finish validation: %s", type(exc).__name__)
            return A.error("That picture could not be read.", 422)
        except Exception:
            return A.error("The finishing step failed. Nothing was changed.", 502)
