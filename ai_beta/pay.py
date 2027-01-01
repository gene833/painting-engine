"""Buying more rooms and AI pictures: a pack (V58) and a monthly plan (V60). In this pass with test money only.

What is free is counted in allow.py. Past that, an account can buy:

  - a pack: so many AI pictures and rooms for one payment. They never expire.
  - the monthly plan: so many AI pictures and rooms each month, for a payment each month until it is cancelled. What is
    not used in a month does not carry over. One plan for an account.

The order they are used in is: the free ones, then the month's, then the pack. Previews, the price and sending to pros
stay free.

  - Every payment is made on Stripe's own pages. This app never sees a card number, and it sends Stripe nothing about
    the person: only what is bought, its price, and a reference of our own to know the payment by. (For a plan Stripe
    asks the buyer for an email address on its page, and keeps it and the card for the monthly payments.)
  - What was bought is added when Stripe itself says the payment is paid. The page's word is never taken for it.
    Stripe is asked when the buyer comes back from the payment page, and again when the account's allowance is read
    while a payment is still open, so someone who paid and closed the tab has what they bought the next time the app
    is open. A payment is counted once, however often it is asked about.
  - Someone who comes back without paying has that payment page closed at Stripe, so it cannot be paid later by
    mistake. If Stripe says it was paid after all, it is counted.
  - Where a plan stands is Stripe's to say: whether it renewed (a new month, the count starts over), whether a payment
    is owed (nothing of the month's can be used until it is paid), whether a cancellation is set (it runs to the end of
    the paid month), whether it has ended. This app asks Stripe when it needs to know: when the month it knows of has
    run out, when the buyer comes back from Stripe's page for managing the plan, and every few minutes when the
    account's allowance is read. Cancelling and changing the card are done on that Stripe page, not here.
  - THIS PASS TAKES TEST MONEY ONLY. The key must be a Stripe test key from a sandbox (sk_test_… or rk_test_…); any
    other key is refused, and a payment or a plan that Stripe reports as live is not counted. Real cards come later.
  - It is on only when the owner has put a test key in STRIPE_KEY and free use is on (FREE_USE, allow.py): buying is
    what follows the free rooms and pictures. Without the key nothing here shows and nothing changes.
  - Deleting the account cancels its plan at Stripe first, so nobody is charged after leaving; if Stripe cannot be
    reached for that, the account is not deleted and the person is told to try again. It deletes what was left of a
    pack and any payment that was not finished. The record of a finished payment and of a plan stays for the books,
    tied to no account: what was bought, the amount, the days, Stripe's references.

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
PORTAL = "https://billing.stripe.com/"     # and its page for managing a plan
PACK = {"cents": 900, "pictures": 15, "rooms": 3}
PLAN = {"cents": 1500, "pictures": 30, "rooms": 6}      # each month
OPEN_HOURS = 25              # Stripe keeps a payment page open for a day; an unfinished one is let go after that
STARTS_AN_HOUR = 8           # payment pages one account can open in an hour
ASK_EVERY = 600              # seconds between askings about a plan when the account's allowance is read
SITES = ("https://huequote.com", "https://www.huequote.com")
LIVE = ("on", "late")        # a plan that has not ended: on, or late (a payment is owed, so nothing of the month's can be used)
OVER = ("canceled", "unpaid", "incomplete_expired")      # Stripe's words for a plan that has ended

purchases = sa.Table(
    "purchases", M.md,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("ref", sa.String(40), nullable=False, unique=True, index=True),      # our own name for it: it is in the address the buyer comes back to
    sa.Column("user_id", sa.Integer, index=True),                                   # (none once the account is deleted)
    sa.Column("stripe_id", sa.String(200), nullable=False),                         # Stripe's name for its payment page
    sa.Column("kind", sa.String(12), nullable=False),                               # pack, or plan (the first payment of a monthly plan)
    sa.Column("cents", sa.Integer, nullable=False),
    sa.Column("pictures", sa.Integer, nullable=False),
    sa.Column("rooms", sa.Integer, nullable=False),
    sa.Column("state", sa.String(8), nullable=False),                               # open, paid, or gone (never finished)
    sa.Column("back", sa.JSON),                                                     # the room that was open when they left to pay: {p: project, r: room}
    sa.Column("created_at", sa.DateTime, nullable=False),
    sa.Column("checked_at", sa.DateTime),
    sa.Column("paid_at", sa.DateTime),
)
plans = sa.Table(
    "plans", M.md,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("user_id", sa.Integer, index=True),                                   # (none once the account is deleted)
    sa.Column("stripe_sub", sa.String(200), nullable=False, unique=True),           # Stripe's name for the plan
    sa.Column("stripe_customer", sa.String(200), nullable=False),                   # and for who pays it: what its page for managing the plan is opened with
    sa.Column("state", sa.String(8), nullable=False),                               # on, late, or ended
    sa.Column("cents", sa.Integer, nullable=False),
    sa.Column("pictures", sa.Integer, nullable=False),                              # each month
    sa.Column("rooms", sa.Integer, nullable=False),
    sa.Column("used_pictures", sa.Integer, nullable=False, default=0),              # this month
    sa.Column("used_rooms", sa.Integer, nullable=False, default=0),
    sa.Column("period_start", sa.DateTime, nullable=False),                         # the month that is paid for, as Stripe has it
    sa.Column("period_end", sa.DateTime, nullable=False),
    sa.Column("ending", sa.Integer, nullable=False, default=0),                     # a cancellation is set: it stops at period_end
    sa.Column("created_at", sa.DateTime, nullable=False),
    sa.Column("checked_at", sa.DateTime),
    sa.Column("ended_at", sa.DateTime),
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
    """For the page, with the allowance: is buying on, and what the pack and the plan are."""
    return {"on": True, "test": True, "pack": dict(PACK), "plan": dict(PLAN)} if on() else {"on": False}


AL.sells = on
AL.also["pay"] = view


# ---------------------------------------------------------------- Stripe
def ask(method, path, data=None, wait=20):
    """One request to Stripe. A refusal carries Stripe's status in .stripe (0: it could not be reached)."""
    try:
        r = http.request(method, STRIPE + path, auth=(key(), ""), data=data, timeout=wait)
        body = r.json()
    except (http.RequestException, ValueError):
        no = Refused("The payment page could not be reached. Try again in a moment.", 502); no.stripe = 0
        raise no
    if r.status_code >= 400 or not isinstance(body, dict):
        err = (body.get("error") if isinstance(body, dict) else None) or {}
        current_app.logger.warning("stripe answered %s %s: %s", r.status_code, str(err.get("code") or err.get("type") or "")[:60], str(err.get("message") or "")[:200])
        no = Refused("The payment page could not be opened. Try again in a moment.", 502); no.stripe = r.status_code
        raise no
    return body


def home():
    """The site the buyer comes back to: the one the request came from when that is ours, else the app's own address."""
    asking = request.headers.get("Origin", "").strip().rstrip("/")
    if asking in SITES or asking.startswith(("http://localhost:", "http://127.0.0.1:")):
        return asking
    return (os.getenv("SITE_URL", "").strip() or SITES[0]).rstrip("/")


def what_is_sold(kind):
    return ("HueQuote monthly plan: %d AI pictures and %d rooms a month" % (PLAN["pictures"], PLAN["rooms"]) if kind == "plan" else
            "HueQuote pack: %d AI pictures and %d rooms" % (PACK["pictures"], PACK["rooms"]))


def when(seconds):
    return datetime.datetime.fromtimestamp(int(seconds), datetime.timezone.utc).replace(tzinfo=None)


def period(s):
    """(start, end) of the month a plan is paid for, as Stripe gives it: on the plan's one item, or (as it used to) on the plan itself."""
    item = (((s.get("items") or {}).get("data")) or [{}])[0] or {}
    a, b = item.get("current_period_start") or s.get("current_period_start"), item.get("current_period_end") or s.get("current_period_end")
    try:
        return (when(a), when(b)) if a and b else None
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def clean_back(j):
    try:
        back = {"p": int(j["back"]["p"]), "r": int(j["back"]["r"])}
        return back if 0 < back["p"] < 2 ** 31 and 0 < back["r"] < 2 ** 31 else None
    except (KeyError, TypeError, ValueError):
        return None


# ---------------------------------------------------------------- the monthly plan
def live(conn, user_id):
    """The account's plan, if it has one that has not ended."""
    return conn.execute(sa.select(plans).where(plans.c.user_id == user_id, plans.c.state.in_(LIVE)).order_by(plans.c.id.desc())).first()


def plan_left(conn, user_id):
    """(rooms, AI pictures) left of this month's. None while a payment is owed, or once the month known here has run out."""
    p = live(conn, user_id)
    if p is None or p.state != "on" or M.now() >= p.period_end:
        return (0, 0)
    return (max(0, p.rooms - p.used_rooms), max(0, p.pictures - p.used_pictures))


def plan_take(conn, user_id, what):
    p = live(conn, user_id)
    if p is not None:
        col = plans.c.used_rooms if what == "rooms" else plans.c.used_pictures
        conn.execute(plans.update().where(plans.c.id == p.id).values({col.name: col + 1}))


def plan_due(conn, user_id):
    """The plan should be asked about before anything is used or refused: its month has run out here (it may have
    renewed), or a payment is owed (it may have been paid). Not more than once a minute."""
    p, t = live(conn, user_id), M.now()
    return (p is not None and on() and (p.state == "late" or t >= p.period_end)
            and (p.checked_at is None or (t - p.checked_at).total_seconds() >= 60))


def plan_renew(user_id):
    with M.engine().begin() as conn:
        p = live(conn, user_id)
    if p is not None and on():
        sync(p)


def plan_view(conn, u):
    """For the page: the account's plan, or None. pictures and rooms are [left this month, each month]."""
    p = live(conn, u.id)
    if p is None:
        return None
    rooms, pictures = plan_left(conn, u.id)
    return {"state": p.state, "pictures": [pictures, p.pictures], "rooms": [rooms, p.rooms], "until": M.stamp(p.period_end), "ending": bool(p.ending)}


def sync(row):
    """Ask Stripe where a plan stands, and keep what it says: a new month (the count starts over), a payment owed, a
    cancellation that is set, or its end."""
    t = M.now()
    try:
        s = ask("GET", "/v1/subscriptions/" + row.stripe_sub, wait=10)
    except Refused as no:
        with M.engine().begin() as conn:
            if getattr(no, "stripe", 0) == 404:      # Stripe no longer has it
                conn.execute(plans.update().where(plans.c.id == row.id, plans.c.state != "ended").values(state="ended", ended_at=t, checked_at=t))
            else:
                conn.execute(plans.update().where(plans.c.id == row.id).values(checked_at=t))
        return
    c, said, span = {"checked_at": t}, s.get("status"), period(s)
    if s.get("id") != row.stripe_sub or s.get("livemode") is not False:
        current_app.logger.warning("a plan Stripe answered for is not the one asked about, or is live: plan %s", row.id)
    elif said in OVER:
        c.update(state="ended", ended_at=t)
    else:
        c.update(state="on" if said in ("active", "trialing") else "late", ending=1 if s.get("cancel_at_period_end") or s.get("cancel_at") else 0)
        if span and span[1] > row.period_end:      # a new month: the count starts over
            c.update(period_start=span[0], period_end=span[1], used_pictures=0, used_rooms=0)
    with M.engine().begin() as conn:
        conn.execute(plans.update().where(plans.c.id == row.id, plans.c.state != "ended").values(**c))


def subscribed(s, row):
    """The plan a paid payment page started, as Stripe has it, checked against what was sold. None if it is not that
    (or cannot be read yet): then nothing is counted."""
    sub, who = s.get("subscription"), s.get("customer")
    if not (isinstance(sub, str) and sub.startswith("sub_") and len(sub) <= 200 and isinstance(who, str) and who.startswith("cus_") and len(who) <= 200):
        return None
    try:
        p = ask("GET", "/v1/subscriptions/" + sub, wait=10)
    except Refused:
        return None
    item = (((p.get("items") or {}).get("data")) or [{}])[0] or {}
    price, span = item.get("price") or {}, period(p)
    every = price.get("recurring") or {}
    good = (p.get("id") == sub and p.get("livemode") is False and p.get("status") in ("active", "trialing") and p.get("customer") == who
            and (p.get("metadata") or {}).get("ref") == row.ref and price.get("unit_amount") == row.cents and price.get("currency") == "usd"
            and every.get("interval") == "month" and every.get("interval_count") in (1, None) and span is not None)
    if not good:
        current_app.logger.warning("a plan Stripe calls started does not match what was sold: purchase %s", row.id)
        return None
    return {"sub": sub, "customer": who, "span": span, "ending": 1 if p.get("cancel_at_period_end") or p.get("cancel_at") else 0}


# ---------------------------------------------------------------- a payment that is still open
def look(row, leaving=False):
    """Ask Stripe about a payment that is still open. Paid: what was bought is added, once (a pack to what the account
    has left, a plan as the account's plan). Its page gone, or the buyer back without paying (leaving): it is closed.
    Answers the state it is in now."""
    try:
        s = ask("GET", "/v1/checkout/sessions/" + row.stripe_id, wait=10)
    except Refused:
        with M.engine().begin() as conn:
            conn.execute(purchases.update().where(purchases.c.id == row.id).values(checked_at=M.now()))
        return "open"
    t = M.now()
    paid = s.get("payment_status") == "paid"
    good = (paid and s.get("id") == row.stripe_id and s.get("livemode") is False and s.get("mode") == ("subscription" if row.kind == "plan" else "payment")
            and s.get("amount_total") == row.cents and s.get("currency") == "usd" and s.get("client_reference_id") == "u%d" % (row.user_id or 0))
    if paid and not good:
        current_app.logger.warning("a payment Stripe calls paid does not match what was sold: purchase %s", row.id)
    plan = subscribed(s, row) if good and row.kind == "plan" else None
    if row.kind == "plan":
        good = plan is not None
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
                if plan is None:
                    AL.add(conn, row.user_id, row.rooms, row.pictures)
                else:
                    conn.execute(plans.insert().values(user_id=row.user_id, stripe_sub=plan["sub"], stripe_customer=plan["customer"], state="on", cents=row.cents, pictures=row.pictures, rooms=row.rooms,
                                                       used_pictures=0, used_rooms=0, period_start=plan["span"][0], period_end=plan["span"][1], ending=plan["ending"], created_at=t, checked_at=t))
            return "paid"
        conn.execute(mine.values(state="gone" if gone else "open", checked_at=t))
    return "gone" if gone else "open"


def catch_up(user_id):
    """Before an account's allowance is read: a payment of theirs that is still open is asked about, so that one paid
    in a tab that was then closed is counted; and their plan, if its month has run out here, a payment is owed, or it
    has not been asked about for a while. Not on every read: the longer a payment has been open, the less often."""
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
    with M.engine().begin() as conn:
        p = live(conn, user_id)
    if p is not None:
        since = (t - p.checked_at).total_seconds() if p.checked_at else ASK_EVERY
        if since >= ASK_EVERY or ((p.state == "late" or t >= p.period_end) and since >= 60):
            sync(p)


AL.before.append(catch_up)
AL.also_mine["plan"] = plan_view
AL.plan_left, AL.plan_take, AL.plan_due, AL.plan_renew = plan_left, plan_take, plan_due, plan_renew


# ---------------------------------------------------------------- the page's requests
@bp.post("/api/account/pay/start")
@AC.guarded
def start():
    """Open Stripe's payment page for the pack or the monthly plan and answer with its address. The page sends the buyer there."""
    j = request.get_json(silent=True) or {}
    if not on():
        raise Refused("Buying more is not open yet.", 503)
    kind = j.get("what")
    if kind not in ("pack", "plan"):
        raise Refused("Choose what to buy")
    back, sold = clean_back(j), PLAN if kind == "plan" else PACK
    with M.engine().begin() as conn:
        u = AC.signed_in(conn)
        recent = conn.scalar(sa.select(sa.func.count()).select_from(purchases).where(purchases.c.user_id == u.id, purchases.c.created_at > M.now() - datetime.timedelta(hours=1)))
        if recent >= STARTS_AN_HOUR:
            raise Refused("Too many tries. Wait a little and try again.", 429)
        waiting = conn.execute(sa.select(purchases).where(purchases.c.user_id == u.id, purchases.c.kind == "plan", purchases.c.state == "open")).all() if kind == "plan" else []
    for row in waiting:      # one plan for an account: a payment page for the plan that is still open is closed first, so two cannot be paid
        if look(row, leaving=True) == "open":
            raise Refused("A payment for the monthly plan is still open. Try again in a few minutes.", 409)
    if kind == "plan":
        with M.engine().begin() as conn:
            if live(conn, u.id) is not None:
                raise Refused("You are already on the monthly plan.", 409)
    ref, site = secrets.token_urlsafe(18), home()
    data = {"mode": "payment", "success_url": site + "/?paid=" + ref, "cancel_url": site + "/?notpaid=" + ref,
            "client_reference_id": "u%d" % u.id, "metadata[ref]": ref,
            "line_items[0][quantity]": "1", "line_items[0][price_data][currency]": "usd", "line_items[0][price_data][unit_amount]": str(sold["cents"]),
            "line_items[0][price_data][product_data][name]": what_is_sold(kind)}
    if kind == "plan":
        data.update({"mode": "subscription", "line_items[0][price_data][recurring][interval]": "month", "subscription_data[metadata][ref]": ref})
    s = ask("POST", "/v1/checkout/sessions", data)
    sid, url = str(s.get("id") or ""), str(s.get("url") or "")
    if s.get("livemode") is not False or not sid.startswith("cs_test_") or len(sid) > 200 or not url.startswith(PAGE):
        current_app.logger.warning("a payment page was not used: live %s, id %s, address %s", s.get("livemode"), sid[:8], url[:40])
        raise Refused("The payment page could not be opened. Try again in a moment.", 502)
    with M.engine().begin() as conn:
        conn.execute(purchases.insert().values(ref=ref, user_id=u.id, stripe_id=sid, kind=kind, cents=sold["cents"], pictures=sold["pictures"], rooms=sold["rooms"],
                                               state="open", back=back, created_at=M.now()))
    return jsonify(url=url), 201


@bp.post("/api/account/pay/done")
@AC.guarded
def done():
    """The buyer is back from the payment page, by the address it sent them to: paid, or not (left). Stripe is asked
    which it was, and what was bought is added if it was paid. Answers the state, what was bought, what the account has
    left of a pack, its plan, and the room that was open when they left."""
    j = request.get_json(silent=True) or {}
    ref = str(j.get("ref") or "")[:40]
    with M.engine().begin() as conn:
        u = AC.signed_in(conn)
        row = conn.execute(sa.select(purchases).where(purchases.c.ref == ref, purchases.c.user_id == u.id)).first() if ref else None
    if row is None:
        raise Refused("That payment was not found", 404)
    state = look(row, leaving=j.get("left") is True) if row.state == "open" and on() else row.state
    with M.engine().begin() as conn:
        pack, plan = AL.left(conn, u.id), plan_view(conn, u)
    return jsonify(state=state, kind=row.kind, bought={"pictures": row.pictures, "rooms": row.rooms}, pack=pack, plan=plan, back=row.back)


@bp.post("/api/account/pay/manage")
@AC.guarded
def manage():
    """Open Stripe's page for managing the plan (cancel it, change the card) and answer with its address."""
    back = clean_back(request.get_json(silent=True) or {})
    if not on():
        raise Refused("Buying more is not open yet.", 503)
    with M.engine().begin() as conn:
        u = AC.signed_in(conn)
        p = live(conn, u.id)
    if p is None:
        raise Refused("You are not on the monthly plan", 404)
    try:
        s = ask("POST", "/v1/billing_portal/sessions", {"customer": p.stripe_customer, "return_url": home() + "/?plan=back" + ("&p=%d&r=%d" % (back["p"], back["r"]) if back else "")}, wait=15)
    except Refused:
        raise Refused("The page for managing your plan could not be opened. Try again in a moment.", 502)
    url = str(s.get("url") or "")
    if s.get("livemode") is not False or not url.startswith(PORTAL):
        current_app.logger.warning("a page for managing a plan was not used: live %s, address %s", s.get("livemode"), url[:40])
        raise Refused("The page for managing your plan could not be opened. Try again in a moment.", 502)
    return jsonify(url=url), 201


@bp.post("/api/account/pay/plan")
@AC.guarded
def my_plan():
    """Where the account's plan stands, asked of Stripe now: for the way back from Stripe's page for managing it."""
    with M.engine().begin() as conn:
        u = AC.signed_in(conn)
        p = live(conn, u.id)
    if p is not None and on():
        sync(p)
    with M.engine().begin() as conn:
        return jsonify(plan=plan_view(conn, u), pack=AL.left(conn, u.id), had=p is not None)


# ---------------------------------------------------------------- for the owner
@bp.get("/api/match/admin/pay")
@M.guarded
def owner_view():
    """For the owner page (V61): what has been sold through the payment pages, as the app knows it. Counts and sums
    only. Renewals after the first month and refunds are not followed here: Stripe's own dashboard is the record."""
    M.admin_ok()
    paid = lambda kind: sa.select(sa.func.count(), sa.func.coalesce(sa.func.sum(purchases.c.cents), 0)).where(purchases.c.kind == kind, purchases.c.state == "paid")
    with M.engine().begin() as conn:
        packs, firsts = conn.execute(paid("pack")).first(), conn.execute(paid("plan")).first()
        unfinished = conn.scalar(sa.select(sa.func.count()).select_from(purchases).where(purchases.c.state != "paid"))
        by = {state: n for state, n in conn.execute(sa.select(plans.c.state, sa.func.count()).group_by(plans.c.state)).all()}
        ending = conn.scalar(sa.select(sa.func.count()).select_from(plans).where(plans.c.state == "on", plans.c.ending == 1))
        left = conn.execute(sa.select(sa.func.coalesce(sa.func.sum(AL.usage.c.pack_rooms), 0), sa.func.coalesce(sa.func.sum(AL.usage.c.pack_pictures), 0))).first()
    return jsonify(state=status(), packs={"sold": packs[0], "cents": int(packs[1])},
                   plans={"started": firsts[0], "cents": int(firsts[1]), "on": by.get("on", 0), "ending": ending, "late": by.get("late", 0), "ended": by.get("ended", 0)},
                   unfinished=unfinished, left={"rooms": int(left[0]), "pictures": int(left[1])})


# ---------------------------------------------------------------- when the account goes
def cancelled(p):
    """Cancel a plan at Stripe now. True once Stripe has it as ended (or no longer has it)."""
    def ended():
        try:
            return ask("GET", "/v1/subscriptions/" + p.stripe_sub, wait=10).get("status") in OVER
        except Refused as no:
            return getattr(no, "stripe", 0) == 404
    if ended():
        return True
    try:
        return ask("DELETE", "/v1/subscriptions/" + p.stripe_sub, wait=10).get("status") == "canceled"
    except Refused as no:
        return getattr(no, "stripe", 0) == 404 or ended()


def account_gone(conn, user_id):
    t = M.now()
    for p in conn.execute(sa.select(plans).where(plans.c.user_id == user_id, plans.c.state.in_(LIVE))).all():
        if not test_key():
            current_app.logger.warning("an account with a plan was deleted while no key was set: plan %s was not cancelled at Stripe", p.id)
        elif not cancelled(p):      # nobody is charged after leaving: if the plan cannot be cancelled now, the account stays
            raise Refused("Your monthly plan could not be cancelled just now, so your account was not deleted. Try again in a minute.", 502)
        conn.execute(plans.update().where(plans.c.id == p.id).values(state="ended", ended_at=t))
    conn.execute(plans.update().where(plans.c.user_id == user_id).values(user_id=None))
    conn.execute(purchases.delete().where(purchases.c.user_id == user_id, purchases.c.state != "paid"))
    conn.execute(purchases.update().where(purchases.c.user_id == user_id).values(user_id=None, back=None))
    AL.drop(conn, user_id)


AC.on_account_gone.append(account_gone)


def init(app):
    app.register_blueprint(bp)
