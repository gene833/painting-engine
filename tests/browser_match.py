"""Tap through the painter-matching loop in a phone-size browser: owner, customer, two painters.

    python tests/run_local.py &        (stand-in AI, throwaway database)
    python tests/browser_match.py
"""
import asyncio, os
from playwright.async_api import async_playwright

BASE = "http://localhost:8765/"
CODE, OWNER = "local-test-access-code-000000", "local-owner-password"
ROOM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "room.jpg")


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

        # owner adds two verified painters and one that is not verified
        ad = await page(BASE + "admin.html")
        await ad.fill("#password", OWNER); await ad.click("#gateForm button"); await ad.wait_for_selector("#panel:not([hidden])")
        tag = os.urandom(3).hex()                                             # so a second run against the same database still works
        for name, phone, verified in (("Brightside " + tag, "609-555-0111", True), ("Cedar Lane " + tag, "609-555-0122", True), ("Unchecked " + tag, "609-555-0133", False)):
            await ad.click("#addPainter")
            await ad.fill("#f-business", name); await ad.fill("#f-phone", phone); await ad.fill("#f-zips", "08999"); await ad.fill("#f-towns", "Testville")
            await ad.set_checked("#f-verified", verified); await ad.click("#savePainter"); await ad.wait_for_selector("#painterForm", state="hidden")
        # and a verified flooring company and a general contractor for the same zip: a paint job is never shown them
        for name, trade in (("Floors " + tag, "flooring"), ("Builds " + tag, "general")):
            await ad.click("#addPainter"); assert await ad.input_value("#f-trade") == "painter"
            await ad.fill("#f-business", name); await ad.select_option("#f-trade", trade); await ad.fill("#f-zips", "08999"); await ad.set_checked("#f-verified", True)
            await ad.click("#savePainter"); await ad.wait_for_selector("#painterForm", state="hidden")
        badge = lambda name: ad.evaluate("(n) => [...document.querySelectorAll('#painterRows tr')].find(r => r.innerText.includes(n)).querySelector('.badge').textContent", name)
        assert [await badge("Floors " + tag), await badge("Builds " + tag), await badge("Brightside " + tag)] == ["Flooring", "General contractor", "Painter"]

        # customer: photo, estimate, then painters
        cu = await page(BASE + "paint-flow.html")
        await cu.fill("#token", CODE); await cu.click("#startBtn")
        await cu.set_input_files("#library", [ROOM]); await cu.wait_for_function("document.querySelectorAll('#slots img').length === 1"); await cu.check("#consent")
        await cu.click("#analyzeBtn"); await cu.wait_for_function("location.hash === '#studio'", timeout=120000)
        await cu.locator("#swatches .sw").nth(0).click(); await cu.click("#s-studio > .btn"); await cu.click("#priceBtn"); await cu.wait_for_function("location.hash === '#price'")
        assert await cu.inner_text("#s-price .eyebrow") == "Your estimate" and await cu.inner_text("#sendBtn") == "Get this price confirmed by a local painter"
        await cu.click("#sendBtn"); await cu.fill("#zip", "08999"); await cu.click("#zipNext"); await cu.wait_for_function("location.hash === '#pick'")
        names = await cu.evaluate("[...document.querySelectorAll('#pickList .pickrow strong')].map(e => e.textContent)")
        assert names == ["Brightside " + tag, "Cedar Lane " + tag], names             # verified painters only
        await cu.locator("#pickList .pickrow").nth(0).click(); await cu.locator("#pickList .pickrow").nth(1).click(); await cu.click("#pickNext")
        await cu.fill("#cFirst", "Dana"); await cu.fill("#cTown", "Testville"); await cu.fill("#cPhone", "6095550142")
        await cu.click("#contactSend"); assert "Tick the box" in await cu.inner_text("#contactMsg")       # nothing is sent without a yes
        await cu.check("#cAgree"); await cu.click("#contactSend")
        await cu.wait_for_function("location.pathname.endsWith('status.html')", timeout=60000); await cu.wait_for_selector("#open:not([hidden])")
        assert await cu.inner_text("#title") == "Sent to 2 painters"

        # owner copies each painter's private link
        await ad.click("#refresh"); await ad.click("[data-tab=jobs]"); await ad.wait_for_selector("#jobList .card")
        links = []
        for n in range(2):
            await ad.locator("#jobList .card").first.locator("button", has_text="Copy painter link").nth(n).click()
            links.append(await ad.evaluate("navigator.clipboard.readText()"))
        assert all("/job.html#" in link and len(link.split("#")[1]) >= 32 for link in links) and links[0] != links[1]

        # painters: first name and town only, then two different replies
        p1 = await page(links[0]); await p1.wait_for_selector("#job:not([hidden])")
        seen = await p1.inner_text("main")
        assert "Dana" in seen and "Testville" in seen and "0142" not in seen and "@" not in seen
        await p1.click("[data-answer=accept]"); await p1.click("#send"); await p1.wait_for_function("document.getElementById('replyTitle').textContent.startsWith('Your reply:')")
        p2 = await page(links[1]); await p2.wait_for_selector("#job:not([hidden])")
        await p2.click("[data-answer=counter]"); await p2.fill("#price", "1150"); await p2.fill("#note", "Two coats."); await p2.click("#send")
        await p2.wait_for_function("document.getElementById('replyTitle').textContent.includes('$1,150')")

        # customer sees both replies side by side, chooses the first
        await cu.reload(); await cu.wait_for_selector("#open:not([hidden])")
        assert await cu.inner_text("#title") == "2 replies so far" and "$1,150" in await cu.inner_text("#replies") and "Two coats." in await cu.inner_text("#replies")
        await cu.locator(".reply .btn").nth(0).click(); await cu.click("#confirmYes"); await cu.wait_for_selector("#matched:not([hidden])")
        assert "(609) 555-0111" in await cu.inner_text("#matchedContact")

        # only the chosen painter gets the customer's number
        await p1.reload(); await p1.wait_for_selector("#chosen:not([hidden])"); assert "(609) 555-0142" in await p1.inner_text("#chosenContact")
        await p2.reload(); await p2.wait_for_selector("#closed:not([hidden])"); assert "0142" not in await p2.inner_text("main")
        for pg in (cu, ad, p1, p2):
            assert await pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), "sideways overflow"
        assert not errors, errors
        print("painter matching: ok")
        await b.close()

asyncio.run(main())
