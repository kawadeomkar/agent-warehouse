"""What a golden image carries (lib/claude_vm/guest/image.py; docs/architecture/engine/10-guest.md §16.10).

An image is declared once: build_steps names what runs against a build machine - the system play under the tag image,
which imports the image entries of common and dev_tools and nothing else, then layer 2's Claude Code install - and
generalize makes the machine one of no one by today's scrub (playbooks/tasks/golden_generalize.yml), run as a play of
its own through layer1.run. The key an image is selected by hashes what those steps run: the files the parts' image
entries reach, the scrub, the generalise play and what it imports, the system play's image mode, every layer-2 step's
source, and the options the steps are given. Two builds of the same settings give one key, and a changed option, play
or install step another; no file of today's claude_code role is read, since no step of an image runs one.

test_golden.py's holds are carried for the new steps (that test stays as it is, over the real roles): the image entries
the play runs pass its guard (no machine's name, no vault name, no no_log option, no lookup but a file of the role's
own); the install step reads only its image options and how this computer fetches the release's documents, never the
machine's name or a secret's row; a secret among the image options refuses the key. The image mode is listed by
ansible-playbook itself (--list-tasks), never run here; the generalise play is never run here either, over any
connection, since it deletes the host keys and every login of the machine it runs on: its run is the system scenario's,
in a container (molecule/system/, its verify).
"""

from __future__ import annotations

import ast
import asyncio
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
import test_golden
import yaml
from aw_kit import searched_for
from aw_machine import machine, target
from harness import REPO

from claude_vm import golden
from claude_vm.fleet import overrides, paths, registry
from claude_vm.fleet.overrides import Value
from claude_vm.guest import events, image, layer1, system, wiring
from claude_vm.guest import variables as play_variables
from claude_vm.guest.layer2 import claude_install
from claude_vm.runs import job as jobs
from claude_vm.runs import rundir
from claude_vm.secret import Secret

THIS_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIF7ImageTestKeyDoNotUse00000000000000000000 person@computer"
CHECK = "Refuse a connection that is not the one the engine wrote"
# What the install step reads that is no image option: how this computer reads the release's documents, which
# Anthropic's signature holds, never what is installed.
FETCH = {"tls_ca_file", "network_proxy"}


@pytest.fixture
def where(home) -> paths.Home:
    """The fleet's home of this test, with this computer's key in the test's own HOME (vm_ssh_public_keys' default)."""
    (home / ".ssh").mkdir(parents=True, exist_ok=True)
    (home / ".ssh" / "id_ed25519.pub").write_text(THIS_KEY + "\n")
    return paths.home(REPO)


def _settings(where: paths.Home, *run: str) -> dict[str, Value]:
    return overrides.resolve(where, None, overrides.run_values(run, secrets=()))


@pytest.fixture
def made(where) -> jobs.Job:
    """A job of this process's own with its run's directory; both gone after."""
    job = jobs.create(paths.jobs_dir(where), "deploy", "deploy alpha", "pve", ["alpha"], {"kind": "terminal"}, True)
    rundir.make(job)
    yield job
    rundir.remove(job)
    jobs.drop(job)


def _listed(tmp_path: Path, play: Path, *tags: str) -> list[str]:
    """What ansible-playbook itself lists of play under tags, with the engine's configuration and an inventory of one
    machine as layer 1 writes them: each task's line, nothing run and nothing reached."""
    alpha = machine(tmp_path / "machines", "alpha")
    config, inventory = tmp_path / "layer1.cfg", tmp_path / "inventory.yml"
    config.write_text(layer1.configuration_text(tmp_path))
    (tmp_path / layer1.NONE).mkdir()
    inventory.write_text(json.dumps(layer1.inventory_document(target(alpha), "alpha")))
    asked = ["--tags", ",".join(tags)] if tags else []
    listed = subprocess.run(
        [str(layer1.program()), "-i", str(inventory), "--list-tasks", *asked, str(play)],
        env={
            "PATH": os.environ["PATH"],
            "HOME": os.environ["HOME"],
            layer1.CONFIG_VARIABLE: str(config),
            "LANG": "C.UTF-8",
        },
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert listed.returncode == 0, listed.stderr
    return [line.strip().split("\tTAGS:")[0] for line in listed.stdout.splitlines() if "\tTAGS:" in line]


def _roles(tasks: list[str]) -> set[str]:
    """The roles of the listed tasks, but each role's check of its arguments, which Ansible runs under every tag."""
    return {
        line.split(" : ", 1)[0]
        for line in tasks
        if " : " in line and not line.split(" : ", 1)[1].startswith("Validating arguments against arg spec")
    }


# ------------------------------------------------------------------------------------------------- the steps ----


def test_an_image_is_the_image_entries_of_common_and_dev_tools_then_claude_code_s_install() -> None:
    steps = image.build_steps()
    assert (steps.play, steps.tags, steps.parts) == (system.PLAY, ("image",), ("common", "dev_tools"))
    [install] = steps.layer2
    assert isinstance(install, claude_install.ClaudeInstall) and install.name == "claude-install"
    # The roles a golden carries, each once: two by layer 1's image entries, Claude Code by layer 2's step alone.
    assert {*steps.parts, *(step.part for step in steps.layer2)} == set(golden.BAKED) == set(image.BAKED)
    assert not {*steps.parts} & {"vscode_server", "tailscale", "github_projects"}
    assert set(steps.parts) <= set(system.PARTS)


def test_the_play_s_image_mode_imports_the_image_entry_of_each_part_and_nothing_else() -> None:
    (play,) = yaml.safe_load(system.PLAY.read_text())
    imaged = [task for task in play["tasks"] if "image" in task.get("tags", [])]
    assert imaged == [
        {
            "name": f"Put {named} part of an image on the machine",
            "ansible.builtin.import_role": {"name": part, "tasks_from": "image"},
            "tags": ["image", "never"],
        }
        for part, named in zip(image.PARTS, ("common's", "dev_tools'"), strict=True)
    ]
    # Nothing else of the play is tagged image: the opening tasks run under it as under any tag (always).
    assert not [task for task in play["pre_tasks"] if "image" in task.get("tags", [])]
    assert not [entry for entry in play["roles"] if "image" in entry.get("tags", [])]


def test_under_the_tag_image_the_play_runs_the_opening_tasks_then_the_image_entries_alone(tmp_path) -> None:
    tasks = _listed(tmp_path, system.PLAY, image.TAG)
    assert _roles(tasks) == set(image.PARTS), tasks
    assert "common : image | Configure apt, and bring the packages up to date" in tasks, tasks
    assert "dev_tools : image | Install the toolchain" in tasks, tasks
    assert CHECK in tasks and "Wait until Ansible can run on the VM" in tasks, tasks
    assert not [line for line in tasks if line.startswith(("claude_code : ", "github_projects : "))], tasks


@pytest.mark.parametrize("tags", [(), ("common",), ("dev_tools",), ("tailscale",)])
def test_a_converge_runs_no_image_entry(tmp_path, tags) -> None:
    tasks = _listed(tmp_path, system.PLAY, *tags)
    assert not [line for line in tasks if " : image | " in line], tasks


def test_the_generalise_play_is_today_s_scrub_as_it_stands_after_root_s_temporary_directory(tmp_path) -> None:
    (play,) = yaml.safe_load(image.GENERALIZE.read_text())
    assert (play["hosts"], play["become"], play["gather_facts"]) == ("all", True, False)
    imported = [task["ansible.builtin.import_tasks"] for task in play["tasks"]]
    assert imported == ["tasks/remote_tmp.yml", "tasks/golden_generalize.yml"]
    # The scrub the digest reads is the one the play runs, and the play loads with the engine's own configuration.
    assert (REPO / golden.SCRUB[0]).resolve() == (image.GENERALIZE.parent / imported[1]).resolve()
    tasks = _listed(tmp_path, image.GENERALIZE)
    shown = [line for line in tasks if line.startswith(("golden_generalize | ", "golden_identity | "))]
    assert shown == list(_named(REPO / golden.SCRUB[0])), tasks
    names = {"vm_user", "claude_vm_golden_container", "claude_vm_golden_build_uuid"}
    assert layer1.PLAY_NAMES[image.GENERALIZE] == image.GENERALIZE_NAMES == names


def _named(path: Path):
    """The name of each task of a tasks file, each import_tasks' file's own in its place, as --list-tasks shows them."""
    for task in golden.tasks(yaml.safe_load(path.read_text())):
        if "ansible.builtin.import_tasks" in task:
            yield from _named(path.parent / task["ansible.builtin.import_tasks"])
        else:
            yield task["name"]


# -------------------------------------------------------------------------------- test_golden.py's holds, carried ----


@pytest.mark.parametrize("part", image.PARTS)
def test_an_image_entry_the_play_runs_reads_only_its_options_and_the_os_facts(part) -> None:
    assert test_golden._guard(part) == []


def _install_reads() -> tuple[set[str], set[str]]:
    """The settings Claude Code's install step reads by name, and what of its context it reads, from its source."""
    tree = ast.parse(Path(claude_install.__file__).read_text())
    named = {
        node.args[1].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and getattr(node.func, "attr", None) == "_setting"
        and len(node.args) == 2
        and isinstance(node.args[1], ast.Constant)
    }
    read = {
        node.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "ctx"
    }
    return named, read


def test_the_install_step_reads_its_image_options_and_how_this_computer_fetches_and_nothing_of_one_machine() -> None:
    named, read = _install_reads()
    options = set(image.option_names("claude_code"))
    assert named == (options - set(image.SOURCES["claude_code"])) | FETCH, named
    assert set(claude_install.OPTIONS) | set(claude_install.ROWS) == named
    # It runs as the route's account, vm_user, which the key holds as claude_code_user; never the machine's key or job.
    assert image.SOURCES["claude_code"] == {"claude_code_user": "vm_user"}
    assert read <= {"run", "env", "settings", "emit"}, read
    rows = {row.name: row for row in registry.rows()}
    assert not [name for name in named | {"vm_user"} if name in rows and rows[name].secret]
    specs = yaml.safe_load((REPO / "roles" / "claude_code" / "meta" / "argument_specs.yml").read_text())
    entry = specs["argument_specs"]["image_options"]["options"]
    assert not [name for name, spec in entry.items() if name in named and spec.get("no_log")]


# ------------------------------------------------------------------------------------- the options and the key ----


def test_the_options_are_each_baked_role_s_image_options_as_the_steps_are_given_them(where) -> None:
    settings = _settings(where)
    made = image.options(settings)
    assert list(made) == list(golden.BAKED)
    for role in golden.BAKED:
        assert set(made[role]) == set(image.option_names(role)), role
    assert made["claude_code"]["claude_code_user"] == settings["vm_user"].value == made["common"]["common_user"]
    assert made["claude_code"]["claude_code_version"] == settings["claude_code_version"].value
    # The options' names are the role's image_options entry's, which test_golden.py holds to what its image reaches;
    # Claude Code's install is layer 2's, which the test above holds to them.
    for role in image.PARTS:
        (task,) = yaml.safe_load((REPO / "roles" / role / "tasks" / "image_options.yml").read_text())
        assert set(task["ansible.builtin.set_fact"][f"{role}_image_options"]) == set(image.option_names(role))


def test_the_image_s_variables_hold_no_machine_s_name(where, made) -> None:
    written = image.variables(rundir.path_for(made, "image.json"), _settings(where), secrets=())
    assert play_variables.held(written, layer1.PLAY_NAMES[system.PLAY]) == written
    document = json.loads(written.read_text())
    machine_made = {
        name for role in image.PARTS for name, source in wiring.TABLE[role].items() if source.kind == wiring.MACHINE
    }
    assert machine_made == {"common_hostname"}
    assert not machine_made & set(document)
    assert image.UNNAMED not in json.dumps(document)
    assert not set(document) & {name for role in ("vscode_server", "tailscale") for name in wiring.TABLE[role]}
    # An image's part installs no helper, so none is written beside its variables (card F9).
    assert system.HELPER not in document and not written.with_suffix(".helper").exists()


def test_an_image_builds_with_passwordless_sudo_off_and_holds_nothing_of_the_password(where, made) -> None:
    """No image step reads common_user_passwordless_sudo (roles/common/tasks/image.yml leaves sudo to configure), so an
    image is built with it false, whatever the vault holds, and each VM's configure serves it from vm_password; refusing
    it kept nothing out of an image (review 137, F24.md 2, the coordinator's ruling of 2026-11-30)."""
    password = Secret("f24-made-up-vm-password")
    off, on = _settings(where, "common_user_passwordless_sudo=false"), _settings(where)
    written = image.variables(rundir.path_for(made, "image.json"), off, secrets=(password,))
    document = json.loads(written.read_text())
    assert not {system.PASSWORDLESS, "common_user_password", "ansible_become_password"} & set(document)
    assert searched_for([password], written) == []
    assert image.key(off, secrets=(password,)) == image.key(on, secrets=(password,))
    assert "sudo.yml" not in {path.name for path in image.files()}


def test_two_builds_of_the_same_settings_give_the_same_key(where) -> None:
    first, second = image.key(_settings(where)), image.key(_settings(where))
    assert first == second
    assert len(first) == 64 and set(first) <= set("0123456789abcdef")
    # The key golden_key takes: a toolchain digest's form.
    assert golden.golden_key(1, "base", first)


@pytest.mark.parametrize(
    "given",
    [
        "vm_user=someone",
        "claude_code_version=2.1.311",
        "dev_tools_install_rust=true",
        "common_timezone=Europe/Paris",
    ],
)
def test_a_changed_option_gives_another_key(where, given) -> None:
    assert image.key(_settings(where, given)) != image.key(_settings(where))


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("claude_code_install_method", "npm"),
        ("claude_code_download_url", "https://mirror.example.com/claude-code-releases"),
    ],
)
def test_how_claude_code_is_installed_is_in_the_key(where, name, value) -> None:
    given = _settings(where, f"{name}={value}")
    assert image.options(given)["claude_code"][name] == value
    assert image.key(given) != image.key(_settings(where))


@pytest.mark.parametrize(
    "given",
    [
        "common_timezone=Etc/UTC",
        "common_apt_upgrade=true",
        "dev_tools_rust_toolchain=stable",
        "claude_code_install_method=native",
        "claude_code_download_url=https://downloads.claude.ai/claude-code-releases",
    ],
)
def test_an_option_set_to_its_default_is_the_image_left_alone_and_its_key(where, given) -> None:
    assert image.options(_settings(where, given)) == image.options(_settings(where))
    assert image.key(_settings(where, given)) == image.key(_settings(where))


def test_each_option_the_settings_leave_unset_takes_a_default_of_its_role_s_that_is_no_template(where) -> None:
    document = image._document(_settings(where))
    for role in image.PARTS:
        unset = [name for name in image.option_names(role) if name not in document]
        given = image.defaults(role)
        assert unset and set(unset) <= set(given), role
        assert not [name for name in unset if "{{" in json.dumps(given[name])], role


def test_a_setting_no_image_step_reads_leaves_the_key(where) -> None:
    assert image.key(_settings(where, "vscode_remote=false")) == image.key(_settings(where))


def _copy(tmp_path: Path) -> Path:
    """A copy of what the key reads, to change one file of: no file of claude_code's role but its argument specs,
    so the key is made with today's install files gone, as K28 deletes them."""
    specs = [REPO / "roles" / role / "meta" / "argument_specs.yml" for role in golden.BAKED]
    for path in [*image.files(), *specs, system.PLAY]:
        copied = tmp_path / path.relative_to(REPO)
        copied.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(path, copied)
    return tmp_path


def test_the_key_reads_the_files_the_image_s_steps_run_and_none_of_today_s_install() -> None:
    held = image.files()
    plays = REPO / "playbooks"
    run = {image.GENERALIZE, plays / "tasks" / "remote_tmp.yml", REPO / golden.SCRUB[0], *image.sources()}
    assert run <= set(held)
    assert {path for part in image.PARTS for path in golden.reached(part)} <= set(held)
    # Claude Code is layer 2's: no file of today's role is run by an image's step, and the play's converge is no step.
    assert not [path for path in held if path.is_relative_to(REPO / "roles" / "claude_code")]
    assert system.PLAY not in held
    mode = image.image_mode()
    assert set(mode) == {"vars", "pre_tasks", "tasks"}
    assert [task["ansible.builtin.import_role"]["name"] for task in mode["tasks"]] == list(image.PARTS)


def _changed(path: Path, before: str, after: str) -> None:
    text = path.read_text()
    assert text.count(before) == 1, before
    path.write_text(text.replace(before, after))


@pytest.mark.parametrize(
    ("changed", "before", "after"),
    [
        ("playbooks/generalize.yml", "  tasks:\n", "  tasks:\n    - ansible.builtin.ping:\n"),
        ("playbooks/tasks/remote_tmp.yml", "\n", "\n\n"),
        ("playbooks/system.yml", "      tags: [image, never]\n", "      tags: [image, never]\n      when: true\n"),
        ("playbooks/system.yml", "  pre_tasks:\n", "  pre_tasks:\n    - ansible.builtin.ping:\n      tags: [always]\n"),
    ],
    ids=["the generalise play", "root's temporary directory", "an image import", "an opening task"],
)
def test_a_changed_play_an_image_runs_gives_another_key(where, tmp_path, changed, before, after) -> None:
    settings = _settings(where)
    repo = _copy(tmp_path / "repo")
    before_key = image.key(settings, repo=repo)
    text = (repo / changed).read_text()
    (repo / changed).write_text(text.replace(before, after, 1))
    assert (repo / changed).read_text() != text
    assert image.key(settings, repo=repo) != before_key


def test_a_change_to_the_play_s_converge_alone_leaves_the_key(where, tmp_path) -> None:
    settings = _settings(where)
    repo = _copy(tmp_path / "repo")
    before = image.key(settings, repo=repo)
    play = repo / "playbooks" / "system.yml"
    _changed(play, "      tags: [vscode_server]\n", "      tags: [vscode_server, editors]\n")
    assert image.key(settings, repo=repo) == before


def test_a_changed_install_step_gives_another_key_and_a_file_no_step_reads_does_not(where, tmp_path) -> None:
    settings = _settings(where)
    repo = _copy(tmp_path / "repo")
    before = image.key(settings, repo=repo)
    assert before == image.key(settings)
    assert image.sources(repo) == (repo / "lib" / "claude_vm" / "guest" / "layer2" / "claude_install.py",)
    unread = repo / "roles" / "claude_code" / "tasks" / "install.yml"
    unread.parent.mkdir(parents=True, exist_ok=True)
    unread.write_text("---\n[]\n")
    assert image.key(settings, repo=repo) == before
    step = image.sources(repo)[0]
    step.write_text(step.read_text() + "\n")
    assert image.key(settings, repo=repo) != before


def test_a_secret_among_the_image_options_refuses_the_key_by_the_option_s_name(where) -> None:
    secret = "pkg-s3cret-vault-value"
    settings = {**_settings(where), "vm_extra_packages": Value("vm_extra_packages", ["vim", secret], "fleet")}
    with pytest.raises(image.Refused, match=r"^common\.common_extra_packages holds a secret") as refused:
        image.key(settings, secrets=[Secret(secret[4:])])
    assert secret[4:] not in str(refused.value)
    # An empty secret strikes nothing, and a secret of no option leaves the key.
    assert image.key(settings, secrets=[Secret(""), Secret("no-option-holds-this")]) == image.key(settings)
    with pytest.raises(TypeError):
        image.key(settings, secrets=[secret])


# --------------------------------------------------------------------------------------------- the generalise ----


def _generalised(
    monkeypatch, made, tmp_path, ended: layer1.Ended, heard: tuple[dict, ...] = (), **given
) -> tuple[layer1.Ended, list[dict]]:
    """generalize on a stand-in machine with layer1.run standing in, never the play itself: what it handed the run,
    each variable unwrapped of its mark, and the account it was given beside them. heard: the callback's events the
    stand-in hands the job as layer 1's reader does, of this machine or of another the job runs on."""
    alpha = machine(tmp_path / "machines", "alpha")
    runs: list[dict] = []

    async def run(job, at, play, variables_file=None, **kwargs):
        written = json.loads(Path(variables_file).read_text())
        runs.append({"play": play, "variables": _unwrapped(written), "account": at.account, **kwargs})
        readers = {at.identity: events.Heard(job, at.identity, "alpha", job.redacted)}
        for event in heard:
            about = event.get("machine", at.identity)
            reader = readers.setdefault(about, events.Heard(job, about, "beta", job.redacted))
            reader.hand(json.dumps({key: value for key, value in event.items() if key != "machine"}))
        return ended

    monkeypatch.setattr(layer1, "run", run)
    at = target(alpha)
    if not given.get("container"):
        given.setdefault("uuid", "0b5f5bbc-4a1f-4c1e-9d6b-6f1c2d3e4f50")
    done = asyncio.run(image.generalize(made, at, name="alpha", host_flag="", env={"PATH": "/bin"}, **given))
    return done, runs


def _ended(status: int = 0, failed: int = 0, unreachable: int = 0, recap: bool = True) -> layer1.Ended:
    return layer1.Ended(status, "PLAY RECAP\nalpha : ok=9\n", events.Counts(failed, unreachable, 9, recap))


def _unwrapped(document: dict) -> dict:
    """The variables file's document, each string out of its unsafe mark."""
    return {name: value["__ansible_unsafe"] if isinstance(value, dict) else value for name, value in document.items()}


def test_the_generalise_play_scrubs_the_account_s_home_through_layer_1(monkeypatch, made, tmp_path) -> None:
    uuid = "0b5f5bbc-4a1f-4c1e-9d6b-6f1c2d3e4f50"
    ended, [ran] = _generalised(monkeypatch, made, tmp_path, _ended(), uuid=uuid)
    assert ended.status == 0 and ran["play"] == image.GENERALIZE
    # The machine's SMBIOS UUID, which the scrub holds it to before each deletion (tasks/golden_identity.yml).
    assert ran["variables"] == {"vm_user": ran["account"], "claude_vm_golden_build_uuid": uuid}
    assert ran["name"] == "alpha" and "test_connection" not in ran and "test_collections" not in ran


def test_a_container_is_told_the_scrub_by_its_switch(monkeypatch, made, tmp_path) -> None:
    _, [ran] = _generalised(monkeypatch, made, tmp_path, _ended(), container=True)
    assert set(ran["variables"]) == {"vm_user", "claude_vm_golden_container"}
    assert ran["variables"]["claude_vm_golden_container"] is True


def test_an_empty_uuid_is_refused_and_never_made_the_container_s_switch(monkeypatch, made, tmp_path) -> None:
    # The switch lets every command of the scrub past: an identity unknown must stop it, never turn its check off.
    with pytest.raises(ValueError, match="no SMBIOS UUID"):
        _generalised(monkeypatch, made, tmp_path, _ended(), uuid="")


@pytest.mark.parametrize(
    "ended",
    [_ended(status=2, failed=1), _ended(status=4, unreachable=1), _ended(failed=1), _ended(recap=False)],
    ids=["failed", "unreachable", "a failure counted", "no recap"],
)
def test_a_generalise_that_did_not_run_whole_fails(monkeypatch, made, tmp_path, ended) -> None:
    with pytest.raises(image.Failed, match=r"^generalising alpha failed \(layer 1's exit status \d\): alpha : ok=9$"):
        _generalised(monkeypatch, made, tmp_path, ended)


LEFT = "The image still holds /home/dev/.config/gh/hosts.yml: it is not made a golden template."
SCRUB_CHECK = "golden_generalize | Fail when anything signed in is left"
OTHER = "agent-warehouse-00000000-0000-4000-8000-000000000002"


def test_a_generalise_that_failed_is_said_by_the_failing_task_s_own_words_not_by_silence(
    monkeypatch, made, tmp_path
) -> None:
    """CI's batch 44: the child printed nothing on its standard output, its words being its events', and the failure
    read "it said nothing". The last failing task's message, as the job heard it, is the reason."""
    heard = (
        {"event": "task", "task": "golden_generalize | Empty the journal"},
        {"event": "failed", "task": "golden_generalize | Empty the journal", "msg": "ignored", "ignored": True},
        {"event": "task", "task": SCRUB_CHECK},
        {"event": "failed", "task": SCRUB_CHECK, "msg": f"\x1b[31m{LEFT}\x1b[0m"},
        {"event": "failed", "task": "a task of another machine", "msg": "not this one", "machine": OTHER},
    )
    ended = layer1.Ended(2, "", events.Counts(1, 0, 3, True))
    with pytest.raises(image.Failed) as failed:
        _generalised(monkeypatch, made, tmp_path, ended, heard)
    assert str(failed.value) == f"generalising alpha failed (layer 1's exit status 2): {SCRUB_CHECK}: {LEFT}"
    assert "it said nothing" not in str(failed.value)


def test_a_failing_task_with_no_message_is_said_by_its_output(monkeypatch, made, tmp_path) -> None:
    ended = layer1.Ended(2, "", events.Counts(1, 0, 0, True))
    heard = ({"event": "failed", "task": "golden_generalize | Delete the host keys", "stderr": "rm: busy"},)
    with pytest.raises(image.Failed, match=r": golden_generalize \| Delete the host keys: rm: busy$"):
        _generalised(monkeypatch, made, tmp_path, ended, heard)
    with pytest.raises(image.Failed, match=r": it said nothing$"):
        _generalised(monkeypatch, made, tmp_path / "again", ended)
    # A failure the play ignored is no reason: the child's last line is.
    journal = "golden_generalize | Empty the journal"
    ignored = ({"event": "failed", "task": journal, "msg": "no journal", "ignored": True},)
    ended = layer1.Ended(4, "PLAY RECAP\nalpha : unreachable=1\n", events.Counts(0, 1, 0, True))
    with pytest.raises(image.Failed, match=r": alpha : unreachable=1$"):
        _generalised(monkeypatch, made, tmp_path / "ignored", ended, ignored)
