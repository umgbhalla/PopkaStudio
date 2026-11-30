# Cloudflare backend for the PopkaWatch voice agent: research report (2026-11-30)

Sources: Cloudflare docs fetched today, plus a `git clone --depth 1` of `cloudflare/agents` at commit `b7c81b8` (2026-11-30) in `/private/tmp/claude-501/-Users-zeus-hub-PopkaStudio/35719a65-3b4c-4284-a1f3-ef9668732e3c/scratchpad/repos/cf-agents`. I only read it, never ran it.

## 1. The existing keys in `../durelo`

- **What is there:** `/Users/zeus/hub/durelo/.env` holds `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID`. I read the names only, not the values.
- **The token is too narrow as it stands.** durelo's `AGENTS.md` calls it "Workers-scoped: it can manage scripts/KV/R2, it cannot purge the zone cache or edit DNS". Deploying a Worker with Durable Objects (DO) and an `AI` binding should work with it. Creating an AI Gateway, Secrets Store secrets or a D1 database probably needs these permissions added:
  - `AI Gateway Edit`
  - `Secrets Store Write`
  - `D1 Edit`
  - `Workers AI`
- **There is no Anthropic key in durelo.** It goes in as a Worker secret or as an AI Gateway stored key (BYOK, see §5).
- **Deploy tool:** durelo deploys with **Alchemy `2.0.0-beta.43`** on Effect 4 beta (`alchemy.run.ts`: `Alchemy.Stack("durelo", { providers: Cloudflare.providers(), state: Alchemy.localState() })`) and `CI=1 alchemy deploy --stage prod --env-file .env`. Choosing between that and wrangler is covered in §8.

## 2. Workers + Durable Objects, WebSocket Hibernation

Source: developers.cloudflare.com/durable-objects/best-practices/websockets/ and /durable-objects/platform/pricing/.

**How the API works**
- `this.ctx.acceptWebSocket(server)` lets the DO sleep while sockets stay open.
- Handlers are `webSocketMessage(ws, msg: ArrayBuffer|string)` and `webSocketClose(...)`.
- Per-socket state goes through `ws.serializeAttachment()`, at most **16,384 B**.
- The runtime answers pings itself without waking the DO.
- Hibernation-API sockets survive a code deploy. Standard `accept()` sockets do not.

**What stops hibernation (important for voice)**
- Alarms, `setTimeout`/`setInterval`, and in-flight requests.
- **Outgoing WebSockets don't hibernate.** An open outbound socket, such as the Flux STT socket to Workers AI, keeps the DO alive for up to 15 minutes.
- So: the DO hibernates between calls and is awake during a call. The Agents voice mixin explicitly calls `keepAlive()` per call (`packages/agents/src/voice/index.ts:316,773`).

**Billing (Paid plan)**

| Item | Rate | Note |
|---|---|---|
| Requests | 1M/month included, then $0.15/M | Incoming WebSocket messages billed 20:1; outgoing free; opening a connection is 1 request |
| Duration | 400k GB-s/month included, then $12.50/M GB-s | Billed at 128 MB per object |

- An awake call minute is 60 s × 0.125 GB = 7.5 GB-s, about **$0.0001/min**. That is negligible.
- Frame size matters for request count. 20 ms frames are 50 msg/s, so 150 billed requests per minute. **100 ms frames (3,200 B of 16 kHz PCM16)** cut that to 30. The DO guide says to batch for 50–100 ms.
- Each $5/month account minimum includes the allowances above.

## 3. Cloudflare Agents SDK (`agents`)

Source: /agents/api-reference/agents-api/.

**The `Agent` class**
- `Agent<Env, State>` runs on a SQLite-backed DO. One instance per name: `/agents/:agent/:instance`, with `routeAgentRequest(req, env)`.
- **State and storage:** `this.state` / `setState()` (synced to clients) and `this.sql`\`...\` for embedded SQLite.
- **WebSockets:** `onConnect`, `onMessage`, `onClose`, `connection.setState`, `getConnectionTags`. Hibernation is on by default (`static options = { hibernate: false }` turns it off).
  - Reject clients early with `onBeforeConnect` in the Worker, before `routeAgentRequest`, so a bad token never wakes the DO.
  - `shouldSendProtocolMessages()` returning `false` stops the identity/state/MCP JSON frames. **Turn it off for the ESP32 connection**, which doesn't need them.
- **Scheduling** (/agents/agent-class/schedule-tasks/):
  - `schedule(secondsOrDateOrCron, "method", payload)`, `scheduleEvery(sec, ...)`, `listSchedules`, `cancelSchedule`. Stored in SQLite, so they survive eviction.
  - An idle DO is evicted after about 70–140 s. `keepAliveWhile(fn)` holds it alive while `fn` runs.
- **MCP:**
  - Client side: `addMcpServer()`, `removeMcpServer()`, `getMcpServers()`, with an OAuth helper (/agents/model-context-protocol/guides/oauth-mcp-client/).
  - Server side: an MCP server handler plus "Build a Remote MCP server". **`McpAgent` is deprecated.**
- **Also available:** durable execution (`runFiber`, `stash`), `queue()`, `runWorkflow()`/`waitForApproval()` (human-in-the-loop, useful for "confirm on watch before tapping Buy"), sub-agents, and `wrapAISDK()` tracing.
- **Anthropic routing:** `packages/agents/src/models/core/gateway-providers.ts:23,166` recognises `api.anthropic.com` as provider `anthropic` for AI Gateway routing.

### Voice (beta): the most relevant piece

Sources: /agents/agent-class/communication-channels/voice/ and examples/voice-agent.

**Packaging and server API**
- Ships in `agents` ≥ 0.23.0 under `agents/voice` (`@cloudflare/voice` is deprecated and forwards to it).
- The doc says "Audio streams over WebSocket, **no SFU needed**". Client mic audio is binary frames, **16 kHz mono 16-bit PCM**.
- `withVoice(Agent, {audioFormat, sampleRate, historyLimit: 20, maxMessageCount: 1000})`:
  - Required: `transcriber`, `tts`, `onTurn(transcript, ctx)` returning a string, an `AsyncIterable<string>` or a `ReadableStream`.
  - `ctx.signal` aborts on barge-in.
  - Hooks: `beforeCallStart`, `onCallStart`, `onCallEnd`, `onInterrupt`, `afterTranscribe`, `beforeSynthesize`, `afterSynthesize`.
  - Helpers: `speak()`, `saveMessage()`, `getConversationHistory()`.
- Pipeline: STT → `onTurn` → sentence-chunked, concurrent TTS. Per-turn metrics are `llm_ms`, `tts_ms`, `first_audio_ms` and `total_ms`.

**Built-in providers (no API keys)**

| Class | Default model | Where in the clone |
|---|---|---|
| `WorkersAIFluxSTT` | `@cf/deepgram/flux` | `workers-ai.ts:241`, `ai.run("@cf/deepgram/flux", {encoding:"linear16", sample_rate:"16000", eot_threshold...}, {websocket:true})`; default `sampleRate` 16000 |
| `WorkersAINova3STT` | `@cf/deepgram/nova-3` | for `withVoiceInput` |
| `WorkersAITTS` | `@cf/deepgram/aura-1` | speaker `asteria` |

- **`WorkersAITTS` passes no `encoding`** (`workers-ai.ts:64-68`), so it returns **MP3**. The docs say the Workers runtime can't decode MP3 to PCM. For the ESP32 we need a small custom `TTSProvider` that asks for `encoding:"linear16", container:"none", sample_rate:16000`, plus `withVoice(..., {audioFormat:"pcm16", sampleRate:16000})`. The `audioFormat` values are `"mp3"|"pcm16"|"wav"|"opus"` (`types.ts:99`).

**Wire protocol** (`packages/agents/src/voice/types.ts:150-184`). This is plain JSON plus binary frames, so it is easy to speak from C++.
- Client → server:
  - `{"type":"hello","protocol_version":N}`
  - `{"type":"start_call","preferred_format":"pcm16"}`
  - binary PCM frames
  - `{"type":"end_call"}`
  - `{"type":"start_of_speech"}` / `{"type":"end_of_speech"}` (optional, Flux detects turns)
  - `{"type":"interrupt"}`
  - `{"type":"text_message","text":...}`
- Server → client:
  - `welcome`, `audio_config{format,sampleRate}`
  - `status{idle|listening|thinking|speaking}`
  - `transcript_interim`, `transcript{role,text}`, `transcript_start/_delta/_end`
  - `playback_interrupt`, `metrics`, `turn_metrics`, `error`
  - binary audio frames
- The watch can therefore implement just this protocol (about 200 lines, using the `esp_websocket_client` or `arduinoWebSockets` library) and reuse the whole server pipeline unchanged.

## 4. Workers AI speech: formats, transport, price

Source: /workers-ai/platform/pricing/ and the model pages. The rate is $0.011 per 1k neurons; the free tier is 10k neurons/day.

| Model | Mode | Input / output | $ | Neurons |
|---|---|---|---|---|
| `@cf/deepgram/flux` | **WebSocket only** | `encoding: linear16` **only**, `sample_rate` string; turn detection: `eot_threshold` 0.5–0.9 (0.7), `eager_eot_threshold` 0.3–0.9, `eot_timeout_ms` (5000), `keyterm`; events `StartOfTurn`/`Update`/`EagerEndOfTurn`/`TurnResumed`/`EndOfTurn` | $0.0077/min | 700/min |
| `@cf/deepgram/nova-3` | HTTP + WS | encodings `linear16, flac, mulaw, amr-nb, amr-wb, opus, speex, g729`; WS-only `interim_results`, `vad_events`, `utterance_end_ms`; `endpointing`, `keyterm`, `smart_format` | $0.0052/min HTTP, $0.0092/min WS | 472.73 / 836.36 |
| `@cf/openai/whisper-large-v3-turbo` | batch only | `audio`, `vad_filter`, `initial_prompt`, `language`; returns text, segments, VTT | $0.0005/min | 46.63 |
| `@cf/pipecat-ai/smart-turn-v2` | batch + RT | native-audio end-of-turn: `is_complete`, `probability` | $0.00034/min | 0.51 |
| `@cf/deepgram/aura-1` | batch + RT | `text`, 12 speakers, `encoding` linear16/flac/mulaw/alaw/mp3/opus/aac, `container` none/wav/ogg, `sample_rate`; binding returns a `ReadableStream` | $0.015 / 1k chars | 1,363.64 |
| `@cf/deepgram/aura-2-en` | batch + RT | same parameters, 40 speakers (default `luna`) | $0.030 / 1k chars | 2,727.27 |
| `@cf/myshell-ai/melotts` | batch | MP3 only | $0.0002/min | **deprecated 2026-11-20, avoid** |

**Model choices**
- **Pick Flux** for always-listening/hands-free use: native turn detection, and the SDK's default path.
- **Whisper-turbo (batch)** is a 15× cheaper option for push-to-talk: send the clip when the button is released.
- **aura-1** at half the price of aura-2 is fine on a watch speaker.
- Cloudflare's docs don't give latency figures. The SDK reports `first_audio_ms`, so measure it.

**Workers AI budget:** the free 10k neurons/day is about 14 Flux minutes. Speech cost is about 1.5¢ per active minute (Flux $0.0077 + about 500 chars of aura-1 at $0.0075), so $50 covers roughly 3,000 conversation minutes of speech. Claude tokens will dominate the cost.

## 5. AI Gateway in front of Anthropic

Sources: /ai-gateway/usage/providers/anthropic/, /configuration/bring-your-own-keys/, /features/spend-limits/, /features/caching/, /features/rate-limiting/.

- **Base URL and auth:** `https://gateway.ai.cloudflare.com/v1/{account}/{gateway}/anthropic`, then `/v1/messages`. The provider key goes in `x-api-key`. Gateway auth is `cf-aig-authorization: Bearer <AIG token>`.
- **BYOK:** AI Gateway → Provider Keys stores the key in Secrets Store under the name `{gateway_id}_anthropic_{alias}`.
  - Then **omit `x-api-key`**. With the JS SDK, set `"x-api-key": null` and `Authorization: null` in headers and use a placeholder `apiKey`.
  - Choose an alias with `cf-aig-byok-alias`.
  - Error `2044` means a key is required but none is stored.
  - Result: the Worker never holds the Anthropic key.
- **Spend limits (the $50 cap):**
  - Dollar budgets per rule over a rolling or fixed window, up to 20 rules per gateway, dimensions `provider`/`model`/metadata (e.g. `device_id`).
  - Over budget returns **429**, or falls back to another model via a dynamic route.
  - "Eventually consistent", so bursts can briefly overshoot. Set something like $45.
  - This works for BYOK only when the model's price is known to the gateway. Check that `claude-sonnet-5-5` shows a cost in Analytics before relying on it.
- **Rate limit:** e.g. 60 req/60 s, sliding window, returns 429.
- **Caching:** exact-match only (SHA-256 of provider, path, model, auth and body), text responses, `cf-aig-cache-ttl` 60 s to 1 month. **Useless for a conversation.** Use Anthropic prompt caching on the system prompt and tool definitions instead.
- **Logging:** request/response logs plus Analytics cost per metadata key.

## 6. Secrets

- **Per-Worker secrets:** `wrangler secret put ANTHROPIC_API_KEY`, or `.dev.vars` locally. Read them as `env.ANTHROPIC_API_KEY`.
- **Account-level Secrets Store** (/secrets-store/integrations/workers/):
  - Create a secret: `wrangler secrets-store secret create <STORE_ID> --name ANTHROPIC_KEY --scopes workers --remote`.
  - Bind it with `"secrets_store_secrets":[{"binding":"ANTHROPIC","store_id":"…","secret_name":"ANTHROPIC_KEY"}]`.
  - Read it with `await env.ANTHROPIC.get()` (asynchronous).
  - Production values are not readable locally.
- **Recommendation:** BYOK in AI Gateway (backed by Secrets Store), plus a Worker secret `AIG_TOKEN` and `PAIR_SECRET`, an HMAC key for device tokens.

## 7. Pairing the watch by link (device-code flow, RFC 8628 shape)

```
watch: POST /pair/start {hw_id}         -> {device_code(32B random, secret), user_code "K7QM-2XPA",
                                            verify_url "https://<w>/p/K7QM2XPA", interval:5, expires_in:600}
watch: shows user_code + QR(verify_url) on the 466px face; polls POST /pair/poll {device_code} every 5 s
phone: opens /p/K7QM2XPA  -> page protected by Cloudflare Access (one-time PIN to the owner's email,
                             or GitHub IdP; app policy = your email) + Turnstile widget on the Confirm button
       POST /p/K7QM2XPA/confirm (Cf-Access-Jwt-Assertion verified, Turnstile token verified via
                             https://challenges.cloudflare.com/turnstile/v0/siteverify)
       -> KV pair:<code> = {approved:true, user:sub}
watch: poll -> {token} once; server stores sha256(token) -> {device_id,user,created} in D1 (or DO SQLite)
watch: stores token in NVS; connects wss://<w>/agents/watch-agent/<device_id> with
       Authorization: Bearer <token> (ESP32 clients can set headers; browsers can't, so also accept ?token=)
```

- **Store choice:** use KV for the 10-minute pairing codes (`expirationTtl: 600`). Use D1 or a per-user DO for device tokens, because revocation must be strongly consistent and KV is eventually consistent (about 60 s).
- **Why this way:** Access handles the human identity, so we write no password code. Turnstile guards against code-guessing on the confirm endpoint. Codes are 8 characters from a 32-letter alphabet (about 10¹² combinations), single-use, with a 10-minute TTL. Rate-limit `/pair/poll` with the Workers Rate Limiting binding.

## 8. Deploy tooling: plain wrangler or Alchemy

- **wrangler (`wrangler.jsonc`)** is what every Agents/voice doc and the `cloudflare/agents-starter` template assume:
  - `compatibility_flags: ["nodejs_compat"]`
  - `ai: {binding:"AI"}`
  - DO binding plus `migrations: [{tag:"v1", new_sqlite_classes:["WatchAgent"]}]`
  - `secrets_store_secrets`
  - One command: `CLOUDFLARE_API_TOKEN=… npx wrangler deploy`.
- **Alchemy v2 (beta.43, Effect-based)** is already in use and working in durelo, with emulated Workers and DOs in `alchemy dev` and per-PR previews. But it is still beta, its v2 API is Effect generators, and the voice mixin is also beta. That stacks two betas on one moving piece.

## 9. Audio format from the ESP32

**Send 16 kHz mono PCM16 little-endian. Don't send Opus.**

- **Flux accepts only `linear16`**, and the voice SDK's client contract is "16 kHz mono 16-bit PCM" (`WorkersAIFluxSTT` defaults to `sampleRate` 16000).
- **Opus would need a decoder inside the Worker.** There is no native one, so it would mean WASM plus CPU time. Opus also costs real CPU on the S3, and the UI loop runs at 60 fps.
- **Bandwidth:** 256 kbit/s, 32 KB/s. That is fine on Wi-Fi. Frames of 100 ms (3,200 B) keep DO request counts low (§2).
- **It matches the hardware:**
  - Halo runs the ES8311 speaker and the ES7210 mics full-duplex on **one I2S bus at one sample rate**. Sources: `lib/Halo/src/ports/esp32_common/halo_es_audio.cpp:1-11,98-161`, and `firmware/PopkaWatch/recorder.h:8`, where the mic records "at the speaker's rate".
  - So run the bus at 16 kHz during a call and request TTS as `linear16` at `sample_rate:16000` with `container:"none"`. Mic and playback then share one clock with no resampling on either side.
  - Average or pick one mic on the watch, as the recorder already does.
- **Only if Wi-Fi uplink is the bottleneck:** use Nova-3 over WebSocket with `encoding:"opus"`, which it does accept, and lose Flux's turn detection.
- **Echo:** the speaker sits next to the mics and there is no acoustic echo cancellation (AEC). Start half-duplex: don't send mic frames while `status=="speaking"`. Allow barge-in only on a tap, which sends `{"type":"interrupt"}`.

## 10. Code skeleton (Worker)

```ts
// src/server.ts
import { Agent, routeAgentRequest, type Connection } from "agents";
import { withVoice, WorkersAIFluxSTT, type VoiceTurnContext } from "agents/voice";
import Anthropic from "@anthropic-ai/sdk";

// PCM TTS: WorkersAITTS asks for MP3 (workers-ai.ts:64), the watch wants raw 16 kHz PCM
class AuraPcm16 {
  constructor(private ai: Ai, private speaker = "asteria") {}
  async synthesize(text: string, signal?: AbortSignal) {
    const r = (await this.ai.run("@cf/deepgram/aura-1",
      { text, speaker: this.speaker, encoding: "linear16", container: "none", sample_rate: 16000 },
      { returnRawResponse: true, signal })) as Response;
    return r.ok ? await r.arrayBuffer() : null;
  }
}

const VoiceAgent = withVoice(Agent, { audioFormat: "pcm16", sampleRate: 16000, historyLimit: 20 });

export class WatchAgent extends VoiceAgent<Env> {
  transcriber = new WorkersAIFluxSTT(this.env.AI, { eotThreshold: 0.75, keyterms: ["Popka"] });
  tts = new AuraPcm16(this.env.AI);
  shouldSendProtocolMessages() { return false; }          // the ESP32 needs only voice frames

  async onTurn(transcript: string, ctx: VoiceTurnContext) {
    const claude = new Anthropic({
      apiKey: "byok",                                          // placeholder; key lives in AI Gateway
      baseURL: `https://gateway.ai.cloudflare.com/v1/${this.env.CF_ACCOUNT}/${this.env.AIG}/anthropic`,
      defaultHeaders: { "x-api-key": null, Authorization: null,
        "cf-aig-authorization": `Bearer ${this.env.AIG_TOKEN}`,
        "cf-aig-metadata": JSON.stringify({ device_id: this.name }) },
    });
    const stream = claude.messages.stream({
      model: "claude-sonnet-5-5", max_tokens: 400,         // effort "low": set per Anthropic docs
      system: [{ type: "text", text: SYSTEM, cache_control: { type: "ephemeral" } }],
      tools: PHONE_TOOLS,                                  // tool loop → iPhone bridge / MCP
      messages: [...ctx.messages.map(m => ({ role: m.role, content: m.text })),
                 { role: "user", content: transcript }],
    }, { signal: ctx.signal });
    return (async function* () {
      for await (const e of stream)
        if (e.type === "content_block_delta" && e.delta.type === "text_delta") yield e.delta.text;
    })();
  }
}

export default {
  async fetch(req: Request, env: Env) {
    const u = new URL(req.url);
    if (u.pathname.startsWith("/pair") || u.pathname.startsWith("/p/")) return pair(req, env); // §7
    return (await routeAgentRequest(req, env, {
      onBeforeConnect: async (r) => (await deviceFromToken(r, env)) ? undefined
                                     : new Response("unauthorized", { status: 401 }),
    })) ?? new Response("not found", { status: 404 });
  },
} satisfies ExportedHandler<Env>;
```

- In the AI Gateway request headers, `cf-aig-metadata` is what lets spend limits split by `device_id`.
- In the Worker entry, `onBeforeConnect` rejects a bad token before the DO wakes.
- Wrangler config needs: `"ai":{"binding":"AI"}`, the `WatchAgent` DO plus sqlite migration, a KV `PAIR`, a D1 `DEVICES`, and the secrets `AIG_TOKEN` and `PAIR_SECRET`.

**ESP32 side, per call:**
1. `ws.connect(".../agents/watch-agent/<id>", "Authorization: Bearer …")`
2. Send `hello`, then `start_call{preferred_format:"pcm16"}`.
3. Every 100 ms, `sendBIN(3200 B)` while not speaking.
4. On a binary frame, push it into the I2S TX ring (the Halo fill).
5. On `status`, drive the watch UI (listening ring, thinking, speaking).
6. On `playback_interrupt`, flush the ring.

## 11. Cloudflare Realtime / RealtimeKit

- RealtimeKit is a meeting product (prebuilt UI and SDKs). The SFU's WebSocket adapter (/realtime/sfu/media-transport-adapters/websocket-adapter/) carries **48 kHz stereo PCM16** in protobuf `Packet{sequenceNumber,timestamp,payload}` frames of at most 32 KB, and ingest does not reconnect automatically.
- That is 6× the bytes of 16 kHz mono and needs WebRTC on the other side. It helps only if a browser or phone also has to hear or see the watch's stream live ("Embedded devices: ESP32 → browsers" is a listed pattern).
- **Not needed for the watch.** The voice docs say "no SFU needed".

## Recommendations for us

1. **Backend:** one Worker with one Agents-SDK DO per watch (`WatchAgent`, instance name = `device_id`), using `withVoice` from `agents/voice` (agents ≥ 0.23) with `WorkersAIFluxSTT` and a custom PCM16 aura-1 TTS (`encoding:"linear16", container:"none", sample_rate:16000`), with `audioFormat:"pcm16"`. The DO hibernates between calls; that costs nothing.
2. **Firmware:** implement the voice JSON protocol (`types.ts:150-184`) on the watch:
   - send 16 kHz mono PCM16 little-endian in 100 ms frames, with the I2S bus at 16 kHz for both directions;
   - run half-duplex, with barge-in by tap only, because there is no AEC;
   - no Opus.
3. **LLM path:** call Anthropic `claude-sonnet-5-5` **through AI Gateway with the key stored as BYOK**, so no key sits in the Worker.
   - Spend-limit rule of **$45/day** on the gateway, plus a per-`device_id` metadata split.
   - Rate limit of 60 req/min.
   - Anthropic prompt caching on system prompt and tools; gateway caching stays off.
   - Keep the agent loop in `onTurn` first. Try Managed Agents only after the latency numbers (`first_audio_ms`) are in.
4. **Push-to-talk fallback:** whisper-large-v3-turbo batch ($0.0005/min) on button release, for a cheap first prototype before Flux.
5. **Pairing:**
   - Device-code flow, with the code and QR shown on the watch.
   - `/p/:code` behind Cloudflare Access (one-time PIN to the owner's email), plus Turnstile on Confirm.
   - Pairing codes in KV with a 600 s TTL; `sha256(token)` in D1.
   - Check the token in `onBeforeConnect` so a bad token never wakes the DO.
6. **Deploy:** use **wrangler** for this Worker, since the voice beta's docs and template assume it.
   - Use the `CLOUDFLARE_ACCOUNT_ID` and API token from `/Users/zeus/hub/durelo/.env`, but first add `Workers AI`, `AI Gateway Edit`, `D1 Edit` and `Secrets Store Write` permissions to that token (or mint a new one). It is Workers/KV/R2-scoped today.
   - Move it into durelo's Alchemy stack later if one deploy tool is wanted.
7. **Today's $50 is ample.** Speech is about 1.5¢ per active minute (about 3,000 minutes per $50), and the DO is about $0.0001/min. Claude tokens are the real spend, so check that the gateway Analytics show a cost for `claude-sonnet-5-5`; spend limits only work for models whose price is known.
8. **Skip** RealtimeKit and the SFU WebSocket adapter (48 kHz stereo, built for WebRTC), melotts (deprecated 2026-11-20), aura-2 (twice aura-1's price, no gain on a watch speaker), and AI Gateway response caching (exact-match only).