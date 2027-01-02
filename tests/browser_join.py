"""Pros join (V62), in a real browser, against the local stand-in server (tests/run_local.py, where Google is stood in
for: the "signed note" is test:<email>). A business account asks to be listed from its dashboard; the owner sees the
ask on the owner page and approves or declines it; only an approved business is offered to a homeowner in its zip
codes. The business pauses, resumes and changes its listing. Nothing here asks an AI for anything.

    python tests/run_local.py &        then        python tests/browser_join.py [folder for screenshots]
"""
import asyncio, json, os, sys
from playwright.async_api import async_playwright

BASE = "http://localhost:8765/"; CODE = "local-test-access-code-000000"; OWNER = "local-owner-password"
SHOTS = sys.argv[1] if len(sys.argv) > 1 else ""
TAG = os.urandom(3).hex()                                    # so a second run against the same database still works
NAME = "Cedar Lane " + TAG
ZIP, ZIP2, ZIP3 = "08" + str(int(TAG[:3], 16) % 900 + 100), "07" + str(int(TAG[3:], 16) % 900 + 100), "06111"
GOOGLE = "Acct.withGoogle({ credential: 'test:%s' })"
SEEN = "document.documentElement.classList.contains('prodash') && document.getElementById('dash').offsetParent !== null"
CARD = "[document.getElementById('leadLine').textContent, document.getElementById('leadFine').textContent, [...document.querySelectorAll('#leadActs button')].filter((b) => !b.hidden).map((b) => b.textContent)]"
ASKS = "[...document.querySelectorAll('#askList > .card')].map((c) => c.innerText.replace(/\\s+/g, ' ').trim())"


async def shot(pg, name, full=False):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True); await pg.wait_for_timeout(450); await pg.screenshot(path=os.path.join(SHOTS, name + ".png"), full_page=full)


async def toast(pg, text):
    await pg.wait_for_function("document.getElementById('toast').classList.contains('on') && document.getElementById('toast').textContent.includes(%s)" % json.dumps(text), timeout=30000)


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        ctx = await b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        errs = []

        async def page(url):
            pg = await ctx.new_page(); pg.on("pageerror", lambda e: errs.append(str(e))); await pg.goto(url); return pg

        async def offered(zip_code, trade="painter"):
            """What a homeowner in that zip code is offered for that trade: the businesses HueQuote has checked."""
            r = await ctx.request.get(BASE + "api/match/painters?zip=%s&trade=%s" % (zip_code, trade), headers={"Authorization": "Bearer " + CODE})
            return [x["business"] for x in (await r.json())["painters"]]

        async def again(pg):
            """The page is opened again, as the business would on another day: the listing is read from the server."""
            await pg.reload(); await pg.wait_for_function("Acct.ready && Acct.arrived && !!Acct.user"); await pg.wait_for_function(SEEN)

        # ---- a visitor and a home account see no way to be listed
        pg = await page(BASE); await pg.wait_for_function("Acct.ready && Acct.arrived && typeof proHook === 'object' && !!proHook")
        assert not await pg.locator("#dashLeads").is_visible()
        await pg.tap("#acctBtn"); await pg.wait_for_selector("#acctPop:not([hidden])"); await pg.evaluate(GOOGLE % ("holly-%s@example.com" % TAG))
        await pg.wait_for_selector("#acctKind:not([hidden])"); await pg.tap("#acctKind [data-kind=home]"); await pg.wait_for_function("Acct.user && Acct.user.kind === 'home'"); await pg.tap("#acctClose")
        assert not await pg.locator("#dashLeads").is_visible() and await pg.evaluate("Acct.listing") is None
        await pg.evaluate("Acct.open()"); await pg.tap("#signOut"); await toast(pg, "Signed out.")

        # ---- a business account: the dashboard's first card is the way to be listed
        await pg.tap("#acctBtn"); await pg.wait_for_selector("#acctPop:not([hidden])"); await pg.evaluate(GOOGLE % ("sam-%s@example.com" % TAG))
        await pg.wait_for_selector("#acctKind:not([hidden])"); await pg.tap("#acctKind [data-kind=pro]"); await pg.wait_for_function("Acct.user && Acct.user.kind === 'pro'"); await pg.tap("#acctClose")
        await pg.wait_for_function(SEEN); await pg.wait_for_selector("#dashLeads:not([hidden])")
        assert await pg.evaluate(CARD) == ["Get listed for leads", "Homeowners near you who need your trade can pick you for their job. Joining is free.", ["Get listed"]]
        order = await pg.evaluate("['dashLeads', 'dashNeeds', 'dashNums', 'dashPropsBox', 'dashProjsBox'].map((id) => Math.round(document.getElementById(id).getBoundingClientRect().top))"); assert order == sorted(order) and len(set(order)) == 5, order
        assert await pg.evaluate("document.documentElement.scrollWidth <= innerWidth")
        await shot(pg, "join-1-dashboard-card")
        # its business details first, so the form starts from them
        await pg.tap("#dashBiz"); await pg.wait_for_selector("#bizPop:not([hidden])"); await pg.fill("#bizName", NAME); await pg.fill("#bizPhone", "609 555 0110"); await pg.fill("#bizReg", "13VH01234500"); await pg.tap("#bizSave")
        await pg.wait_for_function("document.getElementById('dashName').textContent === %s" % json.dumps(NAME))

        # ---- the form: what is missing is said in words, one thing at a time; nothing is sent until it is whole
        sent = []; pg.on("request", lambda r: sent.append(r.url.split("/api/", 1)[1]) if r.method == "POST" and "/api/account/listing" in r.url else None)
        await pg.tap("#leadJoin"); await pg.wait_for_selector("#joinPop:not([hidden])")
        assert await pg.inner_text("#joinTitle") == "Get listed for leads" and await pg.inner_text("#joinSave") == "Ask to be listed" and not await pg.locator("#joinAgain").is_visible()
        assert await pg.inner_text("#joinWhy") == "Homeowners near you who need your trade can pick you for their job. Joining is free. HueQuote checks each business before listing it." and await pg.evaluate("document.getElementById('leadJoin').classList.contains('main')")
        assert [await pg.input_value(i) for i in ("#joinName", "#joinReg", "#joinPhone", "#joinEmail", "#joinZips", "#joinTowns")] == [NAME, "13VH01234500", "(609) 555-0110", "sam-%s@example.com" % TAG, "", ""]
        assert await pg.evaluate("[...document.querySelectorAll('#joinTrade .chip, #joinInsured .chip')].every((c) => c.getAttribute('aria-pressed') === 'false')")
        await shot(pg, "join-2-form", full=True)
        say = lambda: pg.inner_text("#joinMsg")
        await pg.tap("#joinSave"); assert await say() == "Choose your trade."
        await pg.tap("#joinTrade [data-trade=painter]"); await pg.tap("#joinSave"); assert await say() == "Add the zip codes you cover."
        await pg.fill("#joinZips", "%s, %s" % (ZIP, ZIP2)); await pg.tap("#joinSave"); assert await say() == "Say whether you are insured."
        await pg.fill("#joinReg", ""); await pg.tap("#joinSave"); assert await say() == "Add your registration or license number."
        await pg.fill("#joinReg", "13VH01234500"); await pg.tap("#joinInsured [data-insured=yes]"); await pg.fill("#joinTowns", "East Windsor, Cranbury"); await pg.fill("#joinContact", "Sam Cedar")
        assert sent == []
        # what the server says of a form is said on the form too
        await pg.fill("#joinZips", "%s, 12345, 1234x" % ZIP); await pg.tap("#joinSave")
        await pg.wait_for_selector("#joinMsg:not([hidden])"); assert await say() == "Enter a 5-digit zip code" and await pg.locator("#joinPop").is_visible()
        await pg.fill("#joinZips", "%s, %s" % (ZIP, ZIP2)); await pg.tap("#joinSave"); await toast(pg, "Thanks. We will email you when HueQuote has looked.")
        assert not await pg.locator("#joinPop").is_visible()
        line, fine, acts = await pg.evaluate(CARD)
        assert line == "Waiting for approval" and fine == "Painting in %s, %s. HueQuote checks each business before listing it. We will email you at sam-%s@example.com." % (ZIP, ZIP2, TAG) and acts == ["Change"], (line, fine, acts)
        assert await offered(ZIP) == []                                                                     # asked is not listed
        await shot(pg, "join-3-waiting")

        # ---- the owner page: the ask, with what to check; Approve makes it a Verified pro
        ad = await page(BASE + "admin.html"); await ad.fill("#password", OWNER); await ad.click("#gateForm button"); await ad.wait_for_selector("#askBox:not([hidden])", timeout=20000)
        mine = lambda cards: [c for c in cards if NAME in c]
        (card,) = mine(await ad.evaluate(ASKS))
        for part in (NAME, "Painter", "Reg. 13VH01234500", "Says insured", "Covers %s, %s · East Windsor, Cranbury" % (ZIP, ZIP2), "Sam Cedar · (609) 555-0110 · sam-%s@example.com · account sam-%s@example.com" % (TAG, TAG), "Approve", "Decline"):
            assert part in card, (part, card)
        assert "Was listed" not in card and await ad.evaluate("document.documentElement.scrollWidth <= innerWidth")
        await shot(ad, "join-4-owner-asked", full=True)
        row = ad.locator("#askList > .card", has_text=NAME)
        await row.get_by_role("button", name="Approve").click(); await ad.wait_for_function("![...document.querySelectorAll('#askList > .card')].some((c) => c.innerText.includes(%s))" % json.dumps(NAME))
        pro = await ad.evaluate("(n) => [...document.querySelectorAll('#painterRows tr')].find((r) => r.innerText.includes(n)).innerText.replace(/\\s+/g, ' ')", NAME)
        assert "Verified" in pro and "Painter" in pro and ZIP in pro, pro
        assert await offered(ZIP) == [NAME] and await offered(ZIP2) == [NAME] and await offered(ZIP3) == [] and await offered(ZIP, "flooring") == []

        # ---- the business: listed; it pauses and resumes by itself
        await again(pg)
        assert await pg.evaluate(CARD) == ["Listed for leads", "Painting in %s, %s. Homeowners there can pick you. When one does, we email you the job." % (ZIP, ZIP2), ["Change", "Pause"]]
        await shot(pg, "join-5-listed")
        await pg.tap("#leadPause"); await toast(pg, "Paused. Homeowners do not see you until you resume.")
        assert await pg.evaluate(CARD) == ["Listing paused", "Painting in %s, %s. Homeowners do not see you until you resume." % (ZIP, ZIP2), ["Change", "Resume"]] and await offered(ZIP) == []
        await pg.tap("#leadPause"); await toast(pg, "You are listed again."); assert (await pg.evaluate(CARD))[0] == "Listed for leads" and await offered(ZIP) == [NAME]
        # its area changes at once; the form says so by its button
        await pg.tap("#leadJoin"); await pg.wait_for_selector("#joinPop:not([hidden])")
        assert await pg.inner_text("#joinWhy") == "Your area and how to reach you change as soon as you save." and not await pg.evaluate("document.getElementById('leadJoin').classList.contains('main')")
        assert await pg.inner_text("#joinTitle") == "Your listing" and await pg.inner_text("#joinSave") == "Save" and await pg.input_value("#joinZips") == "%s, %s" % (ZIP, ZIP2) and await pg.input_value("#joinContact") == "Sam Cedar"
        assert await pg.evaluate("document.querySelector('#joinTrade [data-trade=painter]').getAttribute('aria-pressed') === 'true' && document.querySelector('#joinInsured [data-insured=yes]').getAttribute('aria-pressed') === 'true'")
        await pg.fill("#joinZips", "%s, %s, %s" % (ZIP, ZIP2, ZIP3)); assert not await pg.locator("#joinAgain").is_visible(); await pg.tap("#joinSave"); await toast(pg, "Saved.")
        assert (await pg.evaluate(CARD))[0] == "Listed for leads" and await offered(ZIP3) == [NAME]
        # a new name goes back to the owner, and the form says so before it is sent
        await pg.tap("#leadJoin"); await pg.wait_for_selector("#joinPop:not([hidden])"); await pg.fill("#joinName", NAME + " LLC")
        assert await pg.locator("#joinAgain").is_visible() and await pg.inner_text("#joinAgain") == "A new business name, trade or registration number goes back to HueQuote. Homeowners do not see you until it is approved again."
        await shot(pg, "join-6-change-needs-approval", full=True)
        await pg.tap("#joinSave"); await toast(pg, "Sent to HueQuote. You are off the list until it is approved again.")
        assert (await pg.evaluate(CARD))[0] == "Waiting for approval" and await offered(ZIP) == []

        # ---- the owner says no, with a note; the business reads it, changes what it sent and asks again
        await ad.reload(); await ad.fill("#password", OWNER); await ad.click("#gateForm button"); await ad.wait_for_selector("#askBox:not([hidden])", timeout=20000)
        (card,) = mine(await ad.evaluate(ASKS)); assert NAME + " LLC" in card and "Was listed: changed" in card
        row = ad.locator("#askList > .card", has_text=NAME)
        await row.get_by_role("button", name="Decline").click(); assert await row.locator("input").is_visible() and await row.get_by_role("button", name="Send the decline").is_visible()      # one more tap, with room for a note
        assert mine(await ad.evaluate(ASKS)) != []
        await row.locator("input").fill("The state lists this number under another name."); await row.get_by_role("button", name="Send the decline").click()
        await ad.wait_for_function("![...document.querySelectorAll('#askList > .card')].some((c) => c.innerText.includes(%s))" % json.dumps(NAME))
        await again(pg)
        assert await pg.evaluate(CARD) == ["Not listed", "HueQuote did not approve the listing: The state lists this number under another name. You can change it and ask again.", ["Change and ask again"]]
        await shot(pg, "join-7-declined")
        await pg.tap("#leadJoin"); await pg.wait_for_selector("#joinPop:not([hidden])"); assert await pg.input_value("#joinName") == NAME + " LLC" and await pg.inner_text("#joinSave") == "Ask to be listed"
        await pg.fill("#joinName", NAME); await pg.tap("#joinSave"); await toast(pg, "Thanks. We will email you when HueQuote has looked.")
        await ad.reload(); await ad.fill("#password", OWNER); await ad.click("#gateForm button"); await ad.wait_for_selector("#askBox:not([hidden])", timeout=20000)
        await ad.locator("#askList > .card", has_text=NAME).get_by_role("button", name="Approve").click()
        await ad.wait_for_function("![...document.querySelectorAll('#askList > .card')].some((c) => c.innerText.includes(%s))" % json.dumps(NAME))
        assert await offered(ZIP) == [NAME] and await ad.evaluate("(n) => [...document.querySelectorAll('#painterRows tr')].filter((r) => r.innerText.includes(n)).length", NAME) == 1      # the same pro, not a second one

        # ---- the owner takes it off the list, as for any pro: the business is told its listing is off, with no way to put itself back
        await ad.evaluate("""async (n) => { const p = painters.find((x) => x.business === n); await call('painters/' + p.id, 'PUT', { verified: false }); }""", NAME)
        await again(pg); assert await pg.evaluate(CARD) == ["Listing is off", "HueQuote has taken this listing off. Write to hello@huequote.com to ask about it.", []] and await offered(ZIP) == []
        await ad.evaluate("""async (n) => { const p = painters.find((x) => x.business === n); await call('painters/' + p.id, 'PUT', { verified: true }); }""", NAME)
        await again(pg); assert (await pg.evaluate(CARD))[0] == "Listed for leads"

        # ---- made a home account: no card, and homeowners are not offered it; a business account again: paused until it resumes
        await pg.evaluate("Acct.update({ kind: 'home' })"); await pg.wait_for_function("!(%s)" % SEEN); assert not await pg.locator("#dashLeads").is_visible() and await offered(ZIP) == []
        await pg.evaluate("Acct.update({ kind: 'pro' })"); await pg.wait_for_function(SEEN); await pg.wait_for_function("document.getElementById('leadLine').textContent === 'Listing paused'")
        await pg.tap("#leadPause"); await toast(pg, "You are listed again."); assert await offered(ZIP) == [NAME]

        # ---- on a computer: the card sits at the top of the wide column, its buttons beside the words
        wide = await b.new_context(viewport={"width": 1280, "height": 800}, storage_state=await ctx.storage_state())
        wp = await wide.new_page(); wp.on("pageerror", lambda e: errs.append(str(e))); await wp.goto(BASE); await wp.wait_for_function("Acct.ready && Acct.arrived && !!Acct.user"); await wp.wait_for_function(SEEN)
        await wp.wait_for_selector("#dashLeads:not([hidden])")
        box = await wp.evaluate("['leadLine', 'leadActs', 'dashNeeds', 'dashLeads'].map((id) => { const r = document.getElementById(id).getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top), Math.round(r.right), Math.round(r.bottom)]; })")
        assert box[1][0] > box[0][2] - 400 and box[1][0] > box[0][0] and box[2][1] >= box[3][3] and await wp.evaluate("document.documentElement.scrollWidth <= innerWidth"), box
        await wp.click("#leadJoin"); await wp.wait_for_selector("#joinPop:not([hidden])"); await wp.wait_for_timeout(600); fits = await wp.evaluate("(() => { const r = document.getElementById('joinBox').getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight && r.width <= 620; })()"); assert fits
        await shot(wp, "join-8-computer"); await wp.keyboard.press("Escape"); assert not await wp.locator("#joinPop").is_visible()

        assert errs == [], errs
        await b.close()
        print("pros join: ok (%s)" % NAME)


asyncio.run(main())
