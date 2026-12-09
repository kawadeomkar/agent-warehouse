"""The helper's verbs signin-start, signin-complete and signin-end, run as a machine's account (card F16a, the
add-on's; §16.10): start leaves `claude auth login` waiting on a pipe, its pid and run recorded; complete reads what
claude answered keeper.WRITER's line; end ends it only while it is still that process and removes its files. Each
prints one JSON document and is its exit status: DONE, IN_THE_WAY, FAILED or BAD. Python 3.10's standard library alone.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import signal
import stat
import sys
import time
from collections.abc import Callable, Mapping

STEPS = ("start", "complete", "end")
DONE, IN_THE_WAY, FAILED, BAD = 0, 4, 5, 6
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


def main(step: str, asked: Mapping[str, object]) -> int:
    """step, one of STEPS, of the attempt asked's id, in asked's files: its exit status, after its one document."""
    files, ident = _files(asked), asked.get("id")
    if step not in STEPS or files is None or not (isinstance(ident, str) and ID.match(ident)):
        return _answered(BAD, {"error": "signin is asked for its attempt's id and files"})
    return {"start": start, "complete": complete, "end": end}[step](asked, files, ident)
