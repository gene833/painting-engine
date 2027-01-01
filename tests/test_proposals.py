"""Checks for a business account's proposals (V55): the profile and logo, what a proposal keeps, what whoever opens
its link is and is not shown, the count of openings, withdrawing, and what deleting a project or the account does."""
import base64, io, json
import numpy as np
from PIL import Image
import sqlalchemy as sa
from test_project_request import c, sign_in, project, jpeg, KITCHEN, DEN                     # noqa: F401 (c is the fixture)
from ai_beta import match as M
from ai_beta import proposals as P

BUSINESS = {"name": "Cedar Lane Painting", "phone": "609-555-0110", "email": "Office@CedarLane.example", "reg": "13VH01234500", "show": "lines", "days": 30}
KIT = {"scope": ["Paint the walls: Sage, two coats", "Paint the ceiling: Soft White", "Paint supplied by us"],
       "lines": [{"label": "Walls", "sub": "363 sq ft × $1.50", "amount": 545}, {"label": "Ceiling", "sub": "168 sq ft × $1", "amount": 168}, {"label": "Setup and prep", "sub": "", "amount": 130}], "total": 843}
DENS = {"scope": ["New floor: Natural oak hardwood, about 168 sq ft", "Take out and haul away the old carpet"], "lines": [{"label": "New floor", "sub": "168 sq ft × $12", "amount": 2016}, {"label": "Taking out the old carpet", "sub": "", "amount": 193}], "total": 2209}


def logo_png(color=(20, 60, 40, 255), size=(900, 300)):
    out = io.BytesIO(); Image.new("RGBA", size, color).save(out, "PNG")
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()


def pro(c, email="pat@example.com", business=BUSINESS):
    who = sign_in(c, email)
    assert c.post("/api/account/me", json={"kind": "pro", **({"business": business} if business else {})}, headers=who).status_code == 200
    return who


def propose(c, who, pid, rooms, **over):
    body = {"customer": "Dana Rivera", "show": "lines", "days": 30, "note": "We can start the week of the 12th.", "total": sum(r["total"] for r in rooms if isinstance(r, dict) and isinstance(r.get("total"), int)), "rooms": rooms, **over}
    return c.post("/api/account/projects/%d/proposal" % pid, json=body, headers=who)


def test_a_business_keeps_what_it_is_called_and_its_logo(c):
    pat = sign_in(c, "pat@example.com")
    u = c.get("/api/account/me", headers=pat).get_json()
    assert u["user"]["business"] is None and u["logo"] is False and u["proposals"] == []
    r = c.post("/api/account/me", json={"kind": "pro", "business": BUSINESS}, headers=pat)
    assert r.status_code == 200 and r.get_json()["user"]["business"] == {"name": "Cedar Lane Painting", "phone": "(609) 555-0110", "email": "office@cedarlane.example", "reg": "13VH01234500", "show": "lines", "days": 30, "edit": True}
    for bad in ({**BUSINESS, "phone": "555"}, {**BUSINESS, "email": "not an address"}, {**BUSINESS, "show": "all"}, {**BUSINESS, "days": 45}, {**BUSINESS, "name": "x" * 61}, "Cedar Lane", 7):
        assert c.post("/api/account/me", json={"business": bad}, headers=pat).status_code == 422, bad
    assert c.get("/api/account/me", headers=pat).get_json()["user"]["business"]["name"] == "Cedar Lane Painting"
    # the logo: re-saved small, read back only by its owner, replaced and taken away
    assert c.get("/api/account/logo", headers=pat).status_code == 404
    assert c.post("/api/account/logo", json={"img": logo_png()}, headers=pat).get_json() == {"logo": True}
    got = c.get("/api/account/logo", headers=pat)
    assert got.status_code == 200 and got.mimetype == "image/png" and Image.open(io.BytesIO(got.data)).size == (480, 160) and c.get("/api/account/me", headers=pat).get_json()["logo"] is True
    assert c.get("/api/account/logo").status_code == 401 and c.get("/api/account/logo", headers=sign_in(c, "eve@example.com")).status_code == 404
    for bad in ("data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=", "data:image/png;base64,AAAA", "hello", 7, {"a": 1}):
        assert c.post("/api/account/logo", json={"img": bad}, headers=pat).status_code == 422, bad
    assert c.get("/api/account/logo", headers=pat).status_code == 200          # a refused upload changes nothing: the logo that was there stays
    assert c.post("/api/account/logo", json={"img": None}, headers=pat).get_json() == {"logo": False} and c.get("/api/account/logo", headers=pat).status_code == 404
    noisy = io.BytesIO(); Image.fromarray(np.random.default_rng(1).integers(0, 255, (700, 700, 4), dtype=np.uint8), "RGBA").save(noisy, "PNG")      # too heavy as a PNG: kept as a JPEG
    assert c.post("/api/account/logo", json={"img": "data:image/png;base64," + base64.b64encode(noisy.getvalue()).decode()}, headers=pat).status_code == 200
    assert c.get("/api/account/logo", headers=pat).mimetype == "image/jpeg"


def test_a_proposal_is_a_copy_with_its_own_link_and_the_rooms_own_pictures(c):
    pat = pro(c)
    assert c.post("/api/account/logo", json={"img": logo_png()}, headers=pat).status_code == 200
    pid, (kitchen, den) = project(c, pat)
    r = propose(c, pat, pid, [dict(KIT, id=kitchen), dict(DENS, id=den)])
    assert r.status_code == 201, r.get_json()
    mine = r.get_json()["proposal"]; token = mine["token"]
    assert mine["customer"] == "Dana Rivera" and mine["total"] == 3052 and mine["rooms"] == ["Kitchen", "Den"] and mine["project"] == pid and mine["state"] == "sent" and mine["good"] is True and mine["opened"] is None and mine["opens"] == 0
    assert len(token) >= 30 and c.get("/api/account/me", headers=pat).get_json()["proposals"] == [mine]
    # whoever holds the link reads it: the business, who it is for, each room's scope and lines, the total. Nothing else.
    v = c.get("/api/proposal/" + token).get_json()
    assert v["state"] == "sent" and v["business"] == {"name": "Cedar Lane Painting", "phone": "(609) 555-0110", "email": "office@cedarlane.example", "reg": "13VH01234500", "logo": True}
    assert v["customer"] == "Dana Rivera" and v["total"] == 3052 and v["show"] == "lines" and v["note"] == "We can start the week of the 12th." and v["good"] is True and v["good_until"] > v["made"]
    assert [(x["name"], x["scope"], x["lines"], x["total"], x["before"]) for x in v["rooms"]] == [("Kitchen", KIT["scope"], KIT["lines"], 843, True), ("Den", DENS["scope"], DENS["lines"], 2209, True)]
    assert "pat@example.com" not in json.dumps(v) and "rates" not in json.dumps(v) and str(pid) != v.get("project")
    assert v["extras"] == []
    # the pictures are the rooms' own, as kept; the logo is the business's
    for n, color in ((0, KITCHEN), (1, DEN)):
        got = c.get("/api/proposal/%s/photo/%d/painted" % (token, n))
        assert got.status_code == 200 and got.mimetype == "image/jpeg" and all(abs(a - b) < 12 for a, b in zip(Image.open(io.BytesIO(got.data)).convert("RGB").getpixel((50, 50)), color))
        assert c.get("/api/proposal/%s/photo/%d/before" % (token, n)).status_code == 200
    assert c.get("/api/proposal/%s/photo/2/painted" % token).status_code == 404 and c.get("/api/proposal/%s/photo/0/sideways" % token).status_code == 404
    assert c.get("/api/proposal/%s/logo" % token).mimetype == "image/png"
    assert c.get("/api/proposal/" + "x" * 32).status_code == 404 and c.get("/api/proposal/short").status_code == 404
    # it is a copy: the profile, the logo, the room's name and its pictures change, and the proposal does not
    assert c.post("/api/account/me", json={"business": {**BUSINESS, "name": "Cedar Lane & Sons"}}, headers=pat).status_code == 200
    assert c.post("/api/account/logo", json={"img": None}, headers=pat).status_code == 200
    assert c.post("/api/account/rooms/%d" % kitchen, json={"name": "Galley"}, headers=pat).status_code == 200
    assert c.post("/api/account/rooms/%d/parts/look" % kitchen, json={"img": jpeg((250, 0, 0))}, headers=pat).status_code == 200
    again = c.get("/api/proposal/" + token).get_json()
    assert again["business"]["name"] == "Cedar Lane Painting" and again["business"]["logo"] is True and again["rooms"][0]["name"] == "Kitchen"
    got = Image.open(io.BytesIO(c.get("/api/proposal/%s/photo/0/painted" % token).data)).convert("RGB").getpixel((50, 50)); assert all(abs(a - b) < 12 for a, b in zip(got, KITCHEN)), got
    # the project is deleted: the proposal stands, tied to no project
    assert c.post("/api/account/projects/%d/delete" % pid, json={}, headers=pat).status_code == 200
    assert c.get("/api/account/me", headers=pat).get_json()["proposals"][0]["project"] is None and c.get("/api/proposal/" + token).get_json()["state"] == "sent"


def test_total_only_sends_no_line_amounts_to_whoever_opens_the_link(c):
    pat = pro(c)
    pid, (kitchen, den) = project(c, pat)
    token = propose(c, pat, pid, [dict(KIT, id=kitchen), dict(DENS, id=den)], show="total", total=2900).get_json()["proposal"]["token"]
    v = c.get("/api/proposal/" + token).get_json(); text = json.dumps(v)
    assert v["total"] == 2900 and v["show"] == "total" and [sorted(x) for x in v["rooms"]] == [["before", "edit", "name", "scope"]] * 2
    for hidden in ("545", "168 sq ft × $1", "2016", "843", "2209", "lines", "$1.50"):
        assert hidden not in text.replace('"show": "total"', ""), hidden


def test_lines_for_the_whole_job_and_a_discount(c):
    pat = pro(c)
    pid, (kitchen, den) = project(c, pat)
    rooms = [dict(KIT, id=kitchen, lines=KIT["lines"] + [{"label": "Discount", "sub": "", "amount": -43}], total=800), dict(DENS, id=den)]
    extras = [{"label": "Up to our smallest job", "sub": "", "amount": 491}]
    token = propose(c, pat, pid, rooms, extras=extras, total=3500).get_json()["proposal"]["token"]
    v = c.get("/api/proposal/" + token).get_json()
    assert v["rooms"][0]["lines"][-1] == {"label": "Discount", "sub": "", "amount": -43} and v["rooms"][0]["total"] == 800 and v["extras"] == extras and v["total"] == 3500
    hidden = c.get("/api/proposal/" + propose(c, pat, pid, rooms, extras=extras, total=3500, show="total").get_json()["proposal"]["token"]).get_json()
    assert hidden["extras"] == [] and "491" not in json.dumps(hidden) and "-43" not in json.dumps(hidden)
    for bad in ("none", [{"label": "", "amount": 5}], [{"label": "x", "amount": "5"}], [{"label": "x", "amount": -10_000_001}]):
        assert propose(c, pat, pid, rooms, extras=bad).status_code == 422, bad
    assert propose(c, pat, pid, [dict(KIT, id=kitchen, total=-1)]).status_code == 422                 # a line may take away; a total may not be below zero


def test_openings_are_counted_for_the_business_except_its_own(c):
    pat, eve = pro(c), sign_in(c, "eve@example.com")
    pid, (kitchen, den) = project(c, pat)
    token = propose(c, pat, pid, [dict(KIT, id=kitchen)]).get_json()["proposal"]["token"]
    mine = lambda: c.get("/api/account/me", headers=pat).get_json()["proposals"][0]
    assert c.get("/api/proposal/" + token, headers=pat).status_code == 200 and mine()["opens"] == 0 and mine()["opened"] is None      # the business looking at its own
    assert c.get("/api/proposal/" + token).status_code == 200
    first = mine(); assert first["opens"] == 1 and first["opened"] and first["last_open"] == first["opened"]
    assert c.get("/api/proposal/" + token, headers=eve).status_code == 200 and c.get("/api/proposal/" + token, headers={"X-Account": "not-a-session"}).status_code == 200
    assert mine()["opens"] == 3 and mine()["opened"] == first["opened"]
    assert c.get("/api/proposal/%s/photo/0/painted" % token).status_code == 200 and mine()["opens"] == 3                              # a picture is not an opening


def test_a_price_that_is_no_longer_good_says_so(c):
    pat = pro(c)
    pid, (kitchen, den) = project(c, pat)
    token = propose(c, pat, pid, [dict(KIT, id=kitchen)], days=7).get_json()["proposal"]["token"]
    with M.engine().begin() as conn:
        conn.execute(P.proposals.update().values(good_until=M.now() - M.datetime.timedelta(hours=1)))
    v = c.get("/api/proposal/" + token).get_json()
    assert v["state"] == "sent" and v["good"] is False and v["total"] == 843 and c.get("/api/account/me", headers=pat).get_json()["proposals"][0]["good"] is False


def test_who_may_send_and_what_is_refused_with_nothing_kept(c):
    pat, eve = pro(c), sign_in(c, "eve@example.com")
    pid, (kitchen, den) = project(c, pat, sendable=("Kitchen",), also=("Den",))
    theirs, (porch,) = project(c, pro(c, "rob@example.com"), sendable=("Porch",))
    one = [dict(KIT, id=kitchen)]
    kept = lambda: sa.select(sa.func.count()).select_from(P.proposals)
    count = lambda: M.engine().connect().execute(kept()).scalar()
    assert c.post("/api/account/projects/%d/proposal" % pid, json={"customer": "Dana", "show": "lines", "days": 30, "total": 843, "rooms": one}).status_code == 401
    assert propose(c, eve, pid, one).status_code in (403, 404)                                               # a home account, and not its project
    home = sign_in(c, "holly@example.com"); hp, (hr,) = project(c, home, sendable=("Bath",))
    r = propose(c, home, hp, [dict(KIT, id=hr)]); assert r.status_code == 403 and r.get_json()["error"] == "Proposals are for a business account"
    assert propose(c, pat, theirs, [dict(KIT, id=porch)]).status_code == 404                                  # another account's project
    r = propose(c, pat, pid, [dict(KIT, id=porch)]); assert r.status_code == 409 and "no longer in this project" in r.get_json()["error"]
    r = propose(c, pat, pid, [dict(KIT, id=den)]); assert r.status_code == 409 and r.get_json()["error"] == "“Den” was saved before pictures were kept for sending. Open it once, then send again."
    for bad in ({"customer": ""}, {"customer": "x" * 61}, {"show": "some"}, {"days": 10}, {"days": True}, {"total": -1}, {"total": "843"}, {"total": 10_000_001}, {"note": "n" * 601}, {"rooms": []}, {"rooms": [dict(KIT, id=kitchen)] * 2},
                {"rooms": [dict(KIT, id=str(kitchen))]}, {"rooms": [dict(KIT, id=kitchen, scope=[])]}, {"rooms": [dict(KIT, id=kitchen, scope=["  "])]}, {"rooms": [dict(KIT, id=kitchen, scope=["s"] * 31)]},
                {"rooms": [dict(KIT, id=kitchen, lines="none")]}, {"rooms": [dict(KIT, id=kitchen, lines=[{"label": "", "amount": 5}])]}, {"rooms": [dict(KIT, id=kitchen, lines=[{"label": "Walls", "amount": "545"}])]},
                {"rooms": [dict(KIT, id=kitchen, total=None)]}):
        r = propose(c, pat, pid, bad.get("rooms", one), **{k: v for k, v in bad.items() if k != "rooms"}); assert r.status_code == 422, (bad, r.get_json())
    # no name on the business, or no way to reach it: it is asked for first
    bare = pro(c, "bare@example.com", business=None); bp, (br,) = project(c, bare, sendable=("Hall",))
    r = propose(c, bare, bp, [dict(KIT, id=br)]); assert r.status_code == 409 and r.get_json()["error"] == "Add your business name first: it goes at the top of the proposal"
    assert c.post("/api/account/me", json={"business": {**BUSINESS, "phone": "", "email": ""}}, headers=bare).status_code == 200
    r = propose(c, bare, bp, [dict(KIT, id=br)]); assert r.status_code == 409 and r.get_json()["error"] == "Add a phone number or an email first, so the customer can reach you"
    assert count() == 0
    # and only so many in a day
    for _ in range(P.MAX_A_DAY):
        assert propose(c, pat, pid, one).status_code == 201
    assert propose(c, pat, pid, one).status_code == 429 and count() == P.MAX_A_DAY


def test_withdrawn_the_link_says_so_and_the_pictures_are_gone(c):
    pat, rob = pro(c), pro(c, "rob@example.com")
    assert c.post("/api/account/logo", json={"img": logo_png()}, headers=pat).status_code == 200
    pid, (kitchen, den) = project(c, pat)
    token = propose(c, pat, pid, [dict(KIT, id=kitchen), dict(DENS, id=den)]).get_json()["proposal"]["token"]
    assert c.get("/api/proposal/" + token).status_code == 200
    assert c.post("/api/account/proposals/%s/withdraw" % token, headers=rob).status_code == 404 and c.post("/api/account/proposals/%s/withdraw" % token).status_code == 401
    r = c.post("/api/account/proposals/%s/withdraw" % token, headers=pat)
    assert r.status_code == 200 and r.get_json()["proposal"]["state"] == "withdrawn" and r.get_json()["proposal"]["opens"] == 1
    v = c.get("/api/proposal/" + token).get_json()
    assert v == {"state": "withdrawn", "business": {"name": "Cedar Lane Painting", "phone": "(609) 555-0110", "email": "office@cedarlane.example"}}      # who to ask, and nothing of the job
    assert c.get("/api/proposal/%s/photo/0/painted" % token).status_code == 410 and c.get("/api/proposal/%s/logo" % token).status_code == 404
    with M.engine().connect() as conn:
        assert conn.execute(sa.select(sa.func.count()).select_from(P.proposal_photos)).scalar() == 0
    assert c.get("/api/account/me", headers=pat).get_json()["proposals"][0]["opens"] == 1                     # reading a withdrawn one is not counted
    assert c.post("/api/account/proposals/%s/withdraw" % token, headers=pat).status_code == 200                # again: nothing changes


def test_deleting_the_account_deletes_its_proposals_pictures_and_logo(c):
    pat, rob = pro(c), pro(c, "rob@example.com")
    assert c.post("/api/account/logo", json={"img": logo_png()}, headers=pat).status_code == 200 and c.post("/api/account/logo", json={"img": logo_png()}, headers=rob).status_code == 200
    pid, (kitchen, den) = project(c, pat); rp, (rr,) = project(c, rob, sendable=("Porch",))
    token = propose(c, pat, pid, [dict(KIT, id=kitchen)]).get_json()["proposal"]["token"]; other = propose(c, rob, rp, [dict(KIT, id=rr)]).get_json()["proposal"]["token"]
    assert c.post("/api/account/delete", json={"confirm": "pat@example.com"}, headers=pat).status_code == 200
    assert c.get("/api/proposal/" + token).status_code == 404 and c.get("/api/proposal/%s/photo/0/painted" % token).status_code == 404
    assert c.get("/api/proposal/" + other).status_code == 200 and c.get("/api/proposal/%s/photo/0/painted" % other).status_code == 200 and c.get("/api/account/logo", headers=rob).status_code == 200
    with M.engine().connect() as conn:
        assert conn.execute(sa.select(sa.func.count()).select_from(P.proposals)).scalar() == 1 and conn.execute(sa.select(sa.func.count()).select_from(P.proposal_photos)).scalar() == 1 and conn.execute(sa.select(sa.func.count()).select_from(P.logos)).scalar() == 1


def test_the_pages_are_wired_for_proposals(c):
    """The page a customer opens is served, says what a proposal is and is not, and is kept out of search; the app has
    the two pop-ups and the button; and a page from before V55 that a browser still holds is left alone by the new scripts."""
    import os
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    read = lambda name: open(os.path.join(here, name), encoding="utf-8").read()
    r = c.get("/proposal.html"); page = r.get_data(as_text=True)
    assert r.status_code == 200 and page == read("proposal.html")
    assert '<meta name="robots" content="noindex,nofollow">' in page and '<meta name="referrer" content="no-referrer">' in page
    assert "This is a proposal, not a contract. The agreement for the work is between you and " in page and "is not a party to the job." in page and "previews made by AI" in page
    assert "/api/proposal/" in page and "'X-Account'" in page and "localStorage.getItem('hqAccount')" in page      # the business's own look is not counted
    assert "innerHTML" not in page.replace("grip.innerHTML = '<svg", "")                                           # what a business typed is put on the page as text, never as markup
    assert "alpaca" not in page.lower() and "fonts.googleapis" not in page
    app = read("index.html"); pro = read("pro.js"); acct = read("account.js")
    for piece in ('id="proSend"', 'id="bizPop"', 'id="propPop"', 'id="propLink"', "A proposal, not a contract. The agreement for the work is between you and your customer."):
        assert piece in app, piece
    assert 'id="proNext"' not in app
    assert "const CAN = !!$('propPop');" in pro and "if (CAN) $('proSend').hidden" in pro and "else if ($('proNext'))" in pro and ".filter((p) => $(p));" in pro
    assert pro.count("  if (CAN) {") == 2 and "if (CAN) chip('My business'" in pro
    assert acct.count("$('propPop') ? proposals.filter(") == 2                                                     # My projects on an older page lists none: it has no place for them
    assert "× ' + rate(" not in pro[pro.index("function sheet(p)"):pro.index("// ---- what the business is called")]   # a proposal's lines carry how much, never the rate
    assert "proposal.html" in read("Dockerfile")
    assert "<h2>If a business sent you a proposal</h2>" in read("privacy.html") and "<strong>A proposal you send.</strong>" in read("privacy.html")
    assert "<h2>Proposals from a business</h2>" in read("terms.html")


def test_a_proposal_is_marked_won_or_lost_by_its_business(c):
    pat = pro(c); other = pro(c, "olive@example.com")
    pid, (kitchen, den) = project(c, pat)
    token = propose(c, pat, pid, [dict(KIT, id=kitchen)]).get_json()["proposal"]["token"]
    first = c.get("/api/account/me", headers=pat).get_json()["proposals"][0]
    assert first["outcome"] is None and first["decided"] is None
    mark = lambda how, who=pat, t=token: c.post("/api/account/proposals/%s/outcome" % t, json={"outcome": how}, headers=who)
    won = mark("won").get_json()["proposal"]
    assert won["outcome"] == "won" and won["decided"] and won["state"] == "sent" and won["token"] == token
    assert mark("won").get_json()["proposal"]["decided"] == won["decided"]                           # said again: the day it was won stays
    assert c.get("/api/account/me", headers=pat).get_json()["proposals"][0]["outcome"] == "won"
    seen = c.get("/api/proposal/" + token).get_json()                                                # the customer's page is as it was: the mark is the business's own note
    assert "outcome" not in seen and "won" not in json.dumps(seen).lower().replace("won't", "")
    assert mark("lost").get_json()["proposal"]["outcome"] == "lost"
    back = mark(None).get_json()["proposal"]; assert back["outcome"] is None and back["decided"] is None
    for bad in ("maybe", "WON", 1, True, ["won"]):
        assert mark(bad).status_code == 422, bad
    assert mark("won", other).status_code == 404 and mark("won", {}).status_code == 401 and mark("won", t="A" * 32).status_code == 404
    assert c.get("/api/account/me", headers=pat).get_json()["proposals"][0]["outcome"] is None       # nobody else's word marked it
    # a withdrawn proposal keeps the mark it had, and takes no new one
    assert mark("won").status_code == 200 and c.post("/api/account/proposals/%s/withdraw" % token, headers=pat).get_json()["proposal"]["outcome"] == "won"
    r = mark("lost"); assert r.status_code == 409 and r.get_json()["error"] == "A proposal that was withdrawn cannot be marked"


def test_a_database_from_before_proposals_gains_what_they_need_and_keeps_its_accounts(c):
    pat = sign_in(c, "pat@example.com")
    assert c.post("/api/account/me", json={"kind": "pro", "rates": {"wall": 1.5}}, headers=pat).status_code == 200
    pid, (kitchen, den) = project(c, pat)
    with M.engine().begin() as conn:                                  # as V54 left it: no business details, no tables for proposals or logos
        conn.execute(sa.text("ALTER TABLE users DROP COLUMN business"))
        for t in ("proposal_photos", "proposals", "logos"):
            conn.execute(sa.text("DROP TABLE " + t))
    M._engine = None                                                  # the server starts again, on the new version
    insp = sa.inspect(M.engine())
    assert "business" in {col["name"] for col in insp.get_columns("users")} and {"proposals", "proposal_photos", "logos"} <= set(insp.get_table_names())
    me = c.get("/api/account/me", headers=pat).get_json()
    assert me["user"]["kind"] == "pro" and me["user"]["rates"] == {"wall": 1.5} and me["user"]["business"] is None and me["proposals"] == [] and me["logo"] is False
    assert c.post("/api/account/me", json={"business": BUSINESS}, headers=pat).status_code == 200
    assert propose(c, pat, pid, [dict(KIT, id=kitchen)]).status_code == 201                       # from a room the older version kept


def test_a_database_from_v55_gains_the_mark_and_keeps_its_proposals(c):
    pat = pro(c)
    pid, (kitchen, den) = project(c, pat)
    token = propose(c, pat, pid, [dict(KIT, id=kitchen)]).get_json()["proposal"]["token"]
    with M.engine().begin() as conn:                                  # as V55 left it: proposals with no place for how they ended
        conn.execute(sa.text("ALTER TABLE proposals DROP COLUMN outcome"))
    M._engine = None
    assert "outcome" in {col["name"] for col in sa.inspect(M.engine()).get_columns("proposals")}
    mine = c.get("/api/account/me", headers=pat).get_json()["proposals"]
    assert [q["token"] for q in mine] == [token] and mine[0]["outcome"] is None and mine[0]["state"] == "sent"
    assert c.post("/api/account/proposals/%s/outcome" % token, json={"outcome": "lost"}, headers=pat).get_json()["proposal"]["outcome"] == "lost"
    assert c.get("/api/proposal/" + token).status_code == 200
