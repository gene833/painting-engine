"""Build Paint Studio's own color palette: palette.js.

    python tools/make_palette.py          writes palette.js next to the pages
    python tools/make_palette.py --check  fails if palette.js is not what this script makes

The colors are laid out from scratch on a grid in the OKLCH color space (lightness, colorfulness, hue),
the way a fan deck is organised: strips of seven steps from light to dark. Whites and neutrals get the
most strips, because that is where most walls end up; every hue then gets five strips, from soft to bold.
Nothing here is taken from a paint company's color list, and the names are our own: one word per strip
and a step number, such as "Fern 4". Once customers have used a name, do not change what it means:
add strips, never reorder or rename them.
"""
import json, math, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "palette.js")

# Words already used by the quick colors, the floors and the parts of a room are kept out of the strip names.
TAKEN = {"cream", "greige", "gray", "grey", "charcoal", "black", "sage", "forest", "sky", "blue", "navy", "clay", "blush", "butter", "white",
         "oak", "walnut", "maple", "honey", "espresso", "slate", "marble", "terracotta", "stone", "tile", "carpet",
         "wall", "walls", "ceiling", "trim", "door", "doors", "floor", "picture", "furniture", "blinds", "curtain", "window"}


def to_srgb(L, C, h):
    """OKLCH to sRGB, each channel 0..1 before clipping (values outside mean the color cannot be shown)."""
    a, b = C * math.cos(math.radians(h)), C * math.sin(math.radians(h))
    l_, m_, s_ = L + 0.3963377774 * a + 0.2158037573 * b, L - 0.1055613458 * a - 0.0638541728 * b, L - 0.0894841775 * a - 1.2914855480 * b
    l, m, s = l_ ** 3, m_ ** 3, s_ ** 3
    lin = (4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s, -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s, -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s)
    return tuple(12.92 * v if v <= 0.0031308 else 1.055 * (max(v, 0) ** (1 / 2.4)) - 0.055 for v in lin)


def to_hex(L, C, h):
    """The nearest color a screen can show: colorfulness is eased back until it fits."""
    lo, hi = 0.0, C
    if all(-0.0005 <= v <= 1.0005 for v in to_srgb(L, C, h)):
        lo = C
    else:
        for _ in range(24):
            mid = (lo + hi) / 2
            if all(-0.0005 <= v <= 1.0005 for v in to_srgb(L, mid, h)):
                lo = mid
            else:
                hi = mid
    return "".join("%02X" % round(min(1, max(0, v)) * 255) for v in to_srgb(L, lo, h))


def luminance(hexa):
    lin = [(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4) for c in (int(hexa[i:i + 2], 16) / 255 for i in (0, 2, 4))]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


# Seven steps, light to dark, and how much of a strip's colorfulness each step carries.
HUE_L, HUE_SHAPE = (0.955, 0.91, 0.84, 0.75, 0.63, 0.50, 0.37), (0.30, 0.50, 0.78, 1.0, 1.0, 0.86, 0.66)


def between(lights, last):
    """The same ladder moved half a step down. Every other strip uses it, so neighbouring strips fill each other's gaps
    and any color has one of ours close by."""
    return tuple((a + b) / 2 for a, b in zip(lights, lights[1:])) + (last,)
TIERS = (0.035, 0.06, 0.09, 0.125, 0.175)                 # five strips per hue, soft to bold (the neutrals cover anything quieter)
NEUTRAL_L, NEUTRAL_SHAPE = (0.93, 0.87, 0.79, 0.69, 0.57, 0.44, 0.30), (0.7, 0.85, 1.0, 1.0, 1.0, 0.9, 0.8)
WHITE_L, WHITE_SHAPE = (0.99, 0.98, 0.97, 0.96, 0.95, 0.94, 0.925), (0.3, 0.45, 0.6, 0.75, 0.9, 1.0, 1.1)

# name, hue, colorfulness
WHITES = [("Snow", 0, 0), ("Cotton", 85, .008), ("Milk", 85, .014), ("Vanilla", 85, .022), ("Linen", 70, .010), ("Ivory", 70, .018), ("Chalk", 100, .010), ("Magnolia", 100, .018),
          ("Shell", 55, .010), ("Porcelain", 30, .008), ("Powder", 0, .008), ("Jasmine", 140, .008), ("Frost", 190, .008), ("Cloud", 240, .008), ("Pearl", 280, .008), ("Opal", 330, .008)]
NEUTRAL_HUES = (20, 45, 60, 75, 90, 110, 150, 200, 240, 265, 310)
NEUTRAL_NAMES = ["Mushroom", "Truffle", "Cocoa", "Oat", "Biscuit", "Camel", "Sand", "Jute", "Khaki", "Putty", "Barley", "Hemp", "Pebble", "Canvas", "Burlap", "Driftwood", "Reed", "Hazel",
                 "Fog", "Seagrass", "Lichen", "Mist", "Drizzle", "Marsh", "Dove", "Pewter", "Steel", "Ash", "Smoke", "Storm", "Shale", "Heron", "Mink"]
NEUTRALS = [("Flint", 0, 0)] + [(NEUTRAL_NAMES[i * 3 + j], h, c) for i, h in enumerate(NEUTRAL_HUES) for j, c in enumerate((.005, .011, .019))]
# Twelve families of three hues; five names per hue, soft to bold.
HUES = [("Pinks", 350, ["Ballet", "Peony", "Carnation", "Camellia", "Azalea", "Petal", "Rosebud", "Flamingo", "Hibiscus", "Watermelon", "Conch", "Salmon", "Guava", "Coral", "Geranium"]),
        ("Reds", 20, ["Rosehip", "Rhubarb", "Cranberry", "Cherry", "Cardinal", "Adobe", "Brick", "Paprika", "Poppy", "Tomato", "Canyon", "Cinnamon", "Chili", "Ember", "Flame"]),
        ("Oranges", 50, ["Sienna", "Copper", "Persimmon", "Tangerine", "Pumpkin", "Nutmeg", "Ginger", "Apricot", "Marmalade", "Clementine", "Almond", "Caramel", "Amber", "Marigold", "Saffron"]),
        ("Yellows", 80, ["Wheat", "Straw", "Mustard", "Goldenrod", "Sunflower", "Flax", "Hay", "Maize", "Daffodil", "Lemon", "Parchment", "Chamomile", "Custard", "Citron", "Canary"]),
        ("Limes", 110, ["Olive", "Artichoke", "Pear", "Chartreuse", "Lime", "Bamboo", "Celery", "Pistachio", "Avocado", "Kiwi", "Willow", "Moss", "Leek", "Sprout", "Apple"]),
        ("Greens", 140, ["Thyme", "Fern", "Basil", "Clover", "Shamrock", "Laurel", "Juniper", "Ivy", "Meadow", "Emerald", "Eucalyptus", "Spruce", "Pine", "Mint", "Jade"]),
        ("Teals", 170, ["Aloe", "Seaglass", "Spearmint", "Lagoon", "Malachite", "Agave", "Verdigris", "Teal", "Reef", "Peacock", "Tide", "Cove", "Surf", "Pool", "Turquoise"]),
        ("Aquas", 200, ["Rainwater", "Glacier", "Aqua", "Bay", "Splash", "Brook", "Stream", "Fjord", "Marine", "Cerulean", "Haze", "Chambray", "Lake", "Regatta", "Azure"]),
        ("Blues", 230, ["Breeze", "Bluebell", "Cornflower", "Bluebird", "Cobalt", "Denim", "River", "Delft", "Sapphire", "Lapis", "Dusk", "Harbor", "Atlantic", "Ultramarine", "Royal"]),
        ("Indigos", 260, ["Twilight", "Blueberry", "Indigo", "Admiral", "Ink", "Thistle", "Periwinkle", "Larkspur", "Iris", "Hyacinth", "Wisteria", "Lupine", "Violet", "Crocus", "Pansy"]),
        ("Purples", 290, ["Heather", "Lavender", "Lilac", "Amethyst", "Grape", "Mauve", "Orchid", "Plum", "Mulberry", "Aubergine", "Fig", "Damson", "Boysenberry", "Petunia", "Fuchsia"]),
        ("Berries", 320, ["Rosewood", "Beet", "Raspberry", "Magenta", "Bougainvillea", "Foxglove", "Cosmos", "Dahlia", "Sangria", "Merlot", "Rosewater", "Tulip", "Begonia", "Cerise", "Zinnia"])]


def build():
    """[(family, [(strip name, [seven hex colors, light to dark])])]"""
    seen, names = set(), set()

    def strip(name, hue, chroma, lights, shape):
        key = name.lower()
        assert key not in names and key not in TAKEN and name.isalpha(), "strip name used twice or already taken: " + name
        names.add(key)
        out = []
        for L, k in zip(lights, shape):
            hexa = to_hex(L, chroma * k, hue)
            while hexa in seen or (out and luminance(hexa) >= luminance(out[-1])):      # every color is its own, and each step is darker than the last
                L -= 0.002
                hexa = to_hex(L, chroma * k, hue)
            seen.add(hexa); out.append(hexa)
        return name, out

    neutral_low, hue_low = between(NEUTRAL_L, 0.25), between(HUE_L, 0.31)
    families = [("Whites", [strip(n, h, c, WHITE_L, WHITE_SHAPE) for n, h, c in WHITES]),
                ("Neutrals", [strip(n, h, c, neutral_low if k % 2 else NEUTRAL_L, NEUTRAL_SHAPE) for k, (n, h, c) in enumerate(NEUTRALS)])]
    for f, (family, first, words) in enumerate(HUES):
        assert len(words) == 15, family
        families.append((family, [strip(words[i * 5 + t], (first + i * 10) % 360, TIERS[t], hue_low if (f + i + t) % 2 else HUE_L, HUE_SHAPE) for i in range(3) for t in range(5)]))
    return families


def render(families):
    count = sum(len(strips) * 7 for _, strips in families)
    head = ("// Paint Studio's own colors: %d of them, in strips of seven from light to dark, like a fan deck.\n"
            "// Made by tools/make_palette.py from a grid in the OKLCH color space. Not taken from any paint company's list.\n"
            "// A color's name is its strip and its step, such as \"Fern 4\". Do not edit by hand: change the script and run it.\n" % count)
    rows = ",\n".join("  [%s, [%s]]" % (json.dumps(f), ", ".join("[%s, %s]" % (json.dumps(n), json.dumps("".join(h))) for n, h in strips)) for f, strips in families)
    return head + "const PALETTE = [\n" + rows + "\n];\n"


if __name__ == "__main__":
    text = render(build())
    if "--check" in sys.argv:
        sys.exit(0 if os.path.exists(OUT) and open(OUT, encoding="utf-8").read() == text else "palette.js is not what tools/make_palette.py makes: run the script")
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(text)
    fams = build()
    print(len(fams), "families,", sum(len(s) for _, s in fams), "strips,", sum(len(s) * 7 for _, s in fams), "colors,", os.path.getsize(OUT), "bytes")
