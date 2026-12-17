"""The browser job: the controller's page in a real Chromium, driven by Playwright for Python through
tests/browser/served.py (docs/architecture/engine/11-control.md §16.11; the hosting plan's sections 17.5 and 17.7):
its passkey ceremonies with Chromium's virtual authenticator, which sets the user-verification flag (X12); the policy
headers and no violation of them; each phone rule at 360, 384, 402 and 767 px, by tests/browser/rules.js; a run's stream
after a sleep and after a fresh load while behind (X18); the installed page, its worker and its offline page; and
axe-core's checks in light and dark.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Browser, BrowserContext, Page, expect, sync_playwright
from served import MARKUP, NAME, ORIGIN, PHONE, PHONE2, RUN_JOB, Served, served

from claude_vm.control.service.page import guard, session

AXE = Path(__file__).with_name("axe.min.js")
AXE_SHA256 = "29348999450cdf2849a8e70b7912fc2da85a849da39c0d0d5394f51d4a9ed95c"
WIDTHS = (360, 384, 402, 767)
DESKTOP = 1280
POLICY = {key.decode(): value.decode() for key, value in guard.POLICY}
SCREENS = (
    "/",
    "/vm/pve/alpha",
    "/vm/pve/beta",
    "/vm/nuc/web",
    "/new",
    "/runs",
    f"/runs/{RUN_JOB}",
    "/delete?names=alpha&host=pve",
    "/settings",
    "/hosts",
    "/credentials",
    "/operations",
    "/operations/deploy",
    "/control",
    "/setup",
    "/signin",
    "/unlock",
    "/offline",
)
WATCHED = """
window.__aw_violations = [];
document.addEventListener("securitypolicyviolation", (event) => {
  window.__aw_violations.push(`${event.violatedDirective} ${event.blockedURI}`);
});
"""
RULES = (Path(__file__).parent / "rules.js").read_text()


@pytest.fixture(scope="module")
def page_served() -> Iterator[Served]:
    with served() as running:
        yield running


@pytest.fixture(scope="module")
def chromium(page_served: Served) -> Iterator[Browser]:
    with sync_playwright() as playwright:
        launched = playwright.chromium.launch(
            args=[f"--ignore-certificate-errors-spki-list={page_served.spki}"], proxy={"server": page_served.proxy}
        )
        yield launched
        launched.close()


@dataclass
class Watched:
    """A browser context, and every console error and uncaught error of its pages."""

    context: BrowserContext
    errors: list[str] = field(default_factory=list[str])

    def broken(self, page: Page) -> list[str]:
        """The errors so far, and the violations of the policy page's document saw; both cleared."""
        said = [*self.errors, *page.evaluate("window.__aw_violations.splice(0)")]
        self.errors.clear()
        return said


def _context(chromium: Browser, running: Served, width: int, scheme: str = "light", **more: Any) -> Watched:
    """A context at width, a phone's below 768 px, with a session of phone1's, watched."""
    phone = width < 768
    context = chromium.new_context(
        viewport={"width": width, "height": 800},
        is_mobile=phone,
        has_touch=phone,
        color_scheme=scheme,
        **more,
    )
    cookie = {"name": session.COOKIE, "value": running.session(), "url": ORIGIN, "secure": True, "httpOnly": True}
    context.add_cookies([{**cookie, "sameSite": "Strict"}])
    return _watched(context)


def _watched(context: BrowserContext) -> Watched:
    context.add_init_script(WATCHED)
    watched = Watched(context)
    context.on("console", lambda message: watched.errors.append(message.text) if message.type == "error" else None)
    context.on("weberror", lambda error: watched.errors.append(str(error.error)))
    return watched


def test_the_vendored_axe_core_is_the_file_its_hash_names() -> None:
    assert hashlib.sha256(AXE.read_bytes()).hexdigest() == AXE_SHA256


def test_a_first_passkey_is_made_by_its_link_then_signs_in_and_unlocks_with_user_verification(
    page_served: Served, chromium: Browser
) -> None:
    """The ceremonies through the browser's own WebAuthn: the link's fragment read and dropped from the address, the
    code compared, the passkey made resident and verified, the session's cookie set as the hosting plan's 17.6 says;
    a sign-in by it, one refused where the authenticator cannot verify the user, and the unlock, which asks it again."""
    page_served.forwarding.address = PHONE2
    try:
        watched = _watched(chromium.new_context(viewport={"width": 360, "height": 800}, is_mobile=True, has_touch=True))
        context = watched.context
        page = context.new_page()
        devtools = context.new_cdp_session(page)
        devtools.send("WebAuthn.enable", {"enableUI": False})
        options = {"protocol": "ctap2", "transport": "internal", "hasResidentKey": True, "hasUserVerification": True}
        options |= {"isUserVerified": True, "automaticPresenceSimulation": True}
        authenticator = devtools.send("WebAuthn.addVirtualAuthenticator", {"options": options})["authenticatorId"]
        link = page_served.link("phone2", "nPHONE2")
        page.goto(str(link["link"]))
        page.locator("#compare").wait_for()
        assert page.url == f"{ORIGIN}/enrol" and page.locator("#code").text_content() == link["code"]
        page.locator("#same").click()
        page.locator("#saved").wait_for()
        (made,) = [one for one in context.cookies() if one["name"] == session.COOKIE]
        assert (made["secure"], made["httpOnly"], made["sameSite"], made["path"]) == (True, True, "Strict", "/")
        (credential,) = devtools.send("WebAuthn.getCredentials", {"authenticatorId": authenticator})["credentials"]
        assert credential["isResidentCredential"] and credential["rpId"] == NAME
        assert page_served.rows("SELECT count(*) FROM passkeys") == [(1,)]

        def signed_in(verified: bool) -> bool:
            devtools.send("WebAuthn.setUserVerified", {"authenticatorId": authenticator, "isUserVerified": verified})
            context.clear_cookies()
            page.goto(f"{ORIGIN}/signin")
            page.locator("#go").click()
            if verified:
                page.wait_for_url(f"{ORIGIN}/")
            else:
                expect(page.locator("#said")).to_be_visible()
            return any(one["name"] == session.COOKIE for one in context.cookies())

        assert signed_in(True)
        assert not signed_in(False) and page.url == f"{ORIGIN}/signin"
        assert signed_in(True)
        page_served.keys.sealed = True
        page.goto(f"{ORIGIN}/unlock")
        page.locator("#passphrase").fill("canned-L41-passphrase")
        page.locator("#go").click()
        page.locator("#done").wait_for()
        assert page_served.keys.given == ["canned-L41-passphrase"] and not page_served.keys.sealed
        assert watched.broken(page) == []
        context.close()
    finally:
        page_served.forwarding.address = PHONE
        page_served.keys.sealed = False


def test_every_screen_at_a_phone_s_widths_keeps_the_phone_rules_and_every_answer_its_policy(
    page_served: Served, chromium: Browser
) -> None:
    """The plan's 17.5 at 360, 384, 402 and 767 px on every screen, its folded sections open, and 17.6's headers on each
    document, with no console error and no violation of the policy: every rule broken is listed, by width and screen."""
    broken: list[str] = []
    for width in WIDTHS:
        watched = _context(chromium, page_served, width)
        page = watched.context.new_page()
        for path in SCREENS:
            answer = page.goto(f"{ORIGIN}{path}")
            assert answer is not None and answer.status == 200, (path, answer and answer.status)
            headers = answer.headers
            unheld = {key: headers.get(key) for key, value in POLICY.items() if headers.get(key) != value}
            broken += [f"{width} {path}: {said}" for said in (*page.evaluate(RULES), *watched.broken(page))]
            broken += [f"{width} {path}: header {key} is {value}" for key, value in unheld.items()]
        watched.context.close()
    assert not broken, "\n".join(broken)


def test_the_screens_scripts_copy_open_fold_compare_and_draw_markup_as_text(
    page_served: Served, chromium: Browser
) -> None:
    """What the in-process tests could only read (L36, L38): Copy puts the exact command on the clipboard, a machine's
    card opens its page, a section folds, a value with markup shows as its text, and the delete's Continue waits for the
    names typed."""
    watched = _context(chromium, page_served, WIDTHS[0])
    watched.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=ORIGIN)
    page = watched.context.new_page()
    page.goto(f"{ORIGIN}/")
    assert MARKUP in str(page.locator("main").text_content()) and page.locator('img[src="/x"]').count() == 0
    page.locator('a.mname[href="/vm/pve/alpha"]').click()
    page.wait_for_url(f"{ORIGIN}/vm/pve/alpha")
    copy = page.locator("button[data-copy]").first
    copy.click()
    assert page.evaluate("navigator.clipboard.readText()") == copy.get_attribute("data-copy")
    folded = page.locator("details").first
    opened = folded.evaluate("element => element.open")
    folded.locator("summary").click()
    assert folded.evaluate("element => element.open") is not opened
    page.goto(f"{ORIGIN}/delete?names=alpha&host=pve")
    go = page.locator("#go")
    assert go.is_disabled()
    page.locator("#typed").fill("alpha")
    expect(go).to_be_enabled()
    assert watched.broken(page) == []
    watched.context.close()


def _reports(first: int, last: int) -> list[dict[str, object]]:
    return [{"kind": "report", "machine": None, "text": f"line {at}", "data": {}} for at in range(first, last + 1)]


def _logged(page: Page) -> list[str]:
    return [line for line in str(page.locator("#log").text_content()).split("\n") if line]


def test_a_run_s_stream_takes_up_from_its_cursor_after_a_sleep_and_a_fresh_load_behind_draws_every_event_once(
    page_served: Served, chromium: Browser
) -> None:
    """The plan's 17.4 as X18 found it on the iPhone: a page frozen while its stream is cut and events go on reopens
    from its own cursor (its clock run past 35 s, the stale mark), and a page loaded afresh while behind draws from the
    start; neither loses or doubles an event, and the end closes it."""
    stages = [{"key": "provision", "label": "Create and start"}]
    data = {"title": "Create delta", "stages": stages}
    declared = {"kind": "run.declared", "machine": None, "text": "", "data": data}
    page_served.said(RUN_JOB, declared, *_reports(1, 5))
    watched = _context(chromium, page_served, WIDTHS[0])
    page = watched.context.new_page()
    page.clock.install()
    page.goto(f"{ORIGIN}/runs/{RUN_JOB}")
    expect(page.locator("#log")).to_contain_text("line 5")
    devtools = watched.context.new_cdp_session(page)
    devtools.send("Page.setWebLifecycleState", {"state": "frozen"})
    page_served.cut(False)
    page_served.said(RUN_JOB, *_reports(6, 10))
    devtools.send("Page.setWebLifecycleState", {"state": "active"})
    page.clock.run_for(36_000)
    expect(page.locator("#log")).to_contain_text("line 10")
    assert _logged(page) == [f"line {at}" for at in range(1, 11)]
    cut = [said for said in watched.broken(page) if not said.startswith("Failed to load resource: net::ERR_")]
    assert cut == []
    page.goto(f"{ORIGIN}/runs")
    page_served.said(RUN_JOB, *_reports(11, 15))
    page.goto(f"{ORIGIN}/runs/{RUN_JOB}")
    expect(page.locator("#log")).to_contain_text("line 15")
    assert _logged(page) == [f"line {at}" for at in range(1, 16)]
    page_served.write("UPDATE jobs SET state = 'succeeded', ended_at = 1 WHERE id = ?", RUN_JOB)
    page_served.said(RUN_JOB, {"kind": "end", "machine": None, "text": "", "data": {"outcome": "succeeded"}})
    page.locator("#cancel").wait_for(state="hidden")
    assert _logged(page) == [f"line {at}" for at in range(1, 16)] and watched.broken(page) == []
    watched.context.close()


def test_the_page_installs_and_its_worker_serves_the_offline_page_alone_never_a_fleet_document(
    page_served: Served, chromium: Browser
) -> None:
    """The plan's 17.5: a manifest Chromium reads with no error and finds installable, a worker for the whole page that
    keeps the offline page and the stylesheet alone, and, with the control VM out of reach, that page in place of every
    screen, a machine's too, until it is reached again."""
    watched = _context(chromium, page_served, WIDTHS[0])
    page = watched.context.new_page()
    page.goto(f"{ORIGIN}/")
    devtools = watched.context.new_cdp_session(page)
    manifest = devtools.send("Page.getAppManifest", {})
    assert manifest["errors"] == [] and manifest["url"] == f"{ORIGIN}/static/manifest.webmanifest"
    assert devtools.send("Page.getInstallabilityErrors", {})["installabilityErrors"] == []
    assert page.evaluate("navigator.serviceWorker.ready.then((ready) => ready.scope)") == f"{ORIGIN}/"
    page.reload()
    assert page.evaluate("navigator.serviceWorker.controller !== null")
    page.goto(f"{ORIGIN}/vm/pve/alpha")
    kept = page.evaluate(
        "caches.keys()"
        ".then((names) => Promise.all(names.map((name) => caches.open(name).then((cache) => cache.keys()))))"
        ".then((each) => each.flat().map((request) => request.url).sort())"
    )
    assert kept == [f"{ORIGIN}/offline", f"{ORIGIN}/static/page.css"]
    page_served.cut(True)
    try:
        for path in ("/vm/pve/alpha", "/"):
            page.goto(f"{ORIGIN}{path}")
            assert page.locator("h1").text_content() == "Cannot reach the control VM", path
            assert "alpha" not in str(page.locator("body").text_content())
            assert page.evaluate("getComputedStyle(document.body).backgroundColor") == "rgb(231, 235, 239)"
    finally:
        page_served.cut(False)
    page.goto(f"{ORIGIN}/")
    assert "alpha" in str(page.locator("main").text_content())
    watched.context.close()


def test_axe_core_finds_nothing_on_any_screen_at_a_phone_s_width_and_the_desktop_s_in_light_and_dark(
    page_served: Served, chromium: Browser
) -> None:
    """axe-core's WCAG 2.2 A and AA rules on every screen, its folded sections open; its one file injected in a context
    that bypasses the page's policy, which holds the page's own scripts alone."""
    source = AXE.read_text()
    assert hashlib.sha256(source.encode()).hexdigest() == AXE_SHA256
    tags = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22a", "wcag22aa"]
    found: list[str] = []
    for width in (WIDTHS[0], DESKTOP):
        for scheme in ("light", "dark"):
            watched = _context(chromium, page_served, width, scheme, bypass_csp=True)
            watched.context.add_init_script(source)
            page = watched.context.new_page()
            for path in SCREENS:
                page.goto(f"{ORIGIN}{path}")
                page.evaluate("document.querySelectorAll('details').forEach((folded) => { folded.open = true; })")
                answer = page.evaluate("(tags) => axe.run(document, {runOnly: {type: 'tag', values: tags}})", tags)
                for violation in answer["violations"]:
                    targets = [str(node["target"]) for node in violation["nodes"]][:3]
                    found.append(f"{width} {scheme} {path}: {violation['id']} {targets}")
            watched.context.close()
    assert not found, "\n".join(found)
