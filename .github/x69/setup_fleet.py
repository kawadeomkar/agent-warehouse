"""X69: the fake Proxmox, and the built aw's fleet against it, as the unit kit makes one.

Run on the experiment VM with the base's own environment, from its checkout:
    AGENT_WAREHOUSE_HOME=~/x69/awhome tools/env-run python ~/x69/proto/setup_fleet.py ~/x69

It starts tests/molecule/fake_pve_api.py as the tests start it (harness.FAKE_START, port 0, a node certificate of
tests/unit/pki.py), in a session of its own that outlives this script (its pid in <work>/fake/pid); makes three VMs in
it, alpha running and beta and gamma stopped, each tagged agent-warehouse (what v2.7.0 discovers) and, once aw's fleet
exists, each a member of the engine's pool with the engine's record in its notes (what aw reads), as
tests/unit/fleet_fixture.py's recorded() leaves a finished deploy; the engine's pool, role, user and token, as an
administrator's printed commands leave them (harness._pve_engine); and then runs `aw init --no-prompt` exactly as
fleet_fixture.initialised() runs it, with X69's refusing ssh first on PATH. Writes <work>/fake/info.json: the port, the
fake's pid, the fingerprint of the node's certificate and the fleet's ID; no secret.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

CHECKOUT = Path.cwd()
sys.path[:0] = [str(CHECKOUT / "tests" / "unit"), str(CHECKOUT / "lib")]

import harness
from pki import proxmox_pki

from claude_vm import trust
from claude_vm.engine.record import Record
from claude_vm.fleet import hosts, mark, overrides, paths, record
from claude_vm.pve import record as block

# tests/unit/fleet_fixture.py's names and steps, copied here (importing it loads the whole unit kit and today's
# playbook modules): HOST, NODE, STORAGE, BRIDGE, mark_pool, with_port with pinned, and recorded.
HOST, NODE, STORAGE, BRIDGE = "pve", "pve", "local-lvm", "vmbr0"


def mark_pool(base: str, fleet: str) -> None:
    harness._pve(base, "PUT", "pools", poolid=harness.ENGINE_POOL, comment=mark.Mark(fleet, mark.NONE).line)


def with_port(port: int) -> None:
    layout = hosts.Layout(paths.home(CHECKOUT))
    fields = {
        "address": "127.0.0.1",
        "api_port": port,
        "token_user": harness.ENGINE_USER,
        "token_id": harness.ENGINE_TOKEN,
    }
    hosts.write(layout, HOST, layout.state(HOST).digest, change=lambda raw: raw.update(fields))
    where = paths.home(CHECKOUT)
    overrides.set(where, "vm_ssh_route", "direct", HOST, overrides.read(where, None).client.digest)


def recorded(base: str, vmids: list[int]) -> None:
    import re

    for vmid in vmids:
        config = harness._pve(base, "GET", f"nodes/{NODE}/qemu/{vmid}/config")["data"]
        found = re.search(r"(?:^|,)uuid=([^,]+)", str(config.get("smbios1", "")))
        assert found, vmid
        made = Record(kind="vm", uuid=found[1], name=str(config["name"]), stage="finished", provisioned=True)
        notes = block.render(str(config.get("description", "")), made.fields())
        harness._pve(base, "PUT", f"nodes/{NODE}/qemu/{vmid}/config", description=notes)
    harness._pve(base, "PUT", "pools", poolid=harness.ENGINE_POOL, vms=",".join(str(v) for v in vmids))


# v2.7.0's token secret, which its init holds to the shape pveum prints: a fake of low entropy in that shape, in place
# of the unit kit's PVE_SECRET, which the kit's own calls (harness._pve) then send too.
harness.PVE_SECRET = "00000000-0000-0000-0000-000000000069"
work = Path(sys.argv[1]).expanduser()
fake = work / "fake"
(fake / "pve").mkdir(parents=True, exist_ok=True)
pki = proxmox_pki(work / "pki", key_usage=True)

# The fake, as harness._start starts it, but in a session of its own that outlives this script.
said = fake / "stdout"
with open(said, "w") as out, open(fake / "stderr", "w") as err:
    server = subprocess.Popen(
        [
            sys.executable,
            "-c",
            harness.FAKE_START,
            str(CHECKOUT / "tests" / "molecule" / "fake_pve_api.py"),
            "0",
            str(pki["cert"]),
            str(pki["key"]),
            str(fake / "pve"),
            harness.PVE_SECRET,
        ],
        stdout=out,
        stderr=err,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )
(fake / "pid").write_text(f"{server.pid}\n")
for _ in range(300):
    text = said.read_text().strip()
    if text.isdigit():
        break
    time.sleep(0.1)
else:
    sys.exit(f"the fake did not start: {(fake / 'stderr').read_text()}")
port = int(text)
base = f"https://127.0.0.1:{port}"

harness._pve(base, "PUT", "fake/version", version="9.2.21")
for vmid, name, running in [(9010, "alpha", True), (9011, "beta", False), (9012, "gamma", False)]:
    harness._pve_vm(base, vmid, name, running=running, tags="agent-warehouse", ciuser="dev", onboot="1")
harness._pve(base, "PUT", "fake/agent-ready-after", polls=0)
harness._pve_engine(base, fake)

# aw's fleet: fleet_fixture.initialised()'s steps, with aw init run here through the launcher.
home = Path(os.environ[paths.VARIABLE])
home.mkdir(parents=True, exist_ok=True)
fleet = record.new_id()
mark_pool(base, fleet)
with_port(port)
token, secret = harness.engine_token(fake)
secret_file = work / "aw-token-secret"
secret_file.write_text(secret + "\n")
os.chmod(secret_file, 0o600)
fingerprint = trust.pem_fingerprint(pki["node"])
proto = Path(os.environ.get("X69_PROTO", work / "proto"))
environ = dict(os.environ, PATH=f"{proto / 'bin'}:{os.environ['PATH']}")
ran = subprocess.run(
    [
        str(CHECKOUT / "aw"),
        "init",
        "--no-prompt",
        "--host",
        HOST,
        "--token-secret-file",
        str(secret_file),
        "--certificate",
        fingerprint,
        "--storage",
        STORAGE,
        "--bridge",
        BRIDGE,
    ],
    env=environ,
    stdin=subprocess.DEVNULL,
    capture_output=True,
    text=True,
)
(work / "out" / "aw-init.txt").write_text(f"exit {ran.returncode}\n--- stdout\n{ran.stdout}\n--- stderr\n{ran.stderr}")
secret_file.unlink()
where = paths.home(CHECKOUT)
for setting, value in (
    ("proxmox_node", NODE),
    ("proxmox_storage", STORAGE),
    ("proxmox_bridge", BRIDGE),
    ("proxmox_pool", harness.ENGINE_POOL),
):
    own = overrides.read(where, HOST).host
    if own is None or own.settings.get(setting) in (None, ""):
        digest = own.digest if own is not None else overrides.MISSING
        overrides.set(where, setting, value, HOST, digest)
recorded(base, [9010, 9011, 9012])

(fake / "info.json").write_text(
    json.dumps(
        {
            "port": port,
            "pid": server.pid,
            "fingerprint": fingerprint,
            "fleet": fleet,
            "aw_init_exit": ran.returncode,
            "key_file": str(paths.key_file(where)),
        },
        indent=1,
    )
)
print(f"fake on port {port}, pid {server.pid}; aw init exit {ran.returncode}")
