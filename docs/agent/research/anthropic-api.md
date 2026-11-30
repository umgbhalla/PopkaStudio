# Anthropic Claude API for the watch voice agent: research report (2026-11-30)

Sources: the live docs through the `plugin:claude-platform` docs MCP (platform.claude.com/docs/en/…) and the bundled `claude-api` skill reference. I made no API calls and spent nothing.

## 0. Keys in ../durelo

I looked through `/Users/zeus/hub/durelo`, skipping `node_modules` and `.git`, and printed only variable names, never values. **It has no Anthropic key.** There is no `sk-ant-` string and no `ANTHROPIC_*` variable anywhere in it. The only credentials are `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID` in `/Users/zeus/hub/durelo/.env`, used by the alchemy deploy (`alchemy.run.ts`). Those cover deploying the Worker; an Anthropic key still has to come from somewhere else (Console → platform.claude.com/settings/keys) and be stored as a Worker secret.

## 1. Messages API with `claude-sonnet-5-5`

- **Model** (docs `/models/sonnet-5-5/overview`): `claude-sonnet-5-5`, released 2026-09-28, 1M context, 128K max output. Input is text and images, output is text. **There is no audio in or out.** Knowledge cutoff is Jun 2026, and it is the "Fast" latency class.
- **Endpoint:** `POST https://api.anthropic.com/v1/messages`.
- **Headers:**
  - `anthropic-version: 2026-10-21`, which every current doc example uses.
  - `content-type: application/json`.
  - The key goes in `x-api-key: <key>` or `Authorization: Bearer <key>`. Docs `/get-api-key` say direct HTTP sends Bearer; SDK releases that send `2026-10-21` use Bearer.
- **Breaking changes on API version `2026-10-21`** (skill `shared/api-version-migration.md`): any `temperature`, `top_p` or `top_k` returns a **400 on every model**, even at the default value. Leave them out.
- **Sonnet 5.5 specifics** (docs `/models/sonnet-5-5/migration-guide`, skill `model-migration.md`):
  - `thinking: {type:"disabled"}` returns a 400. To turn thinking off, send `thinking: {"type":"between_tools"}`. It is accepted only at effort `high` or below, takes no other fields, and does not allow per-message effort changes.
  - Leaving `thinking` out runs adaptive thinking. Thinking display defaults to `"omitted"`, so blocks arrive with empty text.
  - **Forced `tool_choice` `{type:"any"}` or `{type:"tool"}` returns a 400.** Use `auto`, put `strict: true` on the tool, and steer from the prompt.
  - Assistant prefill returns a 400.
  - The safety classifier can return HTTP 200 with `stop_reason:"refusal"`. `stop_details.category` is one of `cyber`, `bio`, `frontier_llm`, `reasoning_extraction`, `general_harms`. Recommended setup: beta `server-side-fallback-2026-07-01` plus `"fallbacks":"default"`.
  - Thinking blocks must be passed back unchanged, and the history must be append-only. Preserved thinking checks prefixes, and accounts created on or after 2026-08-31 are enforced.

## 2. Effort parameter

Docs `/build-with-claude/effort`:
- The field is **`output_config.effort`**, nested inside `output_config`, not at the top level. It is GA and needs no beta header.
- Values are `"low" | "medium" | "high" | "xhigh" | "max"`. **Sonnet 5.5 defaults to `high`**; Opus 5.5 and Haiku 5.5 default to `medium`.
- Effort applies to all output tokens: text, tool-call arguments and thinking. `low` is "Most efficient. Significant token savings with some capability reduction". The skill recommends `low` for chat on Sonnet 5.5 and `medium` for multistep tool use.
- In Managed Agents, effort goes on the agent's `model` object (`model: {id, effort}`) or in a session's model override.
- Changing effort mid-conversation at the top level invalidates the cache. The per-message alternative is beta `mid-conversation-output-config-2026-07-01`, a `role:"system"` message with `output_config` and empty `content`.

## 3. Streaming (SSE)

`"stream": true` on `/v1/messages` (docs `/build-with-claude/streaming`). Events arrive in this order:
`message_start` → `content_block_start` (type `thinking` | `text` | `tool_use`) → `content_block_delta` (`text_delta` | `thinking_delta` | `input_json_delta`) → `content_block_stop` → `message_delta` (`stop_reason`, `usage.output_tokens`) → `message_stop`. There are also `ping` and `error` events.

For TTS, feed only `text_delta` to the speech synthesizer and cut it at sentence boundaries. With thinking on, a `thinking` block (empty text by default) comes before the text, which delays the first audible word. `between_tools` or effort `low` reduces that delay. For client tools, set `eager_input_streaming: true` on each tool so arguments stream as they are generated, and validate the parsed JSON yourself.

## 4. Tools

**Client tools:** `{name, description, input_schema, strict?: true}`. The loop runs while `stop_reason == "tool_use"`. Return every `tool_result` in one `user` message; mark a failure with `is_error: true`.

**Server tools** (docs `/agents-and-tools/tool-use/tool-reference`, `/web-search-tool`, `/code-execution-tool`; no beta header):

| Tool | Current `type` | Notes / price |
|---|---|---|
| Web search | `web_search_20260318` (latest: response-inclusion control); `web_search_20260209` (dynamic filtering); `web_search_20250305` (basic) | **$10 per 1,000 searches** plus tokens. Errors come back as an HTTP 200 result block, not an exception. |
| Web fetch | `web_fetch_20260318` / `_20260209` | No surcharge, tokens only. Fetches only URLs already in the conversation. |
| Code execution | `code_execution_20260521` (same runtime as `_20260120`; adds a 90 s per-cell notice), `_20260120` (REPL + programmatic tool calling), `_20250825` | **Free when web_search/fetch ≥ `_20260209` is in the request.** Otherwise 1,550 free container-hours per org per month, then $0.05/hour, with a 5-minute minimum. Result block: `bash_code_execution_tool_result`. |
| **Computer use** | **`computer_toolset_20260801`** (GA, no beta header, no `name` or display size) | **On the Claude API, Sonnet 5.5 accepts only this version**; `computer_20251124` returns a 400 (Bedrock still accepts it). It is a *client toolset*: one entry gives 17 member tools (`screenshot`, `left_click`, `type`, `zoom`…), each arriving as a `tool_use` with `"toolset_name":"computer"`, often several per turn ("batch actions"). **You execute every call.** The definition adds about 4,520 input tokens. Screenshots are billed as image input. **Not available in Managed Agents.** Avoid pruning old screenshots on Sonnet 5.5, because that invalidates later thinking blocks. |
| Browser use | `browser_toolset_20260801` | Client toolset for tasks that stay inside webpages (relevant to variant d). |
| Bash / text editor | `bash_20250124`, `text_editor_20250728` (name `str_replace_based_edit_tool`) | Client side, no schema. |

Why computer use matters for iPhone control: the toolset only defines the vocabulary. The executor is ours. A Worker can map `left_click{x,y}`, `type{text}` and `screenshot` onto any of the four variants: an XCTest/accessibility app (a), BLE HID AssistiveTouch from the watch (b), a USB-HID KVM (c), or browser automation (d). The screenshot has to come back as an image `tool_result`. For (b) that means a camera or a screen-capture path, because BLE HID gives no pixels back.

## 5. Prompt caching

- Put `cache_control: {"type":"ephemeral"}` on a block (or `"ttl":"1h"`), or once at the top level to auto-place it.
- At most 4 breakpoints. Render order is tools → system → messages.
- **Sonnet 5.5's minimum cacheable prefix is 512 tokens.** A shorter prefix does not cache and gives no error.
- Sonnet 5.5 prices: 5-minute write **$2.50/MTok**, 1-hour write **$4/MTok**, read **$0.10/MTok** (0.05×, cheaper than the usual 0.1×).
- Check `usage.cache_read_input_tokens` and `usage.cache_creation_input_tokens` in responses.
- A Worker should keep the system prompt and tool list byte-stable: no timestamps in `system`, and the clock goes in the user turn.

## 6. Token counting

`POST /v1/messages/count_tokens` takes the same body as `/v1/messages` and returns `{input_tokens}`. It returns `invalid_request_error` for server tools, the MCP connector, and `url` or `file` image/document sources; send base64 for those instead. It is free but rate-limited.

## 7. Pricing and the cost of a voice turn

Docs `/about-claude/pricing`:
- **Sonnet 5.5:** $2 in / $10 out per MTok. Cache write $2.50 (5 min) / $4 (1 h). Cache read $0.10. Batch is 50% off. Pinning `inference_geo:"us"` costs 1.1×.

Typical voice turn, Sonnet 5.5 at effort `low`, text only (my estimate, not a measured figure). Assumes a 2.5k-token cached system prompt and tools, about 0.5k of history, a 60-token utterance, and about 120 reply tokens plus about 100 thinking tokens:

| Item | Cost |
|---|---|
| 3,000 cached read × $0.10/M | $0.0003 |
| about 200 new input × $2/M | $0.0004 |
| about 260 cache write × $2.50/M | $0.00065 |
| about 220 output × $10/M | $0.0022 |
| **Total** | **≈ $0.0035 per turn** |

- A cold first turn (writing 3k to cache) is about $0.01. A turn with one client-tool round trip is 2 requests, about $0.007.
- A phone-control step with `computer_toolset_20260801`: about 4.5k toolset tokens cached ($0.00045), about 1.5k for a new screenshot ($0.003), about 150 output tokens ($0.0015). That is roughly **$0.005 per step**, and history grows each step, so a **15-step task costs about $0.10–0.25**.
- **What $50 buys:** about 10,000 simple voice turns, or about 200–400 phone-control tasks.

## 8. Rate limits

Docs `/api/rate-limits`. Tiers are Start / Build / Scale / Custom, with monthly spend caps of $500 / $1,000 / $200,000.

| Sonnet 5.5 | RPM | ITPM | OTPM |
|---|---|---|---|
| Start | 4,000 | 2,000,000 | 400,000 |
| Build | 10,000 | 5,000,000 | 1,000,000 |
| Scale | 13,000 | 10,000,000 | 2,000,000 |

- Cache reads do not count toward ITPM on most models.
- A 429 comes with a `retry-after` header.
- Reaching your own spend limit returns HTTP 400 `invalid_request_error`.
- Managed Agents endpoints (skill `shared/managed-agents-api-reference.md` §Rate Limits) have separate limits: create operations 300 RPM, other operations 600 RPM, Environments 60 RPM with 5 concurrent. Inference inside a session still draws on the normal ITPM/OTPM limits.

## 9. Managed Agents (beta `managed-agents-2026-04-01`)

Docs `/managed-agents/overview`, `/events-and-streaming`, `/event-deltas`; skill `curl/managed-agents.md`.

**What it is:** Anthropic runs the agent loop and gives each session its own sandbox container (bash, file read/write/edit, glob, grep, web search and fetch, MCP, skills, custom tools). Agents are versioned objects. **Sessions keep their transcript until you delete them, and they are not ZDR-eligible.** Supported platforms are the Claude API, Claude Platform on AWS, and Claude on Google Cloud (Anthropic managed). Sonnet 5.5 is supported.

**Objects and endpoints:**
- `POST /v1/environments` with `{name, config:{type:"cloud"|"self_hosted", networking:{type:"limited", allowed_hosts:[…]}}}`.
- `POST /v1/agents` with `{name, model, system, tools:[{type:"agent_toolset_20260401", configs:[…]}, {type:"custom", name, description, input_schema}, {type:"mcp_toolset", mcp_server_name}], mcp_servers}`. Create it **once** and store the id and version. Update it with `POST /v1/agents/{id}`, which creates a new version.
- `POST /v1/sessions` with `{agent:"agent_…" | {type:"agent", id, version}, environment_id, vault_ids?, budget?:{type:"limit", max_list_cost:{amount:"500", currency:"USD"}}}`. A budget pauses the session with `budget_reached` when it is hit.
- **Send a user turn:** `POST /v1/sessions/{id}/events` with `{"events":[{"type":"user.message","content":[{"type":"text","text":"…"}]}]}`. Messages queue while the session is running.
- **Stream:** `GET /v1/sessions/{id}/events/stream`, with `accept: text/event-stream`. Open the stream **before** sending, because it delivers only later events. Received events include:
  - `session.status_running` and `session.status_idle` (with `stop_reason.type`: `end_turn`, `requires_action` or `budget_reached`)
  - `agent.message` (buffered, emitted after each model call completes)
  - `agent.tool_use`, `agent.mcp_tool_use`
  - `agent.custom_tool_use`, which our side answers with `user.custom_tool_result {custom_tool_use_id, content}`
  - `session.error`
- **Live text deltas for TTS:** add `?event_deltas[]=agent.message` to the stream URL. You then get `event_start` and `event_delta` events with `delta.type:"content_delta"`, which is a different format from Messages SSE.
- **Other operations:** interrupt with `user.interrupt`; confirm or deny a paused tool with `user.tool_confirmation {tool_use_id, result:"allow"|"deny"}`. There is no replay after a drop: to reconnect, open the stream, page through `GET /events`, and dedupe by id.
- **Pricing:** tokens at standard rates plus **$0.08 per session-hour**, metered only while the status is `running`. Idle time is free. Web search is $10 per 1,000.
- **Credentials:** vaults (`mcp_oauth`, `static_bearer`, `environment_variable`, substituted at egress).
- **SDK:** `client.beta.agents|environments|sessions.*` sets the beta header automatically.

**Fit for the watch:** latency is the weak point. `agent.message` is buffered per model call, and there is a container plus orchestration hop, while computer use is not offered at all. For short spoken turns plus phone actions, a Worker running its own Messages loop is the better fit. Managed Agents suits long background jobs ("research X and tell me later").

## 10. Native audio or voice

**None.** Every current model takes text and images and outputs text. The docs search finds "voice mode" only as a claude.ai consumer feature (CMEK and inference-hooks pages), not as an API capability. Speech-to-text and text-to-speech have to run outside Anthropic, for example on Cloudflare Workers AI or another provider.

## 11. MCP connector (Messages API)

Beta `mcp-client-2025-11-20`; `mcp-client-2026-09-15` is a superset that freezes a server's tool list. The deprecated version is `mcp-client-2025-04-04`.
- Body: `"mcp_servers":[{"type":"url","url":"https://…","name":"phone","authorization_token":"…"}]` **plus** `"tools":[{"type":"mcp_toolset","mcp_server_name":"phone"}]`. Sending only one of the two is a validation error.
- The URL must be `https://` and reachable from Anthropic. Not ZDR-eligible. Cannot be token-counted.
- An on-iPhone app or relay that exposes an MCP server is a clean way to add phone tools.

## 12. Files API

Out of beta, no header needed.
- `POST /v1/files` (multipart `file`), `GET /v1/files`, `GET /v1/files/{id}`, `GET /v1/files/{id}/content`, `DELETE /v1/files/{id}`.
- 500 MB per file, 1 TB per org, scoped to a workspace.
- Reference a file as `{"type":"image"|"document","source":{"type":"file","file_id":"…"}}`.
- Useful for reusing reference images. Screenshots are better sent inline as base64.

## 13. Key prefixes

From docs `/get-api-key`, `/manage-claude/authentication` and `/manage-claude/admin-api-keys`:

| Prefix | What the docs say it is |
|---|---|
| `sk-ant-api03-…` | Standard Console API key (example in the docs) |
| `sk-ant-api…` | Generic API key form |
| `sk-ant-api01-…` | Claude Enterprise scoped key, for Admin and Compliance APIs |
| `sk-ant-admin01-…` | Admin API key; regular Messages calls reject it |
| `sk-ant-oat01-…` | OAuth access token; also the Managed Agents self-hosted `ANTHROPIC_ENVIRONMENT_KEY` |
| **`sk-ant-usr-`** | **Not documented anywhere I could find.** |

On `sk-ant-usr-`: current key types are Personal keys (acting as a user), Service-account keys, and legacy Workspace keys. "usr" may be a personal key, but that is unverified. To check one, call `GET /v1/models` with it and see whether it is accepted. The docs search tool refused the query itself (`api_key_in_query`). OAuth tokens need `Authorization: Bearer` plus `anthropic-beta: oauth-2025-04-20`.

## 14. Request shapes for a Cloudflare Worker

**Raw `fetch`, streaming, Sonnet 5.5, low effort, cached prefix, one phone tool:**
```js
const body = {
  model: "claude-sonnet-5-5",
  max_tokens: 1024,
  stream: true,
  output_config: { effort: "low" },
  // thinking omitted = adaptive; or {type:"between_tools"} for no pre-answer thinking
  fallbacks: "default",
  system: [{ type: "text", text: SYSTEM_PROMPT, cache_control: { type: "ephemeral" } }],
  tools: [
    { name: "phone_action", description: "Act on the paired iPhone", strict: true,
      eager_input_streaming: true,
      input_schema: { type: "object", additionalProperties: false,
        properties: { action: { type: "string", enum: ["open_app","tap","type","home"] },
                      target: { type: "string" } }, required: ["action","target"] } },
    // { type: "computer_toolset_20260801" },     // client toolset: we execute members
    // { type: "web_search_20260209", name: "web_search", max_uses: 2 },
  ],
  messages, // append-only history incl. prior assistant content blocks unchanged
};
const r = await fetch("https://api.anthropic.com/v1/messages", {
  method: "POST",
  headers: { "content-type": "application/json", "x-api-key": env.ANTHROPIC_API_KEY,
             "anthropic-version": "2026-10-21",
             "anthropic-beta": "server-side-fallback-2026-07-01" },
  body: JSON.stringify(body),
});
// parse SSE: split on "\n\n", read "data: {...}"; speak delta.text when
// type==="content_block_delta" && delta.type==="text_delta"; collect input_json_delta for tool_use.
```

**`@anthropic-ai/sdk` (fetch-based, runs on Workers):**
```ts
import Anthropic from "@anthropic-ai/sdk";
const client = new Anthropic({ apiKey: env.ANTHROPIC_API_KEY });
const stream = client.messages.stream({ /* same body minus stream/fallbacks */ });
for await (const ev of stream)
  if (ev.type === "content_block_delta" && ev.delta.type === "text_delta") speak(ev.delta.text);
const msg = await stream.finalMessage();   // check msg.stop_reason: "tool_use" | "refusal" | "end_turn"
```

**Fallbacks with the SDK:** pass `betas:["server-side-fallback-2026-07-01"], fallbacks:"default"` via `client.beta.messages.stream`.

**Managed Agents with the SDK:**
```ts
const s = await client.beta.sessions.create({ agent: AGENT_ID, environment_id: ENV_ID });
const st = await client.beta.sessions.events.stream(s.id);  // open first
await client.beta.sessions.events.send(s.id, { events: [{ type: "user.message", content: [{ type: "text", text }] }] });
```

## Recommendations for us

1. **Run our own loop on the Messages API in a Worker, not Managed Agents, for voice.** Use `claude-sonnet-5-5` with `output_config.effort:"low"`, streaming, and `fallbacks:"default"`. Try `thinking:{type:"between_tools"}` to cut time to first word. Keep Managed Agents ($0.08 per running hour) for "do this in the background" jobs later.
2. **Speech is ours to supply.** Watch PCM or Opus goes to the Worker, then to speech-to-text, then to Claude, with `text_delta` sentences going to text-to-speech and back to the watch speaker. Anthropic has no audio API.
3. **Phone control:** describe phone actions as a small set of custom `strict` tools first (cheap: about $0.004 per turn). Add `computer_toolset_20260801` only when a screenshot path exists (variant a or c). We execute its 17 member tools; it is not available in Managed Agents. Budget about $0.005 per step and about $0.15 per task.
4. **Keep the cached prefix byte-stable** (it must be ≥ 512 tokens to cache) and keep the history append-only. Never send `temperature`, `top_p` or `top_k`, never send forced `tool_choice`, and never send a prefill. All of these return a 400 on Sonnet 5.5 with API version `2026-10-21`.
5. **Get an Anthropic key.** ../durelo only has Cloudflare credentials. Set a Console spend limit of $50 and store the key with `wrangler secret`. Pairing auth (the watch's pairing link) should gate our Worker; the Anthropic key never reaches the watch. If an `sk-ant-usr-` key does exist somewhere, check it with `GET /v1/models` first, since its prefix is undocumented.
6. **For $50 of testing today,** log `usage` from every response (cache reads and writes, `server_tool_use`) and stop at about $45. That covers roughly 10,000 text turns or a few hundred phone-control tasks.