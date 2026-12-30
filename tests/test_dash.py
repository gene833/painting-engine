"""A business account's dashboard (V56): what the server keeps for it, and how the page is wired. The dashboard itself
is walked through in a real browser by tests/browser_dash.py; a proposal's won or lost mark is in tests/test_proposals.py."""
import os
from test_project_request import c, sign_in, jpeg                                              # noqa: F401 (c is the fixture)

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
read = lambda name: open(os.path.join(HERE, name), encoding="utf-8").read()


def test_a_rooms_summary_says_whether_it_has_a_price_yet(c):
    pat = sign_in(c, "pat@example.com")
    made = lambda summary: c.post("/api/account/projects", json={"name": "Maple Street", "room": "Kitchen", "thumb": jpeg((120, 140, 110)), "summary": summary}, headers=pat).get_json()["project"]
    for word in ("none", "open", "set"):
        p = made({"rooms": 1, "colors": "Sage walls", "price": word})
        assert p["summary"]["price"] == word and p["rooms"][0]["summary"]["price"] == word
    for bad in ("priced", "", 1, True, None, ["set"], {"is": "set"}):                           # one of three short words, or it is dropped
        assert "price" not in made({"rooms": 1, "price": bad})["summary"], bad
    p = made({"rooms": 1, "price": "set", "range": [3620, 3620], "trade": "general"})           # a business account's own price: one number
    assert p["rooms"][0]["summary"] == {"rooms": 1, "price": "set", "range": [3620, 3620], "trade": "general"}
    rid = p["rooms"][0]["id"]
    again = c.post("/api/account/rooms/%d" % rid, json={"thumb": jpeg((120, 140, 110)), "summary": {"rooms": 1, "price": "open"}}, headers=pat).get_json()["project"]
    assert again["rooms"][0]["summary"] == {"rooms": 1, "price": "open"}                         # kept again with a question left: the old price is not carried along
    listed = c.get("/api/account/me", headers=pat).get_json()["projects"]
    assert [q["rooms"][0]["summary"].get("price") for q in listed if q["id"] == p["id"]] == ["open"]


def test_the_page_is_wired_for_the_dashboard():
    app = read("index.html"); pro = read("pro.js"); acct = read("account.js")
    # the dashboard is inside the door, shown by one class on the page; a browser whose account was a business account last time gets that class before anything is drawn
    assert app.index('<div id="intro">') < app.index('<div id="dash">') < app.index('<form class="card" id="setup"')
    assert "localStorage.getItem('hqAccount') && localStorage.getItem('hqPro') === '1') document.documentElement.classList.add('prodash')" in app
    assert app.index("classList.add('prodash')") < app.index('<main class="wide" id="main">')
    assert "#dash{display:none}" in app and "html.prodash #dash{display:block}" in app and "html.prodash #intro>:not(#dash):not(#doorMsg){display:none}" in app
    for piece in ('id="dashNew"', 'id="dashRates"', 'id="dashBiz"', 'id="needList"', 'id="dashNums"', 'id="dashTabs"', 'id="dashProps"', 'id="dashProjs"', 'id="dashAllProjs"'):
        assert piece in app, piece
    assert "if (proHook && proHook.door) proHook.door(at);" in app[app.index("function door(at)"):app.index("function showSetup")]
    # its styles have names of their own: the editor's part tiles (.tiles, .tile) are as they were
    assert app.count("\n.tiles{") == 1 and app.count("\n.tile{") == 1 and ".dnums{" in app and ".dnum{" in app
    # the scripts look for the dashboard before they touch it, so a page from before V56 that a browser still holds is left as it was
    assert "const DASH = !!$('dash')" in pro and "if (!DASH) return;" in pro and "if (DASH) {" in pro and "door: (at) => { dash(); if (at === 'door') renew(); }" in pro
    assert "const MARKS = !!$('dash');" in acct and "if (MARKS) {" in acct and "done = MARKS && " in acct
    # nothing on the dashboard asks an AI: it has no call of its own to the server but the account's
    part = pro[pro.index("the dashboard (V56): a business account's first screen"):pro.index("// ---------------------------------------------------------------- the questions, in a pro's words")]
    assert "call(" not in part and "callWhenFree(" not in part and "fetch(" not in part
    # a homeowner's price goes in the list only while it is on the screen, as before; a business account's whenever the room has one
    assert "const r = any && (S.step === 'price' || (pro() && !left)) ? own(p) : null;" in acct
    assert "a note of whether the account is a business account" in read("privacy.html") and "If you mark a proposal won or lost" in read("privacy.html")
