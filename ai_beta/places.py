"""Top-rated painters, flooring companies or general contractors near a zip code, looked up live
from Google's Places API (New).

Rules this module keeps (Google Maps Platform terms and Places API policies, read December 2026):
  - Google's official Places service only. Nothing is scraped.
  - Every list and every name is looked up live. Names, phone numbers, ratings and review
    counts are never saved or cached, here or by the caller. Only a place ID may be kept.
  - A zip code's centre point may be remembered for up to 30 days. Here it is held in memory
    for 25 and never written anywhere.
  - Whatever shows this content must show "Google Maps" attribution in the same box, plus any
    third-party credit Google returns with a place.

Needs GOOGLE_PLACES_KEY: a Google Cloud API key restricted to Places API (New).
"""
import datetime, math, os, re, threading, time
from urllib.parse import urlparse

import requests

SEARCH = "https://places.googleapis.com/v1/places:searchText"
DETAILS = "https://places.googleapis.com/v1/places/"
RADIUS_M = 30000.0                         # where Google is asked to look first
MAX_MILES = 25                             # nothing farther than this from the zip is shown
MIN_RATING, MIN_REVIEWS = 4.0, 3
PRIOR_RATING, PRIOR_REVIEWS = 4.3, 20      # ranking: a rating counts for more the more reviews stand behind it
PLACE_ID = re.compile(r"[A-Za-z0-9_\-]{10,200}")
LIST_FIELDS = "places.id,places.displayName,places.rating,places.userRatingCount,places.types,places.primaryType,places.businessStatus,places.location,places.googleMapsUri,places.attributions"
# What Google is asked for each trade, and how a result is known to be that trade (Google's place types, read
# December 2026). "painter" is a category Google can be asked for. "general_contractor" is one it only reports
# back, so it cannot go in the request and is checked on what comes back. There is no flooring category at
# all: a flooring company is known by flooring words in its name or in the category words Google shows for it.
TRADES = {
    "painter": {"query": "house painters near {z}", "included": "painter"},
    "flooring": {"query": "flooring installers near {z}", "fields": ",places.primaryTypeDisplayName"},
    "general": {"query": "general contractors near {z}"},
}
FLOOR_WORDS = re.compile(r"floor|carpet|hardwood|laminate|vinyl plank|\blvp\b|\btiles?\b|\btiling\b", re.I)
NOT_A_FLOORING_COMPANY = {"hardware_store", "department_store", "warehouse_store", "supermarket", "discount_store"}

_lock = threading.Lock()
_used = {"day": None, "n": 0}
_centers = {}


class Unavailable(Exception):
    """Google could not be asked, or said no. The message is safe to show the owner."""
    def __init__(self, message, code=502):
        super().__init__(message)
        self.code = code


def key():
    return os.getenv("GOOGLE_PLACES_KEY", "").strip()


def configured():
    return len(key()) >= 20


def daily_limit():
    try:
        return max(0, min(5000, int(os.getenv("GOOGLE_DAILY_LOOKUPS", "150"))))
    except ValueError:
        return 150


def _reserve():
    """Every call to Google counts against a daily cap, so a mistake cannot run up a bill."""
    today = datetime.datetime.now(datetime.timezone.utc).date()
    with _lock:
        if _used["day"] != today:
            _used.update(day=today, n=0)
        if _used["n"] >= daily_limit():
            return False
        _used["n"] += 1
        return True


def used_today():
    with _lock:
        return _used["n"] if _used["day"] == datetime.datetime.now(datetime.timezone.utc).date() else 0


def _ask(url, mask, body=None):
    k = key()
    if not configured():
        raise Unavailable("The Google key is not set", 503)
    if not _reserve():
        raise Unavailable("Today's limit of Google lookups is used up", 429)
    headers = {"X-Goog-Api-Key": k, "X-Goog-FieldMask": mask}
    try:
        if body is None:
            r = requests.get(url, headers=headers, timeout=10)
        else:
            r = requests.post(url, headers={**headers, "Content-Type": "application/json"}, json=body, timeout=10)
    except requests.RequestException as exc:
        raise Unavailable("Google did not answer (" + type(exc).__name__ + ")")
    try:
        d = r.json()
    except ValueError:
        d = {}
    if not isinstance(d, dict):
        d = {}
    if r.status_code != 200:
        err = d.get("error") if isinstance(d.get("error"), dict) else {}
        said = f"{err.get('status') or r.status_code}: {str(err.get('message') or 'no details given')[:300]}"
        raise Unavailable(said.replace(k, "[key]"), r.status_code)
    return d


def score(rating, reviews):
    """Rating and number of reviews together: 4.8 from 200 reviews beats 5.0 from 3."""
    return (reviews * rating + PRIOR_REVIEWS * PRIOR_RATING) / (reviews + PRIOR_REVIEWS)


def miles_between(a, b):
    lat1, lng1, lat2, lng2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 3958.8 * 2 * math.asin(min(1.0, math.sqrt(h)))


def _point(p):
    loc = p.get("location") if isinstance(p.get("location"), dict) else {}
    lat, lng = loc.get("latitude"), loc.get("longitude")
    ok = all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (lat, lng))
    return (float(lat), float(lng)) if ok and -90 <= lat <= 90 and -180 <= lng <= 180 else None


def _words(value, limit):
    s = re.sub(r"\s+", " ", str(value or "")).strip()
    return "".join(ch for ch in s if ch.isprintable())[:limit]


def _maps_link(value):
    """Only a real Google link is ever passed on to a page."""
    try:
        u = urlparse(str(value or ""))
    except ValueError:
        return None
    host = (u.hostname or "").lower()
    return str(value) if u.scheme == "https" and (host == "google.com" or host.endswith(".google.com") or host == "maps.app.goo.gl") and len(str(value)) < 500 else None


def _credits(p):
    out = []
    for a in (p.get("attributions") if isinstance(p.get("attributions"), list) else [])[:4]:
        name = _words(a.get("provider") if isinstance(a, dict) else "", 80)
        if name and name not in out:
            out.append(name)
    return out


def zip_center(z):
    """The middle of a zip code, so painters can be checked for distance. None if Google has no point for it."""
    hit = _centers.get(z)
    if hit and time.time() - hit[1] < (25 * 86400 if hit[0] else 86400):
        return hit[0]
    d = _ask(SEARCH, "places.id,places.types,places.location", {"textQuery": z + ", USA", "regionCode": "US", "languageCode": "en", "pageSize": 5})
    center = None
    for p in d.get("places") if isinstance(d.get("places"), list) else []:
        if isinstance(p, dict) and "postal_code" in (p.get("types") or []) and _point(p):
            center = _point(p)
            break
    with _lock:
        if len(_centers) > 3000:
            _centers.clear()
        _centers[z] = (center, time.time())
    return center


def is_trade(p, trade, name):
    """Whether Google's own listing says this business does that trade."""
    types = [t for t in (p.get("types") if isinstance(p.get("types"), list) else []) if isinstance(t, str)]
    if trade == "flooring":
        shown = p.get("primaryTypeDisplayName") if isinstance(p.get("primaryTypeDisplayName"), dict) else {}
        return bool(FLOOR_WORDS.search(name + " " + _words(shown.get("text"), 80))) and not NOT_A_FLOORING_COMPANY & set(types)
    kind = "general_contractor" if trade == "general" else "painter"
    return kind in types or p.get("primaryType") == kind


def rank(found, center, need, skip=(), trade="painter"):
    """Keep real, open, well-reviewed businesses of that trade close to the zip, best first."""
    rows = []
    for p in found if isinstance(found, list) else []:
        if not isinstance(p, dict):
            continue
        pid, name = p.get("id"), _words((p.get("displayName") or {}).get("text") if isinstance(p.get("displayName"), dict) else "", 120)
        rating, reviews = p.get("rating"), p.get("userRatingCount")
        if not (isinstance(pid, str) and PLACE_ID.fullmatch(pid) and name) or pid in skip or any(r["place"] == pid for r in rows):
            continue
        if not is_trade(p, trade, name):
            continue                                                    # only businesses Google lists as that trade
        if p.get("businessStatus") not in (None, "OPERATIONAL"):
            continue
        if not (isinstance(rating, (int, float)) and isinstance(reviews, int) and not isinstance(rating, bool) and not isinstance(reviews, bool) and MIN_RATING <= rating <= 5 and reviews >= MIN_REVIEWS):
            continue
        rows.append({"place": pid, "name": name, "rating": round(float(rating), 1), "reviews": reviews, "maps": _maps_link(p.get("googleMapsUri")), "credits": _credits(p), "_at": _point(p)})
    if center is None:                                                  # no point for the zip: measure from the middle of what came back
        pts = sorted(r["_at"] for r in rows if r["_at"])
        center = (sorted(x[0] for x in pts)[len(pts) // 2], sorted(x[1] for x in pts)[len(pts) // 2]) if len(pts) >= 3 else None
    out = []
    for r in rows:
        at = r.pop("_at")
        r["miles"] = round(miles_between(center, at)) if center and at else None      # a painter with no shop address has no point: Google's own nearness is trusted
        if r["miles"] is None or r["miles"] <= MAX_MILES:
            out.append(r)
    out.sort(key=lambda r: (-score(r["rating"], r["reviews"]), -r["reviews"], r["name"]))
    return out[:max(0, need)]


def near(z, need=5, skip=(), trade="painter"):
    """Up to `need` top-rated businesses of one trade near a zip, looked up now. Raises Unavailable if Google cannot be asked."""
    if need <= 0:
        return []
    ask = TRADES[trade if trade in TRADES else "painter"]
    center = zip_center(z)
    body = {"textQuery": ask["query"].format(z=z), "includePureServiceAreaBusinesses": True, "regionCode": "US", "languageCode": "en", "pageSize": 20}
    if ask.get("included"):
        body.update(includedType=ask["included"], strictTypeFiltering=True)
    if center:
        body["locationBias"] = {"circle": {"center": {"latitude": center[0], "longitude": center[1]}, "radius": RADIUS_M}}
    try:
        d = _ask(SEARCH, LIST_FIELDS + ask.get("fields", ""), body)
    except Unavailable as exc:
        if exc.code != 400:
            raise
        body.pop("includePureServiceAreaBusinesses")                    # an option Google does not take in every case; asked again with the plain fields
        d = _ask(SEARCH, LIST_FIELDS, body)
    return rank(d.get("places"), center, need, skip, trade if trade in TRADES else "painter")


def details(place_id, phone=False):
    """One business, looked up now by its place ID: name, Google Maps link and, when asked, phone."""
    if not PLACE_ID.fullmatch(str(place_id or "")):
        raise Unavailable("That is not a Google place", 404)
    d = _ask(DETAILS + place_id, "id,displayName,googleMapsUri,attributions" + (",nationalPhoneNumber" if phone else ""))
    name = _words((d.get("displayName") or {}).get("text") if isinstance(d.get("displayName"), dict) else "", 120)
    if not name:
        raise Unavailable("Google has no listing for that place", 404)
    return {"name": name, "phone": _words(d.get("nationalPhoneNumber"), 40) if phone else "", "maps": _maps_link(d.get("googleMapsUri")), "credits": _credits(d)}
