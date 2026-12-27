/* Accounts on the page: who is signed in, saving the room into a project, and the list of a person's projects.
   It talks only to /api/account/… and reads the room that is open; it changes nothing in the photo, color, floor,
   furniture, price or matching parts. If accounts are not connected on the server, none of this shows. */
const Acct = (() => {
  const KEY = 'hqAccount';
  let cfg = { ready: false, google_client_id: '' }, user = null, projects = [], after = null, gsi = null, saved = null, armed = 0;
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

  // ---- what shows where
  const firstName = () => (user.name || user.email.split('@')[0]).split(' ')[0];
  function render() {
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
      sub.textContent = [s.colors, s.range ? money(s.range[0]) + ' to ' + money(s.range[1]) : '', 'Saved ' + when(p.updated)].filter(Boolean).join(' · ');
      del.type = 'button'; del.className = 'chip'; del.textContent = 'Delete';
      del.onclick = async () => {
        if (armed !== p.id) { armed = p.id; del.textContent = 'Tap again to delete'; setTimeout(() => { if (armed === p.id) { armed = 0; del.textContent = 'Delete'; } }, 4000); return; }
        armed = 0;
        try { await api('/projects/' + p.id + '/delete'); projects = projects.filter((q) => q.id !== p.id); if (saved && saved.id === p.id) saved = null; list(); } catch (e) { note('mineMsg', e.message); }
      };
      body.append(name, sub, del); row.append(pic, body);
      return row;
    }));
  }

  // ---- the pop-up
  function open(then) {
    if (!cfg.ready) return;
    after = typeof then === 'function' ? then : null;
    note('acctMsg', ''); $('acctPop').hidden = false; document.documentElement.classList.add('popping'); $('acctBox').scrollTop = 0; $('acctBox').focus({ preventScroll: true });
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

  // ---- saving the room that is open
  async function save() {
    if (!cfg.ready || !S.pic || $('stage').hidden) return;
    if (!user) return open(save);                                   // sign in first, then come straight back to this
    const full = document.createElement('canvas'), small = document.createElement('canvas'), of = S.raw || S.sample || S.pic;
    full.width = S.pic.w; full.height = S.pic.h; draw(full.getContext('2d'), false);
    small.width = 480; small.height = Math.round(480 * S.pic.h / S.pic.w); small.getContext('2d').drawImage(full, 0, 0, small.width, small.height);
    const words = tags().map((g) => g.text).join(' · ').slice(0, 200), p = S.step === 'price' ? priced() : null;
    const body = { thumb: small.toDataURL('image/jpeg', 0.8), summary: Object.assign({ rooms: 1 }, words ? { colors: words } : {}, p && p.total[1] ? { range: [Math.round(p.total[0]), Math.round(p.total[1])], trade: tradeOf(p) } : {}) };
    try {
      const again = saved && saved.of === of;                       // the same room, saved again in this visit: the same project, brought up to date
      const d = await api(again ? '/projects/' + saved.id : '/projects', again ? body : Object.assign({ name: 'My room, ' + new Date().toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) }, body));
      saved = { id: d.project.id, of }; projects = [d.project].concat(projects.filter((q) => q.id !== d.project.id));
      flash(again ? 'Saved again. My projects has the newest version.' : 'Saved to My projects.');
    } catch (e) {
      if (e.status === 404 && saved) { saved = null; return save(); }      // that project was deleted since: save it as a new one
      if (e.status === 401) return open(save);
      flash(e.message, 7000);
    }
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
    render();
    if (cfg.ready && token()) { try { const d = await api('/me', null, 'GET'); user = d.user; projects = d.projects; } catch (e) { /* not signed in any more */ } render(); }
  })();

  return { open, close, save, withGoogle, get user() { return user; }, get projects() { return projects; }, get ready() { return cfg.ready; } };
})();
