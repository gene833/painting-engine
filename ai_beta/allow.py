"""Who may use the AI, and how much.

Three kinds of caller, told apart by the Authorization header the page already sends with every AI request:

  - the access code: the owner or a tester. No limit but the day's budget, exactly as before.
  - a signed-in account (the header carries its session): its own free allowance.
  - anyone else, with nothing in the header: a visitor, counted by network address, with a smaller allowance.

Free use is OFF unless FREE_USE is "on" (and the database is there to count in). Until then everything but the access
code is refused, as it always was. Turning it on is the owner's decision: it lets people spend the AI budget without
a code. The day's budget (BETA_DAILY_CALLS) still stands over everything.

The allowance is counted in what a person sees: rooms opened and AI pictures made. Behind a room there are three
requests (find the outlines, draw the room without its furniture, read its size); behind an AI picture two or three
(draw it, find its outlines again, perhaps the furniture-free picture again). Opening a room hands out a ticket for
each follow-up, and so does making a picture, so the follow-ups are not counted twice and cannot be asked for on their
own. A request is counted only when it succeeds.
"""
import datetime, hmac, os

from flask import Blueprint, g, jsonify, request
import sqlalchemy as sa

from . import match as M
from . import accounts as AC

bp = Blueprint("allow", __name__)
DEFAULTS = {"visitor": (1, 1), "account": (3, 3)}      # rooms, AI pictures

usage = sa.Table(
    "allowance", M.md,
    sa.Column("key", sa.String(80), primary_key=True),                        # u:<account id> or ip:<network address>
    sa.Column("rooms", sa.Integer, nullable=False, default=0),
    sa.Column("pictures", sa.Integer, nullable=False, default=0),
    sa.Column("rereads", sa.Integer, nullable=False, default=0),              # tickets: outlines of an AI picture just made
    sa.Column("empties", sa.Integer, nullable=False, default=0),              # tickets: a furniture-free picture
    sa.Column("scans", sa.Integer, nullable=False, default=0),                # tickets: a room's size
    sa.Column("said_no", sa.Integer, nullable=False, default=0),              # times a limit stopped this caller
    sa.Column("updated_at", sa.DateTime, nullable=False),
)


def on():
    return os.getenv("FREE_USE", "").strip().lower() == "on" and M.configured()


def limits(who):
    """(rooms, AI pictures) a visitor or an account gets free. Settings the owner can change in Railway."""
    out = []
    for name, default in zip(("FREE_ROOMS_", "FREE_PICTURES_"), DEFAULTS[who]):
        try:
            out.append(max(0, min(1000, int(os.getenv(name + who.upper(), str(default))))))
        except ValueError:
            out.append(default)
    return tuple(out)


def network():
    """The caller's network address as the host in front of the app saw it: the last hop it added, not a list the
    caller could have written themselves."""
    real = request.headers.get("X-Real-IP", "").strip()
    if real:
        return real[:60]
    hops = [h.strip() for h in request.headers.get("X-Forwarded-For", "").split(",") if h.strip()]
    return (hops[-1] if hops else request.remote_addr or "unknown")[:60]


def has_code():
    secret, value = os.getenv("BETA_ACCESS_TOKEN", ""), request.headers.get("Authorization", "")
    return len(secret) >= 24 and hmac.compare_digest(value.encode(), ("Bearer " + secret).encode())


def sent_token():
    """What came after "Bearer" in the header. The page always sends the word, with nothing after it for a visitor."""
    value = request.headers.get("Authorization", "").strip()
    if value.lower() == "bearer":
        return ""
    return (value[7:] if value.startswith("Bearer ") else value).strip()


def account_of(conn, token):
    """The account a session token belongs to, or None."""
    if not 30 <= len(token) <= 200:
        return None
    row = conn.execute(sa.select(AC.sessions.c.user_id, AC.sessions.c.expires_at).where(AC.sessions.c.token_hash == AC.sha(token))).first()
    if row is None or row.expires_at < M.now():
        return None
    return conn.execute(sa.select(AC.users).where(AC.users.c.id == row.user_id)).first()


def load(conn, key, who):
    """This caller's count, started if it is new. A new account starts from what was already used at this address as
    a visitor, so that signing in adds to the free allowance and does not start it over."""
    row = conn.execute(sa.select(usage).where(usage.c.key == key)).first()
    if row is not None:
        return row
    start = {"rooms": 0, "pictures": 0, "rereads": 0, "empties": 0, "scans": 0}
    if who == "account":
        seen = conn.execute(sa.select(usage).where(usage.c.key == "ip:" + network())).first()
        if seen is not None:
            v = limits("visitor")
            start.update(rooms=min(seen.rooms, v[0]), pictures=min(seen.pictures, v[1]), rereads=seen.rereads, empties=seen.empties, scans=seen.scans)
    conn.execute(usage.insert().values(key=key, said_no=0, updated_at=M.now(), **start))
    return conn.execute(sa.select(usage).where(usage.c.key == key)).first()


def identify(conn):
    """('code' | 'account' | 'visitor' | 'unknown', key, user row or None) for this request."""
    if has_code():
        return "code", "", None
    token = sent_token()
    if not token:
        return "visitor", "ip:" + network(), None
    u = account_of(conn, token)
    return ("account", "u:%d" % u.id, u) if u is not None else ("unknown", "", None)


def words(n, one, many=None):
    return "%d %s" % (n, one if n == 1 else many or one + "s")


def refusal(who, what):
    rooms, pictures = limits(who)
    if who == "visitor":
        more = limits("account")
        if what == "rooms":
            extra = more[0] - rooms
            return "You have used your free %s. %s" % ("room" if rooms == 1 else "rooms", "Sign in for %s, free." % words(extra, "more room") if extra > 0 else "More are coming soon as a paid pack.")
        extra = more[1] - pictures
        return "You have used your free AI %s. %sColors and floors still change for free." % ("picture" if pictures == 1 else "pictures", "Sign in for %s more, free. " % extra if extra > 0 else "")
    if what == "rooms":
        return "You have used your %s. More rooms are coming soon as a paid pack. The rooms you have opened still work." % words(rooms, "free room")
    return "You have used your %s. More are coming soon as a paid pack. Colors, floors and your price still work." % words(pictures, "free AI picture")


def check(kind):
    """None if this request may go ahead, else (message, status). kind is what the request is for:
    segment (outlines), empty (the furniture-free picture), scan (the room's size), picture (an AI picture),
    light (a small step that is not counted), other (only for the access code)."""
    if has_code():
        return None
    if not on() or kind == "other":
        return "Private beta access token required", 401
    try:
        with M.engine().begin() as conn:
            who, key, _ = identify(conn)
            if who == "unknown":      # something was sent that is neither the access code nor a session: say so, as before
                return "Private beta access token required", 401
            if kind == "light":
                return None
            row, (rooms, pictures) = load(conn, key, who), limits(who)
            what = ("rooms" if kind == "segment" and row.rereads <= 0 and row.rooms >= rooms else
                    "pictures" if kind == "picture" and row.pictures >= pictures else
                    "step" if (kind == "empty" and row.empties <= 0) or (kind == "scan" and row.scans <= 0) else "")
            if what:
                conn.execute(usage.update().where(usage.c.key == key).values(said_no=usage.c.said_no + 1, updated_at=M.now()))
                return ("That step goes with a room you open in this visit." if what == "step" else refusal(who, what)), 402
            g.allow = (key, kind)
    except sa.exc.SQLAlchemyError:
        return "Free use is unavailable right now. Try again in a minute.", 503
    return None


def settle(status):
    """After a request: count it, if it was one that is counted and it succeeded."""
    marked = g.pop("allow", None)
    if not marked or status != 200:
        return
    key, kind = marked
    try:
        with M.engine().begin() as conn:
            row = conn.execute(sa.select(usage).where(usage.c.key == key)).first()
            if row is None:
                return
            c = {"updated_at": M.now()}
            if kind == "segment":
                if row.rereads > 0:
                    c["rereads"] = row.rereads - 1                    # the outlines of an AI picture: part of that picture
                else:
                    c.update(rooms=row.rooms + 1, scans=row.scans + 1)      # a room opened
                c["empties"] = row.empties + 1
            elif kind == "empty":
                c["empties"] = max(0, row.empties - 1)
            elif kind == "scan":
                c["scans"] = max(0, row.scans - 1)
            elif kind == "picture":
                c.update(pictures=row.pictures + 1, rereads=row.rereads + 1)
            conn.execute(usage.update().where(usage.c.key == key).values(**c))
    except sa.exc.SQLAlchemyError:
        pass      # the request itself went through; a count that could not be written is not the caller's trouble


@bp.get("/api/account/allowance")
def mine():
    """For the page: is free use on, who the server takes this caller for, and what they have used."""
    out = {"on": on(), "visitor": list(limits("visitor")), "account": list(limits("account"))}
    if has_code():
        return jsonify(who="code", **out)
    if not out["on"]:
        return jsonify(who="none", **out)
    try:
        with M.engine().begin() as conn:
            who, key, _ = identify(conn)
            if who == "unknown":
                return jsonify(who="none", **out)
            row, (rooms, pictures) = conn.execute(sa.select(usage).where(usage.c.key == key)).first(), limits(who)
            return jsonify(who=who, rooms=[min(row.rooms, rooms) if row else 0, rooms], pictures=[min(row.pictures, pictures) if row else 0, pictures], **out)
    except sa.exc.SQLAlchemyError:
        return jsonify(who="none", **out)


@bp.get("/api/match/admin/free")
@M.guarded
def owner_view():
    """For the owner page: how much free use there has been, and how many people have run into a limit."""
    M.admin_ok()
    out = {"on": on(), "visitor": list(limits("visitor")), "account": list(limits("account"))}
    with M.engine().begin() as conn:
        for who, prefix in (("visitors", "ip:"), ("accounts", "u:")):
            rows = conn.execute(sa.select(usage).where(usage.c.key.like(prefix + "%"))).all()
            lim = limits("visitor" if who == "visitors" else "account")
            out[who] = {"count": len(rows), "rooms": sum(r.rooms for r in rows), "pictures": sum(r.pictures for r in rows),
                        "at_room_limit": sum(1 for r in rows if r.rooms >= lim[0]), "at_picture_limit": sum(1 for r in rows if r.pictures >= lim[1]),
                        "stopped": sum(1 for r in rows if r.said_no > 0)}
    return jsonify(out)


def init(app):
    app.register_blueprint(bp)
