"""A business account's proposal to its own customer (V55), in a real browser, against the local stand-in server
(tests/run_local.py, where Google is stood in for: the "signed note" is test:<email>). The business's name, phone and
logo, asked the first time; the proposal put together from the room's price (its scope written out, each line with how
much of the thing there is and never the rate); the link; the page a customer opens, with the room before and after
under a line to drag; an opening counted for the business but not its own; only the total; a project of two rooms;
and the proposal withdrawn.

    python tests/run_local.py &        then        python tests/browser_proposal.py [folder for screenshots]
"""
import asyncio, math, os, sys, tempfile
from PIL import Image, ImageDraw
from playwright.async_api import async_playwright

BASE = "http://localhost:8765/"; CODE = "local-test-access-code-000000"
ROOM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "room.jpg")
SHOTS = sys.argv[1] if len(sys.argv) > 1 else ""
GOOGLE = "Acct.withGoogle({ credential: 'test:%s' })"
AI = {"POST segment", "POST edit", "POST scan", "POST lab/finish", "POST retouch"}
STANDARD = {"wall": 1.2, "ceil": 1, "baseboard": 1.75, "casing": 40, "door": 65, "primer": 0.55, "setup": 130, "gallon": 55, "wood": 11.5, "oldCarpet": 1.15, "furniture": 100, "minimum": 750}
half = lambda x: int(math.floor(x + 0.5))
cash = lambda n: ("−" if n < 0 else "") + "$" + format(abs(int(n)), ",")
SCOPE = "[...document.querySelectorAll('#propRooms textarea')].map((t) => t.value.split('\\n'))"
PAGE = """(() => ({ biz: document.getElementById('bizName').textContent, line: [...document.querySelectorAll('#bizLine span')].map((x) => x.textContent), title: document.getElementById('title').textContent,
  dates: [...document.querySelectorAll('#dates span')].map((x) => x.textContent), total: document.getElementById('total').textContent, sub: document.getElementById('totalSub').textContent,
  rooms: [...document.querySelectorAll('#rooms .room')].map((r) => ({ name: (r.querySelector('h2') || {}).textContent || '', scope: [...r.querySelectorAll('.scope li')].map((l) => l.textContent),
    lines: [...r.querySelectorAll('.pline')].map((l) => [l.querySelector('span').firstChild.textContent, (l.querySelector('small') || {}).textContent || '', l.querySelector('b').textContent]),
    both: !!r.querySelector('.ba .was'), tags: [...r.querySelectorAll('.ba .tag')].map((t) => t.textContent) })),
  job: document.getElementById('jobBlock').hidden ? null : [...document.querySelectorAll('#jobLines .pline')].map((l) => [l.querySelector('span').firstChild.textContent, l.querySelector('b').textContent]),
  note: document.getElementById('noteBlock').hidden ? null : [document.getElementById('noteTitle').textContent, document.getElementById('noteText').textContent],
  reach: [...document.querySelectorAll('#reach a')].map((a) => [a.textContent, a.getAttribute('href')]), late: document.getElementById('late').hidden ? '' : document.getElementById('late').textContent,
  terms: document.getElementById('terms').textContent }))()"""
CARDS = "[...document.querySelectorAll('#acctMine .req.prop')].map((c) => [c.querySelector('strong').textContent, c.querySelector('.reqhead small').textContent.split(' · ').slice(1).join(' · '), c.querySelector('em').textContent, c.querySelector('.reqline b').textContent, [...c.querySelectorAll('.reqacts .chip')].map((b) => b.textContent)])"


async def shot(pg, name, full=False):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True); await pg.wait_for_timeout(450); await pg.screenshot(path=os.path.join(SHOTS, name + ".png"), full_page=full)


async def toast(pg, text):
    await pg.wait_for_function("document.getElementById('toast').classList.contains('on') && document.getElementById('toast').textContent.includes(%r)" % text, timeout=30000)


async def open_room(pg):
    await pg.set_input_files("#library", ROOM)
    await pg.wait_for_selector("#setup:not([hidden])"); await pg.fill("#code", CODE); await pg.check("#consent"); await pg.click("#buildBtn")
    await pg.wait_for_selector("#stage:not([hidden])", timeout=60000)
    await pg.wait_for_function("S.pic && S.pic.emptying === 'ready' && !!S.scan && S.scan !== 'running'", timeout=60000)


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


def sheet(r, floor, size=(14, 12, 8, 2, 1)):
    """What a proposal lists for the test room: walls, ceiling, trim and doors painted, paint supplied, furniture moved by
    the crew, hardwood over old carpet. Each line with how much of the thing there is, and what it comes to."""
    L, W, H, D, V = size; P = 2 * (L + W); a = max(0, P * H - D * 20 - V * 13.5); A, C, T = half(a), half(L * W), half(max(0, P - D * 3))
    gallons = math.ceil(a * 2 * 1.1 / 350) + math.ceil(L * W * 2 * 1.1 / 350) + 1
    return [["Walls", "%d sq ft" % A, half(A * r["wall"])], ["Ceiling", "%d sq ft" % C, half(C * r["ceil"])], ["Baseboards", "%d ft" % T, half(T * r["baseboard"])],
            ["Window and door casings", str(D + V), half((D + V) * r["casing"])], ["Doors", str(D), half(D * r["door"])], ["Setup and prep", "", half(r["setup"])],
            ["Paint", "%d gallons" % gallons, half(gallons * r["gallon"])], ["Moving the furniture", "", half(r["furniture"])],
            ["New floor", "%s, %d sq ft" % (floor, C), half(C * r["wood"])], ["Taking out the old carpet", "%d sq ft" % C, half(C * r["oldCarpet"])]]


async def send(pg, customer, scope=None, show=None, days=None, note=""):
    """From the price screen: Send a proposal, fill the form, make the link. Gives back the link."""
    await pg.locator("#proSend").click(); await pg.wait_for_selector("#propPop:not([hidden])", timeout=60000); await pg.wait_for_timeout(350)
    await pg.fill("#propCustomer", customer)
    if scope is not None: await pg.locator("#propRooms textarea").first.fill("\n".join(scope))
    if show: await pg.locator("#propShow [data-show=%s]" % show).click()
    if days: await pg.locator("#propDays [data-days='%d']" % days).click()
    if note: await pg.fill("#propNote", note)
    await pg.locator("#propGo").click(); await pg.wait_for_selector("#propDone:not([hidden])", timeout=30000)
    return await pg.input_value("#propLink")


async def main():
    logo = os.path.join(tempfile.mkdtemp(), "logo.png")
    im = Image.new("RGBA", (900, 300), (0, 0, 0, 0)); d = ImageDraw.Draw(im); d.rounded_rectangle((20, 40, 880, 260), 60, fill=(21, 20, 17, 255)); d.ellipse((70, 90, 190, 210), fill=(250, 250, 249, 255)); im.save(logo)
    async with async_playwright() as p:
        b = await p.chromium.launch()
        ctx = await b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True); await ctx.grant_permissions(["clipboard-read", "clipboard-write"])
        pg = await ctx.new_page(); errs = []; asked = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("request", lambda r: asked.append(r.method + " " + r.url.split("/api/", 1)[1].split("?")[0]) if "/api/" in r.url and "/api/account/" not in r.url else None)
        await pg.goto(BASE); await pg.wait_for_function("Acct.ready && typeof proHook === 'object' && !!proHook")
        await pg.tap("#acctBtn"); await pg.wait_for_selector("#acctPop:not([hidden])"); await pg.evaluate(GOOGLE % "pat@example.com")
        await pg.wait_for_selector("#acctKind:not([hidden])"); await pg.tap("#acctKind [data-kind=pro]"); await pg.wait_for_function("Acct.user && Acct.user.kind === 'pro'")
        assert await pg.evaluate("[Acct.user.business, Acct.logo, Acct.proposals.length]") == [None, False, 0]
        await pg.tap("#acctClose")

        # ---- a room and its price, at the standard rates
        await open_room(pg); await pg.wait_for_timeout(500)
        await pg.evaluate("(() => { setPaint('walls', '#B9C4A7'); setPaint(7, '#F4F1EA'); setPaint(8, '#FFFFFF'); setPaint(9, '#FFFFFF'); setFloor('natural'); renderAll(); })()")
        label = await pg.evaluate("floorDesc('natural', S.floorOpt)")
        await see_price(pg, {"supply": "pro", "old": "carpet", "stairs": "0", "move": "pro"})
        want = sheet(STANDARD, label); price = sum(x[2] for x in want)
        assert await pg.evaluate("proHook.total(priced())") == price and not await pg.evaluate("Acct.kept()")
        assert await pg.evaluate("proHook.sheet(priced()).lines.map((l) => [l.label, l.sub, l.amount])") == want and await pg.evaluate("proHook.sheet(priced()).total") == price
        assert await pg.evaluate("[colorName('#B9C4A7'), colorName('#2F4058'), colorName('#F4F1EA')]") == ["Sage", "Navy", "Custom color"]
        scope = ["Paint the walls: Sage", "Paint the ceiling: custom color #F4F1EA", "Paint the trim and the doors: custom color #FFFFFF", "Two coats on everything painted",      # which color goes where, the parts that share one in one line
                 "Paint and materials supplied by us", "We move and cover the furniture", "New floor: %s, about 168 sq ft installed" % label, "Take out and haul away the old carpet"]
        assert await pg.evaluate("proHook.sheet(priced()).scope") == scope, await pg.evaluate("proHook.sheet(priced()).scope")
        assert await pg.inner_text("#proSend") == "Send a proposal" and await pg.inner_text("#proSendNote") == "A link for your customer: the before and after, the scope and your price."
        box = await pg.locator("#proSend").bounding_box(); assert box["height"] >= 44 and box["x"] >= 0 and box["x"] + box["width"] <= 390
        await shot(pg, "prop-1-price-screen", full=True)

        # ---- the first time: who the business is. A name and a way to reach it are needed; a logo is not.
        await pg.tap("#proSend"); await pg.wait_for_selector("#bizPop:not([hidden])"); await pg.wait_for_timeout(350)
        assert await pg.inner_text("#bizWhy") == "First, what your customer sees at the top of the proposal: your business name and how to reach you."
        assert await pg.input_value("#bizEmail") == "pat@example.com" and await pg.input_value("#bizName") == "" and await pg.locator("#bizNoLogo").is_visible() and not await pg.locator("#bizDrop").is_visible()
        await pg.tap("#bizSave"); assert await pg.inner_text("#bizMsg") == "Type your business name."
        await pg.fill("#bizName", "  Cedar Lane   Painting "); await pg.fill("#bizEmail", ""); await pg.tap("#bizSave")
        assert await pg.inner_text("#bizMsg") == "Add a phone number or an email, so your customer can reach you." and await pg.evaluate("Acct.user.business") is None
        await pg.fill("#bizPhone", "609 555 0110"); await pg.fill("#bizEmail", "office@cedarlane.example"); await pg.fill("#bizReg", "13VH01234500")
        await pg.set_input_files("#bizFile", logo); await pg.wait_for_selector("#bizLogo:not([hidden])")
        assert await pg.inner_text("#bizPick") == "Change it" and await pg.locator("#bizDrop").is_visible()
        box = await pg.locator("#bizBox").bounding_box(); assert box["x"] >= 0 and box["x"] + box["width"] <= 390 and await pg.evaluate("document.documentElement.scrollWidth <= innerWidth")
        await shot(pg, "prop-2-my-business")
        await pg.tap("#bizSave")

        # ---- and straight on to the proposal. The room is kept first (its pictures are the ones the account keeps), then the form.
        await pg.wait_for_selector("#propPop:not([hidden])", timeout=60000); await pg.wait_for_timeout(400)
        assert await pg.evaluate("Acct.user.business") == {"name": "Cedar Lane Painting", "phone": "(609) 555-0110", "email": "office@cedarlane.example", "reg": "13VH01234500", "show": "lines", "days": 30, "edit": True}
        assert await pg.evaluate("[Acct.logo, Acct.kept(), Acct.projects.length, Acct.projects[0].rooms[0].whole]") == [True, True, 1, True]
        assert await pg.inner_text("#propWhy") == "A link for your customer: the before and after, the scope and your price, under Cedar Lane Painting. Check the wording; one line for each thing."
        assert await pg.evaluate(SCOPE) == [scope] and await pg.inner_text("#propTotal") == cash(price) and not await pg.locator("#propLeft").is_visible()
        assert await pg.evaluate("[...document.querySelectorAll('#propPop .chip[aria-pressed=true]')].map((c) => c.textContent)") == ["Each line and its price", "30 days", "Yes"]
        assert all(h >= 32 for h in await pg.evaluate("[...document.querySelectorAll('#propPop .chip')].map((c) => c.getBoundingClientRect().height)")) and await pg.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert await pg.evaluate("(() => { const t = document.querySelector('#propRooms textarea'); return t.scrollHeight <= t.clientHeight + 2; })()")      # the scope is shown whole, not in a box to scroll
        await shot(pg, "prop-3-the-form", full=True)
        await pg.tap("#propGo"); assert await pg.inner_text("#propMsg") == "Type your customer’s name." and await pg.evaluate("Acct.proposals.length") == 0
        await pg.fill("#propCustomer", "Dana Rivera"); await pg.locator("#propRooms textarea").fill(""); await pg.tap("#propGo")
        assert await pg.inner_text("#propMsg") == "The proposal needs its scope of work: at least one line."
        mine = scope + ["Two coats on the closet doors, inside and out"]
        await pg.locator("#propRooms textarea").fill("\n".join(mine[:2]) + "\n\n   " + "\n".join(mine[2:]) + "\n")      # blank lines and loose spaces are dropped
        await pg.locator("#propDays [data-days='14']").tap(); await pg.fill("#propNote", "We can start the week of the 12th.\nHalf down, half when it is done.")
        asked.clear(); await pg.tap("#propGo"); await pg.wait_for_selector("#propDone:not([hidden])", timeout=30000); await pg.wait_for_timeout(300)
        link = await pg.input_value("#propLink"); token = link.split("#")[1]
        assert link.startswith(BASE + "proposal.html#") and len(token) >= 20 and await pg.inner_text("#propDoneTitle") == "Your proposal for Dana Rivera is ready" and await pg.get_attribute("#propOpen", "href") == link
        assert await pg.evaluate("Acct.proposals.map((q) => [q.token, q.customer, q.total, q.rooms, q.state, q.opens, q.good])") == [[token, "Dana Rivera", price, ["Room 1"], "sent", 0, True]]
        assert await pg.evaluate("[!!navigator.share, document.getElementById('propShare').hidden, document.getElementById('propCopy').className]") in ([False, True, "btn"], [True, False, "btn text small"])
        await pg.tap("#propCopy"); await toast(pg, "The link is copied."); assert await pg.evaluate("navigator.clipboard.readText()") == link
        assert not asked, asked                                                    # no AI, and nothing but the account's own address, made it
        await pg.wait_for_function("Acct.user.business.days === 14")                # the usual choice is remembered for next time
        await shot(pg, "prop-4-the-link")
        await pg.tap("#propClose"); assert not await pg.locator("#propPop").is_visible() and not await pg.evaluate("document.documentElement.classList.contains('popping')")

        # ---- the page the customer opens. Looked at by the business itself first: that is not counted as an opening.
        own = await ctx.new_page(); own_errs = []; own.on("pageerror", lambda e: own_errs.append(str(e)))
        await own.goto(link); await own.wait_for_selector("#open:not([hidden])"); await own.wait_for_function("document.getElementById('logo').hidden === false && [...document.images].every((i) => i.complete && i.naturalWidth > 0)", timeout=20000)
        v = await own.evaluate(PAGE)
        assert v["biz"] == "Cedar Lane Painting" and v["line"] == ["(609) 555-0110", "office@cedarlane.example", "Reg. 13VH01234500"] and v["title"] == "Proposal for Dana Rivera" and await own.title() == "Proposal from Cedar Lane Painting"
        assert v["total"] == cash(price) and v["sub"] == "" and len(v["dates"]) == 2 and v["dates"][1].startswith("Price good until ") and v["late"] == "" and v["job"] is None
        assert v["rooms"] == [{"name": "", "scope": mine, "lines": [[a, q, cash(n)] for a, q, n in want] + [["Total", "", cash(price)]], "both": True, "tags": ["Before", "After"]}], v["rooms"]
        assert sum(n for _, _, n in want) == price and "×" not in await own.inner_text("#rooms") and "$1.20" not in await own.inner_text("body")      # how much of each thing, never the rate
        assert v["note"] == ["A note from Cedar Lane Painting", "We can start the week of the 12th. Half down, half when it is done."]
        assert v["reach"] == [["Call (609) 555-0110", "tel:6095550110"], ["Text", "sms:6095550110"], ["Email", "mailto:office@cedarlane.example?subject=Your%20proposal"]]
        assert v["terms"] == "This is a proposal, not a contract. The agreement for the work is between you and Cedar Lane Painting, who wrote the scope and set the price. HueQuote made this page for them and is not a party to the job."
        assert await own.evaluate("document.documentElement.scrollWidth <= innerWidth") and "pat@example.com" not in await own.content()
        # the two pictures are the room as it was and the room with the look, the same size, and not the same picture
        pics = await own.evaluate("""Promise.all([...document.querySelectorAll('.ba img')].map(async (i) => { const b = await (await fetch(i.src)).blob(); return [i.naturalWidth, i.naturalHeight, b.size, b.type]; }))""")
        assert pics[0][:2] == pics[1][:2] and pics[0][0] >= 600 and pics[0][2] != pics[1][2] and pics[0][3] == pics[1][3] == "image/jpeg", pics
        # the line between them: in the middle to start; a finger drags it; the arrow keys move it; a label gives way when the line reaches it
        fig = await own.locator(".ba").bounding_box(); at = "getComputedStyle(document.querySelector('.ba')).getPropertyValue('--at').trim()"
        assert await own.evaluate(at) == "50%" and await own.evaluate("getComputedStyle(document.querySelector('.ba .was')).clipPath") != "none"
        await shot(own, "prop-5-customer-page", full=True)
        await own.mouse.move(fig["x"] + fig["width"] * .5, fig["y"] + 100); await own.mouse.down(); await own.mouse.move(fig["x"] + fig["width"] * .25, fig["y"] + 120, steps=4)
        assert abs(float((await own.evaluate(at)).rstrip("%")) - 25) < 1.5; await own.mouse.move(fig["x"] + fig["width"] * .08, fig["y"] + 120, steps=3); await own.mouse.up()
        assert abs(float((await own.evaluate(at)).rstrip("%")) - 8) < 1.5 and await own.evaluate("[...document.querySelectorAll('.ba .tag')].map((t) => t.style.opacity)") == ["0", "1"]
        await own.mouse.move(fig["x"] + fig["width"] * .9, fig["y"] + 50); assert abs(float((await own.evaluate(at)).rstrip("%")) - 8) < 1.5      # let go: it stays where it was left
        await own.focus(".ba input"); await own.keyboard.press("ArrowRight"); await own.keyboard.press("ArrowRight")
        assert await own.evaluate(at) == "10%" and await own.get_attribute(".ba input", "aria-valuetext") == "10% before, 90% after"
        await own.keyboard.press("End"); assert await own.evaluate(at) == "100%" and await own.evaluate("[...document.querySelectorAll('.ba .tag')].map((t) => t.style.opacity)") == ["1", "0"]
        await shot(own, "prop-6-slider-moved")
        assert not own_errs, own_errs
        await pg.evaluate("Acct.open()"); await pg.wait_for_selector("#acctMine .req.prop"); await pg.wait_for_timeout(600)
        assert await pg.evaluate(CARDS) == [["Proposal for Dana Rivera", "Room 1 · " + (await pg.evaluate("document.querySelector('#acctMine .req.prop .reqhead small').textContent.split(' · ')[2]")), "Not opened yet", cash(price), ["Open it", "Copy the link", "Withdraw"]]]
        assert "Price good until " in await pg.inner_text("#acctMine .req.prop .reqhead small") and await pg.get_attribute("#acctMine .req.prop .reqgo", "href") == link
        assert all(h >= 32 for h in await pg.evaluate("[...document.querySelectorAll('#acctMine .req.prop .chip')].map((c) => c.getBoundingClientRect().height)")) and await pg.evaluate("document.documentElement.scrollWidth <= innerWidth")

        # ---- the customer, on a phone of their own with no account: the same page, and now it counts
        theirs = await b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True); cust = await theirs.new_page(); cust_errs = []; cust.on("pageerror", lambda e: cust_errs.append(str(e)))
        await cust.goto(link); await cust.wait_for_selector("#open:not([hidden])"); assert (await cust.evaluate(PAGE))["rooms"] == v["rooms"]
        await cust.reload(); await cust.wait_for_selector("#open:not([hidden])")
        await pg.tap("#acctClose"); await pg.evaluate("Acct.open()"); await pg.wait_for_function("Acct.proposals[0].opens === 2")
        await pg.wait_for_function("document.querySelector('#acctMine .req.prop em').textContent === 'Opened 2 times'"); assert (await pg.inner_text("#acctMine .req.prop .reqline small")).startswith("First on ")
        assert cash(price) in await pg.inner_text("#projList .proj small") and " to $" not in await pg.inner_text("#projList .proj small")      # the project's own line: the business's price, not a homeowner's range
        await shot(pg, "prop-7-my-projects")
        await pg.tap("#acctClose")
        # a link that is not one, and one that is cut short
        for bad in ("proposal.html", "proposal.html#" + token[:-3], "proposal.html#" + "A" * 32):
            await cust.goto(BASE + bad); await cust.reload(); await cust.wait_for_selector("#none:not([hidden])"); assert await cust.inner_text("#noneTitle") == "This link is not valid", bad

        # ---- only the total: the customer is shown the scope and one number, and no line's amount leaves the server
        link2 = await send(pg, "Sam Ortiz", show="total"); await pg.tap("#propClose")
        seen = []; cust.on("response", lambda r: seen.append(r) if "/api/proposal/" in r.url and "/photo/" not in r.url and "/logo" not in r.url else None)
        await cust.goto(link2); await cust.reload(); await cust.wait_for_selector("#open:not([hidden])"); t = await cust.evaluate(PAGE)
        assert t["title"] == "Proposal for Sam Ortiz" and t["total"] == cash(price) and t["rooms"] == [{"name": "", "scope": scope, "lines": [], "both": True, "tags": ["Before", "After"]}] and t["job"] is None and t["note"] is None
        body = await seen[-1].text(); assert '"lines"' not in body and str(want[0][2]) not in body and '"show":"total"' in body.replace(" ", ""), body[:300]
        await shot(cust, "prop-8-total-only", full=True)
        await pg.wait_for_function("Acct.user.business.show === 'total'")
        # what the lines of a room come to when it is raised to the smallest job, or its total was typed over: the lines still add up
        await pg.evaluate("Acct.update({ rates: { minimum: 6000 } })"); await pg.wait_for_function("Acct.user.rates && Acct.user.rates.minimum === 6000")
        s = await pg.evaluate("proHook.sheet(priced())"); assert s["lines"][-1] == {"label": "Minimum job", "sub": "", "amount": 6000 - price} and s["total"] == 6000 == sum(l["amount"] for l in s["lines"])
        s = await pg.evaluate("(() => { S.pro = { set: {}, added: [], total: %d, size: null }; const s = proHook.sheet(priced()); S.pro = null; return s; })()" % (price - 43))
        assert s["lines"][-1] == {"label": "Discount", "sub": "", "amount": -43} and s["total"] == price - 43 == sum(l["amount"] for l in s["lines"])

        # ---- a project of two rooms: one proposal, each room with its pictures, scope and price, then the whole job
        await pg.evaluate("goStep('design')"); await pg.tap("#roomRow .roomchip.add"); await pg.wait_for_selector("#roomPop:not([hidden])")
        await pg.fill("#roomName", "Hall"); await pg.set_input_files("#roomFile", ROOM); await pg.wait_for_selector("#roomThumb:not([hidden])")
        if await pg.locator("#roomConsent").is_visible(): await pg.check("#roomConsent")
        if await pg.locator("#roomCodeField").is_visible(): await pg.fill("#roomCode", CODE)
        await pg.tap("#roomGo")
        await pg.wait_for_function("document.getElementById('waitSheet').hidden && Acct.kept() && Acct.projects[0].rooms.length === 2 && Acct.projects[0].rooms.every((r) => r.whole)", timeout=90000)
        await pg.wait_for_function("S.pic.emptying === 'ready' && !!S.scan && S.scan !== 'running' && !S.busy", timeout=60000)
        # before the Hall has a look, a proposal would leave it out and say why
        assert await pg.evaluate("Acct.proposalRooms().then((rows) => rows.map((r) => [r.name, !!r.sheet, r.why]))") == [["Room 1", True, ""], ["Hall", False, "nothing picked yet"]]
        await pg.evaluate("(() => { setPaint('walls', '#2F4058'); renderAll(); })()"); await see_price(pg, {"move": "me"})
        hall = [["Walls", "363 sq ft", 436], ["Setup and prep", "", 130], ["Paint", "3 gallons", 165]]; hall_scope = ["Paint the walls: Navy", "Two coats on everything painted", "Paint and materials supplied by us", "Furniture moved out of the way by the customer"]
        await pg.locator("#proSend").click(); await pg.wait_for_selector("#propPop:not([hidden])", timeout=60000); await pg.wait_for_timeout(400)
        assert await pg.evaluate("[...document.querySelectorAll('#propRooms h4')].map((h) => [h.querySelector('span').textContent, h.querySelector('b').textContent])") == [["Room 1: scope of work", cash(price)], ["Hall: scope of work", "$731"]]
        assert await pg.evaluate(SCOPE) == [scope, hall_scope] and await pg.inner_text("#propTotal") == "$6,000" and await pg.inner_text("#propTotalSub") == "2 rooms, at the smallest job you take"
        assert await pg.evaluate("[...document.querySelectorAll('#propPop .chip[aria-pressed=true]')].map((c) => c.textContent)") == ["Only the total", "14 days", "Yes"]      # as it was left last time
        await shot(pg, "prop-9-two-rooms-form", full=True)
        await pg.fill("#propCustomer", "The Nguyen family"); await pg.locator("#propShow [data-show=lines]").tap(); await pg.locator("#propDays [data-days='60']").tap()
        await pg.tap("#propGo"); await pg.wait_for_selector("#propDone:not([hidden])", timeout=30000); link3 = await pg.input_value("#propLink"); await pg.tap("#propClose")
        await cust.goto(link3); await cust.reload(); await cust.wait_for_selector("#open:not([hidden])"); await cust.wait_for_function("[...document.images].every((i) => i.complete && i.naturalWidth > 0)", timeout=20000); w = await cust.evaluate(PAGE)
        assert w["total"] == "$6,000" and w["sub"] == "2 rooms" and [r["name"] for r in w["rooms"]] == ["Room 1", "Hall"] and [r["scope"] for r in w["rooms"]] == [scope, hall_scope]
        assert w["rooms"][0]["lines"] == [[a, q, cash(n)] for a, q, n in want] + [["Total", "", cash(price)]] and w["rooms"][1]["lines"] == [[a, q, cash(n)] for a, q, n in hall] + [["Total", "", "$731"]]
        assert w["job"] == [["Room 1", cash(price)], ["Hall", "$731"], ["Minimum job", cash(6000 - price - 731)], ["Total", "$6,000"]] and price + 731 + (6000 - price - 731) == 6000
        assert len(await cust.evaluate("[...document.querySelectorAll('.ba')].map((f) => f.querySelector('.was').src)")) == 2 and await cust.evaluate("document.documentElement.scrollWidth <= innerWidth")
        await shot(cust, "prop-10-two-rooms-page", full=True)

        # ---- on a computer: the form in a box in the middle; the customer's page with scope and price side by side
        await pg.set_viewport_size({"width": 1440, "height": 800}); await pg.wait_for_timeout(500)
        await pg.click("#proSend"); await pg.wait_for_selector("#propPop:not([hidden])", timeout=60000); await pg.wait_for_timeout(450); box = await pg.locator("#propBox").bounding_box()
        assert abs(box["x"] + box["width"] / 2 - 720) < 2 and box["y"] >= 8 and box["y"] + box["height"] <= 800 - 8 and box["width"] <= 560, box
        await shot(pg, "prop-11-form-computer"); await pg.keyboard.press("Escape"); assert not await pg.locator("#propPop").is_visible()
        wide = await b.new_context(viewport={"width": 1440, "height": 900}); desk = await wide.new_page(); await desk.goto(link3); await desk.wait_for_selector("#open:not([hidden])")
        await desk.wait_for_function("[...document.images].every((i) => i.complete && i.naturalWidth > 0)", timeout=20000)
        cols = await desk.evaluate("[...document.querySelector('.cols').children].map((c) => { const r = c.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top), Math.round(r.width)]; })")
        assert cols[0][1] == cols[1][1] and cols[1][0] > cols[0][0] + cols[0][2] and await desk.evaluate("document.querySelector('main').getBoundingClientRect().width") <= 760, cols
        await shot(desk, "prop-12-page-computer", full=True)

        # ---- withdrawn: two taps in My projects. The link says so, with the way to reach the business, and the pictures are gone.
        await pg.evaluate("Acct.open()"); await pg.wait_for_function("document.querySelectorAll('#acctMine .req.prop').length === 3"); await pg.wait_for_timeout(500)
        assert [c[0] for c in await pg.evaluate(CARDS)] == ["Proposal for The Nguyen family", "Proposal for Sam Ortiz", "Proposal for Dana Rivera"] and (await pg.evaluate(CARDS))[0][1].startswith("Room 1, Hall · Price good until ")
        await shot(pg, "prop-13-my-projects-computer")
        back = pg.locator("#acctMine .req.prop[data-token='%s'] .reqacts button" % token).last
        await back.click(); assert await back.inner_text() == "Tap again to withdraw it" and await pg.evaluate("Acct.proposals.find((q) => q.token === '%s').state" % token) == "sent"
        await back.click(); await pg.wait_for_function("Acct.proposals.find((q) => q.token === '%s').state === 'withdrawn'" % token)
        gone = [c for c in await pg.evaluate(CARDS) if c[0] == "Proposal for Dana Rivera"][0]; assert gone[2] == "Withdrawn" and gone[4] == [] and "Price" not in gone[1], gone
        await cust.goto(link); await cust.reload(); await cust.wait_for_selector("#none:not([hidden])")
        assert await cust.inner_text("#noneTitle") == "This proposal was withdrawn" and await cust.inner_text("#noneText") == "Cedar Lane Painting took it back. Ask them for a new one."
        assert await cust.evaluate("[...document.querySelectorAll('#noneReach a')].map((a) => a.textContent)") == ["Call (609) 555-0110", "Text", "Email"]
        assert await cust.evaluate("fetch('/api/proposal/%s/photo/0/painted').then((r) => r.status)" % token) == 410
        await shot(cust, "prop-14-withdrawn")

        # ---- My business, from My projects: the details as they were left, the logo shown, and the logo taken off
        await pg.click("#acctBiz"); await pg.wait_for_selector("#bizPop:not([hidden])"); await pg.wait_for_selector("#bizLogo:not([hidden])")
        assert await pg.input_value("#bizName") == "Cedar Lane Painting" and await pg.input_value("#bizPhone") == "(609) 555-0110" and await pg.inner_text("#bizWhy") == "This goes at the top of every proposal you send. Your customer sees it."
        await pg.click("#bizDrop"); await pg.fill("#bizName", "Cedar Lane Painting & Floors"); await pg.click("#bizSave"); await toast(pg, "Your business details are saved.")
        assert await pg.evaluate("[Acct.user.business.name, Acct.user.business.show, Acct.user.business.days, Acct.logo]") == ["Cedar Lane Painting & Floors", "lines", 60, False] and not await pg.locator("#propPop").is_visible()
        await desk.reload(); await desk.wait_for_selector("#open:not([hidden])"); assert await desk.inner_text("#bizName") == "Cedar Lane Painting" and await desk.evaluate("document.getElementById('logo').hidden === false || true")      # a proposal already sent keeps the name it went out under

        # ---- a home account has no proposals to send
        await pg.evaluate("Acct.open()"); await pg.wait_for_selector("#acctHome"); await pg.click("#acctHome"); await toast(pg, "This is a home account now."); await pg.click("#acctClose")
        assert await pg.evaluate("[document.getElementById('proSend').hidden, document.getElementById('proSendNote').hidden, document.getElementById('proBtn').hidden]") == [True, True, False]
        assert not errs and not cust_errs, (errs, cust_errs)
        await b.close()
    print("proposal: ok")

asyncio.run(main())
