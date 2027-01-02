"""Connect a customer with local pros: painters, flooring companies or general contractors.

After the price, a customer sends their job file to up to three painters. Each painter gets a
private link to the job file and answers with one of three replies. The customer sees the
replies on a private status page and chooses one; only then are contact details shared, both
ways. The owner manages painters and watches jobs from an admin page.

Each pro has one trade, and so does each job: paint only goes to painters, a floor only to flooring
companies, and paint with a floor to general contractors. The table and routes keep the name
"painters" from when painters were the only trade.

Rules this module keeps:
  - A painter sees first name and town only, until the customer chooses that painter.
  - Links are long random codes. Nothing here can be reached by guessing an id.
  - Requests stay open for 30 days; after that the photos and unmatched contact details go.
  - Nothing is ever sent to anyone from here. Notifications come in a later pass.
  - Painters from Google's list have not agreed to hear from anyone. They are never messaged.
    A request for one goes on the owner's outreach list, and only its Google place ID is saved:
    the name, phone and rating are looked up from Google each time they are shown.

Needs DATABASE_URL (PostgreSQL in production; SQLite works for tests and local runs).
The owner pages need ADMIN_PASSWORD, at least 12 characters.
"""
import base64, binascii, datetime, hmac, io, json, os, re, secrets, threading, time

from flask import Blueprint, jsonify, request, Response
from PIL import Image
import sqlalchemy as sa

from email.utils import parseaddr

from . import mail, notices, places

bp = Blueprint("match", __name__)
OPEN_DAYS = 30
MAX_PICKS = 3
MAX_PHOTOS = 4
ANSWERS = ("accept", "counter", "visit")
ALERTS = ("none", "email", "text")
FILL_TO = 5                                    # fewer Verified painters than this and Google's top rated fill the list
OUTREACH = ("not_called", "called", "joined", "not_interested")
TRADES = {"painter": ("painter", "painters"), "flooring": ("flooring company", "flooring companies"), "general": ("general contractor", "general contractors")}


def trade_of(value):
    """A known trade, or painter: what every pro and job was before trades."""
    return value if value in TRADES else "painter"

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
    sa.Column("place_id", sa.String(200)),                                   # their Google listing, if they joined from the Google list
    sa.Column("trade", sa.String(12)),                                       # painter, flooring or general; empty means painter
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
    sa.Column("trade", sa.String(12)),                                       # which kind of pro the job went to; empty means painter
    sa.Column("project_id", sa.Integer),                                     # V51: a request for a whole project says which one, and whose account it is,
    sa.Column("user_id", sa.Integer),                                        # so its replies can be shown inside the project. Empty for a one-room request.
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
    sa.Column("mailed", sa.Integer),
    sa.Column("price", sa.Integer),
    sa.Column("note", sa.Text, nullable=False, default=""),
    sa.Column("replied_at", sa.DateTime),
    sa.Column("place_id", sa.String(200)),                                   # a painter from Google's list: the place ID and nothing else
    sa.Column("outreach", sa.String(16)),                                    # where the owner's outreach stands, for Google-list picks
)
# The sample room: one room the owner has saved for visitors to try at the door, with no photo of their own, no
# access code and no AI. It holds what the page needs to recolor it: the photo, its outlines, and the same room emptied.
samples = sa.Table(
    "samples", md,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("created_at", sa.DateTime, nullable=False),
    sa.Column("name", sa.String(60), nullable=False, default=""),
    sa.Column("data", sa.Text, nullable=False),
)
# Columns added after the first version. A database made earlier gets them on start-up.
ADDED = (("painters", "place_id", "VARCHAR(200)"), ("picks", "place_id", "VARCHAR(200)"), ("picks", "outreach", "VARCHAR(16)"),
         ("painters", "trade", "VARCHAR(12)"), ("jobs", "trade", "VARCHAR(12)"),
         ("projects", "job", "JSON"),      # V48: what was answered for the whole job (accounts.py)
         ("jobs", "project_id", "INTEGER"), ("jobs", "user_id", "INTEGER"),      # V51: a request for a whole project
         ("picks", "mailed", "INTEGER"),                                          # V53: how many notices of this pro's replies went to the customer
         ("users", "rates", "JSON"),                                              # V54: a business account's own rates (accounts.py)
         ("users", "business", "JSON"),                                           # V55: what the business is called on its proposals (proposals.py)
         ("proposals", "outcome", "JSON"),                                        # V56: a proposal marked won or lost by its business (proposals.py)
         ("allowance", "pack_rooms", "INTEGER"), ("allowance", "pack_pictures", "INTEGER"))      # V58: rooms and AI pictures an account bought and has not used yet (allow.py, pay.py)

_engine = None
_engine_url = None
_lock = threading.Lock()
_fails = {}
_looked = {}                     # when each request last had its Google names looked up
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
            eng = sa.create_engine(url, **kw)
            md.create_all(eng)
            upgrade(eng)
            _engine, _engine_url = eng, url
    return _engine


def upgrade(eng):
    """Add the columns newer versions need to a database made by an older one. Nothing is dropped or rewritten."""
    have = sa.inspect(eng)
    tables = set(have.get_table_names())
    for table, column, kind in ADDED:
        if table in tables and column not in {c["name"] for c in have.get_columns(table)}:      # (a table this run does not use is left alone)
            guard = "IF NOT EXISTS " if eng.dialect.name == "postgresql" else ""
            with eng.begin() as conn:
                conn.execute(sa.text(f"ALTER TABLE {table} ADD COLUMN {guard}{column} {kind}"))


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
        "noticed": [text(x, 120, "Note") for x in (d.get("noticed") if isinstance(d.get("noticed"), list) else [])[:14] if isinstance(x, str) and x.strip()],        # other things the customer wants, in their words or the page's (new flooring, say), and whether
        # the first picture is an AI rendering of the look they want rather than their own photo recolored
        "wants": [text(x[:140], 140, "Wish") for x in (d.get("wants") if isinstance(d.get("wants"), list) else [])[:8] if isinstance(x, str) and x.strip()],
        "preview": "ai" if d.get("preview") == "ai" else "paint",
        # the estimate line by line, as the customer saw it (painting, a new floor, taking out the old one, stairs): a
        # title, a line under it, and a low and high price, or no price for something priced on site
        "lines": [],
    }
    for row in (d.get("lines") if isinstance(d.get("lines"), list) else [])[:8]:
        if isinstance(row, dict) and isinstance(row.get("label"), str) and row["label"].strip():
            pair = [num(v, 0, 1000000) for v in (row.get("range") if isinstance(row.get("range"), list) else [])][:2]
            out["lines"].append({"label": text(row["label"][:80], 80, "Line"), "sub": text(str(row.get("sub") or "")[:160], 160, "Line"), "range": pair if len(pair) == 2 and None not in pair and pair[0] <= pair[1] else None})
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
    return {"id": p.id, "business": p.business, "trade": trade_of(p.trade), "verified": True, "towns": p.towns or [], "insured": bool(p.insured), "registered": bool(p.reg_no)}


def painter_full(p):
    return {"google": bool(p.place_id), "id": p.id, "business": p.business, "trade": trade_of(p.trade), "contact": p.contact, "phone": p.phone, "email": p.email, "alerts": p.alerts, "zips": p.zips or [], "towns": p.towns or [],
            "reg_no": p.reg_no, "insured": bool(p.insured), "verified": bool(p.verified), "active": bool(p.active), "notes": p.notes, "created": stamp(p.created_at), "updated": stamp(p.updated_at)}


# The lead fee (V65, leadfee.py) sets this to itself. With it unset, or with the fee off, everything here is as it was:
# a chosen pro is given how to reach the customer at once, and the customer how to reach the pro.
fees = None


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


def clean_picture(src, name, photo=False):
    """A picture of the sample room sent as a data URI. Opened and saved again here, so only image data is stored:
    the photo as a JPEG, an outline as a PNG, which keeps every value in it exactly."""
    if not isinstance(src, str) or not re.match(r"data:image/(png|jpeg|webp);base64,", src[:32]):
        raise Refused(f"The sample room's {name} could not be read")
    try:
        raw = base64.b64decode(src.split(",", 1)[1], validate=True)
        with Image.open(io.BytesIO(raw)) as im:
            if max(im.size) > 2048 or min(im.size) < 64:
                raise Refused(f"The sample room's {name} is not a size that can be used")
            out = io.BytesIO()
            if photo:
                im.convert("RGB").save(out, "JPEG", quality=90)
            else:
                (im if im.mode in ("L", "LA", "P", "RGB", "RGBA") else im.convert("RGBA")).save(out, "PNG")
    except (ValueError, binascii.Error, OSError, Image.DecompressionBombWarning):
        raise Refused(f"The sample room's {name} could not be read")
    return "data:image/" + ("jpeg" if photo else "png") + ";base64," + base64.b64encode(out.getvalue()).decode()


def clean_stage(d, name):
    """One picture of the room with its outlines: the photo, the surfaces, and the floor if there is one."""
    if not isinstance(d, dict):
        raise Refused(f"The sample room's {name} is missing")
    return {"photo": clean_picture(d.get("photo"), name, True), "mask": clean_picture(d.get("mask"), name + " outline"), "mask_format": 2 if d.get("mask_format") == 2 else 1,
            "floor": clean_picture(d["floor"], name + " floor outline") if d.get("floor") else None}


def clean_sample(j):
    """The sample room as the page sent it, reduced to what the page reads back."""
    seg = j.get("seg") if isinstance(j.get("seg"), dict) else None
    out = clean_stage(seg, "photo")
    out["object_map"] = clean_picture(seg.get("object_map"), "list of things")
    out["objects"] = [{"id": o["id"], "kind": o["kind"]} for o in (seg.get("objects") if isinstance(seg.get("objects"), list) else [])[:80]
                      if isinstance(o, dict) and isinstance(o.get("id"), int) and not isinstance(o.get("id"), bool) and 1 <= o["id"] <= 255 and isinstance(o.get("kind"), str) and re.fullmatch(r"[a-z_]{1,24}", o["kind"])]
    out["empty"] = clean_stage(j["empty"], "emptied room") if j.get("empty") else None
    sc, size = j.get("scan") if isinstance(j.get("scan"), dict) else None, {}
    if sc:
        num = lambda v, lo, hi: v if isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi else None
        size = {"length_ft": num(sc.get("length_ft"), 5, 60), "width_ft": num(sc.get("width_ft"), 5, 60), "ceiling_ft": num(sc.get("ceiling_ft"), 6, 20),
                "doors": num(sc.get("doors"), 0, 8), "windows": num(sc.get("windows"), 0, 12)}
        for key in ("size_confidence", "wall_tone"):
            size[key] = sc[key] if isinstance(sc.get(key), str) and re.fullmatch(r"[a-z]{1,12}", sc[key]) else ""
    out["scan"] = size if size and None not in size.values() else None
    return out


# ---------------------------------------------------------------- the sample room
@bp.get("/api/match/sample")
@guarded
def sample_get():
    """The sample room, for anyone: no access code, because nothing here costs anything. ?peek=1 only says whether there is one."""
    try:
        eng = engine()
    except Refused:
        raise Refused("There is no sample room yet", 404)
    with eng.connect() as conn:
        row = conn.execute(sa.select(samples).order_by(samples.c.id.desc()).limit(1)).first()
    if not row:
        raise Refused("There is no sample room yet", 404)
    if request.args.get("peek"):
        return jsonify(name=row.name)
    return jsonify(name=row.name, **json.loads(row.data))


@bp.post("/api/match/admin/sample")
@guarded
def admin_sample():
    """The owner saves the room open on their screen as the sample room (it replaces the one before), or removes it."""
    admin_ok()
    j = request.get_json(silent=True) or {}
    if j.get("remove") is True:
        with engine().begin() as conn:
            conn.execute(samples.delete())
        return jsonify(ok=True)
    data, name = clean_sample(j), text(j.get("name") or "Sample room", 60, "Name")
    with engine().begin() as conn:
        conn.execute(samples.delete())
        conn.execute(samples.insert().values(created_at=now(), name=name, data=json.dumps(data)))
    return jsonify(ok=True, name=name), 201


# ---------------------------------------------------------------- customer
@bp.get("/api/match/painters")
@guarded
def list_painters():
    if not _access_ok():
        raise Refused("Private beta access token required", 401)
    z, trade = clean_zip(request.args.get("zip")), trade_of(request.args.get("trade"))
    with engine().connect() as conn:
        rows = conn.execute(sa.select(painters).where(painters.c.verified.is_(True), painters.c.active.is_(True)).order_by(painters.c.id)).all()
    found = [painter_public(p) for p in rows if z in (p.zips or []) and trade_of(p.trade) == trade]
    return jsonify(zip=z, trade=trade, painters=found, google=google_fill(z, FILL_TO - len(found), trade), limit=MAX_PICKS)


def google_fill(z, need, trade="painter"):
    """Top rated on Google near the zip, to fill a short list. Looked up now and not saved. Trouble
    with Google never breaks the page: the list is just left out."""
    if need <= 0 or not places.configured():
        return []
    with engine().connect() as conn:
        skip = {r[0] for r in conn.execute(sa.select(painters.c.place_id).where(painters.c.place_id.isnot(None)))}                              # already in the owner's own list
        skip |= {r[0] for r in conn.execute(sa.select(picks.c.place_id).where(picks.c.outreach == "not_interested", picks.c.place_id.isnot(None)))}   # said no to the owner
    try:
        return places.near(z, need, skip, trade)
    except places.Unavailable as exc:
        from flask import current_app
        current_app.logger.warning("Google list unavailable: %s", exc)
        return []


@bp.post("/api/match/jobs")
@guarded
def create_job():
    if not _access_ok():
        raise Refused("Private beta access token required", 401)
    j = request.get_json(silent=True) or {}
    who = read_request(j)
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
        token = open_job(conn, who, details, images)
        told = new_job_notices(conn, token)
    mail.send_all(told)
    return jsonify(token=token, days=OPEN_DAYS), 201


# ---------------------------------------------------------------- notices by email (V53)
MAX_NOTICES = 3            # to the customer about one pro's replies: the first, and two changes of answer or price
MAX_TOLD = 5               # "your request is in" to one address in a day; a request past that is made all the same


def owner_address():
    """Where the owner is told of outreach to do: OWNER_EMAIL, or the address the app writes from. "off" stops it."""
    v = os.getenv("OWNER_EMAIL", "").strip()
    return "" if v.lower() == "off" else v or parseaddr(os.getenv("EMAIL_FROM", ""))[1]


def until(job):
    return job.expires_at.strftime("%b ") + str(job.expires_at.day)


def alerted(conn, painter_id):
    """The pro to email about a job, or None. Only one of the owner's own pros, active, who asked for alerts by
    email: a pro from Google's list who has not joined has no row here and is never written to."""
    if not painter_id:
        return None
    p = conn.execute(sa.select(painters).where(painters.c.id == painter_id, painters.c.active.is_(True))).first()
    return p if p is not None and p.alerts == "email" and p.email else None


def new_job_notices(conn, token):
    """What goes out when a request is made: to the customer, if they gave an email, that it is in, with their own
    link; to each pro picked who asked for alerts by email, their job link; to the owner, if a pro from Google's
    list was picked, that there is outreach to do. Built inside the request's own database work, sent after it."""
    if not mail.ready():
        return []
    job = load_job(conn, token)
    rows, trade = pick_rows(conn, job.id), trade_of(job.trade)
    one, many = TRADES[trade]
    rooms, out = [r["name"] for r in rooms_sent(job)], []
    loose = sum(1 for k in rows if not k.painter_id)
    if job.email:
        today = conn.execute(sa.select(sa.func.count()).select_from(jobs).where(jobs.c.email == job.email, jobs.c.created_at > now() - datetime.timedelta(days=1))).scalar()
        if today <= MAX_TOLD:
            out.append(dict(notices.request_in(job.first_name, job.token, len(rows), one, many, rooms, job.details["range"][0], job.details["range"][1], until(job), loose), to=job.email))
    for k in rows:
        p = alerted(conn, k.painter_id)
        if p is not None:
            out.append(dict(notices.new_job(p.contact or p.business, p.business, k.token, job.first_name, job.town, trade, rooms, job.details["price"], until(job)), to=p.email))
    if loose and owner_address():
        out.append(dict(notices.outreach(job.first_name, job.town, job.zip, loose, one, many), to=owner_address()))
    return out


def read_request(j):
    """Who a request is from and who it goes to, as the page sent them: the same checks, in the same order and with
    the same words, for one room (above) and for a whole project (accounts.py)."""
    trade = trade_of(j.get("trade"))
    one, many = TRADES[trade]
    if j.get("agree") is not True:
        raise Refused(f"Say yes to sharing your project with the {many} you picked")
    z = clean_zip(j.get("zip"))
    first = text(j.get("first_name"), 40, "First name", required=True)
    town = text(j.get("town"), 60, "Town", required=True)
    phone, email = clean_phone(j.get("phone")), clean_email(j.get("email"))
    if not phone and not email:
        raise Refused(f"Give a phone number or an email so the {one} you choose can reach you")
    wanted, listed = j.get("painters", []), j.get("places", [])
    if not (isinstance(wanted, list) and isinstance(listed, list) and 1 <= len(wanted) + len(listed) <= MAX_PICKS
            and all(isinstance(i, int) and not isinstance(i, bool) for i in wanted) and len(set(wanted)) == len(wanted)
            and all(isinstance(s, str) and places.PLACE_ID.fullmatch(s) for s in listed) and len(set(listed)) == len(listed)):
        raise Refused(f"Pick one to {MAX_PICKS} {many}")
    if listed and not places.configured():
        raise Refused("Nobody from the Google list can be picked right now. Go back and pick again.")
    return {"trade": trade, "zip": z, "first_name": first, "town": town, "phone": phone, "email": email, "painters": wanted, "places": listed}


def open_job(conn, who, details, images, project_id=None, user_id=None):
    """Write a request: the job file, its pictures (a pair for each photo, or for each room of a project), and one
    private link for each pro picked. Answers the customer's own link."""
    trade, z, wanted = who["trade"], who["zip"], who["painters"]
    many = TRADES[trade][1]
    purge(conn)
    rows = conn.execute(sa.select(painters).where(painters.c.id.in_(wanted), painters.c.verified.is_(True), painters.c.active.is_(True))).all()
    if len(rows) != len(wanted) or any(z not in (p.zips or []) or trade_of(p.trade) != trade for p in rows):
        raise Refused(f"One of those {many} is no longer available for that zip. Go back and pick again.")
    t = now()
    token = secrets.token_urlsafe(24)
    job_id = conn.execute(sa.insert(jobs).values(token=token, created_at=t, expires_at=t + datetime.timedelta(days=OPEN_DAYS), zip=z, first_name=who["first_name"], town=who["town"], phone=who["phone"], email=who["email"],
                                                 status="open", details=details, photo_count=len(images), trade=trade, project_id=project_id, user_id=user_id)).inserted_primary_key[0]
    for n, (painted, before) in enumerate(images):
        conn.execute(sa.insert(photos).values(job_id=job_id, n=n, painted=painted, before=before))
    for p in rows:
        conn.execute(sa.insert(picks).values(job_id=job_id, painter_id=p.id, token=secrets.token_urlsafe(24), created_at=t, note=""))
    for place in who["places"]:            # from Google's list: the place ID is all that is kept, and nobody is messaged
        joined = conn.execute(sa.select(painters.c.id).where(painters.c.place_id == place, painters.c.active.is_(True))).first()
        conn.execute(sa.insert(picks).values(job_id=job_id, painter_id=joined.id if joined else None, place_id=place, outreach="joined" if joined else "not_called",
                                             token=secrets.token_urlsafe(24), created_at=t, note=""))
    return token


def project_details(name, its_rooms):
    """The job file of a request for a whole project (V51): each room's own file under its name, in the order sent, and
    the sums. The total is added up here, from the rooms, whatever the page said it was. The keys a one-room file has
    are all there too, empty, with a line for each room, so a job page a browser still holds from before shows the
    total and the rooms and does not trip."""
    price = sum(r["price"] for r in its_rooms)
    low, high = sum(r["range"][0] for r in its_rooms), sum(r["range"][1] for r in its_rooms)
    return {"dimensions": {k: None for k in ("L", "W", "H", "D", "V", "P", "A", "C", "T")}, "measured": False,
            "scope": {k: False for k in ("walls", "ceiling", "trim", "doors", "move", "supply")}, "sheen": "",
            "price": price, "range": [low, high], "colors": [], "size_source": "rough", "noticed": [], "wants": [], "preview": "paint",
            "lines": [{"label": r["name"], "sub": "", "range": r["range"]} for r in its_rooms],
            "project": {"name": text(name, 80, "Project"), "rooms": len(its_rooms)}, "rooms": its_rooms}


def rooms_sent(job):
    """The rooms of a request for a whole project, by name with each one's estimate; none for a one-room request."""
    return [{"name": r.get("name", ""), "range": r.get("range")} for r in (job.details.get("rooms") or []) if isinstance(r, dict)]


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
    if fees is not None:
        fees.sweep()
    with engine().connect() as conn:
        job = load_job(conn, token)
        rows = pick_rows(conn, job.id)
    state = state_of(job)
    out = {"state": state, "trade": trade_of(job.trade), "created": stamp(job.created_at), "expires": stamp(job.expires_at), "zip": job.zip, "first_name": job.first_name, "town": job.town,
           "estimate": {"price": job.details["price"], "range": job.details["range"]}, "photos": job.photo_count if state != "expired" else 0, "rooms": rooms_sent(job),
           "told": bool(job.email) and mail.ready(),      # V53: replies are also emailed to the customer
           "picks": [dict(id=k.id, business=None if from_google(k) else k.business or "A " + TRADES[trade_of(job.trade)][0], google=from_google(k), unavailable=from_google(k) and k.outreach == "not_interested", verified=bool(k.verified), opened=bool(k.viewed_at), **reply_of(k)) for k in rows], "matched": None}
    if state == "matched":
        k = next((k for k in rows if k.id == job.matched_pick), None)
        if k:
            out["matched"] = {"pick": k.id, "business": None if from_google(k) else k.business, "google": from_google(k), "contact": k.contact or "", "phone": k.p_phone or "", "email": k.p_email or "", **reply_of(k)}
    if fees is not None:      # V65: while a chosen pro has yet to pick the job up, neither side is given the other's phone or email
        with engine().connect() as conn:
            fees.status(conn, job, rows, out)
    return jsonify(out)


def from_google(k):
    """A pick from Google's list that has not become one of the owner's painters."""
    return bool(k.place_id and not k.painter_id)


@bp.get("/api/match/jobs/<token>/google")
@guarded
def job_google(token):
    """Names for a request's Google-list painters, looked up from Google now. The status page asks
    once when it opens. The phone number is given only for the painter the customer chose."""
    with engine().connect() as conn:
        job = load_job(conn, token)
        rows = pick_rows(conn, job.id)
    state = state_of(job)
    mine = [k for k in rows if from_google(k) and (state == "open" or (state == "matched" and job.matched_pick == k.id))]
    if not mine or not places.configured():
        return jsonify(places={})
    t = time.time()
    for key in [key for key, at in _looked.items() if t - at > 600]:
        del _looked[key]
    if t - _looked.get((job.id, state), 0) < 20:
        raise Refused("Try again in a moment", 429)
    _looked[(job.id, state)] = t
    out = {}
    for k in mine:
        try:
            d = places.details(k.place_id, phone=state == "matched")
        except places.Unavailable:
            continue
        out[str(k.id)] = {"name": d["name"], "maps": d["maps"], "credits": d["credits"], **({"phone": d["phone"]} if state == "matched" else {})}
    return jsonify(places=out)


@bp.post("/api/match/jobs/<token>/choose")
@guarded
def choose(token):
    wanted = (request.get_json(silent=True) or {}).get("pick")
    if fees is not None:
        fees.sweep()
    with engine().begin() as conn:
        job = load_job(conn, token)
        if state_of(job) != "open":
            raise Refused("This request is closed", 409)
        k = conn.execute(sa.select(picks).where(picks.c.job_id == job.id, picks.c.id == (wanted if isinstance(wanted, int) else -1))).first()
        if not k:
            raise Refused("Pick one of the companies you sent this to")
        if not k.answer:
            raise Refused("They have not replied yet")
        if fees is not None and fees.lapsed(conn, k.id):
            raise Refused("They did not pick up your job in time. Choose another.", 409)
        conn.execute(sa.update(jobs).where(jobs.c.id == job.id, jobs.c.status == "open").values(status="matched", matched_pick=k.id, matched_at=now()))
        fee = fees.chosen(conn, job, k) if fees is not None else None      # V65: free, due, or None for a pro who pays no fee
        p = alerted(conn, k.painter_id) if mail.ready() else None      # V53: the one chosen is told; how to reach the customer stays on their job page
        told = [dict(notices.chosen(p.contact or p.business, p.business, k.token, job.first_name, job.town, k.price, fee), to=p.email)] if p is not None else []
    mail.send_all(told)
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
    out = {"state": "chosen" if mine else "closed" if state != "open" else "open", "why": None if state in ("open",) or mine else {"matched": "The customer chose another " + TRADES[trade_of(job.trade)][0] + ".", "cancelled": "The customer withdrew this request.", "expired": "This request has expired."}[state],
           "trade": trade_of(job.trade), "first_name": job.first_name, "town": job.town, "zip": job.zip, "sent": stamp(job.created_at), "reply": reply_of(k), "customer": None, "job": None, "photos": 0}
    if state == "open" or mine:
        out["job"] = job.details
        out["photos"] = job.photo_count
    if mine:                                   # the only place a painter is ever given contact details
        out["customer"] = {"first_name": job.first_name, "town": job.town, "phone": job.phone, "email": job.email}
    if fees is not None:                       # V65: held back until a fee that is due is paid; and the fee said before anyone replies
        fees.gate(k, job, out)
    return out


@bp.get("/api/match/pick/<token>")
@guarded
def pick_get(token):
    if fees is not None:
        fees.sweep()
        fees.catch_up(token)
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
        if state_of(job) != "open" or (fees is not None and fees.lapsed(conn, k.id)):
            raise Refused("This request is closed, so the reply was not saved", 409)
        if answer == "accept":
            price = int(round(job.details["price"]))
        # V53: the customer is told of a first reply, and of a changed answer or price, a few times at most for one pro
        again, sent = bool(k.answer), k.mailed or 0
        tell = bool(job.email) and mail.ready() and sent < MAX_NOTICES and (not again or k.answer != answer or k.price != price)
        conn.execute(sa.update(picks).where(picks.c.id == k.id).values(answer=answer, price=price, note=note, replied_at=now(), viewed_at=k.viewed_at or now(), mailed=sent + (1 if tell else 0)))
        told = []
        if tell:
            rows = pick_rows(conn, job.id)
            me = next(r for r in rows if r.id == k.id)
            one, many = TRADES[trade_of(job.trade)]
            told.append(dict(notices.replied(job.first_name, job.token, me.business if me.painter_id else None, answer, price, note, sum(1 for r in rows if r.answer), len(rows), one, many, again), to=job.email))
        k, job = load_pick(conn, token)
    mail.send_all(told)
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
    if not partial or "trade" in j:
        out["trade"] = trade_of(j.get("trade"))
    if not partial or "zips" in j:
        out["zips"] = clean_list(j.get("zips"), clean_zip)
    if not partial or "towns" in j:
        out["towns"] = clean_list(j.get("towns"), lambda s: text(s, 60, "Town"))
    for key in ("insured", "verified", "active"):
        if key in j:
            out[key] = j.get(key) is True
    return out


def joined_place(j):
    """The Google place ID of a painter being added from the outreach list, if any."""
    place = j.get("place_id")
    if place in (None, ""):
        return None
    if not (isinstance(place, str) and places.PLACE_ID.fullmatch(place)):
        raise Refused("That Google listing is not valid")
    return place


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
    j = request.get_json(silent=True) or {}
    v = painter_values(j)
    v.setdefault("insured", False); v.setdefault("verified", False); v.setdefault("active", True)
    check_alerts(v)
    place = joined_place(j)
    t = now()
    with engine().begin() as conn:
        if place and conn.execute(sa.select(painters.c.id).where(painters.c.place_id == place)).first():
            raise Refused("That Google listing already belongs to one of your painters", 409)
        pid = conn.execute(sa.insert(painters).values(created_at=t, updated_at=t, place_id=place, **v)).inserted_primary_key[0]
        if place:                              # "Joined": every request waiting on this listing now belongs to the new painter
            conn.execute(sa.update(picks).where(picks.c.place_id == place, picks.c.painter_id.is_(None)).values(painter_id=pid, outreach="joined"))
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
            out.append({"id": job.id, "token": job.token, "trade": trade_of(job.trade), "state": state_of(job), "created": stamp(job.created_at), "expires": stamp(job.expires_at), "matched_at": stamp(job.matched_at),
                        "zip": job.zip, "first_name": job.first_name, "town": job.town, "phone": job.phone, "email": job.email,
                        "estimate": {"price": job.details["price"], "range": job.details["range"]}, "rooms": len(rooms_sent(job)),
                        "picks": [dict(id=k.id, token=k.token, painter=k.painter_id, business=k.business or ("From Google's list (see Outreach)" if from_google(k) else "A " + TRADES[trade_of(job.trade)][0]), google=from_google(k),
                                       opened=stamp(k.viewed_at), chosen=job.matched_pick == k.id, **reply_of(k)) for k in ks]})
    return jsonify(jobs=out)


@bp.get("/api/match/admin/outreach")
@guarded
def admin_outreach():
    """Painters from Google's list that customers picked. The app never contacts them: the owner
    does, with the job link. Names and phone numbers come from Google now and are not saved."""
    admin_ok()
    with engine().begin() as conn:
        purge(conn)
        rows = conn.execute(sa.select(picks, jobs.c.token.label("job_token"), jobs.c.first_name, jobs.c.town, jobs.c.zip, jobs.c.status, jobs.c.expires_at, jobs.c.created_at.label("sent_at"),
                                      jobs.c.matched_pick, jobs.c.details, jobs.c.trade.label("job_trade"), painters.c.business)
                            .select_from(picks.join(jobs, picks.c.job_id == jobs.c.id).join(painters, picks.c.painter_id == painters.c.id, isouter=True))
                            .where(picks.c.place_id.isnot(None)).order_by(picks.c.id.desc()).limit(150)).all()
    looked, problem = {}, None
    for k in rows:                             # live look-ups, newest first, for the ones still to work on
        if places.configured() and problem is None and k.place_id not in looked and not k.painter_id and (k.outreach or "not_called") in ("not_called", "called") and len(looked) < 30:
            try:
                looked[k.place_id] = places.details(k.place_id, phone=True)
            except places.Unavailable as exc:
                if exc.code == 404:
                    looked[k.place_id] = None
                else:
                    problem = str(exc)
    out = [{"id": k.id, "token": k.token, "place": k.place_id, "trade": trade_of(k.job_trade), "status": k.outreach if k.outreach in OUTREACH else "not_called", "painter": k.painter_id, "business": k.business,
            "job": {"state": state_of(k), "first_name": k.first_name, "town": k.town, "zip": k.zip, "sent": stamp(k.sent_at), "price": k.details["price"], "rooms": len(rooms_sent(k))},
            "opened": stamp(k.viewed_at), "chosen": k.matched_pick == k.id, **reply_of(k)} for k in rows]
    return jsonify(outreach=out, places=looked, google=places.configured(), problem=problem)


@bp.put("/api/match/admin/outreach/<int:pick_id>")
@guarded
def admin_outreach_status(pick_id):
    admin_ok()
    status = (request.get_json(silent=True) or {}).get("status")
    if status not in ("not_called", "called", "not_interested"):
        raise Refused("Choose not called, called or not interested. A painter who joins is added from the Joined button.")
    with engine().begin() as conn:
        k = conn.execute(sa.select(picks).where(picks.c.id == pick_id, picks.c.place_id.isnot(None))).first()
        if not k:
            raise Refused("No such outreach line", 404)
        if k.painter_id:
            raise Refused("That painter has already joined", 409)
        # "Not interested" is about the painter, so it covers every request for them and takes them off customers' lists.
        # "Called" is about one job link.
        same = picks.c.place_id == k.place_id if status == "not_interested" or k.outreach == "not_interested" else picks.c.id == k.id
        conn.execute(sa.update(picks).where(same, picks.c.painter_id.is_(None)).values(outreach=status))
    return jsonify(ok=True)


@bp.get("/api/match/admin/google")
@guarded
def admin_google_check():
    """What the Google list returns for a zip right now, or Google's own words for why it cannot."""
    admin_ok()
    z, trade = clean_zip(request.args.get("zip")), trade_of(request.args.get("trade"))
    if not places.configured():
        raise Refused("The Google key is not set in Railway yet (GOOGLE_PLACES_KEY)", 503)
    try:
        found = places.near(z, FILL_TO, (), trade)
    except places.Unavailable as exc:
        raise Refused("Google said: " + str(exc), 502)
    return jsonify(zip=z, trade=trade, results=found, used_today=places.used_today(), daily_limit=places.daily_limit())


def init(app, access_ok):
    """Attach the matching routes to the app. access_ok is the app's access-code check."""
    global _access_ok
    _access_ok = access_ok
    app.register_blueprint(bp)
