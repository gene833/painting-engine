/* Accounts on the page: who is signed in, saving the room into a project, and the list of a person's projects.
   It talks only to /api/account/… and reads the room that is open; it changes nothing in the photo, color, floor,
   furniture, price or matching parts. If accounts are not connected on the server, none of this shows. */
const Acct = (() => {
  const KEY = 'hqAccount';
  let cfg = { ready: false, google_client_id: '' }, user = null, projects = [], after = null, gsi = null, saved = null, armed = 0, working = false, free = null;
  const token = () => { try { return localStorage.getItem(KEY) || ''; } catch (e) { return ''; } };
  const keep = (t) => { try { if (t) localStorage.setItem(KEY, t); else localStorage.removeItem(KEY); } catch (e) { /* private browsing: signed in for this page only */ } };
  let mem = '';      // the session when the browser will not keep it

  async function api(path, body, method) {
    const get = method === 'GET';
    let res, d = {};
    try {
      res = await fetch(API + '/api/account' + path, { method: get ? 'GET' : 'POST', headers: Object.assign({ 'X-Account': token() || mem }, get ? {} : { 'Content-Type': 'application/json' }),
        body: get ? undefined : JSON.stringify(body || {}), signal: AbortSignal.timeout(30000) });
      d = await res.json();
    } catch (e) { throw Error('That did not go through. Check your connection and try again.'); }
    if (res.status === 401 && path !== '/google' && (token() || mem)) { keep(''); mem = ''; user = null; projects = []; render(); }      // the session has run out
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
  // a limit was reached: the server's own words are on the screen already; if signing in would give more, open the door to it
  for (const id of ['setupMsg', 'finishMsg']) new MutationObserver(() => {
    const text = $(id).textContent;
    if (!user && cfg.ready && /Sign in for \d+ more/.test(text) && $('acctPop').hidden) { open(); $('acctTitle').textContent = 'Sign in for more'; $('acctWhy').textContent = text; }
  }).observe($(id), { childList: true, characterData: true, subtree: true });

  // ---- what shows where
  const firstName = () => (user.name || user.email.split('@')[0]).split(' ')[0];
  function render() {
    pass();
    $('acctBtn').hidden = !cfg.ready; $('acctBtn').textContent = user ? firstName() : 'Sign in';
    $('acctBtn').setAttribute('aria-label', user ? 'My projects, signed in as ' + user.email : 'Sign in');
    for (const row of document.querySelectorAll('.keeprow')) row.hidden = !cfg.ready;
    if (!$('acctPop').hidden) state(user ? ($('acctKind').hidden ? 'mine' : 'kind') : 'in');
  }
  function state(which) {
    $('acctIn').hidden = which !== 'in'; $('acctKind').hidden = which !== 'kind'; $('acctMine').hidden = which !== 'mine';
    $('acctTitle').textContent = which === 'in' ? (after ? 'Sign in to save your room' : 'Sign in to HomeQuoter') : which === 'kind' ? 'Is this for your home or your business?' : 'My projects';
    if (which === 'mine') list();
  }
  const when = (iso) => new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
  const money = (n) => '$' + Math.round(n).toLocaleString('en-US');
  function list() {
    $('acctWho').textContent = 'Signed in as ' + user.email + '.';
    $('projNone').hidden = projects.length > 0; $('delForm').hidden = true; note('mineMsg', '');
    $('codeAsk').hidden = !(projects.some((p) => p.room) && $('code').value.trim().length < 24) || !!(free && free.on);      // a room opened on a new visit has no access code yet (none is needed once free use is on)
    $('acctFree').hidden = true;
    if (free && free.on) allowance().then((f) => { if (f && f.who === 'account' && !$('acctMine').hidden) { $('acctFree').textContent = 'Free use so far: ' + used(f.rooms, 'room', 'rooms') + ' and ' + used(f.pictures, 'AI picture', 'AI pictures') + '.'; $('acctFree').hidden = false; } });
    $('projList').replaceChildren(...projects.map((p) => {
      const row = document.createElement('div'), pic = document.createElement(p.thumb ? 'img' : 'span'), body = document.createElement('div'), name = document.createElement('input'), sub = document.createElement('small'), del = document.createElement('button');
      row.className = 'proj'; row.dataset.id = p.id; pic.className = 'pic'; if (p.thumb) { pic.src = p.thumb; pic.alt = ''; }
      name.value = p.name; name.maxLength = 80; name.setAttribute('aria-label', 'Project name'); name.className = 'projname';
      name.onchange = async () => {
        const text = name.value.trim(); if (!text) { name.value = p.name; return; }
        try { Object.assign(p, (await api('/projects/' + p.id, { name: text })).project); name.value = p.name; note('mineMsg', ''); } catch (e) { name.value = p.name; note('mineMsg', e.message); }
      };
      name.onkeydown = (e) => { if (e.key === 'Enter') name.blur(); };
      const s = p.summary || {};
      sub.textContent = [s.colors, s.range ? money(s.range[0]) + ' to ' + money(s.range[1]) : '', 'Saved ' + when(p.updated), p.room ? '' : 'Picture only'].filter(Boolean).join(' · ');
      const acts = document.createElement('span'), go = document.createElement('button'); acts.className = 'chips';
      go.type = 'button'; go.className = 'chip main'; go.textContent = 'Open'; go.onclick = () => openSaved(p, go);
      del.type = 'button'; del.className = 'chip'; del.textContent = 'Delete';
      del.onclick = async () => {
        if (armed !== p.id) { armed = p.id; del.textContent = 'Tap again to delete'; setTimeout(() => { if (armed === p.id) { armed = 0; del.textContent = 'Delete'; } }, 4000); return; }
        armed = 0;
        try { await api('/projects/' + p.id + '/delete'); projects = projects.filter((q) => q.id !== p.id); if (saved && saved.id === p.id) saved = null; list(); } catch (e) { note('mineMsg', e.message); }
      };
      if (p.room) acts.append(go);
      acts.append(del); body.append(name, sub, acts); row.append(pic, body);
      return row;
    }));
  }

  // ---- the pop-up
  function open(then) {
    if (!cfg.ready) return;
    after = typeof then === 'function' ? then : null;
    note('acctMsg', ''); $('acctWhy').textContent = 'Keep your rooms and come back to them on any phone or computer.'; $('acctPop').hidden = false; document.documentElement.classList.add('popping'); $('acctBox').scrollTop = 0; $('acctBox').focus({ preventScroll: true });
    state(user ? 'mine' : 'in');
    if (!user) showGoogle();
    else api('/me', null, 'GET').then((d) => { user = d.user; projects = d.projects; render(); }).catch(() => {});
  }
  function close() {
    if ($('acctPop').hidden) return;
    $('acctPop').hidden = true; $('acctKind').hidden = true; after = null; document.documentElement.classList.remove('popping');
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
      user = d.user; projects = d.projects;
      if (d.new) { render(); return state('kind'); }
      signedIn();
    } catch (e) { note('acctMsg', e.message); }
  }

  // ---- the whole room, kept in parts so it can be opened again exactly as it was without asking the AI for anything:
  //      the photo and each AI picture of the visit with their outlines (as the Versions list holds them), the
  //      furniture-free picture, and an index: which picture was the room, and the colors and floor waiting on it.
  //      Furniture that was moved or taken out but not made real is not kept.
  const dataUrl = async (url) => {
    if (typeof url !== 'string' || !url.startsWith('blob:')) return url;
    const blob = await (await fetch(url)).blob();
    return await new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = () => no(Error('That picture could not be read')); r.readAsDataURL(blob); });
  };
  const jpeg = (img) => { const c = document.createElement('canvas'); c.width = img.naturalWidth || img.width; c.height = img.naturalHeight || img.height; c.getContext('2d').drawImage(img, 0, 0); return c.toDataURL('image/jpeg', 0.9); };
  async function keepRoom(id) {
    if (S.sample || !S.raw) return false;                             // the sample room is not theirs to keep
    for (let i = 0; i < 40 && V.some((v) => !v.only && !v.seg); i++) await new Promise((r) => setTimeout(r, 100));      // a picture that has just become the room is still being packed
    const kept = saved.parts, list = V.slice(0, 1).concat(V.slice(1).slice(-8)), meta = [], path = '/projects/' + id + '/parts/';
    for (const v of list) {
      if (!v.only && !v.seg) continue;
      if (!v.uid) v.uid = 'p' + Math.random().toString(36).slice(2, 12);
      if (!kept.has(v.uid)) {
        await api(path + v.uid, v.only ? { img: jpeg(v.img) } : { seg: Object.assign({}, v.seg, { photo: await dataUrl(v.seg.photo), mask: await dataUrl(v.seg.mask), floor: await dataUrl(v.seg.floor) }) });
        kept.add(v.uid);
      }
      meta.push({ part: v.uid, first: !!v.first, baked: !!v.baked, only: !!v.only, label: v.label || '', spec: v.spec || null, geom: v.geom || null, thumb: v.thumb.toDataURL('image/jpeg', 0.72), on: !v.only && v.id === S.pic.id });
    }
    const empty = S.raw.empty, names = meta.map((m) => m.part).concat(empty ? ['empty'] : []);
    if (empty && !kept.has('empty')) { await api(path + 'empty', empty); kept.add('empty'); }
    await api(path + 'index', { v: 1, versions: meta, parts: names, scan: S.scan && typeof S.scan === 'object' ? S.scan : null,
      state: { paint: S.paint, floorKey: S.floorKey, floorOpt: S.floorOpt, turn: S.turn, turnSet: S.turnSet, asked: S.asked, spec: S.spec } });
    for (const n of [...kept]) if (!names.includes(n)) kept.delete(n);
    return true;
  }
  async function openSaved(p, btn) {
    if (working || S.busy) return;
    working = true; note('mineMsg', ''); btn.textContent = 'Opening…';
    try {
      const path = '/projects/' + p.id + '/parts/', idx = await api(path + 'index', null, 'GET'), metas = idx.versions || [], m0 = metas.find((m) => m.first) || metas[0];
      if (!m0) throw Error('This room was not saved whole, so it cannot be opened.');
      const [first, empty] = await Promise.all([api(path + m0.part, null, 'GET'), (idx.parts || []).includes('empty') ? api(path + 'empty', null, 'GET').catch(() => null) : null]);
      if ($('acctCode').value.trim()) { $('code').value = $('acctCode').value.trim(); $('code').dataset.typed = '1'; }      // for this visit only, as when a new room is made
      S.photo = first.seg.photo;
      await openRoom(first.seg, false, { empty, scan: idx.scan });
      if (m0.geom) { Object.assign(S.pic, m0.geom); S.turn = S.pic.aim; }
      V[0].uid = m0.part;
      let cur = null;
      for (const m of metas) if (m !== m0) {                           // the other pictures of that visit join the list
        const thumb = thumbOf(await loadImage(m.thumb));
        const v = m.only ? { id: 0, only: true, first: false, img: await loadImage((await api(path + m.part, null, 'GET')).img), label: m.label, thumb, uid: m.part }
                         : { id: -(V.length + 1), baked: m.baked, first: false, only: false, label: m.label, thumb, seg: null, hold: null, spec: m.spec, geom: m.geom, uid: m.part };
        V.push(v); if (m.on && !m.only) cur = v;
      }
      saved = { id: p.id, of: S.raw, parts: new Set(idx.parts || []) };
      const fetchSeg = (v) => api(path + v.uid, null, 'GET').then((d) => { if (V.includes(v)) v.seg = d.seg; });
      if (cur) { await fetchSeg(cur); await goVersion(cur, 'That picture'); }      // the picture that was the room when it was saved
      for (const v of V) if (!v.only && !v.first && v !== cur) fetchSeg(v).catch(() => {});      // the rest arrive in the background
      const st = idx.state || {}, pic = S.pic, things = pic.things.filter((t) => !t.copy);      // and the colors and floor that were waiting on it
      restore({ pic, list: things, props: things.map((t) => [t, t.ax0, t.ay0, 1, false, false, false, t.cutout, 1]), paint: st.paint || {}, floorKey: st.floorKey || '', floorOpt: st.floorOpt || S.floorOpt,
                turn: typeof st.turn === 'number' ? st.turn : pic.aim, turnSet: !!st.turnSet, asked: st.asked || [], staged: false, spec: st.spec || S.spec });
      S.target = 'walls'; H.length = 0; R.length = 0; renderAll();
      close(); flash('Opened “' + p.name + '”, as you saved it.');
    } catch (e) { note('mineMsg', e.message); btn.textContent = 'Open'; }
    working = false;
  }

  // ---- saving the room that is open
  async function save() {
    if (!cfg.ready || !S.pic || $('stage').hidden || working) return;
    if (!user) return open(save);                                   // sign in first, then come straight back to this
    const full = document.createElement('canvas'), small = document.createElement('canvas'), of = S.raw || S.sample || S.pic;
    full.width = S.pic.w; full.height = S.pic.h; draw(full.getContext('2d'), false);
    small.width = 480; small.height = Math.round(480 * S.pic.h / S.pic.w); small.getContext('2d').drawImage(full, 0, 0, small.width, small.height);
    const words = tags().map((g) => g.text).join(' · ').slice(0, 200), p = S.step === 'price' ? priced() : null;
    const body = { thumb: small.toDataURL('image/jpeg', 0.8), summary: Object.assign({ rooms: 1 }, words ? { colors: words } : {}, p && p.total[1] ? { range: [Math.round(p.total[0]), Math.round(p.total[1])], trade: tradeOf(p) } : {}) };
    working = true; flash('Saving…', 20000);
    try {
      const again = saved && saved.of === of;                       // the same room, saved again in this visit: the same project, brought up to date
      const d = await api(again ? '/projects/' + saved.id : '/projects', again ? body : Object.assign({ name: 'My room, ' + new Date().toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) }, body));
      saved = { id: d.project.id, of, parts: again && saved.parts ? saved.parts : new Set() }; projects = [d.project].concat(projects.filter((q) => q.id !== d.project.id));
      let whole = false, why = '';
      try { whole = await keepRoom(saved.id); } catch (e) { why = e.message; }
      projects[0].room = projects[0].room || whole;
      flash(why ? 'Saved as a picture. The room itself could not be kept to open again: ' + why : again ? 'Saved again. My projects has the newest version.' : 'Saved to My projects.', why ? 7000 : 0);
    } catch (e) {
      working = false;
      if (e.status === 404 && saved) { saved = null; return save(); }      // that project was deleted since: save it as a new one
      if (e.status === 401) return open(save);
      flash(e.message, 7000);
    }
    working = false;
  }

  // ---- wiring
  $('acctBtn').onclick = () => open();
  $('acctClose').onclick = close;
  $('acctPop').onclick = (e) => { if (e.target === $('acctPop')) close(); };
  addEventListener('keydown', (e) => { if (e.key === 'Escape') close(); });
  for (const b of document.querySelectorAll('.saveroom')) b.onclick = save;
  for (const b of document.querySelectorAll('.myprojects')) b.onclick = () => open();
  for (const b of document.querySelectorAll('#acctKind [data-kind]')) b.onclick = async () => {
    try { user = (await api('/me', { kind: b.dataset.kind })).user; } catch (e) { /* it stays a home account; the question can be asked again later */ }
    $('acctKind').hidden = true; signedIn();
  };
  $('signOut').onclick = async () => {
    try { await api('/signout'); } catch (e) { /* signed out on this device either way */ }
    keep(''); mem = ''; user = null; projects = []; saved = null; close(); render(); flash('Signed out.');
  };
  $('acctDelete').onclick = () => { $('delForm').hidden = !$('delForm').hidden; $('delEmail').value = ''; note('mineMsg', ''); if (!$('delForm').hidden) $('delEmail').focus(); };
  $('delForm').onsubmit = async (e) => {
    e.preventDefault();
    try { await api('/delete', { confirm: $('delEmail').value }); keep(''); mem = ''; user = null; projects = []; saved = null; close(); render(); flash('Your account and everything saved in it are deleted.', 7000); }
    catch (err) { note('mineMsg', err.message); }
  };

  // ---- on arrival: is sign-in connected, and is this browser already signed in?
  (async () => {
    try { cfg = await api('/config', null, 'GET'); } catch (e) { return; }
    await allowance();
    render();
    if (cfg.ready && token()) { try { const d = await api('/me', null, 'GET'); user = d.user; projects = d.projects; } catch (e) { /* not signed in any more */ } render(); }
  })();

  return { open, close, save, withGoogle, allowance, get free() { return free; }, get saved() { return saved; }, get user() { return user; }, get projects() { return projects; }, get ready() { return cfg.ready; } };
})();
