"""The updater (card L15, docs/architecture/engine.md §16.11): one JSON line on the connection systemd hands it from
names.UPDATER_SOCKET asks root for one of four things, update to a release, reboot, restart the service, or report, and
one JSON line answers. Run as `python3 -I -S` by the distribution's interpreter, it imports the standard library alone
and reads names.py by its path."""

from __future__ import annotations

import contextlib
import dataclasses
import fcntl
import hashlib
import importlib.util
import io
import json
import os
import platform
import re
import shutil
import stat
import sys
import time
import tomllib
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit


def _read_names() -> ModuleType:
    """names.py, read by its path in the folder above this program's, as no package's module."""
    path = Path(__file__).resolve().parent.parent / "names.py"
    spec = importlib.util.spec_from_file_location("updater_names", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"{path} is no module")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


if TYPE_CHECKING:
    from claude_vm.control import names
else:
    names = _read_names()

RELEASE = re.compile(r"v?[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}(-[0-9a-z]+(\.[0-9a-z]+)*)?\Z")
REQUESTS = ("update", "reboot", "restart", "report")
TAKES = {"update": ("version", "wait"), "reboot": ("wait",), "restart": ("wait",), "report": ()}
LINE = 4096
RECORD = "release.json"
ENVIRONMENT = ".venv"
UV = ".uv"
PYTHON = "3.14"
GROUP = "control"
UNIT_FILES = ("roles", "controller", "files", "systemd")
SYSTEMD = "/etc/systemd/system"
REBOOT_REQUIRED = "/run/reboot-required"
PATH = "/usr/sbin:/usr/bin:/sbin:/bin"
ENV = {"PATH": PATH, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "LC_ALL": "C.UTF-8"}
REFUSING = "/usr/bin/false"
SSH_ARMOUR = b"-----BEGIN SSH SIGNATURE-----"
ARMOUR = b"-----BEGIN "
SCHEMES = ("https",)
STEP = 60.0
SYNC = 1800.0
FETCH = 300.0
MOST = 1 << 28
WAIT = 3600.0
POLL = 5.0
SAID = 600
READS = (
    "import json, sys\nsys.path.insert(0, sys.argv[1])\nfrom claude_vm.control.service import store\n"
    "print(json.dumps({'store': str(store.PATH), 'format': len(store.MIGRATIONS)}))"
)


class Refused(Exception):
    """A request the updater does not carry out, said in one sentence that copies nothing of the request."""


def _call(argv: list[str], cwd: Path | str, env: dict[str, str] | None = None, seconds: float = STEP):
    """argv's exit status, output and error, run in cwd with env (ENV by default) within seconds; Refused where it did
    not start or end in time."""
    import subprocess

    try:
        done = subprocess.run(
            argv, cwd=cwd, env=env or ENV, stdin=subprocess.DEVNULL, capture_output=True, timeout=seconds, check=False
        )
    except OSError as error:
        raise Refused(f"{_plain(argv[0])} did not start ({error.strerror}).") from None
    except subprocess.TimeoutExpired:
        raise Refused(f"{_plain(' '.join(argv[:2]))} took longer than {seconds:g} s.") from None
    return done.returncode, done.stdout, done.stderr


def _out(argv: list[str], cwd: Path | str, step: str, env: dict[str, str] | None = None, seconds: float = STEP) -> str:
    status, out, err = _call(argv, cwd, env, seconds)
    if status != 0:
        raise Refused(f"{step} ended with exit {status}: {_plain(err.decode(errors='replace')) or 'it said nothing'}.")
    return out.decode(errors="replace")


def _systemctl(*words: str) -> tuple[int, str]:
    status, out, err = _call(["systemctl", *words], "/")
    return status, (out if status == 0 else err).decode(errors="replace")


@dataclasses.dataclass(frozen=True)
class Place:
    """Where the updater acts, names.py's paths on a controller; and systemctl, its words to its status and output."""

    releases: Path = Path(names.RELEASES)
    current: Path = Path(names.CURRENT)
    signers: Path = Path(names.SIGNERS)
    pythons: Path = Path(names.PYTHONS)
    cache: Path = Path(names.UV_CACHE)
    units: Path = Path(SYSTEMD)
    reboot: Path = Path(REBOOT_REQUIRED)
    systemctl: Callable[..., tuple[int, str]] = _systemctl


def main() -> int:
    line = sys.stdin.buffer.readline(LINE + 1)
    sys.stdout.write(json.dumps(answer(line, Place())) + "\n")
    sys.stdout.flush()
    return 0


def answer(line: bytes, place: Place) -> dict[str, Any]:
    """The answer to one request's line: ok and what was done, or not ok and why, in words of the updater's own."""
    try:
        return serve(decode(line), place)
    except Refused as refused:
        return {"ok": False, "said": str(refused)}
    except OSError as error:
        return {"ok": False, "said": f"The updater failed: {_plain(str(error))}."}


def decode(line: bytes) -> dict[str, Any]:
    """The request line holds, held to its one form: a JSON object, its request one of REQUESTS with what TAKES lists,
    no member twice; Refused otherwise, in words that never copy the line."""
    if len(line) > LINE:
        raise Refused(f"A request is one line of {LINE} bytes at most.")
    try:
        request = json.loads(line, object_pairs_hook=_once)
    except (ValueError, UnicodeDecodeError):
        raise Refused("A request is one JSON object on one line, with no member twice.") from None
    if not isinstance(request, dict) or request.get("request") not in REQUESTS:
        raise Refused(f"A request names one of {', '.join(REQUESTS)}.")
    kind = request["request"]
    if set(request) - {"request", *TAKES[kind]}:
        raise Refused(f"{kind} takes {' and '.join(TAKES[kind]) or 'nothing more'}.")
    if not isinstance(request.get("wait", False), bool):
        raise Refused("wait is true or false.")
    if kind == "update" and not (isinstance(request.get("version"), str) and RELEASE.match(request["version"])):
        raise Refused("update names a release by its tag: three numbers joined by dots, with or without a v first.")
    return request


def _once(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    found = dict(pairs)
    if len(found) != len(pairs):
        raise ValueError("a member twice")
    return found


def serve(request: dict[str, Any], place: Place) -> dict[str, Any]:
    if request["request"] == "report":
        return report(place)
    with _held(place):
        _idle(place, request.get("wait", False))
        if request["request"] == "update":
            return {"ok": True, "said": update(place, request["version"])}
        if request["request"] == "reboot":
            _act(place, "reboot")
            return {"ok": True, "said": "The controller reboots."}
        _act(place, "restart", names.SERVICE_UNIT)
        return {"ok": True, "said": f"{names.SERVICE_UNIT} is restarted."}


def report(place: Place) -> dict[str, Any]:
    """The release that runs, the releases kept, how many jobs run, and whether the system asks for a reboot."""
    running = _record(place.current)
    kept = sorted(each.name for each in _listed(place.releases) if _record(each) is not None)
    return {
        "ok": True,
        "current": running["version"] if running else None,
        "kept": kept,
        "jobs": len(_jobs(place)),
        "reboot": place.reboot.exists(),
    }


@contextlib.contextmanager
def _held(place: Place) -> Iterator[None]:
    """The releases' folder locked for one request at a time; Refused where another holds it."""
    try:
        handle = os.open(place.releases, os.O_RDONLY | os.O_DIRECTORY)
    except OSError as error:
        raise Refused(f"{place.releases} cannot be opened ({error.strerror}): no release is installed.") from None
    try:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused("Another request to the updater is under way: ask again when it has ended.") from None
        yield
    finally:
        os.close(handle)


def _jobs(place: Place) -> list[str]:
    """The active units that are instances of names.JOB_UNIT."""
    status, said = place.systemctl("list-units", "--type=service", "--state=active", "--plain", "--no-legend")
    if status != 0:
        raise Refused(f"systemctl list-units ended with exit {status}, so whether a job runs is not known.")
    units = [line.split()[0] for line in said.splitlines() if line.strip()]
    return [unit for unit in units if _template(unit) == names.JOB_UNIT]


def _template(unit: str) -> str:
    head, at, rest = unit.partition("@")
    return f"{head}@.{rest.rpartition('.')[2]}" if at else unit


def _idle(place: Place, wait: bool) -> None:
    """Nothing, once no job runs; Refused where one does and wait is false, or still does after WAIT seconds."""
    deadline = time.monotonic() + WAIT
    while running := _jobs(place):
        if not wait:
            raise Refused(f"A job runs ({_plain(', '.join(running))}): ask again with wait, or once it has ended.")
        if time.monotonic() >= deadline:
            raise Refused(f"A job still runs after {WAIT:g} s of waiting: nothing was done.")
        time.sleep(POLL)


def _act(place: Place, *words: str) -> None:
    status, said = place.systemctl(*words)
    if status != 0:
        raise Refused(f"systemctl {' '.join(words)} ended with exit {status}: {_plain(said) or 'it said nothing'}.")


def update(place: Place, version: str) -> str:
    """version switched to, from the release kept or a fresh clone of its tag, and the service restarted; Refused where
    it is older than the release that runs and not kept, or fails a check."""
    running = _record(place.current)
    if running is None:
        raise Refused(f"{place.current} names no release the updater installed: install the first one with control.")
    if version == running["version"]:
        return f"{version} is the release that runs: nothing to do."
    folder = place.releases / version
    if _record(folder) is not None:
        _kept(place, folder, version)
    elif _newer(version, running["version"]):
        _fetched(place, version, running["repository"], folder)
    else:
        raise Refused(f"{version} is not newer than {running['version']}, which runs, and is not kept: nothing to do.")
    target = _record(folder)
    if target is None:
        raise Refused(f"{folder} holds no whole release.")
    restoring = _restoring(target)
    if _units(place, folder):
        _act(place, "daemon-reload")
    if restoring is not None:
        _act(place, "stop", names.SERVICE_UNIT)
        _restore(*restoring)
    switch(place, version)
    _act(place, "restart", names.SERVICE_UNIT)
    for each in _listed(place.releases):
        if each.name not in (version, running["version"]):
            _removed(each)
    return f"{version} runs; {running['version']} is kept to go back to."


def _git(signers: Path, *words: str) -> list[str]:
    """git with words, no hook run, its verifiers pinned: SSH's to ssh-keygen and the file signers, every other to one
    that refuses."""
    pinned = [f"gpg.ssh.allowedSignersFile={signers}", "gpg.format=ssh", "gpg.ssh.program=ssh-keygen"]
    pinned += [f"{each}={REFUSING}" for each in ("gpg.program", "gpg.openpgp.program", "gpg.x509.program")]
    pinned += ["core.hooksPath=/dev/null", "core.fsmonitor=false"]
    return ["git", *[word for each in pinned for word in ("-c", each)], *words]


def _fetched(place: Place, tag: str, repository: str, folder: Path) -> None:
    """folder made whole from a fresh clone of tag: checked before anything is checked out, renamed into place, its
    environment synced there, and its record written last; nothing of it left where a step fails."""
    for left in [*place.releases.glob(f".{tag}.*"), folder]:
        _removed(left)
    staging = place.releases / f".{tag}.{os.getpid()}"
    try:
        clone = ["clone", "--no-local", "--no-checkout", "--depth", "1", "--branch", tag, "--", repository]
        _out(_git(place.signers, *clone, str(staging)), place.releases, f"git clone of {tag}")
        head = _checked(place, staging, tag)
        _out(_git(place.signers, "checkout", "--quiet", "--force", "--detach", head), staging, "git checkout")
        os.rename(staging, folder)
        _synced(place, folder, tag, repository)
    except BaseException:
        _removed(staging)
        _removed(folder)
        raise


def _kept(place: Place, folder: Path, tag: str) -> None:
    """A kept release checked again: its tag, its HEAD and its tracked files as the tag has them."""
    if folder.is_symlink():
        raise Refused(f"{folder} is a link, which the updater does not follow.")
    _checked(place, folder, tag)
    changed = _out(_git(place.signers, "status", "--porcelain", "--untracked-files=no"), folder, "git status")
    if changed.strip():
        raise Refused(f"{folder} has files changed from its tag {tag}: {_plain(changed)}")


def _checked(place: Place, tree: Path, tag: str) -> str:
    """The commit tree's HEAD is at, where it is tag's and tag passes `verified`; Refused otherwise."""
    head = _out(["git", "rev-parse", "--verify", "HEAD"], tree, "git rev-parse HEAD").strip()
    tagged = _out(["git", "rev-parse", "--verify", f"refs/tags/{tag}^{{commit}}"], tree, f"git rev-parse {tag}")
    if head != tagged.strip():
        raise Refused(f"{tree} is not at the tag {tag}.")
    verified(place, tree, tag)
    return head


def verified(place: Place, tree: Path, tag: str) -> None:
    """Nothing where tree's annotated tag `tag` carries that name in its own object and an SSH signature by a key the
    signers file allows under git's namespace, by `git verify-tag`; Refused otherwise, or where the file is not root's
    alone. The refusals of the base's check (lib/claude_vm/cli/release.py)."""
    _signers(place.signers)
    ref = f"refs/tags/{tag}"
    status, payload, err = _call(_git(place.signers, "cat-file", "tag", ref), tree)
    if status != 0:
        raise Refused(f"The tag {tag} is no annotated tag: git cat-file said {_said(err, status)}.")
    if _block(payload) != SSH_ARMOUR:
        raise Refused(f"The tag {tag} carries no SSH signature: a release is signed with an SSH key.")
    status, out, err = _call(_git(place.signers, "verify-tag", "-v", ref), tree)
    if status != 0:
        allowed = f"a key {place.signers} allows"
        raise Refused(f"The tag {tag} is no release signed by {allowed}: git verify-tag said {_said(err, status)}.")
    named = _named(out.decode(errors="replace"))
    if named != tag:
        signed = _plain(named) or "nothing"
        raise Refused(f"The tag {tag} is a signed tag named {signed}: a release is checked by its name.")


def _signers(path: Path) -> None:
    try:
        found = os.lstat(path)
    except OSError as error:
        raise Refused(f"{path} cannot be read ({error.strerror}): no release can be checked.") from None
    if not stat.S_ISREG(found.st_mode) or found.st_uid != os.geteuid() or found.st_mode & 0o022:
        raise Refused(f"{path} is not a file of the updater's own that no other may write: no release is checked.")


def _block(payload: bytes) -> bytes:
    opened = [each for each in payload.split(b"\n") if each.startswith(ARMOUR)]
    return opened[-1] if opened else b""


def _named(payload: str) -> str:
    for each in payload.split("\n"):
        if not each:
            break
        if each.startswith("tag "):
            return each.removeprefix("tag ")
    return ""


def _synced(place: Place, folder: Path, tag: str, repository: str) -> None:
    """folder's environment built by the uv its lock holds, from its lock, and its record written last: its version, its
    repository, and its store's path and format as its own Python answers READS."""
    uv = fetched_uv(folder)
    env = {
        **ENV,
        "UV_PROJECT_ENVIRONMENT": str(folder / ENVIRONMENT),
        "UV_PYTHON_INSTALL_DIR": str(place.pythons),
        "UV_CACHE_DIR": str(place.cache),
        "UV_PYTHON_DOWNLOADS": "automatic",
        "UV_NO_CONFIG": "1",
    }
    argv = [str(uv), "sync", "--locked", "--no-default-groups", "--group", GROUP, "--compile-bytecode"]
    _out([*argv, "--managed-python", "--python", PYTHON, "--project", str(folder)], folder, "uv sync", env, SYNC)
    python = folder / ENVIRONMENT / "bin" / "python"
    said = _out([str(python), "-I", "-c", READS, str(folder / "lib")], folder, f"What {tag} keeps")
    try:
        reads = json.loads(said)
        if not (isinstance(reads, dict) and isinstance(reads.get("store"), str) and _number(reads.get("format"))):
            raise ValueError
    except ValueError:
        raise Refused(f"{tag}'s Python did not say where its store is and at which format.") from None
    record = {"version": tag, "repository": repository, "store": reads["store"], "format": reads["format"]}
    written = folder / f".{RECORD}.{os.getpid()}"
    written.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    os.replace(written, folder / RECORD)


def fetched_uv(folder: Path) -> Path:
    """The uv of folder's uv.lock for this machine, fetched over SCHEMES and held to the lock's SHA-256, made folder's
    UV; Refused where the lock names none or the bytes differ."""
    try:
        lock = tomllib.loads((folder / "uv.lock").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        raise Refused(f"{folder}'s uv.lock cannot be read.") from None
    url, digest = _wheel(lock, platform.machine())
    if urlsplit(url).scheme not in SCHEMES:
        raise Refused(f"uv.lock names uv at {_plain(url)}, which is not fetched over {' or '.join(SCHEMES)}.")
    import urllib.request

    try:
        with urllib.request.urlopen(url, timeout=FETCH) as response:
            body = response.read(MOST + 1)
    except OSError as error:
        raise Refused(f"uv was not fetched from {_plain(url)}: {_plain(str(error))}.") from None
    if len(body) > MOST or hashlib.sha256(body).hexdigest() != digest:
        raise Refused(f"uv from {_plain(url)} is not the one uv.lock holds by its SHA-256.")
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as wheel:
            member = next(each for each in wheel.namelist() if re.fullmatch(r"[^/]+\.data/scripts/uv", each))
            program = wheel.read(member)
    except (zipfile.BadZipFile, StopIteration):
        raise Refused(f"uv from {_plain(url)} holds no uv program.") from None
    target = folder / UV
    target.write_bytes(program)
    target.chmod(0o755)
    return target


def _wheel(lock: dict[str, Any], machine: str) -> tuple[str, str]:
    for package in lock.get("package", []):
        if not isinstance(package, dict) or package.get("name") != "uv":
            continue
        for wheel in package.get("wheels", []):
            url, hashed = str(wheel.get("url", "")), str(wheel.get("hash", ""))
            tags = url.rpartition("/")[2].removesuffix(".whl").rpartition("-")[2].split(".")
            if hashed.startswith("sha256:") and any(
                each.startswith("manylinux") and each.endswith(f"_{machine}") for each in tags
            ):
                return url, hashed.removeprefix("sha256:")
    raise Refused(f"uv.lock names no uv for Linux on {_plain(machine)} with its SHA-256.")


def _units(place: Place, folder: Path) -> bool:
    """The unit files of names.UNITS that folder holds under UNIT_FILES put in place.units, mode 0644, each by a
    rename; whether any changed."""
    changed = False
    for unit in names.UNITS:
        found = folder.joinpath(*UNIT_FILES, unit)
        if not found.is_file():
            continue
        text, target = found.read_bytes(), place.units / unit
        if target.is_file() and target.read_bytes() == text:
            continue
        staged = place.units / f".{unit}.{os.getpid()}"
        staged.write_bytes(text)
        staged.chmod(0o644)
        os.replace(staged, target)
        changed = True
    return changed


def aside(store: Path, number: int) -> Path:
    """The copy of store at format number, as the store makes it before a migration (control/service/store.py)."""
    return store.with_name(f"{store.stem}.v{number}{store.suffix}")


def _restoring(target: dict[str, Any]) -> tuple[Path, Path] | None:
    """The store and its copy at target's format, where the store is at a later format; None where it is not."""
    store, reads = Path(target["store"]), target["format"]
    found = store_format(store)
    if found is None or found <= reads:
        return None
    kept = aside(store, reads)
    if store_format(kept) != reads:
        raise Refused(
            f"{store} is at format {found}, which {target['version']} does not read, and no copy at its format {reads}"
            " is kept: the way back is forward."
        )
    return store, kept


def store_format(path: Path) -> int | None:
    """The user_version of the SQLite file at path, read from its header; None where there is no file."""
    try:
        with path.open("rb") as handle:
            head = handle.read(100)
    except FileNotFoundError:
        return None
    if len(head) < 100 or not head.startswith(b"SQLite format 3\x00"):
        raise Refused(f"{path} is no SQLite file.")
    return int.from_bytes(head[60:64], "big")


def _restore(store: Path, kept: Path) -> None:
    """store replaced by a copy of kept, its owner and mode store's, by one rename; its journal removed."""
    owner = os.stat(store)
    staged = store.with_name(f".{store.name}.{os.getpid()}")
    shutil.copyfile(kept, staged)
    os.chown(staged, owner.st_uid, owner.st_gid)
    staged.chmod(stat.S_IMODE(owner.st_mode))
    with staged.open("rb") as handle:
        os.fsync(handle.fileno())
    os.replace(staged, store)
    store.with_name(f"{store.name}-journal").unlink(missing_ok=True)


def switch(place: Place, tag: str) -> None:
    """place.current made a link to tag's folder by one rename of a link made beside the releases."""
    staged = place.releases / f".link.{os.getpid()}"
    staged.unlink(missing_ok=True)
    os.symlink(place.releases / tag, staged)
    os.replace(staged, place.current)


def _record(folder: Path) -> dict[str, Any] | None:
    """folder's release record where it is whole and names folder's own release; None otherwise."""
    try:
        found = json.loads((folder / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(found, dict) or not all(isinstance(found.get(key), str) for key in ("version", "repository")):
        return None
    if not isinstance(found.get("store"), str) or not _number(found.get("format")):
        return None
    return found if Path(os.path.realpath(folder)).name == found["version"] else None


def _number(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _listed(folder: Path) -> list[Path]:
    try:
        return list(folder.iterdir())
    except OSError:
        return []


def _removed(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


def order(tag: str) -> tuple[tuple[int, ...], int, tuple[tuple[int, int | str], ...]]:
    """tag's place among releases as semver orders them, as the base's install orders them (cli/install.py)."""
    pre = tag.partition("-")[2]
    named = tuple((0, int(each)) if each.isdigit() else (1, each) for each in pre.split(".")) if pre else ()
    numbers = tuple(int(part) for part in tag.removeprefix("v").split("-", 1)[0].split("."))
    return numbers, 0 if pre else 1, named


def _newer(tag: str, running: str) -> bool:
    try:
        return order(tag) > order(running)
    except ValueError:
        return True


def _said(err: bytes, status: int) -> str:
    return _plain(err.decode(errors="replace")) or f"nothing, and ended with exit {status}"


def _plain(text: str) -> str:
    flat = " ".join("".join(each if each.isprintable() else " " for each in text).split())
    return flat if len(flat) <= SAID else flat[: SAID - 3] + "..."


if __name__ == "__main__":
    sys.exit(main())
