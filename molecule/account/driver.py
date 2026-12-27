"""The account scenario's driver: the helper's account verbs run as root on a container that boots systemd, with a
real sshd, sudo, logind and userdel, through `docker exec` and through the container's own ssh as the engine runs them
on a machine (card L20d, experiment X73; docs/architecture/testing.md §11.3).

prepare.yml runs `driver.py prepare <container>`: sshd, logind and three keys (the person's, a controller's, an old
one's), and two accounts of the owner's, one with sudo and one without. converge.yml runs `driver.py make <container>`:
account-make as root with the person's key, one line of JSON, whether anything changed. verify.yml runs `driver.py
verify <container>`: X73's five items, the refusal of an account the product did not make and control --on's
bootstrap account made by bootstrap-make through the owner's sudo (card L20g), each answer read as
guest/account.py reads it; one line of JSON, the cases that failed among it, and exit 0 only where none did.
"""

from __future__ import annotations

import json
import shlex
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "lib"))

from claude_vm.guest import account, bundle, remote

ACCOUNT = account.ACCOUNT
KEYS = "/root/aw-account-keys"
OWNER, BARE = "owner", "bare"
NAMES = ("person", "controller", "old")
PACKAGES = "openssh-server openssh-client sudo iproute2 procps dbus libpam-systemd"
SSH = (
    "ssh -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o BatchMode=yes -o IdentitiesOnly=yes"
    " -o LogLevel=ERROR -o ConnectTimeout=20"
)
SECONDS = 20.0


def sh(container: str, command: str, *, check: bool = True) -> str:
    """command run by sh on container as root: what it printed, stripped. CalledProcessError where it failed."""
    argv = ["docker", "exec", container, "sh", "-c", command]
    done = subprocess.run(argv, capture_output=True, text=True, timeout=600, check=check)
    return done.stdout.strip()


def said(container: str, command: str) -> str:
    """command run by sh on container as root: "" where it exited 0, else its status and what it said on stderr."""
    argv = ["docker", "exec", container, "sh", "-c", command]
    done = subprocess.run(argv, capture_output=True, text=True, timeout=600, check=False)
    return "" if done.returncode == 0 else f"{done.returncode}: {done.stderr.strip()[-400:]}"


def ok(container: str, command: str) -> bool:
    """Whether command run by sh on container as root exited 0."""
    argv = ["docker", "exec", container, "sh", "-c", command]
    return subprocess.run(argv, capture_output=True, timeout=120, check=False).returncode == 0


FROM = "/usr/local/sbin/aw-from-port"
PENALTIES = "/etc/ssh/sshd_config.d/10-aw-account-scenario.conf"
RELAY = """import os, select, socket, sys
port, host, to = int(sys.argv[1]), sys.argv[2], int(sys.argv[3])
link = socket.socket()
link.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
link.bind(("127.0.0.1", port))
link.connect((host, to))
while True:
    ready = select.select([0, link], [], [])[0]
    data = os.read(0, 65536) if 0 in ready else link.recv(65536)
    if not data:
        break
    if 0 in ready:
        link.sendall(data)
    else:
        os.write(1, data)
"""
HOLD = """import socket, sys, time
there = socket.create_server(("127.0.0.1", 0))
link = socket.socket()
link.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
link.bind(("127.0.0.1", int(sys.argv[1])))
link.connect(there.getsockname())
kept = there.accept()
time.sleep(600)
"""
THROUGH = """import socket, time
there = socket.create_server(("127.0.0.1", 47000))
for _ in range(200):
    try:
        link = socket.create_connection(("127.0.0.1", 47001))
        break
    except OSError:
        time.sleep(0.1)
kept = there.accept()
time.sleep(600)
"""

# Whether a logind session is closing: its State read one by one, as systemd 259's list-sessions prints no state.
CLOSING = "loginctl list-sessions --no-legend | awk '{print $1}' | xargs -rn1 loginctl show-session -p State --value"
CLOSING += " | grep -qx closing"


def login(key: str, user: str = ACCOUNT, port: int | None = None, host: str = "127.0.0.1", extra: str = "") -> str:
    """ssh as user at host with key and the options extra, from the client port port where given (through FROM)."""
    relay = f' -o "ProxyCommand=python3 {FROM} {port} %h %p"' if port else ""
    return f"{SSH}{relay}{extra} -i {KEYS}/{key} {user}@{host}"


def verb(
    container: str, name: str, asked: object, *, via: tuple[str, str] | None = None, how: str = "", under: str = ""
) -> remote.Outcome:
    """name run with asked by the helper's script on container: as root by docker exec, or through via, (key, user),
    a login of the container's own ssh with the options how, under sudo -n there; under, a command it runs under;
    its outcome as remote.py gives one."""
    command = [*shlex.split(under), *bundle.command()]  # noqa: TID251
    started = " ".join(shlex.quote(word) for word in command)
    argv = ["docker", "exec", "-i", container]
    argv += ["sh", "-c", f"{login(*via, extra=how)} {shlex.quote('sudo -n ' + started)}"] if via else command
    script = bundle.script([name], asked).encode()  # noqa: TID251
    done = subprocess.run(argv, input=script, capture_output=True, timeout=120, check=False)
    lines = done.stdout.decode().splitlines()
    if lines[:1] != [bundle.STARTED]:
        return remote.NotRun(done.stderr.decode(errors="replace").strip(), sudo=via is not None)
    return remote.Answer(done.returncode, tuple(json.loads(line) for line in lines[1:]), done.stderr.decode())


def behind(container: str, name: str, asked: object, key: str, how: str) -> account.Outcome:
    """name run with asked under sudo -n by what a login of key's, with the options how, left behind (setsid -f), its
    ssh gone by then: its outcome, read from the files it wrote once it ended."""
    files = "/run/aw-behind"
    started = " ".join(shlex.quote(word) for word in bundle.command())  # noqa: TID251
    inner = f"{started} < {files}.in > {files}.out 2> {files}.err; echo $? > {files}.rc"
    put = ["docker", "exec", "-i", container, "sh", "-c", f"rm -f {files}.*; cat > {files}.in"]
    subprocess.run(put, input=bundle.script([name], asked).encode(), capture_output=True, timeout=60, check=True)  # noqa: TID251
    left = shlex.quote(f"sudo -n setsid -f sh -c {shlex.quote(inner)} >/dev/null 2>&1 </dev/null")
    sh(container, f"{login(key, extra=how)} {left}")
    if not waited(lambda: ok(container, f"test -s {files}.rc")):
        return account.outcome(name, remote.NotRun("no outcome written", sudo=True))
    lines = sh(container, f"cat {files}.out").splitlines()
    code, said = int(sh(container, f"cat {files}.rc")), sh(container, f"cat {files}.err")
    if lines[:1] != [bundle.STARTED]:
        return account.outcome(name, remote.NotRun(said, sudo=True))
    return account.outcome(name, remote.Answer(code, tuple(json.loads(line) for line in lines[1:]), said))


def public(container: str, key: str) -> str:
    return sh(container, f"cat {KEYS}/{key}.pub")


def printed(container: str, key: str) -> str:
    return sh(container, f"ssh-keygen -lf {KEYS}/{key}.pub").split()[1]


def opened(
    container: str, key: str, seconds: int, user: str = ACCOUNT, port: int | None = None, first: str = "", **how: str
) -> bool:
    """A session of key's as user held open in the background (from port where given, as how gives login its host
    and options), running first, then sleeping seconds there: whether it came up."""
    command = shlex.quote(f"{first}sleep {seconds}")
    argv = ["docker", "exec", "-d", container, "sh", "-c", f"{login(key, user, port, **how)} {command}"]
    subprocess.run(argv, capture_output=True, timeout=60, check=True)
    return waited(lambda: ok(container, f"pgrep -u {user} -f 'sleep {seconds}'"))


def alive(container: str, seconds: int, user: str = ACCOUNT) -> bool:
    """Whether the client of user's session sleeping seconds still runs: its connection is open. The pattern's first
    letter is bracketed, so that the shell running pgrep, whose command line holds it, is never matched."""
    return ok(container, f"pgrep -u root -f '[{user[0]}]{user[1:]}@[0-9.]* .*sleep {seconds}'")


def waited(check: Callable[[], bool], seconds: float = SECONDS) -> bool:
    until = time.monotonic() + seconds
    while not check():
        if time.monotonic() > until:
            return False
        time.sleep(0.1)
    return True


def logs_in(container: str, key: str, user: str = ACCOUNT) -> bool:
    """Whether key logs in to user and has root there with no password."""
    return ok(container, f"{login(key, user)} sudo -n true")


def prepare(container: str) -> None:
    """sshd and logind running, the three keys, and the owner's two accounts, each taking the person's key; sshd's
    per-source penalties off where it has them (OpenSSH 9.8 and later), every login here coming from one address."""
    sh(container, f"apt-get update -q && DEBIAN_FRONTEND=noninteractive apt-get install -y -q {PACKAGES}")
    sh(container, "systemctl disable --now ssh.socket >/dev/null 2>&1 || true; mkdir -p /run/sshd")
    # The cases' refused logins would shut 127.0.0.1 out of the logins after them (OpenSSH 10 on 26.04, card L65).
    if any(line.startswith("persourcepenalties ") for line in sh(container, "/usr/sbin/sshd -T").splitlines()):
        sh(container, f"echo 'PerSourcePenalties no' > {PENALTIES}")
        if "persourcepenalties no" not in sh(container, "/usr/sbin/sshd -T").splitlines():
            raise SystemExit(f"sshd does not read {PENALTIES}")
    sh(container, "systemctl enable --now ssh.service systemd-logind.service")
    sh(container, f"mkdir -p -m 0700 {KEYS}")
    for name in NAMES:
        sh(container, f"[ -e {KEYS}/{name} ] || ssh-keygen -q -t ed25519 -N '' -C {name} -f {KEYS}/{name}")
    for user in (OWNER, BARE):
        sh(container, f"id {user} >/dev/null 2>&1 || useradd --create-home --shell /bin/bash {user}")
        home = f"/home/{user}"
        sh(container, f"install -d -m 0700 -o {user} -g {user} {home}/.ssh")
        sh(container, f"install -m 0600 -o {user} -g {user} {KEYS}/person.pub {home}/.ssh/authorized_keys")
    sh(container, f"cat > {FROM} <<'EOF'\n{RELAY}EOF")
    sh(container, f"cat > {FROM}-hold <<'EOF'\n{HOLD}EOF")
    sh(container, f"cat > {FROM}-through <<'EOF'\n{THROUGH}EOF")
    granted = f"/etc/sudoers.d/80-{OWNER}"
    sh(container, f"echo '{OWNER} ALL=(ALL:ALL) NOPASSWD: ALL' > {granted} && chmod 0440 {granted}")


def ran(container: str, name: str, asked: object, via: tuple[str, str] | None = None, **more: str) -> account.Outcome:
    """verb's outcome as guest/account.py reads it."""
    return account.outcome(name, verb(container, name, asked, via=via, **more))


def cases(container: str) -> dict[str, object]:
    """Each case by name, to what it found, and the names of those that did not hold."""
    found: dict[str, object] = {}
    failed: list[str] = []

    def held(name: str, seen: object, holds: bool) -> None:
        found[name] = repr(seen)
        if not holds:
            failed.append(name)

    person, controller = public(container, "person"), public(container, "controller")
    by_controller = printed(container, "controller")
    home, rule = f"/home/{ACCOUNT}", f"/etc/sudoers.d/90-{ACCOUNT}"
    keys_now = f"cat {home}/.ssh/authorized_keys"
    keep, end = {"keep": [by_controller]}, {"end": [by_controller]}
    as_controller = ("controller", ACCOUNT)

    # The opt-in as converge made it: its passwd entry, its password field *, its rule checked by visudo and read by
    # sudo, its keys exactly the person's, 0700 and 0600 the account's; the person in, root with no password.
    entry = sh(container, f"getent passwd {ACCOUNT} | cut -d: -f5-7")
    field = sh(container, f"getent shadow {ACCOUNT} | cut -d: -f2")
    rules = sh(container, f"stat -c '%U:%G %a' {rule} && cat {rule} && visudo -c >/dev/null && sudo -l -U {ACCOUNT}")
    modes = sh(container, f"stat -c '%U %a' {home}/.ssh {home}/.ssh/authorized_keys").splitlines()
    whole = entry == f"agent-warehouse automation:{home}:/bin/bash" and field == "*"
    whole &= rules.startswith(f"root:root 440\n{ACCOUNT} ALL=(ALL:ALL) NOPASSWD: ALL\n")
    whole &= "NOPASSWD: ALL" in rules.split("\n", 2)[-1] and modes == [f"{ACCOUNT} 700", f"{ACCOUNT} 600"]
    held("made: its entry, password field *, rule and modes", (entry, field, rules, modes), whole)
    keyed = sh(container, keys_now) == person and logs_in(container, "person")
    held("made: its keys the person's, root with no password", sh(container, keys_now), keyed)

    # Item 1: a copy of the person's key in authorized_keys2, put there by a root before control; the keys made the
    # controller's alone over every file sshd -T names: the copy removed, the person refused, the controller in.
    sh(container, f"install -m 0600 -o {ACCOUNT} -g {ACCOUNT} {KEYS}/person.pub {home}/.ssh/authorized_keys2")
    started = "setsid -f sleep 721; sudo -n setsid -f sleep 722; sleep 723 & sh -c 'trap \"\" TERM; exec sleep 724' & "
    before = opened(container, "person", 601, first=started, extra=" -L 47001:127.0.0.1:47000")
    sh(container, f"setsid -f python3 {FROM}-through >/dev/null 2>&1 </dev/null")
    through = "ss -Htnp state established '( dport = :47000 )' | grep -q sshd"
    forwarded = waited(lambda: ok(container, through))
    exact = ran(container, account.KEYS, {"keys": [controller]})
    left = sh(container, f"ls -A {home}/.ssh")
    exact_held = exact == account.Keyed(True, 1, 0) and left == "authorized_keys"
    exact_held &= sh(container, keys_now) == controller and before
    refused = not logs_in(container, "person") and logs_in(container, "controller")
    held("item 1: exact over every file sshd reads", (exact, left), exact_held and refused)

    # Item 2: the person's connection opened before is still open; the controller, from its own session, ends every
    # session of another key, never its own: the person's gone, the controller's other kept, the ending read back.
    still = alive(container, 601)
    kept = opened(container, "controller", 602)
    ended = ran(container, account.END, keep, as_controller)
    gone = waited(lambda: not alive(container, 601))
    ended_held = still and forwarded and ended == account.Ended(1) and gone
    held("item 2: a connection opened before is ended, through its forward", (still, forwarded, ended), ended_held)
    sh(container, "pkill -f '[a]w-from-port-through' || true", check=False)
    held("item 2: the controller's own sessions stay", (kept, alive(container, 602)), kept and alive(container, 602))
    stays = sh(container, "pgrep -a -f '[s]leep 72[1-4]' || true", check=False)
    held("item 2: what the ended session started ended with it, root's too", stays, not stays)

    # Item 2, by uid alone: the account logs in from two client ports and out; then the owner's own login holds the
    # first and a connection of another service the second. Ending the controller's sessions as root ends its one,
    # never the owner's, and the other service's connection neither fails the verb nor is touched.
    tried = [ok(container, f"{login('controller', ACCOUNT, port)} true") for port in (45611, 45612)]
    owner = opened(container, "person", 607, OWNER, 45611)
    held_open = "ss -Htn state established '( sport = :45612 )' | grep -q ."
    sh(container, f"setsid -f python3 {FROM}-hold 45612 >/dev/null 2>&1 </dev/null")
    other = waited(lambda: ok(container, held_open))
    reused = ran(container, account.END, end)
    gone = waited(lambda: not alive(container, 602))
    kept_both = alive(container, 607, OWNER) and ok(container, held_open)
    by_uid = all(tried) and owner and other and reused == account.Ended(1) and gone and kept_both
    held("item 2: by the uid of the sshd holding it", (tried, owner, other, reused, kept_both), by_uid)
    sh(container, f"pkill -f '[a]w-from-port-hold' || true; pkill -u {OWNER} -f 'sleep 607' || true", check=False)

    # Item 2, never another's session: an sshd started by hand from the owner's login serves the controller's login to
    # the account, which logind gives no session of its own; ending it ends that login by its audit session id, what
    # it left through setsid and sudo too, the owner's session and that sshd left.
    pid = "/run/aw-sshd-2222.pid"
    by_hand = opened(container, "person", 616, OWNER, first=f"sudo -n /usr/sbin/sshd -p 2222 -o PidFile={pid}; ")
    up = waited(lambda: ok(container, "ss -Htln '( sport = :2222 )' | grep -q ."))
    left_behind = "setsid -f sleep 773; sudo -n setsid -f sleep 774; "
    served = opened(container, "controller", 617, first=left_behind, extra=" -p 2222")
    in_hand = ran(container, account.END, end)
    over = waited(lambda: not alive(container, 617) and not ok(container, "pgrep -f '^sleep 77[34]$'"))
    whole = alive(container, 616, OWNER) and ok(container, f"kill -0 $(cat {pid})")
    shared = by_hand and up and served and in_hand == account.Ended(1) and over and whole
    held("item 2: never the session an sshd of another's shares", (by_hand, up, served, in_hand, whole), shared)
    sh(container, f"kill $(cat {pid}); pkill -u {OWNER} -f 'sleep 616'; pkill -u {ACCOUNT} -f 'sleep 617'", check=False)

    # Item 2, by (local, peer): the owner's login and the controller's to the account from one client endpoint, to two
    # of the machine's addresses; ending the controller's sessions ends its one alone.
    first = opened(container, "person", 618, OWNER, 45620, host="127.0.0.2")
    second = opened(container, "controller", 619, ACCOUNT, 45620)
    pair = sh(container, "ss -Htn state established '( dport = :45620 )' | wc -l")
    by_pair = ran(container, account.END, end)
    out = waited(lambda: not alive(container, 619)) and alive(container, 618, OWNER)
    paired = first and second and pair == "2" and by_pair == account.Ended(1) and out
    held("item 2: by its local and its peer endpoint", (first, second, pair, by_pair, out), paired)
    sh(container, f"pkill -u {OWNER} -f 'sleep 618' || true", check=False)
    named(container, held, keep, controller, person)

    # Item 3: the retire's last job puts the person's keys back beside the controller's, and the person's login is
    # proved there; then, from the controller's own session, its other sessions ended by its fingerprint, never the
    # one asking, which reads the answer, and the keys the person's alone.
    back = ran(container, account.KEYS, {"keys": [controller, person]})
    proved = logs_in(container, "person")
    lasting = opened(container, "controller", 606)
    out = ran(container, account.END, end, as_controller)
    alone = ran(container, account.KEYS, {"keys": [person]}, as_controller)
    retired = back == alone == account.Keyed(True, 0, 0) and proved and lasting and out == account.Ended(1)
    retired &= waited(lambda: not alive(container, 606)) and not logs_in(container, "controller")
    held("item 3: the person's keys put back and proved, the controller out", (back, alone, out), retired)

    # Item 4: a dead controller holds the account's keys; the owner's account without sudo changes nothing, so only
    # the console is left there; through the owner's account and its sudo, the person's keys made the account's.
    dead = ran(container, account.KEYS, {"keys": [controller]})
    bare = ran(container, account.KEYS, {"keys": [person]}, ("person", BARE))
    unchanged = sh(container, keys_now) == controller and not logs_in(container, "person")
    held("item 4: no sudo, nothing changed", (dead, bare), isinstance(bare, account.SudoRefused) and unchanged)
    taken = ran(container, account.KEYS, {"keys": [person]}, ("person", OWNER))
    over = taken == account.Keyed(True, 0, 0) and logs_in(container, "person") and not logs_in(container, "controller")
    held("item 4: taken over through the owner's sudo", taken, over)
    bootstrapped(container, held)
    released(container, held)
    return {"found": found, "failed": failed}


def named(container: str, held: Callable[[str, object, bool], None], keep: object, *keys: str) -> None:
    """Item 2, nothing but the logins it names, beside both keys: a closing session of a login gone ended with what it
    left, root's too (Q1); an sshd started from a person's login serving the owner and a kept controller's login, which
    keeps its audit id, refused from that login and as root, then, that one gone, from a login below the sshd or what
    one left behind, and ended as root, the owner's left (Q2, Q2b; P2, the person's login gone too); the owner's login
    left in an ended login's scope none of the account's (review 651's E); a kept login held open through an sshd a
    login gone left refused both ways (B); no CAP_SYS_PTRACE, nothing ended (Q6)."""
    ending = {"end": [printed(container, "controller")]}
    both = ran(container, account.KEYS, {"keys": list(keys)})
    quiet = ">/dev/null 2>&1 </dev/null"
    sh(container, f"{login('person')} 'setsid -f sleep 731 {quiet}; nohup sudo -n sleep 732 {quiet} &'")
    closing = waited(lambda: ok(container, CLOSING))
    q1 = ran(container, account.END, keep)
    none = waited(lambda: not ok(container, "pgrep -f '^(sudo -n )?sleep 73[12]$'"))
    first = both == account.Keyed(True, 0, 0) and closing and q1 == account.Ended(1) and none
    held("item 2: a login gone, its closing session ended with what it left", (both, closing, q1, none), first)

    daemon = "/run/aw-sshd-2223.pid"
    started = opened(container, "person", 633, first=f"sudo -n /usr/sbin/sshd -p 2223 -o PidFile={daemon}; ")
    up = waited(lambda: ok(container, "ss -Htln '( sport = :2223 )' | grep -q ."))
    owner = opened(container, "person", 634, OWNER, extra=" -p 2223")
    kept = opened(container, "controller", 635, extra=" -p 2223")
    inside = ran(container, account.END, keep, ("controller", ACCOUNT), how=" -p 2223")
    outside = ran(container, account.END, keep)
    standing = all(alive(container, *each) for each in ((633,), (634, OWNER), (635,)))
    standing &= ok(container, f"kill -0 $(cat {daemon})")
    refused = inside == outside == account.Refused(5, "shared", 1) and standing and started and up and owner and kept
    held("item 2: a login an sshd of its own shares, refused whole", (inside, outside, standing), refused)
    sh(container, "pkill -f '[s]leep 635$'", check=False)
    gone = waited(lambda: not alive(container, 635))
    below = ran(container, account.END, keep, ("controller", ACCOUNT), how=" -p 2223")
    left = behind(container, account.END, keep, "person", " -p 2223")
    after = ran(container, account.END, keep)
    ended = waited(lambda: not alive(container, 633) and not ok(container, f"kill -0 $(cat {daemon})"))
    stays = alive(container, 634, OWNER)
    over = gone and below == left == account.Refused(5, "shared", 1) and after == account.Ended(1) and ended and stays
    seen = (below, left, after, ended, stays)
    held("item 2: then that login ended, never from below it or from what it left, the owner's left", seen, over)
    sh(container, f"pkill -u {OWNER} -f 'sleep 634'; pkill -f 'sleep 635'", check=False)

    daemon = "/run/aw-sshd-2225.pid"
    started = opened(container, "person", 971, first=f"sudo -n /usr/sbin/sshd -p 2225 -o PidFile={daemon}; ")
    up = waited(lambda: ok(container, "ss -Htln '( sport = :2225 )' | grep -q ."))
    owner = opened(container, "person", 972, OWNER, extra=" -p 2225")
    first = ran(container, account.END, keep)
    over = waited(lambda: not alive(container, 971) and not ok(container, f"kill -0 $(cat {daemon})"))
    then, stays = ran(container, account.END, keep), alive(container, 972, OWNER)
    e = started and up and owner and first == account.Ended(1) and over and then == account.Ended(0) and stays
    held("item 2: the owner's login left in an ended login's scope is none of it", (first, over, then, stays), e)
    sh(container, f"pkill -u {OWNER} -f 'sleep 972'", check=False)
    waited(lambda: not ok(container, CLOSING))

    daemon = "/run/aw-sshd-2224.pid"
    jobs = f"sudo -n /usr/sbin/sshd -p 2224 -o PidFile={daemon}; setsid -f sleep 761 {quiet}; "
    sh(container, f"{login('person')} {shlex.quote(f'{jobs}sudo -n setsid -f sleep 762 {quiet}')}")
    up = waited(lambda: ok(container, "ss -Htln '( sport = :2224 )' | grep -q ."))
    closing = waited(lambda: ok(container, CLOSING))
    jobs_left = f"pgrep -f '^(sudo -n setsid -f )?sleep 76[12]$' >/dev/null && kill -0 $(cat {daemon})"
    below = ran(container, account.END, keep, ("controller", ACCOUNT), how=" -p 2224")
    stayed = ok(container, jobs_left)
    through = opened(container, "controller", 764, extra=" -p 2224")
    mixed = [ran(container, account.END, each) for each in (keep, ending)]
    whole = ok(container, jobs_left) and alive(container, 764)
    sh(container, "pkill -f '[s]leep 764$'", check=False)
    shut = waited(lambda: not alive(container, 764))
    b = through and mixed == [account.Refused(5, "shared", 1)] * 2 and whole and shut
    held("item 2: a kept login held open through an sshd a login gone left, refused both ways", (mixed, whole), b)
    root = ran(container, account.END, keep)
    gone = waited(lambda: not ok(container, "pgrep -f '^(sudo -n setsid -f )?sleep 76[12]$'"))
    gone &= waited(lambda: not ok(container, f"kill -0 $(cat {daemon})"))
    p2 = up and closing and below == account.Refused(5, "shared", 1) and stayed and root == account.Ended(1) and gone
    held("item 2: a login gone that left an sshd, refused below it, ended as root", (below, stayed, root, gone), p2)

    looked = opened(container, "person", 636)
    blind = ran(container, account.END, keep, under="setpriv --bounding-set -sys_ptrace")
    seen = alive(container, 636)
    unseen = blind == account.Refused(5, "unseen") and looked and seen
    held("item 2: no CAP_SYS_PTRACE, nothing seen, nothing ended", (blind, seen), unseen)
    last = ran(container, account.END, keep)
    alone = ran(container, account.KEYS, {"keys": list(keys[:1])})
    restored = last == account.Ended(1) and alone == account.Keyed(True, 0, 0)
    held("item 2: then ended, the keys the controller's", (last, alone), restored)


def bootstrapped(container: str, held: Callable[[str, object, bool], None]) -> None:
    """control --on's enrolment (card L20g): bootstrap-make through the owner's sudo with a key of the computer's makes
    aw-bootstrap as aw-auto is made, the key in and root with no password; made again it changes nothing; the
    hand-over's expiry (control/handover.py's EXPIRED) keeps the key out, and bootstrap-make refuses the account it
    closed, which stays closed (review 687's H3), and one whose expiry passed as expired (review 692's L6); made, the
    account expires two days on (H2's day at least)."""
    named = account.BOOTSTRAP
    key, rule = public(container, "old"), f"/etc/sudoers.d/90-{named}"
    made = ran(container, account.BOOTSTRAP_MAKE, {"keys": [key]}, ("person", OWNER))
    entry = sh(container, f"getent passwd {named} | cut -d: -f5-7")
    rules = sh(container, f"stat -c '%U:%G %a' {rule} && cat {rule}")
    expiry = sh(container, f"getent shadow {named} | cut -d: -f8")
    whole = isinstance(made, account.Made) and made.made
    whole &= entry == f"agent-warehouse bootstrap:/home/{named}:/bin/bash"
    whole &= rules == f"root:root 440\n{named} ALL=(ALL:ALL) NOPASSWD: ALL" and logs_in(container, "old", named)
    whole &= expiry == str(int(sh(container, "date +%s")) // 86400 + 2)
    told = (made, entry, rules, expiry)
    held("bootstrap: made through the owner's sudo, the key in, root with no password, two days' expiry", told, whole)
    again = ran(container, account.BOOTSTRAP_MAKE, {"keys": [key]}, ("person", OWNER))
    sh(container, f"usermod --expiredate 1 {named}")
    closed = again == account.Made(False, (), 0, 0) and not logs_in(container, "old", named)
    held("bootstrap: made again it changes nothing; expired, the key is out", again, closed)
    reopened = ran(container, account.BOOTSTRAP_MAKE, {"keys": [key]}, ("person", OWNER))
    still = sh(container, f"getent shadow {named} | cut -d: -f8")
    shut = reopened == account.Refused(4, "closed") and still == "1" and not logs_in(container, "old", named)
    held("bootstrap: an account a hand-over closed is refused, and stays closed", (reopened, still), shut)
    sh(container, f"usermod --expiredate 2 {named}")
    lapsed = ran(container, account.BOOTSTRAP_MAKE, {"keys": [key]}, ("person", OWNER))
    left = sh(container, f"getent shadow {named} | cut -d: -f8")
    stays = lapsed == account.Refused(4, "expired") and left == "2" and not logs_in(container, "old", named)
    held("bootstrap: an account whose expiry passed is refused as expired, and stays so", (lapsed, left), stays)


def released(container: str, held: Callable[[str, object, bool], None]) -> None:
    """Item 5 and the refusal by name: a drop a respawning unit stops leaves no grant; the account in use (a session, a
    process outliving it, files in /tmp, /var/tmp and /dev/shm) refused from its own session, then removed through the
    owner's sudo, its grant first, and read back, the owner's logins holding its processes (sudo -u, sudo -iu, su -)
    left whole; the next account made takes the freed uid and finds nothing of it;
    an account of its name the product did not make refused by make and drop alike, nothing of it changed."""
    home, rule, person = f"/home/{ACCOUNT}", f"/etc/sudoers.d/90-{ACCOUNT}", public(container, "person")

    # The grant first: a unit of the account's that systemd starts again stops the drop, after its rule, its login and
    # its keys are gone; the unit stopped, make puts it back whole for what follows.
    unit = "aw-auto-stays"
    again = f"while :; do setpriv --reuid={ACCOUNT} --regid={ACCOUNT} --clear-groups sleep 900 & sleep 0.1; done"
    sh(container, f"systemd-run --unit {unit} sh -c {shlex.quote(again)}")
    stopped = ran(container, account.DROP, {}, ("person", OWNER))
    expiry = sh(container, f"getent shadow {ACCOUNT} | cut -d: -f8")
    grant = ok(container, f"test -e {rule}") or logs_in(container, "person")
    keyed = sh(container, f"cat {home}/.ssh/authorized_keys", check=False)
    there = ok(container, f"getent passwd {ACCOUNT}")
    sh(container, f"systemctl stop {unit}; systemctl reset-failed {unit} 2>/dev/null || true", check=False)
    whole = ran(container, account.MAKE, {"keys": [person]})
    first = isinstance(stopped, account.Refused) and stopped.reason == "processes" and there and expiry == "1"
    # Review 651: a setpriv respawned as root that takes the uid past userdel's own check is held by the read-back.
    first |= stopped == account.Refused(5, "left", 0, ("processes",)) and not there
    first &= not grant and keyed == "" and isinstance(whole, account.Made) and logs_in(container, "person")
    held("item 5: a drop that stops leaves no grant", (stopped, expiry, grant, keyed, whole), first)
    served(container, held, person)
    uid, gid = sh(container, f"id -u {ACCOUNT}"), sh(container, f"id -g {ACCOUNT}")

    quiet = ">/dev/null 2>&1 </dev/null"
    jobs = f"nohup setsid sleep 605 {quiet} & sudo -n setsid -f sleep 609 {quiet}"
    started = said(container, f"{login('person')} {shlex.quote(jobs)}")
    files = "touch /tmp/aw-auto-a && mkdir -p /var/tmp/aw-auto-b && touch /var/tmp/aw-auto-b/c /dev/shm/aw-auto-d"
    started += said(container, f"{login('person')} {shlex.quote(files)}")
    busy = opened(container, "person", 604)
    # H1 (D1): the owner's logins, each holding a process of the account's (sudo -u, sudo -iu, su -), are left whole.
    into = [f"sudo -n -u {ACCOUNT} sleep 822", f"sudo -n -iu {ACCOUNT} sleep 824"]
    into.append(f"sudo -n su - {ACCOUNT} -c 'sleep 826'")
    theirs = [opened(container, "person", 821 + 2 * n, OWNER, first=f"{one} {quiet} & ") for n, one in enumerate(into)]
    theirs.append(waited(lambda: all(ok(container, f"pgrep -u {ACCOUNT} -f 'sleep 82{n}'") for n in (2, 4, 6))))
    logind = ok(container, "systemctl is-active --quiet systemd-logind")
    users = "loginctl list-users --no-legend 2>/dev/null || true"
    sessions = sh(container, users, check=False)
    own = ran(container, account.DROP, {}, ("person", ACCOUNT))
    there = ok(container, f"getent passwd {ACCOUNT}")
    held("item 5: from its own session, refused", (own, there), own == account.Refused(4, "own-session") and there)
    dropped = ran(container, account.DROP, {}, ("person", OWNER))
    swept = isinstance(dropped, account.Dropped) and dropped.dropped and dropped.swept >= 3 and busy
    owned = f"\\( -uid {uid} -o -gid {gid} \\) -print 2>/dev/null"
    files_left = sh(container, f"find / -xdev {owned}; find /tmp /var/tmp /dev/shm /run {owned}", check=False)
    left = {
        "account": ok(container, f"getent passwd {ACCOUNT}"),
        "group": ok(container, f"getent group {ACCOUNT}"),
        "home": ok(container, f"test -e {home}"),
        "rule": ok(container, f"test -e {rule}"),
        "processes": ok(container, f"pgrep -u {uid}") or ok(container, "pgrep -f '^sleep 609$'"),
        "files": bool(files_left),
        "sessions": logind and not waited(lambda: ACCOUNT not in sh(container, users, check=False)),
        "visudo": not ok(container, "visudo -c"),
        "connection": not waited(lambda: not alive(container, 604)),
    }
    seen = (started, dropped, left, files_left, logind, sessions)
    held("item 5: removed whole and read back", seen, not started and swept and not any(left.values()))
    whole = [alive(container, seconds, OWNER) for seconds in (821, 823, 825)]
    held("item 5: the owner's logins that held its processes left whole", (theirs, whole), all(theirs + whole))
    sh(container, f"pkill -u {OWNER} -f 'sleep 82[135]'", check=False)
    again = ran(container, account.DROP, {})
    sh(container, "useradd --create-home later")
    reused = sh(container, "id -u later") == uid and not sh(container, "find /tmp /var/tmp /dev/shm -user later -print")
    sh(container, "userdel --remove later")
    clean = again == account.Dropped(False) and reused
    held("item 5: a second drop finds none, the uid taken clean", (again, reused), clean)

    sh(container, f"useradd --create-home --comment Someone {ACCOUNT}")
    shadow = sh(container, f"getent shadow {ACCOUNT}")
    made, dropped = ran(container, account.MAKE, {"keys": [person]}), ran(container, account.DROP, {})
    untouched = sh(container, f"getent shadow {ACCOUNT}") == shadow and not ok(container, f"test -e {rule}")
    untouched &= not ok(container, f"test -e {home}/.ssh")
    theirs = made == dropped == account.Refused(4, "not-the-product-s")
    held("an account the product did not make, refused by name", (made, dropped), theirs and untouched)
    sh(container, f"userdel --remove {ACCOUNT}")


def served(container: str, held: Callable[[str, object, bool], None], person: str) -> None:
    """Item 5, never another's login an sshd of the account's serves (review 651, probes A and C): the person's login
    starts two by hand, one without PAM, and the owner logs in through each; the drop, that login live and then closing,
    leaves both of the owner's logins and removes the runtime folder all the same; the account then made again."""
    sh(container, f"usermod -p '*' {OWNER}")
    for live, (bare, pam) in ((True, (2235, 2236)), (False, (2237, 2238))):
        uid = sh(container, f"id -u {ACCOUNT}")
        daemons = f"sudo -n /usr/sbin/sshd -p {bare} -o UsePAM=no; sudo -n /usr/sbin/sshd -p {pam}; "
        if live:
            started = opened(container, "person", 986, first=daemons)
        else:
            started = not said(container, f"{login('person')} {shlex.quote(daemons)}")
            started &= waited(lambda: ok(container, CLOSING))
        listening = (f"ss -Htln '( sport = :{port} )' | grep -q ." for port in (bare, pam))
        up = all(waited(lambda each=each: ok(container, each)) for each in listening)
        owner = opened(container, "person", 987, OWNER, extra=f" -p {pam}")
        unpammed = opened(container, "person", 985, OWNER, extra=f" -p {bare}")
        dropped = ran(container, account.DROP, {}, ("person", OWNER))
        whole = (alive(container, 987, OWNER), ok(container, f"pgrep -u {OWNER} -f '^sleep 985$'"))
        runtime = ok(container, f"test -e /run/user/{uid}")
        sh(container, f"pkill -u {OWNER} -f '^sleep 98[57]$' || true", check=False)
        gone = f"loginctl show-user {uid} >/dev/null 2>&1"
        waited(lambda gone=gone: not ok(container, gone))
        made = ran(container, account.MAKE, {"keys": [person]})
        removed = isinstance(dropped, account.Dropped) and dropped.dropped and not runtime
        holds = started and up and owner and unpammed and removed and all(whole) and isinstance(made, account.Made)
        how = "live" if live else "closing"
        seen = (started, up, owner, unpammed, dropped, whole, runtime, made)
        held(f"item 5: the owner's logins through sshd a {how} login of the account's started left whole", seen, holds)


def main(mode: str, container: str) -> int:
    if mode == "prepare":
        prepare(container)
        print(json.dumps({"prepared": True}))
        return 0
    if mode == "make":
        keys = [public(container, "person")]
        outcome = account.outcome(account.MAKE, verb(container, account.MAKE, {"keys": keys}))
        changed = isinstance(outcome, account.Made) and (outcome.made or bool(outcome.changed) or bool(outcome.removed))
        print(json.dumps({"outcome": repr(outcome), "changed": changed}))
        return 0 if isinstance(outcome, account.Made) else 1
    result = cases(container)
    print(json.dumps(result))
    return 1 if result["failed"] else 0


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("prepare", "make", "verify"):
        raise SystemExit("usage: driver.py prepare|make|verify <the container's name>")
    sys.exit(main(sys.argv[1], sys.argv[2]))
