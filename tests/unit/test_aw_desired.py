"""What a machine should be, and whether a configure runs layer 1's child: lib/claude_vm/guest/desired.py and the
helper's verb present, lib/claude_vm/guest/helper/present.py (card F28; docs/architecture/engine/10-guest.md §16.10).

All in this process, nothing started. The digest's inputs one by one: a setting layer 1 reads, the machine's name, the
VMs' password keyed by the host's token only where sudo asks for it, and the code's version move it; a setting no
variable is made from, and the play's own wait, do not; the version is every file of the play's roles, the play, its
task file, the engine's plugins, the modules they import and ansible-core's version, and nothing beside (a molecule
folder, bytecode, a dot file); every file the layer-1 ratchet's walk finds the play reaching is among them. The table:
every task file the play runs has its row, and one without a row, a row's options it cannot read, or passwordless sudo
off leaves the run to the child. Each state the verb reads, and its absence: a path's kind, owner, mode (none of a
link's), target and digest, a glob matching nothing; a package dpkg does not hold installed; the units where systemd
runs the machine, none where it does not; npm's packages missing or at another version; the account; apt's lists past
their age, its upgrades, a download left; cloud-init not done; every program it starts one of its ALLOWED reads, through
the probe's run alone; and each file it carries is Python 3.10, run there. The decision: each reason the child runs, and
none; and a machine machines.yml lists, converged once under its profile, found current (card J3).
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import pwd
import shutil
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from harness import REPO
from test_aw_guest_helper import FLOOR, FLOOR_CHECK, _floor_python, _ran, _starting_functions
from test_aw_layer1_ratchet import walk

from claude_vm.fleet import overrides, paths
from claude_vm.guest import bundle, desired, layer1, system, wiring
from claude_vm.guest.helper import present
from claude_vm.secret import Secret

NAME = "alpha"
THIS_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIF7DesiredTestKeyDoNotUse0000000000000000000 person@computer"
WANTED = "a" * 64
CLOUD_WAIT = "configure_wait_for_cloud_init"
READ = desired.Found({"common": {"paths": {}}}, ())


@pytest.fixture
def where(home) -> paths.Home:
    """The fleet's home of this test, with this computer's key in the test's own HOME."""
    (home / ".ssh").mkdir(parents=True, exist_ok=True)
    (home / ".ssh" / "id_ed25519.pub").write_text(THIS_KEY + "\n")
    return paths.home(REPO)


def _settings(where: paths.Home, *run: str) -> dict[str, overrides.Value]:
    return overrides.resolve(where, None, overrides.run_values(run, secrets=()))


def _digest(settings, name: str = NAME, secret: str = "", version: str = "v1") -> str:
    return desired.digest(settings, desired.Choices(name, secret), version)


def _changed(settings, name: str, value: object) -> dict[str, overrides.Value]:
    return {**settings, name: dataclasses.replace(settings[name], value=value)}


def _allowed(argv: list[str]) -> bool:
    for allowed in present.ALLOWED:
        fixed = allowed[:-1] if allowed[-1] is None else allowed
        if tuple(argv[: len(fixed)]) == fixed and (
            len(argv) > len(fixed) if allowed[-1] is None else len(argv) == len(fixed)
        ):
            return True
    return False


@pytest.fixture
def ran(monkeypatch):
    """present's run swapped for one that answers each program as the test sets it (answers, by its name), every call
    kept, and held to ALLOWED's reads as the test ends."""
    calls: list[list[str]] = []
    answers: dict[str, dict] = {}

    def run(argv, env=None, timeout=20):
        calls.append(list(argv))
        return answers.get(argv[0], {"rc": 0, "stdout": "", "stderr": ""})

    monkeypatch.setattr(present, "run", run)
    yield SimpleNamespace(calls=calls, answers=answers)
    assert [argv for argv in calls if not _allowed(argv)] == []


# ---------------------------------------------------------------- the digest ----


def test_the_digest_moves_with_each_input_and_with_nothing_else(where) -> None:
    settings = _settings(where)
    first = _digest(settings)
    assert len(first) == 64 and int(first, 16) >= 0 and _digest(settings) == first
    # A setting layer 1 reads, the machine's name, its secret's keyed digest and the code's version: each moves it.
    assert _digest(_changed(settings, "vm_extra_packages", ["ripgrep"])) != first
    assert _digest(settings, name="beta") != first
    assert _digest(settings, secret="b" * 64) != first
    assert _digest(settings, version="v2") != first
    # A setting no variable of layer 1's is made from, and the play's own wait for cloud-init, do not.
    assert _digest(_changed(settings, "proxmox_pool", "elsewhere")) == first
    assert _digest(_settings(where, "configure_wait_for_cloud_init=false")) == first


def test_the_vms_password_goes_in_keyed_by_the_host_s_token_only_where_sudo_asks_for_it(where) -> None:
    password, key = Secret("the console password"), Secret("the host's token")
    asks = _settings(where, "common_user_passwordless_sudo=false")
    held = desired.choices(NAME, asks, password=password, key=key)
    assert held.secret == desired.keyed(password, key) and len(held.secret) == 64
    assert "the console password" not in json.dumps(dataclasses.asdict(held))
    assert held.secret != hashlib.sha256(b"the console password").hexdigest()
    assert desired.keyed(password, Secret("another token")) != held.secret
    assert desired.keyed(Secret("another password"), key) != held.secret
    assert desired.choices(NAME, _settings(where), password=password, key=key).secret == ""
    assert desired.choices(NAME, asks, password=None, key=key).secret == ""
    with pytest.raises(desired.Refused):
        desired.keyed("the console password", key)  # type: ignore[arg-type]


def test_a_digest_is_made_of_a_choices_and_a_version_alone(where) -> None:
    settings = _settings(where)
    for chosen, version in ((NAME, "v1"), (desired.Choices(NAME), ""), (desired.Choices(NAME), None)):
        with pytest.raises(desired.Refused):
            desired.digest(settings, chosen, version)  # type: ignore[arg-type]
    with pytest.raises(wiring.Refused):
        desired.digest({"vm_user": "dev"}, desired.Choices(NAME), "v1")


def _copy(to: Path) -> None:
    for where in (*(f"roles/{part}" for part in system.PARTS), *desired.CODE):
        source = REPO / where
        if source.is_dir():
            shutil.copytree(source, to / where, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            (to / where).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, to / where)


def test_the_version_is_every_file_layer_1_runs_and_nothing_beside(tmp_path, monkeypatch) -> None:
    version = desired.version.__wrapped__
    _copy(tmp_path)
    assert version(tmp_path) == desired.version() == version(REPO)
    (tmp_path / "roles" / "common" / "molecule" / "default" / "beside.yml").write_text("---\n")
    (tmp_path / "roles" / "common" / "tasks" / "__pycache__").mkdir()
    (tmp_path / "roles" / "common" / "tasks" / "__pycache__" / "x.pyc").write_bytes(b"\0")
    (tmp_path / "roles" / "common" / "tasks" / ".DS_Store").write_bytes(b"\0")
    assert version(tmp_path) == desired.version()
    # Review 303's H2: a checkout under a folder of those names is read whole.
    for above in ("molecule", "__pycache__"):
        copy = tmp_path / above / "checkout"
        _copy(copy)
        assert version(copy) == desired.version(), above
        (copy / "roles" / "common" / "tasks" / "tmux.yml").write_text("---\n")
        assert version(copy) != desired.version(), above
    assert desired._ansible().startswith("ansible_core-")
    monkeypatch.setattr(desired, "_ansible", lambda: "ansible_core-0.0.dist-info")
    assert version(tmp_path) != desired.version()
    monkeypatch.undo()
    # The helper the play installs (card F9): its sources and the module that makes it.
    assert set(bundle.installed_from()) <= set(desired.CODE)
    for changed in (
        "roles/common/templates/sudoers.j2",
        "playbooks/system.yml",
        "lib/claude_vm/guest/ansible",
        "lib/claude_vm/guest/helper/main.py",
        "lib/claude_vm/guest/helper/status_probe.py",
        "lib/claude_vm/guest/bundle.py",
    ):
        copy = tmp_path / f"copy-{changed.replace('/', '-')}"
        _copy(copy)
        path = copy / changed
        if path.is_dir():
            (path / "filter_plugins" / "added.py").write_text("")
        else:
            path.write_text(path.read_text() + "\n")
        assert version(copy) != desired.version(), changed


def test_every_file_the_play_reaches_is_in_the_version() -> None:
    files = {path.resolve() for path in desired._files(REPO)}
    reached = {path.resolve() for path in walk().files if path.resolve().is_relative_to(REPO)}
    # The plugin folders the child's configuration names, which the walk does not reach.
    reached |= {
        path.resolve()
        for folder in (layer1.CALLBACKS, layer1.FILTERS, layer1.LOOKUPS)
        for path in folder.rglob("*.py")
        if "__pycache__" not in path.parts
    }
    # What the filter plugins import of the engine.
    reached |= {REPO / "lib" / "claude_vm" / name for name in ("__init__.py", "text.py", "checks.py")}
    assert sorted(str(path.relative_to(REPO)) for path in reached - files) == []


# ---------------------------------------------------------------- the table ----


def _document(where: paths.Home, *run: str) -> dict[str, object]:
    return wiring.role_variables(_settings(where, *run), NAME, system.PARTS)


def test_every_task_file_the_play_runs_has_its_row_and_one_without_runs_the_child(where, monkeypatch) -> None:
    runs = {path for part in system.PARTS for path in desired.reached(part)}
    assert runs - set(desired.TABLE) == set()
    assert set(desired.TABLE) - runs == {path for path in desired.TABLE if path.startswith("playbooks/")}
    asked = desired.ask(_document(where), wait=True)
    assert asked.child == "" and set(asked.parts) == {"common", "vscode_server", "dev_tools"}
    table = dict(desired.TABLE)
    del table["roles/common/tasks/tmux.yml"]
    monkeypatch.setattr(desired, "TABLE", table)
    assert desired.ask(_document(where), wait=True) == desired.Ask(
        child="roles/common/tasks/tmux.yml is no state the probe reads"
    )


def test_the_ask_reads_what_the_options_name_and_leaves_to_the_child_what_it_cannot(where) -> None:
    asked = desired.ask(_document(where), wait=False)
    common, tools = asked.parts["common"], asked.parts["dev_tools"]
    assert {"jq", "openssh-server"} <= set(common["packages"]) and "/etc/tmux.conf" in common["paths"]
    assert {"fwupd.service", "qemu-guest-agent"} <= set(common["units"]) and common["account"] is True
    # Review 303's M2: the snaps whose absence has masked_units.yml mask snapd.
    assert "/var/lib/snapd/snaps/*.snap" in common["paths"]
    # Card F22's drop-in, and the folder whose being there has the play write it.
    assert {"/etc/cloud/cloud.cfg.d", "/etc/cloud/cloud.cfg.d/99-agent-warehouse-instance.cfg"} <= set(common["paths"])
    # Card F9's helper and its folder, by the path the play installs it at.
    assert {"/usr/local/lib/agent-warehouse", bundle.INSTALLED} <= set(common["paths"])
    assert "/usr/local/bin/uv" in tools["needs"] and "nodejs" in tools["packages"] and "gh" in tools["packages"]
    assert asked.due == {"cloud_init": False, "lists": 3600, "upgrades": True, "downloads": True}
    assert desired.ask(_document(where), wait=True).due["cloud_init"] is True
    off = desired.ask(_document(where, "dev_tools_install_node=false", "dev_tools_install_uv=false"), wait=False)
    assert "nodejs" not in off.parts["dev_tools"]["packages"] and off.parts["dev_tools"]["needs"] == []
    npm = desired.ask(_document(where, 'dev_tools_npm_global_packages=["cowsay", "@scope/tool@1.2.3"]'), wait=False)
    assert npm.parts["dev_tools"]["npm"] == [["cowsay", ""], ["@scope/tool", "1.2.3"]]
    unread = desired.ask(_document(where, 'dev_tools_npm_global_packages=["a b"]'), wait=False)
    assert unread == desired.Ask(child="what dev_tools_npm_global_packages names is no state the probe reads")
    sudo = desired.ask(_document(where, "common_user_passwordless_sudo=false"), wait=False)
    assert sudo == desired.Ask(child="common_user_passwordless_sudo is false")


def test_a_machine_converged_once_under_its_profile_is_found_current(where) -> None:
    # Card J3 (review 318): the probe lays the machine's profile as its converge did (configure's _profile), so its
    # digest is the converge's and apt's upgrades and downloads, which the profile leaves, are not asked of it.
    from claude_vm.engine import configure, fleet

    settings = _settings(where)
    pi = fleet.Target(kind=fleet.MACHINE, name="pi", identity="", host=fleet.LISTED, node="", vmid=0, user="pi")
    made = configure.Configuring._profile(SimpleNamespace(target=pi, host=SimpleNamespace(home=where, environ={})))
    assert made == wiring.profile(wiring.KIND_MACHINE, "pi")
    converged = desired.digest(settings, desired.Choices("pi", ""), "v1", made)
    asked = desired.ask(wiring.role_variables(settings, "pi", system.PARTS, made), wait=False)
    assert (asked.child, asked.due["upgrades"], asked.due["downloads"]) == ("", False, False)
    assert desired.decide(converged, desired.seen(READ.found), converged, asked, READ) == ""
    # As a VM's, its digest is another, and apt is asked of again: the child would run at every configure.
    assert _digest(settings, "pi") != converged and desired.ask(_document(where), wait=False).due["upgrades"] is True


def test_configure_lays_a_listed_machine_s_profile_over_its_own_settings_never_the_host_s(where) -> None:
    # Review 326's medium 3: an option set for one listed machine, under machines/<its name>, is the person's on that
    # machine, though the fleet sets another for every VM; the run's own value outranks both.
    from claude_vm.engine import configure, fleet

    paths.fleet_dir(where).mkdir(parents=True, exist_ok=True)
    (paths.fleet_dir(where) / "settings.yml").write_text(
        f"common_harden_ssh: true\nmachines:\n  {fleet.LISTED}/pi:\n    common_harden_ssh: false\n"
    )
    pi = fleet.Target(kind=fleet.MACHINE, name="pi", identity="", host=fleet.LISTED, node="", vmid=0, user="pi")
    made = object.__new__(configure.Configuring)
    object.__setattr__(made, "target", pi)
    for values in (_settings(where), _settings(where, "common_timezone=Asia/Tokyo")):
        host = SimpleNamespace(
            home=where, environ=os.environ, values=values, name="pve", tokens={}, password=None, taken=frozenset()
        )
        object.__setattr__(made, "host", host)
        laid = made._variables(system.PARTS)
        assert laid["common_harden_ssh"] is False and made._variables(system.PARTS, wait=False)[CLOUD_WAIT] is False
    assert laid["common_timezone"] == "Asia/Tokyo"
    # Review 328's low 4: the digest is made of the machine's own settings too, never the host's.
    chosen = desired.choices("pi", host.values, password=None, key=None)
    assert made._wanted() != desired.digest(host.values, chosen, desired.version(), made._profile())


def test_configure_lifts_the_automation_account_s_sudo_refusal_for_a_vm_the_controller_took_alone(where) -> None:
    """Card L46q (Q9, review 649's L5): with sudo asking a password, an automation account is refused (H3) unless the
    machine is one a controller's take job left with the fleet key alone, decided per machine by its identity among
    the opened host's taken (Host.taken), never for the whole fleet: its variables and the digest it wants alike."""
    from claude_vm.engine import configure, fleet

    identity = "agent-warehouse-0b6c1d2e-3f40-4a5b-8c6d-7e8f90a1b2c3"
    other = "agent-warehouse-1c7d2e3f-4051-4b6c-9d7e-8fa0b1c2d3e4"
    values = _settings(where, "vm_automation_user=aw-auto", f"{system.PASSWORDLESS}=false")
    vm = fleet.Target(kind=fleet.KIND, name="alpha", identity=identity, host="pve", node="pve", vmid=101, user="dev")
    made = object.__new__(configure.Configuring)
    object.__setattr__(made, "target", vm)
    for taken, refused in ((frozenset({identity}), False), (frozenset({other}), True), (frozenset(), True)):
        host = SimpleNamespace(
            home=where, environ=os.environ, values=values, own={}, name="pve", tokens={}, password=None, taken=taken
        )
        object.__setattr__(made, "host", host)
        if refused:
            with pytest.raises(wiring.Refused):
                made._variables(system.PARTS)
            with pytest.raises(wiring.Refused):
                made._wanted()
        else:
            assert made._variables(system.PARTS)["common_automation_user"] == "aw-auto"
            assert made._wanted()
    # Review 670's H2: the digest configure wants (_wanted, before layer 1 and after a converge) lifts it too, and
    # taken changes no variable, so a digest is the same at a computer and at a controller.
    plain = _settings(where)
    chosen = desired.choices("alpha", plain, password=None, key=None)
    assert desired.digest(plain, chosen, "1", {}, True) == desired.digest(plain, chosen, "1", {})


def _read_against(path: str, row: desired.Read) -> str:
    digest = hashlib.sha256()
    for each in (path, *row.held):
        digest.update((REPO / each).read_bytes())
    return digest.hexdigest()


def test_a_second_account_is_asked_by_its_entry_and_keys_and_one_account_asks_as_before(where) -> None:
    """Card F23: an automation account (vm_automation_user) is read beside the machine's, its entry and its ~name/.ssh;
    with none, the ask is the one account's alone, as before, so a VM's present reads as it did."""
    one = desired.ask(_document(where), wait=False).parts["common"]
    two = desired.ask(_document(where, "vm_automation_user=aw"), wait=False).parts["common"]
    assert "accounts" not in one and two["accounts"] == ["aw"]
    assert {path for path in one["paths"] if path.startswith("~")} == {"~/.ssh", "~/.ssh/authorized_keys"}
    assert set(two["paths"]) - set(one["paths"]) == {"~aw/.ssh", "~aw/.ssh/authorized_keys"}


def test_each_row_was_read_against_its_task_file_as_it_is() -> None:
    # Reviews 303 and 305's M1: a task file, or a vars file a row copies a path of, changed is read again, its row
    # with it, before its hash moves.
    held = {path: row.held for path, row in desired.TABLE.items() if row.held}
    tailscale = ("roles/tailscale/vars/main.yml",)
    assert held == {
        "roles/tailscale/tasks/ownership.yml": tailscale,
        "roles/tailscale/tasks/install.yml": tailscale,
    }
    moved = {
        path: _read_against(path, row) for path, row in desired.TABLE.items() if _read_against(path, row) != row.sha256
    }
    assert moved == {}, "read each row again against its task file and held vars, then set its sha256"


# ---------------------------------------------------------------- what present reads ----


def test_a_path_is_its_kind_mode_owner_target_and_digest_and_one_not_there_matches_nothing(tmp_path) -> None:
    tmp_path = tmp_path / "read"
    tmp_path.mkdir()
    (tmp_path / "file").write_bytes(b"held\n")
    os.chmod(tmp_path / "file", 0o640)
    (tmp_path / "link").symlink_to("file")
    (tmp_path / "folder").mkdir()
    found = present.paths([str(tmp_path / "*"), str(tmp_path / "gone"), "~/file", "~"], str(tmp_path))
    me = [os.getuid(), os.getgid()]
    assert found[str(tmp_path / "*")] == {
        str(tmp_path / "file"): {
            "kind": "file",
            "mode": 0o640,
            "owner": me,
            "sha256": hashlib.sha256(b"held\n").hexdigest(),
        },
        str(tmp_path / "folder"): {"kind": "dir", "mode": 0o777 & ~_umask(), "owner": me},
        # A link's mode is no state: Linux never checks it (0o777 always), macOS gives it its own.
        str(tmp_path / "link"): {"kind": "link", "owner": me, "to": "file"},
    }
    assert found[str(tmp_path / "gone")] == {} and list(found["~/file"]) == [str(tmp_path / "file")]
    assert list(found["~"]) == [str(tmp_path)]
    assert present.paths(["~/file"], "") == {"~/file": {}}


def _umask() -> int:
    mask = os.umask(0)
    os.umask(mask)
    return mask


def test_a_package_dpkg_does_not_hold_installed_is_named(ran) -> None:
    ran.answers["dpkg-query"] = {"rc": 1, "stdout": "jq\tinstalled\ncurl\tconfig-files", "stderr": ""}
    assert present.packages(["jq", "curl", "git", "Not A Name"]) == ["Not A Name", "curl", "git"]
    assert present.packages(["jq"]) == []
    assert present.packages([]) == [] and len(ran.calls) == 2


def test_units_are_read_where_systemd_runs_the_machine_and_are_none_where_it_does_not(
    ran, monkeypatch, tmp_path
) -> None:
    monkeypatch.setattr(present, "SYSTEMD", str(tmp_path / "none"))
    assert present.units(["docker.service"]) is None and present.units([]) == {} and ran.calls == []
    monkeypatch.setattr(present, "SYSTEMD", str(tmp_path))
    shown = (
        "Id=docker.service\nLoadState=loaded\nUnitFileState=enabled\nActiveState=active\n\n"
        "Id=gone.service\nLoadState=not-found"
    )
    ran.answers["systemctl"] = {"rc": 0, "stdout": shown, "stderr": ""}
    assert present.units(["docker.service", "gone.service"]) == {
        "status": 0,
        "units": {
            "docker.service": {"LoadState": "loaded", "UnitFileState": "enabled", "ActiveState": "active"},
            "gone.service": {"LoadState": "not-found"},
        },
    }


def test_npm_s_packages_are_due_where_missing_or_at_another_version(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(present, "NPM", str(tmp_path))
    (tmp_path / "@scope" / "tool").mkdir(parents=True)
    (tmp_path / "@scope" / "tool" / "package.json").write_text('{"version": "1.2.3"}')
    (tmp_path / "broken").mkdir()
    (tmp_path / "broken" / "package.json").write_text("not json")
    found, due = present.npm(
        [["@scope/tool", ""], ["@scope/tool", "1.2.3"], ["@scope/tool", "latest"], ["gone", ""], ["broken", ""]]
    )
    assert found == {"@scope/tool": "1.2.3", "gone": None, "broken": None}
    assert due == [
        "npm's package @scope/tool is at 1.2.3, asked at latest",
        "npm's package gone is not installed",
        "npm's package broken is not installed",
    ]


def test_the_account_is_its_ids_home_shell_and_groups_and_none_where_it_is_not_there() -> None:
    me = pwd.getpwuid(os.getuid())
    found = present.account(me.pw_name)
    assert (found["uid"], found["home"], found["shell"]) == (me.pw_uid, me.pw_dir, me.pw_shell)
    assert isinstance(found["groups"], list) and present.account("no-such-account-here") is None


def test_each_reason_layer_1_is_due_whatever_it_reads_and_its_absence(ran, monkeypatch, tmp_path) -> None:
    stamp, lists = tmp_path / "stamp", tmp_path / "lists"
    monkeypatch.setattr(present, "LISTS", (str(stamp), str(lists)))
    monkeypatch.setattr(present, "ARCHIVES", str(tmp_path))
    assert present.due({"lists": 60}) == ["apt's lists are older than 60 s"]
    lists.mkdir()
    assert present.due({"lists": 60}) == []
    stamp.write_text("")
    os.utime(stamp, (time.time() - 120, time.time() - 120))
    assert present.due({"lists": 60}) == ["apt's lists are older than 60 s"] and present.due({}) == []
    assert present.due({"upgrades": True}) == [] and ran.calls == [list(present.APT)]
    # What apt.yml's upgrade: safe installs, never dist-upgrade's.
    assert present.APT[-2:] == ("--with-new-pkgs", "upgrade")
    inst = "Inst jq [1.6] (1.7 Ubuntu:24.04/noble-updates [amd64])\nConf jq (1.7 Ubuntu:24.04/noble-updates [amd64])"
    ran.answers[present.APT[0]] = {"rc": 0, "stdout": inst, "stderr": ""}
    assert present.due({"upgrades": True}) == ["apt has upgrades to install"] and present.due({"upgrades": False}) == []
    ran.answers[present.APT[0]] = {"rc": 100, "stdout": "", "stderr": "E: the lists are locked"}
    assert present.due({"upgrades": True}) == ["apt's upgrades were not read: E: the lists are locked"]
    del ran.calls[:]
    assert present.due({"downloads": True}) == []
    (tmp_path / "jq_1.7_amd64.deb").write_bytes(b"")
    assert present.due({"downloads": True}) == ["apt's download cache holds packages"]
    assert present.due({"downloads": False}) == [] and ran.calls == []
    for answer, said in (
        ({"rc": 0, "stdout": "status: done", "stderr": ""}, []),
        ({"rc": 2, "stdout": "status: done", "stderr": ""}, []),
        ({"rc": 0, "stdout": "status: running", "stderr": ""}, ["cloud-init has not finished well: status: running"]),
        ({"rc": 1, "stdout": "status: error", "stderr": ""}, ["cloud-init has not finished well: status: error"]),
    ):
        ran.answers["cloud-init"] = answer
        assert present.due({"cloud_init": True}) == said, answer


def test_another_account_s_home_and_entry_are_read_by_its_name(ran) -> None:
    """Card F23: ~name/ is that account's home, and an account named under accounts its entry; one that is not
    there, no path and None."""
    me = pwd.getpwuid(os.getuid())
    found = present.paths([f"~{me.pw_name}", "~no-such-account-here/.ssh"], "")
    assert list(found[f"~{me.pw_name}"]) == [me.pw_dir] and found["~no-such-account-here/.ssh"] == {}
    asked = {"user": "no-such-account-here", "parts": {"common": {"accounts": [me.pw_name, "no-such-account-here"]}}}
    accounts = present.read({**asked, "due": None})["found"]["common"]["accounts"]
    assert accounts == {me.pw_name: present.account(me.pw_name), "no-such-account-here": None}
    assert accounts[me.pw_name]["home"] == me.pw_dir


def test_a_read_says_what_a_part_needs_and_main_prints_one_document_or_why_not(ran, capsys, tmp_path) -> None:
    ran.answers["dpkg-query"] = {"rc": 0, "stdout": "jq\tinstalled", "stderr": ""}
    asked = {
        "user": "no-such-account-here",
        "parts": {"common": {"needs": [str(tmp_path / "gone")], "packages": ["jq"], "account": True}},
        "due": None,
    }
    document = present.read(asked)
    assert document["due"] == [f"{tmp_path / 'gone'} is not there"]
    assert document["found"]["common"]["account"] is None and document["found"]["common"]["units"] == {}
    present.main(asked)
    assert json.loads(capsys.readouterr().out) == json.loads(json.dumps(document, sort_keys=True))
    present.main({"parts": {"common": "not a part"}})
    assert list(json.loads(capsys.readouterr().out)) == ["error"]


# ---------------------------------------------------------------- the decision ----


@pytest.mark.parametrize(
    ("converged", "present_", "ask", "found", "why"),
    [
        ("", "b" * 64, desired.Ask(), READ, desired.NO_DIGEST),
        ("c" * 64, "b" * 64, desired.Ask(), READ, desired.CHANGED),
        (
            WANTED,
            "b" * 64,
            desired.Ask(child="common_user_passwordless_sudo is false"),
            READ,
            "common_user_passwordless_sudo is false",
        ),
        (WANTED, "b" * 64, desired.Ask(), None, desired.UNREAD),
        (WANTED, "", desired.Ask(), READ, desired.UNREAD),
        (
            WANTED,
            desired.seen(READ.found),
            desired.Ask(),
            dataclasses.replace(READ, due=("the package jq is not installed",)),
            "the package jq is not installed",
        ),
        (WANTED, "b" * 64, desired.Ask(), READ, desired.MOVED),
        (WANTED, desired.seen(READ.found), desired.Ask(), READ, ""),
    ],
)
def test_the_child_runs_for_each_reason_and_is_left_out_for_none(converged, present_, ask, found, why) -> None:
    assert desired.decide(converged, present_, WANTED, ask, found) == why


def test_the_helper_s_answer_is_a_found_of_every_part_asked_or_none() -> None:
    ask = desired.Ask(parts={"common": {}})
    assert desired.answer([{"helper": "started"}, {"found": {"common": {}}, "due": ["x"]}], ask) == desired.Found(
        {"common": {}}, ("x",)
    )
    for lines in ([], [{"error": "OSError: no"}], [{"found": {}, "due": []}], [{"found": {"common": {}}, "due": "x"}]):
        assert desired.answer(lines, ask) is None, lines
    assert desired.asked(ask, "dev", due=False) == {"user": "dev", "parts": {"common": {}}, "due": None}


def test_the_verb_carries_the_probe_s_reads_starts_nothing_of_its_own_and_runs_on_python_3_10(tmp_path) -> None:
    packed = bundle.sources("present")
    assert list(packed) == [*(f"ansible.module_utils.{name}" for name in bundle.PROBE), "present", bundle.DISPATCHER]
    assert _starting_functions(packed["present"]) == set()
    floor, env = _floor_python(tmp_path / "empty")
    checked = _ran([*floor, "-I", "-B", "-c", FLOOR_CHECK], json.dumps(packed), env)
    assert (checked.returncode, checked.stderr) == (0, b""), checked.stderr.decode()[-3000:]
    assert json.loads(checked.stdout) == {"version": list(FLOOR), "outside": []}
    asked = {"user": "root", "parts": {"common": {"paths": ["/etc/hostname"], "needs": ["/nowhere"]}}, "due": None}
    ran = _ran([*floor, *bundle.command("python3")[1:]], bundle.script(["present"], asked), env)
    assert ran.returncode == 0, ran.stderr.decode()[-3000:]
    document = json.loads(ran.stdout.decode().splitlines()[-1])
    assert document["due"] == ["/nowhere is not there"] and list(document["found"]["common"]["paths"]["/etc/hostname"])
