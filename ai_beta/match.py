"""Connect a customer with local painters.

After the price, a customer sends their job file to up to three painters. Each painter gets a
private link to the job file and answers with one of three replies. The customer sees the
replies on a private status page and chooses one; only then are contact details shared, both
ways. The owner manages painters and watches jobs from an admin page.

Rules this module keeps:
  - A painter sees first name and town only, until the customer chooses that painter.
  - Links are long random codes. Nothing here can be reached by guessing an id.
  - Requests stay open for 30 days; after that the photos and unmatched contact details go.
  - Nothing is ever sent to anyone from here. Notifications come in a later pass.

Needs DATABASE_URL (PostgreSQL in production; SQLite works for tests and local runs).
The owner pages need ADMIN_PASSWORD, at least 12 characters.
"""
import base64, binascii, datetime, hmac, io, os, re, secrets, threading, time

from flask import Blueprint, jsonify, request, Response
from PIL import Image
import sqlalchemy as sa

bp = Blueprint("match", __name__)
OPEN_DAYS = 30
MAX_PICKS = 3
MAX_PHOTOS = 4
ANSWERS = ("accept", "counter", "visit")
ALERTS = ("none", "email", "text")

md = sa.MetaData()
painters = sa.Table(
    "painters", md,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("business", sa.String(120), nullable=False),
    sa.Column("contact", sa.String(80), nullable=False, default=""),
    sa.Column("phone", sa.String(40), nullable=False, default=""),
    sa.Column("email", sa.String(160), nullable=False, default=""),
    sa.Column("alerts", sa.String(10), nullable=False, default="none"),
    sa.Column("zips", sa.JSON, nullable=False),
    sa.Column("towns", sa.JSON, nullable=False),
    sa.Column("reg_no", sa.String(40), nullable=False, default=""),
    sa.Column("insured", sa.Boolean, nullable=False, default=False),
    sa.Column("verified", sa.Boolean, nullable=False, default=False),
    sa.Column("active", sa.Boolean, nullable=False, default=True),
    sa.Column("notes", sa.Text, nullable=False, default=""),
    sa.Column("created_at", sa.DateTime, nullable=False),
    sa.Column("updated_at", sa.DateTime, nullable=False),
)
jobs = sa.Table(
    "jobs", md,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("token", sa.String(64), nullable=False, unique=True, index=True),
    sa.Column("created_at", sa.DateTime, nullable=False),
    sa.Column("expires_at", sa.DateTime, nullable=False),
    sa.Column("zip", sa.String(5), nullable=False),
    sa.Column("first_name", sa.String(40), nullable=False),
    sa.Column("town", sa.String(60), nullable=False),
    sa.Column("phone", sa.String(40), nullable=False, default=""),
    sa.Column("email", sa.String(160), nullable=False, default=""),
    sa.Column("status", sa.String(12), nullable=False, default="open"),      # open, matched, cancelled
    sa.Column("matched_pick", sa.Integer),
    sa.Column("matched_at", sa.DateTime),
    sa.Column("details", sa.JSON, nullable=False),
    sa.Column("photo_count", sa.Integer, nullable=False, default=0),
)
photos = sa.Table(
    "job_photos", md,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("job_id", sa.Integer, sa.ForeignKey("jobs.id"), nullable=False, index=True),
    sa.Column("n", sa.Integer, nullable=False),
    sa.Column("painted", sa.LargeBinary),
    sa.Column("before", sa.LargeBinary),
)
picks = sa.Table(
    "picks", md,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("job_id", sa.Integer, sa.ForeignKey("jobs.id"), nullable=False, index=True),
    sa.Column("painter_id", sa.Integer, sa.ForeignKey("painters.id")),
    sa.Column("token", sa.String(64), nullable=False, unique=True, index=True),
    sa.Column("created_at", sa.DateTime, nullable=False),
    sa.Column("viewed_at", sa.DateTime),
    sa.Column("answer", sa.String(10)),
    sa.Column("price", sa.Integer),
    sa.Column("note", sa.Text, nullable=False, default=""),
    sa.Column("replied_at", sa.DateTime),
)

_engine = None
_engine_url = None
_lock = threading.Lock()
_fails = {}
_access_ok = lambda: False       # set by init(): the app's own access-code check


class Refused(Exception):
    def __init__(self, message, code=422):
        super().__init__(message)
        self.code = code


def now():
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


def stamp(t):
    return t.replace(microsecond=0).isoformat() + "Z" if t else None


def database_url():
    url = os.getenv("DATABASE_URL", "").strip()
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


def configured():
    return bool(database_url())


def engine():
    """The database, opened on first use. Tables are created if they are missing."""
    global _engine, _engine_url
    url = database_url()
    if not url:
        raise Refused("Painter matching is not set up yet", 503)
    with _lock:
        if _engine is None or _engine_url != url:
            kw = {"pool_pre_ping": True}
            if url.startswith("sqlite"):
                kw = {"connect_args": {"check_same_thread": False}, "poolclass": sa.pool.StaticPool} if ":memory:" in url else {}
            _engine = sa.create_engine(url, **kw)
            md.create_all(_engine)
            _engine_url = url
    return _engine


def fail(message, code):
    return jsonify(error=message), code


def guarded(fn):
    """Turn refusals into plain error replies, and keep database trouble from leaking details."""
    def inner(*a, **kw):
        try:
            return fn(*a, **kw)
        except Refused as exc:
            return fail(str(exc), exc.code)
        except sa.exc.SQLAlchemyError as exc:
            from flask import current_app
            current_app.logger.warning("matching database error: %s", type(exc).__name__)
            return fail("The painter list is unavailable right now. Try again in a minute.", 503)
    inner.__name__ = fn.__name__
    return inner


def admin_ok():
    """Owner password check. Wrong tries are counted per address and overall, and too many in
    ten minutes pauses the owner page, so the password cannot be found by guessing."""
    secret = os.getenv("ADMIN_PASSWORD", "")
    if len(secret) < 12:
        raise Refused("The owner page is not set up yet", 503)
    who = request.headers.get("X-Forwarded-For", request.remote_addr or "").split(",")[0].strip()
    t = time.time()
    for key in list(_fails):
        _fails[key] = [x for x in _fails[key] if t - x < 600]
        if not _fails[key]:
            del _fails[key]
    if len(_fails.get(who, [])) >= 10 or sum(len(v) for v in _fails.values()) >= 40:
        raise Refused("Too many wrong tries. Wait ten minutes.", 429)
    given = request.headers.get("Authorization", "")
    if hmac.compare_digest(given.encode(), ("Bearer " + secret).encode()):
        return True
    _fails.setdefault(who, []).append(t)
    raise Refused("That owner password was not accepted", 401)


# ---------------------------------------------------------------- cleaning what comes in
def text(value, limit, name, required=False):
    s = re.sub(r"\s+", " ", str(value if value is not None else "")).strip()
    s = "".join(ch for ch in s if ch.isprintable())
    if required and not s:
        raise Refused(f"{name} is needed")
    if len(s) > limit:
        raise Refused(f"{name} is too long")
    return s


def clean_zip(value):
    z = str(value or "").strip()
    if not re.fullmatch(r"\d{5}", z):
        raise Refused("Enter a 5-digit zip code")
    return z


def clean_phone(value):
    s = text(value, 40, "Phone")
    if not s:
        return ""
    digits = re.sub(r"\D", "", s)
    if len(digits) == 11 and digits[0] == "1":
        digits = digits[1:]
    if len(digits) != 10:
        raise Refused("Enter a 10-digit phone number")
    return f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"


def clean_email(value):
    s = text(value, 160, "Email").lower()
    if s and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", s):
        raise Refused("That email address does not look right")
    return s


def clean_list(value, each):
    items = value if isinstance(value, list) else re.split(r"[,;\n]", str(value or ""))
    out = []
    for item in items:
        item = str(item).strip()
        if item:
            item = each(item)
            if item not in out:
                out.append(item)
    if len(out) > 60:
        raise Refused("That list is too long")
    return out


def clean_details(d):
    """The job file as the page built it: sizes, what to paint, answers, colors, the AI estimate.
    Only known keys are kept, numbers must be numbers, and the whole thing stays small."""
    if not isinstance(d, dict):
        raise Refused("The job file is missing")
    num = lambda v, lo, hi: float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi else None
    dims = d.get("dimensions") if isinstance(d.get("dimensions"), dict) else {}
    scope = d.get("scope") if isinstance(d.get("scope"), dict) else {}
    out = {
        "dimensions": {k: num(dims.get(k), 0, 100000) for k in ("L", "W", "H", "D", "V", "P", "A", "C", "T")},
        "measured": bool(dims.get("verified")),
        "scope": {k: bool(scope.get(k)) for k in ("walls", "ceiling", "trim", "doors", "move", "supply")},
        "sheen": text(d.get("sheen"), 20, "Finish"),
        "price": num(d.get("price"), 0, 1000000),
        "range": [num(v, 0, 1000000) for v in (d.get("range") if isinstance(d.get("range"), list) else [])][:2],
        "colors": [],
        # where the room size came from, and what the room scan noticed in the photos
        "size_source": d.get("size_source") if d.get("size_source") in ("photos", "rough", "measured") else ("measured" if dims.get("verified") else "rough"),
        "noticed": [text(x, 120, "Note") for x in (d.get("noticed") if isinstance(d.get("noticed"), list) else [])[:14] if isinstance(x, str) and x.strip()],
    }
    if out["price"] is None or len(out["range"]) != 2 or None in out["range"]:
        raise Refused("The job file has no estimate in it")
    for c in (d.get("colors") if isinstance(d.get("colors"), list) else [])[:12]:
        if isinstance(c, dict) and re.fullmatch(r"#[0-9a-fA-F]{6}", str(c.get("hex", ""))):
            out["colors"].append({"where": text(c.get("where"), 30, "Color"), "name": text(c.get("name"), 30, "Color"), "hex": c["hex"].lower()})
    return out


def clean_photo(src):
    """A JPEG the page sent as a data URI. Re-saved here so only image data is ever stored."""
    if not isinstance(src, str) or not src.startswith("data:image/jpeg;base64,"):
        raise Refused("A photo could not be read")
    try:
        raw = base64.b64decode(src.split(",", 1)[1], validate=True)
        if len(raw) > 900_000:
            raise Refused("A photo is too large")
        with Image.open(io.BytesIO(raw)) as im:
            im = im.convert("RGB")
            im.thumbnail((1280, 1280))
            out = io.BytesIO()
            im.save(out, "JPEG", quality=84)
            return out.getvalue()
    except (ValueError, binascii.Error, OSError, Image.DecompressionBombWarning):
        raise Refused("A photo could not be read")


def painter_public(p):
    return {"id": p.id, "business": p.business, "verified": True, "towns": p.towns or [], "insured": bool(p.insured), "registered": bool(p.reg_no)}


def painter_full(p):
    return {"id": p.id, "business": p.business, "contact": p.contact, "phone": p.phone, "email": p.email, "alerts": p.alerts, "zips": p.zips or [], "towns": p.towns or [],
            "reg_no": p.reg_no, "insured": bool(p.insured), "verified": bool(p.verified), "active": bool(p.active), "notes": p.notes, "created": stamp(p.created_at), "updated": stamp(p.updated_at)}


def state_of(job):
    """open, matched, cancelled or expired. A matched job does not expire."""
    if job.status == "open" and job.expires_at <= now():
        return "expired"
    return job.status


def purge(conn):
    """Requests past their 30 days: the photos go, and so do contact details nobody was matched with."""
    old = conn.execute(sa.select(jobs.c.id, jobs.c.status).where(jobs.c.expires_at <= now(), jobs.c.photo_count > 0)).all()
    for job in old:
        conn.execute(sa.delete(photos).where(photos.c.job_id == job.id))
        values = {"photo_count": 0}
        if job.status != "matched":
            values.update(phone="", email="")
        conn.execute(sa.update(jobs).where(jobs.c.id == job.id).values(**values))


# ---------------------------------------------------------------- customer
@bp.get("/api/match/painters")
@guarded
def list_painters():
    if not _access_ok():
        raise Refused("Private beta access token required", 401)
    z = clean_zip(request.args.get("zip"))
    with engine().connect() as conn:
        rows = conn.execute(sa.select(painters).where(painters.c.verified.is_(True), painters.c.active.is_(True)).order_by(painters.c.id)).all()
    found = [painter_public(p) for p in rows if z in (p.zips or [])]
    return jsonify(zip=z, painters=found, limit=MAX_PICKS)


@bp.post("/api/match/jobs")
@guarded
def create_job():
    if not _access_ok():
        raise Refused("Private beta access token required", 401)
    j = request.get_json(silent=True) or {}
    if j.get("agree") is not True:
        raise Refused("Say yes to sharing your project with the painters you picked")
    z = clean_zip(j.get("zip"))
    first = text(j.get("first_name"), 40, "First name", required=True)
    town = text(j.get("town"), 60, "Town", required=True)
    phone, email = clean_phone(j.get("phone")), clean_email(j.get("email"))
    if not phone and not email:
        raise Refused("Give a phone number or an email so the painter you choose can reach you")
    wanted = j.get("painters")
    if not (isinstance(wanted, list) and 1 <= len(wanted) <= MAX_PICKS and all(isinstance(i, int) and not isinstance(i, bool) for i in wanted) and len(set(wanted)) == len(wanted)):
        raise Refused(f"Pick one to {MAX_PICKS} painters")
    details = clean_details(j.get("job"))
    sent = j.get("photos") if isinstance(j.get("photos"), list) else []
    if not 1 <= len(sent) <= MAX_PHOTOS:
        raise Refused("The job file needs one to four photos")
    images = []
    for item in sent:
        if not isinstance(item, dict):
            raise Refused("A photo could not be read")
        images.append((clean_photo(item.get("painted")), clean_photo(item.get("before")) if item.get("before") else None))
    with engine().begin() as conn:
        purge(conn)
        rows = conn.execute(sa.select(painters).where(painters.c.id.in_(wanted), painters.c.verified.is_(True), painters.c.active.is_(True))).all()
        if len(rows) != len(wanted) or any(z not in (p.zips or []) for p in rows):
            raise Refused("One of those painters is no longer available for that zip. Go back and pick again.")
        t = now()
        token = secrets.token_urlsafe(24)
        job_id = conn.execute(sa.insert(jobs).values(token=token, created_at=t, expires_at=t + datetime.timedelta(days=OPEN_DAYS), zip=z, first_name=first, town=town, phone=phone, email=email,
                                                     status="open", details=details, photo_count=len(images))).inserted_primary_key[0]
        for n, (painted, before) in enumerate(images):
            conn.execute(sa.insert(photos).values(job_id=job_id, n=n, painted=painted, before=before))
        for p in rows:
            conn.execute(sa.insert(picks).values(job_id=job_id, painter_id=p.id, token=secrets.token_urlsafe(24), created_at=t, note=""))
    return jsonify(token=token, days=OPEN_DAYS), 201


def load_job(conn, token):
    job = conn.execute(sa.select(jobs).where(jobs.c.token == str(token))).first() if re.fullmatch(r"[A-Za-z0-9_\-]{20,64}", str(token or "")) else None
    if not job:
        raise Refused("That link is not valid", 404)
    return job


def pick_rows(conn, job_id):
    return conn.execute(sa.select(picks, painters.c.business, painters.c.contact, painters.c.phone.label("p_phone"), painters.c.email.label("p_email"), painters.c.verified)
                        .select_from(picks.join(painters, picks.c.painter_id == painters.c.id, isouter=True)).where(picks.c.job_id == job_id).order_by(picks.c.id)).all()


def reply_of(k):
    return {"answer": k.answer, "price": k.price, "note": k.note or "", "replied": stamp(k.replied_at)}


@bp.get("/api/match/jobs/<token>")
@guarded
def job_status(token):
    with engine().connect() as conn:
        job = load_job(conn, token)
        rows = pick_rows(conn, job.id)
    state = state_of(job)
    out = {"state": state, "created": stamp(job.created_at), "expires": stamp(job.expires_at), "zip": job.zip, "first_name": job.first_name, "town": job.town,
           "estimate": {"price": job.details["price"], "range": job.details["range"]}, "photos": job.photo_count if state != "expired" else 0,
           "picks": [dict(id=k.id, business=k.business or "A painter", verified=bool(k.verified), opened=bool(k.viewed_at), **reply_of(k)) for k in rows], "matched": None}
    if state == "matched":
        k = next((k for k in rows if k.id == job.matched_pick), None)
        if k:
            out["matched"] = {"pick": k.id, "business": k.business, "contact": k.contact, "phone": k.p_phone, "email": k.p_email, **reply_of(k)}
    return jsonify(out)


@bp.post("/api/match/jobs/<token>/choose")
@guarded
def choose(token):
    wanted = (request.get_json(silent=True) or {}).get("pick")
    with engine().begin() as conn:
        job = load_job(conn, token)
        if state_of(job) != "open":
            raise Refused("This request is closed", 409)
        k = conn.execute(sa.select(picks).where(picks.c.job_id == job.id, picks.c.id == (wanted if isinstance(wanted, int) else -1))).first()
        if not k:
            raise Refused("Pick one of your painters")
        if not k.answer:
            raise Refused("That painter has not replied yet")
        conn.execute(sa.update(jobs).where(jobs.c.id == job.id, jobs.c.status == "open").values(status="matched", matched_pick=k.id, matched_at=now()))
    return job_status(token)


@bp.post("/api/match/jobs/<token>/cancel")
@guarded
def cancel(token):
    with engine().begin() as conn:
        job = load_job(conn, token)
        if state_of(job) != "open":
            raise Refused("This request is already closed", 409)
        conn.execute(sa.update(jobs).where(jobs.c.id == job.id).values(status="cancelled", phone="", email="", photo_count=0))
        conn.execute(sa.delete(photos).where(photos.c.job_id == job.id))
    return job_status(token)


# ---------------------------------------------------------------- painter
def load_pick(conn, token):
    k = conn.execute(sa.select(picks).where(picks.c.token == str(token))).first() if re.fullmatch(r"[A-Za-z0-9_\-]{20,64}", str(token or "")) else None
    if not k:
        raise Refused("That link is not valid", 404)
    return k, conn.execute(sa.select(jobs).where(jobs.c.id == k.job_id)).first()


def pick_view(k, job):
    state = state_of(job)
    mine = state == "matched" and job.matched_pick == k.id
    out = {"state": "chosen" if mine else "closed" if state != "open" else "open", "why": None if state in ("open",) or mine else {"matched": "The customer chose another painter.", "cancelled": "The customer withdrew this request.", "expired": "This request has expired."}[state],
           "first_name": job.first_name, "town": job.town, "zip": job.zip, "sent": stamp(job.created_at), "reply": reply_of(k), "customer": None, "job": None, "photos": 0}
    if state == "open" or mine:
        out["job"] = job.details
        out["photos"] = job.photo_count
    if mine:                                   # the only place a painter is ever given contact details
        out["customer"] = {"first_name": job.first_name, "town": job.town, "phone": job.phone, "email": job.email}
    return out


@bp.get("/api/match/pick/<token>")
@guarded
def pick_get(token):
    with engine().begin() as conn:
        k, job = load_pick(conn, token)
        if not k.viewed_at and request.args.get("peek") != "1":
            conn.execute(sa.update(picks).where(picks.c.id == k.id).values(viewed_at=now()))
    return jsonify(pick_view(k, job))


@bp.post("/api/match/pick/<token>/reply")
@guarded
def pick_reply(token):
    j = request.get_json(silent=True) or {}
    answer = j.get("answer")
    if answer not in ANSWERS:
        raise Refused("Choose one of the three replies")
    price = None
    if answer == "counter":
        price = j.get("price")
        if not (isinstance(price, (int, float)) and not isinstance(price, bool) and 50 <= price <= 500000):
            raise Refused("Enter your price in dollars")
        price = int(round(price))
    note = text(j.get("note"), 500, "Note")
    with engine().begin() as conn:
        k, job = load_pick(conn, token)
        if state_of(job) != "open":
            raise Refused("This request is closed, so the reply was not saved", 409)
        if answer == "accept":
            price = int(round(job.details["price"]))
        conn.execute(sa.update(picks).where(picks.c.id == k.id).values(answer=answer, price=price, note=note, replied_at=now(), viewed_at=k.viewed_at or now()))
        k, job = load_pick(conn, token)
    return jsonify(pick_view(k, job))


@bp.get("/api/match/photo/<token>/<int:n>/<kind>")
@guarded
def photo(token, n, kind):
    """A job photo, for whoever holds the customer's link or one of that job's painter links."""
    if kind not in ("painted", "before"):
        raise Refused("No such photo", 404)
    with engine().connect() as conn:
        tok = str(token) if re.fullmatch(r"[A-Za-z0-9_\-]{20,64}", str(token or "")) else ""
        job = conn.execute(sa.select(jobs).where(jobs.c.token == tok)).first()
        if job:
            allowed = state_of(job) in ("open", "matched")
        else:
            k = conn.execute(sa.select(picks).where(picks.c.token == tok)).first()
            if not k:
                raise Refused("That link is not valid", 404)
            job = conn.execute(sa.select(jobs).where(jobs.c.id == k.job_id)).first()
            state = state_of(job)
            allowed = state == "open" or (state == "matched" and job.matched_pick == k.id)
        if not allowed:
            raise Refused("This request is closed", 410)
        row = conn.execute(sa.select(photos.c.painted, photos.c.before).where(photos.c.job_id == job.id, photos.c.n == n)).first()
    data = row and (row.painted if kind == "painted" else row.before)
    if not data:
        raise Refused("No such photo", 404)
    return Response(bytes(data), mimetype="image/jpeg")


# ---------------------------------------------------------------- owner
def painter_values(j, partial=False):
    out = {}
    if not partial or "business" in j:
        out["business"] = text(j.get("business"), 120, "Business name", required=True)
    for key, limit, name in (("contact", 80, "Contact name"), ("reg_no", 40, "Registration number"), ("notes", 2000, "Notes")):
        if not partial or key in j:
            out[key] = text(j.get(key), limit, name)
    if not partial or "phone" in j:
        out["phone"] = clean_phone(j.get("phone"))
    if not partial or "email" in j:
        out["email"] = clean_email(j.get("email"))
    if not partial or "alerts" in j:
        out["alerts"] = j.get("alerts") if j.get("alerts") in ALERTS else "none"
    if not partial or "zips" in j:
        out["zips"] = clean_list(j.get("zips"), clean_zip)
    if not partial or "towns" in j:
        out["towns"] = clean_list(j.get("towns"), lambda s: text(s, 60, "Town"))
    for key in ("insured", "verified", "active"):
        if key in j:
            out[key] = j.get(key) is True
    return out


def check_alerts(v):
    if v.get("alerts") == "text" and not v.get("phone"):
        raise Refused("Job alerts by text need a phone number")
    if v.get("alerts") == "email" and not v.get("email"):
        raise Refused("Job alerts by email need an email address")


@bp.get("/api/match/admin/painters")
@guarded
def admin_painters():
    admin_ok()
    with engine().connect() as conn:
        rows = conn.execute(sa.select(painters).order_by(painters.c.active.desc(), painters.c.business)).all()
    return jsonify(painters=[painter_full(p) for p in rows])


@bp.post("/api/match/admin/painters")
@guarded
def admin_add_painter():
    admin_ok()
    v = painter_values(request.get_json(silent=True) or {})
    v.setdefault("insured", False); v.setdefault("verified", False); v.setdefault("active", True)
    check_alerts(v)
    t = now()
    with engine().begin() as conn:
        pid = conn.execute(sa.insert(painters).values(created_at=t, updated_at=t, **v)).inserted_primary_key[0]
        p = conn.execute(sa.select(painters).where(painters.c.id == pid)).first()
    return jsonify(painter=painter_full(p)), 201


@bp.put("/api/match/admin/painters/<int:pid>")
@guarded
def admin_edit_painter(pid):
    admin_ok()
    v = painter_values(request.get_json(silent=True) or {}, partial=True)
    with engine().begin() as conn:
        p = conn.execute(sa.select(painters).where(painters.c.id == pid)).first()
        if not p:
            raise Refused("No such painter", 404)
        check_alerts({**painter_full(p), **v})
        if v:
            conn.execute(sa.update(painters).where(painters.c.id == pid).values(updated_at=now(), **v))
        p = conn.execute(sa.select(painters).where(painters.c.id == pid)).first()
    return jsonify(painter=painter_full(p))


@bp.get("/api/match/admin/jobs")
@guarded
def admin_jobs():
    admin_ok()
    with engine().begin() as conn:
        purge(conn)
        rows = conn.execute(sa.select(jobs).order_by(jobs.c.id.desc()).limit(200)).all()
        out = []
        for job in rows:
            ks = pick_rows(conn, job.id)
            out.append({"id": job.id, "token": job.token, "state": state_of(job), "created": stamp(job.created_at), "expires": stamp(job.expires_at), "matched_at": stamp(job.matched_at),
                        "zip": job.zip, "first_name": job.first_name, "town": job.town, "phone": job.phone, "email": job.email,
                        "estimate": {"price": job.details["price"], "range": job.details["range"]},
                        "picks": [dict(id=k.id, token=k.token, painter=k.painter_id, business=k.business or "A painter", opened=stamp(k.viewed_at), chosen=job.matched_pick == k.id, **reply_of(k)) for k in ks]})
    return jsonify(jobs=out)


def init(app, access_ok):
    """Attach the matching routes to the app. access_ok is the app's access-code check."""
    global _access_ok
    _access_ok = access_ok
    app.register_blueprint(bp)
