// bench_host.js - appended to the prelude ONLY for bench.py's own setup and checks (never shown to the model).
// It deletes, and only ever items whose names start with "Bench " or "Probe" (the ones this benchmark made).
const OURS = /^(Bench [A-H]\b|Bench H|Probe)/;
const cleanup = {
  async notes() {
    let n = 0;
    for (let i = 0; i < 20; i++) {
      const list = await notes.list();
      const hit = list.find(t => OURS.test(t));
      if (!hit) break;
      const e = (await read()).els.find(x => x.role === 'StaticText' && x.label === hit);
      if (!e) break;
      await tools.long_press({ x: e.cx, y: e.cy, duration: 0.9, verify: false }); touched();
      const del = await waitFor({ label: 'Delete', role: 'button' }, { timeout: 4, optional: true });
      if (!del) { await sheet.dismiss(); break; }
      await tapAt(del, `delete note "${hit.slice(0, 30)}"`); await sleep(1.0); n++;
    }
    return n;
  },
  async memos() {
    let n = 0;
    await app.open('Voice Memos', { fresh: true });
    for (let i = 0; i < 10; i++) {
      const snap = await read(true);
      const row = snap.els.find(e => e.role === 'Button' && OURS.test(e.label) && /second|minute/.test(e.value));
      const open = snap.els.find(e => e.role === 'TextField' && OURS.test(e.value || e.label) && e.cy < S.H / 2);
      if (!row && !open) break;
      if (!open) { await tapAt(row); await sleep(0.9); continue; }
      const del = query(await read(true), { label: 'Delete', role: 'button' }).filter(e => e.cy > open.cy && e.cy < open.cy + 200)[0];
      if (!del) break;
      await tapAt(del, `delete memo "${open.value || open.label}"`); await sleep(1.2); n++;
    }
    return n;
  },
  async reminders() {
    let n = 0;
    await app.open('Reminders', { fresh: true });
    for (let i = 0; i < 10; i++) {
      const snap = await read(true);
      const row = snap.els.find(e => OURS.test(e.label) && /Incomplete|Completed/.test(e.label));
      if (!row) break;
      // Swipe the row left: a full swipe deletes it.
      await tools.swipe({ from_x: S.W - 30, from_y: row.cy, to_x: 20, to_y: row.cy, duration_ms: 350, verify: false }); touched(); await sleep(0.9);
      const del = await waitFor({ label: 'Delete', role: 'button' }, { timeout: 1.5, optional: true });
      if (del) { await tapAt(del, `delete reminder "${row.label.slice(0, 30)}"`); await sleep(0.9); }
      n++;
    }
    return n;
  },
  // The newest library items, while they are screenshots taken today by this benchmark (count is given by the caller).
  async screenshots(count) {
    let n = 0;
    for (let i = 0; i < count; i++) {
      await photos.openLatest();
      const info = await photos.info();
      if (!/^Today/.test(info.when)) break;
      await tap({ label: 'Delete', role: 'button', region: 'bottom' });
      const c = await waitFor({ label: /^Delete (Photo|Screenshot)/, role: 'button' }, { timeout: 4, optional: true });
      if (!c) break;
      await tapAt(c, 'confirm delete of the screenshot'); await sleep(1.2); n++;
    }
    return n;
  },
  async tabs(titles) {
    let n = 0;
    await app.open('Safari');
    for (let i = 0; i < 12; i++) {
      await safari.unfocus();
      const t = await safari.tabs();
      const last = t.visible[t.visible.length - 1] || '';
      if (!titles.some(re => re.test(last))) break;
      await key('cmd+w'); await sleep(1.0); n++;
    }
    return n;
  },
};
