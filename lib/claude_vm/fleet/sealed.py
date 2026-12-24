"""The vault: `fleet/vault.age`, one age file of the fleet's named secrets, encrypted whole (docs/architecture/
§16.9).

The file's plaintext is one JSON document, `{"format": <n>, "secrets": {"<entry>": "<value>"}, "host_keys":
{"<identity>": ["<type> <base64>"]}}`: the vault's format, each secret under its entry (fleet/secrets.py: its name, or
`<name>@<host>` for a host's own) with its value, and, from format 2, each VM's SSH host keys under its identity (from
format 3 a listed machine's too), kept by `keep_host_keys` where none are and carried on by every other write; only a
listed machine's are replaced, by `replace_host_keys`, on a person's yes to both keys, and none is ever removed. It is
encrypted whole with age, armored, to the X25519 recipient that is the public half of the key the caller hands in, so
that no value can be read, or swapped for another, inside it without that key, or its public half, which nothing writes
or says (below). `read` decrypts the whole file and returns the map, each value a `Secret`; every write encrypts the
whole map again. The plaintext is never on disk: it is made and read in memory, and the file a write leaves, and the
scratch file beside it while it writes, hold the ciphertext alone.

**The key's public half is as good as the key for writing.** age seals to it and says nothing of who sealed, so one who
held it and could write the fleet's folder could seal a vault of their own that opens with the key: a Tailscale auth key
of theirs, say, which every new VM would then join with. The vault is left so, since one who can write that folder can
already change the fleet's settings and its host's address, and the public half is never kept: `_seal` alone makes it,
to hand it to age in the one call that seals, and no module writes or prints it (tests/unit/test_aw_fleet_sealed.py's
scan, with every public half a case makes looked for in its files and its output).

The key is the caller's to find (fleet/vaultkey.py) and is handed in as a `Secret` that holds an age identity
(`AGE-SECRET-KEY-1...`): this module never looks for one, keeps one or says one.

**The record's number is the most the vault may be in.** `fleet.json` numbers the vault (record.py's
`stores["vault"]`), and that is the number `record.refuse_newer` reads against what this program reads (record.py's
`KNOWN`): a vault newer than this program reads is refused by name before anything is decrypted. The vault's own
`format` may sit at or below it and is read, since a newer program reads every older format: a newer program's first
run raises the record over a vault an older one wrote and converts nothing (record.py's `raised`). One above it is
refused by name, with the way out of the program that runs (record.py's `way_out`). A write holds the lock record.write
holds for `fleet.json`, `fleet.json`'s short lock, across reading `fleet.json`, opening the vault there and replacing
it, and writes the vault at `fleet.json`'s number: the first write after a raise lifts the file to the record's
number, and no write of the vault changes `fleet.json`. A vault is always beside its fleet's record: with no
`fleet.json` there is no vault to read, make or write.

**A write needs the key that opens what is there.** `create(where, key)` writes an empty map where there is no vault
yet; `write(where, key, secrets, expect=...)` replaces the map whole, only while the vault still holds `expect`, the map
the caller read, compared under the lock: a caller that read before another's put is refused (`Changed`) and the put
kept; `put` and `remove` change one entry of the map they read under the lock. Each opens the vault there with the key
under the lock before it writes, so a key that no longer opens it (a rotation came between, D13) reads nothing and
writes nothing. Every name is held to the closed list and every value to its kind before anything is written. The file
is replaced through `files.write`: written beside it, flushed and renamed over it, a new one at 0600 and one that is
there keeping its mode, so that a writer killed part way leaves the old vault whole; each write takes out, under the
lock, the scratch file such a writer left (`files.sweep`), a whole vault sealed to the key of its day. `reseal` seals
the whole map to a new key, for vaultkey.py's `rotate`; `sealed_to` seals it to another key in memory alone, for an
export (fleet/export.py), and writes no vault: under the lock it takes out such a scratch file, as each write does.

Every refusal is a `Refused`, one sentence that names the file and never a value, nor anything of the plaintext but an
entry the list holds; the key is said by nothing. `pyrage` is imported only inside the functions that need it, and
`_plain` and `_identity` alone read a `Secret`'s value (tests/unit/test_aw_guards.py's REVEALS).
"""

from __future__ import annotations

import contextlib
import json
import os
from collections.abc import Callable, Generator, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Protocol, cast

from claude_vm import checks
from claude_vm.fleet import files, paths, record, secrets
from claude_vm.secret import Secret
from claude_vm.text import plain_text

# The vault's file, in the fleet's folder, which a person copies to a second computer.
FILE = "vault.age"
# The most of vault.age that is read, and that a write makes: a vault is a few kilobytes.
MOST = 1 << 20
# How an armored age file begins.
ARMOR = b"-----BEGIN AGE ENCRYPTED FILE-----"
HOST_KEYS_FROM = 2
MACHINE_KEYS_FROM = 3
EXCESSIVE = "Excessive work"
TRIES = 8
PAUSE = 0.25


class Identity(Protocol):
    """An age X25519 identity, pyrage's: its public half is the recipient a vault is sealed to."""

    def to_public(self) -> object: ...


class _Identities(Protocol):
    def from_str(self, text: str, /) -> Identity: ...

    def generate(self) -> Identity: ...


class _Recipients(Protocol):
    def from_str(self, text: str, /) -> object: ...


class _X25519(Protocol):
    @property
    def Identity(self) -> _Identities: ...

    @property
    def Recipient(self) -> _Recipients: ...


class _Passphrase(Protocol):
    def encrypt(self, data: bytes, passphrase: str, /) -> bytes: ...

    def decrypt(self, data: bytes, passphrase: str, /) -> bytes: ...


class Age(Protocol):
    """What of pyrage the vault calls, an export (export.py) and a save sealed at a controller (guest/export.py): its
    passphrase, a person's public key and a stream's."""

    @property
    def x25519(self) -> _X25519: ...

    @property
    def passphrase(self) -> _Passphrase: ...

    @property
    def RecipientError(self) -> type[Exception]: ...

    @property
    def IdentityError(self) -> type[Exception]: ...

    @property
    def DecryptError(self) -> type[Exception]: ...

    def decrypt(self, data: bytes, identities: Sequence[Identity], /) -> bytes: ...

    def encrypt(self, data: bytes, recipients: Sequence[object], /, armored: bool = False) -> bytes: ...

    def encrypt_io(self, reader: object, writer: object, recipients: Sequence[object], /) -> None: ...

    def decrypt_io(self, reader: object, writer: object, identities: Sequence[object], /) -> None: ...


def age() -> Age:
    """pyrage, imported here, as `Age` says it: its compiled module declares no types (§16.9)."""
    import pyrage

    return cast("Age", pyrage)


class Excessive(Exception):
    """age refused a passphrase's scrypt work factor on every try, as past what it measured this computer opens."""


def by_passphrase(data: bytes, passphrase: str) -> bytes:
    """data opened with passphrase, tried again PAUSE s apart, TRIES in all, while age refuses its scrypt work factor
    at once as past what it measures this computer opens at that moment, under load above all (§16.9): Excessive where
    every try was, age's DecryptError where the passphrase does not open it."""
    import time

    pyrage = age()
    for tried in range(TRIES):
        if tried:
            time.sleep(PAUSE)
        try:
            return pyrage.passphrase.decrypt(data, passphrase)
        except pyrage.DecryptError as error:
            if EXCESSIVE not in str(error):
                raise
    raise Excessive


# The vault cannot be read or written as asked: the sentence says why, never a value or the key. One class with the
# closed list's refusals (secrets.py), so that a caller catches every refusal of the vault's as one.
Refused = secrets.Refused


class Unreadable(Refused):
    """What is there is no vault this program reads, or does not open with the key: nothing is written over it."""


class Newer(Unreadable):
    """The vault, or its fleet's record, is in a format newer than this program reads, or the vault in one above the
    record's."""


class NotOpened(Unreadable):
    """The vault does not open with the key given: it is sealed to another key, or it was changed after it was written,
    which age does not tell apart. fleet/vaultkey.py says it of the place the key came from."""


class Changed(Refused):
    """The vault no longer holds the map a write was given as read: another writer came between, and nothing is
    written. Read it again: its own class, so that a caller offers its change again on this refusal alone."""


@dataclass(frozen=True)
class _Held:
    """What a vault holds: each secret by its entry, and each machine's SSH host keys by its identity."""

    secrets: dict[str, Secret]
    host_keys: dict[str, tuple[str, ...]]


def path(where: paths.Home) -> Path:
    """vault.age's place: the top of the fleet's folder, beside fleet.json."""
    return paths.fleet_dir(where) / FILE


def _said(found: Path) -> str:
    return plain_text(str(found))


def _identity(key: Secret) -> Identity:
    """key's age identity; Refused where it holds none. One of the two readers of a Secret's value here."""
    if not isinstance(key, Secret):
        raise TypeError(f"the vault's key is a Secret, not a {type(key).__name__}")
    pyrage = age()
    try:
        return pyrage.x25519.Identity.from_str(key.reveal())
    except pyrage.IdentityError:
        raise Refused("error: the key given for the vault is not an age key: nothing is read or written") from None


def _plain(entry: str, value: Secret) -> str:
    """value's plain text, held to the kind of entry's row: Refused, never saying it, where it is not one. The other
    reader of a Secret's value here, for the plaintext alone."""
    each, _owner = secrets.parsed(entry)
    if not isinstance(value, Secret):
        raise TypeError(f"the vault's values are each a Secret, not a {type(value).__name__}")
    text = value.reveal()
    if not secrets.held(each, text):
        raise Refused(f"error: that value of {entry} is not {secrets.KINDS[each.kind].said}: nothing is written")
    return text


def _checked(given: Mapping[str, Secret]) -> dict[str, Secret]:
    """given held to the closed list and each value to its kind, as a map of its own; Refused says the first entry or
    value that is not."""
    if not isinstance(given, Mapping):
        raise TypeError(f"the vault's secrets are a mapping, not a {type(given).__name__}")
    checked = {}
    for entry, value in given.items():
        _plain(entry, value)
        checked[entry] = value
    return checked


def _number(where: paths.Home) -> int:
    """fleet.json's number for the vault, held to what this program reads. Refused where there is no fleet.json;
    Newer where it, or the vault it numbers, is newer than this program reads; Unreadable where it is no record."""
    try:
        found = record.read(where)
    except record.Newer as error:
        raise Newer(str(error)) from None
    except record.Refused as error:
        raise Unreadable(str(error)) from None
    if found is None:
        raise Refused(
            f"error: {_said(record.path(where))} is not there: a vault is kept beside its fleet's record, so there is"
            " no vault to read or write"
        )
    refusal = record.refuse_newer(found, {"vault": record.KNOWN["vault"]})
    if refusal is not None:
        raise Newer(refusal)
    return found.stores["vault"]


def _host_keys(given: object, number: int) -> dict[str, tuple[str, ...]] | None:
    """given as each machine's host keys (`<type> <base64>`) by its identity, a VM's, or from MACHINE_KEYS_FROM a
    listed machine's (runner.is_identity), in a vault of format number; None where it is no such map."""
    from ..ssh import runner

    if not isinstance(given, Mapping):
        return None
    for identity, keys in given.items():
        if not runner.is_identity(identity) or (number < MACHINE_KEYS_FROM and not runner.is_vm(identity)):
            return None
        if not isinstance(keys, (list, tuple)) or not keys:
            return None
        for key in keys:
            kind, _, body = key.partition(" ") if isinstance(key, str) else ("", "", "")
            if kind not in checks.KNOWN_KEY_TYPES or not checks.KNOWN_KEY_RE.fullmatch(body):
                return None
    return {identity: tuple(keys) for identity, keys in given.items()}


def _contents(found: Path, text: bytes, number: int) -> _Held:
    """What the vault's plaintext holds, in a format at or below number, fleet.json's, and held to the closed list;
    Newer where its format is above number, Unreadable where it is no vault's."""
    said = _said(found)
    try:
        data = json.loads(text.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise Unreadable(f"error: {said} opens, and what it holds is no vault's: it does not read as JSON") from None
    if not isinstance(data, dict):
        raise Unreadable(f"error: {said} opens, and what it holds is no vault's: it is not a mapping")
    given = data.get("format")
    if not isinstance(given, int) or isinstance(given, bool) or given < 1:
        raise Unreadable(f"error: {said} opens, and what it holds is no vault's: it has no format number")
    if given > number:
        raise Newer(
            f"error: {said} holds the vault in format {given}, where {record.FILE} numbers it {number} at most, so"
            f" nothing is read or written: {record.way_out('it')}"
        )
    keyed = given >= HOST_KEYS_FROM
    if set(data) != {"format", "secrets", *(["host_keys"] if keyed else [])} or not isinstance(data["secrets"], dict):
        raise Unreadable(
            f"error: {said} opens, and what it holds is no vault of format {given}: it is the format number"
            f"{',' if keyed else ' and'} the map of secrets{' and the map of host keys' if keyed else ''}, and nothing"
            " else"
        )
    host_keys = _host_keys(data.get("host_keys", {}), given)
    if host_keys is None:
        raise Unreadable(f"error: {said} holds what the vault never keeps: a host key, or its machine, that is not one")
    found_map = {}
    for entry, value in data["secrets"].items():
        try:
            each, _owner = secrets.parsed(entry)
        except secrets.Refused as error:
            said_why = str(error).removeprefix("error: ")
            raise Unreadable(f"error: {said} holds what the vault never keeps: {said_why}") from None
        if not isinstance(value, str) or not secrets.held(each, value):
            raise Unreadable(f"error: {said} holds {entry}, whose value is not {secrets.KINDS[each.kind].said}")
        found_map[entry] = Secret(value)
    return _Held(found_map, host_keys)


def _data(found: Path) -> bytes | None:
    """What found holds, read no further than a byte past MOST; None where there is no vault."""
    try:
        with open(found, "rb") as stream:
            return stream.read(MOST + 1)
    except FileNotFoundError:
        return None
    except IsADirectoryError:
        raise Unreadable(f"error: {_said(found)} is not a vault: it is a folder") from None


def _decrypted(found: Path, data: bytes, identity: Identity) -> bytes:
    """The plaintext of data, found's; NotOpened where identity does not decrypt it, Unreadable where it is no age
    file a vault would be."""
    if len(data) > MOST:
        raise Unreadable(f"error: {_said(found)} is not a vault: it is larger than one is")
    if not data.startswith(ARMOR):
        raise Unreadable(f"error: {_said(found)} is not a vault: it is not an armored age file")
    pyrage = age()
    try:
        return pyrage.decrypt(data, [identity])
    except pyrage.DecryptError:
        raise NotOpened(
            f"error: {_said(found)} does not open with this key: it is sealed to another key, or it was changed after"
            " it was written, so nothing is read or written"
        ) from None


def _opened(where: paths.Home, identity: Identity, number: int | None = None) -> _Held | None:
    """What the vault at where holds, opened with identity; None where there is no vault. Where number is not given,
    the file is looked for before fleet.json's number is read: with no vault there is nothing to refuse."""
    found = path(where)
    data = _data(found)
    if data is None:
        return None
    if number is None:
        number = _number(where)
    return _contents(found, _decrypted(found, data, identity), number)


def _plaintext(held: _Held, number: int) -> bytes:
    """The vault's plaintext: its format and what it holds, in memory alone."""
    plain = {entry: _plain(entry, held.secrets[entry]) for entry in sorted(held.secrets)}
    document: dict[str, object] = {"format": number, "secrets": plain}
    if number >= HOST_KEYS_FROM:
        document["host_keys"] = held.host_keys
    return (json.dumps(document, indent=2, sort_keys=True) + "\n").encode("ascii")


def _seal(where: paths.Home, identity: Identity, held: _Held, number: int, *, kept: bool = True) -> bytes:
    """held encrypted whole to identity's recipient, armored, and, where kept, put in place of the vault: the
    sealed text."""
    pyrage = age()
    text = pyrage.encrypt(_plaintext(held, number), [identity.to_public()], armored=True)
    if len(text) > MOST:
        raise Refused(
            f"error: {_said(path(where))} would be larger than a vault is read at: nothing is written, and the vault"
            " is as it was"
        )
    if kept:
        files.write(path(where), text.decode("ascii"))
    return text


@contextlib.contextmanager
def _locked(where: paths.Home) -> Generator[int]:
    """fleet.json's short lock, which fleet.json's writer holds too, for the block: yields fleet.json's number
    for the vault, read under it. Refused where there is no fleet.json, before any folder is made, or where a link
    stands where the fleet's folder goes."""
    _number(where)
    found = path(where)
    try:
        files.folder(found.parent)
    except files.Unsafe as error:
        raise Refused(str(error)) from None
    from claude_vm.runs import locks

    with locks.short(paths.state(where), record.path(where)):
        files.sweep(found)
        yield _number(where)


@contextlib.contextmanager
def held(where: paths.Home) -> Generator[None]:
    """The vault's short lock for the block, the one each write holds: a reader that takes it waits out a write, a
    rotation's two renames among them (fleet/vaultkey.py)."""
    with _locked(where):
        yield


def _there(where: paths.Home, identity: Identity, number: int) -> _Held:
    """What the vault there holds, under the lock; Refused where there is none."""
    there = _opened(where, identity, number)
    if there is None:
        raise Refused(
            f"error: {_said(path(where))} is not there: the fleet has no vault yet, which is made with the fleet, so"
            " nothing is written"
        )
    return there


def create(where: paths.Home, key: Secret) -> None:
    """An empty vault at where, sealed to key: only where there is none, and beside the fleet's record."""
    identity = _identity(key)
    with _locked(where) as number:
        if os.path.lexists(path(where)):
            raise Refused(
                f"error: {_said(path(where))} is there already: a vault is made once, and nothing is written over it"
            )
        _seal(where, identity, _Held({}, {}), number)


def read(where: paths.Home, key: Secret) -> dict[str, Secret] | None:
    """The vault's map, each entry's value a Secret, opened with key; None where there is no vault. Takes no lock: a
    write replaces the file whole, so a reader finds the old vault or the new one."""
    found = _opened(where, _identity(key))
    return None if found is None else found.secrets


def digest(where: paths.Home) -> str:
    """The SHA-256 of the vault's file at where, in hex; "" where there is none (card L19c)."""
    import hashlib

    try:
        return hashlib.sha256(path(where).read_bytes()).hexdigest()
    except FileNotFoundError:
        return ""


def carried(data: bytes, key: Secret, number: int) -> tuple[dict[str, Secret], Mapping[str, tuple[str, ...]]]:
    """The secrets and host keys of an export's vault, data, opened with key in memory alone and held to number,
    its fleet.json's: what a controller's import puts into its key holder (card L19c). Refused as read refuses."""
    found = Path(FILE)
    held = _contents(found, _decrypted(found, data, _identity(key)), number)
    return held.secrets, held.host_keys


def host_keys(where: paths.Home, key: Secret) -> Mapping[str, tuple[str, ...]]:
    """Each machine's SSH host keys the vault holds (`<type> <base64>`), by its identity, read as `read` reads."""
    found = _opened(where, _identity(key))
    return {} if found is None else found.host_keys


def keep_host_keys(where: paths.Home, key: Secret, machine: str, keys: Sequence[str]) -> bool:
    """keys (`<type> <base64>`) kept in the vault under machine, an identity, where it holds none under it: whether
    they were written. Nothing is replaced. Refused where one is no host key, or fleet.json numbers the vault below
    the format that holds them."""
    identity, given = _identity(key), _host_keys({machine: keys}, MACHINE_KEYS_FROM)
    if given is None:
        raise Refused("error: that is no host key under a machine's identity: nothing is written")
    with _locked(where) as number:
        there = _there(where, identity, number)
        if machine in there.host_keys:
            return False
        _keyed(where, machine, number)
        _seal(where, identity, replace(there, host_keys={**there.host_keys, **given}), number)
        return True


def _keyed(where: paths.Home, machine: str, number: int) -> None:
    """Refused where a vault of format number holds no host key under machine's shape of identity."""
    from ..ssh import runner

    if number < HOST_KEYS_FROM:
        raise Refused(f"error: {_said(path(where))} is in format {number}, which holds no host keys")
    if number < MACHINE_KEYS_FROM and not runner.is_vm(machine):
        raise Refused(f"error: {_said(path(where))} is in format {number}, which holds no listed machine's host keys")


def replace_host_keys(where: paths.Home, key: Secret, machine: str, old: Sequence[str], keys: Sequence[str]) -> bool:
    """keys kept under machine, a listed machine's identity, in place of what the vault holds under it, which is old's
    or none: the keys a person was shown and said yes to replacing. Whether they were written. Refused for a VM's
    identity, whose key no later VM has, for another key held there, and below the format that holds them."""
    from ..ssh import runner

    identity, given = _identity(key), _host_keys({machine: keys}, MACHINE_KEYS_FROM)
    if given is None or runner.is_vm(machine):
        raise Refused("error: that is no host key under a listed machine's identity: nothing is written")
    with _locked(where) as number:
        there = _there(where, identity, number)
        held = set(there.host_keys.get(machine, ()))
        if held == set(given[machine]):
            return False
        if not held <= set(old):
            raise Refused(f"error: {_said(path(where))} holds another key for {machine} than the one replaced here")
        _keyed(where, machine, number)
        _seal(where, identity, replace(there, host_keys={**there.host_keys, **given}), number)
        return True


def opens(where: paths.Home, key: Secret) -> bool:
    """Whether key decrypts the vault at where, whatever it holds and whatever fleet.json numbers it, which a newer
    program may have changed since it was read; False where there is none."""
    found = path(where)
    try:
        data = _data(found)
        if data is None:
            return False
        _decrypted(found, data, _identity(key))
    except Refused:
        return False
    return True


def _same(found: Mapping[str, Secret], expect: Mapping[str, Secret]) -> bool:
    """Whether found and expect hold the same entries with the same values, compared by their plain text."""
    if found.keys() != expect.keys():
        return False
    return all(_plain(entry, found[entry]) == _plain(entry, expect[entry]) for entry in found)


def write(where: paths.Home, key: Secret, secrets_map: Mapping[str, Secret], *, expect: Mapping[str, Secret]) -> None:
    """The vault's map replaced whole by secrets_map, sealed to key, only while the vault still holds expect, the map
    the caller read (compare-and-swap, as the overrides' writer has): each entry of both held to the closed list and
    each value to its kind first, and the vault there opened with key and compared with expect under the lock before
    it is replaced. Changed, with nothing written, where another writer came between the caller's read and this."""
    identity = _identity(key)
    checked = _checked(secrets_map)
    expected = _checked(expect)
    with _locked(where) as number:
        there = _there(where, identity, number)
        if not _same(there.secrets, expected):
            raise Changed(
                f"error: {_said(path(where))} changed since it was read: nothing is written, so read it again"
            )
        _seal(where, identity, replace(there, secrets=checked), number)


def put(where: paths.Home, key: Secret, name: str, value: Secret, *, host: str | None = None) -> None:
    """One secret put in the vault, under its entry (secrets.entry: its name, with the host its scope names), the rest
    kept: a read and a write under one short lock."""
    identity = _identity(key)
    entry = secrets.entry(name, host=host)
    _plain(entry, value)
    with _locked(where) as number:
        there = _there(where, identity, number)
        there.secrets[entry] = value
        _seal(where, identity, there, number)


def reseal(where: paths.Home, key: Secret, new_key: Secret, *, then: Callable[[], None]) -> None:
    """The whole vault, opened with key under the short lock, sealed to new_key in its place, and then() called under
    the same lock once the new vault is there (vaultkey.rotate renames the new key's file). Refused, with nothing
    written, where key does not open it or there is none."""
    identity, new_identity = _identity(key), _identity(new_key)
    with _locked(where) as number:
        _seal(where, new_identity, _there(where, identity, number), number)
        then()


def sealed_to(where: paths.Home, key: Secret, new_key: Secret) -> bytes:
    """The whole vault, opened with key under the short lock, sealed to new_key in memory alone: an export's copy
    (fleet/export.py), at fleet.json's number. No vault is written, though the lock's sweep takes out a scratch file
    a killed write left; Refused where key does not open it or there is none."""
    identity, new_identity = _identity(key), _identity(new_key)
    with _locked(where) as number:
        return _seal(where, new_identity, _there(where, identity, number), number, kept=False)


def remove(where: paths.Home, key: Secret, name: str, *, host: str | None = None) -> bool:
    """One secret taken out of the vault, the rest kept: a read and a write under one short lock. Whether it was
    there; where it was not, nothing is written."""
    identity = _identity(key)
    entry = secrets.entry(name, host=host)
    with _locked(where) as number:
        there = _there(where, identity, number)
        if there.secrets.pop(entry, None) is None:
            return False
        _seal(where, identity, there, number)
        return True
