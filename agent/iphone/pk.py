#!/usr/bin/env python3
"""pk.py - poke Poki from the shell (the builder's probe, no model).
  pk.py tool list_elements '{}'            one tool call, timed
  pk.py code 'async () => { ... }'         a raw run_code program
  pk.py js file.js [json-input]            a program WITH the skill prelude (same as the agent runs)
  pk.py rows                               the screen as the planner sees it
"""
import asyncio, json, os, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import phone as P
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main(a):
    params = StdioServerParameters(command="node", args=[str(P.POKI / "src/stdio.mjs")], env={**os.environ, "POKI_MCP_SESSION": "phone"})
    async with stdio_client(params) as (r, w), ClientSession(r, w) as mcp:
        await mcp.initialize()
        ph = P.Phone(mcp)
        t = time.time()
        if a[0] == "tool":
            res = await mcp.call_tool(a[1], json.loads(a[2]) if len(a) > 2 else {})
            for c in res.content:
                if c.type == "text":
                    print(c.text[: int(os.environ.get("PK_MAX", "6000"))])
                elif c.type == "image":
                    import base64
                    out = os.environ.get("PK_IMG", "/tmp/pk.png")
                    Path(out).write_bytes(base64.b64decode(c.data)); print("image ->", out)
        elif a[0] == "code":
            rec, raw, err = await ph.run(a[1], json.loads(a[2]) if len(a) > 2 else None, prelude=False)
            print(rec)
        elif a[0] == "js":
            src = Path(a[1]).read_text() if os.path.exists(a[1]) else a[1]
            rec, raw, err = await ph.run(src, json.loads(a[2]) if len(a) > 2 else None, host=bool(os.environ.get("PK_HOST")))
            print(rec)
        elif a[0] == "rows":
            text, _ = await ph.observe(full=True)
            print(text)
        elif a[0] == "unlock":
            await P.unlock_if_locked(ph, print)
        print(f"-- {time.time()-t:.2f}s", file=sys.stderr)

asyncio.run(main(sys.argv[1:]))
