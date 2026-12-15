"""The seed ISO of a base template built through the API: lib/claude_vm/engine/seed.py (card E15, §16.4).

The volume is cloud-init's NoCloud seed as Proxmox writes its own drive (genisoimage -iso-level 3 -J -R -V cidata):
pycdlib 1.22.0, interchange level 3, Joliet, Rock Ridge 1.09, the label `cidata`, `user-data` and `meta-data` named in
all three namespaces. Experiment 8 (X8, 2026-12-14) built a volume this way twice to the same bytes and booted the stock
Ubuntu 24.04 and 26.04 cloud images from it; seed.py's writer gives X8's own inputs the bytes X8 booted (the card's
Notes). The bytes depend on the inputs alone: every date pycdlib writes is seed.CLOCK's, in UTC, whatever this
computer's clock and time zone say, so the seed's file name, made from its digest, finds the same file on a storage on
the next build, where an upload of a name already there would replace it without a word (X8, case 3). The read back is
pycdlib's own on every system: a loop mount needs root, and macOS has none.
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import subprocess
import sys
import threading
import time

import pycdlib
import pytest
import yaml

from claude_vm.engine import seed

DIGEST = hashlib.sha256(b"x").hexdigest()
# The bytes pycdlib 1.22.0 writes for the smallest seed, recorded on 2026-12-14.
SMALL = "8c49ffd289fbf358f02e51411cf46f733b2feddadc36493d87f93ff5f5435968"


def _read(data: bytes) -> pycdlib.PyCdlib:
    iso = pycdlib.PyCdlib()
    iso.open_fp(io.BytesIO(data))
    return iso


def _names(iso: pycdlib.PyCdlib) -> dict[str, list[str]]:
    names: dict[str, list[str]] = {"iso9660": [], "joliet": [], "rock ridge": []}
    for kind, where in (("iso9660", "iso_path"), ("joliet", "joliet_path"), ("rock ridge", "rr_path")):
        for child in iso.list_children(**{where: "/"}):
            if child.is_dot() or child.is_dotdot():
                continue
            if kind == "rock ridge":
                names[kind].append(child.rock_ridge.name().decode())
            elif kind == "joliet":
                names[kind].append(child.file_identifier().decode("utf-16-be"))
            else:
                names[kind].append(child.file_identifier().decode())
    return {kind: sorted(found) for kind, found in names.items()}


def test_two_builds_of_the_same_inputs_are_the_same_bytes_whatever_the_clock_and_the_zone(monkeypatch) -> None:
    """The second build runs with this computer's clock 400 days on and its zone 14 hours east of UTC (a POSIX TZ
    string, so no zone file is read; its name takes three letters, or the zone is UTC): a date taken from either would
    change the bytes. Other inputs are other bytes, and the digest is the bytes' SHA-256."""
    user = seed.user_data()
    first = seed.build(user, seed.meta_data(user))
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + 400 * 86400)
    monkeypatch.setenv("TZ", "AWT-14")
    time.tzset()
    try:
        second = seed.build(user, seed.meta_data(user))
    finally:
        monkeypatch.undo()
        time.tzset()
    assert first == second
    assert first.digest == hashlib.sha256(first.data).hexdigest() and len(first.data) % 2048 == 0
    other = seed.build(user + b"# another\n", seed.meta_data(user))
    assert other.digest != first.digest


def test_the_volume_reads_back_its_label_its_names_its_files_and_the_fixed_date() -> None:
    user = seed.user_data()
    meta = seed.meta_data(user)
    iso = _read(seed.build(user, meta).data)
    try:
        assert iso.pvd.volume_identifier.decode().rstrip() == "cidata"
        assert iso.has_joliet() and iso.has_rock_ridge()
        assert _names(iso) == {
            "iso9660": ["META_DATA.;1", "USER_DATA.;1"],
            "joliet": ["meta-data", "user-data"],
            "rock ridge": ["meta-data", "user-data"],
        }
        for name, data in (("user-data", user), ("meta-data", meta)):
            out = io.BytesIO()
            iso.get_file_from_iso_fp(out, rr_path=f"/{name}")
            assert out.getvalue() == data, name
        made = iso.pvd.volume_creation_date
        assert (made.year, made.month, made.dayofmonth, made.hour, made.gmtoffset) == (2025, 12, 14, 0, 0)
        assert time.gmtime(seed.CLOCK)[:6] == (2025, 12, 14, 0, 0, 0)
        dated = iso.get_record(rr_path="/user-data").date
        assert (dated.years_since_1900 + 1900, dated.month, dated.day_of_month, dated.gmtoffset) == (2025, 12, 14, 0)
    finally:
        iso.close()


def test_a_build_leaves_pycdlib_on_the_real_clock_even_when_it_fails() -> None:
    """The fixed clock is pycdlib's own modules' while a build writes, never the process's time.time or TZ: the engine's
    other work goes on reading the real clock, and a build that raises puts pycdlib's back too."""
    user = seed.user_data()
    seed.build(user, seed.meta_data(user))
    with pytest.raises(TypeError):
        seed.build(user, None)
    held = [name for name, module in sys.modules.items() if name.startswith("pycdlib") and hasattr(module, "time")]
    assert "pycdlib.dates" in held and "pycdlib.headervd" in held
    assert all(sys.modules[name].time is time for name in held)
    assert time.time() > seed.CLOCK + 86400 and not seed._WRITING.locked()


def test_a_fixed_small_input_is_the_recorded_bytes() -> None:
    """Every byte is pinned, the 28 dates among them, so a pycdlib that writes another byte (a date from datetime, a
    field it adds) fails here and is taken on purpose: a seed of new bytes is a new name, uploaded again beside the old,
    which the route's grant cannot delete, and X8's boot proved 1.22.0's bytes."""
    assert seed.build(b"#cloud-config\n", b"instance-id: x\n").digest == SMALL


def test_a_build_reads_neither_the_process_clock_nor_its_zone_fixed(monkeypatch) -> None:
    """While pycdlib writes, the process's own time.time and localtime are the real ones, and only pycdlib's modules
    read CLOCK: the engine's other threads read deadlines meanwhile (review 469, finding 3)."""
    seen = []
    real = seed._written

    def recording(pycdlib, user, meta):
        seen.append((time.time(), time.localtime is time.gmtime, sys.modules["pycdlib.dates"].time.time()))
        return real(pycdlib, user, meta)

    monkeypatch.setattr(seed, "_written", recording)
    seed.build(b"#cloud-config\n", b"instance-id: x\n")
    ((process, zone_fixed, pycdlib_clock),) = seen
    assert process > seed.CLOCK + 86400 and not zone_fixed and pycdlib_clock == seed.CLOCK


def test_a_build_waits_while_another_writes(monkeypatch) -> None:
    """The swap is one build's at a time: a second build that swapped while the first held it would find no module on
    the real clock, swap none, and read the real clock once the first put them back."""
    entered = threading.Event()
    real = seed._written

    def entering(pycdlib, user, meta):
        entered.set()
        return real(pycdlib, user, meta)

    monkeypatch.setattr(seed, "_written", entering)
    built = []
    with seed._WRITING:
        thread = threading.Thread(target=lambda: built.append(seed.build(b"#cloud-config\n", b"instance-id: x\n")))
        thread.start()
        assert not entered.wait(0.1)
    assert entered.wait(5)
    thread.join(5)
    assert len(built) == 1 and built[0].digest == SMALL


def test_the_seal_stops_before_the_power_off_where_the_clean_fails(tmp_path) -> None:
    """A clean that fails leaves the build's machine ID, which clones would share with their DHCP client ID: the seal
    stops there, the VM runs on to the sequence's deadline and is refused, never converted (review 469, finding 2). Run
    by /bin/sh with a PATH of the test's own stand-ins alone, so no program of this machine's is reached."""
    (written,) = yaml.safe_load(seed.user_data())["write_files"]
    script = tmp_path / "aw-seal"
    script.write_text(written["content"])
    stand_ins = tmp_path / "bin"
    stand_ins.mkdir()
    for name in ("rm", "cloud-init", "systemctl"):
        tool = stand_ins / name
        exit_line = 'exit "$CLEAN"' if name == "cloud-init" else "exit 0"
        tool.write_text(f'#!/bin/sh\necho "{name} $1 $2" >> "$LOG"\n{exit_line}\n')
        tool.chmod(0o755)
    for clean, status, ran in (
        ("1", 1, ["rm -f", "cloud-init clean --logs"]),
        ("0", 0, ["rm -f", "cloud-init clean --logs", f"rm -f {seed.SEAL}", "systemctl poweroff "]),
    ):
        log = tmp_path / f"ran-{clean}"
        env = {"PATH": str(stand_ins), "LOG": str(log), "CLEAN": clean}
        done = subprocess.run(["/bin/sh", str(script)], env=env, capture_output=True, text=True, timeout=30)
        assert done.returncode == status, done.stderr
        assert [line[: len(want)] for line, want in zip(log.read_text().splitlines(), ran, strict=True)] == ran


def test_the_user_data_installs_the_agent_then_seals_once_cloud_init_has_ended_and_always_powers_off() -> None:
    """X8's seal refused to seal where the agent's install had failed (no lease, no mirror: cases 12 and 13), and the
    build VM then ran on with no word the API could read until the deadline. So the seal has no condition and no
    `set -e`: it always powers off, and E16 makes a template only where the agent answered during the build. It
    removes itself, so nothing of the build's is left in the template; `users: []` keeps the image's default user out
    of it; and cloud-init clean leaves the machine ID uninitialized, so each clone takes its own (X8, case 10)."""
    config = yaml.safe_load(seed.user_data())
    assert seed.user_data().startswith(b"#cloud-config\n")
    assert config["users"] == [] and config["package_update"] is True and config["packages"] == ["qemu-guest-agent"]
    (written,) = config["write_files"]
    assert written["path"] == seed.SEAL and written["permissions"] == "0700"
    assert written["content"].splitlines() == [
        "#!/bin/sh",
        "rm -f /etc/ssh/ssh_host_*",
        "cloud-init clean --logs --machine-id --seed || exit 1",
        f"rm -f {seed.SEAL}",
        "systemctl poweroff",
    ]
    assert config["runcmd"] == [
        ["systemctl", "enable", "--now", "qemu-guest-agent"],
        ["systemd-run", "--no-block", "--unit=aw-seal", "--property=After=cloud-final.service", seed.SEAL],
    ]


def test_the_meta_data_names_the_build_s_instance_by_the_user_data() -> None:
    user = seed.user_data()
    assert yaml.safe_load(seed.meta_data(user)) == {
        "instance-id": f"aw-build-{hashlib.sha256(user).hexdigest()}",
        "local-hostname": "aw-build",
    }
    assert seed.meta_data(user + b"\n") != seed.meta_data(user)


def test_a_file_on_a_storage_is_named_by_its_digest_alone() -> None:
    built = seed.build(b"#cloud-config\n", b"instance-id: x\n")
    assert built.name == seed.seed_name(built.digest) == f"aw-seed-{built.digest}.iso"
    assert seed.image_name(DIGEST) == f"aw-image-{DIGEST}.qcow2"
    for digest in (DIGEST.upper(), DIGEST[:63], DIGEST + "0", "../" + DIGEST[3:], f"{DIGEST}\n"):
        for named in (seed.seed_name, seed.image_name):
            with pytest.raises(ValueError, match="is no SHA-256"):
                named(digest)


def test_the_seed_installs_the_settings_packages_the_guest_agent_always_among_them() -> None:
    """Card E16: the API route's seed installs proxmox_template_customize_packages, as E12's build puts them into the
    image, the default the agent alone; a list without the agent, or a name that is no Debian package's, is refused."""
    assert yaml.safe_load(seed.user_data(("qemu-guest-agent", "htop")))["packages"] == ["qemu-guest-agent", "htop"]
    assert seed.user_data(("qemu-guest-agent",)) == seed.user_data()
    wrong: list[tuple[str, ...]] = [(), ("htop",), ("qemu-guest-agent", "-x"), ("qemu-guest-agent", "a b")]
    for packages in wrong:
        with pytest.raises(ValueError, match="a seed installs qemu-guest-agent"):
            seed.user_data(packages)


def test_the_module_imports_without_pycdlib_which_a_build_alone_asks_for(monkeypatch) -> None:
    """pycdlib is a dependency of every install's (tests/unit/test_aw_guards.py), and imported by build alone: the
    module imports without it all the same, so that nothing but a build loads it."""
    monkeypatch.setitem(sys.modules, "pycdlib", None)
    spec = importlib.util.spec_from_file_location("seed_without_pycdlib", seed.__file__)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    assert module.user_data() == seed.user_data()
    with pytest.raises(ImportError):
        module.build(b"", b"")
