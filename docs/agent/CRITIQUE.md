# Adversarial review: the PopkaWatch Voice Agent plan (2026-11-30)

I checked these myself: the repo code (bt.h, studio.py, halo_es_audio.cpp, radio_net.h, recorder.h, flash.py, state.js, the core sdkconfig.h), the Anthropic docs (fetched with the docs MCP: effort, refusals-and-fallback, prompt-caching, mcp-connector, web-search-tool, pricing) and the Cloudflare docs (aura-1, nova-3, Durable Object WebSockets, DO release notes, Access for Workers). I printed key names only and spent nothing.

## A. Corrections (claim → verdict → evidence → fix)

**1. `web_search_20260209` for voice turns → wrong choice for latency.**
- Evidence: the web-search-tool doc says that from `_20260209` on, "Claude can write and run code that filters the search results". `allowed_callers` defaults to `["code_execution_20260120"]`, and the API sets up code execution automatically. That is an extra sandboxed hop inside a spoken turn.
- Fix: use `web_search_20250305` (basic) with `max_uses:1–2` for Talk. Keep dynamic filtering for background jobs.

**2. "Speak `text_delta` sentence by sentence" + `fallbacks:"default"` → audio can be wrong, and nothing in the plan handles it.**
- Evidence: refusals-and-fallback, "Streaming". A decline can come mid-output. The open block closes, a `fallback` block marks the boundary, and "the fallback model continues from the partial output". The page also says to "treat any partial output as incomplete and discard it" (refusal section). If the decline comes before any output, TTFB includes the declined attempt.
- Fix:
  - Watch for `content_block_start` with type `fallback` and send `{"type":"abort"}`-style flush semantics (a `tts` flush) to the watch.
  - Log `usage.iterations`.
  - Keep `between_tools` (verified: accepted at low/medium/high, 400 at xhigh/max, per the effort doc).

**3. Nova-3 HTTP with raw `linear16` → not documented as working.**
- Evidence: the CF nova-3 page lists `encoding` (linear16…), `channels`, `keyterm` (type **string**, not an array) and `smart_format`. There is **no `sample_rate` parameter**. Headerless PCM needs a rate.
- Fix:
  - In the Worker, prepend a 44-byte WAV header and send it as `audio/wav`; drop `encoding`.
  - Pass `keyterm:"Popka"`, not `["Popka"]`.
  - Experiment 3 should check this first.

**4. aura-1 `{encoding:"linear16", container:"none", sample_rate:16000}` → plausible but unconfirmed.**
- Evidence: the aura-1 page lists the `encoding` and `container` enums. `sample_rate` has no listed values ("depend on the encoding"). Price confirmed at $0.015/1k chars. No text-length limit is stated.
- Fix: Phase 0 test #4 must assert the byte count is about 32 000 B/s. If 16 k is rejected, fall back to 24 000 and resample on the watch, the rn_out path [voice] already proposed.

**5. "Talk is not a layer kind" → contradicts how every app enters this codebase.**
- Evidence:
  - Recorder, Radio and About are all gated by layer types. `studio.py:1863` has `FN_ABOUT … if any(layer['type'] in ('devcard','device'))`.
  - `state.js:162` `KIND_INDEX` has `recorder: 32` and `radio: 44`.
  - `state.js:716-728` `SECTIONS` feeds the Apps list and gallery.
- A Talk app with no kind would not appear in the editor's Apps list or in the wasm simulator, and CLAUDE.md says new apps go through `KINDS` + `KIND_INDEX` + the `FL_*` enum.
- Fix: add `talk` as a kind (studio.py `KINDS`, `state.js` `KIND_INDEX`/`SECTIONS`, `face.h` `FL_*` with the same number), and derive `FN_TALK` from the layer, as `FN_ABOUT` is derived.

**6. "Add the function toggle to state.js only if it has a functions UI" → it has one, and it enforces radio exclusivity.**
- Evidence:
  - `state.js:353-360`: `fnOf` and `ALONE = { wifi: 'bt', bt: 'wifi' }`. Turning one on turns the other off.
  - `studio.py:241` `FUNCTIONS` must stay "the same" as state.js.
- Fix: Talk must force `wifi` on, and the UI must show that it excludes BT, in both files.

**7. "Promote default-project.json; flash.py reads it when no project given" → would regress the user's flow.**
- Evidence: `tools/watch/flash.py:48-49` already defaults to `projects/kolkata-full-watch.json` (gitignored by `/projects/`). It falls back to `default_project()` only when that file is missing.
- Fix: use the tracked default only as the fallback that replaces `default_project()` in flash.py and build_all. Never let it take precedence over `projects/kolkata-full-watch.json`.

**8. CONFLICT 8, "is core BLE already NimBLE?" → yes, settled.**
- Evidence:
  - `.tools/arduino-s3/toolchain/esp32s3-libs/qio_opi/include/sdkconfig.h` has `CONFIG_BT_NIMBLE_ENABLED 1` and `CONFIG_BT_NIMBLE_MEM_ALLOC_MODE_INTERNAL 1`.
  - The `bt.h:8` comment says "(NimBLE, the core keeps it internal)".
- So switching to NimBLE-Arduino gains only host tuning: EXT_ADV off (about 9 KB, measured by [e3a]), MSYS_2=0 and fewer roles. The prebuilt controller's internal RAM is unchanged.
- Fix: expect about 10–20 KB, not 35–40 KB. Rate R2′ as unlikely to clear 25 KB alone. Plan for R2 (lib-builder with `SPIRAM_TRY_ALLOCATE_WIFI_LWIP`; the grep confirms it is unset) or F2 as the realistic path. [e3a]'s StopWatch ended at about 15 KB free, under our 25 KB gate.

**9. "HID advertises only while a command runs" alongside always-on ANCS/AMS/CTS → the two goals conflict.**
- ANCS needs a persistent bonded link from the same peripheral. If that peripheral's GATT also exposes the HID service, iOS treats it as a connected keyboard the whole time, which hides the on-screen keyboard (the gotcha [var] and [e3a] cite).
- "Advertising on demand" does not help an already-connected link. iOS also caches the GATT/report map at pairing (`hid-mode-switch.md`), so adding and removing the HID service needs Service Changed or a re-pair.
- Fix, pick one:
  - (a) two BLE identities (separate addresses and bonds): ANCS always, HID on demand, at the cost of reconnecting for 1–3 s per command;
  - (b) one identity with HID always present, and send Eject (0xB8) to restore the keyboard;
  - (c) ANCS/AMS only, and drop the keyboard path.
- Verify on a phone before writing hid.h.

**10. Latency of 1.5–2.5 s → optimistic. Three costs are left out.**
- (i) **A cold WSS connect per turn.** The watch closes 30 s after a turn, so the next press pays DNS, TCP, the mbedTLS handshake on the S3 (often about 0.5–1.5 s; not measured here) and the HTTP Upgrade.
  - Fix: open the socket on button press, in parallel with recording, and buffer the mic in the PSRAM ring. Release must never wait on a handshake.
- (ii) **Geography.** The watch is in Kolkata. The DO sits near its first caller; Anthropic's API is US-hosted.
  - The Worker→Anthropic leg adds about 200–300 ms of RTT on TTFB and on each tool round trip.
  - Pass a DO `locationHint` and measure.
- (iii) **The sentence splitter waits for the first full sentence.** Flush on the first comma/clause or after about 60 chars.
- Realistic target: **2–3.5 s**. Measure it before promising it.

**11. Mic ring overrun during network stalls → a real data-loss risk.**
- Evidence: `halo_es_audio.cpp:36,275` sets `MIC_RING` to 16384 samples and drops the oldest past 3/4 of the ring. That is about 0.56 s at 22 050 Hz.
- If one task both reads the mic and blocks in a TLS write or connect, the start of the utterance is lost.
- Fix: drain `halo_mic_read` from the UI loop or a dedicated task into a large PSRAM send ring (at least 2 s). `tk_net` only drains that ring.

**12. 22 050→16 000 with "the rn_out stepper (2-tap low-pass)" → aliasing.**
- `rn_out` was built to upsample MP3 output. Downsampling needs an anti-alias filter below 8 kHz: energy from 8–11 kHz folds back.
- Fix: a short polyphase FIR (15–31 taps), which is cheap on the S3. Or an integer path: 22 050 → 11 025 is not usable for STT, so use the FIR.

**13. TLS posture → the plan copies the Radio's `setInsecure()` (`radio_net.h:198`) by implication.**
- Radio needs no certificate check ("a radio stream carries nothing secret"). Talk sends a bearer token, so it must check one.
- Evidence: `CONFIG_MBEDTLS_CERTIFICATE_BUNDLE 1` is in the core sdkconfig.
- Fix: `NetworkClientSecure::setCACertBundle(...)`, or pin the Cloudflare roots. The extra internal RAM is small. Allow plain `ws://` only against a `wrangler dev` LAN IP behind a debug build flag.

**14. Pairing security holes.**
- **Device-code phishing.** Anyone can `POST /pair/start` and show a code. Access stops strangers, but the owner can still be socially engineered into approving an attacker's code.
  - Fix: the confirm page shows the requesting device's hw_id suffix, firmware, coarse geo/ASN and age, and the watch shows the same short fingerprint.
  - Rate-limit `/pair/start` per IP.
  - At most one pending code per hw_id.
- **`?token=` in URLs** leaks into CF logs, browser history and Referer headers.
  - Fix: accept it only on the simulator route, through a 60 s single-use ticket from `POST /v1/ticket`. Never accept the long-lived token in a query string.
- **"Check token BEFORE waking"** still wakes the Registry DO on every connect.
  - Fix: make the token `device_id.HMAC(PAIR_SECRET)`, verified statelessly in the Worker. Check revocation inside WatchDO, which is woken anyway.
- **Token at rest.** `CONFIG_NVS_ENCRYPTION` is not set (grep empty), so `esptool read_flash` over USB dumps it.
  - Fix: accept the risk explicitly, make the token revocable from the owner page, and make sure no serial command (`talkstat`, logs) prints it.
- **The Poki OAuth refresh token stored in our DO** gives full control of the phone.
  - Fix: encrypt it with a Worker secret key.
  - The MCP connector's `authorization_token` is sent to Anthropic, and the doc says the connector is not ZDR-eligible. Disclose that.

**15. Poki through the MCP connector → long tool calls are unverified.**
- Poki calls can take 25–140 s. The connector doc I read gives no timeout. Nothing shows the connector forwarding MCP OAuth refresh: our Worker must refresh tokens before each request.
- Fix: Phase 2 test #1 is a deliberately slow `do` with an approval, timed end to end. Fallback: run our own MCP client in the DO (Agents SDK `addMcpServer`) and expose Poki as client tools.

**16. Cost figures → mostly right.**
- Confirmed:
  - Sonnet 5.5 is $2/$10, with cache write $2.50 (5 min) and cache read $0.10 (0.05×) (pricing doc).
  - The cache minimum is 512 tokens (prompt-caching doc).
  - Nova-3 is $0.0052/min over HTTP and $0.0092/min over WS.
  - aura-1 is $0.015 per 1k chars.
  - DO WebSocket messages are billed 20:1 (DO release notes, 2024-04-01).
- "$50 ≈ 4,000+ turns" holds.
- The [api] footnote that "computer_toolset… not in Managed Agents" is plausible, but I did not re-check it.

**17. Hibernation claims → correct.**
- DO websockets doc: "Hibernation is only supported when a Durable Object acts as a WebSocket server. Outgoing WebSockets do not hibernate", and an outbound WS "prevents eviction for up to 15 minutes".
- An in-flight Anthropic `fetch` also keeps the DO awake during a turn. That is expected and negligible.

**18. Access on `/p/:code` → feasible.**
- Workers docs, "Protect a specific hostname, Custom Domain, or path", includes `workers.dev` hostnames.
- Caveat: Access must not cover `/v1/watch` or `/pair/*`. Use a hostname-and-path app, not "protect the whole Worker".

**19. Partition and flash headroom → confirmed.**
- `boards.txt:1342` gives `app5M_fat24M_32MB` → `large_fat_32MB` with `upload.maximum_size=4718592`.
- The [shr] 75 % figure stands, and flash is not the constraint.

**20. Bus-rate conflict → settled for [voice].**
- `halo_es_audio.cpp:9-10` says the RX channel is never deleted, because MCLK runs off its divider. `audio_start` logs "already running at %d Hz, not %d" (line 171) and keeps the old rate.
- `RC_HP` (`recorder.h:59`) is hard-coded for 22 050. A shared HP filter must be recomputed for any other rate.

**21. Studio and wasm breakage from cuts.**
- F1 (Latin-only Radio fonts) changes the generated `halo_assets.cpp`, which is shared by all five boards and the wasm. Rebuild `studio/web/build` and run `build_all.py`.
- G3/G4 (LFS or gitignoring generated assets) break the studio page's wasm loads and the raw-folder build. Keep those as "ask" with that stated cost.

## B. Missing items

1. **Connect-on-press / pre-warm** (A10) and **mic-drain decoupling** (A11). Without both, the latency and audio-loss numbers don't hold.
2. **Battery and power.**
   - Wi-Fi held (`hclk_hold`) plus `halo_stay_awake(true)` from `halo_mic_begin` blocks light sleep.
   - A 140 s Poki wait with the WS open costs real mAh.
   - Add a "working" mode that drops Wi-Fi power save only while streaming, and a hard turn timeout.
3. **Concurrency rule.** What happens when Radio, Music or Recorder is playing and Talk starts? Talk needs priority in `snd_fill` and an explicit pause/resume of Radio, which owns the TLS memory.
4. **Turn-level abort semantics.** On `abort`, cancel the Anthropic stream (`AbortController`), cancel the TTS `ReadableStream`, and drop queued frames. Don't bill and play stale sentences.
5. **History cap.** Append-only history with thinking blocks grows without limit. Cap the turns or summarize at a cache boundary, and say when the 5-min cache TTL expires (every cold turn rewrites the prefix).
6. **Offline and error UX.** No Wi-Fi, DNS failure, 401 or revoked token, budget exhausted: map each to an earcon and a screen state. The `error{code}` list exists, but the watch behaviour does not.
7. **The upcheck/render loop for Talk.** The wasm mic stub needs a fake WS/server mode, so `render.mjs` can show the listening, thinking and speaking states without a network.
8. **The CF token scope check is a 2-minute curl.** Run `GET /accounts/{id}/tokens/verify` and a `wrangler deploy --dry-run` with the `ai` binding before any code is written.
9. **A Console spend limit on the Anthropic key** has to be set by the user in the Console. The plan can't do it. Note that PopkaStudio's `.env` (`ANTHROPIC_API_KEY`, verified by name) and durelo's `.env` (`CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID` only) should never both be sourced into one shell that runs `wrangler` with verbose logging.

## Recommendations for us

1. **Fix the plan's file list before coding.**
   - Talk becomes a **layer kind**: KINDS, KIND_INDEX, SECTIONS, the `FL_*` enum, and `FN_TALK` derived from the layer.
   - Update the `ALONE` logic in state.js and studio.py `FUNCTIONS` together.
   - flash.py keeps `projects/kolkata-full-watch.json` first.
2. **Make these Worker changes now:**
   - wrap PCM in WAV for Nova-3 and pass `keyterm` as a string;
   - use `web_search_20250305`;
   - handle `fallback` blocks mid-stream with a watch flush;
   - use stateless HMAC tokens, with no long-lived `?token=`;
   - verify Turnstile and Access on `/p/*` only, and show a device fingerprint on confirm.
3. **Make these firmware changes now:**
   - connect WSS on press, not on release;
   - drain the mic into a PSRAM send ring (at least 2 s) independent of `tk_net`;
   - use a FIR anti-alias for 22 050→16 000;
   - check certificates with `setCACertBundle`;
   - never print the token.
4. **Re-baseline expectations:** about 2–3.5 s to first sound until it is measured. Add a DO `locationHint` test from India in Experiment 3.
5. **Phase 2/3 gating:**
   - Expect the NimBLE-Arduino tuning alone to fall short of 25 KB, because the core is already NimBLE.
   - Budget for R2 (lib-builder) or F2 (Radio-or-Agent build) as the realistic paths.
   - Before writing `hid.h`, settle the ANCS-plus-HID keyboard-hiding conflict (A9) on a real iPhone.
6. **The Poki path:** first run one timed, approval-gated `do` through the Messages MCP connector. If it times out, move the MCP client into the DO.
7. **Order of experiments today:**
   1. CF token verify plus a dry-run deploy.
   2. `/v1/models` with the key.
   3. One Messages call checking effort low, `between_tools` and `fallbacks`.
   4. aura-1 PCM byte-rate check.
   5. Nova-3 WAV transcription.

   Total under $0.10.