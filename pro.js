// A business account's own price (V54). Loaded after the page's own script and account.js.
//
// A homeowner sees an estimate: a range, at typical published rates, to be confirmed by a pro. A pro is the one who
// confirms, so a business account ("My business") sees a price instead: one number, worked out from that pro's own
// rates and the room's sizes, with every line open to change. Nothing here touches the homeowner's estimate or the
// engine: the page's own sums (priced, estimate, floorRate) are asked what is in the room and how big it is, and the
// pro's rates are applied to that here.
//
//   - My rates: what the pro charges, kept with the account (POST /api/account/me, rates). A rate never set is the
//     standard number, taken from the page's own tables, so both prices start in the same place.
//   - The questions before the price are the homeowner's, in a pro's words; the answers mean the same.
//   - The price: a line for each thing, an amount for each. A line's amount can be typed over, a line added (a repair
//     at the pro's rate, or anything in their own words), the total typed over, and the room's sizes corrected.
//     What was changed by hand is kept with the room, in S.pro, as its answers are in S.ans.
'use strict';
(function () {
  const $ = (id) => document.getElementById(id);
  if (typeof proHook === 'undefined' || !$('ratesPop')) return;      // a page from before V54: nothing to do
  const mid = (r) => (r[0] + r[1]) / 2, HTML = document.documentElement;

  // ---------------------------------------------------------------- the rates
  const STANDARD = {
    wall: RATE_DEFAULTS.wall, ceil: RATE_DEFAULTS.ceil, baseboard: RATE_DEFAULTS.baseboard, casing: RATE_DEFAULTS.casing, door: RATE_DEFAULTS.door,
    primer: 0.55, setup: 130, gallon: 55,                                      // what the standard estimate uses for these
    patchSmall: RATE_DEFAULTS.patchSmall, patchMedium: RATE_DEFAULTS.patchMedium, patchLarge: RATE_DEFAULTS.patchLarge, crack: RATE_DEFAULTS.crack, stain: RATE_DEFAULTS.stain, peel: RATE_DEFAULTS.peel,
    wood: mid(FLOOR_RATES.wood), vinyl: mid(FLOOR_RATES.vinyl), tile: mid(FLOOR_RATES.tile), carpet: mid(FLOOR_RATES.carpet),      // the middle of the published range
    oldCarpet: mid(OLD_FLOOR.carpet), oldWood: mid(OLD_FLOOR.wood), oldTile: mid(OLD_FLOOR.tile),
    stairCarpet: mid(STAIR_RATES.carpet), stairVinyl: mid(STAIR_RATES.vinyl), stairWood: mid(STAIR_RATES.wood),
    furniture: mid(FURNITURE_FEE), minimum: RATE_DEFAULTS.minimum,
  };
  const GROUPS = [
    ['Painting', [['wall', 'Walls', 'per sq ft'], ['ceil', 'Ceilings', 'per sq ft'], ['baseboard', 'Baseboards', 'per foot'], ['casing', 'Window and door casings', 'each'], ['door', 'Doors', 'each'],
                  ['primer', 'Primer coat', 'per sq ft'], ['setup', 'Setup and prep', 'per room'], ['gallon', 'Paint, when you supply it', 'per gallon']]],
    ['Repairs', [['patchSmall', 'Small patch', 'each'], ['patchMedium', 'Medium patch', 'each'], ['patchLarge', 'Large patch', 'each'], ['crack', 'Crack', 'each'], ['stain', 'Stain to seal', 'each'], ['peel', 'Peeling paint', 'each']]],
    ['New floors, installed', [['wood', 'Hardwood', 'per sq ft'], ['vinyl', 'Vinyl', 'per sq ft'], ['tile', 'Tile', 'per sq ft'], ['carpet', 'Carpet', 'per sq ft']]],
    ['Taking out an old floor', [['oldCarpet', 'Carpet', 'per sq ft'], ['oldWood', 'Wood, laminate or vinyl', 'per sq ft'], ['oldTile', 'Tile', 'per sq ft']]],
    ['Stairs', [['stairCarpet', 'Carpet', 'per step'], ['stairVinyl', 'Vinyl', 'per step'], ['stairWood', 'Hardwood', 'per step']]],
    ['The job', [['furniture', 'Moving the furniture', 'per room'], ['minimum', 'Smallest job you take', 'per job']]],
  ];
  const REPAIRS = GROUPS[1][1];
  const on = () => typeof Acct === 'object' && !!Acct.user && Acct.user.kind === 'pro';
  function rates() {
    const r = Object.assign({}, STANDARD), own = on() ? Acct.user.rates : null;
    if (own && typeof own === 'object') for (const k of Object.keys(STANDARD)) if (Number.isFinite(own[k]) && own[k] >= 0) r[k] = own[k];
    return r;
  }
  const cents = (n) => Math.round(n * 100) / 100;
  const rate = (n) => '$' + cents(n).toLocaleString('en-US', Number.isInteger(cents(n)) ? {} : { minimumFractionDigits: 2, maximumFractionDigits: 2 });      // $1.20, $65, $117.50
  const each = (n, one, many) => n + ' ' + (n === 1 ? one : many);
  // What was typed as an amount of dollars: "1,245", "$1245.50". Not a number, or out of range: null.
  function typed(text, most) {
    const s = String(text).replace(/[$,\s]/g, '');
    if (!/^\d+(\.\d*)?$|^\.\d+$/.test(s)) return null;
    const n = Number(s);
    return Number.isFinite(n) && n >= 0 && n <= (most || 1000000) ? n : null;
  }

  // ---------------------------------------------------------------- pop-ups: one at a time, the page still behind them
  const POPS = ['ratesPop', 'linePop', 'sizePop'];
  function show(id) { for (const p of POPS) $(p).hidden = p !== id; HTML.classList.add('popping'); }
  function hide() { let was = false; for (const p of POPS) { was = was || !$(p).hidden; $(p).hidden = true; } if (was) HTML.classList.remove('popping'); return was; }
  for (const p of POPS) {
    $(p).addEventListener('pointerdown', (e) => { if (e.target === $(p)) hide(); });      // a tap on the dimmed page puts it away
    $(p.replace('Pop', 'Close')).onclick = hide;
  }
  const say = (id, text) => { $(id).textContent = text || ''; $(id).hidden = !text; };

  // ---------------------------------------------------------------- what was changed by hand in this room's price
  // S.pro: { set: { line: amount }, added: [{ id, label, amount, kind, n, each }], total: amount or null, size: { L, W, H, D, V } or null }
  const SIZE = { L: [3, 100], W: [3, 100], H: [6, 30], D: [0, 20], V: [0, 30] };
  function clean(v) {      // as it came back with a kept room: only what this script would have written
    if (!v || typeof v !== 'object') return null;
    const out = { set: {}, added: [], total: Number.isFinite(v.total) && v.total >= 0 ? v.total : null, size: null };
    if (v.set && typeof v.set === 'object') for (const k of Object.keys(v.set).slice(0, 40)) if (/^[a-z]{1,20}$/.test(k) && Number.isFinite(v.set[k]) && v.set[k] >= 0) out.set[k] = v.set[k];
    for (const x of Array.isArray(v.added) ? v.added.slice(0, 40) : []) {
      if (!x || typeof x.label !== 'string' || !Number.isFinite(x.amount) || x.amount < 0) continue;
      out.added.push({ id: Number.isFinite(x.id) ? x.id : out.added.length + 1, label: x.label.slice(0, 60), amount: x.amount, kind: typeof x.kind === 'string' ? x.kind.slice(0, 20) : '', n: Number.isFinite(x.n) ? x.n : 1, each: Number.isFinite(x.each) ? x.each : x.amount });
    }
    if (v.size && typeof v.size === 'object') { const z = {}; for (const k of Object.keys(SIZE)) if (Number.isFinite(v.size[k]) && v.size[k] >= SIZE[k][0] && v.size[k] <= SIZE[k][1]) z[k] = v.size[k]; if (Object.keys(z).length) out.size = z; }
    return Object.keys(out.set).length || out.added.length || out.total !== null || out.size ? out : null;
  }
  const mine = () => S.pro || (S.pro = { set: {}, added: [], total: null, size: null });      // made when something is first changed, not before
  function changed() { S.pro = clean(S.pro); renderPrice(); }

  // ---------------------------------------------------------------- the price
  // The room's sizes: read from the photo by the page, or the pro's own.
  function sized(p) {
    const z = Object.assign({}, p.d), own = S.pro && S.pro.size;
    if (own) for (const k of Object.keys(SIZE)) if (Number.isFinite(own[k])) z[k] = own[k];
    return z;
  }
  // What the rates come to for this room: a line for each thing. How much of each there is comes from the page's own
  // sums (estimate gives the wall and ceiling areas, the run of baseboard and the gallons), the same as the homeowner's.
  function worked(p) {
    const r = rates(), z = sized(p), A = S.ans, out = [], line = (key, label, sub, amount) => out.push({ key, label, sub, amount: Math.round(amount) });
    if (p.paint) {
      const s = p.paint.scope, e = estimate(z, s, RATE_DEFAULTS, 55), a = Math.round(e.A), c = Math.round(e.C), t = Math.round(e.T), openings = z.D + z.V;
      if (s.walls) line('walls', 'Walls', a + ' sq ft × ' + rate(r.wall), a * r.wall);
      if (s.ceiling) line('ceiling', 'Ceiling', c + ' sq ft × ' + rate(r.ceil), c * r.ceil);
      if (s.trim) line('baseboards', 'Baseboards', t + ' ft × ' + rate(r.baseboard), t * r.baseboard);
      if (s.trim && openings) line('casings', 'Window and door casings', openings + ' × ' + rate(r.casing), openings * r.casing);
      if (s.doors && z.D) line('doors', 'Doors', z.D + ' × ' + rate(r.door), z.D * r.door);
      if (s.primer && s.walls) line('primer', 'Primer coat over the dark walls', a + ' sq ft × ' + rate(r.primer), a * r.primer);
      line('setup', 'Setup and prep', '', r.setup);
      const gallons = e.price.wg + e.price.cg + e.price.tg + e.price.pg;
      if (!s.supply && gallons) line('paint', 'Paint', each(gallons, 'gallon', 'gallons') + ' × ' + rate(r.gallon), gallons * r.gallon);
      if (s.move) line('furniture', 'Moving the furniture', '', r.furniture);
    }
    if (p.floor) {
      const mat = FLOORS[p.spec.floor].mat, area = Math.round(z.L * z.W);
      const per = cents(r[mat] * mid(floorRate(p.spec.floor, p.spec.floorOpt)) / mid(FLOOR_RATES[mat]));      // the pro's rate for the material, raised as the standard one is for wide planks, herringbone, large or diagonal tile
      line('floor', 'New floor', p.floor.label + ', ' + area + ' sq ft × ' + rate(per), area * per);
      if (OLD_FLOOR[A.old]) { const o = r[{ carpet: 'oldCarpet', wood: 'oldWood', tile: 'oldTile' }[A.old]]; line('old', 'Taking out the old ' + OLD_WORDS[A.old], area + ' sq ft × ' + rate(o), area * o); }
      if (+A.stairs) {
        const steps = STEPS_A_FLIGHT * +A.stairs, per = { carpet: r.stairCarpet, vinyl: r.stairVinyl, wood: r.stairWood }[mat];
        line('stairs', 'Stairs', per === undefined ? steps + ' steps in tile. Tap to set your price.' : steps + ' steps × ' + rate(per), per === undefined ? 0 : steps * per);
      }
      if (A.move === 'pro' && !p.paint) line('furniture', 'Moving the furniture', '', r.furniture);
    }
    return out;
  }
  // What stands on the price screen: those lines, with any amount typed over, then the lines that were added.
  function lines(p) {
    if (!p.paint && !p.floor) return [];
    const e = S.pro || {}, set = e.set || {};
    const out = worked(p).map((l) => Number.isFinite(set[l.key]) && set[l.key] !== l.amount ? Object.assign(l, { was: l.amount, amount: set[l.key], own: true }) : l);
    for (const x of Array.isArray(e.added) ? e.added : []) out.push({ key: 'add:' + x.id, label: x.label, sub: x.kind && x.n > 1 ? x.n + ' × ' + rate(x.each) : '', amount: x.amount, added: x });
    return out;
  }
  // The smallest job is a matter for the whole job: a room that is one of several in a project is not raised to it by
  // itself (the project's total is, by account.js).
  const alone = () => !(typeof Acct === 'object' && Acct.kept() && ((Acct.projects.find((q) => q.id === Acct.saved.id) || {}).rooms || []).length > 1);
  function summed(p) {
    const ls = lines(p), sum = ls.reduce((n, l) => n + l.amount, 0), e = S.pro, own = !!e && Number.isFinite(e.total) && ls.length > 0;
    const least = rates().minimum, short = !own && ls.length && alone() && sum < least ? Math.round(least - sum) : 0;
    return { lines: ls, sum, short, total: own ? e.total : sum + short, own };
  }

  // ---- the price screen of a business account. Answers true when it drew it, so the page leaves its own out.
  function price(p) {
    const pro = on(), sample = !!S.sample;
    $('proTools').hidden = !pro; $('proNext').hidden = !pro || sample; $('proBtn').hidden = pro && !sample; $('proNote').hidden = pro;
    if (!pro) return false;
    const host = $('priceLines'), x = summed(p), any = x.lines.length > 0; host.replaceChildren();
    const row = (label, sub, amount, tag, tap, total) => {
      const b = document.createElement(tap ? 'button' : 'div'), a = document.createElement('div'), m = document.createElement('b');
      b.className = 'priceline' + (tap ? ' own' : '') + (total ? ' total' : ''); a.textContent = label;
      if (tag) { const t = document.createElement('span'); t.className = 'byhand'; t.textContent = tag; a.append(t); }
      if (sub) { const s = document.createElement('small'); s.textContent = sub; a.append(s); }
      m.textContent = money(amount); b.append(a, m);
      if (tap) { b.type = 'button'; b.onclick = tap; b.setAttribute('aria-label', label + ': ' + money(amount) + '. Change it.'); }
      host.append(b); return b;
    };
    for (const l of x.lines) row(l.label, l.sub, l.amount, l.own ? 'Your price' : '', () => openLine(l)).dataset.line = l.key;
    if (x.short) row('Up to the smallest job you take', money(rates().minimum) + ' in your rates', x.short).dataset.line = 'least';
    if (any) row('Your price', x.own ? 'Typed by you. The lines add up to ' + money(x.sum) + '.' : 'Tap to type your own', x.total, '', () => openTotal(x), true).dataset.line = 'total';
    const z = sized(p), size = z.L + ' × ' + z.W + ' ft, ' + z.H + ' ft ceiling, ' + each(z.D, 'door', 'doors') + ', ' + each(z.V, 'window', 'windows');
    $('priceNote').textContent = !any ? 'Pick a color or a floor to see your price.'
      : (S.pro && S.pro.size ? 'Your sizes: ' + size + '. '
        : S.scan === 'running' ? 'Sizing the room from the photo. Until then this uses a mid-size room: ' + size + '. '
        : p.sized ? 'Sized from the photo: ' + size + '. An AI guess, so check it on site. '
        : 'A mid-size room: ' + size + '. Check it on site. ') + 'Worked out from your rates.';
    $('proSize').hidden = !any; $('proAdd').hidden = !any;
    if (sample) { $('proBtn').disabled = false; $('proBtn').textContent = 'Now try it on your room'; }
    return true;
  }

  // ---- a line: what it comes to, typed over; or a line of the pro's own
  let at = null;      // what the pop-up is open on: { line }, { added }, { add: true } or { total }
  function openLine(l) {
    at = l.added ? { added: l.added } : { line: l };
    $('lineTitle').textContent = l.added ? 'Your line' : l.label;
    say('lineWhy', l.added ? '' : (l.sub ? l.sub + ' = ' : '') + money(l.own ? l.was : l.amount) + ' from your rates.');
    $('lineQuick').hidden = true; $('lineNameField').hidden = !l.added; $('lineName').value = l.added ? l.added.label : '';
    $('lineAmountLabel').textContent = l.added ? 'Your price for it' : 'Your price for this line'; $('lineAmount').value = String(l.amount);
    $('lineSave').textContent = 'Save'; $('lineReset').hidden = !(l.added || l.own); $('lineReset').textContent = l.added ? 'Take this line off' : 'Use ' + money(l.was) + ' from my rates';
    say('lineMsg', ''); show('linePop'); $('lineAmount').focus({ preventScroll: true }); $('lineAmount').select();
  }
  function openTotal(x) {
    at = { total: x };
    $('lineTitle').textContent = 'Your price';
    say('lineWhy', 'The lines add up to ' + money(x.sum) + '.' + (x.short ? ' The smallest job you take is ' + money(x.sum + x.short) + '.' : '') + ' Type the price you want to give.');
    $('lineQuick').hidden = true; $('lineNameField').hidden = true; $('lineAmountLabel').textContent = 'Your price for the job'; $('lineAmount').value = String(x.total);
    $('lineSave').textContent = 'Save'; $('lineReset').hidden = !x.own; $('lineReset').textContent = 'Use what the lines add up to';
    say('lineMsg', ''); show('linePop'); $('lineAmount').focus({ preventScroll: true }); $('lineAmount').select();
  }
  function openAdd() {
    at = { add: true };
    $('lineTitle').textContent = 'Add a line';
    say('lineWhy', 'A repair at your rate, one tap each, or anything else in your own words.');
    $('lineNameField').hidden = false; $('lineName').value = ''; $('lineAmountLabel').textContent = 'Your price for it'; $('lineAmount').value = '';
    $('lineSave').textContent = 'Add this line'; $('lineReset').hidden = false; $('lineReset').textContent = 'Done';
    quick(); say('lineMsg', ''); show('linePop'); $('lineBox').focus({ preventScroll: true });
  }
  function quick() {      // the repairs, each at the pro's rate; the number on a chip is how many are on the price
    const host = $('lineQuick'), r = rates(), added = (S.pro && S.pro.added) || []; host.replaceChildren(); host.hidden = false;
    for (const [key, name] of REPAIRS) {
      const b = document.createElement('button'), have = added.find((x) => x.kind === key); b.type = 'button'; b.className = 'chip' + (have ? ' main' : ''); b.dataset.kind = key;
      b.textContent = name + ' ' + rate(r[key]) + (have ? ' · ' + have.n : '');
      b.onclick = () => {
        const e = mine(), x = e.added.find((y) => y.kind === key);
        if (x) { x.n += 1; x.each = r[key]; x.amount = Math.round(x.n * r[key]); x.label = name; }
        else e.added.push({ id: e.added.reduce((n, y) => Math.max(n, y.id), 0) + 1, label: name, amount: Math.round(r[key]), kind: key, n: 1, each: r[key] });
        changed(); quick();
      };
      host.append(b);
    }
  }
  $('lineForm').onsubmit = (ev) => {
    ev.preventDefault();
    const n = typed($('lineAmount').value), name = $('lineName').value.replace(/\s+/g, ' ').trim();
    if (at.add || at.added) { if (!name) return say('lineMsg', 'Say what the line is for.'); }
    if (n === null) return say('lineMsg', 'Type the price in dollars, like 250.');
    const e = mine(), amount = Math.round(n);
    if (at.line) { if (amount === (at.line.own ? at.line.was : at.line.amount)) delete e.set[at.line.key]; else e.set[at.line.key] = amount; }
    else if (at.added) { const x = e.added.find((y) => y.id === at.added.id); if (x) { x.label = name.slice(0, 60); x.amount = amount; x.kind = ''; x.n = 1; x.each = amount; } }      // typed over, it is the pro's own line from here on
    else if (at.add) e.added.push({ id: e.added.reduce((m, y) => Math.max(m, y.id), 0) + 1, label: name.slice(0, 60), amount, kind: '', n: 1, each: amount });
    else if (at.total) e.total = amount === at.total.sum + at.total.short ? null : amount;
    hide(); changed();
  };
  $('lineReset').onclick = () => {
    if (at.line) { if (S.pro) delete S.pro.set[at.line.key]; }
    else if (at.added) { if (S.pro) S.pro.added = S.pro.added.filter((y) => y.id !== at.added.id); }
    else if (at.total) { if (S.pro) S.pro.total = null; }
    hide(); changed();      // (for a line being added, this is Done: what was tapped is on the price already)
  };
  $('proAdd').onclick = openAdd;

  // ---- the room's sizes, to check on site
  const FIELD = { L: 'sizeL', W: 'sizeW', H: 'sizeH', D: 'sizeD', V: 'sizeV' }, SIZE_WORD = { L: 'The length', W: 'The width', H: 'The ceiling height', D: 'The number of doors', V: 'The number of windows' };
  $('proSize').onclick = () => {
    const p = priced(), z = sized(p), own = !!(S.pro && S.pro.size);
    for (const k of Object.keys(FIELD)) $(FIELD[k]).value = String(z[k]);
    say('sizeWhy', own ? 'These are your sizes. The price follows them.' : p.sized ? 'Read from the photo by AI. Correct anything that is off, and the price follows.' : 'A mid-size room, until the photo is sized. Type the real sizes, and the price follows.');
    $('sizeReset').hidden = !own; say('sizeMsg', ''); show('sizePop'); $('sizeBox').focus({ preventScroll: true });
  };
  $('sizeForm').onsubmit = (ev) => {
    ev.preventDefault();
    const z = {};
    for (const k of Object.keys(FIELD)) {
      const n = typed($(FIELD[k]).value, 1000), whole = k === 'D' || k === 'V';
      if (n === null || n < SIZE[k][0] || n > SIZE[k][1] || (whole && !Number.isInteger(n))) return say('sizeMsg', SIZE_WORD[k] + ' is ' + (whole ? 'a whole number' : 'a number of feet') + ' from ' + SIZE[k][0] + ' to ' + SIZE[k][1] + '.');
      z[k] = whole ? n : Math.round(n * 2) / 2;      // to the half foot, as the photo's sizes are
    }
    const d = priced().d, same = Object.keys(FIELD).every((k) => z[k] === d[k]);
    mine().size = same ? null : z; hide(); changed();
  };
  $('sizeReset').onclick = () => { if (S.pro) S.pro.size = null; hide(); changed(); };

  // ---------------------------------------------------------------- My rates
  function openRates() {
    if (typeof Acct === 'object') Acct.close();
    fill(rates()); say('ratesMsg', ''); show('ratesPop'); $('ratesBox').scrollTop = 0; $('ratesBox').focus({ preventScroll: true });
  }
  function fill(r) {
    const host = $('ratesList'); host.replaceChildren();
    for (const [title, rows] of GROUPS) {
      const h = document.createElement('h4'); h.textContent = title; host.append(h);
      for (const [key, name, unit] of rows) {
        const row = document.createElement('label'), a = document.createElement('span'), box = document.createElement('span'), input = document.createElement('input'), u = document.createElement('small');
        row.className = 'rate'; a.textContent = name; box.className = 'dollar'; u.textContent = unit;
        input.id = 'rate-' + key; input.inputMode = 'decimal'; input.autocomplete = 'off'; input.maxLength = 9; input.value = rate(r[key]).slice(1); input.classList.toggle('changed', cents(r[key]) !== cents(STANDARD[key]));
        input.oninput = () => { const n = typed(input.value, 100000); input.classList.toggle('changed', n !== null && cents(n) !== cents(STANDARD[key])); };
        input.setAttribute('aria-label', title + ': ' + name + ', dollars ' + unit);
        box.append(input); row.append(a, box, u); host.append(row);
      }
    }
  }
  $('ratesReset').onclick = () => { fill(STANDARD); say('ratesMsg', ''); };      // into the boxes; kept when Save is tapped
  $('ratesForm').onsubmit = async (ev) => {
    ev.preventDefault();
    const out = {};
    for (const [title, rows] of GROUPS) for (const [key, name] of rows) {
      const n = typed($('rate-' + key).value, 100000);
      if (n === null) { $('rate-' + key).focus(); return say('ratesMsg', title + ', ' + name.toLowerCase() + ': type a number of dollars, like ' + cents(STANDARD[key]) + '.'); }
      out[key] = cents(n);
    }
    const same = Object.keys(STANDARD).every((k) => out[k] === cents(STANDARD[k])), go = $('ratesSave');
    go.disabled = true; say('ratesMsg', '');
    try { await Acct.update({ rates: same ? null : out }); hide(); flash(same ? 'Your rates are the standard numbers.' : 'Your rates are saved.'); }
    catch (e) { say('ratesMsg', (e && e.message) || 'Your rates could not be saved. Try again.'); }
    go.disabled = false;
  };
  $('proRates').onclick = openRates;

  // ---------------------------------------------------------------- the account: for a home or for a business
  function account() {
    const u = typeof Acct === 'object' ? Acct.user : null, box = $('acctPro'); box.hidden = !u;
    if (u) {
      const pro = u.kind === 'pro', chips = $('acctProChips'), chip = (text, main, tap) => { const b = document.createElement('button'); b.type = 'button'; b.className = 'chip' + (main ? ' main' : ''); b.textContent = text; b.onclick = tap; chips.append(b); return b; };
      $('acctProNote').textContent = pro ? 'A business account. A room’s price comes from your own rates.' : 'A home account. Do you price jobs for customers? A business account gives you your own rates and your own price.';
      chips.replaceChildren();
      const turn = async (kind, b) => { b.disabled = true; try { await Acct.update({ kind }); flash(kind === 'pro' ? 'This is a business account now.' : 'This is a home account now.'); } catch (e) { b.disabled = false; } };
      if (pro) { chip('My rates', true, openRates).id = 'acctRates'; const b = chip('Make it a home account', false, () => turn('home', b)); b.id = 'acctHome'; }
      else { const b = chip('Make it a business account', false, () => turn('pro', b)); b.id = 'acctBusiness'; }
    }
    if (!on()) hide();
    if (S.pic && S.step === 'ask') renderAsk();      // the questions and the price on screen are the ones for this kind of account
    if (S.pic && S.step !== 'design') renderPrice();
  }

  // ---------------------------------------------------------------- the questions, in a pro's words. The answers mean what the homeowner's mean.
  const ASK = {
    supply: { ask: 'Is the paint in your price?', help: '', opts: [['pro', 'Yes, I supply it', 'Added by the gallon, at your rate'], ['me', 'No, the customer buys it', 'Your price is for the work']] },
    old: { ask: 'Is there an old floor to take out?', help: 'Pulling it up and hauling it away, at your rate.', opts: [['none', 'No', 'Nothing to pull up first'], ['carpet', 'Yes, carpet', ''], ['wood', 'Yes, wood, laminate or vinyl', ''], ['tile', 'Yes, tile', '']] },
    stairs: { ask: 'Any stairs getting the new floor too?', help: '', opts: [['0', 'No stairs', ''], ['1', 'One flight', 'About 13 steps'], ['2', 'Two flights', 'About 26 steps']] },
    move: { ask: 'Who moves the furniture?', help: 'Beds, dressers, anything in the way of the work.', opts: [['me', 'The customer', 'The room is clear when you arrive'], ['pro', 'My crew', 'Added at your rate']] },
  };

  proHook = {
    on, price, account, clean, rates, standard: () => Object.assign({}, STANDARD),
    ask: (key) => ASK[key] || null,
    total: (p) => summed(p).total,                 // what this room comes to (for a room that is not open, account.js puts its kept state in place first)
    least: () => rates().minimum,
    close: hide,                                   // Escape
  };
  account();
})();
