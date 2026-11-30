# poki (JosssphZhou/poki): how it sees and acts on a stock iPhone, and whether our watch can drive it

I read the repo at `1772435b` (2026-11-29); nothing was executed. The clone is at `/private/tmp/claude-501/-Users-zeus-hub-PopkaStudio/35719a65-3b4c-4284-a1f3-ef9668732e3c/scratchpad/repos/poki`. Paths below are relative to that clone. License is **AGPL-3.0-only**, so copying their Worker or Swift code into ours brings AGPL network-use obligations. Writing our own client against their documented protocol does not.

## 1. Two products in one repo

| | **Poki app (current)** | **Poki MCP + Poki Agent (legacy, "security maintenance only")** |
|---|---|---|
| Where the agent runs | On the iPhone (PiSwift model loop, `native/ios-app/Poki/Chat/PiLoop.swift`) | On a Mac: Node MCP daemon `127.0.0.1:47825` (`src/daemon.mjs`), Rust helper `build/poki-native` |
| How it acts | In-process XCTest/testmanagerd session inside Poki's own process (`native/ios-app/Poki/Native/InProcess.m`, 3,495 lines) | idevice-based Rust bridge over RSD: DisplayService + UniversalHID (`native/bridge`, `native/NATIVE.md`) |
| How it sees | XCTest AX snapshots (`XCAXClient_iOS`) + testmanagerd JPEG screenshot; Vision OCR fallback | `com.apple.accessibility.axAuditDaemon.remoteAXService` over DTX; Vision OCR (`native/ocr.swift`) or tesseract (`native/ocr-linux.py`) |
| External control surface | MCP over a self-hosted **Cloudflare Worker relay** (`deploy/cf-relay`), or local frames on USB/Wi-Fi port 47100 | MCP stdio/HTTP on the Mac; Telegram/iMessage channels in `agent/` |

## 2. How it sees

**On the phone (`InProcess.m`):**
- It `dlopen`s `/System/Developer/Library/PrivateFrameworks/XCTestSupport.framework`, `XCTestCore.framework` and `XCUIAutomation.framework` (lines ~3446-3450). These exist only once the personalized Developer Disk Image is mounted.
- It gets `XCTRunnerDaemonSession sharedSession`, then calls `enableAutomationModeWithError:` (line 3468).
- It reads the tree the way WebDriverAgent's `FBXCAXClientProxy` does: `XCAXClient_iOS` snapshot requests, which testmanagerd answers (comment at lines 102-110). `XCUIApplication` can't be used because it refuses to exist outside a UI test bundle.
- Screenshots come from `_XCT_requestScreenshotOfScreenWithID:` as JPEG, with a 1.5 s cap (around line 1827).
- Every synchronous AX request runs on its own thread with a deadline. A PID that hangs gets nothing more asked of it until it answers. This was added after a 12-minute hang that blinded the agent (the gym's "finding 36").

**Through the launcher (`native/launcher/src/ax.rs`):** the same `remoteAXService` DTX reader is used for "Screen History". It needs no XCTest session, so it does not turn Automation Mode on.

**Mac bridge (`NATIVE.md`, "Accessibility and configuration"):**
- RSD-advertised `remoteAXService`, `clientNeedsAccessibility:` over DTX, then two NSKeyedArchive layers to decode.
- A complete tree arrives 1.1-1.2 s after subscribing on a still screen.
- During keyboard animation, 10 of 12 subscriptions returned nothing. Resubscribing every 2 s fixed it: 12/12 native fills and 6/6 MCP fills succeeded.

**OCR:** Vision (`VNRecognizeTextRequest`) is used when the tree is late, or for `[collapsed]` cells with `full=true`. The recognized words are listed as numbered, tappable `Text` elements (`docs/ios-core.md` §2 "Tools").

**What the model is given:**
- Numbered elements (role, `label = value`, `[x,y,w,h]` in points). Numbers stay stable across reads.
- A JPEG at 1 px per point (402 px wide on an iPhone 17 Pro), about 20-60 kB.
- `screen_changed`, computed from a 32×64 grey-grid diff with a 1 % cell threshold.
- The Dynamic Island region (top 64 pt, middle half of the width) is never listed, so the agent can't tap Poki's own Live Activity.

## 3. How it acts

**On the phone:**
- Touches go through `XCPointerEventPath` → `XCSynthesizedEventRecord` → `_XCT_synthesizeEvent:` on the daemon proxy (`InProcess.m` ~1678-1714).
- Hardware buttons use `XCDeviceEvent deviceEventWithPage:0x0C …`. Launch and terminate use `_XCT_launchApplicationWithBundleID:`.
- PokiCore still talks WebDriverAgent HTTP shapes (`/wda/tap`, `/actions`, `/wda/keys`, `/wda/pressAndDragWithVelocity`, in `native/ios/PokiCore/Sources/PokiCore/Actions.swift`). The `InProcessWDA` class (`Runtime/InProcessWDA.swift`) answers those routes in-process: no runner app, no port.
- The older optional "Poki Runner" is a real WDA on `127.0.0.1:8100`. The Rust launcher starts it through testmanagerd and dtservicehub (`native/launcher/src/launch.rs`), with patches in `native/patches/idevice-xctest-run-over-rsd.patch`.
- To reach its own developer services, the app talks TCP to **`10.7.0.1`** through a loopback VPN that reflects packets back to the phone (`docs/ios-loopback.md`).
  - The built-in `PokiTunnel` NetworkExtension needs a paid team's NE entitlement.
  - Otherwise it relies on LocalDevVPN, Karing, Shadowrocket ("Include Route 10.7.0.1/32"), Surge/Loon, or sing-box `loopback_address`.
  - Over the loopback it uses RemotePairing on 49152 (or the port its Bonjour record names) or lockdown on 62078, then a CDTunnel (userspace TCP/IP), then RSD, then the DDI mount. The DDI mount needs Apple's TSS signature, so internet is required once per boot.
  - On iOS 27 the pairing is made on the phone itself, StikPair-style: `_remotepairing-pairable-host._tcp` plus a PIN (`ios-core.md` §3).
- "Humanize" shapes every input: log-normal tap holds (median 75 ms), minimum-jerk drags, typing in word-sized bursts at 12-40 chars/s. This is to avoid apps' bot detection (`ios-core.md` "Touches and typing shaped after a person's").

**Mac bridge (`NATIVE.md`):**
- A CoreDevice `displayservice` media session, with a 1 s warmup and a 300 ms hold after each contact.
- Touch is HID digitizer reports in a normalized 0..65535 range. Keyboard registers a `mainKeyboard` through UniversalHID.
- Text uses `type_keys` (US-layout HID presses) or `type_text`, which is clipboard plus Cmd-V with snapshot and restore.
- Apps launch through RemoteXPC AppService; installs go through InstallationProxy and AFC.
- Side effect: iOS mutes the iPhone's microphone while the input session is open (`docs/poki-mcp.md`).
- Over LAN or Tailscale it uses RemotePairing (`docs/remote-iphone.md`). It was verified surviving a switch to cellular once the session was set up on Wi-Fi.

## 4. Requirements

**iOS version:**
- iOS 18+ is the stated floor; iOS 17.6 is blocked only by PiSwift (`docs/HANDOFF-standalone.md`).
- Physical testing has been on iOS 27 only, mainly an iPhone 17 Pro on 27.3. `docs/iphone-guide.md:65,94` says outright that 18-26 has not been tested on a physical phone.
- The guide says iOS 27 uses "native services" while 18-26 needs "UI Automation" in Developer settings. In the code, both actually go through the in-process XCTest session with Automation Mode. iOS 27 differs in two ways:
  - a boot-scoped "AutomationAllowance" lets a relaunched Poki reopen automation without the passcode (`App/AppModel.swift:3267-3290`);
  - iOS 27 accepts only pairings made on the phone (`AppModel.swift:1205`).

**Setup (one-time, from a Mac or Windows PC over USB):**
- Poki Setup (Rust, `desktop/core`) signs in to Apple GSA with SRP, uses remote anisette (`new.ani.sidestore.io`), signs and installs the app, and writes the pairing record.
- A free Apple ID works. It gives 7-day signatures that Poki re-signs itself (`Signing/SelfSigner.swift`, `launcher/src/signer.rs`), plus 3 apps and 10 App IDs per week. It conflicts with an AltStore, SideStore or Xcode certificate on the same Apple ID.
- A free team can't carry the built-in VPN extension, so it needs an external loopback app.
- iOS steps: Trust, Developer Mode (which must be enabled manually when a passcode is set), trusting the developer, and the Automation Mode prompt with the passcode on the first automation of each boot.

**Runtime constraints:**
- The app must stay alive in the background. It uses `BGContinuedProcessingTask` on iOS 26+, otherwise silent `AVAudioEngine` plus the Live Activity.
- An iOS automation banner stays visible the whole time.
- A WDA runner dies 23-32 s after its session connections close.

## 5. Standalone app architecture (`docs/ios-core.md`)

- **PokiCore** (Swift package, no UIKit, builds on Linux): the MCP server, look/do, approvals, skills, deadlines.
- **PokiLauncher** (Rust static library on idevice, C ABI in `poki_launcher.h`): pairing, tunnel, DDI mount, runner supervision.
- **SwiftUI shell**: setup, chat and voice, Live Activity, approvals.
- **Voice**: OpenAI Realtime with the phone's own key (`Voice/VoiceDirect.swift`); other providers get hold-to-dictate plus TTS. `bin/voice-bridge.mjs` is a Mac-side broker so the phone needn't hold the OpenAI key (default model `gpt-live-1.1`).
- **Models**: the Anthropic list includes `claude-haiku-5-5` and `claude-sonnet-5-5` (`Chat/ModelCatalog.swift:12`).
- **Siri/Shortcuts entry points**: `Entry/SendTaskIntent.swift` and `Entry/TalkHereIntent.swift`.

**Relay (`deploy/cf-relay`, spec in `ios-core.md` §1 and `CLIENT.md`):**
- The phone dials out to `wss://<relay>/v1/<label>/connect` and signs an Ed25519 challenge (`poki-relay-v1:<label>:` + nonce). `<label>` is base32 of its public key (52 chars).
- The phone sends `access` = sha256 of up to 8 connector secrets.
- The MCP client URL is `https://<relay>/v1/<label>/<secret>/mcp`, Streamable HTTP only: plain JSON, `GET` gets 405.
- Limits: `max_body` 4 MiB, `req_timeout_ms` 180,000, 60 requests/min, 4 in flight, keepalive `ping` every 25 s.
- Errors are JSON-RPC: 503/-32001 phone offline, 502/-32004 disconnect mid-request (the request may have run), 504/-32002 timeout, 429/-32003 rate limit.
- Auth is OAuth 2.1 with PKCE and dynamic registration. Each new client needs the owner's consent on the phone (90 s window). Access tokens last 1 h, refresh tokens 30 days (`src/index.js:37-38`).
- `ALLOW_SECRET_ONLY=1` (index.js:279) lets a client in on the URL secret alone, with no Bearer token.
- The Worker stores nothing.

## 6. MCP tool surface

**Phone (PokiCore, `Core.swift:686-694`, plus `Routines.swift:1842` and `ScreenHistory.swift:419`):**
- `look {full?, picture?: bool|"full", pane?}`
- `do {actions[≤20], intent (required with actions), finish?, app?, note?, full?, picture?}`. Action kinds (`Actions.swift:22`): `tap` (element number or `[x,y]`), `type {text, ref?, clear?, via:"paste"?}`, `back`, `key`, `swipe`, `scroll_to`, `long_press`, `drag`, `adjust`, `pinch`, `button` (home, lock, volume), `launch`, `wait`, `wait_until`, `handoff {kind, text}`, `run` (a saved skill), and `path {goal, steps}` (a model-free multi-screen script with `expect`, `optional`, `dismiss`, `read`).
- `skills {action: list|save|…}`
- `status`
- `screen_history {period|start/end…}`

Every action reports `sent`, `not_sent` or `unknown`; an `unknown` action is never replayed. Per tool call: `toolDeadline` 25 s, `approvalWait` 115 s, worst case about 140 s.

**Mac MCP (`src/data/tools.json`, 59 tools):**
- The default profile is `list_elements`, `take_screenshot`, `tap`, `tap_text`, `fill`, `type_text`, `swipe`, `scroll_to`, `press_button`, `launch_app`, `open_url`, `wait_for`, `handle_alert`, `batch_commands` and similar.
- `POKI_TOOL_PROFILE=cua` reduces it to `look`/`do` (`docs/tools.md`).

**Approvals (`ios-core.md` "Sensitive actions"):**
- Rules cover payment words, delete words, Send in messaging apps, Return in messaging apps, any tap in Phone/FaceTime, typing into secure fields, and every input in banking/wallet apps.
- Only the owner can approve, on the phone's Live Activity or Lock Screen. `do` reports that it is waiting rather than sending. **A remote client can never approve.**

## 7. Reliability notes

**Dropped touches (Mac bridge, `NATIVE.md` "Verification boundaries", `docs/verification.md:11-14`):**
- Closing the connection immediately after release: 3/44 and 2/70 touches missed, every one still reported `sent=true`.
- Keeping it open through the final 300 ms: 0/70, then 0/24 on the final build.
- Two `tap_text` no-ops on a conversation row were never reproduced; the root cause is unknown.
- The lesson: `sent` is not `happened`. Their answer is `screen_changed`, plus a `touch effect: unconfirmed` note after a single tap with no change.

**AX reads:**
- An empty first subscription after a tap or app launch costs 2 s; a full MCP fill took about 15 s.
- `docs/research-ax-tree-reliability.md` covers WDA tuning: `waitForIdleTimeout` 0-0.5, `animationCoolOffTimeout` 0, `snapshotMaxDepth` 30-40, and a reduced-depth retry instead of re-queueing a request.

**Paste:** an app's first paste triggers iOS's paste permission prompt. Restoring the clipboard too early pasted the owner's own text into JD's search box (Nov 7). The fix is a 45 s restore window.

**Session fragility:**
- One automation session per app launch. Turning Poki off and on relaunches the app.
- Cancelling the passcode prompt blocks automation until Poki is turned back on.
- The DDI mount needs internet once per boot.

## 8. Can our watch be the voice front-end?

Yes, with one clean contract: **our Cloudflare Worker is an MCP client of the user's Poki relay.** The watch never talks to the phone directly.

```
watch mic ──(Wi-Fi, WS, Opus or PCM16)──▶ our CF Worker (pairing-link auth)
     STT → Claude (claude-sonnet-5-5, effort low) with the MCP connector
        mcp_servers: [{url: https://<user-poki-relay>/v1/<label>/<secret>/mcp, authorization_token}]
     ◀── tool calls look/do run on the iPhone (PokiCore, XCTest in-process)
watch speaker ◀── TTS of the final short answer, plus status ("waiting for approval on phone")
```

The Anthropic Messages API's MCP connector (https://platform.claude.com/docs/en/agents-and-tools/mcp-connector) and Managed Agents' MCP connector (https://platform.claude.com/docs/en/managed-agents/mcp-connector) can both point straight at the relay URL. I did not check whether the connector forwards image content from tool results to the model. That matters little, because we should call with `picture:false` for cost.

**Integration contract:**

1. **One-time pairing.**
   - The user deploys Poki's relay Worker to their own Cloudflare account (`DEPLOY.md`). It can't be ours unless we accept AGPL on it.
   - In Poki they tap **Add connector** and get the URL.
   - Our pairing link stores that URL in our Worker, encrypted per user.
   - Auth is either:
     - (a) our Worker runs the OAuth PKCE flow once (the owner approves on the phone), then stores and refreshes the token (1 h access, 30-day refresh, `index.js:204-232`); or
     - (b) the user sets `ALLOW_SECRET_ONLY=1` and the URL secret is the credential.
2. **Tools we use:** `status` first (no touch: says whether the runner is up and whether approvals are pending), then `look` and `do`.
   - Always pass `intent` (it decides approvals).
   - Prefer `do {path:…}` and `do {run:"skill"}` to cut round-trips.
   - End with `finish:true`.
   - Default `picture:false`: elements only, unless the model asks for the picture.
3. **States the watch must surface:**

   | Signal | Watch should |
   |---|---|
   | -32001 (phone offline) | Say "open Poki" |
   | Approval pending | Say "approve on your phone"; we can't approve, by design |
   | `handoff` waiting | Say "your turn on the phone" |
   | `awaitingAutomationAuthorization` | Say "enter your passcode on the phone" |
   | Locked screen | Say "unlock your phone" |
   | 502 / -32004 | Never auto-retry an action; `look` first |
   | `unknown` outcome | Never replay |

4. **Budgets:** a tool call can take 25 s, or about 140 s with an approval. The relay times out at 180 s and allows 60 calls/min. The watch needs a "still working" earcon and must keep its WS open well beyond a minute. That is fine on Wi-Fi power but costs battery.

**Alternatives I'd skip:**
- **ESP32 speaking Poki's local frames** (`_poki._tcp`, port 47100, Ed25519, JSON lines up to 16 MB, `ios-core.md` "Local frames"): feasible, since ESP-IDF has libsodium, but LAN-only and it puts the agent loop on the watch.
- **Driving Poki's own on-phone voice:** there is no API for it, and it is OpenAI-only.
- **The Mac MCP path:** needs a Mac always on and mutes the iPhone mic during input.

## Recommendations for us

1. **Phone control = Poki's relay MCP behind our Worker.** Spend no firmware on iPhone control. The watch is audio in/out and status only. Write our own MCP client (the Messages API MCP connector or Managed Agents) against the documented relay protocol. Do not copy `deploy/cf-relay/src/index.js` (AGPL).
2. **Pairing link carries the Poki connector.** Our pairing flow takes the Poki connector URL as an optional second step. Prefer the OAuth path (owner consents on the phone once) over `ALLOW_SECRET_ONLY`, and store the refresh token server-side.
3. **Agent loop settings:**
   - `claude-sonnet-5-5`, effort low.
   - Allowlist only `status`, `look`, `do`, `skills`.
   - System prompt: always `picture:false` unless needed, batch actions, put `intent` on every `do`, `finish:true` at the end.
   - Speak at most one progress line plus the result.
   - Verify by re-reading (`screen_changed`), never by `sent`.
4. **Watch UX states to add to the firmware:** listening, thinking, working (a rim-progress-style indicator), "approve on phone", "your turn on phone", "phone offline". This maps onto the `upager.h` rim ring and the existing house tokens.
5. **$50 test plan.** Keys already exist in `../durelo`; I did not open them.
   - First smoke-test the relay with no phone: their `deploy/cf-relay/test/phone-sim.mjs` pattern acts as a phone. Read it; don't run it from the clone.
   - Then run about 20 real tasks with `picture:false`. Rough sizing: element lists of about 1-3k tokens per read, about 6-10 tool calls per task, around 50k input tokens per task. That fits the budget easily at Sonnet-class pricing, but check the current price sheet.
   - Log every `unknown` outcome and every `touch effect: unconfirmed`.
6. **Risks to tell the user first:**
   - Poki is sideloaded: 7-day signing on a free ID, DDI, Developer Mode, a loopback VPN, a passcode prompt each boot.
   - Physical testing exists only on iOS 27; the user's iOS version decides feasibility.
   - The automation banner is always visible.
   - Their alpha churns daily (rolling releases).
7. **Fallback variants (b), (c), (d):** keep them for when Poki isn't installed, especially BLE HID via AssistiveTouch, which needs no sideload. Poki's own reliability lessons carry over to any HID path: hold the connection about 300 ms after release, verify through a re-read, never replay an `unknown`.