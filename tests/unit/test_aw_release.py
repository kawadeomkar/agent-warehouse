"""Card G14: a destroy releases a VM from Claude Code, GitHub and Tailscale, and a failed release never stops its
deletion (§16.4): on F30's stand-in machines planted on the fake Proxmox's VMs, the fake
Tailscale API over TLS, as test_release.py held 2.x's release, which K24 deleted."""

from __future__ import annotations

import asyncio
import dataclasses
import gc
import hashlib
import json
import os
import shutil
import tempfile
import threading
import warnings
from collections.abc import Iterator, Mapping
from pathlib import Path

import pytest
from aw_kit import searched_for
from aw_machine import PROGRAMS, Machine, _made_up_key, also_takes, offered, ssh_stand_in
from aw_signins import REVOKED_LIST
from fleet_fixture import Template
from harness import FAKES, REPO, _executable, _pve, _start, _stop, _text
from pki import proxmox_pki
from test_aw_destroy import ALPHA, GAMMA, Fake, _fleet, _record
from test_aw_destroy_save import UNITS, Ctx, Stand, _ends, _remote_control_next, _reports, _status, _systemctl
from test_aw_export import GNU, SAVED, _sessions
from test_aw_layer2_become import FORMS, PASSWORD
from test_aw_tailscale_api import API_TOKEN, CLIENT_ID, CLIENT_SECRET, DENIED_TOKEN, _certifi
from test_aw_tailscale_api import Fake as Api

from claude_vm.engine import destroy, fleet, release
from claude_vm.fleet import hosts, machines, overrides, paths
from claude_vm.guest import export
from claude_vm.guest.layer2 import github as gh_step
from claude_vm.hosts.model import Request
from claude_vm.pve.client import TaskTimedOut
from claude_vm.runs import children, model, rundir, textlog
from claude_vm.runs import job as jobs
from claude_vm.schema.words import EXITS
from claude_vm.secret import Secret
from claude_vm.ssh import runner
from claude_vm.vendors.tailscale import Tailscale
from claude_vm.vendors.transport import TransportError, Unknown

FAKE_API = FAKES / "fake_tailscale_api.py"
NODE = "nALPHA1CNTRL"
GH_TOKEN = "gho_unittestreleasetoken0000"
RELEASED = "Released - Claude Code: Remote Control stopped (its session stays in the Claude app, offline); signed out"
LEFT = "its Tailscale device, if it was on your tailnet, stays until you delete it at"
OTHER = "g41 made-up, another machine's sudo password"


@pytest.fixture
def pki(tmp_path):
    return proxmox_pki(tmp_path / "pki", key_usage=True)


# Made again on each worker that needs it, joining no group: the folder of the fleet whole_fleet copies.
EACH_WORKER = {"worker_fleet"}


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    """The fleet whole_fleet copies for this module's tests on this worker: a folder of its own, empty until the first
    test that asks makes the fleet there (fleet_fixture.Template)."""
    return Template(tmp_path_factory.mktemp("worker-fleet"))


@pytest.fixture
def fake(home, tmp_path, pki, worker_fleet) -> Iterator[Fake]:
    for found, _ in _fleet(home, tmp_path, pki, template=worker_fleet):
        yield found


@pytest.fixture
def job(fake) -> Iterator[jobs.Job]:
    made = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "destroy", "destroy alpha", "pve", ["alpha"], {"kind": "terminal"}, True
    )
    rundir.make(made)
    yield made
    rundir.remove(made)
    jobs.drop(made)


@pytest.fixture
def heard(job) -> list[jobs.Event]:
    found: list[jobs.Event] = []
    job.listen(found.append)
    return found


@pytest.fixture
def stand(fake, tmp_path, monkeypatch, engine_guard) -> Stand:
    root = tmp_path / "machines"
    engine_guard.first_on_path(ssh_stand_in(root, []))
    monkeypatch.setattr(destroy, "SUDO", "sudo")
    monkeypatch.setattr(destroy, "PYTHON", "python3")
    monkeypatch.setattr(destroy, "SSHD", 5.0)
    monkeypatch.setattr(destroy, "ASKED", 0.0)
    monkeypatch.setattr(destroy, "PAUSE", 0.2)
    monkeypatch.setattr(release, "PAUSE", 0.1)
    return Stand(fake, root, monkeypatch)


@pytest.fixture
def seen(monkeypatch) -> list[tuple[list[str], dict[str, str]]]:
    """The words and the environment of every child the runner starts, as children.start is given them."""
    found: list[tuple[list[str], dict[str, str]]] = []
    real = children.start

    async def start(job, argv, own, env, *rest, **more):
        found.append((list(argv), dict(env)))
        return await real(job, argv, own, env, *rest, **more)

    monkeypatch.setattr(children, "start", start)
    return found


@pytest.fixture
def api(tmp_path, pki, monkeypatch) -> Iterator[Api]:
    _certifi(monkeypatch, tmp_path, pki["ca"])
    server, port = _start(FAKE_API, "--tls", str(pki["cert"]), str(pki["key"]), f"{NODE}=alpha", "nBETA2CNTRL=beta")
    monkeypatch.setattr(release, "API", f"https://127.0.0.1:{port}")
    try:
        yield Api(f"https://127.0.0.1:{port}", pki)
    finally:
        _stop(server)


def _signed_in(stand: Stand, monkeypatch, node: str = NODE, **given: object) -> Machine:
    """alpha's stand-in signed in to all three: Claude Code, gh with GH_TOKEN, and Tailscale joined as node, its
    tailscaled's unit there and its fake's state read the same under sudo's home as under the account's."""
    seeded = {"gh": {"fake-token": GH_TOKEN}, "ts": {"joined": "", "node-id": node}}
    made = stand.on(ALPHA, "alpha", login=True, **seeded, **given)
    (made.root_home / ".tailscale-fake").symlink_to(made.home / ".tailscale-fake")
    unit = made.system / "lib" / "systemd" / "system" / "tailscaled.service"
    unit.parent.mkdir(parents=True, exist_ok=True)
    unit.write_text("[Service]\nExecStart=/bin/true\n")
    monkeypatch.setattr(release, "UNIT", str(unit))
    return made


def _failing(made: Machine, tool: str, verb: str, said: str) -> None:
    """made's tool failing at verb, saying said, and every other call its stand-in's."""
    real = os.readlink(made.bin / tool)
    (made.bin / tool).unlink()
    script = f'for w; do [ "$w" = {verb} ] && {{ echo "{said}" >&2; exit 1; }}; done\nexec "{real}" "$@"\n'
    _executable(made.bin / tool, f"#!/bin/sh\n{script}")


def _released(
    names: tuple[str, ...],
    job: jobs.Job,
    secrets: dict | None = None,
    values: dict | None = None,
    kept: list | None = None,
    password: str | None = None,
    controller: bool = False,
    **how: object,
) -> int | str:
    """destroy.delete run in this process against the fleet's host, confirmed, released and unsaved but where how
    says, the vault's secrets those given, its vm_password password where given, and the settings changed by values:
    Claude Code installed by npm, so that
    the stand-in's claude on its PATH is the one found; HOME a short folder, which ssh's sockets are bound under. As a
    task of its own: its context and the task put in kept, where given; "cancelled at once" where it was cancelled.
    With controller, the run is a controller's job's, its home handed the fleet's layers."""
    where = paths.home(REPO)
    short = tempfile.mkdtemp(prefix="aw-", dir="/tmp")

    async def body() -> int | str:
        ctx = Ctx(job=job, cancelled=asyncio.Event(), stopping=threading.Event(), emit=job.emit)
        if kept is not None:
            kept.append(ctx)
        with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as opened:
            given = {"claude_code_install_method": "npm", **(values or {})}
            changed = {**opened.values, **{k: overrides.Value(k, v, overrides.RUN) for k, v in given.items()}}
            vault = {name: Secret(value) for name, value in (secrets or {}).items()}
            environ = {**opened.environ, "HOME": short}
            held = Secret(password) if password is not None else opened.password
            host = dataclasses.replace(
                opened, environ=environ, values=changed, secrets={**opened.secrets, **vault}, password=held
            )
            if controller:
                handed = paths.Handed("", "", "", lambda named: overrides.read(where, named))
                host = dataclasses.replace(host, home=dataclasses.replace(host.home, handed=handed))
            asked = {"confirmed": ",".join(names), "save": False, "release": True, **how}
            run = asyncio.ensure_future(destroy.delete(ctx, host, names, destroy.How(**asked)))
            if kept is not None:
                kept.append(run)
            await asyncio.wait({run})
            return "cancelled at once" if run.cancelled() else run.result()

    try:
        return asyncio.run(body())
    finally:
        shutil.rmtree(short, ignore_errors=True)


def _own_names(own: Mapping[str, str]) -> None:
    """Each VM's tailscale_hostname kept for it alone in the fleet's settings.yml, as a person writes it there: by its
    name on this host, or by its whole key (nuc/zeta, machines/nas)."""
    where = paths.home(REPO)
    host = hosts.reach(hosts.Layout(where), Request()).host.name
    keyed = {name if "/" in name else f"{host}/{name}": kept for name, kept in own.items()}
    rows = "".join(f"  {key}:\n    tailscale_hostname: {kept}\n" for key, kept in keyed.items())
    if rows:
        with (paths.fleet_dir(where) / "settings.yml").open("a") as file:
            file.write(f"machines:\n{rows}")


def _fed(heard: list[jobs.Event], how: destroy.How) -> None:
    """heard fed to the live view's model over the stages the run declared: every stage and step it names declared."""
    run = model.Run(destroy.declared(how), 0.0)
    for event in heard:
        run.feed(event, 1.0)


def _next(heard: list[jobs.Event]) -> list[str]:
    return [event.text for event in heard if event.kind == "next" and event.data.get("matter") == destroy.MATTER]


def _calls(made: Machine) -> dict[str, str]:
    logs = {
        "claude": made.home / ".claude" / "fake" / "calls.log",
        "gh": made.home / ".config" / "gh" / "calls.log",
        "tailscale": made.home / ".tailscale-fake" / "calls.log",
    }
    return {tool: _text(log) for tool, log in logs.items()}


def _revoked(stand: Stand) -> list[str]:
    """The tokens the stand-in machines' GitHub holds revoked (aw_signins.REVOKED_LIST)."""
    return _text(stand.root / PROGRAMS / REVOKED_LIST).split()


def _sudo(made: Machine) -> list[tuple[bool, bool, int, str]]:
    """Each sudo call made's stand-in took, in order: -n, -S, the lines it read, and its outcome."""
    return [(call["n"], call["S"], call["read"], call["outcome"]) for call in made.sudo_calls()]


def _nowhere_holds(root: Path, *secrets: str) -> None:
    """No file under root - the stand-ins, their logs, every command they were sent - holds any of secrets."""
    for path in root.rglob("*"):
        if path.is_file() and not path.is_symlink():
            data = path.read_bytes()
            for secret in secrets:
                assert secret.encode() not in data, path


def test_a_vm_signed_in_to_all_three_is_released_from_each_then_deleted(fake, stand, api, job, heard, monkeypatch):
    """test_release.py's whole release: Remote Control paused, claude signed out, gh signed out with github_token's
    token never revoked, the node logged out and its device deleted here by the API token, which never reaches the
    machine; nothing left, so no NEXT STEPS line; the release a stage of its own, with the save off. The runner is
    never given Tailscale's client or the credential, in a command's words or on its standard input."""
    alpha = _signed_in(stand, monkeypatch)
    given: list[object] = []
    real = runner.run

    async def recording(job, target, words, stdin, *rest, **kwargs):
        given.extend([*words, stdin])
        return await real(job, target, words, stdin, *rest, **kwargs)

    monkeypatch.setattr(runner, "run", recording)
    secrets = {"tailscale_api_token": API_TOKEN, "github_token": GH_TOKEN}
    assert _released(("alpha",), job, secrets) == EXITS["done"], _ends(heard)
    assert ALPHA not in fake.listed()
    said = _reports(heard)
    assert (
        f"{RELEASED}; GitHub: gh signed out (github_token is every VM's, so it is not revoked); Tailscale: removed from"
        " your tailnet." in said
    ), said
    assert said.index("Released - ") < said.index("deleted, with its disks.")
    assert _next(heard)[-1] == "", _next(heard)
    assert api.deleted() == [NODE] and api.asked() == [f"/api/v2/device/{NODE}"] * 2
    calls = _calls(alpha)
    assert "auth status" in calls["claude"] and "auth logout" in calls["claude"], calls
    assert not (alpha.home / ".claude" / ".credentials.json").exists()
    assert "auth logout --hostname github.com" in calls["gh"], calls
    assert "status --json" in calls["tailscale"] and "logout" in calls["tailscale"].splitlines(), calls
    assert ("stop", UNITS[1], True) in _systemctl(alpha)
    _nowhere_holds(stand.root, API_TOKEN)
    assert given and not [each for each in given if isinstance(each, Tailscale) or API_TOKEN in str(each)]
    _fed(heard, destroy.How(release=True))


@GNU
@pytest.mark.parametrize("at", ["controller", "computer", "unkeyed"])
def test_a_controller_s_destroy_reaches_a_vm_as_its_record_s_automation_account_and_acts_as_vm_user_through_it(
    fake, stand, api, job, heard, monkeypatch, tmp_path, at
):
    """Card L88 with F23 and L20d, found live at L43's sitting: a destroy at a controller logged in as vm_user with the
    fleet key, which a take leaves on the record's automation account alone, so every such destroy failed at its save.
    At a controller it reaches the VM as that account, as configure does, and saves vm_user's sessions and releases it
    as vm_user through that account's sudo, its tar vm_user's; nothing logs in as vm_user. At a computer nothing
    changes. Where the account lets the fleet key nowhere in, the words name that account and the fleet key. Each
    login's account and key are read from the stand-in's log, the key offered checked against authorized_keys."""
    alpha = _signed_in(stand, monkeypatch)
    _sessions(alpha.home)
    _record(fake, ALPHA, name="alpha", automation="aw-auto")
    if at != "unkeyed":
        also_takes(stand.root, alpha, "aw-auto")
    key, line = tmp_path / "fleet-key", f"{_made_up_key()} fleet"
    (alpha.home / ".ssh").mkdir(exist_ok=True)
    with (alpha.home / ".ssh" / "authorized_keys").open("a") as keys:
        keys.write(f"{line}\n")
    offered(alpha, line)
    acted: list[tuple[str, str]] = []
    tars: list[list[str]] = []
    holding = runner.hold

    async def hold(job_, target, words, *given, **more):
        tars.append(list(words))
        return await holding(job_, target, words, *given, **more)

    ran: list[list[str]] = []
    running = runner.run

    async def recorded(job_, target, words, *given, **more):
        ran.append(list(words))
        return await running(job_, target, words, *given, **more)

    monkeypatch.setattr(runner, "hold", hold)
    monkeypatch.setattr(runner, "run", recorded)
    saved_as: list[tuple[str, object]] = []
    acting, saving_real = release.Machine.run, export.save

    async def run(self, *given, **more):
        acted.append((self.target.account, self.person))
        return await acting(self, *given, **more)

    async def save(job_, target, *given, **more):
        saved_as.append((target.account, more.get("person")))
        return await saving_real(job_, target, *given, **more)

    monkeypatch.setattr(release.Machine, "run", run)
    monkeypatch.setattr(export, "save", save)
    secrets = {"tailscale_api_token": API_TOKEN, "github_token": GH_TOKEN}
    saving = {"save": True, "sessions": tmp_path / "saved", "most": 1024**3}
    keyed = {"claude_ssh_identity_file": str(key)}
    ended = _released(("alpha",), job, secrets, keyed, controller=at != "computer", **saving)
    if at == "unkeyed":
        [(_, text, _)] = _ends(heard)
        assert ended == EXITS["failed"] and ALPHA in fake.listed(), (ended, text)
        assert "let in no fleet key as aw-auto, the account this controller logs in as there" in text, text
        assert "ssh-agent" not in text and _logins(alpha) == {("aw-auto", f"IdentityFile={key}")}, text
        return
    assert ended == EXITS["done"], _ends(heard)
    assert ALPHA not in fake.listed()
    said = _reports(heard)
    assert RELEASED in said and "Claude Code sessions: 2 saved" in said, said
    [folder] = (tmp_path / "saved").iterdir()
    assert sorted(str(path.relative_to(folder)) for path in folder.rglob("*") if path.is_file()) == [
        *SAVED,
        "sessions.json",
    ]
    logs_in, person = ("aw-auto", alpha.account) if at == "controller" else (alpha.account, "")
    assert saved_as == [(logs_in, person)] and acted and set(acted) == {(logs_in, person)}, (saved_as, acted)
    assert _logins(alpha) == {(logs_in, f"IdentityFile={key}")}, _logins(alpha)
    as_person = [each for each in ran if each[:3] == ["sudo", "-n", "-u"]]
    assert {each[3] for each in as_person} == ({person} if person else set()), as_person
    assert not person or any("logout" in each for each in as_person), as_person
    [words] = [each for each in tars if export.TAR[0] in each]
    assert words[: len(words) - len(export.TAR)] == (["sudo", "-n", "-u", person, "-H", "--"] if person else []) + (
        ["/bin/sh", "-c", 'cd && exec "$@"', "sh"] if person else []
    ), words


def _logins(made: Machine) -> set[tuple[str, str]]:
    """Each account made's stand-in ssh was asked to log in as (its -l) with the key it named (its IdentityFile
    option), from its calls.log."""
    found = set()
    for line in (made.directory / "calls.log").read_text().splitlines():
        argv = json.loads(line)["argv"]
        named = [word.replace('"', "") for word in argv if word.startswith("IdentityFile=")] or ["no IdentityFile"]
        found |= {(argv[at + 1], named[-1]) for at, word in enumerate(argv[:-1]) if word == "-l"}
    return found


@pytest.mark.parametrize("fails", ["claude", "gh", "tailscale", "api"])
def test_each_release_that_fails_is_said_and_never_stops_the_deletion(fake, stand, api, job, heard, monkeypatch, fails):
    """claude's logout, gh's, tailscale's, and the API's 403 each failing alone: said under its part, the others
    released, and the VM deleted all the same; what is left is the VM's NEXT STEPS line."""
    alpha = _signed_in(stand, monkeypatch)
    token = DENIED_TOKEN if fails == "api" else API_TOKEN
    if fails == "gh":
        (alpha.home / ".config" / "gh" / "fake-two-accounts").write_text("")
    elif fails != "api":
        _failing(alpha, fails, "logout", f"{fails} would not log out")
    assert _released(("alpha",), job, {"tailscale_api_token": token}) == EXITS["done"], _ends(heard)
    assert ALPHA not in fake.listed()
    said = _reports(heard)
    expected = {
        "claude": "Claude Code: Remote Control stopped (its session stays in the Claude app, offline); could not sign"
        " out (claude would not log out)",
        "gh": "GitHub: gh could not sign out (",
        "tailscale": "Tailscale: its node could not be logged out (tailscale would not log out): delete its device at"
        " https://login.tailscale.com/admin/machines",
        "api": "Tailscale: logged out, but its device was not deleted - Tailscale refused the call (HTTP 403): the API"
        " access token may not delete this device - an OAuth client only those with its tags: delete it at",
    }[fails]
    assert expected in said, said
    assert ("Tailscale: removed from your tailnet" in said) == (fails in ("claude", "gh")), said
    assert ("signed out; GitHub" in said) == (fails != "claude"), said
    hand = "GitHub: gh signed out; its token is not one this project recorded making (a sign-in by hand), and stays"
    assert f"{hand} valid until revoked" in " ".join(said.split()) or fails == "gh", said
    assert _next(heard)[-1].startswith("Released - "), _next(heard)


@pytest.mark.parametrize(
    ("marker", "controller", "vault"),
    [
        (release.DEVICE_MARKER, False, ""),
        # Live check F12: the controller's own token, which gh-login marks on every VM it signs in, read at a
        # controller as a sign-in by hand, with advice to revoke it.
        (gh_step.MARKER, True, ""),
        # Only this case sees a github_token rotated out of the vault, still on the VM, said to be the vault's now.
        (gh_step.MARKER, False, "ghp_rotatedin000000000000"),
    ],
)
def test_a_token_this_project_made_is_said_by_whose_and_never_revoked(
    fake, stand, api, job, heard, monkeypatch, marker, controller, vault
):
    """gh's token whose digest a marker holds, the token gh 2.106.0's own logout would revoke (live check F13): signed
    out and still valid at GitHub after it. The device flow's is said valid until revoked under GitHub CLI, which signs
    out every gh, with the VM's NEXT STEPS line; gh-login's, not the vault's github_token now, as one the fleet signed
    its VMs in with, the controller's login among them, with no advice to revoke it and nothing left."""
    alpha = _signed_in(stand, monkeypatch)
    marked = alpha.home / marker
    marked.parent.mkdir(parents=True, exist_ok=True)
    marked.write_text(hashlib.sha256(GH_TOKEN.encode()).hexdigest() + "\n")
    secrets = {"tailscale_api_token": API_TOKEN, **({"github_token": vault} if vault else {})}
    assert _released(("alpha",), job, secrets, controller=controller) == EXITS["done"], _ends(heard)
    said = _reports(heard)
    if marker == release.DEVICE_MARKER:
        assert (
            "GitHub: gh signed out; the token this project signed it in with stays valid until revoked at"
            " https://github.com/settings/applications, under GitHub CLI - which signs out every gh you have, so"
            " destroy does not; Tailscale: removed from your tailnet." in said
        ), said
        assert "github.com/settings/applications" in _next(heard)[-1]
    else:
        [github] = [part for part in said.split("; ") if part.startswith("GitHub: ")]
        assert "gh signed out" in github and "revoked at" not in github and "settings/" not in said, said
        assert "controller's GitHub login" in github and "github_token is every VM's" not in github, said
        assert _next(heard)[-1] == "", _next(heard)
    assert GH_TOKEN not in _revoked(stand) and ALPHA not in fake.listed()


@pytest.mark.parametrize(
    ("named", "deleted", "why", "values"),
    [
        ("alpha-2", True, "removed from your tailnet", {}),
        ("beta", False, 'named "beta", the name another VM of yours joins as, so it may be that VM\'s; find', {}),
        ("zeta", False, 'named "zeta", not "alpha"; find this VM\'s own device at', {}),
        (
            "box",
            False,
            'named "box", a name another VM of yours may join as too, so it may be that VM\'s; find',
            {"tailscale_hostname": "box"},
        ),
        # A VM's own name, one kept for two VMs, and a name of Tailscale's -<n> that is another VM's own.
        ("dev-box", True, "removed from your tailnet", {"own": {"alpha": "dev-box"}}),
        ("dev-box", False, "a name another VM of yours may join as", {"own": {"alpha": "dev-box", "beta": "dev-box"}}),
        ("alpha-2", False, 'named "alpha-2", the name another VM of yours joins as', {"own": {"beta": "alpha-2"}}),
        # The plain name alpha joined under before it was given its own, and that name where it is another VM's own.
        ("alpha", True, "removed from your tailnet", {"own": {"alpha": "dev-box"}}),
        ("alpha", False, "a name another VM of yours may join as", {"own": {"alpha": "dev-box", "nuc/zeta": "alpha"}}),
        # Names kept for a VM of another host that no alias here records, and for a listed machine.
        ("dev-box", False, "another VM of yours may join", {"own": {"alpha": "dev-box", "nuc/zeta": "dev-box"}}),
        ("dev-box", False, "another VM of yours may join", {"own": {"alpha": "dev-box", "machines/nas": "dev-box"}}),
        ("alpha-2", False, "the name another VM of yours joins as", {"own": {"machines/nas": "alpha-2"}}),
        # A listed machine's name that is alpha's own, and one made from it as alpha's own is (--set gave it there).
        ("nas", False, "another VM of yours may join", {"own": {"alpha": "nas"}, "listed": "nas"}),
        ("dev-alpha-2", False, "another VM of yours joins", {"own": {"alpha": "dev-alpha"}, "listed": "alpha-2"}),
    ],
)
def test_a_device_is_deleted_only_under_the_vm_s_name_or_tailscale_s_n_of_it(
    fake, stand, pki, tmp_path, job, heard, monkeypatch, named, deleted, why, values
):
    """The device under the node's ID named alpha-2 is alpha's; one named beta, the pool's other VM, or zeta, is
    left, said, and never deleted; so is box where tailscale_hostname makes every VM join as box (test_release.py's
    two VMs under one name). A VM the fleet keeps a tailscale_hostname for alone (own) goes by it, as its join does,
    and the device of another is left whoever reports its node: a VM of any host, or a machine listed."""
    values = dict(values)
    _own_names(values.pop("own", {}))
    if listed := values.pop("listed", ""):
        kept = paths.fleet_dir(paths.home(REPO)) / machines.FILE
        kept.write_text(f"{listed}:\n  address: 192.0.2.77\n  user: me\n")
    _certifi(monkeypatch, tmp_path, pki["ca"])
    server, port = _start(FAKE_API, "--tls", str(pki["cert"]), str(pki["key"]), f"{NODE}={named}")
    try:
        monkeypatch.setattr(release, "API", f"https://127.0.0.1:{port}")
        _signed_in(stand, monkeypatch)
        given = {"tailscale_api_token": API_TOKEN}
        assert _released(("alpha",), job, given, values) == EXITS["done"], _ends(heard)
        assert why in _reports(heard), _reports(heard)
        assert Api(f"https://127.0.0.1:{port}", pki).deleted() == ([NODE] if deleted else [])
    finally:
        _stop(server)
    assert ALPHA not in fake.listed()


@pytest.mark.parametrize(
    ("answer", "deleted", "said"),
    [
        (None, False, f"Tailscale: {release.GONE}."),
        ("503", True, "Tailscale: removed from your tailnet."),
        ("503-kept", False, "deleted - Tailscale answered HTTP 503: service unavailable: delete it at https://login"),
        ("lost", True, "Tailscale: removed from your tailnet."),
        ("lost-kept", False, "its device was not deleted - Tailscale's API could not be reached ("),
    ],
)
def test_a_device_gone_or_a_deletion_with_a_5xx_or_no_answer_is_read_again_before_it_is_said(
    fake, stand, pki, tmp_path, job, heard, monkeypatch, answer, deleted, said
):
    """test_release.py's device already gone, a 404 at the first read, said so and left to nobody; a DELETE answered
    503, or with no answer, may have deleted: the device is read again, deleted where it is then gone, else left with
    where to delete it (B11's review 6)."""
    _certifi(monkeypatch, tmp_path, pki["ca"])
    how = ("--delete", answer) if answer else ()
    devices = (f"{NODE}=alpha",) if answer else ("nBETA2CNTRL=beta",)
    server, port = _start(FAKE_API, "--tls", str(pki["cert"]), str(pki["key"]), *how, *devices)
    try:
        monkeypatch.setattr(release, "API", f"https://127.0.0.1:{port}")
        _signed_in(stand, monkeypatch)
        assert _released(("alpha",), job, {"tailscale_api_token": API_TOKEN}) == EXITS["done"], _ends(heard)
        reported = _reports(heard)
        assert said in reported, reported
        assert ("delete it at" in _next(heard)[-1]) == (answer is not None and not deleted), _next(heard)
        fake_api = Api(f"https://127.0.0.1:{port}", pki)
        assert fake_api.asked() == [f"/api/v2/device/{NODE}"] * (3 if answer else 1)
        assert fake_api.deleted() == ([NODE] if answer and not answer.endswith("-kept") else [])
    finally:
        _stop(server)
    assert ALPHA not in fake.listed()


CLAUDE_STATUS = tuple(release._sh(release.CLAUDE_AUTH, "npm", "status"))
STORED = tuple(release._sh(gh_step.STORED))
START_DAEMON = tuple(release._sh(release.START_DAEMON, release.UNIT))
SIGNED_IN = {
    CLAUDE_STATUS: ('{"loggedIn": true, "authMethod": "claude.ai"}',),
    tuple(release._sh(gh_step.FIND)): ("found",),
    STORED: ("kind oauth", f"digest {hashlib.sha256(GH_TOKEN.encode()).hexdigest()}"),
    START_DAEMON: ("present",),
    release.STATUS: (json.dumps({"BackendState": "Running", "HaveNodeKey": True, "Self": {"ID": NODE}}),),
}
READS = {"claude": CLAUDE_STATUS, "gh": STORED, "tailscaled": START_DAEMON, "tailscale status": release.STATUS}
FAULTS = {
    "lost": (runner.Unreachable("Connection closed by remote host."), "the machine was not reached (ssh's exit 255)"),
    "timed out": (runner.TimedOut((), ""), "it took longer than its time"),
    "exit 1": (runner.Done(1, (), "boom"), "exit 1: boom"),
}
STEPS = {
    "claude": (release.CLAUDE, lambda machine: release.claude(machine, (), "claude-remote-control", "npm")),
    "gh": (release.GITHUB, lambda machine: release.github(machine, None)),
    "tailscaled": (release.TAILSCALE, lambda machine: release.tailscale(machine, release.Api(method="none"), [])),
}


@dataclasses.dataclass
class _Reads:
    """A machine signed in to all three (SIGNED_IN) whose read at fails as fault does: lost, every command from it on
    unreached too; timed out or exit 1, that read alone."""

    at: str
    fault: str
    name: str = "alpha"
    hostname: str = "alpha"
    lost: bool = False

    async def run(self, words, as_root=False, limits=release.QUICK):
        if self.lost or tuple(words) == READS[self.at]:
            self.lost = self.fault == "lost"
            return FAULTS[self.fault][0]
        return runner.Done(0, SIGNED_IN.get(tuple(words), ()), "")


@pytest.mark.parametrize("fault", FAULTS)
@pytest.mark.parametrize("at", READS)
def test_a_read_that_fails_is_said_could_not_be_read_and_left_never_nothing_signed_in(at, fault) -> None:
    """claude auth status, the token gh holds, tailscaled's unit and tailscale status --json each lost, timed out or
    exiting 1: the step says it could not be read and that something is left (a NEXT STEPS line), never that the VM
    had nothing signed in to end (review 122, H1); tailscale status exiting 1 with its unit there is tailscaled down."""
    part, step = STEPS.get(at, STEPS["tailscaled"])
    got = asyncio.run(release.caught(part, step(_Reads(at, fault))))
    why, where = FAULTS[fault][1], f"at {release.ADMIN}"
    expected = {
        "claude": f"its login could not be read ({why}), so claude was not signed out",
        "gh": f"the token gh holds could not be read ({why}), so gh was not signed out",
        "tailscaled": release.UNREAD.format(why=why, where=where),
        "tailscale status": release.UNREAD.format(why=why, where=where),
    }[at]
    if (at, fault) == ("tailscale status", "exit 1"):
        expected = release.DAEMON_DOWN.format(where=where)
    assert got == release.Released(part, expected, True)
    assert release.said([got]) == (f"Released - {part}: {expected}.", True)


@pytest.mark.parametrize("node", ["n/../../tailnet/-/keys", "n" + "x/" * 300])
def test_a_node_id_tailscale_does_not_give_is_never_sent(fake, stand, api, job, heard, monkeypatch, node):
    """Self.ID held to NODE_ID before anything is sent: the API never asked, the ID shown as JSON, cut at 200."""
    _signed_in(stand, monkeypatch, node=node)
    assert _released(("alpha",), job, {"tailscale_api_token": API_TOKEN}) == EXITS["done"], _ends(heard)
    said = _reports(heard)
    assert "is not one Tailscale gives (letters and digits), so Tailscale's API was not asked" in said, said
    assert node[:200] in said and (len(node) <= 200 or node[:201] not in said), said
    assert api.asked() == [] and api.deleted() == []


@pytest.mark.parametrize("half", [False, True])
def test_the_oauth_client_is_exchanged_here_and_half_of_one_is_said(fake, stand, api, job, heard, monkeypatch, half):
    """Under auto with no token, the OAuth client: exchanged for an access token and the device deleted; half of one
    sends nothing and says what is missing. Its secret never reaches the machine."""
    _signed_in(stand, monkeypatch)
    secrets = {"tailscale_oauth_client_secret": CLIENT_SECRET}
    if not half:
        secrets["tailscale_oauth_client_id"] = CLIENT_ID
    assert _released(("alpha",), job, secrets) == EXITS["done"], _ends(heard)
    said = _reports(heard)
    if half:
        assert "the OAuth client needs both tailscale_oauth_client_id and tailscale_oauth_client_secret" in said, said
        assert api.asked() == []
    else:
        assert "Tailscale: removed from your tailnet" in said and api.exchanged() == [CLIENT_ID], said
        assert api.deleted() == [NODE]
    _nowhere_holds(stand.root, CLIENT_SECRET)


def test_with_no_credential_or_a_control_server_the_device_is_left_and_where_said(
    fake, stand, api, job, heard, monkeypatch
):
    """tailscale_api_auth_method none: logged out, the device left to delete by hand, on the control server
    tailscale_login_server names; Tailscale's API never asked."""
    _signed_in(stand, monkeypatch)
    values = {"tailscale_api_auth_method": "none", "tailscale_login_server": "https://headscale.example"}
    assert _released(("alpha",), job, {"tailscale_api_token": API_TOKEN}, values) == EXITS["done"], _ends(heard)
    said = _reports(heard)
    assert (
        "Tailscale: logged out; its device stays in your tailnet until you delete it on your control server, or a VM"
        " built again under its name joins as alpha-1" in said
    ), said
    assert api.asked() == []


@pytest.mark.parametrize("save", [False, True])
def test_a_vm_whose_sudo_fails_is_saved_then_deleted_unreleased(
    fake, stand, api, job, heard, monkeypatch, tmp_path, save
):
    """sudo -n refused for want of a password, and the vault holds no vm_password (G41): with the save on the VM is
    saved, then deleted unreleased, said with the password as what is missing and with what stays; sudo is sent no
    password, nothing is paused or signed out, and Tailscale's API is never asked."""
    alpha = _signed_in(stand, monkeypatch, sudo_password="pw")
    given = {"save": True, "sessions": tmp_path / "saved", "most": 1024**3} if save else {}
    assert _released(("alpha",), job, {"tailscale_api_token": API_TOKEN}, **given) == EXITS["done"], _ends(heard)
    assert ALPHA not in fake.listed()
    said = _reports(heard)
    missing = (
        f"Not released - sudo on it failed (sudo on the machine asks {alpha.account} for a password, and the fleet's"
        " vault holds no vm_password to give it: aw vault vm_password puts it) - so"
    )
    assert missing in said and f"- so {LEFT}" in said, said
    assert ("Claude Code sessions: none on it to save." in said) == save, said
    assert "auth logout" not in _calls(alpha)["claude"] and api.asked() == []
    assert [(call["n"], call["S"]) for call in alpha.sudo_calls()] == [(True, False)]
    assert _systemctl(alpha) == []
    assert _next(heard)[-1].startswith(missing), _next(heard)
    _fed(heard, destroy.How(save=save, release=True))


def test_a_vm_whose_sudo_asks_is_paused_saved_released_as_root_and_deleted_the_password_on_standard_input_alone(
    fake, stand, api, job, heard, monkeypatch, tmp_path, seen
):
    """G41, from review 189's finding 3: with common_user_passwordless_sudo false and the vault's vm_password held,
    destroy's sudo step, Remote Control's pause and the release's root commands (tailscaled's start, tailscale status
    and logout) each reach root by sudo -S, the VM's one Password on standard input alone, once sudo -n was refused
    for want of it; the save stays the VM user's. Released from all three and deleted, nothing left; the password in
    no word or variable of any child, no file of the machines, no event, record or text log, in any form the run
    strikes."""
    alpha = _signed_in(stand, monkeypatch, sudo_password=PASSWORD)
    log = textlog.start(job, textlog.Logs(tmp_path / "logs"), "destroy", True)
    assert log is not None
    secrets = {"tailscale_api_token": API_TOKEN, "github_token": GH_TOKEN}
    saving = {"save": True, "sessions": tmp_path / "saved", "most": 1024**3}
    assert _released(("alpha",), job, secrets, password=PASSWORD, **saving) == EXITS["done"], _ends(heard)
    textlog.finish(job)
    assert ALPHA not in fake.listed()
    said = _reports(heard)
    assert (
        f"{RELEASED}; GitHub: gh signed out (github_token is every VM's, so it is not revoked); Tailscale: removed from"
        " your tailnet." in said
    ), said
    assert "Claude Code sessions: none on it to save." in said and "sudo on it failed" not in said, said
    assert api.deleted() == [NODE] and _next(heard)[-1] == "", _next(heard)
    calls = _calls(alpha)
    assert ("start", "tailscaled", True) in _systemctl(alpha), _systemctl(alpha)
    assert "status --json" in calls["tailscale"] and "logout" in calls["tailscale"].splitlines(), calls
    assert ("stop", UNITS[0], True) in _systemctl(alpha) and ("stop", UNITS[1], True) in _systemctl(alpha)
    # Every root command: sudo -n refused, then sudo -S reading the one line, the password, and running it.
    sudo = _sudo(alpha)
    pairs = [(True, False, 0, "refused: a password is required"), (False, True, 1, "ran")]
    assert len(sudo) >= 10 and sudo == pairs * (len(sudo) // 2), sudo
    assert seen, "no child was seen"
    assert not [form for form in FORMS for argv, env in seen if form in " ".join(argv) + json.dumps(env)]
    assert any(each.reveal() == PASSWORD for each in job.redacted), job.redacted
    dumped = tmp_path / "events.json"
    dumped.write_text(json.dumps([[event.kind, event.text, dict(event.data)] for event in heard], default=str))
    assert searched_for(FORMS, dumped, job.folder, log.path, stand.root) == []
    _fed(heard, destroy.How(save=True, release=True))


def test_a_vm_whose_sudo_asks_kept_after_its_release_gets_remote_control_back_through_the_password(
    fake, stand, api, job, heard, monkeypatch
):
    """G41: released with the password, then its stop refused: the VM is kept running, so its units are started again
    as root, the resume reaching root by sudo -S as the pause did, and nothing said of a resume that failed."""
    alpha = _signed_in(stand, monkeypatch, sudo_password=PASSWORD)
    _pve(fake.base, "PUT", "fake/task-fail", type="qmstop", error="stop failed: the node is busy")
    secrets = {"tailscale_api_token": API_TOKEN}
    assert _released(("alpha",), job, secrets, password=PASSWORD) == EXITS["failed"], _ends(heard)
    assert ALPHA in fake.listed() and _status(fake, ALPHA) == "running"
    assert "auth logout" in _calls(alpha)["claude"] and api.deleted() == [NODE]
    assert _systemctl(alpha)[:2] == PAUSED_AND_BACK[:2] and _systemctl(alpha)[-2:] == PAUSED_AND_BACK[2:], _systemctl(
        alpha
    )
    assert NOT_RESUMED not in _reports(heard) and _remote_control_next(heard) == []
    sudo = _sudo(alpha)
    assert sudo[-2:] == [(True, False, 0, "refused: a password is required"), (False, True, 1, "ran")], sudo


def test_a_vm_whose_sudo_asks_none_is_released_by_sudo_n_alone_and_the_password_never_sent(
    fake, stand, api, job, heard, monkeypatch, tmp_path
):
    """G41: a vm_password held and a sudo that asks none: every root command goes by sudo -n alone, so the password
    is never sent, and the VM is released and deleted as without one."""
    alpha = _signed_in(stand, monkeypatch)
    secrets = {"tailscale_api_token": API_TOKEN}
    saving = {"save": True, "sessions": tmp_path / "saved", "most": 1024**3}
    assert _released(("alpha",), job, secrets, password=PASSWORD, **saving) == EXITS["done"], _ends(heard)
    assert ALPHA not in fake.listed() and api.deleted() == [NODE]
    assert "Tailscale: removed from your tailnet." in _reports(heard), _reports(heard)
    sudo = _sudo(alpha)
    assert len(sudo) >= 5 and set(sudo) == {(True, False, 0, "ran")}, sudo


def test_a_vm_whose_password_is_refused_first_leaves_another_vm_its_own_password_and_its_release(
    fake, stand, api, job, heard, monkeypatch
):
    """G41, review 208's P3: alpha, running, refuses the vault's vm_password, its refusal under way for the whole of
    its sudo step's wait; gamma, stopped, is started by the run and reaches its own sudo step meanwhile. Each VM has a
    Password of its own, settled by its own first send, so gamma's sudo takes it and gamma is released; one Password
    shared by the run would leave gamma waiting on alpha's refusal, sent none, and deleted unreleased."""
    alpha = _signed_in(stand, monkeypatch, sudo_password=OTHER)
    gamma = stand.on(GAMMA, "gamma", login=True, ts={"joined": "", "node-id": "nGAMMA3CNTRL"}, sudo_password=PASSWORD)
    (gamma.root_home / ".tailscale-fake").symlink_to(gamma.home / ".tailscale-fake")
    secrets = {"tailscale_api_token": API_TOKEN}
    assert _released(("alpha", "gamma"), job, secrets, password=PASSWORD) == EXITS["done"], _ends(heard)
    assert ALPHA not in fake.listed() and GAMMA not in fake.listed()
    asked, ran = (True, False, 0, "refused: a password is required"), (False, True, 1, "ran")
    # alpha's -S ended at sudo's asking again (card J22): one failure, and no end of its own logged.
    assert _sudo(alpha) == [asked] and alpha.failures() == ["wrong"], (_sudo(alpha), alpha.failures())
    found = _sudo(gamma)
    assert len(found) >= 10 and found == [asked, ran] * (len(found) // 2), found
    said = _reports(heard)
    assert said.count("sudo on the machine did not take") == 1, said
    assert "logout" in _calls(gamma)["tailscale"].splitlines(), _calls(gamma)


def test_with_destroy_release_off_the_vm_is_deleted_unreleased_and_said(fake, stand, api, job, heard, monkeypatch):
    """destroy_release false: nothing asked of the machine, the VM deleted, and what stays said and its NEXT STEPS."""
    alpha = _signed_in(stand, monkeypatch)
    assert _released(("alpha",), job, release=False) == EXITS["done"], _ends(heard)
    assert ALPHA not in fake.listed()
    off = f"Not released (destroy_release: false), so {LEFT} https://login.tailscale.com/admin/machines (or a VM built"
    assert off in _reports(heard), _reports(heard)
    assert _next(heard)[-1].startswith("Not released (destroy_release: false)") and "alpha-1" in _next(heard)[-1]
    assert _calls(alpha) == {"claude": "", "gh": "", "tailscale": ""} and api.asked() == []


def test_a_vm_whose_agent_is_silent_is_deleted_unreleased(fake, stand, job, heard) -> None:
    """A VM whose guest agent never answers is deleted, said unreleased with what stays."""
    _pve(fake.base, "PUT", "fake/agent-ready-after", polls=99)
    assert _released(("alpha",), job) == EXITS["done"] and ALPHA not in fake.listed()
    said = _reports(heard)
    assert f"Not released - it had no address to reach it at - so {LEFT}" in said, said


PAUSED_AND_BACK = [
    ("stop", UNITS[0], True),
    ("stop", UNITS[1], True),
    ("start", UNITS[1], True),
    ("start", UNITS[0], True),
]


@pytest.mark.parametrize(
    ("during", "save"), [("claude", False), ("github", False), ("tailscale", False), ("claude", True)]
)
def test_a_ctrl_c_during_each_release_step_keeps_the_vm_with_remote_control_started_again(
    fake, stand, api, job, heard, monkeypatch, tmp_path, during, save
):
    """The owner's word of 2026-11-30 (G14a, "Restart it"): a VM a Ctrl-C keeps during its release, paused by the
    save or by the release, gets Remote Control back, in reverse, as after a save that fails. Each step's work is made
    only when it runs, so none is left never awaited for Python to warn of on the person's terminal (G34's runs)."""
    alpha = _signed_in(stand, monkeypatch)
    kept: list = []

    async def held(*args: object, **kwargs: object) -> None:
        kept[0].cancelled.set()
        await asyncio.sleep(60)

    monkeypatch.setattr(release, during, held)
    given = {"save": True, "sessions": tmp_path / "saved", "most": 1024**3} if save else {}
    with warnings.catch_warnings(record=True) as warned:
        warnings.simplefilter("always")
        ended = _released(("alpha",), job, {"tailscale_api_token": API_TOKEN}, kept=kept, **given)
        gc.collect()
    assert ended == EXITS["cancelled"], _ends(heard)
    assert not [str(each.message) for each in warned if "never awaited" in str(each.message)]
    assert ALPHA in fake.listed() and _status(fake, ALPHA) == "running" and api.deleted() == []
    assert _systemctl(alpha) == PAUSED_AND_BACK, _systemctl(alpha)
    [(_, _, outcome)] = _ends(heard)
    assert outcome == "cancelled" and _remote_control_next(heard) == []
    _fed(heard, destroy.How(save=save, release=True))


def test_a_ctrl_c_during_the_release_s_pause_waits_for_it_and_starts_again_what_it_stopped(
    fake, stand, api, job, heard, monkeypatch
):
    """With the save off the release pauses Remote Control: a Ctrl-C there lets the pause end, so what it stopped is
    known and started again; nothing is released."""
    alpha = _signed_in(stand, monkeypatch)
    kept: list = []
    real = runner.run

    async def pausing(job, target, words, *rest, **kwargs):
        if destroy.PAUSE_UNITS in words:
            kept[0].cancelled.set()
        return await real(job, target, words, *rest, **kwargs)

    monkeypatch.setattr(runner, "run", pausing)
    assert _released(("alpha",), job, {"tailscale_api_token": API_TOKEN}, kept=kept) == EXITS["cancelled"]
    assert ALPHA in fake.listed() and _systemctl(alpha) == PAUSED_AND_BACK, _systemctl(alpha)
    assert _calls(alpha) == {"claude": "", "gh": "", "tailscale": ""} and api.asked() == []


def test_a_stop_that_fails_after_the_release_keeps_the_vm_with_remote_control_started_again(
    fake, stand, api, job, heard, monkeypatch
):
    """Released, then its stop refused: the VM is kept running, so its units are started again; claude stays signed
    out, and the path unit brings Remote Control back at its next sign-in."""
    alpha = _signed_in(stand, monkeypatch)
    _pve(fake.base, "PUT", "fake/task-fail", type="qmstop", error="stop failed: the node is busy")
    assert _released(("alpha",), job, {"tailscale_api_token": API_TOKEN}) == EXITS["failed"], _ends(heard)
    assert ALPHA in fake.listed() and _status(fake, ALPHA) == "running"
    assert "auth logout" in _calls(alpha)["claude"]
    assert _systemctl(alpha)[-2:] == PAUSED_AND_BACK[2:], _systemctl(alpha)


@pytest.mark.parametrize("fails", ["resume", "pause"])
def test_a_resume_that_fails_or_a_pause_cut_short_is_said_with_the_configure_that_starts_it(
    fake, stand, api, job, heard, monkeypatch, fails
):
    """Where Remote Control cannot be started again (systemctl refuses, or a pause still running RESUMED seconds after
    the Ctrl-C, what it stopped not known), it is said, with `aw deploy <name> --only configure` as its NEXT STEPS."""
    alpha = _signed_in(stand, monkeypatch)
    kept: list = []
    if fails == "resume":
        (alpha.bin / "systemctl").rename(alpha.bin / "systemctl-real")
        refusing = f'[ "$1" = start ] && {{ echo "Unit is masked." >&2; exit 1; }}\nexec "{alpha.bin}/systemctl-real"'
        _executable(alpha.bin / "systemctl", f'#!/bin/sh\n{refusing} "$@"\n')

        async def held(*args: object, **kwargs: object) -> None:
            kept[0].cancelled.set()
            await asyncio.sleep(60)

        monkeypatch.setattr(release, "github", held)
        why = "exit 1: Unit is masked"
    else:
        monkeypatch.setattr(destroy, "RESUMED", 0.5)
        real = runner.run

        async def pausing(job, target, words, *rest, **kwargs):
            if destroy.PAUSE_UNITS in words:
                kept[0].cancelled.set()
                await asyncio.sleep(60)
            return await real(job, target, words, *rest, **kwargs)

        monkeypatch.setattr(runner, "run", pausing)
        why = "its pause outlasted the run's stop by 0.5 s, so what it stopped is not known"
    assert _released(("alpha",), job, {"tailscale_api_token": API_TOKEN}, kept=kept) == EXITS["cancelled"]
    assert ALPHA in fake.listed()
    said = _reports(heard)
    sentence = "Could not start Remote Control again on alpha, paused by this run for the save or the release"
    assert f"{sentence} ({why}" in said, said
    assert "): run aw deploy alpha --only configure to start it." in said, said
    assert _remote_control_next(heard) == ["aw deploy alpha --only configure"], _remote_control_next(heard)


NOT_RESUMED = "Could not start Remote Control again on alpha, paused by this run for the save or the release"
CONFIGURE = "aw deploy alpha --only configure"


def _units_started(made: Machine) -> list[tuple[str, str, bool]]:
    return [each for each in _systemctl(made) if each[0] == "start" and each[1] in UNITS]


@pytest.mark.parametrize("during", ["resume", "pause's wait", "pause"])
def test_a_body_ended_at_once_during_the_resume_or_the_pause_says_remote_control_was_not_started_again(
    fake, stand, api, job, heard, monkeypatch, during
):
    """Review 169's high: the run ended at once (a second Ctrl-C, a signal, the grace's end) while the resume runs, or
    while the pause runs or is waited for after the Ctrl-C, can leave Remote Control stopped on a running VM it keeps:
    said, with the configure that starts it as its NEXT STEPS line."""
    alpha = _signed_in(stand, monkeypatch)
    kept: list = []
    real = runner.run

    async def held(*args: object, **kwargs: object) -> None:
        kept[0].cancelled.set()
        await asyncio.sleep(60)

    async def ending(job, target, words, *rest, **kwargs):
        if during == "resume" and destroy.RESUME_UNITS in words:
            kept[1].cancel()
            await asyncio.sleep(60)
        if during != "resume" and destroy.PAUSE_UNITS in words:
            if during == "pause's wait":
                kept[0].cancelled.set()
                asyncio.get_running_loop().call_later(0.3, kept[1].cancel)
            else:
                kept[1].cancel()
            await asyncio.sleep(60)
        return await real(job, target, words, *rest, **kwargs)

    monkeypatch.setattr(release, "github", held)
    monkeypatch.setattr(runner, "run", ending)
    assert _released(("alpha",), job, {"tailscale_api_token": API_TOKEN}, kept=kept) == "cancelled at once"
    assert ALPHA in fake.listed() and _units_started(alpha) == []
    said = _reports(heard)
    assert f"{NOT_RESUMED} ({destroy.ENDED}): run {CONFIGURE} to start it." in said, said
    assert _remote_control_next(heard) == [CONFIGURE], _remote_control_next(heard)


def test_a_body_ended_at_once_after_the_pause_starts_remote_control_again(fake, stand, api, job, heard, monkeypatch):
    """A body the run ends at once with no Ctrl-C before it, during a release step: within the SETTLE seconds it is
    given, Remote Control is started again on the VM it keeps."""
    alpha = _signed_in(stand, monkeypatch)
    kept: list = []

    async def held(*args: object, **kwargs: object) -> None:
        kept[1].cancel()
        await asyncio.sleep(60)

    monkeypatch.setattr(release, "github", held)
    assert _released(("alpha",), job, {"tailscale_api_token": API_TOKEN}, kept=kept) == "cancelled at once"
    assert ALPHA in fake.listed() and _systemctl(alpha) == PAUSED_AND_BACK, _systemctl(alpha)
    assert _remote_control_next(heard) == []


def test_a_deletion_that_fails_after_the_stop_starts_nothing_again(fake, stand, api, job, heard, monkeypatch):
    """Released and stopped, then its deletion refused: the VM is kept, stopped, so its units come back at its next
    boot and none is started now."""
    alpha = _signed_in(stand, monkeypatch)
    _pve(fake.base, "PUT", "fake/task-fail", type="qmdestroy", error="delete failed: the storage is busy")
    assert _released(("alpha",), job, {"tailscale_api_token": API_TOKEN}) == EXITS["failed"], _ends(heard)
    assert ALPHA in fake.listed() and _status(fake, ALPHA) == "stopped"
    assert "auth logout" in _calls(alpha)["claude"]
    assert ("stop", UNITS[1], True) in _systemctl(alpha) and _units_started(alpha) == [], _systemctl(alpha)


def test_a_ctrl_c_during_the_stop_after_the_release_starts_nothing_again(fake, stand, api, job, heard, monkeypatch):
    """Review 169: the stop sent and left unfollowed at the Ctrl-C, the VM is being stopped: no resume is sent to
    it, and no configure is asked for."""
    alpha = _signed_in(stand, monkeypatch)
    real = destroy._stop

    async def stopping(ctx, *args: object):
        ctx.cancelled.set()
        ctx.stopping.set()
        return await real(ctx, *args)

    monkeypatch.setattr(destroy, "_stop", stopping)
    _pve(fake.base, "PUT", "fake/task-polls", polls=10**6)
    written = len(fake.writes())
    assert _released(("alpha",), job, {"tailscale_api_token": API_TOKEN}) == EXITS["cancelled"], _ends(heard)
    assert ALPHA in fake.listed() and _units_started(alpha) == [], _systemctl(alpha)
    assert [entry["path"].rpartition("/")[2] for entry in fake.writes(written) if entry["method"] == "POST"] == ["stop"]
    assert _remote_control_next(heard) == []


@pytest.mark.parametrize("lost", ["its deadline", "a poll", "its request"])
def test_a_stop_after_the_release_whose_end_is_not_known_is_never_followed_by_a_resume_but_said(
    fake, stand, api, job, heard, monkeypatch, lost
):
    """Review 171's medium (probe E): the stop sent and its end not read (its task past its deadline, a poll that
    failed, or the stop's request answered by none): the VM may be stopped, so nothing is started again on it; said,
    with the configure."""
    alpha = _signed_in(stand, monkeypatch)
    real_call = destroy._call

    async def calling(function, *args, **kwargs):
        done = await real_call(function, *args, **kwargs)
        named = getattr(function, "__name__", "")
        if named == "follow" and lost != "its request":
            raise TaskTimedOut(args[0], 600.0) if lost == "its deadline" else TransportError("the poll was refused")
        if named == "stop" and lost == "its request":
            raise Unknown("the stop was sent and no answer came")
        return done

    monkeypatch.setattr(destroy, "_call", calling)
    assert _released(("alpha",), job, {"tailscale_api_token": API_TOKEN}) == EXITS["failed"], _ends(heard)
    assert ALPHA in fake.listed() and "auth logout" in _calls(alpha)["claude"]
    assert _units_started(alpha) == [], _systemctl(alpha)
    said = _reports(heard)
    assert f"{NOT_RESUMED} ({destroy.STOP_UNKNOWN}): run {CONFIGURE} to start it." in said, said
    assert _remote_control_next(heard) == [CONFIGURE], _remote_control_next(heard)


def test_a_body_ended_once_its_pause_has_ended_starts_again_what_the_pause_stopped(
    fake, stand, api, job, heard, monkeypatch
):
    """Review 174's low: the run ended at once after the pause's work had ended, before the release read it: what it
    stopped is known, so it is started again, and nothing said."""
    alpha = _signed_in(stand, monkeypatch)
    kept: list = []
    pausing: list = []
    real = runner.run
    real_raced = destroy._raced

    async def pause(job, target, words, *rest, **kwargs):
        if destroy.PAUSE_UNITS in words:
            pausing.append(True)
        return await real(job, target, words, *rest, **kwargs)

    async def raced(ctx, work, what):
        work = asyncio.ensure_future(work)
        await asyncio.wait({work})
        if pausing:
            pausing.clear()
            kept[1].cancel()
            await asyncio.sleep(60)
        return await real_raced(ctx, work, what)

    monkeypatch.setattr(runner, "run", pause)
    monkeypatch.setattr(destroy, "_raced", raced)
    assert _released(("alpha",), job, {"tailscale_api_token": API_TOKEN}, kept=kept) == "cancelled at once"
    assert ALPHA in fake.listed() and _systemctl(alpha) == PAUSED_AND_BACK, _systemctl(alpha)
    assert NOT_RESUMED not in _reports(heard) and _remote_control_next(heard) == []
