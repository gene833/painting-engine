"""Accounts: who a person is, and the projects they keep.

Sign-in has no password. A person shows that an email address is theirs in one of two ways: with Google (the page
hands us Google's signed note and Google confirms it), or with a six-digit code we email to them. Either way they get
a session: a long random token that the page keeps and sends back in the X-Account header. Only a hash of it is stored
here, so the database alone cannot be used to sign in as anyone.

An account has a kind, home or pro, from its first day. A project is what a person keeps: a name, a small picture and
a short summary of the look, and the room itself in parts (its photo and outlines, the furniture-free picture, each AI
picture of the visit, and an index saying how they go together), so the page can open it again exactly as it was
without asking the AI for anything. The server keeps the parts as they are sent and hands them back only to their
owner; it does not look inside them.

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
MAX_PARTS = 12                        # the index, the furniture-free picture, the photo and up to eight AI pictures, with one to spare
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
    return out


def user_view(u):
    return {"email": u.email, "name": u.name, "kind": u.kind, "since": M.stamp(u.created_at)}


def project_view(p, room=False):
    thumb = "data:image/jpeg;base64," + base64.b64encode(p.thumb).decode() if p.thumb else ""
    return {"id": p.id, "name": p.name, "created": M.stamp(p.created_at), "updated": M.stamp(p.updated_at), "summary": p.summary or {}, "thumb": thumb, "room": bool(room)}


def has_room(conn, pid):
    """Whether the whole room is kept with this project (its index is there), so it can be opened again."""
    return conn.execute(sa.select(parts.c.id).where(parts.c.project_id == pid, parts.c.name == "index")).first() is not None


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
    return jsonify(session=token, new=new, user=user_view(u), projects=list_projects(conn, u.id)), 201 if new else 200


def list_projects(conn, user_id):
    whole = {row.project_id for row in conn.execute(sa.select(parts.c.project_id).join(projects, projects.c.id == parts.c.project_id).where(projects.c.user_id == user_id, parts.c.name == "index"))}
    return [project_view(p, p.id in whole) for p in conn.execute(sa.select(projects).where(projects.c.user_id == user_id).order_by(projects.c.updated_at.desc(), projects.c.id.desc()))]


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
    send_email(email, "Your HomeQuoter code: " + code, "Your HomeQuoter sign-in code is " + code + ".\n\nIt works for " + str(CODE_MINUTES) + " minutes. If you did not ask for it, you can ignore this email.\n")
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
    with M.engine().begin() as conn:
        u = signed_in(conn)
        return jsonify(user=user_view(u), projects=list_projects(conn, u.id))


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
        if change:
            conn.execute(users.update().where(users.c.id == u.id).values(**change))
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
        conn.execute(parts.delete().where(parts.c.project_id.in_(sa.select(projects.c.id).where(projects.c.user_id == u.id))))
        conn.execute(projects.delete().where(projects.c.user_id == u.id))
        conn.execute(sessions.delete().where(sessions.c.user_id == u.id))
        conn.execute(codes.delete().where(codes.c.email == u.email))
        conn.execute(users.delete().where(users.c.id == u.id))
    return jsonify(deleted=True)


# ---------------------------------------------------------------- projects
def own_project(conn, u, pid):
    p = conn.execute(sa.select(projects).where(projects.c.id == pid, projects.c.user_id == u.id)).first()
    if p is None:
        raise Refused("That project was not found", 404)      # the same answer for someone else's project as for none at all
    return p


@bp.post("/api/account/projects")
@guarded
def add_project():
    j = request.get_json(silent=True) or {}
    with M.engine().begin() as conn:
        u = signed_in(conn)
        if conn.execute(sa.select(sa.func.count()).select_from(projects).where(projects.c.user_id == u.id)).scalar() >= MAX_PROJECTS:
            raise Refused("That is the most projects one account can keep. Delete one to add another.")
        t = M.now()
        pid = conn.execute(projects.insert().values(user_id=u.id, name=M.text(j.get("name"), 80, "A name for the project", required=True), created_at=t, updated_at=t,
                                                    summary=clean_summary(j.get("summary")), thumb=clean_thumb(j.get("thumb")))).inserted_primary_key[0]
        return jsonify(project=project_view(own_project(conn, u, pid), has_room(conn, pid))), 201


@bp.post("/api/account/projects/<int:pid>")
@guarded
def change_project(pid):
    j = request.get_json(silent=True) or {}
    with M.engine().begin() as conn:
        u = signed_in(conn)
        own_project(conn, u, pid)
        change = {"updated_at": M.now()}
        if "name" in j:
            change["name"] = M.text(j.get("name"), 80, "A name for the project", required=True)
        if "summary" in j:
            change["summary"] = clean_summary(j.get("summary"))
        if "thumb" in j:
            change["thumb"] = clean_thumb(j.get("thumb"))
        conn.execute(projects.update().where(projects.c.id == pid).values(**change))
        return jsonify(project=project_view(own_project(conn, u, pid), has_room(conn, pid)))


@bp.post("/api/account/projects/<int:pid>/delete")
@guarded
def delete_project(pid):
    with M.engine().begin() as conn:
        u = signed_in(conn)
        own_project(conn, u, pid)
        conn.execute(parts.delete().where(parts.c.project_id == pid))
        conn.execute(projects.delete().where(projects.c.id == pid))
    return jsonify(deleted=True)


# ---------------------------------------------------------------- the room itself, in parts
@bp.post("/api/account/projects/<int:pid>/parts/<name>")
@guarded
def keep_part(pid, name):
    """Keep one part of a saved room, replacing the part of that name. The part called index says which parts make
    up the room now; any other part of the project is let go when it is saved."""
    j = request.get_json(silent=True)
    if not PART_NAME.fullmatch(name) or not isinstance(j, dict) or not j:
        raise Refused("That part of the room cannot be saved")
    data, t = gzip.compress(json.dumps(j, separators=(",", ":")).encode(), 5), M.now()
    with M.engine().begin() as conn:
        u = signed_in(conn)
        own_project(conn, u, pid)
        have = {row.name: row.size for row in conn.execute(sa.select(parts.c.name, parts.c.size).where(parts.c.project_id == pid))}
        if name not in have and len(have) >= MAX_PARTS:
            raise Refused("This room has as many pictures saved as it can keep")
        used = conn.execute(sa.select(sa.func.coalesce(sa.func.sum(parts.c.size), 0)).select_from(parts.join(projects, projects.c.id == parts.c.project_id)).where(projects.c.user_id == u.id)).scalar()
        if used - have.get(name, 0) + len(data) > MAX_KEPT:
            raise Refused("Your saved rooms are full. Delete a project to make room for this one.")
        if name in have:
            conn.execute(parts.update().where(parts.c.project_id == pid, parts.c.name == name).values(data=data, size=len(data), updated_at=t))
        else:
            conn.execute(parts.insert().values(project_id=pid, name=name, data=data, size=len(data), updated_at=t))
        if name == "index" and isinstance(j.get("parts"), list):
            keepers = {str(n) for n in j["parts"]} | {"index"}
            conn.execute(parts.delete().where(parts.c.project_id == pid, parts.c.name.notin_(keepers)))
        conn.execute(projects.update().where(projects.c.id == pid).values(updated_at=t))
    return jsonify(saved=True, size=len(data))


@bp.get("/api/account/projects/<int:pid>/parts/<name>")
@guarded
def give_part(pid, name):
    if not PART_NAME.fullmatch(name):
        raise Refused("That part of the room was not found", 404)
    with M.engine().begin() as conn:
        u = signed_in(conn)
        own_project(conn, u, pid)
        row = conn.execute(sa.select(parts.c.data).where(parts.c.project_id == pid, parts.c.name == name)).first()
    if row is None:
        raise Refused("That part of the room was not found", 404)
    return Response(gzip.decompress(row.data), mimetype="application/json")


def init(app):
    app.register_blueprint(bp)
