"""Synthetic test room: a rendered photo, the true surface map, and rough 'detector' masks."""
import io
import numpy as np, cv2
from PIL import Image

W, H = 1120, 840
CORNER = 700

def ceil_y(x):   # ceiling line
    x = np.asarray(x, np.float64)
    return np.where(x <= CORNER, 110 + (230 - 110) * x / CORNER, 230 + (140 - 230) * (x - CORNER) / (W - CORNER))

def floor_y(x):
    x = np.asarray(x, np.float64)
    return np.where(x <= CORNER, 770 + (650 - 770) * x / CORNER, 650 + (745 - 650) * (x - CORNER) / (W - CORNER))

def build(seed=0, wall_rgb=(201, 196, 182), white_walls=False, blinds=False, skip=(), on_top=False):
    """skip: any of 'dresser', 'picture', 'blinds', 'tv' to draw the room without them. prot code 7 marks blinds.

    on_top: a TV on short feet (prot 8) and a table lamp (prot 9) stand on the dresser. They go when the dresser goes."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:H, 0:W]
    cy, fy = ceil_y(xx), floor_y(xx)
    truth = np.zeros((H, W), np.uint8)          # 1,2 walls 7 ceiling 8 trim 9 door 0 other
    prot = np.zeros((H, W), np.uint8)           # 1 window 2 furniture 3 fixture 4 art 5 outlet 6 floor
    truth[yy < cy] = 7
    wall = (yy >= cy) & (yy < fy)
    truth[wall & (xx < CORNER)] = 1
    truth[wall & (xx >= CORNER)] = 2
    base = (yy >= fy - 22) & (yy < fy)
    truth[base] = 8
    prot[yy >= fy] = 6
    img = np.zeros((H, W, 3), np.float32)
    wall_rgb = (238, 236, 230) if white_walls else wall_rgb
    img[truth == 7] = (245, 243, 236)
    img[truth == 1] = wall_rgb
    img[truth == 2] = np.array(wall_rgb) * 0.88
    img[truth == 8] = (251, 251, 249)
    img[prot == 6] = (150, 115, 80)
    def quad(pts, val_t=None, val_p=None, color=None):
        m = np.zeros((H, W), np.uint8)
        cv2.fillPoly(m, [np.array(pts, np.int32)], 1)
        m = m > 0
        if val_t is not None: truth[m] = val_t; prot[m] = 0
        if val_p is not None: prot[m] = val_p; truth[m] = 0
        if color is not None: img[m] = color
        return m
    # door with casing on the right wall
    quad([(820, 262), (960, 240), (960, 726), (820, 690)], val_t=8, color=(251, 251, 249))
    quad([(836, 280), (944, 262), (944, 722), (836, 694)], val_t=9, color=(236, 233, 226))
    # window with frame on the left wall
    quad([(150, 250), (400, 285), (400, 500), (150, 520)], val_t=8, color=(251, 251, 249))
    quad([(166, 268), (384, 299), (384, 486), (166, 502)], val_p=1, color=(177, 203, 216))
    # dresser against the left wall, picture and outlet
    if blinds and 'blinds' not in skip:
        quad([(166, 268), (384, 299), (384, 486), (166, 502)], val_p=7, color=(232, 230, 224))
        for k in range(9):
            y0 = 280 + k * 24
            cv2.line(img, (166, y0), (384, y0 + 22), (205, 203, 196), 3)
    if 'dresser' not in skip:
        quad([(430, 520), (640, 500), (650, 700), (440, 745)], val_p=2, color=(92, 70, 54))
    if on_top and 'dresser' not in skip:
        if 'tv' not in skip:
            quad([(452, 392), (566, 382), (566, 490), (452, 502)], val_p=8, color=(26, 27, 31))        # screen, about 17 px clear of the dresser top
            quad([(470, 500), (478, 499), (478, 517), (470, 518)], val_p=8, color=(40, 40, 44))        # feet
            quad([(540, 493), (548, 492), (548, 510), (540, 511)], val_p=8, color=(40, 40, 44))
        quad([(596, 440), (632, 437), (628, 470), (600, 472)], val_p=9, color=(236, 222, 180))          # lamp shade
        quad([(610, 470), (618, 470), (618, 504), (610, 505)], val_p=9, color=(120, 100, 70))           # lamp stem
    if 'picture' not in skip:
        quad([(990, 330), (1080, 318), (1080, 392), (990, 398)], val_p=4, color=(60, 80, 110))
    quad([(60, 600), (74, 598), (74, 620), (60, 622)], val_p=5, color=(250, 250, 248))
    quad([(540, 330), (552, 331), (552, 351), (540, 350)], val_p=5, color=(250, 250, 248))
    # ceiling light
    cv2.circle(img, (560, 80), 34, (255, 252, 240), -1); m = np.zeros((H, W), np.uint8); cv2.circle(m, (560, 80), 34, 1, -1); prot[m > 0] = 3; truth[m > 0] = 0
    # lighting: bright near the window side, soft shadow by the dresser
    light = 1.05 - 0.28 * (xx / W) - 0.10 * (yy / H)
    sh = np.zeros((H, W), np.float32)
    if 'dresser' not in skip:
        cv2.fillPoly(sh, [np.array([(640, 520), (700, 540), (700, 690), (650, 700)], np.int32)], 1.0)
    sh = cv2.GaussianBlur(sh, (0, 0), 12)
    img *= (light * (1 - 0.35 * sh))[:, :, None]
    img = cv2.GaussianBlur(img, (0, 0), 0.9)
    img += rng.normal(0, 2.2, img.shape)
    img = np.clip(img, 0, 255).astype(np.uint8)
    buf = io.BytesIO(); Image.fromarray(img).save(buf, "JPEG", quality=90)
    img = np.array(Image.open(io.BytesIO(buf.getvalue())).convert("RGB"))
    return img, truth, prot

def wobble(mask, rng, amp=4.0, wave=70, grow=0):
    """Imitate a detector outline: boundary wanders a few pixels, optional grow/shrink."""
    h, w = mask.shape
    def field():
        small = rng.normal(0, 1, (h // wave + 3, w // wave + 3)).astype(np.float32)
        f = cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC)
        return f / (np.abs(f).max() + 1e-6) * amp
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    out = cv2.remap(mask.astype(np.uint8), xx + field(), yy + field(), cv2.INTER_NEAREST, borderMode=cv2.BORDER_REPLICATE)
    if grow > 0: out = cv2.dilate(out, np.ones((2 * grow + 1,) * 2, np.uint8))
    if grow < 0: out = cv2.erode(out, np.ones((-2 * grow + 1,) * 2, np.uint8))
    return out > 0

def detector(truth, prot, seed=1, miss_baseboard=True, miss_small=True, amp=4.0, leak_small=False, sees_tv=False):
    """Rough masks per category, the way the segmentation service returns them.

    sees_tv: the service recognises the TV. If not, the TV is a thing nobody named."""
    rng = np.random.default_rng(seed)
    base = (truth == 8) & (np.mgrid[0:H, 0:W][0] > 560) & ~cv2.dilate(((truth == 9)).astype(np.uint8), np.ones((41, 41), np.uint8)).astype(bool)
    casing = (truth == 8) & ~base
    parts = {k: [] for k in ("wall", "ceiling", "trim", "door", "window", "furniture", "fixtures", "blinds", "art", "tv", "floor")}
    for wid in (1, 2):
        m = truth == wid
        if miss_baseboard:                      # wall outline runs over the baseboard
            m = m | (base & (cv2.dilate((truth == wid).astype(np.uint8), np.ones((49, 49), np.uint8)) > 0))
        if leak_small:                          # wall outline also runs over outlets and the picture
            m = m | (np.isin(prot, (4, 5)) & (cv2.dilate((truth == wid).astype(np.uint8), np.ones((201, 201), np.uint8)) > 0))
        parts["wall"].append(wobble(m, rng, amp, grow=-1))
    parts["ceiling"].append(wobble((truth == 7) | (prot == 3), rng, amp, grow=-1))
    if not miss_baseboard:
        parts["trim"].append(wobble(base, rng, amp * 0.5))
    parts["trim"].append(wobble(casing, rng, amp * 0.5))
    parts["door"].append(wobble(truth == 9, rng, amp * 0.6))
    parts["window"].append(wobble((prot == 1) | (prot == 7), rng, amp * 0.6))
    if (prot == 7).any():
        parts["blinds"].append(wobble(prot == 7, rng, amp * 0.5))
    if (prot == 2).any():
        parts["furniture"].append(wobble(prot == 2, rng, amp * 0.7))
    if (prot == 4).any():
        parts["art"].append(wobble(prot == 4, rng, 1.5))
    parts["fixtures"].append(wobble(prot == 3, rng, amp * 0.5))
    if (prot == 9).any():
        parts["fixtures"].append(wobble(prot == 9, rng, 1.0))
    if sees_tv and (prot == 8).any():
        parts["tv"].append(wobble(prot == 8, rng, 1.0))
    parts["floor"].append(wobble(prot == 6, rng, amp * 0.6))
    if not miss_small:
        parts["furniture"].append(wobble((prot == 4) | (prot == 5), rng, 1.0))
    return parts


def harsh(img, truth, seed=7, streak=False):
    """Make the test photo untidy: sun patches, a lamp glow, wall texture, vignette, grain."""
    rng = np.random.default_rng(seed)
    f = img.astype(np.float32); H, W = truth.shape
    wall = (truth == 1) | (truth == 2)
    sun = np.zeros((H, W), np.float32)
    cv2.fillPoly(sun, [np.array([(70, 330), (140, 300), (150, 420), (80, 470)], np.int32)], 1.0)
    if streak: cv2.fillPoly(sun, [np.array([(402, 300), (418, 302), (418, 500), (402, 498)], np.int32)], 1.0)
    cv2.fillPoly(sun, [np.array([(735, 300), (800, 310), (800, 560), (735, 520)], np.int32)], 1.0)
    sun = cv2.GaussianBlur(sun, (0, 0), 1.2) * wall
    f *= (1 + 0.32 * sun)[:, :, None]; f[:, :, 2] *= (1 - 0.05 * sun)
    glow = np.zeros((H, W), np.float32); cv2.circle(glow, (300, 610), 70, 1.0, -1); glow = cv2.GaussianBlur(glow, (0, 0), 45)
    f[:, :, 0] *= 1 + 0.30 * glow; f[:, :, 1] *= 1 + 0.20 * glow; f[:, :, 2] *= 1 + 0.05 * glow
    tex = cv2.GaussianBlur(rng.normal(0, 1, (H, W)).astype(np.float32), (0, 0), 1.5); tex /= tex.std()
    f *= (1 + 0.025 * tex * wall)[:, :, None]
    yy, xx = np.mgrid[0:H, 0:W]
    f *= (1 - 0.25 * (((xx - W / 2) / W) ** 2 + ((yy - H / 2) / H) ** 2) * 2)[:, :, None]
    f += rng.normal(0, 4.0, f.shape)
    out = np.clip(f, 0, 255).astype(np.uint8)
    buf = io.BytesIO(); Image.fromarray(out).save(buf, "JPEG", quality=82)
    return np.array(Image.open(io.BytesIO(buf.getvalue())).convert("RGB")), sun > 0.5

