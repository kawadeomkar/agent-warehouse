"""The key holder's sealed store, one JSON document in its folder: each named secret its own age ciphertext to the
store's own recipient (never the vault's), kept in clear so a put needs no passphrase, and the identity wrapped by each
slot's secret (§16.11). So while sealed a writer of the file, the key holder's account or root, could replace a value or
put an older one back, or change the recipient to have later puts sealed to a key of its own until an unlock finds it;
it reads no value put before. age, the names and the atomic write are the base's."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Final, override

from claude_vm.control.service.api import Refused
from claude_vm.fleet import files, sealed, secrets
from claude_vm.fleet.registry import ValueRule
from claude_vm.schema import patterns
from claude_vm.secret import Secret

type Identity = sealed.Identity

FORMAT: Final = 1
FILE: Final = "store.json"
MOST: Final = 1 << 20
PASSPHRASE: Final = "passphrase"
MACHINE: Final = "machine"
SLOT: Final = re.compile(r"[a-z][a-z0-9-]{0,31}")
MEMBERS: Final = frozenset({"format", "recipient", "slots", "secrets"})
EXPORTED: Final = MEMBERS - {"recipient"}
AUDIT_TOKEN: Final = "audit_token"
PROBE_KEY: Final = "probe_key"
HOP_KEY: Final = "hop_key"
FLEET_KEY: Final = "fleet_ssh_key"
GITHUB_LOGIN: Final = "github_login"
GITHUB_ACCESS: Final = "github_access"
GITHUB_EXPIRES: Final = "github_expires"
GITHUB_REFUSED: Final = "github_refused"
GITHUB_DELIVERED: Final = "github_delivered"
GITHUB_APP_ID: Final = "github_app_id"
GITHUB_APP_KEY: Final = "github_app_key"
GITHUB_APP_STARTED: Final = "github_app_started"
UNEXPORTED: Final = frozenset(
    {GITHUB_LOGIN, GITHUB_ACCESS, GITHUB_EXPIRES, GITHUB_REFUSED, GITHUB_DELIVERED, GITHUB_APP_STARTED}
)
CHANGE_TOKEN: Final = "token"
MANAGED: Final = "claude_code_settings"
MANAGED_MOST: Final = 65_536
ARMOR: Final = "OPENSSH " + "PRIVATE KEY-----"
OPENSSH_KEY: Final = ValueRule(
    rf"-----BEGIN {ARMOR}\n[A-Za-z0-9+/=\n]{{1,16384}}-----END {ARMOR}\n?",
    "an OpenSSH private key as ssh-keygen writes one",
)
GH_HOSTS: Final = ValueRule(r"[\t\n -~]{1,16384}", "gh's hosts.yml as gh writes it, plain text of at most 16 KiB")
GH_EXPIRES: Final = ValueRule(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?Z", "an expiry as gh records it, in UTC"
)
DIGEST: Final = ValueRule(r"[0-9a-f]{64}", "a SHA-256 in hexadecimal")
APP_ID: Final = ValueRule(r"[1-9][0-9]{0,19}", "a GitHub App's numeric ID")
RSA_ARMOR: Final = "(?:RSA )?PRIVATE " + "KEY-----"
APP_KEY: Final = ValueRule(
    rf"-----BEGIN {RSA_ARMOR}\n[A-Za-z0-9+/=\n]{{1,16384}}-----END {RSA_ARMOR}\n?",
    "a GitHub App's private key as GitHub gives it, an RSA key in PEM",
)


@dataclass(frozen=True)
class Mapped(ValueRule):
    """A value the pattern matches whole that is JSON's text of an object (MANAGED's)."""

    @override
    def allows(self, value: str) -> bool:
        if not super().allows(value):
            return False
        try:
            return isinstance(json.loads(value), dict)
        except ValueError:
            return False


SETTINGS: Final = Mapped(
    rf"\{{[ -~]{{0,{MANAGED_MOST - 2}}}\}}", "claude_code_settings as JSON's compact text of an object, 64 KiB at most"
)
SPENT: Final = "spent"
START: Final = r"([0-9a-f]{64}) ([0-9]{1,20}) ([01])"
STARTED: Final = ValueRule(
    rf"{START}|{SPENT}",
    "a start of the App's making: its state's SHA-256, its time and whether it replaces one; or spent",
)
DELIVERED: Final = ValueRule(
    r"[0-9a-f]{64}(?:\n[!-~]{1,255}){0,1024}", "a token's SHA-256, then each machine's key that took it, a line each"
)
ADDED: Final[Mapping[str, tuple[str, ValueRule]]] = MappingProxyType(
    {
        AUDIT_TOKEN: ("host", secrets.KINDS["uuid"]),
        PROBE_KEY: ("global", OPENSSH_KEY),
        HOP_KEY: ("global", OPENSSH_KEY),
        FLEET_KEY: ("global", OPENSSH_KEY),
        GITHUB_LOGIN: ("global", GH_HOSTS),
        GITHUB_ACCESS: ("global", secrets.KINDS["word"]),
        GITHUB_EXPIRES: ("global", GH_EXPIRES),
        GITHUB_REFUSED: ("global", DIGEST),
        GITHUB_DELIVERED: ("global", DELIVERED),
        GITHUB_APP_ID: ("global", APP_ID),
        GITHUB_APP_KEY: ("global", APP_KEY),
        GITHUB_APP_STARTED: ("global", STARTED),
        MANAGED: ("global", SETTINGS),
    }
)


class Unreadable(ValueError):
    """The store's file, or a value in it, is not what this code wrote: the sentence names no value."""


@dataclass(frozen=True)
class Kept:
    """A secret as the document keeps it: its version, from 1, and its ciphertext, armored."""

    version: int
    age: str


def rule(entry: object) -> ValueRule:
    """What a value of entry must be: entry a name of the vault's closed list or of ADDED, with its host where its
    scope is a host's; Refused secret.unknown for any other."""
    if not isinstance(entry, str):
        raise Refused("secret.unknown")
    name, at, owner = entry.partition(secrets.AT)
    added = ADDED.get(name)
    if added is None:
        try:
            return secrets.KINDS[secrets.parsed(entry)[0].kind]
        except secrets.Refused:
            raise Refused("secret.unknown") from None
    scope, held = added
    if (scope == "host") != bool(at) or (at and not patterns.full("current_host", owner)):
        raise Refused("secret.unknown")
    return held


def public(key: Secret) -> str:
    """The public line, "<type> <base64>", of key, an OpenSSH private key of ADDED's (OPENSSH_KEY)."""
    from cryptography.hazmat.primitives import serialization

    private = serialization.load_ssh_private_key(key.reveal().encode(), password=None)
    said = private.public_key().public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH)
    return said.decode("ascii")


class Store:
    """The store whose file is folder's FILE, sealed but where create or unlock gave it its identity, which it holds in
    memory alone."""

    def __init__(self, folder: Path, recipient: str | None, slots: Mapping[str, str], kept: Mapping[str, Kept]) -> None:
        self.path = folder / FILE
        self.recipient = recipient
        self.slots = dict(slots)
        self.kept = dict(kept)
        self._identity: Identity | None = None

    @classmethod
    def load(cls, folder: Path) -> Store | None:
        """The store in folder, sealed; None where none is made; Unreadable where its file is not one this code
        wrote. A file of an export's document (exported_document's, no recipient) is a store imported, whose first
        unlock makes its recipient afresh (hold)."""
        try:
            with (folder / FILE).open("rb") as file:
                data = file.read(MOST + 1)
        except FileNotFoundError:
            return None
        return cls(folder, *_parsed(data))

    @classmethod
    def create(cls, folder: Path, slots: Mapping[str, Secret]) -> Store:
        """A new store in folder, holding no secret, its identity made here and wrapped by each of slots' secrets:
        unsealed."""
        identity = sealed.age().x25519.Identity.generate()
        made = cls(folder, str(identity.to_public()), {}, {})
        made._write(slots={slot: _wrapped(identity, secret) for slot, secret in slots.items()})
        made._identity = identity
        return made

    @property
    def sealed(self) -> bool:
        return self._identity is None

    @property
    def identity(self) -> Identity | None:
        """The identity held, or None while sealed."""
        return self._identity

    def names(self) -> dict[str, int]:
        """Each secret kept, by its entry, with its version."""
        return {entry: kept.version for entry, kept in sorted(self.kept.items())}

    def unlock(self, slot: str, secret: Secret) -> bool:
        """Whether secret opens slot to an identity, which is then held; refused as opened is."""
        identity = self.opened(slot, secret)
        if identity is None:
            return False
        self.hold(identity)
        return True

    def opened(self, slot: str, secret: Secret) -> Identity | None:
        """The identity secret opens slot to, not held, or None; Refused slot.unknown where no such slot is, and
        unlock.busy where age refused the slot's work factor on every try (sealed.by_passphrase), secret never tried;
        Unreadable where the identity's public half is not the recipient the file keeps, the file changed."""
        wrapped = self.slots.get(slot)
        if wrapped is None:
            raise Refused("slot.unknown")
        identity = _unwrapped(wrapped, secret)
        return None if identity is None else self._checked(identity)

    def restored(self, text: str) -> Identity | None:
        """The identity text holds, not held, or None where it holds none; Unreadable where its public half is not
        the recipient the file keeps."""
        pyrage = sealed.age()
        try:
            identity = pyrage.x25519.Identity.from_str(text)
        except pyrage.IdentityError:
            return None
        return self._checked(identity)

    def hold(self, identity: Identity) -> None:
        """identity, one opened gave, held: the store unsealed; where it was imported, its recipient made afresh from
        identity and written first (card L24b)."""
        if self.recipient is None:
            self._write(recipient=str(identity.to_public()))
        self._identity = identity

    def lock(self) -> None:
        self._identity = None

    def put(self, entry: str, value: Secret) -> int:
        """value kept as entry's next version, sealed to the recipient, whether the store is sealed or not; Refused
        secret.unknown or secret.value where entry is no name kept or value is not of its kind, store.full where the
        store would pass MOST."""
        plain = value.reveal()
        if not rule(entry).allows(plain):
            raise Refused("secret.value")
        if self.recipient is None:
            raise Refused("store.sealed")
        version = self.kept[entry].version + 1 if entry in self.kept else 1
        self._write(kept={**self.kept, entry: Kept(version, _sealed(self.recipient, entry, version, plain))})
        return version

    def remove(self, entry: str) -> None:
        """entry taken out, whether the store is sealed or not; Refused secret.unknown where entry is no name kept,
        secret.unset where it holds no value."""
        rule(entry)
        if entry not in self.kept:
            raise Refused("secret.unset")
        self._write(kept={name: kept for name, kept in self.kept.items() if name != entry})

    def refused(self) -> list[str]:
        """The logins kept whose refusal GitHub gave stands: github_login where github_refused is its SHA-256; none
        while sealed."""
        if self.sealed or GITHUB_LOGIN not in self.kept or GITHUB_REFUSED not in self.kept:
            return []
        login, refusal = self.get(GITHUB_LOGIN)[0].reveal(), self.get(GITHUB_REFUSED)[0].reveal()
        return [GITHUB_LOGIN] if hashlib.sha256(login.encode()).hexdigest() == refusal else []

    def get(self, entry: str) -> tuple[Secret, int]:
        """entry's value and version; Refused store.sealed or secret.unset; Unreadable where its ciphertext does not
        open to entry at that version."""
        identity = self._held()
        kept = self.kept.get(entry)
        if kept is None:
            raise Refused("secret.unset")
        return _opened(identity, entry, kept), kept.version

    def add_slot(self, slot: str, secret: Secret) -> None:
        """slot, made or made again, wrapping the identity by secret; Refused store.sealed."""
        self._write(slots={**self.slots, slot: _wrapped(self._held(), secret)})

    def remove_slot(self, slot: str) -> None:
        """slot taken out; Refused slot.kept for the passphrase's, slot.unknown where no such slot is."""
        if slot == PASSPHRASE:
            raise Refused("slot.kept")
        if slot not in self.slots:
            raise Refused("slot.unknown")
        self._write(slots={name: wrapped for name, wrapped in self.slots.items() if name != slot})

    def rekey(self, secret: Secret, others: Mapping[str, Secret] = MappingProxyType({})) -> None:
        """A new identity: every secret sealed again to its recipient at its version, the passphrase's slot wrapped by
        secret, each slot of others by its own secret and every other slot taken out, in one write; Refused
        store.sealed."""
        old = self._held()
        identity = sealed.age().x25519.Identity.generate()
        recipient = str(identity.to_public())
        kept = {
            entry: Kept(each.version, _sealed(recipient, entry, each.version, _opened(old, entry, each).reveal()))
            for entry, each in self.kept.items()
        }
        slots = {slot: _wrapped(identity, each) for slot, each in {**others, PASSPHRASE: secret}.items()}
        self._write(recipient=recipient, slots=slots, kept=kept)
        self._identity = identity

    def named(self) -> str | None:
        """The SHA-256 of the store's recipient in hex, which names its identity and changes at a re-key (§16.11's
        rule 5); None where it keeps none yet."""
        return None if self.recipient is None else hashlib.sha256(self.recipient.encode()).hexdigest()

    def exported(self) -> str:
        """The store's document as its file holds it but its recipient, the machine slot and GitHub's login with its
        refresh state (UNEXPORTED), which never leave the controller: ciphertexts and wrapped slots alone."""
        slots = {slot: wrapped for slot, wrapped in self.slots.items() if slot != MACHINE}
        return _document(None, slots, {entry: kept for entry, kept in self.kept.items() if entry not in UNEXPORTED})

    def wrapped(self, recipient: str) -> str:
        """The identity held sealed in memory to recipient, an age recipient, armored: the retire's hand-back's wrap
        (§16.11), written nowhere here; Refused store.sealed."""
        return _armored(recipient, str(self._held()).encode())

    def _checked(self, identity: Identity) -> Identity:
        if self.recipient is None:
            for entry, kept in self.kept.items():
                _opened(identity, entry, kept)
            return identity
        if str(identity.to_public()) != self.recipient:
            raise Unreadable("the store's recipient is not its identity's: the file was changed")
        return identity

    def _held(self) -> Identity:
        if self._identity is None:
            raise Refused("store.sealed")
        return self._identity

    def _write(
        self,
        *,
        recipient: str | None = None,
        slots: Mapping[str, str] | None = None,
        kept: Mapping[str, Kept] | None = None,
    ) -> None:
        recipient = self.recipient if recipient is None else recipient
        slots = self.slots if slots is None else slots
        kept = self.kept if kept is None else kept
        text = _document(recipient, slots, kept)
        if len(text.encode()) > MOST:
            raise Refused("store.full")
        files.write(self.path, text)
        self.recipient, self.slots, self.kept = recipient, dict(slots), dict(kept)


def _document(recipient: str | None, slots: Mapping[str, str], kept: Mapping[str, Kept]) -> str:
    secrets_kept = {entry: {"version": each.version, "age": each.age} for entry, each in sorted(kept.items())}
    document = {"format": FORMAT, "recipient": recipient, "slots": dict(sorted(slots.items())), "secrets": secrets_kept}
    if recipient is None:
        del document["recipient"]
    return json.dumps(document, indent=1) + "\n"


def handed(document: str | bytes, hosts: Mapping[str, str]) -> str:
    """The digest of a hand-back as the retire's hold compares it (§16.11, review 673's M2): the store's document's
    and each VM's public host key filed beside it by identity, as fleet/export.py's VM_HOST_KEYS lines them, so that a
    key filed while the hold drains changes it."""
    filed = "".join(f"{identity} {key}\n" for identity, key in sorted(hosts.items()))
    return hashlib.sha256(f"{digest(document)}\n{filed}".encode()).hexdigest()


def digest(document: str | bytes) -> str:
    """The SHA-256 of document, a store's document as Store.exported gives it (or its bytes as an export carries it),
    in hex: the store's part of the hand-back's digest (handed) the retire's hold compares (§16.11)."""
    data = document.encode() if isinstance(document, str) else document
    return hashlib.sha256(data).hexdigest()


def exported_document(data: bytes) -> tuple[dict[str, str], dict[str, Kept]]:
    """The slots and secrets of data, a store's document as Store.exported gives it, with no recipient; Unreadable where
    it is not one this code wrote."""
    _, slots, kept = _parsed(data, exported=True)
    return slots, kept


def exported_secrets(data: bytes, identity: Identity) -> dict[str, Secret]:
    """Each secret of data, a store's document as Store.exported gives it, opened with identity, the store's, by its
    entry: the retire's import at the computer (card L63). Unreadable where data is no such document or an entry does
    not open with identity."""
    return {entry: _opened(identity, entry, kept) for entry, kept in exported_document(data)[1].items()}


def exported_identity(data: bytes, secret: Secret) -> Identity | None:
    """The store's identity data's passphrase slot opens to with secret, data a store's document as Store.exported
    gives it, or None where secret opens none: the take-over's import at the computer (card L25d). Unreadable where data
    is no such document or holds no passphrase slot; Refused unlock.busy as opened is."""
    wrapped = exported_document(data)[0].get(PASSPHRASE)
    if wrapped is None:
        raise Unreadable("the key holder's store holds no passphrase slot")
    return _unwrapped(wrapped, secret)


def _parsed(data: bytes, exported: bool = False) -> tuple[str | None, dict[str, str], dict[str, Kept]]:
    if len(data) > MOST:
        raise Unreadable(f"the key holder's store is over {MOST} bytes")
    try:
        document = json.loads(data)
    except ValueError:
        raise Unreadable("the key holder's store is not JSON") from None
    forms = (EXPORTED,) if exported else (MEMBERS, EXPORTED)
    form = document.get("format") if isinstance(document, dict) else None
    if not isinstance(document, dict) or document.keys() not in forms or type(form) is not int or form != FORMAT:
        raise Unreadable(f"the key holder's store is not of format {FORMAT}")
    recipient, slots, kept = document.get("recipient"), document["slots"], document["secrets"]
    pyrage = sealed.age()
    try:
        if "recipient" in document:
            pyrage.x25519.Recipient.from_str(recipient if isinstance(recipient, str) else "")
    except pyrage.RecipientError:
        raise Unreadable("the key holder's store names no recipient") from None
    if not isinstance(slots, dict) or not all(
        isinstance(slot, str) and SLOT.fullmatch(slot) and isinstance(wrapped, str) for slot, wrapped in slots.items()
    ):
        raise Unreadable("the key holder's store holds a slot of no form")
    if not isinstance(kept, dict):
        raise Unreadable("the key holder's store holds no secrets")
    found: dict[str, Kept] = {}
    for entry, each in kept.items():
        try:
            rule(entry)
        except Refused:
            raise Unreadable("the key holder's store holds a secret of no name it keeps") from None
        version = each.get("version") if isinstance(each, dict) else None
        if type(version) is not int or version < 1 or not isinstance(each.get("age"), str) or len(each) != 2:
            raise Unreadable(f"the key holder's store holds {entry} in no form")
        found[entry] = Kept(version, each["age"])
    return recipient, slots, found


def _wrapped(identity: Identity, secret: Secret) -> str:
    return base64.b64encode(sealed.age().passphrase.encrypt(str(identity).encode(), secret.reveal())).decode()


def _unwrapped(wrapped: str, secret: Secret) -> Identity | None:
    pyrage = sealed.age()
    try:
        text = sealed.by_passphrase(base64.b64decode(wrapped), secret.reveal())
        return pyrage.x25519.Identity.from_str(text.decode())
    except sealed.Excessive:
        raise Refused("unlock.busy") from None
    except (pyrage.DecryptError, pyrage.IdentityError, UnicodeDecodeError, binascii.Error):
        return None


def _sealed(recipient: str, entry: str, version: int, plain: str) -> str:
    return _armored(recipient, json.dumps({"name": entry, "version": version, "value": plain}).encode())


def sealable(recipient: str) -> bool:
    """Whether recipient, an age recipient's text, is one age seals to (its checksum whole)."""
    pyrage = sealed.age()
    try:
        _armored(recipient, b"")
    except pyrage.RecipientError:
        return False
    return True


def _armored(recipient: str, data: bytes) -> str:
    pyrage = sealed.age()
    return pyrage.encrypt(data, [pyrage.x25519.Recipient.from_str(recipient)], armored=True).decode()


def _opened(identity: Identity, entry: str, kept: Kept) -> Secret:
    pyrage = sealed.age()
    try:
        plain = json.loads(pyrage.decrypt(kept.age.encode(), [identity]))
    except (pyrage.DecryptError, ValueError):
        raise Unreadable(f"{entry} does not open with the store's identity") from None
    if not isinstance(plain, dict) or plain.get("name") != entry or plain.get("version") != kept.version:
        raise Unreadable(f"{entry}'s ciphertext is not {entry}'s at version {kept.version}")
    value = plain.get("value")
    if not isinstance(value, str):
        raise Unreadable(f"{entry}'s ciphertext holds no value")
    return Secret(value)
