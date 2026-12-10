"""The VPNs' plans in the core (lib/claude_vm/vpn/): every family conforms to the seam, every family's real plans pass
the registry, each rule of the registry bites on a plan built to break it, and a refusal leaves nothing else
(docs/architecture/custom-code.md §7.11). The registry runs its rules on every call;
this shows they hold and that they bite."""

from __future__ import annotations

import inspect
import typing
from dataclasses import replace

import pytest

from claude_vm.catalogue import pick, rows_from
from claude_vm.records import plain
from claude_vm.refs import NextStep, VmRef
from claude_vm.vpn import registry
from claude_vm.vpn.family import Family
from claude_vm.vpn.model import FamilyName, MarkChange, Member, MemberInputs, MemberPlan, Said, Vpn
from claude_vm.wire import to_wire

# The VPNs' rows, as 2.x's inventory defaults held them (claude_vpns) until K27 deleted the file: the filters' input.
ROWS = {"tailscale": {"name": "Tailscale", "family": "tailscale", "role": "tailscale", "sign_in": True}}
ALPHA, BETA = {"name": "alpha", "vmid": 4013}, {"name": "beta", "vmid": 4014}


def _vpns(raw):
    """The VPNs' rows, as ROWS holds them."""
    return rows_from(raw, "claude_vpns", lambda key, row: Vpn(key=key, **row))


def _inputs(raw):
    """A run's inputs of who is on the network, as given() makes them."""
    fields = plain(raw, "inputs")
    members = tuple(Member(**(member | {"vm": VmRef(**member["vm"])})) for member in fields.get("members", ()))
    return MemberInputs(**(fields | {"members": members}))


def _plan(key, rows, inputs):
    """The plan of who is on the network of VPN key, as configure's step reaches it: the family's, checked."""
    vpns, members = _vpns(rows), _inputs(inputs)
    vpn = pick(key, vpns, "a VPN this project joins VMs to")
    return to_wire(registry.checked(vpn, members, registry.FAMILIES[vpn.family].plan_members(vpn, members)))


def given(*members, **over):
    return {"phase": "configure", "tag": "agent-warehouse", "members": list(members)} | over


SEEN = {"vm": ALPHA, "login_seen": True}
RECORDED = {"vm": BETA, "login_seen": True, "marks": ["tailscale"]}


def conforms(module: object, protocol: type) -> list[str]:
    """The members a type checker would refuse: missing, or another shape of parameters or return."""
    members = (
        typing.get_protocol_members(protocol)
        if hasattr(typing, "get_protocol_members")
        else protocol.__protocol_attrs__
    )

    def shape(fn, drop):
        return [(p.name, p.kind) for p in list(inspect.signature(fn).parameters.values())[drop:]]

    return [
        m
        for m in sorted(members)
        if not callable(getattr(module, m, None)) or shape(getattr(protocol, m), 1) != shape(getattr(module, m), 0)
    ]


def test_every_family_conforms_and_every_row_parses():
    assert set(registry.FAMILIES) == set(typing.get_args(FamilyName))
    assert [name for name, module in registry.FAMILIES.items() if conforms(module, Family)] == []
    assert {row.family for row in _vpns(ROWS).values()} <= set(registry.FAMILIES)


# ------------------------------------------------------------------- Tailscale ---
def test_tailscale_marks_each_vm_that_has_had_a_login_and_has_no_record_yet():
    plan = _plan(
        "tailscale", ROWS, given(SEEN, RECORDED, {"vm": {"name": "nologin", "vmid": 4015}, "login_seen": False})
    )
    assert plan["kind"] == "member_plan" and not plan["refusals"]
    (mark,) = plan["marks"]
    assert mark["vm"] == ALPHA and mark["add"] == ["tailscale"] and mark["remove"] == []
    assert mark["matter"] == "tailscale_record"
    assert mark["unwritten"] == (
        "alpha: Proxmox could not record that it joined Tailscale ({reason}), so vault_tailscale_auth_key could be"
        " sent to it again if it is logged out. The next just deploy alpha --only configure records it."
    )
    assert not any(plan[name] for name in ("report", "next_steps"))


def test_tailscale_plans_nothing_at_a_release_or_for_a_vm_leaving():
    assert _plan("tailscale", ROWS, given(SEEN, phase="release"))["marks"] == []
    assert _plan("tailscale", ROWS, given(SEEN | {"leaving": True}))["marks"] == []


def test_a_vpn_that_is_no_row_is_refused_naming_the_rows():
    with pytest.raises(ValueError, match=r"^openvpn is not a VPN this project joins VMs to: tailscale"):
        _plan("openvpn", ROWS, given(SEEN))


# ------------------------------------------------------------ the core's rules ---
VPN = _vpns(ROWS)["tailscale"]
INPUTS = _inputs(given(SEEN, RECORDED))
A, B = VmRef(**ALPHA), VmRef(**BETA)
OK = MarkChange(vm=A, add=("tailscale",), unwritten="alpha: ({reason})", matter="tailscale_record")
SLIPS = {
    "another VPN's plan": MemberPlan(vpn="openvpn"),
    "a VM it was not given": MemberPlan(vpn="tailscale", marks=(replace(OK, vm=VmRef(name="gamma", vmid=4016)),)),
    "a VM by its name under another VM ID": MemberPlan(
        vpn="tailscale", marks=(replace(OK, vm=VmRef(name="alpha", vmid=4099)),)
    ),
    "a VM's marks twice": MemberPlan(vpn="tailscale", marks=(OK, OK)),
    "the record taken off": MemberPlan(vpn="tailscale", marks=(replace(OK, vm=B, add=(), remove=("tailscale",)),)),
    "a matter not its own": MemberPlan(vpn="tailscale", marks=(replace(OK, matter="editor"),)),
    "a line of a VM it was not given": MemberPlan(vpn="tailscale", report=(Said(vm="gamma", text="hello"),)),
    "NEXT STEPS of a VM it was not given": MemberPlan(
        vpn="tailscale",
        next_steps=(NextStep(vm=VmRef(name="gamma", vmid=4016), matter="tailscale_record", action=None),),
    ),
    "NEXT STEPS under a matter not its own": MemberPlan(
        vpn="tailscale", next_steps=(NextStep(vm=A, matter="editor", action=None),)
    ),
}


@pytest.mark.parametrize("slip", sorted(SLIPS))
def test_the_core_refuses_a_family_s_slip(slip):
    with pytest.raises(ValueError):
        registry.checked(VPN, INPUTS, SLIPS[slip])


def test_a_refusal_leaves_nothing_but_itself():
    plan = registry.checked(VPN, INPUTS, MemberPlan(vpn="tailscale", refusals=("no",), marks=(OK,)))
    assert plan == MemberPlan(vpn="tailscale", refusals=("no",))


@pytest.mark.parametrize(
    "bad",
    [
        {"tag": "Agent-Warehouse"},  # as Proxmox stores it: lowercased
        {"members": [SEEN, SEEN]},  # a VM twice
        {"members": [SEEN | {"marks": ["tailscale;keepme"]}]},  # not a mark
        {"phase": "prune"},
        {"members": [{"vm": "alpha"}]},  # a bare name is no VmRef
    ],
)
def test_inputs_are_held_to_their_types(bad):
    with pytest.raises((ValueError, TypeError)):
        _inputs(given(SEEN) | bad)


def test_an_unwritten_mark_has_a_place_for_proxmox_s_reason():
    with pytest.raises(ValueError, match="no place for Proxmox's reason"):
        MarkChange(vm=A, add=("tailscale",), unwritten="alpha: could not", matter="tailscale_record")
