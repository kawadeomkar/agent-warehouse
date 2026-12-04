"""X69: the result's table, from bench.py's times.jsonl and analyze_modules.py's modules.json. For each case, key and
phase: each program's median wall time, its spread (min to max, and the interquartile range), the difference of the
medians (aw's less v2.7.0's) and whether it passes the card's bar (aw no slower by more than 0.1 s); then, for each
case, what aw's process loaded that the card names. Run with python3 -I <times.jsonl> <modules.json> [--markers]."""

import json
import statistics
import sys
from pathlib import Path

BAR = 0.1
HEAVY = ("ansible", "pydantic", "jinja2", "mcp", "engine")


def quartiles(values):
    if len(values) < 4:
        return min(values), max(values)
    q = statistics.quantiles(values, n=4, method="inclusive")
    return q[0], q[2]


def main():
    times = [json.loads(line) for line in Path(sys.argv[1]).read_text().splitlines() if line.strip()]
    modules = json.loads(Path(sys.argv[2]).read_text()) if len(sys.argv) > 2 and Path(sys.argv[2]).exists() else {}
    markers = "--markers" in sys.argv
    out = []
    if markers:
        out.append("=== X69 TABLE BEGIN ===")
    out.append(
        "| case | key | phase | aw median (min-max; IQR) | v2.7.0 median (min-max; IQR) | aw - v2.7.0"
        " | bar | exits aw / v2.7.0 | load |"
    )
    out.append("|---|---|---|---|---|---|---|---|---|")
    worst = None
    for rec in times:
        cells = {}
        for program in ("aw", "just"):
            walls = sorted(r["wall"] for r in rec["runs"] if r["program"] == program)
            exits = sorted({r["exit"] for r in rec["runs"] if r["program"] == program})
            lo, hi = quartiles(walls)
            cells[program] = (statistics.median(walls), walls[0], walls[-1], lo, hi, exits, len(walls))
        diff = cells["aw"][0] - cells["just"][0]
        ok = diff <= BAR
        if worst is None or diff > worst[0]:
            worst = (diff, rec["case"], rec["key"], rec["phase"])
        load = rec["load"]
        said = f"load {load['loadavg'][0]}"
        if load.get("psi_some_avg10_after", -1) >= 0:
            said += f"; psi {load['psi_some_avg10_before']}->{load['psi_some_avg10_after']}"
            said += f"; steal {load['steal_share'] * 100:.2f}%"

        def show(c):
            return f"{c[0]:.3f} s ({c[1]:.3f}-{c[2]:.3f}; {c[3]:.3f}-{c[4]:.3f}; n={c[6]})"

        out.append(
            f"| `{rec['case']}` | {rec['key']} | {rec['phase']} | {show(cells['aw'])} | {show(cells['just'])} |"
            f" {diff:+.3f} s | {'pass' if ok else 'FAIL'} | {cells['aw'][5]} / {cells['just'][5]} | {said} |"
        )
    if worst:
        out.append("")
        out.append(f"worst difference: {worst[0]:+.3f} s ({worst[1]}, key {worst[2]}, {worst[3]}); bar +{BAR:.3f} s")
    if modules:
        out.append("")
        out.append(
            "| what aw loaded | key | processes | modules | claude_vm"
            " | heavy (Ansible, pydantic, Jinja2, MCP, a workflow) | pyrage | key derivations called |"
        )
        out.append("|---|---|---|---|---|---|---|---|")
        for name, procs in sorted(modules.items()):
            key, program, case = name.split("-", 2)
            if program != "aw":
                continue
            heavy = sorted({h for p in procs for h in p["has"] if h in HEAVY})
            out.append(
                f"| `{case.replace('_', ' ')}` | {key} | {len(procs)} | {max(p['modules'] for p in procs)} |"
                f" {max(p['claude_vm'] for p in procs)} | {', '.join(heavy) or 'none'} |"
                f" {'yes' if any('pyrage' in p['has'] for p in procs) else 'no'} |"
                f" {sum(len(p['kdf_calls']) for p in procs)} |"
            )
    if markers:
        out.append("=== X69 TABLE END ===")
    print("\n".join(out))


if __name__ == "__main__":
    main()
