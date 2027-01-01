"""Tap through the room editor in a phone-size browser, then once more with a mouse at desktop size.

    python tests/run_local.py &        (stand-in AI: the 3D model is a plain box, the AI's redraw barely changes the picture)
    python tests/browser_lab.py [folder for screenshots]
"""
import asyncio, os, sys
from playwright.async_api import async_playwright

BASE = "http://localhost:8765/"
CODE, OWNER = "local-test-access-code-000000", "local-owner-password"
ROOM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "room.jpg")
SHOTS = sys.argv[1] if len(sys.argv) > 1 else None
# Helpers that run in the page. Positions are in the picture's own pixels.
HELP = """window.T = {
  now: () => document.getElementById('room').getContext('2d').getImageData(0, 0, S.pic.w, S.pic.h).data,
  save: () => { T.saved = Array.from(T.now()); },
  // how different the picture is from the saved copy: on one surface (an id, or 'floor') and everywhere else
  diff: (id) => { const now = T.now(), st = S.pic.room, on = [0, 0], off = [0, 0];
    for (let p = 0; p < S.pic.w * S.pic.h; p += 5) { const d = Math.abs(now[p * 4] - T.saved[p * 4]) + Math.abs(now[p * 4 + 1] - T.saved[p * 4 + 1]) + Math.abs(now[p * 4 + 2] - T.saved[p * 4 + 2]);
      const here = id === 'floor' ? st.floor[p] : st.ids[p] === id && st.cover[p] > 200, near = id === 'floor' ? false : st.ids[p] === id;
      if (here) { on[0] += d; on[1]++; } else if (!near) { off[0] += d; off[1]++; } }
    return [on[0] / Math.max(1, on[1]), off[0] / Math.max(1, off[1])]; },
  // how far the picture is from the customer's own photo; with a share, only the left part of it
  fromPhoto: (share) => { const now = T.now(), o = S.first.getContext('2d').getImageData(0, 0, S.pic.w, S.pic.h).data; let d = 0, n = 0;
    for (let y = 130; y < S.pic.h; y += 7) for (let x = 0; x < S.pic.w * (share || 1); x += 5) { const k = (y * S.pic.w + x) * 4; d += Math.abs(now[k] - o[k]) + Math.abs(now[k + 1] - o[k + 1]) + Math.abs(now[k + 2] - o[k + 2]); n++; }
    return d / n; },
  // whether a point of the picture can be tapped: nothing floating on the photo covers it
  free: (x, y) => { const c = document.getElementById('room'), r = c.getBoundingClientRect(), k = r.width / S.pic.w;      // with room to spare: a touch near a button goes to the button
    return [[0, 0], [-18, 0], [18, 0], [0, -18], [0, 18]].every(([dx, dy]) => document.elementFromPoint(r.left + x * k + dx, r.top + y * k + dy) === c); },
  // a point well inside one surface, with no thing on top of it and no button over it
  inside: (id) => { const w = S.pic.w, h = S.pic.h, st = cur();
    for (let y = 30; y < h - 30; y += 6) for (let x = 30; x < w - 30; x += 6) {
      let ok = !hit(x, y) && T.free(x, y);
      for (const [dx, dy] of [[0, 0], [-14, 0], [14, 0], [0, -14], [0, 14]]) { const p = (y + dy) * w + x + dx; if (id === 'floor' ? !st.floor[p] : st.ids[p] !== id || st.cover[p] < 200) ok = false; }
      if (ok) return [x, y]; }
    return null; },
  // a point that is no surface, no floor and no thing
  nothing: () => { const w = S.pic.w, h = S.pic.h, st = cur();
    for (let y = 20; y < h - 20; y += 4) for (let x = 20; x < w - 20; x += 4) {
      let ok = !hit(x, y) && T.free(x, y);
      for (const [dx, dy] of [[0, 0], [-5, 0], [5, 0], [0, -5], [0, 5]]) { const p = (y + dy) * w + x + dx; if (st.ids[p] || st.floor[p]) ok = false; }
      if (ok) return [x, y]; }
    return null; },
  thing: (label) => S.pic.things.find((t) => t.label === label),
  center: (label) => { const r = placed(T.thing(label)); return [r.x + r.w / 2, r.y + r.h * 0.6]; },
  tags: () => [...document.querySelectorAll('#tagList button')].map((b) => b.firstChild.textContent),
  picked: () => S.sel.map((t) => t.label),
  part: () => { const w = document.querySelector('#wallList:not([hidden]) [aria-pressed=true]'), t = document.querySelector('#partList [aria-pressed=true]'); return w ? w.firstChild.textContent : t ? t.textContent : ''; },
  tiles: () => [...document.querySelectorAll('#partList .tile')].map((b) => b.textContent + (b.getAttribute('aria-pressed') === 'true' ? ' *' : '')),
  versions: () => [...document.querySelectorAll('#versionList .ver, #versionStrip .ver')].map((b) => b.querySelector('b').textContent + (b.getAttribute('aria-pressed') === 'true' ? ' *' : '')),
  talk: () => [...document.querySelectorAll('#talk div')].map((d) => d.className + ': ' + d.textContent),
  // a picture's outlines, to hold against the same picture after it has been read again
  outlines: (pic) => ({ ids: pic.room.ids.slice(), cover: pic.room.cover.slice(), floor: pic.room.floor.slice(), things: JSON.stringify(pic.things.filter((t) => !t.copy).map((t) => [t.label, t.ax0, t.ay0, t.box])), geom: JSON.stringify([pic.horizon, pic.focal, pic.aim]) }),
  sameOutlines: (pic, was) => { const now = T.outlines(pic), eq = (a, b) => a.length === b.length && a.every((v, i) => v === b[i]); return [eq(now.ids, was.ids), eq(now.cover, was.cover), eq(now.floor, was.floor), now.things === was.things, now.geom === was.geom]; },
  drops: () => [...document.querySelectorAll('#drops button')].filter((b) => !b.hidden).length,
  // the emptied room numbers its walls afresh: swapped, merged into one, or given new numbers, they must come back as the photo's own
  walls: () => { const room = S.pic.room, n = room.ids.length, ws = S.pic.surfaces.filter((s) => s <= 6), a = ws[0], b = ws[1];
    const mk = (f) => ({ ids: Uint8Array.from(room.ids, f), cover: room.cover, floor: room.floor, px: room.px, ref: {} });
    const same = (st) => { let ok = 0, all = 0; for (let p = 0; p < n; p += 3) if (room.ids[p] >= 1 && room.ids[p] <= 6 && room.cover[p] > 127) { all++; if (st.ids[p] === room.ids[p]) ok++; } return ok / all; };
    return [(v) => v === a ? b : v === b ? a : v, (v) => v === b ? a : v, (v) => v === a ? 5 : v === b ? 6 : v].map((f) => { const st = mk(f); matchWalls(room, st); return same(st); }); },
};"""


async def tab(pg, name):
    """On a phone the panel is three tabs. With a mouse they are all on the page, and this does nothing."""
    if await pg.locator("#tabBar").is_visible() and await pg.evaluate("S.tab") != name:
        await pg.click("#tabBar [data-tab=%s]" % name)


async def part(pg, key):
    """Pick a part to paint as a keyboard would: its tile, and for one wall (or all of them again) its chip under the tiles."""
    key = str(key)
    if key == "walls" or key in "123456":
        if not await pg.locator("#wallList").is_visible():
            await pg.locator("#partList [data-part=walls]").click()
        await pg.locator("#wallList [data-part='%s']" % key).click()
    else:
        await pg.locator("#partList [data-part='%s']" % key).click()


async def looks(pg, shots=None):
    """The room opens as the photo itself, nothing changed, and nothing is offered to put on it: no ready-made looks. Then back to the bare room, for the rest of the script."""
    phone = await pg.locator("#tabBar").is_visible()
    assert await pg.evaluate("[H.length, S.tab, T.tags(), S.paint, S.floorKey]") == [0, "change", [], {}, ""] and await pg.evaluate("T.fromPhoto()") < 0.5      # their photo, exactly as it was taken: no color and no floor put on it
    assert await pg.evaluate("T.versions()") == ["Your photo *"]
    assert await pg.locator("#ideaList").count() == 0 and "ready-made" not in (await pg.evaluate("document.getElementById('versionsCard').textContent")).lower()      # the section is gone
    assert await pg.locator("#hint").count() == 0 and await pg.locator("#thingsWait").count() == 0 and await pg.evaluate("document.querySelector('.lip').innerText.trim()") == ""      # nothing is written under the photo
    assert await pg.locator("#priceBtn").is_disabled() and await pg.locator("#finishBtn").is_disabled() and await pg.locator("#undoBtn").is_disabled()      # nothing to price, make real or undo yet
    # floating on the photo, small and light so the photo shows: back, the way to their photo, share, undo and redo as thin glass, and a bare "?" for the tips.
    # Nothing is written on the photo: no chip saying what it is, and no strip of steps.
    assert await pg.inner_text("#seeBtn") == "See my photo" and await pg.locator("#stepStrip").count() == 0 and not await pg.locator("#statChip").is_visible() and not await pg.locator("#statChip2").is_visible()
    assert "AI picture" not in await pg.inner_text(".photo") and "Quick preview" not in await pg.inner_text(".photo") and "Price" not in await pg.inner_text(".photo")
    over = await pg.evaluate("(() => { const c = document.querySelector('.photo').getBoundingClientRect(); return ['againBtn', 'howBtn', 'seeBtn', 'shareBtn', 'undoBtn', 'redoBtn'].map((id) => { const e = document.getElementById(id), r = e.getBoundingClientRect(); return r.width > 0 && Math.round(r.height) === 36 && r.left >= c.left - 20 && r.right <= c.right + 20 && r.top >= c.top && r.bottom <= c.bottom; }); })()")
    assert all(over), over
    glass = await pg.evaluate("['againBtn', 'seeBtn', 'shareBtn', 'undoBtn', 'redoBtn', 'howBtn'].map(id => getComputedStyle(document.getElementById(id)).backgroundColor)")
    assert glass[:5] == ["rgba(255, 255, 255, 0.5)"] * 5 and glass[5] == "rgba(0, 0, 0, 0)", glass                 # half as white as glass elsewhere; the "?" has no circle at all
    assert await pg.evaluate("(() => { const b = document.getElementById('howBtn'), r = b.getBoundingClientRect(), c = document.getElementById('room').getBoundingClientRect(); return [b.textContent, getComputedStyle(b).boxShadow, r.right > c.right - 60 && r.top < c.top + 60]; })()") == ["?", "none", True]
    assert await pg.evaluate("['againBtn', 'howBtn', 'shareBtn', 'undoBtn', 'redoBtn'].map(id => document.getElementById(id).getAttribute('aria-label'))") == ["Start over with a new photo", "Show me how this works", "Share this picture", "Undo", "Redo"]
    # See my price is the main button, Make it real the outlined one beside it; no send arrow anywhere
    assert await pg.evaluate("[document.getElementById('finishBtn').classList.contains('outline'), document.getElementById('priceBtn').classList.contains('outline'), document.querySelectorAll('#sayForm button').length, document.querySelectorAll('#finishBtn .count').length]") == [True, False, 0, 0]
    if phone:                                                                                                    # one tab of the panel at a time, colors and floor first
        assert await pg.evaluate("[...document.querySelectorAll('#tabBar button')].map(b => b.textContent + (b.getAttribute('aria-pressed') === 'true' ? ' *' : ''))") == ["Colors & floor *", "Ask", "Versions"]
        assert await pg.locator("#changeCard").is_visible() and not await pg.locator("#versionsCard").is_visible() and not await pg.locator("#chatCard").is_visible() and not await pg.locator("#finishBtn").is_visible()
        box, bar, act = [await pg.locator(q).bounding_box() for q in ("#room", "#tabBar", "#actionBar")]
        assert bar["y"] + bar["height"] >= 843 and act["y"] + act["height"] <= bar["y"] + 1 and box["height"] <= 844 * 0.40 + 1, (box, bar, act)
        assert box["x"] == 0 and box["y"] == 0 and abs(box["width"] - 390) < 1 and not await pg.locator(".bar").is_visible(), box      # the photo fills the top, edge to edge, whole
        assert abs(box["width"] / box["height"] - await pg.evaluate("S.pic.w / S.pic.h")) < 0.01
    if shots:
        await shots("lab-1-as-it-opens")
    # a color and a floor of their own: now there is something to price and to make real, and the hint steps aside
    await pg.locator("#choiceRoll .color[title=Butter]").click(); await pg.locator("#floorRoll [data-floor=oak]").click()
    assert await pg.evaluate("[H.length, T.tags()]") == [2, ["Light oak hardwood", "Butter walls"]] and await pg.evaluate("T.fromPhoto()") > 8
    assert await pg.locator("#priceBtn").is_enabled() and await pg.evaluate("getComputedStyle(document.getElementById('priceBtn')).backgroundColor") == "rgb(21, 20, 17)" and await pg.inner_text("#finishBtn .count") == "2"
    # the two main buttons: on a phone slimmer from top to bottom (V41), side by side across the screen as before; 54px tall anywhere wider
    real, price = [await pg.locator(q).bounding_box() for q in ("#finishBtn", "#priceBtn")]
    assert [round(real["height"]), round(price["height"])] == ([44, 44] if phone else [54, 54]) and abs(real["y"] - price["y"]) < 1, (real, price)
    if phone:
        assert abs(real["x"] - 16) < 1 and abs(price["x"] + price["width"] - (390 - 16)) < 1 and abs(price["x"] - real["x"] - real["width"] - 8) < 1 and price["width"] > real["width"], (real, price)
    # Versions holds their photo. With changes on top the room is not that picture; a tap on it gives the room as it was taken, and one step to undo.
    await tab(pg, "versions")
    assert await pg.evaluate("T.versions()") == ["Your photo"] and await pg.inner_text("#versNow") == "1 picture"
    await pg.locator(".ver").first.click()                                                                        # (the Versions tab on a phone, the strip under the photo on a wide screen)
    assert await pg.evaluate("[T.tags().length, H.length]") == [0, 3] and await pg.evaluate("T.fromPhoto()") < 2 and await pg.locator("#priceBtn").is_disabled()
    assert await pg.evaluate("T.versions()") == ["Your photo *"] and "Your photo is your room again" in await pg.inner_text("#toast")
    await pg.locator(".ver").first.click()                                                                        # already there: nothing to undo is added
    assert await pg.evaluate("H.length") == 3 and "the picture you are on" in await pg.inner_text("#toast")
    await pg.click("#undoBtn")
    assert await pg.evaluate("[H.length, R.length, T.tags()]") == [2, 1, ["Light oak hardwood", "Butter walls"]]
    if phone:
        await tab(pg, "change"); assert await pg.locator("#changeCard").is_visible() and not await pg.locator("#versionsCard").is_visible()
        await tab(pg, "ask"); assert await pg.locator("#chatCard").is_visible() and not await pg.locator("#changeCard").is_visible()
        assert await pg.locator("#finishBtn").is_visible() and await pg.evaluate("T.tags()") == await pg.evaluate("[...document.querySelectorAll('#chatCard #tagList button')].map(b => b.firstChild.textContent)")
        assert await pg.evaluate("T.tags().length") == 2 and not await pg.locator("#tagList").is_visible() and await pg.inner_text("#finishBtn .count") == "2" and await pg.inner_text("#askNow") == "2 waiting"      # on a phone they are not listed under the typing box (V40): the count says how many
        await tab(pg, "versions"); assert await pg.locator("#versionsCard").is_visible() and not await pg.locator("#chatCard").is_visible()
    await plain(pg)


async def plain(pg):
    """The bare room with nothing changed and nothing to undo, on the colors tab: where the rest of the script starts."""
    await pg.evaluate("(() => { S.paint = {}; S.floorKey = ''; S.floorMat = 'wood'; H.length = 0; R.length = 0; S.marked = false; S.target = 'walls'; S.tab = 'change'; Object.assign(S.lib, { open: false, family: 0, lead: '', strip: '' }); changed(); scrollTo(0, 0); })()")


async def open_room(pg, shots=None):
    """In through the door as a customer does: nothing to fill in at first, then a photo, then the wait."""
    await pg.goto(BASE)
    door = await pg.inner_text("#intro")
    assert "See your room in a new look" in door and "Try it on your room" in door and "Nobody calls you until you say so" in door and "Access code" not in door
    assert await pg.locator("#hero svg").is_visible() and not await pg.locator("#setup").is_visible() and not await pg.locator("#stage").is_visible()
    box = await pg.locator("#startBtn").bounding_box()
    assert box["y"] + box["height"] < (pg.viewport_size["height"]), "the one button is on the first screen"
    assert await pg.inner_text("#heroTag") == "Before"
    await pg.wait_for_function("document.getElementById('heroTag').textContent !== 'Before'", timeout=8000)      # the room at the door changes by itself
    if shots:
        await pg.wait_for_timeout(1100); await shots("lab-0-door")
    # a photo in: only now the code (while this is a private preview) and the yes to the photo being processed
    await pg.set_input_files("#library", [ROOM]); await pg.wait_for_selector("#setup:not([hidden])"); await pg.wait_for_selector("#thumb:not([hidden])")
    assert not await pg.locator("#intro").is_visible() and await pg.locator("#buildBtn").is_disabled()
    await pg.fill("#code", CODE); assert await pg.locator("#buildBtn").is_disabled()
    await pg.check("#consent"); assert await pg.locator("#buildBtn").is_enabled()
    # the wait: their photo and a bar on top, and a tour of what can be done in the room, shown on the drawn room. No question to answer.
    await pg.click("#buildBtn"); await pg.wait_for_selector("#waitSheet:not([hidden])")
    wait = await pg.inner_text("#waitSheet")
    assert "Getting your room ready" in wait and "Usually about half a minute" in wait and "here is what you can do" in wait.lower() and "Tap a wall to paint it" in wait
    assert "What are you thinking of changing?" not in wait and await pg.locator("#wantList").count() == 0 and not await pg.locator("#tourFoot").is_visible()
    assert await pg.evaluate("document.getElementById('waitPhoto').src.startsWith('data:image/jpeg')") and await pg.locator("#demo svg").count() == 1
    if shots:
        await pg.wait_for_timeout(1700); await shots("lab-0b-wait")
    await pg.wait_for_selector("#stage:not([hidden])", timeout=120000)
    assert not await pg.locator("#waitSheet").is_visible() and await pg.evaluate("document.documentElement.classList.contains('asking')") is False
    await pg.evaluate(HELP)


async def phone(b):
    ctx = await b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True, accept_downloads=True)
    pg = await ctx.new_page(); errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    cdp = await ctx.new_cdp_session(pg)
    touch = lambda kind, x=0, y=0: cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [] if kind == "touchEnd" else [{"x": x, "y": y}]})

    async def shot(name):
        if SHOTS:
            await pg.screenshot(path=os.path.join(SHOTS, name + ".png"))

    async def on_screen(at):
        box = await pg.locator("#room").bounding_box(); k = box["width"] / await pg.evaluate("S.pic.w")
        return box["x"] + at[0] * k, box["y"] + at[1] * k

    async def tap(at):
        x, y = await on_screen(at)
        await touch("touchStart", x, y); await touch("touchEnd")

    async def drag(at, dx, dy):
        x, y = await on_screen(at)
        await touch("touchStart", x, y)
        for i in range(1, 9):
            await touch("touchMove", x + dx * i / 8, y + dy * i / 8)
        await touch("touchEnd")

    tags = lambda: pg.evaluate("T.tags()")
    picked = lambda: pg.evaluate("T.picked()")
    undo = lambda: pg.click("#undoBtn")
    redo = lambda: pg.click("#redoBtn")
    color = lambda name: pg.locator("#choiceRoll .color[title='%s']" % name).click()
    pick = lambda key: part(pg, key)
    note = lambda: pg.evaluate("document.getElementById('choiceNote').textContent")
    held = asyncio.Event()                                                                                       # the furniture-free picture is kept back for a moment, to see the room without it
    async def hold(route):
        await held.wait(); await route.continue_()
    await pg.route("**/api/edit", hold)
    await open_room(pg, shot)
    assert await pg.evaluate("[S.target, !!S.raw, S.sample]") == ["walls", True, None] and not await pg.locator("#sampleBar").is_visible()
    # as the room opens, a pop-up on the photo, over the row of small buttons, says what can be done and that the furniture needs about a minute
    said = "Tap a wall or the floor to change it. Furniture will be ready to move in about a minute."
    assert await pg.evaluate("S.pic.emptying") == "running" and await pg.inner_text("#toast") == said and await pg.evaluate("document.getElementById('toast').classList.contains('on')")
    await pg.wait_for_timeout(450)                                                                               # it slides up; then it is plain to see, covering See my photo, share, undo and redo
    over = await pg.evaluate("(() => { const t = document.getElementById('toast'), r = t.getBoundingClientRect(), c = document.getElementById('room').getBoundingClientRect(), st = getComputedStyle(t); return [st.opacity, st.visibility, r.left >= c.left && r.right <= c.right && r.bottom <= c.bottom && r.top > c.top + c.height / 2].concat(['seeBtn', 'shareBtn', 'undoBtn', 'redoBtn'].map((id) => { const b = document.getElementById(id).getBoundingClientRect(), x = (b.left + b.right) / 2, y = (b.top + b.bottom) / 2; return document.elementFromPoint(x, y) === t; })); })()")
    assert over == ["1", "visible", True, True, True, True, True], over
    await shot("lab-0c-pop-up")
    await pg.wait_for_function("!document.getElementById('toast').classList.contains('on')", timeout=9000)       # and it goes by itself, a few seconds on
    await pg.wait_for_timeout(350)
    assert not await pg.locator("#toast").is_visible() and await pg.evaluate("document.elementFromPoint(...(() => { const b = document.getElementById('undoBtn').getBoundingClientRect(); return [(b.left + b.right) / 2, (b.top + b.bottom) / 2]; })()).closest('button').id") == "undoBtn"
    # trying to drag a thing meanwhile brings the pop-up back with why; a tap on it puts it away sooner
    await drag(await pg.evaluate("T.center('Furniture 1')"), 60, 10)
    assert await pg.inner_text("#toast") == "Getting the room ready to move things. About a minute, then try again." and await pg.locator("#toast").is_visible()
    await pg.locator("#toast").click(); await pg.wait_for_function("!document.getElementById('toast').classList.contains('on')", timeout=2000)
    # a change puts it away too: the colors work the whole time
    await pg.evaluate("flash('one more')"); await color("Sage")
    assert await tags() == ["Sage walls"] and not await pg.evaluate("document.getElementById('toast').classList.contains('on')")
    await undo(); held.set()
    await pg.wait_for_function("S.pic.emptying === 'ready'", timeout=60000)
    assert await pg.inner_text("#toast") == "Furniture is ready to move." and await pg.evaluate("document.getElementById('toast').classList.contains('on')")      # and when the picture is in, it says so
    await plain(pg)
    await looks(pg, shot)
    # the "?" on the photo plays the same tour again: six things, each done in front of them, moving on by itself
    await pg.click("#howBtn"); await pg.wait_for_selector("#waitSheet:not([hidden])")
    tour = lambda: pg.evaluate("[document.getElementById('tourKind').textContent, document.getElementById('tourTitle').textContent, document.querySelectorAll('#tourDots button').length, [...document.querySelectorAll('#tourDots button')].findIndex(b => b.getAttribute('aria-current') === 'true')]")
    assert await tour() == ["How it works", "Tap a wall to paint it", 6, 0] and not await pg.locator("#waitHead").is_visible() and await pg.locator("#tourClose").is_visible()
    assert await pg.evaluate("document.getElementById('demo').style.getPropertyValue('--w')") == "#D8CCB6"      # the drawn room starts as it was
    await pg.wait_for_function("document.getElementById('demoTap').classList.contains('on')", timeout=3000)      # a finger comes in, taps the wall, and the wall takes a color
    await pg.wait_for_function("document.getElementById('demo').style.getPropertyValue('--w') === '#A9B8A2'", timeout=5000)
    await pg.locator("#tourDots button").nth(2).click()                                                          # a dot jumps to that step, with the room as the steps before left it
    assert (await tour())[1::2] == ["Tap furniture to move it or take it out", 2] and await pg.evaluate("document.getElementById('demo').style.getPropertyValue('--f')") == "#D9BE94"
    await pg.wait_for_function("document.getElementById('demo').classList.contains('nosofa')", timeout=6000)     # the × takes the sofa out
    await pg.wait_for_function("document.getElementById('tourTitle').textContent === 'Or just say it'", timeout=8000)      # and it moves on by itself
    await pg.wait_for_function("document.getElementById('demoBubble').classList.contains('on')", timeout=3000)
    await pg.locator("#tourDots button").nth(5).click()
    assert "Nobody calls you until you say so" in await pg.inner_text("#tourText"); await pg.wait_for_function("document.getElementById('demoPrice').classList.contains('on')", timeout=3000)
    await shot("lab-0c-how-it-works")
    await pg.click("#tourClose")
    assert not await pg.locator("#waitSheet").is_visible() and await pg.evaluate("document.documentElement.classList.contains('asking')") is False

    # what a customer sees: no test-bench boxes, no prices of AI steps; the owner's time and cost is tucked away, closed
    seen = await pg.inner_text("#main")
    assert "Scorecard" not in seen and "Things" not in seen and "¢" not in seen and "Paint" in seen and "Floor" in seen and "Say what you want changed, in your own words, then tap Make it real." in await pg.evaluate("document.getElementById('chatCard').textContent")
    assert await pg.evaluate("[!!document.getElementById('thingList'), document.querySelector('details.owner').open]") == [False, False]
    assert "about" in await pg.evaluate("document.getElementById('logList').textContent")                        # the owner's log is still kept
    # no price while the room is being changed: it comes at the end, behind See my price, and there is nothing to price yet
    assert "Price for this look" not in seen and not await pg.locator("#priceCard").is_visible() and await pg.locator("#priceBtn").is_disabled()
    assert await pg.inner_text("#priceBtn") == "See my price" and await pg.evaluate("S.step") == "design"
    # the room opens on the customer's own photo, before the background work is done; nothing to undo or redo yet
    early = await pg.evaluate("[S.pic.emptying, S.staged, S.pic.baked]")
    assert early[0] in ("running", "ready") and early[1] is False and early[2] is False, early
    assert await pg.evaluate("T.fromPhoto()") < 0.5 and await pg.locator("#finishBtn").is_disabled() and await pg.inner_text("#finishBtn") == "Make it real"
    assert await pg.locator("#undoBtn").is_disabled() and await pg.locator("#redoBtn").is_disabled() and not await pg.locator("#finishBtn").is_visible()      # nothing is waiting, so only See my price shows
    assert await pg.evaluate("S.pic.things.map(t => t.label)") == ["Blinds 1", "Furniture 1", "Picture 1"] and await pg.evaluate("S.turn % 5 === 0")
    # Paint: a tile for each part showing the color it has, the walls first and all at once; then the colors, ending in the way to all of them
    assert await pg.evaluate("T.tiles()") == ["Walls *", "Ceiling", "Trim", "Doors"] and await pg.evaluate("[...document.querySelectorAll('#wallList .chip')].map(b => b.firstChild.textContent)") == ["All walls", "Wall 1", "Wall 2"]
    assert await pg.evaluate("T.part()") == "All walls" and await pg.locator("#choiceRoll .color").count() == 17 and await pg.inner_text("#paintNow") == "All walls: as it is"
    assert await pg.evaluate("[...document.querySelectorAll('#partList .tile i')].every(i => /^rgb\\(/.test(i.style.background))")      # an unpainted part shows its own color from the photo
    assert await pg.evaluate("(() => { const r = document.getElementById('choiceRoll').getBoundingClientRect(), l = document.getElementById('libBtn').getBoundingClientRect(), a = document.getElementById('actionBar').getBoundingClientRect(); return r.top > 0 && r.bottom < a.top && l.left >= r.right && l.right <= innerWidth && l.bottom < a.top; })()")
    assert await pg.inner_text("#libBtn") == "All 1,610"
    # Floor: always showing under it, with its type, that type's floors, and More
    assert await pg.locator("#floorSect").is_visible() and await pg.inner_text("#floorNow") == "As it is" and await pg.inner_text("#floorMore") == "More" and not await pg.locator("#floorExtra").is_visible()
    await shot("lab-1-open")

    # the × on a picked thing, tapped before the room is ready: it is taken out the moment the room is ready
    waited = early[0] == "running" and await pg.evaluate("S.pic.emptying") == "running"
    if waited:
        await tap(await pg.evaluate("T.center('Furniture 1')"))
        assert await picked() == ["Furniture 1"] and await pg.evaluate("T.drops()") == 1
        await pg.locator("#drops button").first.click()
        assert await pg.evaluate("S.pic.queue.length") == 1 and "as soon as the room is ready" in await pg.inner_text("#toast") and await picked() == []
    await pg.wait_for_function("S.pic.emptying === 'ready'", timeout=60000)
    if waited:
        await pg.wait_for_function("T.thing('Furniture 1').hidden", timeout=5000)
        assert await tags() == ["Furniture 1 removed"] and await pg.evaluate("S.staged")
        await undo()
        assert await tags() == [] and await pg.evaluate("[T.thing('Furniture 1').hidden, S.staged]") == [False, False]
        await redo(); assert await tags() == ["Furniture 1 removed"]                                           # Redo brings back what Undo took away
        await undo(); assert await tags() == [] and await pg.locator("#redoBtn").is_enabled()
    assert await pg.locator("#undoBtn").is_disabled()

    # floors are on a roll to scroll through; a floor swap changes the floor and nothing else; Undo and Redo step through it
    await pg.evaluate("T.save()")
    await tap(await pg.evaluate("T.inside('floor')")); await pg.wait_for_timeout(700)                             # a tap on the floor in the photo brings the Floor section up under it
    assert await pg.evaluate("[S.target, S.marked, T.part()]") == ["floor", True, "All walls"] and await pg.locator("#floorRoll button.floor").count() == 13        # hardwood first: as it is, and twelve looks. The colors stay on the walls.
    assert await pg.evaluate("(() => { const f = document.getElementById('floorSect').getBoundingClientRect(), s = document.getElementById('stage').getBoundingClientRect(), a = document.getElementById('actionBar').getBoundingClientRect(); return f.top >= s.bottom - 8 && f.top < a.top - 120; })()")
    assert await pg.evaluate("(() => { const r = document.getElementById('floorRoll'); return r.scrollWidth > r.clientWidth * 2 && getComputedStyle(r).overflowX === 'auto'; })()")
    await pg.click("#floorMore")                                                                                 # More: the floor's options and its direction
    assert await pg.locator("#floorExtra").is_visible() and await pg.inner_text("#floorMore") == "Less" and await pg.locator("#floorOpts .optrow").count() == 2 and not await pg.locator("#turnRow").is_visible()
    await pg.locator("#floorRoll [data-floor=espresso]").click()                                                # far along the roll: it scrolls to it
    assert await pg.evaluate("document.getElementById('floorRoll').scrollLeft") > 200 and await pg.evaluate("S.marked") is False and await pg.inner_text("#floorNow") == "Espresso hardwood"
    on, off = await pg.evaluate("T.diff('floor')")
    assert on > 40 and off < 1.5, (on, off)
    # the floor is laid once and kept: a new wall color only lays the color, and the room's light is read once for each picture
    kept = await pg.evaluate("(() => { const was = LAID, light = LITS[0]; S.paint.walls = '#B9C4A7'; rebuildBase(); const a = LAID === was; delete S.paint.walls; rebuildBase(); return [a, LAID === was, LITS[0] === light, light.st === cur(), light.rim.at.length > 200]; })()")
    assert kept == [True, True, True, True, True], kept
    left = await pg.evaluate("document.getElementById('floorRoll').scrollLeft")
    await pg.locator("#floorRoll [data-floor=ebony]").click()
    assert abs(await pg.evaluate("document.getElementById('floorRoll').scrollLeft") - left) < 140                # the roll stays where it was
    assert await tags() == ["Ebony hardwood"] and await pg.evaluate("H.length") == 2
    turn = await pg.evaluate("S.turn"); await pg.click("#turn90")
    assert await pg.evaluate("S.turn") == (turn + 90) % 180
    await undo(); assert await pg.evaluate("[S.turn, S.floorKey]") == [turn, "ebony"]
    await undo(); assert await pg.evaluate("S.floorKey") == "espresso"
    await undo(); assert await pg.evaluate("S.floorKey") == "" and await pg.evaluate("T.diff('floor')") == [0, 0] and await pg.locator("#undoBtn").is_disabled()
    await redo(); await redo(); assert await pg.evaluate("[S.floorKey, R.length]") == ["ebony", 1]
    await pg.locator("#floorRoll [data-floor=oak]").click()                                                     # a new change ends what Redo could bring back
    assert await pg.evaluate("[S.floorKey, R.length]") == ["oak", 0] and await pg.locator("#redoBtn").is_disabled()
    assert await pg.evaluate("[asking(), askKind('move')]") == [["old", "stairs", "move"], "Flooring"]            # a floor alone: the flooring questions only
    assert await pg.evaluate("tradeOf(priced())") == "flooring" and await pg.evaluate("document.getElementById('proBtn').textContent") == "Get this confirmed by a local flooring company"
    for _ in range(3):
        await undo()
    assert await pg.evaluate("[S.floorKey, H.length, T.diff('floor')[0]]") == ["", 0, 0]

    # tap a wall to pick it: it gets a line around it, its chip is pressed, and only that wall takes the color
    walls = await pg.evaluate("S.pic.surfaces.filter(s => s <= 6)")
    assert len(walls) == 2 and await pg.evaluate("S.pic.surfaces") == walls + [7, 8, 9]
    await tap(await pg.evaluate("T.inside(%d)" % walls[0]))
    assert await pg.evaluate("[S.target, S.marked, T.part()]") == [str(walls[0]), True, "Wall 1"]
    on, off = await pg.evaluate("T.diff(%d)" % walls[0])
    assert 0.2 < on < 30 and off < 0.6, (on, off)                                                                  # a line around the picked wall, and only there
    assert "Only Wall 1 gets the color you pick." == await note() and await pg.inner_text("#paintNow") == "Wall 1: as it is" and (await pg.evaluate("T.tiles()"))[0] == "Walls *"
    await shot("lab-2-wall-picked")
    await color("Navy")
    # the tap paints, as ever, and shows under the row the seven shades that go with that color. Only those: no batches, no library.
    assert await pg.locator("#lib").is_visible() and not await pg.locator("#libFamilies").is_visible() and not await pg.locator("#libTitle").is_visible() and not await pg.locator("#libFine").is_visible()
    assert await pg.evaluate("[...document.querySelectorAll('#libStrips .strip > span')].map(e => e.textContent)") == ["Blueberry"] and await pg.locator("#libStrips .lsw").count() == 7 and await pg.inner_text("#libBtn") == "All 1,610"
    await pg.wait_for_timeout(700)                                                                               # on a phone the page moves up just enough for them to be in sight
    assert await pg.evaluate("(() => { const l = document.getElementById('lib').getBoundingClientRect(), s = document.getElementById('stage').getBoundingClientRect(), a = document.getElementById('actionBar').getBoundingClientRect(); return l.top >= s.bottom - 2 && l.bottom <= a.top && l.height < 90; })()")
    on, off = await pg.evaluate("T.diff(%d)" % walls[0])
    other = (await pg.evaluate("T.diff(%d)" % walls[1]))[0]
    assert on > 100 and other < 1.5 and await pg.evaluate("S.marked") is False, (on, other)                       # that wall is navy, the other wall is untouched
    # the line is gone once a color is chosen, so the color on the wall is the true one, with the room's own shading
    tone = await pg.evaluate("(() => { const now = T.now(), st = S.pic.room; let r = 0, g = 0, b = 0, n = 0; for (let p = 0; p < st.ids.length; p += 7) if (st.ids[p] === %d && st.cover[p] > 250) { r += now[p * 4]; g += now[p * 4 + 1]; b += now[p * 4 + 2]; n++; } return [r / n, g / n, b / n]; })()" % walls[0])
    assert tone[2] > tone[0] + 15 and tone[2] > tone[1] + 8 and tone[2] < 130, tone
    assert await pg.evaluate("getComputedStyle(document.querySelector(\"#wallList [data-part='%d'] .dot\")).backgroundColor" % walls[0]) == "rgb(47, 64, 88)"
    split = await pg.evaluate("document.querySelector('#partList [data-part=walls] i').style.background")           # the Walls tile splits: the navy wall, and the wall that is still as it was
    assert split.startswith("linear-gradient(90deg, rgb(47, 64, 88) 0%, rgb(47, 64, 88) 50%, rgb(") and await pg.inner_text("#paintNow") == "Wall 1: Navy", split
    await tap(await pg.evaluate("T.inside(7)"))
    assert await pg.evaluate("[S.target, T.part()]") == ["7", "Ceiling"]
    await color("Sage")
    await pick("8")                                                                                              # thin things are easier to pick from the tiles
    assert await pg.evaluate("[S.target, S.marked]") == ["8", True]
    await color("Black")
    await tap(await pg.evaluate("T.inside(9)"))
    assert await pg.evaluate("T.part()") == "Doors" and "Only the doors get the color you pick." == await note()
    await color("Clay")
    assert await tags() == ["Wall 1: navy", "Ceiling: sage", "Trim: black", "Doors: clay"]
    assert await pg.evaluate("[7, 8, 9].map(id => T.diff(id)[0] > 25)") == [True, True, True]
    await shot("lab-3-each-its-own-color")
    # "All walls" replaces the single-wall choices; one wall can then be picked out again
    await pick("walls"); await color("Cream")
    assert await pg.evaluate("document.querySelector('#partList [data-part=walls] i').style.background") == "rgb(233, 223, 200)"      # one color on every wall: the tile is whole again
    assert await tags() == ["Cream walls", "Ceiling: sage", "Trim: black", "Doors: clay"]
    await tap(await pg.evaluate("T.inside(%d)" % walls[1])); await color("Blue")
    assert await tags() == ["Cream walls", "Wall 2: blue", "Ceiling: sage", "Trim: black", "Doors: clay"]
    price = await pg.inner_text("#priceLines")
    assert "Paint the walls, ceiling, trim and doors" in price and "Cream" in price and "Blue" in price
    # paint alone: the two painting questions, on a screen of their own; the × goes back to the room
    assert await pg.evaluate("[asking(), askKind('move')]") == [["supply", "move"], "Painting"]
    assert await pg.evaluate("tradeOf(priced())") == "painter" and await pg.evaluate("document.getElementById('proBtn').textContent") == "Get this confirmed by a local painter"
    await pg.click("#priceBtn")
    assert await pg.evaluate("['askCount', 'askKind', 'askTitle'].map(id => document.getElementById(id).textContent)") == ["1 of 2", "Painting", "Who buys the paint?"]
    await pg.click("#askBack")
    assert await pg.evaluate("[S.step, document.documentElement.classList.contains('asking')]") == ["design", False] and not await pg.locator("#askCard").is_visible()
    # the floor is picked the same way; the colors stay on the part they were on
    await tap(await pg.evaluate("T.inside('floor')"))
    assert await pg.evaluate("[S.target, S.marked, T.part()]") == ["floor", True, "Wall 2"]
    await pg.locator("#floorRoll [data-floor=oak]").click()
    assert await pg.evaluate("S.floorKey") == "oak" and (await tags())[0] == "Light oak hardwood"
    # the floor library: four materials, each with its own looks and options, and each choice moves the floor's price
    per = lambda: pg.evaluate("priced().floor.per.map(v => Math.round(v * 100) / 100)")
    opt = lambda name, value: pg.locator("#floorOpts [data-opt=%s][data-value='%s']" % (name, value)).click()
    assert await pg.evaluate("[...document.querySelectorAll('#matList .chip')].map(b => b.textContent)") == ["Hardwood", "Vinyl plank", "Tile", "Carpet"]
    assert await pg.evaluate("document.querySelector('#matList [aria-pressed=true]').dataset.mat") == "wood" and await per() == [8, 15]
    await pg.evaluate("T.save()")
    await opt("layout", "herringbone")
    assert (await pg.evaluate("T.diff('floor')"))[0] > 8 and await per() == [11.6, 21.75] and (await tags())[0] == "Light oak hardwood, herringbone"
    await opt("width", "wide")
    assert await per() == [15.95, 29] and "Light oak hardwood, wide plank, herringbone, about 168 sq ft installed" in await pg.inner_text("#priceLines")
    await undo(); await undo()                                                                                   # an option is a change like any other
    assert await per() == [8, 15] and (await tags())[0] == "Light oak hardwood" and (await pg.evaluate("T.diff('floor')"))[0] == 0
    await pg.locator("#matList [data-mat=tile]").click()
    assert await pg.locator("#floorRoll button.floor").count() == 9 and await pg.evaluate("S.floorKey") == "oak"   # looking at another material changes nothing yet
    await pg.locator("#floorRoll [data-floor=slate]").click()
    assert await per() == [10, 20] and (await tags())[0] == "Dark slate tile"
    await opt("size", "24"); await opt("lay", "diagonal"); await opt("grout", "light")
    assert await per() == [14, 29] and (await tags())[0] == "Dark slate tile, 24 × 24, diagonal, light grout"
    assert await pg.evaluate("priced().floor.range") == [2350, 4870]                                             # 168 square feet at $14 to $29
    await pg.locator("#matList [data-mat=vinyl]").click(); await pg.locator("#floorRoll [data-floor=v_walnut]").click()
    assert await per() == [5, 10] and (await tags())[0] == "Walnut vinyl plank"                                  # the same look as wood, at a lower price
    await pg.locator("#matList [data-mat=carpet]").click()
    assert await pg.locator("#floorRoll button.floor").count() == 13
    await pg.locator("#floorRoll [data-floor=carpetgray]").click(); await opt("texture", "loop")
    assert await per() == [3, 8] and (await tags())[0] == "Gray carpet, loop" and not await pg.locator("#turnRow").is_visible()
    await tab(pg, "ask"); await pg.fill("#sayText", "walnut floor herringbone wide plank"); await pg.press("#sayText", "Enter"); await tab(pg, "change")       # typed: a look and its options in one go
    assert await pg.evaluate("[S.floorKey, S.floorOpt.layout, S.floorOpt.width, S.floorMat]") == ["walnut", "herringbone", "wide", "wood"]
    assert "Done: walnut hardwood, wide plank, herringbone." in await pg.inner_text("#talk")
    for _ in range(8):
        await undo()
    assert await pg.evaluate("[S.floorKey, JSON.stringify(S.floorOpt) === JSON.stringify(FLOOR_DEFAULTS), S.target]") == ["oak", True, "floor"]
    await shot("lab-10-floor-library")
    # a tap on something that cannot be picked says how to change it anyway
    spot = await pg.evaluate("T.nothing()")
    if spot:
        await tap(spot)
        assert await pg.evaluate("S.target") == "floor" and "Type what you want instead" in await pg.inner_text("#toast")
    # on a phone the waiting changes are counted on Ask but not listed, so there is no × to tap: a change is taken back where
    # it was made (the part's own "As it is"), or with Undo, which also brings it back
    await tab(pg, "ask"); assert await pg.inner_text("#askNow") == "6 waiting" and not await pg.locator("#tagList").is_visible() and await pg.locator("#sayText").is_visible()
    await tab(pg, "change"); await part(pg, await pg.evaluate("S.pic.surfaces.find((id) => surfName(id) === 'Trim')")); await pg.locator("#choiceRoll .color[title='As it is']").click()
    assert "Trim: black" not in await tags()
    await undo(); assert "Trim: black" in await tags()
    for _ in range(3):                                                                                           # the floor, the one wall, all walls
        await undo()
    assert await tags() == ["Wall 1: navy", "Ceiling: sage", "Trim: black", "Doors: clay"]
    assert await pg.evaluate("T.walls()") == [1, 1, 1]                                                          # walls keep their numbers in the emptied room

    # the color library: all of our own colors, in fourteen batches. It opens from "All 1,610", or at a color's own batch from a tap on that color. No search box.
    await pick(walls[1])
    assert await pg.locator("#libStrips .strip").count() == 1 and await pg.inner_text("#libBtn") == "All 1,610" and await pg.locator("#lib input").count() == 0      # the seven shades of the color last tapped are still under the row
    await pg.click("#libBtn")                                                                                    # All 1,610: the library, at the batch those seven belong to, their strip first
    assert await pg.locator("#lib").is_visible() and await pg.locator("#libFamilies").is_visible() and await pg.locator("#libFine").is_visible() and await pg.inner_text("#libBtn") == "Fewer colors"
    assert await pg.evaluate("[document.querySelector('#libFamilies [aria-pressed=true]').getAttribute('aria-label') === document.querySelector('#libTitle strong').textContent, document.querySelector('#libStrips .strip > span').textContent.toLowerCase() === S.lib.lead, document.querySelectorAll('#libStrips .strip').length > 14]") == [True, True, True]
    # the batches: fourteen plain dots in two even rows of seven, on the same columns as the shades. No bubbles, no words, nothing to scroll sideways.
    fams = await pg.evaluate("(() => { const host = document.getElementById('libFamilies'), b = [...host.querySelectorAll('.fam')], r = b.map(e => e.getBoundingClientRect()), cell = [...document.querySelectorAll('#libStrips .strip:first-child .lsw')].map(e => e.getBoundingClientRect()); return [b.length, new Set(r.map(v => Math.round(v.top))).size, new Set(r.map(v => Math.round(v.left))).size, host.scrollWidth <= host.clientWidth, b.every(e => !e.textContent.trim() && e.getAttribute('aria-label')), document.querySelectorAll('#libFamilies .chip, #libFamilies .dot').length, r.slice(0, 7).every((v, i) => Math.abs((v.left + v.right) / 2 - (cell[i].left + cell[i].right) / 2) < 1.5)]; })()")
    assert fams == [14, 2, 7, True, True, 0, True], fams
    assert await pg.evaluate("[...document.querySelectorAll('#libFamilies .fam')].map(b => b.dataset.family)") == ["Whites", "Neutrals", "Pinks", "Reds", "Oranges", "Yellows", "Limes", "Greens", "Teals", "Aquas", "Blues", "Indigos", "Purples", "Berries"]
    await pg.locator("#libFamilies [data-family=Whites]").click()
    assert await pg.locator("#libStrips .strip").count() == 16 and await pg.locator("#libStrips .lsw").count() == 112 and await pg.evaluate("[...document.getElementById('libTitle').children].map(e => e.textContent)") == ["Whites", "112 colors"]      # sixteen strips of seven; the name of the batch that is showing
    await pg.locator("#libFamilies [data-family=Greens]").click()
    assert await pg.locator("#libStrips .strip").count() == 15 and await pg.evaluate("document.querySelector('#libStrips .strip > span').textContent") != "Fern"      # a batch picked from the dots comes in its own order
    assert await pg.evaluate("[document.querySelector('#libFamilies [aria-pressed=true]').dataset.family, document.querySelector('#libTitle strong').textContent]") == ["Greens", "Greens"]
    await shot("lab-9-color-library")
    await pg.evaluate("T.save()")
    await pg.locator("#libStrips .lsw[title='Fern 4']").click()
    assert await pg.evaluate("S.paint[%d]" % walls[1]) == await pg.evaluate("LIB.byName.get('fern 4')") and (await tags())[1] == "Wall 2: fern 4"
    on = (await pg.evaluate("T.diff(%d)" % walls[1]))[0]; other = (await pg.evaluate("T.diff(%d)" % walls[0]))[0]
    assert on > 30 and other < 1.5, (on, other)
    assert await pg.evaluate("[...document.querySelectorAll('#libStrips .lsw[aria-pressed=true]')].map(b => b.title)") == ["Fern 4"]
    assert await pg.locator("#choiceRoll .color").nth(1).get_attribute("title") == "Fern 4"                        # used colors come first in the quick roll
    await pick("7"); await color("Fern 4")                                                                       # so the next part takes it with one tap
    assert "Ceiling: fern 4" in await tags() and "Fern 4" in await pg.inner_text("#priceLines")
    # tapped in the row, a library color shows its own seven too, and the library closes: just the one strip, the color itself marked on it
    assert await pg.evaluate("[[...document.querySelectorAll('#libStrips .strip > span')].map(e => e.textContent), document.querySelectorAll('#libStrips .lsw').length, [...document.querySelectorAll('#libStrips .lsw[aria-pressed=true]')].map(b => b.title)]") == [["Fern"], 7, ["Fern 4"]]
    assert not await pg.locator("#libFamilies").is_visible() and await pg.inner_text("#libBtn") == "All 1,610"
    # each of the colors that always show has seven shades of its own
    assert await pg.evaluate("COLORS.map(([hex]) => LIB.strips.find(st => st.hexes.includes(nearest(hex, 1)[0])).name)") == ["Chalk", "Milk", "Straw", "Wheat", "Fog", "Pewter", "Mist", "Moss", "Fern", "Breeze", "Denim", "Blueberry", "Persimmon", "Cinnamon", "Daffodil"]
    assert await pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), "sideways overflow"
    await shot("lab-9b-seven-shades")
    # typed: a color by its name, and one wall by its number
    await tab(pg, "ask"); await pg.fill("#sayText", "wall 1 merlot 6 and trim snow 2"); await pg.press("#sayText", "Enter"); await tab(pg, "change")
    assert await pg.evaluate("[S.paint[%d] === LIB.byName.get('merlot 6'), S.paint[8] === LIB.byName.get('snow 2'), S.busy]" % walls[0]) == [True, True, False]
    assert "Done: merlot 6 wall 1, snow 2 trim." in await pg.inner_text("#talk")
    for _ in range(3):
        await undo()
    await pg.click("#libBtn")                                                                                    # from the seven, "All 1,610" opens the library at their batch, their strip first
    assert await pg.evaluate("[document.querySelector('#libFamilies [aria-pressed=true]').dataset.family, document.querySelector('#libStrips .strip > span').textContent, document.querySelectorAll('#libStrips .strip').length]") == ["Greens", "Fern", 15]
    await pg.click("#libBtn"); assert not await pg.locator("#lib").is_visible() and await pg.inner_text("#libBtn") == "All 1,610"      # "Fewer colors" puts all of it away
    assert await tags() == ["Wall 1: navy", "Ceiling: sage", "Trim: black", "Doors: clay"]

    # things: a tap picks one, a tap on another adds it, and each picked thing carries an × on its corner
    await tap(await pg.evaluate("T.center('Furniture 1')"))
    assert await picked() == ["Furniture 1"] and await pg.evaluate("S.staged") is False and await pg.locator("#thingBar").is_visible()
    spot = await pg.evaluate("(() => { const b = document.querySelector('#drops button').getBoundingClientRect(), c = document.getElementById('room').getBoundingClientRect(), r = placed(S.sel[0]), k = c.width / S.pic.w; return [b.left + b.width / 2 - c.left - (r.x + r.w) * k, b.top + b.height / 2 - c.top - r.y * k, b.width]; })()")
    assert abs(spot[0]) < 3 and abs(spot[1]) < 3 and spot[2] >= 34, spot
    assert "Furniture 1 picked" in await pg.inner_text("#pickedName") and await pg.inner_text("#removeBtn") == "Remove"
    await tap(await pg.evaluate("T.center('Picture 1')"))
    assert await picked() == ["Furniture 1", "Picture 1"] and await pg.evaluate("T.drops()") == 2
    assert "2 things picked" in await pg.inner_text("#pickedName") and await pg.inner_text("#removeBtn") == "Remove all 2"
    await shot("lab-4-two-picked")
    await tap(await pg.evaluate("T.center('Furniture 1')"))                                                      # a tap on a picked one lets it go
    assert await picked() == ["Picture 1"]
    await tap(await pg.evaluate("T.center('Furniture 1')"))
    await tap(await pg.evaluate("T.inside(%d)" % walls[1]))                                                      # a stray tap on a wall does not lose what is picked
    assert await picked() == ["Picture 1", "Furniture 1"] and "Tap Clear first" in await pg.inner_text("#toast")
    before = await pg.evaluate("H.length")
    await pg.click("#removeBtn")                                                                                  # both go at once, as one step
    assert await pg.evaluate("[T.thing('Furniture 1').hidden, T.thing('Picture 1').hidden, S.staged, S.sel.length, H.length]") == [True, True, True, 0, before + 1]
    assert await tags() == ["Wall 1: navy", "Ceiling: sage", "Trim: black", "Doors: clay", "Furniture 1 removed", "Picture 1 removed"]
    assert not await pg.locator("#thingBar").is_visible() and await pg.evaluate("T.drops()") == 0
    # with things taken out the picture is the emptied room: a wall picked now is still the same wall
    await pg.evaluate("T.save()")
    await pick(walls[1]); await color("Blush")
    on = (await pg.evaluate("T.diff(%d)" % walls[1]))[0]; other = (await pg.evaluate("T.diff(%d)" % walls[0]))[0]
    assert on > 40 and other < 1.5 and await pg.evaluate("S.staged"), (on, other)
    await undo()
    await undo(); assert await pg.evaluate("[T.thing('Furniture 1').hidden, T.thing('Picture 1').hidden, S.staged]") == [False, False, False]
    await redo(); assert await pg.evaluate("[T.thing('Furniture 1').hidden, T.thing('Picture 1').hidden]") == [True, True]
    await undo()
    # one × takes out just that thing
    await tap(await pg.evaluate("T.center('Furniture 1')")); await tap(await pg.evaluate("T.center('Picture 1')"))
    await pg.locator("#drops button").nth(1).click()
    assert await pg.evaluate("[T.thing('Furniture 1').hidden, T.thing('Picture 1').hidden]") == [False, True] and await picked() == ["Furniture 1"]
    await undo(); assert await picked() == []
    # Select all, and Clear
    await tap(await pg.evaluate("T.center('Furniture 1')")); await pg.click("#allBtn")
    assert len(await picked()) == 3 and not await pg.locator("#allBtn").is_visible() and await pg.inner_text("#removeBtn") == "Remove all 3"
    await pg.click("#clearBtn"); assert await picked() == [] and not await pg.locator("#thingBar").is_visible()
    # dragging one picked thing moves every picked thing, without scrolling the page; Undo puts them all back
    await tap(await pg.evaluate("T.center('Picture 1')")); await tap(await pg.evaluate("T.center('Furniture 1')"))
    top = await pg.evaluate("scrollY")
    await drag(await pg.evaluate("T.center('Furniture 1')"), -96, 32)
    moved = await pg.evaluate("(() => { const f = T.thing('Furniture 1'), p = T.thing('Picture 1'); return [f.moved, p.moved, f.ax0 - f.ax > 100, Math.abs((f.ax0 - f.ax) - (p.ax0 - p.ax)) < 2, placed(f).s > 1.05, S.sel.length, S.staged]; })()")
    assert moved == [True, True, True, True, True, 2, True], moved
    assert abs(await pg.evaluate("scrollY") - top) < 2 and "Furniture 1 moved" in await tags() and "Picture 1 moved" in await tags()
    await undo()
    assert await pg.evaluate("(() => { const f = T.thing('Furniture 1'), p = T.thing('Picture 1'); return [f.moved, p.moved, f.ax === f.ax0, S.staged]; })()") == [False, False, True, False]
    # typed, a removal the page can do itself is instant and free
    spent = await pg.evaluate("S.spent")
    await tab(pg, "ask"); await pg.fill("#sayText", "remove the picture"); await pg.press("#sayText", "Enter"); await tab(pg, "change")
    assert await pg.evaluate("[T.thing('Picture 1').hidden, S.spent, S.busy]") == [True, spent, False] and "Done: picture 1 removed. Undo takes it back." in await pg.inner_text("#talk")
    await undo(); assert await pg.evaluate("T.thing('Picture 1').hidden") is False
    # many of one kind removed read as one change
    assert "2 pictures removed" in await pg.evaluate("(() => { const a = T.thing('Picture 1'), b = T.thing('Blinds 1'), was = b.name; a.hidden = b.hidden = true; b.name = 'Picture'; const out = tags().map(g => g.text); a.hidden = b.hidden = false; b.name = was; return out; })()")

    # one thing in 3D still works, from under More
    await tap(await pg.evaluate("T.center('Furniture 1')"))
    assert await picked() == ["Furniture 1"] and await pg.locator("#moreBtn").is_visible() and not await pg.locator("#copyBtn").is_visible()
    await pg.click("#moreBtn"); assert await pg.inner_text("#make3d") == "See it in 3D"
    await pg.click("#make3d")
    await pg.wait_for_selector("#viewerCard:not([hidden])", timeout=60000)
    try:
        await pg.wait_for_function("document.querySelector('model-viewer').loaded", timeout=20000)
        await pg.wait_for_timeout(700); await pg.click("#useAngle")
        await pg.wait_for_function("T.thing('Furniture 1').sprite !== T.thing('Furniture 1').cutout", timeout=10000)
        assert "Furniture 1 turned" in await tags()
        await undo(); assert "Furniture 1 turned" not in await tags()
        three = "shown"
    except Exception:
        three = "not drawn here (this browser has no 3D graphics)"
    await pg.click("#closeViewer")
    await pg.evaluate("S.sel = []; renderAll()")

    # Ask: floors and colors happen at once; anything else waits with the other changes. Return sends nothing: Make it real is the only send button.
    before = await pg.evaluate("H.length"); sent = []
    pg.on("request", lambda r: sent.append(r.url.split("/api/")[1]) if "/api/" in r.url and r.method == "POST" else None)
    await tab(pg, "ask")
    assert await pg.locator("#finishBtn").is_visible() and await pg.locator("#sayIdeas .chip").count() == 4 and await pg.get_attribute("#sayText", "placeholder") == "Type a change, then tap Make it real"
    await pg.locator("#sayIdeas .chip").first.click(); assert await pg.input_value("#sayText") == "Add a plant by the window"      # an example goes into the box, to send or change
    await pg.fill("#sayText", "walnut floor, forest green doors and add a plant by the window"); await pg.press("#sayText", "Enter")
    assert await pg.evaluate("[S.floorKey, S.paint[9], S.asked.join('|'), S.busy, S.pic.baked, H.length]") == ["walnut", "#4E6B50", "add a plant by the window", False, False, before + 1]
    assert not await pg.locator("#realSheet").is_visible() and sent == [] and await pg.input_value("#sayText") == ""
    assert (await pg.evaluate("T.talk()"))[-2:] == ["me: walnut floor, forest green doors and add a plant by the window", "it: Done: walnut hardwood, forest doors. Added to your changes. Tap Make it real when you are ready."]
    assert (await tags())[-1] == "“add a plant by the window”" and await pg.inner_text("#finishBtn .count") == "6" and await pg.inner_text("#askNow") == "6 waiting"
    await shot("lab-5-ask")
    # words still in the box go with it: Make it real reads them first, then sends every waiting change in one go
    await pg.fill("#sayText", "a rug under the dresser")
    await pg.click("#finishBtn")
    assert await pg.evaluate("S.asked.join('|')") == "add a plant by the window|a rug under the dresser" and await pg.input_value("#sayText") == ""
    assert await pg.locator("#finishBtn").is_disabled() and await pg.locator("#undoBtn").is_disabled()             # while the AI works
    await pg.wait_for_selector("#realSheet:not([hidden])")                                                      # the wait, naming what was asked
    going = await pg.inner_text("#realList")
    assert "“add a plant by the window”" in going and "“a rug under the dresser”" in going and "Walnut hardwood" in going and "Making it real" in await pg.inner_text("#realSheet")
    await pg.wait_for_function("S.pic.baked && !S.busy", timeout=90000)
    assert sent == ["lab/finish", "segment"], sent                                                               # one redraw, one reading of it
    said = await pg.evaluate("T.talk()"); await tab(pg, "change")
    assert said[-3:] == ["me: a rug under the dresser", "it: Added to your changes. Tap Make it real when you are ready.", "it made: Made real: AI picture 1, in Versions."], said      # what was asked stays listed, with the picture it made
    assert await tags() == [] and await pg.evaluate("[S.looks.length, S.view, S.pic.emptying, H.length, R.length]") == [1, "room", "idle", before + 2, 0]
    assert await pg.evaluate("T.versions()") == ["Your photo", "AI picture 1 *"] and "AI picture" not in await pg.inner_text(".photo")
    await pg.wait_for_function("V.every(v => v.seg)", timeout=10000); await pg.evaluate("window.FIRSTAI = T.outlines(S.pic)")
    assert "walnut" == await pg.evaluate("S.spec.floor") and await pg.evaluate("Object.keys(S.spec.colors)") == ["Wall 1", "Ceiling", "Trim", "Doors"]
    assert await pg.locator("#finishBtn").is_disabled() and not await pg.locator("#finishBtn").is_visible() and "Make it real" == await pg.evaluate("document.getElementById('finishBtn').textContent")
    assert "This is your room now" in await pg.inner_text("#toast")
    logged = await pg.evaluate("document.getElementById('logList').textContent")
    assert "Made it real" in logged and "Read the new picture" in logged
    assert await pg.evaluate("S.pic.things.map(t => t.label)") == ["Blinds 1", "Furniture 1", "Picture 1"]         # the new picture was read like a photo
    await pg.wait_for_function("scrollY === 0", timeout=5000)                                                    # it glides back up to the picture
    assert await pg.evaluate("document.getElementById('room').getBoundingClientRect().top") == 0                 # pinned to the top of the screen
    await shot("lab-5-said-it")
    # Undo steps back to the picture before, with the changes still waiting; Redo goes forward again without another render
    spent = await pg.evaluate("S.spent")
    await undo()
    assert await pg.evaluate("[S.pic.baked, S.floorKey, S.asked.length]") == [False, "walnut", 2]
    assert await tags() == ["Walnut hardwood", "Wall 1: navy", "Ceiling: sage", "Trim: black", "Doors: forest", "“add a plant by the window”", "“a rug under the dresser”"]
    assert await pg.locator("#finishBtn").is_visible() and await pg.inner_text("#finishBtn .count") == "7" and await pg.get_attribute("#finishBtn .count", "aria-label") == "7 changes"
    await redo()
    assert await pg.evaluate("[S.pic.baked, S.spent, S.busy]") == [True, spent, False] and await tags() == []
    await undo()
    # Make it real: a screen of its own while it works, with the picture, a bar, and what is being done, said plainly
    # (what the screen shows as each stage starts is noted by the page itself: the stand-in AI answers within a second, too fast to look in time from here)
    await pg.evaluate("(() => { const real = realing; window.__real = []; realing = (s) => { real(s); window.__real.push([s, document.getElementById('realA').className, document.getElementById('realB').className, document.getElementById('realPhoto').src.startsWith('data:image/jpeg'), parseFloat(document.getElementById('realBar').style.width)]); }; })()")
    await pg.click("#finishBtn"); await pg.wait_for_selector("#realSheet:not([hidden])")
    real = await pg.inner_text("#realSheet")
    assert "Making it real" in real and "Usually a minute or two" in real and "Redrawing your room as one real photo" in real and "quick previews laid over your photo" in real
    assert "Reading the new photo" in real and "Going into this photo: " in real and "It is an AI picture" in real and "Undo takes you back" in real
    first = await pg.evaluate("window.__real[0]")
    assert first[:4] == ["a", "doing", "", True] and first[4] < 62, first
    await shot("lab-5b-making-it-real")
    await pg.wait_for_function("document.getElementById('realB').className === 'doing' && document.getElementById('realA').className === 'done' && parseFloat(document.getElementById('realBar').style.width) >= 64", timeout=60000)      # the redraw is done, the new photo is being read
    await pg.wait_for_function("S.pic.baked && !S.busy", timeout=90000)
    assert not await pg.locator("#realSheet").is_visible() and await pg.evaluate("document.documentElement.classList.contains('asking')") is False
    assert await pg.evaluate("S.looks.length") == 2 and "add a plant by the window" in await pg.evaluate("S.looks[1].label") and await pg.locator("#redoBtn").is_disabled()
    assert await pg.evaluate("T.versions()") == ["Your photo", "AI picture 1", "AI picture 2 *"] and "Made real: AI picture 2, in Versions." in (await pg.evaluate("T.talk()"))[-1]
    # the AI's picture can be changed like a photo: a new color on top of it, and a thing taken out once it is ready
    await pg.evaluate("T.save()")
    await tap(await pg.evaluate("T.inside(7)")); await color("Butter")
    assert await tags() == ["Ceiling: butter"] and (await pg.evaluate("T.diff(7)"))[0] > 15
    await tap(await pg.evaluate("T.center('Picture 1')"))
    await pg.locator("#drops button").first.click()
    assert await pg.evaluate("S.pic.emptying") == "running" and "as soon as the room is ready" in await pg.inner_text("#toast")
    await pg.wait_for_function("T.thing('Picture 1').hidden", timeout=90000)
    assert await tags() == ["Ceiling: butter", "Picture 1 removed"]
    await undo(); assert await tags() == ["Ceiling: butter"]
    await tab(pg, "ask"); await pg.fill("#sayText", "trim pine 6"); await pg.press("#sayText", "Enter"); await tab(pg, "change")
    assert await tags() == ["Ceiling: butter", "Trim: pine 6"]

    # See my photo: left of the line is the customer's own photo; the same button goes back. The picture can be shared.
    await pg.click("#seeBtn")
    assert await pg.evaluate("[S.view, document.getElementById('seeBtn').textContent, document.getElementById('seeBtn').getAttribute('aria-pressed')]") == ["compare", "Back to my room", "true"]
    assert await pg.inner_text("#statChip") == "Your photo" and await pg.inner_text("#statChip2") == "Now"            # only while this is on: which side of the line is which
    box = await pg.locator("#room").bounding_box()
    await touch("touchStart", box["x"] + box["width"] * 0.5, box["y"] + box["height"] * 0.5)
    await touch("touchMove", box["x"] + box["width"] * 0.25, box["y"] + box["height"] * 0.5); await touch("touchEnd")
    assert 0.2 < await pg.evaluate("S.split") < 0.3 and await pg.evaluate("T.fromPhoto(0.15)") < 4
    await shot("lab-6-before-after")
    async with pg.expect_download() as got:
        await pg.click("#shareBtn")
    assert (await got.value).suggested_filename == "room-look.jpg"
    await pg.click("#seeBtn"); assert await pg.evaluate("[S.view, document.getElementById('seeBtn').textContent]") == ["room", "See my photo"] and not await pg.locator("#statChip").is_visible() and not await pg.locator("#statChip2").is_visible()

    # Versions: their photo and every picture made real. A tap makes that picture the room again, as it was when it was new; Undo goes back.
    await tab(pg, "versions")
    assert await pg.evaluate("T.versions()") == ["Your photo", "AI picture 1", "AI picture 2"] and await pg.inner_text("#versNow") == "3 pictures"      # none is marked: the room has changes on top of AI picture 2
    assert "add a plant by the window" in await pg.locator("#versionList .ver small").nth(1).inner_text() and await pg.locator("#versionList .ver small").first.inner_text() == "As it was taken"
    await shot("lab-6b-versions")
    here = await pg.evaluate("[S.pic.id, H.length]")
    await pg.locator("#versionList .ver").first.click()                                                          # their photo
    await pg.wait_for_function("!S.busy && S.pic.id === V[0].id", timeout=20000)
    assert await pg.evaluate("[S.pic.baked, S.pic.id === V[0].id, T.tags(), H.length, S.spec.floor, S.staged]") == [False, True, [], here[1] + 1, "", False] and await pg.evaluate("T.fromPhoto()") < 0.5
    assert await pg.evaluate("T.versions()") == ["Your photo *", "AI picture 1", "AI picture 2"] and "Your photo is your room again. Undo takes you back" in await pg.inner_text("#toast")
    assert await pg.evaluate("S.pic.things.map(t => [t.label, t.hidden, t.moved])") == [["Blinds 1", False, False], ["Furniture 1", False, False], ["Picture 1", False, False]]
    await tab(pg, "change"); await color("Sage"); assert await tags() == ["Sage walls"]; await undo()               # it can be worked on like any picture
    await undo()
    assert await pg.evaluate("[S.pic.id, H.length]") == here and await tags() == ["Ceiling: butter", "Trim: pine 6"]      # Undo: back on AI picture 2, with its changes still waiting
    # only four pictures are held whole; an older one is read again from its photo and outlines, and comes back exactly as it was
    await pg.evaluate("(() => { window.PHOTO = T.outlines(alive(V[0].id)); H.length = 0; R.length = 0; renderAll(); })()")
    assert await pg.evaluate("[!!alive(V[0].id), !!alive(V[1].id), V.every(v => v.seg && v.seg.mask.startsWith('blob:'))]") == [False, False, True]
    sent.clear(); await tab(pg, "versions"); await pg.locator("#versionList .ver").nth(1).click()
    await pg.wait_for_function("!S.busy && S.pic.id === V[1].id", timeout=20000)
    assert await pg.evaluate("T.sameOutlines(S.pic, FIRSTAI)") == [True, True, True, True, True] and await pg.evaluate("[S.pic.baked, T.tags(), H.length, S.spec.floor, Object.keys(S.spec.colors)]") == [True, [], 1, "walnut", ["Wall 1", "Ceiling", "Trim", "Doors"]]
    assert await pg.evaluate("T.versions()") == ["Your photo", "AI picture 1 *", "AI picture 2"] and "AI picture 1 is your room again" in await pg.inner_text("#toast")
    await pg.locator("#versionList .ver").first.click()
    await pg.wait_for_function("!S.busy && S.pic.id === V[0].id", timeout=20000)
    assert await pg.evaluate("T.sameOutlines(S.pic, PHOTO)") == [True, True, True, True, True] and await pg.evaluate("T.fromPhoto()") < 0.5
    assert await pg.evaluate("[S.pic.emptying, S.pic.emptied, V.length]") == ["ready", True, 3] and sent == [], sent      # the photo's emptied room, paid for once, is put back: nothing is asked of the AI again
    await tap(await pg.evaluate("T.center('Picture 1')")); await pg.locator("#drops button").first.click()        # so a thing comes out of it at once
    assert await tags() == ["Picture 1 removed"] and sent == []
    for _ in range(3):
        await undo()
    assert await pg.evaluate("[S.pic.id, H.length]") == [here[0], 0] and await tags() == ["Ceiling: butter", "Trim: pine 6"]
    # a picture the AI made that could not be read back is kept too, to look at
    await pg.evaluate("(() => { S.looks.push({ img: S.looks[0].img, label: 'kept to look at', seconds: 1 }); renderAll(); })()")
    assert await pg.evaluate("T.versions()") == ["Your photo", "AI picture 1", "AI picture 2", "AI picture 3"]
    await tab(pg, "versions"); await pg.locator("#versionList .ver").nth(3).click()
    assert await pg.evaluate("[S.view, T.versions()[3], document.getElementById('seeBtn').textContent]") == ["look", "AI picture 3 *", "Back to my room"] and "could not be opened for more changes" in await pg.inner_text("#toast")
    await pg.click("#seeBtn"); assert await pg.evaluate("[S.view, S.pic.id]") == ["room", here[0]]; await tab(pg, "change")
    # the owner's tools are at the foot of Versions, closed
    assert await pg.evaluate("[document.querySelector('#versionsCard details.owner') !== null, document.querySelector('details.owner').open, document.querySelector('details.owner').textContent.includes('Private preview · V57')]") == [True, False, True]

    # the price comes at the end: See my price, then the questions a photo cannot answer, one at a time on a screen of their own
    await pg.wait_for_function("S.scan && typeof S.scan === 'object'", timeout=30000)
    assert not await pg.locator("#priceCard").is_visible() and await pg.locator("#priceBtn").is_enabled()
    await pg.click("#priceBtn")
    assert await pg.evaluate("S.step") == "ask" and await pg.locator("#askCard").is_visible()
    asked = lambda: pg.evaluate("['askCount', 'askKind', 'askTitle', 'askGo'].map(id => document.getElementById(id).textContent).concat(document.getElementById('askGo').disabled)")
    assert await asked() == ["1 of 4", "Painting", "Who buys the paint?", "Next", True]                           # paint and a floor: four questions, the painting one first
    assert await pg.evaluate("[...document.querySelectorAll('#askList .opt span')].map(e => e.firstChild.textContent)") == ["The contractor", "I will"]      # both trades: one general contractor does it all
    assert await pg.evaluate("(() => { const r = document.getElementById('askCard').getBoundingClientRect(); return [r.left, r.top, r.width >= innerWidth, r.height >= innerHeight, getComputedStyle(document.documentElement).overflowY]; })()") == [0, 0, True, True, "hidden"]
    assert await pg.evaluate("[...document.querySelectorAll('#askList .opt')].map(b => [b.dataset.value, b.offsetHeight >= 64, b.offsetWidth > innerWidth - 60])") == [["pro", True, True], ["me", True, True]]
    assert await pg.evaluate("getComputedStyle(document.getElementById('askPrev')).visibility") == "hidden"     # nothing to go back to yet

    async def ans(q, v):
        await pg.wait_for_selector("#askList[data-q=%s]" % q); await pg.locator("#askList [data-value='%s']" % v).click()
    await ans("supply", "pro")                                                                                   # a tap keeps the answer and moves on by itself
    await pg.wait_for_function("document.getElementById('askCount').textContent === '2 of 4'")
    assert await asked() == ["2 of 4", "Flooring", "Is there an old floor to take out?", "Next", True]
    await pg.wait_for_timeout(300); await shot("lab-10b-questions")
    await pg.click("#askPrev")                                                                                   # back a question: its answer is still marked, and Next goes on
    assert await asked() == ["1 of 4", "Painting", "Who buys the paint?", "Next", False]
    assert await pg.evaluate("[...document.querySelectorAll('#askList [aria-checked=true]')].map(b => b.dataset.value)") == ["pro"]
    await pg.click("#askGo")
    await ans("old", "none"); await ans("stairs", "0")
    await pg.wait_for_function("document.getElementById('askCount').textContent === '4 of 4'")
    assert await asked() == ["4 of 4", "Painting and flooring", "Who moves the furniture?", "Show my price", True]
    await ans("move", "me")                                                                                      # the last answer leads straight to the price
    await pg.wait_for_function("S.step === 'price'")
    assert await pg.locator("#priceCard").is_visible() and not await pg.locator("#askCard").is_visible() and not await pg.locator("#tagList").is_visible()
    assert await pg.evaluate("document.documentElement.classList.contains('asking')") is False
    assert await pg.get_attribute("#againBtn", "aria-label") == "Back to the room"
    assert not await pg.locator("#tabBar").is_visible() and not await pg.locator("#actionBar").is_visible() and not await pg.locator("#versionsCard").is_visible()
    price = await pg.inner_text("#priceCard")
    assert "Paint the walls, ceiling, trim and doors" in price and "New floor" in price and "Walnut hardwood, about 168 sq ft" in price and "Sized from your photo: about 14 × 12 ft" in price
    assert "Total" in price and price.count("$") == 6 and "Taking out" not in price and "Stairs" not in price
    base = await pg.evaluate("(() => { const p = priced(); return [p.total, p.paint.est.range, p.floor.range]; })()")
    assert base[0] == [base[1][0] + base[2][0], base[1][1] + base[2][1]] and base[2] == [1345, 2520]               # 168 sq ft of hardwood at $8 to $15
    # the picture cannot be changed from here, and Undo is off
    target = await pg.evaluate("S.target")
    await tap(await pg.evaluate("T.center('Furniture 1')")); await tap(await pg.evaluate("T.inside(9)"))
    assert await pg.evaluate("[S.sel.length, S.target]") == [0, target] and await pg.locator("#undoBtn").is_disabled()
    assert await pg.evaluate("[...document.querySelectorAll('#tagList button')].every(b => b.disabled)")
    # the answers move the price: the customer buys the paint, the old carpet comes out, a flight of stairs is added and the crew moves the furniture
    await pg.click("#askAgain")
    assert await asked() == ["1 of 4", "Painting", "Who buys the paint?", "Next", False]                          # from the first question, each answer still marked
    await ans("supply", "me"); await ans("old", "carpet"); await ans("stairs", "1"); await ans("move", "pro")
    await pg.wait_for_function("S.step === 'price'")
    price = await pg.inner_text("#priceCard")
    assert "Taking out the old carpet" in price and "about 168 sq ft, hauled away" in price and "about 13 steps in the same hardwood" in price and price.count("$") == 10
    assert "you buy the paint" in price and "the crew moves the furniture" in price and "Moving the furniture" not in price
    more = await pg.evaluate("(() => { const p = priced(); return [p.total, p.paint.est.range, p.paint.scope.move, p.paint.scope.supply, p.extras.map(x => x.range)]; })()")
    assert more[2] is True and more[3] is True and more[4] == [[120, 270], [1300, 3250]], more                    # 168 sq ft at $0.70 to $1.60; 13 steps at $100 to $250
    assert more[0][0] == more[1][0] + base[2][0] + 1420 and more[0][1] == more[1][1] + base[2][1] + 3520
    await pg.evaluate("scrollTo(0, 0)"); await pg.wait_for_timeout(250); await shot("lab-11-price")
    # Back to the room returns to the tools; with every answer given, See my price then goes straight to the price
    await pg.click("#priceBack")
    assert await pg.evaluate("S.step") == "design" and await pg.locator("#changeCard").is_visible() and await pg.locator("#actionBar").is_visible() and not await pg.locator("#priceCard").is_visible()
    await pg.click("#priceBtn")
    assert await pg.evaluate("S.step") == "price" and await pg.locator("#priceCard").is_visible()
    await pg.click("#againBtn")                                                                                   # Back, on the photo, does the same from the price
    assert await pg.evaluate("S.step") == "design" and await pg.locator("#stage").is_visible()
    await pg.click("#againBtn")                                                                                   # from the room it would leave for a new photo: it asks for a second tap, as the room is not kept
    assert "Tap the arrow again to start over" in await pg.inner_text("#toast") and await pg.locator("#stage").is_visible() and await pg.evaluate("S.pic.id") == here[0]
    await pg.click("#priceBtn"); assert await pg.evaluate("S.step") == "price"
    # paint and a floor together go to general contractors: one company for the whole job, from the owner's own list or Google's
    assert await pg.inner_text("#proBtn") == "Get this confirmed by a local general contractor" and "general contractors" in await pg.inner_text("#proNote")
    paint_price = await pg.evaluate("priced().paint.est.price.total")
    # the zip code is asked for in a pop-up at the top of the screen (V47): a phone's keyboard comes up under it, so the box
    # to type in and its button stay in sight. It is ready to type in, with a number pad.
    await pg.click("#proBtn"); await pg.wait_for_timeout(450)                                                    # (it drops in)
    zbox, zin, zgo = [await pg.locator(q).bounding_box() for q in ("#zipBox", "#zip", "#zipGo")]
    assert await pg.locator("#zipPop").is_visible() and not await pg.locator("#proCard").is_visible() and await pg.evaluate("document.activeElement.id") == "zip"
    assert zbox["y"] <= 24 and zbox["x"] >= 8 and zbox["x"] + zbox["width"] <= 390 - 8 and zgo["y"] + zgo["height"] <= 844 * 0.45 and zbox["y"] + zbox["height"] <= 844 * 0.45 and zin["height"] >= 52 and zgo["height"] >= 54, (zbox, zin, zgo)
    assert await pg.inner_text("#zipTitle") == "What is your zip code?" and await pg.inner_text("#zipGo") == "Find general contractors" and "general contractors who work near you" in await pg.inner_text("#zipWhy")
    assert await pg.get_attribute("#zip", "inputmode") == "numeric" and await pg.evaluate("parseFloat(getComputedStyle(document.getElementById('zip')).fontSize)") >= 16      # no zooming in on an iPhone
    assert await pg.evaluate("document.documentElement.classList.contains('popping')") and await pg.evaluate("getComputedStyle(document.getElementById('zipPop')).backgroundColor") == "rgba(21, 20, 17, 0.5)"
    await pg.fill("#zip", "0899"); await pg.click("#zipGo")
    assert await pg.inner_text("#zipMsg") == "Enter a 5-digit zip code." and await pg.locator("#zipPop").is_visible() and await pg.evaluate("M.zip") == ""
    await pg.keyboard.press("Escape"); assert not await pg.locator("#zipPop").is_visible() and not await pg.evaluate("document.documentElement.classList.contains('popping')")
    await pg.click("#proBtn"); assert await pg.input_value("#zip") == "0899" and await pg.locator("#zipMsg").is_hidden()      # what was typed is kept; the note about it is not
    await pg.mouse.click(195, 780); assert not await pg.locator("#zipPop").is_visible()                                       # a tap on the dimmed page puts it away
    await pg.click("#proBtn"); await pg.wait_for_timeout(450)
    if SHOTS:
        await shot("lab-11a-zip")
    at = await pg.evaluate("scrollY")
    await pg.fill("#zip", "08997"); await pg.click("#zipGo"); await pg.wait_for_selector("#pickStep:not([hidden])"); await pg.wait_for_timeout(450)
    # the list of pros is a pop-up too (V50), in the place the zip code's was: it follows the zip code where it stood, and
    # nothing on the page scrolls. It is as tall as the screen allows, with the page dimmed around it.
    pbox = await pg.locator("#proBox").bounding_box()
    assert not await pg.locator("#zipPop").is_visible() and await pg.locator("#proPop").is_visible() and await pg.evaluate("document.documentElement.classList.contains('popping')") and await pg.evaluate("scrollY") == at
    assert pbox["y"] <= 24 and pbox["x"] >= 8 and pbox["x"] + pbox["width"] <= 390 - 8 and pbox["y"] + pbox["height"] <= 844 - 8, pbox
    assert await pg.evaluate("getComputedStyle(document.getElementById('proPop')).backgroundColor") == "rgba(21, 20, 17, 0.5)" and await pg.evaluate("document.getElementById('proPop').closest('#pane, #tools, main')") is None
    assert await pg.inner_text("#proTitle") == "General contractors near you" and await pg.inner_text("#zipChange") == "Zip 08997 · Change" and await pg.inner_text("#zipGo") == "Find general contractors"
    assert await pg.evaluate("document.getElementById('zipForm').closest('#proPop')") is None                                  # the box to type in is not part of the list
    await pg.click("#zipChange"); await pg.wait_for_timeout(450)                                                              # another zip code: its pop-up takes the list's place, with the last one ready to type over
    assert await pg.locator("#zipPop").is_visible() and not await pg.locator("#proPop").is_visible() and await pg.input_value("#zip") == "08997" and await pg.evaluate("[document.activeElement.id, document.getElementById('zip').selectionStart, document.getElementById('zip').selectionEnd]") == ["zip", 0, 5]
    await pg.click("#zipClose"); assert not await pg.locator("#zipPop").is_visible() and await pg.locator("#proPop").is_visible() and await pg.locator("#pickStep").is_visible()      # put away without a new one: back at the list
    assert await pg.inner_text("#googleTitle") == "Top rated on Google near 08997" and "Google Maps" in await pg.inner_text("#googleBox")
    assert await pg.evaluate("[...document.querySelectorAll('#googleList .pickrow strong')].map(e => e.textContent)") == ["Not A Painter Builders", "Princeton Build Group", "Mercer Home Remodeling"]      # no painters, no flooring stores
    assert "These general contractors have not joined HueQuote" in await pg.inner_text("#googleNote")
    await pg.locator("#googleList .pickrow").first.click()
    if SHOTS:
        await pg.wait_for_timeout(300); await shot("lab-11b-contractors")
    # "Where should a reply go?" is a pop-up (V40), not something to scroll down to. With one picked, the way on is in sight at
    # the foot of the list's pop-up, wherever the list is scrolled; it opens the next pop-up, which rises from the bottom of a phone.
    assert not await pg.locator("#contactPop").is_visible() and not await pg.locator("#contactForm").is_visible() and await pg.inner_text("#pickNext") == "Continue with 1 general contractor"
    for top in (0, 99999):                                                                                       # at the top of the list, and at its very end
        await pg.evaluate("document.getElementById('proBox').scrollTop = %d" % top); await pg.wait_for_timeout(150)
        go, pbox = await pg.locator("#pickNext").bounding_box(), await pg.locator("#proBox").bounding_box()
        assert go["y"] >= pbox["y"] and go["y"] + go["height"] <= pbox["y"] + pbox["height"] + 1 and pbox["y"] + pbox["height"] <= 844 and go["height"] >= 54, (top, go, pbox)
    assert await pg.evaluate("document.getElementById('contactForm').closest('#proPop')") is None                 # it is not part of the list
    # the list put away keeps what was picked: by its ×, by a tap on the dimmed page, by Escape. The button under the price brings it back.
    for away in ("x", "page", "esc"):
        if away == "x": await pg.click("#proClose")
        elif away == "page": await pg.mouse.click(4, 420)
        else: await pg.keyboard.press("Escape")
        assert not await pg.locator("#proPop").is_visible() and not await pg.evaluate("document.documentElement.classList.contains('popping')") and await pg.evaluate("[S.step, M.picked.length]") == ["price", 1], away
        await pg.click("#proBtn"); await pg.wait_for_timeout(350)
        assert await pg.locator("#proPop").is_visible() and not await pg.locator("#zipPop").is_visible() and await pg.inner_text("#pickNext") == "Continue with 1 general contractor" and await pg.evaluate("document.querySelectorAll('#googleList .pickrow[aria-pressed=true]').length") == 1, away
    await pg.click("#pickNext"); await pg.wait_for_timeout(450)                                                   # (it slides up, and the list gives way to it)
    box = await pg.locator("#contactBox").bounding_box()
    assert await pg.locator("#contactPop").is_visible() and not await pg.locator("#proPop").is_visible() and await pg.inner_text("#contactTitle") == "Where should a reply go?" and await pg.evaluate("document.documentElement.classList.contains('popping')")
    assert box["x"] == 0 and abs(box["width"] - 390) < 1 and abs(box["y"] + box["height"] - 844) < 1.5 and box["y"] >= 844 * 0.08 - 1, box      # a sheet from the bottom, the page dimmed above it
    assert await pg.evaluate("getComputedStyle(document.getElementById('contactPop')).backgroundColor") == "rgba(21, 20, 17, 0.5)"
    assert await pg.inner_text("#proPrivacy") == "Only the general contractors you pick will see your project. Nobody calls you until you say so."
    assert await pg.inner_text("#contactSend") == "Send to 1 general contractor" and "agreement for the job is between you and the general contractor" in await pg.inner_text("#proFine")
    assert "comes from Google’s list and has not joined HueQuote" in await pg.inner_text("#cGoogleNote")
    await pg.fill("#cFirst", "Dana")
    await pg.click("#contactClose")                                                                              # put away: back at the list, and what was typed is kept
    assert not await pg.locator("#contactPop").is_visible() and await pg.locator("#proPop").is_visible() and await pg.evaluate("document.documentElement.classList.contains('popping')") and await pg.locator("#pickNext").is_visible()
    await pg.click("#pickNext"); assert await pg.input_value("#cFirst") == "Dana"
    if SHOTS:
        await pg.wait_for_timeout(450); await shot("lab-11c-reply-pop-up")
    await pg.fill("#cTown", "Labtown"); await pg.fill("#cPhone", "6095550142"); await pg.check("#cAgree")
    assert await pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), "sideways overflow"
    assert "¢" not in await pg.inner_text("#main")
    await pg.click("#contactSend")
    await pg.wait_for_function("location.pathname.endsWith('status.html')", timeout=60000); await pg.wait_for_selector("#open:not([hidden])")
    assert await pg.inner_text("#title") == "Your request is in" and await pg.inner_text("#stepText") == "Your contractors"
    assert await pg.inner_text("#onlyNote") == "Only the general contractors you picked can see your project. Nobody calls you until you say so."
    assert "$3,770 to $7,480" in (await pg.inner_text("#estimate")).replace("\u00a0", " ")
    # the contractor's job file: the picture, labelled as an AI picture, the estimate line by line, each color with its place
    link = await pg.evaluate("""async (pw) => { const d = await (await fetch('/api/match/admin/outreach', { headers: { Authorization: 'Bearer ' + pw } })).json(); return d.outreach.find(o => o.job.town === 'Labtown' && o.trade === 'general').token; }""", OWNER)
    job = await ctx.new_page(); job.on("pageerror", lambda e: errors.append(str(e)))
    await job.goto(BASE + "job.html#" + link); await job.wait_for_selector("#job:not([hidden])")
    text = await job.inner_text("main")
    assert "Paint and flooring job in Labtown" in text and "the look they want (AI picture, not a photo)" in text and "The customer also wants" in text and "What they want painted" in text
    assert "What is in the estimate" in text and "New floor" in text and "Walnut hardwood, about 168 sq ft installed" in text and "$1,345 – $2,520" in text
    assert "Navy" in text and "Butter" in text and "Forest" in text and "An AI guess from the customer’s photos" in text
    assert "Taking out the old carpet" in text and "about 168 sq ft, hauled away" in text and "$120 – $270" in text and "about 13 steps in the same hardwood" in text
    assert await job.evaluate("[...document.querySelectorAll('#lines .line')].length") == 4
    # one price to say yes to: the painting estimate plus the middle of each other line
    want = "$" + format(int(paint_price) + 1935 + 195 + 2275, ",")
    assert await job.inner_text("#estimate") == want and want in await job.inner_text("#aAccept") and "$3,770 to $7,480" in await job.inner_text("#estimateNote")
    assert await job.evaluate("[...document.querySelectorAll('#scope .line')].map(e => e.children[0].textContent + ' ' + e.children[1].textContent).filter(t => /furniture|supplied/.test(t))") == ["Moving furniture Contractor", "Paint supplied by Customer"]
    # a color from our library arrives with its name and the numbers a paint counter can use
    pine = await job.evaluate("[...document.querySelectorAll('#colors > span')].map(e => e.innerText).find(t => t.includes('Pine 6'))")
    assert pine.startswith("Trim: Pine 6") and " · RGB " in pine and " · LRV " in pine and "#" in pine, pine
    assert "not a paint brand’s" in text
    await job.wait_for_function("[...document.querySelectorAll('#photos img')].length === 2 && [...document.querySelectorAll('#photos img')].every(i => i.complete && i.naturalWidth > 100)", timeout=20000)
    for page in (pg, job):
        assert await page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), "sideways overflow"
    assert not errors, errors
    await ctx.close()
    return three


WIDE = """(() => { const r = (q) => { const b = document.querySelector(q).getBoundingClientRect(); return { x: b.left, y: b.top, w: b.width, h: b.height, r: b.right, b: b.bottom }; };
  const colors = [...document.querySelectorAll('#choiceWrap .color')].map((c) => c.getBoundingClientRect()), floors = [...document.querySelectorAll('#floorRoll .floor')].map((c) => c.getBoundingClientRect());
  return { narrow: narrow.matches, scroll: document.documentElement.scrollHeight - innerHeight, room: r('#room'), photo: r('.photo'), tools: r('#tools'), pane: r('#pane'), dock: r('#dock'), film: r('#film'),
    paint: r('#paintSect'), floor: r('#floorSect'), say: r('#sayText'), price: r('#priceBtn'), real: r('#finishBtn'), strip: document.querySelectorAll('#versionStrip .ver').length, list: document.querySelectorAll('#versionList .ver').length,
    colors: colors.length, colorRows: new Set(colors.map((c) => Math.round(c.top))).size, colorsIn: colors.every((c) => c.left >= r('#paintSect').x - 1 && c.right <= r('#paintSect').r + 1 && c.width >= 44),
    floors: floors.length, floorRows: new Set(floors.map((c) => Math.round(c.top))).size, floorsIn: floors.every((c) => c.left >= r('#floorSect').x - 1 && c.right <= r('#floorSect').r + 1 && c.width >= 72),
    tabs: document.getElementById('tabBar').getBoundingClientRect().height > 0, ar: S.pic.w / S.pic.h }; })()"""


async def wide(pg):
    """Room to spare (V38). A computer: the photo fills the left as large as it can go whole, the tools are one panel on the
    right with Ask and the two main buttons at its foot, the pictures of the visit are a strip under the photo, every main
    color and every floor shows at once, and the page itself does not scroll. A bigger screen puts Paint beside Floor.
    Held upright (a tablet) it is the phone's order again, with a bigger photo and Paint beside Floor."""
    m = await pg.evaluate(WIDE); room, tools, pane, dock, film = m["room"], m["tools"], m["pane"], m["dock"], m["film"]
    assert not m["narrow"] and not m["tabs"] and m["scroll"] <= 0, m
    assert room["x"] >= 20 and room["y"] >= 52 and abs(room["w"] / room["h"] - m["ar"]) < 0.01 and room["b"] <= film["y"] + 1 and film["b"] <= 900 - 15, (room, film)
    assert m["photo"]["h"] >= 900 * 0.7 and m["photo"]["r"] <= tools["x"] and min(m["photo"]["w"] - room["w"], m["photo"]["h"] - room["h"]) < 2, m["photo"]      # as large as fits: it touches the box on one side at least
    assert abs(tools["r"] - (1280 - 16)) < 1.5 and abs(tools["y"] - 52) < 1.5 and abs(tools["b"] - (900 - 16)) < 1.5 and 400 <= tools["w"] <= 780, tools
    assert abs(pane["y"] - tools["y"]) < 1.5 and pane["b"] <= dock["y"] + 1 and abs(dock["b"] - tools["b"]) < 1.5, (pane, dock)
    assert all(dock["y"] <= m[k]["y"] and m[k]["b"] <= dock["b"] for k in ("say", "price", "real")) and m["say"]["y"] < m["real"]["y"], m      # Ask, then Make it real and See my price
    assert [m["strip"], m["list"]] == [1, 0] and await pg.locator("#filmHint").is_visible() and not await pg.locator("#versNow").is_visible()
    assert m["colors"] >= 18 and m["colorRows"] >= 2 and m["colorsIn"] and m["floors"] >= 5 and m["floorRows"] >= 2 and m["floorsIn"], m           # grids: every one in sight, none cut off at the side
    await pg.set_viewport_size({"width": 1920, "height": 1000}); await pg.wait_for_timeout(250)
    big = await pg.evaluate(WIDE)
    assert not big["narrow"] and big["scroll"] <= 0 and big["room"]["w"] >= 1000 and abs(big["room"]["w"] / big["room"]["h"] - big["ar"]) < 0.01 and big["tools"]["w"] >= 660, big
    assert abs(big["paint"]["y"] - big["floor"]["y"]) < 2 and big["floor"]["x"] > big["paint"]["r"] and abs(big["say"]["y"] - big["price"]["y"]) < 12 and big["say"]["r"] < big["real"]["x"], big      # Paint beside Floor; the typing box beside the buttons
    await pg.set_viewport_size({"width": 820, "height": 1180}); await pg.wait_for_timeout(250)
    up = await pg.evaluate(WIDE)
    assert up["narrow"] and up["tabs"] and up["room"]["y"] == 0 and up["room"]["h"] <= 1180 * 0.46 + 1 and up["room"]["h"] > 1180 * 0.40 and [up["strip"], up["list"]] == [0, 1], up
    assert abs(up["paint"]["y"] - up["floor"]["y"]) < 2 and up["floor"]["x"] > up["paint"]["r"] and up["colorsIn"] and up["floorsIn"] and up["colorRows"] >= 2, up
    assert up["price"]["w"] <= 641 and abs(up["price"]["x"] + up["price"]["w"] / 2 - 410) < 2 and not await pg.locator("#finishBtn").is_visible()      # the main button is not stretched from edge to edge
    await pg.set_viewport_size({"width": 1280, "height": 900}); await pg.wait_for_timeout(250)
    assert await pg.evaluate(WIDE) == m


async def desktop(b):
    """The same page with a mouse: click to pick, drag to move, arrows on the roll, and the keyboard's undo and redo."""
    ctx = await b.new_context(viewport={"width": 1280, "height": 900})
    pg = await ctx.new_page(); errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    await open_room(pg)
    assert not await pg.locator("#tabBar").is_visible() and await pg.locator("#changeCard").is_visible() and await pg.locator("#chatCard").is_visible()
    assert await pg.locator(".bar").is_visible() and await pg.locator("#finishBtn").is_visible()                  # the photo on the left, the whole panel on the right, Ask and both buttons at its foot
    await wide(pg)
    await looks(pg)
    await pg.click("#howBtn"); assert await pg.inner_text("#tourTitle") == "Tap a wall to paint it"             # with a keyboard, Esc closes the tour
    await pg.keyboard.press("Escape"); assert not await pg.locator("#waitSheet").is_visible()

    async def on_screen(at):
        box = await pg.locator("#room").bounding_box(); k = box["width"] / await pg.evaluate("S.pic.w")
        return box["x"] + at[0] * k, box["y"] + at[1] * k

    assert await pg.locator("#priceBtn").is_disabled() and not await pg.locator("#priceCard").is_visible()
    # with a mouse, what a click would pick lights up under the pointer first, and the pointer says what the click will do (V39)
    SUM = "(() => { const c = document.getElementById('room'), d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let s = 0; for (let i = 0; i < d.length; i += 97) s = (s + d[i] * (i % 1013 + 1)) >>> 0; return s; })()"
    await pg.evaluate("(() => { S.marked = false; render(); })()"); await pg.mouse.move(2, 2); bare, undo = await pg.evaluate(SUM), await pg.evaluate("H.length")
    await pg.mouse.move(*await on_screen(await pg.evaluate("T.inside(7)")))
    assert await pg.evaluate("[S.hover && S.hover.target, document.getElementById('room').dataset.cur || '']") == ["7", ""] and await pg.evaluate(SUM) != bare
    assert await pg.evaluate("getComputedStyle(document.getElementById('room')).cursor") == "pointer"
    await pg.mouse.move(*await on_screen(await pg.evaluate("T.center('Furniture 1')")))
    assert await pg.evaluate("[S.hover && S.hover.t && S.hover.t.label, getComputedStyle(document.getElementById('room')).cursor]") == ["Furniture 1", "grab"] and await pg.evaluate(SUM) != bare
    await pg.mouse.move(2, 2)
    assert await pg.evaluate("[S.hover, document.getElementById('room').dataset.cur || '', H.length, S.marked, T.picked().length]") == [None, "", undo, False, 0] and await pg.evaluate(SUM) == bare      # the pointer gone, the photo is as it was, and nothing was changed or picked
    await pg.mouse.click(*await on_screen(await pg.evaluate("T.inside(7)")))
    assert await pg.evaluate("[S.target, S.marked, T.part()]") == ["7", True, "Ceiling"]
    await pg.locator("#choiceRoll .color[title=Sky]").click()
    assert await pg.evaluate("T.tags()") == ["Ceiling: sky"]
    await pg.keyboard.press("Control+z")
    assert await pg.evaluate("T.tags()") == [] and await pg.locator("#undoBtn").is_disabled()
    await pg.keyboard.press("Control+Shift+z")
    assert await pg.evaluate("T.tags()") == ["Ceiling: sky"] and await pg.locator("#redoBtn").is_disabled()
    await pg.keyboard.press("Control+z"); await pg.keyboard.press("Control+y")
    assert await pg.evaluate("T.tags()") == ["Ceiling: sky"]
    # on a computer the changes that are waiting are listed under the typing box; a change's × takes back that one, and Undo brings it back
    assert await pg.locator("#tagList").is_visible(); await pg.locator("#tagList button", has_text="Ceiling: sky").click()
    assert await pg.evaluate("T.tags()") == []; await pg.click("#undoBtn"); assert await pg.evaluate("T.tags()") == ["Ceiling: sky"]
    # with a mouse the questions are a panel over the page; a tap answers and moves on; Esc closes it and keeps the answer
    await pg.click("#priceBtn")
    # on a wide screen the questions take the panel's place, with nothing dimmed: the room stays in sight beside each one
    assert await pg.evaluate("(() => { const a = document.querySelector('#askCard .panel').getBoundingClientRect(), t = document.getElementById('tools').getBoundingClientRect(), c = document.getElementById('room').getBoundingClientRect(); return [Math.abs(a.left - t.left) < 1.5, Math.abs(a.top - t.top) < 1.5, Math.abs(a.right - t.right) < 1.5, Math.abs(a.bottom - t.bottom) < 1.5, document.elementFromPoint(c.left + c.width / 2, c.top + c.height / 2).id, getComputedStyle(document.getElementById('askCard')).backgroundColor]; })()") == [True, True, True, True, "room", "rgba(0, 0, 0, 0)"]
    assert await pg.evaluate("['askCount', 'askKind', 'askTitle'].map(id => document.getElementById(id).textContent)") == ["1 of 2", "Painting", "Who buys the paint?"]
    await pg.locator("#askList [data-value=pro]").click()
    await pg.wait_for_function("document.getElementById('askCount').textContent === '2 of 2'")
    assert await pg.evaluate("['askKind', 'askTitle', 'askGo'].map(id => document.getElementById(id).textContent)") == ["Painting", "Who moves the furniture?", "Show my price"]
    if SHOTS:
        await pg.wait_for_timeout(300); await pg.screenshot(path=os.path.join(SHOTS, "lab-8b-desktop-questions.png"))
    await pg.keyboard.press("Escape")
    assert await pg.evaluate("[S.step, S.ans.supply]") == ["design", "pro"] and not await pg.locator("#askCard").is_visible()
    await pg.click("#priceBtn"); assert await pg.inner_text("#askCount") == "2 of 2"                             # the arrow on the photo closes the questions too; it does not offer to start over
    await pg.click("#againBtn"); assert await pg.evaluate("S.step") == "design" and not await pg.locator("#askCard").is_visible() and "start over" not in await pg.inner_text("#toast")
    await pg.click("#undoBtn")
    assert await pg.locator("#finishBtn").is_visible() and await pg.locator("#finishBtn").is_disabled()            # with nothing waiting it stays in view here, since Ask is always in view
    await pg.fill("#sayText", "navy doors"); assert await pg.locator("#finishBtn").is_enabled(); await pg.fill("#sayText", "")
    assert not await pg.locator("[data-nudge=floorRoll][data-by='1']").is_visible()                              # no arrows: nothing slides sideways here
    await pg.wait_for_function("S.pic.emptying === 'ready'", timeout=60000)
    x, y = await on_screen(await pg.evaluate("T.center('Furniture 1')"))
    before = await pg.locator("#room").bounding_box()
    await pg.mouse.click(x, y)
    assert await pg.evaluate("T.picked()") == ["Furniture 1"] and await pg.evaluate("T.drops()") == 1
    # the bar for what is picked lies over the strip of pictures: the photo does not move or change size
    bar, stage = [await pg.locator(q).bounding_box() for q in ("#thingBar", "#stage")]
    assert await pg.locator("#room").bounding_box() == before and abs(bar["y"] + bar["height"] - stage["y"] - stage["height"]) < 1.5 and bar["y"] >= before["y"] + before["height"] - 60, (bar, stage, before)
    await pg.mouse.click(*await on_screen(await pg.evaluate("T.center('Picture 1')")))
    assert await pg.evaluate("T.picked()") == ["Furniture 1", "Picture 1"] and await pg.evaluate("T.drops()") == 2
    await pg.mouse.move(x, y); await pg.mouse.down(); await pg.mouse.move(x - 60, y + 10, steps=6); await pg.mouse.move(x - 150, y + 30, steps=6); await pg.mouse.up()
    assert await pg.evaluate("(() => { const f = T.thing('Furniture 1'), p = T.thing('Picture 1'); return f.moved && p.moved && f.ax0 - f.ax > 100 && Math.abs((f.ax - f.ax0) - (p.ax - p.ax0)) < 2; })()")
    assert await pg.evaluate("T.tags()") == ["Furniture 1 moved", "Picture 1 moved"]
    await pg.click("#removeBtn")
    assert await pg.evaluate("T.tags()") == ["Furniture 1 removed", "Picture 1 removed"]
    await pg.click("#undoBtn"); await pg.click("#undoBtn")
    assert await pg.evaluate("T.tags()") == [] and await pg.evaluate("S.staged") is False
    await part(pg, await pg.evaluate("S.pic.surfaces[0]"))
    if not await pg.locator("#libFamilies").is_visible():
        await pg.click("#libBtn")
    await pg.locator("#libFamilies [data-family=Blues]").click()
    await pg.locator("#libStrips .lsw[title='Denim 5']").click()
    assert await pg.evaluate("T.tags()") == ["Wall 1: denim 5"] and await pg.locator("#libStrips .lsw").count() == 105
    await pg.click("#undoBtn"); await pg.click("#libBtn")
    if SHOTS:
        await pg.locator("#choiceRoll .color[title=Sage]").click()
        await pg.locator("#floorRoll [data-floor=natural]").click()
        await pg.mouse.click(*await on_screen(await pg.evaluate("T.center('Furniture 1')")))
        await pg.mouse.click(*await on_screen(await pg.evaluate("T.center('Picture 1')")))
        await pg.screenshot(path=os.path.join(SHOTS, "lab-8-desktop.png"))
    assert await pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), "sideways overflow"

    # a floor on its own goes to flooring companies, with the flooring questions only
    for _ in range(await pg.evaluate("H.length")):
        await pg.click("#undoBtn")
    await pg.locator("#floorRoll [data-floor=natural]").click()
    assert await pg.evaluate("[tradeOf(priced()), asking()]") == ["flooring", ["old", "stairs", "move"]]
    await pg.click("#priceBtn")
    for q, v in (("old", "tile"), ("stairs", "0"), ("move", "pro")):
        await pg.wait_for_selector("#askList[data-q=%s]" % q); await pg.locator("#askList [data-value='%s']" % v).click()
    await pg.wait_for_function("S.step === 'price'")
    price = await pg.inner_text("#priceCard")
    assert "New floor" in price and "Taking out the old tile" in price and "Moving the furniture" in price and "Paint the" not in price and "Total" in price
    assert await pg.inner_text("#proBtn") == "Get this confirmed by a local flooring company" and await pg.inner_text("#proNote") == ""
    await pg.click("#proBtn"); await pg.wait_for_timeout(450)                                                    # on a computer the zip code's pop-up is in the middle, a little way down
    zbox = await pg.locator("#zipBox").bounding_box()
    assert await pg.locator("#zipPop").is_visible() and abs(zbox["x"] + zbox["width"] / 2 - 640) < 2 and zbox["width"] <= 440 and 100 <= zbox["y"] <= 170 and await pg.evaluate("document.activeElement.id") == "zip", zbox
    assert await pg.inner_text("#zipGo") == "Find flooring companies" and "flooring companies who work near you" in await pg.inner_text("#zipWhy")
    await pg.fill("#zip", "08997"); await pg.keyboard.press("Enter"); await pg.wait_for_selector("#pickStep:not([hidden])"); await pg.wait_for_timeout(450)      # Enter does what the button does
    assert not await pg.locator("#zipPop").is_visible() and await pg.inner_text("#proTitle") == "Flooring companies near you" and await pg.inner_text("#zipChange") == "Zip 08997 · Change"
    pbox = await pg.locator("#proBox").bounding_box()                                                            # on a computer the list's pop-up is in the middle too, wider than the zip code's, and all of it on the screen
    assert await pg.locator("#proPop").is_visible() and abs(pbox["x"] + pbox["width"] / 2 - 640) < 2 and 440 < pbox["width"] <= 520 and 20 <= pbox["y"] <= 80 and pbox["y"] + pbox["height"] <= 800 - 16, pbox
    card = await pg.locator("#priceCard").bounding_box()
    assert card["width"] <= 460 + 1, card                                                                        # the price stays as it was behind it, on its own in the panel
    names = "[...document.querySelectorAll('#googleList .pickrow strong')].map(e => e.textContent)"
    assert await pg.evaluate(names) == ["Garden State Flooring", "Crafted Surfaces", "Windsor Carpet & Tile"]      # by name or Google's category words; no big-box store, painters or builders
    await pg.locator("#googleList .pickrow").first.click()
    await pg.keyboard.press("Escape"); assert not await pg.locator("#proPop").is_visible() and await pg.evaluate("M.picked.length") == 1      # Escape puts the list away; the pick is kept
    # a look that now needs another kind of pro: the list is dropped and asked for again
    await pg.click("#priceBack"); await pg.locator("#partList [data-part=walls]").click(); await pg.locator("#choiceRoll .color[title=Sage]").click()
    assert await pg.evaluate("[tradeOf(priced()), M.trade, M.picked.length, document.getElementById('pickStep').hidden]") == ["general", "", 0, True]
    await pg.click("#undoBtn"); await pg.click("#priceBtn"); await pg.wait_for_function("S.step === 'price'")
    await pg.click("#proBtn"); await pg.wait_for_selector("#pickStep:not([hidden])")                             # the zip code is known from before in this visit: straight to the list, nothing to type
    assert await pg.locator("#proPop").is_visible() and not await pg.locator("#zipPop").is_visible() and await pg.inner_text("#proBtn") == "Get this confirmed by a local flooring company" and not await pg.is_disabled("#proBtn")
    assert await pg.evaluate(names) == ["Garden State Flooring", "Crafted Surfaces", "Windsor Carpet & Tile"]
    await pg.locator("#googleList .pickrow").first.click()
    assert await pg.inner_text("#pickNext") == "Continue with 1 flooring company"; await pg.click("#pickNext"); await pg.wait_for_selector("#contactPop:not([hidden])")
    assert await pg.inner_text("#proPrivacy") == "Only the flooring companies you pick will see your project. Nobody calls you until you say so."
    assert await pg.inner_text("#cAgreeText") == "Send my picture and estimate to the flooring company I picked." and await pg.inner_text("#contactSend") == "Send to 1 flooring company"
    await pg.fill("#cFirst", "Fay"); await pg.fill("#cTown", "Floortown"); await pg.fill("#cEmail", "fay@example.com"); await pg.check("#cAgree"); await pg.click("#contactSend")
    await pg.wait_for_function("location.pathname.endsWith('status.html')", timeout=60000); await pg.wait_for_selector("#open:not([hidden])")
    assert await pg.inner_text("#stepText") == "Your flooring companies" and "Only the flooring companies you picked" in await pg.inner_text("#onlyNote")
    # the installer's job file: a flooring job, with no painting on it
    link = await pg.evaluate("""async (pw) => { const d = await (await fetch('/api/match/admin/outreach', { headers: { Authorization: 'Bearer ' + pw } })).json(); return d.outreach.find(o => o.job.town === 'Floortown' && o.trade === 'flooring').token; }""", OWNER)
    job = await ctx.new_page(); job.on("pageerror", lambda e: errors.append(str(e)))
    await job.goto(BASE + "job.html#" + link); await job.wait_for_selector("#job:not([hidden])")
    text = await job.inner_text("main")
    assert "Flooring job in Floortown" in text and "with the floor they picked (AI preview)" in text and "What they want painted" not in text and "The job" in text and "Colors they picked" not in text
    assert "What is in the estimate" in text and "New floor" in text and "Taking out the old tile" in text and "Moving the furniture" in text
    assert await job.evaluate("[...document.querySelectorAll('#scope .line')].map(e => e.children[0].textContent + ' ' + e.children[1].textContent)") == ["Moving furniture Installer"]
    if SHOTS:
        await job.screenshot(path=os.path.join(SHOTS, "lab-12-flooring-job.png"))
    assert await job.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), "sideways overflow"
    assert not errors, errors
    await ctx.close()


async def sample(b):
    """The sample room: the owner saves the room on their screen; a visitor opens it at the door with no code, and no AI runs."""
    owner = await b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
    pg = await owner.new_page(); errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    await open_room(pg)
    assert not await pg.locator("#sampleBtn").is_visible()
    await tab(pg, "versions"); await pg.locator("details.owner summary").click()                               # the owner's tools: at the foot of Versions
    assert await pg.evaluate("document.querySelector('details.owner').open") and await pg.locator("#sampleSave").is_visible()
    await pg.click("#sampleSave")                                                                                # too early, or with no password: nothing is saved
    early = await pg.inner_text("#sampleNote")
    assert "Wait a minute" in early or "not accepted" in early or "not set up" in early, early
    await pg.wait_for_function("S.raw && S.raw.empty && S.scan && typeof S.scan === 'object'", timeout=90000)
    await pg.fill("#ownerPass", "wrong-password-000"); await pg.click("#sampleSave")
    await pg.wait_for_function("document.getElementById('sampleNote').textContent.includes('not accepted')")
    await pg.fill("#ownerPass", OWNER); await pg.click("#sampleSave")
    await pg.wait_for_function("document.getElementById('sampleNote').textContent.startsWith('Saved.')", timeout=30000)
    assert not errors, errors

    visitor = await b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
    vp = await visitor.new_page(); asked = []
    vp.on("pageerror", lambda e: errors.append(str(e)))
    vp.on("request", lambda r: asked.append(r.url.split("/api/")[1].split("?")[0]) if "/api/" in r.url else None)
    await vp.goto(BASE); await vp.wait_for_selector("#sampleBtn:not([hidden])")
    assert await vp.inner_text("#sampleBtn") == "or play with a sample room"
    await vp.click("#sampleBtn"); await vp.wait_for_selector("#stage:not([hidden])", timeout=30000); await vp.evaluate(HELP)      # no photo, no code, no box to tick
    assert await vp.locator("#sampleBar").is_visible() and "This is a sample room." in await vp.inner_text("#sampleBar")
    assert await vp.evaluate("[!!S.sample, S.raw, typeof S.scan, S.scan.length_ft]") == [True, None, "object", 14]
    assert await vp.evaluate("[ideaNow(), S.ideas.length, T.tags().length]") == [-2, 0, 0] and await vp.inner_text("#toast") == "Tap a wall, the floor or a piece of furniture to change it." and await vp.evaluate("document.getElementById('toast').classList.contains('on')") and await vp.evaluate("T.versions()") == ["Sample room *"] and await vp.locator("#ideaList").count() == 0      # the sample room opens as it is too, with no looks offered
    await plain(vp)
    # colors and floors work as on their own room
    await vp.evaluate("T.save()"); await vp.locator("#choiceRoll .color[title=Sage]").click()
    wall, floor = await vp.evaluate("[T.diff(S.pic.surfaces.filter(s => s <= 6)[0])[0], T.diff('floor')[0]]"); assert wall > 8 and floor < 3, (wall, floor)      # the walls took the color, the floor did not
    await vp.locator("#floorRoll [data-floor=oak]").click()
    assert await vp.evaluate("T.tags().length") == 2
    # taking a thing out works too, from the emptied picture saved with the room
    await vp.wait_for_function("S.pic.emptying === 'ready' && S.pic.emptied")
    box = await vp.locator("#room").bounding_box(); k = box["width"] / await vp.evaluate("S.pic.w"); cx, cy = await vp.evaluate("T.center('Furniture 1')")
    await vp.touchscreen.tap(box["x"] + cx * k, box["y"] + cy * k); assert await vp.evaluate("T.picked()") == ["Furniture 1"]
    await vp.click("#removeBtn"); assert "Furniture 1 removed" in await vp.evaluate("T.tags()")
    # what needs the AI says so, and points at their own room
    await vp.click("#finishBtn"); assert "works on your own room" in await vp.inner_text("#finishMsg")
    await tab(vp, "ask"); await vp.fill("#sayText", "add a plant by the window"); await vp.click("#finishBtn")
    await vp.wait_for_function("document.getElementById('talk').textContent.includes('works on your own photo')")
    # the price works; the way on from it is their own room
    await vp.click("#priceBtn")
    while await vp.evaluate("S.step") == "ask":
        await vp.locator("#askList .opt").first.click(); await vp.wait_for_timeout(450)
    assert "New floor" in await vp.inner_text("#priceCard") and await vp.inner_text("#proBtn") == "Now try it on your room" and "sample room" in await vp.inner_text("#proNote")
    if SHOTS:
        await vp.screenshot(path=os.path.join(SHOTS, "lab-13-sample-price.png"))
    await vp.click("#proBtn")
    assert await vp.locator("#intro").is_visible() and not await vp.locator("#stage").is_visible() and await vp.evaluate("[S.sample, S.photo]") == [None, ""]
    assert set(asked) == {"match/sample", "account/config", "account/allowance"}, asked                          # nothing else was asked of the server: no AI, no code (the two account questions only ask whether sign-in and free use are on)
    assert await vp.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), "sideways overflow"
    # the owner takes the sample room away, and the door no longer offers it
    await pg.click("#sampleDrop"); await pg.wait_for_function("document.getElementById('sampleNote').textContent.includes('removed')")
    await vp.reload(); await vp.wait_for_timeout(800)
    assert not await vp.locator("#sampleBtn").is_visible()
    assert not errors, errors
    await owner.close(); await visitor.close()


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"])
        three = await phone(b)
        await desktop(b)
        await sample(b)
        print("visualizer lab: ok (3D viewer " + three + ")")
        await b.close()

asyncio.run(main())
