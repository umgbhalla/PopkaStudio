// PopkaWatch — the board firmware of PopkaStudio (docs/devlog.md): the screen made in the editor.
//
// The home is HaloWatch's face (projects/HaloWatch/face.h), one to one, made of layers — the date, the clock and the
// weather pill, as many of each as the editor put on the screen, where it put them and as it styled them (face.h); the
// other screens are made of the same layers and open over the face from a layer with a link, as HaloWatch opens its
// Weather screen from the pill (Fade; on the round watch, back from the left edge). HaloWatch's Weather screen and its
// gallery are layers too (wxscreen.h, gallery.h): the gallery is reached by a swipe up on the face, its cards open
// their screens with the Android 16 transition (back — a swipe from the left edge). The editor writes layers.h and
// assets/halo.conf (the fonts and icons at the sizes picked); tools/halo_assets.py makes them into src/halo_assets.*.
// The other parts of HaloWatch (Always On, the buttons, the screens behind the gallery's cards) come into PopkaStudio
// one at a time.
//
// The editor builds a copy of this folder with its own layers in build/PopkaStudio/PopkaWatch and flashes that; this
// folder holds the default — HaloWatch's face as it is, so ./tools/flash.sh firmware/PopkaWatch shows it.
// The same code runs in the editor's browser page (studio/engine): what the page shows is what the board shows.
// Commands: demo, wx N, tick [N], day (face.h); aod, idle, sleep, wake (power.h); time N; live (live.h); hello (hello.h);
// ntp, wifi, wifi scan
// (with Wi-Fi: HaloClock.h); Halo's own — face / face off, back,
// boot / boot long, pwr / pwr long, steps (power.h, steps.h), shot, trace, sys, log ...
#pragma GCC optimize("O3", "fast-math")
#include <Halo.h>
#include "config.h"  // the editor's Functions that decide what is built at all: Wi-Fi, Bluetooth; the zone, 12/24 h
#if FN_WIFI
#include <HaloClock.h>  // the time from the internet (and the networks the board sees: the command wifi scan)
#if __has_include("wifi_net.h")
#include "wifi_net.h"  // the network picked in the editor — written into the editor's build copy only, never into git
#endif
#else
static inline bool halo_clock_valid() {  // no Wi-Fi: the time comes from the computer (studio.py: the command time)
  return time(nullptr) > 1735689600;
}
#include "wifiscan.h"  // no Wi-Fi function: still "wifi scan" — the editor's Wi-Fi window lists the networks it sees
#endif
#include "src/halo_assets.h"

#define W HALO_W
#define CX (HALO_W / 2.0f)
#define CY (HALO_H / 2.0f)

#include "weather.h"  // the weather: the editor's cities (wxdata.h) and their weather
#include "face.h"     // the watch face made of layers
#include "wxfetch.h"  // fresh weather from Open-Meteo over Wi-Fi (only with Wi-Fi)
#include "confirm.h"  // one confirm for the whole watch (Material 3 for Wear OS): power off first
#include "power.h"    // the Functions: Always On, the BOOT and PWR buttons
#include "sysset.h"   // Settings: seven pages and their panels (upager.h, the paged app screens, comes in with it)
#include "launcher.h"  // the Apps launcher: pages of round icons, its settings (the gallery screen, on the pager)
#if HAS_SHADE && defined(HALO_ROUND)
#include "qsapp.h"     // the quick settings panel's pages: Controls, Levels, Shade settings (shade_round.h pulls it)
#endif
#if HAS_WXAPP
#include "wxapp.h"    // Weather: one long page on the kit — hero, 12 hours, 7 days, details, location
#endif
#if HAS_RAPP
#include "radioapp.h"  // the Radio as four pages: Station, Stations, Volume, Radio settings (upager.h)
#endif
#if HAS_MUSIC && defined(HALO_ROUND)
#include "muapp.h"    // Music on the round board: Now playing, Volume, Queue, Music settings — paged (upager.h)
#endif
#if HAS_RECORDER && defined(HALO_ROUND)
#include "recapp.h"   // the Recorder's pages: capture, Recordings (and a clip's playback), its settings (upager.h)
#endif
#if HAS_CLOCKS
#include "clocks.h"   // Stopwatch, Timer, World clock — paged apps (upager.h)
#endif
#if HAS_NOTES
#include "notes.h"    // Notes: speak and the words are typed — the computer recognizes them (tools/stt; upager.h)
#endif
#include "steps.h"    // today's steps (only with a Steps layer)
#include "bt.h"       // Bluetooth (only when it is on)
#include "live.h"     // Live: the layers' looks from the editor over USB, at once (no Load)
#include "hello.h"    // hello: who this board is — its model, the firmware, the project (the editor asks)

static void update(float dt) {
  halo_finger_update();  // the finger — once a frame, first
  live_tick();           // the editor's Live: the layers it sent since the last frame (it wakes the screen)
  power_tick(dt);        // Always On, sleep and the buttons — before the face: in Always On its digits don't roll
  steps_tick();          // today's steps (the motion chip counts them)
  settings_tick(dt);     // Display: the brightness glides to the slider's value (power.h sends it); Battery: its words
  wx_poll();             // new weather from the Wi-Fi task — to the pills and pages (it rolls)
  face_tick(dt);         // the time, the date and the layers' animations, on every screen
  power_view();          // the whole interface's view on the way to Always On (after face_tick: its minute is fresh)
  gallery_tick();        // a card tapped in the last frame: open its screen (face.h)
  ui_tick();             // what the apps asked to show: a result over the screen (confirm.h)
#if HAS_WXAPP
  wa_keep_location();    // Weather: a location just found — kept
#endif
#if HAS_CLOCKS
  clocks_tick();         // the timer runs out wherever the watch is: the result, the beeps
#endif
#if HAS_SHADE && defined(HALO_ROUND)
  const bool shade_was_visible = sh_px > 0;
#endif
#if HAS_SHADE
  shade_tick(dt, pw_mode == PW_ACTIVE && pw_amb.x == 0 && !pw_locked);  // the quick settings panel: its finger first
#endif
#if HAS_SHADE && defined(HALO_ROUND)
  const HaloFinger finger = halo_finger;
  // Block app input through the final frame of dismissal and through release of a shade gesture.
  const bool shade_owns_finger = shade_was_visible || sh_px > 0 || finger.owner == &sh_owner;
  if (shade_owns_finger) halo_finger = {};
#endif
  halo_nav_update(dt);   // the face, the gallery, the screens open over them, the transitions, the ways back
#if HAS_SHADE && defined(HALO_ROUND)
  if (shade_owns_finger) halo_finger = finger;
  shade_layout(0, face_scr[0], shade_index(face_scr[0]), HaloView());
#endif
}

static void draw() {  // both cores, each its part of a band
#if HAS_SHADE && defined(HALO_ROUND)
  shade_overlay_draw();
#else
  halo_nav_draw();
#endif
#ifdef HALO_ROUND
  power_draw();
#endif
}

void setup() {
#if !defined(HALO_ROUND) && !defined(__EMSCRIPTEN__)
  layers_alloc();  // (layers.h: this board's PSRAM is in the heap only now)
#endif
  face_build();
  gallery_begin();      // the gallery (if the project has one) — lib/Halo's main screen: a swipe up on the face
#ifdef HALO_ROUND
  halo_nav_bottom_back(false);
#endif
  // Apps is always a swipe up from anywhere on the face — with one face or many (sideways is the faces'; the old
  // "swipe": "side" project setting — Apps to the left — no longer changes it, so the gestures never depend on how
  // many faces there are)
  halo_nav_face(FACE);  // the home: the board starts on it
  HaloConfig cfg;
  cfg.name = "PopkaWatch";
  settings_load();  // Display's saved brightness, the battery's history (flash)
  cfg.brightness = pw_awake_level;  // Display's (else HaloWatch's default: Settings -> Display, step 7)
#if defined(HALO_SQUARE) && HAS_RADIO && FN_WIFI && !defined(__EMSCRIPTEN__)
  cfg.buffers = 2;  // (the square with the Radio: Wi-Fi, the stream and the speaker left 5 KB of internal memory with three
                    // band buffers of 15 KB — boards/lcd4b/hardware.md; as the 7″'s hf_tiles(2))
#endif
  halo_begin(update, draw, cfg);
  power_build();         // the motion sensor (it wakes the board when picked up) and the commands aod, idle, sleep
#if HAS_SETTINGS
  sysset_begin();        // Settings: what was kept (Always On, how it wakes, 12/24 h, the volume)
#endif
#if HAS_WXAPP
  wxapp_begin();         // Weather: the location kept (Use my location) — before Wi-Fi's first fetch
#endif
#if HAS_CLOCKS
  clocks_begin();        // World clock: the cities kept
#endif
#if HAS_NOTES
  notes_begin();         // Notes: what was kept; where the recognizer is
#endif
  steps_build();         // the chip's pedometer, today's steps from flash
  live_build();          // the command live (the editor's Live)
  hello_build();         // the command hello (the editor: is this board ours, and which project)
  setenv("TZ", TZ, 1), tzset();
  // The time from the computer: studio.py sends "time <seconds since 1970, UTC>" after Flash (also with Wi-Fi: the
  // clock is right at once, before the first sync)
  halo_command("time", [](const char *a) {
    const long long t = atoll(a);
    if (t < 1735689600) return;
#ifndef __EMSCRIPTEN__  // (the editor's page has the computer's clock already)
    const timeval tv = {(time_t)t, 0};
    settimeofday(&tv, nullptr);
#endif
    LOG("time: set by the computer\n");
  });
#if FN_WIFI
  wx_begin();  // the weather with every Wi-Fi wake (every 30 minutes)
#ifdef PW_WIFI_MORE  // (the other saved networks: tried in turn when the main one is not there)
  static const char *const wifi_more[][2] = PW_WIFI_MORE;
  for (auto &n : wifi_more) halo_clock_network(n[0], n[1]);
#endif
#ifdef PW_WIFI_SSID
  halo_clock_begin(TZ, PW_WIFI_SSID, PW_WIFI_PASS);  // Wi-Fi — to learn the time; the editor's network
#else
  halo_clock_begin(TZ);  // Wi-Fi — to learn the time; the shared network (HaloClock.h), if there is one
#endif
#endif
  bt_begin();
#if !FN_WIFI
  wifiscan_build();  // (the editor's Wi-Fi window: the networks around, before the first Load with Wi-Fi)
#endif
  Serial.println("setup done");
}

void loop() {
  halo_loop();
  steps_write();  // flash: here, not in the frame task
  bt_tick();      // Bluetooth starts a moment after the first frames
  settings_poll();  // Display's brightness and the battery's history into flash
#if HAS_SHADE
  shade_poll();  // (the panel's own brightness, without Display)
#endif
#ifdef HALO_ROUND
  power_shutdown_poll();
#endif
}
