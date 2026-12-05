"""X25's macOS half: the fleet's own token, as the vault holds it, asked to read and to write the pool's comment; no
value is printed. token25.py <kit> <tree>, with the person's AGENT_WAREHOUSE_HOME."""

import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

KIT, TREE = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, str(KIT / "lib"))
from claude_vm.fleet import overrides, paths, sealed, vaultkey

where = paths.home(TREE)
values = overrides.resolve(where, "pve")
key_file, key_command = overrides.vault_key(values)
vault = sealed.read(where, vaultkey.open(where, key_file=key_file, key_command=key_command))
entry = next(k for k in vault if "token" in k and "github" not in k)
secret = vault[entry].reveal()


def api(method, path, **p):
    c = ssl.create_default_context()
    c.check_hostname = False
    c.verify_mode = ssl.CERT_NONE
    r = urllib.request.Request(
        f"https://203.0.113.2:8006/api2/json/{path}",
        method=method,
        data=urllib.parse.urlencode(p).encode() if p else None,
        headers={"Authorization": f"PVEAPIToken=agent-warehouse@pve!aw={secret}"},
    )
    try:
        with urllib.request.urlopen(r, timeout=10, context=c) as a:
            return a.status, a.read().decode()[:400]
    except urllib.error.HTTPError as e:
        return e.code, (e.reason or "")[:200]


print("read:", api("GET", "pools?poolid=aw-fleet")[0])
print("write:", api("PUT", "pools", poolid="aw-fleet", comment="written by the token"))
