"""Rooms in a project, in a real browser, against the local stand-in server (tests/run_local.py, where Google is
stood in for: the "signed note" is test:<email>). The row of rooms, adding a room (sign-in first for a visitor),
going from room to room with each one exactly as it was left and nothing asked of the AI, furniture that was moved
and not made real, a kept room saving itself, renaming and removing a room, and My projects with its rooms.

    python tests/run_local.py &        then        python tests/browser_rooms.py [folder for screenshots]
    and, on a server started afresh:               ROOMS=fresh python tests/browser_rooms.py [folder for screenshots]

The second run is a new project started from My projects (V50). It is kept apart because the stand-in server's daily
allowance of AI does not stretch to every part in one go.
"""
import asyncio, json, os, sys
from playwright.async_api import async_playwright

BASE = "http://localhost:8765/"; CODE, OWNER = "local-test-access-code-000000", "local-owner-password"
ROOM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "room.jpg")
SHOTS = sys.argv[1] if len(sys.argv) > 1 else ""
GOOGLE = "Acct.withGoogle({ credential: 'test:%s' })"
CHIPS = "[...document.querySelectorAll('#%s .roomchip')].map((b) => b.querySelector('span').textContent + (b.getAttribute('aria-pressed') === 'true' ? '*' : ''))"
SUM = "(() => { const c = document.createElement('canvas'); c.width = S.pic.w; c.height = S.pic.h; const x = c.getContext('2d', { willReadFrequently: true }); draw(x, false); const d = x.getImageData(0, 0, c.width, c.height).data; let s = 0; for (let i = 0; i < d.length; i += 4) s = (Math.imul(s, 31) + d[i] * 3 + d[i + 1] * 5 + d[i + 2] * 7) >>> 0; return s; })()"
STATE = "({ ans: S.ans, paint: S.paint, floor: S.floorKey, opt: S.floorOpt, turn: Math.round(S.turn * 1000), tags: tags().map((g) => g.text), baked: !!S.pic.baked, staged: S.staged, versions: V.map((v) => [!!v.first, !!v.only, v.label || '']), scan: S.scan, total: priced().total, size: [S.pic.w, S.pic.h], things: S.pic.things.map((t) => [t.label, Math.round(t.ax), Math.round(t.ay), t.grow, t.flip, t.hidden, t.copy]) })"
KEEP = "(() => { const c = document.createElement('canvas'); c.width = S.pic.w; c.height = S.pic.h; const x = c.getContext('2d', { willReadFrequently: true }); draw(x, false); window.__was = x.getImageData(0, 0, c.width, c.height).data; return window.__was.length; })()"
DIFF = "(() => { const c = document.createElement('canvas'); c.width = S.pic.w; c.height = S.pic.h; const x = c.getContext('2d', { willReadFrequently: true }); draw(x, false); const d = x.getImageData(0, 0, c.width, c.height).data, w = window.__was; if (!w || w.length !== d.length) return 999; let s = 0, worst = 0; for (let i = 0; i < d.length; i++) { const k = Math.abs(d[i] - w[i]); s += k; if (k > worst) worst = k; } return [s / d.length, worst]; })()"
AI = {"POST segment", "POST edit", "POST scan", "POST lab/finish", "POST retouch"}


async def shot(pg, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True); await pg.wait_for_timeout(450); await pg.screenshot(path=os.path.join(SHOTS, name + ".png"))


async def open_room(pg):
    await pg.set_input_files("#library", ROOM)
    await pg.wait_for_selector("#setup:not([hidden])"); await pg.fill("#code", CODE); await pg.check("#consent"); await pg.click("#buildBtn")
    await pg.wait_for_selector("#stage:not([hidden])", timeout=60000)
    await pg.wait_for_function("S.pic && S.pic.emptying === 'ready' && !!S.scan && S.scan !== 'running'", timeout=60000)


async def toast(pg, text):
    await pg.wait_for_function("document.getElementById('toast').classList.contains('on') && document.getElementById('toast').textContent.includes(%r)" % text, timeout=30000)


async def added(pg, rooms):
    """The new room is open and has joined the project, which now has this many rooms, every one kept whole."""
    await pg.wait_for_function("document.getElementById('waitSheet').hidden && Acct.kept() && Acct.projects[0] && Acct.projects[0].rooms.length === %d && Acct.projects[0].rooms.every((r) => r.whole)" % rooms, timeout=90000)
    await pg.wait_for_function("S.pic.emptying === 'ready' && !!S.scan && S.scan !== 'running' && !S.busy", timeout=60000)


def watch(pg):
    asked, sent = [], []
    pg.on("request", lambda r: asked.append(r.method + " " + r.url.split("/api/", 1)[1].split("?")[0]) if "/api/" in r.url and "/api/account/" not in r.url else None)
    pg.on("request", lambda r: sent.append(r.url.rsplit("/", 1)[1]) if "/parts/" in r.url and r.method == "POST" else None)
    return asked, sent


async def phone(b):
    ctx = await b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True); pg = await ctx.new_page(); errs = []
    pg.on("pageerror", lambda e: errs.append(str(e))); asked, sent = watch(pg)
    await pg.goto(BASE); await pg.wait_for_function("Acct.ready")
    assert not await pg.locator("#roomTabs").is_visible() and not await pg.locator("#roomRow").is_visible()      # no room, no row
    await open_room(pg); await pg.wait_for_timeout(600)
    # a visitor's room: its name, dark, and the way to add another. First in the panel, right under the photo, on every tab.
    assert await pg.evaluate(CHIPS % "roomRow") == ["Room 1*", "+ Add a room"] and not await pg.locator("#roomTabs").is_visible()
    row, stage, card = [await pg.locator(q).bounding_box() for q in ("#roomRow", "#stage", "#changeCard")]
    assert stage["y"] + stage["height"] - 2 <= row["y"] and row["y"] + row["height"] <= card["y"] + 1 and row["height"] <= 46, (row, stage, card)
    assert (await pg.locator("#roomRow .roomchip").first.bounding_box())["height"] >= 34 and await pg.evaluate("document.documentElement.scrollWidth <= innerWidth")
    for tab in ("ask", "versions", "change"):
        await pg.tap("#tabBar [data-tab=%s]" % tab); assert await pg.locator("#roomRow").is_visible(), tab
    await shot(pg, "rooms-1-row")
    # the room that is open is renamed from its own name: a tap, a common name, Save. No account is needed for that.
    await pg.tap("#roomRow .roomchip[aria-pressed=true]"); await pg.wait_for_selector("#roomPop:not([hidden])")
    await pg.wait_for_timeout(450); box, field, save = [await pg.locator(q).bounding_box() for q in ("#roomBox", "#roomName", "#roomSave")]
    assert box["y"] <= 24 and field["y"] + field["height"] <= 844 * 0.3 and save["y"] + save["height"] <= 844 * 0.55, (box, field, save)      # a name is typed at the top of the screen, where a phone's keyboard cannot cover it (V47)
    assert await pg.inner_text("#roomTitle") == "This room" and await pg.input_value("#roomName") == "Room 1" and not await pg.locator("#roomRemove").is_visible() and not await pg.locator("#roomAdd").is_visible()
    await pg.locator("#roomNames .chip", has_text="Kitchen").tap(); assert await pg.input_value("#roomName") == "Kitchen"
    await shot(pg, "rooms-2-this-room")
    await pg.tap("#roomSave")
    assert not await pg.locator("#roomPop").is_visible() and await pg.evaluate(CHIPS % "roomRow") == ["Kitchen*", "+ Add a room"] and not await pg.evaluate("document.documentElement.classList.contains('popping')")
    await pg.evaluate("(() => { setPaint('walls', '#B9C4A7'); setFloor('natural'); renderAll(); })()")
    await pg.evaluate("document.getElementById('priceBtn').click()")      # the questions for its price are answered once: they come back with the room
    for _ in range(6):
        if await pg.is_hidden("#askCard"): break
        await pg.locator("#askList .opt").first.tap(); await pg.wait_for_timeout(500)
    await pg.wait_for_function("S.step === 'price'"); await pg.evaluate("goStep('design')")
    assert len(await pg.evaluate("Object.keys(S.ans)")) >= 3
    # adding a room takes an account: the sign-in says why, and when it is done the pop-up for the new room is there
    await pg.tap("#roomRow .roomchip.add"); await pg.wait_for_selector("#acctPop:not([hidden])")
    assert await pg.inner_text("#acctTitle") == "Sign in to add a room" and "More rooms in one project come with a free account" in await pg.inner_text("#acctWhy") and not await pg.locator("#roomPop").is_visible()
    await pg.evaluate(GOOGLE % "rosa@example.com"); await pg.wait_for_selector("#acctKind:not([hidden])"); await pg.tap("#acctKind [data-kind=home]")
    await pg.wait_for_selector("#roomPop:not([hidden])")
    await pg.wait_for_timeout(450); box = await pg.locator("#roomBox").bounding_box()
    assert abs(box["y"] + box["height"] - 844) < 1.5 and not await pg.evaluate("document.getElementById('roomPop').classList.contains('top')"), box      # adding a room is still a sheet from the bottom: it is tall, and its name box is well up the screen
    assert not await pg.locator("#acctPop").is_visible() and await pg.inner_text("#roomTitle") == "Add a room" and "It joins this project" in await pg.inner_text("#roomWhy")
    assert await pg.locator("#roomAdd").is_visible() and not await pg.locator("#roomEdit").is_visible() and await pg.get_attribute("#roomName", "placeholder") == "Room 2"
    # it waits for a photo and for the same yes as the first screen (already given in this visit, so it is ticked); the access code is already typed
    assert await pg.is_disabled("#roomGo") and await pg.is_checked("#roomConsent") and not await pg.locator("#roomCodeField").is_visible() and not await pg.locator("#roomThumb").is_visible()
    await pg.locator("#roomNames .chip", has_text="Kitchen").tap(); assert await pg.input_value("#roomName") == "Kitchen 2"      # a name the project has gets a number
    await pg.locator("#roomNames .chip", has_text="Bedroom").tap(); assert await pg.input_value("#roomName") == "Bedroom"
    await pg.set_input_files("#roomFile", ROOM); await pg.wait_for_selector("#roomThumb:not([hidden])")
    assert not await pg.is_disabled("#roomGo") and await pg.inner_text("#roomPick") == "Choose another photo"
    await pg.uncheck("#roomConsent"); assert await pg.is_disabled("#roomGo") and not await pg.is_checked("#consent")
    await pg.check("#roomConsent"); assert not await pg.is_disabled("#roomGo") and await pg.is_checked("#consent")
    await shot(pg, "rooms-3-add-a-room")
    was, look = await pg.evaluate(STATE), await pg.evaluate(SUM)
    asked.clear(); sent.clear()
    await pg.tap("#roomGo"); await pg.wait_for_selector("#waitSheet:not([hidden])")
    assert not await pg.locator("#roomPop").is_visible() and (await pg.get_attribute("#waitPhoto", "src")).startswith("data:image/jpeg")
    await added(pg, 2)
    # the room that was left is kept whole (its photo, its furniture-free picture, the two pictures a request to pros would go out with, its index) before the new photo is read; then the new room joins
    assert sent[:5] == [sent[0], "empty", "before", "look", "index"] and sent[0].startswith("p") and asked[0] == "POST segment" and sorted(set(asked)) == ["POST edit", "POST scan", "POST segment"], (sent, asked)
    p = (await pg.evaluate("Acct.projects"))[0]
    assert p["name"].startswith("My project, ") and [(r["name"], r["whole"]) for r in p["rooms"]] == [("Kitchen", True), ("Bedroom", True)] and "Sage walls" in p["rooms"][0]["summary"]["colors"]
    assert await pg.evaluate(CHIPS % "roomRow") == ["Kitchen", "Bedroom*", "+ Add a room"] and await pg.evaluate("[tags().length, H.length, S.step]") == [0, 0, "design"]
    await pg.evaluate("(() => { setPaint('walls', '#2F4058'); renderAll(); })()")
    await shot(pg, "rooms-4-two-rooms")
    # back to the first room with a tap: exactly as it was left, to the pixel, and nothing asked of the AI. The room left behind is kept as it is now.
    bed, bedlook = await pg.evaluate(STATE), await pg.evaluate(SUM)
    asked.clear(); sent.clear()
    await pg.locator("#roomRow .roomchip").first.tap(); await toast(pg, "Kitchen is open, as you left it.")
    assert await pg.evaluate(STATE) == was and await pg.evaluate(SUM) == look and not (set(asked) & AI), (asked, was)
    assert await pg.evaluate("[S.pic.emptying, S.pic.emptied, typeof S.scan, H.length, R.length]") == ["ready", True, "object", 0, 0] and await pg.evaluate(CHIPS % "roomRow") == ["Kitchen*", "Bedroom", "+ Add a room"]
    assert "index" in sent, sent                                                                                    # the bedroom, with its navy walls
    asked.clear()
    await pg.locator("#roomRow .roomchip").nth(1).tap(); await toast(pg, "Bedroom is open, as you left it.")
    assert await pg.evaluate(STATE) == bed and await pg.evaluate(SUM) == bedlook and not (set(asked) & AI), asked
    # a new visit: My projects shows the project with its rooms by name, and a room's name opens that room
    await pg.reload(); await pg.wait_for_function("Acct.user && Acct.projects.length === 1 && Acct.projects[0].rooms.length === 2"); asked.clear()
    await pg.tap("#acctBtn"); await pg.wait_for_selector("#projList .proj")
    assert "2 rooms" in await pg.inner_text("#projList .proj small") and await pg.evaluate("[...document.querySelectorAll('#projList .rooms .roomchip')].map((b) => b.textContent)") == ["Kitchen", "Bedroom"]
    assert await pg.inner_text("#projList .proj .chip.main") == "Open" and await pg.locator("#codeAsk").is_visible()
    await shot(pg, "rooms-5-my-projects")
    await pg.fill("#acctCode", CODE); await pg.locator("#projList .rooms .roomchip").nth(1).tap(); await toast(pg, "Opened “Bedroom”, as you saved it.")
    assert await pg.evaluate(STATE) == bed and await pg.evaluate(SUM) == bedlook and not (set(asked) & AI) and await pg.evaluate(CHIPS % "roomRow") == ["Kitchen", "Bedroom*", "+ Add a room"]
    # a room is removed with two taps from its own pop-up; the project's first room opens in its place. The last room has no Remove.
    await pg.tap("#roomRow .roomchip[aria-pressed=true]"); await pg.wait_for_selector("#roomPop:not([hidden])")
    assert await pg.locator("#roomRemove").is_visible() and await pg.inner_text("#roomRemove") == "Remove this room"
    await pg.tap("#roomRemove"); assert await pg.inner_text("#roomRemove") == "Tap again to remove Bedroom" and await pg.evaluate("Acct.projects[0].rooms.length") == 2
    await pg.tap("#roomRemove"); await toast(pg, "Kitchen is open, as you left it.")
    assert await pg.evaluate(CHIPS % "roomRow") == ["Kitchen*", "+ Add a room"] and await pg.evaluate("Acct.projects[0].rooms.map((r) => r.name)") == ["Kitchen"] and await pg.evaluate(STATE) == was
    await pg.tap("#roomRow .roomchip[aria-pressed=true]"); await pg.wait_for_selector("#roomPop:not([hidden])")
    assert not await pg.locator("#roomRemove").is_visible()
    # a kept room is renamed on the server, and an empty name is not taken
    await pg.fill("#roomName", "   "); await pg.tap("#roomSave"); assert "Type a name" in await pg.inner_text("#roomMsg")
    await pg.fill("#roomName", "Kitchen and pantry"); await pg.keyboard.press("Enter"); await pg.wait_for_function("Acct.projects[0].rooms[0].name === 'Kitchen and pantry'")
    assert await pg.evaluate(CHIPS % "roomRow") == ["Kitchen and pantry*", "+ Add a room"] and not await pg.locator("#roomPop").is_visible()
    # the price is one step on: the row steps aside there, and Back on a kept room says it is saved
    await pg.evaluate("document.getElementById('priceBtn').click()")
    await pg.wait_for_function("S.step === 'price'"); assert not await pg.locator("#roomRow").is_visible() and await pg.is_hidden("#askCard")      # straight to the price: nothing is asked twice
    await pg.evaluate("goStep('design')"); assert await pg.locator("#roomRow").is_visible()
    # Back, with something changed a moment ago that has not been saved yet: it is saved on the way out
    rid = await pg.evaluate("(() => { Acct.every = 0; setPaint('walls', '#B9785A'); renderAll(); return Acct.saved.room; })()")
    await pg.tap("#againBtn"); await toast(pg, "Tap the arrow again to leave this room. It is saved in My projects.")
    await pg.tap("#againBtn"); await pg.wait_for_selector("#intro:not([hidden])")
    assert not await pg.locator("#roomRow").is_visible() and await pg.evaluate("Acct.projects[0].rooms[0].whole") is True
    left = await pg.evaluate("fetch(API + '/api/account/rooms/%d/parts/index', { headers: { 'X-Account': localStorage.getItem('hqAccount') } }).then((r) => r.json())" % rid)
    assert left["state"]["paint"]["walls"].upper() == "#B9785A", left["state"]
    assert errs == [], errs
    await ctx.close()


async def computer(b):
    ctx = await b.new_context(viewport={"width": 1440, "height": 800}); pg = await ctx.new_page(); errs = []
    pg.on("pageerror", lambda e: errs.append(str(e))); asked, sent = watch(pg)
    await pg.goto(BASE); await pg.wait_for_function("Acct.ready")
    await pg.evaluate(GOOGLE % "theo@example.com"); await pg.wait_for_function("Acct.user")
    await open_room(pg); await pg.wait_for_timeout(600)
    # on a wide screen the rooms are in the top bar, between the name and the account; the panel has no row, and nothing scrolls
    assert await pg.evaluate(CHIPS % "roomTabs") == ["Room 1*", "+ Add a room"] and not await pg.locator("#roomRow").is_visible()
    tabs, brand, acct, photo = [await pg.locator(q).bounding_box() for q in ("#roomTabs", ".bar .brand", "#acctBtn", ".photo")]
    assert tabs["y"] + tabs["height"] <= photo["y"] + 1 and brand["x"] + brand["width"] < tabs["x"] and tabs["x"] + tabs["width"] <= acct["x"] and await pg.evaluate("document.documentElement.scrollHeight <= innerHeight")
    # furniture that is moved, turned round, copied and taken out, and not made real, stays that way: here on the photo itself
    n = await pg.evaluate("S.pic.things.length"); assert n >= 3, n
    await pg.evaluate("(() => { setPaint('walls', '#B9C4A7'); const t = S.pic.things; S.sel = [t[0]]; document.getElementById('biggerBtn').click(); S.sel = [t[0]]; document.getElementById('flipBtn').click(); S.sel = [t[0]]; document.getElementById('copyBtn').click(); dropThings([t[1]]); S.sel = []; renderAll(); })()")
    # …and one seen from another side, as "See it in 3D" leaves it: its own picture in place of the cut-out
    await pg.evaluate("(() => { const u = S.pic.things[2], c = document.createElement('canvas'); c.width = u.cutout.width; c.height = Math.max(8, Math.round(u.cutout.height * 0.8)); const x = c.getContext('2d'); x.fillStyle = '#7A4B2A'; x.fillRect(2, 2, c.width - 4, c.height - 4); act(() => { u.sprite = c; u.fit = u.cutout.height / c.height; }, true); })()")
    was, look = await pg.evaluate(STATE), await pg.evaluate(SUM)
    assert was["staged"] and len(was["things"]) == n + 1 and any("copy" in t[0] for t in was["things"]) and any("removed" in g for g in was["tags"]) and any("moved" in g for g in was["tags"]) and any("turned" in g for g in was["tags"]), was
    # signed in already: Add a room goes straight to the pop-up; a second room joins a project made for the two
    await pg.click("#roomTabs .roomchip.add"); await pg.wait_for_selector("#roomPop:not([hidden])")
    box = await pg.locator("#roomBox").bounding_box(); assert abs(box["x"] + box["width"] / 2 - 720) < 2 and box["width"] <= 520
    await pg.fill("#roomName", "Home office"); await pg.set_input_files("#roomFile", ROOM); await pg.wait_for_selector("#roomThumb:not([hidden])")
    await shot(pg, "rooms-6-computer-add")
    await pg.click("#roomGo"); await added(pg, 2)
    assert await pg.evaluate(CHIPS % "roomTabs") == ["Room 1", "Home office*", "+ Add a room"] and await pg.evaluate("document.documentElement.scrollHeight <= innerHeight")
    await shot(pg, "rooms-7-computer")
    asked.clear()
    await pg.locator("#roomTabs .roomchip").first.click(); await toast(pg, "Room 1 is open, as you left it.")
    assert await pg.evaluate(STATE) == was and await pg.evaluate(SUM) == look and not (set(asked) & AI), (asked, await pg.evaluate(STATE), was)
    # the furniture can still be put back, one change at a time, as before it was left
    await pg.evaluate("document.querySelector('#tagList button').click()"); assert len((await pg.evaluate(STATE))["tags"]) == len(was["tags"]) - 1
    await pg.evaluate("undo()"); assert await pg.evaluate(STATE) == was and await pg.evaluate(SUM) == look
    # …and on an AI picture: the room under its furniture is kept with it, so nothing is asked of the AI to bring it back
    await pg.evaluate("say('add a tall plant by the window')"); await pg.wait_for_function("S.pic.baked && !S.busy", timeout=90000)
    await pg.evaluate("(() => { S.sel = [S.pic.things[0]]; document.getElementById('biggerBtn').click(); })()")
    await pg.wait_for_function("S.pic.emptying === 'ready'", timeout=90000)
    await pg.evaluate("(() => { const t = S.pic.things[0]; S.sel = [t]; document.getElementById('biggerBtn').click(); S.sel = [t]; document.getElementById('flipBtn').click(); setPaint('walls', '#2F4058'); S.sel = []; renderAll(); })()")
    ai = await pg.evaluate(STATE); await pg.evaluate(KEEP)
    assert ai["baked"] and ai["staged"] and any("moved" in g for g in ai["tags"]) and "Navy walls" in ai["tags"], ai
    sent.clear(); await pg.locator("#roomTabs .roomchip").nth(1).click(); await toast(pg, "Home office is open, as you left it.")
    assert "stage" in sent and "index" in sent, sent
    asked.clear(); await pg.locator("#roomTabs .roomchip").first.click(); await toast(pg, "Room 1 is open, as you left it.")
    diff = await pg.evaluate(DIFF)
    assert await pg.evaluate(STATE) == ai and diff[0] < 0.6 and not (set(asked) & AI), (diff, asked)      # the same room; the picture under the furniture was kept as a JPEG, so a hair's difference
    assert await pg.evaluate("[S.pic.emptying, S.pic.emptied, S.staged]") == ["ready", True, True]
    await shot(pg, "rooms-8-ai-picture-back")
    # a picture the server holds stays in the room when it is saved again, whether or not it has been fetched again in this visit
    uids = await pg.evaluate("V.map((v) => v.uid)"); assert len(uids) == 2 and all(uids), uids
    await pg.evaluate("(() => { V[0].seg = null; setPaint(3, '#EFEAE0'); renderAll(); })()")
    sent.clear(); await pg.click("#film .saveroom"); await toast(pg, "Saved again.")
    again = await pg.evaluate("fetch(API + '/api/account/rooms/' + Acct.saved.room + '/parts/index', { headers: { 'X-Account': localStorage.getItem('hqAccount') } }).then((r) => r.json())")
    assert sent == ["look", "index"] and [m["part"] for m in again["versions"]] == uids and set(uids) <= set(again["parts"]), (sent, again["parts"])      # (the room looks different, so the picture of how it looks goes too; no picture of the room itself does)
    assert await pg.evaluate("fetch(API + '/api/account/rooms/' + Acct.saved.room + '/parts/' + V[0].uid, { headers: { 'X-Account': localStorage.getItem('hqAccount') } }).then((r) => r.status)") == 200
    await pg.evaluate("(() => { delete S.paint[3]; renderAll(); })()")
    # a kept room saves itself when it has changed: no tap on Save
    await pg.evaluate("Acct.every = 1200"); sent.clear()
    await pg.evaluate("(() => { setPaint('walls', '#B9785A'); renderAll(); })()")
    for _ in range(40):
        if "index" in sent: break
        await pg.wait_for_timeout(250)
    assert sent == ["look", "index"], sent
    saved = await pg.evaluate("fetch(API + '/api/account/rooms/' + Acct.saved.room + '/parts/index', { headers: { 'X-Account': localStorage.getItem('hqAccount') } }).then((r) => r.json())")
    assert saved["state"]["paint"]["walls"].upper() == "#B9785A" and saved["things"]["staged"] is True and len(saved["things"]["moved"]) == 1 and saved["stage"] and len(saved["versions"]) == 2, saved["state"]
    await pg.wait_for_timeout(2600); assert sent == ["look", "index"], sent                                                # and not again while nothing changes
    await pg.evaluate("Acct.every = 0")
    # ten rooms is the most: the way to add one goes when the project is full
    await pg.evaluate("(async () => { for (let i = 3; i <= 10; i++) await fetch(API + '/api/account/projects/' + Acct.saved.id + '/rooms', { method: 'POST', headers: { 'X-Account': localStorage.getItem('hqAccount'), 'Content-Type': 'application/json' }, body: JSON.stringify({ name: 'Spare room ' + i }) }); })()")
    await pg.click("#acctBtn"); await pg.wait_for_function("Acct.projects[0].rooms.length === 10"); await pg.wait_for_timeout(300)
    assert "10 rooms" in await pg.inner_text("#projList .proj small") and await pg.locator("#projList .rooms .roomchip").count() == 10
    await shot(pg, "rooms-9-ten-rooms")
    # a room that was never saved whole cannot be opened: the list says so, and its name in the row offers to remove it
    await pg.locator("#projList .rooms .roomchip").nth(4).click(); await pg.wait_for_selector("#mineMsg:not([hidden])"); assert "was not saved whole" in await pg.inner_text("#mineMsg")
    await pg.keyboard.press("Escape")
    chips = await pg.evaluate(CHIPS % "roomTabs")
    assert len(chips) == 10 and "+ Add a room" not in chips and chips[0] == "Room 1*" and await pg.evaluate("document.documentElement.scrollWidth <= innerWidth")
    await pg.locator("#roomTabs .roomchip").nth(4).click(); await pg.wait_for_selector("#roomPop:not([hidden])")
    assert await pg.inner_text("#roomTitle") == "Spare room 5" and "was not saved whole" in await pg.inner_text("#roomWhy") and await pg.locator("#roomRemove").is_visible()
    await pg.click("#roomRemove"); await pg.click("#roomRemove"); await toast(pg, "Spare room 5 is removed from this project.")
    chips = await pg.evaluate(CHIPS % "roomTabs")
    assert len(chips) == 10 and chips[-1] == "+ Add a room" and "Spare room 5" not in chips and await pg.evaluate("[Acct.kept(), Acct.projects[0].rooms.length]") == [True, 9]
    # deleting the project from My projects takes every room; the room that is open stays open, as a room of its own again
    await pg.click("#acctBtn"); await pg.wait_for_selector("#projList .proj")
    await pg.locator("#projList .proj .chip:not(.main)").first.click(); assert "delete all 9 rooms" in await pg.locator("#projList .proj .chip:not(.main)").first.inner_text()
    await pg.locator("#projList .proj .chip:not(.main)").first.click(); await pg.wait_for_function("Acct.projects.length === 0")
    await pg.keyboard.press("Escape")
    assert await pg.evaluate("Acct.kept()") is False and await pg.evaluate(CHIPS % "roomTabs") == ["Room 1*", "+ Add a room"]
    assert errs == [], errs
    await ctx.close()


async def trouble(b):
    """When the new photo cannot be read, the pop-up comes back with the photo still chosen and the reason in words,
    and the room that was open is still open and kept."""
    ctx = await b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True); pg = await ctx.new_page(); errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    await pg.goto(BASE); await pg.wait_for_function("Acct.ready")
    await pg.evaluate(GOOGLE % "uma@example.com"); await pg.wait_for_function("Acct.user")
    await open_room(pg); await pg.wait_for_timeout(500)
    await pg.evaluate("(() => { setPaint('walls', '#B9C4A7'); renderAll(); })()")
    await pg.route("**/api/segment", lambda route: route.fulfill(status=402, content_type="application/json", body='{"error": "You have used your 3 free rooms. More rooms are coming soon as a paid pack. The rooms you have opened still work."}'))
    await pg.tap("#roomRow .roomchip.add"); await pg.wait_for_selector("#roomPop:not([hidden])")
    await pg.fill("#roomName", "Den"); await pg.set_input_files("#roomFile", ROOM); await pg.wait_for_selector("#roomThumb:not([hidden])")
    await pg.tap("#roomGo"); await pg.wait_for_selector("#roomMsg:not([hidden])", timeout=30000)
    assert "You have used your 3 free rooms" in await pg.inner_text("#roomMsg") and await pg.locator("#roomThumb").is_visible() and await pg.input_value("#roomName") == "Den" and not await pg.is_disabled("#roomGo")
    assert not await pg.locator("#waitSheet").is_visible() and await pg.evaluate("[S.busy, Acct.kept(), tags().map((g) => g.text).join()]") == [False, True, "Sage walls"]
    p = (await pg.evaluate("Acct.projects"))[0]
    assert [(r["name"], r["whole"]) for r in p["rooms"]] == [("Room 1", True)], p["rooms"]                           # the room they were in is kept; no half-made room is left behind
    await pg.tap("#roomClose"); assert await pg.evaluate(CHIPS % "roomRow") == ["Room 1*", "+ Add a room"]
    # with the way clear again, the same tap adds the room
    await pg.unroute("**/api/segment")
    await pg.tap("#roomRow .roomchip.add"); await pg.wait_for_selector("#roomPop:not([hidden])")
    await pg.set_input_files("#roomFile", ROOM); await pg.wait_for_selector("#roomThumb:not([hidden])"); await pg.tap("#roomGo"); await added(pg, 2)
    assert await pg.evaluate(CHIPS % "roomRow") == ["Room 1", "Room 2*", "+ Add a room"]
    assert errs == [], errs
    await ctx.close()


ROWS = "[...document.querySelectorAll('#projLines .priceline')].map((r) => [r.firstChild.childNodes[0].textContent, r.lastChild.textContent, r.tagName, r.firstChild.querySelector('small') ? r.firstChild.querySelector('small').textContent : ''])"
LINES = "[...document.querySelectorAll('#priceLines .priceline')].map((r) => r.firstChild.childNodes[0].textContent)"
JOB = "Acct.projects.find((p) => p.id === Acct.saved.id).job"
money = lambda r: "$%s – $%s" % (format(int(r[0]), ","), format(int(r[1]), ","))


async def see_price(pg, answers, again=False):
    """See my price (or Change my answers), answering what is asked. Gives back the questions that were shown, in order."""
    await pg.evaluate("document.getElementById('%s').click()" % ("askAgain" if again else "priceBtn")); shown = []
    for _ in range(8):
        await pg.wait_for_function("S.step === 'price' || (S.step === 'ask' && !!document.getElementById('askList').dataset.q)")
        if await pg.evaluate("S.step") == "price": break
        q = await pg.evaluate("document.getElementById('askList').dataset.q"); shown.append(q)
        if q in answers: await pg.locator("#askList [data-value='%s']" % answers[q]).click()
        else: await pg.click("#askGo")                                   # the answer it has stays
        await pg.wait_for_timeout(500)
    await pg.wait_for_function("S.step === 'price'"); return shown


async def add_room(pg, name, rooms):
    await pg.evaluate("goStep('design')")
    await pg.tap("#roomRow .roomchip.add"); await pg.wait_for_selector("#roomPop:not([hidden])")
    await pg.fill("#roomName", name); await pg.set_input_files("#roomFile", ROOM); await pg.wait_for_selector("#roomThumb:not([hidden])"); await pg.tap("#roomGo")
    await added(pg, rooms)


async def price(b):
    """One price for the project (V48): what is asked for the whole job is asked once, each room is asked about its
    own old floor and furniture, and the price screen lists every room with what it could cost and the total."""
    ctx = await b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True); pg = await ctx.new_page(); errs = []
    pg.on("pageerror", lambda e: errs.append(str(e))); asked, sent = watch(pg)
    await pg.goto(BASE); await pg.wait_for_function("Acct.ready")
    await pg.evaluate(GOOGLE % "vera@example.com"); await pg.wait_for_function("Acct.user")
    await open_room(pg); await pg.wait_for_timeout(500)
    # the first room: paint and a floor, so all four questions are asked. One room, so the price is as it always was.
    await pg.evaluate("(() => { setPaint('walls', '#B9C4A7'); setFloor('natural'); renderAll(); })()")
    assert await see_price(pg, {"supply": "me", "old": "carpet", "stairs": "1", "move": "pro"}) == ["supply", "old", "stairs", "move"]
    p1 = await pg.evaluate("priced().total"); lines = await pg.evaluate(LINES)
    assert "Stairs" in lines and "Taking out the old carpet" in lines and await pg.inner_text("#priceTitle") == "Price for this look" and not await pg.locator("#projPrice").is_visible()
    # a second room joins the project. What was answered for the whole job is answered there already…
    await add_room(pg, "Bedroom", 2)
    rid1 = await pg.evaluate("Acct.projects[0].rooms[0].id")
    assert await pg.evaluate("S.ans") == {"supply": "me", "stairs": "0"} and await pg.evaluate(JOB) == {"seen": 1, "supply": "me", "stairs": "1", "stairsRoom": rid1}
    await pg.evaluate("(() => { setPaint('walls', '#2F4058'); setFloor('natural'); renderAll(); })()")
    # …so only this room's own questions are asked: its old floor, its furniture. The stairs are counted once, with the first room.
    assert await see_price(pg, {"old": "none", "move": "me"}) == ["old", "move"]
    p2 = await pg.evaluate("priced().total"); lines = await pg.evaluate(LINES)
    assert await pg.evaluate("S.ans") == {"supply": "me", "stairs": "0", "old": "none", "move": "me"} and "Stairs" not in lines and not any("old" in l for l in lines), lines
    # the price screen: this room's price as before, then every room of the project and the total. The room that is not open is priced by the same sums, to the dollar.
    assert await pg.inner_text("#priceTitle") == "Price for Bedroom" and await pg.locator("#projPrice").is_visible()
    assert await pg.evaluate(ROWS) == [["Room 1", money(p1), "BUTTON", ""], ["Bedroom", money(p2), "DIV", "This room"], ["Project total", money([p1[0] + p2[0], p1[1] + p2[1]]), "DIV", "2 rooms"]], (await pg.evaluate(ROWS), p1, p2)
    assert await pg.inner_text("#projNote") == "One request to pros can cover every room that has a price."
    box, pro = await pg.locator("#projPrice").bounding_box(), await pg.locator("#proBtn").bounding_box()
    assert box["y"] + box["height"] <= pro["y"] + 1 and (await pg.locator("#projLines .roomline").first.bounding_box())["height"] >= 44 and await pg.evaluate("document.documentElement.scrollWidth <= innerWidth")
    await pg.evaluate("document.getElementById('projPrice').scrollIntoView({ block: 'center' })"); await shot(pg, "rooms-10-project-price")
    # an answer for the whole job changed in one room changes every room's price: who buys the paint
    assert await see_price(pg, {"supply": "pro"}, again=True) == ["supply", "old", "stairs", "move"]      # Change my answers goes through them all
    q2 = await pg.evaluate("priced().total"); rows = await pg.evaluate(ROWS)
    assert q2[1] > p2[1] and rows[0][1] != money(p1) and rows[1][1] == money(q2) and await pg.evaluate("S.ans.supply") == "pro", (rows, p1, p2, q2)      # the painter's price has the paint in it
    # a room's line opens that room, on its price. It has the job's new answer, and its own sums give what the line said.
    said = rows[0][1]; asked.clear()
    await pg.locator("#projLines button.roomline").first.tap(); await pg.wait_for_function("S.step === 'price' && Acct.kept() && Acct.saved.room === %d" % rid1, timeout=30000)
    q1 = await pg.evaluate("priced().total")
    assert money(q1) == said and await pg.evaluate("S.ans") == {"supply": "pro", "old": "carpet", "stairs": "1", "move": "pro"} and "Stairs" in await pg.evaluate(LINES) and not (set(asked) & AI), (q1, said, asked)
    assert await pg.inner_text("#priceTitle") == "Price for Room 1" and await pg.evaluate(ROWS) == [["Room 1", money(q1), "DIV", "This room"], ["Bedroom", money(q2), "BUTTON", ""], ["Project total", money([q1[0] + q2[0], q1[1] + q2[1]]), "DIV", "2 rooms"]]
    assert await pg.evaluate(JOB) == {"seen": 1, "supply": "pro", "stairs": "1", "stairsRoom": rid1}
    # a third room with nothing picked, then with paint and its question open: the list says so, and the total is "so far"
    await add_room(pg, "Hall", 3)
    await pg.evaluate("goStep('design')"); await pg.locator("#roomRow .roomchip").nth(1).tap(); await toast(pg, "Bedroom is open, as you left it.")
    assert await see_price(pg, {}) == []                                                                                # nothing left to ask in the bedroom
    rows = await pg.evaluate(ROWS)
    assert rows == [["Room 1", money(q1), "BUTTON", ""], ["Bedroom", money(q2), "DIV", "This room"], ["Hall", "Nothing picked yet", "BUTTON", ""], ["Total so far", money([q1[0] + q2[0], q1[1] + q2[1]]), "DIV", "2 of 3 rooms priced"]], rows
    assert await pg.inner_text("#projNote") == "Tap a room to price it. One request to pros can cover every room that has a price."
    await pg.locator("#projLines button.roomline").nth(1).tap(); await toast(pg, "Hall is open, as you left it.")
    assert await pg.evaluate("[S.step, document.getElementById('priceBtn').disabled, Acct.kept()]") == ["design", True, True]      # nothing to price yet: its line opens the room, to pick something
    await pg.evaluate("(() => { setPaint('walls', '#B9785A'); renderAll(); })()")
    await pg.locator("#roomRow .roomchip").nth(1).tap(); await toast(pg, "Bedroom is open, as you left it."); await see_price(pg, {})
    assert (await pg.evaluate(ROWS))[2:] == [["Hall", "Not priced yet", "BUTTON", ""], ["Total so far", money([q1[0] + q2[0], q1[1] + q2[1]]), "DIV", "2 of 3 rooms priced"]]
    await shot(pg, "rooms-11-not-priced-yet")
    # its line leads to its one open question (the paint is the job's, already answered), and then all three are in the total
    await pg.locator("#projLines button.roomline").nth(1).tap(); await pg.wait_for_function("S.step === 'ask' && document.getElementById('askList').dataset.q === 'move'", timeout=30000)
    await pg.locator("#askList [data-value='me']").click(); await pg.wait_for_function("S.step === 'price'")
    q3 = await pg.evaluate("priced().total")
    assert await pg.evaluate("S.ans") == {"supply": "pro", "stairs": "0", "move": "me"}, await pg.evaluate("S.ans")
    assert await pg.evaluate(ROWS) == [["Room 1", money(q1), "BUTTON", ""], ["Bedroom", money(q2), "BUTTON", ""], ["Hall", money(q3), "DIV", "This room"], ["Project total", money([q1[0] + q2[0] + q3[0], q1[1] + q2[1] + q3[1]]), "DIV", "3 rooms"]], await pg.evaluate(ROWS)
    # the room the stairs were counted with is taken out: the stairs are asked about again, in the room that still gets a floor
    await pg.evaluate("goStep('design')"); await pg.locator("#roomRow .roomchip").first.tap(); await toast(pg, "Room 1 is open, as you left it.")
    await pg.tap("#roomRow .roomchip[aria-pressed=true]"); await pg.wait_for_selector("#roomPop:not([hidden])"); await pg.tap("#roomRemove"); await pg.tap("#roomRemove")
    await toast(pg, "Bedroom is open, as you left it.")
    assert await pg.evaluate(JOB) == {"seen": 1, "supply": "pro"} and await pg.evaluate("S.ans") == {"supply": "pro", "old": "none", "move": "me"}
    assert await see_price(pg, {"stairs": "2"}) == ["stairs"]
    q2s = await pg.evaluate("priced().total")
    assert "Stairs" in await pg.evaluate(LINES) and q2s[1] > q2[1] and await pg.evaluate(ROWS) == [["Bedroom", money(q2s), "DIV", "This room"], ["Hall", money(q3), "BUTTON", ""], ["Project total", money([q2s[0] + q3[0], q2s[1] + q3[1]]), "DIV", "2 rooms"]]
    await pg.wait_for_function("Acct.projects[0].job.stairsRoom === Acct.saved.room && Acct.projects[0].job.stairs === '2'", timeout=20000)      # kept with the project, by itself
    # a new visit: the project opens on a room, and a room not opened in this visit is still priced, from what is kept of it
    await pg.wait_for_timeout(1500); await pg.reload(); await pg.wait_for_function("Acct.user && Acct.projects.length === 1 && Acct.projects[0].rooms.length === 2"); asked.clear()
    await pg.tap("#acctBtn"); await pg.wait_for_selector("#projList .proj"); await pg.fill("#acctCode", CODE); await pg.locator("#projList .rooms .roomchip").first.tap(); await toast(pg, "Opened “Bedroom”, as you saved it.")
    assert await see_price(pg, {}) == []
    await pg.wait_for_function("![...document.querySelectorAll('#projLines .wait')].some((e) => e.textContent.includes('Adding'))", timeout=20000)
    assert await pg.evaluate(ROWS) == [["Bedroom", money(q2s), "DIV", "This room"], ["Hall", money(q3), "BUTTON", ""], ["Project total", money([q2s[0] + q3[0], q2s[1] + q3[1]]), "DIV", "2 rooms"]] and not (set(asked) & AI), asked
    # on a computer the price is in the panel beside the room, the list of rooms with it, and nothing scrolls the page
    await pg.set_viewport_size({"width": 1440, "height": 800}); await pg.wait_for_timeout(600)
    assert await pg.locator("#projPrice").is_visible() and await pg.evaluate("document.documentElement.scrollHeight <= innerHeight") and len(await pg.evaluate(ROWS)) == 3
    await shot(pg, "rooms-12-project-price-computer")
    assert errs == [], errs
    await ctx.close()


async def started(pg, projects, name):
    """The new project's first room is open and kept whole, and the account now has this many projects."""
    await pg.wait_for_function("document.getElementById('waitSheet').hidden && Acct.kept() && Acct.projects.length === %d && Acct.projects[0].rooms.length === 1 && Acct.projects[0].rooms[0].name === %r && Acct.projects[0].rooms[0].whole" % (projects, name), timeout=90000)
    await pg.wait_for_function("S.pic.emptying === 'ready' && !!S.scan && S.scan !== 'running' && !S.busy", timeout=60000)


async def fresh(b):
    """A new project from My projects (V50). It starts with a photo of its first room, in the pop-up a room is added
    with, and is kept from the start. With no room open there is nothing to save first; a room that is open is saved
    first, in its project if it has one and as a project of its own if it has not. A photo that cannot be read brings
    the pop-up back with the reason, and nothing is made."""
    ctx = await b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True); pg = await ctx.new_page(); errs = []
    pg.on("pageerror", lambda e: errs.append(str(e))); asked, sent = watch(pg)
    await pg.goto(BASE); await pg.wait_for_function("Acct.ready")
    # signed in at the door, with no room open: My projects is empty, and says where a project starts
    await pg.tap("#acctBtn"); await pg.wait_for_selector("#acctPop:not([hidden])"); await pg.evaluate(GOOGLE % "fresh@example.com")
    await pg.wait_for_selector("#acctKind:not([hidden])"); await pg.tap("#acctKind [data-kind=home]"); await pg.wait_for_selector("#acctMine:not([hidden])")
    assert await pg.inner_text("#projNew") == "+ New project" and await pg.inner_text("#projNone") == "Nothing saved yet. Start a new project here, or open a room and tap Save this room."
    new, lst = await pg.locator("#projNew").bounding_box(), await pg.locator("#projNone").bounding_box()
    assert new["height"] >= 48 and new["y"] + new["height"] <= lst["y"] and new["width"] >= 300, (new, lst)      # a full button, above the list
    await shot(pg, "fresh-1-my-projects")
    await pg.tap("#projNew"); await pg.wait_for_selector("#roomPop:not([hidden])"); await pg.wait_for_timeout(450)
    assert not await pg.locator("#acctPop").is_visible() and await pg.inner_text("#roomTitle") == "New project" and "A project starts with its first room." in await pg.inner_text("#roomWhy")
    assert await pg.inner_text("#roomFine") == "It takes about half a minute." and await pg.get_attribute("#roomName", "placeholder") == "Room 1"      # no room is open, so none is said to be saved first
    assert await pg.locator("#roomAdd").is_visible() and not await pg.locator("#roomEdit").is_visible() and await pg.is_disabled("#roomGo") and await pg.locator("#roomCodeField").is_visible()
    await shot(pg, "fresh-2-new-project")
    # the same way in as for any room: a photo, a yes, and the access code. A code that is refused brings the pop-up back.
    await pg.locator("#roomNames .chip", has_text="Kitchen").tap(); await pg.set_input_files("#roomFile", ROOM); await pg.wait_for_selector("#roomThumb:not([hidden])")
    assert await pg.is_disabled("#roomGo"); await pg.check("#roomConsent"); assert await pg.is_disabled("#roomGo")
    await pg.fill("#roomCode", "wrong-access-code-00000000"); assert not await pg.is_disabled("#roomGo")
    await pg.tap("#roomGo"); await pg.wait_for_function("!document.getElementById('roomPop').hidden && !document.getElementById('roomMsg').hidden", timeout=30000)
    assert await pg.inner_text("#roomMsg") == "That access code was not accepted." and await pg.inner_text("#roomTitle") == "New project" and await pg.input_value("#roomName") == "Kitchen" and await pg.locator("#roomThumb").is_visible()
    assert await pg.evaluate("[Acct.projects.length, document.getElementById('stage').hidden, document.getElementById('intro').hidden, document.getElementById('waitSheet').hidden, S.busy]") == [0, True, False, True, False]      # still at the door, nothing made
    await pg.fill("#roomCode", CODE); await pg.tap("#roomGo"); await pg.wait_for_timeout(300)
    assert await pg.locator("#waitSheet").is_visible() and not await pg.locator("#roomPop").is_visible()         # the wait a first photo gets, with what can be done in the room
    await started(pg, 1, "Kitchen")
    assert await pg.locator("#stage").is_visible() and await pg.evaluate(CHIPS % "roomRow") == ["Kitchen*", "+ Add a room"]
    assert (await pg.evaluate("Acct.projects[0].name")).startswith("My project, ") and asked.count("POST segment") == 2      # the refused try, and the one that opened the room
    await shot(pg, "fresh-3-first-room")
    # with a kept room open and changed: it is saved where it is first, and the next project starts beside it
    await pg.evaluate("(() => { setPaint('walls', '#2F4058'); renderAll(); })()")
    await pg.tap("#tabBar [data-tab=versions]"); await pg.tap("#versionsCard .myprojects"); await pg.wait_for_selector("#projList .proj"); assert await pg.locator("#projList .proj").count() == 1 and not await pg.locator("#projNone").is_visible()
    await pg.tap("#projNew"); await pg.wait_for_selector("#roomPop:not([hidden])")
    assert await pg.inner_text("#roomFine") == "It takes about half a minute. The room you are in is saved first, so you can come back to it." and not await pg.locator("#roomCodeField").is_visible() and await pg.is_checked("#roomConsent")
    await pg.fill("#roomName", "Den"); await pg.set_input_files("#roomFile", ROOM); await pg.wait_for_selector("#roomThumb:not([hidden])"); await pg.tap("#roomGo")
    await started(pg, 2, "Den")
    assert await pg.evaluate(CHIPS % "roomRow") == ["Den*", "+ Add a room"] and await pg.evaluate("Acct.projects.map((p) => p.rooms.map((r) => [r.name, r.whole]))") == [[["Den", True]], [["Kitchen", True]]]
    assert await pg.evaluate("S.paint") == {} and asked.count("POST segment") == 3                               # the new room is as its photo is
    await pg.tap("#tabBar [data-tab=versions]"); await pg.tap("#versionsCard .myprojects"); await pg.wait_for_selector("#projList .proj"); assert await pg.locator("#projList .proj").count() == 2
    await shot(pg, "fresh-4-two-projects")
    await pg.locator("#projList .proj").nth(1).locator(".chip.main").tap(); await toast(pg, "Opened “My project, ")
    assert await pg.evaluate("S.paint.walls") == "#2F4058" and await pg.evaluate(CHIPS % "roomRow") == ["Kitchen*", "+ Add a room"] and asked.count("POST segment") == 3      # as it was left, navy walls and all, and nothing asked of the AI
    assert errs == [], errs
    await ctx.close()
    # a room opened at the door and never saved: it is saved to My projects first, as a project of its own, so starting another loses nothing
    ctx = await b.new_context(viewport={"width": 1440, "height": 800}); pg = await ctx.new_page(); errs = []
    pg.on("pageerror", lambda e: errs.append(str(e))); asked, sent = watch(pg)
    await pg.goto(BASE); await pg.wait_for_function("Acct.ready"); await open_room(pg)
    await pg.evaluate(GOOGLE % "loose@example.com"); await pg.wait_for_function("!!Acct.user")
    await pg.evaluate("(() => { setPaint('walls', '#B9C4A7'); renderAll(); })()"); await pg.wait_for_timeout(300)
    assert await pg.evaluate("[Acct.kept(), Acct.projects.length]") == [False, 0]
    await pg.click("#acctBtn"); await pg.wait_for_selector("#acctMine:not([hidden])"); await pg.click("#projNew"); await pg.wait_for_selector("#roomPop:not([hidden])"); await pg.wait_for_timeout(450)
    assert await pg.inner_text("#roomFine") == "It takes about half a minute. The room you are in is saved to My projects first, so you can come back to it."
    box = await pg.locator("#roomBox").bounding_box(); assert abs(box["x"] + box["width"] / 2 - 720) < 2 and box["y"] >= 10 and box["y"] + box["height"] <= 800, box
    await shot(pg, "fresh-5-new-project-computer")
    await pg.fill("#roomName", "Office"); await pg.set_input_files("#roomFile", ROOM); await pg.wait_for_selector("#roomThumb:not([hidden])"); await pg.click("#roomGo")
    await started(pg, 2, "Office")
    assert await pg.evaluate("Acct.projects.map((p) => p.rooms.map((r) => [r.name, r.whole]))") == [[["Office", True]], [["Room 1", True]]] and asked.count("POST segment") == 2
    await pg.click("#acctBtn"); await pg.wait_for_selector("#projList .proj"); await pg.locator("#projList .proj").nth(1).locator(".chip.main").click(); await toast(pg, "Opened “My project, ")
    assert (await pg.evaluate("S.paint.walls")).upper() == "#B9C4A7" and asked.count("POST segment") == 2          # the room that was open came through with its sage walls
    assert errs == [], errs
    await ctx.close()


REQ = """(sel) => [...document.querySelectorAll(sel + ' .req')].map((c) => ({ title: c.querySelector('.reqhead strong').textContent, sub: c.querySelector('.reqhead small').textContent,
    lines: [...c.querySelectorAll('.reqline')].map((l) => [l.querySelector('em').textContent, [...l.querySelectorAll('small')].map((s) => s.textContent).join(' | '), l.querySelector('b') ? l.querySelector('b').textContent : '']),
    go: c.querySelector('.reqgo').textContent, href: c.querySelector('.reqgo').getAttribute('href'), target: c.querySelector('.reqgo').target }))"""
SEND = "[...document.querySelectorAll('#sendList .pickrow')].map((b) => [b.querySelector('strong').lastChild.textContent, b.querySelector('.amount') ? b.querySelector('.amount').textContent : '', b.querySelector('small') ? b.querySelector('small').textContent : '', b.disabled ? 'off' : b.getAttribute('aria-pressed') || 'opens'])"


async def send(b):
    """One request to pros for the whole project (V51). With one room the button under the price leads on as it always
    did. With several it first asks which rooms go: every room with a price is ticked, a room can be left out, a room
    with nothing to price says why and opens from there. The kind of pro is the one the ticked rooms need together.
    Then the same steps as ever (zip code, pros, where a reply should go) and one request goes out, without any
    picture in it: the server takes the pictures kept with each room. The customer's page lists the rooms that went;
    the pro's page shows each room with its pictures and estimate, and one price for all of it to say yes to.
    Then (V52) the replies inside the project: My projects shows the request under its project with each reply so
    far; a one-room request sent while signed in is there too; a request whose project is deleted is listed after."""
    ctx = await b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True); pg = await ctx.new_page(); errs = []
    pg.on("pageerror", lambda e: errs.append(str(e))); asked, sent = watch(pg); posts = []
    pg.on("request", lambda r: posts.append(r) if r.method == "POST" and r.url.endswith("/request") else None)
    await pg.goto(BASE); await pg.wait_for_function("Acct.ready")
    await pg.evaluate(GOOGLE % "ines@example.com"); await pg.wait_for_function("Acct.user")
    await open_room(pg); await pg.wait_for_timeout(500)
    await pg.evaluate("(() => { setPaint('walls', '#B9C4A7'); setFloor('natural'); renderAll(); })()")
    await see_price(pg, {"supply": "me", "old": "carpet", "stairs": "0", "move": "pro"}); p1 = await pg.evaluate("priced().total")
    # one room: nothing new. The button says what it said and leads straight to the zip code.
    assert await pg.inner_text("#proBtn") == "Get this confirmed by a local general contractor"
    await pg.tap("#proBtn"); await pg.wait_for_selector("#zipPop:not([hidden])"); assert not await pg.locator("#sendPop").is_visible()
    await pg.tap("#zipClose"); assert not await pg.evaluate("document.documentElement.classList.contains('popping')")
    # a second room with paint only, and a third with nothing picked
    await add_room(pg, "Bedroom", 2)
    await pg.evaluate("(() => { setPaint('walls', '#2F4058'); renderAll(); })()")
    await see_price(pg, {"move": "me"}); p2 = await pg.evaluate("priced().total")
    assert await pg.inner_text("#proBtn") == "Get this project confirmed by a local general contractor" and await pg.inner_text("#projNote") == "One request to pros can cover every room that has a price."
    await add_room(pg, "Hall", 3)
    await pg.evaluate("goStep('design')"); await pg.locator("#roomRow .roomchip").nth(1).tap(); await toast(pg, "Bedroom is open, as you left it."); await see_price(pg, {})
    assert sent.count("before") == 3 and sent.count("look") >= 3, sent                 # each room keeps the picture a request goes out with, and its photo once
    rid, pid = await pg.evaluate("Acct.projects[0].rooms.map((r) => r.id)"), await pg.evaluate("Acct.projects[0].id"); both = money([p1[0] + p2[0], p1[1] + p2[1]])
    # several rooms: the button asks which of them go, in a pop-up at the top of a phone, the page dimmed around it
    await pg.tap("#proBtn"); await pg.wait_for_selector("#sendPop:not([hidden])"); await pg.wait_for_timeout(450)
    assert not await pg.locator("#zipPop").is_visible() and await pg.evaluate("document.documentElement.classList.contains('popping')") and await pg.inner_text("#sendTitle") == "Which rooms go to the pros?"
    assert await pg.evaluate(SEND) == [["Room 1", money(p1), "", "true"], ["Bedroom", money(p2), "This room", "true"], ["Hall", "", "Nothing picked yet · Open it", "opens"]], await pg.evaluate(SEND)
    assert await pg.inner_text("#sendCount") == "2 of 3 rooms" and await pg.inner_text("#sendSum") == both and await pg.inner_text("#sendNext") == "Continue with 2 rooms"
    assert await pg.inner_text("#sendNote") == "These rooms go to general contractors. Paint and new floors in one project go to one company that does both. A room left out stays in your project."
    box, go = await pg.locator("#sendBox").bounding_box(), await pg.locator("#sendNext").bounding_box()
    assert box["y"] <= 24 and box["x"] >= 8 and box["x"] + box["width"] <= 390 - 8 and box["y"] + box["height"] <= 844 - 8 and go["y"] + go["height"] <= box["y"] + box["height"] + 1 and go["height"] >= 54, (box, go)
    assert all(h >= 54 for h in await pg.evaluate("[...document.querySelectorAll('#sendList .pickrow')].map((b) => b.getBoundingClientRect().height)")) and await pg.evaluate("document.documentElement.scrollWidth <= innerWidth")
    await shot(pg, "rooms-13-which-rooms")
    # a room left out: the total is the rest, and paint alone goes to painters. The button under the price follows.
    await pg.locator("#sendList .pickrow").first.tap()
    assert (await pg.evaluate(SEND))[0] == ["Room 1", money(p1), "", "false"] and await pg.inner_text("#sendCount") == "1 of 3 rooms" and await pg.inner_text("#sendSum") == money(p2) and await pg.inner_text("#sendNext") == "Continue with 1 room"
    assert await pg.inner_text("#sendNote") == "This room goes to painters. A room left out stays in your project." and await pg.evaluate("document.getElementById('proBtn').textContent") == "Get this project confirmed by a local painter"
    await pg.locator("#sendList .pickrow").nth(1).tap()                                  # none ticked: no way on
    assert await pg.evaluate("document.getElementById('sendNext').disabled") and await pg.inner_text("#sendNext") == "Tick a room to send" and await pg.inner_text("#sendSum") == "–" and await pg.inner_text("#sendNote") == "A room left out stays in your project."
    await pg.locator("#sendList .pickrow").first.tap(); await pg.locator("#sendList .pickrow").nth(1).tap()
    assert await pg.inner_text("#sendSum") == both and await pg.evaluate("document.getElementById('proBtn').textContent") == "Get this project confirmed by a local general contractor"
    # put away by its ×, by a tap on the dimmed page, by Escape: the price screen is as it was, and what was ticked is kept
    for away in ("x", "page", "esc"):
        if away == "x": await pg.tap("#sendClose")
        elif away == "page": await pg.mouse.click(4, 836)
        else: await pg.keyboard.press("Escape")
        assert not await pg.locator("#sendPop").is_visible() and not await pg.evaluate("document.documentElement.classList.contains('popping')") and await pg.evaluate("S.step") == "price", away
        await pg.tap("#proBtn"); await pg.wait_for_selector("#sendPop:not([hidden])"); await pg.wait_for_timeout(300)
    # the room with nothing picked opens from its line, to pick something
    await pg.locator("#sendList .pickrow").nth(2).tap(); await toast(pg, "Hall is open, as you left it.")
    assert not await pg.locator("#sendPop").is_visible() and await pg.evaluate("S.step") == "design"
    await pg.locator("#roomRow .roomchip").nth(1).tap(); await toast(pg, "Bedroom is open, as you left it."); await see_price(pg, {})
    # a room kept before V51 has a price but no picture to send (made so here: the picture is taken out of what is kept of Room 1).
    # On a new visit its line says so and opens it; opened once, it is kept again with its picture, and it can go.
    await pg.wait_for_function("Acct.kept()"); await pg.wait_for_timeout(1500)
    assert await pg.evaluate("""async (rid) => { const h = { 'X-Account': localStorage.getItem('hqAccount'), 'Content-Type': 'application/json' };
        const idx = await (await fetch('/api/account/rooms/' + rid + '/parts/index', { headers: h })).json(), had = idx.parts.includes('look') && idx.parts.includes('before');
        idx.parts = idx.parts.filter((n) => n !== 'look' && n !== 'before');
        return had && (await fetch('/api/account/rooms/' + rid + '/parts/index', { method: 'POST', headers: h, body: JSON.stringify(idx) })).ok; }""", rid[0])
    await pg.reload(); await pg.wait_for_function("Acct.user && Acct.projects.length === 1 && Acct.projects[0].rooms.length === 3"); sent.clear(); asked.clear()
    await pg.tap("#acctBtn"); await pg.wait_for_selector("#projList .proj"); await pg.fill("#acctCode", CODE); await pg.locator("#projList .rooms .roomchip").nth(1).tap(); await toast(pg, "Opened “Bedroom”, as you saved it.")
    await see_price(pg, {}); await pg.wait_for_function("![...document.querySelectorAll('#projLines .wait')].some((e) => e.textContent.includes('Adding'))", timeout=20000)
    await pg.tap("#proBtn"); await pg.wait_for_selector("#sendPop:not([hidden])"); await pg.wait_for_timeout(300)
    assert await pg.evaluate(SEND) == [["Room 1", money(p1), "Open it once so its picture can be sent · Open it", "opens"], ["Bedroom", money(p2), "This room", "true"], ["Hall", "", "Nothing picked yet · Open it", "opens"]], await pg.evaluate(SEND)
    assert await pg.inner_text("#sendCount") == "1 of 3 rooms" and await pg.inner_text("#sendSum") == money(p2) and await pg.inner_text("#sendNote") == "This room goes to painters. A room left out stays in your project."
    await shot(pg, "rooms-13b-open-it-once")
    await pg.locator("#sendList .pickrow").first.tap()
    await pg.wait_for_function("S.step === 'price' && Acct.kept() && Acct.saved.room === %d" % rid[0], timeout=30000)
    for _ in range(80):                                                                  # it is kept again by itself, a moment after it opens
        if "index" in sent: break
        await pg.wait_for_timeout(250)
    assert not await pg.locator("#sendPop").is_visible() and "look" in sent and "before" in sent and not (set(asked) & AI), (sent, asked)      # with both pictures, and no AI was asked for it
    await pg.tap("#proBtn"); await pg.wait_for_selector("#sendPop:not([hidden])"); await pg.wait_for_timeout(300)
    assert await pg.evaluate(SEND) == [["Room 1", money(p1), "This room", "true"], ["Bedroom", money(p2), "", "true"], ["Hall", "", "Nothing picked yet · Open it", "opens"]], await pg.evaluate(SEND)
    # on a computer it is a box in the middle of the screen, and nothing scrolls the page
    await pg.set_viewport_size({"width": 1440, "height": 800}); await pg.wait_for_timeout(600); box = await pg.locator("#sendBox").bounding_box()
    assert abs(box["x"] + box["width"] / 2 - 720) < 2 and box["y"] >= 8 and box["y"] + box["height"] <= 800 - 8 and box["width"] <= 560 and await pg.evaluate("document.documentElement.scrollHeight <= innerHeight"), box
    await shot(pg, "rooms-13c-which-rooms-computer")
    await pg.set_viewport_size({"width": 390, "height": 844}); await pg.wait_for_timeout(600); await pg.tap("#sendClose")
    # on with the two: the zip code, then pros of the kind the two rooms need together, told what they will get
    await pg.tap("#proBtn"); await pg.wait_for_selector("#sendPop:not([hidden])"); await pg.tap("#sendNext"); await pg.wait_for_selector("#zipPop:not([hidden])")
    assert not await pg.locator("#sendPop").is_visible() and await pg.inner_text("#zipGo") == "Find general contractors"
    await pg.fill("#zip", "08997"); await pg.tap("#zipGo"); await pg.wait_for_selector("#pickStep:not([hidden])"); await pg.wait_for_timeout(450)
    assert "POST match/painters" not in asked and "GET match/painters" in asked and await pg.inner_text("#proTitle") == "General contractors near you"
    assert await pg.inner_text("#pickSub") == "Pick up to three. Each one gets your project, room by room, and replies with one price for all of it."
    await pg.locator("#googleList .pickrow").first.tap(); await pg.tap("#pickNext"); await pg.wait_for_selector("#contactPop:not([hidden])"); await pg.wait_for_timeout(450)
    assert await pg.inner_text("#contactSend") == "Send to 1 general contractor"
    assert await pg.input_value("#cEmail") == "ines@example.com" and "With an email, we tell you when a reply comes in." in await pg.inner_text("#contactPop")      # V53: signed in, the address is filled in, to keep or to clear
    await shot(pg, "rooms-14-project-contact")
    await pg.fill("#cFirst", "Ines"); await pg.fill("#cTown", "Roomtown"); await pg.fill("#cPhone", "6095550177"); await pg.check("#cAgree")
    asked.clear(); await pg.tap("#contactSend")
    await pg.wait_for_function("location.pathname.endsWith('status.html')", timeout=60000); await pg.wait_for_selector("#open:not([hidden])")
    # one request went, for the project, with the two rooms and no picture in it; nothing went the one-room way
    assert len(posts) == 1 and posts[0].url.endswith("/api/account/projects/%d/request" % pid), [r.url for r in posts]
    body = json.loads(posts[0].post_data)
    assert [r["id"] for r in body["rooms"]] == rid[:2] and "photos" not in body and "data:image" not in posts[0].post_data and len(posts[0].post_data) < 40000, len(posts[0].post_data)
    assert body["first_name"] == "Ines" and body["town"] == "Roomtown" and body["trade"] == "general" and "POST match/jobs" not in asked, asked
    # the customer's page: the rooms that went, each with its own estimate, and the estimate for all of it
    assert await pg.inner_text("#title") == "Your request is in" and (await pg.inner_text("#estimateLabel")).lower() == "your ai estimate for 2 rooms"
    words = lambda r: "$%s to $%s" % (format(int(r[0]), ","), format(int(r[1]), ","))
    assert (await pg.inner_text("#estimate")).replace("\u00a0", " ") == words([p1[0] + p2[0], p1[1] + p2[1]])
    assert await pg.evaluate("[...document.querySelectorAll('#roomsSent .line')].map((d) => [d.children[0].textContent, d.children[1].textContent])") == [["Room 1", money(p1)], ["Bedroom", money(p2)]]
    assert await pg.inner_text("#onlyNote") == "Only the general contractors you picked can see your project. Nobody calls you until you say so." and await pg.evaluate("document.documentElement.scrollWidth <= innerWidth")
    await shot(pg, "rooms-15-request-page")
    # the pro's page: the project, room by room. Each room has its two pictures, its estimate and what is wanted; one price covers it all.
    link = await pg.evaluate("""async (pw) => { const d = await (await fetch('/api/match/admin/outreach', { headers: { Authorization: 'Bearer ' + pw } })).json(); return d.outreach.find(o => o.job.town === 'Roomtown').token; }""", OWNER)
    job = await ctx.new_page(); job.on("pageerror", lambda e: errs.append(str(e)))
    await job.goto(BASE + "job.html#" + link); await job.wait_for_selector("#job:not([hidden])")
    assert await job.inner_text("#title") == "Paint and flooring project in Roomtown" and "Ines would like you to look at this project: 2 rooms." in await job.inner_text("#subtitle")
    assert (await job.inner_text("#estimateLabel")).lower() == "ai estimate for the whole project" and "It is the sum of the rooms below." in await job.inner_text("#estimateNote") and words([p1[0] + p2[0], p1[1] + p2[1]]) in (await job.inner_text("#estimateNote")).replace("\u00a0", " ")
    assert not await job.locator("#single").is_visible() and await job.evaluate("[...document.querySelectorAll('#rooms section.room h2')].map((h) => h.firstChild.textContent)") == ["1. Room 1", "2. Bedroom"]
    assert await job.evaluate("[...document.querySelectorAll('#rooms section.room h2 small')].map((h) => h.textContent)") == ["AI estimate " + words(p1), "AI estimate " + words(p2)]
    await job.wait_for_function("[...document.querySelectorAll('#rooms section.room')].every((s) => { const im = [...s.querySelectorAll('.photos img')]; return im.length === 2 && im.every((i) => i.complete && i.naturalWidth > 100); })", timeout=20000)
    one, two = [await job.locator("#rooms section.room").nth(i).inner_text() for i in (0, 1)]
    assert "What is in its estimate" in one and "New floor" in one and "Taking out the old carpet" in one and "with the colors and floor they picked (AI preview)" in one and "as it is now" in one, one
    assert "New floor" not in two and "with the colors they picked (AI preview)" in two and "What they want painted" in two and "Colors they picked" in two, two
    total = await job.evaluate("view.job.price"); want = "$" + format(int(total), ",")
    assert await job.inner_text("#estimate") == want and await job.inner_text("#aAccept") == "I’ll do all of it at this price (%s)" % want and await job.inner_text("#priceLabel") == "Your price for the whole project, in dollars"
    assert "Your reply is one price for the whole project." in await job.inner_text("#rooms") and await job.evaluate("document.documentElement.scrollWidth <= innerWidth")
    if SHOTS:
        await job.wait_for_timeout(400); await job.screenshot(path=os.path.join(SHOTS, "rooms-16-pro-project.png"), full_page=True)
    # the pro says yes to all of it at that price; the customer sees one reply for the project
    await job.tap("#aAccept"); await job.tap("#send"); await job.wait_for_function("document.getElementById('replyTitle').textContent.startsWith('Your reply: ')", timeout=20000)
    await pg.reload(); await pg.wait_for_selector("#open:not([hidden])")
    assert await pg.inner_text("#title") == "1 reply so far" and want in await pg.inner_text("#replies"), await pg.inner_text("#replies")
    await shot(pg, "rooms-17-reply")
    # the owner's lists say it is a project, and of how many rooms: Outreach, where the link to pass on is, and Jobs
    ad = await ctx.new_page(); ad.on("pageerror", lambda e: errs.append(str(e)))
    await ad.goto(BASE + "admin.html"); await ad.fill("#password", OWNER); await ad.click("#gateForm button"); await ad.wait_for_selector("#panel:not([hidden])")
    await ad.click("[data-tab=outreach]"); await ad.wait_for_function("document.body.innerText.includes('Roomtown')")
    assert "General contractor project (2 rooms) for Ines, Roomtown 08997" in await ad.inner_text("#panel"), await ad.inner_text("#panel")
    await ad.click("[data-tab=jobs]"); await ad.wait_for_selector("#jobList .card")
    assert "· project of 2 rooms · AI estimate " + want in await ad.inner_text("#jobList")
    await ad.close()
    # ---- the replies inside the project (V52). Back in the app, a dot on the way to My projects says a reply is waiting…
    mine = await pg.evaluate("location.hash.slice(1)"); claims = []
    pg.on("request", lambda r: claims.append(json.loads(r.post_data)) if r.method == "POST" and r.url.endswith("/api/account/requests") else None)
    await pg.goto(BASE); await pg.wait_for_function("Acct.ready && Acct.user && Acct.requests.length === 1", timeout=20000)
    assert await pg.evaluate("document.getElementById('acctBtn').classList.contains('news')") and await pg.get_attribute("#acctBtn", "aria-label") == "My projects, 1 reply waiting, signed in as ines@example.com"
    # …and in My projects the request is inside its project, under it and as wide as the list: who answered, with what, and the way on
    await pg.tap("#acctBtn"); await pg.wait_for_selector("#projList .proj .req"); await pg.wait_for_timeout(450)
    (card,) = await pg.evaluate(REQ, "#projList .proj")
    assert card["title"] == "Your general contractor replied" and card["sub"].startswith("Sent ") and " · Room 1, Bedroom · Open until " in card["sub"], card
    assert card["lines"] == [["A general contractor from Google’s list", "Will do it at the estimate", want]] and card["go"] == "Compare and choose" and card["href"] == "status.html#" + mine and card["target"] == "_blank", card
    row, box, pic = [await pg.locator(q).first.bounding_box() for q in ("#projList .proj", "#projList .proj .reqs", "#projList .proj .pic")]
    assert abs(box["x"] - row["x"]) < 1 and abs(box["width"] - row["width"]) < 1 and box["y"] >= pic["y"] + pic["height"] and await pg.evaluate("document.documentElement.scrollWidth <= innerWidth"), (row, box, pic)
    assert (await pg.locator("#projList .req .reqgo").bounding_box())["height"] >= 40 and not await pg.locator("#reqLoose").is_visible()
    assert "555" not in await pg.inner_text("#acctMine") and "Roomtown" not in await pg.inner_text("#acctMine")       # no contact details here
    await shot(pg, "rooms-18-replies-in-project")
    await pg.set_viewport_size({"width": 1440, "height": 800}); await pg.wait_for_timeout(500)
    assert await pg.locator("#projList .req").is_visible() and await pg.evaluate("document.documentElement.scrollWidth <= innerWidth")
    await shot(pg, "rooms-18b-replies-computer")
    await pg.set_viewport_size({"width": 390, "height": 844}); await pg.wait_for_timeout(500)
    # with a room open, the way to My projects says so too (on a phone it is on the Versions tab)
    await pg.fill("#acctCode", CODE); await pg.locator("#projList .rooms .roomchip").nth(1).tap(); await toast(pg, "Opened “Bedroom”, as you saved it.")
    await pg.tap("#tabBar [data-tab=versions]")
    assert await pg.inner_text("#versionsCard .myprojects") == "My projects · 1 reply"
    await pg.tap("#versionsCard .myprojects"); await pg.wait_for_selector("#projList .proj .req"); await pg.wait_for_timeout(450)
    # its way on opens the request's own page in a tab of its own, so the room stays as it is; there one is chosen
    async with ctx.expect_page() as opened:
        await pg.tap("#projList .req .reqgo")
    st = await opened.value; st.on("pageerror", lambda e: errs.append(str(e))); await st.wait_for_selector("#open:not([hidden])")
    assert st.url.endswith("status.html#" + mine) and await pg.locator("#acctPop").is_visible() and await pg.evaluate("!!S.pic && Acct.kept()")
    await st.locator("#replies .reply .btn").first.tap(); await st.wait_for_selector("#confirm:not([hidden])"); await st.tap("#confirmYes"); await st.wait_for_selector("#matched:not([hidden])"); await st.close()
    # My projects opened again: which one was chosen, and the way to their details. Nothing is waiting any more.
    await pg.tap("#acctClose"); await pg.tap("#versionsCard .myprojects")
    await pg.wait_for_function("(document.querySelector('#projList .req .reqhead strong') || {}).textContent === 'You chose a general contractor from Google’s list'", timeout=20000)
    (card,) = await pg.evaluate(REQ, "#projList .proj")
    assert card["lines"] == [["A general contractor from Google’s list", "Will do it at the estimate", want]] and card["go"] == "See how to reach them" and "Open until" not in card["sub"] and card["sub"].endswith(" · Room 1, Bedroom"), card
    assert not await pg.evaluate("document.getElementById('acctBtn').classList.contains('news')") and await pg.evaluate("document.querySelector('#versionsCard .myprojects').textContent") == "My projects"
    await shot(pg, "rooms-19-chosen")
    # ---- a one-room request sent while signed in is in its project too. A new project, one room, sent the way one room always was…
    first = await pg.evaluate("Acct.projects[0].id")
    await pg.tap("#projNew"); await pg.wait_for_selector("#roomPop:not([hidden])")
    await pg.locator("#roomNames .chip", has_text="Kitchen").tap(); await pg.set_input_files("#roomFile", ROOM); await pg.wait_for_selector("#roomThumb:not([hidden])"); await pg.check("#roomConsent")
    if await pg.locator("#roomCodeField").is_visible(): await pg.fill("#roomCode", CODE)
    await pg.tap("#roomGo"); await started(pg, 2, "Kitchen")
    await pg.evaluate("(() => { setPaint('walls', '#B9785A'); renderAll(); })()"); await see_price(pg, {"supply": "me", "move": "me"}); p3 = await pg.evaluate("priced().total")
    assert await pg.inner_text("#proBtn") == "Get this confirmed by a local painter"
    await pg.tap("#proBtn"); await pg.wait_for_selector("#zipPop:not([hidden])"); assert not await pg.locator("#sendPop").is_visible()
    await pg.fill("#zip", "08997"); await pg.tap("#zipGo"); await pg.wait_for_selector("#pickStep:not([hidden])"); await pg.wait_for_timeout(450)
    await pg.locator("#googleList .pickrow").first.tap(); await pg.tap("#pickNext"); await pg.wait_for_selector("#contactPop:not([hidden])"); await pg.wait_for_timeout(450)
    await pg.fill("#cFirst", "Ines"); await pg.fill("#cTown", "Roomtown"); await pg.fill("#cPhone", "6095550177"); await pg.check("#cAgree")
    second, kitchen = await pg.evaluate("Acct.saved.id"), await pg.evaluate("Acct.saved.room"); asked.clear(); posts.clear(); await pg.tap("#contactSend")
    await pg.wait_for_function("location.pathname.endsWith('status.html')", timeout=60000); await pg.wait_for_selector("#open:not([hidden])")
    one = await pg.evaluate("location.hash.slice(1)")
    assert "POST match/jobs" in asked and posts == [] and claims == [{"token": one, "room": kitchen}], (asked, claims)      # …then tied to the account by its link, with the room it came from
    assert await pg.locator("#roomsSent .line").count() == 0 and (await pg.inner_text("#estimate")).replace("\u00a0", " ") == words(p3)
    # …and there it is, in the new project. Nobody has answered, so nothing is said to be waiting.
    await pg.goto(BASE); await pg.wait_for_function("Acct.ready && Acct.user && Acct.requests.length === 2", timeout=20000)
    assert not await pg.evaluate("document.getElementById('acctBtn').classList.contains('news')")
    await pg.tap("#acctBtn"); await pg.wait_for_selector("#projList .proj .req"); await pg.wait_for_timeout(450)
    assert await pg.evaluate("[...document.querySelectorAll('#projList .proj')].map((r) => [+r.dataset.id, r.querySelectorAll('.req').length])") == [[second, 1], [first, 1]]
    (card,) = await pg.evaluate(REQ, "#projList .proj[data-id='%d']" % second)
    assert card["title"] == "Sent to 1 painter" and card["sub"].startswith("Sent ") and " · Open until " in card["sub"] and "Kitchen" not in card["sub"], card
    assert card["lines"] == [["A painter from Google’s list", "Not on HueQuote yet. We are reaching out to them for you.", ""]] and card["go"] == "Open the request" and card["href"] == "status.html#" + one, card
    await shot(pg, "rooms-20-two-projects")
    # the first project is deleted: its request stands, listed after the projects
    await pg.locator("#projList .proj[data-id='%d'] .chip" % first, has_text="Delete").tap(); await pg.locator("#projList .proj[data-id='%d'] .chip" % first, has_text="Tap again").tap()
    await pg.wait_for_selector("#reqLoose:not([hidden])")
    assert await pg.inner_text("#reqLoose h4") == "One more request" and await pg.inner_text("#reqLoose > small") == "Sent from a room that is not in a project now."
    (card,) = await pg.evaluate(REQ, "#reqLoose")
    assert card["title"] == "You chose a general contractor from Google’s list" and card["href"] == "status.html#" + mine and await pg.locator("#projList .proj").count() == 1 and await pg.evaluate("document.documentElement.scrollWidth <= innerWidth")
    await shot(pg, "rooms-21-one-more-request")
    assert not errs, errs
    await ctx.close()


async def main():
    # ROOMS names the parts to run. The stand-in server allows itself 500 units of AI a day, as the real one does at most,
    # and the parts together open more rooms than that pays for: "fresh" and "send" are each run alone, on a server just started.
    parts = {"phone": phone, "computer": computer, "trouble": trouble, "price": price, "fresh": fresh, "send": send}
    which = os.environ.get("ROOMS", "phone computer trouble price").split()
    async with async_playwright() as p:
        b = await p.chromium.launch()
        for name in which:
            await parts[name](b)
        await b.close()
    print("rooms: ok (" + ", ".join(which) + ")")

asyncio.run(main())
