// skills.js - the prelude phone.py puts in front of every program (it runs inside Poki's run_code sandbox:
// plain JavaScript, no timers, no require; the only door to the phone is `tools`).
//
// Three layers, each built on the one before:
//   1. blocks    - the screen as blocks (role, label, value, region), read from the accessibility tree; a selector
//                  picks a block and the host works out where it is. A program never holds an x or a y.
//   2. verbs     - tap / fill / type / key / waitFor / scrollTo ... : every verb waits for its target (like a
//                  browser test's auto-wait), acts with Poki's unverified fast path, and leaves a one-line receipt.
//   3. skills    - app-level verbs (safari.open, notes.create, photos.search, voiceMemos.record ...) written
//                  from what iOS 27.2 really shows (probed 2026-11-30 on the iPhone 16 Pro).
//
// (2026-11-30, user: "block control / block selection instead of predicting XY ... converge all of that".)

const __log = [];
const __t0 = Date.now();
const note = s => { __log.push(`${((Date.now() - __t0) / 1000).toFixed(1)}s ${s}`); };
const S = { depth: 0, lastEffect: null, snap: null, dirty: true, lastInput: 0, lastActive: 0, W: 402, H: 874, reads: 0, inputs: 0, opened: new Set(), want: null, lastTapTop: false, hijacked: false, guarding: false };
// Apps a stray tap must never act in. (2026-11-30: a WhatsApp banner slid under a tap on Voice Memos' Cancel and the
// tap opened a group chat. Nothing was typed, but the next verb would have typed into it.)
const SENSITIVE = /whatsapp|messages|mail|telegram|signal|slack|instagram|messenger|phone|facetime|wallet|pay|bank|discord|teams|outlook|linkedin|snapchat|twitter|threads|contacts/i;
const clean = v => str(v).replace(/[\u200e\u200f\u202a-\u202e]/g, '').trim();

// ------------------------------------------------------------------ 1. blocks -------------------------------------------

const FIELD_ROLES = ['TextField', 'SearchField', 'TextView', 'SecureTextField', 'TextArea', 'ComboBox'];
const ROLE_ALIAS = {
  button: ['Button', 'MenuItem', 'Link', 'PopUpButton', 'MenuButton', 'TabBarButton', 'BackButton', 'Tab', 'Key'], field: FIELD_ROLES, textfield: FIELD_ROLES,
  search: ['SearchField'], text: ['StaticText', 'Heading', 'TextView'], statictext: ['StaticText'], link: ['Link'], image: ['Image'],
  cell: ['Cell', 'Button'], switch: ['Switch', 'Toggle'], toggle: ['Switch', 'Toggle'], heading: ['Heading'], key: ['Key'],
  tab: ['Tab', 'TabBarButton', 'RadioButton'], menuitem: ['MenuItem', 'Button'], slider: ['Slider'], icon: ['Icon', 'Button'],
};
const INTERACTIVE = new Set(['Button', 'Link', 'Cell', 'MenuItem', 'Switch', 'Toggle', 'Icon', 'Tab', 'TabBarButton', 'Key', 'PopUpButton', 'MenuButton', 'BackButton', 'RadioButton', ...FIELD_ROLES]);
const str = v => (v === undefined || v === null) ? '' : String(v);
const lc = v => str(v).toLowerCase().replace(/\s+/g, ' ').trim();

function regionOf(e) {
  const { W, H } = S, cx = e.cx, cy = e.cy;
  const v = cy < H / 3 ? 'top' : cy > 2 * H / 3 ? 'bottom' : 'middle';
  const h = cx < W / 3 ? 'left' : cx > 2 * W / 3 ? 'right' : 'center';
  return v === 'middle' && h === 'center' ? 'center' : h === 'center' ? v : v === 'middle' ? h : `${v}-${h}`;
}
// Named regions a selector may ask for. Corners use halves across (a nav bar's right button sits past the middle).
function inRegion(e, name) {
  const { W, H } = S, cx = e.cx, cy = e.cy;
  switch (lc(name).replace(/[ _]/g, '-')) {
    case 'top': return cy < H / 3;
    case 'bottom': return cy > 2 * H / 3;
    case 'middle': return cy >= H / 3 && cy <= 2 * H / 3;
    case 'left': return cx < W / 3;
    case 'right': return cx > 2 * W / 3;
    case 'center': return cx >= W / 3 && cx <= 2 * W / 3 && cy >= H / 3 && cy <= 2 * H / 3;
    case 'top-left': return cy < H / 3 && cx < W / 2;
    case 'top-right': return cy < H / 3 && cx >= W / 2;
    case 'bottom-left': return cy > 2 * H / 3 && cx < W / 2;
    case 'bottom-right': return cy > 2 * H / 3 && cx >= W / 2;
    case 'navbar': case 'nav-bar': case 'nav': return cy < 112;
    case 'tabbar': case 'tab-bar': case 'toolbar': return cy > H - 100;
    case 'keyboard': return !!S.snap.keyboard && cy >= S.snap.keyboard.y;
    case 'sheet': return !!S.snap.sheet && cy >= S.snap.sheet.y;
    case 'content': return cy >= 112 && cy <= H - 100;
    default: throw new Error(`unknown region "${name}": use top, bottom, middle, left, right, center, top-left, top-right, bottom-left, bottom-right, navbar, tabbar, keyboard, sheet, content`);
  }
}

// The phone locks itself after 1-2 minutes without a touch or a key; reads, launches and waits do not count, and a
// locked screen stops answering reads. (2026-11-30: two benchmark tasks died exactly there. Measured: 150 s of reads
// only = lock screen; the same 160 s with this nudge = still in the app.) F13 does nothing in any app but counts as
// the user being there, so one is pressed whenever 8 s have passed without an input.
async function nudge() {
  // 45 s, not 8 s (2026-12-01): every hardware key puts iOS in keyboard-focus mode, which draws focus rings over the
  // app (the user saw outlines everywhere). Auto-lock was measured at 100-150 s idle, so 45 s still keeps it awake.
  if (Date.now() - S.lastActive < 45000) return;
  S.lastActive = Date.now();
  try { await tools.press_key({ key: 'f13', verify: false }); } catch (e) {}
}
// One accessibility read (Poki's fast path: no screenshot, ~1 s). After an input the read waits out the settle.
async function read(force) {
  if (!force && !S.dirty && S.snap && Date.now() - S.snap.at < 2500) return S.snap;
  await nudge();
  const since = Date.now() - S.lastInput;
  if (since < 350) await tools.wait({ seconds: (350 - since) / 1000 });
  let d = null, lastErr;
  // The tree is asked twice (6 s each). An app whose screen never holds still (Weather's sky) may never answer:
  // then the screen is read from its pixels, so a program is never blind. OCR blocks are text only (role StaticText).
  for (let i = 0; i < 2 && !d; i++) {
    try { d = await tools.list_elements({ fast: true, wait_ms: 6000 }); } catch (e) { lastErr = e; await tools.wait({ seconds: 0.3 }); S.lastActive = 0; await nudge(); }
  }
  if (!d) {
    try {
      const o = await tools.list_elements({ source: 'ocr' });
      d = { width: o.width, height: o.height, foreground: { name: S.snap ? S.snap.app : '' }, ocr: true,
        elements: (o.elements || []).filter(e => e.label && e.frame).map(e => ({ role: 'StaticText', label: e.label, frame: e.frame, depth: 1 })) };
      if (!S.ocrNoted) { S.ocrNoted = true; note('! the accessibility tree did not answer: reading this screen from its pixels (text blocks only)'); }
    } catch (e) { throw new Error(`could not read the screen: ${lastErr && lastErr.message}; OCR: ${e.message}`); }
  }
  S.reads++;
  if (d.width) { S.W = d.width; S.H = d.height; }
  const els = [];
  for (const r of d.elements || []) {
    const f = r.frame || {};
    if (r.role === 'Application' || r.role === 'Window') continue;
    if (!(f.width > 0 && f.height > 0)) continue;
    const e = { role: r.role, label: str(r.label), value: str(r.value), hint: str(r.hint), id: str(r.id), depth: r.depth || 0,
      x: f.x, y: f.y, w: f.width, h: f.height, cx: f.x + f.width / 2, cy: f.y + f.height / 2,
      enabled: r.enabled !== false, selected: !!r.selected, focused: !!r.focused, traits: r.traits || [] };
    if (e.cx < 0 || e.cy < 0 || e.cx > S.W || e.cy > S.H) continue;
    els.push(e);
  }
  const keys = els.filter(e => e.role === 'Key' || e.role === 'Keyboard');
  const snap = { at: Date.now(), app: clean(d.foreground && d.foreground.name), bundle: str(d.foreground && d.foreground.bundle_id), els,
    // A typing keyboard (it has a space bar); a keypad made of Key blocks (Calculator, a dialer) is content.
    keyboard: keys.length > 8 && keys.some(k => /^(space|return|shift)$/i.test(k.label)) ? { y: Math.min(...keys.map(k => k.y)) } : null, sheet: null, ocr: !!d.ocr };
  // A sheet: a "Close"/"Done"/grabber row well below the status bar, with nothing but its own content under it.
  const grab = els.find(e => /^(sheet grabber|grabber)$/i.test(e.label) || e.role === 'Sheet' || e.role === 'Popover');
  if (grab) snap.sheet = { y: grab.y };
  for (const e of els) e.region = regionOf(e);
  snap.sig = els.map(e => `${e.role}|${e.label}|${e.value}|${Math.round(e.x)},${Math.round(e.y)}|${e.selected ? 1 : 0}`).join('\n');
  const prev = S.snap;
  S.snap = snap; S.dirty = false;
  if (!prev && !S.opened.size && snap.app) S.opened.add(lc(snap.app));  // (the app the planner was shown)
  // The notification guard: the app in front changed to one this program never opened, right after a tap near the
  // top edge (where banners land) or into a messaging/payment app. Leave it at once and go back to where we were.
  if (!S.guarding && prev && snap.app && prev.app && snap.app !== prev.app && !S.opened.has(lc(snap.app)) && (SENSITIVE.test(snap.app) || S.lastTapTop)) {
    S.guarding = true;
    try {
      note(`! "${snap.app}" came to the front uninvited (a notification under the tap): leaving it, back to ${S.want ? S.want.name : 'home'}`);
      await tools.press_button({ button: 'home', verify: false }); touched();
      await tools.wait({ seconds: 0.7 });
      if (S.want) { try { await tools.launch_app({ ...S.want.args, verify: false }); } catch (e) {} touched(); await tools.wait({ seconds: 0.8 }); }
      S.hijacked = true;
      S.snap = prev;
      return await read(true);
    } finally { S.guarding = false; }
  }
  S.lastTapTop = false;
  return snap;
}

const textOf = e => e.label || e.value;
function describe(e) {
  return `${e.role} "${textOf(e).slice(0, 70)}"` + (e.label && e.value && e.value !== e.label ? ` val="${e.value.slice(0, 50)}"` : '')
    + ` (${e.region})` + (e.selected ? ' selected' : '') + (e.focused ? ' focused' : '') + (e.enabled ? '' : ' disabled');
}
function selText(sel) {
  if (typeof sel === 'string') return JSON.stringify(sel);
  if (sel instanceof RegExp) return String(sel);
  return '{' + Object.entries(sel).map(([k, v]) => `${k}: ${v instanceof RegExp ? String(v) : Array.isArray(v) ? JSON.stringify(v) : (v && typeof v === 'object') ? selText(v) : JSON.stringify(v)}`).join(', ') + '}';
}
// A text test with tiers: 0 exact, 1 exact ignoring case, 2 starts with, 3 contains. -1 no match.
function tier(hay, want) {
  if (want instanceof RegExp) return want.test(hay) ? 0 : -1;
  const h = str(hay), w = str(want);
  if (!h) return -1;
  if (h === w) return 0;
  const a = lc(h), b = lc(w);
  if (a === b) return 1;
  if (a.startsWith(b)) return 2;
  if (a.includes(b)) return 3;
  return -1;
}
function roleMatches(e, role) {
  const want = Array.isArray(role) ? role : [role];
  return want.some(r => {
    const alias = ROLE_ALIAS[lc(r)];
    return alias ? alias.includes(e.role) : lc(e.role) === lc(r);
  });
}
const dist = (a, b) => Math.hypot(a.cx - b.cx, a.cy - b.cy);

// Selector -> ranked blocks on a snapshot (no waiting). A string or RegExp matches the label, then the value.
//   {role, label, value, text, hint, id, region, near, below, above, rightOf, leftOf, sameRow, nth, enabled, selected, focused}
function query(snap, sel) {
  if (sel && sel.__el) return [sel];
  if (typeof sel === 'string' || sel instanceof RegExp) sel = { text: sel };
  if (!sel || typeof sel !== 'object') throw new Error('a selector is a string, a RegExp or {role, label, value, text, region, near, ...}');
  const known = ['role', 'label', 'value', 'text', 'hint', 'id', 'region', 'near', 'below', 'above', 'rightOf', 'leftOf', 'sameRow', 'nth', 'enabled', 'selected', 'focused', 'menu', 'last', 'exact'];
  const bad = Object.keys(sel).filter(k => !known.includes(k));
  if (bad.length) throw new Error(`unknown selector key ${bad.join(', ')}: a selector takes ${known.join(', ')}`);
  // (a menu item is found by its text: its role reads as Button, MenuItem, Cell or StaticText depending on the menu)
  if (sel.menu !== undefined) sel = { ...sel, text: sel.menu };
  let out = [];
  for (const e of snap.els) {
    let t = 0;
    if (sel.role !== undefined && !roleMatches(e, sel.role)) continue;
    if (sel.label !== undefined) { const k = tier(e.label, sel.label); if (k < 0) continue; t = Math.max(t, k); }
    if (sel.value !== undefined) { const k = tier(e.value, sel.value); if (k < 0) continue; t = Math.max(t, k); }
    if (sel.hint !== undefined) { const k = tier(e.hint, sel.hint); if (k < 0) continue; }
    if (sel.id !== undefined) { const k = tier(e.id, sel.id); if (k < 0) continue; }
    if (sel.text !== undefined) {
      const a = tier(e.label, sel.text), b = tier(e.value, sel.text);
      const k = a < 0 ? (b < 0 ? -1 : b + 0.5) : (b < 0 ? a : Math.min(a, b + 0.5));
      if (k < 0) continue; t = Math.max(t, k);
    }
    if (sel.exact && t > 1) continue;
    if (sel.region !== undefined && !inRegion(e, sel.region)) continue;
    if (sel.enabled !== undefined && e.enabled !== sel.enabled) continue;
    if (sel.selected !== undefined && e.selected !== sel.selected) continue;
    if (sel.focused !== undefined && e.focused !== sel.focused) continue;
    out.push({ e, t });
  }
  const anchorOf = s => {
    const a = query(snap, s);
    if (!a.length) return null;
    return a[0];
  };
  for (const [k, test] of [
    ['below', (e, a) => e.cy > a.cy + 2], ['above', (e, a) => e.cy < a.cy - 2],
    ['rightOf', (e, a) => e.cx > a.cx + 2 && e.y < a.y + a.h && e.y + e.h > a.y], ['leftOf', (e, a) => e.cx < a.cx - 2 && e.y < a.y + a.h && e.y + e.h > a.y],
    ['sameRow', (e, a) => e !== a && e.y < a.y + a.h && e.y + e.h > a.y], ['near', (e, a) => e !== a]]) {
    if (sel[k] === undefined) continue;
    const a = anchorOf(sel[k]);
    if (!a) return [];
    out = out.filter(o => test(o.e, a));
    out.forEach(o => { o.d = dist(o.e, a); });
    out.sort((p, q) => p.d - q.d);
    // near/below/...: the closest block wins outright (that is what the word means).
    if (out.length && sel.nth === undefined) out = [out[0]];
  }
  // The best text tier only: an exact "Notes" beats "Notes folder".
  if (out.length) { const best = Math.min(...out.map(o => o.t)); out = out.filter(o => o.t === best); }
  let list = out.map(o => o.e);
  if (sel.last) list = list.slice(-1);
  if (sel.nth !== undefined) list = sel.nth < 0 ? list.slice(sel.nth).slice(0, 1) : list.slice(sel.nth, sel.nth + 1);
  return list;
}
// One block, or a clear error. Among several matches an interactive, enabled one wins when it is the only such.
function pick(snap, sel, list) {
  if (list.length === 1) return list[0];
  if (!list.length) return null;
  const en = list.filter(e => e.enabled);
  if (en.length === 1) return en[0];
  const act = (en.length ? en : list).filter(e => INTERACTIVE.has(e.role));
  if (act.length === 1) return act[0];
  // The same control read twice (a button and the text inside it): same place, so either will do.
  const pool = act.length ? act : (en.length ? en : list);
  const inside = (a, b) => a.cx >= b.x && a.cx <= b.x + b.w && a.cy >= b.y && a.cy <= b.y + b.h;
  if (pool.every(e => inside(e, pool[0]) || inside(pool[0], e))) return pool.slice().sort((a, b) => a.w * a.h - b.w * b.h)[0];
  const rows = pool.slice(0, 8).map((e, i) => `  nth:${list.indexOf(e)} ${describe(e)}`).join('\n');
  throw new Error(`ambiguous selector ${selText(sel)}: ${pool.length} blocks match. Add role, region, near or nth:\n${rows}`);
}
function rowsOf(snap, max) {
  const seen = {};
  const lines = [];
  for (const e of snap.els) {
    if (!textOf(e)) continue;
    if (e.role === 'Key' && snap.keyboard) continue;
    const k = e.role + '|' + textOf(e);
    seen[k] = (seen[k] || 0) + 1;
    lines.push(describe(e) + (seen[k] > 1 ? ` #${seen[k] - 1}` : ''));
  }
  const cut = max || 140;
  return [`app: ${snap.app || '(home or lock screen)'}${snap.keyboard ? '  [soft keyboard up]' : ''}${snap.ocr ? '  [read from pixels: text blocks only]' : ''}`, ...lines.slice(0, cut), ...(lines.length > cut ? [`... ${lines.length - cut} more rows`] : [])].join('\n');
}
function miss(snap, sel, what) {
  // The words of the selector, to point at what IS there.
  const words = lc(typeof sel === 'string' ? sel : sel instanceof RegExp ? sel.source : [sel.label, sel.text, sel.value, sel.menu].filter(x => typeof x === 'string').join(' ')).split(/[^a-z0-9]+/).filter(w => w.length > 2);
  const close = snap.els.filter(e => words.some(w => lc(textOf(e)).includes(w))).slice(0, 8).map(e => '  ' + describe(e));
  return new Error(`${what || 'no block matches'} ${selText(sel)} in ${snap.app || 'home'}.` + (close.length ? `\nClosest:\n${close.join('\n')}` : '') + `\nScreen now:\n${rowsOf(snap, 60)}`);
}

// ------------------------------------------------------------------ effects ------------------------------------------
// Every action says what it did to the screen, so neither the program nor the planner has to look again. (2026-12-01:
// verbs returned true / nothing and logged "tap Button X"; the planner could not trust a tap and re-read rows, took
// screenshots and re-tapped - Maps task j spent 4 of its 7 model calls that way. The read was already being made.)
// effect: app (another app in front) | navigated (the screen's title changed) | sheet | sheet-closed | keyboard |
//         changed (blocks appeared, left or changed value/selection/focus) | unchanged (nothing visible happened).
function keyOf(e) { return e.role + '|' + textOf(e); }
function screenTitle(snap) {
  if (!snap) return '';
  // (iOS large titles sit lower than the nav bar: General's "General" read at the top-left below y 150 on 2026-12-01)
  const c = snap.els.filter(e => e.cy < 215 && /Heading|StaticText|Header/.test(e.role) && textOf(e).length > 0 && textOf(e).length < 40 && !/[,.]s/.test(textOf(e)))
    .sort((a, b) => a.cy - b.cy);
  return c.length ? textOf(c[0]) : '';
}
function effectOf(before, after, did) {
  const b = new Map(), a = new Map();
  for (const e of (before ? before.els : [])) if (textOf(e)) b.set(keyOf(e), e);
  for (const e of after.els) if (textOf(e)) a.set(keyOf(e), e);
  const appeared = [...a.keys()].filter(k => !b.has(k)).map(k => describe(a.get(k)));
  const gone = [...b.keys()].filter(k => !a.has(k)).map(k => describe(b.get(k)));
  const updated = [...a.keys()].filter(k => b.has(k) && (b.get(k).value !== a.get(k).value || b.get(k).selected !== a.get(k).selected || b.get(k).focused !== a.get(k).focused)).map(k => describe(a.get(k)));
  const t0 = screenTitle(before), t1 = screenTitle(after);
  let effect = 'unchanged';
  if (!before) effect = 'changed';
  else if (lc(before.app) !== lc(after.app)) effect = 'app';
  else if (after.sheet && !before.sheet) effect = 'sheet';
  else if (!after.sheet && before.sheet) effect = 'sheet-closed';
  else if (after.keyboard && !before.keyboard) effect = 'keyboard';
  else if (t1 && t1 !== t0 && gone.length) effect = 'navigated';
  else if (appeared.length || gone.length || updated.length) effect = 'changed';
  const eff = { did, effect, app: after.app || '(home or lock screen)', screen: t1, appeared: appeared.slice(0, 8), gone: gone.slice(0, 6), updated: updated.slice(0, 6) };
  if (appeared.length > 8) eff.moreAppeared = appeared.length - 8;
  if (after.keyboard) eff.keyboard = true;
  const foc = after.els.find(e => e.focused);
  if (foc) eff.focused = describe(foc);
  return eff;
}
function effLine(eff) {
  return '-> ' + eff.effect + (eff.screen ? ' [' + eff.screen + ']' : '') + (eff.effect === 'app' ? ' ' + eff.app : '')
    + (eff.appeared.length ? ' +' + eff.appeared.slice(0, 3).join(' +') : '') + (eff.gone.length ? ' -' + eff.gone.slice(0, 2).join(' -') : '')
    + (eff.updated.length ? ' ~' + eff.updated.slice(0, 2).join(' ~') : '');
}
// The read after an input (made anyway); an 'unchanged' gets one more look, because animations lag the touch.
async function settleEffect(before, did) {
  let after = await read(true);
  let eff = effectOf(before, after, did);
  if (eff.effect === 'unchanged') { await tools.wait({ seconds: 0.7 }); after = await read(true); eff = effectOf(before, after, did); }
  note('   ' + effLine(eff));
  S.lastEffect = eff;
  return eff;
}
const inSkill = () => S.depth > 0;

// ------------------------------------------------------------------ 2. verbs --------------------------------------------

async function sleep(seconds) {
  // Long waits are cut into pieces with a nudge between them, so the phone does not lock while a program waits.
  let left = Math.max(0.05, Math.min(600, seconds));
  while (left > 0) { const step = Math.min(left, 6); await tools.wait({ seconds: step }); left -= step; if (left > 0) await nudge(); }
}
// Wait for a block (default 6 s): every verb goes through here, so a program needs no sleeps between steps.
async function waitFor(sel, opts) {
  const o = typeof opts === 'number' ? { timeout: opts } : (opts || {});
  const timeout = (o.timeout === undefined ? 6 : o.timeout) * 1000, start = Date.now();
  let snap, first = true;
  for (;;) {
    snap = await read(!first);
    first = false;
    const list = query(snap, sel);
    if (o.gone) { if (!list.length) return true; }
    else if (list.length) { const e = o.strict ? pick(snap, sel, list) : list[0]; e.__el = true; return e; }
    if (Date.now() - start >= timeout) break;
    await sleep(0.25);
  }
  if (o.optional) return null;
  throw miss(snap, sel, o.gone ? `still on screen after ${timeout / 1000}s:` : `waited ${timeout / 1000}s, no block matches`);
}
async function exists(sel, timeout) { return !!(await waitFor(sel, { timeout: timeout || 0, optional: true, any: true })); }
async function find(sel) { const snap = await read(); return query(snap, sel); }
async function waitGone(sel, timeout) { return waitFor(sel, { gone: true, timeout: timeout === undefined ? 8 : timeout }); }
// First of several selectors to show up: returns its index (for branches: a sheet OR an alert OR the page).
async function waitAny(sels, timeout) {
  const start = Date.now(), limit = (timeout === undefined ? 8 : timeout) * 1000;
  let snap, first = true;
  for (;;) {
    snap = await read(!first); first = false;
    for (let i = 0; i < sels.length; i++) if (query(snap, sels[i]).length) return i;
    if (Date.now() - start >= limit) return -1;
    await sleep(0.25);
  }
}
function touched(keysOnly) { S.dirty = true; S.lastInput = Date.now(); S.lastActive = Date.now(); S.inputs++; if (!keysOnly) S.unguarded = true; }
async function tapAt(e, why) {
  const x = Math.max(1, Math.min(S.W - 2, e.cx)), y = Math.max(1, Math.min(S.H - 2, e.cy));
  await tools.tap({ x, y, verify: false });
  touched();
  S.lastTapTop = y < 120;
  note(`tap ${why || describe(e)}`);
}
// tap(selector, {expect, gone, timeout, optional}): waits for the block, taps its centre. With expect (a selector that
// must appear) or gone (one that must leave) the tap is checked and sent once more if nothing happened.
async function tap(sel, opts) {
  const o = opts || {};
  let e = await waitFor(sel, { timeout: o.timeout === undefined ? 3 : o.timeout, optional: true, strict: true });
  // Not on screen: a list may hold it further down (the tree only lists what is visible), so look there once.
  if (!e && !o.optional && o.scroll !== false) { e = await scrollTo(sel, { max: 8, optional: true }); if (e) note(`(scrolled down to find ${selText(sel)})`); }
  if (!e && !o.optional) throw miss(S.snap, sel, 'no block matches (also scrolled down to look):');
  if (!e) { note(`skip tap ${selText(sel)} (not there)`); return false; }
  if (!e.enabled && !o.force) throw new Error(`${describe(e)} is disabled: it cannot be tapped yet`);
  const before = S.snap;
  await tapAt(e);
  // Look once (the next verb reuses this read): if a notification stole the tap, the guard has put us back; tap again.
  S.hijacked = false;
  let eff = inSkill() ? (await read(true), null) : await settleEffect(before, 'tap ' + describe(e));
  if (S.hijacked) { S.hijacked = false; const again = await waitFor(sel, { timeout: 4, optional: true }); if (again) { await tapAt(again, 'again ' + describe(again)); eff = inSkill() ? (await read(true), null) : await settleEffect(before, 'tap again ' + describe(again)); } }
  if (o.expect !== undefined || o.gone !== undefined) {
    const ok = async t => o.expect !== undefined ? !!(await waitFor(o.expect, { timeout: t, optional: true, any: true })) : await waitFor(o.gone, { gone: true, timeout: t, optional: true });
    if (!(await ok(o.wait || 4))) {
      const again = query(await read(true), sel);
      if (again.length) { await tapAt(pick(S.snap, sel, again), 'again ' + describe(e)); }
      if (!(await ok(o.wait || 5))) throw miss(S.snap, o.expect !== undefined ? o.expect : o.gone, `tapped ${describe(e)} but ${o.expect !== undefined ? 'this never appeared:' : 'this never left:'}`);
    }
    if (!inSkill()) eff = effectOf(before, S.snap, 'tap ' + describe(e));
  }
  return eff || true;
}
async function longPress(sel, seconds) {
  const e = await waitFor(sel, { strict: true });
  await tools.long_press({ x: e.cx, y: e.cy, duration: seconds || 0.8, verify: false });
  touched(); note(`longPress ${describe(e)}`);
}
async function doubleTap(sel) {
  const e = await waitFor(sel, { strict: true });
  await tools.double_tap({ x: e.cx, y: e.cy, verify: false });
  touched(); note(`doubleTap ${describe(e)}`);
}
// key('cmd+n'), key('return'), key('escape'), key('cmd+shift+3'), key('down', 3): the held hardware keyboard.
const MOD = { cmd: 'command', command: 'command', ctrl: 'control', control: 'control', opt: 'option', option: 'option', alt: 'option', shift: 'shift' };
const KEYNAME = { enter: 'return', esc: 'escape', backspace: 'delete', del: 'delete', ' ': 'space', pagedown: 'page_down', pageup: 'page_up' };
// Keys go to whatever is in front: never press one into an app this program did not open (Return in a chat sends).
async function frontGuard(what) {
  // Only a touch or a launch can change the app in front, so keys after keys need no new read.
  if (!S.unguarded && S.snap) return;
  const snap = await read();
  S.unguarded = false;
  if (S.opened.size && !S.opened.has(lc(snap.app))) throw new Error(`refusing to ${what}: "${snap.app || 'the home screen'}" is in front and this program did not open it (use app.open first).\nScreen now:\n${rowsOf(snap, 30)}`);
}
async function key(combo, count) {
  const parts = lc(combo).split('+').map(s => s.trim()).filter(Boolean);
  const k = parts.pop(), mods = parts.map(m => { if (!MOD[m]) throw new Error(`unknown modifier "${m}" in key("${combo}")`); return MOD[m]; });
  await frontGuard(`press ${combo}`);
  const before = inSkill() ? null : await read();
  await tools.press_key({ key: KEYNAME[k] || k, ...(mods.length ? { modifiers: mods } : {}), ...(count > 1 ? { count } : {}), verify: false });
  touched(!/^(cmd|command)\+(h|tab|space)$/.test(lc(combo))); note(`key ${combo}${count > 1 ? ' x' + count : ''}`);
  return before ? await settleEffect(before, 'key ' + combo) : true;
}
const TYPABLE = /^[\x20-\x7e\n]*$/;
// type(text, {enter, clear, paste}): into the focused field. Plain ASCII is pressed on the keyboard (fast, and the
// clipboard is left alone, so a copied photo survives); anything else is pasted by Poki, which restores the clipboard.
async function type(text, opts) {
  const o = opts || {};
  text = str(text);
  const viaKeys = o.paste ? false : (o.keys ? TYPABLE.test(text) && !/\n/.test(text) : (TYPABLE.test(text) && text.length <= 160 && !/\n/.test(text)));
  await frontGuard('type');
  if (viaKeys) await tools.type_text({ text, keys: true, clear: !!o.clear, verify: false });
  else await tools.type_text({ text, clear: !!o.clear, verify: false });
  touched(true); note(`type ${JSON.stringify(text.length > 60 ? text.slice(0, 57) + '...' : text)}${viaKeys ? '' : ' (pasted)'}`);
  if (o.enter) await key('return');
}
// fill(selector, text, {enter}): tap the field, replace what it holds, optionally press Return.
async function fill(sel, text, opts) {
  const o = opts || {};
  const e = await waitFor(sel, { timeout: o.timeout, strict: true });
  const before = S.snap;
  if (!e.focused) await tapAt(e);
  await sleep(0.3);
  await type(text, { clear: true, enter: o.enter, paste: o.paste });
  return inSkill() ? true : await settleEffect(before, 'fill ' + describe(e));
}
async function swipe(from, to, ms) {
  const P = { top: [0.5, 0.2], bottom: [0.5, 0.8], left: [0.15, 0.5], right: [0.85, 0.5], center: [0.5, 0.5] };
  const pt = p => { const q = Array.isArray(p) ? p : P[p]; if (!q) throw new Error(`swipe takes 'top'|'bottom'|'left'|'right'|'center' or [fx, fy] fractions`); return [q[0] * S.W, q[1] * S.H]; };
  const a = pt(from), b = pt(to);
  await tools.swipe({ from_x: a[0], from_y: a[1], to_x: b[0], to_y: b[1], duration_ms: ms || 300, verify: false });
  touched(); note(`swipe ${from} -> ${to}`);
}
// scroll('down'): shows what is further down. scrollTo(selector): scrolls until the block is on screen.
async function scroll(direction, times) {
  for (let i = 0; i < (times || 1); i++) { await tools.scroll({ direction: direction || 'down', verify: false }); touched(); await sleep(0.5); }
  note(`scroll ${direction || 'down'}${times > 1 ? ' x' + times : ''}`);
}
async function scrollTo(sel, opts) {
  const o = opts || {};
  let before = '';
  for (let i = 0; i <= (o.max || 12); i++) {
    const snap = await read(true);
    const list = query(snap, sel);
    // On screen and clear of the bars, so a tap lands on it.
    const ok = list.filter(e => e.cy > 100 && e.cy < S.H - 90);
    if (ok.length) { const e = o.strict === false ? ok[0] : pick(snap, sel, ok); e.__el = true; return e; }
    if (snap.sig === before && i > 0) break;
    before = snap.sig;
    await tools.scroll({ direction: o.direction || 'down', verify: false }); touched(); await sleep(0.6);
  }
  if (o.optional) return null;
  throw miss(S.snap, sel, 'scrolled to the end, no block matches');
}
// settle(): wait until the screen stops changing (two equal reads) - for page loads and animations with no text to wait on.
async function settle(timeout, min) {
  const start = Date.now(), limit = (timeout === undefined ? 10 : timeout) * 1000;
  let prev = null;
  for (;;) {
    const snap = await read(true);
    if (prev !== null && snap.sig === prev && snap.els.length >= (min === undefined ? 1 : min)) return snap;
    prev = snap.sig;
    if (Date.now() - start >= limit) return snap;
    await sleep(0.35);
  }
}
// Everything readable on screen, top to bottom (labels and values), or the rows the planner sees.
async function screenText(force) {
  const snap = await read(force);
  return snap.els.filter(e => !(e.role === 'Key' && snap.keyboard)).map(e => e.label && e.value && e.value !== e.label ? `${e.label}: ${e.value}` : textOf(e)).filter(Boolean).join('\n');
}
async function rows(max) { return rowsOf(await read(true), max); }
async function has(text, timeout) { return exists(text, timeout); }
async function frontApp() { return (await read()).app; }
// ocrText(): the screen's text read from its pixels (PDFs, images, canvases, games: where the tree has no text).
async function ocrText() {
  const since = Date.now() - S.lastInput;
  if (since < 500) await tools.wait({ seconds: (500 - since) / 1000 });
  const d = await tools.list_elements({ source: 'ocr' });
  const lines = (d.elements || []).filter(e => e.label && e.frame).sort((a, b) => (a.frame.y - b.frame.y) || (a.frame.x - b.frame.x)).map(e => str(e.label).trim()).filter(Boolean);
  note(`ocr: ${lines.length} lines`);
  return lines.join('\n');
}
// The first match's text for a regex over the whole screen: readText(/iOS Version\s+(\S+)/) -> the capture.
async function readMatch(re, timeout) {
  const start = Date.now();
  for (;;) {
    const t = await screenText(true), m = t.match(re);
    if (m) return m[1] !== undefined ? m[1] : m[0];
    if (Date.now() - start > (timeout === undefined ? 5 : timeout) * 1000) return null;
    await sleep(0.3);
  }
}

// ------------------------------------------------------------------ 3. skills -------------------------------------------

const APPS = {
  notes: 'com.apple.mobilenotes', settings: 'com.apple.Preferences', safari: 'com.apple.mobilesafari', photos: 'com.apple.mobileslideshow',
  reminders: 'com.apple.reminders', 'voice memos': 'com.apple.VoiceMemos', voicememos: 'com.apple.VoiceMemos', calendar: 'com.apple.mobilecal',
  messages: 'com.apple.MobileSMS', mail: 'com.apple.mobilemail', maps: 'com.apple.Maps', music: 'com.apple.Music', clock: 'com.apple.mobiletimer',
  files: 'com.apple.DocumentsApp', camera: 'com.apple.camera', weather: 'com.apple.weather', calculator: 'com.apple.calculator', contacts: 'com.apple.MobileAddressBook',
  'app store': 'com.apple.AppStore', health: 'com.apple.Health', shortcuts: 'com.apple.shortcuts', translate: 'com.apple.Translate', stocks: 'com.apple.stocks',
  books: 'com.apple.iBooks', podcasts: 'com.apple.podcasts', wallet: 'com.apple.Passbook', phone: 'com.apple.mobilephone', facetime: 'com.apple.facetime',
};
const app = {
  // app.open('Notes') or a bundle id; fresh:true restarts it at its first screen.
  async open(name, opts) {
    const o = opts || {};
    const id = APPS[lc(name)] || (/^[\w-]+(\.[\w-]+)+$/.test(name) ? name : null);
    let r = null;
    // Poki sometimes cannot confirm the app came to the front (an overlay, a slow launch): look, and ask once more.
    for (let i = 0; i < 2; i++) {
      try { r = await tools.launch_app({ ...(id ? { bundle_id: id } : { name }), fresh: !!o.fresh && i === 0, verify: false }); break; }
      catch (e) { touched(); await tools.wait({ seconds: 1 }); if (i === 1) note(`open ${name}: Poki could not confirm the launch (${str(e.message).slice(0, 80)})`); }
    }
    touched(); note(`open ${name}${o.fresh ? ' (fresh)' : ''}`);
    await sleep(o.fresh ? 1.0 : 0.4);
    // The app asked for must be the app in front, by name, before anything is typed or tapped.
    const expect = APPS[lc(name)] ? lc(name).replace('voicememos', 'voice memos') : null;
    S.guarding = true;
    try {
      let snap = null;
      for (let i = 0; i < 6; i++) {
        snap = await read(true);
        if (!expect || lc(snap.app) === expect) break;
        if (i === 2) { try { await tools.launch_app(id ? { bundle_id: id } : { name }); } catch (e) {} touched(); }
        await tools.wait({ seconds: 0.7 });
      }
      if (expect && lc(snap.app) !== expect) throw new Error(`asked for ${name} but "${snap.app || 'the home or lock screen'}" is in front. Nothing was typed.\nScreen now:\n${rowsOf(snap, 30)}`);
      S.opened.add(lc(snap.app)); S.want = { name: snap.app, args: id ? { bundle_id: id } : { name } };
    } finally { S.guarding = false; }
    return r;
  },
  async close(name) { const id = APPS[lc(name)] || name; await tools.terminate_app({ bundle_id: id }); touched(); note(`close ${name}`); },
  async front() { return frontApp(); },
};
const device = {
  async home() {
    await tools.press_button({ button: 'home', verify: false }); touched(); note('home'); await sleep(0.6);
    S.guarding = true; try { const snap = await read(true); S.opened.add(lc(snap.app)); S.want = null; } finally { S.guarding = false; }
  },
  async back() { await tools.go_back({ verify: false }); touched(); note('back'); },
  async hideKeyboard() { try { await tools.hide_keyboard({}); } catch (e) {} touched(); },
  // A real screenshot into Photos (the hardware keyboard's Cmd-Shift-3).
  async screenshot() { await key('cmd+shift+3'); await sleep(1.5); note('screenshot -> Photos'); },
  async appSwitcher() { await tools.system_gesture({ gesture: 'app_switcher' }); touched(); },
  async openUrl(url) { await tools.open_url({ url }); touched(); note(`open url ${url}`); await sleep(1); },
};
const clipboard = {
  async get() { const c = await tools.get_clipboard({}); return c; },
  async text() { const c = await tools.get_clipboard({}); return str(c && c.text); },
  async set(text) {
    if (!str(text).trim()) throw new Error('clipboard.set got empty text: nothing to copy');
    await tools.set_clipboard({ text: str(text) }); note(`clipboard <- ${JSON.stringify(str(text).slice(0, 60))}`);
  },
  async paste() { await key('cmd+v'); await sleep(0.6); await alerts.allowPaste(); },
  async copy() { await key('cmd+c'); await sleep(0.4); },
};
const alerts = {
  // Any system alert or permission prompt in the way: press the named button, or the usual allowing one.
  async handle(button) {
    const snap = await read(true);
    const want = button ? [button] : ['Allow Paste', 'Allow', 'Allow While Using App', 'Allow Once', 'OK', 'Continue', 'Not Now', 'Close', 'Done', 'Got It'];
    for (const w of want) {
      const l = query(snap, { role: 'button', label: w, exact: true });
      if (l.length) { await tapAt(l[0], `alert button "${w}"`); await sleep(0.5); return w; }
    }
    return null;
  },
  async allowPaste() { const s = await read(true); const l = query(s, { label: 'Allow Paste', exact: true }); if (l.length) { await tapAt(l[0], 'Allow Paste'); await sleep(0.4); } },
};

// Lines of text into the focused field: Return between lines (a pasted newline can be eaten by a title field).
async function typeLines(text, opts) {
  const lines = str(text).split('\n');
  for (let i = 0; i < lines.length; i++) {
    if (lines[i]) await type(lines[i], opts);
    if (i < lines.length - 1) await key('return');
  }
}
const notes = {
  // notes.create('Title', 'body text', {paste: true}): a NEW note whose first line is the title; body lines follow;
  // paste:true then pastes the clipboard (text or a copied photo) under them. Ends back in the note, saved.
  async create(title, body, opts) {
    const o = opts || {};
    await app.open('Notes');
    await notes._newNote();
    await typeLines(title, { keys: true });
    if (o.paste) { await key('return'); await key('cmd+v'); await sleep(1.2); await alerts.allowPaste(); }
    if (body) { await key('return'); await typeLines(body); }
    await sleep(0.4);
    const first = str(title).split('\n')[0];
    const f = await waitFor({ role: 'field', value: first }, { timeout: 5, optional: true });
    if (!f) throw miss(S.snap, { role: 'field', value: first }, 'the new note does not hold its title:');
    await tap({ label: 'Done', region: 'top' }, { optional: true, timeout: 0 });
    note(`note "${first}" created${o.paste ? ' (clipboard pasted in)' : ''}`);
    return { title: first, text: f.value };
  },
  async _newNote() {
    // From the list, from inside a note, or from an empty note (its New note button is disabled: it IS the new note).
    for (let i = 0; i < 3; i++) {
      const snap = await read(true);
      const btn = query(snap, { role: 'button', label: 'New note', exact: true })[0];
      const field = query(snap, { role: 'field', label: 'Note' })[0];
      if (field && field.focused && !field.value) return;
      const editing = async t => {
        const start = Date.now();
        for (;;) {
          const now = await read(true), f = query(now, { role: 'field', label: 'Note' })[0];
          if (f && !f.value && (f.focused || query(now, { label: 'Done', role: 'button', region: 'top' }).length)) return true;
          if (Date.now() - start > t * 1000) return false;
          await sleep(0.3);
        }
      };
      if (btn && btn.enabled) { await tapAt(btn); if (await editing(5)) return; continue; }
      if (field && !field.value) { await tapAt(field); if (await editing(3)) return; continue; }
      await key('cmd+n'); await sleep(0.8);
    }
    throw miss(S.snap, 'New note', 'could not start a new note:');
  },
  // Add lines at the end of the note that is open (paste:true pastes the clipboard instead of typing).
  async append(text, opts) {
    const o = opts || {};
    const f = await waitFor({ role: 'field', label: 'Note' });
    if (!f.focused) { await tapAt(f); await sleep(0.5); }
    await key('cmd+down'); await key('return');
    if (o.paste) { await key('cmd+v'); await sleep(1.2); await alerts.allowPaste(); }
    if (text) await typeLines(text);
    await sleep(0.3);
    await tap({ label: 'Done', region: 'top' }, { optional: true, timeout: 0 });
  },
  // The text of the note that is open, and how many attachments (pasted photos) it holds.
  async read() {
    const snap = await read(true);
    const f = query(snap, { role: 'field', label: 'Note' })[0];
    // A pasted photo or file is one object-replacement character in the text.
    const text = f ? f.value : '';
    return { text, attachments: (text.match(/\uFFFC/g) || []).length };
  },
  // Back to the list of notes: returns the rows on screen, newest first ("Title, modified 21:25, first words...").
  // A row is known by its text, not its role: the same row reads as StaticText, Other or Button from one read to the next.
  _rows(snap) { return snap.els.filter(e => e.w > 250 && e.cy > 150 && e.cy < S.H - 90 && /, modified /.test(e.label)); },
  async list() {
    await app.open('Notes');
    for (let i = 0; i < 4; i++) {
      const snap = await read(true);
      if (notes._rows(snap).length || query(snap, { label: 'Folders', role: 'text' }).length) break;
      const done = query(snap, { label: 'Done', region: 'top' })[0];
      if (done) { await tapAt(done); await sleep(0.4); continue; }
      const back = query(snap, { role: 'button', region: 'top-left' })[0];
      if (back) { await tapAt(back); await sleep(0.7); } else break;
    }
    let snap = await read(true);
    if (!notes._rows(snap).length && query(snap, { label: 'Folders', role: 'text' }).length) { await tap({ role: 'button', label: 'Notes', exact: true }); await sleep(0.7); snap = await read(true); }
    // The list keeps its scroll: a search that scrolled down for a missing note left it in 2024, and the next
    // lookup then missed a note made a minute ago. Back to the top (the large title "Notes"/"All iCloud" row) first.
    for (let i = 0; i < 15; i++) {
      const before = snap.sig;
      await tools.scroll({ direction: 'up', verify: false }); touched(); await sleep(0.5);
      snap = await read(true);
      if (snap.sig === before) break;
    }
    return notes._rows(snap).map(e => e.label);
  },
  // True when a note whose title starts with this is in the list.
  async exists(title) { const l = await notes.list(); return l.some(t => lc(t).startsWith(lc(title))); },
  // Open the note whose row starts with this title (the list is scrolled if it is further down).
  async open(title) {
    await notes.list();
    const want = lc(title);
    let row = null;
    for (let i = 0; i < 6 && !row; i++) {
      row = notes._rows(await read(true)).find(e => lc(e.label).startsWith(want + ',') || lc(e.label).startsWith(want));
      if (!row) { await tools.scroll({ direction: 'down', verify: false }); touched(); await sleep(0.6); }
    }
    if (!row) throw miss(S.snap, { label: title }, 'no note in the list starts with');
    await tapAt(row);
    await waitFor({ role: 'field', label: 'Note' });
  },
};

const sheet = {
  // A share sheet / action sheet / context menu on screen: press the item with this label (scrolls the sheet if needed).
  async choose(label, opts) { await tap({ menu: label }, opts); },
  // Sheets and popovers leave with a downward swipe; context menus with their "Dismiss context menu" button.
  async dismiss() {
    const snap = await read(true);
    const d = query(snap, { label: 'Dismiss context menu' })[0];
    if (d) { await tapAt(d); await sleep(0.5); return; }
    await swipe([0.5, 0.12], [0.5, 0.95], 250); await sleep(0.7);
  },
};
const menu = {
  // Long-press a block, then pick an item of the context menu that opens: menu.longPressChoose('Bench A', 'Delete').
  async longPressChoose(target, item, seconds) {
    await longPress(target, seconds || 0.9);
    await tap({ menu: item }, { timeout: 4 });
  },
  // A "More" (...) button, then an item of its menu.
  async moreChoose(item, moreSel) { await tap(moreSel || { label: 'More', role: 'button', region: 'top' }); await tap({ menu: item }, { timeout: 4 }); },
};
const spotlight = {
  // Search the phone (Cmd-Space) and open the top hit: the way to reach an app that is not in the APPS table.
  async open(name) {
    await device.home();
    await key('cmd+space'); await sleep(0.8);
    await type(name); await sleep(1.2);
    await key('return'); await sleep(1.5);
    S.guarding = true; try { const snap = await read(true); S.opened.add(lc(snap.app)); S.want = { name: snap.app, args: { name } }; } finally { S.guarding = false; }
    note(`spotlight -> ${S.snap.app}`);
    return S.snap.app;
  },
};

const safari = {
  // safari.open('apple.com') or a search phrase: a NEW tab unless newTab:false, waits for the page, returns {url, title}.
  async open(urlOrQuery, opts) {
    const o = opts || {};
    await app.open('Safari');
    if (o.newTab !== false) { await key('cmd+t'); await sleep(0.7); }
    await key('cmd+l'); await sleep(0.5);
    await type(urlOrQuery, { keys: true });
    await key('return');
    await sleep(1.2);
    await safari.loaded();
    note(`safari: ${urlOrQuery}`);
    return o.title === false ? { url: await safari.url() } : { url: await safari.url(), title: await safari.title() };
  },
  async search(query) { return safari.open(query, { title: false }); },
  async newTab() { await app.open('Safari'); await key('cmd+t'); await sleep(0.7); },
  // Close the tab in front (Cmd-W); the tab before it comes forward.
  async closeTab() { await app.open('Safari'); await key('cmd+w'); await sleep(1.0); await safari.unfocus(); note('safari: closed the tab in front'); },
  // The page has stopped changing. A page that focuses its own search box hides Safari's bar: step out of the box.
  async loaded(timeout) { await settle(timeout || 12, 6); await safari.unfocus(); },
  async unfocus() {
    const snap = await read();
    if (!query(snap, { label: 'Address', role: 'field' }).length) {
      const done = query(snap, { label: 'Done', role: 'button', region: 'bottom' })[0];
      if (done) { await tapAt(done); await sleep(0.5); }
    }
  },
  async url() { const e = await waitFor({ label: 'Address', role: 'field' }, { timeout: 3, optional: true }); return e ? clean(e.value) : ''; },
  // The page's own title, read off the share sheet's header (then the sheet is closed).
  async title() {
    await safari.unfocus();
    await tap('Page Menu', { expect: { label: 'Share', role: 'button' } });
    await tap({ label: 'Share', role: 'button' }, { expect: 'Copy' });
    const snap = await read();
    const head = snap.els.filter(e => e.role === 'Other' && e.cy < query(snap, 'Copy')[0].cy && e.label);
    const title = head.length ? clean(head[0].label) : '';
    await sheet.dismiss();
    await waitFor({ label: 'Address', role: 'field' }, { timeout: 4, optional: true });
    note(`safari title: "${title}"`);
    return title;
  },
  // Titles of the open tabs in this tab group, as the tab overview lists them.
  async tabs() {
    await safari.unfocus();
    await tap('Tabs', { expect: { label: /Tab Group/ } });
    const snap = await read();
    const titles = snap.els.filter(e => e.role === 'Other' && e.label && e.cy > 100 && e.cy < S.H - 110).map(e => clean(e.label));
    const count = (snap.els.map(e => e.label).join(' ').match(/(\d+) Tabs?, Tab Group/) || [])[1];
    await key('escape'); await sleep(0.7);
    return { visible: titles, count: count ? Number(count) : null };
  },
  // The readable text of the page: {pages: n} reads n screens (scrolling down). Links and headings included.
  // A PDF or an image page has no text in the tree: its screens are read from the pixels (OCR at full resolution).
  async readPage(opts) {
    const o = opts || {};
    const seen = new Set(), out = [];
    let ocr = false;
    for (let p = 0; p < (o.pages || 1); p++) {
      if (!ocr) {
        const snap = await read(true);
        for (const e of snap.els) {
          if (!['StaticText', 'Link', 'Heading', 'Other', 'TextView'].includes(e.role)) continue;
          if (e.cy > S.H - 100 && !snap.keyboard) continue;
          const t = clean(textOf(e)).replace(/\[Highlight (start|end)\]/g, '').replace(/\s+/g, ' ').trim();
          if (t.length < 2 || seen.has(t)) continue;
          seen.add(t); out.push(t);
        }
        if (p === 0 && out.join(' ').length < 200) { ocr = true; out.length = 0; }
      }
      if (ocr) {
        // OCR gives wrapped lines: a paragraph is its lines joined, so a sentence that wraps is whole again.
        const lines = (await ocrText()).split('\n').filter(l => !seen.has(l) && !/^\d{1,2}:\d{2}$/.test(l));
        lines.forEach(l => seen.add(l));
        out.push(lines.join(' '));
      }
      if (p < (o.pages || 1) - 1) { await tools.scroll({ direction: 'down', verify: false }); touched(); await sleep(0.7); }
    }
    S.pageByOcr = ocr;
    return out.join('\n');
  },
  // Sentences on the page (one screen, or opts.pages) that match a pattern, longest first: whole sentences only
  // (capital first, full stop last, 7+ words). [] when the page has none: open another result.
  async sentences(pattern, opts) {
    const text = await safari.readPage(opts);
    const re = pattern instanceof RegExp ? pattern : new RegExp(str(pattern).replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'i');
    const wordy = x => (x.match(/[A-Za-z]{2,}/g) || []).length >= 6 && (x.match(/[A-Za-z ,]/g) || []).length / x.length > 0.8;
    const whole = [...new Set(text.split('\n').flatMap(l => l.split(/(?<=[.!?])\s+(?=[A-Z"'(])/)).map(x => x.trim())
      .filter(x => x.split(' ').length >= 7 && x.length <= 400 && /^[A-Z"'(]/.test(x) && /[.!?]$/.test(x) && wordy(x)))];
    const hit = whole.filter(x => re.test(x)).sort((a, b) => b.length - a.length);
    note(`sentences: ${hit.length} match ${re}, ${whole.length} on the page${S.pageByOcr ? ' (OCR)' : ''}`);
    // orAny: when none matches, the page's other sentences (the task may only need "a sentence from this page").
    return hit.length || !(opts && opts.orAny) ? hit : whole.sort((a, b) => b.length - a.length);
  },
  // The results on the search page that is open: [{title, site, pdf}] in page order (reads `pages` screens, default 4).
  // A result's title is a level-3 heading link; "PDF" above it marks a file, which has no readable text.
  async results(opts) {
    const o = opts || {}, out = [], seen = new Set();
    for (let p = 0; p < (o.pages || 4); p++) {
      const snap = await read(true);
      for (const e of snap.els) {
        if (e.role !== 'Link' || e.value !== '3' || seen.has(e.label)) continue;
        const above = snap.els.filter(x => x.cy < e.cy && e.cy - x.cy < 75 && Math.abs(x.cy - e.cy) > 4);
        seen.add(e.label);
        out.push({ title: e.label, pdf: above.some(x => x.role === 'Link' && x.label === 'PDF') || /\bpdf\b/i.test(e.label),
          site: (above.filter(x => x.role === 'Link' && /^https?:/.test(x.label)).map(x => x.label.replace(/^https?:\/\//, ''))[0] || '') });
      }
      if (p < (o.pages || 4) - 1) { await tools.scroll({ direction: 'down', verify: false }); touched(); await sleep(0.7); }
    }
    for (let p = 1; p < (o.pages || 4); p++) { await tools.scroll({ direction: 'up', verify: false }); touched(); await sleep(0.4); }
    note(`safari results: ${out.length} (${out.filter(r => r.pdf).length} PDFs)`);
    return out;
  },
  // Open a result: n-th readable one (PDFs skipped), or by title (a string/RegExp). A page with no readable text
  // is left again and the next result is tried. Returns {url, result}.
  async openResult(which) {
    const list = await safari.results();
    const byTitle = typeof which === 'string' || which instanceof RegExp;
    // Web pages first, PDFs after them (a PDF is read by OCR: slower, and its sentences can carry a wrong letter).
    let cands = byTitle ? list.filter(r => tier(r.title, which) >= 0) : [...list.filter(r => !r.pdf), ...list.filter(r => r.pdf)].slice(which || 0);
    if (!cands.length) throw new Error(`no result ${byTitle ? 'titled ' + selText(which) : 'left'} among: ${list.map(r => r.title + (r.pdf ? ' [PDF]' : '')).join(' | ')}`);
    const tried = [];
    for (const r of cands.slice(0, 4)) {
      const e = await scrollTo({ role: 'link', label: r.title, exact: true }, { max: 6, optional: true, strict: false });
      if (!e) continue;
      tried.push(r.title);
      await tapAt(e);
      await sleep(r.pdf ? 3.5 : 1.5);
      await safari.loaded();
      const url = await safari.url();
      let body = (await read()).els.filter(x => ['StaticText', 'Link', 'Heading'].includes(x.role)).map(textOf).join(' ');
      let how = '';
      if (body.length < 300) { body = await ocrText(); how = ' (a PDF: its text is read by OCR)'; }
      if (body.length >= 300 && /\./.test(url) && !/\s/.test(url)) { note(`safari result: "${r.title.slice(0, 50)}" at ${url}${how}`); return { url, result: r.title, pdf: !!how }; }
      note(`safari result "${r.title.slice(0, 40)}" has no readable text: leaving it, next one`);
      // (a result can open in the same tab or in a new one whose Back is disabled)
      const back = await waitFor({ label: 'Back', role: 'button', region: 'bottom' }, { timeout: 2, optional: true });
      if (back && back.enabled) await tapAt(back); else await key('cmd+w');
      await sleep(1.2); await safari.loaded(8);
    }
    throw new Error(`no readable result page among: ${tried.join(' | ')}. All results: ${list.map(r => r.title + (r.pdf ? ' [PDF]' : '')).join(' | ')}`);
  },
  async back() { await app.open('Safari'); await tap({ label: 'Back', role: 'button', region: 'bottom' }); await safari.loaded(8); },
};

const photos = {
  // The newest item in the library (a screenshot just taken is this one), opened in the viewer.
  async openLatest() {
    await app.open('Photos', { fresh: true });
    await waitFor({ role: 'image' }, 8);
    await sleep(0.8);
    await tap({ role: 'image', last: true }, { expect: { label: 'Share', role: 'button' } });
    return photos.info();
  },
  // Search the library ('cat', 'screenshot', 'beach 2025'): returns how many results; the grid is left on screen.
  async search(query) {
    await app.open('Photos', { fresh: true });
    await tap({ label: 'Search', role: 'button', region: 'bottom' }, { expect: { role: 'search' } });
    const f = await waitFor({ role: 'search' });
    if (!f.focused) { await tapAt(f); await sleep(0.4); }
    await type(query, { keys: true });
    const hit = await waitFor({ label: /\d+ Results?|No Results/i }, { timeout: 10, optional: true });
    await sleep(0.6);
    const n = hit ? Number((hit.label.match(/([\d,]+) Result/) || [0, '0'])[1].replace(/,/g, '')) : 0;
    note(`photos search "${query}": ${n} results`);
    return { results: n };
  },
  // Open the n-th result of the search grid (photos only unless kind:'any'), in the viewer.
  async openResult(n, opts) {
    const o = opts || {};
    const snap = await read(true);
    const grid = snap.els.filter(e => e.role === 'Image' && (o.kind === 'any' ? /Photo|Video/.test(e.label) : /Photo/.test(e.label)) && e.w > 60 && e.cy > 120 && e.cy < S.H - 110);
    if (!grid.length) throw miss(snap, { role: 'image', label: 'Photo' }, 'no photo in the grid:');
    await tapAt(grid[Math.min(n || 0, grid.length - 1)]);
    await waitFor({ label: 'Share', role: 'button' }, 6);
    return photos.info();
  },
  // What the viewer says about the item in front: {when, position}.
  async info() {
    const snap = await read();
    const top = snap.els.filter(e => e.role === 'StaticText' && e.cy < 112).map(e => e.label);
    const pos = snap.els.find(e => /Photo chooser/i.test(e.label));
    return { when: top.join(' '), position: pos ? pos.value : '' };
  },
  // Copy the item in the viewer to the clipboard (More > Copy); checks the clipboard now holds an image.
  async copy() {
    await tap({ label: 'More', role: 'button', region: 'top' }, { expect: { label: 'Copy', role: 'button' } });
    await tap({ label: 'Copy', role: 'button', exact: true });
    await sleep(0.7);
    const c = await tools.get_clipboard({});
    if (!c || !c.contains_image) throw new Error('Photos > More > Copy ran but the clipboard holds no image');
    note('photo copied to the clipboard');
    return true;
  },
  async share(target) { await tap({ label: 'Share', role: 'button' }, { expect: 'Copy Photo' }); await sheet.choose(target); },
};

const voiceMemos = {
  // Record for N seconds, stop, and (optionally) name the recording. Ends on the list with the new memo expanded.
  async record(seconds, name) {
    await app.open('Voice Memos', { fresh: true });
    await tap({ label: 'Record', role: 'button' }, { expect: { label: 'Stop', role: 'button' } });
    await sleep(seconds);
    await tap({ label: 'Stop', role: 'button' }, { expect: { label: 'More', role: 'button', region: 'top' }, wait: 6 });
    const f = await waitFor({ role: 'field', region: 'top' }, { timeout: 4, optional: true });
    const auto = f ? f.value || f.label : '';
    note(`voice memo recorded (${seconds}s) as "${auto}"`);
    if (name) await voiceMemos.rename(name);
    return { name: name || auto };
  },
  // Rename the expanded recording (More > Rename; a tap on the title itself starts multi-select instead).
  async rename(name) {
    await tap({ label: 'More', role: 'button', region: 'top' }, { expect: { label: 'Rename', role: 'button' } });
    await tap({ label: 'Rename', role: 'button' }, { expect: { role: 'field', focused: true } });
    await type(name, { clear: true, keys: true });
    await key('return');
    await waitFor({ role: 'field', value: name }, 5);
    note(`voice memo renamed "${name}"`);
  },
  // Names (with date/time and length) of the recordings on screen.
  async list() {
    await app.open('Voice Memos');
    const snap = await read(true);
    const rowsNow = snap.els.filter(e => (e.role !== 'TextField' && /\d+ (second|minute|hour)/.test(e.value)) || (e.role === 'TextField' && e.cy < 300)).map(e => clean(textOf(e)));
    return rowsNow;
  },
};

const settings = {
  // Walk a path of rows from the first screen: settings.go('General', 'About'). Read-only: it only opens pages.
  async go(...path) {
    await app.open('Settings', { fresh: true });
    for (const p of path.flat()) { await tap({ label: p, role: ['Button', 'Cell', 'StaticText'] }); await sleep(0.8); }
    await settle(4);
    return rows(60);
  },
  // Straight to a page by deep link: about, storage, general, wifi, bluetooth, battery, display, sounds, notifications,
  // privacy, keyboard, software_update, cellular, focus, screen_time, accessibility, wallpaper, siri, camera, safari.
  async open(page) {
    const P = { about: 'General&path=About', storage: 'General&path=STORAGE_MGMT', general: 'General', wifi: 'WIFI', bluetooth: 'Bluetooth', battery: 'BATTERY_USAGE',
      display: 'DISPLAY', sounds: 'Sounds', notifications: 'NOTIFICATIONS_ID', privacy: 'Privacy', keyboard: 'General&path=Keyboard', software_update: 'General&path=SOFTWARE_UPDATE_LINK',
      cellular: 'MOBILE_DATA_SETTINGS_ID', focus: 'DO_NOT_DISTURB', screen_time: 'SCREEN_TIME', accessibility: 'ACCESSIBILITY', wallpaper: 'Wallpaper', siri: 'SIRI', camera: 'CAMERA', safari: 'SAFARI' };
    const path = P[lc(page).replace(/[ -]/g, '_')];
    if (!path) throw new Error(`settings.open knows ${Object.keys(P).join(', ')}; for another page use settings.go('General', '...')`);
    try { await tools.open_url({ url: 'prefs:root=' + path }); } catch (e) { note(`settings deep link failed (${str(e.message).slice(0, 60)}): walking there`); }
    touched(); await sleep(0.8);
    S.guarding = true; try { const snap = await read(true); S.opened.add(lc(snap.app)); S.want = { name: snap.app, args: { bundle_id: APPS.settings } }; } finally { S.guarding = false; }
    if (lc(S.snap.app) !== 'settings') throw new Error(`asked for Settings but "${S.snap.app}" is in front`);
    note(`settings: ${page}`);
  },
  // {iosVersion, modelName, capacity, available} from General > About.
  async about() {
    await settings.open('about');
    await waitFor({ label: /iOS Version/ }, 8);
    const t = await screenText();
    const g = re => (t.match(re) || [])[1] || '';
    const r = { iosVersion: g(/iOS Version, ([\d.]+)/), modelName: g(/Model Name, (.+)/), capacity: g(/Capacity, (.+)/), available: g(/Available, (.+)/) };
    note(`settings about: iOS ${r.iosVersion}, ${r.modelName}`);
    return r;
  },
  // {used: '212.91 GB of 256 GB used', usedGB, totalGB} from General > iPhone Storage.
  async storage() {
    await settings.open('storage');
    const used = await readMatch(/([\d.,]+ [GMT]B of [\d.,]+ [GMT]B used)/, 15);
    if (!used) throw new Error('iPhone Storage did not show "X GB of Y GB used" within 15 s');
    const m = used.match(/([\d.,]+) ([GMT]B) of ([\d.,]+) ([GMT]B)/);
    note(`settings storage: ${used}`);
    return { used, usedGB: m ? m[1] : '', totalGB: m ? m[3] : '' };
  },
};

const reminders = {
  // reminders.create('Buy milk', {date: 'tomorrow', time: '09:00'}): date is today | tomorrow | weekend | next week;
  // time is one of 09:00 12:00 15:00 18:00 21:00 (the quick menu's). Returns the row text as the list shows it.
  async create(title, opts) {
    const o = opts || {};
    await app.open('Reminders', { fresh: true });
    await tap({ label: 'New Reminder', role: 'button' }, { expect: { role: 'field', label: 'Title' } });
    await type(title, { keys: true });
    if (o.date) {
      const want = { today: /^Today/, tomorrow: /^Tomorrow/, weekend: /^This Weekend/, 'this weekend': /^This Weekend/, 'next week': /^Next Week/ }[lc(o.date)];
      if (!want) throw new Error(`reminders.create date is today | tomorrow | weekend | next week (got "${o.date}"); for another date use "Edit Details"`);
      await tap({ label: 'Date', role: 'button' }, { expect: { label: want } });
      await tap({ label: want, role: 'button' }, { expect: { label: 'Time', role: 'button' } });
    }
    if (o.time) {
      const hh = str(o.time).replace(/^(\d):/, '0$1:').slice(0, 5);
      await tap({ label: 'Time', role: 'button' }, { expect: { label: /^\d\d:00/ } });
      const item = await waitFor({ label: new RegExp('^' + hh), role: 'button' }, { timeout: 2, optional: true });
      if (!item) { await sheet.dismiss(); throw new Error(`the Time menu offers 09:00 12:00 15:00 18:00 21:00, not ${o.time}: use "Edit Details" for a custom time`); }
      await tapAt(item); await sleep(0.5);
    }
    await tap({ label: 'Done', role: 'button', region: 'top' });
    // The new row can land below the fold of a long list (a replay failed here once): look, then scroll for it.
    const rowSel = { label: new RegExp('^' + str(title).replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + ',') };
    const row = (await waitFor(rowSel, { timeout: 4, optional: true })) || (await scrollTo(rowSel, { max: 6, strict: false }));
    note(`reminder: ${row.label}`);
    return { row: row.label };
  },
  async list() { await app.open('Reminders'); const snap = await read(true); return snap.els.filter(e => /, (Incomplete|Completed)/.test(e.label)).map(e => e.label); },
};

// ------------------------------------------------------------------ pickers ------------------------------------------
// iOS 27 wheels read as Adjustable with a meaningless value ("4997"); typing digits into them does nothing (probed
// 2026-12-01 in Calendar). What works: one short upward swipe (5% of the screen) moves a wheel one row forward, and
// the button the wheel belongs to ("06:00") shows the real value. So: swipe by the difference, read the button, fix.
const MONTHS = ['January','February','March','April','May','June','July','August','September','October','November','December'];
const WEEKDAYS = ['Sunday','Monday','Tuesday','Wednesday','Thursday','Friday','Saturday'];
function toDate(d) {
  if (d instanceof Date) return d;
  const now = new Date(), t = lc(d);
  if (t === 'today') return now;
  if (t === 'tomorrow') return new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
  const m = str(d).match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (m) return new Date(+m[1], +m[2] - 1, +m[3]);
  const p = new Date(str(d));
  if (isNaN(p)) throw new Error('picker.date: give a date as "today", "tomorrow", "YYYY-MM-DD" or a Date (got "' + d + '")');
  return p;
}
const hhmm = s => { const m = str(s).match(/(\d{1,2}):(\d{2})/); return m ? [+m[1], +m[2]] : null; };
async function wheelSwipe(wheel, rows) {
  const fx = wheel.cx / S.W, fy = wheel.cy / S.H, step = 0.05;
  for (let i = 0; i < Math.abs(rows); i++) await tools.swipe({ from_x: wheel.cx, from_y: wheel.cy, to_x: wheel.cx, to_y: wheel.cy + (rows > 0 ? -1 : 1) * step * S.H, duration_ms: 260, verify: false });
  touched();
}
const picker = {
  // picker.time(fieldSel, '15:30'): fieldSel is the time button ('06:00' as shown, or {label: /^\d\d:\d\d$/, nth: 0}).
  async time(fieldSel, target) {
    const want = hhmm(target);
    if (!want) throw new Error('picker.time: give "HH:MM" (got "' + target + '")');
    let field = await waitFor(fieldSel, { strict: true });
    const fieldNth = query(S.snap, { label: /^\d{1,2}:\d{2}$/ }).findIndex(e => e.cy === field.cy && e.cx === field.cx);
    const findField = async () => { const all = query(await read(true), { label: /^\d{1,2}:\d{2}$/ }); return all[Math.max(0, fieldNth)] || all[0]; };
    // time wheels are the unlabelled Adjustables; a date grid's "Month" Adjustable is not one (2026-12-01)
    // the wheels of THIS field: the unlabelled Adjustables nearest below its button (start and end rows each open their
    // own pair at the same x - picking by x alone moved the start while setting the end, 2026-12-01)
    const timeWheels = snap => {
      const f = (query(snap, { label: /^\d{1,2}:\d{2}$/ })[Math.max(0, fieldNth)]) || field;
      const ws = snap.els.filter(e => e.role === 'Adjustable' && !e.label && e.cy > f.cy);
      if (!ws.length) return [];
      const top = Math.min(...ws.map(e => e.y));
      return ws.filter(e => Math.abs(e.y - top) < 25).sort((a, b) => a.cx - b.cx);
    };
    if (timeWheels(await read(true)).length < 2) { await tapAt(field, 'open ' + describe(field)); await sleep(0.8); }
    // Tap a row of the wheel: one row is ~34 pt from the selection band, a tap there selects it (no momentum, unlike a
    // swipe). Up to 3 rows a tap, read the button, repeat. (Measured 2026-12-01: +34 pt -> +1 h, +68 -> +2 h, -34 -> -1 h;
    // the first tap on a wheel can be swallowed as focus - the loop just taps again.)
    const ROW = 34;
    const cur = async () => { await sleep(0.55); S.dirty = true; return hhmm((await findField()).label); };
    const settleWheel = async (idx, goal, mod) => {
      let step = idx === 0 ? 1 : 5;
      for (let n = 0; n < 16; n++) {
        const now = await cur();
        let d = goal - now[idx]; if (d > mod / 2) d -= mod; if (d < -mod / 2) d += mod;
        const rows = Math.round(d / step);
        if (!rows) return;
        const k = Math.max(-2, Math.min(2, rows));  // 3 rows (102 pt) from the band did nothing on 2026-12-01; 1-2 rows work
        const w = timeWheels(S.snap)[idx];
        await tools.tap({ x: w.cx, y: w.cy + k * ROW, verify: false }); touched();
        if (idx === 1 && n === 0) { const m2 = (await cur())[1]; const moved = ((m2 - now[1]) + 90) % 60 - 30; if (moved && Math.sign(moved) === Math.sign(k)) step = Math.max(1, Math.round(Math.abs(moved) / Math.abs(k))); }
      }
      throw new Error('picker.time: the ' + (idx ? 'minute' : 'hour') + ' wheel did not reach ' + goal);
    };
    await settleWheel(0, want[0], 24);
    await settleWheel(1, want[1], 60);
    field = await findField();
    if (hhmm(field.label)[0] === want[0] && hhmm(field.label)[1] === want[1]) { note('picker.time -> ' + field.label); return field.label; }
    const last = await findField();
    throw new Error('picker.time: wanted ' + target + ' but the button shows ' + (last && last.label));
  },
  // picker.date(fieldSel, 'tomorrow' | 'YYYY-MM-DD'): taps the date button, then the day's button in the grid
  // ("Wednesday, December 2"; today's reads "Today, Tuesday, December 1"), moving months when needed.
  async date(fieldSel, target) {
    const d = toDate(target);
    const day = new RegExp('(^|, )' + WEEKDAYS[d.getDay()] + ', ' + MONTHS[d.getMonth()] + ' ' + d.getDate() + '$');
    // the first tap can only dismiss the keyboard: expect the month grid ("Month" Adjustable), tap again if not
    // The date button toggles its grid, so never tap twice blindly: tap, wait up to 5 s for the grid ("Month"); only if
    // it is truly not there (the first tap was spent dismissing the keyboard) tap once more. (2026-12-01: a 2.5 s check
    // missed a slow grid and the retry closed it again.)
    if (!(await exists({ label: day }, 0.5))) {
      await tap(fieldSel);
      if (!(await exists({ label: 'Month' }, 5)) && !(await exists({ label: day }, 0.5))) { await tap(fieldSel); await waitFor({ label: 'Month' }, 5); }
    }
    for (let i = 0; i < 13 && !(await exists({ label: day }, 1)); i++) {
      const fwd = d > new Date();
      const nav = (await find({ label: fwd ? /next month/i : /previous month/i }))[0];
      if (!nav) throw new Error('picker.date: ' + MONTHS[d.getMonth()] + ' ' + d.getDate() + ' is not in the grid and there is no month button');
      await tapAt(nav, 'month ' + (fwd ? 'forward' : 'back')); await sleep(0.5);
    }
    await tap({ label: day });
    note('picker.date -> ' + MONTHS[d.getMonth()] + ' ' + d.getDate());
    return d.toDateString();
  },
};

// ------------------------------------------------------------------ forms --------------------------------------------
// A form is rows: a label and the controls on its line. form.read() -> {label: {kind, value}}; form.set({...}) sets
// every field by its kind in one call. (2026-12-01, user: "why is multi-level form input not a single scriptable
// system".) Kinds: text (a field), switch, date/time (buttons on the label's row, set with the pickers), menu
// ("Repeat, Never": opens and chooses), button (a row that opens a page).
const DATE_RE = /^[A-Z][a-z]{2} \d{1,2}, \d{4}$/, TIME_RE = /^\d{1,2}:\d{2}$/;
function formFields(snap) {
  const out = {};
  const sameRow = (a, b) => Math.abs(a.cy - b.cy) < 14;
  for (const e of snap.els) {
    if (FIELD_ROLES.includes(e.role) && e.label) out[e.label] = { kind: 'text', value: e.value, el: e };
    else if (/Switch|Toggle/.test(e.role) && e.label) out[e.label] = { kind: 'switch', value: e.value === '1', el: e };
    else if (e.role === 'Button' && /^[^,]+, [^,]+$/.test(e.label) && !DATE_RE.test(e.label)) {
      const [k, v] = e.label.split(', ');
      if (!out[k]) out[k] = { kind: 'menu', value: v, el: e };
    }
  }
  for (const lab of snap.els.filter(e => e.role === 'StaticText' && e.label && e.label.length < 30)) {
    const row = snap.els.filter(e => e !== lab && e.role === 'Button' && sameRow(e, lab) && e.cx > lab.cx);
    const d = row.find(e => DATE_RE.test(e.label)), t = row.find(e => TIME_RE.test(e.label));
    if (d || t) out[lab.label] = { kind: 'datetime', value: { date: d && d.label, time: t && t.label }, el: lab, dateEl: d, timeEl: t };
  }
  return out;
}
// Choose an item of the menu that is open: exact, then a known synonym (one app says "Weekly", the next "Every
// Week" - Calendar's event and reminder menus differ, 2026-12-01), then contains; else list what the menu offers.
const SYNONYMS = { daily: ['every day'], weekly: ['every week'], biweekly: ['every 2 weeks'], fortnightly: ['every 2 weeks'], monthly: ['every month'], yearly: ['every year'], annually: ['every year'], never: ['none'], none: ['never'] };
async function menuChoose(want) {
  const w = lc(want);
  await waitFor({ role: 'button' }, 3);
  const items = S.snap.els.filter(e => /Button|MenuItem|Cell/.test(e.role) && e.label && !/^Dismiss/.test(e.label));
  const pickIt = items.find(e => lc(e.label) === w) || items.find(e => (SYNONYMS[w] || []).includes(lc(e.label)))
    || items.find(e => lc(e.label).includes(w)) || items.find(e => w.includes(lc(e.label)));
  if (!pickIt) throw new Error('menu has no "' + want + '": it offers ' + items.slice(0, 20).map(e => '"' + e.label + '"').join(', '));
  await tapAt(pickIt, 'choose ' + describe(pickIt));
  await sleep(0.5);
  return pickIt.label;
}
const form = {
  async read() {
    const f = formFields(await read(true));
    const plain = {};
    for (const k of Object.keys(f)) plain[k] = { kind: f[k].kind, value: f[k].value };
    return plain;
  },
  // form.set({Title: 'Dentist', Starts: {date: 'tomorrow', time: '10:00'}, Ends: {time: '11:30'}, 'All-day': false,
  //           Repeat: 'Weekly'}) -> form.read() afterwards. Fields are set in the order given.
  async set(spec) {
    for (const key of Object.keys(spec)) {
      const want = spec[key];
      const fields = formFields(await read(true));
      const name = Object.keys(fields).find(k => k === key) || Object.keys(fields).find(k => lc(k) === lc(key)) || Object.keys(fields).find(k => lc(k).startsWith(lc(key)));
      if (!name) throw new Error('form.set: no field "' + key + '" on this screen. Fields: ' + Object.keys(fields).join(', '));
      const f = fields[name];
      if (f.kind === 'text') { await fill({ role: f.el.role, label: f.el.label }, str(want)); }
      else if (f.kind === 'switch') { if (!!want !== f.value) await tapAt(f.el, 'switch ' + name); }
      else if (f.kind === 'menu') {
        if (lc(f.value) !== lc(want)) {
          // tap (not tapAt): an open wheel can push the row off screen, and tap scrolls to find it
          await tap({ role: 'Button', label: f.el.label, exact: true });
          await menuChoose(want);
        }
      } else if (f.kind === 'datetime') {
        const w = typeof want === 'object' ? want : (TIME_RE.test(str(want)) ? { time: want } : { date: want });
        const nthOf = (re, el) => query(S.snap, { label: re }).findIndex(x => Math.abs(x.cy - el.cy) < 3 && Math.abs(x.cx - el.cx) < 3);
        if (w.date && f.dateEl) await picker.date({ label: DATE_RE, nth: Math.max(0, nthOf(DATE_RE, f.dateEl)) }, w.date);
        if (w.time) { const tf = formFields(await read(true))[name].timeEl; await picker.time({ label: TIME_RE, nth: Math.max(0, nthOf(TIME_RE, tf)) }, w.time); }
      }
      note('form ' + name + ' = ' + JSON.stringify(want));
    }
    return await form.read();
  },
};

const calendar = {
  // calendar.create(title, {date: 'tomorrow', start: '15:00', end: '16:00'}) -> the day cell's value after saving
  async create(title, opts) {
    const o = opts || {};
    await app.open('Calendar', { fresh: true });
    await key('cmd+n');
    await waitFor({ role: 'field', label: 'Title' }, 6);
    await type(title, { keys: true });
    if (o.date) await picker.date({ label: /^[A-Z][a-z]{2} \d{1,2}, \d{4}$/, nth: 0 }, o.date);
    if (o.start) await picker.time({ label: /^\d{1,2}:\d{2}$/, nth: 0 }, o.start);
    if (o.end) await picker.time({ label: /^\d{1,2}:\d{2}$/, nth: 1 }, o.end);
    const shown = (await find({ label: /^\d{1,2}:\d{2}$/ })).map(b => b.label);
    await tap({ label: 'Done', region: 'top' });
    note('calendar event "' + title + '" ' + shown.join('-'));
    return { title, times: shown };
  },
};

// Skills check their own results; the verbs inside them skip the effect read (it would cost a read per inner step).
// (only async methods: a sync helper like notes._rows must stay sync - wrapping it broke bench setup on 2026-12-01)
for (const __o of [app, device, clipboard, alerts, sheet, menu, safari, notes, photos, voiceMemos, settings, reminders, spotlight, picker, calendar, form]) for (const __k of Object.keys(__o)) if (typeof __o[__k] === 'function' && __o[__k].constructor.name === 'AsyncFunction') {
  const __f = __o[__k];
  __o[__k] = async function (...a) { S.depth++; try { return await __f.apply(__o, a); } finally { S.depth--; } };
}
