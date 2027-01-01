#!/usr/bin/env python3
"""The controller's page driven as a person drives it, in Playwright's Chromium, through the browser job's own service
(tests/browser/served.py: the service's parts over a scratch store, uvicorn over TLS on loopback, a stand-in for
Tailscale Serve and a proxy that refuses every other address), its evidence kept: the verify-aw skill's helper for its
second surface (.claude/skills/verify-aw/SKILL.md; tests/verify/features/page.md).

Run on a lane whose checkout environment has the browser group and Chromium (page.md, Launch), from the checkout's top:

    tools/env-run python -I tests/browser/verify_page.py journey page
    tools/env-run python -I tests/browser/verify_page.py journey page --only sign-in,approval

The entries, in order: fleet (the fleet's view at a phone's width and a desktop's), sign-in (phone2's first passkey by
its one-time link, then a sign-in by it, a sign-out and a sign-in again), approval (phone1's delete of alpha approved
by phone2's passkey, then one the browser refuses, its authenticator unable to verify the user, nothing approved, then
one refused by its Refuse and dialog, nothing run), redesign (the controls the redesign added: a new VM's
repositories and the sign-ins waiting on a run and in the Inbox, then notifications per device on /setup) and github
(the controller signed in to GitHub from Credentials, no VM named, its run showing the code).

Each step writes <evidence>/page/<NN>-<entry>-<width>/: url.txt, aria.yml (the main region's ARIA snapshot),
screenshot.png (the whole page), console.txt (console errors and the policy's violations) and store.json (each table of
the scratch store and its count of rows). Every control the journey looks for is one the page draws: none is pending.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import platform
import re
import sys
import traceback
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
for _folder in (REPO / "tests" / "verify", REPO / "tests" / "browser", REPO / "tests" / "unit", REPO / "lib"):
    if str(_folder) not in sys.path:
        sys.path.insert(0, str(_folder))

from drive import EVIDENCE, Evidence, network, redacted, shown, stamp

PHONE_PX, DESKTOP_PX = 390, 1280
ENTRIES = ("fleet", "sign-in", "approval", "redesign", "github")
SHAPE = Path(__file__).with_name("shape.js").read_text()
# The browser job's own watch of the page's policy (tests/browser/test_page_on_a_phone.py's WATCHED).
WATCHED = """
window.__aw_violations = [];
document.addEventListener("securitypolicyviolation", (event) => {
  window.__aw_violations.push(`${event.violatedDirective} ${event.blockedURI}`);
});
"""


@dataclasses.dataclass
class Driven:
    """One journey's service (served.py's Served), Chromium, and the evidence."""

    served: Any
    chromium: Any
    evidence: Evidence
    feature: str = "page"

    def context(self, width: int, signed_in: bool = True, device: str = "phone1", node: str = "nPHONE1") -> Any:
        """A context at width, a phone's below 768 px, watched, with a session of device's (on node) where signed_in,
        as the browser job's _context makes one."""
        from served import ORIGIN

        from claude_vm.control.service.page import session

        phone = width < 768
        context = self.chromium.new_context(viewport={"width": width, "height": 800}, is_mobile=phone, has_touch=phone)
        if signed_in:
            cookie = {"name": session.COOKIE, "value": self.served.session(device, node), "url": ORIGIN}
            context.add_cookies([{**cookie, "secure": True, "httpOnly": True, "sameSite": "Strict"}])
        context.add_init_script(WATCHED)
        errors: list[str] = []
        context.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
        context.on("weberror", lambda error: errors.append(str(error.error)))
        context.aw_errors = errors
        return context

    def keep(self, entry: str, page: Any, width: int) -> list[str]:
        """The page as it stands kept in a folder of the evidence: its address, its main region's ARIA snapshot, a
        screenshot, what broke (console errors, the policy's violations; then cleared) and the store's counts. Returns
        what broke."""
        folder = self.evidence.folder(self.feature, f"{entry}-{width}")
        (folder / "url.txt").write_text(page.url + "\n")
        main = page.locator("main")
        (folder / "aria.yml").write_text((main if main.count() == 1 else page.locator("body")).aria_snapshot() + "\n")
        page.screenshot(path=str(folder / "screenshot.png"), full_page=True)
        violations = page.evaluate("window.__aw_violations ? window.__aw_violations.splice(0) : []")
        broken = [*page.context.aw_errors, *violations]
        page.context.aw_errors.clear()
        (folder / "console.txt").write_text("".join(f"{said}\n" for said in broken))
        tables = [row[0] for row in self.served.rows("SELECT name FROM sqlite_master WHERE type = 'table'")]
        counts = {table: self.served.rows(f'SELECT count(*) FROM "{table}"')[0][0] for table in sorted(tables)}
        (folder / "store.json").write_text(json.dumps(counts, indent=1))
        where = str(folder.relative_to(self.evidence.root))
        self.evidence.steps.append({"folder": where, "command": f"page {entry}", "exit": "-", "seconds": "-"})
        self.evidence.write()
        return broken

    def check(self, entry: str, what: str, held: object, observed: object = "") -> bool:
        return self.evidence.check(self.feature, entry, what, held, observed)


def authenticator(page: Any, verified: bool) -> tuple[Any, str]:
    """Chromium's virtual authenticator on page, as the browser job adds one: CTAP2, internal, resident keys."""
    devtools = page.context.new_cdp_session(page)
    devtools.send("WebAuthn.enable", {"enableUI": False})
    options = {"protocol": "ctap2", "transport": "internal", "hasResidentKey": True, "hasUserVerification": True}
    options |= {"isUserVerified": verified, "automaticPresenceSimulation": True}
    return devtools, devtools.send("WebAuthn.addVirtualAuthenticator", {"options": options})["authenticatorId"]


def fleet(d: Driven) -> None:
    """The fleet's view, as a signed-in device opens the page, at a phone's width and a desktop's."""
    from served import ORIGIN

    for width in (PHONE_PX, DESKTOP_PX):
        entry = f"fleet-{width}"
        context = d.context(width)
        page = context.new_page()
        answer = page.goto(f"{ORIGIN}/")
        d.check(entry, "/ answers 200", answer is not None and answer.status == 200, answer and answer.status)
        main = page.locator("main")
        d.check(entry, "the heading Fleet", main.get_by_role("heading", name="Fleet").count() == 1)
        d.check(entry, "alpha is listed, a link to its page", page.get_by_role("link", name="alpha").count() >= 1)
        d.check(entry, "New VM is a link", main.get_by_role("link", name="New VM").count() == 1)
        ungiven = main.get_by_text("not given (an agent's VM)")
        d.check(entry, "beta's GitHub login said not given", ungiven.first.is_visible(), ungiven.count())
        needs = page.locator("#needs h2").inner_text()
        cut = page.evaluate(SHAPE)
        d.check(entry, "every control and each sign-in's chip is whole", cut == [], cut)
        broken = d.keep("fleet", page, width)
        d.check(entry, "nothing broke: no console error, no policy violation", broken == [], broken)
        main.get_by_role("link", name="See all in the Inbox").click()
        page.get_by_role("heading", name="Inbox", exact=True).wait_for()
        said = main.locator("p.sub").first.inner_text()
        d.check(entry, "the Inbox says the number of things that need you the fleet says", said.startswith(needs), said)
        context.close()
    refreshed(d)


def refreshed(d: Driven) -> None:
    """Refresh pressed once: its read waited for, followed to its end, and the fleet drawn from it."""
    from served import ORIGIN

    from claude_vm.control import names

    job = "5e6f708192a3b4c5"
    d.served.write("INSERT INTO schedules (name, operation, arguments) VALUES (?1, ?1, '{}')", names.READ_STATUS)
    context = d.context(DESKTOP_PX)
    page = context.new_page()
    page.goto(f"{ORIGIN}/")
    main, said = page.locator("main"), page.locator("header.ph [role=status]")
    main.get_by_role("button", name="Refresh").first.click()
    said.filter(has_text="waiting for it to start").wait_for()
    d.served.reading(job)
    said.filter(has_text="Reading every host").wait_for()
    d.keep("refreshing", page, DESKTOP_PX)
    d.served.reading(job, ended=True)
    main.get_by_text("Read just now").first.wait_for()
    ages = main.locator("section.group .age").all_inner_texts()
    read = all(age.startswith("Read just now") for age in ages)
    d.check("refreshed", "one press of Refresh draws what its read found", read, ages)
    broken = d.keep("refreshed", page, DESKTOP_PX)
    d.check("refreshed", "nothing broke", broken == [], broken)
    context.close()
    d.served.write("DELETE FROM schedules")


def sign_in(d: Driven) -> Any:
    """phone2's first passkey by its one-time link: the code compared, the passkey made by the virtual authenticator,
    the session's cookie set; then, cookies cleared, a sign-in by that passkey; then Sign out in More, and a sign-in
    again. Returns the context, signed in."""
    from served import NAME, ORIGIN, PHONE2

    from claude_vm.control.service.page import session

    d.served.forwarding.address = PHONE2
    context = d.context(PHONE_PX, signed_in=False)
    page = context.new_page()
    devtools, made_by = authenticator(page, verified=True)
    link = d.served.link("phone2", "nPHONE2")
    page.goto(str(link["link"]))
    page.get_by_role("heading", name="Add this device").first.wait_for()
    shown = page.locator("#code").text_content()
    d.check("sign-in", "the link's page shows the code the computer shows", shown == link["code"], shown)
    d.check("sign-in", "the link's secret is dropped from the address", page.url == f"{ORIGIN}/enrol", page.url)
    d.keep("sign-in-link", page, PHONE_PX)
    page.get_by_role("button", name="Same code: create a passkey").click()
    page.get_by_text("Passkey saved").wait_for()
    cookie = [one for one in context.cookies() if one["name"] == session.COOKIE]
    kept = [(one["secure"], one["httpOnly"], one["sameSite"]) for one in cookie]
    d.check("sign-in", "a session's cookie: secure, httpOnly, SameSite Strict", kept == [(True, True, "Strict")], kept)
    credentials = devtools.send("WebAuthn.getCredentials", {"authenticatorId": made_by})["credentials"]
    rp = [(one["rpId"], one["isResidentCredential"]) for one in credentials]
    d.check("sign-in", "one resident passkey for the control VM's name", rp == [(NAME, True)], rp)
    d.check("sign-in", "the store holds one passkey", d.served.rows("SELECT count(*) FROM passkeys") == [(1,)])
    d.check("sign-in", "nothing broke", d.keep("sign-in-saved", page, PHONE_PX) == [])
    context.clear_cookies()
    page.goto(f"{ORIGIN}/signin")
    page.get_by_role("button", name="Sign in with passkey").click()
    page.wait_for_url(f"{ORIGIN}/")
    d.check("sign-in", "a sign-in by the passkey opens the fleet", page.url == f"{ORIGIN}/", page.url)
    d.check("sign-in", "nothing broke", d.keep("sign-in-again", page, PHONE_PX) == [])
    (token,) = [one["value"] for one in context.cookies() if one["name"] == session.COOKIE]
    page.get_by_role("button", name="More").click()
    page.get_by_role("button", name="Sign out").click()
    page.wait_for_url(f"{ORIGIN}/signin")
    left = [one for one in context.cookies() if one["name"] == session.COOKIE]
    d.check("sign-out", "Sign out in More clears the session's cookie", left == [], left)
    ended = d.served.rows("SELECT count(*) FROM sessions WHERE digest = ?", session.digest(token))
    d.check("sign-out", "and ends its session in the store", ended == [(0,)], ended)
    page.goto(f"{ORIGIN}/")
    d.check("sign-out", "the fleet then goes to /signin", page.url == f"{ORIGIN}/signin", page.url)
    d.check("sign-out", "nothing broke", d.keep("sign-out", page, PHONE_PX) == [])
    page.get_by_role("button", name="Sign in with passkey").click()
    page.wait_for_url(f"{ORIGIN}/")
    context.aw_webauthn = (devtools, made_by)
    return context


def approval(d: Driven, context: Any) -> None:
    """phone1's delete of alpha approved by phone2's passkey; then one the browser refuses, its authenticator unable
    to verify the user, which approves nothing; then Refuse (S7), through its dialog: the refused state, no job and
    the page no longer waiting."""
    from served import ORIGIN, PHONE

    (page,) = context.pages
    page.goto(f"{ORIGIN}{d.served.approval()}")
    main = str(page.locator("main").text_content())
    d.check("approval", "the approval names alpha and its host", "alpha" in main and "pve" in main, main[:300])
    d.keep("approval-asked", page, PHONE_PX)
    page.get_by_role("button", name="Approve with passkey").click()
    done = page.locator("#done")
    done.wait_for()
    said = str(done.text_content())
    d.check("approval", "approved: the job runs", re.fullmatch(r"Approved: job [0-9a-f]{16} runs\.", said), said)
    d.check("approval", "nothing broke", d.keep("approval-approved", page, PHONE_PX) == [])
    devtools, made_by = context.aw_webauthn
    devtools.send("WebAuthn.setUserVerified", {"authenticatorId": made_by, "isUserVerified": False})
    page.goto(f"{ORIGIN}{d.served.approval()}")
    page.get_by_role("button", name="Approve with passkey").click()
    alert = page.get_by_role("alert")
    alert.wait_for()
    told = str(alert.text_content())
    refused = told == "The passkey was not used: NotAllowedError."
    d.check("approval-refused", "the browser refuses the unverified passkey", refused, told)
    d.check("approval-refused", "and nothing is approved", page.locator("#done").is_hidden())
    d.keep("approval-refused-by-browser", page, PHONE_PX)
    devtools.send("WebAuthn.setUserVerified", {"authenticatorId": made_by, "isUserVerified": True})
    asked = d.served.approval()
    page.goto(f"{ORIGIN}{asked}")
    jobs = d.served.rows("SELECT count(*) FROM jobs")
    page.get_by_role("button", name="Refuse", exact=True).click()
    sure = page.get_by_role("button", name="Refuse this request", exact=True)
    d.check("approval-refuse", "Refuse asks first, in its dialog", sure.is_visible())
    d.keep("approval-refuse-dialog", page, PHONE_PX)
    with page.expect_navigation():
        sure.click()
    state = page.locator("main .card").first.get_attribute("data-state")
    d.check("approval-refuse", "the page then shows the refused state", state == "refused", state)
    after = d.served.rows("SELECT count(*) FROM jobs")
    d.check("approval-refuse", "a refused approval runs nothing", after == jobs, (jobs, after))
    d.check("approval-refuse", "nothing broke", d.keep("approval-refused", page, PHONE_PX) == [])
    reloaded = page.goto(f"{ORIGIN}{asked}")
    status = None if reloaded is None else reloaded.status
    gone = "No approval waits under that ID" in str(page.locator("main").text_content())
    d.check("approval-refuse", "its page then says it no longer waits", status == 404 and gone, status)
    d.served.forwarding.address = PHONE
    context.close()


def redesign(d: Driven) -> None:
    """The controls the redesign added, each driven: a new VM's repositories, the fresh list ticked into its command
    (S3, B7), the sign-ins waiting (the run's card, S4; the Inbox, S6 and B3), a run that ended, under its row's title,
    then notifications per device on /setup (B4)."""
    from playwright.sync_api import Error as PlaywrightError
    from served import ORIGIN, PHONE, READY_JOB, REPOSITORIES, WAIT_JOB, WAIT_START

    d.served.forwarding.address = PHONE
    context = d.context(PHONE_PX)
    page = context.new_page()
    page.goto(f"{ORIGIN}/new")
    page.get_by_role("button", name="Change").click()
    repositories = page.get_by_role("group", name="Repositories")
    boxes = repositories.get_by_role("checkbox")
    try:
        boxes.first.wait_for(timeout=5000)
    except PlaywrightError:
        pass
    offered = boxes.evaluate_all("(found) => found.map((box) => [box.value, box.checked])")
    every = [[name, True] for name in REPOSITORIES]
    d.check("new-vm-repos", "each repository listed is a checkbox, ticked as the default", offered == every, offered)
    listed = re.search(r"Listed \d+ min ago", repositories.inner_text())
    d.check("new-vm-repos", "it says when the list was made", listed is not None, repositories.inner_text())
    with page.expect_response(f"{ORIGIN}/new/check") as ticked:
        repositories.get_by_role("checkbox", name="my-app", exact=True).uncheck()
    line = ticked.value.json().get("line", "")
    rest = ",".join(name for name in REPOSITORIES if name != "my-app")
    d.check("new-vm-repos", "the ones still ticked are the command's --repos", f"--repos {rest} " in line, line)
    d.keep("new-vm", page, PHONE_PX)
    page.goto(f"{ORIGIN}/runs/{WAIT_JOB}")
    card = page.locator("#signin")
    card.get_by_role("textbox", name="Code").wait_for()
    link = card.get_by_role("link", name="Open claude.ai sign-in")
    opens = [link.count() == 1 and link.get_attribute(name) for name in ("target", "rel")]
    d.check("signins-run", "the waiting run's card shows", card.is_visible())
    d.check("signins-run", "its link opens claude.ai in a new tab", opens == ["_blank", "noopener noreferrer"], opens)
    broken = d.keep("signins-run", page, PHONE_PX)
    d.check("signins-run", "nothing broke", broken == [], broken)
    page.goto(f"{ORIGIN}/runs")
    titles = page.locator(".runtitle").all_inner_texts()
    raw = [title for title in titles if re.fullmatch(r"[a-z]+([._][a-z]+)+", title)]
    d.check("runs", "each run is titled in plain words", titles != [] and raw == [], raw or titles)
    titled = page.locator(f'a[href="/runs/{READY_JOB}"] .runtitle').inner_text()
    d.keep("runs", page, PHONE_PX)
    page.goto(f"{ORIGIN}/runs/{READY_JOB}")
    heading = page.locator("main").get_by_role("heading", level=1).inner_text()
    d.check("run-ended", "its page is under its row's title", heading == titled, [heading, titled])
    unneeded = page.locator("#steps > li").filter(has_text="not run").all_inner_texts()
    d.check("run-ended", "a step it never needed says so", len(unneeded) == 1, unneeded)
    broken = d.keep("run-ended", page, PHONE_PX)
    d.check("run-ended", "nothing broke", broken == [], broken)
    answer = page.goto(f"{ORIGIN}/inbox")
    status = answer and answer.status
    d.check("signins-waiting", "/inbox answers 200", status == 200, status)
    waiting = page.get_by_role("region", name=re.compile(r"^Waiting for you"))
    row = waiting.get_by_role("listitem").filter(has_text="app waits for its Claude sign-in")
    opens = row.get_by_role("link", name=re.compile(r"^Open"))
    said = waiting.inner_text() if waiting.count() == 1 else "no Waiting for you section"
    d.check("signins-waiting", "its Waiting section lists app's sign-in that waits", row.count() == 1, said)
    went = opens.get_attribute("href") if opens.count() == 1 else None
    d.check("signins-waiting", "its Open goes to the sign-in's run", went == f"/runs/{WAIT_START}", went)
    broken = d.keep("inbox", page, PHONE_PX)
    d.check("signins-waiting", "nothing broke", broken == [], broken)
    page.goto(f"{ORIGIN}/setup")
    d.keep("setup", page, PHONE_PX)
    notifications(d, page)
    context.close()


def github(d: Driven) -> None:
    """The controller signed in to GitHub with no VM (card L8): Credentials says the sign-in is not set, its Sign in
    starts the run and goes to it, and the run shows the code and GitHub's page as its job says them (the events the
    renewal's own work emits, appended here, since the browser job starts no job), then that it is signed in."""
    from served import ORIGIN, PHONE

    from claude_vm.control import names
    from claude_vm.control.job import github as renewal
    from claude_vm.guest.signin import github as device

    d.served.forwarding.address = PHONE
    context = d.context(PHONE_PX)
    page = context.new_page()
    d.served.write("INSERT INTO settings (name, value, changed_at) VALUES ('github_app', 'true', 0)")
    page.goto(f"{ORIGIN}/vm/pve/beta")
    given = page.locator(".signrow").get_by_role("button", name=re.compile(r"^Sign in to GitHub"))
    d.check("github-agent", "under the App, an agent's VM has its own sign-in", given.count() == 1, given.count())
    broken = d.keep("github-agent", page, PHONE_PX)
    d.check("github-agent", "nothing broke", broken == [], broken)
    d.served.write("DELETE FROM settings WHERE name = 'github_app'")
    page.goto(f"{ORIGIN}/credentials")
    row = page.locator("tr#github_login")
    pill = row.locator(".pill").first.text_content() if row.count() == 1 else "no row"
    d.check("github-credentials", "the GitHub sign-in is listed, not set", pill == "Not set", pill)
    broken = d.keep("github-credentials", page, PHONE_PX)
    with page.expect_navigation(url=re.compile(r"/runs/[0-9a-f]{16}$")):
        row.get_by_role("button", name=re.compile(r"^Sign in")).click()
    job = page.url.rsplit("/", 1)[1]
    made = d.served.rows("SELECT kind, arguments FROM jobs WHERE id = ?", job)
    asked = [(kind, json.loads(given)) for kind, given in made]
    alone = asked == [(names.RENEW_GITHUB, {"signin": True})]
    d.check("github-credentials", "Sign in starts the controller's sign-in, no VM named", alone, asked)
    titled = page.locator("#title").text_content()
    d.check("github-run", "its run is titled a sign-in", titled == "Sign in to GitHub", titled)

    def said(state: str, text: str, **data: object) -> None:
        given = {"provider": "github", "state": state, **data}
        d.served.said(job, {"kind": "signin", "machine": renewal.CONTROLLER, "text": text, "data": given})

    said("waiting", f"enter ABCD-1234 at {device.PAGE}", code="ABCD-1234", page=device.PAGE)
    card = page.locator("section.signcard").filter(has_text="The controller's GitHub sign-in")
    card.wait_for()
    shown_code = card.locator("code").text_content()
    d.check("github-run", "the run shows the code", shown_code == "ABCD-1234", shown_code)
    link = card.get_by_role("link", name="Open GitHub's page")
    went = link.get_attribute("href") if link.count() == 1 else None
    d.check("github-run", "its link opens GitHub's device page", went == device.PAGE, went)
    broken += d.keep("github-waiting", page, PHONE_PX)
    said("signed_in", renewal.signed(True, False))
    card.locator(".okline").wait_for()
    ended = card.inner_text()
    d.check("github-run", "it says when the VMs are given the token", "by the next renewal" in ended, ended)
    broken += d.keep("github-signed-in", page, PHONE_PX)
    d.check("github-run", "nothing broke", broken == [], broken)
    context.close()


def notifications(d: Driven, page: Any) -> None:
    """Notifications per device (B4, decision D3): phone1 answers "Not now" at /setup, kept as its own answer alone
    (setup.notifications.<its device's row ID>), and phone2's /setup still says Not started."""
    from served import ORIGIN, PHONE, PHONE2

    task = page.locator("details#notifications")
    if task.locator("form").count() == 0:
        d.check("notifications", "the setup page offers notifications", False, "no form in #notifications")
        return
    task.locator("summary").click()
    task.get_by_role("radio", name=re.compile(r"^Not now")).check()
    with page.expect_navigation():
        task.get_by_role("button", name=re.compile(r"^(Save|Change)$")).click()
    d.keep("setup-not-now", page, PHONE_PX)
    kept = d.served.rows("SELECT name FROM settings WHERE name LIKE 'setup.notifications%'")
    own = d.served.rows("SELECT 'setup.notifications.' || id FROM devices WHERE name = 'phone1'")
    d.check("notifications", "Not now is kept as phone1's own answer alone", kept == own, kept)
    if d.served.rows("SELECT count(*) FROM devices WHERE name = 'phone2'") != [(1,)]:
        d.check("notifications", "a second device to look from", False, "no phone2: run the sign-in entry first")
        return
    d.served.forwarding.address = PHONE2
    other = d.context(PHONE_PX, device="phone2", node="nPHONE2")
    seen = other.new_page()
    seen.goto(f"{ORIGIN}/setup")
    pill = seen.locator("details#notifications summary .pill").text_content()
    d.check("notifications", "Not now silences only the device that said it", pill == "Not started", pill)
    d.keep("setup-phone2", seen, PHONE_PX)
    other.close()
    d.served.forwarding.address = PHONE


def journey(only: list[str], evidence: Path) -> int:
    from playwright.sync_api import sync_playwright
    from served import served

    ev = Evidence(evidence, network())
    print(f"evidence: {shown(evidence)}")
    with served() as running, sync_playwright() as playwright:
        try:
            chromium = playwright.chromium.launch(
                args=[f"--ignore-certificate-errors-spki-list={running.spki}"], proxy={"server": running.proxy}
            )
        except Exception as error:  # a Chromium that does not start here (page.md, Gotchas): no world, exit 2
            ev.failed_world("page", error)
            return ev.end(evidence)
        d = Driven(running, chromium, ev)
        try:
            if "fleet" in only:
                fleet(d)
            if "sign-in" in only or "approval" in only:
                signed = sign_in(d)
                if "approval" in only:
                    approval(d, signed)
                else:
                    signed.close()
            if "redesign" in only:
                redesign(d)
            if "github" in only:
                github(d)
        except BaseException as error:
            ev.failed_world("page", error)
            if isinstance(error, KeyboardInterrupt):
                raise
        finally:
            chromium.close()
            reached = list(running.keys.reached)
            ev.check("page", "world-end", "nothing reached a socket outside the scratch folder", reached == [], reached)
    return ev.end(evidence)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="tests/browser/verify_page.py", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("journey")
    run.add_argument("feature", choices=["page"])
    run.add_argument("--only", default=",".join(ENTRIES), help=f"some of {', '.join(ENTRIES)}")
    run.add_argument("--evidence", type=Path, default=None, help="default: ~/verify-evidence/<stamp>")
    args = parser.parse_args(argv)
    if platform.system() == "Darwin":
        print("verify_page.py: never on a Mac: run it on a lane (tests/verify/features/page.md)", file=sys.stderr)
        return 3
    only = [part for part in args.only.split(",") if part]
    unknown = sorted(set(only) - set(ENTRIES))
    if unknown:
        parser.error(f"--only takes {', '.join(ENTRIES)}: not {', '.join(unknown)}")
    return journey(only, args.evidence or EVIDENCE / stamp())


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception:  # the helper's own fault or a world that never started, never a finding's exit 1
        print(redacted(traceback.format_exc()), file=sys.stderr, end="")
        sys.exit(2)
