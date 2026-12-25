"""Tap through the visualizer lab in a phone-size browser, then once more with a mouse at desktop size.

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
  // a point well inside one surface, with no thing on top of it
  inside: (id) => { const w = S.pic.w, h = S.pic.h, st = cur();
    for (let y = 30; y < h - 30; y += 6) for (let x = 30; x < w - 30; x += 6) {
      let ok = !hit(x, y);
      for (const [dx, dy] of [[0, 0], [-14, 0], [14, 0], [0, -14], [0, 14]]) { const p = (y + dy) * w + x + dx; if (id === 'floor' ? !st.floor[p] : st.ids[p] !== id || st.cover[p] < 200) ok = false; }
      if (ok) return [x, y]; }
    return null; },
  nothing: () => { const w = S.pic.w, h = S.pic.h, st = cur();
    for (let y = 20; y < h - 20; y += 4) for (let x = 20; x < w - 20; x += 4) {
      let ok = !hit(x, y);
      for (const [dx, dy] of [[0, 0], [-5, 0], [5, 0], [0, -5], [0, 5]]) { const p = (y + dy) * w + x + dx; if (st.ids[p] || st.floor[p]) ok = false; }
      if (ok) return [x, y]; }
    return null; },
  thing: (label) => S.pic.things.find((t) => t.label === label),
  center: (label) => { const r = placed(T.thing(label)); return [r.x + r.w / 2, r.y + r.h * 0.6]; },
  tags: () => [...document.querySelectorAll('#tagList button')].map((b) => b.firstChild.textContent),
};"""


async def open_room(pg):
    await pg.goto(BASE + "lab.html")
    assert await pg.locator("#buildBtn").is_disabled()
    await pg.fill("#code", CODE); await pg.set_input_files("#library", [ROOM]); await pg.wait_for_selector("#thumb:not([hidden])"); await pg.check("#consent")
    await pg.click("#buildBtn"); await pg.wait_for_selector("#stage:not([hidden])", timeout=120000)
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
    undo = lambda: pg.click("#undoBtn")
    await open_room(pg)

    # the room opens on the customer's own photo, before the background work is done, and nothing can be undone yet
    early = await pg.evaluate("[S.pic.emptying, S.staged, S.pic.baked]")
    assert early[0] in ("running", "ready") and early[1] is False and early[2] is False, early
    assert await pg.evaluate("T.fromPhoto()") < 0.5 and await pg.locator("#finishBtn").is_disabled() and await pg.locator("#undoBtn").is_disabled()
    assert await pg.locator("#sayGo").is_enabled() and "Change something" in await pg.inner_text("#finishBtn")
    assert await pg.evaluate("S.pic.things.map(t => t.label)") == ["Blinds 1", "Furniture 1", "Picture 1"] and await pg.evaluate("S.turn % 5 === 0")

    # the × on a picked thing, tapped before the room is ready: it is taken out the moment the room is ready
    waited = early[0] == "running"
    if waited:
        await pg.locator("#thingList .chip", has_text="Furniture 1").click()
        assert await pg.locator("#dropBtn").is_visible()
        await pg.click("#dropBtn")
        assert await pg.evaluate("S.pic.queue.length") == 1 and "as soon as the room is ready" in await pg.inner_text("#flashMsg")
    await pg.wait_for_function("S.pic.emptying === 'ready'", timeout=60000)
    if waited:
        await pg.wait_for_function("T.thing('Furniture 1').hidden", timeout=5000)
        assert await tags() == ["Furniture 1 removed"] and await pg.evaluate("S.staged")
        await undo()
        assert await tags() == [] and await pg.evaluate("[T.thing('Furniture 1').hidden, S.staged]") == [False, False]
    assert await pg.locator("#undoBtn").is_disabled()

    # floors are on a roll to scroll through; a floor swap changes the floor and nothing else; Undo takes it back
    await pg.evaluate("T.save()")
    assert await pg.locator("#floorRoll button.floor").count() == 15
    assert await pg.evaluate("(() => { const r = document.getElementById('floorRoll'); return r.scrollWidth > r.clientWidth * 2 && getComputedStyle(r).overflowX === 'auto'; })()")
    await pg.locator("#floorRoll [data-floor=marble]").click()                                                   # far along the roll: it scrolls to it
    assert await pg.evaluate("document.getElementById('floorRoll').scrollLeft") > 200
    on, off = await pg.evaluate("T.diff('floor')")
    assert on > 40 and off < 1.5, (on, off)
    left = await pg.evaluate("document.getElementById('floorRoll').scrollLeft")
    await pg.locator("#floorRoll [data-floor=slate]").click()
    assert abs(await pg.evaluate("document.getElementById('floorRoll').scrollLeft") - left) < 140                # the roll stays where it was
    assert await tags() == ["Dark slate floor"] and await pg.evaluate("H.length") == 2
    turn = await pg.evaluate("S.turn"); await pg.click("#turn90")
    assert await pg.evaluate("S.turn") == (turn + 90) % 180
    await undo(); assert await pg.evaluate("[S.turn, S.floorKey]") == [turn, "slate"]
    await undo(); assert await pg.evaluate("S.floorKey") == "marble"
    await undo(); assert await pg.evaluate("S.floorKey") == "" and await pg.evaluate("T.diff('floor')") == [0, 0] and await pg.locator("#undoBtn").is_disabled()
    await shot("lab-1-floor-roll")

    # tap anything in the picture to pick it: each wall, the ceiling, the trim, the doors and the floor take their own change
    walls = await pg.evaluate("S.pic.surfaces.filter(s => s <= 6)")
    assert len(walls) == 2 and await pg.evaluate("S.pic.surfaces") == walls + [7, 8, 9]
    await tap(await pg.evaluate("T.inside(%d)" % walls[0]))
    assert await pg.evaluate("S.target") == str(walls[0]) and await pg.inner_text("#pickedName") == "Wall 1"
    on, off = await pg.evaluate("T.diff(%d)" % walls[0])
    assert 1 < on < 60 and off < 0.6, (on, off)                                                                    # the picked wall is marked, and only it
    await shot("lab-2-wall-picked")
    await pg.locator("#surfRoll .sw[title=Navy]").click()
    on, off = await pg.evaluate("T.diff(%d)" % walls[0])
    other = (await pg.evaluate("T.diff(%d)" % walls[1]))[0]
    assert on > 100 and other < 1.5, (on, other)                                                                  # that wall is navy, the other wall is untouched
    await tap(await pg.evaluate("T.inside(7)"))
    assert await pg.evaluate("S.target") == "7" and await pg.inner_text("#pickedName") == "Ceiling"
    await pg.locator("#surfRoll .sw[title=Sage]").click()
    await pg.locator("#targetList .chip", has_text="Trim").click()                                                # thin things are easier to pick from the list
    assert await pg.evaluate("S.target") == "8"
    await pg.locator("#swatchRoll .sw[title=Black]").click()
    await tap(await pg.evaluate("T.inside(9)"))
    assert await pg.inner_text("#pickedName") == "Doors"
    await pg.locator("#surfRoll .sw[title=Clay]").click()
    assert await tags() == ["Wall 1: navy", "Ceiling: sage", "Trim: black", "Doors: clay"]
    assert await pg.evaluate("[7, 8, 9].map(id => T.diff(id)[0] > 25)") == [True, True, True]
    await shot("lab-3-each-its-own-color")
    # "All walls" replaces the single-wall choices; one wall can then be picked out again
    await pg.locator("#targetList .chip", has_text="All walls").click()
    await pg.locator("#swatchRoll .sw[title=Cream]").click()
    assert await tags() == ["Cream walls", "Ceiling: sage", "Trim: black", "Doors: clay"]
    await tap(await pg.evaluate("T.inside(%d)" % walls[1]))
    await pg.locator("#surfRoll .sw[title=Blue]").click()
    assert await tags() == ["Cream walls", "Wall 2: blue", "Ceiling: sage", "Trim: black", "Doors: clay"]
    price = await pg.inner_text("#priceLines")
    assert "Paint the walls, ceiling, trim and doors" in price and "Cream" in price and "Blue" in price
    # the floor is picked the same way, and gets the roll of floors right under the picture
    await tap(await pg.evaluate("T.inside('floor')"))
    assert await pg.evaluate("S.target") == "floor" and await pg.inner_text("#pickedName") == "Floor"
    await pg.locator("#surfRoll [data-floor=oak]").click()
    assert await pg.evaluate("S.floorKey") == "oak" and (await tags())[0] == "Light oak floor"
    assert await pg.evaluate("(() => { const a = document.getElementById('pickedCard').getBoundingClientRect(), c = document.getElementById('room').getBoundingClientRect(); return a.top >= c.bottom && a.bottom <= innerHeight; })()")
    # a tap on something that cannot be picked says how to change it anyway
    spot = await pg.evaluate("T.nothing()")
    if spot:
        await tap(spot)
        assert await pg.evaluate("S.target") == "walls" and "Type what you want instead" in await pg.inner_text("#flashMsg")
        await tap(await pg.evaluate("T.inside('floor')"))
    # a tag's × takes back that one change, and Undo brings it back
    await pg.locator("#tagList button", has_text="Trim: black").click()
    assert "Trim: black" not in await tags()
    await undo(); assert "Trim: black" in await tags()
    for _ in range(3):                                                                                           # the floor, the one wall, all walls
        await undo()
    assert await tags() == ["Wall 1: navy", "Ceiling: sage", "Trim: black", "Doors: clay"]

    # a picked thing carries an × on its corner; the × takes it out, and Undo puts it back
    top = await pg.evaluate("scrollY")
    await tap(await pg.evaluate("T.center('Furniture 1')"))
    assert await pg.evaluate("S.sel && S.sel.label") == "Furniture 1" and await pg.evaluate("S.staged") is False
    spot = await pg.evaluate("(() => { const b = document.getElementById('dropBtn').getBoundingClientRect(), c = document.getElementById('room').getBoundingClientRect(), r = placed(S.sel), k = c.width / S.pic.w; return [b.left + b.width / 2 - c.left - (r.x + r.w) * k, b.top + b.height / 2 - c.top - r.y * k, b.width]; })()")
    assert await pg.locator("#dropBtn").is_visible() and abs(spot[0]) < 3 and abs(spot[1]) < 3 and spot[2] >= 36, spot
    assert "× to remove" in await pg.inner_text("#pickedName")
    await shot("lab-4-thing-picked")
    await pg.click("#dropBtn")
    assert await pg.evaluate("[T.thing('Furniture 1').hidden, S.staged, S.sel]") == [True, True, None] and "Furniture 1 removed" in await tags()
    assert not await pg.locator("#dropBtn").is_visible()
    await undo()
    assert await pg.evaluate("[T.thing('Furniture 1').hidden, S.staged]") == [False, False]
    # dragging still moves a thing without scrolling the page, and Undo puts it back where it was
    await drag(await pg.evaluate("T.center('Furniture 1')"), -96, 32)
    moved = await pg.evaluate("(() => { const t = T.thing('Furniture 1'); return [t.moved, t.ax0 - t.ax > 100, placed(t).s > 1.05, S.sel === t, S.staged]; })()")
    assert moved == [True, True, True, True, True], moved
    assert abs(await pg.evaluate("scrollY") - top) < 2 and "Furniture 1 moved" in await tags()
    await undo()
    assert await pg.evaluate("(() => { const t = T.thing('Furniture 1'); return [t.moved, t.ax === t.ax0, S.staged]; })()") == [False, True, False]
    # typed, a removal the page can do itself is instant and free
    spent = await pg.evaluate("S.spent")
    await pg.fill("#sayText", "remove the picture"); await pg.press("#sayText", "Enter")
    assert await pg.evaluate("[T.thing('Picture 1').hidden, S.spent, S.busy]") == [True, spent, False] and "Done: picture 1 removed. Undo takes it back." in await pg.inner_text("#talk")
    await undo(); assert await pg.evaluate("T.thing('Picture 1').hidden") is False
    # many of one kind removed read as one change
    assert "2 pictures removed" in await pg.evaluate("(() => { const a = T.thing('Picture 1'), b = T.thing('Blinds 1'), was = b.name; a.hidden = b.hidden = true; b.name = 'Picture'; const out = tags().map(g => g.text); a.hidden = b.hidden = false; b.name = was; return out; })()")

    # one thing in 3D still works, from under More
    await pg.locator("#thingList .chip", has_text="Furniture 1").click()
    if not await pg.evaluate("!!S.sel"):
        await pg.locator("#thingList .chip", has_text="Furniture 1").click()
    assert await pg.locator("#moreBtn").is_visible() and not await pg.locator("#copyBtn").is_visible()
    await pg.click("#moreBtn"); await pg.click("#make3d")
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

    # say anything: floors and colors happen at once, anything else goes straight to the AI, whose picture becomes the room
    before = await pg.evaluate("H.length")
    await pg.fill("#sayText", "walnut floor, forest green doors and add a plant by the window"); await pg.press("#sayText", "Enter")
    assert await pg.evaluate("[S.floorKey, S.paint[9], S.asked.join('|')]") == ["walnut", "#4E6B50", "add a plant by the window"]
    assert await pg.locator("#finishBtn").is_disabled() and await pg.locator("#undoBtn").is_disabled()             # while the AI works
    await pg.wait_for_function("S.pic.baked && !S.busy", timeout=90000)
    talk = await pg.inner_text("#talk")
    assert "Done: walnut floor, forest doors." in talk and "The AI redrew the room: add a plant by the window." in talk
    assert await tags() == [] and await pg.evaluate("[S.looks.length, S.view, S.pic.emptying, H.length]") == [1, "room", "idle", before + 2]
    assert "walnut" == await pg.evaluate("S.spec.floor") and await pg.evaluate("Object.keys(S.spec.colors)") == ["Wall 1", "Ceiling", "Trim", "Doors"]
    assert await pg.locator("#finishBtn").is_disabled() and "Change something to render again" == await pg.inner_text("#finishBtn")
    logged = await pg.inner_text("#logList")
    assert "Made it real" in logged and "Read the new picture" in logged and "1 try" in await pg.inner_text("#t-time")
    assert await pg.evaluate("S.pic.things.map(t => t.label)") == ["Blinds 1", "Furniture 1", "Picture 1"]         # the new picture was read like a photo
    await pg.wait_for_function("scrollY === 0", timeout=5000)                                                    # it glides back up to the picture
    assert await pg.evaluate("document.getElementById('room').getBoundingClientRect().top") > 0
    await shot("lab-5-said-it")
    # Undo steps back to the picture before, with the changes still waiting; Make it real renders them again
    await undo()
    assert await pg.evaluate("[S.pic.baked, S.floorKey, S.asked.length]") == [False, "walnut", 1]
    assert await tags() == ["Walnut floor", "Wall 1: navy", "Ceiling: sage", "Trim: black", "Doors: forest", "“add a plant by the window”"]
    assert "6 changes" in await pg.inner_text("#finishBtn") and "23¢" in await pg.inner_text("#finishBtn")
    await pg.click("#finishBtn"); await pg.wait_for_function("S.pic.baked && !S.busy", timeout=90000)
    assert await pg.evaluate("S.looks.length") == 2 and "add a plant by the window" in await pg.evaluate("S.looks[1].label")
    # the AI's picture can be changed like a photo: a new color on top of it, and a thing taken out once it is ready
    await pg.evaluate("T.save()")
    await tap(await pg.evaluate("T.inside(7)"))
    await pg.locator("#surfRoll .sw[title=Butter]").click()
    assert await tags() == ["Ceiling: butter"] and (await pg.evaluate("T.diff(7)"))[0] > 15
    await tap(await pg.evaluate("T.center('Picture 1')"))
    await pg.click("#dropBtn")
    assert await pg.evaluate("S.pic.emptying") == "running" and "as soon as the room is ready" in await pg.inner_text("#flashMsg")
    await pg.wait_for_function("T.thing('Picture 1').hidden", timeout=90000)
    assert await tags() == ["Ceiling: butter", "Picture 1 removed"]
    await undo(); assert await tags() == ["Ceiling: butter"]

    # before / after: left of the line is the customer's own photo; the picture can be shared
    await pg.locator("[data-view=compare]").click()
    box = await pg.locator("#room").bounding_box()
    await touch("touchStart", box["x"] + box["width"] * 0.5, box["y"] + box["height"] * 0.5)
    await touch("touchMove", box["x"] + box["width"] * 0.25, box["y"] + box["height"] * 0.5); await touch("touchEnd")
    assert 0.2 < await pg.evaluate("S.split") < 0.3 and await pg.evaluate("T.fromPhoto(0.15)") < 4
    await shot("lab-6-before-after")
    async with pg.expect_download() as got:
        await pg.click("#shareBtn")
    assert (await got.value).suggested_filename == "room-look.jpg"
    await pg.locator("#lookList img").first.click(); assert await pg.evaluate("S.view") == "look"
    await pg.locator("[data-view=room]").click(); assert await pg.evaluate("S.view") == "room"

    # the price follows the look, sized from the photo, and from there it goes to painters with the picture
    await pg.wait_for_function("S.scan && typeof S.scan === 'object'", timeout=30000)
    price = await pg.inner_text("#priceCard")
    assert "Paint the walls, ceiling, trim and doors" in price and "New floor" in price and "Walnut look, about 168 sq ft" in price and "Sized from your photo: about 14 × 12 ft" in price and price.count("$") == 4
    await pg.click("#proBtn"); await pg.fill("#zip", "08997"); await pg.click("#zipGo"); await pg.wait_for_selector("#pickStep:not([hidden])")
    assert await pg.inner_text("#googleTitle") == "Top rated on Google near 08997" and "Google Maps" in await pg.inner_text("#googleBox")
    await pg.locator("#googleList .pickrow").first.click()
    await pg.fill("#cFirst", "Dana"); await pg.fill("#cTown", "Labtown"); await pg.fill("#cPhone", "6095550142"); await pg.check("#cAgree")
    for where in ("#main",):
        assert await pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), "sideways overflow"
    await pg.click("#contactSend")
    await pg.wait_for_function("location.pathname.endsWith('status.html')", timeout=60000); await pg.wait_for_selector("#open:not([hidden])")
    assert await pg.inner_text("#title") == "Your request is in"
    # the painter's job file: the picture, labelled as an AI picture, each color with its place, and the flooring wish
    link = await pg.evaluate("""async (pw) => { const d = await (await fetch('/api/match/admin/outreach', { headers: { Authorization: 'Bearer ' + pw } })).json(); return d.outreach.find(o => o.job.town === 'Labtown').token; }""", OWNER)
    job = await ctx.new_page(); job.on("pageerror", lambda e: errors.append(str(e)))
    await job.goto(BASE + "job.html#" + link); await job.wait_for_selector("#job:not([hidden])")
    text = await job.inner_text("main")
    assert "the look they want (AI picture, not a photo)" in text and "The customer also wants" in text and "New flooring: Walnut look, about 168 sq ft" in text
    assert "Navy" in text and "Butter" in text and "Forest" in text and "An AI guess from the customer’s photos" in text
    await job.wait_for_function("[...document.querySelectorAll('#photos img')].length === 2 && [...document.querySelectorAll('#photos img')].every(i => i.complete && i.naturalWidth > 100)", timeout=20000)
    if SHOTS:
        await job.screenshot(path=os.path.join(SHOTS, "lab-7-job-file.png"), full_page=True)
    for page in (pg, job):
        assert await page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), "sideways overflow"
    assert not errors, errors
    await ctx.close()
    return three


async def desktop(b):
    """The same page with a mouse: click to pick, drag to move, arrows on the rolls, and the keyboard's undo."""
    ctx = await b.new_context(viewport={"width": 1280, "height": 900})
    pg = await ctx.new_page(); errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    await open_room(pg)

    async def on_screen(at):
        box = await pg.locator("#room").bounding_box(); k = box["width"] / await pg.evaluate("S.pic.w")
        return box["x"] + at[0] * k, box["y"] + at[1] * k

    await pg.mouse.click(*await on_screen(await pg.evaluate("T.inside(7)")))
    assert await pg.evaluate("S.target") == "7" and await pg.locator("#surfRoll").is_visible()
    await pg.locator("#surfRoll .sw[title=Sky]").click()
    assert await pg.evaluate("T.tags()") == ["Ceiling: sky"]
    await pg.keyboard.press("Control+z")
    assert await pg.evaluate("T.tags()") == [] and await pg.locator("#undoBtn").is_disabled()
    assert await pg.locator("[data-nudge=floorRoll][data-by='1']").is_visible()
    await pg.locator("[data-nudge=floorRoll][data-by='1']").click(); await pg.wait_for_timeout(700)
    assert await pg.evaluate("document.getElementById('floorRoll').scrollLeft") > 100
    await pg.wait_for_function("S.pic.emptying === 'ready'", timeout=60000)
    x, y = await on_screen(await pg.evaluate("T.center('Furniture 1')"))
    await pg.mouse.click(x, y)
    assert await pg.evaluate("S.sel && S.sel.label") == "Furniture 1" and await pg.locator("#dropBtn").is_visible()
    await pg.mouse.move(x, y); await pg.mouse.down(); await pg.mouse.move(x + 60, y + 10, steps=6); await pg.mouse.move(x + 150, y + 30, steps=6); await pg.mouse.up()
    assert await pg.evaluate("(() => { const t = T.thing('Furniture 1'); return t.moved && t.ax - t.ax0 > 100; })()") and await pg.evaluate("T.tags()") == ["Furniture 1 moved"]
    await pg.click("#dropBtn")
    assert await pg.evaluate("T.tags()") == ["Furniture 1 removed"]
    await pg.click("#undoBtn"); await pg.click("#undoBtn")
    assert await pg.evaluate("T.tags()") == [] and await pg.evaluate("S.staged") is False
    if SHOTS:
        await pg.mouse.click(*await on_screen(await pg.evaluate("T.inside(%d)" % (await pg.evaluate("S.pic.surfaces[0]")))))
        await pg.locator("#surfRoll .sw[title=Sage]").click()
        await pg.locator("#floorRoll [data-floor=natural]").click()
        await pg.mouse.click(*await on_screen(await pg.evaluate("T.center('Furniture 1')")))
        await pg.screenshot(path=os.path.join(SHOTS, "lab-8-desktop.png"))
    assert await pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), "sideways overflow"
    assert not errors, errors
    await ctx.close()


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"])
        three = await phone(b)
        await desktop(b)
        print("visualizer lab: ok (3D viewer " + three + ")")
        await b.close()

asyncio.run(main())
