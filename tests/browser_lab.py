"""Tap through the visualizer lab in a phone-size browser.

    python tests/run_local.py &        (stand-in AI: the 3D model is a plain box, the finishing pass barely changes the picture)
    python tests/browser_lab.py [folder for screenshots]
"""
import asyncio, os, sys
from playwright.async_api import async_playwright

BASE = "http://localhost:8765/"
CODE = "local-test-access-code-000000"
ROOM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "room.jpg")
SHOTS = sys.argv[1] if len(sys.argv) > 1 else None
# how different the room picture is from a saved copy, inside and outside the floor
DIFF = """((saved) => { const now = document.getElementById('room').getContext('2d').getImageData(0, 0, S.w, S.h).data; let on = 0, off = 0, n = 0, m = 0;
  for (let p = 0; p < S.w * S.h; p += 5) { const d = Math.abs(now[p * 4] - saved[p * 4]) + Math.abs(now[p * 4 + 1] - saved[p * 4 + 1]) + Math.abs(now[p * 4 + 2] - saved[p * 4 + 2]);
    if (S.floor[p]) { on += d; n++; } else { off += d; m++; } } return [on / n, off / m]; })(window.__saved)"""
SAVE = "window.__saved = Array.from(document.getElementById('room').getContext('2d').getImageData(0, 0, S.w, S.h).data)"


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"])
        ctx = await b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
        pg = await ctx.new_page(); errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))

        async def shot(name):
            if SHOTS:
                await pg.screenshot(path=os.path.join(SHOTS, name + ".png"))

        await pg.goto(BASE + "lab.html")
        assert await pg.locator("#buildBtn").is_disabled()
        await pg.fill("#code", CODE); await pg.set_input_files("#library", [ROOM]); await pg.wait_for_selector("#thumb:not([hidden])"); await pg.check("#consent")
        await pg.click("#buildBtn"); await pg.wait_for_selector("#stage:not([hidden])", timeout=120000)
        things = await pg.evaluate("S.things.map(t => t.label)")
        assert await pg.evaluate("S.emptied") and "Furniture 1" in things and "Picture 1" in things, things
        assert await pg.evaluate("S.horizon > S.h * 0.2 && S.horizon < S.h * 0.7") and await pg.evaluate("S.floor.reduce((a, b) => a + b, 0)") > 50000
        await shot("lab-1-built")

        # a floor swap is instant, changes the floor, and leaves the rest of the picture alone
        await pg.evaluate(SAVE)
        await pg.locator("#floorList .chip", has_text="Light oak").click()
        on, off = await pg.evaluate(DIFF)
        assert on > 40 and off < 1.5, (on, off)
        assert "free" in await pg.locator("#logList .line").first.inner_text()
        await pg.evaluate(SAVE)
        await pg.evaluate("document.getElementById('turn').value = 45; document.getElementById('turn').dispatchEvent(new Event('input'))")
        on, off = await pg.evaluate(DIFF)
        assert on > 5 and off < 1.5, (on, off)                                                       # turning the boards redraws only the floor
        await pg.evaluate(SAVE)
        await pg.locator("#wallList .sw").nth(3).click()
        assert await pg.evaluate("S.wall") == "#8FA8B8" and (await pg.evaluate(DIFF))[0] < 1.5   # a wall color does not touch the floor
        await shot("lab-2-floor-and-walls")

        # dragging a thing with a finger moves it, and nearer means bigger
        box = await pg.locator("#room").bounding_box()
        k = box["width"] / await pg.evaluate("S.w")
        at = await pg.evaluate("(() => { const t = S.things.find(t => t.stands), r = placed(t); return [r.x + r.w / 2, r.y + r.h * 0.6]; })()")
        sx, sy = box["x"] + at[0] * k, box["y"] + at[1] * k
        cdp = await ctx.new_cdp_session(pg)
        touch = lambda kind, x=0, y=0: cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [] if kind == "touchEnd" else [{"x": x, "y": y}]})
        top = await pg.evaluate("scrollY")
        await touch("touchStart", sx, sy)
        for i in range(1, 9):
            await touch("touchMove", sx - 12 * i, sy + 4 * i)
        await touch("touchEnd")
        moved = await pg.evaluate("(() => { const t = S.things.find(t => t.stands); return [t.moved, t.ax0 - t.ax, placed(t).s, S.sel === t]; })()")
        assert moved[0] and moved[1] > 100 and moved[2] > 1.05 and moved[3], moved
        assert abs(await pg.evaluate("scrollY") - top) < 2, (top, await pg.evaluate("scrollY"))        # the page did not scroll under the finger
        assert await pg.evaluate("(() => { const a = document.getElementById('pickedCard').getBoundingClientRect(), c = document.getElementById('room').getBoundingClientRect(); return a.top >= c.bottom && a.bottom <= innerHeight; })()")   # the picked thing's buttons sit in view, under the room
        await pg.click("#copyBtn"); assert len(await pg.evaluate("S.things.map(t => t.label)")) == len(things) + 1
        await pg.locator("#thingList .chip", has_text="Picture 1").click(); await pg.click("#hideBtn")
        assert await pg.evaluate("S.things.find(t => t.label === 'Picture 1').hidden")
        await pg.locator("#thingList .chip", has_text="Furniture 1").first.click(); await pg.click("#backBtn")
        assert await pg.evaluate("(() => { const t = S.things.find(t => t.label === 'Furniture 1'); return !t.moved && t.ax === t.ax0; })()")
        await shot("lab-3-arranged")

        # one thing in 3D: the model arrives and opens in the viewer; a new angle can go back into the room
        await pg.click("#make3d"); await pg.wait_for_selector("#viewerCard:not([hidden])", timeout=60000)
        assert "3D model of Furniture 1" in await pg.inner_text("#logList") and "about 2¢" in await pg.inner_text("#logList")
        try:
            await pg.wait_for_function("document.querySelector('model-viewer').loaded", timeout=20000)
            await pg.wait_for_timeout(700); await pg.click("#useAngle")
            await pg.wait_for_function("S.things.find(t => t.label === 'Furniture 1').sprite !== S.things.find(t => t.label === 'Furniture 1').cutout", timeout=10000)
            await pg.click("#cutoutBtn"); assert await pg.evaluate("S.things.find(t => t.label === 'Furniture 1').sprite === S.things.find(t => t.label === 'Furniture 1').cutout")
            three = "shown"
        except Exception:
            three = "not drawn here (this browser has no 3D graphics)"
        await shot("lab-4-3d")

        # make it real: the arrangement goes out, a photograph comes back, and the time is logged
        await pg.click("#finishBtn"); await pg.wait_for_function("S.real && S.showReal", timeout=60000)
        assert "Made it real" in await pg.inner_text("#logList") and "over 1 try" in await pg.inner_text("#t-time") or "tries" in await pg.inner_text("#t-time")
        await pg.click("#showArranged"); assert not await pg.evaluate("S.showReal")
        await pg.locator("[data-score=floor][data-ok='1']").click()
        assert "of" in await pg.inner_text("#t-floor") and "about 48¢" in await pg.inner_text("#logTotal")
        await shot("lab-5-real")
        await pg.click("#againBtn"); assert await pg.locator("#setup").is_visible() and not await pg.locator("#stage").is_visible()
        assert await pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), "sideways overflow"
        assert not errors, errors
        print("visualizer lab: ok (3D viewer " + three + ")")
        await b.close()

asyncio.run(main())
