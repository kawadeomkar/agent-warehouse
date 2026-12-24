"""The installed page's files, lib/claude_vm/control/service/page/static/ (docs/architecture/engine/11-control.md
§16.11, the hosting plan's 17.5): its manifest, icons, worker and offline page, served through page/ceremony.py in this
process; and tests/browser/'s vendored axe-core, held to its hash. The browser job drives the same files in Chromium.
"""

from __future__ import annotations

import hashlib
import json
import re
import struct
from pathlib import Path

import pytest
from test_control_passkeys import PHONE, STRANGER, Soft, _page

from claude_vm.control.service.page import ceremony, guard

REPO = Path(__file__).resolve().parents[2]
AXE = REPO / "tests" / "browser" / "axe.min.js"
# axe-core 4.14.1's axe.min.js, as npm's tarball holds it (its integrity checked when it was vendored).
AXE_SHA256 = "29348999450cdf2849a8e70b7912fc2da85a849da39c0d0d5394f51d4a9ed95c"
SHELL = ["/offline", "/static/page.css"]
# Every answer's headers, whole: Trusted Types required with the worker's one policy, and the referrer to the page's
# own origin alone, so that a form the browser posts by itself carries its Origin (review 595 C1).
POLICY = {
    "content-security-policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
    "connect-src 'self'; manifest-src 'self'; worker-src 'self'; form-action 'self'; base-uri 'none'; "
    "frame-ancestors 'none'; require-trusted-types-for 'script'; trusted-types page-worker",
    "x-content-type-options": "nosniff",
    "referrer-policy": "same-origin",
    "cross-origin-opener-policy": "same-origin",
    "cross-origin-resource-policy": "same-origin",
    "permissions-policy": "publickey-credentials-get=(self), publickey-credentials-create=(self)",
    "cache-control": "no-store",
}


def _png_size(data: bytes) -> tuple[int, int]:
    assert data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR", data[:16]
    return struct.unpack(">II", data[16:24])


def test_the_vendored_axe_core_is_the_release_its_hash_names() -> None:
    assert hashlib.sha256(AXE.read_bytes()).hexdigest() == AXE_SHA256


def test_a_passkey_the_browser_refuses_to_make_where_one_is_held_already_is_said_in_words() -> None:
    """L43's fourth round (L10, found live at the sitting): the enrolment's refused create (InvalidStateError: the
    place chosen holds a passkey for this controller already) is said in words with what to pick instead (HELD),
    never as the error's bare name; any other refusal keeps its name."""
    script = (ceremony.STATIC / "ceremony.js").read_text()
    held = re.search(r'^const HELD =\n  "(.+)" \+\n  "(.+)";$', script, re.MULTILINE)
    assert held is not None and "holds one" in held.group(1) and "Choose another place" in held.group(2)
    made = 'over(failure.name === "InvalidStateError" ? HELD : `The passkey was not made: ${failure.name}.`, true);'
    assert script.count(made) == 1 and script.count("The passkey was not made") == 1


def test_the_manifest_names_the_whole_page_standalone_and_its_icons_are_the_sizes_it_says() -> None:
    manifest = json.loads((ceremony.STATIC / "manifest.webmanifest").read_text())
    assert {key: manifest[key] for key in ("id", "start_url", "scope", "display")} == dict.fromkeys(
        ("id", "start_url", "scope"), "/"
    ) | {"display": "standalone"}
    sizes = {}
    for icon in manifest["icons"]:
        name = icon["src"].removeprefix("/static/")
        assert icon["type"] == ceremony.FILES[name] == "image/png" and icon["purpose"] == "any"
        width, height = _png_size((ceremony.STATIC / name).read_bytes())
        sizes[icon["sizes"]] = f"{width}x{height}"
    assert sizes == {"192x192": "192x192", "512x512": "512x512"}
    worker = (ceremony.STATIC / ceremony.WORKER).read_text()
    shell = re.search(r"^const SHELL = \[OFFLINE, (.*)\];$", worker, re.MULTILINE)
    assert shell is not None and ['"/offline"', *shell.group(1).split(", ")] == [f'"{path}"' for path in SHELL]
    assert "cache.put" not in worker and worker.count("caches.match(") == 2
    assert {key.decode(): value.decode() for key, value in guard.POLICY} == POLICY
    script = (ceremony.STATIC / "ceremony.js").read_text()
    assert 'createPolicy("page-worker"' in script
    assert f'const WORKER = "/static/{ceremony.WORKER}";' in script


@pytest.mark.anyio
async def test_the_installed_page_s_files_are_served_by_their_types_and_its_offline_page_to_a_device_alone(
    tmp_path: Path,
) -> None:
    async with _page(tmp_path) as page:
        await page.enrol(Soft())
        served = {name: await page.get(f"/static/{name}") for name in ceremony.FILES}
        offline, stranger = await page.get("/offline"), await page.get("/offline", STRANGER)
        signin = await page.get("/signin", PHONE)
    assert {name: answer.status_code for name, answer in served.items()} == dict.fromkeys(ceremony.FILES, 200)
    types = {name: answer.headers["content-type"] for name, answer in served.items()}
    assert types == ceremony.FILES
    allowed = {name: answer.headers.get("service-worker-allowed") for name, answer in served.items()}
    assert allowed == dict.fromkeys(ceremony.FILES) | {ceremony.WORKER: "/"}
    templates = ceremony.STATIC.parent / "templates"
    shell = b"".join((templates / name).read_bytes() for name in ("base.html", "offline.html"))
    kept = served["page.css"].content + shell
    named = f'const CACHE = "page-shell-{hashlib.sha256(kept).hexdigest()[:16]}";'
    files = {name: (ceremony.STATIC / name).read_bytes() for name in ceremony.FILES}
    changed = ceremony.worker(files | {"page.css": files["page.css"] + b"p {}"})
    assert named in served[ceremony.WORKER].text and named.encode() not in changed and b"page-shell-" in changed
    assert offline.status_code == 200 and "<h1>Cannot reach the control VM</h1>" in offline.text
    assert offline.headers["cache-control"] == "no-store" and stranger.status_code == 403
    assert '<link rel="manifest" href="/static/manifest.webmanifest">' in signin.text
