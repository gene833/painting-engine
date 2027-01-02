"""Run the whole app on this machine with stand-in AI providers (no keys, no cost).

    python tests/run_local.py            then open http://localhost:8765
    access code: local-test-access-code-000000
    owner page:  http://localhost:8765/admin.html   password: local-owner-password

The stand-ins only know the built-in test room (tests/room.jpg is written on start).
"""
import os, sys
here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here)); sys.path.insert(0, here)
os.environ.setdefault("BETA_ACCESS_TOKEN", "local-test-access-code-000000")
os.environ.setdefault("FAL_KEY", "stand-in"); os.environ.setdefault("OPENAI_API_KEY", "stand-in")
os.environ.setdefault("BETA_DAILY_CALLS", "500")   # local stand-ins cost nothing
# painter matching: a throwaway database and an owner password for this machine only
import tempfile
os.environ.setdefault("DATABASE_URL", "sqlite:///" + os.path.join(tempfile.mkdtemp(prefix="paint-match-"), "match.db"))
os.environ.setdefault("ADMIN_PASSWORD", "local-owner-password")
os.environ.setdefault("GOOGLE_PLACES_KEY", "local-google-key-000000000000")
os.environ.setdefault("GOOGLE_CLIENT_ID", "local-test.apps.googleusercontent.com")      # accounts: Google is stood in for below
from PIL import Image
import fake_providers as F, room_scene as scene
from ai_beta import app as A

img, truth, prot = scene.build(blinds=True, on_top=True)      # a TV and a lamp stand on the dresser
Image.fromarray(img).save(os.path.join(here, "room.jpg"), quality=92)


def answers(t, pr):
    p = scene.detector(t, pr, miss_baseboard=True, leak_small=False, amp=6.0)
    return {"wall": p["wall"], "ceiling": p["ceiling"], "baseboard": p["trim"][:-1], "door frame": p["trim"][-1:], "door": p["door"], "window": p["window"],
            "furniture": p["furniture"], "light fixture": p["fixtures"], "window blinds": p["blinds"], "picture frame": p["art"], "television": p["tv"], "floor": p["floor"]}


# What the stand-in vision model says about the test room. Same size as the page's "medium", so
# estimates in the older checks do not move; the findings add two repairs.
SCAN = {"length_ft": 14, "width_ft": 12, "ceiling_ft": 8, "size_confidence": "medium", "size_basis": "door height", "doors": 2, "windows": 1, "closets": 0,
        "shape": "rectangular", "angled_walls": False, "ceiling_type": "flat", "ceiling_texture": "smooth", "wall_tone": "light", "crown_molding": False,
        "issues": [{"kind": "hole", "where": "left wall by the window", "size": "small", "count": 2, "photo": 1}, {"kind": "crack", "where": "above the door", "size": "medium", "count": 1, "photo": 1}], "notes": ""}


class Room:
    """Stand-in for both providers. Like the real ones it keeps no memory: it looks at the
    photo it is sent to see whether the dresser, the picture and the blinds are still there."""

    def __init__(self):
        self.rooms = {}

    def room(self, gone):
        key = tuple(sorted(gone))
        if key not in self.rooms:
            bare_img, t, pr = scene.build(blinds=True, on_top=True, skip=key)
            table = answers(t, pr)
            if "dresser" not in gone:
                table["dresser"] = table["furniture"]
                if "tv" not in gone:
                    table["tv"] = [pr == 8]              # found when asked for by name, not on the first look
            self.rooms[key] = (Image.fromarray(bare_img), table)
        return self.rooms[key]

    @staticmethod
    def missing(uri):
        import base64, io
        import numpy as np
        arr = np.asarray(Image.open(io.BytesIO(base64.b64decode(uri.split(",", 1)[1]))).convert("RGB")).astype(int)
        if arr.shape[:2] != prot.shape:
            return set()
        gone = set()
        if arr[prot == 2].mean() > 105:                                           # dark dresser no longer there
            gone.add("dresser")
        if arr[prot == 8].mean() > 90:                                            # dark TV no longer there
            gone.add("tv")
        if arr[prot == 4].mean() > 105:                                           # dark picture no longer there
            gone.add("picture")
        if (arr[prot == 7][:, 2] - arr[prot == 7][:, 0]).mean() > 15:             # blue glass showing instead of grey blinds
            gone.add("blinds")
        return gone

    def post(self, url, headers=None, json=None, **kw):
        if url.endswith("/v1/responses"):                                         # the room scan
            return F.make({}, scan=SCAN)(url, headers=headers, json=json, **kw)
        if url.endswith("/sam-3/3d-objects") or json.get("prompt", "").startswith(("This is a real photograph of a room that has been rearranged", "This is a photograph of a room, and the customer has asked")):
            return F.make({})(url, headers=headers, json=json, **kw)                 # the lab: a 3D model, or the finishing pass
        if "fal.run" in url:
            if json["prompt"] == "rug":
                return F.Reply(200, {"masks": [], "scores": []})
            return F.make(self.room(self.missing(json["image_url"]))[1])(url, headers=headers, json=json, **kw)
        gone = self.missing(json["images"][0]["image_url"])
        if "Remove all movable furniture" in json["prompt"]:                      # Empty the room: furniture and wall art go
            gone = gone | {"dresser", "picture"}
        if json.get("markup"):                                                    # an outline shows which things go
            import base64, io
            given = Image.open(io.BytesIO(base64.b64decode(json["images"][0]["image_url"].split(",", 1)[1])))
            if given.size == (prot.shape[1], prot.shape[0]):
                region = F._marked_region(json["markup"]["image_url"], given.size)
                for name, code in (("dresser", 2), ("picture", 4), ("blinds", 7), ("tv", 8)):  # which object is inside the outline
                    if (region & (prot == code)).sum() > 0.5 * (prot == code).sum():
                        gone = gone | {name}
        return F.make({}, removed_image=self.room(gone)[0])(url, headers=headers, json=json, **kw)


# Google's Places service is stood in for too: five listings near the test zip, with made-up numbers.
from fake_google import Google, listing
GOOGLE = Google([listing("local-brightside-0001", "Brightside Painting Co", 4.8, 212, phone="(609) 555-0171"),
                 listing("local-windsor-000002", "Windsor Pro Painters", 4.9, 31, at=(40.29, -74.58), phone="(609) 555-0172", credit="Example Data Co"),
                 listing("local-fivestar-00003", "Five Star Finish", 5.0, 3, at=(40.24, -74.50), phone="(609) 555-0173"),
                 listing("local-millstone-0004", "Millstone Painting", 4.6, 131, at=None, phone="(609) 555-0174"),
                 listing("local-hightstown-005", "Hightstown House Painters", 4.7, 38, at=(40.27, -74.52), phone="(609) 555-0175"),
                 listing("local-builder-000006", "Not A Painter Builders", 4.9, 400, types=("general_contractor",)),
                 listing("local-faraway-000007", "Far Away Painting", 5.0, 900, at=(41.3, -74.5)),
                 # flooring companies: Google has no category for them, so they are known by name or by the category words it shows
                 listing("local-gsfloor-000008", "Garden State Flooring", 4.8, 140, at=(40.26, -74.53), types=("store", "point_of_interest", "establishment"), phone="(609) 555-0181"),
                 listing("local-carpet-0000009", "Windsor Carpet & Tile", 4.6, 77, at=(40.28, -74.55), types=("home_goods_store", "store", "establishment"), phone="(609) 555-0182"),
                 listing("local-surfaces-00010", "Crafted Surfaces", 4.9, 23, at=(40.25, -74.51), types=("point_of_interest", "establishment"), shown="Flooring contractor", phone="(609) 555-0183"),
                 listing("local-bigbox-0000011", "Floor Depot Warehouse", 4.4, 2100, types=("hardware_store", "store", "establishment")),
                 # general contractors: a category Google reports back but cannot be asked for
                 listing("local-remodel-000012", "Mercer Home Remodeling", 4.7, 88, at=(40.27, -74.54), types=("general_contractor", "point_of_interest", "establishment"), phone="(609) 555-0191"),
                 listing("local-buildgrp-00013", "Princeton Build Group", 4.8, 51, at=(40.30, -74.60), types=("general_contractor", "establishment"), phone="(609) 555-0192")], zips={z: (40.2590, -74.5240) for z in ("08520", "08998", "08999")})
_room = Room()
# Google sign-in, stood in for: the "signed note" is test:<email>, and it is vouched for as Google would
import time as _time
from ai_beta import accounts as _accounts
def _claims(credential):
    if not str(credential).startswith("test:"):
        raise _accounts.Refused("Google did not accept that sign-in. Try again.", 401)
    email = str(credential)[5:]
    return {"aud": os.environ["GOOGLE_CLIENT_ID"], "iss": "https://accounts.google.com", "exp": int(_time.time()) + 600, "email": email, "email_verified": True, "sub": "g-" + email, "given_name": email.split("@")[0].title()}
_accounts.google_claims = _claims
A.requests.post = lambda url, **kw: GOOGLE.post(url, **kw) if "places.googleapis.com" in url else _room.post(url, **kw)
from tiny_glb import box_glb
_files = F.file_host({F.GLB_URL: box_glb()})                                         # the lab's 3D model is a plain box here
A.requests.get = lambda url, **kw: _files(url, **kw) if "fal.media" in url else GOOGLE.get(url, **kw)
# Buying (V58): with PAY=on Stripe is stood in for too, and its payment page is a plain page on this machine with two
# buttons: pay, or go back without paying. (Start it with FREE_USE=on as well: buying follows the free ones.)
if os.environ.get("PAY") == "on":
    os.environ.setdefault("STRIPE_KEY", "sk_test_local_stand_in_0000000000000000")
    from flask import redirect as _redirect
    from fake_stripe import Stripe
    from ai_beta import pay as _pay
    STRIPE = Stripe(page="http://localhost:%s/standin/pay/" % os.environ.get("PORT", "8765"), portal="http://localhost:%s/standin/plan/" % os.environ.get("PORT", "8765"))
    _pay.http = STRIPE; _pay.PAGE = STRIPE.page; _pay.PORTAL = STRIPE.portal

    # the page for managing a plan (V60): cancel it at the end of the month, keep it after all, or go back
    @A.app.route("/standin/plan/<pid>", methods=["GET", "POST"])
    def _plan_page(pid):
        s = STRIPE.portals.get(pid)
        sub = next((k for k, v in STRIPE.subs.items() if s and v["customer"] == s["customer"]), None)
        if s is None or sub is None:
            return "<!doctype html><title>Closed</title><h1 id=closed>This page is closed.</h1>", 410
        if A.request.method == "POST":
            STRIPE.cancel_later(sub, A.request.form.get("do") == "cancel")
            return _redirect(A.request.url, 303)
        p = STRIPE.subs[sub]
        return ("<!doctype html><meta name=viewport content='width=device-width,initial-scale=1'><title>Stand-in plan page</title>"
                "<body style='font:17px system-ui;margin:40px 24px'><p style='color:#777'>STAND-IN PAGE FOR MANAGING A PLAN (this machine only)</p><h1 id=state style='font-size:20px'>%s</h1>"
                "<form method=post><button name=do value=%s id=%s style='font:inherit;padding:14px 22px'>%s</button></form><p><a id=back href='%s'>Return to HueQuote</a></p>"
                % ("Your plan ends with this month." if p["cancel_at_period_end"] else "Your plan renews each month.", "keep" if p["cancel_at_period_end"] else "cancel", "keep" if p["cancel_at_period_end"] else "cancel",
                   "Keep my plan" if p["cancel_at_period_end"] else "Cancel plan", s["return_url"]))

    @A.app.route("/standin/pay/<sid>", methods=["GET", "POST"])
    def _payment_page(sid):
        s = STRIPE.sessions.get(sid)
        if s is None or s["status"] != "open":
            return "<!doctype html><title>Closed</title><h1 id=closed>This payment page is closed.</h1>", 410
        if A.request.method == "POST":
            STRIPE.pay(sid)
            return _redirect(s["success_url"], 303)
        return ("<!doctype html><meta name=viewport content='width=device-width,initial-scale=1'><title>Stand-in payment page</title>"
                "<body style='font:17px system-ui;margin:40px 24px'><p style='color:#777'>STAND-IN PAYMENT PAGE (this machine only)</p><h1 id=what style='font-size:20px'>HueQuote pack</h1>"
                "<p id=total>$%.2f</p><form method=post><button id=pay style='font:inherit;padding:14px 22px'>Pay</button></form><p><a id=back href='%s'>Back</a></p>" % (s["amount_total"] / 100, s["cancel_url"]))

    # The lead fee (V65): its 48 hours cannot be waited out in a test, so on this machine only a fee can be made older.
    @A.app.route("/standin/later/<int:hours>", methods=["POST"])
    def _later(hours):
        import datetime as _dt
        from ai_beta import leadfee as _fee, match as _match
        d = _dt.timedelta(hours=hours)
        with _match.engine().begin() as conn:
            for r in conn.execute(_fee.fees.select()).all():
                conn.execute(_fee.fees.update().where(_fee.fees.c.id == r.id).values(chosen_at=r.chosen_at - d, due_by=r.due_by - d if r.due_by else None, started_at=r.started_at - d if r.started_at else None,
                                                                                    checked_at=r.checked_at - d if r.checked_at else None))
        return {"later": hours}

if __name__ == "__main__":
    A.app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "8765")), threaded=True)
