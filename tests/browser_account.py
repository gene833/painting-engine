"""Accounts in a real browser, against the local stand-in server (tests/run_local.py, where Google is stood in for:
the "signed note" is test:<email>). Signing in, the one question a new account is asked, saving the room into a
project, My projects (rename, delete), staying signed in, signing out, and deleting the account.

    python tests/run_local.py &        then        python tests/browser_account.py [folder for screenshots]
"""
import asyncio, os, sys
from playwright.async_api import async_playwright

BASE = "http://localhost:8765/"; CODE = "local-test-access-code-000000"
ROOM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "room.jpg")
SHOTS = sys.argv[1] if len(sys.argv) > 1 else ""
GOOGLE = "Acct.withGoogle({ credential: 'test:%s' })"
QUIET = "Acct.every = 0"      # these checks count what a tap on Save sends; a kept room saving itself is checked in browser_rooms.py


async def shot(pg, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True); await pg.wait_for_timeout(450); await pg.screenshot(path=os.path.join(SHOTS, name + ".png"))


async def open_room(pg):
    await pg.set_input_files("#library", ROOM)
    await pg.wait_for_selector("#setup:not([hidden])"); await pg.fill("#code", CODE); await pg.check("#consent"); await pg.click("#buildBtn")
    await pg.wait_for_selector("#stage:not([hidden])", timeout=60000)
    await pg.wait_for_function("S.pic && S.pic.emptying === 'ready' && !!S.scan && S.scan !== 'running'", timeout=60000)


async def toast(pg, text):
    await pg.wait_for_function("document.getElementById('toast').classList.contains('on') && document.getElementById('toast').textContent.includes(%r)" % text, timeout=8000)


async def phone(b):
    ctx = await b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True); pg = await ctx.new_page(); errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    await pg.goto(BASE); await pg.wait_for_function("Acct.ready"); await pg.evaluate(QUIET)
    # the first screen: Sign in, top right. The pop-up says what an account is for and asks for no password.
    assert await pg.inner_text("#acctBtn") == "Sign in" and await pg.locator("#acctBtn").is_visible() and not await pg.locator("#acctPop").is_visible()
    await pg.tap("#acctBtn")
    assert await pg.locator("#acctPop").is_visible() and await pg.inner_text("#acctTitle") == "Sign in to HueQuote" and "No password to remember" in await pg.inner_text("#acctIn")
    assert not await pg.locator("#acctKind").is_visible() and not await pg.locator("#acctMine").is_visible()
    await shot(pg, "acct-1-sign-in")
    # a note that is not Google's is refused, in words
    await pg.evaluate("Acct.withGoogle({ credential: 'forged' })")       # wait for the refusal itself: here Google's own script cannot load, and says so in the same line
    await pg.wait_for_function("document.querySelector('#acctMsg').textContent.includes('Google did not accept')")
    assert "Google did not accept" in await pg.inner_text("#acctMsg") and await pg.evaluate("Acct.user") is None
    # Google vouches for the address: a new account is asked one question, then lands on My projects
    await pg.evaluate(GOOGLE % "dana@example.com"); await pg.wait_for_selector("#acctKind:not([hidden])")
    assert await pg.inner_text("#acctTitle") == "Is this for your home or your business?" and not await pg.locator("#acctIn").is_visible()
    await shot(pg, "acct-2-home-or-business")
    await pg.tap("#acctKind [data-kind=pro]"); await pg.wait_for_selector("#acctMine:not([hidden])")
    assert await pg.evaluate("[Acct.user.email, Acct.user.kind, Acct.user.name]") == ["dana@example.com", "pro", "Dana"]
    assert await pg.inner_text("#acctTitle") == "My projects" and await pg.inner_text("#acctWho") == "Signed in as dana@example.com." and await pg.locator("#projNone").is_visible()
    await pg.tap("#acctClose")
    assert not await pg.locator("#acctPop").is_visible() and await pg.inner_text("#acctBtn") == "Dana" and not await pg.evaluate("document.documentElement.classList.contains('popping')")
    # in the room the top bar is gone on a phone: Save and My projects are on the Versions tab
    await open_room(pg); await pg.wait_for_timeout(600)
    await pg.evaluate("(() => { setPaint('walls', '#B9C4A7'); setFloor('natural'); renderAll(); })()")
    await pg.tap("#tabBar [data-tab=versions]")
    assert await pg.locator("#versionsCard .saveroom").is_visible() and await pg.locator("#versionsCard .myprojects").is_visible() and not await pg.locator("#acctBtn").is_visible()
    await shot(pg, "acct-3-versions-tab")
    await pg.tap("#versionsCard .saveroom"); await toast(pg, "Saved to My projects.")
    p = await pg.evaluate("Acct.projects")
    assert len(p) == 1 and p[0]["name"].startswith("My project, ") and [r["name"] for r in p[0]["rooms"]] == ["Room 1"] and p[0]["summary"]["rooms"] == 1 and "Sage walls" in p[0]["summary"]["colors"] and "range" not in p[0]["summary"] and p[0]["thumb"].startswith("data:image/jpeg;base64,")
    # the same room saved again is the same project, brought up to date
    await pg.evaluate("(() => { setPaint('walls', '#2F4058'); renderAll(); })()")
    await pg.tap("#versionsCard .saveroom"); await toast(pg, "Saved again.")
    q = await pg.evaluate("Acct.projects")
    assert len(q) == 1 and q[0]["id"] == p[0]["id"] and "Navy walls" in q[0]["summary"]["colors"] and q[0]["thumb"] != p[0]["thumb"]
    # My projects: the picture, the look, the date; a name is changed by typing over it
    await pg.tap("#versionsCard .myprojects"); await pg.wait_for_selector("#projList .proj")
    assert await pg.locator("#projList .proj").count() == 1 and not await pg.locator("#projNone").is_visible() and "Navy walls" in await pg.inner_text("#projList .proj small") and "Saved " in await pg.inner_text("#projList .proj small")
    assert await pg.evaluate("document.querySelector('#projList .pic').naturalWidth") == 480
    await pg.fill("#projList .projname", "Maple Street living room"); await pg.keyboard.press("Enter")
    await pg.wait_for_function("Acct.projects[0].name === 'Maple Street living room'")
    await shot(pg, "acct-4-my-projects")
    await pg.tap("#acctClose")
    # signed out, Save asks for the sign-in first and then saves by itself
    await pg.tap("#versionsCard .myprojects"); await pg.tap("#signOut"); await toast(pg, "Signed out.")
    assert await pg.evaluate("[Acct.user, Acct.projects.length, localStorage.getItem('hqAccount')]") == [None, 0, None]
    await pg.tap("#versionsCard .saveroom"); await pg.wait_for_selector("#acctPop:not([hidden])")
    assert await pg.inner_text("#acctTitle") == "Sign in to save your room"
    await pg.evaluate(GOOGLE % "dana@example.com"); await toast(pg, "Saved to My projects.")
    assert not await pg.locator("#acctPop").is_visible() and [x["name"] for x in await pg.evaluate("Acct.projects")] == [(await pg.evaluate("Acct.projects"))[0]["name"], "Maple Street living room"]
    # with a price on the screen, the saved summary carries it: a home account's estimate is a range; this is a business account, so its own price, one number (V55)
    await pg.evaluate("document.getElementById('priceBtn').click()")
    for _ in range(6):
        if await pg.is_hidden("#askCard"): break
        await pg.locator("#askList .opt").first.tap(); await pg.wait_for_timeout(500)
    await pg.wait_for_function("S.step === 'price'"); await pg.evaluate("Acct.save()"); await toast(pg, "Saved again.")
    s = (await pg.evaluate("Acct.projects"))[0]["summary"]
    mine, home = await pg.evaluate("proHook.total(priced())"), await pg.evaluate("priced().total")
    assert s["range"] == [mine, mine] and mine > 0 and 0 < home[0] < home[1] and s["trade"] == "general", (s, mine, home)
    # coming back later: still signed in, the projects still there
    await pg.reload(); await pg.wait_for_function("Acct.user && Acct.projects.length === 2"); await pg.evaluate(QUIET)
    assert await pg.inner_text("#acctBtn") == "Dana"
    # a project is deleted with two taps; the account, by typing the email address
    await pg.tap("#acctBtn"); await pg.wait_for_selector("#projList .proj")
    await pg.locator("#projList .proj .chip:not(.main)").first.tap()
    assert await pg.locator("#projList .proj .chip:not(.main)").first.inner_text() == "Tap again to delete" and await pg.locator("#projList .proj").count() == 2
    await pg.locator("#projList .proj .chip:not(.main)").first.tap(); await pg.wait_for_function("Acct.projects.length === 1")
    assert await pg.locator("#projList .proj").count() == 1
    await pg.tap("#acctDelete"); assert await pg.locator("#delForm").is_visible()
    await pg.fill("#delEmail", "someone@example.com"); await pg.tap("#delForm .btn"); await pg.wait_for_selector("#mineMsg:not([hidden])")
    assert "Type your email address to confirm" in await pg.inner_text("#mineMsg") and await pg.evaluate("Acct.user.email") == "dana@example.com"
    await pg.fill("#delEmail", "dana@example.com"); await pg.tap("#delForm .btn"); await toast(pg, "Your account and everything saved in it are deleted.")
    assert await pg.evaluate("[Acct.user, localStorage.getItem('hqAccount')]") == [None, None] and await pg.inner_text("#acctBtn") == "Sign in" and not await pg.locator("#acctPop").is_visible()
    await pg.evaluate(GOOGLE % "dana@example.com"); await pg.wait_for_function("Acct.user")      # the address starts again from nothing
    assert await pg.evaluate("Acct.projects.length") == 0
    assert errs == [], errs
    await ctx.close()


async def computer(b):
    ctx = await b.new_context(viewport={"width": 1440, "height": 800}); pg = await ctx.new_page(); errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    await pg.goto(BASE); await pg.wait_for_function("Acct.ready"); await pg.evaluate(QUIET)
    await pg.evaluate(GOOGLE % "fay@example.com"); await pg.wait_for_function("Acct.user")
    await open_room(pg); await pg.wait_for_timeout(600)
    await pg.evaluate("(() => { setPaint('walls', '#B9C4A7'); renderAll(); })()")
    # on a wide screen the name stays in the top bar, and Save sits at the end of the strip under the photo
    bar, room, keep = [await pg.locator(q).bounding_box() for q in ("#acctBtn", "#room", "#film .saveroom")]
    assert await pg.inner_text("#acctBtn") == "Fay" and bar["y"] < 52 and bar["x"] + bar["width"] > 1440 - 40 and not await pg.locator("#versionsCard .keeprow").is_visible()
    assert keep["y"] >= room["y"] + room["height"] and keep["y"] + keep["height"] <= 800 - 16 and await pg.evaluate("document.documentElement.scrollHeight <= innerHeight")
    await pg.click("#film .saveroom"); await toast(pg, "Saved to My projects.")
    await pg.click("#acctBtn"); await pg.wait_for_selector("#projList .proj")
    box = await pg.locator("#acctBox").bounding_box()
    assert abs(box["x"] + box["width"] / 2 - 720) < 2 and box["width"] <= 520 and await pg.locator("#projList .proj").count() == 1      # a box in the middle
    await shot(pg, "acct-5-computer")
    await pg.keyboard.press("Escape"); assert not await pg.locator("#acctPop").is_visible()
    assert errs == [], errs
    await ctx.close()


SUM = "(() => { const c = document.createElement('canvas'); c.width = S.pic.w; c.height = S.pic.h; const x = c.getContext('2d', { willReadFrequently: true }); draw(x, false); const d = x.getImageData(0, 0, c.width, c.height).data; let s = 0; for (let i = 0; i < d.length; i += 4) s = (Math.imul(s, 31) + d[i] * 3 + d[i + 1] * 5 + d[i + 2] * 7) >>> 0; return s; })()"
STATE = "({ paint: S.paint, floor: S.floorKey, opt: S.floorOpt, turn: Math.round(S.turn * 1000), tags: tags().map((g) => g.text), baked: !!S.pic.baked, versions: V.map((v) => [!!v.first, !!v.only, v.label || '']), scan: S.scan, total: priced().total, size: [S.pic.w, S.pic.h], things: S.pic.things.length })"
AI = {"POST segment", "POST edit", "POST scan", "POST lab/finish", "POST retouch"}


async def reopen(b):
    """A saved room opens again exactly as it was, on a new visit, without one request to the AI: first saved on the
    photo itself with a color and a floor waiting, then with an AI picture as the room."""
    ctx = await b.new_context(viewport={"width": 1440, "height": 800}); pg = await ctx.new_page(); errs, asked, sent = [], [], []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.on("request", lambda r: asked.append(r.method + " " + r.url.split("/api/", 1)[1].split("?")[0]) if "/api/" in r.url and "/api/account/" not in r.url else None)
    pg.on("request", lambda r: sent.append(r.url.rsplit("/", 1)[1]) if "/parts/" in r.url and r.method == "POST" else None)
    async def again():      # a new visit: the page is loaded afresh, My projects is opened, and the room is opened from it
        await pg.reload(); await pg.wait_for_function("Acct.user && Acct.projects.length === 1"); await pg.evaluate(QUIET); asked.clear(); sent.clear()
        await pg.click("#acctBtn"); await pg.wait_for_selector("#projList .proj .chip.main")
        assert await pg.inner_text("#projList .proj .chip.main") == "Open" and await pg.locator("#codeAsk").is_visible() and "Picture only" not in await pg.inner_text("#projList .proj small")
        await pg.fill("#acctCode", CODE); await pg.click("#projList .proj .chip.main"); await toast(pg, "Opened")
        assert await pg.locator("#stage").is_visible() and not await pg.locator("#acctPop").is_visible() and await pg.evaluate("[S.step, H.length, R.length, S.busy]") == ["design", 0, 0, False]
    await pg.goto(BASE); await pg.wait_for_function("Acct.ready"); await pg.evaluate(QUIET)
    await pg.evaluate(GOOGLE % "gil@example.com"); await pg.wait_for_function("Acct.user"); await pg.keyboard.press("Escape")
    await open_room(pg); await pg.wait_for_timeout(600)
    # 1. saved on the photo itself, with a wall color and a floor waiting
    await pg.evaluate("(() => { setPaint('walls', '#B9C4A7'); setFloor('natural'); renderAll(); })()")
    await pg.click("#film .saveroom"); await toast(pg, "Saved to My projects."); await pg.wait_for_function("Acct.projects[0].room === true")
    assert len(sent) == 5 and sent[0].startswith("p") and sent[1:] == ["empty", "before", "look", "index"], sent      # the photo with its outlines, the furniture-free picture, the two pictures a request to pros would go out with (V51), the index
    was, look = await pg.evaluate(STATE), await pg.evaluate(SUM)
    assert was["tags"] == ["Natural oak hardwood", "Sage walls"] or "Sage walls" in was["tags"], was
    await again()
    assert await pg.evaluate(STATE) == was and await pg.evaluate(SUM) == look                         # the same room, to the pixel
    assert not (set(asked) & AI), asked                                                              # and nothing was asked of the AI to bring it back
    assert await pg.evaluate("[S.pic.emptying, S.pic.emptied, !!S.raw.empty, typeof S.scan]") == ["ready", True, True, "object"]      # furniture can be moved at once; the price knows the room's size
    # 2. an AI picture made in the room that was opened, a new color waiting on it, saved again: the same project
    await pg.evaluate("say('add a tall plant by the window')"); await pg.wait_for_function("S.pic.baked && !S.busy", timeout=90000)
    await pg.evaluate("(() => { setPaint('walls', '#2F4058'); renderAll(); })()")
    sent.clear(); await pg.click("#film .saveroom"); await toast(pg, "Saved again.")
    assert await pg.evaluate("Acct.projects.length") == 1 and len(sent) == 3 and sent[0].startswith("p") and sent[1:] == ["look", "index"], sent      # only the new picture, the room as it now looks and the index travel
    was, look = await pg.evaluate(STATE), await pg.evaluate(SUM)
    assert was["baked"] and len(was["versions"]) == 2 and "Navy walls" in was["tags"], was
    await again()
    assert await pg.evaluate(STATE) == was and await pg.evaluate(SUM) == look and not (set(asked) & AI), (asked, was)
    await pg.screenshot(path=os.path.join(SHOTS, "acct-6-opened-again.png")) if SHOTS else None
    # the first photo is still there to go back to, with its furniture ready, and still nothing is asked of the AI
    await pg.locator("#versionStrip .ver").first.click(); await pg.wait_for_function("!S.pic.baked && !S.busy")
    assert await pg.evaluate("[S.pic.emptying, S.pic.emptied, V.length]") == ["ready", True, 2] and not (set(asked) & AI), asked
    # saved once more after being opened, now showing its first photo: the room as it now looks and the index travel, and no picture of the room itself
    sent.clear(); await pg.click("#film .saveroom"); await toast(pg, "Saved again.")
    assert sent == ["look", "index"] and await pg.evaluate("Acct.projects.length") == 1, sent
    # and with nothing changed in how it looks, the index alone: the look is not sent twice
    await pg.evaluate("(() => { S.ans = Object.assign({}, S.ans, { move: 'me' }); })()")
    sent.clear(); await pg.click("#film .saveroom"); await toast(pg, "Saved again.")
    assert sent == ["index"], sent
    assert errs == [], errs
    await ctx.close()


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        await phone(b); await computer(b); await reopen(b)
        await b.close()
    print("accounts: ok")

asyncio.run(main())
