"""X69: the grants aw init asks for beside the role on the pool (card E1), made in the fake as the administrator's
printed pveum lines would make them: VM.Audit on /vms, the role on the storage and the bridge, Sys.Audit on the node.
Run like setup_fleet.py, after it."""

import json
import sys
from pathlib import Path

sys.path[:0] = [str(Path.cwd() / "tests" / "unit"), str(Path.cwd() / "lib")]
import harness

harness.PVE_SECRET = "00000000-0000-0000-0000-000000000069"  # setup_fleet.py's
from claude_vm.pve import privileges

work = Path(sys.argv[1]).expanduser()
base = f"https://127.0.0.1:{json.loads((work / 'fake' / 'info.json').read_text())['port']}"
role = ",".join(sorted(privileges.needed("pool")))
harness.engine_grant(base, "/vms", "VM.Audit")
harness.engine_grant(base, "/nodes/pve", "Sys.Audit")
harness.engine_grant(base, "/storage/local-lvm", "Datastore.AllocateSpace,Datastore.Audit")
harness.engine_grant(base, "/sdn/zones/localnetwork/vmbr0", "SDN.Use")
print("granted")
