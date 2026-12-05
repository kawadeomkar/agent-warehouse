"""X25's macOS half: the unit kit's fake Proxmox, on 0.0.0.0:8006 until SIGTERM: fake25.py <kit> <state folder>. Nothing
of the engine's is in it (init makes it), and each request of a token made through /access is held to the engine's
table. The kit is a copy of the tree's tests/ and lib/ with one line changed, the port 8006 where it would pick one.
Its certificate's node and CA files are written in <state>/etc-pve/, for root.sh to put where Proxmox keeps them."""

import json
import os
import signal
import sys
import threading
from pathlib import Path

KIT, S = Path(sys.argv[1]), Path(sys.argv[2])
sys.path[:0] = [str(KIT / "tests/unit"), str(KIT / "lib")]
from harness import _pve, fake_fleet
from pki import proxmox_pki

pki = proxmox_pki(S / "pki", key_usage=True, address="203.0.113.2")
etc = S / "etc-pve" / "local"
etc.mkdir(parents=True, exist_ok=True)
(etc / "pve-ssl.pem").write_text(pki["node"])
(S / "etc-pve" / "pve-root-ca.pem").write_text(pki["ca"])
gen = fake_fleet(S, engine=False, certificate=(pki["cert"], pki["key"]), enforce=True)
base = next(gen)
_pve(base, "PUT", "fake/agent-ready-after", polls=0)
(S / "fake.json").write_text(json.dumps({"pid": os.getpid()}))
print("fake ready", base.rsplit(":", 1)[1], flush=True)
done = threading.Event()
signal.signal(signal.SIGTERM, lambda *_: done.set())
done.wait()
try:
    next(gen)
except StopIteration:
    print("the fake ended, its own checks held", flush=True)
