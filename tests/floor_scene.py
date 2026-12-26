"""A second test room, for the floor preview: a drawn photo whose old floor has a pattern of its own (oak strips or
tile with dark grout), soft shadows under a sofa and a table, and window glare, with the outlines the AI would give.

The first test room (room_scene.py) has a plain floor, which cannot show whether a new floor keeps the room's
shadows, hides the old floor's pattern, or leaves a rim of old floor around the furniture. This one can."""
import numpy as np, cv2

W, H = 1280, 960
F = 0.75 * max(W, H)          # the app's own guess at the lens
Y0 = 0.36 * H                 # horizon (camera tipped down a little)
CAM = 5.0                     # camera height, feet
CX = W / 2
HALF, BACK, CEIL = 7.0, 16.0, 8.0


def proj(X, Y, Z):
    """A point in the room (feet; Y up from the floor) to the picture."""
    return CX + F * X / Z, Y0 + F * (CAM - Y) / Z


def noise(shape, scale, rng):
    small = rng.random((max(2, int(shape[0] / scale) + 2), max(2, int(shape[1] / scale) + 2))).astype(np.float32)
    return cv2.resize(small, (shape[1], shape[0]), interpolation=cv2.INTER_CUBIC)


def build(kind='oak', seed=3):
    """kind: 'oak' (strip floor), 'tile' (dark grout, warm light) or 'carpet' (dark, plain).

    Returns the photo, the floor outline as a detector would give it, the surface map (1 to 3 walls, 7 ceiling,
    8 trim), the true floor, and the picture's size, horizon and lens."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    img = np.zeros((H, W, 3), np.float32)
    ids = np.zeros((H, W), np.uint8)            # 1 back wall, 2 left, 3 right, 7 ceiling, 8 trim
    floor = np.zeros((H, W), bool)

    # ---- the shell: for each pixel, which surface the ray hits first
    dy = yy - Y0
    with np.errstate(divide='ignore', invalid='ignore'):
        zf = np.where(dy > 0, F * CAM / dy, np.inf)               # floor
        zc = np.where(dy < 0, F * (CAM - CEIL) / dy, np.inf)      # ceiling
        zx = np.where(xx != CX, F * HALF / np.abs(xx - CX), np.inf)   # side walls
    z = np.minimum(np.minimum(zf, zc), np.minimum(zx, BACK))
    X = (xx - CX) * z / F
    Yw = CAM - dy * z / F                                           # height above the floor of the hit point
    is_floor = (zf <= z + 1e-4)
    is_ceil = (zc <= z + 1e-4) & ~is_floor
    is_back = (z >= BACK - 1e-4) & ~is_floor & ~is_ceil
    is_side = ~is_floor & ~is_ceil & ~is_back
    floor[:] = is_floor
    ids[is_ceil] = 7
    ids[is_back] = 1
    ids[is_side & (xx < CX)] = 2
    ids[is_side & (xx >= CX)] = 3

    warm = np.array([1.0, 1.0, 1.0], np.float32)
    wall = np.array([214, 208, 196], np.float32)
    if kind == 'tile':
        warm = np.array([1.07, 1.0, 0.86], np.float32)
    if kind == 'carpet':
        wall = np.array([196, 204, 210], np.float32)

    # light: a window on the left wall lights the room from the left
    lit = 1.08 - 0.22 * (X + HALF) / (2 * HALF) - 0.08 * (z / BACK)
    img[is_ceil] = (246, 244, 238)
    img[is_back] = wall
    img[is_side & (xx < CX)] = wall * 0.93
    img[is_side & (xx >= CX)] = wall * 0.86

    # ---- the old floor
    Zf = np.where(is_floor, z, 0)
    Xf = np.where(is_floor, X, 0)
    if kind == 'oak':
        bw = 0.27
        col = np.floor(Xf / bw).astype(np.int32)
        off = (np.sin(col * 12.9898) * 43758.5453) % 1.0 * 3.0
        row = np.floor((Zf + off) / 3.0).astype(np.int32)
        tone = ((np.sin(col * 78.233 + row * 37.719) * 43758.5453) % 1.0).astype(np.float32)
        base = np.array([196, 142, 82], np.float32)[None, None, :] * (0.84 + 0.30 * tone[..., None])
        fu = Xf / bw - np.floor(Xf / bw)
        fv = (Zf + off) / 3.0 - np.floor((Zf + off) / 3.0)
        seam = (np.minimum(fu, 1 - fu) * bw < 0.012) | (np.minimum(fv, 1 - fv) * 3.0 < 0.012)
        base = np.where(seam[..., None], base * 0.55, base)
        grain = 1 + 0.07 * (noise((H, W), 3, rng) - 0.5)[..., None]
        fl = base * grain
        gloss = 0.5
    elif kind == 'tile':
        t = 1.0
        iu, iv = np.floor(Xf / t), np.floor(Zf / t)
        tone = ((np.sin(iu * 78.233 + iv * 37.719) * 43758.5453) % 1.0).astype(np.float32)
        base = np.array([214, 200, 178], np.float32)[None, None, :] * (0.95 + 0.08 * tone[..., None])
        fu, fv = Xf / t - iu, Zf / t - iv
        grout = (np.minimum(fu, 1 - fu) * t < 0.03) | (np.minimum(fv, 1 - fv) * t < 0.03)
        fl = np.where(grout[..., None], np.array([96, 90, 84], np.float32)[None, None, :], base)
        gloss = 0.35
    else:
        fl = np.array([92, 84, 78], np.float32)[None, None, :] * (1 + 0.10 * (rng.random((H, W, 1)).astype(np.float32) - 0.5))
        fl = fl * (1 + 0.05 * (noise((H, W), 40, rng) - 0.5)[..., None])
        gloss = 0.0
    img[is_floor] = fl[is_floor]

    # ---- things: drawn far to near. Each is a box; legs are thin boxes.
    things = np.zeros((H, W), bool)

    def box(x0, x1, z0, z1, y0, y1, color, shade_side=0.8, shade_top=1.08):
        c = np.array(color, np.float32)
        def face(pts, k):
            p = np.array([proj(*q) for q in pts], np.float32)
            m = np.zeros((H, W), np.uint8)
            cv2.fillPoly(m, [np.round(p).astype(np.int32)], 1, lineType=cv2.LINE_8)
            m = m > 0
            img[m] = c * k
            things[m] = True
            ids[m] = 0
            floor[m] = False
        face([(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)], shade_top)                    # top
        if x0 > 0: face([(x0, y0, z0), (x0, y1, z0), (x0, y1, z1), (x0, y0, z1)], shade_side)       # side facing the camera's middle
        if x1 < 0: face([(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)], shade_side)
        face([(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0)], 1.0)                          # front

    # baseboards (trim) along the three walls
    def trim(pts):
        p = np.array([proj(*q) for q in pts], np.float32)
        m = np.zeros((H, W), np.uint8); cv2.fillPoly(m, [np.round(p).astype(np.int32)], 1); m = m > 0
        img[m] = (250, 249, 245); ids[m] = 8
    trim([(-HALF, 0, BACK), (HALF, 0, BACK), (HALF, 0.45, BACK), (-HALF, 0.45, BACK)])
    trim([(-HALF, 0, 6.5), (-HALF, 0, BACK), (-HALF, 0.45, BACK), (-HALF, 0.45, 6.5)])
    trim([(HALF, 0, 6.5), (HALF, 0, BACK), (HALF, 0.45, BACK), (HALF, 0.45, 6.5)])
    # window on the back wall
    p = np.array([proj(*q) for q in [(1.5, 3, BACK), (5, 3, BACK), (5, 6.6, BACK), (1.5, 6.6, BACK)]], np.float32)
    m = np.zeros((H, W), np.uint8); cv2.fillPoly(m, [np.round(p).astype(np.int32)], 1); m = m > 0
    img[m] = (232, 240, 246); ids[m] = 0

    # shadows and glare on the old floor, before the things are drawn over it
    shadow = np.ones((H, W), np.float32)
    def soft(x0, x1, z0, z1, depth, blur):
        p = np.array([proj(*q) for q in [(x0, 0, z0), (x1, 0, z0), (x1, 0, z1), (x0, 0, z1)]], np.float32)
        m = np.zeros((H, W), np.float32); cv2.fillPoly(m, [np.round(p).astype(np.int32)], 1.0)
        m = cv2.GaussianBlur(m, (0, 0), blur)
        np.minimum(shadow, 1 - depth * m, out=shadow)
    soft(-5.7, -0.3, 12.2, 16, 0.55, 7)           # under and in front of the sofa
    soft(0.7, 4.4, 10.2, 12.9, 0.38, 9)           # under the table (light comes from the left, so it falls right)
    soft(-HALF, HALF, 15.6, 16, 0.3, 4)           # along the back baseboard
    soft(-HALF, -6.75, 6, 16, 0.25, 4)
    glare = np.zeros((H, W), np.float32)
    if gloss:
        gx0, gy0 = proj(1.5, 0, 15.9); gx1, gy1 = proj(5, 0, 15.9)
        gm = np.zeros((H, W), np.float32)
        q = np.array([[gx0, gy0], [gx1, gy1], [gx1 + 60, gy0 + 250], [gx0 - 10, gy0 + 250]], np.int32)
        cv2.fillPoly(gm, [q], 1.0)
        gm = cv2.GaussianBlur(gm, (0, 0), 16) * np.clip(1 - (yy - gy0) / 300, 0, 1)
        glare = gloss * 150 * gm
    fmask = is_floor
    img[fmask] = (img[fmask] * (lit[fmask] * shadow[fmask])[:, None]) + glare[fmask][:, None]
    for sel in (is_back, is_side, is_ceil):
        k = sel & (ids != 8) & (ids != 0)
        img[k] *= lit[k][:, None]

    box(-5.5, -0.5, 13.0, 16.0, 0.0, 2.7, (70, 86, 104))                     # sofa
    box(-5.5, -0.5, 15.2, 16.0, 2.7, 3.6, (62, 78, 96))                      # its back
    for lx, lz in ((0.6, 12.4), (3.9, 12.4), (0.6, 10.6), (3.9, 10.6)):       # table legs, far ones first
        box(lx, lx + 0.18, lz, lz + 0.18, 0.0, 1.4, (60, 44, 34))
    box(0.5, 4.2, 10.5, 12.7, 1.4, 1.55, (86, 62, 46))                        # table top

    img *= warm[None, None, :]
    img = cv2.GaussianBlur(img, (0, 0), 0.8)
    img += rng.normal(0, 1.6, img.shape).astype(np.float32)
    img = np.clip(img, 0, 255).astype(np.uint8)
    ok, enc = cv2.imencode('.jpg', img[..., ::-1], [cv2.IMWRITE_JPEG_QUALITY, 88])
    img = cv2.imdecode(enc, cv2.IMREAD_COLOR)[..., ::-1]

    # the outline as a detector would give it: right to within a pixel or two, with a slightly wobbly edge
    f = floor.astype(np.float32)
    f = cv2.GaussianBlur(f, (0, 0), 1.6) + 0.22 * (noise((H, W), 9, rng) - 0.5)
    rough = f > 0.5
    return img, rough, ids, floor, dict(w=W, h=H, horizon=float(Y0), focal=float(F))
