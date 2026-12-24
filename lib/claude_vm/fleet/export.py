"""init --export: one age file whose plaintext is a tar of the fleet's files that travel, its vault sealed to a key
made for that export alone, its hops' host keys (HOP_KEYS) and a manifest (§16.9); a control VM's scheduled export is
the same file of CONTROLLER_TOP and the fleet's folder (folder, §16.11). `write` makes it, `O_EXCL` at 0600;
`read(source, keys, ask)` is its one reader, bytes in and the members by name out, writing nothing; `export` is the
handler cli/dispatch.py hands init --export to. Every refusal is a `Refused`, one sentence that says no secret."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import stat
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from claude_vm.fleet import files, hosts, machines, overrides, paths, record, sealed, taken
from claude_vm.schema import patterns, printer
from claude_vm.schema.printer import said
from claude_vm.schema.words import EXITS, PLACEHOLDER, Line
from claude_vm.secret import Secret
from claude_vm.text import one_line, plain_text

PROGRAM_ROOT = Path(__file__).resolve().parents[3]
FORMAT = 1
MODE = "standalone"
CONTROLLER = "controller"
MANIFEST = "manifest.json"
KEY = "export.key"
HOP_KEYS = "hop_keys"
TOP = (MANIFEST, KEY, record.FILE, sealed.FILE, overrides.SETTINGS, machines.FILE, HOP_KEYS)
NEEDED = (MANIFEST, KEY, record.FILE, sealed.FILE)
SERVICE_STORE = "service.sqlite.gz"
KEYS_STORE = "keys.json"
AUDIT_HEAD = "audit.json"
CONTROLLER_TOP = (MANIFEST, SERVICE_STORE, KEYS_STORE, AUDIT_HEAD)
VM_HOST_KEYS = "vm_host_keys"  # §16.11
KEYS_IDENTITY = "keys_identity"  # §16.11
CONTROLLER_KEPT = (*CONTROLLER_TOP, VM_HOST_KEYS, KEYS_IDENTITY)
TAKEN = taken.FILE
FOLDER_KEPT = (record.FILE, overrides.SETTINGS, machines.FILE, HOP_KEYS, TAKEN)  # §16.11
HOST_FILES = (hosts.HOST_FILE, overrides.SETTINGS, hosts.ANCHOR, hosts.STAGED)
HOST_MEMBER = re.compile(
    rf"{overrides.HOSTS}/(?:{patterns.PATTERNS['current_host'].text})/(?:{'|'.join(map(re.escape, HOST_FILES))})"
)
BLOCK = 512
MOST_MEMBER = sealed.MOST
MOST_STORE = 512 << 20
MOST_PACKED = MOST_STORE + (MOST_STORE >> 6)
GZIP = b"\x1f\x8b\x08"
CHUNK = 1 << 20
MOST_ENTRIES = 1024
MOST_TOTAL = 8 << 20
MOST_SOURCE = MOST_PACKED + 2 * MOST_TOTAL
NAME_SAID = 100
AGE = b"age-encryption.org/v1\n"
PASSPHRASE = b"-> scrypt "
FACTOR = re.compile(rb"-> scrypt [A-Za-z0-9+/]{22} ([1-9][0-9]?)\Z")
USTAR = b"ustar\x00"

NOT_OPENED = "error: the export does not open with the passphrase given: nothing is read"
NOT_OPENED_HERE = (
    "error: the export's work factor, 2^{factor}, which the computer that sealed it set by how fast it was, is more"
    " than this computer opens now: it is busy, so run it again once it is not, or slower, so open it on a computer"
    " about as fast: nothing is read"
)
NOT_YOURS = "error: the export is sealed to a key, and none of the keys here opens it: nothing is read"
NO_PASSPHRASE = "error: the export is sealed with a passphrase, and none was given: nothing is read"
NO_TERMINAL = (
    "error: {export} asks for the export's passphrase twice at a terminal, and none is here: seal it to a key instead,"
    " {recipient}"
)
NO_PROMPT = (
    "error: {export} asks for the export's passphrase twice at a terminal, and --no-prompt asks nothing: seal it to a"
    " key instead, {recipient}"
)
ASK = "The export's passphrase, typed hidden, then Enter: "
AGAIN = "The same passphrase again: "
EMPTY = "error: an empty passphrase seals nothing: no export is written"
DIFFER = "error: the two passphrases differ: no export is written"
WRITTEN = "Wrote {target}: the fleet's files and its secrets, sealed {how}. Keep it apart from this computer."
UNKEYED = (
    "Your known-hosts files hold no SSH host key for the hop of the host {host}, so the export carries none for it,"
    " and a controller refuses that hop rather than trust its first use: connect to the host once with ssh from this"
    " computer, then write the export again."
)
AUTHORITY_ALONE = (
    "Your known-hosts files trust the hop of the host {host} through a @cert-authority line alone, which the export"
    " does not carry, so a controller refuses that hop: the export carries a host's own keys, never an authority."
)
DIRECT = (
    " This computer reaches {host}'s VMs direct, with no hop, so it matters only where the control VM, which goes by"
    " its own route, reaches them through the hop."
)
NOTHING = "Nothing was written."


class Refused(ValueError):
    """The export cannot be written or read as asked: the sentence says why, never a secret."""


def _said(found: str | os.PathLike[str]) -> str:
    return plain_text(os.fspath(found))


def _file(found: Path) -> bytes | None:
    """found's bytes, never through a link; None where it is not there. Refused where it is no plain file, cannot be
    read, or is larger than an export carries."""
    try:
        handle = os.open(found, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    except OSError as error:
        why = "it is a link, which is never followed" if os.path.islink(found) else error.strerror or "unreadable"
        raise Refused(f"error: {_said(found)} cannot be read ({plain_text(why)}): no export is written") from None
    with os.fdopen(handle, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise Refused(f"error: {_said(found)} is no plain file: no export is written")
        data = stream.read(MOST_MEMBER + 1)
    if len(data) > MOST_MEMBER:
        raise Refused(f"error: {_said(found)} is larger than an export carries: no export is written")
    return data


def _host_folders(where: paths.Home) -> list[str]:
    """The names of the folders of fleet/hosts/ that are no dot-file, as hosts.Layout reads them; Refused for a link
    there or a folder whose name is no host's."""
    found = paths.fleet_dir(where) / overrides.HOSTS
    try:
        entries = sorted(os.scandir(found), key=lambda entry: entry.name)
    except FileNotFoundError:
        return []
    except NotADirectoryError:
        raise Refused(f"error: {_said(found)} is no folder: no export is written") from None
    names = []
    for entry in entries:
        if entry.name.startswith(".") or not (entry.is_dir() or entry.is_symlink()):
            continue
        if entry.is_symlink() or not patterns.full("current_host", entry.name):
            raise Refused(
                f"error: {_said(entry.path)} is no host's folder (a link, or a name no host has): move it away, then"
                " export again"
            )
        names.append(entry.name)
    return names


def _carried(where: paths.Home) -> dict[str, bytes]:
    """The fleet's files that travel, as they lie, by their member names: fleet.json, settings.yml and machines.yml
    where there, and each host's files (HOST_FILES) where there."""
    folder = paths.fleet_dir(where)
    found = {name: _file(folder / name) for name in (record.FILE, overrides.SETTINGS, machines.FILE)}
    carried = {name: data for name, data in found.items() if data is not None}
    for host in _host_folders(where):
        carried |= host_carried(where, host)
    return carried


def host_carried(where: paths.Home, host: str) -> dict[str, bytes]:
    """host's files at where (HOST_FILES) where there, as they lie, by their member names; Refused as _file."""
    folder = paths.fleet_dir(where) / overrides.HOSTS / host
    found = {f"{overrides.HOSTS}/{host}/{name}": _file(folder / name) for name in HOST_FILES}
    return {name: data for name, data in found.items() if data is not None}


def folder(where: paths.Home) -> dict[str, bytes]:
    """The fleet's folder as a controller holds it, by the member names its export carries them under (card L78):
    _carried's, with its hops' keys (HOP_KEYS) and the VMs taken (TAKEN) where there; Refused as _carried."""
    found = _carried(where)
    for name in (HOP_KEYS, TAKEN):
        data = _file(paths.fleet_dir(where) / name)
        found |= {} if data is None else {name: data}
    return found


def folder_member(name: str) -> bool:
    """Whether name is one of a fleet's folder's members a controller's export carries (folder)."""
    return name in FOLDER_KEPT or HOST_MEMBER.fullmatch(name) is not None


def folder_read(data: bytes) -> dict[str, bytes]:
    """The members of data, an archive of a fleet's folder (folder's, as archive writes it), held as an export's are;
    Refused where it holds one that is none of a folder's (folder_member)."""
    members = _members(data)
    other = next((name for name in members if not folder_member(name)), None)
    if other is not None:
        said_name = one_line(other, NAME_SAID)
        raise Refused(f"error: the fleet's folder holds {said_name}, which a folder never carries: nothing is read")
    return members


def listed(where: paths.Home) -> bytes | None:
    """The fleet's machines.yml as an export carries it (_file): its bytes, None where there is none, Refused where an
    export would refuse it; what control's run again sends the controller (card L69)."""
    return _file(paths.fleet_dir(where) / machines.FILE)


def folder_machines(folder: Mapping[str, bytes]) -> bytes | None:
    """The machines.yml a fleet's folder (folder's) holds, as it lies; None where it holds none (card L99a)."""
    return folder.get(machines.FILE)


def folder_listed(folder: Mapping[str, bytes]) -> str:
    """The SHA-256 of the machines.yml a fleet's folder (folder's) holds, in hex; "" where it holds none."""
    found = folder.get(machines.FILE)
    return "" if found is None else hashlib.sha256(found).hexdigest()


def listed_digest(where: paths.Home) -> str:
    """The SHA-256 of the fleet's machines.yml as an export carries it (listed), in hex; "" where there is none, Refused
    where an export would refuse it (review 663's M7)."""
    found = listed(where)
    return "" if found is None else hashlib.sha256(found).hexdigest()


def hop_keys(where: paths.Home, environ: Mapping[str, str] | None = None) -> tuple[bytes, tuple[str, ...]]:
    """The public SSH host keys of each host's hop, as the person's own known-hosts files hold them under the name ssh
    dials (`[address]:port` off port 22), none an @revoked line names, one line each, `<host> <type> <base64>`; and
    a sentence for each host with none (UNKEYED, AUTHORITY_ALONE where a CA alone vouches for it), DIRECT after it where
    this computer reaches its VMs with vm_ssh_route: direct (_direct, card L67, review 684's D5). Writes nothing."""
    from claude_vm.ssh import hostkeys, runner

    layout = hosts.Layout(where, environ)
    datas: list[bytes] = []
    for path in runner.PERSONS_KNOWN_HOSTS:
        with contextlib.suppress(OSError):
            datas.append((paths.user_home(environ) / path.relative_to("~")).read_bytes())
    lines: list[str] = []
    said: list[str] = []
    for host in _host_folders(where):
        try:
            fields = layout.fields(host)
        except hosts.Refused:
            said.append(UNKEYED.format(host=host))
            continue
        name = fields.address if fields.ssh_port == 22 else f"[{fields.address}]:{fields.ssh_port}"
        revoked = {key for data in datas for key in hostkeys.marked_in(data, name, hostkeys.REVOKED)}
        found = list(dict.fromkeys(key for data in datas for key in hostkeys.keys_in(data, name) if key not in revoked))
        lines += [f"{host} {key.text}\n" for key in found]
        if not found:
            vouched = any(hostkeys.marked_in(data, name, hostkeys.AUTHORITY) for data in datas)
            direct = DIRECT if _direct(where, host, environ) else ""
            said.append(((AUTHORITY_ALONE if vouched else UNKEYED) + direct).format(host=host))
    return "".join(lines).encode("ascii"), tuple(said)


def _direct(where: paths.Home, host: str, environ: Mapping[str, str] | None) -> bool:
    """Whether vm_ssh_route resolves to direct for host's VMs at where: False where it cannot be read."""
    try:
        return overrides.resolve(where, host, environ=environ)["vm_ssh_route"].value == "direct"
    except (overrides.Refused, paths.Refused, KeyError, OSError):
        return False


def manifest(fleet: str | None, made: float, mode: str = MODE) -> bytes:
    """The manifest: the export's format, the fleet's ID (None for a controller's, which holds none yet), the mode it
    was made in, the program's version (the installed release's, or None for a checkout, which has none) and the time,
    never an address."""
    version = PROGRAM_ROOT.name if paths.kind(PROGRAM_ROOT) == "installed" else None
    manifest = {
        "format": FORMAT,
        "fleet": fleet,
        "mode": mode,
        "version": version,
        "made": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(made)),
    }
    return (json.dumps(manifest, indent=2) + "\n").encode("ascii")


def archive(members: Mapping[str, bytes], made: float) -> bytes:
    """members as a ustar archive, in their order, each a plain file at 0600 owned by nobody."""
    import tarfile

    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for name, data in members.items():
            entry = tarfile.TarInfo(name)
            entry.size, entry.mode, entry.mtime = len(data), paths.FILE_MODE, int(made)
            archive.addfile(entry, io.BytesIO(data))
    return out.getvalue()


def packed(data: bytes) -> bytes:
    """data, a control VM's store, gzip packed as SERVICE_STORE carries it, a CHUNK at a time."""
    import zlib

    packing = zlib.compressobj(6, zlib.DEFLATED, 31)
    view = memoryview(data)
    parts = [packing.compress(view[at : at + CHUNK]) for at in range(0, len(view), CHUNK)]
    return b"".join([*parts, packing.flush()])


def store_of(members: Mapping[str, bytes]) -> bytearray:
    """The store a control VM's export carries (SERVICE_STORE of members, read's), unpacked a CHUNK at a time into one
    buffer, MOST_STORE bytes at most; Refused as soon as it passes that, or where it is cut short or followed by what is
    no part of it."""
    import zlib

    unpacking = zlib.decompressobj(31)
    try:
        data = _unpacked(unpacking, members[SERVICE_STORE])
    except zlib.error:
        raise Refused(f"error: the export's {SERVICE_STORE} does not unpack: nothing is read") from None
    if data is None:
        raise Refused(f"error: the export's {SERVICE_STORE} unpacks past the {MOST_STORE} bytes read: nothing is read")
    if not unpacking.eof or unpacking.unused_data:
        raise Refused(f"error: the export's {SERVICE_STORE} is cut short or followed by more: nothing is read")
    return data


def _unpacked(unpacking: Any, packed: bytes) -> bytearray | None:
    """packed unpacked by unpacking a CHUNK at a time into one buffer; None once it passes MOST_STORE. A loop of its
    own, so that store_of's handler covers a raise at its back edge (tests/unit/test_aw_back_edges.py)."""
    data, given = bytearray(), packed
    while True:
        part = unpacking.decompress(given, CHUNK)
        data += part
        if len(data) > MOST_STORE:
            return None
        given = unpacking.unconsumed_tail
        if unpacking.eof or not (part or given):
            return data


def _recipient(text: str) -> object:
    """text, an age public key a person gave, as age's recipient; Refused where it is none."""
    pyrage = sealed.age()
    try:
        return pyrage.x25519.Recipient.from_str(text)
    except pyrage.RecipientError:
        raise Refused("error: --recipient is not an age public key: no export is written") from None


KEYED = "keyed_export"


def opens_with(target: Path, key: Secret) -> bool:
    """Whether the export at target, sealed to a recipient, opens with this computer's vault key, key: the key's
    public half is never made (tests/unit/test_aw_fleet_sealed.py)."""
    try:
        _opened(target.read_bytes(), [key], lambda: None)
    except (OSError, Refused):
        return False
    return True


def keyed(where: paths.Home) -> None:
    """That an export was sealed to this computer's vault key (KEYED) kept in the bootstrap's record, its path never,
    a record of that alone where there is none yet (review 645's M6): the controller's take then leaves the key."""
    record = paths.bootstrap_record(where)
    said: object
    try:
        said = json.loads(record.read_text(encoding="utf-8"))
    except FileNotFoundError:
        said = dict[str, object]()
    except (OSError, ValueError):
        return
    if isinstance(said, dict) and said.get(KEYED) is not True:
        files.write(record, json.dumps({**said, KEYED: True}, indent=2) + "\n")


def _sealed(plain: bytes, passphrase: Secret | None, recipient: str | None) -> bytes:
    """plain encrypted with passphrase, or to recipient."""
    pyrage = sealed.age()
    if recipient is not None:
        return pyrage.encrypt(plain, [_recipient(recipient)])
    assert passphrase is not None
    return pyrage.passphrase.encrypt(plain, passphrase.reveal())


def _written(target: Path, data: bytes) -> None:
    """data in a new file at target, O_EXCL and never through a link, at 0600 whatever the umask; on any raise, what
    was made is taken out."""
    try:
        handle = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, paths.FILE_MODE)
    except FileExistsError:
        raise Refused(f"error: {_said(target)} is there already, and an export never writes over a file") from None
    except OSError as error:
        why = plain_text(error.strerror or type(error).__name__)
        raise Refused(f"error: {_said(target)} cannot be made ({why}): no export is written") from None
    try:
        os.fchmod(handle, paths.FILE_MODE)
        _put(handle, memoryview(data))
        os.fsync(handle)
    except BaseException as error:
        os.close(handle)
        os.unlink(target)
        if isinstance(error, OSError):
            why = plain_text(error.strerror or type(error).__name__)
            raise Refused(f"error: {_said(target)} could not be written ({why}): nothing is left there") from None
        raise
    os.close(handle)


# §16.8
def _put(handle: int, view: memoryview) -> None:
    """view written to handle whole."""
    while view:
        view = view[os.write(handle, view) :]


def work_tree(folder: Path) -> str | None:
    """The top of the git work tree folder lies in, as git reads it from there (`rev-parse --show-toplevel`, as
    engine/mcp.py reads a project's), no GIT_ variable of the run's steering it; None where it lies in none."""
    import subprocess

    environ = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    try:
        ran = subprocess.run(
            ["git", "-C", os.fspath(folder), "rev-parse", "--show-toplevel"],
            env=environ,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None
    top = ran.stdout.strip()
    return top if ran.returncode == 0 and top else None


def _outside(target: Path, place: str | os.PathLike[str]) -> str:
    """A path for target's file outside place, as a refusal names one: in the person's home folder, else beside
    place."""
    home = Path.home()
    return _said((Path(place).parent if paths.inside(home, place) else home) / target.name)


def checked(where: paths.Home, target: Path) -> record.FleetRecord:
    """The record of the fleet at where, once target is a place an export may be written: not there, and in neither
    the fleet's folder nor a git work tree, which a person copies or a commit may publish. Refused, saying a place
    outside, where it is none, or where there is no fleet; a fleet of machines alone, with no host's folder, as one
    with hosts (card L71)."""
    found = record.read(where)
    if found is None:
        raise Refused(f"error: {_said(record.path(where))} is not there: there is no fleet here to export")
    if os.path.lexists(target):
        raise Refused(f"error: {_said(target)} is there already, and an export never writes over a file")
    folder = paths.fleet_dir(where)
    if paths.inside(target, folder):
        raise Refused(
            f"error: {_said(target)} is in the fleet's folder, which a person copies and may publish: write the export"
            f" outside it, such as {_outside(target, folder)}"
        )
    top = work_tree(target.parent)
    if top is not None:
        raise Refused(
            f"error: {_said(target)} is in the git work tree {_said(top)}, which a commit may publish: write the"
            f" export outside it, such as {_outside(target, top)}"
        )
    return found


def _bounded(members: Mapping[str, bytes]) -> None:
    """Refused where members are more, or more bytes, than read takes back: an export it would refuse is never made."""
    if len(members) > MOST_ENTRIES or sum(map(len, members.values())) > MOST_TOTAL:
        raise Refused(
            f"error: the fleet's files come to more than an export carries ({MOST_ENTRIES} files, {MOST_TOTAL} bytes"
            " in all): no export is written"
        )


def write(
    where: paths.Home,
    key: Secret,
    target: Path,
    *,
    passphrase: Secret | None = None,
    recipient: str | None = None,
    environ: Mapping[str, str] | None = None,
) -> tuple[str, ...]:
    """The export of the fleet at where, its vault opened with key and its hops' keys read (hop_keys), written to
    target: sealed with passphrase, or to recipient, one of them. Returns hop_keys' sentence for each host whose hop
    has no key carried. Refused, nothing left at target, where the fleet cannot be read whole or past read's bounds,
    or target is a place checked refuses."""
    if (passphrase is None) == (recipient is None):
        raise ValueError("an export is sealed with a passphrase or to a recipient: one of them")
    found = checked(where, target)
    made = time.time()
    own = Secret(str(sealed.age().x25519.Identity.generate()))
    members = {MANIFEST: manifest(found.fleet, made), KEY: (own.reveal() + "\n").encode("ascii")}
    members[sealed.FILE] = sealed.sealed_to(where, key, own)
    members.update(_carried(where))
    hops, unkeyed = hop_keys(where, environ)
    members.update({HOP_KEYS: hops} if hops else {})
    _bounded(members)
    _written(target, _sealed(archive(members, made), passphrase, recipient))
    return unkeyed


def _octal(field: bytes) -> int | None:
    text = field.rstrip(b"\x00 ").lstrip(b" ")
    return int(text, 8) if re.fullmatch(rb"[0-7]{1,12}", text) else None


def _entry(header: bytes) -> tuple[str, int]:
    """A ustar header's member name and size; Refused where it is no plain file's header at a name an export holds."""
    if header[257:263] != USTAR or _octal(header[148:156]) != sum(header[:148]) + 8 * 32 + sum(header[156:]):
        raise Refused("error: the export holds what is no archive's entry this program writes: nothing is read")
    name, prefix = header[:100].split(b"\x00", 1)[0], header[345:500].split(b"\x00", 1)[0]
    whole = (prefix + b"/" + name if prefix else name).decode("ascii", "replace")
    said_name = one_line(whole, NAME_SAID)
    kind = header[156:157]
    if kind in (b"1", b"2"):
        raise Refused(f"error: the export holds {said_name}, a link, which an export never holds: nothing is read")
    if kind not in (b"0", b"\x00"):
        raise Refused(f"error: the export holds {said_name}, which is no plain file: nothing is read")
    if whole not in TOP and whole not in CONTROLLER_KEPT and not folder_member(whole):
        raise Refused(f"error: the export holds {said_name}, which an export never carries: nothing is read")
    size = _octal(header[124:136])
    if size is None or size > (MOST_PACKED if whole == SERVICE_STORE else MOST_MEMBER):
        raise Refused(f"error: the export holds {said_name}, larger than an export carries: nothing is read")
    return whole, size


def _members(plain: bytes) -> dict[str, bytes]:
    """The archive plain's members by name, each held as _entry holds it, once, its padding zero, all within
    MOST_TOTAL, and nothing but zero blocks, two at least, after the last."""
    found: dict[str, bytes] = {}
    view, length = memoryview(plain), len(plain)
    at = total = 0
    while plain.count(0, at, at + BLOCK) != BLOCK:
        if length - at < BLOCK or len(found) == MOST_ENTRIES:
            raise Refused("error: the export ends before its archive does, or holds more than an export does")
        name, size = _entry(bytes(view[at : at + BLOCK]))
        total += 0 if name == SERVICE_STORE else size
        start, padded = at + BLOCK, -(-size // BLOCK) * BLOCK
        if name in found or total > MOST_TOTAL or length - start < size:
            raise Refused(f"error: the export holds {name} twice, cut short, or past its bound: nothing is read")
        if plain.count(0, start + size, start + padded) != min(length, start + padded) - (start + size):
            raise Refused(f"error: the export pads {name} with what is no zero: nothing is read")
        found[name] = bytes(view[start : start + size])
        at = start + padded
    if length - at < 2 * BLOCK or plain.count(0, at) != length - at:
        raise Refused("error: the export holds what follows its archive's end, or no whole end: nothing is read")
    return found


def vm_host_keys_member(hosts: Mapping[str, str]) -> bytes:
    """hosts, each VM's public host key "<type> <base64>" by its identity, as VM_HOST_KEYS holds them: one known-hosts
    line each, in the identities' order. ValueError where an identity or a key is of no such form."""
    from claude_vm import checks
    from claude_vm.ssh import hostkeys

    lines = []
    for identity, key in sorted(hosts.items()):
        if not checks.HOST_KEY_ALIAS_RE.fullmatch(identity) or hostkeys.parse(key).text != key:
            raise ValueError("a VM's host key is filed by its identity alone, as one key's type and base64")
        lines.append(f"{identity} {key}\n")
    return "".join(lines).encode()


def vm_host_keys(members: Mapping[str, bytes]) -> dict[str, str]:
    """Each VM's public host key "<type> <base64>" by its identity, as members' VM_HOST_KEYS holds them: {} where
    the export holds none (one written before it carried them). Refused where a line is not one vm_host_keys_member
    writes or names an identity twice."""
    from claude_vm import checks
    from claude_vm.ssh import hostkeys

    found: dict[str, str] = {}
    for line in members.get(VM_HOST_KEYS, b"").decode("utf-8", "replace").splitlines():
        identity, _, key = line.partition(" ")
        try:
            held = hostkeys.parse(key).text
        except ValueError:
            held = None
        if held != key or not checks.HOST_KEY_ALIAS_RE.fullmatch(identity) or identity in found:
            raise Refused(f"error: the export's {VM_HOST_KEYS} holds a line that is no VM's host key: nothing is read")
        found[identity] = key
    return found


def manifest_of(members: Mapping[str, bytes]) -> dict[str, object]:
    """The manifest members hold, as JSON's object; {} where there is none or it is no object."""
    try:
        loaded = json.loads(members[MANIFEST].decode("utf-8")) if MANIFEST in members else None
    except (UnicodeDecodeError, ValueError, RecursionError):
        loaded = None
    return loaded if isinstance(loaded, dict) else {}


def _held(members: Mapping[str, bytes]) -> None:
    """Refused where a member every export of its mode holds is missing, one of the other mode's is there, or the
    manifest is none this program reads."""
    manifest = manifest_of(members)
    mode = manifest.get("mode", MODE)
    needed, other = (CONTROLLER_TOP, ()) if mode == CONTROLLER else (NEEDED, (*CONTROLLER_KEPT[1:], TAKEN))
    missing = [name for name in needed if name not in members]
    if missing:
        raise Refused(f"error: the export lacks {', '.join(missing)}, which every export holds: nothing is read")
    if mode not in (MODE, CONTROLLER):
        raise Refused(f"error: the export's {MANIFEST} is no manifest this program reads: nothing is read")
    crossed = [
        name
        for name in members
        if name in other or (mode == CONTROLLER and name not in CONTROLLER_KEPT and not folder_member(name))
    ]
    if crossed:
        said_name = one_line(crossed[0], NAME_SAID)
        raise Refused(
            f"error: the export holds {said_name}, which an export of its mode never carries: nothing is read"
        )
    number = manifest.get("format")
    if not isinstance(number, int) or isinstance(number, bool) or number < 1:
        raise Refused(f"error: the export's {MANIFEST} is no manifest this program reads: nothing is read")
    if number > FORMAT:
        raise Refused(
            f"error: the export is in format {number}, where this program reads {FORMAT} at most:"
            f" {record.way_out('it')}"
        )
    if mode == CONTROLLER and not members[SERVICE_STORE].startswith(GZIP):
        raise Refused(f"error: the export's {SERVICE_STORE} is no store gzip packed: nothing is read")
    fleet = manifest.get("fleet")
    if mode == CONTROLLER and fleet is None:
        return
    if not isinstance(fleet, str) or not patterns.full("fleet_id", fleet):
        raise Refused(f"error: the export's {MANIFEST} names no fleet's ID: nothing is read")


def _opened(source: bytes, keys: Sequence[Secret], ask: Callable[[], Secret | None]) -> bytes:
    """source's plaintext: with the passphrase ask gives where it is sealed with one, else with the first of keys."""
    pyrage = sealed.age()
    lines = source.split(b"\n", 2)
    if len(lines) > 1 and lines[1].startswith(PASSPHRASE):
        passphrase = ask()
        if passphrase is None:
            raise Refused(NO_PASSPHRASE)
        try:
            return sealed.by_passphrase(source, passphrase.reveal())
        except sealed.Excessive:
            factor = FACTOR.match(lines[1])
            raise Refused(NOT_OPENED if factor is None else NOT_OPENED_HERE.format(factor=int(factor[1]))) from None
        except pyrage.DecryptError:
            raise Refused(NOT_OPENED) from None
    try:
        identities = [pyrage.x25519.Identity.from_str(key.reveal()) for key in keys]
    except pyrage.IdentityError:
        raise Refused("error: a key given to open the export is not an age key: nothing is read") from None
    if not identities:
        raise Refused(NOT_YOURS)
    try:
        return pyrage.decrypt(source, identities)
    except pyrage.DecryptError:
        raise Refused(NOT_YOURS) from None


def read(source: bytes, keys: Sequence[Secret], ask: Callable[[], Secret | None]) -> dict[str, bytes]:
    """The members of the export source, by name: opened with the passphrase ask gives where it is sealed with one,
    else with the first of keys that opens it. Refused, nothing returned, where none opens it, or an entry, a size, a
    name or the manifest is none an export holds. Writes nothing."""
    return read_digested(source, keys, ask)[0]


def read_digested(
    source: bytes, keys: Sequence[Secret], ask: Callable[[], Secret | None]
) -> tuple[dict[str, bytes], str]:
    """read's members, with the SHA-256 of the archive they were read from, which only a key that opens it knows."""
    import hashlib

    if len(source) > MOST_SOURCE or not source.startswith(AGE):
        raise Refused("error: the file is no export: no age file of an export's size")
    plain = _opened(source, keys, ask)
    members = _members(plain)
    _held(members)
    return members, hashlib.sha256(plain).hexdigest()


def _asked(fd: int, typed: Callable[[int, str], str]) -> Secret:
    """The export's passphrase, typed twice at the terminal fd, hidden; Refused where it is empty or the two differ."""
    first = typed(fd, ASK)
    if not first:
        raise Refused(EMPTY)
    if typed(fd, AGAIN) != first:
        raise Refused(DIFFER)
    return Secret(first)


def _refused(sentence: str) -> int:
    print(f"error: {sentence.removeprefix('error: ')}", file=sys.stderr)
    return EXITS["refused"]


def export(run: Any, **values: Any) -> int:
    """init --export's handler: under the fleet's lock, held exclusively as init's every mode holds it, the target
    checked, then the passphrase asked twice at a terminal unless --recipient names a key, then the export written.
    The exit status."""
    from claude_vm.fleet import editor, vault_verb, vaultkey
    from claude_vm.hosts import model
    from claude_vm.runs import ask, locks

    given, recipient = str(values["export"]), values.get("recipient")
    fd = None
    if recipient is None:
        fd = None if values.get("no_prompt") is True else ask.terminal()
        if fd is None:
            filled = {"export": Line("init", {"export": PLACEHOLDER})}
            filled["recipient"] = Line("init", {"export": PLACEHOLDER, "recipient": PLACEHOLDER})
            return _refused(said(NO_PROMPT if values.get("no_prompt") is True else NO_TERMINAL, filled))
    target = Path(os.path.abspath(os.path.expanduser(given)))
    unkeyed: tuple[str, ...] = ()
    try:
        vaultkey.undumpable()
        home = paths.home(PROGRAM_ROOT, os.environ)
        with locks.exclusive(paths.state(home), printer.line("init", {"export": given}, refused=False)):
            opened = vault_verb.open_vault(None)
            checked(opened.home, target)
            passphrase = None
            if fd is not None:
                with editor.quit_as_ctrl_c():
                    passphrase = _asked(fd, vault_verb._typed)
            unkeyed = write(opened.home, opened.key, target, passphrase=passphrase, recipient=recipient)
            if recipient is not None and opens_with(target, opened.key):
                keyed(opened.home)
    except KeyboardInterrupt:
        print(NOTHING, file=sys.stderr)
        return EXITS["cancelled"]
    except model.Refused as refused:
        for note in refused.notes:
            print(f"{note.level}: {note.text}", file=sys.stderr)
        return _refused(str(refused))
    except (Refused, locks.Held, *vault_verb.REFUSALS) as refused:
        return _refused(str(refused))
    how = f"to {recipient}" if recipient else "with your passphrase"
    print(WRITTEN.format(target=_said(target), how=how))
    for line in unkeyed:
        print(f"warning: {line}", file=sys.stderr)
    return EXITS["done"]
