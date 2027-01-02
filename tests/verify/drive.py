#!/usr/bin/env python3
"""aw driven as a person drives it, against the repository's fakes, with every step's evidence kept: the helper of the
verify-aw skill (.claude/skills/verify-aw/SKILL.md), whose feature map is tests/verify/features/.

Run on a lane (a VM lane or the Docker lane, as the runner's lanes.sh lists them), from the checkout's top, never on a
person's own computer:

    tools/env-run python -I tests/verify/drive.py doctor
    tools/env-run python -I tests/verify/drive.py journey deploy            # or init, status, destroy, all
    tools/env-run python -I tests/verify/drive.py run --feature status --entry vms --world vm -- 'status --only vms'
    tools/env-run python -I tests/verify/drive.py system                    # just test system, kept (a VM lane alone)
    tools/env-run python -I tests/verify/drive.py pack <stamp>              # the evidence as text, for the Docker lane
    tools/env-run python -I tests/verify/drive.py cleanup [<stamp>]         # what a killed run left, never the evidence

Each journey builds a world of its own in /tmp/verify-aw/<stamp>/<feature>/: the fake Proxmox on loopback
(tests/molecule/fake_pve_api.py, by harness.fake_fleet, the engine's token held to its table of privileges), a fleet
made by `aw init --no-prompt` as tests/unit/fleet_fixture.py's whole_fleet makes it, and for the later features the
grants, the built template and this computer's key that tests/unit/test_aw_create.py's _making adds. Every aw it runs
is tools/aw under `python -I`, with aw_kit.environment's variables: HOME, AGENT_WAREHOUSE_HOME and the XDG folders in
the world, the failing stand-ins for ssh, ansible-playbook, the keychain, gh, tailscale, claude, the browser openers and
the clipboards first on PATH, and a stand-in ssh of tests/unit/aw_machine.py's ahead of them for the guest. Where
`sudo -n` works, the whole journey runs in a network namespace of its own whose one interface is loopback
(--isolate netns; auto by default), and the evidence says which.

The evidence goes in ~/verify-evidence/<stamp>/ (--evidence), outside the checkout, so that a lane's --drop leaves it:
one folder a step, <feature>/<NN>-<entry>/, holding command.txt, stdout.txt, stderr.txt, exit.txt, step.json, the
fake's state.json after the step and the lines of its calls.log the step added, the stand-ins' calls, and checks.json
and SUMMARY.md at the top, every output and error with this account's home as ~ and the checkout as <checkout>.
tests/verify/fetch brings it back. Exit status: 0 when every check held, 1 when one did not (a finding), 2 when a world
could not be built or broke, the --evidence folder exists already, or the helper was misused or failed, 3 on a Mac.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import dataclasses
import datetime
import io
import json
import os
import platform
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import traceback
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
for _folder in (REPO / "tests" / "unit", REPO / "lib"):
    if str(_folder) not in sys.path:
        sys.path.insert(0, str(_folder))

# This account's home, read before a world gives the process a HOME of its own.
HOME = Path.home()
EVIDENCE = HOME / "verify-evidence"
# The environment this helper was started with, which each world's own is built from (aw_kit.environment).
ORIGINAL = dict(os.environ)
# Short, and under no account's home: the product's own lines name its home, and ssh binds a socket's path under it.
SCRATCH = Path(tempfile.gettempdir()) / "verify-aw"
# The host name a namespaced run has: the product writes this computer's into a VM's record (a run's line).
LANE_NAME = "verify-lane"
# Set in the environment of the run started again inside the network namespace (isolated).
MARK = "AW_VERIFY_NETNS"
FEATURES = ("init", "deploy", "status", "destroy")
WORLDS = ("init", "fleet", "vm")
BEGIN, END = "-----BEGIN verify-aw evidence-----", "-----END verify-aw evidence-----"
# A run's stamp, as stamp() makes it: the one name of its evidence's and its scratch's folders.
STAMP = re.compile(r"\d{8}T\d{6}Z")


def shown(path: Path) -> str:
    """A path as a line of the evidence says it: under the home folder as ~, which names no account."""
    home = str(HOME)
    text = str(path)
    return "~" + text[len(home) :] if text == home or text.startswith(home + "/") else text


def redacted(text: str) -> str:
    """Text as the evidence keeps it: the checkout's path as <checkout>, then this account's home as ~, so that no
    line names the lane's account (aw's own lines, a traceback's paths)."""
    for path, put in ((REPO, "<checkout>"), (HOME.resolve(), "~"), (HOME, "~")):
        if str(path) != "/":
            text = text.replace(str(path), put)
    return text


def stamp() -> str:
    return datetime.datetime.now(datetime.UTC).strftime("%Y%m%dT%H%M%SZ")


def inside(base: Path, name: str) -> Path:
    """base/name, where name is a run's stamp and the folder is one below base, never base itself or past it: the
    one way to a folder that cleanup removes or pack sends."""
    if not STAMP.fullmatch(name):
        raise SystemExit(f"drive.py: {name!r} is no run's stamp (as {stamp()})")
    folder = base / name
    if folder.resolve().parent != base.resolve():
        raise SystemExit(f"drive.py: {folder} is not a folder of {base}")
    return folder


# ---------------------------------------------------------------- the evidence ----


@dataclasses.dataclass
class Check:
    """One check of a step: held True, False (a finding), or None, pending: the journey's control is not on the
    product yet (a card of the redesign's), which is neither a pass nor a finding."""

    feature: str
    entry: str
    what: str
    held: bool | None
    observed: str

    @property
    def mark(self) -> str:
        return {True: "ok", False: "!!", None: ".."}[self.held]


class Evidence:
    """One run's folder of evidence: a folder a step, the checks, and the summary written as the run goes."""

    def __init__(self, root: Path, isolation: str) -> None:
        self.root = root
        self.isolation = isolation
        self.checks: list[Check] = []
        self.steps: list[dict[str, Any]] = []
        self.numbers: dict[str, int] = {}
        self.broken: list[str] = []
        root.mkdir(parents=True)
        (root / "network.txt").write_text(isolation + "\n")

    def folder(self, feature: str, entry: str) -> Path:
        self.numbers[feature] = self.numbers.get(feature, 0) + 1
        made = self.root / feature / f"{self.numbers[feature]:02d}-{entry}"
        made.mkdir(parents=True, exist_ok=True)
        return made

    def check(self, feature: str, entry: str, what: str, held: object, observed: object = "") -> bool:
        kept = Check(feature, entry, what, bool(held), redacted(str(observed))[:2000])
        self.checks.append(kept)
        print(f"  [{kept.mark}] {feature}/{entry}: {what}" + ("" if held else f" (observed: {observed})"))
        self.write()
        return bool(held)

    def pending(self, feature: str, entry: str, what: str, card: str) -> None:
        """A check of a journey whose control the product does not draw yet: card names the work that adds it."""
        self.checks.append(Check(feature, entry, what, None, f"not on the page yet: {card}"))
        print(f"  [..] {feature}/{entry}: {what} (pending: {card})")
        self.write()

    def counts(self) -> tuple[int, int, int]:
        """How many checks held, did not, and are pending."""
        held, failed, pending = (sum(c.held is want for c in self.checks) for want in (True, False, None))
        return held, failed, pending

    def end(self, where: Path) -> int:
        """The run's last lines, and its exit status: 2 where a world broke, 1 where a check did not hold, else 0."""
        self.write()
        held, failed, pending = self.counts()
        print(f"evidence: {shown(where)}")
        print(f"checks: {held} held, {failed} did not, {pending} pending; broken: {len(self.broken)}")
        return 2 if self.broken else (1 if failed else 0)

    def failed_world(self, feature: str, error: BaseException) -> None:
        said = redacted("".join(traceback.format_exception(error)))
        told = redacted(f"{type(error).__name__}: {error}")
        self.broken.append(f"{feature}: {told}")
        (self.root / feature).mkdir(parents=True, exist_ok=True)
        with (self.root / feature / "world-error.txt").open("a") as kept:
            kept.write(said)
        print(f"  [!!] {feature}: the world or a step broke: {told}")
        self.write()

    def write(self) -> None:
        (self.root / "checks.json").write_text(json.dumps([dataclasses.asdict(c) for c in self.checks], indent=1))
        lines = [
            f"# verify-aw evidence {self.root.name}",
            "",
            f"- files: tree {_tree()} (`git rev-parse <commit>^{{tree}}` matches it where they were committed)",
            f"- network: {self.isolation}",
            "- checks: {} held, {} did not, {} pending".format(*self.counts()),
            "",
            "| step | command | exit | seconds |",
            "|---|---|---|---|",
            *(f"| {s['folder']} | `{s['command']}` | {s['exit']} | {s['seconds']} |" for s in self.steps),
            "",
            "## Checks",
            "",
            *(
                f"- [{c.mark}] {c.feature}/{c.entry}: {c.what}" + ("" if c.held else f" - observed: {c.observed}")
                for c in self.checks
            ),
        ]
        if self.broken:
            lines += ["", "## Broken", "", *(f"- {said}" for said in self.broken)]
        (self.root / "SUMMARY.md").write_text("\n".join(lines) + "\n")


TREE: list[str] = []


def _tree() -> str:
    """The tree of the files this run read, as git would commit them all (the checkout's files, what it ignores
    left out), made in an index of its own so that the checkout's is untouched; worked out once a run."""
    if TREE:
        return TREE[0]
    try:
        with tempfile.TemporaryDirectory() as folder:
            env = {**os.environ, "GIT_INDEX_FILE": str(Path(folder) / "index")}
            for words in (["read-tree", "HEAD"], ["add", "-A"]):
                subprocess.run(["git", "-C", str(REPO), *words], env=env, capture_output=True, check=True, timeout=120)
            made = subprocess.run(
                ["git", "-C", str(REPO), "write-tree"], env=env, capture_output=True, text=True, check=True, timeout=60
            )
            TREE.append(made.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        TREE.append("unknown: no git checkout here")
    return TREE[0]


# ---------------------------------------------------------------- one run of aw ----


@dataclasses.dataclass
class Ran:
    words: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str
    folder: Path

    @property
    def said(self) -> str:
        return " ".join((self.stdout + self.stderr).split())


class World:
    """One journey's world: a scratch folder, a fleet's home in it, the fake Proxmox once started, and the evidence."""

    def __init__(self, feature: str, scratch: Path, evidence: Evidence) -> None:
        import aw_kit
        import harness

        self.feature = feature
        self.tmp = scratch / feature
        self.tmp.mkdir(parents=True)
        self.home = self.tmp / "aw-home"
        self.home.mkdir()
        self.evidence = evidence
        self.directory: Path | None = None
        self.base = ""
        self.made: Any = None
        self.entry = "world"
        self._ends: list[Callable[[], None]] = []
        # This process as engine_guard keeps a test's: only harness.PASSED_ON's variables, the world's home, the
        # stand-ins first on PATH. The fixtures read the fleet's home from it (fleet/paths.py).
        os.environ.clear()
        os.environ.update(ORIGINAL)
        built = aw_kit.environment(self.home)
        os.environ.clear()
        os.environ.update(built)
        # A stand-in reached is the step's check (aw's reached), never the end of the journey that run_aw makes it.
        harness._fail_if_the_desktop_was_reached = lambda root: None
        (self.tmp / "world.json").write_text(json.dumps({"pid": os.getpid(), "pgid": os.getpgid(0)}))

    # The fake's files, by harness._fake_pve's layout.
    def _pve(self, name: str) -> Path | None:
        return None if self.directory is None else self.directory / "pve" / name

    def _calls(self) -> list[str]:
        path = self._pve("calls.log")
        return path.read_text().splitlines(keepends=True) if path is not None and path.exists() else []

    def stand_in_calls(self) -> str:
        import aw_kit
        import harness

        root = aw_kit.stand_ins(self.home)
        machines = sorted((self.tmp / "machines").glob("*/calls.log")) if (self.tmp / "machines").exists() else []
        said = [f"== desktop and guarded tools\n{harness._desktop_calls(root)}"]
        said.append(f"== refused tools (ssh, ansible-playbook, security, secret-tool)\n{harness._refused_calls(root)}")
        said += [f"== stand-in machine {path.parent.name}: ssh calls\n{path.read_text()}" for path in machines]
        return "\n".join(said)

    def reached(self) -> tuple[str, str]:
        """What the desktop's stand-ins (the openers, the clipboards, gh, tailscale, claude) and the refusing ones
        (ssh, ansible-playbook, the keychains) were asked so far: nothing, in a run that keeps to the rules."""
        import aw_kit
        import harness

        root = aw_kit.stand_ins(self.home)
        return harness._desktop_calls(root), harness._refused_calls(root)

    def aw(
        self,
        entry: str,
        *words: str,
        first_on_path: Iterable[Path] = (),
        stdin: str | None = None,
        timeout: float = 300,
    ) -> Ran:
        """tools/aw with words, by aw_kit.run_aw, its output, status and the fake's state kept in a folder of the
        evidence. A stand-in reached is a check of the step's that fails, never an end of the journey."""
        import aw_kit
        import pytest

        folder = self.evidence.folder(self.feature, entry)
        before, reached_before = len(self._calls()), self.reached()
        (folder / "command.txt").write_text(shlex.join(["aw", *words]) + "\n")
        began = time.monotonic()
        try:
            ran = aw_kit.run_aw(
                *words,
                home=self.home,
                stdin=stdin if stdin is not None else subprocess.DEVNULL,
                timeout=timeout,
                first_on_path=tuple(first_on_path),
            )
            code, stdout, stderr = ran.returncode, ran.stdout, ran.stderr
        except pytest.fail.Exception as ended:  # run_aw's end of a run that outlived its timeout
            code, stdout, stderr = -1, "", f"[drive.py] {ended}\n"
        seconds = round(time.monotonic() - began, 1)
        (folder / "stdout.txt").write_text(redacted(stdout))
        (folder / "stderr.txt").write_text(redacted(stderr))
        (folder / "exit.txt").write_text(f"{code}\n")
        (folder / "calls.log").write_text("".join(self._calls()[before:]))
        state = self._pve("state.json")
        if state is not None and state.exists():
            shutil.copyfile(state, folder / "state.json")
        (folder / "stand-ins.txt").write_text(self.stand_in_calls())
        reached = "".join(now[len(was) :] for now, was in zip(self.reached(), reached_before, strict=True))
        step = {
            "folder": str(folder.relative_to(self.evidence.root)),
            "command": shlex.join(["aw", *words]),
            "exit": code,
            "seconds": seconds,
            "first_on_path": [str(Path(path).relative_to(self.tmp)) for path in first_on_path],
            "stand_ins_reached": reached,
        }
        (folder / "step.json").write_text(json.dumps(step, indent=1))
        self.evidence.steps.append(step)
        print(f"  ran {step['command']} -> exit {code} in {seconds} s ({step['folder']})")
        self.evidence.check(self.feature, entry, "no refused tool, opener or clipboard reached", not reached, reached)
        return Ran(tuple(words), code, stdout, stderr, folder)

    def agent(self, entry: str, tool: str, first_on_path: Iterable[Path] = ()) -> str:
        """What an agent is handed by tool: tools/mcp over stdio, called as Claude Code calls it, its program, fleet and
        environment the kit's (aw_kit.agents_server); the result's text, kept in a folder of the evidence. A stand-in
        reached is a check that fails."""
        import asyncio

        import aw_kit
        from mcp import Client, StdioServerParameters
        from mcp_types import Implementation

        words, env = aw_kit.agents_server(self.home, first_on_path)
        before = self.reached()

        async def called() -> str:
            params = StdioServerParameters(command=words[0], args=words[1:], env=env)
            async with Client(params, client_info=Implementation(name="claude-code", version="2.1.319")) as client:
                result = await client.call_tool(tool, {})
            return "".join(part.text for part in result.content if getattr(part, "text", None))

        folder = self.evidence.folder(self.feature, entry)
        (folder / "command.txt").write_text(f"the agents' server's {tool} tool\n")
        said = asyncio.run(asyncio.wait_for(called(), 300))
        (folder / "result.txt").write_text(redacted(said))
        reached = "".join(now[len(was) :] for now, was in zip(self.reached(), before, strict=True))
        self.evidence.check(self.feature, entry, "no refused tool, opener or clipboard reached", not reached, reached)
        return said

    def recorder(self, entry: str) -> Callable[..., subprocess.CompletedProcess[str]]:
        """fleet_fixture.run_aw's stand-in, so that the init whole_fleet runs is recorded as any other step."""

        def run_aw(*words: str, home: Path, first_on_path: Iterable[Path] = (), timeout: float = 300, **_: object):
            assert home == self.home, (home, self.home)
            ran = self.aw(entry, *words, first_on_path=first_on_path, timeout=timeout)
            return subprocess.CompletedProcess(list(words), ran.returncode, ran.stdout, ran.stderr)

        return run_aw

    # ---- the world's makings, each a fixture of the unit suite's run outside pytest ----

    def fake(self) -> None:
        """The fake Proxmox, as harness.fake_fleet(engine=True, enforce=True) starts it with a node certificate of
        tests/unit/pki.py's: alpha and beta running, gamma stopped, the engine's pool, role, user and token."""
        import harness
        from pki import proxmox_pki

        pki = proxmox_pki(self.tmp / "pki", key_usage=True)
        self.pki = pki
        self.directory = self.tmp / "fake"
        self.directory.mkdir()
        running = harness.fake_fleet(self.directory, engine=True, certificate=(pki["cert"], pki["key"]), enforce=True)
        self.base = next(running)
        self._ends.append(lambda: _finish(running))
        harness._pve(self.base, "PUT", "fake/agent-ready-after", polls=0)

    def fleet(self, entry: str = "world-init") -> Any:
        """A whole fleet folder made by aw init --no-prompt against the fake (fleet_fixture.whole_fleet), recorded."""
        import fleet_fixture

        assert self.directory is not None
        fleet_fixture.run_aw = self.recorder(entry)
        return fleet_fixture.whole_fleet(self.home, self.base, self.directory, self.pki)

    def deployable(self) -> Any:
        """test_aw_create's _making: the fake, a fleet made by init, VM.Audit on /vms, the storage's, the bridge's
        and the node's grants, the template this version builds in the pool, this computer's key in its home."""
        import fleet_fixture
        import test_aw_create
        from pki import proxmox_pki

        self.pki = proxmox_pki(self.tmp / "pki", key_usage=True)
        fleet_fixture.run_aw = self.recorder("world-init")
        making = test_aw_create._making(self.home, self.tmp, self.pki, True, None)
        self.made = next(making)
        self.directory, self.base = self.made.directory, self.made.base
        self._ends.append(lambda: _finish(making))
        return self.made

    def provisioned(self, name: str) -> int:
        """A VM called name provisioned on a stand-in machine, as the world's own step: its VMID. A provision that
        fails breaks the world, never passes for one."""
        vmid, _ = self.guest(name)
        guests = (self.ssh_of_the_guests(),)
        ran = self.aw("world-provision", "deploy", name, "--only", "provision", first_on_path=guests)
        if ran.returncode != 0:
            raise RuntimeError(f"the world's provision of {name} exited {ran.returncode}: {ran.folder}")
        return vmid

    def nextid(self) -> int:
        import harness

        return int(harness._pve(self.base, "GET", "cluster/nextid")["data"])

    def guest(self, name: str) -> tuple[int, Any]:
        """A stand-in machine (tests/unit/aw_machine.py) that the next clone makes: its VMID and the machine."""
        vmid = self.nextid()
        return vmid, self.made.stand_in(name, vmid)

    def ssh_of_the_guests(self) -> Path:
        import aw_machine

        folder = self.made.root / aw_machine.SSH_FOLDER
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def no_guest(self) -> Path:
        """A stand-in ssh that answers no address: a VM with no guest behind it."""
        import fleet_fixture

        return fleet_fixture.refusing_ssh(self.home)

    def writes(self, ran: Ran) -> list[str]:
        """The engine's requests in a step's slice of calls.log that change something, as method and path."""
        from claude_vm.pve import pin

        sent = [json.loads(line) for line in (ran.folder / "calls.log").read_text().splitlines() if line.strip()]
        return [f"{e['method']} {e['path']}" for e in sent if e.get("agent") == pin.USER_AGENT and e["method"] != "GET"]

    def end(self) -> None:
        """The fake stopped and its end checks run (no request outside the table of privileges, no write of a VM's
        configuration without its digest), the stand-in ssh's sessions ended: a check that fails is a finding."""
        import aw_kit

        aw_kit.end_sessions(aw_kit.stand_ins(self.home))
        while self._ends:
            ending = self._ends.pop()
            try:
                ending()
                self.evidence.check(self.feature, "world-end", "the fake's end checks held", True)
            except AssertionError as error:
                self.evidence.check(self.feature, "world-end", "the fake's end checks held", False, error)
            except Exception as error:  # the world broke ending: the next end still runs
                self.evidence.failed_world(self.feature, error)


def _finish(generator: Iterator[Any]) -> None:
    with contextlib.suppress(StopIteration):
        next(generator)


# ---------------------------------------------------------------- the journeys ----


def journey_init(world: World) -> None:
    from claude_vm.engine.init_checks import PREFIX
    from claude_vm.fleet import paths, record

    ev, f = world.evidence, "init"
    world.fake()
    made = world.fleet("no-prompt")
    where = paths.home(REPO)
    ev.check(f, "no-prompt", "the fleet's home is the world's, never a person's", where.root == world.home, where.root)
    kept = record.read(where)
    same = kept is not None and kept.fleet == made.fleet
    ev.check(f, "no-prompt", "fleet.json names the fleet ID of the pool's mark", same, kept)
    files = sorted(str(p.relative_to(world.home)) for p in world.home.rglob("*") if p.is_file())
    (ev.root / f / "fleet-files.txt").write_text("\n".join(files) + "\n")
    ev.check(f, "no-prompt", "the host's host.yml is written", any(p.endswith("pve/host.yml") for p in files), files)
    ev.check(f, "no-prompt", "the vault is written, sealed (vault.age)", any(p.endswith("vault.age") for p in files))
    checked = world.aw("check", "init", "--check", first_on_path=(world.no_guest(),))
    said = any(prefix in checked.stdout for prefix in PREFIX.values())
    ev.check(f, "check", "init --check says its checks' lines (ok, !!, --)", said, checked.stdout[-500:])
    ev.check(f, "check", "init --check writes nothing to the host", world.writes(checked) == [], world.writes(checked))
    secret = world.home.parent / "token-secret"
    again = world.aw(
        "again",
        "init",
        "--no-prompt",
        "--host",
        "pve",
        "--token-secret-file",
        str(secret),
        "--certificate",
        made.fingerprint,
        "--storage",
        "local-lvm",
        "--bridge",
        "vmbr0",
        first_on_path=(world.no_guest(),),
    )
    exited = again.returncode
    ev.check(f, "again", "a second init exits as the first (0, or 1 with !! lines)", exited in (0, 1), exited)
    ev.check(f, "again", "a second init keeps the fleet's ID", (record.read(where) or kept).fleet == made.fleet)
    ev.check(f, "again", "a second init writes nothing to the host", world.writes(again) == [], world.writes(again))


def journey_deploy(world: World) -> None:
    ev, f = world.evidence, "deploy"
    made = world.deployable()
    vmid, machine = world.guest("delta")
    ran = world.aw("provision", "deploy", "delta", "--only", "provision", first_on_path=(world.ssh_of_the_guests(),))
    ev.check(f, "provision", "exit 0", ran.returncode == 0, ran.returncode)
    config = made.config(vmid)
    ev.check(f, "provision", f"VM {vmid} named delta is in the fake", config.get("name") == "delta", config.get("name"))
    ev.check(f, "provision", "it is a member of the engine's pool", vmid in made.members(), sorted(made.members()))
    kept = made.record(vmid)
    (ran.folder / "record.json").write_text(json.dumps(dataclasses.asdict(kept), default=str, indent=1))
    uuid = kept.uuid
    ev.check(f, "provision", "its notes hold the engine's record, the machine's UUID", uuid == machine.uuid, uuid)
    ev.check(f, "provision", "it runs", made.status(vmid) == "running", made.status(vmid))
    sent = world.writes(ran)
    (ran.folder / "writes.txt").write_text("\n".join(sent) + "\n")
    ev.check(f, "provision", "a clone was sent", any(w.endswith("/qemu/9000/clone") for w in sent), sent)
    filed = [line for line in made.filed() if line.startswith(f"agent-warehouse-{machine.uuid} ")]
    ev.check(f, "provision", "its host key is filed under its identity, by no address", filed != [], made.filed())
    again = world.aw("again", "deploy", "delta", "--only", "provision", first_on_path=(world.ssh_of_the_guests(),))
    ev.check(f, "again", "exit 0", again.returncode == 0, again.returncode)
    ev.check(f, "again", "a second provision sends nothing but GETs", world.writes(again) == [], world.writes(again))
    checked = world.aw("check", "deploy", "delta", "--check", first_on_path=(world.no_guest(),))
    ev.check(f, "check", "--check sends nothing but GETs", world.writes(checked) == [], world.writes(checked))
    whole = world.aw("whole-no-guest", "deploy", "delta", first_on_path=(world.no_guest(),), timeout=420)
    ev.check(f, "whole-no-guest", "with no guest the run exits 2 (failed)", whole.returncode == 2, whole.returncode)
    ev.check(f, "whole-no-guest", "the VM is still in the fake", made.config(vmid).get("name") == "delta")
    other = world.nextid()
    no_guest = (world.no_guest(),)
    bare = world.aw("provision-no-guest", "deploy", "echo", "--only", "provision", first_on_path=no_guest, timeout=420)
    ev.check(f, "provision-no-guest", "with no guest provision fails (exit 2)", bare.returncode == 2, bare.returncode)
    ev.check(f, "provision-no-guest", f"VM {other} named echo was made all the same", made.config(other).get("name"))
    vmid2, _ = world.guest("foxtrot")
    sized = world.aw(
        "sized",
        "deploy",
        "foxtrot",
        "--only",
        "provision",
        "--cores",
        "2",
        "--memory",
        "4G",
        "--disk",
        "40G",
        first_on_path=(world.ssh_of_the_guests(),),
    )
    ev.check(f, "sized", "exit 0", sized.returncode == 0, sized.returncode)
    config = made.config(vmid2)
    shape = (str(config.get("cores")), str(config.get("memory")))
    ev.check(f, "sized", "the VM has 2 cores and 4096 MiB", shape == ("2", "4096"), shape)
    ev.check(f, "sized", "its record keeps the size", "40G" in json.dumps(dataclasses.asdict(made.record(vmid2))))


def journey_status(world: World) -> None:
    import fleet_fixture

    from claude_vm.schema.words import STATUS_EXITS

    ev, f = world.evidence, "status"
    world.deployable()
    world.provisioned("delta")
    (machine,) = world.made.machines
    guests = (world.ssh_of_the_guests(),)
    text = world.aw("text", "status", first_on_path=guests)
    ev.check(f, "text", "exit is one of 0, 1, 2 (a report)", text.returncode in (0, 1, 2), text.returncode)
    ev.check(f, "text", "the report names delta", "delta" in text.stdout, "")
    as_json = world.aw("json", "status", "--json", first_on_path=guests)
    try:
        report = json.loads(as_json.stdout)
        parsed = True
    except json.JSONDecodeError as error:
        report, parsed = None, False
        ev.check(f, "json", "standard output is JSON alone", False, error)
    if parsed:
        ev.check(f, "json", "standard output is JSON alone", True)
        ev.check(f, "json", "the JSON names delta", "delta" in json.dumps(report), "")
    ev.check(f, "json", "the same exit as the text", as_json.returncode == text.returncode, as_json.returncode)
    calls = machine.directory / "calls.log"
    before = calls.read_text() if calls.exists() else ""
    only = world.aw("only-vms", "status", "--only", "vms", first_on_path=guests)
    after = calls.read_text() if calls.exists() else ""
    ev.check(f, "only-vms", "exit is a report's", only.returncode in (0, 1, 2), only.returncode)
    gained = after[len(before) :]
    ev.check(f, "only-vms", "--only vms connects to no VM (no ssh call on the guest)", after == before, gained)
    unread = world.aw("unread-no-guest", "status", first_on_path=(world.no_guest(),))
    ev.check(
        f,
        "unread-no-guest",
        f"a VM that cannot be read exits {STATUS_EXITS['unread']}",
        unread.returncode == STATUS_EXITS["unread"],
        unread.returncode,
    )
    account, name = "owner@example.com", "delta.tail1234.ts.net"
    node = machine.home / ".tailscale-fake"
    (node / "joined").touch()
    (node / "tailnet").write_text(account)
    (node / "prefs-hostname").write_text("delta")
    world.aw("world-vpn", "settings", "vpn", "--value", "tailscale")
    person = world.aw("joined", "status", "--json", first_on_path=guests)
    ev.check(f, "joined", "a person reads the tailnet's account", account in person.stdout, "")
    ev.check(f, "joined", "the VM's tailnet name is said", name in person.stdout, "")
    handed = world.agent("agent-joined", "status", guests)
    ev.check(f, "agent-joined", "an agent is handed the VM's tailnet name", name in handed, handed[:300])
    ev.check(f, "agent-joined", "and <account> in the account's place", "in the tailnet <account> as" in handed, "")
    ev.check(f, "agent-joined", "and the account nowhere", account not in handed, "")
    fleet_fixture.recorded(world.base, [9012], made_by_agent=True)
    idle = world.aw("agents-stopped", "status", first_on_path=guests)
    line = "aw destroy gamma"
    ev.check(f, "agents-stopped", "an agent's stopped VM is listed with the line that deletes it", line in idle.stdout)


def journey_destroy(world: World) -> None:
    import fleet_fixture
    import harness

    ev, f = world.evidence, "destroy"
    made = world.deployable()
    guests = (world.ssh_of_the_guests(),)
    delta, echo = world.provisioned("delta"), world.provisioned("echo")
    twin = 9020
    harness._pve_vm(world.base, twin, "delta", tags="agent-warehouse")
    fleet_fixture.recorded(world.base, [twin])
    twins = world.aw("twins", "destroy", "delta", "--confirm=delta", first_on_path=guests)
    ev.check(f, "twins", "a name two members carry is refused (exit 1)", twins.returncode == 1, twins.returncode)
    ev.check(f, "twins", "the refusal names both VMIDs", f"{min(delta, twin)}, {max(delta, twin)}" in twins.said, "")
    ev.check(f, "twins", "nothing was written", world.writes(twins) == [], world.writes(twins))
    harness._pve(world.base, "DELETE", f"nodes/pve/qemu/{twin}")
    ev.check(f, "twins", f"the twin {twin} was taken away again (the world's own call)", twin not in made.listed())
    asked = world.aw("unconfirmed", "destroy", "echo", first_on_path=guests)
    kept = echo in made.listed()
    ev.check(f, "unconfirmed", "with no terminal and no --confirm nothing is deleted", kept, asked.said)
    ev.check(f, "unconfirmed", "nothing was written", world.writes(asked) == [], world.writes(asked))
    whole = world.aw("confirmed", "destroy", "delta", "--confirm=delta", first_on_path=guests, timeout=420)
    ev.check(f, "confirmed", "exit 0", whole.returncode == 0, whole.returncode)
    ev.check(f, "confirmed", f"VM {delta} is gone from the fake", delta not in made.listed(), sorted(made.listed()))
    deleted = [w for w in world.writes(whole) if w.startswith("DELETE ")]
    one = len(deleted) == 1 and deleted[0].endswith(f"/nodes/pve/qemu/{delta}")
    ev.check(f, "confirmed", "one DELETE, of that VM, was sent", one, deleted)
    plain = world.aw(
        "no-save",
        "destroy",
        "echo",
        "--confirm=echo",
        "--set",
        "destroy_save_sessions=false",
        "--set",
        "destroy_release=false",
        first_on_path=guests,
    )
    ev.check(f, "no-save", "exit 0", plain.returncode == 0, plain.returncode)
    ev.check(f, "no-save", f"VM {echo} is gone from the fake", echo not in made.listed(), sorted(made.listed()))
    ev.check(f, "no-save", "the other VMs stay", {9010, 9011, 9012} <= set(made.listed()), sorted(made.listed()))


JOURNEYS: dict[str, Callable[[World], None]] = {
    "init": journey_init,
    "deploy": journey_deploy,
    "status": journey_status,
    "destroy": journey_destroy,
}


def adhoc(world: World, entry: str, kind: str, lines: list[str], guest: str) -> None:
    """Each line an aw command, run in order in a world of kind: init (the fake alone), fleet (a fleet made by init)
    or vm (a fleet with delta provisioned on a stand-in machine)."""
    stand_in = guest == "stand-in" and kind != "init"
    lines_words = [_words(line) for line in lines]
    for words in lines_words:
        if stand_in and _reaches_configure(words):
            raise SystemExit(
                f"drive.py: {shlex.join(['aw', *words])} would reach configure on a stand-in machine, whose ssh runs"
                " the system play on this lane: give --guest none, or --only provision or ssh-config"
            )
    if kind == "init":
        world.fake()
    else:
        world.deployable()
        if kind == "vm":
            world.provisioned("delta")
    path = (world.ssh_of_the_guests(),) if stand_in else (world.no_guest(),)
    for words in lines_words:
        world.aw(entry, *words, first_on_path=path)


def _words(line: str) -> list[str]:
    words = shlex.split(line)
    return words[1:] if words[:1] == ["aw"] else words


def _reaches_configure(words: list[str]) -> bool:
    """Whether an aw line may run configure (layer 1's play and the user's steps): a deploy but --only provision or
    ssh-config, or any line with --tags."""
    if any(word == "--tags" or word.startswith("--tags=") for word in words):
        return True
    if "deploy" not in words:
        return False
    only = next((words[at + 1] for at, word in enumerate(words[:-1]) if word == "--only"), None)
    only = only or next((word.removeprefix("--only=") for word in words if word.startswith("--only=")), None)
    return only not in ("provision", "ssh-config")


# ---------------------------------------------------------------- the network namespace ----


def isolation_available() -> str:
    """Why the namespaces cannot be made here, or "" where `sudo -n unshare --net --uts` can make them."""
    missing = [tool for tool in ("sudo", "unshare", "setpriv") if shutil.which(tool) is None]
    if missing:
        return f"no {', '.join(missing)}"
    if _ip() is None:
        return "no ip (iproute2)"
    probe = ["sudo", "-n", "unshare", "--net", "--uts", "true"]
    ran = subprocess.run(probe, capture_output=True, text=True, check=False)
    return "" if ran.returncode == 0 else f"sudo -n unshare --net --uts refused: {ran.stderr.strip()[:200]}"


def _ip() -> str | None:
    return shutil.which("ip") or next((p for p in ("/usr/sbin/ip", "/sbin/ip") if Path(p).exists()), None)


def isolate(argv: list[str]) -> None:
    """This helper started again as this user, in a network namespace whose one interface, loopback, is up, and a
    host name namespace whose name is LANE_NAME."""
    script = (
        'u=$1 g=$2 ip=$3 sp=$4; shift 4; "$ip" link set lo up || exit 97; '
        f"printf %s {LANE_NAME} > /proc/sys/kernel/hostname || exit 96; "
        'exec "$sp" --reuid="$u" --regid="$g" --init-groups -- /usr/bin/env -i "$@"'
    )
    import harness

    # Only the names a world keeps (harness.PASSED_ON): sudo's command line is readable by every account here.
    kept = {key: value for key, value in os.environ.items() if key in harness.PASSED_ON}
    env = [f"{key}={value}" for key, value in {**kept, MARK: "1"}.items()]
    command = [
        "sudo", "-n", str(shutil.which("unshare")), "--net", "--uts", "--", "/bin/sh", "-c", script, "sh",
        str(os.getuid()), str(os.getgid()), str(_ip()), str(shutil.which("setpriv")), *env, sys.executable, "-I", *argv,
    ]  # fmt: skip
    sys.stdout.flush()
    os.execvp("sudo", command)


def network() -> str:
    names = sorted(name for _, name in socket.if_nameindex())
    if os.environ.get(MARK) == "1":
        if names != ["lo"]:
            raise SystemExit(f"drive.py: the network namespace holds {names}, not loopback alone")
        if socket.gethostname() != LANE_NAME:
            raise SystemExit(f"drive.py: the host name namespace is not named {LANE_NAME}")
        return f"netns: namespaces of the run's own: lo the one interface (loopback only), {LANE_NAME} the host name"
    return f"none: the host's network ({len(names)} interfaces); aw kept to loopback by the fake's address alone"


# ---------------------------------------------------------------- the commands ----


def doctor() -> int:
    """Read-only: whether this checkout and lane are worth driving. Prints ok and !! lines; 0 when the CLI journeys
    can run."""
    bad = 0

    def line(held: bool, what: str) -> None:
        nonlocal bad
        bad += 0 if held else 1
        print(f"{'ok' if held else '!!'} {what}")

    line(platform.system() == "Linux", f"a Linux lane ({platform.system()})")
    line(sys.version_info >= (3, 13), f"Python {platform.python_version()} (3.13 or later, the checkout's env)")
    try:
        import aw_kit
        import aw_machine  # noqa: F401
        import fleet_fixture
        import harness
        import pki  # noqa: F401
        import test_aw_create

        import claude_vm

        line(Path(claude_vm.__file__).resolve().is_relative_to(REPO / "lib"), f"claude_vm is this checkout's ({REPO})")
        line(
            all(hasattr(fleet_fixture, n) for n in ("whole_fleet", "refusing_ssh", "recorded", "run_aw"))
            and all(hasattr(test_aw_create, n) for n in ("_making", "Made"))
            and all(hasattr(harness, n) for n in ("fake_fleet", "_pve", "_pve_vm", "_end", "_desktop_calls"))
            and all(hasattr(aw_kit, n) for n in ("environment", "stand_ins", "end_sessions", "AW")),
            "the test kit's fixtures this helper reuses are all there",
        )
    except Exception as error:  # a broken import is what the doctor is for
        line(False, f"the test kit imports: {type(error).__name__}: {error}")
        return 2
    with _scratch_home() as home:
        env = aw_kit.environment(home)
        found = aw_kit.off_path(env["PATH"], aw_kit.stand_ins(home))
        line(found == [], "the stand-ins come first on a run's PATH" + (f": {found}" if found else ""))
        ran = aw_kit.run_aw("help", home=home, timeout=60)
        answered = ran.returncode == 0 and "deploy" in ran.stdout
        line(answered, f"tools/aw answers aw help in a scratch home (exit {ran.returncode})")
    why = isolation_available()
    print(f"{'ok' if not why else '--'} network and host name namespaces: {why or 'available'} (--isolate auto)")
    left = list(_left())
    line(left == [], "no world of an earlier run is left" + (f": {left} (run cleanup)" if left else ""))
    EVIDENCE.mkdir(exist_ok=True)
    free = shutil.disk_usage(EVIDENCE).free // 2**30
    line(free >= 2, f"{free} GiB free for the evidence in {EVIDENCE}")
    try:
        import playwright  # noqa: F401

        shells = sorted((Path.home() / ".cache" / "ms-playwright").glob("chromium*"))
        lacking = _lacking(shells) if shells else []
        found = f"found, but this lane lacks its libraries: {', '.join(lacking)}" if lacking else "found"
        found = "found, its libraries unknown (no ldd, or ldd did not answer)" if lacking is None else found
        found = found if shells else "missing"
        print(f"{'ok' if shells and lacking == [] else '--'} page journeys: Playwright importable, Chromium {found}")
    except ImportError:
        print("-- page journeys: no Playwright in this environment (tests/verify/features/page.md, Launch)")
    return 0 if bad == 0 else 2


def _lacking(shells: list[Path]) -> list[str] | None:
    """The shared libraries Playwright's Chromium needs that this lane has not, by ldd, or None where ldd cannot say:
    Chromium's system libraries are the lane's, never installed by the helper (tests/verify/features/page.md)."""
    if shutil.which("ldd") is None:
        return None
    names = ("chrome", "chrome-headless-shell")
    lacking: set[str] = set()
    for binary in (path for shell in shells for path in shell.rglob("chrome*") if path.name in names):
        try:
            ran = subprocess.run(["ldd", str(binary)], capture_output=True, text=True, check=False, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return None
        lacking |= {line.split()[0] for line in ran.stdout.splitlines() if "not found" in line}
    return sorted(lacking)


@contextlib.contextmanager
def _scratch_home() -> Iterator[Path]:
    SCRATCH.mkdir(mode=0o700, exist_ok=True)
    folder = SCRATCH / f"doctor-{os.getpid()}"
    home = folder / "aw-home"
    home.mkdir(parents=True)
    try:
        yield home
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _left(folder: Path = SCRATCH) -> Iterator[str]:
    """Each process of this account's still running whose command line names a path inside a world's folder under
    folder (a stamp's, or the doctor's), never this process or one it runs under."""
    if not folder.exists():
        return
    world = r"(?:\d{8}T\d{6}Z|doctor-\d+)/" if folder == SCRATCH else ""
    inside_a_world = re.compile(re.escape(str(folder).encode()) + b"/" + world.encode())
    mine = _ancestors()
    for proc in Path("/proc").glob("[0-9]*"):
        try:
            if proc.stat().st_uid != os.getuid() or int(proc.name) in mine:
                continue
            words = (proc / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        if any(inside_a_world.search(word) for word in words):
            yield proc.name


def _ancestors() -> set[int]:
    """This process and each it runs under, up to the first."""
    pids, pid = set(), os.getpid()
    while pid > 0 and pid not in pids:
        pids.add(pid)
        try:
            pid = int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[1])
        except (OSError, IndexError, ValueError):
            break
    return pids


def cleanup(name: str | None) -> int:
    """Each process a world started and still running ended (found by its scratch folder in its command line), then
    its scratch folder removed: /tmp/verify-aw/<name>, or all of /tmp/verify-aw. ~/verify-evidence is never
    touched."""
    folder = SCRATCH if name is None else inside(SCRATCH, name)
    for pid in _left(folder):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(int(pid), signal.SIGTERM)
            print(f"ended process {pid}, a world's")
    time.sleep(1)
    for pid in _left(folder):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(int(pid), signal.SIGKILL)
    if folder.exists():
        shutil.rmtree(folder)
        print(f"removed {shown(folder)}")
    print(f"kept {shown(EVIDENCE)}" if EVIDENCE.exists() else "no evidence folder here")
    return 0


def pack(name: str) -> int:
    """~/verify-evidence/<name> as a gzipped tar in base64 between two marker lines, for a lane with no scp."""
    folder = inside(EVIDENCE, name)
    if not folder.is_dir():
        print(f"drive.py: no evidence folder {folder}", file=sys.stderr)
        return 2
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        tar.add(folder, arcname=name)
    print(BEGIN)
    encoded = base64.b64encode(buffer.getvalue()).decode()
    for at in range(0, len(encoded), 76):
        print(encoded[at : at + 76])
    print(END)
    return 0


def drive(features: list[str], evidence: Path, keep: bool, body: Callable[[World], None] | None = None) -> int:
    isolation = network()
    ev = Evidence(evidence, isolation)
    scratch = inside(SCRATCH, evidence.name)
    SCRATCH.mkdir(mode=0o700, exist_ok=True)
    print(f"evidence: {shown(evidence)}\nnetwork: {isolation}")
    try:
        for feature in features:
            print(f"== {feature}")
            world: World | None = None
            try:
                world = World(feature, scratch, ev)
                (body or JOURNEYS[feature])(world)
            except BaseException as error:
                ev.failed_world(feature, error)
                if isinstance(error, KeyboardInterrupt):
                    raise
            finally:
                if world is not None:
                    try:
                        world.end()
                    except Exception as error:  # the stand-ins' sessions did not end: a broken world, exit 2
                        ev.failed_world(feature, error)
    finally:
        ev.write()
        if not keep:
            shutil.rmtree(scratch, ignore_errors=True)
    return ev.end(evidence)


def _docker_answers() -> bool:
    """Whether a docker is on PATH and its daemon answers `docker info` within 30 s."""
    if shutil.which("docker") is None:
        return False
    try:
        ran = subprocess.run(["docker", "info"], capture_output=True, check=False, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return ran.returncode == 0


def system(evidence: Path) -> int:
    """The third surface: layer 1's system play in Molecule's container, as `just test system` runs it (a VM lane
    alone), its output and exit kept as a step. Its own log stays in the lane's .logs/, never brought back."""
    if not _docker_answers():  # the Docker lane: Molecule's container needs a Docker of the lane's own
        print("drive.py: no docker answers here for Molecule's scenario: run system on a VM lane", file=sys.stderr)
        return 2
    ev = Evidence(evidence, network())
    folder = ev.folder("system", "just-test-system")
    (folder / "command.txt").write_text("just test system\n")
    began = time.monotonic()
    try:
        ran = subprocess.run(
            ["just", "test", "system"], cwd=REPO, capture_output=True, text=True, timeout=5400, stdin=subprocess.DEVNULL
        )
        code, stdout, stderr = ran.returncode, ran.stdout, ran.stderr
    except subprocess.TimeoutExpired as ended:
        code, stdout, stderr = -1, str(ended.stdout or ""), f"{ended.stderr or ''}\n[drive.py] ended after 5400 s\n"
    seconds = round(time.monotonic() - began, 1)
    for name, text in (("stdout.txt", redacted(stdout)), ("stderr.txt", redacted(stderr)), ("exit.txt", f"{code}\n")):
        (folder / name).write_text(text)
    where = str(folder.relative_to(ev.root))
    ev.steps.append({"folder": where, "command": "just test system", "exit": code, "seconds": seconds})
    ev.check("system", "just-test-system", "the system play's scenario passes", code == 0, code)
    return ev.end(evidence)


def kit_paths() -> None:
    """The guest helper's modules under ansible.module_utils, as tests/unit/conftest.py puts them for the kit."""
    import ansible.module_utils

    helper = str(REPO / "lib" / "claude_vm" / "guest" / "helper")
    if helper not in ansible.module_utils.__path__:
        ansible.module_utils.__path__.append(helper)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="tests/verify/drive.py", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor")
    journey = sub.add_parser("journey")
    journey.add_argument("feature", choices=[*FEATURES, "all"])
    run = sub.add_parser("run")
    run.add_argument("--feature", required=True, type=_word)
    run.add_argument("--entry", required=True, type=_word)
    run.add_argument("--world", choices=WORLDS, default="vm")
    run.add_argument("--guest", choices=("stand-in", "none"), default="stand-in")
    run.add_argument("lines", nargs="+", help="each an aw command line, quoted: 'status --json'")
    for each in (journey, run):
        each.add_argument("--evidence", type=_evidence, default=None, help="default: ~/verify-evidence/<stamp>")
        each.add_argument("--isolate", choices=("auto", "netns", "none"), default="auto")
        each.add_argument("--keep-scratch", action="store_true")
    sub.add_parser("pack").add_argument("stamp", type=_stamp)
    sub.add_parser("system").add_argument("--evidence", type=_evidence, default=None)
    sub.add_parser("cleanup").add_argument("stamp", nargs="?", type=_stamp)
    args = parser.parse_args(argv)
    if platform.system() == "Darwin":
        print("drive.py: never on a Mac: run it on a lane (tests/verify/features/README.md)", file=sys.stderr)
        return 3
    kit_paths()
    if args.command == "doctor":
        return doctor()
    if args.command == "pack":
        return pack(args.stamp)
    if args.command == "cleanup":
        return cleanup(args.stamp)
    if args.evidence is not None and args.evidence.exists():
        print(f"drive.py: {shown(args.evidence)} exists already: no run's evidence is written over", file=sys.stderr)
        return 2
    if args.command == "system":
        return system(args.evidence or EVIDENCE / stamp())
    if args.evidence is None:
        args.evidence = EVIDENCE / stamp()
        # Ahead of the command's own words, never after a -- that ends its options.
        argv = [argv[0], "--evidence", str(args.evidence), *argv[1:]]
    if args.isolate != "none" and os.environ.get(MARK) != "1":
        why = isolation_available()
        if not why:
            isolate([str(Path(__file__).resolve()), *argv])
        if args.isolate == "netns":
            print(f"drive.py: --isolate netns, but {why}", file=sys.stderr)
            return 2
        print(f"drive.py: no network namespace ({why}): aw is kept to loopback by the fake's address alone")
    if args.command == "journey":
        return drive(list(FEATURES) if args.feature == "all" else [args.feature], args.evidence, args.keep_scratch)
    return drive(
        [args.feature],
        args.evidence,
        args.keep_scratch,
        lambda world: adhoc(world, args.entry, args.world, args.lines, args.guest),
    )


def _stamp(text: str) -> str:
    if not STAMP.fullmatch(text):
        raise argparse.ArgumentTypeError(f"a run's stamp, as {stamp()}")
    return text


def _evidence(text: str) -> Path:
    """--evidence: a folder whose name is a run's stamp, so that its scratch folder is /tmp/verify-aw/<stamp>."""
    _stamp(Path(text).name)
    return Path(text).absolute()


def _word(text: str) -> str:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,40}", text):
        raise argparse.ArgumentTypeError("lower-case letters, digits and hyphens")
    return text


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception:  # the helper's own fault, never a finding's exit 1
        print(redacted(traceback.format_exc()), file=sys.stderr, end="")
        sys.exit(2)
