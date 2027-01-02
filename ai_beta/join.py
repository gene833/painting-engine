"""Pros join (V62): a business account asks to be listed for leads, and the owner approves it.

Until now only the owner could put a pro on the list homeowners pick from (the owner page, match.py). Now a business
account can ask to be on it:

  - It gives its trade, the zip codes it covers (and the towns, which homeowners see), a registration number, whether it
    is insured (its own word for it), and how to reach it. The owner is told by email and sees the ask on the owner
    page, with Approve and Decline. The registration number is the owner's to check. Nothing is charged for joining.
  - What a business says about its insurance is for the owner. Homeowners are shown "Insurance on file" only for a pro
    the owner has ticked it for, on the owner page, as before: approving does not tick it, and a business cannot tick
    it for itself. A business that says it is NOT insured has the tick taken off at once.
  - Only an approved business is shown to homeowners. Approving makes it one of the owner's pros (a row in painters,
    Verified, with job alerts by email), so everything that follows for a pro on the list is as it already was: it is
    offered for its zip codes and trade, and is emailed the job when a homeowner picks it.
  - A listed business can pause and resume its listing, and change its area and how to reach it, at any time. A new
    business name, trade or registration number goes back to the owner: the listing is off until it is approved again.
  - The owner can take any pro off the list at any time on the owner page, as before (Verified off). The business
    then sees that its listing is off.
  - A business account that is made a home account has its listing paused. Deleting the account deletes the ask,
    takes the business off the list and clears how to reach it; its name stays on the requests it already answered.

Leads (V64). A listed business reads, with its own account, the requests homeowners sent to it: who (first name and
town, as on the job's own page), when, which rooms, the estimate, and where each one stands: new, replied, chosen, or
closed. Each comes with the business's own private link to the job, the one its job email carries, so it opens the job
and replies there as before. Nothing about a request changes by being listed here, and reading the list does not count
as opening the job.

Nothing here touches how pros are matched to a request, what a homeowner sees of them, or any notice about a request.
"""
import re

from flask import Blueprint, jsonify, request
import sqlalchemy as sa

from . import accounts as AC
from . import mail, notices
from . import match as M

bp = Blueprint("join", __name__)
Refused = M.Refused

NEEDS_APPROVAL = ("business", "trade", "reg_no")      # changing one of these on a listed business sends it back to the owner
TOLD_EVERY = 3600                                     # seconds: the owner is emailed about one business's asks at most this often

listings = sa.Table(
    "listings", M.md,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("user_id", sa.Integer, nullable=False, unique=True, index=True),
    sa.Column("painter_id", sa.Integer),                                            # its place on the owner's list of pros, once approved
    sa.Column("state", sa.String(10), nullable=False),                              # asked, listed or declined
    sa.Column("paused", sa.Integer, nullable=False, default=0),                     # paused by the business itself
    sa.Column("form", sa.JSON, nullable=False),                                     # what it gave: business, contact, phone, email, trade, zips, towns, reg_no, insured
    sa.Column("note", sa.Text, nullable=False, default=""),                         # the owner's words when declining
    sa.Column("asked_at", sa.DateTime, nullable=False),
    sa.Column("told_at", sa.DateTime),                                              # when the owner was last emailed about it
    sa.Column("decided_at", sa.DateTime),
    sa.Column("updated_at", sa.DateTime, nullable=False),
)


TOWN = re.compile(r"[^\W\d_](?:[^\W\d_]|[ .'’-]){1,39}")      # letters, with spaces, periods, apostrophes and hyphens between them


def clean_town(value):
    """Homeowners see a listed business's towns, and a business changes them without the owner's look: so a town is a name, and nothing else (no number, no address of any kind)."""
    s = M.text(value, 40, "Town")
    if not TOWN.fullmatch(s):
        raise Refused("Towns are names only, such as Princeton")
    return s


def clean_form(j):
    out = {"business": M.text(j.get("business"), 60, "Business name", required=True), "contact": M.text(j.get("contact"), 80, "Your name"),
           "phone": M.clean_phone(j.get("phone")), "email": M.clean_email(j.get("email"))}
    if j.get("trade") not in M.TRADES:
        raise Refused("Choose your trade")
    out["trade"] = j["trade"]
    out["zips"] = M.clean_list(j.get("zips"), M.clean_zip)
    if not out["zips"]:
        raise Refused("Add the zip codes you cover")
    out["towns"] = M.clean_list(j.get("towns"), clean_town)[:30]
    out["reg_no"] = M.text(j.get("reg_no"), 40, "Registration number", required=True)
    out["insured"] = j.get("insured") is True
    if not out["phone"] and not out["email"]:
        raise Refused("Add a phone number or an email address")
    return out


def mine(conn, user_id):
    return conn.execute(sa.select(listings).where(listings.c.user_id == user_id)).first()


def pro_of(conn, row):
    return conn.execute(sa.select(M.painters).where(M.painters.c.id == row.painter_id)).first() if row is not None and row.painter_id else None


def as_form(p, said):
    """A listed business as it stands on the owner's list (the owner may have corrected it there), with its own word on insurance."""
    return {"business": p.business, "contact": p.contact, "phone": p.phone, "email": p.email, "trade": M.trade_of(p.trade), "zips": list(p.zips or []), "towns": list(p.towns or []),
            "reg_no": p.reg_no, "insured": bool((said or {}).get("insured"))}


def view(conn, u):
    """For the business account's own page: where its listing stands. None for a home account."""
    if u.kind != "pro":
        return None
    row = mine(conn, u.id)
    fee = M.fees.terms() if M.fees is not None else None      # V65: what a lead costs once a homeowner chooses it, said before joining; absent with the fee off
    fee = {"fee": fee} if fee else {}
    if row is None:
        return {"state": "none", **fee}
    have = M.fees.credits(conn, row.painter_id) if fee else 0      # V66: credits for bad contacts that have not paid for a lead yet
    if have:
        fee["credits"] = have
    state, form = row.state, row.form
    if state == "listed":
        p = pro_of(conn, row)
        state = "off" if p is None or not p.verified or (not p.active and not row.paused) else "paused" if row.paused else "listed"
        form = as_form(p, row.form) if p is not None else form
    return {"state": state, "form": form, "note": row.note if row.state == "declined" else "", "asked": M.stamp(row.asked_at), **fee}


AC.also["listing"] = view


def tell_owner(conn, row, form, again):
    """The owner is emailed that a business asked. Not more than once an hour for one business."""
    t = M.now()
    if not mail.ready() or M.owner_address() in ("", "off") or (row is not None and row.told_at and (t - row.told_at).total_seconds() < TOLD_EVERY):
        return []
    conn.execute(listings.update().where(listings.c.user_id == (row.user_id if row is not None else -1)).values(told_at=t))
    return [dict(notices.join_asked(form["business"], M.TRADES[form["trade"]][0], form["zips"], again), to=M.owner_address())]


# ---------------------------------------------------------------- leads (V64)
LEADS = 40                                            # a dashboard is given this many at most, newest first
CLOSED = {"matched": "The customer chose another %s.", "cancelled": "The customer withdrew this request.", "expired": "This request has expired."}


def lead(k, fee=None):
    """One request as its pro's dashboard lists it. What the job is (rooms, estimate) is given only while it is open or theirs, as on the job's own page.
    V65: `fee` is the lead fee of this reply, if the homeowner chose it (leadfee.py): one that is due is said with its time, and one not paid in time closes the lead."""
    state = M.state_of(k)
    theirs = state == "matched" and k.matched_pick == k.id
    late = fee is not None and fee.state == "lapsed"
    where = "closed" if late else "chosen" if theirs else "closed" if state != "open" else "replied" if k.answer else "new"
    trade = M.trade_of(k.trade)
    out = {"token": k.token, "state": where, "first_name": k.first_name, "town": k.town, "trade": trade, "sent": M.stamp(k.created_at), "opened": M.stamp(k.viewed_at), "answer": k.answer,
           "price": k.price, "replied": M.stamp(k.replied_at), "why": None, "rooms": [], "estimate": None}
    if where == "chosen" and fee is not None:
        due = M.fees is not None and M.fees.held(fee)
        out["fee"] = {"state": "due", "cents": fee.cents, "by": M.stamp(fee.due_by)} if due else {"state": fee.state if fee.state in ("free", "paid", "credit") else "off", "cents": fee.cents}
    if late:
        out["why"] = M.fees.LATE
    elif where == "closed":
        out["why"] = CLOSED[state] % M.TRADES[trade][0] if state == "matched" else CLOSED[state]
    else:
        out["rooms"] = [r["name"] for r in M.rooms_sent(k)]
        out["estimate"] = (k.details or {}).get("price")
    return out


def leads(conn, u):
    """For a business account's dashboard: the requests homeowners sent to it as a listed pro, newest first. None for a home account; empty until it has been listed."""
    if u.kind != "pro":
        return None
    row = mine(conn, u.id)
    if row is None or not row.painter_id:
        return []
    J, K = M.jobs, M.picks
    rows = conn.execute(sa.select(K.c.id, K.c.token, K.c.viewed_at, K.c.answer, K.c.price, K.c.replied_at, J.c.first_name, J.c.town, J.c.status, J.c.expires_at, J.c.matched_pick, J.c.details, J.c.trade,
                                  J.c.created_at).select_from(K.join(J, K.c.job_id == J.c.id)).where(K.c.painter_id == row.painter_id).order_by(K.c.id.desc()).limit(LEADS)).all()
    owed = M.fees.of_picks(conn, [k.id for k in rows]) if M.fees is not None else {}
    return [lead(k, owed.get(k.id)) for k in rows]


AC.also["leads"] = leads


# ---------------------------------------------------------------- the business account's requests
@bp.post("/api/account/listing")
@AC.guarded
def ask():
    """Ask to be listed, or change a listing. Answers where it stands now."""
    form, told = clean_form(request.get_json(silent=True) or {}), []
    with M.engine().begin() as conn:
        u = AC.signed_in(conn)
        if u.kind != "pro":
            raise Refused("Only a business account can be listed", 403)
        row, t = mine(conn, u.id), M.now()
        if row is None:
            conn.execute(listings.insert().values(user_id=u.id, state="asked", paused=0, form=form, note="", asked_at=t, updated_at=t))
            told = tell_owner(conn, mine(conn, u.id), form, False)
        else:
            p = pro_of(conn, row)
            if row.state == "listed" and p is not None and p.verified and all(form[k] == as_form(p, row.form)[k] for k in NEEDS_APPROVAL):
                # its area and how to reach it: changed at once, where homeowners and job emails find them ("Insurance on file" is the owner's tick; saying no takes it off)
                conn.execute(M.painters.update().where(M.painters.c.id == p.id).values(contact=form["contact"], phone=form["phone"], email=form["email"] or u.email, zips=form["zips"], towns=form["towns"],
                                                                                    insured=bool(p.insured) and form["insured"], updated_at=t))
                conn.execute(listings.update().where(listings.c.id == row.id).values(form=form, updated_at=t))
            else:
                # a first ask again, or a new name, trade or registration number: back to the owner, and off the list until approved
                if p is not None:
                    conn.execute(M.painters.update().where(M.painters.c.id == p.id).values(verified=False, updated_at=t))
                conn.execute(listings.update().where(listings.c.id == row.id).values(state="asked", form=form, note="", asked_at=t, updated_at=t))
                told = tell_owner(conn, row, form, True)
        out = view(conn, u)
    mail.send_all(told)
    return jsonify(listing=out)


@bp.post("/api/account/listing/pause")
@AC.guarded
def pause():
    """A listed business pauses its listing (homeowners do not see it) or resumes it."""
    off = (request.get_json(silent=True) or {}).get("paused") is True
    with M.engine().begin() as conn:
        u = AC.signed_in(conn)
        row = mine(conn, u.id) if u.kind == "pro" else None
        p = pro_of(conn, row)
        if row is None or row.state != "listed" or p is None or not p.verified or (not p.active and not row.paused):
            raise Refused("There is no listing to pause", 409)
        conn.execute(listings.update().where(listings.c.id == row.id).values(paused=1 if off else 0, updated_at=M.now()))
        conn.execute(M.painters.update().where(M.painters.c.id == p.id).values(active=not off, updated_at=M.now()))
        return jsonify(listing=view(conn, u))


# ---------------------------------------------------------------- the owner's
def owner_row(conn, row):
    u = conn.execute(sa.select(AC.users.c.email, AC.users.c.name).where(AC.users.c.id == row.user_id)).first()
    return {"id": row.id, "state": row.state, "form": row.form, "asked": M.stamp(row.asked_at), "account": u.email if u else "", "again": bool(row.painter_id), "note": row.note}


@bp.get("/api/match/admin/joins")
@M.guarded
def admin_joins():
    """For the owner page: the businesses waiting for a yes or no, oldest first."""
    M.admin_ok()
    with M.engine().connect() as conn:
        rows = conn.execute(sa.select(listings).where(listings.c.state == "asked").order_by(listings.c.asked_at)).all()
        return jsonify(joins=[owner_row(conn, r) for r in rows])


@bp.post("/api/match/admin/joins/<int:lid>")
@M.guarded
def admin_decide(lid):
    """Approve: the business becomes one of the owner's pros, Verified, and homeowners can pick it. Decline: it is told, with the owner's note."""
    M.admin_ok()
    j = request.get_json(silent=True) or {}
    yes, note = j.get("approve") is True, M.text(j.get("note"), 400, "The note")
    told = []
    with M.engine().begin() as conn:
        row = conn.execute(sa.select(listings).where(listings.c.id == lid)).first()
        if row is None or row.state != "asked":
            raise Refused("That ask is no longer waiting", 409)
        u = conn.execute(sa.select(AC.users).where(AC.users.c.id == row.user_id)).first()
        if u is None:
            raise Refused("That account is gone", 409)
        f, t, p = row.form, M.now(), pro_of(conn, row)
        if yes:
            # "Insurance on file" is not ticked by a yes: the owner ticks it on the pro's row once the certificate is in hand. A tick made before stands, unless the business now says no.
            values = dict(business=f["business"], contact=f["contact"], phone=f["phone"], email=f["email"] or u.email, zips=f["zips"], towns=f["towns"], reg_no=f["reg_no"],
                          insured=bool(p is not None and p.insured and f["insured"]), trade=f["trade"], verified=True, active=not row.paused, updated_at=t)
            if p is not None:
                conn.execute(M.painters.update().where(M.painters.c.id == p.id).values(**values)); pid = p.id
            else:
                pid = conn.execute(M.painters.insert().values(alerts="email", notes="Joined from a business account on HueQuote.", created_at=t, **values)).inserted_primary_key[0]
            conn.execute(listings.update().where(listings.c.id == row.id).values(state="listed", painter_id=pid, note="", decided_at=t, updated_at=t))
            if mail.ready():
                told = [dict(notices.join_listed(f["contact"] or u.name or f["business"], f["business"], M.TRADES[f["trade"]][0], bool(f["insured"]) and not values["insured"]), to=u.email)]
        else:
            if p is not None:
                conn.execute(M.painters.update().where(M.painters.c.id == p.id).values(verified=False, updated_at=t))
            conn.execute(listings.update().where(listings.c.id == row.id).values(state="declined", note=note, decided_at=t, updated_at=t))
            if mail.ready():
                told = [dict(notices.join_declined(f["contact"] or u.name or f["business"], f["business"], note), to=u.email)]
        out = owner_row(conn, conn.execute(sa.select(listings).where(listings.c.id == lid)).first())
    mail.send_all(told)
    return jsonify(join=out)


# ---------------------------------------------------------------- when the account changes or goes
def off_the_list(conn, row, clear):
    p = pro_of(conn, row)
    if p is not None:
        values = dict(active=False, updated_at=M.now())
        if clear:      # the account is gone: so is how to reach it; its name stays on the requests it answered
            values.update(verified=False, contact="", phone="", email="", reg_no="", alerts="none", notes="The business deleted its HueQuote account.")
        conn.execute(M.painters.update().where(M.painters.c.id == p.id).values(**values))


def account_changed(conn, u, change):
    if change.get("kind") == "home":      # no longer a business account: the listing rests until it is one again and resumes it
        row = mine(conn, u.id)
        if row is not None and row.state == "listed" and not row.paused:
            off_the_list(conn, row, clear=False)
            conn.execute(listings.update().where(listings.c.id == row.id).values(paused=1, updated_at=M.now()))


def account_gone(conn, user_id):
    row = mine(conn, user_id)
    if row is not None:
        off_the_list(conn, row, clear=True)
        conn.execute(listings.delete().where(listings.c.id == row.id))


AC.on_changed.append(account_changed)
AC.on_account_gone.append(account_gone)


def init(app):
    app.register_blueprint(bp)
