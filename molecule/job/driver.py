"""The job scenario's driver: the add-on's job unit under the systemd of a container, through `docker exec`, as the
control VM runs it (docs/architecture/testing.md §11.3, docs/architecture/engine/11-control.md §16.11).

converge.yml runs `driver.py setup <container>`: the service's and the jobs' accounts in the groups names.GROUPS and
OWN_GROUPS put them in, the jobs' folder at the mode the starter asks, this checkout's interpreter with the few packages
the job's modules import, its lib/, and the card's two units as units.units() writes them, the template's ExecStart=
work.py, which runs the card's main.main with the scenario's three kinds of work; one line of JSON, whether any of it
changed (a copy, a unit, the folder's mode, the accounts). verify.yml runs `driver.py verify <container>`: service.py as
the service's account, then each job's folder read back as root; one line of JSON, the cases that failed among it, and
exit 0 only where none did.
"""

from __future__ import annotations

import functools
import hashlib
import json
import stat
import subprocess
import sys
import sysconfig
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "lib"))
sys.path.insert(0, str(HERE))

import service
import work

from claude_vm.control import names  # noqa: TID251
from claude_vm.control.job import opening, units  # noqa: TID251
from claude_vm.control.service import jobs, starter  # noqa: TID251
from claude_vm.runs import job as runs

OPT = "/opt/agent-warehouse-job"
PYTHON = f"{OPT}/python/bin/python3"
PACKAGES = ("cryptography", "cffi", "_cffi_backend", "pyrage", "yaml", "_yaml")
# the same files tar the same bytes, so that a second converge sees no change
SAME = ("--sort=name", "--mtime=@0", "--owner=0", "--group=0", "--numeric-owner")
LEFT_OUT = ("--exclude=__pycache__", "--exclude=test", "--exclude=idle_test", "--exclude=tkinter")
IMPORTED = "import claude_vm.control.job.main, claude_vm.control.job.exit, claude_vm.control.service.starter"
NOLOGIN = "/usr/sbin/nologin"
REFUSED = ("EACCES", "EPERM", "EROFS")
TRIED = (
    "up_list", "up_append", "up_create", "up_replace", "up_rename", "up_remove", "path_append", "path_create",
    "path_remove", "proc_list", "proc_open", "runtime_read", "runtime_create", "child_own_fds", "child_root",
    "child_environ", "shm_other", "run_lock",
)  # fmt: skip
# another job's /dev/shm and runtime directory are not seen at all
UNSEEN = {"shm_other": "ENOENT", "runtime_read": "ENOENT", "runtime_create": "ENOENT"}
GONE = 'for i in $(seq 50); do [ -z "$(ls -A {run})" ] && break; sleep 0.2; done; ls -lAn {run} 2>/dev/null || true'
# coredump_filter with no mapping kept, the job's and its child's, beside RLIMIT_CORE's 0 (review 533's 4)
CORE_NONE = "00000000"
FOLDER = {jobs.INPUTS, starter.UNIT, runs.RECORD, jobs.EVENTS}


def docker(container: str, *argv: str, user: str = "root", given: bytes | None = None, check: bool = True) -> str:
    """argv run on container as user, given on its standard input: what it printed, stripped."""
    asked = ["docker", "exec", *(["-i"] if given is not None else []), "-u", user, container, *argv]
    done = subprocess.run(asked, input=given, capture_output=True, timeout=300, check=False)
    if check and done.returncode != 0:
        raise SystemExit(f"{' '.join(argv)} ended with {done.returncode}: {done.stderr.decode(errors='replace')}")
    return done.stdout.decode(errors="replace").strip()


def copied(container: str, source: Path, target: str, entries: list[str]) -> bool:
    """entries of source copied into target on container, root's, as tar keeps their modes, where the copy there is not
    of the same bytes: whether it was."""
    packed = subprocess.run(["tar", "-C", str(source), *LEFT_OUT, *SAME, "-cf", "-", *entries], capture_output=True)
    if packed.returncode != 0:
        raise SystemExit(f"tar of {source} ended with {packed.returncode}: {packed.stderr.decode(errors='replace')}")
    digest = hashlib.sha256(packed.stdout).hexdigest()
    mark = f"{target}/.agent-warehouse-job-{hashlib.sha256(' '.join(entries).encode()).hexdigest()[:16]}"
    if docker(container, "cat", mark, check=False) == digest:
        return False
    docker(container, "mkdir", "-p", target)
    docker(container, "tar", "-C", target, "--no-same-owner", "-xf", "-", given=packed.stdout)
    return put(container, mark, digest)


def put(container: str, path: str, text: str) -> bool:
    """text written at path on container where what is there differs: whether it did."""
    if docker(container, "cat", path, check=False) == text.strip():
        return False
    docker(container, "sh", "-c", f"cat > {path}", given=text.encode())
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


def setup(container: str) -> dict[str, object]:
    made = subprocess.run(["docker", "exec", container, "id", "-u", names.SERVICE], capture_output=True).returncode != 0
    for account in (names.SERVICE, names.JOB) if made else ():
        docker(container, "useradd", "--system", "--user-group", "--no-create-home", "--shell", NOLOGIN, account)
    for group, members in (names.GROUPS | names.OWN_GROUPS).items() if made else ():
        docker(container, "groupadd", "--force", "--system", group)
        for member in (member for member in members if member in (names.SERVICE, names.JOB)):
            docker(container, "usermod", "--append", "--groups", group, member)
    changed = [made, copied(container, standalone(), f"{OPT}/python", ["."])]
    site = Path(sysconfig.get_path("purelib"))
    wanted = sorted(entry.name for entry in site.iterdir() if entry.name.split(".")[0].split("-")[0] in PACKAGES)
    there = docker(container, PYTHON, "-I", "-c", "import sysconfig; print(sysconfig.get_path('purelib'))")
    changed += [copied(container, site, there, wanted), copied(container, REPO / "lib", f"{OPT}/lib", ["claude_vm"])]
    changed += [copied(container, HERE, OPT, ["work.py", "service.py"])]
    changed += [put(container, f"{there}/agent-warehouse-job.pth", f"{OPT}/lib\n")]
    docker(container, PYTHON, "-I", "-c", IMPORTED, user=names.JOB)
    folder = f"{starter.JOBS_MODE:o} {names.SERVICE} {names.JOB}"
    if docker(container, "stat", "-c", "%a %U %G", names.JOBS_STATE, check=False) != folder:
        docker(container, "mkdir", "-p", names.JOBS_STATE)
        docker(container, "chown", f"{names.SERVICE}:{names.JOB}", names.JOBS_STATE)
        docker(container, "chmod", f"{starter.JOBS_MODE:o}", names.JOBS_STATE)
        changed.append(True)
    drop_in = f"[Service]\nExecStart=\nExecStart={PYTHON} -I {OPT}/work.py --unit %n\n"
    docker(container, "mkdir", "-p", f"/etc/systemd/system/{names.JOB_UNIT}.d")
    written = [put(container, f"/etc/systemd/system/{name}", text) for name, text in units.units(PYTHON).items()]
    written.append(put(container, f"/etc/systemd/system/{names.JOB_UNIT}.d/scenario.conf", drop_in))
    if any(written):
        docker(container, "systemctl", "daemon-reload")
    if any(written) or docker(container, "systemctl", "is-active", names.JOB_SOCKET_UNIT, check=False) != "active":
        docker(container, "systemctl", "restart", names.JOB_SOCKET_UNIT)
        written.append(True)
    return {"changed": any(changed + written)}


def _json(container: str, path: str) -> dict[str, object]:
    try:
        found = json.loads(docker(container, "cat", path, check=False) or "{}")
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def _events(container: str, folder: str) -> list[dict[str, object]]:
    said = docker(container, "cat", f"{folder}/{jobs.EVENTS}", check=False)
    try:
        return [json.loads(line) for line in said.splitlines() if line]
    except ValueError:
        return [{"kind": "a line that is not one"}]


def _listed(container: str, folder: str) -> set[str]:
    return set(docker(container, "ls", "-A", folder, check=False).split())


def _own_inputs(container: str) -> None:
    """A folder of the service's, as the jobs' hook makes one, whose inputs.json is the jobs' account's."""
    folder = f"{names.JOBS_STATE}/{service.OWN}"
    docker(container, "mkdir", folder)
    docker(container, "chown", f"{names.SERVICE}:{names.JOB}", folder)
    docker(container, "chmod", f"{jobs.FOLDER_MODE | stat.S_ISVTX:o}", folder)
    inputs = json.dumps({"method": "hold", "arguments": {}}).encode()
    docker(container, "sh", "-c", f"cat > {folder}/{jobs.INPUTS}", given=inputs)
    docker(container, "chown", f"{names.JOB}:{names.JOB}", f"{folder}/{jobs.INPUTS}")
    docker(container, "chmod", f"{jobs.INPUTS_MODE:o}", f"{folder}/{jobs.INPUTS}")


def verify(container: str) -> dict[str, object]:
    failed: list[str] = []
    _own_inputs(container)
    said = json.loads(docker(container, PYTHON, "-I", f"{OPT}/service.py", user=names.SERVICE).splitlines()[-1])
    steps = {"holder": "started", "trier": "started", "trier gone": True, "holder alive": True, "cancel": True}
    steps |= {"holder gone": True, "killed gone": True, "killed runtime gone": True, "own inputs": "refused"}
    steps |= {"deploy gone": True}
    for step, wanted in (steps | {"holder runtime": f"700 {names.JOB} tmpfs"}).items():
        if said.get(step) != wanted:
            failed.append(f"the service's {step}: {said.get(step)!r} {said.get('error', '')}".strip())
    state = names.JOBS_STATE
    holder, trier, killed = (f"{state}/{each}" for each in (service.HOLDER, service.TRIER, service.KILLED))
    mode = docker(container, "stat", "-c", "%a %U %G", state)
    if mode != f"{starter.JOBS_MODE:o} {names.SERVICE} {names.JOB}":
        failed.append(f"the jobs' folder: {mode}")
    if _listed(container, state) != {service.HOLDER, service.TRIER, service.OWN, service.KILLED, service.DEPLOYER}:
        failed.append(f"the jobs' folder holds {sorted(_listed(container, state))}")
    for name, folder in (("holder", holder), ("killed job", killed)):
        if _listed(container, folder) != FOLDER:
            failed.append(f"the {name}'s folder holds {sorted(_listed(container, folder))}")
    ended = _json(container, f"{killed}/{runs.RECORD}")
    if ended.get("outcome") != "failed" or not isinstance(ended.get("systemd"), dict):
        failed.append(f"the killed job's record: {ended}")
    if _listed(container, f"{state}/{service.OWN}") != {jobs.INPUTS}:
        failed.append(f"the own inputs' folder holds {_listed(container, f'{state}/{service.OWN}')}")
    record = _json(container, f"{holder}/{runs.RECORD}")
    stop = record.get("stop")
    if record.get("outcome") != "cancelled" or not isinstance(stop, dict) or stop.get("by") != "the scenario":
        failed.append(f"the holder's record: {record}")
    events = _events(container, holder)
    if [event.get("seq") for event in events] != list(range(1, len(events) + 1)):
        failed.append(f"the holder's events are not numbered in turn: {events}")
    held = [event.get("data") for event in events if event.get("kind") == "held"]
    if len(held) != 1 or not isinstance(held[0], dict) or held[0].get("shm_own") != work.DONE:
        failed.append(f"the holder's events: {events}")
    own = str(said.get("holder runtime path"))
    told = held[0] if len(held) == 1 and isinstance(held[0], dict) else {}
    if (told.get("tmpdir"), told.get("home"), str(told.get("made")).rpartition("/")[0]) != (own, own, own):
        failed.append(f"the holder's temporary directory, home and run's directory are not {own}: {told}")
    if told.get("core") != [CORE_NONE, CORE_NONE, 0, 0]:
        failed.append(f"the holder's core would keep its memory or its child's: {told.get('core')}")
    tried = _json(container, f"{trier}/{runs.RECORD}")
    if tried.get("outcome") != "succeeded":
        failed.append(f"the trier's record: {tried}")
    for name, found in (("holder", record), ("trier", tried)):
        unit = found.get("systemd")
        if not isinstance(unit, dict) or not isinstance(unit.get("result"), str):
            failed.append(f"the {name}'s record has no result of its unit's: {found}")
    deployed = _json(container, f"{state}/{service.DEPLOYER}/{runs.RECORD}")
    told = [str(event.get("text")) for event in _events(container, f"{state}/{service.DEPLOYER}")]
    if deployed.get("outcome") != "failed" or not any(opening.UNHANDED in line for line in told):
        failed.append(f"the deploy's record: {deployed}, and what it said: {told}")
    probes = [event.get("data") for event in _events(container, trier) if event.get("kind") == "probe"]
    probe = probes[0] if len(probes) == 1 and isinstance(probes[0], dict) else {}
    if probe.get("own_write") != work.DONE:
        failed.append(f"the trier's own write through its descriptor: {probe.get('own_write')!r}")
    failed += [
        f"the trier's {name}: {probe.get(name)!r}"
        for name in TRIED
        if probe.get(name) not in REFUSED and probe.get(name) != UNSEEN.get(name)
    ]
    left = docker(container, "sh", "-c", GONE.format(run=names.JOBS_RUN))
    if len(left.splitlines()) > 1:
        failed.append(f"left in the jobs' runtime directories: {left}")
    journal = docker(container, "sh", "-c", "journalctl --no-pager -o cat -u 'aw-job@*' | tail -20", check=False)
    return {"failed": failed, "said": said, "probe": probe, "journal": journal.splitlines() if failed else []}


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] not in ("setup", "verify"):
        print("usage: driver.py setup|verify <container>", file=sys.stderr)
        return 2
    if argv[0] == "setup":
        print(json.dumps(setup(argv[1])))
        return 0
    found = verify(argv[1])
    print(json.dumps(found))
    return 1 if found["failed"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
