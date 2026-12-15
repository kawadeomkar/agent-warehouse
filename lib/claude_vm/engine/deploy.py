"""deploy's handler (cards G3, E13, G4, G8, G9 and G10; §16.4): a bare deploy walks the
whole chain, the template, the provision, the configure, the sign-ins, the editor and the finish, and each `--only`
value runs its one link and nothing after it; `--tags` beside VM names is `--only configure`. `--check` is dry_run.py's
(G20). Exits 0 where every VM came through, 2 (EXITS' failed) where one failed or the work after a sign-in did, 1 for a
refusal before anything was made, and 130 for a run a person cancelled."""

from __future__ import annotations

import dataclasses
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..fleet import hosts, overrides, paths, sealed
from ..guest import keys
from ..hosts import model
from ..runs.stages import DEPLOY, Declared
from ..schema.printer import line, said
from ..schema.words import EXITS, Line
from ..status.lines import listed_unnamed
from ..text import one_line
from . import aliases, claims, code, configure, create, dry_run, fleet, golden, login, report, routes, template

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
SIGN_INS = "claude"
UNBUILT = "No golden template is built: {why}"
UNTENDED = "The golden templates could not be looked after, which changes none of this deploy's VMs: {why}"
SKIPPED = "The sign-ins were skipped, since {why}; to sign in later: {line}"
NO_WINDOW = (
    "error: --project is the folder the editor's window opens at the end of the deploy, and deploy_code is false, so"
    " this deploy opens none. Leave --project out, or open the folder afterwards with {code}."
)


@dataclasses.dataclass(frozen=True)
class Asked:
    """What a deploy asks, read before its run: the stage (None: the chain), the VMs chosen, provision's and
    configure's plans, whether a person is at the terminal or the agents' server says one is at the screen, --take-over,
    the settings --set gave by name, --check, --project's folder for the window, and the folder a repository sync
    carries from and its word (cli/started.py's source)."""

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
            "error: --remove-key takes a key off each VM's account in a configure alone: {configure}",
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


def pages(settings: Mapping[str, object], secrets: Mapping[str, object]) -> tuple[str, ...]:
    """The sign-ins that open a page in the browser, by the settings and the vault's secrets alone, in their order:
    Claude's with no API key, GitHub's device flow, Tailscale's web login (§16.4)."""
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


def _listed(words: Sequence[str]) -> str:
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


def opening(
    names: Sequence[str],
    settings: Mapping[str, object],
    secrets: Mapping[str, object],
    sign_in: bool,
    project: str = "",
) -> str:
    """What the chain says once its template is settled, before the minutes of configuring (§16.4): the VMs, the
    sign-ins that open a page where it signs in, the editor where it opens one VM, on project where one is given, and
    that it waits there."""
    asked = pages(settings, secrets) if sign_in else ()
    text = f"Then provisioning and configuring {_listed(names)}, which takes several minutes"
    if asked:
        text += f", then signing in to {_listed(asked)}"
    editor = code.EDITORS.get(str(settings.get("editor") or ""), {}).get("name")
    if settings.get("deploy_code") is True and len(names) == 1 and editor:
        text += f", and opening {f'{project} on ' if project else ''}{names[0]} in {editor}"
    if not asked:
        return f"{text}."
    each = "Each sign-in" if len(asked) * len(names) > 1 else "The sign-in"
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


async def _signed_in(
    ctx: Context, host: fleet.Host, route: routes.Route, ready: Sequence[configure.Configured], asked: Asked
) -> dict[str, list[str]]:
    """The sign-in queue over the VMs ready, inside deploy: the work after a sign-in that failed, by key. A fleet
    that refuses the read skips the sign-ins, said with the login line, and the deploy goes on (§16.4)."""
    import asyncio

    names = [each.name for each in ready]
    try:
        requested = await asyncio.to_thread(fleet.requested, host, tuple(names), change=True)
    except fleet.Refused as refused:
        later = Line("login", {"names": names}, host_flag=host.host_flag)
        text = said(SKIPPED, {"why": getattr(refused, "sentence", None) or str(refused), "line": later})
        left = line(later.verb, later.values, refused=False, host_flag=later.host_flag)
        report.say(ctx, None, SIGN_INS, text, left)
        return {}
    for target in requested.targets:
        ctx.emit("stage", target.identity, login.STAGE, name=target.name)
    signing_in = await login.queue(
        ctx, host, route, requested.targets, None, answers=True, attended=asked.attended, in_deploy=True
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


def declared(stage: str | None, images: bool, plan: configure.Plan, *, check: bool = False) -> Declared:
    """What a run of the stage declares: the chain's golden template only where golden images are on (images), and
    configure's steps those its plan may run (configure.declared, a dry run's where check)."""
    configuring = configure.declared(plan, check=check)
    if stage == configure.STAGE:
        return configuring
    if stage is not None:
        return DECLARED.get(stage, create.DECLARED)
    stages = (configuring.stages[0] if each.key == configure.STAGE else each for each in CHAIN.stages)
    return Declared(CHAIN.title, tuple(each for each in stages if images or each.key != GOLDEN))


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
            built = await golden.build(ctx, host, route, want)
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


async def chain(ctx: Context, host: fleet.Host, asked: Asked) -> int:
    """A bare deploy's links in order (LINKS[None]), each VM going on only where the link before it went well; the
    exit status (§16.4)."""
    import asyncio

    await asyncio.to_thread(fleet.requested, host, asked.chosen, create=True, change=True, addresses=False)
    route = await routes.settle(ctx, host)
    status = await _template(ctx, host, asked.terminal)
    if status != EXITS["done"]:
        return status
    settings = {name: value.value for name, value in host.values.items()}
    sign_in = signing(settings, asked)
    kept = Kept()
    ctx.job.listen(kept)
    report.say(ctx, None, "vm", opening(asked.chosen, settings, host.secrets, sign_in, asked.project), "")
    choices: list[golden.Choice] = []
    made = await create.provisioned(ctx, host, asked.chosen, asked.plan, route=route, choices=choices)
    going = [name for name, ended in made.items() if ended == create.PROVISIONED]
    configured: tuple[configure.Configured, ...] = ()
    if going and not ctx.cancelled.is_set():
        plan = dataclasses.replace(asked.configuring, follows=sign_in)
        configured = await configure.configure(ctx, host, going, plan, route=route)
    ready = [each for each in configured if each.outcome == "succeeded"]
    late = {each.identity: [each.late] for each in configured if each.late and each.ok}
    if sign_in and ready and not ctx.cancelled.is_set():
        for key, sentences in (await _signed_in(ctx, host, route, ready, asked)).items():
            late.setdefault(key, []).extend(sentences)
    if ctx.cancelled.is_set():
        return EXITS["cancelled"]
    editor = code.EDITORS.get(str(settings.get("editor") or ""), {}).get("name")
    opened = [name for name, ended in made.items() if ended != create.FAILED and name not in going]
    opened += [each.name for each in configured if each.ok]
    if settings.get("deploy_code") is True and len(asked.chosen) == 1 and opened:
        window = code.Asked(
            name=opened[0], project=asked.project, take_over=asked.take_over, given=asked.given, source=asked.source
        )
        await code.window(ctx, host, window, in_deploy=True, route=route)
    elif settings.get("deploy_code") is True and len(asked.chosen) > 1 and ready and editor:
        _windows(ctx, host, ready, str(editor), len(asked.chosen))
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
        await _golden(ctx, host, route, [each for each in choices if each.vm in done])
    return status


async def walk(ctx: Context, host: fleet.Host, asked: Asked) -> int:
    """The links asked.stage runs (LINKS) on host, opened for the run: the exit status."""
    if asked.stage == template.STAGE:
        return await _template(ctx, host, asked.terminal)
    try:
        if asked.check:
            return await dry_run.check(
                ctx, host, asked.chosen, asked.configuring, chain=asked.stage is None, terminal=asked.terminal
            )
        if asked.stage is None:
            return await chain(ctx, host, asked)
        if asked.stage == configure.STAGE:
            ended = await configure.configure(ctx, host, asked.chosen, asked.configuring)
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
    return EXITS["done"] if done else EXITS["failed"]


def deploy(run: Any, **values: object) -> int:
    """deploy's handler (words.py's row): --remove-key refused outside a configure, then the links the form asks (walk),
    under each VM's lock, or, for --only template and for a configure or an --only ssh-config that names none, the
    fleet's. The exit status."""
    refused = refusal(values)
    if refused is not None:
        return _refused(refused)
    environ = dict(os.environ)
    stage, check = stage_of(values), values.get("check") is True
    asked_names = values.get("names") or ()
    assert isinstance(asked_names, (list, tuple))
    names = tuple(str(name) for name in asked_names)
    words = tuple(str(word) for word in getattr(run, "set", ()) or ())
    try:
        size = create.Size.read(values.get("cores"), values.get("memory"), values.get("disk"))
        configuring = configure.Plan.read(
            values.get("tags"), values.get("start"), values.get("remove_key"), values.get("take_over")
        )
        real = {"check": False, **({} if names else {"only": stage})} if check else {}
        configuring = dataclasses.replace(configuring, asked={**values, "set": list(words), **real})
        repos = tuple(name for name in str(values.get("repos") or "").split(",") if name)
        home = paths.home(PROGRAM_ROOT, environ)
        request = model.Request(host=str(values.get("host") or ""), names=names)
        layout = hosts.Layout(home, environ)
        reached = hosts.reach(layout, request)
        many = layout.many()
        for note in reached.notes:
            print(f"warning: {note.text}" if note.level == "warning" else note.text, file=sys.stderr)
        given = overrides.run_values(words, secrets=(), environ=environ)
        settings = overrides.resolve(home, reached.host.name, given, environ=environ)
        if configuring.remove_key:
            listed = settings["vm_ssh_public_keys"].value or ()
            assert isinstance(listed, (list, tuple))
            why = keys.refusal(configuring.remove_key, listed, environ)
            if why is not None:
                raise keys.Refused(why)
    except (hosts.Refused, overrides.Refused, paths.Refused, ValueError) as error:
        return _refused(f"error: {one_line(str(error), None).removeprefix('error: ')}")

    from .. import runs
    from ..runs import ask, detached, locks, textlog

    host_name = reached.host.name
    # §16.4
    if stage == template.STAGE:
        chosen: tuple[str, ...] = ()
    elif stage in (configure.STAGE, ALIASES):
        chosen = names
    else:
        chosen = names or (str(settings["vm_default_name"].value),)
    project = str(values.get("project") or "")
    if project and settings["deploy_code"].value is not True:
        host = {"host": values["host"]} if values.get("host") else {}
        flag = None if host else host_name if many else ""
        opens = Line("code", {"name": chosen[0], "project": project, **host}, host_flag=flag)
        return _refused(said(NO_WINDOW, {"code": opens}))
    listed = unnamed(stage, configuring.parts, repos, settings)
    if listed is not None:
        return _refused(listed)
    away = getattr(run, "detached_run", False) is True
    starter = detached.starter() if away else {"kind": "terminal"}
    plan = create.Plan(
        size=size,
        repos=repos,
        start=values.get("start") is True,
        made_by_agent=starter["kind"] == "mcp",
        take_over=values.get("take_over") is True,
        asked={**values, "set": list(words)},
    )
    asked = Asked(
        stage,
        chosen,
        plan,
        configuring,
        terminal=stage in (template.STAGE, None) and ask.terminal() is not None,
        attended=getattr(run, "attended", False) is True,
        take_over=values.get("take_over") is True,
        given=claims.given({"set": list(words)}),
        check=check,
        project=project,
        source=getattr(run, "source", None),
    )
    verbosity = getattr(run, "verbosity", 0)
    title = line("deploy", values, refused=True, host_flag=None if values.get("host") else host_name if many else "")

    async def body(ctx: Context) -> int:
        import asyncio

        from ..runs import live

        view = live.Live(
            ctx.job,
            declared(
                configure.STAGE if check else stage, settings[golden.SETTING].value is True, configuring, check=check
            ),
            verbosity=verbosity if isinstance(verbosity, int) else 0,
            cancelled=ctx.cancelled,
            title=title,
            host=host_name if many else "",
            check=check,
        )
        try:
            host = await asyncio.to_thread(fleet.open_for_run, home, reached, words, environ, aside=view.aside)
        except (fleet.Refused, overrides.Refused, sealed.Refused, paths.Refused) as error:
            return _refused(f"error: {one_line(str(error), None).removeprefix('error: ')}")
        with host:
            return await walk(ctx, host, asked)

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
        lock_machines=[(host_name, name) for name in chosen],
        lock_policy=locks.policy_of(str(settings["run_lock"].value)),
        logs=textlog.logs(home, run, part=_log_part(values)),
        detached_limit=detached.limit_of(settings["run_detached_limit"].value),
        ready=fleet.key_ready(home, settings, environ),
    )
    return runs.run(draft, body)


def _log_part(values: Mapping[str, object]) -> str | None:
    """The part of the run's log's name, as deploy's logs are named: check for --check, the stage --only
    names, configure for --tags; none for a whole deploy."""
    if values.get("check") is True:
        return "check"
    if values.get("only"):
        return str(values["only"])
    return "configure" if values.get("tags") else None
