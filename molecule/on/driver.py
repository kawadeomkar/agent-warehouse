"""The on scenario's driver: control --on run whole against the built command, in containers as machines (card L20i,
docs/architecture/testing.md §11.3, docs/architecture/engine/11-control.md §16.11), in experiment M-4's (X71's) and
X72's style.

Five containers boot systemd: the computer, the controller's machine and three adopted machines, on a LAN of the
scenario's own; the computer and the controller's machine are on a tailnet of their own too, the computer at its node's
address. The computer is the person's: their account and key, a fleet with no Proxmox host whose machines.yml lists the
three machines and whose vault holds the sudo password on-c's owner asks, and a copy of this checkout laid as an
installed release (its release.json naming a repository of the controller's machine's own, served there over HTTPS by
tests/molecule/fake_github_api.py with a tag signed by a key of the run's own), from which `aw control --on` runs at a
pseudo-terminal (docker exec -t), every question answered as a person answers it.

prepare.yml runs `driver.py prepare <state>`: the machines' sshd, the person's account on the controller's machine (its
sudo asks a password), the owner's on each adopted machine with its marker naming this fleet and no controller and its
key files in X72's shapes (on-c's sshd reading no key file for a login from the controller's machine, M-4's C5f's end),
the release's repository, the tailnet's stand-ins (tests/molecule/fake_tailscale.sh as tailscale, tailscaled masked) and
the computer. converge.yml runs `driver.py converge <state>`: the second machine stopped, then the first run, whole.
verify.yml runs `driver.py verify <state>`: one line of JSON, the cases that failed among it, exit 0 only where none
did: the first run's states and the controller's machine's, the owner's edit of the controller's line, the second
machine started and the third's sshd and sudo put back, the run again, then its states. Nothing reaches a real
controller, tailnet, passkey, Proxmox or Anthropic: the browser and its passkeys are molecule/controller/driver.py's
(PAGE), the release's packages and uv are PyPI's and the machines' apt sources Ubuntu's, Tailscale's and GitHub CLI's,
as the controller scenario's.
"""

from __future__ import annotations

import datetime
import importlib.util
import json
import os
import re
import select
import shlex
import subprocess
import sys
import sysconfig
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "lib"))

from claude_vm.control import adopted, bootstrap, names
from claude_vm.control.client import taken
from claude_vm.engine import init
from claude_vm.guest import keylines, marker
from claude_vm.guest.helper import keylines_read

_SPEC = importlib.util.spec_from_file_location("controller_driver", REPO / "molecule" / "controller" / "driver.py")
assert _SPEC is not None and _SPEC.loader is not None
controller = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(controller)
docker, sh, copied = controller.docker, controller.sh, controller.copied

CONTROLLER = "agent-warehouse-on-controller"
COMPUTER = "agent-warehouse-on-computer"
MACHINES = {"on-a": "agent-warehouse-on-a", "on-b": "agent-warehouse-on-b", "on-c": "agent-warehouse-on-c"}
STOPPED = "on-b"
# the machine whose sshd refuses the controller's login in the first run (M-4's C5f's end) and whose sudo asks the
# vault's password then, so that the computer's reads and undo as root on it take that password (review 722's L9); a
# machine whose sudo asks one is never handed over (machine.prove's sudo -n true, review 663's M6), so both are put back
# before the run again
REFUSING = "on-c"
# molecule.yml's addresses on the LAN; the tailnet's are the controller scenario's
CONTROLLER_LAN = "198.51.100.10"
COMPUTER_LAN = "198.51.100.20"
TAILNET = "100.101.102.0/24"
LAN = {"on-a": "198.51.100.11", "on-b": "198.51.100.12", "on-c": "198.51.100.13"}
TAILNET_IP, COMPUTER_IP, PHONE_IP = controller.TAILNET_IP, controller.COMPUTER_IP, controller.PHONE_IP
MACHINE = "on-ctl"
YOU = "you"
YOURS = f"/home/{YOU}"
PROGRAM = f"{YOURS}/program"
FLEET = f"{YOURS}/fleet"
COMPUTER_PYTHON = "/opt/on-computer"
COMPUTER_VENV = "/opt/on-computer-venv"
PERSON = "person"
PERSON_PASSWORD = "a made up sudo password of the scenario's person"
OWNER = "owner"
OWNER_PASSWORD = "a made up sudo password of the scenario's owner"
# REFUSING's sshd reads no key file for a login from the controller's machine: the hand-over's line goes on the file
# sshd reads for the computer's connection (keylines.add), and the controller's proof is refused (M-4's C5f's end)
REFUSES = "/etc/ssh/sshd_config.d/10-on-refuses.conf"
REFUSED = f"Match Address {CONTROLLER_LAN},{TAILNET}\n    AuthorizedKeysFile none\n"
TAG = "0.0.0-on"
PORT = 8443
GIT_ROOT = "/root/on-git"
WORK = "/root/on-work"
SIGNING = "/root/on-release-key"
PRINCIPAL = "releases@on.scenario.invalid"
REPOSITORY = f"https://127.0.0.1:{PORT}/scenario/agent-warehouse.git"
FAKE = "/root/on-fake"
PYTHON = "/root/on-python"
RELEASES_UNIT = "on-releases"
CA = "/usr/local/share/ca-certificates/on-releases.crt"
EXPORT_PASSPHRASE = "a made up passphrase of the scenario's export"
STORE_PASSPHRASE = "a made up passphrase of the scenario's key holder"
RUN_MOST = 900.0
# What of the machine's own its owner keeps (L20g's own): a firewall's and unattended upgrades' packages, as they were
MACHINE_WIDE = (
    "dpkg-query -W -f '${Package} ${Status}\\n' nftables unattended-upgrades 2>/dev/null | grep 'ok installed$'"
)
PACKAGES = ("openssh-server", "sudo", "iproute2", "ca-certificates")
# X72's shapes of the owner's files: a comment, the person's key, a blank line, a laptop's key with options, a closing
# comment; on-a's last line without its newline (M-4's C6h), on-b's file a link into ~/dotfiles, 0644 in a ~/.ssh of
# 0755 (C6e, C6i)
SHAPED = "# the owner's keys\n{person}\n\n{laptop_options} {laptop} laptop\n# end"
LAPTOP_OPTIONS = 'restrict,from="198.51.100.0/24",no-pty'
EDITED = 'restrict,from="*",no-pty {key} the owner renamed it'
ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b[()][0-9A-Za-z]|\x1b[=>78]|\r")
LINK = re.compile(r"(https://[^\s#]+/enrol#\S+)")
CODE = re.compile(r"shows the code (.+?), and enrol")


def _ips(container: str) -> dict[str, str]:
    """Each IPv4 address container holds, by its interface's name."""
    found = sh(container, "ip -o -4 address show | awk '{print $2, $4}'")
    return {address.partition("/")[0]: name for name, address in (row.split() for row in found.splitlines())}


def _key(folder: Path, name: str) -> str:
    """The public line of an ed25519 key of the run's own at folder/name, made where it is not there."""
    private = folder / name
    if not private.exists():
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", name, "-f", str(private)], check=True)
    return " ".join(private.with_suffix(".pub").read_text().split()[:2])


def _environ() -> list[str]:
    """The computer's environment for its person's commands, as docker exec's -e words: their own home and fleet."""
    environ = {"HOME": YOURS, "USER": YOU, "LOGNAME": YOU, "LANG": "C.UTF-8", "TERM": "xterm"}
    environ |= {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "AGENT_WAREHOUSE_HOME": FLEET}
    return [word for name, value in environ.items() for word in ("-e", f"{name}={value}")]


def _yours(script: str, *argv: str) -> str:
    """script run by the computer's Python as its person, this checkout's lib/ first on its path: what it printed."""
    line = f"import sys; sys.path.insert(0, {PROGRAM + '/lib'!r})\n{script}"
    asked = ["docker", "exec", "-u", YOU, "-w", PROGRAM, *_environ(), COMPUTER]
    asked += [f"{COMPUTER_VENV}/bin/python3", "-I", "-c", line, *argv]
    done = subprocess.run(asked, capture_output=True, text=True, timeout=300, check=False)
    if done.returncode != 0:
        raise SystemExit(f"the computer's script ended with {done.returncode}: {done.stderr[-2000:]}")
    return done.stdout.strip()


def _signers(public: str) -> str:
    return f'{PRINCIPAL} namespaces="git" {public}\n'


def _machine(container: str) -> None:
    """A machine's sshd from Ubuntu's archive, its host keys its own, started."""
    missing = sh(container, f"dpkg-query -W -f '${{Status}}\\n' {' '.join(PACKAGES)} 2>&1 | grep -vc 'install ok'")
    if missing != "0":
        line = f"apt-get update -q >/dev/null && apt-get install -y -q --no-install-recommends {' '.join(PACKAGES)}"
        docker(container, "sh", "-c", f"DEBIAN_FRONTEND=noninteractive {line} >/dev/null", seconds=900)
    sh(container, "systemctl enable --now ssh.socket >/dev/null 2>&1 || systemctl enable --now ssh >/dev/null 2>&1")
    controller._wait(container, "ss -Hltn 'sport = :22' | head -n 1 | cut -c1-6", "LISTEN")


def _host_key(container: str) -> str:
    return " ".join(docker(container, "cat", bootstrap.HOST_KEY).split()[:2])


def _releases(state: Path) -> str:
    """The release's repository on the controller's machine: this checkout's pyproject.toml, uv.lock, roles/controller
    and lib/ committed with the signers file, TAG signed by SIGNING, in GIT_ROOT's bare repository, served by the fake
    GitHub over HTTPS at REPOSITORY under a certificate of tests/unit/pki.py's that the machine's trust store holds; and
    names.PYTHONS holding uv's own CPython of this checkout's version under uv's key for it, as the controller
    scenario's, so that uv downloads none. The signers file's text."""
    sys.path.insert(0, str(REPO / "tests" / "unit"))
    from pki import proxmox_pki

    container = CONTROLLER
    sh(container, f"[ -e {SIGNING} ] || ssh-keygen -q -t ed25519 -N '' -C on -f {SIGNING}")
    signers = _signers(" ".join(docker(container, "cat", f"{SIGNING}.pub").split()[:2]))
    sh(container, f"rm -rf {WORK} {GIT_ROOT}; mkdir -p {GIT_ROOT}; git init -q -b main {WORK}")
    copied(container, REPO, WORK, ["pyproject.toml", "uv.lock", "roles/controller", "lib/claude_vm"])
    docker(container, "sh", "-c", f"cat > {WORK}/{names.SIGNERS_NAME}", given=signers.encode())
    identity = controller.IDENTITY
    script = (
        f"set -e; cd {WORK}; rm -f .scenario-*; git add -A; git {identity} commit -q -m {TAG}; "
        f"git {identity} -c gpg.format=ssh -c user.signingkey={SIGNING} tag -s -m 'release {TAG}' {TAG}; "
        f"git clone -q --bare {WORK} {GIT_ROOT}/agent-warehouse.git"
    )
    docker(container, "sh", "-c", script)
    pki = proxmox_pki(state / "pki", key_usage=True, address="127.0.0.1")
    docker(container, "mkdir", "-p", FAKE)
    for name, data in (
        ("cert.pem", Path(pki["cert"]).read_bytes()),
        ("key.pem", Path(pki["key"]).read_bytes()),
        ("fake_github_api.py", (REPO / "tests" / "molecule" / "fake_github_api.py").read_bytes()),
    ):
        docker(container, "sh", "-c", f"cat > {FAKE}/{name}", given=data)
    docker(container, "sh", "-c", f"cat > {CA} && update-ca-certificates >/dev/null", given=pki["ca"].encode())
    copied(container, controller.standalone(), PYTHON, ["."])
    served = (f"{FAKE}/fake_github_api.py", str(PORT), "--tls", f"{FAKE}/cert.pem", f"{FAKE}/key.pem", "--public-read")
    served += ("scenario", GIT_ROOT, "agent-warehouse")
    sh(container, f"systemctl stop {RELEASES_UNIT} 2>/dev/null")
    docker(container, "systemd-run", f"--unit={RELEASES_UNIT}", "--collect", f"{PYTHON}/bin/python3", "-I", *served)
    listed = f"git ls-remote {REPOSITORY} refs/tags/{TAG} 2>&1 | cut -f2"
    if controller._wait(container, listed, f"refs/tags/{TAG}") != f"refs/tags/{TAG}":
        raise SystemExit(f"the release's repository did not answer: {sh(container, listed)}")
    copied(container, controller.standalone(), f"{names.PYTHONS}/{controller._managed()}", ["."])
    docker(container, "chmod", "-R", "go-w", names.PYTHONS)
    return signers


def _tailnet() -> None:
    """The tailnet's stand-ins on the controller's machine: fake_tailscale.sh as tailscale (the controller scenario's
    TAILSCALE_RUN), its state seeded with the controller's node, its suffix and the computer's and the phone's nodes
    for whois; tailscaled masked, so that the package's own daemon never starts; and the tailnet's interface named
    tailscale0, as Tailscale names its own."""
    container = CONTROLLER
    sh(container, "systemctl mask tailscaled.service >/dev/null 2>&1")
    fake = (REPO / "tests" / "molecule" / "fake_tailscale.sh").read_bytes()
    docker(container, "sh", "-c", f"cat > {controller.FAKE_TAILSCALE}", given=fake)
    docker(container, "sh", "-c", f"cat > {controller.TAILSCALE}", given=controller.TAILSCALE_RUN.encode())
    state = controller.TAILNET_STATE
    seeds = {"node-id": controller.CONTROL_NODE, "suffix": controller.SUFFIX, "ip": TAILNET_IP}
    for address, node in ((COMPUTER_IP, controller.COMPUTER_NODE), (PHONE_IP, controller.PHONE_NODE)):
        seeds[f"whois/{address}"] = f"{node}\n{controller.PERSON}\n"
    sh(container, f"chmod 0755 {controller.FAKE_TAILSCALE} {controller.TAILSCALE}; rm -rf {state}")
    sh(container, f"mkdir -p {state}/whois")
    for name, text in seeds.items():
        docker(container, "sh", "-c", f"cat > {state}/{name}", given=text.encode())
    sh(container, f"chmod -R a+rX {state}")
    held = _ips(container).get(TAILNET_IP)
    if held is None:
        raise SystemExit(f"{container} holds no {TAILNET_IP}: {_ips(container)}")
    if held != "tailscale0":
        docker(container, "sh", "-c", f"ip link set {held} down && ip link set {held} name tailscale0")
        docker(container, "ip", "link", "set", "tailscale0", "up")


def _account(container: str, user: str, public: str, rule: str | None = "") -> None:
    """user's account on container, public its one key; rule its sudoers line where given, in the sudo group where it
    is empty, and no sudo where it is None."""
    sh(container, f"id {user} >/dev/null 2>&1 || useradd -m -s /bin/bash {user}")
    if rule is None:
        pass
    elif rule:
        path = f"/etc/sudoers.d/90-{user}"
        docker(container, "sh", "-c", f"cat > {path} && chmod 0440 {path}", given=f"{rule}\n".encode())
    else:
        sh(container, f"usermod -aG sudo {user}")
    if public:
        keys = f"/home/{user}/.ssh"
        sh(container, f"install -d -m 0700 -o {user} -g {user} {keys}")
        docker(container, "sh", "-c", f"cat > {keys}/authorized_keys", given=f"{public}\n".encode())
        sh(container, f"chown {user}:{user} {keys}/authorized_keys; chmod 0600 {keys}/authorized_keys")


def _refuses(container: str, refusing: bool) -> None:
    """container's sudo asking the owner's password and its sshd refusing every key of a login from the controller's
    machine (REFUSED), or, refusing false, its sudo asking none and its sshd as Ubuntu lays it; sshd restarted."""
    rule = f"{OWNER} ALL=(ALL) ALL" if refusing else f"{OWNER} ALL=(ALL) NOPASSWD:ALL"
    _account(container, OWNER, "", rule)
    laid = f"cat > {REFUSES}" if refusing else f"rm -f {REFUSES}"
    laid += " && install -d -m 0755 /run/sshd && /usr/sbin/sshd -t && systemctl restart ssh.service"
    docker(container, "sh", "-c", laid, given=REFUSED.encode())
    controller._wait(container, "ss -Hltn 'sport = :22' | head -n 1 | cut -c1-6", "LISTEN")


def _owner(name: str, fleet: str, public: str, laptop: str) -> None:
    """The owner's account on an adopted machine: sudo asking nothing (M-4's), its key files in X72's shapes, and its
    marker naming fleet and no controller, written as the machine's console writes it; on REFUSING, its password
    OWNER_PASSWORD, the vault's, which its sudo asks, and sshd refusing the controller's login (_refuses)."""
    container = MACHINES[name]
    _account(container, OWNER, "", f"{OWNER} ALL=(ALL) NOPASSWD:ALL")
    if name == REFUSING:
        docker(container, "chpasswd", given=f"{OWNER}:{OWNER_PASSWORD}\n".encode())
    text = SHAPED.format(person=public, laptop=laptop, laptop_options=LAPTOP_OPTIONS)
    home = f"/home/{OWNER}"
    if name == REFUSING:
        sh(container, f"install -d -m 0700 -o {OWNER} -g {OWNER} {home}/.ssh")
        docker(container, "sh", "-c", f"cat > {home}/.ssh/authorized_keys", given=f"{text}\n".encode())
        sh(container, f"chown {OWNER}:{OWNER} {home}/.ssh/authorized_keys; chmod 0600 {home}/.ssh/authorized_keys")
        _refuses(container, True)
    elif name == STOPPED:
        sh(container, f"install -d -m 0755 -o {OWNER} -g {OWNER} {home}/.ssh {home}/dotfiles")
        target = f"{home}/dotfiles/authorized_keys"
        docker(container, "sh", "-c", f"cat > {target}", given=f"{text}\n".encode())
        sh(container, f"chown {OWNER}:{OWNER} {target}; chmod 0644 {target}")
        sh(container, f"ln -sfn ../dotfiles/authorized_keys {home}/.ssh/authorized_keys")
    else:
        sh(container, f"install -d -m 0700 -o {OWNER} -g {OWNER} {home}/.ssh")
        docker(container, "sh", "-c", f"cat > {home}/.ssh/authorized_keys", given=text.encode())
        sh(container, f"chown {OWNER}:{OWNER} {home}/.ssh/authorized_keys; chmod 0600 {home}/.ssh/authorized_keys")
    written = marker.render(name, datetime.date.today(), fleet)
    laid = f"mkdir -p {marker.PATH.rpartition('/')[0]} && cat > {marker.PATH} && chmod 0644 {marker.PATH}"
    docker(container, "sh", "-c", laid, given=written)


# The computer's fleet, made new by the product's own writers as the unit tests make one (test_control_on.py's
# _hostless): its record, its vault with the machines' sudo password (vm_password), machines.yml and each machine's
# host key filed under its identity
MADE = """
import json
from claude_vm.fleet import machines, paths, record, sealed, vaultkey
from claude_vm.secret import Secret
from claude_vm.ssh import hostkeys, runner
listed, keys = sys.argv[1], json.loads(sys.argv[2])
home = paths.home(sys.argv[3])
paths.fleet_dir(home).mkdir(parents=True, exist_ok=True)
record.write(home, record.first(record.new_id()))
key = vaultkey.make_key(paths.key_file(home))
sealed.create(home, key)
sealed.put(home, key, "vm_password", Secret(sys.argv[5]))
(paths.fleet_dir(home) / machines.FILE).write_text(listed)
known = str(runner.KNOWN_HOSTS).replace("~", sys.argv[4], 1)
for name, key in keys.items():
    hostkeys.file(known, runner.listed_identity(name), hostkeys.parse(key), paths.state(home))
print(record.read(home).fleet)
"""
# What the computer's record holds: its controller, and the machines a hand-over under way has left
RECORDED = """
import json
from claude_vm.fleet import paths, record
found = record.read(paths.home(sys.argv[1]))
over = found.handing_over
print(json.dumps({"controller": found.controller, "handing over": list(over.machines) if over else None}))
"""


def _computer(signers: str, laptop: str) -> dict[str, Any]:
    """The computer: its person's account and key, ~/.ssh/config naming the controller's machine, the controller's
    tailnet name in /etc/hosts (MagicDNS's stand-in), a virtualenv of uv's CPython with this environment's packages,
    this checkout laid as an installed release (its release.json naming TAG at REPOSITORY, its signers file the run's
    signing key's alone), and its fleet of the two machines with no Proxmox host."""
    _account(COMPUTER, YOU, "", None)
    sh(COMPUTER, f"install -d -m 0700 -o {YOU} -g {YOU} {YOURS}/.ssh")
    made = f"[ -e {YOURS}/.ssh/id_ed25519 ] || ssh-keygen -q -t ed25519 -N '' -C {YOU} -f {YOURS}/.ssh/id_ed25519"
    sh(COMPUTER, made, user=YOU)
    public = " ".join(docker(COMPUTER, "cat", f"{YOURS}/.ssh/id_ed25519.pub").split()[:2])
    full = f"{MACHINE}.{controller.SUFFIX}"
    sh(COMPUTER, f"grep -q ' {full}$' /etc/hosts || echo '{TAILNET_IP} {full}' >> /etc/hosts")
    config = f"Host {MACHINE}\n  HostName {CONTROLLER_LAN}\n  User {PERSON}\n  Port 22\n"
    docker(COMPUTER, "sh", "-c", f"cat > {YOURS}/.ssh/config", given=config.encode(), user=YOU)
    copied(COMPUTER, controller.standalone(), COMPUTER_PYTHON, ["."])
    sh(COMPUTER, f"[ -e {COMPUTER_VENV} ] || {COMPUTER_PYTHON}/bin/python3 -m venv --without-pip {COMPUTER_VENV}")
    asked = "import sysconfig; print(sysconfig.get_path('purelib'))"
    there = docker(COMPUTER, f"{COMPUTER_VENV}/bin/python3", "-I", "-c", asked)
    copied(COMPUTER, Path(sysconfig.get_path("purelib")), there, ["."])
    listed = subprocess.run(
        ["git", "-C", str(REPO), "ls-files", "-co", "--exclude-standard", "-z"], capture_output=True, check=True
    ).stdout
    files = [name for name in listed.decode().split("\0") if name and (REPO / name).is_file()]
    packed = subprocess.run(["tar", "-C", str(REPO), "-cf", "-", *files], capture_output=True, check=True).stdout
    sh(COMPUTER, f"rm -rf {PROGRAM}; install -d -o {YOU} -g {YOU} {PROGRAM}")
    docker(COMPUTER, "tar", "-C", PROGRAM, "--no-same-owner", "-xf", "-", given=packed, user=YOU)
    release = json.dumps({"version": TAG, "repository": REPOSITORY}) + "\n"
    docker(COMPUTER, "sh", "-c", f"cat > {PROGRAM}/{bootstrap.RELEASE_FILE}", given=release.encode(), user=YOU)
    docker(COMPUTER, "sh", "-c", f"cat > {PROGRAM}/{names.SIGNERS_NAME}", given=signers.encode(), user=YOU)
    machines_yml = "".join(f"{name}:\n  address: {LAN[name]}\n  user: {OWNER}\n" for name in MACHINES)
    keys = json.dumps({name: _host_key(container) for name, container in MACHINES.items()})
    sh(COMPUTER, f"rm -rf {FLEET}")
    fleet = _yours(MADE, machines_yml, keys, PROGRAM, YOURS, OWNER_PASSWORD)
    return {"fleet": fleet, "person": public, "laptop": laptop}


def _person_sshd() -> str:
    """What sshd on the controller's machine applies to the person's login from the computer: its password lines."""
    asked = f"/usr/sbin/sshd -T -C user={PERSON},host={MACHINE},addr={COMPUTER_LAN}"
    lines = "'^(passwordauthentication|kbdinteractiveauthentication) '"
    return sh(CONTROLLER, f"install -d -m 0755 /run/sshd && {asked} | grep -E {lines}")


def prepare(state: Path) -> dict[str, object]:
    """Every machine's sshd; the controller's machine's person, release repository and tailnet; the computer; each
    adopted machine's owner and marker."""
    subprocess.run(["rm", "-rf", str(state)], check=True)
    state.mkdir(parents=True)
    laptop = _key(state / "keys", "laptop")
    for container in (CONTROLLER, COMPUTER, *MACHINES.values()):
        _machine(container)
    sh(CONTROLLER, "DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends git >/dev/null")
    _tailnet()
    signers = _releases(state)
    told = _computer(signers, laptop)
    _account(CONTROLLER, PERSON, told["person"])
    docker(CONTROLLER, "chpasswd", given=f"{PERSON}:{PERSON_PASSWORD}\n".encode())
    for name in MACHINES:
        _owner(name, told["fleet"], told["person"], laptop)
    told["machine wide"] = sh(CONTROLLER, MACHINE_WIDE)
    told["person sshd"] = _person_sshd()
    if len(told["person sshd"].splitlines()) != 2:
        raise SystemExit(f"sshd -T on the controller's machine said no password lines: {told['person sshd']!r}")
    told["refusing"] = {"keys": _file(MACHINES[REFUSING], _keys_file(REFUSING))}
    told["refusing"]["marker"] = _file(MACHINES[REFUSING], marker.PATH)
    (state / "on.json").write_text(json.dumps(told))
    return {"changed": True, "fleet": told["fleet"]}


class Asked:
    """A question the run asks, by its words, and the answer typed to it: a function of the transcript so far where the
    answer is the run's own to work out (the passkey's link)."""

    def __init__(self, words: str, answer: str | Callable[[str], str], most: int = 1) -> None:
        self.words, self.answer, self.most, self.taken = " ".join(words.split()), answer, most, 0


def _plain(raw: bytes) -> str:
    return " ".join(ANSI.sub("", raw.decode(errors="replace")).split())


def _run(state: Path, label: str, questions: list[Asked]) -> dict[str, Any]:
    """aw control --on MACHINE run by the computer's person at a pseudo-terminal 1000 columns wide (docker exec's -t),
    each question answered once it is asked, its transcript kept at state/<label>.txt as it grows: its exit status, the
    questions asked and how it ended. Past RUN_MOST (a question no Asked answers waits that long) it is killed, on the
    computer too."""
    import fcntl
    import pty
    import struct
    import termios

    argv = ["docker", "exec", "-it", "-u", YOU, "-w", PROGRAM, *_environ(), COMPUTER]
    argv += [f"{COMPUTER_VENV}/bin/python3", "-I", "tools/aw", "control", "--on", MACHINE]
    pid, fd = pty.fork()
    if pid == 0:
        try:
            fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", 60, 1000, 0, 0))
            os.execvp(argv[0], argv)
        finally:
            os._exit(127)
    raw = bytearray()
    asked: list[str] = []
    deadline = time.monotonic() + RUN_MOST
    kept = (state / f"{label}.txt").open("w")
    try:
        while time.monotonic() < deadline:
            ready, _, _ = select.select([fd], [], [], 0.2)
            if ready:
                try:
                    chunk = os.read(fd, 65536)
                except OSError:
                    break
                if not chunk:
                    break
                raw += chunk
                kept.write(ANSI.sub("", chunk.decode(errors="replace")))
                kept.flush()
            plain = _plain(bytes(raw))
            for question in questions:
                if question.taken < question.most and plain.count(question.words) > question.taken:
                    question.taken += 1
                    asked.append(question.words)
                    answer = question.answer if isinstance(question.answer, str) else question.answer(plain)
                    time.sleep(0.5)
                    os.write(fd, f"{answer}\r".encode())
        else:
            os.kill(pid, 9)
            sh(COMPUTER, f"pkill -KILL -u {YOU}")
    finally:
        _, status = os.waitpid(pid, 0)
        os.close(fd)
        kept.close()
    text = ANSI.sub("", raw.decode(errors="replace"))
    (state / f"{label}.txt").write_text(text)
    return {"exit": os.waitstatus_to_exitcode(status), "asked": asked, "tail": " ".join(text.split())[-1500:]}


def _paged(state: Path, plain: str, said: dict[str, Any]) -> str:
    """The passkey's link the run shows, opened by molecule/controller/driver.py's browser and passkeys stood in at the
    page's socket as Serve forwards it, from the computer's node; then a phone added on the page, approved by that
    passkey and enrolled from the phone's node, as SECOND asks: yes, the answer to LINK_ASKED."""
    links, codes = LINK.findall(plain), CODE.findall(plain)
    link = links[-1] if links else ""
    full = link.removeprefix("https://").partition("/")[0]
    given = {"socket": names.PAGE_SOCKET, "name": full, "other": controller.NAME, "computer": COMPUTER_IP}
    given |= {"phone": PHONE_IP, "token": link.partition("#")[2], "kept": controller.PAGE_KEPT}
    python = controller._current_python()
    for part in ("computer", "phone"):
        page = docker(CONTROLLER, python, "-I", "-c", controller.PAGE, part, json.dumps(given), check=False)
        said[part] = controller._json(page)
    sh(CONTROLLER, f"rm -f {controller.PAGE_KEPT}")
    said["code said"] = codes[-1] if codes else ""
    return "yes"


def _questions(state: Path, said: dict[str, Any]) -> list[Asked]:
    """Every question a first run of control --on asks, with the person's answers."""
    from claude_vm.control import on

    noun, line = on.spoken(MACHINE, {"on": MACHINE})
    return [
        Asked(on.INSTALL_ASK, "yes"),
        Asked(bootstrap.EXPORT_ASK, EXPORT_PASSPHRASE),
        Asked(bootstrap.EXPORT_AGAIN, EXPORT_PASSPHRASE),
        Asked(on.SUDO_ASK.format(machine=MACHINE, account=names.BOOTSTRAP), PERSON_PASSWORD),
        Asked(bootstrap.worded(bootstrap.PASSPHRASE, noun, line), STORE_PASSPHRASE),
        Asked(bootstrap.AGAIN, STORE_PASSPHRASE),
        Asked(bootstrap.worded(bootstrap.HTTPS_ASKED.format(name=MACHINE), noun, line), "yes"),
        Asked(bootstrap.worded(bootstrap.TAILNET_KEY, noun, line), controller.TAGGED_KEY),
        Asked(bootstrap.LINK_ASKED, lambda plain: _paged(state, plain, said)),
        Asked(bootstrap.RECOVERY_ASKED, "yes"),
    ]


def converge(state: Path) -> dict[str, object]:
    """The second machine stopped, as M-4's C3 left one off; then control --on's first run, whole."""
    subprocess.run(["docker", "stop", MACHINES[STOPPED]], capture_output=True, check=False, timeout=120)
    said: dict[str, Any] = {}
    ran = _run(state, "first", _questions(state, said))
    (state / "first.json").write_text(json.dumps({**ran, "page": said}))
    return {"changed": True, "exit": ran["exit"], "asked": ran["asked"], "tail": ran["tail"]}


def _file(container: str, path: str) -> dict[str, str]:
    """path on container: its bytes (base64), its owner, group and mode, its modification time, and the link it is."""
    line = (
        f"stat -L -c '%U %G %a %Y' {shlex.quote(path)} 2>/dev/null; readlink {shlex.quote(path)} 2>/dev/null || echo -;"
        f" base64 -w0 {shlex.quote(path)} 2>/dev/null"
    )
    rows = sh(container, line).split("\n")
    rows += [""] * (3 - len(rows))
    return {"stat": rows[0], "link": rows[1], "data": rows[2]}


def _text(container: str, path: str) -> str:
    import base64

    return base64.b64decode(_file(container, path)["data"] or b"").decode(errors="replace")


def _keys_file(name: str) -> str:
    home = f"/home/{OWNER}"
    return f"{home}/dotfiles/authorized_keys" if name == STOPPED else f"{home}/.ssh/authorized_keys"


def _seen() -> dict[str, Any]:
    """What each machine and the computer's record hold now."""
    seen: dict[str, Any] = {"record": json.loads(_yours(RECORDED, PROGRAM))}
    for name, container in MACHINES.items():
        seen[name] = {
            "marker": _text(container, marker.PATH),
            "keys": _file(container, _keys_file(name)),
            "ssh": sh(container, f"stat -c '%a' /home/{OWNER}/.ssh"),
            "link": sh(container, f"readlink /home/{OWNER}/.ssh/authorized_keys || echo -"),
        }
    return seen


def _person_in(name: str) -> str:
    """Whether the person's own key still logs in to name as the owner (M-4's C7, the person's key never touched), or
    to the controller's machine as the person where name is MACHINE (review 722's M1)."""
    at = f"{PERSON}@{CONTROLLER_LAN}" if name == MACHINE else f"{OWNER}@{LAN[name]}"
    asked = "ssh -F none -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=no"
    asked += f" -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -i ~/.ssh/id_ed25519 {at} echo in"
    return sh(COMPUTER, f"{asked} 2>&1 | tail -c 300", user=YOU)


def _controller_cases(told: dict[str, Any], when: str, failed: list[str]) -> None:
    """The controller's machine as the controller scenario checks its own (review 722's M1), under own: its accounts,
    folders, files, unit texts and inputs install.plan names, every unit it starts active, systemd holding each text
    as written; and the machine still the person's, their login to it as before and sshd's password lines for it as
    prepare found them."""
    from claude_vm.control import install

    lost = len(failed)
    controller.accounts(CONTROLLER, failed)
    given = json.loads(docker(CONTROLLER, "cat", names.INPUTS))
    if given.get("own") is not True:
        failed.append(f"{names.INPUTS} holds {given}, not own")
    for folder in install.folders():
        found = controller._stat(CONTROLLER, folder["path"])
        if found != f"{folder['owner']} {folder['group']} {int(folder['mode'], 8):o}":
            failed.append(f"the folder {folder['path']}: {found}")
    files = (*install.tree(TAG), *install.files(given["agents"], given["owner"], given["listen"], True))
    for each in (*files, install.inputs(**given)):
        found = controller._stat(CONTROLLER, each["path"])
        if found != f"{names.ROOT} {names.ROOT} {int(each['mode'], 8):o}":
            failed.append(f"the file {each['path']}: {found}")
    if writable := sh(CONTROLLER, f"find {names.TREE} -perm /022 -o ! -user {names.ROOT}"):
        failed.append(f"the tree's entries another account could write: {writable}")
    systemd = int(sh(CONTROLLER, "systemctl --version").split()[1])
    for unit, text in install.units(TAG, given["name"], systemd).items():
        held = docker(CONTROLLER, "cat", f"{install.SYSTEM_UNITS}/{unit}", check=False)
        if unit == names.FIREWALL_UNIT and held:
            failed.append(f"the unit {unit} is written on a machine of the person's own")
        elif unit != names.FIREWALL_UNIT and held != text.strip():
            failed.append(f"the unit {unit} is not install.py's")
    for unit in install.RESTARTED:
        read = f"systemctl show {unit} --timestamp=unix --property=ExecMainStartTimestamp --value"
        began = sh(CONTROLLER, read).removeprefix("@")
        wrote = sh(CONTROLLER, f"stat -c %Y {install.SYSTEM_UNITS}/{unit}")
        if not (began.isdigit() and wrote.isdigit() and int(began) >= int(wrote)):
            failed.append(f"{unit} runs a process started at {began!r}, before its unit's write at {wrote}")
    started = [unit for unit in install.STARTED if unit != names.FIREWALL_UNIT]
    for unit in (*started, *install.RESTARTED, names.SSH_AGENT_UNIT):
        if (active := sh(CONTROLLER, f"systemctl is-active {unit}")) != "active":
            failed.append(f"on the controller's machine {unit} is {active}")
    loaded = [unit for unit in names.UNITS if "@." not in unit and unit != names.FIREWALL_UNIT]
    held = sh(CONTROLLER, f"systemctl show --property=NeedDaemonReload --value {' '.join(loaded)}").split()
    if held != ["no"] * len(loaded):
        failed.append(f"systemd holds an older text of one of {loaded}: {held}")
    if (person := _person_in(MACHINE)) != "in":
        failed.append(f"the person's own key no longer logs in to {MACHINE}: {person}")
    if (applied := _person_sshd()) != told["person sshd"]:
        failed.append(f"sshd's password lines for the person are {applied!r}, not {told['person sshd']!r}")
    failed[lost:] = [f"{when}: {each}" for each in failed[lost:]]


def _lines_of(text: str, fleet: str, controller_id: str) -> tuple[list[str], list[str]]:
    """text's lines naming fleet and controller_id (keylines.PRODUCT): the controller's, its key bare, and the read
    job's (card L84), keylines_read.read_line's shape on OWNER's account with ~/projects as its folder."""
    comment = keylines.PRODUCT.format(fleet=fleet, controller=controller_id)
    ours: list[str] = []
    read: list[str] = []
    for row in text.splitlines():
        found = keylines_read.parsed(row)
        if found is None or found[2] != comment:
            continue
        if not found[1] and row == " ".join([*row.split()[:2], comment]):
            ours.append(row)
        gate = keylines_read.READER.fullmatch(" ".join(row.split(" ")[:-3]))
        if keylines_read.read_line(row, OWNER, found) and gate and gate[3] == f"/home/{OWNER}/projects":
            read.append(row)
    return ours, read


def _taken(text: str, before: str, fleet: str, controller_id: str) -> tuple[str, str] | None:
    """The controller's line and the read job's where text is before byte for byte, a newline, then each once in that
    order, their keys two; else None."""
    ours, read = _lines_of(text, fleet, controller_id)
    if len(ours) != 1 or len(read) != 1 or text != f"{before}\n{ours[0]}\n{read[0]}\n":
        return None
    keys = [keylines_read.parsed(each) for each in (*ours, *read)]
    return (ours[0], read[0]) if keys[0] and keys[1] and keys[0][0] != keys[1][0] else None


NOT_THERE = (
    init.POOL_S,
    "pool's mark",
    "Proxmox",
    "control --rebuild",
    "Signing in as the host's administrator",
    "cloud-init writes back",
    " 0 VMs'",
    " 0 hosts'",
    "Every VM the hand-over handed",
)


def _words(state: Path, label: str, wanted: list[str], failed: list[str], unsaid: Sequence[str] = ()) -> None:
    """The run label's transcript, its whitespace one space: each of wanted said, and none of NOT_THERE (card L86) nor
    of unsaid: the pool's whence and mark, Proxmox, control --rebuild, a host's sign-in, cloud-init writing back, a
    count of nought of VMs or hosts, and the VMs handed."""
    plain = " ".join((state / f"{label}.txt").read_text().split())
    failed += [f"the {label} run says {each!r}, which is not there" for each in (*NOT_THERE, *unsaid) if each in plain]
    failed += [f"the {label} run does not say {each!r}" for each in wanted if each not in plain]


def _first_cases(state: Path, told: dict[str, Any], failed: list[str]) -> dict[str, Any]:
    """After the first run, the second machine off and the third refusing the controller's login: the run ended saying
    so, the first machine handed over (its marker naming the controller, its key file the old bytes, a newline put after
    the old last line, the controller's line and the read job's, its mode and owner kept), the third's proof undone (its
    key file the old bytes, owner and mode, the undo's write its time; its marker as it was), the computer's record
    naming the controller and handing the second and third over; the controller's machine installed as the controller
    scenario's, the person's still, and its bootstrap account closed."""
    first = json.loads((state / "first.json").read_text())
    seen = _seen()
    controller_id = seen["record"]["controller"]
    if first["exit"] in (0, None) or STOPPED not in first["tail"] or REFUSING not in first["tail"]:
        ended = f"{first['exit']}: {first['tail'][-600:]}"
        failed.append(f"the first run, {STOPPED} off and {REFUSING} refusing, ended {ended}")
    over = seen["record"].get("handing over") or []
    if sorted(over) != [STOPPED, REFUSING] or controller_id in (None, "none"):
        failed.append(f"the computer's record after the first run: {seen['record']}")
    # the refused proof and its undo said: the computer's reads as root on REFUSING took the vault's password first
    whole = " ".join((state / "first.txt").read_text().split())
    if f"{REFUSING}: the controller's login was not proved" not in whole or adopted.UNDONE not in whole:
        failed.append(f"the first run does not say {REFUSING}'s proof was refused and its line taken out again")
    held = told["refusing"]
    keys = seen[REFUSING]["keys"]
    if (keys["data"], keys["link"], keys["stat"].split()[:3]) != (held["keys"]["data"], "-", [OWNER, OWNER, "600"]):
        failed.append(f"{REFUSING}'s key file after its refused proof: {keys}, not {held['keys']}")
    if _file(MACHINES[REFUSING], marker.PATH) != held["marker"]:
        failed.append(f"{REFUSING}'s marker after its refused proof: {seen[REFUSING]['marker']}")
    fleet = told["fleet"]
    named = marker.render("on-a", datetime.date.today(), fleet, controller=controller_id).decode().splitlines()[1:]
    if _text(MACHINES["on-a"], marker.PATH).splitlines()[1:] != named:
        failed.append(f"on-a's marker after the first run: {seen['on-a']['marker']}")
    before = SHAPED.format(person=told["person"], laptop=told["laptop"], laptop_options=LAPTOP_OPTIONS)
    text = _text(MACHINES["on-a"], _keys_file("on-a"))
    if _taken(text, before, fleet, controller_id) is None:
        failed.append(f"on-a's key file is not the old bytes, a newline, the controller's and the read job's: {text!r}")
    if seen["on-a"]["keys"]["stat"].split()[:3] != [OWNER, OWNER, "600"]:
        failed.append(f"on-a's key file's owner and mode: {seen['on-a']['keys']}")
    again = f"aw control --on {MACHINE} run again"
    if again not in first["tail"] or "aw aw " in first["tail"]:
        failed.append(f"the first run does not say its run again as {again!r}: {first['tail'][-600:]}")
    if f"The account {names.BOOTSTRAP} stays on {MACHINE}" in first["tail"]:
        failed.append(f"the first run says {names.BOOTSTRAP} stays, which its last step closed: {first['tail'][-300:]}")
    if "password is required" not in (asks := sh(MACHINES[REFUSING], "sudo -n true 2>&1", user=OWNER)):
        failed.append(f"{REFUSING}'s sudo asks no password, so the vault's goes untried: {asks!r}")
    for name in ("on-a", REFUSING):
        if (person := _person_in(name)) != "in":
            failed.append(f"the person's own key no longer logs in to {name}: {person}")
    _controller_cases(told, "after the first run", failed)
    expiry = sh(CONTROLLER, f"getent shadow {names.BOOTSTRAP} | cut -d: -f8")
    keys = sh(CONTROLLER, f"ls /home/{names.BOOTSTRAP}/.ssh/authorized_keys 2>&1")
    rule = sh(CONTROLLER, f"test -e {names.BOOTSTRAP_RULE} || echo gone")
    if expiry != "1" or "No such file" not in keys or rule != "gone":
        failed.append(f"the bootstrap account is not closed: expiry {expiry!r}, {keys}")
    if sh(CONTROLLER, MACHINE_WIDE) != told["machine wide"]:
        failed.append("control --on installed a machine-wide firewall or unattended-upgrades on the person's machine")
    if (page := first.get("page", {})).get("code said") != page.get("computer", {}).get("code"):
        failed.append(f"the passkey's page showed another code than the run said: {page}")
    from claude_vm.control import on

    noun, line = on.spoken(MACHINE, {"on": MACHINE})
    left = ", ".join(over)
    still = bootstrap.worded(adopted._still(over), noun, line)
    wanted = [still, f"The adopted machines {left} are still to hand over", bootstrap.FORGOTTEN_ON]
    wanted += [f"(its controller, {controller_id}, {adopted.WHENCE})", on.SECOND_ALONE.strip()]
    wanted += [on.UNREACHED_ALONE.strip(), bootstrap.EXPORTING_ALONE.partition("}")[2]]
    one = bootstrap.worded(adopted._said(adopted.STILL_ONE, names=left), noun, line)
    _words(state, "first", wanted, failed, (one, f"The adopted machine {left} is"))
    return {"first": first, "seen": seen}


def _again_cases(state: Path, told: dict[str, Any], controller_id: str, failed: list[str]) -> dict[str, Any]:
    """The owner's edit of the controller's line on on-a (M-4's C6a and C6b), the second machine started and the third's
    sshd and sudo put back, then control --on run again: it asks nothing, finishes the second machine (its link kept
    and its target the old bytes and the two lines, its mode and its folder's kept, its marker naming the controller)
    and the third (the old bytes and the two lines, its marker naming the controller), finds on-a's edited line by its
    key and writes nothing there (same bytes and time), the computer's record names the controller with nothing left
    to hand over, and the controller's machine is as after the first run."""
    fleet = told["fleet"]
    container = MACHINES["on-a"]
    text = _text(container, _keys_file("on-a"))
    found = _lines_of(text, fleet, controller_id)[0]
    if len(found) != 1:
        failed.append(f"on-a holds no one line of the controller's to edit: {text!r}")
        return {}
    edited = text.replace(found[0], EDITED.format(key=" ".join(found[0].split()[:2])))
    docker(container, "sh", "-c", f"cat > {_keys_file('on-a')}", given=edited.encode(), user=OWNER)
    a_before = _file(container, _keys_file("on-a"))
    a_marker = _file(container, marker.PATH)
    subprocess.run(["docker", "start", MACHINES[STOPPED]], capture_output=True, check=False, timeout=120)
    booted = "systemctl is-system-running 2>/dev/null | grep -cE 'running|degraded'"
    controller._wait(MACHINES[STOPPED], booted, "1", 240)
    controller._wait(MACHINES[STOPPED], "ss -Hltn 'sport = :22' | head -n 1 | cut -c1-6", "LISTEN")
    before = SHAPED.format(person=told["person"], laptop=told["laptop"], laptop_options=LAPTOP_OPTIONS)
    if _text(MACHINES[STOPPED], marker.PATH).splitlines()[1:] != [f"fleet={fleet}", "controller=none"]:
        failed.append(f"{STOPPED}'s marker after the first run, it off: {_text(MACHINES[STOPPED], marker.PATH)}")
    if (kept := _text(MACHINES[STOPPED], _keys_file(STOPPED))) != f"{before}\n":
        failed.append(f"{STOPPED}'s key file after the first run, it off: {kept!r}")
    _refuses(MACHINES[REFUSING], False)
    said: dict[str, Any] = {}
    again = _run(state, "again", _questions(state, said))
    seen = _seen()
    if again["exit"] != 0 or again["asked"]:
        failed.append(f"control --on run again ended {again['exit']}, asking {again['asked']}: {again['tail'][-600:]}")
    if seen["record"] != {"controller": controller_id, "handing over": None}:
        failed.append(f"the computer's record after the run again: {seen['record']}")
    if _file(container, _keys_file("on-a")) != a_before or _file(container, marker.PATH) != a_marker:
        failed.append(f"the run again wrote on-a, whose line the owner edited: {seen['on-a']}")
    text = _text(MACHINES[STOPPED], _keys_file(STOPPED))
    if _taken(text, before, fleet, controller_id) is None:
        failed.append(f"{STOPPED}'s key file after the run again: {text!r}")
    b = seen[STOPPED]
    kept = b["link"] == "../dotfiles/authorized_keys" and b["ssh"] == "755"
    if not kept or b["keys"]["stat"].split()[:3] != [OWNER, OWNER, "644"]:
        failed.append(f"{STOPPED}'s link, its target's mode or its folder's after the run again: {b}")
    if b["marker"].splitlines()[1:] != [f"fleet={fleet}", f"controller={controller_id}"]:
        failed.append(f"{STOPPED}'s marker after the run again: {b['marker']}")
    text = _text(MACHINES[REFUSING], _keys_file(REFUSING))
    if _taken(text, before, fleet, controller_id) is None:
        failed.append(f"{REFUSING}'s key file after the run again: {text!r}")
    if seen[REFUSING]["marker"].splitlines()[1:] != [f"fleet={fleet}", f"controller={controller_id}"]:
        failed.append(f"{REFUSING}'s marker after the run again: {seen[REFUSING]['marker']}")
    for name in MACHINES:
        if _person_in(name) != "in":
            failed.append(f"the person's own key no longer logs in to {name} after the run again")
    _controller_cases(told, "after the run again", failed)
    _words(state, "again", [taken.UNVAULTED_ALONE.split("{")[0].rstrip()], failed)
    return {"again": again, "seen": seen}


def verify(state: Path) -> dict[str, object]:
    told = json.loads((state / "on.json").read_text())
    told["laptop"] = " ".join((state / "keys" / "laptop.pub").read_text().split()[:2])
    failed: list[str] = []
    said: dict[str, object] = {}
    try:
        said["first"] = _first_cases(state, told, failed)
        controller_id = said["first"]["seen"]["record"]["controller"]  # type: ignore[index]
        if controller_id not in (None, "none"):
            said["again"] = _again_cases(state, told, str(controller_id), failed)
    except (OSError, ValueError, KeyError, SystemExit, subprocess.SubprocessError) as error:
        failed.append(f"the cases stopped: {error!r}")
    (state / "verify.json").write_text(json.dumps(said, default=str))
    return {"failed": failed}


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[1] not in ("prepare", "converge", "verify"):
        print("usage: driver.py prepare|converge|verify <state folder>", file=sys.stderr)
        return 2
    state = Path(argv[2])
    done = {"prepare": prepare, "converge": converge, "verify": verify}[argv[1]](state)
    print(json.dumps(done, default=str))
    return 1 if done.get("failed") else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
