"""The browser job: the controller's page in a real Chromium, driven by Playwright for Python through
tests/browser/served.py (docs/architecture/engine/11-control.md §16.11; the hosting plan's sections 17.5 and 17.7):
its passkey ceremonies and an approval with Chromium's virtual authenticator, which sets the user-verification flag
(X12); the policy headers, no violation of them and each refusal of Trusted Types; every form the browser posts by
itself past the guard; each phone rule at 360, 384, 402 and 767 px, by tests/browser/rules.js, and each shape's, the
tabs, the rail and the sidebar, at those and 768, 1023, 1024, 1280 and 1440 px, by tests/browser/shape.js; the footer
in each shape, More's sheet by the keyboard, Dark kept over a reload with and without a script, and its Sign out; an
approval's Refuse dialog by the keyboard; the palette by its keys, Enter and Escape; Show commands kept over a reload,
the last of two presses; a run's stream after a sleep, by each way it reopens, after a fresh load while behind (X18)
and while hidden; the Inbox's badge polled while shown, with no reload; notifications' Turn on (L42); the installed
page, its worker and its offline page, none under a one-time link; axe-core's checks at each shape's width in light
and dark; and, with --shots (conftest.py), every screen's full-page shots for people's eyes. axe-core's file is held
to its hash by tests/unit/test_control_phone.py.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from playwright.sync_api import Browser, BrowserContext, Locator, Page, Request, Route, expect, sync_playwright
from served import (
    FAILED_JOB,
    HANDLE,
    HIDDEN_JOB,
    MARKUP,
    NAME,
    ORIGIN,
    PHONE,
    PHONE2,
    QUIET_JOB,
    READY_JOB,
    REPOSITORIES,
    RUN_JOB,
    WAIT_JOB,
    Served,
    served,
)

from claude_vm.control import names
from claude_vm.control.service import jobs, push, signins
from claude_vm.control.service.api import Caller
from claude_vm.control.service.page import ceremony, guard, session
from claude_vm.control.service.page.screens import path as machine_path

AXE = Path(__file__).with_name("axe.min.js")
WIDTHS = (360, 384, 402, 767)
TABLET = (
    768,  # 767/768: the narrowest rail, where the tabs end
    1023,  # 1023/1024: the widest rail, before the sidebar
)
DESKTOPS = (
    1024,  # 1023/1024: the narrowest sidebar, after the rail
    1280,  # the first width the screen is held to 1200 px
    1440,  # 1280 against 1440: the 1200 px cap holds past its first width, the rest left empty
)
DESKTOP = DESKTOPS[1]
# The shots' sizes: a phone's, a tablet's held upright and two computers' windows.
SHOTS = ((390, 844), (820, 1180), (1280, 800), (1440, 900))
POLICY = {key.decode(): value.decode() for key, value in guard.POLICY}
SCREENS = (
    "/",
    "/inbox",
    "/vm/pve/alpha",
    "/vm/pve/beta",
    "/vm/nuc/web",
    "/new",
    "/runs",
    f"/runs/{RUN_JOB}",
    f"/runs/{WAIT_JOB}",
    f"/runs/{READY_JOB}",
    "/delete?names=alpha&host=pve",
    "/settings",
    "/hosts",
    "/credentials",
    "/operations",
    "/search",
    "/search?q=al",
    "/control",
    "/setup",
    "/signin",
    "/unlock",
    "/enrol",
    "/offline",
)
# Shot for people's eyes beside SCREENS, never walked by the rules: shapes SCREENS' runs already hold.
SHOT = (f"/runs/{FAILED_JOB}", "/runs?show=running", "/runs?show=failed", "/runs?show=mine")
# Whether a run's title and the line under it overlap: the title's box ends above the line's.
OVERLAP = """() => {
  const [title, sub] = [document.querySelector("#title"), document.querySelector("#started")];
  return title.getBoundingClientRect().bottom > sub.getBoundingClientRect().top + 0.5;
}"""
# A run's steps as drawn: each one's mark, its time's datetime and words where it has one, and a skip's words.
STEPS = """() => [...document.querySelectorAll("#steps > li")].map((step) => {
  const time = step.querySelector("time");
  const note = step.querySelector("small");
  const words = [time ? time.textContent : null, note ? note.textContent : null];
  return [step.className, time ? time.getAttribute("datetime") : null, ...words];
})"""
WATCHED = """
window.__aw_violations = [];
document.addEventListener("securitypolicyviolation", (event) => {
  window.__aw_violations.push(`${event.violatedDirective} ${event.blockedURI}`);
});
"""
RULES = (Path(__file__).parent / "rules.js").read_text()
SHAPE = (Path(__file__).parent / "shape.js").read_text()
DRAWN = "() => !document.querySelector('main .card') || document.querySelector('main .card:not([hidden])')"
FRAME = "() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))"
# A promise of the sheet's next toggle, kept on the window: once it settles and one task more has run, shell.js's
# handler of that toggle, and whatever it queued, are done.
TOGGLED = """(sheet) => {
  window.__aw_toggled = new Promise((done) => sheet.addEventListener("toggle", done, { once: true }));
}"""
SETTLED = "() => window.__aw_toggled.then(() => new Promise((done) => setTimeout(done, 0)))"
# The approval's names field and its hint, each listed where its foot lies under the phone's sticky bar.
UNDER_BAR = """() => {
  const top = document.querySelector(".approvebar").getBoundingClientRect().top;
  return ["#typed", "#differs"].filter((one) => document.querySelector(one).getBoundingClientRect().bottom > top);
}"""
SHEETS = "document.querySelectorAll('[popover]:not(:popover-open)').forEach((sheet) => sheet.showPopover())"
# Where each shape puts the footer, and the road a press of it takes.
FOOTERS = (
    (WIDTHS[0], True),  # the tabs' More, by the keyboard, the page's script posting
    (TABLET[0], False),  # the rail's More, with no script: its forms alone
    (DESKTOP, True),  # the sidebar's own footer, in no sheet
)
# Whether the toast's middle is the toast's own, nothing drawn over it.
ON_TOP = """() => {
  const toast = document.getElementById("toast");
  const box = toast.getBoundingClientRect();
  return toast.contains(document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2));
}"""
# A menu's last item shown, scrolled to inside the menu: whether it lies inside the window and its middle is its own,
# nothing drawn over it, and its box.
REACHED = """(menu) => {
  const last = [...menu.querySelectorAll(".item")].filter((item) => item.checkVisibility()).at(-1);
  last.scrollIntoView({ block: "nearest" });
  const box = last.getBoundingClientRect();
  const inside = box.top >= 0 && box.left >= 0 && box.bottom <= innerHeight && box.right <= innerWidth;
  const own = last.contains(document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2));
  return [inside && own, [box.top, box.bottom, innerHeight]];
}"""
# The contrast of the current nav item's running count with the item's own background, by WCAG's formula; None where
# no count is drawn.
COUNTED = """() => {
  const live = document.querySelector('nav[aria-label="Main"] [aria-current="page"] .live');
  if (!live || !live.offsetWidth) return null;
  const rgb = (text) => text.match(/[\\d.]+/g).slice(0, 3).map(Number);
  const lum = (text) => {
    const [r, g, b] = rgb(text).map((c) => (c /= 255) <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const [a, b] = [getComputedStyle(live).color, getComputedStyle(live.closest("a")).backgroundColor].map(lum);
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}"""
# A table of the page's own, one cell labelled and one not, put on the screen: how each cell is drawn.
TABLED = """() => {
  const table = document.createElement("table");
  table.className = "table";
  const row = table.createTBody().insertRow();
  row.insertCell().dataset.label = "Kind";
  row.insertCell().textContent = "Revoke";
  document.body.append(table);
  return [...row.cells].map((cell) => getComputedStyle(cell).display);
}"""
# A form.act with no method on /control, put in before the page's scripts run, posting sign-out as the browser does.
UNMETHODED = """document.addEventListener("readystatechange", () => {
  if (document.readyState !== "interactive" || location.pathname !== "/control") return;
  const form = document.createElement("form");
  form.method = "post";
  form.action = "/signout";
  form.className = "act";
  form.id = "plain";
  const go = document.createElement("button");
  go.type = "submit";
  go.textContent = "Sign out here";
  form.append(go);
  document.querySelector("main").append(form);
});"""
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


def _context(
    chromium: Browser, running: Served, width: int, scheme: str = "light", height: int = 800, **more: Any
) -> Watched:
    """A context at width, a phone's below 768 px, with a session of phone1's, watched."""
    phone = width < 768
    context = chromium.new_context(
        viewport={"width": width, "height": height},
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


def test_every_screen_is_shot_whole_at_a_phone_s_a_tablet_s_and_two_computers_sizes_in_light_and_dark(
    page_served: Served, chromium: Browser, shots: Path | None
) -> None:
    """With --shots, each screen of SCREENS shot whole at each of SHOTS, light and dark, into the folder it names as
    <width>x<height>-<scheme>-<screen>.png, each name its own: for people's eyes, never asserted. Each screen is loaded
    once a size, its card drawn (New VM's list of repositories too), then shot in each theme. First of the module's
    tests, so the shots show the stand-in's world before any test changes it."""
    if shots is None:
        pytest.skip("no --shots folder")
    named = {path: re.sub(r"[^0-9a-z]+", "-", path.lower()).strip("-") or "fleet" for path in (*SCREENS, *SHOT)}
    assert len(set(named.values())) == len(named), named
    for width, height in SHOTS:
        watched = _context(chromium, page_served, width, height=height)
        page = watched.context.new_page()
        for path, screen in named.items():
            if path.startswith("/runs/"):
                with page.expect_response(f"{ORIGIN}{path}/signins"):
                    page.goto(f"{ORIGIN}{path}")
            else:
                page.goto(f"{ORIGIN}{path}")
            # A ceremony's screen shows its card once its script has its answer; the run's stream never idles; a
            # run's sign-in card once its attempts are read, the frame after their answer.
            page.wait_for_function(DRAWN)
            if path == "/new":
                page.locator("#repolist input").first.wait_for(state="attached")
            page.evaluate(FRAME)
            for scheme in ("light", "dark"):
                page.emulate_media(color_scheme=scheme)
                shot = shots / f"{width}x{height}-{scheme}-{screen}.png"
                page.screenshot(path=shot, full_page=True, animations="disabled")
        watched.context.close()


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
    """The delete's, an approval's Refuse (card S7, through its dialog), a new VM's and /setup's forms, which no script
    sends, and the name's check a script posts 300 ms after typing, let finish before Create so that it never races
    the create: each post carries the page's Origin, which the referrer policy keeps (review 595 C1), so the guard's
    exact check passes it to its screen; last, a form.act on /control that names no method, which the page's script
    leaves to the browser. Each Origin is read from the headers sent, as Playwright's headers lack the one Chromium's
    network stack adds to a fetch. New VM's repositories (card S3) are the fresh list github.repos answers, each a
    checkbox in the phone's sheet, a name typed before the list came and not in it drawn as a ticked box of its own,
    marked typed; the ticked are the check's --repos, and none ticked sends none (a deploy with repositories waits for
    an approval where the fleet's GitHub App is on, as the browser job's is)."""
    watched = _context(chromium, page_served, WIDTHS[0])
    watched.context.add_init_script(UNMETHODED)
    page = watched.context.new_page()
    posts: list[Request] = []
    page.on("request", lambda request: posts.append(request) if request.method == "POST" else None)
    page.goto(f"{ORIGIN}/delete?names=alpha&host=pve")
    page.locator("#typed").fill("alpha")
    page.locator("#go").click()
    page.wait_for_url(re.compile(r"/approvals/[0-9a-zA-Z_-]+$"))
    expect(page.locator("h2").first).to_contain_text("alpha")
    expect(page.locator("#go")).to_have_text("Approve with passkey")
    refusing = f"{page.url.removeprefix(ORIGIN)}/refuse"
    page.get_by_role("button", name="Refuse", exact=True).click()
    with page.expect_navigation():
        page.get_by_role("button", name="Refuse this request", exact=True).click()
    expect(page.locator('[data-state="refused"]')).to_be_visible()
    held: list[Route] = []
    asked = f"{ORIGIN}/call/{names.LIST_GITHUB}"
    page.route(asked, lambda route: held.append(route))
    page.goto(f"{ORIGIN}/new")
    with page.expect_response(f"{ORIGIN}/new/check") as checked:
        page.locator('#new input[name="name"]').fill("delta2")
    assert checked.value.status == 200, checked.value.status
    page.get_by_role("button", name="Change").click()
    page.locator('#new input[name="repos"]').fill("zz-typo,my-app")
    for _ in range(100):
        if held:
            break
        page.wait_for_timeout(50)
    held[0].continue_()
    page.unroute(asked)
    group = page.get_by_role("group", name="Repositories")
    listed = group.get_by_role("checkbox")
    expect(listed).to_have_count(len(REPOSITORIES) + 1)
    drawn = listed.evaluate_all("(boxes) => boxes.map((box) => [box.value, box.checked])")
    assert drawn == [*([name, name == "my-app"] for name in REPOSITORIES), ["zz-typo", True]], drawn
    expect(group.locator(".typed")).to_have_text("zz-typo (typed, not in the list)")
    with page.expect_response(f"{ORIGIN}/new/check") as unticked:
        group.locator('input[value="zz-typo"]').uncheck()
    assert "--repos my-app " in unticked.value.json()["line"], unticked.value.json()
    with page.expect_response(f"{ORIGIN}/new/check") as unticked:
        group.get_by_role("checkbox", name="my-app", exact=True).uncheck()
    assert "--repos" not in unticked.value.json()["line"], unticked.value.json()
    expect(page.locator("#repos-default")).to_contain_text("None ticked")
    page.get_by_role("button", name="Done").click()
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
    page.goto(f"{ORIGIN}/control")
    with page.expect_navigation():
        page.locator("#plain button").click()
    assert page.url == f"{ORIGIN}/signin"
    sent = [(request.url.removeprefix(ORIGIN), request.all_headers().get("origin")) for request in posts]
    natives = dict(each for each in sent if each[0] in ("/delete", refusing, "/new", "/setup", "/signout"))
    assert natives == dict.fromkeys(("/delete", refusing, "/new", "/setup", "/signout"), ORIGIN)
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
    """The plan's 17.5 at 360, 384, 402 and 767 px on every screen, its folded sections and More's sheet open, the tabs'
    shape, and 17.6's headers on each document, with no console error and no violation of the policy: every rule broken
    is listed, by width and screen."""
    broken: list[str] = []
    for width in WIDTHS:
        watched = _context(chromium, page_served, width)
        page = watched.context.new_page()
        for path in screens:
            answer = page.goto(f"{ORIGIN}{path}")
            assert answer is not None and answer.status == 200, (path, answer and answer.status)
            headers = answer.headers
            unheld = {key: headers.get(key) for key, value in POLICY.items() if headers.get(key) != value}
            said = (*page.evaluate(RULES), *page.evaluate(SHAPE), *watched.broken(page))
            broken += [f"{width} {path}: {one}" for one in said]
            if path in (f"/runs/{RUN_JOB}", f"/runs/{READY_JOB}") and page.evaluate(OVERLAP):
                broken.append(f"{width} {path}: the run's title overlaps the line under it")
            broken += [f"{width} {path}: header {key} is {value}" for key, value in unheld.items()]
        watched.context.close()
    assert not broken, "\n".join(broken)


def test_every_screen_at_a_tablet_s_and_a_computer_s_widths_keeps_its_shape_and_breaks_no_policy(
    page_served: Served, chromium: Browser, screens: tuple[str, ...]
) -> None:
    """The shapes past a phone's, by shape.js, on every screen with its folded sections open: the rail at 768 and 1023
    px, the sidebar at 1024, 1280 and 1440, the screen held to 1200 px from 1280, nothing scrolling sideways and every
    control at least 24 px each way, with no console error and no violation of the policy, and a table of the page's
    drawn as a table, its cells side by side: every rule broken is listed, by width and screen. The narrowest rail is
    read in forced colours, where its current item, its label hidden, still draws apart from the others, and so is the
    sidebar on /runs, light and dark, where the current item's running count keeps 4.5:1 on the item's Highlight."""
    broken: list[str] = []
    fleet: dict[str, bytes] = {}
    for width in (*TABLET, *DESKTOPS):
        forced = "active" if width == TABLET[0] else "none"
        watched = _context(chromium, page_served, width, forced_colors=forced)
        page = watched.context.new_page()
        for path in screens:
            answer = page.goto(f"{ORIGIN}{path}")
            assert answer is not None and answer.status == 200, (path, answer and answer.status)
            broken += [f"{width} {path}: {said}" for said in (*page.evaluate(SHAPE), *watched.broken(page))]
            if path in (f"/runs/{RUN_JOB}", f"/runs/{READY_JOB}") and page.evaluate(OVERLAP):
                broken.append(f"{width} {path}: the run's title overlaps the line under it")
            if forced == "active" and path in ("/", "/runs"):
                fleet[path] = page.locator('nav[aria-label="Main"] a[href="/"]').screenshot(animations="disabled")
        drawn = page.evaluate(TABLED)
        broken += [] if drawn == ["table-cell"] * 2 else [f"{width}: a table's cells drawn {drawn}"]
        watched.context.close()
    assert not broken, "\n".join(broken)
    assert fleet["/"] != fleet["/runs"], "in forced colours the rail's current item draws as the others"
    for scheme in ("light", "dark"):
        watched = _context(chromium, page_served, DESKTOP, scheme, forced_colors="active")
        page = watched.context.new_page()
        page.goto(f"{ORIGIN}/runs")
        counted = page.evaluate(COUNTED)
        assert counted is not None and counted >= 4.5, f"{scheme}: the sidebar's running count at {counted}:1"
        watched.context.close()


def test_an_approval_s_refuse_opens_its_dialog_by_the_keyboard_and_its_names_field_stays_above_the_bar(
    page_served: Served, chromium: Browser
) -> None:
    """An approval's Refuse (card S7) opens its dialog by the keyboard in place of its post, the focus inside it, and
    Escape closes it with the focus back on Refuse and nothing refused; on a short phone the names field focused is
    above the sticky bar, its hint too, and Approve with passkey keeps one line's 44 px (review S7-1 finding 2)."""
    watched = _context(chromium, page_served, WIDTHS[0])
    page = watched.context.new_page()
    page.set_viewport_size({"width": 390, "height": 500})
    page.goto(f"{ORIGIN}{page_served.approval(typed=True)}")
    page.locator("#typed").focus()
    covered = page.evaluate(UNDER_BAR)
    assert covered == [], covered
    go = page.locator("#go").bounding_box()
    assert go is not None and go["height"] == 44, go
    page.set_viewport_size({"width": WIDTHS[0], "height": 800})
    refuse, dialog = page.get_by_role("button", name="Refuse", exact=True), page.locator("dialog#refuse")
    refuse.focus()
    page.keyboard.press("Enter")
    expect(dialog).to_be_visible()
    expect(dialog.get_by_role("button", name="Keep it")).to_be_focused()
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    expect(refuse).to_be_focused()
    expect(page.locator('[data-state="waiting"]')).to_be_visible()
    assert watched.broken(page) == []
    watched.context.close()


@pytest.mark.parametrize(("width", "scripted"), FOOTERS)
def test_the_footer_opens_by_its_shape_s_control_keeps_dark_over_a_reload_and_its_sign_out_ends_the_session(
    page_served: Served, chromium: Browser, width: int, scripted: bool
) -> None:
    """The footer where each shape puts it, reached by the control a person sees: below 1024 px More, the tabs' then
    the rail's, whose sheet takes the keyboard's focus and gives it back to its control on Escape; from 1024 px the
    sidebar's own; its every control 24 px each way or more (shape.js). Dark pressed on a light system draws the dark
    tokens at once, by the script or by its form's post, and again after a reload and on the bare pages (sign-in and
    an approval); a press the controller does not keep flips back and says so above any sheet. Its Sign out ends the
    session: the page goes to /signin, and the session's old cookie given back opens nothing."""
    watched = _context(chromium, page_served, width, java_script_enabled=scripted)
    page = watched.context.new_page()
    page.goto(f"{ORIGIN}/")
    body, sheet = page.locator("body"), page.locator("#more")

    def openers() -> list[Locator]:
        return [one for one in page.locator('[popovertarget="more"]').all() if one.is_visible()]

    def footer() -> Locator:
        if width >= 1024:
            return page.get_by_role("navigation", name="Main")
        if not sheet.is_visible():
            opener()[0].click()
        return sheet

    def opener() -> list[Locator]:
        shown = openers()
        assert len(shown) == 1, f"{width} px: {len(shown)} controls a person sees open More"
        return shown

    if width >= 1024:
        assert openers() == []
    elif scripted:
        (more,) = opener()
        more.focus()
        sheet.evaluate(TOGGLED)
        page.keyboard.press("Enter")
        page.evaluate(SETTLED)
        expect(sheet).to_be_visible()
        expect(sheet.get_by_role("link", name="Settings")).to_be_focused()
        sheet.evaluate(TOGGLED)
        page.keyboard.press("Escape")
        page.evaluate(SETTLED)
        expect(sheet).to_be_hidden()
        expect(more).to_be_focused()
    shown = footer()
    for role, name in (("switch", "Show commands"), ("button", "Light"), ("button", "Dark"), ("button", "Sign out")):
        expect(shown.get_by_role(role, name=name, exact=True)).to_be_visible()
    assert page.evaluate(SHAPE) == []
    themed = "() => getComputedStyle(document.body).backgroundColor"
    page.emulate_media(color_scheme="dark")
    dark = page.evaluate(themed)
    page.emulate_media(color_scheme="light")
    light = page.evaluate(themed)
    assert light != dark
    expect(body).to_have_css("background-color", light)
    if scripted:
        page.route(f"{ORIGIN}/view", lambda route: route.abort(), times=1)
        footer().get_by_role("button", name="Dark").click()
        expect(page.locator("#toast")).not_to_be_empty()
        assert page.evaluate(ON_TOP), "the toast is drawn under the sheet"
        expect(body).to_have_css("background-color", light)
    with page.expect_response(f"{ORIGIN}/view") if scripted else page.expect_navigation():
        footer().get_by_role("button", name="Dark").click()
    expect(body).to_have_css("background-color", dark)
    for path in ("/", "/signin", page_served.approval()):
        page.goto(f"{ORIGIN}{path}")
        expect(body).to_have_css("background-color", dark)
    page.goto(f"{ORIGIN}/")
    (kept,) = [one for one in watched.context.cookies() if one["name"] == session.COOKIE]
    footer().get_by_role("button", name="Sign out").click()
    page.wait_for_url(f"{ORIGIN}/signin")
    assert [one for one in watched.context.cookies() if one["name"] == session.COOKIE] == []
    watched.context.add_cookies([{key: value for key, value in kept.items() if key != "partitionKey"}])
    page.goto(f"{ORIGIN}/")
    assert page.url == f"{ORIGIN}/signin"
    # With no script the page's watch of its own errors never ran, but the browser's console still says what it refused.
    assert _cut(watched, page) == [] if scripted else watched.errors == []
    watched.context.close()


def test_a_machine_s_menu_is_a_sheet_on_a_phone_and_beside_its_button_on_a_computer_and_escape_gives_focus_back(
    page_served: Served, chromium: Browser, shots: Path | None
) -> None:
    """S1's menu of a VM, opened by its button from the keyboard with the focus on its first item: at a phone's width
    a sheet along the viewport's foot; at a computer's a popover under or over its button, on the side with more room,
    across its column, where the browser anchors one. Escape closes it with the focus back on the button.
    No console error and no policy violation. Its last item, scrolled to inside the menu, lies inside the window with
    nothing drawn over it. With --shots, each open on the fleet."""
    broken: list[str] = []
    for width, height in (
        SHOTS[0],
        SHOTS[2],
        # A short computer window, the button scrolled to its middle: the room above and below it each less than the
        # menu, which fits whole on neither side, so only a height held to the side with more room keeps its last item
        # inside the window (live check F2).
        (DESKTOP, 500),
    ):
        watched = _context(chromium, page_served, width, height=height)
        page = watched.context.new_page()
        page.goto(f"{ORIGIN}/")
        button = page.get_by_role("button", name="Actions for alpha")
        menu = page.locator(f"[id='{button.get_attribute('popovertarget')}']")
        button.evaluate("(button) => button.scrollIntoView({ block: 'center' })")
        button.focus()
        menu.evaluate(TOGGLED)
        page.keyboard.press("Enter")
        page.evaluate(SETTLED)
        expect(menu).to_be_visible()
        expect(menu.get_by_role("button", name="Sign in to Claude")).to_be_focused()
        box, at = menu.bounding_box(), button.bounding_box()
        assert box is not None and at is not None
        if width < TABLET[0]:
            assert abs(box["y"] + box["height"] - height) <= 1 and abs(box["width"] - width) <= 1, (width, box)
        else:
            under = at["y"] + at["height"] - 1 <= box["y"] <= at["y"] + at["height"] + 16
            over = at["y"] - 16 <= box["y"] + box["height"] <= at["y"] + 1
            assert under or over, (width, box, at)
            assert box["x"] <= at["x"] + at["width"] and box["x"] + box["width"] >= at["x"], (width, box, at)
        reached, where = menu.evaluate(REACHED)
        assert reached, (width, height, where)
        for scheme in ("light", "dark") if shots is not None else ():
            page.emulate_media(color_scheme=scheme)
            page.screenshot(path=shots / f"{width}x{height}-{scheme}-fleet-menu.png", animations="disabled")
        menu.evaluate(TOGGLED)
        page.keyboard.press("Escape")
        page.evaluate(SETTLED)
        expect(menu).to_be_hidden()
        expect(button).to_be_focused()
        broken += [f"{width}: {said}" for said in watched.broken(page)]
        watched.context.close()
    assert not broken, "\n".join(broken)


@pytest.mark.parametrize("scripted", [True, False], ids=["script", "no-script"])
def test_a_vm_s_delete_opens_its_dialog_with_a_script_and_goes_to_the_delete_screen_without_one(
    page_served: Served, chromium: Browser, shots: Path | None, scripted: bool
) -> None:
    """S8 on a phone: with a script, a VM's Delete opens the delete's dialog in place of going, the screen's height,
    the names field focused; the names typed let Continue go, and Escape closes it with the focus back on Delete; its
    menu's Delete… opens the same dialog, and Escape gives the focus to the bar's button that opened the menu. With no
    script, Delete goes to /delete, its screen. With --shots, the dialog open at a phone's, a tablet's and a computer's
    sizes, light and dark."""
    watched = _context(chromium, page_served, SHOTS[0][0], height=SHOTS[0][1], java_script_enabled=scripted)
    page = watched.context.new_page()
    page.goto(f"{ORIGIN}/vm/pve/alpha")
    delete = page.get_by_role("link", name="Delete alpha…")
    if not scripted:
        delete.click()
        page.wait_for_url(f"{ORIGIN}/delete?names=alpha&host=pve")
        expect(page.locator("#typed")).to_be_visible()
        watched.context.close()
        return
    dialog, go = page.locator("dialog#delete"), page.locator("dialog#delete #go")
    delete.focus()
    page.keyboard.press("Enter")
    expect(dialog).to_be_visible()
    expect(dialog.locator("#typed")).to_be_focused()
    box = dialog.bounding_box()
    assert box is not None and abs(box["height"] - SHOTS[0][1]) <= 1 and abs(box["width"] - SHOTS[0][0]) <= 1, box
    expect(go).to_be_disabled()
    dialog.locator("#typed").fill("alpha")
    expect(go).to_be_enabled()
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    expect(delete).to_be_focused()
    assert page.url == f"{ORIGIN}/vm/pve/alpha"
    more = page.locator(".vmbar").get_by_role("button", name="Actions for alpha")
    more.click()
    page.locator("#vm-1").get_by_role("link", name="Delete…").click()
    expect(dialog).to_be_visible()
    dialog.get_by_role("button", name="Cancel").click()
    expect(dialog).to_be_hidden()
    expect(more).to_be_focused()
    for width, height in SHOTS[:3] if shots is not None else ():
        page.set_viewport_size({"width": width, "height": height})
        delete.click()
        expect(dialog).to_be_visible()
        for scheme in ("light", "dark"):
            page.emulate_media(color_scheme=scheme)
            page.screenshot(path=shots / f"{width}x{height}-{scheme}-vm-delete.png", animations="disabled")
        page.keyboard.press("Escape")
        expect(dialog).to_be_hidden()
    assert watched.broken(page) == []
    watched.context.close()


def test_the_palette_opens_by_its_keys_goes_to_the_row_chosen_on_enter_and_gives_the_focus_back_on_escape(
    page_served: Served, chromium: Browser, shots: Path | None
) -> None:
    """S13's palette on a computer: ControlOrMeta+K opens it with the focus in its field, alpha typed draws its row
    chosen, shape.js holds it open, Enter goes to that machine's page, or to /search while a newer ask is pending; /
    outside a field opens it, and Escape closes it with the focus back where it was. Open at a phone's width, rules.js
    holds it. No console error and no policy violation. With --shots, the palette open on the fleet at 1280 px."""
    watched = _context(chromium, page_served, DESKTOP)
    page = watched.context.new_page()
    page.goto(f"{ORIGIN}/")
    palette, field = page.locator("#palette"), page.locator("#palette-q")
    page.keyboard.press("ControlOrMeta+K")
    expect(palette).to_be_visible()
    expect(field).to_be_focused()
    page.keyboard.type("alpha")
    expect(palette.get_by_role("option", name=re.compile(r"^alpha "))).to_have_attribute("aria-selected", "true")
    broken = [f"{DESKTOP}: {said}" for said in page.evaluate(SHAPE)]
    for scheme in ("light", "dark") if shots is not None else ():
        page.emulate_media(color_scheme=scheme)
        page.screenshot(path=shots / f"{SHOTS[2][0]}x{SHOTS[2][1]}-{scheme}-palette.png", animations="disabled")
    page.keyboard.press("Enter")
    page.wait_for_url(f"{ORIGIN}{machine_path('pve', 'alpha')}")
    page.keyboard.press("ControlOrMeta+K")
    page.keyboard.type("a")
    expect(palette.get_by_role("option", name=re.compile(r"^alpha "))).to_have_attribute("aria-selected", "true")
    page.keyboard.type("pp")
    page.keyboard.press("Enter")
    page.wait_for_url(f"{ORIGIN}/search?q=app")
    page.goto(f"{ORIGIN}/")
    fleet = page.get_by_role("navigation", name="Main").get_by_role("link", name="Fleet")
    fleet.focus()
    page.keyboard.press("/")
    expect(field).to_be_focused()
    page.keyboard.press("Escape")
    expect(palette).to_be_hidden()
    expect(fleet).to_be_focused()
    broken += watched.broken(page)
    watched.context.close()
    phone = _context(chromium, page_served, WIDTHS[0])
    page = phone.context.new_page()
    page.goto(f"{ORIGIN}/")
    page.keyboard.press("/")
    page.keyboard.type("a")
    expect(page.locator("#palette-list [role=option]").first).to_be_visible()
    broken += [f"{WIDTHS[0]}: {said}" for said in (*page.evaluate(RULES), *phone.broken(page))]
    phone.context.close()
    assert not broken, "\n".join(broken)


def test_show_commands_switched_on_in_the_sidebar_shows_the_command_lines_and_stays_on_after_a_reload(
    page_served: Served, chromium: Browser, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The footer's Show commands, F3's view cookie: switched on, the screen's command lines show at once, and the
    controller keeps the choice for the device, so a reload draws it on again; pressed twice before the controller
    answers the first, it keeps the last, so a reload draws what the page showed. New VM's own aw deploy line (card
    S3) shows from 768 px whatever the switch says, and on a phone only with it."""
    for width, shown in ((WIDTHS[2], False), (820, True)):
        other = _context(chromium, page_served, width)
        new = other.context.new_page()
        new.goto(f"{ORIGIN}/new")
        assert new.locator("#line").is_visible() is shown, width
        other.context.close()
    watched = _context(chromium, page_served, DESKTOP)
    page = watched.context.new_page()
    page.goto(f"{ORIGIN}/new")
    expect(page.locator("#line")).to_be_visible()
    page.goto(f"{ORIGIN}/operations")
    switch = page.get_by_role("navigation", name="Main").get_by_role("switch", name="Show commands")
    lines = page.locator("main .ifcmd").first
    expect(switch).to_have_attribute("aria-checked", "false")
    expect(lines).to_be_hidden()
    with page.expect_response(f"{ORIGIN}/view"):
        switch.click()
    expect(switch).to_have_attribute("aria-checked", "true")
    expect(lines).to_be_visible()
    page.reload()
    expect(switch).to_have_attribute("aria-checked", "true")
    expect(lines).to_be_visible()
    admitted = page_served.parts.admission.page
    slow: list[asyncio.Event] = []

    async def slow_once(held: bytes, node: str) -> Caller | None:
        if not slow:
            slow.append(asyncio.Event())
            await slow[0].wait()
        return await admitted(held, node)

    def posted(value: str) -> Any:
        return page.expect_response(lambda answer: f"cmd={value}" in str(answer.request.post_data))

    monkeypatch.setattr(page_served.parts.admission, "page", slow_once)
    with posted("on"), posted("off"):
        switch.click()
        switch.click()
        expect(switch).to_have_attribute("aria-checked", "true")
        while not slow:
            page.wait_for_timeout(50)
        page_served.loop.call_soon_threadsafe(slow[0].set)
    page.reload()
    expect(switch).to_have_attribute("aria-checked", "true")
    assert watched.broken(page) == []
    watched.context.close()


def test_the_screens_scripts_copy_open_fold_compare_and_draw_markup_as_text(
    page_served: Served, chromium: Browser
) -> None:
    """What the in-process tests could only read (L36, L38): Copy puts the exact command on the clipboard, a card opens
    its page, markup shows as text, the delete's Continue waits for the names; Find a setting hides the
    rows it does not name and opens its group, one editor open at a time (S9); a run's steps the script draws are the
    server's, a sign-in whose job closed says so in its own words (S4); a run chosen on a computer's Runs opens beside
    the list (S5)."""
    watched = _context(chromium, page_served, WIDTHS[0])
    watched.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=ORIGIN)
    page = watched.context.new_page()
    page.goto(f"{ORIGIN}/")
    assert page.locator('img[src="/x"]').count() == 0
    page.locator('a.mname[href="/vm/pve/alpha"]').click()
    page.wait_for_url(f"{ORIGIN}/vm/pve/alpha")
    # S1: a step with no command is the VM's page's alone, as the fleet lists warnings and steps with a command.
    assert MARKUP in str(page.locator("main").text_content()) and page.locator('img[src="/x"]').count() == 0
    copy = page.locator("button[data-copy]").first
    copy.click()
    assert page.evaluate("navigator.clipboard.readText()") == copy.get_attribute("data-copy")
    # A VM's page folds nothing since card S2, its sections cards: the settings' groups below still fold.
    page.goto(f"{ORIGIN}/delete?names=alpha&host=pve")
    go = page.locator("#go")
    assert go.is_disabled()
    page.locator("#typed").fill("alpha")
    expect(go).to_be_enabled()
    page.goto(f"{ORIGIN}/settings")
    find = page.get_by_role("searchbox", name="Find a setting")
    group = page.locator("#group-proxmox-vm")
    find.fill("vm_cores")
    expect(page.locator("#vm_user")).to_have_attribute("hidden", "")
    expect(page.locator("#vm_cores")).to_be_visible()
    expect(group.locator("[data-count]")).to_be_hidden()
    assert page.url == f"{ORIGIN}/settings"
    find.fill("")
    expect(page.locator("#vm_user")).not_to_have_attribute("hidden", "")
    expect(group.locator("[data-count]")).to_be_visible()
    expect(page.locator("#vm_cores")).to_be_hidden()
    group.locator("> summary").click()
    first, second = page.locator("#vm_user details.edit"), page.locator("#vm_cores details.edit")
    first.locator("summary").click()
    expect(first.get_by_role("textbox", name="New value")).to_be_visible()
    second.locator("summary").click()
    expect(second.get_by_role("textbox", name="New value")).to_be_visible()
    assert [first.evaluate("element => element.open"), second.evaluate("element => element.open")] == [False, True]
    assert watched.broken(page) == []
    watched.context.close()
    watched = _context(chromium, page_served, DESKTOP, ignore_https_errors=True)
    page = watched.context.new_page()
    page.route(f"{ORIGIN}/static/runs.js", lambda route: route.abort())
    page.goto(f"{ORIGIN}/runs/{READY_JOB}")
    drawn = page.evaluate(STEPS)
    timed = [["done", "PT39S", "39 s", None], ["done", "PT104S", "1 min 44 s", None]]
    assert drawn == [*timed, ["skip", None, None, "skipped"], ["skip", None, None, "not run"]], drawn
    expect(page.locator("[data-ready=beta]")).to_be_visible()
    boxes = [one.bounding_box() or {} for one in page.locator("#steps > li").all()]
    assert boxes[1].get("y", 0) < boxes[2].get("y", 0), boxes
    page.close()
    watched.errors.clear()
    page = watched.context.new_page()
    page.route(f"{ORIGIN}/runs/{READY_JOB}", _unstepped)
    page.goto(f"{ORIGIN}/runs/{READY_JOB}")
    page.wait_for_function(SKIPPED)
    assert page.evaluate(STEPS) == drawn
    job, attempt = "c2d3e4f506172839", "6b" * 16
    page_served.write(
        "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at, ended_at, device)"
        " VALUES (?, 'signin.start', 'cancelled', ?, ?, 0, 1, 1)",
        job,
        f"r-{job}",
        json.dumps({"attempt": attempt, "machine": "alpha"}),
    )
    page_served.write(
        "INSERT INTO signins (id, machine, identity, state, job, held, said, created_at, ended_at)"
        " VALUES (?, 'alpha', ?, 'failed', ?, '{}', ?, 0, 1)",
        attempt,
        "agent-warehouse-" + "6b" * 16,
        job,
        signins.GONE.format(state=jobs.CANCELLED),
    )
    page.goto(f"{ORIGIN}/runs/{job}")
    card = page.locator("#signin")
    expect(card).to_contain_text("its job ended cancelled before Claude answered")
    expect(card).not_to_contain_text("Claude said")
    expect(card.get_by_role("button", name="Start a new sign-in")).to_be_visible()
    page.goto(f"{ORIGIN}/runs")
    page.locator(f'a[data-job="{WAIT_JOB}"]').click()
    pane = page.locator("#pane")
    expect(pane.locator("#title")).to_have_text("Create or configure app")
    expect(pane.get_by_role("link", name="Open claude.ai sign-in")).to_be_visible()
    assert page.url == f"{ORIGIN}/runs" and _held(page_served, WAIT_JOB)
    page.locator(f'a[data-job="{READY_JOB}"]').click()
    expect(pane.locator("#live")).to_have_text("Done")
    page.wait_for_function(SKIPPED)
    for _ in range(100):
        if not _held(page_served, WAIT_JOB):
            break
        page.wait_for_timeout(50)
    assert pane.locator("#run").get_attribute("data-job") == READY_JOB and not _held(page_served, WAIT_JOB)
    expect(page.locator(f'a[data-job="{READY_JOB}"]')).to_have_attribute("aria-current", "true")
    assert page.evaluate(STEPS) == drawn and watched.broken(page) == []
    watched.context.close()


def test_a_github_sign_in_s_run_shows_its_code_and_github_s_page_then_how_it_ended(
    page_served: Served, chromium: Browser
) -> None:
    """Card L8: the controller's own sign-in to GitHub has no attempt the service keeps, so its run draws its card from
    its events alone: the code with its Copy and GitHub's page in a new tab while it waits, kept past the read of the
    run's sign-ins, then that it is signed in; a page that is not GitHub's is no link, and a login GitHub refuses leads
    to Credentials' Sign in. A run cancelled while it waited leaves no code on the page."""
    watched = _context(chromium, page_served, WIDTHS[0])
    page = watched.context.new_page()
    jobs_of = {"waits": "d3e4f50617283940", "strays": "e4f5061728394051", "refused": "f506172839405162"}
    for job in jobs_of.values():
        page_served.write(
            "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at, device)"
            " VALUES (?, 'credentials.renew', 'running', ?, '{\"signin\": true}', 0, 1)",
            job,
            f"r-{job}",
        )

    def said(job: str, state: str, text: str, **data: object) -> None:
        given = {"provider": "github", "state": state, **data}
        page_served.said(job, {"kind": "signin", "machine": "controller", "text": text, "data": given})

    device = "https://github.com/login/device"
    card = page.locator("section.signcard", has_text="The controller's GitHub sign-in")
    link = card.get_by_role("link", name="Open GitHub's page")
    page.goto(f"{ORIGIN}/runs/{jobs_of['waits']}")
    with page.expect_response(re.compile(r"/signins$")):
        page.reload()
    said(jobs_of["waits"], "waiting", f"enter ABCD-1234 at {device}", code="ABCD-1234", page=device)
    expect(card.locator("code")).to_have_text("ABCD-1234")
    opens = [link.get_attribute(name) for name in ("href", "target", "rel")]
    assert opens == [device, "_blank", "noopener noreferrer"]
    expect(page.locator("#pill")).to_have_text("Waiting for you")
    said(jobs_of["waits"], "signed_in", "signed in to GitHub, and the controller keeps the login")
    expect(card.locator(".okline")).to_have_text("Signed in to GitHub, and the controller keeps the login.")
    assert card.locator("code").count() == 0 and link.count() == 0
    expect(page.locator("#pill")).to_have_text("Running")
    page.goto(f"{ORIGIN}/runs/{jobs_of['strays']}")
    said(jobs_of["strays"], "waiting", "enter ABCD-1234 there", code="ABCD-1234", page="https://x.example/device")
    expect(card).to_contain_text("not GitHub's own")
    assert link.count() == 0
    page_served.write("UPDATE jobs SET state = 'cancelled', ended_at = 1 WHERE id = ?", jobs_of["strays"])
    expect(page.locator("#pill")).to_have_text("Cancelled")
    expect(card).to_be_hidden()
    page.goto(f"{ORIGIN}/runs/{jobs_of['refused']}")
    said(jobs_of["refused"], "wanted", "GitHub no longer takes the login", refused=True)
    expect(card.get_by_role("link", name="Sign in at Credentials")).to_have_attribute(
        "href", "/credentials#github_login"
    )
    assert watched.broken(page) == []
    for job in jobs_of.values():
        page_served.write("UPDATE jobs SET state = 'cancelled', ended_at = 1 WHERE id = ?", job)
    watched.context.close()


# The good run's steps all drawn by the script: its third skipped, its last never begun, which its end settles.
SKIPPED = "() => document.querySelectorAll('#steps > li.skip').length === 2"


def _unstepped(route: Route) -> None:
    """The run's screen with the steps the server drew taken out, so that the script's alone are seen: fetched again
    where its connection was reset on the way through the stand-ins (ECONNRESET), each try on a tunnel of its own."""
    answer = route.fetch(max_retries=2)
    body = re.sub(r'(<ol class="steps" id="steps">).*?(</ol>)', r"\1\2", answer.text(), flags=re.DOTALL)
    route.fulfill(response=answer, body=body)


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
    it, the jobs running are counted again with no reload, and the age of its start goes on."""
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
    page_served.said(RUN_JOB, {"kind": "stage", "machine": None, "text": "provision", "data": {"outcome": "skipped"}})
    skipped = page.locator("#steps > li.skip")
    expect(skipped).to_have_count(1)
    assert skipped.evaluate("(step) => { step.scrollIntoView(); return step.getBoundingClientRect().top >= 0; }")
    running = page.locator('nav[aria-label="Tabs"] [data-running] [data-n]').first
    before = int(running.text_content() or "0")
    minutes = (int(page.locator("#started").get_attribute("data-age") or "0") + 120) // 60
    page_served.write("UPDATE jobs SET state = 'succeeded', ended_at = 1 WHERE id = ?", RUN_JOB)
    page_served.said(RUN_JOB, {"kind": "end", "machine": None, "text": "", "data": {"outcome": "succeeded"}})
    page.locator("#cancel").wait_for(state="hidden")
    expect(running).to_have_text(str(before - 1))
    page.clock.run_for(120_000)
    expect(page.locator("#started")).to_have_text(re.compile(rf"^Started ({minutes}|{minutes + 1}) m ago$"))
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


READING = "5e6f708192a3b4c5"


@pytest.fixture
def scheduled(page_served: Served) -> Iterator[None]:
    """The schedule's row of the status read, as Refresh makes it due, and no read of it left behind."""
    page_served.write("INSERT INTO schedules (name, operation, arguments) VALUES (?1, ?1, '{}')", names.READ_STATUS)
    yield
    page_served.write("DELETE FROM schedules")
    page_served.write("DELETE FROM jobs WHERE id = ?", READING)


def _until(page: Page, seconds: int, held: Callable[[], bool]) -> None:
    """The page's clock run seconds at a time until held, the service answering between."""
    for _ in range(200):
        if held():
            return
        page.clock.run_for(seconds * 1000)
        page.wait_for_timeout(20)
    raise AssertionError("not held by the page's clock")


def test_the_fleet_s_refresh_waits_for_its_read_follows_it_past_a_silent_and_a_cut_stream_and_draws_what_it_read(
    page_served: Served, chromium: Browser, scheduled: None
) -> None:
    """Live check's F7: Refresh asked while the read is only due goes on asking until the read runs, with no second
    press, said in the header and over no button; the read counts as running. A stream that says nothing, as a phone
    that changed network holds it, and one cut before the read's end draw nothing again: what runs is followed anew.
    Its end draws the fleet, its ages the new read's."""
    watched = _context(chromium, page_served, DESKTOP)
    page = watched.context.new_page()
    streams: list[str] = []
    page.on("request", lambda request: streams.append(request.url) if f"/{READING}/events" in request.url else None)
    page.clock.install()
    page.goto(f"{ORIGIN}/")
    ages, running = page.locator("section.group .age"), page.locator('nav[aria-label="Main"] [data-n]').first
    expect(ages.first).to_have_text(re.compile(r"[2-9] m ago"))
    before = int(running.text_content() or "0")
    page.evaluate("document.body.dataset.before = 'the press'")
    undrawn = page.locator("body[data-before]")
    page.get_by_role("button", name="Refresh").first.click()
    said = page.locator("header.ph [role=status]")
    expect(said).to_have_text("The read is asked for: waiting for it to start.")
    for _ in range(2):  # the second ask, past which a press was once given up on, and the third
        with page.expect_response("**/call/status.refresh"):
            page.clock.run_for(2_000)
    expect(said).to_have_text("The read is asked for: waiting for it to start.")
    page_served.reading(READING)
    _until(page, 2, lambda: len(streams) == 1)
    expect(said).to_have_text("Reading every host: this page is drawn again when the read ends.")
    expect(running).to_have_text(str(before + 1))
    expect(page.locator("#toast")).to_be_empty()
    page_served.hush()
    _until(page, 2, lambda: len(streams) == 2)
    page_served.cut(False)
    _until(page, 2, lambda: len(streams) == 3)
    expect(undrawn).to_have_count(1)
    page_served.reading(READING, ended=True)
    expect(undrawn).to_have_count(0)
    expect(ages).to_have_text([re.compile("just now")] * ages.count())
    assert _cut(watched, page) == []
    watched.context.close()


def test_a_refresh_whose_read_s_streams_are_all_refused_ends_saying_the_read_still_runs(
    page_served: Served, chromium: Browser, scheduled: None
) -> None:
    page_served.reading(READING)
    watched = _context(chromium, page_served, DESKTOP)
    page = watched.context.new_page()
    page.clock.install()
    page.route("**/events?*", lambda route: route.fulfill(status=429))
    page.goto(f"{ORIGIN}/")
    button, said = page.get_by_role("button", name="Refresh").first, page.locator("header.ph [role=status]")
    button.click()
    expect(button).to_be_disabled()
    _until(page, 2, button.is_enabled)
    expect(said).to_have_text("The read is still running: Runs shows it.")
    watched.context.close()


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


def test_the_inbox_s_badge_is_read_again_while_shown_never_zeroed_by_a_refusal_and_not_read_while_hidden(
    page_served: Served, chromium: Browser
) -> None:
    """S6: a shown page asks inbox.read each poll, its clock run the page's interval, and a sign-in that came to
    wait raises the badge with no reload, as a job a device asked for raises Runs' count and the schedule's own do
    not; a read refused leaves the badge as it was; one capped says "N+" and one past 99 "99+", the setup tasks never
    counted; the fleet's heading and the Inbox's own line say the same number each time; hidden, nothing is asked, and
    shown again it is asked at once."""
    poll = int(page_served.parts.page.poll * 1000)
    watched = _context(chromium, page_served, DESKTOP)
    page = watched.context.new_page()
    asked: list[str] = []
    page.on("request", lambda request: asked.append(request.url) if request.url.endswith("/inbox.read") else None)
    page.clock.install()
    page.goto(f"{ORIGIN}/")
    badge, heading = page.locator('nav[aria-label="Main"] [data-inbox]'), page.locator("#needs h2")
    before = int(badge.text_content() or "0")
    expect(heading).to_have_text(f"{before} {'thing needs' if before == 1 else 'things need'} you")
    inbox = watched.context.new_page()
    inbox.clock.install()
    inbox.goto(f"{ORIGIN}/inbox")
    running = page.locator('nav[aria-label="Main"] [data-running] [data-n]').first
    open_before = int(running.text_content() or "0")
    held = json.dumps({"id": "6c" * 16, "machine": "beta", "state": "waiting"})
    page_served.write(
        "INSERT INTO signins (id, machine, identity, state, job, held, said, created_at, expires_at)"
        " VALUES (?, 'beta', ?, 'waiting', ?, ?, 'claude waits for its code', ?, ?)",
        "6c" * 16,
        "agent-warehouse-" + "b2" * 16,
        READY_JOB,
        held,
        int(time.time()),
        int(time.time()) + 3600,
    )
    # A renewal and an export the schedule started, and a status read phone1 asked for.
    begun = (("5c" * 8, names.RENEW_GITHUB, None), ("5d" * 8, names.EXPORT_BACKUP, None))
    begun += (("6c" * 8, names.READ_STATUS, 1),)
    for job, kind, device in begun:
        page_served.write(
            "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at, device)"
            " VALUES (?1, ?, 'running', ?1, '{}', 0, ?)",
            *(job, kind, device),
        )
    try:
        with page.expect_response(f"{ORIGIN}/call/inbox.read"):
            page.clock.run_for(poll)
        expect(badge).to_have_text(str(before + 1))
        expect(heading).to_have_text(f"{before + 1} things need you")
        with inbox.expect_response(f"{ORIGIN}/call/inbox.read"):
            inbox.clock.run_for(poll)
        expect(inbox.locator("header.ph + p")).to_contain_text(f"{before + 1} things need you")
        inbox.close()
        expect(running).to_have_text(str(open_before + 1))
        refused = {"code": -32001, "message": "Not admitted.", "data": {"code": "devices.review"}}
        answers = [
            {"error": refused},
            {"result": {"counts": {"total": 53, "setup": 3}, "capped": True}},
            {"result": {"counts": {"total": 1203, "setup": 3}, "capped": False}},
        ]
        page.route(
            f"{ORIGIN}/call/inbox.read",
            lambda route: route.fulfill(content_type="application/json", body=json.dumps(answers.pop(0))),
        )
        with page.expect_response(f"{ORIGIN}/call/inbox.read"):
            page.clock.run_for(poll)
        page.evaluate(FRAME)
        expect(badge).to_have_text(str(before + 1))
        for said, count in (("50+", "50+"), ("99+", "1200")):
            with page.expect_response(f"{ORIGIN}/call/inbox.read"):
                page.clock.run_for(poll)
            expect(badge).to_have_text(said)
            expect(heading).to_have_text(f"{count} things need you")
        page.unroute(f"{ORIGIN}/call/inbox.read")
        page.evaluate(SHOWN, "hidden")
        hidden = len(asked)
        page.clock.run_for(3 * poll)
        assert len(asked) == hidden
        with page.expect_response(f"{ORIGIN}/call/inbox.read"):
            page.evaluate(SHOWN, "visible")
    finally:
        page_served.write("DELETE FROM signins WHERE id = ?", "6c" * 16)
        page_served.write("DELETE FROM jobs WHERE id IN (?, ?, ?)", *(job for job, _, _ in begun))
    assert watched.broken(page) == []
    watched.context.close()


SUBSCRIBING = """
window.__aw_permission = "denied";
Notification.requestPermission = async () => window.__aw_permission;
window.pushManager = {
  subscribe: async (options) => {
    sessionStorage.setItem("aw-key", options.applicationServerKey);
    return { toJSON: () => (%s) };
  },
  getSubscription: async () => ({
    unsubscribe: async () => sessionStorage.setItem("aw-unsubscribed", "yes") === undefined,
  }),
};
"""


def test_turning_notifications_on_asks_the_system_subscribes_by_the_controller_s_key_then_keeps_the_answer(
    page_served: Served, chromium: Browser
) -> None:
    """Card L42: the task's Turn on asks the system's permission in its tap; refused, it says so and keeps nothing;
    allowed, the page's push manager (WebKit's declarative one, X18) subscribes with the controller's public key, the
    subscription is kept for the device and the answer after it; Not now then takes the browser's subscription out and
    the device's kept one."""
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
    asked = "SELECT name FROM settings WHERE name LIKE 'setup.notifications%'"
    own = page_served.rows("SELECT 'setup.notifications.' || id FROM devices WHERE name = 'phone1'")
    assert page_served.rows("SELECT * FROM push_subscriptions") == [] and page_served.rows(asked) == []
    page.evaluate("window.__aw_permission = 'granted'")
    with page.expect_navigation():
        turn_on.click()
    assert page.evaluate("sessionStorage.getItem('aw-key')") == page_served.parts.page.push_key
    kept = page_served.rows("SELECT devices.name, endpoint FROM push_subscriptions JOIN devices ON devices.id = device")
    assert kept == [("phone1", endpoint)] and page_served.rows(asked) == own
    page.goto(f"{ORIGIN}/setup")
    page.locator("details#notifications").evaluate("(folded) => { folded.open = true; }")
    page.locator("#notifications").get_by_role("radio", name=re.compile(r"^Not now")).check()
    with page.expect_navigation():
        page.locator("#notifications button[type=submit]").click()
    assert page.evaluate("sessionStorage.getItem('aw-unsubscribed')") == "yes"
    assert page_served.rows("SELECT * FROM push_subscriptions") == []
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
    page.goto(f"{ORIGIN}/offline")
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


def test_axe_core_finds_nothing_on_any_screen_at_a_phone_s_a_tablet_s_and_a_computer_s_width_in_light_and_dark(
    page_served: Served, chromium: Browser, screens: tuple[str, ...]
) -> None:
    """axe-core's WCAG 2.2 A and AA rules on every screen at 360, 768 and 1280 px, its folded sections open and, below
    1024 px, More's sheet with the footer, and at 1280 px the palette open with its rows; its one file injected in a
    context that bypasses the page's policy, which holds the page's own scripts alone."""
    source = AXE.read_text()
    tags = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22a", "wcag22aa"]
    found: list[str] = []
    for width in (WIDTHS[0], TABLET[0], DESKTOP):
        for scheme in ("light", "dark"):
            watched = _context(chromium, page_served, width, scheme, bypass_csp=True)
            watched.context.add_init_script(source)
            page = watched.context.new_page()
            for path in screens:
                page.goto(f"{ORIGIN}{path}")
                page.evaluate("document.querySelectorAll('details').forEach((folded) => { folded.open = true; })")
                if width < 1024:
                    # Below the sidebar a control opens More, whose sheet holds the footer: axe reads it open.
                    page.evaluate(SHEETS)
                found += _axed(page, tags, f"{width} {scheme} {path}")
            if width == DESKTOP:
                # The palette open once a scheme, its rows drawn.
                page.goto(f"{ORIGIN}/")
                page.keyboard.press("ControlOrMeta+K")
                page.keyboard.type("a")
                page.locator("#palette-list [role=option]").first.wait_for()
                found += _axed(page, tags, f"{width} {scheme} the palette")
            watched.context.close()
    assert not found, "\n".join(found)


def _axed(page: Page, tags: list[str], where: str) -> list[str]:
    """axe-core's violations of tags on page as it stands, each said with where and its first three targets."""
    answer = page.evaluate("(tags) => axe.run(document, {runOnly: {type: 'tag', values: tags}})", tags)
    return [
        f"{where}: {violation['id']} {[str(node['target']) for node in violation['nodes']][:3]}"
        for violation in answer["violations"]
    ]
