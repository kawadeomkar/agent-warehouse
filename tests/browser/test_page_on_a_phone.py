"""The browser job: the controller's page in a real Chromium, driven by Playwright for Python through
tests/browser/served.py (docs/architecture/engine/11-control.md §16.11; the hosting plan's sections 17.5 and 17.7):
its passkey ceremonies and an approval with Chromium's virtual authenticator, which sets the user-verification flag
(X12); the policy headers, no violation of them and each refusal of Trusted Types; every form the browser posts by
itself past the guard; each phone rule at 360, 384, 402 and 767 px, by tests/browser/rules.js; a run's stream after a
sleep, by each way it reopens, after a fresh load while behind (X18) and while hidden; notifications' Turn on (L42); the
installed page, its worker and its offline page, none under a one-time link; and axe-core's checks in light and dark.
axe-core's file is held to its hash by tests/unit/test_control_phone.py.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from playwright.sync_api import Browser, BrowserContext, Page, Request, expect, sync_playwright
from served import HANDLE, HIDDEN_JOB, MARKUP, NAME, ORIGIN, PHONE, PHONE2, QUIET_JOB, RUN_JOB, Served, served

from claude_vm.control.service import push
from claude_vm.control.service.page import ceremony, guard, session

AXE = Path(__file__).with_name("axe.min.js")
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
    "/control",
    "/setup",
    "/signin",
    "/unlock",
    "/enrol",
    "/offline",
)
WATCHED = """
window.__aw_violations = [];
document.addEventListener("securitypolicyviolation", (event) => {
  window.__aw_violations.push(`${event.violatedDirective} ${event.blockedURI}`);
});
"""
RULES = (Path(__file__).parent / "rules.js").read_text()
# Each policy the page makes kept, so a test can ask the worker's policy for another script's URL.
POLICIES = """
if (window.trustedTypes) {
  const made = trustedTypes.createPolicy.bind(trustedTypes);
  window.__aw_policies = [];
  trustedTypes.createPolicy = (name, rules) => {
    const policy = made(name, rules);
    window.__aw_policies.push(policy);
    return policy;
  };
}
"""
# Each sink and policy Trusted Types holds, tried once on one screen: the name of what each threw, or "ran".
REFUSALS = """async () => {
  const tries = {
    another: () => trustedTypes.createPolicy("another", { createScriptURL: (url) => url }),
    twice: () => trustedTypes.createPolicy("page-worker", { createScriptURL: (url) => url }),
    default: () => trustedTypes.createPolicy("default", { createHTML: (text) => text }),
    html: () => { document.createElement("div").innerHTML = "<b>bold</b>"; },
    worker: () => navigator.serviceWorker.register("/static/sw.js", { scope: "/" }),
    other: () => window.__aw_policies[0].createScriptURL("/static/other.js"),
  };
  const said = {};
  for (const [name, tried] of Object.entries(tries)) {
    try {
      await tried();
      said[name] = "ran";
    } catch (failure) {
      said[name] = failure.name;
    }
  }
  const kept = window.__aw_policies.map((policy) => policy.name);
  return { said, kept, worker: String(window.__aw_policies[0].createScriptURL("/static/sw.js")) };
}"""


@pytest.fixture(scope="module")
def page_served() -> Iterator[Served]:
    with served() as running:
        yield running


@pytest.fixture(autouse=True)
def reaches_no_socket_of_the_machine(page_served: Served) -> Iterator[None]:
    """Each test fails where anything of the page tried a socket outside the stand-in's folder, the machine's own key
    holder's above all (review 599 L1)."""
    yield
    reached, page_served.keys.reached[:] = list(page_served.keys.reached), []
    assert reached == []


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


@pytest.fixture(scope="module")
def screens(page_served: Served, chromium: Browser) -> tuple[str, ...]:
    """SCREENS, and those the stand-in makes: every operation /operations lists, an approval's page and a phone's
    one-time link's; and /setup with its Claude task answered, so its later tasks are open."""
    page_served.answer("claude", way="each")
    watched = _context(chromium, page_served, DESKTOP)
    page = watched.context.new_page()
    page.goto(f"{ORIGIN}/operations")
    listed = page.locator('main a[href^="/operations/"]').evaluate_all(
        "(links) => links.map((link) => link.getAttribute('href'))"
    )
    watched.context.close()
    operations = sorted(set(listed))
    assert "/operations/deploy" in operations, operations
    return (*SCREENS, *operations, page_served.approval(), f"/join/{HANDLE}/")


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


def test_a_first_passkey_is_made_by_its_link_then_signs_in_and_unlocks_with_user_verification(
    page_served: Served, chromium: Browser
) -> None:
    """The ceremonies through the browser's own WebAuthn: the link's fragment read and dropped from the address, the
    code compared, a prompt the authenticator refuses started again on the same link (L35e), the passkey made resident
    and verified, the session's cookie set as the hosting plan's 17.6 says;
    a sign-in by it, one refused by the browser where the authenticator cannot verify the user, the unlock, which asks
    it again, and an approval of phone1's delete, which posts its assertion to /call."""
    page_served.forwarding.address = PHONE2
    try:
        watched = _watched(chromium.new_context(viewport={"width": 360, "height": 800}, is_mobile=True, has_touch=True))
        context = watched.context
        page = context.new_page()
        devtools = context.new_cdp_session(page)
        devtools.send("WebAuthn.enable", {"enableUI": False})
        options = {"protocol": "ctap2", "transport": "internal", "hasResidentKey": True, "hasUserVerification": True}
        options |= {"isUserVerified": False, "automaticPresenceSimulation": True}
        authenticator = devtools.send("WebAuthn.addVirtualAuthenticator", {"options": options})["authenticatorId"]
        link = page_served.link("phone2", "nPHONE2")
        page.goto(str(link["link"]))
        page.locator("#compare").wait_for()
        assert page.url == f"{ORIGIN}/enrol" and page.locator("#code").text_content() == link["code"]
        page.locator("#same").click()
        expect(page.locator("#said")).to_have_text("The passkey was not made: NotAllowedError.")
        assert page.locator("#fresh").is_hidden() and page_served.rows("SELECT count(*) FROM passkeys") == [(0,)]
        devtools.send("WebAuthn.setUserVerified", {"authenticatorId": authenticator, "isUserVerified": True})
        page.locator("#again").click()
        page.locator("#compare").wait_for()
        assert page.locator("#over").is_hidden() and page.locator("#code").text_content() == link["code"]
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
                # The browser refuses, as the begin asks verification: had it asked less, the controller would.
                expect(page.locator("#said")).to_have_text("The passkey was not used: NotAllowedError.")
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
        page.goto(f"{ORIGIN}{page_served.approval()}")
        page.locator("#go").click()
        expect(page.locator("#done")).to_have_text(re.compile(r"^Approved: job [0-9a-f]{16} runs\.$"))
        assert watched.broken(page) == []
        context.close()
    finally:
        page_served.forwarding.address = PHONE
        page_served.keys.sealed = False


def test_every_form_the_browser_posts_by_itself_carries_its_origin_past_the_guard(
    page_served: Served, chromium: Browser
) -> None:
    """The delete's, a new VM's and /setup's forms, which no script sends, and the name's check a script posts 300 ms
    after typing, let finish before Create so that it never races the create: each post carries the page's Origin,
    which the referrer policy keeps (review 595 C1), so the guard's exact check passes it to its screen. Each Origin
    is read from the headers sent, as Playwright's headers lack the one Chromium's network stack adds to a fetch."""
    watched = _context(chromium, page_served, WIDTHS[0])
    page = watched.context.new_page()
    posts: list[Request] = []
    page.on("request", lambda request: posts.append(request) if request.method == "POST" else None)
    page.goto(f"{ORIGIN}/delete?names=alpha&host=pve")
    page.locator("#typed").fill("alpha")
    page.locator("#go").click()
    page.wait_for_url(re.compile(r"/approvals/[0-9a-zA-Z_-]+$"))
    expect(page.locator("h2").first).to_contain_text("alpha")
    expect(page.locator("#go")).to_have_text("Approve with passkey")
    page.goto(f"{ORIGIN}/new")
    with page.expect_response(f"{ORIGIN}/new/check") as checked:
        page.locator('#new input[name="name"]').fill("delta2")
    assert checked.value.status == 200, checked.value.status
    with page.expect_navigation() as went:
        page.locator("#create").click()
    created = went.value
    assert created is not None and created.status in (200, 400), created and created.status
    assert page.locator("#new, #log").count() == 1, page.content()[:300]
    page.goto(f"{ORIGIN}/setup")
    task = page.locator("details#claude")
    task.evaluate("(folded) => { folded.open = true; }")
    task.locator('input[value="each"]').check()
    with page.expect_navigation() as went:
        task.locator('button[type="submit"]').click()
    assert went.value is not None and went.value.status == 200 and page.url == f"{ORIGIN}/setup"
    assert page.locator('details#first_vm a[href="/new"]').count() == 1
    sent = [(request.url.removeprefix(ORIGIN), request.all_headers().get("origin")) for request in posts]
    natives = dict(each for each in sent if each[0] in ("/delete", "/new", "/setup"))
    assert natives == dict.fromkeys(("/delete", "/new", "/setup"), ORIGIN)
    assert {origin for _, origin in sent} == {ORIGIN}, sent
    assert watched.broken(page) == []
    watched.context.close()


def test_trusted_types_hold_every_sink_and_policy_and_the_worker_s_policy_takes_its_own_url_alone(
    page_served: Served, chromium: Browser
) -> None:
    """The policy's Trusted Types (review 595 M1): no policy of another name, the worker's made once, no default, no
    markup by a string, no worker by a string, and the worker's policy refusing any other script's URL."""
    watched = _context(chromium, page_served, WIDTHS[0])
    watched.context.add_init_script(POLICIES)
    page = watched.context.new_page()
    page.goto(f"{ORIGIN}/")
    expect(page.locator("main")).to_contain_text("alpha")
    tried = page.evaluate(REFUSALS)
    assert tried["said"] == dict.fromkeys(("another", "twice", "default", "html", "worker", "other"), "TypeError")
    assert tried["kept"] == ["page-worker"] and tried["worker"] == "/static/sw.js"
    watched.broken(page)
    watched.context.close()


def test_every_screen_at_a_phone_s_widths_keeps_the_phone_rules_and_every_answer_its_policy(
    page_served: Served, chromium: Browser, screens: tuple[str, ...]
) -> None:
    """The plan's 17.5 at 360, 384, 402 and 767 px on every screen, its folded sections open, and 17.6's headers on each
    document, with no console error and no violation of the policy: every rule broken is listed, by width and screen."""
    broken: list[str] = []
    for width in WIDTHS:
        watched = _context(chromium, page_served, width)
        page = watched.context.new_page()
        for path in screens:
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


def _declared(page_served: Served, job: str) -> None:
    stages = [{"key": "provision", "label": "Create and start"}]
    data = {"title": "Create delta", "stages": stages}
    page_served.said(job, {"kind": "run.declared", "machine": None, "text": "", "data": data}, *_reports(1, 5))


def _cut(watched: Watched, page: Page) -> list[str]:
    """What broke beyond the stream's own connection, which the browser says failed when it is cut."""
    return [said for said in watched.broken(page) if not said.startswith("Failed to load resource: net::ERR_")]


def test_a_run_s_stream_stalled_while_asleep_reopens_from_its_cursor_by_the_stale_rule_and_a_reload_draws_once(
    page_served: Served, chromium: Browser
) -> None:
    """The plan's 17.4 as X18 found it on the iPhone: a page frozen while its stream stays open but says nothing more
    and events go on reopens from its own cursor by the stale rule alone, its clock run past 35 s (no error to reopen
    it); a page loaded afresh while behind draws from the start; neither loses or doubles an event; the end closes
    it."""
    _declared(page_served, RUN_JOB)
    watched = _context(chromium, page_served, WIDTHS[0])
    page = watched.context.new_page()
    opened: list[str] = []
    page.on("request", lambda request: opened.append(request.url) if "/events?" in request.url else None)
    page.clock.install()
    page.goto(f"{ORIGIN}/runs/{RUN_JOB}")
    expect(page.locator("#log")).to_contain_text("line 5")
    devtools = watched.context.new_cdp_session(page)
    devtools.send("Page.setWebLifecycleState", {"state": "frozen"})
    page_served.hush()
    page_served.said(RUN_JOB, *_reports(6, 10))
    devtools.send("Page.setWebLifecycleState", {"state": "active"})
    page.clock.run_for(30_000)
    page.wait_for_timeout(500)
    assert opened == [f"{ORIGIN}/jobs/{RUN_JOB}/events?after=0"]
    assert _logged(page) == [f"line {at}" for at in range(1, 6)]
    page.clock.run_for(6_000)
    expect(page.locator("#log")).to_contain_text("line 10")
    # The cursor is the last event's number: the declaration and five lines.
    assert opened == [f"{ORIGIN}/jobs/{RUN_JOB}/events?after={at}" for at in (0, 6)]
    assert _logged(page) == [f"line {at}" for at in range(1, 11)] and _cut(watched, page) == []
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


def test_a_run_s_stream_cut_reopens_from_its_cursor_after_its_error_well_before_the_stale_rule(
    page_served: Served, chromium: Browser
) -> None:
    """A stream whose connection ends, as a phone off its tailnet for a moment: its error reopens it from its cursor
    within seconds, its clock run 4 s of the stale rule's 35, and no event is lost or doubled."""
    _declared(page_served, QUIET_JOB)
    watched = _context(chromium, page_served, WIDTHS[0])
    page = watched.context.new_page()
    page.clock.install()
    page.goto(f"{ORIGIN}/runs/{QUIET_JOB}")
    expect(page.locator("#log")).to_contain_text("line 5")
    # The worker installed first, so the cut ends the stream alone, never the worker's fetch of its own files.
    assert page.evaluate("navigator.serviceWorker.ready.then((ready) => ready.active !== null)")
    page_served.cut(False)
    page_served.said(QUIET_JOB, *_reports(6, 10))
    page.clock.run_for(4_000)
    expect(page.locator("#log")).to_contain_text("line 10")
    logged = _logged(page)
    assert logged == [f"line {at}" for at in range(1, 11)], logged
    assert _cut(watched, page) == []
    watched.context.close()


SHOWN = """(state) => {
  Object.defineProperty(document, "visibilityState", { value: state, configurable: true });
  document.dispatchEvent(new Event("visibilitychange"));
}"""


def _held(page_served: Served, job: str) -> bool:
    async def held() -> bool:
        return page_served.parts.page.streams.watched("phone1", job)

    return page_served.run(held())


def test_a_run_s_page_hidden_holds_no_stream_of_its_run_and_shown_again_reopens_it_from_its_cursor(
    page_served: Served, chromium: Browser
) -> None:
    """Card L42: a run's end is pushed where no page of its device's shows it, which the service knows by the stream a
    shown page holds: a page hidden closes its stream at once, and shown again reopens it from its cursor, no event
    lost or doubled."""
    _declared(page_served, HIDDEN_JOB)
    watched = _context(chromium, page_served, WIDTHS[0])
    page = watched.context.new_page()
    opened: list[str] = []
    page.on("request", lambda request: opened.append(request.url) if "/events?" in request.url else None)
    page.goto(f"{ORIGIN}/runs/{HIDDEN_JOB}")
    expect(page.locator("#log")).to_contain_text("line 5")
    assert _held(page_served, HIDDEN_JOB)
    page.evaluate(SHOWN, "hidden")
    for _ in range(100):
        if not _held(page_served, HIDDEN_JOB):
            break
        page.wait_for_timeout(50)
    assert not _held(page_served, HIDDEN_JOB)
    page_served.said(HIDDEN_JOB, *_reports(6, 10))
    page.evaluate(SHOWN, "visible")
    expect(page.locator("#log")).to_contain_text("line 10")
    assert opened == [f"{ORIGIN}/jobs/{HIDDEN_JOB}/events?after={at}" for at in (0, 6)]
    assert _logged(page) == [f"line {at}" for at in range(1, 11)] and _held(page_served, HIDDEN_JOB)
    assert _cut(watched, page) == []
    watched.context.close()


SUBSCRIBING = """
window.__aw_permission = "denied";
Notification.requestPermission = async () => window.__aw_permission;
window.pushManager = {
  subscribe: async (options) => {
    sessionStorage.setItem("aw-key", options.applicationServerKey);
    return { toJSON: () => (%s) };
  },
};
"""


def test_turning_notifications_on_asks_the_system_subscribes_by_the_controller_s_key_then_keeps_the_answer(
    page_served: Served, chromium: Browser
) -> None:
    """Card L42: the task's Turn on asks the system's permission in its tap; refused, it says so and keeps nothing;
    allowed, the page's push manager (WebKit's declarative one, X18) subscribes with the controller's public key, the
    subscription is kept for the device and the answer after it."""
    receiver = ec.generate_private_key(ec.SECP256R1())
    endpoint = "https://web.push.apple.com/QGuB9cVxH2N0iW5bqOq3"
    made = {"endpoint": endpoint, "keys": {"p256dh": push.public(receiver), "auth": push.b64u(bytes(range(16)))}}
    watched = _context(chromium, page_served, WIDTHS[0])
    watched.context.add_init_script(SUBSCRIBING % json.dumps(made))
    page = watched.context.new_page()
    page.goto(f"{ORIGIN}/setup")
    page.locator("details#notifications").evaluate("(folded) => { folded.open = true; }")
    turn_on = page.locator("#notifications button[type=submit]")
    turn_on.click()
    expect(page.locator("#push-said")).to_contain_text("not allowed")
    assert watched.broken(page) == []
    asked = "SELECT name FROM settings WHERE name = 'setup.notifications'"
    assert page_served.rows("SELECT * FROM push_subscriptions") == [] and page_served.rows(asked) == []
    page.evaluate("window.__aw_permission = 'granted'")
    with page.expect_navigation():
        turn_on.click()
    assert page.evaluate("sessionStorage.getItem('aw-key')") == page_served.parts.page.push_key
    kept = page_served.rows("SELECT devices.name, endpoint FROM push_subscriptions JOIN devices ON devices.id = device")
    assert kept == [("phone1", endpoint)] and page_served.rows(asked) == [("setup.notifications",)]
    assert watched.broken(page) == []
    watched.context.close()


def test_the_page_installs_and_its_worker_serves_the_offline_page_alone_never_a_fleet_document(
    page_served: Served, chromium: Browser
) -> None:
    """The plan's 17.5: a manifest Chromium reads with no error and finds installable, a worker for the whole page that
    keeps the offline page and the stylesheet alone, and, with the control VM out of reach, that page in place of every
    screen, a machine's too, until it is reached again, when its Try again reloads the screen asked for."""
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
    files = {name: (ceremony.STATIC / name).read_bytes() for name in ceremony.FILES}
    named = re.search(r'^const CACHE = "(page-shell-[0-9a-f]{16})";$', ceremony.worker(files).decode(), re.MULTILINE)
    assert named is not None and page.evaluate("caches.keys()") == [named.group(1)]
    styled = page.evaluate("getComputedStyle(document.body).backgroundColor")
    assert styled != "rgba(0, 0, 0, 0)"
    page_served.cut(True)
    try:
        for path in ("/", "/vm/pve/alpha"):
            page.goto(f"{ORIGIN}{path}")
            assert page.locator("h1").text_content() == "Cannot reach the control VM", path
            assert "alpha" not in str(page.locator("body").text_content())
            assert page.evaluate("getComputedStyle(document.body).backgroundColor") == styled
    finally:
        page_served.cut(False)
    page.get_by_role("link", name="Try again").click()
    expect(page.locator("h1")).to_have_text("alpha")
    assert page.url == f"{ORIGIN}/vm/pve/alpha"
    watched.context.close()


def test_a_one_time_link_s_page_registers_no_worker(page_served: Served, chromium: Browser) -> None:
    """A phone opening its link, no device yet: its page asks for no worker, so none is kept for the whole page."""
    page_served.forwarding.address = PHONE2
    try:
        watched = _watched(chromium.new_context(viewport={"width": 360, "height": 800}, is_mobile=True, has_touch=True))
        page = watched.context.new_page()
        before = len(page_served.forwarding.asked)
        page.goto(f"{ORIGIN}/join/{HANDLE}/")
        page.wait_for_load_state("networkidle")
        assert page.evaluate("navigator.serviceWorker.getRegistrations().then((each) => each.length)") == 0
        # The worker's script is fetched by the browser, never as one of the page's requests: Serve's stand-in sees it.
        asked = page_served.forwarding.asked[before:]
        assert f"/join/{HANDLE}/" in asked and [path for path in asked if path.endswith("/sw.js")] == []
        assert watched.broken(page) == []
        watched.context.close()
    finally:
        page_served.forwarding.address = PHONE


def test_axe_core_finds_nothing_on_any_screen_at_a_phone_s_width_and_the_desktop_s_in_light_and_dark(
    page_served: Served, chromium: Browser, screens: tuple[str, ...]
) -> None:
    """axe-core's WCAG 2.2 A and AA rules on every screen, its folded sections open; its one file injected in a context
    that bypasses the page's policy, which holds the page's own scripts alone."""
    source = AXE.read_text()
    tags = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22a", "wcag22aa"]
    found: list[str] = []
    for width in (WIDTHS[0], DESKTOP):
        for scheme in ("light", "dark"):
            watched = _context(chromium, page_served, width, scheme, bypass_csp=True)
            watched.context.add_init_script(source)
            page = watched.context.new_page()
            for path in screens:
                page.goto(f"{ORIGIN}{path}")
                page.evaluate("document.querySelectorAll('details').forEach((folded) => { folded.open = true; })")
                answer = page.evaluate("(tags) => axe.run(document, {runOnly: {type: 'tag', values: tags}})", tags)
                for violation in answer["violations"]:
                    targets = [str(node["target"]) for node in violation["nodes"]][:3]
                    found.append(f"{width} {scheme} {path}: {violation['id']} {targets}")
            watched.context.close()
    assert not found, "\n".join(found)
