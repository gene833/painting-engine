// The estimate, shared by the customer page (index.html) and the visualizer lab (lab.html),
// so both always price a room the same way. Loaded before each page's own script.
'use strict';
const RATE_DEFAULTS = { wall: 1.2, ceil: 1, baseboard: 1.75, door: 65, casing: 40, wage: 250, burden: 25, overhead: 12, margin: 20, minimum: 750, patchSmall: 20, patchMedium: 45, patchLarge: 120, crack: 35, stain: 40, peel: 60 };
const money = (n) => Math.round(n).toLocaleString('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 });

function estimate(d, s, r, grade, fix) {
  fix = fix || { amount: 0, hours: 0 };
  const { L, W, H, D, V } = d;
  const P = 2 * (L + W) + d.extra, A = Math.max(0, P * H - D * 20 - V * 13.5), C = Math.max(0, L * W - d.notchWidth * d.notchDepth), T = Math.max(0, P - D * 3);
  const active = s.walls || s.ceiling || s.trim || s.doors;
  function compute(f) {
    const a = Math.max(0, P * H * f * f - D * 20 - V * 13.5), c = C * f * f, t = Math.max(0, P * f - D * 3);
    const rows = [['Walls', s.walls ? a * r.wall : 0], ['Ceiling', s.ceiling ? c * r.ceil : 0], ['Baseboards', s.trim ? t * r.baseboard : 0], ['Casings', s.trim ? (D + V) * r.casing : 0], ['Door faces', s.doors ? D * r.door : 0], ['Furniture', s.move && active ? 95 : 0], ['Preparation and setup', active ? 130 : 0], ['Primer', s.primer && s.walls ? a * 0.55 : 0]];
    if (fix.amount) rows.push(['Wall repairs', active ? fix.amount : 0]);
    let hours = (s.walls ? a * 2 / 180 : 0) + (s.ceiling ? c * 2 / 150 : 0) + (s.trim ? t * 2 / 50 + (D + V) * 0.55 : 0) + (s.doors ? D * 0.8 : 0) + (s.move && active ? 1.25 : 0) + (active ? 1.9 : 0) + (s.primer && s.walls ? a / 180 : 0);
    if (H > 9) hours *= H > 12 ? 1.4 : H > 10 ? 1.25 : 1.12;
    if (active) hours += fix.hours;
    const wg = s.walls ? Math.ceil(a * 2 * 1.1 / 350) : 0, cg = s.ceiling ? Math.ceil(c * 2 * 1.1 / 350) : 0, tg = s.trim || s.doors && D > 0 ? 1 : 0, pg = s.primer && s.walls ? Math.ceil(a * 1.1 / 350) : 0;
    const coatings = wg * grade + cg * 42 + tg * 70 + pg * 35, materials = (s.supply ? 0 : coatings) + (active ? 32 + 0.025 * (a + c) : 0);
    const service = rows.reduce((x, y) => x + y[1], 0), cost = hours * (r.wage / 8 * (1 + r.burden / 100) + r.overhead) + materials;
    const total = active ? Math.ceil(Math.max(r.minimum, service + materials, cost / (1 - r.margin / 100)) / 5) * 5 : 0;
    return { rows, hours, wg, cg, tg, pg, materials, service, cost, total };
  }
  const price = compute(1), e = d.spread || (d.verified ? 0.03 : 0.15);
  return { P, A, C, T, price, range: [compute(1 - e).total, compute(1 + e).total] };
}

function loadRates() {
  try { const saved = JSON.parse(localStorage.getItem('paintStudioRates') || 'null'); if (saved && typeof saved === 'object') { const r = {}; for (const k of Object.keys(RATE_DEFAULTS)) r[k] = Number.isFinite(saved[k]) && saved[k] >= 0 ? saved[k] : RATE_DEFAULTS[k]; return r; } } catch (e) { /* storage unavailable */ }
  return Object.assign({}, RATE_DEFAULTS);
}
