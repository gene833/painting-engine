"""Accounts: who a person is, and the projects they keep.

Sign-in has no password. A person shows that an email address is theirs in one of two ways: with Google (the page
hands us Google's signed note and Google confirms it), or with a six-digit code we email to them. Either way they get
a session: a long random token that the page keeps and sends back in the X-Account header. Only a hash of it is stored
here, so the database alone cannot be used to sign in as anyone.

An account has a kind, home or pro, from its first day. A project is what a person keeps: a name and the rooms of one
job, up to ten. A room has a name, a small picture and a short summary of the look, and the room itself in parts (its
photo and outlines, the furniture-free picture, each AI picture of the visit, and an index saying how they go
together), so the page can open it again exactly as it was without asking the AI for anything. The server keeps the
parts as they are sent and hands them back only to their owner; it does not look inside them.

Before V46 a project was one room and held that room's parts itself. Such a project is given its room, and its parts
are moved under it, the first time its owner comes back (see adopt). The old addresses for a project's parts still
work: they mean the project's first room.

Nothing here touches the photo, color, floor, furniture, price or matching parts.
"""
import base64, binascii, datetime, gzip, hashlib, hmac, io, json, os, re, secrets, threading, time

import requests
from flask import Blueprint, Response, current_app, jsonify, request
from PIL import Image
import sqlalchemy as sa

from . import match as M

bp = Blueprint("accounts", __name__)

SESSION_DAYS = 60
CODE_MINUTES = 10
CODE_TRIES = 5               # wrong guesses at one code before it is thrown away
CODES_PER_EMAIL = 3          # codes one address can ask for in ten minutes
CODES_PER_HOUR = 120         # for everyone together: a ceiling on what a flood of requests can cost in emails
MAX_PROJECTS = 60
MAX_ROOMS = 10                        # rooms in one project
MAX_PARTS = 16                        # of one room: the index, the furniture-free picture, the photo, up to eight AI pictures, the room under moved furniture,
                                      # the two pictures a request to pros is sent with (V51), with two to spare
MAX_KEPT = 150 * 1024 * 1024          # what one account's saved rooms may take up, as kept (squeezed)
PART_NAME = re.compile(r"[a-z0-9]{1,24}")
KINDS = ("home", "pro")
GOOGLE_ISSUERS = ("accounts.google.com", "https://accounts.google.com")

users = sa.Table(
    "users", M.md,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("email", sa.String(160), nullable=False, unique=True, index=True),
    sa.Column("name", sa.String(80), nullable=False, default=""),
    sa.Column("kind", sa.String(8), nullable=False, default="home"),          # home or pro
    sa.Column("rates", sa.JSON),                                              # V54: a business account's own rates, as the page keeps them; none until they are set
    sa.Column("business", sa.JSON),                                           # V55: what the business is called on its proposals: name, phone, email, registration number, and its usual choices
    sa.Column("google_sub", sa.String(64), unique=True),                      # Google's own id for the person, if they ever signed in with Google
    sa.Column("created_at", sa.DateTime, nullable=False),
    sa.Column("seen_at", sa.DateTime, nullable=False),
)
sessions = sa.Table(
    "sessions", M.md,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False, index=True),
    sa.Column("token_hash", sa.String(64), nullable=False, unique=True, index=True),
    sa.Column("created_at", sa.DateTime, nullable=False),
    sa.Column("used_at", sa.DateTime, nullable=False),
    sa.Column("expires_at", sa.DateTime, nullable=False),
)
codes = sa.Table(
    "login_codes", M.md,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("email", sa.String(160), nullable=False, index=True),
    sa.Column("code_hash", sa.String(64), nullable=False),
    sa.Column("created_at", sa.DateTime, nullable=False, index=True),
    sa.Column("expires_at", sa.DateTime, nullable=False),
    sa.Column("tries", sa.Integer, nullable=False, default=0),
)
projects = sa.Table(
    "projects", M.md,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False, index=True),
    sa.Column("name", sa.String(80), nullable=False),
    sa.Column("created_at", sa.DateTime, nullable=False),
    sa.Column("updated_at", sa.DateTime, nullable=False),
    sa.Column("summary", sa.JSON, nullable=False),
    sa.Column("thumb", sa.LargeBinary),
    sa.Column("job", sa.JSON),                                               # V48: what was answered for the whole job, once: who buys the paint, the stairs
)

parts = sa.Table(
    "project_parts", M.md,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("project_id", sa.Integer, sa.ForeignKey("projects.id"), nullable=False, index=True),
    sa.Column("name", sa.String(24), nullable=False),
    sa.Column("data", sa.LargeBinary, nullable=False),                        # the part as sent, squeezed
    sa.Column("size", sa.Integer, nullable=False),
    sa.Column("updated_at", sa.DateTime, nullable=False),
    sa.UniqueConstraint("project_id", "name"),
)

rooms = sa.Table(
    "rooms", M.md,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("project_id", sa.Integer, sa.ForeignKey("projects.id"), nullable=False, index=True),
    sa.Column("name", sa.String(60), nullable=False),
    sa.Column("position", sa.Integer, nullable=False),                       # the order of the rooms in their project: 1, 2, 3 … (a removed room leaves a gap)
    sa.Column("created_at", sa.DateTime, nullable=False),
    sa.Column("updated_at", sa.DateTime, nullable=False),
    sa.Column("summary", sa.JSON, nullable=False),
    sa.Column("thumb", sa.LargeBinary),
    sa.UniqueConstraint("project_id", "position"),                           # two requests at once cannot both make "the first room"
)
room_parts = sa.Table(
    "room_parts", M.md,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("room_id", sa.Integer, sa.ForeignKey("rooms.id"), nullable=False, index=True),
    sa.Column("name", sa.String(24), nullable=False),
    sa.Column("data", sa.LargeBinary, nullable=False),                        # the part as sent, squeezed
    sa.Column("size", sa.Integer, nullable=False),
    sa.Column("updated_at", sa.DateTime, nullable=False),
    sa.UniqueConstraint("room_id", "name"),
)

_lock = threading.Lock()
_asks = {}                   # address -> times it asked for a code or tried one, for slowing a guesser down


class Refused(M.Refused):
    pass


def guarded(fn):
    """Turn refusals into plain error replies, and keep database trouble from leaking details."""
    def inner(*a, **kw):
        try:
            return fn(*a, **kw)
        except M.Refused as exc:
            return jsonify(error=str(exc)), exc.code
        except sa.exc.SQLAlchemyError as exc:
            current_app.logger.warning("accounts database error: %s", type(exc).__name__)
            return jsonify(error="Accounts are unavailable right now. Try again in a minute."), 503
    inner.__name__ = fn.__name__
    return inner


# ---------------------------------------------------------------- what is switched on
def google_client():
    return os.getenv("GOOGLE_CLIENT_ID", "").strip()


def email_ready():
    return bool(os.getenv("EMAIL_KEY", "").strip() and os.getenv("EMAIL_FROM", "").strip())


def status():
    """For /healthz: which ways of signing in are connected. Accounts need the database and at least one way in."""
    return {"google": bool(M.configured() and google_client()), "email": bool(M.configured() and email_ready())}


# ---------------------------------------------------------------- small helpers
def sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


def address():
    return request.headers.get("X-Forwarded-For", request.remote_addr or "").split(",")[0].strip()


def slow_down(limit=20):
    """One address may ask for or try codes only so often in ten minutes."""
    who, t = address(), time.time()
    with _lock:
        for key in list(_asks):
            _asks[key] = [x for x in _asks[key] if t - x < 600]
            if not _asks[key]:
                del _asks[key]
        if len(_asks.get(who, [])) >= limit:
            raise Refused("Too many tries. Wait ten minutes.", 429)
        _asks.setdefault(who, []).append(t)


def clean_kind(value, default="home"):
    k = str(value or "").strip().lower() or default
    if k not in KINDS:
        raise Refused("Choose home or pro")
    return k


def clean_thumb(src):
    """A small picture for the list of projects: decoded, checked, made small and saved again as a plain JPEG."""
    if not src:
        return None
    s = str(src)
    if not s.startswith("data:image/") or ";base64," not in s or len(s) > 900_000:
        raise Refused("That picture cannot be used")
    try:
        im = Image.open(io.BytesIO(base64.b64decode(s.split(";base64,", 1)[1], validate=True)))
        im.load()
    except (binascii.Error, ValueError, OSError):
        raise Refused("That picture cannot be used")
    if im.format not in ("JPEG", "PNG") or im.width * im.height > 30_000_000:
        raise Refused("That picture cannot be used")
    im = im.convert("RGB")
    im.thumbnail((480, 480))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=78)
    return out.getvalue()


def clean_summary(value):
    """What the list shows under a project's name. Short strings and whole numbers only; anything else is dropped."""
    d = value if isinstance(value, dict) else {}
    out = {}
    for key in ("colors", "floor", "trade", "note"):
        if isinstance(d.get(key), str) and d[key].strip():
            out[key] = M.text(d[key], 200, key)
    rng = d.get("range")
    if isinstance(rng, (list, tuple)) and len(rng) == 2 and all(isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < 10_000_000 for v in rng):
        out["range"] = [int(rng[0]), int(rng[1])]
    rooms = d.get("rooms")
    if isinstance(rooms, int) and not isinstance(rooms, bool) and 0 < rooms < 100:
        out["rooms"] = rooms
    if d.get("price") in ("none", "open", "set"):      # V56: nothing picked yet; picked, with questions left; priced
        out["price"] = d["price"]
    return out


def user_view(u):
    return {"email": u.email, "name": u.name, "kind": u.kind, "since": M.stamp(u.created_at), "rates": u.rates if isinstance(u.rates, dict) else None,
            "business": u.business if isinstance(u.business, dict) else None}


# What other parts of the server add to an account (V55, proposals.py): more to send with its projects, each a name
# and a function of (conn, user); and what to do when a project or the account is deleted.
also = {}
on_project_gone = []
on_account_gone = []
on_changed = []            # V62: after an account changes its own details, each is called with (conn, the account as it was, what changed)
clean_business = None


def more(conn, u):
    return {name: fn(conn, u) for name, fn in also.items()}


# ---------------------------------------------------------------- a business account's own rates (V54)
# What a pro charges, in dollars: for paint by the square foot, the foot or the piece; for a repair by the spot; for a
# floor by the square foot installed; and a few flat amounts. The page works the price out from them (pro.js) and holds
# the standard number for any that was never set, so only what was set is kept here. They are that account's alone:
# nothing else reads them, and no other account or page is ever sent them.
RATE_KEYS = ("wall", "ceil", "baseboard", "casing", "door", "primer", "setup", "gallon", "minimum",
             "patchSmall", "patchMedium", "patchLarge", "crack", "stain", "peel",
             "wood", "vinyl", "tile", "carpet", "oldCarpet", "oldWood", "oldTile", "stairCarpet", "stairVinyl", "stairWood", "furniture")
MAX_RATE = 100000


def clean_rates(value):
    """Rates as the page sent them: known names only, each a number of dollars from zero up. None puts the standard
    numbers back."""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise Refused("Those rates could not be read")
    out = {}
    for k in RATE_KEYS:
        if k in value:
            v = value[k]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= MAX_RATE:      # (a number that is not a number fails the comparison too)
                raise Refused("Each rate is a number of dollars, zero or more")
            out[k] = round(float(v), 2)
    return out


def room_view(r, whole):
    """One room as the list shows it. whole: the room itself is kept (its index is there), so it can be opened again."""
    return {"id": r.id, "name": r.name, "updated": M.stamp(r.updated_at), "summary": r.summary or {}, "whole": bool(whole)}


def project_view(p, its_rooms):
    """A project with its rooms in order. The picture and the summary are its first room's; "room" says whether any
    of its rooms can be opened again (what pages before V46 look at)."""
    thumb = "data:image/jpeg;base64," + base64.b64encode(p.thumb).decode() if p.thumb else ""
    return {"id": p.id, "name": p.name, "created": M.stamp(p.created_at), "updated": M.stamp(p.updated_at), "summary": p.summary or {}, "thumb": thumb,
            "room": any(r["whole"] for r in its_rooms), "rooms": its_rooms, "job": p.job or {}}


def clean_job(value):
    """What was answered for the whole job, so no room asks it again: a few short words or whole numbers under short
    names (who buys the paint; the stairs, and the room they are counted with). Anything else is dropped."""
    out = {}
    for key, v in (value.items() if isinstance(value, dict) else ()):
        if not (isinstance(key, str) and re.fullmatch(r"[A-Za-z]{1,20}", key)) or len(out) >= 12:
            continue
        if isinstance(v, str) and 0 < len(v.strip()) <= 40:
            out[key] = v.strip()
        elif isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 2 ** 31:
            out[key] = v
    return out


def clean_room_name(value, default=""):
    return M.text(value, 60, "A name for the room") or default


# ---------------------------------------------------------------- sessions
def start_session(conn, user_id):
    token, t = secrets.token_urlsafe(32), M.now()
    conn.execute(sessions.insert().values(user_id=user_id, token_hash=sha(token), created_at=t, used_at=t, expires_at=t + datetime.timedelta(days=SESSION_DAYS)))
    conn.execute(sessions.delete().where(sessions.c.expires_at < t))
    return token


def signed_in(conn):
    """The person this request comes from, or a refusal. A session that is used stays open another sixty days."""
    token = request.headers.get("X-Account", "").strip()
    if not token or len(token) > 200:
        raise Refused("Sign in first", 401)
    t = M.now()
    row = conn.execute(sa.select(sessions.c.user_id, sessions.c.used_at, sessions.c.expires_at).where(sessions.c.token_hash == sha(token))).first()
    if not row or row.expires_at < t:
        raise Refused("Sign in again", 401)
    if (t - row.used_at).total_seconds() > 3600:      # at most one write an hour for this
        conn.execute(sessions.update().where(sessions.c.token_hash == sha(token)).values(used_at=t, expires_at=t + datetime.timedelta(days=SESSION_DAYS)))
        conn.execute(users.update().where(users.c.id == row.user_id).values(seen_at=t))
    return conn.execute(sa.select(users).where(users.c.id == row.user_id)).first()


def find_or_make(conn, email, name="", kind=None, google_sub=None):
    """The account for an email address that has just been shown to be theirs. Made on the first sign-in."""
    t = M.now()
    u = conn.execute(sa.select(users).where(users.c.email == email)).first()
    if u is None:
        new_id = conn.execute(users.insert().values(email=email, name=M.text(name, 80, "Name"), kind=clean_kind(kind), google_sub=google_sub, created_at=t, seen_at=t)).inserted_primary_key[0]
        return conn.execute(sa.select(users).where(users.c.id == new_id)).first(), True
    change = {"seen_at": t}
    if google_sub and not u.google_sub:
        change["google_sub"] = google_sub
    if name and not u.name:
        change["name"] = M.text(name, 80, "Name")
    conn.execute(users.update().where(users.c.id == u.id).values(**change))
    return conn.execute(sa.select(users).where(users.c.id == u.id)).first(), False


def welcome(conn, u, new):
    token = start_session(conn, u.id)
    return jsonify(session=token, new=new, user=user_view(u), projects=list_projects(conn, u.id), requests=list_requests(conn, u.id), **more(conn, u)), 201 if new else 200


def adopt(conn, user_id):
    """A project saved before V46 was one room and held that room's parts itself. Give each such project its room and
    move the parts under it. Nothing is lost or rewritten, and a project that has a room is left alone."""
    for p in conn.execute(sa.select(projects).where(projects.c.user_id == user_id, ~sa.exists().where(rooms.c.project_id == projects.c.id))).all():
        rid = conn.execute(rooms.insert().values(project_id=p.id, name="Room 1", position=1, created_at=p.created_at, updated_at=p.updated_at, summary=p.summary or {}, thumb=p.thumb)).inserted_primary_key[0]
        conn.execute(room_parts.insert().from_select(["room_id", "name", "data", "size", "updated_at"],
                                                     sa.select(sa.literal(rid), parts.c.name, parts.c.data, parts.c.size, parts.c.updated_at).where(parts.c.project_id == p.id)))
        conn.execute(parts.delete().where(parts.c.project_id == p.id))


def rooms_of(conn, project_ids):
    """{project id: [its rooms, in order, as the list shows them]}"""
    out = {pid: [] for pid in project_ids}
    if not project_ids:
        return out
    rs = conn.execute(sa.select(rooms.c.id, rooms.c.project_id, rooms.c.name, rooms.c.updated_at, rooms.c.summary).where(rooms.c.project_id.in_(project_ids)).order_by(rooms.c.position, rooms.c.id)).all()
    whole = {row.room_id for row in conn.execute(sa.select(room_parts.c.room_id).where(room_parts.c.room_id.in_([r.id for r in rs]), room_parts.c.name == "index"))} if rs else set()
    for r in rs:
        out[r.project_id].append(room_view(r, r.id in whole))
    return out


# ---------------------------------------------------------------- the account's requests to pros, for My projects (V52)
MAX_SHOWN = 40


def request_view(job, rows):
    """A request this account sent, as My projects shows it: the project it came from, who it went to and what each
    has answered so far. Nothing is looked up from Google for it, so a pro from Google's list has no name here (the
    request's own page looks the name up). No phone, email or address is in it."""
    trade = M.trade_of(job.trade)
    return {"token": job.token, "project": job.project_id, "state": M.state_of(job), "trade": trade, "sent": M.stamp(job.created_at), "expires": M.stamp(job.expires_at),
            "rooms": [r["name"] for r in M.rooms_sent(job)], "estimate": {"price": job.details["price"], "range": job.details["range"]},
            "picks": [dict(business=None if M.from_google(k) else k.business or "A " + M.TRADES[trade][0], google=M.from_google(k), verified=bool(k.verified), chosen=job.matched_pick == k.id, **M.reply_of(k))
                      for k in rows]}


def list_requests(conn, user_id):
    """The account's requests that are open or have a pro chosen, newest first. One that ran out or was withdrawn
    is not listed."""
    live = sa.or_(M.jobs.c.status == "matched", sa.and_(M.jobs.c.status == "open", M.jobs.c.expires_at > M.now()))
    found = conn.execute(sa.select(M.jobs).where(M.jobs.c.user_id == user_id, live).order_by(M.jobs.c.id.desc()).limit(MAX_SHOWN)).all()
    out = []
    for job in found:
        rows = M.pick_rows(conn, job.id)
        out.append(request_view(job, rows))
        if M.fees is not None:      # V65: a chosen pro who has yet to pick the job up, and one who did not in time
            M.fees.in_projects(conn, job, rows, out[-1])
    return out


def list_projects(conn, user_id):
    adopt(conn, user_id)
    ps = conn.execute(sa.select(projects).where(projects.c.user_id == user_id).order_by(projects.c.updated_at.desc(), projects.c.id.desc())).all()
    its = rooms_of(conn, [p.id for p in ps])
    return [project_view(p, its[p.id]) for p in ps]


# ---------------------------------------------------------------- the two ways in
def google_claims(credential):
    """Check the signed note the page was given, the way Google says to: with Google's own library, which checks the
    signature against Google's published keys, that the note was made for this app, that it has not run out, and
    who issued it. Returns what the note says."""
    from google.auth import exceptions as g_errors
    from google.auth.transport import requests as g_requests
    from google.oauth2 import id_token
    try:
        return id_token.verify_oauth2_token(credential, g_requests.Request(), google_client(), clock_skew_in_seconds=10)
    except g_errors.TransportError:
        raise Refused("Google could not be reached. Try again in a moment.", 503)
    except (ValueError, g_errors.GoogleAuthError):
        raise Refused("Google did not accept that sign-in. Try again.", 401)


def send_email(to, subject, body):
    """One plain email, through the email service whose key is set. Returns nothing; refuses if it could not be sent."""
    key, sender = os.getenv("EMAIL_KEY", "").strip(), os.getenv("EMAIL_FROM", "").strip()
    if not key or not sender:
        raise Refused("Signing in by email is not connected yet", 503)
    try:
        r = requests.post("https://api.resend.com/emails", headers={"Authorization": "Bearer " + key}, json={"from": sender, "to": [to], "subject": subject, "text": body}, timeout=10)
    except requests.RequestException:
        raise Refused("The email could not be sent. Try again in a moment.", 503)
    if r.status_code >= 300:
        current_app.logger.warning("email service answered %s", r.status_code)
        raise Refused("The email could not be sent. Try again in a moment.", 503)


@bp.get("/api/account/config")
def config():
    """What the page needs to offer sign-in. The Google client id is public by design."""
    s = status()
    return jsonify(google_client_id=google_client() if s["google"] else "", email=s["email"], ready=s["google"] or s["email"])


@bp.post("/api/account/google")
@guarded
def with_google():
    client = google_client()
    if not client:
        raise Refused("Signing in with Google is not connected yet", 503)
    slow_down()
    j = request.get_json(silent=True) or {}
    credential = str(j.get("credential") or "")
    if not credential or len(credential) > 4096:
        raise Refused("Google did not accept that sign-in. Try again.", 401)
    c = google_claims(credential)
    try:
        fresh = int(c.get("exp", 0)) > time.time()
    except (TypeError, ValueError):
        fresh = False
    if c.get("aud") != client or c.get("iss") not in GOOGLE_ISSUERS or not fresh or str(c.get("email_verified")).lower() != "true" or not c.get("sub"):
        raise Refused("Google did not accept that sign-in. Try again.", 401)
    email = M.clean_email(c.get("email"))
    if not email:
        raise Refused("Google did not accept that sign-in. Try again.", 401)
    with M.engine().begin() as conn:
        u, new = find_or_make(conn, email, name=c.get("given_name") or c.get("name") or "", kind=j.get("kind"), google_sub=str(c["sub"])[:64])
        return welcome(conn, u, new)


@bp.post("/api/account/code")
@guarded
def ask_code():
    """Email a six-digit code to an address. The reply is the same whether or not the address has an account."""
    if not email_ready():
        raise Refused("Signing in by email is not connected yet", 503)
    slow_down()
    email = M.clean_email((request.get_json(silent=True) or {}).get("email"))
    if not email:
        raise Refused("Enter your email address")
    code, t = "%06d" % secrets.randbelow(1_000_000), M.now()
    with M.engine().begin() as conn:
        conn.execute(codes.delete().where(codes.c.created_at < t - datetime.timedelta(hours=2)))
        recent = t - datetime.timedelta(minutes=10)
        if conn.execute(sa.select(sa.func.count()).select_from(codes).where(codes.c.email == email, codes.c.created_at > recent)).scalar() >= CODES_PER_EMAIL:
            raise Refused("A code was just sent. Check your email, or wait ten minutes for a new one.", 429)
        if conn.execute(sa.select(sa.func.count()).select_from(codes).where(codes.c.created_at > t - datetime.timedelta(hours=1))).scalar() >= CODES_PER_HOUR:
            raise Refused("Signing in by email is busy right now. Try again in a little while.", 429)
        conn.execute(codes.insert().values(email=email, code_hash=sha(email + ":" + code), created_at=t, expires_at=t + datetime.timedelta(minutes=CODE_MINUTES), tries=0))
    send_email(email, "Your HueQuote code: " + code, "Your HueQuote sign-in code is " + code + ".\n\nIt works for " + str(CODE_MINUTES) + " minutes. If you did not ask for it, you can ignore this email.\n")
    return jsonify(sent=True, minutes=CODE_MINUTES)


@bp.post("/api/account/code/check")
@guarded
def check_code():
    slow_down()
    j = request.get_json(silent=True) or {}
    email, code, t = M.clean_email(j.get("email")), "".join(ch for ch in str(j.get("code") or "") if ch.isdigit()), M.now()
    if not email or len(code) != 6:
        raise Refused("Enter the six-digit code from your email")
    with M.engine().begin() as conn:
        row = conn.execute(sa.select(codes).where(codes.c.email == email, codes.c.expires_at > t).order_by(codes.c.id.desc())).first()
        if row is None:
            raise Refused("That code has run out. Ask for a new one.", 401)
        if hmac.compare_digest(row.code_hash, sha(email + ":" + code)):
            conn.execute(codes.delete().where(codes.c.email == email))       # a code works once
            u, new = find_or_make(conn, email, name=j.get("name") or "", kind=j.get("kind"))
            return welcome(conn, u, new)
        # a wrong guess is counted (and kept, by leaving this block without an error), then refused
        if row.tries + 1 >= CODE_TRIES:
            conn.execute(codes.delete().where(codes.c.email == email))
            wrong = "Too many wrong tries. Ask for a new code."
        else:
            conn.execute(codes.update().where(codes.c.id == row.id).values(tries=row.tries + 1))
            wrong = "That code is not right. Check your email and try again."
    raise Refused(wrong, 401)


# ---------------------------------------------------------------- the account itself
@bp.get("/api/account/me")
@guarded
def me():
    if M.fees is not None:
        M.fees.sweep()
    with M.engine().begin() as conn:
        u = signed_in(conn)
        return jsonify(user=user_view(u), projects=list_projects(conn, u.id), requests=list_requests(conn, u.id), **more(conn, u))


@bp.post("/api/account/me")
@guarded
def change_me():
    j = request.get_json(silent=True) or {}
    with M.engine().begin() as conn:
        u = signed_in(conn)
        change = {}
        if "name" in j:
            change["name"] = M.text(j.get("name"), 80, "Name")
        if "kind" in j:
            change["kind"] = clean_kind(j.get("kind"))
        if "rates" in j:
            change["rates"] = clean_rates(j.get("rates"))
        if "business" in j and clean_business:
            change["business"] = clean_business(j.get("business"))
        if change:
            conn.execute(users.update().where(users.c.id == u.id).values(**change))
            for fn in on_changed:
                fn(conn, u, change)
        return jsonify(user=user_view(conn.execute(sa.select(users).where(users.c.id == u.id)).first()))


@bp.post("/api/account/signout")
@guarded
def sign_out():
    token = request.headers.get("X-Account", "").strip()
    if token and len(token) <= 200:
        with M.engine().begin() as conn:
            conn.execute(sessions.delete().where(sessions.c.token_hash == sha(token)))
    return jsonify(signed_out=True)


@bp.post("/api/account/delete")
@guarded
def delete_me():
    """Delete the account and everything kept under it. It cannot be undone, so the page must send the email back to confirm."""
    j = request.get_json(silent=True) or {}
    with M.engine().begin() as conn:
        u = signed_in(conn)
        if M.clean_email(j.get("confirm")) != u.email:
            raise Refused("Type your email address to confirm")
        mine = sa.select(projects.c.id).where(projects.c.user_id == u.id)
        conn.execute(room_parts.delete().where(room_parts.c.room_id.in_(sa.select(rooms.c.id).where(rooms.c.project_id.in_(mine)))))
        conn.execute(rooms.delete().where(rooms.c.project_id.in_(mine)))
        conn.execute(parts.delete().where(parts.c.project_id.in_(mine)))
        conn.execute(projects.delete().where(projects.c.user_id == u.id))
        conn.execute(sessions.delete().where(sessions.c.user_id == u.id))
        conn.execute(codes.delete().where(codes.c.email == u.email))
        conn.execute(M.jobs.update().where(M.jobs.c.user_id == u.id).values(project_id=None, user_id=None))      # requests already sent stand on their own, tied to no account
        for gone in on_account_gone:
            gone(conn, u.id)
        conn.execute(users.delete().where(users.c.id == u.id))
    return jsonify(deleted=True)


# ---------------------------------------------------------------- projects and their rooms
def own_project(conn, u, pid):
    adopt(conn, u.id)
    p = conn.execute(sa.select(projects).where(projects.c.id == pid, projects.c.user_id == u.id)).first()
    if p is None:
        raise Refused("That project was not found", 404)      # the same answer for someone else's project as for none at all
    return p


def own_room(conn, u, rid):
    adopt(conn, u.id)
    r = conn.execute(sa.select(rooms).join(projects, projects.c.id == rooms.c.project_id).where(rooms.c.id == rid, projects.c.user_id == u.id)).first()
    if r is None:
        raise Refused("That room was not found", 404)
    return r


def first_room(conn, pid):
    return conn.execute(sa.select(rooms).where(rooms.c.project_id == pid).order_by(rooms.c.position, rooms.c.id)).first()


def freshen(conn, pid, t):
    """After a room changes: the project's picture and summary follow its first room, and it counts as just changed."""
    r, n = first_room(conn, pid), conn.execute(sa.select(sa.func.count()).select_from(rooms).where(rooms.c.project_id == pid)).scalar()
    conn.execute(projects.update().where(projects.c.id == pid).values(updated_at=t, thumb=r.thumb if r is not None else None, summary=dict(r.summary or {}, rooms=n) if r is not None else {}))


def one_project(conn, u, pid):
    return project_view(own_project(conn, u, pid), rooms_of(conn, [pid])[pid])


def room_change(j):
    """What a request may change about a room: its name, its summary, its small picture."""
    change = {}
    if "name" in j:
        change["name"] = M.text(j.get("name"), 60, "A name for the room", required=True)
    if "summary" in j:
        change["summary"] = clean_summary(j.get("summary"))
    if "thumb" in j:
        change["thumb"] = clean_thumb(j.get("thumb"))
    return change


@bp.post("/api/account/projects")
@guarded
def add_project():
    """A new project with its first room. room: that room's name."""
    j = request.get_json(silent=True) or {}
    with M.engine().begin() as conn:
        u = signed_in(conn)
        if conn.execute(sa.select(sa.func.count()).select_from(projects).where(projects.c.user_id == u.id)).scalar() >= MAX_PROJECTS:
            raise Refused("That is the most projects one account can keep. Delete one to add another.")
        t, summary, thumb = M.now(), clean_summary(j.get("summary")), clean_thumb(j.get("thumb"))
        pid = conn.execute(projects.insert().values(user_id=u.id, name=M.text(j.get("name"), 80, "A name for the project", required=True), created_at=t, updated_at=t,
                                                    summary=dict(summary, rooms=1), thumb=thumb, job=clean_job(j.get("job")))).inserted_primary_key[0]
        conn.execute(rooms.insert().values(project_id=pid, name=clean_room_name(j.get("room"), "Room 1"), position=1, created_at=t, updated_at=t, summary=summary, thumb=thumb))
        return jsonify(project=one_project(conn, u, pid)), 201


@bp.post("/api/account/projects/<int:pid>")
@guarded
def change_project(pid):
    """Rename a project, or keep what was answered for the whole job. A page from before V46 also sends the look and
    the picture here: they are its first room's."""
    j = request.get_json(silent=True) or {}
    with M.engine().begin() as conn:
        u = signed_in(conn)
        own_project(conn, u, pid)
        t = M.now()
        if "name" in j:
            conn.execute(projects.update().where(projects.c.id == pid).values(name=M.text(j.get("name"), 80, "A name for the project", required=True), updated_at=t))
        if "job" in j:                                                    # what was answered for the whole job: kept as a whole, as the page sends it
            conn.execute(projects.update().where(projects.c.id == pid).values(job=clean_job(j.get("job")), updated_at=t))
        old = room_change({k: j[k] for k in ("summary", "thumb") if k in j})
        if old:
            conn.execute(rooms.update().where(rooms.c.id == first_room(conn, pid).id).values(updated_at=t, **old))
            freshen(conn, pid, t)
        return jsonify(project=one_project(conn, u, pid))


@bp.post("/api/account/projects/<int:pid>/delete")
@guarded
def delete_project(pid):
    with M.engine().begin() as conn:
        u = signed_in(conn)
        own_project(conn, u, pid)
        conn.execute(room_parts.delete().where(room_parts.c.room_id.in_(sa.select(rooms.c.id).where(rooms.c.project_id == pid))))
        conn.execute(rooms.delete().where(rooms.c.project_id == pid))
        conn.execute(parts.delete().where(parts.c.project_id == pid))
        conn.execute(projects.delete().where(projects.c.id == pid))
        conn.execute(M.jobs.update().where(M.jobs.c.project_id == pid).values(project_id=None))      # a request already sent stands on its own; it no longer points at a project
        for gone in on_project_gone:
            gone(conn, pid)
    return jsonify(deleted=True)


# ---------------------------------------------------------------- one request to pros for the whole project (V51)
def sent_picture(conn, rid, name):
    """A picture kept with a room for sending: the room as it stands ("look") or the photo it began as ("before").
    None when the room was last saved before these were kept."""
    row = conn.execute(sa.select(room_parts.c.data).where(room_parts.c.room_id == rid, room_parts.c.name == name)).first()
    if row is None:
        return None
    try:
        return M.clean_photo(json.loads(gzip.decompress(row.data)).get("img"))
    except (OSError, ValueError, AttributeError):
        raise Refused("A photo could not be read")


@bp.post("/api/account/projects/<int:pid>/request")
@guarded
def request_pros(pid):
    """Send several rooms of one project to the pros picked, as one request. The page sends who it is from, who it
    goes to and, for each room, its id and its job file. The pictures are not sent again: they are the ones kept
    with each room. The room names and the total are the server's own. It is a copy: what is changed, removed or
    deleted in the project afterwards does not change the request."""
    if not M._access_ok():
        raise Refused("Private beta access token required", 401)
    j = request.get_json(silent=True) or {}
    who = M.read_request(j)
    asked = j.get("rooms")
    if not (isinstance(asked, list) and 1 <= len(asked) <= MAX_ROOMS and all(isinstance(a, dict) and isinstance(a.get("id"), int) and not isinstance(a.get("id"), bool) for a in asked)
            and len({a["id"] for a in asked}) == len(asked)):
        raise Refused("Choose the rooms to send, one to %d of them" % MAX_ROOMS)
    with M.engine().begin() as conn:
        u = signed_in(conn)
        p = own_project(conn, u, pid)
        files = [M.clean_details(a.get("job")) for a in asked]
        names = {r.id: r.name for r in conn.execute(sa.select(rooms.c.id, rooms.c.name).where(rooms.c.project_id == pid))}
        its_rooms, images = [], []
        for a, d in zip(asked, files):
            if a["id"] not in names:
                raise Refused("One of those rooms is no longer in this project. Go back and choose the rooms again.", 409)
            painted = sent_picture(conn, a["id"], "look")
            if painted is None:
                raise Refused("“%s” was saved before pictures were kept for sending. Open it once, then send again." % names[a["id"]], 409)
            images.append((painted, sent_picture(conn, a["id"], "before")))
            its_rooms.append(dict(d, name=names[a["id"]]))
        token = M.open_job(conn, who, M.project_details(p.name, its_rooms), images, project_id=pid, user_id=u.id)
        told = M.new_job_notices(conn, token)
    M.mail.send_all(told)
    return jsonify(token=token, days=M.OPEN_DAYS, rooms=len(its_rooms)), 201


@bp.post("/api/account/projects/<int:pid>/rooms")
@guarded
def add_room(pid):
    """One more room in a project, after the ones it has."""
    j = request.get_json(silent=True) or {}
    with M.engine().begin() as conn:
        u = signed_in(conn)
        own_project(conn, u, pid)
        n, last = conn.execute(sa.select(sa.func.count(), sa.func.coalesce(sa.func.max(rooms.c.position), 0)).select_from(rooms).where(rooms.c.project_id == pid)).first()
        if n >= MAX_ROOMS:
            raise Refused("A project holds up to %d rooms. Start a new project for more." % MAX_ROOMS)
        t, c = M.now(), room_change({k: j[k] for k in ("summary", "thumb") if k in j})
        rid = conn.execute(rooms.insert().values(project_id=pid, name=clean_room_name(j.get("name"), "Room %d" % (n + 1)), position=last + 1, created_at=t, updated_at=t,
                                                 summary=c.get("summary", {}), thumb=c.get("thumb"))).inserted_primary_key[0]
        freshen(conn, pid, t)
        return jsonify(room=rid, project=one_project(conn, u, pid)), 201


@bp.post("/api/account/rooms/<int:rid>")
@guarded
def change_room(rid):
    j = request.get_json(silent=True) or {}
    with M.engine().begin() as conn:
        u = signed_in(conn)
        r, t = own_room(conn, u, rid), M.now()
        conn.execute(rooms.update().where(rooms.c.id == rid).values(updated_at=t, **room_change(j)))
        freshen(conn, r.project_id, t)
        return jsonify(room=rid, project=one_project(conn, u, r.project_id))


@bp.post("/api/account/rooms/<int:rid>/delete")
@guarded
def delete_room(rid):
    """Take one room out of its project. A project keeps at least one room: to remove the last, delete the project."""
    with M.engine().begin() as conn:
        u = signed_in(conn)
        r = own_room(conn, u, rid)
        if conn.execute(sa.select(sa.func.count()).select_from(rooms).where(rooms.c.project_id == r.project_id)).scalar() <= 1:
            raise Refused("This is the project's only room. To remove it, delete the project in My projects.")
        conn.execute(room_parts.delete().where(room_parts.c.room_id == rid))
        conn.execute(rooms.delete().where(rooms.c.id == rid))
        job = dict(conn.execute(sa.select(projects.c.job).where(projects.c.id == r.project_id)).scalar() or {})
        if job.get("stairsRoom") == rid:                                  # the stairs were counted with this room: they are asked about again where the next floor is priced
            job.pop("stairs", None); job.pop("stairsRoom", None)
            conn.execute(projects.update().where(projects.c.id == r.project_id).values(job=job))
        freshen(conn, r.project_id, M.now())
        return jsonify(deleted=True, project=one_project(conn, u, r.project_id))


# ---------------------------------------------------------------- the room itself, in parts
def keep(conn, u, r, name, j):
    """Keep one part of a room, replacing the part of that name. The part called index says which parts make up the
    room now; any other part of the room is let go when it is saved."""
    data, t = gzip.compress(json.dumps(j, separators=(",", ":")).encode(), 5), M.now()
    have = {row.name: row.size for row in conn.execute(sa.select(room_parts.c.name, room_parts.c.size).where(room_parts.c.room_id == r.id))}
    if name not in have and len(have) >= MAX_PARTS:
        raise Refused("This room has as many pictures saved as it can keep")
    used = conn.execute(sa.select(sa.func.coalesce(sa.func.sum(room_parts.c.size), 0)).select_from(room_parts.join(rooms, rooms.c.id == room_parts.c.room_id).join(projects, projects.c.id == rooms.c.project_id))
                        .where(projects.c.user_id == u.id)).scalar()
    if used - have.get(name, 0) + len(data) > MAX_KEPT:
        raise Refused("Your saved rooms are full. Delete a project to make room for this one.")
    if name in have:
        conn.execute(room_parts.update().where(room_parts.c.room_id == r.id, room_parts.c.name == name).values(data=data, size=len(data), updated_at=t))
    else:
        conn.execute(room_parts.insert().values(room_id=r.id, name=name, data=data, size=len(data), updated_at=t))
    if name == "index" and isinstance(j.get("parts"), list):
        keepers = {str(n) for n in j["parts"]} | {"index"}
        conn.execute(room_parts.delete().where(room_parts.c.room_id == r.id, room_parts.c.name.notin_(keepers)))
    conn.execute(rooms.update().where(rooms.c.id == r.id).values(updated_at=t))
    conn.execute(projects.update().where(projects.c.id == r.project_id).values(updated_at=t))
    return jsonify(saved=True, size=len(data))


def give(conn, r, name):
    row = conn.execute(sa.select(room_parts.c.data).where(room_parts.c.room_id == r.id, room_parts.c.name == name)).first()
    if row is None:
        raise Refused("That part of the room was not found", 404)
    return Response(gzip.decompress(row.data), mimetype="application/json")


def part_to_keep(name):
    j = request.get_json(silent=True)
    if not PART_NAME.fullmatch(name) or not isinstance(j, dict) or not j:
        raise Refused("That part of the room cannot be saved")
    return j


@bp.post("/api/account/rooms/<int:rid>/parts/<name>")
@guarded
def keep_part(rid, name):
    j = part_to_keep(name)
    with M.engine().begin() as conn:
        u = signed_in(conn)
        return keep(conn, u, own_room(conn, u, rid), name, j)


@bp.get("/api/account/rooms/<int:rid>/parts/<name>")
@guarded
def give_part(rid, name):
    if not PART_NAME.fullmatch(name):
        raise Refused("That part of the room was not found", 404)
    with M.engine().begin() as conn:
        u = signed_in(conn)
        return give(conn, own_room(conn, u, rid), name)


# a page from before V46 keeps and asks for a project's parts: they are its first room's
@bp.post("/api/account/projects/<int:pid>/parts/<name>")
@guarded
def keep_part_old(pid, name):
    j = part_to_keep(name)
    with M.engine().begin() as conn:
        u = signed_in(conn)
        own_project(conn, u, pid)
        return keep(conn, u, first_room(conn, pid), name, j)


@bp.get("/api/account/projects/<int:pid>/parts/<name>")
@guarded
def give_part_old(pid, name):
    if not PART_NAME.fullmatch(name):
        raise Refused("That part of the room was not found", 404)
    with M.engine().begin() as conn:
        u = signed_in(conn)
        own_project(conn, u, pid)
        return give(conn, first_room(conn, pid), name)


@bp.post("/api/account/requests")
@guarded
def claim_request():
    """Tie a one-room request to the account it was sent from, and to the project its room is in, so its replies show
    in My projects (V52). The page does this right after sending. The request's own link is the proof that it is this
    person's: whoever holds it can already read the request, choose a pro and withdraw it. A request for a whole
    project is tied when it is made and needs none of this."""
    j = request.get_json(silent=True) or {}
    with M.engine().begin() as conn:
        u = signed_in(conn)
        job = M.load_job(conn, j.get("token"))
        if job.user_id not in (None, u.id):
            raise Refused("That request is in another account", 409)
        pid, rid = job.project_id, j.get("room")
        if isinstance(rid, int) and not isinstance(rid, bool):
            pid = own_room(conn, u, rid).project_id
        conn.execute(M.jobs.update().where(M.jobs.c.id == job.id).values(user_id=u.id, project_id=pid))
        job = conn.execute(sa.select(M.jobs).where(M.jobs.c.id == job.id)).first()
        return jsonify(request=request_view(job, M.pick_rows(conn, job.id)))


def init(app):
    app.register_blueprint(bp)
