"""The lead fee (V65): what a listed business pays to see how to reach a homeowner who chose it. Test money only.

Until now a pro the homeowner chose was given their phone and email at once, and the homeowner the pro's. For a
business that joined with its own account (join.py) that now goes like this:

  - Replying to a request stays free. The fee is said on the job page before anyone replies.
  - The first time a homeowner chooses the business it is free: both sides are given how to reach each other, as before.
  - After that, when a homeowner chooses it, it has 48 hours to pay the fee ($30) on Stripe's own payment page. Until it
    has, neither side is given the other's phone or email: the business's job page says what to pay and by when, and
    the homeowner's page says the business has been told.
  - Paid: both are given how to reach each other, and the homeowner is emailed that the business has their details.
  - Not paid in 48 hours: the request is open again, the homeowner is emailed, and can choose another pro. That pro's
    reply is closed for this request and cannot be chosen again.

Who pays nothing, and for whom nothing changes: a pro from Google's list, and a pro the owner added by hand (neither
has an account to be charged); everyone, when the fee is off.

The fee is on when STRIPE_KEY is a sandbox test key (pay.py: a live key is refused), and LEAD_FEE is not set to off.
With it off, a fee that was due is not asked for: the contact shows, as before V65.

As with the pack and the plan (pay.py): no card detail ever reaches this server; nothing of the homeowner is sent to
Stripe (the payment is named "HueQuote lead" and carries our own reference and the number of the reply); a payment
counts only when Stripe itself says it is paid, for the right amount, in test mode, for this reply; and there is no
webhook: Stripe is asked when the business comes back, when its job page is opened, and before a fee is let lapse.
The business's private job link is never sent to Stripe: it comes back to job.html with our reference, and its
browser remembers which job that was.

Nothing runs on a clock here. Fees that have run out are dealt with when somebody next reads a request, a job page
or an account (sweep), which is also the moment anyone could see the difference.
"""
import datetime
import os
import secrets

from flask import Blueprint, current_app, jsonify, request
import sqlalchemy as sa

from . import mail, notices
from . import match as M
from . import pay as P
from . import join as J

bp = Blueprint("leadfee", __name__)
Refused = M.Refused

FEE = 3000                                   # cents: one price for any job
HOURS = 48                                   # to pay it, from the moment the homeowner chooses
GRACE = datetime.timedelta(minutes=30)       # a payment page opened this recently is given time to be paid before the fee lapses
STARTS = 12                                  # payment pages that can be opened for one fee
LATER = 7                                    # days a request stays open, at least, once it is open again
LATE = "You did not pick this job up in %d hours, so the customer can choose another pro." % HOURS

fees = sa.Table(
    "lead_fees", M.md,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("pick_id", sa.Integer, nullable=False, unique=True, index=True),      # the reply the homeowner chose
    sa.Column("job_id", sa.Integer, nullable=False, index=True),
    sa.Column("painter_id", sa.Integer, nullable=False, index=True),
    sa.Column("user_id", sa.Integer),                                               # the business's account (none once it is deleted)
    sa.Column("state", sa.String(8), nullable=False),                               # free (the first one), due, paid, or lapsed (not paid in time)
    sa.Column("cents", sa.Integer, nullable=False),
    sa.Column("chosen_at", sa.DateTime, nullable=False),
    sa.Column("due_by", sa.DateTime),
    sa.Column("ref", sa.String(40), unique=True),                                   # our own name for the payment page that is open: in the address the business comes back to
    sa.Column("stripe_id", sa.String(200)),                                         # Stripe's name for it
    sa.Column("started_at", sa.DateTime),                                           # when that page was opened
    sa.Column("starts", sa.Integer, nullable=False, default=0),
    sa.Column("checked_at", sa.DateTime),
    sa.Column("paid_at", sa.DateTime),
    sa.Column("lapsed_at", sa.DateTime),
)


def on():
    return P.test_key() and os.getenv("LEAD_FEE", "").strip().lower() not in ("off", "0", "no")


def word():
    """For /healthz: one word, and never the key."""
    return "test" if on() else "off"


def terms():
    """For the pages that say the fee before it is owed: what it is, or None with the fee off."""
    return {"cents": FEE, "hours": HOURS, "test": True} if on() else None


def listed(conn, painter_id):
    """The listing of a business that joined with its own account, by its place on the owner's list. None for any other pro."""
    return conn.execute(sa.select(J.listings).where(J.listings.c.painter_id == painter_id)).first() if painter_id else None


def of_picks(conn, ids):
    ids = [i for i in ids if i]
    return {r.pick_id: r for r in conn.execute(sa.select(fees).where(fees.c.pick_id.in_(ids))).all()} if ids else {}


def lapsed(conn, pick_id):
    return conn.execute(sa.select(fees.c.id).where(fees.c.pick_id == pick_id, fees.c.state == "lapsed")).first() is not None


def held(row):
    """Is how to reach each other held back for this reply right now?"""
    return row is not None and row.state == "due" and on()


# ---------------------------------------------------------------- when a homeowner chooses (match.py, inside its own transaction)
def chosen(conn, job, k):
    """The homeowner has just chosen this reply. For a business that joined with its own account: the first is free,
    and any after it is due within 48 hours. Answers what the "chose you" email says of it; None for a pro who pays
    no fee."""
    row = listed(conn, k.painter_id) if on() else None
    if row is None or conn.execute(sa.select(fees.c.id).where(fees.c.pick_id == k.id)).first() is not None:
        return None
    t = M.now()
    first = conn.scalar(sa.select(sa.func.count()).select_from(fees).where(fees.c.painter_id == k.painter_id)) == 0
    conn.execute(fees.insert().values(pick_id=k.id, job_id=job.id, painter_id=k.painter_id, user_id=row.user_id, state="free" if first else "due", cents=0 if first else FEE, chosen_at=t,
                                      due_by=None if first else t + datetime.timedelta(hours=HOURS), starts=0))
    return {"state": "free" if first else "due", "cents": FEE, "hours": HOURS}


# ---------------------------------------------------------------- what each side is shown
def gate(k, job, out):
    """The pro's job page (match.pick_view). Before anyone is chosen, a business that would owe a fee is told what it
    is. Chosen with a fee due: who chose it, and no phone or email. Not paid in time: closed for this pro."""
    with M.engine().connect() as conn:
        row = conn.execute(sa.select(fees).where(fees.c.pick_id == k.id)).first()
        ahead = row is None and out["state"] == "open" and on() and listed(conn, k.painter_id) is not None
        first = ahead and conn.scalar(sa.select(sa.func.count()).select_from(fees).where(fees.c.painter_id == k.painter_id)) == 0
    if row is None:
        if ahead:
            out["fee"] = {"state": "ahead", "cents": FEE, "hours": HOURS, "first": bool(first), "test": True}
    elif row.state == "lapsed":
        out.update(state="closed", why=LATE, job=None, photos=0, customer=None, fee={"state": "lapsed"})
    elif out["state"] == "chosen":
        if held(row):      # the keys an older page expects stay, with nothing in them
            out["customer"] = {"first_name": job.first_name, "town": job.town, "phone": "", "email": ""}
            out["fee"] = {"state": "due", "cents": row.cents, "by": M.stamp(row.due_by), "hours": HOURS, "test": True}
        else:
            out["fee"] = {"state": row.state if row.state in ("free", "paid") else "off", "cents": row.cents, "next": FEE if on() else None}


def status(conn, job, rows, out):
    """The homeowner's request page (match.job_status). A pro who did not pick the job up is marked, and cannot be
    chosen again. While the chosen pro has yet to pick it up, their phone and email are not given."""
    mine = of_picks(conn, [k.id for k in rows])
    for k, p in zip(rows, out["picks"]):
        if mine.get(k.id) is not None and mine[k.id].state == "lapsed":
            p["lapsed"] = True
        elif out["state"] == "open" and k.answer and on() and listed(conn, k.painter_id) is not None and conn.scalar(sa.select(sa.func.count()).select_from(fees).where(fees.c.painter_id == k.painter_id)):
            p["hold"] = HOURS      # chosen, this one has up to 48 hours to pick the job up: the page says so before the homeowner confirms (and nothing about a fee)
    m = out.get("matched")
    row = mine.get(m["pick"]) if m else None
    if held(row):
        m.update(contact="", phone="", email="", waiting={"by": M.stamp(row.due_by), "hours": HOURS})


def in_projects(conn, job, rows, view):
    """The same for a request in My projects (accounts.request_view): its picks are in the order of the rows."""
    mine = of_picks(conn, [k.id for k in rows])
    for k, p in zip(rows, view["picks"]):
        if mine.get(k.id) is not None and mine[k.id].state == "lapsed":
            p["lapsed"] = True
    if M.state_of(job) == "matched" and held(mine.get(job.matched_pick)):
        view["waiting"] = True


# ---------------------------------------------------------------- Stripe
def look(row, leaving=False):
    """Ask Stripe about the payment page that is open for this fee. Paid: the fee is paid, once, and the homeowner is
    told the business has their details. Its page gone, or the business back without paying (leaving): the page is
    forgotten, and another can be opened. Answers paid, gone, or open (also when Stripe could not be asked)."""
    t = M.now()
    try:
        s = P.ask("GET", "/v1/checkout/sessions/" + row.stripe_id, wait=10)
    except Refused:
        with M.engine().begin() as conn:
            conn.execute(fees.update().where(fees.c.id == row.id).values(checked_at=t))
        return "open"
    paid = s.get("payment_status") == "paid"
    good = (paid and s.get("id") == row.stripe_id and s.get("livemode") is False and s.get("mode") == "payment" and s.get("amount_total") == row.cents and s.get("currency") == "usd"
            and s.get("client_reference_id") == "k%d" % row.pick_id and (s.get("metadata") or {}).get("ref") == row.ref)
    if paid and not good:
        current_app.logger.warning("a lead fee Stripe calls paid does not match what was asked: fee %s", row.id)
    gone = not paid and (s.get("status") == "expired" or t - row.started_at > datetime.timedelta(hours=P.OPEN_HOURS))
    if not paid and not gone and leaving and s.get("status") == "open":
        try:
            gone = P.ask("POST", "/v1/checkout/sessions/" + row.stripe_id + "/expire", wait=10).get("status") == "expired"
        except Refused:
            gone = False      # Stripe would not close it (paid this very moment, perhaps): it stays open and is asked about again
    told = []
    with M.engine().begin() as conn:
        mine = fees.update().where(fees.c.id == row.id, fees.c.state == "due", fees.c.stripe_id == row.stripe_id)
        if good:
            if conn.execute(mine.values(state="paid", paid_at=t, checked_at=t)).rowcount:
                told = tell_customer(conn, row, notices.picked_up)
        elif gone:
            conn.execute(mine.values(stripe_id=None, ref=None, started_at=None, checked_at=t))
        else:
            conn.execute(mine.values(checked_at=t))
    mail.send_all(told)
    return "paid" if good else "gone" if gone else "open"


def tell_customer(conn, row, notice):
    """An email to the homeowner of this fee's request, if they gave an address and emails are on."""
    job = conn.execute(sa.select(M.jobs).where(M.jobs.c.id == row.job_id)).first()
    if job is None or not job.email or not mail.ready():
        return []
    p = conn.execute(sa.select(M.painters.c.business).where(M.painters.c.id == row.painter_id)).first()
    one = M.TRADES[M.trade_of(job.trade)][0]
    return [dict(notice(job.first_name, job.token, p.business if p is not None and p.business else "The %s you chose" % one, one), to=job.email)]


def lapse(row):
    """Not paid in time: the fee lapses, and the request is open again for the homeowner, who is told."""
    t, told = M.now(), []
    with M.engine().begin() as conn:
        if not conn.execute(fees.update().where(fees.c.id == row.id, fees.c.state == "due").values(state="lapsed", lapsed_at=t, stripe_id=None, ref=None)).rowcount:
            return
        job = conn.execute(sa.select(M.jobs).where(M.jobs.c.id == row.job_id)).first()
        if job is not None and job.status == "matched" and job.matched_pick == row.pick_id:
            conn.execute(M.jobs.update().where(M.jobs.c.id == job.id).values(status="open", matched_pick=None, matched_at=None, expires_at=max(job.expires_at, t + datetime.timedelta(days=LATER))))
            told = tell_customer(conn, row, notices.not_picked_up)
    mail.send_all(told)


def settle(row):
    """A fee whose 48 hours are over. With a payment page open, Stripe is asked first: paid counts, and a page opened in
    the last half hour is left to be paid. Otherwise the page is closed and the fee lapses."""
    t = M.now()
    if row.stripe_id:
        if row.started_at and t - row.started_at < GRACE:
            return
        if row.checked_at and (t - row.checked_at).total_seconds() < 60:
            return      # asked a moment ago, and Stripe could not say
        if look(row, leaving=True) != "gone":
            return
    lapse(row)


def sweep():
    """Fees whose time is up, a few at a time. Called where a request, a job page or an account is about to be read."""
    if not on():
        return
    with M.engine().connect() as conn:
        rows = conn.execute(sa.select(fees).where(fees.c.state == "due", fees.c.due_by <= M.now()).order_by(fees.c.due_by).limit(5)).all()
    for row in rows:
        settle(row)


def catch_up(token):
    """Before a job page is read: a payment page of its fee that is still open is asked about, so one paid in a tab
    that was then closed is counted. Not on every read: the longer it has been open, the less often."""
    if not on():
        return
    with M.engine().connect() as conn:
        k = conn.execute(sa.select(M.picks.c.id).where(M.picks.c.token == str(token))).first()
        row = conn.execute(sa.select(fees).where(fees.c.pick_id == k.id, fees.c.state == "due", fees.c.stripe_id.isnot(None))).first() if k else None
    if row is None:
        return
    t = M.now()
    age = (t - row.started_at).total_seconds() if row.started_at else 0
    gap = 20 if age < 900 else 300 if age < 7200 else 1800
    if row.checked_at is None or (t - row.checked_at).total_seconds() >= gap:
        look(row)


# ---------------------------------------------------------------- the job page's requests
def mine_of(token):
    with M.engine().connect() as conn:
        k, job = M.load_pick(conn, token)
        return k, job, conn.execute(sa.select(fees).where(fees.c.pick_id == k.id)).first()


def answer(token, **more):
    with M.engine().connect() as conn:
        k, job = M.load_pick(conn, token)
    return jsonify(pick=M.pick_view(k, job), **more)


@bp.post("/api/match/pick/<token>/unlock")
@M.guarded
def unlock(token):
    """Open Stripe's payment page for this job's fee and answer with its address. The job page sends the business there."""
    if not on():
        raise Refused("Paying for a lead is not open.", 503)
    sweep()
    k, job, row = mine_of(token)
    if row is not None and row.state == "lapsed":
        raise Refused(LATE, 409)
    if row is None or row.state != "due":
        raise Refused("There is nothing to pay for this job.", 409)
    if row.stripe_id:      # one payment page at a time: the one that is open is closed first, so a fee cannot be paid twice
        state = look(row, leaving=True)
        if state == "paid":
            return answer(token, paid=True)
        if state == "open":
            raise Refused("A payment page for this job is still open. Try again in a few minutes.", 409)
        k, job, row = mine_of(token)
    if M.now() >= row.due_by:
        settle(row)
        raise Refused(LATE, 409)
    if row.starts >= STARTS:
        raise Refused("Too many tries. Write to hello@huequote.com and we will sort it out.", 429)
    ref, site = secrets.token_urlsafe(18), P.home()
    s = P.ask("POST", "/v1/checkout/sessions", {
        "mode": "payment", "success_url": site + "/job.html?paid=" + ref, "cancel_url": site + "/job.html?notpaid=" + ref, "client_reference_id": "k%d" % k.id, "metadata[ref]": ref,
        "line_items[0][quantity]": "1", "line_items[0][price_data][currency]": "usd", "line_items[0][price_data][unit_amount]": str(row.cents),
        "line_items[0][price_data][product_data][name]": "HueQuote lead"})
    sid, url = str(s.get("id") or ""), str(s.get("url") or "")
    if s.get("livemode") is not False or not sid.startswith("cs_test_") or len(sid) > 200 or not url.startswith(P.PAGE):
        current_app.logger.warning("a payment page for a lead was not used: live %s, id %s, address %s", s.get("livemode"), sid[:8], url[:40])
        raise Refused("The payment page could not be opened. Try again in a moment.", 502)
    with M.engine().begin() as conn:
        kept = conn.execute(fees.update().where(fees.c.id == row.id, fees.c.state == "due", fees.c.stripe_id.is_(None))
                            .values(ref=ref, stripe_id=sid, started_at=M.now(), starts=fees.c.starts + 1, checked_at=None)).rowcount
    if not kept:      # another tab opened one this very moment: this one is closed and theirs stands
        try:
            P.ask("POST", "/v1/checkout/sessions/" + sid + "/expire", wait=10)
        except Refused:
            pass
        raise Refused("A payment page for this job is still open. Try again in a few minutes.", 409)
    return jsonify(url=url, ref=ref), 201


@bp.post("/api/match/pick/<token>/unlocked")
@M.guarded
def unlocked(token):
    """The business is back from the payment page, by the address it sent them to: paid, or not (left). Stripe is asked
    which it was. Answers the job page as it is now, and where the fee stands."""
    j = request.get_json(silent=True) or {}
    ref = str(j.get("ref") or "")[:40]
    k, job, row = mine_of(token)
    if row is None:
        raise Refused("That payment was not found", 404)
    if row.state == "due" and row.stripe_id and on():
        look(row, leaving=j.get("left") is True and bool(ref) and ref == row.ref)      # only the page they came back from is closed by leaving it
        sweep()
    k, job, row = mine_of(token)
    return answer(token, fee=row.state)


# ---------------------------------------------------------------- when the account goes
def account_gone(conn, user_id):
    """The business deleted its account. What it paid stays on record, without the account. A fee that was due has its
    time cut to now, so it lapses at the next read and the homeowner is not left waiting two days for nobody."""
    conn.execute(fees.update().where(fees.c.user_id == user_id, fees.c.state == "due").values(due_by=M.now()))
    conn.execute(fees.update().where(fees.c.user_id == user_id).values(user_id=None))


J.AC.on_account_gone.append(account_gone)
M.fees = __import__("sys").modules[__name__]


def init(app):
    app.register_blueprint(bp)
