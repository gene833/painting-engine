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
    await pg.goto(BASE); await pg.wait_for_function("Acct.ready")
    # the first screen: Sign in, top right. The pop-up says what an account is for and asks for no password.
    assert await pg.inner_text("#acctBtn") == "Sign in" and await pg.locator("#acctBtn").is_visible() and not await pg.locator("#acctPop").is_visible()
    await pg.tap("#acctBtn")
    assert await pg.locator("#acctPop").is_visible() and await pg.inner_text("#acctTitle") == "Sign in to HomeQuoter" and "No password to remember" in await pg.inner_text("#acctIn")
    assert not await pg.locator("#acctKind").is_visible() and not await pg.locator("#acctMine").is_visible()
    await shot(pg, "acct-1-sign-in")
    # a note that is not Google's is refused, in words
    await pg.evaluate("Acct.withGoogle({ credential: 'forged' })"); await pg.wait_for_selector("#acctMsg:not([hidden])")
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
    assert len(p) == 1 and p[0]["name"].startswith("My room, ") and p[0]["summary"]["rooms"] == 1 and "Sage walls" in p[0]["summary"]["colors"] and "range" not in p[0]["summary"] and p[0]["thumb"].startswith("data:image/jpeg;base64,")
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
    # with a price on the screen, the saved summary carries the range
    await pg.evaluate("document.getElementById('priceBtn').click()")
    for _ in range(6):
        if await pg.is_hidden("#askCard"): break
        await pg.locator("#askList .opt").first.tap(); await pg.wait_for_timeout(500)
    await pg.wait_for_function("S.step === 'price'"); await pg.evaluate("Acct.save()"); await toast(pg, "Saved again.")
    s = (await pg.evaluate("Acct.projects"))[0]["summary"]
    assert len(s["range"]) == 2 and 0 < s["range"][0] < s["range"][1] and s["trade"] == "general", s
    # coming back later: still signed in, the projects still there
    await pg.reload(); await pg.wait_for_function("Acct.user && Acct.projects.length === 2")
    assert await pg.inner_text("#acctBtn") == "Dana"
    # a project is deleted with two taps; the account, by typing the email address
    await pg.tap("#acctBtn"); await pg.wait_for_selector("#projList .proj")
    await pg.locator("#projList .proj .chip").first.tap()
    assert await pg.locator("#projList .proj .chip").first.inner_text() == "Tap again to delete" and await pg.locator("#projList .proj").count() == 2
    await pg.locator("#projList .proj .chip").first.tap(); await pg.wait_for_function("Acct.projects.length === 1")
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
    await pg.goto(BASE); await pg.wait_for_function("Acct.ready")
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


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        await phone(b); await computer(b)
        await b.close()
    print("accounts: ok")

asyncio.run(main())
