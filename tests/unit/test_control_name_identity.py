"""Name identity (finding 17; docs/architecture/engine/4-engine.md §16.4, 11-control.md §16.11): two VMs' names equal
under the one fold, lib/claude_vm/schema/patterns.py's named_vm (lower case, _ as -), are one VM wherever a name is
compared or keyed, or the request is refused; two names it keeps apart are two VMs everywhere; a name off the name's
pattern - a Unicode compatibility form (a fullwidth letter, the Kelvin sign, the long s, a dotless i), a name starting
with no letter or digit, a space - is refused wherever a person may type one. And the command line and the controller's
page, the two places a person asks, never take one spelling for two VMs.

Hypothesis properties over the real code, each a row per place: the engine's names (fleet.requested against the fake
Proxmox, at a computer and at a controller's job alike, and destroy's held_refusal on the targets it read); the machine
locks (runs/locks.py's lock file, a controller's deploy, destroy and sign-in place); the approvals' list (Fleet.holds
and stopped, the destroy's placing) and an approval's own arguments; destroy's typed names at the command line, at the
controller's page and in its job; the New VM form's /new/check; and the runs listing's machine filter (card B9).
Card S3's new form changes typed_in_the_form alone. Which names are one VM is judged by _one_vm, the wiki's rule
written here apart from named_vm, never by named_vm.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import re
import tempfile
import urllib.parse
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path

import pytest
from fleet_fixture import Template
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st
from test_aw_fleet import _host, _record, _vm, fake, pki  # noqa: F401
from test_control_approvals import LAPTOP, _code, _service
from test_control_runs import _screens

from claude_vm.cli import habits
from claude_vm.cli.parse import Refused as Unparsed
from claude_vm.control.job import verbs
from claude_vm.control.names import Role
from claude_vm.control.service import api, approvals, listing, store
from claude_vm.engine import destroy, fleet
from claude_vm.runs import locks
from claude_vm.schema import check, patterns
from claude_vm.schema.patterns import named_vm
from claude_vm.schema.words import VERBS

# Made again on each worker that needs it, joining no group: the folder of the fleet whole_fleet copies.
EACH_WORKER = {"worker_fleet"}


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory: pytest.TempPathFactory) -> Template:
    """The fleet whole_fleet copies for test_aw_fleet's fake here, on this worker (fleet_fixture.Template)."""
    return Template(tmp_path_factory.mktemp("worker-fleet"))


# The fleet test_aw_fleet's fake holds, and a member Proxmox names in capitals, made here.
MEMBERS = ("alpha", "beta", "gamma", "Ka-bi")
CAPITALS = 9013
# The names a VM may be made with here: letters the compatibility forms below shadow and digits, between - and dots,
# up to the 63 characters of a name Proxmox gives a VM.
BASE = st.from_regex(r"[abiks][abiks0-9]{0,9}([-.][abiks0-9]{1,20}){0,3}", fullmatch=True).filter(
    lambda name: len(name) <= 63
)
# The form of a name Proxmox gives a VM (its API's pve-vm-name), the wiki's rule for a name to create.
PROXMOX_S = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,61}[A-Za-z0-9])?")
# A letter's forms off the name's pattern: a fullwidth one, and those Python's lower() or NFKC takes to an ASCII
# letter (the Kelvin sign, the long s, the dotless i and the dotted capital I, a mathematical letter).
COMPATIBLE = {
    "a": ("\uff41", "\U0001d41a", "\u00aa"),
    "b": ("\uff42", "\u1d47"),
    "i": ("\u0131", "\u0130", "\uff49", "\u2071"),
    "k": ("\u212a", "\uff4b"),
    "s": ("\u017f", "\uff53"),
    "-": ("\u2010", "\uff0d", "\u2011"),
    ".": ("\uff0e", "\u2024"),
}
# The characters that show as nothing: a zero-width space, non-joiner and joiner, and a byte order mark.
UNSEEN = ("\u200b", "\u200c", "\u200d", "\ufeff")


def _one_vm(name: str) -> str:
    """The VM a name names by the wiki's rule (4-engine.md §16.4), written here apart from the product's code: host
    names, SSH aliases and tailnet names ignore case, so A and a are one; and _ is -, as the command line takes it,
    since Proxmox gives no VM a name with _."""
    return "".join("-" if char == "_" else chr(ord(char) + 32) if "A" <= char <= "Z" else char for char in name)


def _spelled(name: str) -> st.SearchStrategy[str]:
    """Every spelling of name's VM: each letter in either case, each - as _ too."""
    each = [st.sampled_from(sorted({char.lower(), char.upper()} | ({"_"} if char == "-" else set()))) for char in name]
    return st.tuples(*each).map("".join)


def _off(name: str) -> st.SearchStrategy[str]:
    """name with one character in a form the name's pattern refuses, one that shows as nothing put in it, a
    separator or a space before it, or a space in it."""
    shadowed = st.sampled_from([index for index, char in enumerate(name) if char in COMPATIBLE]).flatmap(
        lambda index: st.sampled_from(COMPATIBLE[name[index]]).map(lambda form: name[:index] + form + name[index + 1 :])
    )
    unseen = st.tuples(st.integers(0, len(name)), st.sampled_from(UNSEEN)).map(
        lambda at: name[: at[0]] + at[1] + name[at[0] :]
    )
    before = st.sampled_from(["-", "_", ".", ",", " "]).map(lambda first: first + name)
    return st.one_of(shadowed, unseen, before, st.just(f"{name} a"))


SPELLINGS = BASE.flatmap(lambda base: st.tuples(_spelled(base), _spelled(base)))
APART = st.tuples(BASE, BASE).filter(lambda pair: pair[0] != pair[1])
APART_SPELLED = APART.flatmap(lambda pair: st.tuples(_spelled(pair[0]), _spelled(pair[1])))
OFF = BASE.flatmap(_off)
# A name the pattern takes and Proxmox gives no VM: a separator after it; and two names joined by a comma.
EDGED = st.tuples(BASE.flatmap(_spelled), st.sampled_from(["-", "_", "."])).map("".join)
JOINED = st.tuples(BASE.flatmap(_spelled), BASE.flatmap(_spelled)).map(",".join)
# A name a person may type: a spelling of a member's, of another VM's, one at the pattern's edge, or one off it.
TYPED = st.one_of(st.sampled_from(MEMBERS).flatmap(_spelled), BASE.flatmap(_spelled), EDGED, JOINED, OFF)


@settings(max_examples=40)
@given(same=SPELLINGS, apart=APART_SPELLED)
def test_the_product_s_fold_is_the_wiki_s(same: tuple[str, str], apart: tuple[str, str]) -> None:
    """patterns.named_vm, the one fold every place below takes, folds two spellings of one VM's name together and two
    VMs' names apart, as the wiki's rule (_one_vm) does."""
    assert named_vm(same[0]) == named_vm(same[1]) and _one_vm(same[0]) == _one_vm(same[1]), same
    assert named_vm(apart[0]) != named_vm(apart[1]) and _one_vm(apart[0]) != _one_vm(apart[1]), apart


def _pattern(name: str) -> bool:
    return check.check("deploy", {"names": [name]}) is None


def _at_a_computer(names: Sequence[str]) -> list[str] | None:
    """The names a deploy given these words runs on, as the command line takes them (the one check, then the habits:
    split at commas, _ as -); None where it refuses them."""
    if check.check("deploy", {"names": list(names)}) is not None:
        return None
    try:
        values, _ = habits.names(VERBS["deploy"], {"names": list(names)})
    except Unparsed:
        return None
    taken = values.get("names")
    return [str(name) for name in taken] if isinstance(taken, list) else []


# --------------------------------------------------------------------------------------------- the engine ----


@pytest.fixture
def opened(fake) -> Iterator[fleet.Host]:  # noqa: F811 - the fake test_aw_fleet makes
    """The fake's fleet with Ka-bi beside alpha, beta and gamma, opened as a run opens its host."""
    _vm(fake, CAPITALS, "Ka-bi")
    _record(fake, CAPITALS, name="Ka-bi")
    with _host() as host:
        yield host


def _asked(host: fleet.Host, names: Sequence[str], create: bool) -> fleet.Requested | None:
    """fleet.requested's answer for names, a changing run's (create, a deploy's that may create); None where refused."""
    try:
        return fleet.requested(host, names, create=create, addresses=False)
    except fleet.Refused:
        return None


NAMES = st.lists(TYPED, min_size=1, max_size=3)


@settings(max_examples=40, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(names=NAMES, create=st.booleans())
@example(names=["Alpha"], create=True)  # finding 17: L43-m1 made from the page beside the fleet's l43-m1
@example(names=["ab", "AB"], create=True)  # the audit's S4: aw deploy a,A, neither VM made yet
@example(names=["a-b", "a_b"], create=True)
def test_two_spellings_of_one_vm_are_one_vm_at_the_engine_or_refused(
    opened: fleet.Host, names: list[str], create: bool
) -> None:
    """A run's names, at a computer (the command line's habits first) and at a controller's job (as the page gives
    them): a name a member carries exactly is that member; nothing is made whose name is a member's or another new
    one's under the fold; names the fold keeps apart, each a member's exactly or no member's in any spelling, of the
    form Proxmox gives a VM, are never refused as one; a name off the pattern is refused; and the two roads, where both
    take the names, reach the same VMs."""
    reached: list[set[str]] = []
    for road in (_at_a_computer(names), names):
        if road is None:
            continue
        found = _asked(opened, road, create)
        if any(not _pattern(name) for name in road):
            assert found is None, road
            continue
        if found is None:
            folds = [_one_vm(name) for name in dict.fromkeys(road)]
            apart = len(folds) == len(set(folds))
            each = all(name in MEMBERS or _one_vm(name) not in map(_one_vm, MEMBERS) for name in road)
            proxmox_s = all(PROXMOX_S.fullmatch(name) for name in road) and (create or set(road) <= set(MEMBERS))
            assert not (apart and each and proxmox_s), road
            continue
        made, kept = list(found.new), [target.name for target in found.targets]
        assert set(kept) | set(made) == set(road) and set(kept) <= set(MEMBERS), (road, kept, made)
        assert not {_one_vm(name) for name in made} & {_one_vm(name) for name in MEMBERS}, (road, made)
        assert len({_one_vm(name) for name in made}) == len(made), (road, made)
        reached.append({_one_vm(name) for name in (*kept, *made)})
    assert len(reached) < 2 or reached[0] == reached[1], (names, reached)


def test_a_spelling_of_a_member_s_name_is_refused_with_the_name_to_type(opened: fleet.Host) -> None:
    """fleet.CASED's sentence, whose name it alpha a person types back."""
    with pytest.raises(fleet.Refused) as refused:
        fleet.requested(opened, ["ALPHA"], create=True, addresses=False)
    assert refused.value.sentence == (
        f"ALPHA is no VM of the pool {opened.pool} on {opened.name}, but the VM alpha differs from it only in case, and"
        " host names, SSH aliases and tailnet names ignore case, so nothing was made: name it alpha to change that VM,"
        " or choose a name no VM carries in any case"
    )


HELD = st.lists(st.tuples(st.sampled_from(MEMBERS).flatmap(_spelled), st.booleans()), min_size=1, max_size=4)


@settings(max_examples=15, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(held=HELD)
@example(held=[("ALPHA", True)])
def test_a_destroy_s_approval_holds_the_vm_it_names_in_any_spelling_and_no_other(
    opened: fleet.Host, held: list[tuple[str, bool]]
) -> None:
    """destroy.held_refusal over the targets a run read: a VM is deleted only where its approval holds it, under a
    spelling of its name, with its identity and VMID; one held under another VM's name, or not held, is refused."""
    targets = list(fleet.requested(opened, list(MEMBERS), change=False, addresses=False).targets)
    by_fold = {_one_vm(target.name): target for target in targets}
    given = {
        name: (by_fold[_one_vm(name)].identity, by_fold[_one_vm(name)].vmid if right else 1) for name, right in held
    }
    for target in targets:
        mine = [value for name, value in given.items() if _one_vm(name) == _one_vm(target.name)]
        refused = destroy.held_refusal([target], given)
        assert (refused is None) == (mine[-1:] == [(target.identity, target.vmid)]), (target.name, given, refused)


# ------------------------------------------------------------------------------------------ the machine locks ----


def _locked(name: str) -> tuple[object, ...]:
    """What a run naming name locks: at a controller, a deploy's, a destroy's and a sign-in place's; at a computer, its
    lock file."""
    named = {verbs.HOSTED: "lab", "names": [name]}
    return (
        sorted(verbs.plan().locks(named)),
        sorted(verbs.destroying().locks(named)),
        sorted(verbs.placed({verbs.HOST: "lab", "name": name})),
        locks.machine_lock("lab", name),
    )


# Several names, spellings of a few VMs' names each.
NAMED = st.lists(BASE, min_size=1, max_size=3).flatmap(
    lambda bases: st.lists(st.sampled_from(bases).flatmap(_spelled), min_size=2, max_size=5)
)


def _vm_locks(locked: Mapping[str, object]) -> set[str]:
    return {key for key in locked if key.startswith("vm:")}


@given(names=NAMED)
@example(names=["a-b", "A_B"])
@example(names=["ab", "ba"])
@example(names=["k1", "s", "K1"])
def test_every_spelling_of_one_vm_takes_its_one_lock_and_two_vms_two(names: list[str]) -> None:
    """Two runs naming one VM in two spellings never run at once, at a controller or at a computer, and one run naming
    it twice holds one lock for it; two VMs' runs are never held one behind the other's lock for their names."""
    for first, second in itertools.combinations(names, 2):
        assert (_locked(first) == _locked(second)) == (_one_vm(first) == _one_vm(second)), (first, second)
    named = {verbs.HOSTED: "lab", "names": names}
    vms = len({_one_vm(name) for name in names})
    assert len(_vm_locks(verbs.plan().locks(named))) == vms == len(_vm_locks(verbs.destroying().locks(named))), names


@given(name=OFF)
def test_a_name_off_the_pattern_takes_no_lock_file(name: str) -> None:
    with pytest.raises(ValueError):
        locks.machine_lock("lab", name)


# --------------------------------------------------------------------------------------- the approvals' list ----

# Each machine's state by its name, as the newest read found them: two spellings of one VM's name among them too, as a
# pool may hold where a person named a VM in Proxmox.
STATES = st.dictionaries(
    st.sampled_from(MEMBERS).flatmap(_spelled), st.sampled_from(["running", "stopped", "paused"]), max_size=4
)


@given(fleet_states=STATES, asked=st.lists(st.sampled_from(MEMBERS).flatmap(_spelled) | BASE, max_size=3))
@example(fleet_states={"alpha": "running"}, asked=["ALPHA"])
@example(fleet_states={"Ka-bi": "stopped"}, asked=["ka_bi"])
@example(fleet_states={"Alpha": "stopped", "alpha": "running"}, asked=["ALPHA"])
def test_the_approvals_list_reads_each_spelling_as_the_vm_it_names(
    fleet_states: dict[str, str], asked: list[str]
) -> None:
    """Whether a request waits for a person's approval reads each name as the VM it names: --repos for a VM the fleet
    holds, a start of one not running (or of none named), a destroy's name another host's VM or machines.yml carries."""
    read = approvals.Fleet(True, frozenset(fleet_states), fleet_states)
    for name in asked:
        same = [state for member, state in fleet_states.items() if _one_vm(member) == _one_vm(name)]
        assert read.holds(name) == bool(same), (name, fleet_states)
        assert read.stopped([name]) == (not same or any(state != approvals.RUNNING for state in same)), (name, same)
    assert read.stopped(asked) == any(read.stopped([name]) for name in asked) or not asked
    listed = frozenset(fleet_states)
    code, facts = approvals.placing(asked, approvals.Placed("lab", frozenset(), listed))
    named = [name for name in asked if any(_one_vm(name) == _one_vm(member) for member in listed)]
    assert (code == approvals.LISTED_NAMED) == bool(named) and (not named or facts["names"] == ", ".join(named))
    code, facts = approvals.placing(asked, approvals.Placed("lab", listed, frozenset()))
    assert (code == approvals.ELSEWHERE) == bool(named) and (not named or facts["names"] == ", ".join(named))


def test_an_approval_waits_for_the_spelling_it_was_asked_with_alone() -> None:
    """An approval is spent on the arguments it was asked with, byte for byte: a request sent again under its ID with
    another spelling of the VM's name is refused, never let in on the approval the first spelling waits for."""

    @settings(max_examples=10)
    @given(spellings=st.lists(_spelled("alpha"), min_size=2, max_size=6))
    def asked(spellings: list[str]) -> None:
        async def run(folder: Path) -> None:
            async with _service(folder) as service:
                answers = [
                    await service.ask("vm.destroy", LAPTOP, request_id="r1", names=[name], confirm=name)
                    for name in spellings
                ]
            waited = answers[0]["error"]["data"]["approval"]  # type: ignore[index]
            for name, answer in zip(spellings, answers, strict=True):
                same = name == spellings[0]
                assert (_code(answer) == approvals.REQUIRED) == same, (spellings, name, answer)
                assert not same or answer["error"]["data"]["approval"] == waited  # type: ignore[index]

        with tempfile.TemporaryDirectory() as folder:
            asyncio.run(run(Path(folder)))

    asked()


# ------------------------------------------------------------------------------------- destroy's typed names ----


def _confirmed_at_a_computer(given: Sequence[str], typed: str) -> bool:
    """Whether aw destroy <given> --confirm <typed> goes on: the one check (destroy.2 among its rules), the habits,
    then the run's own check of --confirm against the names it took."""
    values: dict[str, object] = {"names": list(given), "confirm": typed}
    if check.check("destroy", values) is not None:
        return False
    try:
        taken, _ = habits.names(VERBS["destroy"], values)
    except Unparsed:
        return False
    return destroy.confirm_refusal(taken) is None


def _confirmed_at_the_page(given: Sequence[str], typed: str, machines: Sequence[str]) -> bool:
    """Whether the controller's approval list lets a destroy of given, typed as typed, reach the machines named."""
    return not approvals.unfound(list(given), machines) and approvals.differs(typed, machines) is None


def _confirmed_in_the_job(given: Sequence[str], typed: str, machines: Sequence[str]) -> bool:
    """Whether the destroy's job, holding the machines its approval named, goes on with given and typed."""
    held = [approvals.Machine(name, f"identity-{name}", 4100 + index) for index, name in enumerate(machines)]
    return verbs._unapproved({"names": list(given), "confirm": typed}, held) is None


DESTROYED = st.lists(BASE, min_size=1, max_size=3, unique_by=_one_vm).flatmap(
    lambda bases: st.tuples(
        st.tuples(*[_spelled(base) for base in bases]),
        st.tuples(*[_spelled(base) for base in bases]).flatmap(st.permutations),
        st.integers(-1, len(bases) - 1) if len(bases) > 1 else st.just(-1),
    )
)


@given(case=DESTROYED)
@example(case=(("a-b",), ("a_b",), -1))
@example(case=(("ab",), ("AB",), -1))
@example(case=(("a_b",), ("a_b",), -1))
def test_destroy_s_typed_names_confirm_the_vms_given_alone_alike_at_a_computer_and_at_the_page(
    case: tuple[tuple[str, ...], list[str], int],
) -> None:
    """A destroy goes on only where the names typed are the VMs given under the fold, and the command line, the page's
    approval and the job agree on every typing; the names typed as given always confirm. A name typed left out (or
    another VM's in its place) is refused everywhere."""
    given, typed, dropped = case
    if dropped >= 0:
        typed = [name for index, name in enumerate(typed) if index != dropped]
    machines = [name.replace("_", "-") for name in given]
    words = ",".join(typed)
    computer = _confirmed_at_a_computer(given, words)
    page = _confirmed_at_the_page(given, words, machines)
    job = _confirmed_in_the_job(given, words, machines)
    assert computer == page == job, (given, words, computer, page, job)
    if computer:
        assert {_one_vm(name) for name in typed} == {_one_vm(name) for name in given}, (given, words)
    if dropped < 0 and list(typed) == list(given):
        assert computer, (given, words)


# ------------------------------------------------------------------------------------------- the New VM form ----


def typed_in_the_form(name: str) -> str:
    """The body the New VM form posts for a VM named name on the host pve, as a person fills it in: the one row
    card S3's new form changes."""
    return urllib.parse.urlencode({"name": name, "host": "pve"})


HOLDER = "1111222233334444"
# test: card S3 makes the form and the job agree on a name with _, which the form takes and the job refuses
# (fleet.NOT_PROXMOX_S, where aw deploy takes it with - for _): left out until then.
FORM_NAMES = st.lists(
    (TYPED | st.sampled_from(MEMBERS).flatmap(_spelled).map(lambda name: f" {name} ")).filter(lambda n: "_" not in n),
    max_size=6,
)


@settings(max_examples=12)
@given(held=st.sampled_from(MEMBERS).flatmap(_spelled), typed=FORM_NAMES)
@example(held="delta", typed=["DELTA", "Delta", "dElta", "delta-"])
def test_the_new_vm_form_takes_a_name_as_the_command_line_does_and_holds_its_vm_s_one_lock(
    held: str, typed: list[str]
) -> None:
    """/new/check, the form held by the deploy's own validate_only: a name the command line refuses the form refuses,
    and one it takes the form takes; and while a job holds a VM, the form says so for every spelling of it and for no
    other VM's name."""
    resource = f"vm:pve/{_one_vm(held)}"

    async def run(folder: Path) -> None:
        async with _screens(folder) as screens:
            await screens.store.write(
                lambda connection: (
                    connection.execute(
                        "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at)"
                        f" VALUES ('{HOLDER}', 'deploy', 'running', 'x', '{{}}', 0)"
                    ),
                    connection.execute(
                        "INSERT INTO job_locks (job, resource, mode) VALUES (?, ?, 'exclusive')", (HOLDER, resource)
                    ),
                )
            )
            for name in typed:
                answer = (await screens.post("/new/check", typed_in_the_form(name))).json()
                computer = _at_a_computer([name.strip()])
                taken = computer is not None and len(computer) == 1
                assert ("name" not in answer["refused"]) == taken, (name, answer)
                if "name" in answer["refused"]:
                    continue
                said = " ".join(answer["said"])
                assert (resource in said) == (_one_vm(name.strip()) == _one_vm(held)), (name, held, answer)

    with tempfile.TemporaryDirectory() as folder:
        asyncio.run(run(Path(folder)))


# --------------------------------------------------------------------------------------- the runs listing ----

# Each job's stored names, spellings of a few VMs' names, and a name asked: a spelling of one of them, or one off the
# pattern.
RUNS = st.lists(BASE, min_size=1, max_size=3, unique_by=_one_vm).flatmap(
    lambda bases: st.tuples(
        st.lists(st.lists(st.sampled_from(bases).flatmap(_spelled), min_size=1, max_size=3), min_size=1, max_size=4),
        st.sampled_from(bases).flatmap(_spelled) | st.sampled_from(bases).flatmap(_off),
    )
)


@settings(max_examples=20)
@given(case=RUNS)
@example(case=([["alpha"], ["beta"]], "ALPHA"))
@example(case=([["a-b"], ["ab"]], "A_B"))
@example(case=([["k1"]], "\u212a1"))
def test_the_runs_listing_keeps_a_vm_s_runs_for_every_spelling_of_its_name_and_no_other_s(
    case: tuple[list[list[str]], str],
) -> None:
    """logs given a machine (listing.MACHINE) keeps the runs whose stored names name that VM in any spelling, and no
    other VM's; a name off the pattern is refused."""
    stored, asked = case
    jobs = [(f"{index:016x}", names) for index, names in enumerate(stored)]
    caller = api.Caller(frozenset({listing.LOGS}), role=Role.BRIDGE)

    rows = [(job, job, json.dumps({"names": names, verbs.HOSTED: "lab"}), n) for n, (job, names) in enumerate(jobs)]

    async def run(folder: Path) -> dict[str, object]:
        async with await store.Store.open(folder / "store.sqlite") as opened:
            await opened.write(
                lambda connection: connection.executemany(
                    "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at)"
                    " VALUES (?, 'deploy', 'succeeded', ?, ?, ?)",
                    rows,
                )
            )
            served = api.Api("3.1.0", (listing.operation(opened, folder / "jobs"),))
            return await served.dispatch(api.Request(listing.LOGS, {listing.MACHINE: asked}), caller)

    with tempfile.TemporaryDirectory() as folder:
        answer = asyncio.run(run(Path(folder)))
    if not patterns.full("vm_name", asked):
        assert answer["error"]["data"]["code"] == "logs.machine:value", (asked, answer)  # type: ignore[index]
        return
    kept = [each["id"] for each in answer["result"]["jobs"]]  # type: ignore[index]
    mine = [job for job, names in reversed(jobs) if any(_one_vm(name) == _one_vm(asked) for name in names)]
    assert kept == mine, (stored, asked, kept)
