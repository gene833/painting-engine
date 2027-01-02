"""The lead fee (V65), in a real browser, against the local stand-in server started with PAY=on (tests/run_local.py),
where Stripe's payment page is a plain page on this machine. A listed business is chosen: the first time free; the
second time it pays $30 on the payment page to see how to reach the homeowner, who meanwhile sees that the business
has been told; the third time it does not pay, and after 48 hours the homeowner's request is open again. Nothing
here asks an AI for anything, and no money of any kind is involved.

    PAY=on python tests/run_local.py &        then        python tests/browser_leadfee.py [folder for screenshots]
"""
import asyncio, base64, io, os, re, sys
from PIL import Image
from playwright.async_api import async_playwright

BASE = "http://localhost:8765/"; CODE = {"Authorization": "Bearer local-test-access-code-000000"}; OWNER = {"Authorization": "Bearer local-owner-password"}
SHOTS = sys.argv[1] if len(sys.argv) > 1 else ""
TAG = os.urandom(3).hex(); NAME = "Cedar Lane " + TAG; ZIP = "08" + str(int(TAG[:3], 16) % 900 + 100)
SEEN = "document.documentElement.classList.contains('prodash') && document.getElementById('dash').offsetParent !== null"
LEAD = """(who) => { const c = [...document.querySelectorAll('#leadList > .req')].find((x) => x.querySelector('.reqhead strong').textContent.startsWith(who + ' '));
  return c ? { state: c.querySelector('.reqline em').textContent, note: c.querySelector('.reqline small').textContent, go: (c.querySelector('.reqgo') || {}).textContent || '', cls: c.className } : null; }"""


def jpeg(color):
    out = io.BytesIO(); Image.new("RGB", (640, 480), color).save(out, "JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode()


JOB = {"dimensions": {"L": 12, "W": 14, "H": 8, "D": 2, "V": 1, "P": 52, "A": 362.5, "C": 168, "T": 46, "verified": False},
       "scope": {"walls": True, "ceiling": False, "trim": False, "doors": False, "move": False, "supply": False}, "sheen": "Eggshell", "price": 1245, "range": [1195, 1290],
       "colors": [{"where": "Walls", "name": "Sage", "hex": "#b7c1a8"}]}


async def shot(pg, name, full=False):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True); await pg.wait_for_timeout(450); await pg.screenshot(path=os.path.join(SHOTS, name + ".png"), full_page=full)


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        ctx = await b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)      # the business's phone
        home = await b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)     # the homeowner's
        errs = []

        async def page(context, url):
            pg = await context.new_page(); pg.on("pageerror", lambda e: errs.append(str(e))); await pg.goto(url); return pg

        async def api(method, path, headers, body=None):
            r = await ctx.request.fetch(BASE + "api/" + path, method=method, headers=headers, data=body)
            assert r.status < 300, (path, r.status, await r.text()); return await r.json()

        async def request(first, painters):
            """A homeowner sends a request to those pros; answers (the homeowner's link, this business's job link)."""
            token = (await api("POST", "match/jobs", CODE, {"zip": ZIP, "first_name": first, "town": "Testville", "phone": "(609) 555-0142", "email": "", "painters": painters, "job": JOB,
                                                            "photos": [{"painted": jpeg((90, 120, 95)), "before": jpeg((200, 196, 185))}], "agree": True}))["token"]
            return token, [k["token"] for j in (await api("GET", "match/admin/jobs", OWNER))["jobs"] if j["token"] == token for k in j["picks"] if k["painter"] == painters[0]][0]

        async def dash_again(pg):
            await pg.reload(); await pg.wait_for_function("Acct.ready && Acct.arrived && !!Acct.user"); await pg.wait_for_function(SEEN)

        # ---- a business account: before it joins, the Leads card and the form say what a lead costs
        pg = await page(ctx, BASE); await pg.wait_for_function("Acct.ready && Acct.arrived && typeof proHook === 'object' && !!proHook")
        await pg.tap("#acctBtn"); await pg.wait_for_selector("#acctPop:not([hidden])"); await pg.evaluate("Acct.withGoogle({ credential: 'test:sam-%s@example.com' })" % TAG)
        await pg.wait_for_selector("#acctKind:not([hidden])"); await pg.tap("#acctKind [data-kind=pro]"); await pg.wait_for_function("Acct.user && Acct.user.kind === 'pro'"); await pg.tap("#acctClose"); await pg.wait_for_function(SEEN)
        assert await pg.inner_text("#leadFine") == "Homeowners near you who need your trade can pick you for their job. Joining is free. A lead is $30 when a homeowner chooses you. Your first is free."
        await pg.tap("#leadJoin"); await pg.wait_for_selector("#joinPop:not([hidden])")
        assert await pg.inner_text("#joinWhy") == "Homeowners near you who need your trade can pick you for their job. Joining is free. A lead is $30 when a homeowner chooses you. Your first is free. HueQuote checks each business before listing it."
        await shot(pg, "fee-1-said-before-joining"); await pg.tap("#joinClose")
        me = {"X-Account": await pg.evaluate("localStorage.getItem('hqAccount')")}
        await api("POST", "account/listing", me, {"business": NAME, "trade": "painter", "zips": ZIP, "towns": "Testville", "reg_no": "13VH01234500", "insured": True, "contact": "Sam Cedar", "phone": "609 555 0111"})
        ask = [j for j in (await api("GET", "match/admin/joins", OWNER))["joins"] if j["form"]["business"] == NAME][0]; await api("POST", "match/admin/joins/%d" % ask["id"], OWNER, {"approve": True})
        pid = [x for x in (await api("GET", "match/admin/painters", OWNER))["painters"] if x["business"] == NAME][0]["id"]

        # ---- the first time it is chosen: free. Its job page said so before it replied, and says what comes after
        ana, link = await request("Ana", [pid])
        job = await page(ctx, BASE + "job.html#" + link); await job.wait_for_selector("#job:not([hidden])")
        assert await job.inner_text("#feeAhead") == "Replying is free. Your first lead is free too. After it, a lead is $30 when a homeowner chooses you. Test mode: no real money is taken."
        await job.click("[data-answer=accept]"); await job.click("#send"); await job.wait_for_function("document.getElementById('replyTitle').textContent.startsWith('Your reply:')")
        await api("POST", "match/jobs/%s/choose" % ana, CODE, {"pick": (await api("GET", "match/jobs/" + ana, CODE))["picks"][0]["id"]})
        await job.reload(); await job.wait_for_selector("#chosen:not([hidden])")
        assert "(609) 555-0142" in await job.inner_text("#chosenContact") and not await job.locator("#feeBox").is_visible()
        assert await job.inner_text("#feeDone") == "This first lead is free. After it, a lead is $30 when a homeowner chooses you."
        await shot(job, "fee-2-first-free")

        # ---- the second: it replies knowing the fee; the homeowner chooses it on their own page
        dana, link = await request("Dana", [pid])
        await job.goto(BASE + "job.html#" + link); await job.reload(); await job.wait_for_selector("#job:not([hidden])")
        assert await job.inner_text("#feeAhead") == "Replying is free. If Dana chooses you, it is $30 to see how to reach them, and you have 48 hours to decide. Test mode: no real money is taken."
        await shot(job, "fee-3-said-before-replying", full=True)
        await job.click("[data-answer=counter]"); await job.fill("#price", "1400"); await job.click("#send"); await job.wait_for_function("document.getElementById('replyTitle').textContent.includes('$1,400')")
        cu = await page(home, BASE + "status.html#" + dana); await cu.wait_for_selector("#open:not([hidden])")
        await cu.locator(".reply .btn").first.click(); await cu.wait_for_selector("#confirm:not([hidden])")
        assert await cu.inner_text("#confirmText") == "They are told right away, and have up to 48 hours to pick up your job. Then they get the phone or email you gave, and you get theirs. This closes your request with the other painters."
        assert await cu.inner_text("#confirmYes") == "Yes, choose " + NAME
        await shot(cu, "fee-4-homeowner-confirms")
        await cu.click("#confirmYes"); await cu.wait_for_selector("#matched:not([hidden])")
        told = await cu.inner_text("#matchedText")
        assert told.startswith(NAME + " has been told and has until ") and told.endswith(" to pick up your job. Then they can contact you, and how to reach them shows here. If they do not, you can choose another painter on this page."), told
        assert await cu.locator("#matchedContact a").count() == 0 and "0111" not in await cu.inner_text("main") and "$30" not in await cu.inner_text("main") and "fee" not in (await cu.inner_text("main")).lower()
        assert (await cu.inner_text("#matchedFine")).startswith("They get the phone or email you gave when they pick up your job, and not before.")
        await shot(cu, "fee-5-homeowner-waits")

        # ---- the business: on its dashboard, and on the job, what to pay and by when; no phone or email anywhere
        await dash_again(pg); lead = await pg.evaluate(LEAD, "Dana")
        assert lead["state"] == "Dana chose you" and re.fullmatch(r"\$30 to see how to reach them\. Pay by .+\.", lead["note"]) and lead["go"] == "Open the job", lead
        assert "0142" not in await pg.inner_text("#dash"); await shot(pg, "fee-6-dashboard-due")
        await job.reload(); await job.wait_for_selector("#chosen:not([hidden])")
        assert await job.inner_text("#chosenTitle") == "Dana chose you." and await job.locator("#feeBox").is_visible() and not await job.locator("#chosenContact").is_visible()
        words = await job.inner_text("#feeText"); assert re.fullmatch(r"It is \$30 to see how to reach Dana\. Pay by .+\. After that Dana can choose another pro\.", words), words
        assert await job.inner_text("#feePay") == "Pay $30 and see how to reach Dana" and await job.inner_text("#feeTest") == "Test mode. No real money is taken." and "0142" not in await job.inner_text("main")
        assert await job.evaluate("document.documentElement.scrollWidth <= innerWidth")
        await shot(job, "fee-7-job-due")

        # ---- to the payment page and back without paying: nothing taken, and it can try again. The address that came back carried no job link.
        went = []; job.on("framenavigated", lambda f: went.append(f.url) if f == job.main_frame else None)
        await job.tap("#feePay"); await job.wait_for_selector("#pay"); assert "/standin/pay/" in job.url and await job.inner_text("#total") == "$30.00" and link not in job.url
        await job.click("#back"); await job.wait_for_selector("#feeBox:not([hidden])"); await job.wait_for_function("!document.getElementById('feeMsg').hidden")
        assert await job.inner_text("#feeMsg") == "Not paid. Nothing was taken." and job.url == BASE + "job.html#" + link
        assert any("job.html?notpaid=" in u and link not in u for u in went), went
        # ---- and again, paying this time: how to reach the homeowner shows, and the page says what was paid
        await job.tap("#feePay"); await job.wait_for_selector("#pay"); await job.click("#pay")
        await job.wait_for_selector("#chosenContact a", timeout=20000)
        assert "(609) 555-0142" in await job.inner_text("#chosenContact") and not await job.locator("#feeBox").is_visible() and await job.inner_text("#feeDone") == "You paid $30 for this lead."
        assert await job.inner_text("#chosenTitle") == "Dana chose you. Here is how to reach them." and job.url == BASE + "job.html#" + link and any("job.html?paid=" in u and link not in u for u in went)
        await shot(job, "fee-8-job-paid")
        # the homeowner's page, left open, finds out by itself... here by opening it again
        await cu.reload(); await cu.wait_for_selector("#matched:not([hidden])"); assert "(609) 555-0111" in await cu.inner_text("#matchedContact") and "has your details and can reach out" in await cu.inner_text("#matchedText")
        await dash_again(pg); assert (await pg.evaluate(LEAD, "Dana"))["note"] == "Their phone and email are on the job."

        # ---- a bad contact (V66): on the lead it paid for, the business says what was wrong; the owner gives a credit; the credit pays for its next lead
        dana_link = link
        await job.goto(BASE + "job.html#" + dana_link); await job.reload(); await job.wait_for_selector("#reportBox:not([hidden])")
        assert await job.inner_text("#reportOpen") == "Report a bad contact" and not await job.locator("#reportForm").is_visible()
        await job.tap("#reportOpen"); await job.wait_for_selector("#reportForm:not([hidden])")
        why = await job.inner_text("#reportWhy"); assert why.startswith("What was wrong? HueQuote looks at each report and emails you. If it agrees, you get a credit that pays for your next lead. You can report this one until "), why
        assert await job.is_disabled("#reportSend") and not await job.locator("#reportOpen").is_visible()
        await job.tap("[data-reason=other]"); await job.tap("#reportSend"); assert await job.inner_text("#reportMsg") == "Say what was wrong, in a few words."
        await job.tap("[data-reason=unreachable]"); await job.fill("#reportNote", "The number is disconnected."); await shot(job, "fee-10-report-form")
        await job.tap("#reportSend"); await job.wait_for_selector("#reportState:not([hidden])")
        said = await job.inner_text("#reportState"); assert said.startswith("You reported a bad contact on ") and said.endswith(". HueQuote will look at it and email you."), said
        assert not await job.locator("#reportForm").is_visible() and not await job.locator("#reportOpen").is_visible() and "(609) 555-0142" in await job.inner_text("#chosenContact")
        # the owner page: the numbers, and the report with the customer's phone there to check; a credit is given
        ad = await page(ctx, BASE + "admin.html"); await ad.fill("#password", "local-owner-password"); await ad.click("#gateForm button"); await ad.wait_for_selector("#badBox:not([hidden])", timeout=20000)
        line = await ad.inner_text("#feeLine")
        assert line.startswith("Lead fees are ON with test money: $30 when a customer chooses a pro who joined, 48 hours to pay, the first one free. Chosen so far: ") and " paid ($30)" in line and "Bad contacts: 1 waiting for you, 0 credits given (0 not used yet), 0 declined." in line, line
        card = ad.locator("#badList > .card", has_text=NAME); seen = (await card.inner_text()).replace("\n", " ")
        for part in (NAME, "The phone or email does not work", "Paid $30", "“The number is disconnected.”", "The lead: Dana in Testville · (609) 555-0142", "Give a $30 credit", "Decline"):
            assert part in seen, (part, seen)
        assert await ad.evaluate("document.documentElement.scrollWidth <= innerWidth"); await shot(ad, "fee-11-owner-report", full=True)
        await card.locator("input").fill("Sorry about that one."); await card.get_by_role("button", name="Give a $30 credit").click()
        await ad.wait_for_function("!document.querySelector('#badList > .card')"); assert "Bad contacts: 0 waiting for you, 1 credit given (1 not used yet), 0 declined." in await ad.inner_text("#feeLine")
        # the business: its Leads card and the lead's own page say so
        await dash_again(pg); assert (await pg.inner_text("#leadFine")).endswith("When one does, we email you the job. You have a $30 credit: it pays for your next lead.")
        await shot(pg, "fee-12-dashboard-credit")
        await job.reload(); await job.wait_for_selector("#reportState:not([hidden])"); assert await job.inner_text("#reportState") == "HueQuote gave you a credit for this lead. It pays for your next one. Their note: Sorry about that one."
        assert await job.inner_text("#feeDone") == "You paid $30 for this lead."
        # the next lead: the job page says the credit will pay; the homeowner is told of no wait, and is given how to reach the business at once
        noor, link = await request("Noor", [pid])
        await job.goto(BASE + "job.html#" + link); await job.reload(); await job.wait_for_selector("#job:not([hidden])")
        assert await job.inner_text("#feeAhead") == "Replying is free. You have a credit: if Noor chooses you, it pays for this lead. Test mode: no real money is taken."
        await job.click("[data-answer=accept]"); await job.click("#send"); await job.wait_for_function("document.getElementById('replyTitle').textContent.startsWith('Your reply:')")
        await cu.goto(BASE + "status.html#" + noor); await cu.reload(); await cu.wait_for_selector("#open:not([hidden])"); await cu.locator(".reply .btn").first.click(); await cu.wait_for_selector("#confirm:not([hidden])")
        assert await cu.inner_text("#confirmText") == "They get the phone or email you gave, and you get theirs. This closes your request with the other painters." and await cu.inner_text("#confirmYes") == "Yes, share my details with " + NAME
        await cu.click("#confirmYes"); await cu.wait_for_selector("#matched:not([hidden])"); assert "(609) 555-0111" in await cu.inner_text("#matchedContact")
        await job.reload(); await job.wait_for_selector("#chosen:not([hidden])")
        assert "(609) 555-0142" in await job.inner_text("#chosenContact") and await job.inner_text("#feeDone") == "Your credit paid for this lead." and not await job.locator("#feeBox").is_visible() and not await job.locator("#reportBox").is_visible()
        await dash_again(pg); assert "credit" not in await pg.inner_text("#leadFine")

        # ---- the third: it does not pay. After 48 hours the homeowner's request is open again, and for the business it is closed
        lee, link = await request("Lee", [pid]); await api("POST", "match/pick/%s/reply" % link, {}, {"answer": "accept"})
        await api("POST", "match/jobs/%s/choose" % lee, CODE, {"pick": (await api("GET", "match/jobs/" + lee, CODE))["picks"][0]["id"]})
        await cu.goto(BASE + "status.html#" + lee); await cu.reload(); await cu.wait_for_selector("#matched:not([hidden])"); assert " has been told and has until " in await cu.inner_text("#matchedText")
        assert (await ctx.request.post(BASE + "standin/later/49")).ok
        await cu.reload(); await cu.wait_for_selector("#open:not([hidden])")
        assert await cu.inner_text("#title") == "Your request is open again"
        assert await cu.inner_text("#subtitle") == NAME + " did not pick up your job in time, and did not get your phone or email. You can wait for more replies, or start a new request with other painters."
        assert "Did not pick up your job in time." in await cu.inner_text("#replies") and await cu.locator(".reply .btn").count() == 0
        await shot(cu, "fee-9-homeowner-open-again")
        await job.goto(BASE + "job.html#" + link); await job.reload(); await job.wait_for_selector("#closed:not([hidden])")
        assert await job.inner_text("#closedWhy") == "You did not pick this job up in 48 hours, so the customer can choose another pro." and "0142" not in await job.inner_text("main")
        await dash_again(pg); lead = await pg.evaluate(LEAD, "Lee")      # (Noor's, paid by the credit, is untouched by the passing of time)
        assert (await pg.evaluate(LEAD, "Noor"))["note"] == "Their phone and email are on the job."
        assert lead["state"] == "Closed" and lead["note"] == "You did not pick this job up in 48 hours, so the customer can choose another pro." and " gone" in lead["cls"] and lead["go"] == "", lead

        # ---- the job page came back from paying in a browser that does not remember the job: it says where to open it
        lost = await page(home, BASE + "job.html?paid=abcdefghijklmnopqrstuvwx"); await lost.wait_for_function("document.querySelector('#loading h1').textContent === 'Open the job again'")
        assert await lost.inner_text("#loadText") == "Open it from your dashboard or from the email we sent. If you paid, it is counted."

        assert errs == [], errs
        await b.close()
        print("lead fee: ok (%s)" % NAME)


asyncio.run(main())
