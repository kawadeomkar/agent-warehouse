"""X25's macOS half: pveum and pvesh as root runs them on the stand-in Proxmox host, over root SSH:
pveum25.py <cli folder> <kit> <name> <words...>. The unit kit's fake_pve_cli.py answers, and each change it took is
made in the fake's API too, so that the two are one host as a real one is. A token's secret is the API's."""

import json
import os
import ssl
import subprocess
import sys
import urllib.parse
import urllib.request

S, KIT, name, words = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:]
STATE = f"{S}/pve-state.json"
CLI = f"{KIT}/tests/molecule/fake_pve_cli.py"
SECRET = "unit-test-pve-secret"


def api(method, endpoint, **params):
    c = ssl.create_default_context()
    c.check_hostname = False
    c.verify_mode = ssl.CERT_NONE
    r = urllib.request.Request(
        f"https://127.0.0.1:8006/api2/json/{endpoint}",
        method=method,
        data=urllib.parse.urlencode(params).encode() if params else None,
        headers={"Authorization": f"PVEAPIToken=ansible@pve!ansible={SECRET}"},
    )
    try:
        with urllib.request.urlopen(r, timeout=10, context=c) as a:
            return json.loads(a.read() or b"{}").get("data")
    except Exception as e:
        with open(f"{S}/mirror.log", "a") as log:
            log.write(f"{method} {endpoint} {sorted(params)}: {e}\n")
        return None


def state(**changes):
    with open(STATE) as f:
        s = json.load(f)
    s.update(changes)
    with open(STATE + ".new", "w") as f:
        json.dump(s, f)
    os.replace(STATE + ".new", STATE)


def opts(ws):
    o, p, i = {}, [], 0
    while i < len(ws):
        if ws[i].startswith("--"):
            k = ws[i][2:]
            if i + 1 < len(ws) and not (k in ("append", "regenerate") and ws[i + 1].startswith("--")):
                o[k] = ws[i + 1]
                i += 2
            else:
                o[k] = "1"
                i += 1
        else:
            p.append(ws[i])
            i += 1
    return p, o


p, o = opts(words)
o.pop("output-format", None)
if name == "pvesh":  # the guests the API made since
    guests = api("GET", "cluster/resources?type=vm") or []
    keys = ("vmid", "name", "template", "tags", "pool")
    state(guests=[{k: g[k] for k in keys if k in g} | {"type": "qemu"} for g in guests])
secret = None
if name == "pveum" and p[:3] == ["user", "token", "add"]:
    d = api("POST", f"access/users/{p[3]}/token/{p[4]}", **o)
    secret = d and d["value"]
if name == "pveum" and p[:3] == ["user", "token", "modify"] and "regenerate" in o:
    d = api("PUT", f"access/users/{p[3]}/token/{p[4]}", regenerate=1)
    secret = d and d["value"]
if secret:
    state(next_secret=secret)
rc = subprocess.run([sys.executable, CLI, STATE, name, *words]).returncode
if rc == 0 and name == "pveum":
    if p[:2] == ["role", "add"]:
        api("POST", "access/roles", roleid=p[2], privs=o.get("privs", ""))
    if p[:2] == ["pool", "add"]:
        api("POST", "pools", poolid=p[2], **o)
    if p[:2] == ["pool", "modify"]:
        api("PUT", "pools", poolid=p[2], **o)
    if p[:2] == ["user", "add"]:
        api("POST", "access/users", userid=p[2])
    if p[:2] == ["acl", "modify"]:
        api("PUT", "access/acl", path=p[2], **o)
    if p[:2] == ["acl", "delete"]:
        api("PUT", "access/acl", path=p[2], delete=1, **o)
sys.exit(rc)
