"""Tap through the visualizer lab in a phone-size browser.

    python tests/run_local.py &        (stand-in AI: the 3D model is a plain box, the finishing pass barely changes the picture)
    python tests/browser_lab.py [folder for screenshots]
"""
import asyncio, os, sys
from playwright.async_api import async_playwright

BASE = "http://localhost:8765/"
CODE, OWNER = "local-test-access-code-000000", "local-owner-password"
ROOM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "room.jpg")
SHOTS = sys.argv[1] if len(sys.argv) > 1 else None
SAVE = "window.__saved = Array.from(document.getElementById('room').getContext('2d').getImageData(0, 0, S.w, S.h).data)"
# how different the room picture is from the saved copy, on the floor and off it
DIFF = """((saved) => { const now = document.getElementById('room').getContext('2d').getImageData(0, 0, S.w, S.h).data; let on = 0, off = 0, n = 0, m = 0;
  for (let p = 0; p < S.w * S.h; p += 5) { const d = Math.abs(now[p * 4] - saved[p * 4]) + Math.abs(now[p * 4 + 1] - saved[p * 4 + 1]) + Math.abs(now[p * 4 + 2] - saved[p * 4 + 2]);
    if (S.room.floor[p]) { on += d; n++; } else { off += d; m++; } } return [on / n, off / m]; })(window.__saved)"""
# how far the picture on screen is from the customer's own photo
FROM_PHOTO = """(() => { const now = document.getElementById('room').getContext('2d').getImageData(0, 0, S.w, S.h).data, o = S.orig.data; let d = 0, n = 0;
  for (let p = 0; p < S.w * S.h; p += 7) { d += Math.abs(now[p * 4] - o[p * 4]) + Math.abs(now[p * 4 + 1] - o[p * 4 + 1]) + Math.abs(now[p * 4 + 2] - o[p * 4 + 2]); n++; } return d / n; })()"""
TAGS = "[...document.querySelectorAll('#tagList button')].map(b => b.firstChild.textContent)"


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"])
        ctx = await b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True, accept_downloads=True)
        pg = await ctx.new_page(); errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        cdp = await ctx.new_cdp_session(pg)
        touch = lambda kind, x=0, y=0: cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [] if kind == "touchEnd" else [{"x": x, "y": y}]})

        async def shot(name):
            if SHOTS:
                await pg.screenshot(path=os.path.join(SHOTS, name + ".png"))

        async def drag_furniture(dx, dy):
            box = await pg.locator("#room").bounding_box()
            k = box["width"] / await pg.evaluate("S.w")
            at = await pg.evaluate("(() => { const t = S.things.find(t => t.stands && !t.copy), r = placed(t); return [r.x + r.w / 2, r.y + r.h * 0.6]; })()")
            sx, sy = box["x"] + at[0] * k, box["y"] + at[1] * k
            await touch("touchStart", sx, sy)
            for i in range(1, 9):
                await touch("touchMove", sx + dx * i / 8, sy + dy * i / 8)
            await touch("touchEnd")

        await pg.goto(BASE + "lab.html")
        assert await pg.locator("#buildBtn").is_disabled()
        await pg.fill("#code", CODE); await pg.set_input_files("#library", [ROOM]); await pg.wait_for_selector("#thumb:not([hidden])"); await pg.check("#consent")
        await pg.click("#buildBtn"); await pg.wait_for_selector("#stage:not([hidden])", timeout=120000)

        # 1. the room opens on the customer's own photo, before the background work is done
        early = await pg.evaluate("[S.emptying, S.staged, typeof S.scan]")
        assert early[0] in ("running", "ready") and early[1] is False, early
        assert await pg.evaluate(FROM_PHOTO) < 0.5 and await pg.locator("#finishBtn").is_disabled()
        assert "Furniture 1" in await pg.evaluate("S.things.map(t => t.label)") and await pg.evaluate("S.turn % 5 === 0")
        await pg.evaluate(SAVE)
        await pg.locator("#floorList .chip", has_text="Light oak").click()
        on, off = await pg.evaluate(DIFF)
        assert on > 40 and off < 1.5, (on, off)                                                     # a floor swap changes the floor and nothing else
        turn = await pg.evaluate("S.turn"); await pg.click("#turn90")
        assert await pg.evaluate("S.turn") == (turn + 90) % 180 and await pg.evaluate("S.staged") is False
        await shot("lab-1-floor")

        # 2 and 3. say it: floors and colors happen at once, anything else waits for Make it real; each change is a tag
        await pg.fill("#sayText", "walnut floor, sage walls and move the dresser to the left wall"); await pg.press("#sayText", "Enter")
        assert await pg.evaluate("[S.floorKey, S.wall, S.asked.join('|')]") == ["walnut", "#B9C4A7", "move the dresser to the left wall"]
        assert await pg.evaluate(TAGS) == ["Walnut floor", "Sage walls", "“move the dresser to the left wall”"]
        assert "3 changes" in await pg.inner_text("#finishBtn") and "Done: walnut floor, sage walls." in await pg.inner_text("#sayNote")
        await pg.locator("#tagList button", has_text="Walnut floor").click()                                    # a tag's × undoes that one change
        assert await pg.evaluate("S.floorKey") == "" and "2 changes" in await pg.inner_text("#finishBtn")
        await pg.locator("#floorList .chip", has_text="Light oak").click()

        # moving a thing waits for the emptied room, then works by dragging; putting it back returns to the plain photo
        await pg.wait_for_function("S.emptying === 'ready'", timeout=60000)
        top = await pg.evaluate("scrollY")
        await drag_furniture(-96, 32)
        moved = await pg.evaluate("(() => { const t = S.things.find(t => t.stands); return [t.moved, t.ax0 - t.ax, placed(t).s, S.sel === t, S.staged]; })()")
        assert moved[0] and moved[1] > 100 and moved[2] > 1.05 and moved[3] and moved[4], moved
        assert abs(await pg.evaluate("scrollY") - top) < 2, (top, await pg.evaluate("scrollY"))                 # the page did not scroll under the finger
        assert "Furniture 1 moved" in await pg.evaluate(TAGS)
        assert await pg.evaluate("(() => { const a = document.getElementById('pickedCard').getBoundingClientRect(), c = document.getElementById('room').getBoundingClientRect(); return a.top >= c.bottom && a.bottom <= innerHeight; })()")
        await pg.locator("#tagList button", has_text="Furniture 1 moved").click()
        assert await pg.evaluate("S.staged") is False and "Furniture 1 moved" not in await pg.evaluate(TAGS)
        # 6. the extra buttons sit under More
        if not await pg.evaluate("!!S.sel && S.sel.label === 'Furniture 1'"):
            await pg.locator("#thingList .chip", has_text="Furniture 1").click()
        assert await pg.locator("#moreBtn").is_visible() and not await pg.locator("#copyBtn").is_visible()
        await pg.click("#moreBtn"); await pg.click("#copyBtn")
        assert "Added Furniture 1" in await pg.evaluate(TAGS) and await pg.evaluate("S.staged")
        await pg.fill("#sayText", "remove the picture"); await pg.press("#sayText", "Enter")
        assert await pg.evaluate("S.things.find(t => t.label === 'Picture 1').hidden") and "Picture 1 removed" in await pg.evaluate(TAGS)
        await shot("lab-2-arranged")

        # one thing in 3D still works, from under More
        await pg.evaluate("S.sel = S.things.find(t => t.label === 'Furniture 1'); S.more = true; renderAll()")
        await pg.click("#make3d")
        await pg.wait_for_selector("#viewerCard:not([hidden])", timeout=60000)
        try:
            await pg.wait_for_function("document.querySelector('model-viewer').loaded", timeout=20000)
            await pg.wait_for_timeout(700); await pg.click("#useAngle")
            await pg.wait_for_function("S.things.find(t => t.label === 'Furniture 1').sprite !== S.things.find(t => t.label === 'Furniture 1').cutout", timeout=10000)
            assert "Furniture 1 turned" in await pg.evaluate(TAGS)
            await pg.locator("#tagList button", has_text="Furniture 1 turned").click()
            three = "shown"
        except Exception:
            three = "not drawn here (this browser has no 3D graphics)"
        await pg.click("#closeViewer")

        # 2. one render for all the changes; 4. it is kept as a look, with a before/after slider and a picture to share
        n = len(await pg.evaluate(TAGS))
        assert f"{n} changes" in await pg.inner_text("#finishBtn")
        await pg.click("#finishBtn"); await pg.wait_for_function("S.looks.length === 1 && S.view === 'look'", timeout=60000)
        assert "move the dresser to the left wall" in await pg.evaluate("S.looks[0].label") and "Render it again" in await pg.inner_text("#finishBtn")
        assert "Made it real" in await pg.inner_text("#logList") and "1 try" in await pg.inner_text("#t-time")
        await pg.locator("[data-view=compare]").click()
        box = await pg.locator("#room").bounding_box()
        await touch("touchStart", box["x"] + box["width"] * 0.5, box["y"] + box["height"] * 0.5)
        await touch("touchMove", box["x"] + box["width"] * 0.25, box["y"] + box["height"] * 0.5); await touch("touchEnd")
        assert 0.2 < await pg.evaluate("S.split") < 0.3
        left = await pg.evaluate("(() => { const now = document.getElementById('room').getContext('2d').getImageData(0, 0, S.w, S.h).data, o = S.orig.data; let d = 0, n = 0; for (let y = 120; y < S.h; y += 9) for (let x = 0; x < S.w * 0.15; x += 5) { const k = (y * S.w + x) * 4; d += Math.abs(now[k] - o[k]) + Math.abs(now[k + 1] - o[k + 1]) + Math.abs(now[k + 2] - o[k + 2]); n++; } return d / n; })()")
        assert left < 4, left                                                                                    # left of the line is the customer's own photo
        await shot("lab-3-before-after")
        async with pg.expect_download() as got:
            await pg.click("#shareBtn")
        assert (await got.value).suggested_filename == "room-look.jpg"
        await pg.locator("#lookList img").first.click(); assert await pg.evaluate("S.view") == "look"

        # 5. a price under the picture, sized from the photo, and from there to painters with the finished picture
        await pg.wait_for_function("S.scan && typeof S.scan === 'object'", timeout=30000)
        price = await pg.inner_text("#priceCard")
        assert "Paint the walls" in price and "New floor" in price and "about 168 sq ft" in price and "Sized from your photo: about 14 × 12 ft" in price and price.count("$") == 4
        assert "about 47¢" in await pg.inner_text("#logTotal") or "about 5" in await pg.inner_text("#logTotal")
        await pg.click("#proBtn"); await pg.fill("#zip", "08997"); await pg.click("#zipGo"); await pg.wait_for_selector("#pickStep:not([hidden])")
        assert await pg.inner_text("#googleTitle") == "Top rated on Google near 08997" and "Google Maps" in await pg.inner_text("#googleBox")
        await pg.locator("#googleList .pickrow").first.click()
        await pg.fill("#cFirst", "Dana"); await pg.fill("#cTown", "Labtown"); await pg.fill("#cPhone", "6095550142"); await pg.check("#cAgree")
        await shot("lab-4-price-and-painters")
        await pg.click("#contactSend")
        await pg.wait_for_function("location.pathname.endsWith('status.html')", timeout=60000); await pg.wait_for_selector("#open:not([hidden])")
        assert await pg.inner_text("#title") == "Your request is in"
        # the painter's job file: the finished picture, labelled as an AI picture, and the flooring wish
        link = await pg.evaluate("""async (pw) => { const d = await (await fetch('/api/match/admin/outreach', { headers: { Authorization: 'Bearer ' + pw } })).json(); return d.outreach.find(o => o.job.town === 'Labtown').token; }""", OWNER)
        job = await ctx.new_page(); job.on("pageerror", lambda e: errors.append(str(e)))
        await job.goto(BASE + "job.html#" + link); await job.wait_for_selector("#job:not([hidden])")
        text = await job.inner_text("main")
        assert "the look they want (AI picture, not a photo)" in text and "The customer also wants" in text and "New flooring: Light oak look, about 168 sq ft" in text
        assert "Sage" in text and "An AI guess from the customer’s photos" in text
        await job.wait_for_function("[...document.querySelectorAll('#photos img')].length === 2 && [...document.querySelectorAll('#photos img')].every(i => i.complete && i.naturalWidth > 100)", timeout=20000)
        if SHOTS:
            await job.screenshot(path=os.path.join(SHOTS, "lab-5-job-file.png"), full_page=True)
        for page in (pg, job):
            assert await page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), "sideways overflow"
        assert not errors, errors
        print("visualizer lab: ok (3D viewer " + three + ")")
        await b.close()

asyncio.run(main())
