"""Checks for pros joining (V62): a business account asks to be listed, the owner approves or declines, and only an
approved business is shown to homeowners. On a throwaway database, with the email service stood in for
(tests/conftest.py). The form and the owner page are walked through in a real browser by tests/browser_join.py."""
import os, sys, time
import pytest
import sqlalchemy as sa

os.environ.setdefault("BETA_ACCESS_TOKEN", "t" * 32)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ai_beta import app as A
from ai_beta import match as M
from ai_beta import accounts as AC
from ai_beta import join as J

CLIENT = "1234-test.apps.googleusercontent.com"
CODE = {"Authorization": "Bearer " + "t" * 32}
OWNER = {"Authorization": "Bearer owner-password-123"}
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
read = lambda name: open(os.path.join(HERE, name), encoding="utf-8").read()
FORM = {"business": "Cedar Lane Painting", "contact": "Sam Cedar", "phone": "609-555-0110", "email": "office@cedarlane.test", "trade": "painter", "zips": "08520, 08512", "towns": "East Windsor, Cranbury",
        "reg_no": "13VH01234500", "insured": True}


@pytest.fixture
def c(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(tmp_path / "join.db"))
    monkeypatch.setenv("BETA_ACCESS_TOKEN", "t" * 32); monkeypatch.setenv("ADMIN_PASSWORD", "owner-password-123"); monkeypatch.setenv("GOOGLE_CLIENT_ID", CLIENT)
    monkeypatch.setenv("EMAIL_KEY", "re_test_key"); monkeypatch.setenv("EMAIL_FROM", "HueQuote <hello@huequote.test>")
    for name in ("OWNER_EMAIL", "SITE_URL", "FREE_USE", "STRIPE_KEY", "GOOGLE_PLACES_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(AC, "google_claims", lambda cred: {"aud": CLIENT, "iss": "https://accounts.google.com", "exp": str(int(time.time()) + 600), "email": cred, "email_verified": "true", "sub": "g-" + cred, "given_name": "Sam"})
    M._engine = None; M._fails.clear(); AC._asks.clear()
    yield A.app.test_client()
    M._engine = None


def sign_in(c, email, kind="pro"):
    token = c.post("/api/account/google", json={"credential": email, "kind": kind}).get_json()["session"]
    return {"X-Account": token}


def listing(c, me):
    return c.get("/api/account/me", headers=me).get_json()["listing"]


def shown(c, zip_code="08520", trade="painter"):
    """The businesses a homeowner in that zip code is offered for that trade (the owner's own pros only: no Google list here)."""
    return [p["business"] for p in c.get("/api/match/painters?zip=%s&trade=%s" % (zip_code, trade), headers=CODE).get_json()["painters"]]


def waiting(c):
    return c.get("/api/match/admin/joins", headers=OWNER).get_json()["joins"]


def decide(c, lid, approve, note=""):
    return c.post("/api/match/admin/joins/%d" % lid, json={"approve": approve, "note": note}, headers=OWNER)


def pros(c):
    return c.get("/api/match/admin/painters", headers=OWNER).get_json()["painters"]


def test_a_business_account_asks_and_is_not_shown_until_the_owner_says_yes(c, outbox):
    me = sign_in(c, "sam@cedarlane.test")
    assert listing(c, me) == {"state": "none"}
    r = c.post("/api/account/listing", json=FORM, headers=me); d = r.get_json()["listing"]
    assert r.status_code == 200 and d["state"] == "asked" and d["note"] == "" and d["asked"].endswith("Z")
    assert d["form"] == {"business": "Cedar Lane Painting", "contact": "Sam Cedar", "phone": "(609) 555-0110", "email": "office@cedarlane.test", "trade": "painter", "zips": ["08520", "08512"],
                         "towns": ["East Windsor", "Cranbury"], "reg_no": "13VH01234500", "insured": True}
    assert listing(c, me) == d and shown(c) == [] and pros(c) == []                                  # asked is not listed: homeowners see nothing, and it is not on the owner's list of pros yet
    # the owner is told by email, with no way to reach the business in it, and sees the ask on the owner page
    (mail,) = outbox
    assert (mail["to"], mail["subject"]) == ("hello@huequote.test", "A pro asked to be listed: Cedar Lane Painting")
    assert "Cedar Lane Painting, a painter, asked to be listed for leads." in mail["text"] and "They cover 2 zip codes: 08520, 08512." in mail["text"] and "https://huequote.com/admin.html" in mail["text"]
    assert "609" not in mail["text"] + mail["html"] and "cedarlane.test" not in mail["text"] + mail["html"] and "13VH" not in mail["text"] + mail["html"]
    (w,) = waiting(c)
    assert w["state"] == "asked" and w["form"] == d["form"] and w["account"] == "sam@cedarlane.test" and w["again"] is False
    # yes: it is one of the owner's pros now, Verified, with job alerts by email, and homeowners in its zip codes who need its trade are offered it
    r = decide(c, w["id"], True); assert r.status_code == 200 and r.get_json()["join"]["state"] == "listed" and waiting(c) == []
    (p,) = pros(c)
    assert (p["business"], p["trade"], p["verified"], p["active"], p["alerts"], p["zips"], p["towns"], p["reg_no"], p["insured"], p["phone"], p["email"], p["contact"]) == (
        "Cedar Lane Painting", "painter", True, True, "email", ["08520", "08512"], ["East Windsor", "Cranbury"], "13VH01234500", False, "(609) 555-0110", "office@cedarlane.test", "Sam Cedar")
    assert shown(c) == ["Cedar Lane Painting"] and shown(c, "08512") == ["Cedar Lane Painting"] and shown(c, "08540") == [] and shown(c, trade="flooring") == [] and shown(c, trade="general") == []
    assert listing(c, me)["state"] == "listed" and listing(c, me)["form"] == d["form"]
    told = outbox[-1]
    assert len(outbox) == 2 and (told["to"], told["subject"]) == ("sam@cedarlane.test", "Cedar Lane Painting is listed on HueQuote")
    assert "Hi Sam Cedar, Cedar Lane Painting is now listed on HueQuote as a painter." in told["text"] and "When one does, we email you the job at this address." in told["text"]
    assert "You told us you are insured. To have “Insurance on file” shown to homeowners, reply to this email with your certificate of insurance." in told["text"]
    assert decide(c, w["id"], True).status_code == 409                                               # decided once


def test_what_is_asked_of_a_business_and_who_may_ask(c, outbox):
    assert c.post("/api/account/listing", json=FORM).status_code == 401
    home = sign_in(c, "dana@example.com", kind="home")
    r = c.post("/api/account/listing", json=FORM, headers=home); assert r.status_code == 403 and r.get_json() == {"error": "Only a business account can be listed"}
    assert c.get("/api/account/me", headers=home).get_json()["listing"] is None
    me = sign_in(c, "sam@cedarlane.test")
    for change, said in (({"business": ""}, "Business name is needed"), ({"trade": "roofer"}, "Choose your trade"), ({"trade": None}, "Choose your trade"), ({"zips": ""}, "Add the zip codes you cover"),
                         ({"zips": "08520, 1234"}, "Enter a 5-digit zip code"), ({"reg_no": " "}, "Registration number is needed"), ({"phone": "", "email": ""}, "Add a phone number or an email address"),
                         ({"phone": "555-0110"}, "Enter a 10-digit phone number"), ({"towns": "Princeton, call 609-555-0110"}, "Towns are names only, such as Princeton"),
                         ({"towns": "cedarlane.test/deals"}, "Towns are names only, such as Princeton"), ({"towns": "x" * 41}, "Town is too long"), ({"email": "office at cedar"}, "That email address does not look right"), ({"business": "x" * 61}, "Business name is too long")):
        r = c.post("/api/account/listing", json={**FORM, **change}, headers=me); assert r.status_code == 422 and r.get_json() == {"error": said}, change
    assert listing(c, me) == {"state": "none"} and outbox == []
    # insured is the business's own yes or no; towns are optional; a phone or an email alone is enough
    d = c.post("/api/account/listing", json={**FORM, "insured": "yes", "towns": "", "email": "", "contact": ""}, headers=me).get_json()["listing"]
    assert d["state"] == "asked" and d["form"]["insured"] is False and d["form"]["towns"] == [] and d["form"]["email"] == ""
    d = c.post("/api/account/listing", json={**FORM, "towns": "St. Paul, O’Fallon, Winston-Salem, West Windsor, Peña Blanca"}, headers=me).get_json()["listing"]      # names of every shape are fine
    assert d["form"]["towns"] == ["St. Paul", "O’Fallon", "Winston-Salem", "West Windsor", "Peña Blanca"]
    c.post("/api/account/listing", json={**FORM, "insured": "yes", "towns": "", "email": "", "contact": ""}, headers=me)
    # the owner's side needs the owner's password
    assert c.get("/api/match/admin/joins").status_code == 401 and c.post("/api/match/admin/joins/1", json={"approve": True}).status_code == 401 and listing(c, me)["state"] == "asked"
    assert decide(c, 99, True).status_code == 409
    # with no email of its own on the form, job emails go to the account's address
    decide(c, waiting(c)[0]["id"], True); assert pros(c)[0]["email"] == "sam@cedarlane.test" and pros(c)[0]["alerts"] == "email"


def test_a_listed_business_changes_its_area_at_once_but_a_new_name_trade_or_number_goes_back_to_the_owner(c, outbox):
    me = sign_in(c, "sam@cedarlane.test")
    c.post("/api/account/listing", json=FORM, headers=me); decide(c, waiting(c)[0]["id"], True); n = len(outbox)
    d = c.post("/api/account/listing", json={**FORM, "zips": "08520, 08540", "towns": "East Windsor, Princeton", "phone": "609-555-0199", "insured": False}, headers=me).get_json()["listing"]
    assert d["state"] == "listed" and d["form"]["zips"] == ["08520", "08540"] and shown(c, "08540") == ["Cedar Lane Painting"] and shown(c, "08512") == []
    (p,) = pros(c); assert (p["towns"], p["phone"], p["insured"], p["verified"]) == (["East Windsor", "Princeton"], "(609) 555-0199", False, True) and waiting(c) == [] and len(outbox) == n
    assert d["form"]["insured"] is False and c.post("/api/account/listing", json=FORM, headers=me).get_json()["listing"]["form"]["insured"] is True and shown(c, "08512") == ["Cedar Lane Painting"]
    for change in ({"business": "Cedar Lane Painting LLC"}, {"trade": "general"}, {"reg_no": "13VH09999900"}):
        d = c.post("/api/account/listing", json={**FORM, **change}, headers=me).get_json()["listing"]
        assert d["state"] == "asked" and shown(c) == [] and shown(c, trade="general") == [], change          # off the list until the owner has looked
        (w,) = waiting(c); assert w["again"] is True and w["form"][list(change)[0]] == list(change.values())[0]
        assert decide(c, w["id"], True).status_code == 200
        (p,) = pros(c); assert p["verified"] is True and p[list(change)[0]] == list(change.values())[0]       # the same place on the owner's list, not a second one
        c.post("/api/account/listing", json=FORM, headers=me); decide(c, waiting(c)[0]["id"], True)           # and back to how it was
    assert shown(c) == ["Cedar Lane Painting"] and len(pros(c)) == 1
    # the owner is emailed about one business's asks at most once an hour
    asks = [m for m in outbox if m["subject"].startswith("A pro asked to be listed")]
    assert len(asks) == 1
    with M.engine().begin() as conn:
        conn.execute(J.listings.update().values(told_at=M.now() - __import__("datetime").timedelta(seconds=J.TOLD_EVERY + 1)))
    c.post("/api/account/listing", json={**FORM, "trade": "flooring"}, headers=me)
    again = [m for m in outbox if m["subject"].startswith("A pro asked to be listed")][-1]
    assert "Cedar Lane Painting, a flooring company, asked to be listed for leads again, with changes." in again["text"]


def test_pausing_and_resuming_is_the_businesss_own(c, outbox):
    me = sign_in(c, "sam@cedarlane.test")
    pause = lambda on: c.post("/api/account/listing/pause", json={"paused": on}, headers=me)
    assert pause(True).status_code == 409                                                            # nothing to pause yet
    c.post("/api/account/listing", json=FORM, headers=me); assert pause(True).status_code == 409 and c.post("/api/account/listing/pause", json={"paused": True}).status_code == 401
    decide(c, waiting(c)[0]["id"], True)
    r = pause(True); assert r.status_code == 200 and r.get_json()["listing"]["state"] == "paused" and shown(c) == [] and pros(c)[0]["active"] is False and pros(c)[0]["verified"] is True
    r = pause(False); assert r.get_json()["listing"]["state"] == "listed" and shown(c) == ["Cedar Lane Painting"]
    # the owner takes it off the list (Verified off, on the owner page as for any pro): the business sees that its listing is off, and cannot put itself back
    pid = pros(c)[0]["id"]; assert c.put("/api/match/admin/painters/%d" % pid, json={"verified": False}, headers=OWNER).status_code == 200
    assert listing(c, me)["state"] == "off" and shown(c) == [] and pause(False).status_code == 409 and pause(True).status_code == 409
    c.put("/api/match/admin/painters/%d" % pid, json={"verified": True, "active": False}, headers=OWNER)      # or Active off
    assert listing(c, me)["state"] == "off" and pause(False).status_code == 409 and shown(c) == []
    c.put("/api/match/admin/painters/%d" % pid, json={"active": True, "zips": "08520, 08512, 08691"}, headers=OWNER)      # back on, with a zip code the owner added
    assert listing(c, me)["state"] == "listed" and listing(c, me)["form"]["zips"] == ["08520", "08512", "08691"] and shown(c, "08691") == ["Cedar Lane Painting"]


def test_a_no_comes_with_the_owners_note_and_the_business_can_ask_again(c, outbox):
    me = sign_in(c, "sam@cedarlane.test")
    c.post("/api/account/listing", json=FORM, headers=me)
    r = decide(c, waiting(c)[0]["id"], False, "That registration number did not come up. Send the one on your state card.")
    assert r.status_code == 200 and r.get_json()["join"]["state"] == "declined" and waiting(c) == [] and shown(c) == [] and pros(c) == []
    d = listing(c, me); assert d["state"] == "declined" and d["note"] == "That registration number did not come up. Send the one on your state card." and d["form"]["business"] == "Cedar Lane Painting"
    told = outbox[-1]
    assert (told["to"], told["subject"]) == ("sam@cedarlane.test", "About your HueQuote listing") and "Cedar Lane Painting was not listed on HueQuote this time." in told["text"]
    assert "The note from HueQuote: That registration number did not come up." in told["text"] and "You can change what you sent and ask again from your dashboard." in told["text"]
    d = c.post("/api/account/listing", json={**FORM, "reg_no": "13VH07654300"}, headers=me).get_json()["listing"]
    assert d["state"] == "asked" and d["note"] == "" and waiting(c)[0]["form"]["reg_no"] == "13VH07654300"
    decide(c, waiting(c)[0]["id"], True); assert shown(c) == ["Cedar Lane Painting"] and len(pros(c)) == 1
    # a listed business the owner then says no to on a change is off the list
    c.post("/api/account/listing", json={**FORM, "trade": "general"}, headers=me); decide(c, waiting(c)[0]["id"], False, "")
    assert listing(c, me)["state"] == "declined" and shown(c) == [] and shown(c, trade="general") == [] and pros(c)[0]["verified"] is False
    assert "The note from HueQuote" not in outbox[-1]["text"]                                       # no note, no line for one


def test_no_longer_a_business_account_or_no_longer_an_account(c, outbox):
    me = sign_in(c, "sam@cedarlane.test")
    c.post("/api/account/listing", json=FORM, headers=me); decide(c, waiting(c)[0]["id"], True); assert shown(c) == ["Cedar Lane Painting"]
    # made a home account: the listing rests, and a home account has none to see
    assert c.post("/api/account/me", json={"kind": "home"}, headers=me).status_code == 200
    assert shown(c) == [] and c.get("/api/account/me", headers=me).get_json()["listing"] is None and c.post("/api/account/listing", json=FORM, headers=me).status_code == 403
    assert c.post("/api/account/listing/pause", json={"paused": False}, headers=me).status_code == 409
    # a business account again: it is paused, and resumes when the business says so
    c.post("/api/account/me", json={"kind": "pro"}, headers=me); assert listing(c, me)["state"] == "paused" and shown(c) == []
    assert c.post("/api/account/listing/pause", json={"paused": False}, headers=me).get_json()["listing"]["state"] == "listed" and shown(c) == ["Cedar Lane Painting"]
    # the account is deleted: off the list, how to reach it is cleared, the ask is gone; the name stays for the requests it answered
    assert c.post("/api/account/delete", json={"confirm": "sam@cedarlane.test"}, headers=me).status_code == 200
    (p,) = pros(c)
    assert shown(c) == [] and (p["business"], p["verified"], p["active"], p["contact"], p["phone"], p["email"], p["reg_no"], p["alerts"]) == ("Cedar Lane Painting", False, False, "", "", "", "", "none")
    with M.engine().connect() as conn:
        assert conn.execute(sa.select(J.listings)).all() == []
    again = sign_in(c, "sam@cedarlane.test"); assert listing(c, again) == {"state": "none"}           # the same address signs up again: a new account, with nothing asked


def test_insurance_on_file_is_the_owners_tick_and_never_the_businesss_own(c, outbox):
    """Homeowners are shown "Insurance on file" for a pro whose row has the tick. A business's yes does not make it; its no takes it off."""
    tick = lambda: c.get("/api/match/painters?zip=08520&trade=painter", headers=CODE).get_json()["painters"][0]["insured"]
    me = sign_in(c, "sam@cedarlane.test")
    c.post("/api/account/listing", json=FORM, headers=me); assert waiting(c)[0]["form"]["insured"] is True      # the owner is shown what it said
    decide(c, waiting(c)[0]["id"], True); assert tick() is False and listing(c, me)["form"]["insured"] is True
    pid = pros(c)[0]["id"]; c.put("/api/match/admin/painters/%d" % pid, json={"insured": True}, headers=OWNER); assert tick() is True      # the owner has the certificate
    c.post("/api/account/listing", json={**FORM, "zips": "08520"}, headers=me); assert tick() is True and listing(c, me)["form"]["insured"] is True       # a change of area leaves the tick
    n = len(outbox); c.post("/api/account/listing", json={**FORM, "reg_no": "13VH07654300"}, headers=me); decide(c, waiting(c)[0]["id"], True); assert tick() is True      # and so does a new approval
    assert outbox[-1]["subject"] == "Cedar Lane Painting is listed on HueQuote" and "certificate" not in outbox[-1]["text"] and len(outbox) == n + 1      # it is on file: the email does not ask for it again (and the owner is not emailed twice in an hour)
    c.post("/api/account/listing", json={**FORM, "reg_no": "13VH07654300", "insured": False}, headers=me); assert tick() is False and listing(c, me)["state"] == "listed"      # it says no: off at once
    c.post("/api/account/listing", json={**FORM, "reg_no": "13VH07654300"}, headers=me); assert tick() is False      # and a yes again does not put it back
    # a business that says it is not insured is not asked for a certificate
    other = sign_in(c, "lee@example.com"); c.post("/api/account/listing", json={**FORM, "business": "Lee Floors", "trade": "flooring", "insured": False}, headers=other); decide(c, waiting(c)[0]["id"], True)
    assert outbox[-1]["subject"] == "Lee Floors is listed on HueQuote" and "certificate" not in outbox[-1]["text"]


def test_a_pro_the_owner_added_by_hand_is_as_it_was(c, outbox):
    r = c.post("/api/match/admin/painters", json={"business": "Quiet Painters", "zips": "08520", "towns": "East Windsor", "verified": True, "email": "quiet@example.com", "alerts": "email"}, headers=OWNER)
    assert r.status_code == 201 and shown(c) == ["Quiet Painters"] and waiting(c) == []
    me = sign_in(c, "sam@cedarlane.test"); c.post("/api/account/listing", json=FORM, headers=me); decide(c, waiting(c)[0]["id"], True)
    assert shown(c) == ["Quiet Painters", "Cedar Lane Painting"] and [p["business"] for p in pros(c)] == ["Cedar Lane Painting", "Quiet Painters"]


def test_a_database_from_before_v62_gains_the_table(c):
    me = sign_in(c, "sam@cedarlane.test")
    with M.engine().begin() as conn:
        conn.execute(sa.text("DROP TABLE listings"))
    M._engine = None
    assert "listings" in sa.inspect(M.engine()).get_table_names() and listing(c, me) == {"state": "none"}
    assert c.post("/api/account/listing", json=FORM, headers=me).get_json()["listing"]["state"] == "asked"


def test_the_pages_are_wired_for_it():
    page, pro, acct, admin = read("index.html"), read("pro.js"), read("account.js"), read("admin.html")
    for part in ('<section id="dashLeads" aria-labelledby="leadsTitle" hidden>', 'id="leadJoin"', 'id="leadPause"', '<div class="pop" id="joinPop" role="dialog" aria-modal="true" aria-labelledby="joinTitle" hidden>',
                 'data-trade="painter">Painting</button>', 'data-trade="flooring">Flooring</button>', 'data-trade="general">General contractor</button>', 'id="joinAgain" hidden>', "Joining is free.",
                 "Homeowners are shown “Insurance on file” once HueQuote has your certificate."):
        assert part in page, part
    assert page.index('id="dashLeads"') < page.index('id="dashNeeds"') and "#dashLeads{order:0}" in page                      # first on the dashboard, on a phone and on a computer
    assert "const JOIN = DASH && !!$('joinPop') && !!$('dashLeads');" in pro and "'joinPop'].filter((p) => $(p))" in pro      # a page from before V62 has neither, and is left as it was
    assert "setListing, pauseListing, get listing() { return listing; }" in acct and acct.count("listing = d.listing || null") == 4
    assert 'id="askBox" hidden' in admin and "call('joins')" in admin and "call('joins/' + j.id, 'POST', { approve, note: why.value })" in admin
    assert "customers see “Insurance on file” only after you tick it" in admin
    assert "<strong>A listing for leads.</strong>" in read("privacy.html") and "<h2>If your business is listed</h2>" in read("terms.html") and "“Insurance on file” means the business gave HueQuote a certificate" in read("terms.html")
    # V63: pros can be in any state, so the tag a homeowner sees on one with a registration number names no state
    for name in ("index.html", "paint-flow.html"):
        assert "if (p.registered) tag('Registered');" in read(name) and "NJ registered" not in read(name)
    assert "as Verified and Registered." in admin
    docker = read("Dockerfile"); assert "COPY ai_beta /app/ai_beta" in docker and "pro.js" in docker and "admin.html" in docker      # join.py ships with the folder
