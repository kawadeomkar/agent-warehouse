"""Pins that nothing moves on its own are held to ones that something does, and the signing keys the VMs trust to the
vendors' own.

Dependabot moves pyproject.toml's pins and reads no role default, so the uv every VM gets (dev_tools_uv_version) stayed
at 0.9.5 for months while uv published advisories against it - one of them a compromised root CA it bundled. The VM's
uv is held to be no older than the one the controller's lock pins.

The vendored apt keys are what apt trusts a repository's packages by, as root on every VM. Nothing else holds a key file
to its vendor's: a changed or added key would pass every other test. Each file's keys are held to the fingerprints the
vendors publish, computed here from the file's own packets, with no gpg. The new engine's table of the two signing keys
it verifies a download by (lib/claude_vm/vendors/keys.py) is held to the same files and the same fingerprints.

The product's own packages, pyrage and certifi, are pinned exactly, and the lock holds a wheel of each for Linux and
macOS, x86-64 and arm64, on Python 3.13 and 3.14: a system without one would build pyrage from source, with Rust.
"""

from __future__ import annotations

import base64
import hashlib
import re
import struct
from pathlib import Path

import pytest
import tomllib
import yaml
from harness import _version

from claude_vm.vendors import keys

REPO = Path(__file__).resolve().parents[2]


def test_the_vm_s_uv_is_no_older_than_the_controller_s() -> None:
    defaults = yaml.safe_load((REPO / "roles" / "dev_tools" / "defaults" / "main.yml").read_text())
    dev = tomllib.loads((REPO / "pyproject.toml").read_text())["dependency-groups"]["dev"]
    controller = next(re.fullmatch(r"uv==([0-9.]+)", pin).group(1) for pin in dev if pin.startswith("uv=="))
    vm = defaults["dev_tools_uv_version"]
    assert _version(vm) >= _version(controller), (
        f"dev_tools_uv_version {vm} is older than pyproject.toml's uv {controller}"
    )
    assert set(defaults["dev_tools_uv_sha256"]) == set(defaults["dev_tools_uv_arch_map"])
    assert all(re.fullmatch(r"[0-9a-f]{64}", digest) for digest in defaults["dev_tools_uv_sha256"].values())


# The product's own packages, and the systems each needs a wheel for: (platform's prefix, machine), on Python 3.13
# and 3.14.
OWN = ("pyrage", "certifi")
SYSTEMS = (("manylinux", "x86_64"), ("manylinux", "aarch64"), ("macosx", "x86_64"), ("macosx", "arm64"))
MINORS = (13, 14)


def _serves(wheel: str, system: str, machine: str, minor: int) -> bool:
    """Whether a wheel, by its file name's tags, installs on that system and machine under CPython 3.<minor>."""
    pythons, abis, platforms = wheel.removesuffix(".whl").split("-")[-3:]
    python_ok = any(
        (python == "py3" and abi == "none")
        or (abi == "abi3" and re.fullmatch(r"cp3\d+", python) and int(python[3:]) <= minor)
        or python == abi == f"cp3{minor}"
        for python in pythons.split(".")
        for abi in abis.split(".")
    )
    machines = (f"_{machine}", "_universal2") if system == "macosx" else (f"_{machine}",)
    return python_ok and any(
        platform == "any" or (platform.startswith(f"{system}_") and platform.endswith(machines))
        for platform in platforms.split(".")
    )


def test_the_product_s_own_packages_are_pinned_and_locked_for_both_systems() -> None:
    pinned = tomllib.loads((REPO / "pyproject.toml").read_text())["project"]["dependencies"]
    locked = {package["name"]: package for package in tomllib.loads((REPO / "uv.lock").read_text())["package"]}
    for name in OWN:
        version = next(pin.split("==")[1] for pin in pinned if re.fullmatch(rf"{name}==[0-9][0-9.]*", pin))
        assert locked[name]["version"] == version, name
        wheels = [wheel["url"].rsplit("/", 1)[1] for wheel in locked[name]["wheels"]]
        lacking = [
            (system, machine, minor)
            for system, machine in SYSTEMS
            for minor in MINORS
            if not any(_serves(wheel, system, machine, minor) for wheel in wheels)
        ]
        assert lacking == [], f"{name} {version} has no wheel for {lacking}"


@pytest.mark.parametrize(
    ("wheel", "serves"),
    [
        ("p-1-py3-none-any.whl", {*SYSTEMS}),
        ("p-1-cp310-abi3-macosx_10_12_x86_64.macosx_11_0_arm64.whl", {("macosx", "x86_64"), ("macosx", "arm64")}),
        ("p-1-cp310-abi3-macosx_10_12_universal2.whl", {("macosx", "x86_64"), ("macosx", "arm64")}),
        ("p-1-cp310-abi3-manylinux_2_17_aarch64.manylinux2014_aarch64.whl", {("manylinux", "aarch64")}),
        ("p-1-cp310-abi3-musllinux_1_2_x86_64.whl", set()),
        ("p-1-cp310-abi3-win_amd64.whl", set()),
    ],
)
def test_the_wheel_s_tags_say_which_systems_it_serves(wheel, serves) -> None:
    assert {(s, m) for s, m in SYSTEMS if all(_serves(wheel, s, m, minor) for minor in MINORS)} == serves


@pytest.mark.parametrize(
    ("wheel", "minors"),
    [
        ("p-1-cp313-cp313-manylinux_2_17_x86_64.whl", {13}),
        ("p-1-cp314-abi3-manylinux_2_17_x86_64.whl", {14}),
        ("p-1-cp312-cp312-manylinux_2_17_x86_64.whl", set()),
        ("p-1-cp314-cp314t-manylinux_2_17_x86_64.whl", set()),
        ("p-1-cp313-cp313.cp314-manylinux_2_17_x86_64.whl", {13}),
    ],
)
def test_the_wheel_s_tags_say_which_pythons_it_serves(wheel, minors) -> None:
    assert {minor for minor in MINORS if _serves(wheel, "manylinux", "x86_64", minor)} == minors


# Each vendored key file's primary keys, by v4 fingerprint, as their vendors publish them. GitHub's file holds its
# keyring as GitHub ships it: the key of 2022, expired 2026-09-05, which apt ignores, and the one after it (both named
# in cli/cli#13118 and in the Linux install page of its repository).
KEYS = {
    # Anthropic's Claude Code release key, which signs each release's manifest from 2.1.89
    # (https://code.claude.com/docs/en/setup, "Binary integrity and code signing").
    "roles/claude_code/files/claude-code.asc": {"31DDDE24DDFAB679F42D7BD2BAA929FF1A7ECACE"},
    "roles/dev_tools/files/docker.asc": {"9DC858229FC7DD38854AE2D88D81803C0EBFCD88"},
    "roles/dev_tools/files/github-cli.asc": {
        "2C6106201985B60E6C7AC87323F3D4EA75716059",
        "7F38BBB59D064DBCB3D84D725612B36462313325",
    },
    "roles/dev_tools/files/nodesource.asc": {"6F71F525282841EEDAF851B42F59B5F99B1BE0B4"},
    # Ubuntu's cloud image key, which signs SHA256SUMS: the copy with its 2025 SHA-512 self-signature, as
    # ubuntu-keyring and keyserver.ubuntu.com have it.
    "roles/proxmox_template/files/ubuntu-cloudimage.asc": {"D2EB44626FDDC30B513D5BB71A5D6C4C7DB87C81"},
    "roles/tailscale/files/tailscale.asc": {"2596A99EAAB33821893C0A79458CA832957F5868"},
}


def _dearmor(text: str) -> bytes:
    """Every ASCII-armored block of a key file, one after the other: the lines between each block's headers and its
    checksum. Nothing may stand outside a block, since apt and the verifier read the whole file - a key appended after
    the first block would be trusted as surely as the first."""
    lines = text.strip().splitlines()
    data, at = b"", 0
    while at < len(lines):
        if not lines[at].strip():
            at += 1
            continue
        assert lines[at].startswith("-----BEGIN PGP PUBLIC KEY BLOCK-----"), f"outside an armored block: {lines[at]}"
        end = next(i for i in range(at, len(lines)) if lines[i].startswith("-----END PGP PUBLIC KEY BLOCK-----"))
        body = lines[at + 1 : end]
        if "" in [line.strip() for line in body]:
            body = body[[line.strip() for line in body].index("") + 1 :]
        data += base64.b64decode("".join(line.strip() for line in body if not line.startswith("=")))
        at = end + 1
    return data


def _primary_fingerprints(data: bytes) -> set[str]:
    """Every primary key's (tag 6) v4 fingerprint: SHA-1 of 0x99, the packet's two-byte length and its body."""
    found, i = set(), 0
    while i < len(data):
        head = data[i]
        assert head & 0x80, f"no packet at byte {i}"
        if head & 0x40:
            tag, first = head & 0x3F, data[i + 1]
            if first < 192:
                length, i = first, i + 2
            elif first < 224:
                length, i = ((first - 192) << 8) + data[i + 2] + 192, i + 3
            else:
                assert first == 255, "a partial length, which a key packet never has"
                length, i = struct.unpack(">I", data[i + 2 : i + 6])[0], i + 6
        else:
            assert head & 3 != 3, "an indeterminate length, which a key file never has"
            tag, size = (head >> 2) & 0x0F, 1 << (head & 3)
            length, i = int.from_bytes(data[i + 1 : i + 1 + size]), i + 1 + size
        body = data[i : i + length]
        if tag == 6:
            assert body[0] == 4, "a primary key that is not version 4"
            found.add(hashlib.sha1(b"\x99" + struct.pack(">H", len(body)) + body).hexdigest().upper())
        i += length
    return found


def test_the_release_keys_the_roles_verify_by_are_the_pinned_ones() -> None:
    # The fingerprint a role finds its key by, and the one held here, are one.
    claude = yaml.safe_load((REPO / "roles" / "claude_code" / "vars" / "main.yml").read_text())
    template = yaml.safe_load((REPO / "roles" / "proxmox_template" / "defaults" / "main.yml").read_text())
    assert {claude["claude_code_release_fingerprint"]} == KEYS["roles/claude_code/files/claude-code.asc"]
    assert {template["proxmox_template_image_fingerprint"]} == KEYS[
        "roles/proxmox_template/files/ubuntu-cloudimage.asc"
    ]


def test_the_new_engine_verifies_by_the_pinned_files_and_fingerprints() -> None:
    # lib/claude_vm/vendors/keys.py, the table the new engine's verified downloads find a key by, names the files the
    # roles keep and the fingerprints held here, until the cutover moves the files and the table with them (K28).
    table = {key.file.relative_to(REPO).as_posix(): {key.fingerprint} for key in keys.KEYS.values()}
    assert set(table) == {
        "roles/claude_code/files/claude-code.asc",
        "roles/proxmox_template/files/ubuntu-cloudimage.asc",
    }
    for path, fingerprints in table.items():
        assert fingerprints == KEYS[path], path
        assert _primary_fingerprints(_dearmor((REPO / path).read_text())) == fingerprints, path


def test_every_vendored_signing_key_is_its_vendor_s() -> None:
    vendored = {path.relative_to(REPO).as_posix() for path in REPO.glob("roles/*/files/*.asc")}
    assert vendored == set(KEYS), "a key file was added or removed: pin its fingerprints here, from its vendor's page"
    for path, fingerprints in KEYS.items():
        assert _primary_fingerprints(_dearmor((REPO / path).read_text())) == fingerprints, path


def test_a_key_appended_to_a_vendored_file_is_found(tmp_path) -> None:
    # The roles hand apt, and the verifier, the whole file: a second block is a second trusted key.
    first = (REPO / "roles" / "tailscale" / "files" / "tailscale.asc").read_text()
    second = (REPO / "roles" / "dev_tools" / "files" / "docker.asc").read_text()
    both = _primary_fingerprints(_dearmor(first + "\n" + second))
    assert both == KEYS["roles/tailscale/files/tailscale.asc"] | KEYS["roles/dev_tools/files/docker.asc"]
