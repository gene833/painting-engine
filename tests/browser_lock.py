"""The lock: proof that a change to how the app looks has not changed what it does.

    python tests/run_local.py &
    python tests/browser_lock.py             compare this version with tests/lock.json; any difference fails
    python tests/browser_lock.py --record    write tests/lock.json (only on a version whose insides are the reference)

The restyle of the app changes where the buttons are and how they look. It must not change how the app talks to
its AI services or how the room is painted. This check holds three things fixed:

  1. The words of the engine. The text of every function that reads a photo, lays paint and floors, moves and
     removes things, keeps the undo history, works out the price and talks to the server must be the same,
     letter for letter. So must the tables they work from (floors, colors, looks, rates, the questions).
  2. The pictures. One fixed run on the test room: paint all the walls, one wall, the ceiling, trim and doors;
     lay three floors with their options and turn the boards; move, resize, flip and remove furniture; type a
     floor (laid on the spot) and a request for the AI (which makes it real); change the new picture; undo and redo. After each step the room is drawn the way it
     is sent out, and every pixel must be the same.
  3. The messages. Everything the page sends to the server during that run must be the same, byte for byte.

The run drives the engine's own functions (setPaint, setFloor, act, dropThings, say, finish, undo), the ones every
button calls, so it does not depend on where a button sits. That the buttons are wired to them is what the
walk-throughs (browser_lab.py) check.

The pictures and messages hold JPEGs the browser encodes, so the reference only fits the browser build it was
recorded with (it is noted in lock.json). With another build: check out the commit lock.json names as its base,
run --record there, come back, and compare.
"""
import asyncio, hashlib, json, os, sys
from playwright.async_api import async_playwright

BASE = "http://localhost:8765/"
CODE = "local-test-access-code-000000"
HERE = os.path.dirname(os.path.abspath(__file__))
ROOM, LOCK = os.path.join(HERE, "room.jpg"), os.path.join(HERE, "lock.json")
RECORD = "--record" in sys.argv

# The engine: reading a photo, paint and floors, things, the undo history, the price, the server. Not in this list:
# what only draws the screen (the render functions, the tour, the sheets) and the handlers that turn a tap into
# one of these calls. `say` and `finish` are held by their pictures and messages; `finish` also runs its own
# progress screen, so its text is free to change with the look.
ENGINE = """pixels call callWhenFree loadImage stageFrom matchWalls refOf measure aim readPicture use emptyRoom sizeRoom
pickIdeas putIdea ideaNow hash grainAt keepOf lineOf toneOf boardGrain floorRGB floorThumb floorSpec floorDesc floorRate floorWords
cur colorFor lumOf rebuildBase floorLight floorLayer layFloor snap trim keep restore undo redo act isMoved putBack tags needStage settle
changed dropThings placed order hit say lookSpec lightOf priced priceLines asking askKind tradeOf setFloor setFloorOpt setPaint
colorName oklab nearest remember surfName segUnits estimate""".split()
TABLES = "FLOORS FLOOR_OPTIONS FLOOR_DEFAULTS FLOOR_RATES MATERIALS IDEAS COLORS OLD_FLOOR STAIR_RATES STEPS_A_FLIGHT FURNITURE_FEE QUESTIONS RATE_DEFAULTS CAMERA_FT".split()

RUN = """async ([ENGINE, TABLES]) => {
  const hex = (buf) => Array.from(new Uint8Array(buf)).map((b) => b.toString(16).padStart(2, '0')).join('');
  const sha = async (bytes) => hex(await crypto.subtle.digest('SHA-256', bytes)), words = (s) => sha(new TextEncoder().encode(s));
  const out = { browser: navigator.userAgent.replace(/.*(Chrome\\/[0-9.]+).*/, '$1'), engine: {}, tables: {}, pictures: [], facts: {} };
  for (const name of ENGINE) out.engine[name] = await words(String((0, eval)(name)));
  for (const name of TABLES) out.tables[name] = await words(JSON.stringify((0, eval)(name)));
  // the room as it is sent out: everything in it, none of the marks that only show on the screen
  const shot = async (label) => { const c = document.createElement('canvas'); c.width = S.pic.w; c.height = S.pic.h; const x = c.getContext('2d', { willReadFrequently: true }); draw(x, false); out.pictures.push([label, await sha(x.getImageData(0, 0, c.width, c.height).data)]); };
  const must = (ok, what) => { if (!ok) throw Error('the run could not do this step: ' + what); };
  out.facts.room = { w: S.pic.w, h: S.pic.h, surfaces: S.pic.surfaces, things: S.pic.things.map((t) => t.label), floor: S.pic.hasFloor, horizon: S.pic.horizon, focal: S.pic.focal, aim: S.pic.aim, looks: pickIdeas(S.pic) };
  await shot('as it opens');
  act(() => { S.paint = {}; S.floorKey = ''; }); await shot('the photo');
  // paint
  const walls = S.pic.surfaces.filter((s) => s <= 6); must(walls.length > 1, 'more than one wall');
  setPaint('walls', '#2F4058'); await shot('all walls navy');
  setPaint(String(walls[1]), '#B9C4A7'); await shot('one wall sage');
  for (const [id, color] of [[7, '#EFEAE0'], [8, '#151411'], [9, '#4E6B50']]) if (S.pic.surfaces.includes(id)) setPaint(String(id), color);
  await shot('ceiling, trim and doors');
  setPaint('walls', '#C9BBA6'); await shot('all walls again');
  // floors
  setFloor('walnut'); await shot('walnut');
  setFloorOpt('layout', 'herringbone'); await shot('walnut herringbone');
  act(() => { S.turn = (S.turn + 90) % 180; S.turnSet = true; }); await shot('boards turned');
  setFloor('marble'); setFloorOpt('lay', 'diagonal'); await shot('marble on the diagonal');
  setFloor('carpetgray'); setFloorOpt('texture', 'loop'); await shot('loop carpet');
  setFloor('oak'); setFloorOpt('layout', 'straight'); setFloorOpt('width', 'wide'); await shot('wide oak');
  // things
  const things = S.pic.things.slice(); must(things.length > 1, 'two things in the room');
  must(act(() => { const t = things[0]; t.ax += 60; t.ay += 12; t.moved = true; }, true), 'move a thing'); await shot('one thing moved');
  must(act(() => { const t = things[0]; t.grow = clamp(t.grow * 1.1, 0.3, 3); t.flip = !t.flip; }, true), 'resize a thing'); await shot('bigger and flipped');
  dropThings([things[1]]); await shot('one thing removed');
  out.facts.things = S.pic.things.map((t) => [t.label, t.ax, t.ay, t.grow, t.flip, !!t.hidden, !!t.moved]);
  // typed: a floor is laid on the spot
  await say('make the floor walnut'); await shot('typed: a floor');
  out.facts.waiting = tags().map((g) => [g.text, g.said || '']);
  out.facts.before = { paint: S.paint, floor: S.floorKey, floorOpt: S.floorOpt, turn: S.turn, asked: S.asked, staged: S.staged };
  // the price of this look, with every question answered the first way
  for (const q of Object.keys(QUESTIONS)) S.ans[q] = QUESTIONS[q].opts[0][0];
  const p = priced(); out.facts.price = { lines: priceLines(p), total: p.total, trade: tradeOf(p), asks: asking(), size: S.scan };
  // typed: anything else goes to the AI with every change that is waiting, and the picture it sends back becomes the room
  const was = S.pic;
  await say('add a tall plant by the window');
  must(S.pic !== was && S.pic.baked, 'make it real: ' + document.getElementById('finishMsg').textContent);
  await shot('made real');
  out.facts.real = { baked: S.pic.baked, spec: S.spec, surfaces: S.pic.surfaces, things: S.pic.things.map((t) => t.label), looks: S.ideas };
  setPaint('walls', '#BCD3E0'); setFloor('white'); await shot('changed after');
  undo(); undo(); undo(); await shot('undone to before');
  redo(); await shot('redone');
  return out;
}"""


def digest(data):
    return hashlib.sha256(data or b"").hexdigest()


def differences(old, new, at=""):
    """Every place two recordings differ, as plain lines."""
    if isinstance(old, dict) and isinstance(new, dict):
        lines = []
        for k in sorted(set(old) | set(new)):
            if k not in new: lines.append(f"{at}{k}: gone")
            elif k not in old: lines.append(f"{at}{k}: new")
            else: lines += differences(old[k], new[k], f"{at}{k} > ")
        return lines
    return [] if old == new else [f"{at[:-3]}: differs"]


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
        ctx = await b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
        pg = await ctx.new_page(); errors, sent = [], {}
        pg.on("pageerror", lambda e: errors.append(str(e)))
        def note(req):
            # The lock is on what the page sends to get its pictures, its outlines and its sample room. The account's own
            # messages (is sign-in connected, who is signed in, a saved project) are not part of that; they have their
            # own checks in tests/test_accounts.py and tests/browser_account.py.
            if "/api/" in req.url and "/api/account/" not in req.url:
                path = req.url.split("/api/", 1)[1]
                sent.setdefault(req.method + " " + path, []).append(digest(req.post_data_buffer))
        pg.on("request", note)
        await pg.goto(BASE); await pg.wait_for_selector("#startBtn")
        await pg.set_input_files("#library", [ROOM]); await pg.wait_for_selector("#thumb:not([hidden])")
        # When the reference was recorded, the room opened with the first ready-made look already on it. Since V34 it opens
        # as the photo itself, and since V36 the looks are not shown at all (the code that works them out is kept, and is
        # held here like the rest). So the run puts that look on, with the same two calls the page used to make and at the same
        # moment: before the emptied room arrives (the request for it is held back until then), because its arrival reads
        # the floor's direction afresh only while no floor is laid.
        held = asyncio.Event()
        async def hold(route):
            await held.wait(); await route.continue_()
        await pg.route("**/api/edit", hold)
        await pg.fill("#code", CODE); await pg.check("#consent"); await pg.click("#buildBtn")
        await pg.wait_for_selector("#stage:not([hidden])", timeout=120000)
        await pg.evaluate("(() => { const looks = pickIdeas(S.pic); if (looks.length && !(S.ideas.length && ideaNow() === 0)) { putIdea(looks[0]); rebuildBase(); renderAll(); } })()")
        held.set()
        await pg.wait_for_function("S.pic.emptying === 'ready' && !!S.scan", timeout=90000)       # the emptied room and the room's size have arrived
        got = await pg.evaluate(RUN, [ENGINE, TABLES])
        await pg.wait_for_timeout(500)
        assert not errors, errors
        await b.close()
    got["messages"] = sent
    got["facts"] = json.loads(json.dumps(got["facts"], sort_keys=True))
    if RECORD:
        import subprocess
        got["base"] = subprocess.run(["git", "-C", HERE, "log", "-1", "--format=%h %s"], capture_output=True, text=True).stdout.strip()
        json.dump(got, open(LOCK, "w"), indent=1, sort_keys=True)
        print("the lock: recorded on %s (%d engine functions, %d tables, %d pictures, %d messages)" % (got["browser"], len(got["engine"]), len(got["tables"]), len(got["pictures"]), sum(len(v) for v in sent.values())))
        return
    ref = json.load(open(LOCK))
    if ref["browser"] != got["browser"]:
        sys.exit("the lock was recorded with %s and this is %s: record it again on its base (%s) to compare" % (ref["browser"], got["browser"], ref["base"]))
    base = ref.pop("base")
    got["pictures"], ref["pictures"] = dict(got["pictures"]), dict(map(tuple, ref["pictures"]))
    diff = differences(ref, got)
    if diff:
        sys.exit("the lock does NOT hold against %s:\n  " % base + "\n  ".join(diff))
    print("the lock holds against %s: %d engine functions and %d tables letter for letter, %d pictures pixel for pixel, %d messages byte for byte" % (base, len(got["engine"]), len(got["tables"]), len(got["pictures"]), sum(len(v) for v in sent.values())))

asyncio.run(main())
