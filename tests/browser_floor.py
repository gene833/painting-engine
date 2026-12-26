"""How a new floor sits in a photo: checks on the floor preview, run in a real browser on the page's own code.

    python tests/run_local.py &
    python tests/browser_floor.py [folder for pictures]

It uses the second test room (floor_scene.py): an old oak strip floor or tile with dark grout, with shadows under
a sofa and a table and glare from the window. Laid over it, a new floor has to
  - keep the room's light and shadows,
  - show nothing of the old floor's boards or grout lines,
  - leave no rim of old floor around the furniture, even when the outline is a few pixels short,
  - touch nothing that is not floor,
  - and be kept, so that a change of wall color does not lay it again.
"""
import asyncio, base64, io, os, sys
import numpy as np, cv2
from PIL import Image
from playwright.async_api import async_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import floor_scene

BASE = "http://localhost:8765/"
SHOTS = sys.argv[1] if len(sys.argv) > 1 else None

LAY = """async (job) => {
  const { w, h } = job.meta, st = await stageFrom(job.photo, job.ids, false, job.floor, w, h), pic = Object.assign({}, job.meta), out = [];
  for (const [key, opt, turn] of job.looks) {
    const im = new ImageData(new Uint8ClampedArray(st.px.data), w, h), spec = floorSpec(key, Object.assign({}, FLOOR_DEFAULTS, opt || {}));
    const t0 = performance.now(); layFloor(pic, st, spec, turn || 0, im.data); const first = performance.now() - t0, laid = LAID;
    const again = new Uint8ClampedArray(st.px.data), t1 = performance.now(); layFloor(pic, st, spec, turn || 0, again); const second = performance.now() - t1;
    const c = document.createElement('canvas'); c.width = w; c.height = h; c.getContext('2d').putImageData(im, 0, 0);
    out.push({ png: c.toDataURL('image/png'), first, second, kept: LAID === laid, same: again.every((v, i) => v === im.data[i]), rim: LITS[0].rim.at.length, tint: LITS[0].tint });
  }
  return out;
}"""


def url(arr, kind="png"):
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, "PNG" if kind == "png" else "JPEG", quality=93)
    return "data:image/%s;base64,%s" % ("png" if kind == "png" else "jpeg", base64.b64encode(buf.getvalue()).decode())


def picture(data):
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(data.split(",", 1)[1]))).convert("RGB")).astype(np.float32)


def lum(a):
    return 0.2126 * a[..., 0] + 0.7152 * a[..., 1] + 0.0722 * a[..., 2]


def spot(a, box):
    x0, y0, x1, y1 = box
    return float(lum(a[y0:y1, x0:x1]).mean())


def blotch(a, box):
    """How uneven a stretch of floor is at the size of a board: the spread of its 20-pixel blocks once the slow change of light across it is taken out, as a share of its brightness."""
    x0, y0, x1, y1 = box
    g = cv2.resize(lum(a[y0:y1, x0:x1]), ((x1 - x0) // 20, (y1 - y0) // 20), interpolation=cv2.INTER_AREA)
    yy, xx = np.mgrid[0:g.shape[0], 0:g.shape[1]]
    A = np.stack([xx.ravel(), yy.ravel(), np.ones(g.size)], 1)
    rest = g.ravel() - A @ np.linalg.lstsq(A, g.ravel(), rcond=None)[0]
    return float(rest.std() / g.mean())


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
        pg = await b.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        await pg.goto(BASE); await pg.wait_for_selector("#startBtn")

        async def lay(kind, looks, floor=None):
            img, rough, ids, true, meta = floor_scene.build(kind)
            mask = rough if floor is None else floor(true)
            res = await pg.evaluate(LAY, dict(meta=meta, photo=url(img, "jpeg"), ids=url(np.stack([ids] * 3, -1)), floor=url((mask * 255).astype(np.uint8)), looks=looks))
            for r, look in zip(res, looks):
                r["out"] = picture(r["png"])
                if SHOTS: Image.fromarray(r["out"].astype(np.uint8)).save(os.path.join(SHOTS, "floor-%s-%s%s.jpg" % (kind, look[0], "" if floor is None else "-short")), quality=90)
            return picture(url(img, "jpeg")), true, ids, res

        # ---- an old oak strip floor: light and dark boards with dark seams
        was, true, ids, (walnut, carpet, tile) = await lay("oak", [["walnut", None, 0], ["carpetcream", None, 0], ["porcelain", {"size": "24"}, 0]])
        open_floor = (120, 860, 520, 950)                                   # in front of the sofa: no shadow, no glare, nothing standing on it
        assert blotch(was, open_floor) > 0.05                               # the old boards are plain to see there
        assert blotch(carpet["out"], open_floor) < 0.02, blotch(carpet["out"], open_floor)            # under new carpet they are gone (the old way of lighting left 0.07)
        # the shadow in front of the sofa stays: the new floor is as much darker there as the old one was
        under_table, by_table, at_sofa, by_sofa = (760, 745, 1040, 800), (760, 835, 1040, 875), (200, 716, 520, 730), (200, 790, 520, 830)
        deep = lambda a, dark, lit: spot(a, dark) / spot(a, lit)
        for look in (walnut, carpet, tile):
            assert abs(deep(look["out"], at_sofa, by_sofa) - deep(was, at_sofa, by_sofa)) < 0.1 and deep(look["out"], at_sofa, by_sofa) < 0.6, deep(look["out"], at_sofa, by_sofa)
        # the window's glare shows on a floor that shines, and less on carpet
        glare = lambda a: spot(a, (800, 690, 1000, 712)) / spot(a, by_sofa)
        assert glare(was) > 1 and glare(walnut["out"]) > 1 and glare(carpet["out"]) < glare(walnut["out"]) - 0.05, (glare(was), glare(walnut["out"]), glare(carpet["out"]))
        # nothing but floor changes: a few pixels from the floor's edge the photo is as it was, to the last pixel
        away = cv2.dilate(true.astype(np.uint8), np.ones((3, 3), np.uint8), iterations=8) == 0
        for look in (walnut, carpet, tile):
            assert np.array_equal(look["out"][away], was[away])
            assert look["kept"] and look["same"] and look["rim"] > 500 and look["second"] < look["first"]      # laid once, then kept: a change of wall color does not lay it again
            assert all(0.9 <= v <= 1.1 for v in look["tint"])
        assert not errors, errors

        # ---- the outline three pixels short all round, as it often is around furniture: no rim of old floor is left showing
        short = lambda t: cv2.erode(t.astype(np.uint8), np.ones((3, 3), np.uint8), iterations=3) > 0
        was, true, ids, (ebony,) = await lay("oak", [["ebony", None, 0]], floor=short)
        rim = (cv2.erode(true.astype(np.uint8), np.ones((3, 3), np.uint8), iterations=1) > 0) & ~short(true) & (lum(was) > 130)       # surely floor, lit, and outside the outline
        left = float((lum(ebony["out"])[rim] > 110).mean())
        assert rim.sum() > 1000 and left < 0.12, (int(rim.sum()), left)     # with the outline alone, all of it would still be the old light oak
        things = (cv2.dilate(true.astype(np.uint8), np.ones((3, 3), np.uint8), iterations=2) == 0) & (ids == 0)                       # the sofa, the table and the window, away from their edges
        assert np.abs(ebony["out"][things] - was[things]).mean() < 0.5      # and the search for old floor does not eat into the furniture

        # ---- old tile with dark grout, in warm light: no grid shows through, and the new floor takes the light's color
        was, true, ids, (carpet, gray) = await lay("tile", [["carpetgray", None, 0], ["v_concrete", None, 0]])
        assert blotch(was, open_floor) > 0.03 and blotch(carpet["out"], open_floor) < 0.02, (blotch(was, open_floor), blotch(carpet["out"], open_floor))
        assert carpet["tint"][0] > 1.01 and carpet["tint"][2] < 0.97         # warm light: more red, less blue
        r, g, bl = carpet["out"][880:940, 150:500].reshape(-1, 3).mean(0)
        assert r > bl + 6, (r, g, bl)                                       # so gray carpet is a warm gray here, not a cold one
        assert not errors, errors

        # ---- a plain dark carpet with no glare, where shadows can be measured cleanly: the soft one under the table and the
        #      sharp one at the sofa both come through at their own depth, whatever the new floor
        was, true, ids, looks = await lay("carpet", [["oak", None, 0], ["tile", None, 0], ["carpetcream", None, 0]])
        for look in looks:
            for dark, lit in ((under_table, by_table), (at_sofa, by_sofa)):
                assert abs(deep(look["out"], dark, lit) - deep(was, dark, lit)) < 0.08, (dark, deep(was, dark, lit), deep(look["out"], dark, lit))

        # ---- far away the pattern fades instead of flickering: seen sharp, a checkerboard is black and white squares;
        #      where one pixel takes in several squares it is one even gray, the same from every spot
        near, far = await pg.evaluate("""(() => { const spec = floorSpec('checker', FLOOR_DEFAULTS), out = [0, 0, 0], seen = (foot) => { const v = []; for (let i = 0; i < 40; i++) { floorRGB(spec, 0.37 + i * 0.61, 0.21 + i * 0.43, foot, foot, i, i, out); v.push(Math.round(lumOf(out, 0))); } return [Math.min(...v), Math.max(...v)]; }; return [seen(0.005), seen(4)]; })()""")
        assert near[0] < 60 and near[1] > 200 and far[1] - far[0] <= 6 and 110 < far[0] < 170, (near, far)
        # and a board's seam, a hair wide, never shows as a full dark line once a pixel is wider than it is
        seam = await pg.evaluate("""(() => { const spec = floorSpec('white', FLOOR_DEFAULTS), out = [0, 0, 0], at = (foot) => { floorRGB(spec, spec.pw * 3, 1.3, foot, foot, 0, 0, out); const on = lumOf(out, 0); floorRGB(spec, spec.pw * 3.5, 1.3, foot, foot, 0, 0, out); return on / lumOf(out, 0); }; return [at(0.004), at(0.05), at(0.4)]; })()""")
        assert seam[0] < 0.8 and seam[0] < seam[1] < seam[2] and seam[2] > 0.93, seam
        print("floor preview: ok (first lay %d ms, again %d ms)" % (walnut["first"], walnut["second"]))
        await b.close()

asyncio.run(main())
