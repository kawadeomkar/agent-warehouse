"""The controller's page, /control: its health and the restart, the devices with the machines each editor holds, the
passkeys and the saves' recovery keys, each revoked, removed, set or added behind an approval, the audit trail's
sign-ins and changes and the jobs open now, each read through the API's one dispatch as the session's caller, every
value one line of plain text (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import functools
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.client import status as told
from claude_vm.control.service import admission, api, approvals, audit, controls, health, saves, titles
from claude_vm.control.service.audit import ADMITTED
from claude_vm.control.service.page import shell
from claude_vm.schema import patterns, printer
from claude_vm.schema.words import Line
from claude_vm.text import one_line

if TYPE_CHECKING:
    from starlette.requests import Request
    from starlette.responses import Response
    from starlette.routing import Route

    from claude_vm.control.service.page.app import Page

PATH: Final = "/control"
REVIEWED: Final = Line("control", {"word": "reviewed"}, host_flag="")
FIELD_MOST: Final = 120
DISK_LOW: Final = 2 << 30
DAY: Final = 86400
DONE: Final = frozenset({ADMITTED, approvals.APPROVED})
UNANSWERED: Final = "The controller did not answer its {what}: {said}"
LOCKED: Final = "The store is locked: nothing that needs it runs until it opens."
RESTART: Final = "Restart needed: an installed update asks for it."
CUT_SHORT: Final = "The last update was cut short."
WAITING: Final = "Waiting for a restart: {units}."
DISK: Final = "Under 2 GiB free on the controller's disk."
PHONE: Final = "phone"
UNSEEN: Final = "not signed in"
REVOKE_NOTE: Final = (
    "Revoking asks your passkey. The device's connections and sign-ins here end at once; its next login, and an"
    " editor's forwards through the jump, fail once its key file is rewritten, a moment later. A computer's editor"
    " devices, enrolled at it, stay: revoke each too where its key went with the computer."
)
HOLD_NOTE: Final = (
    "The controller is held for the retire of {holder}: it starts no job but that retire's and an export. Finish or"
    " give it up at {holder}; where {holder} cannot go on, lift the hold here, behind your passkey."
)
UNHELD_NOTE: Final = (
    "A computer's retire holds the controller: it then starts no job but that retire's and an export. Lift shows"
    " above, beside the health, while a hold is on."
)
HELD_NOTE: Final = (
    "A machine taken from an editor closes to it once its key file is rewritten. That rewrite ends all the editor's"
    " forwards through the jump; the editor can open again those to machines it still holds."
)
PASSKEY_NOTE: Final = (
    "A removed passkey no longer signs in, unlocks or approves. Its device stays signed in: revoke the device to end"
    " its sessions."
)
RECOVERY_NOTE: Final = (
    "Each save is sealed to this computer's key and to every recovery key here. A removed key opens no save sealed"
    " after; a save waiting to be collected still opens with it, as does one a delete asked before the removal (a"
    " delete reads the keys when asked; its approval waits up to 5 minutes). The last one stays."
)
RESTART_WAIT: Final = (
    "Asked: the updater restarts the controller once no job runs, up to an hour from now. This page waits for its"
    " answer."
)
GUARDED_SAID: Final = (
    "Refusals by the page's guard in the last day, one a minute for each reason and node at most: {count}, the last"
    " {ago}"
)
UNADMITTED_SAID: Final = (
    "Asks of a method not admitted to their device in the last day, an agent's one a minute for each method at most:"
    " {counts}"
)
AGENTS_SAID: Final = "{count} of {most} allowed"
NO_CAP: Final = "{count} counted, no cap"
FREE_NOTE: Final = (
    "The cap is agents_vm_cap. A name counts from an agent's create until its destroy succeeds, or its run's record"
    " says it sent no clone. Free one that was never made: it asks your passkey."
)
LEFT_SAID: Final = "Parts left out of the key files now: {count}; the service's log says which"
UNWRITTEN_SAID: Final = "{done}; its key file not yet written"
REVIEW_NOTE: Final = (
    "This controller was rebuilt from an export, so every device it lists came back as it was then, one revoked since"
    " among them, and each passkey with it. Revoke each device that is not yours, and remove each passkey that is not;"
    " then end the review at the computer that rebuilt it with {reviewed}. That computer is not revoked until it has"
    " ended the review, which it alone ends. Until then every device, this page"
    " too, is answered for this review alone."
)
APPROVE_NOTE: Final = (
    "Each change asks your passkey, which signs that one operation. The same service on the control VM that serves"
    " this page checks it."
)
OPERATIONS: Final = {
    "signin": ("A sign-in", "Signed in"),
    "unlock": ("An unlock", "Store unlocked"),
    "enrol": ("A passkey's enrolment", "Passkey enrolled"),
    "enrol.end": ("A one-time link's end", "One-time link ended"),
    "enrol.link": ("A first passkey's link", "First passkey's link made"),
    "device.revoke": ("A revoke", "Device revoked"),
    "approval.approve": ("An approval", "Approved"),
    "approval.refuse": ("A refusal of an approval", "Approval refused"),
    "device.add": ("A device's link", "Device's link made"),
    "device.enrol": ("A device's enrolment", "Device enrolled"),
    "join.link": ("A new device's one-time link", "New device's one-time link made"),
    "join": ("A new device's one-time link used", "New device joined"),
    "join.expired": ("A new device's one-time link", "New device's one-time link expired unused"),
    "join.replaced": ("A device with no passkey yet", "Replaced by a fresh link opened on it"),
    "device.machines": ("An editor's machines", "Editor's machines set"),
    "passkey.remove": ("A passkey's removal", "Passkey removed"),
    "agents.free": ("A name's freeing from the agents' cap", "Name freed from the agents' cap"),
    "saves.unkeep": ("A recovery key's removal", "Recovery key removed"),
    "devices.reviewed": ("The devices' review after a rebuild", "Every device reviewed"),
    "controller.reboot": ("A restart", "Restart asked of the updater"),
    "controller.update": ("An update", "Update asked of the updater"),
    "retire.lift": ("A retire's hold lifted", "Hold lifted"),
    "store.rekey": ("A re-key of the store", "Re-key let through to the computer"),
    "retire.given_up": ("A retire given up", "Retire given up"),
}

Caller = Callable[["Request"], Awaitable[api.Caller | None]]


@dataclass(frozen=True)
class Health:
    """The health card: the controller's name, its pill and words, its age line, each warning, whether the store is
    sealed, and whether a restart is asked (an update's, or units waiting for one): each None where health did not
    read it."""

    name: str
    pill: str
    words: str
    age: str
    warnings: tuple[str, ...]
    sealed: bool | None
    restart: bool | None = None


@dataclass(frozen=True)
class Device:
    """A device not revoked: its name, its kind (admission's, or a phone: a computer with no SSH key; "" where neither),
    when its newest page session the store keeps began (UNSEEN where none is: signed out, or swept), its other words,
    whether it is the session's own, and an editor's machines, joined."""

    name: str
    kind: str
    seen: str
    words: str
    this: bool
    editor: bool
    machines: str


@dataclass(frozen=True)
class Passkey:
    """A passkey not removed: its ID in hex, its device and its line."""

    passkey: str
    device: str
    words: str


@dataclass(frozen=True)
class Recovery:
    """A recovery key kept: its fingerprint and when it was kept."""

    fingerprint: str
    words: str


@dataclass(frozen=True)
class Entry:
    """A row of the audit trail: how long ago, what was done, of what and by whom, and whether it was refused."""

    when: str
    title: str
    words: str
    failed: bool


@dataclass(frozen=True)
class Job:
    """A job open now: its kind, who started it and when, its state, and its ID where it holds to a job's pattern ("" if
    not, so it is drawn with no link to its run)."""

    kind: str
    words: str
    state: str
    id: str = ""


@dataclass(frozen=True)
class Agents:
    """The agents' cap: its line, with the count and agents_vm_cap, each name it counts, and those a person may free,
    which only ended creates count."""

    words: str
    counted: tuple[str, ...]
    ended: tuple[str, ...]


@dataclass(frozen=True)
class Control:
    """The page as drawn: notices of reads not answered, the health card, the devices, the passkeys, the trail with its
    count of refusals in the last day and its lines of the guard's refusals and the key files' parts left, the jobs
    open now, the agents' cap, the saves' recovery keys, the review owed and the computer holding it for a retire."""

    notices: tuple[str, ...]
    health: Health
    devices: tuple[Device, ...]
    passkeys: tuple[Passkey, ...]
    trail: tuple[Entry, ...]
    failed: int
    summary: tuple[str, ...]
    jobs: tuple[Job, ...]
    agents: Agents = Agents("", (), ())
    recoveries: tuple[Recovery, ...] = ()
    review: bool = False
    holder: str = ""


def _text(value: object, most: int = FIELD_MOST) -> str:
    return one_line(value, most) if isinstance(value, (str, int)) and not isinstance(value, bool) else ""


def _ago(at: object, now: float) -> str:
    return told.ago(now - float(at)) if isinstance(at, (int, float)) and told.number(at) else ""


def span(seconds: object) -> str:
    """An uptime in words: whole days, else hours, else minutes."""
    whole = int(seconds) if isinstance(seconds, (int, float)) and told.number(seconds) else 0
    for size, unit in ((DAY, "day"), (3600, "hour"), (60, "minute")):
        if whole >= size:
            count = whole // size
            return f"{count} {unit}{'' if count == 1 else 's'}"
    return "under a minute"


def _health(name: str, answer: Mapping[str, object]) -> tuple[Health, str | None]:
    record = answer.get("result")
    if not isinstance(record, Mapping):
        return Health(name, "warn", "Not read", "", (), None), _said("health", answer)
    said = record.get("sealed")
    sealed = said if isinstance(said, bool) else None
    warnings = [LOCKED] if sealed else []
    warnings += [RESTART] if record.get("restart_pending") is True else []
    warnings += [CUT_SHORT] if record.get("update_pending") is True else []
    units = record.get("restart")
    if isinstance(units, list) and units:
        warnings.append(WAITING.format(units=_text(", ".join(str(unit) for unit in units))))
    free = record.get("disk_free")
    warnings += [DISK] if isinstance(free, (int, float)) and told.number(free) and free < DISK_LOW else []
    pill, words = ("warn", "Needs attention") if warnings else ("ok", "Healthy")
    age = f"Up {span(record.get('uptime'))} · release {_text(record.get('release'))}"
    pending = record.get("restart_pending")
    asked = pending is True or (isinstance(units, list) and bool(units))
    restart = True if asked else pending if isinstance(pending, bool) else None
    return Health(name, pill, words, age, tuple(warnings), sealed, restart), None


def _said(what: str, answer: Mapping[str, object]) -> str:
    error = answer.get("error")
    message = error.get("message") if isinstance(error, Mapping) else None
    return UNANSWERED.format(what=what, said=_text(message) or "no answer")


def _short(fingerprint: str) -> str:
    return fingerprint if len(fingerprint) <= 16 else f"{fingerprint[:10]}…{fingerprint[-3:]}"


def phone(one: Mapping[str, object]) -> bool:
    """Whether a device device.list answered is a phone: one with no SSH key (setup's approvers read it so too)."""
    return not one.get("fingerprint")


def _kind(one: Mapping[str, object]) -> str:
    said = one.get("kind")
    kind = said if isinstance(said, str) and said in tuple(admission.Kind) else ""
    return PHONE if kind == admission.Kind.COMPUTER and phone(one) else kind


def _device(one: Mapping[str, object], this: object, now: float) -> Device:
    name, kind = _text(one.get("name")), _kind(one)
    machines = one.get("machines")
    held = [_text(machine) for machine in machines if isinstance(machine, str)] if isinstance(machines, list) else []
    parts = []
    if kind == admission.Kind.EDITOR:
        parts.append(f"may open {', '.join(held)}" if held else "opens no machine")
    if kind == admission.Kind.AGENT:
        parts.append("asks, never approves")
    fingerprint = _text(one.get("fingerprint"))
    parts += [f"key {_short(fingerprint)}"] if fingerprint else []
    parts += ["uses the page"] if one.get("page") is True else []
    seen = _ago(one.get("seen_at"), now) or UNSEEN
    mine, editor = bool(name) and name == this, kind == admission.Kind.EDITOR
    return Device(name, kind, seen, " · ".join(parts), mine, editor, ",".join(held))


def _passkey(one: Mapping[str, object], now: float) -> Passkey:
    made, used = _ago(one.get("added_at"), now), _ago(one.get("used_at"), now)
    words = [f"Made {made}" if made else "Made", f"used {used}" if used else "not used yet"]
    words += ["synced"] if one.get("synced") is True else []
    return Passkey(_text(one.get("passkey"), 2046), _text(one.get("device")), " · ".join(words))


def _subject(subject: str) -> str:
    kind, _, rest = subject.partition(":")
    if kind == "passkey" and rest:
        return f"passkey {rest[:8]}"
    if kind == "recovery" and rest:
        return f"recovery key {rest}"
    if kind in ("node", "device", "name") and rest:
        return f"{kind} {rest}"
    return subject


def entry(one: Mapping[str, object], now: float) -> Entry:
    """A row of the audit trail as the page says it."""
    operation, outcome = _text(one.get("operation")), _text(one.get("outcome"))
    noun, done = OPERATIONS.get(operation, (operation, operation))
    if outcome in DONE or (operation, outcome) in audit.ACTED:
        title, failed = done, False
    elif outcome in controls.DONE_UNWRITTEN:
        title, failed = UNWRITTEN_SAID.format(done=done), False
    elif outcome == approvals.REQUIRED:
        title, failed = f"{noun} asked, waiting for a passkey", False
    else:
        title, failed = f"{noun} refused", True
    device, subject = _text(one.get("device")), _text(one.get("subject"))
    words = [_subject(subject)] if subject else []
    words += [f"by {device}"] if device else []
    words += [outcome] if failed else []
    return Entry(_ago(one.get("at"), now) or "at a time it does not say", title, ", ".join(words), failed)


def _job(one: Mapping[str, object], now: float, renewals: Mapping[str, str]) -> Job:
    device, ago = _text(one.get("device")), _ago(one.get("created_at"), now)
    words = f"started by {device}" if device else "started by the controller"
    said = one.get("id")
    ident = said if isinstance(said, str) and patterns.full("job_id", said) else ""
    title = renewals.get(ident) or titles.worded(_text(one.get("kind")))
    state = _text(one.get("state")).capitalize()
    return Job(title, f"{words} {ago}".strip(), state, ident)


def _listed(answer: Mapping[str, object], key: str) -> list[Mapping[str, object]]:
    result = answer.get("result")
    found = result.get(key) if isinstance(result, Mapping) else None
    return [one for one in found if isinstance(one, Mapping)] if isinstance(found, list) else []


def control(
    name: str,
    answers: Mapping[str, Mapping[str, object]],
    now: float,
    renewals: Mapping[str, str] = MappingProxyType({}),
) -> Control:
    """The page from the answers of health and the page's four reads (controls.DEVICES, TRAIL and RUNNING, and
    saves.KEPT) at now: each read that was not answered said as a notice, its part drawn empty; renewals, the title of
    each running GitHub renewal (runs.renewals_of)."""
    card, unread = _health(name, answers.get(health.HEALTH, {}))
    notices = [unread] if unread is not None else []
    read = ((controls.DEVICES, "devices"), (controls.TRAIL, "audit trail"), (controls.RUNNING, "jobs"))
    for method, what in (*read, (saves.KEPT, "recovery keys")):
        if not isinstance(answers.get(method, {}).get("result"), Mapping):
            notices.append(_said(what, answers.get(method, {})))
    listed = answers.get(controls.DEVICES, {}).get("result")
    this = listed.get("device") if isinstance(listed, Mapping) else None
    devices = tuple(_device(one, this, now) for one in _listed(answers.get(controls.DEVICES, {}), "devices"))
    keys = tuple(_passkey(one, now) for one in _listed(answers.get(controls.DEVICES, {}), "passkeys"))
    trail = tuple(entry(one, now) for one in _listed(answers.get(controls.TRAIL, {}), "entries"))
    counted = answers.get(controls.TRAIL, {}).get("result")
    counts = counted if isinstance(counted, Mapping) else {}
    failed, guarded, left = (_count(counts.get(key)) for key in ("refused", "guarded", "left"))
    summary = [GUARDED_SAID.format(count=guarded, ago=_ago(counts.get("guarded_at"), now) or "at a time unsaid")]
    summary = summary if guarded else []
    unadmitted = counts.get("unadmitted")
    askers = [one for one in unadmitted if isinstance(one, Mapping)] if isinstance(unadmitted, list) else []
    named = ", ".join(f"{_text(one.get('device')) or 'no device'} {_count(one.get('count'))}" for one in askers)
    summary += [UNADMITTED_SAID.format(counts=named)] if named else []
    summary += [LEFT_SAID.format(count=left)] if left else []
    jobs = tuple(_job(one, now, renewals) for one in _listed(answers.get(controls.RUNNING, {}), "jobs"))
    agents = _agents(listed.get("agents") if isinstance(listed, Mapping) else None)
    kept = tuple(_recovery(one, now) for one in _listed(answers.get(saves.KEPT, {}), "recoveries"))
    review = isinstance(listed, Mapping) and listed.get("review") is True
    holder = _text(listed.get("holder")) if isinstance(listed, Mapping) else ""
    shown = (tuple(notices), card, devices, keys, trail, failed, tuple(summary), jobs, agents, kept, review, holder)
    return Control(*shown)


def _agents(said: object) -> Agents:
    if not isinstance(said, Mapping):
        return Agents("", (), ())
    counted, ended = (said.get(key) for key in ("counted", "ended"))
    names = tuple(_text(one) for one in counted if isinstance(one, str)) if isinstance(counted, list) else ()
    free = (
        tuple(_text(one) for one in ended if isinstance(one, str) and one in names) if isinstance(ended, list) else ()
    )
    most = _count(said.get("most"))
    words = AGENTS_SAID.format(count=len(names), most=most) if most else NO_CAP.format(count=len(names))
    return Agents(words, names, free)


def _recovery(one: Mapping[str, object], now: float) -> Recovery:
    kept = _ago(one.get("kept_at"), now)
    return Recovery(_text(one.get("fingerprint")), f"Kept {kept}" if kept else "Kept")


def _count(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def routes(page: Page, caller_of: Caller, clock: Callable[[], float]) -> list[Route]:
    """/control, served only to a session's caller, each part read through the API's dispatch as that caller."""
    from starlette.responses import RedirectResponse
    from starlette.routing import Route

    from claude_vm.control.service.page import runs
    from claude_vm.control.service.page.app import render

    reads: Sequence[str] = (health.HEALTH, controls.DEVICES, controls.TRAIL, controls.RUNNING, saves.KEPT)

    async def shown(request: Request) -> Response:
        caller = await caller_of(request)
        if caller is None:
            return RedirectResponse("/signin", 303)
        answers = {method: await shell.read(page.api, caller, method) for method in reads}
        listed = _listed(answers[controls.RUNNING], "jobs")
        plain = [str(one.get("id")) for one in listed if one.get("kind") == names.RENEW_GITHUB]
        renewals = await page.jobs.store.read(functools.partial(runs.renewals_of, plain)) if plain else {}
        drawn = control(page.name.partition(".")[0], answers, clock(), renewals)
        context = {"title": "Controller", "ceremony": "control", "control": drawn}
        context |= {"adding": request.query_params.get("add", "")}
        context |= {"revoke_note": REVOKE_NOTE, "approve_note": APPROVE_NOTE, "held_note": HELD_NOTE}
        context |= {"review_note": printer.said(REVIEW_NOTE, {"reviewed": REVIEWED})}
        context |= {"passkey_note": PASSKEY_NOTE, "restart_wait": RESTART_WAIT, "free_note": FREE_NOTE}
        context |= {"recovery_note": RECOVERY_NOTE, "hold_note": HOLD_NOTE.format(holder=drawn.holder)}
        context |= {"unheld_note": UNHELD_NOTE}
        return await render(request, "control.html", context, active="control")

    return [Route(PATH, shown, methods=["GET"])]
