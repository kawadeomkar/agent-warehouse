"""A machine's SSH host key: a key line parsed, filed under the machine's identity in the product's own known-hosts
file, and taken at a first connection from a scratch file of its own (docs/architecture/engine/6-ssh.md §16.6).

A machine is named by its identity, `agent-warehouse-<its SMBIOS UUID>` (`checks.HOST_KEY_ALIAS_RE`), which Proxmox
holds and the machine cannot change, or for a machine listed in machines.yml `agent-warehouse-machine-<its name>`
(`runner.LISTED_IDENTITY`), never by the address it reports or is listed at: no function here takes an address but
`keys_in`, which reads a text it is handed for a name, as ssh looks one up, and files nothing. `parse`
holds one line of a public key, `<type> <base64> [comment]`, to a type OpenSSH files (`checks.KNOWN_KEY_TYPES`) and to a
body that is base64 (`checks.KNOWN_KEY_RE`) of a key of that very type; `line` is the known-hosts line under an
identity. `kept` reads the product's file (`runner.KNOWN_HOSTS`) as `ssh` reads it - a plain name, a list of patterns,
or a name `ssh` hashed (`HashKnownHosts`), as a person's own `ssh` writes there for the editor's alias - and returns the
keys filed under the identity. `file` adds the line under the file's short lock (runs/locks.py's), only where no key of
that type is filed for the identity, and raises `Changed` where another is: a changed key is a person's decision. A
VM's line is never replaced or removed, so a deleted VM's key stays under an identity no VM made later has; a listed
machine keeps its name when it is installed again, so `replace` puts the key it answers with in place of the old, on a
person's yes to both, and nothing here ever removes a line otherwise.

A first connection (`runner.Target`'s `first_use`) takes the key into a scratch file that `fresh` makes empty, 0600, in
a directory of the run's; `taken` reads back exactly the one line `ssh` wrote there under the identity, and the caller
files it with `file`, after showing it where it asks a person (an adopted machine's question). Every other connection
checks the product's file strictly (`StrictHostKeyChecking=yes`, `UpdateHostKeys=no`), so `ssh` can neither add to it
nor replace a line in it. The person's own known-hosts files are never opened here.

Standard library only. Nothing is started, and nothing of a key's line is quoted in a message: a machine supplied it.
"""

from __future__ import annotations

import base64
import binascii
import dataclasses
import hashlib
import hmac
import os
import re
import shlex
import struct
import tempfile
from pathlib import Path

from claude_vm import checks
from claude_vm.fleet import paths
from claude_vm.ssh import runner

# The start of a name ssh hashed (HashKnownHosts): |1|<base64 of a 20-byte salt>|<base64 of HMAC-SHA1(salt, name)>.
HASHED = "|1|"
REVOKED = "@revoked"
AUTHORITY = "@cert-authority"
# The most of a scratch file that is read: one line ssh wrote, a key of 16384 bits among them, fits many times over.
SCRATCH_MOST = 64 * 1024
# The scratch file's name in the run's directory, after the machine's identity, so two first uses never share one.
SCRATCH_PREFIX = "known_hosts-"
# A key's body as base64: KNOWN_KEY_RE's characters, in groups of four as base64 has them.
_BASE64 = re.compile(r"(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?")
_SSH_FAMILIES = {
    "ED25519": "ssh-ed25519",
    "RSA": "ssh-rsa",
    "ECDSA": "ecdsa",
    "ED25519-SK": "sk-ssh-ed25519@openssh.com",
    "ECDSA-SK": "sk-ecdsa-sha2-nistp256@openssh.com",
}
_OFFERED = re.compile(
    r"The fingerprint for the (?P<kind>[A-Z0-9-]+) key sent by the remote host is"
    r"\s+(?P<fingerprint>SHA256:[A-Za-z0-9+/]{43})"
)


class Refused(ValueError):
    """A key line, an identity, a scratch file or a path this module does not take, said by what is wrong: nothing was
    filed."""


class Changed(Exception):
    """A key offered for an identity under which another key of its type is filed: nothing was filed or replaced, since
    a changed key is a person's decision."""

    def __init__(self, path: Path | str, identity: str, filed: tuple[Key, ...], offered: Key) -> None:
        self.path, self.identity, self.filed, self.offered = Path(path), identity, filed, offered
        fingerprints = tuple(key.fingerprint for key in filed)
        super().__init__(changed(path, identity, fingerprints, offered.fingerprint, offered.type))


def changed(
    path: Path | str, identity: str, filed: tuple[str, ...], offered: str = "", kind: str = "", way: str = ""
) -> str:
    """Changed's sentence: the kind of key offered and its fingerprint where they are known, the fingerprints path
    files under identity, and the line to change, path as a person types it in a shell (~/ left to the shell); or,
    where way is given, a listed machine's: way, the command that replaces its key on a person's yes."""
    identity = _identity(identity)
    where = str(path)
    where = "~/" + shlex.quote(where[2:]) if where.startswith("~/") else shlex.quote(where)
    said = f"the host key of {identity} is not the one {path} holds for it"
    if filed and not offered:
        said = f"the host key of {identity} is not {', '.join(filed)}, which {path} holds for it"
    elif offered:
        said = f"the {kind} host key of {identity} is {offered}, where {path} holds {', '.join(filed)} for it"
    if way:
        return (
            f"{said}: nothing was filed. A listed machine's key changes when it is installed again, or when something"
            f" else answers at its address; if you know why it changed, {way}"
        )
    return (
        f"{said}: nothing was filed. A machine's key changes when it is made again, or renamed before a configure or"
        " its image set it to keep its keys, or when something else answers at its address; if you know why it"
        f" changed, put the new key in place of the old on the line that begins {identity} in {where}"
    )


def met(path: Path | str, identity: str, said: str, way: str = "") -> str:
    """changed's sentence for a key ssh refused as another than the one path files under identity, the key it was
    offered read from ssh's own words, said; way as changed's."""
    identity = _identity(identity)
    found = _OFFERED.search(said)
    try:
        keys = kept(path, identity)
    except Refused:
        keys = ()
    family = _SSH_FAMILIES.get(found["kind"], "") if found is not None else ""
    filed = tuple(key.fingerprint for key in (tuple(k for k in keys if _family(k.type) == family) or keys))
    if found is None or not filed:
        return changed(path, identity, filed, way=way)
    return changed(path, identity, filed, found["fingerprint"], found["kind"], way)


@dataclasses.dataclass(frozen=True)
class Key:
    """A public host key: its type, as OpenSSH names it, and its body, the base64 of a key of that type."""

    type: str
    body: str

    def __post_init__(self) -> None:
        if not isinstance(self.type, str) or self.type not in checks.KNOWN_KEY_TYPES:
            raise Refused(f"a host key's type is one OpenSSH files: {', '.join(sorted(checks.KNOWN_KEY_TYPES))}")
        if not isinstance(self.body, str) or not _named_in(self.body, self.type):
            raise Refused(f"a host key's body is the base64 of a {self.type} key")

    @property
    def text(self) -> str:
        """The key as a known-hosts line carries it after the name: `<type> <base64>`."""
        return f"{self.type} {self.body}"

    @property
    def fingerprint(self) -> str:
        """The key's fingerprint as ssh shows one: SHA256: and the digest of its body, in base64 with no padding."""
        digest = hashlib.sha256(base64.b64decode(self.body)).digest()
        return "SHA256:" + base64.b64encode(digest).decode().rstrip("=")


def _named_in(body: str, kind: str) -> bool:
    """Whether body is base64 (KNOWN_KEY_RE's characters, padded as base64 is) of a key blob whose first field, as
    OpenSSH writes every public key, is the name of the key's type, kind."""
    if not checks.KNOWN_KEY_RE.fullmatch(body) or not _BASE64.fullmatch(body):
        return False
    try:
        blob = base64.b64decode(body, validate=True)
    except (binascii.Error, ValueError):
        return False
    if len(blob) < 4:
        return False
    (size,) = struct.unpack(">I", blob[:4])
    return blob[4 : 4 + size] == kind.encode() and len(blob) > 4 + size


def _family(kind: str) -> str:
    """What a key's type is when a changed key is looked for: the three ECDSA curves count as one, since a machine
    whose ECDSA key now has another curve has changed its key."""
    return "ecdsa" if kind.startswith("ecdsa-sha2-") else kind


def parse(text: str) -> Key:
    """One line of a public key, `<type> <base64>` and a comment or none, as a `.pub` file or ssh-keyscan has it:
    refused where it is more than one line or holds a character that is not printable, where its first word is no type
    OpenSSH files (an option of an authorized_keys line, a known-hosts line's name or marker), or where its body is not
    the base64 of a key of that type. The comment is left off."""
    if not isinstance(text, str):
        raise Refused("a host key is one line of text")
    if not text.isprintable():
        raise Refused("a host key is one line of printable text: this one has a line break or a control character")
    fields = text.split()
    if len(fields) < 2:
        raise Refused("a host key is its type and its body, and a comment or none")
    if fields[0] not in checks.KNOWN_KEY_TYPES:
        raise Refused(
            "a host key's line starts with its type, one OpenSSH files"
            f" ({', '.join(sorted(checks.KNOWN_KEY_TYPES))}): no option, name or marker before it"
        )
    return Key(fields[0], fields[1])


def _identity(identity: object) -> str:
    """A machine's identity, a VM's or a listed machine's (runner.is_identity): never an address."""
    if not runner.is_identity(identity):
        raise Refused(f"{identity!r} is not a machine's identity, {runner.IDENTITY_WORDS}")
    assert isinstance(identity, str)
    return identity


def _key(key: object) -> Key:
    if not isinstance(key, Key):
        raise Refused("a host key is filed as a Key, made by parse")
    return key


def line(identity: str, key: Key) -> str:
    """The known-hosts line that files key under identity, with no line end: `<identity> <type> <base64>`."""
    return f"{_identity(identity)} {_key(key).text}"


def _real(path: Path | str) -> Path:
    """path with ~ expanded, absolute, by its real path where it is a link or lies under one."""
    found = Path(path).expanduser()
    if not found.is_absolute():
        raise Refused(f"{path} is no absolute path")
    return found.resolve()


def _persons(path: Path | str) -> bool:
    """Whether path is one of the person's own known-hosts files, by their real paths."""
    return _real(path) in {_real(persons) for persons in runner.PERSONS_KNOWN_HOSTS}


def _product(path: Path | str) -> Path:
    """The product's known-hosts file at path, with ~ expanded: never one of the person's own."""
    if _persons(path):
        raise Refused(
            f"{path} is your own known-hosts file, which the product never writes, and reads only to show what it holds"
            " beside a first use's fingerprint"
        )
    return Path(path).expanduser()


def _names(field: str, identity: str) -> bool:
    """Whether a known-hosts line's first field names identity, as ssh reads one: a name ssh hashed (HASHED), or names
    and patterns split by commas, with * and ? as wildcards, in any case, and one that starts with ! excluding."""
    if field.startswith(HASHED):
        # As ssh compares one: the name hashed again with the field's salt, the whole field written out again.
        salt_text = field[len(HASHED) :].partition("|")[0]
        try:
            salt = base64.b64decode(salt_text, validate=True)
        except (binascii.Error, ValueError):
            return False
        if len(salt) != hashlib.sha1().digest_size:
            return False
        digest = hmac.new(salt, identity.encode(), "sha1").digest()
        again = f"{HASHED}{base64.b64encode(salt).decode()}|{base64.b64encode(digest).decode()}"
        return hmac.compare_digest(field.encode(), again.encode())
    named = False
    for pattern in field.split(","):
        excluded = pattern.startswith("!")
        shape = "".join(".*" if ch == "*" else "." if ch == "?" else re.escape(ch) for ch in pattern[excluded:].lower())
        if re.fullmatch(shape, identity, re.S):
            if excluded:
                return False
            named = True
    return named


def _lines(data: bytes) -> list[bytes]:
    """data's lines as ssh reads a known-hosts file: split at a newline alone, each with its own end where it has
    one."""
    parts = data.split(b"\n")
    return [part + b"\n" for part in parts[:-1]] + ([parts[-1]] if parts[-1] else [])


def _fields(line: bytes) -> list[str]:
    """line's fields as ssh reads a known-hosts line: split at runs of spaces and tabs alone, its end of line off."""
    words = re.split(rb"[ \t]+", line.rstrip(b"\r\n").strip(b" \t"))
    return [word.decode("utf-8", errors="replace") for word in words if word]


def _keys_in(data: bytes, identity: str, marker: str = "") -> tuple[Key, ...]:
    """The keys of data's lines (_lines) that file a key under identity, in their order and each once: a comment, a
    marker's line (AUTHORITY, REVOKED) but marker's where one is given, a type OpenSSH does not file here and a body
    that is not one are passed over, as ssh passes them."""
    found: list[Key] = []
    for each in _lines(data):
        fields = _fields(each)
        if marker:
            fields = fields[1:] if fields[:1] == [marker] else []
        if len(fields) < 3 or fields[0].startswith(("#", "@")) or not _names(fields[0], identity):
            continue
        try:
            key = Key(fields[1], fields[2])
        except Refused:
            continue
        if key not in found:
            found.append(key)
    return tuple(found)


def keys_in(text: bytes, name: str) -> tuple[Key, ...]:
    """The keys text, a known-hosts file's bytes, files under name as ssh looks a host up there, lowercased first: for a
    person's own file read beside a first use's fingerprint, an address among the names. Reads and files nothing."""
    return _keys_in(text, name.lower())


def marked_in(text: bytes, name: str, marker: str) -> tuple[Key, ...]:
    """keys_in's keys of marker's lines alone (REVOKED, AUTHORITY): for an export's hops' keys, none @revoked names
    carried and a hop a CA alone vouches for said as such (fleet/export.py's hop_keys). Reads and files nothing."""
    return _keys_in(text, name.lower(), marker)


def _read(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return b""
    except OSError as error:
        raise Refused(f"{path} cannot be read ({error.strerror or error})") from None


def kept(path: Path | str, identity: str) -> tuple[Key, ...]:
    """The keys the product's known-hosts file at path files under identity, as ssh would find them: none where the
    file is not there. Never one of the person's own files."""
    identity = _identity(identity)
    return _keys_in(_read(_product(path)), identity)


def file(path: Path | str, identity: str, key: Key, state: Path | str) -> bool:
    """File key under identity in the product's known-hosts file at path, under its short lock in the state folder
    state's locks/: True where its line was added, False where that key was filed already. Where another
    key of its type is filed for the identity, `Changed` is raised and the file is left as it was, byte for byte.
    Nothing is ever replaced or removed: the line is added at the file's end, which is made 0600 where it is not
    there, its folder 0700 where that is not there either."""
    from claude_vm.runs import locks

    identity, key, where = _identity(identity), _key(key), _product(path)
    where.parent.mkdir(mode=paths.DIR_MODE, exist_ok=True)
    with locks.short(state, where):
        data = _read(where)
        filed = _keys_in(data, identity)
        if key in filed:
            return False
        same = tuple(other for other in filed if _family(other.type) == _family(key.type))
        if same:
            raise Changed(path, identity, same, key)
        added = ("\n" if data and not data.endswith(b"\n") else "") + line(identity, key) + "\n"
        _append(where, added.encode())
    return True


def replace(path: Path | str, identity: str, old: tuple[Key, ...], new: Key, state: Path | str) -> bool:
    """new filed under identity, a listed machine's, in place of old, the keys the product's file at path files under
    it, which a person was shown beside new and said yes to: True where the file changed. Under file's lock, written
    whole by a rename, 0600. Refused for a VM's identity, where the file's keys under it are not old, or where a line
    of old's names more than identity; the file left as it was."""
    from claude_vm.runs import locks

    identity, key, where, old = _identity(identity), _key(new), _product(path), tuple(map(_key, old))
    if runner.is_vm(identity):
        raise Refused(f"{identity} is a VM's identity, whose key is never replaced: no VM made later has it")
    with locks.short(state, where):
        data = _read(where)
        filed = _keys_in(data, identity)
        if filed == (key,):
            return False
        if set(filed) != set(old):
            raise Refused(f"{path} files other keys under {identity} than the ones shown: nothing was replaced")
        kept: list[bytes] = []
        for each in _lines(data):
            fields = _fields(each)
            if len(fields) >= 3 and fields[1:3] in [k.text.split(" ") for k in old] and _names(fields[0], identity):
                if fields[0] != identity and not fields[0].startswith(HASHED):
                    raise Refused(f"a line of {path} files {identity}'s key under more names: change it by hand")
                continue
            kept.append(each)
        body = b"".join(kept)
        body += (b"\n" if body and not body.endswith(b"\n") else b"") + line(identity, key).encode() + b"\n"
        _whole(_real(where), body)
    return True


def _whole(where: Path, data: bytes) -> None:
    """data in place of where, by a file beside it, 0600, flushed and renamed over it."""
    handle, name = tempfile.mkstemp(dir=where.parent, prefix=f".{where.name}.")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, where)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def _append(where: Path, data: bytes) -> None:
    """data written at the end of where, made 0600 where it is not there, and flushed to disk."""
    handle = os.open(where, os.O_WRONLY | os.O_APPEND | os.O_CREAT, paths.FILE_MODE)
    try:
        while data:
            data = data[os.write(handle, data) :]
        os.fsync(handle)
    finally:
        os.close(handle)


def _scratch(path: Path | str) -> Path:
    """A scratch file's path, with ~ expanded: never the product's known-hosts file or one of the person's own."""
    if _real(path) == _real(runner.KNOWN_HOSTS) or _persons(path):
        raise Refused(f"{path} is a known-hosts file that is kept, never a first use's scratch file")
    return Path(path).expanduser()


def fresh(directory: Path | str, identity: str) -> Path:
    """An empty scratch file, mode 0600, in directory (the run's own), named for identity: the one a first connection's
    ssh may add one line to, and the path a first use's Target names. Refused where one is there already."""
    identity = _identity(identity)
    scratch = _scratch(_real(directory) / f"{SCRATCH_PREFIX}{identity}")
    try:
        handle = os.open(scratch, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, paths.FILE_MODE)
    except FileExistsError:
        raise Refused(f"{scratch} is there already, where a first use's scratch file is made fresh") from None
    try:
        os.fchmod(handle, paths.FILE_MODE)
    finally:
        os.close(handle)
    return scratch


def seeded(path: Path | str, identity: str, key: Key) -> None:
    """key under identity added to the scratch file at path, which fresh made: a first use then checks the machine
    against a key filed elsewhere strictly, taking none."""
    _append(_scratch(path), f"{line(_identity(identity), _key(key))}\n".encode())


def taken(path: Path | str, identity: str) -> Key:
    """The key a first connection's ssh wrote into the scratch file at path: exactly one line, under identity - by its
    name or as ssh hashes it - and the key's type and body alone, as ssh writes one. A file with no line, more than one,
    a line under another name or more than one, or a line that is no key OpenSSH files is refused, and nothing is filed:
    the caller files the key this returns with `file`."""
    identity = _identity(identity)
    scratch = _scratch(path)
    try:
        handle = os.open(scratch, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        raise Refused(f"{path} is not there: no first connection wrote a host key, and nothing was filed") from None
    except OSError as error:
        # A link where the scratch file goes (ELOOP under O_NOFOLLOW), or a file this account may not read.
        raise Refused(f"{path} cannot be read as a scratch file ({error.strerror}): nothing was filed") from None
    with os.fdopen(handle, "rb") as stream:
        data = stream.read(SCRATCH_MOST + 1)
    if len(data) > SCRATCH_MOST:
        raise Refused(f"{path} holds more than a first connection writes: nothing was filed")
    try:
        text = data.decode("ascii")
    except UnicodeDecodeError:
        raise Refused(f"{path} holds what a first connection never writes: nothing was filed") from None
    lines = text.removesuffix("\n").split("\n") if text else []
    if not lines:
        raise Refused(f"the first connection to {identity} wrote no host key into {path}: nothing was filed")
    if len(lines) > 1:
        raise Refused(f"{path} holds {len(lines)} lines, where a first connection writes one: nothing was filed")
    fields = lines[0].split(" ")
    if len(fields) != 3 or fields[0].startswith("@"):
        raise Refused(
            f"the line in {path} is not a known-hosts line as a first connection writes one: nothing was filed"
        )
    name = fields[0]
    if name != identity and not (name.startswith(HASHED) and _names(name, identity)):
        raise Refused(f"the line in {path} files a key under another name than {identity}: nothing was filed")
    try:
        return Key(fields[1], fields[2])
    except Refused:
        raise Refused(f"the line in {path} holds no key OpenSSH files: nothing was filed") from None
