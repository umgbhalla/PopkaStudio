// stt.js — the Notes app's ears in the page (firmware/PopkaWatch/notes.h): the sketch says "stt: start" / "stt: stop" in
// its log; this takes the computer's microphone, sends it to studio.py in pieces (/api/stt → tools/stt, the same
// recognizer the watch talks to over Wi-Fi) and gives the words back with the sketch's own command stt.
const PIECE_MS = 160;
let on = null;  // {engine, ctx, stream, buf, sid, rate, busy, ending}

const WORKLET = 'registerProcessor("popka-mic", class extends AudioWorkletProcessor { process(i) { if (i[0][0]) this.port.postMessage(i[0][0].slice()); return true; } });';

export function sttLine(engine, line) {
  if (line.startsWith('stt: start')) start(engine);
  else if (line.startsWith('stt: stop')) stop();
}

async function start(engine) {
  if (on) close(on);
  const me = on = { engine, buf: [], n: 0, sid: Math.random().toString(36).slice(2), busy: false, ending: false };
  try {
    me.stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: false, noiseSuppression: false, autoGainControl: true } });
  } catch (e) {
    return fail(me, e.name === 'NotAllowedError' ? 'Allow the microphone' : 'No microphone');
  }
  if (on !== me) return close(me);
  me.ctx = new AudioContext();
  me.rate = me.ctx.sampleRate;
  const url = URL.createObjectURL(new Blob([WORKLET], { type: 'text/javascript' }));
  await me.ctx.audioWorklet.addModule(url);
  URL.revokeObjectURL(url);
  if (on !== me) return close(me);
  const node = new AudioWorkletNode(me.ctx, 'popka-mic');
  node.port.onmessage = ({ data }) => {
    if (me.ending) return;
    let sq = 0;
    const s = new Int16Array(data.length);
    for (let i = 0; i < data.length; i++) sq += data[i] * data[i], s[i] = Math.max(-32768, Math.min(32767, data[i] * 32768));
    me.buf.push(s), me.n += s.length, me.sq = (me.sq || 0) + sq;
    if (me.n >= me.rate * PIECE_MS / 1000) {
      const db = 10 * Math.log10(me.sq / me.n + 1e-9);  // the voice's level: -50 dB … -15 dB → 0 … 100
      engine.command(`stt l ${Math.round(Math.max(0, Math.min(100, (db + 50) / 35 * 100)))}`);
      me.sq = 0;
      send(me);
    }
  };
  me.ctx.createMediaStreamSource(me.stream).connect(node);
}

// One piece at a time, in order: while one is on its way the sound waits in buf and goes with the next
async function send(me, end = false) {
  if (me.busy) return void (me.wantEnd = me.wantEnd || end);
  me.busy = true;
  const all = new Int16Array(me.n);
  let at = 0;
  for (const b of me.buf) all.set(b, at), at += b.length;
  me.buf = [], me.n = 0;
  try {
    const r = await fetch(`/api/stt?s=${me.sid}&rate=${me.rate || 48000}${end ? '&end=1' : ''}`, { method: 'POST', body: all });
    const j = await r.json();
    if (!r.ok) return fail(me, j.error || 'No recognizer');
    for (const l of j.lines) me.engine.command('stt ' + l);
    if (end) {
      if (!j.lines.some((l) => l[0] === 'E')) me.engine.command('stt E');
      return close(me);
    }
  } catch (e) {
    return fail(me, 'The studio is not running');
  }
  me.busy = false;
  if (me.wantEnd) me.wantEnd = false, send(me, true);
}

function stop() {
  if (!on || on.ending) return;
  on.ending = true;
  on.stream?.getTracks().forEach((t) => t.stop());
  send(on, true);
}
function fail(me, why) {
  me.engine.command('stt X ' + why);
  close(me);
}
function close(me) {
  me.ending = true;
  me.stream?.getTracks().forEach((t) => t.stop());
  me.ctx?.close().catch(() => {});
  if (on === me) on = null;
}
