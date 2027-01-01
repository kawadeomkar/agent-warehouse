"""deploy's handler (cards G3, E13, G4, G8, G9, G10, J7, J9; §16.4): a bare deploy walks the whole chain, template,
provision, configure, sign-ins, editor and finish; each `--only` value runs its one link; `--tags` beside names is
`--only configure`; `--check` is dry_run.py's (G20), a listed machine's an adoption's (`checking`); a listed machine is
decided at its start (`adopting`). Exits 0 where every machine came through, 2 (EXITS' failed) where one failed or a
sign-in's after-work did, 3 where a marker refused a listed machine, 1 for a refusal before anything, 130 cancelled."""

from __future__ import annotations

import dataclasses
import os
import sys
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Protocol

from ..fleet import hosts, overrides, paths, sealed
from ..guest import keys, marker
from ..hosts import model
from ..runs.stages import DEPLOY, Declared
from ..schema import switches
from ..schema.printer import line, said
from ..schema.words import EXITS, PLACEHOLDER, Line
from ..ssh import hostkeys, runner
from ..status.lines import listed_unnamed
from ..text import one_line
from . import (
    adoption,
    aliases,
    claims,
    code,
    configure,
    create,
    dry_run,
    fleet,
    fleet_keys,
    golden,
    login,
    report,
    routes,
    runlocks,
    template,
)

if TYPE_CHECKING:
    from ..runs import job as jobs
    from ..runs.attached import Context

PROGRAM_ROOT = Path(__file__).resolve().parents[3]
STAGE = "provision"
ALIASES = "ssh-config"
BUILT = (STAGE, template.STAGE, configure.STAGE, ALIASES)
FINISH = "finish"
GOLDEN = "golden"
DECLARED = {template.STAGE: template.DECLARED, configure.STAGE: configure.DECLARED, ALIASES: aliases.DECLARED}
CHAIN = Declared(
    "deploy",
    (
        *template.DECLARED.stages,
        *create.DECLARED.stages,
        *configure.DECLARED.stages,
        *(stage for stage in DEPLOY.stages if stage.key in (login.STAGE, code.STAGE, FINISH, GOLDEN)),
    ),
)
LINKS: dict[str | None, tuple[str, ...]] = {
    None: (template.STAGE, STAGE, configure.STAGE, login.STAGE, code.STAGE, FINISH, GOLDEN),
    template.STAGE: (template.STAGE,),
    STAGE: (STAGE,),
    configure.STAGE: (configure.STAGE,),
    ALIASES: (aliases.STAGE,),
}
WAITS = "opens a page in your browser, and the run waits for you there."
FLEET_WINDOWS = "{editor} opens one VM at a time, so this deploy for {count} VMs opened none."
OPENS = "{name}: {line} opens it in {editor}."
AT_COMPUTER = "{name}: {line} at your computer opens it in {editor}; the controller opens no editor."
SIGN_INS = "claude"
UNBUILT = "No golden template is built: {why}"
UNTENDED = "The golden templates could not be looked after, which changes none of this deploy's VMs: {why}"
SKIPPED = "The sign-ins were skipped, since {why}; to sign in later: {line}"
NOTHING_TO_CREATE = "{name}: nothing to create: it is a machine machines.yml lists."
ADOPT = (
    "{name} carries no marker, so it is not adopted into this fleet. Adopting it writes {path} on it, and its configure"
    " then changes, under its profile:\n{changes}\nNothing else of it is changed, and nothing is removed.\n{key}Adopt"
    " {name} into this fleet? [y/N]"
)
YES = ("y", "yes")
NO = "n"
TAKE = (
    "{held}\n{takes} Taking it writes {path} on it with this fleet's ID and controller {controller}, and its"
    " configure then changes, under its profile:\n{changes}\nNothing else of it is changed, and nothing else is"
    " removed.\n{key}Type {name} to take it, or press Enter to leave it"
)
TAKES = {
    adoption.State.OTHER: "A machine is in one fleet at a time: taking it takes it from fleet {fleet}, whose runs"
    " refuse {name} from then on, but for its name typed at a terminal or a run with --adopt, either of which takes it"
    " back.",
    adoption.State.CONTROLLER: "Taking it takes it from that control VM, which refuses {name} from then on.",
    adoption.State.UNREADABLE: "Taking it replaces what stands at its marker's name.",
}
ADOPTED = adoption.Outcome.ADOPT
OFFER = (
    "{name}'s marker named a control VM, and its account holds {count} key line(s) of the key(s) of a control VM this"
    " fleet does not name, each a login to it with sudo; a y takes out every line of those keys, these:\n{lines}\nTake"
    " them out of every file its sshd reads for the account? [y/N]"
)
LINES_KEPT = (
    "{name}: kept the key line(s) of control VM {controllers}, which still log in to it with sudo: {line} takes one out"
    " by its fingerprint."
)
LINES_TAKEN = "{name}: the key line(s) of control VM {controllers} taken out ({taken})."
LINES_LEFT = (
    "{name}: the key line(s) of control VM {controllers} were not taken out ({why}), so they still log in to it with"
    " sudo: {line} takes one out by its fingerprint."
)
LINES_UNREAD = (
    "{name}: its key lines could not be read ({why}), so a line of the control VM its marker named may still log in to"
    " it with sudo: {line} takes one out by its fingerprint."
)
NOT_REACHED = "{name}: not reached, so nothing was changed on it: {why}"
NO_ACCOUNT = (
    "{name}: machines.yml opts it in to the automation account aw-auto, which could not be made whole, so nothing else"
    " was changed on it: {why}"
)
MADE_ACCOUNT = (
    "{name}: the automation account aw-auto was made through {user}'s sudo, root with no password and opened by the"
    " keys vm_ssh_public_keys lists{alone}; the run's acts on {name} go through it from now on."
)
ALONE = " alone"
OUTSIDE = (
    " and by any key in the {left} file(s) its sshd also reads keys from for aw-auto outside its home, which"
    " agent-warehouse leaves as they are"
)
KEYS_OUTSIDE = "{name}: the automation account aw-auto is opened by the keys vm_ssh_public_keys lists{outside}."
NOT_CREATED = (
    "{names}: already there, and set {words} is for a VM the run creates alone: on any other it would leave its"
    " Tailscale unmanaged from then on, so that is the user's to change. Nothing was changed"
)
NOT_WRITTEN = (
    "{name}: its marker could not be written, so it was not taken into this fleet and nothing was changed on it: {why}"
)
NOT_WRITTEN_MADE = (
    "{name}: its marker could not be written, so it was not taken into this fleet; only the automation account aw-auto"
    " was made whole on it, root with no password, and {line} removes it: {why}"
)
STALE = "{name}: its marker changed while the question was asked, so the answer takes nothing; it is decided again."
WHOLE_FIRST = (
    "{name}: --tags configures only the parts it names, and a machine's first configure in this fleet is whole, so it"
    " was not taken into this fleet and nothing was changed on it. {line} adopts it and configures it whole; --tags"
    " then configures a part of it again."
)
UNFINISHED = (
    "{name}: --tags configures only the parts it names, and no whole configure of it has yet succeeded in this fleet,"
    " so nothing was changed on it. {line} configures it whole; --tags then configures a part of it again."
)
MARKED_AT_THE_COMPUTER = (
    "{name}: this run would write its marker, which at a fleet with a controller the person's computer alone writes,"
    " so nothing was changed on it. A deploy of it at your computer adopts it and hands it over in one command."
)
CHECK_UNFINISHED = (
    "{name}: the run checked would be refused (3), changing nothing on it: --tags configures only the parts it names,"
    " and no whole configure of it has yet succeeded in this fleet. {line} configures it whole."
)
KEY = (
    "Its SSH host key, as it answered this run, is {kind} {fingerprint}{own}. A yes files that key under {identity} in"
    " {path}, and every later connection to it is checked against it.\n"
)
OWN_SAME = ", the key your own {path} holds for {address}"
OWN_OTHER = (
    ", and your own {path} holds another key of that type for {address}, {fingerprints}: compare both with what the"
    " machine itself says of its key before you answer"
)
OWN_ELSE = (
    ", and your own {path} holds for {address} a key of another type alone, {kinds}, which this run was not offered"
)
KEY_ONLY = "{name}: no SSH host key of it is filed here.\n{key}File this key for {name} and go on? [y/N]"
REKEY = (
    "{name}: its SSH host key is not the one kept for it: {path} holds {old} under {identity}, and the key it answered"
    " this run with is {kind} {fingerprint}{own}. A machine's key changes when it is installed again, or when something"
    " else answers at its address: compare the new key with what the machine itself says of it before you answer. A yes"
    " puts it in place of the old in {path} and in the fleet's vault, and every later connection to it is checked"
    " against it.\nReplace the SSH host key of {name} and go on? [y/N]"
)
REKEY_LEFT = "{name}: its SSH host key was not replaced, so nothing was changed on it, and the key kept for it stays."
NOT_REPLACED = "{name}: its SSH host key was not replaced, so nothing was changed on it: {why}"
KEY_LEFT = "{name}: its SSH host key was not filed, so nothing was changed on it."
NOT_FILED = "{name}: its SSH host key was not filed, so nothing was changed on it: {why}"
UNKEYED = (
    "{name}: no SSH host key of it is filed here, and this run files none, since it asks nobody to check the key's"
    " fingerprint: nothing was sent to it. Run {line} at a terminal, which shows the fingerprint and files the key on"
    " your y."
)
UNOWNED = (
    "this control VM's copy of the fleet's record does not name it as the fleet's controller, or it holds no ID of its"
    " own, so its job decides nothing of any listed machine, and nothing was changed on one. At a computer of the"
    " fleet, {control} hands the fleet over to it again."
)
UNKEYED_AT_CONTROLLER = (
    "{name}: this control VM's key holder files no SSH host key of it, which its hand-over from a computer of the fleet"
    " files: nothing was sent to it. At a computer of the fleet, {line} hands it over, or {control} again where"
    " control's hand-over left it."
)
CHANGED = (
    "{name}: not reached, so nothing was changed on it: {said}. A shared connection to it made before its key changed"
    " hides the change from every run until that connection ends."
)
BASE_REFUSED = "{why}. Nothing was changed on it."
CHECK_ASKS = (
    "{name}: check mode asks nothing, and files and writes nothing, here or on it; {deploy} at a terminal would ask:\n"
    "{question}"
)
CHECK_ASKS_NOTHING = (
    "{name}: adopted into this fleet, so {deploy} asks nothing of it and configures it; check mode reads no further of"
    " a listed machine"
)
CHECK_ADOPTS = (
    '{name}: {deploy} adopts it unasked: it writes this fleet\'s marker on it, says "{taken}" and configures it; check'
    " mode writes none and reads no further of a listed machine"
)
CHECK_VAULT = "{name}: the fleet's vault keeps the host key it answered with, which {deploy} files here unasked."
CHECK_VAULT_TYPE = (
    "{name}: the fleet's vault keeps a host key of it of another type, {kept}, which {deploy} files here unasked and"
    " holds the connection to; this check was answered with its {kind} key, so it compared none."
)
CHECK_VAULT_OTHER = (
    "{name}: it answered with the SSH host key {kind} {fingerprint}, and the fleet's vault keeps another for it,"
    " {kept}: {deploy} at a terminal shows both and asks before it puts the new one in place of the old"
)
KEPT_NO_WINDOW = (
    "{name} keeps deploy_code switched off, as a deploy switched it off for it, so this deploy opened no window and"
    " carried nothing for the project: {code} opens it there."
)
STOPPED_NO_WINDOW = (
    "{name} is stopped and keeps deploy_code switched off, as a deploy switched it off for it, so this deploy opened no"
    " window and carried nothing for the project: {start} starts it, and then {code} opens it there."
)
NO_WINDOW = (
    "error: --project is the folder the editor's window opens at the end of the deploy, and deploy_code is false, so"
    " this deploy opens none. Leave --project out, or open the folder afterwards with {code}."
)


@dataclasses.dataclass(frozen=True)
class Asked:
    """What a deploy asks, read before its run: the stage (None: the chain), the VMs chosen, provision's and
    configure's plans, whether a person is at the terminal or the agents' server says one is at the screen, --take-over,
    the settings --set gave by name, --check, --project's folder for the window, the folder a repository sync carries
    from and its word (cli/started.py's source), the chosen machines.yml lists, --adopt, an agent's run, whether the
    run may write a machine's marker (false for a controller's job, §16.11), and what its start decided of them."""

    stage: str | None
    chosen: tuple[str, ...]
    plan: create.Plan
    configuring: configure.Plan
    terminal: bool = False
    attended: bool = False
    take_over: bool = False
    given: tuple[str, ...] = ()
    check: bool = False
    project: str = ""
    source: tuple[str, str] | None = None
    machines: tuple[str, ...] = ()
    adopt: bool = False
    agent: bool = False
    marking: bool = True
    decided: adoption.Decided | None = None
    handing: Handing | None = None


class Handing(Protocol):
    """At a client (card L44b, §16.11), a listed machine's adopt by its controller: seen before its question (the
    sentence that stops it, or ""), then handed in place of the marker's write (its exit status, J6's); the run
    configures nothing, which is the controller's, and tells it the names it did not stop on (going); finished, the
    run's exit status once its walk has ended, inside the run (card L44d)."""

    def going(self, names: tuple[str, ...]) -> None: ...

    async def finished(self, ctx: Context, status: int) -> int: ...

    async def seen(self, target: fleet.Target, at: runner.Target, key: hostkeys.Key | None) -> str: ...

    async def handed(
        self,
        ctx: Context,
        host: fleet.Host,
        target: fleet.Target,
        at: runner.Target,
        read: marker.Absent | marker.Fields | marker.Unreadable,
        decision: adoption.PartyDecision,
    ) -> int: ...


# §16.11
Opening = Callable[
    ["Context", paths.Home, hosts.Reached, Sequence[str], Mapping[str, str]], Awaitable["fleet.Host | None"]
]


def _refused(sentence: str) -> int:
    print(sentence, file=sys.stderr)
    return EXITS["refused"]


def stage_of(values: Mapping[str, object]) -> str | None:
    """The stage a deploy runs: --only's value, else configure where --tags is given beside VM names (help's
    tags_beside_names) or --check names none, else None, the whole chain."""
    only = values.get("only") or None
    if only is None and (values.get("tags") if values.get("names") else values.get("check")):
        return configure.STAGE
    return only if isinstance(only, str) else None


def refusal(values: Mapping[str, object]) -> str | None:
    """The sentence that refuses --remove-key outside a configure; None where nothing is refused."""
    only = stage_of(values)
    if values.get("remove_key") not in (None, "") and only != configure.STAGE:
        return said(
            "error: --remove-key takes a key off each machine's account in a configure alone: {configure}",
            {"configure": Line("deploy", {"only": configure.STAGE}, host_flag="")},
        )
    return None


def unnamed(stage: str | None, parts: Sequence[str], repos: Sequence[str], settings: Mapping[str, Any]) -> str | None:
    """The sentence that refuses, before anything is made, a list of repositories to clone while github_username names
    no GitHub account: --repos, or github_projects where the run configures its part; None where nothing is refused. The
    clones step refuses the same again on each VM, its own list among them."""
    user = settings.get("github_username")
    if user is None or user.value:
        return None
    if repos:
        return f"error: {listed_unnamed('--repos')}."
    listed = settings.get("github_projects")
    if stage in (None, configure.STAGE) and "github_projects" in parts and listed is not None and listed.value:
        return f"error: {listed_unnamed('github_projects')}."
    return None


def inputs(values: Mapping[str, object], chosen: Sequence[str]) -> dict[str, object]:
    """What the run's record keeps of its inputs: the VMs chosen, for a run that may create one alone, since the agents'
    server's cap counts them (§16.3)."""
    creates = values.get("check") is not True and stage_of(values) in (None, STAGE)
    return {"names": list(chosen)} if creates else {}


def signing(settings: Mapping[str, object], asked: Asked) -> bool:
    """Whether the chain runs the sign-in queue: deploy_sign_in on, and a person to answer it, at the terminal or
    attended (§16.4)."""
    return settings.get("deploy_sign_in") is True and (asked.terminal or asked.attended)


PAGES = ("Claude", "GitHub", "Tailscale")


def pages(settings: Mapping[str, object], secrets: Mapping[str, object]) -> tuple[str, ...]:
    """The sign-ins that open a page in the browser, by a machine's settings and the vault's secrets it is handed
    alone, in their order: Claude's with no API key, GitHub's device flow, Tailscale's web login (§16.4)."""
    github = settings.get("github_auth_method") == "web" or (
        settings.get("github_auth_method") == "auto" and "github_token" not in secrets
    )
    tailscale = settings.get("tailscale_auth_method") == "web" or (
        settings.get("tailscale_auth_method") == "auto" and "tailscale_auth_key" not in secrets
    )
    return tuple(
        name
        for name, opens in (
            ("Claude", "anthropic_api_key" not in secrets),
            ("GitHub", settings.get("github_auth") is True and github),
            ("Tailscale", settings.get("vpn") == "tailscale" and tailscale),
        )
        if opens
    )


def _own_pages(host: fleet.Host, target: fleet.Target) -> tuple[str, ...]:
    """The pages a listed machine's sign-ins open, by its own settings (configure.listed_settings) and the secrets it is
    handed (configure.own_secrets), which hold no Tailscale key (§16.4)."""
    values = {name: value.value for name, value in configure.listed_settings(host, target).items()}
    return pages(values, configure.own_secrets(host, target))


def _listed(words: Sequence[str]) -> str:
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


def opening(
    names: Sequence[str],
    settings: Mapping[str, object],
    secrets: Mapping[str, object],
    sign_in: bool,
    project: str = "",
    machines: Mapping[str, Sequence[str]] = MappingProxyType({}),
    controller: bool = False,
) -> str:
    """What the chain says once its template is settled, before the minutes of configuring (§16.4): the VMs, the listed
    machines it configures alone (machines, each with the pages its own settings open), the sign-ins that open a page
    where it signs in, the editor where it opens one VM (at a controller, the line that opens it at the person's
    computer), on project where one is given, and that it waits there."""
    found = {*(pages(settings, secrets) if names else ()), *(name for each in machines.values() for name in each)}
    asked = tuple(name for name in PAGES if name in found) if sign_in else ()
    doing = [f"provisioning and configuring {_listed(names)}"] if names else []
    doing += [f"configuring {_listed(list(machines))}"] if machines else []
    text = f"Then {' and '.join(doing)}, which takes several minutes"
    if asked:
        text += f", then signing in to {_listed(asked)}"
    editor = code.EDITORS.get(str(settings.get("editor") or ""), {}).get("name")
    if settings.get("deploy_code") is True and len(names) == 1 and not machines and editor and controller:
        text += f", and naming the line that opens {names[0]} in {editor} at your computer"
    elif settings.get("deploy_code") is True and len(names) == 1 and not machines and editor:
        text += f", and opening {f'{project} on ' if project else ''}{names[0]} in {editor}"
    if not asked:
        return f"{text}."
    each = "Each sign-in" if len(asked) * (len(names) + len(machines)) > 1 else "The sign-in"
    return f"{text}. {each} {WAITS}"


def _leaves(group: BaseExceptionGroup) -> list[BaseException]:
    found: list[BaseException] = []
    for each in group.exceptions:
        found.extend(_leaves(each) if isinstance(each, BaseExceptionGroup) else [each])
    return found


async def _template(ctx: Context, host: fleet.Host, terminal: bool) -> int:
    """The base template made what a VM may be cloned from: `deploy --only template`, and the chain's first link."""
    settings = {name: value.value for name, value in host.values.items()}
    try:
        await template.ensure(ctx, host, settings, terminal=terminal)
    except template.Failed as error:
        print(f"error: {one_line(str(error), None)}", file=sys.stderr)
        return EXITS["failed"]
    except template.Refused as error:
        return _refused(f"error: {one_line(str(error), None)}")
    return EXITS["done"]


def _windows(ctx: Context, host: fleet.Host, ready: Sequence[configure.Configured], editor: str, count: int) -> None:
    """Each VM's code line, where a deploy of count VMs opens no window."""
    report.say(ctx, None, code.MATTER, FLEET_WINDOWS.format(editor=editor, count=count), "")
    for each in ready:
        opens = Line("code", {"name": each.name}, host_flag=host.host_flag)
        left = line(opens.verb, opens.values, refused=False, host_flag=opens.host_flag)
        text = said(OPENS, {"name": each.name, "line": opens, "editor": editor})
        report.say(ctx, each.identity, code.MATTER, text, left)


def _at_computer(ctx: Context, host: fleet.Host, ready: Sequence[configure.Configured], editor: str) -> None:
    """Each VM's code line for the person's computer, where the run is a controller's job, which opens no window: it
    holds the fleet key alone, never vm_user's (card L21a, found live at L43's sitting)."""
    for each in ready:
        opens = Line("code", {"name": each.name}, host_flag=host.host_flag)
        left = line(opens.verb, opens.values, refused=False, host_flag=opens.host_flag)
        text = said(AT_COMPUTER, {"name": each.name, "line": opens, "editor": editor})
        report.say(ctx, each.identity, code.MATTER, text, left)


def _kept_shut(ctx: Context, host: fleet.Host, name: str, project: str, ready: Sequence[configure.Configured]) -> None:
    """What a run given project says of name, a VM whose record keeps the window off: code's line, or, where the run
    left it stopped (not in ready), which code refuses, the line that starts it first."""
    key = next((each.identity for each in ready if each.name == name), None)
    opens = Line("code", {"name": name, "project": project}, host_flag=host.host_flag)
    start = Line("deploy", {"names": [name], "start": True}, host_flag=host.host_flag)
    text, first = (STOPPED_NO_WINDOW, start) if key is None else (KEPT_NO_WINDOW, opens)
    left = line(first.verb, first.values, refused=False, host_flag=first.host_flag)
    report.say(ctx, key, code.MATTER, said(text, {"name": name, "code": opens, "start": start}), left)


async def _signed_in(
    ctx: Context, host: fleet.Host, route: routes.Route, ready: Sequence[configure.Configured], asked: Asked
) -> dict[str, list[str]]:
    """The sign-in queue over the VMs and listed machines ready, inside deploy: the work after a sign-in that failed, by
    key. A fleet that refuses the read skips the sign-ins, said with the login line, the VMs' with the host's flag and
    each listed machine's with none, under its own key, and the deploy goes on (§16.4)."""
    import asyncio

    names = [each.name for each in ready]
    try:
        requested = await asyncio.to_thread(fleet.requested, host, tuple(names), change=True)
        targets = adoption.kept(asked.decided, requested.targets)
    except fleet.Refused as refused:
        why = getattr(refused, "sentence", None) or str(refused)
        listed = {name.lower() for name in asked.machines}
        vms = [each.name for each in ready if each.name.lower() not in listed]
        later = [(None, Line("login", {"names": vms}, host_flag=host.host_flag))] if vms else []
        mine = [each for each in ready if each.name.lower() in listed]
        later += [(each.identity, Line("login", {"names": [each.name]}, host_flag="")) for each in mine]
        for key, again in later:
            left = line(again.verb, again.values, refused=False, host_flag=again.host_flag)
            report.say(ctx, key, SIGN_INS, said(SKIPPED, {"why": why, "line": again}), left)
        return {}
    for target in targets:
        ctx.emit("stage", target.identity, login.STAGE, name=target.name)
    signing_in = await login.queue(
        ctx, host, route, targets, None, answers=True, attended=asked.attended, in_deploy=True, agent=asked.agent
    )
    return signing_in.raised()


class Kept:
    """What each machine's last end said, by the key its events name it by: what the chain's finish ends a VM with
    again where a later link took that end back (§16.4). A listener of the job's (runs/job.py)."""

    def __init__(self) -> None:
        self.said: dict[str, str] = {}

    def __call__(self, event: jobs.Event) -> None:
        if event.kind == "end" and event.machine is not None:
            self.said[event.machine] = event.text


def declared(
    stage: str | None, images: bool, plan: configure.Plan, *, check: bool = False, controller: bool = False
) -> Declared:
    """What a run of the stage declares: the chain's golden template only where golden images are on (images), the
    editor's stage never at a controller (controller, which opens no window), and configure's steps those its plan may
    run (configure.declared, a dry run's where check)."""
    configuring = configure.declared(plan, check=check)
    if stage == configure.STAGE:
        return configuring
    if stage is not None:
        return DECLARED.get(stage, create.DECLARED)
    stages = (configuring.stages[0] if each.key == configure.STAGE else each for each in CHAIN.stages)
    kept = (each for each in stages if (images or each.key != GOLDEN) and not (controller and each.key == code.STAGE))
    return Declared(CHAIN.title, tuple(kept))


async def _golden(ctx: Context, host: fleet.Host, route: routes.Route, choices: Sequence[golden.Choice]) -> None:
    """The chain's last link (§16.4): the golden template choices want built, then what the fleet's images left by age
    deleted, on or off. Its failure or a Ctrl-C is an event and a line, never a raise."""
    import asyncio

    lines: list[str] = []
    begun, outcome = False, "skipped"
    try:
        want = golden.wanted(choices)
        if want is None:
            lines += (await asyncio.to_thread(golden.leftovers, host, "")).said
        elif route.stopped:
            lines.append(UNBUILT.format(why=route.stopped))
        else:
            ctx.emit("stage", None, GOLDEN)
            begun = True
            built = await golden.build(ctx, host, route, want, keys=host.keys)
            lines.append(" ".join(each if each.endswith(".") else f"{each}." for each in built.said))
            outcome = "done" if built.made is not None else "skipped"
        if not ctx.stopping.is_set():
            lines += (await asyncio.to_thread(golden.collect, host)).said
    except asyncio.CancelledError:
        lines.append(golden.STOPPED)
    except Exception as error:
        lines.append(UNTENDED.format(why=one_line(fleet.sentence(error), 300)))
    if begun:
        ctx.emit("stage", None, GOLDEN, outcome=outcome)
    for text in lines:
        report.say(ctx, None, "vm", text, "")


async def chain(ctx: Context, host: fleet.Host, asked: Asked, route: routes.Route | None = None) -> int:
    """A bare deploy's links in order (LINKS[None]), each VM going on only where the link before it went well, and each
    listed machine the run's start kept (asked.decided) configured with nothing to create; the exit status (§16.4).
    route: the run's, where its start settled it."""
    import asyncio

    found = await asyncio.to_thread(fleet.requested, host, asked.chosen, create=True, change=True, addresses=False)
    machines = [target for target in adoption.kept(asked.decided, found.targets) if target.kind == fleet.MACHINE]
    adopted = [target.name for target in machines]
    vms = [name for name in asked.chosen if name.lower() not in {each.lower() for each in asked.machines}]
    route = route if route is not None else await routes.settle(ctx, host, vms=bool(vms))
    if vms:
        status = await _template(ctx, host, asked.terminal)
        if status != EXITS["done"]:
            return status
    records = {target.name: target.record for target in found.targets if target.kind != fleet.MACHINE}

    def kept_by(name: str) -> tuple[str, ...]:
        return configure.kept_off(records.get(name))

    def own_of(name: str) -> dict[str, object]:
        """The VM's settings, with what its record keeps switched off (configure.vm_settings)."""
        return {key: value.value for key, value in configure.vm_settings(host.values, kept_by(name)).items()}

    def on(name: str, setting: str) -> bool:
        return own_of(name).get(setting) is True

    settings = own_of(vms[0]) if len(vms) == 1 else {name: value.value for name, value in host.values.items()}
    sign_in = signing({name: value.value for name, value in host.values.items()}, asked)
    kept = Kept()
    ctx.job.listen(kept)
    own = {each.name: _own_pages(host, each) if sign_in else () for each in machines}
    at = controlled(host) is not None
    told = sign_in and (len(vms) != 1 or bool(machines) or on(vms[0], "deploy_sign_in"))
    said_first = opening(vms, settings, host.secrets, told, asked.project, machines=own, controller=at)
    report.say(ctx, None, "vm", said_first, "")
    choices: list[golden.Choice] = []
    made = await create.provisioned(ctx, host, vms, asked.plan, route=route, choices=choices) if vms else {}
    for name in adopted:
        report.say(ctx, None, "vm", NOTHING_TO_CREATE.format(name=name), "")
    going = [name for name, ended in made.items() if ended == create.PROVISIONED] + adopted
    configured: tuple[configure.Configured, ...] = ()
    if going and not ctx.cancelled.is_set():
        plan = dataclasses.replace(asked.configuring, follows=sign_in, decided=asked.decided)
        configured = await configure.configure(ctx, host, going, plan, route=route)
    ready = [each for each in configured if each.outcome == "succeeded" and each.name not in adopted]
    late = {each.identity: [each.late] for each in configured if each.late and each.ok}
    signs = [each for each in configured if each.outcome == "succeeded" and on(each.name, "deploy_sign_in")]
    if sign_in and signs and not ctx.cancelled.is_set():
        for key, sentences in (await _signed_in(ctx, host, route, signs, asked)).items():
            late.setdefault(key, []).extend(sentences)
    if ctx.cancelled.is_set():
        return EXITS["cancelled"]
    editor = code.EDITORS.get(str(settings.get("editor") or ""), {}).get("name")
    opened = [name for name, ended in made.items() if ended != create.FAILED and name not in going]
    opened += [each.name for each in configured if each.ok and each.name not in adopted]
    windows = [each for each in ready if on(each.name, "deploy_code")]
    if asked.project and len(asked.chosen) == 1 and opened and settings.get("deploy_code") is not True:
        _kept_shut(ctx, host, opened[0], asked.project, ready)
    elif at:
        _at_computer(ctx, host, windows, str(editor or "your editor"))
    elif settings.get("deploy_code") is True and len(asked.chosen) == 1 and opened:
        window = code.Asked(
            name=opened[0],
            project=asked.project,
            take_over=asked.take_over,
            given=asked.given,
            source=asked.source,
            agent=asked.agent,
        )
        await code.window(ctx, host, window, in_deploy=True, route=route)
    elif len(asked.chosen) > 1 and windows and editor:
        _windows(ctx, host, windows, str(editor), len(asked.chosen))
    for key in dict.fromkeys([*late, *ctx.job.unended()]):
        ctx.emit("stage", key, FINISH)
        if key in late:
            ctx.emit("end", key, " ".join(late[key]), outcome="failed")
        else:
            ctx.emit("end", key, kept.said.get(key, ""), outcome="succeeded")
    failed = create.FAILED in made.values() or not all(each.ok for each in configured) or bool(late)
    status = EXITS["failed"] if failed else EXITS["done"]
    if not ctx.cancelled.is_set():
        ctx.done(status)
        done = {each.name for each in ready}
        if vms:
            await _golden(ctx, host, route, [each for each in choices if each.vm in done])
    return status


@dataclasses.dataclass(frozen=True)
class Adopting:
    """What a run's start decided of the machines machines.yml lists that it names: the decision kept for the run's
    later reads (adoption.kept), each machine's decision, how many failed (not reached, or a marker not written), and
    the run's route, settled once."""

    decided: adoption.Decided
    decisions: tuple[adoption.PartyDecision, ...]
    failed: int
    route: routes.Route
    held: runlocks.Held


def _asked(asked: Asked) -> adoption.Asked:
    if asked.agent:
        return adoption.Asked.AGENT
    return adoption.Asked.ADOPT if asked.adopt else adoption.Asked.PLAIN


async def adopting(ctx: Context, host: fleet.Host, asked: Asked) -> Adopting | None:
    """Each listed machine the run names, walked in its run locks' one order (runlocks.ordered), read for its marker,
    decided (adoption.decide_party) and its run lock taken (runlocks.Held) before anything changes; one with no key
    filed, or a key ssh refused (_rekeyed), by a first use at a terminal alone (_first); layer 1's base read first; at a
    terminal no as Enter's answer, or the name's (_typed); a y, --adopt or the name writes its marker, not beside a
    short --tags, nor an unfinished one, nor unmarking; one unreached skipped. Its decisions in the order named."""
    import asyncio

    if not asked.machines:
        return None
    found = await asyncio.to_thread(fleet.requested, host, asked.machines, change=False, addresses=False)
    identities = [target.identity for target in found.targets]
    if why := await asyncio.to_thread(fleet_keys.taken, host, identities):
        report.say(ctx, None, "vm", why, "")
    route = await routes.settle(ctx, host, vms=len(asked.machines) < len(asked.chosen))
    reached = await route.targets([_acting(host, target) for target in found.targets])
    reads: dict[str, marker.Absent | marker.Fields | marker.Unreadable] = {}
    how: dict[str, adoption.Asked] = {}
    held = runlocks.Held(ctx, host)
    each: dict[str, list[adoption.PartyDecision]] = {}
    failed = 0
    try:
        for target, at in await asyncio.to_thread(runlocks.ordered, zip(found.targets, reached, strict=True)):
            walked = (route, [target], [at])
            failed += await _adopted(ctx, host, asked, walked, held, reads, how, each.setdefault(target.identity, []))
    except BaseException:
        await held.ended()
        raise
    decisions = [one for target in found.targets for one in each[target.identity]]
    reads = {target.name: reads[target.name] for target in found.targets if target.name in reads}
    decided = adoption.Decided(host.fleet, reads, how, own=controlled(host))
    return Adopting(decided, tuple(decisions), failed, route, held)


async def _adopted(
    ctx: Context,
    host: fleet.Host,
    asked: Asked,
    walked: tuple[routes.Route, Sequence[fleet.Target], Sequence[runner.Target]],
    held: runlocks.Held,
    reads: dict[str, marker.Absent | marker.Fields | marker.Unreadable],
    how: dict[str, adoption.Asked],
    decisions: list[adoption.PartyDecision],
) -> int:
    """adopting's walk of each machine (walked: the run's route, the targets and how each is reached), filling reads,
    how and decisions, each to be changed under its run lock (held): how many failed."""
    import datetime

    from ..runs import ask

    env, fleet_id, way = dict(host.environ), host.fleet.fleet, _asked(asked)
    _owned(host)
    party = adoption.party_of(host.fleet, own=controlled(host))
    route, targets, reached = walked
    failed = 0
    for target, at in zip(targets, reached, strict=True):
        again = line("deploy", {"names": [target.name]}, refused=False, host_flag="")
        reaching = await _first(route, at, asked)
        if reaching is None:
            deploying = Line("deploy", {"names": [target.name]}, host_flag="")
            _stopped(ctx, target.identity, _unkeyed(host, target.name, deploying))
            failed += 1
            continue
        first, fresh = reaching
        read = await marker.read(ctx.job, first, env=env)
        if isinstance(read, marker.NotReached) and not fresh and runner.key_changed(read.why):
            if stop := await _rekeyed(ctx, host, route, (target, at), asked, read.why):
                _stopped(ctx, target.identity, stop)
                failed += 1
                continue
            read = await marker.read(ctx.job, at, env=env)
        if isinstance(read, marker.NotReached):
            at_controller = controlled(host) is not None
            gone = unreached(target.name, first, read.why, strict=not fresh, controller=at_controller)
            _stopped(ctx, target.identity, gone)
            failed += 1
            continue
        key: hostkeys.Key | None = None
        if fresh:
            assert first.known_hosts is not None
            try:
                key = hostkeys.taken(first.known_hosts, target.identity)
            except hostkeys.Refused as refused:
                _stopped(ctx, target.identity, NOT_FILED.format(name=target.name, why=one_line(str(refused), None)))
                failed += 1
                continue
        first_decision, given = adoption.decide_party(party, read, way, machine=target.name), way
        asking = (
            first_decision.outcome is adoption.Outcome.REFUSE and asked.terminal and way is not adoption.Asked.AGENT
        )
        question = asking and first_decision.question in (adoption.Question.YES, adoption.Question.NAME)
        changing = first_decision.outcome is not adoption.Outcome.REFUSE
        handing = asked.handing if question or first_decision.outcome is adoption.Outcome.ADOPT else None
        if handing is not None and (why := await handing.seen(target, at, key)):
            _stopped(ctx, target.identity, why)
            failed += 1
            continue
        if (question or first_decision.outcome is adoption.Outcome.ADOPT) and (
            why := await _base(ctx, first, target.name, env, strict=not fresh)
        ):
            _stopped(ctx, target.identity, why)
            failed += 1
            continue
        shown = _shown(target, at, key)
        if handing is not None:
            shown += said(adoption.HANDOVER.strip(), {"rc": party.controller}) + "\n"
        token, answered = adoption.token_of(read), False
        if question:
            changes = "\n".join(
                f"  - {each}" for each in configure.changes(host, target, asked.configuring.system_parts)
            )
            if first_decision.question is adoption.Question.NAME:
                writes = party.controller if asked.handing is not None else marker.NONE
                given = await _typed(ctx, fleet_id, read, target, way, changes, shown, controller=writes)
            else:
                text = ADOPT.format(name=target.name, path=marker.PATH, changes=changes, key=shown)
                answer = await ask.ask(ctx, text, NO, machine=target.identity)
                given = adoption.Asked.YES if str(answer).strip().casefold() in YES else way
            answered = given in (adoption.Asked.TYPED, adoption.Asked.YES)
        elif key is not None and changing:
            text = KEY_ONLY.format(name=target.name, key=shown)
            answered = str(await ask.ask(ctx, text, NO, machine=target.identity)).strip().casefold() in YES
            if not answered:
                _stopped(ctx, target.identity, KEY_LEFT.format(name=target.name))
                failed += 1
                continue
        if key is not None and answered:
            if why := await _filed(ctx, host, target, at, key):
                _stopped(ctx, target.identity, NOT_FILED.format(name=target.name, why=why))
                failed += 1
                continue
            key = None
        if answered:
            now = await marker.read(ctx.job, at, env=env)
            if isinstance(now, marker.NotReached):
                gone = unreached(target.name, at, now.why, strict=True, controller=controlled(host) is not None)
                _stopped(ctx, target.identity, gone)
                failed += 1
                continue
            if adoption.token_of(now) != token:
                report.say(ctx, target.identity, "vm", STALE.format(name=target.name), "")
                read, given = now, way
        decision = adoption.decide_party(party, read, given, machine=target.name)
        if asked.handing is not None and decision.outcome is adoption.Outcome.CHANGE:
            reads[target.name], how[target.name] = read, given
            decisions.append(decision)
            continue
        unfinished = decision.outcome is adoption.Outcome.CHANGE and marker.unfinished(fleet_id, read)
        if not asked.marking and (decision.outcome is ADOPTED or unfinished):
            text = said(MARKED_AT_THE_COMPUTER, {"name": target.name})
            report.say(ctx, target.identity, "vm", text, "")
            ctx.emit("end", target.identity, text, outcome="failed")
            decisions.append(_overruled(decision, text))
            continue
        if (decision.outcome is ADOPTED or unfinished) and asked.configuring.parts != configure.CONFIGURE_ROLES:
            whole = {"names": [target.name], **({} if unfinished else {"adopt": True})}
            sentence = UNFINISHED if unfinished else WHOLE_FIRST
            filled = said(sentence, {"name": target.name, "line": Line("deploy", whole, host_flag="")})
            text = claims.given_again(filled, asked.configuring.asked)
            report.say(ctx, target.identity, "vm", text, line("deploy", whole, refused=False, host_flag=""))
            ctx.emit("end", target.identity, text, outcome="failed")
            decisions.append(_overruled(decision, text))
            continue
        if decision.outcome is not adoption.Outcome.REFUSE:
            deploying = Line("deploy", {"names": [target.name]}, host_flag="")
            busy = await held.take(target.identity, target.name, at, read, wait=asked.terminal, line=deploying)
            if busy is not None:
                report.say(ctx, target.identity, "vm", busy, "")
                ctx.emit("end", target.identity, busy, outcome="failed")
                decisions.append(_overruled(decision, busy))
                continue
        acting = at
        if target.automation and decision.outcome in (ADOPTED, adoption.Outcome.CHANGE):
            acting, why = await _automated(ctx, host, route, target, at, controllers=asked.handing is None)
            if acting is None:
                _stopped(ctx, target.identity, why)
                failed += 1
                continue
        if decision.sentence and decision.outcome is not ADOPTED:
            report.say(ctx, target.identity, "vm", decision.sentence, again)
        if decision.outcome is ADOPTED and asked.handing is not None:
            status = await asked.handing.handed(ctx, host, target, acting, read, decision)
            if status != EXITS["done"]:
                if status == EXITS["machine_refused"]:
                    decisions.append(_overruled(decision, ""))
                else:
                    failed += 1
                continue
            report.say(ctx, target.identity, "vm", decision.sentence, "")
        elif decision.outcome is ADOPTED:
            data = marker.render(target.name, datetime.datetime.now().date(), fleet_id)
            password = configure.sudo_password(host, target)
            written = await marker.write(ctx.job, acting, data, env=env, password=password)
            if not isinstance(written, marker.Done):
                why = getattr(written, "reason", "") or getattr(written, "said", "") or getattr(written, "why", "")
                gone = Line("release", {"name": target.name}, host_flag="")
                values = {"name": target.name, "why": why, "line": gone}
                _stopped(ctx, target.identity, said(NOT_WRITTEN if acting is at else NOT_WRITTEN_MADE, values))
                failed += 1
                continue
            report.say(ctx, target.identity, "vm", decision.sentence, "")
        if decision.outcome is ADOPTED:
            accounts = (at,) if acting is at else (at, acting)
            if given is adoption.Asked.TYPED:
                failed += max([await _retired(ctx, host, target, each, read) for each in accounts])
            if given is adoption.Asked.TYPED and isinstance(read, marker.Fields) and read.controller != marker.NONE:
                for each in accounts:
                    await _strangers(ctx, host, target, each)
        if decision.outcome is adoption.Outcome.REFUSE:
            ctx.emit("end", target.identity, decision.sentence, outcome="failed")
        reads[target.name], how[target.name] = read, given
        decisions.append(decision)
    return failed


async def _automated(
    ctx: Context,
    host: fleet.Host,
    route: routes.Route,
    target: fleet.Target,
    at: runner.Target,
    *,
    controllers: bool = True,
) -> tuple[runner.Target | None, str]:
    """A machine that opts in (machines.yml's automation): its account made whole (account.make, the keys
    vm_ssh_public_keys lists and, with controllers, the active controllers', _handing) as itself where it answers, else
    through at's account and its sudo where at is the person's (at a controller at is aw-auto: no second try, card
    L46s), the take-over said where it was made; the account's Target, which the run's acts go through, or None and why
    not (NO_ACCOUNT). Card L20d; at a client, L44b."""
    from ..guest import account

    name, env = target.name, dict(host.environ)
    try:
        listed = configure.listed_settings(host, target)["vm_ssh_public_keys"].value or ()
        assert isinstance(listed, (list, tuple))
        lines = account.held_keys(_with_controllers(listed, _handing(host.fleet)) if controllers else listed)
    except (overrides.Refused, paths.Refused, runner.Refused) as error:
        return None, said(NO_ACCOUNT, {"name": name, "why": one_line(str(error), None).rstrip(".")})
    [own] = await route.targets([dataclasses.replace(target, user=account.ACCOUNT)])
    found = await account.make(ctx.job, own, lines, env=env, password=None)
    if isinstance(found, (account.NotReached, account.SudoRefused)) and at.account != account.ACCOUNT:
        password = configure.sudo_password(host, target)
        found = await account.make(ctx.job, at, lines, env=env, password=password)
    if not isinstance(found, account.Made):
        assert isinstance(found, (account.Refused, account.SudoRefused, account.NotReached))
        return None, said(NO_ACCOUNT, {"name": name, "why": one_line(account.sentence(found), None).rstrip(".")})
    outside = OUTSIDE.format(left=found.left) if found.left else ""
    if found.made:
        told = {"name": name, "user": target.user, "alone": outside or ALONE}
        text = f"{MADE_ACCOUNT.format(**told)} {account.TAKE_OVER.format(**told)}."
        report.say(ctx, target.identity, "vm", text, "")
    elif outside:
        report.say(ctx, target.identity, "vm", KEYS_OUTSIDE.format(name=name, outside=outside), "")
    return own, ""


def _handing(found: Any) -> list[str]:
    """The keys of the controllers a hand-over writes a line for, the record's own and the one it hands over to, each
    active: never a retired one's, whose lines its retire takes out (review 682's H1)."""
    from ..fleet import record

    ids = {found.controller, *([found.handing_over.controller] if found.handing_over is not None else [])}
    return [each.key for each in found.controllers if each.state == record.ACTIVE and each.controller in ids]


def _with_controllers(listed: Sequence[object], controllers: Sequence[str]) -> list[object]:
    """listed, then each of controllers' keys listed holds not (by fingerprint): the keys an opted machine's aw-auto
    holds exactly, so a deploy never takes a controller's line off it (review 636's L6)."""
    held = {each.fingerprint for each in map(keys.parsed, (one for one in listed if isinstance(one, str))) if each}
    added = [each for each in controllers if (found := keys.parsed(each)) is not None and found.fingerprint not in held]
    return [*listed, *dict.fromkeys(added)]


def _overruled(decision: adoption.PartyDecision, sentence: str) -> adoption.PartyDecision:
    """decision turned to a refusal the run's own rule makes, with sentence."""
    outcome, question, exit_ = adoption.Outcome.REFUSE, adoption.Question.REFUSED, EXITS["machine_refused"]
    return dataclasses.replace(decision, outcome=outcome, question=question, sentence=sentence, exit=exit_)


def _file_said(word: str) -> str:
    return word if word.startswith("/") or "%" in word else f"~/{word}"


def _form(held: Any) -> str:
    """How a key line a take's y takes reads (guest/keylines.py's KeyLine): the two IDs of the product's form, else
    with options under them, else another comment."""
    if held.form:
        return f"fleet {held.fleet}, controller {held.controller}"
    if held.fleet is not None:
        return f"fleet {held.fleet}, controller {held.controller}, with options (not this project's form)"
    return "the same key under another comment (not this project's form)"


async def _strangers(ctx: Context, host: fleet.Host, target: fleet.Target, at: runner.Target) -> None:
    """After a take by typed name of a marker that named a controller: the keys of the account's lines in the
    product's form naming a controller this fleet's record does not (adoption.strangers of keylines.list), never one
    vm_ssh_public_keys lists or a named controller's (keys.refusal's rule); every line of those keys listed, as a y
    takes them all (keylines.remove, by key with the name typed), default no; kept and said otherwise (point 22)."""
    from ..guest import keylines
    from ..runs import ask

    env, password, name = dict(host.environ), configure.sudo_password(host, target), target.name
    way = {"line": Line("deploy", {"names": [name], "only": "configure", "remove_key": PLACEHOLDER}, host_flag="")}
    try:
        settings = configure.listed_settings(host, target)
    except (overrides.Refused, paths.Refused) as error:
        unread = {"name": name, "why": one_line(str(error), None).rstrip("."), **way}
        report.say(ctx, target.identity, "vm", said(LINES_UNREAD, unread), "")
        return
    given = settings["vm_ssh_public_keys"].value or ()
    assert isinstance(given, (list, tuple))
    held = [*(each for each in given if isinstance(each, str)), *(each.key for each in host.fleet.controllers)]
    kept = frozenset(key.fingerprint for key in map(keys.parsed, held) if key is not None)
    listed = await keylines.list(ctx.job, at, env=env, password=password)
    if isinstance(listed, keylines.NotReached):
        unread = {"name": name, "why": one_line(listed.why, None).rstrip("."), **way}
        report.say(ctx, target.identity, "vm", said(LINES_UNREAD, unread), "")
        return
    found = adoption.strangers((each.controller for each in host.fleet.controllers), listed.lines, kept)
    if not found:
        return
    printed = frozenset(each.fingerprint for each in found)
    taking = [each for each in listed.lines if each.fingerprint in printed]
    named = {"name": name, "controllers": ", ".join(dict.fromkeys(str(each.controller) for each in found)), **way}
    shown = "\n".join(
        f"  - {_file_said(each.file)}, line {each.line}: {each.fingerprint}, {_form(each)}" for each in taking
    )
    text = OFFER.format(name=name, count=len(taking), lines=shown)
    if str(await ask.ask(ctx, text, NO, machine=target.identity)).strip().casefold() not in YES:
        report.say(ctx, target.identity, "vm", said(LINES_KEPT, named), "")
        return
    typed = keylines.Typed(name, tuple(sorted(printed)))
    removing = keylines.remove(ctx.job, at, typed=typed, listed=listed, name=name, env=env, password=password)
    await _taken_out(ctx, target, named, removing)


async def _taken_out(ctx: Context, target: fleet.Target, named: Mapping[str, object], removing: Awaitable[Any]) -> bool:
    """A removal of key lines (guest/keylines.py's remove) awaited and said: each file's count taken (LINES_TAKEN), what
    stayed or a removal that gave no answer with --remove-key's line (LINES_LEFT); whether a line was left."""
    from ..guest import keylines

    name = target.name
    try:
        removed = await removing
    except keylines.Refused as refused:
        removed = keylines.NotReached(str(refused))
    if isinstance(removed, keylines.NotReached):
        left = {**named, "why": one_line(removed.why, None).rstrip(".")}
        report.say(ctx, target.identity, "vm", said(LINES_LEFT, left), "")
        return True
    taken = [f"{each.count} of {_file_said(each.file)}" for each in removed.files if each.state == "removed"]
    stayed = [each.said(name) for each in removed.files if each.state in ("refused", "failed")]
    if stayed:
        report.say(ctx, target.identity, "vm", said(LINES_LEFT, {**named, "why": "; ".join(stayed)}), "")
    if taken:
        report.say(ctx, target.identity, "vm", LINES_TAKEN.format(**named, taken=", ".join(taken)), "")
    for each in removed.said(name):
        if each not in stayed:
            report.say(ctx, target.identity, "vm", f"{name}: {each}.", "")
    return bool(stayed)


async def _retired(ctx: Context, host: fleet.Host, target: fleet.Target, at: runner.Target, read: Any) -> int:
    """After a take by typed name (card J16): the key lines of each control VM the record keeps as retired that read,
    the marker taken, named or whose retire lists the machine, whatever its marker held, by the record's own keys,
    taken out of every file sshd reads for the account (keylines.remove), unasked, each file's count said; 1 where a
    line was left, else 0."""
    from ..fleet import record
    from ..guest import keylines

    name, retire = target.name, host.fleet.retiring
    ids = {read.controller} if isinstance(read, marker.Fields) else set()
    if retire is not None and name.casefold() in {each.casefold() for each in retire.machines}:
        ids.add(retire.controller)
    held = [each for each in host.fleet.controllers if each.state == record.RETIRED and each.controller in ids]
    found = [key for key in map(keys.parsed, (each.key for each in held)) if key is not None]
    if not found:
        return 0
    env, password = dict(host.environ), configure.sudo_password(host, target)
    way = Line("deploy", {"names": [name], "only": "configure", "remove_key": PLACEHOLDER}, host_flag="")
    named = {"name": name, "controllers": ", ".join(each.controller for each in held), "line": way}
    removing = keylines.remove(ctx.job, at, found, name=name, env=env, password=password)
    return int(await _taken_out(ctx, target, named, removing))


async def _first(
    route: routes.Route, at: runner.Target, asked: Asked, *, again: bool = False
) -> tuple[runner.Target, bool] | None:
    """at as the run first reaches it, and whether that is a first use: itself where a key is filed under its identity
    and not again; else, at a terminal a person holds, a first use of its own (route.first_use), whose key a question
    shows before anything files it; else None, since nobody would see the key's fingerprint (§16.4)."""
    import asyncio

    assert at.known_hosts is not None
    if not again and await asyncio.to_thread(hostkeys.kept, at.known_hosts, str(at.identity)):
        return at, False
    if not asked.terminal or asked.agent:
        return None
    return await route.first_use(at, again=again), True


async def _rekeyed(
    ctx: Context,
    host: fleet.Host,
    route: routes.Route,
    machine: tuple[fleet.Target, runner.Target],
    asked: Asked,
    why: str,
) -> str:
    """The line that ends machine, its old key kept (CHANGED's where nobody is asked); else "": a person at the
    terminal, shown the key it answers a first use with beside the one kept (REKEY), said y, and that key was put in
    place of the old here and in the fleet's vault (hostkeys.replace, fleet_keys.replace): the run goes on strict
    (§16.4)."""
    import asyncio

    from ..runs import ask

    target, at = machine
    reaching = await _first(route, at, asked, again=True)
    if reaching is None:
        return unreached(target.name, at, why, strict=True, controller=controlled(host) is not None)
    first = reaching[0]
    read = await marker.read(ctx.job, first, env=dict(host.environ))
    if isinstance(read, marker.NotReached):
        return unreached(target.name, first, read.why, strict=False)
    assert first.known_hosts is not None and at.known_hosts is not None
    try:
        key = hostkeys.taken(first.known_hosts, target.identity)
        old = await asyncio.to_thread(hostkeys.kept, at.known_hosts, target.identity)
    except hostkeys.Refused as refused:
        return NOT_REPLACED.format(name=target.name, why=one_line(str(refused), None))
    if key in old:
        return ""
    olds = ", ".join(f"{each.type} {each.fingerprint}" for each in old)
    text = REKEY.format(
        name=target.name,
        path=at.known_hosts,
        old=olds,
        identity=target.identity,
        kind=key.type,
        fingerprint=key.fingerprint,
        own=_mine(at, key),
    )
    if str(await ask.ask(ctx, text, NO, machine=target.identity)).strip().casefold() not in YES:
        return REKEY_LEFT.format(name=target.name)
    try:
        await asyncio.to_thread(hostkeys.replace, at.known_hosts, target.identity, old, key, paths.state(host.home))
    except hostkeys.Refused as refused:
        return NOT_REPLACED.format(name=target.name, why=one_line(str(refused), None))
    if kept := await asyncio.to_thread(fleet_keys.replace, host, target.identity, old, key):
        report.say(ctx, target.identity, "vm", create.KEPT_HERE.format(name=target.name, why=kept), "")
    return ""


def unreached(name: str, at: runner.Target, why: str, *, strict: bool, controller: bool = False) -> str:
    """NOT_REACHED's line for name, reached as at; CHANGED's, hostkeys.met's sentence, where ssh refused over a
    strict connection another key than the one filed (runner.key_changed), with a controller's way where the run is
    its job (configure.rekey_way, card L46s)."""
    if runner.key_changed(why) and at.known_hosts is not None and strict:
        way = configure.rekey_way(name, controller)
        return CHANGED.format(name=name, said=hostkeys.met(at.known_hosts, str(at.identity), why, way))
    return NOT_REACHED.format(name=name, why=one_line(why, None))


def controlled(host: fleet.Host) -> str | None:
    """The control VM's own ID where its job runs the run on host (paths.Handed.controller, the service's, never the
    handed record's), which a party's decision takes as own; None at a computer (card L46s)."""
    handed = host.home.handed
    return None if handed is None else handed.controller


def _owned(host: fleet.Host) -> None:
    """fleet.Refused, UNOWNED, where the run is a controller's job handed no own ID or one its record does not name,
    before any party is decided (card L46s, review 708's L5); nothing at a computer."""
    own = controlled(host)
    if own is not None and (not own or host.fleet.controller != own):
        raise fleet.Refused(said(UNOWNED, {"control": adoption.CONTROL}))


def _acting(host: fleet.Host, target: fleet.Target) -> fleet.Target:
    """target as the run first reaches it: at a controller, one that opts in as its automation account, the one its
    hand-over put the controller's key line on (card L46s); else as its own."""
    if controlled(host) is None or not target.automation:
        return target
    return dataclasses.replace(target, user=target.automation)


def _unkeyed(host: fleet.Host, name: str, deploy: Line) -> str:
    """UNKEYED for name with deploy's line; at a controller, whose job files no key, its own sentence (card L46s)."""
    if controlled(host) is None:
        return said(UNKEYED, {"name": name, "line": deploy})
    return said(UNKEYED_AT_CONTROLLER, {"name": name, "line": deploy, "control": adoption.CONTROL})


async def _base(ctx: Context, at: runner.Target, name: str, env: Mapping[str, str], *, strict: bool) -> str:
    """Why configure can never run on name, read over at by base-read before a question or a marker's write
    (marker.base_refusal), with BASE_REFUSED's words; "" where it can."""
    found = await marker.base(ctx.job, at, env=env)
    if isinstance(found, marker.NotReached):
        return unreached(name, at, found.why, strict=strict)
    refused = marker.base_refusal(name, found)
    return BASE_REFUSED.format(why=refused) if refused else ""


def _own(at: runner.Target) -> tuple[hostkeys.Key, ...]:
    """The keys the person's own known-hosts files hold for at's address, `[address]:port` off port 22, as ssh finds a
    name there, hashed too: read, never written, and the one read of them a machine's run makes (§16.4)."""
    name = at.address if at.port == 22 else f"[{at.address}]:{at.port}"
    found: list[hostkeys.Key] = []
    for path in runner.PERSONS_KNOWN_HOSTS:
        try:
            data = path.expanduser().read_bytes()
        except OSError:
            continue
        found += [key for key in hostkeys.keys_in(data, name) if key not in found]
    return tuple(found)


def _mine(at: runner.Target, key: hostkeys.Key) -> str:
    """key, taken at a first use over at, compared with what the person's own known-hosts files hold for its address
    (_own): the same key, another of its type, or of another type alone; "" where they hold none."""
    own = _own(at)
    same = [other for other in own if other.type == key.type]
    persons = runner.PERSONS_KNOWN_HOSTS[0]
    if key in own:
        return OWN_SAME.format(path=persons, address=at.address)
    if same:
        fingerprints = ", ".join(other.fingerprint for other in same)
        return OWN_OTHER.format(path=persons, address=at.address, fingerprints=fingerprints)
    if own:
        kinds = ", ".join(sorted({other.type for other in own}))
        return OWN_ELSE.format(path=persons, address=at.address, kinds=kinds)
    return ""


def _shown(target: fleet.Target, at: runner.Target, key: hostkeys.Key | None) -> str:
    """KEY for target's key, taken at a first use over at, beside the person's own files' (_mine); "" where a key was
    filed already."""
    if key is None:
        return ""
    assert at.known_hosts is not None
    return KEY.format(
        kind=key.type, fingerprint=key.fingerprint, own=_mine(at, key), identity=target.identity, path=at.known_hosts
    )


async def _filed(ctx: Context, host: fleet.Host, target: fleet.Target, at: runner.Target, key: hostkeys.Key) -> str:
    """key filed under target's identity in the product's known-hosts file, then kept in the fleet's vault where it
    holds none (fleet_keys.keep, its why said beside): "", or why it was not filed, one line (hostkeys.Changed's)."""
    import asyncio

    assert at.known_hosts is not None
    try:
        await asyncio.to_thread(hostkeys.file, at.known_hosts, target.identity, key, paths.state(host.home))
    except (hostkeys.Refused, hostkeys.Changed) as refused:
        return one_line(str(refused), None)
    why = await asyncio.to_thread(fleet_keys.keep, host, target.identity)
    if why:
        report.say(ctx, target.identity, "vm", create.KEPT_HERE.format(name=target.name, why=why), "")
    return ""


async def _typed(
    ctx: Context,
    fleet_id: str,
    read: marker.Absent | marker.Fields | marker.Unreadable,
    target: fleet.Target,
    way: adoption.Asked,
    changes: str,
    key: str = "",
    *,
    controller: str = marker.NONE,
) -> adoption.Asked:
    """How the person at the terminal answered TAKE, which lists changes and shows key (KEY, "" where one is filed), for
    target, whose marker the typed name's question takes: typed for its name alone, spaces and tabs around it, yes for
    a y (which takes nothing), else way (§16.4)."""
    from ..runs import ask

    question = _take(fleet_id, read, target, changes, key, controller=controller)
    answer = str(await ask.ask(ctx, question, "", machine=target.identity)).strip(" \t")
    if answer == target.name:
        return adoption.Asked.TYPED
    return adoption.Asked.YES if answer.casefold() in YES else way


def _take(
    fleet_id: str,
    read: marker.Absent | marker.Fields | marker.Unreadable,
    target: fleet.Target,
    changes: str,
    key: str,
    *,
    controller: str = marker.NONE,
) -> str:
    """TAKE for target, whose marker read gives its line and what taking it takes, listing changes and showing key, the
    marker to name controller (a client's, which its hand-over writes)."""
    takes = TAKES[adoption.state_of(fleet_id, read)].format(fleet=getattr(read, "fleet", ""), name=target.name)
    held = adoption.status_line(fleet_id, read, machine=target.name)
    filled = {"held": held, "takes": takes, "path": marker.PATH, "changes": changes, "name": target.name, "key": key}
    return TAKE.format(**filled, controller=controller)


async def checking(ctx: Context, host: fleet.Host, asked: Asked) -> None:
    """deploy --check of the listed machines asked names, the dry run of an adoption: each reached as adopting reaches
    it, a first use where no key is filed here (none in an agent's run or a controller's job), its marker and layer 1's
    base read, and what a deploy at a terminal would ask of it said whole, the key's fingerprint in it (_checked);
    nothing filed, here or in the vault, and nothing written on it (§16.4)."""
    import asyncio

    found = await asyncio.to_thread(fleet.requested, host, asked.machines, change=False, addresses=False)
    route = await routes.settle(ctx, host, vms=False)
    reached = await route.targets([_acting(host, target) for target in found.targets])
    vault = await asyncio.to_thread(_vaulted, host)
    for target, at in zip(found.targets, reached, strict=True):
        if ctx.cancelled.is_set():
            return
        text, checked = await _checked(ctx, host, route, (target, at), asked, vault)
        report.say(ctx, target.identity, "vm", text, "")
        ctx.emit("end", target.identity, text, outcome="succeeded" if checked else "failed")


def _vaulted(host: fleet.Host) -> Mapping[str, Sequence[hostkeys.Key]]:
    """The host keys the fleet's vault keeps, by identity, read and never written; none with no vault's key, or one
    that is not read (fleet_keys.taken says why in the real run)."""
    if host.vault_key is None:
        return {}
    try:
        kept = sealed.host_keys(host.home, host.vault_key)
        return {identity: tuple(map(hostkeys.parse, texts)) for identity, texts in kept.items()}
    except (sealed.Refused, hostkeys.Refused, OSError):
        return {}


async def _checked(
    ctx: Context,
    host: fleet.Host,
    route: routes.Route,
    machine: tuple[fleet.Target, runner.Target],
    asked: Asked,
    vault: Mapping[str, Sequence[hostkeys.Key]],
) -> tuple[str, bool]:
    """What checking says of machine and whether it was read: the question a deploy at a terminal would ask
    (CHECK_ASKS), the real run's own line where it asks none, its refusal of an unfinished one beside --tags
    (CHECK_UNFINISHED), or why it was not read."""
    target, at = machine
    _owned(host)
    env, fleet_id, way = dict(host.environ), host.fleet.fleet, _asked(asked)
    deploy = Line("deploy", {"names": [target.name], **({"adopt": True} if asked.adopt else {})}, host_flag="")
    opening = asked if controlled(host) is not None else dataclasses.replace(asked, terminal=True)
    reaching = await _first(route, at, opening)
    if reaching is None:
        return _unkeyed(host, target.name, deploy), False
    first, fresh = reaching
    read = await marker.read(ctx.job, first, env=env)
    if isinstance(read, marker.NotReached):
        return unreached(target.name, first, read.why, strict=not fresh, controller=controlled(host) is not None), False
    shown, before = "", ""
    if fresh:
        assert first.known_hosts is not None
        try:
            key = hostkeys.taken(first.known_hosts, target.identity)
        except hostkeys.Refused as refused:
            return NOT_FILED.format(name=target.name, why=one_line(str(refused), None)), False
        kept = tuple(vault.get(target.identity, ()))
        same = tuple(each for each in kept if each.type == key.type)
        olds = ", ".join(f"{each.type} {each.fingerprint}" for each in same or kept)
        fields = {"name": target.name, "deploy": deploy, "kind": key.type, "fingerprint": key.fingerprint, "kept": olds}
        if same and key not in same:
            return said(CHECK_VAULT_OTHER, fields), True
        shown = "" if kept else _shown(target, at, key)
        before = said(CHECK_VAULT if same else CHECK_VAULT_TYPE, fields) + "\n" if kept else ""
    party = adoption.party_of(host.fleet, own=controlled(host))
    decision = adoption.decide_party(party, read, way, machine=target.name)
    unfinished = decision.outcome is adoption.Outcome.CHANGE and marker.unfinished(fleet_id, read)
    if unfinished and asked.configuring.parts != configure.CONFIGURE_ROLES:
        whole = Line("deploy", {"names": [target.name]}, host_flag="")
        text = claims.given_again(said(CHECK_UNFINISHED, {"name": target.name, "line": whole}), asked.configuring.asked)
        return before + text, True
    refused = decision.outcome is adoption.Outcome.REFUSE
    question = refused and way is not adoption.Asked.AGENT
    question = question and decision.question in (adoption.Question.YES, adoption.Question.NAME)
    adopts = decision.outcome is adoption.Outcome.ADOPT
    if (question or adopts) and (why := await _base(ctx, first, target.name, env, strict=not fresh)):
        return before + why, False
    writes = adoption.party_of(host.fleet).controller if asked.handing is not None else marker.NONE
    if asked.handing is not None and (question or adopts and shown):
        shown += said(adoption.HANDOVER.strip(), {"rc": writes}) + "\n"
    if question:
        listed = configure.changes(host, target, configure.SYSTEM_PARTS)
        changes = "\n".join(f"  - {each}" for each in listed)
        if decision.question is adoption.Question.NAME:
            text = _take(fleet_id, read, target, changes, shown, controller=writes)
        else:
            text = ADOPT.format(name=target.name, path=marker.PATH, changes=changes, key=shown)
    elif refused:
        return before + decision.sentence, True
    else:
        if adopts:
            before += said(CHECK_ADOPTS, {"name": target.name, "deploy": deploy, "taken": decision.sentence})
            before += "\n" if shown else ""
        if not shown:
            nothing = "" if adopts else said(CHECK_ASKS_NOTHING, {"name": target.name, "deploy": deploy})
            return before + nothing, True
        text = KEY_ONLY.format(name=target.name, key=shown)
    return before + said(CHECK_ASKS, {"name": target.name, "deploy": deploy, "question": text}), True


def _stopped(ctx: Context, machine: str, text: str) -> None:
    report.say(ctx, machine, "vm", text, "")
    ctx.emit("end", machine, text, outcome="failed")


async def walk(ctx: Context, host: fleet.Host, asked: Asked) -> int:
    """The links asked.stage runs (LINKS) on host, opened for the run, a listed machine's adopting first, each machine
    it changes under its run lock to the run's end (runlocks.Held.ended): the exit status, the worse of the links' and
    the machines' (adoption.run_exit), failed where a run lock was lost."""
    if asked.stage == template.STAGE:
        return await _template(ctx, host, asked.terminal)
    held: list[runlocks.Held] = []
    try:
        status = await _walked(ctx, host, asked, held)
    finally:
        for each in held:
            await each.ended()
    return EXITS["failed"] if any(each.lost for each in held) else status


def _joining(host: fleet.Host, asked: Asked) -> None:
    """fleet.Refused where an agent's run gives a setting only a VM the run creates takes (switches.CREATES) and would
    act on a machine that exists, whoever made it, but one whose record keeps it already, as its own run cut short left
    it, or one still in its first form, which the run goes on creating."""
    given = [name for name in switches.CREATES if name in host.values and host.values[name].layer == overrides.RUN]
    if not given:
        return
    chosen, listed = {name.lower() for name in asked.chosen}, {name.lower() for name in asked.machines}
    there = () if chosen and chosen <= listed else fleet.members(host)
    stays = [each.name for each in there if not chosen or each.name.lower() in chosen]
    records = {each.name: each.record for each in there}
    cut = [
        name
        for name in (*asked.machines, *stays)
        if (kept := records.get(name)) is None
        or (kept.stage != "cloning" and not set(given) <= set(configure.kept_off(kept)))
    ]
    if cut:
        words = ", ".join(f"{name}={switches.CREATES[name]}" for name in given)
        raise fleet.Refused(NOT_CREATED.format(names=", ".join(cut), words=words))


async def _walked(ctx: Context, host: fleet.Host, asked: Asked, held: list[runlocks.Held]) -> int:
    """walk's links, the run locks adopting took put in held."""
    import asyncio

    started: Adopting | None = None
    try:
        if asked.agent and asked.stage != ALIASES:
            await asyncio.to_thread(_joining, host, asked)
        if asked.check:
            listed = {name.lower() for name in asked.machines}
            vms = tuple(name for name in asked.chosen if name.lower() not in listed)
            if asked.machines:
                await checking(ctx, host, asked)
            if vms or not asked.machines:
                return await dry_run.check(
                    ctx, host, vms, asked.configuring, chain=asked.stage is None, terminal=asked.terminal
                )
            return EXITS["cancelled"] if ctx.cancelled.is_set() else EXITS["done"]
        started = await adopting(ctx, host, asked) if asked.stage != ALIASES else None
        if asked.handing is not None and asked.stage != ALIASES:
            if started is None:
                return EXITS["done"]
            held.append(started.held)
            going = adoption.kept(started.decided, [_Named(name) for name in asked.machines])
            asked.handing.going(tuple(each.name for each in going))
            return adoption.run_exit(started.decisions, failed=started.failed)
        if started is not None:
            held.append(started.held)
            asked = dataclasses.replace(asked, decided=started.decided)
            going = adoption.kept(started.decided, [_Named(name) for name in asked.machines])
            if not going and len(asked.machines) == len(asked.chosen):
                return adoption.run_exit(started.decisions, failed=started.failed)
        route = started.route if started is not None else None
        if asked.stage is None:
            return _worst(await chain(ctx, host, asked, route), started)
        if asked.stage == configure.STAGE:
            plan = dataclasses.replace(asked.configuring, decided=asked.decided)
            ended = await configure.configure(ctx, host, asked.chosen, plan, route=route)
            done = all(each.ok and not each.late for each in ended)
        elif asked.stage == ALIASES:
            done = await aliases.refresh(ctx, host, asked.chosen)
        else:
            done = await create.provision(ctx, host, asked.chosen, asked.plan)
    except (fleet.Refused, routes.Refused, aliases.Refused) as error:
        return _refused(f"error: {one_line(getattr(error, 'sentence', None) or str(error), None)}")
    except BaseExceptionGroup as group:
        stops, rest = group.split((routes.Refused, fleet.Refused))
        if rest is not None:
            raise
        for each in _leaves(stops) if stops is not None else ():
            print(f"error: {one_line(getattr(each, 'sentence', None) or str(each), None)}", file=sys.stderr)
        return EXITS["failed"]
    return _worst(EXITS["done"] if done else EXITS["failed"], started)


@dataclasses.dataclass(frozen=True)
class _Named:
    """A listed machine by its name alone, for adoption.kept."""

    name: str
    kind: str = fleet.MACHINE


def _worst(status: int, started: Adopting | None) -> int:
    """status, or where it is done, what the listed machines' decisions make of the run (adoption.run_exit)."""
    if started is None or status != EXITS["done"]:
        return status
    return adoption.run_exit(started.decisions, failed=started.failed)


@dataclasses.dataclass(frozen=True)
class Parsed:
    """What a deploy's values say before any setting is read: its stage, --check, the names, the run's --set words,
    the sizes, configure's plan and the repositories to clone."""

    stage: str | None
    check: bool
    names: tuple[str, ...]
    words: tuple[str, ...]
    size: create.Size
    configuring: configure.Plan
    repos: tuple[str, ...]


class Unread(Exception):
    """A deploy refused before its run: the sentence said, whole."""

    def __init__(self, sentence: str) -> None:
        super().__init__(sentence)
        self.sentence = sentence


def parsed(values: Mapping[str, object], words: Sequence[str]) -> Parsed:
    """values read as a deploy reads them, at a computer and at a controller's job alike; ValueError for a size or a
    configure's words out of their form."""
    stage, check = stage_of(values), values.get("check") is True
    asked_names = values.get("names") or ()
    assert isinstance(asked_names, (list, tuple))
    names = tuple(str(name) for name in asked_names)
    words = tuple(str(word) for word in words)
    size = create.Size.read(values.get("cores"), values.get("memory"), values.get("disk"))
    configuring = configure.Plan.read(
        values.get("tags"), values.get("start"), values.get("remove_key"), values.get("take_over")
    )
    real = {"check": False, **({} if names else {"only": stage})} if check else {}
    configuring = dataclasses.replace(configuring, asked={**values, "set": list(words), **real})
    repos = tuple(name for name in str(values.get("repos") or "").split(",") if name)
    return Parsed(stage, check, names, words, size, configuring, repos)


Listing = Callable[[tuple[str, ...]], tuple[str, ...]]


def asked_of(
    values: Mapping[str, object],
    read: Parsed,
    settings: Mapping[str, Any],
    environ: Mapping[str, str],
    *,
    listing: Listing,
    many: bool,
    host_name: str,
    starter: str = "terminal",
    terminal: bool = False,
    attended: bool = False,
    source: tuple[str, str] | None = None,
    handing: Handing | None = None,
) -> Asked:
    """What a deploy of values asks (read), the host's settings resolved, at a computer or a controller's job alike:
    the VMs chosen, listing giving the machines.yml lists among them (and refusing as the fleet refuses them); Unread,
    its sentence whole, for each refusal before the run. starter is the run's starter's kind (mcp for an agent's)."""
    stage = read.stage
    if read.configuring.remove_key:
        listed_keys = settings["vm_ssh_public_keys"].value or ()
        assert isinstance(listed_keys, (list, tuple))
        why = keys.refusal(read.configuring.remove_key, listed_keys, environ)
        if why is not None:
            raise Unread(f"error: {one_line(why, None).removeprefix('error: ')}")
    # §16.4
    if stage == template.STAGE:
        chosen: tuple[str, ...] = ()
    elif stage in (configure.STAGE, ALIASES):
        chosen = read.names
    else:
        chosen = read.names or (str(settings["vm_default_name"].value),)
    listed = listing(chosen)
    project = str(values.get("project") or "")
    if project and settings["deploy_code"].value is not True:
        host = {"host": values["host"]} if values.get("host") else {}
        flag = None if host else host_name if many else ""
        opens = Line("code", {"name": chosen[0], "project": project, **host}, host_flag=flag)
        raise Unread(said(NO_WINDOW, {"code": opens}))
    nameless = unnamed(stage, read.configuring.parts, read.repos, settings)
    if nameless is not None:
        raise Unread(nameless)
    plan = create.Plan(
        size=read.size,
        repos=read.repos,
        push={"on": True, "off": False}.get(str(values.get("push") or "")),
        start=values.get("start") is True,
        made_by_agent=starter == "mcp",
        take_over=values.get("take_over") is True,
        asked={**values, "set": list(read.words)},
    )
    return Asked(
        stage,
        chosen,
        plan,
        dataclasses.replace(read.configuring, agent=starter == "mcp"),
        terminal=terminal,
        attended=attended,
        take_over=values.get("take_over") is True,
        given=claims.given({"set": list(read.words)}),
        check=read.check,
        project=project,
        source=source,
        machines=listed,
        adopt=values.get("adopt") is True,
        agent=starter == "mcp",
        handing=handing,
    )


def drawn(asked: Asked, settings: Mapping[str, Any], *, controller: bool = False) -> Declared:
    """What a run of asked declares, its live view's stages, the host's settings resolved: at a computer and at a
    controller's client alike, a controller's job declaring no editor's stage (controller)."""
    stage = configure.STAGE if asked.check else asked.stage
    images = settings[golden.SETTING].value is True
    return declared(stage, images, asked.configuring, check=asked.check, controller=controller)


def title_of(values: Mapping[str, object], host_name: str, many: bool) -> str:
    """The run's title, its line as a person would type it: the host named where several are and --host is not."""
    return line("deploy", values, refused=True, host_flag=None if values.get("host") else host_name if many else "")


def deploy(run: Any, *, handing: Handing | None = None, **values: object) -> int:
    """deploy's handler (words.py's row): --remove-key refused outside a configure, then the links the form asks (walk),
    under each VM's lock, or, for --only template and for a configure or an --only ssh-config that names none, the
    fleet's; handing, a client's (Handing), adopts alone. The exit status."""
    return _deployed(run, values, handing, None)


def repaired(run: Any, opening: Opening, layers: overrides.Layers, **values: object) -> int:
    """deploy --only template at a controller's client's computer (card L82), its settings read from layers (the
    controller's fleet layer under this computer's), its host opened by opening in the vault's place, the stage
    skipped where it gives none: the exit status, as deploy's."""
    return _deployed(run, {**values, "only": template.STAGE}, None, opening, layers)


def _deployed(
    run: Any,
    values: Mapping[str, object],
    handing: Handing | None,
    opening: Opening | None,
    layers: overrides.Layers | None = None,
) -> int:
    refused = refusal(values)
    if refused is not None:
        return _refused(refused)
    environ = dict(os.environ)
    try:
        read = parsed(values, getattr(run, "set", ()) or ())
        stage, names, words = read.stage, read.names, read.words
        home = paths.home(PROGRAM_ROOT, environ)
        request = model.Request(host=str(values.get("host") or ""), names=names)
        layout = hosts.Layout(home, environ)
        machines = fleet.listed_refusal("deploy", values, fleet.listed(home, names), proxmox=bool(layout.folders()))
        if machines is not None:
            return _refused(machines)
        aliases_alone = stage == ALIASES and not names and not layout.folders()
        alone = stage != template.STAGE and (fleet.every_listed(home, names) or aliases_alone)
        reached = None if alone else hosts.reach(layout, request)
        many = reached is not None and layout.many()
        for note in reached.notes if reached is not None else ():
            print(f"warning: {note.text}" if note.level == "warning" else note.text, file=sys.stderr)
        host_name = fleet.LISTED if reached is None else reached.host.name
        given = overrides.run_values(words, secrets=(), environ=environ)
        settings = overrides.resolve(home, host_name, given, environ=environ, layers=layers)
    except (hosts.Refused, overrides.Refused, paths.Refused, fleet.Refused, ValueError) as error:
        return _refused(f"error: {one_line(str(error), None).removeprefix('error: ')}")

    from .. import runs
    from ..runs import detached, locks, textlog

    away = getattr(run, "detached_run", False) is True
    starter = detached.starter() if away else {"kind": "terminal"}
    try:
        asked = asked_of(
            values,
            read,
            settings,
            environ,
            listing=lambda chosen: listed_among(values, home, chosen),
            many=many,
            host_name=host_name,
            starter=str(starter["kind"]),
            terminal=asks(stage),
            attended=getattr(run, "attended", False) is True,
            source=getattr(run, "source", None),
            handing=handing,
        )
    except Unread as unread:
        return _refused(unread.sentence)
    chosen, listed, check = asked.chosen, asked.machines, asked.check
    spelled = {name.lower(): name for name in listed}
    locked = [
        (fleet.LISTED, spelled[name.lower()]) if name.lower() in spelled else (host_name, name) for name in chosen
    ]
    verbosity = getattr(run, "verbosity", 0)
    title = title_of(values, host_name, many)

    async def body(ctx: Context) -> int:
        import asyncio

        from ..runs import live

        view = live.Live(
            ctx.job,
            drawn(asked, settings),
            verbosity=verbosity if isinstance(verbosity, int) else 0,
            cancelled=ctx.cancelled,
            title=title,
            host=host_name if many else "",
            check=check,
        )
        try:
            if reached is None:
                client = handing is not None
                host = await asyncio.to_thread(
                    lambda: fleet.open_machines(home, words, environ, aside=view.aside, client=client)
                )
            elif opening is not None:
                found = await opening(ctx, home, reached, words, environ)
                if found is None:
                    ctx.emit("stage", None, template.STAGE, outcome="skipped")
                    return EXITS["done"]
                host = found
            else:
                host = await asyncio.to_thread(fleet.open_for_run, home, reached, words, environ, aside=view.aside)
        except (fleet.Refused, overrides.Refused, sealed.Refused, paths.Refused) as error:
            return _refused(f"error: {one_line(str(error), None).removeprefix('error: ')}")
        with host:
            status = await walk(ctx, host, asked)
        return status if handing is None else await handing.finished(ctx, status)

    draft = runs.Draft(
        paths.jobs_dir(home),
        "deploy",
        title,
        host_name,
        [],
        starter,
        True,
        inputs=inputs(values, chosen),
        values=values,
        lock_machines=locked,
        lock_policy=locks.policy_of(str(settings["run_lock"].value)),
        logs=textlog.logs(home, run, part=_log_part(values)),
        detached_limit=detached.limit_of(settings["run_detached_limit"].value),
        ready=None if handing is not None else fleet.key_ready(home, settings, environ),
    )
    return runs.run(draft, body)


def listed_among(values: Mapping[str, object], home: paths.Home, chosen: tuple[str, ...]) -> tuple[str, ...]:
    """The machines machines.yml lists among chosen, as the fleet refuses them (fleet.chosen_refusal), at a computer (a
    controller's job refuses any: control/job/verbs.py's _listing): Unread."""
    try:
        machine = fleet.chosen_refusal("deploy", values, home, chosen)
        listed = fleet.listed_names(home, chosen)
    except fleet.Refused as error:
        raise Unread(f"error: {error.sentence}") from None
    if machine is not None:
        raise Unread(machine)
    return listed


def asks(stage: str | None) -> bool:
    """Whether a deploy of stage asks its questions, a listed machine's among them: the chain's and the template's at a
    terminal; --only configure and the rest never (§16.4)."""
    from ..runs import ask

    return stage in (template.STAGE, None) and ask.terminal() is not None


def _log_part(values: Mapping[str, object]) -> str | None:
    """The part of the run's log's name, as deploy's logs are named: check for --check, the stage --only
    names, configure for --tags; none for a whole deploy."""
    if values.get("check") is True:
        return "check"
    if values.get("only"):
        return str(values["only"])
    return "configure" if values.get("tags") else None
