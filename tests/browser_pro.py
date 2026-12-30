"""A business account's own price (V54), in a real browser, against the local stand-in server (tests/run_local.py,
where Google is stood in for: the "signed note" is test:<email>). My rates; the questions in a pro's words; the price
worked out from the rates and the room's sizes; a line changed, a line added, the total typed over, the sizes
corrected; all of it kept with the room; a project's rooms listed with one number each; and a home account, before
and after, seeing the estimate it always saw.

    python tests/run_local.py &        then        python tests/browser_pro.py [folder for screenshots]
"""
import asyncio, math, os, sys
from playwright.async_api import async_playwright

BASE = "http://localhost:8765/"; CODE = "local-test-access-code-000000"
ROOM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "room.jpg")
SHOTS = sys.argv[1] if len(sys.argv) > 1 else ""
GOOGLE = "Acct.withGoogle({ credential: 'test:%s' })"
AI = {"POST segment", "POST edit", "POST scan", "POST lab/finish", "POST retouch"}
ROWS = "[...document.querySelectorAll('#priceLines .priceline')].map((r) => [r.dataset.line || '', r.querySelector('div').firstChild.textContent, (r.querySelector('small') || {}).textContent || '', r.querySelector('b').textContent, !!r.querySelector('.byhand'), r.tagName])"
PROJECT = "[...document.querySelectorAll('#projLines .priceline')].map((r) => [r.querySelector('div').firstChild.textContent, (r.querySelector('small') || {}).textContent || '', (r.querySelector('b') || r.querySelector('span.wait')).textContent])"
STANDARD = {"wall": 1.2, "ceil": 1, "baseboard": 1.75, "casing": 40, "door": 65, "primer": 0.55, "setup": 130, "gallon": 55, "patchSmall": 20, "patchMedium": 45, "patchLarge": 120, "crack": 35, "stain": 40, "peel": 60,
            "wood": 11.5, "vinyl": 7.5, "tile": 15, "carpet": 5.5, "oldCarpet": 1.15, "oldWood": 2, "oldTile": 3.5, "stairCarpet": 35, "stairVinyl": 117.5, "stairWood": 175, "furniture": 100, "minimum": 750}
MINE = dict(STANDARD, wall=1.5, door=80, wood=12, minimum=900, patchSmall=25)
half = lambda x: int(math.floor(x + 0.5))                      # to the dollar, a half going up, as the page rounds
cash = lambda n: "$" + format(int(n), ",")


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


async def see_price(pg, answers, again=False):
    """See my price (or Change my answers), answering what is asked. Gives back each question as it was put: its words and its answers' words."""
    await pg.evaluate("document.getElementById('%s').click()" % ("askAgain" if again else "priceBtn")); shown = []
    for _ in range(8):
        await pg.wait_for_function("S.step === 'price' || (S.step === 'ask' && !!document.getElementById('askList').dataset.q)")
        if await pg.evaluate("S.step") == "price": break
        q = await pg.evaluate("document.getElementById('askList').dataset.q")
        shown.append([q, await pg.inner_text("#askTitle"), await pg.evaluate("[...document.querySelectorAll('#askList .opt')].map((b) => b.querySelector('span').firstChild.textContent)")])
        if q in answers: await pg.locator("#askList [data-value='%s']" % answers[q]).click()
        else: await pg.click("#askGo")
        await pg.wait_for_timeout(500)
    await pg.wait_for_function("S.step === 'price'"); return shown


def lines(r, floor="", old=True, size=(14, 12, 8, 2, 1)):
    """What the price screen should list for the test room, with these rates: walls, ceiling, trim and doors painted,
    paint supplied, furniture moved by the crew; and, with a floor, hardwood over old carpet."""
    L, W, H, D, V = size; P = 2 * (L + W); a = max(0, P * H - D * 20 - V * 13.5); A, C, T = half(a), half(L * W), half(max(0, P - D * 3))
    money = lambda n: (("%.2f" % n) if n != int(n) else str(int(n)))
    gallons = math.ceil(a * 2 * 1.1 / 350) + math.ceil(L * W * 2 * 1.1 / 350) + 1
    out = [["walls", "Walls", "%d sq ft × $%s" % (A, money(r["wall"])), half(A * r["wall"])], ["ceiling", "Ceiling", "%d sq ft × $%s" % (C, money(r["ceil"])), half(C * r["ceil"])],
           ["baseboards", "Baseboards", "%d ft × $%s" % (T, money(r["baseboard"])), half(T * r["baseboard"])], ["casings", "Window and door casings", "%d × $%s" % (D + V, money(r["casing"])), half((D + V) * r["casing"])],
           ["doors", "Doors", "%d × $%s" % (D, money(r["door"])), half(D * r["door"])], ["setup", "Setup and prep", "", half(r["setup"])],
           ["paint", "Paint", "%d gallons × $%s" % (gallons, money(r["gallon"])), half(gallons * r["gallon"])], ["furniture", "Moving the furniture", "", half(r["furniture"])]]
    if floor:
        out.append(["floor", "New floor", "%s, %d sq ft × $%s" % (floor, C, money(r["wood"])), half(C * r["wood"])])
        if old: out.append(["old", "Taking out the old carpet", "%d sq ft × $%s" % (C, money(r["oldCarpet"])), half(C * r["oldCarpet"])])
    return out


def screen(rows, r, least=True, typed=None):
    """Those lines as the screen shows them, with the smallest job and the total under them."""
    total = sum(x[3] for x in rows); out = [[x[0], x[1], x[2], cash(x[3]), len(x) > 4 and x[4], "BUTTON"] for x in rows]
    if typed is None and least and total < r["minimum"]:
        out.append(["least", "Up to the smallest job you take", cash(r["minimum"]) + " in your rates", cash(r["minimum"] - total), False, "DIV"]); shown = r["minimum"]
    else: shown = total if typed is None else typed
    out.append(["total", "Your price", "Tap to type your own" if typed is None else "Typed by you. The lines add up to %s." % cash(total), cash(shown), False, "BUTTON"])
    return out


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        ctx = await b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True); pg = await ctx.new_page(); errs = []; asked = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("request", lambda r: asked.append(r.method + " " + r.url.split("/api/", 1)[1].split("?")[0]) if "/api/" in r.url and "/api/account/" not in r.url else None)
        await pg.goto(BASE); await pg.wait_for_function("Acct.ready && typeof proHook === 'object' && !!proHook")

        # ---- a new account says what it is for: a business. My projects then says so, and leads to its rates.
        await pg.tap("#acctBtn"); await pg.wait_for_selector("#acctPop:not([hidden])"); await pg.evaluate(GOOGLE % "pat@example.com")
        await pg.wait_for_selector("#acctKind:not([hidden])"); await pg.tap("#acctKind [data-kind=pro]"); await pg.wait_for_selector("#acctMine:not([hidden])")
        await pg.wait_for_function("Acct.user && Acct.user.kind === 'pro'")
        assert await pg.inner_text("#acctProNote") == "A business account. A room’s price comes from your own rates." and await pg.evaluate("[...document.querySelectorAll('#acctProChips .chip')].map((b) => b.textContent)") == ["My rates", "My business", "Make it a home account"]
        assert await pg.evaluate("Acct.user.rates") is None
        await shot(pg, "pro-1-business-account")

        # ---- My rates: the standard numbers to start, in groups; what is changed is marked; a slip is named and nothing is saved
        await pg.tap("#acctRates"); await pg.wait_for_selector("#ratesPop:not([hidden])"); await pg.wait_for_timeout(450)
        assert not await pg.locator("#acctPop").is_visible() and await pg.evaluate("document.documentElement.classList.contains('popping')")
        assert await pg.evaluate("[...document.querySelectorAll('#ratesList h4')].map((h) => h.textContent)") == ["Painting", "Repairs", "New floors, installed", "Taking out an old floor", "Stairs", "The job"]
        got = await pg.evaluate("Object.fromEntries([...document.querySelectorAll('#ratesList input')].map((i) => [i.id.slice(5), i.value]))")
        assert len(got) == 26 and {k: float(v.replace(",", "")) for k, v in got.items()} == {k: float(v) for k, v in STANDARD.items()}, got
        assert [got[k] for k in ("wall", "ceil", "wood", "stairVinyl", "minimum", "oldCarpet")] == ["1.20", "1", "11.50", "117.50", "750", "1.15"] and await pg.locator("#ratesList input.changed").count() == 0
        assert await pg.evaluate("document.documentElement.scrollWidth <= innerWidth") and all(h >= 44 for h in await pg.evaluate("[...document.querySelectorAll('#ratesList input')].map((i) => i.getBoundingClientRect().height)"))
        box = await pg.locator("#ratesBox").bounding_box(); assert box["x"] >= 0 and box["x"] + box["width"] <= 390 and box["y"] + box["height"] <= 844 + 1, box
        await shot(pg, "pro-2-my-rates")
        for key, value in (("wall", "1.5"), ("door", "80"), ("wood", "$12"), ("minimum", "900"), ("patchSmall", "25"), ("ceil", "abc")): await pg.fill("#rate-" + key, value)
        assert await pg.locator("#ratesList input.changed").count() == 5
        await pg.tap("#ratesSave"); await pg.wait_for_selector("#ratesMsg:not([hidden])")
        assert await pg.inner_text("#ratesMsg") == "Painting, ceilings: type a number of dollars, like 1." and await pg.evaluate("Acct.user.rates") is None and await pg.locator("#ratesPop").is_visible()
        await pg.fill("#rate-ceil", "1"); await pg.tap("#ratesSave"); await toast(pg, "Your rates are saved.")
        assert not await pg.locator("#ratesPop").is_visible() and not await pg.evaluate("document.documentElement.classList.contains('popping')")
        assert await pg.evaluate("Acct.user.rates") == {k: float(v) for k, v in MINE.items()}
        await pg.reload(); await pg.wait_for_function("Acct.ready && Acct.user && Acct.user.kind === 'pro'")      # they are the account's: a new visit has them
        assert (await pg.evaluate("Acct.user.rates"))["wall"] == 1.5 and (await pg.evaluate("proHook.rates()"))["wood"] == 12 and (await pg.evaluate("proHook.rates()"))["tile"] == 15

        # ---- a room: the questions before the price are put in a pro's words
        await open_room(pg); await pg.wait_for_timeout(500)
        await pg.evaluate("(() => { setPaint('walls', '#B9C4A7'); setPaint(7, '#F4F1EA'); setPaint(8, '#FFFFFF'); setPaint(9, '#FFFFFF'); setFloor('natural'); renderAll(); })()")
        label = await pg.evaluate("floorDesc('natural', S.floorOpt)"); assert await pg.evaluate("FLOORS.natural.mat") == "wood"
        shown = await see_price(pg, {"supply": "pro", "old": "carpet", "stairs": "0", "move": "pro"})
        assert shown == [["supply", "Is the paint in your price?", ["Yes, I supply it", "No, the customer buys it"]], ["old", "Is there an old floor to take out?", ["No", "Yes, carpet", "Yes, wood, laminate or vinyl", "Yes, tile"]],
                         ["stairs", "Any stairs getting the new floor too?", ["No stairs", "One flight", "Two flights"]], ["move", "Who moves the furniture?", ["The customer", "My crew"]]], shown
        assert await pg.evaluate("S.ans") == {"supply": "pro", "old": "carpet", "stairs": "0", "move": "pro"}

        # ---- the price: one number, a line for each thing at the pro's rate, each line a button
        want = lines(MINE, label)
        assert await pg.evaluate(ROWS) == screen(want, MINE), (await pg.evaluate(ROWS), screen(want, MINE))
        assert sum(x[3] for x in want) == 3843 and await pg.evaluate("proHook.total(priced())") == 3843      # (worked by hand, once: 545 + 168 + 81 + 120 + 160 + 130 + 330 + 100 + 2016 + 193)
        assert await pg.inner_text("#priceTitle") == "Your price for this look"
        assert await pg.inner_text("#priceNote") == "Sized from the photo: 14 × 12 ft, 8 ft ceiling, 2 doors, 1 window. An AI guess, so check it on site. Worked out from your rates."
        assert not await pg.locator("#proBtn").is_visible() and not await pg.locator("#proNote").is_visible() and await pg.inner_text("#proSend") == "Send a proposal" and await pg.locator("#proSendNote").is_visible()
        assert await pg.evaluate("[...document.querySelectorAll('#proTools .chip')].filter((b) => !b.hidden).map((b) => b.textContent)") == ["Room size", "+ Add a line", "My rates"]
        assert "–" not in await pg.inner_text("#priceLines") and await pg.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert all(h >= 54 for h in await pg.evaluate("[...document.querySelectorAll('#priceLines button.priceline')].map((r) => r.getBoundingClientRect().height)"))
        assert await pg.evaluate("S.pro") is None and not (set(asked) - AI - {"GET match/sample"}), asked      # nothing changed by hand yet; and no AI was asked for a price
        await shot(pg, "pro-3-my-price", full=True)

        # ---- a line's amount typed over: it says so, the total follows, and the rate's own amount is one tap back
        await pg.locator("#priceLines [data-line=walls]").tap(); await pg.wait_for_selector("#linePop:not([hidden])"); await pg.wait_for_timeout(450)
        assert await pg.inner_text("#lineTitle") == "Walls" and await pg.inner_text("#lineWhy") == "363 sq ft × $1.50 = $545 from your rates." and await pg.input_value("#lineAmount") == "545"
        assert not await pg.locator("#lineNameField").is_visible() and not await pg.locator("#lineQuick").is_visible() and not await pg.locator("#lineReset").is_visible()
        box = await pg.locator("#lineBox").bounding_box(); assert box["y"] <= 24 and box["x"] >= 8 and box["x"] + box["width"] <= 390 - 8, box      # at the top of a phone, so the keyboard comes up under it
        await shot(pg, "pro-4-a-line")
        await pg.fill("#lineAmount", "six hundred"); await pg.tap("#lineSave"); assert await pg.inner_text("#lineMsg") == "Type the price in dollars, like 250." and await pg.evaluate("S.pro") is None
        await pg.fill("#lineAmount", "$1,000"); await pg.tap("#lineSave"); await pg.wait_for_selector("#linePop", state="hidden")
        want[0] = ["walls", "Walls", "363 sq ft × $1.50", 1000, True]
        assert await pg.evaluate(ROWS) == screen(want, MINE) and await pg.evaluate("S.pro.set") == {"walls": 1000} and not await pg.evaluate("document.documentElement.classList.contains('popping')")
        await pg.locator("#priceLines [data-line=walls]").tap(); await pg.wait_for_selector("#linePop:not([hidden])")
        assert await pg.inner_text("#lineWhy") == "363 sq ft × $1.50 = $545 from your rates." and await pg.input_value("#lineAmount") == "1000" and await pg.inner_text("#lineReset") == "Use $545 from my rates"
        await pg.keyboard.press("Escape"); assert not await pg.locator("#linePop").is_visible() and await pg.evaluate("S.step") == "price" and await pg.evaluate("S.pro.set.walls") == 1000      # put away, nothing changed

        # ---- a line added: a repair at the pro's rate, a tap each; or anything, in their own words
        await pg.tap("#proAdd"); await pg.wait_for_selector("#linePop:not([hidden])"); await pg.wait_for_timeout(300)
        assert await pg.inner_text("#lineTitle") == "Add a line" and await pg.evaluate("[...document.querySelectorAll('#lineQuick .chip')].map((b) => b.textContent)") == ["Small patch $25", "Medium patch $45", "Large patch $120", "Crack $35", "Stain to seal $40", "Peeling paint $60"]
        await shot(pg, "pro-5-add-a-line")
        await pg.locator("#lineQuick [data-kind=patchSmall]").tap(); await pg.locator("#lineQuick [data-kind=patchSmall]").tap(); await pg.locator("#lineQuick [data-kind=crack]").tap()
        assert await pg.evaluate("[...document.querySelectorAll('#lineQuick .chip.main')].map((b) => b.textContent)") == ["Small patch $25 · 2", "Crack $35 · 1"] and await pg.locator("#linePop").is_visible()
        await pg.tap("#lineSave"); assert await pg.inner_text("#lineMsg") == "Say what the line is for."
        await pg.fill("#lineName", "  Haul away   the old vanity "); await pg.fill("#lineAmount", "150"); await pg.tap("#lineSave"); await pg.wait_for_selector("#linePop", state="hidden")
        want += [["add:1", "Small patch", "2 × $25", 50], ["add:2", "Crack", "", 35], ["add:3", "Haul away the old vanity", "", 150]]
        assert await pg.evaluate(ROWS) == screen(want, MINE), await pg.evaluate(ROWS)
        # a line of their own is changed or taken off from the line itself
        await pg.locator("#priceLines [data-line='add:3']").tap(); await pg.wait_for_selector("#linePop:not([hidden])")
        assert await pg.inner_text("#lineTitle") == "Your line" and await pg.input_value("#lineName") == "Haul away the old vanity" and await pg.input_value("#lineAmount") == "150" and await pg.inner_text("#lineReset") == "Take this line off"
        await pg.fill("#lineAmount", "175"); await pg.tap("#lineSave"); await pg.wait_for_selector("#linePop", state="hidden"); want[-1][3] = 175
        await pg.locator("#priceLines [data-line='add:2']").tap(); await pg.wait_for_selector("#linePop:not([hidden])"); await pg.tap("#lineReset"); await pg.wait_for_selector("#linePop", state="hidden"); del want[-2]
        assert await pg.evaluate(ROWS) == screen(want, MINE), await pg.evaluate(ROWS)

        # ---- the total typed over: the price is what the pro says it is, and says the lines came to something else
        lines_sum = sum(x[3] for x in want)
        await pg.locator("#priceLines [data-line=total]").tap(); await pg.wait_for_selector("#linePop:not([hidden])")
        assert await pg.inner_text("#lineTitle") == "Your price" and await pg.inner_text("#lineWhy") == "The lines add up to %s. Type the price you want to give." % cash(lines_sum) and await pg.input_value("#lineAmount") == str(lines_sum)
        await pg.fill("#lineAmount", "4500"); await pg.tap("#lineSave"); await pg.wait_for_selector("#linePop", state="hidden")
        assert await pg.evaluate(ROWS) == screen(want, MINE, typed=4500) and await pg.evaluate("proHook.total(priced())") == 4500
        await shot(pg, "pro-6-typed-over", full=True)
        await pg.locator("#priceLines [data-line=total]").tap(); await pg.wait_for_selector("#linePop:not([hidden])"); assert await pg.inner_text("#lineReset") == "Use what the lines add up to"
        await pg.tap("#lineReset"); await pg.wait_for_selector("#linePop", state="hidden")
        assert await pg.evaluate(ROWS) == screen(want, MINE) and await pg.evaluate("S.pro.total") is None

        # ---- the room's sizes, corrected on site: every amount that hangs on them follows
        await pg.tap("#proSize"); await pg.wait_for_selector("#sizePop:not([hidden])"); await pg.wait_for_timeout(300)
        assert await pg.evaluate("['sizeL', 'sizeW', 'sizeH', 'sizeD', 'sizeV'].map((i) => document.getElementById(i).value)") == ["14", "12", "8", "2", "1"] and not await pg.locator("#sizeReset").is_visible()
        assert await pg.inner_text("#sizeWhy") == "Read from the photo by AI. Correct anything that is off, and the price follows."
        await shot(pg, "pro-7-room-size")
        await pg.fill("#sizeL", "16.2"); await pg.fill("#sizeD", "1.5"); await pg.tap("#sizeSave"); assert await pg.inner_text("#sizeMsg") == "The number of doors is a whole number from 0 to 20."
        await pg.fill("#sizeD", "3"); await pg.fill("#sizeH", "5"); await pg.tap("#sizeSave"); assert await pg.inner_text("#sizeMsg") == "The ceiling height is a number of feet from 6 to 30." and await pg.evaluate("S.pro.size") is None
        await pg.fill("#sizeH", "9"); await pg.tap("#sizeSave"); await pg.wait_for_selector("#sizePop", state="hidden")
        assert await pg.evaluate("S.pro.size") == {"L": 16, "W": 12, "H": 9, "D": 3, "V": 1}                                # to the half foot
        mine = lines(MINE, label, size=(16, 12, 9, 3, 1)); mine[0] = mine[0] + [True]; mine[0][3] = 1000; mine += want[len(lines(MINE, label)):]      # the line typed over stays typed over; the added lines stay
        assert await pg.evaluate(ROWS) == screen(mine, MINE), (await pg.evaluate(ROWS), screen(mine, MINE))
        assert await pg.inner_text("#priceNote") == "Your sizes: 16 × 12 ft, 9 ft ceiling, 3 doors, 1 window. Worked out from your rates."
        await pg.tap("#proSize"); await pg.wait_for_selector("#sizePop:not([hidden])"); assert await pg.inner_text("#sizeWhy") == "These are your sizes. The price follows them."
        await pg.tap("#sizeReset"); await pg.wait_for_selector("#sizePop", state="hidden")
        assert await pg.evaluate(ROWS) == screen(want, MINE) and await pg.evaluate("S.pro.size") is None

        # ---- the smallest job: a room that comes to less is raised to it, and says so. From the price screen the rates are one tap away.
        await pg.tap("#proRates"); await pg.wait_for_selector("#ratesPop:not([hidden])"); assert await pg.input_value("#rate-wall") == "1.50" and await pg.locator("#ratesList input.changed").count() == 5
        await pg.fill("#rate-minimum", "6,000"); await pg.tap("#ratesSave"); await toast(pg, "Your rates are saved.")
        big = dict(MINE, minimum=6000)
        assert await pg.evaluate(ROWS) == screen(want, big) and await pg.evaluate("proHook.total(priced())") == 6000
        await shot(pg, "pro-8-smallest-job", full=True)

        # ---- kept with the room: saved, the visit ended, opened again from My projects, and the price is as it was left
        await pg.tap("#priceBack"); await pg.tap("#tabBar [data-tab=versions]"); await pg.tap("#versionsCard .saveroom"); await pg.wait_for_function("Acct.kept()", timeout=30000)
        await pg.wait_for_function("Acct.projects.length === 1 && Acct.projects[0].rooms[0].whole", timeout=30000); await pg.wait_for_timeout(1500)
        await pg.reload(); await pg.wait_for_function("Acct.ready && Acct.user && Acct.projects.length === 1"); asked.clear()
        await pg.tap("#acctBtn"); await pg.wait_for_selector("#projList .proj"); await pg.fill("#acctCode", CODE); await pg.locator("#projList .proj .chip.main").first.tap()
        await pg.wait_for_function("!!S.pic && Acct.kept() && document.getElementById('acctPop').hidden", timeout=60000)
        assert await pg.evaluate("S.pro") == {"set": {"walls": 1000}, "added": [{"id": 1, "label": "Small patch", "amount": 50, "kind": "patchSmall", "n": 2, "each": 25}, {"id": 3, "label": "Haul away the old vanity", "amount": 175, "kind": "", "n": 1, "each": 175}], "total": None, "size": None}
        assert await see_price(pg, {}) == [] and await pg.evaluate(ROWS) == screen(want, big) and not (set(asked) & AI), asked

        # ---- a second room: the project lists each room with its one number, and the smallest job is for the whole project
        await pg.evaluate("goStep('design')"); await pg.tap("#roomRow .roomchip.add"); await pg.wait_for_selector("#roomPop:not([hidden])")
        await pg.fill("#roomName", "Hall"); await pg.set_input_files("#roomFile", ROOM); await pg.wait_for_selector("#roomThumb:not([hidden])")
        if await pg.locator("#roomConsent").is_visible(): await pg.check("#roomConsent")           # a new visit: the yes to the AI services and the access code are asked for again
        if await pg.locator("#roomCodeField").is_visible(): await pg.fill("#roomCode", CODE)
        await pg.tap("#roomGo")
        await pg.wait_for_function("document.getElementById('waitSheet').hidden && Acct.kept() && Acct.projects[0].rooms.length === 2 && Acct.projects[0].rooms.every((r) => r.whole)", timeout=90000)
        await pg.wait_for_function("S.pic.emptying === 'ready' && !!S.scan && S.scan !== 'running' && !S.busy", timeout=60000)
        assert await pg.evaluate("S.pro") is None                                                    # a new room starts with nothing changed by hand
        await pg.evaluate("(() => { setPaint('walls', '#2F4058'); renderAll(); })()"); await see_price(pg, {"move": "me"})
        hall = [["walls", "Walls", "363 sq ft × $1.50", 545], ["setup", "Setup and prep", "", 130], ["paint", "Paint", "3 gallons × $55", 165]]
        assert await pg.evaluate(ROWS) == screen(hall, big, least=False), await pg.evaluate(ROWS)      # one room of two is not raised to the smallest job by itself
        await pg.wait_for_function("![...document.querySelectorAll('#projLines .wait')].some((e) => e.textContent.includes('Adding'))", timeout=20000)
        first = sum(x[3] for x in want)
        assert await pg.inner_text("#priceTitle") == "Your price for Hall"
        assert await pg.evaluate(PROJECT) == [["Room 1", "", cash(first)], ["Hall", "This room", "$840"], ["Project total", "2 rooms, at the smallest job you take", "$6,000"]], await pg.evaluate(PROJECT)
        assert await pg.inner_text("#projNote") == "" and not await pg.locator("#proBtn").is_visible()
        await pg.evaluate("Acct.update({ rates: Object.assign({}, Acct.user.rates, { minimum: 900 }) })"); await pg.wait_for_function("Acct.user.rates.minimum === 900")
        assert await pg.evaluate(PROJECT) == [["Room 1", "", cash(first)], ["Hall", "This room", "$840"], ["Project total", "2 rooms", cash(first + 840)]], await pg.evaluate(PROJECT)
        await shot(pg, "pro-9-project", full=True)

        # ---- a home account sees the estimate it always saw: turned into one, the same room shows a range and the way to local pros; turned back, the pro's price
        await pg.evaluate("Acct.open()"); await pg.wait_for_selector("#acctHome"); await pg.tap("#acctHome"); await toast(pg, "This is a home account now.")      # (My projects, opened over the price screen so the price can be seen to change under it)
        assert await pg.evaluate("Acct.user.kind") == "home" and await pg.inner_text("#acctProNote") == "A home account. Do you price jobs for customers? A business account gives you your own rates and your own price."
        assert await pg.evaluate("[...document.querySelectorAll('#acctProChips .chip')].map((b) => b.textContent)") == ["Make it a business account"]
        home = await pg.evaluate("priced().total")
        assert await pg.evaluate("[...document.querySelectorAll('#priceLines .priceline')].map((r) => [r.tagName, r.querySelector('b').textContent])") == [["DIV", "$%s – $%s" % (format(home[0], ","), format(home[1], ","))]]
        assert await pg.inner_text("#priceTitle") == "Price for Hall" and await pg.evaluate("[document.getElementById('proBtn').hidden, document.getElementById('proTools').hidden, document.getElementById('proSend').hidden]") == [False, True, True]
        assert await pg.evaluate("document.getElementById('proBtn').textContent") == "Get this project confirmed by a local general contractor" and "Estimates at typical published rates, not quotes." in await pg.evaluate("document.getElementById('priceNote').textContent")
        assert all("–" in row[2] for row in await pg.evaluate(PROJECT)) and await pg.evaluate("document.getElementById('projNote').textContent") == "One request to pros can cover every room that has a price."
        await pg.tap("#acctBusiness"); await toast(pg, "This is a business account now."); await pg.tap("#acctClose")
        assert await pg.evaluate(ROWS) == screen(hall, MINE, least=False) and await pg.evaluate("Acct.user.rates.wall") == 1.5      # its rates were kept all along

        # ---- on a computer: the price beside the room, and the rates in a box in the middle
        await pg.set_viewport_size({"width": 1440, "height": 800}); await pg.wait_for_timeout(600)
        assert await pg.evaluate(ROWS) == screen(hall, MINE, least=False) and await pg.evaluate("document.documentElement.scrollWidth <= innerWidth")
        await shot(pg, "pro-10-computer")
        await pg.click("#proRates"); await pg.wait_for_selector("#ratesPop:not([hidden])"); await pg.wait_for_timeout(450); box = await pg.locator("#ratesBox").bounding_box()
        assert abs(box["x"] + box["width"] / 2 - 720) < 2 and box["y"] >= 8 and box["y"] + box["height"] <= 800 - 8 and box["width"] <= 560, box
        await shot(pg, "pro-11-rates-computer")
        await pg.click("#ratesReset"); assert await pg.input_value("#rate-wall") == "1.20" and await pg.locator("#ratesList input.changed").count() == 0 and await pg.evaluate("Acct.user.rates.wall") == 1.5      # into the boxes; kept only when saved
        await pg.click("#ratesSave"); await toast(pg, "Your rates are the standard numbers."); assert await pg.evaluate("Acct.user.rates") is None
        assert await pg.evaluate(ROWS) == screen([["walls", "Walls", "363 sq ft × $1.20", 436], ["setup", "Setup and prep", "", 130], ["paint", "Paint", "3 gallons × $55", 165]], STANDARD, least=False)
        assert not errs, errs
        await b.close()
    print("pro: ok")

asyncio.run(main())
