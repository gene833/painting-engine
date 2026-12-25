"""Checks for our own color palette (palette.js, made by tools/make_palette.py)."""
import os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools")); sys.path.insert(0, ROOT)
import make_palette as P


def test_palette_is_whole_and_in_order():
    fams = P.build()
    strips = [s for _, ss in fams for s in ss]
    colors = [h for _, hs in strips for h in hs]
    assert [f for f, _ in fams][:2] == ["Whites", "Neutrals"] and len(fams) == 14 and len(strips) == 230 and len(colors) == 1610
    assert len(set(colors)) == 1610 and all(re.fullmatch(r"[0-9A-F]{6}", h) for h in colors)                 # every color is its own
    names = [n for n, _ in strips]
    assert len({n.lower() for n in names}) == 230 and all(n.isalpha() and n.lower() not in P.TAKEN for n in names)
    for name, hs in strips:                                                                                   # each strip runs light to dark
        lum = [P.luminance(h) for h in hs]
        assert all(a > b for a, b in zip(lum, lum[1:])), name
    assert all(P.luminance(h) > 0.78 for _, hs in dict(fams)["Whites"] for h in hs)                           # whites are white
    assert all(max(int(h[i:i + 2], 16) for i in (0, 2, 4)) - min(int(h[i:i + 2], 16) for i in (0, 2, 4)) < 40 for _, hs in dict(fams)["Neutrals"] for h in hs)
    greens = dict(dict(fams)["Greens"])["Emerald"][4]
    assert int(greens[2:4], 16) > int(greens[0:2], 16) + 60 and int(greens[2:4], 16) > int(greens[4:6], 16) + 60   # and greens are green


def test_the_file_is_what_the_script_makes_and_is_served():
    with open(P.OUT, encoding="utf-8") as f:
        on_disk = f.read()
    assert on_disk == P.render(P.build()), "palette.js was edited by hand or is stale: run tools/make_palette.py"
    assert "Not taken from any paint company" in on_disk and on_disk.count('"') == 2 * (14 + 230 * 2) + 2    # one quoted example name in the heading
    os.environ.setdefault("BETA_ACCESS_TOKEN", "x" * 32)
    from ai_beta import app as A
    r = A.app.test_client().get("/palette.js")
    assert r.status_code == 200 and r.get_data(as_text=True) == on_disk
