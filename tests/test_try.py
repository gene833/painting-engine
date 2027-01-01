"""A customer opens a room of a proposal in the editor and tries other looks (V57): what the proposal keeps of the room
for that, what it leaves out, and how it is read by the link. The editor itself is walked through in a real browser by
tests/browser_try.py."""
import gzip, json

import sqlalchemy as sa

from test_project_request import c, sign_in, jpeg                                              # noqa: F401 (c is the fixture)
from test_proposals import BUSINESS, KIT, DENS, pro, propose, project
from ai_beta import match as M, proposals as P

STATE = {"paint": {"walls": "#B9C4A7"}, "floorKey": "natural", "floorOpt": {"kind": "wood"}, "turn": 0.12, "turnSet": True, "asked": [], "spec": {"colors": {"Walls": {"name": "Sage", "hex": "#B9C4A7"}}, "floor": "Natural oak"},
         "ans": {"supply": "pro", "move": "pro"}, "pro": {"set": {"walls": 1000}, "added": [{"id": 1, "label": "Patch the ceiling", "amount": 150}], "total": 2500, "size": None}}
SEG = lambda tag: {"seg": {"photo": jpeg((120, 140, 110)), "mask": "mask-" + tag, "floor": "floor-" + tag, "objects": [{"id": 1, "kind": "sofa"}]}}
PARTS = {"pfirst": SEG("first"), "pnow": SEG("now"), "pold": SEG("old"), "empty": {"photo": "empty-photo", "mask": "empty-mask", "mask_format": 2, "floor": "empty-floor"},
         "stage": {"photo": "stage-photo", "mask": "stage-mask", "mask_format": 2, "floor": "stage-floor"}}
INDEX = {"v": 1, "parts": ["pfirst", "pold", "pnow", "empty", "stage", "look", "before"], "look": "abc123", "scan": {"L": 14, "W": 12, "H": 8, "D": 2, "V": 1}, "stage": "pnow",
         "things": [{"id": 1, "ax": 0.4, "ay": 0.6, "hidden": True}], "surfaces": [1, 2, 3, 7, 8],
         "versions": [{"part": "pfirst", "first": True, "baked": False, "only": False, "label": "", "spec": None, "geom": {"aim": 0.1}, "thumb": "thumb-first", "on": False},
                      {"part": "pold", "first": False, "baked": True, "only": False, "label": "Navy walls", "spec": None, "geom": None, "thumb": "thumb-old", "on": False},
                      {"part": "pnow", "first": False, "baked": True, "only": False, "label": "Sage walls", "spec": None, "geom": {"aim": 0.2}, "thumb": "thumb-now", "on": True}],
         "state": STATE}


def whole(c, who, rid, index=INDEX, parts=PARTS):
    """Keep a room the way the page does since V51: its pictures' parts, then the index that lists them."""
    for name in index["parts"]:
        if name in parts:
            assert c.post("/api/account/rooms/%d/parts/%s" % (rid, name), json=parts[name], headers=who).status_code == 200
    assert c.post("/api/account/rooms/%d/parts/index" % rid, json=index, headers=who).status_code == 200


def counts():
    with M.engine().connect() as conn:
        return [conn.execute(sa.select(sa.func.count()).select_from(t)).scalar() for t in (P.proposal_parts, P.proposal_blobs)]


def part(c, token, n, name, **kw):
    return c.get("/api/proposal/%s/room/%d/parts/%s" % (token, n, name), **kw)


def test_a_proposal_keeps_what_the_customer_needs_to_open_the_room_and_not_the_businesss_own(c):
    pat = pro(c)
    pid, (kitchen, den) = project(c, pat)      # the den is kept the old way: nothing to open it from
    whole(c, pat, kitchen)
    made = propose(c, pat, pid, [dict(KIT, id=kitchen), dict(DENS, id=den)]).get_json()["proposal"]; token = made["token"]
    assert made["edit"] is True and made["full"] is False
    seen = c.get("/api/proposal/" + token, headers=pat).get_json()      # (its own look, so it is not counted)
    assert [r["edit"] for r in seen["rooms"]] == [True, False]
    # by the link alone: whose proposal, which room, and the room's parts
    assert c.get("/api/proposal/%s/room/0" % token).get_json() == {"business": "Cedar Lane Painting", "room": "Kitchen", "rooms": 2}
    idx = part(c, token, 0, "index").get_json()
    assert [(m["part"], m["first"], m["on"]) for m in idx["versions"]] == [("pfirst", True, False), ("pnow", False, True)]      # the photo it began as and the picture it is now; not the other pictures of the business's visit
    assert idx["versions"][1]["label"] == "Sage walls" and idx["versions"][1]["geom"] == {"aim": 0.2} and idx["versions"][0]["thumb"] == "thumb-first"
    assert idx["parts"] == ["pfirst", "pnow", "empty", "stage"] and idx["stage"] == "pnow" and idx["scan"] == INDEX["scan"] and idx["things"] == INDEX["things"] and idx["surfaces"] == INDEX["surfaces"]
    assert idx["state"] == {k: STATE[k] for k in ("paint", "floorKey", "floorOpt", "turn", "turnSet", "asked", "spec")}      # where the colors and floor stand
    text = json.dumps(idx)
    assert "ans" not in idx["state"] and "pro" not in idx["state"] and "Patch the ceiling" not in text and "2500" not in text and "look" not in idx      # nothing of the business's price
    for name in ("pfirst", "pnow", "empty", "stage"):
        r = part(c, token, 0, name)
        assert r.status_code == 200 and r.get_json() == PARTS[name] and r.mimetype == "application/json", name
    for name in ("pold", "look", "before", "nothing", "INDEX", "a" * 30, "p.first"):
        assert part(c, token, 0, name).status_code == 404, name
    # the den, a room that is not there, a link that is not one
    assert c.get("/api/proposal/%s/room/1" % token).status_code == 404 and part(c, token, 1, "index").status_code == 404
    assert c.get("/api/proposal/%s/room/2" % token).status_code == 404 and c.get("/api/proposal/%s/room/0" % ("A" * 32)).status_code == 404 and part(c, "A" * 32, 0, "index").status_code == 404
    assert c.get("/api/account/me", headers=pat).get_json()["proposals"][0]["opens"] == 0      # opening the room is not an opening of the proposal


def test_the_rooms_copy_stays_as_sent_whatever_becomes_of_the_room(c):
    pat = pro(c)
    pid, (kitchen, den) = project(c, pat)
    whole(c, pat, kitchen)
    token = propose(c, pat, pid, [dict(KIT, id=kitchen)]).get_json()["proposal"]["token"]
    was = {name: part(c, token, 0, name).get_json() for name in ("index", "pfirst", "pnow", "empty", "stage")}
    # the business goes on with the room: another look, another picture under the furniture; then deletes the project
    later = dict(INDEX, stage="pold", state=dict(STATE, paint={"walls": "#2F4058"}), versions=[dict(m, on=m["part"] == "pold") for m in INDEX["versions"]])
    whole(c, pat, kitchen, later, dict(PARTS, stage={"photo": "another-stage", "mask": "m", "mask_format": 2, "floor": "f"}))
    assert {name: part(c, token, 0, name).get_json() for name in was} == was
    assert c.post("/api/account/projects/%d/delete" % pid, headers=pat).status_code == 200
    assert {name: part(c, token, 0, name).get_json() for name in was} == was and c.get("/api/proposal/%s/room/0" % token).status_code == 200


def test_a_part_is_kept_once_and_let_go_when_no_proposal_uses_it(c):
    pat = pro(c)
    pid, (kitchen, den) = project(c, pat)
    whole(c, pat, kitchen); whole(c, pat, den, dict(INDEX, state=dict(STATE, floorKey="walnut")), dict(PARTS, pnow=SEG("den")))
    assert counts() == [0, 0]
    one = propose(c, pat, pid, [dict(KIT, id=kitchen)]).get_json()["proposal"]["token"]
    assert counts() == [5, 5]                                            # the index and four parts
    two = propose(c, pat, pid, [dict(KIT, id=kitchen)], customer="Sam Ortiz").get_json()["proposal"]["token"]
    assert counts() == [10, 5]                                           # the same room again: nothing new to hold (the index says the same)
    both = propose(c, pat, pid, [dict(KIT, id=kitchen), dict(DENS, id=den)]).get_json()["proposal"]["token"]
    assert counts() == [20, 7]                                           # the den differs in its index and one picture; the rest it shares
    assert part(c, both, 1, "pnow").get_json() == SEG("den") and part(c, both, 0, "pnow").get_json() == SEG("now") and part(c, both, 1, "index").get_json()["state"]["floorKey"] == "walnut"
    # withdrawn: its room no longer opens, and what only it held is let go
    assert c.post("/api/account/proposals/%s/withdraw" % both, headers=pat).get_json()["proposal"]["edit"] is False
    assert counts() == [10, 5] and part(c, both, 0, "index").status_code == 410 and c.get("/api/proposal/%s/room/0" % both).status_code == 410
    assert c.post("/api/account/proposals/%s/withdraw" % one, headers=pat).status_code == 200
    assert counts() == [5, 5] and part(c, two, 0, "pfirst").get_json() == PARTS["pfirst"]
    assert c.post("/api/account/proposals/%s/withdraw" % two, headers=pat).status_code == 200 and counts() == [0, 0]
    # another account's same room is its own: nothing is shared across accounts, and deleting an account takes its copies
    olive = pro(c, "olive@example.com"); opid, (okitchen, oden) = project(c, olive); whole(c, olive, okitchen)
    otoken = propose(c, olive, opid, [dict(KIT, id=okitchen)]).get_json()["proposal"]["token"]
    ptoken = propose(c, pat, pid, [dict(KIT, id=kitchen)]).get_json()["proposal"]["token"]
    assert counts() == [10, 10]
    assert c.post("/api/account/delete", json={"confirm": "pat@example.com"}, headers=pat).status_code == 200
    assert counts() == [5, 5] and part(c, ptoken, 0, "index").status_code == 404 and part(c, otoken, 0, "index").status_code == 200


def test_the_business_can_switch_it_off_and_the_choice_is_remembered(c):
    pat = pro(c)
    pid, (kitchen, den) = project(c, pat)
    whole(c, pat, kitchen)
    off = propose(c, pat, pid, [dict(KIT, id=kitchen)], edit=False).get_json()["proposal"]
    assert off["edit"] is False and off["full"] is False and counts() == [0, 0]
    assert c.get("/api/proposal/" + off["token"]).get_json()["rooms"][0]["edit"] is False and c.get("/api/proposal/%s/room/0" % off["token"]).status_code == 404
    for bad in ("yes", 1, None, [True]):
        assert propose(c, pat, pid, [dict(KIT, id=kitchen)], edit=bad).status_code == 422, bad
    # with the business's details, as the other choices are
    me = lambda: c.get("/api/account/me", headers=pat).get_json()["user"]["business"]
    assert me()["edit"] is True                                          # not said: on
    assert c.post("/api/account/me", json={"business": dict(BUSINESS, edit=False)}, headers=pat).get_json()["user"]["business"]["edit"] is False and me()["edit"] is False
    for bad in ("no", 0, None):
        assert c.post("/api/account/me", json={"business": dict(BUSINESS, edit=bad)}, headers=pat).status_code == 422, bad


def test_with_no_room_left_the_proposal_goes_out_without_the_editor_and_says_so(c, monkeypatch):
    pat = pro(c)
    pid, (kitchen, den) = project(c, pat)
    whole(c, pat, kitchen)
    monkeypatch.setattr(P, "MAX_COPIES", 300)
    made = propose(c, pat, pid, [dict(KIT, id=kitchen)]).get_json()["proposal"]
    assert made["edit"] is False and made["full"] is True and counts() == [0, 0]
    seen = c.get("/api/proposal/" + made["token"]).get_json()
    assert seen["rooms"][0]["edit"] is False and seen["total"] == KIT["total"] and "full" not in seen      # the proposal itself is whole
    assert c.get("/api/proposal/%s/photo/0/painted" % made["token"]).status_code == 200


def test_a_database_from_v56_gains_the_tables_and_its_proposals_stand_without_the_editor(c):
    pat = pro(c)
    pid, (kitchen, den) = project(c, pat)
    whole(c, pat, kitchen)
    old = propose(c, pat, pid, [dict(KIT, id=kitchen)], edit=False).get_json()["proposal"]["token"]
    with M.engine().begin() as conn:                                  # as V56 left it: no tables for the rooms' copies, and proposals whose rooms say nothing of the editor
        for t in ("proposal_parts", "proposal_blobs"):
            conn.execute(sa.text("DROP TABLE " + t))
        body = conn.execute(sa.select(P.proposals.c.body)).scalar()
        conn.execute(P.proposals.update().values(body=dict(body, rooms=[{k: v for k, v in r.items() if k != "edit"} for r in body["rooms"]])))
        conn.execute(AC_users_business_without_edit())
    M._engine = None
    assert {"proposal_parts", "proposal_blobs"} <= set(sa.inspect(M.engine()).get_table_names())
    seen = c.get("/api/proposal/" + old).get_json(); assert seen["rooms"][0]["edit"] is False and seen["total"] == KIT["total"]
    assert c.get("/api/proposal/%s/room/0" % old).status_code == 404 and c.get("/api/account/me", headers=pat).get_json()["proposals"][0]["edit"] is False
    assert "edit" not in c.get("/api/account/me", headers=pat).get_json()["user"]["business"]      # details kept before V57 say nothing of it: the page takes that as on
    new = propose(c, pat, pid, [dict(KIT, id=kitchen)]).get_json()["proposal"]
    assert new["edit"] is True and part(c, new["token"], 0, "index").status_code == 200


def AC_users_business_without_edit():
    from ai_beta import accounts as AC
    return AC.users.update().values(business={k: v for k, v in dict(BUSINESS, phone="(609) 555-0110", email="office@cedarlane.example").items()})


def test_the_pages_are_wired_for_a_room_opened_from_a_proposal():
    import os
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    read = lambda name: open(os.path.join(here, name), encoding="utf-8").read()
    app, acct, pro_js, page = read("index.html"), read("account.js"), read("pro.js"), read("proposal.html")
    # the proposal's button leads to the app with the proposal's link and the room's number after the #, which is not sent to any server
    assert "go.href = './#p=' + encodeURIComponent(token) + '.' + n;" in page and "'Try other colors'" in page and "if (r.edit) {" in page
    # such an address is known before anything is drawn: the door never shows first, nor a business account's dashboard
    head = app[app.index("<body>"):app.index('<main class="wide" id="main">')]
    assert "if (/^#p=[A-Za-z0-9_-]{20,64}\\.\\d{1,2}$/.test(location.hash)) document.documentElement.classList.add('opening'); else try {" in head
    assert app.index('<div id="tryWait">') < app.index('<div id="intro">') and "html.opening #intro,html.opening #setup{display:none!important}" in app
    # no price and no pros on that room, and no rooms added to it
    assert "html.quoted #priceBtn,html.quoted #roomRow,html.quoted #roomTabs{display:none!important}" in app
    assert "$('priceBtn').onclick = () => { if (S.from) return;" in app and "&& S.step === 'design' && !S.from;" in acct
    opened = app[app.index("async function openRoom(seg, sample, saved) {"):app.index("$('setup').onsubmit")]
    assert "quoted(null);" in opened and "if (!(saved && saved.quiet)) { emptyRoom(pic); if (!sample && !(saved && saved.scan)) sizeRoom(run); }" in opened      # a room like any other has no proposal; a quiet opening asks no AI
    assert "location.href = 'proposal.html#' + S.from.token; return;" in app                                      # back is back to the proposal
    # the yes before any AI step, and the stop where every request leaves the page
    assert "const TRY = typeof quoted === 'function' && !!$('tryPop');" in acct and "const needYes = () => TRY && !!S.from && !agreed;" in acct
    assert "e.target.closest('#finishBtn, #make3d')" in acct and "/\\/api\\/(segment|edit|scan|retouch|lab\\/)/.test(url)" in acct and "status: 403" in acct
    assert "I agree to send this photo to OpenAI and Fal.ai for processing." in app[app.index('id="tryPop"'):app.index('id="bizPop"')]
    # kept in an account, it says where it came from, so it stays a room from a proposal; the copy the proposal keeps carries nothing of the kind back
    assert "S.from ? { from: S.from } : {})" in acct and "if (TRY) quoted(st.from);" in acct and "'From ' + S.from.by" in acct
    # the business's switch, and an older page left as it was
    assert 'id="propEdit"' in app and "const EDIT = !!$('propEdit');" in pro_js and "edit: choice.edit," in pro_js
    assert "<strong>Trying other colors.</strong>" in read("privacy.html") and "What they try there does not change the proposal or its price" in read("terms.html")
