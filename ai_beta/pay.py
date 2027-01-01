"""Buying more rooms and AI pictures (V58): one pack, and in this pass with test money only.

What is free is counted in allow.py. Past that, an account can buy a pack: so many AI pictures and rooms for one
payment. They are used after the free ones and they never expire. Previews, the price and sending to pros stay free.

  - The payment is made on Stripe's own page. This app never sees a card number, and it sends Stripe nothing about
    the person: only what is bought, its price, and a reference of our own to know the payment by.
  - What was bought is added when Stripe itself says the payment is paid. The page's word is never taken for it.
    Stripe is asked when the buyer comes back from the payment page, and again when the account's allowance is read
    while a payment is still open, so someone who paid and closed the tab has what they bought the next time the app
    is open. A payment is counted once, however often it is asked about.
  - Someone who comes back without paying has that payment page closed at Stripe, so it cannot be paid later by
    mistake. If Stripe says it was paid after all, it is counted.
  - THIS PASS TAKES TEST MONEY ONLY. The key must be a Stripe test key from a sandbox (sk_test_… or rk_test_…); any
    other key is refused, and a payment that Stripe reports as live is not counted. Real cards come with a later pass.
  - It is on only when the owner has put a test key in STRIPE_KEY and free use is on (FREE_USE, allow.py): buying is
    what follows the free rooms and pictures. Without the key nothing here shows and nothing changes.
  - Deleting the account deletes what was left of a pack and any payment that was not finished. The record of a
    finished payment stays for the books, tied to no account: what was bought, the amount, the day, Stripe's reference.

Nothing here touches the photo, color, floor, furniture, price or matching parts.
"""
import datetime, os, secrets

from flask import Blueprint, current_app, jsonify, request
import requests as http
import sqlalchemy as sa

from . import accounts as AC
from . import allow as AL
from . import match as M

bp = Blueprint("pay", __name__)
Refused = M.Refused

STRIPE = "https://api.stripe.com"
PAGE = "https://checkout.stripe.com/"      # where Stripe's payment page lives: the buyer is sent nowhere else
PACK = {"cents": 900, "pictures": 15, "rooms": 3}
OPEN_HOURS = 25              # Stripe keeps a payment page open for a day; an unfinished one is let go after that
STARTS_AN_HOUR = 8           # payment pages one account can open in an hour
SITES = ("https://huequote.com", "https://www.huequote.com")

purchases = sa.Table(
    "purchases", M.md,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("ref", sa.String(40), nullable=False, unique=True, index=True),      # our own name for it: it is in the address the buyer comes back to
    sa.Column("user_id", sa.Integer, index=True),                                   # (none once the account is deleted)
    sa.Column("stripe_id", sa.String(200), nullable=False),                         # Stripe's name for its payment page
    sa.Column("kind", sa.String(12), nullable=False),
    sa.Column("cents", sa.Integer, nullable=False),
    sa.Column("pictures", sa.Integer, nullable=False),
    sa.Column("rooms", sa.Integer, nullable=False),
    sa.Column("state", sa.String(8), nullable=False),                               # open, paid, or gone (never finished)
    sa.Column("back", sa.JSON),                                                     # the room that was open when they left to pay: {p: project, r: room}
    sa.Column("created_at", sa.DateTime, nullable=False),
    sa.Column("checked_at", sa.DateTime),
    sa.Column("paid_at", sa.DateTime),
)


# ---------------------------------------------------------------- what is switched on
def key():
    return os.getenv("STRIPE_KEY", "").strip()


def test_key():
    k = key()
    return len(k) >= 20 and k.startswith(("sk_test_", "rk_test_"))


def on():
    return test_key() and AL.on()


def status():
    """For /healthz: one word on where buying stands, and never the key."""
    if not key():
        return "off"
    if not test_key():
        return "not a test key"      # refused in this pass: test money only
    return "test" if AL.on() else "waiting for free use"


def view():
    """For the page, with the allowance: is buying on, and what the pack is."""
    return {"on": True, "test": True, "pack": dict(PACK)} if on() else {"on": False}


AL.sells = on
AL.also["pay"] = view


# ---------------------------------------------------------------- Stripe
def ask(method, path, data=None, wait=20):
    try:
        r = http.request(method, STRIPE + path, auth=(key(), ""), data=data, timeout=wait)
        body = r.json()
    except (http.RequestException, ValueError):
        raise Refused("The payment page could not be reached. Try again in a moment.", 502)
    if r.status_code >= 400 or not isinstance(body, dict):
        err = body.get("error") if isinstance(body, dict) else None
        current_app.logger.warning("stripe answered %s %s", r.status_code, str((err or {}).get("code") or (err or {}).get("type") or "")[:60])
        raise Refused("The payment page could not be opened. Try again in a moment.", 502)
    return body


def home():
    """The site the buyer comes back to: the one the request came from when that is ours, else the app's own address."""
    asking = request.headers.get("Origin", "").strip().rstrip("/")
    if asking in SITES or asking.startswith(("http://localhost:", "http://127.0.0.1:")):
        return asking
    return (os.getenv("SITE_URL", "").strip() or SITES[0]).rstrip("/")


def what_is_sold():
    return "HueQuote pack: %d AI pictures and %d rooms" % (PACK["pictures"], PACK["rooms"])


def look(row, leaving=False):
    """Ask Stripe about a payment that is still open. Paid: what was bought is added, once. Its page gone, or the
    buyer back without paying (leaving): it is closed. Answers the state it is in now."""
    try:
        s = ask("GET", "/v1/checkout/sessions/" + row.stripe_id, wait=10)
    except Refused:
        with M.engine().begin() as conn:
            conn.execute(purchases.update().where(purchases.c.id == row.id).values(checked_at=M.now()))
        return "open"
    t = M.now()
    paid = s.get("payment_status") == "paid"
    good = (paid and s.get("id") == row.stripe_id and s.get("livemode") is False and s.get("mode") == "payment" and s.get("amount_total") == row.cents
            and s.get("currency") == "usd" and s.get("client_reference_id") == "u%d" % (row.user_id or 0))
    if paid and not good:
        current_app.logger.warning("a payment Stripe calls paid does not match what was sold: purchase %s", row.id)
    gone = not paid and (s.get("status") == "expired" or t - row.created_at > datetime.timedelta(hours=OPEN_HOURS))
    if not paid and not gone and leaving and s.get("status") == "open":
        try:
            gone = ask("POST", "/v1/checkout/sessions/" + row.stripe_id + "/expire", wait=10).get("status") == "expired"
        except Refused:
            gone = False      # Stripe would not close it (paid this very moment, perhaps): it stays open and is asked about again
    with M.engine().begin() as conn:
        mine = purchases.update().where(purchases.c.id == row.id, purchases.c.state == "open")
        if good:
            if conn.execute(mine.values(state="paid", paid_at=t, checked_at=t)).rowcount:
                AL.add(conn, row.user_id, row.rooms, row.pictures)
            return "paid"
        conn.execute(mine.values(state="gone" if gone else "open", checked_at=t))
    return "gone" if gone else "open"


def catch_up(user_id):
    """Before an account's allowance is read: a payment of theirs that is still open is asked about, so that one paid
    in a tab that was then closed is counted. Not on every read: the longer it has been open, the less often."""
    if not on():
        return
    t = M.now()
    with M.engine().begin() as conn:
        rows = conn.execute(sa.select(purchases).where(purchases.c.user_id == user_id, purchases.c.state == "open").order_by(purchases.c.id.desc()).limit(3)).all()
    for row in rows:
        age = (t - row.created_at).total_seconds()
        gap = 60 if age < 900 else 600 if age < 7200 else 3600
        if row.checked_at is None or (t - row.checked_at).total_seconds() >= gap:
            look(row)


AL.before.append(catch_up)


# ---------------------------------------------------------------- the page's two requests
@bp.post("/api/account/pay/start")
@AC.guarded
def start():
    """Open Stripe's payment page for the pack and answer with its address. The page sends the buyer there."""
    j = request.get_json(silent=True) or {}
    if not on():
        raise Refused("Buying more is not open yet.", 503)
    if j.get("what") != "pack":
        raise Refused("Choose what to buy")
    try:
        back = {"p": int(j["back"]["p"]), "r": int(j["back"]["r"])}
        if not (0 < back["p"] < 2 ** 31 and 0 < back["r"] < 2 ** 31):
            back = None
    except (KeyError, TypeError, ValueError):
        back = None
    with M.engine().begin() as conn:
        u = AC.signed_in(conn)
        recent = conn.scalar(sa.select(sa.func.count()).select_from(purchases).where(purchases.c.user_id == u.id, purchases.c.created_at > M.now() - datetime.timedelta(hours=1)))
        if recent >= STARTS_AN_HOUR:
            raise Refused("Too many tries. Wait a little and try again.", 429)
    ref, site = secrets.token_urlsafe(18), home()
    s = ask("POST", "/v1/checkout/sessions", {
        "mode": "payment", "success_url": site + "/?paid=" + ref, "cancel_url": site + "/?notpaid=" + ref,
        "client_reference_id": "u%d" % u.id, "metadata[ref]": ref,
        "line_items[0][quantity]": "1", "line_items[0][price_data][currency]": "usd", "line_items[0][price_data][unit_amount]": str(PACK["cents"]),
        "line_items[0][price_data][product_data][name]": what_is_sold()})
    sid, url = str(s.get("id") or ""), str(s.get("url") or "")
    if s.get("livemode") is not False or not sid.startswith("cs_test_") or len(sid) > 200 or not url.startswith(PAGE):
        current_app.logger.warning("a payment page was not used: live %s, id %s, address %s", s.get("livemode"), sid[:8], url[:40])
        raise Refused("The payment page could not be opened. Try again in a moment.", 502)
    with M.engine().begin() as conn:
        conn.execute(purchases.insert().values(ref=ref, user_id=u.id, stripe_id=sid, kind="pack", cents=PACK["cents"], pictures=PACK["pictures"], rooms=PACK["rooms"],
                                               state="open", back=back, created_at=M.now()))
    return jsonify(url=url), 201


@bp.post("/api/account/pay/done")
@AC.guarded
def done():
    """The buyer is back from the payment page, by the address it sent them to: paid, or not (left). Stripe is asked
    which it was, and what was bought is added if it was paid. Answers the state, what the account has left of what it
    bought, and the room that was open when they left."""
    j = request.get_json(silent=True) or {}
    ref = str(j.get("ref") or "")[:40]
    with M.engine().begin() as conn:
        u = AC.signed_in(conn)
        row = conn.execute(sa.select(purchases).where(purchases.c.ref == ref, purchases.c.user_id == u.id)).first() if ref else None
    if row is None:
        raise Refused("That payment was not found", 404)
    state = look(row, leaving=j.get("left") is True) if row.state == "open" and on() else row.state
    with M.engine().begin() as conn:
        pack = AL.left(conn, u.id)
    return jsonify(state=state, bought={"pictures": row.pictures, "rooms": row.rooms}, pack=pack, back=row.back)


# ---------------------------------------------------------------- when the account goes
def account_gone(conn, user_id):
    conn.execute(purchases.delete().where(purchases.c.user_id == user_id, purchases.c.state != "paid"))
    conn.execute(purchases.update().where(purchases.c.user_id == user_id).values(user_id=None, back=None))
    AL.drop(conn, user_id)


AC.on_account_gone.append(account_gone)


def init(app):
    app.register_blueprint(bp)
