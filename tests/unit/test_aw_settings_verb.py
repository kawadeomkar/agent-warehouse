"""aw settings's reads, from the settings table under the overrides, with no Ansible, and its writes of one typed value
(lib/claude_vm/fleet/settings_verb.py; docs/architecture/engine/9-fleet.md §16.9).

The scenario of 2.x's settings test (K27 deleted it) on the new files: two hosts, lab current and lab2, each with the
settings it sets for itself and a value of its own; a value of the fleet's (vm_cores 4, tailscale_ssh on), one of this
computer's, and a row that may hold a secret holding a made-up one; and a vault, with its key, that holds each host's
token and a made-up GitHub token. Each form: the usage and its JSON; every role's group, holding every option its spec
lists, as today's settings <role> does; a name, its value, its file and the line that changes it; --all, every row, each
name of today's documented settings with a row and each of the vault's, set or not set, and every key today's JSON
promises; --changed; --host. No made-up secret is in anything any form prints. The vault is opened by --all alone, and
once, and a vault it cannot open is one note. A run of tools/aw for each form starts no child, with stand-ins that
refuse for ansible-playbook and ssh first on PATH.

The writes, each of the tests of test_settings.py that holds today's --value and --reset run against the new verb: a
value takes its place in the file of its home and the same again changes nothing; a write waits while another writer
holds the file; a secret, a name the vault holds and a value equal to a secret the vault holds are refused and the
value never said, the last looked for in the text and again in the value YAML's escapes spell; an expression (a
statement and a comment too, as 2.x's test_init_local_setting.py held for init's writes) and a control character
are refused; what is not one setting for every machine is refused with today's sentence; a value set and then reset
leaves the file as it was; --reset of a secret or of the host's address is refused; --host's file is the one changed.
edit, with a stand-in editor that rewrites its file: no change writes nothing, one changed line is one write, a line
taken out is a reset, an expression or a secret in the document is refused by its line and the document offered
again, and a Ctrl-C in the editor's first instant is the editor's. No refusal says the value given back.
"""

from __future__ import annotations

import functools
import io
import json
import os
import re
import shlex
import signal
import sys
import textwrap
import threading
from pathlib import Path

import hypothesis
import pytest
import yaml
from aw_kit import ctrl_c_as_the_read_begins, run_aw
from fleet_fixture import pinned
from harness import REPO
from hypothesis import example
from hypothesis import strategies as st
from test_aw_vault_verb import _ctrl_c_first

from claude_vm.fleet import (
    editor,
    hosts,
    overrides,
    passthrough,
    paths,
    record,
    registry,
    sealed,
    secrets,
    settings_verb,
    vaultkey,
)
from claude_vm.runs import locks
from claude_vm.schema import printer, rules
from claude_vm.schema.words import EXITS, PLACEHOLDER
from claude_vm.secret import Secret
from claude_vm.ssh import runner

# The keys of the JSON reports 2.x's settings tool promised, which the verb keeps: a read's, a write's and a reset's,
# every row's, and a row of the settings' own view (--all), which says its section.
PROMISED_KEYS = {"changed_only", "notes", "settings", "target"}
PROMISED_WRITE_KEYS = {"wrote", "now", "notes"}
PROMISED_RESET_KEYS = {"reset", "now", "notes"}
PROMISED_ROW_KEYS = {
    *("change", "changed", "entry_point", "evaluated_as", "kind", "name", "role", "secret", "set_by_run", "set_in"),
    *("value", "via", "why", "wiring", "wiring_in"),
}
PROMISED_SETTING_ROW_KEYS = {"section"}
FLEET = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
HOSTS = {"lab": "192.0.2.20", "lab2": "192.0.2.21"}
TOKEN = {"token_user": "aw@pve", "token_id": "aw"}
ALWAYS = {"proxmox_storage": "local-lvm", "proxmox_bridge": "vmbr0"}
# Made up, each where a person keeps it: a row that may hold a secret, a token of the vault's and each host's token.
IN_A_ROW = "sk-fake-settings-secret-0000"
GITHUB = "ghp_000000000000000000000000000000000000"
TOKENS = {"lab": "11111111-1111-4111-8111-111111111111", "lab2": "22222222-2222-4222-8222-222222222222"}
SECRETS = (IN_A_ROW, GITHUB, *TOKENS.values())
# The fleet's own values, as the scenario of test_settings.py sets them in local.yml; this computer's is the route to
# each host's VMs, which every fleet a test makes pins (fleet_fixture.pinned).
FLEET_VALUES = {"vm_cores": 4, "tailscale_ssh": True, "claude_code_settings": {"apiKeyHelper": IN_A_ROW}}
# Every read form, each as aw takes it, with what the parser hands the handler.
FORMS = {
    "alone": {},
    "usage as JSON": {"json": True},
    "a role": {"name": "tailscale"},
    "a role as JSON": {"name": "tailscale", "json": True},
    "common": {"name": "common"},
    "a name": {"name": "vm_cores"},
    "a secret's row": {"name": "claude_code_settings"},
    "a secret's row as JSON": {"name": "claude_code_settings", "json": True},
    "a name of the vault's": {"name": "github_token"},
    "an option passed through": {"name": "common_user"},
    "--changed": {"changed": True},
    "--changed as JSON": {"changed": True, "json": True},
    "--changed of a group": {"name": "claude_code", "changed": True},
    "--host": {"name": "proxmox_vm", "host": "lab2"},
}
EVERY = {
    "--all": {"all": True},
    "--all as JSON": {"all": True, "json": True},
    "--all --changed": {"all": True, "changed": True},
}


def _where() -> paths.Home:
    return paths.home(REPO)


def _fleet(*, vault: bool = True) -> paths.Home:
    """The scenario, each file written by its one writer."""
    where = _where()
    record.write(where, record.first(FLEET))
    layout = hosts.Layout(where)
    for name, address in HOSTS.items():
        fields = {"address": address, "api_port": 8006, **TOKEN}
        hosts.write(layout, name, hosts.MISSING, change=lambda raw, fields=fields: raw.update(fields))
        digest = overrides.MISSING
        for setting, value in {"proxmox_node": name, **ALWAYS}.items():
            digest = overrides.set(where, setting, value, name, digest)
    overrides.set(where, "proxmox_pool", "awlab2", "lab2", overrides.read(where, "lab2").host.digest)
    hosts.make_current(layout, "lab", overrides.MISSING)
    for name in HOSTS:
        pinned(name)
    for name, value in FLEET_VALUES.items():
        overrides.set(where, name, value, None, overrides.read(where, None).fleet.digest)
    if vault:
        key = vaultkey.make_key(paths.key_file(where))
        sealed.create(where, key)
        for name, token in TOKENS.items():
            sealed.put(where, key, "token", Secret(token), host=name)
        sealed.put(where, key, "github_token", Secret(GITHUB))
    return where


def _show(capsys, **values) -> tuple[int, str, str]:
    """The handler, as the dispatch calls it, its status and what it printed; no made-up secret in any of it."""
    status = settings_verb.show(None, **values)
    out, err = capsys.readouterr()
    assert not [secret for secret in SECRETS if secret in out + err], "a made-up secret was printed"
    return status, out, err


def _json(capsys, **values) -> dict:
    status, out, err = _show(capsys, json=True, **values)
    assert status == EXITS["done"], err
    return json.loads(out)


def _by_name(report: dict) -> dict[str, dict]:
    return {row["name"]: row for row in report["settings"]}


@pytest.mark.parametrize("values", [*FORMS.values(), *EVERY.values()], ids=[*FORMS, *EVERY])
def test_each_read_form_ends_done_and_never_prints_a_secret(capsys, values) -> None:
    _fleet()
    status, out, err = _show(capsys, **values)
    assert status == EXITS["done"], err
    assert out.strip()


def test_the_usage_lists_each_group_and_each_role_with_its_spec_s_description(capsys) -> None:
    _fleet()
    _status, out, _err = _show(capsys)
    for name in [*registry.GROUPS, *passthrough.roles()]:
        assert f"  {name} " in out, name
    usage = _json(capsys)
    roles = {each["role"]: each for each in usage["roles"]}
    assert set(roles) >= set(passthrough.roles()) | set(registry.GROUPS)
    assert roles["tailscale"]["description"] == passthrough.described()["tailscale"] != ""
    assert usage["options"] == list(settings_verb.OPTIONS)


@pytest.mark.parametrize("role", passthrough.roles())
def test_a_role_s_group_lists_every_option_its_spec_lists_and_its_rows(capsys, role: str) -> None:
    _fleet()
    report = _json(capsys, name=role)
    names = [row["name"] for row in report["settings"]]
    assert len(names) == len(set(names)), "a name listed twice"
    assert set(passthrough.specs()[role]) <= set(names), set(passthrough.specs()[role]) - set(names)
    assert {each.name for each in registry.rows() if each.group == role} <= set(names)
    assert report["target"] == {"kind": "role", "name": role}


def test_every_setting_and_every_name_of_the_vault_s_is_one_row_of_all_with_today_s_keys(capsys) -> None:
    _fleet()
    report = _json(capsys, all=True)
    assert set(report) == set(PROMISED_KEYS)
    assert report["notes"] == []
    rows = report["settings"]
    names = [row["name"] for row in rows]
    assert len(names) == len(set(names))
    assert {each.name for each in registry.rows()} <= set(names)
    assert set(secrets.names()) <= set(names)
    assert all(set(PROMISED_ROW_KEYS) | PROMISED_SETTING_ROW_KEYS <= set(row) for row in rows)
    by_name = _by_name(report)
    # The vault's names, read from the vault: one set, one not; the host's token is the current host's.
    assert by_name["github_token"]["secret"] == "set" and by_name["github_token"]["value"] is None
    assert by_name["anthropic_api_key"]["secret"] == "not set"
    assert by_name["token"]["secret"] == "set"
    assert by_name["token"]["change"] == printer.line("vault", {"name": "token"}, refused=False, host_flag="lab")


def test_a_row_that_may_hold_a_secret_is_set_or_not_set_never_its_value(capsys) -> None:
    _fleet()
    row = _by_name(_json(capsys, name="claude_code_settings"))["claude_code_settings"]
    assert (row["kind"], row["secret"], row["value"], row["change"]) == ("secret", "set", None, None)
    assert "default" not in row
    _status, out, _err = _show(capsys, name="claude_code_settings")
    assert "set (secret)" in out


def test_a_name_says_its_value_its_file_its_default_and_the_line_that_changes_it(capsys) -> None:
    _fleet()
    row = _by_name(_json(capsys, name="vm_cores"))["vm_cores"]
    assert (row["value"], row["set_in"], row["home"], row["changed"]) == (4, "fleet/settings.yml", "fleet", True)
    assert row["default"] == registry.plain(registry.row("vm_cores").default)
    assert row["change"] == printer.line("settings", {"name": "vm_cores", "value": PLACEHOLDER}, refused=False)
    _status, out, _err = _show(capsys, name="vm_cores")
    assert row["change"] in out
    # A host's own, with several hosts: the line names the host its value is read for.
    lab2 = _by_name(_json(capsys, name="proxmox_pool", host="lab2"))["proxmox_pool"]
    assert (lab2["value"], lab2["evaluated_as"]) == ("awlab2", "lab2")
    assert lab2["set_in"] == "fleet/hosts/lab2/settings.yml"
    assert "--host lab2" in " ".join(shlex.split(lab2["change"]))
    lab = _by_name(_json(capsys, name="proxmox_pool"))["proxmox_pool"]
    assert (lab["set_in"], lab["evaluated_as"]) == ("default", "lab")
    # This computer's own, named by its file.
    client = _by_name(_json(capsys, name="vm_ssh_route"))["vm_ssh_route"]
    assert (client["value"], client["set_in"], client["home"]) == ("direct", "client.yml", "client")


def test_an_option_set_through_a_row_shows_that_row_s_value_and_one_passed_through_its_role_s_default(capsys) -> None:
    where = _fleet()
    overrides.set(where, "vm_user", "ops", None, overrides.read(where, None).fleet.digest)
    through = _by_name(_json(capsys, name="common_user"))["common_user"]
    assert through["value"] == "ops" and through["via"] == [{"name": "vm_user", "file": "fleet/settings.yml"}]
    assert through["why"] == passthrough.refusal("common_user")
    passed = next(each for each in passthrough.options() if each.refused is None and each.role == "tailscale")
    row = _by_name(_json(capsys, name=passed.name))[passed.name]
    has, default = passthrough.default(passed)
    assert row["entry_point"] == passed.entry_point and row["set_in"] == "default"
    assert row["value"] == (default if has and row["kind"] == "value" else None)


def test_changed_lists_only_what_the_files_change(capsys) -> None:
    _fleet()
    rows = _by_name(_json(capsys, changed=True))
    assert {"vm_cores", "tailscale_ssh", "proxmox_node"} <= set(rows)
    assert all(row["changed"] for row in rows.values())
    assert "vm_memory_mb" not in rows
    grouped = _by_name(_json(capsys, name="claude_code", changed=True))
    assert set(grouped) == {"claude_code_settings"}
    # Each heading once, a role's settings that are apart in the rows together under it.
    _status, out, _err = _show(capsys, changed=True)
    headings = [line for line in out.splitlines() if line and not line.startswith(" ")]
    assert headings and len(headings) == len(set(headings)), out


def test_only_all_opens_the_vault_and_once(capsys, monkeypatch) -> None:
    _fleet()
    opened = []
    real = vaultkey.open

    def counted(*args, **kwargs):
        opened.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(vaultkey, "open", counted)
    for values in FORMS.values():
        _show(capsys, **values)
    assert opened == []
    for values in EVERY.values():
        _show(capsys, **values)
    assert opened == [1] * len(EVERY)


def test_a_vault_all_cannot_open_is_said_in_one_note(capsys) -> None:
    where = _fleet()
    paths.key_file(where).unlink()
    report = _json(capsys, all=True)
    assert len(report["notes"]) == 1 and report["notes"][0].startswith(settings_verb.VAULT_UNREAD)
    assert all(row["secret"] is None for row in report["settings"] if row["home"] == "vault")


def test_a_fleet_with_no_host_yet_is_read_for_none(capsys) -> None:
    record.write(_where(), record.first(FLEET))
    row = _by_name(_json(capsys, name="vm_cores"))["vm_cores"]
    assert (row["value"], row["evaluated_as"]) == (registry.row("vm_cores").default, None)


def test_an_unknown_name_is_refused_never_said_back(capsys) -> None:
    _fleet()
    status, out, err = _show(capsys, name=GITHUB.replace("_", "x"))
    assert status == EXITS["refused"] and out == "" and err.startswith("error: ")
    assert GITHUB.replace("_", "x") not in err
    _status, _out, close = _show(capsys, name="vm_core")
    assert "vm_cores" in close


def test_a_host_that_is_not_there_is_refused(capsys) -> None:
    _fleet()
    status, _out, err = _show(capsys, name="vm_cores", host="nowhere")
    assert status == EXITS["refused"] and "nowhere" in err


def _refusing(folder: Path, ran: Path) -> Path:
    """A folder of stand-ins for ansible-playbook and ansible, each of which records that it ran and fails; ssh is the
    kit's stand-in, which fails the run that reaches it (tests/unit/aw_machine.py holds that no test writes its own)."""
    folder.mkdir()
    for name in ("ansible-playbook", "ansible"):
        program = folder / name
        program.write_text(f"#!/bin/sh\necho {name} >> {shlex.quote(str(ran))}\nexit 1\n")
        program.chmod(0o755)
    return folder


@pytest.mark.parametrize("words", [("settings",), ("settings", "tailscale", "--json"), ("settings", "--all")])
def test_a_run_of_aw_settings_starts_no_child(home, tmp_path, words) -> None:
    _fleet()
    ran = tmp_path / "ran"
    folder = _refusing(tmp_path / "refusing", ran)
    result = run_aw(*words, home=home, first_on_path=[folder])
    assert result.returncode == EXITS["done"], result.stderr
    assert not ran.exists(), ran.read_text()
    # A read says no fleet's line, under AGENT_WAREHOUSE_HOME too (X48's B).
    assert "aw drives the fleet in " not in result.stderr
    assert not [secret for secret in SECRETS if secret in result.stdout + result.stderr]
    assert "\x1b[" not in result.stdout


# ---------------------------------------------------------------------------------------------- the writes ----

# What a person typed after --value, in a refusal's place: never said back.
TYPED = "typed-on-the-command-line-0000"
# Words given as a name and as a value, which no refusal says back.
GIVEN_NAME = "zq_given_words_7731"
GIVEN = "zq-given-words-7731"


def _settings(capsys, **values) -> tuple[int, str, str]:
    """The handler, as the dispatch calls it with what the parser hands it; no made-up secret in what it printed."""
    status = settings_verb.settings(None, **values)
    out, err = capsys.readouterr()
    assert not [secret for secret in SECRETS if secret in out + err], "a made-up secret was printed"
    return status, out, err


def _files(where: paths.Home) -> dict[str, bytes | None]:
    """Every file of overrides of the scenario's, byte for byte, None where it is not there."""
    found: dict[str, bytes | None] = {}
    for host in (*HOSTS, None):
        for path in overrides.files(where, host):
            if path is not None:
                found[str(path)] = path.read_bytes() if path.exists() else None
    return found


def _refused(capsys, where: paths.Home, says: str, **values) -> str:
    """A write that refuses, saying says: nothing on standard output, every file as it was. Returns its error."""
    before = _files(where)
    status, out, err = _settings(capsys, **values)
    assert status == EXITS["refused"] and out == "" and err.startswith("error: "), err
    assert says in err, err
    assert _files(where) == before
    return err


def _fleet_file(where: paths.Home) -> Path:
    return overrides.files(where, None)[0]


def _host_file(where: paths.Home, host: str) -> Path:
    own = overrides.files(where, host)[1]
    assert own is not None
    return own


def _literals(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def test_a_value_takes_its_place_in_its_home_and_the_same_again_changes_nothing(capsys) -> None:
    where = _fleet()
    status, out, err = _settings(capsys, name="vm_cores", value="6", json=True)
    assert status == EXITS["done"], err
    report = json.loads(out)
    assert PROMISED_WRITE_KEYS <= set(report), sorted(PROMISED_WRITE_KEYS - set(report))
    assert report["wrote"]["wrote"] == "vm_cores: 6" and report["now"]["value"] == 6
    assert any("a VM gets it when it is created" in note for note in report["notes"]), report["notes"]
    assert _literals(_fleet_file(where))["vm_cores"] == 6
    before = _files(where)
    status, out, _err = _settings(capsys, name="vm_cores", value="6")
    assert status == EXITS["done"] and "sets it already: nothing was written" in out
    assert _files(where) == before


def test_a_write_says_what_applies_it(capsys) -> None:
    _fleet()
    _status, out, _err = _settings(capsys, name="tailscale_ssh", value="false", json=True)
    notes = json.loads(out)["notes"]
    assert any("configure" in note and "tailscale" in note and "applies it to every VM" in note for note in notes)
    _status, out, _err = _settings(capsys, name="run_lock", value="fleet", json=True)
    assert json.loads(out)["notes"] == [settings_verb.NEXT_RUN]


def test_the_template_s_rows_and_the_shared_ones_it_reads_say_the_template_gets_them(capsys) -> None:
    # The Proxmox roles' notes outlive their specs (READ_BY): a shared row the template's build read, and its own.
    _fleet()
    for name, value in (("proxmox_bridge", "vmbr1"), ("proxmox_template_cpu_type", "x86-64-v3")):
        _status, out, _err = _settings(capsys, name=name, value=value, json=True)
        assert json.loads(out)["notes"] == [settings_verb.BUILT], name
    _status, out, _err = _settings(capsys, name="proxmox_vm_disk", value="scsi1", json=True)
    notes = json.loads(out)["notes"]
    assert settings_verb.BUILT not in notes and any("a VM gets it when it is created" in note for note in notes), notes


def test_the_keys_say_every_configure_puts_them_on_a_vm_and_an_adopted_machine_alike() -> None:
    """X23 case 8 (card J12a): vm_ssh_public_keys is no VM's setting alone, kept from its creation: every configure puts
    a key it lists on the account, the VMs' by the fleet's and an adopted machine's by its own (review 526), said once,
    and only --remove-key takes one off."""
    notes = settings_verb.applies("vm_ssh_public_keys", "")
    assert not [note for note in notes if "a VM gets it when it is created" in note or "applies it to" in note], notes
    [keys] = [note for note in notes if "--only configure" in note]
    assert keys.startswith("aw deploy --only configure") and " puts each key it lists" in keys, keys
    assert ", and the same with an adopted machine's name on that machine's;" in keys, keys
    remove = keys.split(" as ", 1)[1].split(" does on a machine;")[0]
    assert remove.startswith("aw deploy ") and "--only configure" in remove and "--remove-key <" in remove, remove
    assert re.search(r"<\w+>\.\.\.", remove) and "--host" not in remove, remove
    assert any("a VM gets it when it is created" in note for note in settings_verb.applies("vm_cores", ""))


def test_a_fleet_with_no_vault_yet_is_written(capsys) -> None:
    where = _fleet(vault=False)
    status, _out, err = _settings(capsys, name="vm_cores", value="6")
    assert status == EXITS["done"], err
    assert _literals(_fleet_file(where))["vm_cores"] == 6


def test_a_write_waits_while_another_writer_holds_the_file_and_then_writes() -> None:
    # Two writes at once each read the file and replace it: without the lock between them, one would be lost.
    where = _fleet()
    path = _fleet_file(where)
    before = path.read_bytes()
    done: list[int] = []
    with locks.short(paths.state(where), path):
        writer = threading.Thread(target=lambda: done.append(settings_verb.settings(None, name="vm_cores", value="8")))
        writer.start()
        writer.join(timeout=3)
        assert writer.is_alive() and path.read_bytes() == before, "it wrote while the lock was held"
    writer.join(timeout=60)
    assert done == [EXITS["done"]]
    assert _literals(path)["vm_cores"] == 8


@pytest.mark.parametrize(
    "value",
    [
        "{{ lookup('pipe', 'id') }}",
        "{% if true %}x{% endif %}",
        "{# x #}",
        "[\"\\x7b{ lookup('pipe', 'id') }}\"]",
    ],
    ids=["expression", "statement", "comment", "spelt with YAML's escapes"],
)
def test_a_value_that_opens_a_template_is_refused_whatever_its_form(capsys, value) -> None:
    name = "tailscale_advertise_tags" if value.startswith("[") else "vm_default_name"
    _refused(capsys, _fleet(), "never an expression", name=name, value=value)


def test_a_control_character_is_refused(capsys) -> None:
    _refused(capsys, _fleet(), "control character", name="vm_default_name", value="a\tb")


@pytest.mark.parametrize(
    ("name", "says"),
    [
        ("tailscale_hostname", "made from each machine's own name"),
        ("proxmox_vm_force_update", "given for one run alone"),
        ("common_user", "set through vm_user"),
        ("ansible_host", "the Proxmox host's address is a field of the host's own host.yml"),
        ("vm_ssh_jump", "the hop's account"),
        ("address", "is a field of the host's own host.yml"),
    ],
)
def test_what_is_not_one_setting_for_every_machine_is_refused(capsys, name, says) -> None:
    err = _refused(capsys, _fleet(), says, name=name, value="anything")
    if says.endswith("host.yml"):
        assert "hosts/lab/host.yml" in err


def test_an_inline_vault_value_typed_is_refused(capsys) -> None:
    _refused(capsys, _fleet(), "not YAML", name="tailscale_advertise_tags", value="[!vault x]")


def test_a_file_the_reader_refuses_is_never_written_over(capsys) -> None:
    where = _fleet()
    path = _fleet_file(where)
    path.write_text(path.read_text(encoding="utf-8") + "vm_user: !vault |\n  $ANSIBLE_VAULT;1.1;AES256\n", "utf-8")
    _refused(capsys, where, "", name="vm_cores", value="8")


@pytest.mark.parametrize(("name", "value"), [("vm_cores", "8"), ("tls_ca_file", "/etc/ssl/a-company.pem")])
def test_a_vault_that_cannot_be_opened_refuses_the_write(capsys, name, value) -> None:
    # A row of client.yml too: the key's two rows alone are written with the vault shut.
    where = _fleet()
    paths.key_file(where).unlink()
    _refused(capsys, where, settings_verb.VAULT_SHUT, name=name, value=value)


def _option() -> str:
    return next(each.name for each in passthrough.options() if each.refused is None and each.type == "bool")


@pytest.mark.parametrize(
    ("name", "value", "host"),
    [
        ("vm_memory_mb", "8192", None),
        ("proxmox_template_vmid", "9100", None),
        ("proxmox_template_vmid", "9200", "lab2"),
        ("run_lock", "fleet", None),
        (None, "true", None),
    ],
    ids=["the fleet's", "the host's", "another host's", "this computer's", "an option passed through"],
)
def test_a_value_set_and_then_reset_leaves_the_file_as_it_was(capsys, name, value, host) -> None:
    where = _fleet()
    name = name or _option()
    before = _files(where)
    status, _out, err = _settings(capsys, name=name, value=value, host=host)
    assert status == EXITS["done"], err
    assert _files(where) != before
    status, out, err = _settings(capsys, name=name, reset=True, host=host, json=True)
    assert status == EXITS["done"], err
    report = json.loads(out)
    assert PROMISED_RESET_KEYS <= set(report) and report["reset"]["removed"] == [name]
    assert _files(where) == before
    _status, out, _err = _settings(capsys, name=name, reset=True, host=host)
    assert "so it is at its default already: nothing was written" in " ".join(out.split())


KEY_ROWS = ("vault_key_file", "vault_key_command")


@pytest.mark.parametrize(
    ("name", "home", "why"),
    [
        ("vault_key_file", overrides.CLIENT, ""),
        ("vault_key_command", overrides.CLIENT, ""),
        ("github_token", None, "github_token is held in the vault"),
        ("vault_github_token", None, "vault_github_token is held in the vault"),
        ("vault_key", None, settings_verb.VAULT_NAMED),
        ("vault_key_files", None, settings_verb.VAULT_NAMED),
        ("vault_anything_at_all", None, settings_verb.VAULT_NAMED),
    ],
)
def test_the_vault_s_key_rows_are_settings_and_every_other_vault_name_is_the_vault_s(name, home, why) -> None:
    """settable reads the table before the vault_ prefix's rule (X69, finding 1): the vault's key, a path or a list of
    words, is this computer's to set; every other vault_ name stays refused as the vault's, a name the
    vault holds first."""
    row, said, where = settings_verb.settable(name)
    assert (None if row is None else row.home, said, where) == (home, why, "" if home else settings_verb.VAULT)


def test_the_table_s_rows_that_start_vault_are_the_key_s_two() -> None:
    # A row named vault_ is written as any other once settable reads the table first: one more is a choice to hold here.
    assert {each.name for each in registry.rows() if each.name.startswith("vault_")} == set(KEY_ROWS)
    assert settings_verb.KEY_ROWS == KEY_ROWS


@pytest.mark.parametrize(
    ("name", "given", "kept"),
    [
        ("vault_key_command", '["printkey", "--item", "aw vault"]', ["printkey", "--item", "aw vault"]),
        ("vault_key_file", "/srv/keys/aw-vault-key", "/srv/keys/aw-vault-key"),
    ],
)
def test_the_vault_s_key_settings_are_written_in_client_yml_and_read_by_the_key_s_opener(
    capsys, name, given, kept
) -> None:
    # The key's place is wrong, so the vault does not open: the two rows are written all the same, since a person sets
    # them exactly then.
    where = _fleet()
    paths.key_file(where).unlink()
    before = _files(where)
    status, out, err = _settings(capsys, name=name, value=given, json=True)
    assert status == EXITS["done"], err
    assert json.loads(out)["wrote"]["file"].endswith("client.yml")
    assert _literals(paths.client_file(where))[name] == kept
    key_file, key_command = overrides.vault_key(settings_verb.Read(where, "lab", True, dict(os.environ)).values)
    assert {"vault_key_file": key_file, "vault_key_command": list(key_command)}[name] == kept
    status, _out, err = _settings(capsys, name=name, reset=True)
    assert status == EXITS["done"], err
    assert _files(where) == before


@pytest.mark.parametrize(
    ("name", "value", "says"),
    [
        ("vault_key_command", "[printkey, [x]]", "vault_key_command takes a list of strings"),
        ("vault_key_file", "keys/aw-vault-key", "vault_key_file takes a path that starts with / or ~"),
    ],
)
def test_the_vault_s_key_settings_are_held_to_their_types(capsys, name, value, says) -> None:
    # Neither is a secret, so a refusal of either says nothing of the shell's history.
    err = _refused(capsys, _fleet(), says, name=name, value=value)
    assert "history" not in err


@pytest.mark.parametrize(
    ("name", "says"),
    [
        ("ansible_host", "hosts/lab/host.yml"),
        ("github_token", "vault github_token"),
        ("vault_github_token", "vault github_token"),
        ("claude_code_settings", "fleet/settings.yml"),
        ("nonsense_name", "that is neither a group"),
    ],
)
def test_reset_of_a_secret_or_the_host_s_address_is_refused(capsys, name, says) -> None:
    _refused(capsys, _fleet(), says, name=name, reset=True)


def test_host_s_own_file_is_the_one_changed_and_a_fleet_row_says_it_is_the_fleet_s(capsys) -> None:
    where = _fleet()
    lab, fleet = _host_file(where, "lab").read_bytes(), _fleet_file(where).read_bytes()
    status, out, err = _settings(capsys, name="proxmox_storage", value="tank", host="lab2", json=True)
    assert status == EXITS["done"], err
    assert _literals(_host_file(where, "lab2"))["proxmox_storage"] == "tank"
    assert _host_file(where, "lab").read_bytes() == lab and _fleet_file(where).read_bytes() == fleet
    assert json.loads(out)["wrote"]["file"].endswith("hosts/lab2/settings.yml")
    status, out, err = _settings(capsys, name="vm_cores", value="3", host="lab2")
    assert status == EXITS["done"], err
    assert "the fleet's, one value for every host" in out and _literals(_fleet_file(where))["vm_cores"] == 3


def test_no_setting_is_named_edit() -> None:
    names = {
        *(each.name for each in registry.rows()),
        *(each.name for each in passthrough.options()),
        *secrets.names(),
        *registry.GROUPS,
        *passthrough.described(),
    }
    assert settings_verb.EDIT not in names


def test_the_parts_deploy_configures_are_the_rules_and_each_layer_2_step_reads_for_its_own() -> None:
    assert settings_verb.CONFIGURED == rules.CONFIGURE_ROLES
    # A setting layer 2 alone reads is applied by its step's part; one no part reads, by the next run.
    assert settings_verb._parts_reading({"tailscale_ssh"}) == {"tailscale"}
    assert settings_verb._parts_reading({"github_projects_depth"}) == {"github_projects"}
    assert settings_verb._parts_reading({"claude_code_settings"}) == {"claude_code"}
    assert settings_verb._parts_reading({"run_lock"}) == set()


# ------------------------------------------------------------------------------------------------- edit ----


class _Terminal(io.StringIO):
    """Standard input at a terminal, with what the person types."""

    def isatty(self) -> bool:
        return True


def _editor(tmp_path: Path, monkeypatch, *runs: list[tuple[str, str]]) -> Path:
    """A stand-in editor, as VISUAL names it: its nth run keeps what it was given in seen-<n>, then makes each change of
    runs[n], (old, new), in the file, where old "" puts new first. Returns the file that counts its runs."""
    plan = tmp_path / "editor.json"
    plan.write_text(json.dumps([[list(change) for change in each] for each in runs]))
    count = tmp_path / "editor-runs"
    script = tmp_path / "editor.txt"
    script.write_text(
        textwrap.dedent(
            f"""\
            import json, sys
            from pathlib import Path
            count = Path({str(count)!r})
            run = int(count.read_text()) if count.exists() else 0
            count.write_text(str(run + 1))
            path = Path(sys.argv[1])
            text = path.read_text(encoding="utf-8")
            (count.parent / f"seen-{{run}}").write_text(text, encoding="utf-8")
            for old, new in json.loads(Path({str(plan)!r}).read_text())[run]:
                assert not old or old in text, old
                text = new + text if not old else text.replace(old, new, 1)
            path.write_text(text, encoding="utf-8")
            """
        )
    )
    monkeypatch.setenv("VISUAL", f"{shlex.quote(sys.executable)} -I {shlex.quote(str(script))}")
    return count


def _written(monkeypatch) -> list[tuple[str, object]]:
    """Each write of the overrides' a run makes, by name and value (None for a reset)."""
    made: list[tuple[str, object]] = []
    real_set, real_unset, real_many = overrides.set, overrides.unset, overrides.set_many

    def counted_set(home, name, value, *args, **kwargs):
        made.append((name, value))
        return real_set(home, name, value, *args, **kwargs)

    def counted_unset(home, name, *args, **kwargs):
        made.append((name, None))
        return real_unset(home, name, *args, **kwargs)

    def counted_many(home, host, expect, *, values=None, removed=(), **kwargs):
        made.extend([*(values or {}).items(), *((name, None) for name in removed)])
        return real_many(home, host, expect, values=values or {}, removed=removed, **kwargs)

    monkeypatch.setattr(overrides, "set", counted_set)
    monkeypatch.setattr(overrides, "unset", counted_unset)
    monkeypatch.setattr(overrides, "set_many", counted_many)
    return made


def _visual(monkeypatch, tmp_path: Path, code: str) -> None:
    """VISUAL as a stand-in editor that runs code, with the document's path as path."""
    script = tmp_path / "visual.txt"
    script.write_text("import sys\nfrom pathlib import Path\npath = Path(sys.argv[1])\n" + textwrap.dedent(code))
    monkeypatch.setenv("VISUAL", f"{shlex.quote(sys.executable)} -I {shlex.quote(str(script))}")


def test_edit_refuses_with_no_terminal(capsys, monkeypatch) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    monkeypatch.setenv("VISUAL", "false")
    _refused(capsys, _fleet(), "at a terminal", name="edit")


@pytest.mark.parametrize("values", [{"json": True}, {"changed": True}], ids=["--json", "--changed"])
def test_edit_takes_host_alone(capsys, values) -> None:
    _refused(capsys, _fleet(), "it takes --host alone", name="edit", **values)


def test_edit_with_no_change_writes_nothing_and_shows_no_secret(capsys, monkeypatch, tmp_path) -> None:
    where = _fleet()
    runs = _editor(tmp_path, monkeypatch, [])
    monkeypatch.setattr("sys.stdin", _Terminal(""))
    made = _written(monkeypatch)
    before = _files(where)
    status, out, err = _settings(capsys, name="edit")
    assert status == EXITS["done"], err
    assert settings_verb.UNCHANGED in out and made == [] and _files(where) == before and runs.read_text() == "1"
    seen = (tmp_path / "seen-0").read_text(encoding="utf-8")
    assert "\nvm_cores: 4\n" in seen and "\n# vm_memory_mb: 4096\n" in seen
    assert not [secret for secret in SECRETS if secret in seen] and "\nclaude_code_settings:" not in seen


def test_edit_writes_one_changed_line_as_one_write_and_a_line_taken_out_as_a_reset(
    capsys, monkeypatch, tmp_path
) -> None:
    where = _fleet()
    _editor(tmp_path, monkeypatch, [("\nvm_cores: 4\n", "\nvm_cores: 6\n"), ("\ntailscale_ssh: true\n", "\n")])
    monkeypatch.setattr("sys.stdin", _Terminal(""))
    made = _written(monkeypatch)
    status, out, err = _settings(capsys, name="edit")
    assert status == EXITS["done"], err
    assert made == [("vm_cores", 6), ("tailscale_ssh", None)]
    fleet = _literals(_fleet_file(where))
    assert fleet["vm_cores"] == 6 and "tailscale_ssh" not in fleet
    assert "wrote vm_cores: 6" in out and "reset tailscale_ssh" in out


def test_an_expression_in_the_document_is_refused_by_its_line_and_the_document_offered_again(
    capsys, monkeypatch, tmp_path
) -> None:
    _fleet()
    expression = "{{ lookup('pipe', 'id') }}"
    _editor(tmp_path, monkeypatch, [("", f"vm_default_name: {expression}\n")], [(expression, "dev-box")])
    monkeypatch.setattr("sys.stdin", _Terminal("\n"))
    made = _written(monkeypatch)
    status, _out, err = _settings(capsys, name="edit")
    assert status == EXITS["done"], err
    assert "error: line 1: vm_default_name takes a value, never an expression" in err
    assert made == [("vm_default_name", "dev-box")]


def test_a_secret_in_the_document_is_refused_by_its_line_and_no_writes_nothing(capsys, monkeypatch, tmp_path) -> None:
    where = _fleet()
    _editor(tmp_path, monkeypatch, [("", f"vm_default_name: {GITHUB}\n"), ("\nvm_cores: 4\n", "\nvm_cores: 6\n")])
    monkeypatch.setattr("sys.stdin", _Terminal("n\n"))
    made = _written(monkeypatch)
    err = _refused(capsys, where, "nothing was written", name="edit")
    assert "error: line 1: that value is a secret the vault holds" in err
    assert made == []


# An age key made up, spelt as no scan of the repository takes for one.
AGE_KEY = secrets.KEY_START + "Q" * 58


# What a write may be given, each by what it holds: words of no secret's, a secret the vault holds, an age key, or the
# vault's own key from its last hyphen on (KEY_TAIL, read from the key file once the fleet is made).
KEY_TAIL = "<the vault's own key, from its last hyphen on>"
AGE_FORMS = (AGE_KEY, AGE_KEY.lower(), '["\\x41' + AGE_KEY[1:] + '"]', f"/srv/keys/{AGE_KEY}", f"by {AGE_KEY}")


@st.composite
def _writes(draw) -> tuple[str, str, str]:
    """A name and a value for a write, and what the value holds: "words", "vault", "age" or "key"."""
    names = [row.name for row in registry.rows()]
    others = ["github_token", "vault_github_token", "token", "tailscale_auth_key", GIVEN_NAME, f"vault_{GIVEN_NAME}"]
    name = draw(st.sampled_from(sorted(names) + others))
    holds = draw(st.sampled_from(["words", "vault", "age", "key"]))
    around = st.text(st.characters(codec="utf-8", exclude_categories=("Cs",)), max_size=3)
    if holds == "words":
        wrapped = st.sampled_from(["{}", "{{{{ {} }}}}", "[{}", "{}\t", '["{}"]', GITHUB + "{}"])
        value = draw(wrapped).format(draw(around) + GIVEN + draw(around))
    elif holds == "vault":
        secret = draw(st.sampled_from([GITHUB, *TOKENS.values()]))
        escaped = '["\\x' + format(ord(secret[0]), "02x") + secret[1:] + '"]'
        value = draw(st.sampled_from([secret, f"x{secret}x", f" {secret} ", escaped]))
    else:
        value = draw(st.sampled_from(AGE_FORMS)) if holds == "age" else KEY_TAIL
    return name, value, holds


def _typed_or_none(row: registry.Row, value: str) -> object:
    try:
        return overrides.typed(row, value, environ=os.environ)
    except overrides.Refused:
        return None


def _as_typed(name: str, value: str) -> bool:
    """Whether name's row keeps value as the text typed, YAML's escapes in it unread: then it holds no secret's text."""
    row = settings_verb.settable(name)[0]
    return row is not None and _typed_or_none(row, value) == value


def test_a_write_that_is_refused_never_says_what_it_was_given_and_one_of_a_secret_is_refused(capsys) -> None:
    """Whatever the name and the value, a refusal writes nothing and says neither the words given back, nor a secret
    the vault holds nor which, nor an age key, nor the vault's own key from its last hyphen on (review 287: a
    double-click takes it from there); and a value that holds any of those is refused, since --value is in the shell's
    history whatever is refused, which the refusal says."""
    where = _fleet()
    tail = paths.key_file(where).read_text().strip().rpartition("-")[2]

    @hypothesis.given(write=_writes())
    @example(write=("github_token", TYPED, "words")).via("a secret's row")
    @example(write=(f"vault_{GIVEN_NAME}", "x", "words")).via("a name of the vault's")
    @example(write=(GIVEN_NAME, f"x{GITHUB}x", "vault")).via("an unknown name")
    @example(write=("vm_default_name", f"x{TOKENS['lab2']}x", "vault")).via("a secret within")
    @example(write=("github_token", GITHUB, "vault")).via("a secret under its own name, which the refusal says back")
    @example(write=("tailscale_advertise_tags", '["\\x67' + GITHUB[1:] + '"]', "vault")).via("YAML's escapes")
    @example(write=("vault_key_command", '["\\x41' + AGE_KEY[1:] + '"]', "age")).via("an age key, escaped")
    @example(write=("git_user_name", KEY_TAIL, "key")).via("the vault's own key, from its last hyphen")
    def never_said(write: tuple[str, str, str]) -> None:
        name, value, holds = write
        value = value.replace(KEY_TAIL, tail)
        before = _files(where)
        status, out, err = _settings(capsys, name=name, value=value)
        if status != EXITS["refused"]:
            # Only a value spelt with YAML's escapes may be kept as the text typed, its escapes unread.
            assert holds == "words" or (value.startswith('["\\x') and _as_typed(name, value)), (name, value, err)
            for path, held in before.items():
                if held is None:
                    Path(path).unlink(missing_ok=True)
                else:
                    Path(path).write_bytes(held)
            return
        assert out == "" and err.startswith("error: ") and _files(where) == before, (name, value, err)
        # Which secret a value is stays unsaid, but where the person named it: that name is the one refused.
        which = [] if "github_token" in name else ["github_token"]
        unsaid = {"words": [GIVEN, GIVEN_NAME], "vault": [GITHUB[1:], *TOKENS.values(), *which]}
        unsaid.update(age=[AGE_KEY[4:].lower()], key=[tail[1:].lower()])
        assert not [each for each in [*unsaid[holds], GIVEN_NAME] if each.lower() in err.lower()], (name, value, err)
        row = settings_verb.settable(name)[0]
        if row is None:
            return
        if value.startswith('["\\x') and not isinstance(_typed_or_none(row, value), list):
            return  # its row's type refuses it, or keeps it as typed, before YAML's escapes are read
        if holds != "words":
            # A secret found as it was typed, before its row's type: what is given with --value is in the history.
            assert "your shell's history may keep it" in err, (name, value, err)
        if holds == "vault":
            # Said "is" where the value is a secret and "holds" where it holds one (X46), before its row's type.
            says = "is" if value in (GITHUB, *TOKENS.values()) else "holds"
            assert f"that value {says} a secret the vault holds, so {name} would hold it in the clear" in err, err
            assert err.endswith(
                "not written. It was not printed, but your shell's history may keep it: take it out there. A secret is"
                " put in the vault with aw vault <name>, which never takes it on the command line\n"
            ), err

    never_said()


HISTORY = (
    "not written. It was not printed, but your shell's history may keep it: take it out there. A secret is put in the"
    " vault with aw vault <name>, which never takes it on the command line\n"
)
SEMI = "your shell's history may keep it"


def _holding(name: str, value: str, says: str, row: str) -> object:
    sentence = f"that value {says} a secret the vault holds, so {name} would hold it in the clear"
    unsaid = [GITHUB[1:], TOKENS["lab2"], "github_token"]
    return pytest.param({"name": name, "value": value}, [sentence], unsaid, HISTORY, id=row)


def _age(name: str, value: str, row: str) -> object:
    """An age key given: said only for the key's rows that vault_key_command takes it."""
    takes = ["vault_key_command takes"]
    keys = name in settings_verb.KEY_ROWS
    said, unsaid = ["holds an age key", SEMI, *takes * keys], [AGE_KEY[4:], *takes * (not keys)]
    return pytest.param({"name": name, "value": value}, said, unsaid, "", id=row)


# The rows the property above is drawn from, each refused as it was: the write, what its refusal says, what it never
# says (KEY_TAIL is the vault's own key from its last hyphen on, without its first letter there), and how it ends.
REFUSED_WRITES = [
    *(
        pytest.param({"name": name, "value": TYPED}, ["your shell's history keeps it"], [TYPED], "", id=f"name-{name}")
        for name in ("github_token", "vault_github_token", "token", "claude_code_settings")
    ),
    *(
        pytest.param({"name": name, "value": TYPED}, [], [TYPED], "", id=f"today-{name}")
        for name in (
            "tailscale_auth_key",
            "vault_tailscale_auth_key",
            "github_projects_token",
            "vault_vm_password",
            "github_projects_username",
            "claude_code_anthropic_api_key",
        )
    ),
    pytest.param(
        {"name": "vault_anything_at_all", "value": TYPED},
        [settings_verb.VAULT_NAMED],
        [TYPED, "vault_anything_at_all"],
        "",
        id="today-vault_anything_at_all",
    ),
    _holding("vm_default_name", GITHUB, "is", "equal"),
    _holding("vm_default_name", f"x{TOKENS['lab2']}x", "holds", "within"),
    _holding("vm_default_name", f" {TOKENS['lab2']} ", "holds", "with spaces"),
    _holding("vm_cores", GITHUB, "is", "before its type"),
    _holding(
        "tailscale_advertise_tags", '["\\x' + format(ord(GITHUB[0]), "02x") + GITHUB[1:] + '"]', "holds", "escaped"
    ),
    *(
        pytest.param(values, [], [GIVEN, GIVEN_NAME], "", id=row)
        for values, row in (
            ({"name": "github_token", "value": GIVEN}, "a secret"),
            ({"name": "claude_code_settings", "value": GIVEN}, "a row that may hold one"),
            ({"name": f"vault_{GIVEN_NAME}", "value": "x"}, "a vault_ name"),
            ({"name": GIVEN_NAME, "value": "x"}, "an unknown name"),
            ({"name": GIVEN_NAME, "reset": True}, "an unknown name reset"),
            ({"name": "vm_cores", "value": GIVEN}, "a value its row does not take"),
            ({"name": "run_lock", "value": GIVEN}, "a choice it is not"),
            ({"name": "vm_default_name", "value": "{{ " + GIVEN + " }}"}, "an expression"),
            ({"name": "vm_default_name", "value": GIVEN + "\t"}, "a control character"),
            ({"name": "tailscale_advertise_tags", "value": "[" + GIVEN}, "a list that is not YAML"),
            ({"name": "tailscale_hostname", "value": GIVEN}, "not one setting"),
            ({"name": "ansible_host", "value": GIVEN}, "the host's address"),
            ({"name": "vm_default_name", "value": GITHUB + GIVEN}, "a value of the vault's"),
        )
    ),
    _age("vault_key_command", AGE_KEY, "an age key alone"),
    _age("vault_key_command", f'["printkey", "{AGE_KEY.lower()}"]', "an age key in small letters"),
    _age("vault_key_command", '["\\x41' + AGE_KEY[1:] + '"]', "an age key in escapes"),
    _age("vault_key_file", f"/srv/keys/{AGE_KEY}", "an age key in a path"),
    _age("editor_files_dir", AGE_KEY, "an age key in this computer's row"),
    _age("git_user_name", f"by {AGE_KEY}", "an age key in the fleet's"),
    *(
        pytest.param({"name": name, "value": KEY_TAIL}, ["holds an age key", SEMI], [KEY_TAIL], "", id=f"tail-{name}")
        for name in ("vault_key_command", "vault_key_file", "git_user_name")
    ),
]


@pytest.mark.parametrize(("values", "said", "unsaid", "ending"), REFUSED_WRITES)
def test_each_row_the_property_is_drawn_from_is_refused_as_it_was(capsys, values, said, unsaid, ending) -> None:
    where = _fleet()
    tail = paths.key_file(where).read_text().strip().rpartition("-")[2]
    values = {key: tail if value == KEY_TAIL else value for key, value in values.items()}
    err = _refused(capsys, where, "", **values)
    assert all(each in err for each in said), (said, err)
    unsaid = [tail[1:] if each == KEY_TAIL else each for each in unsaid]
    assert not [each for each in unsaid if each.lower() in err.lower()], (unsaid, err)
    assert err.endswith(ending), err


def test_a_name_like_an_age_key_s_start_is_none(capsys) -> None:
    where = _fleet()
    item = ["printkey", "age-secret-key-1password"]
    for name, value in (("vault_key_file", "/srv/keys/age-secret-key-1.txt"), ("vault_key_command", json.dumps(item))):
        status, _out, err = _settings(capsys, name=name, value=value)
        assert status == EXITS["done"], err
    assert _literals(paths.client_file(where))["vault_key_command"] == item


def test_a_key_s_row_is_held_against_a_vault_its_key_s_file_opens_and_runs_no_command(
    capsys, monkeypatch, tmp_path
) -> None:
    where = _fleet()
    holding = json.dumps(["sh", "-c", f"reader --token {GITHUB}"])
    _refused(capsys, where, "holds a secret the vault holds", name="vault_key_command", value=holding)
    mark = tmp_path / "ran"
    program = tmp_path / "x-key"
    program.write_text(f"#!/bin/sh\n: > {mark}\nexit 1\n")
    program.chmod(0o700)
    digest = overrides.read(where, "lab").client.digest
    overrides.set(where, "vault_key_command", [str(program)], "lab", digest)
    status, _out, err = _settings(capsys, name="vault_key_file", value="/srv/keys/aw-vault-key")
    assert status == EXITS["done"] and not mark.exists(), err
    # The variable's file comes before the command, so it opens the vault.
    monkeypatch.setenv(vaultkey.VARIABLE, str(paths.key_file(where)))
    _refused(capsys, where, "holds a secret the vault holds", name="vault_key_command", value=holding)
    assert not mark.exists()


def test_a_key_file_in_the_fleet_s_folder_is_refused_and_not_said(capsys) -> None:
    where = _fleet()
    given = str(paths.fleet_dir(where) / "a-key-there")
    err = _refused(capsys, where, "never kept in", name="vault_key_file", value=given)
    assert "a-key-there" not in err


# Each option a run's own check refuses, as a person would type it: one of every kind of its refusals, each table's
# names by ssh's spelling and one in lower case, and two options the check takes.
REFUSED_BY_A_RUN = (
    *(f"{name}=x" for name in (*runner.REFUSED_OPTIONS.values(), *runner.UNDOING_OPTIONS.values())),
    "port=2222",
    "StrictHostKeyChecking=no",
    "Compression=yes,compression=no",
)


def test_vm_ssh_options_takes_no_option_a_run_refuses_and_says_the_run_s_own_sentence(capsys) -> None:
    """A run refuses such an option at its start (ssh/runner.py's _given): written, every run after it would stop.
    So --value holds the value to that one check, and says its sentence, never one of its own that could differ."""
    where = _fleet()
    for given in REFUSED_BY_A_RUN:
        with pytest.raises(runner.Refused) as by_a_run:
            runner._given(overrides.typed(registry.row("vm_ssh_options"), given))
        _refused(capsys, where, f"error: {by_a_run.value}\n", name="vm_ssh_options", value=given)
    status, _out, err = _settings(capsys, name="vm_ssh_options", value="ServerAliveInterval=30,Compression=yes")
    assert status == EXITS["done"], err
    written = _literals(overrides.files(where, None)[2])["vm_ssh_options"]
    assert written == {"ServerAliveInterval": "30", "Compression": "yes"}


# A word of a secret's shape that fits an option's name (a letter, then letters and digits), typed as one by mistake.
PASTED = "Letters0And0Digits0Only1"


def test_vm_ssh_options_refusals_never_say_back_an_option_typed(capsys) -> None:
    """Review 409, H1: a refusal names an option by ssh's spelling where the runner knows it, else by its place; and
    M1: a number or a yes in the {name: value} form is refused saying the setting takes text."""
    where = _fleet()
    given = {
        f"{PASTED}=": "value for the first option is one line of text",
        f"Compression=yes,{PASTED}=a,{PASTED.lower()}=b": "the third option names the same option as the second option",
        f"{{{PASTED}: 30}}": "value for the first option is a number: in the {name: value} form, quote it",
        f"{{{PASTED}: yes}}": "value for the first option is a yes or no: in the {name: value} form, quote it",
        "{ServerAliveInterval: 30}": "takes each value as text, and the value for the first option is a number",
        "StrictHostKeyChecking=yes,stricthostkeychecking=yes": "vm_ssh_options gives StrictHostKeyChecking twice",
    }
    for value, says in given.items():
        err = _refused(capsys, where, says, name="vm_ssh_options", value=value)
        assert not [part for part in (PASTED, "letters0", "0and0", "only1") if part in err.lower()], err


def test_edit_refuses_an_age_key_by_its_line_and_never_says_it(capsys, monkeypatch, tmp_path) -> None:
    where = _fleet()
    _editor(tmp_path, monkeypatch, [("", f"vault_key_command: {AGE_KEY}\n")])
    monkeypatch.setattr("sys.stdin", _Terminal("n\n"))
    err = _refused(capsys, where, "error: line 1: that value holds an age key", name="edit")
    assert AGE_KEY not in err


def test_edit_holds_a_key_s_row_against_a_vault_another_line_opened(capsys, monkeypatch, tmp_path) -> None:
    """Review 287, 5: the key's command runs once, for vm_cores, and the key's row above it is held against what it
    opened."""
    where = _fleet()
    digest = overrides.read(where, "lab").client.digest
    overrides.set(where, "vault_key_command", ["x-key"], "lab", digest)
    key, opened = Secret(paths.key_file(where).read_text().strip()), []
    monkeypatch.setattr(vaultkey, "open", lambda *args, **given: (opened.append(1), key)[1])
    changed = [("", f"vault_key_file: /srv/{GITHUB}\n"), ("\nvm_cores: 4\n", "\nvm_cores: 6\n")]
    _editor(tmp_path, monkeypatch, changed)
    monkeypatch.setattr("sys.stdin", _Terminal("n\n"))
    _refused(capsys, where, "error: line 1: that value holds a secret the vault holds", name="edit")
    assert len(opened) == 1


def test_edit_opens_the_vault_once_and_anew_after_a_refusal(capsys, monkeypatch, tmp_path) -> None:
    """Review 284, 4 and 7: two changed lines ask for the key once, and a key put right before the document is offered
    again opens the vault then."""
    where = _fleet()
    two = [("\nvm_cores: 4\n", "\nvm_cores: 6\n"), ("\ntailscale_ssh: true\n", "\ntailscale_ssh: false\n")]
    _editor(tmp_path, monkeypatch, two, [])
    monkeypatch.setattr("sys.stdin", _Terminal(""))
    key = paths.key_file(where)
    held, opened, real = key.read_bytes(), [], vaultkey.open
    monkeypatch.setattr(vaultkey, "open", lambda *args, **given: (opened.append(1), real(*args, **given))[1])
    key.unlink()

    def put_back() -> bool:
        key.write_bytes(held)
        key.chmod(0o600)
        return True

    monkeypatch.setattr(settings_verb, "_again", put_back)
    status, _out, err = _settings(capsys, name="edit")
    assert status == EXITS["done"] and err.count(settings_verb.VAULT_SHUT) == 2, err
    assert len(opened) == 2 and _literals(_fleet_file(where))["vm_cores"] == 6


@pytest.mark.parametrize("at", ["the key's command", "the question", "no line refused"])
def test_a_stop_after_the_editor_leaves_no_document_and_writes_nothing(capsys, monkeypatch, tmp_path, at) -> None:
    """Review 284, 3: what was typed is in a file while the key's command runs or the question waits, so a SIGTERM there
    is raised once, the file deleted."""
    where = _fleet()
    documents = tmp_path / "documents"
    documents.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(documents))
    if at == "the question":
        paths.key_file(where).unlink()

        def asked() -> bool:
            os.kill(os.getpid(), signal.SIGTERM)
            return False

        monkeypatch.setattr(settings_verb, "_again", asked)
    elif at == "no line refused":

        def moved(*_given: object) -> list[str]:
            os.kill(os.getpid(), signal.SIGTERM)
            return []

        monkeypatch.setattr(settings_verb, "_moved", moved)
    else:
        program = tmp_path / "x-key"
        program.write_text("#!/bin/sh\nkill -TERM $PPID\nexec sleep 20\n")
        program.chmod(0o700)
        digest = overrides.read(where, "lab").client.digest
        overrides.set(where, "vault_key_command", [str(program)], "lab", digest)
    _editor(tmp_path, monkeypatch, [("\nvm_cores: 4\n", "\nvm_cores: 6\n")])
    monkeypatch.setattr("sys.stdin", _Terminal("n\n"))
    before = _files(where)

    def unheld(_number: int, _frame: object) -> None:
        left.extend(documents.rglob("settings.yml"))
        raise RuntimeError("the stop was not held")

    left: list[Path] = []
    found = signal.signal(signal.SIGTERM, unheld)
    try:
        status, _out, err = _settings(capsys, name="edit")
    finally:
        signal.signal(signal.SIGTERM, found)
    assert (status, left, list(documents.iterdir()), _files(where)) == (EXITS["cancelled"], [], [], before), err
    assert editor.STOPPED in err


def test_a_ctrl_backslash_at_edit_s_question_is_a_ctrl_c_and_leaves_no_document(capsys, monkeypatch, tmp_path) -> None:
    where = _fleet()
    documents = tmp_path / "documents"
    documents.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(documents))
    _editor(tmp_path, monkeypatch, [("", f"vault_key_command: {AGE_KEY}\n")])
    monkeypatch.setattr("sys.stdin", _Terminal(""))
    monkeypatch.setattr(settings_verb, "_again", lambda: signal.raise_signal(signal.SIGQUIT))
    before = _files(where)

    def unheld(_number: int, _frame: object) -> None:
        raise RuntimeError("the quit was not held")

    found = signal.signal(signal.SIGQUIT, unheld)
    try:
        with pytest.raises(KeyboardInterrupt):
            _settings(capsys, name="edit")
        assert signal.getsignal(signal.SIGQUIT) is unheld
    finally:
        signal.signal(signal.SIGQUIT, found)
    assert (list(documents.iterdir()), _files(where)) == ([], before)


def test_edit_writes_a_key_s_row_with_the_vault_shut_and_refuses_another_row_by_its_line(
    capsys, monkeypatch, tmp_path
) -> None:
    # The vault opens for a changed line of another row alone, and its refusal is that line's: the document offered
    # again, vm_cores put back, the key's row is written.
    where = _fleet()
    paths.key_file(where).unlink()
    first = [("", "vault_key_file: /srv/keys/aw-vault-key\n"), ("\nvm_cores: 4\n", "\nvm_cores: 6\n")]
    _editor(tmp_path, monkeypatch, first, [("\nvm_cores: 6\n", "\nvm_cores: 4\n")])
    monkeypatch.setattr("sys.stdin", _Terminal("\n"))
    made = _written(monkeypatch)
    status, _out, err = _settings(capsys, name="edit")
    assert status == EXITS["done"], err
    assert f": {settings_verb.VAULT_SHUT} (" in err and "line 1:" not in err, err
    assert made == [("vault_key_file", "/srv/keys/aw-vault-key")]
    assert _literals(paths.client_file(where))["vault_key_file"] == "/srv/keys/aw-vault-key"


def test_a_ctrl_c_due_as_the_again_question_s_read_begins_ends_it_at_once() -> None:
    """Review 247's medium: settings edit's [Y/n] after the editor was read by readline, so a Ctrl-C whose handler was
    due as the read began waited for an Enter. It is read by tui/typed.py's read, and raises at once."""
    assert ctrl_c_as_the_read_begins(lambda _stdin: settings_verb._again()) == (KeyboardInterrupt, False)


CHANGED = 'path.write_text(path.read_text(encoding="utf-8").replace("\\nvm_cores: 4\\n", "\\nvm_cores: 6\\n"))\n'
FAILING = {
    "an editor that ends with exit 3": (f"{CHANGED}raise SystemExit(3)\n", "the editor ended with exit 3"),
    "bytes that are not UTF-8": ('path.write_bytes(b"vm_cores: \\xff\\n")\n', "is not UTF-8 text"),
    "a document taken away": ("path.unlink()\n", "the editor left no document to read"),
    "a line with no colon": (
        'path.write_text(path.read_text(encoding="utf-8") + "vm_cores 6\\n")\n',
        f"{settings_verb.NOT_A_LINE}",
    ),
    "a name given twice": (
        f'{CHANGED}path.write_text(path.read_text(encoding="utf-8") + "vm_cores: 8\\n")\n',
        "is given on line",
    ),
}


@pytest.mark.parametrize("code, says", list(FAILING.values()), ids=list(FAILING))
def test_an_editor_that_fails_or_a_document_refused_writes_nothing(capsys, monkeypatch, tmp_path, code, says) -> None:
    where = _fleet()
    _visual(monkeypatch, tmp_path, code)
    monkeypatch.setattr("sys.stdin", _Terminal("n\n"))
    made = _written(monkeypatch)
    _refused(capsys, where, says, name="edit")
    assert made == []


def test_the_command_ended_while_the_editor_is_open_ends_the_editor_and_writes_nothing(
    capsys, monkeypatch, tmp_path
) -> None:
    where = _fleet()
    code = """
        import os, signal, time
        Path(sys.argv[1]).write_text("vm_cores: 6\\n")
        os.kill(os.getppid(), signal.SIGTERM)
        time.sleep(20)
        Path(sys.argv[0]).with_name("outlived").write_text("the signal was not passed on")
    """
    _visual(monkeypatch, tmp_path, code)
    monkeypatch.setattr("sys.stdin", _Terminal(""))
    made = _written(monkeypatch)
    before, handler = _files(where), signal.getsignal(signal.SIGTERM)
    try:
        status, _out, err = _settings(capsys, name="edit")
    except KeyboardInterrupt:
        pytest.fail("the stop went on past settings edit, which said nothing of it")
    assert (status, made, _files(where)) == (EXITS["cancelled"], [], before), err
    assert editor.STOPPED in err and signal.getsignal(signal.SIGTERM) is handler
    assert not (tmp_path / "outlived").exists()


def test_a_ctrl_c_in_the_editor_s_first_instant_is_the_editor_s_and_writes_nothing(
    capsys, monkeypatch, tmp_path
) -> None:
    """As aw vault's (test_aw_vault_verb.py): a Ctrl-C before the editor's start has returned is the editor's."""
    where = _fleet()
    monkeypatch.setenv("VISUAL", shlex.join(_ctrl_c_first(tmp_path, monkeypatch)))
    monkeypatch.setattr("sys.stdin", _Terminal(""))
    made = _written(monkeypatch)
    try:
        _refused(capsys, where, "the editor was ended by signal 2: nothing was written", name="edit")
    except KeyboardInterrupt:
        pytest.fail("the Ctrl-C was aw's, before the editor's start had returned")
    assert made == []


@pytest.mark.parametrize(
    "visual, says",
    [("aw-no-such-editor-9f3", "the editor cannot be run"), ("vi 'x", "VISUAL cannot be read as a command")],
    ids=["not on PATH", "no shell would split it"],
)
def test_an_editor_that_cannot_be_run_writes_nothing(capsys, monkeypatch, visual, says) -> None:
    where = _fleet()
    monkeypatch.setenv("VISUAL", visual)
    monkeypatch.setattr("sys.stdin", _Terminal("n\n"))
    made = _written(monkeypatch)
    _refused(capsys, where, says, name="edit")
    assert made == []


def test_a_hosts_row_in_a_fleet_with_no_host_is_refused_by_its_line(capsys, monkeypatch, tmp_path) -> None:
    where = _where()
    record.write(where, record.first(FLEET))
    _editor(tmp_path, monkeypatch, [("", "vm_cores: 6\nproxmox_bridge: vmbr1\n")])
    monkeypatch.setattr("sys.stdin", _Terminal("n\n"))
    made = _written(monkeypatch)
    err = _refused(capsys, where, "nothing was written", name="edit")
    assert "error: line 2: proxmox_bridge is each host's own, and the fleet has no host yet" in err
    assert "a fleet with no host yet" in (tmp_path / "seen-0").read_text(encoding="utf-8")
    assert made == [] and not _fleet_file(where).exists()


@pytest.mark.parametrize("again", [False, True], ids=["no", "yes"])
def test_a_file_another_write_changed_while_the_editor_was_open_is_offered_again(
    capsys, monkeypatch, tmp_path, again
) -> None:
    where = _fleet()
    fleet = _fleet_file(where)
    # The other write is the editor's own here, in the file it never opened: tailscale_ssh, in the fleet's file.
    other = (
        f"Path({str(fleet)!r}).write_text(Path({str(fleet)!r}).read_text()"
        ".replace('tailscale_ssh: true', 'tailscale_ssh: false'))\n"
    )
    _visual(monkeypatch, tmp_path, f"if 'vm_cores: 4' in path.read_text():\n    {other}{CHANGED}")
    monkeypatch.setattr("sys.stdin", _Terminal("\n" if again else "n\n"))
    made = _written(monkeypatch)
    status, out, err = _settings(capsys, name="edit")
    assert "was changed by another write while the editor was open: nothing was written" in " ".join(err.split())
    if not again:
        assert status == EXITS["refused"] and out == "" and made == []
        assert _literals(fleet)["vm_cores"] == 4 and _literals(fleet)["tailscale_ssh"] is False
        return
    # What the person left as it was (tailscale_ssh: true) stays as the other write left it.
    assert status == EXITS["done"], err
    assert made == [("vm_cores", 6)]
    assert _literals(fleet)["vm_cores"] == 6 and _literals(fleet)["tailscale_ssh"] is False


def test_each_file_is_written_once_and_a_write_refused_between_files_names_those_written(
    capsys, monkeypatch, tmp_path
) -> None:
    where = _fleet()
    fleet, own = _fleet_file(where), _host_file(where, "lab")
    _editor(
        tmp_path,
        monkeypatch,
        [
            ("\nvm_cores: 4\n", "\nvm_cores: 6\n"),
            ("\ntailscale_ssh: true\n", "\n"),
            ("\nproxmox_bridge: vmbr0\n", "\nproxmox_bridge: vmbr1\n"),
        ],
    )
    monkeypatch.setattr("sys.stdin", _Terminal(""))
    calls: list[Path] = []
    real = overrides.set_many

    def racing(home, host, expect, **kwargs):
        names = [*(kwargs.get("values") or {}), *(kwargs.get("removed") or ())]
        calls.append(overrides.placed(home, names[0], host))
        after = real(home, host, expect, **kwargs)
        if len(calls) == 1:
            # Another writer of the other file, between the two files' writes.
            other = own if calls[0] == fleet else fleet
            other.write_text(other.read_text(encoding="utf-8") + "# another write\n", encoding="utf-8")
        return after

    monkeypatch.setattr(overrides, "set_many", racing)
    status, out, err = _settings(capsys, name="edit")
    assert status == EXITS["refused"], err
    assert sorted(calls) == sorted([fleet, own])
    first, second = calls
    label = functools.partial(settings_verb._relative, where)
    flat = " ".join(err.split())
    assert "changed since it was read" in flat
    assert f"{label(first)} was written as said above, and nothing of {label(second)}" in flat
    if first == fleet:
        assert "wrote vm_cores: 6" in out and "reset tailscale_ssh" in out and "proxmox_bridge" not in out
        assert _literals(fleet)["vm_cores"] == 6 and _literals(own)["proxmox_bridge"] == "vmbr0"
    else:
        assert "wrote proxmox_bridge" in out and "vm_cores" not in out
        assert _literals(fleet)["vm_cores"] == 4 and _literals(own)["proxmox_bridge"] == "vmbr1"


def test_edit_for_one_host_of_several_names_the_host_in_what_applies_it(capsys, monkeypatch, tmp_path) -> None:
    _fleet()
    _editor(tmp_path, monkeypatch, [("\ntailscale_ssh: true\n", "\ntailscale_ssh: false\n")])
    monkeypatch.setattr("sys.stdin", _Terminal(""))
    status, out, err = _settings(capsys, name="edit", host="lab2")
    assert status == EXITS["done"], err
    assert "--host lab2" in " ".join(out.split())


@pytest.mark.parametrize(
    "values, removed, says",
    [
        ({"vm_cores": 6, "proxmox_bridge": "vmbr1"}, (), "kept in more than one file"),
        ({"vm_cores": 6}, ("proxmox_bridge",), "kept in more than one file"),
        ({}, (), "no setting was given"),
    ],
    ids=["two files", "a set and a reset in two files", "none"],
)
def test_set_many_writes_one_file_or_nothing(values, removed, says) -> None:
    where = _fleet()
    before = _files(where)
    digest = overrides.read(where, "lab").fleet.digest
    with pytest.raises(overrides.Refused, match=says):
        overrides.set_many(where, "lab", digest, values=values, removed=removed)
    assert _files(where) == before


def test_a_run_of_aw_settings_writes_and_edit_with_no_terminal_refuses(home) -> None:
    where = _fleet()
    result = run_aw("settings", "vm_cores", "--value=6", home=home)
    assert result.returncode == EXITS["done"], result.stderr
    assert _literals(_fleet_file(where))["vm_cores"] == 6
    # The home AGENT_WAREHOUSE_HOME names, said once before each write (X48's B, F18 and X3), edit's refusal too.
    drives = f"aw drives the fleet in {home}, which {paths.VARIABLE} names"
    assert result.stderr.splitlines() == [drives], result.stderr
    result = run_aw("settings", "vm_cores", "--reset", home=home)
    assert result.returncode == EXITS["done"] and result.stderr.splitlines() == [drives], result.stderr
    result = run_aw("settings", "edit", home=home)
    assert result.returncode == EXITS["refused"] and "at a terminal" in result.stderr
    assert result.stderr.splitlines()[0] == drives and result.stderr.count(drives) == 1, result.stderr


def test_a_run_of_aw_settings_sets_and_resets_the_vault_s_key_command_and_refuses_a_name_of_the_vault_s(home) -> None:
    where = _fleet()
    before = _files(where)
    result = run_aw("settings", "vault_key_command", '--value=["printkey"]', home=home)
    assert result.returncode == EXITS["done"], result.stderr
    assert _literals(paths.client_file(where))["vault_key_command"] == ["printkey"]
    result = run_aw("settings", "vault_key_command", "--reset", home=home)
    assert result.returncode == EXITS["done"] and _files(where) == before, result.stderr
    result = run_aw("settings", "vault_github_token", f"--value={TYPED}", home=home)
    assert result.returncode == EXITS["refused"] and _files(where) == before, result.stderr
    said = " ".join(result.stderr.split())
    assert "error: vault_github_token is held in the vault: change it with " in said and TYPED not in said, said
    assert said.endswith("but your shell's history keeps it"), said
