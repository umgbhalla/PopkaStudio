// notes.h — Notes (FL_NOTES): speak, and the words are typed as you say them. Three screens on the pager (upager.h):
//   1 Notes — the microphone; dictating — the last five lines of what was said, the words not final yet in grey, the
//     button's lobes moving with the voice, Stop;
//   2 All notes — a scrolling list, the newest first; a tap opens one;
//   the reader (over the list) — the whole note, scrolled; under it Delete, Back and the microphone (say more: it goes
//     on at the note's end).
//
// The speech is recognized on the computer, not here: the model (TinyASR, a 32 MB int4 Zipformer) wants ~120 MB of RAM,
// the watch has 8. tools/stt/popka-stt listens on the home network; the watch sends it the microphones' sound as it is
// (int16 at the bus's rate, recorder.h's microphones) and gets lines back: "C words" — final, "P words" — not final yet,
// "E …" — the end. In the editor the page does the same with the computer's microphone (studio/web/js/stt.js): it hears
// "stt: start" / "stt: stop" in this sketch's log and answers with the command stt. (2026-12-30.)
//
// The serial command stt is the same door on the board: "stt c Hello" types it, "stt host 192.168.1.6:8467" says where
// the computer is (kept in flash; a Load brings the computer's own address, PW_STT_HOST in wifi_net.h).
// The notes are kept in flash (NVS "notes"): 12 of up to 900 letters, 8 KB in all — its partition is 20 KB for the whole
// watch. Full — says so; nothing is dropped by itself. Round board only. Included from PopkaWatch.ino after recapp.h.
#ifdef HALO_ROUND
#include <Preferences.h>
#include <mutex>
#include <string>
extern const HaloFont gl_ra_ic43, gl_ra_ic38, gl_ra_ic31, gl_nt_ic31, gl_nt_txt;  // (studio.py GALLERY_FONTS, ROUND_APP_FONTS)
#define NT_IC_MIC "\xEF\x84\xB0"
#define NT_IC_STOP "\xEF\x81\x8D"
#define NT_IC_BACK "\xEF\x81\xA0"
#define NT_IC_TRASH "\xEF\x8B\xAD"
#define NT_ACC 0xFFD479    // the accent: a legal pad's yellow
#define NT_INK 0x3A2A00    // on it
#define NT_CTRL 0x3A3222   // secondary controls
#define NT_GREY 0x9E9E9E
#define NT_MAX 12
#define NT_LEN 900
#define NT_TOTAL 8000
#define NT_LINES 5         // of the live text
#define NT_LINE_H 36.0f
#define NT_TOP 150.0f      // the first live line's middle
#define NT_BTN_Y 372.0f
#define NT_BTN_R 50.0f
#define NT_PORT 8467

struct NtNote {
  uint32_t when;  // seconds since 1970 (0 — the clock was not set)
  char text[NT_LEN + 1];
};
static NtNote *nt_notes;  // [NT_MAX], PSRAM: the newest first
static int nt_n;
enum { NT_IDLE, NT_ON, NT_ENDING };  // ENDING: Stop was tapped, the last words are on their way
static int nt_state;
static std::string nt_said, nt_part;  // final; not final yet
static uint32_t nt_say_id;            // (the note said more to: its number in nt_ids; 0 — a new one)
static uint32_t nt_ids[NT_MAX], nt_next_id = 1;
static uint32_t nt_end_at;            // ENDING: since
static const char *nt_err;            // why it stopped, under the title (nullptr — it did not)
static uint32_t nt_saved_at;          // "Saved": since
static float nt_lv;                   // the voice, 0 … 1 (eased)
static volatile float nt_lv_in;
static uint32_t nt_seen;
static bool nt_child;                 // the reader is open
static uint32_t nt_open_id;
static HaloSpring nt_morph;
static HaloSpringK K_NT;
static Preferences nt_prefs;
static float nt_mid_txt, nt_mid_lab, nt_mid_sub;
static void nt_open(uint32_t id);
static void nt_close();

// ---------- What comes from the recognizer: lines, from another task — taken by the frame ----------
static std::mutex nt_mx;
static std::string nt_in;  // whole lines, '\n' after each
static void nt_line(const char *s) {
  std::lock_guard<std::mutex> l(nt_mx);
  if (nt_in.size() < 6000) nt_in += s, nt_in += '\n';
}

// ---------- The notes in flash ----------
static int nt_find(uint32_t id) {
  for (int i = 0; i < nt_n; i++)
    if (nt_ids[i] == id) return i;
  return -1;
}
static void nt_store() {
  char k[8];
  for (int i = 0; i < nt_n; i++) {
    snprintf(k, sizeof(k), "n%d", i);
    nt_prefs.putBytes(k, &nt_notes[i], offsetof(NtNote, text) + strlen(nt_notes[i].text) + 1);
  }
  for (int i = nt_n; i < NT_MAX; i++) {
    snprintf(k, sizeof(k), "n%d", i);
    if (nt_prefs.isKey(k)) nt_prefs.remove(k);
  }
}
static int nt_bytes(int but) {
  int n = 0;
  for (int i = 0; i < nt_n; i++) n += i == but ? 0 : strlen(nt_notes[i].text) + 5;
  return n;
}
static bool nt_room() { return nt_n < NT_MAX && nt_bytes(-1) < NT_TOTAL - 200; }
static void nt_copy(char *o, const std::string &s) {  // cut at a whole UTF-8 letter
  size_t n = min(s.size(), (size_t)NT_LEN);
  while (n && n < s.size() && ((uint8_t)s[n] & 0xC0) == 0x80) n--;
  memcpy(o, s.data(), n), o[n] = 0;
}
static void nt_save() {  // what was said → a new note, or the end of the one said more to
  if (nt_said.empty()) return;
  int i = nt_say_id ? nt_find(nt_say_id) : -1;
  if (i >= 0) {
    nt_copy(nt_notes[i].text, std::string(nt_notes[i].text) + " " + nt_said);
  } else {
    if (nt_n >= NT_MAX) return (void)(nt_err = "Notes are full");
    memmove(nt_notes + 1, nt_notes, nt_n * sizeof(NtNote)), memmove(nt_ids + 1, nt_ids, nt_n * sizeof(nt_ids[0]));
    nt_n++, i = 0, nt_ids[0] = nt_next_id++;
    nt_copy(nt_notes[0].text, nt_said);
  }
  const time_t now = time(nullptr);
  nt_notes[i].when = now > 1735689600 ? (uint32_t)now : 0;
  nt_store();
  nt_saved_at = halo_ms();
  LOG("notes: saved, %d letters, %d notes\n", (int)strlen(nt_notes[i].text), nt_n);
}
static void nt_delete() {  // (the note open: from the reader's question)
  halo_nav_back();
  const int i = nt_find(nt_open_id);
  if (i < 0) return;
  memmove(nt_notes + i, nt_notes + i + 1, (nt_n - i - 1) * sizeof(NtNote));
  memmove(nt_ids + i, nt_ids + i + 1, (nt_n - i - 1) * sizeof(nt_ids[0]));
  nt_n--;
  nt_store();
  nt_close();
}

// ---------- The board: the microphones to the computer over Wi-Fi ----------
static char nt_host[64];
#if !defined(__EMSCRIPTEN__) && FN_WIFI
#define NT_NET 1
#define NT_RING (1 << 18)  // samples: ~12 s at 22 050 Hz (PSRAM) — joining Wi-Fi may take that long, nothing said is lost
static int16_t *nt_ring;
static volatile uint32_t nt_w, nt_r;  // written, read (samples, ever)
static volatile bool nt_go, nt_fin, nt_task_on, nt_wifi_held;
static bool nt_wifi_unwanted() { return !nt_task_on; }
static bool nt_wifi_join() {  // (as the radio's: rn_wifi_join)
  if (!nt_wifi_held) nt_wifi_held = true, hclk_hold = true, halo_stay_awake(true);
  if (WiFi.status() == WL_CONNECTED) return true;
  for (int k = 0; k < 3 && nt_task_on; k++) {
    if (k) WiFi.disconnect(), vTaskDelay(pdMS_TO_TICKS(400));
    WiFi.mode(WIFI_STA);
    WiFi.begin(hclk_ssid, hclk_pass);
    if (hclk_wait_joined(10000, nt_wifi_unwanted)) return LOG("notes: wifi joined, %d dBm\n", (int)WiFi.RSSI()), true;
  }
  return WiFi.status() == WL_CONNECTED;
}
static void nt_wifi_release() {
  if (!nt_wifi_held) return;
  nt_wifi_held = false;
#if HAS_RADIO
  if (rn_wifi_held) return halo_stay_awake(false);
#endif
  hclk_hold = false;
  if (!hclk_busy) WiFi.disconnect(true), WiFi.mode(WIFI_OFF);
  halo_stay_awake(false);
}
static void nt_lines_in(WiFiClient &c, std::string &acc, bool &end) {
  while (c.available()) {
    const int ch = c.read();
    if (ch < 0) break;
    if (ch != '\n') {
      if (acc.size() < 1500) acc += (char)ch;
      continue;
    }
    if (acc[0] == 'E' || acc[0] == 'X') end = true;
    if (!acc.empty()) nt_line(acc.c_str());
    acc.clear();
  }
}
static void nt_talk() {  // one dictation
  WiFiClient c;
  char host[64];
  strlcpy(host, nt_host, sizeof(host));
  char *colon = strrchr(host, ':');
  const int port = colon ? (*colon = 0, atoi(colon + 1)) : NT_PORT;
  if (!*host) return nt_line("X No computer set");
  if (!nt_wifi_join()) return nt_line("X No Wi-Fi");
  if (!c.connect(host, port, 3000)) return LOG("notes: no answer from %s:%d\n", host, port), nt_line("X Computer is not listening");
  c.setNoDelay(true);
#ifdef PW_STT_TOKEN
  c.printf("STT1 %d %s\n", rc_rate, PW_STT_TOKEN);
#else
  c.printf("STT1 %d -\n", rc_rate);
#endif
  static uint8_t out[2 + 1024];
  std::string acc;
  bool end = false, told = false;
  const uint32_t t0 = millis();
  uint32_t fin_at = 0;
  while (!end && c.connected()) {
    const uint32_t have = nt_w - nt_r;
    if (have >= 512 || (nt_fin && have)) {
      const int n = min((uint32_t)512, have);
      for (int i = 0; i < n; i++) {
        const int16_t s = nt_ring[(nt_r + i) & (NT_RING - 1)];
        out[2 + 2 * i] = s & 255, out[3 + 2 * i] = (uint16_t)s >> 8;
      }
      out[0] = (2 * n) & 255, out[1] = (2 * n) >> 8;
      if (c.write(out, 2 + 2 * n) != (size_t)(2 + 2 * n)) break;
      nt_r += n;
    } else if (nt_fin && !told) {
      const uint8_t z[2] = {0, 0};
      c.write(z, 2), told = true, fin_at = millis();
    } else {
      vTaskDelay(pdMS_TO_TICKS(8));
    }
    nt_lines_in(c, acc, end);
    if (told && millis() - fin_at > 4000) break;
  }
  if (!end) nt_line(told ? "E" : "X Connection lost");
  c.stop();
  LOG("notes: %.1f s talked, %.1f s sent\n", (millis() - t0) / 1000.0f, nt_r / (float)rc_rate);
}
static void nt_net_loop(void *) {  // lives while the app is open: Wi-Fi joined before the microphone is tapped
  nt_wifi_join();
  while (nt_task_on || nt_go) {
    if (nt_go) nt_talk(), nt_go = false;
    vTaskDelay(pdMS_TO_TICKS(10));
  }
  nt_wifi_release();
  nt_task_on = false;
  vTaskDelete(nullptr);
}
static void nt_net_open() {
  if (nt_task_on) return;
  if (!nt_ring) nt_ring = (int16_t *)heap_caps_malloc(NT_RING * 2, MALLOC_CAP_SPIRAM);
  if (!nt_ring) return;
  nt_task_on = true;
  if (xTaskCreatePinnedToCoreWithCaps(nt_net_loop, "notes_net", 8192, nullptr, 3, nullptr, 0, MALLOC_CAP_SPIRAM) != pdPASS)
    nt_task_on = false, LOG("notes: no memory for the network task\n");
}
static void nt_mic_take() {  // the frame: the microphones → the ring, the voice's level
  static int16_t b[256];
  int got;
  while ((got = halo_mic_read(b, 256)) > 0) {
    if (nt_state != NT_ON) continue;  // (heard before the start, after the stop: dropped)
    float sq = 0;
    for (int i = 0; i < got; i++) {
      sq += (float)b[i] * b[i];
      if (nt_w - nt_r < NT_RING) nt_ring[nt_w & (NT_RING - 1)] = b[i], nt_w = nt_w + 1;
    }
    nt_lv_in = halo_clamp01((rc_dbfs(sqrtf(sq / got)) - rc_floor - 6) / 30);
  }
}
#else
#define NT_NET 0
#endif

// ---------- Dictating ----------
static bool nt_listening() { return nt_state != NT_IDLE; }
static void nt_start(uint32_t into) {
  nt_err = nullptr, nt_saved_at = 0;
  if (!into && !nt_room()) return (void)(nt_err = "Notes are full");
  rc_music_pause();
  {
    std::lock_guard<std::mutex> l(nt_mx);
    nt_in.clear();
  }
  nt_said.clear(), nt_part.clear(), nt_say_id = into;
#if NT_NET
  if (rc_mic_on && !rc_mic_ok) return (void)(nt_err = "No microphones");
  nt_net_open();
  if (!nt_task_on) return (void)(nt_err = "No memory");
  if (nt_go) return (void)(nt_err = "One moment");  // (the last one is still saying goodbye)
  nt_r = nt_w = 0, nt_fin = false, nt_go = true;
#elif !defined(__EMSCRIPTEN__)
  return (void)(nt_err = "Wi-Fi is off");
#endif
  nt_state = NT_ON;
  LOG("stt: start\n");
}
static void nt_stop() {
  if (nt_state != NT_ON) return;
  nt_state = NT_ENDING, nt_end_at = halo_ms(), nt_lv_in = 0;
#if NT_NET
  nt_fin = true;
#endif
  LOG("stt: stop\n");
}
static void nt_finish() {
  if (!nt_part.empty()) nt_said += (nt_said.empty() ? "" : " ") + nt_part, nt_part.clear();  // (the end was lost: its words are not)
  const uint32_t into = nt_say_id;
  nt_state = NT_IDLE, nt_lv_in = 0;
  if (nt_said.empty()) {
    if (!nt_err) nt_err = "Heard nothing";
    return;
  }
  nt_save();
  if (into && !nt_err) nt_open(into);  // (said more to: back in the note)
}
static void nt_take(const std::string &l) {
  const char k = l[0];
  const std::string t = l.size() > 2 ? l.substr(2) : "";
  if (k == 'C' || k == 'c') {
    if (nt_state == NT_IDLE || t.empty()) return;
    if (!nt_said.empty()) nt_said += ' ';
    nt_said += t, nt_part.clear();
    if (nt_said.size() > NT_LEN) nt_stop();  // (a note's full length)
  } else if (k == 'P' || k == 'p') {
    if (nt_state != NT_IDLE) nt_part = t;
  } else if (k == 'L' || k == 'l') {
    nt_lv_in = halo_clamp01(atoi(t.c_str()) / 100.0f);
  } else if (k == 'E' || k == 'e') {
    if (nt_state != NT_IDLE) nt_finish();
  } else if (k == 'X' || k == 'x') {  // refused, lost: what was said so far is kept
    static char why[40];
    strlcpy(why, t.empty() ? "Something went wrong" : t.c_str(), sizeof(why));
    if (nt_state == NT_IDLE) return;
    nt_err = why;
    nt_finish();
  }
}

// ---------- Words into lines ----------
// The live text: s broken into lines no wider than each one's room, only the last NT_LINES kept. mark — where the words
// not final yet begin (bytes)
struct NtLine { int from, to; };
static int nt_wrap(const HaloFont &f, const char *s, float room, NtLine *out, int max, bool tail) {
  int n = 0;
  auto add = [&](int a, int b) {
    if (n == max) {
      if (!tail) return;
      memmove(out, out + 1, (max - 1) * sizeof(NtLine)), n--;
    }
    out[n++] = {a, b};
  };
  char w[160];
  int at = 0, end = -1;  // the line: from, its last word's end
  for (int i = 0; s[i];) {
    while (s[i] == ' ') i++;
    if (!s[i]) break;
    int j = i;
    while (s[j] && s[j] != ' ') j++;
    if (end < 0) at = i;
    const int len = min(j - at, (int)sizeof(w) - 1);
    memcpy(w, s + at, len), w[len] = 0;
    if (end >= 0 && (halo_text_width(f, w) > room || j - at >= (int)sizeof(w) - 1)) add(at, end), at = i;
    end = j, i = j;
  }
  if (end >= 0) add(at, end);
  return n;
}
static char nt_live[NT_LINES][2][164];  // each live line's final part and the rest (items keep pointers)
static NtLine nt_ll[NT_LINES];
static int nt_ln;
static std::string nt_live_of;
static uint32_t nt_live_mark = 0;
static void nt_live_make() {
  const std::string all = nt_part.empty() ? nt_said : nt_said.empty() ? nt_part : nt_said + " " + nt_part;
  const uint32_t mark = nt_part.empty() ? all.size() : all.size() - nt_part.size();
  if (all == nt_live_of && mark == nt_live_mark) return;
  nt_live_of = all, nt_live_mark = mark;
  // (only the last few lines are shown: from a word ~260 letters back — measuring a whole note each time is not free)
  size_t from = all.size() > 260 ? all.find(' ', all.size() - 260) : 0;
  if (from == std::string::npos) from = 0;
  nt_ln = nt_wrap(gl_row_lab, all.c_str() + from, 352, nt_ll, NT_LINES, true);
  for (int i = 0; i < nt_ln; i++) {
    const int a = nt_ll[i].from + from, b = nt_ll[i].to + from;
    int m = constrain((int)mark, a, b);
    if (m > a && m < b && all[m - 1] == ' ') m--;  // (the space goes with the grey words)
    snprintf(nt_live[i][0], sizeof(nt_live[i][0]), "%.*s", m - a, all.c_str() + a);
    snprintf(nt_live[i][1], sizeof(nt_live[i][1]), "%.*s", b - m, all.c_str() + m);
  }
}

// ---------- When ----------
static void nt_when(uint32_t t, char *o, int n) {
  static const char *const MON[12] = {"Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"};
  if (!t) return (void)strlcpy(o, "No date", n);
  const time_t now = time(nullptr), at = t;
  struct tm a, b;
  localtime_r(&at, &a), localtime_r(&now, &b);
  if (a.tm_yday == b.tm_yday && a.tm_year == b.tm_year) snprintf(o, n, "Today, %02d:%02d", a.tm_hour, a.tm_min);
  else snprintf(o, n, "%d %s, %02d:%02d", a.tm_mday, MON[a.tm_mon], a.tm_hour, a.tm_min);
}

// ---------- The pages ----------
static void nt_mic_button(UpPage &P, float x, float r, float a, const HaloView &v) {
  const bool on = nt_state == NT_ON;
  up_primary(P, x, NT_BTN_Y, r + (on ? 5 * nt_lv : 0), nt_morph.x * (0.35f + 0.65f * nt_lv), on ? NT_IC_STOP : NT_IC_MIC,
             NT_ACC, NT_INK, nt_state == NT_ENDING ? a * 0.5f : a, v, on ? &gl_ra_ic38 : &gl_ra_ic43);  // (dimmed by alpha: the shape redraws on that, not on a colour)
}
static int nt_count() { return nt_listening() ? 1 : 2; }  // (dictating keeps its page)
static void nt_lay(int p, UpPage &P, float a, const HaloView &v) {
  if (p) return;  // (All notes: a list)
  const bool on = nt_listening();
  const bool saved = nt_saved_at && halo_ms() - nt_saved_at < 2500;
  up_title(P, on ? (nt_state == NT_ENDING ? "Finishing" : "Listening") : "Notes", a, v);
  if (on && nt_ln) {
    const float y0 = NT_TOP + (NT_LINES - nt_ln) * NT_LINE_H / 2;  // (the block in the middle until it fills)
    for (int i = 0; i < nt_ln; i++) {
      const float w0 = *nt_live[i][0] ? halo_text_width(gl_row_lab, nt_live[i][0]) : 0;
      const float w1 = *nt_live[i][1] ? halo_text_width(gl_row_lab, nt_live[i][1]) : 0;
      const float x = CX - (w0 + w1) / 2, y = y0 + i * NT_LINE_H;
      up_text(P, gl_row_lab, nt_live[i][0], nt_mid_lab, x, y, 0, UP_WHITE, w0 > 0 ? a : 0, v);
      up_text(P, gl_row_lab, nt_live[i][1], nt_mid_lab, x + w0, y, 0, NT_GREY, w1 > 0 ? a : 0, v);
    }
  } else {
    const char *big = on ? "Say something" : nt_err ? nt_err : saved ? "Saved" : "Tap and speak";
    const char *sub = on ? "It types as you talk" : nt_err ? "Tap to try again" : saved ? "Swipe for all notes" : "Your words become a note";
    up_text(P, gl_row_lab, big, nt_mid_lab, CX, 206, 1, UP_WHITE, a, v);
    up_text(P, gl_row_sub, sub, nt_mid_sub, CX, 238, 1, NT_GREY, a, v);
  }
  nt_mic_button(P, CX, NT_BTN_R, a, v);
}
static int nt_items(int p) { return p == 1 && !nt_listening() ? max(2, nt_n + 1) : 0; }
static float nt_item_h(int, int k) { return up_set_h(k); }
static char nt_first[NT_MAX][64], nt_at[NT_MAX][24];
static void nt_lay_item(int, int k, UpPage &P, float, float ac, const HaloView &v) {
  if (!k) return up_set_title(P, "All notes", ac, v);
  if (!nt_n) {
    up_text(P, gl_row_lab, "No notes yet", nt_mid_lab, CX, 40, 1, UP_WHITE, ac, v);
    up_text(P, gl_row_sub, "Speak one on the first page", nt_mid_sub, CX, 72, 1, NT_GREY, ac, v);
    return;
  }
  const int i = k - 1;
  if (i >= nt_n) return;
  strlcpy(nt_first[i], nt_notes[i].text, sizeof(nt_first[i]));  // (up_row cuts it to the pill with an ellipsis)
  for (int e = strlen(nt_first[i]); e > 0 && (nt_first[i][e - 1] & 0x80); e--) nt_first[i][e - 1] = 0;  // (a letter cut in half)
  nt_when(nt_notes[i].when, nt_at[i], sizeof(nt_at[i]));
  up_set_row(P, nt_first[i], nt_at[i], UP_ROW_BUTTON, 0, NT_ACC, NT_INK, ac, v);
}
static void nt_tap(int p, float x, float y) {
  if (!p) {
    if (!up_hit(x, y, CX, NT_BTN_Y, NT_BTN_R)) return;
    if (nt_state == NT_ON) nt_stop();
    else if (nt_state == NT_IDLE) nt_start(0);
    return;
  }
  const int k = up_list_hit(1, y);
  if (k >= 1 && k <= nt_n) nt_open(nt_ids[k - 1]);
}
static void nt_upd(int, float dt) {
  nt_morph.target = nt_state == NT_ON;
  halo_spring_run(nt_morph, K_NT, dt);
}
static const UpApp NT_APP = {nt_count, nt_lay, nt_tap, nt_upd, nullptr, NT_ACC, nullptr, false, nt_items, nt_item_h, nt_lay_item};

// ---------- The reader ----------
#define NR_LINES 72
#define NR_TOP 146.0f
static char *nr_buf;  // the note with its lines ended in place
static const char *nr_line[NR_LINES];
static int nr_n;
static char nr_title[24];
static float nr_btn_y() { return NR_TOP + nr_n * NT_LINE_H + 46; }
static int nr_count() { return 1; }
static float nr_height(int) { return fmaxf(466, nr_btn_y() + 100); }
static void nr_lay(int, UpPage &P, float a, const HaloView &v) {
  up_title(P, nr_title, a, v);
  for (int i = 0; i < nr_n; i++) {
    const float y = halo_view_y(v, NR_TOP + i * NT_LINE_H);
    if (y < -30 || y > 496) {  // (off the dial: its item stays in the row, hidden)
      up_text(P, gl_nt_txt, nr_line[i], nt_mid_txt, CX, NR_TOP + i * NT_LINE_H, 1, UP_WHITE, 0, v);
      continue;
    }
    up_text(P, gl_nt_txt, nr_line[i], nt_mid_txt, CX, NR_TOP + i * NT_LINE_H, 1, UP_WHITE, a, v);
  }
  const float y = nr_btn_y();
  up_secondary(P, CX - 104, y, 38, NT_IC_BACK, NT_CTRL, NT_ACC, a, v, gl_ra_ic31);
  up_secondary(P, CX, y, 38, NT_IC_TRASH, NT_CTRL, NT_ACC, a, v, gl_nt_ic31);
  up_primary(P, CX + 104, y, 44, 0, NT_IC_MIC, NT_ACC, NT_INK, a, v, &gl_nt_ic31);
}
static void nr_tap(int, float x, float y) {
  const float b = nr_btn_y();
  if (up_hit(x, y, CX - 104, b, 38)) nt_close();
  else if (up_hit(x, y, CX, b, 38)) ui_confirm_open({UI_IC_RESET, "Delete note?", nr_title, NT_ACC, nt_delete});
  else if (up_hit(x, y, CX + 104, b, 44)) {
    const uint32_t id = nt_open_id;
    nt_child = false;
    up_open(&NT_APP, 0);
    nt_start(id);
  }
}
static const UpApp NT_READ = {nr_count, nr_lay, nr_tap, nt_upd, nullptr, NT_ACC, nr_height};
static void nt_open(uint32_t id) {
  const int i = nt_find(id);
  if (i < 0 || !nr_buf) return;
  static NtLine l[NR_LINES];
  strlcpy(nr_buf, nt_notes[i].text, NT_LEN + 1);
  nr_n = nt_wrap(gl_nt_txt, nr_buf, 336, l, NR_LINES, false);
  for (int k = 0; k < nr_n; k++) nr_line[k] = nr_buf + l[k].from, nr_buf[l[k].to] = 0;
  nt_when(nt_notes[i].when, nr_title, sizeof(nr_title));
  nt_open_id = id, nt_child = true;
  up_open(&NT_READ);
}
static void nt_close() {
  nt_child = false;
  up_open(&NT_APP, 1);
}

// ---------- The screen (settings.h calls these) ----------
static void notes_begin() {
#ifdef __EMSCRIPTEN__
  nt_notes = (NtNote *)calloc(NT_MAX, sizeof(NtNote)), nr_buf = (char *)calloc(1, NT_LEN + 1);
#else
  nt_notes = (NtNote *)heap_caps_calloc(NT_MAX, sizeof(NtNote), MALLOC_CAP_SPIRAM);
  nr_buf = (char *)heap_caps_calloc(1, NT_LEN + 1, MALLOC_CAP_SPIRAM);
#endif
  if (!nt_notes) return;
  K_NT = halo_spring(HALO_M3X_FAST);
  nt_prefs.begin("notes", false);
#ifdef PW_STT_HOST
  strlcpy(nt_host, PW_STT_HOST, sizeof(nt_host));  // (this Load's computer)
#endif
  char k[8];
  for (int i = 0; i < NT_MAX; i++) {
    snprintf(k, sizeof(k), "n%d", i);
    if (!nt_prefs.isKey(k)) break;
    if (nt_prefs.getBytes(k, &nt_notes[i], sizeof(NtNote)) <= offsetof(NtNote, text)) break;
    nt_notes[i].text[NT_LEN] = 0, nt_ids[i] = nt_next_id++, nt_n++;
  }
  if (nt_prefs.isKey("host") && !*nt_host) nt_prefs.getBytes("host", nt_host, sizeof(nt_host) - 1);
  halo_command("stt", [](const char *a) {
    if (!strncmp(a, "host", 4)) {
      if (a[4] == ' ' && a[5]) strlcpy(nt_host, a + 5, sizeof(nt_host)), nt_prefs.putBytes("host", nt_host, strlen(nt_host) + 1);
      return (void)LOG("stt host: %s\n", *nt_host ? nt_host : "(none)");
    }
    nt_line(a);
  });
  halo_command("notes", [](const char *) {
    LOG("notes: %d, %d bytes\n", nt_n, nt_bytes(-1));
    for (int i = 0; i < nt_n; i++) LOG("  %u: %s\n", (unsigned)nt_notes[i].when, nt_notes[i].text);
  });
}
static void notes_enter() {
  nt_mid_lab = halo_text_mid(gl_row_lab, "Hxkdg"), nt_mid_sub = halo_text_mid(gl_row_sub, "Hxkdg"), nt_mid_txt = halo_text_mid(gl_nt_txt, "Hxkdg");
  nt_seen = halo_ms(), nt_err = nullptr, nt_saved_at = 0;
#if NT_NET
  nt_net_open();
#endif
  if (up_app == &NT_READ && nt_child) return;  // (back from the question over the reader: as it was)
  if (up_app != &NT_APP) nt_child = false, up_open(&NT_APP);
}
static void notes_update(float dt) {
  nt_seen = halo_ms();
#if !defined(__EMSCRIPTEN__)
  rc_mic_want = true, rc_seen = halo_ms();  // (the microphones warm before the button; recorder.h switches them)
#endif
  up_update(dt);
}
static void notes_layout(const HaloView &v) {
  if (nt_listening()) nt_live_make();
  up_layout(v);
}
static void notes_draw() { up_draw(); }
static bool notes_busy() { return nt_listening(); }
// Every frame, whatever is on screen
static void notes_tick(float dt) {
  std::string in;
  {
    std::lock_guard<std::mutex> l(nt_mx);
    in.swap(nt_in);
  }
  for (size_t a = 0, b; (b = in.find('\n', a)) != std::string::npos; a = b + 1)
    if (b > a) nt_take(in.substr(a, b - a));
  nt_lv += ((float)nt_lv_in - nt_lv) * fminf(1, dt * 14);
  if (nt_state == NT_IDLE) nt_live_of.clear(), nt_ln = 0;
  if (nt_seen && halo_ms() - nt_seen > 1000) {  // the screen is gone: what was said is kept, the microphones and Wi-Fi off
    if (nt_state == NT_ON) nt_stop();
#if NT_NET
    if (!nt_go) nt_task_on = false;
#endif
    if (nt_state == NT_IDLE) nt_seen = 0;
  }
  if (nt_state == NT_ENDING && halo_ms() - nt_end_at > 6000) nt_finish();  // (no end came)
#if NT_NET
  if (nt_seen && rc_mic_on && rc_mic_ok) nt_mic_take();
#endif
}
// The Recorder leaves the microphones' ring alone while Notes listens (recorder.h: recorder_tick)
static bool nt_owns_mic() { return nt_seen != 0; }
#endif
