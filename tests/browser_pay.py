"""Buying more AI pictures and rooms (V58) in a real browser: the pop-up when the free ones run out, the payment page
(a stand-in: no key, no card), and coming back to the same room. Against the local stand-in server started with free
use and buying on, and one free room and one free AI picture for an account so that the limit is near:

    PAY=on FREE_USE=on FREE_ROOMS_ACCOUNT=1 FREE_PICTURES_ACCOUNT=1 python tests/run_local.py &
    python tests/browser_pay.py [folder for screenshots]
"""
import asyncio, os, sys
from playwright.async_api import async_playwright

BASE = "http://localhost:8765/"
ROOM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "room.jpg")
SHOTS = sys.argv[1] if len(sys.argv) > 1 else ""


async def shot(pg, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True); await pg.wait_for_timeout(450); await pg.screenshot(path=os.path.join(SHOTS, name + ".png"))


async def toast(pg, text, timeout=30000):
    await pg.wait_for_function("(t) => document.getElementById('toast').classList.contains('on') && document.getElementById('toast').textContent === t", arg=text, timeout=timeout)


async def sign_in(pg, email):
    await pg.evaluate("Acct.open()"); await pg.wait_for_selector("#acctPop:not([hidden])")
    await pg.evaluate("(e) => Acct.withGoogle({ credential: 'test:' + e })", email); await pg.wait_for_selector("#acctKind:not([hidden])"); await pg.tap("#acctKind [data-kind=home]")
    await pg.wait_for_function("Acct.user && document.getElementById('code').value.length > 30"); await pg.tap("#acctClose")


async def open_room(pg):
    await pg.set_input_files("#library", ROOM); await pg.wait_for_selector("#setup:not([hidden])"); await pg.check("#consent")
    await pg.click("#buildBtn"); await pg.wait_for_selector("#stage:not([hidden])", timeout=60000)
    await pg.wait_for_function("S.pic && S.pic.emptying === 'ready' && S.pic.emptied === true && typeof S.scan === 'object' && !!S.scan", timeout=60000)


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        ctx = await b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True); pg = await ctx.new_page(); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        await pg.goto(BASE); await pg.wait_for_function("Acct.ready && Acct.free && Acct.free.on")
        assert await pg.evaluate("Acct.free.pay") == {"on": True, "test": True, "pack": {"cents": 900, "pictures": 15, "rooms": 3}, "plan": {"cents": 1500, "pictures": 30, "rooms": 6}}      # (the plan: tests/browser_plan.py)
        await sign_in(pg, "pia@example.com"); await open_room(pg)
        # the one free AI picture
        await pg.evaluate("say('add a tall plant by the window')"); await pg.wait_for_function("S.pic.baked && !S.busy", timeout=90000)
        f = await pg.evaluate("Acct.allowance()"); assert (f["rooms"], f["pictures"], f["pack"]) == ([1, 1], [1, 1], [0, 0]), f
        # a second one: the server says there are none left and that more can be had, and the pop-up comes up with the one pack
        await pg.evaluate("(() => { setPaint('walls', '#2F4058'); renderAll(); })()")
        await pg.evaluate("makeReal()"); await pg.wait_for_selector("#payPop:not([hidden])", timeout=30000)
        assert await pg.inner_text("#finishMsg") == "You are out of AI pictures. Get more to keep going. Colors, floors and your price still work."
        assert await pg.evaluate("['payTitle', 'payWhy', 'payPrice', 'payWhat', 'payGo'].map((id) => document.getElementById(id).textContent)") == [
            "Get more AI pictures", "You have used your AI pictures. Colors and floors still change for free.", "$9", "15 AI pictures and 3 rooms", "Continue to payment"]
        assert await pg.locator("#payTest").is_visible() and await pg.inner_text("#payTest") == "Test mode. No real money is taken."
        got = await pg.evaluate("document.getElementById('payKeep').textContent"); assert got == "The room you are in is saved to My projects first, so it is open when you come back. ", got
        got = await pg.evaluate("[S.busy, tags().length, Acct.kept(), document.documentElement.classList.contains('popping')]"); assert got == [False, 1, False, True], got      # the change they made is still waiting
        await shot(pg, "pay-1-out-of-pictures")
        # it closes like any pop-up, and nothing was bought or saved by looking
        await pg.keyboard.press("Escape"); assert not await pg.locator("#payPop").is_visible() and await pg.evaluate("[Acct.kept(), document.documentElement.classList.contains('popping')]") == [False, False]
        await pg.evaluate("makeReal()"); await pg.wait_for_selector("#payPop:not([hidden])", timeout=30000)
        # on to the payment page: the room is kept first, and the page that opens is the payment service's, not ours
        posted = []; pg.on("request", lambda r: posted.append((r.url, r.post_data or "")) if r.method == "POST" and "/api/account/pay/" in r.url else None)
        await pg.tap("#payGo"); await pg.wait_for_url("**/standin/pay/cs_test_*", timeout=60000)
        assert len(posted) == 1 and posted[0][0].endswith("/api/account/pay/start") and '"what":"pack"' in posted[0][1] and '"back":{"p":' in posted[0][1] and "pia" not in posted[0][1]
        assert await pg.inner_text("#total") == "$9.00"
        await shot(pg, "pay-2-stand-in-payment-page")
        # paid: back on the app, the server asks the payment service, the pack is added and the room is open again as it was
        await pg.click("#pay"); await pg.wait_for_function("typeof Acct === 'object' && Acct.ready")
        await toast(pg, "Payment received. 15 AI pictures and 3 rooms were added.", 60000)
        assert pg.url == BASE                                                                   # the address no longer says which payment
        assert await pg.evaluate("[!document.getElementById('stage').hidden, Acct.kept(), !!S.pic.baked, tags().length, S.paint.walls, V.filter((v) => !v.first).length]") == [True, True, True, 1, "#2F4058", 1]
        f = await pg.evaluate("Acct.allowance()"); assert (f["rooms"], f["pictures"], f["pack"]) == ([1, 1], [1, 1], [3, 15]), f
        await shot(pg, "pay-3-back-in-the-room")
        # and the picture they wanted is made now, out of the pack
        await pg.evaluate("makeReal()"); await pg.wait_for_function("!S.busy && tags().length === 0 && V.filter((v) => !v.first).length === 2", timeout=90000)
        assert (await pg.evaluate("Acct.allowance()"))["pack"] == [3, 14] and not await pg.locator("#payPop").is_visible()
        # My projects says what is left, with the way to more beside it
        await pg.tap("#tabBar [data-tab=versions]"); await pg.tap("#versionsCard .myprojects"); await pg.wait_for_selector("#acctFree:not([hidden])")
        assert await pg.inner_text("#acctFree") == "You have 14 AI pictures and 3 rooms left." and await pg.locator("#acctMore").is_visible()
        await shot(pg, "pay-4-what-is-left")
        await pg.tap("#acctMore"); await pg.wait_for_selector("#payPop:not([hidden])")
        assert not await pg.locator("#acctPop").is_visible() and await pg.evaluate("['payTitle', 'payWhy'].map((id) => document.getElementById(id).textContent)") == ["Get more rooms and AI pictures", "You have 14 AI pictures and 3 rooms left."]
        # to the payment page and back without paying: nothing is added, the payment page is closed for good, and the room is open again
        await pg.tap("#payGo"); await pg.wait_for_url("**/standin/pay/cs_test_*", timeout=60000); closed = pg.url
        await pg.click("#back"); await pg.wait_for_function("typeof Acct === 'object' && Acct.ready"); await toast(pg, "No payment was made.", 60000)
        assert pg.url == BASE and await pg.evaluate("[!document.getElementById('stage').hidden, Acct.kept(), V.filter((v) => !v.first).length]") == [True, True, 2]
        assert (await pg.evaluate("Acct.allowance()"))["pack"] == [3, 14] and (await ctx.request.get(closed)).status == 410
        # a room added to the project comes out of the pack once the free one is used
        await pg.tap("#tabBar [data-tab=change]")
        await pg.tap("#roomRow .roomchip.add"); await pg.wait_for_selector("#roomPop:not([hidden])")
        await pg.set_input_files("#roomFile", ROOM); await pg.wait_for_selector("#roomThumb:not([hidden])")
        assert not await pg.is_checked("#roomConsent") and await pg.locator("#roomGo").is_disabled()      # the page was read again on the way back: the yes to sending a photo is asked for again
        await pg.check("#roomConsent"); await pg.tap("#roomGo")
        await pg.wait_for_function("document.getElementById('waitSheet').hidden && Acct.kept() && Acct.projects[0] && Acct.projects[0].rooms.length === 2 && Acct.projects[0].rooms.every((r) => r.whole)", timeout=90000)
        await pg.wait_for_function("S.pic.emptying === 'ready' && S.pic.emptied === true && typeof S.scan === 'object' && !!S.scan", timeout=60000)      # its furniture-free picture and its size came with it
        f = await pg.evaluate("Acct.allowance()"); assert (f["rooms"], f["pack"]) == ([1, 1], [2, 14]), f
        assert errs == [], errs
        await ctx.close()

        # someone who has bought nothing, at the room limit: the way to add a room offers the pack, and so does a new project
        ctx2 = await b.new_context(viewport={"width": 1280, "height": 800}); pg = await ctx2.new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
        await pg.goto(BASE); await pg.wait_for_function("Acct.ready && Acct.free && Acct.free.on")
        await pg.evaluate("Acct.open()"); await pg.wait_for_selector("#acctPop:not([hidden])")
        await pg.evaluate("Acct.withGoogle({ credential: 'test:sol@example.com' })"); await pg.wait_for_selector("#acctKind:not([hidden])"); await pg.click("#acctKind [data-kind=home]")
        await pg.wait_for_function("Acct.user && document.getElementById('code').value.length > 30"); await pg.click("#acctClose")
        await open_room(pg)
        await pg.evaluate("Acct.save()"); await pg.wait_for_function("Acct.kept()", timeout=30000)
        await pg.click("#roomTabs .roomchip.add"); await pg.wait_for_selector("#payPop:not([hidden])", timeout=15000)
        assert not await pg.locator("#roomPop").is_visible() and await pg.evaluate("['payTitle', 'payWhy'].map((id) => document.getElementById(id).textContent)") == ["Get more rooms", "You have used your rooms. The rooms you have opened still work."]
        await shot(pg, "pay-5-out-of-rooms-computer")
        await pg.click("#payClose"); assert not await pg.locator("#payPop").is_visible()
        await pg.evaluate("Acct.open()"); await pg.wait_for_selector("#acctFree:not([hidden])")
        assert await pg.inner_text("#acctFree") == "You have 1 AI picture and 0 rooms left."
        await pg.click("#projNew"); await pg.wait_for_selector("#payPop:not([hidden])", timeout=15000)
        assert not await pg.locator("#acctPop").is_visible() and not await pg.locator("#roomPop").is_visible() and await pg.inner_text("#payTitle") == "Get more rooms"
        # someone who typed the access code (the owner, a tester) is never counted, so is never offered anything
        await pg.click("#payClose"); await pg.evaluate("(() => { const c = document.getElementById('code'); c.value = 'local-test-access-code-000000'; c.dataset.typed = '1'; })()")
        assert (await pg.evaluate("Acct.allowance()"))["who"] == "code"
        await pg.evaluate("Acct.open()"); await pg.wait_for_timeout(900); assert not await pg.locator("#acctFree").is_visible() and not await pg.locator("#acctMore").is_visible()
        assert errs == [], errs
        # the owner page says what has been sold, in counts and sums (V61)
        ad = await (await b.new_context(viewport={"width": 1100, "height": 800})).new_page(); ad.on("pageerror", lambda e: errs.append(str(e)))
        await ad.goto(BASE + "admin.html"); await ad.fill("#password", "local-owner-password"); await ad.click("#gateForm button"); await ad.wait_for_selector("#payLine:not([hidden])", timeout=20000)
        line = await ad.inner_text("#payLine")
        assert line == ("Buying is ON with test money. Packs sold: 1 ($9). Monthly plans: 0 on now, 0 ended; 0 first months paid ($0). Taken in on the payment pages: $9. "
                        "Payment pages not finished: 1. Bought as packs and not used yet: 14 AI pictures and 2 rooms. Renewals and refunds are in Stripe."), line
        if SHOTS:
            await ad.screenshot(path=os.path.join(SHOTS, "pay-6-owner-page.png"))
        assert errs == [], errs
        await b.close()
    print("buying: ok")

asyncio.run(main())
