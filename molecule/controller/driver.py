"""The controller scenario's driver: the controller's role on a container that boots systemd, through `docker exec`
(docs/architecture/testing.md §11.3, docs/architecture/engine/11-control.md §16.11).

prepare.yml runs `driver.py release <container>`: a release of this checkout among the control VM's releases, root's
alone (its lib/, its signers file, and an environment of this checkout's interpreter with the packages the add-on's
programs import), and the agents' bridge. side_effect.yml runs `driver.py stop` and `driver.py resume` around a run
that stops. verify.yml runs `driver.py verify <container>`: one line of JSON, the cases that failed among it, and exit 0
only where none did. It updates twice, each time to a release it signs in a repository there, which the
updater fetches and builds itself (uv's own from PyPI, the interpreter this checkout's), a job started at the first
switch refused as a busy controller, then once to one whose install adds a file, which the updater refuses; that
release is then installed as control's step 4 installs one, over the bootstrap account's SSH, and its install's file
written, which this checkout's install does not write, and run again it changes nothing. Over the same SSH, in
control's order, each stopped or refused and run again: the hand-over's store and tailnet (tailscale the stand-in of
tests/molecule/fake_tailscale.sh), then from the computer's own node over the tailnet, a network namespace behind the
control VM's tailscale0, the computer, the name, the passkeys and approvers (a browser's stood in at the page's socket,
for the computer and a phone), the saves, the import of a fleet this computer made with aw init and exported against a
fake Proxmox in the container, then the last step, after which the LAN's SSH is closed; between the import and the
last step the controller's own status read job runs on that fleet, under its unit as installed, and a computer's device
asks status of it through the bridge, then, on that fleet and again once it names an automation account, deploys a VM
there whole, which its job makes at the fake and configures (its system layer and the vendors' steps stood in), reaching
it by the fleet key as the one account that holds it, and naming the computer's editor line, and destroys it, each
login's account and key read from its sshd's own log; the controller's status reads inside the second, and its read
job's account is removed as the retire does. Then aw control itself runs whole on that fleet at a pseudo-terminal in the
computer's namespace, against the control VM as a new one but for its release (step 4 finds 0.0.3-scenario running and
changes nothing), and ends with the computer's fleet record and the pool's mark naming the controller. Its rebuild case
restores an export onto the control VM with the service's state folder never made, and the service starts on the store.
"""

from __future__ import annotations

import functools
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import sysconfig
import threading
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "lib"))

from claude_vm.control import bootstrap, install, names  # noqa: TID251
from claude_vm.control.client import jump as client_jump  # noqa: TID251
from claude_vm.control.client import state as client_state  # noqa: TID251
from claude_vm.control.job import units as job_units  # noqa: TID251
from claude_vm.control.keys.service import STATUS  # noqa: TID251
from claude_vm.control.service import api, jobs, keyfiles, push  # noqa: TID251
from claude_vm.control.service import store as service_store  # noqa: TID251
from claude_vm.control.updater import updater  # noqa: TID251
from claude_vm.engine import init_api
from claude_vm.runs import job as runs

RELEASE = "0.0.0-scenario"
NAME = "control.scenario.invalid"
BRIDGE = "agents0"
# the owner's interface side_effect.yml's runs name, which the loaded table must then hold
OWNER = "owner0"
# a drop-in sorting before the role's that sets a look-up program, which stops the role at its sshd assert
LOOK_UP = "/etc/ssh/sshd_config.d/00-scenario-look-up.conf"
# the push's signing key's credential as the converge and the idempotence stage left it, kept by driver.py stop
PUSH_KEPT = "/root/scenario-push.sha256"
# X10's F lists: what sshd -T -C says it applies to each account's connection, the drop-in's head to both
HEAD = (
    "passwordauthentication no",
    "kbdinteractiveauthentication no",
    f"clientaliveinterval {install.ALIVE[0]}",
    f"clientalivecountmax {install.ALIVE[1]}",
    "strictmodes yes",
)
APPLIED = {
    names.BRIDGE: (
        *HEAD,
        "authenticationmethods publickey",
        "disableforwarding yes",
        "permittty no",
        "permituserrc no",
        "exposeauthinfo yes",
        f"maxsessions {install.MAX_SESSIONS}",
    ),
    names.JUMP: (
        *HEAD,
        "authenticationmethods publickey",
        "allowtcpforwarding local",
        "allowstreamlocalforwarding no",
        "allowagentforwarding no",
        "x11forwarding no",
        "permittty no",
        "permituserrc no",
        "maxsessions 0",
    ),
}
# review 470's M4 and 517's M2: the one stop the polkit rule allows, and four it refuses
PROBE = names.JOB_UNIT.replace("@", "@scenarioprobe")
STOPS = (
    (names.SERVICE, "stop", PROBE, "allowed"),
    (names.SERVICE, "restart", PROBE, "refused"),
    (names.SERVICE, "stop", names.KEYS_UNIT, "refused"),
    (names.SERVICE, "stop", names.JOB_UNIT.replace("@", "@a.b"), "refused"),
    (names.JOB, "stop", PROBE, "refused"),
)
DEVICE = "scenario_phone"
# L46o: the computer that rebuilds onto the control VM, and its export's passphrase.
REBUILDER = "scenario_rebuilder"
REBUILD_PASSPHRASE = "a made up passphrase of the scenario's rebuild"
READ_IMPORTED = (
    "import sys\nfrom claude_vm.control import restore\n"
    "print(restore.setting(open(sys.argv[1], 'rb').read(), restore.IMPORTED))\n"
)
READ_FOLDER = (
    "import base64, json, sys\nfrom claude_vm.fleet import export, paths\n"
    "found = export.folder(paths.held(sys.argv[1]))\n"
    "print(json.dumps({name: base64.b64encode(data).decode() for name, data in sorted(found.items())}))\n"
)
KEY = "/root/scenario-key"
IMPORTED = (
    "claude_vm.cli.status_given",
    "claude_vm.control.handover",
    "claude_vm.control.install",
    "claude_vm.control.service.main",
    "claude_vm.control.service.page.app",
    "claude_vm.control.service.page.guard",
    "claude_vm.control.service.admission",
    "claude_vm.control.service.audit",
    "claude_vm.control.service.health",
    "claude_vm.control.service.holder",
    "claude_vm.control.service.jobs",
    "claude_vm.control.service.schedule",
    "claude_vm.control.service.starter",
    "claude_vm.control.service.store",
    "claude_vm.control.service.kick",
    "claude_vm.control.keys.main",
    "claude_vm.control.keys.service",
    "claude_vm.control.keys.relay",
    "claude_vm.control.job.main",
    "claude_vm.control.job.exit",
    "jinja2",
    "starlette.applications",
    "starlette.responses",
    "starlette.routing",
    "starlette.templating",
    "uvicorn.lifespan.on",
    "uvicorn.loops.asyncio",
    "uvicorn",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.lifespan.off",
    "certifi",
    "fido2.server",
    "fido2.webauthn",
    "pycdlib",
    "pyrage",
    "segno",
    "yaml",
)
# the same files tar the same bytes, so that a second run sees no change
SAME = ("--sort=name", "--mtime=@0", "--owner=0", "--group=0", "--numeric-owner")
LEFT_OUT = ("--exclude=__pycache__", "--exclude=test", "--exclude=idle_test", "--exclude=tkinter")
SOCKETS = {
    names.API_SOCKET: f"{names.ROOT} {names.API_CLIENTS} 660",
    names.PAGE_SOCKET: f"{names.ROOT} {names.ROOT} 600",
    names.JOB_SOCKET: f"{names.SERVICE} {names.SERVICE} 600",
    names.KEYS_SOCKET: f"{names.ROOT} {names.KEY_CLIENTS} 660",
    names.AGENT_SOCKET: f"{names.ROOT} {names.JOB} 660",
    names.UPDATER_SOCKET: f"{names.ROOT} {names.SERVICE} 660",
}
ASK = (
    "import json, socket, sys\n"
    "path, line = sys.argv[1], sys.argv[2]\n"
    "s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)\n"
    "s.settimeout(1200)\n"
    "s.connect(path)\n"
    "s.sendall(line.encode() + b'\\n')\n"
    "print(s.makefile('rb').readline(1 << 20).decode().strip())\n"
)
# L17a, L15a: two releases after the first, signed here by SIGNING under PRINCIPAL in ORIGIN, for the updater to fetch
LATER = ("0.0.1-scenario", "0.0.2-scenario")
REFUSED = "0.0.3-scenario"
ADDING = "/root/scenario-install-added.py"
ADDED_FILE = "/etc/agent-warehouse-scenario-added"
ADDED = (
    "\n\n_files = files\n\n\n"
    "def files(*given, **named):\n"
    f"    return (*_files(*given, **named), _file({ADDED_FILE!r}, 'added\\n'))\n"
)
# the computer's state folder step 4's ssh reads, standing on the container for the control VM's own
BOOTSTRAP = "/root/scenario-bootstrap"
SUDOERS = f"/etc/sudoers.d/90-{names.BOOTSTRAP}"
CLOUD_INIT_SUDOERS = "/etc/sudoers.d/90-cloud-init-users"
OTHER_SUDOER = "dev ALL=(ALL) NOPASSWD:ALL"
CLOUD_INIT_RULES = (
    "# Created by cloud-init v. 25.1 on Mon, 21 Dec 2026 09:00:00 +0000\n\n"
    f"# User rules for {names.BOOTSTRAP}\n{names.BOOTSTRAP} ALL=(ALL) NOPASSWD:ALL\n\n"
    f"# User rules for dev\n{OTHER_SUDOER}\n"
)
SIGNING = "/root/scenario-release"
ORIGIN = "/root/scenario-origin.git"
WORK = "/root/scenario-work"
WATCH = (
    "import asyncio, json, os, sys, time\n"
    "from pathlib import Path\n"
    "from claude_vm.control import names\n"
    "from claude_vm.control.service import api, jobs, starter\n"
    "job, stop = sys.argv[1], sys.argv[2]\n"
    "folder = Path(names.JOBS_STATE) / job\n"
    "jobs._made(folder, json.dumps({'method': 'scenario.switch', 'arguments': {}}).encode())\n"
    "before = os.readlink(names.CURRENT)\n"
    "while os.readlink(names.CURRENT) == before:\n"
    "    if os.path.exists(stop):\n"
    "        sys.exit(print('never switched'))\n"
    "    time.sleep(0.002)\n"
    "try:\n"
    "    asyncio.run(starter.Units().start(job, folder, 'scenario.switch', {}))\n"
    "    print('started')\n"
    "except (api.Refused, starter.NotStarted) as refused:\n"
    "    print(refused)\n"
)
SWITCH_JOB = "5c3a7e00d1f00d5c3a7e00d1f00d5c3a"
WATCHED = "/run/scenario-watched"
PRINCIPAL = "releases@scenario.invalid"
IDENTITY = "-c user.name=scenario -c user.email=scenario@scenario.invalid"
SSH = (
    "timeout 60 ssh -i {key} -o BatchMode=yes -o IdentitiesOnly=yes -o StrictHostKeyChecking=no "
    '-o UserKnownHostsFile=/dev/null -o LogLevel=ERROR {account}@127.0.0.1 api </dev/null; echo "exit=$?"'
)


def docker(
    container: str, *argv: str, user: str = "root", given: bytes | None = None, check: bool = True, seconds: int = 600
) -> str:
    """argv run on container as user, given on its standard input: what it printed, stripped."""
    asked = ["docker", "exec", *(["-i"] if given is not None else []), "-u", user, container, *argv]
    done = subprocess.run(asked, input=given, capture_output=True, timeout=seconds, check=False)
    if check and done.returncode != 0:
        raise SystemExit(f"{' '.join(argv)} ended with {done.returncode}: {done.stderr.decode(errors='replace')}")
    return done.stdout.decode(errors="replace").strip()


def sh(container: str, line: str, user: str = "root") -> str:
    return docker(container, "sh", "-c", line, user=user, check=False)


def copied(container: str, source: Path, target: str, entries: list[str]) -> bool:
    """entries of source copied into target on container, root's, where the copy there is not of the same bytes."""
    packed = subprocess.run(["tar", "-C", str(source), *LEFT_OUT, *SAME, "-cf", "-", *entries], capture_output=True)
    if packed.returncode != 0:
        raise SystemExit(f"tar of {source} ended with {packed.returncode}: {packed.stderr.decode(errors='replace')}")
    digest = hashlib.sha256(packed.stdout).hexdigest()
    mark = f"{target}/.scenario-{hashlib.sha256(' '.join(entries).encode()).hexdigest()[:16]}"
    if docker(container, "cat", mark, check=False) == digest:
        return False
    docker(container, "mkdir", "-p", target)
    docker(container, "tar", "-C", target, "--no-same-owner", "-xf", "-", given=packed.stdout)
    docker(container, "sh", "-c", f"cat > {mark}", given=digest.encode())
    return True


def found() -> Path | None:
    """The folder of uv's own CPython of this interpreter's version, by its real path, whose name is uv's key for it;
    None where uv has none."""
    version = f"{sys.version_info.major}.{sys.version_info.minor}"
    asked = ["uv", "python", "find", "--no-config", "--managed-python", "--system", "--no-python-downloads", version]
    done = subprocess.run(asked, capture_output=True, text=True, timeout=60, check=False)
    return Path(done.stdout.strip()).resolve().parents[1] if done.returncode == 0 and done.stdout.strip() else None


@functools.cache
def standalone() -> Path:
    """found's folder, uv's own CPython installed first where uv has none: a build that carries its own libraries, so
    that it runs in the container, where this interpreter, built against this computer's, may not."""
    if found() is None:
        version = f"{sys.version_info.major}.{sys.version_info.minor}"
        asked = ["uv", "python", "install", "--no-config", version]
        done = subprocess.run(asked, capture_output=True, text=True, timeout=600, check=False)
        if done.returncode != 0:
            raise SystemExit(f"uv python install {version} ended with {done.returncode}: {done.stderr}")
    folder = found()
    if folder is None:
        raise SystemExit("uv has no CPython of its own of this interpreter's version, even after its install")
    return folder


def _site_entries() -> list[str]:
    """The entries of this environment's site-packages that the add-on's programs load, at their start or where a
    function imports one (tests/unit/test_control_updater.py's guard)."""
    site = Path(sysconfig.get_path("purelib"))
    script = (
        "import importlib, json, sys\n"
        f"sys.path.insert(0, {str(REPO / 'lib')!r})\n"
        f"for name in {list(IMPORTED)!r}: importlib.import_module(name)\n"
        "print(json.dumps(sorted({getattr(m, '__file__', None) or '' for m in list(sys.modules.values())})))\n"
    )
    done = subprocess.run([sys.executable, "-I", "-c", script], capture_output=True, text=True, timeout=120)
    if done.returncode != 0:
        raise SystemExit(f"the add-on's modules did not import here: {done.stderr}")
    found = set()
    for file in json.loads(done.stdout):
        path = Path(file)
        if file and site in path.parents:
            found.add(path.relative_to(site).parts[0])
    return sorted(found)


def release(container: str) -> dict[str, object]:
    folder = install.release_folder(RELEASE)
    environment = f"{folder}/{updater.ENVIRONMENT}"
    changed = [copied(container, standalone(), environment, ["."])]
    python = install.python(RELEASE)
    docker(container, "sh", "-c", f"[ -e {python} ] || ln -s python3 {python}")
    there = docker(container, python, "-I", "-c", "import sysconfig; print(sysconfig.get_path('purelib'))")
    site = Path(sysconfig.get_path("purelib"))
    changed.append(copied(container, site, there, _site_entries()))
    changed.append(copied(container, REPO / "lib", f"{folder}/lib", ["claude_vm"]))
    changed.append(copied(container, REPO, folder, [names.SIGNERS_NAME]))
    docker(container, "chmod", "-R", "go-w", folder)
    if sh(container, f"ip link show {BRIDGE} >/dev/null 2>&1 && echo there") != "there":
        docker(container, "ip", "link", "add", BRIDGE, "type", "bridge")
        changed.append(True)
    return {"changed": any(changed)}


def _stat(container: str, path: str) -> str:
    return sh(container, f"stat -c '%U %G %a' {shlex.quote(path)} 2>&1")


def _ask(container: str, path: str, request: dict[str, object], user: str) -> dict[str, object]:
    asked = ("python3", "-I", "-c", ASK, path, json.dumps(request))
    said = docker(container, *asked, user=user, check=False, seconds=1300)
    try:
        answer = json.loads(said.splitlines()[-1]) if said else {}
    except ValueError:
        return {"unread": said}
    return answer if isinstance(answer, dict) else {"unread": said}


def _wait(container: str, line: str, wanted: str, tries: int = 60) -> str:
    said = ""
    for _ in range(tries):
        said = sh(container, line)
        if said == wanted:
            break
        time.sleep(0.5)
    return said


def accounts(container: str, failed: list[str]) -> None:
    for account in install.accounts():
        entry = sh(container, f"getent passwd {account['name']}").split(":")
        if len(entry) != 7 or entry[5] != account["home"] or entry[6] != account["shell"]:
            failed.append(f"the account {account['name']}: {entry}")
        member = set(sh(container, f"id -nG {account['name']}").split())
        if member != {account["group"], *account["groups"]}:
            failed.append(f"{account['name']}'s groups: {sorted(member)}")


def _given(container: str) -> dict[str, object]:
    """The inputs of install.plan the last run of the role gave, as names.INPUTS keeps them for the updater (L17b)."""
    codename = sh(container, ". /etc/os-release && echo $VERSION_CODENAME")
    given = {"name": NAME, "agents": BRIDGE, "owner": OWNER, "listen": []}
    return {**given, "distribution": "Ubuntu", "codename": codename, "machine": sh(container, "uname -m"), "own": False}


def owned(container: str, failed: list[str]) -> None:
    for folder in install.folders():
        found = _stat(container, folder["path"])
        if found != f"{folder['owner']} {folder['group']} {int(folder['mode'], 8):o}":
            failed.append(f"the folder {folder['path']}: {found}")
    for each in (*install.tree(RELEASE), *install.files(BRIDGE, OWNER), install.inputs(**_given(container))):
        found = _stat(container, each["path"])
        if found != f"{names.ROOT} {names.ROOT} {int(each['mode'], 8):o}":
            failed.append(f"the file {each['path']}: {found}")
    if (kept := json.loads(docker(container, "cat", names.INPUTS))) != _given(container):
        failed.append(f"{names.INPUTS} holds {kept}, not the inputs the role was given")
    writable = sh(container, f"find {names.TREE} -perm /022 -o ! -user {names.ROOT}")
    if writable:
        failed.append(f"the tree's entries another account could write: {writable}")
    for unit, text in install.units(RELEASE, NAME, int(sh(container, "systemctl --version").split()[1])).items():
        if docker(container, "cat", f"{install.SYSTEM_UNITS}/{unit}", check=False) != text.strip():
            failed.append(f"the unit {unit} is not install.py's")
    if sh(container, f"sysctl -n net.ipv4.conf.{BRIDGE}.arp_ignore") != "1":
        failed.append("the agents' bridge answers ARP for another interface's address")


def running(container: str, failed: list[str]) -> None:
    for unit in (*install.STARTED, names.SSH_AGENT_UNIT):
        if (state := sh(container, f"systemctl is-active {unit}")) != "active":
            failed.append(f"{unit} is {state}")
    for path, wanted in SOCKETS.items():
        if (found := _stat(container, path)) != wanted:
            failed.append(f"the socket {path}: {found}")
    loaded = docker(container, "nft", "list", "table", "inet", names.TABLE, check=False)
    if loaded == "":
        failed.append("the firewall's table is not loaded")
    elif f'"{OWNER}"' not in loaded:
        failed.append(f"the loaded table is the converge's: {OWNER}, named by the side effect's runs, is not in it")
    if sh(container, "systemctl is-enabled nftables.service") == "enabled":
        failed.append("nftables.service is enabled")
    bound = sh(container, f"systemctl show {names.JOBS_SLICE} -p MemoryMax --value")
    if bound != str(job_units.SLICE_MEMORY_MIB << 20):
        failed.append(f"{names.JOBS_SLICE} is bounded at {bound!r}, not {job_units.SLICE_MEMORY_MIB} MiB")
    if (policy := sh(container, f"systemctl show {PROBE} -p OOMPolicy --value")) != "kill":
        failed.append(f"a job's unit takes OOMPolicy={policy}, not kill")


def current(container: str, failed: list[str]) -> None:
    """Review 523's M1: systemd holding each unit's text as written, each release service started after its unit's
    write, though the side effect's last run wrote none of them."""
    loaded = [unit for unit in names.UNITS if "@." not in unit]
    said = sh(container, f"systemctl show --property=NeedDaemonReload --value {' '.join(loaded)}")
    held = [line for line in said.splitlines() if line]
    if (older := [unit for unit, said in zip(loaded, held, strict=False) if said != "no"]) or len(held) != len(loaded):
        failed.append(f"systemd holds an older text of {older or held}")
    for unit in install.RESTARTED:
        read = f"systemctl show {unit} --timestamp=unix --property=ExecMainStartTimestamp --value"
        started = sh(container, read).removeprefix("@")
        written = sh(container, f"stat -c %Y {install.SYSTEM_UNITS}/{unit}")
        if not (started.isdigit() and written.isdigit() and int(started) >= int(written)):
            failed.append(f"{unit} runs a process started at {started!r}, before its unit's write at {written}")


def pushes(container: str, failed: list[str]) -> None:
    """Open point 17 (L43's round 5), the last case: the push's signing key the role made, root's at 0600, the same
    after the side effect's two runs, a P-256 key under its name sealed to the host's key, which the service's unit
    imports and, restarted once /run is shared as systemd shares a machine's (in a container it does not, and a unit's
    credentials go into a mount no one sees), holds and reads, saying no word of a missing key."""
    if (found := _stat(container, names.PUSH_CREDENTIAL)) != f"{names.ROOT} {names.ROOT} 600":
        failed.append(f"the push's signing key: {found}")
    if sh(container, f"sha256sum --quiet -c {PUSH_KEPT} && echo same") != "same":
        failed.append("a run of the role replaced the push's signing key")
    named = f"--name={names.PUSH_CREDENTIAL_NAME}"
    opened = docker(container, "systemd-creds", "decrypt", named, names.PUSH_CREDENTIAL, check=False)
    try:
        push.loaded(opened.encode())
    except push.Unfit as error:
        failed.append(f"the push's credential holds no P-256 key: {error}")
    imported = sh(container, f"systemctl show {names.SERVICE_UNIT} -p ImportCredential --value")
    if names.PUSH_CREDENTIAL_NAME not in imported.split():
        failed.append(f"{names.SERVICE_UNIT} imports {imported!r}, not the push's signing key")
    sh(container, f"mount --make-rshared /run && systemctl restart {names.SERVICE_UNIT}")
    _wait(container, f"systemctl is-active {names.SERVICE_UNIT}", "active", 20)
    held = f"/run/credentials/{names.SERVICE_UNIT}/{names.PUSH_CREDENTIAL_NAME}"
    if sh(container, f"test -s {held} && echo held") != "held":
        failed.append(f"the running service holds no push key at {held}")
    run = sh(container, f"systemctl show {names.SERVICE_UNIT} -p InvocationID --value")
    said = sh(container, f"journalctl _SYSTEMD_INVOCATION_ID={run} -o cat --no-pager | grep -c 'no push is made'")
    if said != "0":
        failed.append(f"the service said it makes no push {said} times")


def stop(container: str) -> dict[str, object]:
    """Review 523's M1, before the run that stops: the release services each running; sshd holding a drop-in of the
    release before, without the bridge's block; a drop-in sorting first that sets a look-up program, so that the role's
    run naming the owner's interface stops at its sshd assert after writing its files."""
    sh(container, f"systemctl start {' '.join(install.RESTARTED)}")
    sh(container, f"sha256sum {names.PUSH_CREDENTIAL} > {PUSH_KEPT}")
    text = install.drop_in()
    before = text[: text.index(f"Match User {names.BRIDGE}\n")] + text[text.index(f"Match User {names.JUMP}\n") :]
    docker(container, "sh", "-c", f"cat > {names.SSHD_DROP_IN}", given=before.encode())
    docker(container, "systemctl", "restart", "ssh.service")
    look_up = b"AuthorizedKeysCommand /bin/true\nAuthorizedKeysCommandUser nobody\n"
    docker(container, "sh", "-c", f"cat > {LOOK_UP}", given=look_up)
    return {"changed": True}


def resume(container: str) -> dict[str, object]:
    """Review 523's M1, after the stop: the look-up program's drop-in removed, as the assert's message says; each unit
    file and the ARP setting as a stop after their writes leaves them, the files newer than what systemd and the
    services hold, the bridge's setting not applied. The stop must have left the table it wrote unloaded."""
    loaded = docker(container, "nft", "list", "table", "inet", names.TABLE, check=False)
    if f'"{OWNER}"' in loaded or f'"{OWNER}"' not in docker(container, "cat", names.FIREWALL):
        raise SystemExit(f"the stopped run did not leave {OWNER}'s table written and unloaded")
    docker(container, "rm", LOOK_UP)
    docker(container, "touch", *(f"{install.SYSTEM_UNITS}/{unit}" for unit in names.UNITS))
    docker(container, "sysctl", "-q", "-w", f"net.ipv4.conf.{BRIDGE}.arp_ignore=0")
    return {"changed": True}


def bridge(container: str, failed: list[str]) -> dict[str, object]:
    """The service's key-files request answered from the tree, sshd admitting the key from the file written, and
    refusing it once the file is rewritten without it."""
    sh(container, f"[ -e {KEY} ] || ssh-keygen -q -t ed25519 -N '' -f {KEY}")
    public = " ".join(docker(container, "cat", f"{KEY}.pub").split()[:2])
    lines = {names.JUMP_AUTHORIZED_KEYS: [], names.AUTHORIZED_KEYS: [keyfiles.bridge_line(DEVICE, public)]}
    written = _ask(container, names.UPDATER_SOCKET, {"request": updater.KEYS, "files": lines}, names.SERVICE)
    if written.get("ok") is not True:
        failed.append(f"the updater's key-files answer: {written}")
    for path, account in updater.KEY_FILES.items():
        if (found := _stat(container, path)) != f"{names.ROOT} {account} 640":
            failed.append(f"the key file {path}: {found}")
    admitted = sh(container, SSH.format(key=KEY, account=names.BRIDGE) + " 2>&1")
    if "exit=0" not in admitted.splitlines() or not any(_rpc(line) for line in admitted.splitlines()):
        failed.append(f"the bridge's forced program did not answer the service's JSON-RPC line: {admitted}")
    refused = _ask(
        container,
        names.UPDATER_SOCKET,
        {"request": updater.KEYS, "files": {**lines, **{names.AUTHORIZED_KEYS: []}}},
        names.ROOT,
    )
    if refused.get("ok") is not False:
        failed.append(f"the updater answered root, which is not the service's account: {refused}")
    emptied = {path: [] for path in lines}
    revoked = _ask(container, names.UPDATER_SOCKET, {"request": updater.KEYS, "files": emptied}, names.SERVICE)
    after = sh(container, SSH.format(key=KEY, account=names.BRIDGE) + " 2>&1")
    if revoked.get("ok") is not True or "exit=255" not in after:
        failed.append(f"sshd still admitted a revoked key: {revoked} {after}")
    return {"admitted": admitted, "revoked": after}


# L31: a machine in a network namespace of its own behind a veth, reached through the jump by the editors' own ssh
CONTROLLER = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
MACHINE_IDENTITY = "agent-warehouse-4f1c0000-0000-4000-8000-0000000000aa"
MACHINE = client_jump.Machine("scenario-vm", "192.0.2.20", "scenario", MACHINE_IDENTITY, "")
HOP = f"{client_jump.PREFIX}{CONTROLLER}"
NAMESPACE = "scenario-machine"
CLIENT = "scenario-client"
CLIENT_HOME = f"/home/{CLIENT}"
# L35b: a second address of the machine's, so that an editor's line can lose one and keep the other
SECOND = "192.0.2.21"
MACHINE_SSHD = (
    f"ListenAddress {MACHINE.address}:22\nListenAddress {SECOND}:22\nHostKey /etc/ssh/scenario-machine-host\n"
    "PidFile /run/scenario-machine.pid\n"
    "AuthorizedKeysFile /etc/ssh/scenario-machine-keys\nPasswordAuthentication no\nKbdInteractiveAuthentication no\n"
)
# the client's own connections to the machine refused, so only the jump's sshd, as aw-jump, reaches it
UNDIALLED = (
    "table inet scenario_machine {\n  chain output {\n    type filter hook output priority filter; policy accept;\n"
    f'    meta skuid "{CLIENT}" ip daddr {MACHINE.address} tcp dport 22 reject with tcp reset\n  }}\n}}\n'
)
CLIENT_STATE = f"{CLIENT_HOME}/state"
WRITE = """
import asyncio, json, sys
from pathlib import Path
from claude_vm.control.client import jump, state
from claude_vm.engine import aliases
from claude_vm.runs import job as jobs
from claude_vm.runs import rundir

given = json.loads(sys.argv[1])
home, folder = Path(given["home"]), Path(given["state"])
held = state.Controller(*given["controller"], folder / state.FOLDER)
files = aliases.Files.of({"HOME": str(home)}, folder)
(folder / "jobs").mkdir(mode=0o700, exist_ok=True)
made = jobs.create(folder / "jobs", "deploy", "deploy", "scenario", [], {"kind": "terminal"}, True)
rundir.make(made)
try:
    rules = aliases.Rules(origin="scenario", environ={"HOME": str(home), "PATH": "/usr/bin:/bin"})
    done = asyncio.run(jump.write(made, files, held, [jump.Machine(*given["machine"])], rules))
finally:
    rundir.remove(made)
    jobs.drop(made)
read = {"config": files.config, "user": files.user, "known_hosts": files.known_hosts}
print(json.dumps({"written": done.written, "include": done.include, **{k: v.read_text() for k, v in read.items()}}))
"""
REACHED = "echo reached $(id -un) $SSH_CONNECTION"
SOCKET = "/tmp/scenario-zed-socket"
EDITORS = {
    "vscode": f"printf '%s\\n' '{REACHED}' | timeout 60 ssh -T -D 41001 {MACHINE.name} bash",
    "vscode-local-server": (
        f"printf '%s\\n' '{REACHED}' | timeout 60 ssh -v -T -D 41002 -o ConnectTimeout=15 {MACHINE.name}"
    ),
    "zed": (
        f"timeout 30 ssh -G {MACHINE.name} >/dev/null && {{ timeout 60 ssh -N -o ControlPersist=no -o ControlMaster=yes"
        f" -o ControlPath={SOCKET} -o ConnectTimeout=10 {MACHINE.name} & master=$!;"
        f" for i in $(seq 100); do [ -S {SOCKET} ] && break; sleep 0.2; done;"
        f" timeout 60 ssh -o ControlMaster=no -o ControlPath={SOCKET} -T -o LogLevel=ERROR {MACHINE.name} '{REACHED}';"
        f" timeout 30 ssh -o ControlPath={SOCKET} -O check {MACHINE.name} 2>&1; kill $master; }}"
    ),
}


def _machine(container: str, public: str) -> None:
    """The machine: its own network namespace behind a veth, its sshd at MACHINE's address taking the editor's key for
    its account, the client's account beside it."""
    for account in (MACHINE.user, CLIENT):
        sh(container, f"id {account} >/dev/null 2>&1 || useradd -m -p '*' -s /bin/bash {account}")
    if sh(container, f"ip netns list | grep -qw {NAMESPACE} && echo there") != "there":
        for line in (
            f"ip netns add {NAMESPACE}",
            f"ip link add mach0 type veth peer name mach1 && ip link set mach1 netns {NAMESPACE}",
            "ip addr add 192.0.2.1/24 dev mach0 && ip link set mach0 up",
            f"ip netns exec {NAMESPACE} sh -c 'ip addr add {MACHINE.address}/24 dev mach1 && ip link set mach1 up'",
        ):
            docker(container, "sh", "-c", line)
    docker(container, "ip", "netns", "exec", NAMESPACE, "ip", "addr", "replace", f"{SECOND}/24", "dev", "mach1")
    docker(container, "nft", "-f", "-", given=UNDIALLED.encode())
    docker(container, "sh", "-c", "cat > /etc/ssh/scenario-machine.conf", given=MACHINE_SSHD.encode())
    docker(container, "sh", "-c", "cat > /etc/ssh/scenario-machine-keys", given=f"{public}\n".encode())
    host = "/etc/ssh/scenario-machine-host"
    sh(container, f"[ -e {host} ] || ssh-keygen -q -t ed25519 -N '' -f {host}")
    sh(container, "mkdir -p /run/sshd; [ -e /run/scenario-machine.pid ] && kill $(cat /run/scenario-machine.pid)")
    docker(container, "ip", "netns", "exec", NAMESPACE, "/usr/sbin/sshd", "-f", "/etc/ssh/scenario-machine.conf")


def _client(container: str, key: str) -> dict[str, object]:
    """The client's state folder, then jump.write run in it as the client by the release's own python, with the machine
    as the controller tells of it: what it wrote."""
    held = client_state.Controller(CONTROLLER, "127.0.0.1", "scenario_laptop", Path(CLIENT_STATE) / client_state.FOLDER)
    controller_key = " ".join(docker(container, "cat", "/etc/ssh/ssh_host_ed25519_key.pub").split()[:2])
    machine_key = " ".join(docker(container, "cat", "/etc/ssh/scenario-machine-host.pub").split()[:2])
    sh(container, f"rm -rf {CLIENT_HOME}/.ssh {CLIENT_STATE}", CLIENT)
    for path, body in ((held.editor_key, docker(container, "cat", key) + "\n"),
                       (held.known_hosts, f"{CONTROLLER} {controller_key}\n")):  # fmt: skip
        sh(container, f"mkdir -p -m 700 {path.parent}", CLIENT)
        docker(container, "sh", "-c", f"cat > {path} && chmod 600 {path}", given=body.encode(), user=CLIENT)
    given = {
        "home": CLIENT_HOME,
        "state": CLIENT_STATE,
        "controller": [held.controller, held.address, held.device],
        "machine": list(MACHINE._replace(host_key=machine_key)),
    }
    said = docker(container, install.python(RELEASE), "-I", "-c", WRITE, json.dumps(given), user=CLIENT)
    return {**json.loads(said), "machine_key": machine_key}


def jump(container: str, failed: list[str]) -> dict[str, object]:
    """L31: the jump's key line written by the updater; VS Code's and Zed's own ssh reaching the machine through the
    alias the client writes; the jump refusing a session and every other destination."""
    key = "/root/scenario-editor"
    sh(container, f"[ -e {key} ] || ssh-keygen -q -t ed25519 -N '' -f {key}")
    public = " ".join(docker(container, "cat", f"{key}.pub").split()[:2])
    _machine(container, public)
    wrote = _client(container, key)
    filed = f"{MACHINE.identity} {wrote['machine_key']}\n"
    if wrote["written"] != [MACHINE.name] or wrote["include"] != "added" or wrote["known_hosts"] != filed:
        failed.append(f"jump.write at the client: {wrote}")
    lines = {names.JUMP_AUTHORIZED_KEYS: [keyfiles.jump_line(public, [MACHINE.address])], names.AUTHORIZED_KEYS: []}
    written = _ask(container, names.UPDATER_SOCKET, {"request": updater.KEYS, "files": lines}, names.SERVICE)
    if written.get("ok") is not True:
        failed.append(f"the updater's key-files answer for the jump: {written}")
    said: dict[str, object] = {"config": str(wrote["config"]).splitlines(), "user": wrote["user"]}
    home = f"export HOME={CLIENT_HOME}; cd; "
    for editor, line in EDITORS.items():
        found = sh(container, f"{home}{line} 2>/tmp/scenario-{editor}.err; echo exit=$?", CLIENT)
        said[editor] = found.splitlines()
        reached = f"reached {MACHINE.user} 192.0.2.1 " in found and f" {MACHINE.address} 22" in found
        if not reached or (editor == "zed" and "Master running" not in found):
            failed.append(f"{editor}'s own ssh did not reach the machine through the jump: {found}")
    refused = {
        "the machine dialled": f"timeout 30 ssh -o ProxyJump=none {MACHINE.name} 'echo session' </dev/null",
        "a session": f"timeout 30 ssh {HOP} 'echo session' </dev/null",
        "another port": f"timeout 30 ssh -W {MACHINE.address}:80 {HOP} </dev/null",
        "another host": f"timeout 30 ssh -W 127.0.0.1:22 {HOP} </dev/null",
    }
    for what, line in refused.items():
        found = sh(container, f"{home}{line} 2>&1; echo exit=$?", CLIENT)
        said[what] = found.splitlines()
        if "exit=0" in found.splitlines() or "session" in found.splitlines() or "SSH-2.0" in found:
            failed.append(f"the jump let {what} through: {found}")
        elif what == "the machine dialled" and "Connection refused" not in found:
            failed.append(f"the client's own connection to the machine was not refused by its rule: {found}")
        elif what != "the machine dialled" and "open failed" not in found and "prohibited" not in found:
            failed.append(f"the jump's refusal of {what} was not the server's: {found}")
    forward = f"timeout 30 ssh -W {MACHINE.address}:22 {HOP} </dev/null 2>/dev/null | head -c 8"
    opened = sh(container, f"{home}{forward}", CLIENT)
    if opened != "SSH-2.0-":
        failed.append(f"the jump did not forward to the machine's port 22: {opened}")
    emptied = {path: [] for path in lines}
    _ask(container, names.UPDATER_SOCKET, {"request": updater.KEYS, "files": emptied}, names.SERVICE)
    return said


# L35b: one forward through the jump held open, the ssh's own pid and its session's group each in a file, its output
# the machine's banner once the forward is open
HELD = "/run/scenario-forward-{name}"
FORWARD = (
    "echo $$ >{held}.group; sleep 300 | sh -c 'echo $$ >{held}.pid; exec ssh -i {key} -o BatchMode=yes "
    "-o IdentitiesOnly=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR "
    f"-W {{address}}:22 {names.JUMP}@127.0.0.1' >{{held}}.out 2>&1"
)
EDITOR_ONE, EDITOR_TWO = "/root/scenario-editor", "/root/scenario-editor-two"
# what ssh -W says where the jump's sshd refuses the forward's channel
SERVER_REFUSALS = ("open failed", "prohibited", "stdio forwarding failed")


def _forward(container: str, name: str, key: str, address: str) -> str:
    """A forward through the jump to address's port 22, logged in with key and held open: the machine's banner once
    it is in its output, "ended" once its ssh has ended, or its output after 30 s."""
    held = HELD.format(name=name)
    sh(container, f"rm -f {held}.out {held}.pid {held}.group")
    line = FORWARD.format(held=held, key=key, address=address)
    subprocess.run(["docker", "exec", "-d", container, "setsid", "sh", "-c", line], check=True, timeout=60)
    ended = f"[ -s {held}.pid ] && ! kill -0 $(cat {held}.pid) 2>/dev/null && echo ended"
    found = ""
    for _ in range(60):
        found = sh(container, f"head -c 8 {held}.out 2>/dev/null; {ended}")
        if found.startswith("SSH-2.0-") or found.endswith("ended"):
            break
        time.sleep(0.5)
    return found[:8] if found.startswith("SSH-2.0-") else "ended" if found.endswith("ended") else found


def _open(container: str, name: str, tries: int = 60) -> str:
    """Whether a held forward's ssh still runs: open or gone, looked at until gone, tries times at most."""
    held = HELD.format(name=name)
    return _wait(container, f"kill -0 $(cat {held}.pid) 2>/dev/null && echo open || echo gone", "gone", tries)


def _keyed(container: str, lines: list[str]) -> dict[str, object]:
    files = {names.JUMP_AUTHORIZED_KEYS: lines, names.AUTHORIZED_KEYS: []}
    return _ask(container, names.UPDATER_SOCKET, {"request": updater.KEYS, "files": files}, names.SERVICE)


def ends(container: str, failed: list[str]) -> dict[str, object]:
    """L35b: a rewrite that takes a machine from an editor's line ends each of its forwards through the jump, by their
    own pids, and its forward to the machine it keeps opens again while the one dropped is refused; a revoke ends the
    one left, and its next login fails; another editor's forward to the same machine is kept until its own revoke."""
    sh(container, f"[ -e {EDITOR_TWO} ] || ssh-keygen -q -t ed25519 -N '' -f {EDITOR_TWO}")
    public = {key: " ".join(docker(container, "cat", f"{key}.pub").split()[:2]) for key in (EDITOR_ONE, EDITOR_TWO)}
    one, two = (keyfiles.fingerprint(public[key]) for key in (EDITOR_ONE, EDITOR_TWO))
    kept = keyfiles.jump_line(public[EDITOR_TWO], [MACHINE.address])
    both = keyfiles.jump_line(public[EDITOR_ONE], [MACHINE.address, SECOND])
    said: dict[str, object] = {"written": _keyed(container, [both, kept])}
    opened = {
        "one-first": _forward(container, "one-first", EDITOR_ONE, MACHINE.address),
        "one-second": _forward(container, "one-second", EDITOR_ONE, SECOND),
        "two-first": _forward(container, "two-first", EDITOR_TWO, MACHINE.address),
    }
    if set(opened.values()) != {"SSH-2.0-"}:
        failed.append(f"a forward through the jump did not open: {opened}")
    said["narrowed"] = _keyed(container, [keyfiles.jump_line(public[EDITOR_ONE], [SECOND]), kept])
    narrowed = {name: _open(container, name) for name in ("one-first", "one-second")}
    narrowed["two-first"] = _open(container, "two-first", 1)
    counted = (said["narrowed"].get("unread"), said["narrowed"].get("missed"))
    if said["narrowed"].get("ended") != {one: 2} or counted != (0, 0):
        failed.append(f"the narrowing's answer did not say the editor's two sessions ended: {said['narrowed']}")
    if narrowed != {"one-first": "gone", "one-second": "gone", "two-first": "open"}:
        failed.append(f"a narrowing did not end the editor's forwards alone: {narrowed}")
    again = _forward(container, "one-again", EDITOR_ONE, SECOND)
    dropped = _forward(container, "one-dropped", EDITOR_ONE, MACHINE.address)
    refused = sh(container, f"cat {HELD.format(name='one-dropped')}.out")
    if again != "SSH-2.0-" or dropped != "ended" or not any(said in refused for said in SERVER_REFUSALS):
        failed.append(f"after the narrowing the machine kept did not open or the one dropped did: {again} {refused}")
    said["revoked"] = _keyed(container, [kept])
    revoked = {"one-again": _open(container, "one-again"), "two-first": _open(container, "two-first", 1)}
    login = _forward(container, "one-revoked", EDITOR_ONE, SECOND)
    denied = sh(container, f"cat {HELD.format(name='one-revoked')}.out")
    if said["revoked"].get("ended") != {one: 1} or revoked != {"one-again": "gone", "two-first": "open"}:
        failed.append(f"a revoke did not end the editor's forward alone: {said['revoked']} {revoked}")
    if login != "ended" or "Permission denied" not in denied:
        failed.append(f"a revoked editor logged in at the jump: {login} {denied}")
    said["emptied"] = _keyed(container, [])
    if said["emptied"].get("ended") != {two: 1} or _open(container, "two-first") != "gone":
        failed.append(f"the last editor's revoke did not end its forward: {said['emptied']}")
    for name in (*opened, "one-again", "one-dropped", "one-revoked"):
        sh(container, f"kill -- -$(cat {HELD.format(name=name)}.group) 2>/dev/null")
    return said


def _rpc(line: str) -> bool:
    try:
        said = json.loads(line)
    except ValueError:
        return False
    return isinstance(said, dict) and said.get("jsonrpc") == "2.0"


def sshd(container: str, failed: list[str]) -> None:
    """What sshd applies to the bridge's and the jump's connections, as X10's F lists have it."""
    for account, wanted in APPLIED.items():
        read = f"/usr/sbin/sshd -T -C user={account},host=controller,addr=127.0.0.1"
        applied = set(sh(container, read).splitlines())
        if missing := sorted(set(wanted) - applied):
            failed.append(f"sshd applies to {account} without {missing}")


def refusals(container: str, failed: list[str]) -> None:
    """The polkit rule's one stop and its four refusals; a job's account writing neither the key holder's state nor the
    jobs' folder; the updater refusing a check from a tree another account can write."""
    for user, verb, unit, wanted in STOPS:
        said = sh(container, f"systemctl --no-ask-password {verb} {unit} 2>&1; echo exit=$?", user)
        if "authentication required" in said or "Access denied" in said:
            found = "refused"
        else:
            found = "allowed" if said.endswith("exit=0") else said
        if found != wanted:
            failed.append(f"polkit: {verb} {unit} as {user}: {found}")
    for folder in (names.KEYS_STATE, names.JOBS_STATE):
        said = sh(container, f"touch {folder}/scenario 2>/dev/null && echo wrote || echo refused", names.JOB)
        if said != "refused":
            failed.append(f"{names.JOB} wrote into {folder}")
    loose = f"{names.TREE}/claude_vm/control/service"
    sh(container, f"chmod g+w {loose}")
    try:
        emptied = {path: [] for path in updater.KEY_FILES}
        answer = _ask(container, names.UPDATER_SOCKET, {"request": updater.KEYS, "files": emptied}, names.SERVICE)
    finally:
        sh(container, f"chmod g-w {loose}")
    if answer.get("ok") is not False:
        failed.append(f"the updater read its check from a tree its group could write: {answer}")


def services(container: str, failed: list[str]) -> dict[str, object]:
    """The key holder answering the service's account, the kick answered by the service, and a service killed past its
    start limit, its sockets failed, brought back by the kick."""
    status = _ask(container, names.KEYS_SOCKET, {"jsonrpc": "2.0", "id": 1, "method": STATUS}, names.SERVICE)
    if "result" not in status:
        failed.append(f"the key holder's status: {status}")
    if sh(container, f"systemctl start {names.KICK_UNIT} && echo kicked") != "kicked":
        failed.append(f"the kick: {sh(container, f'journalctl -u {names.KICK_UNIT} -o cat --no-pager | tail -5')}")
    killed = 0
    for _ in range(12):
        if sh(container, f"systemctl show {names.API_SOCKET_UNIT} -p Result --value") == "service-start-limit-hit":
            break
        _wait(container, f"systemctl is-active {names.SERVICE_UNIT}", "active", 20)
        sh(container, f"systemctl kill -s KILL {names.SERVICE_UNIT}")
        killed += 1
        time.sleep(0.3)
    limited = sh(container, f"systemctl is-active {names.API_SOCKET_UNIT}")
    if limited == "active":
        failed.append(f"the service's sockets outlived its start limit, killed {killed} times")
    sh(container, f"systemctl start {names.KICK_UNIT}")
    back = _wait(container, f"systemctl is-active {names.API_SOCKET_UNIT} {names.SERVICE_UNIT} | sort -u", "active")
    if back != "active":
        failed.append(f"the kick did not bring the service back: {back}")
    return {"killed": killed, "limited": limited}


# L18k: control's hand-over steps, sent over the bootstrap account's SSH as bootstrap.handed sends them, for a fleet the
# computer's aw init made and exported against a fake Proxmox in the container (tests/molecule/fake_pve_api.py), which
# the controller's own status read job then reads, its version read back
LAPTOP = "scenario_laptop"
HOST = "scenario-host"
PVE = "/root/scenario-pve"
PVE_UNIT = "scenario-pve"
PVE_PORT = 8006
PVE_SECRET = "a-made-up-token-secret-of-the-scenario-s-fake-proxmox"
PVE_VERSION = "9.2.21"
ADMIN = "admin@pve"
ADMIN_PASSWORD = "a made up administrator password of the scenario"
NODE = "pve"
POOL = "aw-fleet"
ROLE = "AgentWarehouse"
USER = "agent-warehouse@pve"
TOKEN = "aw"
STORAGE = "local-lvm"
LAN = "vmbr0"
STORE_PASSPHRASE = "a made up passphrase of the scenario's key holder"
EXPORT_PASSPHRASE = "a made up passphrase of the scenario's export"
REFUSING_SSH = '#!/bin/sh\necho "ssh: connect to host port 22: Connection refused" >&2\nexit 255\n'
DEVICE_ROW = (
    "import base64, hashlib, sqlite3, sys, time\n"
    "from claude_vm.control.service import store\n"
    "name, key, put, due = sys.argv[1], sys.argv[2], sys.argv[3] == 'put', sys.argv[4]\n"
    "blob = base64.b64decode(key.split()[1])\n"
    "found = 'SHA256:' + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip('=')\n"
    "with sqlite3.connect(store.PATH, timeout=30) as connection:\n"
    "    if put:\n"
    "        connection.execute(\n"
    "            'INSERT INTO devices (name, kind, public_key, fingerprint, added_at) VALUES (?, ?, ?, ?, ?)',\n"
    "            (name, 'computer', key, found, int(time.time())),\n"
    "        )\n"
    "        connection.execute('UPDATE schedules SET due_at = ? WHERE name = ?', (int(time.time()), due))\n"
    "    else:\n"
    "        connection.execute('UPDATE devices SET revoked_at = ? WHERE name = ?', (int(time.time()), name))\n"
    "        connection.execute('DELETE FROM schedules WHERE job IS NULL')\n"
)
# what of the release's site-packages could stand a module in at its start: each path file, and a sitecustomize or
# usercustomize the interpreter would find
HOOKS = (
    "import importlib.util, json, pathlib, sysconfig\n"
    "site = pathlib.Path(sysconfig.get_path('purelib'))\n"
    "paths = sorted(each.name for each in site.glob('*.pth'))\n"
    "found = [name for name in ('sitecustomize', 'usercustomize') if importlib.util.find_spec(name)]\n"
    "print(json.dumps({'paths': paths, 'customize': found}))\n"
)
SESSION = (
    "import json, subprocess, sys, time\n"
    "key, account, tries = sys.argv[1], sys.argv[2], int(sys.argv[3])\n"
    "argv = ['timeout', '400', 'ssh', '-T', '-i', key, '-o', 'BatchMode=yes', '-o', 'IdentitiesOnly=yes',\n"
    "        '-o', 'StrictHostKeyChecking=no', '-o', 'UserKnownHostsFile=/dev/null', '-o', 'LogLevel=ERROR',\n"
    "        f'{account}@127.0.0.1', 'api']\n"
    "child = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)\n"
    "said = {}\n\n\n"
    "def asking(ident, method, params):\n"
    "    child.stdin.write(json.dumps({'jsonrpc': '2.0', 'id': ident, 'method': method, 'params': params}) + '\\n')\n"
    "    child.stdin.flush()\n"
    "    for line in child.stdout:\n"
    "        found = json.loads(line)\n"
    "        if found.get('id') == ident:\n"
    "            return found\n"
    "    return {}\n\n\n"
    "said['hello'] = asking(1, 'hello', {})\n"
    "for ident in range(2, 2 + tries):\n"
    "    said['shown'] = asking(ident, 'status', {})\n"
    "    if (said['shown'].get('result') or {}).get('read_job'):\n"
    "        break\n"
    "    time.sleep(1)\n"
    "child.stdin.close()\n"
    "child.wait(timeout=30)\n"
    "print(json.dumps(said))\n"
)

# L18l: the tailnet's stand-ins (TAILSCALE runs tests/molecule/fake_tailscale.sh on TAILNET_STATE, or on a copy in a
# private /tmp for an account that cannot write there, as the service's guard is) and the computer's node, in a network
# namespace of its own behind a veth that is the control VM's tailscale0; a phone's node in whois beside it
TAILSCALE = "/usr/local/bin/tailscale"
FAKE_TAILSCALE = "/usr/local/lib/scenario-tailscale.sh"
TAILNET_STATE = "/var/lib/scenario-tailscale"
TAILSCALE_RUN = (
    "#!/bin/sh\n"
    f"seed={TAILNET_STATE}\n"
    f'if [ -w "$seed" ]; then TS_FAKE_DIR=$seed exec {FAKE_TAILSCALE} "$@"; fi\n'
    'copy=$(mktemp -d) && cp -R "$seed/." "$copy" || exit 1\n'
    f'TS_FAKE_DIR=$copy {FAKE_TAILSCALE} "$@"\n'
    'said=$?\nrm -rf "$copy"\nexit "$said"\n'
)
COMPUTER_NS = "scenario-computer"
TAILNET_HOST = "scenario-control"
SUFFIX = "tail-scenario.ts.net"
FULL = f"{TAILNET_HOST}.{SUFFIX}"
TAILNET_IP = "100.101.102.103"
COMPUTER_IP = "100.101.102.104"
PHONE_IP = "100.101.102.105"
CONTROL_NODE = "nScenarioControl1"
COMPUTER_NODE = "nScenarioDesk1"
PHONE_NODE = "nScenarioPhone1"
PERSON = "person@scenario.invalid"
COMPUTER = "scenariodesk"
COMPUTER_KEY = "/root/scenario-computer"
TAGGED_KEY = "tskey-auth-kTaggedScenarioOnly-000000000000"
EXPIRED_KEY = "tskey-auth-kExpiredScenarioOnly-000000000000"
# an address no interface of the control VM holds, which the updater refuses to hand over at
UNHELD_ADDRESS = "192.0.2.254"
# usermod refusing, as with its lock held, first on root's PATH for the last step's one stop
USERMOD = "/usr/local/sbin/usermod"
LOCKED_USERMOD = '#!/bin/sh\necho "usermod: cannot lock /etc/passwd; try again later." >&2\nexit 1\n'
BANNER_MOST = 5
BANNER = (
    "import socket, sys\n"
    "with socket.create_connection((sys.argv[1], 22), timeout=5) as opened:\n"
    "    print(opened.recv(8).decode(errors='replace'))\n"
)
DEVICES = (
    "import json, sqlite3, sys\n"
    "with sqlite3.connect(sys.argv[1], timeout=30) as connection:\n"
    "    print(json.dumps([row[0] for row in connection.execute('SELECT name FROM devices ORDER BY id')]))\n"
)
# a browser and its passkey stood in, behind Serve: each request at the page's socket with the headers Serve forwards
# and a browser sends, the passkeys P-256 keys of their own (test_control_approvals.py's Soft); the computer's part
# enrols its passkey by the first link, its key and session kept in PAGE_KEPT for the phone's part, which adds a phone
# on the page, approves it with that passkey, and joins and enrols it from the phone's node; the approve part signs an
# approval with that passkey (L59d's destroys), its signature counter one more each time
PAGE_KEPT = "/root/scenario-page.json"
PAGE = (
    "import base64, hashlib, http.client, json, os, re, socket, sys\n"
    "from cryptography.hazmat.primitives import hashes, serialization\n"
    "from cryptography.hazmat.primitives.asymmetric import ec\n"
    "from fido2.cose import ES256\n"
    "from fido2.webauthn import AttestationObject, AttestedCredentialData, AuthenticatorData\n"
    "part, given = sys.argv[1], json.loads(sys.argv[2])\n"
    "name, origin = given['name'], 'https://' + given['name']\n"
    "flags = AuthenticatorData.FLAG.UP | AuthenticatorData.FLAG.UV\n"
    "cookies, said = {}, {}\n\n\n"
    "def b64(data):\n"
    "    return base64.urlsafe_b64encode(data).rstrip(b'=').decode()\n\n\n"
    "class Unix(http.client.HTTPConnection):\n"
    "    def connect(self):\n"
    "        self.sock = socket.socket(socket.AF_UNIX)\n"
    "        self.sock.settimeout(60)\n"
    "        self.sock.connect(given['socket'])\n\n\n"
    "def asked(where, at, body, host=name):\n"
    "    headers = {'Host': host, 'X-Forwarded-For': at, 'X-Forwarded-Host': host, 'Origin': origin}\n"
    "    headers |= {'Sec-Fetch-Site': 'same-origin', 'Content-Type': 'application/json'}\n"
    "    headers |= {'Cookie': cookies[at]} if at in cookies else {}\n"
    "    connection = Unix('localhost', timeout=60)\n"
    "    connection.request('POST', where, json.dumps(body).encode(), headers)\n"
    "    answer = connection.getresponse()\n"
    "    text = answer.read().decode(errors='replace')\n"
    "    made = re.match(r'(__Host-aw=[A-Za-z0-9_-]+);', answer.getheader('set-cookie') or '')\n"
    "    if made:\n"
    "        cookies[at] = made.group(1)\n"
    "    connection.close()\n"
    "    try:\n"
    "        return answer.status, json.loads(text)\n"
    "    except ValueError:\n"
    "        return answer.status, {'unread': text[:300]}\n\n\n"
    "class Soft:\n"
    "    def __init__(self, key=None, credential=None):\n"
    "        self.key = key or ec.generate_private_key(ec.SECP256R1())\n"
    "        self.credential = credential or os.urandom(32)\n\n"
    "    def client(self, kind, challenge):\n"
    "        said = {'type': kind, 'challenge': challenge, 'origin': origin, 'crossOrigin': False}\n"
    "        return json.dumps(said).encode()\n\n"
    "    def ids(self):\n"
    "        return {'id': b64(self.credential), 'rawId': b64(self.credential), 'type': 'public-key'}\n\n"
    "    def registered(self, options):\n"
    "        client = self.client('webauthn.create', options['challenge'])\n"
    "        cose = ES256.from_cryptography_key(self.key.public_key())\n"
    "        data = bytes(AttestedCredentialData.create(bytes(16), self.credential, cose))\n"
    "        rp = hashlib.sha256(name.encode()).digest()\n"
    "        made = AuthenticatorData.create(rp, flags | AuthenticatorData.FLAG.AT, 0, data)\n"
    "        attested = bytes(AttestationObject.create('none', made, {}))\n"
    "        body = {'clientDataJSON': b64(client), 'attestationObject': b64(attested)}\n"
    "        return json.dumps({**self.ids(), 'response': body, 'clientExtensionResults': {}})\n\n"
    "    def asserted(self, challenge, counter):\n"
    "        client = self.client('webauthn.get', challenge)\n"
    "        data = bytes(AuthenticatorData.create(hashlib.sha256(name.encode()).digest(), flags, counter))\n"
    "        signature = self.key.sign(data + hashlib.sha256(client).digest(), ec.ECDSA(hashes.SHA256()))\n"
    "        body = {'clientDataJSON': b64(client), 'authenticatorData': b64(data), 'signature': b64(signature)}\n"
    "        return json.dumps({**self.ids(), 'response': body, 'clientExtensionResults': {}})\n\n\n"
    "def enrolled(soft, token, at):\n"
    "    status, opened = asked('/enrol/begin', at, {'link': token})\n"
    "    begun = opened.get('result') or {}\n"
    "    if status != 200 or 'publicKey' not in begun:\n"
    "        return status, opened, None\n"
    "    response = soft.registered(begun['publicKey'])\n"
    "    made = {'link': token, 'registration': begun['registration'], 'response': response}\n"
    "    status, done = asked('/enrol/done', at, made)\n"
    "    return status, done, begun.get('code')\n\n\n"
    "try:\n"
    "    if part == 'computer':\n"
    "        computer = Soft()\n"
    "        linked = {'link': given['token']}\n"
    "        said['other host'] = asked('/enrol/begin', given['computer'], linked, given['other'])[0]\n"
    "        status, done, said['code'] = enrolled(computer, given['token'], given['computer'])\n"
    "        said['computer enrolled'] = status == 200 and 'result' in done and given['computer'] in cookies\n"
    "        said['computer said'] = done\n"
    "        pem = computer.key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,\n"
    "                                         serialization.NoEncryption()).decode()\n"
    "        kept = {'key': pem, 'credential': b64(computer.credential), 'cookie': cookies.get(given['computer'])}\n"
    "        with open(os.open(given['kept'], os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as file:\n"
    "            json.dump(kept, file)\n"
    "    elif part == 'approve':\n"
    "        with open(given['kept']) as file:\n"
    "            kept = json.load(file)\n"
    "        kept['count'] = kept.get('count', 1) + 1\n"
    "        with open(given['kept'], 'w') as file:\n"
    "            json.dump(kept, file)\n"
    "        cookies[given['computer']] = kept['cookie']\n"
    "        key = serialization.load_pem_private_key(kept['key'].encode(), None)\n"
    "        computer = Soft(key, base64.urlsafe_b64decode(kept['credential'] + '=='))\n"
    "        approval = given['approval']\n"
    "        shown = asked('/call/approval.get', given['computer'], {'approval': approval})[1].get('result') or {}\n"
    "        response = computer.asserted(shown['publicKey']['challenge'], kept['count'])\n"
    "        approve = {'approval': approval, 'response': response}\n"
    "        signed = asked('/call/approval.approve', given['computer'], approve)\n"
    "        said['approved'] = (signed[1].get('result') or {}).get('state')\n"
    "        said['job'] = (signed[1].get('result') or {}).get('id')\n"
    "        said['approve said'] = [shown.get('reason'), signed]\n"
    "    else:\n"
    "        with open(given['kept']) as file:\n"
    "            kept = json.load(file)\n"
    "        cookies[given['computer']] = kept['cookie']\n"
    "        key = serialization.load_pem_private_key(kept['key'].encode(), None)\n"
    "        computer = Soft(key, base64.urlsafe_b64decode(kept['credential'] + '=='))\n"
    "        add = {'kind': 'phone', 'request_id': 'p1'}\n"
    "        first = asked('/call/device.add', given['computer'], add)[1]\n"
    "        approval = ((first.get('error') or {}).get('data') or {}).get('approval')\n"
    "        shown = asked('/call/approval.get', given['computer'], {'approval': approval})[1].get('result') or {}\n"
    "        response = computer.asserted(shown['publicKey']['challenge'], 1)\n"
    "        approve = {'approval': approval, 'response': response}\n"
    "        signed = asked('/call/approval.approve', given['computer'], approve)\n"
    "        said['approved'] = (signed[1].get('result') or {}).get('state')\n"
    "        minted = asked('/call/device.add', given['computer'], add)[1].get('result') or {}\n"
    "        said['phone device'] = minted.get('device')\n"
    "        handle, _, token = str(minted.get('link')).removeprefix(origin + '/join/').partition('/#')\n"
    "        opened = asked(f'/join/{handle}/open', given['phone'], {'link': token})[1]\n"
    "        used = opened.get('result') or {}\n"
    "        said['joined device'] = used.get('device')\n"
    "        enrol = str(used.get('link')).removeprefix(origin + '/enrol#')\n"
    "        status, done, code = enrolled(Soft(), enrol, given['phone'])\n"
    "        said['phone enrolled'] = status == 200 and 'result' in done and code == minted.get('code')\n"
    "        said['phone said'] = [first, signed, minted, opened, done]\n"
    "except Exception as error:\n"
    "    said['error'] = repr(error)\n"
    "print(json.dumps(said))\n"
)

# L18m: the Proxmox host a machine of its own, PVE_NS behind a veth from the container, reached at the container's
# address by the driver's own NAT
PVE_NS = "scenario-pve"
PVE_VETH = "scenariopve"
PVE_LINK = ("198.51.100.1", "198.51.100.2")
NAT = "scenario_pve"
IMAGE = "3f9a0c1e7b2d4a58" * 4
# L18m: aw control itself, from a checkout of this one at CHECKOUT laid as an installed release (its release.json, an
# https repository, and the signers file the scenario's releases are signed for), in the computer's namespace
CHECKOUT = "/root/scenario-checkout"
REPOSITORY = "https://releases.scenario.invalid/agent-warehouse.git"
PAGE_FILE = "/root/scenario-page.py"
COMPUTER_BIN = "/root/scenario-computer-bin"
COMPUTER_STATUS = json.dumps(
    {"BackendState": "Running", "Self": {"ID": COMPUTER_NODE, "UserID": 1}, "User": {"1": {"LoginName": PERSON}}}
)
# the computer's own address on the LAN, no tailnet node's: its namespace dials the control VM's LAN address from it
COMPUTER_LAN = "203.0.113.10"
BOOTED = "12.34 - Tue, 22 Dec 2026 12:00:00 +0000 - v. 25.1\n"
# the questions control asks, in its order: (the words that end each, its name, the answer typed, how often at most)
ANSWERS = (
    (init_api.ADMINISTRATOR.label, "administrator", ADMIN, 3),
    (init_api.PASSWORD.label, "password", ADMIN_PASSWORD, 3),
    ("Make it? (yes/no)", "made", "yes", 1),
    (bootstrap.EXPORT_ASK, "export", EXPORT_PASSPHRASE, 1),
    (bootstrap.EXPORT_AGAIN, "export again", EXPORT_PASSPHRASE, 1),
    (bootstrap.PASSPHRASE, "passphrase", STORE_PASSPHRASE, 1),
    (bootstrap.AGAIN, "passphrase again", STORE_PASSPHRASE, 1),
    (bootstrap.HTTPS_ASKED.rpartition(". ")[2], "https", "yes", 1),
    (bootstrap.TAILNET_KEY, "tailnet key", TAGGED_KEY, 1),
    (bootstrap.LINK_ASKED, "link", "yes", 1),
    (bootstrap.RECOVERY_ASKED, "recovery", "yes", 1),
)
ASKED = [name for _, name, _, _ in ANSWERS]
ASKED[ASKED.index("link") + 1 : ASKED.index("link") + 1] = ["phone"]
# a person at control's terminal, a pseudo-terminal of WHOLE's own: each question answered once its words have stood
# 0.3 s, the latest asked first; at the passkey's link PAGE's computer part enrols it by the link shown, and once
# control asks for the second approver its phone part adds the phone: control's exit, the questions answered in order,
# PAGE's answers, the code the link's page is to show, and the end of what control said
WHOLE = r"""
import codecs, fcntl, json, os, pty, re, select, signal, struct, subprocess, sys, termios, threading, time
given = json.loads(sys.argv[1])
pid, fd = pty.fork()
if pid == 0:
    fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack('HHHH', 60, 400, 0, 0))
    os.chdir(given['cwd'])
    os.execve(given['argv'][0], given['argv'], given['env'])
escapes = re.compile(r'\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[()][0-9A-Za-z]|\x1b[=>78]')
answers = [(' '.join(marker.split()), name, answer, most) for marker, name, answer, most in given['answers']]
decoder = codecs.getincrementaldecoder('utf-8')(errors='replace')
raw, flat, at, asked, pages, counted, phone, pending, host = '', '', 0, [], {}, {}, None, None, None
deadline, timed = time.monotonic() + given['most'], False


def paged(part, token=''):
    run = [given['python'], '-I', given['page'], part, json.dumps({**given['page_given'], 'token': token})]
    done = subprocess.run(run, capture_output=True, text=True, timeout=600)
    lines = done.stdout.strip().splitlines()
    pages[part] = json.loads(lines[-1]) if lines else {'error': done.stderr[-600:]}


while True:
    if time.monotonic() > deadline:
        timed = True
        os.kill(pid, signal.SIGTERM)
        break
    try:
        chunk = os.read(fd, 65536) if select.select([fd], [], [], 0.1)[0] else None
    except OSError:
        break
    if chunk == b'':
        break
    if chunk:
        raw += decoder.decode(chunk)
        flat = ' '.join(escapes.sub('', raw).split())
    if phone is None and given['second'] in flat:
        phone = threading.Thread(target=paged, args=('phone',))
        phone.start()
        asked.append('phone')
    tail = flat[at:]
    found = [(tail.rfind(mark), name, answer) for mark, name, answer, most in answers if counted.get(name, 0) < most]
    found = max((each for each in found if each[0] >= 0), default=None)
    if found is None or pending is None or pending[0] != found[:2]:
        pending = None if found is None else (found[:2], time.monotonic())
        continue
    if time.monotonic() - pending[1] < 0.3:
        continue
    _, name, answer = found
    if name == 'link':
        link = re.search(r'https://([A-Za-z0-9.-]+)/enrol#([A-Za-z0-9_-]+)', tail)
        given['page_given']['name'] = host = link.group(1) if link else given['page_given']['name']
        paged('computer', link.group(2) if link else '')
        if not pages['computer'].get('computer enrolled'):
            os.kill(pid, signal.SIGTERM)
            break
    os.write(fd, (answer + '\n').encode())
    counted[name] = counted.get(name, 0) + 1
    asked.append(name)
    at, pending = len(flat), None
_, status = os.waitpid(pid, 0)
if phone is not None:
    phone.join(timeout=600)
code = re.search(r'shows the code (.+?), and enrol', flat)
said = {'exit': os.waitstatus_to_exitcode(status), 'timed out': timed, 'asked': asked, 'pages': pages, 'host': host}
print(json.dumps({**said, 'code': code.group(1) if code else None, 'said': flat[-3000:]}))
"""


def _json(text: str) -> dict[str, object]:
    try:
        found = json.loads(text) if text else {}
    except ValueError:
        return {"unread": text}
    return found if isinstance(found, dict) else {"unread": text}


def _restarted(container: str) -> str:
    sockets = f"{names.API_SOCKET_UNIT} {names.PAGE_SOCKET_UNIT}"
    sh(container, f"systemctl reset-failed {names.SERVICE_UNIT} {sockets}; systemctl restart {names.SERVICE_UNIT}")
    return _wait(container, f"systemctl is-active {names.SERVICE_UNIT}", "active")


def _current_python() -> str:
    return f"{names.CURRENT}/{updater.ENVIRONMENT}/bin/python"


def _pve(base: str, method: str, endpoint: str, **params: object) -> dict[str, Any]:
    """One request to the fake Proxmox at base, as a test's fixture makes one (tests/unit/harness.py's _pve)."""
    import ssl
    import urllib.parse
    import urllib.request

    request = urllib.request.Request(
        f"{base}/api2/json/{endpoint}",
        data=urllib.parse.urlencode(params).encode() if params else None,
        method=method,
        headers={"Authorization": f"PVEAPIToken=ansible@pve!ansible={PVE_SECRET}"},
    )
    unverified = ssl.create_default_context()
    unverified.check_hostname = False
    unverified.verify_mode = ssl.CERT_NONE
    with urllib.request.urlopen(request, timeout=10, context=unverified) as answer:
        return json.loads(answer.read() or b"{}")


def _hosted(container: str, address: str) -> None:
    """The Proxmox host a machine apart from the control VM: PVE_NS behind a veth, which address's PVE_PORT reaches by
    a NAT of the driver's own (NAT, in prerouting for this machine and the computer's namespace, in output for the
    controller's own reads), so that no load of the controller's firewall, which drops what it does not take, comes
    between them; the container forwarding."""
    here, there = PVE_LINK
    for line in (
        f"ip netns add {PVE_NS}",
        f"ip link add {PVE_VETH} type veth peer name {PVE_VETH}p && ip link set {PVE_VETH}p netns {PVE_NS}",
        f"ip addr add {here}/30 dev {PVE_VETH} && ip link set {PVE_VETH} up",
        f"ip netns exec {PVE_NS} sh -c 'ip link set lo up && ip addr add {there}/30 dev {PVE_VETH}p"
        f" && ip link set {PVE_VETH}p up && ip route add default via {here}'",
        "sysctl -q -w net.ipv4.ip_forward=1",
    ):
        docker(container, "sh", "-c", line)
    rule = f"ip daddr {address} tcp dport {PVE_PORT} dnat to {there}"
    table = (
        f"table ip {NAT} {{\n"
        f"  chain prerouting {{ type nat hook prerouting priority dstnat; {rule}; }}\n"
        f"  chain output {{ type nat hook output priority -100; {rule}; }}\n"
        "}\n"
    )
    docker(container, "nft", "-f", "-", given=table.encode())


def _unhosted(container: str) -> None:
    sh(container, f"systemctl stop {PVE_UNIT}; rm -rf {PVE}; nft delete table ip {NAT}; ip netns del {PVE_NS}")


def _proxmox(container: str, address: str, scratch: Path) -> tuple[str, dict[str, Any]]:
    """The fake Proxmox started in container as a transient unit in PVE_NS (_hosted), on PVE_PORT of every address,
    serving a node certificate of tests/unit/pki.py's that names address, with the engine's pool, role, user and token,
    and an administrator, as harness.fake_fleet's engine makes them: its base URL and the certificates. The fake reads
    the engine's table of privileges from the lib/ two folders above it, so it is laid out as the checkout lays it out,
    that module and its packages' files alone beside it."""
    sys.path.insert(0, str(REPO / "tests" / "unit"))
    from pki import proxmox_pki

    from claude_vm.pve import privileges

    (scratch / "pki").mkdir()
    pki = proxmox_pki(scratch / "pki", key_usage=True, address=address)
    laid = ("tests/molecule/fake_pve_api.py", "tests/molecule/fake_pve_cli.py", "lib/claude_vm/__init__.py")
    laid += ("lib/claude_vm/pve/__init__.py", "lib/claude_vm/pve/privileges.py")
    docker(container, "mkdir", "-p", f"{PVE}/state", f"{PVE}/tests/molecule", f"{PVE}/lib/claude_vm/pve")
    files = {"cert.pem": Path(pki["cert"]).read_bytes(), "key.pem": Path(pki["key"]).read_bytes()}
    for name, data in files.items() | {(path, (REPO / path).read_bytes()) for path in laid}:
        docker(container, "sh", "-c", f"cat > {PVE}/{name}", given=data)
    fake = f"{PVE}/{laid[0]}"
    served = (fake, str(PVE_PORT), f"{PVE}/cert.pem", f"{PVE}/key.pem", f"{PVE}/state", PVE_SECRET)
    _hosted(container, address)
    unit = (f"--unit={PVE_UNIT}", "--collect", f"--property=NetworkNamespacePath=/run/netns/{PVE_NS}")
    docker(container, "systemd-run", *unit, _current_python(), "-I", *served)
    base = f"https://{address}:{PVE_PORT}"
    for _ in range(240):
        try:
            _pve(base, "GET", "version")
            break
        except OSError:
            time.sleep(0.5)
    _pve(base, "PUT", "fake/version", version=PVE_VERSION)
    _pve(base, "PUT", "fake/administrator", userid=ADMIN, password=ADMIN_PASSWORD)
    _pve(base, "POST", "pools", poolid=POOL, comment="the scenario's fleet")
    _pve(base, "POST", "access/roles", roleid=ROLE, privs=",".join(sorted(privileges.needed("pool"))))
    _pve(base, "POST", "access/users", userid=USER)
    made = _pve(base, "POST", f"access/users/{USER}/token/{TOKEN}", privsep=1)["data"]
    _pve(base, "PUT", "access/acl", path=f"/pool/{POOL}", roles=ROLE, users=USER, tokens=f"{USER}!{TOKEN}")
    return base, {**pki, "secret": made["value"]}


def _environ(scratch: Path) -> dict[str, str]:
    """A computer of the scenario's own at scratch: its fleet's home, its HOME and XDG folders, and an ssh first on its
    PATH that reaches no host, so that init's root SSH never answers (tests/unit/fleet_fixture.py's refusing_ssh)."""
    from claude_vm.fleet import paths

    folders = _homes(scratch)
    for folder in (*folders.values(), scratch / "bin"):
        folder.mkdir(mode=0o700, exist_ok=True)
    (scratch / "bin" / "ssh").write_text(REFUSING_SSH)
    (scratch / "bin" / "ssh").chmod(0o755)
    environ = {key: value for key, value in os.environ.items() if key != paths.VARIABLE}
    environ |= {name: str(folder) for name, folder in folders.items()}
    environ |= {paths.VARIABLE: str(scratch / "fleet"), "PATH": f"{scratch / 'bin'}:{os.environ['PATH']}"}
    environ |= {"BROWSER": "/bin/false", "GIT_CONFIG_NOSYSTEM": "1"}
    return environ


def _homes(scratch: Path) -> dict[str, Path]:
    """The computer's HOME and XDG folders at scratch."""
    folders = {name: scratch / name.lower() for name in ("HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_DATA_HOME")}
    return folders | {"XDG_CACHE_HOME": scratch / "cache", "XDG_RUNTIME_DIR": scratch / "runtime"}


def _fleet(container: str, address: str, scratch: Path) -> dict[str, Any]:
    """A fleet made as a person makes one (tests/unit/fleet_fixture.py's initialised): host.yml's port, token and
    address and the route pinned direct, written before aw init runs with no prompt against the fake, its storage,
    bridge, node and pool set where init left them unset; the export, sealed with EXPORT_PASSPHRASE as control writes
    it, the host's read-only token as control makes it (outside.audit_token), and the pool's mark naming a control VM's
    ID, as control's names it."""
    from claude_vm import trust
    from claude_vm.fleet import export, hosts, mark, overrides, paths, record, vaultkey
    from claude_vm.pve import access, outside, pin
    from claude_vm.secret import Secret

    base, pki = _proxmox(container, address, scratch)
    fleet = record.new_id()
    _pve(base, "PUT", "pools", poolid=POOL, comment=mark.Mark(fleet, mark.NONE).line)
    environ = _environ(scratch)
    home = paths.home(REPO, environ)
    layout = hosts.Layout(home, environ)
    fields = {"address": address, "api_port": PVE_PORT, "token_user": USER, "token_id": TOKEN}
    hosts.write(layout, HOST, layout.state(HOST).digest, change=lambda raw: raw.update(fields))
    client = overrides.read(home, None, environ=environ).client.digest
    overrides.set(home, "vm_ssh_route", "direct", HOST, client, environ=environ)
    secret = scratch / "token-secret"
    secret.write_text(f"{pki['secret']}\n")
    secret.chmod(0o600)
    asked = [sys.executable, "-I", str(REPO / "tools" / "aw"), "init", "--no-prompt", "--host", HOST]
    asked += ["--token-secret-file", str(secret)]
    asked += ["--certificate", trust.pem_fingerprint(pki["node"]), "--storage", STORAGE, "--bridge", LAN]
    done = subprocess.run(asked, cwd=home.root, env=environ, capture_output=True, text=True, timeout=600, check=False)
    if done.returncode not in (0, 1):
        raise SystemExit(f"aw init ended with {done.returncode}: {done.stdout[-1500:]} {done.stderr[-1500:]}")
    for setting, value in (("proxmox_node", NODE), ("proxmox_storage", STORAGE), ("proxmox_bridge", LAN)):
        own = overrides.read(home, HOST, environ=environ).host
        if own is None or own.settings.get(setting) in (None, ""):
            digest = own.digest if own is not None else overrides.MISSING
            overrides.set(home, setting, value, HOST, digest, environ=environ)
    own = overrides.read(home, HOST, environ=environ).host
    overrides.set(home, "proxmox_pool", POOL, HOST, own.digest if own else overrides.MISSING, environ=environ)
    _templated(base, overrides.resolve(home, HOST, environ=environ))
    key = vaultkey.open(home, key_file=None, key_command=(), environ=environ, terminal=False)
    target = scratch / "export.age"
    export.write(home, key, target, passphrase=Secret(EXPORT_PASSPHRASE), environ=environ)
    admin = access.login(base, pin.kept(pki["ca"]), ADMIN, Secret(ADMIN_PASSWORD))
    try:
        audit = outside.audit_token(admin, USER, TOKEN)
    finally:
        admin.close()
    controller = record.new_id()
    _pve(base, "PUT", "pools", poolid=POOL, comment=mark.Mark(fleet, controller).line)
    exported = target.read_bytes()
    found = {"fleet": fleet, "secret": pki["secret"], "audit": audit.reveal(), "export": exported}
    return found | {"controller": controller}


def _templated(base: str, settings: dict[str, Any]) -> None:
    """The fake's base template as this engine's build leaves it, its record in its notes and a member of the pool
    (test_aw_engine_template.py's built), so that control's template stage finds it usable and clones it."""
    from claude_vm import proxmox
    from claude_vm.engine import template
    from claude_vm.engine.record import Record
    from claude_vm.pve import record as block

    vmid = int(str(settings["proxmox_template_vmid"].value))
    config = _pve(base, "GET", f"nodes/{NODE}/qemu/{vmid}/config")["data"]
    url = str(settings["proxmox_template_image_url"].value)
    uuid, packages = proxmox.smbios_uuid(config), ("qemu-guest-agent",)
    made = Record(kind="template", uuid=uuid, build=template.BUILD, image=IMAGE, image_url=url, packages=packages)
    notes = block.render(config.get("description", ""), made.fields())
    _pve(base, "PUT", f"nodes/{NODE}/qemu/{vmid}/config", description=notes)
    _pve(base, "PUT", "pools", poolid=POOL, vms=str(vmid))


def _step(
    container: str, address: str, step: str, request: dict[str, object], tail: bytes = b"", at: str | None = None
) -> dict[str, Any]:
    """One step of the hand-over sent over the bootstrap account's SSH as bootstrap.handed sends it, from the computer's
    state folder installs made, over the LAN at address, or with at from the computer's network namespace over the
    tailnet at that address, as control's steps after the tailnet's go: its answer, else what ssh said and its exit."""
    from claude_vm.control import handover, rebuilt  # noqa: TID251

    remote = shlex.join([*bootstrap.HANDOVER, step]) + (f" {handover.PEER}" if step == handover.COMPUTER else "")
    asked = ["docker", "exec", "-i", "-u", "root", container, *(["ip", "netns", "exec", COMPUTER_NS] if at else [])]
    asked += bootstrap.argv(Path(BOOTSTRAP), address, None, bootstrap.SSH, remote, at=at)
    done = subprocess.run(asked, input=rebuilt.line(request, tail), capture_output=True, timeout=1800, check=False)
    found = bootstrap.answered(done.stdout)
    if found is not None:
        return found
    return {"exit": done.returncode, "error": done.stderr.decode(errors="replace").strip()[-600:]}


def _stored(fleet: dict[str, Any]) -> dict[str, object]:
    """The store's request as control sends it: STORE_PASSPHRASE, no machine slot, and the host's two tokens."""
    from claude_vm.control.keys import store as keys_store  # noqa: TID251
    from claude_vm.fleet.secrets import entry

    secrets = {entry("token", host=HOST): fleet["secret"], f"{keys_store.AUDIT_TOKEN}@{HOST}": fleet["audit"]}
    return {"passphrase": STORE_PASSPHRASE, "machine": False, "secrets": secrets}


def _opening(container: str, address: str, request: dict[str, object], at: str | None = None) -> dict[str, Any]:
    """The store's step sent until the key holder takes a passphrase again: it takes none for a second after one that
    failed (handover.WAITS), and none it is too busy to try (handover.BUSY, a loaded lane), so a step so answered is
    sent again after a short pause, five times at most."""
    from claude_vm.control import handover  # noqa: TID251

    said: dict[str, Any] = {}
    for tried in range(5):
        said = _step(container, address, handover.STORE, request, at=at)
        answered = str(said.get("said"))
        if handover.WAITS.partition("{")[0] not in answered and answered != handover.BUSY:
            break
        time.sleep(1 + tried)
    return said


def stores(container: str, address: str, fleet: dict[str, Any], failed: list[str]) -> dict[str, object]:
    """Step 5: the key holder's store made with its passphrase and given the host's two tokens, as control gives them.
    Stopped part way by a token the key holder refuses, the store made and that token not kept; then refused a
    passphrase that does not open it (UNOPENED, which only a store made answers), nothing changed; then run again,
    opened by its own and given both tokens, and again."""
    from claude_vm.control import handover  # noqa: TID251
    from claude_vm.fleet.secrets import entry

    request = _stored(fleet)
    stopped = {**request, "secrets": {entry("token", host=HOST): "not a token of any form"}}
    said = {"stopped": _step(container, address, handover.STORE, stopped)}
    if said["stopped"].get("ok") is not False or "secret.put" not in str(said["stopped"].get("said")):
        failed.append(f"the store's step stopped part way by a token refused: {said['stopped']}")
    wrong = {**request, "passphrase": "not the passphrase of the scenario's key holder"}
    said["refused"] = _step(container, address, handover.STORE, wrong)
    if said["refused"] != {"ok": False, "said": handover.UNOPENED}:
        failed.append(f"the store's step given another passphrase, after its stop: {said['refused']}")
    said |= {run: _opening(container, address, request) for run in ("made", "again")}
    if any(said[run].get("ok") is not True or said[run].get("made") is not False for run in ("made", "again")):
        failed.append(f"the store's step run again after its stop: {said['made']} {said['again']}")
    return said


def import_asked(data: bytes, controller: str) -> dict[str, object]:
    """The import's first request for the export data, as control sends it (bootstrap's imported): no passphrase yet,
    the control VM's ID controller (card L66)."""
    digest = hashlib.sha256(data).hexdigest()
    return {"digest": digest, "export": len(data), "passphrase": None, "controller": controller}


def imports(container: str, address: str, at: str, fleet: dict[str, Any], failed: list[str]) -> dict[str, object]:
    """L19c: the export imported over the tailnet as control sends it, its passphrase asked of a first request with
    none; a passphrase that does not open it refused, nothing imported; stopped part way by the key holder not
    reached, its socket closed (its secrets not put, no fleet folder in the service's state folder, the import's
    staging left there, which the run again sweeps); after control's run again of the store, the export's own
    imported, the fleet's files in the service's state folder, the service's, the staging gone, its record naming the
    control VM and that ID kept beside it (L66); run again, held already."""
    from claude_vm.control import handover  # noqa: TID251
    from claude_vm.fleet import paths, record

    data = fleet["export"]
    request = import_asked(data, fleet["controller"])
    said = {"unsealed": _step(container, address, handover.IMPORT, request, data, at)}
    if said["unsealed"] != {"ok": True, "asked": True, "said": handover.UNSEALED}:
        failed.append(f"the import with no passphrase: {said['unsealed']}")
    wrong = {**request, "passphrase": "not the export's passphrase"}
    said["refused"] = _step(container, address, handover.IMPORT, wrong, data, at)
    held = paths.held(Path(names.SERVICE_STATE))
    there = f"test -e {paths.fleet_dir(held)} && echo there"
    if said["refused"].get("ok") is not False or "nothing was imported" not in str(said["refused"].get("said")):
        failed.append(f"the import with a passphrase not the export's: {said['refused']}")
    if sh(container, there) == "there":
        failed.append(f"the refused import left {paths.fleet_dir(held)}")
    given = {**request, "passphrase": EXPORT_PASSPHRASE}
    sh(container, f"systemctl stop {names.KEYS_SOCKET_UNIT} {names.KEYS_UNIT}")
    try:
        said["stopped"] = _step(container, address, handover.IMPORT, given, data, at)
    finally:
        sh(container, f"systemctl start {names.KEYS_SOCKET_UNIT}")
    if said["stopped"].get("ok") is not False or "key holder was not reached" not in str(said["stopped"].get("said")):
        failed.append(f"the import stopped by the key holder not reached: {said['stopped']}")
    staging = f"test -e {names.SERVICE_STATE}/{handover.STAGING} && echo there"
    if sh(container, there) == "there" or sh(container, staging) != "there":
        failed.append(f"the import stopped part way left {paths.fleet_dir(held)}, or no staging of its own")
    said["store again"] = _opening(container, address, _stored(fleet), at)
    if said["store again"].get("ok") is not True or said["store again"].get("made") is not False:
        failed.append(f"the store's step run again after the import's stop: {said['store again']}")
    said |= {run: _step(container, address, handover.IMPORT, given, data, at) for run in ("imported", "again")}
    if said["imported"].get("ok") is not True or said["imported"].get("imported") is not True:
        failed.append(f"the import: {said['imported']}")
    if said["again"].get("ok") is not True or said["again"].get("imported") is not False:
        failed.append(f"the import run again: {said['again']}")
    if sh(container, staging) == "there":
        failed.append(f"the import's staging is still in {names.SERVICE_STATE} after the run again")
    found = _json(docker(container, "cat", str(record.path(held)), check=False))
    if found.get("fleet") != fleet["fleet"] or found.get("controller") != fleet["controller"]:
        failed.append(f"the service's fleet record after the import: {found}")
    own = f"{names.SERVICE_STATE}/{record.SELF_FILE}"
    kept = {"id": sh(container, f"cat {own} 2>&1"), "stat": _stat(container, own)}
    if kept != {"id": fleet["controller"], "stat": f"{names.SERVICE} {names.SERVICE} 600"}:
        failed.append(f"the control VM's own ID after the import: {kept}")
    owner = _stat(container, str(paths.fleet_dir(held))).split()[:1]
    if owner != [names.SERVICE]:
        failed.append(f"the imported fleet folder's owner: {owner}")
    return said


def job(container: str, failed: list[str]) -> dict[str, object]:
    """X30's B0 and L18j's one job: the controller's own status read, due now, run on the fleet the import wrote, no
    hook standing a fleet in (the release's site-packages hold no path file but install.LIB_PATH, and no sitecustomize
    or usercustomize is found); the service under its unit as the role installs it (no drop-in,
    RestrictSUIDSGID= whole); the read job's folder made, its unit started, its grant of the host's read-only token
    redeemed, its record succeeded, and status asked by a computer's device through the bridge answered from its
    document: the host read through the fake, Proxmox read with no reason unread and its version the fake's. A read
    that never reached the fake also succeeds, its report saying why it is unread, so that is what tells them apart."""
    python = _current_python()
    hooks = _json(docker(container, python, "-I", "-c", HOOKS, check=False))
    if hooks != {"paths": [install.LIB_PATH], "customize": []}:
        failed.append(f"the release's environment holds a hook beside its own path file: {hooks}")
    public = " ".join(docker(container, "cat", f"{KEY}.pub").split()[:2])
    docker(container, python, "-I", "-c", DEVICE_ROW, LAPTOP, public, "put", names.READ_STATUS, user=names.SERVICE)
    said: dict[str, object] = {"hooks": hooks}
    try:
        if (active := _restarted(container)) != "active":
            failed.append(f"the service on the imported fleet: {active}")
        shown = sh(container, f"systemctl show {names.SERVICE_UNIT} -p DropInPaths -p RestrictSUIDSGID")
        if set(shown.splitlines()) != {"RestrictSUIDSGID=yes", "DropInPaths="}:
            failed.append(f"the service's unit is not as the role installs it: {shown}")
        session = ("python3", "-I", "-c", SESSION, KEY, names.BRIDGE, "150")
        said = _json(docker(container, *session, check=False, seconds=600))
        answer = (said.get("shown") or {}).get("result") or {}
        read = str(answer.get("read_job") or "")
        host = (answer.get("hosts") or {}).get(HOST) or {}
        if not read or host.get("read_job") != read or host.get("read_at") is None:
            failed.append(f"status asked of the controller was not answered from its read job's document: {said}")
        proxmox = (host.get("report") or {}).get("proxmox") or {}
        if proxmox.get("unread") != "" or proxmox.get("version") != PVE_VERSION:
            failed.append(f"the read job did not read the fake Proxmox: {proxmox}")
        folder = f"{names.JOBS_STATE}/{read}"
        held = {"folder": _stat(container, folder), "inputs": _stat(container, f"{folder}/{jobs.INPUTS}")}
        if held != {"folder": f"{names.SERVICE} {names.JOB} 1770", "inputs": f"{names.SERVICE} {names.JOB} 640"}:
            failed.append(f"the read job's folder and inputs: {held}")
        record = _json(docker(container, "cat", f"{folder}/{runs.RECORD}", check=False))
        if record.get("outcome") != "succeeded":
            failed.append(f"the read job's exit record: {record}")
        said |= held | {"record": record}
    finally:
        docker(container, python, "-I", "-c", DEVICE_ROW, LAPTOP, public, "gone", "", user=names.SERVICE, check=False)
        if (active := _restarted(container)) != "active":
            failed.append(f"the service, after the job: {active}")
    return said


# L59d: a VM a computer's device asks the controller to deploy through the bridge, cloned at the fake from its usable
# template (_templated) and booted as a machine of the jump case's NAMESPACE: its sshd at the address the fake's guest
# agent gives its VMID (fake_pve_api.agent_interfaces), its account's keys the lines its settings call sent (_booted);
# a mount namespace of its own (MADE_START) gives it what cloud-init and its own node would: its account's sudo rule,
# a Tailscale node that has joined (fake_tailscale.sh's state in MADE_ROOT, not the control VM's TAILNET_STATE), and
# no tailscaled unit, so that a release never starts the container's own daemon
MADE = "scenario-made"
DEPLOYER = "scenario_deployer"
DEPLOYER_KEY = "/root/scenario-deployer"
MADE_CONF = "/etc/ssh/scenario-made.conf"
MADE_HOST = "/etc/ssh/scenario-made-host"
MADE_KEYS = "/etc/ssh/scenario-made-keys"
MADE_PID = "/run/scenario-made.pid"
MADE_SSHD = (
    "ListenAddress {address}:22\n"
    f"HostKey {MADE_HOST}\nPidFile {MADE_PID}\nAuthorizedKeysFile {MADE_KEYS}/%u .ssh/authorized_keys\n"
    "PasswordAuthentication no\nKbdInteractiveAuthentication no\nLogLevel VERBOSE\n"
)
# each key its sshd let in or refused, by account, as VERBOSE logs it, and each login that ended let in by none, one
# that offered no key among them: L43's faults 18 and 24 were logins as vm_user
MADE_LOG = "/var/log/scenario-made-sshd.log"
LOGIN = re.compile(
    r"(Accepted|Failed) publickey for (?:invalid user )?(\S+) from \S+ port \d+ ssh2: \S+ (SHA256:\S+)"
    r"|(?:by|from|Disconnecting) (?:authenticating|invalid) user (\S+)"
)
# the fleet's vm_user, the default's, which holds the fleet key on a VM until the fleet names a vm_automation_user
# (NAMED, in the service's fleet between the two deploys), which alone holds it then
VM_USER = "dev"
AUTOMATION = "scenario-auto"
NAMED = (
    "import sys\n"
    "from claude_vm.control.service import opened\n"
    "from claude_vm.fleet import overrides\n"
    "home = opened.home()\n"
    "overrides.set(home, 'vm_automation_user', sys.argv[1], None, overrides.read(home, None).fleet.digest)\n"
)
ACCOUNT = re.compile(r"[a-z_][a-z0-9_-]{0,31}")
MADE_ROOT = "/var/lib/scenario-made"
# card L93: the read job's account configure makes on a VM at a controller, and the installed helper its rule runs
READER = "aw-reader"
READER_RULE = f"/etc/sudoers.d/90-{READER}"
INSTALLED = "/usr/local/lib/agent-warehouse/helper"
MADE_NODE = "nScenarioMade1"
MADE_START = (
    "set -e\n"
    f"mount --bind {MADE_ROOT}/sudoers.d /etc/sudoers.d\n"
    f"mount --bind {MADE_ROOT}/tailscale {TAILNET_STATE}\n"
    "mount -t tmpfs scenario-made /lib/systemd/system\n"
    f"exec /usr/sbin/sshd -f {MADE_CONF} -E {MADE_LOG}\n"
)
# put at the end of the running release's engine/configure.py for the deploy, as ADDED is at install.py's: what reaches
# Ansible's play and the vendors stood in, the play by the one thing of it the cases rest on, vm_user's account with the
# keys the play's own variables list (roles/common's keys.yml): none here; every login, the order of the chain, the
# home, the read job's account, the record and the editor's stage the product's own
CONFIGURE = "lib/claude_vm/engine/configure.py"
STOOD_IN = f"""

async def _scenario_system(self, reached, parts, key="system", *, left=False):
    listed = "".join(f"{{each}}\\n" for each in self._variables(parts)["common_user_ssh_public_keys"])
    make = "id {VM_USER} >/dev/null 2>&1 || useradd -m -p '*' -s /bin/bash {VM_USER}; "
    make += "install -d -o {VM_USER} -m 700 ~{VM_USER}/.ssh && cat >~{VM_USER}/.ssh/authorized_keys"
    given, env = [SUDO, "-n", "sh", "-c", make], dict(self.host.environ)
    made = await runner.run(self.ctx.job, reached, given, listed.encode(), QUICK, env)
    if not isinstance(made, runner.Done) or made.status != 0:
        raise Failed(f"the scenario's system layer: {{made}}")
    return tuple(parts)


async def _scenario_steps(self, reached, ran):
    return None


async def _scenario_converged(self, reached):
    return "", ""


Configuring._system, Configuring._steps = _scenario_system, _scenario_steps
Configuring._converged = _scenario_converged
"""
LISTED_SECONDS = 600
WAITED_END = " s for the controller's status read to end. "
# card L93: the status read's row made due by the store, once a read listing the VM has landed, so that a read starts
# after the installed helper is put beside the read job's account on it
DUE = (
    "import sqlite3, sys, time\n"
    "from claude_vm.control.service import store\n"
    "with sqlite3.connect(store.PATH, timeout=30) as connection:\n"
    "    due = (int(time.time()), sys.argv[1])\n"
    "    found = connection.execute('UPDATE schedules SET due_at = ? WHERE name = ?', due)\n"
    "print(found.rowcount)\n"
)
ASKING = (
    "import json, secrets, subprocess, sys, time\n"
    "key, account, seconds, mode, given = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5]\n"
    "argv = ['timeout', seconds, 'ssh', '-T', '-i', key, '-o', 'BatchMode=yes', '-o', 'IdentitiesOnly=yes',\n"
    "        '-o', 'StrictHostKeyChecking=no', '-o', 'UserKnownHostsFile=/dev/null', '-o', 'LogLevel=ERROR',\n"
    "        f'{account}@127.0.0.1', 'api']\n"
    "child = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)\n"
    "said, texts, job = {}, [], None\n\n\n"
    "def sent(ident, method, params):\n"
    "    child.stdin.write(json.dumps({'jsonrpc': '2.0', 'id': ident, 'method': method, 'params': params}) + '\\n')\n"
    "    child.stdin.flush()\n\n\n"
    "def answer(ident):\n"
    "    for line in child.stdout:\n"
    "        found = json.loads(line)\n"
    "        if found.get('id') == ident:\n"
    "            return found\n"
    "    return {}\n\n\n"
    "sent(1, 'hello', {})\n"
    "said['hello'] = answer(1)\n"
    "if mode == 'ask':\n"
    "    asked = json.loads(given)\n"
    "    sent(2, asked['method'], {**asked['params'], 'request_id': secrets.token_hex(16)})\n"
    "    said['asked'] = answer(2)\n"
    "    job = (said['asked'].get('result') or {}).get('id')\n"
    "elif mode == 'follow':\n"
    "    job = given\n"
    "elif mode == 'status':\n"
    "    name, _, after = given.partition(' ')\n"
    "    for ident in range(2, int(seconds) + 2):\n"
    "        sent(ident, 'status', {})\n"
    "        said['shown'] = answer(ident)\n"
    "        hosts = (said['shown'].get('result') or {}).get('hosts') or {}\n"
    "        vms = [vm for each in hosts.values() for vm in (each.get('report') or {}).get('vms') or ()]\n"
    "        newest = (said['shown'].get('result') or {}).get('read_job')\n"
    "        if any(vm.get('name') == name for vm in vms) and not (after and newest == after):\n"
    "            said['read'] = newest\n"
    "            break\n"
    "        time.sleep(1)\n"
    "else:\n"
    "    for ident in range(2, 122):\n"
    "        sent(ident, 'approval.read', {'approval': given})\n"
    "        said['read'] = answer(ident)\n"
    "        read = said['read'].get('result') or {}\n"
    "        if read.get('state') == 'approved':\n"
    "            job = read.get('job_id')\n"
    "            break\n"
    "        time.sleep(1)\n"
    "if isinstance(job, str):\n"
    "    said['job'] = job\n"
    "    sent(200, 'job.follow', {'id': job, 'after': 0})\n"
    "    for line in child.stdout:\n"
    "        found = json.loads(line)\n"
    "        params = found.get('params') or {}\n"
    "        if found.get('id') == 200:\n"
    "            said['follow'] = found\n"
    "        elif params.get('id') == job and found.get('method') == 'job.ended':\n"
    "            said['ended'] = params.get('state')\n"
    "            break\n"
    "        elif params.get('id') == job:\n"
    "            texts.append(str((params.get('event') or {}).get('text') or ''))\n"
    "said['said'] = [text for text in texts if text]\n"
    "child.stdin.close()\n"
    "child.wait(timeout=30)\n"
    "print(json.dumps(said))\n"
)


def _booted(container: str, base: str, stop: threading.Event, seen: dict[str, Any]) -> None:
    """cloud-init's part in the VM a deploy clones as MADE (card L81): once the fake lists it and its cloud-init drive,
    which a start writes from the configuration as it then stood (GET .../cloudinit's values, as Proxmox answers it),
    holds keys (sshkeys), those lines written as the keys of the account the drive's ciuser names, made where the
    machine has none, then its sshd started in NAMESPACE at the address the fake's guest agent gives its VMID; what it
    found, in seen. Keys the configuration gained after the start are pending, never the drive's, so a VM booted
    without them stays so (review 725's L1)."""
    import urllib.error
    import urllib.parse

    while not stop.wait(0.5):
        try:
            listed = _pve(base, "GET", "cluster/resources")["data"]
            vm = next((each for each in listed if each.get("name") == MADE and each.get("type") == "qemu"), None)
            items = [] if vm is None else _pve(base, "GET", f"nodes/{vm['node']}/qemu/{vm['vmid']}/cloudinit")["data"]
            drive = {str(each["key"]): each["value"] for each in items if "value" in each}
        except (OSError, ValueError, KeyError, TypeError, urllib.error.URLError):
            continue
        public = urllib.parse.unquote(str(drive.get("sshkeys") or "")).strip()
        if vm is None or not public:
            continue
        vmid, account = int(vm["vmid"]), str(drive.get("ciuser") or "")
        address = f"192.0.2.{vmid % 200 + 50}"
        seen |= {"vmid": vmid, "node": vm["node"], "user": account, "address": address, "keys": public.splitlines()}
        if not ACCOUNT.fullmatch(account):
            return
        try:
            sh(container, f"id {account} >/dev/null 2>&1 || useradd -m -p '*' -s /bin/bash {account}")
            keys = f"{MADE_KEYS}/{account}"
            sh(container, f"install -d -m 0755 {MADE_KEYS}")
            docker(container, "sh", "-c", f"cat > {keys} && chmod 0644 {keys}", given=f"{public}\n".encode())
            held = ("ip", "addr", "replace", f"{address}/24", "dev", "mach1")
            docker(container, "ip", "netns", "exec", NAMESPACE, *held)
            docker(container, "sh", "-c", f"cat > {MADE_CONF}", given=MADE_SSHD.format(address=address).encode())
            sh(container, f"[ -e {MADE_HOST} ] || ssh-keygen -q -t ed25519 -N '' -f {MADE_HOST}")
            node = f"{MADE_ROOT}/tailscale"
            sh(container, f"rm -rf {MADE_ROOT}; install -d -m 0755 {MADE_ROOT}/sudoers.d {node}; touch {node}/joined")
            sh(container, f"printf %s {MADE_NODE} > {node}/node-id; printf %s {MADE} > {node}/prefs-hostname")
            rule = f"{MADE_ROOT}/sudoers.d/{MADE}"
            sh(container, f"echo '{account} ALL=(ALL) NOPASSWD:ALL' > {rule}; chmod 0440 {rule}")
            started = ("unshare", "-m", "--propagation", "private", "sh", "-c", MADE_START)
            docker(container, "ip", "netns", "exec", NAMESPACE, *started)
            seen["sshd"] = "started"
        except SystemExit as error:
            seen["sshd"] = str(error)
        return


def _inside(container: str, line: str) -> str:
    """line run as root in MADE's own mount namespace, where its sudoers.d is its own."""
    return sh(container, f"nsenter -m -t $(cat {MADE_PID}) sh -c {shlex.quote(line)}")


def _reader_held(container: str, publics: object, failed: list[str]) -> dict[str, object]:
    """Card L93: the read job's account the deploy's configure made on MADE (configure._vm_reader) with the probe key
    the key holder made: its entry, its rule as visudo and sudo read it and its one key line, each the product's word
    for word; then the installed helper put beside them, as configure's system layer installs it, so that the
    controller's status read after the deploy reads inside it."""
    from claude_vm.control.keys import store as keys_store  # noqa: TID251
    from claude_vm.guest import bundle, keys, reader

    given = publics.get(keys_store.PROBE_KEY) if isinstance(publics, dict) else None
    probe = keys.parsed(given) if isinstance(given, str) else None
    if probe is None:
        failed.append(f"no probe key to read the read job's account by: {given}")
        return {}
    folder = f"/home/{VM_USER}/projects"
    line, rule = reader.vm_line(f"{probe.type} {probe.data}", VM_USER, folder), reader.sudoers(VM_USER, folder)
    checked = f"stat -c '%U:%G %a' {READER_RULE} && cat {READER_RULE} && visudo -c >/dev/null && echo ok"
    held = {
        "entry": sh(container, f"getent passwd {READER} | cut -d: -f5"),
        "rule": _inside(container, checked),
        "listed": bundle.INSTALLED in _inside(container, f"sudo -n -l -U {READER}"),
        "keys": sh(container, f"cat /home/{READER}/.ssh/authorized_keys"),
    }
    wanted = {"entry": "agent-warehouse status reader", "rule": f"root:root 440\n{rule}ok", "listed": True}
    wanted["keys"] = line
    if held != wanted:
        failed.append(f"the read job's account the deploy made is not the product's: {held}, not {wanted}")
    docker(container, "sh", "-c", f"install -D -m 0755 /dev/stdin {INSTALLED}", given=bundle.installed().encode())
    return {"held": held}


def _logins(
    container: str, publics: object, account: str, since: int, verb: str, failed: list[str]
) -> list[tuple[str, str, str]]:
    """What MADE's sshd logged past the first since of each key offered it and each login that ended let in by none
    ("Ended", with no key): verb logged in as account by the fleet key, at least once, and nothing else did but the
    controller's own status read, as aw-reader by the probe key, refused before the deploy made that account. Another
    account or key, let in or not, and another account with no key to offer, fails."""
    from claude_vm.control.keys import store as keys_store  # noqa: TID251

    kept = (keys_store.FLEET_KEY, keys_store.PROBE_KEY)
    given = publics if isinstance(publics, dict) else {}
    named = {keyfiles.fingerprint(str(given[key])): key for key in kept if given.get(key)}
    logged = LOGIN.findall(sh(container, f"cat {MADE_LOG} 2>/dev/null"))
    found = [(how, who, named.get(key, key)) if how else ("Ended", ended, "") for how, who, key, ended in logged]
    fleet = ("Accepted", account, keys_store.FLEET_KEY)
    allowed = {fleet, ("Ended", account, ""), ("Ended", READER, "")}
    allowed |= {(how, READER, keys_store.PROBE_KEY) for how in ("Accepted", "Failed")}
    if set(found[since:]) - allowed or fleet not in found[since:]:
        failed.append(f"the {verb}'s logins to {MADE} are not {account}'s by the fleet key alone: {found[since:]}")
    return found


def _reader_dropped(container: str, failed: list[str]) -> dict[str, object]:
    """Card L93, review 730's H1: the helper's reader-drop, which the retire's step 8 runs on each VM, run as root
    where the deploy made aw-reader: the account, its home and its rule gone, read back so; run again, none there."""
    from claude_vm.guest import account, bundle, remote

    said: dict[str, object] = {}
    for run in ("dropped", "again"):
        script = bundle.script([account.READER_DROP], {}).encode()  # noqa: TID251
        entered = f"exec nsenter -m -t $(cat {MADE_PID}) {shlex.join(bundle.command())}"  # noqa: TID251
        ran = subprocess.run(["docker", "exec", "-i", container, "sh", "-c", entered], input=script,
                             capture_output=True, timeout=120, check=False)  # fmt: skip
        lines = ran.stdout.decode(errors="replace").splitlines()
        answered = remote.Answer(ran.returncode, tuple(json.loads(line) for line in lines[1:]), "")
        said[run] = account.outcome(account.READER_DROP, answered)
    left = _inside(container, f"getent passwd {READER}; ls -d /home/{READER} {READER_RULE} 2>/dev/null")
    dropped, again = said["dropped"], said["again"]
    whole = isinstance(dropped, account.Dropped) and dropped.dropped
    if not whole or again != account.Dropped(False) or left:
        failed.append(f"reader-drop did not remove the read job's account whole: {said} {left!r}")
    return {run: repr(each) for run, each in said.items()}


def _made(container: str, base: str, seen: dict[str, Any], failed: list[str]) -> dict[str, object]:
    """The VM the deploy made, at the fake and at the key holder: a running member of the pool, its record provisioned
    and keyed, no console password in its configuration, and its host key filed in the key holder's known-hosts file
    under its identity, the key its sshd holds."""
    from claude_vm import proxmox
    from claude_vm.control.keys import relay  # noqa: TID251
    from claude_vm.pve import record as block

    vmid, node = seen.get("vmid"), seen.get("node")
    if vmid is None or seen.get("sshd") != "started":
        failed.append(f"the deploy's clone was never booted at the fake: {seen}")
        return {}
    members = (_pve(base, "GET", f"pools/{POOL}")["data"] or {}).get("members") or []
    config = _pve(base, "GET", f"nodes/{node}/qemu/{vmid}/config")["data"]
    fields = block.parse(config.get("description")) or {}
    vm = {
        "pooled": any(member.get("vmid") == vmid for member in members),
        "status": _pve(base, "GET", f"nodes/{node}/qemu/{vmid}/status/current")["data"].get("status"),
        "provisioned": fields.get("provisioned"),
        "keyed": fields.get("keyed"),
        "password": "cipassword" in config,
    }
    wanted = {"pooled": True, "status": "running", "provisioned": block.YES, "keyed": block.YES, "password": False}
    if vm != wanted:
        failed.append(f"the VM the deploy made, at the fake: {vm}, not {wanted}")
    identity = proxmox.ssh_host_key_alias(config)
    host_key = " ".join(docker(container, "cat", f"{MADE_HOST}.pub").split()[:2])
    known = sh(container, f"cat {relay.KNOWN_HOSTS}").splitlines()
    filed = [" ".join(line.split()[:3]) for line in known if identity and line.split()[:1] == [identity]]
    if filed != [f"{identity} {host_key}"]:
        failed.append(f"the key holder filed {filed} for the VM the deploy made, not its host key under {identity!r}")
    return {"vm": vm, "identity": identity, "filed": filed}


def _asked(container: str, mode: str, given: str) -> dict[str, Any]:
    """DEPLOYER's session over the bridge (ASKING): a method asked (mode ask, given its JSON), an approval's job read
    (mode approved, given its ID) or a job's ID given (mode follow), then the job followed to its end; or status asked
    each second, LISTED_SECONDS at most, till its newest read lists the VM named given, a read other than the one
    named after a space in given where one is (mode status)."""
    seconds = str(LISTED_SECONDS) if mode == "status" else "900"
    session = ("python3", "-I", "-c", ASKING, DEPLOYER_KEY, names.BRIDGE, seconds, mode, given)
    return _json(docker(container, *session, check=False, seconds=1000))


def _unwaited(said: object) -> object:
    """said, an updater's answer, without what its wait for the service's own status read adds (card L88a): the
    member waited and each sentence its words begin with."""
    if not isinstance(said, dict):
        return said
    kept = {key: value for key, value in said.items() if key != "waited"}
    words = kept.get("said")
    while isinstance(words, str) and words.startswith("Waited ") and WAITED_END in words:
        words = kept["said"] = words.partition(WAITED_END)[2]
    return kept


def _gone(base: str, seen: dict[str, Any]) -> None:
    """The VM a deploy made, where a destroy left it at the fake, stopped and deleted there, so that the cases after
    find the fleet as they made it."""
    import urllib.error

    if "vmid" not in seen:
        return
    held = f"nodes/{seen['node']}/qemu/{seen['vmid']}"
    try:
        if any(each.get("vmid") == seen["vmid"] for each in _pve(base, "GET", "cluster/resources")["data"]):
            _pve(base, "POST", f"{held}/status/stop")
            _pve(base, "DELETE", held)
    except (OSError, ValueError, KeyError, urllib.error.URLError):
        return


def _ended(said: dict[str, Any], container: str, verb: str, failed: list[str]) -> str:
    """The job said's session followed, ended succeeded with its exit record so, else said in failed: its ID."""
    job = str(said.get("job") or "")
    record = _json(docker(container, "cat", f"{names.JOBS_STATE}/{job}/{runs.RECORD}", check=False)) if job else {}
    said["record"] = record
    if not job or said.get("ended") != "succeeded" or record.get("outcome") != "succeeded":
        shown = {key: value for key, value in said.items() if key != "said"} | {"said": (said.get("said") or [])[-20:]}
        failed.append(f"the {verb} asked through the bridge did not end succeeded: {shown}")
    return job


def _read_inside(container: str, first: str, failed: list[str]) -> bool:
    """The status read's row made due again (DUE), and the read after first landed within LISTED_SECONDS, which reads
    inside MADE (card L93): whether one landed."""
    due = docker(container, _current_python(), "-I", "-c", DUE, names.READ_STATUS, user=names.SERVICE, check=False)
    read = _asked(container, "status", f"{MADE} {first}")
    if due.strip() != "1" or not read.get("read"):
        shown = (read.get("shown") or {}).get("result") or read
        failed.append(f"no status read after {first}, made due ({due}), landed within {LISTED_SECONDS} s: {shown}")
        return False
    report = ((((read.get("shown") or {}).get("result") or {}).get("hosts") or {}).get(HOST) or {}).get("report") or {}
    vm = next((one for one in report.get("vms") or () if one.get("name") == MADE), None)
    unread = [item for item in report.get("attention") or () if item.get("vm") == MADE
              and str(item.get("text") or "").startswith("not read")]  # fmt: skip
    if vm is None or (vm.get("ssh") or {}).get("unreachable") or unread:
        failed.append(f"the controller's status did not read inside the VM its deploy made (card L93): {vm} {unread}")
    return True


def _destroyed(
    container: str, base: str, identity: str, failed: list[str], *, after: str = "", inside: bool = False
) -> dict[str, Any]:
    """Review 713's M-b (L46r's Tests): the destroy of MADE asked through the bridge with its name typed, waiting for
    its approval, which the computer's passkey gives on the page (PAGE's approve part), then followed to its end: the
    VM gone from the fake; its host key unfiled from the key holder once gone; its release logging out the VM's own
    Tailscale node, never the control VM's, its device left to delete by hand (the fleet holds no API credential); and
    the person's alias left for their next aw code. The service knows the VM a request names from its newest status
    read, which the deploy's end made due (card L88): that read, another than after, is waited for, LISTED_SECONDS at
    most, nothing of the store written; then, where inside, the read made due again (DUE) and the next one, started
    after _reader_held's helper, reads inside the VM (card L93)."""
    from claude_vm.control.keys import relay  # noqa: TID251
    from claude_vm.engine import aliases

    read = _asked(container, "status", f"{MADE} {after}".strip())
    if not read.get("read"):
        shown = (read.get("shown") or {}).get("result") or read
        failed.append(f"no status read listing {MADE} landed within {LISTED_SECONDS} s of the deploy's end: {shown}")
        return {"read": read}
    first = str(read["read"])
    if inside and not _read_inside(container, first, failed):
        return {"read": read}
    logouts = f"cat {TAILNET_STATE}/calls.log 2>/dev/null | grep -c '^logout'"
    before = sh(container, logouts)
    asked = _asked(container, "ask", json.dumps({"method": "destroy", "params": {"names": [MADE], "confirm": MADE}}))
    data = ((asked.get("asked") or {}).get("error") or {}).get("data") or {}
    approval = str(data.get("approval") or "")
    said: dict[str, Any] = {"asked": asked, "read": first}
    if data.get("code") != "approval.required" or not approval:
        failed.append(f"the destroy asked through the bridge did not wait for a person's approval: {asked}")
        return said
    given = {"socket": names.PAGE_SOCKET, "name": FULL, "computer": COMPUTER_IP, "kept": PAGE_KEPT}
    given["approval"] = approval
    said["page"] = _json(docker(container, _current_python(), "-I", "-c", PAGE, "approve", json.dumps(given)))
    if said["page"].get("approved") not in ("approved", "running"):
        failed.append(f"the destroy's approval was not given by the computer's passkey on the page: {said['page']}")
        return said
    job = said["page"].get("job")
    started = ("follow", job) if isinstance(job, str) and job else ("approved", approval)
    said |= _asked(container, *started)
    _ended(said, container, "destroy", failed)
    texts = [str(text) for text in said.get("said") or ()]
    listed = _pve(base, "GET", "cluster/resources")["data"]
    gone: dict[str, Any] = {"listed": [each.get("vmid") for each in listed if each.get("name") == MADE]}
    known = sh(container, f"cat {relay.KNOWN_HOSTS}").splitlines()
    gone["filed"] = [line for line in known if line.split()[:1] == [identity]]
    if gone != {"listed": [], "filed": []}:
        failed.append(f"the VM the destroy named is still at the fake, or its host key still filed: {gone}")
    node = f"{MADE_ROOT}/tailscale"
    gone["node"] = sh(container, f"cat {node}/state; echo; cat {node}/calls.log | grep -c '^logout'").split()
    gone["control's node"] = [before, sh(container, logouts)]
    released = [text for text in texts if "Tailscale: logged out; its device stays in your tailnet" in text]
    if gone["node"] != ["NeedsLogin", "1"] or gone["control's node"] != [before, before] or not released:
        failed.append(f"the destroy's release did not log out the VM's own Tailscale node alone: {gone} {texts[-20:]}")
    alias = aliases.ELSEWHERE_ALIAS.partition("{line}")[0].format(name=MADE)
    if not any(text.startswith(alias) for text in texts):
        failed.append(f"the destroy at the controller did not leave the person's alias for their next aw code: {texts}")
    return said | {"gone": gone}


def _deployed(
    container: str, base: str, line: str | None, publics: object, account: str, failed: list[str], after: str | None
) -> dict[str, Any]:
    """MADE deployed through the bridge and followed to its end: its first boot given line alone, the fleet key's, for
    account; the VM as _made holds it; the computer's `aw code` line named at the editor's stage; then, where after is
    a read's ID, its read job's account (_reader_held) and a status read inside it, and its destroy (_destroyed). Each
    of the two logs in as account by the fleet key alone (_logins). What it made here is taken off after."""
    sh(container, f"rm -rf {MADE_LOG} {MADE_KEYS}")
    stop, seen = threading.Event(), dict[str, Any]()
    booting = threading.Thread(target=_booted, args=(container, base, stop, seen), daemon=True)
    said: dict[str, Any] = {}
    try:
        booting.start()
        said = _asked(container, "ask", json.dumps({"method": "deploy", "params": {"names": [MADE]}}))
        said["job"] = said.get("job") or ((said.get("asked") or {}).get("result") or {}).get("id")
        _ended(said, container, "deploy", failed)
        stop.set()
        booting.join(timeout=30)
        if line is None or seen.get("keys") != [line] or seen.get("user") != account:
            failed.append(f"the first boot was not {account}'s with the fleet key's line alone: {seen}, not {line}")
        opens = re.compile(rf"aw code {MADE}\b.* at your computer opens it")
        if not any(opens.search(str(text)) for text in said.get("said") or ()):
            failed.append(f"the deploy did not name the computer's aw code line: {(said.get('said') or [])[-20:]}")
        said |= {"booted": dict(seen), **_made(container, base, seen, failed)}
        if identity := str(said.get("identity") or ""):
            deployed = _logins(container, publics, account, 0, "deploy", failed)
            inside = after is not None
            said["reader"] = _reader_held(container, publics, failed) if inside else None
            said["destroy"] = _destroyed(container, base, identity, failed, after=after or "", inside=inside)
            said["logins"] = _logins(container, publics, account, len(deployed), "destroy", failed)
            said["unread"] = _reader_dropped(container, failed) if inside else None
    finally:
        stop.set()
        booting.join(timeout=30)
        sh(container, f"[ -e {MADE_PID} ] && kill $(cat {MADE_PID}); rm -rf {MADE_PID} {MADE_ROOT}")
        sh(container, f"userdel -r {READER} 2>/dev/null; rm -f {INSTALLED}")
        if "address" in seen:
            sh(container, f"ip netns exec {NAMESPACE} ip addr del {seen['address']}/24 dev mach1")
        _gone(base, seen)
    return said


def deploys(
    container: str, address: str, fleet: dict[str, Any], stored: dict[str, object], failed: list[str]
) -> dict[str, object]:
    """L59d (L59's Q11; review 679's L2): a computer's device asks the controller through the bridge to deploy MADE
    whole, which waits for no approval, and follows its job to its end: the clone made from the fake's usable template,
    started, its address read from its guest agent, its first boot given the fleet key's line alone in the product's
    form (the scenario's fleet has no person's key and no console password), its first use's host key filed with the key
    holder and its login made with the fleet key through the relay (_made), configured with what reaches Ansible and the
    vendors stood in (STOOD_IN), its read job's account made and its editor's stage left to the computer's `aw code`;
    then its destroy. Twice (_deployed): on the fleet as it was imported, which names no automation account, as
    vm_user; then on one that names AUTOMATION, as that account, its read job's account read inside. There a login as
    vm_user, L43's fault 18 at the editor's stage and 24 at the destroy's save, is one MADE's sshd refuses."""
    from claude_vm.control.keys import store as keys_store  # noqa: TID251
    from claude_vm.guest import keylines, keys

    base = f"https://{address}:{PVE_PORT}"
    python = _current_python()
    again = stored.get("again")
    publics = again.get("public") if isinstance(again, dict) else None
    given = publics.get(keys_store.FLEET_KEY) if isinstance(publics, dict) else None
    found = keys.parsed(given) if isinstance(given, str) else None
    line = keylines.product_line(found, fleet["fleet"], fleet["controller"]) if found is not None else None
    sh(container, f"[ -e {DEPLOYER_KEY} ] || ssh-keygen -q -t ed25519 -N '' -f {DEPLOYER_KEY}")
    public = " ".join(docker(container, "cat", f"{DEPLOYER_KEY}.pub").split()[:2])
    docker(container, python, "-I", "-c", DEVICE_ROW, DEPLOYER, public, "put", "", user=names.SERVICE)
    configure = f"{sh(container, f'readlink {names.CURRENT}')}/{CONFIGURE}"
    sh(container, f"cp -a {configure} {configure}.kept")
    docker(container, "sh", "-c", f"cat >> {configure}", given=STOOD_IN.encode())
    said: dict[str, object] = {}
    try:
        if (active := _restarted(container)) != "active":
            failed.append(f"the service, before the deploys: {active}")
        said["vm_user"] = plain = _deployed(container, base, line, publics, VM_USER, failed, None)
        docker(container, python, "-I", "-c", NAMED, AUTOMATION, user=names.SERVICE)
        read = str((plain.get("destroy") or {}).get("read") or "")
        said["automation"] = _deployed(container, base, line, publics, AUTOMATION, failed, read)
    finally:
        docker(container, python, "-I", "-c", DEVICE_ROW, DEPLOYER, public, "gone", "", user=names.SERVICE, check=False)
        sh(container, f"[ -e {configure}.kept ] && mv -f {configure}.kept {configure}; rm -f {PAGE_KEPT}")
        if (active := _restarted(container)) != "active":
            failed.append(f"the service, after the deploys: {active}")
    return said


def _tailnetted(container: str) -> None:
    """The tailnet's stand-ins: fake_tailscale.sh as tailscale (TAILSCALE_RUN), its state in TAILNET_STATE seeded with
    the control VM's node, its tailnet's suffix and the computer's and phone's nodes for whois; Tailscale's own daemon
    stopped and its interface taken off; and the computer in COMPUTER_NS behind a veth that is the control VM's
    tailscale0, each end at the address the fake gives it, so that the controller's firewall reads its SSH as the
    tailnet's."""
    sh(container, "systemctl stop tailscaled 2>/dev/null; ip link del tailscale0 2>/dev/null")
    fake = (REPO / "tests" / "molecule" / "fake_tailscale.sh").read_bytes()
    docker(container, "sh", "-c", f"cat > {FAKE_TAILSCALE}", given=fake)
    docker(container, "sh", "-c", f"cat > {TAILSCALE}", given=TAILSCALE_RUN.encode())
    sh(container, f"chmod 0755 {FAKE_TAILSCALE} {TAILSCALE}")
    _seeded(container)
    for line in (
        f"ip netns add {COMPUTER_NS}",
        f"ip link add tailscale0 type veth peer name ts1 && ip link set ts1 netns {COMPUTER_NS}",
        f"ip addr add {TAILNET_IP}/24 dev tailscale0 && ip link set tailscale0 up",
        f"ip netns exec {COMPUTER_NS} sh -c 'ip addr add {COMPUTER_IP}/24 dev ts1 && ip link set ts1 up'",
    ):
        docker(container, "sh", "-c", line)


def _seeded(container: str) -> None:
    """TAILNET_STATE made anew, a node that never joined: the control VM's node ID, its tailnet's suffix and address
    to be, and the computer's and the phone's nodes for whois."""
    seeds = {"node-id": CONTROL_NODE, "suffix": SUFFIX, "ip": TAILNET_IP}
    seeds |= {f"whois/{address}": f"{node}\n{PERSON}\n" for address, node in ((COMPUTER_IP, COMPUTER_NODE),
                                                                               (PHONE_IP, PHONE_NODE))}  # fmt: skip
    sh(container, f"rm -rf {TAILNET_STATE}; mkdir -p {TAILNET_STATE}/whois")
    for name, text in seeds.items():
        docker(container, "sh", "-c", f"cat > {TAILNET_STATE}/{name}", given=text.encode())
    sh(container, f"chmod -R a+rX {TAILNET_STATE}")


def _untailnetted(container: str) -> None:
    sh(container, f"ip netns del {COMPUTER_NS}; ip link del tailscale0; rm -rf {TAILNET_STATE} {TAILSCALE}")
    sh(container, f"rm -rf {FAKE_TAILSCALE} {USERMOD} {CHECKOUT} {PAGE_FILE}")


def _banner(container: str | None, address: str) -> str:
    """What port 22 at address says first within BANNER_MOST seconds: from this machine, the LAN's side, or with a
    container from its computer's network namespace, the tailnet's; "" where nothing answers."""
    if container is None:
        import socket

        try:
            with socket.create_connection((address, 22), timeout=BANNER_MOST) as opened:
                return opened.recv(8).decode(errors="replace")
        except OSError:
            return ""
    line = f"timeout {BANNER_MOST} python3 -I -c {shlex.quote(BANNER)} {address}"
    return sh(container, f"ip netns exec {COMPUTER_NS} {line}")


def tailnet(container: str, address: str, failed: list[str]) -> dict[str, Any]:
    """Step 6 over the LAN against the stand-in tailscale: asked with no key, not joined and the key asked for; a key
    Tailscale refuses said, nothing joined; a key joining tagged with Serve refused, the step stopped there (joined, the
    page not served) and said; run again with no key, the page served; run again, nothing done twice. Its answer names
    the control VM's full name, node and tailnet address."""
    from claude_vm.control import handover  # noqa: TID251

    request: dict[str, object] = {"key": None, "hostname": TAILNET_HOST, "https": True}
    said = {"unkeyed": _step(container, address, handover.TAILNET, request)}
    if said["unkeyed"].get("ok") is not True or said["unkeyed"].get("joined") is not False:
        failed.append(f"the tailnet's step with no key: {said['unkeyed']}")
    said["refused"] = _step(container, address, handover.TAILNET, {**request, "key": EXPIRED_KEY})
    invalid = "tailscale up ended with exit 1: backend error: invalid key"
    if said["refused"].get("ok") is not False or invalid not in str(said["refused"].get("said")):
        failed.append(f"the tailnet's step given a key Tailscale refuses: {said['refused']}")
    docker(container, "touch", f"{TAILNET_STATE}/serve-refused")
    said["stopped"] = _step(container, address, handover.TAILNET, {**request, "key": TAGGED_KEY})
    sh(container, f"rm -f {TAILNET_STATE}/serve-refused")
    stop = str(said["stopped"].get("said"))
    if said["stopped"].get("ok") is not False or "tailscale serve ended with exit" not in stop:
        failed.append(f"the tailnet's step stopped at Serve: {said['stopped']}")
    said |= {run: _step(container, address, handover.TAILNET, request) for run in ("joined", "again")}
    calls = sh(container, f"cat {TAILNET_STATE}/calls.log").splitlines()
    counted = {verb: sum(each.startswith(verb) for each in calls) for verb in ("up ", "serve --bg ", "logout")}
    node = {"name": FULL, "node": CONTROL_NODE, "served": True, "joined": True}
    for run in ("joined", "again"):
        if {key: said[run].get(key) for key in node} != node or TAILNET_IP not in said[run].get("addresses", ()):
            failed.append(f"the tailnet's step run again after its stop ({run}): {said[run]}")
    if counted != {"up ": 2, "serve --bg ": 2, "logout": 0}:
        failed.append(f"the tailnet's steps asked tailscale up, serve and logout {counted}: {calls}")
    return said


def computer(container: str, address: str, failed: list[str]) -> dict[str, Any]:
    """Step 7's computer: over the LAN the connection's address is no tailnet node, refused with no device written;
    over the tailnet from the computer's node, stopped by the service not reached (its API socket and unit stopped),
    nothing written; then root's device.first writes the computer's row; run again, the same."""
    from claude_vm.control import handover  # noqa: TID251

    key = " ".join(docker(container, "cat", f"{COMPUTER_KEY}.pub").split()[:2])
    request = {"device": COMPUTER, "key": key}
    said = {"refused": _step(container, address, handover.COMPUTER, request)}
    rows = f"{_current_python()} -I -c {shlex.quote(DEVICES)} {service_store.PATH}"
    unnoded = handover.UNNODED.partition("{peer}")[2][:40]
    if said["refused"].get("ok") is not False or unnoded not in str(said["refused"].get("said")):
        failed.append(f"the computer's step over the LAN: {said['refused']}")
    if COMPUTER in sh(container, rows):
        failed.append(f"the computer's step over the LAN wrote its device: {sh(container, rows)}")
    sh(container, f"systemctl stop {names.SERVICE_UNIT} {names.API_SOCKET_UNIT}")
    try:
        said["stopped"] = _step(container, address, handover.COMPUTER, request, at=TAILNET_IP)
        written = sh(container, rows)
    finally:
        sh(container, f"systemctl start {names.API_SOCKET_UNIT} {names.SERVICE_UNIT}")
    stop = "The controller's service was not reached"
    if said["stopped"].get("ok") is not False or stop not in str(said["stopped"].get("said")) or COMPUTER in written:
        failed.append(f"the computer's step with the service stopped: {said['stopped']}, the devices {written}")
    said |= {run: _step(container, address, handover.COMPUTER, request, at=TAILNET_IP) for run in ("made", "again")}
    for run in ("made", "again"):
        if {key: said[run].get(key) for key in ("ok", "device", "node")} != {"ok": True, "device": COMPUTER,
                                                                               "node": COMPUTER_NODE}:  # fmt: skip
            failed.append(f"the computer's step over the tailnet ({run}): {said[run]}")
    return said


def named(container: str, address: str, failed: list[str]) -> dict[str, Any]:
    """Step 7's name over the tailnet: a name not of a full name's form refused, nothing done; stopped part way by a
    task of the release's role failing once (polkit's rule's file a folder, which the role cannot write over); the
    release installed again under the tailnet's full name, polkit's rule written; run again, nothing changed."""
    from claude_vm.control import handover  # noqa: TID251

    request = {"name": FULL, "agents": BRIDGE, "address": address}
    said = {"refused": _step(container, address, handover.NAME, {**request, "name": "Not A Name"}, at=TAILNET_IP)}
    if said["refused"] != {"ok": False, "said": "The name's request is not of its form: nothing was done."}:
        failed.append(f"the name's step given no full name: {said['refused']}")
    sh(container, f"rm -f {names.POLKIT} && mkdir {names.POLKIT}")
    try:
        said["stopped"] = _step(container, address, handover.NAME, request, at=TAILNET_IP)
    finally:
        sh(container, f"rmdir {names.POLKIT}")
    stop = f"The updater did not install the release under the name {FULL}:"
    if said["stopped"].get("ok") is not False or stop not in str(said["stopped"].get("said")):
        failed.append(f"the name's step stopped by a task of the role: {said['stopped']}")
    said |= {run: _step(container, address, handover.NAME, request, at=TAILNET_IP) for run in ("named", "again")}
    if said["named"].get("ok") is not True or "nothing changed" not in str(said["again"].get("said")):
        failed.append(f"the name's step and its run again: {said['named']} {said['again']}")
    if _stat(container, names.POLKIT).split()[-1:] != ["644"]:
        failed.append(f"polkit's rule after the name's run again: {_stat(container, names.POLKIT)}")
    return said


def passkeys(container: str, address: str, failed: list[str]) -> dict[str, Any]:
    """Steps 8 and 9 over the tailnet, a browser and its passkeys stood in (PAGE) through the page's guard and WebAuthn
    as Serve forwards them: the first passkey's link made at the tailnet's full name, and for another node refused; the
    wait before it, none signing; the guard refusing the link at another host; the computer's passkey enrolled by it,
    the code the step said; the wait stopped with one approver; a phone added on the page, approved by the computer's
    passkey, joining by its link from its own node and enrolling its passkey; run again, signed, and the wait done."""
    from claude_vm.control import handover  # noqa: TID251

    wait = {"device": COMPUTER, "approvers": 2, "seconds": 0}
    first = {"device": COMPUTER, "node": COMPUTER_NODE}
    said = {"linked": _step(container, address, handover.PASSKEY, first, at=TAILNET_IP)}
    link = str(said["linked"].get("link"))
    if said["linked"].get("signed") is not False or not link.startswith(f"https://{FULL}/enrol#"):
        failed.append(f"the passkey's link is not the tailnet's full name's: {said['linked']}")
    other = {**first, "node": PHONE_NODE}
    said["refused"] = _step(container, address, handover.PASSKEY, other, at=TAILNET_IP)
    if said["refused"].get("ok") is not False or handover.LINK not in str(said["refused"].get("said")):
        failed.append(f"the passkey's step for another node: {said['refused']}")
    said["unformed"] = _step(container, address, handover.APPROVERS, {**wait, "approvers": 3}, at=TAILNET_IP)
    if said["unformed"] != {"ok": False, "said": "The wait's request is not of its form: nothing was done."}:
        failed.append(f"the wait asked for more approvers than it takes: {said['unformed']}")
    said["none"] = _step(container, address, handover.APPROVERS, {**wait, "approvers": 1}, at=TAILNET_IP)
    if (said["none"].get("done"), said["none"].get("signers")) != (False, 0):
        failed.append(f"the wait for the first passkey before it is enrolled: {said['none']}")
    given = {"socket": names.PAGE_SOCKET, "name": FULL, "other": NAME, "computer": COMPUTER_IP, "phone": PHONE_IP}
    given |= {"token": link.partition("#")[2], "kept": PAGE_KEPT}
    page = _json(docker(container, _current_python(), "-I", "-c", PAGE, "computer", json.dumps(given), check=False))
    said["computer"] = page
    if page.get("other host") != 403 or page.get("code") != said["linked"].get("code"):
        failed.append(f"the page's guard at another host, and the first link's code: {page}")
    said["one"] = _step(container, address, handover.APPROVERS, wait, at=TAILNET_IP)
    if not page.get("computer enrolled") or (said["one"].get("done"), said["one"].get("signers")) != (False, 1):
        failed.append(f"the computer's passkey enrolled, and the wait stopped with it alone: {page} {said['one']}")
    page = _json(docker(container, _current_python(), "-I", "-c", PAGE, "phone", json.dumps(given), check=False))
    said["phone"] = page
    if page.get("approved") != "approved" or not page.get("phone device"):
        failed.append(f"the phone added on the page, approved by the computer's passkey: {page}")
    if page.get("joined device") != page.get("phone device") or not page.get("phone enrolled"):
        failed.append(f"the phone joined by its link from its own node, and its passkey enrolled: {page}")
    said["signed"] = _step(container, address, handover.PASSKEY, first, at=TAILNET_IP)
    said["two"] = _step(container, address, handover.APPROVERS, {**wait, "seconds": 30}, at=TAILNET_IP)
    if said["signed"].get("signed") is not True or (said["two"].get("done"), said["two"].get("signers")) != (True, 2):
        failed.append(f"two approvers did not reach the controller: {said['signed']} {said['two']}")
    return said


def saves(container: str, address: str, failed: list[str]) -> dict[str, Any]:
    """Step 10 over the tailnet, the computer's device given as control gives it: a computer's key out of its form
    refused; the computer's alone not kept, the recovery key asked; then kept with the recovery key's (and the key
    holder's computer.keep of the computer's recipient and device); run again, kept and nothing changed."""
    from claude_vm.control import handover  # noqa: TID251
    from claude_vm.control.client import saves as client_saves  # noqa: TID251

    request = {"computer": client_saves.minted()[1], "recovery": None, "device": COMPUTER}
    said = {"refused": _step(container, address, handover.SAVES, {**request, "computer": "age1"}, at=TAILNET_IP)}
    if said["refused"] != {"ok": False, "said": "The saves' request is not of its form: nothing was done."}:
        failed.append(f"the saves' step given no key: {said['refused']}")
    said["unkept"] = _step(container, address, handover.SAVES, request, at=TAILNET_IP)
    kept = {**request, "recovery": client_saves.minted()[1]}
    said |= {run: _step(container, address, handover.SAVES, kept, at=TAILNET_IP) for run in ("kept", "again")}
    found = [said[run].get(field) for run in ("unkept", "kept", "again") for field in ("ok", "kept")]
    if found != [True, False, True, True, True, True] or said["again"].get("changed") is not False:
        failed.append(f"the saves' step stopped, kept and run again: {said['unkept']} {said['kept']} {said['again']}")
    return said


def hands(container: str, address: str, failed: list[str]) -> dict[str, object]:
    """L18i and L18j's last step over the tailnet: refused where the address is on no interface, the updater refusing
    the hand-over and the key, the account and the mark as they were; stopped part way by usermod refusing the expiry
    (the mark written and the key file removed); run again, its ssh refused by the key (KEY_GONE's road); the
    updater's next start expiring the account (updater.closed). Review 605's M1, the PAM order: a key written back to
    the expired account is taken by sshd and the session ended by PAM's account step, ssh's exit 255 with no
    "Permission denied" and the step not run; the updater's next start removes it. The LAN's port 22 answering before
    and not after, the tailnet's after: the connection moved to the tailnet."""
    from claude_vm.control import handover  # noqa: TID251

    account = names.BOOTSTRAP
    keys = f"/home/{account}/.ssh/authorized_keys"
    request = {"name": FULL, "address": address}

    def seen() -> dict[str, str]:
        return {
            "handed": sh(container, f"test -e {names.HANDED} && echo there"),
            "key": "there" if "No such file" not in sh(container, f"ls {keys} 2>&1") else "",
            "expiry": sh(container, f"getent shadow {account} | cut -d: -f8"),
        }

    said: dict[str, object] = {"lan before": _banner(None, address)}
    refused = {**request, "address": UNHELD_ADDRESS}
    said["refused"] = _step(container, address, handover.HAND, refused, at=TAILNET_IP)
    said["refused seen"] = seen()
    unheld = f"The updater did not hand the controller over: No one interface of this machine holds {UNHELD_ADDRESS},"
    if said["refused"].get("ok") is not False or unheld not in str(said["refused"].get("said")):
        failed.append(f"the last step for an address on no interface: {said['refused']}")
    if said["refused seen"] != {"handed": "", "key": "there", "expiry": ""}:
        failed.append(f"the last step refused changed the mark, the key or the expiry: {said['refused seen']}")
    docker(container, "sh", "-c", f"cat > {USERMOD} && chmod 0755 {USERMOD}", given=LOCKED_USERMOD.encode())
    try:
        said["stopped"] = _step(container, address, handover.HAND, request, at=TAILNET_IP)
    finally:
        sh(container, f"rm -f {USERMOD}")
    said["stopped seen"] = seen()
    if said["stopped"].get("ok") is not False or "usermod ended with exit 1" not in str(said["stopped"].get("said")):
        failed.append(f"the last step stopped by usermod: {said['stopped']}")
    if said["stopped seen"] != {"handed": "there", "key": "", "expiry": ""}:
        failed.append(f"after the last step's stop, the mark, the key file and the expiry: {said['stopped seen']}")
    said["again"] = _step(container, address, handover.HAND, request, at=TAILNET_IP)
    if bootstrap.DENIED not in str(said["again"].get("error")):
        failed.append(f"the last step run again was not refused by the key: {said['again']}")
    said["closed"] = _ask(container, names.UPDATER_SOCKET, {"request": "report"}, names.SERVICE)
    if seen() != {"handed": "there", "key": "", "expiry": "1"}:
        failed.append(f"the updater's start did not expire the account the stop left: {seen()}")
    written = f"install -m 0600 -o {account} -g {account} {BOOTSTRAP}/{bootstrap.KEY}.pub {keys}"
    sh(container, written)
    said["written back"] = _step(container, address, handover.HAND, request, at=TAILNET_IP)
    if "ok" in said["written back"] or said["written back"].get("exit") != 255:
        failed.append(f"an expired account was let in by a key written back: {said['written back']}")
    elif bootstrap.DENIED in str(said["written back"].get("error")):
        failed.append(f"sshd refused the key of an expired account, not PAM: {said['written back']}")
    said["report"] = _ask(container, names.UPDATER_SOCKET, {"request": "report"}, names.SERVICE)
    if "No such file" not in sh(container, f"ls {keys} 2>&1"):
        failed.append(f"the updater's start did not remove the key written back: {said['report']}")
    said |= {"lan after": _banner(None, address), "tailnet after": _banner(container, TAILNET_IP)}
    if said["lan before"] != "SSH-2.0-" or said["lan after"] or said["tailnet after"] != "SSH-2.0-":
        failed.append(f"the connection did not move to the tailnet once the LAN's SSH closed: {said}")
    return said


def _fresh(container: str) -> str:
    """The control VM as control finds one it has just made and installed, after the cases before: the service's and
    the key holder's state never made, nothing handed over, the bootstrap account open with its sudo rule where
    cloud-init writes it (CLOUD_INIT_SUDOERS, beside another account's: card L83) and no key (cloud-init's to write),
    and its tailnet's node one that never joined (_seeded); the service's state then."""
    account = names.BOOTSTRAP
    sockets = (names.KEYS_SOCKET_UNIT, names.API_SOCKET_UNIT, names.PAGE_SOCKET_UNIT)
    stopped = (names.SERVICE_UNIT, names.API_SOCKET_UNIT, names.PAGE_SOCKET_UNIT)
    sh(container, f"systemctl stop {' '.join(stopped)}; systemctl stop {names.KEYS_SOCKET_UNIT} {names.KEYS_UNIT}")
    gone = (names.SERVICE_STATE, names.KEYS_STATE, names.HANDED, SUDOERS, f"/home/{account}/.ssh/authorized_keys")
    sh(container, f"rm -rf {' '.join(gone)}; usermod --expiredate '' {account}")
    docker(container, "sh", "-c", f"cat > {CLOUD_INIT_SUDOERS}", given=CLOUD_INIT_RULES.encode())
    sh(container, f"chmod 0440 {CLOUD_INIT_SUDOERS}")
    _seeded(container)
    sh(container, f"systemctl start {' '.join(sockets)} {names.SERVICE_UNIT}")
    return _wait(container, f"systemctl is-active {names.SERVICE_UNIT}", "active")


def _cloud_init(container: str, base: str, vmid: int, stop: threading.Event, seen: dict[str, str]) -> None:
    """cloud-init's part in the control VM control makes at vmid: once its configuration at the fake holds a key
    (sshkeys), that key the one of the account its ciuser names (seen's user), written where that account is one of
    this machine's, then BOOT_FINISHED there for its agent to read."""
    import urllib.error
    import urllib.parse

    while not stop.wait(0.5):
        try:
            config = _pve(base, "GET", f"nodes/{NODE}/qemu/{vmid}/config")["data"]
        except (OSError, ValueError, urllib.error.URLError):
            continue
        public = urllib.parse.unquote(str(config.get("sshkeys") or "")).strip()
        if not public:
            continue
        account = seen["user"] = str(config.get("ciuser") or "")
        keys = f"/home/{account}/.ssh/authorized_keys"
        if re.fullmatch(r"[a-z_][a-z0-9_-]*", account) and sh(container, f"id -u {account} || true").isdigit():
            sh(container, f"install -d -m 0700 -o {account} -g {account} /home/{account}/.ssh")
            docker(container, "sh", "-c", f"cat > {keys}", given=f"{public}\n".encode())
            sh(container, f"chown {account}:{account} {keys}; chmod 0600 {keys}")
        _pve(base, "PUT", "fake/agent-file", vmid=vmid, file=bootstrap.BOOT_FINISHED, content=BOOTED)
        return


def whole(container: str, address: str, scratch: Path, fleet: dict[str, Any], failed: list[str]) -> dict[str, Any]:
    """L18m: aw control itself, at a pseudo-terminal in the computer's namespace (WHOLE), on the fleet the cases before
    made, from a checkout of this one laid as an installed release (its https repository checked for its form alone),
    against the control VM as control finds a new one but for its release (_fresh): its template stage finding the
    fake's template usable, its clone made and booted at the fake (cloud-init's part stood in, for the account ciuser
    names), step 4 finding installs' newer REFUSED running and changing nothing, every question answered, the passkeys
    enrolled at the link's host, the control VM's tailnet name, and the phone added on the page; then the computer's
    fleet record naming the controller, the pool's mark at the fake naming it, the service's imported fleet this one
    and its own ID that controller, the bootstrap key gone from the computer and closed on the control VM, no sudoers
    file naming the account and control saying it took the rule out of cloud-init's (card L83), two approvers, and
    the connection moved to the tailnet: the namespace dials the LAN address from COMPUTER_LAN, which
    is no tailnet node, so a step after the tailnet's dialled there is refused by whois as a real one is."""
    from claude_vm.fleet import mark, paths, record

    base = f"https://{address}:{PVE_PORT}"
    homes = {name: str(folder) for name, folder in _homes(scratch).items()}
    environ = {**homes, paths.VARIABLE: str(scratch / "fleet")}
    home = paths.home(REPO, environ)
    folder = client_state.folder(home)
    said: dict[str, Any] = {"fresh": _fresh(container)}
    _pve(base, "PUT", "pools", poolid=POOL, comment=mark.Mark(fleet["fleet"], mark.NONE).line)
    if said["fresh"] != "active":
        failed.append(f"the service on the control VM made fresh: {said['fresh']}")
    copied(container, scratch, str(scratch), ["."])
    copied(container, REPO, CHECKOUT, ["tools/aw", "lib/claude_vm"])
    made = json.dumps({"version": RELEASE, "repository": REPOSITORY}).encode()
    docker(container, "sh", "-c", f"cat > {CHECKOUT}/{bootstrap.RELEASE_FILE}", given=made)
    sh(container, f"cp {names.SIGNERS} {CHECKOUT}/{bootstrap.SIGNERS}")
    docker(container, "sh", "-c", f"cat > {PAGE_FILE}", given=PAGE.encode())
    vmid = int(_pve(base, "GET", "cluster/nextid")["data"])
    host_key = docker(container, "cat", bootstrap.HOST_KEY) + "\n"
    _pve(base, "PUT", "fake/agent-file", vmid=vmid, file=bootstrap.HOST_KEY, content=host_key)
    _pve(base, "PUT", "fake/agent-file", vmid=vmid, file=bootstrap.BOOT_FINISHED, gone=1)
    lan = f"ip addr replace {COMPUTER_LAN}/32 dev ts1"
    lan += f" && ip route replace {address}/32 via {TAILNET_IP} src {COMPUTER_LAN}"
    sh(container, f"ip netns exec {COMPUTER_NS} sh -c 'ip link set lo up && ip route replace default via {TAILNET_IP}'")
    sh(container, f"ip netns exec {COMPUTER_NS} sh -c '{lan}' && ip route replace {COMPUTER_LAN}/32 dev tailscale0")
    network = sh(container, "ip -o -4 address show dev eth0 | awk '{print $4}'")
    gateway = sh(container, "ip route show default | awk '{print $3}'")
    python = _current_python()
    argv = [python, "-I", f"{CHECKOUT}/tools/aw", "control", "--address", network, "--gateway", gateway, "--no-tpm"]
    own = f"#!/bin/sh\necho {shlex.quote(COMPUTER_STATUS)}\n"
    sh(container, f"mkdir -p {COMPUTER_BIN} && printf %s {shlex.quote(own)} > {COMPUTER_BIN}/tailscale")
    sh(container, f"chmod 0755 {COMPUTER_BIN}/tailscale")
    shown = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
    plain = {"PATH": f"{COMPUTER_BIN}:{shown}", "TERM": "xterm-256color"}
    plain |= {"LANG": "C.UTF-8", "GIT_CONFIG_NOSYSTEM": "1", "BROWSER": ""}
    page = {"socket": names.PAGE_SOCKET, "name": FULL, "other": NAME, "computer": COMPUTER_IP, "phone": PHONE_IP}
    given = {"argv": argv, "env": {**environ, **plain}, "cwd": homes["HOME"], "python": python, "most": 1500}
    given |= {"page": PAGE_FILE, "page_given": {**page, "kept": PAGE_KEPT}, "answers": ANSWERS}
    given |= {"second": " ".join(bootstrap.SECOND.split())}
    stop, booted = threading.Event(), {"user": ""}
    booting = threading.Thread(target=_cloud_init, args=(container, base, vmid, stop, booted), daemon=True)
    booting.start()
    try:
        ran = ("ip", "netns", "exec", COMPUTER_NS, python, "-I", "-c", WHOLE, json.dumps(given))
        said["control"] = _json(docker(container, *ran, check=False, seconds=1800))
    finally:
        stop.set()
        booting.join(timeout=30)
        sh(container, f"rm -f {PAGE_KEPT}")
    ran_said = said["control"]
    asked = list(ran_said.get("asked") or [])
    again = set(asked[len(ASKED) :]) - {"administrator", "password"}
    if ran_said.get("exit") != 0 or asked[: len(ASKED)] != ASKED or again:
        failed.append(f"aw control run whole at a terminal: {ran_said}")
    pages = ran_said.get("pages") or {}
    enrolled = pages.get("computer") or {}
    if booted["user"] != names.BOOTSTRAP:
        failed.append(f"the clone's cloud-init user is not the bootstrap account: {booted}")
    code = ran_said.get("code")
    if not code or not enrolled.get("computer enrolled") or enrolled.get("code") != code:
        failed.append(f"aw control's passkey link and the code its page showed: {code} {enrolled}")
    if ran_said.get("host") != f"{names.CONTROL_VM}.{SUFFIX}":
        failed.append(f"aw control's passkey link is not at the control VM's tailnet name: {ran_said.get('host')}")
    phone = pages.get("phone") or {}
    if phone.get("approved") != "approved" or not phone.get("phone enrolled"):
        failed.append(f"the phone added on the page while aw control waited for its second approver: {phone}")
    client = _json(docker(container, "cat", str(folder / client_state.FILE), check=False))
    controller = client.get("controller")
    held = _json(docker(container, "cat", str(record.path(home)), check=False))
    said["record"] = held
    if not controller or held.get("controller") != controller or held.get("handing_over") is not None:
        failed.append(f"the computer's fleet record does not name the controller {controller}: {held}")
    imported = _json(docker(container, "cat", str(record.path(paths.held(Path(names.SERVICE_STATE)))), check=False))
    own = sh(container, f"cat {names.SERVICE_STATE}/{record.SELF_FILE} 2>&1")
    said["imported"] = {"fleet": imported.get("fleet"), "controller": imported.get("controller"), "own": own}
    if said["imported"] != {"fleet": fleet["fleet"], "controller": controller, "own": controller}:
        failed.append(f"the service's imported fleet and own ID are not this fleet's controller's: {said['imported']}")
    listed = _pve(base, "GET", f"pools?poolid={POOL}")["data"]
    comment = str((listed[0] if isinstance(listed, list) else listed).get("comment") or "")
    named_in = mark.parse(comment)
    said["mark"] = comment
    if named_in is None or (named_in.fleet, named_in.controller) != (fleet["fleet"], controller):
        failed.append(f"the pool's mark at the fake does not name the controller {controller}: {comment}")
    if sh(container, f"test -e {folder / bootstrap.KEY} && echo there") == "there":
        failed.append(f"the bootstrap key is still on the computer, at {folder / bootstrap.KEY}")
    account = names.BOOTSTRAP
    closed = {
        "handed": sh(container, f"test -e {names.HANDED} && echo there"),
        "key": sh(container, f"test -e /home/{account}/.ssh/authorized_keys && echo there"),
        "expiry": sh(container, f"getent shadow {account} | cut -d: -f8"),
    }
    if closed != {"handed": "there", "key": "", "expiry": "1"}:
        failed.append(f"the control VM after aw control's last step: {closed}")
    ruled = {
        "named in": sh(container, f"grep -rl {account} /etc/sudoers.d"),
        "other": sh(container, f"grep -x '{OTHER_SUDOER}' {CLOUD_INIT_SUDOERS}"),
        "visudo": sh(container, "visudo -c >/dev/null && echo valid"),
    }
    if ruled != {"named in": "", "other": OTHER_SUDOER, "visudo": "valid"}:
        failed.append(f"the sudoers files after aw control's last step (card L83): {ruled}")
    removed = f"its sudo rule removed from {CLOUD_INIT_SUDOERS} and the account expired"
    if removed not in str(ran_said.get("said")):
        failed.append(f"aw control did not say where the bootstrap account's sudo rule was removed from: {ran_said}")
    rows = sh(container, f"{python} -I -c {shlex.quote(DEVICES)} {service_store.PATH}")
    if rows != json.dumps([client.get("device"), phone.get("phone device")]):
        failed.append(f"two approvers, this computer and its phone, did not reach the controller: {rows}")
    said |= {"closed": closed, "lan after": _banner(None, address), "tailnet after": _banner(container, TAILNET_IP)}
    if said["lan after"] or said["tailnet after"] != "SSH-2.0-":
        failed.append(f"after aw control the LAN's SSH is not closed, or the tailnet's not open: {said}")
    return said


def handed_over(container: str, failed: list[str]) -> dict[str, object]:
    """L18k and L18l: control's hand-over steps in its order (installs is step 4), each stopped or refused and run
    again: the store and the tailnet over the LAN, then over the tailnet from the computer's own node the computer,
    the name, the passkeys and approvers, the saves, the import of a fleet made and exported at a fake Proxmox here,
    the controller's own read job on it, a deploy and a destroy a computer's device asks of it (L59d), and the
    last step; then (L18m) aw control run whole on that fleet, against the
    control VM made fresh; the stand-ins taken off after."""
    import tempfile

    address = sh(container, "ip -o -4 address show dev eth0 | awk '{print $4}' | cut -d/ -f1")
    said: dict[str, object] = {}
    try:
        _tailnetted(container)
        sh(container, f"[ -e {COMPUTER_KEY} ] || ssh-keygen -q -t ed25519 -N '' -f {COMPUTER_KEY}")
        with tempfile.TemporaryDirectory(prefix="scenario-fleet-") as scratch:
            fleet = _fleet(container, address, Path(scratch))
            said["store"] = stored = stores(container, address, fleet, failed)
            said["tailnet"] = tailnet(container, address, failed)
            said["computer"] = computer(container, address, failed)
            said["name"] = named(container, address, failed)
            said["passkeys"] = passkeys(container, address, failed)
            said["saves"] = saves(container, address, failed)
            said["import"] = imports(container, address, TAILNET_IP, fleet, failed)
            said["job"] = job(container, failed)
            said["deploy"] = deploys(container, address, fleet, stored, failed)
            said["hand"] = hands(container, address, failed)
            said["whole"] = whole(container, address, Path(scratch), fleet, failed)
            sh(container, f"rm -rf {scratch}")
    except (OSError, ValueError, KeyError, SystemExit) as error:
        failed.append(f"the hand-over's steps stopped: {error!r}")
    finally:
        _unhosted(container)
        _untailnetted(container)
    return said


def _recorded(container: str, tag: str) -> None:
    """tag's release record, as the updater writes one last: ORIGIN its repository, its store's path and format this
    checkout's."""
    record = {"version": tag, "repository": ORIGIN, "store": str(service_store.PATH)}
    given = json.dumps({**record, "format": len(service_store.MIGRATIONS)}).encode()
    docker(container, "sh", "-c", f"cat > {install.release_folder(tag)}/{updater.RECORD}", given=given)


def _origin(container: str) -> None:
    """ORIGIN, a bare repository of root's, and WORK, its work tree: this checkout's pyproject.toml and uv.lock, which
    the updater's uv syncs from, and the first release's lib/; and names.PYTHONS holding uv's own CPython of this
    checkout's version (standalone) under uv's key for it (_managed), so that uv's sync finds its Python there and
    downloads none."""
    docker(container, "sh", "-c", f"rm -rf {ORIGIN} {WORK}; git init -q --bare {ORIGIN}; git init -q -b main {WORK}")
    copied(container, REPO, WORK, ["pyproject.toml", "uv.lock", "roles/controller"])
    first = install.release_folder(RELEASE)
    cached = f"find {WORK}/lib -name __pycache__ -prune -exec rm -rf {{}} +"
    docker(container, "sh", "-c", f"cp -a {first}/lib {WORK}/; {cached}")
    copied(container, standalone(), f"{names.PYTHONS}/{_managed()}", ["."])
    docker(container, "chmod", "-R", "go-w", names.PYTHONS)


def _managed() -> str:
    """standalone's Python by uv's key for a Python it manages, the one name it finds one under: its folder's."""
    return standalone().name


def _tagged(container: str, tag: str, public: str, added: str = "") -> None:
    """tag committed in WORK, its tree's control/__init__.py and its signers file each naming it, added put at the end
    of its install.py, the tag signed by SIGNING and pushed to ORIGIN."""
    signing = f"-c gpg.format=ssh -c user.signingkey={SIGNING}"
    docker(container, "sh", "-c", f"cat > {ADDING}", given=added.encode())
    script = (
        f"set -e; cd {WORK}; "
        f"echo '# {tag}' >> lib/claude_vm/control/__init__.py; "
        f"cat {ADDING} >> lib/claude_vm/control/install.py; "
        f"printf '%s\\n' '{PRINCIPAL} namespaces=\"git\" {public}' '# {tag}' > {names.SIGNERS_NAME}; "
        f"git add lib roles pyproject.toml uv.lock {names.SIGNERS_NAME}; git {IDENTITY} commit -q -m {tag}; "
        f"git {IDENTITY} {signing} tag -s -m 'release {tag}' {tag}; "
        f"git push -q {ORIGIN} HEAD:refs/heads/main refs/tags/{tag}"
    )
    docker(container, "sh", "-c", script)


def _same(container: str, one: str, other: str) -> bool:
    return sh(container, f"cmp -s {one} {other} && echo same") == "same"


def _runs_from(container: str, tag: str, failed: list[str]) -> None:
    """Every unit tag's plan writes, its tree's files, its environment's path file (install.LIB_PATH) and its signers
    file installed, and the service and the key holder each running from tag's folder."""
    folder = install.release_folder(tag)
    if sh(container, f"readlink {names.CURRENT}") != folder:
        failed.append(f"after the update to {tag}, {names.CURRENT} is not {folder}")
    systemd = int(sh(container, "systemctl --version").split()[1])
    for unit, text in install.units(tag, NAME, systemd).items():
        if docker(container, "cat", f"{install.SYSTEM_UNITS}/{unit}", check=False) != text.strip():
            failed.append(f"after the update to {tag}, the unit {unit} is not its plan's")
    for each in install.tree(tag):
        if not _same(container, each["src"], each["path"]):
            failed.append(f"after the update to {tag}, the tree's {each['path']} is not its")
    if not _same(container, f"{folder}/{names.SIGNERS_NAME}", names.SIGNERS):
        failed.append(f"after the update to {tag}, {names.SIGNERS} is not its")
    purelib = sh(container, f"{install.python(tag)} -I -c 'import sysconfig; print(sysconfig.get_path(\"purelib\"))'")
    if docker(container, "cat", f"{purelib}/{install.LIB_PATH}", check=False) != f"{folder}/lib":
        failed.append(f"after the update to {tag}, its environment's {install.LIB_PATH} does not name its lib/")
    for unit in (names.SERVICE_UNIT, names.KEYS_UNIT):
        state = _wait(container, f"systemctl is-active {unit}", "active")
        pid = sh(container, f"systemctl show -p MainPID --value {unit}")
        command = sh(container, f"tr '\\0' ' ' < /proc/{pid}/cmdline")
        if state != "active" or not command.startswith(f"{folder}/"):
            failed.append(f"after the update to {tag}, {unit} is {state} and runs {command}")


def _watched(container: str) -> subprocess.Popen[bytes]:
    """WATCH started on container as the service's account by the running release's Python: X21's T3c, a job the
    service's starter asks for the moment the link moves."""
    sh(container, f"rm -rf {WATCHED} {names.JOBS_STATE}/{SWITCH_JOB}")
    asked = [*("docker", "exec", "-u", names.SERVICE, container, install.python(RELEASE), "-I", "-c", WATCH)]
    return subprocess.Popen([*asked, SWITCH_JOB, WATCHED], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def updates(container: str, failed: list[str]) -> dict[str, object]:
    """L17a, L15a: two updates in a row, each to a release the updater fetches from ORIGIN and builds itself, the first
    by the updater's switch, a job the service starts the moment the link moves refused as a busy controller, the
    second by its stopped road (a mark an update cut short left), from the release the first fetched: after each, every
    unit that runs from a release runs from the newest, the job socket listens again, and the second prune takes the
    first alone. L17b: a third, whose install adds a file, refused, the running release named, nothing marked,
    switched or written, and the release it fetched removed."""
    sh(container, f"[ -e {SIGNING} ] || ssh-keygen -q -t ed25519 -N '' -C scenario -f {SIGNING}")
    public = " ".join(docker(container, "cat", f"{SIGNING}.pub").split()[:2])
    allowed = f'{PRINCIPAL} namespaces="git" {public}\n'.encode()
    docker(container, "sh", "-c", f"cat > {names.SIGNERS}", given=allowed)
    _recorded(container, RELEASE)
    _origin(container)
    said: dict[str, object] = {}
    before = RELEASE
    for tag in LATER:
        _tagged(container, tag, public)
        watching = None
        if before == RELEASE:
            watching = _watched(container)
        else:
            mark = json.dumps({"from": before, "to": tag}).encode()
            docker(container, "sh", "-c", f"cat > {names.RELEASES}/{updater.PENDING}", given=mark)
        said[tag] = _ask(container, names.UPDATER_SOCKET, {"request": "update", "version": tag}, names.SERVICE)
        if _unwaited(said[tag]) != {"ok": True, "said": f"{tag} runs; {before} is kept to go back to."}:
            failed.append(f"the update to {tag}: {said[tag]}")
        if watching is not None:
            sh(container, f"touch {WATCHED}")
            said["switch"] = watching.communicate(timeout=120)[0].decode(errors="replace").strip()
            if said["switch"] != api.BUSY:
                failed.append(f"a job started at the switch to {tag}: {said['switch']}")
            sh(container, f"rm -rf {WATCHED} {names.JOBS_STATE}/{SWITCH_JOB}")
        if (listening := sh(container, f"systemctl is-active {names.JOB_SOCKET_UNIT}")) != "active":
            failed.append(f"after the update to {tag}, {names.JOB_SOCKET_UNIT} is {listening}")
        _runs_from(container, tag, failed)
        before = tag
    if (left := sh(container, f"ls {names.RELEASES}").split()) != sorted(LATER):
        failed.append(f"the releases the prune left: {left}")
    pythons = sh(container, f"find {names.PYTHONS} -mindepth 1 -maxdepth 1 -type d -name 'cpython-*' -printf '%f\\n'")
    if pythons.split() != [_managed()]:
        failed.append(f"uv's sync downloaded a Python: {names.PYTHONS} holds {pythons.split()}")
    _tagged(container, REFUSED, public, ADDED)
    said[REFUSED] = _ask(container, names.UPDATER_SOCKET, {"request": "update", "version": REFUSED}, names.SERVICE)
    told = (
        f"{REFUSED}'s install differs from {before}'s in files, which an update does not apply: nothing is changed, "
        f"and {before} runs on."
    )
    if said[REFUSED] != {"ok": False, "said": told}:
        failed.append(f"the update to {REFUSED}, whose install adds a file: {said[REFUSED]}")
    if (left := sorted(sh(container, f"ls -A {names.RELEASES}").split())) != sorted([updater.LOCK, *LATER]):
        failed.append(f"after the refused update to {REFUSED}, the releases' folder holds {left}")
    if sh(container, f"test -e {ADDED_FILE} && echo there") == "there":
        failed.append(f"the refused update to {REFUSED} wrote {ADDED_FILE}")
    _runs_from(container, before, failed)
    return said


def installs(container: str, failed: list[str]) -> dict[str, object]:
    """L18b: REFUSED, which an update refused, installed as control's step 4 installs a release, by its argv and STUB
    over the bootstrap account's SSH with this checkout's updater: taken by its tag, checked and synced, its own role
    run, which writes ADDED_FILE from its own install.py, and current switched to it; run again, nothing changed.
    L46m: git is taken off first, as Ubuntu's minimal cloud image has none, so the updater installs it by apt."""
    account = names.BOOTSTRAP
    sh(container, "DEBIAN_FRONTEND=noninteractive apt-get purge -y -q git >/dev/null 2>&1")
    if sh(container, "command -v git || echo none") != "none":
        failed.append("git is still on the container after its purge, so step 4 cannot show the updater install it")
    sh(
        container,
        f"id {account} >/dev/null 2>&1 || useradd -m -s /bin/bash {account}; "
        f"echo '{account} ALL=(ALL) NOPASSWD:ALL' > {SUDOERS}; chmod 0440 {SUDOERS}; "
        f"mkdir -p -m 0700 {BOOTSTRAP}; [ -e {BOOTSTRAP}/{bootstrap.KEY} ] || "
        f"ssh-keygen -q -t ed25519 -N '' -C {account} -f {BOOTSTRAP}/{bootstrap.KEY}; "
        f"install -d -m 0700 -o {account} -g {account} /home/{account}/.ssh; "
        f"install -m 0600 -o {account} -g {account} {BOOTSTRAP}/{bootstrap.KEY}.pub "
        f"/home/{account}/.ssh/authorized_keys",
    )
    address = sh(container, "ip -o -4 address show dev eth0 | awk '{print $4}' | cut -d/ -f1")
    host_key = " ".join(docker(container, "cat", bootstrap.HOST_KEY).split()[:2])
    pinned = f"{address} {host_key}\n".encode()
    docker(container, "sh", "-c", f"cat > {BOOTSTRAP}/{client_state.KNOWN_HOSTS}", given=pinned)
    request = {
        "version": REFUSED,
        "repository": ORIGIN,
        "signers": docker(container, "cat", names.SIGNERS) + "\n",
        "name": NAME,
        "agents": BRIDGE,
        "address": address,
    }
    files = {name: (REPO / "lib" / "claude_vm" / name).read_text(encoding="utf-8") for name in bootstrap.SENT}
    given = json.dumps({"files": files, "request": request}).encode()
    asked = ["docker", "exec", "-i", "-u", "root", container, *bootstrap.argv(Path(BOOTSTRAP), address)]
    said: dict[str, object] = {}
    for run in ("install", "again"):
        done = subprocess.run(asked, input=given, capture_output=True, timeout=1800, check=False)
        said[run] = bootstrap.answered(done.stdout) or {"unread": done.stdout.decode(errors="replace")[-600:]}
        said[f"{run} error"] = done.stderr.decode(errors="replace")[-600:]
    installed = said["install"]
    if not (isinstance(installed, dict) and installed.get("ok") and installed.get("release") == REFUSED):
        failed.append(f"step 4's install of {REFUSED}: {said['install']} {said['install error']}")
    if sh(container, f"test -e {ADDED_FILE} && echo there") != "there":
        failed.append(f"step 4's install of {REFUSED} did not write {ADDED_FILE}, which its own install.py adds")
    if sh(container, f"dpkg-query -W -f '${{Status}}' {updater.GIT} 2>&1") != "install ok installed":
        failed.append(f"step 4 left no {updater.GIT} installed, which the updater installs where the image has none")
    _runs_from(container, REFUSED, failed)
    nothing = {"ok": True, "said": f"{REFUSED} runs, installed as its role has it: nothing changed."}
    if _unwaited(said["again"]) != {**nothing, "release": REFUSED, "changed": 0}:
        failed.append(f"step 4 run again: {said['again']} {said['again error']}")
    return said


def _export(folder: Path, fleet: dict[str, bytes]) -> tuple[bytes, str]:
    """A control VM's export as control's backup makes one: a store of the service's that knows REBUILDER and keeps a
    row of the trail, a key holder's store made with REBUILD_PASSPHRASE and the fleet's folder fleet (card L78), sealed
    to a key made here; and that key."""
    import asyncio

    from claude_vm.control.job import backup as exporting  # noqa: TID251
    from claude_vm.control.keys import store as keys_store  # noqa: TID251
    from claude_vm.control.service import audit, saves  # noqa: TID251
    from claude_vm.fleet import export, sealed
    from claude_vm.secret import Secret

    added = "INSERT INTO devices (name, kind, public_key, fingerprint, added_at) VALUES (?, 'computer', ?, ?, 1)"

    key = sealed.age().x25519.Identity.generate()
    saved = "INSERT INTO settings (name, value, changed_at) VALUES (?, ?, 1)"

    async def made() -> None:
        async with await service_store.Store.open(folder / "store.sqlite") as opened:
            await opened.write(lambda each: each.execute(added, (REBUILDER, f"ssh-ed25519 {REBUILDER}", "SHA256:r")))
            await opened.write(lambda each: each.execute(saved, (saves.RECIPIENTS, str(key.to_public()))))
            entry = audit.Entry(1, REBUILDER, "scenario.rebuild", audit.ADMITTED, "a row of the trail")
            await opened.write(lambda each: audit.append(entry, 1, each))

    asyncio.run(made())
    store = (folder / "store.sqlite").read_bytes()
    holder = keys_store.Store.create(folder / "keys", {keys_store.PASSPHRASE: Secret(REBUILD_PASSPHRASE)})
    head = dict(exporting.head(store))
    plain = exporting.archive(export.packed(store), holder.exported(), head, time.time(), folder=fleet)
    return exporting.sealed(plain, (str(key.to_public()),)), str(key)


def restore_asked(found: Any, controller: str, computer: str) -> tuple[dict[str, Any], bytes]:
    """The restore's request for the export found and the bytes after its line, as control sends it (bootstrap's
    restored): the scenario's rebuilder its device, the control VM's own ID controller (card L72), and computer the
    recipient of the key that opened the export (card L73)."""
    from claude_vm.control import rebuilt  # noqa: TID251

    request = {"passphrase": REBUILD_PASSPHRASE, "machine": False, "secrets": {}, "device": REBUILDER}
    return rebuilt.framed({**request, "controller": controller, "computer": computer}, found)


def rebuilds(container: str, failed: list[str]) -> dict[str, object]:
    """L46o: control --rebuild's restore onto a control VM whose service never started, its state folder never made
    by the unit's StateDirectory= (the service and the key holder stopped and their state folders taken off): the
    restore makes the folder as the unit does and writes the export's store there, the fleet's folder the import left,
    which the export carries and the restore puts back whole (card L78), and the control VM's own ID the import kept
    (card L72), and the service starts on it; the key holder keeps the rebuilding computer and the recipient of its
    key, which opened the export (card L73)."""
    import base64
    import tempfile

    from claude_vm.control import rebuilt, restore  # noqa: TID251
    from claude_vm.control.keys import service as keys_service  # noqa: TID251
    from claude_vm.fleet import record, sealed
    from claude_vm.secret import Secret

    # The release current names, the last case's: the scenario's first release is pruned by then.
    python = f"{names.CURRENT}/{updater.ENVIRONMENT}/bin/python"
    held = _json(docker(container, python, "-I", "-c", READ_FOLDER, names.SERVICE_STATE, check=False))
    if record.FILE not in held:
        failed.append(f"the import left no {record.FILE} in the controller's fleet's folder to export: {sorted(held)}")
    fleet_folder = f"{names.SERVICE_STATE}/fleet"
    folder_stat = _stat(container, fleet_folder)
    fleet = {str(name): base64.b64decode(str(text)) for name, text in held.items()}
    with tempfile.TemporaryDirectory(prefix="rebuild-") as scratch:
        data, key = _export(Path(scratch), fleet)
    found = restore.opened(data, [Secret(key)])
    own = f"{names.SERVICE_STATE}/{record.SELF_FILE}"
    controller = sh(container, f"cat {own} 2>&1")
    computer = str(sealed.age().x25519.Identity.from_str(key).to_public())
    sized, tail = restore_asked(found, controller, computer)
    # The key holder stopped once the service is: a service stopping may ask it, its socket starting it again.
    stopped = (names.SERVICE_UNIT, names.API_SOCKET_UNIT, names.PAGE_SOCKET_UNIT)
    sh(container, f"systemctl stop {' '.join(stopped)}; systemctl stop {names.KEYS_UNIT}")
    sh(container, f"rm -rf {names.SERVICE_STATE} {names.KEYS_STATE}")
    if sh(container, f"test -e {names.SERVICE_STATE} && echo there") == "there":
        failed.append(f"{names.SERVICE_STATE} is still there, so the rebuild cannot meet a service that never started")
    asked = ["docker", "exec", "-i", "-u", "root", container, python, "-I", "-m", "claude_vm.control.handover"]
    given = rebuilt.line(sized, tail)
    done = subprocess.run([*asked, "restore"], input=given, capture_output=True, timeout=900, check=False)
    said = _json(done.stdout.decode(errors="replace").strip().splitlines()[-1] if done.stdout.strip() else "")
    if not said.get("ok"):
        failed.append(f"the rebuild's restore: {said} {done.stderr.decode(errors='replace')[-600:]}")
    # Read before the start: StateDirectory= chowns and chmods the folder at each start, which would hide the restore's.
    seen = {"folder": _stat(container, names.SERVICE_STATE), "store": _stat(container, str(service_store.PATH))}
    seen |= {"id": sh(container, f"cat {own} 2>&1"), "own": _stat(container, own)}
    seen |= {"fleet": _json(docker(container, python, "-I", "-c", READ_FOLDER, names.SERVICE_STATE, check=False))}
    seen |= {"fleet folder": _stat(container, fleet_folder)}
    sh(container, f"systemctl start {names.API_SOCKET_UNIT} {names.PAGE_SOCKET_UNIT} {names.SERVICE_UNIT}")
    seen |= {
        "active": sh(container, f"systemctl is-active {names.SERVICE_UNIT}"),
        "imported": docker(container, python, "-I", "-c", READ_IMPORTED, str(service_store.PATH), check=False),
        "computer": _json(sh(container, f"cat {names.KEYS_STATE}/{keys_service.COMPUTER}")),
    }
    owner = f"{names.SERVICE} {names.SERVICE}"
    wanted = {"folder": f"{owner} 700", "store": f"{owner} 600", "active": "active", "imported": found.digest}
    wanted |= {"id": controller, "own": f"{owner} 600", "fleet": held, "fleet folder": folder_stat}
    wanted["computer"] = {"format": keys_service.COMPUTER_FORMAT, "device": REBUILDER, "recipient": computer}
    if seen != wanted:
        failed.append(f"after the rebuild, the service's folder, store and unit: {seen}, not {wanted}")
    return {"restore": said, "seen": seen}


def verify(container: str) -> dict[str, object]:
    failed: list[str] = []
    accounts(container, failed)
    owned(container, failed)
    running(container, failed)
    current(container, failed)
    sshd(container, failed)
    said = bridge(container, failed)
    said |= {"jump": jump(container, failed)}
    said |= {"ends": ends(container, failed)}
    refusals(container, failed)
    said |= services(container, failed)
    said |= updates(container, failed)
    said |= {"installs": installs(container, failed)}
    said |= {"handed over": handed_over(container, failed)}
    said |= {"rebuilds": rebuilds(container, failed)}
    pushes(container, failed)
    journal = ""
    if failed:
        journal = sh(container, "journalctl --no-pager -o cat -u 'aw-*' | tail -40")
    return {"failed": failed, "said": said, "journal": journal.splitlines()}


def main(argv: list[str]) -> int:
    steps = {"release": release, "stop": stop, "resume": resume}
    if len(argv) != 2 or argv[0] not in (*steps, "verify"):
        print("usage: driver.py release|stop|resume|verify <container>", file=sys.stderr)
        return 2
    if argv[0] in steps:
        print(json.dumps(steps[argv[0]](argv[1])))
        return 0
    found = verify(argv[1])
    print(json.dumps(found))
    return 1 if found["failed"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
