"""X25's macOS half: the registered server started as Claude Code starts it (the entry `claude mcp add` was given), and
one read asked of it over MCP: mcp25.py <entry> <folder to start in> <its stderr file> <tool> [<arguments as JSON>].
Prints the tools' names and the read's answer."""

import json
import subprocess
import sys

entry, cwd, err, tool = sys.argv[1:5]
with open(entry) as f:
    words = f.read().splitlines()
argv = words[words.index("--") + 1 :]
p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=open(err, "w"), text=True, cwd=cwd)
n = 0


def ask(method, params, wait=True):
    global n
    m = {"jsonrpc": "2.0", "method": method, "params": params}
    if wait:
        n += 1
        m["id"] = n
    p.stdin.write(json.dumps(m) + "\n")
    p.stdin.flush()
    while wait:
        line = p.stdout.readline()
        if not line:
            sys.exit(f"the server ended: {p.wait()}")
        a = json.loads(line)
        if a.get("id") == n and "method" not in a:
            return a.get("result", a.get("error"))
        if "id" in a and "method" in a:  # what the server asks of the client: refused
            p.stdin.write(
                json.dumps({"jsonrpc": "2.0", "id": a["id"], "error": {"code": -32601, "message": "no"}}) + "\n"
            )
            p.stdin.flush()


r = ask(
    "initialize",
    {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "claude-code", "version": "2.1.333"}},
)
print("server:", r.get("serverInfo"), r.get("protocolVersion"))
ask("notifications/initialized", {}, False)
print("tools:", " ".join(t["name"] for t in ask("tools/list", {})["tools"]))
a = ask("tools/call", {"name": tool, "arguments": json.loads(sys.argv[5]) if len(sys.argv) > 5 else {}})
print("isError:", a.get("isError"))
print("\n".join(c.get("text", "") for c in a.get("content", []))[:3000] or a)
p.stdin.close()
print("server ended:", p.wait(timeout=20))
