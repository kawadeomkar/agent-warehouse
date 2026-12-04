"""X69: what each command's Python processes loaded, from the modules pass (out/modules/*.txt): per command, each
process's first words, how many modules it ended with, and which of the heavy or telling ones: Ansible, pydantic,
Jinja2, the MCP SDK, a workflow module (claude_vm.engine), pyrage, a YAML reader, cryptography's key derivations, and
each call of hashlib's key derivations. Run with python3 -I; writes out/modules.json and prints a summary."""

import ast
import json
import os
from pathlib import Path

WORK = Path(os.environ.get("X69_WORK", Path.home() / "x69"))
WATCH = {
    "ansible": lambda m: m == "ansible" or m.startswith("ansible."),
    "pydantic": lambda m: m.split(".")[0] in ("pydantic", "pydantic_core"),
    "jinja2": lambda m: m.split(".")[0] == "jinja2",
    "mcp": lambda m: m.split(".")[0] == "mcp",
    "engine": lambda m: m == "claude_vm.engine" or m.startswith("claude_vm.engine."),
    "pyrage": lambda m: m.split(".")[0] == "pyrage",
    "yaml": lambda m: m.split(".")[0] in ("yaml", "ruamel"),
    "kdf-mod": lambda m: m.startswith("cryptography.hazmat.primitives.kdf"),
    "asyncio": lambda m: m.split(".")[0] == "asyncio",
    "certifi": lambda m: m.split(".")[0] == "certifi",
    "ssl": lambda m: m == "ssl",
}
summary = {}
for file in sorted((WORK / "out" / "modules").glob("*.txt")):
    procs = []
    for line in file.read_text().splitlines():
        rec = ast.literal_eval(line)
        own = sorted(set(rec["end"]) - set(rec["start"]))
        hits = {name: sorted(m for m in rec["end"] if test(m))[:4] for name, test in WATCH.items()}
        procs.append(
            {
                "argv": [Path(rec["argv"][0]).name, *rec["argv"][1:4]] if rec["argv"] else [],
                "modules": len(rec["end"]),
                "loaded_after_site": len(own),
                "claude_vm": len([m for m in rec["end"] if m.startswith("claude_vm")]),
                "has": [name for name, found in hits.items() if found],
                "kdf_calls": rec["kdf"],
            }
        )
    summary[file.stem] = procs
(WORK / "out" / "modules.json").write_text(json.dumps(summary, indent=1))
for name, procs in summary.items():
    print(f"{name}: {len(procs)} python process(es)")
    for p in procs:
        print(
            f"   {' '.join(p['argv'])[:60]:60} mods {p['modules']:4} cvm {p['claude_vm']:3}"
            f" {','.join(p['has'])} kdf={p['kdf_calls']}"
        )
