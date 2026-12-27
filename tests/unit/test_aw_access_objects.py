"""What init makes on a Proxmox host, and the check of each object against what exists there
(lib/claude_vm/engine/access.py; docs/architecture/engine/4-engine.md §16.4).

The list is the pool with the fleet's mark, the engine's role, the audit role under `proxmox_audit_scope: node`, the
clone role where a person's own template is outside the pool, the user, the user's grants, the token with privilege
separation and the token's grants, each grant for the user and for the token alike, in the order a run makes them; and
nothing else. The engine's role holds what pve/privileges.py's one table needs on every kind of path, so a call added
to the table widens it, and one whose privilege no grant could reach fails here. Under `node` the token holds
`VM.Audit` on `/vms` through the audit role alone, never the engine's role; under `pool`, no grant on a guest outside
the pool but a person's own template. Every value is held to the form Proxmox gives it, a pool's name from a letter
and with no `/`, and no refusal says the value back.

The invariant with a test of its own: `check` answers missing or the engine's own and nothing else, a pool that is not
this fleet's and a token of the list's ID made without privilege separation being refused, never a third answer; and a
role of the engine's own that lacks a privilege gets it appended and loses none, and one that holds more is granted all
the same and said. A role held exactly that holds more (the audit role, the clone role) is neither changed nor granted,
and said with the line that fixes it, or as granted already where its grants are there. A grant of the engine's roles to
the list's user or token that the list does not make is said with the line that removes it, and left. The host a
sentence's init line reaches is given by every caller of check and plan. The module imports the standard library alone.

What the grants let the token do (card E14, the table corrected from experiment 6 on Proxmox VE 9.2.21, 2026-11-22):
E2's script, rendered for the host, run against the stand-in pveum (tests/molecule/fake_pve_cli.py), and what it made
there made again in the fake Proxmox API, which holds the token to the one table: a create's calls and status's succeed
with the token under either scope; under `pool` a read outside the pool is refused, and under `node` it succeeds where a
write, a start and a deletion there are refused. Each with a case of its own: a clone refused without `SDN.Use` on its
source's bridge, at the call, where a start is not; another fleet's pool refused by its `poolid` (experiment 6a); a
storage's content listing the pool's guests' disks and no other VM's; a write of no key, from a token holding no
`VM.Config.*` on the VM, the 403 before `no options specified`; and the role pinned whole, the fifteen privileges, each
on the kind of path init grants it on.
"""

from __future__ import annotations

import dataclasses
import os
import shlex
import ssl
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest
from aw_kit import imports_of, owned_as_recorded
from harness import ENGINE_POOL, ENGINE_ROLE, ENGINE_TOKEN, ENGINE_USER, _pve, _pve_cli, _pve_cli_state, fake_fleet
from hypothesis import given
from hypothesis import strategies as st
from pki import proxmox_pki

from claude_vm.engine import access
from claude_vm.engine import init as engine_init
from claude_vm.fleet import hosts, mark, record, registry
from claude_vm.pve import pin, privileges
from claude_vm.pve.client import Denied, Proxmox, Token
from claude_vm.pve.privileges import Call
from claude_vm.secret import Secret

FLEET = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
OTHER = "0d6c9b1e-2f3a-4b5c-8d7e-6f5a4b3c2d1e"
CONTROLLER = "a1b2c3d4-e5f6-4a7b-9c8d-0e1f2a3b4c5d"
MARK = f"agent-warehouse fleet={FLEET} controller=none"
# A note of the person's own in a pool's comment, which no sentence ever says back.
NOTE = "unit-test-aw-access-note"
USER = "agent-warehouse@pve"
TOKEN = "agent-warehouse@pve!aw"
TEMPLATE = 9500
GUEST_PATHS = "/vms"
# The fake Proxmox's certificate authority, cheap enough to make again on each worker (tests/unit/conftest.py).
EACH_WORKER = {"pki"}


def _host(**changes: object) -> access.Host:
    values: dict[str, object] = {"fleet": FLEET, "node": "pve", "storage": "local-lvm", "bridges": ("vmbr0",)}
    return access.Host(**{**values, **changes})  # type: ignore[arg-type]


# The hosts the list is made for: the default, the pool alone, a person's own template beside each, and more bridges.
HOSTS = {
    "node": _host(),
    "pool": _host(audit_scope="pool"),
    "node, a template of the person's own": _host(custom_template=TEMPLATE, bridges=("vmbr0", "vmbr1")),
    "pool, a template of the person's own": _host(audit_scope="pool", custom_template=TEMPLATE),
    "another pool, user and token": _host(pool="dev-vms", user="automation@pve", token="automation"),
}


def _grants(listed: tuple[access.Object, ...]) -> list[access.Grant]:
    return [each for each in listed if isinstance(each, access.Grant)]


def _roles(listed: tuple[access.Object, ...]) -> dict[str, access.Role]:
    return {each.name: each for each in listed if isinstance(each, access.Role)}


def _everything(listed: tuple[access.Object, ...]) -> access.Found:
    """A host that holds every object of listed as the list makes it."""
    return access.Found(
        pools={each.name: each.comment for each in listed if isinstance(each, access.Pool)},
        roles={each.name: each.privileges for each in listed if isinstance(each, access.Role)},
        users=[each.name for each in listed if isinstance(each, access.User)],
        tokens={each.id: each.privsep for each in listed if isinstance(each, access.Token)},
        grants=_grants(listed),
    )


def _without(found: access.Found, gone: access.Object) -> access.Found:
    """found with one object of the list not there."""
    return access.Found(
        pools={name: comment for name, comment in found.pools.items() if (gone.what, gone.id) != ("pool", name)},
        roles={name: held for name, held in found.roles.items() if (gone.what, gone.id) != ("role", name)},
        users=found.users - ({gone.id} if gone.what == "user" else set()),
        tokens={name: privsep for name, privsep in found.tokens.items() if (gone.what, gone.id) != ("token", name)},
        grants=found.grants - {gone},
    )


def _with_role(found: access.Found, role: str, held: set[str]) -> access.Found:
    return dataclasses.replace(found, roles={**found.roles, role: held})


def _applied(found: access.Found, steps: tuple[access.Step, ...]) -> access.Found:
    """found once a run has made each step: an object made as the list makes it, or privileges appended to a role, as
    Proxmox's role modify --append does, which takes none away."""
    pools, roles = dict(found.pools), {name: set(held) for name, held in found.roles.items()}
    users, tokens, grants = set(found.users), dict(found.tokens), set(found.grants)
    for step in steps:
        obj = step.object
        if step.append:
            assert isinstance(obj, access.Role) and obj.name in roles, "only a role there is appended to"
            roles[obj.name] |= set(step.append)
        elif isinstance(obj, access.Pool):
            pools[obj.name] = obj.comment
        elif isinstance(obj, access.Role):
            roles[obj.name] = set(obj.privileges)
        elif isinstance(obj, access.User):
            users.add(obj.name)
        elif isinstance(obj, access.Token):
            tokens[obj.id] = obj.privsep
        else:
            grants = {each for each in grants if each.id != obj.id} | {obj}
    return access.Found(pools=pools, roles=roles, users=users, tokens=tokens, grants=grants)


def _kind_of(path: str) -> str | None:
    """The kind of pve/privileges.py's table an ACL path is of; None for /vms, every guest at once."""
    for kind, (_, template) in privileges.KINDS.items():
        start = template.split("{", 1)[0]
        if kind != "new" and path.startswith(start) and "/" not in path[len(start) :]:
            return kind
    assert path == GUEST_PATHS, path
    return None


def _ungranted(listed: tuple[access.Object, ...], subject: str) -> dict[str, set[str]]:
    """What the table needs on each kind of path that no role the list grants subject holds there: a VM's through its
    pool, whose roles a member takes; a new VM's through nothing, since no grant of init's reaches a VM a clone has not
    made yet."""
    roles = _roles(listed)
    held: dict[str | None, set[str]] = {}
    for grant in _grants(listed):
        if grant.subject == subject:
            held.setdefault(_kind_of(grant.path), set()).update(roles[grant.role].privileges)
    reached_through = {"vm": "pool", "new": "nothing"}
    lacking = {}
    for kind in privileges.KINDS:
        missing = set(privileges.needed(kind)) - held.get(reached_through.get(kind, kind), set())
        if missing:
            lacking[kind] = missing
    return lacking


# ---------------------------------------------------------------- the list ----


def test_the_list_is_the_pool_the_roles_the_user_its_grants_the_token_and_its_grants() -> None:
    listed = access.objects(_host())
    grants = [
        "/pool/aw-fleet AgentWarehouse",
        "/storage/local-lvm AgentWarehouse",
        "/sdn/zones/localnetwork/vmbr0 AgentWarehouse",
        "/nodes/pve AgentWarehouse",
        "/vms AgentWarehouseAudit",
    ]
    assert [(each.what, each.id) for each in listed] == [
        ("pool", "aw-fleet"),
        ("role", "AgentWarehouse"),
        ("role", "AgentWarehouseAudit"),
        ("user", USER),
        *(("grant", f"{grant} {USER}") for grant in grants),
        ("token", TOKEN),
        *(("grant", f"{grant} {TOKEN}") for grant in grants),
    ]
    # Experiment 6's count with the defaults: two roles, the pool, the user, the token and ten grants.
    assert len(listed) == 15
    token = next(each for each in listed if isinstance(each, access.Token))
    assert (token.user, token.name, token.privsep) == (USER, "aw", True)
    assert all(grant.propagate for grant in _grants(listed))


@pytest.mark.parametrize("host", HOSTS.values(), ids=HOSTS)
def test_each_object_comes_after_what_it_names_and_the_token_between_the_user_s_grants_and_its_own(host) -> None:
    listed = access.objects(host)
    made: set[tuple[str, str]] = set()
    for obj in listed:
        if isinstance(obj, access.Grant):
            assert ("role", obj.role) in made
            assert ("token" if "!" in obj.subject else "user", obj.subject) in made
            if _kind_of(obj.path) == "pool":
                assert ("pool", host.pool) in made
        if isinstance(obj, access.Token):
            assert ("user", obj.user) in made
        made.add((obj.what, obj.id))
    at = next(index for index, obj in enumerate(listed) if isinstance(obj, access.Token))
    users = [index for index, obj in enumerate(listed) if isinstance(obj, access.Grant) and "!" not in obj.subject]
    tokens = [index for index, obj in enumerate(listed) if isinstance(obj, access.Grant) and "!" in obj.subject]
    assert max(users) < at < min(tokens)
    # The token's grants are the user's, path by path and role by role: privilege separation gives what both hold.
    by_user = [(grant.path, grant.role) for grant in _grants(listed) if "!" not in grant.subject]
    assert by_user == [(grant.path, grant.role) for grant in _grants(listed) if "!" in grant.subject]


@pytest.mark.parametrize("host", HOSTS.values(), ids=HOSTS)
def test_no_object_is_outside_the_pool_the_roles_the_user_the_token_the_grants_and_the_mark(host) -> None:
    listed = access.objects(host)
    assert {obj.what for obj in listed} == {"pool", "role", "user", "token", "grant"}
    assert {obj.what for obj in listed} <= set(hosts.MADE)
    assert [type(obj) for obj in listed if not isinstance(obj, (access.Role, access.Grant))] == [
        access.Pool,
        access.User,
        access.Token,
    ]
    (pool,) = [obj for obj in listed if isinstance(obj, access.Pool)]
    user, token = (obj for obj in listed if isinstance(obj, (access.User, access.Token)))
    assert pool.name == host.pool
    # The pool's comment is the fleet's mark and nothing beside it, controller=none.
    assert pool.comment == f"agent-warehouse fleet={host.fleet} controller=none"
    assert mark.parse(pool.comment) == mark.Mark(host.fleet, mark.NONE)
    # The user, which fleets share, is the engine's; the token, which they never share, carries the fleet's mark (E8).
    assert (user.comment, token.comment) == ("agent-warehouse", pool.comment)
    assert {grant.subject for grant in _grants(listed)} == {user.id, token.id}
    assert {grant.role for grant in _grants(listed)} == set(_roles(listed))
    # Every role holds privileges of the one table alone: none of the list's own.
    named = {call.privileges[0] for call in privileges.CALLS if call.privileges}
    assert all(set(role.privileges) <= named for role in _roles(listed).values())
    # Each is recorded in host.yml's made as it is named, when this engine makes it.
    for obj in listed:
        assert hosts.MADE_ID.fullmatch(obj.id)
        assert hosts.Made(obj.what, obj.id, "engine").id == obj.id
    assert len({(obj.what, obj.id) for obj in listed}) == len(listed)


def test_the_names_are_the_engine_s_own_and_one_set() -> None:
    assert (access.USER, access.TOKEN, access.POOL) == ("agent-warehouse@pve", "aw", "aw-fleet")
    assert (access.ROLE, access.AUDIT_ROLE, access.CLONE_ROLE) == (
        "AgentWarehouse",
        "AgentWarehouseAudit",
        "AgentWarehouseClone",
    )
    # init reads the same names from this module (card E7, E1's point 3), and the harness makes the same objects in the
    # fake: held equal here.
    assert engine_init.OWN_NAMES == {"pool": access.POOL, "user": access.USER, "token": f"{access.USER}!{access.TOKEN}"}
    harness = (ENGINE_USER, ENGINE_TOKEN, ENGINE_POOL, ENGINE_ROLE)
    assert harness == (access.USER, access.TOKEN, access.POOL, access.ROLE)
    host = _host()
    assert (host.user, host.token, host.pool, host.audit_scope) == (access.USER, access.TOKEN, access.POOL, "node")
    # A pool's name and its words are the settings table's one rule (card E5's landing), which proxmox_pool's form
    # holds a value to where it is written and read, and init's --pool to before anything is sent: never a copy here.
    assert (access.POOL_NAME.pattern, access.POOL_RULE) == (registry.POOL_NAME.pattern, registry.POOL_NAME.said)
    assert registry.POOL_NAME.allows(access.POOL)


# ---------------------------------------------------------------- the roles: A6's one table ----


@pytest.mark.parametrize("host", HOSTS.values(), ids=HOSTS)
def test_the_engine_s_role_holds_what_the_table_needs_and_every_need_is_granted_where_it_is_checked(host) -> None:
    listed = access.objects(host)
    role = _roles(listed)[access.ROLE]
    union = set().union(*(privileges.needed(kind) for kind in privileges.KINDS))
    assert set(role.privileges) == union and list(role.privileges) == sorted(union)
    assert not role.exact
    for subject in (host.user, f"{host.user}!{host.token}"):
        assert _ungranted(listed, subject) == {}
    on = {_kind_of(grant.path) for grant in _grants(listed) if grant.role == access.ROLE}
    assert on == {"pool", "storage", "bridge", "node"}
    assert {grant.path for grant in _grants(listed) if _kind_of(grant.path) == "bridge"} == {
        f"/sdn/zones/localnetwork/{bridge}" for bridge in host.bridges
    }


def test_a_call_added_to_the_table_widens_the_role_and_one_no_grant_reaches_is_found(monkeypatch) -> None:
    # The role is the table's, read when the list is made: a call added with its privilege is granted with no list of
    # this module's to change.
    added = Call("unit_test_call", "GET", "/nodes/{node}/unit-test", "Sys.Modify", "node")
    monkeypatch.setattr(privileges, "CALLS", (*privileges.CALLS, added))
    listed = access.objects(_host())
    assert "Sys.Modify" in _roles(listed)[access.ROLE].privileges
    assert _ungranted(listed, USER) == {}
    # One checked only on a VM a clone has not made yet, which no grant of init's reaches, is named.
    unreachable = Call("unit_test_call", "POST", "/nodes/{node}/unit-test", "VM.Allocate", ("new",))
    monkeypatch.setattr(privileges, "CALLS", (*privileges.CALLS, unreachable))
    assert _ungranted(access.objects(_host()), USER) == {"new": {"VM.Allocate"}}


def test_under_node_the_token_reads_every_guest_through_the_audit_role_alone() -> None:
    listed = access.objects(_host())
    audit = _roles(listed)[access.AUDIT_ROLE]
    assert (audit.privileges, audit.exact) == (("VM.Audit",), True)
    on_guests = [grant for grant in _grants(listed) if grant.path.startswith(GUEST_PATHS)]
    assert [(grant.path, grant.role, grant.subject) for grant in on_guests] == [
        (GUEST_PATHS, access.AUDIT_ROLE, USER),
        (GUEST_PATHS, access.AUDIT_ROLE, TOKEN),
    ]
    # The engine's role, which writes, is granted on no guest outside the pool.
    assert not [grant for grant in _grants(listed) if grant.role == access.ROLE and grant.path.startswith(GUEST_PATHS)]


def test_under_pool_the_token_holds_nothing_on_a_guest_outside_the_pool() -> None:
    listed = access.objects(_host(audit_scope="pool"))
    assert set(_roles(listed)) == {access.ROLE}
    assert not [grant for grant in _grants(listed) if grant.path.startswith(GUEST_PATHS)]
    assert {(grant.path, grant.role) for grant in _grants(listed)} == {
        ("/pool/aw-fleet", access.ROLE),
        ("/storage/local-lvm", access.ROLE),
        ("/sdn/zones/localnetwork/vmbr0", access.ROLE),
        ("/nodes/pve", access.ROLE),
    }
    assert len(listed) == 12


@pytest.mark.parametrize("scope", ["node", "pool"])
def test_a_template_of_the_person_s_own_is_read_and_cloned_through_a_role_of_its_own_on_its_path_alone(scope) -> None:
    listed = access.objects(_host(audit_scope=scope, custom_template=TEMPLATE, bridges=("vmbr0", "vmbr1")))
    clone = _roles(listed)[access.CLONE_ROLE]
    assert (clone.privileges, clone.exact) == (("VM.Audit", "VM.Clone"), True)
    path = f"{GUEST_PATHS}/{TEMPLATE}"
    assert [(grant.role, grant.subject) for grant in _grants(listed) if grant.path == path] == [
        (access.CLONE_ROLE, USER),
        (access.CLONE_ROLE, TOKEN),
    ]
    guests = {grant.path for grant in _grants(listed) if grant.path.startswith(GUEST_PATHS)}
    assert guests == ({GUEST_PATHS, path} if scope == "node" else {path})
    # Its bridges are granted beside the base template's, since a clone asks SDN.Use on each.
    assert {grant.path for grant in _grants(listed) if _kind_of(grant.path) == "bridge"} == {
        "/sdn/zones/localnetwork/vmbr0",
        "/sdn/zones/localnetwork/vmbr1",
    }


# ---------------------------------------------------------------- the host's values ----


def _settings(**changes: object) -> dict[str, object]:
    return {
        "proxmox_node": "pve",
        "proxmox_storage": "local-lvm",
        "proxmox_bridge": "vmbr0",
        "proxmox_pool": "",
        "proxmox_audit_scope": registry.row("proxmox_audit_scope").default,
        **changes,
    }


def test_the_host_is_read_from_its_settings() -> None:
    assert access.SCOPES == registry.row("proxmox_audit_scope").choices == ("node", "pool")
    assert access.Host.of(_settings(), fleet=FLEET) == _host()
    assert access.Host.of(_settings(proxmox_pool="dev-vms"), fleet=FLEET).pool == "dev-vms"
    assert access.Host.of(_settings(proxmox_audit_scope="pool"), fleet=FLEET).audit_scope == "pool"
    given = access.Host.of(_settings(), fleet=FLEET, user="automation@pve", token="automation")
    assert (given.user, given.token) == ("automation@pve", "automation")
    # The base template's bridge, which falls back to proxmox_bridge, then a person's template's, each once.
    assert access.Host.of(_settings(proxmox_template_bridge="vmbr1"), fleet=FLEET).bridges == ("vmbr1",)
    custom = access.Host.of(_settings(), fleet=FLEET, custom_template=TEMPLATE, custom_bridges=("vmbr2", "vmbr0"))
    assert (custom.bridges, custom.custom_template) == (("vmbr0", "vmbr2"), TEMPLATE)


def test_the_seed_route_s_grant_is_three_exact_roles_each_on_its_one_path_and_never_deletes_a_file() -> None:
    """Card E17: on the seed route with its storage named, privileges.SEED_ROUTE's sets, each an exact role of the
    engine's own granted the user and the token on the storage, the node or the pool; read from the settings alone
    under proxmox_template_route: api, and none without a storage named or under ssh."""
    seeded, plain = _host(files="local"), _host()
    added = [each for each in access.objects(seeded) if each not in access.objects(plain)]
    on = {"storage": "/storage/local", "node": "/nodes/pve", "pool": f"/pool/{access.POOL}"}
    roles = {each.name: each for each in added if isinstance(each, access.Role)}
    grants = {(each.path, each.role, each.subject) for each in added if isinstance(each, access.Grant)}
    assert set(roles) == set(access.SEED_ROLES.values()) and set(roles) <= set(access.ROLES)
    for kind, held in privileges.SEED_ROUTE:
        role = roles[access.SEED_ROLES[kind]]
        assert (role.privileges, role.exact) == (tuple(sorted(held)), True)
        subjects = (access.USER, f"{access.USER}!{access.TOKEN}")
        assert {(on[kind], role.name, subject) for subject in subjects} <= grants
    assert len(grants) == 6 and not any("Datastore.Allocate" in each.privileges for each in roles.values())
    route = {"proxmox_template_route": "api", "proxmox_template_file_storage": "local"}
    assert access.Host.of(_settings(**route), fleet=FLEET) == seeded
    for changed in ({**route, "proxmox_template_route": "ssh"}, {**route, "proxmox_template_file_storage": ""}):
        assert access.Host.of(_settings(**changed), fleet=FLEET) == plain


REFUSED = [
    *(("pool", value, "the pool's name") for value in ("a/b", "1pool", "_pool", "my pool", "a:b", "unitpool\n", "")),
    ("pool", "p" * 65, "the pool's name"),
    *(("user", value, "the token's user") for value in ("agent-warehouse", "a@b", "x@pve\n", "a b@pve", "@pve")),
    ("user", "u" * 61 + "@pve", "at most 64 characters"),
    ("user", "root@pam", "never root@pam"),
    *(("token", value, "the token's ID") for value in ("a", "1aw", "aw\n", "a w", "aw!x", "")),
    ("node", "pve\n", "the node's name"),
    ("node", "-pve", "the node's name"),
    ("storage", "local lvm", "the storage's name"),
    # The Kelvin sign and the long s, which Python's [a-z] takes under (?i), and a name longer than 64 characters.
    *(("storage", value, "the storage's name") for value in ("\u212aal", "lo\u017fal", "s" * 65)),
    ("bridges", (), "one bridge's name at least"),
    ("bridges", ["vmbr0"], "one bridge's name at least"),
    ("bridges", ("vm br",), "a bridge's name"),
    ("bridges", ("vmbr0\n",), "a bridge's name"),
    ("bridges", ("vmbr0", "vmbr0"), "each bridge once"),
    ("audit_scope", "all", "proxmox_audit_scope is one of node, pool"),
    *(("custom_template", value, "a template's ID") for value in (99, 0, True, "9500", 10**9)),
    *(("fleet", value, "the fleet's ID") for value in (FLEET.upper(), "", FLEET + "\n")),
    *(("files", value, "the seed route's storage's name") for value in ("local lvm", "-", None)),
]


@pytest.mark.parametrize(("name", "value", "words"), REFUSED)
def test_a_value_proxmox_makes_no_object_by_is_refused_before_any_and_never_said_back(name, value, words) -> None:
    with pytest.raises(access.Refused, match=words) as refused:
        _host(**{name: value})
    if isinstance(value, str) and len(value) > 3 and value != "root@pam":
        assert value.strip() not in str(refused.value) and "\n" not in str(refused.value)


# ---------------------------------------------------------------- the check: missing or the engine's own ----


def _found_states(listed: tuple[access.Object, ...]) -> list[access.Found]:
    """What a host may hold of the list: nothing, everything, everything but one object, each role lacking a
    privilege or holding one more, each grant there but not propagating, and a user, a token or a grant of another
    name beside them."""
    everything = _everything(listed)
    states = [access.Found(), everything, *(_without(everything, obj) for obj in listed)]
    for role in _roles(listed).values():
        states.append(_with_role(everything, role.name, set(role.privileges[1:])))
        states.append(_with_role(everything, role.name, {*role.privileges, "Sys.Modify"}))
        states.append(_with_role(everything, role.name, set()))
    for grant in _grants(listed):
        moved = dataclasses.replace(grant, propagate=False)
        states.append(dataclasses.replace(everything, grants={*everything.grants - {grant}, moved}))
    states.append(
        access.Found(
            users=["someone@pve"],
            tokens={"someone@pve!aw": True},
            grants=[access.Grant("/pool/aw-fleet", access.ROLE, "someone@pve")],
            roles={"PVEAuditor": {"VM.Audit"}},
        )
    )
    return states


@pytest.mark.parametrize("host", HOSTS.values(), ids=HOSTS)
def test_check_answers_missing_or_the_engine_s_own_and_nothing_else(host) -> None:
    listed = access.objects(host)
    answered = set()
    for found in _found_states(listed):
        for obj in listed:
            answer = access.check(obj, found, host_flag="")
            assert answer.state in (access.MISSING, access.OWN)
            if answer.state == access.MISSING:
                assert (answer.lacking, answer.beyond) == ((), ())
            answered.add((obj.what, answer.state))
    kinds = ("pool", "role", "user", "token", "grant")
    assert answered == {(what, state) for what in kinds for state in access.ANSWERS}
    with pytest.raises(ValueError, match="check answers one of missing, own"):
        access.Answer("today's")


@pytest.mark.parametrize("host", HOSTS.values(), ids=HOSTS)
def test_what_the_list_makes_is_the_engine_s_own_and_what_is_not_there_missing(host) -> None:
    listed = access.objects(host)
    everything = _everything(listed)
    assert [access.check(obj, everything, host_flag="") for obj in listed] == [access.Answer(access.OWN)] * len(listed)
    nothing = access.Found()
    assert [access.check(obj, nothing, host_flag="") for obj in listed] == [access.Answer(access.MISSING)] * len(listed)
    for obj in listed:
        assert access.check(obj, _without(everything, obj), host_flag="").state == access.MISSING
    # A grant that does not propagate is not the list's grant: made again, as the list makes it.
    for grant in _grants(listed):
        moved = dataclasses.replace(everything, grants={dataclasses.replace(grant, propagate=False)})
        assert access.check(grant, moved, host_flag="").state == access.MISSING


@pytest.mark.parametrize(
    "comment",
    [MARK, f"{NOTE}\n{MARK}", f"{MARK} {NOTE}", f"x6 note\n{MARK}"],
    ids=["the mark", "a note above it", "a note beside it", "experiment 6's comment"],
)
def test_a_pool_whose_comment_carries_this_fleet_s_mark_is_the_engine_s_own(comment) -> None:
    (pool, *_) = access.objects(_host())
    assert access.check(pool, access.Found(pools={"aw-fleet": comment}), host_flag="") == access.Answer(access.OWN)


@pytest.mark.parametrize(
    ("comment", "words"),
    [
        ("", "carries no mark of a fleet"),
        (NOTE, "carries no mark of a fleet"),
        (f"agent-warehouse fleet={OTHER} controller=none {NOTE}", f"names another fleet, {OTHER}"),
        (f"{NOTE} agent-warehouse fleet={FLEET} controller={CONTROLLER}", "this fleet has a control VM"),
        (f"agent-warehouse fleet={FLEET} controller=nobody {NOTE}", "does not read as one"),
        (f"{MARK}\n{MARK}", "more than once"),
    ],
)
def test_a_pool_that_is_not_this_fleet_s_is_refused_with_the_mark_s_sentence_and_nothing_planned(comment, words):
    listed = access.objects(_host())
    found = access.Found(pools={"aw-fleet": comment})
    with pytest.raises(access.NotOwn, match=words) as refused:
        access.check(listed[0], found, host_flag="")
    assert NOTE not in str(refused.value)
    if words.startswith(("carries", "names", "this fleet")):
        theirs = mark.parse(comment)
        assert str(refused.value) == mark.may_change(theirs, record.first(FLEET))
    with pytest.raises(access.NotOwn, match=words):
        access.plan(listed, found, host_flag="")


def test_check_and_plan_take_only_the_list_s_objects_and_a_found() -> None:
    (pool, *_) = access.objects(_host())
    with pytest.raises(TypeError, match="a Found"):
        access.check(pool, {"aw-fleet": MARK}, host_flag="")  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="one of Pool, Role, User, Token, Grant"):
        access.check("aw-fleet", access.Found(), host_flag="")  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="a Host"):
        access.objects({"pool": "aw-fleet"})  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="an ACL entry is a Grant"):
        access.Found(grants=[("/vms", access.AUDIT_ROLE, USER)])  # type: ignore[list-item]
    # A token is told with its privilege separation, never by its ID alone.
    for tokens in ([TOKEN], {TOKEN: 1}, {TOKEN: "1"}):
        with pytest.raises(TypeError, match="privilege separation is a bool"):
            access.Found(tokens=tokens)  # type: ignore[arg-type]


def test_a_token_is_the_engine_s_own_only_by_its_full_id_and_with_privilege_separation() -> None:
    listed = access.objects(_host())
    (token,) = [each for each in listed if isinstance(each, access.Token)]
    assert access.check(token, access.Found(tokens={TOKEN: True}), host_flag="") == access.Answer(access.OWN)
    # Another user's token of the same ID is not the engine's: the engine's is missing, and made.
    for other in ("someone@pve!aw", "agent-warehouse@pam!aw", "agent-warehouse@pve!aw2"):
        found = access.Found(tokens={other: True})
        assert access.check(token, found, host_flag="") == access.Answer(access.MISSING)
        assert access.Step(token) in access.plan(listed, found, host_flag="").steps
    # One made without privilege separation holds every privilege of its user: refused, with the line that deletes it
    # and the way to one of the fleet's own beside it, and nothing planned.
    unseparated = dataclasses.replace(_everything(listed), tokens={TOKEN: False})
    with pytest.raises(access.NotOwn) as refused:
        access.check(token, unseparated, host_flag="")
    assert str(refused.value) == (
        "The token aw of agent-warehouse@pve is there without privilege separation, so it holds every privilege its"
        " user holds, not only its own grants: it is not one init makes. As root on the Proxmox host, pveum user token"
        " delete agent-warehouse@pve aw deletes it, and init then makes it again; or aw init --token-id <id>, with an"
        " ID of the fleet's own, makes one beside it."
    )
    with pytest.raises(access.NotOwn, match="without privilege separation"):
        access.plan(listed, access.Found(tokens={TOKEN: False}), host_flag="")


def test_the_token_s_sentence_names_the_host_its_caller_gives_and_every_caller_gives_one() -> None:
    listed = access.objects(_host())
    (token,) = [each for each in listed if isinstance(each, access.Token)]
    unseparated = access.Found(tokens={TOKEN: False})
    callers = (
        lambda flag: access.check(token, unseparated, host_flag=flag),
        lambda flag: access.plan(listed, unseparated, host_flag=flag),
    )
    for refuse in callers:
        with pytest.raises(access.NotOwn) as further:
            refuse("nuc")
        # The printer writes a placeholder's option after every part with a real value, the host's flag among them.
        assert "or aw init --host nuc --token-id <id>, with an ID of the fleet's own, makes one beside it." in str(
            further.value
        )
        with pytest.raises(access.NotOwn) as one:
            refuse("")
        assert "--host" not in str(one.value)
        with pytest.raises(ValueError, match="host_flag"):
            refuse("no such/host")
    # Keyword-only and with no default: a caller that names no host is refused before anything is read.
    with pytest.raises(TypeError, match="host_flag"):
        access.check(token, unseparated)  # type: ignore[call-arg]
    with pytest.raises(TypeError, match="host_flag"):
        access.plan(listed, unseparated)  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        access.check(token, unseparated, "nuc")  # type: ignore[misc]


# ---------------------------------------------------------------- what a run makes of it ----


@pytest.mark.parametrize("host", HOSTS.values(), ids=HOSTS)
def test_a_fresh_host_gets_every_object_in_order_and_a_second_run_changes_nothing(host) -> None:
    listed = access.objects(host)
    first = access.plan(listed, access.Found(), host_flag="")
    assert first == access.Plan(tuple(access.Step(obj) for obj in listed), ())
    after = _applied(access.Found(), first.steps)
    assert all(access.check(obj, after, host_flag="").state == access.OWN for obj in listed)
    assert access.plan(listed, after, host_flag="") == access.Plan((), ())


def test_only_what_is_missing_is_made() -> None:
    listed = access.objects(_host())
    everything = _everything(listed)
    for obj in listed:
        assert access.plan(listed, _without(everything, obj), host_flag="").steps == (access.Step(obj),)
    grant = _grants(listed)[0]
    moved = {*everything.grants - {grant}, dataclasses.replace(grant, propagate=False)}
    unpropagated = dataclasses.replace(everything, grants=moved)
    assert access.plan(listed, unpropagated, host_flag="").steps == (access.Step(grant),)


# Each host the list is made for, the seed route's three exact roles among them.
PLANNED = [*HOSTS.values(), _host(files="local"), _host(custom_template=TEMPLATE, files="local")]
# Privileges a role may hold beyond its own: a person's hand, or a release whose table had more.
MORE = ("Datastore.Allocate", "Pool.Allocate", "Sys.Modify", "VM.Allocate", "VM.Console")


@given(data=st.data())
def test_a_role_lacking_a_privilege_is_appended_to_and_one_holding_more_is_granted_unless_held_exactly(
    data: st.DataObject,
) -> None:
    """For any privileges each role of the engine's holds, or none, and any of its grants gone, the
    plan appends to each role exactly what it needs and does not hold, takes nothing away, and makes each missing grant
    but a role's held exactly that holds more, which is neither appended to nor granted; each role holding more is said
    once with the line that keeps it to its own; and a second plan, once the first is made, makes nothing."""
    listed = access.objects(data.draw(st.sampled_from(PLANNED)))
    roles, grants = _roles(listed), _grants(listed)
    found = _everything(listed)
    for name, role in roles.items():
        if data.draw(st.booleans()):
            lacking = data.draw(st.sets(st.sampled_from(role.privileges), max_size=2))
            others = [each for each in MORE if each not in role.privileges]
            more = data.draw(st.sets(st.sampled_from(others), max_size=2))
            found = _with_role(found, name, (set(role.privileges) - lacking) | more)
        elif data.draw(st.booleans()):
            found = _without(found, role)
    for grant in data.draw(st.sets(st.sampled_from(grants))):
        found = _without(found, grant)
    held = {name: set(found.roles[name]) for name in roles if name in found.roles}
    beyond = {name: more for name, role in roles.items() if (more := held.get(name, set()) - set(role.privileges))}
    withheld = {name for name in beyond if roles[name].exact}
    planned = access.plan(listed, found, host_flag="")
    expected = []
    for obj in listed:
        if isinstance(obj, access.Role) and obj.name not in withheld:
            if obj.name not in held:
                expected.append(access.Step(obj))
            elif set(obj.privileges) - held[obj.name]:
                expected.append(access.Step(obj, tuple(sorted(set(obj.privileges) - held[obj.name]))))
        elif isinstance(obj, access.Grant) and obj.role not in withheld and obj not in found.grants:
            expected.append(access.Step(obj))
    assert planned.steps == tuple(expected)
    assert len(planned.said) == len(beyond)
    for name, said in zip([name for name in roles if name in beyond], planned.said, strict=True):
        assert said.startswith(f"The role {name} holds ") and (
            f"pveum role modify {name} --privs {','.join(roles[name].privileges)} keeps it to" in said
        ), said
        granted_there = any(each.role == name and each in found.grants for each in grants)
        assert ("so it is not granted" in said) is (name in withheld and not granted_there), said
    after = _applied(found, planned.steps)
    assert all(held[name] <= set(after.roles[name]) for name in held)
    assert access.plan(listed, after, host_flag="").steps == ()


# What a release whose table had more left, or a person's hand: B4 to B6 had Pool.Allocate, which would let the token
# change its pool's mark; Sys.Modify and Datastore.Allocate reach the whole node and storage.
WIDER = ("Datastore.Allocate", "Pool.Allocate", "Sys.Modify")


@pytest.mark.parametrize("there", ["everything", "the role alone"])
def test_the_engine_s_role_holding_more_is_granted_all_the_same_and_said_with_the_line_that_keeps_it(there) -> None:
    listed = access.objects(_host())
    role = _roles(listed)[access.ROLE]
    base = _everything(listed) if there == "everything" else access.Found()
    found = _with_role(base, access.ROLE, {*role.privileges, *WIDER})
    assert access.check(role, found, host_flag="") == access.Answer(access.OWN, (), WIDER)
    planned = access.plan(listed, found, host_flag="")
    # Never withheld (the coordinator's ruling): every grant of it the host lacks is made, none taken away.
    made = [step.object for step in planned.steps]
    expected = [] if there == "everything" else [obj for obj in listed if obj != role]
    assert made == expected and all(not step.append for step in planned.steps)
    (said,) = planned.said
    assert said == (
        f"The role AgentWarehouse holds {', '.join(WIDER)} beyond what the engine needs, and is granted on"
        " /pool/aw-fleet, /storage/local-lvm, /sdn/zones/localnetwork/vmbr0, /nodes/pve all the same, since init never"
        " takes a privilege away: there the token holds each of them. As root on the Proxmox host, pveum role modify"
        f" AgentWarehouse --privs {','.join(role.privileges)} keeps it to what the engine needs."
    )
    assert len(role.privileges) == 15 and not set(WIDER) & set(role.privileges)


def test_check_answers_what_the_engine_s_own_role_lacks_and_holds_beyond_its_own() -> None:
    listed = access.objects(_host())
    role = _roles(listed)[access.ROLE]
    wanted = set(role.privileges)
    for held in ({"VM.Audit"}, {"VM.Audit", "Sys.Modify"}, set()):
        found = _with_role(_everything(listed), access.ROLE, held)
        answer = access.Answer(access.OWN, tuple(sorted(wanted - held)), tuple(sorted(held - wanted)))
        assert access.check(role, found, host_flag="") == answer, held


EXACT = [
    (_host(), access.AUDIT_ROLE, "VM.Audit", GUEST_PATHS, "every guest there"),
    (
        _host(custom_template=TEMPLATE),
        access.CLONE_ROLE,
        "VM.Audit,VM.Clone",
        f"{GUEST_PATHS}/{TEMPLATE}",
        "that template",
    ),
]


@pytest.mark.parametrize(("host", "role", "own", "path", "over"), EXACT, ids=["the audit role", "the clone role"])
def test_a_role_held_exactly_that_holds_more_is_said_word_for_word_granted_or_not(host, role, own, path, over) -> None:
    # The sentences, word for word, check's answers, and on a fresh host no grant of the role at all.
    listed = access.objects(host)
    wanted = own.split(",")
    fresh = _with_role(access.Found(), role, {*wanted, "VM.Allocate"})
    assert access.check(_roles(listed)[role], fresh, host_flag="") == access.Answer(access.OWN, (), ("VM.Allocate",))
    planned = access.plan(listed, fresh, host_flag="")
    # On a fresh host neither the role nor any grant of it is made, for the user or the token; nothing is appended to.
    assert not [step for step in planned.steps if step.object == _roles(listed)[role] or step.append]
    assert not [step for step in planned.steps if getattr(step.object, "role", None) == role]
    assert planned.said == (
        f"The role {role} holds VM.Allocate beyond {own.replace(',', ', ')}, so it is not granted: on {path} it would"
        f" give the token each of them over {over}. As root on the Proxmox host, pveum role modify {role}"
        f" --privs {own} keeps it to {own.replace(',', ', ')}, and init then grants it.",
    )
    granted = _with_role(_everything(listed), role, {*wanted, "VM.Console"})
    assert access.plan(listed, granted, host_flag="").said == (
        f"The role {role} holds VM.Console beyond {own.replace(',', ', ')} and is granted on {path} already: there it"
        f" gives each of them over {over} now. As root on the Proxmox host, pveum role modify {role} --privs {own}"
        f" keeps it to {own.replace(',', ', ')}.",
    )
    token_grant = next(each for each in _grants(listed) if each.role == role and "!" in each.subject)
    partly = access.plan(listed, _without(granted, token_grant), host_flag="")
    assert partly.steps == () and "is granted on" in partly.said[0]
    short = _with_role(access.Found(), role, {*wanted[:-1], "VM.Allocate"})
    assert access.check(_roles(listed)[role], short, host_flag="") == access.Answer(
        access.OWN, (wanted[-1],), ("VM.Allocate",)
    )


# A host set up under node, its template named, a storage and bridge of its own: then run with every setting the
# default but proxmox_audit_scope pool and no template.
BEFORE = _host(custom_template=TEMPLATE, storage="old", bridges=("vmbr0", "vmbr9"))
AFTER = _host(audit_scope="pool")


def test_a_grant_the_settings_no_longer_make_is_said_with_its_delete_line_and_never_taken_away() -> None:
    listed = access.objects(AFTER)
    found = _everything(access.objects(BEFORE))
    planned = access.plan(listed, found, host_flag="")
    # Nothing is taken away: the steps are what the new settings make that is missing, and nothing else.
    assert {type(step.object) for step in planned.steps} == {access.Grant}
    assert all(step.object in listed and not step.append for step in planned.steps)
    made = {(each.path, each.role, each.subject) for each in _grants(listed)}
    left = sorted({(each.path, each.role, each.subject) for each in found.grants} - made)
    assert [path for path, _, _ in left] == [
        "/sdn/zones/localnetwork/vmbr9",
        "/sdn/zones/localnetwork/vmbr9",
        "/storage/old",
        "/storage/old",
        "/vms",
        "/vms",
        f"/vms/{TEMPLATE}",
        f"/vms/{TEMPLATE}",
    ]
    kinds = {USER: "--users", TOKEN: "--tokens"}
    assert list(planned.said) == [
        f"The role {role} is granted to {subject} on {path}, which init does not grant with these settings, and is"
        f" left there, since init never takes a grant away: there it gives {subject} each of its privileges all the"
        f" same. As root on the Proxmox host, {shlex.join(['pveum', 'acl', 'delete', path, '--roles', role])}"
        f" {kinds[subject]} {shlex.quote(subject)} removes it."
        for path, role, subject in left
    ]
    # Once the person removes them, nothing is said; the same host under node again says nothing either.
    kept = {each for each in found.grants if (each.path, each.role, each.subject) not in set(left)}
    assert access.plan(listed, dataclasses.replace(found, grants=kept), host_flag="").said == ()
    assert access.plan(access.objects(BEFORE), found, host_flag="") == access.Plan((), ())


def test_only_a_grant_of_the_engine_s_roles_to_the_list_s_user_or_token_is_said() -> None:
    listed = access.objects(AFTER)
    everything = _everything(listed)
    others = [
        access.Grant("/vms", access.AUDIT_ROLE, "someone@pve"),
        access.Grant("/vms", access.AUDIT_ROLE, "someone@pve!aw"),
        access.Grant("/vms", "PVEAuditor", USER),
        access.Grant("/vms", "PVEVMAdmin", TOKEN),
        access.Grant("/vms/1\n00", access.AUDIT_ROLE, TOKEN),
        access.Grant("vms", access.AUDIT_ROLE, TOKEN),
        access.Grant("/vms/\x1b[2J", access.AUDIT_ROLE, TOKEN),
    ]
    beside = dataclasses.replace(everything, grants={*everything.grants, *others})
    assert access.plan(listed, beside, host_flag="") == access.Plan((), ())
    # One there twice, propagating and not, is said once.
    twice = {access.Grant("/vms", access.AUDIT_ROLE, TOKEN), access.Grant("/vms", access.AUDIT_ROLE, TOKEN, False)}
    doubled = dataclasses.replace(everything, grants={*everything.grants, *twice})
    (said,) = access.plan(listed, doubled, host_flag="").said
    assert said.endswith(
        "As root on the Proxmox host, pveum acl delete /vms --roles AgentWarehouseAudit --tokens"
        " 'agent-warehouse@pve!aw' removes it."
    )


def test_what_a_host_holds_is_said_as_one_line_of_plain_text() -> None:
    listed = access.objects(_host())
    found = _with_role(access.Found(), access.AUDIT_ROLE, {"VM.Audit", "Sys.Modify\n\x1b[2Jrm -rf /"})
    (said,) = access.plan(listed, found, host_flag="").said
    assert "\n" not in said and "\x1b" not in said


# ---------------------------------------------------------------- what the module imports ----


def test_the_module_imports_nothing_outside_the_standard_library(home) -> None:
    added = imports_of(module="claude_vm.engine.access", home=home) - imports_of(module="claude_vm.engine", home=home)
    assert "claude_vm.engine.access" in added, sorted(added)
    assert sorted({name.split(".")[0] for name in added} - set(sys.stdlib_module_names) - {"claude_vm"}) == []
    assert not added & {"asyncio", "subprocess"}


# ---------------------------------------------------------------- what the grants let the token do (card E14) ----

# The fake Proxmox's template, a guest made a member of the pool, one left outside it, the VMID a clone makes, and a
# bridge none of init's grants reaches.
SOURCE = 9000
MEMBER = 9010
OUTSIDE = 9011
STOPPED = 9012
NEW = 9020
UNGRANTED_BRIDGE = "vmbr9"
KEYS = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITestKeyDoNotUse+/= dev@mac"
# What experiment 6 found the engine's role needs, each on the kind of path init grants it on: fifteen, each refused a
# call of the base without it, and none more.
FIFTEEN = {
    "pool": {
        "VM.Allocate",
        "VM.Clone",
        "VM.Audit",
        "VM.Config.Options",
        "VM.Config.Cloudinit",
        "VM.Config.CPU",
        "VM.Config.Memory",
        "VM.Config.Disk",
        "VM.PowerMgmt",
        "VM.GuestAgent.Audit",
        "Pool.Audit",
    },
    "storage": {"Datastore.AllocateSpace", "Datastore.Audit"},
    "bridge": {"SDN.Use"},
    "node": {"Sys.Audit"},
}


@pytest.fixture(scope="module")
def pki(tmp_path_factory):
    return proxmox_pki(tmp_path_factory.mktemp("pki"), key_usage=True)


@dataclasses.dataclass(frozen=True)
class Granted:
    """The fake Proxmox at base, its state in directory, holding what E2's script made for host, and the token it
    made, held to the one table."""

    base: str
    directory: Path
    host: access.Host
    token: Token
    pki: dict

    def client(self) -> Proxmox:
        return Proxmox(self.base, pin.kept(self.pki["ca"]), self.token)

    def owned(self, client: Proxmox, vmid: int):
        """The VM at vmid as a write takes it, from the token's own read of it now."""
        return owned_as_recorded(client.config("pve", vmid))

    def raw(self, method: str, endpoint: str, **params: object) -> tuple[int, str]:
        """One request of the token's sent as it is, past the client's own refusals: its status and Proxmox's
        reason."""
        body = urllib.parse.urlencode(params).encode()
        request = urllib.request.Request(
            f"{self.base}/api2/json/{endpoint}",
            data=body if method != "GET" else None,
            method=method,
            headers={"Authorization": f"PVEAPIToken={self.token.id}={self.token.secret.reveal()}"},
        )
        unverified = ssl.create_default_context()
        unverified.check_hostname = False
        unverified.verify_mode = ssl.CERT_NONE
        try:
            with urllib.request.urlopen(request, timeout=10, context=unverified) as answer:
                return answer.status, answer.reason
        except urllib.error.HTTPError as refused:
            with refused:
                return refused.code, refused.reason


def _scripted(directory: Path, host: access.Host) -> dict:
    """What E2's script, rendered for host and run as `sh -s` on a fresh host, made there: the stand-in's state."""
    stand_in = _pve_cli(directory / "stand-in")
    ran = subprocess.run(
        ["/bin/sh", "-s", "--"],
        input=access.as_script(host, host_flag=""),
        env={"PATH": os.pathsep.join([str(stand_in), "/usr/bin", "/bin"]), "LC_ALL": "C"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert ran.returncode == 0, ran.stderr
    return _pve_cli_state(stand_in)


def _granted(directory: Path, pki: dict, scope: str):
    """The fake Proxmox holding, under enforcement, the pool, roles, user, token and grants E2's script made for a
    host of scope on the stand-in, each made again through the API as it stands there; the template and MEMBER the
    pool's members, and every guest agent answering at once."""
    host = _host(audit_scope=scope)
    made = _scripted(directory, host)
    certificate = (pki["cert"], pki["key"])
    for base in fake_fleet(directory, certificate=certificate, enforce=True):
        _pve(base, "POST", "pools", poolid=host.pool, comment=made["pools"][host.pool]["comment"])
        for role in access.ROLES:
            if role in made["roles"]:
                _pve(base, "POST", "access/roles", roleid=role, privs=",".join(made["roles"][role]))
        _pve(base, "POST", "access/users", userid=host.user)
        token_id = f"{host.user}!{host.token}"
        privsep = made["tokens"][token_id]["privsep"]
        secret = _pve(base, "POST", f"access/users/{host.user}/token/{host.token}", privsep=privsep)["data"]["value"]
        for acl in made["acls"]:
            whom = "tokens" if "!" in acl["ugid"] else "users"
            grant = {"path": acl["path"], "roles": acl["roleid"], "propagate": acl["propagate"], whom: acl["ugid"]}
            _pve(base, "PUT", "access/acl", **grant)
        _pve(base, "PUT", "pools", poolid=host.pool, vms=f"{SOURCE},{MEMBER}")
        _pve(base, "PUT", "fake/agent-ready-after", polls=0)
        yield Granted(base, directory, host, Token(token_id, Secret(secret)), pki)


@pytest.fixture(params=[access.NODE_SCOPE, "pool"])
def granted(request, tmp_path, pki):
    yield from _granted(tmp_path, pki, request.param)


@pytest.fixture
def node_scope(tmp_path, pki):
    yield from _granted(tmp_path, pki, access.NODE_SCOPE)


@pytest.fixture
def pool_scope(tmp_path, pki):
    yield from _granted(tmp_path, pki, "pool")


def test_the_role_is_the_fifteen_privileges_experiment_6_found_each_on_its_kind_of_path() -> None:
    assert {kind: set(privileges.needed(kind)) for kind in FIFTEEN} == FIFTEEN
    assert set(access.engine_privileges()) == set().union(*FIFTEEN.values())
    assert len(access.engine_privileges()) == 15


def test_a_create_s_calls_and_status_s_succeed_with_the_token_the_script_granted(granted) -> None:
    """Every call of a create, the clone into the pool to the deletion, and every read of status's, each answered: the
    fake refuses one the token lacks a row's privilege for, and fails the test at its end on a call no row names."""
    pool = granted.host.pool
    with granted.client() as client:
        client.version()
        client.permissions(f"/pool/{pool}")
        assert [storage.storage for storage in client.storages("pve")] == ["local-lvm"]
        assert [bridge.iface for bridge in client.bridges("pve")] == ["vmbr0"]
        client.node_status("pve")
        client.next_id()
        newid = NEW
        cloned = client.clone("pve", SOURCE, newid, "delta", pool, storage="local-lvm", description="made")
        client.follow(cloned)
        client.task_log("pve", cloned.upid)
        assert client.clones_running("pve", SOURCE) == ()
        for changes in (
            {"description": "the record", "tags": ["agent-warehouse"], "onboot": 1},
            {"ciuser": "dev", "sshkeys": KEYS, "ipconfig0": "ip=dhcp", "nameserver": "192.0.2.53"},
            {"cores": 2, "memory": 2048},
        ):
            client.write_config(granted.owned(client, newid), changes)
        client.follow(client.resize(granted.owned(client, newid), "scsi0", "+1G"))
        client.follow(client.start(granted.owned(client, newid)))
        assert client.current("pve", newid).status == "running"
        client.agent_interfaces("pve", MEMBER)
        for kind in ("vm", "storage", "node"):
            assert client.resources(kind)
        assert {member.vmid for member in client.pool(pool).members} == {SOURCE, MEMBER, newid}
        client.read(f"nodes/pve/qemu/{MEMBER}/rrddata", {"timeframe": "day", "cf": "AVERAGE"})
        client.read(f"nodes/pve/qemu/{MEMBER}/pending")
        client.read("nodes/pve/storage/local-lvm/content")
        client.follow(client.stop(granted.owned(client, newid)))
        client.follow(client.delete(granted.owned(client, newid)))


def test_under_pool_a_read_outside_the_pool_is_refused(pool_scope) -> None:
    with pool_scope.client() as client:
        with pytest.raises(Denied) as refused:
            client.config("pve", OUTSIDE)
        assert refused.value.status == 403
        assert OUTSIDE not in {vm.vmid for vm in client.resources("vm")}
    said = (403, f"Permission check failed (/vms/{OUTSIDE}, VM.Audit)")
    assert pool_scope.raw("GET", f"nodes/pve/qemu/{OUTSIDE}/config") == said


def test_under_node_a_read_outside_the_pool_succeeds_and_a_write_a_start_and_a_deletion_there_are_refused(
    node_scope,
) -> None:
    """The grant on /vms is the audit role, VM.Audit alone (E1's second role): it reads every guest and changes none."""
    with node_scope.client() as client:
        assert OUTSIDE in {vm.vmid for vm in client.resources("vm")}
        outside = node_scope.owned(client, STOPPED)
        for change in (
            lambda: client.write_config(outside, {"description": "not ours"}),
            lambda: client.start(outside),
            lambda: client.delete(outside),
        ):
            with pytest.raises(Denied) as refused:
                change()
            assert refused.value.status == 403
    assert node_scope.raw("GET", f"nodes/pve/qemu/{STOPPED}/status/current")[0] == 200


def test_a_clone_without_sdn_use_on_its_source_s_bridge_is_refused_at_the_call_and_a_start_is_not(pool_scope) -> None:
    """Experiment 6 (least/d-SDN.Use): the clone is the 403 on the bridge its source's network card is on, nothing
    made; a start of a VM on that bridge is taken."""
    pool = pool_scope.host.pool
    card = f"virtio=BC:24:11:00:23:28,bridge={UNGRANTED_BRIDGE}"
    _pve(pool_scope.base, "PUT", f"nodes/pve/qemu/{SOURCE}/config", net0=card)
    with pool_scope.client() as client:
        with pytest.raises(Denied) as refused:
            client.clone("pve", SOURCE, NEW, "delta", pool, storage="local-lvm")
        assert refused.value.status == 403
        clone = {"newid": NEW, "name": "delta", "pool": pool, "full": 1, "storage": "local-lvm"}
        said = (403, f"Permission check failed (/sdn/zones/localnetwork/{UNGRANTED_BRIDGE}, SDN.Use)")
        assert pool_scope.raw("POST", f"nodes/pve/qemu/{SOURCE}/clone", **clone) == said
        assert NEW not in {vm.vmid for vm in client.resources("vm")}
        _pve(pool_scope.base, "PUT", "pools", poolid=pool, vms=str(STOPPED))
        _pve(pool_scope.base, "PUT", f"nodes/pve/qemu/{STOPPED}/config", net0=card)
        client.follow(client.start(pool_scope.owned(client, STOPPED)))


def test_another_fleet_s_pool_and_one_that_is_not_there_are_each_refused_the_token_by_its_poolid(pool_scope) -> None:
    """Experiment 6a (Proxmox VE 9.2.27; card B39): the read by its poolid asks Pool.Audit on the pool, which the grants
    give the token on its own pool alone: another fleet's, its mark with it, is the 403 on its path, and so is a pool
    that is not there."""
    other = f"agent-warehouse fleet={OTHER} controller=none"
    _pve(pool_scope.base, "POST", "pools", poolid="aw-other", comment=other)
    _pve(pool_scope.base, "PUT", "pools", poolid="aw-other", vms=str(OUTSIDE))
    with pool_scope.client() as client:
        assert "fleet=" in client.pool(pool_scope.host.pool).comment
        with pytest.raises(Denied) as refused:
            client.pool("aw-other")
        assert refused.value.status == 403
    for pool in ("aw-other", "aw-none"):
        said = (403, f"Permission check failed (/pool/{pool}, Pool.Audit)")
        assert pool_scope.raw("GET", f"pools?poolid={pool}") == said


def test_a_storage_s_content_lists_the_pool_s_guests_disks_and_no_other_vm_s(granted) -> None:
    """Experiment 6 (reads/full, reads/ro): a disk is listed only where the token holds VM.Config.Disk on its VM,
    which the audit role on /vms does not give."""
    with granted.client() as client:
        listed = client.read("nodes/pve/storage/local-lvm/content").data
    assert sorted({volume["vmid"] for volume in listed}) == [SOURCE, MEMBER]


def test_a_write_of_no_key_from_a_token_holding_no_vm_config_privilege_is_the_403(node_scope) -> None:
    """Experiment 6 (least/ro, w:nothing): the write's first check, any VM.Config.* on the VM, before update_vm_api's
    500, which a token holding some gets."""
    with node_scope.client() as client:
        outside, member = (client.config("pve", vmid).digest for vmid in (OUTSIDE, MEMBER))
    refused = node_scope.raw("PUT", f"nodes/pve/qemu/{OUTSIDE}/config", digest=outside)
    assert refused == (403, f"Permission check failed (/vms/{OUTSIDE}, {'|'.join(privileges.CONFIG_ANY)})")
    assert node_scope.raw("PUT", f"nodes/pve/qemu/{MEMBER}/config", digest=member) == (500, "no options specified")
