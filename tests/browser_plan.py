"""The monthly plan (V60) in a real browser: the second choice in the pay pop-up, starting it on the payment page (a
stand-in: no key, no card), what My projects says, and cancelling on the page for managing a plan (a stand-in too).
Against the local stand-in server started as for tests/browser_pay.py:

    PAY=on FREE_USE=on FREE_ROOMS_ACCOUNT=1 FREE_PICTURES_ACCOUNT=1 python tests/run_local.py &
    python tests/browser_plan.py [folder for screenshots]
"""
import asyncio, os, re, sys
from playwright.async_api import async_playwright

BASE = "http://localhost:8765/"
ROOM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "room.jpg")
SHOTS = sys.argv[1] if len(sys.argv) > 1 else ""


async def shot(pg, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True); await pg.wait_for_timeout(450); await pg.screenshot(path=os.path.join(SHOTS, name + ".png"))


async def toast(pg, pattern, timeout=60000):
    await pg.wait_for_function("(p) => document.getElementById('toast').classList.contains('on') && new RegExp(p).test(document.getElementById('toast').textContent)", arg=pattern, timeout=timeout)
    return await pg.evaluate("document.getElementById('toast').textContent")


async def sign_in(pg, email, tap=True):
    await pg.evaluate("Acct.open()"); await pg.wait_for_selector("#acctPop:not([hidden])")
    await pg.evaluate("(e) => Acct.withGoogle({ credential: 'test:' + e })", email); await pg.wait_for_selector("#acctKind:not([hidden])"); await pg.click("#acctKind [data-kind=home]")
    await pg.wait_for_function("Acct.user && document.getElementById('code').value.length > 30"); await pg.click("#acctClose")


async def open_room(pg):
    await pg.set_input_files("#library", ROOM); await pg.wait_for_selector("#setup:not([hidden])"); await pg.check("#consent")
    await pg.click("#buildBtn"); await pg.wait_for_selector("#stage:not([hidden])", timeout=60000)
    await pg.wait_for_function("S.pic && S.pic.emptying === 'ready' && S.pic.emptied === true && typeof S.scan === 'object' && !!S.scan", timeout=60000)


async def my_projects(pg):
    await pg.tap("#tabBar [data-tab=versions]"); await pg.tap("#versionsCard .myprojects"); await pg.wait_for_selector("#acctFree:not([hidden])")


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        ctx = await b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True); pg = await ctx.new_page(); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        await pg.goto(BASE); await pg.wait_for_function("Acct.ready && Acct.free && Acct.free.on")
        assert await pg.evaluate("Acct.free.pay.plan") == {"cents": 1500, "pictures": 30, "rooms": 6}
        await sign_in(pg, "ana@example.com"); await open_room(pg)
        await pg.evaluate("say('add a tall plant by the window')"); await pg.wait_for_function("S.pic.baked && !S.busy", timeout=90000)      # the one free AI picture
        # out of AI pictures: the pop-up now has two choices, the pack first and chosen, the monthly plan second
        await pg.evaluate("(() => { setPaint('walls', '#2F4058'); renderAll(); })()")
        await pg.evaluate("makeReal()"); await pg.wait_for_selector("#payPop:not([hidden])", timeout=30000)
        assert await pg.locator("#payPack").is_visible() and await pg.locator("#payPlan").is_visible() and not await pg.locator("#payHave").is_visible()
        assert await pg.evaluate("['payPrice', 'payWhat', 'planPrice', 'planWhat'].map((id) => document.getElementById(id).textContent)") == ["$9", "15 AI pictures and 3 rooms", "$15", "30 AI pictures and 6 rooms each month"]
        assert await pg.evaluate("[document.getElementById('payChoices').classList.contains('solo'), document.getElementById('payPack').getAttribute('aria-checked'), document.getElementById('payPlan').getAttribute('aria-checked')]") == [False, "true", "false"]
        above = await pg.evaluate("document.getElementById('payPack').getBoundingClientRect().bottom <= document.getElementById('payPlan').getBoundingClientRect().top"); assert above      # on a phone one under the other
        await shot(pg, "plan-1-two-choices")
        await pg.tap("#payPlan")
        assert await pg.evaluate("[document.getElementById('payPack').getAttribute('aria-checked'), document.getElementById('payPlan').getAttribute('aria-checked')]") == ["false", "true"]
        await pg.tap("#payPack"); await pg.tap("#payPlan"); await shot(pg, "plan-2-plan-chosen")
        # on to the payment page for the plan; paid; back in the same room with the plan on
        posted = []; pg.on("request", lambda r: posted.append((r.url, r.post_data or "")) if r.method == "POST" and "/api/account/pay/" in r.url else None)
        await pg.tap("#payGo"); await pg.wait_for_url("**/standin/pay/cs_test_*", timeout=60000)
        assert len(posted) == 1 and posted[0][0].endswith("/api/account/pay/start") and '"what":"plan"' in posted[0][1] and "ana" not in posted[0][1]
        assert await pg.inner_text("#total") == "$15.00"
        await pg.click("#pay"); await pg.wait_for_function("typeof Acct === 'object' && Acct.ready")
        assert await toast(pg, "^Your monthly plan has started") == "Your monthly plan has started: 30 AI pictures and 6 rooms each month."
        assert pg.url == BASE and await pg.evaluate("[!document.getElementById('stage').hidden, Acct.kept(), tags().length, S.paint.walls]") == [True, True, 1, "#2F4058"]
        f = await pg.evaluate("Acct.allowance()"); assert f["plan"]["state"] == "on" and f["plan"]["pictures"] == [30, 30] and f["plan"]["rooms"] == [6, 6] and f["pack"] == [0, 0], f
        # the picture they wanted comes out of the month's
        await pg.evaluate("makeReal()"); await pg.wait_for_function("!S.busy && tags().length === 0 && V.filter((v) => !v.first).length === 2", timeout=90000)
        assert (await pg.evaluate("Acct.allowance()"))["plan"]["pictures"] == [29, 30]
        # My projects: what is left in all, the plan's own line, and the way to Stripe's page for it
        await my_projects(pg)
        assert await pg.inner_text("#acctFree") == "You have 29 AI pictures and 6 rooms left."
        line = await pg.inner_text("#acctPlan"); assert re.fullmatch(r"Monthly plan: 29 of 30 AI pictures and 6 of 6 rooms left this month\. Renews [A-Z][a-z]{2} \d{1,2}\.", line), line
        assert await pg.locator("#acctManage").is_visible() and await pg.inner_text("#acctManage") == "Manage plan"
        await shot(pg, "plan-3-my-projects")
        # Get more, for someone on the plan: the pack only, as a top-up
        await pg.tap("#acctMore"); await pg.wait_for_selector("#payPop:not([hidden])")
        assert not await pg.locator("#payPlan").is_visible() and await pg.evaluate("document.getElementById('payChoices').classList.contains('solo')")
        assert await pg.inner_text("#payHave") == "You are on the monthly plan. A pack is used once this month’s are gone."
        await pg.tap("#payClose")
        # Manage plan: Stripe's page (the stand-in); they cancel there and come back to the same room, and the app says the plan ends with the month
        await my_projects(pg); await pg.tap("#acctManage"); await pg.wait_for_url("**/standin/plan/bps_*", timeout=60000)
        assert posted[-1][0].endswith("/api/account/pay/manage") and '"back":{"p":' in posted[-1][1]
        assert await pg.inner_text("#state") == "Your plan renews each month."
        await pg.click("#cancel"); await pg.wait_for_selector("#keep"); assert await pg.inner_text("#state") == "Your plan ends with this month."
        await shot(pg, "plan-4-stand-in-manage-page")
        await pg.click("#back"); await pg.wait_for_function("typeof Acct === 'object' && Acct.ready")
        said = await toast(pg, "^Your monthly plan ends"); assert re.fullmatch(r"Your monthly plan ends [A-Z][a-z]{2} \d{1,2}\. This month’s are yours until then\.", said), said
        assert pg.url == BASE and await pg.evaluate("[!document.getElementById('stage').hidden, Acct.kept(), V.filter((v) => !v.first).length]") == [True, True, 2]
        await my_projects(pg)
        line = await pg.inner_text("#acctPlan"); assert re.fullmatch(r"Monthly plan: 29 of 30 AI pictures and 6 of 6 rooms left this month\. Ends [A-Z][a-z]{2} \d{1,2}\.", line), line
        await shot(pg, "plan-5-ending")
        # they change their mind there: it renews again
        await pg.tap("#acctManage"); await pg.wait_for_url("**/standin/plan/bps_*", timeout=60000); await pg.click("#keep"); await pg.wait_for_selector("#cancel"); await pg.click("#back")
        await pg.wait_for_function("typeof Acct === 'object' && Acct.ready")
        said = await toast(pg, "^Your monthly plan is on"); assert re.fullmatch(r"Your monthly plan is on\. It renews [A-Z][a-z]{2} \d{1,2}\.", said), said
        assert errs == [], errs
        await ctx.close()

        # on a computer the two choices stand side by side
        ctx2 = await b.new_context(viewport={"width": 1280, "height": 800}); pg = await ctx2.new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
        await pg.goto(BASE); await pg.wait_for_function("Acct.ready && Acct.free && Acct.free.on")
        await sign_in(pg, "sol@example.com"); await open_room(pg)
        await pg.evaluate("Acct.save()"); await pg.wait_for_function("Acct.kept()", timeout=30000)
        await pg.click("#roomTabs .roomchip.add"); await pg.wait_for_selector("#payPop:not([hidden])", timeout=15000)
        side = await pg.evaluate("(() => { const a = document.getElementById('payPack').getBoundingClientRect(), b = document.getElementById('payPlan').getBoundingClientRect(); return a.right <= b.left && Math.abs(a.top - b.top) < 1 && Math.abs(a.height - b.height) < 1; })()"); assert side
        await pg.click("#payPlan"); await shot(pg, "plan-6-computer")
        await pg.keyboard.press("Escape"); assert not await pg.locator("#payPop").is_visible()
        assert errs == [], errs
        await b.close()
    print("monthly plan: ok")

asyncio.run(main())
