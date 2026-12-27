"""Free use in a real browser: a room without an access code, the limit, and signing in for more.
Against the local stand-in server started with free use on:

    FREE_USE=on python tests/run_local.py &        then        python tests/browser_free.py [folder for screenshots]
"""
import asyncio, os, sys
from playwright.async_api import async_playwright

BASE = "http://localhost:8765/"; CODE = "local-test-access-code-000000"
ROOM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "room.jpg")
SHOTS = sys.argv[1] if len(sys.argv) > 1 else ""


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        ctx = await b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True); pg = await ctx.new_page(); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        await pg.goto(BASE); await pg.wait_for_function("Acct.ready && Acct.free && Acct.free.on")
        got = await pg.evaluate("[Acct.free.who, Acct.free.rooms, Acct.free.pictures, FREE_USE]"); assert got == ["visitor", [0, 1], [0, 1], True], got
        # a visitor: no code box, only a quiet way to show it; the photo and the tick are enough to start
        await pg.set_input_files("#library", ROOM); await pg.wait_for_selector("#setup:not([hidden])")
        assert not await pg.locator("#codeField").is_visible() and await pg.locator("#codeLink").is_visible() and await pg.input_value("#code") == ""
        assert await pg.locator("#buildBtn").is_disabled()
        await pg.check("#consent"); assert await pg.locator("#buildBtn").is_enabled()
        if SHOTS:
            os.makedirs(SHOTS, exist_ok=True); await pg.screenshot(path=os.path.join(SHOTS, "free-1-no-code.png"))
        await pg.click("#buildBtn"); await pg.wait_for_selector("#stage:not([hidden])", timeout=60000)
        await pg.wait_for_function("S.pic && S.pic.emptying === 'ready' && S.pic.emptied === true && typeof S.scan === 'object' && !!S.scan", timeout=60000)      # the furniture-free picture and the size came with the room
        # the one free AI picture
        await pg.evaluate("say('add a tall plant by the window')"); await pg.wait_for_function("S.pic.baked && !S.busy", timeout=90000)
        assert (await pg.evaluate("Acct.allowance()"))["pictures"] == [1, 1]
        # a second one is not free without an account: the server says so in words, and the sign-in opens with them
        await pg.evaluate("(() => { setPaint('walls', '#2F4058'); renderAll(); })()")
        await pg.evaluate("makeReal()"); await pg.wait_for_selector("#acctPop:not([hidden])", timeout=30000)
        said = "You have used your free AI picture. Sign in for 2 more, free. Colors and floors still change for free."
        assert await pg.inner_text("#finishMsg") == said and await pg.inner_text("#acctTitle") == "Sign in for more" and await pg.inner_text("#acctWhy") == said and await pg.evaluate("[S.busy, !!S.pic.baked, tags().length]") == [False, True, 1]
        if SHOTS:
            await pg.wait_for_timeout(450); await pg.screenshot(path=os.path.join(SHOTS, "free-2-sign-in-for-more.png"))
        # signed in: the same button now works, and the count is the account's (what was used as a visitor counts toward its three)
        await pg.evaluate("Acct.withGoogle({ credential: 'test:hal@example.com' })"); await pg.wait_for_selector("#acctKind:not([hidden])"); await pg.tap("#acctKind [data-kind=home]")
        await pg.wait_for_function("Acct.user && document.getElementById('code').value.length > 30")
        await pg.tap("#acctClose"); await pg.evaluate("makeReal()"); await pg.wait_for_function("!S.busy && tags().length === 0 && V.filter((v) => !v.first).length === 2", timeout=90000)
        f = await pg.evaluate("Acct.allowance()")
        assert f["who"] == "account" and f["rooms"] == [1, 3] and f["pictures"] == [2, 3], f
        await pg.tap("#tabBar [data-tab=versions]"); await pg.tap("#versionsCard .myprojects"); await pg.wait_for_selector("#acctFree:not([hidden])")
        assert await pg.inner_text("#acctFree") == "Free use so far: 1 of 3 rooms and 2 of 3 AI pictures." and not await pg.locator("#codeAsk").is_visible()
        if SHOTS:
            await pg.wait_for_timeout(450); await pg.screenshot(path=os.path.join(SHOTS, "free-3-count.png"))
        await pg.tap("#acctClose")
        # sending to local pros needs no code either
        await pg.tap("#tabBar [data-tab=change]"); await pg.evaluate("(() => { setPaint('walls', '#B9C4A7'); renderAll(); })()"); await pg.evaluate("document.getElementById('priceBtn').click()")
        for _ in range(6):
            if await pg.is_hidden("#askCard"): break
            await pg.locator("#askList .opt").first.tap(); await pg.wait_for_timeout(500)
        await pg.wait_for_function("S.step === 'price'"); await pg.tap("#proBtn"); await pg.fill("#zip", "08997"); await pg.tap("#zipGo"); await pg.wait_for_selector("#pickStep:not([hidden])", timeout=20000)
        assert await pg.locator("#googleList .pickrow").count() >= 1
        # the owner or a tester can still type the access code: then nothing is counted
        await pg.goto(BASE); await pg.wait_for_function("Acct.ready && Acct.free && Acct.free.on"); await pg.set_input_files("#library", ROOM); await pg.wait_for_selector("#setup:not([hidden])")
        await pg.tap("#codeLink"); assert await pg.locator("#codeField").is_visible()
        await pg.fill("#code", CODE); assert (await pg.evaluate("Acct.allowance()"))["who"] == "code" and await pg.input_value("#code") == CODE
        assert errs == [], errs
        await b.close()
    print("free use: ok")

asyncio.run(main())
