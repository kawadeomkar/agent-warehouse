"""A VM's record: the block of its notes pve/record.py parses and renders, and engine/record.py's typed record, read
and written under Proxmox's digest (docs/architecture/engine/4-engine.md §16.4 and §16.5).

The block alone is this engine's: every field round-trips, a person's lines beside it are kept byte for byte, today's
record lines among them, and notes with no block of the engine's hold no record. A block it cannot read - an unknown
format number, a line of no field, a key twice, two blocks, a start with no end - is refused and never rewritten. A
value with a line break, or anything else that is not plain text on one line, is refused; so are notes past Proxmox's
8192 characters, counted in characters, before anything is sent. A VM's own list of repositories keeps today's rule,
carried case by case from 2.x's test_vm_repos.py, gone with card K25.

Against the fake Proxmox (tests/molecule/fake_pve_api.py), with the engine's token held to its table of privileges: a
record written reads back field for field; of two writers the second is refused for its stale digest, reads again and
lands with the first's change kept, and so does a write a person's edit came between; a second write of the same record
sends nothing; a block the engine cannot read, a record naming another VM's UUID and notes past the bound send nothing;
and the label a VM is given is the setting vm_label's value, agent-warehouse by default, beside a person's tags.

A record that names a UUID that is not the VM's own is a copy, which a clone made without a description of its own
carries from its source (experiment 6): pve/record.py's copied says so, for status's reader too, and engine/record.py's
read refuses it (Copy, an Unreadable of its own kind), so no reader takes it for the VM's own and no write is sent over
it; a VM's first form, which names no UUID, is no copy by this (review 19, G1.md 2).

The rules with a test of their own: no module of the new engine but engine/record.py names a VM's description to send
it, the client, its table and its reader of answers aside; importing claude_vm.pve.record loads nothing but the
standard library, claude_vm.text, the command line's patterns and the switch-off list; and its plain parse takes a line
exactly where the typed record takes its value (card G28), its copy of the VPN's mark held to vpn/model.py's.
"""

from __future__ import annotations

import ast
import dataclasses
from collections.abc import Callable
from pathlib import Path

import pytest
from aw_kit import owned_as_recorded
from harness import ENGINE_POOL, _pve, _pve_requests, engine_token, fake_fleet
from hypothesis import assume, example, given
from hypothesis import strategies as st
from pki import proxmox_pki
from test_aw_transport import _new_engine, _rel

from claude_vm import proxmox
from claude_vm.engine import record
from claude_vm.engine.record import Copy, Record, TooLong, Unreadable
from claude_vm.fleet import registry
from claude_vm.pve import answers, pin
from claude_vm.pve import record as block
from claude_vm.pve.client import EDITS, DigestMismatch, Proxmox, Token
from claude_vm.pve.ownership import Owned
from claude_vm.schema import switches
from claude_vm.schema.patterns import AUTOMATION, PATTERNS
from claude_vm.secret import Secret
from claude_vm.vpn.model import MARK as VPN_MARK

# The module's certificate authority, which signs the fake's certificate: cheap enough to make again on each worker
# (tests/unit/conftest.py).
EACH_WORKER = {"pki"}
UUID = "5b0c1d2e-3f40-4a5b-8c6d-7e8f90a1b2c3"
DIGEST = "3f9a0c1e7b2d4a58" * 4
# Every field set, format 2's too.
WHOLE = Record(
    kind="vm",
    uuid=UUID,
    name="alpha",
    stage="finished",
    provisioned=True,
    keyed=True,
    automation="aw",
    repositories=("my-app", "my_lib.2"),
    push=True,
    cores=8,
    memory="16G",
    disk="128G",
    build=1,
    image=DIGEST,
    image_url="https://cloud-images.ubuntu.com/minimal/releases/noble/release/ubuntu-24.04-minimal-cloudimg-amd64.img",
    packages=("qemu-guest-agent", "libc6"),
    key="e" * 64,
    built="2026-11-28T12:00:00Z",
    joined=("tailscale",),
    converged="0" * 64,
    present="f" * 64,
    made_by_agent=True,
    switched_off=("claude_memory_sync", "deploy_sign_in"),
    job="3f9a0c1e7b2d4a58 from laptop (computer 0a1b2c3d4e5f6071), pid 4242, since 2026-11-23T10:00:00Z",
)
# Today's record line, as the fake's template carries it and every clone of it inherits: a person's text here.
TODAY = proxmox.TEMPLATE_RECORD + " build=1; sha256=" + "0" * 64


def _block(*lines: str, number: str = "1") -> str:
    return "\n".join([f"agent-warehouse record (format {number})", *lines, block.END])


def _fields(made: Record) -> dict:
    return {key: value for key, value in made.fields().items() if value is not None}


# ------------------------------------------------------------------------------------------ the block ----


def test_the_typed_record_has_every_field_of_the_block_in_its_order() -> None:
    assert [field.name for field in dataclasses.fields(Record)] == list(block.FIELDS)
    assert list(WHOLE.fields()) == list(block.FIELDS)


def test_an_own_list_of_no_repositories_is_a_list_and_a_line_left_out_is_none() -> None:
    own = dataclasses.replace(WHOLE, repositories=())
    notes = block.render("", own.fields())
    assert "\nrepositories:\n" in notes and block.parse(notes)["repositories"] == ()
    assert Record.of(block.parse(notes)).repositories == ()
    follows = block.render("", dataclasses.replace(WHOLE, repositories=None).fields())
    assert "repositories" not in block.parse(follows) and Record.of(block.parse(follows)).repositories is None


def test_the_block_s_own_line_ending_is_kept_where_it_was_written() -> None:
    notes = "mine\r\n" + _block("kind: template", f"uuid: {UUID}").replace("\n", "\r\n") + "\r\nafter"
    assert block.render(notes, WHOLE.fields()).endswith(f"{block.END}\r\nafter")


def test_a_block_is_added_last_after_a_blank_line() -> None:
    alone = block.render("", WHOLE.fields())
    assert block.render("mine", WHOLE.fields()) == f"mine\n\n{alone}"
    assert block.render("mine\n\n\n  \n", WHOLE.fields()) == f"mine\n\n{alone}"
    assert block.render(" \n\t\n", WHOLE.fields()) == block.render(None, WHOLE.fields()) == alone


def test_notes_are_rendered_as_proxmox_gives_them_back_so_a_second_render_is_the_same() -> None:
    notes = block.render(f"mine\n\n{_block('kind: template', f'uuid: {UUID}')}\n\n\n", WHOLE.fields())
    assert notes == notes.rstrip() and not notes.endswith("\n")
    assert block.render(notes, WHOLE.fields()) == notes


# A value of each field that a block's line holds, as render takes it.
PLAIN = st.characters(exclude_categories=(*block.NOT_PLAIN, "Zs"))
VALUES: dict[str, st.SearchStrategy] = {
    "kind": st.sampled_from(block.KINDS),
    "uuid": st.from_regex(block.UUID, fullmatch=True),
    "name": st.from_regex(PATTERNS["vm_name"].text, fullmatch=True).filter(lambda name: "," not in name),
    "stage": st.sampled_from(block.STAGES),
    **{flag: st.just(block.YES) for flag in block.FLAGS},
    "automation": st.from_regex(AUTOMATION, fullmatch=True),
    "repositories": st.lists(st.from_regex(block.REPOSITORY, fullmatch=True), max_size=3).map(tuple),
    "cores": st.integers(1, 999).map(str),
    "memory": st.from_regex(PATTERNS["memory"].text, fullmatch=True),
    "disk": st.from_regex(PATTERNS["disk"].text, fullmatch=True),
    "build": st.integers(1, 999_999_999).map(str),
    **{digest: st.from_regex(block.DIGEST, fullmatch=True) for digest in ("image", "key", "converged", "present")},
    "image_url": st.tuples(st.sampled_from(["http://", "https://"]), st.text(PLAIN, min_size=1, max_size=40)).map(
        "".join
    ),
    "packages": st.lists(st.from_regex(block.PACKAGE, fullmatch=True), unique=True, max_size=3).map(tuple),
    "built": st.from_regex(block.STAMP, fullmatch=True),
    "joined": st.sampled_from([(), ("tailscale",)]),
    "switched_off": st.lists(st.sampled_from(list(switches.OFF)), unique=True, max_size=3).map(tuple),
    "job": st.from_regex(block.JOB, fullmatch=True),
}
# The fields of a block: its kind, and any of the others.
FIELDS = st.fixed_dictionaries(
    {"kind": VALUES["kind"]}, optional={field: VALUES[field] for field in block.FIELDS if field != "kind"}
)


def _no_block(text: str) -> bool:
    """Whether text, a person's, has no line that starts or ends a block of the engine's."""
    lines = [line.strip() for line in text.splitlines()]
    return not any(line == block.END or line.startswith("agent-warehouse record (format") for line in lines)


# A person's text, with no block of the engine's in it.
PERSONS = st.text(max_size=60).filter(_no_block)
# What a person's text before a block ends with, and after it starts with: a line ending.
ENDINGS = st.sampled_from(["\n", "\r\n"])


def _spaced(notes: str, pads: list[str]) -> str:
    """notes, a block render wrote alone, with white space around each line's key and value and a blank line after
    each, as pads say: none of it read."""
    spaced = []
    for at, line in enumerate(notes.split("\n")):
        pad = pads[at % len(pads)] if pads else ""
        key, colon, value = line.partition(":")
        spaced.append(f"{pad}{key}{pad}{colon}{pad}{value}{pad}" if colon and 0 < at else f"{pad}{line}{pad}")
        if pad:
            spaced.append(pad)
    return "\n".join(spaced)


@example(
    fields=WHOLE.fields(),
    before=f"My notes\r\nwith a tab\tand é ü 日本 ✓\r\n{TODAY}\n",
    ending="\n",
    after="\n  and after it, indented\n# a heading of mine",
    pads=[],
)
@example(
    fields=WHOLE.fields(),
    before="  an indented first line\n\n",
    ending="\r\n",
    after="\n\n  and after it, indented\n",
    pads=[],
)
@example(
    fields=Record(kind="vm", stage="cloning", name="alpha", job="3f9a0c1e7b2d4a58").fields(),
    before="",
    ending="\n",
    after="",
    pads=["  ", "", " "],
)
@given(
    fields=FIELDS,
    before=PERSONS,
    ending=ENDINGS,
    after=PERSONS,
    pads=st.lists(st.sampled_from(["", " ", "\t", "  "]), max_size=4),
)
def test_every_field_round_trips_and_a_person_s_text_beside_the_block_is_kept_byte_for_byte(
    fields: dict, before: str, ending: str, after: str, pads: list[str]
) -> None:
    # What render writes parse reads back as it was given, a field given None left out; a second render of the same
    # fields is the same text; the person's lines before and after a block it replaces are kept byte for byte, and
    # where there is none the block goes last; white space around a line's key and value and a blank line inside the
    # block are read through.
    given = {field: value for field, value in fields.items() if value is not None}
    alone = block.render("", fields)
    lines = alone.split("\n")
    number = max([1, *(block.SINCE.get(field, 1) for field in given)])
    assert (lines[0], lines[-1]) == (f"agent-warehouse record (format {number})", block.END)
    assert [line.partition(":")[0] for line in lines[1:-1]] == [field for field in block.FIELDS if field in given]
    assert block.parse(alone) == given and block.parse(_spaced(alone, pads)) == given
    before = before + ending if before else ""
    notes = before + _block("kind: template", f"uuid: {UUID}").replace("\n", ending) + ending + after
    written = block.render(notes, fields)
    assert written == (before + alone + ending + after).rstrip()
    assert block.parse(written) == given and block.render(written, fields) == written
    beside = block.render(before + after, fields)
    assert beside == (f"{(before + after).rstrip()}\n\n{alone}" if (before + after).rstrip() else alone)


@example(notes="see agent-warehouse record (format 1) for what this is")
@example(notes="Agent-Warehouse Record (Format 1)")
@given(notes=st.one_of(st.none(), PERSONS, st.sampled_from([TODAY, f"{proxmox.VM_REPOS_RECORD} one,two"])))
def test_notes_with_no_block_of_this_engine_s_hold_no_record(notes: str | None) -> None:
    assert block.parse(notes) is None
    assert block.render(notes, WHOLE.fields()).startswith((notes or "").rstrip())


# A line that is no field of format 1, and a format number this program does not read.
NO_FIELDS = st.sampled_from(["colour: blue", "a line of mine", "Kind: vm", "UUID: x", "kind", ": vm"])
NUMBERS = st.text(st.characters(exclude_categories=("Cc", "Zl", "Zp"), exclude_characters="()"), max_size=4).filter(
    lambda number: number not in ("1", "2")
)


@st.composite
def _unreadable(draw: st.DrawFn) -> tuple[str, str]:
    """Notes with a block of the engine's that it cannot read: a key twice, a line of no field, no kind, no end, an end
    with no start, two blocks, or a format number it does not read; and what its refusal says."""
    lines = block.render("", draw(FIELDS)).split("\n")
    way = draw(st.sampled_from(["twice", "no field", "no kind", "unended", "end alone", "two", "format"]))
    at = draw(st.integers(1, len(lines) - 1))
    if way == "twice":
        lines.insert(at, lines[draw(st.integers(1, len(lines) - 2))])
    elif way == "no field":
        lines.insert(at, draw(NO_FIELDS))
    elif way == "no kind":
        lines.pop(1)
    elif way == "unended":
        lines.pop()
    elif way == "end alone":
        lines = draw(st.sampled_from([["mine", block.END], [block.END, *lines]]))
    elif way == "two":
        lines += lines
    else:
        lines[0] = block.BEGIN.format(format=draw(NUMBERS))
    return draw(st.sampled_from(["", "mine\n"])) + "\n".join(lines), "never rewritten"


# Each block written here by hand that the engine cannot read, and what its refusal says.
CANNOT_READ = [
    (_block("kind: vm", "colour: blue"), "line 3 of the notes is no field of format 1"),
    (_block("kind: vm", "a line of mine"), "line 3 of the notes is no field of format 1"),
    (_block("kind: vm", "Kind: vm"), "line 3 of the notes is no field of format 1"),
    (_block("kind: vm", "switched_off: deploy_code"), "line 3 of the notes is no field of format 1"),
    (_block("kind: vm", "switched_off: vm_cores", number="2"), "names each setting of the switch-off list once"),
    (_block("kind: vm", "switched_off: repo_sync,repo_sync", number="2"), "each setting of the switch-off list once"),
    (_block("kind: vm", "kind: template"), "it names kind twice"),
    (_block(f"uuid: {UUID}"), "it does not say what it is a record of"),
    (_block("kind: machine"), "kind is one of vm, build, golden, template"),
    (_block("kind: vm", "stage: done"), "stage is one of cloning, unfinished, finished"),
    (_block("kind: vm", "provisioned: no"), "provisioned is yes, or left out"),
    (_block("kind: vm", "job: one\u202etwo"), "job must be one line of plain text"),
    (_block("kind: vm", "joined: tail\u200bscale"), "joined must be one line of plain text"),
    (_block("kind: vm") + "\n" + _block("kind: vm"), "they hold two records"),
    (_block("kind: vm").rsplit("\n", 1)[0], "does not end"),
    ("mine\n" + block.END, "with no record before it"),
    (block.END + "\n" + _block("kind: vm"), "does not end"),
] + [
    ("mine\n" + _block("kind: vm", f"uuid: {UUID}", "stage: finished", "colour: blue", number=n), f"format {n},")
    for n in ["3", "0", "01", "x", "", "1.0", "02"]
]


def _cannot_read(test: Callable[..., None]) -> Callable[..., None]:
    for row in reversed(CANNOT_READ):
        test = example(unreadable=row)(test)
    return test


@_cannot_read
@given(unreadable=_unreadable())
def test_a_block_this_engine_cannot_read_is_refused_and_never_rewritten(unreadable: tuple[str, str]) -> None:
    notes, said = unreadable
    with pytest.raises(Unreadable) as refused:
        block.parse(notes)
    assert "never rewritten" in str(refused.value) and said in str(refused.value)
    with pytest.raises(Unreadable):
        block.render(notes, WHOLE.fields())


# What no value of a line may hold: a line's end, a control, a format character or a line separator.
NOT_PLAIN = ["\n", "\r", "\r\n", "\x0b", "\x0c", "\x1c", "\x85", "\u2028", "\u2029", "\x00", "\x1b[31m", "\t", "\u202e"]


@st.composite
def _broken(draw: st.DrawFn) -> tuple[dict, str | None]:
    """Fields render could not read back, and what its refusal says, where that is held: a value that is not plain text
    on one line (its field) or has white space at an end (so it says), a list's item with a comma, a flag that is not
    yes, a list given as text, a field the format does not have, or no kind."""
    fields = {field: value for field, value in draw(FIELDS).items() if value is not None}
    field = draw(st.sampled_from(sorted(fields)))
    way = draw(st.sampled_from(["not plain", "white space", "comma", "flag", "text", "unknown", "no kind"]))
    value = fields[field]
    if way in ("not plain", "white space"):
        item = (value[0] if value else "a") if field in block.LISTS else value
        at = draw(st.integers(0, len(item)))
        put = draw(st.sampled_from(NOT_PLAIN)) if way == "not plain" else " "
        item = item[:at] + put + item[at:] if way == "not plain" else draw(st.sampled_from([put + item, item + put]))
        fields[field] = (item, *value[1:]) if field in block.LISTS else item
        return fields, f"the record's {field}" if way == "not plain" else "white space"
    if way == "comma":
        fields[draw(st.sampled_from(sorted(block.LISTS)))] = ("a,b",)
    elif way == "flag":
        fields[draw(st.sampled_from(sorted(block.FLAGS)))] = draw(st.sampled_from(["no", "true", "Yes", ""]))
    elif way == "text":
        fields[draw(st.sampled_from(sorted(block.LISTS)))] = "a,b"
    elif way == "unknown":
        fields["colour"] = "blue"
    else:
        del fields["kind"]
    return fields, None


@example(broken=({"kind": "vm", "job": "one\r\ntwo"}, "the record's job"))
@example(broken=({"kind": "vm", "job": "one\x85two"}, "the record's job"))
@example(broken=({"kind": "vm", "name": "alpha\x1b[31m"}, "the record's name"))
@example(broken=({"kind": "vm", "repositories": ("a\u202eb",)}, "the record's repositories"))
@example(broken=({"kind": "vm", "job": " alpha"}, "white space"))
@example(broken=({"kind": "vm", "job": "alpha "}, "white space"))
@example(broken=({"kind": "vm", "job": "\u2003alpha"}, "white space"))
@example(broken=({"kind": "vm", "colour": "blue"}, None))
@example(broken=({"stage": "finished"}, None))
@example(broken=({"kind": "vm", "repositories": ("a,b",)}, None))
@example(broken=({"kind": "vm", "repositories": ("../x",)}, None))
@example(broken=({"kind": "vm", "repositories": "a,b"}, None))
@example(broken=({"kind": "vm", "joined": ("",)}, None))
@example(broken=({"kind": "vm", "provisioned": "no"}, None))
@example(broken=({"kind": "vm", "made_by_agent": "true"}, None))
@example(broken=({"kind": "vm", "push": "no"}, None))
@given(broken=_broken())
def test_render_refuses_fields_it_could_not_read_back(broken: tuple[dict, str | None]) -> None:
    fields, said = broken
    with pytest.raises((TypeError, ValueError)) as refused:
        block.render("", fields)
    assert said is None or said in str(refused.value), refused.value


def test_a_typed_record_refuses_a_job_with_a_line_break_or_any_character_that_is_not_plain_text() -> None:
    for put in NOT_PLAIN:
        with pytest.raises(ValueError, match="job"):
            dataclasses.replace(WHOLE, job=f"one{put}two")


def test_notes_past_8192_characters_are_refused_counted_in_characters_not_bytes() -> None:
    alone = block.render("", WHOLE.fields())
    # Two-byte characters: 8192 of them in all is 8192 characters and more than 8192 bytes, which Proxmox takes.
    room = block.MOST - len(alone) - 2
    fits = block.render("é" * room, WHOLE.fields())
    assert len(fits) == block.MOST == 8192 and len(fits.encode()) > block.MOST
    with pytest.raises(TooLong) as refused:
        block.render("é" * (room + 1), WHOLE.fields())
    assert refused.value.length == block.MOST + 1
    assert f"{block.MOST + 1} characters" in str(refused.value) and "nothing was sent" in str(refused.value)


# ---------------------------------------------------- a VM's own list of repositories, as today ----


def _repositories(value: str) -> tuple[str, ...]:
    return block.parse(_block("kind: vm", f"repositories: {value}"))["repositories"]


def test_the_repositories_rule_is_today_s_and_the_command_line_s() -> None:
    one = block.REPOSITORY.pattern
    assert one == proxmox._REPO_NAME_RE.pattern
    assert PATTERNS["repos"].text == f"({one}(,{one})*)?"


# Carried from test_vm_repos.py: test_a_vm_with_no_line_has_no_list_and_notes_are_read_as_they_are,
# test_the_line_is_read_wherever_it_is_and_this_run_s_names_join_it,
# test_a_mangled_line_is_still_the_vm_s_list_and_keeps_only_what_is_a_name and
# test_writing_the_list_changes_that_line_alone; and a value read as today's line of repositories reads it, case for
# case.
@pytest.mark.parametrize("value", ["one", "one,two", " ../x, ok ,.claude", "/etc", "", "a,,b", "-x,_x,A9", "a" * 101])
def test_a_list_keeps_only_what_is_a_name_as_today_s_line_does(value: str) -> None:
    today = proxmox.proxmox_notes_repos(f"{proxmox.VM_REPOS_RECORD} {value}")
    assert today["own"] and _repositories(value) == tuple(today["names"])


def test_a_mangled_list_is_still_the_vm_s_own() -> None:
    assert _repositories("../x, ok ,.claude") == ("ok",)
    assert _repositories("/etc") == ()
    assert Record.of({"kind": "vm", "uuid": UUID, "stage": "finished", "repositories": ()}).repositories == ()


def test_notes_with_no_line_of_repositories_have_no_list_and_today_s_line_is_a_person_s_text() -> None:
    assert "repositories" not in block.parse(_block("kind: vm"))
    notes = f"{proxmox.VM_REPOS_RECORD} one,two\n{TODAY}"
    assert block.parse(notes) is None
    assert block.render(notes, WHOLE.fields()).startswith(notes + "\n\n")


def test_the_list_is_read_wherever_the_block_is() -> None:
    notes = f"mine\n{_block('kind: vm', 'repositories: one,two')}\n{TODAY}"
    assert block.parse(notes)["repositories"] == ("one", "two")


def test_writing_the_list_changes_that_line_alone() -> None:
    notes = f"mine\n{_block('kind: vm', f'uuid: {UUID}', 'stage: finished', 'repositories: one')}\n{TODAY}"
    made = Record.of(block.parse(notes))
    written = block.render(notes, dataclasses.replace(made, repositories=("one", "two")).fields())
    assert written == notes.replace("repositories: one", "repositories: one,two")


# ------------------------------------------------------------------------------------ the typed record ----


@pytest.mark.parametrize(
    ("changes", "said"),
    [
        ({"kind": "machine"}, "kind is one of"),
        ({"stage": ""}, "a VM's record names its stage"),
        ({"stage": "done"}, "stage is one of"),
        ({"uuid": ""}, "names the UUID of the VM it is written for"),
        ({"uuid": UUID.upper()}, "SMBIOS UUID, in lower case"),
        ({"uuid": UUID[:-1]}, "SMBIOS UUID"),
        ({"name": "alpha,beta"}, "one VM's name"),
        ({"name": "-alpha"}, "one VM's name"),
        ({"cores": 0}, "cores"),
        ({"cores": 1000}, "cores"),
        ({"cores": True}, "cores"),
        ({"memory": "16GB"}, "memory"),
        ({"memory": "0G"}, "memory"),
        ({"disk": "128"}, "disk"),
        ({"image": DIGEST.upper()}, "image is a SHA-256"),
        ({"converged": "abc"}, "converged is a SHA-256"),
        ({"build": 0}, "build is a whole number from 1"),
        ({"build": True}, "build is a whole number from 1"),
        ({"build": "1"}, "build is a whole number from 1"),
        ({"image_url": "ftp://example.invalid/x.img"}, "image_url is an http or https URL"),
        ({"image_url": "https://"}, "image_url is an http or https URL"),
        ({"packages": ("Qemu",)}, "name each Debian package once"),
        ({"packages": ("a",)}, "name each Debian package once"),
        ({"packages": ("vim", "vim")}, "name each Debian package once"),
        ({"packages": ("a,b",)}, "packages is a word with no comma"),
        ({"joined": ("wireguard",)}, "names each VPN once"),
        ({"joined": ("tailscale", "tailscale")}, "names each VPN once"),
        ({"job": "a\u202eb"}, "job"),
        ({"job": "3f9a0c1e7b2d4a58 pid 4242 on laptop"}, "job is a job's ID, with the run's computer"),
        ({"repositories": ("../x",)}, "repositories"),
        # Card F23: the automation account, as vm_automation_user's rule takes one.
        ({"automation": "root"}, "automation is an account's name"),
        ({"automation": "ALL"}, "automation is an account's name"),
        ({"automation": "ci.bot"}, "automation is an account's name"),
    ],
)
def test_a_record_holds_each_field_to_what_it_may_be(changes: dict, said: str) -> None:
    with pytest.raises(ValueError, match=said):
        dataclasses.replace(WHOLE, **changes)


def test_only_the_first_form_has_no_uuid_and_a_template_may_name_no_stage() -> None:
    assert Record(kind="vm", stage="cloning").uuid == ""
    assert Record(kind="template", uuid=UUID).stage == ""
    with pytest.raises(ValueError):
        Record(kind="golden", stage="unfinished")


@pytest.mark.parametrize("kind", ["template", "golden", "build"])
def test_a_record_of_any_kind_but_a_vm_names_its_uuid_even_at_the_stage_cloning(kind: str) -> None:
    # Only a VM's first form names no UUID, which its clone carries before its UUID can be read: a template, a golden
    # and a build VM have no such moment, and a block of theirs with none is never taken for this engine's own.
    with pytest.raises(ValueError, match="a VM's first form"):
        Record(kind=kind, stage="cloning")
    with pytest.raises(Unreadable) as refused:
        record.read(_Config(block.render("mine", {"kind": kind, "stage": "cloning"}), 9010))
    assert not isinstance(refused.value, Copy)
    assert "VM 9010's notes" in str(refused.value) and "a VM's first form" in str(refused.value)


def test_sized_is_any_part_of_the_size_the_vm_was_created_with() -> None:
    bare = Record(kind="vm", uuid=UUID, stage="unfinished")
    assert not bare.sized
    assert all(dataclasses.replace(bare, **part).sized for part in ({"cores": 2}, {"memory": "2048"}, {"disk": "1T"}))


@dataclasses.dataclass(frozen=True)
class _Config:
    """The three fields of a VM's configuration that read reads: its notes, its number and its own UUID."""

    description: str
    vmid: int
    identity: str = UUID


@pytest.mark.parametrize(
    "line",
    ["cores: 0", "cores: 08", "cores: eight", "memory: 16GB", "disk: 64", f"uuid: {UUID.upper()}", "joined: wireguard"],
)
def test_a_block_whose_values_are_not_what_their_fields_may_be_is_unreadable_and_names_the_vm(line: str) -> None:
    lines = {"kind": "kind: vm", "uuid": f"uuid: {UUID}", "stage": "stage: finished"}
    lines[line.partition(":")[0]] = line
    with pytest.raises(Unreadable) as refused:
        record.read(_Config(f"mine\n{_block(*lines.values())}", 9010))
    assert "VM 9010's notes" in str(refused.value) and "never rewritten" in str(refused.value)


# Each value of a field that engine/record.py's typed Record refuses, as a line of a block: review 51's P3 (an
# upper-case UUID, cores: 0) and every other field's form (G1.md 1, E11.md 9), written here by hand.
REFUSED_LINES = [
    f"uuid: {UUID.upper()}",
    f"uuid: {UUID[:-1]}",
    "name: -alpha",
    "name: alpha,beta",
    "cores: 0",
    "cores: 08",
    "cores: 1000",
    "cores:",
    "memory: 16GB",
    "memory: 0G",
    "disk: 64",
    "build: 0",
    "build:",
    "image: abc",
    f"image: {DIGEST.upper()}",
    "converged: abc",
    "image_url: ftp://example.invalid/x.img",
    "packages: Qemu",
    "packages: vim,vim",
    "joined: wireguard",
    "joined: tailscale,tailscale",
    "automation: root",
    "automation: AW",
    "automation: ALL",
    "automation: ci.bot",
]


@pytest.mark.parametrize("line", REFUSED_LINES)
def test_the_plain_parse_refuses_every_value_the_typed_record_refuses(line: str) -> None:
    """So that status, which reads a record by parse alone (card G16), never takes one the engine refuses (card G28,
    review 51's 5): each field's form is pve/record.py's, which Record and parse both hold."""
    lines = {"kind": "kind: vm", "uuid": f"uuid: {UUID}", "stage": "stage: finished"}
    lines[line.partition(":")[0]] = line
    notes = _block(*lines.values())
    with pytest.raises(Unreadable) as plain:
        block.parse(notes)
    assert "never rewritten" in str(plain.value)
    with pytest.raises(Unreadable):
        record.read(_Config(notes, 9010))
    # And render writes none of them.
    fields: dict = {key: value.partition(":")[2].strip() for key, value in lines.items()}
    fields.update({key: tuple(fields[key].split(",")) for key in block.LISTS & set(fields)})
    with pytest.raises(ValueError):
        block.render("", fields)


# What a near miss of a value puts in, takes out or turns: characters a field's form may refuse, none of them a line's
# end.
PUT = ["A", "-", "0", ",", ".", "é", "_", "/", ":", " ", "\u202e", "\u200b", "\x00"]


def _text(value: str | tuple[str, ...]) -> str:
    return ",".join(value) if isinstance(value, tuple) else value


@st.composite
def _lines(draw: st.DrawFn) -> str:
    """A line of a field but a flag, its value one the field takes or a near miss of one: a character put in, taken out
    or its case turned, or a list's item twice."""
    field = draw(st.sampled_from([field for field in block.FIELDS if field not in block.FLAGS]))
    value = _text(draw(VALUES[field]))
    way = draw(st.sampled_from(["as it is", "put", "take", "case", "twice"]))
    at = draw(st.integers(0, len(value)))
    if way == "put":
        value = value[:at] + draw(st.sampled_from(PUT)) + value[at:]
    elif way == "take" and value:
        value = value[: min(at, len(value) - 1)] + value[min(at, len(value) - 1) + 1 :]
    elif way == "case":
        value = value[:at] + value[at:].swapcase()
    elif way == "twice" and field in block.LISTS and value:
        value = f"{value},{value}"
    return f"{field}: {value.strip()}".strip()


def _parse(line: str) -> bool:
    """Whether a block of a VM's record, finished, with line in it is read."""
    fields = {"kind": "kind: vm", "uuid": f"uuid: {UUID}", "stage": "stage: finished"}
    fields[line.partition(":")[0]] = line
    number = str(block.SINCE.get(line.partition(":")[0], 1))
    try:
        block.parse(_block(*fields.values(), number=number))
    except Unreadable:
        return False
    return True


def _typed(line: str) -> bool:
    """Whether the typed record of a VM, finished, takes the value of line, as parse would give it."""
    field, _, value = line.partition(":")
    value = value.strip()
    read: str | tuple[str, ...] = value
    if field in block.LISTS:
        read = tuple(part.strip() for part in value.split(",") if part.strip())
        if field == "repositories":
            read = tuple(name for name in read if block.REPOSITORY.fullmatch(name))
    try:
        Record.of({"kind": "vm", "uuid": UUID, "stage": "finished", field: read})
    except ValueError:
        return False
    return True


@example(line=f"uuid: {UUID.upper()}")
@example(line="cores: 0")
@example(line="memory: 16GB")
@example(line="joined: tailscale,tailscale")
@example(line="automation: root")
@given(line=_lines())
def test_the_plain_parse_takes_a_line_exactly_where_the_typed_record_takes_its_value(line: str) -> None:
    """So that status, which reads a record by parse alone (card G16), never takes one the engine refuses, nor refuses
    one it takes (card G28, review 51's 5): each field's form is pve/record.py's, which Record and parse both hold."""
    assume(line != "uuid:")
    assert _parse(line) is _typed(line)


@pytest.mark.parametrize("field", sorted(block.FLAGS | block.LISTS | {"cores", "build"}))
@given(data=st.data())
def test_a_record_s_flags_lists_and_numbers_are_of_their_own_types(field: str, data: st.DataObject) -> None:
    # A flag is True or False, a list a tuple of what it may hold, cores and build an int in range: never a bool, a
    # list, or the text of one.
    items = {"repositories": "a", "packages": "vim", "joined": "tailscale", "switched_off": "repo_sync"}
    item = items.get(field, "yes")
    value = data.draw(
        st.one_of(st.booleans(), st.integers(-2, 1_000_000_000), st.sampled_from(["yes", "1", "", (item,), [item]]))
    )
    if field in block.FLAGS:
        takes = isinstance(value, bool)
    elif field in block.LISTS:
        takes = value == (item,)
    else:
        most = 999 if field == "cores" else 999_999_999
        takes = isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= most
    try:
        dataclasses.replace(WHOLE, **{field: value})
    except (TypeError, ValueError):
        assert not takes, value
    else:
        assert takes, value


def test_the_vpn_s_form_is_today_s_mark_of_one() -> None:
    # pve/record.py may not import vpn/model.py (status reads a record with the standard library alone): a copy, held.
    assert block.VPN.pattern == VPN_MARK.pattern


def test_read_gives_none_for_notes_with_no_record_of_the_engine_s() -> None:
    assert record.read(_Config(TODAY, 9010)) is None
    assert record.read(_Config(block.render(TODAY, WHOLE.fields()), 9010)) == WHOLE


# Another VM's UUID, as a clone carries its source's record.
SOURCE = "9a0e1c2d-3b4f-4a5b-8c6d-7e8f90a1b2c3"


@pytest.mark.parametrize(
    ("uuid", "identity", "copy"),
    [
        (UUID, UUID, False),
        (UUID, UUID.upper(), False),
        (UUID.upper(), UUID, False),
        (SOURCE, UUID, True),
        (UUID, "", True),
        (None, UUID, False),
        (None, "", False),
    ],
)
def test_a_record_that_names_a_uuid_not_the_vm_s_own_is_a_copy(uuid, identity: str, copy: bool) -> None:
    fields = {"kind": "vm", "stage": "cloning" if uuid is None else "finished", "uuid": uuid}
    assert block.copied({key: value for key, value in fields.items() if value is not None}, identity) is copy


@pytest.mark.parametrize("kind", ["vm", "template", "golden", "build"])
def test_read_refuses_a_copy_of_another_vm_s_record_of_any_kind(kind: str) -> None:
    copied = dataclasses.replace(WHOLE, kind=kind, uuid=SOURCE)
    with pytest.raises(Copy) as refused:
        record.read(_Config(block.render("mine", copied.fields()), 9010))
    assert isinstance(refused.value, Unreadable)
    assert "VM 9010's notes" in str(refused.value) and "another VM" in str(refused.value)
    assert SOURCE not in str(refused.value) and UUID not in str(refused.value)
    # The same record, in the notes of the VM it names, is that VM's own.
    assert record.read(_Config(block.render("mine", copied.fields()), 9011, SOURCE)) == copied


def test_a_first_form_names_no_uuid_and_is_read_whatever_the_vm_s_own() -> None:
    first = Record(kind="vm", stage="cloning", name="alpha", job="3f9a0c1e7b2d4a58")
    assert record.read(_Config(block.render("", first.fields()), 9010)) == first
    assert record.read(_Config(block.render("", first.fields()), 9010, "")) == first


# --------------------------------------------------------------------------- against the fake Proxmox ----


@pytest.fixture(scope="module")
def pki(tmp_path_factory):
    return proxmox_pki(tmp_path_factory.mktemp("pki"), key_usage=True)


@dataclasses.dataclass
class Fleet:
    """The fake at base, its state in directory, the engine's token, and the certificates it serves (pki)."""

    base: str
    directory: Path
    token: Token
    pki: dict

    def client(self) -> Proxmox:
        return Proxmox(self.base, pin.kept(self.pki["ca"]), self.token)

    def config(self, vmid: int = 9010) -> dict:
        """A VM's configuration, as today's token reads it."""
        return _pve(self.base, "GET", f"nodes/pve/qemu/{vmid}/config")["data"]

    def notes(self) -> str:
        return self.config().get("description", "")

    def identity(self, vmid: int = 9010) -> str:
        return proxmox.smbios_uuid(self.config(vmid))

    def owned(self) -> Owned:
        """alpha as the writer takes it: an Owned, which ownership.owned alone makes, of its configuration now as
        today's token reads it, its record taken as one of the fleet's own (aw_kit's owned_as_recorded). Whether a
        member is the fleet's is the one check's (test_aw_ownership.py, test_aw_fleet.py): here, what the writer
        sends."""
        return owned_as_recorded(answers.config(self.config(), "pve", 9010, "net0"))

    def puts(self) -> list[dict]:
        """The parameters of every PUT the client sent to alpha's configuration."""
        return [
            entry["params"]
            for entry in _pve_requests(self.directory)
            if entry["agent"] == pin.USER_AGENT
            and entry["method"] == "PUT"
            and entry["path"] == "/api2/json/nodes/pve/qemu/9010/config"
        ]

    def plant(self, **config) -> None:
        """alpha's configuration changed as a person changes it in Proxmox's page."""
        _pve(self.base, "PUT", "nodes/pve/qemu/9010/config", **config)


@pytest.fixture
def fleet(tmp_path, pki):
    """The fake with the engine's token held to its table, alpha the pool's one member."""
    certificate = (pki["cert"], pki["key"])
    for base in fake_fleet(tmp_path, engine=True, certificate=certificate, enforce=True):
        _pve(base, "PUT", "pools", poolid=ENGINE_POOL, vms="9010")
        token_id, secret = engine_token(tmp_path)
        yield Fleet(base, tmp_path, Token(token_id, Secret(secret)), pki)


def _made(identity: str, **fields) -> Record:
    return Record(kind="vm", uuid=identity, stage="unfinished", **fields)


def test_a_record_written_reads_back_field_for_field_beside_the_notes_the_vm_had(fleet) -> None:
    # alpha was cloned from the fake's template, so its notes began as the template's: today's record line, which is a
    # person's text here, kept.
    had = fleet.notes()
    assert had.startswith(proxmox.TEMPLATE_RECORD) and block.parse(had) is None
    whole = dataclasses.replace(WHOLE, uuid=fleet.identity())
    with fleet.client() as client:
        assert record.write(client, fleet.owned(), lambda current: whole) == whole
        assert record.read(client.config("pve", 9010)) == whole
    assert fleet.notes() == f"{had}\n\n{block.render('', whole.fields())}"
    (sent,) = fleet.puts()
    assert set(sent) == {"description", "digest"}


def test_of_two_writers_the_second_is_refused_reads_again_and_lands_with_the_first_s_change(fleet) -> None:
    identity = fleet.identity()
    seen: list[Record | None] = []
    with fleet.client() as client:

        def second(current: Record | None) -> Record:
            seen.append(current)
            if len(seen) == 1:
                # The first writer lands between this read and its write.
                record.write(client, fleet.owned(), lambda now: _made(identity, job="3f9a0c1e7b2d4a58"))
            return dataclasses.replace(current or _made(identity), provisioned=True)

        written = record.write(client, fleet.owned(), second)
        assert record.read(client.config("pve", 9010)) == written
    assert seen == [None, _made(identity, job="3f9a0c1e7b2d4a58")]
    assert (written.job, written.provisioned) == ("3f9a0c1e7b2d4a58", True)
    first, refused, landed = fleet.puts()
    assert refused["digest"] == first["digest"] != landed["digest"]


def test_a_write_survives_a_person_s_edit_between_its_read_and_its_write(fleet) -> None:
    identity, had = fleet.identity(), fleet.notes()
    applied = []
    with fleet.client() as client:

        def change(current: Record | None) -> Record:
            applied.append(current)
            if len(applied) == 1:
                # A person adds a line to the notes and a tag in Proxmox's page meanwhile.
                fleet.plant(description=f"{had}\nadded by a person", tags="agent-warehouse;mine")
            return _made(identity)

        assert record.write(client, fleet.owned(), change) == _made(identity)
    assert applied == [None, None]
    notes = fleet.notes()
    assert notes.startswith(f"{had}\nadded by a person\n\n")
    assert block.parse(notes) == _fields(_made(identity)) and fleet.config()["tags"] == "agent-warehouse;mine"
    assert len(fleet.puts()) == 2


def test_a_writer_that_always_loses_raises_after_the_client_s_tries_and_writes_nothing(fleet) -> None:
    identity = fleet.identity()
    applied = []

    def loses(current: Record | None) -> Record:
        applied.append(current)
        fleet.plant(cores=len(applied))
        return _made(identity)

    with fleet.client() as client, pytest.raises(DigestMismatch):
        record.write(client, fleet.owned(), loses)
    assert len(applied) == EDITS and block.parse(fleet.notes()) is None


def test_a_second_write_of_the_same_record_sends_nothing(fleet) -> None:
    made = _made(fleet.identity(), repositories=("one",))
    with fleet.client() as client:
        record.write(client, fleet.owned(), lambda current: made)
        # Proxmox takes the white space off the notes' end: a person's trailing lines change nothing either.
        fleet.plant(description=fleet.notes() + "\n\n  \n")
        assert record.write(client, fleet.owned(), lambda current: current) == made
        assert record.write(client, fleet.owned(), lambda current: None) == made
        assert record.write(client, fleet.owned(), lambda current: dataclasses.replace(current)) == made
    assert len(fleet.puts()) == 1


@pytest.mark.parametrize("number", ["2", "x"])
def test_a_block_the_engine_cannot_read_is_never_rewritten_and_nothing_is_sent(fleet, number: str) -> None:
    planted = f"mine\n{_block('kind: vm', 'stage: finished', 'colour: blue', number=number)}"
    fleet.plant(description=planted)
    applied = []
    with fleet.client() as client, pytest.raises(Unreadable) as refused:
        record.write(client, fleet.owned(), lambda current: applied.append(current) or _made(fleet.identity()))
    assert "VM 9010's notes" in str(refused.value)
    assert applied == [] and fleet.puts() == [] and fleet.notes() == planted


def test_a_copy_s_record_is_never_written_over_and_change_is_never_applied(fleet) -> None:
    # As a clone made without a description of its own carries its source's record: beta's, in alpha's notes.
    copied = block.render("mine", _made(fleet.identity(9011)).fields())
    fleet.plant(description=copied)
    applied = []
    with fleet.client() as client:
        with pytest.raises(Copy) as refused:
            record.read(client.config("pve", 9010))
        assert "VM 9010's notes" in str(refused.value)
        with pytest.raises(Copy):
            record.write(client, fleet.owned(), lambda current: applied.append(current) or current)
        with pytest.raises(Copy):
            record.write(client, fleet.owned(), lambda current: applied.append(current) or _made(fleet.identity()))
    assert applied == [] and fleet.puts() == [] and fleet.notes() == copied


def test_a_record_naming_another_vm_s_uuid_is_never_written(fleet) -> None:
    other = fleet.identity(9011)
    with fleet.client() as client, pytest.raises(ValueError, match="written only for the VM it names"):
        record.write(client, fleet.owned(), lambda current: _made(other))
    assert fleet.puts() == [] and block.parse(fleet.notes()) is None


@pytest.mark.parametrize("kind", ["build", "golden"])
def test_an_owned_vm_s_record_is_never_rewritten_as_a_build_s_or_a_golden_s(fleet, kind: str) -> None:
    # Review 51c's M-C, as on G3's road: alpha holds the first form its run's clone carries, owned by that run; its
    # record rewritten as a build's or a golden's of its own UUID and that run's job would make it a Building
    # (pve/ownership.py's building), and converted. An Owned is a VM of the fleet, whose record stays a VM's.
    identity, job = fleet.identity(), "3f9a0c1e7b2d4a58"
    first = Record(kind="vm", stage="cloning", name="alpha", job=job)
    with fleet.client() as client:
        assert record.write(client, fleet.owned(), lambda current: first) == first
        notes = fleet.notes()
        for change in (
            lambda current: Record(kind=kind, uuid=identity, job=job),
            lambda current: dataclasses.replace(current, kind=kind, uuid=identity),
        ):
            with pytest.raises(ValueError, match=f"as one of kind {kind} where one of kind vm was read"):
                record.write(client, fleet.owned(), change)
        assert fleet.notes() == notes and len(fleet.puts()) == 1
        # The same kind is still written: the run writes the rest of its first form.
        rest = dataclasses.replace(first, uuid=identity, stage="unfinished")

        def the_rest(current: Record | None) -> Record:
            return dataclasses.replace(current, uuid=identity, stage="unfinished")

        assert record.write(client, fleet.owned(), the_rest) == rest
        assert record.read(client.config("pve", 9010)) == rest
    assert len(fleet.puts()) == 2


def test_where_the_notes_lost_their_record_since_the_vm_was_owned_only_a_vm_s_is_written(fleet) -> None:
    # alpha's notes hold no record of the engine's (today's line alone), and its Owned was made of a VM's: none read is
    # a VM's, never a road to a build's or a golden's.
    identity = fleet.identity()
    with fleet.client() as client:
        for kind in ("build", "golden"):
            with pytest.raises(ValueError, match=f"as one of kind {kind} where one of kind vm was read"):
                record.write(client, fleet.owned(), lambda current, kind=kind: Record(kind=kind, uuid=identity))
        assert fleet.puts() == []
        assert record.write(client, fleet.owned(), lambda current: _made(identity)) == _made(identity)
    assert len(fleet.puts()) == 1


@pytest.mark.parametrize("kind", ["build", "golden"])
def test_over_a_record_of_another_kind_read_since_the_vm_was_owned_nothing_is_written(fleet, kind: str) -> None:
    # Root wrote alpha a build's or a golden's record of its own UUID after the run owned it: the VM is no longer the
    # VM of the fleet it was owned as, so neither a VM's record nor that kind's is written over it.
    identity = fleet.identity()
    planted = block.render("mine", Record(kind=kind, uuid=identity, job="3f9a0c1e7b2d4a58").fields())
    owned = fleet.owned()
    fleet.plant(description=planted)
    with fleet.client() as client:
        for change, written in (
            (lambda current: _made(identity), "vm"),
            (lambda current: dataclasses.replace(current, build=2), kind),
        ):
            with pytest.raises(ValueError, match=f"as one of kind {written} where one of kind {kind} was read"):
                record.write(client, owned, change)
        # No change asked sends nothing, and is no write of another kind.
        assert record.write(client, owned, lambda current: None).kind == kind
    assert fleet.puts() == [] and fleet.notes() == planted


def test_notes_past_8192_characters_are_refused_before_anything_is_sent(fleet) -> None:
    fleet.plant(description="x" * (block.MOST - 20))
    with fleet.client() as client, pytest.raises(TooLong) as refused:
        record.write(client, fleet.owned(), lambda current: _made(fleet.identity()))
    assert "VM 9010's notes" in str(refused.value) and "nothing was sent" in str(refused.value)
    assert fleet.puts() == []


def test_a_write_of_the_most_notes_proxmox_takes_lands(fleet) -> None:
    made = _made(fleet.identity())
    fleet.plant(description="x" * (block.MOST - len(block.render("", made.fields())) - 2))
    with fleet.client() as client:
        record.write(client, fleet.owned(), lambda current: made)
    assert len(fleet.notes()) == block.MOST and block.parse(fleet.notes()) == _fields(made)


def test_the_label_written_is_the_setting_vm_label_s_value_beside_a_person_s_tags(fleet) -> None:
    default = registry.row("vm_label").default
    assert default == "agent-warehouse" and registry.row("vm_label").form.allows(default)
    fleet.plant(tags="mine")
    with fleet.client() as client:
        record.label(client, fleet.owned(), default)
        assert client.config("pve", 9010).tags == ("agent-warehouse", "mine")
        # Carried already: nothing is sent.
        record.label(client, fleet.owned(), default)
        record.label(client, fleet.owned(), "lab-fleet")
        assert client.config("pve", 9010).tags == ("agent-warehouse", "lab-fleet", "mine")
        # A capital: Proxmox reads a tag back lowercased (experiment 6), so it would be written again every run.
        for refused in ("two words", "", "a,b", "a;b", "-dash", "Agent-Warehouse"):
            with pytest.raises(ValueError, match="vm_label is one Proxmox tag"):
                record.label(client, fleet.owned(), refused)
    puts = fleet.puts()
    assert [sorted(sent) for sent in puts] == [["digest", "tags"]] * 2
    assert [sent["tags"] for sent in puts] == ["mine,agent-warehouse", "agent-warehouse,mine,lab-fleet"]
    assert block.parse(fleet.notes()) is None


# ------------------------------------------------------------------------------------------- the rules ----

# The modules of the new engine that name a VM's description, each with why: no other may, so that no module but
# engine/record.py sends one to Proxmox.
NAMES_A_DESCRIPTION = {
    "lib/claude_vm/engine/record.py": "the one writer of a VM's notes",
    "lib/claude_vm/pve/client.py": "the client, which sends a clone's description as its caller gives it",
    "lib/claude_vm/pve/privileges.py": "the table, whose row for a configuration's write names the key it covers",
    "lib/claude_vm/pve/outside.py": "the control VM's clone (card L18), given notes of its own that name it no VM of"
    " the fleet's and carry no record: it is outside the pool, and engine/record.py never reads or writes it",
    "lib/claude_vm/pve/answers.py": "a configuration read back, its description among its fields",
    "lib/claude_vm/fleet/passthrough.py": "a role's spec read, whose description of an option is what a person reads of"
    " it: no VM's, and nothing sent",
    "lib/claude_vm/control/service/page/operations.py": "a generated form's field, whose schema's description is what"
    " a person reads of it: no VM's, and nothing sent",
    "lib/claude_vm/fleet/settings_verb.py": "the settings verb's reads, which print what a setting or an option does as"
    " its description, for a person to read: no VM's, and nothing sent",
    "lib/claude_vm/engine/golden.py": "the build VM's clone, which carries pve/ownership.py's one line naming the run's"
    " job and no record, so that it never carries its base's: its first write is engine/record.py's image (card E18)",
    "lib/claude_vm/engine/create.py": "the clone, which carries the record's first form, rendered by pve/record.py,"
    " as its notes from the call on (card G24): the first write of the new VM's is engine/record.py's",
    "lib/claude_vm/pve/template.py": "a template's record handed to today's proxmox_template_drift as the line of notes"
    " it reads, in a configuration of its own: the judgement, which holds no client and sends nothing"
    " (tests/unit/test_aw_engine_template.py)",
    "lib/claude_vm/cli/mcp_serve.py": "the agents' server's tools, each with the description a model reads, sent to"
    " no VM",
    "lib/claude_vm/cli/mcp_runs.py": "the agents' server's run tools, each with the description a model reads, sent"
    " to no VM",
    "lib/claude_vm/cli/mcp_backend.py": "the agents' tools' JSON Schemas, each property with the description a model"
    " reads: no VM's, and nothing sent",
    "lib/claude_vm/pve/commands.py": "qm create of the base template over root SSH, the build's record as its first"
    " notes, and qm set of the template's record before qm template, each rendered by pve/record.py: the template's"
    " writes before it is one, so that no client can send them (cards E12 and L18g,"
    " tests/unit/test_aw_engine_template.py)",
    "lib/claude_vm/pve/storage.py": "the add-on's create of the seed route's VM, which sends a description as its"
    " caller gives it, as the client's clone does, the record rendered by pve/record.py (card B15)",
    "lib/claude_vm/engine/template.py": "the API route's create of the base template's build VM, which carries"
    " pve/ownership.py's one line naming the run's job and no record, as golden.py's clone does: its first write is"
    " engine/record.py's image (card E16)",
}


def _names_a_description(tree: ast.AST) -> list[int]:
    """The lines of tree that name a description to send: the key as a string, qm's option, or a keyword of a call."""
    return [
        node.lineno
        for node in ast.walk(tree)
        if (isinstance(node, ast.Constant) and node.value in ("description", "--description"))
        or (isinstance(node, ast.keyword) and node.arg == "description")
    ]


def test_no_module_but_engine_record_sends_a_description_to_proxmox() -> None:
    naming = {_rel(path) for path in _new_engine() if _names_a_description(ast.parse(path.read_text()))}
    assert naming == set(NAMES_A_DESCRIPTION), "a VM's description is sent by engine/record.py alone"
    assert all(reason.strip() for reason in NAMES_A_DESCRIPTION.values())


@pytest.mark.parametrize(
    "source",
    [
        'client.write_config("pve", 9010, {"description": notes}, digest)',
        'client.edit_config("pve", 9010, lambda config: dict(description=notes))',
        'client.clone("pve", 9000, 9020, "delta", pool, description=notes)',
        'changes["description"] = notes',
        '["qm", "create", "9000", "--description", notes]',
    ],
)
def test_the_scan_finds_a_description_named_to_send(source: str) -> None:
    assert _names_a_description(ast.parse(source)) == [1]
