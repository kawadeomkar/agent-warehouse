"""X69's timing driver, on the experiment VM (Linux) or on the hosted macOS runner, run with python3 -I: it imports
nothing of either program. Where it finds them, by default under ~/x69, or as X69_WORK, X69_TREE, X69_V270,
X69_PROTO and the PATHs X69_PATH_AW and X69_PATH_JUST say (the macOS workflow sets them).

    python3 -I ~/x69/proto/bench.py <phase> <runs> <key> <out.jsonl> [case ...]

phase: cold, cache (cold but the bytecode kept: the page cache alone dropped, after one untimed run of each), warm
or modules (one untimed run of each, with x69hook.py's X69_MODULES set). key: file or command (which key each
program's store opens with; the switch itself is switch_key.sh's). Each case is run `runs` times for each program,
interleaved (aw then just on even rounds, just then aw on odd ones), so that load elsewhere on the host touches both
alike. Cold: before every single run, the bytecode caches of both checkouts, both virtualenvs and both programs'
Galaxy collections are deleted (the interpreters' own standard libraries keep theirs, as installed), then `sync` and
the page cache, dentries and inodes are dropped with the VM's own sudo (`echo 3 > /proc/sys/vm/drop_caches`; on
macOS `sudo purge`, which empties the disk cache). Warm: one untimed run of each program first, then the timed ones.
Each run's wall time is time.perf_counter() around the child, standard input /dev/null, standard output and error to
a file (the last run's kept in out/last-*.txt). Beside each set it writes the CPU pressure (/proc/pressure/cpu, some
avg10 and the total's growth) and the steal time's share of all CPU time over the set (/proc/stat), as this VM sees
them (Linux only: macOS has neither, and only the load average is written there).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

HOME = Path.home()
WORK = Path(os.environ.get("X69_WORK", HOME / "x69"))
TREE = Path(os.environ.get("X69_TREE", WORK / "tree"))
V270 = Path(os.environ.get("X69_V270", WORK / "v270"))
PROTO = Path(os.environ.get("X69_PROTO", WORK / "proto"))
SYSTEM = f"{HOME / '.local' / 'bin'}:/usr/local/bin:/usr/bin:/bin"
PATH_AW = f"{PROTO / 'bin'}:{os.environ.get('X69_PATH_AW', SYSTEM)}"
PATH_JUST = f"{PROTO / 'bin'}:{os.environ.get('X69_PATH_JUST', SYSTEM)}"
MACOS = sys.platform == "darwin"
CASES = [
    "help deploy",
    "logs",
    "host",
    "host --json --for alpha",
    "settings vm_cores",
    "settings --all",
    "status --only vms",
    "status",
]


def command(program: str, case: str) -> tuple[list[str], Path, dict[str, str]]:
    environ = {k: v for k, v in os.environ.items() if k not in ("PATH", "X69_MODULES")}
    environ["X69_CASE"] = f"{program} {case}"
    if program == "aw":
        environ |= {"PATH": PATH_AW, "AGENT_WAREHOUSE_HOME": str(WORK / "awhome"), "LOG_DIR": str(WORK / "runlogs-aw")}
        return ["./aw", *case.split()], TREE, environ
    # v2.7.0 runs on its checkout's own environment: no virtualenv of the job's, no uv Python pinned for the job.
    for name in ("VIRTUAL_ENV", "UV_PYTHON"):
        environ.pop(name, None)
    environ |= {
        "PATH": PATH_JUST,
        "LOG_DIR": str(WORK / "runlogs-v270"),
        "ANSIBLE_VAULT_PASSWORD_FILE": os.environ["X69_V270_KEY"],
    }
    return ["just", *case.split()], V270, environ


def environments() -> list[Path]:
    """Each program's Python environment and Galaxy collections: tools/env-run --data's folder of each checkout, and
    the job's own virtualenv where aw runs on it (the macOS workflow's)."""
    found = []
    for program in ("aw", "just"):
        _, cwd, environ = command(program, "")
        data = subprocess.run(["tools/env-run", "--data"], cwd=cwd, env=environ, capture_output=True, text=True)
        if data.returncode == 0 and data.stdout.strip():
            found += [Path(data.stdout.strip()) / "venv", Path(data.stdout.strip()) / "collections"]
    if os.environ.get("VIRTUAL_ENV"):
        found.append(Path(os.environ["VIRTUAL_ENV"]))
    return [path for path in found if path.is_dir()]


ROOTS: list[Path] = []


def caches() -> list[Path]:
    if not ROOTS:
        ROOTS.extend([TREE, V270, *environments()])
    return [found for root in ROOTS for found in root.rglob("__pycache__")]


def cold(bytecode: bool = True) -> None:
    for folder in caches() if bytecode else ():
        shutil.rmtree(folder, ignore_errors=True)
    subprocess.run(["sync"], check=True)
    if MACOS:
        subprocess.run(["sudo", "-n", "purge"], check=True)
    else:
        subprocess.run(
            ["sudo", "-n", "tee", "/proc/sys/vm/drop_caches"], input=b"3\n", stdout=subprocess.DEVNULL, check=True
        )


def pressure() -> tuple[float, int]:
    if MACOS:
        return -1.0, 0
    some = Path("/proc/pressure/cpu").read_text().splitlines()[0].split()
    fields = dict(word.split("=") for word in some[1:])
    return float(fields["avg10"]), int(fields["total"])


def cpu() -> tuple[int, int]:
    if MACOS:
        return 0, 0
    values = [int(v) for v in Path("/proc/stat").read_text().splitlines()[0].split()[1:]]
    return values[7], sum(values)


def once(program: str, case: str, last: Path, modules: Path | None = None) -> tuple[float, int]:
    argv, cwd, environ = command(program, case)
    if modules is not None:
        environ["X69_MODULES"] = str(modules)
    with open(last, "w") as out:
        start = time.perf_counter()
        ran = subprocess.run(argv, cwd=cwd, env=environ, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
        wall = time.perf_counter() - start
    return wall, ran.returncode


def main() -> None:
    phase, runs, key, out = sys.argv[1], int(sys.argv[2]), sys.argv[3], Path(sys.argv[4])
    cases = sys.argv[5:] or CASES
    if phase == "modules":
        # One run of each program for each case, the hook (x69hook.py) in both virtualenvs, nothing timed.
        (WORK / "out" / "modules").mkdir(parents=True, exist_ok=True)
        for case in cases:
            for program in ("aw", "just"):
                name = f"{key}-{program}-{case.replace(' ', '_')}"
                wall, code = once(
                    program, case, WORK / "out" / "modules" / f"{name}.out", WORK / "out" / "modules" / f"{name}.txt"
                )
                print(f"modules {key} {program} {case}: exit {code}", flush=True)
        return
    for case in cases:
        if phase in ("warm", "cache"):
            for program in ("aw", "just"):
                once(program, case, WORK / "out" / "warmup.txt")
        avg_before, total_before = pressure()
        steal_before, all_before = cpu()
        rows = []
        for round_ in range(runs):
            for program in ("aw", "just") if round_ % 2 == 0 else ("just", "aw"):
                if phase == "cold":
                    cold()
                elif phase == "cache":
                    cold(bytecode=False)
                last = WORK / "out" / f"last-{program}-{key}-{case.replace(' ', '_')}.txt"
                wall, code = once(program, case, last)
                rows.append({"program": program, "round": round_, "wall": round(wall, 4), "exit": code})
        avg_after, total_after = pressure()
        steal_after, all_after = cpu()
        record = {
            "case": case,
            "phase": phase,
            "key": key,
            "runs": rows,
            "load": {
                "psi_some_avg10_before": avg_before,
                "psi_some_avg10_after": avg_after,
                "psi_some_total_us": total_after - total_before,
                "steal_share": round((steal_after - steal_before) / max(1, all_after - all_before), 5),
                "loadavg": [f"{v:.2f}" for v in os.getloadavg()],
            },
            "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        with open(out, "a") as sink:
            sink.write(json.dumps(record) + "\n")
        walls = {p: sorted(r["wall"] for r in rows if r["program"] == p) for p in ("aw", "just")}
        print(
            f"{phase:4} {key:7} {case:26} aw {walls['aw'][len(walls['aw']) // 2]:.3f}"
            f" just {walls['just'][len(walls['just']) // 2]:.3f}",
            flush=True,
        )


if __name__ == "__main__":
    main()
