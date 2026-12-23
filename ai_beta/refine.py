"""Outline clean-up for the paint preview.

Takes the rough surface map built from the segmentation masks and the photo
itself, and returns a cleaner map:

  1. close_seams      - thin unlabeled slivers between two surfaces, pinholes
  2. clear_off_colour - thin off-colour strips along a wall's edge (missed
                        baseboard, casing) and small plates (outlets, switches)
                        are taken out of the wall so they are not painted
  3. straighten       - nearly straight boundaries become straight lines,
                        nudged onto the real edge in the photo when one is there
  4. snap_to_photo    - boundaries move a few pixels onto the photo's own edges
  5. encode           - soft, anti-aliased edges for the browser

Surface ids: 1-6 walls, 7 ceiling, 8 trim, 9 doors, 0 not painted.
Nothing here ever labels a protected pixel.
"""
import cv2
import numpy as np

WALLS = (1, 2, 3, 4, 5, 6)
CEILING, TRIM, DOOR = 7, 8, 9
CLEAR = 10      # taken out of a wall by clear_off_colour; never painted
NOPAIR = 255    # protected objects: boundaries against these are left alone
K3 = np.ones((3, 3), np.uint8)


def _scale(shape):
    return max(shape) / 1280.0


def close_seams(labels, locked, gap):
    """Give thin unlabeled slivers between two surfaces to the nearer one; fill pinholes."""
    out = labels.copy()
    free = (labels == 0) & ~locked
    ids = [int(i) for i in np.unique(labels) if i]
    if not ids or not free.any():
        return out
    h, w = labels.shape
    best = np.full((h, w), 1e9, np.float32)
    second = np.full((h, w), 1e9, np.float32)
    who = np.zeros((h, w), np.uint8)
    # direction away from the nearest / second-nearest surface, to tell a real
    # seam (surfaces on opposite sides) from a corner where two surfaces end
    bx, by, sx, sy = (np.zeros((h, w), np.float32) for _ in range(4))
    for i in ids:
        d = cv2.distanceTransform((labels != i).astype(np.uint8), cv2.DIST_L2, 5)
        gx = cv2.Sobel(d, cv2.CV_32F, 1, 0, ksize=3) / 8.0
        gy = cv2.Sobel(d, cv2.CV_32F, 0, 1, ksize=3) / 8.0
        closer = d < best
        nxt = ~closer & (d < second)
        sx = np.where(closer, bx, np.where(nxt, gx, sx))
        sy = np.where(closer, by, np.where(nxt, gy, sy))
        second = np.where(closer, best, np.where(nxt, d, second))
        bx = np.where(closer, gx, bx)
        by = np.where(closer, gy, by)
        who[closer] = i
        best = np.where(closer, d, best)
    opposed = (bx * sx + by * sy) < -0.5 * np.hypot(bx, by) * np.hypot(sx, sy)
    seam = free & (best + second <= gap + 1.5) & opposed
    out[seam] = who[seam]
    # Pinholes: tiny unlabeled specks sitting inside one surface.
    hole = ((out == 0) & ~locked).astype(np.uint8)
    n, comp, stats, _ = cv2.connectedComponentsWithStats(hole, connectivity=4)
    if n > 1:
        limit = max(6, int(36 * _scale(labels.shape) ** 2))
        small = stats[:, cv2.CC_STAT_AREA] <= limit
        small[0] = False
        tiny = small[comp]
        if tiny.any():
            k5 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
            for i in ids:
                closed = cv2.morphologyEx((out == i).astype(np.uint8), cv2.MORPH_CLOSE, k5) > 0
                out[closed & tiny & (out == 0)] = i
    return out


def clear_off_colour(labels, rgb, locked):
    """Find parts of a wall outline that are plainly not wall.

    Returns a boolean map of pixels to take out of the walls: thin strips along
    the outline's edge that are much brighter or a different colour than the
    wall around them (baseboard or casing the detector missed), and small
    compact plates inside the wall (outlets, switches, thermostats).
    Shadows are left alone: they are darker but keep the wall's colour.
    """
    h, w = labels.shape
    wall = (labels >= 1) & (labels <= 6)
    area = int(wall.sum())
    none = np.zeros((h, w), bool)
    if area < 400:
        return none
    s = _scale(labels.shape)
    lab = cv2.cvtColor(cv2.GaussianBlur(rgb, (3, 3), 0), cv2.COLOR_RGB2LAB).astype(np.float32)
    L, A, B = lab[:, :, 0], lab[:, :, 1] - 128, lab[:, :, 2] - 128
    # The wall's own colour is measured away from its edges, so a strip of
    # trim caught inside the outline cannot pull the reference toward itself.
    e = int(max(8, round(min(h, w) * 0.03)))
    inner = cv2.erode(wall.astype(np.uint8), np.ones((2 * e + 1, 2 * e + 1), np.uint8)) > 0
    if inner.sum() < 200:
        return none
    glob = [float(np.median(c[inner])) for c in (L, A, B)]
    # Things that are plainly not wall (a dark picture, a bright plate) must not
    # colour the reference either, so it is built in two passes.
    ref = inner & (np.abs(L - glob[0]) < 70) & (np.hypot(A - glob[1], B - glob[2]) < 25)
    c_here = np.hypot(A, B)
    k5 = np.ones((5, 5), np.uint8)
    odd = none
    for _ in range(2):
        m = ref.astype(np.float32)
        mean = None
        for k in (4 * e + 1, 12 * e + 1):
            cnt = cv2.boxFilter(m, -1, (k, k), normalize=False)
            cur = [cv2.boxFilter(c * m, -1, (k, k), normalize=False) / np.maximum(cnt, 1e-3) for c in (L, A, B)]
            if mean is None:
                mean, have = cur, cnt >= 0.02 * k * k
            else:
                fill = ~have & (cnt >= 0.004 * k * k)
                for a_, b_ in zip(mean, cur):
                    a_[fill] = b_[fill]
                have |= fill
        for a_, g_ in zip(mean, glob):
            a_[~have] = g_
        ratio = np.clip(L / np.maximum(mean[0], 1), 0.3, 1.6)
        dc = np.hypot(A - mean[1] * ratio, B - mean[2] * ratio)
        dark = wall & (L < mean[0] * 0.6)
        # Brighter with the wall's own hue is light falling on the wall. White trim is
        # brighter AND less colourful than the wall would be in that light. On a wall
        # with no colour to lose (white, grey) brightness alone has to do.
        c_wall = np.hypot(mean[1], mean[2])
        washed = (c_wall < 5) | (c_here < 0.6 * c_wall * ratio)
        main = wall & ((dc > 11) | ((L - mean[0] > 22) & washed))
        odd = main | dark
        ref = ref & ~(cv2.dilate(odd.astype(np.uint8), k5) > 0)
        if ref.sum() < 200:
            return none
    # Near the outline's edge, also compare each pixel with the wall a short way
    # further in. That reference sits in the same light, so a baseboard in the
    # shadow of a dresser still reads as brighter than the wall above it.
    depth = float(max(10, round(min(h, w) * 0.045)))
    dist_in = cv2.distanceTransform(wall.astype(np.uint8), cv2.DIST_L2, 5)
    dgx = cv2.Sobel(dist_in, cv2.CV_32F, 1, 0, ksize=3) / 8.0
    dgy = cv2.Sobel(dist_in, cv2.CV_32F, 0, 1, ksize=3) / 8.0
    norm = np.maximum(np.hypot(dgx, dgy), 1e-3)
    push = np.clip(depth - dist_in, 0, depth)
    yy, xx = np.indices((h, w), dtype=np.float32)
    mx, my = xx + dgx / norm * push, yy + dgy / norm * push
    smooth = cv2.blur(lab, (5, 5))
    deep = cv2.remap(smooth, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    # the comparison only counts where the point further in is ordinary wall
    plain = cv2.erode((wall & ~odd).astype(np.uint8), k5).astype(np.float32)
    landed = (cv2.remap(dist_in, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE) >= depth * 0.6) & (cv2.remap(plain, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT) > 0.95)
    dL, dA, dB = deep[:, :, 0], deep[:, :, 1] - 128, deep[:, :, 2] - 128
    r2 = np.clip(L / np.maximum(dL, 1), 0.3, 1.6)
    c_deep = np.hypot(dA, dB)
    edge_odd = wall & (dist_in < depth) & landed & (((L > dL * 1.10 + 6) & ((c_deep < 5) | (c_here < 0.6 * c_deep * r2))) | (np.hypot(A - dA * r2, B - dB * r2) > 11))
    main = main | edge_odd
    odd = odd | edge_odd
    if odd.sum() > area * 0.5:
        return none                # patterned wall or strong light: do nothing
    odd = cv2.morphologyEx(odd.astype(np.uint8), cv2.MORPH_OPEN, K3)
    n, comp, stats, _ = cv2.connectedComponentsWithStats(odd, connectivity=8)
    if n <= 1:
        return none
    flat = comp.ravel()
    dist = cv2.distanceTransform(odd, cv2.DIST_L2, 3)
    thick = np.zeros(n, np.float32)
    np.maximum.at(thick, flat, dist.ravel())
    outside = cv2.dilate((~wall).astype(np.uint8), K3) > 0
    touches = np.zeros(n, bool)
    touches[np.unique(comp[outside & (odd > 0)])] = True
    # Real objects have a crisp edge against the wall; light spill and glow do not.
    g = cv2.GaussianBlur(L / 255.0, (0, 0), 0.8)
    grad = np.hypot(cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)) / 4.0
    rim = (cv2.dilate(odd, K3) > 0) & wall & (cv2.erode(odd, K3) == 0)
    rim_id = cv2.dilate(comp.astype(np.uint16), K3)[rim]
    edge_sum = np.bincount(rim_id, weights=grad[rim], minlength=n)
    edge_cnt = np.bincount(rim_id, minlength=n)
    edge_mean = edge_sum / np.maximum(edge_cnt, 1)
    crisp = edge_mean >= 0.012
    areas = stats[:, cv2.CC_STAT_AREA].astype(np.float32)
    box = (stats[:, cv2.CC_STAT_WIDTH] * stats[:, cv2.CC_STAT_HEIGHT]).astype(np.float32)
    solid = areas / np.maximum(box, 1) >= 0.5
    coloured = np.bincount(flat, weights=((dc > 11) | dark).ravel(), minlength=n) / np.maximum(areas, 1) >= 0.7
    not_shadow = np.bincount(flat, weights=main.ravel(), minlength=n) / np.maximum(areas, 1) >= 0.5
    # Trim runs along the outline with an even width. Scraps of a sun patch do not.
    inner_rim = (odd > 0) & (cv2.dilate((wall & (odd == 0)).astype(np.uint8), K3) > 0)
    rid, rd = comp[inner_rim], dist_in[inner_rim]
    rc = np.maximum(np.bincount(rid, minlength=n), 1)
    width = np.bincount(rid, weights=rd, minlength=n) / rc
    spread = np.sqrt(np.maximum(np.bincount(rid, weights=rd * rd, minlength=n) / rc - width * width, 0))
    even = (np.bincount(rid, minlength=n) >= 3 * np.maximum(width, 2)) & (spread <= 0.6 * width + 3)
    strip = touches & not_shadow & even & (thick <= max(4.0, 0.02 * min(h, w)))
    # cover plates are small, boxy and sharply edged
    plate = ~touches & not_shadow & (areas / np.maximum(box, 1) >= 0.7) & (edge_mean >= 0.05) & (areas >= 20 * s * s) & (areas <= 0.0015 * h * w)
    picture = ~touches & solid & coloured & (areas > 0.0015 * h * w) & (areas <= 0.025 * h * w)
    drop = (strip | plate | picture) & crisp
    drop[0] = False
    out = drop[comp] & ~locked
    if out.sum() > area * 0.15:
        return none                # too much flagged to be trim; leave the outline as detected
    # A strip of trim does not stop and restart: bridge short breaks (a patch of deep
    # shadow, a noisy stretch) between cleared pieces, staying inside the strip's width.
    if out.any():
        R_ = int(max(4, round(depth * 0.6)))
        kk = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * R_ + 1, 2 * R_ + 1))
        reach = cv2.dilate(np.where(out, dist_in, 0).astype(np.float32), kk)
        bridge = (cv2.morphologyEx(out.astype(np.uint8), cv2.MORPH_CLOSE, kk) > 0) & wall & ~locked & (dist_in <= reach + 1)
        if (bridge & ~out).sum() <= max(200, 0.35 * out.sum()):
            out = out | bridge
    # one-pixel guard so the soft edge does not creep back onto the strip
    return ((cv2.dilate(out.astype(np.uint8), K3) > 0) & wall & ~locked) | out


def _line(x, t):
    """Least-squares line with two rounds of outlier trimming."""
    keep = np.ones(len(x), bool)
    m = c = 0.0
    for _ in range(3):
        if keep.sum() < 2:
            break
        m, c = np.polyfit(x[keep], t[keep], 1)
        r = np.abs(t - (m * x + c))
        cut = max(1.5, 2.5 * float(np.median(r[keep])))
        keep = r <= cut
    return float(m), float(c)


def _pieces(x, t, tol, min_len):
    """Split a boundary into runs that are each straight to within tol."""
    out, stack = [], [(0, len(x))]
    while stack:
        i, j = stack.pop()
        if j - i < min_len:
            continue
        xs, ts = x[i:j], t[i:j]
        m, c = _line(xs, ts)
        r = np.abs(ts - (m * xs + c))
        if (r <= tol).mean() >= 0.9:
            # a real curve shows up as a bow; only near-flat runs count as straight
            half = (xs[-1] - xs[0]) / 2.0
            bow = abs(np.polyfit(xs - xs.mean(), ts, 2)[0]) * half * half if j - i >= 6 else 0.0
            if bow <= 1.5:
                if abs(m) <= 1.05:
                    out.append((i, j, m, c))
                continue
        # split at the point farthest from the chord between the two ends
        e = min(5, (j - i) // 4)
        x0, t0 = xs[:e].mean(), np.median(ts[:e])
        x1, t1 = xs[-e:].mean(), np.median(ts[-e:])
        chord = t0 + (t1 - t0) * (xs - x0) / max(1e-6, x1 - x0)
        k = i + int(np.argmax(np.abs(ts - chord)))
        k = min(max(k, i + 2), j - 2)
        stack.append((i, k))
        stack.append((k, j))
    return out


def _snap_line(grad, x, m, c, tol):
    """Slide/tilt a fitted line a little to sit on the strongest edge in the photo."""
    h = grad.shape[0]
    xi = x.astype(np.intp)
    xm = x.mean()
    span = max(1.0, float(x.max() - x.min()))
    base = m * (x - xm) + (m * xm + c)
    best = (-1.0, 0.0, 0.0)
    scores = []
    for tilt in np.linspace(-tol / span, tol / span, 5):
        for off in np.arange(-tol, tol + 0.01, 0.5):
            r = np.rint(base + off + tilt * (x - xm)).astype(np.intp)
            ok = (r >= 1) & (r < h)
            if ok.sum() < len(x) * 0.9:
                continue
            sc = float((grad[r[ok] - 1, xi[ok]] + grad[r[ok], xi[ok]]).mean()) * 0.5
            scores.append(sc)
            # prefer the smallest move when scores tie
            sc_adj = sc - 1e-4 * (abs(off) + abs(tilt) * span)
            if sc_adj > best[0]:
                best = (sc_adj, off, tilt)
    if not scores or best[0] < 0.035 or best[0] < 1.5 * float(np.median(scores)):
        return m, c, False
    _, off, tilt = best
    m2 = m + tilt
    c2 = (m * xm + c) + off - m2 * xm
    return float(m2), float(c2), True


def _straighten_axis(ext, gray_grad, tol, min_len, found=None):
    """Straighten boundaries of the form 'a above b' in ext (edited in place).

    found, if given, collects (a, b, columns, line rows) for each straightened run.
    """
    h, w = ext.shape
    snap = ext.copy()
    up, dn = snap[:-1, :], snap[1:, :]
    edge = (up != dn) & (up != NOPAIR) & (dn != NOPAIR)
    if not edge.any():
        return 0, 0
    codes = up.astype(np.int32) * 16 + dn
    band = tol + 2.0
    count = snapped = 0
    for code in np.unique(codes[edge]):
        a, b = divmod(int(code), 16)
        if {a, b} <= {0, CLEAR}:
            continue
        m_ab = (edge & (codes == code)).astype(np.uint8)
        if int(m_ab.sum()) < min_len:
            continue
        n, comp = cv2.connectedComponents(m_ab, connectivity=8)
        ys, xs = np.nonzero(m_ab)
        cid = comp[ys, xs]
        order = np.lexsort((ys, xs, cid))
        ys, xs, cid = ys[order], xs[order], cid[order]
        starts = np.flatnonzero(np.r_[True, cid[1:] != cid[:-1], True])
        for s0, s1 in zip(starts[:-1], starts[1:]):
            if s1 - s0 < min_len:
                continue
            cx, cy = xs[s0:s1], ys[s0:s1]
            # one boundary row per column (median where the outline doubles back)
            ux, first = np.unique(cx, return_index=True)
            if len(ux) < min_len:
                continue
            ends = np.r_[first[1:], len(cx)]
            t = np.array([np.median(cy[i:j]) for i, j in zip(first, ends)], np.float64) + 1.0
            x = ux.astype(np.float64)
            for i, j, m, c in _pieces(x, t, tol, min_len):
                xs_seg, ts_seg = x[i:j], t[i:j]
                m, c, hit = _snap_line(gray_grad, xs_seg, m, c, tol)
                snapped += hit
                line = np.rint(m * xs_seg + c).astype(np.intp)
                orig = np.rint(ts_seg).astype(np.intp)
                ok = np.abs(line - orig) <= band
                for col, tl, to in zip(xs_seg[ok].astype(np.intp), line[ok], orig[ok]):
                    if tl == to:
                        continue
                    lo, hi = (to, tl) if tl > to else (tl, to)
                    lo, hi = max(lo, 0), min(hi, h)
                    cur = ext[lo:hi, col]
                    cur[(cur == a) | (cur == b)] = a if tl > to else b
                count += 1
                if found is not None:
                    found.append((a, b, xs_seg[ok].astype(np.intp), line[ok]))
    return count, snapped


def _baseboard_above(ext, grad, runs, min_len):
    """White trim on a white wall has no colour to give it away, but its top edge does.

    Where a wall's bottom edge is a straight line against the floor, look a
    little way up for a second line running parallel to it. If one is clearly
    there, the band in between is baseboard the detector missed: take it out of
    the wall. Returns the number of pixels cleared.
    """
    h, w = ext.shape
    reach = int(max(10, round(h * 0.07)))
    cleared = 0
    for a, b, cols, rows in runs:
        if not (1 <= a <= 6 and b in (0, CLEAR)) or len(cols) < 2.5 * min_len:
            continue
        ds = np.arange(5, reach)
        scores = np.zeros(len(ds), np.float32)
        steady = np.zeros(len(ds), np.float32)
        for i, d in enumerate(ds):
            r = rows - d
            ok = r >= 1
            if ok.sum() < len(cols) * 0.9:
                continue
            g = (grad[r[ok] - 1, cols[ok]] + grad[r[ok], cols[ok]]) * 0.5
            scores[i] = g.mean()
            steady[i] = (g >= 0.5 * max(scores[i], 1e-6)).mean()
        k = int(np.argmax(scores))
        if scores[k] < 0.06 or scores[k] < 3.0 * float(np.median(scores)) or steady[k] < 0.7:
            continue
        d = int(ds[k])
        for col, row in zip(cols, rows):
            lo, hi = max(row - d, 0), min(row, h)
            band = ext[lo:hi, col]
            hit = band == a
            cleared += int(hit.sum())
            band[hit] = CLEAR
    return cleared


def straighten(labels, clear, block, gray, tol, min_len):
    """Make nearly straight surface boundaries straight. Returns (labels, clear, stats)."""
    ext = labels.copy()
    ext[clear] = CLEAR
    ext[block] = NOPAIR
    g = cv2.GaussianBlur(gray, (0, 0), 1.0)
    gy = np.abs(cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3))
    gx = np.abs(cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3))
    runs = []
    n1, s1 = _straighten_axis(ext, gy, tol, min_len, runs)
    found_trim = _baseboard_above(ext, gy, runs, min_len)
    ext_t = np.ascontiguousarray(ext.T)
    n2, s2 = _straighten_axis(ext_t, np.ascontiguousarray(gx.T), tol, min_len)
    ext = np.ascontiguousarray(ext_t.T)
    out = ext.copy()
    new_clear = ext == CLEAR
    out[(ext == CLEAR) | (ext == NOPAIR)] = 0
    return out, new_clear & ~block, {"straightened": n1 + n2, "matched_to_photo_edge": s1 + s2, "baseboard_found_by_edge_px": found_trim}


def _guided(guide, mean_i, var_i, p, r, eps):
    k = (2 * r + 1, 2 * r + 1)
    mean_p = cv2.boxFilter(p, -1, k)
    cov = cv2.boxFilter(guide * p, -1, k) - mean_i * mean_p
    a = cov / (var_i + eps)
    b = mean_p - a * mean_i
    return cv2.boxFilter(a, -1, k) * guide + cv2.boxFilter(b, -1, k)


def snap_to_photo(labels, locked, gray, r, eps=4e-4):
    """Move boundaries a few pixels so they sit on the photo's own edges."""
    ids = [int(i) for i in np.unique(labels)]
    if len(ids) < 2:
        return labels
    guide = cv2.GaussianBlur(gray, (0, 0), 0.8)
    k = (2 * r + 1, 2 * r + 1)
    mean_i = cv2.boxFilter(guide, -1, k)
    var_i = cv2.boxFilter(guide * guide, -1, k) - mean_i * mean_i
    best = np.full(labels.shape, -1e9, np.float32)
    out = labels.copy()
    for i in ids:
        q = _guided(guide, mean_i, var_i, (labels == i).astype(np.float32), r, eps)
        win = q > best
        best[win] = q[win]
        out[win] = i
    # only pixels near an existing boundary may change, and locked pixels never do
    near = cv2.morphologyEx(labels, cv2.MORPH_GRADIENT, np.ones((2 * r + 1, 2 * r + 1), np.uint8)) > 0
    keep = ~near | locked
    out[keep] = labels[keep]
    # a surface may not jump onto a locked pixel's old position or appear from nowhere
    out[locked] = labels[locked]
    return out


def encode(labels, locked):
    """Pack the map for the browser.

    R = surface id, G = how much of the pixel is paintable (0-255),
    B = second surface sharing the pixel (high 4 bits) and the first surface's
    share of the paintable part (low 4 bits, 0.5 to 1.0).
    """
    h, w = labels.shape
    ids = [int(i) for i in np.unique(labels) if i]
    out = np.zeros((h, w, 3), np.uint8)
    if not ids:
        return out
    # running best / second-best surface per pixel (keeps memory flat)
    top = np.zeros((h, w), np.float32)
    nxt = np.zeros((h, w), np.float32)
    first = np.zeros((h, w), np.uint8)
    second = np.zeros((h, w), np.uint8)
    cover = np.zeros((h, w), np.float32)
    for i in ids:
        soft = cv2.GaussianBlur((labels == i).astype(np.float32), (0, 0), 0.7)
        cover += soft
        lead = soft > top
        runner = ~lead & (soft > nxt)
        nxt = np.where(lead, top, np.where(runner, soft, nxt))
        second = np.where(lead, first, np.where(runner, i, second)).astype(np.uint8)
        top = np.where(lead, soft, top)
        first[lead] = i
    cover = np.clip(cover, 0, 1)
    cover[locked] = 0
    has2 = nxt > 0.02
    share = np.where(has2, top / np.maximum(top + nxt, 1e-6), 1.0)
    q = np.clip(np.rint((share - 0.5) * 30), 0, 15).astype(np.uint8)
    paint = cover > 0.004
    out[:, :, 0] = np.where(paint, first, 0)
    out[:, :, 1] = np.where(paint, np.clip(np.rint(cover * 255), 1, 255), 0).astype(np.uint8)
    out[:, :, 2] = np.where(paint & has2, second * 16 + q, 0)
    return out


def refine(rgb, labels, protected):
    """Full clean-up.

    rgb: HxWx3 uint8 photo. labels: HxW uint8 surface ids. protected: HxW bool,
    the detected windows, furniture, fixtures and so on.

    The detector's outline of a protected object is rough too, so its outer few
    pixels are settled by the photo's own edge. Its inside is never painted.
    """
    s = _scale(labels.shape)
    r = max(2, int(round(5 * s)))
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255.0
    prot = protected.astype(np.uint8)
    block = cv2.dilate(prot, K3) > 0
    core = cv2.erode(prot, np.ones((4 * r + 1, 4 * r + 1), np.uint8)) > 0
    labels = labels.copy()
    labels[block] = 0
    before = labels.copy()
    gap = max(5.0, 14.0 * s)
    labels = close_seams(labels, block, gap)
    clear = clear_off_colour(labels, rgb, block)
    labels[clear] = 0
    tol = max(3.0, 6.0 * s)
    labels, clear, stats = straighten(labels, clear, block, gray, tol, min_len=max(20, int(round(32 * s))))
    labels = close_seams(labels, block | clear, gap)
    locked = core | clear
    for _ in range(2):              # two short steps reach further than one without overshooting
        labels = snap_to_photo(labels, locked, gray, r=r)
    labels[locked] = 0
    stats.update(
        kept_off_wall_px=int(clear.sum()),
        pixels_changed=int((labels != before).sum()),
    )
    return labels, encode(labels, locked), stats


def fill_removed(labels, region, walls, base):
    """After an object is taken out of the photo, label what is now visible where it stood.

    labels: current surface ids. region: where the object was (bool). walls: wall masks
    found in the new photo, one per wall. base: baseboard found in the new photo.
    Only pixels that had no label are filled; nothing that was already labeled changes.
    """
    out = labels.copy()
    todo = region & (labels == 0)
    if not todo.any():
        return out
    known = [i for i in WALLS if (labels == i).any()]
    if known:
        nearest = np.zeros(labels.shape, np.uint8)
        best = np.full(labels.shape, 1e9, np.float32)
        for i in known:
            d = cv2.distanceTransform((labels != i).astype(np.uint8), cv2.DIST_L2, 3)
            closer = d < best
            nearest[closer] = i
            best = np.where(closer, d, best)
        for wall in walls:
            take = todo & wall & ~base
            if not take.any():
                continue
            # which existing wall is this? the one it mostly sits on outside the removed area
            votes = np.bincount(labels[wall & ~region], minlength=10)[1:7]
            if votes.max() > 0:
                out[take & (out == 0)] = int(np.argmax(votes)) + 1
            else:
                out[take & (out == 0)] = nearest[take & (out == 0)]
    if (labels == TRIM).any():
        out[todo & base] = TRIM
    return out


def reclean_region(rgb, labels, protected, region):
    """Run the outline clean-up, but only let it change the area around a removed object.

    Returns (labels, packed map for the browser). Everything away from the region keeps
    the labels it had, so earlier work on the rest of the photo is not disturbed.
    """
    s = _scale(labels.shape)
    r = max(2, int(round(5 * s)))
    reach = int(round(28 * s))
    near = cv2.dilate(region.astype(np.uint8), np.ones((2 * reach + 1, 2 * reach + 1), np.uint8)) > 0
    try:
        cleaned, _, _ = refine(rgb, labels, protected)
        final = np.where(near, cleaned, labels).astype(np.uint8)
    except Exception:
        final = labels.copy()
    prot = protected.astype(np.uint8)
    core = cv2.erode(prot, np.ones((4 * r + 1, 4 * r + 1), np.uint8)) > 0
    final[core] = 0
    return final, encode(final, core)


def _smooth_fit(xs, ys, values, zone_x, zone_y):
    """Smooth surface through log-colour samples of the untouched part of a surface.

    How much shape it is allowed depends on where the samples lie around the zone that has to
    be filled in (zone_x, zone_y = its extent): a slope along an axis needs samples spread
    along it, a curve needs samples on both sides of the zone. One pass drops outliers (sun
    patches, other shadows). Returns a function (x, y) -> value that never runs far outside
    what the samples show.
    """
    xs, ys = xs.astype(np.float64), ys.astype(np.float64)
    n = len(xs)
    x_lo, x_hi, y_lo, y_hi = xs.min(), xs.max(), ys.min(), ys.max()
    cx, cy, sx, sy = xs.mean(), ys.mean(), xs.std() + 1.0, ys.std() + 1.0
    lin_x = (x_hi - x_lo) >= 0.5 * (zone_x[1] - zone_x[0])
    lin_y = (y_hi - y_lo) >= 0.5 * (zone_y[1] - zone_y[0])
    both_x = n >= 4000 and (xs < zone_x[0]).mean() >= 0.1 and (xs > zone_x[1]).mean() >= 0.1
    both_y = n >= 4000 and (ys < zone_y[0]).mean() >= 0.1 and (ys > zone_y[1]).mean() >= 0.1
    if n < 1200:
        lin_x = lin_y = False

    def design(x, y):
        # beyond the samples the surface carries on a little way, then stays level
        u = (np.clip(x, x_lo - 0.25 * (x_hi - x_lo), x_hi + 0.25 * (x_hi - x_lo)) - cx) / sx
        v = (np.clip(y, y_lo - 0.25 * (y_hi - y_lo), y_hi + 0.25 * (y_hi - y_lo)) - cy) / sy
        cols = [np.ones_like(u)]
        if lin_x: cols.append(u)
        if lin_y: cols.append(v)
        if both_x: cols.append(u * u)
        if both_y: cols.append(v * v)
        if both_x and both_y: cols.append(u * v)
        return np.stack(cols, axis=-1)

    a = design(xs, ys)
    coef = np.linalg.lstsq(a, values, rcond=None)[0]
    resid = np.abs(values - a @ coef).max(axis=1)
    for _ in range(2):
        keep = resid <= max(0.02, 2.5 * 1.4826 * float(np.median(resid)))
        if keep.all() or keep.sum() < 6 * a.shape[1]:
            break
        a, values = a[keep], values[keep]
        coef = np.linalg.lstsq(a, values, rcond=None)[0]
        resid = np.abs(values - a @ coef).max(axis=1)
    lo, hi = np.percentile(values, 1, axis=0) - 0.04, np.percentile(values, 99, axis=0) + 0.04
    return lambda x, y: np.clip(design(x.astype(np.float64), y.astype(np.float64)) @ coef, lo, hi)


def even_wall_light(rgb, labels, region):
    """Even out the light on the walls where something was taken out of the photo.

    After a removal two things are left on the wall: the shadow the object cast just outside
    the redrawn area, and a redrawn area whose tone is a little off. Both show through any
    paint colour as a patch. For each wall (and the ceiling, and trim such as the baseboard)
    this works out how the light falls across the untouched part of that surface, as a smooth
    surface, and brings the patch and its surroundings onto it. The fine grain of the wall is
    kept, up to the amount of grain the rest of that wall has; stronger marks near the
    removed object, such as the edge of its shadow, are taken out.

    Close to the object everything is evened. Further out, only what is darker than the wall
    should be there and joins up with the patch is evened (a long shadow), and nothing at all
    beyond about a fifth of the photo's width. The rest of the photo is untouched.

    rgb: photo after the removal (uint8). labels: surface ids after the removal.
    region: the redrawn area (bool). Returns the corrected photo (uint8).
    """
    h, w = labels.shape
    s = _scale(labels.shape)
    margin = max(12, int(round(90 * s)))                    # everything this close to the object is evened
    reach = int(round(2.5 * margin))                        # a long shadow is followed this far
    sigma = max(1.5, 5 * s)                                 # tone broader than this is evened
    dist = cv2.distanceTransform((~region).astype(np.uint8), cv2.DIST_L2, 3)
    if not region.any() or region.all():
        return rgb
    close = np.clip((margin - dist) / (0.45 * margin), 0, 1)    # full strength near the object, fading out at the margin
    ys0, xs0 = np.nonzero(dist <= reach)
    pad = int(3 * sigma) + 2
    y0, y1, x0, x1 = max(0, ys0.min() - pad), min(h, ys0.max() + pad + 1), max(0, xs0.min() - pad), min(w, xs0.max() + pad + 1)
    out = rgb.astype(np.float32)
    logv = np.log(out + 6.0)
    for k in WALLS + (CEILING, TRIM):
        surface = labels == k
        if np.count_nonzero(surface & (dist <= margin)) < 40:
            continue
        inner = cv2.erode(surface.astype(np.uint8), K3, iterations=1 if k == TRIM else 2) > 0
        if k == TRIM:
            ref = inner & (dist > margin) & (dist <= 4 * margin)   # trim is lit piece by piece: go by the stretch next to the patch
            limit = margin
        else:
            ref, limit = inner & (dist > margin), reach      # go by the nearest untouched wall; a shadow tail in it is dropped as an outlier
        n = np.count_nonzero(ref)
        if n < 300:
            continue                                        # too little untouched surface to go by
        ry, rx = np.nonzero(ref)
        if n > 24000:
            pick = np.random.default_rng(0).choice(n, 24000, replace=False)
            ry, rx = ry[pick], rx[pick]
        zone = surface & (dist <= limit)
        zy, zx = np.nonzero(zone)
        fit = _smooth_fit(rx, ry, logv[ry, rx].astype(np.float64), (zx.min(), zx.max()), (zy.min(), zy.max()))
        # broad tone of this surface around the patch, ignoring whatever is not this surface
        m = surface[y0:y1, x0:x1].astype(np.float32)
        den = np.maximum(cv2.GaussianBlur(m, (0, 0), sigma), 1e-3)
        low = cv2.GaussianBlur(logv[y0:y1, x0:x1] * m[:, :, None], (0, 0), sigma) / den[:, :, None]
        grain = logv[y0:y1, x0:x1] - low
        near_ref = ref[y0:y1, x0:x1]
        if np.count_nonzero(near_ref) >= 200:               # how much grain this surface normally has
            g = grain[near_ref]
            allow = float(np.clip(3.0 * 1.4826 * np.median(np.abs(g - np.median(g, axis=0))), 0.012, 0.05))
        else:
            allow = 0.03
        want = fit(zx, zy).astype(np.float32)
        strength = close[zy, zx]
        if limit > margin:
            # past the margin: only a shadow that joins up with the patch
            darker = (want - low[zy - y0, zx - x0]).mean(axis=1)
            extra = np.clip((darker - 0.015) / 0.03, 0, 1) * np.clip((reach - dist[zy, zx]) / (0.4 * margin), 0, 1)
            lit = np.zeros((h, w), np.uint8)
            lit[zy, zx] = (np.maximum(strength, extra) > 0.05).astype(np.uint8)
            _, comp = cv2.connectedComponents(lit, connectivity=8)
            joined = np.isin(comp, np.unique(comp[region & (lit > 0)]))[zy, zx] & (lit[zy, zx] > 0)
            strength = np.maximum(strength, extra * joined)
        new = want + allow * np.tanh(grain[zy - y0, zx - x0] / allow)
        change = np.clip(new - logv[zy, zx], np.log(0.65), np.log(1.60)) * strength[:, None]
        out[zy, zx] = (out[zy, zx] + 6.0) * np.exp(change) - 6.0
    return np.clip(out, 0, 255).round().astype(np.uint8)


def fill_wall_holes(labels, rgb, region, blocked):
    """Label small gaps left in a wall where an object was removed.

    The wall detection on the edited photo can leave a gap where the redrawn wall is a
    little off in tone. A gap is filled only if it lies in the redrawn area, is not blocked
    (something still there, or baseboard), is almost entirely surrounded by one wall, and
    looks like that wall: the same colour within a tenth and no busier than the wall around
    it. Floor and trim fail those tests, so they stay unpainted.
    """
    out = labels.copy()
    h, w = labels.shape
    s = _scale(labels.shape)
    gaps = region & (labels == 0) & ~blocked
    if not gaps.any():
        return out
    count, comp, stats, _ = cv2.connectedComponentsWithStats(gaps.astype(np.uint8), connectivity=8)
    logv = np.log(rgb.astype(np.float32) + 6.0)
    ring_k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * max(3, int(round(10 * s))) + 1,) * 2)
    for c in range(1, count):
        x, y, cw, ch, area = (int(v) for v in stats[c])
        if area < 12 or area > .03 * h * w:
            continue
        pad = ring_k.shape[0]
        y0, y1, x0, x1 = max(0, y - pad), min(h, y + ch + pad), max(0, x - pad), min(w, x + cw + pad)
        piece = comp[y0:y1, x0:x1] == c
        local = out[y0:y1, x0:x1]
        rim = (cv2.dilate(piece.astype(np.uint8), K3, iterations=2) > 0) & ~piece
        at_edge = x == 0 or y == 0 or x + cw == w or y + ch == h
        around = np.bincount(local[rim], minlength=10)
        k = int(np.argmax(around[1:7])) + 1
        if at_edge or around[k] < .7 * max(1, rim.sum()):
            continue                                        # not enclosed by one wall: floor, or a gap at a boundary
        ring = (cv2.dilate(piece.astype(np.uint8), ring_k) > 0) & ~piece & (local == k)
        if ring.sum() < 30:
            continue
        inside, outside = logv[y0:y1, x0:x1][piece], logv[y0:y1, x0:x1][ring]
        if np.abs(np.median(inside, axis=0) - np.median(outside, axis=0)).max() > 0.10:
            continue                                        # a different colour: something is there
        busy_in = np.median(np.abs(inside - np.median(inside, axis=0)), axis=0).max()
        busy_out = np.median(np.abs(outside - np.median(outside, axis=0)), axis=0).max()
        if busy_in > max(0.03, 2.5 * busy_out):
            continue                                        # busier than plain wall
        local[piece] = k
    return out
