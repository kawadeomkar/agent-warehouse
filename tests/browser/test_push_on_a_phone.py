"""The page's worker and a push, in a real Chromium driven by Playwright for Python through tests/browser/served.py
(docs/architecture/engine/11-control.md §16.11, card B4): a push DevTools delivers to the registered worker
(ServiceWorker.deliverPushMessage), the service's own message, is shown by the worker as its notification, and a click
on it opens the page it names where that is the control VM's own, the fleet's page otherwise. Chromium's headless shell
denies notifications, so the worker's showNotification is recorded where it is, and the click is the event alone.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest
from playwright.sync_api import Browser, Page, Worker, sync_playwright
from served import NAME, ORIGIN, RUN_JOB, Served, served

from claude_vm.control.service import notices
from claude_vm.control.service.page import session

POLL = 0.05
POLLS = 200
RECORDED = """() => {
  self.shown = [];
  self.registration.showNotification = async (title, options) => {
    self.shown.push([title, options.tag, options.data, options.lang]);
  };
}"""
CLICKED = """async (navigate) => {
  const clicked = new ExtendableEvent("notificationclick");
  const closed = [];
  Object.defineProperty(clicked, "notification", { value: { data: { navigate }, close: () => closed.push(1) } });
  const kept = [];
  clicked.waitUntil = (promise) => kept.push(promise);
  self.dispatchEvent(clicked);
  await Promise.allSettled(kept);
  return [kept.length, closed.length];
}"""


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


def _polled(page: Page, seen: Any) -> Any:
    """seen(), once it is truthy, read each POLL seconds; the last read where it never is."""
    found = seen()
    for _ in range(POLLS):
        if found:
            break
        page.wait_for_timeout(POLL * 1000)
        found = seen()
    return found


def _delivered(page: Page, worker: Worker, payload: dict[str, object]) -> list[Any]:
    """payload delivered by DevTools to the worker the page registered, as a push service's push; then each
    notification the worker shows, its title, tag, data and language."""
    worker.evaluate(RECORDED)
    devtools = page.context.new_cdp_session(page)
    registrations: list[str] = []
    devtools.on(
        "ServiceWorker.workerRegistrationUpdated",
        lambda given: registrations.extend(
            one["registrationId"] for one in given["registrations"] if one["scopeURL"] == f"{ORIGIN}/"
        ),
    )
    devtools.send("ServiceWorker.enable")
    _polled(page, lambda: registrations)
    message = {"origin": ORIGIN, "registrationId": registrations[0], "data": json.dumps(payload)}
    devtools.send("ServiceWorker.deliverPushMessage", message)
    return _polled(page, lambda: worker.evaluate("self.shown"))


def test_a_push_is_shown_as_its_notification_and_a_click_opens_the_control_vm_s_page_it_names_alone(
    page_served: Served, chromium: Browser
) -> None:
    context = chromium.new_context(viewport={"width": 390, "height": 800}, is_mobile=True, has_touch=True)
    cookie = {"name": session.COOKIE, "value": page_served.session(), "url": ORIGIN, "secure": True, "httpOnly": True}
    context.add_cookies([{**cookie, "sameSite": "Strict"}])
    page = context.new_page()
    page.goto(f"{ORIGIN}/")
    assert page.evaluate("navigator.serviceWorker.ready.then((ready) => ready.scope)") == f"{ORIGIN}/"
    page.reload()
    assert page.evaluate("navigator.serviceWorker.controller !== null")
    worker = _polled(page, lambda: context.service_workers[-1:])[0]
    ended = notices.message(NAME, RUN_JOB, "succeeded")
    said = ended["notification"]
    assert isinstance(said, dict)
    run = f"{ORIGIN}/runs/{RUN_JOB}"
    assert _delivered(page, worker, ended) == [[said["title"], RUN_JOB, {"navigate": run}, "en"]]
    assert worker.evaluate(CLICKED, run) == [1, 1]
    page.wait_for_url(run)
    assert worker.evaluate(CLICKED, "https://elsewhere.example/runs/x") == [1, 1]
    page.wait_for_url(f"{ORIGIN}/")
    context.close()
