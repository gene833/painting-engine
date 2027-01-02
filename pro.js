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
//   - The dashboard (V56): a business account's first screen, where the door is for everyone else: what needs the
//     business, a few numbers, its proposals (each can be marked won or lost) and its projects.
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
  const POPS = ['ratesPop', 'linePop', 'sizePop', 'bizPop', 'propPop', 'joinPop'].filter((p) => $(p));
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
        await Acct.update({ business: { name, phone, email, reg: $('bizReg').value.trim(), show: b.show || 'lines', days: b.days || 30, edit: b.edit !== false } });
        if (logoNew !== undefined) await Acct.setLogo(logoNew);
        const next = after; after = null; hide(); flash('Your business details are saved.');
        if (next) next();
      } catch (e) { say('bizMsg', (e && e.message) || 'That could not be saved. Try again.'); }
      go.disabled = false;
    };

  }

  // ---- the proposal itself: who it is for, the scope to check, what the customer sees, how long the price is good
  let going = [], choice = { show: 'lines', days: 30, edit: true }, busy = false;      // edit: the customer can open the rooms in the editor and try other looks (V57)
  const EDIT = !!$('propEdit');      // (a page from before V57 has no such choice: its proposals go out with it on)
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
    choice = { show: b.show === 'total' ? 'total' : 'lines', days: [7, 14, 30, 60, 90].includes(b.days) ? b.days : 30, edit: b.edit !== false };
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
    press('propShow', 'show', choice.show); press('propDays', 'days', choice.days); if (EDIT) press('propEdit', 'edit', choice.edit ? 'yes' : 'no');
    $('propForm').hidden = false; $('propDone').hidden = true; $('propGo').disabled = false; say('propMsg', '');
    show('propPop'); $('propBox').scrollTop = 0; $('propBox').focus({ preventScroll: true });
    for (const t of host.querySelectorAll('textarea')) { fit(t); t.oninput = () => fit(t); }      // each scope is shown whole: its box is as tall as its words
  }
  function fit(t) { t.style.height = 'auto'; t.style.height = Math.min(t.scrollHeight + 2, 420) + 'px'; }
  if (CAN) {
    $('propShow').onclick = (e) => { const b = e.target.closest('[data-show]'); if (b) { choice.show = b.dataset.show; press('propShow', 'show', choice.show); } };
    $('propDays').onclick = (e) => { const b = e.target.closest('[data-days]'); if (b) { choice.days = +b.dataset.days; press('propDays', 'days', choice.days); } };
    if (EDIT) $('propEdit').onclick = (e) => { const b = e.target.closest('[data-edit]'); if (b) { choice.edit = b.dataset.edit === 'yes'; press('propEdit', 'edit', choice.edit ? 'yes' : 'no'); } };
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
        const made = await Acct.sendProposal({ customer, show: choice.show, days: choice.days, edit: choice.edit, note: $('propNote').value.replace(/\s+/g, ' ').trim(), total: going.total, extras: going.extras, rooms });
        const b = business(), link = new URL('proposal.html#' + made.token, location.href).href;
        if (b.show !== choice.show || b.days !== choice.days || (b.edit !== false) !== choice.edit) Acct.update({ business: Object.assign({}, b, choice) }).catch(() => {});      // the usual choice, for next time
        if ($('propFull')) $('propFull').hidden = !made.full;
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
    dash();
  }

  // ---------------------------------------------------------------- the dashboard (V56): a business account's first screen
  // It stands where the door does. Everything on it is what the account already holds: its proposals, its projects and
  // what each room's summary says. Nothing here asks an AI for anything.
  const DASH = !!$('dash'), DAY = 864e5, FEW = 5;      // (a page from before V56 has no dashboard: the door stays)
  let tab = 'open', every = false, was = null, fresh = Date.now();
  let hinted = DASH && HTML.classList.contains('prodash');      // this browser's account was a business account last time: its dashboard is shown at once, and filled in when the account is read
  const day = (iso) => new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; };
  const short = (n) => (n >= 100000 ? '$' + Math.round(n / 1000).toLocaleString('en-US') + 'k' : money(n));      // a tile is narrow on a phone
  const sum = (list) => list.reduce((n, q) => n + q.total, 0);
  const waitingOnes = () => Acct.proposals.filter((q) => q.state === 'sent' && !q.outcome);      // out with a customer, and not marked won or lost
  async function copyLink(q) { try { await navigator.clipboard.writeText(Acct.proposalLink(q)); flash('The link is copied.'); } catch (e) { flash(Acct.proposalLink(q), 9000); } }

  // What needs the business, most pressing first: its details if a proposal cannot go out without them; each proposal
  // that waits on it (the price ran out, the customer opened it, the price runs out soon, it sits unopened); each room
  // that has no price yet.
  function needs() {
    const out = [], now = Date.now(), act = (text, fn, main) => ({ text, fn, main });
    if (!ready()) out.push({ strong: 'Add your business details', small: 'Your name and a phone or email go at the top of every proposal.', acts: [act('My business', () => openBusiness(), true)] });
    for (const q of waitingOnes()) {
      const left = Math.ceil((new Date(q.good_until).getTime() - now) / DAY), age = now - new Date(q.made).getTime();
      const won = act('Won', (b) => Acct.markProposal(q.token, 'won', b)), lost = act('Lost', (b) => Acct.markProposal(q.token, 'lost', b)), see = { text: 'Open it', href: Acct.proposalLink(q) }, copy = act('Copy the link', () => copyLink(q));
      const soon = q.good && left <= 3 ? ' The price is good until ' + day(q.good_until) + '.' : '';
      if (!q.good) out.push({ strong: 'The price for ' + q.customer + ' ran out', small: 'It was good until ' + day(q.good_until) + '. Did you get the job?', acts: [won, lost, see] });
      else if (q.opens) out.push({ strong: q.customer + ' opened your proposal', small: (q.opens === 1 ? 'Once, on ' + day(q.opened) : q.opens + ' times, last on ' + day(q.last_open)) + '.' + (soon || ' A good time to follow up.'), acts: [won, lost, see] });
      else if (soon) out.push({ strong: 'The price for ' + q.customer + ' runs out soon', small: 'Not opened yet.' + soon, acts: [copy, see] });
      else if (age >= 3 * DAY) out.push({ strong: q.customer + ' has not opened your proposal', small: 'Made on ' + day(q.made) + '. Send the link again?', acts: [copy, see] });
    }
    for (const p of Acct.projects) for (const r of p.rooms) {
      const how = r.whole && r.summary ? r.summary.price : '';      // (a room kept before V56 does not say: it is not listed)
      if (how !== 'none' && how !== 'open') continue;
      const many = p.rooms.length > 1;
      out.push({ strong: (many ? r.name : p.name) + ' has no price yet', small: (many ? 'In ' + p.name + '. ' : '') + (how === 'none' ? 'No color or floor is picked.' : 'A few questions are left before its price.'), acts: [act('Open', () => Acct.openProject(p.id, r.id), true)] });
    }
    return out;
  }
  function needRow(n) {
    const row = el('div', 'need'), text = el('div'), acts = el('div', 'chips');
    text.append(el('strong', '', n.strong), el('small', '', n.small));
    for (const a of n.acts) {
      const b = el(a.href ? 'a' : 'button', 'chip' + (a.main ? ' main' : ''), a.text);
      if (a.href) { b.href = a.href; b.target = '_blank'; b.rel = 'noopener'; } else { b.type = 'button'; b.onclick = () => a.fn(b); }
      acts.append(b);
    }
    row.append(text, acts); return row;
  }
  // A project in a line: its picture, its name, its rooms, what it comes to when every room has a price, and when it was kept.
  function projRow(p) {
    const first = p.rooms.find((r) => r.whole), n = p.rooms.length, row = el(first ? 'button' : 'div', 'dproj'), pic = el(p.thumb ? 'img' : 'span', 'pic'), text = el('span', 'txt');
    if (p.thumb) { pic.src = p.thumb; pic.alt = ''; }
    const priced = p.rooms.filter((r) => r.summary && Array.isArray(r.summary.range)), lo = priced.reduce((t, r) => t + r.summary.range[0], 0), hi = priced.reduce((t, r) => t + r.summary.range[1], 0);
    const price = !n || priced.length < n ? (n > 1 && priced.length ? priced.length + ' of ' + n + ' priced' : '') : lo !== hi ? money(lo) + ' to ' + money(hi) : money(n > 1 ? Math.max(lo, rates().minimum) : lo);
    const sent = Acct.proposals.filter((q) => q.project === p.id && q.state !== 'withdrawn').length;
    text.append(el('strong', '', p.name), el('small', '', [n > 1 ? n + ' rooms' : '', price, sent ? each(sent, 'proposal', 'proposals') : '', first ? 'Saved ' + day(p.updated) : 'Picture only'].filter(Boolean).join(' · ')));
    row.append(pic, text);
    if (first) { row.type = 'button'; row.setAttribute('aria-label', 'Open ' + p.name); row.append(el('i', '', '›')); row.onclick = () => Acct.openProject(p.id); }
    return row;
  }
  function dash() {
    if (!DASH) return;
    const there = typeof Acct === 'object', waiting = hinted && !(there && Acct.arrived), live = on() || waiting;
    if (there && Acct.arrived) { hinted = false; try { if (on()) localStorage.setItem('hqPro', '1'); else localStorage.removeItem('hqPro'); } catch (e) { /* private browsing: the door shows first next time */ } }
    HTML.classList.toggle('prodash', live);
    if (typeof heroPlay === 'function') { if (live) heroPlay(false); else if (was) heroPlay(!$('intro').hidden); }      // the door's moving picture rests while it is out of sight
    was = live;
    $('dashActs').hidden = $('dashBody').hidden = !on();
    if (!on()) { $('dashName').textContent = 'Opening your dashboard'; return; }
    $('dashName').textContent = business().name || 'Your business';
    leads();
    // what needs you
    const list = needs();
    $('needList').replaceChildren(...list.slice(0, 6).map(needRow)); $('needList').hidden = !list.length; $('needNone').hidden = !!list.length;
    $('needMore').hidden = list.length <= 6; $('needMore').textContent = list.length > 6 ? 'And ' + (list.length - 6) + ' more, in Proposals and Projects.' : '';
    // a few numbers
    const out = waitingOnes(), seen = out.filter((q) => q.opens).length, won = Acct.proposals.filter((q) => q.outcome === 'won' && q.decided && Date.now() - new Date(q.decided).getTime() < 30 * DAY);
    $('dashNums').replaceChildren(...[['Out', short(sum(out)), each(out.length, 'proposal', 'proposals')], ['Opened', out.length ? seen + ' of ' + out.length : '0', 'by customers'], ['Won', short(sum(won)), won.length ? each(won.length, 'job', 'jobs') + ' in 30 days' : 'last 30 days']]
      .map(([label, big, small]) => { const t = el('div', 'dnum'); t.append(el('span', '', label), el('b', '', big), el('small', '', small)); return t; }));
    // proposals
    const all = Acct.proposals, sets = { open: out, won: all.filter((q) => q.outcome === 'won'), lost: all.filter((q) => q.outcome === 'lost'), all }, shown = sets[tab];
    for (const b of $('dashTabs').children) { const n = sets[b.dataset.tab].length; b.setAttribute('aria-pressed', String(b.dataset.tab === tab)); b.textContent = { open: 'Open', won: 'Won', lost: 'Lost', all: 'All' }[b.dataset.tab] + (n ? ' ' + n : ''); }
    $('dashTabs').hidden = !all.length;      // nothing to sort yet
    $('dashProps').replaceChildren(...(every ? shown : shown.slice(0, FEW)).map((q) => Acct.proposalCard(q)));
    $('dashNoProps').hidden = !!shown.length;
    $('dashNoProps').textContent = !all.length ? 'No proposals yet. Price a room, then tap Send a proposal.' : { open: 'No proposal is waiting on a customer.', won: 'None marked won yet.', lost: 'None marked lost.', all: '' }[tab];
    $('dashAllProps').hidden = every || shown.length <= FEW; $('dashAllProps').textContent = 'Show all ' + shown.length;
    // projects
    const projs = Acct.projects;
    $('dashProjs').replaceChildren(...projs.slice(0, FEW).map(projRow)); $('dashProjs').hidden = !projs.length; $('dashNoProjs').hidden = !!projs.length;
    $('dashAllProjs').hidden = !projs.length; $('dashAllProjs').textContent = projs.length > FEW ? 'All ' + projs.length + ' projects' : 'Manage projects';
  }
  // What the account holds is read again when the dashboard comes back into view, so an opening shows without a reload.
  // ---------------------------------------------------------------- leads (V62)
  // A business account can ask to be listed: homeowners near it who need its trade can then pick it for their job.
  // HueQuote's owner approves each business first. The card on the dashboard says where the listing stands; the form
  // asks for it or changes it. (A page from before V62 that a browser still holds has neither: it is left as it was.)
  const JOIN = DASH && !!$('joinPop') && !!$('dashLeads');
  const TRADE = { painter: 'Painting', flooring: 'Flooring', general: 'General contractor' };
  const place = (f) => { const z = f.zips || []; return (TRADE[f.trade] || 'Painting') + ' in ' + z.slice(0, 3).join(', ') + (z.length > 3 ? ' and ' + (z.length - 3) + ' more' : ''); };
  let joinPick = { trade: '', insured: null }, joinBusy = false;
  // The requests homeowners sent to this business (V64): who, when, which rooms, the estimate, and where each stands.
  // Each opens its job page (the one its job email links to), where the business replies as before. The ones to
  // act on come first: new, then chosen, then waiting on the customer, then closed. (A page from before V64 has no list.)
  const LEADS = JOIN && !!$('leadList') && !!$('leadNone') && !!$('leadAll'), RANK = { new: 0, chosen: 1, replied: 2, closed: 3 };
  // The lead fee (V65): what a lead costs once a homeowner chooses the business, said on the Leads card and the join form before it joins. Absent with the fee off.
  const cash = (cents) => money(cents / 100), when = (iso) => new Date(iso).toLocaleString(undefined, { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
  const feeWords = (l) => (l && l.fee ? ' A lead is ' + cash(l.fee.cents) + ' when a homeowner chooses you. Your first is free.' : '');
  // (V66) credits for bad contacts that have not paid for a lead yet
  const creditWords = (l) => (l && l.fee && l.credits ? (l.credits === 1 ? ' You have a ' + cash(l.fee.cents) + ' credit: it pays for your next lead.' : ' You have ' + l.credits + ' credits: they pay for your next ' + l.credits + ' leads.') : '');
  let allLeads = false;
  function leadCard(x) {
    const shut = x.state === 'closed', card = el('div', 'req lead ' + x.state + (shut ? ' gone' : '')), head = el('div', 'reqhead'), line = el('div', 'reqline'), text = el('span');
    card.dataset.token = x.token;
    head.append(el('strong', '', x.first_name + ' in ' + x.town), el('small', '', ['Sent ' + day(x.sent), (x.rooms || []).join(', '), x.estimate != null ? 'AI estimate ' + money(x.estimate) : ''].filter(Boolean).join(' · ')));
    const words = {
      new: ['New', x.opened ? 'You opened it ' + day(x.opened) + '. No reply yet.' : 'Reply with your price, or ask to see it first.'],
      replied: ['You replied ' + day(x.replied || x.sent), (x.answer === 'visit' ? 'You asked to see it first. ' : x.answer === 'accept' ? 'You took the estimate. ' : '') + 'Waiting for ' + x.first_name + ' to choose.'],
      chosen: [x.first_name + ' chose you', x.fee && x.fee.state === 'due' ? cash(x.fee.cents) + ' to see how to reach them. Pay by ' + when(x.fee.by) + '.' : 'Their phone and email are on the job.'],      // (V65: a lead fee that is due)
      closed: ['Closed', x.why || 'This request is closed.'],
    }[x.state] || ['', ''];
    text.append(el('em', '', words[0]), el('small', '', words[1])); line.append(text);
    if (!shut && x.price != null && x.answer !== 'visit') line.append(el('b', '', money(x.price)));      // the price it gave
    card.append(head, line);
    if (shut) return card;
    const acts = el('div', 'reqacts'), go = el('a', 'chip reqgo' + (x.state === 'new' || x.state === 'chosen' ? ' main' : ''), x.state === 'new' ? 'Open and reply' : 'Open the job');
    go.href = 'job.html#' + x.token; go.target = '_blank'; go.rel = 'noopener';
    go.onclick = () => { fresh = 0; };      // back from the job, the list is read again at once
    acts.append(go); card.append(acts); return card;
  }
  function leadList(l) {
    if (!LEADS) return;
    const has = l.state === 'listed' || l.state === 'paused' || l.state === 'off', list = (Acct.leads || []).slice().sort((a, b) => (RANK[a.state] ?? 9) - (RANK[b.state] ?? 9));      // (newest first within each, as they come)
    const few = list.filter((x) => x.state !== 'closed').length, cut = Math.max(FEW, Math.min(few, 12));      // every open one up to a dozen, and never fewer than the usual few
    $('leadList').replaceChildren(...(allLeads ? list : list.slice(0, cut)).map(leadCard)); $('leadList').hidden = !list.length;
    $('leadNone').hidden = !has || !!list.length;
    $('leadAll').hidden = allLeads || list.length <= cut; $('leadAll').textContent = 'Show all ' + list.length;
  }
  function leads() {
    if (!JOIN) return;
    const l = typeof Acct === 'object' ? Acct.listing : null; $('dashLeads').hidden = !l;
    if (!l) return;
    const f = l.form || {}, state = l.state;
    const words = {
      none: ['Get listed for leads', 'Homeowners near you who need your trade can pick you for their job. Joining is free.' + feeWords(l), 'Get listed'],
      asked: ['Waiting for approval', place(f) + '. HueQuote checks each business before listing it. We will email you at ' + Acct.user.email + '.', 'Change'],
      listed: ['Listed for leads', place(f) + '. Homeowners there can pick you. When one does, we email you the job.' + creditWords(l), 'Change'],
      paused: ['Listing paused', place(f) + '. Homeowners do not see you until you resume.' + creditWords(l), 'Change'],
      declined: ['Not listed', 'HueQuote did not approve the listing' + (l.note ? ': ' + l.note : '.') + ' You can change it and ask again.', 'Change and ask again'],
      off: ['Listing is off', 'HueQuote has taken this listing off. Write to hello@huequote.com to ask about it.', ''],
    }[state] || ['', '', ''];
    $('leadLine').textContent = words[0]; $('leadFine').textContent = words[1];
    $('leadJoin').textContent = words[2]; $('leadJoin').hidden = !words[2]; $('leadJoin').classList.toggle('main', state === 'none' || state === 'declined');      // the one thing to do is the filled button
    $('leadPause').hidden = !(state === 'listed' || state === 'paused'); $('leadPause').textContent = state === 'paused' ? 'Resume' : 'Pause'; $('leadPause').disabled = joinBusy;
    leadList(l);
  }
  function joinChanged() {      // a listed business is told before it sends a change that needs a yes again
    const l = Acct.listing, f = l && l.form;
    $('joinAgain').hidden = !(l && (l.state === 'listed' || l.state === 'paused') && f && ($('joinName').value.replace(/\s+/g, ' ').trim() !== f.business || joinPick.trade !== f.trade || $('joinReg').value.replace(/\s+/g, ' ').trim() !== f.reg_no));
  }
  function openJoin() {
    if (!JOIN || !on()) return;
    Acct.close();
    const l = Acct.listing || { state: 'none' }, f = l.form || {}, b = business(), fresh = l.state === 'none';
    $('joinTitle').textContent = fresh || l.state === 'declined' ? 'Get listed for leads' : 'Your listing';
    $('joinWhy').textContent = fresh || l.state === 'declined' ? 'Homeowners near you who need your trade can pick you for their job. Joining is free.' + feeWords(l) + ' HueQuote checks each business before listing it.'
      : l.state === 'asked' ? 'HueQuote is looking at this. You can still change it.' : 'Your area and how to reach you change as soon as you save.' + (l.fee ? ' Replying to a lead is free. A lead is ' + cash(l.fee.cents) + ' when a homeowner chooses you.' : '');
    $('joinName').value = f.business || b.name || ''; $('joinZips').value = (f.zips || []).join(', '); $('joinTowns').value = (f.towns || []).join(', ');
    $('joinReg').value = f.reg_no || b.reg || ''; $('joinContact').value = f.contact || (fresh ? Acct.user.name || '' : ''); $('joinPhone').value = f.phone || (fresh ? b.phone || '' : '');
    $('joinEmail').value = f.email || (fresh ? b.email || Acct.user.email : '');
    joinPick = { trade: f.trade || '', insured: fresh ? null : !!f.insured }; press('joinTrade', 'trade', joinPick.trade); press('joinInsured', 'insured', joinPick.insured === null ? '' : joinPick.insured ? 'yes' : 'no');
    $('joinSave').textContent = l.state === 'listed' || l.state === 'paused' ? 'Save' : 'Ask to be listed'; $('joinSave').disabled = false;
    say('joinMsg', ''); joinChanged(); show('joinPop'); $('joinBox').scrollTop = 0; $('joinBox').focus({ preventScroll: true }); fit($('joinZips'));
  }
  if (LEADS) $('leadAll').onclick = () => { allLeads = true; leads(); };
  if (JOIN) {
    $('leadJoin').onclick = openJoin;
    $('leadPause').onclick = async () => {
      if (joinBusy) return;
      joinBusy = true; leads();
      try { const l = await Acct.pauseListing(Acct.listing.state !== 'paused'); flash(l.state === 'paused' ? 'Paused. Homeowners do not see you until you resume.' : 'You are listed again.', 6000); }
      catch (e) { flash(e.message, 7000); }
      joinBusy = false; leads();
    };
    $('joinTrade').onclick = (e) => { const b = e.target.closest('[data-trade]'); if (b) { joinPick.trade = b.dataset.trade; press('joinTrade', 'trade', joinPick.trade); joinChanged(); } };
    $('joinInsured').onclick = (e) => { const b = e.target.closest('[data-insured]'); if (b) { joinPick.insured = b.dataset.insured === 'yes'; press('joinInsured', 'insured', b.dataset.insured); } };
    $('joinName').oninput = $('joinReg').oninput = joinChanged;
    $('joinZips').oninput = () => fit($('joinZips'));
    $('joinForm').onsubmit = async (e) => {
      e.preventDefault();
      if (joinBusy) return;
      const one = (id) => $(id).value.replace(/\s+/g, ' ').trim();
      // the plain things first, in words; the server checks each of them again
      if (!one('joinName')) return say('joinMsg', 'Add your business name.');
      if (!joinPick.trade) return say('joinMsg', 'Choose your trade.');
      if (!/\d{5}/.test($('joinZips').value)) return say('joinMsg', 'Add the zip codes you cover.');
      if (!one('joinReg')) return say('joinMsg', 'Add your registration or license number.');
      if (joinPick.insured === null) return say('joinMsg', 'Say whether you are insured.');
      if (!one('joinPhone') && !one('joinEmail')) return say('joinMsg', 'Add a phone number or an email address.');
      const was = (Acct.listing || {}).state;
      joinBusy = true; $('joinSave').disabled = true; say('joinMsg', '');
      try {
        const l = await Acct.setListing({ business: one('joinName'), trade: joinPick.trade, zips: $('joinZips').value, towns: $('joinTowns').value, reg_no: one('joinReg'), insured: joinPick.insured, contact: one('joinContact'), phone: one('joinPhone'), email: one('joinEmail') });
        hide(); flash(l.state === 'asked' ? (was === 'listed' || was === 'paused' ? 'Sent to HueQuote. You are off the list until it is approved again.' : 'Thanks. We will email you when HueQuote has looked.') : 'Saved.', 7000);
      } catch (err) { say('joinMsg', err.message); }
      joinBusy = false; $('joinSave').disabled = false; leads();
    };
  }

  function renew() { if (!DASH || !on() || $('intro').hidden || Date.now() - fresh < 30000) return; fresh = Date.now(); Acct.refresh().catch(() => {}); }
  if (DASH) {
    $('dashNew').onclick = () => $('library').click();      // as the door's own button: on a phone this offers the camera or the photo library
    $('dashRates').onclick = () => openRates();
    $('dashBiz').onclick = () => openBusiness();
    $('dashTabs').onclick = (e) => { const b = e.target.closest('[data-tab]'); if (b) { tab = b.dataset.tab; every = false; dash(); } };
    $('dashAllProps').onclick = () => { every = true; dash(); };
    $('dashAllProjs').onclick = () => Acct.open();
    document.addEventListener('visibilitychange', () => { if (!document.hidden) renew(); });
    setTimeout(() => { if (hinted) { hinted = false; dash(); } }, 12000);      // the account could not be read: the door, not a dashboard that never fills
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
    dash,                                          // the dashboard, drawn again when a proposal changes (V56)
    door: (at) => { dash(); if (at === 'door') renew(); },      // the page says what is on screen before the room
  };
  account();
})();
