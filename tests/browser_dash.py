"""A business account's dashboard (V56), in a real browser, against the local stand-in server (tests/run_local.py,
where Google is stood in for: the "signed note" is test:<email>). It stands where the door does: what needs the
business, a few numbers, its proposals (each can be marked won or lost) and its projects, with the way to a new
estimate. A visitor and a home account keep the door. Nothing on it asks an AI for anything.

    python tests/run_local.py &        then        python tests/browser_dash.py [folder for screenshots]
"""
import asyncio, datetime, math, os, sys, tempfile
from playwright.async_api import async_playwright

BASE = "http://localhost:8765/"; CODE = "local-test-access-code-000000"
ROOM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "room.jpg")
SHOTS = sys.argv[1] if len(sys.argv) > 1 else ""
GOOGLE = "Acct.withGoogle({ credential: 'test:%s' })"
STANDARD = {"wall": 1.2, "ceil": 1, "baseboard": 1.75, "casing": 40, "door": 65, "setup": 130, "gallon": 55, "wood": 11.5, "oldCarpet": 1.15, "furniture": 100}
half = lambda x: int(math.floor(x + 0.5))
cash = lambda n: "$" + format(int(n), ",")
TODAY = datetime.date.today().strftime("%b ") + str(datetime.date.today().day)
DOOR = "[...document.querySelectorAll('#intro > :not(#dash)')].filter((e) => e.offsetParent !== null).map((e) => e.id || e.tagName)"
NEEDS = "[...document.querySelectorAll('#needList .need')].map((n) => [n.querySelector('strong').textContent, n.querySelector('small').textContent, [...n.querySelectorAll('.chip')].map((c) => c.textContent)])"
TILES = "[...document.querySelectorAll('#dashNums .dnum')].map((t) => [...t.children].map((c) => c.textContent))"
TABS = "[...document.querySelectorAll('#dashTabs .chip')].map((c) => c.textContent + (c.getAttribute('aria-pressed') === 'true' ? '*' : ''))"
CARDS = "[...document.querySelectorAll('#dashProps .req.prop')].map((c) => [c.querySelector('strong').textContent, c.querySelector('em').textContent, c.querySelector('.reqline b').textContent, c.querySelector('.reqmark span').textContent, [...c.querySelectorAll('.reqmark .chip')].map((b) => b.textContent)])"
PROJS = "[...document.querySelectorAll('#dashProjs .dproj')].map((r) => [r.tagName, r.querySelector('strong').textContent, r.querySelector('small').textContent])"
SEEN = "document.documentElement.classList.contains('prodash') && document.getElementById('dash').offsetParent !== null"


async def shot(pg, name, full=False):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True); await pg.wait_for_timeout(450); await pg.screenshot(path=os.path.join(SHOTS, name + ".png"), full_page=full)


async def toast(pg, text):
    await pg.wait_for_function("document.getElementById('toast').classList.contains('on') && document.getElementById('toast').textContent.includes(%r)" % text, timeout=30000)


async def see_price(pg, answers):
    await pg.evaluate("document.getElementById('priceBtn').click()")
    for _ in range(8):
        await pg.wait_for_function("S.step === 'price' || (S.step === 'ask' && !!document.getElementById('askList').dataset.q)")
        if await pg.evaluate("S.step") == "price": break
        q = await pg.evaluate("document.getElementById('askList').dataset.q")
        if q in answers: await pg.locator("#askList [data-value='%s']" % answers[q]).click()
        else: await pg.click("#askGo")
        await pg.wait_for_timeout(500)
    await pg.wait_for_function("S.step === 'price'")


async def leave(pg):
    """Out of the room by its back arrow (a second tap confirms), to whatever stands at the door."""
    if await pg.evaluate("S.step") != "design": await pg.evaluate("goStep('design')"); await pg.wait_for_timeout(300)
    await pg.evaluate("document.getElementById('againBtn').click()"); await pg.wait_for_timeout(300)
    await pg.evaluate("document.getElementById('againBtn').click()")
    await pg.wait_for_function("!document.getElementById('intro').hidden", timeout=60000); await pg.wait_for_timeout(300)


def room_price(r=STANDARD, size=(14, 12, 8, 2, 1)):
    """The test room at the standard rates: walls, ceiling, trim and doors painted, paint supplied, furniture moved by the crew, hardwood over old carpet."""
    L, W, H, D, V = size; P = 2 * (L + W); a = max(0, P * H - D * 20 - V * 13.5); A, C, T = half(a), half(L * W), half(max(0, P - D * 3))
    gallons = math.ceil(a * 2 * 1.1 / 350) + math.ceil(L * W * 2 * 1.1 / 350) + 1
    return sum(half(x) for x in (A * r["wall"], C * r["ceil"], T * r["baseboard"], (D + V) * r["casing"], D * r["door"], r["setup"], gallons * r["gallon"], r["furniture"], C * r["wood"], C * r["oldCarpet"]))


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        ctx = await b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True); await ctx.grant_permissions(["clipboard-read", "clipboard-write"])
        pg = await ctx.new_page(); errs = []; asked = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("request", lambda r: asked.append(r.method + " " + r.url.split("/api/", 1)[1].split("?")[0]) if "/api/" in r.url and "/api/account/" not in r.url else None)

        # ---- a visitor, then a home account: the door, as it was
        await pg.goto(BASE); await pg.wait_for_function("Acct.ready && Acct.arrived && typeof proHook === 'object' && !!proHook")
        door = await pg.evaluate(DOOR); assert "startBtn" in door and "hero" in door and not await pg.evaluate(SEEN), door
        await pg.tap("#acctBtn"); await pg.wait_for_selector("#acctPop:not([hidden])"); await pg.evaluate(GOOGLE % "holly@example.com")
        await pg.wait_for_selector("#acctKind:not([hidden])"); await pg.tap("#acctKind [data-kind=home]"); await pg.wait_for_function("Acct.user && Acct.user.kind === 'home'"); await pg.tap("#acctClose")
        assert await pg.evaluate(DOOR) == door and not await pg.evaluate(SEEN) and await pg.evaluate("localStorage.getItem('hqPro')") is None
        await shot(pg, "dash-0-home-account-door")
        await pg.evaluate("Acct.open()"); await pg.tap("#signOut"); await toast(pg, "Signed out.")

        # ---- a business account: the dashboard stands where the door does. Nothing in it yet, and it says what to do first.
        await pg.tap("#acctBtn"); await pg.wait_for_selector("#acctPop:not([hidden])"); await pg.evaluate(GOOGLE % "pat@example.com")
        await pg.wait_for_selector("#acctKind:not([hidden])"); await pg.tap("#acctKind [data-kind=pro]"); await pg.wait_for_function("Acct.user && Acct.user.kind === 'pro'"); await pg.tap("#acctClose")
        await pg.wait_for_function(SEEN); assert await pg.evaluate(DOOR) == [] and await pg.evaluate("localStorage.getItem('hqPro')") == "1"
        assert await pg.inner_text("#dashName") == "Your business" and await pg.inner_text("#dashNew") == "New estimate"
        assert await pg.evaluate(NEEDS) == [["Add your business details", "Your name and a phone or email go at the top of every proposal.", ["My business"]]]
        assert await pg.evaluate(TILES) == [["Out", "$0", "0 proposals"], ["Opened", "0", "by customers"], ["Won", "$0", "last 30 days"]]
        assert not await pg.locator("#dashTabs").is_visible() and await pg.inner_text("#dashNoProps") == "No proposals yet. Price a room, then tap Send a proposal."
        assert await pg.inner_text("#dashNoProjs") == "No projects yet. Tap New estimate to start with a photo of the room." and not await pg.locator("#dashAllProjs").is_visible() and not await pg.locator("#dashProjs").is_visible()
        assert await pg.evaluate("document.documentElement.scrollWidth <= innerWidth") and all(h >= 36 for h in await pg.evaluate("[...document.querySelectorAll('#dash button, #dash a.chip')].filter((e) => e.offsetParent).map((e) => e.getBoundingClientRect().height)"))
        order = await pg.evaluate("['dashNeeds', 'dashNums', 'dashPropsBox', 'dashProjsBox'].map((id) => Math.round(document.getElementById(id).getBoundingClientRect().top))"); assert order == sorted(order) and len(set(order)) == 4, order
        await shot(pg, "dash-1-new-business", full=True)
        # its details, from the first thing that needs it; then the name is on the dashboard and nothing waits
        await pg.locator("#needList .chip").tap(); await pg.wait_for_selector("#bizPop:not([hidden])"); await pg.fill("#bizName", "Cedar Lane Painting"); await pg.fill("#bizPhone", "609 555 0110"); await pg.tap("#bizSave")
        await pg.wait_for_function("document.getElementById('dashName').textContent === 'Cedar Lane Painting'"); assert await pg.evaluate(NEEDS) == [] and await pg.inner_text("#needNone") == "Nothing needs you right now."
        await pg.tap("#dashRates"); await pg.wait_for_selector("#ratesPop:not([hidden])"); await pg.keyboard.press("Escape"); assert not await pg.locator("#ratesPop").is_visible()
        await pg.tap("#dashBiz"); await pg.wait_for_selector("#bizPop:not([hidden])"); assert await pg.input_value("#bizName") == "Cedar Lane Painting"; await pg.tap("#bizClose")

        # ---- New estimate: the photo, as from the door. A file that is no picture says so on the dashboard. Back from the photo is the dashboard.
        note = os.path.join(tempfile.mkdtemp(), "notes.txt"); open(note, "w").write("not a picture")
        async with pg.expect_file_chooser() as fc: await pg.tap("#dashNew")
        await (await fc.value).set_files(note); await pg.wait_for_selector("#doorMsg:not([hidden])")
        assert await pg.locator("#doorMsg").is_visible() and await pg.inner_text("#doorMsg") == "That file is not a picture." and await pg.evaluate(SEEN)
        async with pg.expect_file_chooser() as fc: await pg.tap("#dashNew")
        await (await fc.value).set_files(ROOM); await pg.wait_for_selector("#setup:not([hidden])")
        assert not await pg.locator("#dash").is_visible() and await pg.evaluate("document.getElementById('intro').hidden")
        await pg.tap("#backDoor"); await pg.wait_for_function(SEEN)
        await pg.set_input_files("#library", ROOM); await pg.wait_for_selector("#setup:not([hidden])"); await pg.fill("#code", CODE); await pg.check("#consent"); await pg.click("#buildBtn")
        await pg.wait_for_selector("#stage:not([hidden])", timeout=60000); await pg.wait_for_function("S.pic && S.pic.emptying === 'ready' && !!S.scan && S.scan !== 'running'", timeout=60000); await pg.wait_for_timeout(500)
        assert not await pg.locator("#dash").is_visible()
        await pg.evaluate("(() => { setPaint('walls', '#B9C4A7'); setPaint(7, '#F4F1EA'); setPaint(8, '#FFFFFF'); setPaint(9, '#FFFFFF'); setFloor('natural'); renderAll(); })()")
        await see_price(pg, {"supply": "pro", "old": "carpet", "stairs": "0", "move": "pro"}); price = room_price()
        assert await pg.evaluate("proHook.total(priced())") == price
        await pg.locator("#proSend").click(); await pg.wait_for_selector("#propPop:not([hidden])", timeout=60000); await pg.wait_for_timeout(300)
        await pg.fill("#propCustomer", "Dana Rivera"); await pg.locator("#propGo").click(); await pg.wait_for_selector("#propDone:not([hidden])", timeout=30000)
        link = await pg.input_value("#propLink"); token = link.split("#")[1]; await pg.tap("#propClose")
        pid = await pg.evaluate("Acct.saved.id"); first = await pg.evaluate("Acct.saved.room"); name = await pg.evaluate("Acct.projects[0].name")
        asked.clear(); await leave(pg)

        # ---- back at the dashboard: the project with its price, the proposal out, and nothing that needs the business yet
        await pg.wait_for_function(SEEN); assert await pg.evaluate(DOOR) == []
        assert await pg.evaluate(PROJS) == [["BUTTON", name, "%s · 1 proposal · Saved %s" % (cash(price), TODAY)]], await pg.evaluate(PROJS)
        assert await pg.evaluate(TILES) == [["Out", cash(price), "1 proposal"], ["Opened", "0 of 1", "by customers"], ["Won", "$0", "last 30 days"]]
        assert await pg.evaluate(TABS) == ["Open 1*", "Won", "Lost", "All 1"] and await pg.evaluate(CARDS) == [["Proposal for Dana Rivera", "Not opened yet", cash(price), "Did you get the job?", ["Won", "Lost"]]]
        assert await pg.evaluate(NEEDS) == [] and await pg.inner_text("#dashAllProjs") == "Manage projects" and await pg.evaluate("document.documentElement.scrollWidth <= innerWidth")
        # the customer opens the link on their own phone: read again, the dashboard says so, first of all
        theirs = await b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True); cust = await theirs.new_page()
        await cust.goto(link); await cust.wait_for_selector("#open:not([hidden])")
        await pg.evaluate("Acct.refresh()"); await pg.wait_for_function("Acct.proposals[0].opens === 1")
        assert await pg.evaluate(NEEDS) == [["Dana Rivera opened your proposal", "Once, on %s. A good time to follow up." % TODAY, ["Won", "Lost", "Open it"]]]
        assert (await pg.evaluate(TILES))[1] == ["Opened", "1 of 1", "by customers"] and await pg.get_attribute("#needList a.chip", "href") == link
        await shot(pg, "dash-2-customer-opened", full=True)

        # ---- won, from what needs you: it leaves that list, the numbers move, and the card says so with a way back
        await pg.locator("#needList .chip", has_text="Won").tap(); await pg.wait_for_function("Acct.proposals[0].outcome === 'won'")
        assert await pg.evaluate(NEEDS) == [] and await pg.evaluate(TILES) == [["Out", "$0", "0 proposals"], ["Opened", "0", "by customers"], ["Won", cash(price), "1 job in 30 days"]]
        assert await pg.evaluate(TABS) == ["Open*", "Won 1", "Lost", "All 1"] and await pg.evaluate(CARDS) == [] and await pg.inner_text("#dashNoProps") == "No proposal is waiting on a customer."
        await pg.locator("#dashTabs [data-tab=won]").tap()
        assert await pg.evaluate(CARDS) == [["Proposal for Dana Rivera", "Won", cash(price), "You got this job.", ["Undo"]]] and await pg.evaluate("document.querySelector('#dashProps .req').classList.contains('won')")
        assert (await pg.inner_text("#dashProps .reqline small")) == "Marked on %s, opened once" % TODAY
        await shot(pg, "dash-3-won", full=True)
        await cust.reload(); await cust.wait_for_selector("#open:not([hidden])"); assert "Won" not in await cust.inner_text("body") and "won" not in (await cust.inner_text("body")).lower()      # the customer's page is as it was
        await pg.locator("#dashProps .reqmark .chip").tap(); await pg.wait_for_function("Acct.proposals[0].outcome === null")
        assert await pg.evaluate(TABS) == ["Open 1", "Won*", "Lost", "All 1"] and await pg.inner_text("#dashNoProps") == "None marked won yet."
        await pg.locator("#dashTabs [data-tab=open]").tap(); await pg.locator("#dashProps .reqmark .chip", has_text="Lost").tap(); await pg.wait_for_function("Acct.proposals[0].outcome === 'lost'")
        await pg.locator("#dashTabs [data-tab=lost]").tap()
        assert await pg.evaluate(CARDS) == [["Proposal for Dana Rivera", "Lost", cash(price), "This one went elsewhere.", ["Undo"]]] and await pg.evaluate("document.querySelector('#dashProps .req').classList.contains('lost')")
        assert (await pg.evaluate(TILES))[2] == ["Won", "$0", "last 30 days"]
        await pg.locator("#dashProps .reqmark .chip").tap(); await pg.wait_for_function("Acct.proposals[0].outcome === null"); await pg.locator("#dashTabs [data-tab=open]").tap()

        # ---- the other things that can need the business, each in its own words (the dates are moved by hand: the page only reads them)
        ago = lambda days: "new Date(Date.now() - %d * 864e5).toISOString()" % days
        await pg.evaluate("(() => { const q = Acct.proposals[0]; q.opens = 0; q.made = %s; proHook.dash(); })()" % ago(4))
        made = await pg.evaluate("new Date(Acct.proposals[0].made).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })")
        assert await pg.evaluate(NEEDS) == [["Dana Rivera has not opened your proposal", "Made on %s. Send the link again?" % made, ["Copy the link", "Open it"]]]
        await pg.locator("#needList .chip", has_text="Copy the link").tap(); await toast(pg, "The link is copied."); assert await pg.evaluate("navigator.clipboard.readText()") == link
        await pg.evaluate("(() => { const q = Acct.proposals[0]; q.good_until = %s; proHook.dash(); })()" % ago(-2))
        until = await pg.evaluate("new Date(Acct.proposals[0].good_until).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })")
        assert await pg.evaluate(NEEDS) == [["The price for Dana Rivera runs out soon", "Not opened yet. The price is good until %s." % until, ["Copy the link", "Open it"]]]
        await pg.evaluate("(() => { const q = Acct.proposals[0]; q.opens = 3; q.opened = %s; q.last_open = %s; proHook.dash(); })()" % (ago(2), ago(1)))
        last = await pg.evaluate("new Date(Acct.proposals[0].last_open).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })")
        assert await pg.evaluate(NEEDS) == [["Dana Rivera opened your proposal", "3 times, last on %s. The price is good until %s." % (last, until), ["Won", "Lost", "Open it"]]]
        await pg.evaluate("(() => { const q = Acct.proposals[0]; q.good = false; q.good_until = %s; proHook.dash(); })()" % ago(1))
        until = await pg.evaluate("new Date(Acct.proposals[0].good_until).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })")
        assert await pg.evaluate(NEEDS) == [["The price for Dana Rivera ran out", "It was good until %s. Did you get the job?" % until, ["Won", "Lost", "Open it"]]]
        await pg.evaluate("Acct.refresh()"); await pg.wait_for_function("Acct.proposals[0].good === true && Acct.proposals[0].opens === 2")      # as the server has it again

        # ---- a room with no price yet needs you: first with nothing picked, then with a question left; priced, it does not
        await pg.locator("#dashProjs .dproj").tap(); await pg.wait_for_function("!!S.pic && Acct.kept() && !document.getElementById('stage').hidden", timeout=60000)
        assert not await pg.locator("#dash").is_visible() and await pg.evaluate("Acct.saved.room") == first
        await pg.tap("#roomRow .roomchip.add"); await pg.wait_for_selector("#roomPop:not([hidden])"); await pg.fill("#roomName", "Hall"); await pg.set_input_files("#roomFile", ROOM); await pg.wait_for_selector("#roomThumb:not([hidden])")
        if await pg.locator("#roomConsent").is_visible(): await pg.check("#roomConsent")
        if await pg.locator("#roomCodeField").is_visible(): await pg.fill("#roomCode", CODE)
        await pg.tap("#roomGo")
        await pg.wait_for_function("document.getElementById('waitSheet').hidden && Acct.kept() && Acct.projects[0].rooms.length === 2 && Acct.projects[0].rooms.every((r) => r.whole)", timeout=90000)
        await pg.wait_for_function("S.pic.emptying === 'ready' && !!S.scan && S.scan !== 'running' && !S.busy", timeout=60000); hall = await pg.evaluate("Acct.saved.room")
        asked.clear(); await leave(pg); await pg.wait_for_function(SEEN)
        assert await pg.evaluate(NEEDS) == [["Dana Rivera opened your proposal", "2 times, last on %s. A good time to follow up." % TODAY, ["Won", "Lost", "Open it"]], ["Hall has no price yet", "In %s. No color or floor is picked." % name, ["Open"]]]
        assert await pg.evaluate(PROJS) == [["BUTTON", name, "2 rooms · 1 of 2 priced · 1 proposal · Saved %s" % TODAY]]
        await shot(pg, "dash-4-room-needs-a-price", full=True)
        await pg.locator("#needList .need", has_text="Hall").locator(".chip").tap(); await pg.wait_for_function("!!S.pic && Acct.kept() && Acct.saved.room === %d && !document.getElementById('stage').hidden" % hall, timeout=60000); await toast(pg, "Hall is open, as you left it.")
        await pg.evaluate("(() => { setPaint('walls', '#2F4058'); renderAll(); })()"); await leave(pg); await pg.wait_for_function(SEEN)
        assert (await pg.evaluate(NEEDS))[1] == ["Hall has no price yet", "In %s. A few questions are left before its price." % name, ["Open"]]
        await pg.locator("#needList .need", has_text="Hall").locator(".chip").tap(); await pg.wait_for_function("!!S.pic && Acct.saved && Acct.saved.room === %d && !document.getElementById('stage').hidden" % hall, timeout=60000)
        await see_price(pg, {"move": "me"}); assert await pg.evaluate("proHook.total(priced())") == 731
        await leave(pg); await pg.wait_for_function(SEEN)
        assert [n[0] for n in await pg.evaluate(NEEDS)] == ["Dana Rivera opened your proposal"]
        assert await pg.evaluate(PROJS) == [["BUTTON", name, "2 rooms · %s · 1 proposal · Saved %s" % (cash(price + 731), TODAY)]]      # every room priced: the project adds up
        assert await pg.evaluate("Acct.projects[0].rooms.map((r) => [r.summary.price, r.summary.range])") == [["set", [price, price]], ["set", [731, 731]]]
        assert not asked, asked                                                    # the dashboard, and opening kept rooms from it, asked no AI for anything

        # ---- My projects from the dashboard: the same card, with the same mark
        await pg.tap("#dashAllProjs"); await pg.wait_for_selector("#acctMine .req.prop"); assert await pg.inner_text("#acctMine .req.prop .reqmark span") == "Did you get the job?"
        await pg.locator("#acctMine .req.prop .reqmark .chip", has_text="Won").tap(); await pg.wait_for_function("Acct.proposals[0].outcome === 'won' && document.querySelector('#acctMine .req.prop em').textContent === 'Won'")
        await pg.tap("#acctClose"); assert (await pg.evaluate(TILES))[2] == ["Won", cash(price), "1 job in 30 days"] and await pg.evaluate(NEEDS) == []

        # ---- the next visit: the dashboard is there at once, before the account is read, and is filled in when it is
        gate = asyncio.Event()
        async def hold(route):
            await gate.wait(); await route.continue_()
        await pg.route("**/api/account/me", hold)
        await pg.reload(); await pg.wait_for_function("typeof proHook === 'object' && !!proHook"); await pg.wait_for_timeout(700)
        assert await pg.evaluate(SEEN) and await pg.evaluate(DOOR) == [] and await pg.inner_text("#dashName") == "Opening your dashboard" and not await pg.locator("#dashBody").is_visible() and not await pg.locator("#dashNew").is_visible()
        gate.set(); await pg.wait_for_function("Acct.arrived && document.getElementById('dashName').textContent === 'Cedar Lane Painting'"); await pg.unroute("**/api/account/me")
        assert await pg.evaluate(PROJS) == [["BUTTON", name, "2 rooms · %s · 1 proposal · Saved %s" % (cash(price + 731), TODAY)]] and await pg.evaluate(TABS) == ["Open*", "Won 1", "Lost", "All 1"]
        await pg.locator("#dashProjs .dproj").tap(); await pg.wait_for_function("!!S.pic && Acct.kept() && !document.getElementById('stage').hidden", timeout=60000)      # a kept room opens with no access code: none is needed until an AI is asked
        await leave(pg); await pg.wait_for_function(SEEN)

        # ---- on a computer: the title and buttons in one row, two columns under it
        await pg.set_viewport_size({"width": 1440, "height": 900}); await pg.wait_for_timeout(500)
        box = lambda sel: pg.evaluate("(() => { const r = document.querySelector('%s').getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top), Math.round(r.right), Math.round(r.bottom)]; })()" % sel)
        main, side, head, acts = await box(".dashmain"), await box(".dashside"), await box("#dashName"), await box("#dashNew")
        assert side[0] > main[2] and abs(main[1] - side[1]) < 4 and main[2] - main[0] > side[2] - side[0] and acts[0] > head[0] + 300 and acts[1] < main[1], (main, side, head, acts)
        assert await pg.evaluate("document.documentElement.scrollWidth <= innerWidth")
        await pg.locator("#dashTabs [data-tab=all]").click()
        await shot(pg, "dash-5-computer", full=True)

        # ---- signed out: the door again, and it is the door on the next visit too. A home account never sees the dashboard.
        await pg.evaluate("Acct.open()"); await pg.click("#signOut"); await toast(pg, "Signed out.")
        assert not await pg.evaluate(SEEN) and "startBtn" in await pg.evaluate(DOOR) and await pg.evaluate("localStorage.getItem('hqPro')") is None
        await pg.reload(); await pg.wait_for_function("Acct.ready && Acct.arrived"); assert not await pg.evaluate(SEEN) and "startBtn" in await pg.evaluate(DOOR)
        assert not errs, errs
        await b.close()
    print("dashboard: ok")

asyncio.run(main())
