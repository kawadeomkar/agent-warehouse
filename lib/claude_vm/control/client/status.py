"""aw status at a controller's client (§16.11): the controller's status operation (control/job/status_read.py's SHOWN)
asked once, starting no read, and what it answers drawn as aw status draws a report, each host's with how long ago it
was read; with --json, status/hosts.py's document with each host's and each row's AGE, through DEFAULTS, whose keys a
release never removes."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from types import MappingProxyType
from typing import IO, Any, Final, cast

from claude_vm.control.client import state, transport
from claude_vm.schema import printer
from claude_vm.schema.words import EXITS, STATUS_EXITS, Line

SHOWN: Final = "status"
SENT: Final = ("names", "host", "only", "json", "set")
AGE: Final = "age_seconds"
CONTROLLER: Final = "controller"
HOSTS: Final = "hosts"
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
KEYS: Final = (*DEFAULTS, HOSTS, CONTROLLER, AGE)
NONE: Final = (
    "error: the controller {controller} holds no status read yet: its read job reads every host on its schedule, and"
    " {command} shows the newest once one has"
)
UNHOSTED: Final = "error: the controller's newest status read holds no host {host}: {command} shows each host it reads"
UNREAD: Final = "error: the controller {controller} answered {command} in a form this aw does not read"
REFUSED: Final = "error: the controller refused {command}: {message}"
NOT_STATUS: Final = "not read: the controller sent a document of this host that is not status's report"
UNNAMED: Final = "no VM tagged {tag} is named {name}"
LISTS: Final = "{command} lists every VM this project created"
READ: Final = "read {ago}"
READING: Final = "read {ago} by the controller's status read, job {read_job}"
READINGS: Final = "read by the controller's status reads, the newest job {read_job}"
INTERRUPTED: Final = "{command}: interrupted"
UNKNOWN: Final = "{command}: {error}"

Connect = Callable[[state.Controller, Path], Any]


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
        named = {"controller": controller.controller, "address": controller.address, "why": lost.why}
        print(transport.UNREACHABLE.format(**named), file=err)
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
        print(printer.said(REFUSED, {"command": command, "message": answered.message}), file=err)
        return EXITS["refused"]
    except transport.Lost as lost:
        session.end()
        named = {"controller": controller.controller, "address": controller.address, "why": lost.why}
        print(transport.UNREACHABLE.format(**named), file=err)
        return STATUS_EXITS["failed"]
    session.close()
    return drawn(answer, values, controller.controller, out, err)


def drawn(answer: object, values: Mapping[str, object], controller: str, out: IO[str], err: IO[str]) -> int:
    """answer, what SHOWN answered, drawn on out as values ask (host, names, only, json), each string one line: its
    exit status."""
    from claude_vm.status import model

    command = Line("status", host_flag="")
    read = _read(answer)
    if read is None:
        print(printer.said(UNREAD, {"controller": controller, "command": command}), file=err)
        return STATUS_EXITS["failed"]
    now, job, hosts = read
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
    reports = {name: fitted(report(entry), now - at, sections, names) for name, (at, entry) in hosts.items()}
    _unnamed(reports, names)
    whole = adapted(reports, {name: now - at for name, (at, _) in hosts.items()}, controller, str(job or ""), now)
    if values.get("json") is True:
        out.write(json.dumps(whole, indent=4, sort_keys=True) + "\n")
    else:
        ages = {name: now - at for name, (at, _) in hosts.items()}
        out.write(text(reports, ages, controller, str(job or ""), _coloured(out)) + "\n")
    exit_code = whole["exit"]
    return exit_code if isinstance(exit_code, int) and exit_code in (0, 1, 2) else STATUS_EXITS["failed"]


def ago(seconds: float) -> str:
    """How long ago seconds back was, as status's report says a time past."""
    s = max(int(seconds), 0)
    if s >= 86400:
        return f"{s // 86400} d ago"
    if s >= 3600:
        return f"{s // 3600} h ago"
    if s >= 60:
        return f"{s // 60} m ago"
    return "just now"


def report(entry: Mapping[str, object]) -> dict[str, Any]:
    """A host's report as SHOWN sent it, each string one line of plain text and each key DEFAULTS names there; a
    document status cannot draw its one unread line."""
    from claude_vm.status import model
    from claude_vm.text import one_line
    from claude_vm.tui import status as status_view

    given = entry.get("report")
    if isinstance(given, Mapping):
        cleaned = model.status_clean(dict(given), model.LINE_LIMIT, model.LINE_LIMIT)
        if isinstance(given.get("title"), str):
            cleaned["title"] = "  ".join(one_line(part, model.LINE_LIMIT) for part in given["title"].split("  "))
        made = {**json.loads(json.dumps(dict(DEFAULTS))), **cleaned}
        try:
            shaped = _shaped(made)
            status_view.status_text(made, False, lines=_lines())
        except (KeyError, TypeError, ValueError, AttributeError, IndexError):
            shaped = False
        if shaped:
            return made
    item = {"level": "unread", "vm": "proxmox", "source": "status", "subject": "proxmox", "text": NOT_STATUS}
    said = {"exit": 2, "proxmox": {"unread": NOT_STATUS}, "attention": [{**item, "command": ""}]}
    return {**json.loads(json.dumps(dict(DEFAULTS))), **said, "counts": {"unread": 1, "problem": 0, "todo": 0}}


def fitted(made: dict[str, Any], age: float, sections: Sequence[str], names: Sequence[str]) -> dict[str, Any]:
    """made as values ask it: its sections those asked, its VMs and their items those named (where any is), its counts
    and exit counted again, and AGE on it and on each of its rows."""
    seconds = max(int(age), 0)
    if names:
        wanted = {_taken(name) for name in names}
        vms = {_taken(str(vm.get("name"))) for vm in made["vms"] if isinstance(vm, Mapping)}
        made["vms"] = [vm for vm in made["vms"] if _taken(str(vm.get("name"))) in wanted]
        made["attention"] = [item for item in made["attention"] if _kept(item, wanted, vms)]
        made["settings"] = {**made["settings"], "names": list(names)}
    made["sections"] = [section for section in sections if section in made["sections"]] or list(sections)
    _counted(made)
    for key in ROWS:
        made[key] = [{**row, AGE: seconds} if isinstance(row, Mapping) else row for row in made[key]]
    made[AGE] = seconds
    return made


def adapted(
    reports: Mapping[str, dict[str, Any]], ages: Mapping[str, float], controller: str, job: str, now: float
) -> dict[str, Any]:
    """The --json document: status/hosts.py's combined, every host's rows under hosts, each with its AGE; every key of
    KEYS there, DEFAULTS' where no host gave one; CONTROLLER naming the controller, its newest read job and its time;
    AGE the oldest host's."""
    from claude_vm.status import hosts

    current = {name: {"current": len(reports) == 1} for name in reports}
    whole = {**json.loads(json.dumps(dict(DEFAULTS))), **hosts.combined(reports, current, {})}
    for row in whole[HOSTS]:
        row[AGE] = max(int(ages[row["name"]]), 0)
    whole[CONTROLLER] = {"name": controller, "read_job": job, "now": now}
    whole[AGE] = max((row[AGE] for row in whole[HOSTS]), default=0)
    return whole


def text(
    reports: Mapping[str, dict[str, Any]], ages: Mapping[str, float], controller: str, job: str, color: bool
) -> str:
    """The report as aw status prints it at a computer: one host's alone, its title saying how long ago it was read;
    several, each its block under one title; then which read the controller's documents are."""
    from datetime import datetime

    from claude_vm.status import model
    from claude_vm.tui import status as status_view

    said = {"controller": controller, "read_job": job}
    if len(reports) == 1:
        [(name, made)] = reports.items()
        when = printer.said(READ, {"ago": ago(ages[name])})
        titled = {**made, "title": f"{made['title'] or 'agent-warehouse  ' + name} · {when}"}
        reading = printer.said(READING, {**said, "ago": ago(ages[name])})
        return status_view.status_text(titled, color, reading=reading, lines=_lines())
    vms = sum(len(made["vms"]) for made in reports.values())
    stamp = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z").strip()
    lines = [f"agent-warehouse  {stamp} · {model.plural(len(reports), 'host')} · {model.plural(vms, 'VM')}", ""]
    for name, made in reports.items():
        title = str(made["title"])
        rest = title.split(" · ", 1)[1] if " · " in title else ("not read" if made["proxmox"].get("unread") else "")
        when = printer.said(READ, {"ago": ago(ages[name])})
        titled = {**made, "title": " · ".join(part for part in (name, rest, when) if part)}
        lines += [status_view.status_text(titled, color, lines=_lines()), ""]
    lines.append(printer.said(READINGS, said))
    return "\n".join(lines)


def _read(answer: object) -> tuple[float, str | None, dict[str, tuple[float, Mapping[str, object]]]] | None:
    """answer's time, newest job and each host's (when it was read, its entry); None where it is not SHOWN's form."""
    if not isinstance(answer, Mapping):
        return None
    now, job, given = answer.get("now"), answer.get("read_job"), answer.get(HOSTS)
    if not isinstance(now, (int, float)) or not _number(now) or not isinstance(given, Mapping):
        return None
    if not (job is None or isinstance(job, str)):
        return None
    hosts: dict[str, tuple[float, Mapping[str, object]]] = {}
    for name, entry in sorted(given.items(), key=lambda pair: str(pair[0])):
        at = entry.get("read_at") if isinstance(entry, Mapping) else None
        if not isinstance(name, str) or not isinstance(entry, Mapping) or not isinstance(at, (int, float)):
            return None
        if not _number(at):
            return None
        hosts[_one(name)] = (float(at), entry)
    return float(now), None if job is None else _one(job), hosts


def _shaped(made: Mapping[str, object]) -> bool:
    """Whether made is of status's report's form: each key DEFAULTS names of its default's type, a number for a
    number, each row of ROWS an object and each item of the attention list one of status's levels."""
    from claude_vm.status import model

    for key, default in DEFAULTS.items():
        found = made[key]
        if _number(default) and not _number(found) or not _number(default) and type(found) is not type(default):
            return False
    rows = [row for key in ROWS for row in cast("list[object]", made[key])]
    if not all(isinstance(row, Mapping) for row in rows):
        return False
    return all(item.get("level") in model.LEVELS for item in cast("list[Mapping[str, object]]", made["attention"]))


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == value


def _one(value: str) -> str:
    from claude_vm.text import one_line

    return one_line(value, 64)


def _kept(item: object, wanted: set[str], vms: set[str]) -> bool:
    """Whether an item stays where names are asked: one of a VM named, or of no VM of the report's (a storage, the
    template, Proxmox)."""
    vm = _taken(str(item.get("vm"))) if isinstance(item, Mapping) else ""
    return vm in wanted or vm not in vms


def _taken(name: str) -> str:
    return name.lower().replace("_", "-")


def _counted(made: dict[str, Any]) -> None:
    """made's counts and exit, as status's model counts its items: unread 2, a problem 1, else 0."""
    from claude_vm.status import model

    counts = {level: sum(1 for item in made["attention"] if item["level"] == level) for level in model.LEVELS}
    made["counts"] = counts
    made["exit"] = 2 if counts["unread"] else 1 if counts["problem"] else 0


def _unnamed(reports: Mapping[str, dict[str, Any]], names: Sequence[str]) -> None:
    """Each name no host's report holds a VM of, said in the first report as status says it: unread."""
    if not names or not reports:
        return
    held = {_taken(str(vm.get("name"))) for made in reports.values() for vm in made["vms"] if isinstance(vm, Mapping)}
    first = next(iter(reports.values()))
    tag = str(first["settings"].get("tag") or "agent-warehouse")
    for name in names:
        if _taken(name) not in held:
            said = printer.said(UNNAMED, {"tag": tag, "name": name})
            way = printer.said(LISTS, {"command": Line("status", host_flag="")})
            item = {"level": "unread", "vm": name, "source": "status", "subject": name, "text": said, "command": way}
            first["attention"].append({**item, AGE: first[AGE]})
    _counted(first)


def _lines() -> dict[str, str]:
    """The commands status's report names, each as a client of the controller runs it: with no --host."""
    from claude_vm.cli import status_inputs

    return status_inputs.lines("")


def _coloured(out: IO[str]) -> bool:
    from claude_vm.status.engine import _color_on

    isatty = getattr(out, "isatty", None)
    return bool(callable(isatty) and isatty() and _color_on())
