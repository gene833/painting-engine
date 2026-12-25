"""Tap through the Google top-rated list and the owner's outreach list in a phone-size browser.

    python tests/run_local.py &        (stand-in AI and stand-in Google, throwaway database)
    python tests/browser_google.py [folder for screenshots]
"""
import asyncio, os, sys
from playwright.async_api import async_playwright

BASE = "http://localhost:8765/"
CODE, OWNER = "local-test-access-code-000000", "local-owner-password"
ROOM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "room.jpg")
SHOTS = sys.argv[1] if len(sys.argv) > 1 else None


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
        ctx = await b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
        await ctx.grant_permissions(["clipboard-read", "clipboard-write"])
        errors = []

        async def page(url):
            pg = await ctx.new_page()
            pg.on("pageerror", lambda e: errors.append(str(e)))
            await pg.goto(url)
            return pg

        async def shot(pg, name):
            if SHOTS:
                await pg.screenshot(path=os.path.join(SHOTS, name + ".png"), full_page=True)

        # owner: one verified painter for the zip, so Google fills the other four places
        ad = await page(BASE + "admin.html")
        await ad.fill("#password", OWNER); await ad.click("#gateForm button"); await ad.wait_for_selector("#panel:not([hidden])")
        tag = os.urandom(3).hex()
        await ad.click("#addPainter"); await ad.fill("#f-business", "Verified " + tag); await ad.fill("#f-phone", "609-555-0199"); await ad.fill("#f-zips", "08998")
        await ad.set_checked("#f-verified", True); await ad.click("#savePainter"); await ad.wait_for_selector("#painterForm", state="hidden")

        # customer: photo, estimate, zip, then the painter screen
        cu = await page(BASE + "paint-flow.html")
        await cu.fill("#token", CODE); await cu.click("#startBtn")
        await cu.set_input_files("#library", [ROOM]); await cu.wait_for_function("document.querySelectorAll('#slots img').length === 1"); await cu.check("#consent")
        await cu.click("#analyzeBtn"); await cu.wait_for_function("location.hash === '#studio'", timeout=120000)
        await cu.locator("#swatches .sw").nth(0).click(); await cu.click("#s-studio > .btn"); await cu.click("#priceBtn"); await cu.wait_for_function("location.hash === '#price'")
        await cu.click("#sendBtn"); await cu.fill("#zip", "08998"); await cu.click("#zipNext"); await cu.wait_for_function("location.hash === '#pick'")
        verified = await cu.evaluate("[...document.querySelectorAll('#pickList .pickrow strong')].map(e => e.textContent)")
        listed = await cu.evaluate("[...document.querySelectorAll('#googleList .pickrow strong')].map(e => e.textContent)")
        assert [v for v in verified if v == "Verified " + tag] and len(verified) + len(listed) == 5, (verified, listed)        # Google fills the list up to five
        assert listed[0] == "Brightside Painting Co" and "Five Star Finish" not in listed[:2], listed                          # 4.8 from 212 reviews outranks 5.0 from 3
        assert "Not A Painter Builders" not in listed and "Far Away Painting" not in listed
        box = await cu.inner_text("#googleBox")
        assert await cu.inner_text("#googleTitle") == "Top rated on Google near 08998" and "Google Maps" in box and "have not joined Paint Studio" in box
        assert "4.8 ★ from 212 Google reviews" in box and "our painters" not in (await cu.inner_text("#s-pick")).lower()
        assert await cu.locator("#googleBox .gmaps").get_attribute("translate") == "no"
        assert (await cu.locator("#googleList .glink").first.get_attribute("href")).startswith("https://maps.google.com/")
        if len(verified) == 1:
            await cu.locator("#pickList .pickrow").nth(0).click()
        await cu.locator("#googleList .pickrow").nth(0).click(); await cu.locator("#googleList .pickrow").nth(1).click()
        if len(verified) == 1:
            assert await cu.locator("#googleList .pickrow").nth(2).is_disabled()                                               # three is the most, across both lists
        await shot(cu, "g1-pick")
        picked_verified = len(verified) == 1
        await cu.click("#pickNext")
        note = await cu.inner_text("#cGoogleNote")
        assert "from Google’s list" in note and "not joined Paint Studio" in note
        await cu.fill("#cFirst", "Dana"); await cu.fill("#cTown", "Testville"); await cu.fill("#cPhone", "6095550142"); await cu.check("#cAgree")
        await shot(cu, "g2-contact")
        await cu.click("#contactSend")
        await cu.wait_for_function("location.pathname.endsWith('status.html')", timeout=60000); await cu.wait_for_selector("#open:not([hidden])")
        await cu.wait_for_function("document.getElementById('replies').innerText.includes('Brightside Painting Co')")           # the name comes from Google when the page opens
        seen = await cu.inner_text("#open")
        assert await cu.inner_text("#title") == "Your request is in" and "We are reaching out to" in seen and "Google Maps" in await cu.inner_text("#replies")
        assert "555-017" not in seen                                                                                             # no phone number before choosing
        await shot(cu, "g3-status")

        # owner: the outreach list has both, with phone numbers from Google and a job link each
        await ad.click("#refresh"); await ad.click("[data-tab=outreach]"); await ad.wait_for_selector("#outList .card")
        await ad.wait_for_function("document.querySelectorAll('#outList .card').length >= 2")
        first = ad.locator("#outList .card", has_text="Brightside Painting Co").first
        text = await first.inner_text()
        assert "Call (609) 555-0171" in text and "Painter job for Dana, Testville 08998" in text and "Not opened yet" in text and "Google Maps" in await ad.inner_text("#outCredit")
        await first.locator("button", has_text="Copy job link").click()
        link = await ad.evaluate("navigator.clipboard.readText()")
        assert "/job.html#" in link and len(link.split("#")[1]) >= 32
        await first.locator("select").select_option("called")
        await ad.wait_for_function("[...document.querySelectorAll('#outList .card')].some(c => c.innerText.includes('Brightside Painting Co') && c.querySelector('.badge').textContent === 'Called')")
        await ad.fill("#checkZip", "08998"); await ad.click("#checkGo"); await ad.wait_for_selector("#checkList .line")
        assert "1. Brightside Painting Co · 4.8 ★ from 212 reviews" in await ad.inner_text("#checkList") and "Google lookups used today" in await ad.inner_text("#checkList")
        # the same check for the other two trades: flooring companies and general contractors each get their own list
        await ad.select_option("#checkTrade", "flooring"); await ad.click("#checkGo"); await ad.wait_for_function("document.getElementById('checkList').textContent.includes('Flooring')")
        found = await ad.inner_text("#checkList")
        assert "1. Garden State Flooring" in found and "Crafted Surfaces" in found and "Windsor Carpet & Tile" in found and "Floor Depot" not in found and "Painting" not in found
        await ad.select_option("#checkTrade", "general"); await ad.click("#checkGo"); await ad.wait_for_function("document.getElementById('checkList').textContent.includes('Builders')")
        found = await ad.inner_text("#checkList")
        assert "1. Not A Painter Builders" in found and "Mercer Home Remodeling" in found and "Flooring" not in found and "Brightside" not in found
        await shot(ad, "g4-outreach")

        # the painter the owner called opens the link and replies; the customer chooses them and only then sees their phone
        pa = await page(link); await pa.wait_for_selector("#job:not([hidden])")
        assert "Dana" in await pa.inner_text("main") and "0142" not in await pa.inner_text("main")
        await pa.click("[data-answer=counter]"); await pa.fill("#price", "1180"); await pa.click("#send")
        await pa.wait_for_function("document.getElementById('replyTitle').textContent.includes('$1,180')")
        await cu.reload(); await cu.wait_for_selector("#open:not([hidden])")
        await cu.wait_for_function("document.getElementById('title').textContent === '1 reply so far'")
        await cu.locator(".reply .btn").first.click()
        assert "Brightside Painting Co" in await cu.inner_text("#confirmTitle") or "A painter from Google" in await cu.inner_text("#confirmTitle")
        await cu.click("#confirmYes"); await cu.wait_for_selector("#matched:not([hidden])")
        await cu.wait_for_function("document.getElementById('matchedContact').innerText.includes('(609) 555-0171')", timeout=30000)
        assert "You chose Brightside Painting Co" == await cu.inner_text("#matchedTitle")
        await shot(cu, "g5-matched")
        await pa.reload(); await pa.wait_for_selector("#chosen:not([hidden])"); assert "(609) 555-0142" in await pa.inner_text("#chosenContact")

        # owner: the other Google painter joins and becomes one of the owner's painters
        await ad.click("#refresh"); await ad.wait_for_function("[...document.querySelectorAll('#outList .card')].some(c => c.innerText.includes('The customer chose them'))")
        other = ad.locator("#outList .card", has_text="Windsor Pro Painters").first
        await other.locator("button", has_text="Joined").click(); await ad.wait_for_selector("#painterForm:not([hidden])")
        join = await ad.inner_text("#joinNote")
        assert "Windsor Pro Painters" in join and "(609) 555-0172" in join and await ad.input_value("#f-business") == "" and await ad.input_value("#f-zips") == "08998" and await ad.input_value("#f-trade") == "painter"   # shown for reference, typed in by the owner
        await shot(ad, "g6-joined-form")
        await ad.fill("#f-business", "Windsor Pro " + tag); await ad.fill("#f-phone", "609-555-0172"); await ad.set_checked("#f-verified", True); await ad.click("#savePainter")
        await ad.wait_for_selector("#tab-outreach:not([hidden])")
        await ad.wait_for_function("[...document.querySelectorAll('#outList .card')].some(c => c.innerText.includes('Windsor Pro " + tag + "') && c.querySelector('.badge').textContent === 'Joined')")

        # the terms and privacy pages say what Google requires
        tp = await page(BASE + "terms.html")
        assert "includes Google Maps features and content" in await tp.inner_text("main") and await tp.locator("a[href='https://maps.google.com/help/terms_maps/']").count() == 1
        await tp.goto(BASE + "privacy.html"); assert "Google Privacy Policy" in await tp.inner_text("main")
        for pg in (cu, ad, pa, tp):
            assert await pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), "sideways overflow"
        assert not errors, errors
        print("google list and outreach: ok", "(picked a verified painter too)" if picked_verified else "")
        await b.close()

asyncio.run(main())
