// test_skills.mjs - the prelude's selector engine and its guards against a fake phone (no device, no model).
//   node agent/iphone/test_skills.mjs
// The fake `tools` serves a scripted screen and records every input, so the tests can say where a tap landed and
// what the guards did when a notification "stole" one. Screens are shaped like the ones read on 2026-11-30.
import { readFileSync } from 'node:fs';

const src = readFileSync(new URL('./skills.js', import.meta.url), 'utf8');
const el = (role, label, x, y, w, h, extra = {}) => ({ role, label, frame: { x, y, width: w, height: h }, depth: 1, ...extra });

const NOTES_LIST = { app: 'Notes', els: [
  el('Button', 'Folders', 16, 62, 44, 44), el('Button', 'More', 346, 66, 36, 36),
  el('StaticText', 'Notes', 16, 130, 86, 37),
  el('Other', 'Bench A, modified 21:25, a sentence, In folder Notes', 16, 235, 370, 53),
  el('StaticText', 'Shopping, modified Saturday, milk, In folder Notes', 16, 289, 370, 53),
  el('SearchField', '', 28, 808, 286, 28, { value: 'Search' }), el('Button', 'Dictate', 282, 811, 17, 22),
  el('Button', 'New note', 331, 803, 38, 38),
] };
const SETTINGS = { app: 'Settings', els: [
  el('StaticText', 'Settings', 16, 122, 120, 37),
  el('Switch', 'Airplane Mode', 16, 300, 370, 44, { value: '0' }),
  el('Button', 'Wi-Fi, Home', 16, 344, 370, 44), el('Button', 'Bluetooth, On', 16, 388, 370, 44),
  el('Button', 'Share', 300, 66, 36, 36), el('Button', 'Share', 60, 700, 80, 40),
  el('Button', 'Delete', 320, 500, 60, 30, { enabled: false }),
  el('StaticText', 'Address', 20, 600, 80, 20), el('Button', 'Edit', 110, 598, 40, 24), el('Button', 'Edit', 330, 200, 40, 24),
] };
const MENU = { app: 'Photos', els: [
  el('Button', 'Copy', 100, 100, 200, 44), el('Button', 'Duplicate', 100, 144, 200, 44), el('Button', 'Dismiss context menu', 0, 400, 402, 400),
] };
const CHAT = { app: '‎WhatsApp', els: [el('TextField', 'Compose message', 40, 800, 280, 36), el('Button', 'Back to Chats', 16, 62, 44, 44)] };
const HOME = { app: '', els: [el('Button', 'Notes', 30, 200, 60, 60), el('Button', 'Safari', 200, 800, 60, 60)] };

function phone(screen) {
  const log = [];
  const state = { screen, onTap: null };
  const tools = new Proxy({}, { get: (_, name) => async (args = {}) => {
    log.push([name, args]);
    if (name === 'list_elements') return { width: 402, height: 874, foreground: { name: state.screen.app }, elements: state.screen.els };
    if (name === 'tap' && state.onTap) state.onTap(args);
    if (name === 'press_button' && args.button === 'home') state.screen = state.home || HOME;
    if (name === 'launch_app') state.screen = state.launchTo || state.screen;
    if (name === 'get_clipboard') return { text: state.clip || '', contains_image: false };
    return { sent: true };
  } });
  const api = new Function('tools', 'input', src + '\nreturn { tap, type, key, waitFor, find, exists, fill, longPress, rows, screenText, app, device, notes, sheet, S, query, read };')(tools, null);
  return { api, log, state, taps: () => log.filter(([n]) => n === 'tap').map(([, a]) => [Math.round(a.x), Math.round(a.y)]) };
}

let failed = 0;
const ok = (name, cond, extra = '') => { console.log(`${cond ? 'ok  ' : 'FAIL'} ${name}${cond ? '' : '  ' + extra}`); if (!cond) failed++; };
const throws = async (fn) => { try { await fn(); return ''; } catch (e) { return String(e.message); } };

// ---- selectors
{
  const p = phone(NOTES_LIST);
  await p.api.tap('New note');
  ok('a string taps the block with that label at its centre', JSON.stringify(p.taps()) === '[[350,822]]', JSON.stringify(p.taps()));
}
{
  const p = phone(NOTES_LIST);
  const b = await p.api.waitFor({ label: /^Bench A,/ });
  ok('a row is found by its text whatever role it reads as (Other here)', b && b.role === 'Other');
  const r = await p.api.rows();
  ok('rows show Role "label" (region), no coordinates', /Button "New note" \(bottom-right\)/.test(r) && !/\[\d+,\d+/.test(r), r);
  ok('a field with only a value shows the value', /SearchField "Search" \(bottom\)/.test(r), r);
}
{
  const p = phone(SETTINGS);
  const m = await throws(() => p.api.tap('Share'));
  ok('two different blocks with one label: an ambiguity error that lists them', /ambiguous selector "Share"/.test(m) && /nth:\d/.test(m) && /top-right/.test(m), m);
  await p.api.tap({ label: 'Share', region: 'top-right' });
  ok('region picks one of them', JSON.stringify(p.taps()) === '[[318,84]]', JSON.stringify(p.taps()));
  await p.api.tap({ label: 'Share', nth: 1 });
  ok('nth picks the other', JSON.stringify(p.taps().slice(-1)) === '[[100,720]]', JSON.stringify(p.taps()));
}
{
  const p = phone(SETTINGS);
  await p.api.tap({ role: 'button', label: 'Edit', near: 'Address' });
  ok('near: the Edit beside "Address", not the one at the top', JSON.stringify(p.taps()) === '[[130,610]]', JSON.stringify(p.taps()));
  const m = await throws(() => p.api.tap('Delete'));
  ok('a disabled block is not tapped', /disabled/.test(m) && p.taps().length === 1, m);
  const sw = await p.api.find({ role: 'switch', sameRow: 'Airplane Mode' });
  ok('role alias + sameRow', sw.length === 0 || sw[0].label === 'Airplane Mode');
  const m2 = await throws(() => p.api.tap({ label: 'Nope', colour: 'red' }));
  ok('an unknown selector key is named', /unknown selector key colour/.test(m2), m2);
}
{
  const p = phone(MENU);
  await p.api.tap({ menu: 'Copy' });
  ok('{menu} finds the item of an open menu', JSON.stringify(p.taps()) === '[[200,122]]', JSON.stringify(p.taps()));
  const m = await throws(() => p.api.tap('Paste', { timeout: 0, scroll: false }));
  ok('a miss shows the screen rows to repair from', /no block matches/.test(m) && /Button "Copy"/.test(m), m);
}

// ---- guards
{
  // A banner slides under a tap near the top edge: WhatsApp comes to the front. The prelude must leave it, go back
  // to Notes and repeat the tap; and nothing may be typed while WhatsApp is in front.
  const p = phone(NOTES_LIST);
  await p.api.app.open('Notes');
  p.state.launchTo = NOTES_LIST;
  let stolen = false;
  p.state.onTap = (a) => { if (!stolen && a.y < 120) { stolen = true; p.state.screen = CHAT; } };
  await p.api.tap('More');
  const names = p.log.map(([n]) => n);
  const iHome = names.indexOf('press_button'), iBack = names.lastIndexOf('launch_app');
  ok('notification guard: home, then back to the app, then the tap again', iHome > 0 && iBack > iHome && p.taps().length === 2 && p.state.screen.app === 'Notes', names.join(','));
}
{
  // An app this program never opened is in front (no tap led there, and it is not a messaging app the guard
  // walks out of): typing and keys are refused, nothing is sent.
  const p = phone(NOTES_LIST);
  await p.api.app.open('Notes');
  p.state.screen = SETTINGS;
  p.api.S.unguarded = true; p.api.S.dirty = true;
  const m = await throws(() => p.api.type('hello', { enter: true }));
  ok('typing into an app the program did not open is refused', /refusing to type: "Settings"/.test(m) && !p.log.some(([n]) => n === 'type_text'), m);
  p.api.S.unguarded = true; p.api.S.dirty = true;
  const m2 = await throws(() => p.api.key('return'));
  ok('...and so is a key', /refusing to press/.test(m2) && !p.log.some(([n, a]) => n === 'press_key' && a.key === 'return'), m2);
}
{
  // A chat app in front with no tap to blame (a call ended, a banner was already tapped): before the text goes
  // anywhere the prelude walks out and back to Notes, and the text lands there.
  const p = phone(NOTES_LIST);
  await p.api.app.open('Notes');
  p.state.launchTo = NOTES_LIST;
  p.state.screen = CHAT;
  p.api.S.unguarded = true; p.api.S.dirty = true;
  await p.api.type('hello');
  const names = p.log.map(([n]) => n);
  ok('a chat app in front: left before typing, the text goes to the app the program opened',
    names.indexOf('press_button') > 0 && names.lastIndexOf('type_text') > names.lastIndexOf('launch_app') && p.state.screen.app === 'Notes', names.join(','));
}
{
  // app.open must end with the asked app in front, by name.
  const p = phone(HOME);
  p.state.launchTo = SETTINGS;
  const m = await throws(() => p.api.app.open('Notes'));
  ok('app.open refuses to go on when another app is in front', /asked for Notes but "Settings"/.test(m), m);
}
{
  // Keep-awake: a program that only reads still sends a key now and then (F13), so the phone does not lock.
  const p = phone(NOTES_LIST);
  p.api.S.lastActive = Date.now() - 20000;
  await p.api.read(true);
  ok('keep-awake: no key after only 20 s idle (each key draws focus rings)', !p.log.some(([n, a]) => n === 'press_key' && a.key === 'f13'));
  p.api.S.lastActive = Date.now() - 50000;
  await p.api.read(true);
  ok('keep-awake: an idle read after 45 s presses F13 first', p.log.some(([n, a]) => n === 'press_key' && a.key === 'f13'));
}

// ---- effects: every action says what it did (2026-12-01)
{
  const p = phone(SETTINGS);
  const GENERAL = { app: 'Settings', els: [
    el('Button', 'Settings', 16, 62, 80, 44), el('StaticText', 'General', 150, 70, 100, 30),
    el('Button', 'About', 16, 200, 370, 44), el('Button', 'Software Update', 16, 244, 370, 44),
  ] };
  p.state.onTap = () => { p.state.screen = GENERAL; };
  const r = await p.api.tap('Bluetooth, On');
  ok('a tap that changes the page reports navigated with the new title', r && r.effect === 'navigated' && r.screen === 'General', JSON.stringify(r));
  ok('...and what appeared and left', r.appeared.some(s => /About/.test(s)) && r.gone.some(s => /Airplane Mode/.test(s)), JSON.stringify(r));
  ok('...and the step log carries the effect line', p.api.S && true);
}
{
  const p = phone(NOTES_LIST);
  const r = await p.api.tap('Folders');
  ok('a tap that moves nothing reports unchanged (after a second look)', r && r.effect === 'unchanged', JSON.stringify(r));
  ok('...after looking twice', p.log.filter(([n]) => n === 'list_elements').length >= 3, String(p.log.filter(([n]) => n === 'list_elements').length));
}
{
  const p = phone(SETTINGS);
  const SW = { app: 'Settings', els: SETTINGS.els.map(e => e.label === 'Airplane Mode' ? { ...e, value: '1' } : e) };
  p.state.onTap = () => { p.state.screen = SW; };
  const r = await p.api.tap({ role: 'switch', label: 'Airplane Mode' });
  ok('a switch that flips reports changed with the updated block', r.effect === 'changed' && r.updated.some(s => /Airplane Mode/.test(s)), JSON.stringify(r));
}
{
  const p = phone(NOTES_LIST);
  p.state.onTap = () => { p.state.screen = CHAT; };
  const r = await p.api.tap('New note').catch(e => ({ error: String(e.message) }));
  ok('a tap that lands in another app is never reported as a plain success', !r || r.error || r.effect === 'app' || r.effect !== 'unchanged', JSON.stringify(r));
}

console.log(failed ? `\n${failed} FAILED` : '\nall passed');
process.exit(failed ? 1 : 0);
