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

        await pg.goto(BASE)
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
        await pg.click("#swatches button:has-text('Clay')")
        assert await pg.evaluate("state.views[0].paint.wall1 + ' ' + state.views[0].paint.wall2") == "#ba806c #526b55"

        await pg.click("#s-studio .btn")
        await hash_is("#questions")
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
