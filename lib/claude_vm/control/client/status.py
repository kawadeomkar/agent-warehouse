"""aw status at a controller's client (§16.11): the controller's status operation (control/job/status_read.py's SHOWN)
asked once, starting no read, and what it answers drawn as aw status draws a report, each host's with how long ago it
was read and by which job; with --json, status/hosts.py's document with each host's and each row's AGE, through
DEFAULTS, whose keys a release never removes."""

from __future__ import annotations

import json
import math
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from types import MappingProxyType
from typing import IO, Any, Final, cast

from claude_vm.control.client import remote, state, transport
from claude_vm.schema import patterns, printer
from claude_vm.schema.words import EXITS, STATUS_EXITS, Line

SHOWN: Final = "status"
SENT: Final = ("names", "host", "only", "json", "set")
AGE: Final = "age_seconds"
JOB: Final = "read_job"
CONTROLLER: Final = "controller"
HOSTS: Final = "hosts"
FAILED: Final = "failed"
DEFAULTS: Final[Mapping[str, object]] = MappingProxyType(
    {
        "exit": 0,
        "read_at": "",
        "live": False,
        "fleet_pending": False,
        "sections": [],
        "title": "",
        "proxmox": {},
        "vms": [],
        "others": {},
        "storages": [],
        "capacity": [],
        "template": {},
        "goldens": {"count": 0, "building": []},
        "attention": [],
        "counts": {"unread": 0, "problem": 0, "todo": 0},
        "settings": {},
        "now": 0,
    }
)
ROWS: Final = ("vms", "storages", "capacity", "attention")
NONE: Final = (
    "error: the controller {controller} holds no status read yet: its read job reads every host on its schedule, and"
    " {command} shows the newest once one has"
)
NONE_READ: Final = "error: the controller's status read, job {read_job}, failed {ago} before it read any host: {logs}"
FAILED_HOST: Final = "the controller's newest status read, job {read_job}, failed {ago}: {words}"
FAILED_WORDS: Final = "its log says why"
UNHOSTED: Final = "error: the controller's newest status read holds no host {host}: {command} shows each host it reads"
UNREAD: Final = "error: the controller {controller} answered {command} in a form this aw does not read"
NOT_STATUS: Final = "not read: the controller sent a document of this host that is not status's report"
UNNAMED: Final = "no VM tagged {tag} is named {name}"
LISTS: Final = "{command} lists every VM this project created"
READ: Final = "read {ago}"
TRIED: Final = "tried {ago}"
BY: Final = "{when} by job {read_job}"
READING: Final = "{when} by the controller's status read, job {read_job}"
READINGS: Final = "read by the controller's status reads, the newest job {read_job}"
UNTAKEN_TODO: Final = "{machine} was handed over, but the controller has not taken it yet, so it keeps the person's key"
INTERRUPTED: Final = "{command}: interrupted"
UNKNOWN: Final = "{command}: {error}"

Connect = Callable[[state.Controller, Path], Any]
Host = tuple[float, str, Mapping[str, object]]
Failed = tuple[str, float, dict[str, Mapping[str, object]]]


def asked(
    controller: state.Controller,
    control_dir: Path,
    values: Mapping[str, object],
    *,
    connect: Connect | None = None,
    out: IO[str] | None = None,
    err: IO[str] | None = None,
) -> int:
    """aw status with values (the verb's, and --set as set) asked of controller and drawn on out, what is not the
    report on err: status's exit (STATUS_EXITS, or EXITS' refused)."""
    out, err = out or sys.stdout, err or sys.stderr
    command = Line("status", host_flag="")
    try:
        session = (connect or transport.connect)(controller, control_dir)
    except KeyboardInterrupt:
        print(printer.said(INTERRUPTED, {"command": command}), file=err)
        return STATUS_EXITS["cancelled"]
    except transport.Skewed as skewed:
        print(skewed, file=err)
        return STATUS_EXITS["failed"]
    except transport.Lost as lost:
        print(transport.unreachable(controller, lost.why), file=err)
        return STATUS_EXITS["failed"]
    sent = {name: values[name] for name in SENT if values.get(name)}
    try:
        answer = session.call(SHOWN, sent)
    except KeyboardInterrupt:
        session.end()
        print(printer.said(INTERRUPTED, {"command": command}), file=err)
        return STATUS_EXITS["cancelled"]
    except transport.Answered as answered:
        session.close()
        print(remote.refusal(answered, command, controller, session), file=err)
        return EXITS["refused"]
    except transport.Lost as lost:
        session.end()
        print(transport.unreachable(controller, lost.why), file=err)
        return STATUS_EXITS["failed"]
    session.close()
    return drawn(answer, values, controller.controller, out, err, _untaken(controller.folder))


def drawn(
    answer: object,
    values: Mapping[str, object],
    controller: str,
    out: IO[str],
    err: IO[str],
    untaken: Sequence[str] = (),
) -> int:
    """answer, what SHOWN answered, drawn on out as values ask (host, names, only, json), each string one line, with
    a line to do of each VM untaken names (handed over, not taken yet: card L43's finding 32): its exit status."""
    from claude_vm.status import hosts as many
    from claude_vm.status import model

    command = Line("status", host_flag="")
    read = _read(answer)
    if read is None:
        print(printer.said(UNREAD, {"controller": controller, "command": command}), file=err)
        return STATUS_EXITS["failed"]
    now, newest, hosts, failed = read
    if not hosts and failed is not None:
        job, ended, lines = failed
        hosts, newest, failed = {name: (ended, job, line) for name, line in lines.items()}, job, None
        if not hosts:
            logs = Line("logs", {remote.JOB: job}, host_flag="")
            said = {JOB: job, "ago": ago(now - ended), "logs": logs}
            print(printer.said(NONE_READ, said), file=err)
            return STATUS_EXITS["unread"]
    if not hosts:
        print(printer.said(NONE, {"controller": controller, "command": command}), file=err)
        return STATUS_EXITS["unread"]
    host = values.get("host")
    if isinstance(host, str) and host:
        if host not in hosts:
            print(printer.said(UNHOSTED, {"host": host, "command": command}), file=err)
            return EXITS["refused"]
        hosts = {host: hosts[host]}
    try:
        sections = model.status_sections(str(values.get("only") or ""))
    except ValueError as error:
        print(printer.said(UNKNOWN, {"command": command, "error": error}), file=err)
        return STATUS_EXITS["failed"]
    named = values.get("names")
    names = [str(name) for name in named] if isinstance(named, (list, tuple)) else []
    reports = {name: fitted(report(entry), sections, names) for name, (_, _, entry) in hosts.items()}
    if failed is not None:
        _failed(reports, failed, now)
    _unnamed(reports, names)
    _untaken_todo(reports, untaken)
    if len(reports) > 1:
        for made in reports.values():
            made["settings"].setdefault("names", [])
        many.reconcile(reports, [], None)
    for name, made in reports.items():
        _sorted(made)
        reports[name] = made if _drawable(made) else fitted(report({}), sections, names)
    ages = {name: max(now - at, 0.0) for name, (at, _, _) in hosts.items()}
    jobs = {name: job for name, (_, job, _) in hosts.items()}
    for name, made in reports.items():
        _aged(made, ages[name])
    whole = adapted(reports, ages, jobs, controller, newest, now, failed)
    if values.get("json") is True:
        out.write(json.dumps(whole, indent=4, sort_keys=True) + "\n")
    else:
        out.write(text(reports, ages, jobs, newest, _coloured(out)) + "\n")
    exit_code = whole["exit"]
    return exit_code if isinstance(exit_code, int) and exit_code in (0, 1, 2) else STATUS_EXITS["failed"]


def ago(seconds: float) -> str:
    """How long ago seconds back was, as status's report says a time past; a time to come is now."""
    from claude_vm.status import model

    return model.ago(max(seconds, 0))


def report(given: Mapping[str, object]) -> dict[str, Any]:
    """A host's report as SHOWN sent it, each string one line of plain text and each key DEFAULTS names there; a
    document not of status's report's form its one unread line."""
    from claude_vm.status import model
    from claude_vm.text import one_line

    if given and _shaped({**DEFAULTS, **given}):
        cleaned = model.status_clean(dict(given), model.LINE_LIMIT, model.LINE_LIMIT)
        title = given.get("title")
        if isinstance(title, str):
            cleaned["title"] = "  ".join(one_line(part, model.LINE_LIMIT) for part in title.split("  "))
        return {**json.loads(json.dumps(dict(DEFAULTS))), **cleaned}
    item = {"level": "unread", "vm": "proxmox", "source": "status", "subject": "proxmox", "text": NOT_STATUS}
    said = {"exit": 2, "proxmox": {"unread": NOT_STATUS}, "attention": [{**item, "command": ""}]}
    return {**json.loads(json.dumps(dict(DEFAULTS))), **said, "counts": {"unread": 1, "problem": 0, "todo": 0}}


def fitted(made: dict[str, Any], sections: Sequence[str], names: Sequence[str]) -> dict[str, Any]:
    """made as values ask it: its sections those asked, its VMs and their items those named (where any is), its
    title naming them as status's does, and its counts and exit counted again."""
    if names:
        wanted = {patterns.named_vm(name) for name in names}
        vms = {patterns.named_vm(str(vm.get("name"))) for vm in made["vms"]}
        made["vms"] = [vm for vm in made["vms"] if patterns.named_vm(str(vm.get("name"))) in wanted]
        made["attention"] = [item for item in made["attention"] if _kept(item, wanted, vms)]
        made["settings"] = {**made["settings"], "names": list(names)}
        parts = str(made["title"]).split(" · ")
        if len(parts) > 2 and not made["proxmox"].get("unread"):
            made["title"] = " · ".join([*parts[:-1], ", ".join(names)])
    made["sections"] = [section for section in sections if section in made["sections"]] or list(sections)
    _counted(made)
    return made


def adapted(
    reports: Mapping[str, dict[str, Any]],
    ages: Mapping[str, float],
    jobs: Mapping[str, str],
    controller: str,
    newest: str | None,
    now: float,
    failed: Failed | None,
) -> dict[str, Any]:
    """The --json document: status/hosts.py's combined, every host's rows under hosts, each with its AGE and JOB;
    DEFAULTS' keys where no host gave one; CONTROLLER naming the controller, its newest read job, a newer read that
    failed and its time; AGE the oldest host's."""
    from claude_vm.status import hosts

    current = {name: {"current": len(reports) == 1} for name in reports}
    whole = {**json.loads(json.dumps(dict(DEFAULTS))), **hosts.combined(reports, current, {})}
    for row in whole[HOSTS]:
        row[AGE], row[JOB] = int(ages[row["name"]]), jobs[row["name"]]
    when = None if failed is None else {JOB: failed[0], "ended_at": failed[1], AGE: int(max(now - failed[1], 0))}
    whole[CONTROLLER] = {"name": controller, JOB: newest or "", FAILED: when, "now": now}
    whole[AGE] = max((row[AGE] for row in whole[HOSTS]), default=0)
    return whole


def text(
    reports: Mapping[str, dict[str, Any]],
    ages: Mapping[str, float],
    jobs: Mapping[str, str],
    newest: str | None,
    color: bool,
) -> str:
    """The report as aw status prints it at a computer: one host's alone, its title saying how long ago it was read
    (or tried) and its last line by which job; several, each its block under one title, its own job said where it is
    not the newest; then which reads the controller's documents are."""
    from datetime import datetime

    from claude_vm.status import model
    from claude_vm.tui import status as status_view

    if len(reports) == 1:
        [(name, made)] = reports.items()
        when = _when(made, ages[name])
        titled = {**made, "title": f"{made['title'] or 'agent-warehouse  ' + name} · {when}"}
        reading = printer.said(READING, {"when": when, JOB: jobs[name]})
        return status_view.status_text(titled, color, reading=reading, lines=_lines())
    vms = sum(len(made["vms"]) for made in reports.values())
    stamp = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z").strip()
    lines = [f"agent-warehouse  {stamp} · {model.plural(len(reports), 'host')} · {model.plural(vms, 'VM')}", ""]
    for name, made in reports.items():
        title = str(made["title"])
        rest = title.split(" · ", 1)[1] if " · " in title else ("not read" if made["proxmox"].get("unread") else "")
        when = _when(made, ages[name])
        when = when if jobs[name] == newest else printer.said(BY, {"when": when, JOB: jobs[name]})
        titled = {**made, "title": " · ".join(part for part in (name, rest, when) if part)}
        lines += [status_view.status_text(titled, color, lines=_lines()), ""]
    lines.append(printer.said(READINGS, {JOB: newest or ""}))
    return "\n".join(lines)


def _when(made: Mapping[str, Any], age: float) -> str:
    return printer.said(TRIED if made["proxmox"].get("unread") else READ, {"ago": ago(age)})


def _read(answer: object) -> tuple[float, str | None, dict[str, Host], Failed | None] | None:
    """answer's time, newest job, each host's (when it was read, the job that read it, its report) and a newer read
    that failed (its job, its end, its hosts' lines); None where it is not SHOWN's form."""
    if not isinstance(answer, Mapping):
        return None
    now, job, given, failed = answer.get("now"), answer.get(JOB), answer.get(HOSTS), answer.get(FAILED)
    if not number(now) or not (job is None or isinstance(job, str)) or not isinstance(given, Mapping):
        return None
    hosts: dict[str, Host] = {}
    for name, entry in sorted(given.items(), key=lambda pair: str(pair[0])):
        if not isinstance(name, str) or not isinstance(entry, Mapping):
            return None
        at, by, made = entry.get("read_at"), entry.get(JOB, job), entry.get("report")
        if not number(at) or not isinstance(by, str) or not isinstance(made, Mapping):
            return None
        hosts[_one(name)] = (float(cast("float", at)), _one(by), made)
    said: Failed | None = None
    if failed is not None:
        if not isinstance(failed, Mapping):
            return None
        by, ended, lines = failed.get(JOB), failed.get("ended_at"), failed.get(HOSTS)
        if not isinstance(by, str) or not number(ended) or not isinstance(lines, Mapping):
            return None
        if not all(isinstance(name, str) and isinstance(line, Mapping) for name, line in lines.items()):
            return None
        said = (_one(by), float(cast("float", ended)), {_one(name): line for name, line in lines.items()})
    return float(cast("float", now)), None if job is None else _one(job), hosts, said


def _failed(reports: Mapping[str, dict[str, Any]], failed: Failed, now: float) -> None:
    """A newer read that failed, said in each host's report as an unread item: the job, when, and its words for the
    host (its unread line), else that its log says why."""
    job, ended, lines = failed
    logs = printer.said("{logs}", {"logs": Line("logs", {remote.JOB: job}, host_flag="")})
    for name, made in reports.items():
        line = report(lines[name]) if name in lines else {}
        words = line.get("proxmox", {}).get("unread") or FAILED_WORDS
        said = printer.said(FAILED_HOST, {JOB: job, "ago": ago(now - ended), "words": words})
        item = {"level": "unread", "vm": "proxmox", "source": "status", "subject": "proxmox", "text": said}
        item["command"] = logs
        made["attention"].append(item)


def _shaped(made: Mapping[str, object]) -> bool:
    """Whether made is of status's report's form: each key DEFAULTS names of its default's type, a number for a
    number, each row of ROWS an object, each VM named and each item of the attention list one of status's levels."""
    from claude_vm.status import model

    for key, default in DEFAULTS.items():
        found = made[key]
        if number(default) and not number(found) or not number(default) and type(found) is not type(default):
            return False
    rows = [row for key in ROWS for row in cast("list[object]", made[key])]
    if not all(isinstance(row, Mapping) for row in rows):
        return False
    if not all(isinstance(vm.get("name"), str) for vm in cast("list[Mapping[str, object]]", made["vms"])):
        return False
    return all(item.get("level") in model.LEVELS for item in cast("list[Mapping[str, object]]", made["attention"]))


def _drawable(made: dict[str, Any]) -> bool:
    """Whether made, as it will be drawn, draws and is written as JSON whole."""
    from claude_vm.tui import status as status_view

    try:
        status_view.status_text(made, False, lines=_lines())
        json.dumps(made, allow_nan=False)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError, OverflowError):
        return False
    return True


def number(value: object) -> bool:
    """Whether value is a finite number, a bool not one: what a report's time and count are read as."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _one(value: str) -> str:
    from claude_vm.text import one_line

    return one_line(value, 64)


def _kept(item: object, wanted: set[str], vms: set[str]) -> bool:
    """Whether an item stays where names are asked: one of a VM named, or of no VM of the report's (a storage, the
    template, Proxmox)."""
    vm = patterns.named_vm(str(item.get("vm"))) if isinstance(item, Mapping) else ""
    return vm in wanted or vm not in vms


def _counted(made: dict[str, Any]) -> None:
    """made's counts and exit, as status's model counts its items: unread 2, a problem 1, else 0."""
    from claude_vm.status import model

    counts = {level: sum(1 for item in made["attention"] if item["level"] == level) for level in model.LEVELS}
    made["counts"] = counts
    made["exit"] = 2 if counts["unread"] else 1 if counts["problem"] else 0


def _sorted(made: dict[str, Any]) -> None:
    """made's items in status's order, by level and then by its VMs' order, and counted again."""
    from claude_vm.status import model

    order = {level: index for index, level in enumerate(model.LEVELS)}
    vms = {vm.get("name"): index for index, vm in enumerate(made["vms"])}
    items: list[dict[str, Any]] = made["attention"]
    items.sort(key=lambda item: (order[item["level"]], vms.get(item["vm"], -1)))
    _counted(made)


def _aged(made: dict[str, Any], age: float) -> None:
    """AGE on made and on each of its rows."""
    seconds = int(age)
    for key in ROWS:
        made[key] = [{**row, AGE: seconds} for row in made[key]]
    made[AGE] = seconds


def _unnamed(reports: Mapping[str, dict[str, Any]], names: Sequence[str]) -> None:
    """Each name no host's report holds a VM of, said in the first report as status says it: unread."""
    if not names or not reports:
        return
    held = {patterns.named_vm(str(vm.get("name"))) for made in reports.values() for vm in made["vms"]}
    first = next(iter(reports.values()))
    tag = str(first["settings"].get("tag") or "agent-warehouse")
    for name in names:
        if patterns.named_vm(name) not in held:
            said = printer.said(UNNAMED, {"tag": tag, "name": name})
            way = printer.said(LISTS, {"command": Line("status", host_flag="")})
            item = {"level": "unread", "vm": name, "source": "status", "subject": name, "text": said, "command": way}
            first["attention"].append(item)


def _untaken(folder: Path) -> tuple[str, ...]:
    """The VMs this computer's bootstrap record in folder keeps handed and not taken (client/taken.py's untaken); none
    where that record is not control's, which control's own runs refuse."""
    from claude_vm.control import bootstrap
    from claude_vm.control.client import taken

    try:
        return taken.untaken(folder)
    except bootstrap.Refused:
        return ()


def _untaken_todo(reports: Mapping[str, dict[str, Any]], untaken: Sequence[str]) -> None:
    """Each VM of untaken said in the first report as a line to do, with the take's command (UNTAKEN_TODO)."""
    if not untaken or not reports:
        return
    first = next(iter(reports.values()))
    take = printer.said("{take}", {"take": Line("control", {"word": "take"}, host_flag="")})
    for machine in untaken:
        name = machine.partition(" (")[0]
        said = UNTAKEN_TODO.format(machine=machine)
        first["attention"].append(
            {"level": "todo", "vm": name, "source": "status", "subject": name, "text": said, "command": take}
        )


def _lines() -> dict[str, str]:
    """The commands status's report names, each as a client of the controller runs it: with no --host."""
    from claude_vm.cli import status_inputs

    return status_inputs.lines("")


def _coloured(out: IO[str]) -> bool:
    from claude_vm.status.engine import color_on

    isatty = getattr(out, "isatty", None)
    return bool(callable(isatty) and isatty() and color_on())
