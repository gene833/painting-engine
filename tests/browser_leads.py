"""Leads in the business dashboard (V64), in a real browser, against the local stand-in server (tests/run_local.py).
A listed business sees the requests homeowners sent to it, opens one, replies on its job page, and sees where each
one stands: new, replied, chosen, closed. The homeowner's side is played through the API, as the matching suite
(tests/browser_match.py) already taps through it. Nothing here asks an AI for anything.

    python tests/run_local.py &        then        python tests/browser_leads.py [folder for screenshots]
"""
import asyncio, base64, io, json, os, sys
from PIL import Image
from playwright.async_api import async_playwright

BASE = "http://localhost:8765/"; CODE = {"Authorization": "Bearer local-test-access-code-000000"}; OWNER = {"Authorization": "Bearer local-owner-password"}
SHOTS = sys.argv[1] if len(sys.argv) > 1 else ""
TAG = os.urandom(3).hex(); NAME = "Cedar Lane " + TAG; ZIP = "08" + str(int(TAG[:3], 16) % 900 + 100)
SEEN = "document.documentElement.classList.contains('prodash') && document.getElementById('dash').offsetParent !== null"
CARDS = """[...document.querySelectorAll('#leadList > .req')].map((c) => ({ who: c.querySelector('.reqhead strong').textContent, about: c.querySelector('.reqhead small').textContent, state: c.querySelector('.reqline em').textContent,
  note: c.querySelector('.reqline small').textContent, price: (c.querySelector('.reqline > b') || {}).textContent || '', go: (c.querySelector('.reqgo') || {}).textContent || '', main: !!c.querySelector('.reqgo.main'), cls: c.className }))"""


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
        ctx = await b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        errs = []
        pg = await ctx.new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))

        async def api(method, path, headers, body=None):
            r = await ctx.request.fetch(BASE + "api/" + path, method=method, headers=headers, data=body)
            assert r.status < 300, (path, r.status, await r.text()); return await r.json()

        async def request(first, painters, **over):
            """A homeowner sends a request to those pros; answers the homeowner's own link."""
            body = {"zip": ZIP, "first_name": first, "town": "Testville", "phone": "(609) 555-0142", "email": "", "painters": painters, "job": JOB,
                    "photos": [{"painted": jpeg((90, 120, 95)), "before": jpeg((200, 196, 185))}], "agree": True, **over}
            return (await api("POST", "match/jobs", CODE, body))["token"]

        async def again():
            await pg.reload(); await pg.wait_for_function("Acct.ready && Acct.arrived && !!Acct.user"); await pg.wait_for_function(SEEN)

        # ---- a business account, not listed yet: the card, and no list of leads
        await pg.goto(BASE); await pg.wait_for_function("Acct.ready && Acct.arrived && typeof proHook === 'object' && !!proHook")
        await pg.tap("#acctBtn"); await pg.wait_for_selector("#acctPop:not([hidden])"); await pg.evaluate("Acct.withGoogle({ credential: 'test:sam-%s@example.com' })" % TAG)
        await pg.wait_for_selector("#acctKind:not([hidden])"); await pg.tap("#acctKind [data-kind=pro]"); await pg.wait_for_function("Acct.user && Acct.user.kind === 'pro'"); await pg.tap("#acctClose"); await pg.wait_for_function(SEEN)
        assert not await pg.locator("#leadList").is_visible() and not await pg.locator("#leadNone").is_visible() and await pg.evaluate("Acct.leads") == []
        me = {"X-Account": await pg.evaluate("localStorage.getItem('hqAccount')")}
        await api("POST", "account/listing", me, {"business": NAME, "trade": "painter", "zips": ZIP, "towns": "Testville", "reg_no": "13VH01234500", "insured": True, "contact": "Sam Cedar", "phone": "609 555 0111"})
        await again(); assert not await pg.locator("#leadNone").is_visible()                                                  # waiting for approval: still no list
        ask = [j for j in (await api("GET", "match/admin/joins", OWNER))["joins"] if j["form"]["business"] == NAME][0]
        await api("POST", "match/admin/joins/%d" % ask["id"], OWNER, {"approve": True})
        pid = [x for x in (await api("GET", "match/admin/painters", OWNER))["painters"] if x["business"] == NAME][0]["id"]

        # ---- listed, and nobody has picked it yet
        await again(); assert await pg.inner_text("#leadLine") == "Listed for leads"
        assert await pg.locator("#leadNone").is_visible() and await pg.inner_text("#leadNone") == "No leads yet. When a homeowner picks you, it shows here and we email you." and not await pg.locator("#leadList").is_visible()
        await shot(pg, "leads-1-none-yet")

        # ---- a homeowner picks it: the lead is there, new, with first name and town and the estimate, and no way to reach them
        first = await request("Dana", [pid])
        await again(); (card,) = await pg.evaluate(CARDS)
        assert card["who"] == "Dana in Testville" and card["about"].startswith("Sent ") and card["about"].endswith(" · AI estimate $1,245") and card["state"] == "New", card
        assert card["note"] == "Reply with your price, or ask to see it first." and card["price"] == "" and card["go"] == "Open and reply" and card["main"] and " new" in card["cls"], card
        seen = await pg.inner_text("#dash"); assert "0142" not in seen and first not in await pg.content()
        assert not await pg.locator("#leadNone").is_visible() and await pg.evaluate("document.documentElement.scrollWidth <= innerWidth")
        await shot(pg, "leads-2-new")

        # ---- it opens the job (its own job page, in a new tab) and replies there; back on the dashboard the lead says so at once
        async with ctx.expect_page() as opening:
            await pg.tap("#leadList .reqgo")
        job = await opening.value; job.on("pageerror", lambda e: errs.append(str(e))); await job.wait_for_selector("#job:not([hidden])")
        assert "/job.html#" in job.url and "Dana" in await job.inner_text("main") and "0142" not in await job.inner_text("main")
        await job.click("[data-answer=counter]"); await job.fill("#price", "1400"); await job.fill("#note", "Can start Monday."); await job.click("#send")
        await job.wait_for_function("document.getElementById('replyTitle').textContent.includes('$1,400')"); await job.close()
        await pg.bring_to_front(); await pg.evaluate("document.dispatchEvent(new Event('visibilitychange'))")      # as a phone does when the tab comes back
        await pg.wait_for_function("(document.querySelector('#leadList .reqline em') || {}).textContent !== 'New'", timeout=15000)
        (card,) = await pg.evaluate(CARDS)
        assert card["state"].startswith("You replied ") and card["note"] == "Waiting for Dana to choose." and card["price"] == "$1,400" and card["go"] == "Open the job" and not card["main"] and " new" not in card["cls"], card
        await shot(pg, "leads-3-replied")

        # ---- the homeowner chooses it: chosen, and how to reach them is on the job, not on the dashboard
        pick = (await api("GET", "match/jobs/" + first, CODE))["picks"][0]["id"]; await api("POST", "match/jobs/%s/choose" % first, CODE, {"pick": pick})
        await again(); (card,) = await pg.evaluate(CARDS)
        assert card["state"] == "Dana chose you" and card["note"] == "Their phone and email are on the job." and card["price"] == "$1,400" and card["go"] == "Open the job" and card["main"], card
        assert "0142" not in await pg.inner_text("#dash")
        async with ctx.expect_page() as opening:
            await pg.tap("#leadList .reqgo")
        job = await opening.value; await job.wait_for_selector("#chosen:not([hidden])"); assert "(609) 555-0142" in await job.inner_text("#chosenContact"); await job.close()

        # ---- more of them: the ones to act on first (new, chosen, waiting), closed ones last and dimmed, with why and no button
        other = (await api("POST", "match/admin/painters", OWNER, {"business": "Quiet " + TAG, "zips": ZIP, "verified": True}))["painter"]["id"]
        lost = await request("Lee", [pid, other])
        theirs = [k["token"] for j in (await api("GET", "match/admin/jobs", OWNER))["jobs"] if j["token"] == lost for k in j["picks"] if k["painter"] == other][0]
        await api("POST", "match/pick/%s/reply" % theirs, {}, {"answer": "accept"})
        chosen = [k for k in (await api("GET", "match/jobs/" + lost, CODE))["picks"] if k["answer"]][0]["id"]; await api("POST", "match/jobs/%s/choose" % lost, CODE, {"pick": chosen})
        gone = await request("Ravi", [pid]); await api("POST", "match/jobs/%s/cancel" % gone, CODE)
        seeit = await request("Noor", [pid])
        mine = [k["token"] for j in (await api("GET", "match/admin/jobs", OWNER))["jobs"] if j["token"] == seeit for k in j["picks"]][0]
        await api("POST", "match/pick/%s/reply" % mine, {}, {"answer": "visit"})
        await request("Ana", [pid]); await request("Bo", [pid])
        await again(); cards = await pg.evaluate(CARDS)
        assert [(c["who"].split()[0], c["state"].split(" ")[0]) for c in cards] == [("Bo", "New"), ("Ana", "New"), ("Dana", "Dana"), ("Noor", "You"), ("Ravi", "Closed")], cards      # five shown; Lee's closed one is behind Show all
        noor = cards[3]; assert noor["note"] == "You asked to see it first. Waiting for Noor to choose." and noor["price"] == "", noor
        ravi = cards[4]; assert ravi["note"] == "The customer withdrew this request." and ravi["go"] == "" and " gone" in ravi["cls"] and "AI estimate" not in ravi["about"], ravi
        assert await pg.inner_text("#leadAll") == "Show all 6"; await pg.tap("#leadAll")
        cards = await pg.evaluate(CARDS); assert len(cards) == 6 and cards[5]["who"] == "Lee in Testville" and cards[5]["note"] == "The customer chose another painter." and not await pg.locator("#leadAll").is_visible()
        assert await pg.evaluate("document.documentElement.scrollWidth <= innerWidth")
        await shot(pg, "leads-4-several", full=True)

        # ---- paused: the leads it has are still there to answer
        await api("POST", "account/listing/pause", me, {"paused": True}); await again()
        assert await pg.inner_text("#leadLine") == "Listing paused" and len(await pg.evaluate(CARDS)) == 5

        # ---- on a computer
        wide = await b.new_context(viewport={"width": 1280, "height": 800}, storage_state=await ctx.storage_state())
        wp = await wide.new_page(); wp.on("pageerror", lambda e: errs.append(str(e))); await wp.goto(BASE); await wp.wait_for_function("Acct.ready && Acct.arrived && !!Acct.user"); await wp.wait_for_function(SEEN)
        await wp.wait_for_selector("#leadList .req"); assert await wp.evaluate("document.documentElement.scrollWidth <= innerWidth")
        box = await wp.evaluate("['dashLeads', 'dashNeeds'].map((id) => { const r = document.getElementById(id).getBoundingClientRect(); return [Math.round(r.top), Math.round(r.bottom)]; })"); assert box[1][0] >= box[0][1], box
        await shot(wp, "leads-5-computer", full=True)

        assert errs == [], errs
        await b.close()
        print("leads in the dashboard: ok (%s)" % NAME)


asyncio.run(main())
