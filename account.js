/* Accounts on the page: who is signed in, the projects a person keeps, and the rooms of the project that is open.
   A project holds the rooms of one job, up to ten. The room that is open is kept in parts, so it can be opened again
   exactly as it was without asking the AI for anything. Once a room is in a project it is kept again by itself when it
   has changed, and before it gives way to another room.
   It talks only to /api/account/… and, for a room added to a project, asks for the new photo to be read exactly as
   the first screen does. It changes nothing in the photo, color, floor, furniture, price or matching parts.
   The price is for the whole project (V48): what is asked once for the job (who buys the paint, the stairs) is kept
   with the project and worked into each room's answers, and the price screen lists every room with what it could
   cost and the total. A room that is not open is priced by the page's own priced(), run on what is kept of that room.
   If accounts are not connected on the server, none of this shows.
   A new project can be started from My projects (V50): it begins with a photo of its first room and is kept from
   the start, and a room that is open is saved before it gives way.
*/
const Acct = (() => {
  if (!document.getElementById('roomPop')) return { ready: false, kept: () => false };      // a page from before V46 that a browser still holds: accounts wait for its next load
  const KEY = 'hqAccount', MAX_ROOMS = 10, MAX_PROJECTS = 60, NAMES = ['Living room', 'Bedroom', 'Kitchen', 'Bathroom', 'Dining room', 'Hallway', 'Office', 'Basement'];
  let cfg = { ready: false, google_client_id: '' }, user = null, projects = [], requests = [], proposals = [], listing = null, leads = [], hasLogo = false, logoShown = '', arrived = false, after = null, asked = null, gsi = null, armed = 0, working = false, free = null;
  // saved: the room that is open, when it is kept: its project, its room there, the room it is (S.raw), the parts the
  //        server holds, and what it looked like when it was last kept (see mark).
  // local: the room that is open, when it is not kept yet: its name, and the project it will join (0: a new one).
  let saved = null, local = { name: '', into: 0 }, next = null, seen = null, pop = null;
  // A room of a business's proposal, opened by its customer (V57, below): whether this page has that, and whether its
  // address asks for one. (A page from before V57 that a browser still holds has none of it.)
  const TRY = typeof quoted === 'function' && !!$('tryPop');
  const asked4 = TRY ? /^#p=([A-Za-z0-9_-]{20,64})\.(\d{1,2})$/.exec(location.hash || '') : null;
  // More rooms and AI pictures can be bought (V58, below): whether this page has the pop-up for it. (A page from before
  // V58 that a browser still holds has none: it shows the server's words, as it always did.) And whether its address
  // says the buyer is back from the payment page: ?paid=<our reference>, or ?notpaid=<it> when they came back without paying.
  const PAY = !!$('payPop');
  const paidBack = PAY ? /[?&](paid|notpaid)=([A-Za-z0-9_-]{16,40})(?:&|$)/.exec(location.search || '') : null;
  // The monthly plan (V60): whether this page has its choice in the pop-up and its line in My projects (a page from V58
  // or V59 has the pack only), and whether its address says the person is back from Stripe's page for managing the
  // plan: ?plan=back, with the room that was open when they left (&p=<project>&r=<room>).
  const PLAN = PAY && !!$('payPlan') && !!$('acctManage');
  const planBack = PLAN ? /[?&]plan=back(?:&p=(\d{1,10})&r=(\d{1,10}))?(?:&|$)/.exec(location.search || '') : null;
  let every = 15000, tried = 0;      // a kept room that has changed is kept again by itself, this often at most
  const token = () => { try { return localStorage.getItem(KEY) || ''; } catch (e) { return ''; } };
  const keep = (t) => { try { if (t) localStorage.setItem(KEY, t); else localStorage.removeItem(KEY); } catch (e) { /* private browsing: signed in for this page only */ } };
  let mem = '';      // the session when the browser will not keep it
  const sleep = (ms) => new Promise((ok) => setTimeout(ok, ms));
  const tidy = (p) => { if (!Array.isArray(p.rooms)) p.rooms = []; return p; };      // a project always has its list of rooms, whatever the server sent
  const idle = async () => { for (let i = 0; i < 900 && working; i++) await sleep(100); };      // one thing at a time: a save that is under way is let finish

  async function api(path, body, method) {
    const get = method === 'GET';
    let res, d = {};
    try {
      res = await fetch(API + '/api/account' + path, { method: get ? 'GET' : 'POST', headers: Object.assign({ 'X-Account': token() || mem }, get ? {} : { 'Content-Type': 'application/json' }),
        body: get ? undefined : JSON.stringify(body || {}), signal: AbortSignal.timeout(30000) });
      d = await res.json();
    } catch (e) { throw Error('That did not go through. Check your connection and try again.'); }
    if (res.status === 401 && path !== '/google' && (token() || mem)) { keep(''); mem = ''; user = null; projects = []; requests = []; proposals = []; listing = null; leads = []; hasLogo = false; render(); }      // the session has run out
    if (!res.ok) throw Object.assign(Error(d.error || 'That did not work. Try again.'), { status: res.status });
    return d;
  }

  // ---- free use: when the server allows rooms without an access code, the page's code box (which every AI request
  //      already sends) carries the session of whoever is signed in, so the server knows whose allowance to count.
  //      Someone who types an access code keeps it: that is the owner or a tester, with no allowance to count.
  async function allowance() {
    try {
      const res = await fetch(API + '/api/account/allowance', { headers: { 'Authorization': 'Bearer ' + $('code').value.trim() }, signal: AbortSignal.timeout(15000) });
      free = await res.json();
    } catch (e) { free = free || null; }
    const open = !!(free && free.on);
    FREE_USE = open;
    if (open && !$('code').dataset.typed) { $('codeField').hidden = true; $('codeLink').hidden = false; }
    ready();
    return free;
  }
  function pass() {
    const box = $('code'); if (box.dataset.typed || !(free && free.on)) return;
    box.value = user ? (token() || mem) : ''; ready();
  }
  $('code').addEventListener('input', () => { $('code').dataset.typed = $('code').value.trim() ? '1' : ''; });
  $('codeLink').onclick = () => { $('codeField').hidden = false; $('codeLink').hidden = true; $('code').focus(); };
  const used = (pair, one, many) => pair[0] + ' of ' + pair[1] + ' ' + (pair[1] === 1 ? one : many);
  const some = (n, one) => n + ' ' + one + (n === 1 ? '' : 's');
  // what an account has left: its free ones not yet used, and what it bought (V58: f.pack is [rooms, AI pictures])
  const monthOf = (f) => (f.plan && f.plan.state === 'on' ? f.plan : null);      // the monthly plan, while its month's can be used (V60: pictures and rooms are [left this month, each month])
  const leftOf = (f) => ({ rooms: Math.max(0, f.rooms[1] - f.rooms[0]) + (monthOf(f) ? monthOf(f).rooms[0] : 0) + (f.pack ? f.pack[0] : 0),
                           pictures: Math.max(0, f.pictures[1] - f.pictures[0]) + (monthOf(f) ? monthOf(f).pictures[0] : 0) + (f.pack ? f.pack[1] : 0) });
  const sells = () => PAY && !!user && !!(free && free.on && free.who !== 'code' && free.pay && free.pay.on && free.pay.pack);      // more can be bought: the server says so, and someone is signed in
  // a limit was reached: the server's own words are on the screen already; if signing in would give more, open the door to it
  for (const id of ['setupMsg', 'finishMsg']) new MutationObserver(() => {
    const text = $(id).textContent;
    if (!user && cfg.ready && /Sign in for \d+ more|Sign in to get more/.test(text) && $('acctPop').hidden) { open(); $('acctTitle').textContent = 'Sign in for more'; $('acctWhy').textContent = text; }
  }).observe($(id), { childList: true, characterData: true, subtree: true });

  // ---- what shows where
  const firstName = () => (user.name || user.email.split('@')[0]).split(' ')[0];
  function render() {
    pass();
    $('acctBtn').hidden = !cfg.ready; $('acctBtn').textContent = user ? firstName() : 'Sign in';
    $('acctBtn').setAttribute('aria-label', user ? 'My projects, signed in as ' + user.email : 'Sign in');
    for (const row of document.querySelectorAll('.keeprow')) row.hidden = !cfg.ready;
    // replies that wait for a choice (V52): a dot on the button, and the number on the way to My projects inside a room
    const news = user && $('reqLoose') ? requests.filter((q) => q.state === 'open').reduce((n, q) => n + q.picks.filter((k) => k.answer).length, 0) : 0, said = news === 1 ? '1 reply' : news + ' replies';
    $('acctBtn').classList.toggle('news', news > 0);
    if (news) $('acctBtn').setAttribute('aria-label', 'My projects, ' + said + ' waiting, signed in as ' + user.email);
    for (const b of document.querySelectorAll('.myprojects')) b.textContent = 'My projects' + (news ? ' · ' + said : '');
    if (!$('acctPop').hidden) state(user ? ($('acctKind').hidden ? 'mine' : 'kind') : 'in');
    if (typeof proHook !== 'undefined' && proHook) proHook.account();      // a business account's own price (V54, pro.js)
    rooms();
  }
  function state(which) {
    $('acctIn').hidden = which !== 'in'; $('acctKind').hidden = which !== 'kind'; $('acctMine').hidden = which !== 'mine';
    $('acctTitle').textContent = which === 'in' ? (asked ? asked.title : after ? 'Sign in to save your room' : 'Sign in to HueQuote') : which === 'kind' ? 'Is this for your home or your business?' : 'My projects';
    if (which === 'mine') list();
  }
  const when = (iso) => new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
  const money = (n) => '$' + Math.round(n).toLocaleString('en-US');
  // ---- a request to pros in My projects (V52): who it went to, each reply so far, and the way to its own page, where
  //      the replies are compared and one is chosen. A pro from Google's list has no name here; that page looks it up.
  const day = (iso) => new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
  function requestCard(q) {
    const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text) e.textContent = text; return e; };
    // (V65: a pro who did not pick the job up in time is not a reply to compare; one chosen who has yet to pick it up is "waiting")
    const [one, many] = TRADE[q.trade] || TRADE.painter, n = q.picks.length, replied = q.picks.filter((k) => k.answer && !k.lapsed).length, chosen = q.state === 'matched' ? q.picks.find((k) => k.chosen) : null;
    const nameOf = (k) => k.business || 'A ' + one + ' from Google’s list';
    const card = el('div', 'req'), head = el('div', 'reqhead');
    head.append(el('strong', '', chosen ? 'You chose ' + (chosen.business || 'a ' + one + ' from Google’s list')
      : !replied ? 'Sent to ' + (n === 1 ? '1 ' + one : n + ' ' + many)
      : n === 1 ? 'Your ' + one + ' replied' : replied + ' of ' + n + ' ' + many + ' replied'));
    head.append(el('small', '', ['Sent ' + day(q.sent), q.rooms.length ? q.rooms.join(', ') : '', chosen ? '' : 'Open until ' + day(q.expires)].filter(Boolean).join(' · ')));
    card.append(head);
    for (const k of chosen ? [chosen] : q.picks) {
      const line = el('div', 'reqline'), text = el('span');
      text.append(el('em', '', nameOf(k)));
      text.append(el('small', '', k.lapsed ? 'Did not pick up your job in time' : k.answer === 'accept' ? 'Will do it at the estimate' : k.answer === 'counter' ? 'Would do it for' : k.answer === 'visit' ? 'Needs to see it first'
        : k.google ? 'Not on HueQuote yet. We are reaching out to them for you.' : 'No reply yet'));
      if (k.note && !k.lapsed) text.append(el('small', '', '“' + (k.note.length > 160 ? k.note.slice(0, 157).trim() + '…' : k.note) + '”'));
      if (chosen && q.waiting) text.append(el('small', '', 'They have been told and will contact you.'));
      line.append(text);
      if (k.answer && k.price && !k.lapsed) line.append(el('b', '', money(k.price)));
      card.append(line);
    }
    const go = el('a', 'chip main reqgo', chosen ? (q.waiting ? 'See where it stands' : 'See how to reach them') : replied ? 'Compare and choose' : 'Open the request');
    go.href = 'status.html#' + q.token; go.target = '_blank'; go.rel = 'noopener';      // in its own tab: a room that is open stays as it is
    card.append(go);
    return card;
  }
  function requestsOf(list, props) {
    const box = document.createElement('section'); box.className = 'reqs';
    for (const q of list) box.append(requestCard(q));
    for (const q of props || []) box.append(proposalCard(q));
    return box;
  }
  // ---- a proposal a business sent its own customer (V55): who it is for, what it came to, whether the link was
  //      opened, and the ways to it. Withdrawn, its link says so and its pictures are gone from the server.
  const linkOf = (q) => new URL('proposal.html#' + q.token, location.href).href;
  const MARKS = !!$('dash');      // won or lost, and the dashboard that counts them (V56; a page from before it shows the card as it was)
  const tell = (text) => { if ($('acctPop').hidden) flash(text, 7000); else note('mineMsg', text); };      // a card is also on the dashboard, where My projects' own line is out of sight
  const redraw = () => { if (!$('acctPop').hidden && !$('acctMine').hidden) list(); if (typeof proHook !== 'undefined' && proHook && proHook.dash) proHook.dash(); };
  async function markProposal(token, how, btn) {      // how it ended, as the business says: 'won', 'lost', or null to take the mark back
    const q = proposals.find((x) => x.token === token); if (!q) return;
    if (btn) btn.disabled = true;
    try { Object.assign(q, (await api('/proposals/' + token + '/outcome', { outcome: how })).proposal); redraw(); }
    catch (e) { if (btn) btn.disabled = false; tell(e.message); }
  }
  function proposalCard(q) {
    const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text) e.textContent = text; return e; };
    const gone = q.state === 'withdrawn', done = MARKS && (q.outcome === 'won' || q.outcome === 'lost'), seen = !q.opens ? 'never opened' : q.opens === 1 ? 'opened once' : 'opened ' + q.opens + ' times';
    const card = el('div', 'req prop' + (gone ? ' gone' : '') + (done ? ' ' + q.outcome : '')), head = el('div', 'reqhead'), line = el('div', 'reqline'), text = el('span');
    card.dataset.token = q.token;
    head.append(el('strong', '', 'Proposal for ' + q.customer));
    head.append(el('small', '', ['Made ' + day(q.made), q.rooms.join(', '), gone ? '' : q.good ? 'Price good until ' + day(q.good_until) : 'Price was good until ' + day(q.good_until)].filter(Boolean).join(' · ')));
    text.append(el('em', '', gone ? 'Withdrawn' : done ? (q.outcome === 'won' ? 'Won' : 'Lost') : !q.opens ? 'Not opened yet' : q.opens === 1 ? 'Opened once' : 'Opened ' + q.opens + ' times'));
    text.append(el('small', '', gone ? 'Its link says it was withdrawn.' + (done ? ' Marked ' + q.outcome + ' on ' + day(q.decided) + '.' : '') : done ? 'Marked on ' + day(q.decided) + ', ' + seen
      : !q.opens ? 'Send your customer the link.' : q.opens === 1 ? 'On ' + day(q.opened) : 'First on ' + day(q.opened) + ', last on ' + day(q.last_open)));
    line.append(text, el('b', '', money(q.total))); card.append(head, line);
    if (gone) return card;
    const acts = el('div', 'reqacts'), go = el('a', 'chip main reqgo', 'Open it'), copy = el('button', 'chip', 'Copy the link'), back = el('button', 'chip', 'Withdraw');
    go.href = linkOf(q); go.target = '_blank'; go.rel = 'noopener'; copy.type = back.type = 'button';
    copy.onclick = async () => { try { await navigator.clipboard.writeText(linkOf(q)); flash('The link is copied.'); } catch (e) { tell(linkOf(q)); } };
    back.onclick = async () => {
      if (armed !== q.token) { armed = q.token; back.textContent = 'Tap again to withdraw it'; setTimeout(() => { if (armed === q.token) { armed = 0; back.textContent = 'Withdraw'; } }, 4000); return; }
      armed = 0;
      try { Object.assign(q, (await api('/proposals/' + q.token + '/withdraw')).proposal); redraw(); } catch (e) { tell(e.message); }
    };
    acts.append(go, copy, back); card.append(acts);
    if (MARKS) {      // how it ended: the business's own note. The customer's page does not change.
      const row = el('div', 'reqmark'), chip = (label, how) => { const b = el('button', 'chip', label); b.type = 'button'; b.onclick = () => markProposal(q.token, how, b); row.append(b); };
      row.append(el('span', '', done ? (q.outcome === 'won' ? 'You got this job.' : 'This one went elsewhere.') : 'Did you get the job?'));
      if (done) chip('Undo', null); else { chip('Won', 'won'); chip('Lost', 'lost'); }
      card.append(row);
    }
    return card;
  }
  function list() {
    $('acctWho').textContent = 'Signed in as ' + user.email + '.';
    $('projNone').hidden = projects.length > 0; $('delForm').hidden = true; note('mineMsg', '');
    $('codeAsk').hidden = !(projects.some((p) => p.room) && $('code').value.trim().length < 24) || !!(free && free.on);      // a room opened on a new visit has no access code yet (none is needed once free use is on)
    $('acctFree').hidden = true; if (PAY) $('acctMoreRow').hidden = true; if (PLAN) $('acctPlan').hidden = true;
    if (free && free.on) allowance().then((f) => { if (f && f.who === 'account' && !$('acctMine').hidden) {
      const l = leftOf(f);      // once more can be bought (V58) the line says what is left, free and bought together, with the way to more beside it
      $('acctFree').textContent = sells() ? 'You have ' + some(l.pictures, 'AI picture') + ' and ' + some(l.rooms, 'room') + ' left.' : 'Free use so far: ' + used(f.rooms, 'room', 'rooms') + ' and ' + used(f.pictures, 'AI picture', 'AI pictures') + '.';
      $('acctFree').hidden = false; if (PAY) $('acctMoreRow').hidden = !sells();
      if (PLAN) {      // the monthly plan, if they are on it: what is left of this month's, when it renews or ends, and the way to Stripe's page for it
        const m = sells() ? f.plan : null; $('acctPlan').hidden = !m; $('acctManage').hidden = !m;
        if (m) $('acctPlan').textContent = m.state === 'late' ? 'Monthly plan: the last payment did not go through, so this month’s are on hold. Manage plan is where to fix it.'
          : 'Monthly plan: ' + m.pictures[0] + ' of ' + some(m.pictures[1], 'AI picture') + ' and ' + m.rooms[0] + ' of ' + some(m.rooms[1], 'room') + ' left this month. ' + (m.ending ? 'Ends ' : 'Renews ') + day(m.until) + '.';
      }
    } });
    $('projList').replaceChildren(...projects.map((p) => {
      const row = document.createElement('div'), pic = document.createElement(p.thumb ? 'img' : 'span'), body = document.createElement('div'), name = document.createElement('input'), sub = document.createElement('small'), del = document.createElement('button');
      row.className = 'proj'; row.dataset.id = p.id; pic.className = 'pic'; if (p.thumb) { pic.src = p.thumb; pic.alt = ''; }
      name.value = p.name; name.maxLength = 80; name.setAttribute('aria-label', 'Project name'); name.className = 'projname';
      name.onchange = async () => {
        const text = name.value.trim(); if (!text) { name.value = p.name; return; }
        try { Object.assign(p, (await api('/projects/' + p.id, { name: text })).project); name.value = p.name; note('mineMsg', ''); } catch (e) { name.value = p.name; note('mineMsg', e.message); }
      };
      name.onkeydown = (e) => { if (e.key === 'Enter') name.blur(); };
      const s = p.summary || {}, its = p.rooms || [], many = its.length > 1, first = its.find((r) => r.whole);
      sub.textContent = (many ? [its.length + ' rooms', 'Saved ' + when(p.updated)]
                              : [s.colors, s.range ? (s.range[0] === s.range[1] ? money(s.range[0]) : money(s.range[0]) + ' to ' + money(s.range[1])) : '', 'Saved ' + when(p.updated), p.room ? '' : 'Picture only']).filter(Boolean).join(' · ');
      const acts = document.createElement('span'), go = document.createElement('button'); acts.className = 'chips';
      go.type = 'button'; go.className = 'chip main'; go.textContent = 'Open'; go.onclick = () => enter(p, first, 'list', go);
      del.type = 'button'; del.className = 'chip'; del.textContent = 'Delete';
      del.onclick = async () => {
        if (armed !== p.id) { armed = p.id; del.textContent = many ? 'Tap again to delete all ' + its.length + ' rooms' : 'Tap again to delete'; setTimeout(() => { if (armed === p.id) { armed = 0; del.textContent = 'Delete'; } }, 4000); return; }
        armed = 0;
        try {
          await api('/projects/' + p.id + '/delete'); projects = projects.filter((q) => q.id !== p.id);
          for (const q of requests) if (q.project === p.id) q.project = null;      // its requests stand, in no project
          for (const q of proposals) if (q.project === p.id) q.project = null;     // and so do its proposals
          if (saved && saved.id === p.id) saved = null;
          if (local.into === p.id) local.into = 0;
          list(); rooms();
        } catch (e) { note('mineMsg', e.message); }
      };
      body.append(name, sub);
      if (many) {      // a project with several rooms: each by name, to open that one
        const line = document.createElement('span'); line.className = 'rooms';
        for (const r of its) line.append(chip(r.name, r.whole ? '' : 'off', null, r.whole ? 'Open ' + r.name : r.name + ', not saved whole', (e) => (r.whole ? enter(p, r, 'list', e.currentTarget) : note('mineMsg', '“' + r.name + '” was not saved whole, so it cannot be opened.'))));
        body.append(line);
      }
      if (first) acts.append(go);
      acts.append(del); body.append(acts); row.append(pic, body);
      const sent = $('reqLoose') ? requests.filter((q) => q.project === p.id) : [];      // (a page from before V52 has no place for them)
      const props = $('propPop') ? proposals.filter((q) => q.project === p.id) : [];           // (nor has one from before V55 for proposals)
      if (sent.length || props.length) row.append(requestsOf(sent, props));
      return row;
    }));
    if ($('reqLoose')) {      // a request sent from a room that is in no project, or whose project was deleted since
      const loose = requests.filter((q) => !projects.some((p) => p.id === q.project)), host = $('reqLoose');
      const more = $('propPop') ? proposals.filter((q) => !projects.some((p) => p.id === q.project)) : [];      // a proposal outlives its project: the customer still has the link
      host.replaceChildren(); host.hidden = !loose.length && !more.length;
      if (loose.length) {
        const h = document.createElement('h4'), why = document.createElement('small'); h.textContent = loose.length === 1 ? 'One more request' : 'More requests'; why.textContent = 'Sent from a room that is not in a project now.';
        host.append(h, why, requestsOf(loose));
      }
      if (more.length) {
        const h = document.createElement('h4'), why = document.createElement('small'); h.textContent = more.length === 1 ? 'One more proposal' : 'More proposals'; why.textContent = 'From a project that was deleted since. The link still works until you withdraw it.';
        host.append(h, why, requestsOf([], more));
      }
    }
  }
  // A one-room request that was just sent while signed in is tied to the account, and to the project its room is in, so
  // its replies show in My projects. The page moves on to the request's own page either way: this is given a moment, no more.
  async function claim(link) {
    if (!user || !(token() || mem)) return;
    try {
      await Promise.race([new Promise((done) => setTimeout(done, 2500)),
        fetch(API + '/api/account/requests', { method: 'POST', keepalive: true, headers: { 'Content-Type': 'application/json', 'X-Account': token() || mem }, body: JSON.stringify({ token: link, room: kept() ? saved.room : null }) })]);
    } catch (e) { /* the request went out all the same */ }
  }
  if (typeof sentHook !== 'undefined') sentHook = claim;      // (a page from before V52 has no such hook: its one-room request is in no account, as before)

  // ---- the pop-up
  function open(then, words) {
    if (!cfg.ready) return;
    after = typeof then === 'function' ? then : null; asked = after && words ? words : null;
    note('acctMsg', ''); $('acctWhy').textContent = asked ? asked.why : 'Keep your rooms and come back to them on any phone or computer.'; $('acctPop').hidden = false; document.documentElement.classList.add('popping'); $('acctBox').scrollTop = 0; $('acctBox').focus({ preventScroll: true });
    state(user ? 'mine' : 'in');
    if (!user) showGoogle();
    else refresh().catch(() => {});
  }
  // What the account holds, read again from the server.
  async function refresh(quiet) {
    const d = await api('/me', null, 'GET');
    user = d.user; projects = d.projects.map(tidy); requests = d.requests || []; proposals = d.proposals || []; listing = d.listing || null; leads = d.leads || []; hasLogo = !!d.logo;
    if (!quiet) render();
  }
  function close() {
    if ($('acctPop').hidden) return;
    $('acctPop').hidden = true; $('acctKind').hidden = true; after = null; asked = null; document.documentElement.classList.remove('popping');
  }
  function signedIn() {      // after Google, or after the one question a new account is asked
    const then = after; after = null;
    render();
    if (then) { close(); then(); } else state('mine');
  }

  // ---- Google
  function loadGoogle() {
    if (!gsi) gsi = new Promise((ok, no) => {
      const s = document.createElement('script'); s.src = 'https://accounts.google.com/gsi/client'; s.async = true;
      s.onload = ok; s.onerror = () => { gsi = null; s.remove(); no(Error('Google sign-in could not load. Check your connection and try again.')); };
      document.head.append(s);
    });
    return gsi;
  }
  async function showGoogle() {
    try {
      await loadGoogle();
      google.accounts.id.initialize({ client_id: cfg.google_client_id, callback: withGoogle, auto_select: false, ux_mode: 'popup' });
      $('googleBtn').replaceChildren();
      google.accounts.id.renderButton($('googleBtn'), { theme: 'outline', size: 'large', shape: 'pill', text: 'continue_with', logo_alignment: 'center', width: Math.max(220, Math.min(360, $('acctBox').clientWidth - 40)) });
    } catch (e) { note('acctMsg', e.message); }
  }
  async function withGoogle(reply) {      // Google hands the page a signed note; the server checks it and answers with a session
    note('acctMsg', '');
    try {
      const d = await api('/google', { credential: reply && reply.credential });
      keep(d.session); if (!token()) mem = d.session;
      user = d.user; projects = d.projects.map(tidy); requests = d.requests || []; proposals = d.proposals || []; listing = d.listing || null; leads = d.leads || []; hasLogo = !!d.logo;
      if (d.new) { render(); return state('kind'); }
      signedIn();
    } catch (e) { note('acctMsg', e.message); }
  }

  // ---- which room is open, and where it belongs
  const kept = () => !!(saved && S.raw && saved.of === S.raw);                       // the room that is open is in a project
  const proj = (id) => projects.find((p) => p.id === id) || null;
  const home = () => (kept() ? proj(saved.id) : local.into ? proj(local.into) : null);      // the project the open room is in, or will join
  function put(project) { projects = [tidy(project)].concat(projects.filter((q) => q.id !== project.id)); }

  // The parts of rooms opened in this visit are held, so going back to one is quick. Three rooms at most: a phone
  // has only so much memory.
  const cache = new Map(), recent = [];
  // What the price of a room is worked out from (its colors, floor, size and answers) is held for every room of the
  // visit: it is small, and the price screen needs it for rooms that are not open.
  const lean = new Map(), asking4 = new Set();
  const slim = (idx) => ({ state: idx.state || {}, scan: idx.scan || null, surfaces: Array.isArray(idx.surfaces) ? idx.surfaces : null,
                           send: Array.isArray(idx.parts) && idx.parts.includes('look'),      // V51: the picture a request goes out with is kept with it
                           baked: (idx.versions || []).some((m) => m.on && m.baked), moved: Array.isArray(idx.things) && idx.things.length > 0 });      // its picture is an AI picture; its furniture was rearranged
  function hold(rid, name, body) {
    if (name === 'index') lean.set(rid, slim(body));
    cache.set(rid + '/' + name, body);
    const i = recent.indexOf(rid); if (i >= 0) recent.splice(i, 1); recent.push(rid);
    while (recent.length > 3) letGo(recent[0]);
  }
  function letGo(rid) { const i = recent.indexOf(rid); if (i >= 0) recent.splice(i, 1); for (const k of [...cache.keys()]) if (k.startsWith(rid + '/')) cache.delete(k); }
  function forgetRoom(rid) { letGo(rid); lean.delete(rid); }
  async function getPart(rid, name) {
    if (cache.has(rid + '/' + name)) return cache.get(rid + '/' + name);
    const d = await api('/rooms/' + rid + '/parts/' + name, null, 'GET'); hold(rid, name, d); return d;
  }
  async function putPart(rid, name, body) { await api('/rooms/' + rid + '/parts/' + name, body); hold(rid, name, body); }

  // Everything about the open room that is kept, as one line of text: when it differs from the line at the last save,
  // the room has changed and is kept again.
  const sprites = new WeakMap(); let spriteN = 0;
  const spriteId = (c) => { if (!sprites.has(c)) sprites.set(c, { n: ++spriteN, url: '' }); return sprites.get(c).n; };
  function mark() {
    const pic = S.pic;
    return JSON.stringify([pic.id, V.length, S.paint, S.floorKey, S.floorOpt, Math.round(S.turn * 1000), S.turnSet, S.asked, S.spec, S.staged, S.ans, S.pro || null, !!(S.raw && S.raw.empty), pic.emptied, !!S.scan && typeof S.scan === 'object',
      pic.things.map((t) => [t.copy ? 'c' + (t.source || t).id : t.id, t.ax, t.ay, t.grow, t.flip, t.hidden, t.moved, t.sprite === t.cutout ? 0 : spriteId(t.sprite), t.fit])]);
  }
  const unsettled = () => !!S.pic && (S.pic.emptying === 'running' || S.scan === 'running');      // the AI is still drawing the room without its furniture, or reading its size
  async function settle(say) {
    if (unsettled() && say) flash(say, 95000);
    for (let t = 0; t < 90000 && unsettled(); t += 500) await sleep(500);
  }

  // ---- one price for the project. Two of the questions are about the whole job and are asked once: who buys the
  //      paint, and whether stairs get the new floor. Their answers are kept with the project (its "job") and worked
  //      into each room's own answers, so a room does not ask them again. The stairs are counted once, with the room
  //      where they were said. The old floor and the furniture are asked for each room.
  const same = (a, b) => JSON.stringify(Object.entries(a || {}).sort()) === JSON.stringify(Object.entries(b || {}).sort());
  function effective(ans, job, rid) {      // a room's answers with the job's worked in
    const a = Object.assign({}, ans), j = job || {};
    if (j.supply !== undefined) a.supply = j.supply;
    if (j.stairs === undefined) { if (j.seen) delete a.stairs; }                     // not said yet for this job (or the room they were counted with is gone): it is asked
    else a.stairs = +j.stairs && j.stairsRoom !== rid ? '0' : String(j.stairs);      // counted with another room: none here
    return a;
  }
  function capture(job, ans, rid, asks) {      // what the answers given in a room say about the whole job
    const j = Object.assign({}, job, { seen: 1 });      // seen: this job's answers are kept here from now on, not in each room
    if (asks.includes('supply') && ans.supply) j.supply = ans.supply;
    if (asks.includes('stairs')) {
      if (ans.stairs === undefined) { /* not answered here yet */ }
      else if (+ans.stairs) { j.stairs = String(ans.stairs); j.stairsRoom = rid; }
      else if (!+j.stairs || j.stairsRoom === rid) { j.stairs = '0'; delete j.stairsRoom; }
    } else if (j.stairsRoom === rid) { delete j.stairs; delete j.stairsRoom; }      // this room gets no new floor any more: the stairs are asked about again where one does
    return j;
  }
  // A room that is not open, priced from what is kept of it. The page's own sums do it: its colors, floor, size and
  // answers stand in for the open room's for the length of one call, and are put back.
  function standIn(k, ans, work) {
    const st = k.state || {}, was = { pic: S.pic, paint: S.paint, floorKey: S.floorKey, floorOpt: S.floorOpt, spec: S.spec, ans: S.ans, scan: S.scan, pro: S.pro };
    try {
      Object.assign(S, { pic: { surfaces: k.surfaces || [1, 2, 3, 4, 5, 6] }, paint: st.paint || {}, floorKey: st.floorKey || '', floorOpt: st.floorOpt || was.floorOpt,
                         spec: st.spec || { colors: {}, floor: '', floorOpt: null }, ans, scan: k.scan, pro: pro() ? proHook.clean(st.pro) : null });
      return work();
    } finally { Object.assign(S, was); }
  }
  function priceOf(k, ans) {
    return standIn(k, ans, () => { const p = priced(), asks = asking(); return { total: own(p), any: !!(p.paint || p.floor), open: asks.filter((q) => !ans[q]).length, trade: tradeOf(p) }; });
  }
  // A business account (V54, pro.js) has a price of its own, one number, where a home account has an estimate, a range.
  const pro = () => typeof proHook !== 'undefined' && !!proHook && proHook.on();
  const own = (p) => { if (!pro()) return p.total.slice(); const t = proHook.total(p); return [t, t]; };
  const span = (r) => (r[0] === r[1] ? money(r[0]) : money(r[0]) + ' – ' + money(r[1]));
  // Its job file for a request to pros, put together by the page's own jobFile, as the open room's is.
  const jobOf = (k, ans) => standIn(k, ans, () => jobFile(priced(), k.baked, k.baked || k.moved));
  // Every room of the open project, as the price screen lists it and as a request would take it: what it could cost,
  // which kind of pro it needs and, when it has no price yet or cannot go, why. The open room is read as it stands;
  // the others from what is kept of them.
  function survey() {
    const p = kept() ? proj(saved.id) : null;
    if (!p) return [];
    const job = capture(p.job || {}, S.ans, saved.room, asking());
    return p.rooms.map((r) => {
      const here = r.id === saved.room, k = lean.get(r.id), row = { r, here, k, range: null, words: '', trade: '', can: false, ans: null };
      if (here) { const mine = priced(); if (mine.paint || mine.floor) { row.range = own(mine); row.trade = tradeOf(mine); row.can = true; } else row.words = 'Nothing picked yet'; }
      else if (!r.whole) row.words = 'Not saved yet';
      else if (!k) { row.words = 'Adding it up…'; fetchLean(r.id); }
      else if (k.failed) row.words = 'Could not be read';
      else {
        const ans = effective(k.state.ans, job, r.id), x = priceOf(k, ans);
        if (!x.any) row.words = 'Nothing picked yet'; else if (x.open) row.words = 'Not priced yet';
        else { row.range = x.total; row.trade = x.trade; row.ans = ans; row.can = !!k.send; }      // (kept before V51, it has a price but no picture to send until it is opened once)
      }
      return row;
    });
  }
  // Under the price of the room that is open: every room of the project with what it could cost, and the total.
  function projectPrice() {
    const box = $('projPrice'), p = kept() ? proj(saved.id) : null, on = !!p && p.rooms.length > 1 && S.step === 'price';
    const me = p && p.rooms.find((r) => r.id === saved.room);
    const mine = pro();
    $('priceTitle').textContent = (mine ? 'Your price for ' : 'Price for ') + (p && p.rooms.length > 1 && me ? me.name : 'this look');
    box.hidden = !on; if (!on) return;
    const host = $('projLines'), sum = [0, 0]; let done = 0;
    host.replaceChildren();
    for (const { r, here, range, words } of survey()) {
      const row = document.createElement(here || !r.whole ? 'div' : 'button'), a = document.createElement('div'), sub = document.createElement('small');
      row.className = 'priceline roomline' + (here ? ' here' : '') + (!here && !r.whole ? ' off' : ''); a.textContent = r.name; if (here) { sub.textContent = 'This room'; a.append(sub); }
      const b = document.createElement(range ? 'b' : 'span'); if (!range) b.className = 'wait';
      b.textContent = range ? span(range) : words; row.append(a, b);
      if (row.tagName === 'BUTTON') { row.type = 'button'; row.setAttribute('aria-label', r.name + ': ' + b.textContent + '. Open its price.'); row.onclick = () => enter(p, r, 'price'); }
      if (range) { sum[0] += range[0]; sum[1] += range[1]; done++; }
      host.append(row);
    }
    const total = document.createElement('div'), t = document.createElement('div'), ts = document.createElement('small'), tb = document.createElement('b'), all = done === p.rooms.length;
    const least = mine && all ? proHook.least() : 0, raised = least > sum[0];      // the smallest job a pro takes is a matter for the whole project, once every room has its price
    if (raised) sum[0] = sum[1] = least;
    total.className = 'priceline total'; t.textContent = all ? 'Project total' : 'Total so far'; ts.textContent = raised ? p.rooms.length + ' rooms, at the smallest job you take' : all ? p.rooms.length + ' rooms' : done + ' of ' + p.rooms.length + ' rooms priced'; t.append(ts);
    tb.textContent = done ? span(sum) : '–'; total.append(t, tb); host.append(total);
    $('projNote').textContent = (all ? '' : 'Tap a room to price it. ') + (mine ? '' : $('sendPop') ? 'One request to pros can cover every room that has a price.' : 'For now a request to pros covers the room that is open.');      // (a page from before V51 sends one room)
    if ($('sendPop') && !$('sendPop').hidden) renderSend();      // a room's sums came in while the rooms of a request were being chosen
  }
  // ---- one request to pros for the whole project (V51). On the price screen of a project with several rooms, the
  //      button under the price asks which rooms go, then the page's own steps follow: zip code, pros, where a reply
  //      should go. Every room that has a price and its pictures is ticked to start with. The kind of pro is the one
  //      the rooms need together: all paint, painters; all floors, flooring companies; any mix, a general contractor.
  //      The pictures are not sent again: the server takes the ones kept with each room.
  const skip = new Set();      // rooms left out by hand in this visit
  const going = () => survey().filter((row) => row.can && !skip.has(row.r.id));
  const tradeFor = (rows) => !rows.length ? '' : rows.every((row) => row.trade === rows[0].trade) ? rows[0].trade : 'general';
  const wholeProject = () => { const p = kept() ? proj(saved.id) : null; return !!p && p.rooms.length > 1; };
  function closeSend() {
    if ($('sendPop').hidden) return;
    $('sendPop').hidden = true; document.documentElement.classList.remove('popping');
  }
  function renderSend() {
    const p = proj(saved.id), rows = survey(), go = rows.filter((row) => row.can && !skip.has(row.r.id)), host = $('sendList'), sum = [0, 0];
    const trade = tradeFor(go), names = TRADE[trade || 'painter'];
    host.replaceChildren();
    for (const row of rows) {
      const { r, here, range, can } = row, on = can && !skip.has(r.id), opens = !can && !here && r.whole && !(row.k && row.k.failed) && !!row.k;      // it can be opened to give it what it lacks
      const b = document.createElement('button'), mark = document.createElement('i'), text = document.createElement('span'), title = document.createElement('strong'), sub = document.createElement('small');
      b.type = 'button'; b.className = 'pickrow' + (can ? '' : ' off'); mark.textContent = '✓'; title.textContent = r.name;
      if (range) { const amt = document.createElement('span'); amt.className = 'amount'; amt.textContent = money(range[0]) + ' – ' + money(range[1]); title.prepend(amt); }
      sub.textContent = can ? (here ? 'This room' : '') : (range ? 'Open it once so its picture can be sent' : row.words) + (opens ? ' · Open it' : '');
      text.append(title); if (sub.textContent) text.append(sub); b.append(mark, text);
      if (can) { b.setAttribute('aria-pressed', String(on)); b.onclick = () => { if (skip.has(r.id)) skip.delete(r.id); else skip.add(r.id); renderSend(); renderPrice(); }; }
      else if (opens) { b.setAttribute('aria-label', r.name + ': ' + sub.textContent); b.onclick = () => { closeSend(); enter(p, r, 'price'); }; }
      else b.disabled = true;
      if (on) { sum[0] += range[0]; sum[1] += range[1]; }
      host.append(b);
    }
    const n = go.length, left = rows.length - n;
    $('sendCount').textContent = n + ' of ' + rows.length + ' rooms';
    $('sendSum').textContent = n ? money(sum[0]) + ' – ' + money(sum[1]) : '–';
    $('sendNote').textContent = (n ? (n === 1 ? 'This room goes' : 'These rooms go') + ' to ' + names[1] + '. ' + (trade === 'general' && go.some((row) => row.trade !== 'general') ? 'Paint and new floors in one project go to one company that does both. ' : '') : '')
      + (left ? 'A room left out stays in your project.' : '');
    $('sendNext').disabled = !n; $('sendNext').textContent = n ? 'Continue with ' + (n === 1 ? '1 room' : n + ' rooms') : 'Tick a room to send';
  }
  function startSend() {
    if (!wholeProject() || working || !$('sendPop').hidden) return;
    note('sendMsg', ''); renderSend();
    $('sendPop').hidden = false; document.documentElement.classList.add('popping'); $('sendBox').scrollTop = 0; $('sendBox').focus({ preventScroll: true });
  }
  if ($('sendPop')) {      // (a page from before V51 that a browser still holds has no such step: it sends one room, as it always did)
    $('sendClose').onclick = closeSend;
    $('sendPop').onclick = (e) => { if (e.target === $('sendPop')) closeSend(); };
    $('sendNext').onclick = () => { if (!going().length) return; closeSend(); toPros(); };
  }
  // Send it. The open room is kept first, so the picture and the sums the server holds for it are today's. Both keys go
  // with the request: who is signed in, and the access code while the preview is private.
  async function sendProject(who) {
    const p = proj(saved.id);
    await settle();
    if (mark() !== saved.mark || !(lean.get(saved.room) || {}).send) { const r = await store(); if (r.why || !r.whole) throw Error('This room could not be saved, so the project cannot be sent yet' + (r.why ? ': ' + r.why : '.')); }
    const rows = going();
    if (!rows.length) throw Error('Tick at least one room to send.');
    const body = Object.assign({}, who, { rooms: rows.map((row) => ({ id: row.r.id, job: row.here ? jobFile(priced(), S.pic.baked, rearrangedNow()) : jobOf(row.k, row.ans) })) });
    let res, d = {};
    try {
      res = await fetch(API + '/api/account/projects/' + p.id + '/request', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Account': token() || mem, 'Authorization': 'Bearer ' + $('code').value.trim() },
        body: JSON.stringify(body), signal: AbortSignal.timeout(60000) });
      d = await res.json();
    } catch (e) { throw Error('That did not go through. Check your connection and try again.'); }
    if (res.ok) return d;
    const mine = res.status === 401 && d.error === 'Sign in first';
    if (mine) { keep(''); mem = ''; user = null; projects = []; requests = []; proposals = []; listing = null; leads = []; hasLogo = false; render(); }      // the session has run out
    throw Object.assign(Error(mine ? 'Sign in again to send your project.' : res.status === 401 ? 'That access code was not accepted.' : d.error || 'That did not work. Try again.'), { status: res.status });
  }
  async function fetchLean(rid) {      // a room not opened in this visit: the small part of it the price needs
    if (asking4.has(rid)) return; asking4.add(rid);
    try { lean.set(rid, slim(await api('/rooms/' + rid + '/parts/index', null, 'GET'))); } catch (e) { lean.set(rid, { failed: true, state: {} }); }
    asking4.delete(rid);
    if (S.step === 'price' && S.pic) renderPrice();
  }

  // ---- the whole room, kept in parts so it can be opened again exactly as it was without asking the AI for anything:
  //      the photo and each AI picture of the visit with their outlines (as the Versions list holds them), the
  //      furniture-free picture, and an index: which picture was the room, the colors and floor waiting on it, where
  //      each piece of furniture was put, and what was answered for its price.
  const dataUrl = async (url) => {
    if (typeof url !== 'string' || !url.startsWith('blob:')) return url;
    const blob = await (await fetch(url)).blob();
    return await new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = () => no(Error('That picture could not be read')); r.readAsDataURL(blob); });
  };
  const jpeg = (img) => { const c = document.createElement('canvas'); c.width = img.naturalWidth || img.width; c.height = img.naturalHeight || img.height; c.getContext('2d').drawImage(img, 0, 0); return c.toDataURL('image/jpeg', 0.9); };
  const canvasOf = async (url) => { const im = await loadImage(url), c = document.createElement('canvas'); c.width = im.naturalWidth; c.height = im.naturalHeight; c.getContext('2d').drawImage(im, 0, 0); return c; };
  // Furniture that was moved, resized, flipped, turned, copied or taken out and not made real: where each piece is now.
  function furnished() {
    const out = { staged: !!S.staged, moved: [], copies: [] };
    const shape = (c) => { spriteId(c); const s = sprites.get(c); if (!s.url) s.url = c.toDataURL('image/png'); return s.url; };      // a piece seen from its 3D model
    for (const t of S.pic.things) {
      const turned = t.sprite !== t.cutout, at = { ax: t.ax, ay: t.ay, grow: t.grow, flip: !!t.flip, hidden: !!t.hidden, fit: t.fit, sprite: turned ? shape(t.sprite) : '' };
      if (t.copy) out.copies.push(Object.assign(at, { of: (t.source || t).id, ax0: t.ax0, ay0: t.ay0, label: t.label }));
      else if (t.hidden || t.moved || t.grow !== 1 || t.flip || turned) out.moved.push(Object.assign(at, { id: t.id, moved: !!t.moved }));
    }
    return out;
  }
  // …and the same, put back on a picture that has just been read again: the list of things and where each one is, in
  // the shape restore() takes. It needs the room without its furniture; without it everything stays where it was read.
  async function refurnish(pic, f) {
    const own = pic.things.filter((t) => !t.copy), by = new Map(own.map((t) => [t.id, t])), at = new Map(own.map((t) => [t, [t, t.ax0, t.ay0, 1, false, false, false, t.cutout, 1]])), list = own.slice();
    if (!f || !pic.empty || !((f.moved || []).length || (f.copies || []).length)) return { list, props: list.map((t) => at.get(t)), staged: false };
    for (const m of f.moved || []) { const t = by.get(m.id); if (t) at.set(t, [t, m.ax, m.ay, m.grow, !!m.flip, !!m.hidden, !!m.moved, m.sprite ? await canvasOf(m.sprite) : t.cutout, m.fit]); }
    for (const c of f.copies || []) {
      const src = by.get(c.of); if (!src) continue;
      const t = Object.assign({}, src, { id: S.next++, copy: true, source: src, box: src.box.slice(), ax0: c.ax0, ay0: c.ay0, label: c.label });
      list.push(t); at.set(t, [t, c.ax, c.ay, c.grow, !!c.flip, !!c.hidden, true, c.sprite ? await canvasOf(c.sprite) : src.cutout, c.fit]);
    }
    return { list, props: list.map((t) => at.get(t)), staged: !!f.staged };
  }
  // The room without its furniture, for an AI picture that is the room, in the shape stageFrom() takes (as pack() does
  // for a picture's outlines). The first photo's is kept as the server sent it, in the part called empty.
  function packStage(pic) {
    const st = pic.empty, n = pic.w * pic.h, c = document.createElement('canvas'), x = c.getContext('2d'); c.width = pic.w; c.height = pic.h;
    const png = (fill) => { const im = new ImageData(pic.w, pic.h), d = im.data; for (let p = 0, k = 0; p < n; p++, k += 4) { fill(d, k, p); d[k + 3] = 255; } x.putImageData(im, 0, 0); return c.toDataURL('image/png'); };
    x.putImageData(st.px, 0, 0);
    return { photo: c.toDataURL('image/jpeg', 0.95), mask: png((d, k, p) => { d[k] = st.ids[p]; d[k + 1] = st.cover[p]; }), mask_format: 2, floor: png((d, k, p) => { d[k] = d[k + 1] = d[k + 2] = st.floor[p] ? 255 : 0; }) };
  }
  async function keepRoom() {
    if (S.sample || !S.raw) return false;                             // the sample room is not theirs to keep
    const rid = saved.room, parts = saved.parts, pic = S.pic, list = V.slice(0, 1).concat(V.slice(1).slice(-8)), meta = [];
    const there = (v) => !!v.uid && parts.has(v.uid);                 // the server holds this picture already
    for (let i = 0; i < 40 && V.some((v) => !v.only && !v.seg && !there(v)); i++) await sleep(100);      // a picture that has just become the room is still being packed
    for (const v of list) {
      if (!v.only && !v.seg && !there(v)) continue;                   // never packed. One the server holds stays in the room whether or not it has been fetched again in this visit.
      if (!v.uid) v.uid = 'p' + Math.random().toString(36).slice(2, 12);
      if (!there(v)) {
        await putPart(rid, v.uid, v.only ? { img: jpeg(v.img) } : { seg: Object.assign({}, v.seg, { photo: await dataUrl(v.seg.photo), mask: await dataUrl(v.seg.mask), floor: await dataUrl(v.seg.floor) }) });
        parts.add(v.uid);
      }
      meta.push({ part: v.uid, first: !!v.first, baked: !!v.baked, only: !!v.only, label: v.label || '', spec: v.spec || null, geom: v.geom || null, thumb: v.thumb.toDataURL('image/jpeg', 0.72), on: !v.only && v.id === pic.id });
    }
    const empty = S.raw.empty, names = meta.map((m) => m.part).concat(empty ? ['empty'] : []), cur = list.find((v) => !v.only && v.id === pic.id);
    if (empty && !parts.has('empty')) { await putPart(rid, 'empty', empty); parts.add('empty'); }
    let stage = '';
    if (cur && !cur.first && cur.uid && pic.emptied && pic.empty && pic.empty !== pic.room) {      // the room is an AI picture whose furniture can be moved: what is under the furniture is kept with it
      if (!(parts.has('stage') && saved.stage === cur.uid)) { await putPart(rid, 'stage', packStage(pic)); parts.add('stage'); saved.stage = cur.uid; }
      stage = cur.uid; names.push('stage');
    }
    // The two pictures a request to pros goes out with (V51): the room as it stands, and the photo it began as. A room
    // that is not open is sent with these, so they are kept up with it; the photo goes up once, the look when it changes.
    // Whether it changed is told by a short sum of the picture, kept in the index, so a new visit does not send it again.
    const shot = sendShots(!parts.has('before')), sum = sumOf(shot.painted);
    if (shot.before) { await putPart(rid, 'before', { img: shot.before }); parts.add('before'); }
    if (!parts.has('look') || saved.look !== sum) { await putPart(rid, 'look', { img: shot.painted }); parts.add('look'); saved.look = sum; }
    names.push('look', 'before');
    await putPart(rid, 'index', { v: 1, versions: meta, parts: names, look: sum, scan: S.scan && typeof S.scan === 'object' ? S.scan : null, stage, things: furnished(), surfaces: pic.surfaces.slice(),
      state: Object.assign({ paint: S.paint, floorKey: S.floorKey, floorOpt: S.floorOpt, turn: S.turn, turnSet: S.turnSet, asked: S.asked, spec: S.spec, ans: S.ans, pro: S.pro || null }, S.from ? { from: S.from } : {}) });      // pro: what a business account changed by hand in this room's price (V54); from: the proposal this room was opened from (V57)
    for (const n of [...parts]) if (!names.includes(n)) parts.delete(n);
    return true;
  }
  // The room as it stands and the photo it began as, at the size a pro is shown them.
  function sendShots(both) {
    const fit = (src) => {
      const k = Math.min(1, 1280 / Math.max(src.width, src.height)); if (k === 1) return src;
      const c = document.createElement('canvas'); c.width = Math.round(src.width * k); c.height = Math.round(src.height * k); c.getContext('2d').drawImage(src, 0, 0, c.width, c.height); return c;
    };
    const full = document.createElement('canvas'); full.width = S.pic.w; full.height = S.pic.h; draw(full.getContext('2d'), false);
    return { painted: fit(full).toDataURL('image/jpeg', 0.82), before: both ? fit(S.first).toDataURL('image/jpeg', 0.82) : '' };
  }
  function sumOf(text) {      // a short sum of a picture's text, to tell whether it is the one already kept
    let h = 2166136261;
    for (let i = 0; i < text.length; i++) { h ^= text.charCodeAt(i); h = Math.imul(h, 16777619); }
    return text.length + '.' + (h >>> 0).toString(36);
  }
  // The small picture and the few words the list shows for the room as it is now.
  function look() {
    const full = document.createElement('canvas'), small = document.createElement('canvas');
    full.width = S.pic.w; full.height = S.pic.h; draw(full.getContext('2d'), false);
    small.width = 480; small.height = Math.round(480 * S.pic.h / S.pic.w); small.getContext('2d').drawImage(full, 0, 0, small.width, small.height);
    const words = tags().map((g) => g.text).join(' · ').slice(0, 200), p = priced(), any = !!(p.paint || p.floor) && p.total[1] > 0, left = any ? asking().filter((a) => !S.ans[a]).length : 0;
    // The price goes in the list once it has been seen: a homeowner's while it is on the screen, as before; a business
    // account's own (one number) whenever the room has one, so its dashboard can add its projects up (V56).
    const r = any && (S.step === 'price' || (pro() && !left)) ? own(p) : null;
    return { thumb: small.toDataURL('image/jpeg', 0.8), summary: Object.assign({ rooms: 1, price: !any ? 'none' : left ? 'open' : 'set' }, words ? { colors: words } : {}, r ? { range: [Math.round(r[0]), Math.round(r[1])], trade: tradeOf(p) } : {}) };
  }
  // Keep the room that is open: again in its own place; or as one more room of the project it is joining; or as the
  // first room of a new project. Answers { again, whole, why }: whole, when the room itself is kept and can be opened
  // again; why, the reason when only its picture could be kept.
  async function store() {
    const of = S.raw || S.sample || S.pic, was = mark(), body = look(), again = !!(saved && saved.of === of);
    let d; tried = Date.now();
    try {
      d = again ? await api('/rooms/' + saved.room, body)
        : local.into ? await api('/projects/' + local.into + '/rooms', Object.assign({ name: local.name }, body))
        : await api('/projects', Object.assign({ name: S.from && S.from.by ? ('From ' + S.from.by).slice(0, 80) : 'My project, ' + new Date().toLocaleDateString(undefined, { month: 'short', day: 'numeric' }), room: local.name }, body));
    } catch (e) {
      if (e.status !== 404 || !(again || local.into)) throw e;
      if (again) saved = null;                                      // that room or project was deleted since: this one is kept as a new project
      local.into = 0; return store();
    }
    if (!again) saved = { id: d.project.id, room: local.into ? d.room : d.project.rooms[0].id, of, parts: new Set(), stage: '', mark: '' };
    put(d.project);
    if (S.raw) {      // what this room's answers say about the whole job is kept with the project
      const job = capture(d.project.job || {}, S.ans, saved.room, asking());
      if (!same(job, d.project.job)) put((await api('/projects/' + saved.id, { job })).project);      // (if this does not go through, neither does the save: it is tried again)
    }
    let whole = false, why = '';
    try { whole = await keepRoom(); } catch (e) { why = e.message; }
    if (whole) { const p = proj(saved.id), r = p && p.rooms.find((x) => x.id === saved.room); if (r) r.whole = true; if (p) p.room = true; }
    if (!why) saved.mark = was;
    return { again, whole, why };
  }
  // Save this room: the button.
  async function save() {
    if (!cfg.ready || !S.pic || $('stage').hidden) return;
    if (!user) return open(save);                                   // sign in first, then come straight back to this
    await idle(); working = true; flash('Saving…', 20000);
    try {
      const r = await store();
      flash(r.why ? 'Saved as a picture. The room itself could not be kept to open again: ' + r.why : r.again ? 'Saved again. My projects has the newest version.' : 'Saved to My projects.', r.why ? 7000 : 0);
    } catch (e) {
      working = false;
      if (e.status === 401) return open(save);
      flash(e.message, 7000);
    }
    working = false; rooms();
  }
  // Without being asked: a room that is in a project, or on its way into one, is kept when it has changed.
  async function quiet(tell) {
    if (working) return;
    working = true;
    try { const r = await store(); if (r.why && tell) flash('This room could not be kept in the project yet: ' + r.why, 7000); }
    catch (e) {
      if (e.status >= 400 && e.status < 500 && e.status !== 401 && !kept()) {      // a room too many, or the project is gone: it stays open as a room of its own
        const fresh = local.fresh; local.into = 0; local.fresh = false;
        flash(fresh ? 'This room is open, but its new project could not be saved: ' + e.message : 'This room could not join the project: ' + e.message, 8000);
      }
      else if (tell) flash('This room is not saved yet: ' + e.message, 7000);
    }
    working = false; rooms();
  }
  const calm = () => !!user && !!S.pic && !!S.raw && !S.busy && !S.drag && !$('stage').hidden && $('acctPop').hidden && $('roomPop').hidden && $('waitSheet').hidden;
  const due = () => (kept() ? mark() !== saved.mark : !!(local.into || local.fresh));
  setInterval(() => { if (every && !working && calm() && Date.now() - tried >= every && due()) quiet(); }, 1000);
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden' && every && !working && calm() && due()) quiet(); });      // the page is put away: what has changed is kept now
  // Before the kept room that is open gives way to another: what the AI is still doing for it is let finish, so it
  // comes back whole, and it is kept as it is now.
  async function leave(say) {
    if (!kept()) return;
    await settle(say);
    if (mark() !== saved.mark) { const r = await store(); if (r.why) throw Error(r.why); }
  }
  // Back, on the photo of a kept room: it is saved as it is now, and then left. False if it could not be saved.
  async function leaveNow() {
    await idle();
    if (!kept() || mark() === saved.mark) return true;
    working = true; flash('Saving…', 20000); let ok = true;
    try { const r = await store(); if (r.why) throw Error(r.why); note('flashMsg', ''); }
    catch (e) { ok = false; flash('This room could not be saved just now, so it stays open: ' + e.message, 8000); }
    working = false;
    return ok;
  }

  // ---- open a kept room: from My projects, or from the row of rooms
  // A kept room put back on the screen from its parts: the photo it began as, the other pictures of that visit, the one
  // that was the room, what is under its furniture, and where its colors, floor and furniture stood. get(name) reads a
  // part; how.open and how.listed are told when the photo is on the screen and when the list of pictures is whole;
  // how.quiet opens it without asking any AI for anything; how.picks puts other colors and floor in place of the kept ones.
  async function revive(get, idx, how) {
    const metas = idx.versions || [], m0 = metas.find((m) => m.first) || metas[0], has = idx.parts || [];
    if (!m0) throw Error('This room was not saved whole, so it cannot be opened.');
    const [first, empty] = await Promise.all([get(m0.part), has.includes('empty') ? get('empty').catch(() => null) : null]);
    S.photo = first.seg.photo;
    await openRoom(first.seg, false, { empty, scan: idx.scan, quiet: !!how.quiet });
    if (how.open) how.open();
    if (m0.geom) { Object.assign(S.pic, m0.geom); S.turn = S.pic.aim; }
    V[0].uid = m0.part;
    if (!V[0].seg) V[0].seg = first.seg;                              // the photo's outlines are in hand already: going back to it need not wait for them to be packed again
    let cur = null;
    for (const m of metas) if (m !== m0) {                           // the other pictures of that visit join the list
      const thumb = thumbOf(await loadImage(m.thumb));
      const v = m.only ? { id: 0, only: true, first: false, img: await loadImage((await get(m.part)).img), label: m.label, thumb, uid: m.part }
                       : { id: -(V.length + 1), baked: m.baked, first: false, only: false, label: m.label, thumb, seg: null, hold: null, spec: m.spec, geom: m.geom, uid: m.part };
      V.push(v); if (m.on && !m.only) cur = v;
    }
    if (how.listed) how.listed();
    const fetchSeg = (v) => get(v.uid).then((d) => { if (V.includes(v)) v.seg = d.seg; });
    if (cur) { await fetchSeg(cur); await goVersion(cur, 'That picture'); }      // the picture that was the room when it was saved
    for (const v of V) if (!v.only && !v.first && v !== cur) fetchSeg(v).catch(() => {});      // the rest arrive in the background
    const st = Object.assign({}, idx.state, how.picks), pic = S.pic;
    if (cur && idx.stage === cur.uid && has.includes('stage')) {      // an AI picture whose furniture could be moved: what is under the furniture comes back with it
      try { const d = await get('stage'); pic.empty = await stageFrom(d.photo, d.mask, true, d.floor, pic.w, pic.h); pic.emptied = true; pic.emptying = 'ready'; } catch (e) { /* it is asked for again on first need, as for a new picture */ }
    }
    const f = await refurnish(pic, cur || m0.on ? idx.things : null);      // the furniture where it was put, and the colors and floor that were waiting
    restore({ pic, list: f.list, props: f.props, paint: st.paint || {}, floorKey: st.floorKey || '', floorOpt: st.floorOpt || S.floorOpt,
              turn: typeof st.turn === 'number' ? st.turn : pic.aim, turnSet: !!st.turnSet, asked: st.asked || [], staged: f.staged, spec: st.spec || S.spec });
    return st;
  }
  async function enter(p, r, how, btn) {
    if (S.busy || !r) return false;
    await idle(); working = true; note('mineMsg', ''); rooms();
    const was = btn ? btn.textContent : ''; if (btn) btn.textContent = 'Opening…';
    let ok = false, swapped = false;
    try {
      try { await leave('Finishing this room first. About a minute.'); } catch (e) { throw Error('The room you are in could not be saved, so it stays open: ' + e.message); }
      if (how !== 'list') flash('Opening ' + r.name + '…', 20000);
      const idx = await getPart(r.id, 'index'), has = idx.parts || [];
      if ($('acctCode').value.trim()) { $('code').value = $('acctCode').value.trim(); $('code').dataset.typed = '1'; }      // for this visit only, as when a new room is made
      const st = await revive((name) => getPart(r.id, name), idx, {
        open: () => { swapped = true; },
        listed: () => { saved = { id: p.id, room: r.id, of: S.raw, parts: new Set(has), stage: idx.stage || '', mark: '', look: typeof idx.look === 'string' ? idx.look : '' }; } });
      S.ans = effective(st.ans, (proj(p.id) || p).job, r.id);          // what was answered for this room's price, and for the whole job, so it is not asked again
      S.pro = pro() ? proHook.clean(st.pro) : st.pro || null;          // what a business account changed by hand in its price (a page with no pro.js carries it along untouched)
      if (TRY) quoted(st.from);                                        // a room that came from a business's proposal stays one: no price and no pros on it here either (V57)
      const current = Array.isArray(idx.surfaces) && has.includes('look');      // kept before V48 (nothing to work its price out from) or before V51 (no picture to send): it is kept once more, with both
      S.target = 'walls'; H.length = 0; R.length = 0; renderAll();
      if (current) saved.mark = mark();
      close(); flash(how === 'list' ? 'Opened “' + (p.rooms.length > 1 ? r.name : p.name) + '”, as you saved it.' : r.name + ' is open, as you left it.');
      ok = true;
    } catch (e) {
      if (swapped) saved = null;      // it opened only in part: it is not kept from here, so what the server holds stays as it is
      if (how === 'list') note('mineMsg', e.message); else flash(e.message, 8000);
    }
    if (btn && btn.isConnected) btn.textContent = was;
    working = false; rooms();
    if (ok && how === 'price' && !$('priceBtn').disabled) $('priceBtn').click();      // asked for from the list of rooms under the price: on to this room's price, by way of any question it still has (a room with nothing picked stays on the room)
    return ok;
  }

  // ---- the row of rooms: the rooms of the project the open room is in, by name, and the way to add one
  function chip(text, cls, pressed, label, fn) {
    const b = document.createElement('button'), t = document.createElement('span'); b.type = 'button'; b.className = 'roomchip' + (cls ? ' ' + cls : ''); t.textContent = text; b.append(t);
    if (pressed !== null) b.setAttribute('aria-pressed', String(pressed));
    if (pressed) { const i = document.createElement('i'); i.textContent = '···'; i.setAttribute('aria-hidden', 'true'); b.append(i); }      // the room that is open: a tap renames or removes it
    if (label) b.setAttribute('aria-label', label);
    b.onclick = fn;
    return b;
  }
  function rooms() {
    if (S.raw !== seen) {      // another room is open now
      seen = S.raw; if (!kept()) local = next || { name: '', into: 0 }; next = null;
      const into = !kept() && local.into ? proj(local.into) : null;
      if (into && S.raw) S.ans = effective(S.ans, into.job, 0);      // a new room of a project: what was answered for the whole job is answered here too
    }
    const on = cfg.ready && !!S.pic && !!S.raw && !S.sample && !$('stage').hidden && S.step === 'design' && !S.from;      // (a room from a proposal stands by itself: no rooms are added to it here, V57)
    const wide = !narrow.matches, host = $(wide ? 'roomTabs' : 'roomRow'), other = $(wide ? 'roomRow' : 'roomTabs');
    if (!other.hidden || other.children.length) { other.hidden = true; other.replaceChildren(); other.dataset.sig = ''; }
    host.hidden = !on;
    if (!on) { host.replaceChildren(); host.dataset.sig = ''; return; }
    const p = home(), its = p ? p.rooms : [], here = kept() ? saved.room : 0, stuck = S.busy || working, mine = here ? '' : local.name || 'Room ' + (its.length + 1);
    const sig = JSON.stringify([here, mine, stuck, its.map((r) => [r.id, r.name, r.whole])]);
    if (host.dataset.sig === sig) return;
    const left = host.scrollLeft; host.dataset.sig = sig;
    const chips = its.map((r) => (r.id === here ? chip(r.name, '', true, r.name + ', the room that is open. Rename or remove it.', () => editRoom(p, r))
      : chip(r.name, r.whole ? '' : 'off', false, r.whole ? 'Open ' + r.name : r.name + ', not saved whole', () => (r.whole ? enter(p, r, 'row') : editRoom(p, r)))));
    if (!here) chips.push(chip(mine, '', true, mine + ', the room that is open. Rename it.', () => editRoom(null, null)));
    if (chips.length < MAX_ROOMS) chips.push(chip('+ Add a room', 'add', null, '', addRoom));
    for (const b of chips) b.disabled = stuck;
    host.replaceChildren(...chips); host.scrollLeft = left;
    const cur = host.querySelector('[aria-pressed=true]');
    if (cur) { const a = cur.getBoundingClientRect(), b = host.getBoundingClientRect(); if (a.right > b.right - 12 || a.left < b.left) host.scrollLeft += a.left - b.left - 24; }      // the room that is open is in sight
  }

  // ---- the pop-up for a room: add one, or rename or remove one
  function showRoom(title, why) {
    note('roomMsg', ''); $('roomTitle').textContent = title; $('roomWhy').textContent = why; $('roomWhy').hidden = !why;
    $('roomPop').classList.toggle('top', !!pop && pop.mode === 'edit');      // renaming: short, with a box to type in, so at the top of the screen where a phone's keyboard cannot cover it
    $('roomPop').hidden = false; document.documentElement.classList.add('popping'); $('roomBox').scrollTop = 0; $('roomBox').focus({ preventScroll: true });
  }
  function closeRoom() {
    if ($('roomPop').hidden) return;
    $('roomPop').hidden = true; pop = null; armed = 0; document.documentElement.classList.remove('popping');
  }
  const typedName = () => $('roomName').value.replace(/\s+/g, ' ').trim().slice(0, 60);
  function nameChips(taken) {      // common names, one tap each; a name the project already has gets a number
    $('roomNames').replaceChildren(...NAMES.map((n) => {
      const b = document.createElement('button'); b.type = 'button'; b.className = 'chip'; b.textContent = n;
      b.onclick = () => { let name = n; for (let i = 2; taken.includes(name.toLowerCase()); i++) name = n + ' ' + i; $('roomName').value = name; note('roomMsg', ''); };
      return b;
    }));
  }
  const fine = (text) => { const el = $('roomFine'); if (el) el.textContent = text; };      // the small print under the button (absent on a page from before V50)
  const gate = () => { $('roomGo').disabled = !(pop && pop.mode === 'add' && pop.photo && $('roomConsent').checked && (FREE_USE || $('code').value.trim().length >= 24)) || S.busy || working; };
  function editRoom(p, r) {
    if (S.busy || working) return;
    const its = p ? p.rooms : [], name = r ? r.name : local.name || 'Room ' + ((home() ? home().rooms.length : 0) + 1), here = !r || (kept() && saved.room === r.id);
    pop = { mode: 'edit', p, r };
    $('roomAdd').hidden = true; $('roomEdit').hidden = false; $('roomName').value = name; $('roomName').placeholder = name;
    nameChips(its.filter((x) => x !== r).map((x) => x.name.toLowerCase()));
    $('roomRemove').hidden = !(r && its.length > 1); $('roomRemove').textContent = 'Remove this room';
    showRoom(here ? 'This room' : r.name, r && !r.whole && !here ? 'This room was not saved whole, so it cannot be opened. You can remove it.' : '');
  }
  async function addRoom() {
    if (!cfg.ready || !S.pic || !S.raw || S.sample || S.busy || working) return;
    if (!user) return open(addRoom, { title: 'Sign in to add a room', why: 'More rooms in one project come with a free account. The room you are in comes with you.' });
    const p = home(), count = p ? p.rooms.length + (kept() ? 0 : 1) : 1;
    if (count >= MAX_ROOMS) return flash('A project holds up to ' + MAX_ROOMS + ' rooms. Start a new project for more.', 7000);
    if (free && free.on) {      // free use: a room added is a room opened, so say now if there are none left
      const f = await allowance();
      if (f && f.who === 'account' && leftOf(f).rooms <= 0) return sells() ? offer('rooms') : flash('You have used your ' + f.rooms[1] + ' free room' + (f.rooms[1] === 1 ? '' : 's') + '. More rooms are coming soon as a paid pack. The rooms you have opened still work.', 9000);
    }
    pop = { mode: 'add', photo: '' };
    $('roomAdd').hidden = false; $('roomEdit').hidden = true; $('roomName').value = ''; $('roomName').placeholder = 'Room ' + (count + 1);
    nameChips((p ? p.rooms.map((x) => x.name.toLowerCase()) : []).concat(kept() ? [] : [(local.name || '').toLowerCase()]));
    $('roomThumb').hidden = true; $('roomPick').textContent = 'Take or choose a photo';
    $('roomConsent').checked = $('consent').checked;
    $('roomCodeField').hidden = FREE_USE || $('code').value.trim().length >= 24; $('roomCode').value = '';
    fine('It takes about half a minute. The room you are in is saved first, so you can come back to it.');
    gate();
    showRoom('Add a room', 'Give the next room a name and a photo. It joins this project, and the room you are in stays as it is.');
  }
  // A new project, from My projects (V50). It starts with a photo of its first room, as adding a room does, and it is
  // kept from the start. A room that is open is saved first: where it is if it is in a project, as a project of its
  // own if it is not, so nothing is lost by starting another.
  const roomOpen = () => !!S.pic && !!S.raw && !S.sample && !$('stage').hidden;      // a room of their own is on the screen
  async function newProject() {
    if (!cfg.ready || !user || S.busy || working) return;
    const loose = roomOpen() && !kept();
    if (projects.length + (loose && !local.into ? 1 : 0) >= MAX_PROJECTS) return note('mineMsg', 'That is the most projects one account can keep. Delete one to add another.');
    if (free && free.on) {      // free use: a new project's first room is a room opened, so say now if there are none left
      const f = await allowance();
      if (f && f.who === 'account' && leftOf(f).rooms <= 0) { if (sells()) { close(); return offer('rooms'); } return note('mineMsg', 'You have used your ' + f.rooms[1] + ' free room' + (f.rooms[1] === 1 ? '' : 's') + '. More rooms are coming soon as a paid pack. The rooms you have opened still work.'); }
    }
    close();
    pop = { mode: 'add', photo: '', fresh: true };
    $('roomAdd').hidden = false; $('roomEdit').hidden = true; $('roomName').value = ''; $('roomName').placeholder = 'Room 1';
    nameChips([]);
    $('roomThumb').hidden = true; $('roomPick').textContent = 'Take or choose a photo';
    $('roomConsent').checked = $('consent').checked;
    $('roomCodeField').hidden = FREE_USE || $('code').value.trim().length >= 24; $('roomCode').value = '';
    fine('It takes about half a minute.' + (loose ? ' The room you are in is saved to My projects first, so you can come back to it.' : roomOpen() ? ' The room you are in is saved first, so you can come back to it.' : ''));
    gate();
    showRoom('New project', 'A project starts with its first room. Give that room a name and a photo. More rooms can be added after.');
  }
  $('roomClose').onclick = closeRoom;
  $('roomPop').onclick = (e) => { if (e.target === $('roomPop')) closeRoom(); };
  $('roomPick').onclick = () => $('roomFile').click();
  $('roomFile').onchange = async (e) => {
    const file = e.target.files[0]; e.target.value = '';
    if (!file || !pop || pop.mode !== 'add') return;
    try { pop.photo = await photoOf(file); $('roomThumb').src = pop.photo; $('roomThumb').hidden = false; $('roomPick').textContent = 'Choose another photo'; note('roomMsg', ''); }
    catch (err) { note('roomMsg', err.message); }
    gate();
  };
  $('roomConsent').onchange = () => { $('consent').checked = $('roomConsent').checked; ready(); gate(); };      // the same yes as on the first screen
  $('roomCode').oninput = () => { $('code').value = $('roomCode').value.trim(); $('code').dataset.typed = $('code').value ? '1' : ''; ready(); gate(); };      // for this visit only, as on the first screen
  $('roomName').onkeydown = (e) => { if (e.key !== 'Enter') return; e.preventDefault(); if (pop && pop.mode === 'edit') $('roomSave').click(); else $('roomName').blur(); };
  // Add a room: the room being left is kept whole first, then the new photo is read as on the first screen, and the
  // new room opens and joins the project. A new project goes the same way, except that its room starts a project of
  // its own, and there may be no room open to keep first.
  $('roomGo').onclick = async () => {
    if (!pop || pop.mode !== 'add' || !pop.photo || $('roomGo').disabled || S.busy || working) return;
    const photo = pop.photo, name = typedName(), fresh = !!pop.fresh, here = roomOpen(), sample = S.sample, picWas = S.pic, help = $('waitSheet').querySelector('.help'), helpWas = help.textContent;
    working = true; S.busy = true; $('roomPop').hidden = true; document.documentElement.classList.remove('popping');
    ready(); waiting(true); $('waitPhoto').src = photo; rooms();
    let failed = null;
    try {
      if (here) {
        if (unsettled()) help.textContent = 'Finishing the room you were in, then finding the walls, trim, floor and furniture in this one. A minute or two.';
        await settle();
        if (!kept() || mark() !== saved.mark) { const r = await store(); if (r.why) throw Error('The room you are in could not be saved, so ' + (fresh ? 'a new project cannot be started yet: ' : 'another cannot be added yet: ') + r.why); }
      }
      const pid = fresh ? 0 : saved.id;
      S.sample = null;      // the photo is their own (the sample room, if it was open, never reaches the AI)
      const seg = await callWhenFree('segment', { photo });
      log('Found walls, floor and things', seg._seconds, segUnits(seg));
      $('waitBar').style.width = '100%';
      next = { name, into: pid, fresh }; S.photo = photo;
      await openRoom(seg, false);
    } catch (e) { failed = e; next = null; if (sample && S.pic === picWas) S.sample = sample; }      // the sample room, if that is still what is open, is the sample room again
    help.textContent = helpWas; S.busy = false; working = false; waiting(false); ready();
    if (failed) {      // the pop-up comes back with the photo still chosen and the reason in words
      if (S.pic && !$('stage').hidden) renderAll();
      pop = { mode: 'add', photo, fresh }; $('roomName').value = name; gate(); showRoom(fresh ? 'New project' : 'Add a room', ''); return note('roomMsg', failed.message);
    }
    pop = null;
    await quiet(true);      // the new room joins the project now (or starts its own); its furniture-free picture and its size follow when they are in
  };
  $('roomSave').onclick = async () => {
    if (!pop || pop.mode !== 'edit') return;
    const name = typedName(), r = pop.r;
    if (!name) return note('roomMsg', 'Type a name for the room.');
    if (!r) { local.name = name; closeRoom(); return rooms(); }
    try { put((await api('/rooms/' + r.id, { name })).project); closeRoom(); rooms(); }
    catch (e) { note('roomMsg', e.message); }
  };
  $('roomRemove').onclick = async () => {
    if (!pop || !pop.r || working) return;
    const r = pop.r, b = $('roomRemove');
    if (armed !== 'r' + r.id) { armed = 'r' + r.id; b.textContent = 'Tap again to remove ' + r.name; setTimeout(() => { if (armed === 'r' + r.id) { armed = 0; b.textContent = 'Remove this room'; } }, 4000); return; }
    armed = 0;
    try {
      const d = await api('/rooms/' + r.id + '/delete'), here = kept() && saved.room === r.id;
      put(d.project); forgetRoom(r.id); closeRoom();
      if (kept() && saved.room !== r.id) { S.ans = effective(S.ans, d.project.job, saved.room); renderAll(); }      // if the stairs were counted with the room that went, they are asked about again
      if (!here) { rooms(); return flash(r.name + ' is removed from this project.'); }
      saved = null;                                                   // the room that was open is gone: the project's first room opens in its place
      const to = d.project.rooms.find((x) => x.whole);
      if (!to || !(await enter(d.project, to, 'row'))) { showSetup(true); scrollTo(0, 0); }
    } catch (e) { note('roomMsg', e.message); }
  };

  // ---- wiring
  roomsHook = rooms; priceHook = projectPrice;
  if ($('sendPop')) sendHook = { on: wholeProject, any: () => survey().some((row) => row.can), count: () => going().length, trade: () => tradeFor(going()), start: startSend, close: closeSend, send: sendProject };      // (a page from before V51 that a browser still holds sends one room, as it always did)
  for (const id of ['roomTabs', 'roomRow']) $(id).addEventListener('wheel', (e) => {      // with a mouse: the wheel moves along a row of names that is longer than its place
    const host = $(id); if (host.scrollWidth <= host.clientWidth || Math.abs(e.deltaY) <= Math.abs(e.deltaX)) return;
    host.scrollLeft += e.deltaY; e.preventDefault();
  }, { passive: false });
  $('acctBtn').onclick = () => open();
  if ($('projNew')) $('projNew').onclick = newProject;      // (a page from before V50 that a browser still holds has no such button)
  $('acctClose').onclick = close;
  $('acctPop').onclick = (e) => { if (e.target === $('acctPop')) close(); };
  addEventListener('keydown', (e) => { if (e.key === 'Escape') { close(); closeRoom(); } });
  for (const b of document.querySelectorAll('.saveroom')) b.onclick = save;
  for (const b of document.querySelectorAll('.myprojects')) b.onclick = () => open();
  for (const b of document.querySelectorAll('#acctKind [data-kind]')) b.onclick = async () => {
    try { await update({ kind: b.dataset.kind }); } catch (e) { /* it stays a home account; the question can be asked again later */ }
    $('acctKind').hidden = true; signedIn();
  };
  const gone = () => { keep(''); mem = ''; user = null; projects = []; requests = []; proposals = []; listing = null; leads = []; hasLogo = false; noLogo(); saved = null; local = { name: local.name, into: 0 }; cache.clear(); recent.length = 0; lean.clear(); close(); render(); };
  $('signOut').onclick = async () => {
    try { await api('/signout'); } catch (e) { /* signed out on this device either way */ }
    gone(); flash('Signed out.');
  };
  $('acctDelete').onclick = () => { $('delForm').hidden = !$('delForm').hidden; $('delEmail').value = ''; note('mineMsg', ''); if (!$('delForm').hidden) $('delEmail').focus(); };
  $('delForm').onsubmit = async (e) => {
    e.preventDefault();
    try { await api('/delete', { confirm: $('delEmail').value }); gone(); flash('Your account and everything saved in it are deleted.', 7000); }
    catch (err) { note('mineMsg', err.message); }
  };

  // ---- on arrival: is sign-in connected, and is this browser already signed in?
  (async () => {
    try { cfg = await api('/config', null, 'GET'); } catch (e) { arrived = true; if (typeof proHook !== 'undefined' && proHook) proHook.account(); if (asked4) tryRoom(asked4[1], +asked4[2]); return; }
    await allowance();
    const known = cfg.ready && !!token();      // (arrived: this check is done, so what is on screen is what the account is. A business account's dashboard waits for it, V56)
    if (!known) arrived = true;
    render();
    if (asked4) tryRoom(asked4[1], +asked4[2]);      // a room of a proposal: read while the account, if there is one, is being read (V57)
    if (known) { try { await refresh(true); } catch (e) { /* not signed in any more */ } arrived = true; render(); }
    if (paidBack) cameBack();      // back from the payment page (V58)
    else if (planBack) backFromPlan();      // or from Stripe's page for managing the plan (V60)
  })();

  // ---- a proposal (V55, pro.js). The room that is open is kept first: the proposal's pictures are the ones the account
  //      keeps for sending. Then every room of its project, as a proposal would list it, or why it is left out.
  async function proposalRooms() {
    if (!user) throw Error('Sign in first.');
    await settle('Finishing the room first…'); await idle(); working = true;
    try {
      if (!kept() || mark() !== saved.mark || !(lean.get(saved.room) || {}).send) {
        const r = await store();
        if (r.why || !r.whole) throw Error('This room could not be saved, so a proposal cannot be made yet' + (r.why ? ': ' + r.why : '.'));
      }
    } finally { working = false; }
    rooms(); flash('');
    const p = proj(saved.id), job = capture(p.job || {}, S.ans, saved.room, asking());
    for (const r of p.rooms) {      // the small part of each other room that its price needs
      if (r.id === saved.room || !r.whole) continue;
      if (!lean.has(r.id)) await fetchLean(r.id);
      for (let i = 0; i < 100 && !lean.has(r.id); i++) await sleep(100);      // (it was being read already)
    }
    return p.rooms.map((r) => {
      const row = { id: r.id, name: r.name, sheet: null, why: '' }, k = lean.get(r.id);
      if (r.id === saved.room) { const mine = priced(); if (mine.paint || mine.floor) row.sheet = proHook.sheet(mine); else row.why = 'nothing picked yet'; }
      else if (!r.whole) row.why = 'not saved whole';
      else if (!k || k.failed) row.why = 'could not be read';
      else {
        const ans = effective(k.state.ans, job, r.id);
        const x = standIn(k, ans, () => { const q = priced(); return { any: !!(q.paint || q.floor), open: asking().filter((a) => !ans[a]).length, sheet: proHook.sheet(q) }; });
        if (!x.any) row.why = 'nothing picked yet'; else if (x.open) row.why = 'not priced yet'; else if (!k.send) row.why = 'open it once, so its picture is kept'; else row.sheet = x.sheet;
      }
      return row;
    });
  }
  // A room of a project, opened from the dashboard (the first one that can be opened, when none is named).
  function openProject(pid, rid) {
    const p = proj(pid), r = p && (rid ? p.rooms.find((x) => x.id === rid) : p.rooms.find((x) => x.whole));
    return p && r && r.whole ? enter(p, r, 'dash') : Promise.resolve(false);
  }
  async function sendProposal(body) {
    const d = await api('/projects/' + saved.id + '/proposal', body);
    proposals.unshift(d.proposal); return d.proposal;
  }
  // The business's logo. It is read with the session, so it is fetched and handed to the page as a picture of its own.
  function noLogo() { if (logoShown) URL.revokeObjectURL(logoShown); logoShown = ''; }
  async function logoUrl() {
    if (!hasLogo) return '';
    if (logoShown) return logoShown;
    try {
      const res = await fetch(API + '/api/account/logo', { headers: { 'X-Account': token() || mem }, signal: AbortSignal.timeout(20000) });
      if (!res.ok) return '';
      noLogo(); logoShown = URL.createObjectURL(await res.blob());
    } catch (e) { return ''; }
    return logoShown;
  }
  // A business account's listing for leads (V62, pro.js draws it): ask for one or change it, and pause or resume it.
  async function setListing(form) { const d = await api('/listing', form); listing = d.listing || null; render(); return listing; }
  async function pauseListing(off) { const d = await api('/listing/pause', { paused: !!off }); listing = d.listing || null; render(); return listing; }
  async function setLogo(img) { const d = await api('/logo', { img: img || null }); hasLogo = !!d.logo; noLogo(); }

  // ---------------------------------------------------------------- a room of a business's proposal, opened by its customer (V57)
  // The proposal's page links here with #p=<the proposal's link>.<which room>. The room is read by that link alone: no
  // sign-in, no access code, and no AI is asked for anything, since the proposal kept what the business's room had worked
  // out. The visitor changes colors and floors as anyone does. What differs: this room has its price on the proposal,
  // so there is no price and there are no pros here (index.html: quoted); and before any AI step the visitor gives the
  // same yes a new visitor gives at the door, with the access code while the preview is private. After that the AI
  // steps follow the rules every new visitor has.
  let agreed = false, afterYes = null, tryKey = '', tryPic = 0;
  const memo = () => { try { return JSON.parse(sessionStorage.getItem(tryKey) || 'null'); } catch (e) { return null; } };
  function remember() {      // the look they are trying is held for this tab, so going to the proposal and back does not lose it. Only while the picture is the one the proposal sent.
    if (!tryKey || !S.from || !S.pic || kept()) return;
    try {
      if (S.pic.id !== tryPic) sessionStorage.removeItem(tryKey);
      else sessionStorage.setItem(tryKey, JSON.stringify({ paint: S.paint, floorKey: S.floorKey, floorOpt: S.floorOpt, turn: S.turn, turnSet: S.turnSet }));
    } catch (e) { /* private browsing: it lasts as long as the page does */ }
  }
  async function tryRoom(token, n) {
    const base = API + '/api/proposal/' + token + '/room/' + n, back = 'proposal.html#' + token;
    const read = async (url) => {
      let res; try { res = await fetch(url, { signal: AbortSignal.timeout(60000) }); } catch (e) { throw Error('The room did not open. Check your connection and try again.'); }
      if (!res.ok) throw Error(res.status === 410 ? 'This proposal was withdrawn, so its room can no longer be opened.' : res.status === 404 ? 'This room can no longer be opened from the proposal.' : 'The room did not open. Try again in a moment.');
      return res.json();
    };
    $('tryBack').href = back;
    try {
      const d = await read(base), idx = await read(base + '/parts/index');
      await idle(); working = true;
      tryKey = 'hqTry:' + token + '.' + n; const held = memo();
      await revive((name) => read(base + '/parts/' + name), idx, { quiet: true, picks: held && typeof held === 'object' ? held : null });
      saved = null; local = { name: String(d.room || '').slice(0, 60), into: 0 }; tryPic = S.pic.id;
      S.ans = {}; S.pro = null; quoted({ token, n, by: d.business });
      S.target = 'walls'; H.length = 0; R.length = 0; renderAll();
      document.documentElement.classList.remove('opening');
      flash((held ? 'Your room, with the look you were trying. ' : 'Your room, as ' + (d.business || 'the business') + ' sent it. ') + 'Tap a wall or the floor to try another look.', 8000);
    } catch (e) {      // it stays a short card with the reason and the way back
      $('tryTitle').textContent = 'This room did not open'; $('tryText').textContent = e.message; $('tryBack').hidden = false; $('tryHome').hidden = false;
    }
    working = false; rooms();
  }
  // Before an AI step on such a room: their yes, and the access code while one is needed.
  const needYes = () => TRY && !!S.from && !agreed;
  function askYes(then) {
    afterYes = then || null; if (!$('tryPop').hidden) return;
    $('tryWhy').textContent = 'Make it real sends this photo to the AI services HueQuote uses, which draw the room with your changes. It is HueQuote’s own feature, not part of your proposal' + (S.from.by ? ' from ' + S.from.by : '') + '.';
    $('tryCodeField').hidden = FREE_USE || $('code').value.trim().length >= 24; note('tryMsg', '');
    $('tryPop').hidden = false; document.documentElement.classList.add('popping'); $('tryBox').scrollTop = 0; $('tryBox').focus({ preventScroll: true });
  }
  function closeYes() { if (!TRY || $('tryPop').hidden) return; $('tryPop').hidden = true; afterYes = null; document.documentElement.classList.remove('popping'); }
  if (TRY) {
    $('tryClose').onclick = closeYes;
    $('tryPop').onclick = (e) => { if (e.target === $('tryPop')) closeYes(); };
    addEventListener('keydown', (e) => { if (e.key === 'Escape') closeYes(); });
    $('tryForm').onsubmit = (e) => {
      e.preventDefault();
      const code = $('tryCode').value.trim();
      if (!$('tryCodeField').hidden && code.length < 24) { $('tryCode').focus(); return note('tryMsg', 'Type the access code. HueQuote is in private preview.'); }
      if (!$('tryConsent').checked) return note('tryMsg', 'Tick the box to agree, or close this to keep changing colors and floors.');
      if (!$('tryCodeField').hidden) { $('code').value = code; $('code').dataset.typed = '1'; $('tryCode').value = ''; }      // for this visit only, as at the door
      else pass();
      agreed = true; $('consent').checked = true;
      const then = afterYes; closeYes();
      if (S.pic && S.pic.emptying === 'failed' && !S.pic.emptied) S.pic.emptying = 'idle';      // a piece of furniture was tapped before the yes: it can be got ready now, on the next tap
      if (then) then();
    };
    // The two buttons that start an AI step ask first. Caught on the way down to the button, so the button's own work does not start.
    document.addEventListener('click', (e) => {
      const b = e.target && e.target.closest ? e.target.closest('#finishBtn, #make3d') : null;
      if (!b || b.disabled || !needYes()) return;
      e.preventDefault(); e.stopPropagation(); askYes(() => b.click());
    }, true);
    // And whatever else would send the room's photo to an AI before that yes (a piece of furniture tapped in a room that
    // has nothing under its furniture yet) is stopped here, where every request leaves the page: it is answered as refused
    // and the yes is asked for.
    const send = window.fetch.bind(window);
    window.fetch = (url, how) => {
      if (needYes() && how && how.method === 'POST' && typeof url === 'string' && /\/api\/(segment|edit|scan|retouch|lab\/)/.test(url)) {
        askYes();
        return Promise.resolve(new Response(JSON.stringify({ error: 'Agree to the AI step first, then try again.' }), { status: 403, headers: { 'Content-Type': 'application/json' } }));
      }
      return send(url, how);
    };
    setInterval(remember, 1500);
    addEventListener('pagehide', remember);
    // The link of such a room typed or pasted over this page's own address changes only the part after the #: the page is read again, so it opens.
    addEventListener('hashchange', () => { if (/^#p=[A-Za-z0-9_-]{20,64}\.\d{1,2}$/.test(location.hash) && !(S.from && location.hash === '#p=' + S.from.token + '.' + S.from.n)) location.reload(); });
  }

  // ---------------------------------------------------------------- more rooms and AI pictures (V58)
  // When an account has used its free rooms or AI pictures the server says so, and says that more can be bought. The
  // pop-up offers the one pack there is. The payment is made on Stripe's own page: this page sends no card and no name
  // anywhere, it only asks the server for that page's address and goes there. A room that is open is kept first, so it
  // is open again on the way back. Back here, the server asks Stripe whether it was paid: the page's word is not taken
  // for it. In this pass it is test money only, which the pop-up says.
  let payAnyway = false, leaving = false, payPick = 'pack', manageAnyway = false;
  function pick(what) { payPick = what; $('payPack').setAttribute('aria-checked', String(what === 'pack')); $('payPlan').setAttribute('aria-checked', String(what === 'plan')); }
  const stripePage = (url, host) => String(url).indexOf('https://' + host + '/') === 0 || (/^(localhost|127\.0\.0\.1)$/.test(location.hostname) && String(url).indexOf(location.origin + '/') === 0);      // Stripe's own page (or, on a developer's machine only, the stand-in for it)
  const price = (cents) => '$' + (cents % 100 ? (cents / 100).toFixed(2) : cents / 100);
  function offer(what) {
    if (!sells() || !$('payPop').hidden) return;
    const p = free.pay.pack, l = free.who === 'account' ? leftOf(free) : null;
    $('payTitle').textContent = what === 'rooms' ? 'Get more rooms' : what === 'pictures' ? 'Get more AI pictures' : 'Get more rooms and AI pictures';
    $('payWhy').textContent = what === 'rooms' ? 'You have used your rooms. The rooms you have opened still work.' : what === 'pictures' ? 'You have used your AI pictures. Colors and floors still change for free.'
      : l ? 'You have ' + some(l.pictures, 'AI picture') + ' and ' + some(l.rooms, 'room') + ' left.' : '';
    $('payPrice').textContent = price(p.cents); $('payWhat').textContent = some(p.pictures, 'AI picture') + ' and ' + some(p.rooms, 'room');
    $('payTest').hidden = !free.pay.test; $('payKeep').textContent = roomOpen() ? 'The room you are in is saved to My projects first, so it is open when you come back. ' : '';
    if (PLAN) {      // the monthly plan is the second choice, unless they are on it already: then a pack is what tops it up
      const q = free.pay.plan, has = free.plan || null, two = !!q && !has;
      $('payPlan').hidden = !two; $('payChoices').classList.toggle('solo', !two); pick('pack');
      if (two) { $('planPrice').textContent = price(q.cents); $('planWhat').textContent = some(q.pictures, 'AI picture') + ' and ' + some(q.rooms, 'room') + ' each month'; }
      $('payHave').textContent = has ? 'You are on the monthly plan. A pack is used once this month’s are gone.' : ''; $('payHave').hidden = !has;
    }
    payAnyway = false; note('payMsg', ''); $('payGo').disabled = false; $('payGo').textContent = 'Continue to payment';
    $('payPop').hidden = false; document.documentElement.classList.add('popping'); $('payBox').scrollTop = 0; $('payBox').focus({ preventScroll: true });
  }
  function closePay() { if (!PAY || $('payPop').hidden || leaving) return; $('payPop').hidden = true; document.documentElement.classList.remove('popping'); }
  async function buy() {
    if (!sells() || leaving || $('payGo').disabled) return;
    if (S.busy) return note('payMsg', 'Wait for the picture that is being made, then try again.');
    const b = $('payGo'), label = () => (payAnyway ? 'Continue anyway' : 'Continue to payment'); b.disabled = true; note('payMsg', '');
    if (roomOpen() && !payAnyway) {      // the room that is open is kept first
      b.textContent = 'Saving your room…'; await idle(); working = true; let why = '';
      try { await settle(); why = (await store()).why; } catch (e) { why = e.message; }      // (what the AI is still doing for this room is let finish, so it comes back whole)
      working = false; rooms();
      if (why) { payAnyway = true; b.disabled = false; b.textContent = label(); return note('payMsg', 'Your room could not be saved first, so it will not be open when you come back: ' + why); }
    }
    b.textContent = 'Opening the payment page…';
    try {
      const d = await api('/pay/start', { what: PLAN ? payPick : 'pack', back: roomOpen() && kept() ? { p: saved.id, r: saved.room } : null });
      if (!stripePage(d.url, 'checkout.stripe.com')) throw Error('The payment page could not be opened. Try again in a moment.');
      leaving = true; location.href = d.url;
    } catch (e) { b.disabled = false; b.textContent = label(); note('payMsg', e.message); }
  }
  // Back from the payment page. The address says which payment and whether they paid; the server asks Stripe. Then the
  // room that was open is opened again.
  async function cameBack() {
    const ok = paidBack[1] === 'paid', ref = paidBack[2];
    try { history.replaceState(null, '', location.pathname + location.hash); } catch (e) { /* the address keeps its ending: nothing reads it twice */ }
    if (!user) { if (ok) { flash('Sign in to see what you bought.', 9000); open(); } return; }
    if (ok) flash('Checking your payment…', 30000);
    let d = null;
    for (let i = 0; i < (ok ? 6 : 1); i++) {
      try { d = await api('/pay/done', { ref, left: !ok }); } catch (e) { d = null; if (e.status === 404 || e.status === 401) break; }
      if (d && d.state !== 'open') break;
      if (i < 5 && ok) await sleep(2500);      // Stripe has not said "paid" yet: a moment more
    }
    await allowance();
    const said = d && d.state === 'paid' ? (d.kind === 'plan' ? 'Your monthly plan has started: ' + some(d.bought.pictures, 'AI picture') + ' and ' + some(d.bought.rooms, 'room') + ' each month.'
                                                                : 'Payment received. ' + some(d.bought.pictures, 'AI picture') + ' and ' + some(d.bought.rooms, 'room') + ' were added.')
      : ok ? 'Your payment is not confirmed yet. What you bought is added as soon as it is. Look in My projects in a minute.' : 'No payment was made.';
    if (d && d.back && !S.pic && user) { try { await openProject(d.back.p, d.back.r); } catch (e) { /* the room is in My projects */ } }
    flash(said, 9000); render();
  }
  // The monthly plan is cancelled, or its card changed, on Stripe's own page for that. The room that is open is kept
  // first, as before a payment, and opened again on the way back.
  async function manage() {
    if (!PLAN || !sells() || leaving || working) return;
    if (S.busy) return note('mineMsg', 'Wait for the picture that is being made, then try again.');
    const b = $('acctManage'); b.disabled = true; note('mineMsg', '');
    if (roomOpen() && !manageAnyway) {
      b.textContent = 'Saving your room…'; await idle(); working = true; let why = '';
      try { await settle(); why = (await store()).why; } catch (e) { why = e.message; }
      working = false; rooms();
      if (why) { manageAnyway = true; b.disabled = false; b.textContent = 'Manage plan'; return note('mineMsg', 'Your room could not be saved first, so it will not be open when you come back: ' + why + ' Tap Manage plan again to go anyway.'); }
    }
    b.textContent = 'Opening…';
    try {
      const d = await api('/pay/manage', { back: roomOpen() && kept() ? { p: saved.id, r: saved.room } : null });
      if (!stripePage(d.url, 'billing.stripe.com')) throw Error('The page for managing your plan could not be opened. Try again in a moment.');
      leaving = true; location.href = d.url;
    } catch (e) { b.disabled = false; b.textContent = 'Manage plan'; note('mineMsg', e.message); }
  }
  // Back from that page. Where the plan stands is asked of the server, which asks Stripe; then the room is opened again.
  async function backFromPlan() {
    try { history.replaceState(null, '', location.pathname + location.hash); } catch (e) { /* the address keeps its ending: nothing reads it twice */ }
    if (!user) return;
    let d = null; try { d = await api('/pay/plan'); } catch (e) { /* My projects reads it again when it is opened */ }
    await allowance();
    const m = d && d.plan, said = !d ? '' : m ? (m.state === 'late' ? 'Your monthly plan is waiting for a payment.' : m.ending ? 'Your monthly plan ends ' + day(m.until) + '. This month’s are yours until then.' : 'Your monthly plan is on. It renews ' + day(m.until) + '.')
      : d.had ? 'Your monthly plan has ended.' : '';
    if (planBack[1] && !S.pic) { try { await openProject(+planBack[1], +planBack[2]); } catch (e) { /* the room is in My projects */ } }
    if (said) flash(said, 9000);
    render();
  }
  if (PLAN) {
    $('payPack').onclick = () => { if (!$('payPlan').hidden) pick('pack'); };
    $('payPlan').onclick = () => pick('plan');
    $('acctManage').onclick = manage;
    addEventListener('pageshow', (e) => { if (e.persisted) { manageAnyway = false; $('acctManage').disabled = false; $('acctManage').textContent = 'Manage plan'; } });
  }
  if (PAY) {
    $('payClose').onclick = closePay;
    $('payPop').onclick = (e) => { if (e.target === $('payPop')) closePay(); };
    addEventListener('keydown', (e) => { if (e.key === 'Escape') closePay(); });
    $('payGo').onclick = buy;
    $('acctMore').onclick = () => { allowance().then(() => { if (sells()) { close(); offer(''); } }); };
    addEventListener('pageshow', (e) => { if (e.persisted) { leaving = false; closePay(); } });      // back from the payment page by the browser's own back button: the pop-up is not left stuck
    // Where every request leaves the page: a reply that says "none left, and more can be bought" brings the pop-up up.
    // The page's own words for it are on the screen already; nothing about the request is changed.
    const sent = window.fetch.bind(window);
    window.fetch = (url, how) => sent(url, how).then((res) => {
      if (res.status === 402 && how && how.method === 'POST' && typeof url === 'string' && url.indexOf('/api/account/') < 0)
        res.clone().json().then((d) => { if (d && (d.pay === 'rooms' || d.pay === 'pictures')) allowance().then(() => setTimeout(() => offer(d.pay), 350)); }).catch(() => {});
      return res;
    });
  }

  // Change what the account is: its kind (home or pro), or a business account's rates.
  // (V62: home or business decides what comes with the account, such as a business's listing for leads, so that is read again)
  async function update(patch) { user = (await api('/me', patch)).user; if (patch && patch.kind) { try { await refresh(true); } catch (e) { /* what is on the page stands */ } } render(); return user; }
  return { open, close, save, update, withGoogle, allowance, kept, leave: leaveNow, rooms, proposalRooms, sendProposal, logoUrl, setLogo, setListing, pauseListing, get listing() { return listing; }, get leads() { return leads; }, refresh, openProject, proposalCard, markProposal, proposalLink: linkOf, get arrived() { return arrived; }, get logo() { return hasLogo; }, get proposals() { return proposals; }, get every() { return every; }, set every(ms) { every = ms; },
           get free() { return free; }, get saved() { return saved; }, get user() { return user; }, get projects() { return projects; }, get requests() { return requests; }, get ready() { return cfg.ready; } };
})();
