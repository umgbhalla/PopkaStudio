// popka-agent - the internet side of the phone agent (agent/iphone).
//
//   Mac host  --wss /v1/host (HOST_TOKEN)-->  Hub (one Durable Object)  <--POST /v1/task (USER_TOKEN)--  watch / curl
//
// The Mac holding the iPhone keeps one outbound WebSocket open to the Hub (hibernating: it costs nothing while idle).
// A task is a sentence ("make a note saying hi"); the Hub sends it down that socket with an id and waits for the
// host's answer (phone.py's record: success, answer, proof, cost). Tokens are Worker secrets; the watch never holds
// an API key. (2026-12-01: first step of docs/agent/PLAN.md's Worker; voice comes on top of /v1/task.)

import { DurableObject } from "cloudflare:workers";

export interface Env {
  HUB: DurableObjectNamespace<Hub>;
  HOST_TOKEN: string;
  USER_TOKEN: string;
}

const json = (v: unknown, status = 200) => new Response(JSON.stringify(v), { status, headers: { "content-type": "application/json" } });

function bearer(req: Request): string {
  const h = req.headers.get("authorization") || "";
  return h.startsWith("Bearer ") ? h.slice(7) : "";
}

// constant-time compare (tokens are long random strings)
function same(a: string, b: string): boolean {
  if (!a || !b || a.length !== b.length) return false;
  let d = 0;
  for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return d === 0;
}

export default {
  async fetch(req: Request, env: Env): Promise<Response> {
    const url = new URL(req.url);
    const hub = env.HUB.get(env.HUB.idFromName("main"));
    if (url.pathname === "/v1/host") {
      if (!same(bearer(req), env.HOST_TOKEN)) return json({ error: "bad host token" }, 401);
      if (req.headers.get("upgrade") !== "websocket") return json({ error: "websocket expected" }, 426);
      return hub.fetch(req);
    }
    if (url.pathname === "/v1/task" || url.pathname === "/v1/status") {
      if (!same(bearer(req), env.USER_TOKEN)) return json({ error: "bad user token" }, 401);
      return hub.fetch(req);
    }
    return json({ ok: true, service: "popka-agent", routes: ["/v1/host (ws)", "/v1/task (POST)", "/v1/status"] });
  },
};

type Pending = { resolve: (v: unknown) => void; timer: ReturnType<typeof setTimeout> };

export class Hub extends DurableObject<Env> {
  private pending = new Map<string, Pending>();

  async fetch(req: Request): Promise<Response> {
    const url = new URL(req.url);
    if (url.pathname === "/v1/host") {
      // one host at a time: a new connection replaces the old (a Mac that reconnected after sleep)
      for (const ws of this.ctx.getWebSockets("host")) { try { ws.close(4000, "replaced by a newer host connection"); } catch {} }
      const pair = new WebSocketPair();
      this.ctx.acceptWebSocket(pair[1], ["host"]);
      pair[1].serializeAttachment({ since: Date.now() });
      return new Response(null, { status: 101, webSocket: pair[0] });
    }
    if (url.pathname === "/v1/status") {
      const hosts = this.ctx.getWebSockets("host").map(ws => ws.deserializeAttachment() as { since: number; hello?: unknown });
      return Response.json({ hosts, pending: this.pending.size });
    }
    if (url.pathname === "/v1/task" && req.method === "POST") {
      const body = (await req.json().catch(() => ({}))) as { task?: string; timeout_s?: number; fresh?: boolean };
      const task = (body.task || "").trim();
      if (!task) return Response.json({ error: "task (a sentence) is required" }, { status: 400 });
      const host = this.ctx.getWebSockets("host")[0];
      if (!host) return Response.json({ error: "the phone's host is not connected (is host_bridge.py running on the Mac?)" }, { status: 503 });
      const id = crypto.randomUUID();
      const timeoutS = Math.min(Math.max(body.timeout_s || 600, 10), 900);
      const t0 = Date.now();
      const result = await new Promise(resolve => {
        const timer = setTimeout(() => { this.pending.delete(id); resolve({ error: "timed out waiting for the phone", timeout_s: timeoutS }); }, timeoutS * 1000);
        this.pending.set(id, { resolve, timer });
        host.send(JSON.stringify({ type: "task", id, task, fresh: !!body.fresh }));
      });
      return Response.json({ id, ms: Date.now() - t0, ...(result as object) });
    }
    return Response.json({ error: "not found" }, { status: 404 });
  }

  async webSocketMessage(ws: WebSocket, message: string | ArrayBuffer): Promise<void> {
    let m: { type?: string; id?: string; [k: string]: unknown };
    try { m = JSON.parse(typeof message === "string" ? message : new TextDecoder().decode(message)); } catch { return; }
    if (m.type === "hello") { ws.serializeAttachment({ since: Date.now(), hello: m }); return; }
    if (m.type === "ping") { ws.send(JSON.stringify({ type: "pong", t: Date.now() })); return; }
    if (m.type === "result" && m.id) {
      const p = this.pending.get(m.id);
      if (p) { clearTimeout(p.timer); this.pending.delete(m.id); const { type, id, ...rest } = m; p.resolve(rest); }
    }
  }

  async webSocketClose(ws: WebSocket): Promise<void> {
    // tasks waiting on a host that left: answer them now instead of at their timeout
    if (this.ctx.getWebSockets("host").length === 0) {
      for (const [id, p] of this.pending) { clearTimeout(p.timer); p.resolve({ error: "the phone's host disconnected" }); this.pending.delete(id); }
    }
  }
}
