"""The helper's verbs signin-start, signin-complete, signin-end and signin-watch (cards F16a and F26, the add-on's;
§16.10): as root, asked for UNIT, claude waits in a transient unit of systemd's named for the attempt; as the account,
on a pipe with its pid and run recorded (complete reads what claude answered keeper.WRITER's line). end ends it only
while it is still that attempt's; watch reads claude's words to the unit's end. Each prints one JSON document and is its
exit status: DONE, IN_THE_WAY, FAILED, BAD or NO_UNIT. Python 3.10's standard library alone."""

from __future__ import annotations

import fcntl
import grp
import json
import os
import pwd
import re
import shlex
import shutil
import signal
import stat
import sys
import time
import urllib.parse
from collections.abc import Callable, Mapping

STEPS = ("start", "complete", "end", "watch")
DONE, IN_THE_WAY, FAILED, BAD, NO_UNIT = 0, 4, 5, 6, 7
NAMES = ("out", "pipe", "pid", "run", "status", "browser", "page")
ID = re.compile(r"[0-9a-f]{32}\Z")
PID = re.compile(rb"[1-9][0-9]{0,9}\Z")
CLAIMED = "auth login"
BROWSER = "#!/bin/sh\nprintf '%s\\n' \"$*\" > {page}\n"
KEPT = 64 * 1024
RECORD_MOST = 4096
STEP = 0.1
GRACE = 1.0
SETTLE = 2.0
PS_SECONDS = 10
STARTING = 10.0
UNIT = "system"
UNITS = "/run/aw-signin"
PREFIX = "aw-signin-"
SYSTEMCTL = "/usr/bin/systemctl"
SYSTEMD_RUN = "/usr/bin/systemd-run"
BOOTED = "/run/systemd/system"
SHOWN = ("LoadState", "ActiveState", "InvocationID", "MainPID")
WAITS = ("active", "activating", "reloading")
ACCOUNT = re.compile(r"[a-z_][a-z0-9_.-]{0,31}\Z")
PLAIN = re.compile(r"[^\s%$\\\"';]+\Z")
CALLBACK = re.compile(r"http://localhost:([1-9][0-9]{0,4})/callback\Z")
LOCK = "/run/aw-signin.lock"
PAGE_PATTERN = r"^https://(claude[.]com/cai|claude[.]ai)/oauth/authorize[?]"
SHELL = 'exec 0<>"$1" && shift && exec "$@"'
STOPPING = 30
REAPER = """import json, os, stat, subprocess, sys
given = json.loads(sys.argv[1])
files, ident = given["files"], given["id"]
def written(path, text):
    made = path + "." + ident
    handle = os.open(made, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        os.write(handle, text.encode())
    finally:
        os.close(handle)
    os.rename(made, path)
try:
    pipe = os.open(files["pipe"], os.O_RDWR | os.O_NOFOLLOW)
    if not stat.S_ISFIFO(os.fstat(pipe).st_mode):
        raise OSError(0, "what is at the pipe's path is not a pipe")
    out = os.open(files["out"], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    env = dict(os.environ, BROWSER=files["browser"])
    child = subprocess.Popen(given["argv"], stdin=pipe, stdout=out, stderr=out, env=env)
except OSError as error:
    sys.stderr.write(error.strerror or type(error).__name__)
    sys.exit(1)
os.close(pipe)
os.close(out)
written(files["pid"], str(child.pid) + chr(10))
try:
    status = child.wait(timeout=given["lasts"])
except subprocess.TimeoutExpired:
    child.terminate()
    try:
        status = child.wait(timeout=1)
    except subprocess.TimeoutExpired:
        child.kill()
        status = child.wait()
written(files["status"], json.dumps({"id": ident, "status": 128 - status if status < 0 else status}))
"""


def _answered(status: int, document: Mapping[str, object]) -> int:
    sys.stdout.write(json.dumps(document) + "\n")
    sys.stdout.flush()
    return status


def _files(asked: Mapping[str, object]) -> dict[str, str] | None:
    """Each of NAMES's paths, ~ the account's home, all in one folder; None where asked does not give them so."""
    given = asked.get("files")
    if not isinstance(given, dict):
        return None
    found = {name: os.path.expanduser(given.get(name, "")) for name in NAMES if isinstance(given.get(name), str)}
    folders = {os.path.dirname(path) for path in found.values()}
    if len(found) != len(NAMES) or len(folders) != 1 or not all(os.path.isabs(path) for path in found.values()):
        return None
    return found


def _read(path: str, most: int = KEPT) -> bytes:
    """At most most bytes of the file at path, no link followed; b"" where there is none to read."""
    try:
        handle = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return b""
    try:
        if not stat.S_ISREG(os.fstat(handle).st_mode):
            return b""
        return os.read(handle, most)
    finally:
        os.close(handle)


def _written(path: str, text: str, ident: str) -> None:
    """text as the whole file at path, 0600, made beside it and renamed over it, so no reader sees part of it."""
    made = f"{path}.{ident}"
    handle = os.open(made, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        os.write(handle, text.encode())
    finally:
        os.close(handle)
    os.rename(made, path)


def _status(files: Mapping[str, str], ident: str) -> int | None:
    """claude's exit status as the attempt ident's reaper recorded it; None while it has not ended."""
    try:
        found = json.loads(_read(files["status"], RECORD_MOST) or b"null")
    except ValueError:
        return None
    if not isinstance(found, dict) or found.get("id") != ident:
        return None
    status = found.get("status")
    return status if isinstance(status, int) and not isinstance(status, bool) else None


def _pid(files: Mapping[str, str]) -> int | None:
    found = _read(files["pid"], 16).strip()
    return int(found) if PID.match(found) else None


def _recorded(files: Mapping[str, str]) -> tuple[str, str]:
    """The run record's text, Latin-1, which reads any bytes, and the attempt's ID in it, "" where it holds none."""
    said = _read(files["run"], RECORD_MOST).decode("latin-1").strip()
    try:
        found = json.loads(said)
    except ValueError:
        found = None
    ident = found.get("id") if isinstance(found, dict) else None
    return said, ident if isinstance(ident, str) and ID.match(ident) else ""


def _claude(pid: int) -> bool:
    """Whether the process at pid is a claude auth login, by its whole command line (ps -ww)."""
    import subprocess

    argv = ["ps", "-ww", "-o", "args=", "-p", str(pid)]
    try:
        done = subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=PS_SECONDS, check=False)
    except (OSError, subprocess.SubprocessError):
        return False
    return CLAIMED in done.stdout


def _lines(path: str, offset: int = 0) -> list[str]:
    return _read(path, offset + KEPT)[offset:].decode("utf-8", "replace").splitlines()


def _until(done: Callable[[], object], seconds: float) -> bool:
    until = time.monotonic() + seconds
    while not done():
        if time.monotonic() >= until:
            return False
        time.sleep(STEP)
    return True


def _started(files: Mapping[str, str], argv: list[str], lasts: int, ident: str) -> int | str:
    """claude's pid, started by REAPER, a program of its own session that outlives this verb; why not, where it did
    not start."""
    import subprocess

    given = json.dumps({"files": dict(files), "argv": argv, "lasts": lasts, "id": ident})
    null = subprocess.DEVNULL
    reaper = subprocess.Popen(
        [sys.executable, "-I", "-B", "-c", REAPER, given],
        stdin=null,
        stdout=null,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    _until(lambda: _pid(files) is not None or reaper.poll() is not None, STARTING)
    pid = _pid(files)
    if pid is not None:
        return pid
    if reaper.poll() is None:
        return f"no pid within {STARTING:g} seconds"
    assert reaper.stderr is not None
    said = reaper.stderr.read(KEPT).decode("utf-8", "replace").strip()
    return said or f"its reaper exited {reaper.returncode}"


def _earlier(files: Mapping[str, str]) -> dict[str, object] | None:
    """An earlier attempt whose claude still waits: its pid, its run record's text and its ID; None for none."""
    pid = _pid(files)
    if pid is None:
        return None
    said, ident = _recorded(files)
    if (ident and _status(files, ident) is not None) or not _claude(pid):
        return None
    return {"pid": pid, "run": said, "id": ident}


def start(asked: Mapping[str, object], files: dict[str, str], ident: str) -> int:
    claude, words, record = asked.get("claude"), asked.get("words"), asked.get("record")
    lasts, page, full = asked.get("lasts"), asked.get("page"), asked.get("full")
    if not (isinstance(claude, str) and os.path.isabs(claude) and isinstance(record, dict)):
        return _answered(BAD, {"error": "start is asked for claude's path and the run's record"})
    if not (isinstance(words, list) and all(isinstance(word, str) for word in words)):
        return _answered(BAD, {"error": "start is asked for claude's words as a list"})
    if not (isinstance(lasts, int) and lasts > 0 and isinstance(page, (int, float)) and isinstance(full, (int, float))):
        return _answered(BAD, {"error": "start is asked for its seconds"})
    other = _earlier(files)
    if other is not None:
        return _answered(IN_THE_WAY, {"other": other})
    os.umask(0o077)
    folder = os.path.dirname(files["out"])
    os.makedirs(folder, mode=0o700, exist_ok=True)
    os.chmod(folder, 0o700)
    for name in NAMES:
        try:
            os.unlink(files[name])
        except FileNotFoundError:
            pass
    browser = os.open(files["browser"], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o700)
    os.write(browser, BROWSER.format(page=shlex.quote(files["page"])).encode())
    os.close(browser)
    os.mkfifo(files["pipe"], 0o600)
    _written(files["run"], json.dumps({**record, "id": ident}) + "\n", ident)
    pid = _started(files, [claude, *CLAIMED.split(), *words], lasts, ident)
    if isinstance(pid, str):
        return _answered(FAILED, {"error": f"claude did not start: {pid}"})
    shown = _until(lambda: b"https://" in _read(files["out"]) or _status(files, ident) is not None, float(page))
    if shown and _status(files, ident) is None:
        _until(lambda: _read(files["page"]) or _status(files, ident) is not None, float(full))
    lines = _lines(files["out"]) + _lines(files["page"])
    return _answered(DONE, {"started": pid, "ended": _status(files, ident), "lines": lines})


def complete(asked: Mapping[str, object], files: dict[str, str], ident: str) -> int:
    offset, answer, again = asked.get("offset"), asked.get("answer"), asked.get("asked")
    if not (isinstance(offset, int) and isinstance(answer, (int, float)) and isinstance(again, (int, float))):
        return _answered(BAD, {"error": "complete is asked for the output's offset and its seconds"})
    if _recorded(files)[1] != ident:
        return _answered(IN_THE_WAY, {"other": True})
    said = _until(lambda: _status(files, ident) is not None or _read(files["out"])[offset:].strip(), float(answer))
    if said and _status(files, ident) is None:
        _until(lambda: _status(files, ident) is not None, float(again))
    return _answered(DONE, {"ended": _status(files, ident), "lines": _lines(files["out"], offset)})


def end(asked: Mapping[str, object], files: dict[str, str], ident: str) -> int:
    if _recorded(files)[1] != ident:
        return _answered(IN_THE_WAY, {"other": True})
    pid, ended = _pid(files), False
    if pid is not None and _status(files, ident) is None and _claude(pid):
        os.kill(pid, signal.SIGTERM)
        ended = True
        still = not _until(lambda: _status(files, ident) is not None or not _claude(pid), GRACE)
        if still and _status(files, ident) is None and _claude(pid):
            os.kill(pid, signal.SIGKILL)
    if pid is not None:
        _until(lambda: _status(files, ident) is not None, SETTLE)
    status, lines = _status(files, ident), _lines(files["out"])
    for name in NAMES:
        try:
            os.unlink(files[name])
        except FileNotFoundError:
            pass
    return _answered(DONE, {"ended": ended, "status": status, "lines": lines})


def _run(argv: list[str], seconds: float = PS_SECONDS) -> tuple[int, str, str]:
    """argv run to its end: its exit status, what it printed and what it said; 255 and why where it did not run."""
    import subprocess

    try:
        done = subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=seconds, check=False)
    except (OSError, subprocess.SubprocessError) as error:
        return 255, "", str(error)
    return done.returncode, done.stdout, done.stderr


def _unit(ident: str) -> str:
    return f"{PREFIX}{ident}.service"


def _folder(ident: str) -> str:
    return f"{UNITS}/{ident}"


def _show(name: str) -> dict[str, str]:
    """The unit name's SHOWN properties as systemctl show says them; {} where it did not answer."""
    status, said, _ = _run([SYSTEMCTL, "show", name, "--property=" + ",".join(SHOWN)])
    found: dict[str, str] = {}
    for line in said.splitlines() if status == 0 else []:
        key, _, value = line.partition("=")
        found[key] = value
    return found


def _units() -> list[str]:
    """Every attempt's unit systemd has loaded, by its name."""
    argv = [SYSTEMCTL, "list-units", "--all", "--plain", "--no-legend", "--type=service", PREFIX + "*"]
    found = []
    for line in _run(argv)[1].splitlines():
        words = [word for word in line.split() if word.startswith(PREFIX) and word.endswith(".service")]
        found.extend(words[:1])
    return found


def _record(ident: str) -> dict[str, object] | None:
    """The record in the attempt ident's folder, where it is one and names ident; None where not."""
    try:
        found = json.loads(_read(f"{_folder(ident)}/record", RECORD_MOST) or b"null")
    except ValueError:
        return None
    return found if isinstance(found, dict) and found.get("id") == ident else None


def _number(text: object) -> int:
    return int(text) if isinstance(text, str) and text.isdigit() else 0


def _waiting(seen: Mapping[str, str], kept: Mapping[str, object] | None) -> bool:
    """Whether the unit seen still waits as the attempt its record kept started it."""
    invocation = seen.get("InvocationID")
    return seen.get("ActiveState") in WAITS and kept is not None and kept.get("invocation") == invocation


def port(page: str) -> int | None:
    """The port of the callback in page's redirect_uri, as guest/signin/claude.py reads it; None where there is none."""
    if not re.match(PAGE_PATTERN, page):
        return None
    given = urllib.parse.parse_qs(urllib.parse.urlsplit(page).query).get("redirect_uri", [])
    found = CALLBACK.match(given[0]) if len(given) == 1 else None
    return int(found.group(1)) if found and int(found.group(1)) <= 65535 else None


def argv(ident: str, user: pwd.struct_passwd, group: str, claude: str, words: list[str], lasts: int) -> list[str]:
    """systemd-run's words for the attempt ident: claude, as user, on the pipe its shell opens (§16.10)."""
    folder = _folder(ident)
    return [
        SYSTEMD_RUN,
        f"--unit={_unit(ident)}",
        f"--uid={user.pw_name}",
        f"--gid={group}",
        "--service-type=exec",
        "--no-block",
        "--quiet",
        "--collect",
        *("-p", f"RuntimeMaxSec={lasts}", "-p", "KillMode=control-group", "-p", "TimeoutStopSec=5"),
        *("-p", "NoNewPrivileges=yes", "-p", f"WorkingDirectory={user.pw_dir}"),
        *("-p", f"StandardOutput=file:{folder}/out", "-p", "StandardError=inherit"),
        *("-p", f"ExecStopPost=+/bin/rm -rf {folder}"),
        f"--setenv=HOME={user.pw_dir}",
        f"--setenv=BROWSER={folder}/browser",
        *("--", "/bin/sh", "-c", SHELL, "sh", f"{folder}/in", claude, *CLAIMED.split(), *words),
    ]


def _made(path: str, gid: int, mode: int, text: str | None) -> None:
    """A new file at path, root's and gid's at mode: a pipe where text is None, else text."""
    if text is None:
        os.mkfifo(path, 0o600)
    else:
        handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            os.write(handle, text.encode())
        finally:
            os.close(handle)
    os.chown(path, 0, gid)
    os.chmod(path, mode)


def _here() -> bool:
    return os.geteuid() == 0 and os.path.isdir(BOOTED) and os.access(SYSTEMD_RUN, os.X_OK)


def _unit_start(asked: Mapping[str, object], ident: str) -> int:
    account, claude, words, record = asked.get("account"), asked.get("claude"), asked.get("words"), asked.get("record")
    lasts, page, full = asked.get("lasts"), asked.get("page"), asked.get("full")
    if not (isinstance(account, str) and ACCOUNT.match(account) and isinstance(record, dict)):
        return _answered(BAD, {"error": "start is asked for the account and the run's record"})
    if not (isinstance(claude, str) and os.path.isabs(claude) and PLAIN.match(claude)):
        return _answered(BAD, {"error": "start is asked for claude's path, one plain word"})
    if not (isinstance(words, list) and all(isinstance(word, str) and PLAIN.match(word) for word in words)):
        return _answered(BAD, {"error": "start is asked for claude's words as a list of plain words"})
    if not (isinstance(lasts, int) and lasts > 0 and isinstance(page, (int, float)) and isinstance(full, (int, float))):
        return _answered(BAD, {"error": "start is asked for its seconds"})
    if not _here():
        return _answered(NO_UNIT, {"error": "no unit of systemd's is started here as root"})
    lock = os.open(LOCK, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(lock)
        return _answered(FAILED, {"error": "another sign-in is being started there"})
    try:
        return _unit_locked(ident, account, claude, words, record, lasts, float(page), float(full))
    finally:
        os.close(lock)


def _unit_locked(
    ident: str,
    account: str,
    claude: str,
    words: list[str],
    record: dict[str, object],
    lasts: int,
    page: float,
    full: float,
) -> int:
    try:
        user = pwd.getpwnam(account)
        group = grp.getgrgid(user.pw_gid).gr_name
    except KeyError:
        return _answered(FAILED, {"error": f"there is no account {account} here"})
    if not (os.path.isabs(user.pw_dir) and PLAIN.match(user.pw_dir)):
        return _answered(FAILED, {"error": f"{account}'s home is not one plain word"})
    for name in _units():
        other = name[len(PREFIX) : -len(".service")]
        if not ID.match(other):
            continue
        seen = _show(name)
        kept = _record(other)
        if kept is not None and _waiting(seen, kept):
            run, at, invocation = json.dumps(kept.get("run")), _number(seen.get("MainPID")), kept.get("invocation")
            waiting = {"id": other, "invocation": invocation, "pid": at, "run": run, "port": kept.get("port")}
            return _answered(IN_THE_WAY, {"other": waiting})
        _run([SYSTEMCTL, "stop", name], STOPPING)
        _run([SYSTEMCTL, "reset-failed", name])
    os.makedirs(UNITS, mode=0o755, exist_ok=True)
    os.chmod(UNITS, 0o755)
    for entry in os.listdir(UNITS):
        if not (ID.match(entry) and _show(_unit(entry)).get("LoadState") == "loaded"):
            shutil.rmtree(os.path.join(UNITS, entry), ignore_errors=True)
    name, folder = _unit(ident), _folder(ident)
    if _show(name).get("LoadState") != "not-found":
        return _answered(FAILED, {"error": f"systemd already has a unit {name}", "taken": True})
    os.mkdir(folder, 0o700)
    os.chown(folder, 0, user.pw_gid)
    os.chmod(folder, 0o750)
    _made(f"{folder}/in", user.pw_gid, 0o660, None)
    _made(f"{folder}/page", user.pw_gid, 0o660, "")
    _made(f"{folder}/browser", user.pw_gid, 0o750, BROWSER.format(page=shlex.quote(f"{folder}/page")))
    began, login = time.time(), _identity(account)
    status, _, said = _run(argv(ident, user, group, claude, words, lasts))
    if status != 0:
        shutil.rmtree(folder, ignore_errors=True)
        return _answered(FAILED, not_started(name, status, said))
    kept = {"run": record, "account": account, "started": began, "deadline": began + lasts}
    return _unit_shown(ident, page, full, kept, login)


def not_started(name: str, status: int, said: str) -> dict[str, object]:
    """Why systemd-run did not start name, exiting status, said: taken only where systemd has name loaded after it."""
    if _show(name).get("LoadState") == "loaded":
        return {"error": f"systemd did not start {name}: its name is taken", "taken": True}
    why = said.strip()[-300:] or "it said nothing"
    return {"error": f"systemd did not start {name}: systemd-run exited {status}: {why}", "taken": False}


def _unit_shown(ident: str, page: float, full: float, kept: Mapping[str, object], login: list[int]) -> int:
    """The attempt ident just started, shown (_unit_read) and answered; its unit stopped (_stopped) where anything
    after its start fails, or its answer cannot be given (_unanswered)."""
    name = _unit(ident)
    try:
        shown = _unit_read(ident, page, full, kept, login)
    except BaseException:
        _stopped(name)
        raise
    try:
        return _answered(DONE, shown)
    except OSError:
        return _unanswered(name)


def _unit_read(ident: str, page: float, full: float, kept: Mapping[str, object], login: list[int]) -> dict[str, object]:
    """The attempt ident just started: its pages read through claude's output held open, its record written where it
    waits; login, the account's login file as it was before the start (_identity's), shown beside them."""
    name, folder = _unit(ident), _folder(ident)
    held: list[int] = []

    def said() -> bytes:
        if not held:
            try:
                held.append(os.open(f"{folder}/out", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK))
            except OSError:
                return b""
        return os.pread(held[0], KEPT, 0)

    def ended() -> bool:
        return bool(held) and os.fstat(held[0]).st_nlink == 0 or _show(name).get("ActiveState") not in WAITS

    try:
        _until(lambda: said() or ended(), STARTING)
        if _until(lambda: b"https://" in said() or ended(), page) and not ended():
            _until(lambda: _read(f"{folder}/page") or ended(), full)
        seen, lines = _show(name), said().decode("utf-8", "replace").splitlines() + _lines(f"{folder}/page")
        over = ended()
    finally:
        for handle in held:
            os.close(handle)
    invocation = seen.get("InvocationID", "")
    pages = [line.strip() for line in _lines(f"{folder}/page")]
    pid = _number(seen.get("MainPID"))
    shown = {"unit": name, "invocation": invocation, "started": pid, "began": kept["started"], "lines": lines}
    shown["login"] = login
    if over or not ID.match(invocation):
        return {**shown, "ended": True}
    record = {**kept, "id": ident, "invocation": invocation, "port": port(pages[0]) if pages else None}
    _made(f"{folder}/record", os.stat(folder).st_gid, 0o640, json.dumps(record) + "\n")
    return {**shown, "ended": False, "deadline": kept["deadline"]}


def _stopped(name: str) -> None:
    """The unit name, just started, stopped and its failure reset."""
    _run([SYSTEMCTL, "stop", name], STOPPING)
    _run([SYSTEMCTL, "reset-failed", name])


def _unanswered(name: str) -> int:
    """The unit name, just started, stopped where its start could not be answered (its asker gone): FAILED, standard
    output put on /dev/null so that nothing more is written to it."""
    _stopped(name)
    gone = os.open(os.devnull, os.O_WRONLY)
    os.dup2(gone, sys.stdout.fileno(), inheritable=False)
    os.close(gone)
    return FAILED


def _unit_end(asked: Mapping[str, object], ident: str) -> int:
    invocation = asked.get("invocation")
    if not (isinstance(invocation, str) and ID.match(invocation)):
        return _answered(BAD, {"error": "end is asked for the unit's invocation"})
    if not _here():
        return _answered(NO_UNIT, {"error": "no unit of systemd's is ended here as root"})
    name, folder = _unit(ident), _folder(ident)
    seen, kept = _show(name), _record(ident)
    now = seen.get("InvocationID", "")
    if (kept is not None and kept.get("invocation") != invocation) or (now and now != invocation):
        return _answered(IN_THE_WAY, {"other": True})
    ended = now == invocation and seen.get("ActiveState") in WAITS
    if ended:
        _run([SYSTEMCTL, "stop", name], STOPPING)
    if now == invocation:
        _run([SYSTEMCTL, "reset-failed", name])
    _until(lambda: not os.path.lexists(folder), SETTLE)
    if os.path.lexists(folder) and _show(name).get("LoadState") != "loaded":
        shutil.rmtree(folder, ignore_errors=True)
    if ended:
        return _answered(DONE, {"ended": True})
    return _answered(DONE, {"ended": False, "login": _login(asked.get("account"), asked.get("login"))})


def _unit_watch(asked: Mapping[str, object], ident: str) -> int:
    invocation, seconds = asked.get("invocation"), asked.get("seconds")
    if not (isinstance(invocation, str) and ID.match(invocation) and isinstance(seconds, (int, float))):
        return _answered(BAD, {"error": "watch is asked for the unit's invocation and its seconds"})
    if not _here():
        return _answered(NO_UNIT, {"error": "no unit of systemd's is watched here as root"})
    try:
        handle = os.open(f"{_folder(ident)}/out", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        login = _login(asked.get("account"), asked.get("login"))
        return _answered(DONE, {"ended": True, "watched": False, "lines": [], "login": login})
    try:
        kept = _record(ident)
        if os.fstat(handle).st_nlink and (kept is None or kept.get("invocation") != invocation):
            return _answered(IN_THE_WAY, {"other": True})
        _until(lambda: os.fstat(handle).st_nlink == 0, float(seconds))
        said, ended = os.pread(handle, KEPT, 0), os.fstat(handle).st_nlink == 0
    finally:
        os.close(handle)
    lines = said.decode("utf-8", "replace").splitlines()
    return _answered(DONE, {"ended": ended, "watched": True, "lines": lines})


def _identity(account: str) -> list[int]:
    """account's login file of Claude Code's as it is: its device, inode, size and mtime in nanoseconds; [] where there
    is none, or it is not a plain file."""
    try:
        found = os.lstat(os.path.join(pwd.getpwnam(account).pw_dir, ".claude", ".credentials.json"))
    except (KeyError, OSError):
        return []
    return [found.st_dev, found.st_ino, found.st_size, found.st_mtime_ns] if stat.S_ISREG(found.st_mode) else []


def _login(account: object, before: object) -> str:
    """account's login file of Claude Code's against before, its _identity at the attempt's start: "new" where it is
    there and differs, whoever wrote it since, "old" where it is as it was, "none" where there is none; "unknown" where
    either is not given. No clock decides it."""
    known = isinstance(before, list) and len(before) in (0, 4) and all(type(number) is int for number in before)
    if not (isinstance(account, str) and ACCOUNT.match(account) and known):
        return "unknown"
    now = _identity(account)
    return "none" if not now else "old" if now == before else "new"


def main(step: str, asked: Mapping[str, object]) -> int:
    """step, one of STEPS, of the attempt asked's id: in UNIT's transient unit where asked names it, else in asked's
    files; its exit status, after its one document."""
    ident = asked.get("id")
    if step in STEPS and asked.get("unit") == UNIT and isinstance(ident, str) and ID.match(ident):
        units = {"start": _unit_start, "end": _unit_end, "watch": _unit_watch}
        if step not in units:
            return _answered(BAD, {"error": "a unit's code is written by its writer, never through the helper"})
        return units[step](asked, ident)
    files = _files(asked)
    if step not in STEPS[:3] or files is None or not (isinstance(ident, str) and ID.match(ident)):
        return _answered(BAD, {"error": "signin is asked for its attempt's id and files"})
    return {"start": start, "complete": complete, "end": end}[step](asked, files, ident)
