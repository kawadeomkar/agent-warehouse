"""The seed ISO of a base template built through the API (§16.4, "The seed ISO"): `user_data()` and `meta_data()`
give the build's cloud-init inputs, `build(user, meta)` the ISO 9660 volume labelled `cidata` with Joliet and Rock
Ridge names, the same bytes for the same inputs, as a `Seed` with its SHA-256; `seed_name` and `image_name` name a
file on a storage by its digest, ValueError for one not 64 lower-case hex digits. pycdlib, a dependency of every
install's, is imported by `build` alone."""

from __future__ import annotations

import dataclasses
import hashlib
import io
import re
import sys
import threading
import time
import types

LABEL = "cidata"
CLOCK = 1765670400.0
SEAL = "/usr/local/sbin/aw-seal"
DIGEST = re.compile(r"[0-9a-f]{64}")
PACKAGE = re.compile(r"[a-z0-9][a-z0-9+.-]{1,99}")
AGENT = "qemu-guest-agent"
_WRITING = threading.Lock()

USER_DATA = f"""#cloud-config
users: []
package_update: true
packages: [{{packages}}]
write_files:
  - path: {SEAL}
    permissions: '0700'
    content: |
      #!/bin/sh
      rm -f /etc/ssh/ssh_host_*
      cloud-init clean --logs --machine-id --seed || exit 1
      rm -f {SEAL}
      systemctl poweroff
runcmd:
  - [systemctl, enable, --now, qemu-guest-agent]
  - [systemd-run, --no-block, --unit=aw-seal, --property=After=cloud-final.service, {SEAL}]
"""


@dataclasses.dataclass(frozen=True)
class Seed:
    """The volume's bytes and their SHA-256, in lower-case hex."""

    data: bytes
    digest: str

    @property
    def name(self) -> str:
        return seed_name(self.digest)


def user_data(packages: tuple[str, ...] = (AGENT,)) -> bytes:
    """The build's cloud-config: packages installed, the guest agent among them, and enabled, then the seal, run once
    cloud-init has ended, which removes the host keys, cleans cloud-init's state and the machine ID, removes itself and
    powers off; where the clean fails it stops there, and the VM runs on. ValueError for packages without the agent, or
    a name that is no Debian package's."""
    if AGENT not in packages or not all(isinstance(each, str) and PACKAGE.fullmatch(each) for each in packages):
        raise ValueError(f"a seed installs {AGENT}, and each package by its Debian name")
    return USER_DATA.format(packages=", ".join(packages)).encode()


def meta_data(user: bytes) -> bytes:
    """The meta-data for user, its instance ID made from user's SHA-256."""
    return f"instance-id: aw-build-{hashlib.sha256(user).hexdigest()}\nlocal-hostname: aw-build\n".encode()


def build(user: bytes, meta: bytes) -> Seed:
    """The volume that carries user as `user-data` and meta as `meta-data`, each date in it CLOCK's in UTC."""
    import pycdlib

    with _WRITING:
        modules = _pycdlib_modules()
        try:
            _clocked(modules, _FIXED)
            data = _written(pycdlib, user, meta)
        finally:
            _clocked(modules, time)
    return Seed(data, hashlib.sha256(data).hexdigest())


_FIXED = types.SimpleNamespace(
    time=lambda: CLOCK,
    localtime=time.gmtime,
    gmtime=time.gmtime,
    strftime=time.strftime,
    strptime=time.strptime,
    struct_time=time.struct_time,
)


def _pycdlib_modules() -> list[types.ModuleType]:
    return [
        module
        for name, module in list(sys.modules.items())
        if (name == "pycdlib" or name.startswith("pycdlib.")) and getattr(module, "time", None) is time
    ]


def _clocked(modules: list[types.ModuleType], clock: object) -> None:
    for module in modules:
        setattr(module, "time", clock)  # noqa: B010


def _written(pycdlib: types.ModuleType, user: bytes, meta: bytes) -> bytes:
    iso = pycdlib.PyCdlib()
    iso.new(interchange_level=3, joliet=3, rock_ridge="1.09", vol_ident=LABEL)
    for name, data in (("meta-data", meta), ("user-data", user)):
        iso.add_fp(
            io.BytesIO(data),
            len(data),
            "/" + name.upper().replace("-", "_") + ".;1",
            rr_name=name,
            joliet_path="/" + name,
        )
    written = io.BytesIO()
    iso.write_fp(written)
    iso.close()
    return written.getvalue()


def seed_name(digest: str) -> str:
    """The seed's file name on an `iso` storage."""
    return f"aw-seed-{_held(digest)}.iso"


def image_name(digest: str) -> str:
    """The cloud image's file name on an `import` storage, which takes a name ending `.qcow2`."""
    return f"aw-image-{_held(digest)}.qcow2"


def _held(digest: str) -> str:
    if not DIGEST.fullmatch(digest):
        raise ValueError(f"{digest!r} is no SHA-256: 64 lower-case hex digits")
    return digest
