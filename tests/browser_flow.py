"""Optional smoke test: taps through the customer flow at phone size.

Start the stand-in app first (python tests/run_local.py), then run this.
Needs: pip install playwright, and Chrome at /usr/bin/google-chrome.
"""
import asyncio, os, sys
from playwright.async_api import async_playwright

BASE = os.environ.get("FLOW_URL", "http://localhost:8765/")
TOKEN = os.environ.get("BETA_ACCESS_TOKEN", "local-test-access-code-000000")
ROOM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "room.jpg")


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
        ctx = await browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
        pg = await ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        hash_is = lambda h: pg.wait_for_function("location.hash === '%s'" % h, timeout=120000)
        pressed = lambda host: pg.evaluate("[...document.querySelectorAll('%s button')].filter(b => b.getAttribute('aria-pressed') === 'true').map(b => b.textContent)" % host)

        await pg.goto(BASE + "paint-flow.html")
        await pg.click("#startBtn")
        assert "access code" in await pg.inner_text("#startMsg")            # no code, no entry
        await pg.fill("#token", TOKEN)
        await pg.click("#startBtn")
        await hash_is("#photos")
        assert await pg.is_disabled("#analyzeBtn")
        await pg.set_input_files("#library", [ROOM])
        await pg.wait_for_function("document.querySelectorAll('#slots img').length === 1")
        assert await pg.is_disabled("#analyzeBtn")                           # consent is required
        await pg.check("#consent")
        await pg.click("#analyzeBtn")
        await hash_is("#studio")

        await pg.click("#swatches button:has-text('Forest')")
        assert await pg.evaluate("[...state.views[0].applied].sort().join()") == "1,2,3,4,5,6"
        box = await pg.locator("#canvas").bounding_box()
        await pg.mouse.click(box["x"] + box["width"] * 0.45, box["y"] + box["height"] * 0.30)   # the left wall
        assert await pressed("#surfaces") == ["Left wall"]
        # the tapped wall is outlined: a line along its edge, nothing over its middle or on the other wall
        outline = """(() => { const hl = document.getElementById('hl'); if (hl.hidden) return null;
          const v = state.views[0], d = hl.getContext('2d').getImageData(0, 0, v.w, v.h).data; let on = 0, stray = 0;
          for (let p = 0; p < v.w * v.h; p++) if (d[p * 4 + 3] > 40) { on++; if (v.ids[p] !== 1 && v.ids[p] !== 0) stray++; }
          const at = (fx, fy) => d[(Math.round(fy * v.h) * v.w + Math.round(fx * v.w)) * 4 + 3];
          return { share: on / (v.w * v.h), stray, middle: at(0.45, 0.30) }; })()"""
        line = await pg.evaluate(outline)
        assert line and 0.02 < line["share"] < 0.12 and line["stray"] == 0 and line["middle"] == 0, line
        assert await pg.inner_text("#studioHint") == "Left wall selected. Now pick a color."
        await pg.mouse.click(box["x"] + box["width"] * 0.92, box["y"] + box["height"] * 0.25)   # the right wall takes the outline
        assert await pressed("#surfaces") == ["Right wall"] and (await pg.evaluate(outline))["stray"] > 0
        await pg.mouse.click(box["x"] + box["width"] * 0.45, box["y"] + box["height"] * 0.30)   # back to the left wall
        await pg.click("#swatches button:has-text('Clay')")
        assert await pg.evaluate(outline) is None                             # choosing a color ends the outline
        await pg.click("#surfaces button:has-text('Ceiling')")               # the buttons under the photo outline their surface too
        assert await pg.evaluate(outline) is not None
        await pg.click("#surfaces button:has-text('Left wall')")
        assert await pg.evaluate("state.views[0].paint.wall1 + ' ' + state.views[0].paint.wall2") == "#ba806c #526b55"

        # changes to the photo: tap a thing, remove it, undo, then ask in words
        async def settled():
            await pg.wait_for_function("!state.editing", timeout=120000)
        shown = lambda: pg.evaluate("document.getElementById('toast').hidden ? '' : document.getElementById('toastText').textContent")
        assert await pg.evaluate("state.views[0].objects.map(o => o.kind).sort().join()") == "art,blinds,furniture"
        # the TV and lamp standing on the dresser count as part of it
        on_it = "(() => { const v = state.views[0], at = (fx, fy) => v.objIds[Math.round(fy * v.h) * v.w + Math.round(fx * v.w)]; return [at(0.455, 0.52), at(0.548, 0.54), at(0.48, 0.74)]; })()"
        tv, lamp, dresser = await pg.evaluate(on_it)
        assert tv == lamp == dresser != 0
        await pg.mouse.click(box["x"] + box["width"] * 0.48, box["y"] + box["height"] * 0.74)    # the dresser
        assert await pg.inner_text("#popName") == "Furniture"
        await pg.click("#popRemove")
        await settled()
        assert await shown() == "Furniture removed"
        assert await pg.evaluate("state.views[0].objects.some(o => o.kind === 'furniture')") is False
        spot = "(() => { const v = state.views[0], p = Math.round(v.h * 0.66) * v.w + Math.round(v.w * 0.48); return v.ids[p]; })()"
        assert await pg.evaluate(spot) == 1                                   # the wall behind it now takes paint
        await pg.click("#toastUndo")
        assert await pg.evaluate(spot) == 0 and await pg.evaluate("state.views[0].changes") == 1
        await pg.fill("#askText", "remove the blinds, keep the pictures")
        await pg.press("#askText", "Enter")
        await settled()
        assert await pg.evaluate("state.views[0].objects.map(o => o.kind).sort().join()") == "art,furniture"
        assert await pg.evaluate("state.views[0].kept.size") == 1 and await pg.evaluate("state.views[0].changes") == 2
        await pg.fill("#askText", "add a pool")
        await pg.press("#askText", "Enter")
        assert (await shown()).startswith("Try:")                             # only remove and keep are understood

        # several things at once: tapping adds to the selection, one Remove takes them all
        bar = lambda: pg.evaluate("document.getElementById('pop').hidden ? '' : document.getElementById('popName').textContent")
        await pg.mouse.click(box["x"] + box["width"] * 0.48, box["y"] + box["height"] * 0.74)    # the dresser
        await pg.mouse.click(box["x"] + box["width"] * 0.925, box["y"] + box["height"] * 0.43)   # the picture
        assert await bar() == "2 selected"
        await pg.mouse.click(box["x"] + box["width"] * 0.925, box["y"] + box["height"] * 0.43)   # tapping it again drops it
        assert await bar() == "Furniture"
        await pg.mouse.click(box["x"] + box["width"] * 0.45, box["y"] + box["height"] * 0.30)    # a tap on the wall does not lose the selection
        assert await bar() == "Furniture"
        await pg.mouse.click(box["x"] + box["width"] * 0.925, box["y"] + box["height"] * 0.43)
        await pg.click("#popRemove")
        await settled()
        assert await shown() == "2 things removed"
        assert await pg.evaluate("state.views[0].objects.length") == 0 and await pg.evaluate("state.views[0].changes") == 3

        await pg.click("#s-studio > .btn")
        await hash_is("#questions")
        # the room scan has sized the room from the photos and listed what it noticed
        await pg.wait_for_function("state.scan && state.scan.status === 'done'", timeout=30000)
        assert await pg.get_attribute("#qScan", "aria-pressed") == "true" and "14 × 12 ft" in await pg.inner_text("#qScanText")
        assert await pg.locator("#noticedList input").count() == 2
        assert await pg.evaluate("(buildJob(), state.job.price.rows.some(r => r[0] === 'Wall repairs' && r[1] === 75))")
        await pg.locator("#noticedList input").nth(0).uncheck(); await pg.locator("#noticedList input").nth(1).uncheck()      # not there: the estimate goes back to the plain room
        assert await pg.evaluate("(buildJob(), !state.job.price.rows.some(r => r[0] === 'Wall repairs'))")
        await pg.click("#qScope button:has-text('Ceiling')")
        await pg.click("#qScope button:has-text('Trim')")
        await pg.click("#qScope button:has-text('Doors')")
        await pg.click("#qMover button:has-text('The painter')")
        await pg.click("#exactBtn")
        await pg.fill("#xL", "16"); await pg.fill("#xW", "13.5")
        await pg.click("#priceBtn")
        await hash_is("#price")
        # same room and scope as the classic page's built-in sample, less its 4 ft of extra wall
        total = await pg.evaluate("state.job.price.total")
        lines = await pg.evaluate("state.job.price.rows.filter(r => r[1]).length")
        assert total > 0 and lines >= 6, (total, lines)
        assert (await pg.inner_text("#priceRange")).count("$") == 2

        await pg.click("a[href='#contractor']")
        await hash_is("#contractor")
        before = await pg.inner_text("#cPrice")
        await pg.fill("#rates label:has-text('Wall $/sq ft') input", "2")
        assert await pg.inner_text("#cPrice") != before                      # rates drive the price
        await pg.evaluate("localStorage.removeItem('paintStudioRates')")
        assert not errors, errors
        await browser.close()
        print("customer flow: ok")


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
