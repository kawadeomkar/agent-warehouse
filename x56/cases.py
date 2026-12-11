"""X56's cases on a hosted macOS runner: where a run's directory is made, whether it outlives a logout under a detached
run, whether every ending removes it, and how long a control socket's path is under macOS's temporary directory.

    python -I cases.py run --work <dir> --run-key <k> --person-key <k> --known <file> --user <account> ...
    python -I cases.py look <jobs folder> <job id>        (what one job's files say now, as JSON; run as its account)

Every run is agent-warehouse's own engine at main 155cedc9 (X56_AW_LIB names its lib/): start.py is the engine's
starter (runs.detached.detach), standin.py makes its job, its run directory and its end with runs.job, runs.rundir and
detached.under_way, sweep.py is runs.prune, and every socket is judged by route.socket_fits beside a real master opened
at it. The stand-in VM is this computer's own sshd: macOS's (Remote Login, PAM on, `--sys-port`), and an sshd this
account runs on a port of its own with PAM off (`--own-port`), as X58 ran one. A person's sign-in is an SSH session to
one of them; its end is that session's logout. `--other` names a throwaway account with no other process, whose one
session is its last. A desktop's logout is not tried: the runner's own process lives in the account's session, and
the facts that show it are printed.

Every finding is one line `X56-RESULT <case> <json>`, with a line `X56 <case>: ...` that says it in words. Nothing is
uploaded; run-macos.sh scrubs the log as it is written.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import select
import shlex
import signal
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIB = os.environ.get("X56_AW_LIB", "")
sys.path.insert(0, LIB)

from claude_vm import checks, route  # noqa: E402
from claude_vm.fleet import paths  # noqa: E402
from claude_vm.runs import job as jobs  # noqa: E402
from claude_vm.runs import rundir  # noqa: E402

MAC = sys.platform == "darwin"
JOB_ID = re.compile(r"[0-9a-f]{16}")
# VM users of these lengths: L13's 32-character case, and the lengths around where macOS's temporary directory stops
# taking one.
VM_USERS = ("x56vm", "x56vm-fifteen-c", "x56vm-sixteen-ch", "x56vm-a-name-of-thirty-two-chars")


def say(case: str, /, **data: object) -> None:
    print("X56-RESULT " + case + " " + json.dumps(data, sort_keys=True, default=str), flush=True)


def words(case: str, text: str) -> None:
    print(f"X56 {case}: {text}", flush=True)


def run(argv: list[str], timeout: float = 60, **kw: object) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, **kw)  # type: ignore[call-overload]
    except subprocess.TimeoutExpired as error:
        return subprocess.CompletedProcess(argv, 124, str(error.stdout or ""), f"timed out after {timeout} s")


def load(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def alive(pid: object) -> bool:
    if not isinstance(pid, int):
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    found = run(["ps", "-o", "stat=", "-p", str(pid)], timeout=10).stdout.strip()
    return bool(found) and not found.startswith("Z")


def sockets_in(folder: object) -> list[str]:
    found: list[str] = []
    if not isinstance(folder, str) or not os.path.isdir(folder):
        return found
    for top, dirs, files in os.walk(folder):
        for name in dirs + files:
            with_name = os.path.join(top, name)
            try:
                if stat.S_ISSOCK(os.lstat(with_name).st_mode):
                    found.append(with_name)
            except OSError:
                continue
    return found


def look_here(jobs_dir: str, job_id: str) -> dict:
    """What one job's files say now: its run and master alive, its directory and sockets, its state, its last beat, its
    end. Read by the job's own account."""
    folder = Path(jobs_dir) / job_id
    facts = load(folder / "x56.json")
    directory = facts.get("directory")
    job = jobs.find(jobs_dir, job_id)
    beat = load(folder / "beat")
    return {
        "run": alive(facts.get("pid")), "master": alive(facts.get("master_pid")),
        "directory": bool(directory) and os.path.isdir(directory), "sockets": len(sockets_in(directory)),
        "control_there": bool(facts.get("control")) and os.path.isdir(facts["control"]),
        "control_sockets": len(sockets_in(facts.get("control"))),
        "state": jobs.state(job) if job is not None else None,
        "beat_age": round(time.time() - beat["t"], 1) if "t" in beat else None, "beat_master": beat.get("master"),
        "end": load(folder / "end.json") or None,
    }


class Cases:
    def __init__(self, a: argparse.Namespace) -> None:
        self.a = a
        self.vm_port = a.sys_port or a.own_port
        self.home = os.path.expanduser("~")

    # ------------------------------------------------------------------ helpers ----

    def env(self, change: dict[str, str | None]) -> dict[str, str]:
        env = dict(os.environ)
        for name, value in change.items():
            if value is None:
                env.pop(name, None)
            else:
                env[name] = value
        env["X56_AW_LIB"] = LIB
        return env

    def standin_args(self, jobs_dir: str, key: str, extra: tuple[str, ...] = ()) -> list[str]:
        return ["--jobs", jobs_dir, "--key", key, "--vm-user", self.a.user, "--port", str(self.vm_port), *extra]

    def start_here(self, jobs_dir: str, change: dict[str, str | None], extra: tuple[str, ...] = ()) -> tuple[str, dict]:
        """A detached run started from this step's own process, through the engine's starter."""
        done = run([sys.executable, "-I", str(HERE / "start.py"), *self.standin_args(jobs_dir, self.a.run_key, extra)],
                   timeout=90, env=self.env(change))
        job_id = next((l.strip() for l in done.stdout.splitlines() if JOB_ID.fullmatch(l.strip())), "")
        return job_id, {"starter_rc": done.returncode, "starter_said": done.stdout.strip().splitlines()[1:],
                        "starter_err": done.stderr.strip()[-400:]}

    def look(self, jobs_dir: str, job_id: str, account: str | None = None) -> dict:
        if account is None:
            return look_here(jobs_dir, job_id)
        done = run(["sudo", "-n", "-u", account, "env", f"X56_AW_LIB={LIB}", sys.executable, "-I", str(HERE / "cases.py"),
                    "look", jobs_dir, job_id], timeout=30)
        try:
            return json.loads(done.stdout)
        except ValueError:
            return {"look_failed": (done.stderr or done.stdout).strip()[-300:]}

    def facts(self, jobs_dir: str, job_id: str, account: str | None = None) -> dict:
        path = str(Path(jobs_dir) / job_id / "x56.json")
        if account is None:
            return load(Path(path))
        done = run(["sudo", "-n", "cat", path], timeout=10)
        try:
            return json.loads(done.stdout)
        except ValueError:
            return {}

    def finish(self, jobs_dir: str, job_id: str, account: str | None = None) -> None:
        folder = Path(jobs_dir) / job_id
        if account is None:
            (folder / "finish").touch()
        else:
            run(["sudo", "-n", "-u", account, "touch", str(folder / "finish")], timeout=10)
        for _ in range(75):
            there = (folder / "end.json").exists() if account is None else run(
                ["sudo", "-n", "test", "-f", str(folder / "end.json")], timeout=10).returncode == 0
            if there:
                return
            time.sleep(0.2)

    def wait_end(self, jobs_dir: str, job_id: str, within: float = 15) -> None:
        end = time.monotonic() + within
        while time.monotonic() < end and not (Path(jobs_dir) / job_id / "end.json").exists():
            time.sleep(0.2)

    def person(self, port: int, account: str, tt: bool = False) -> list[str]:
        return ["ssh", "-F", "/dev/null", "-i", self.a.person_key, "-p", str(port), "-l", account,
                "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes", "-o", "LogLevel=ERROR",
                "-o", f"UserKnownHostsFile={self.a.known}", "-o", "StrictHostKeyChecking=accept-new",
                "-o", "ControlPath=none", *(["-tt"] if tt else []), "127.0.0.1"]

    def remote_start(self, jobs_dir: str, key: str, then_sleep: bool, tag: str) -> str:
        """The command a person's SSH session runs: say what the session has, then start the run detached, its control
        directory a short folder at the top of the session's own temporary directory (L13's shape there), where a
        socket fits as one inside the run's directory does not."""
        argv = [sys.executable, "-I", str(HERE / "start.py"), *self.standin_args(jobs_dir, key)]
        start = ("env " + shlex.quote(f"X56_AW_LIB={LIB}") + " " + " ".join(shlex.quote(w) for w in argv)
                 + ' --control "$(dirname "${TMPDIR:-/tmp}/x")/' + tag + '"')
        said = ('echo "X56-SESSION TMPDIR=${TMPDIR:-unset} XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-unset}'
                ' getconf=$(getconf DARWIN_USER_TEMP_DIR 2>/dev/null)"')
        return f"cd / && {said} && " + (f"{start}; exec sleep 600" if then_sleep else f"exec {start}")

    def account_view(self, account: str) -> dict:
        """The account's processes, its sshd sessions, and whether launchd still has its user and gui domains."""
        rows = run(["ps", "-A", "-ww", "-o", "user=,pid=,ppid=,stat=,command="], timeout=10).stdout.splitlines()
        mine = [" ".join(r.split()[1:])[:110] for r in rows if r.split() and r.split()[0] == account]
        sshd = [" ".join(r.split()[1:])[:110] for r in rows if "sshd" in r and account in r and "ps -A" not in r]
        view: dict[str, object] = {"processes": len(mine), "listed": mine[:14], "sshd_sessions": sshd}
        if MAC:
            uid = run(["id", "-u", account], timeout=10).stdout.strip()
            for domain in ("user", "gui"):
                view[f"launchd_{domain}_domain"] = run(["sudo", "-n", "launchctl", "print", f"{domain}/{uid}"],
                                                       timeout=20).returncode == 0
        return view

    # ------------------------------------------------------------------ the cases ----

    def case_facts(self) -> None:
        real = self.a.real_tmp
        found = {
            "TMPDIR": os.environ.get("TMPDIR"), "TMPDIR_bytes": len(os.fsencode(os.environ.get("TMPDIR", ""))),
            "real_tmp": real, "real_tmp_bytes": len(os.fsencode(real)),
            "real_tmp_normal_bytes": len(os.fsencode(os.path.abspath(real))),
            "real_tmp_realpath": os.path.realpath(real), "real_tmp_realpath_bytes": len(os.fsencode(os.path.realpath(real))),
            "XDG_RUNTIME_DIR": os.environ.get("XDG_RUNTIME_DIR"), "gettempdir": tempfile.gettempdir(),
            "rundir_parent": rundir.parent(), "control_dir": str(paths.control_dir()),
            "SOCKET_MOST": route.SOCKET_MOST, "PERSIST": route.PERSIST,
            "control_name": checks.vm_control_name("", "127.0.0.1"),
        }
        with_mode = os.stat(real)
        found["real_tmp_mode"] = oct(with_mode.st_mode & 0o7777)
        found["real_tmp_owner_is_me"] = with_mode.st_uid == os.getuid()
        if MAC:
            found["managername"] = run(["launchctl", "managername"], timeout=10).stdout.strip()
            found["console_user"] = run(["stat", "-f", "%Su", "/dev/console"], timeout=10).stdout.strip()
            found["gui_domain_of_mine"] = run(["launchctl", "print", f"gui/{os.getuid()}"], timeout=20).returncode == 0
            found["who"] = run(["who"], timeout=10).stdout.strip().splitlines()[:6]
            chain, pid = [], os.getpid()
            for _ in range(12):
                row = run(["ps", "-o", "ppid=,user=,command=", "-p", str(pid)], timeout=10).stdout.split(None, 2)
                if len(row) < 3:
                    break
                chain.append(f"{pid} {row[1]} {row[2].strip()[:90]}")
                pid = int(row[0])
                if pid <= 1:
                    chain.append("1 launchd")
                    break
            found["ancestry"] = chain
            periodic = Path("/etc/defaults/periodic.conf")
            found["periodic_clean_tmps"] = [l.strip() for l in (periodic.read_text().splitlines() if periodic.exists() else [])
                                            if "clean_tmps" in l and not l.lstrip().startswith("#")]
            found["dirhelper"] = os.path.exists("/usr/libexec/dirhelper")
        say("facts", **found)
        words("facts", f"TMPDIR in the step {found['TMPDIR_bytes']} bytes; the account's temporary directory "
                       f"{found['real_tmp_normal_bytes']} bytes ({found['real_tmp_realpath_bytes']} resolved); "
                       f"rundir.parent() {found['rundir_parent']}; XDG_RUNTIME_DIR {found['XDG_RUNTIME_DIR']}")

    def case_sockets(self) -> None:
        real = os.path.abspath(self.a.real_tmp)
        base = [sys.executable, "-I", str(HERE / "socklen.py")]
        keys = ["--key", self.a.run_key, "--user", self.a.user, "--port", str(self.vm_port)]
        env = self.env({"TMPDIR": real})
        done = run([*base, "bound", "--base", real, *keys], timeout=600, env=env)
        tries = [json.loads(l) for l in done.stdout.splitlines() if l.startswith("{")]
        for each in tries:
            say("sockets-bound", **each)
        opens = [t["length"] for t in tries if t.get("open_rc") == 0 and t.get("check_rc") == 0]
        fails = [t["length"] for t in tries if "open_rc" in t and not (t["open_rc"] == 0 and t["check_rc"] == 0)]
        words("sockets-bound", f"opened at {opens}; failed at {fails}; route.SOCKET_MOST {route.SOCKET_MOST}"
                               + (f"; socklen said {done.stderr.strip()[-200:]}" if done.returncode else ""))
        # The shapes: a control directory of one job's own inside its run directory (made by the engine under the
        # account's real temporary directory), L13's short folder at the top of the temporary directory, L13's
        # literal /tmp/cp, and the base's one shared control directory (paths.control_dir).
        was = os.environ.get("TMPDIR")
        os.environ["TMPDIR"] = real
        tempfile.tempdir = None
        jobs_dir = os.path.join(self.home, "x56-jobs-sockets")
        job = jobs.create(jobs_dir, "x56", "x56 socket shapes", None, [], {"kind": "detach"}, attached=False)
        made = rundir.make(job)
        if was is None:
            os.environ.pop("TMPDIR", None)
        else:
            os.environ["TMPDIR"] = was
        tempfile.tempdir = None
        name = checks.vm_control_name("", "127.0.0.1")
        places = {
            "run-directory": str(made / "cp"),
            "tmpdir-top": os.path.join(real, "cp"),
            "slash-tmp": "/tmp/cp",
            "shared": str(paths.control_dir()),
        }
        rows = []
        for user in (*VM_USERS, self.a.user):
            for place, folder in places.items():
                rows.append((place, user, f"{folder}/{name}-{user}-22"))
        done = run([*base, "paths", *keys, *(p for _, _, p in rows)], timeout=600, env=env)
        tries = [json.loads(l) for l in done.stdout.splitlines() if l.startswith("{")]
        table = []
        for (place, user, path), each in zip(rows, tries):
            each.update(place=place, vm_user=user, vm_user_bytes=len(user))
            say("sockets-shapes", **each)
            table.append(f"{place}/{len(user)}:{each['length']}:{'opens' if each['open_rc'] == 0 and each['check_rc'] == 0 else 'fails'}"
                         f"{'' if each['socket_fits'] else '(!fits)'}")
        rundir.remove(job)
        words("sockets-shapes", "; ".join(table))

    def case_placement(self) -> None:
        real = os.path.abspath(self.a.real_tmp)
        ways: dict[str, dict[str, str | None]] = {
            "inherited": {},
            "real": {"TMPDIR": self.a.real_tmp, "XDG_RUNTIME_DIR": None},
            "unset": {"TMPDIR": None, "TEMP": None, "TMP": None, "XDG_RUNTIME_DIR": None},
            "runtime": {"TMPDIR": self.a.real_tmp, "XDG_RUNTIME_DIR": os.path.dirname(real)},
        }
        for way, change in ways.items():
            jobs_dir = os.path.join(self.home, f"x56-jobs-placement-{way}")
            job_id, started = self.start_here(jobs_dir, change)
            if not job_id:
                say("placement", way=way, started=started)
                words("placement", f"{way}: no run started: {started['starter_err'][-200:]}")
                continue
            facts = self.facts(jobs_dir, job_id)
            during = self.look(jobs_dir, job_id)
            self.finish(jobs_dir, job_id)
            time.sleep(0.5)
            after = self.look(jobs_dir, job_id)
            say("placement", way=way, change=change, started=started, facts=facts, during=during, after=after)
            words("placement", f"{way}: made at {facts.get('directory')} ({facts.get('mode')}, recorded "
                               f"{facts.get('recorded') == facts.get('directory')}), socket {facts.get('socket_bytes')} "
                               f"bytes, master {facts.get('master_open_rc')}/{facts.get('session_over_master')}; "
                               f"after the end: state {after.get('state')}, directory {after.get('directory')}, "
                               f"sockets {after.get('sockets')}, master {after.get('master')}")

    def logout(self, name: str, tag: str, port: int, account: str, home: str, key: str, *, kill_client: bool = False,
               second: bool = False, other: bool = False) -> None:
        jobs_dir = os.path.join(home, f"x56-jobs-{name}")
        who = account if other else None
        cmd = self.remote_start(jobs_dir, key, kill_client, tag)
        record: dict[str, object] = {"port": port, "account": "other" if other else "runner", "kill_client": kill_client}
        if not kill_client:
            done = run([*self.person(port, account), cmd], timeout=120)
            said, record["session_rc"] = done.stdout, done.returncode
            record["session_err"] = done.stderr.strip()[-300:]
        else:
            client = subprocess.Popen([*self.person(port, account, tt=True), cmd], stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            assert client.stdout is not None
            got, end = b"", time.monotonic() + 90
            while time.monotonic() < end and not any(JOB_ID.fullmatch(l.strip()) for l in got.decode(errors="replace").splitlines()):
                if select.select([client.stdout], [], [], 1)[0]:
                    chunk = os.read(client.stdout.fileno(), 4096)
                    if not chunk:
                        break
                    got += chunk
            time.sleep(1)
            client.kill()
            client.wait()
            said, record["session_rc"] = got.decode(errors="replace"), client.returncode
        record["session_said"] = [l.strip() for l in said.splitlines() if l.strip()][:8]
        job_id = next((l.strip() for l in said.splitlines() if JOB_ID.fullmatch(l.strip())), "")
        if not job_id:
            say("logout", case=name, **record)
            words("logout", f"{name}: no run started; the session said {record['session_said']} "
                            f"{record.get('session_err', '')}")
            return
        record["facts"] = self.facts(jobs_dir, job_id, who)
        looks = []
        for mark in (0, 15, 30):
            if mark:
                time.sleep(15)
            looks.append({"at": mark, **self.look(jobs_dir, job_id, who), **self.account_view(account)})
        if second:
            again = run([*self.person(port, account), 'echo "X56-SESSION second TMPDIR=${TMPDIR:-unset}"'], timeout=60)
            record["second_said"] = again.stdout.strip()
            time.sleep(12)
            looks.append({"at": "12 s after a second sign-in's logout", **self.look(jobs_dir, job_id, who),
                          **self.account_view(account)})
        self.finish(jobs_dir, job_id, who)
        time.sleep(0.5)
        looks.append({"at": "after the end", **self.look(jobs_dir, job_id, who), **self.account_view(account)})
        record["looks"] = looks
        say("logout", case=name, **record)
        summary = "; ".join(
            f"@{l['at']}: run {l.get('run')} dir {l.get('directory')} control {l.get('control_there')} "
            f"sock {l.get('control_sockets')} master {l.get('master')} "
            f"beat {l.get('beat_age')} state {l.get('state')} procs {l.get('processes')}"
            + (f" user-domain {l.get('launchd_user_domain')}" if other else "")
            for l in looks)
        facts = record["facts"] if isinstance(record["facts"], dict) else {}
        words("logout", f"{name}: session TMPDIR {[l for l in record['session_said'] if 'X56-SESSION' in str(l)][:1]}; "
                        f"made at {facts.get('directory')}; {summary}")

    def case_logout(self) -> None:
        if self.a.sys_port:
            self.logout("logout-sys", "c-b1", self.a.sys_port, self.a.user, self.home, self.a.run_key, second=True)
            self.logout("logout-sys-killed", "c-b2", self.a.sys_port, self.a.user, self.home, self.a.run_key,
                        kill_client=True)
        else:
            words("logout", "logout-sys, logout-sys-killed: not run: no sshd of the system's here")
        if self.a.own_port:
            self.logout("logout-own", "c-b3", self.a.own_port, self.a.user, self.home, self.a.run_key)
        if self.a.other and self.a.sys_port:
            home = f"/Users/{self.a.other}" if MAC else f"/home/{self.a.other}"
            self.logout("logout-other", "c-b4", self.a.sys_port, self.a.other, home, self.a.other_run_key, other=True)
        else:
            words("logout", "logout-other: not run: no throwaway account of its own here")
        words("logout", "the desktop's logout: not tried; the facts case's managername, console user, gui domain and "
                        "ancestry say which session the runner's own process is in")

    def case_endings(self) -> None:
        # The run's directory under the account's temporary directory, as the engine makes it; its control directory a
        # short folder at the top of that temporary directory (L13's shape there), since inside the run's directory no
        # socket fits under macOS's (the placement case shows it), so that each ending has a master to leave or end.
        change: dict[str, str | None] = {"TMPDIR": self.a.real_tmp, "XDG_RUNTIME_DIR": None}
        top = os.path.abspath(self.a.real_tmp)
        for sig in (signal.SIGTERM, signal.SIGHUP):
            jobs_dir = os.path.join(self.home, f"x56-jobs-{sig.name.lower()}")
            job_id, started = self.start_here(jobs_dir, change, ("--control", f"{top}/c-{sig.name[3:].lower()}"))
            if not job_id:
                words("endings", f"{sig.name}: no run started: {started['starter_err'][-200:]}")
                continue
            facts = self.facts(jobs_dir, job_id)
            time.sleep(2)
            os.kill(facts["pid"], sig)
            self.wait_end(jobs_dir, job_id)
            time.sleep(0.5)
            after = self.look(jobs_dir, job_id)
            say("endings", case=sig.name, facts=facts, after=after)
            words("endings", f"{sig.name}: socket {facts.get('socket_bytes')} bytes, master {facts.get('master_open_rc')}; "
                             f"state {after.get('state')}, end {(after.get('end') or {}).get('outcome')} "
                             f"exit {(after.get('end') or {}).get('exit')}, directory {after.get('directory')}, "
                             f"control {after.get('control_there')}, master {after.get('master')}")
        # SIGKILL, then the sweep: today, then once the master has gone, then 15 days on.
        jobs_dir = os.path.join(self.home, "x56-jobs-sigkill")
        job_id, started = self.start_here(jobs_dir, change, ("--control", f"{top}/c-kill"))
        if not job_id:
            words("endings", f"SIGKILL: no run started: {started['starter_err'][-200:]}")
            return
        facts = self.facts(jobs_dir, job_id)
        time.sleep(2)
        os.kill(facts["pid"], signal.SIGKILL)
        killed = time.monotonic()
        time.sleep(1)
        looks = [{"at": "1 s after the kill", **self.look(jobs_dir, job_id)}]
        master_parent = run(["ps", "-o", "ppid=", "-p", str(facts.get("master_pid"))], timeout=10).stdout.strip()
        sweep = [sys.executable, "-I", str(HERE / "sweep.py"), "--jobs", jobs_dir, "--retention", "14"]
        today = run(sweep, timeout=60, env=self.env({})).stdout.strip()
        looks.append({"at": "after the sweep today", **self.look(jobs_dir, job_id)})
        gone_after = None
        while time.monotonic() - killed < 180:
            if not alive(facts.get("master_pid")):
                gone_after = round(time.monotonic() - killed, 1)
                break
            time.sleep(1)
        time.sleep(1)
        looks.append({"at": f"the master gone after {gone_after} s", **self.look(jobs_dir, job_id)})
        later = run([*sweep, "--ahead", "15"], timeout=60, env=self.env({})).stdout.strip()
        left = {"job_folder": os.path.isdir(os.path.join(jobs_dir, job_id)),
                "directory": os.path.isdir(str(facts.get("directory"))),
                "control": os.path.isdir(str(facts.get("control"))), "sockets_in_control": len(sockets_in(facts.get("control")))}
        say("endings", case="SIGKILL", facts=facts, looks=looks, master_parent=master_parent,
            sweep_today=load_line(today), sweep_15_days_on=load_line(later), left_after=left)
        words("endings", "SIGKILL: " + "; ".join(
            f"{l['at']}: state {l.get('state')} dir {l.get('directory')} control {l.get('control_there')} "
            f"master {l.get('master')}" for l in looks) + f"; socket {facts.get('socket_bytes')} bytes, master "
            f"{facts.get('master_open_rc')}, its parent {master_parent}; sweep today took "
            f"{load_line(today).get('directories')}, 15 days on {load_line(later).get('directories')}; left {left}")


def load_line(text: str) -> dict:
    try:
        return json.loads(text)
    except ValueError:
        return {"unread": text[-300:]}


def main() -> int:
    if len(sys.argv) == 4 and sys.argv[1] == "look":
        print(json.dumps(look_here(sys.argv[2], sys.argv[3]), sort_keys=True, default=str))
        return 0
    given = argparse.ArgumentParser()
    given.add_argument("what", choices=("run",))
    given.add_argument("--run-key", required=True)
    given.add_argument("--person-key", required=True)
    given.add_argument("--known", required=True)
    given.add_argument("--user", required=True)
    given.add_argument("--real-tmp", required=True)
    given.add_argument("--sys-port", type=int, default=0)
    given.add_argument("--own-port", type=int, default=0)
    given.add_argument("--other", default="")
    given.add_argument("--other-run-key", default="")
    given.add_argument("--only", default="facts,sockets,placement,logout,endings")
    a = given.parse_args()
    cases = Cases(a)
    for name in a.only.split(","):
        began = time.monotonic()
        print(f"::group::X56 case {name}", flush=True)
        try:
            getattr(cases, f"case_{name}")()
        except Exception as error:  # a case that breaks is a finding, and the next case still runs
            say(name, broke=f"{type(error).__name__}: {error}")
            words(name, f"broke: {type(error).__name__}: {error}")
        print("::endgroup::", flush=True)
        words(name, f"took {time.monotonic() - began:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
