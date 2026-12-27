"""The keeper scenario's driver: the helper's signin verbs and keeper.py's UNIT_WRITER run as root on a container that
boots systemd, through `docker exec`, as the engine runs them on a machine over SSH (docs/architecture/testing.md
§11.3), against the engine's stand-in claude (tests/unit/aw_signins.py, Claude Code 2.1.333's words).

converge.yml runs `driver.py setup <container>`: the account made and its claude the stand-in, one line of JSON, whether
the account was made. verify.yml runs `driver.py verify <container>`: the keeper's cases in its unit, each answer read
as keeper.py reads it; one line of JSON, the cases that failed among it, and exit 0 only where none did.
"""

from __future__ import annotations

import json
import shlex
import subprocess
import sys
import time
import urllib.parse
import uuid
from collections.abc import Callable
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "lib"))
sys.path.insert(0, str(REPO / "tests" / "unit"))

import aw_signins

from claude_vm.guest import bundle
from claude_vm.guest.helper import signin as helper
from claude_vm.guest.signin import claude, keeper
from claude_vm.secret import Secret

ACCOUNT = "aw-keeper"
HOME = f"/home/{ACCOUNT}"
STAND_IN = f"{HOME}/.local/share/aw-keeper-claude"
CLAUDE = f"{HOME}/.local/bin/claude"
STATE = f"{HOME}/.claude/fake"
CREDENTIALS = f"{HOME}/.claude/.credentials.json"
COPIED = "/root/aw-keeper"
PYTHON = "/usr/bin/python3"
RUN = {"host": "keeper-scenario", "boot": "", "pid": 1, "start": ""}
CODE = "fakecode#fakestate"
LASTS = 120
EXPIRES = 3
SECONDS = 20.0
ANSWER = 10
NOTHING = {"unit": "not-found", "folder": "gone", "processes": []}
GET = (
    "import http.client, sys, urllib.parse\n"
    "url = urllib.parse.urlsplit(sys.stdin.readline().strip())\n"
    "talk = http.client.HTTPConnection(url.hostname, url.port, timeout=10)\n"
    "talk.request('GET', url.path + ('?' + url.query if url.query else ''))\n"
    "print(talk.getresponse().status)\n"
)
TAKEN = (
    "import grp, json, pwd, sys\n"
    f"sys.path.insert(0, {COPIED!r})\n"
    "import signin\n"
    "user, name, other = pwd.getpwnam(sys.argv[1]), signin._unit(sys.argv[2]), signin._unit(sys.argv[4])\n"
    "words = signin.argv(sys.argv[2], user, grp.getgrgid(user.pw_gid).gr_name, sys.argv[3], [], 30)\n"
    "status, _, said = signin._run(words)\n"
    "unknown = [signin.SYSTEMD_RUN, '--unit=' + other, '--quiet', '-p', 'NoSuchProperty=1', '/bin/true']\n"
    "refused, _, words_of = signin._run(unknown)\n"
    "told = [signin.not_started(name, status, said), signin.not_started(other, refused, words_of)]\n"
    "print(json.dumps([status, told[0], refused, told[1]]))\n"
)


def sh(container: str, command: str, *, user: str = "root") -> str:
    """command run by sh on container as user: what it printed, stripped. CalledProcessError where it failed."""
    argv = ["docker", "exec", "-u", user, container, "sh", "-c", command]
    return subprocess.run(argv, capture_output=True, text=True, timeout=120, check=True).stdout.strip()


def verb(container: str, name: str, asked: dict[str, object]) -> subprocess.Popen[bytes]:
    """The helper's script for name, asked, started as root on container: the process, its input already given."""
    argv = ["docker", "exec", "-i", "-u", "root", container, *bundle.command()]  # noqa: TID251
    process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert process.stdin is not None
    process.stdin.write(bundle.script([name], asked).encode())  # noqa: TID251
    process.stdin.close()
    return process


def answer(process: subprocess.Popen[bytes]) -> tuple[int, dict[str, object]]:
    """A verb's exit status and its one document; -1 and what it said where the bootstrap's line never came."""
    assert process.stdout is not None and process.stderr is not None
    said, err = process.stdout.read().decode(), process.stderr.read().decode(errors="replace")
    status, lines = process.wait(timeout=120), said.splitlines()
    if lines[:1] != [bundle.STARTED]:
        return -1, {"said": err}
    documents = [json.loads(line) for line in lines[1:]]
    return status, documents[-1] if documents else {}


def start(container: str, ident: str, lasts: int = LASTS) -> tuple[int, dict[str, object]]:
    asked = {
        "id": ident,
        "unit": helper.UNIT,
        "account": ACCOUNT,
        "claude": CLAUDE,
        "words": [],
        "record": RUN,
        "lasts": lasts,
        "page": SECONDS,
        "full": 5.0,
    }
    return answer(verb(container, "signin-start", asked))


def write(container: str, ident: str, invocation: str, code: str) -> tuple[int, list[str], dict[str, object]]:
    """keeper.UNIT_WRITER as root, code its line: its status, what claude said after it, and its last document."""
    words = [ident, invocation, str(ANSWER), str(claude.ASKED_SECONDS)]
    argv = ["docker", "exec", "-i", "-u", "root", container, PYTHON, "-I", "-c", keeper.UNIT_WRITER, *words]
    done = subprocess.run(argv, input=f"{code}\n".encode(), capture_output=True, timeout=120, check=False)
    lines = done.stdout.decode(errors="replace").splitlines()
    try:
        last = json.loads(lines[-1]) if lines else {}
    except ValueError:
        last = {}
    return done.returncode, lines[:-1], last if isinstance(last, dict) else {}


def left(container: str, ident: str) -> dict[str, object]:
    """What of the attempt ident is left: its unit as systemd loads it, its folder, and every process of the account."""
    unit = sh(container, f"systemctl show -p LoadState --value {helper._unit(ident)}")
    folder = sh(container, f"if test -e {helper._folder(ident)}; then echo there; else echo gone; fi")
    uid = sh(container, f"id -u {ACCOUNT}")
    scan = f'for p in /proc/[0-9]*; do [ "$(stat -c %u "$p" 2>/dev/null)" = {uid} ] && cat "$p/comm"; done; true'
    return {"unit": unit, "folder": folder, "processes": sh(container, scan).split()}


def until(found: Callable[[], object], seconds: float) -> object:
    ends = time.monotonic() + seconds
    while True:
        seen = found()
        if seen == NOTHING or time.monotonic() >= ends:
            return seen
        time.sleep(0.2)


def log(container: str) -> list[str]:
    return sh(container, f"cat {STATE}/calls.log 2>/dev/null || true").splitlines()


def get(container: str, address: str) -> str:
    """A GET of address, given on standard input alone, from the account on container: the status it answered."""
    argv = ["docker", "exec", "-i", "-u", ACCOUNT, container, PYTHON, "-I", "-c", GET]
    done = subprocess.run(argv, input=address + "\n", capture_output=True, text=True, timeout=60, check=True)
    return done.stdout.strip()


def setup(container: str) -> bool:
    """The account made, where it is not there, and its claude the stand-in: whether the account was made."""
    there = subprocess.run(["docker", "exec", container, "id", "-u", ACCOUNT], capture_output=True, check=False)
    if there.returncode != 0:
        sh(container, f"useradd -m -s /bin/bash {ACCOUNT}")
    sh(container, f"mkdir -p {STAND_IN} {HOME}/.local/bin")
    for source, name in (
        (REPO / "tests" / "unit" / "aw_signins.py", "signins.py"),
        (REPO / "tests" / "unit" / "servers.py", "servers.py"),
        (REPO / "tests" / "molecule" / "fake_claude.sh", "fake_claude.sh"),
    ):
        copy = ["docker", "cp", str(source), f"{container}:{STAND_IN}/{name}"]
        subprocess.run(copy, capture_output=True, timeout=60, check=True)
    wrapper = aw_signins.programs(Path(STAND_IN), PYTHON)["claude"]
    argv = ["docker", "exec", "-i", container, "sh", "-c", f"cat > {CLAUDE} && chmod 0755 {CLAUDE}"]
    subprocess.run(argv, input=wrapper.encode(), capture_output=True, timeout=60, check=True)
    sh(container, f"chown -R {ACCOUNT}: {HOME}/.local")
    return there.returncode != 0


def cases(container: str) -> dict[str, object]:
    """Each case by name, to what it found, and the names of those that did not hold."""
    found: dict[str, object] = {}
    failed: list[str] = []

    def held(name: str, seen: object, ok: object) -> None:
        found[name] = repr(seen)
        if not ok:
            failed.append(name)

    sh(container, f"rm -rf {STATE} {CREDENTIALS}")
    release = aw_signins.CLAUDE_RELEASE

    first = uuid.uuid4().hex
    status, document = start(container, first)
    invocation, folder = str(document.get("invocation")), helper._folder(first)
    pages = claude.pages(keeper._lines(document))
    record = json.loads(sh(container, f"cat {folder}/record"))
    began = status == helper.DONE and document.get("ended") is False and helper.ID.match(invocation)
    held("started in its unit", document, began and record.get("invocation") == invocation)
    short = pages.page.startswith("https://claude.ai/oauth/authorize?") and "redirect_uri" not in pages.page
    full = pages.full_page.startswith("https://claude.com/cai/oauth/authorize?") and pages.port is not None
    held("the short page printed, the full one and its port", pages, short and full and record["port"] == pages.port)
    modes = sh(container, f"stat -c '%U:%G %a %F' {folder} {folder}/in {folder}/page {folder}/browser {folder}/record")
    owned = [f"root:{ACCOUNT} {mode}" for mode in ("750 directory", "660 fifo", "660 regular file")]
    owned += [f"root:{ACCOUNT} 750 regular file", f"root:{ACCOUNT} 640 regular file"]
    held("its folder and files root's and the account's group's", modes, modes.splitlines() == owned)
    asked = "Type,ActiveState,InvocationID,MainPID,NoNewPrivileges,PrivateNetwork,IPAddressDeny"
    properties = sh(container, f"systemctl show {helper._unit(first)} -p {asked}").splitlines()
    shown = dict(line.partition("=")[::2] for line in properties)
    pid = shown.get("MainPID", "0")
    owner, given = sh(container, f"stat -c %U /proc/{pid}"), sh(container, f"readlink /proc/{pid}/fd/0")
    form = (shown.get("Type"), shown.get("ActiveState"), shown.get("NoNewPrivileges"), shown.get("PrivateNetwork"))
    unsandboxed = shown.get("IPAddressDeny") == "" and form == ("exec", "active", "yes", "no")
    ran = (shown, owner, given)
    piped = owner == ACCOUNT and given == f"{folder}/in"
    held("Type=exec, claude the account's, its input the pipe", ran, unsandboxed and piped)
    reached = get(container, f"http://127.0.0.1:{pages.port}/")
    still = sh(container, f"systemctl show -p InvocationID --value {helper._unit(first)}")
    held("its port reached from the machine's own network", (reached, still), reached == "404" and still == invocation)

    second = uuid.uuid4().hex
    status, document = start(container, second)
    other = document.get("other")
    named = isinstance(other, dict) and other.get("id") == first and other.get("invocation") == invocation
    unmade = left(container, second)
    kept = sh(container, f"systemctl show -p InvocationID --value {helper._unit(first)}") == invocation
    untouched = kept and (unmade["unit"], unmade["folder"]) == ("not-found", "gone")
    refused = status == helper.IN_THE_WAY and named and untouched
    held("a second start refused while the first waits, naming it", (document, unmade), refused)

    status, said, last = write(container, first, invocation, CODE)
    stored = sh(container, f"if test -f {CREDENTIALS}; then echo stored; fi")
    signed = status == keeper.WRITTEN and last.get("ended") is True and any(keeper.SIGNED in line for line in said)
    seen = (status, said, last, stored)
    held("a code accepted, signed_in by claude's words read after the cleanup", seen, signed and stored)
    after = until(lambda: left(container, first), 10)
    held("nothing left after a success", after, after == NOTHING)
    sh(container, f"rm -f {CREDENTIALS}")

    sh(container, f"mkdir -p {STATE} && touch {STATE}/fake-reject", user=ACCOUNT)
    rejected, before = uuid.uuid4().hex, len(log(container))
    status, document = start(container, rejected)
    status, said, last = write(container, rejected, str(document.get("invocation")), CODE)
    words = any(aw_signins.REFUSED[release] in line for line in said)
    asked_once = log(container)[before:] == ["auth login", "rejected"]
    seen = (status, said, last, log(container)[before:])
    over = last.get("ended") is True and words and asked_once
    held("a refused code ends the attempt at once, nothing asked again", seen, over)
    after = until(lambda: left(container, rejected), 10)
    held("nothing left after a refused code", after, after == NOTHING)
    sh(container, f"rm -f {STATE}/fake-reject")

    again, before = uuid.uuid4().hex, len(log(container))
    status, document = start(container, again)
    invocation = str(document.get("invocation"))
    status, said, last = write(container, again, invocation, "not-whole")
    waits = status == keeper.WRITTEN and last.get("ended") is False
    waits = waits and any(aw_signins.NOT_WHOLE[release] in line for line in said)
    held("the whole code asked again only while claude still runs", (status, said, last), waits)
    folder, logged = helper._folder(again), len(log(container))

    def same() -> bool:
        shown = sh(container, f"systemctl show -p ActiveState,InvocationID --value {helper._unit(again)}").split()
        return shown == ["active", invocation] and len(log(container)) == logged

    status = write(container, again, uuid.uuid4().hex, CODE)[0]
    seen = (status, log(container)[logged:])
    held("a code for another invocation refused, nothing written", seen, status == keeper.NOT_THIS and same())
    swap = f"cd {folder} && mv in kept && mkfifo -m 0660 in && chown root:{ACCOUNT} in"
    sh(container, swap)
    reader = f"exec 3<>{folder}/in; timeout 4 cat <&3 > /root/aw-keeper-got"
    subprocess.run(["docker", "exec", "-d", container, "sh", "-c", reader], capture_output=True, timeout=60, check=True)
    ready = time.monotonic() + 10
    while not sh(container, "test -e /root/aw-keeper-got && echo there || true") and time.monotonic() < ready:
        time.sleep(0.1)
    status = write(container, again, invocation, CODE)[0]
    time.sleep(0.5)
    got = sh(container, "cat /root/aw-keeper-got; rm -f /root/aw-keeper-got")
    sh(container, f"cd {folder} && mv -f kept in")
    swapped = status == keeper.NOT_A_PIPE and got == "" and same()
    held("a pipe that is not claude's input refused, nothing written", (status, got), swapped)
    other = {"id": again, "unit": helper.UNIT, "invocation": uuid.uuid4().hex}
    status, document = answer(verb(container, "signin-end", other))
    left_alone = status == helper.IN_THE_WAY and same()
    held("an end of another invocation refused, the unit left", (status, document), left_alone)
    ending = {"id": again, "unit": helper.UNIT, "invocation": invocation}
    status, document = answer(verb(container, "signin-end", ending))
    stopped = status == helper.DONE and document.get("ended") is True and "TERM" in log(container)[before:]
    held("signin-end stops it", (status, document, log(container)[before:]), stopped)
    after = until(lambda: left(container, again), 10)
    held("nothing left after a stop", after, after == NOTHING)

    expires, before = uuid.uuid4().hex, len(log(container))
    dated = f"touch -d 2000-01-01 {CREDENTIALS}"
    sh(container, f"mkdir -p {HOME}/.claude && echo kept > {CREDENTIALS} && {dated}", user=ACCOUNT)
    status, document = start(container, expires, EXPIRES)
    after = until(lambda: left(container, expires), EXPIRES + 15)
    late = write(container, expires, str(document.get("invocation")), CODE)[0]
    ended = after == NOTHING and "TERM" in log(container)[before:] and late == keeper.ENDED
    held("the runtime limit ends the attempt, nothing left, a late code refused", (after, late), ended)
    gone = {"id": expires, "unit": helper.UNIT, "invocation": str(document.get("invocation")), "seconds": 1}
    gone |= {"account": ACCOUNT, "login": document.get("login")}
    status, as_was = answer(verb(container, "signin-watch", gone))
    status_end, end_said = answer(verb(container, "signin-end", gone))
    sh(container, f"echo written since > {CREDENTIALS} && {dated}", user=ACCOUNT)
    status_new, written = answer(verb(container, "signin-watch", gone))
    sh(container, f"rm -f {CREDENTIALS}")
    status_none, unwatched = answer(verb(container, "signin-watch", gone))
    logins = (as_was.get("watched"), as_was.get("login"), end_said, written.get("login"), unwatched.get("login"))
    seen = (status, status_end, status_new, status_none, document.get("login"), as_was, end_said, written, unwatched)
    told = logins == (False, "old", {"ended": False, "login": "old"}, "new", "none")
    held("after the end, the login file as it was at the start told from one written since, same date", seen, told)

    watched = uuid.uuid4().hex
    status, document = start(container, watched)
    invocation = str(document.get("invocation"))
    pages = claude.pages(keeper._lines(document))
    asked = {"id": watched, "unit": helper.UNIT, "invocation": invocation, "seconds": 30}
    watching = verb(container, "signin-watch", asked)
    time.sleep(2.0)
    unit = str(document.get("unit"))
    shown_pages = {"page": pages.page, "full_page": pages.full_page, "port": pages.port}
    signin = keeper.Held(watched, "keeper", "keeper", "waiting", **shown_pages, unit=unit, invocation=invocation)
    state = urllib.parse.parse_qs(urllib.parse.urlsplit(pages.full_page).query)["state"][0]
    address = f"http://localhost:{pages.port}/callback?code=fakecode&state={urllib.parse.quote(state)}"
    kept = keeper.callback(signin, Secret(address))
    returned = get(container, kept.reveal()) if kept is not None else ""
    status, document = answer(watching)
    lines = keeper._lines(document)
    read = document.get("watched") is True and document.get("ended") is True and keeper.SIGNED in "\n".join(lines)
    seen = (returned, status, document)
    held("the return read by signin-watch through claude's output held open", seen, returned == "302" and read)
    after = until(lambda: left(container, watched), 10)
    held("nothing left after the return", after, after == NOTHING)
    sh(container, f"rm -f {CREDENTIALS}")

    taken, unknown = uuid.uuid4().hex, uuid.uuid4().hex
    sh(container, f"systemd-run --unit={helper._unit(taken)} --quiet sleep 60")
    sh(container, f"rm -rf {COPIED} && mkdir {COPIED}")
    source = REPO / "lib" / "claude_vm" / "guest" / "helper" / "signin.py"
    copy = ["docker", "cp", str(source), f"{container}:{COPIED}/"]
    subprocess.run(copy, capture_output=True, timeout=60, check=True)
    quoted = shlex.quote(TAKEN)
    words = f"{ACCOUNT} {taken} {CLAUDE} {unknown}"
    found_taken = json.loads(sh(container, f"{PYTHON} -I -c {quoted} {words}"))
    status, said, refused, other = found_taken
    named = status == 1 and said["taken"] is True and refused != 0 and other["taken"] is False
    named = named and "NoSuchProperty" in other["error"]
    held("a taken name told by the unit loaded, another failure in systemd-run's words", found_taken, named)
    sh(container, f"systemctl stop {helper._unit(taken)}; systemctl reset-failed {helper._unit(unknown)}; true")
    sh(container, f"rm -rf {COPIED}")

    units = sh(container, "systemctl list-units --all --plain --no-legend 'aw-signin-*'")
    folders = sh(container, f"ls -A {helper.UNITS}")
    held("no unit and no folder of an attempt left at the end", (units, folders), units == "" and folders == "")
    return {"found": found, "failed": failed}


def main(mode: str, container: str) -> int:
    if mode == "setup":
        print(json.dumps({"changed": setup(container)}))
        return 0
    result = cases(container)
    print(json.dumps(result))
    return 1 if result["failed"] else 0


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("setup", "verify"):
        raise SystemExit("usage: driver.py setup|verify <the container's name>")
    sys.exit(main(sys.argv[1], sys.argv[2]))
