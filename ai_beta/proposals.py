"""A business account's proposals to its own customers (V55).

A pro prices a room, or the rooms of a project, with their own rates (pro.js) and sends the customer a link: the
business's name, logo and phone, each room's before and after, the scope of the work and the price. This module keeps
what the business is called (a short profile and a logo), each proposal, and the link's page of facts.

  - A proposal is a copy, made when it is sent: the profile and logo as they were, each room's name, scope and price
    as the page worked them out, and each room's two pictures, taken here from what the account keeps of that room
    (the parts "look" and "before", as a request to pros takes them). Changing the rooms, the rates or the profile
    afterwards changes nothing that was sent. Sending again makes a new proposal with a new link.
  - The link is a long random token. Whoever has it can read the proposal; nothing else. The customer's name is the
    only thing of the customer's that is kept: no phone, email or address.
  - When "total only" was chosen, no line's amount is sent to whoever opens the link, only the total.
  - The business sees when the link was first opened and how often. Its own looks are not counted.
  - A proposal can be withdrawn: the link then says so, and its pictures are deleted. Deleting the account deletes
    its proposals. Deleting a project leaves a proposal already sent standing, tied to no project.

Nothing here touches the photo, color, floor, furniture, price or matching parts, and no email or text is sent from
here: the business passes the link on itself.
"""
import base64, binascii, datetime, io, re, secrets

from flask import Blueprint, Response, jsonify, request
from PIL import Image
import sqlalchemy as sa

from . import accounts as AC
from . import match as M

bp = Blueprint("proposals", __name__)
Refused = M.Refused

MAX_A_DAY = 30               # proposals one account can send in a day
MAX_KEPT = 400               # and have standing at once
MAX_SCOPE = 30               # lines of scope for one room
MAX_LINES = 60               # lines of price for one room
MAX_AMOUNT = 10_000_000
DAYS = (7, 14, 30, 60, 90)   # how long a price can be said to be good for
SHOWS = ("lines", "total")

proposals = sa.Table(
    "proposals", M.md,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("token", sa.String(64), nullable=False, unique=True, index=True),
    sa.Column("user_id", sa.Integer, nullable=False, index=True),
    sa.Column("project_id", sa.Integer, index=True),
    sa.Column("customer", sa.String(60), nullable=False),
    sa.Column("business", sa.JSON, nullable=False),          # the profile as it was when this was sent
    sa.Column("logo", sa.LargeBinary),
    sa.Column("body", sa.JSON, nullable=False),              # rooms (name, scope, lines, total), show, note, extras
    sa.Column("total", sa.Integer, nullable=False),
    sa.Column("created_at", sa.DateTime, nullable=False),
    sa.Column("good_until", sa.DateTime, nullable=False),
    sa.Column("withdrawn_at", sa.DateTime),
    sa.Column("opened_at", sa.DateTime),
    sa.Column("last_open", sa.DateTime),
    sa.Column("opens", sa.Integer, nullable=False, default=0),
    sa.Column("outcome", sa.JSON),                           # V56: how it ended, as the business marked it: {"is": "won" or "lost", "at": when}
)
proposal_photos = sa.Table(
    "proposal_photos", M.md,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("proposal_id", sa.Integer, nullable=False, index=True),
    sa.Column("n", sa.Integer, nullable=False),
    sa.Column("painted", sa.LargeBinary, nullable=False),
    sa.Column("before", sa.LargeBinary),
)
logos = sa.Table(
    "logos", M.md,
    sa.Column("user_id", sa.Integer, primary_key=True),
    sa.Column("data", sa.LargeBinary, nullable=False),
)


# ---------------------------------------------------------------- the business's profile and logo
def clean_business(value):
    """What the business is called on its proposals, as the page sent it. None clears it."""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise Refused("Those business details could not be read")
    show, days = value.get("show", "lines"), value.get("days", 30)
    if show not in SHOWS or isinstance(days, bool) or days not in DAYS:
        raise Refused("Those business details could not be read")
    return {"name": M.text(value.get("name"), 60, "The business name"), "phone": M.clean_phone(value.get("phone")), "email": M.clean_email(value.get("email")),
            "reg": M.text(value.get("reg"), 40, "The registration number"), "show": show, "days": days}


AC.clean_business = clean_business      # POST /api/account/me keeps it with the account (accounts.py)


def clean_logo(src):
    """A logo the page sent as a picture. Re-saved here, small, so only image data is ever stored: a PNG, which keeps a
    see-through background, or a JPEG when that would be too heavy."""
    if not isinstance(src, str) or not re.match(r"data:image/(png|jpeg|webp);base64,", src):
        raise Refused("That picture could not be read. Use a PNG or JPEG.")
    try:
        raw = base64.b64decode(src.split(",", 1)[1], validate=True)
        if len(raw) > 3_000_000:
            raise Refused("That picture is too large. Use one under 3 MB.")
        with Image.open(io.BytesIO(raw)) as im:
            im = im.convert("RGBA")
            im.thumbnail((480, 480))
            out = io.BytesIO()
            im.save(out, "PNG", optimize=True)
            if out.tell() > 300_000:
                flat = Image.new("RGB", im.size, "white")
                flat.paste(im, mask=im.getchannel("A"))
                out = io.BytesIO()
                flat.save(out, "JPEG", quality=86)
            return out.getvalue()
    except (ValueError, binascii.Error, OSError, Image.DecompressionBombWarning, Image.DecompressionBombError):
        raise Refused("That picture could not be read. Use a PNG or JPEG.")


def picture(data):
    data = bytes(data)
    return Response(data, mimetype="image/png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg", headers={"Cache-Control": "private, max-age=600"})


@bp.route("/api/account/logo", methods=["GET", "POST"])
@AC.guarded
def my_logo():
    """The business's logo: read it, set it, or take it away (img: null)."""
    with M.engine().begin() as conn:
        u = AC.signed_in(conn)
        if request.method == "GET":
            row = conn.execute(sa.select(logos.c.data).where(logos.c.user_id == u.id)).first()
            if row is None:
                raise Refused("No logo yet", 404)
            return picture(row.data)
        j = request.get_json(silent=True) or {}
        conn.execute(logos.delete().where(logos.c.user_id == u.id))
        if j.get("img") is not None:
            conn.execute(logos.insert().values(user_id=u.id, data=clean_logo(j.get("img"))))
        return jsonify(logo=j.get("img") is not None)


# ---------------------------------------------------------------- a proposal, as it is kept and as it is shown
def good(p):
    return M.now() <= p.good_until


def state_of(p):
    return "withdrawn" if p.withdrawn_at else "sent"


def mine_view(p):
    """A proposal as its own business sees it in the list: who it is for, what it came to, and whether it was opened."""
    return {"token": p.token, "project": p.project_id, "customer": p.customer, "total": p.total, "rooms": [r["name"] for r in p.body["rooms"]], "state": state_of(p),
            "made": M.stamp(p.created_at), "good_until": M.stamp(p.good_until), "good": good(p), "opened": M.stamp(p.opened_at) if p.opened_at else None,
            "last_open": M.stamp(p.last_open) if p.last_open else None, "opens": p.opens or 0,
            "outcome": (p.outcome or {}).get("is"), "decided": (p.outcome or {}).get("at")}


def list_proposals(conn, u):
    """The account's proposals, newest first. One that was withdrawn is listed for a while, so it can be seen to be gone."""
    rows = conn.execute(sa.select(proposals).where(proposals.c.user_id == u.id).order_by(proposals.c.id.desc()).limit(80)).all()
    return [mine_view(p) for p in rows]


def has_logo(conn, u):
    return conn.execute(sa.select(logos.c.user_id).where(logos.c.user_id == u.id)).first() is not None


AC.also["proposals"] = list_proposals      # sent with the account's projects, on sign-in and on /me
AC.also["logo"] = has_logo


def public_view(p):
    """A proposal as whoever opens its link sees it. With "total only", no line's amount leaves the server."""
    b, body = p.business, p.body
    if p.withdrawn_at:
        return {"state": "withdrawn", "business": {"name": b["name"], "phone": b.get("phone", ""), "email": b.get("email", "")}}
    lines = body["show"] == "lines"
    return {"state": "sent", "business": {"name": b["name"], "phone": b.get("phone", ""), "email": b.get("email", ""), "reg": b.get("reg", ""), "logo": p.logo is not None},
            "customer": p.customer, "made": M.stamp(p.created_at), "good_until": M.stamp(p.good_until), "good": good(p), "show": body["show"], "note": body.get("note", ""),
            "rooms": [dict({"name": r["name"], "scope": r["scope"], "before": r["before"]}, **({"lines": r["lines"], "total": r["total"]} if lines else {})) for r in body["rooms"]],
            "extras": body.get("extras", []) if lines else [],
            "total": p.total}


def load(conn, token):
    tok = str(token) if re.fullmatch(r"[A-Za-z0-9_\-]{20,64}", str(token or "")) else ""
    p = conn.execute(sa.select(proposals).where(proposals.c.token == tok)).first()
    if p is None:
        raise Refused("That link is not valid", 404)
    return p


def whole(value, name, least=0):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or not least <= value <= MAX_AMOUNT:
        raise Refused("%s is a number of dollars%s" % (name, ", zero or more" if least == 0 else ""))
    return int(round(value))


def clean_lines(lines):
    """Price lines as the page worked them out: what each is for, how much of it, and what it comes to. A line can take
    away (a discount), so its amount may be below zero; a total may not."""
    if not isinstance(lines, list) or len(lines) > MAX_LINES or not all(isinstance(x, dict) for x in lines):
        raise Refused("The price lines could not be read")
    return [{"label": M.text(x.get("label"), 80, "A price line", required=True), "sub": M.text(x.get("sub"), 80, "A price line"), "amount": whole(x.get("amount"), "A price line", -MAX_AMOUNT)} for x in lines]


def clean_room(a):
    """One room of a proposal as the page worked it out: what will be done, in short lines, and what it comes to."""
    scope = a.get("scope")
    if not isinstance(scope, list) or not 1 <= len(scope) <= MAX_SCOPE:
        raise Refused("Each room needs its scope of work, up to %d lines" % MAX_SCOPE)
    scope = [M.text(s, 160, "A line of the scope") for s in scope]
    scope = [s for s in scope if s]
    if not scope:
        raise Refused("Each room needs its scope of work, up to %d lines" % MAX_SCOPE)
    return {"scope": scope, "lines": clean_lines(a.get("lines")), "total": whole(a.get("total"), "A room’s price")}


@bp.post("/api/account/projects/<int:pid>/proposal")
@AC.guarded
def send(pid):
    """Make a proposal from rooms of one project. The page sends who it is for and, for each room, its id, its scope
    and its price. The room names and the pictures are the server's own, from what the account keeps."""
    j = request.get_json(silent=True) or {}
    asked = j.get("rooms")
    if not (isinstance(asked, list) and 1 <= len(asked) <= AC.MAX_ROOMS and all(isinstance(a, dict) and isinstance(a.get("id"), int) and not isinstance(a.get("id"), bool) for a in asked)
            and len({a["id"] for a in asked}) == len(asked)):
        raise Refused("Choose the rooms to send, one to %d of them" % AC.MAX_ROOMS)
    customer = M.text(j.get("customer"), 60, "The customer’s name", required=True)
    show, days = j.get("show"), j.get("days")
    if show not in SHOWS or isinstance(days, bool) or days not in DAYS:
        raise Refused("Say whether the customer sees each line or only the total, and how long the price is good for")
    note = M.text(j.get("note"), 600, "The note")
    total = whole(j.get("total"), "The price")
    extras = clean_lines(j.get("extras", []))[:10]      # lines for the whole job, after the rooms: up to the smallest job, a discount
    with M.engine().begin() as conn:
        u = AC.signed_in(conn)
        if u.kind != "pro":
            raise Refused("Proposals are for a business account", 403)
        b = u.business if isinstance(u.business, dict) else {}
        if not b.get("name"):
            raise Refused("Add your business name first: it goes at the top of the proposal", 409)
        if not (b.get("phone") or b.get("email")):
            raise Refused("Add a phone number or an email first, so the customer can reach you", 409)
        p = AC.own_project(conn, u, pid)
        t = M.now()
        today = conn.execute(sa.select(sa.func.count()).select_from(proposals).where(proposals.c.user_id == u.id, proposals.c.created_at > t - datetime.timedelta(days=1))).scalar()
        standing = conn.execute(sa.select(sa.func.count()).select_from(proposals).where(proposals.c.user_id == u.id, proposals.c.withdrawn_at.is_(None))).scalar()
        if today >= MAX_A_DAY or standing >= MAX_KEPT:
            raise Refused("That is the most proposals for now. Withdraw ones you no longer need, or try again tomorrow.", 429)
        names = {r.id: r.name for r in conn.execute(sa.select(AC.rooms.c.id, AC.rooms.c.name).where(AC.rooms.c.project_id == pid))}
        its_rooms, images = [], []
        for a in asked:
            if a["id"] not in names:
                raise Refused("One of those rooms is no longer in this project. Go back and try again.", 409)
            room = clean_room(a)
            painted = AC.sent_picture(conn, a["id"], "look")
            if painted is None:
                raise Refused("“%s” was saved before pictures were kept for sending. Open it once, then send again." % names[a["id"]], 409)
            before = AC.sent_picture(conn, a["id"], "before")
            images.append((painted, before))
            its_rooms.append(dict(room, name=names[a["id"]], before=before is not None))
        logo = conn.execute(sa.select(logos.c.data).where(logos.c.user_id == u.id)).first()
        token = secrets.token_urlsafe(24)
        pk = conn.execute(proposals.insert().values(
            token=token, user_id=u.id, project_id=p.id, customer=customer, business={k: b.get(k, "") for k in ("name", "phone", "email", "reg")}, logo=bytes(logo.data) if logo else None,
            body={"rooms": its_rooms, "show": show, "note": note, "extras": extras}, total=total, created_at=t, good_until=t + datetime.timedelta(days=days), opens=0)).inserted_primary_key[0]
        for n, (painted, before) in enumerate(images):
            conn.execute(proposal_photos.insert().values(proposal_id=pk, n=n, painted=painted, before=before))
        made = conn.execute(sa.select(proposals).where(proposals.c.id == pk)).first()
        return jsonify(proposal=mine_view(made)), 201


@bp.post("/api/account/proposals/<token>/withdraw")
@AC.guarded
def withdraw(token):
    """Take a proposal back: its link says so from now on, and its pictures are deleted."""
    with M.engine().begin() as conn:
        u = AC.signed_in(conn)
        p = load(conn, token)
        if p.user_id != u.id:
            raise Refused("That link is not valid", 404)
        if not p.withdrawn_at:
            conn.execute(proposals.update().where(proposals.c.id == p.id).values(withdrawn_at=M.now(), logo=None))
            conn.execute(proposal_photos.delete().where(proposal_photos.c.proposal_id == p.id))
        return jsonify(proposal=mine_view(load(conn, token)))


@bp.post("/api/account/proposals/<token>/outcome")
@AC.guarded
def outcome(token):
    """How a proposal ended, as its business marks it: won, lost, or not marked (to take a mark back). It is the
    business's own note: the customer's page does not change, and the customer is told nothing."""
    with M.engine().begin() as conn:
        u = AC.signed_in(conn)
        p = load(conn, token)
        if p.user_id != u.id:
            raise Refused("That link is not valid", 404)
        how = (request.get_json(silent=True) or {}).get("outcome")
        if how not in ("won", "lost", None):
            raise Refused("A proposal is marked won or lost")
        if p.withdrawn_at:
            raise Refused("A proposal that was withdrawn cannot be marked", 409)
        was = p.outcome or {}
        if how != was.get("is"):
            conn.execute(proposals.update().where(proposals.c.id == p.id).values(outcome={"is": how, "at": M.stamp(M.now())} if how else None))
        return jsonify(proposal=mine_view(load(conn, token)))


def viewer(conn):
    """The account this request is signed in to, if any, without refusing anyone: a proposal is read by its link."""
    token = request.headers.get("X-Account", "").strip()
    if not token or len(token) > 200:
        return None
    row = conn.execute(sa.select(AC.sessions.c.user_id, AC.sessions.c.expires_at).where(AC.sessions.c.token_hash == AC.sha(token))).first()
    return row.user_id if row and row.expires_at >= M.now() else None


@bp.get("/api/proposal/<token>")
@AC.guarded
def read(token):
    """The proposal, for whoever holds its link. Each reading is counted for the business, except its own."""
    with M.engine().begin() as conn:
        p = load(conn, token)
        if not p.withdrawn_at and viewer(conn) != p.user_id:
            t = M.now()
            conn.execute(proposals.update().where(proposals.c.id == p.id).values(opened_at=p.opened_at or t, last_open=t, opens=(p.opens or 0) + 1))
        return jsonify(public_view(p))


@bp.get("/api/proposal/<token>/photo/<int:n>/<kind>")
@AC.guarded
def photo(token, n, kind):
    if kind not in ("painted", "before"):
        raise Refused("No such photo", 404)
    with M.engine().connect() as conn:
        p = load(conn, token)
        if p.withdrawn_at:
            raise Refused("This proposal was withdrawn", 410)
        row = conn.execute(sa.select(proposal_photos.c.painted, proposal_photos.c.before).where(proposal_photos.c.proposal_id == p.id, proposal_photos.c.n == n)).first()
    data = row and (row.painted if kind == "painted" else row.before)
    if not data:
        raise Refused("No such photo", 404)
    return Response(bytes(data), mimetype="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


@bp.get("/api/proposal/<token>/logo")
@AC.guarded
def logo(token):
    with M.engine().connect() as conn:
        p = load(conn, token)
    if p.withdrawn_at or p.logo is None:
        raise Refused("No logo", 404)
    return picture(p.logo)


# ---------------------------------------------------------------- when a project or the account goes
def project_gone(conn, pid):
    conn.execute(proposals.update().where(proposals.c.project_id == pid).values(project_id=None))      # a proposal already sent stands on its own


def account_gone(conn, user_id):
    mine = sa.select(proposals.c.id).where(proposals.c.user_id == user_id)
    conn.execute(proposal_photos.delete().where(proposal_photos.c.proposal_id.in_(mine)))
    conn.execute(proposals.delete().where(proposals.c.user_id == user_id))
    conn.execute(logos.delete().where(logos.c.user_id == user_id))


AC.on_project_gone.append(project_gone)
AC.on_account_gone.append(account_gone)


def init(app):
    app.register_blueprint(bp)
