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
//   - A proposal (V55): from the price screen, a link the business sends its own customer, with each room's before
//     and after, the scope of work and the price (proposal.html). The scope is written here from the look and the
//     answers and can be reworded; a line goes out with how much of the thing there is, never the rate.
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
  const CAN = !!$('propPop');      // (a page from before V55 that a browser still holds has no proposal step: it is left as it was)
  const POPS = ['ratesPop', 'linePop', 'sizePop', 'bizPop', 'propPop'].filter((p) => $(p));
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
    const r = rates(), z = sized(p), A = S.ans, out = [], line = (key, label, sub, amount, qty) => out.push({ key, label, sub, amount: Math.round(amount), qty: qty || '' });      // qty: how much of it, without the rate, for a proposal
    if (p.paint) {
      const s = p.paint.scope, e = estimate(z, s, RATE_DEFAULTS, 55), a = Math.round(e.A), c = Math.round(e.C), t = Math.round(e.T), openings = z.D + z.V;
      if (s.walls) line('walls', 'Walls', a + ' sq ft × ' + rate(r.wall), a * r.wall, a + ' sq ft');
      if (s.ceiling) line('ceiling', 'Ceiling', c + ' sq ft × ' + rate(r.ceil), c * r.ceil, c + ' sq ft');
      if (s.trim) line('baseboards', 'Baseboards', t + ' ft × ' + rate(r.baseboard), t * r.baseboard, t + ' ft');
      if (s.trim && openings) line('casings', 'Window and door casings', openings + ' × ' + rate(r.casing), openings * r.casing, String(openings));
      if (s.doors && z.D) line('doors', 'Doors', z.D + ' × ' + rate(r.door), z.D * r.door, String(z.D));
      if (s.primer && s.walls) line('primer', 'Primer coat over the dark walls', a + ' sq ft × ' + rate(r.primer), a * r.primer, a + ' sq ft');
      line('setup', 'Setup and prep', '', r.setup);
      const gallons = e.price.wg + e.price.cg + e.price.tg + e.price.pg;
      if (!s.supply && gallons) line('paint', 'Paint', each(gallons, 'gallon', 'gallons') + ' × ' + rate(r.gallon), gallons * r.gallon, each(gallons, 'gallon', 'gallons'));
      if (s.move) line('furniture', 'Moving the furniture', '', r.furniture);
    }
    if (p.floor) {
      const mat = FLOORS[p.spec.floor].mat, area = Math.round(z.L * z.W);
      const per = cents(r[mat] * mid(floorRate(p.spec.floor, p.spec.floorOpt)) / mid(FLOOR_RATES[mat]));      // the pro's rate for the material, raised as the standard one is for wide planks, herringbone, large or diagonal tile
      line('floor', 'New floor', p.floor.label + ', ' + area + ' sq ft × ' + rate(per), area * per, p.floor.label + ', ' + area + ' sq ft');
      if (OLD_FLOOR[A.old]) { const o = r[{ carpet: 'oldCarpet', wood: 'oldWood', tile: 'oldTile' }[A.old]]; line('old', 'Taking out the old ' + OLD_WORDS[A.old], area + ' sq ft × ' + rate(o), area * o, area + ' sq ft'); }
      if (+A.stairs) {
        const steps = STEPS_A_FLIGHT * +A.stairs, per = { carpet: r.stairCarpet, vinyl: r.stairVinyl, wood: r.stairWood }[mat];
        line('stairs', 'Stairs', per === undefined ? steps + ' steps in tile. Tap to set your price.' : steps + ' steps × ' + rate(per), per === undefined ? 0 : steps * per, steps + ' steps');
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
    for (const x of Array.isArray(e.added) ? e.added : []) out.push({ key: 'add:' + x.id, label: x.label, sub: x.kind && x.n > 1 ? x.n + ' × ' + rate(x.each) : '', amount: x.amount, added: x, qty: x.kind && x.n > 1 ? String(x.n) : '' });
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
    $('proTools').hidden = !pro; $('proBtn').hidden = pro && !sample; $('proNote').hidden = pro;
    if (CAN) $('proSend').hidden = $('proSendNote').hidden = !pro || sample; else if ($('proNext')) $('proNext').hidden = !pro || sample;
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
    $('proSize').hidden = !any; $('proAdd').hidden = !any; if (CAN) $('proSend').disabled = !any;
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

  // ---------------------------------------------------------------- a proposal to the pro's own customer (V55)
  // What will be done in this room, in short lines, from what was picked and answered. The pro can reword it before it goes.
  function scope(p) {
    const out = [], A = S.ans;
    if (p.paint) {
      const s = p.paint.scope;
      const by = new Map(), all = S.pic && Array.isArray(S.pic.surfaces) ? S.pic.surfaces.filter((x) => x <= 6).length : 0;      // which color goes where, from the look itself: the parts that share a color in one line
      for (const [where, c] of Object.entries(p.spec.colors)) {
        const key = String(c.hex || c.name).toUpperCase(), g = by.get(key) || by.set(key, { color: /^custom/i.test(c.name) ? 'custom color ' + key : c.name, walls: 0, parts: [] }).get(key);
        if (where === 'Walls' || where === 'Wall') g.parts.unshift('the walls'); else if (/^Wall /.test(where)) g.walls++; else g.parts.push('the ' + where.toLowerCase());
      }
      for (const g of by.values()) {      // walls picked one by one: every wall in the photo, or how many of them
        if (g.walls) g.parts.unshift(g.walls >= all ? 'the walls' : g.walls === 1 ? 'one wall' : g.walls + ' walls');
        out.push('Paint ' + g.parts.join(', ').replace(/, ([^,]*)$/, ' and $1') + ': ' + g.color);
      }
      out.push('Two coats on everything painted');
      if (s.primer) out.push('Primer coat over the dark walls first');
      out.push(s.supply ? 'Paint supplied by the customer' : 'Paint and materials supplied by us');
      out.push(s.move ? 'We move and cover the furniture' : 'Furniture moved out of the way by the customer');
    }
    if (p.floor) {
      out.push('New floor: ' + p.floor.label + ', about ' + Math.round(sized(p).L * sized(p).W) + ' sq ft installed');
      if (OLD_FLOOR[A.old]) out.push('Take out and haul away the old ' + OLD_WORDS[A.old]);
      if (+A.stairs) out.push('Stairs in the new floor: ' + (A.stairs === '1' ? 'one flight' : 'two flights'));
      if (!p.paint) out.push(A.move === 'pro' ? 'We move the furniture' : 'Furniture moved out of the way by the customer');
    }
    for (const x of (S.pro && Array.isArray(S.pro.added) ? S.pro.added : [])) out.push(x.label + (x.kind && x.n > 1 ? ' × ' + x.n : ''));
    return out.slice(0, 30).map((t) => (t.length > 160 ? t.slice(0, 159).trim() + '…' : t));
  }
  // One room as a proposal lists it. The customer is shown how much of each thing there is, never the rate. A smallest
  // job or a total typed over is a line of its own, so the lines add up to the room's price.
  function sheet(p) {
    const x = summed(p), out = x.lines.map((l) => ({ label: l.label.slice(0, 80), sub: (l.qty || '').slice(0, 80), amount: l.amount }));
    if (x.short) out.push({ label: 'Minimum job', sub: '', amount: x.short });
    if (x.own && x.total !== x.sum) out.push({ label: x.total < x.sum ? 'Discount' : 'Adjustment', sub: '', amount: x.total - x.sum });
    return { scope: scope(p), lines: out, total: x.total };
  }

  // ---- what the business is called on its proposals
  let logoNew, after = null;      // logoNew: a picture chosen but not saved yet (null: take the logo off; undefined: leave it); after: what to go on to once saved
  const business = () => (on() && Acct.user.business) || {};
  const ready = () => { const b = business(); return !!b.name && !!(b.phone || b.email); };
  async function openBusiness(why, then) {
    if (typeof Acct === 'object') Acct.close();
    const b = business(); after = then || null; logoNew = undefined;
    $('bizWhy').textContent = why || 'This goes at the top of every proposal you send. Your customer sees it.';
    $('bizName').value = b.name || ''; $('bizPhone').value = b.phone || ''; $('bizEmail').value = b.email || (b.name ? '' : Acct.user.email); $('bizReg').value = b.reg || '';
    showLogo(''); say('bizMsg', ''); show('bizPop'); $('bizBox').scrollTop = 0; $('bizBox').focus({ preventScroll: true });
    if (Acct.logo) { const url = await Acct.logoUrl(); if (url && logoNew === undefined) showLogo(url); }
  }
  function showLogo(url) { $('bizLogo').hidden = !url; if (url) $('bizLogo').src = url; $('bizNoLogo').hidden = !!url; $('bizDrop').hidden = !url; $('bizPick').firstChild.textContent = url ? 'Change it' : 'Choose a picture'; }
  if (CAN) {
    $('bizFile').onchange = () => {
      const f = $('bizFile').files[0]; $('bizFile').value = ''; if (!f) return;
      const img = new Image(), url = URL.createObjectURL(f);
      img.onload = () => {      // sent small: at most 600 px, as a PNG so a see-through background stays
        const k = Math.min(1, 600 / Math.max(img.naturalWidth, img.naturalHeight)), c = document.createElement('canvas');
        c.width = Math.max(1, Math.round(img.naturalWidth * k)); c.height = Math.max(1, Math.round(img.naturalHeight * k)); c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
        logoNew = c.toDataURL('image/png'); showLogo(logoNew); say('bizMsg', ''); URL.revokeObjectURL(url);
      };
      img.onerror = () => { URL.revokeObjectURL(url); say('bizMsg', 'That picture could not be read. Use a PNG or JPEG.'); };
      img.src = url;
    };
    $('bizDrop').onclick = () => { logoNew = null; showLogo(''); };
    $('bizForm').onsubmit = async (ev) => {
      ev.preventDefault();
      const b = business(), name = $('bizName').value.replace(/\s+/g, ' ').trim(), phone = $('bizPhone').value.trim(), email = $('bizEmail').value.trim();
      if (!name) { $('bizName').focus(); return say('bizMsg', 'Type your business name.'); }
      if (!phone && !email) { $('bizPhone').focus(); return say('bizMsg', 'Add a phone number or an email, so your customer can reach you.'); }
      const go = $('bizSave'); go.disabled = true; say('bizMsg', '');
      try {
        await Acct.update({ business: { name, phone, email, reg: $('bizReg').value.trim(), show: b.show || 'lines', days: b.days || 30 } });
        if (logoNew !== undefined) await Acct.setLogo(logoNew);
        const next = after; after = null; hide(); flash('Your business details are saved.');
        if (next) next();
      } catch (e) { say('bizMsg', (e && e.message) || 'That could not be saved. Try again.'); }
      go.disabled = false;
    };

  }

  // ---- the proposal itself: who it is for, the scope to check, what the customer sees, how long the price is good
  let going = [], choice = { show: 'lines', days: 30 }, busy = false;
  const press = (host, attr, value) => { for (const b of $(host).children) b.setAttribute('aria-pressed', String(b.dataset[attr] === String(value))); };
  async function openProposal() {
    if (busy) return;
    if (!ready()) return openBusiness('First, what your customer sees at the top of the proposal: your business name and how to reach you.', openProposal);
    busy = true; $('proSend').disabled = true;
    let rows;
    try { rows = await Acct.proposalRooms(); }
    catch (e) { busy = false; $('proSend').disabled = false; return flash((e && e.message) || 'That did not work. Try again.', 7000); }
    busy = false; $('proSend').disabled = false;
    going = rows.filter((r) => r.sheet); const left = rows.filter((r) => !r.sheet);
    if (!going.length) return flash('Pick a color or a floor first, so there is a price to send.', 6000);
    const b = business(), host = $('propRooms'); host.replaceChildren();
    choice = { show: b.show === 'total' ? 'total' : 'lines', days: [7, 14, 30, 60, 90].includes(b.days) ? b.days : 30 };
    for (const r of going) {
      const h = document.createElement('h4'), a = document.createElement('span'), m = document.createElement('b'), t = document.createElement('textarea');
      a.textContent = going.length > 1 ? r.name + ': scope of work' : 'Scope of work'; m.textContent = going.length > 1 ? money(r.sheet.total) : ''; h.append(a, m);
      t.value = r.sheet.scope.join('\n'); t.rows = Math.max(4, r.sheet.scope.length + 1); t.dataset.room = r.id; t.setAttribute('aria-label', 'Scope of work for ' + r.name + ', one line for each thing'); t.maxLength = 4000;
      host.append(h, t);
    }
    $('propWhy').textContent = 'A link for your customer: ' + (going.length > 1 ? 'each room’s' : 'the') + ' before and after, the scope and your price, under ' + b.name + '. Check the wording; one line for each thing.';
    $('propLeft').hidden = !left.length; $('propLeft').textContent = left.length ? 'Left out: ' + left.map((r) => r.name + ' (' + r.why + ')').join(', ') + '.' : '';
    const sum = going.reduce((n, r) => n + r.sheet.total, 0), least = alone() ? 0 : rates().minimum;      // a room by itself is raised to the smallest job in its own lines; rooms of a project, once, here
    going.total = Math.max(sum, least); going.extras = least > sum ? [{ label: 'Minimum job', sub: '', amount: Math.round(least - sum) }] : [];
    $('propTotal').textContent = money(going.total); $('propTotalSub').textContent = going.length > 1 ? going.length + ' rooms' + (least > sum ? ', at the smallest job you take' : '') : least > sum ? 'At the smallest job you take' : '';
    press('propShow', 'show', choice.show); press('propDays', 'days', choice.days);
    $('propForm').hidden = false; $('propDone').hidden = true; $('propGo').disabled = false; say('propMsg', '');
    show('propPop'); $('propBox').scrollTop = 0; $('propBox').focus({ preventScroll: true });
    for (const t of host.querySelectorAll('textarea')) { fit(t); t.oninput = () => fit(t); }      // each scope is shown whole: its box is as tall as its words
  }
  function fit(t) { t.style.height = 'auto'; t.style.height = Math.min(t.scrollHeight + 2, 420) + 'px'; }
  if (CAN) {
    $('propShow').onclick = (e) => { const b = e.target.closest('[data-show]'); if (b) { choice.show = b.dataset.show; press('propShow', 'show', choice.show); } };
    $('propDays').onclick = (e) => { const b = e.target.closest('[data-days]'); if (b) { choice.days = +b.dataset.days; press('propDays', 'days', choice.days); } };
    $('propForm').onsubmit = async (ev) => {
      ev.preventDefault();
      const customer = $('propCustomer').value.replace(/\s+/g, ' ').trim(), rooms = [];
      if (!customer) { $('propCustomer').focus(); return say('propMsg', 'Type your customer’s name.'); }
      for (const r of going) {
        const t = $('propRooms').querySelector('textarea[data-room="' + r.id + '"]'), lines = t.value.split('\n').map((s) => s.replace(/\s+/g, ' ').trim()).filter(Boolean);
        if (!lines.length) { t.focus(); return say('propMsg', (going.length > 1 ? r.name + ' needs' : 'The proposal needs') + ' its scope of work: at least one line.'); }
        if (lines.length > 30 || lines.some((s) => s.length > 160)) { t.focus(); return say('propMsg', 'Keep the scope' + (going.length > 1 ? ' for ' + r.name : '') + ' to 30 lines of up to 160 letters each.'); }
        rooms.push({ id: r.id, scope: lines, lines: r.sheet.lines, total: r.sheet.total });
      }
      const go = $('propGo'); go.disabled = true; say('propMsg', '');
      try {
        const made = await Acct.sendProposal({ customer, show: choice.show, days: choice.days, note: $('propNote').value.replace(/\s+/g, ' ').trim(), total: going.total, extras: going.extras, rooms });
        const b = business(), link = new URL('proposal.html#' + made.token, location.href).href;
        if (b.show !== choice.show || b.days !== choice.days) Acct.update({ business: Object.assign({}, b, choice) }).catch(() => {});      // the usual choice, for next time
        $('propDoneTitle').textContent = 'Your proposal for ' + customer + ' is ready'; $('propLink').value = link; $('propOpen').href = link;
        $('propShare').hidden = !navigator.share; $('propShare').dataset.text = 'Your proposal from ' + b.name;
      $('propCopy').className = navigator.share ? 'btn text small' : 'btn';      // where the device has no share sheet, copying is the way to send it
        $('propForm').hidden = true; $('propDone').hidden = false; $('propBox').scrollTop = 0; $('propCustomer').value = ''; $('propNote').value = '';
      } catch (e) { say('propMsg', (e && e.message) || 'That did not work. Try again.'); go.disabled = false; }
    };
    $('propShare').onclick = () => { navigator.share({ title: $('propShare').dataset.text, text: $('propShare').dataset.text, url: $('propLink').value }).catch(() => {}); };
    $('propCopy').onclick = async () => { try { await navigator.clipboard.writeText($('propLink').value); flash('The link is copied.'); } catch (e) { $('propLink').focus(); $('propLink').select(); flash('Copy it from the box.'); } };
    $('propLink').onfocus = () => $('propLink').select();
    $('proSend').onclick = openProposal;
  }

  // ---------------------------------------------------------------- the account: for a home or for a business
  function account() {
    const u = typeof Acct === 'object' ? Acct.user : null, box = $('acctPro'); box.hidden = !u;
    if (u) {
      const pro = u.kind === 'pro', chips = $('acctProChips'), chip = (text, main, tap) => { const b = document.createElement('button'); b.type = 'button'; b.className = 'chip' + (main ? ' main' : ''); b.textContent = text; b.onclick = tap; chips.append(b); return b; };
      $('acctProNote').textContent = pro ? 'A business account. A room’s price comes from your own rates.' : 'A home account. Do you price jobs for customers? A business account gives you your own rates and your own price.';
      chips.replaceChildren();
      const turn = async (kind, b) => { b.disabled = true; try { await Acct.update({ kind }); flash(kind === 'pro' ? 'This is a business account now.' : 'This is a home account now.'); } catch (e) { b.disabled = false; } };
      if (pro) { chip('My rates', true, openRates).id = 'acctRates'; if (CAN) chip('My business', false, () => openBusiness()).id = 'acctBiz'; const b = chip('Make it a home account', false, () => turn('home', b)); b.id = 'acctHome'; }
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
    sheet,                                         // and how a proposal lists it: its scope and its lines (V55)
    least: () => rates().minimum,
    close: hide,                                   // Escape
  };
  account();
})();
