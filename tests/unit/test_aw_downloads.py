"""Verified downloads (lib/claude_vm/vendors/downloads.py and keys.py; docs/architecture/engine/7-vendors.md §16.7).

Every document is served by the fake download server (tests/molecule/fake_downloads.py) over TLS, with a node's
certificate tests/unit/pki.py made, whose CA stands in for one of certifi's public roots: certifi.where points at a file
of it, as tests/unit/test_aw_vendor_trust.py does, so the client verifies the fake as it would verify Anthropic's or
Ubuntu's servers. A release and a checksum list are signed by keys tests/unit/signing.py makes, never a vendor's, or are
the vendors' own files kept in tests/unit/openpgp/, verified with the vendored keys through keys.py's table.

Each refusal is held, and for each the fake's log of the paths asked for shows nothing fetched after it: a manifest or a
list changed by one byte; a signature by another key, or dated more than a day ahead; a refusal of openpgp's with no
words; a version below the first release Anthropic signed, asked for or named by a channel; a document one byte past
its cap; a list with no line, or two, for the image; an answer that is not a 200, a redirect among them; a certificate
that does not verify; a list's or a signature's URL that is not one https:// address, or whose path begins with //; a
key given as text with a fingerprint that names none of its primary keys. A list and its signature come from URLs of
their own, on two servers, with a pre-signed URL's query, each through the proxy chosen for it (stand-in CONNECT
proxies of tests/unit/test_aw_transport.py's), and a key given as its text; a document that could not be fetched is
NotFetched, naming it and its URL, with the transport's own error kept. What the roles'
task files hold - the release's pattern, the first signed release, the caps, the files' names, the line of a list - is
held equal to theirs. The rule with a test of its own: of the new engine, only downloads.py verifies a signature, by
any road an import or a name read off a module has, and only keys.py names a vendored key file.
"""

from __future__ import annotations

import ast
import copy
import dataclasses
import hashlib
import json
import pickle
import re
import time
from pathlib import Path

import certifi
import pytest
from harness import FAKES, REPO, _lines, _start, _stop
from hypothesis import HealthCheck, assume, example, given, settings
from hypothesis import strategies as st
from pki import proxmox_pki
from signing import Signer, armor, packet
from test_aw_packages import _imported, _package, _within
from test_aw_transport import _new_engine, _rel, _Tunnel

from claude_vm import openpgp
from claude_vm.fleet import registry
from claude_vm.vendors import downloads, keys
from claude_vm.vendors.downloads import (
    DOCUMENT_MOST,
    POINTER_MOST,
    NotARelease,
    NotFetched,
    NotListed,
    NotServed,
    NotThisRelease,
    Oversized,
    Release,
    Unverified,
    claude_release,
    listed_digest,
    signed_digest,
)
from claude_vm.vendors.transport import Unreachable, Untrusted

# The module's certificate authorities, the fake's and one that signed nothing the fake shows, and its two signing keys,
# the vendor's stand-in and a stranger's: cheap enough to make again on each worker (tests/unit/conftest.py).
EACH_WORKER = {"pki", "other_pki", "signer", "stranger"}
FAKE = FAKES / "fake_downloads.py"
FIXTURES = Path(__file__).resolve().parent / "openpgp"
RELEASE = "2.1.400"
DIGEST = hashlib.sha256(b"a binary of Claude Code").hexdigest()
IMAGE = "noble-minimal-cloudimg-amd64.img"
IMAGE_DIGEST = hashlib.sha256(b"not really a disk image").hexdigest()
FOLDER = "noble/release"
# The vendors' own files: Anthropic's release 2.1.311 and Ubuntu's list for Noble's minimal images, each as published.
REAL_RELEASE = "2.1.311"
REAL_IMAGE = "ubuntu-24.04-minimal-cloudimg-amd64.img"
# What each fetch of a release asks the fake for, in order, under its base's path.
POINTER = "/claude/stable"
MANIFEST = f"/claude/{RELEASE}/manifest.json"
SIGNATURE = f"/claude/{RELEASE}/manifest.json.sig"
SUMS = f"/ubuntu/{FOLDER}/SHA256SUMS"
SUMS_SIGNATURE = f"/ubuntu/{FOLDER}/SHA256SUMS.gpg"


@pytest.fixture(scope="module")
def pki(tmp_path_factory):
    return proxmox_pki(tmp_path_factory.mktemp("pki"), key_usage=True)


@pytest.fixture(scope="module")
def other_pki(tmp_path_factory):
    """A CA of another subject than the fake's: OpenSSL finds no issuer of the fake's certificate in a file of it."""
    return proxmox_pki(tmp_path_factory.mktemp("other-pki"), key_usage=True, name="Another Test CA")


@pytest.fixture(scope="module")
def signer() -> Signer:
    """The vendor's key, as the test stands in for it."""
    return Signer()


@pytest.fixture(scope="module")
def stranger() -> Signer:
    """A key that is not the vendor's."""
    return Signer()


def _certifi(monkeypatch, directory: Path, pem: str) -> None:
    """certifi's list stood in for by a file of pem: a root of certifi's, as a vendor's server's is."""
    stood_in = directory / "certifi.pem"
    stood_in.write_text(pem)
    monkeypatch.setattr(certifi, "where", lambda: str(stood_in))


@dataclasses.dataclass
class Vendor:
    """The fake download server at base, over TLS, serving root's files, and the key file of the test's signer."""

    root: Path
    base: str
    key: keys.Key

    def put(self, path: str, data: bytes | str) -> None:
        where = self.root / path
        where.parent.mkdir(parents=True, exist_ok=True)
        where.write_bytes(data.encode() if isinstance(data, str) else data)

    def asked(self) -> list[str]:
        """Every path asked of the fake, in order."""
        log = self.root / "requests"
        return _lines(log)

    def release(self, signer: Signer, version: str = RELEASE, *, manifest: bytes | None = None, **how) -> bytes:
        """A release under claude/ as Anthropic lays one out: the channels, the manifest and its detached signature,
        signed by signer as how says. Returns the manifest."""
        body = _manifest(version) if manifest is None else manifest
        self.put("claude/stable", version + "\n")
        self.put("claude/latest", version + "\n")
        self.put(f"claude/{version}/manifest.json", body)
        self.put(f"claude/{version}/manifest.json.sig", signer.sign(body, **how))
        return body

    def sums(self, signer: Signer, listing: bytes | None = None, **how) -> bytes:
        """A checksum list in ubuntu/<FOLDER>, beside its signature by signer. Returns the list."""
        body = _sums() if listing is None else listing
        self.put(f"ubuntu/{FOLDER}/SHA256SUMS", body)
        self.put(f"ubuntu/{FOLDER}/SHA256SUMS.gpg", signer.sign(body, **how))
        return body

    def claude(self, wanted: str = "stable", **kwargs) -> Release:
        return claude_release(f"{self.base}/claude", wanted, **{"key": self.key, **kwargs})

    def ubuntu(self, file_name: str = IMAGE, folder: str = FOLDER, **kwargs) -> str:
        listed = f"{self.base}/ubuntu/{folder}/SHA256SUMS"
        return signed_digest(listed, listed + ".gpg", file_name, **{"key": self.key, **kwargs})


def _served(root: Path, pki: dict):
    """The fake download server over TLS, serving root's files: its process and its address."""
    root.mkdir()
    server, port = _start(FAKE, str(root), "--tls", str(pki["cert"]), str(pki["key"]))
    return server, f"https://127.0.0.1:{port}"


@pytest.fixture
def vendor(tmp_path, pki, signer, monkeypatch):
    _certifi(monkeypatch, tmp_path, pki["ca"])
    key = tmp_path / "vendor.asc"
    key.write_text(signer.public())
    server, base = _served(tmp_path / "served", pki)
    try:
        yield Vendor(tmp_path / "served", base, keys.Key(key, signer.fingerprint))
    finally:
        _stop(server)


@pytest.fixture
def second(tmp_path, pki):
    """A second download server, at another address: a list's signature may be served by another host than the list."""
    server, base = _served(tmp_path / "second", pki)
    try:
        yield Vendor(tmp_path / "second", base, keys.UBUNTU_CLOUD_IMAGE)
    finally:
        _stop(server)


def _manifest(version: str = RELEASE, platforms: dict | None = None) -> bytes:
    """A release's manifest as Anthropic writes one: its version, and each platform's binary with its SHA-256."""
    if platforms is None:
        platforms = {
            name: {"binary": "claude", "checksum": DIGEST, "size": 23} for name in ("linux-x64", "linux-arm64")
        }
    return json.dumps({"version": version, "platforms": platforms}, indent=2).encode()


def _sums(*lines: str) -> bytes:
    """A checksum list as Ubuntu writes one: the image's line among others, each name after a space and a *."""
    lines = lines or (f"{'0' * 64} *{IMAGE}.manifest", f"{IMAGE_DIGEST} *{IMAGE}", f"{'1' * 64} *other.img")
    return "".join(line + "\n" for line in lines).encode()


def _changed(data: bytes, at: int = 10) -> bytes:
    """data with one byte changed."""
    return data[:at] + bytes([data[at] ^ 1]) + data[at + 1 :]


# ------------------------------------------------------------------------------------- what is returned ----


@pytest.mark.parametrize(
    ("wanted", "asked"),
    [
        ("stable", [POINTER, MANIFEST, SIGNATURE]),
        ("latest", ["/claude/latest", MANIFEST, SIGNATURE]),
        (RELEASE, [MANIFEST, SIGNATURE]),
    ],
)
def test_a_release_whose_manifest_the_key_signed_is_returned_with_its_digests(vendor, signer, wanted, asked) -> None:
    vendor.release(signer)
    release = vendor.claude(wanted)
    assert release == Release(RELEASE, {"linux-x64": DIGEST, "linux-arm64": DIGEST})
    assert vendor.asked() == asked
    with pytest.raises(TypeError):
        release.checksums["linux-x64"] = "0" * 64  # type: ignore[index]


def test_anthropic_s_own_release_verifies_by_the_vendored_key(vendor) -> None:
    manifest = (FIXTURES / f"claude-code-{REAL_RELEASE}-manifest.json").read_bytes()
    vendor.put("claude/stable", REAL_RELEASE + "\n")
    vendor.put(f"claude/{REAL_RELEASE}/manifest.json", manifest)
    vendor.put(
        f"claude/{REAL_RELEASE}/manifest.json.sig",
        (FIXTURES / f"claude-code-{REAL_RELEASE}-manifest.json.sig").read_bytes(),
    )
    release = claude_release(f"{vendor.base}/claude", "stable")
    platforms = json.loads(manifest)["platforms"]
    assert release.version == REAL_RELEASE and len(platforms) == 8
    assert dict(release.checksums) == {name: entry["checksum"] for name, entry in platforms.items()}
    # One byte of Anthropic's manifest changed: the vendored key refuses it.
    vendor.put(f"claude/{REAL_RELEASE}/manifest.json", _changed(manifest, 100))
    with pytest.raises(Unverified, match="the data is not what was signed\\Z"):
        claude_release(f"{vendor.base}/claude", "stable")


def test_ubuntu_s_own_list_verifies_by_the_vendored_key(vendor) -> None:
    listing = (FIXTURES / "ubuntu-SHA256SUMS").read_bytes()
    vendor.put(f"ubuntu/{FOLDER}/SHA256SUMS", listing)
    vendor.put(f"ubuntu/{FOLDER}/SHA256SUMS.gpg", (FIXTURES / "ubuntu-SHA256SUMS.gpg").read_bytes())
    (expected,) = _today_s_digests(listing, REAL_IMAGE)
    listed = f"{vendor.base}{SUMS}"
    assert signed_digest(listed, listed + ".gpg", REAL_IMAGE) == expected
    assert vendor.asked() == [SUMS, SUMS_SIGNATURE]
    vendor.put(f"ubuntu/{FOLDER}/SHA256SUMS", _changed(listing, 100))
    with pytest.raises(Unverified, match="the data is not what was signed\\Z"):
        signed_digest(listed, listed + ".gpg", REAL_IMAGE)


def test_the_image_s_digest_comes_from_the_one_line_that_names_it(vendor, signer) -> None:
    vendor.sums(signer)
    assert vendor.ubuntu() == IMAGE_DIGEST
    assert vendor.asked() == [SUMS, SUMS_SIGNATURE]


def test_a_list_and_its_signature_from_two_hosts_of_their_own_names_verify(vendor, second, signer) -> None:
    # A person's own signed image: a list of another name, with a pre-signed URL's query, and its signature of another
    # name on another server. Each document is fetched from its own URL, the query sent as it was given.
    listing = vendor.sums(signer)
    vendor.put("images/CHECKSUMS", listing)
    second.put("keys/CHECKSUMS.sig", signer.sign(listing))
    listed = f"{vendor.base}/images/CHECKSUMS?X-Signature=a%2Bb~c&expires=1"
    digest = signed_digest(listed, f"{second.base}/keys/CHECKSUMS.sig", IMAGE, key=vendor.key)
    assert digest == IMAGE_DIGEST
    assert vendor.asked() == ["/images/CHECKSUMS?X-Signature=a%2Bb~c&expires=1"]
    assert second.asked() == ["/keys/CHECKSUMS.sig"]


def _connected(tunnel: _Tunnel) -> list[str]:
    """Each host:port a stand-in proxy was asked a tunnel to."""
    return [asked.split(b"\r\n")[0].split()[1].decode() for asked in tunnel.asked]


def test_a_list_and_its_signature_each_go_through_the_proxy_chosen_for_its_own_url(vendor, second, signer) -> None:
    # proxy.choose decides by a URL's host (no_proxy names hosts), so a list and its signature on two hosts may each
    # take another proxy, or none: each document goes through the one given for it, and asks it a tunnel to its own
    # host.
    listing = vendor.sums(signer)
    second.put("keys/CHECKSUMS.sig", signer.sign(listing))
    listed, signature = f"{vendor.base}{SUMS}", f"{second.base}/keys/CHECKSUMS.sig"
    first, other = _Tunnel(), _Tunnel()
    try:
        digest = signed_digest(
            listed, signature, IMAGE, key=vendor.key, list_proxy=first.url, signature_proxy=other.url
        )
        assert digest == IMAGE_DIGEST
        assert _connected(first) == [vendor.base.removeprefix("https://")]
        assert _connected(other) == [second.base.removeprefix("https://")]
        # The list through its proxy, the signature straight to its host.
        assert signed_digest(listed, signature, IMAGE, key=vendor.key, list_proxy=first.url) == IMAGE_DIGEST
        assert len(first.asked) == 2 and len(other.asked) == 1
        assert listed_digest(listed, IMAGE, proxy=other.url) == IMAGE_DIGEST
        assert _connected(other)[-1] == vendor.base.removeprefix("https://")
    finally:
        first.close()
        other.close()
    with pytest.raises(TypeError):
        signed_digest(listed, signature, IMAGE, key=vendor.key, proxy=None)  # type: ignore[call-arg]


def test_a_document_that_cannot_be_fetched_is_said_by_its_name_and_its_url(vendor, second, signer) -> None:
    # With a list and its signature on two hosts, a failure says which document, at which URL, failed - its query left
    # out - before the transport's own words, and keeps the transport's error.
    listing = vendor.sums(signer)
    second.put("keys/CHECKSUMS.sig", signer.sign(listing))
    refusing = _Tunnel(answer=b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
    signature = f"{second.base}/keys/CHECKSUMS.sig"
    try:
        with pytest.raises(NotFetched) as failed:
            signed_digest(
                f"{vendor.base}{SUMS}",
                signature + "?X-Signature=s3cr3t",
                IMAGE,
                key=vendor.key,
                signature_proxy=refusing.url,
            )
    finally:
        refusing.close()
    said = str(failed.value)
    assert said.startswith(f"the checksum list's signature, {signature}?…, could not be fetched: ")
    assert said.endswith("the proxy answered 403 to the tunnel") and "s3cr3t" not in said
    assert isinstance(failed.value.error, Unreachable) and str(failed.value.error) in said
    assert failed.value.__cause__ is None and failed.value.__context__ is None
    # The list was fetched, and the signature never reached its host.
    assert vendor.asked() == [SUMS] and second.asked() == []
    for made in (copy.copy(failed.value), pickle.loads(pickle.dumps(failed.value))):
        assert str(made) == said and str(made.error) == str(failed.value.error)


def test_a_key_given_as_its_text_verifies_with_the_fingerprint_it_is_found_by(vendor, signer, stranger) -> None:
    vendor.sums(signer)
    spaced = " ".join(signer.fingerprint[at : at + 4] for at in range(0, 40, 4)).lower()
    assert vendor.ubuntu(key=signer.public(), fingerprint=spaced) == IMAGE_DIGEST
    # Another key's text, by its own fingerprint: the list is not signed by it.
    with pytest.raises(Unverified, match=f"does not verify by the key {stranger.fingerprint}: a signature by another"):
        vendor.ubuntu(key=stranger.public(), fingerprint=stranger.fingerprint)


# ------------------------------------------------------------------------------------- what is refused ----


@pytest.mark.parametrize(
    ("make", "reason"),
    [
        ("changed", "the data is not what was signed"),
        ("stranger", "a signature by another key than {fingerprint}"),
        ("ahead", "a signature made after now, by this machine's clock"),
    ],
)
def test_a_manifest_whose_signature_does_not_verify_is_refused_after_its_signature(
    vendor, signer, stranger, make, reason
) -> None:
    if make == "changed":
        body = vendor.release(signer)
        vendor.put(f"claude/{RELEASE}/manifest.json", _changed(body))
    elif make == "stranger":
        vendor.release(stranger)
    else:
        vendor.release(signer, head=signer.head(created=int(time.time()) + 2 * 86400))
    with pytest.raises(Unverified) as refused:
        vendor.claude()
    said = reason.format(fingerprint=signer.fingerprint)
    assert str(refused.value) == (
        f"{vendor.base}/claude/{RELEASE}/manifest.json does not verify by the key {signer.fingerprint}: {said}"
    )
    assert vendor.asked() == [POINTER, MANIFEST, SIGNATURE]


@pytest.mark.parametrize("make", ["changed", "stranger", "ahead"])
def test_a_checksum_list_whose_signature_does_not_verify_is_refused(vendor, signer, stranger, make) -> None:
    if make == "changed":
        vendor.put(f"ubuntu/{FOLDER}/SHA256SUMS", _changed(vendor.sums(signer)))
    elif make == "stranger":
        vendor.sums(stranger)
    else:
        vendor.sums(signer, head=signer.head(created=int(time.time()) + 2 * 86400))
    with pytest.raises(Unverified, match=f"\\A{re.escape(vendor.base)}/ubuntu/{FOLDER}/SHA256SUMS does not verify"):
        vendor.ubuntu()
    assert vendor.asked() == [SUMS, SUMS_SIGNATURE]


def test_a_signature_made_a_little_after_now_is_no_forgery(vendor, signer) -> None:
    # An hour or two of skew between the clocks is not a day.
    vendor.release(signer, head=signer.head(created=int(time.time()) + 3600))
    assert vendor.claude().version == RELEASE


@pytest.mark.parametrize("version", ["2.1.50", "2.1.88", "2.0.400", "1.9.999", "2.1.88-beta.1"])
def test_a_version_below_the_first_signed_release_is_refused_before_it_is_fetched(vendor, signer, version) -> None:
    vendor.release(signer, version)
    with pytest.raises(NotARelease) as asked:
        vendor.claude(version)
    assert str(asked.value) == (
        f'the release asked for, "{version}", is not stable, latest or a version of 2.1.89 or later, the first whose'
        " release Anthropic signs"
    )
    assert vendor.asked() == []
    # Named by a channel, it is refused once the pointer is read, before its manifest is asked for.
    with pytest.raises(NotARelease) as named:
        vendor.claude("stable")
    assert str(named.value) == (
        f'{vendor.base}/claude/stable named "{version}", which is not a version of 2.1.89 or later, the first whose'
        " release Anthropic signs"
    )
    assert vendor.asked() == [POINTER]


@pytest.mark.parametrize("version", ["2.1.89", "2.1.89-beta.1", "2.2.0", "3.0.0", "10.0.0"])
def test_the_first_signed_release_and_any_later_one_is_asked_for(vendor, signer, version) -> None:
    vendor.release(signer, version)
    assert vendor.claude(version).version == version


# A version as a channel names one, built of its three numbers; what is no channel and no version is one of them with a
# character no version holds put anywhere in it, cut to two numbers, ended with a bare -, below the first release
# Anthropic signed, a channel spelt otherwise, or no text at all.
_NUMBER = st.integers(0, 10**4).map(str)
_VERSION = st.tuples(_NUMBER, _NUMBER, _NUMBER).map(".".join)
_NO_VERSION_HOLDS = st.sampled_from([" ", "\n", "\t", "/", "\\", "_", "+", ":", "\x00", "\x1b", "é", "\uff12", "v"])


@st.composite
def _with_one_more(draw, text: st.SearchStrategy[str]) -> str:
    """text with one character no version holds put at any place in it."""
    given = draw(text)
    at = draw(st.integers(0, len(given)))
    return given[:at] + draw(_NO_VERSION_HOLDS) + given[at:]


_NO_RELEASE = st.one_of(
    _with_one_more(st.one_of(_VERSION, st.sampled_from(downloads.CHANNELS))),
    st.tuples(_NUMBER, _NUMBER).map(".".join),
    _VERSION.map(lambda version: version + "-"),
    st.tuples(st.integers(0, 2), st.integers(0, 1), st.integers(0, 88))
    .filter(lambda numbers: numbers < (2, 1, 89))
    .map(lambda numbers: ".".join(map(str, numbers))),
    st.sampled_from(downloads.CHANNELS).map(str.capitalize),
    st.one_of(st.none(), st.integers(), st.floats(), st.lists(st.just(RELEASE), max_size=1)),
)


@given(wanted=_NO_RELEASE)
@example(wanted="")
@example(wanted="Stable")
@example(wanted="stable\n")
@example(wanted=f"{RELEASE}\n")
@example(wanted=f" {RELEASE}")
@example(wanted="2.1")
@example(wanted="v2.1.400")
@example(wanted=f"../{RELEASE}")
@example(wanted=f"{RELEASE}/x")
@example(wanted="2.1.400-")
@example(wanted="2.1.400-b/c")
@example(wanted="\uff12.1.400")
@example(wanted="9" * 5000 + ".1.1")
@example(wanted=7)
@example(wanted=None)
@settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
def test_what_is_no_channel_and_no_version_is_refused_before_anything_is_fetched(vendor, wanted) -> None:
    """One vendor serves every example: a refusal asks it nothing, so each example finds its log empty."""
    with pytest.raises(NotARelease, match="is not stable, latest or a version of 2.1.89 or later"):
        vendor.claude(wanted)
    assert vendor.asked() == []


def test_a_channel_that_names_no_version_is_refused_with_its_words_plain(vendor, signer) -> None:
    vendor.release(signer)
    vendor.put("claude/stable", "<html>\x1b[31mService\nunavailable</html>\n")
    with pytest.raises(NotARelease) as named:
        vendor.claude()
    assert str(named.value) == (
        f'{vendor.base}/claude/stable named "<html>Service\\nunavailable</html>", which is not a version of 2.1.89 or'
        " later, the first whose release Anthropic signs"
    )
    assert vendor.asked() == [POINTER]


def test_a_pointer_one_byte_past_its_cap_is_refused_and_read_no_further(vendor, signer) -> None:
    vendor.release(signer)
    # At the cap, the version and the space after it: today's trim takes the space off.
    vendor.put("claude/stable", RELEASE + " " * (POINTER_MOST - len(RELEASE)))
    assert vendor.claude().version == RELEASE
    vendor.put("claude/stable", RELEASE + " " * (POINTER_MOST + 1 - len(RELEASE)))
    with pytest.raises(Oversized) as refused:
        vendor.claude()
    assert str(refused.value) == f"{vendor.base}/claude/stable sent more than 255 bytes, which no channel's pointer is"
    assert vendor.asked() == [POINTER, MANIFEST, SIGNATURE, POINTER]


def test_a_manifest_one_byte_past_its_cap_is_refused_before_its_signature_is_asked_for(vendor, signer) -> None:
    padded = _manifest()
    padded += b" " * (DOCUMENT_MOST - len(padded))
    vendor.release(signer, manifest=padded)
    assert vendor.claude().version == RELEASE
    vendor.release(signer, manifest=padded + b" ")
    with pytest.raises(Oversized) as refused:
        vendor.claude()
    assert str(refused.value) == (
        f"{vendor.base}/claude/{RELEASE}/manifest.json sent more than {DOCUMENT_MOST} bytes, which no release's"
        " manifest is"
    )
    assert vendor.asked() == [POINTER, MANIFEST, SIGNATURE, POINTER, MANIFEST]


def test_a_signature_one_byte_past_its_cap_is_refused(vendor, signer) -> None:
    vendor.release(signer)
    vendor.put(f"claude/{RELEASE}/manifest.json.sig", b"-" * (DOCUMENT_MOST + 1))
    with pytest.raises(
        Oversized, match="manifest.json.sig sent more than 1048575 bytes, which no manifest's signature"
    ):
        vendor.claude()
    assert vendor.asked() == [POINTER, MANIFEST, SIGNATURE]


def test_a_checksum_list_one_byte_past_its_cap_is_refused_before_its_signature_is_asked_for(vendor, signer) -> None:
    listing = _sums()
    padded = listing + b"\n" * (DOCUMENT_MOST - len(listing))
    vendor.sums(signer, padded)
    assert vendor.ubuntu() == IMAGE_DIGEST
    vendor.sums(signer, padded + b"\n")
    with pytest.raises(Oversized, match="SHA256SUMS sent more than 1048575 bytes, which no checksum list is\\Z"):
        vendor.ubuntu()
    assert vendor.asked() == [SUMS, SUMS_SIGNATURE, SUMS]


@pytest.mark.parametrize(
    ("lines", "times"),
    [
        ((f"{'0' * 64} *other.img",), 0),
        # A name the image's is the start or the end of is not the image's.
        ((f"{IMAGE_DIGEST} *{IMAGE}.manifest", f"{IMAGE_DIGEST} *x{IMAGE}", f"{IMAGE_DIGEST} *{IMAGE[:-1]}"), 0),
        # Upper-case hex, or a digest one digit short, is no line of a list.
        ((f"{IMAGE_DIGEST.upper()} *{IMAGE}", f"{IMAGE_DIGEST[:-1]} *{IMAGE}"), 0),
        ((f"{IMAGE_DIGEST} *{IMAGE}", f"{'2' * 64}  {IMAGE}"), 2),
    ],
)
def test_a_checksum_list_that_names_the_image_not_once_is_refused(vendor, signer, lines, times) -> None:
    vendor.sums(signer, _sums(*lines))
    with pytest.raises(NotListed) as refused:
        vendor.ubuntu()
    assert str(refused.value) == (
        f'the signed checksum list {vendor.base}/ubuntu/{FOLDER}/SHA256SUMS names "{IMAGE}" {times} times, not once'
    )
    assert vendor.asked() == [SUMS, SUMS_SIGNATURE]


def test_an_unsigned_list_is_read_by_the_same_line_reader_and_no_signature_is_asked_for(vendor, signer) -> None:
    # An image held to its checksum alone, sha256:<the URL of a list>: the same lines, the same refusals.
    vendor.sums(signer)
    assert listed_digest(f"{vendor.base}{SUMS}", IMAGE) == IMAGE_DIGEST
    assert vendor.asked() == [SUMS]
    vendor.sums(signer, _sums(f"{IMAGE_DIGEST} *{IMAGE}", f"{'2' * 64}  {IMAGE}"))
    with pytest.raises(NotListed) as refused:
        listed_digest(f"{vendor.base}{SUMS}?token=x", IMAGE)
    assert str(refused.value) == f'the checksum list {vendor.base}{SUMS}?… names "{IMAGE}" 2 times, not once'


# A manifest as Anthropic might sign one: a JSON value, or an object whose version and platforms are each of the right
# form or not, its checksums a SHA-256 in lower case, in upper case, prefixed, or anything at all.
_CHECKSUM = st.one_of(
    st.sampled_from([DIGEST, DIGEST.upper(), "sha256:" + DIGEST, DIGEST + "0", DIGEST[:-1], DIGEST + "\n"]), st.text()
)
_ENTRY = st.one_of(st.fixed_dictionaries({"checksum": _CHECKSUM}), st.text(), st.none(), st.integers())
_PLATFORMS = st.one_of(
    st.dictionaries(
        st.one_of(st.sampled_from(["linux-x64", "linux-arm64", "Linux-X64", "../linux", "linux-x64/x", ""]), st.text()),
        _ENTRY,
        max_size=4,
    ),
    st.lists(_ENTRY, max_size=2),
    st.none(),
)
_MANIFEST = st.one_of(
    st.fixed_dictionaries(
        {"version": st.one_of(st.sampled_from([RELEASE, "2.1.399", RELEASE + " "]), st.none(), st.integers())},
        optional={"platforms": _PLATFORMS},
    ).map(lambda document: json.dumps(document).encode()),
    st.recursive(st.none() | st.booleans() | st.integers() | st.text(), lambda inner: st.lists(inner, max_size=3)).map(
        lambda document: json.dumps(document).encode()
    ),
    st.binary(max_size=32),
)


@given(manifest=_MANIFEST)
@example(manifest=_manifest("2.1.399"))
@example(manifest=_manifest(platforms={"linux-x64": {"checksum": DIGEST.upper()}}))
@settings(max_examples=40, suppress_health_check=[HealthCheck.function_scoped_fixture])
def test_a_signed_manifest_is_this_release_s_only_where_it_names_it_and_a_binary_s_sha_256(vendor, signer, manifest):
    """Each example signs and serves its manifest, so 40 of them: what comes back names the release asked for, and only
    binaries the manifest gives a SHA-256 in lower case under that platform's name; anything else is NotThisRelease,
    after the manifest and its signature alone were fetched."""
    vendor.release(signer, manifest=manifest)
    try:
        parsed = json.loads(manifest)
    except ValueError:
        parsed = None
    platforms = parsed.get("platforms") if isinstance(parsed, dict) else None
    try:
        release = vendor.claude(RELEASE)
    except NotThisRelease:
        release = None
    assert vendor.asked()[-2:] == [MANIFEST, SIGNATURE]
    if release is None:
        assert not (
            isinstance(parsed, dict)
            and parsed.get("version") == RELEASE
            and isinstance(platforms, dict)
            and platforms.get("linux-x64") == {"checksum": DIGEST}
        ), manifest
        return
    assert isinstance(parsed, dict) and parsed["version"] == RELEASE and isinstance(platforms, dict), manifest
    assert release.version == RELEASE and release.checksums
    for name, checksum in release.checksums.items():
        assert re.fullmatch("[0-9a-f]{64}", checksum) and platforms[name] == {"checksum": checksum}, manifest
        assert re.fullmatch("[a-z0-9]+(-[a-z0-9]+)*", name), name


@pytest.mark.parametrize(
    ("manifest", "said"),
    [
        (_manifest("2.1.399"), 'names version "2.1.399"'),
        (json.dumps({"platforms": {}}).encode(), "names version (a value of type NoneType)"),
        (b"[]", "is no JSON object"),
        (b"\xff not json", "is no JSON object"),
        (_manifest(platforms={}), "names no binary with a SHA-256"),
        (_manifest(platforms={"linux-x64": {"checksum": DIGEST.upper()}}), "names no binary with a SHA-256"),
    ],
)
def test_each_manifest_the_property_is_drawn_from_is_refused_with_its_own_reason(vendor, signer, manifest, said):
    vendor.release(signer, manifest=manifest)
    with pytest.raises(NotThisRelease, match=re.escape(said)):
        vendor.claude(RELEASE)
    assert vendor.asked() == [MANIFEST, SIGNATURE]


def test_a_platform_the_manifest_names_with_no_sha_256_or_by_no_platform_s_name_is_left_out(vendor, signer) -> None:
    platforms = {
        "linux-x64": {"checksum": DIGEST},
        "linux-arm64": {"checksum": "sha256:" + DIGEST},
        "linux-x64-musl": {"checksum": DIGEST + "0"},
        "darwin-x64": {"checksum": DIGEST + "\n"},
        "linux-x64/x": {"checksum": DIGEST},
        "../linux": {"checksum": DIGEST},
        "Linux-X64": {"checksum": DIGEST},
        "darwin-arm64": "not an entry",
        "win32-x64": {"binary": "claude.exe"},
    }
    vendor.release(signer, manifest=_manifest(platforms=platforms))
    assert vendor.claude(RELEASE).checksums == {"linux-x64": DIGEST}


@pytest.mark.parametrize("missing", ["claude/stable", f"claude/{RELEASE}/manifest.json.sig"])
def test_a_document_not_served_is_refused_by_its_status(vendor, signer, missing) -> None:
    # http.server's error page is longer than a channel's pointer: the status it came with is said, never the cap.
    vendor.release(signer)
    (vendor.root / missing).unlink()
    with pytest.raises(NotServed, match=f"/{re.escape(missing)} answered 404, not the "):
        vendor.claude()
    asked = [POINTER, MANIFEST, SIGNATURE]
    assert vendor.asked() == asked[: asked.index(f"/{missing}") + 1]


def test_a_redirect_is_an_answer_and_never_followed(vendor, signer) -> None:
    vendor.release(signer)
    (vendor.root / "claude" / "stable").unlink()
    (vendor.root / "claude" / "stable").mkdir()  # http.server answers a folder's path with no / by a 301 to it with one
    with pytest.raises(NotServed) as refused:
        vendor.claude()
    assert str(refused.value) == (
        f"{vendor.base}/claude/stable answered 301, a redirect, which is never followed, not the channel's pointer"
    )
    assert vendor.asked() == [POINTER]


def test_a_certificate_that_does_not_verify_sends_nothing(
    vendor, signer, pki, other_pki, tmp_path, monkeypatch
) -> None:
    vendor.release(signer)
    vendor.sums(signer)
    other = tmp_path / "other"
    other.mkdir()
    _certifi(monkeypatch, other, other_pki["ca"])
    calls = {
        f"the channel's pointer, {vendor.base}{POINTER}": vendor.claude,
        f"the checksum list, {vendor.base}{SUMS}": vendor.ubuntu,
        f"the checksum list, {vendor.base}{SUMS}?…": lambda: listed_digest(f"{vendor.base}{SUMS}?t=1", IMAGE),
    }
    for named, call in calls.items():
        with pytest.raises(NotFetched) as failed:
            call()
        # The document named, then the transport's own error, its words and its advice kept.
        assert isinstance(failed.value.error, Untrusted), named
        assert str(failed.value) == f"{named}, could not be fetched: {failed.value.error}"
        assert "tls_ca_file" in str(failed.value)
    assert vendor.asked() == []
    # The file the setting tls_ca_file names adds the fake's root to certifi's list: then it verifies.
    roots = tmp_path / "roots.pem"
    roots.write_text(pki["ca"])
    assert vendor.claude(tls_ca_file=roots).version == RELEASE
    assert vendor.ubuntu(tls_ca_file=str(roots)) == IMAGE_DIGEST


@st.composite
def _not_a_url(draw) -> str:
    """A checksum list's URL with at least one flaw, {host} the fake's: another scheme or none, a user or a password, a
    port that is none, a path that begins with //, a fragment, a host left out, or a character that is no visible
    ASCII put anywhere."""
    scheme = draw(st.sampled_from(["https", "http", "ftp", ""]))
    user = draw(st.sampled_from(["", "user@", "user:pass@", ":@"]))
    host = draw(st.sampled_from(["{host}", ""]))
    port = draw(st.sampled_from(["", ":0", ":99999", ":x"]))
    slashes = draw(st.sampled_from(["", "/", "//"]))
    fragment = draw(st.sampled_from(["", "#x", "#" + "a" * 8]))
    url = f"{scheme}://{user}{host}{port}{slashes}{SUMS}{fragment}"
    put = draw(st.one_of(st.none(), st.sampled_from([" ", "\n", "\t", "\r", "\x7f", "\x00", "é", "\u202e"])))
    if put is not None:
        at = draw(st.integers(0, len(url)))
        url = url[:at] + put + url[at:]
    assume(put is not None or (scheme, user, host, port, slashes, fragment) != ("https", "", "{host}", "", "", ""))
    return url


@given(url=_not_a_url())
@example(url="https://{host}//" + SUMS)
@example(url="https://user:pass@{host}" + SUMS)
@settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
def test_a_list_s_or_a_signature_s_url_that_is_not_one_is_refused_before_anything_is_fetched(vendor, url) -> None:
    """One vendor serves every example: a refusal asks it nothing, so each example finds its log empty."""
    url = url.replace("{host}", vendor.base.removeprefix("https://"))
    good = f"{vendor.base}{SUMS}"
    for listed, signature in ((url, good + ".gpg"), (good, url)):
        with pytest.raises(ValueError, match="URL"):
            signed_digest(listed, signature, IMAGE, key=vendor.key)
    with pytest.raises(ValueError, match="URL"):
        listed_digest(url, IMAGE)
    assert vendor.asked() == []


HTTPS_ONLY = "is an https:// address, fetched over https only"
NO_USER = "has no user, password or fragment"
SLASHES = "has a path that begins with //"
ONE_WORD = "one word of visible ASCII"


@pytest.mark.parametrize(
    ("url", "said"),
    [
        ("http://{host}" + SUMS, HTTPS_ONLY),
        ("ftp://{host}" + SUMS, HTTPS_ONLY),
        ("https://" + SUMS, HTTPS_ONLY),
        ("https://127.0.0.1:0" + SUMS, HTTPS_ONLY),
        ("https://127.0.0.1:99999" + SUMS, HTTPS_ONLY),
        ("https://user:pass@{host}" + SUMS, NO_USER),
        ("https://{host}" + SUMS + "#x", NO_USER),
        # The transport takes a path's leading slashes off: //ubuntu/... would be fetched as /ubuntu/..., another.
        ("https://{host}/" + SUMS, SLASHES),
        ("https://{host}//" + SUMS, SLASHES),
        ("https://{host}" + SUMS + " x", ONE_WORD),
        ("https://{host}" + SUMS + "\n", ONE_WORD),
        ("https://{host}" + SUMS + "\t", ONE_WORD),
        ("", ONE_WORD),
    ],
)
def test_each_url_the_property_is_drawn_from_is_refused_with_its_own_reason(vendor, url, said) -> None:
    url = url.replace("{host}", vendor.base.removeprefix("https://"))
    good = f"{vendor.base}{SUMS}"
    for listed, signature in ((url, good + ".gpg"), (good, url)):
        with pytest.raises(ValueError, match=re.escape(said)):
            signed_digest(listed, signature, IMAGE, key=vendor.key)
    with pytest.raises(ValueError, match=re.escape(said)):
        listed_digest(url, IMAGE)
    assert vendor.asked() == []


def test_a_url_that_is_no_text_is_refused_by_its_type(vendor) -> None:
    with pytest.raises(TypeError, match="URL is a str"):
        signed_digest(None, f"{vendor.base}{SUMS}.gpg", IMAGE, key=vendor.key)  # type: ignore[arg-type]
    assert vendor.asked() == []


@st.composite
def _not_a_file_name(draw) -> object:
    """A name with a / or an ASCII control character put anywhere in it, a name that is none (empty, . or ..), or no
    text at all."""
    name = draw(st.text(max_size=12))
    at = draw(st.integers(0, len(name)))
    put = draw(st.sampled_from(["/", "\x00", "\n", "\r", "\x1b", "\x1f", "\x7f"]))
    return draw(
        st.one_of(st.just(name[:at] + put + name[at:]), st.sampled_from(["", ".", ".."]), st.none(), st.integers())
    )


@given(file_name=_not_a_file_name())
@example(file_name="")
@example(file_name=".")
@example(file_name="..")
@example(file_name="a/b")
@example(file_name=f"{IMAGE}\n")
@example(file_name=f"{IMAGE}\r")
@example(file_name="\x1b[0m")
@example(file_name=7)
@example(file_name=None)
@settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
def test_a_file_name_that_is_not_one_is_refused_before_anything_is_fetched(vendor, file_name) -> None:
    """One vendor serves every example: a refusal asks it nothing, so each example finds its log empty."""
    with pytest.raises(ValueError, match="the image's file name is one name, with no / and no control character"):
        vendor.ubuntu(file_name)
    assert vendor.asked() == []


def test_a_base_that_is_not_https_or_a_key_that_is_not_one_is_refused(vendor, signer) -> None:
    vendor.release(signer)
    vendor.sums(signer)
    plain = vendor.base.replace("https://", "http://")
    with pytest.raises(ValueError, match="the transport takes an https:// address only"):
        claude_release(f"{plain}/claude", RELEASE, key=vendor.key)
    refusals = [
        (lambda: vendor.claude(key=vendor.key.armored()), TypeError, "the key is a keys.Key"),
        (lambda: vendor.ubuntu(key=7), TypeError, "the key is a keys.Key, or the armored text"),
        (lambda: vendor.ubuntu(fingerprint=signer.fingerprint), TypeError, "names its own fingerprint"),
        (lambda: vendor.ubuntu(key=signer.fingerprint), ValueError, "not one ASCII-armored PGP public key block"),
        (lambda: vendor.ubuntu(key=signer.public()), ValueError, "comes with the fingerprint it is found by"),
        (lambda: vendor.ubuntu(key=signer.public(), fingerprint="ABCD"), ValueError, "40 hex digits"),
    ]
    for call, error, said in refusals:
        with pytest.raises(error, match=re.escape(said)):
            call()
    assert vendor.asked() == []


def test_a_key_given_as_text_with_a_fingerprint_none_of_its_primary_keys_has_is_refused_before_anything_is_fetched(
    vendor, signer, stranger
) -> None:
    # openpgp would refuse it only once both documents were fetched, and say the key is not among the vendored ones,
    # which a person's own key never was.
    vendor.sums(signer)
    with pytest.raises(ValueError) as refused:
        vendor.ubuntu(key=signer.public(), fingerprint=stranger.fingerprint.lower())
    assert str(refused.value) == (
        f"the key given as text holds no primary key whose fingerprint is {stranger.fingerprint}: give the fingerprint"
        " of its primary key, never a subkey's"
    )
    assert "vendored" not in str(refused.value)
    assert vendor.asked() == []


def test_a_key_given_as_text_with_one_of_its_subkeys_fingerprints_is_refused_before_anything_is_fetched(
    vendor, signer, stranger
) -> None:
    """openpgp finds a key by its primary key alone, so the fingerprint of a subkey the text holds, a packet of tag 14
    with a key's body as a primary key's has, is refused as a stranger's is: a check that took a subkey's packet for a
    primary key's would hand openpgp a fingerprint it never finds, and its refusal would call the key not vendored."""
    vendor.sums(signer)
    given = packet(6, signer.body) + packet(13, b"A test key <test@example.invalid>") + packet(14, stranger.body)
    with pytest.raises(ValueError) as refused:
        vendor.ubuntu(key=armor("PUBLIC KEY BLOCK", given), fingerprint=stranger.fingerprint)
    assert str(refused.value) == (
        f"the key given as text holds no primary key whose fingerprint is {stranger.fingerprint}: give the fingerprint"
        " of its primary key, never a subkey's"
    )
    assert vendor.asked() == []


def test_a_refusal_of_openpgp_s_with_no_words_is_a_refusal(vendor, stranger, monkeypatch) -> None:
    # Whether a document verified is decided by whether openpgp.verify returned, never by what its refusal says: a
    # Refused with no words, which no raise of today's openpgp.py makes, would otherwise hand back a stranger's release.
    vendor.release(stranger)
    vendor.sums(stranger)

    def wordless(*args, **kwargs) -> None:
        raise openpgp.Refused()

    monkeypatch.setattr(openpgp, "verify", wordless)
    for call in (vendor.claude, vendor.ubuntu):
        with pytest.raises(Unverified, match=r"does not verify by the key [0-9A-F]{40}: no reason given\Z"):
            call()


# ------------------------------------------------------------------------ held equal to the template's rows ----


def test_the_list_and_its_signature_are_the_template_s_rows() -> None:
    # The settings give the list and its signature as two URLs, which signed_digest takes as they are: the list's
    # (sha256:<its URL>), and the signature's, <the list's URL>.gpg by default for Ubuntu's own.
    checksum = str(registry.row("proxmox_template_image_checksum").default)
    listed = checksum.removeprefix("sha256:")
    assert downloads._split(listed, "checksum list") == (
        "https://cloud-images.ubuntu.com",
        "/minimal/releases/noble/release/SHA256SUMS",
    )
    assert registry.row("proxmox_template_image_signature").default(proxmox_template_image_checksum=checksum) == (
        f"{listed}.gpg"
    )
    # No fingerprint and no key given: the vendored key's own.
    assert registry.row("proxmox_template_image_key").default == ""
    assert registry.row("proxmox_template_image_fingerprint").default == ""


def _today_s_digests(listing: bytes, name: str) -> list[str]:
    """The digests today's role reads from a list for name: image_signature.yml's pattern, in Python."""
    return re.findall(rf"^([0-9a-f]{{64}}) [ *]{re.escape(name)}\r?$", listing.decode("utf-8"), re.M)


@pytest.mark.parametrize(
    "listing",
    [
        _sums(),
        _sums(f"{IMAGE_DIGEST}  {IMAGE}"),
        "".join(f"{line}\r\n" for line in (f"{'0' * 64} *a.img", f"{IMAGE_DIGEST} *{IMAGE}")).encode(),
        _sums(f"{IMAGE_DIGEST} *{IMAGE}").rstrip(b"\n"),
        _sums(f"{IMAGE_DIGEST} *{IMAGE} ", f"{'3' * 64} *{IMAGE}"),
    ],
)
def test_the_line_read_is_the_one_today_s_role_reads(vendor, signer, listing) -> None:
    vendor.sums(signer, listing)
    assert [vendor.ubuntu()] == _today_s_digests(listing, IMAGE)


# ----------------------------------------------------------------------------------------- the rules ----

# The one module of the new engine that verifies a vendor's signature, with why.
VERIFIERS = {
    "lib/claude_vm/vendors/downloads.py": "Claude Code's manifest and Ubuntu's checksum list, each held to its"
    " signature before anything of it is returned: E12 and F10 call it, never openpgp itself",
}
# The vendored key files, which only keys.py names.
KEY_FILES = ("claude-code.asc", "ubuntu-cloudimage.asc")


def _verifies(text: str, path: Path) -> bool:
    """Whether a module reaches today's openpgp: by any road an import statement has, by a name of downloads.py's
    taken from it (its openpgp or verify), or by openpgp read off any name (downloads.openpgp.verify)."""
    tree = ast.parse(text)
    if any(_within(module, ("openpgp",)) for module in _imported(tree, _package(path), every=True)):
        return True
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr == "openpgp":
            return True
        if isinstance(node, ast.ImportFrom) and any(alias.name in ("openpgp", "verify") for alias in node.names):
            if any(_within(module, ("vendors.downloads",)) for module in _imported(node, _package(path))):
                return True
    return False


def test_only_downloads_verifies_a_signature_and_only_keys_names_a_key_file() -> None:
    verifiers, naming = set(), set()
    for path in _new_engine():
        text = path.read_text()
        if path.suffix == ".py" and _verifies(text, path):
            verifiers.add(_rel(path))
        strings = [node.value for node in ast.walk(ast.parse(text)) if isinstance(node, ast.Constant)]
        if any(isinstance(value, str) and any(name in value for name in KEY_FILES) for value in strings):
            naming.add(_rel(path))
    assert verifiers == set(VERIFIERS)
    assert naming == {"lib/claude_vm/vendors/keys.py"}


@pytest.mark.parametrize(
    "source",
    [
        "from .. import openpgp",
        "from ..openpgp import verify",
        "from claude_vm import openpgp",
        "from claude_vm.openpgp import Refused",
        "import claude_vm.openpgp",
        "def f():\n    from .. import openpgp\n",
        "from claude_vm.vendors.downloads import openpgp",
        "from ..vendors.downloads import openpgp",
        "from ..vendors.downloads import verify",
        "from ..vendors import downloads\ndownloads.openpgp.verify(data, signature, key, fingerprint)",
    ],
)
def test_the_scan_sees_each_way_to_openpgp(source) -> None:
    assert _verifies(source, REPO / "lib" / "claude_vm" / "engine" / "x.py")
    assert not _verifies(
        "from . import keys\nfrom ..text import plain_text", REPO / "lib" / "claude_vm" / "vendors" / "x.py"
    )
    assert not _verifies(
        "from ..vendors.downloads import signed_digest", REPO / "lib" / "claude_vm" / "engine" / "x.py"
    )


def test_every_vendored_key_is_read_from_where_its_one_reader_keeps_it() -> None:
    # Each beside the engine's vendors, since the roles that kept them went (K25, K28).
    kept = {
        "claude-code": REPO / "lib" / "claude_vm" / "vendors",
        "ubuntu-cloud-image": REPO / "lib" / "claude_vm" / "vendors",
    }
    assert set(keys.KEYS) == set(kept)
    for name, key in keys.KEYS.items():
        assert key.file.parent == kept[name], name
        assert key.armored().startswith("-----BEGIN PGP PUBLIC KEY BLOCK-----"), name
        assert re.fullmatch(r"[0-9A-F]{40}", key.fingerprint), name
