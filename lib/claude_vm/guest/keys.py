r"""A person's SSH keys on a machine's account: added by layer 1 alone, read as sshd reads them, and what bars one from
being taken off (docs/architecture/engine/10-guest.md §16.10).

Adding is the system play's: `common`'s keys tasks (roles/common/tasks/keys.yml) put each key of `vm_ssh_public_keys`
on the account and leave every other line there, so a key that is on a machine and not in the list stays (the list
only adds); they find a listed key where sshd reads a line's key, as `parsed` here does. Nothing the play reaches
takes a key off `authorized_keys` or writes the file whole (tests/unit/test_aw_keys.py holds it, its patterns rendered
over other keys' lines), and only the create's settings call, init --rekey and control's hand-over send Proxmox's
`sshkeys`: a changed `sshkeys` makes a living VM's next start a new cloud-init instance.

Taking one off is an act of its own, `deploy --only configure --remove-key <fingerprint>`, never the side effect of two
lists that differ: guest/keylines.py takes its lines out of every file sshd reads for the account. A line's key is read
here as sshd reads it (`parsed`: a line commented out is no key's; options in front are skipped as sshd skips them, a
quoted one whole), its fingerprint ssh-keygen's (`fingerprint_of`), a fingerprint given held to that form (`held`).

Refused with a sentence, before anything is changed (`Refused`): a fingerprint that is not one; a key
`vm_ssh_public_keys` lists, which the next configure would put back; and a key this computer's ssh offers a machine,
which the run may be using. What ssh offers is asked of ssh itself, for each machine:
`ssh -G` with the machine's whole line (runner.shown: the product's options, `vm_ssh_options`, the person's own
`~/.ssh/config`), whose `identityagent` (a path, `${VAR}`, ssh's older `$VAR`, else the run's `SSH_AUTH_SOCK`) is asked
for its keys over the agent protocol, and whose every `identityfile` is read by its public half (`<file>.pub`, or the
file itself where it is one). An identity file that is there but whose public half cannot be read, one named with a
token this module does not expand, a `pkcs11provider`, whose token's keys this run cannot list, and an agent that is
there but does not list its keys within `AGENT_SECONDS` (silent, a failure, an answer malformed; `agent_keys`), refuse
the key too: this run cannot tell it is not the one in use (`offered_by`). Nothing listening at the socket is no agent,
as it is to ssh; any other socket error refuses, though ssh takes most for no agent: a path too long for a socket among
them. A full backlog refuses as ssh does, whose connect waits on it and then uses the agent: Linux refuses it at once,
and macOS 26 lets it wait out `AGENT_SECONDS`. A macOS that answers a full backlog `ECONNREFUSED` reads it as no agent,
the one road on which an agent there does. A locked OpenSSH agent lists
no keys, so it refuses nothing, as ssh offers nothing from it.

Standard library only; socket is imported inside the functions that need it.
"""

from __future__ import annotations

import base64
import binascii
import dataclasses
import errno
import hashlib
import re
import struct
import time
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import socket

# A fingerprint as ssh-keygen -l prints it: SHA256: and the digest's 43 characters of base64, unpadded.
FINGERPRINT = re.compile(r"SHA256:[A-Za-z0-9+/]{43}")
# ssh's default identity files, under ~/.ssh, whose public halves (<name>.pub) are read.
DEFAULT_IDENTITIES = ("id_rsa", "id_ecdsa", "id_ecdsa_sk", "id_ed25519", "id_ed25519_sk", "id_dsa")
# How long the agent is given to answer, and the most of its answer read; the most of a public key file read.
AGENT_SECONDS = 2.0
AGENT_MOST = 256 * 1024
PUBLIC_MOST = 64 * 1024
# The names of an RSA key's SHA-2 signatures, which sshd reads as its type too where the blob is ssh-rsa's.
RSA_SHA2 = frozenset({"rsa-sha2-256", "rsa-sha2-512"})
# The agent protocol's request of its identities, and its answer's type.
AGENT_REQUEST = 11
AGENT_ANSWER = 12
AGENT_FAILURE = 5
NO_AGENT = frozenset({errno.ENOENT, errno.ENOTDIR, errno.ECONNREFUSED, errno.ENOTSOCK})
# §16.10
CERTIFICATE_FIELDS = {
    "ssh-rsa-cert-v01@openssh.com": 2,
    "ssh-dss-cert-v01@openssh.com": 4,
    "ssh-ed25519-cert-v01@openssh.com": 1,
    "ecdsa-sha2-nistp256-cert-v01@openssh.com": 2,
    "ecdsa-sha2-nistp384-cert-v01@openssh.com": 2,
    "ecdsa-sha2-nistp521-cert-v01@openssh.com": 2,
    "sk-ecdsa-sha2-nistp256-cert-v01@openssh.com": 3,
    "sk-ssh-ed25519-cert-v01@openssh.com": 2,
}

# A key's type and its base64, as authorized_keys gives them (common_ssh_key_pattern's two groups); sshd also reads an
# RSA key's blob after the names of its two SHA-2 signatures (RSA_SHA2).
_TYPE = r"(?:ssh|ecdsa|sk)-[!-~]+|rsa-sha2-(?:256|512)"
_DATA = r"AAAA[0-9A-Za-z+/]+={0,2}"
# Options in front of a key, as sshd skips them (sshkey_advance_past_options): one word to the first blank outside
# double quotes, where a backslash escapes a double quote alone, inside quotes and out, and is a plain character before
# anything else. roles/common/vars/main.yml's common_ssh_key_options is the same (tests/unit/test_aw_keys.py).
_OPTIONS = r'(?:\\"|\\(?!")|[^ \t"\n\\]|"(?:\\"|\\(?!")|[^"\n\\])*")+'
_BARE = re.compile(rf"(?P<type>{_TYPE})[ \t]+(?P<data>{_DATA})(?:[ \t]|\Z)")
_OPTIONED = re.compile(rf"{_OPTIONS}[ \t]+(?P<type>{_TYPE})[ \t]+(?P<data>{_DATA})(?:[ \t]|\Z)")


class Refused(ValueError):
    """A key not taken off, said by why: nothing was changed on the machine."""


@dataclasses.dataclass(frozen=True)
class Key:
    """A public key: its type and its base64, which decodes to a blob that names that type first."""

    type: str
    data: str

    @property
    def fingerprint(self) -> str:
        return fingerprint_of(base64.b64decode(self.data))


def fingerprint_of(blob: bytes) -> str:
    """A key's SHA256 fingerprint, as ssh-keygen -l prints it, from its blob."""
    return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode("ascii").rstrip("=")


def file_word(word: object) -> bool:
    """Whether word is one word of AuthorizedKeysFile as sshd -T names one: printable, no blank, 1024 characters at
    most; guest/helper/keylines_read.py's file_word, the verbs', is the same (tests/unit/test_aw_keylines.py)."""
    return isinstance(word, str) and 0 < len(word) <= 1024 and word.isprintable() and " " not in word


def _key(kind: str, data: str) -> Key | None:
    """The key of type kind whose base64 is data, where data decodes to a blob that names kind first."""
    try:
        blob = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        return None
    if len(blob) < 4:
        return None
    (size,) = struct.unpack(">I", blob[:4])
    named = blob[4 : 4 + size]
    if named == kind.encode("ascii") or (kind in RSA_SHA2 and named == b"ssh-rsa"):
        return Key(kind, data)
    return None


def besides(listed: Sequence[str], more: Iterable[str]) -> list[str]:
    """listed, then each line of more none before it holds, by its key's fingerprint (by its text where it names no
    key): a VM's first boot's keys, a fleet key's line a person listed under another comment taken once (card L81)."""
    held = {key.fingerprint for key in map(parsed, listed) if key is not None}
    taken = list(listed)
    for line in more:
        key = parsed(line)
        if line in taken or (key is not None and key.fingerprint in held):
            continue
        if key is not None:
            held.add(key.fingerprint)
        taken.append(line)
    return taken


def parsed(line: str) -> Key | None:
    """The key a line of authorized_keys authorises, or None: a blank line, one commented out, or one with no key. A
    key at the line's start is read first, then one after its options, as sshd reads them."""
    text = line.rstrip("\r\n").lstrip(" \t")
    if not text or text.startswith("#"):
        return None
    for found in (_BARE.match(text), _OPTIONED.match(text)):
        if found is not None and (key := _key(found["type"], found["data"])) is not None:
            return key
    return None


def held(fingerprint: object) -> str:
    """fingerprint held to what ssh-keygen -l prints, else Refused."""
    if not isinstance(fingerprint, str) or not FINGERPRINT.fullmatch(fingerprint):
        raise Refused(
            "a key is taken off by its fingerprint, the second word ssh-keygen -l prints: SHA256: and 43 characters"
            " of base64"
        )
    return fingerprint


# ---------------------------------------------------------------- what this computer's ssh offers ----


def _until(connection: socket.socket, deadline: float) -> None:
    left = deadline - time.monotonic()
    if left <= 0:
        raise TimeoutError
    connection.settimeout(left)


def _exactly(connection: socket.socket, size: int, deadline: float) -> bytes:
    data = b""
    while len(data) < size:
        _until(connection, deadline)
        chunk = connection.recv(size - len(data))
        if not chunk:
            break
        data += chunk
    return data


def _strings(body: bytes, at: int, count: int) -> tuple[list[bytes], int]:
    found = []
    for _ in range(count):
        if at + 4 > len(body):
            raise ValueError("the agent's answer ended early")
        (size,) = struct.unpack(">I", body[at : at + 4])
        if at + 4 + size > len(body):
            raise ValueError("the agent's answer ended early")
        found.append(body[at + 4 : at + 4 + size])
        at += 4 + size
    return found, at


def signer(blob: bytes) -> str | None:
    """The fingerprint of the certificate authority whose key signed blob, an OpenSSH certificate (PROTOCOL.certkeys);
    None where blob is no certificate of a type CERTIFICATE_FIELDS knows, or ends early."""
    try:
        (kind,), at = _strings(blob, 0, 1)
        fields = CERTIFICATE_FIELDS.get(kind.decode("ascii", "replace"))
        if fields is None:
            return None
        _, at = _strings(blob, at, 1 + fields)
        _, at = _strings(blob, at + 12, 2)
        (_, _, _, authority), _ = _strings(blob, at + 16, 4)
    except ValueError:
        return None
    return fingerprint_of(authority)


class Unanswered(Exception):
    """An agent that is there and did not list its keys (agent_keys): its one argument says what it did, never a byte
    it sent."""


def agent_keys(socket_path: object) -> tuple[bytes, ...] | None:
    """The blob of each key the agent at socket_path lists, asked over the agent protocol; None where there is no agent
    (no path, or nothing listening there: NO_AGENT). Raises Unanswered where one is there and does not list them within
    AGENT_SECONDS: silent, failed, a failure answered, or an answer short, malformed or past AGENT_MOST."""
    if not isinstance(socket_path, str) or not socket_path:
        return None
    import socket

    deadline = time.monotonic() + AGENT_SECONDS
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            _until(connection, deadline)
            try:
                connection.connect(socket_path)
            except OSError as error:
                if error.errno in NO_AGENT:
                    return None
                raise
            _until(connection, deadline)
            connection.sendall(struct.pack(">IB", 1, AGENT_REQUEST))
            head = _exactly(connection, 4, deadline)
            size = struct.unpack(">I", head)[0] if len(head) == 4 else 0
            body = _exactly(connection, size, deadline) if 0 < size <= AGENT_MOST else b""
    except TimeoutError:
        raise Unanswered(f"did not answer within {AGENT_SECONDS:g} s") from None
    except (OSError, ValueError) as error:
        why = error.strerror if isinstance(error, OSError) else None
        raise Unanswered(f"failed ({why or 'its socket could not be used'})") from None
    if not head:
        raise Unanswered("did not answer")
    if not body or len(body) != size:
        raise Unanswered("answered malformed")
    if body[0] == AGENT_FAILURE:
        raise Unanswered("answered with a failure")
    if body[0] != AGENT_ANSWER or size < 5:
        raise Unanswered("answered malformed")
    (count,) = struct.unpack(">I", body[1:5])
    blobs: list[bytes] = []
    at = 5
    try:
        for _ in range(count):
            (blob, _comment), at = _strings(body, at, 2)
            blobs.append(blob)
    except ValueError:
        raise Unanswered("answered malformed") from None
    return tuple(blobs)


def _expanded(path: Path | str, home: str) -> Path:
    text = str(path)
    if home and (text == "~" or text.startswith("~/")):
        return Path(home) / text[2:]
    return Path(text)


def _public_half(path: Path) -> Key | None:
    """The key a public key file beside an identity file holds (`<file>.pub`, or the file itself where it is one), or
    None."""
    for each in (path.with_name(path.name + ".pub"), path):
        try:
            with open(each, encoding="utf-8", errors="replace") as found:
                text = found.read(PUBLIC_MOST)
        except OSError:
            continue
        lines = text.splitlines()
        key = parsed(lines[0]) if lines else None
        if key is not None:
            return key
    return None


def _authority(path: Path) -> tuple[str | None, bool]:
    """The fingerprint of the certificate authority that signed the certificate a file holds on its first line, or
    None: no such file, or no certificate; and whether the file could be read, false where it is there and cannot."""
    try:
        with open(path, encoding="utf-8", errors="replace") as found:
            lines = found.read(PUBLIC_MOST).splitlines()
    except OSError:
        return None, not path.exists()
    key = parsed(lines[0]) if lines else None
    return (signer(base64.b64decode(key.data)) if key is not None else None), True


_TOKEN = re.compile(r"%(.)|\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def shown_options(lines: Iterable[str]) -> dict[str, list[str]]:
    """ssh -G's lines as each option's values, by its name in lower case, in their order."""
    found: dict[str, list[str]] = {}
    for line in lines:
        name, _, value = str(line).strip().partition(" ")
        if name:
            found.setdefault(name.lower(), []).append(value.strip())
    return found


def _resolved(text: str, env: Mapping[str, str], shown: Mapping[str, Sequence[str]]) -> str | None:
    """A path ssh -G shows, its ~ and the tokens ssh expands in an identity file or agent made what ssh makes them:
    None where a token is one this module does not expand, or names a variable the run's environment does not hold."""
    home = env.get("HOME") or ""

    def first(name: str) -> str:
        return (list(shown.get(name) or ()) or [""])[0]

    tokens = {
        "%": "%",
        "d": home,
        "u": env.get("USER") or env.get("LOGNAME") or "",
        "h": first("hostname"),
        "n": first("hostname"),
        "r": first("user"),
        "p": first("port"),
    }
    unknown = False

    def put(found: re.Match[str]) -> str:
        nonlocal unknown
        value = tokens.get(found[1]) if found[1] is not None else env.get(found[2])
        if not value:
            unknown = True
            return ""
        return value

    made = _TOKEN.sub(put, text)
    if unknown or (made.startswith("~") and not (made == "~" or made.startswith("~/"))):
        return None
    return str(_expanded(made, home))


@dataclasses.dataclass(frozen=True)
class Offered:
    """What this computer's ssh offers a machine: each key's fingerprint, each identity this run could not read, said,
    the ways out a refusal names for those (unlock an agent, run without it, a .pub put beside an identity file), and
    each certificate authority's fingerprint with the certificate it signed (a path, or the agent's), as a refusal
    names it."""

    fingerprints: frozenset[str]
    unread: tuple[str, ...] = ()
    ways: tuple[str, ...] = ()
    signed: tuple[tuple[str, str], ...] = ()


def offered_by(
    env: Mapping[str, str], shown: Mapping[str, Sequence[str]] | None = None, identity_file: Path | str | None = None
) -> Offered:
    """What this computer's ssh offers a machine, each certificate's authority too: with ssh -G's options for it
    (shown_options), the agent its identityagent names (none for `none`, SSH_AUTH_SOCK's for `SSH_AUTH_SOCK` or none
    shown), each identityfile's public half and -cert.pub, and each certificatefile; without them, SSH_AUTH_SOCK's
    agent, the identity file a target names and ssh's default ones under HOME. Unread: an identity's .pub or a
    certificate that cannot be read, one or an agent named by a token not expanded, an Unanswered agent (agent_keys)."""
    home = env.get("HOME") or ""
    unread: list[str] = []
    said_as, without = "$SSH_AUTH_SOCK", "run with SSH_AUTH_SOCK unset"
    if shown is None:
        agent: str | None = env.get("SSH_AUTH_SOCK")
        files = [_expanded(identity_file, home)] if identity_file else []
        if home:
            files += [Path(home) / ".ssh" / name for name in DEFAULT_IDENTITIES]
    else:
        named = list(shown.get("identityagent") or ())
        agent = env.get("SSH_AUTH_SOCK")
        if named and named[0].lower() == "none":
            agent = None
        elif named and named[0].startswith("$") and not named[0].startswith("${"):
            # ssh's older form: the name of a variable of the environment that holds the socket, which ssh -G shows
            # as it is given and ssh reads only as it connects; no agent where the run's environment holds none.
            agent = env.get(named[0][1:]) or None
            said_as, without = named[0], f"run with {named[0][1:]} unset"
        elif named and named[0] != "SSH_AUTH_SOCK":
            agent = _resolved(named[0].strip('"'), env, shown)
            said_as = f"IdentityAgent {named[0]}"
            without = "set IdentityAgent none in ~/.ssh/config or as -o in vm_ssh_options"
            if agent is None:
                unread.append(f"the agent {named[0]}")
        # A PKCS#11 provider, which only the person's own ~/.ssh/config may name (runner refuses it in
        # vm_ssh_options): ssh offers every key its token holds, which this run cannot list.
        for provider in shown.get("pkcs11provider") or ():
            if provider.strip('"').lower() != "none":
                unread.append(f"the keys of the PKCS#11 provider {provider}")
        files = []
        for raw in [str(identity_file)] * bool(identity_file) + list(shown.get("identityfile") or ()):
            path = _resolved(raw.strip('"'), env, shown)
            if path is None:
                unread.append(f"the identity file {raw}")
            else:
                files.append(Path(path))
    certificates = [path.with_name(f"{path.name}-cert.pub") for path in files]
    for raw in (shown or {}).get("certificatefile") or ():
        path = _resolved(raw.strip('"'), env, shown or {})
        if path is None:
            unread.append(f"the certificate file {raw}")
        else:
            certificates.append(Path(path))
    signed: list[tuple[str, str]] = []
    ways: list[str] = []
    for path in certificates:
        authority, read = _authority(path)
        if not read:
            unread.append(f"the certificate {path}, which could not be read")
            ways.append("let this computer read that certificate")
        elif authority:
            signed.append((authority, f"the certificate {path}"))
    found: set[str] = {authority for authority, _ in signed}
    try:
        blobs = agent_keys(agent) or ()
        found.update(fingerprint_of(blob) for blob in blobs)
        held = f"a certificate the agent {said_as} names holds"
        signed.extend((authority, held) for blob in blobs if (authority := signer(blob)))
        found.update(authority for authority, _ in signed)
    except Unanswered as error:
        unread.append(f"the agent {said_as} names, which {error}")
        ways += ["unlock that agent", f"{without} where the key is in no agent"]
    for path in files:
        key = _public_half(path)
        if key is not None:
            found.add(key.fingerprint)
        elif path.exists():
            unread.append(f"the identity file {path}, whose public half {path}.pub could not be read")
            ways.append("put that key's .pub beside it")
    return Offered(
        frozenset(found), tuple(dict.fromkeys(unread)), tuple(dict.fromkeys(ways)), tuple(dict.fromkeys(signed))
    )


def offered(
    env: Mapping[str, str], identity_file: Path | str | None = None, shown: Mapping[str, Sequence[str]] | None = None
) -> frozenset[str]:
    """The fingerprint of each key this computer's ssh offers a machine (offered_by)."""
    return offered_by(env, shown, identity_file).fingerprints


def refusal(
    fingerprint: str,
    listed: Iterable[object],
    env: Mapping[str, str],
    identity_file: Path | str | None = None,
    shown: Mapping[str, Sequence[str]] | None = None,
) -> str | None:
    """Why the key of fingerprint may not be taken off, in a sentence, or None: one vm_ssh_public_keys lists (listed),
    which the next configure would put back, or one this computer's ssh offers (offered_by), which the run may be
    using, or where ssh offers an identity this run cannot read."""
    named = {key.fingerprint for line in listed if isinstance(line, str) and (key := parsed(line)) is not None}
    if fingerprint in named:
        return (
            f"the key {fingerprint} is in vm_ssh_public_keys, which every configure puts on each machine again: take it"
            " out of that setting first, then take it off"
        )
    found = offered_by(env, shown, identity_file)
    if fingerprint in found.fingerprints:
        certificates = [where for authority, where in found.signed if authority == fingerprint]
        how = "its agent holds it, or it is an identity file's"
        how = f"it signed {', '.join(certificates)}, which ssh offers" if certificates else how
        return (
            f"the key {fingerprint} is one this computer's ssh offers each machine ({how}), so this run may be the one"
            " using it, and taking it off could leave this computer no way in: take it off from another computer"
        )
    if found.unread:
        ways = [*found.ways, "take the key off from another computer"]
        out = f"{', '.join(ways[:-1])}, or {ways[-1]}" if len(ways) > 1 else ways[0]
        return (
            f"this computer's ssh offers each machine {'; '.join(found.unread)}, so this run cannot tell that the key"
            f" {fingerprint} is not the one it is using: {out}"
        )
    return None
