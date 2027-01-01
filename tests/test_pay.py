"""Checks for buying more rooms and AI pictures (V58): the pack, with test money only. On a throwaway database, with
a stand-in for Stripe (tests/fake_stripe.py): no key, no card, no network. The pay screen itself is walked through in
a real browser by tests/browser_pay.py."""
import datetime, os, sys, time
import pytest
import sqlalchemy as sa

os.environ.setdefault("BETA_ACCESS_TOKEN", "t" * 32)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ai_beta import app as A
from ai_beta import match as M
from ai_beta import accounts as AC
from ai_beta import allow as AL
from ai_beta import pay as P
from fake_stripe import Stripe

CLIENT = "1234-test.apps.googleusercontent.com"
KEY = "sk_test_" + "k" * 40
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
read = lambda name: open(os.path.join(HERE, name), encoding="utf-8").read()


@pytest.fixture
def c(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(tmp_path / "pay.db"))
    monkeypatch.setenv("BETA_ACCESS_TOKEN", "t" * 32); monkeypatch.setenv("ADMIN_PASSWORD", "owner-password-123")
    monkeypatch.setenv("GOOGLE_CLIENT_ID", CLIENT); monkeypatch.setenv("FREE_USE", "on"); monkeypatch.setenv("STRIPE_KEY", KEY)
    for name in ("FREE_ROOMS_VISITOR", "FREE_PICTURES_VISITOR", "FREE_ROOMS_ACCOUNT", "FREE_PICTURES_ACCOUNT", "FAL_KEY", "OPENAI_API_KEY", "SITE_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(AC, "google_claims", lambda cred: {"aud": CLIENT, "iss": "https://accounts.google.com", "exp": str(int(time.time()) + 600), "email": cred, "email_verified": "true", "sub": "g-" + cred, "given_name": "Dana"})
    M._engine = None; M._fails.clear(); AC._asks.clear()
    yield A.app.test_client()
    M._engine = None


@pytest.fixture
def stripe(monkeypatch):
    fake = Stripe()
    monkeypatch.setattr(P, "http", fake)
    return fake


def sign_in(c, email, ip="203.0.113.7"):
    """(headers for the account's own requests, headers an AI request carries)"""
    token = c.post("/api/account/google", json={"credential": email}, headers={"X-Real-IP": ip}).get_json()["session"]
    return {"X-Account": token, "X-Real-IP": ip}, {"Authorization": "Bearer " + token, "X-Real-IP": ip}


def ask(kind, headers, status=200):
    """What a route does: ask the gate, do its work (here: nothing), and let the reply be counted."""
    with A.app.test_request_context("/api/x", method="POST", headers=headers):
        no = AL.check(kind)
        if no is None:
            AL.settle(status)
        return no


def allowance(c, ai):
    return c.get("/api/account/allowance", headers=ai).get_json()


def start(c, me, **more):
    return c.post("/api/account/pay/start", json={"what": "pack", **more}, headers={**me, "Origin": "https://huequote.com"})


def ref_of(stripe, sid=None):
    return stripe.sessions[sid or stripe.last()]["metadata"]["ref"]


def rows():
    with M.engine().connect() as conn:
        return conn.execute(sa.select(P.purchases).order_by(P.purchases.c.id)).all()


def test_off_until_the_owner_puts_in_a_test_key_and_a_live_key_is_refused(c, stripe, monkeypatch):
    me, ai = sign_in(c, "dana@example.com")
    assert c.get("/healthz").get_json()["pay"] == "test" and allowance(c, ai)["pay"] == {"on": True, "test": True, "pack": {"cents": 900, "pictures": 15, "rooms": 3}, "plan": {"cents": 1500, "pictures": 30, "rooms": 6}}
    monkeypatch.delenv("STRIPE_KEY")                                                      # no key: nothing is sold, and the old words stand
    assert c.get("/healthz").get_json()["pay"] == "off" and allowance(c, ai)["pay"] == {"on": False} and P.on() is False
    r = start(c, me); assert r.status_code == 503 and r.get_json() == {"error": "Buying more is not open yet."} and stripe.calls == []
    for _ in range(3):
        assert ask("picture", ai) is None
    assert ask("picture", ai) == ("You have used your 3 free AI pictures. More are coming soon as a paid pack. Colors, floors and your price still work.", 402)
    for live in ("sk_live_" + "k" * 40, "rk_live_" + "k" * 40, "pk_test_" + "k" * 40, "sk_test_short", "whatever-this-is-000000000000"):      # test money only: any other key is refused
        monkeypatch.setenv("STRIPE_KEY", live)
        assert P.on() is False and c.get("/healthz").get_json()["pay"] == "not a test key" and start(c, me).status_code == 503 and allowance(c, ai)["pay"] == {"on": False}
    assert "k" * 10 not in c.get("/healthz").get_data(as_text=True) and stripe.calls == []    # the key is never shown, and Stripe was never asked
    monkeypatch.setenv("STRIPE_KEY", "rk_test_" + "k" * 40); assert P.on() is True           # a test key with fewer rights is a test key
    monkeypatch.setenv("STRIPE_KEY", KEY); monkeypatch.delenv("FREE_USE")                      # buying follows the free ones: without free use there is nothing to follow
    assert P.on() is False and c.get("/healthz").get_json()["pay"] == "waiting for free use" and start(c, me).status_code == 503


def test_the_payment_page_is_stripes_and_it_is_told_nothing_about_the_person(c, stripe):
    me, ai = sign_in(c, "dana@example.com")
    assert c.post("/api/account/pay/start", json={"what": "pack"}).status_code == 401                               # an account is needed
    assert start(c, me, what="house").status_code == 422 and stripe.calls == []
    r = start(c, me, back={"p": 4, "r": 9}); d = r.get_json()
    assert r.status_code == 201 and list(d) == ["url"] and d["url"] == "https://checkout.stripe.com/c/pay/" + stripe.last()
    (call,) = stripe.calls; sent = call["data"]; ref = sent["metadata[ref]"]
    assert call["method"] == "POST" and call["url"] == "https://api.stripe.com/v1/checkout/sessions" and call["auth"] == (KEY, "") and call["timeout"] == 20
    assert sent == {"mode": "payment", "success_url": "https://huequote.com/?paid=" + ref, "cancel_url": "https://huequote.com/?notpaid=" + ref, "client_reference_id": "u1", "metadata[ref]": ref,
                    "line_items[0][quantity]": "1", "line_items[0][price_data][currency]": "usd", "line_items[0][price_data][unit_amount]": "900",
                    "line_items[0][price_data][product_data][name]": "HueQuote pack: 15 AI pictures and 3 rooms"}
    assert "dana" not in str(sent) and "example.com" not in str(sent) and len(ref) >= 20                            # no name, no email: only our own reference
    (row,) = rows()
    assert (row.ref, row.user_id, row.stripe_id, row.kind, row.cents, row.pictures, row.rooms, row.state, row.back, row.paid_at) == (ref, 1, stripe.last(), "pack", 900, 15, 3, "open", {"p": 4, "r": 9}, None)
    # the buyer comes back to the site the request came from when it is ours, and to the app's own address otherwise
    for origin, site in (("https://www.huequote.com", "https://www.huequote.com"), ("http://localhost:8765", "http://localhost:8765"), ("https://evil.example", "https://huequote.com"), ("", "https://huequote.com")):
        c.post("/api/account/pay/start", json={"what": "pack", "back": {"p": "x"}}, headers={**me, "Origin": origin})
        assert stripe.calls[-1]["data"]["success_url"].startswith(site + "/?paid=") and rows()[-1].back is None, origin


def test_what_was_bought_is_added_when_stripe_says_paid_and_only_once(c, stripe):
    me, ai = sign_in(c, "dana@example.com")
    assert allowance(c, ai)["pack"] == [0, 0]
    start(c, me, back={"p": 2, "r": 5}); sid = stripe.last(); ref = ref_of(stripe)
    done = lambda **more: c.post("/api/account/pay/done", json={"ref": ref, **more}, headers=me)
    r = done(); assert r.status_code == 200 and r.get_json() == {"state": "open", "kind": "pack", "bought": {"pictures": 15, "rooms": 3}, "pack": [0, 0], "plan": None, "back": {"p": 2, "r": 5}}      # the page's word is not taken for it
    assert allowance(c, ai)["pack"] == [0, 0]
    stripe.pay(sid)
    assert done().get_json() == {"state": "paid", "kind": "pack", "bought": {"pictures": 15, "rooms": 3}, "pack": [3, 15], "plan": None, "back": {"p": 2, "r": 5}}
    asked = len(stripe.calls)
    for _ in range(3):                                                                    # asked again, by a reload or a second tab: it is counted once, and Stripe is not asked again
        assert done().get_json()["state"] == "paid" and done(left=True).get_json()["pack"] == [3, 15]
    assert len(stripe.calls) == asked and allowance(c, ai)["pack"] == [3, 15] and len(stripe.calls) == asked
    (row,) = rows(); assert row.state == "paid" and row.paid_at is not None
    # a second pack adds to the first
    start(c, me); stripe.pay(stripe.last())
    assert c.post("/api/account/pay/done", json={"ref": ref_of(stripe)}, headers=me).get_json()["pack"] == [6, 30]
    # nobody else's, and nothing made up
    you, _ = sign_in(c, "eve@example.com", ip="203.0.113.9")
    assert c.post("/api/account/pay/done", json={"ref": ref}, headers=you).status_code == 404 and c.post("/api/account/pay/done", json={"ref": "x" * 24}, headers=me).status_code == 404
    assert c.post("/api/account/pay/done", json={}, headers=me).status_code == 404 and c.post("/api/account/pay/done", json={"ref": ref}).status_code == 401


def test_the_free_ones_are_used_first_then_the_pack(c, stripe):
    me, ai = sign_in(c, "dana@example.com")
    start(c, me); stripe.pay(stripe.last()); c.post("/api/account/pay/done", json={"ref": ref_of(stripe)}, headers=me)
    def room():
        assert ask("segment", ai) is None and ask("empty", ai) is None and ask("scan", ai) is None
    def picture():
        assert ask("picture", ai) is None and ask("segment", ai) is None      # an AI picture and the outlines that go with it
    seen = lambda: (lambda f: (f["rooms"], f["pictures"], f["pack"]))(allowance(c, ai))
    room(); picture(); assert seen() == ([1, 3], [1, 3], [3, 15])              # free first: the pack is untouched
    room(); room(); picture(); picture(); assert seen() == ([3, 3], [3, 3], [3, 15])
    room(); picture(); assert seen() == ([3, 3], [3, 3], [2, 14])              # then the pack, one at a time; the free count stays where it was
    assert ask("picture", ai, status=502) is None and seen() == ([3, 3], [3, 3], [2, 14])      # a request that failed is not counted
    room(); room()
    for _ in range(14):
        picture()
    assert seen() == ([3, 3], [3, 3], [0, 0])
    # out of both: the words say more can be had, and the reply of a real route says which, so the page can offer it
    assert ask("segment", ai) == ("You are out of rooms. Get more to open another. The rooms you have opened still work.", 402)
    assert ask("picture", ai) == ("You are out of AI pictures. Get more to keep going. Colors, floors and your price still work.", 402)
    r = c.post("/api/segment", json={"consent": True}, headers=ai); assert r.status_code == 402 and r.get_json() == {"error": "You are out of rooms. Get more to open another. The rooms you have opened still work.", "pay": "rooms"}
    r = c.post("/api/edit", json={"consent": True}, headers=ai); assert r.status_code == 402 and r.get_json()["pay"] == "pictures"
    assert ask("scan", ai) == ("That step goes with a room you open in this visit.", 402)       # a step on its own is not for sale: it goes with a room
    # a visitor is told to sign in, as before, and is offered nothing to buy
    v = {"X-Real-IP": "198.51.100.4"}
    assert ask("segment", v) is None and ask("segment", v) == ("You have used your free room. Sign in for 2 more rooms, free.", 402)
    r = c.post("/api/segment", json={"consent": True}, headers=v); assert r.status_code == 402 and "pay" not in r.get_json()
    # the access code is never counted, and what the owner raises the free number to is free again before the pack is touched
    start(c, me); stripe.pay(stripe.last()); c.post("/api/account/pay/done", json={"ref": ref_of(stripe)}, headers=me)
    os.environ["FREE_PICTURES_ACCOUNT"] = "4"
    try:
        picture(); assert seen() == ([3, 3], [4, 4], [3, 15])
        picture(); assert seen() == ([3, 3], [4, 4], [3, 14])
    finally:
        del os.environ["FREE_PICTURES_ACCOUNT"]


def test_paid_in_a_tab_that_was_then_closed_is_counted_the_next_time_the_app_is_open(c, stripe):
    me, ai = sign_in(c, "dana@example.com")
    start(c, me); sid = stripe.last()
    asked = len(stripe.calls)
    assert allowance(c, ai)["pack"] == [0, 0] and len(stripe.calls) == asked + 1      # a payment is open: reading the allowance asks Stripe about it
    assert allowance(c, ai)["pack"] == [0, 0] and len(stripe.calls) == asked + 1      # but not on every read
    stripe.pay(sid)
    with M.engine().begin() as conn:                                                   # a minute later
        conn.execute(P.purchases.update().values(checked_at=M.now() - datetime.timedelta(seconds=61)))
    assert allowance(c, ai)["pack"] == [3, 15] and rows()[0].state == "paid"
    asked = len(stripe.calls); assert allowance(c, ai)["pack"] == [3, 15] and len(stripe.calls) == asked      # nothing open: Stripe is left alone
    # the longer a payment has been open, the less often it is asked about; after a day it is let go
    start(c, me)
    def aged(minutes, checked):
        with M.engine().begin() as conn:
            conn.execute(P.purchases.update().where(P.purchases.c.state == "open").values(created_at=M.now() - datetime.timedelta(minutes=minutes), checked_at=M.now() - datetime.timedelta(minutes=checked)))
        n = len(stripe.calls); allowance(c, ai); return len(stripe.calls) - n
    assert aged(5, 2) == 1 and aged(20, 2) == 0 and aged(20, 11) == 1 and aged(180, 30) == 0 and aged(180, 61) == 1
    assert aged(26 * 60, 61) == 1 and rows()[-1].state == "gone" and allowance(c, ai)["pack"] == [3, 15]
    # when Stripe cannot be reached the allowance is still answered, and the payment waits
    start(c, me); sid = stripe.last(); stripe.pay(sid); stripe.down = True
    f = allowance(c, ai); assert f["who"] == "account" and f["pack"] == [3, 15] and rows()[-1].state == "open"
    stripe.down = False
    with M.engine().begin() as conn:
        conn.execute(P.purchases.update().where(P.purchases.c.state == "open").values(checked_at=None))
    assert allowance(c, ai)["pack"] == [6, 30]


def test_back_without_paying_closes_the_payment_page(c, stripe):
    me, ai = sign_in(c, "dana@example.com")
    start(c, me, back={"p": 1, "r": 1}); sid = stripe.last(); ref = ref_of(stripe)
    r = c.post("/api/account/pay/done", json={"ref": ref, "left": True}, headers=me)
    assert r.get_json() == {"state": "gone", "kind": "pack", "bought": {"pictures": 15, "rooms": 3}, "pack": [0, 0], "plan": None, "back": {"p": 1, "r": 1}}
    assert stripe.sessions[sid]["status"] == "expired" and [k["url"].rsplit("/", 1)[-1] for k in stripe.calls[-2:]] == [sid, "expire"] and rows()[0].state == "gone"
    with pytest.raises(AssertionError):
        stripe.pay(sid)                                                               # it can no longer be paid by mistake
    asked = len(stripe.calls); assert allowance(c, ai)["pack"] == [0, 0] and len(stripe.calls) == asked
    # they paid after all, and then the address for "not paid" is opened (the back button): it was paid, so it is counted
    start(c, me); sid = stripe.last(); stripe.pay(sid)
    assert c.post("/api/account/pay/done", json={"ref": ref_of(stripe), "left": True}, headers=me).get_json()["state"] == "paid" and allowance(c, ai)["pack"] == [3, 15]
    # Stripe's page ran out by itself
    start(c, me); stripe.sessions[stripe.last()].update(status="expired")
    assert c.post("/api/account/pay/done", json={"ref": ref_of(stripe)}, headers=me).get_json()["state"] == "gone"


def test_a_payment_that_does_not_match_what_was_sold_is_not_counted(c, stripe):
    me, ai = sign_in(c, "dana@example.com")
    done = lambda: c.post("/api/account/pay/done", json={"ref": ref_of(stripe)}, headers=me).get_json()
    for wrong in ({"amount_total": 100}, {"currency": "eur"}, {"client_reference_id": "u2"}, {"client_reference_id": None}, {"livemode": True}, {"mode": "subscription"}, {"id": "cs_test_someone_elses"}):
        start(c, me); sid = stripe.last(); stripe.pay(sid); stripe.sessions[sid].update(wrong)
        assert done()["state"] == "open" and allowance(c, ai)["pack"] == [0, 0], wrong
        with M.engine().begin() as conn:
            conn.execute(P.purchases.delete())
    for status in ("unpaid", "no_payment_required"):                                   # only "paid" is paid
        start(c, me); stripe.sessions[stripe.last()].update(status="complete", payment_status=status)
        assert done() == {"state": "open", "kind": "pack", "bought": {"pictures": 15, "rooms": 3}, "pack": [0, 0], "plan": None, "back": None}
        with M.engine().begin() as conn:
            conn.execute(P.purchases.delete())
    # a payment page that is not a test one, or not Stripe's, is never handed to the buyer and nothing is kept of it
    stripe.live = True; r = start(c, me); assert r.status_code == 502 and r.get_json() == {"error": "The payment page could not be opened. Try again in a moment."} and rows() == []
    stripe.live = False; stripe.page = "https://checkout.stripe.com.evil.example/pay/"; assert start(c, me).status_code == 502 and rows() == []
    stripe.page = "http://checkout.stripe.com/c/pay/"; assert start(c, me).status_code == 502 and rows() == []


def test_when_stripe_is_down_or_refuses_the_buyer_is_told_plainly(c, stripe):
    me, ai = sign_in(c, "dana@example.com")
    stripe.down = True; r = start(c, me); assert r.status_code == 502 and r.get_json() == {"error": "The payment page could not be reached. Try again in a moment."} and rows() == []
    stripe.down = False
    for status, said in ((401, "opened"), (500, "opened"), (502, "reached")):             # (the last: an answer that is not Stripe's own)
        stripe.broken = status; r = start(c, me); assert r.status_code == 502 and r.get_json() == {"error": "The payment page could not be %s. Try again in a moment." % said} and rows() == [], status
    stripe.broken = None; start(c, me); sid = stripe.last(); stripe.pay(sid); stripe.broken = 500
    assert c.post("/api/account/pay/done", json={"ref": ref_of(stripe)}, headers=me).get_json()["state"] == "open"      # it waits: nothing is lost
    stripe.broken = None
    assert c.post("/api/account/pay/done", json={"ref": ref_of(stripe)}, headers=me).get_json()["state"] == "paid"
    # only so many payment pages an hour for one account
    for _ in range(P.STARTS_AN_HOUR - 1):
        assert start(c, me).status_code == 201
    r = start(c, me); assert r.status_code == 429 and r.get_json() == {"error": "Too many tries. Wait a little and try again."}
    you, _ = sign_in(c, "eve@example.com", ip="203.0.113.9"); assert start(c, you).status_code == 201


def test_deleting_the_account_takes_what_was_left_and_keeps_only_the_record_of_a_payment(c, stripe):
    me, ai = sign_in(c, "dana@example.com")
    start(c, me, back={"p": 1, "r": 1}); stripe.pay(stripe.last()); c.post("/api/account/pay/done", json={"ref": ref_of(stripe)}, headers=me)
    start(c, me)                                                                       # and one never finished
    assert [r.state for r in rows()] == ["paid", "open"] and allowance(c, ai)["pack"] == [3, 15]
    assert c.post("/api/account/delete", json={"confirm": "dana@example.com"}, headers=me).status_code == 200
    (kept,) = rows()
    assert (kept.state, kept.user_id, kept.back, kept.cents, kept.pictures, kept.rooms) == ("paid", None, None, 900, 15, 3)
    with M.engine().connect() as conn:
        left = conn.execute(sa.select(AL.usage.c.pack_rooms, AL.usage.c.pack_pictures).where(AL.usage.c.key == "u:1")).first()
    assert tuple(left) == (0, 0)
    again, ai2 = sign_in(c, "dana@example.com")                                       # the same address signs up again: a new account, with nothing bought
    assert allowance(c, ai2)["pack"] == [0, 0] and c.post("/api/account/pay/done", json={"ref": kept.ref}, headers=again).status_code == 404


def test_a_database_from_before_v58_gains_what_buying_needs(c, stripe):
    me, ai = sign_in(c, "dana@example.com"); assert ask("picture", ai) is None
    with M.engine().begin() as conn:
        conn.execute(sa.text("ALTER TABLE allowance DROP COLUMN pack_rooms")); conn.execute(sa.text("ALTER TABLE allowance DROP COLUMN pack_pictures")); conn.execute(sa.text("DROP TABLE purchases"))
    M._engine = None
    have = sa.inspect(M.engine())
    assert {"pack_rooms", "pack_pictures"} <= {col["name"] for col in have.get_columns("allowance")} and "purchases" in have.get_table_names()
    f = allowance(c, ai); assert (f["rooms"], f["pictures"], f["pack"]) == ([0, 3], [1, 3], [0, 0])      # what was counted before is as it was; nothing bought reads as none
    assert ask("picture", ai) is None and ask("picture", ai) is None and ask("picture", ai)[1] == 402
    start(c, me); stripe.pay(stripe.last())
    assert c.post("/api/account/pay/done", json={"ref": ref_of(stripe)}, headers=me).get_json()["pack"] == [3, 15] and ask("picture", ai) is None and allowance(c, ai)["pack"] == [3, 14]


def test_the_page_is_wired_for_buying():
    app = read("index.html"); acct = read("account.js"); pay = read("ai_beta/pay.py")
    for piece in ('id="payPop"', 'id="payTitle"', 'id="payWhy"', 'id="payPrice"', 'id="payWhat"', 'id="payGo"', 'id="payTest"', 'id="payKeep"', 'id="payMsg"', 'id="acctMoreRow"', 'id="acctMore"',
                  'id="payChoices"', 'id="payPack"', 'id="payPlan"', 'id="planPrice"', 'id="planWhat"', 'id="payHave"', 'id="acctPlan"', 'id="acctManage"'):
        assert app.count(piece) == 1, piece
    assert "Test mode. No real money is taken." in app and "HueQuote never sees your card number." in app
    assert 'id="payPlan" role="radio" aria-checked="false" hidden>' in app and 'id="acctManage" hidden>Manage plan</button>' in app      # the plan's choice and its button are not there until the server says so
    assert "Cancel any time. What you do not use in a month does not carry over." in app
    # the scripts look for the pop-up before they touch it, so a page from before V58 that a browser still holds is left as it was; and one from V58 or V59 has the pack only
    assert "const PAY = !!$('payPop');" in acct and "if (PAY) {" in acct and "if (PAY) $('acctMoreRow').hidden" in acct and "const paidBack = PAY ? " in acct
    assert "const PLAN = PAY && !!$('payPlan') && !!$('acctManage');" in acct and "if (PLAN) {" in acct and "const planBack = PLAN ? " in acct and "what: PLAN ? payPick : 'pack'" in acct
    assert "const sells = () => PAY && !!user && " in acct and "free.who !== 'code'" in acct
    part = acct[acct.index("more rooms and AI pictures (V58)\n"):acct.index("// Change what the account is: its kind")]
    # the page never says it was paid: it asks the server, and only goes to Stripe's pages (or, on a developer's machine, the stand-ins for them)
    assert "api('/pay/start', { what: PLAN ? payPick : 'pack', back:" in part and "api('/pay/done', { ref, left: !ok })" in part and "api('/pay/manage', { back:" in part and "api('/pay/plan')" in part
    assert part.count("location.href = d.url") == 2 and "if (!stripePage(d.url, 'checkout.stripe.com')) throw" in part and "if (!stripePage(d.url, 'billing.stripe.com')) throw" in part
    assert "String(url).indexOf('https://' + host + '/') === 0 || (/^(localhost|127\\.0\\.0\\.1)$/.test(location.hostname) && String(url).indexOf(location.origin + '/') === 0)" in part
    assert part.count("history.replaceState(null, '', location.pathname + location.hash)") == 2                # the address stops saying which payment, or that they were managing a plan
    plain = part.replace("never sees a card", "").replace("no card and no name", "").replace("or its card changed", "")
    for word in ("card", "cvc", "localStorage", "sessionStorage", "document.cookie"):                          # nothing about a card is asked for or kept here, and nothing new is kept in the browser
        assert word not in plain, word
    # a reply that says "none left, more can be had" brings the pop-up up; the request itself goes out and comes back unchanged
    assert "window.fetch = (url, how) => sent(url, how).then((res) => {" in part and "res.clone().json()" in part and "return res;" in part
    assert "call(" not in part and "callWhenFree(" not in part                                                # no AI is asked for anything from here
    # the server side: test keys only, Stripe's own pages only, and no email or name in what it sends
    assert 'k.startswith(("sk_test_", "rk_test_"))' in pay and 'PAGE = "https://checkout.stripe.com/"' in pay and 'PORTAL = "https://billing.stripe.com/"' in pay
    assert "customer_email" not in pay and "u.email" not in pay and "u.name" not in pay
    assert 'sid.startswith("cs_test_")' in pay and pay.count('s.get("livemode") is not False') == 3 and 's.get("livemode") is False' in pay and 'p.get("livemode") is False' in pay
    # what the pages say about it
    privacy = read("privacy.html"); terms = read("terms.html")
    assert "no real money is taken yet" in privacy and "never sees a card number" in privacy and "https://stripe.com/privacy" in privacy and "tied to no account" in privacy
    assert "keeps it and the card for the monthly payments" in privacy and "cancels a monthly plan with Stripe first" in privacy and "Manage plan in My projects" in privacy
    assert "During the test no real money is taken" in terms and "a monthly plan that renews each month until it is cancelled" in terms
    assert "Last updated January 1, 2027." in terms and "Last updated January 1, 2027." in privacy


def test_a_visitor_with_nothing_more_to_gain_free_is_pointed_to_signing_in(c, stripe, monkeypatch):
    monkeypatch.setenv("FREE_ROOMS_ACCOUNT", "1"); monkeypatch.setenv("FREE_PICTURES_ACCOUNT", "1")          # signing in adds no free ones: it is the way to buying
    v = {"X-Real-IP": "198.51.100.8"}
    assert ask("segment", v) is None and ask("picture", v) is None and ask("segment", v) is None              # a room, an AI picture, and that picture's outlines
    assert ask("segment", v) == ("You have used your free room. Sign in to get more.", 402)
    assert ask("picture", v) == ("You have used your free AI picture. Sign in to get more. Colors and floors still change for free.", 402)
    monkeypatch.delenv("STRIPE_KEY")                                                                          # nothing for sale: the words are the old ones
    assert ask("segment", v) == ("You have used your free room. More are coming soon as a paid pack.", 402)
    assert ask("picture", v) == ("You have used your free AI picture. Colors and floors still change for free.", 402)
    assert "/Sign in for \\d+ more|Sign in to get more/.test(text)" in read("account.js")                    # and the page opens the sign-in on either


# ---------------------------------------------------------------- the monthly plan (V60)
def plan_rows():
    with M.engine().connect() as conn:
        return conn.execute(sa.select(P.plans).order_by(P.plans.c.id)).all()


def subscribe(c, stripe, me, **more):
    """Start the plan, pay its first month on the stand-in, and come back. Answers Stripe's name for the plan."""
    r = start(c, me, what="plan", **more); assert r.status_code == 201, r.get_json()
    sub = stripe.pay(stripe.last())
    d = c.post("/api/account/pay/done", json={"ref": ref_of(stripe)}, headers=me).get_json(); assert d["state"] == "paid" and d["kind"] == "plan", d
    return sub


def month_over():
    """As if the month the app knows of has just run out: what it keeps of the plan is moved back in time, so that the
    month ended a minute ago. (At the stand-in, renew() then begins the next month, as Stripe does when one ends.)"""
    with M.engine().begin() as conn:
        for p in conn.execute(sa.select(P.plans)).all():
            step = p.period_end - M.now() + datetime.timedelta(minutes=1)
            conn.execute(P.plans.update().where(P.plans.c.id == p.id).values(period_start=p.period_start - step, period_end=p.period_end - step, checked_at=(p.checked_at - step) if p.checked_at else None))


def test_the_plan_is_started_on_stripes_page_and_counted_when_stripe_says_so(c, stripe):
    me, ai = sign_in(c, "dana@example.com")
    assert allowance(c, ai)["plan"] is None
    r = start(c, me, what="plan", back={"p": 2, "r": 5}); assert r.status_code == 201 and r.get_json()["url"] == "https://checkout.stripe.com/c/pay/" + stripe.last()
    sent = stripe.calls[-1]["data"]; ref = sent["metadata[ref]"]
    assert sent == {"mode": "subscription", "success_url": "https://huequote.com/?paid=" + ref, "cancel_url": "https://huequote.com/?notpaid=" + ref, "client_reference_id": "u1", "metadata[ref]": ref,
                    "line_items[0][quantity]": "1", "line_items[0][price_data][currency]": "usd", "line_items[0][price_data][unit_amount]": "1500",
                    "line_items[0][price_data][recurring][interval]": "month", "subscription_data[metadata][ref]": ref,
                    "line_items[0][price_data][product_data][name]": "HueQuote monthly plan: 30 AI pictures and 6 rooms a month"}
    assert "dana" not in str(sent) and "example.com" not in str(sent)                               # Stripe asks for the email on its own page: the app sends none
    done = lambda: c.post("/api/account/pay/done", json={"ref": ref}, headers=me).get_json()
    assert done()["state"] == "open" and plan_rows() == [] and allowance(c, ai)["plan"] is None       # not on the page's word
    sub = stripe.pay(stripe.last())
    d = done()
    assert d["state"] == "paid" and d["kind"] == "plan" and d["bought"] == {"pictures": 30, "rooms": 6} and d["pack"] == [0, 0] and d["back"] == {"p": 2, "r": 5}
    assert d["plan"]["state"] == "on" and d["plan"]["pictures"] == [30, 30] and d["plan"]["rooms"] == [6, 6] and d["plan"]["ending"] is False and d["plan"]["until"].endswith("Z")
    (p,) = plan_rows()
    assert (p.user_id, p.stripe_sub, p.stripe_customer, p.state, p.cents, p.pictures, p.rooms, p.used_pictures, p.used_rooms, p.ending) == (1, sub, stripe.subs[sub]["customer"], "on", 1500, 30, 6, 0, 0, 0)
    assert 29 <= (p.period_end - p.period_start).days <= 31
    for _ in range(3):                                                                               # asked again: one plan, counted once
        assert done()["state"] == "paid"
    assert len(plan_rows()) == 1 and allowance(c, ai)["plan"] == d["plan"] and allowance(c, ai)["pack"] == [0, 0]
    # one plan for an account
    r = start(c, me, what="plan"); assert r.status_code == 409 and r.get_json() == {"error": "You are already on the monthly plan."}
    assert start(c, me).status_code == 201                                                           # a pack on top is fine


def test_the_order_is_free_then_the_months_then_the_pack(c, stripe):
    me, ai = sign_in(c, "dana@example.com")
    start(c, me); stripe.pay(stripe.last()); c.post("/api/account/pay/done", json={"ref": ref_of(stripe)}, headers=me)      # a pack first, so the order is not the order of buying
    subscribe(c, stripe, me)
    def room():
        assert ask("segment", ai) is None and ask("empty", ai) is None and ask("scan", ai) is None
    def picture():
        assert ask("picture", ai) is None and ask("segment", ai) is None
    seen = lambda: (lambda f: (f["rooms"], f["pictures"], f["plan"]["rooms"], f["plan"]["pictures"], f["pack"]))(allowance(c, ai))
    for _ in range(3):
        room(); picture()
    assert seen() == ([3, 3], [3, 3], [6, 6], [30, 30], [3, 15])                                     # the free ones first
    room(); picture(); assert seen() == ([3, 3], [3, 3], [5, 6], [29, 30], [3, 15])                   # then the month's
    assert ask("picture", ai, status=502) is None and seen()[3] == [29, 30]                           # a request that failed is not counted
    for _ in range(5):
        room()
    for _ in range(29):
        picture()
    assert seen() == ([3, 3], [3, 3], [0, 6], [0, 30], [3, 15])
    room(); picture(); assert seen() == ([3, 3], [3, 3], [0, 6], [0, 30], [2, 14])                    # then the pack
    for _ in range(2):
        room()
    for _ in range(14):
        picture()
    assert ask("segment", ai)[1] == 402 and ask("picture", ai) == ("You are out of AI pictures. Get more to keep going. Colors, floors and your price still work.", 402)
    assert c.post("/api/edit", json={"consent": True}, headers=ai).get_json()["pay"] == "pictures"


def test_a_new_month_starts_the_count_over_and_is_found_when_it_is_needed(c, stripe):
    me, ai = sign_in(c, "dana@example.com")
    sub = subscribe(c, stripe, me)
    for _ in range(3):
        assert ask("picture", ai) is None                                                            # the free ones
    for _ in range(4):
        assert ask("picture", ai) is None                                                            # four of the month's
    assert allowance(c, ai)["plan"]["pictures"] == [26, 30]
    # the month runs out here, and at Stripe the next one has begun: the very next AI picture finds that out by asking, and is the new month's first
    month_over(); stripe.renew(sub); asked = len(stripe.calls)
    assert ask("picture", ai) is None and len(stripe.calls) == asked + 1
    f = allowance(c, ai)["plan"]; (p,) = plan_rows()
    assert f["pictures"] == [29, 30] and f["rooms"] == [6, 6] and f["state"] == "on" and p.period_end > M.now() and (p.used_pictures, p.used_rooms) == (1, 0)
    asked = len(stripe.calls); assert ask("picture", ai) is None and len(stripe.calls) == asked       # nothing to ask while the month it knows of is running
    # unused ones do not carry over, and a pack is not touched while the plan is being asked about
    start(c, me); stripe.pay(stripe.last()); c.post("/api/account/pay/done", json={"ref": ref_of(stripe)}, headers=me)
    month_over(); stripe.renew(sub)
    assert ask("picture", ai) is None
    f = allowance(c, ai); assert f["plan"]["pictures"] == [29, 30] and f["pack"] == [3, 15]
    # the month has run out here but Stripe cannot be reached: nothing of the month's is handed out on a guess; the pack carries on, and the plan is asked about again a minute later
    month_over(); stripe.renew(sub); stripe.down = True
    assert ask("picture", ai) is None and allowance(c, ai)["pack"] == [3, 14] and allowance(c, ai)["plan"]["pictures"] == [0, 30]
    stripe.down = False; assert ask("picture", ai) is None and allowance(c, ai)["pack"] == [3, 13]    # within the minute: not asked again yet
    with M.engine().begin() as conn:
        conn.execute(P.plans.update().values(checked_at=M.now() - datetime.timedelta(seconds=61)))
    assert ask("picture", ai) is None
    f = allowance(c, ai); assert f["plan"]["pictures"] == [29, 30] and f["pack"] == [3, 13]
    # reading the allowance asks about the plan too, but only every few minutes while its month is running
    asked = len(stripe.calls); allowance(c, ai); allowance(c, ai); assert len(stripe.calls) == asked
    with M.engine().begin() as conn:
        conn.execute(P.plans.update().values(checked_at=M.now() - datetime.timedelta(seconds=P.ASK_EVERY + 1)))
    allowance(c, ai); allowance(c, ai); assert len(stripe.calls) == asked + 1


def test_a_payment_owed_pauses_the_months_and_paying_brings_them_back(c, stripe):
    me, ai = sign_in(c, "dana@example.com")
    sub = subscribe(c, stripe, me)
    for _ in range(3):
        assert ask("picture", ai) is None
    month_over(); stripe.renew(sub); stripe.fail(sub)                                             # the next month began, but its payment did not go through
    assert ask("picture", ai) == ("You are out of AI pictures. Get more to keep going. Colors, floors and your price still work.", 402)
    f = allowance(c, ai)["plan"]; assert f["state"] == "late" and f["pictures"] == [0, 30] and f["rooms"] == [0, 6]
    assert start(c, me, what="plan").status_code == 409                                              # it is still their plan: a second one is not sold
    start(c, me); stripe.pay(stripe.last()); c.post("/api/account/pay/done", json={"ref": ref_of(stripe)}, headers=me)
    assert ask("picture", ai) is None and allowance(c, ai)["pack"] == [3, 14]                         # a pack still works
    stripe.recover(sub)
    with M.engine().begin() as conn:
        conn.execute(P.plans.update().values(checked_at=M.now() - datetime.timedelta(seconds=61)))
    assert ask("picture", ai) is None
    f = allowance(c, ai); assert f["plan"]["state"] == "on" and f["plan"]["pictures"] == [29, 30] and f["pack"] == [3, 14]
    # Stripe gives up collecting: the plan ends, and the account can start another
    month_over(); stripe.renew(sub); stripe.end(sub)
    assert ask("picture", ai) is None and allowance(c, ai)["pack"] == [3, 13] and allowance(c, ai)["plan"] is None
    (p,) = plan_rows(); assert p.state == "ended" and p.ended_at is not None
    assert start(c, me, what="plan").status_code == 201


def test_cancelling_is_done_on_stripes_page_and_runs_to_the_end_of_the_paid_month(c, stripe):
    me, ai = sign_in(c, "dana@example.com")
    r = c.post("/api/account/pay/manage", json={}, headers=me); assert r.status_code == 404 and r.get_json() == {"error": "You are not on the monthly plan"}
    assert c.post("/api/account/pay/manage", json={}).status_code == 401
    assert c.post("/api/account/pay/plan", headers=me).get_json() == {"plan": None, "pack": [0, 0], "had": False}
    sub = subscribe(c, stripe, me)
    r = c.post("/api/account/pay/manage", json={"back": {"p": 2, "r": 5}}, headers={**me, "Origin": "https://huequote.com"}); d = r.get_json()
    assert r.status_code == 201 and list(d) == ["url"] and d["url"].startswith("https://billing.stripe.com/p/session/bps_")
    call = stripe.calls[-1]
    assert (call["method"], call["url"]) == ("POST", "https://api.stripe.com/v1/billing_portal/sessions") and call["data"] == {"customer": stripe.subs[sub]["customer"], "return_url": "https://huequote.com/?plan=back&p=2&r=5"}
    c.post("/api/account/pay/manage", json={}, headers=me); assert stripe.calls[-1]["data"]["return_url"] == "https://huequote.com/?plan=back"
    # the page is not set up at Stripe yet, or is not Stripe's: the buyer is told, and sent nowhere
    stripe.portal_ready = False; r = c.post("/api/account/pay/manage", json={}, headers=me)
    assert r.status_code == 502 and r.get_json() == {"error": "The page for managing your plan could not be opened. Try again in a moment."}
    stripe.portal_ready = True; stripe.portal = "https://billing.stripe.com.evil.example/"; assert c.post("/api/account/pay/manage", json={}, headers=me).status_code == 502
    stripe.portal = "https://billing.stripe.com/p/session/"
    # they cancel there: back on the app it says the plan ends with the month, and the month's are theirs until then
    stripe.cancel_later(sub)
    d = c.post("/api/account/pay/plan", headers=me).get_json(); assert d["had"] is True and d["plan"]["ending"] is True and d["plan"]["state"] == "on" and d["plan"]["pictures"] == [30, 30]
    for _ in range(4):
        assert ask("picture", ai) is None
    assert allowance(c, ai)["plan"]["pictures"] == [29, 30]
    stripe.cancel_later(sub, False)                                                                  # they change their mind there
    assert c.post("/api/account/pay/plan", headers=me).get_json()["plan"]["ending"] is False
    stripe.cancel_later(sub); month_over(); stripe.end(sub)                                        # and cancel again; the paid month runs out
    assert ask("picture", ai)[1] == 402 and allowance(c, ai)["plan"] is None and plan_rows()[0].state == "ended"
    assert c.post("/api/account/pay/manage", json={}, headers=me).status_code == 404
    # a plan Stripe no longer has at all (a simulation finished in the sandbox) has ended too
    sub = subscribe(c, stripe, me); stripe.forget(sub)
    assert c.post("/api/account/pay/plan", headers=me).get_json() == {"plan": None, "pack": [0, 0], "had": True}


def test_a_plan_that_is_not_what_was_sold_is_not_started(c, stripe):
    me, ai = sign_in(c, "dana@example.com")
    done = lambda: c.post("/api/account/pay/done", json={"ref": ref_of(stripe)}, headers=me).get_json()
    def wrong(change):
        start(c, me, what="plan"); sid = stripe.last(); sub = stripe.pay(sid); change(stripe.sessions[sid], stripe.subs[sub], sub)
        got = done(); assert got["state"] == "open" and got["plan"] is None and plan_rows() == [], got
        with M.engine().begin() as conn:
            conn.execute(P.purchases.delete())
    wrong(lambda s, p, sub: s.update(amount_total=100))
    wrong(lambda s, p, sub: s.update(mode="payment"))
    wrong(lambda s, p, sub: s.update(livemode=True))
    wrong(lambda s, p, sub: s.update(subscription=None))
    wrong(lambda s, p, sub: s.update(subscription="sub_someone_elses"))
    wrong(lambda s, p, sub: s.update(customer=None))
    wrong(lambda s, p, sub: p.update(livemode=True))
    wrong(lambda s, p, sub: p.update(status="incomplete"))
    wrong(lambda s, p, sub: p.update(customer="cus_other"))
    wrong(lambda s, p, sub: p.update(metadata={}))
    wrong(lambda s, p, sub: p.update(metadata={"ref": "another-payments-reference"}))
    wrong(lambda s, p, sub: p["items"]["data"][0]["price"].update(unit_amount=100))
    wrong(lambda s, p, sub: p["items"]["data"][0]["price"].update(currency="eur"))
    wrong(lambda s, p, sub: p["items"]["data"][0]["price"]["recurring"].update(interval="year"))
    wrong(lambda s, p, sub: p["items"]["data"][0]["price"]["recurring"].update(interval_count=3))
    wrong(lambda s, p, sub: p["items"]["data"][0].update(current_period_end=None))
    # a pack's payment page cannot start a plan, and a plan's cannot add a pack
    start(c, me); sid = stripe.last(); stripe.pay(sid); stripe.sessions[sid].update(mode="subscription")
    assert done()["state"] == "open" and allowance(c, ai)["pack"] == [0, 0] and plan_rows() == []
    # the month as Stripe used to give it, on the plan itself, is read too
    with M.engine().begin() as conn:
        conn.execute(P.purchases.delete())
    start(c, me, what="plan"); sub = stripe.pay(stripe.last()); i = stripe.subs[sub]["items"]["data"][0]
    stripe.subs[sub].update(current_period_start=i.pop("current_period_start"), current_period_end=i.pop("current_period_end"))
    assert done()["state"] == "paid" and len(plan_rows()) == 1 and allowance(c, ai)["plan"]["pictures"] == [30, 30]


def test_two_payment_pages_for_the_plan_cannot_both_be_paid(c, stripe):
    me, ai = sign_in(c, "dana@example.com")
    start(c, me, what="plan"); first = stripe.last()
    assert start(c, me, what="plan").status_code == 201 and stripe.sessions[first]["status"] == "expired"      # the first is closed at Stripe before a second is opened
    with pytest.raises(AssertionError):
        stripe.pay(first)
    # the first was paid in another tab after all: that is their plan, and no second page is opened
    second = stripe.last(); stripe.pay(second)
    r = start(c, me, what="plan"); assert r.status_code == 409 and r.get_json() == {"error": "You are already on the monthly plan."} and len(plan_rows()) == 1
    # a pack's open payment page is left alone by all this
    you, _ = sign_in(c, "eve@example.com", ip="203.0.113.9")
    start(c, you); pack = stripe.last(); assert start(c, you, what="plan").status_code == 201 and stripe.sessions[pack]["status"] == "open"


def test_deleting_the_account_cancels_the_plan_at_stripe_first(c, stripe):
    me, ai = sign_in(c, "dana@example.com")
    sub = subscribe(c, stripe, me)
    stripe.down = True                                                                               # Stripe cannot be reached: nobody is left being charged, so the account stays
    r = c.post("/api/account/delete", json={"confirm": "dana@example.com"}, headers=me)
    assert r.status_code == 502 and r.get_json() == {"error": "Your monthly plan could not be cancelled just now, so your account was not deleted. Try again in a minute."}
    assert c.get("/api/account/me", headers=me).status_code == 200 and plan_rows()[0].state == "on" and stripe.subs[sub]["status"] == "active"
    stripe.down = False
    assert c.post("/api/account/delete", json={"confirm": "dana@example.com"}, headers=me).status_code == 200
    (p,) = plan_rows()
    assert stripe.subs[sub]["status"] == "canceled" and (p.state, p.user_id, p.stripe_sub) == ("ended", None, sub) and p.ended_at is not None      # cancelled there, and the record stays, tied to no account
    assert [r.state for r in rows()] == ["paid"] and rows()[0].user_id is None
    # a plan that had already ended at Stripe, or that Stripe no longer has, does not stand in the way
    for gone in (stripe.end, stripe.forget):
        you, _ = sign_in(c, "eve@example.com", ip="203.0.113.9"); sub = subscribe(c, stripe, you); gone(sub)
        assert c.post("/api/account/delete", json={"confirm": "eve@example.com"}, headers=you).status_code == 200
    # the same address signs up again: a new account, with no plan
    again, ai2 = sign_in(c, "dana@example.com"); assert allowance(c, ai2)["plan"] is None and start(c, again, what="plan").status_code == 201


def test_a_database_from_before_v60_gains_the_plans_table(c, stripe):
    me, ai = sign_in(c, "dana@example.com")
    start(c, me); stripe.pay(stripe.last()); c.post("/api/account/pay/done", json={"ref": ref_of(stripe)}, headers=me)
    with M.engine().begin() as conn:
        conn.execute(sa.text("DROP TABLE plans"))
    M._engine = None
    assert "plans" in sa.inspect(M.engine()).get_table_names()
    f = allowance(c, ai); assert f["pack"] == [3, 15] and f["plan"] is None                          # what was bought before stands
    subscribe(c, stripe, me); assert allowance(c, ai)["plan"]["pictures"] == [30, 30]


def test_the_owner_page_is_told_what_has_been_sold(c, stripe, monkeypatch):
    OWNER = {"Authorization": "Bearer owner-password-123"}
    seen = lambda: c.get("/api/match/admin/pay", headers=OWNER).get_json()
    assert c.get("/api/match/admin/pay").status_code == 401 and c.get("/api/match/admin/pay", headers={"Authorization": "Bearer not-the-password"}).status_code == 401      # the owner's password, as for the rest of that page
    empty = {"state": "test", "packs": {"sold": 0, "cents": 0}, "plans": {"started": 0, "cents": 0, "on": 0, "ending": 0, "late": 0, "ended": 0}, "unfinished": 0, "left": {"rooms": 0, "pictures": 0}}
    assert seen() == empty
    me, ai = sign_in(c, "dana@example.com"); you, ai2 = sign_in(c, "eve@example.com", ip="203.0.113.9")
    for who in (me, me, you):                                                                        # three packs
        start(c, who); stripe.pay(stripe.last()); c.post("/api/account/pay/done", json={"ref": ref_of(stripe)}, headers=who)
    start(c, me)                                                                                     # a payment page left open
    start(c, you); c.post("/api/account/pay/done", json={"ref": ref_of(stripe), "left": True}, headers=you)      # and one they came back from without paying
    for _ in range(3):
        assert ask("picture", ai) is None
    assert ask("picture", ai) is None and ask("segment", ai) is None                                 # one AI picture out of a pack
    one = subscribe(c, stripe, me); two = subscribe(c, stripe, you)
    assert seen() == {"state": "test", "packs": {"sold": 3, "cents": 2700}, "plans": {"started": 2, "cents": 3000, "on": 2, "ending": 0, "late": 0, "ended": 0}, "unfinished": 2, "left": {"rooms": 9, "pictures": 44}}
    stripe.cancel_later(one); c.post("/api/account/pay/plan", headers=me); stripe.fail(two); c.post("/api/account/pay/plan", headers=you)
    assert seen()["plans"] == {"started": 2, "cents": 3000, "on": 1, "ending": 1, "late": 1, "ended": 0}
    stripe.end(two); c.post("/api/account/pay/plan", headers=you)
    assert seen()["plans"] == {"started": 2, "cents": 3000, "on": 1, "ending": 1, "late": 0, "ended": 1}
    assert c.post("/api/account/delete", json={"confirm": "dana@example.com"}, headers=me).status_code == 200      # an account that goes: its payments still count as sold, what it had left does not
    d = seen(); assert d["packs"] == {"sold": 3, "cents": 2700} and d["plans"] == {"started": 2, "cents": 3000, "on": 0, "ending": 0, "late": 0, "ended": 2} and d["unfinished"] == 1 and d["left"] == {"rooms": 3, "pictures": 15}
    assert "example.com" not in c.get("/api/match/admin/pay", headers=OWNER).get_data(as_text=True)      # counts and sums only: nobody is named
    monkeypatch.delenv("STRIPE_KEY"); assert seen()["state"] == "off" and seen()["packs"]["sold"] == 3
