"""The furniture loading bar (V59) in a real browser: while the furniture of a room is still being got ready, a small
bar stands at the top of the photo; it goes when the furniture is ready. Against the local stand-in server, with the
furniture step held back a few seconds here so the bar can be seen (the stand-in answers at once):

    python tests/run_local.py &        then        python tests/browser_furnbar.py [folder for screenshots]
"""
import asyncio, os, sys
from playwright.async_api import async_playwright

BASE = "http://localhost:8765/"; CODE = "local-test-access-code-000000"
ROOM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "room.jpg")
SHOTS = sys.argv[1] if len(sys.argv) > 1 else ""


async def walk(b, name, **view):
    ctx = await b.new_context(**view); pg = await ctx.new_page(); errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    hold = {"s": 6.0}

    async def slow(route):      # the furniture-free picture is the one request for a picture that says "empty"
        if '"empty":true' in (route.request.post_data or "").replace(" ", ""):
            await asyncio.sleep(hold["s"])
        await route.continue_()
    await pg.route("**/api/edit", slow)
    await pg.goto(BASE); await pg.wait_for_function("typeof S === 'object' && typeof furnBar === 'function'")
    assert not await pg.locator("#furnBar").is_visible()
    await pg.set_input_files("#library", ROOM); await pg.wait_for_selector("#setup:not([hidden])"); await pg.fill("#code", CODE); await pg.check("#consent"); await pg.click("#buildBtn")
    await pg.wait_for_selector("#stage:not([hidden])", timeout=60000); await pg.wait_for_selector("#furnBar:not([hidden])", timeout=5000)
    # it says what is happening, it is at the top of the photo between the back arrow and the question mark, and it is filling
    assert await pg.evaluate("[S.pic.emptying, document.getElementById('furnText').textContent, document.getElementById('furnBar').classList.contains('done')]") == ["running", "Furniture is loading", False]
    box = await pg.evaluate("""(() => { const r = (id) => document.getElementById(id).getBoundingClientRect(), f = r('furnBar'), p = document.querySelector('.photo').getBoundingClientRect(), a = r('againBtn'), h = r('howBtn');
        return { mid: Math.abs((f.left + f.right) / 2 - (p.left + p.right) / 2), top: f.top - p.top, clearLeft: f.left - a.right, clearRight: h.left - f.right, h: f.height, w: f.width }; })()""")
    assert box["mid"] < 1.5 and 0 <= box["top"] <= 60 and box["clearLeft"] >= 6 and box["clearRight"] >= 6 and box["h"] <= 44 and box["w"] <= 220, box
    w1 = await pg.evaluate("parseFloat(document.getElementById('furnMeter').style.width)"); await pg.wait_for_timeout(1600)
    w2 = await pg.evaluate("parseFloat(document.getElementById('furnMeter').style.width)"); assert 0 <= w1 < w2 < 94, (w1, w2)
    # a tap where it stands goes through to the photo, and colors change as always while it is up
    under = await pg.evaluate("(() => { const f = document.getElementById('furnBar').getBoundingClientRect(); return document.elementFromPoint((f.left + f.right) / 2, (f.top + f.bottom) / 2).id; })()"); assert under == "room", under
    await pg.evaluate("(() => { setPaint('walls', '#2F4058'); renderAll(); })()"); assert await pg.evaluate("S.paint.walls") == "#2F4058" and await pg.locator("#furnBar").is_visible()
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True); await pg.wait_for_timeout(300); await pg.screenshot(path=os.path.join(SHOTS, "furnbar-%s-loading.png" % name))
    # ready: it says so, then goes by itself
    await pg.wait_for_function("S.pic.emptying === 'ready' && S.pic.emptied === true", timeout=60000)
    await pg.wait_for_function("document.getElementById('furnText').textContent === 'Furniture is ready' && document.getElementById('furnMeter').style.width === '100%'", timeout=3000)
    if SHOTS:
        await pg.wait_for_timeout(450); await pg.screenshot(path=os.path.join(SHOTS, "furnbar-%s-ready.png" % name))
    await pg.wait_for_selector("#furnBar", state="hidden", timeout=5000)
    # the picture that follows an AI picture gets its furniture ready too: the bar is back while it does, and gone after
    hold["s"] = 4.0
    await pg.evaluate("say('add a tall plant by the window')"); await pg.wait_for_function("S.pic.baked && !S.busy", timeout=90000)
    if await pg.evaluate("S.pic.emptying") == "running":
        await pg.wait_for_selector("#furnBar:not([hidden])", timeout=3000); assert await pg.inner_text("#furnText") == "Furniture is loading"
        # going back to the photo, whose furniture is ready, takes the bar away at once; coming back shows it again
        await pg.evaluate("goVersion(V[0], 'Your photo')"); await pg.wait_for_selector("#furnBar", state="hidden", timeout=3000)
    await pg.wait_for_function("V.every((v) => !v.hold || v.hold.emptying !== 'running') && S.pic.emptying !== 'running'", timeout=60000); await pg.wait_for_timeout(2600)
    assert not await pg.locator("#furnBar").is_visible()
    assert errs == [], errs
    await ctx.close()


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        await walk(b, "phone", viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        await walk(b, "computer", viewport={"width": 1280, "height": 800})
        # the sample room has nothing to wait for: no bar
        ctx = await b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True); pg = await ctx.new_page()
        await pg.goto(BASE); await pg.wait_for_function("typeof S === 'object' && typeof furnBar === 'function'"); await pg.wait_for_timeout(1500)
        assert not await pg.locator("#furnBar").is_visible()
        await b.close()
    print("furniture bar: ok")

asyncio.run(main())
