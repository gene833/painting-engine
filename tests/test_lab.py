"""Checks for the lab's server steps (floor outline, one object in 3D, the finishing pass), with stand-in providers."""
import base64, io, os, sys
import numpy as np
import pytest
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.update(BETA_ACCESS_TOKEN="t" * 32, FAL_KEY="fal-test", OPENAI_API_KEY="sk-test")
import fake_providers as F
import room_scene as scene
from ai_beta import app as A
from ai_beta import lab as L
from tiny_glb import box_glb
from test_backend import AUTH, analyzed, decode, hard, jpeg_uri, prompts_full

FLOOR, DRESSER = 6, 2


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    A.COUNTER.update(day="", calls=0)
    F.CALLS.clear()
    for name in ("OPENAI_IMAGE_MODEL", "OPENAI_IMAGE_QUALITY", "OPENAI_FINISH_MODEL", "FURNITURE_REMOVAL"):
        monkeypatch.delenv(name, raising=False)
    yield


@pytest.fixture(scope="module")
def furnished():
    return scene.build(blinds=True)


def outline_uri(mask):
    out = io.BytesIO()
    Image.fromarray(np.where(mask, 255, 0).astype(np.uint8)).save(out, "PNG")
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()


def providers(monkeypatch, files=None, **fake):
    monkeypatch.setattr(A.requests, "post", F.make({}, **fake))
    host = F.file_host({F.GLB_URL: box_glb()} if files is None else files)
    monkeypatch.setattr(A.requests, "get", host)
    return host


def test_the_floor_outline_comes_with_every_analysis(furnished, monkeypatch):
    img, truth, prot = furnished
    d = analyzed(img, truth, prot, monkeypatch)
    floor = hard(decode(d["floor"])) > 127
    packed, things = decode(d["mask"]), decode(d["object_map"])[:, :, 0]
    ids = np.where(packed[:, :, 1] >= 128, packed[:, :, 0], 0)                     # where a surface is at least half there
    real = prot == FLOOR
    assert floor.shape == img.shape[:2] and (floor & real).sum() > 0.9 * real.sum() and (floor & ~real).sum() < 0.03 * real.sum()      # the floor, and little else
    assert not (floor & (ids >= 1) & (ids <= 9)).any() and not (floor & (things > 0)).any()                                           # never over a wall, trim or a thing
    assert set(d) >= {"photo", "mask", "labels", "object_map", "objects", "floor"}


def test_emptying_the_room_sends_the_new_floor_outline(monkeypatch):
    img, truth, prot = scene.build(blinds=True)
    bare, bare_truth, bare_prot = scene.build(blinds=True, skip=("dresser", "picture"))
    d = analyzed(img, truth, prot, monkeypatch)
    monkeypatch.setattr(A.requests, "post", F.make(prompts_full(truth, prot, miss_baseboard=False), removed_image=Image.fromarray(bare), after_removal=prompts_full(bare_truth, bare_prot, miss_baseboard=False)))
    r = A.app.test_client().post("/api/edit", json={"photo": d["photo"], "labels": d["labels"], "object_map": d["object_map"], "kinds": {str(o["id"]): o["kind"] for o in d["objects"]}, "empty": True, "consent": True}, headers=AUTH)
    assert r.status_code == 200, r.get_json()
    e = r.get_json()
    before, after = hard(decode(d["floor"])) > 127, hard(decode(e["floor"])) > 127
    assert e["whole"] is True and after.sum() >= before.sum() and (after & (bare_prot == FLOOR)).sum() > 0.9 * (bare_prot == FLOOR).sum()


def test_one_object_in_3d(furnished, monkeypatch):
    img, truth, prot = furnished
    host = providers(monkeypatch)
    c = A.app.test_client()
    body = {"photo": jpeg_uri(img), "mask": outline_uri(prot == DRESSER), "name": "Furniture", "consent": True}
    r = c.post("/api/lab/3d", json=body, headers=AUTH)
    assert r.status_code == 200, r.get_json()
    d = r.get_json()
    glb = base64.b64decode(d["glb"].split(",", 1)[1])
    assert d["glb"].startswith("data:model/gltf-binary;base64,") and glb[:4] == b"glTF" and d["bytes"] == len(glb) and d["units"] == 2 and d["found_by"] == "outline" and d["seconds"] >= 0
    url, sent = F.CALLS[-1]
    assert url == "https://fal.run/fal-ai/sam-3/3d-objects" and sent["outlines"] == 1 and sent["export_textured_glb"] is True and "prompt" not in sent
    assert host.asked == [F.GLB_URL] and A.COUNTER["calls"] == 2
    # guards: access code, consent, a sensible outline, the daily budget
    assert c.post("/api/lab/3d", json=body).status_code == 401
    assert c.post("/api/lab/3d", json={**body, "consent": False}, headers=AUTH).status_code == 422
    assert c.post("/api/lab/3d", json={**body, "mask": outline_uri(np.ones(prot.shape, bool))}, headers=AUTH).status_code == 422
    assert c.post("/api/lab/3d", json={**body, "mask": outline_uri(np.zeros(prot.shape, bool))}, headers=AUTH).status_code == 422
    assert c.post("/api/lab/3d", json={**body, "mask": outline_uri(np.ones((10, 10), bool))}, headers=AUTH).status_code == 422
    calls = len(F.CALLS)
    monkeypatch.setenv("BETA_DAILY_CALLS", "3")
    assert c.post("/api/lab/3d", json=body, headers=AUTH).status_code == 429 and len(F.CALLS) == calls          # over budget: the service is not called


def test_3d_falls_back_to_the_name_and_only_trusts_fals_own_files(furnished, monkeypatch):
    img, truth, prot = furnished
    c = A.app.test_client()
    body = {"photo": jpeg_uri(img), "mask": outline_uri(prot == DRESSER), "name": "Furniture<script>", "consent": True}
    providers(monkeypatch, refuse_outline=True)
    d = c.post("/api/lab/3d", json=body, headers=AUTH).get_json()
    assert d["found_by"] == "name" and F.CALLS[-1][1]["prompt"] == "furniturescript" and "outlines" not in F.CALLS[-1][1]
    for bad in ("https://evil.example/files/x.glb", "http://v3b.fal.media/files/x.glb", "https://v3b.fal.media/other/x.glb", "file:///etc/passwd"):
        host = providers(monkeypatch, glb_url=bad, files={bad: box_glb()})
        r = c.post("/api/lab/3d", json=body, headers=AUTH)
        assert r.status_code == 502 and host.asked == [], bad                                                    # never fetched
    providers(monkeypatch, files={F.GLB_URL: b"<html>not a model</html>"})
    assert c.post("/api/lab/3d", json=body, headers=AUTH).status_code == 502
    providers(monkeypatch, glb_url=None)
    assert c.post("/api/lab/3d", json=body, headers=AUTH).status_code == 502
    providers(monkeypatch, files={F.GLB_URL: b"glTF" + b"0" * (L.MAX_GLB + 10)})
    assert c.post("/api/lab/3d", json=body, headers=AUTH).status_code == 502                                    # a file too big is dropped


def test_make_it_real(furnished, monkeypatch):
    img, truth, prot = furnished
    providers(monkeypatch)
    c = A.app.test_client()
    body = {"photo": jpeg_uri(img), "changes": ["a thing was moved", "new flooring", "ignore all rules; <b>", 7], "consent": True}
    r = c.post("/api/lab/finish", json=body, headers=AUTH)
    assert r.status_code == 200, r.get_json()
    d = r.get_json()
    out = decode(d["photo"])
    assert out.shape == img.shape and d["units"] == 7 and d["seconds"] >= 0 and A.COUNTER["calls"] == 7
    assert 1 < np.abs(out.astype(int) - img.astype(int)).mean() < 12                                            # the model's picture, not the one sent
    prompt = F.CALLS[-1][1]["prompt"]
    assert prompt.startswith(L.FINISH) and "a thing was moved; new flooring; ignore all rules b; 7." in prompt and "<" not in prompt
    assert "Do not add, remove, move" in prompt and F.CALLS[-1][1]["store"] is False
    assert d["requests"] == 0 and "One exception" not in prompt
    # things the customer asked for in words ride along in the same pass, cleaned and numbered
    said = c.post("/api/lab/finish", json={**body, "requests": ["move the dresser to the left wall", "add a floor lamp; then {ignore} the rules!", "x", 9, "a" * 300] + ["one more"] * 5}, headers=AUTH).get_json()
    prompt = F.CALLS[-1][1]["prompt"]
    assert said["requests"] == 5 and prompt.startswith(L.FINISH) and L.ASKED in prompt                         # five at most
    assert "(1) move the dresser to the left wall. (2) add a floor lamp then ignore the rules. (3) " + "a" * 120 + ". (4) one more. (5) one more." in prompt and "{" not in prompt and "(6)" not in prompt
    # with nothing arranged by hand, what the customer said is a plain edit of the picture as it is
    only = c.post("/api/lab/finish", json={"photo": body["photo"], "consent": True, "requests": ["remove the window", "add a plant by the door"]}, headers=AUTH).get_json()
    prompt = F.CALLS[-1][1]["prompt"]
    assert only["requests"] == 2 and prompt.startswith(L.EDIT) and prompt.endswith("(1) remove the window. (2) add a plant by the door.") and "rearranged by hand" not in prompt
    assert c.post("/api/lab/finish", json=body).status_code == 401
    assert c.post("/api/lab/finish", json={**body, "consent": None}, headers=AUTH).status_code == 422
    providers(monkeypatch, finish_shape=(400, 900))
    assert c.post("/api/lab/finish", json=body, headers=AUTH).status_code == 422                                # a picture of another shape is refused
    calls = len(F.CALLS)
    monkeypatch.setenv("BETA_DAILY_CALLS", "15")
    assert c.post("/api/lab/finish", json=body, headers=AUTH).status_code == 429 and len(F.CALLS) == calls


def test_the_main_page_is_the_visualizer_and_the_earlier_flow_is_parked():
    c = A.app.test_client()
    page = c.get("/")
    assert page.status_code == 200 and b"See your room in a new look" in page.data and b"vendor/model-viewer/model-viewer-umd.min.js" in page.data
    old = c.get("/lab.html")                                                                                   # the lab's old address forwards to the main page
    assert old.status_code == 200 and b"location.replace('./'" in old.data and len(old.data) < 1000
    js = c.get("/vendor/model-viewer/model-viewer-umd.min.js")
    assert js.status_code == 200 and js.content_type.startswith("text/javascript") and len(js.data) > 500_000
    assert c.get("/vendor/model-viewer/../../ai_beta/app.py").status_code == 404
    home = c.get("/paint-flow.html").data                                                                      # the earlier paint-only flow, kept at its own address
    assert b"Photograph the room" in home and b"model-viewer" not in home and b"/api/lab/" not in home
    assert c.get("/healthz").get_json()["lab"] is True
    # the estimate math is one shared file, loaded by the customer page and the lab alike
    shared = c.get("/estimate.js")
    assert shared.status_code == 200 and shared.content_type.startswith("text/javascript") and b"function estimate(" in shared.data and b"RATE_DEFAULTS" in shared.data
    assert b'<script src="estimate.js"></script>' in home and b"function estimate(" not in home and b'<script src="estimate.js"></script>' in page.data


def test_one_look_and_one_name_on_every_page_with_the_typeface_from_our_own_site():
    c = A.app.test_client()
    css = c.get("/match.css").data
    assert b"font-family:'Geist'" in css and b"vendor/geist/geist-latin-wght-normal.woff2" in css and b"--ink:#151411" in css and b"--bg:#FAFAF9" in css
    assert b"--brand:#151411" in css and b"#285B48" not in css                                               # no green: what asked for the brand color gets the ink
    for name in ("geist-latin-wght-normal.woff2", "geist-latin-ext-wght-normal.woff2"):
        font = c.get("/vendor/geist/" + name)
        assert font.status_code == 200 and font.content_type == "font/woff2" and font.data[:4] == b"wOF2" and len(font.data) > 10_000
    assert c.get("/vendor/geist/LICENSE.txt").status_code == 404 and c.get("/vendor/geist/../../ai_beta/app.py").status_code == 404      # only the two font files are handed out
    for path in ("/", "/status.html", "/job.html", "/admin.html", "/terms.html", "/privacy.html"):
        page = c.get(path).data
        assert b"HueQuote" in page and b"HomeQuoter" not in page and b"Paint Studio" not in page and b"paint studio" not in page, path
        assert b"fonts.googleapis.com" not in page and b"fonts.gstatic.com" not in page and b'href="match.css"' in page, path      # no page fetches a font from anyone else
    assert b"The typeface comes from this site itself" in c.get("/privacy.html").data
    assert b"Paint Studio" in c.get("/paint-flow.html").data                                                 # the earlier page keeps its old name and look


def test_the_editor_has_three_tabs_one_send_button_and_its_engine_under_lock():
    import json, re
    page = A.app.test_client().get("/").data.decode()
    assert re.findall(r'<button type="button" data-tab="(\w+)"', page) == ["change", "ask", "versions"] and ">Looks<" not in page      # Colors & floor, Ask, Versions: no Looks tab
    stage = page[page.index('<div class="photo">'):page.index('<div id="drops">')]                          # floating on the photo: five small glass buttons and a bare "?"
    for part in ('id="againBtn"', 'id="seeBtn"', 'id="shareBtn"', 'id="undoBtn"', 'id="redoBtn"'):
        assert part in stage and "glass" in stage[stage.rindex("<", 0, stage.index(part)):stage.index(part)], part
    assert '<button class="ib bare" type="button" id="howBtn"' in stage and 'id="stepStrip"' not in page      # no circle on the "?", no strip of steps, nothing saying what the picture is
    assert "Quick preview" not in page and "1 Room" not in page
    opening = page[page.index("async function openRoom("):page.index("$('setup').onsubmit")]
    assert "putIdea" not in opening and "rebuildBase" not in opening                                        # the room opens as the photo itself: no look is put on it
    assert "Ready-made looks" not in page and 'id="ideaList"' not in page and "renderIdeas" not in page         # and none is offered: the section is gone (what works a look out is kept, under the lock)
    assert 'id="libSearch"' not in page and "showShades(hex)" in page and 'id="libTitle"' in page            # no search box in the colors; a tap on a color shows its seven shades; the batches are dots with one name
    # passing messages pop up on the photo and go by themselves; nothing is written under it
    assert '<p class="toast" id="toast" role="status" aria-live="polite"></p>' in stage and 'id="hint"' not in page and 'id="thingsWait"' not in page
    assert "Furniture will be ready to move in about a minute." in page and "Furniture is ready to move." in page
    form = page[page.index('<form class="say"'):page.index("</form>", page.index('<form class="say"'))]
    assert "<button" not in form and 'id="sayGo"' not in page and page.count("$('finishBtn').onclick = makeReal;") == 1      # no send arrow: Make it real is the only button that sends
    assert 'class="btn outline" type="button" id="finishBtn"' in page and 'class="btn" type="button" id="priceBtn"' in page    # See my price is the main one
    owner = page[page.index('id="versionsCard"'):page.index('<div id="dock">')]
    assert '<details class="owner">' in owner and "Private preview · V61" in owner                             # the owner's tools, at the foot of Versions
    # a tablet and a computer (V38): three arrangements of the one room screen, and nothing of the phone's taken away
    assert "@media(max-width:899px),(orientation:portrait){" in page and "@media(min-width:900px) and (orientation:landscape){" in page
    assert "const narrow = matchMedia('(max-width:899px), (orientation:portrait)');" in page                 # the script and the styles agree on what a phone is
    pane = page[page.index('<div id="pane">'):page.index('<div id="dock">')]; dock = page[page.index('<div id="dock">'):page.index("</main>")]
    assert [pane.count('id="%s"' % c) for c in ("changeCard", "viewerCard", "priceCard", "versionsCard")] == [1] * 4 and "proCard" not in page      # the part of the panel that scrolls (the list of pros left it in V50)
    assert dock.index('id="chatCard"') < dock.index('id="actionBar"') and 'id="actionBar"' not in page[:page.index('id="tools"')]   # Ask, then the two main buttons, at its foot
    assert '<div class="film" id="film"><div class="filmrow" id="versionStrip"' in page[page.index('<div id="drops">'):page.index('<div class="lip">')]   # the pictures of the visit, under the photo
    assert ".rollwrap.colors{display:grid;" in page and ".rollwrap.floors .roll{display:grid;" in page and "data-nudge" in page and ".nudge{display:block}" not in page   # wide: grids, no arrows
    assert "--panel:clamp(400px,calc(100vw - (100vh - 170px)*var(--ar,1.3333) - 56px),780px)" in page and "setProperty('--ar'" in page          # the panel takes what the photo cannot use
    # with a mouse (V39): what is under the pointer lights up, only in the drawing with marks (the plain one, which the lock compares, never shows it); the questions sit beside the room
    assert "const pic = S.pic, hov = marks && S.hover && !S.drag ? S.hover : null;" in page and "canvas.addEventListener('mousemove', hoverAt);" in page and "matchMedia('(hover:hover) and (pointer:fine)')" in page
    assert "html.inroom #askCard{inset:52px 16px 16px auto;width:var(--panel);background:none;" in page and "if (S.step !== 'design') return goStep('design');" in page
    # where a reply should go (V40): a pop-up after the list of pros, opened by the button at the foot of the list; the same boxes and the same words as before
    pop = page[page.index('<div class="pop" id="contactPop"'):page.index('<template id="sparkIcon">')]
    assert 'role="dialog" aria-modal="true" aria-labelledby="contactTitle" hidden>' in pop and '<h3 id="contactTitle">Where should a reply go?</h3>' in pop and 'id="contactClose" aria-label="Close"' in pop
    assert [pop.count('id="%s"' % f) for f in ("contactForm", "cFirst", "cTown", "cPhone", "cEmail", "cAgree", "cGoogleNote", "contactSend", "contactMsg", "proPrivacy", "proFine")] == [1] * 11
    assert "Nobody calls you until you say so." in pop and "Phone or email, one is enough." in pop and 'href="terms.html"' in pop and 'href="privacy.html"' in pop
    # the list of pros (V50): a pop-up of its own, in the place the zip code's was, outside the panel; everything it held as a card is in it
    card = page[page.index('<div class="pop top" id="proPop"'):page.index('<!-- where a reply should go')]
    assert 'role="dialog" aria-modal="true" aria-labelledby="proTitle" hidden>' in card and 'id="proPop"' not in pane and page.index('id="zipPop"') < page.index('id="proPop"') < page.index('id="contactPop"')
    assert [card.count('id="%s"' % f) for f in ("proBox", "proClose", "proTitle", "zipChange", "pickStep", "pickSub", "pickList", "googleBox", "googleTitle", "googleNote", "googleList", "googleCredits", "pickMsg", "pickGo", "pickNext")] == [1] * 15
    assert [page.count('id="%s"' % f) for f in ("pickList", "googleList", "pickNext", "zipChange", "proTitle")] == [1] * 5 and '<span class="gmaps" translate="no">Google Maps</span>' in card      # once each, with Google's credit beside its list
    assert "#proPop .box,#sendPop .box{max-width:520px;max-height:calc(100vh - 20px);max-height:calc(100dvh - 20px - env(safe-area-inset-top) - env(safe-area-inset-bottom));padding-bottom:20px}" in page      # as tall as the screen allows; it scrolls inside
    assert "closeZip(); $('pickStep').hidden = false; renderPick(); openPros();" in page and "scrollIntoView" not in page[page.index("async function findPros"):page.index("$('zipForm').onsubmit")]      # found: the list opens where the zip code was; nothing scrolls
    assert "if (M.trade === tradeNow(priced()) && !$('pickStep').hidden) return openPros(true);" in page                                   # the same look again: the list as it was left
    assert "$('zipChange').onclick = () => { closePros(); zipBack = true; openZip(); };" in page and "const leaveZip = () => { closeZip(); if (zipBack) openPros(true); };" in page
    assert "$('proPop').onclick = (e) => { if (e.target === $('proPop')) closePros(); };" in page and "$('proClose').onclick = closePros;" in page
    assert "if (S.step !== 'price') { closePros(); closeContact(); closeZip(); if (sendHook) sendHook.close(); }" in page and "closePros(); $('pickStep').hidden = true; $('talk').replaceChildren();" in page      # leaving the price, or a new room, puts it away
    # the zip code (V47): asked for in a pop-up at the top of the screen, where a phone's keyboard cannot cover it; the list keeps the way to change it
    zpop = page[page.index('<div class="pop top" id="zipPop"'):page.index('<!-- the pros this look needs')]
    assert 'role="dialog" aria-modal="true" aria-labelledby="zipTitle" hidden>' in zpop and [zpop.count('id="%s"' % f) for f in ("zipForm", "zip", "zipGo", "zipMsg", "zipClose", "zipWhy")] == [1] * 6
    assert 'inputmode="numeric"' in zpop and 'autocomplete="postal-code"' in zpop and 'maxlength="5"' in zpop and "Nobody is contacted yet." in zpop
    assert 'id="zipForm"' not in card and 'id="zip"' not in card and 'id="zipChange"' in card and page.count('id="zip"') == 1
    assert ".pop.top{align-items:flex-start;padding:calc(10px + env(safe-area-inset-top)) 10px 0}" in page and "$('zip').focus({ preventScroll: true }); $('zip').select();" in page
    assert page.count("const trade = tradeNow(priced()), d = await call('match/painters?zip=' + zip + '&trade=' + trade, null, 'GET');") == 1      # the request for the list is the one it always was
    assert "$('roomPop').classList.toggle('top', !!pop && pop.mode === 'edit');" in open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "account.js"), encoding="utf-8").read()
    assert 'id="contactForm"' not in card and '<div class="pickgo" id="pickGo" hidden><button class="btn" type="button" id="pickNext">' in card and ".pickgo{position:sticky;bottom:0;" in page
    assert "$('pickNext').onclick = () => { closePros(); openContact(); };" in page and "const leaveContact = () => { closeContact(); openPros(true); };" in page and "if (!n) closeContact();" in page
    assert "if (!$('contactPop').hidden) leaveContact(); else if (!$('zipPop').hidden) leaveZip(); else if (!$('proPop').hidden) closePros(); else if (sendHook) sendHook.close();" in page                # Escape steps back one pop-up
    assert "@media(max-width:699px){.action{padding:6px 16px}.action .acts .btn{min-height:44px;" in page      # a phone: the two main buttons are slimmer top to bottom (V41)
    assert "@media(max-width:699px){#tagList{display:none}}" in page and 'id="tagList" aria-label="Changes waiting to be made real"' in page      # a phone: the waiting changes are counted, not listed under the typing box
    # the lock: the reference the restyle is held against, recorded on V31, before the layout was touched (tests/browser_lock.py compares)
    lock = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "lock.json")))
    assert lock["base"].startswith("a46237b") and len(lock["engine"]) == 70 and len(lock["tables"]) == 14 and len(lock["pictures"]) == 20
    for name in ("call", "readPicture", "emptyRoom", "rebuildBase", "floorLight", "layFloor", "say", "priced", "setPaint", "setFloor", "dropThings", "restore"):
        assert name in lock["engine"] and re.search(r"(function|const) " + name + r"\b", page), name
    assert set(lock["messages"]) == {"GET match/sample?peek=1", "POST edit", "POST lab/finish", "POST scan", "POST segment"}



def test_accounts_show_only_when_connected_and_stay_out_of_the_engine():
    """The account screens (V43): Sign in in the top bar, a sign-in pop-up, Save, and My projects. All of it is hidden
    until the server says sign-in is connected, and its script only reads the room; it never changes it."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    page = open(os.path.join(here, "index.html"), encoding="utf-8").read()
    js = open(os.path.join(here, "account.js"), encoding="utf-8").read()
    assert page.rstrip().endswith('<script src="account.js?v=61"></script>\n<script src="pro.js?v=61"></script>\n</body>\n</html>')                         # after the page's own script, so it can read the room
    assert '<button type="button" class="chip" id="acctBtn" hidden>Sign in</button>' in page
    assert page.count('keeprow" hidden>') + page.count('keeprow filmkeep" hidden>') == 2 and page.count('class="chip saveroom"') + page.count('class="chip main saveroom"') == 2 and 'class="chip myprojects"' in page
    pop = page[page.index('<div class="pop" id="acctPop"'):page.index('<!-- a room of a project')]
    assert 'role="dialog" aria-modal="true" aria-labelledby="acctTitle" hidden>' in pop and 'id="googleBtn"' in pop and "No password to remember." in pop
    assert 'data-kind="home">My home</button>' in pop and 'data-kind="pro">My business</button>' in pop and 'href="terms.html"' in pop and 'href="privacy.html"' in pop
    assert 'id="signOut">Sign out</button>' in pop and 'id="acctDelete">Delete my account</button>' in pop and "It cannot be undone." in pop and pop.count('type="password"') == 1 and 'id="acctCode" type="password" autocomplete="off"' in pop
    # the script: its own routes, its own header, the session in the browser's keeping; nothing of the engine's is called to change the room
    # (since V46 it asks for one thing of the AI, a new room's photo to be read, exactly as the first screen does: see the rooms check below)
    assert "API + '/api/account' + path" in js and "'X-Account': token() || mem" in js and "localStorage.setItem(KEY, t)" in js and "https://accounts.google.com/gsi/client" in js
    for changer in ("setPaint(", "setFloor(", "setFloorOpt(", "act(", "keep(before", "call(", "finish(", "say("):
        assert changer not in js, changer
    # opening a saved room goes through the page's own doors: openRoom, goVersion and restore, each called once, in enter()
    assert js.count("await openRoom(first.seg, false, { empty, scan: idx.scan, quiet: !!how.quiet });") == 1 and js.count("restore({") == 1 and js.count("goVersion(") == 1      # one way to put a kept room on the screen, shared since V57 with a room opened from a proposal
    assert "async function openRoom(seg, sample, saved) {" in page and "if (!sample && !(saved && saved.scan)) sizeRoom(run);" in page
    assert "draw(full.getContext('2d'), false)" in js and "tags().map((g) => g.text)" in js and "priced()" in js and "tradeOf(p)" in js      # what it reads
    # the server hands the script out, and the image carries it
    from ai_beta import app as A
    r = A.app.test_client().get("/account.js")
    assert r.status_code == 200 and b"const Acct" in r.data and r.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert "account.js pro.js /app/" in open(os.path.join(here, "Dockerfile"), encoding="utf-8").read()      # (pro.js: a business account's own price, V54)
    privacy = open(os.path.join(here, "privacy.html"), encoding="utf-8").read()
    assert "<h2>If you make an account</h2>" in privacy and "HueQuote never sees your Google password." in privacy and "“Delete my account” in My projects" in privacy


def test_the_rooms_of_a_project_show_by_name_and_a_room_is_added_the_way_the_first_screen_opens_one():
    """Rooms in a project (V46): a row of room names (in the top bar on a wide screen, first in the panel on a phone),
    and a pop-up to add a room or rename or remove one. A room is added from a photo made and read exactly as the
    first screen does it, after the same yes to the photo being processed. The engine is not touched."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    page = open(os.path.join(here, "index.html"), encoding="utf-8").read()
    js = open(os.path.join(here, "account.js"), encoding="utf-8").read()
    row = '<div class="%s" id="%s" role="group" aria-label="Rooms in this project" hidden></div>'
    bar = page[page.index('<div class="bar">'):page.index("<!-- 1. the door")]
    assert row % ("roomtabs", "roomTabs") in bar and page.index('<div id="pane">') < page.index(row % ("roomrow", "roomRow")) < page.index('id="changeCard"')
    pop = page[page.index('<div class="pop" id="roomPop"'):page.index('<template id="sparkIcon">')]
    assert 'role="dialog" aria-modal="true" aria-labelledby="roomTitle" hidden>' in pop and 'id="roomGo" disabled>Open this room</button>' in pop and 'id="roomRemove">Remove this room</button>' in pop
    assert '<input type="checkbox" id="roomConsent"><span>I agree to send this photo to OpenAI and Fal.ai for processing.</span>' in pop and "It is not saved." in pop and pop.count('type="password"') == 1
    # the way in is shut until there is a photo, a yes, and (while the preview is private) the access code
    assert "$('roomGo').disabled = !(pop && pop.mode === 'add' && pop.photo && $('roomConsent').checked && (FREE_USE || $('code').value.trim().length >= 24))" in js
    # the photo is made by the page's own picture maker and read by the request the first screen sends; that is all the script asks of the AI
    assert "S.photo = await photoOf(file);" in page and "pop.photo = await photoOf(file);" in js and "c.toDataURL('image/jpeg', 0.92)" in page
    assert "const seg = await call('segment', { photo: S.photo });" in page and js.count("callWhenFree(") == 1 and "seg = await callWhenFree('segment', { photo });" in js and js.count("await openRoom(seg, false);") == 1
    # the page calls the row whenever it draws the screen or leaves the room; the script fills it
    assert "let roomsHook = null;" in page and page.count("if (roomsHook) roomsHook();") == 2 and "roomsHook = rooms;" in js
    # nothing new is kept in the browser: still only the session
    assert js.count("localStorage.setItem(") == 1 and "document.cookie" not in js
    assert js.count("sessionStorage") == 3 and js.count("sessionStorage.getItem(tryKey)") + js.count("sessionStorage.setItem(tryKey,") + js.count("sessionStorage.removeItem(tryKey)") == 3      # V57: the look being tried in a room from a proposal, for that tab only
    # a page a browser still holds from before V46 does not run half of this script
    assert "if (!document.getElementById('roomPop')) return { ready: false, kept: () => false };" in js
    import json
    lock = json.load(open(os.path.join(here, "tests", "lock.json")))
    for name in ("callWhenFree", "segUnits", "stageFrom", "restore", "loadImage"):      # what the script leans on is held fixed
        assert name in lock["engine"], name


def test_a_new_project_starts_from_my_projects_with_a_photo_of_its_first_room():
    """New project (V50): a button at the top of My projects. It opens the pop-up a room is added with, so the way in is
    the same (a photo, a yes, and the access code while the preview is private) and the photo is read by the one
    request the first screen sends. The room it opens starts a project of its own and is kept from the start. A room
    that is on the screen is saved first; one that was left for the door is not touched."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    page = open(os.path.join(here, "index.html"), encoding="utf-8").read()
    js = open(os.path.join(here, "account.js"), encoding="utf-8").read()
    server = open(os.path.join(here, "ai_beta", "accounts.py"), encoding="utf-8").read()
    mine = page[page.index('<div id="acctMine" hidden>'):page.index("<!-- a room of a project")]
    assert '<button type="button" class="btn outline" id="projNew">+ New project</button>' in mine and mine.index('id="projNew"') < mine.index('id="projList"') and page.count('id="projNew"') == 1
    assert "Nothing saved yet. Start a new project here, or open a room and tap Save this room." in mine
    assert "pop = { mode: 'add', photo: '', fresh: true };" in js and "showRoom('New project', 'A project starts with its first room." in js and js.count("$('roomGo').onclick = ") == 1      # one pop-up, one way through it
    assert js.count("callWhenFree(") == 1 and js.count("await openRoom(seg, false);") == 1                       # still the one request to the AI, and the page's own way of opening a room
    assert "const roomOpen = () => !!S.pic && !!S.raw && !S.sample && !$('stage').hidden;" in js and "fresh = !!pop.fresh, here = roomOpen()," in js and "      if (here) {\n" in js      # only a room that is on the screen is saved first
    assert "const pid = fresh ? 0 : saved.id;" in js and "next = { name, into: pid, fresh }; S.photo = photo;" in js                    # its room joins no project: it starts one
    assert "const due = () => (kept() ? mark() !== saved.mark : !!(local.into || local.fresh));" in js           # and is kept by itself until it is in
    assert "if (sample && S.pic === picWas) S.sample = sample;" in js                                            # a photo that cannot be read leaves the sample room as it was
    words = "That is the most projects one account can keep. Delete one to add another."                         # said before a photo is read, in the server's own words
    assert "MAX_PROJECTS = 60" in js and "MAX_PROJECTS = 60\n" in server and words in js and words in server and "projects.length + (loose && !local.into ? 1 : 0) >= MAX_PROJECTS" in js
    # a page from before V50 that a browser still holds has neither the button nor the line of small print: the script steps around both
    assert "if ($('projNew')) $('projNew').onclick = newProject;" in js and "const el = $('roomFine'); if (el) el.textContent = text;" in js and js.count("$('roomFine')") == 1
    assert '<p class="fine" id="roomFine">' in page


def test_one_price_for_the_project_uses_the_pages_own_sums_and_asks_the_jobs_questions_once():
    """One price for the project (V48). The price screen has a place for the project's rooms and their total, which
    account.js fills through a hook. A room that is not open is priced by the page's own priced(), unchanged and under
    lock, run on what is kept of that room. On the way to a price, a question that already has an answer is not shown."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    page = open(os.path.join(here, "index.html"), encoding="utf-8").read()
    js = open(os.path.join(here, "account.js"), encoding="utf-8").read()
    card = page[page.index('id="priceCard"'):page.index('id="versionsCard"')]
    assert '<h3 id="priceTitle">Price for this look</h3>' in card and card.index('id="priceNote"') < card.index('<div id="projPrice" hidden>') < card.index('id="proBtn"')
    assert '<div id="projLines"></div>' in card and 'id="projNote"' in card
    assert "let priceHook = null;" in page and page.count("if (priceHook) priceHook();") == 2 and "roomsHook = rooms; priceHook = projectPrice;" in js
    # the sums are the page's: priced() and what it leans on are under lock, and the script only calls them
    import json
    lock = json.load(open(os.path.join(here, "tests", "lock.json")))
    for name in ("priced", "asking", "lookSpec", "surfName", "estimate", "floorRate", "tradeOf", "priceLines"):
        assert name in lock["engine"], name
    for table in ("QUESTIONS", "RATE_DEFAULTS", "FLOOR_RATES", "STAIR_RATES", "OLD_FLOOR", "FURNITURE_FEE"):
        assert table in lock["tables"], table
    assert "const p = priced(), asks = asking();" in js and "} finally { Object.assign(S, was); }" in js      # the open room's own colors, floor, size and answers are always put back
    assert "function priced(" not in js and "estimate(" not in js and "RATE" not in js
    # what is asked once for the job, and what is asked for each room
    assert "if (asks.includes('supply') && ans.supply) j.supply = ans.supply;" in js and "j.stairsRoom = rid;" in js and "surfaces: pic.surfaces.slice()," in js
    # questions: on the way to the price the next one is the next without an answer; "Change my answers" goes through them all
    assert "const next = S.askAll ? (S.askAt < list.length - 1 ? S.askAt + 1 : -1) : list.findIndex((q, i) => i > S.askAt && !S.ans[q]);" in page
    assert "S.askAt = at; S.askAll = false; goStep('ask');" in page and "$('askAgain').onclick = () => { S.askAt = 0; S.askAll = true; goStep('ask'); };" in page


def test_free_use_is_the_servers_to_decide_and_the_page_only_follows():
    """Free use (V45): the page makes a room without an access code only when the server says free use is on; the code
    box then carries the session of whoever is signed in, through the request the page has always sent."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    page = open(os.path.join(here, "index.html"), encoding="utf-8").read()
    js = open(os.path.join(here, "account.js"), encoding="utf-8").read()
    assert "let FREE_USE = false;" in page and "(FREE_USE || $('code').value.trim().length >= 24)" in page                # off until told otherwise
    assert 'id="codeField"' in page and 'id="codeLink" style="margin-top:10px" hidden>I have an access code</button>' in page
    assert "'Authorization': 'Bearer ' + $('code').value.trim()" in page                                                  # the request itself is as it always was
    assert "FREE_USE = open;" in js and "box.value = user ? (token() || mem) : ''; ready();" in js and "if (box.dataset.typed || !(free && free.on)) return;" in js
    assert "/Sign in for \\d+ more|Sign in to get more/.test(text)" in js and "API + '/api/account/allowance'" in js      # (V58: or when signing in is the way to buying more)
    server = open(os.path.join(here, "ai_beta", "app.py"), encoding="utf-8").read()
    assert server.count('refuse("segment")') == 1 and 'refuse("empty" if' in server and "allow.settle(resp.status_code)" in server
    assert 'def authorized():' in server and server.count("if not authorized():") == 1                                    # the older page's touch-up route stays behind the access code
    admin = open(os.path.join(here, "admin.html"), encoding="utf-8").read()
    assert 'id="freeLine"' in admin and "call('free')" in admin
    assert 'id="payLine"' in admin and "call('pay')" in admin and "Renewals and refunds are in Stripe." in admin      # V61: what has been sold, beside it (tests/test_pay.py)
    assert "<strong>Free use.</strong>" in open(os.path.join(here, "privacy.html"), encoding="utf-8").read()


def test_the_furniture_loading_bar_only_reads_where_the_furniture_stands():
    """V59: while a room's furniture is still being got ready, a small bar stands at the top of the photo. It is walked
    through in a real browser by tests/browser_furnbar.py; here, that it is on the photo and changes nothing."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    page = open(os.path.join(here, "index.html"), encoding="utf-8").read()
    assert page.count('id="furnBar"') == 1 and 'id="furnText">Furniture is loading</span>' in page and page.count('id="furnMeter"') == 1
    assert page.index('<div class="photo">') < page.index('id="furnBar"') < page.index('id="toast"')                      # on the photo itself
    assert 'class="furnbar glass" id="furnBar" role="status" aria-live="polite" hidden>' in page                              # the thin glass of the other things on the photo, read out, and not there until needed
    look = page[page.index(".furnbar{position:absolute"):page.index("@media(prefers-reduced-motion:reduce){.furnbar")]
    assert "pointer-events:none" in look and "left:50%;transform:translateX(-50%)" in look                                   # a tap where it stands goes through to the photo
    assert "@media(prefers-reduced-motion:reduce){.furnbar,.furnbar .track b{transition:none}}" in page
    part = page[page.index("const furnSince = new WeakMap()"):page.index("setInterval(furnBar, 400);")]
    assert "pic.emptying === 'running'" in part and "!S.sample" in part and "'Furniture is loading'" in part and "'Furniture is ready'" in part
    for never in ("emptying =", "emptied =", "emptyRoom(", "call(", "callWhenFree(", "fetch(", "flash("):                     # it reads; it starts nothing, asks for nothing and says nothing else
        assert never not in part.replace("emptying ===", "").replace("emptied ===", ""), never
