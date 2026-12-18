"""The access script init runs on a Proxmox host as root (lib/claude_vm/engine/access.py's as_script, around
lib/claude_vm/pve/script.py's fixed text; §16.4): rendered, then run as `sh -s` under
/bin/sh, itself on standard input as root SSH hands it over, against the stand-in pveum and pvesh
(tests/molecule/fake_pve_cli.py), never a real host.

A fresh host gets every object of E1's list and the token's secret alone on standard output; a second run changes
nothing and prints no secret; a role an older version made gets what it lacks and loses nothing; and what the script
decides is what `plan` decides of the same host: its dry run prints one line for each step of `plan(objects(host),
found)`, quoted as shlex quotes them, and says each of `plan`'s sentences, over every state and option set here. It runs
only as root, on Proxmox VE 9 or later; refuses root@pam, a value of the wrong form before any pveum or pvesh, an option
it does not have (today's --move and --template among them), a pool another fleet marked or whose mark cannot be read,
and a token made without privilege separation (its sentence naming init's line for the host the script was rendered
for), each leaving the host byte for byte as it was; says each grant of the engine's roles to its user or token that its
settings do not make with the line that removes it, and removes none; takes a pool with no mark only given `--pool
<name> --take-unmarked`, its comment kept and the mark added at its end. It reads every answer as JSON through Perl, so
a pool's comment is read as fleet/mark.py reads it, held by a corpus of comments. Card E8: the token's comment carries
the fleet's mark as the pool's does, and a token whose comment carries another mark (the same corpus) is refused as
`check` refuses it, naming `--token-id`, one with none taken as it is; `--regenerate` makes this fleet's token's secret
again, the one change to a token that is there, and refuses one whose comment carries no mark; and two fleets on one
host share the user, each token's rights its own pool's alone, a token made without separation refused. A person's
own template is looked up by its name, its network cards' bridges from its configuration, which the stand-in does not
read: a pvesh of this file's own, first on PATH, answers that one read and hands every other to the stand-in.

The rule with a test of its own (V2-9): no file of the checkout holds a rendering of the list, found by its header.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shlex
import subprocess
from pathlib import Path

import pytest
from harness import _pve_cli, _pve_cli_calls, _pve_cli_state, _pve_cli_writes, _text, repo_texts

from claude_vm.engine import access
from claude_vm.fleet import mark, record
from claude_vm.schema import printer
from claude_vm.schema.words import PLACEHOLDER

FLEET = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
OTHER = "0d6c9b1e-2f3a-4b5c-8d7e-6f5a4b3c2d1e"
CONTROLLER = "a1b2c3d4-e5f6-4a7b-9c8d-0e1f2a3b4c5d"
MARK = mark.Mark(FLEET, mark.NONE).line
SECRET = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
TOKEN_ID = f"{access.USER}!{access.TOKEN}"
# A note of the person's own in a pool's comment.
NOTE = "the dev VMs, ask Sam"
TEMPLATE = 9500
# Privileges beyond the engine's, each one the stand-in knows.
WIDER = ["Datastore.Allocate", "Sys.Modify"]
# The rendered header, which names the node and the fleet it was rendered for, after init's line as the printer
# writes it, the program as it was started.
HEADER = re.compile(
    r"rendered by .{1,200}? init(?: --host [A-Za-z0-9-]+)? for node [A-Za-z0-9-]+ of fleet"
    r" [0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
    re.I,
)


def _host(**changes: object) -> access.Host:
    values: dict[str, object] = {"fleet": FLEET, "node": "pve", "storage": "local-lvm", "bridges": ("vmbr0",)}
    return access.Host(**{**values, **changes})  # type: ignore[arg-type]


def _install(tmp_path: Path, state: dict | None = None, config: dict | None = None) -> Path:
    """The stand-ins in tmp_path/pve, made with state on the first call; with config, a pvesh of this file's own in
    tmp_path/front, which answers a guest's configuration with it and hands every other call to the stand-in's."""
    host = tmp_path / "pve"
    if not (host / "pve-state.json").exists():
        _pve_cli(host, {"next_secret": SECRET} | (state or {}))
    if config is not None and not (tmp_path / "front").exists():
        front = tmp_path / "front"
        front.mkdir()
        (front / "config.json").write_text(json.dumps(config))
        pvesh = front / "pvesh"
        pvesh.write_text(
            "#!/bin/sh\n"
            'case "$1 $2 $3 $4" in "get /nodes/"*"/qemu/"*"/config --output-format json")\n'
            f"  printf '%s\\n' \"$*\" >> {shlex.quote(str(front / 'asked.log'))}\n"
            f"  cat {shlex.quote(str(front / 'config.json'))}\n  exit 0 ;;\nesac\n"
            f'exec {shlex.quote(str(host / "pvesh"))} "$@"\n'
        )
        pvesh.chmod(0o755)
    return host


def _run(
    tmp_path: Path,
    *args: str,
    state: dict | None = None,
    host: access.Host | None = None,
    custom: str = "",
    config: dict | None = None,
    host_flag: str = "",
) -> subprocess.CompletedProcess:
    """The script rendered for host (the default one) and host_flag, run as `sh -s -- args` with itself on stdin, the
    stand-ins in tmp_path - made with state on the first call - first on PATH."""
    pve = _install(tmp_path, state, config)
    path = [*([str(tmp_path / "front")] if (tmp_path / "front").exists() else []), str(pve), "/usr/bin", "/bin"]
    return subprocess.run(
        ["/bin/sh", "-s", "--", *args],
        input=access.as_script(host or _host(), custom, host_flag=host_flag),
        env={"PATH": os.pathsep.join(path), "LC_ALL": "C"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def _state(tmp_path: Path) -> dict:
    return _pve_cli_state(tmp_path / "pve")


def _state_bytes(tmp_path: Path) -> bytes:
    return (tmp_path / "pve" / "pve-state.json").read_bytes()


def _writes(tmp_path: Path) -> list[str]:
    return _pve_cli_writes(tmp_path / "pve")


def _found(state: dict) -> access.Found:
    """What the stand-in's host holds, as access.Found holds it."""
    return access.Found(
        pools={name: pool.get("comment", "") for name, pool in state.get("pools", {}).items()},
        roles=state["roles"],
        users=list(state["users"]),
        tokens={full_id: bool(token["privsep"]) for full_id, token in state["tokens"].items()},
        grants=[access.Grant(a["path"], a["roleid"], a["ugid"], bool(a["propagate"])) for a in state["acls"]],
        token_comments={full_id: token.get("comment", "") for full_id, token in state["tokens"].items()},
    )


def _argv(step: access.Step) -> list[str]:
    """The command the script runs for one step of plan's."""
    obj = step.object
    match obj:
        case access.Pool():
            return ["pveum", "pool", "add", obj.name, "--comment", obj.comment]
        case access.Role() if step.append:
            return ["pveum", "role", "modify", obj.name, "--append", "1", "--privs", ",".join(step.append)]
        case access.Role():
            return ["pveum", "role", "add", obj.name, "--privs", ",".join(obj.privileges)]
        case access.User():
            return ["pveum", "user", "add", obj.name, "--comment", obj.comment]
        case access.Token():
            words = ["--privsep", "1", "--comment", obj.comment, "--output-format", "json"]
            return ["pveum", "user", "token", "add", obj.user, obj.name, *words]
        case access.Grant():
            kind = "--tokens" if "!" in obj.subject else "--users"
            return ["pveum", "acl", "modify", obj.path, kind, obj.subject, "--roles", obj.role]
    raise AssertionError(obj)


def _planned(host: access.Host, state: dict, host_flag: str = "") -> access.Plan:
    return access.plan(access.objects(host), _found(state), host_flag=host_flag)


def _lines(planned: access.Plan) -> list[str]:
    return [shlex.join(_argv(step)) for step in planned.steps]


def _said(stderr: str) -> list[str]:
    """What the script said of a role that holds more than its own."""
    return [line for line in stderr.splitlines() if line.startswith("The role ")]


def _engine_role(*left_out: str, more: tuple[str, ...] = ()) -> list[str]:
    return [*(each for each in access.engine_privileges() if each not in left_out), *more]


def _acl(path: str, role: str, subject: str, propagate: int = 1) -> dict:
    kind = "token" if "!" in subject else "user"
    return {"path": path, "ugid": subject, "roleid": role, "propagate": propagate, "type": kind}


def _set_up(host: access.Host) -> dict:
    """The stand-in's state of a host the script set up for host: every object of its list there."""
    listed = access.objects(host)
    roles = {each.name: list(each.privileges) for each in listed if isinstance(each, access.Role)}
    acls = [_acl(each.path, each.role, each.subject) for each in listed if isinstance(each, access.Grant)]
    return {
        "pools": {host.pool: {"comment": MARK}},
        "roles": roles,
        "users": {"root@pam": {}, host.user: {"comment": access.COMMENT}},
        "tokens": {f"{host.user}!{host.token}": {"privsep": 1, "secret": SECRET, "comment": MARK}},
        "acls": acls,
    }


# Grants of the engine's roles a run with the default settings does not make, each with whether it is said: to its user
# or token on a path the list leaves out (a template no longer named, a storage given before, one twice), and to
# another user, of another role, or on a path of no form Proxmox writes, none of them said.
NOT_MADE = [
    (_acl(f"/vms/{TEMPLATE}", access.CLONE_ROLE, access.USER), True),
    (_acl(f"/vms/{TEMPLATE}", access.CLONE_ROLE, TOKEN_ID), True),
    (_acl("/storage/old", access.ROLE, TOKEN_ID), True),
    (_acl("/storage/old", access.ROLE, TOKEN_ID, 0), True),
    (_acl("/storage/old", access.ROLE, "someone@pve"), False),
    (_acl("/vms", "PVEAuditor", access.USER), False),
    (_acl("/storage/old store", access.ROLE, access.USER), False),
]
NOT_MADE_THERE = {**_set_up(_host()), "acls": [*_set_up(_host())["acls"], *(acl for acl, _ in NOT_MADE)]}

GUEST = {"vmid": TEMPLATE, "name": "my-template", "template": 1, "pool": ""}
CONFIG = {"net0": "virtio=BC:24:11:00:00:01,bridge=vmbr1,firewall=1", "net1": "virtio=BC:24:11:00:00:02,bridge=vmbr0"}
TWO_BRIDGES = {"bridges": ["vmbr0", "vmbr1"]}

# Each host the script is held to plan over: the stand-in's state, the script's options, the Host those options and
# that state make (the template's ID and its bridges, as the script looks them up), and what proxmox_template_custom
# names. The token's ID is the engine's.
HELD = {
    "a fresh host": ({}, (), {}, ""),
    "under pool": ({}, ("--audit-scope", "pool"), {"audit_scope": "pool"}, ""),
    "another pool, user, token, storage and bridge": (
        {
            "storages": [{"storage": "fast", "type": "zfspool", "content": "images"}],
            "bridges": ["vmbr0", "vmbr1"],
        },
        ("--pool", "dev-vms", "--user", "automation@pve", "--token", "automation", "--storage", "fast"),
        {"pool": "dev-vms", "user": "automation@pve", "token": "automation", "storage": "fast"},
        "",
    ),
    "a bridge of its own": (TWO_BRIDGES, ("--bridge", "vmbr1"), {"bridges": ("vmbr1",)}, ""),
    "made by an older version": (
        {
            "pools": {access.POOL: {"comment": f"{NOTE} {MARK}"}},
            "roles": {access.ROLE: _engine_role("Sys.Audit", "VM.GuestAgent.Audit")},
            "users": {"root@pam": {}, access.USER: {"comment": "agent-warehouse"}},
            "acls": [_acl(f"/pool/{access.POOL}", access.ROLE, access.USER)],
        },
        (),
        {},
        "",
    ),
    "a grant that does not propagate": (
        {
            "users": {"root@pam": {}, access.USER: {}},
            "roles": {access.ROLE: _engine_role()},
            "acls": [_acl("/storage/local-lvm", access.ROLE, access.USER, 0)],
        },
        (),
        {},
        "",
    ),
    "the engine's role holding more": ({"roles": {access.ROLE: _engine_role(more=tuple(WIDER))}}, (), {}, ""),
    "the audit role holding more, granted already": (
        {
            "users": {"root@pam": {}, access.USER: {}},
            "roles": {access.AUDIT_ROLE: ["VM.Audit", "VM.Console"]},
            "acls": [_acl("/vms", access.AUDIT_ROLE, access.USER)],
        },
        (),
        {},
        "",
    ),
    "the audit role lacking one and holding more": ({"roles": {access.AUDIT_ROLE: ["VM.Console"]}}, (), {}, ""),
    "--no-token, the token there, its comment the fleet's mark": (
        {
            "users": {"root@pam": {}, access.USER: {}},
            "tokens": {TOKEN_ID: {"privsep": 1, "secret": SECRET, "comment": f"{NOTE} {MARK}"}},
        },
        ("--no-token",),
        {},
        "",
    ),
    "--no-token, the token there and nothing else": (
        {
            "users": {"root@pam": {}, access.USER: {}},
            "tokens": {TOKEN_ID: {"privsep": 1, "secret": SECRET}},
        },
        ("--no-token",),
        {},
        "",
    ),
    "a template of the person's own": (
        {**TWO_BRIDGES, "guests": [GUEST]},
        (),
        {"bridges": ("vmbr0", "vmbr1"), "custom_template": TEMPLATE},
        "my-template",
    ),
    "a template of the person's own, its clone role holding more": (
        {**TWO_BRIDGES, "guests": [GUEST], "roles": {access.CLONE_ROLE: ["VM.Audit", "VM.Clone", "VM.Console"]}},
        ("--audit-scope", "pool"),
        {"bridges": ("vmbr0", "vmbr1"), "custom_template": TEMPLATE, "audit_scope": "pool"},
        "my-template",
    ),
    "set up under node, then run under pool": (
        _set_up(_host()),
        ("--audit-scope", "pool"),
        {"audit_scope": "pool"},
        "",
    ),
    "grants of the engine's roles these settings do not make": (NOT_MADE_THERE, (), {}, ""),
    "a template of the person's own in the pool": (
        {**TWO_BRIDGES, "guests": [GUEST | {"pool": access.POOL}]},
        (),
        {"bridges": ("vmbr0", "vmbr1")},
        "my-template",
    ),
}


@pytest.mark.parametrize(("state", "args", "values", "custom"), HELD.values(), ids=HELD)
def test_what_the_script_does_is_what_plan_decides_of_the_same_host(tmp_path, state, args, values, custom) -> None:
    config = CONFIG if custom else None
    _install(tmp_path, state, config)
    before = _state(tmp_path)
    host = _host(**values)
    planned = _planned(host, before)
    lines = _lines(planned)

    dry = _run(tmp_path, *args, "--dry-run", custom=custom, config=config)
    assert dry.returncode == 0, dry.stderr
    assert dry.stdout.splitlines() == lines
    assert _said(dry.stderr) == list(planned.said)
    assert _writes(tmp_path) == []

    made = _run(tmp_path, *args, custom=custom, config=config)
    assert made.returncode == 0, made.stderr
    assert [line[2:] for line in made.stderr.splitlines() if line.startswith("+ ")] == lines
    assert _writes(tmp_path) == [" ".join(_argv(step)) for step in planned.steps]
    assert _said(made.stderr) == list(planned.said)
    token_made = any(isinstance(step.object, access.Token) for step in planned.steps)
    assert made.stdout == (SECRET + "\n" if token_made else "")
    # Made, the host is what the list says: nothing is left to make.
    assert _planned(host, _state(tmp_path)).steps == ()
    again = _run(tmp_path, *args, "--dry-run", custom=custom, config=config)
    assert (again.returncode, again.stdout) == (0, ""), again.stderr
    if custom:
        assert set(_text(tmp_path / "front" / "asked.log").splitlines()) == {
            f"get /nodes/pve/qemu/{TEMPLATE}/config --output-format json"
        }


# --------------------------------------------------------------- a fresh host ---
def test_a_fresh_host_gets_every_object_and_the_secret_alone_on_stdout(tmp_path: Path) -> None:
    result = _run(tmp_path)
    assert result.returncode == 0, result.stderr
    assert result.stdout == SECRET + "\n"
    assert SECRET not in result.stderr
    state = _state(tmp_path)
    assert state["pools"] == {access.POOL: {"comment": MARK}}
    assert state["roles"][access.ROLE] == list(access.engine_privileges())
    assert state["roles"][access.AUDIT_ROLE] == ["VM.Audit"]
    assert state["users"][access.USER] == {"comment": access.COMMENT}
    # The token's comment is the fleet's mark, as the pool's is (card E8); the user's, which fleets share, is not.
    assert state["tokens"][TOKEN_ID] == {"privsep": 1, "secret": SECRET, "comment": MARK}
    paths = [f"/pool/{access.POOL}", "/storage/local-lvm", "/sdn/zones/localnetwork/vmbr0", "/nodes/pve"]
    wanted = [*((path, access.ROLE) for path in paths), ("/vms", access.AUDIT_ROLE)]
    for subject, kind in ((access.USER, "user"), (TOKEN_ID, "token")):
        held = [(a["path"], a["roleid"]) for a in state["acls"] if a["ugid"] == subject]
        assert held == wanted
        assert {(a["type"], a["propagate"]) for a in state["acls"] if a["ugid"] == subject} == {(kind, 1)}
    # The user's grants before the token, the token's after it: an ACL entry names only a token that exists.
    writes = _writes(tmp_path)
    token = next(index for index, line in enumerate(writes) if line.startswith("pveum user token add"))
    assert all("--users" in line for line in writes if line.startswith("pveum acl") and writes.index(line) < token)
    assert all("--tokens" in line for line in writes[token + 1 :])
    assert len(writes) == 15


def test_a_second_run_changes_nothing_and_prints_no_secret(tmp_path: Path) -> None:
    assert _run(tmp_path).returncode == 0
    before = _state_bytes(tmp_path)
    for args in ((), ("--dry-run",)):
        result = _run(tmp_path, *args)
        assert (result.returncode, result.stdout) == (0, ""), result.stderr
        assert "Nothing to do: the access is set up." in result.stderr
        assert f"The token '{TOKEN_ID}' is there" in result.stderr
        assert "pveum user token delete agent-warehouse@pve aw deletes it" in result.stderr
    assert _state_bytes(tmp_path) == before


@pytest.mark.parametrize("more", [(), tuple(WIDER)], ids=["lacking", "lacking, and holding more"])
def test_a_role_an_older_version_made_gets_what_it_lacks_and_loses_nothing(tmp_path: Path, more) -> None:
    older = _engine_role("Sys.Audit", "VM.Clone", more=more)
    result = _run(tmp_path, state={"roles": {access.ROLE: older}})
    assert result.returncode == 0, result.stderr
    assert _state(tmp_path)["roles"][access.ROLE] == [*older, "Sys.Audit", "VM.Clone"]
    assert "pveum role modify AgentWarehouse --append 1 --privs Sys.Audit,VM.Clone" in _writes(tmp_path)
    assert bool(_said(result.stderr)) == bool(more)


# ------------------------------------------------------------ nothing changed ---
def test_no_token_with_no_token_there_leaves_the_host_as_it_is(tmp_path: Path) -> None:
    _install(tmp_path)
    before = _state_bytes(tmp_path)
    for args in (("--no-token",), ("--no-token", "--dry-run")):
        result = _run(tmp_path, *args)
        assert (result.returncode, result.stdout) == (1, ""), result.stderr
        assert f"--no-token, and the token '{TOKEN_ID}' is not on this host" in result.stderr
    assert _state_bytes(tmp_path) == before
    assert _writes(tmp_path) == []


def test_the_dry_run_and_the_list_write_nothing(tmp_path: Path) -> None:
    dry = _run(tmp_path, "--dry-run", state=TWO_BRIDGES)
    assert dry.returncode == 0, dry.stderr
    # One line an object of the list: two roles, the pool, the user, the token and ten grants.
    assert len(dry.stdout.splitlines()) == len(access.objects(_host())) == 15
    assert "the token's line prints JSON whose \"value\" is the token's secret" in dry.stderr
    listed = _run(tmp_path, "--list")
    assert (listed.returncode, listed.stdout) == (0, "storage local-lvm\nbridge vmbr0\nbridge vmbr1\n"), listed.stderr
    assert _writes(tmp_path) == []


# The fake's local, given import beside iso (card E17's storage for the image and the seed).
TAKES_BOTH = {
    "storages": [
        {"storage": "local-lvm", "type": "lvmthin", "content": "images"},
        {"storage": "local", "type": "dir", "content": "iso,import"},
    ]
}


@pytest.mark.parametrize(
    ("files", "state", "said"),
    [
        ("local", TAKES_BOTH, ""),
        ("local-lvm", TAKES_BOTH, "storage local-lvm is the one for VM disks, and the base template's image and"),
        ("local", None, "storage local does not take import on node pve: an administrator adds it, pvesm set local"),
    ],
    ids=["takes both", "the disks' storage", "no import"],
)
def test_the_seed_route_s_storage_is_one_the_node_lists_for_iso_and_import(tmp_path, files, state, said) -> None:
    """Review 479, 3: --files is checked as root against the node, as --storage is, before anything is written."""
    run = _run(tmp_path, "--dry-run", "--files", files, state=state)
    assert (run.returncode, said in run.stderr) == ((1, True) if said else (0, True)), run.stderr
    assert (access.SEED_ROLE in run.stdout) == (not said) and _writes(tmp_path) == []


def test_a_seed_route_s_storage_the_node_lacks_is_told_so_with_those_that_take_both(tmp_path: Path) -> None:
    """Review 485, 5: never pvesm set for a storage that is not there."""
    result = _refused(tmp_path, "--dry-run", "--files", "nas", state=TAKES_BOTH)
    said = "storage nas is not on node pve, or takes neither iso nor import there: name one that takes both, local"
    assert said in result.stderr and "pvesm" not in result.stderr, result.stderr


def test_every_printed_token_id_is_quoted_and_the_token_s_line_asks_for_json(tmp_path: Path) -> None:
    lines = _run(tmp_path, "--dry-run").stdout.splitlines()
    named = [line for line in lines if "!" in line]
    assert len(named) == 5 and all(f"'{TOKEN_ID}'" in line for line in named)
    (token,) = [line for line in lines if line.startswith("pveum user token add")]
    assert token.endswith(f"--privsep 1 --comment {shlex.quote(MARK)} --output-format json")


def test_under_pool_nothing_is_granted_on_the_guests_outside_it(tmp_path: Path) -> None:
    result = _run(tmp_path, "--audit-scope", "pool")
    assert result.returncode == 0, result.stderr
    state = _state(tmp_path)
    assert not [a for a in state["acls"] if a["path"] == "/vms" or a["path"].startswith("/vms/")]
    assert access.AUDIT_ROLE not in state["roles"]


def test_a_grant_that_fails_after_the_token_says_its_delete_line_and_prints_no_secret(tmp_path: Path) -> None:
    result = _run(tmp_path, state={"fail": "/vms --tokens"})
    assert (result.returncode, result.stdout) == (1, ""), result.stderr
    assert SECRET not in result.stderr
    assert "after the token was made: it is there with its secret unsaid" in result.stderr
    assert "As root here, pveum user token delete agent-warehouse@pve aw deletes it" in result.stderr
    # Deleted as said, a run again makes it anew.
    pve = tmp_path / "pve"
    subprocess.run([str(pve / "pveum"), "user", "token", "delete", access.USER, access.TOKEN], check=True)
    state = _state(tmp_path) | {"fail": "", "next_secret": OTHER}
    (pve / "pve-state.json").write_text(json.dumps(state))
    again = _run(tmp_path)
    assert (again.returncode, again.stdout) == (0, OTHER + "\n"), again.stderr


# ----------------------------------------------------------------- refusals ---
def _refused(tmp_path: Path, *args: str, state: dict | None = None, **run: object) -> subprocess.CompletedProcess:
    """A run that must change nothing: refused, nothing on stdout, the host byte for byte as it was."""
    _install(tmp_path, state)
    before = _state_bytes(tmp_path)
    result = _run(tmp_path, *args, **run)  # type: ignore[arg-type]
    assert (result.returncode, result.stdout) == (1, ""), result.stderr
    assert _state_bytes(tmp_path) == before
    assert _writes(tmp_path) == []
    return result


def test_it_runs_only_as_root(tmp_path: Path) -> None:
    result = _refused(tmp_path, state={"uid": 1000})
    assert "run it as root, on the Proxmox host" in result.stderr
    assert [call[0] for call in _pve_cli_calls(tmp_path / "pve")] == ["id"]


def test_a_host_below_proxmox_ve_9_is_refused_by_name(tmp_path: Path) -> None:
    result = _refused(tmp_path, state={"version": "8.2.4"})
    assert "this is Proxmox VE 8, and the engine needs Proxmox VE 9 or later" in result.stderr


@pytest.mark.parametrize(
    ("args", "option"),
    [
        (("--pool", "fleet/dev"), "--pool"),
        (("--pool", "1fleet"), "--pool"),
        (("--pool", "dev vms"), "--pool"),
        (("--pool", "dev:vms"), "--pool"),
        (("--user", "automation"), "--user"),
        (("--user", "a" * (access.USER_MOST - 3) + "@pve"), "--user"),
        (("--token", "7"), "--token"),
        (("--token", "a!b"), "--token"),
        (("--storage", "local\nlvm"), "--storage"),
        (("--storage", "loſal"), "--storage"),
        (("--bridge", "vmbr0;id"), "--bridge"),
        (("--audit-scope", "node pool"), "--audit-scope"),
    ],
)
def test_a_value_of_the_wrong_form_is_refused_before_any_pveum_and_never_said_back(tmp_path, args, option) -> None:
    result = _refused(tmp_path, *args)
    assert result.stderr.startswith("error: ") and result.stderr.rstrip().endswith(f"({option})")
    assert args[1] not in result.stderr
    assert _pve_cli_calls(tmp_path / "pve") == []


def test_root_at_pam_is_refused_as_the_token_s_user(tmp_path: Path) -> None:
    result = _refused(tmp_path, "--user", "root@pam")
    assert "never root@pam, which holds every privilege (--user)" in result.stderr
    assert _pve_cli_calls(tmp_path / "pve") == []


@pytest.mark.parametrize("words", [("--move", "dev"), ("--template", "9000"), ("--token-secret",), ("extra",)])
def test_an_option_the_script_does_not_have_is_refused(tmp_path: Path, words) -> None:
    result = _refused(tmp_path, *words)
    assert "the options are at the top of this script" in result.stderr
    assert _pve_cli_calls(tmp_path / "pve") == []


@pytest.mark.parametrize("host_flag", ["", "nuc"], ids=["one host", "a further host"])
def test_a_token_made_without_privilege_separation_is_refused_with_plan_s_sentence(tmp_path, host_flag) -> None:
    state = {"users": {"root@pam": {}, access.USER: {}}, "tokens": {TOKEN_ID: {"privsep": 0, "secret": SECRET}}}
    result = _refused(tmp_path, state=state, host_flag=host_flag)
    with pytest.raises(access.NotOwn) as refusal:
        _planned(_host(), _state(tmp_path), host_flag)
    assert str(refusal.value) in result.stderr.splitlines()
    # Its init line reaches the host the script was rendered for: the further host by name, the one host as it is.
    beside = printer.line("init", {"token_id": PLACEHOLDER}, refused=True, host_flag=host_flag)
    assert f"or {beside}, with an ID of the fleet's own" in str(refusal.value)
    assert ("--host nuc" in str(refusal.value)) == bool(host_flag)


def test_a_grant_these_settings_do_not_make_is_said_with_its_delete_line_and_left(tmp_path: Path) -> None:
    # Set up under node, then run under pool: the audit role's grants on every guest stay, each said with the line
    # that removes it, and nothing is changed.
    assert _run(tmp_path).returncode == 0
    before = _state_bytes(tmp_path)
    lines = [
        "pveum acl delete /vms --roles AgentWarehouseAudit --users agent-warehouse@pve",
        "pveum acl delete /vms --roles AgentWarehouseAudit --tokens 'agent-warehouse@pve!aw'",
    ]
    for args in (("--audit-scope", "pool", "--dry-run"), ("--audit-scope", "pool")):
        result = _run(tmp_path, *args)
        assert (result.returncode, result.stdout) == (0, ""), result.stderr
        assert "Nothing to do: the access is set up." in result.stderr
        said = _said(result.stderr)
        assert said == list(_planned(_host(audit_scope="pool"), _state(tmp_path)).said)
        # The user first, whose ID begins the token's.
        assert said == [
            f"The role {access.AUDIT_ROLE} is granted to {subject} on /vms, which init does not grant with these"
            f" settings, and is left there, since init never takes a grant away: there it gives {subject} each of its"
            f" privileges all the same. As root on the Proxmox host, {line} removes it."
            for subject, line in ((access.USER, lines[0]), (TOKEN_ID, lines[1]))
        ]
    assert _state_bytes(tmp_path) == before
    # The line removes what it names (the stand-in deletes a user's grant alone), and that grant is no longer said.
    env = {"PATH": os.pathsep.join([str(tmp_path / "pve"), "/usr/bin", "/bin"]), "LC_ALL": "C"}
    subprocess.run(shlex.split(lines[0]), env=env, check=True, capture_output=True)
    held = [(a["path"], a["roleid"], a["ugid"]) for a in _state(tmp_path)["acls"]]
    assert ("/vms", access.AUDIT_ROLE, access.USER) not in held
    assert ("/vms", access.AUDIT_ROLE, TOKEN_ID) in held
    again = _run(tmp_path, "--audit-scope", "pool")
    assert [line for line in _said(again.stderr) if "is granted to" in line] == [said[1]]
    # Under node again, the user's grant is made anew: the list makes it there.
    assert _run(tmp_path).returncode == 0
    held = [(a["path"], a["roleid"], a["ugid"]) for a in _state(tmp_path)["acls"]]
    assert ("/vms", access.AUDIT_ROLE, access.USER) in held


def test_only_the_engine_s_roles_granted_to_its_user_or_token_on_a_path_proxmox_writes_are_said(tmp_path) -> None:
    result = _run(tmp_path, "--dry-run", state=NOT_MADE_THERE)
    assert (result.returncode, result.stdout) == (0, ""), result.stderr
    beyond = [line for line in _said(result.stderr) if "is granted to" in line]
    said = {(acl["path"], acl["roleid"], acl["ugid"]) for acl, told in NOT_MADE if told}
    # Once each, in order of the path, the role and whom it is for, as plan says them.
    assert len(beyond) == len(said) == 3
    assert beyond == [line for line in _planned(_host(), _state(tmp_path)).said if "is granted to" in line]
    for (path, role, subject), line in zip(sorted(said), beyond, strict=True):
        kind = "--tokens" if "!" in subject else "--users"
        delete = shlex.join(["pveum", "acl", "delete", path, "--roles", role, kind, subject])
        assert line.startswith(f"The role {role} is granted to {subject} on {path}, ")
        assert line.endswith(f"{delete} removes it.")
    assert not [line for line in beyond if "someone@pve" in line or "PVEAuditor" in line or "old store" in line]


# --------------------------------------------------------------- the pool's mark ---
# Comments of a pool named so, each with what fleet/mark.py and plan make of it.
COMMENTS = {
    "this fleet's": MARK,
    "beside a note": f"{NOTE} {MARK}",
    "on a line of its own": f"{NOTE}\n{MARK}\nmore",
    "after a separator Python reads as a space": f"x\x1c{MARK}\x1f",
    "after a no-break space": f"x\xa0{MARK}",
    "after a line separator": f"x {MARK}",
    "another fleet's": f"agent-warehouse fleet={OTHER} controller=none",
    "a control VM's": f"agent-warehouse fleet={FLEET} controller={CONTROLLER}",
    "twice": f"{MARK} {MARK}",
    "begun twice": f"{MARK} agent-warehouse\tcontroller=",
    "two spaces in it": f"agent-warehouse  fleet={FLEET} controller=none",
    "joined to a word": f"x{MARK}",
    "after a zero-width space": f"x​{MARK}",
    "broken by a separator Perl reads as no space": f"agent-warehouse\x1dfleet={FLEET} controller=none",
    "an upper-case ID": f"agent-warehouse fleet={FLEET.upper()} controller=none",
    "a word missing": "agent-warehouse controller=none",
    "no mark": NOTE,
    "none at all": "",
}


@pytest.mark.parametrize("comment", COMMENTS.values(), ids=COMMENTS)
def test_a_pool_s_comment_is_read_as_fleet_mark_reads_it(tmp_path: Path, comment: str) -> None:
    _install(tmp_path, {"pools": {access.POOL: {"comment": comment} if comment else {}}})
    try:
        _planned(_host(), _state(tmp_path))
    except access.NotOwn as refusal:
        result = _refused(tmp_path, "--dry-run")
        assert str(refusal) in result.stderr.splitlines()
    else:
        result = _run(tmp_path, "--dry-run")
        assert result.returncode == 0, result.stderr
        assert not [line for line in result.stdout.splitlines() if line.startswith("pveum pool")]


@pytest.mark.parametrize(
    ("comment", "taken"),
    [(NOTE, f"{NOTE} {MARK}"), (f"{NOTE}\n", f"{NOTE}\n{MARK}"), (f"{NOTE}\x1c", f"{NOTE}\x1c{MARK}"), ("", MARK)],
    ids=["a note", "a note and a newline", "a separator last", "no comment"],
)
def test_a_pool_with_no_mark_is_taken_only_with_pool_and_take_unmarked(tmp_path: Path, comment, taken) -> None:
    state = {"pools": {access.POOL: {"comment": comment} if comment else {}, "other": {"comment": NOTE}}}
    refused = _refused(tmp_path, state=state)
    assert mark.may_change(None, record.first(FLEET)) in refused.stderr.splitlines()
    assert f"run this again with --pool {access.POOL} --take-unmarked." in refused.stderr
    dry = _run(tmp_path, "--pool", access.POOL, "--take-unmarked", "--dry-run")
    assert dry.returncode == 0, dry.stderr
    # The comment may hold a line's end: the command is the first of the lines, whole.
    assert dry.stdout.startswith(shlex.join(["pveum", "pool", "modify", access.POOL, "--comment", taken]) + "\n")
    result = _run(tmp_path, "--pool", access.POOL, "--take-unmarked")
    assert result.returncode == 0, result.stderr
    state = _state(tmp_path)
    assert state["pools"] == {access.POOL: {"comment": taken}, "other": {"comment": NOTE}}
    assert _planned(_host(), state).steps == ()


@pytest.mark.parametrize("extra", [0, 1], ids=["at the bound", "one past it"])
def test_a_pool_s_comment_the_mark_would_take_past_the_bound_is_refused_by_name(tmp_path: Path, extra: int) -> None:
    # Card E8 (review 19): Proxmox declares no length for a pool's comment, so the script holds it to one of its own.
    comment = "n" * (access.COMMENT_MOST - len(MARK) - 1 + extra)
    state = {"pools": {access.POOL: {"comment": comment}}}
    args = ("--pool", access.POOL, "--take-unmarked")
    if extra:
        result = _refused(tmp_path, *args, state=state)
        assert f"would be longer than {access.COMMENT_MOST} characters" in result.stderr, result.stderr
        assert comment not in result.stderr
        return
    _install(tmp_path, state)
    result = _run(tmp_path, *args)
    assert result.returncode == 0, result.stderr
    assert _state(tmp_path)["pools"][access.POOL]["comment"] == f"{comment} {MARK}"


@pytest.mark.parametrize(
    ("args", "comment"),
    [
        (("--take-unmarked",), NOTE),
        (("--pool", access.POOL, "--take-unmarked"), MARK),
        (("--pool", access.POOL, "--take-unmarked"), f"agent-warehouse fleet={OTHER} controller=none"),
        (("--pool", access.POOL, "--take-unmarked"), f"{MARK} {MARK}"),
    ],
    ids=["without --pool", "this fleet's", "another fleet's", "a mark twice"],
)
def test_take_unmarked_without_pool_or_for_a_marked_pool_is_refused(tmp_path: Path, args, comment) -> None:
    result = _refused(tmp_path, *args, state={"pools": {access.POOL: {"comment": comment}}})
    assert "--take-unmarked" in result.stderr.splitlines()[-1]


def test_a_pool_another_fleet_marked_is_refused_with_its_fleet_named(tmp_path: Path) -> None:
    result = _refused(tmp_path, state={"pools": {access.POOL: {"comment": COMMENTS["another fleet's"]}}})
    assert f"error: the pool's mark names another fleet, {OTHER}, where" in result.stderr


# ------------------------------------------------------- the token's mark (card E8) ---
@pytest.mark.parametrize("comment", COMMENTS.values(), ids=COMMENTS)
def test_a_token_s_comment_is_read_as_fleet_mark_reads_it_and_another_mark_refused_naming_token_id(
    tmp_path: Path, comment: str
) -> None:
    # Card E8 (E1's point 1, ruled 2026-11-24; review 62): the token, not the user, is what two fleets must not share.
    state = {
        "users": {"root@pam": {}, access.USER: {}},
        "tokens": {TOKEN_ID: {"privsep": 1, "secret": SECRET, "comment": comment}},
    }
    _install(tmp_path, state)
    try:
        _planned(_host(), _state(tmp_path))
    except access.NotOwn as refusal:
        assert "--token-id <id>, with an ID of the fleet's own" in str(refusal)
        for args in (("--dry-run",), (), ("--no-token",), ("--regenerate",)):
            result = _refused(tmp_path, *args)
            assert str(refusal) in result.stderr.splitlines(), (args, result.stderr)
    else:
        result = _run(tmp_path, "--dry-run")
        assert result.returncode == 0, result.stderr
        assert not [line for line in result.stdout.splitlines() if line.startswith("pveum user token")]
    # Whether it is refused is whether its comment holds a mark that is not this fleet's: none is a person's own.
    try:
        found = mark.parse(comment)
        other = found is not None and found != mark.Mark(FLEET, mark.NONE)
    except mark.Refused:
        other = True
    with pytest.raises(access.NotOwn) if other else contextlib.nullcontext():
        _planned(_host(), _state(tmp_path))


# The token's secret made again: the one the stand-in gives next.
AGAIN = "bbbbbbbb-cccc-dddd-eeee-ffffffffffff"


def test_regenerate_makes_this_fleet_s_token_s_secret_again_and_prints_it_alone(tmp_path: Path) -> None:
    # Card E8's take-over, and A33's line (review 47): token modify --regenerate, answered as flat JSON.
    _install(tmp_path, {**_set_up(_host()), "next_secret": AGAIN})
    line = shlex.join(["pveum", "user", "token", "modify", access.USER, access.TOKEN, "--regenerate"])
    line += " --output-format json"
    dry = _run(tmp_path, "--regenerate", "--dry-run")
    assert (dry.returncode, dry.stdout) == (0, line + "\n"), dry.stderr
    assert _writes(tmp_path) == []
    made = _run(tmp_path, "--regenerate")
    assert (made.returncode, made.stdout) == (0, AGAIN + "\n"), made.stderr
    assert [each[2:] for each in made.stderr.splitlines() if each.startswith("+ ")] == [line]
    state = _state(tmp_path)
    assert state["tokens"][TOKEN_ID] == {"privsep": 1, "secret": AGAIN, "comment": MARK}
    assert _planned(_host(), state).steps == ()
    # Where the token is not there, --regenerate makes it, as a run without it does.
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    assert _run(fresh, "--regenerate").stdout == SECRET + "\n"


@pytest.mark.parametrize(
    ("args", "comment", "said"),
    [
        (("--regenerate", "--no-token"), MARK, "--regenerate makes the token's secret again, and --no-token"),
        (("--regenerate",), "", "--regenerate makes again only a token whose comment carries this fleet's mark"),
        (("--regenerate",), NOTE, "--regenerate makes again only a token whose comment carries this fleet's mark"),
    ],
    ids=["with --no-token", "a token with no comment", "a token of the person's own"],
)
def test_regenerate_with_no_token_or_of_a_token_no_mark_names_is_refused(tmp_path: Path, args, comment, said) -> None:
    state = _set_up(_host())
    state["tokens"][TOKEN_ID] = {"privsep": 1, "secret": SECRET, **({"comment": comment} if comment else {})}
    result = _refused(tmp_path, *args, state=state)
    assert said in result.stderr


def _rights(state: dict, subject: str, path: str) -> set[str]:
    """What subject's own ACL entries give it on path: each role granted it there, or above it and propagating."""
    held: set[str] = set()
    for acl in state["acls"]:
        above = acl["path"] == path or (acl["propagate"] and path.startswith(acl["path"].rstrip("/") + "/"))
        if acl["ugid"] == subject and above:
            held |= set(state["roles"].get(acl["roleid"], []))
    return held


@pytest.mark.parametrize("separated", [True, False], ids=["each token separated", "a token made without"])
def test_two_fleets_on_one_host_share_the_user_and_each_token_holds_its_own_pool_alone(tmp_path, separated) -> None:
    # Card E8 (E1's point 1, ruled 2026-11-24; review 58's finding 3): with privilege separation a token holds what
    # both its own grants and its user's give, so the one user granted on both pools gives neither fleet's token the
    # other's pool. The second fleet's default token ID is the first's, refused, naming --token-id; one made without
    # separation would hold all its user's grants, and is refused.
    first, second = _host(), _host(fleet=OTHER, pool="dev-vms", token="second")
    assert _run(tmp_path).returncode == 0

    def refused(host: access.Host) -> str:
        before, writes = _state_bytes(tmp_path), len(_writes(tmp_path))
        result = _run(tmp_path, host=host)
        assert (result.returncode, result.stdout) == (1, ""), result.stderr
        assert (_state_bytes(tmp_path), len(_writes(tmp_path))) == (before, writes)
        return result.stderr

    assert "--token-id <id>, with an ID of the fleet's own" in refused(_host(fleet=OTHER, pool="dev-vms"))
    if not separated:
        state = _state(tmp_path)
        state["tokens"][f"{access.USER}!second"] = {"privsep": 0, "secret": AGAIN}
        (tmp_path / "pve" / "pve-state.json").write_text(json.dumps(state))
        assert "is there without privilege separation" in refused(second)
        assert not [acl for acl in _state(tmp_path)["acls"] if acl["ugid"] == f"{access.USER}!second"]
        return
    made = _run(tmp_path, host=second)
    assert made.returncode == 0, made.stderr
    state = _state(tmp_path)
    assert state["pools"] == {
        first.pool: {"comment": MARK},
        second.pool: {"comment": mark.Mark(OTHER, mark.NONE).line},
    }
    ids = {host.pool: f"{access.USER}!{host.token}" for host in (first, second)}
    assert state["tokens"][ids[first.pool]]["comment"] == MARK
    assert state["tokens"][ids[second.pool]]["comment"] == mark.Mark(OTHER, mark.NONE).line
    for pool, token in ids.items():
        other = next(each for each in ids if each != pool)
        # The user is granted on both pools; each token on its own alone, so with separation it holds its own alone.
        assert _rights(state, access.USER, f"/pool/{other}") and _rights(state, access.USER, f"/pool/{pool}")
        assert _rights(state, token, f"/pool/{pool}") and not _rights(state, token, f"/pool/{other}")
        assert state["tokens"][token]["privsep"] == 1
    # Each fleet's run again finds its own and changes nothing; neither is refused for the other's.
    for host in (first, second):
        assert _planned(host, state).steps == ()
        again = _run(tmp_path, "--dry-run", host=host)
        assert (again.returncode, again.stdout) == (0, ""), again.stderr


# ------------------------------------------------------- the person's template ---
@pytest.mark.parametrize(
    ("guests", "config", "said"),
    [
        ([], CONFIG, "no template named my-template is on node pve"),
        ([GUEST, GUEST | {"vmid": TEMPLATE + 1}], CONFIG, "no template named my-template is on node pve"),
        ([GUEST | {"template": 0}], CONFIG, "no template named my-template is on node pve"),
        ([GUEST | {"node": "pve2"}], CONFIG, "no template named my-template is on node pve"),
        ([GUEST], {"net0": "virtio=BC:24:11:00:00:01,bridge=vmbr9"}, "on bridge vmbr9, which is not on node pve"),
        ([GUEST], {"net0": "virtio=BC:24:11:00:00:01,bridge=vm br"}, "a bridge whose name is not one Proxmox gives"),
    ],
    ids=["none", "two", "not a template", "another node", "a bridge not here", "a bridge of no such form"],
)
def test_a_person_s_template_is_the_one_guest_of_its_name_a_template_on_the_node(tmp_path, guests, config, said):
    result = _refused(tmp_path, state={"guests": guests}, custom="my-template", config=config)
    assert said in result.stderr


def test_the_renderer_takes_a_template_by_its_name_and_the_base_bridge_alone() -> None:
    with pytest.raises(ValueError, match="by the name given as custom"):
        access.as_script(_host(custom_template=TEMPLATE), host_flag="")
    with pytest.raises(ValueError, match="by the name given as custom"):
        access.as_script(_host(bridges=("vmbr0", "vmbr1")), host_flag="")
    for name in ("my template", "-template", "t" * 64, "tmpl\n", "t'"):
        with pytest.raises(access.Refused, match="proxmox_template_custom"):
            access.as_script(_host(), name, host_flag="")
    rendered = access.as_script(_host(), "my-template", host_flag="")
    assert rendered == access.as_script(_host(), "my-template", host_flag="")


def test_the_header_names_init_s_lines_as_the_printer_writes_them() -> None:
    for host_flag in ("", "nuc"):
        rendered = access.as_script(_host(), host_flag=host_flag).splitlines()
        printed = printer.line("init", {"print_commands": True}, refused=True, host_flag=host_flag)
        assert f"#   {printed} | ssh root@<host> sh -s -- --dry-run" in rendered
        assert f"#   {printed} | ssh root@<host> sh -s" in rendered
        assert HEADER.search(rendered[1])
    assert "--host nuc" in access.as_script(_host(), host_flag="nuc").splitlines()[1]
    # The host is named by every caller, never left out: a line of a further host's script would reach the current one.
    with pytest.raises(TypeError, match="host_flag"):
        access.as_script(_host())  # type: ignore[call-arg]
    with pytest.raises(ValueError, match="host_flag"):
        access.as_script(_host(), host_flag="no such/host")


# ------------------------------------------------------------------ V2-9 ---
def test_no_file_of_the_checkout_holds_a_rendering_of_the_list() -> None:
    # The header the scan finds, which every rendering carries, for the node and the fleet it was rendered for.
    rendered = access.as_script(_host(), host_flag="")
    assert HEADER.search(rendered)
    assert rendered.splitlines()[1].startswith(f"# Rendered by aw init for node pve of fleet {FLEET}")
    holding = [str(path) for path, text in repo_texts(untracked=True) if HEADER.search(text)]
    assert holding == []
