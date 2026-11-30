# ESP32-S3 voice-agent front-ends, and how to build a Talk app on PopkaWatch

Everything here is from reading the sources and docs; nothing was run on the watch. Numbers marked *est.* are my estimates, not measurements.

## 1. xiaozhi-esp32 (78/xiaozhi-esp32)

Cloned to `/private/tmp/claude-501/-Users-zeus-hub-PopkaStudio/35719a65-3b4c-4284-a1f3-ef9668732e3c/scratchpad/repos/xiaozhi-esp32`.

**It already supports our exact board.** `main/boards/waveshare/esp32-s3-touch-amoled-1.75/config.h`, variant `_1_75C`:
- I2S pins: MCLK GPIO16, WS 45, BCLK 9, DIN 10, DOUT 8.
- Codecs: ES8311 plus ES7210. PA on GPIO46. I2C on 15/14.
- `AUDIO_INPUT_SAMPLE_RATE 24000` and `AUDIO_OUTPUT_SAMPLE_RATE 24000`.
- `AUDIO_INPUT_REFERENCE true`, so the ES7210 carries a playback-reference channel.
- `config.json` sets `CONFIG_USE_DEVICE_AEC=y`.

It is ESP-IDF only (`idf: >=6.0.1`, `espressif/esp-sr: ==2.4.7`, `esp_audio_codec ~2.5.0` in `main/idf_component.yml`), not Arduino.

**WebSocket protocol** (`docs/websocket.md`, `main/protocols/websocket_protocol.cc`, 260 lines):
- **Handshake headers:** `Authorization: Bearer <token>`, `Protocol-Version`, `Device-Id` (the MAC), `Client-Id` (a UUID).
- **Device hello:** `{"type":"hello","version":1,"features":{"mcp":true,"aec":true},"transport":"websocket","audio_params":{"format":"opus","sample_rate":16000,"channels":1,"frame_duration":60}}`.
- **Server hello:** must echo `transport:"websocket"`. It may add a `session_id` and its own `audio_params` (24 kHz downlink is normal). If no hello arrives within 10 s, the device gives up.
- **Binary frames:**
  - v1: raw Opus.
  - v2: `{u16 version, u16 type, u32 reserved, u32 timestamp_ms, u32 size}` header (the timestamp is for server-side AEC).
  - v3: `{u8 type, u8 rsv, u16 size}` header.
- **Device → server JSON:**
  - `listen` with `state: start|stop|detect` and `mode: auto|manual|realtime`.
  - `abort` with `reason: "wake_word_detected"`.
  - `mcp` with a JSON-RPC 2.0 `payload`.
- **Server → device JSON:**
  - `stt {text}`
  - `llm {emotion,text}`
  - `tts {state: start|stop|sentence_start, text}`
  - `mcp` (e.g. `tools/call` with `self.light.set_rgb`)
  - `system {command:"reboot"}`
  - `alert {status,message,emotion}`
  - `custom`
- The old `type:"iot"` messages are deprecated in favour of MCP (`docs/mcp-protocol.md`, 599 lines).
- Downlink frames that arrive while the device is listening are dropped.
- States: Idle → Connecting → Listening ⇄ Speaking. TTS stop returns to Listening in auto mode, or to Idle in manual mode.

**MQTT+UDP variant** (`docs/mqtt-udp.md`): MQTT carries the JSON. The hello reply carries `udp.server/port/key/nonce`. Audio goes over UDP as `|type 1B=0x01|flags 1B|len 2B|ssrc 4B|timestamp 4B|seq 4B|payload|`, AES-128-CTR, with the counter built from timestamp and sequence. This is not usable from a Cloudflare Worker (no inbound UDP), so ignore it.

**Audio pipeline** (`main/audio/README.md`, `audio_service.h/.cc`):
- Flow: AudioInputTask → one `AfeAudioEngine` on S3 → 16 kHz mono → encode queue → `OpusCodecTask` → send queue → network. Downlink runs the reverse, with resampling after decode.
- `OPUS_FRAME_DURATION_MS 60`.
- Decode queue holds 1200/60 = 20 packets (1.2 s); send queue 2.4 s; playback queue 2 tasks.
- `AUDIO_POWER_TIMEOUT_MS 15000`: codec ADC/DAC are powered down after 15 s idle.
- Opus encoder (`audio_service.h:67-80`): 16 kHz mono, `BITRATE_AUTO`, `APPLICATION_AUDIO`, `complexity 0`, DTX on, VBR on, FEC off.
- Task stacks: `opus_codec` 2048×12 = 24 KB; `audio_input` 6 KB pinned to core 0, priority 8; `audio_output` 4 KB.
- AFE: `afe_config_init(fmt, models, AFE_TYPE_FD, AFE_MODE_LOW_COST)`, `aec_init = codec->input_reference()`, `VAD_MODE_0` plus a vadnet model, `AEC_NLP_LEVEL_VERYAGGR`. Noise suppression is off (no NSNet model is shipped).
- WakeNet runs inside the same AFE. The last 2 s of PCM sit in a 64 KB PSRAM ring so the wake word can be uploaded for voice-print checks.
- Partitions: v2 `32m.csv` is ota_0/ota_1 at 4 MB each plus 16 MB `assets`. Wake-word models load from `assets`, not a fixed `model` partition.

## 2. ESP-SR, ESP-ADF and Opus cost on S3

**ESP-SR benchmark, ESP32-S3** ([docs.espressif.com/projects/esp-sr/.../benchmark](https://docs.espressif.com/projects/esp-sr/en/latest/esp32s3/benchmark/README.html)):

| Config | Internal RAM | PSRAM | Feed CPU | Fetch CPU |
|---|---|---|---|---|
| AFE MR, SR, LOW_COST | 60.1 KB | 739.7 KB | 8.8 % | 9.8 % |
| AFE MR, FD, LOW_COST | 60.2 KB | 777.7 KB | 12.1 % | 9.8 % |
| AFE MMNR (2 mics + ref) | 79 KB | 1.15–1.24 MB | 24–30 % | 22.9 % |

- WakeNet9 at 2 channels: 16 KB RAM, 324 KB PSRAM, 3.0 ms per 32 ms frame.
- MultiNet7: 18 KB RAM, 2.9 MB PSRAM, 11 ms per frame.

**ESP-SR in our Arduino core (3.3.11).** It is bundled: `.tools/arduino-s3/hardware/esp32/esp32/libraries/ESP_SR`, with `libwakenet.a`, `libmultinet.a` and `libesp_audio_front_end.a` in `toolchain/esp32s3-libs/lib`.
- Its `srmodels.bin` is 3.34 MB and is built from the core's sdkconfig. The only wake word in it is `CONFIG_SR_WN_WN9_HIESP=y` ("Hi ESP"). "Alexa", "Jarvis", "Computer" and others are listed but not set.
- Any other wake word means rebuilding the Arduino libs with esp32-arduino-lib-builder.
- `esp32-hal-sr.c:351` uses `AFE_TYPE_SR, AFE_MODE_LOW_COST`.
- `sr_start()` takes a `sr_fill_cb` (`esp32-hal-sr.h:49`), so it can be fed from `halo_mic_read` without its own I2S.
- It needs a `model` partition. The core's `esp_sr_16` scheme puts it at `0xC10000`, 0x3E0000 bytes (`boards.txt:1351-1354`, `toolchain/esp32s3-libs/esp_sr/partitions.csv`). Our `app5M_fat24M_32MB` has no such partition, so we would need a custom CSV that takes about 4 MB from the FAT.
- It needs 16 kHz input.

**Opus on S3** (esp_audio_codec README, [esp-adf-libs](https://github.com/espressif/esp-adf-libs/blob/master/esp_audio_codec/README.md)):
- Encoder at 48 kHz stereo, 90 kbps, complexity 0: 24.9 % CPU, 29.4 KB heap. Decoder: 5.86 %, 26.6 KB.
- For 16 kHz mono, *est.* roughly 4–8 % to encode and about 2 % to decode.
- The README advises about 40 KB of stack for encoders and 20 KB for decoders.
- For comparison, MP3 decode at 44.1 kHz stereo is 8.17 %, AAC 6.75 %.
- Our core has no Opus at all. `toolchain/esp32s3-libs/include` has `chmorgan__esp-libhelix-mp3`, `esp_http_client`, `esp-tls` and `espressif__esp-sr`, but no `esp_audio_codec` and no `esp_websocket_client`.

## 3. Other ESP32 realtime clients

**ElatoAI** (`/private/tmp/claude-501/-Users-zeus-hub-PopkaStudio/35719a65-3b4c-4284-a1f3-ef9668732e3c/scratchpad/repos/ElatoAI`): the closest match to our plan (Arduino on S3, Cloudflare backend).
- Libraries (`firmware-arduino/platformio.ini`): `links2004/WebSockets@^2.4.1`, `arduino-libopus#a1.1.0`, `arduino-audio-tools#v1.0.1`.
- **Uplink is raw PCM16 at 16 kHz**: `MIC_SAMPLE_RATE 16000` (`Config.cpp:98`), sent with `webSocket.sendBIN` in `Audio.cpp:221-247`, in 64-byte copies (wasteful).
- **Downlink is Opus.** Frames are 120 ms (`server/cloudflare/src/opus.ts:5`), decoded to 48 kHz (`Config.cpp:97`, `max_buffer_size 16384`) into a 10 KB `BufferRTOS` (`Audio.h:24`).
- Their notes report an Opus allocation crash with PSRAM disabled (`docs/battery-test-results.md`).
- The Cloudflare server (`server/cloudflare`) uses one Durable Object per WebSocket.
  - STT: `WorkersAIFluxSTT` from `@cloudflare/voice`.
  - LLM: OpenAI.
  - TTS: `@cf/deepgram/aura-2-en` with `encoding: "linear16"`, then Opus encoded in wasm.
  - Messages: `auth`, `AUDIO.COMMITTED`, `RESPONSE.CREATED`, `RESPONSE.COMPLETE`, `SESSION.END`.
- This is a working template for our Worker; the LLM call just needs swapping for Claude.

**openai-realtime-embedded:**
- `main` is now only a pointer to Espressif's `esp-webrtc-solution/solutions/openai_demo`.
- The `esp32` branch (`src/media.cpp:7-19`) uses WebRTC (libpeer), 8 kHz, Opus `VOIP`, complexity 0, 30 kbps, and a 16 KB main stack.
- WebRTC/DTLS is heavy, needs IDF, and only fits OpenAI's Realtime endpoint. Not useful for a Claude pipeline: Claude has no audio input, so STT and TTS have to sit server-side.

## 4. Decisions

**Push-to-talk, not a wake word.**
- A wake word needs the mic, I2S and AFE running all the time. `halo_mic_begin` calls `halo_stay_awake(true)` (`halo_es_audio.cpp`, `halo_mic_begin`), which blocks real light sleep, and the AFE costs about 19 % of one core plus 60 KB internal RAM and 740 KB PSRAM.
- It would also need a 4 MB model partition and a 16 kHz bus, and the only model shipped is "Hi ESP".
- Push-to-talk is a hold on a Talk button, or a long BOOT press. It gives a clean end of turn (release = finalize), so there is no VAD wait.
- It also makes the exchange half-duplex, so no AEC is needed: mute the mic while speaking, and a tap barges in with `abort`.
- Raise-to-talk with the QMI8658 IMU can come later.

**PCM16 over WebSocket, not Opus, for v1.**
- 16 kHz PCM16 is 256 kbps (32 KB/s), trivial for Wi-Fi.
- Workers AI Flux takes `linear16` directly (`env.AI.run("@cf/deepgram/flux",{encoding:"linear16",sample_rate:"16000"},{websocket:true})`, from the CF changelog of 2025-10-02), so the Worker just passes bytes through with no wasm Opus.
- Downlink: Aura-2 `linear16` at 24000 is 384 kbps, also fine.
- Opus would save airtime and battery on weak links but costs a library port, 40–60 KB of stacks and decoder heap. Add it later as `format:"opus"` in the hello if measurements justify it; xiaozhi's v1 framing makes that a drop-in.

**Streaming TTS playback.**
- Use our own PCM ring in PSRAM (the `rn_pcm` pattern).
- Start playing at about 250 ms buffered; ring of 2 s at 22 050 Hz = 88 KB PSRAM.
- Resample 24 kHz → 22 050 with the existing `rn_out` linear stepper (`radio_net.h:423-446`).
- No decoder is needed for PCM. If MP3 is ever wanted, Helix is already in the core (`mp3dec.h`, about 17 % of core 0 at 128 kbps per the `radio_net.h` header).

**Latency budget (release → first sound, *est.*):**

| Stage | Time |
|---|---|
| Uplink tail plus finalize | 50–100 ms |
| Flux final transcript | 150–300 ms |
| Claude `claude-sonnet-5-5`, effort low, TTFT to first sentence | 600–1200 ms |
| Aura-2 first audio from the first sentence | 200–300 ms |
| Worker → watch plus 250 ms prebuffer | 300 ms |
| I2S DMA (6 × 256 frames ≈ 70 ms at 22 050) | 70 ms |
| **Total** | **≈ 1.4–2.3 s** |

The biggest lever is streaming Claude text into TTS sentence by sentence.

**Cost against the $50 budget:**
- Flux $0.0077/min, Aura-2 $0.030 per 1k chars (CF Workers AI pricing page), Sonnet 5.5 $2/$10 per MTok (`platform.claude.com/docs/en/models/sonnet-5-5/overview`).
- A turn with 10 s of speech, a 200-character reply and about 3k in / 150 out tokens comes to about $0.015.
- So $50 is about 3,000 turns. Workers AI also gives 10k free Neurons a day.

**Keys in `../durelo`** (names only, values not read out):
- `/Users/zeus/hub/durelo/.env` has `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID`, which covers Workers, Durable Objects and Workers AI STT/TTS.
- Its code references `ANTHROPIC_API_KEY` and `OPENAI_API_KEY`, but neither is in that `.env`; they are presumably Worker secrets.

## 5. Our code: what exists

**`lib/Halo/src/Halo.h:102-115`; implementation in `lib/Halo/src/ports/esp32_common/halo_es_audio.cpp`:**
- `bool halo_audio_begin(HaloAudioFill fill, int rate=22050)`: one `fill(int16_t*, n)` per bus, called by the `halo_audio` task on core 0.
  - Mono in, duplicated to stereo.
  - DMA is 6 × 256 frames, `auto_clear`.
  - The PA turns off after 150 ms of silence.
  - Volume 0..100 through `halo_audio_volume`.
- `int halo_mic_begin(int rate=16000)`:
  - Starts the ES7210 (30 dB gain) on the same full-duplex I2S.
  - Averages MIC1 and MIC2 into a 16384-sample PSRAM ring (`MIC_RING`), i.e. 0.74 s at 22 050.
  - **Returns the bus rate. If the speaker already started the bus, the mic runs at that rate.**
- `int halo_mic_read(int16_t*, n)`: non-blocking. Falling about 0.55 s behind drops the oldest samples.
- `halo_mic_db()`, `halo_mic_db2()`, `halo_mic_end()`.
- The RX channel is never deleted because MCLK comes from it, so **the bus rate is fixed for the whole boot.**

**`firmware/PopkaWatch/sound.h`:**
- `snd_fill` chains, in order: `snd_alert` → `snd_video` → `snd_voice` (recorder) → `snd_radio` → `snd_music`.
- `snd_begin(rate)` starts the bus once, at 22 050 (the music's rate), in its own task.

**`firmware/PopkaWatch/recorder.h`:**
- `RC_RATE 22050`.
- `rc_mic_sync()` (lines 159-180) shows the pattern: `halo_mic_begin` and `halo_mic_end` run in a short task (they do I2C), then `snd_begin(r)`; it respects `dv_mic_want` from `device.h`.
- It records into PSRAM, max 60 s; 80 Hz high-pass, 80 ms skip, 10 ms fades.

**`firmware/PopkaWatch/radio_net.h`:**
- Streaming pipeline:
  1. `rn_net` task (core 0, 8 KB stack in PSRAM via `xTaskCreatePinnedToCoreWithCaps`, line 602): HTTP/1.0 into a 128 KB compressed ring.
  2. `rn_dec` task: Helix MP3 → mono.
  3. `rn_out`: 2-tap low-pass plus 16.16 linear resample to 22 050.
  4. 16384-sample PCM ring (`RN_PCM`).
  5. `rn_fill` hands out ring samples.
- Shared state is free-running atomic counters.
- Wi-Fi is held through `hclk_hold`.
- TLS through `NetworkClientSecure`: about 47 KB internal, gated by `RN_TLS_MIN` at 100 KB free. Host lookup through `halo_http_lookup` (`HaloHttp.h:29`, `lwip_getaddrinfo`, because `hostByName` and `HTTPClient` are unsafe or crash in core 3.3.11).

**WebSocket availability in Arduino-ESP32 3.3.11:**
- There is no WS client in the core: no `esp_websocket_client` in `toolchain/esp32s3-libs/include`, only `esp_http_server` (a WS server).
- Options:
  - (a) links2004/WebSockets ≥ 2.6, as ElatoAI uses. An external dependency, and it does its own DNS through the core.
  - (b) **A hand-rolled RFC 6455 client over `NetworkClientSecure`**, about 200 lines: HTTP Upgrade with `Sec-WebSocket-Key`, masked client frames, opcodes 0x1/0x2/0x8/0x9/0xA. This matches `radio_net.h` style and avoids the core's problem paths. Recommended.

## 6. How to build Talk

Files: `talk_net.h` and `talkapp.h`, included after `radioapp.h` in `PopkaWatch.ino`. The page sits on `upager.h`, and the Studio `KINDS` are untouched.

1. **Sound.** Add `static int (*snd_talk)(int16_t*,int);` to `sound.h`, placed after `snd_alert` and before `snd_video`. Start the bus the same way the Recorder does: `halo_mic_begin(22050)` then `snd_begin(r)`. Keep 22 050 so Music, Radio and Recorder are unaffected.
2. **Uplink.**
   - Each frame, while the button is held: `halo_mic_read` → high-pass (copy `RC_HP`) → resample 22 050 → 16 000 (ratio 441/320, reuse the `rn_out` stepper) → a PSRAM send ring of about 64 KB (2 s).
   - The `tk_net` task (core 0, 8 KB PSRAM stack) sends 40 ms binary frames (640 samples, 1280 B).
   - On release: `{"type":"listen","state":"stop"}`.
   - While speaking, keep calling `halo_mic_read` and discard the samples (like `rc_drain`) so the ring stays fresh.
3. **Protocol.** Use xiaozhi's vocabulary with PCM:
   - Hello with `audio_params:{format:"pcm16",sample_rate:16000,channels:1,frame_duration:40}`. The server answers with `24000` downlink.
   - Then `listen start|stop`, `abort`, `stt`, `tts start|sentence_start|stop`, and `mcp` for watch-side actions such as volume, timer or showing text.
   - Pairing token as `Authorization: Bearer` from NVS (the pairing link).
4. **Downlink.** WS binary → PCM16 at 24 kHz → `rn_out`-style resample → 32768-sample PSRAM ring (1.5 s). `tk_fill` starts once 250 ms is queued and keeps feeding until `tts stop` arrives and the ring is empty. Show `stt` and `sentence_start` text on the page.
5. **Wi-Fi and TLS.**
   - Hold Wi-Fi like the Radio does, and pause the Radio during Talk (one owner of the TLS memory).
   - Require about 100 KB of free internal memory before `wss://`.
   - Close the socket 30 s after the last turn (DO hibernation keeps the session).
6. **Test without a mic.** `cmd talk "text"` sends the text directly. The wasm build stubs the mic, as `recorder.h` does under `__EMSCRIPTEN__`.

## Recommendations for us

1. **Push-to-talk, half-duplex, no AEC, no wake word.** Revisit wake word only with a custom lib-builder build, a 16 kHz bus and a `model` partition; the cost is about 19 % of a core, 800 KB PSRAM and no light sleep.
2. **PCM16 at 16 kHz up and PCM16 at 24 kHz down over one `wss://` socket**, with a hand-rolled WS client in `talk_net.h` on `NetworkClientSecure` and `halo_http_lookup`. Opus only if field tests show airtime or battery problems; it would be `format:"opus"` in the hello.
3. **Keep the bus at 22 050** and resample in both directions with the existing `rn_out` code. Do not change `snd_begin`. The rate can't change after the first start anyway.
4. **Worker:** copy ElatoAI's `server/cloudflare` shape (a Durable Object per socket, `@cloudflare/voice` Flux STT, Aura-2 `linear16`), but:
   - drop the Opus wasm;
   - call `claude-sonnet-5-5` (effort low) with streaming;
   - send sentence chunks to TTS as they arrive;
   - expose watch actions as MCP-style tools the agent calls, which the Worker relays as `type:"mcp"`.

   Use the Cloudflare token and account ID from `/Users/zeus/hub/durelo/.env`, set as `wrangler secret`, never in firmware.
5. **Adopt xiaozhi's JSON message set verbatim** (`docs/websocket.md`) so its server tooling and test clients work against ours.
6. **Budget:** about $0.015 per turn, so $50 is about 3,000 turns. Test against `wrangler dev` on the LAN first; that is plain `ws://` and spends no TLS memory.
7. **Measure on the device:** the `upcheck` serial output, the internal heap left after TLS (RadioLab measured about 47 KB for TLS), and the `tk_fill` underrun count. Target first sound within 2 s of release.