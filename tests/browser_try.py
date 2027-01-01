"""A customer opens a room of a business's proposal in the editor (V57), in a real browser, against the local stand-in
server (tests/run_local.py, where Google is stood in for: the "signed note" is test:<email>). The button on the
proposal; the room on the screen with the look the business sent, with no door, no sign-in, no access code and no AI
asked for anything; no price and no pros on that room; the yes before an AI step, then the step itself; back to the
proposal with the look kept for the tab; signed in and saved, it is still a room from a proposal; the business's
switch; and a proposal that was withdrawn.

    python tests/run_local.py &        then        python tests/browser_try.py [folder for screenshots]
"""
import asyncio, os, sys
from playwright.async_api import async_playwright

BASE = "http://localhost:8765/"; CODE = "local-test-access-code-000000"
ROOM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "room.jpg")
SHOTS = sys.argv[1] if len(sys.argv) > 1 else ""
GOOGLE = "Acct.withGoogle({ credential: 'test:%s' })"
AI = lambda asked: [a for a in asked if a.startswith("POST ")]
NOTE = "Your price is on your proposal. Changes here don’t change it until Cedar Lane Painting confirms."
SHOWN = "[...document.querySelectorAll('#priceBtn, #roomRow, #startBtn, #hero, #dash, #setup, #tryWait, #quotedNote, #finishBtn')].filter((e) => e.offsetParent !== null).map((e) => e.id)"
OPEN = "!!S.pic && !!S.from && !document.getElementById('stage').hidden && !document.documentElement.classList.contains('opening')"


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


async def send(pg, customer, edit=None):
    await pg.locator("#proSend").click(); await pg.wait_for_selector("#propPop:not([hidden])", timeout=60000); await pg.wait_for_timeout(350)
    await pg.fill("#propCustomer", customer)
    if edit: await pg.locator("#propEdit [data-edit=%s]" % edit).click()
    await pg.locator("#propGo").click(); await pg.wait_for_selector("#propDone:not([hidden])", timeout=30000)
    link = await pg.input_value("#propLink"); await pg.tap("#propClose"); return link


def watch(pg, asked, errs):
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.on("request", lambda r: asked.append(r.method + " " + r.url.split("/api/", 1)[1].split("?")[0]) if "/api/" in r.url and "/api/account/" not in r.url and "/api/proposal/" not in r.url else None)


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        # ---- the business: a room with a look, its price, and a proposal. The form offers the choice, on to start.
        mine = await b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True); pro = await mine.new_page(); errs = []; pro_asked = []; watch(pro, pro_asked, errs)
        await pro.goto(BASE); await pro.wait_for_function("Acct.ready && Acct.arrived && typeof proHook === 'object' && !!proHook")
        await pro.evaluate(GOOGLE % "pat@example.com"); await pro.wait_for_function("!!Acct.user")
        await pro.evaluate("Acct.update({ kind: 'pro', business: { name: 'Cedar Lane Painting', phone: '609 555 0110', email: '', reg: '', show: 'lines', days: 30 } })"); await pro.wait_for_function("Acct.user.kind === 'pro'")
        assert await pro.evaluate("Acct.user.business.edit") is True
        await pro.set_input_files("#library", ROOM); await pro.wait_for_selector("#setup:not([hidden])"); await pro.fill("#code", CODE); await pro.check("#consent"); await pro.click("#buildBtn")
        await pro.wait_for_selector("#stage:not([hidden])", timeout=60000); await pro.wait_for_function("S.pic && S.pic.emptying === 'ready' && !!S.scan && S.scan !== 'running'", timeout=60000); await pro.wait_for_timeout(500)
        await pro.evaluate("(() => { setPaint('walls', '#B9C4A7'); setFloor('natural'); renderAll(); })()"); look = await pro.evaluate("[S.paint.walls, S.floorKey]")
        await see_price(pro, {"supply": "pro", "old": "carpet", "stairs": "0", "move": "pro"}); price = await pro.evaluate("proHook.total(priced())")
        await pro.evaluate("S.pro = Object.assign({ set: {}, added: [], total: null, size: null }, S.pro, { added: [{ id: 1, label: 'Patch the ceiling crack', kind: '', n: 1, each: 0, amount: 180 }] })")      # something of the business's own in this room's price
        await pro.locator("#proSend").click(); await pro.wait_for_selector("#propPop:not([hidden])", timeout=60000); await pro.wait_for_timeout(350)
        assert await pro.inner_text("#propEditField") and (await pro.inner_text("#propEditField")).startswith("Your customer can try other colors and floors")
        assert await pro.evaluate("[...document.querySelectorAll('#propEdit .chip')].map((c) => c.textContent + (c.getAttribute('aria-pressed') === 'true' ? '*' : ''))") == ["Yes*", "No"]
        assert await pro.evaluate("document.documentElement.scrollWidth <= innerWidth")
        await shot(pro, "try-1-the-form", full=True)
        await pro.fill("#propCustomer", "Dana Rivera"); await pro.locator("#propGo").click(); await pro.wait_for_selector("#propDone:not([hidden])", timeout=30000)
        link = await pro.input_value("#propLink"); token = link.split("#")[1]; assert not await pro.locator("#propFull").is_visible() and await pro.evaluate("Acct.proposals[0].edit") is True
        await pro.tap("#propClose")

        # ---- the customer, on their own phone, with no account: the button under the picture
        theirs = await b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True); pg = await theirs.new_page(); asked = []; watch(pg, asked, errs)
        await pg.goto(link); await pg.wait_for_selector("#open:not([hidden])"); await pg.wait_for_selector(".tryrow .btn")
        assert await pg.inner_text(".tryrow .btn") == "Try other colors" and await pg.get_attribute(".tryrow .btn", "href") == "./#p=%s.0" % token
        assert await pg.inner_text(".tryrow small") == "Opens this room in HueQuote’s editor. Your price here stays as it is."
        box = await pg.locator(".tryrow .btn").bounding_box(); fig = await pg.locator(".ba").bounding_box(); assert box["height"] >= 44 and box["y"] >= fig["y"] + fig["height"] and await pg.evaluate("document.documentElement.scrollWidth <= innerWidth")
        await shot(pg, "try-2-the-button", full=True)

        # ---- one tap: the room, with the look the business sent. No door, no sign-in, no access code, and no AI asked for anything.
        seen = []; await pg.expose_function("sawDoor", lambda ids: seen.append(ids))
        await pg.add_init_script("addEventListener('DOMContentLoaded', () => { const look = () => window.sawDoor([...document.querySelectorAll('#startBtn, #hero, #dash, #setup')].filter((e) => e.offsetParent !== null).map((e) => e.id).join(',')); look(); const t = setInterval(look, 60); setTimeout(() => clearInterval(t), 6000); })")
        await pg.tap(".tryrow .btn"); await pg.wait_for_function("typeof S === 'object' && " + OPEN, timeout=60000); await pg.wait_for_timeout(600)
        assert set(seen) == {""}, set(seen)                                       # at no moment was the door, the dashboard or the photo step on the screen
        assert sorted(await pg.evaluate(SHOWN)) == ["quotedNote"] or sorted(await pg.evaluate(SHOWN)) == ["finishBtn", "quotedNote"], await pg.evaluate(SHOWN)
        assert await pg.inner_text("#quotedText") == NOTE and await pg.get_attribute("#quotedBack", "href") == "proposal.html#" + token and await pg.inner_text("#quotedBack") == "Back to my proposal"
        assert await pg.evaluate("[S.paint.walls, S.floorKey]") == look and await pg.evaluate("[S.from.token, S.from.n, S.from.by, S.ans, S.pro, Acct.kept(), !!Acct.user]") == [token, 0, "Cedar Lane Painting", {}, None, False, False]
        assert await pg.evaluate("[S.pic.emptying, S.step, V.length, !!S.scan && typeof S.scan === 'object']") == ["ready", "design", 1, True] and await pg.evaluate("document.getElementById('code').value") == ""
        assert AI(asked) == [], asked                                            # nothing was sent to any AI to open it
        assert "Patch the ceiling crack" not in await pg.content() and str(price) not in await pg.inner_text("body")      # nothing of the business's price came along
        await toast(pg, "Your room, as Cedar Lane Painting sent it.")
        assert await pg.evaluate("document.documentElement.scrollWidth <= innerWidth")
        await shot(pg, "try-3-the-room")
        # colors and floors change at once, as for anyone; there is no way to a price from here
        await pg.evaluate("(() => { setPaint('walls', '#2F4058'); setFloor('walnut'); renderAll(); })()"); await pg.wait_for_timeout(400)
        assert await pg.evaluate("[S.paint.walls, S.floorKey]") == ["#2F4058", "walnut"] and await pg.locator("#finishBtn").is_visible() and not await pg.locator("#priceBtn").is_visible()
        await pg.evaluate("document.getElementById('priceBtn').click()"); await pg.wait_for_timeout(300); assert await pg.evaluate("S.step") == "design"
        for tab in ("ask", "versions", "change"):
            await pg.tap("#tabBar [data-tab=%s]" % tab); await pg.wait_for_timeout(200); assert not await pg.locator("#priceBtn").is_visible() and not await pg.locator("#roomRow").is_visible(), tab
        assert AI(asked) == []
        await shot(pg, "try-4-another-look")

        # ---- back to the proposal by the arrow (two taps), and in again: the look being tried is still there
        await pg.evaluate("document.getElementById('againBtn').click()"); await toast(pg, "Tap the arrow again to go back to your proposal.")
        await pg.evaluate("document.getElementById('againBtn').click()"); await pg.wait_for_url("**/proposal.html#" + token); await pg.wait_for_selector("#open:not([hidden])")
        await pg.tap(".tryrow .btn"); await pg.wait_for_function("typeof S === 'object' && " + OPEN, timeout=60000)
        assert await pg.evaluate("[S.paint.walls, S.floorKey]") == ["#2F4058", "walnut"]; await toast(pg, "Your room, with the look you were trying.")

        # ---- before any AI step: their yes, and the access code while the preview is private. Nothing leaves the page before it.
        await pg.wait_for_timeout(500); await pg.locator("#finishBtn").click(); await pg.wait_for_selector("#tryPop:not([hidden])")
        assert AI(asked) == [] and not await pg.evaluate("S.busy") and await pg.locator("#tryCodeField").is_visible()
        assert (await pg.inner_text("#tryWhy")).endswith("It is HueQuote’s own feature, not part of your proposal from Cedar Lane Painting.") and await pg.inner_text("#tryGo") == "Continue"
        box = await pg.locator("#tryBox").bounding_box(); assert box["x"] >= 0 and box["x"] + box["width"] <= 390
        await shot(pg, "try-5-the-yes")
        await pg.tap("#tryGo"); assert await pg.inner_text("#tryMsg") == "Type the access code. HueQuote is in private preview."
        await pg.fill("#tryCode", CODE); await pg.tap("#tryGo"); assert await pg.inner_text("#tryMsg") == "Tick the box to agree, or close this to keep changing colors and floors." and AI(asked) == []
        await pg.tap("#tryClose"); assert not await pg.locator("#tryPop").is_visible() and await pg.evaluate("[S.paint.walls, V.length]") == ["#2F4058", 1]      # closed: nothing happened, the room is as it was
        # the same stop for anything else that would send the photo to an AI before the yes
        assert await pg.evaluate("fetch('/api/scan', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }).then(async (r) => [r.status, (await r.json()).error])") == [403, "Agree to the AI step first, then try again."]
        assert AI(asked) == [] and await pg.locator("#tryPop").is_visible(); await pg.tap("#tryClose")
        await pg.locator("#finishBtn").click(); await pg.wait_for_selector("#tryPop:not([hidden])"); await pg.fill("#tryCode", CODE); await pg.check("#tryConsent"); await pg.tap("#tryGo")
        await pg.wait_for_function("V.length === 2 && !S.busy && S.pic.baked", timeout=120000)      # made real, with the code and the yes
        assert "POST lab/finish" in AI(asked) and not await pg.locator("#tryPop").is_visible() and await pg.evaluate("document.getElementById('tryCode').value") == ""
        assert await pg.evaluate("document.documentElement.classList.contains('quoted')") and not await pg.locator("#priceBtn").is_visible() and await pg.inner_text("#quotedText") == NOTE
        await pg.evaluate("(() => { setPaint('walls', '#7A8B6F'); renderAll(); })()"); n = len(AI(asked)); await pg.wait_for_timeout(300); await pg.locator("#finishBtn").click()      # once said, it is not asked again in this visit
        await pg.wait_for_function("V.length === 3 && !S.busy", timeout=120000); assert not await pg.locator("#tryPop").is_visible() and len(AI(asked)) > n

        # ---- signed in and saved: pictures they made are kept, in a project named for the business; it is still a room from a proposal
        await pg.tap("#tabBar [data-tab=versions]"); await pg.tap("#versionsCard .saveroom"); await pg.wait_for_selector("#acctPop:not([hidden])"); await pg.evaluate(GOOGLE % "dana@example.com")
        await pg.wait_for_selector("#acctKind:not([hidden])"); await pg.tap("#acctKind [data-kind=home]"); await toast(pg, "Saved to My projects.")
        await pg.wait_for_function("Acct.kept() && Acct.projects.length === 1 && Acct.projects[0].rooms[0].whole", timeout=60000)
        assert await pg.evaluate("[Acct.projects[0].name, Acct.projects[0].rooms[0].name, 'range' in Acct.projects[0].rooms[0].summary]") == ["From Cedar Lane Painting", "Room 1", False]
        assert await pg.evaluate("document.documentElement.classList.contains('quoted')") and not await pg.locator("#priceBtn").is_visible()
        await pg.goto(BASE); await pg.wait_for_function("Acct.ready && Acct.arrived && !!Acct.user"); assert await pg.locator("#startBtn").is_visible() and not await pg.evaluate("document.documentElement.classList.contains('quoted')")
        await pg.evaluate("Acct.open()"); await pg.wait_for_selector("#projList .proj"); await pg.locator("#projList .proj .chip.main").first.tap()
        await pg.wait_for_function("!!S.pic && Acct.kept() && !document.getElementById('stage').hidden && document.getElementById('acctPop').hidden", timeout=60000)
        assert await pg.evaluate("[document.documentElement.classList.contains('quoted'), S.from.token, S.from.by, V.length]") == [True, token, "Cedar Lane Painting", 3] and not await pg.locator("#priceBtn").is_visible() and not await pg.locator("#roomRow").is_visible()
        assert await pg.inner_text("#quotedText") == NOTE
        await pg.evaluate("document.getElementById('priceBtn').click()"); await pg.wait_for_timeout(300); assert await pg.evaluate("S.step") == "design"
        await shot(pg, "try-6-saved-and-opened-again")
        await pg.evaluate("document.getElementById('againBtn').click()"); await toast(pg, "Tap the arrow again to go back to your proposal. This room is saved in My projects.")
        await pg.evaluate("document.getElementById('againBtn').click()"); await pg.wait_for_url("**/proposal.html#" + token)
        # a room of their own is a room like any other: it has its price button
        await pg.goto(BASE); await pg.wait_for_function("Acct.ready && Acct.arrived"); await pg.set_input_files("#library", ROOM); await pg.wait_for_selector("#setup:not([hidden])"); await pg.fill("#code", CODE); await pg.check("#consent"); await pg.click("#buildBtn")
        await pg.wait_for_selector("#stage:not([hidden])", timeout=60000); assert not await pg.evaluate("document.documentElement.classList.contains('quoted')") and await pg.locator("#priceBtn").is_visible() and await pg.evaluate("S.from") is None and not await pg.locator("#quotedNote").is_visible()

        # ---- on a computer, opened by the business itself while signed in: the same room from a proposal, and no dashboard on the way
        await pro.set_viewport_size({"width": 1440, "height": 900}); seen2 = []; await pro.expose_function("sawDoor", lambda ids: seen2.append(ids))
        await pro.add_init_script("addEventListener('DOMContentLoaded', () => { const look = () => window.sawDoor([...document.querySelectorAll('#startBtn, #hero, #dash, #setup')].filter((e) => e.offsetParent !== null).map((e) => e.id).join(',')); look(); const t = setInterval(look, 60); setTimeout(() => clearInterval(t), 6000); })")
        await pro.goto(BASE + "#p=%s.0" % token); await pro.wait_for_function("typeof S === 'object' && " + OPEN, timeout=60000); await pro.wait_for_timeout(600)
        assert set(seen2) == {""}, set(seen2)
        assert await pro.evaluate("[S.paint.walls, S.floorKey, S.pro, document.documentElement.classList.contains('prodash') && document.getElementById('dash').offsetParent !== null]") == look + [None, False]
        assert not await pro.locator("#priceBtn").is_visible() and not await pro.locator("#proSend").is_visible() and not await pro.locator("#roomTabs").is_visible() and await pro.evaluate("document.getElementById('roomTabs').children.length") == 0 and await pro.inner_text("#quotedText") == NOTE and await pro.evaluate("document.documentElement.scrollWidth <= innerWidth")
        await shot(pro, "try-7-computer")

        # ---- the business's choice: No. The proposal has no button, its room does not open, and No is what the form offers next time.
        await pro.set_viewport_size({"width": 390, "height": 844}); await pro.goto(BASE); await pro.wait_for_function("Acct.ready && Acct.arrived && !!Acct.user")
        await pro.evaluate("Acct.openProject(Acct.projects[0].id)"); await pro.wait_for_function("!!S.pic && Acct.kept() && !document.getElementById('stage').hidden", timeout=60000)
        await see_price(pro, {}); off = await send(pro, "Sam Ortiz", edit="no"); off_token = off.split("#")[1]
        await pro.wait_for_function("Acct.user.business.edit === false")
        other = await b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True); cust = await other.new_page(); watch(cust, [], errs)
        await cust.goto(off); await cust.wait_for_selector("#open:not([hidden])"); await cust.wait_for_timeout(400); assert await cust.locator(".tryrow").count() == 0 and await cust.locator(".ba").count() == 1
        await cust.goto(BASE + "#p=%s.0" % off_token); await cust.wait_for_selector("#tryBack:not([hidden])")
        assert await cust.inner_text("#tryTitle") == "This room did not open" and await cust.inner_text("#tryText") == "This room can no longer be opened from the proposal." and await cust.get_attribute("#tryBack", "href") == "proposal.html#" + off_token
        assert not await cust.locator("#startBtn").is_visible() and not await cust.locator("#stage").is_visible()
        await pro.locator("#proSend").click(); await pro.wait_for_selector("#propPop:not([hidden])", timeout=60000); await pro.wait_for_timeout(300)
        assert await pro.evaluate("[...document.querySelectorAll('#propEdit .chip')].map((c) => c.textContent + (c.getAttribute('aria-pressed') === 'true' ? '*' : ''))") == ["Yes", "No*"]; await pro.tap("#propClose")

        # ---- withdrawn: the room no longer opens, and the card says why, with the way back
        await pro.evaluate("fetch('/api/account/proposals/%s/withdraw', { method: 'POST', headers: { 'X-Account': localStorage.getItem('hqAccount') } }).then((r) => r.status)" % token)
        await cust.goto(BASE); await cust.goto(BASE + "#p=%s.0" % token); await cust.wait_for_selector("#tryBack:not([hidden])")
        assert await cust.inner_text("#tryText") == "This proposal was withdrawn, so its room can no longer be opened." and await cust.locator("#tryHome").is_visible()
        await shot(cust, "try-8-withdrawn")
        await cust.goto(BASE + "#p=%s.7" % ("A" * 32)); await cust.wait_for_function("document.getElementById('tryText').textContent.startsWith('This room can no longer')"); await cust.wait_for_selector("#tryBack:not([hidden])"); assert await cust.inner_text("#tryText") == "This room can no longer be opened from the proposal."
        # an address that is not such a link is the door, as ever
        await cust.goto(BASE + "#p=short.0"); await cust.reload(); await cust.wait_for_function("Acct.ready && Acct.arrived"); assert await cust.locator("#startBtn").is_visible() and not await cust.locator("#tryWait").is_visible()
        assert not errs, errs
        await b.close()
    print("try: ok")

asyncio.run(main())
