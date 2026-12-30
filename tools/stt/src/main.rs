// popka-stt — speech to text on this computer for the watch and the editor (TinyASR: a 32 MB int4 Zipformer, English).
//
// The watch cannot hold the model (it wants ~120 MB of RAM; the ESP32-S3 has 8 MB of PSRAM), so it sends its microphone
// here over Wi-Fi and gets words back while the speaker is still talking. The editor's Try does the same through
// studio.py (/api/stt), with the computer's microphone. (2026-12-30, the Notes app: firmware/PopkaWatch/notes.h.)
//
//   popka-stt [--port 8467] [--host 0.0.0.0] [--token T] [--model FILE.tzf] [--lang en] [--threads 4]
//   popka-stt --file AUDIO.f32 …            (16 kHz mono f32le: prints the text and how long it took)
//
// One TCP connection — one dictation:
//   client: "STT1 RATE TOKEN\n", then frames: u16 length (little-endian, bytes) + that much int16 PCM, mono; length 0 — the end
//   server: lines: "C words" — final, append them; "P words" — not final yet, replaces the last P; "E audio_s cpu_s" — done;
//           "X reason" — refused
use std::io::{BufRead, BufReader, BufWriter, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::sync::Arc;
use std::time::{Duration, Instant};
use tinyasr::{Event, Models, Options, Session, Transcription, Word};

fn arg(a: &[String], k: &str, d: &str) -> String {
    a.iter().position(|x| x == k).and_then(|i| a.get(i + 1)).cloned().unwrap_or_else(|| d.to_string())
}

/// Words as the watch's fonts have them: the en-ru-uk pack writes English quotes as «», curly ones are not in every cut.
fn text(w: &[Word]) -> String {
    let mut s = String::new();
    for x in w {
        if !s.is_empty() && !x.join { s.push(' ') }
        for c in x.text.chars() {
            match c {
                '«' | '»' | '“' | '”' | '„' => s.push('"'),
                '‘' | '’' => s.push('\''),
                '…' => s.push_str("..."),
                '\n' | '\r' => s.push(' '),
                c => s.push(c),
            }
        }
    }
    s
}

/// Any rate → 16 kHz: a windowed sinc cut below the lower Nyquist (a straight line between samples would fold 8–11 kHz
/// of the watch's 22 050 Hz back into speech).
struct Resampler { step: f64, at: f64, cut: f64, buf: Vec<f32> }
const HALF: usize = 16;
impl Resampler {
    fn new(rate: f64) -> Self { Resampler { step: rate / 16000.0, at: HALF as f64, cut: (16000.0 / rate).min(1.0) * 0.94, buf: vec![0.0; HALF] } }
    fn push(&mut self, x: &[f32], out: &mut Vec<f32>) {
        if (self.step - 1.0).abs() < 1e-9 { return out.extend_from_slice(x) }
        self.buf.extend_from_slice(x);
        while (self.at as usize) + HALF < self.buf.len() {
            let c = self.at as usize;
            let f = self.at - c as f64;
            let mut s = 0.0f64;
            for k in 0..2 * HALF {
                let i = c + k + 1 - HALF;
                let t = k as f64 + 1.0 - HALF as f64 - f;
                let p = std::f64::consts::PI * t;
                let sinc = if t.abs() < 1e-9 { self.cut } else { (p * self.cut).sin() / p };
                let win = 0.5 + 0.5 * (p / HALF as f64).cos();
                s += self.buf[i] as f64 * sinc * win;
            }
            out.push(s as f32);
            self.at += self.step;
        }
        let drop = (self.at as usize).saturating_sub(HALF);
        self.buf.drain(..drop);
        self.at -= drop as f64;
    }
}

fn dictate(m: &Models, lang: &str, token: &str, s: TcpStream) -> std::io::Result<()> {
    s.set_nodelay(true)?;
    s.set_read_timeout(Some(Duration::from_secs(20)))?; // (a watch that went out of range)
    let who = s.peer_addr()?;
    let mut r = BufReader::new(s.try_clone()?);
    let mut w = BufWriter::new(s);
    let mut head = Vec::new();
    r.by_ref().take(200).read_until(b'\n', &mut head)?;
    let head = String::from_utf8_lossy(&head).trim().to_string();
    let p: Vec<&str> = head.split(' ').collect();
    let rate = p.get(1).and_then(|x| x.parse::<f64>().ok()).unwrap_or(0.0);
    if p.first() != Some(&"STT1") || !(8000.0..=96000.0).contains(&rate) {
        return writeln!(w, "X not a dictation").and_then(|_| w.flush());
    }
    if !token.is_empty() && p.get(2) != Some(&token) {
        eprintln!("stt: {who}: a wrong token");
        return writeln!(w, "X wrong token").and_then(|_| w.flush());
    }
    let t0 = Instant::now();
    let opt = Options { clock: Some(Box::new(move || t0.elapsed().as_secs_f64())), ..Default::default() };
    let mut ses = Session::new(m, lang, opt).map_err(std::io::Error::other)?;
    let (mut rs, mut pcm, mut raw) = (Resampler::new(rate), Vec::new(), Vec::new());
    let (mut n, mut cpu, mut last) = (0usize, 0.0f64, String::new());
    let mut said = |ev: Vec<Event>, w: &mut BufWriter<TcpStream>| -> std::io::Result<()> {
        for e in ev {
            match e {
                Event::Commit(x) if !x.is_empty() => { writeln!(w, "C {}", text(&x))?; last.clear() }
                Event::Partial { mut open, tail } => {
                    open.extend(tail);
                    let t = text(&open);
                    if t != last { writeln!(w, "P {t}")?; last = t }
                }
                _ => {}
            }
        }
        w.flush()
    };
    loop {
        let mut l = [0u8; 2];
        if r.read_exact(&mut l).is_err() { break } // (gone without an end: what was said so far still counts)
        let l = u16::from_le_bytes(l) as usize;
        if l == 0 { break }
        raw.resize(l, 0);
        if r.read_exact(&mut raw).is_err() { break }
        let x: Vec<f32> = raw.chunks_exact(2).map(|b| i16::from_le_bytes([b[0], b[1]]) as f32 / 32768.0).collect();
        n += x.len();
        pcm.clear();
        rs.push(&x, &mut pcm);
        let q = Instant::now();
        let ev = ses.push(&pcm);
        cpu += q.elapsed().as_secs_f64();
        said(ev, &mut w)?;
    }
    let q = Instant::now();
    let ev = ses.finish();
    cpu += q.elapsed().as_secs_f64();
    said(ev, &mut w)?;
    let dur = n as f64 / rate;
    writeln!(w, "E {dur:.2} {cpu:.3}")?;
    w.flush()?;
    eprintln!("stt: {who}: {dur:.1} s at {rate} Hz, {cpu:.2} s of work ({:.0}% of one core's real time)", cpu / dur.max(0.01) * 100.0);
    Ok(())
}

fn main() {
    let a: Vec<String> = std::env::args().skip(1).collect();
    let here = std::env::current_exe().ok().and_then(|p| p.ancestors().nth(3).map(|q| q.join("models"))).unwrap_or_default();
    let model = arg(&a, "--model", &here.join("en-ru-uk.tzf").to_string_lossy());
    let vad = std::path::Path::new(&model).with_file_name("silero_vad.onnx");
    let lang = arg(&a, "--lang", "en");
    let t = Instant::now();
    let mut m = Models::load_file(&model, &vad).unwrap_or_else(|e| { eprintln!("stt: {model}: {e} (tools/stt/setup.sh gets the models)"); std::process::exit(2) });
    m.set_threads(arg(&a, "--threads", "4").parse().unwrap_or(4)); // (the M5's four big cores; more is slower)
    if let Some(i) = a.iter().position(|x| x == "--file") {
        for p in &a[i + 1..] {
            let x: Vec<f32> = std::fs::read(p).expect("the audio").chunks_exact(4).map(|b| f32::from_le_bytes([b[0], b[1], b[2], b[3]])).collect();
            let q = Instant::now();
            let mut f = Transcription::new(&m, &lang, 0).expect("the language");
            f.push(&x);
            f.finish();
            let w: Vec<Word> = f.by_ref().flatten().collect();
            println!("{}", text(&w));
            eprintln!("{:.1} s of audio in {:.3} s", x.len() as f64 / 16000.0, q.elapsed().as_secs_f64());
        }
        return;
    }
    let at = format!("{}:{}", arg(&a, "--host", "0.0.0.0"), arg(&a, "--port", "8467"));
    let l = TcpListener::bind(&at).unwrap_or_else(|e| { eprintln!("stt: {at}: {e}"); std::process::exit(3) });
    eprintln!("stt: {} loaded in {:.0} ms, listening on {at}", std::path::Path::new(&model).file_name().unwrap_or_default().to_string_lossy(), t.elapsed().as_secs_f64() * 1e3);
    let (m, lang, token) = (Arc::new(m), Arc::new(lang), Arc::new(arg(&a, "--token", "")));
    for s in l.incoming().flatten() {
        let (m, lang, token) = (m.clone(), lang.clone(), token.clone());
        std::thread::spawn(move || if let Err(e) = dictate(&m, &lang, &token, s) { eprintln!("stt: {e}") });
    }
}
