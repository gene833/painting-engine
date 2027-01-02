"""Checks for the lead fee (V65): what a listed business pays to see how to reach a homeowner who chose it, with
test money only. On a throwaway database, with a stand-in for Stripe (tests/fake_stripe.py) and the email service
stood in for (tests/conftest.py). The pages are walked through in a real browser by tests/browser_leadfee.py."""
import datetime, os, sys, time
import pytest
import sqlalchemy as sa

os.environ.setdefault("BETA_ACCESS_TOKEN", "t" * 32)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ai_beta import app as A
from ai_beta import match as M
from ai_beta import accounts as AC
from ai_beta import pay as P
from ai_beta import join as J
from ai_beta import leadfee as F
from fake_stripe import Stripe
from test_match import request_job

CLIENT = "1234-test.apps.googleusercontent.com"
KEY = "sk_test_" + "k" * 40
CODE = {"Authorization": "Bearer " + "t" * 32}
OWNER = {"Authorization": "Bearer owner-password-123"}
SITE = "https://huequote.com"
FORM = {"business": "Cedar Lane Painting", "contact": "Sam Cedar", "phone": "609-555-0110", "email": "office@cedarlane.test", "trade": "painter", "zips": "08520", "towns": "East Windsor",
        "reg_no": "13VH01234500", "insured": True}
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
read = lambda name: open(os.path.join(HERE, name), encoding="utf-8").read()


@pytest.fixture
def c(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(tmp_path / "fee.db"))
    monkeypatch.setenv("BETA_ACCESS_TOKEN", "t" * 32); monkeypatch.setenv("ADMIN_PASSWORD", "owner-password-123"); monkeypatch.setenv("GOOGLE_CLIENT_ID", CLIENT)
    monkeypatch.setenv("EMAIL_KEY", "re_test_key"); monkeypatch.setenv("EMAIL_FROM", "HueQuote <hello@huequote.test>"); monkeypatch.setenv("STRIPE_KEY", KEY)
    for name in ("OWNER_EMAIL", "SITE_URL", "FREE_USE", "GOOGLE_PLACES_KEY", "LEAD_FEE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(AC, "google_claims", lambda cred: {"aud": CLIENT, "iss": "https://accounts.google.com", "exp": str(int(time.time()) + 600), "email": cred, "email_verified": "true", "sub": "g-" + cred, "given_name": "Sam"})
    M._engine = None; M._fails.clear(); AC._asks.clear()
    yield A.app.test_client()
    M._engine = None


@pytest.fixture
def stripe(monkeypatch):
    fake = Stripe()
    monkeypatch.setattr(P, "http", fake)
    return fake


def listed(c, email="sam@cedarlane.test", **over):
    """A business account that asked to be listed and was approved: its sign-in, and its place on the owner's list."""
    me = {"X-Account": c.post("/api/account/google", json={"credential": email, "kind": "pro"}).get_json()["session"]}
    assert c.post("/api/account/listing", json={**FORM, **over}, headers=me).status_code == 200
    ask = [w for w in c.get("/api/match/admin/joins", headers=OWNER).get_json()["joins"] if w["account"] == email][0]
    assert c.post("/api/match/admin/joins/%d" % ask["id"], json={"approve": True}, headers=OWNER).status_code == 200
    return me, [p for p in c.get("/api/match/admin/painters", headers=OWNER).get_json()["painters"] if p["business"] == {**FORM, **over}["business"]][0]["id"]


def by_hand(c, business="Quiet Painters"):
    r = c.post("/api/match/admin/painters", json={"business": business, "contact": "Quinn", "phone": "609-555-0177", "email": "quiet@example.com", "alerts": "email", "zips": "08520", "verified": True}, headers=OWNER)
    return r.get_json()["painter"]["id"]


def link_of(c, token, painter):
    """The private job link of one pro on one request."""
    return [k["token"] for j in c.get("/api/match/admin/jobs", headers=OWNER).get_json()["jobs"] if j["token"] == token for k in j["picks"] if k["painter"] == painter][0]


def sent(c, painters, first="Dana", reply=True, **over):
    """A homeowner's request to those pros, each of whom replies with a price. Answers (the homeowner's link, each pro's link)."""
    token = request_job(c, painters, first_name=first, **over).get_json()["token"]
    links = [link_of(c, token, p) for p in painters]
    for link in links if reply else []:
        assert c.post("/api/match/pick/%s/reply" % link, json={"answer": "counter", "price": 1400}).status_code == 200
    return token, links


def choose(c, token, link=None):
    ks = c.get("/api/match/jobs/" + token).get_json()["picks"]
    at = 0 if link is None else [k["token"] for j in c.get("/api/match/admin/jobs", headers=OWNER).get_json()["jobs"] if j["token"] == token for k in j["picks"]].index(link)
    return c.post("/api/match/jobs/%s/choose" % token, json={"pick": ks[at]["id"]})


def job(c, link):
    return c.get("/api/match/pick/" + link).get_json()


def status(c, token):
    return c.get("/api/match/jobs/" + token).get_json()


def later(hours):
    """Time passes: everything a fee remembers is moved back."""
    d = datetime.timedelta(hours=hours)
    with M.engine().begin() as conn:
        for r in conn.execute(sa.select(F.fees)).all():
            conn.execute(F.fees.update().where(F.fees.c.id == r.id).values(chosen_at=r.chosen_at - d, due_by=r.due_by - d if r.due_by else None, started_at=r.started_at - d if r.started_at else None,
                                                                          checked_at=r.checked_at - d if r.checked_at else None))


def fee_rows():
    with M.engine().connect() as conn:
        return conn.execute(sa.select(F.fees).order_by(F.fees.c.id)).all()


def pay_for(c, stripe, link):
    """The business opens the payment page from its job page, pays there, and comes back."""
    r = c.post("/api/match/pick/%s/unlock" % link, headers={"Origin": SITE}); assert r.status_code == 201, r.get_json()
    d = r.get_json(); stripe.pay(stripe.last())
    return d, c.post("/api/match/pick/%s/unlocked" % link, json={"ref": d["ref"]})


# ---------------------------------------------------------------- the first is free
def test_the_first_time_a_listed_business_is_chosen_is_free_and_says_what_comes_after(c, stripe, outbox):
    me, pid = listed(c)
    token, (link,) = sent(c, [pid])
    # before anyone is chosen, its job page says what a lead costs, and that this first one is free
    assert job(c, link)["fee"] == {"state": "ahead", "cents": 3000, "hours": 48, "first": True, "test": True}
    outbox.clear(); assert choose(c, token).status_code == 200
    (row,) = fee_rows(); assert (row.state, row.cents, row.due_by, row.painter_id) == ("free", 0, None, pid)
    v = job(c, link)
    assert v["state"] == "chosen" and v["customer"] == {"first_name": "Dana", "town": "East Windsor", "phone": "(609) 555-0142", "email": "dana@example.com"} and v["fee"] == {"state": "free", "cents": 0, "next": 3000}
    m = status(c, token)["matched"]; assert m["phone"] == "(609) 555-0110" and m["email"] == "office@cedarlane.test" and "waiting" not in m
    (mail,) = [x for x in outbox if x["to"] == "office@cedarlane.test"]
    assert mail["subject"] == "Dana in East Windsor chose you" and "How to reach them is on your job page now. This first lead is free. After it, a lead is $30 when a homeowner chooses you." in mail["text"]
    assert c.post("/api/match/pick/%s/unlock" % link).status_code == 409 and stripe.sessions == {}      # nothing to pay
    assert c.get("/api/account/me", headers=me).get_json()["leads"][0]["fee"] == {"state": "free", "cents": 0}


# ---------------------------------------------------------------- after it, a fee
def test_after_the_first_the_contact_is_held_on_both_sides_until_the_fee_is_paid(c, stripe, outbox):
    me, pid = listed(c)
    choose(c, sent(c, [pid], first="Ana")[0])                                                      # the free one
    token, (link,) = sent(c, [pid])
    assert job(c, link)["fee"] == {"state": "ahead", "cents": 3000, "hours": 48, "first": False, "test": True}
    outbox.clear(); assert choose(c, token).status_code == 200
    row = fee_rows()[1]; assert (row.state, row.cents) == ("due", 3000) and datetime.timedelta(hours=47, minutes=59) < row.due_by - M.now() <= datetime.timedelta(hours=48)
    # the business: who chose it, what to pay and by when, and no phone or email anywhere
    v = job(c, link)
    assert v["state"] == "chosen" and v["customer"] == {"first_name": "Dana", "town": "East Windsor", "phone": "", "email": ""}
    assert v["fee"] == {"state": "due", "cents": 3000, "by": M.stamp(row.due_by), "hours": 48, "test": True} and v["job"] is not None      # it still sees the job
    assert "555-0142" not in str(v) and "dana@" not in str(v)
    lead = c.get("/api/account/me", headers=me).get_json()["leads"][0]
    assert lead["state"] == "chosen" and lead["fee"] == {"state": "due", "cents": 3000, "by": M.stamp(row.due_by)} and "555-0142" not in str(c.get("/api/account/me", headers=me).get_json())
    (mail,) = [x for x in outbox if x["to"] == "office@cedarlane.test"]
    assert "It is $30 to see how to reach them, on your job page. You have 48 hours. After that they can choose another pro." in mail["text"] and "How to reach them is on your job page now" not in mail["text"]
    # the homeowner: the business has been told, and its phone and email are not given yet
    s = status(c, token); m = s["matched"]
    assert s["state"] == "matched" and (m["business"], m["contact"], m["phone"], m["email"]) == ("Cedar Lane Painting", "", "", "") and m["waiting"] == {"by": M.stamp(row.due_by), "hours": 48}
    assert "555-0110" not in str(s) and "cedarlane.test" not in str(s)
    # it pays on Stripe's page: nothing of the homeowner or of the job link goes there
    outbox.clear(); d, back = pay_for(c, stripe, link)
    asked = [x for x in stripe.calls if x["method"] == "POST" and x["url"].endswith("/checkout/sessions")][0]["data"]
    assert d["url"].startswith("https://checkout.stripe.com/") and asked["success_url"] == SITE + "/job.html?paid=" + d["ref"] and asked["cancel_url"] == SITE + "/job.html?notpaid=" + d["ref"]
    assert asked["line_items[0][price_data][unit_amount]"] == "3000" and asked["line_items[0][price_data][product_data][name]"] == "HueQuote lead" and asked["mode"] == "payment"
    for private in ("Dana", "East Windsor", "555", link, token, "cedar", "Cedar"):
        assert private not in str(asked), private
    # paid: both are given how to reach each other, and the homeowner is emailed
    got = back.get_json(); assert back.status_code == 200 and got["fee"] == "paid" and got["pick"]["customer"]["phone"] == "(609) 555-0142" and {k: got["pick"]["fee"][k] for k in ("state", "cents", "next")} == {"state": "paid", "cents": 3000, "next": 3000}
    assert job(c, link)["customer"]["email"] == "dana@example.com" and status(c, token)["matched"]["phone"] == "(609) 555-0110" and "waiting" not in status(c, token)["matched"]
    (mail,) = outbox; assert (mail["to"], mail["subject"]) == ("dana@example.com", "Cedar Lane Painting has your details")
    assert "Hi Dana, Cedar Lane Painting picked up your job and can contact you now." in mail["text"] and SITE + "/status.html#" + token in mail["text"] and "555-01" not in mail["text"] + mail["html"] and "cedarlane.test" not in mail["text"] + mail["html"]
    row = fee_rows()[1]; assert row.state == "paid" and row.paid_at is not None
    assert c.get("/api/account/me", headers=me).get_json()["leads"][0]["fee"] == {"state": "paid", "cents": 3000}
    # paid once: coming back again, or trying to pay again, changes nothing
    assert c.post("/api/match/pick/%s/unlocked" % link, json={"ref": d["ref"]}).get_json()["fee"] == "paid" and c.post("/api/match/pick/%s/unlock" % link).status_code == 409 and len(outbox) == 1


def test_what_counts_as_paid_is_what_stripe_says_for_this_fee(c, stripe, outbox):
    me, pid = listed(c); choose(c, sent(c, [pid], first="Ana")[0])
    token, (link,) = sent(c, [pid]); choose(c, token)
    r = c.post("/api/match/pick/%s/unlock" % link); ref = r.get_json()["ref"]; sid = stripe.last()
    # back without paying, by the success address typed by hand: not paid
    assert c.post("/api/match/pick/%s/unlocked" % link, json={"ref": ref}).get_json()["fee"] == "due" and job(c, link)["customer"]["phone"] == ""
    # paid, but not what was asked for: the wrong amount, live money, another reply's number
    for wrong in ({"amount_total": 100}, {"livemode": True}, {"client_reference_id": "k999"}, {"currency": "eur"}, {"mode": "subscription"}, {"metadata": {"ref": "another"}}):
        was = dict(stripe.sessions[sid]); stripe.sessions[sid].update(status="complete", payment_status="paid", **wrong)
        assert c.post("/api/match/pick/%s/unlocked" % link, json={"ref": ref}).get_json()["fee"] == "due", wrong
        stripe.sessions[sid].clear(); stripe.sessions[sid].update(was)
    assert job(c, link)["customer"]["phone"] == "" and fee_rows()[1].state == "due"
    # Stripe cannot be reached: nothing is assumed either way
    stripe.pay(sid); stripe.down = True
    assert c.post("/api/match/pick/%s/unlocked" % link, json={"ref": ref}).get_json()["fee"] == "due"
    stripe.down = False
    assert c.post("/api/match/pick/%s/unlocked" % link, json={"ref": ref}).get_json()["fee"] == "paid"
    # another pro's link, or none, cannot ask about or pay this fee
    assert c.post("/api/match/pick/%s/unlocked" % ("x" * 32), json={"ref": ref}).status_code == 404 and c.post("/api/match/pick/%s/unlock" % ("x" * 32)).status_code == 404


def test_paid_in_a_tab_that_was_then_closed_still_counts(c, stripe, outbox):
    me, pid = listed(c); choose(c, sent(c, [pid], first="Ana")[0])
    token, (link,) = sent(c, [pid]); choose(c, token)
    c.post("/api/match/pick/%s/unlock" % link); stripe.pay(stripe.last())
    assert job(c, link)["customer"]["phone"] == "(609) 555-0142" and fee_rows()[1].state == "paid"      # the job page is opened again, from the dashboard or the email: Stripe is asked


def test_leaving_the_payment_page_closes_it_and_another_can_be_opened(c, stripe, outbox):
    me, pid = listed(c); choose(c, sent(c, [pid], first="Ana")[0])
    token, (link,) = sent(c, [pid]); choose(c, token)
    first = c.post("/api/match/pick/%s/unlock" % link).get_json(); sid = stripe.last()
    assert c.post("/api/match/pick/%s/unlocked" % link, json={"ref": first["ref"], "left": True}).get_json()["fee"] == "due" and stripe.sessions[sid]["status"] == "expired"
    row = fee_rows()[1]; assert (row.stripe_id, row.ref, row.starts) == (None, None, 1)
    # a second page: the first cannot be paid any more, and only the page they came back from is closed by leaving it
    second = c.post("/api/match/pick/%s/unlock" % link).get_json(); assert second["ref"] != first["ref"] and stripe.last() != sid
    assert c.post("/api/match/pick/%s/unlocked" % link, json={"ref": first["ref"], "left": True}).get_json()["fee"] == "due" and stripe.sessions[stripe.last()]["status"] == "open"
    # opening a third while the second is open closes the second first: a fee cannot be paid twice
    third = c.post("/api/match/pick/%s/unlock" % link); assert third.status_code == 201 and sum(1 for s in stripe.sessions.values() if s["status"] == "open") == 1
    # one that Stripe will not close (it is being paid this moment) stays the only one
    paying = stripe.last(); stripe.sessions[paying]["status"] = "complete"      # no longer open, not yet paid
    assert c.post("/api/match/pick/%s/unlock" % link).status_code == 409
    stripe.sessions[paying]["payment_status"] = "paid"
    r = c.post("/api/match/pick/%s/unlock" % link); assert r.status_code == 200 and r.get_json()["paid"] is True and r.get_json()["pick"]["customer"]["phone"] == "(609) 555-0142"
    # and there is an end to tries
    token, (link,) = sent(c, [pid], first="Lee"); choose(c, token)
    for i in range(F.STARTS):
        d = c.post("/api/match/pick/%s/unlock" % link).get_json(); c.post("/api/match/pick/%s/unlocked" % link, json={"ref": d["ref"], "left": True})
    r = c.post("/api/match/pick/%s/unlock" % link); assert r.status_code == 429 and "hello@huequote.com" in r.get_json()["error"]


# ---------------------------------------------------------------- not paid in time
def test_not_paid_in_48_hours_the_request_is_open_again_and_the_homeowner_is_told(c, stripe, outbox):
    me, pid = listed(c); other = by_hand(c); choose(c, sent(c, [pid], first="Ana")[0])
    token, (link, theirs) = sent(c, [pid, other]); choose(c, token, link)
    later(47.9); assert status(c, token)["state"] == "matched" and job(c, link)["fee"]["state"] == "due"      # not yet
    outbox.clear(); later(0.2)
    s = status(c, token)                                                                                    # the homeowner looks: it is open again
    assert s["state"] == "open" and s["matched"] is None and [k.get("lapsed", False) for k in s["picks"]] == [True, False]
    (mail,) = outbox; assert (mail["to"], mail["subject"]) == ("dana@example.com", "Choose another painter")
    assert "Hi Dana, Cedar Lane Painting did not pick up your job in time, so your request is open again." in mail["text"] and "They did not get your phone or email." in mail["text"] and SITE + "/status.html#" + token in mail["text"]
    row = fee_rows()[1]; assert row.state == "lapsed" and row.lapsed_at is not None
    # for that business it is closed, with the reason; it cannot pay, reply again, or be chosen again
    v = job(c, link); assert (v["state"], v["why"], v["job"], v["customer"], v["photos"]) == ("closed", "You did not pick this job up in 48 hours, so the customer can choose another pro.", None, None, 0)
    r = c.post("/api/match/pick/%s/unlock" % link); assert r.status_code == 409 and r.get_json()["error"] == F.LATE
    assert c.post("/api/match/pick/%s/reply" % link, json={"answer": "accept"}).status_code == 409
    r = choose(c, token, link); assert r.status_code == 409 and r.get_json()["error"] == "They did not pick up your job in time. Choose another."
    lead = c.get("/api/account/me", headers=me).get_json()["leads"][0]; assert (lead["state"], lead["why"], lead["estimate"]) == ("closed", F.LATE, None) and "fee" not in lead
    # the other pro, who pays no fee, can still be chosen, and it goes as it always has
    assert job(c, theirs)["state"] == "open" and choose(c, token, theirs).status_code == 200
    assert status(c, token)["matched"]["phone"] == "(609) 555-0177" and job(c, theirs)["customer"]["phone"] == "(609) 555-0142" and len(outbox) == 2
    assert len(fee_rows()) == 2                                                                             # a pro added by hand has no fee
    later(100); assert status(c, token)["state"] == "matched"                                               # and nothing lapses for it


def test_a_request_near_its_end_gets_a_week_when_it_opens_again(c, stripe, outbox):
    me, pid = listed(c); choose(c, sent(c, [pid], first="Ana")[0])
    token, (link,) = sent(c, [pid]); choose(c, token)
    with M.engine().begin() as conn:
        conn.execute(M.jobs.update().where(M.jobs.c.token == token).values(expires_at=M.now() + datetime.timedelta(hours=1)))
    later(49); s = status(c, token)
    assert s["state"] == "open" and datetime.timedelta(days=6, hours=23) < datetime.datetime.fromisoformat(s["expires"].replace("Z", "")) - M.now() <= datetime.timedelta(days=7)


def test_a_payment_page_open_at_the_deadline_is_asked_about_before_the_fee_lapses(c, stripe, outbox):
    me, pid = listed(c); choose(c, sent(c, [pid], first="Ana")[0])
    # paid on the page, and not come back: at the deadline it counts as paid, not as lapsed
    token, (link,) = sent(c, [pid]); choose(c, token); later(47)
    c.post("/api/match/pick/%s/unlock" % link); stripe.pay(stripe.last()); later(2)
    assert status(c, token)["state"] == "matched" and status(c, token)["matched"]["phone"] == "(609) 555-0110" and fee_rows()[1].state == "paid"
    # opened ten minutes before the deadline: it is given half an hour to be paid
    token, (link,) = sent(c, [pid], first="Lee"); choose(c, token); later(47.9)
    c.post("/api/match/pick/%s/unlock" % link); sid = stripe.last(); later(0.2)
    assert status(c, token)["state"] == "matched" and stripe.sessions[sid]["status"] == "open"
    later(0.5)                                                                                              # and then its page is closed, and the fee lapses
    assert status(c, token)["state"] == "open" and stripe.sessions[sid]["status"] == "expired" and fee_rows()[2].state == "lapsed"
    # Stripe cannot be reached at the deadline: nothing lapses until it can be asked
    token, (link,) = sent(c, [pid], first="Noor"); choose(c, token); later(47)
    c.post("/api/match/pick/%s/unlock" % link); sid = stripe.last(); later(2); stripe.down = True
    assert status(c, token)["state"] == "matched" and fee_rows()[3].state == "due"
    stripe.down = False; later(0.1); assert status(c, token)["state"] == "open" and fee_rows()[3].state == "lapsed"
    # too late to start paying: the page is not opened
    token, (link,) = sent(c, [pid], first="Bo"); choose(c, token); later(49); n = len(stripe.sessions)
    r = c.post("/api/match/pick/%s/unlock" % link); assert r.status_code == 409 and r.get_json()["error"] == F.LATE and len(stripe.sessions) == n


def test_a_fee_lapses_when_anyone_next_reads_and_my_projects_shows_where_it_stands(c, stripe, outbox):
    me, pid = listed(c); choose(c, sent(c, [pid], first="Ana")[0])
    home = {"X-Account": c.post("/api/account/google", json={"credential": "dana@example.com", "kind": "home"}).get_json()["session"]}
    with M.engine().begin() as conn:
        uid = conn.execute(sa.select(AC.users.c.id).where(AC.users.c.email == "dana@example.com")).scalar()
    token, (link,) = sent(c, [pid])
    with M.engine().begin() as conn:
        conn.execute(M.jobs.update().where(M.jobs.c.token == token).values(user_id=uid))                   # a request sent from that account
    choose(c, token)
    (q,) = c.get("/api/account/me", headers=home).get_json()["requests"]; assert q["state"] == "matched" and q["waiting"] is True and "555" not in str(q)
    later(49)
    (q,) = c.get("/api/account/me", headers=home).get_json()["requests"]                                    # the homeowner opens the app, not the request's page
    assert q["state"] == "open" and "waiting" not in q and q["picks"][0]["lapsed"] is True and fee_rows()[1].state == "lapsed"
    # or the business opens its dashboard
    token, (link,) = sent(c, [pid], first="Lee"); choose(c, token); later(49)
    assert c.get("/api/account/me", headers=me).get_json()["leads"][0]["state"] == "closed" and fee_rows()[2].state == "lapsed"


# ---------------------------------------------------------------- who pays nothing
def test_a_pro_with_no_account_pays_nothing_and_everything_is_as_it_was(c, stripe, outbox):
    other = by_hand(c)
    for n in range(3):
        token, (link,) = sent(c, [other]); assert "fee" not in job(c, link)
        assert choose(c, token).status_code == 200 and job(c, link)["customer"]["phone"] == "(609) 555-0142" and "fee" not in job(c, link)
        assert status(c, token)["matched"]["phone"] == "(609) 555-0177"
    assert fee_rows() == [] and stripe.calls == [] and all("$30" not in x["text"] for x in outbox)
    assert c.post("/api/match/pick/%s/unlock" % link).status_code == 409


def test_with_the_fee_off_nothing_is_held_or_asked_for(c, stripe, outbox, monkeypatch):
    me, pid = listed(c)
    assert c.get("/api/account/me", headers=me).get_json()["listing"]["fee"] == {"cents": 3000, "hours": 48, "test": True} and c.get("/healthz").get_json()["lead_fee"] == "test"
    choose(c, sent(c, [pid], first="Ana")[0]); token, (link,) = sent(c, [pid]); choose(c, token); assert job(c, link)["customer"]["phone"] == ""
    for off in ({"LEAD_FEE": "off"}, {"STRIPE_KEY": ""}, {"STRIPE_KEY": "sk_live_" + "k" * 40}):      # turned off, no key, or a key that is not a test key
        for name, value in off.items():
            monkeypatch.setenv(name, value)
        assert c.get("/healthz").get_json()["lead_fee"] == "off" and "fee" not in c.get("/api/account/me", headers=me).get_json()["listing"]
        assert job(c, link)["customer"]["phone"] == "(609) 555-0142" and status(c, token)["matched"]["phone"] == "(609) 555-0110"      # a fee that was due is not asked for
        assert c.post("/api/match/pick/%s/unlock" % link).status_code == 503
        later(60); assert status(c, token)["state"] == "matched"                                               # and does not lapse
        t2, (l2,) = sent(c, [pid], first="Lee"); assert "fee" not in job(c, l2); choose(c, t2)
        assert job(c, l2)["customer"]["phone"] == "(609) 555-0142" and len(fee_rows()) == 2                    # chosen with the fee off: no fee at all
        monkeypatch.setenv("STRIPE_KEY", KEY); monkeypatch.delenv("LEAD_FEE", raising=False)
    assert stripe.calls == []


def test_the_business_deletes_its_account_with_a_fee_due(c, stripe, outbox):
    me, pid = listed(c); choose(c, sent(c, [pid], first="Ana")[0])
    token, (link,) = sent(c, [pid]); choose(c, token)
    assert c.post("/api/account/delete", json={"confirm": "sam@cedarlane.test"}, headers=me).status_code == 200
    assert status(c, token)["state"] == "open" and [r.user_id for r in fee_rows()] == [None, None] and [r.state for r in fee_rows()] == ["free", "lapsed"]      # the homeowner is not left waiting two days


def test_a_database_from_before_v65_gains_the_table(c, stripe):
    me, pid = listed(c)
    with M.engine().begin() as conn:
        conn.execute(sa.text("DROP TABLE lead_fees"))
    M._engine = None
    assert "lead_fees" in sa.inspect(M.engine()).get_table_names()
    token, (link,) = sent(c, [pid]); assert choose(c, token).status_code == 200 and fee_rows()[0].state == "free"


def test_the_pages_are_wired_for_it():
    job, status, pro, acct = read("job.html"), read("status.html"), read("pro.js"), read("account.js")
    for part in ('<div id="feeBox" hidden>', 'id="feePay"', 'id="feeTest" style="color:inherit" hidden>Test mode. No real money is taken.</p>', 'id="feeAhead" hidden>', "call('/unlock', {})", "call('/unlocked', { ref: payRef, left: payLeft })",
                 "String(url).indexOf('https://checkout.stripe.com/') === 0"):      # the business is sent to Stripe's own page and nowhere else
        assert part in job, part
    assert "history.replaceState(null, '', location.pathname + (token ? '#' + token : ''))" in job and "m[d.ref] = token" in job      # the reference leaves the address; the job link never went to Stripe
    for part in ("if (k.lapsed) {", "if (m.waiting) {", "k.hold ? 'They are told right away, and have up to ' + k.hold + ' hours to pick up your job.", "view.matched.waiting)) && !document.hidden"):
        assert part in status, part
    assert "fee" not in status.lower().replace("coffee", "") and "$30" not in status                      # the homeowner's page says nothing of a fee
    assert "x.fee && x.fee.state === 'due'" in pro and "const feeWords = (l) => (l && l.fee ?" in pro and "q.waiting ? 'See where it stands'" in acct and "k.lapsed ? 'Did not pick up your job in time'" in acct
    terms, privacy = read("terms.html"), read("privacy.html")
    assert "<strong>What a lead costs.</strong>" in terms and "it is $30 to see how to reach them, whatever the size of the job" in terms and "no real money is taken yet" in terms
    assert "<strong>A lead you pay for.</strong>" in privacy and "Some businesses have up to 48 hours to pick up your job after you choose them" in privacy
    assert "leadfee.init(app)" in read("ai_beta/app.py") and "lead_fee=leadfee.word()" in read("ai_beta/app.py")
    # V66: the report form on the job page, credits on the Leads card, and the owner's numbers and reports
    for part in ('<div id="reportBox" hidden>', 'data-reason="unreachable"', 'data-reason="not_real"', 'data-reason="other"', "call('/report', { reason, note })", "fee.state === 'credit' ? 'Your credit paid for this lead.'"):
        assert part in job, part
    admin = read("admin.html")
    assert 'id="feeLine"' in admin and 'id="badBox" hidden' in admin and "call('fees')" in admin and "call('reports/' + r.id, 'POST', { credit, note: why.value })" in admin and "refunds are made in Stripe" in admin
    assert "const creditWords = (l) =>" in pro and "<strong>A bad contact.</strong>" in terms and "A credit is not money and is not paid out." in terms and "If you report a bad contact" in privacy


# ---------------------------------------------------------------- a bad contact (V66)
def paid_lead(c, stripe, pid, first="Dana"):
    """A lead the business paid for: the homeowner's link and the business's job link."""
    token, (link,) = sent(c, [pid], first=first); choose(c, token)
    d, back = pay_for(c, stripe, link); assert back.get_json()["fee"] == "paid"
    return token, link


def say(c, link, reason="unreachable", note="The number is disconnected."):
    return c.post("/api/match/pick/%s/report" % link, json={"reason": reason, "note": note})


def owner_fees(c):
    return c.get("/api/match/admin/fees", headers=OWNER).get_json()


def settle_report(c, rid, credit, note=""):
    return c.post("/api/match/admin/reports/%d" % rid, json={"credit": credit, "note": note}, headers=OWNER)


def test_a_bad_contact_is_reported_and_a_credit_pays_for_the_next_lead(c, stripe, outbox):
    me, pid = listed(c); choose(c, sent(c, [pid], first="Ana")[0])
    token, link = paid_lead(c, stripe, pid)
    v = job(c, link)["fee"]; assert v["report"] is None and v["report_by"].endswith("Z")                   # a paid lead can be reported, for 14 days
    outbox.clear(); r = say(c, link); assert r.status_code == 200
    f = r.get_json()["pick"]["fee"]; assert f["report"]["state"] == "asked" and f["report"]["reason"] == "unreachable" and f["report"]["note"] == "The number is disconnected." and f["report_by"] is None
    # the owner is emailed, with nothing of the homeowner and not the business's own words; and sees it on the owner page, with how to reach the homeowner
    (mail,) = outbox; assert (mail["to"], mail["subject"]) == ("hello@huequote.test", "A pro reported a bad contact: Cedar Lane Painting")
    assert "Cedar Lane Painting says a lead it paid for had a bad contact: the phone or email does not work." in mail["text"] and SITE + "/admin.html" in mail["text"]
    for hidden in ("Dana", "555-01", "disconnected", "dana@"):
        assert hidden not in mail["text"] + mail["html"], hidden
    o = owner_fees(c); (w,) = o["waiting"]
    assert (w["business"], w["reason"], w["note"], w["cents"], w["state"]) == ("Cedar Lane Painting", "The phone or email does not work", "The number is disconnected.", 3000, "asked")
    assert w["customer"] == {"first_name": "Dana", "town": "East Windsor", "phone": "(609) 555-0142", "email": "dana@example.com"} and o["reports"] == {"asked": 1, "credited": 0, "declined": 0, "unused": 0}
    assert say(c, link).status_code == 409                                                                # one report a lead
    # a credit: the business is emailed, its listing says it has one, and its job page says so
    outbox.clear(); r = settle_report(c, w["id"], True, "Sorry about that one."); assert r.status_code == 200 and r.get_json()["report"]["state"] == "credited"
    (mail,) = outbox; assert (mail["to"], mail["subject"]) == ("sam@cedarlane.test", "About the bad contact you reported")
    assert "Hi Sam Cedar, HueQuote looked at the bad contact you reported and gave you a $30 credit." in mail["text"] and "It pays for your next lead: the next time a homeowner chooses you, there is nothing to pay." in mail["text"]
    assert "The note from HueQuote: Sorry about that one." in mail["text"]
    assert c.get("/api/account/me", headers=me).get_json()["listing"]["credits"] == 1
    f = job(c, link)["fee"]; assert f["report"]["state"] == "credited" and f["report"]["answer"] == "Sorry about that one." and f["state"] == "paid"      # what was paid is not touched
    assert settle_report(c, w["id"], True).status_code == 409 and owner_fees(c)["reports"] == {"asked": 0, "credited": 1, "declined": 0, "unused": 1}
    # the next time it is chosen, the credit pays: nothing is held, nothing is asked for, and the email says so
    t2, (l2,) = sent(c, [pid], first="Lee"); assert job(c, l2)["fee"] == {"state": "ahead", "cents": 3000, "hours": 48, "first": False, "test": True, "credit": True}
    assert "hold" not in status(c, t2)["picks"][0]                                                        # with a credit there is no wait, so the homeowner is not told of one
    outbox.clear(); n = len(stripe.sessions); assert choose(c, t2).status_code == 200
    v = job(c, l2); assert v["customer"]["phone"] == "(609) 555-0142" and v["fee"] == {"state": "credit", "cents": 0, "next": 3000} and status(c, t2)["matched"]["phone"] == "(609) 555-0110"
    (mail,) = [x for x in outbox if x["to"] == "office@cedarlane.test"]; assert "How to reach them is on your job page now. Your credit paid for this lead." in mail["text"]
    assert c.post("/api/match/pick/%s/unlock" % l2).status_code == 409 and len(stripe.sessions) == n
    assert "credits" not in c.get("/api/account/me", headers=me).get_json()["listing"] and c.get("/api/account/me", headers=me).get_json()["leads"][0]["fee"] == {"state": "credit", "cents": 0}
    o = owner_fees(c); assert o["reports"]["unused"] == 0 and o["credit"] == 1 and o["decided"][0]["used"] is True
    # used once: the one after is due again
    t3, (l3,) = sent(c, [pid], first="Noor"); assert "credit" not in job(c, l3)["fee"] and status(c, t3)["picks"][0]["hold"] == 48; choose(c, t3); assert job(c, l3)["fee"]["state"] == "due"


def test_a_report_the_owner_declines_and_what_cannot_be_reported(c, stripe, outbox):
    me, pid = listed(c); t0, (free_link,) = sent(c, [pid], first="Ana"); choose(c, t0)
    token, link = paid_lead(c, stripe, pid)
    # what was wrong has to be said
    for body, words in (({"reason": "bored"}, "Choose what was wrong"), ({}, "Choose what was wrong"), ({"reason": "other", "note": " "}, "Say what was wrong, in a few words"), ({"reason": "not_real", "note": "x" * 401}, "The note is too long")):
        r = c.post("/api/match/pick/%s/report" % link, json=body); assert r.status_code == 422 and r.get_json() == {"error": words}, body
    assert say(c, link, "not_real", "").status_code == 200                                                # a note is optional, but for "something else"
    outbox.clear(); (w,) = owner_fees(c)["waiting"]; assert settle_report(c, w["id"], False, "They picked up when we called.").get_json()["report"]["state"] == "declined"
    (mail,) = outbox; assert "HueQuote looked at the bad contact you reported and did not give a credit for it." in mail["text"] and "The note from HueQuote: They picked up when we called." in mail["text"]
    f = job(c, link)["fee"]; assert f["report"]["state"] == "declined" and f["report"]["answer"] == "They picked up when we called." and "credits" not in c.get("/api/account/me", headers=me).get_json()["listing"]
    assert owner_fees(c)["reports"] == {"asked": 0, "credited": 0, "declined": 1, "unused": 0}
    # only a lead that was paid for: not the free one, not one that is due, not one that lapsed, not one with no fee; and not with somebody else's link
    assert "report_by" not in job(c, free_link)["fee"] and say(c, free_link).status_code == 409
    t2, (l2,) = sent(c, [pid], first="Lee"); assert say(c, l2).status_code == 409; choose(c, t2); assert say(c, l2).status_code == 409
    later(49); status(c, t2); assert say(c, l2).status_code == 409
    other = by_hand(c); t3, (l3,) = sent(c, [other]); choose(c, t3); assert say(c, l3).status_code == 409 and say(c, "x" * 32).status_code == 404
    # and only for 14 days after paying
    t4, l4 = paid_lead(c, stripe, pid, first="Noor")
    with M.engine().begin() as conn:
        conn.execute(F.fees.update().where(F.fees.c.state == "paid").values(paid_at=M.now() - datetime.timedelta(days=14, minutes=1)))
    assert job(c, l4)["fee"]["report_by"] is None; r = say(c, l4); assert r.status_code == 409 and r.get_json()["error"] == "A bad contact can be reported for 14 days after paying. That time has passed."
    # the owner's side needs the owner's password
    assert c.get("/api/match/admin/fees").status_code == 401 and c.post("/api/match/admin/reports/1", json={"credit": True}).status_code == 401 and settle_report(c, 999, True).status_code == 409


def test_a_credit_pays_at_once_for_a_fee_that_is_waiting(c, stripe, outbox):
    me, pid = listed(c); choose(c, sent(c, [pid], first="Ana")[0])
    token, link = paid_lead(c, stripe, pid); say(c, link)
    t2, (l2,) = sent(c, [pid], first="Lee"); choose(c, t2); assert job(c, l2)["customer"]["phone"] == "" and status(c, t2)["matched"]["phone"] == ""      # a second lead is waiting to be paid
    outbox.clear(); (w,) = owner_fees(c)["waiting"]; assert settle_report(c, w["id"], True).status_code == 200
    v = job(c, l2); assert v["customer"]["phone"] == "(609) 555-0142" and v["fee"]["state"] == "credit" and status(c, t2)["matched"]["phone"] == "(609) 555-0110"
    assert sorted(m["subject"] for m in outbox) == ["About the bad contact you reported", "Cedar Lane Painting has your details"]      # the business, and the homeowner who was waiting
    (mail,) = [m for m in outbox if m["to"] == "sam@cedarlane.test"]; assert "It paid for the lead that was waiting for you: how to reach that homeowner is on its job page now." in mail["text"]
    assert "credits" not in c.get("/api/account/me", headers=me).get_json()["listing"] and owner_fees(c)["reports"]["unused"] == 0
    later(100); assert status(c, t2)["state"] == "matched"                                                # it does not lapse afterwards
    # with a payment page open for the waiting one, the credit is kept for the next lead instead
    t3, l3 = paid_lead(c, stripe, pid, first="Noor"); say(c, l3)
    t4, (l4,) = sent(c, [pid], first="Bo"); choose(c, t4); c.post("/api/match/pick/%s/unlock" % l4)
    settle_report(c, owner_fees(c)["waiting"][0]["id"], True)
    assert job(c, l4)["fee"]["state"] == "due" and c.get("/api/account/me", headers=me).get_json()["listing"]["credits"] == 1


def test_the_owners_numbers_for_lead_fees(c, stripe, outbox):
    assert owner_fees(c) == {"state": "test", "fee": 3000, "hours": 48, "days": 14, "free": 0, "paid": {"n": 0, "cents": 0}, "due": 0, "lapsed": 0, "credit": 0,
                             "reports": {"asked": 0, "credited": 0, "declined": 0, "unused": 0}, "waiting": [], "decided": []}
    me, pid = listed(c); choose(c, sent(c, [pid], first="Ana")[0])
    paid_lead(c, stripe, pid); paid_lead(c, stripe, pid, first="Lee")
    t, (l,) = sent(c, [pid], first="Noor"); choose(c, t); later(49); status(c, t)                          # one that lapsed
    t, (l,) = sent(c, [pid], first="Bo"); choose(c, t)                                                    # one waiting
    o = owner_fees(c); assert (o["free"], o["paid"], o["due"], o["lapsed"], o["credit"]) == (1, {"n": 2, "cents": 6000}, 1, 1, 0)


def test_reports_go_with_the_account(c, stripe, outbox):
    me, pid = listed(c); choose(c, sent(c, [pid], first="Ana")[0])
    token, link = paid_lead(c, stripe, pid); say(c, link)
    assert c.post("/api/account/delete", json={"confirm": "sam@cedarlane.test"}, headers=me).status_code == 200
    o = owner_fees(c); assert o["waiting"] == [] and o["reports"]["declined"] == 1 and o["decided"][0]["note"] == "" and o["decided"][0]["answer"] == "The account was deleted."


def test_a_database_from_before_v66_gains_the_reports_table(c, stripe):
    me, pid = listed(c); choose(c, sent(c, [pid], first="Ana")[0]); token, link = paid_lead(c, stripe, pid)
    with M.engine().begin() as conn:
        conn.execute(sa.text("DROP TABLE lead_reports"))
    M._engine = None
    assert "lead_reports" in sa.inspect(M.engine()).get_table_names() and job(c, link)["fee"]["report"] is None and say(c, link).status_code == 200
