"""The fake Proxmox (tests/molecule/fake_pve_api.py), which the new engine's Proxmox client and init are written
against, as Proxmox VE 9 answers: its pools, users, roles, ACL entries and tokens, made through the routes Proxmox has,
a token made with or without privilege separation answered from the ACL entries as Proxmox answers it, and today's
tokens answered as before; a VM's configuration written only with the digest a read gave, its description kept and
bounded, its clones carrying a pool and a description and never landing on a VMID that is taken, each locked while
its clone or deletion runs; and every task a record that runs, ends and can fail. Where Proxmox takes two calls and
fails the loser in its task, the fake does too: a clone that lost a race for its VMID, or onto one a container or
another node's VM holds, and a POST whose task finds a write made since; a clone joins its pool when its task ends; a
description is read back without its trailing white space; and a running task ends though nobody polls it.

Under enforcement a made token is held to the engine's one table of privileges (lib/claude_vm/pve/privileges.py) as
Proxmox checks each call: a configuration's write key by key, a listing and a storage's disks with either of their
privileges, a clone's VM.Allocate on the pool it names or on its new VM's path. Today's own tests of the fake and the
two scenarios that run it hold it for today's product.

And the stand-in pveum and pvesh (tests/molecule/fake_pve_cli.py), which init's script runs over root SSH: a pool made
with its comment and read with it and its members, an ACL entry that names a token, a token made with privilege
separation, its secret made again, and deleted with its entries, and the reads that say who made each, each command's
state afterwards, what Proxmox refuses refused in Proxmox's words with nothing changed, and the reads a dry run makes
changing nothing. What it prints is what Proxmox prints: pveum's answer a table unless JSON is asked for. Two users'
tokens of one name stay apart; a user's and a token's ID are held to Proxmox's patterns, and an ACL entry's path is
normalised; an option is read as Proxmox's command line reads one; and calls at once lose no write and meet no half a
state. The access script against it is tests/unit/test_aw_access_script.py's.
"""

from __future__ import annotations

import ast
import fcntl
import http.client
import json
import socket
import ssl
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from harness import (
    ENGINE_POOL,
    ENGINE_ROLE,
    ENGINE_TOKEN,
    ENGINE_USER,
    FAKES,
    PVE_SECRET,
    _json_lines,
    _lines,
    _pve,
    _pve_cli,
    _pve_cli_calls,
    _pve_cli_state,
    _pve_cli_writes,
    engine_grant,
    engine_token,
    fake_fleet,
    load_module,
)

from claude_vm.pve import privileges

TODAYS = ("ansible@pve!ansible", PVE_SECRET)
# PVEAuditor's privileges on Proxmox VE 9, as experiment 6 read them on a host (X6-pool-token.md).
AUDITOR = (
    "Datastore.Audit",
    "Mapping.Audit",
    "Pool.Audit",
    "SDN.Audit",
    "Sys.Audit",
    "VM.Audit",
    "VM.GuestAgent.Audit",
)
ROLE = ["VM.Allocate", "VM.Clone", "VM.Config.CPU", "VM.Config.Cloudinit", "VM.Config.Disk", "VM.Config.Memory"]
ROLE += ["VM.Config.Network", "VM.Config.Options", "VM.PowerMgmt", "VM.Audit", "Datastore.AllocateSpace"]
ROLE += ["Datastore.Audit", "SDN.Use"]


@pytest.fixture
def fleet(tmp_path):
    yield from fake_fleet(tmp_path)


def _call(base: str, method: str, endpoint: str, auth: tuple[str, str] = TODAYS, **params) -> tuple[int, object]:
    """One request to the fake at base as the token auth gives, its ID and its secret: the status, and the answer's
    data, or the reason the fake gave for refusing it."""
    request = urllib.request.Request(
        f"{base}/api2/json/{endpoint}",
        data=urllib.parse.urlencode(params).encode() if params and method != "GET" else None,
        method=method,
        headers={"Authorization": f"PVEAPIToken={auth[0]}={auth[1]}"},
    )
    if method == "GET" and params:
        request.full_url += "?" + urllib.parse.urlencode(params)
    unverified = ssl.create_default_context()
    unverified.check_hostname = False
    unverified.verify_mode = ssl.CERT_NONE
    try:
        with urllib.request.urlopen(request, timeout=10, context=unverified) as answer:
            return answer.status, json.loads(answer.read() or b"{}").get("data")
    except urllib.error.HTTPError as refused:
        with refused:
            return refused.code, refused.reason


def _ok(base: str, method: str, endpoint: str, auth: tuple[str, str] = TODAYS, **params) -> object:
    status, data = _call(base, method, endpoint, auth, **params)
    assert status == 200, (method, endpoint, status, data)
    return data


def _token(base: str, user: str, name: str, **params) -> tuple[str, str]:
    """A token made through the API: its full ID and its secret."""
    made = _ok(base, "POST", f"access/users/{user}/token/{name}", **params)
    assert made["full-tokenid"] == f"{user}!{name}" and set(made) == {"full-tokenid", "info", "value"}, made
    return made["full-tokenid"], made["value"]


def _permissions(base: str, auth: tuple[str, str], path: str | None = None) -> dict:
    return _ok(base, "GET", "access/permissions", auth, **({"path": path} if path else {}))


# --------------------------------------------------------------------------------------------- pools ---
def test_a_pool_is_made_read_given_members_and_a_comment_and_deleted_once_empty(fleet: str) -> None:
    assert _ok(fleet, "POST", "pools", poolid="fleet", comment="made here") is None
    assert {"poolid": "fleet", "comment": "made here"} in _ok(fleet, "GET", "pools")
    assert _ok(fleet, "GET", "pools", poolid="fleet") == [{"poolid": "fleet", "comment": "made here", "members": []}]
    # An empty pool is listed by the cluster too, as a guest's pool always was.
    assert {"id": "/pool/fleet", "type": "pool", "pool": "fleet"} in _ok(fleet, "GET", "cluster/resources", type="pool")

    _ok(fleet, "PUT", "pools", poolid="fleet", vms="9010,9011", storage="local-lvm", comment="changed")
    (pool,) = _ok(fleet, "GET", "pools", poolid="fleet")
    assert pool["comment"] == "changed"
    assert [(m["type"], m.get("vmid"), m.get("storage")) for m in pool["members"]] == [
        ("qemu", 9010, None),
        ("qemu", 9011, None),
        ("storage", None, "local-lvm"),
    ]
    assert [m["vmid"] for m in _ok(fleet, "GET", "pools", poolid="fleet", type="qemu")[0]["members"]] == [9010, 9011]
    assert [m["storage"] for m in _ok(fleet, "GET", "pools", poolid="fleet", type="storage")[0]["members"]] == [
        "local-lvm"
    ]
    listed = {vm["vmid"]: vm.get("pool") for vm in _ok(fleet, "GET", "cluster/resources")}
    assert (listed[9010], listed[9011], listed[9012]) == ("fleet", "fleet", None)

    # The deprecated per-pool forms, answered the same way: the one pool, not a list of it.
    assert _ok(fleet, "GET", "pools/fleet")["members"] == pool["members"]
    _ok(fleet, "PUT", "pools/fleet", vms="9011", delete=1)
    assert [m.get("vmid") for m in _ok(fleet, "GET", "pools/fleet")["members"]] == [9010, None]

    assert _call(fleet, "DELETE", "pools", poolid="fleet") == (
        500,
        "delete pool failed: pool 'fleet' is not empty (contains VM 9010)",
    )
    _ok(fleet, "PUT", "pools", poolid="fleet", vms="9010", storage="local-lvm", delete=1)
    assert _ok(fleet, "DELETE", "pools/fleet") is None
    assert _call(fleet, "GET", "pools", poolid="fleet") == (500, "pool 'fleet' does not exist")
    assert all(pool["poolid"] != "fleet" for pool in _ok(fleet, "GET", "pools"))


def test_a_clone_given_a_pool_is_listed_as_its_member(fleet: str) -> None:
    _ok(fleet, "POST", "pools", poolid="fleet")
    _ok(fleet, "POST", "nodes/pve/qemu/9000/clone", newid=9020, name="pooled", pool="fleet")
    (pool,) = _ok(fleet, "GET", "pools", poolid="fleet")
    assert [(m["vmid"], m["name"]) for m in pool["members"]] == [(9020, "pooled")]
    assert "comment" not in pool
    # Today's token, as before: a clone into a pool nobody made puts it in that pool, which then exists.
    _ok(fleet, "POST", "nodes/pve/qemu/9000/clone", TODAYS, newid=9021, name="elsewhere", pool="unmade")
    assert [m["vmid"] for m in _ok(fleet, "GET", "pools/unmade")["members"]] == [9021]


def test_a_made_token_s_clone_into_a_pool_that_does_not_exist_is_refused_before_check_pool_exist(
    tmp_path: Path,
) -> None:
    """Experiment 6 (refuse/no-such-pool): the bare 403, as one with no pool."""
    for base in fake_fleet(tmp_path, engine=True):
        token = engine_token(tmp_path)
        said = (SAID["PERMISSION_REFUSED_STATUS"], SAID["PERMISSION_REFUSED_ANY"])
        assert _call(base, "POST", CLONE, token, newid=9021, name="elsewhere", pool="unmade") == said
        assert _call(base, "GET", "nodes/pve/qemu/9021/config")[0] == 500
        # Into the pool POST /pools made, it is made.
        upid = _ok(base, "POST", CLONE, token, newid=9021, name="pooled", pool=ENGINE_POOL)
        assert _task(base, upid)["exitstatus"] == "OK"


def test_a_guest_of_another_pool_moves_only_with_allow_move_and_a_refusal_writes_nothing(fleet: str) -> None:
    for name in ("one", "two"):
        _ok(fleet, "POST", "pools", poolid=name)
    _ok(fleet, "PUT", "pools", poolid="one", vms="9011")
    assert _call(fleet, "PUT", "pools", poolid="two", vms="9010,9011") == (
        500,
        "update pools failed: VM 9011 belongs already to pool 'one' and 'allow-move' is not set",
    )
    assert _ok(fleet, "GET", "pools/two")["members"] == []
    _ok(fleet, "PUT", "pools", poolid="two", vms="9010 9011", **{"allow-move": 1})
    assert [m["vmid"] for m in _ok(fleet, "GET", "pools/two")["members"]] == [9010, 9011]
    assert _ok(fleet, "GET", "pools/one")["members"] == []


@pytest.mark.parametrize(
    ("method", "endpoint", "params", "said"),
    [
        ("POST", "pools", {"poolid": "fleet"}, "create pool failed: pool 'fleet' already exists"),
        ("POST", "pools", {"poolid": "9pool"}, "create pool failed: pool name must start with a letter"),
        ("PUT", "pools", {"poolid": "absent", "vms": "9010"}, "update pools failed: pool 'absent' does not exist"),
        ("PUT", "pools", {"poolid": "fleet", "vms": "9011"}, "update pools failed: VM 9011 is already a pool member"),
        (
            "PUT",
            "pools",
            {"poolid": "fleet", "vms": "9010", "delete": 1},
            "update pools failed: VM 9010 is not a pool member",
        ),
        ("PUT", "pools", {"poolid": "fleet", "vms": "4242"}, "update pools failed: VM 4242 does not exist"),
        (
            "PUT",
            "pools",
            {"poolid": "fleet", "storage": "x", "delete": 1},
            "update pools failed: Storage 'x' is not a pool member",
        ),
        ("DELETE", "pools", {"poolid": "absent"}, "delete pool failed: pool 'absent' does not exist"),
        ("POST", "access/users", {"userid": "engine@pve"}, "create user failed: user 'engine@pve' already exists"),
        ("POST", "access/users", {"userid": "x@pve", "groups": "admins"}, "create user failed: no such group 'admins'"),
        ("POST", "access/roles", {"roleid": "Engine"}, "create role failed: role 'Engine' already exists"),
        ("PUT", "access/roles/Absent", {"privs": "Sys.Audit"}, "update role failed: role 'Absent' does not exist"),
        (
            "PUT",
            "access/acl",
            {"path": "/vms", "roles": "Absent", "users": "engine@pve"},
            "ACL update failed: role 'Absent' does not exist",
        ),
        (
            "PUT",
            "access/acl",
            {"path": "/vms", "roles": "Engine", "users": "x@pve"},
            "ACL update failed: user 'x@pve' does not exist",
        ),
        (
            "PUT",
            "access/acl",
            {"path": "/vms", "roles": "Engine", "tokens": "engine@pve!absent"},
            "ACL update failed: no such token 'absent' for user 'engine@pve'",
        ),
        ("POST", "access/users/x@pve/token/tt", {}, "generating token failed: no such user ('x@pve')"),
        (
            "PUT",
            "access/users/engine@pve/token/absent",
            {},
            "updating token info failed: no such token 'absent' for user 'engine@pve'",
        ),
        ("POST", "access/users/engine@pve/token/made", {}, "Parameter verification failed."),
        ("PUT", "access/acl", {"path": "/vms", "roles": "Engine"}, "Parameter verification failed."),
    ],
)
def test_a_refusal_says_what_proxmox_says(fleet: str, method: str, endpoint: str, params: dict, said: str) -> None:
    _ok(fleet, "POST", "pools", poolid="fleet")
    _ok(fleet, "PUT", "pools", poolid="fleet", vms="9011")
    _ok(fleet, "POST", "access/users", userid="engine@pve")
    _ok(fleet, "POST", "access/roles", roleid="Engine", privs="VM.Audit")
    _token(fleet, "engine@pve", "made")
    status, reason = _call(fleet, method, endpoint, **params)
    assert (status, reason) == (400 if said.startswith("Parameter") else 500, said)


@pytest.mark.parametrize(
    ("append", "held"),
    [({"append": 1}, {"VM.Audit": 1, "Sys.Audit": 1}), ({}, {"Sys.Audit": 1}), ({"append": 0}, {"Sys.Audit": 1})],
    ids=["append=1 adds", "no append replaces", "append=0 replaces"],
)
def test_a_role_s_update_adds_its_privileges_with_append_and_replaces_them_without(
    fleet: str, append: dict, held: dict
) -> None:
    # As pveum role modify sends it (tests/unit/test_aw_status_pool.py's grant lines run as root).
    _ok(fleet, "POST", "access/users", userid="engine@pve")
    _ok(fleet, "POST", "access/roles", roleid="Engine", privs="VM.Audit")
    _ok(fleet, "PUT", "access/acl", path="/", roles="Engine", users="engine@pve")
    token = _token(fleet, "engine@pve", "whole", privsep=0)
    _ok(fleet, "PUT", "access/roles/Engine", privs="Sys.Audit", **append)
    assert _permissions(fleet, token, "/") == {"/": held}


# ---------------------------------------------------------------------------------- users and tokens ---
def _user(base: str, user: str, held: str, path: str = "/vms") -> None:
    """A user holding the role held, made of its privileges, on path."""
    _ok(base, "POST", "access/users", userid=user)
    _ok(base, "POST", "access/roles", roleid=f"{user.split('@')[0]}-role", privs=held)
    _ok(base, "PUT", "access/acl", path=path, roles=f"{user.split('@')[0]}-role", users=user)


def test_two_tokens_of_one_user_with_privilege_separation_read_different_permissions(fleet: str) -> None:
    _user(fleet, "engine@pve", "VM.Audit,VM.PowerMgmt,VM.Config.Options")
    _ok(fleet, "POST", "access/roles", roleid="Reader", privs="VM.Audit")
    _ok(fleet, "POST", "access/roles", roleid="Changer", privs="VM.PowerMgmt VM.Allocate")
    reader, changer = _token(fleet, "engine@pve", "reader"), _token(fleet, "engine@pve", "changer", privsep=1)
    whole = _token(fleet, "engine@pve", "whole", privsep=0)
    _ok(fleet, "PUT", "access/acl", path="/vms", roles="Reader", tokens=reader[0])
    _ok(fleet, "PUT", "access/acl", path="/vms", roles="Changer", tokens=changer[0])

    assert _permissions(fleet, reader, "/vms") == {"/vms": {"VM.Audit": 1}}
    # VM.Allocate is the token's own entry's, but its user holds none: cut away.
    assert _permissions(fleet, changer, "/vms") == {"/vms": {"VM.PowerMgmt": 1}}
    # Without separation, the user's own.
    assert _permissions(fleet, whole, "/vms") == {"/vms": {"VM.Audit": 1, "VM.PowerMgmt": 1, "VM.Config.Options": 1}}
    # Below /vms, what propagates; with no path, every path that holds something.
    assert _permissions(fleet, reader, "/vms/9010") == {"/vms/9010": {"VM.Audit": 1}}
    assert _permissions(fleet, reader) == {"/vms": {"VM.Audit": 1}}
    # A path where nothing is held is still a key, as Proxmox answers.
    assert _permissions(fleet, reader, "/nodes/pve") == {"/nodes/pve": {}}


def test_a_grant_reaches_below_its_path_only_where_it_propagates_and_a_pool_s_reaches_its_members(fleet: str) -> None:
    _user(fleet, "engine@pve", "VM.Audit,VM.PowerMgmt,Pool.Audit", path="/")
    _ok(fleet, "POST", "access/roles", roleid="Here", privs="VM.Audit")
    _ok(fleet, "POST", "access/roles", roleid="Pooled", privs="VM.PowerMgmt,Pool.Audit")
    token = _token(fleet, "engine@pve", "aw")
    _ok(fleet, "PUT", "access/acl", path="/vms", roles="Here", tokens=token[0], propagate=0)
    assert _permissions(fleet, token, "/vms") == {"/vms": {"VM.Audit": 0}}
    assert _permissions(fleet, token, "/vms/9010") == {"/vms/9010": {}}

    _ok(fleet, "POST", "pools", poolid="fleet")
    _ok(fleet, "PUT", "pools", poolid="fleet", vms="9010")
    # Granted on the pool without propagate, the pool's role still reaches its member, itself propagating nothing.
    _ok(fleet, "PUT", "access/acl", path="/pool/fleet", roles="Pooled", tokens=token[0], propagate=0)
    assert _permissions(fleet, token, "/pool/fleet") == {"/pool/fleet": {"VM.PowerMgmt": 0, "Pool.Audit": 0}}
    assert _permissions(fleet, token, "/vms/9010") == {"/vms/9010": {"VM.PowerMgmt": 0, "Pool.Audit": 0}}
    assert _permissions(fleet, token, "/vms/9011") == {"/vms/9011": {}}
    assert set(_permissions(fleet, token)) == {"/vms", "/pool/fleet", "/vms/9010"}

    # Taken away again, and the member holds nothing.
    _ok(fleet, "PUT", "access/acl", path="/pool/fleet", roles="Pooled", tokens=token[0], delete=1)
    assert _permissions(fleet, token, "/vms/9010") == {"/vms/9010": {}}


# Four more rules of the answer, as PVE/RPCEnvironment.pm computes it, each held by a case of its own: the code that
# enforces a token's privileges is built on them, and a change to acl_roles, roles_at or acl_privileges keeps them.
def test_a_deeper_path_s_entries_replace_those_above_it_and_are_never_merged_with_them(fleet: str) -> None:
    _user(fleet, "engine@pve", "VM.Audit,VM.PowerMgmt", path="/")
    _ok(fleet, "POST", "access/roles", roleid="Above", privs="VM.PowerMgmt")
    _ok(fleet, "POST", "access/roles", roleid="Below", privs="VM.Audit")
    token = _token(fleet, "engine@pve", "aw")
    _ok(fleet, "PUT", "access/acl", path="/", roles="Above", tokens=token[0])
    _ok(fleet, "PUT", "access/acl", path="/vms", roles="Below", tokens=token[0])
    # Both propagate and the user holds both, so only the rule takes Above away: from /vms down, /vms's entry alone.
    assert _permissions(fleet, token, "/") == {"/": {"VM.PowerMgmt": 1}}
    assert _permissions(fleet, token, "/vms") == {"/vms": {"VM.Audit": 1}}
    assert _permissions(fleet, token, "/vms/9010") == {"/vms/9010": {"VM.Audit": 1}}
    # Where no deeper entry names the token, /'s still reaches.
    assert _permissions(fleet, token, "/nodes/pve") == {"/nodes/pve": {"VM.PowerMgmt": 1}}


def test_a_separated_token_propagates_a_privilege_only_where_its_user_does_too(fleet: str) -> None:
    _ok(fleet, "POST", "access/users", userid="engine@pve")
    _ok(fleet, "POST", "access/roles", roleid="Reader", privs="VM.Audit")
    _ok(fleet, "PUT", "access/acl", path="/vms", roles="Reader", users="engine@pve", propagate=0)
    token = _token(fleet, "engine@pve", "aw", privsep=1)
    _ok(fleet, "PUT", "access/acl", path="/vms", roles="Reader", tokens=token[0], propagate=1)
    # The token's own entry propagates and its user's does not: held at /vms without propagate, and nothing below.
    assert _permissions(fleet, token, "/vms") == {"/vms": {"VM.Audit": 0}}
    assert _permissions(fleet, token, "/vms/9010") == {"/vms/9010": {}}


def test_a_pool_s_role_never_replaces_the_same_role_on_a_member_s_own_path(fleet: str) -> None:
    _user(fleet, "engine@pve", "VM.Audit", path="/")
    _ok(fleet, "POST", "access/roles", roleid="Reader", privs="VM.Audit")
    token = _token(fleet, "engine@pve", "aw")
    _ok(fleet, "POST", "pools", poolid="fleet")
    _ok(fleet, "PUT", "pools", poolid="fleet", vms="9010,9011")
    _ok(fleet, "PUT", "access/acl", path="/vms/9010", roles="Reader", tokens=token[0], propagate=1)
    _ok(fleet, "PUT", "access/acl", path="/pool/fleet", roles="Reader", tokens=token[0])
    # The member's own entry propagates, and the pool's, which never propagates on a member, does not take its place.
    assert _permissions(fleet, token, "/vms/9010") == {"/vms/9010": {"VM.Audit": 1}}
    # A member with no entry of its own takes the pool's, without propagate.
    assert _permissions(fleet, token, "/vms/9011") == {"/vms/9011": {"VM.Audit": 0}}


def test_a_pool_s_role_reaches_a_storage_the_pool_holds_without_propagate(fleet: str) -> None:
    _user(fleet, "engine@pve", "Datastore.AllocateSpace,Datastore.Audit", path="/")
    _ok(fleet, "POST", "access/roles", roleid="Space", privs="Datastore.AllocateSpace,Datastore.Audit")
    token = _token(fleet, "engine@pve", "aw")
    _ok(fleet, "POST", "pools", poolid="fleet")
    _ok(fleet, "PUT", "access/acl", path="/pool/fleet", roles="Space", tokens=token[0])
    assert _permissions(fleet, token, "/storage/local-lvm") == {"/storage/local-lvm": {}}
    # Once the pool holds the storage, the pool's role reaches it, propagating nothing, and is listed with no path too.
    _ok(fleet, "PUT", "pools", poolid="fleet", storage="local-lvm")
    held = {"Datastore.AllocateSpace": 0, "Datastore.Audit": 0}
    assert _permissions(fleet, token, "/storage/local-lvm") == {"/storage/local-lvm": held}
    assert _permissions(fleet, token)["/storage/local-lvm"] == held
    # Out of the pool again, and the storage holds nothing.
    _ok(fleet, "PUT", "pools", poolid="fleet", storage="local-lvm", delete=1)
    assert _permissions(fleet, token, "/storage/local-lvm") == {"/storage/local-lvm": {}}


# Five more cases of the same rules, each failing under its own mutation of review/code/A4-mutations.sh in the plan's
# folder (M12, M13, M14, M15, M20): two of them the engine's own grant shape, which enforcement decides by.
def test_a_level_whose_entries_do_not_reach_the_path_cuts_nothing_from_above(fleet: str) -> None:
    _user(fleet, "engine@pve", "VM.Audit,VM.PowerMgmt", path="/")
    _ok(fleet, "POST", "access/roles", roleid="Above", privs="VM.PowerMgmt")
    _ok(fleet, "POST", "access/roles", roleid="Below", privs="VM.Audit")
    token = _token(fleet, "engine@pve", "aw")
    _ok(fleet, "PUT", "access/acl", path="/", roles="Above", tokens=token[0])
    _ok(fleet, "PUT", "access/acl", path="/vms", roles="Below", tokens=token[0], propagate=0)
    # /vms's entry propagates nothing, so below it no level applies but /'s.
    assert _permissions(fleet, token, "/vms") == {"/vms": {"VM.Audit": 0}}
    assert _permissions(fleet, token, "/vms/9010") == {"/vms/9010": {"VM.PowerMgmt": 1}}


def _engine_shape(base: str, user: str, token: tuple[str, str], vms: bool) -> None:
    """The engine's grant shape for user and its token: the role R on /pool/fleet (alpha its member), and with vms,
    VM.Audit on /vms beside it."""
    _ok(base, "POST", "pools", poolid="fleet")
    _ok(base, "PUT", "pools", poolid="fleet", vms="9010")
    _ok(base, "POST", "access/roles", roleid="R", privs="VM.PowerMgmt,VM.Config.Options")
    _ok(base, "PUT", "access/acl", path="/pool/fleet", roles="R", users=user, tokens=token[0])
    if vms:
        _ok(base, "POST", "access/roles", roleid="Reader", privs="VM.Audit")
        _ok(base, "PUT", "access/acl", path="/vms", roles="Reader", users=user, tokens=token[0])


def test_the_engine_s_shape_vm_audit_on_vms_and_the_role_on_the_pool_gives_a_member_both(fleet: str) -> None:
    _ok(fleet, "POST", "access/users", userid="engine@pve")
    token = _token(fleet, "engine@pve", "aw")
    _engine_shape(fleet, "engine@pve", token, vms=True)
    # A member takes the pool's roles beside its own, at 0; a guest outside it holds VM.Audit alone.
    held = {"VM.Audit": 1, "VM.PowerMgmt": 0, "VM.Config.Options": 0}
    assert _permissions(fleet, token, "/vms/9010") == {"/vms/9010": held}
    assert _permissions(fleet, token, "/vms/9011") == {"/vms/9011": {"VM.Audit": 1}}


def test_a_separated_token_s_user_holding_the_role_on_the_pool_alone_gives_the_member_its_privileges(
    fleet: str,
) -> None:
    _ok(fleet, "POST", "access/users", userid="engine@pve")
    token = _token(fleet, "engine@pve", "aw", privsep=1)
    _engine_shape(fleet, "engine@pve", token, vms=False)
    # The user's privileges at the member come from the pool alone, and the token is cut to them.
    assert _permissions(fleet, token, "/vms/9010") == {"/vms/9010": {"VM.PowerMgmt": 0, "VM.Config.Options": 0}}
    assert _permissions(fleet, token, "/vms/9011") == {"/vms/9011": {}}


def test_a_storage_in_two_pools_takes_both_pools_roles(fleet: str) -> None:
    _user(fleet, "engine@pve", "Datastore.AllocateSpace,Datastore.Audit", path="/")
    _ok(fleet, "POST", "access/roles", roleid="Space", privs="Datastore.AllocateSpace")
    _ok(fleet, "POST", "access/roles", roleid="Seen", privs="Datastore.Audit")
    token = _token(fleet, "engine@pve", "aw")
    for pool, role in (("one", "Space"), ("two", "Seen")):
        _ok(fleet, "POST", "pools", poolid=pool)
        _ok(fleet, "PUT", "pools", poolid=pool, storage="local-lvm")
        _ok(fleet, "PUT", "access/acl", path=f"/pool/{pool}", roles=role, tokens=token[0])
    held = {"Datastore.AllocateSpace": 0, "Datastore.Audit": 0}
    assert _permissions(fleet, token, "/storage/local-lvm") == {"/storage/local-lvm": held}


def test_a_token_without_privilege_separation_holds_its_user_s_and_never_entries_of_its_own(fleet: str) -> None:
    _user(fleet, "engine@pve", "VM.Audit")
    _ok(fleet, "POST", "access/roles", roleid="More", privs="VM.PowerMgmt")
    whole = _token(fleet, "engine@pve", "whole", privsep=0)
    _ok(fleet, "PUT", "access/acl", path="/vms", roles="More", tokens=whole[0])
    assert _permissions(fleet, whole, "/vms") == {"/vms": {"VM.Audit": 1}}


# NoAccess and the roles Proxmox has from the start (PVE::AccessControl::roles, PVE::RPCEnvironment::compile_acl_path).
def test_noaccess_beside_another_role_on_one_path_stands_alone(fleet: str) -> None:
    _user(fleet, "engine@pve", "VM.Audit", path="/")
    _ok(fleet, "POST", "access/roles", roleid="Reader", privs="VM.Audit")
    token = _token(fleet, "engine@pve", "aw")
    _ok(fleet, "PUT", "access/acl", path="/vms", roles="Reader,NoAccess", tokens=token[0])
    assert _permissions(fleet, token, "/vms") == {"/vms": {}}
    assert _permissions(fleet, token, "/vms/9010") == {"/vms/9010": {}}


def test_a_member_s_own_noaccess_is_never_trumped_by_its_pool_and_a_pool_s_noaccess_trumps_the_member_s_roles(
    fleet: str,
) -> None:
    _user(fleet, "engine@pve", "VM.Audit,VM.PowerMgmt", path="/")
    _ok(fleet, "POST", "access/roles", roleid="Power", privs="VM.PowerMgmt")
    _ok(fleet, "POST", "access/roles", roleid="Reader", privs="VM.Audit")
    token = _token(fleet, "engine@pve", "aw")
    _ok(fleet, "POST", "pools", poolid="fleet")
    _ok(fleet, "PUT", "pools", poolid="fleet", vms="9010,9011")
    _ok(fleet, "PUT", "access/acl", path="/pool/fleet", roles="Power", tokens=token[0])
    _ok(fleet, "PUT", "access/acl", path="/vms/9010", roles="NoAccess", tokens=token[0])
    assert _permissions(fleet, token, "/vms/9010") == {"/vms/9010": {}}
    assert _permissions(fleet, token, "/vms/9011") == {"/vms/9011": {"VM.PowerMgmt": 0}}
    # NoAccess on the pool: its member holds nothing, though / gives it VM.Audit.
    _ok(fleet, "PUT", "access/acl", path="/", roles="Reader", tokens=token[0])
    _ok(fleet, "PUT", "access/acl", path="/pool/fleet", roles="NoAccess", tokens=token[0])
    assert _permissions(fleet, token, "/vms/9011") == {"/vms/9011": {}}
    assert _permissions(fleet, token, "/vms/9012") == {"/vms/9012": {"VM.Audit": 1}}


def test_the_built_in_roles_are_there_to_grant_and_never_made_again(fleet: str) -> None:
    _ok(fleet, "POST", "access/users", userid="engine@pve")
    _ok(fleet, "PUT", "access/acl", path="/", roles="PVEAuditor", users="engine@pve")
    whole = _token(fleet, "engine@pve", "whole", privsep=0)
    audited = {*AUDITOR}
    assert set(_permissions(fleet, whole, "/vms/9010")["/vms/9010"]) == audited
    for built_in in ("NoAccess", "Administrator"):
        refused = _call(fleet, "POST", "access/roles", roleid=built_in, privs="VM.Audit")
        assert refused == (500, f"create role failed: role '{built_in}' already exists")
    # Experiment 6 (the host's roottests, (h)): a role ID starting PVE, in any case, is the schema's 400, before whether
    # it is there; Administrator holds every privilege VE 9.2 defines.
    for named in ("PVEAuditor", "pveMine"):
        answer = _answer(fleet, "POST", "access/roles", roleid=named, privs="VM.Audit")
        assert (answer["status"], json.loads(answer["body"])["errors"]) == (400, {"roleid": SAID["ROLE_NAMESPACE"]})
    _ok(fleet, "PUT", "access/acl", path="/", roles="Administrator", users="engine@pve")
    assert len(_permissions(fleet, whole, "/vms/9010")["/vms/9010"]) == 47


@pytest.mark.parametrize("privilege", ["VM.Monitor", "VM.Audt", "Everything"])
def test_a_role_takes_only_the_privileges_proxmox_ve_9_defines(fleet: str, privilege: str) -> None:
    """Experiment 6 (the host's roottests, (i)): the schema's 400 under privs."""
    answer = _answer(fleet, "POST", "access/roles", roleid="Typo", privs=f"VM.Audit,{privilege}")
    said = {"privs": SAID["INVALID_PRIVILEGE"].format(privilege=privilege)}
    assert (answer["status"], json.loads(answer["body"])["errors"]) == (400, said)
    assert _call(fleet, "PUT", "access/acl", path="/vms", roles="Typo", users="root@pam")[1].endswith("does not exist")


def test_a_regenerated_token_s_old_secret_is_refused(fleet: str) -> None:
    _user(fleet, "engine@pve", "VM.Audit")
    full_id, old = _token(fleet, "engine@pve", "aw", comment="the engine's")
    assert _ok(fleet, "PUT", "access/users/engine@pve/token/aw", comment="kept") == {
        "privsep": 1,
        "expire": 0,
        "comment": "kept",
    }
    changed = _ok(fleet, "PUT", "access/users/engine@pve/token/aw", regenerate=1, delete="comment")
    assert changed["full-tokenid"] == full_id and changed["value"] != old and "comment" not in changed, changed
    assert _call(fleet, "GET", "version", (full_id, old)) == (401, SAID["AUTH_FAILED"])
    assert _call(fleet, "GET", "version", (full_id, changed["value"]))[0] == 200
    # Today's secret is no secret of a token made through the API.
    assert _call(fleet, "GET", "version", (full_id, PVE_SECRET))[0] == 401


def test_a_token_past_its_expiry_is_refused(fleet: str) -> None:
    _user(fleet, "engine@pve", "VM.Audit")
    lasting = _token(fleet, "engine@pve", "lasting", expire=int(time.time()) + 3600)
    ended = _token(fleet, "engine@pve", "ended", expire=int(time.time()) - 1)
    assert _call(fleet, "GET", "version", lasting)[0] == 200
    assert _call(fleet, "GET", "version", ended) == (401, SAID["AUTH_FAILED"])


def test_a_pool_s_id_comment_and_listing_are_answered_as_proxmox_answered_them(fleet: str) -> None:
    """Experiment 6 (the host's roottests, (l); auth/pool-writes): a bad ID, a nested one under no parent and a type
    without poolid are the schema's 400 or create_pool's 500; the deprecated POST is 501; an empty comment removes the
    key."""
    for poolid in ("x6 bad", "x6:bad"):
        answer = _answer(fleet, "POST", "pools", poolid=poolid)
        errors = {"poolid": SAID["POOL_ID_REFUSED"].format(pool=poolid)}
        assert (answer["status"], json.loads(answer["body"])["errors"]) == (400, errors), poolid
    said = "create pool failed: " + SAID["POOL_NO_PARENT"].format(parent="x6", pool="x6/bad")
    assert _call(fleet, "POST", "pools", poolid="x6/bad") == (500, said)
    _ok(fleet, "POST", "pools", poolid="x6", comment="kept")
    _ok(fleet, "POST", "pools", poolid="x6/nested")
    answer = _answer(fleet, "GET", "pools", type="qemu")
    assert (answer["status"], json.loads(answer["body"])["errors"]) == (400, {"poolid": SAID["POOL_TYPE_ALONE"]})
    assert _call(fleet, "POST", "pools/x6") == (501, SAID["NOT_IMPLEMENTED"].format(method="POST", path="/pools/x6"))
    _ok(fleet, "PUT", "pools", poolid="x6", comment="")
    assert _ok(fleet, "GET", "pools", poolid="x6") == [{"poolid": "x6", "members": []}]


def test_an_acl_path_a_token_id_and_another_s_permissions_are_refused_as_proxmox_refused_them(fleet: str) -> None:
    """Experiment 6 (the host's roottests and pveum, (l); auth/permissions, auth/token-api): an ACL path Proxmox does
    not know and a token ID its pattern refuses are the schema's 400; a made token asking another user's permissions, or
    its own user's, is the 403 on /access; a made token is refused every call on tokens."""
    _user(fleet, "engine@pve", "VM.Audit")
    answer = _answer(fleet, "PUT", "access/acl", path="/x6bogus", roles="NoAccess", users="engine@pve")
    errors = {"path": SAID["ACL_PATH_REFUSED"].format(path="/x6bogus")}
    assert (answer["status"], json.loads(answer["body"])["errors"]) == (400, errors)
    for name in ("9aw", "a", "a!b"):
        answer = _answer(fleet, "POST", f"access/users/engine@pve/token/{name}")
        assert (answer["status"], list(json.loads(answer["body"])["errors"])) == (400, ["tokenid"]), name
    token = _token(fleet, "engine@pve", "aw")
    for user in ("root@pam", "engine@pve"):
        refused = _call(fleet, "GET", "access/permissions", token, userid=user)
        assert refused == _refused("/access", SAID["DECLARED_AUDIT"]), user
    for method, name in (("POST", "x6"), ("PUT", "aw")):
        assert _call(fleet, method, f"access/users/engine@pve/token/{name}", token) == _refused_any(), method


def test_a_made_token_is_refused_in_proxmox_s_words_while_its_user_is_expired_or_disabled(fleet: str) -> None:
    """Experiment 6 (auth/secrets, auth/expiry): 401 Authentication failed!, the body empty; no token at
    all, 401 No ticket."""
    _user(fleet, "engine@pve", "VM.Audit")
    token = _token(fleet, "engine@pve", "aw")
    for change, back in (({"expire": int(time.time()) - 1}, {"expire": 0}), ({"enable": 0}, {"enable": 1})):
        _ok(fleet, "PUT", "access/users/engine@pve", **change)
        answer = _answer(fleet, "GET", "version", auth=token)
        assert (answer["status"], answer["reason"], answer["body"]) == (401, SAID["AUTH_FAILED"], ""), change
        _ok(fleet, "PUT", "access/users/engine@pve", **back)
        assert _call(fleet, "GET", "version", token)[0] == 200
    tokenless = _answer(fleet, "GET", "version", auth=("", ""))
    assert (tokenless["status"], tokenless["reason"]) == (401, SAID["NO_TICKET"])


def test_a_refusal_s_body_says_its_words_again_as_its_message(fleet: str) -> None:
    """Experiment 6 (auth/400, notes/size): reason and a newline; a 400's message Proxmox's own, its data null."""
    answer = _answer(fleet, "DELETE", "pools", poolid="absent")
    assert json.loads(answer["body"]) == {"data": None, "message": answer["reason"] + "\n"}
    answer = _answer(fleet, "POST", "pools", poolid="x6 bad")
    assert json.loads(answer["body"])["message"] == SAID["PARAMETERS_REFUSED"] + "\n"


def test_a_deleted_vm_s_acl_entries_go_with_it(fleet: str) -> None:
    """Experiment 6 (outside/noaccess, (k)): a VM made again at its VMID holds none of them; an entry on another VM's
    path stays."""
    _user(fleet, "engine@pve", "VM.Audit", path="/vms/9012")
    _ok(fleet, "PUT", "access/acl", path="/vms/9010", roles="engine-role", users="engine@pve")
    token = _token(fleet, "engine@pve", "aw", privsep=0)
    assert _task(fleet, _ok(fleet, "DELETE", "nodes/pve/qemu/9012"))["exitstatus"] == "OK"
    _ok(fleet, "POST", CLONE, newid=9012, name="again")
    assert _permissions(fleet, token, "/vms/9012") == {"/vms/9012": {}}
    assert _permissions(fleet, token, "/vms/9010") == {"/vms/9010": {"VM.Audit": 1}}


def test_sdn_is_listed_empty_to_every_token(fleet: str) -> None:
    """Experiment 6 (reads/full, reads/pool): a host with no SDN zone."""
    _user(fleet, "engine@pve", "VM.Audit")
    assert _ok(fleet, "GET", "cluster/resources", type="sdn") == []
    assert _ok(fleet, "GET", "cluster/resources", _token(fleet, "engine@pve", "aw"), type="sdn") == []


def test_today_s_tokens_are_answered_by_the_fixture_table_and_the_whole_role_as_before(fleet: str) -> None:
    # Whatever the ACL entries hold, which answer only the tokens made through the API.
    _user(fleet, "ansible@pve", "VM.Audit")
    agent = {"VM.GuestAgent.Audit": 1}
    assert _permissions(fleet, TODAYS, "/vms") == {"/vms": {**dict.fromkeys(ROLE, 1), **agent}}
    noagent = ("ansible@pve!noagent", PVE_SECRET)
    assert _permissions(fleet, noagent, "/vms") == {"/vms": dict.fromkeys(ROLE, 1)}
    assert _call(fleet, "GET", "nodes/pve/qemu/9010/agent/network-get-interfaces", noagent)[0] == 403
    _pve(fleet, "PUT", "fake/privileges", token="ansible", path="/vms", privs="VM.Audit,VM.Clone:0")
    assert _permissions(fleet, TODAYS, "/vms") == {"/vms": {"VM.Audit": 1, "VM.Clone": 0}}
    assert _permissions(fleet, TODAYS) == {"/vms": {"VM.Audit": 1, "VM.Clone": 0}}
    _pve(fleet, "PUT", "fake/privileges", token="ansible", path="/nodes/pve", privs="")
    assert _permissions(fleet, TODAYS, "/nodes/pve") == {}


def test_the_engine_s_pool_user_and_one_token_are_seeded_on_request(tmp_path: Path) -> None:
    for base in fake_fleet(tmp_path, engine=True):
        token = engine_token(tmp_path)
        assert token[0] == "agent-warehouse@pve!aw"
        # The role holds what the engine's table needs on its pool, which init grants (E1).
        held = dict.fromkeys(privileges.needed("pool"), 1)
        assert _permissions(base, token, f"/pool/{ENGINE_POOL}") == {f"/pool/{ENGINE_POOL}": held}
        assert _permissions(base, token, "/vms") == {"/vms": {}}
        (pool,) = _ok(base, "GET", "pools", token, poolid=ENGINE_POOL)
        assert pool["members"] == [] and pool["comment"]
    # Off, the default, nothing of it is made.
    (tmp_path / "plain").mkdir()
    for base in fake_fleet(tmp_path / "plain"):
        assert _ok(base, "GET", "pools") == []


# ------------------------------------------------------------- a VM's configuration, its clones, its tasks ---
# What the fake says where it refuses, as it says it: the constants at its top, which experiment 6 corrects (A21).
SAID = {
    target.id: node.value.value
    for node in ast.parse((FAKES / "fake_pve_api.py").read_text()).body
    if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)
    for target in node.targets
    if isinstance(target, ast.Name)
}
CONFIG = "nodes/pve/qemu/9012/config"
CLONE = "nodes/pve/qemu/9000/clone"


def _answer(base: str, method: str, endpoint: str, *, auth: tuple[str, str] = TODAYS, **params) -> dict:
    """One request as the token auth gives, today's unless told, its answer whole: the status, the reason, the
    Content-Type and the body."""
    address = urllib.parse.urlsplit(base)
    unverified = ssl.create_default_context()
    unverified.check_hostname = False
    unverified.verify_mode = ssl.CERT_NONE
    connection = http.client.HTTPSConnection(address.hostname, address.port, timeout=30, context=unverified)
    form = urllib.parse.urlencode(params)
    headers = {"Authorization": f"PVEAPIToken={auth[0]}={auth[1]}"}
    try:
        if method in ("GET", "HEAD", "DELETE"):
            connection.request(method, f"/api2/json/{endpoint}" + (f"?{form}" if form else ""), headers=headers)
        else:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            connection.request(method, f"/api2/json/{endpoint}", body=form, headers=headers)
        answer = connection.getresponse()
        body = answer.read().decode()
    finally:
        connection.close()
    return {"status": answer.status, "reason": answer.reason, "type": answer.getheader("Content-Type"), "body": body}


def _task(base: str, upid: str, part: str = "status") -> object:
    return _ok(base, "GET", f"nodes/pve/tasks/{upid}/{part}")


def _outcome(base: str, upid: str) -> dict:
    """A task's status, its exit status once it has stopped, and its UPID, from one poll of its status."""
    status = _task(base, upid)
    return {key: status[key] for key in ("status", "exitstatus", "upid") if key in status}


def _tasks(directory: Path) -> dict:
    """Every task the fake in directory made, by its UPID, as its tasks.json records them."""
    return json.loads((directory / "pve" / "tasks.json").read_text())


def test_a_write_with_a_stale_digest_is_refused_and_changes_nothing(fleet: str) -> None:
    stale = _ok(fleet, "GET", CONFIG)["digest"]
    # A write that sends no digest is taken, as it always was.
    _ok(fleet, "PUT", CONFIG, cores=3)
    now = _ok(fleet, "GET", CONFIG)
    assert now["digest"] != stale
    for method in ("PUT", "POST"):
        refused = _call(fleet, method, CONFIG, digest=stale, memory=1024, delete="cores")
        assert refused == (SAID["DIGEST_REFUSED_STATUS"], SAID["DIGEST_REFUSED"])
    assert _ok(fleet, "GET", CONFIG) == now


def test_a_write_with_the_digest_a_read_gave_is_taken_and_the_digest_never_kept(fleet: str, tmp_path: Path) -> None:
    for method, cores in (("PUT", 5), ("POST", 7)):
        _ok(fleet, method, CONFIG, digest=_ok(fleet, "GET", CONFIG)["digest"], cores=cores)
    assert _ok(fleet, "GET", CONFIG)["cores"] == "7"
    kept = json.loads((tmp_path / "pve" / "state.json").read_text())["9012"]["config"]
    assert "digest" not in kept and kept["cores"] == "7"


def test_of_two_writers_that_read_the_same_configuration_the_second_is_refused(fleet: str) -> None:
    first, second = _ok(fleet, "GET", CONFIG)["digest"], _ok(fleet, "GET", CONFIG)["digest"]
    _ok(fleet, "PUT", CONFIG, digest=first, description="the first's")
    refused = _call(fleet, "PUT", CONFIG, digest=second, description="the second's")
    assert refused == (SAID["DIGEST_REFUSED_STATUS"], SAID["DIGEST_REFUSED"])
    assert _ok(fleet, "GET", CONFIG)["description"] == "the first's"


def test_a_description_is_kept_as_sent_and_refused_past_proxmox_s_8192_characters(fleet: str) -> None:
    """Experiment 6 (notes/size, notes/clone-description): counted in characters, not bytes; a clone's description is
    held to no limit, as clone_vm's parameter has none."""
    record = "agent-warehouse: vm\nstage: finished"
    _ok(fleet, "PUT", CONFIG, description=record)
    assert _ok(fleet, "GET", CONFIG)["description"] == record
    most = "é" * SAID["NOTES_MOST"]
    assert SAID["NOTES_MOST"] == 8192
    _ok(fleet, "PUT", CONFIG, description=most)
    said = {"description": SAID["NOTES_REFUSED"].format(limit=8192)}
    for method in ("PUT", "POST"):
        answer = _answer(fleet, method, CONFIG, description=most + ".")
        assert (answer["status"], answer["reason"]) == (SAID["NOTES_REFUSED_STATUS"], SAID["PARAMETERS_REFUSED"])
        message = SAID["PARAMETERS_REFUSED"] + "\n"
        assert json.loads(answer["body"]) == {"data": None, "errors": said, "message": message}
    assert _ok(fleet, "GET", CONFIG)["description"] == most
    _ok(fleet, "POST", CLONE, newid=9020, name="noted", description=most + ".")
    assert _ok(fleet, "GET", "nodes/pve/qemu/9020/config")["description"] == most + "."


def test_a_description_is_read_back_without_its_trailing_white_space(fleet: str) -> None:
    record = "agent-warehouse: vm\nstage: finished"
    for method, ending in (("PUT", "\n"), ("POST", " \n\t\n")):
        _ok(fleet, method, CONFIG, description=record + ending)
        assert _ok(fleet, "GET", CONFIG)["description"] == record
    # A clone's too, and white space inside it stays.
    _ok(fleet, "POST", CLONE, newid=9020, name="noted", description=" two\n\nlines\n")
    assert _ok(fleet, "GET", "nodes/pve/qemu/9020/config")["description"] == " two\n\nlines"


def test_a_clone_carries_a_pool_and_a_description_and_by_default_its_source_s_tags(fleet: str) -> None:
    _ok(fleet, "POST", "pools", poolid="fleet")
    record = "agent-warehouse: vm\nstage: cloning"
    _ok(fleet, "POST", "nodes/pve/qemu/9010/clone", newid=9020, name="recorded", pool="fleet", description=record)
    config = _ok(fleet, "GET", "nodes/pve/qemu/9020/config")
    assert (config["description"], config["tags"], "lock" in config) == (record, "agent-warehouse", False)
    assert [m["vmid"] for m in _ok(fleet, "GET", "pools", poolid="fleet")[0]["members"]] == [9020]
    # Given none, its source's description and tags, as the host's clone took them (notes/inherit).
    _ok(fleet, "PUT", "nodes/pve/qemu/9010/config", description="the source's notes")
    _ok(fleet, "POST", "nodes/pve/qemu/9010/clone", newid=9021, name="plain")
    plain = _ok(fleet, "GET", "nodes/pve/qemu/9021/config")
    assert (plain["description"], plain["tags"]) == ("the source's notes", "agent-warehouse")
    # A fixture's clone takes neither its source's tags nor its description; one given is still kept.
    assert _pve(fleet, "PUT", "fake/clone-inherits", tags=0, description=0)["data"] == {"tags": 0, "description": 0}
    _ok(fleet, "POST", "nodes/pve/qemu/9010/clone", newid=9022, name="bare")
    _ok(fleet, "POST", "nodes/pve/qemu/9010/clone", newid=9023, name="noted", description=record)
    bare, noted = (_ok(fleet, "GET", f"nodes/pve/qemu/{vmid}/config") for vmid in (9022, 9023))
    assert not {"tags", "description"} & set(bare) and noted["description"] == record and "tags" not in noted


def test_a_clone_never_lands_on_a_vmid_that_is_taken_nor_one_a_running_clone_holds(fleet: str) -> None:
    _ok(fleet, "POST", CLONE, newid=9020, name="first")
    before = _ok(fleet, "GET", "nodes/pve/qemu/9020/config")
    assert _call(fleet, "POST", CLONE, newid=9020, name="second") == (500, SAID["CLONE_EXISTS"].format(newid=9020))
    assert _ok(fleet, "GET", "nodes/pve/qemu/9020/config") == before
    # A running clone's worker has made the VM's configuration file, which the call's check reads.
    _pve(fleet, "PUT", "fake/task-polls", polls=1)
    _ok(fleet, "POST", CLONE, newid=9021, name="running")
    assert _call(fleet, "POST", CLONE, newid=9021, name="behind") == (500, SAID["CLONE_EXISTS"].format(newid=9021))
    assert _ok(fleet, "GET", "nodes/pve/qemu/9021/config")["description"] == SAID["CLONE_PLACEHOLDER"]


def _vms(base: str) -> dict:
    """Every guest the cluster lists, by its VMID: its type, its node and its name, where it is listed with one."""
    return {vm["vmid"]: (vm["type"], vm["node"], vm.get("name")) for vm in _ok(base, "GET", "cluster/resources")}


def test_of_two_clones_onto_one_vmid_in_a_race_both_get_a_task_and_only_the_loser_s_fails(fleet: str) -> None:
    # The loser's call was checked before the winner's worker made the VM: both answered a UPID.
    _pve(fleet, "PUT", "fake/task-polls", polls=1)
    assert _pve(fleet, "PUT", "fake/clone-race")["data"] == {"clone": 1, "config": 1}
    winner = _ok(fleet, "POST", CLONE, newid=9020, name="winner")
    loser = _ok(fleet, "POST", CLONE, newid=9020, name="loser")
    # While the winner's clone runs, the loser's worker waits for the new VM's lock, and gives up.
    timeout = SAID["CLONE_LOCK_TIMEOUT"].format(newid=9020)
    assert [_task(fleet, loser)["status"] for _ in range(2)] == ["running", "stopped"]
    assert _outcome(fleet, loser) == {"status": "stopped", "exitstatus": timeout, "upid": loser}
    # Its worker waited for the winner's file lock first (experiment 6, refuse/race).
    assert _task(fleet, loser, "log") == [{"n": 1, "t": SAID["LOCK_WAIT"]}, {"n": 2, "t": f"TASK ERROR: {timeout}"}]
    assert [_task(fleet, winner)["status"] for _ in range(2)] == ["running", "stopped"]
    assert _task(fleet, winner)["exitstatus"] == "OK"
    # Once the winner's clone has ended, the loser's worker finds its file: the call's words, in the task.
    _pve(fleet, "PUT", "fake/task-polls", polls=0)
    _pve(fleet, "PUT", "fake/clone-race")
    late = _ok(fleet, "POST", CLONE, newid=9020, name="late")
    assert _task(fleet, late)["exitstatus"] == SAID["CLONE_EXISTS"].format(newid=9020)
    # Exactly one VM at 9020, the winner's, as it was made; and the switch is spent.
    assert _vms(fleet)[9020] == ("qemu", "pve", "winner")
    config = _ok(fleet, "GET", "nodes/pve/qemu/9020/config")
    assert (config["name"], "lock" in config) == ("winner", False)
    assert _call(fleet, "POST", CLONE, newid=9020, name="refused") == (500, SAID["CLONE_EXISTS"].format(newid=9020))


def test_a_clone_onto_a_vmid_a_container_or_another_node_s_vm_holds_passes_the_call_and_fails_in_its_task(
    fleet: str, tmp_path: Path
) -> None:
    assert SAID["CLONE_TAKEN_IN_TASK"] is True
    before = _vms(fleet)
    for newid, kind, node in [(9003, "CT", "pve"), (8000, "VM", "pve2")]:
        upid = _ok(fleet, "POST", CLONE, newid=newid, name="elsewhere")
        taken = SAID["CLONE_TAKEN"].format(kind=kind, newid=newid, node=node)
        assert _outcome(fleet, upid) == {"status": "stopped", "exitstatus": taken, "upid": upid}
        assert _tasks(tmp_path)[upid]["type"] == "qmclone"
    assert _vms(fleet) == before
    # The clone-race switch is no part of it, and stays for the clone it is for.
    _pve(fleet, "PUT", "fake/clone-race")
    upid = _ok(fleet, "POST", CLONE, newid=9003, name="elsewhere")
    assert _task(fleet, upid)["exitstatus"] == SAID["CLONE_TAKEN"].format(kind="CT", newid=9003, node="pve")
    raced = _ok(fleet, "POST", CLONE, newid=9010, name="raced")
    assert _task(fleet, raced)["exitstatus"] == SAID["CLONE_EXISTS"].format(newid=9010)


def test_a_post_that_lost_a_race_is_answered_a_task_that_fails_and_writes_nothing(fleet: str) -> None:
    stale = _ok(fleet, "GET", CONFIG)["digest"]
    _ok(fleet, "PUT", CONFIG, cores=3)
    _pve(fleet, "PUT", "fake/clone-race")
    upid = _ok(fleet, "POST", CONFIG, digest=stale, cores=5)
    assert _outcome(fleet, upid) == {"status": "stopped", "exitstatus": SAID["DIGEST_REFUSED"], "upid": upid}
    # It took the VM's file lock before it read the digest (experiment 6, locks/two-posts).
    assert [line["t"] for line in _task(fleet, upid, "log")] == [
        SAID["LOCK_WAIT"],
        SAID["LOCK_GOT"],
        f"TASK ERROR: {SAID['DIGEST_REFUSED']}",
    ]
    assert _ok(fleet, "GET", CONFIG)["cores"] == "3"
    # The switch is spent, and a PUT is never taken so: it is written in the call.
    refused = (SAID["DIGEST_REFUSED_STATUS"], SAID["DIGEST_REFUSED"])
    assert _call(fleet, "POST", CONFIG, digest=stale, cores=5) == refused
    _pve(fleet, "PUT", "fake/clone-race")
    assert _call(fleet, "PUT", CONFIG, digest=stale, cores=5) == refused


def test_the_race_switch_arms_what_it_is_given_and_disarms_what_it_is_given_0(fleet: str) -> None:
    assert _pve(fleet, "PUT", "fake/clone-race", config=0)["data"] == {"clone": 1, "config": 0}
    stale = _ok(fleet, "GET", CONFIG)["digest"]
    _ok(fleet, "PUT", CONFIG, cores=3)
    refused = (SAID["DIGEST_REFUSED_STATUS"], SAID["DIGEST_REFUSED"])
    assert _call(fleet, "POST", CONFIG, digest=stale, cores=5) == refused
    # The armed clone disarmed, unspent: a clone onto a taken VMID is refused at the call again.
    assert _pve(fleet, "PUT", "fake/clone-race", clone=0, config=0)["data"] == {"clone": 0, "config": 0}
    assert _call(fleet, "POST", CLONE, newid=9010, name="raced") == (500, SAID["CLONE_EXISTS"].format(newid=9010))


def test_a_post_s_task_checks_the_digest_and_the_lock_again_when_it_ends_so_a_write_made_since_stands(
    fleet: str,
) -> None:
    _pve(fleet, "PUT", "fake/task-polls", polls=1)
    digest = _ok(fleet, "GET", CONFIG)["digest"]
    upid = _ok(fleet, "POST", CONFIG, digest=digest, description="the POST's")
    # While its task runs, a read gives the configuration as it was, and a PUT with that digest is taken.
    assert _ok(fleet, "GET", CONFIG)["digest"] == digest
    _ok(fleet, "PUT", CONFIG, digest=digest, description="the PUT's")
    assert _task(fleet, upid)["status"] == "running"
    assert _outcome(fleet, upid) == {"status": "stopped", "exitstatus": SAID["DIGEST_REFUSED"], "upid": upid}
    assert _ok(fleet, "GET", CONFIG)["description"] == "the PUT's"
    # One that sends no digest meets a lock a deletion took since.
    cores = _ok(fleet, "GET", CONFIG)["cores"]
    unchecked = _ok(fleet, "POST", CONFIG, cores=4)
    _ok(fleet, "DELETE", "nodes/pve/qemu/9012")
    _task(fleet, unchecked)
    locked = SAID["LOCKED"].format(lock=SAID["DELETION_LOCK"])
    assert _outcome(fleet, unchecked) == {"status": "stopped", "exitstatus": locked, "upid": unchecked}
    assert _ok(fleet, "GET", CONFIG)["cores"] == cores
    # One whose VM was deleted while it ran: Proxmox's worker finds no configuration file, and says so. A running VM
    # is never deleted, so alpha is stopped first.
    _pve(fleet, "PUT", "fake/task-polls", polls=0)
    _ok(fleet, "POST", "nodes/pve/qemu/9010/status/stop")
    _pve(fleet, "PUT", "fake/task-polls", polls=1)
    posted = _ok(fleet, "POST", "nodes/pve/qemu/9010/config", cores=8)
    deletion = _ok(fleet, "DELETE", "nodes/pve/qemu/9010")
    assert _pve(fleet, "PUT", "fake/task-end", upid=deletion)["data"] == [deletion]
    gone = "Configuration file 'nodes/pve/qemu-server/9010.conf' does not exist"
    assert [_task(fleet, posted)["status"] for _ in range(2)] == ["running", "stopped"]
    assert _outcome(fleet, posted) == {"status": "stopped", "exitstatus": gone, "upid": posted}
    # With nothing in between, it writes when it ends, its digest still the configuration's.
    beta = "nodes/pve/qemu/9011/config"
    upid = _ok(fleet, "POST", beta, digest=_ok(fleet, "GET", beta)["digest"], cores=6)
    assert _ok(fleet, "GET", beta)["cores"] == cores
    assert [_task(fleet, upid)["status"] for _ in range(2)] == ["running", "stopped"]
    assert (_task(fleet, upid)["exitstatus"], _ok(fleet, "GET", beta)["cores"]) == ("OK", "6")


def test_a_clone_joins_its_pool_when_its_task_ends_and_a_failed_one_never_does(fleet: str) -> None:
    _ok(fleet, "POST", "pools", poolid="fleet")
    _pve(fleet, "PUT", "fake/task-polls", polls=1)
    upid = _ok(fleet, "POST", CLONE, newid=9020, name="pooled", pool="fleet")

    def members() -> list[int]:
        return [m["vmid"] for m in _ok(fleet, "GET", "pools", poolid="fleet")[0]["members"]]

    def listed() -> dict:
        return {vm["vmid"]: vm for vm in _ok(fleet, "GET", "cluster/resources")}[9020]

    assert members() == [] and "pool" not in listed()
    assert [_task(fleet, upid)["status"] for _ in range(2)] == ["running", "stopped"]
    assert members() == [9020] and listed()["pool"] == "fleet"
    _pve(fleet, "PUT", "fake/task-fail", error="clone failed: no space left on device", type="qmclone")
    failed = _ok(fleet, "POST", CLONE, newid=9021, name="failing", pool="fleet")
    assert _pve(fleet, "PUT", "fake/task-end", upid=failed)["data"] == [failed]
    assert members() == [9020]


def test_task_end_ends_running_tasks_nobody_polls_as_their_workers_would(fleet: str, tmp_path: Path) -> None:
    _pve(fleet, "PUT", "fake/task-polls", polls=5)
    clone = _ok(fleet, "POST", CLONE, newid=9020, name="orphaned")
    assert _ok(fleet, "GET", "nodes/pve/qemu/9020/config")["lock"] == SAID["CLONE_LOCK"]
    # The run that made it is gone; its clone ends on the host all the same, and its lock goes.
    assert _pve(fleet, "PUT", "fake/task-end", upid=clone)["data"] == [clone]
    assert "lock" not in _ok(fleet, "GET", "nodes/pve/qemu/9020/config")
    assert _outcome(fleet, clone) == {"status": "stopped", "exitstatus": "OK", "upid": clone}
    assert _tasks(tmp_path)[clone]["polls"] == 0
    # With no upid, every running task: a start and a deletion, each with what it does when it ends.
    start = _ok(fleet, "POST", "nodes/pve/qemu/9012/status/start")
    deletion = _ok(fleet, "DELETE", "nodes/pve/qemu/9020")
    assert sorted(_pve(fleet, "PUT", "fake/task-end")["data"]) == sorted([start, deletion])
    assert _ok(fleet, "GET", "nodes/pve/qemu/9012/status/current")["status"] == "running"
    assert 9020 not in _vms(fleet)
    assert _pve(fleet, "PUT", "fake/task-end")["data"] == []


def test_a_deletion_that_fails_lets_its_lock_go(fleet: str) -> None:
    _pve(fleet, "PUT", "fake/task-fail", error="disk busy", type="qmdestroy")
    upid = _ok(fleet, "DELETE", "nodes/pve/qemu/9012")
    assert _outcome(fleet, upid) == {"status": "stopped", "exitstatus": "disk busy", "upid": upid}
    assert "lock" not in _ok(fleet, "GET", CONFIG)
    _ok(fleet, "PUT", CONFIG, cores=4)
    assert _ok(fleet, "GET", CONFIG)["cores"] == "4"


def _at_once(base: str, method: str, endpoint: str, sent: list[dict]) -> list[tuple[int, object]]:
    """Each of sent, the parameters of one request, sent to the fake at base from a thread of its own, every thread
    released at one moment; their answers, in sent's order."""
    start, answers = threading.Barrier(len(sent)), [(0, None)] * len(sent)

    def send(i: int) -> None:
        start.wait()
        answers[i] = _call(base, method, endpoint, **sent[i])

    racers = [threading.Thread(target=send, args=(i,)) for i in range(len(sent))]
    for racer in racers:
        racer.start()
    for racer in racers:
        racer.join(timeout=60)
    return answers


def test_the_fake_answers_one_request_at_a_time(fleet: str) -> None:
    """While one request is still being read, another is not answered: the fake's server is single-threaded."""
    address = urllib.parse.urlsplit(fleet)
    unverified = ssl.create_default_context()
    unverified.check_hostname = False
    unverified.verify_mode = ssl.CERT_NONE
    raw = socket.create_connection((address.hostname, address.port), timeout=30)
    with unverified.wrap_socket(raw, server_hostname=address.hostname) as first:
        # Its request line sent, its headers not yet ended.
        first.sendall(b"GET /api2/json/version HTTP/1.0\r\n")
        answered = threading.Event()
        second = threading.Thread(target=lambda: _ok(fleet, "GET", "version") and answered.set())
        second.start()
        assert not answered.wait(2), "a second request was answered while the first was still being read"
        first.sendall(f"Authorization: PVEAPIToken={TODAYS[0]}={TODAYS[1]}\r\n\r\n".encode())
        reply = b""
        while chunk := first.recv(65536):
            reply += chunk
    assert reply.startswith(b"HTTP/1.0 200 "), reply[:80]
    second.join(timeout=30)
    assert answered.is_set()


def test_of_requests_sent_at_once_each_race_has_one_winner(fleet: str) -> None:
    """Four clones onto one VMID, and four writes that read one digest, released together, have one winner each round:
    each check and the write after it are atomic. That the fake serves one request at a time, which makes them so, is
    test_the_fake_answers_one_request_at_a_time's: this test passes under a threaded server too."""
    for newid in range(9020, 9025):
        clones = _at_once(fleet, "POST", CLONE, [{"newid": newid, "name": f"racer-{i}"} for i in range(4)])
        refused = (500, SAID["CLONE_EXISTS"].format(newid=newid))
        won = [i for i, (status, _) in enumerate(clones) if status == 200]
        assert len(won) == 1 and all(clones[i] == refused for i in range(4) if i not in won), clones
        assert _ok(fleet, "GET", f"nodes/pve/qemu/{newid}/config")["name"] == f"racer-{won[0]}"

        # Each round's own words: a write that changes nothing leaves the digest as it was.
        digest = _ok(fleet, "GET", CONFIG)["digest"]
        sent = [{"digest": digest, "description": f"racer-{newid}-{i}"} for i in range(4)]
        writes = _at_once(fleet, "PUT", CONFIG, sent)
        won = [i for i, (status, _) in enumerate(writes) if status == 200]
        refused = (SAID["DIGEST_REFUSED_STATUS"], SAID["DIGEST_REFUSED"])
        assert len(won) == 1 and all(writes[i] == refused for i in range(4) if i not in won), writes
        assert _ok(fleet, "GET", CONFIG)["description"] == f"racer-{newid}-{won[0]}"


def test_while_a_clone_runs_its_new_vm_is_locked_and_a_write_to_its_source_waits_for_the_clone(fleet: str) -> None:
    """A write to the new VM, PUT or POST, is refused as locked: the source's reading (check_lock on lock: clone), as no
    case of experiment 6 wrote to it while it was cloned. A write to the source waits for the clone to end and is
    taken, the host's (locks/during-clone: the source's PUT); the new VM is then unlocked and written."""
    _pve(fleet, "PUT", "fake/task-polls", polls=2)
    upid = _ok(fleet, "POST", CLONE, newid=9020, name="cloning")
    assert _ok(fleet, "GET", "nodes/pve/qemu/9020/config")["lock"] == SAID["CLONE_LOCK"] == "clone"
    locked = (SAID["LOCKED_STATUS"], SAID["LOCKED"].format(lock="clone"))
    for method in ("PUT", "POST"):
        assert _call(fleet, method, "nodes/pve/qemu/9020/config", cores=4) == locked
    assert _ok(fleet, "GET", "nodes/pve/qemu/9020/config").get("cores") != "4"
    _ok(fleet, "PUT", "nodes/pve/qemu/9000/config", description="written while it was cloned")
    assert _outcome(fleet, upid) == {"status": "stopped", "exitstatus": "OK", "upid": upid}
    assert _ok(fleet, "GET", "nodes/pve/qemu/9000/config")["description"] == "written while it was cloned"
    assert "lock" not in _ok(fleet, "GET", "nodes/pve/qemu/9020/config")
    _ok(fleet, "PUT", "nodes/pve/qemu/9020/config", cores=4)


def test_while_a_deletion_runs_its_vm_is_locked_and_a_deletion_of_a_locked_vm_fails_in_its_task(fleet: str) -> None:
    _pve(fleet, "PUT", "fake/task-polls", polls=1)
    upid = _ok(fleet, "DELETE", "nodes/pve/qemu/9012")
    assert _ok(fleet, "GET", CONFIG)["lock"] == SAID["DELETION_LOCK"] == "destroyed"
    locked = SAID["LOCKED"].format(lock="destroyed")
    assert _call(fleet, "PUT", CONFIG, cores=4) == (SAID["LOCKED_STATUS"], locked)
    again = _ok(fleet, "DELETE", "nodes/pve/qemu/9012")
    assert _outcome(fleet, upid) == {"status": "running", "upid": upid}
    assert _outcome(fleet, upid) == {"status": "stopped", "exitstatus": "OK", "upid": upid}
    assert _call(fleet, "GET", CONFIG)[0] == 500
    _task(fleet, again)
    assert _outcome(fleet, again) == {"status": "stopped", "exitstatus": locked, "upid": again}
    assert _task(fleet, again, "log") == [{"n": 1, "t": f"TASK ERROR: {locked}"}]


def test_a_task_runs_for_the_polls_a_fixture_sets_and_its_change_is_made_when_it_ends(
    fleet: str, tmp_path: Path
) -> None:
    _pve(fleet, "PUT", "fake/task-polls", polls=3)
    upid = _ok(fleet, "POST", "nodes/pve/qemu/9012/status/start")
    for _ in range(3):
        assert _outcome(fleet, upid) == {"status": "running", "upid": upid}
        assert _ok(fleet, "GET", "nodes/pve/qemu/9012/status/current")["status"] == "stopped"
        assert _task(fleet, upid, "log") == []
    assert _outcome(fleet, upid) == {"status": "stopped", "exitstatus": "OK", "upid": upid}
    assert _ok(fleet, "GET", "nodes/pve/qemu/9012/status/current")["status"] == "running"
    assert _task(fleet, upid, "log") == [{"n": 1, "t": "TASK OK"}]
    assert _ok(fleet, "GET", f"nodes/pve/tasks/{upid}/log", start=1) == []
    recorded = _tasks(tmp_path)[upid]
    assert recorded == {
        "type": "qmstart",
        "owner": "ansible@pve!ansible",
        "vmid": 9012,
        "status": "stopped",
        "polls": 0,
        "error": "",
    }
    # A UPID the fake never made: stopped and OK, with an empty log, as it always was.
    never = "UPID:pve:0000FFFF:00000000:00000000:qmtask:65535:root@pam!ansible:"
    assert _outcome(fleet, never) == {"status": "stopped", "exitstatus": "OK", "upid": never}
    assert _task(fleet, never, "log") == []


def test_a_task_ends_with_the_error_a_fixture_planted_and_changes_nothing(fleet: str) -> None:
    failed = "clone failed: no space left on device"
    _pve(fleet, "PUT", "fake/task-fail", error=failed, type="qmclone")
    # A task of another type is not the one planted for.
    started = _ok(fleet, "POST", "nodes/pve/qemu/9012/status/start")
    assert _task(fleet, started)["exitstatus"] == "OK"
    upid = _ok(fleet, "POST", CLONE, newid=9020, name="failing")
    assert _outcome(fleet, upid) == {"status": "stopped", "exitstatus": failed, "upid": upid}
    assert _task(fleet, upid, "log") == [{"n": 1, "t": f"TASK ERROR: {failed}"}]
    # A clone that failed leaves no VM, and the error is the next task's alone.
    assert _call(fleet, "GET", "nodes/pve/qemu/9020/config")[0] == 500
    assert _task(fleet, _ok(fleet, "POST", CLONE, newid=9020, name="made"))["exitstatus"] == "OK"
    # Planted for any type, it ends the next task, whose change is not made.
    _pve(fleet, "PUT", "fake/task-fail", error="stop failed")
    stopped = _ok(fleet, "POST", "nodes/pve/qemu/9012/status/stop")
    assert _task(fleet, stopped)["exitstatus"] == "stop failed"
    assert _ok(fleet, "GET", "nodes/pve/qemu/9012/status/current")["status"] == "running"


def test_a_task_ends_with_the_warnings_a_fixture_planted_a_success_its_change_made(fleet: str, tmp_path: Path) -> None:
    """Proxmox counts a task whose worker logged warnings and went on a success: its exit status says how many, and its
    log each warning, then how many."""
    _pve(fleet, "PUT", "fake/task-warn", warning="iothread is only valid with virtio\nsecond", type="qmstart")
    # A task of another type is not the one planted for.
    other = _ok(fleet, "POST", "nodes/pve/qemu/9011/status/shutdown")
    assert _task(fleet, other)["exitstatus"] == "OK" and "warnings" not in _tasks(tmp_path)[other]
    upid = _ok(fleet, "POST", "nodes/pve/qemu/9012/status/start")
    warned = SAID["TASK_WARNINGS_STATUS"].format(count=2)
    assert _outcome(fleet, upid) == {"status": "stopped", "exitstatus": warned, "upid": upid}
    assert [line["t"] for line in _task(fleet, upid, "log")] == [
        SAID["TASK_WARN"].format(warning="iothread is only valid with virtio"),
        SAID["TASK_WARN"].format(warning="second"),
        SAID["TASK_WARNINGS"].format(count=2),
    ]
    assert _ok(fleet, "GET", "nodes/pve/qemu/9012/status/current")["status"] == "running"
    assert _tasks(tmp_path)[upid]["warnings"] == ["iothread is only valid with virtio", "second"]
    # Planted once: the next task ends OK.
    assert _task(fleet, _ok(fleet, "POST", "nodes/pve/qemu/9012/status/stop"))["exitstatus"] == "OK"
    # With an error planted beside it, the task fails, its warnings logged before its error.
    _pve(fleet, "PUT", "fake/task-warn", warning="first")
    _pve(fleet, "PUT", "fake/task-fail", error="start failed")
    failed = _ok(fleet, "POST", "nodes/pve/qemu/9012/status/start")
    assert _task(fleet, failed)["exitstatus"] == "start failed"
    assert [line["t"] for line in _task(fleet, failed, "log")] == ["WARN: first", "TASK ERROR: start failed"]
    assert _ok(fleet, "GET", "nodes/pve/qemu/9012/status/current")["status"] == "stopped"


def test_a_resize_sent_a_stale_digest_and_a_start_or_resize_of_a_locked_vm_fail_in_their_tasks(fleet: str) -> None:
    """Experiment 6 (locked/backup): a resize with a stale digest is taken and its task fails with the mismatch, one
    sent none checks none; a start and a resize of a VM whose configuration holds a lock are taken and fail in their
    tasks with its words; a digest past the schema's 40 characters is its 400."""
    resize = "nodes/pve/qemu/9012/resize"
    stale = _ok(fleet, "GET", CONFIG)["digest"]
    _ok(fleet, "PUT", CONFIG, cores=3)
    before = _ok(fleet, "GET", CONFIG)
    upid = _ok(fleet, "PUT", resize, disk="scsi0", size="+1G", digest=stale)
    assert _task(fleet, upid)["exitstatus"] == SAID["DIGEST_REFUSED"]
    assert _ok(fleet, "GET", CONFIG) == before
    assert _task(fleet, _ok(fleet, "PUT", resize, disk="scsi0", size="+1G"))["exitstatus"] == "OK"
    answer = _answer(fleet, "PUT", resize, disk="scsi0", size="+1G", digest="0" * 41)
    assert (answer["status"], answer["reason"]) == (400, SAID["PARAMETERS_REFUSED"])
    said = {"digest": SAID["DIGEST_TOO_LONG"].format(most=SAID["DIGEST_MOST"])}
    assert json.loads(answer["body"]) == {"data": None, "errors": said, "message": SAID["PARAMETERS_REFUSED"] + "\n"}
    # A clone's new VM is locked while its task runs: a start's or resize's worker checks the lock and fails at once,
    # as locked/backup's did. The source's reading: experiment 6 started and resized no VM under a clone.
    _pve(fleet, "PUT", "fake/task-polls", polls=1)
    clone = _ok(fleet, "POST", CLONE, newid=9020, name="locked")
    _pve(fleet, "PUT", "fake/task-polls", polls=0)
    locked = SAID["LOCKED"].format(lock=SAID["CLONE_LOCK"])
    for endpoint, params in (("status/start", {}), ("resize", {"disk": "scsi0", "size": "+1G"})):
        method = "POST" if endpoint.startswith("status") else "PUT"
        assert _task(fleet, _ok(fleet, method, f"nodes/pve/qemu/9020/{endpoint}", **params))["exitstatus"] == locked
    _pve(fleet, "PUT", "fake/task-end", upid=clone)
    assert _ok(fleet, "GET", "nodes/pve/qemu/9020/status/current")["status"] == "stopped"


def test_a_start_of_a_running_vm_fails_in_its_task_and_its_deletion_is_refused_at_the_call(fleet: str) -> None:
    """Experiment 6 (power/start-then-shutdown): beta runs."""
    upid = _ok(fleet, "POST", "nodes/pve/qemu/9011/status/start")
    assert _task(fleet, upid)["exitstatus"] == SAID["ALREADY_RUNNING"].format(vmid=9011)
    refused = (SAID["DESTROY_RUNNING_STATUS"], SAID["DESTROY_RUNNING"].format(vmid=9011))
    assert _call(fleet, "DELETE", "nodes/pve/qemu/9011") == refused
    assert _task(fleet, _ok(fleet, "POST", "nodes/pve/qemu/9011/status/stop"))["exitstatus"] == "OK"
    assert _task(fleet, _ok(fleet, "DELETE", "nodes/pve/qemu/9011"))["exitstatus"] == "OK"


def test_a_clone_s_new_vm_holds_proxmox_s_placeholder_until_its_worker_writes_what_was_sent(fleet: str) -> None:
    """Experiment 6 (t9/killed-run): while its task runs, the new VM's configuration is the placeholder alone, under
    lock: clone; by the task's first poll, the configuration sent, still locked; when it ends, unlocked."""
    record = "agent-warehouse: vm\nstage: cloning"
    _pve(fleet, "PUT", "fake/task-polls", polls=2)
    upid = _ok(fleet, "POST", CLONE, newid=9020, name="placed", description=record)
    config = "nodes/pve/qemu/9020/config"
    placed = _ok(fleet, "GET", config)
    assert set(placed) == {"description", "lock", "digest"}, placed
    assert (placed["description"], placed["lock"]) == (SAID["CLONE_PLACEHOLDER"], SAID["CLONE_LOCK"])
    assert _task(fleet, upid)["status"] == "running"
    written = _ok(fleet, "GET", config)
    assert (written["description"], written["lock"], written["name"]) == (record, SAID["CLONE_LOCK"], "placed")
    assert [_task(fleet, upid)["status"] for _ in range(2)] == ["running", "stopped"]
    done = _ok(fleet, "GET", config)
    assert (done["description"], "lock" in done) == (record, False)
    # A task ended unpolled writes it too.
    second = _ok(fleet, "POST", CLONE, newid=9021, name="unpolled")
    _pve(fleet, "PUT", "fake/task-end", upid=second)
    assert _ok(fleet, "GET", "nodes/pve/qemu/9021/config")["name"] == "unpolled"


def test_a_task_s_upid_and_status_are_proxmox_s_and_its_log_is_given_whole_for_a_limit_of_0(
    fleet: str, tmp_path: Path
) -> None:
    """Experiment 6 (create/full, small/task-status): the UPID names the task's type, its VM - a clone's source - and
    the token's full ID; a running task's status has every field of its UPID, the user and the token's ID apart, a
    stopped one's its exitstatus too; limit=0 gives the whole log, and a start past its end none, each with the
    total."""
    _pve(fleet, "PUT", "fake/task-polls", polls=1)
    upid = _ok(fleet, "POST", CLONE, newid=9020, name="tasked")
    node, _, _, _, kind, vmid, owner = upid.split(":")[1:8]
    assert (node, kind, vmid, owner) == ("pve", "qmclone", "9000", "ansible@pve!ansible"), upid
    running = _task(fleet, upid)
    fields = {"id", "node", "pid", "pstart", "starttime", "status", "tokenid", "type", "upid", "user"}
    assert set(running) == fields, running
    assert (running["id"], running["user"], running["tokenid"], running["type"]) == (
        "9000",
        "ansible@pve",
        "ansible",
        "qmclone",
    )
    stopped = _task(fleet, upid)
    assert set(stopped) == fields | {"exitstatus"} and stopped["exitstatus"] == "OK", stopped
    _pve(fleet, "PUT", "fake/task-polls", polls=0)
    _pve(fleet, "PUT", "fake/task-warn", warning="one\ntwo")
    warned = _ok(fleet, "POST", "nodes/pve/qemu/9020/status/start")
    whole = _answer(fleet, "GET", f"nodes/pve/tasks/{warned}/log", limit=0)
    assert json.loads(whole["body"]) == {
        "data": [{"n": 1, "t": "WARN: one"}, {"n": 2, "t": "WARN: two"}, {"n": 3, "t": "TASK WARNINGS: 2"}],
        "total": 3,
    }
    past = _answer(fleet, "GET", f"nodes/pve/tasks/{warned}/log", start=5)
    assert json.loads(past["body"]) == {"data": [], "total": 3}
    assert _tasks(tmp_path)[upid]["type"] == "qmclone"


def test_a_new_vm_s_rrddata_is_proxmox_s_error_until_pvestatd_has_seen_it(fleet: str) -> None:
    """Experiment 6 (least/full): a fixture's VM pvestatd has not yet seen."""
    assert isinstance(_ok(fleet, "GET", "nodes/pve/qemu/9012/rrddata", timeframe="day"), list)
    _pve(fleet, "PUT", "fake/rrd-missing", vmid=9012)
    refused = (500, SAID["RRD_MISSING"].format(vmid=9012))
    assert _call(fleet, "GET", "nodes/pve/qemu/9012/rrddata", timeframe="day") == refused


def test_a_path_is_read_as_proxmox_reads_one_decoded_then_split(fleet: str) -> None:
    """Card B28's spellings: a doubled /, an encoded / or a newline at the end reach the configuration, as Proxmox's
    router reads them; ;params on the last part reaches nothing, and writes nothing (review 134)."""
    for spelling in ("nodes/pve/qemu/9012//config", "nodes/pve/qemu/9012%2Fconfig", "nodes/pve/qemu/9012/config%0A"):
        assert _ok(fleet, "GET", spelling)["name"] == "gamma", spelling
    for method, sent in (("GET", {}), ("PUT", {"name": "written"})):
        status, said = _call(fleet, method, "nodes/pve/qemu/9012/config;x", **sent)
        not_routed = SAID["NOT_IMPLEMENTED"].format(method=method, path="/nodes/pve/qemu/9012/config;x")
        assert (status, said) == (501, not_routed), method
    assert _ok(fleet, "GET", "nodes/pve/qemu/9012/config")["name"] == "gamma"


def test_a_form_is_read_as_pve_http_server_reads_one(fleet: str) -> None:
    """Review 12, A28.md: a body's and a query's fields split on & or ;, each value cut at its next unescaped =, as
    decode_urlencoded splits them; an escaped = is the value's."""
    config = "nodes/pve/qemu/9012/config"
    raw = urllib.request.Request(
        f"{fleet}/api2/json/{config}?description=left=right;tags=one",
        data=b"name=first=second;onboot=0&net1=virtio%3DAA:BB,bridge%3Dvmbr0",
        method="PUT",
        headers={"Authorization": f"PVEAPIToken={TODAYS[0]}={TODAYS[1]}"},
    )
    unverified = ssl.create_default_context()
    unverified.check_hostname = False
    unverified.verify_mode = ssl.CERT_NONE
    with urllib.request.urlopen(raw, timeout=10, context=unverified) as answer:
        assert answer.status == 200
    written = _ok(fleet, "GET", config)
    assert (written["description"], written["tags"], written["name"]) == ("left", "one", "first")
    assert (written["onboot"], written["net1"]) == ("0", "virtio=AA:BB,bridge=vmbr0")


@pytest.mark.parametrize(
    ("agent", "running", "stopped"),
    [
        ("0", "AGENT_NOT_RUNNING", "VM_NOT_RUNNING"),
        ("enabled=0", "AGENT_NOT_RUNNING", "VM_NOT_RUNNING"),
        ("enabled=0,fstrim_cloned_disks=1", "AGENT_NOT_RUNNING", "VM_NOT_RUNNING"),
        ("fstrim_cloned_disks=1", "AGENT_NOT_RUNNING", "VM_NOT_RUNNING"),
        ("", "NO_AGENT", "NO_AGENT"),
    ],
)
def test_a_guest_agent_s_call_is_refused_as_assert_agent_available_refuses_it(fleet: str, agent, running, stopped):
    """Experiment 6 (create/full, power/start-then-shutdown): no agent key is NO_AGENT, running or stopped, before
    anything else; an agent turned off is the stopped VM's words, or, running, that the agent does not answer. beta
    runs, its agent up; gamma is stopped."""
    for vmid, said in ((9011, running), (9012, stopped)):
        _ok(fleet, "PUT", f"nodes/pve/qemu/{vmid}/config", **({"agent": agent} if agent else {"delete": "agent"}))
        words = SAID[said].format(vmid=vmid)
        for call in ("network-get-interfaces", "get-osinfo", "get-fsinfo"):
            refused = _call(fleet, "GET", f"nodes/pve/qemu/{vmid}/agent/{call}")
            assert refused == (SAID["AGENT_REFUSED_STATUS"], words), (vmid, call, refused)
    # Turned on again, as the template has it, the agent of the running VM answers.
    _ok(fleet, "PUT", "nodes/pve/qemu/9011/config", agent="1,fstrim_cloned_disks=1")
    assert _call(fleet, "GET", "nodes/pve/qemu/9011/agent/network-get-interfaces")[0] == 200


def test_every_task_is_recorded_with_its_type_the_token_that_made_it_and_its_vm(tmp_path: Path) -> None:
    for base in fake_fleet(tmp_path, engine=True):
        token, vm = engine_token(tmp_path), "nodes/pve/qemu/9020"
        made = [
            _ok(base, "POST", CLONE, token, newid=9020, name="tasked", pool=ENGINE_POOL),
            _ok(base, "POST", f"{vm}/config", token, cores=2),
            _ok(base, "PUT", f"{vm}/resize", token, disk="scsi0", size="+1G"),
            _ok(base, "POST", f"{vm}/status/start", token),
            _ok(base, "POST", f"{vm}/status/stop", token),
            _ok(base, "POST", f"{vm}/template", token),
            _ok(base, "DELETE", vm, token),
        ]
        recorded = _tasks(tmp_path)
        assert [(recorded[upid]["type"], recorded[upid]["vmid"]) for upid in made] == [
            ("qmclone", 9000),
            ("qmconfig", 9020),
            ("resize", 9020),
            ("qmstart", 9020),
            ("qmstop", 9020),
            ("qmtemplate", 9020),
            ("qmdestroy", 9020),
        ]
        assert {recorded[upid]["owner"] for upid in made} == {token[0]}
        # fake_fleet's own, made as today's token.
        assert {task["owner"] for upid, task in recorded.items() if upid not in made} == {"ansible@pve!ansible"}


def test_a_clone_takes_a_storage_its_node_has_and_another_node_where_its_storage_is_shared(fleet: str) -> None:
    _pve(fleet, "PUT", "fake/nodes/pve2", status="online")
    _pve(fleet, "PUT", "fake/storages", node="pve", storages="local-lvm:lvmthin,nas:nfs:shared")
    _pve(fleet, "PUT", "fake/storages", node="pve2", storages="nas:nfs:shared,fast:zfspool")
    _ok(fleet, "POST", CLONE, newid=9020, name="on-nas", full=1, storage="nas")
    assert _ok(fleet, "GET", "nodes/pve/qemu/9020/config")["scsi0"].startswith("nas:vm-9020-disk-0,")
    _ok(fleet, "POST", CLONE, newid=9021, name="moved", full=1, storage="nas", target="pve2")
    assert {vm["vmid"]: vm["node"] for vm in _ok(fleet, "GET", "cluster/resources")}[9021] == "pve2"
    assert _ok(fleet, "GET", "nodes/pve2/qemu/9021/config")["scsi0"].startswith("nas:vm-9021-disk-0,")
    assert {s["storage"]: s["shared"] for s in _ok(fleet, "GET", "nodes/pve/storage")} == {"local-lvm": 0, "nas": 1}
    for given, said in [
        ({"target": "pve9"}, SAID["NO_SUCH_NODE"].format(node="pve9")),
        ({"storage": "tank"}, SAID["NO_SUCH_STORAGE"].format(storage="tank")),
        (
            {"storage": "local-lvm", "target": "pve2"},
            SAID["STORAGE_NOT_ON_NODE"].format(storage="local-lvm", node="pve2"),
        ),
        ({"storage": "fast", "target": "pve2"}, SAID["STORAGE_NOT_SHARED"].format(storage="fast")),
        # The template's disk is on local-lvm, which pve2 does not share.
        ({"target": "pve2"}, SAID["DISK_NOT_SHARED"].format(node="pve2")),
    ]:
        assert _call(fleet, "POST", CLONE, newid=9022, name="refused", full=1, **given) == (500, said), given
    linked = _call(fleet, "POST", CLONE, newid=9022, name="refused", full=0, storage="local-lvm")
    assert linked == (500, SAID["LINKED_STORAGE"])
    assert _call(fleet, "GET", "nodes/pve/qemu/9022/config")[0] == 500


# ---------------------------------------------------------------------- the engine's table, enforced ---
# With PUT /fake/enforce?on=1 the fake holds a made token's every request to lib/claude_vm/pve/privileges.py, deciding
# each by acl_privileges, which answers GET /access/permissions too: so the rules the cases above hold, hold here.
def _enforced(directory: Path, storage: bool = True, bridge: bool = True):
    """The fake with the engine's pool, role, user and token, that token held to the table, and the template and alpha
    members of the pool; with storage, the engine's storage granted as init grants it, and with bridge the template's
    bridge. Its URL, and the token."""
    for base in fake_fleet(directory, engine=True, enforce=True):
        _ok(base, "PUT", "pools", poolid=ENGINE_POOL, vms="9000,9010")
        if storage:
            engine_grant(base, "/storage/local-lvm", ",".join(sorted(privileges.needed("storage"))))
        if bridge:
            engine_grant(base, "/sdn/zones/localnetwork/vmbr0", ",".join(sorted(privileges.needed("bridge"))))
        yield base, engine_token(directory)


@pytest.fixture
def enforced(tmp_path: Path):
    yield from _enforced(tmp_path)


@pytest.fixture
def unbridged(tmp_path: Path):
    """enforced, with nothing granted on the template's bridge."""
    yield from _enforced(tmp_path, bridge=False)


def _refused(path: str, *privileges: str) -> tuple[int, str]:
    """A 403 for want of privilege on path, or of any of privileges there, as Proxmox says it."""
    said = SAID["PRIVILEGES_JOINED"].join(privileges)
    return SAID["PERMISSION_REFUSED_STATUS"], SAID["PERMISSION_REFUSED"].format(path=path, privilege=said)


def _declared(vmid: int) -> tuple[int, str]:
    """A configuration write's first check refused on VM vmid: any of the table's CONFIG_ANY, as Proxmox says it."""
    return _refused(f"/vms/{vmid}", *privileges.CONFIG_ANY)


def _refused_any() -> tuple[int, str]:
    """A 403 for want of what either of two checks asks, a clone's VM.Allocate on its pool's path or its new VM's."""
    return SAID["PERMISSION_REFUSED_STATUS"], SAID["PERMISSION_REFUSED_ANY"]


def _listed(base: str, auth: tuple[str, str]) -> list[int]:
    return sorted(vm["vmid"] for vm in _ok(base, "GET", "cluster/resources", auth, type="vm"))


EVERY_GUEST = [8000, 8001, 9000, 9003, 9010, 9011, 9012]


def test_the_engine_s_token_clones_into_its_pool_reads_and_writes_its_members_and_no_other_vm(enforced) -> None:
    base, token = enforced
    upid = _ok(base, "POST", CLONE, token, newid=9020, name="delta", pool=ENGINE_POOL, description="made")
    # Its own task, which it reads with no privilege on the node.
    assert _ok(base, "GET", f"nodes/pve/tasks/{upid}/status", token)["exitstatus"] == "OK"
    for vmid in (9010, 9020):
        config = f"nodes/pve/qemu/{vmid}/config"
        _ok(base, "PUT", config, token, digest=_ok(base, "GET", config, token)["digest"], description="the record")
        assert _ok(base, "GET", config, token)["description"] == "the record"
    # A VM outside the pool: never listed, read or written.
    assert _listed(base, token) == [9000, 9010, 9020]
    other = "nodes/pve/qemu/9011/config"
    before = _ok(base, "GET", other)
    assert _call(base, "GET", other, token) == _refused("/vms/9011", "VM.Audit")
    assert _call(base, "PUT", other, token, description="not ours") == _declared(9011)
    assert _ok(base, "GET", other) == before


def test_with_vm_audit_on_vms_the_engine_s_token_reads_the_node_s_other_vms_and_writes_none(enforced) -> None:
    base, token = enforced
    engine_grant(base, "/vms", "VM.Audit")
    assert _listed(base, token) == EVERY_GUEST
    other = "nodes/pve/qemu/9011/config"
    assert _ok(base, "GET", other, token)["name"] == "beta"
    assert _call(base, "PUT", other, token, description="not ours") == _declared(9011)
    cloned = _call(base, "POST", "nodes/pve/qemu/9011/clone", token, newid=9020, name="beta-2", pool=ENGINE_POOL)
    assert cloned == _refused("/vms/9011", "VM.Clone")
    # A guest of another pool is listed with no pool named: the token may not audit that pool (PVE/API2/Cluster.pm).
    _ok(base, "POST", "pools", poolid="other")
    _ok(base, "PUT", "pools", poolid="other", vms="9011")
    listed = {vm["vmid"]: vm for vm in _ok(base, "GET", "cluster/resources", token, type="vm")}
    assert "pool" not in listed[9011] and listed[9010]["pool"] == ENGINE_POOL
    assert {vm["vmid"]: vm.get("pool") for vm in _ok(base, "GET", "cluster/resources", type="vm")}[9011] == "other"


def test_a_clone_is_refused_without_each_privilege_it_needs_and_nothing_is_made(tmp_path: Path) -> None:
    """Experiment 6 (least/d-*): a clone's rows in the table's order, the bridge its source's network card is on last
    (least/d-SDN.Use, at the call)."""
    for base, token in _enforced(tmp_path, storage=False, bridge=False):
        _pve(base, "PUT", "fake/storages", node="pve", storages="local-lvm:lvmthin,nas:nfs")
        for given, refused in [
            # No pool named: VM.Allocate on the new VM's own path, which the role on the pool alone does not reach; a
            # pool of no grant: neither its path nor the new VM's.
            ({}, _refused_any()),
            ({"pool": "unmade"}, _refused_any()),
            # The storage named, or with none its source's disk's.
            ({"pool": ENGINE_POOL, "full": 1, "storage": "nas"}, _refused("/storage/nas", "Datastore.AllocateSpace")),
            ({"pool": ENGINE_POOL}, _refused("/storage/local-lvm", "Datastore.AllocateSpace")),
        ]:
            assert _call(base, "POST", CLONE, token, newid=9020, name="refused", **given) == refused, given
        assert 9020 not in _vms(base)
        engine_grant(base, "/storage/local-lvm", "Datastore.AllocateSpace")
        given = {"newid": 9020, "name": "refused", "pool": ENGINE_POOL}
        assert _call(base, "POST", CLONE, token, **given) == _refused("/sdn/zones/localnetwork/vmbr0", "SDN.Use")
        assert 9020 not in _vms(base)
        engine_grant(base, "/sdn/zones/localnetwork/vmbr0", "SDN.Use")
        assert (
            _task(base, _ok(base, "POST", CLONE, token, newid=9020, name="made", pool=ENGINE_POOL))["exitstatus"]
            == "OK"
        )
        assert _vms(base)[9020] == ("qemu", "pve", "made")


def test_a_clone_s_allocate_is_held_on_the_pool_it_names_or_on_its_new_vm_s_path_either_of_which_suffices(
    tmp_path: Path,
) -> None:
    """The clone's declared check is an or of the two (qemu-server's clone_vm): VM.Allocate on /vms/<newid> lets a
    clone into a pool the token holds nothing on, and one that names no pool, where the role on the engine's pool alone
    lets one into that pool only."""
    for base, token in _enforced(tmp_path):
        _ok(base, "POST", "pools", poolid="other")
        for given in ({"pool": "other"}, {}):
            assert _call(base, "POST", CLONE, token, newid=9020, name="refused", **given) == _refused_any(), given
        assert 9020 not in _vms(base)
        engine_grant(base, "/vms", "VM.Allocate")
        for newid, given in ((9020, {"pool": "other"}), (9021, {})):
            assert _task(base, _ok(base, "POST", CLONE, token, newid=newid, name="made", **given))["exitstatus"] == "OK"
        pools = {vm["vmid"]: vm.get("pool") for vm in _ok(base, "GET", "cluster/resources", type="vm")}
        assert (pools[9020], pools[9021]) == ("other", None)


def test_a_configuration_s_write_is_held_key_by_key_to_the_privilege_proxmox_checks_each_with(
    enforced, tmp_path: Path
) -> None:
    """qemu-server's check_vm_modify_config_perm: each key a write sends, or deletes, takes its group's privilege, so a
    token holding VM.Config.Options writes the record's keys and no other, nothing written of a write it refuses;
    nameserver takes VM.Config.Cloudinit or VM.Config.Network; and a key no row of the write covers is refused and
    recorded, whatever the token holds."""
    base, token = enforced
    config = "nodes/pve/qemu/9011/config"
    engine_grant(base, "/vms/9011", "VM.Audit,VM.Config.Options")
    assert _ok(base, "PUT", config, token, description="the record", tags="agent-warehouse") is None
    before = _ok(base, "GET", config)
    for sent, privileges_ in [
        ({"cores": 4}, ("VM.Config.CPU",)),
        ({"memory": 4096}, ("VM.Config.Memory",)),
        ({"ciuser": "dev"}, ("VM.Config.Cloudinit",)),
        ({"ipconfig0": "ip=dhcp"}, ("VM.Config.Cloudinit",)),
        ({"nameserver": "192.0.2.53"}, ("VM.Config.Cloudinit", "VM.Config.Network")),
        ({"delete": "cores"}, ("VM.Config.CPU",)),
        ({"description": "half", "cores": 4}, ("VM.Config.CPU",)),
    ]:
        assert _call(base, "PUT", config, token, **sent) == _refused("/vms/9011", *privileges_), sent
    assert _ok(base, "GET", config) == before
    engine_grant(base, "/vms/9011", "VM.Config.Network")
    assert _ok(base, "PUT", config, token, nameserver="192.0.2.53") is None
    assert _call(base, "PUT", config, token, ciuser="dev") == _refused("/vms/9011", "VM.Config.Cloudinit")
    # A key no row covers: refused though Proxmox would take it from this token (net0, VM.Config.Network).
    for sent, key in [({"net0": "virtio,bridge=vmbr0"}, "net0"), ({"delete": "startup"}, "startup")]:
        said = SAID["NO_KEY"].format(key=key, method="PUT", path=f"/{config}")
        assert _call(base, "PUT", config, token, **sent) == (SAID["PERMISSION_REFUSED_STATUS"], said), sent
    assert _ok(base, "GET", config)["net0"] == before["net0"]
    log = tmp_path / "pve" / "unmatched.log"
    assert _json_lines(log) == [
        {"method": "PUT", "path": f"/{config}", "key": "net0"},
        {"method": "PUT", "path": f"/{config}", "key": "startup"},
    ]
    # Read here: the fixture's end holds it empty.
    log.unlink()


def test_a_node_s_storages_and_bridges_take_either_privilege_and_a_storage_s_content_datastore_audit_alone(
    enforced,
) -> None:
    """Datastore.Audit or Datastore.AllocateSpace on the storage (pve-storage's Status.pm), SDN.Use or SDN.Audit on the
    bridge (pve-manager's Network.pm); the cluster's own listing of storages takes Datastore.Audit alone
    (PVE/API2/Cluster.pm), and so does a storage's content, whose disks experiment 6 found listed with it alone
    (reads/ro, least/d-Datastore.Audit): the table's row, Datastore.Audit, refuses the call to Datastore.AllocateSpace
    alone, which Proxmox answers with no disk."""
    base, token = enforced
    _pve(base, "PUT", "fake/storages", node="pve", storages="local-lvm:lvmthin,nas:nfs,slow:dir")
    _pve(base, "PUT", "fake/bridges", node="pve", bridges="vmbr0,vmbr1,vmbr2")
    engine_grant(base, "/storage/nas", "Datastore.AllocateSpace")
    engine_grant(base, "/sdn/zones/localnetwork/vmbr0", "SDN.Use")
    engine_grant(base, "/sdn/zones/localnetwork/vmbr1", "SDN.Audit")
    assert [s["storage"] for s in _ok(base, "GET", "nodes/pve/storage", token)] == ["local-lvm", "nas"]
    assert [s["storage"] for s in _ok(base, "GET", "cluster/resources", token, type="storage")] == ["local-lvm"]
    assert _call(base, "GET", "nodes/pve/storage/local-lvm/content", token)[0] == 200
    for storage in ("nas", "slow"):
        refused = _refused(f"/storage/{storage}", "Datastore.Audit")
        assert _call(base, "GET", f"nodes/pve/storage/{storage}/content", token) == refused
    assert [bridge["iface"] for bridge in _ok(base, "GET", "nodes/pve/network", token)] == ["vmbr0", "vmbr1"]


def test_a_grant_without_propagate_stops_at_its_path_but_a_pool_s_reaches_its_members(enforced) -> None:
    base, token = enforced
    engine_grant(base, "/vms", "VM.Audit", propagate=False)
    # The role on the pool, again without propagate: it still reaches the pool's members.
    whom = {"users": ENGINE_USER, "tokens": token[0]}
    _ok(base, "PUT", "access/acl", path=f"/pool/{ENGINE_POOL}", roles="AgentWarehouse", propagate=0, **whom)
    assert _ok(base, "GET", "nodes/pve/qemu/9010/config", token)["name"] == "alpha"
    assert _call(base, "GET", "nodes/pve/qemu/9011/config", token) == _refused("/vms/9011", "VM.Audit")
    assert _listed(base, token) == [9000, 9010]


def test_a_role_on_a_member_s_own_path_wins_over_its_pool_s(enforced) -> None:
    base, token = enforced
    _ok(base, "PUT", "access/acl", path="/vms/9010", roles="NoAccess", tokens=token[0])
    assert _call(base, "GET", "nodes/pve/qemu/9010/config", token) == _refused("/vms/9010", "VM.Audit")
    assert _listed(base, token) == [9000]


def test_a_task_is_read_by_its_owner_and_another_s_only_with_sys_audit_on_its_node(enforced) -> None:
    base, token = enforced
    upid = _ok(base, "POST", "nodes/pve/qemu/9012/status/start")
    for part in ("status", "log"):
        assert _call(base, "GET", f"nodes/pve/tasks/{upid}/{part}", token) == _refused("/nodes/pve", "Sys.Audit")
    engine_grant(base, "/nodes/pve", "Sys.Audit")
    assert _ok(base, "GET", f"nodes/pve/tasks/{upid}/status", token)["exitstatus"] == "OK"


def test_a_listing_shows_the_engine_s_token_only_what_its_rows_name_on_each_entry(unbridged) -> None:
    base, token = unbridged
    _pve(base, "PUT", "fake/storages", node="pve", storages="local-lvm:lvmthin,nas:nfs")
    _ok(base, "POST", "pools", poolid="other")
    assert [s["storage"] for s in _ok(base, "GET", "nodes/pve/storage", token)] == ["local-lvm"]
    assert [s["storage"] for s in _ok(base, "GET", "cluster/resources", token, type="storage")] == ["local-lvm"]
    assert [p["poolid"] for p in _ok(base, "GET", "pools", token)] == [ENGINE_POOL]
    assert _ok(base, "GET", "nodes/pve/network", token) == []
    assert not any("maxcpu" in node for node in _ok(base, "GET", "cluster/resources", token, type="node"))
    engine_grant(base, "/sdn/zones/localnetwork/vmbr0", "SDN.Use")
    engine_grant(base, "/nodes/pve", "Sys.Audit")
    assert [bridge["iface"] for bridge in _ok(base, "GET", "nodes/pve/network", token)] == ["vmbr0"]
    nodes = _ok(base, "GET", "cluster/resources", token, type="node")
    assert [node["node"] for node in nodes if "maxcpu" in node] == ["pve"]
    # A member's pool is named, as the token may audit it.
    assert {vm["vmid"]: vm.get("pool") for vm in _ok(base, "GET", "cluster/resources", token)}[9010] == ENGINE_POOL


def _row(name: str, kind: str | None = None, key: str | None = None) -> int:
    """The index in the table of the one row of the call name, checked on kind first, or covering key."""
    (row,) = [
        index
        for index, call in enumerate(privileges.CALLS)
        if call.name == name and (kind is None or call.kinds[:1] == (kind,)) and (key is None or key in call.keys)
    ]
    return row


def test_decided_log_names_every_row_a_request_was_decided_by_and_no_other(enforced, tmp_path: Path) -> None:
    """The both-ways test (tests/unit/test_aw_pve_writes.py) reads which rows the fake decided a request by from its
    decided.log alone, so a fake that logged a row it did not decide would hide a row nothing checks: the log is held
    here, whole, request by request. The cluster's listing of VMs logs the rows it showed its entries by, the VM's and
    its pool's, and not the storage's or the node's it filed; a read logs its row on its path; a write of one key its
    first check, any VM.Config.*, and the row that covers it and no other row of the write; a clone each of its four
    rows on its path, and of a source with no network card three, its bridges' placed on no path; its task, read by
    the token that made it, nothing; a call that needs nothing its row, by nothing; and the pool read its row on the
    pool its poolid names, or with none by the listing."""
    base, token = enforced
    log = tmp_path / "pve" / "decided.log"

    def decided(method: str, endpoint: str, **params) -> tuple[object, list[tuple]]:
        seen = len(_lines(log))
        answer = _ok(base, method, endpoint, token, **params)
        lines = _lines(log)[seen:]
        return answer, sorted((e["row"], e["by"], e["method"], e["path"]) for e in map(json.loads, lines))

    listed = [(_row("resources", "vm"), "listing"), (_row("resources", "pool"), "listing")]
    _, logged = decided("GET", "cluster/resources", type="vm")
    assert logged == sorted((row, by, "GET", "/cluster/resources") for row, by in listed)
    config = "nodes/pve/qemu/9010/config"
    read, logged = decided("GET", config)
    assert logged == [(_row("config"), "path", "GET", f"/{config}")]
    _, logged = decided("PUT", config, digest=read["digest"], cores=2)
    first = privileges.CALLS.index(
        privileges.Call("write_config", "PUT", privileges.CONFIG, privileges.CONFIG_ANY, "vm")
    )
    wrote = [first, _row("write_config", key="cores")]
    assert logged == sorted((row, "path", "PUT", f"/{config}") for row in wrote)
    upid, logged = decided("POST", CLONE, newid=9020, name="delta", pool=ENGINE_POOL)
    clone = [_row("clone", "vm"), _row("clone", "pool"), _row("clone", "storage"), _row("clone", "bridge")]
    assert logged == sorted((row, "path", "POST", f"/{CLONE}") for row in clone)
    _, logged = decided("GET", f"nodes/pve/tasks/{upid}/status")
    assert logged == []
    _ok(base, "PUT", "nodes/pve/qemu/9000/config", delete="net0")
    _, logged = decided("POST", CLONE, newid=9021, name="echo", pool=ENGINE_POOL)
    assert logged == sorted((row, "path", "POST", f"/{CLONE}") for row in clone[:3])
    _, logged = decided("GET", "version")
    assert logged == [(_row("version"), "nothing", "GET", "/version")]
    # The pool read: its row on the pool its poolid names, and with no poolid, as a listing of the pools.
    _, logged = decided("GET", "pools", poolid=ENGINE_POOL)
    assert logged == [(_row("pool"), "path", "GET", "/pools")]
    _, logged = decided("GET", "pools")
    assert logged == [(_row("pool"), "listing", "GET", "/pools")]


def test_a_listing_of_a_type_proxmox_s_schema_refuses_is_a_400_to_a_made_token_and_today_s_keep_their_answer(
    enforced,
) -> None:
    """The cluster's listing takes vm, storage, node and sdn for its type (pve-manager's PVE/API2/Cluster.pm): pool is a
    type its answer names, never one a request may ask for, and Proxmox's schema refuses it before anything else
    (pve-common's PVE/JSONSchema.pm). So does the fake to a token made through /access, enforcement on or off; the
    fake's own tokens keep the plain answer, the pools listed, which aw status reads."""
    base, token = enforced
    why = SAID["ENUM_REFUSED"].format(value="pool", values="vm, storage, node, sdn")
    for on in (1, 0):
        _pve(base, "PUT", "fake/enforce", on=on)
        answer = _answer(base, "GET", "cluster/resources", auth=token, type="pool")
        assert (answer["status"], answer["reason"]) == (SAID["ENUM_REFUSED_STATUS"], "Parameter verification failed.")
        assert json.loads(answer["body"])["errors"] == {"type": why}
        assert _call(base, "GET", "cluster/resources", token, type="vm")[0] == 200
    listed = _ok(base, "GET", "cluster/resources", type="pool")
    assert {"id": f"/pool/{ENGINE_POOL}", "type": "pool", "pool": ENGINE_POOL} in listed


def test_a_key_sent_with_an_empty_value_is_held_to_its_row_as_any_other(enforced, tmp_path: Path) -> None:
    """Proxmox checks every key of a write's form, one sent empty too (qemu-server's update_vm_api, [keys %$param]):
    so a token holding VM.Audit and VM.Config.CDROM, which pass the write's declared check, is refused an empty
    description, empty tags and an empty key no row covers, the last recorded; given VM.Config.Options, the empty
    description and tags are taken."""
    base, token = enforced
    config = "nodes/pve/qemu/9011/config"
    engine_grant(base, "/vms/9011", "VM.Audit,VM.Config.CDROM")
    before = _ok(base, "GET", config)
    for key in ("description", "tags"):
        assert _call(base, "PUT", config, token, **{key: ""}) == _refused("/vms/9011", "VM.Config.Options"), key
    said = SAID["NO_KEY"].format(key="net0", method="PUT", path=f"/{config}")
    assert _call(base, "PUT", config, token, net0="") == (SAID["PERMISSION_REFUSED_STATUS"], said)
    assert _ok(base, "GET", config) == before
    log = tmp_path / "pve" / "unmatched.log"
    assert _json_lines(log) == [{"method": "PUT", "path": f"/{config}", "key": "net0"}]
    # Read here: the fixture's end holds it empty.
    log.unlink()
    engine_grant(base, "/vms/9011", "VM.Config.Options")
    for key in ("description", "tags"):
        assert _call(base, "PUT", config, token, **{key: ""}) == (200, None), key


@pytest.mark.parametrize("method", ["PUT", "POST"])
def test_a_write_of_no_key_is_refused_to_a_made_token_as_proxmox_refuses_it_and_today_s_keep_their_answer(
    enforced, method
) -> None:
    """update_vm_api dies "no options specified", a 500, before the digest is read, where a write sends no key and
    deletes none, digest aside: nothing at all, a digest alone, an empty delete. So does the fake to a token made
    through /access, enforcement on or off, whatever it holds, nothing written; today's tokens keep today's answer. A
    configuration's POST is no call of the engine's table, so under enforcement it is refused first as a call no row
    names (test_a_call_no_row_names_is_refused_and_recorded): it is asked here with enforcement off alone."""
    base, token = enforced
    config = "nodes/pve/qemu/9010/config"
    refused = (SAID["NO_OPTIONS_STATUS"], SAID["NO_OPTIONS"])
    before = _ok(base, "GET", config)
    for on in (1, 0) if method == "PUT" else (0,):
        _pve(base, "PUT", "fake/enforce", on=on)
        for sent in ({}, {"digest": before["digest"]}, {"delete": ""}, {"digest": before["digest"], "delete": ""}):
            assert _call(base, method, config, token, **sent) == refused, (on, sent)
    assert _ok(base, "GET", config) == before
    assert _call(base, method, config, digest=before["digest"])[0] == 200


def test_a_running_member_s_system_and_disks_are_read_by_the_agent_s_privilege_and_refused_without_it(
    enforced,
) -> None:
    """status's reads of a running VM's guest agent, its system and its file systems (card B37): the engine's token
    reads them of a member of its pool, by the role on the pool; given everything that role holds but
    VM.GuestAgent.Audit, it is refused each on the VM's path, either of the agent's two privileges named, as Proxmox
    refuses it (experiment X6's refusal of network-get-interfaces), and still reads the VM."""
    base, token = enforced
    _pve(base, "PUT", "fake/agent-ready-after", polls=0)
    osinfo, fsinfo = (f"nodes/pve/qemu/9010/agent/{call}" for call in ("get-osinfo", "get-fsinfo"))
    assert _ok(base, "GET", osinfo, token)["result"]["pretty-name"] == "Ubuntu 24.04.3 LTS"
    assert [fs["mountpoint"] for fs in _ok(base, "GET", fsinfo, token)["result"]][:1] == ["/"]
    whom = {"users": ENGINE_USER, "tokens": token[0]}
    _pve(base, "PUT", "access/acl", path=f"/pool/{ENGINE_POOL}", roles=ENGINE_ROLE, delete=1, **whom)
    engine_grant(base, f"/pool/{ENGINE_POOL}", ",".join(sorted(privileges.needed("pool") - {"VM.GuestAgent.Audit"})))
    for path in (osinfo, fsinfo):
        assert _call(base, "GET", path, token) == _refused(
            "/vms/9010", "VM.GuestAgent.Audit", "VM.GuestAgent.Unrestricted"
        ), path
    assert _ok(base, "GET", "nodes/pve/qemu/9010/config", token)["name"] == "alpha"


def test_a_call_no_row_names_is_refused_and_recorded(enforced, tmp_path: Path) -> None:
    base, token = enforced
    suspend = "nodes/pve/qemu/9010/status/suspend"
    for method, endpoint in [("GET", "nodes/pve/qemu/9010/agent/get-host-name"), ("POST", suspend)]:
        said = SAID["NO_ROW"].format(method=method, path=f"/{endpoint}")
        assert _call(base, method, endpoint, token) == (SAID["PERMISSION_REFUSED_STATUS"], said)
    assert _ok(base, "GET", "nodes/pve/qemu/9010/status/current")["status"] == "running"
    log = tmp_path / "pve" / "unmatched.log"
    assert _json_lines(log) == [
        {"method": "GET", "path": "/nodes/pve/qemu/9010/agent/get-host-name"},
        {"method": "POST", "path": f"/{suspend}"},
    ]
    # Read here: the fixture's end holds it empty, and that it fails on one is the next test's.
    log.unlink()


def test_a_fleet_whose_engine_token_sent_a_call_no_row_names_fails_at_its_end(tmp_path: Path) -> None:
    fleet = fake_fleet(tmp_path, engine=True, enforce=True)
    base = next(fleet)
    assert _call(base, "GET", "nodes/pve/qemu/9010/agent/get-host-name", engine_token(tmp_path))[0] == 403
    with pytest.raises(AssertionError, match="the table does not cover"):
        next(fleet)


def test_the_engine_s_token_adds_no_guest_to_a_pool_and_a_resize_is_held_to_its_disk_s_storage(
    tmp_path: Path,
) -> None:
    """No row of the engine's table writes a pool, so a guest the engine's token holds is still refused it, as a call
    no row names, and nothing changes; a disk grown needs Datastore.AllocateSpace on the storage its configuration
    puts it on (qemu-server's resize_vm), as the engine's table says, checked in the resize's task."""
    for base, token in _enforced(tmp_path, storage=False):
        engine_grant(base, "/vms/9011", "VM.Allocate,VM.Config.Disk")
        said = SAID["NO_ROW"].format(method="PUT", path="/pools")
        assert _call(base, "PUT", "pools", token, poolid=ENGINE_POOL, vms="9011") == (
            SAID["PERMISSION_REFUSED_STATUS"],
            said,
        )
        assert {vm["vmid"] for vm in _ok(base, "GET", "pools", poolid=ENGINE_POOL)[0]["members"]} == {9000, 9010}
        # Read here: the fixture's end holds it empty.
        (tmp_path / "pve" / "unmatched.log").unlink()
        resize = "nodes/pve/qemu/9011/resize"
        # Checked in its task (experiment 6, least/d-Datastore.AllocateSpace): the call taken, the task failing with the
        # 403.
        upid = _ok(base, "PUT", resize, token, disk="scsi0", size="+1G")
        said = SAID["PERMISSION_REFUSED"].format(path="/storage/local-lvm", privilege="Datastore.AllocateSpace")
        assert _task(base, upid)["exitstatus"] == SAID["IN_TASK"].format(status=403, why=said)
        engine_grant(base, "/storage/local-lvm", "Datastore.AllocateSpace")
        assert _task(base, _ok(base, "PUT", resize, token, disk="scsi0", size="+1G"))["exitstatus"] == "OK"


def test_a_write_is_held_to_its_declared_check_before_no_options_specified_and_a_stale_digest_alone_is_no_options(
    enforced,
) -> None:
    """Experiment 6 (least/ro, locks/new-vm-during-clone) and review 12's A28.md 6: a token with none of CONFIG_ANY on
    the VM is the 403 on it before update_vm_api's 500; one with any of them, sending a stale digest and no key, the
    500."""
    base, token = enforced
    config = "nodes/pve/qemu/9011/config"
    refused = _declared(9011)
    assert _call(base, "PUT", config, token) == refused
    engine_grant(base, "/vms/9011", "VM.Config.CDROM")
    assert _call(base, "PUT", config, token, digest="0" * 40) == (SAID["NO_OPTIONS_STATUS"], SAID["NO_OPTIONS"])
    # Review 12, A28.md: delete=0 is none to update_vm_api's !$delete_str.
    assert _call(base, "PUT", config, token, delete="0") == (SAID["NO_OPTIONS_STATUS"], SAID["NO_OPTIONS"])


def test_a_clone_that_names_no_storage_is_held_on_every_storage_its_source_s_disks_are_on(tmp_path: Path) -> None:
    """Experiment 6 (outside/two-storages): every non-cdrom volume, a linked clone's too."""
    for base, token in _enforced(tmp_path, storage=False):
        _ok(base, "PUT", "nodes/pve/qemu/9000/config", efidisk0="tank:vm-9000-disk-1,size=4M")
        engine_grant(base, "/storage/local-lvm", "Datastore.AllocateSpace")
        for linked in ({}, {"full": 0}):
            said = _refused("/storage/tank", "Datastore.AllocateSpace")
            sent = _call(base, "POST", CLONE, token, newid=9021, name="two", pool=ENGINE_POOL, **linked)
            assert sent == said, linked
        engine_grant(base, "/storage/tank", "Datastore.AllocateSpace")
        upid = _ok(base, "POST", CLONE, token, newid=9021, name="two", pool=ENGINE_POOL)
        assert _task(base, upid)["exitstatus"] == "OK"


def test_a_pool_is_read_by_its_poolid_only_with_pool_audit_on_it_and_then_with_every_member(enforced) -> None:
    """Experiment 6a (Proxmox VE 9.2.27; card B39): GET /pools?poolid= asks Pool.Audit on the pool, a token without it
    refused in Proxmox's words for a pool that is there and one that is not, which is Proxmox's 500 only to a token
    that holds it; one that holds it is answered the comment and every member, one it may not read among them
    (experiment 6, (h))."""
    base, token = enforced
    _ok(base, "POST", "pools", poolid="other", comment="kept")
    _ok(base, "PUT", "pools", poolid="other", vms="9011")
    for pool in ("other", "absent"):
        assert _call(base, "GET", "pools", token, poolid=pool) == _refused(f"/pool/{pool}", "Pool.Audit")
    # Placed by its poolid alone, never by a pool parameter Proxmox's schema does not have there (review 462, 5).
    refused = _refused("/pool/other", "Pool.Audit")
    assert _call(base, "GET", "pools", token, poolid="other", pool=ENGINE_POOL) == refused
    _ok(base, "PUT", "access/acl", path="/vms/9010", roles="NoAccess", tokens=token[0])
    (pool,) = _ok(base, "GET", "pools", token, poolid=ENGINE_POOL)
    assert [member["vmid"] for member in pool["members"]] == [9000, 9010]
    engine_grant(base, "/pool", "Pool.Audit")
    (pool,) = _ok(base, "GET", "pools", token, poolid="other")
    assert (pool["comment"], [member["vmid"] for member in pool["members"]]) == ("kept", [9011])
    assert _call(base, "GET", "pools", token, poolid="absent") == (500, "pool 'absent' does not exist")


def test_a_node_the_cluster_does_not_have_is_the_403_on_its_path(enforced) -> None:
    """Experiment 6 (auth/400): a made token without Sys.Audit there."""
    base, token = enforced
    refused = _refused("/nodes/elsewhere", "Sys.Audit")
    assert _call(base, "GET", "nodes/elsewhere/qemu/9010/config", token) == refused


@pytest.mark.parametrize("method", ["PUT", "POST"])
def test_a_configuration_s_sshkeys_is_taken_only_in_proxmox_s_urlencoded_format(fleet: str, method) -> None:
    """As Proxmox's schema, before anything else (experiment 6, notes/sshkeys): once the form is decoded, sshkeys is
    of URLENCODED's characters alone, as today's proxmox_kvm sends it (quote(keys, safe="")); a key sent as it is, or
    half encoded, is refused, nothing written, the value said back under the parameter's name; a bare % is taken.
    The product's comment comes back whole (card L46n)."""
    ids = ("6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b", "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d")
    product = "agent-warehouse:fleet={}:controller={}".format(*ids)
    keys = f"ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITestKeyDoNotUse+/= dev@mac\nssh-ed25519 AAAAOther {product}"
    for bare in ("a%zz", urllib.parse.quote(keys, safe="") + "%2"):
        _ok(fleet, "PUT", CONFIG, sshkeys=bare)
        assert _ok(fleet, "GET", CONFIG)["sshkeys"] == bare
    _ok(fleet, "PUT", CONFIG, delete="sshkeys")
    before = _ok(fleet, "GET", CONFIG)
    for sent in (keys, keys.replace(" ", "%20"), "a+b", "a b"):
        answer = _answer(fleet, method, CONFIG, sshkeys=sent, cores=7)
        assert (answer["status"], answer["reason"]) == (
            SAID["SSHKEYS_REFUSED_STATUS"],
            "Parameter verification failed.",
        )
        assert json.loads(answer["body"])["errors"] == {"sshkeys": SAID["SSHKEYS_REFUSED"].format(value=sent)}
    assert _ok(fleet, "GET", CONFIG) == before
    encoded = urllib.parse.quote(keys, safe="")
    done = _ok(fleet, method, CONFIG, sshkeys=encoded, digest=before["digest"])
    if method == "POST":
        assert _task(fleet, done)["exitstatus"] == "OK"
    assert _ok(fleet, "GET", CONFIG)["sshkeys"] == encoded and urllib.parse.unquote(encoded) == keys


def test_today_s_tokens_and_a_made_token_with_enforcement_off_are_answered_as_before(enforced) -> None:
    base, token = enforced
    # Today's tokens, enforcement or not: every guest, the agent, and the noagent token refused it alone.
    assert _listed(base, TODAYS) == EVERY_GUEST
    agent = "nodes/pve/qemu/9010/agent/network-get-interfaces"
    assert _call(base, "GET", agent, TODAYS)[0] in (200, 500)
    assert _call(base, "GET", agent, ("ansible@pve!noagent", PVE_SECRET))[0] == 403
    assert _ok(base, "GET", "nodes/pve/qemu/9011/config")["name"] == "beta"
    # Turned off, the made token is answered as a today's token is again.
    assert _pve(base, "PUT", "fake/enforce", on=0)["data"] == {"on": 0}
    assert _listed(base, token) == EVERY_GUEST
    assert _ok(base, "GET", "nodes/pve/qemu/9011/config", token)["name"] == "beta"


# ------------------------------------------------------------------- the stand-in pveum and pvesh, for init ---
# tests/molecule/fake_pve_cli.py, the commands init's script runs over root SSH, as Proxmox VE 9 answers them: a pool
# with its comment, an ACL entry for a token, a token with privilege separation and its secret made again, and the
# reads that say who made each. The access script against it is tests/unit/test_aw_access_script.py's.

CLI_SECRET = "11111111-2222-3333-4444-555555555555"
FLEET, CLI_ROLE, CLI_USER, CLI_TOKEN = ENGINE_POOL, ENGINE_ROLE, ENGINE_USER, f"{ENGINE_USER}!{ENGINE_TOKEN}"
MARK = "agent-warehouse fleet=00000000-0000-4000-8000-000000000001 controller=none"
JSON = ("--output-format", "json")


@pytest.fixture
def host(tmp_path: Path) -> Path:
    return _pve_cli(tmp_path / "pve", {"next_secret": CLI_SECRET})


def _cli(host: Path, command: str, *words: str) -> subprocess.CompletedProcess:
    """One call of the stand-in command, as root runs it on the host: its exit status and what it printed."""
    return subprocess.run(
        [str(host / command), *words], capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False
    )


def _get(host: Path, path: str, *words: str) -> object:
    done = _cli(host, "pvesh", "get", path, *words, "--output-format", "json")
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def _pveum(host: Path, *words: str) -> object:
    """One pveum call that succeeds: what it printed, read as JSON where the call asked for JSON and as text otherwise,
    as pveum prints a table then; None where it printed nothing."""
    done = _cli(host, "pveum", *words)
    assert done.returncode == 0, done.stderr
    asked = "--output-format" in words and words[words.index("--output-format") + 1] == "json"
    return (json.loads(done.stdout) if asked else done.stdout) if done.stdout else None


def _refused_unchanged(host: Path, command: str, *words: str) -> str:
    """A call the stand-in refuses: the state file byte for byte as it was. Returns what it said."""
    before = (host / "pve-state.json").read_bytes()
    done = _cli(host, command, *words)
    assert done.returncode != 0 and done.stdout == "", (words, done.stdout)
    assert (host / "pve-state.json").read_bytes() == before, words
    return done.stderr


def _made(host: Path) -> None:
    """The engine's objects as init's script makes them: the pool with its mark, the role, the user, the token with
    privilege separation, its grants on the pool and on /vms."""
    _pveum(host, "pool", "add", FLEET, "--comment", MARK)
    _pveum(host, "role", "add", CLI_ROLE, "--privs", ",".join(sorted(privileges.needed("pool"))))
    _pveum(host, "user", "add", CLI_USER, "--comment", "agent-warehouse")
    _pveum(host, "user", "token", "add", CLI_USER, ENGINE_TOKEN, "--privsep", "1", "--comment", "agent-warehouse")
    _pveum(host, "acl", "modify", f"/pool/{FLEET}", "--tokens", CLI_TOKEN, "--roles", CLI_ROLE)
    _pveum(host, "acl", "modify", "/vms", "--tokens", CLI_TOKEN, "--roles", "PVEAuditor")


def test_a_pool_is_made_with_its_comment_read_with_it_and_given_another_or_none(host: Path) -> None:
    assert _pveum(host, "pool", "add", FLEET, "--comment", MARK) is None
    assert _pve_cli_state(host)["pools"] == {FLEET: {"comment": MARK}}
    assert _get(host, "/pools") == [{"poolid": FLEET, "comment": MARK}]
    assert _get(host, "/pools", "--poolid", FLEET) == [{"poolid": FLEET, "comment": MARK, "members": []}]
    # The deprecated read of one pool, which Proxmox VE 9 still answers, and pvesh takes a path with no leading /.
    assert _get(host, f"pools/{FLEET}") == {"poolid": FLEET, "comment": MARK, "members": []}
    # A person's note kept beside the mark, then the comment taken away: an empty one is none, as Proxmox reads it.
    _pveum(host, "pool", "modify", FLEET, "--comment", f"lab pool; {MARK}")
    assert _get(host, "/pools") == [{"poolid": FLEET, "comment": f"lab pool; {MARK}"}]
    _pveum(host, "pool", "modify", FLEET, "--comment", "")
    assert _pve_cli_state(host)["pools"] == {FLEET: {}}
    assert _get(host, f"pools/{FLEET}") == {"poolid": FLEET, "members": []}
    # One made with no comment, or an empty one, has none.
    _pveum(host, "pool", "add", "bare")
    _pveum(host, "pool", "add", "blank", "--comment", "")
    assert _get(host, "/pools") == [{"poolid": FLEET}, {"poolid": "bare"}, {"poolid": "blank"}]


def test_a_pool_s_members_are_its_guests_as_proxmox_lists_a_pool_s_members(tmp_path: Path) -> None:
    guests = [
        {"vmid": 9000, "name": "ubuntu-24.04", "template": 1, "pool": FLEET},
        {"vmid": 101, "name": "alpha", "template": 0, "tags": "agent-warehouse", "pool": FLEET},
        {"vmid": 300, "name": "theirs", "template": 0, "pool": "bob"},
        {"vmid": 1000, "name": "theirs-too", "template": 0, "pool": "bob"},
        {"vmid": 301, "name": "loose", "template": 0},
    ]
    host = _pve_cli(tmp_path / "pve", {"guests": guests, "pools": {FLEET: {"comment": MARK}, "bob": {}}})
    member = {"node": "pve", "type": "qemu", "status": "stopped"}
    alpha = {"id": "qemu/101", "vmid": 101, **member, "name": "alpha", "template": 0}
    template = {"id": "qemu/9000", "vmid": 9000, **member, "name": "ubuntu-24.04", "template": 1}
    # By VMID, and never with their pool or tags, which only the cluster's listing names.
    assert _get(host, "/pools", "--poolid", FLEET) == [{"poolid": FLEET, "comment": MARK, "members": [alpha, template]}]
    _pveum(host, "pool", "modify", FLEET, "--vms", "301")
    loose = {"id": "qemu/301", "vmid": 301, **member, "name": "loose", "template": 0}
    assert _get(host, f"pools/{FLEET}")["members"] == [alpha, loose, template]
    # By VMID as text, as Pool.pm sorts the keys of its members: 1000 before 300.
    assert [entry["vmid"] for entry in _get(host, "/pools", "--poolid", "bob")[0]["members"]] == [1000, 300]
    # A guest the pool has already, and one another pool has, are refused under update_pool's lock, nothing changed;
    # with --allow-move the other pool's moves.
    said = _refused_unchanged(host, "pveum", "pool", "modify", FLEET, "--vms", "101")
    assert said == "update pools failed: VM 101 is already a pool member\n"
    said = _refused_unchanged(host, "pveum", "pool", "modify", FLEET, "--vms", "300")
    assert said == "update pools failed: VM 300 belongs already to pool 'bob' and 'allow-move' is not set\n"
    _pveum(host, "pool", "modify", FLEET, "--vms", "300", "--allow-move", "1")
    assert [entry["vmid"] for entry in _get(host, "/pools", "--poolid", "bob")[0]["members"]] == [1000]


def test_a_pool_proxmox_would_not_make_or_find_is_refused_and_nothing_changes(host: Path) -> None:
    _pveum(host, "pool", "add", FLEET, "--comment", MARK)
    said = _refused_unchanged(host, "pveum", "pool", "add", FLEET, "--comment", "again")
    assert said == f"create pool failed: pool '{FLEET}' already exists\n"
    assert "pool name must start with a letter" in _refused_unchanged(host, "pveum", "pool", "add", "1st")
    said = _refused_unchanged(host, "pveum", "pool", "modify", "gone", "--comment", "x")
    assert said == "update pools failed: pool 'gone' does not exist\n"
    assert "pool 'gone' does not exist" in _refused_unchanged(host, "pvesh", "get", "/pools", "--poolid", "gone", *JSON)
    assert "pool 'gone' does not exist" in _refused_unchanged(host, "pvesh", "get", "pools/gone", *JSON)


def test_an_acl_entry_names_a_token_and_is_listed_as_proxmox_lists_one_never_as_its_user_s(host: Path) -> None:
    _made(host)
    entry = {"ugid": CLI_TOKEN, "propagate": 1, "type": "token"}
    assert _get(host, "/access/acl") == [
        {"path": f"/pool/{FLEET}", "roleid": CLI_ROLE, **entry},
        {"path": "/vms", "roleid": "PVEAuditor", **entry},
    ]
    # The token's entries are no grant of its user's.
    assert _pveum(host, "user", "permissions", CLI_USER, "--path", f"/pool/{FLEET}", *JSON) == {f"/pool/{FLEET}": {}}
    # The same role at the same path again replaces its entry; a user and a token in one call get one each; and
    # roles, users and tokens are lists, as Proxmox splits them.
    _pveum(host, "acl", "modify", "/vms", "--tokens", CLI_TOKEN, "--roles", "PVEAuditor", "--propagate", "0")
    _pveum(host, "acl", "modify", "/nodes/pve", "--users", CLI_USER, "--tokens", CLI_TOKEN, "--roles", "PVEAuditor")
    acls = [
        (acl["path"], acl["ugid"], acl["roleid"], acl["propagate"], acl["type"]) for acl in _get(host, "/access/acl")
    ]
    assert acls == [
        (f"/pool/{FLEET}", CLI_TOKEN, CLI_ROLE, 1, "token"),
        ("/vms", CLI_TOKEN, "PVEAuditor", 0, "token"),
        ("/nodes/pve", CLI_USER, "PVEAuditor", 1, "user"),
        ("/nodes/pve", CLI_TOKEN, "PVEAuditor", 1, "token"),
    ]
    _pveum(host, "acl", "modify", "/storage/local-lvm", "--tokens", CLI_TOKEN, "--roles", f"{CLI_ROLE};PVEAuditor")
    storage = [(acl["roleid"], acl["type"]) for acl in _get(host, "/access/acl") if acl["path"] == "/storage/local-lvm"]
    assert storage == [(CLI_ROLE, "token"), ("PVEAuditor", "token")]
    assert _pve_cli_writes(host)[-1] == (
        f"pveum acl modify /storage/local-lvm --tokens {CLI_TOKEN} --roles {CLI_ROLE};PVEAuditor"
    )


@pytest.mark.parametrize(
    ("words", "said"),
    [
        (["--tokens", f"{CLI_USER}!gone", "--roles", CLI_ROLE], f"no such token 'gone' for user '{CLI_USER}'"),
        # A token's full ID is the list's format (pve-tokenid-list), checked before the code that would split it.
        (
            ["--tokens", "aw", "--roles", CLI_ROLE],
            "tokens: invalid format - value 'aw' does not look like a valid token",
        ),
        (["--roles", CLI_ROLE], "users: either 'users', 'groups' or 'tokens' is required."),
        (["--tokens", CLI_TOKEN], "roles: property is missing and it is not optional"),
        (["--tokens", CLI_TOKEN, "--roles", "Missing"], "role 'Missing' does not exist"),
        (["--users", "nobody@pve", "--roles", CLI_ROLE], "user 'nobody@pve' does not exist"),
        (["--tokens", CLI_TOKEN, "--roles", CLI_ROLE, "--propagate", "maybe"], "unable to parse boolean option"),
        # The state keeps no groups: a group's grant is refused, never taken as nobody's.
        (["--groups", "ops", "--roles", CLI_ROLE], "fake pveum: unsupported call"),
    ],
)
def test_an_acl_entry_proxmox_would_refuse_is_refused_and_nothing_changes(host: Path, words, said) -> None:
    _made(host)
    assert said in _refused_unchanged(host, "pveum", "acl", "modify", f"/pool/{FLEET}", *words)


def test_a_token_is_made_with_privilege_separation_and_its_comment_and_read_back_with_both(host: Path) -> None:
    _pveum(host, "user", "add", CLI_USER, "--comment", "agent-warehouse")
    made = _pveum(
        host, "user", "token", "add", CLI_USER, ENGINE_TOKEN, "--privsep", "1", "--comment", "agent-warehouse", *JSON
    )
    assert made == {
        "full-tokenid": CLI_TOKEN,
        "info": {"privsep": "1", "comment": "agent-warehouse"},
        "value": CLI_SECRET,
    }
    assert _pve_cli_state(host)["tokens"] == {
        CLI_TOKEN: {"privsep": 1, "secret": CLI_SECRET, "comment": "agent-warehouse"}
    }
    info = {"expire": 0, "privsep": 1, "comment": "agent-warehouse"}
    assert _get(host, f"/access/users/{CLI_USER}/token/{ENGINE_TOKEN}") == info
    # The user as read_user answers it: its email empty, since user.cfg's line holds a field after it once a comment is
    # set (parse_user_config keeps the email split gives it).
    assert _get(host, f"/access/users/{CLI_USER}") == {
        "enable": 1,
        "expire": 0,
        "email": "",
        "comment": "agent-warehouse",
        "groups": [],
        "tokens": {ENGINE_TOKEN: info},
    }
    # Privilege separation unless told otherwise, as Proxmox makes a token, and a boolean read as its command line
    # reads one: given bare, or as a word.
    for name, words, privsep in [("plain", [], 1), ("bare", ["--privsep"], 1), ("off", ["--privsep", "off"], 0)]:
        _pveum(host, "user", "token", "add", CLI_USER, name, *words)
        assert _get(host, f"/access/users/{CLI_USER}/token/{name}") == {"expire": 0, "privsep": privsep}
    said = _refused_unchanged(host, "pveum", "user", "token", "add", CLI_USER, "odd", "--privsep", "maybe")
    assert "unable to parse boolean option" in said
    assert "Token already exists." in _refused_unchanged(host, "pveum", "user", "token", "add", CLI_USER, ENGINE_TOKEN)
    assert "no such user ('nobody@pve')" in _refused_unchanged(
        host, "pveum", "user", "token", "add", "nobody@pve", "tk"
    )


def test_a_user_and_a_role_are_read_back_with_what_says_who_made_them(host: Path) -> None:
    privs = sorted(privileges.needed("pool"))
    _pveum(host, "role", "add", CLI_ROLE, "--privs", ",".join(privs))
    assert _get(host, f"/access/roles/{CLI_ROLE}") == dict.fromkeys(privs, 1)
    _pveum(host, "user", "add", CLI_USER, "--comment", "agent-warehouse")
    _pveum(host, "user", "add", "plain@pve")
    assert _pve_cli_state(host)["users"][CLI_USER] == {"comment": "agent-warehouse"}
    assert _pve_cli_state(host)["users"]["plain@pve"] == {}
    # A user with no token has none, null where read_user takes its tokens from.
    assert _get(host, "/access/users/plain@pve") == {"enable": 1, "expire": 0, "groups": [], "tokens": None}
    assert "role 'Gone' does not exist" in _refused_unchanged(host, "pvesh", "get", "/access/roles/Gone", *JSON)


def test_a_token_s_secret_is_made_again_and_the_old_one_is_kept_nowhere(host: Path) -> None:
    _made(host)
    again = _pveum(host, "user", "token", "modify", CLI_USER, ENGINE_TOKEN, "--regenerate", "--output-format", "json")
    assert again["value"] != CLI_SECRET and again["full-tokenid"] == CLI_TOKEN
    assert {key: again[key] for key in again if key not in ("value", "full-tokenid")} == {
        "expire": 0,
        "privsep": 1,
        "comment": "agent-warehouse",
    }
    state = json.dumps(_pve_cli_state(host))
    assert again["value"] in state and CLI_SECRET not in state
    # Its grants stay: the token is the same, its secret another.
    assert {acl["ugid"] for acl in _get(host, "/access/acl")} == {CLI_TOKEN}
    # Asked as a word, the same; told no, the secret stays.
    token = ("user", "token", "modify", CLI_USER, ENGINE_TOKEN)
    assert _pveum(host, *token, "--regenerate", "1", *JSON)["value"] != again["value"]
    kept = _pve_cli_state(host)["tokens"][CLI_TOKEN]["secret"]
    assert "value" not in _pveum(host, *token, "--regenerate", "0", *JSON)
    assert _pve_cli_state(host)["tokens"][CLI_TOKEN]["secret"] == kept
    said = _refused_unchanged(host, "pveum", "user", "token", "modify", CLI_USER, "gone", "--regenerate")
    assert said == f"no such token 'gone' for user '{CLI_USER}'\n"
    said = _refused_unchanged(host, "pveum", "user", "token", "modify", "nobody@pve", ENGINE_TOKEN, "--regenerate")
    assert said == "no such user ('nobody@pve')\n"


def test_a_token_deleted_takes_its_acl_entries_with_it_and_leaves_its_user_s(host: Path) -> None:
    _made(host)
    _pveum(host, "acl", "modify", "/nodes/pve", "--users", CLI_USER, "--roles", "PVEAuditor")
    _pveum(host, "user", "token", "delete", CLI_USER, ENGINE_TOKEN)
    assert _pve_cli_state(host)["tokens"] == {}
    assert [(acl["path"], acl["ugid"]) for acl in _get(host, "/access/acl")] == [("/nodes/pve", CLI_USER)]
    assert _get(host, f"/access/users/{CLI_USER}")["tokens"] is None


def test_two_users_tokens_of_one_name_are_each_their_own(host: Path) -> None:
    """A token is its user's and its name's (check_token_exist), and its entries are its full ID's: another user's
    token of the engine's token's name lets no entry name the engine's before it exists, is never read as the engine's
    user's, keeps its entries when the engine's is deleted, and keeps the privilege separation it was made with when
    its secret is made again."""
    other, theirs = "other@pve", f"other@pve!{ENGINE_TOKEN}"
    _pveum(host, "user", "add", CLI_USER, "--comment", "agent-warehouse")
    _pveum(host, "user", "add", other)
    _pveum(host, "role", "add", CLI_ROLE, "--privs", "VM.Audit")
    _pveum(host, "user", "token", "add", other, ENGINE_TOKEN, "--privsep", "0", "--comment", "theirs")
    said = _refused_unchanged(host, "pveum", "acl", "modify", "/vms", "--tokens", CLI_TOKEN, "--roles", CLI_ROLE)
    assert said == f"ACL update failed: no such token '{ENGINE_TOKEN}' for user '{CLI_USER}'\n"
    assert _get(host, f"/access/users/{CLI_USER}")["tokens"] is None
    said = _refused_unchanged(host, "pvesh", "get", f"/access/users/{CLI_USER}/token/{ENGINE_TOKEN}", *JSON)
    assert said == f"no such token '{ENGINE_TOKEN}' for user '{CLI_USER}'\n"
    # Each user's token of that name, each read back as its own user's alone.
    _pveum(host, "user", "token", "add", CLI_USER, ENGINE_TOKEN, "--comment", "agent-warehouse")
    ours, others = (
        {"expire": 0, "privsep": 1, "comment": "agent-warehouse"},
        {"expire": 0, "privsep": 0, "comment": "theirs"},
    )
    assert _get(host, f"/access/users/{CLI_USER}")["tokens"] == {ENGINE_TOKEN: ours}
    assert _get(host, f"/access/users/{other}")["tokens"] == {ENGINE_TOKEN: others}
    assert _get(host, f"/access/users/{other}/token/{ENGINE_TOKEN}") == others
    # Both granted: the engine's token deleted takes its own entry, and the other's stays.
    for token in (CLI_TOKEN, theirs):
        _pveum(host, "acl", "modify", "/vms", "--tokens", token, "--roles", CLI_ROLE)
    _pveum(host, "user", "token", "delete", CLI_USER, ENGINE_TOKEN)
    assert [(acl["ugid"], acl["type"]) for acl in _get(host, "/access/acl")] == [(theirs, "token")]
    assert _get(host, f"/access/users/{other}")["tokens"] == {ENGINE_TOKEN: others}
    # Its secret made again, the other's token is still made without privilege separation.
    again = _pveum(host, "user", "token", "modify", other, ENGINE_TOKEN, "--regenerate", *JSON)
    assert again["privsep"] == 0 and _pve_cli_state(host)["tokens"][theirs]["privsep"] == 0


def test_the_stand_in_draws_a_table_line_for_line_as_a_proxmox_ve_9_host_drew_it() -> None:
    """A token's answer as a Proxmox VE 9.2.21 host printed it in its text format, under a UTF-8 locale (experiment 6,
    a token's comment changed): the stand-in draws the same answer the same, line for line."""
    cli = load_module(FAKES / "fake_pve_cli.py", register=False)
    assert cli._key_value({"comment": "x6 trial", "expire": 0, "privsep": 1}) == [
        "┌─────────┬──────────┐",
        "│ key     │ value    │",
        "╞═════════╪══════════╡",
        "│ comment │ x6 trial │",
        "├─────────┼──────────┤",
        "│ expire  │ 0        │",
        "├─────────┼──────────┤",
        "│ privsep │ 1        │",
        "└─────────┴──────────┘",
    ]


def test_an_answer_is_the_table_pveum_prints_unless_json_is_asked_for(host: Path) -> None:
    """pveum prints an answer in its text format, a bordered table, unless --output-format json is given
    (PVE::CLIFormatter's print_api_result, text by default): so a script that parses a token's secret out of an answer
    it did not ask JSON for finds none, as it would on a host. --output-format text is the same table; a format
    Proxmox does not know is refused by its schema."""
    _pveum(host, "user", "add", CLI_USER, "--comment", "agent-warehouse")
    token = ("user", "token", "add", CLI_USER, ENGINE_TOKEN, "--comment", "agent-warehouse")
    made = _cli(host, "pveum", *token)
    info = '{"comment":"agent-warehouse","privsep":"1"}'
    assert made.returncode == 0 and made.stdout.splitlines() == [
        "┌" + "─" * 14 + "┬" + "─" * 45 + "┐",
        f"│ {'key':<12} │ {'value':<43} │",
        "╞" + "═" * 14 + "╪" + "═" * 45 + "╡",
        f"│ {'full-tokenid':<12} │ {CLI_TOKEN:<43} │",
        "├" + "─" * 14 + "┼" + "─" * 45 + "┤",
        f"│ {'info':<12} │ {info:<43} │",
        "├" + "─" * 14 + "┼" + "─" * 45 + "┤",
        f"│ {'value':<12} │ {CLI_SECRET:<43} │",
        "└" + "─" * 14 + "┴" + "─" * 45 + "┘",
    ]
    with pytest.raises(json.JSONDecodeError):
        json.loads(made.stdout)
    # Its secret made again: the same table, with the token's settings by name; text asked for by name, the same.
    modify = ("user", "token", "modify", CLI_USER, ENGINE_TOKEN, "--regenerate")
    again = _cli(host, "pveum", *modify, "--output-format", "text").stdout.splitlines()
    assert again[1] == f"│ {'key':<12} │ {'value':<36} │" and len(again) == 13
    rows = [line.split("│")[1:3] for line in again[3::2]]
    secret = _pve_cli_state(host)["tokens"][CLI_TOKEN]["secret"]
    pairs = [("comment", "agent-warehouse"), ("expire", "0"), ("full-tokenid", CLI_TOKEN), ("privsep", "1")]
    assert [(key.strip(), value.strip()) for key, value in rows] == [*pairs, ("value", secret)]
    # A user's permissions: a row a path, a line a privilege by name, (*) where it propagates, and a line that says so.
    _pveum(host, "acl", "modify", "/vms", "--users", CLI_USER, "--roles", "PVEAuditor")
    assert _pveum(host, "user", "permissions", CLI_USER, "--path", "/vms").splitlines() == [
        "┌" + "─" * 10 + "┬" + "─" * 25 + "┐",
        f"│ ACL path │ {'Permissions':<23} │",
        "╞" + "═" * 10 + "╪" + "═" * 25 + "╡",
        *(f"│ {'/vms' if at == 0 else '':<8} │ {f'{name} (*)':<23} │" for at, name in enumerate(AUDITOR)),
        "└" + "─" * 10 + "┴" + "─" * 25 + "┘",
        "Permissions marked with '(*)' have the 'propagate' flag set.",
    ]
    held = dict.fromkeys(AUDITOR, 1)
    assert _pveum(host, "user", "permissions", CLI_USER, "--path", "/vms", *JSON) == {"/vms": held}
    said = _refused_unchanged(host, "pveum", *modify, "--output-format", "xml")
    enumeration = "value 'xml' does not have a value in the enumeration 'text, json, json-pretty, yaml'"
    assert said == f"400 Parameter verification failed.\noutput-format: {enumeration}\n"


@pytest.mark.parametrize(
    ("words", "said"),
    [
        # A token's ID is the realm's pattern, two characters at least, wherever one is given (token-subid).
        (["pveum", "user", "token", "add", CLI_USER, "a"], "tokenid: value does not match the regex pattern"),
        (["pveum", "user", "token", "add", CLI_USER, "1st"], "tokenid: value does not match the regex pattern"),
        (
            ["pveum", "user", "token", "modify", CLI_USER, "a", "--regenerate"],
            "tokenid: value does not match the regex pattern",
        ),
        (["pveum", "user", "token", "delete", CLI_USER, "a"], "tokenid: value does not match the regex pattern"),
        (
            ["pvesh", "get", f"/access/users/{CLI_USER}/token/a", *JSON],
            "tokenid: value does not match the regex pattern",
        ),
        (
            ["pveum", "acl", "modify", "/vms", "--tokens", f"{CLI_USER}!a", "--roles", CLI_ROLE],
            f"tokens: invalid format - value '{CLI_USER}!a' does not look like a valid token ID",
        ),
        # A user's ID is name@realm, three to 64 characters, the realm's name two at least (verify_username).
        (["pveum", "user", "add", "x@p"], "userid: invalid format - value 'x@p' does not look like a valid user name"),
        (
            ["pveum", "user", "add", "nobody"],
            "userid: invalid format - value 'nobody' does not look like a valid user name",
        ),
        (["pveum", "user", "add", "ab"], "userid: invalid format - user name 'ab' is too short"),
        (
            ["pveum", "user", "add", f"{'u' * 61}@pve"],
            f"userid: invalid format - user name '{'u' * 61}@pve' is too long (65 > 64)",
        ),
        (
            ["pveum", "user", "token", "add", "x@p", ENGINE_TOKEN],
            "userid: invalid format - value 'x@p' does not look like a valid user name",
        ),
        (
            ["pveum", "acl", "modify", "/vms", "--users", "x@p", "--roles", CLI_ROLE],
            "users: invalid format - value 'x@p' does not look like a valid user name",
        ),
        (
            ["pvesh", "get", "/access/users/x@p", *JSON],
            "userid: invalid format - value 'x@p' does not look like a valid user name",
        ),
        (
            ["pveum", "user", "permissions", "x@p", "--path", "/", *JSON],
            "userid: value does not match the regex pattern",
        ),
    ],
)
def test_a_user_s_or_a_token_s_id_proxmox_s_patterns_refuse_is_refused_in_its_words(
    host: Path, words: list[str], said: str
) -> None:
    _made(host)
    assert _refused_unchanged(host, *words) == f"400 Parameter verification failed.\n{said}\n"


PARAMETERS = "400 Parameter verification failed."


@pytest.mark.parametrize(
    ("words", "said"),
    [
        # Proxmox's schema first, before the code would say anything: a role's privileges, an ACL entry's roles.
        (
            ["role", "add", "Mine", "--privs", "VM.Monitor"],
            f"{PARAMETERS}\nprivs: invalid format - invalid privilege 'VM.Monitor'",
        ),
        (
            ["role", "modify", "Gone", "--privs", "Foo.Bar"],
            f"{PARAMETERS}\nprivs: invalid format - invalid privilege 'Foo.Bar'",
        ),
        (["acl", "modify", "/vms"], f"{PARAMETERS}\nroles: property is missing and it is not optional"),
        # A role's ID in Proxmox's own namespace, in any case, refused before its lock; one of its roles already there.
        (
            ["role", "add", "PVEMine"],
            f"{PARAMETERS}\nroleid: cannot use role ID starting with the (case-insensitive) 'PVE' namespace",
        ),
        (
            ["role", "add", "pveMine"],
            f"{PARAMETERS}\nroleid: cannot use role ID starting with the (case-insensitive) 'PVE' namespace",
        ),
        (["role", "add", "NoAccess"], "create role failed: role 'NoAccess' already exists"),
        (["role", "add", CLI_ROLE], f"create role failed: role '{CLI_ROLE}' already exists"),
        (["role", "modify", "Gone", "--privs", "VM.Audit"], "update role failed: role 'Gone' does not exist"),
        # Under update_acl's lock: the role, its users and its tokens, a token's user before the token.
        (
            ["acl", "modify", "/vms", "--roles", "Gone", "--tokens", CLI_TOKEN],
            "ACL update failed: role 'Gone' does not exist",
        ),
        (
            ["acl", "modify", "/vms", "--roles", CLI_ROLE, "--users", "nobody@pve"],
            "ACL update failed: user 'nobody@pve' does not exist",
        ),
        (
            ["acl", "modify", "/vms", "--roles", CLI_ROLE, "--tokens", f"nobody@pve!{ENGINE_TOKEN}"],
            "ACL update failed: no such user ('nobody@pve')",
        ),
        (["user", "add", CLI_USER], f"create user failed: user '{CLI_USER}' already exists"),
        # A token made again is the schema's word for its ID; a user that is not there is said before any lock.
        (["user", "token", "add", CLI_USER, ENGINE_TOKEN], f"{PARAMETERS}\ntokenid: Token already exists."),
        (["user", "token", "add", "nobody@pve", ENGINE_TOKEN], "no such user ('nobody@pve')"),
        (["user", "token", "delete", "nobody@pve", ENGINE_TOKEN], "no such user ('nobody@pve')"),
        (["user", "token", "delete", CLI_USER, "gone"], f"no such token 'gone' for user '{CLI_USER}'"),
    ],
)
def test_a_refusal_is_proxmox_s_sentence_whole_with_its_lock_s_label_where_proxmox_refuses_inside_it(
    host: Path, words: list[str], said: str
) -> None:
    _made(host)
    assert _refused_unchanged(host, "pveum", *words) == f"{said}\n"


def test_a_token_s_read_of_a_user_that_is_not_there_says_the_user(host: Path) -> None:
    said = _refused_unchanged(host, "pvesh", "get", f"/access/users/nobody@pve/token/{ENGINE_TOKEN}", *JSON)
    assert said == "no such user ('nobody@pve')\n"


def test_an_acl_entry_s_path_is_kept_as_proxmox_normalises_it_and_one_it_does_not_know_refused(host: Path) -> None:
    """update_acl normalises the path (doubled and trailing / taken away, a leading one added) and refuses one
    check_path does not know: so a pool's path with its name left out is every pool's, /pool, as on a host."""
    _made(host)
    given = [("//vms//", "/vms"), ("/pool/", "/pool"), ("nodes/pve", "/nodes/pve"), ("/pool/not-yet", "/pool/not-yet")]
    for path, kept in given:
        _pveum(host, "acl", "modify", path, "--users", CLI_USER, "--roles", "PVEAuditor")
        assert (kept, CLI_USER) in [(acl["path"], acl["ugid"]) for acl in _get(host, "/access/acl")], path
    for path in ("/elsewhere", "/vms/abc", "/vms/42", "/pool/a b", "/storage/x;y"):
        said = _refused_unchanged(host, "pveum", "acl", "modify", path, "--users", CLI_USER, "--roles", "PVEAuditor")
        assert said == f"400 Parameter verification failed.\npath: invalid ACL path '{path}'\n", path


def test_an_option_that_takes_a_word_takes_the_next_and_given_none_is_refused(host: Path) -> None:
    """get_options reads an option that takes a word as Getopt::Long's name=s: it takes the next word, one that starts
    with -- too, and with none after it is refused, nothing changed; a boolean (name:s) is taken given bare."""
    _pveum(host, "pool", "add", FLEET, "--comment", MARK)
    said = _refused_unchanged(host, "pveum", "pool", "modify", FLEET, "--comment")
    assert said == "Option comment requires an argument\n400 unable to parse option\n"
    said = _refused_unchanged(host, "pvesh", "get", "/pools", "--output-format", "json", "--poolid")
    assert said == "Option poolid requires an argument\n400 unable to parse option\n"
    _pveum(host, "pool", "add", "other", "--comment", "--x")
    assert _get(host, "/pools", "--poolid", "other")[0]["comment"] == "--x"


def test_calls_at_once_lose_no_write_and_never_meet_half_a_state(host: Path) -> None:
    """Proxmox writes user.cfg under its cluster's lock: calls made at once each see a whole state and none loses
    another's write. So does the stand-in, whose state one call holds at a time and which a write replaces whole."""
    names = [f"pool{number}" for number in range(10)]
    calls = [("pveum", "pool", "add", name) for name in names] + [("pvesh", "get", "/pools", *JSON)] * 10
    with ThreadPoolExecutor(len(calls)) as running:
        done = list(running.map(lambda call: _cli(host, *call), calls))
    assert [run.returncode for run in done] == [0] * len(calls), [run.stderr for run in done if run.returncode]
    assert sorted(_pve_cli_state(host)["pools"]) == names
    assert len(_pve_cli_calls(host)) == len(calls)
    # The lock itself, which calls at once meet only by chance: while the state is held, a call waits for it, and goes
    # on once it is let go.
    with (host / "pve-state.json.lock").open("a") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        late = subprocess.Popen(
            [str(host / "pveum"), "pool", "add", "late"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        with pytest.raises(subprocess.TimeoutExpired):
            late.wait(timeout=0.5)
    assert late.wait(timeout=30) == 0 and "late" in _pve_cli_state(host)["pools"]


@pytest.mark.parametrize(
    "words",
    [
        # Proxmox would take a guest out of the pool; the stand-in models no --delete, so it refuses, never adds.
        ["pveum", "pool", "modify", FLEET, "--vms", "101", "--delete", "1"],
        ["pveum", "pool", "add", "other", "--storage", "local-lvm"],
        ["pveum", "user", "add", "someone@pve", "--password", "x"],
        ["pveum", "user", "token", "add", CLI_USER, "second", "--privsep", "1", "--nope", "1"],
        ["pveum", "role", "add", "Other", "--privs", "VM.Audit", "--special", "1"],
        ["pvesh", "get", "/pools", "--type", "qemu", "--output-format", "json"],
        ["pvesh", "get", f"pools/{FLEET}", "--type", "qemu", "--output-format", "json"],
        ["pvesh", "get", f"/access/users/{CLI_USER}", "--full", "1", "--output-format", "json"],
        ["pvesh", "get", f"/access/users/{CLI_USER}/token/{ENGINE_TOKEN}", "--noborder", "--output-format", "json"],
        # Every other read the stand-in answers, each given an option Proxmox's read has and the stand-in does not.
        ["pvesh", "get", f"/access/roles/{CLI_ROLE}", "--noborder", *JSON],
        ["pvesh", "get", "/access/acl", "--exact", "1", *JSON],
        ["pvesh", "get", "/cluster/resources", "--type", "vm", "--node", "pve", *JSON],
        ["pvesh", "get", "/nodes/pve/storage", "--content", "images", "--storage", "local-lvm", *JSON],
        ["pvesh", "get", "/nodes/pve/network", "--type", "any_local_bridge", "--iface", "vmbr0", *JSON],
        # A token is made with what today's script and init pass, and changed only to make its secret again (E8): its
        # expiry, its comment, its privilege separation and their deletion are no change any card makes.
        ["pveum", "user", "token", "add", CLI_USER, "second", "--expire", "4102444800"],
        ["pveum", "user", "token", "modify", CLI_USER, ENGINE_TOKEN, "--comment", "another"],
        ["pveum", "user", "token", "modify", CLI_USER, ENGINE_TOKEN, "--privsep", "0"],
        ["pveum", "user", "token", "modify", CLI_USER, ENGINE_TOKEN, "--expire", "4102444800"],
        ["pveum", "user", "token", "modify", CLI_USER, ENGINE_TOKEN, "--delete", "comment"],
        # The two formats that print neither a table nor compact JSON.
        ["pveum", "user", "token", "modify", CLI_USER, ENGINE_TOKEN, "--regenerate", "--output-format", "yaml"],
        ["pveum", "user", "permissions", CLI_USER, "--path", "/", "--output-format", "json-pretty"],
        # A user's permissions on every path, and a token's own, which permissions answers too.
        ["pveum", "user", "permissions", CLI_USER, *JSON],
        ["pveum", "user", "permissions", CLI_TOKEN, "--path", "/vms", *JSON],
        # A guest that is not there, which Proxmox takes into the pool's list and the state cannot keep.
        ["pveum", "pool", "modify", FLEET, "--vms", "999"],
    ],
)
def test_an_option_the_stand_in_does_not_model_is_refused_never_ignored(host: Path, words: list[str]) -> None:
    _made(host)
    assert "unsupported call" in _refused_unchanged(host, *words)


# What the script's --dry-run and the offer's plan read before anything is made, each object's read.
READS = [
    ("pvesh", "get", "/pools"),
    ("pvesh", "get", "/pools", "--poolid", FLEET),
    ("pvesh", "get", f"pools/{FLEET}"),
    ("pvesh", "get", f"/access/roles/{CLI_ROLE}"),
    ("pvesh", "get", f"/access/users/{CLI_USER}"),
    ("pvesh", "get", f"/access/users/{CLI_USER}/token/{ENGINE_TOKEN}"),
    ("pvesh", "get", "/access/acl"),
    ("pvesh", "get", "/cluster/resources", "--type", "vm"),
    ("pveum", "user", "permissions", CLI_USER, "--path", f"/pool/{FLEET}"),
]


@pytest.mark.parametrize("made", [False, True], ids=["fresh", "set-up"])
def test_the_reads_a_dry_run_makes_change_nothing(tmp_path: Path, made: bool) -> None:
    # On a host that has the objects every read answers, and on one that has none some are refused: on both the state
    # is as it was, and every call of them was a read. The host's guests are the pool's, so its members are read too.
    guests = [{"vmid": 101, "name": "alpha", "template": 0, "pool": FLEET}, {"vmid": 102, "name": "beta"}]
    host = _pve_cli(tmp_path / "pve", {"next_secret": CLI_SECRET, "guests": guests})
    if made:
        _made(host)
    state = host / "pve-state.json"
    before, written = state.read_bytes(), state.stat().st_mtime_ns
    logged, writes = len(_pve_cli_calls(host)), _pve_cli_writes(host)
    done = [_cli(host, *read, "--output-format", "json") for read in READS]
    if made:
        assert [run.returncode for run in done] == [0] * len(READS), [run.stderr for run in done]
    else:
        # A user that is not there holds nothing, as permissions answers for one, never a refusal.
        assert [run.returncode == 0 for run in done] == [True, False, False, False, False, False, True, True, True]
    # Not written at all, the same bytes or others: a read writes nothing.
    assert state.read_bytes() == before and state.stat().st_mtime_ns == written
    assert _pve_cli_calls(host)[logged:] == [[*read, "--output-format", "json"] for read in READS]
    assert _pve_cli_writes(host) == writes
