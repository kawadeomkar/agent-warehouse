"""GitHub, the sign-in queue's second provider (card G12a; §16.4): its state gh's as
layer 2 reads it, a device flow wanted where guest/signin/github.py's due holds, started, asked about or held back by
each machine's own facts (decided), attended through that module's attend with the pool counted for GitHub's ten and
the run that asks (cards F18, F27, F45), and gh's step and the clones (F12, F13) run after the last prompt, at once, on
every machine it signed in, with the token gh stored at the login."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

from ..guest.layer2 import step
from ..guest.signin import github as device
from ..runs import detached
from ..schema import printer
from ..schema.printer import said
from ..schema.words import Line
from ..ssh import runner
from ..text import one_line
from . import fleet, login, report, routes, signin_claude

NAME = "github"
TAGS = "github_projects"
GO, ENTER, ASK, HELD = "go", "enter", "ask", "held"
YES, NO = "y", "n"
QUESTION = (
    "{name}: gh is not signed in to GitHub. Sign it in now by GitHub's device flow? A page opens, and this run waits up"
    " to fifteen minutes for its approval."
)
HELD_BACK = "{name}: GitHub's sign-in was not started, since its Claude sign-in was skipped: {login} starts it."
UNASKED = "{name}: GitHub's sign-in was not started, since this run has no terminal to ask at: {login} starts it."
NO_ONE = (
    "{name}: GitHub's sign-in was not started, since no one could be given its code: this run shows it only at a"
    " terminal and copies it only under login_desktop. {login} at a terminal starts it."
)
ANSWERED_NO = "{name}: GitHub's sign-in was skipped, as answered: {login} starts it."
BROKE = "{name}: GitHub's sign-in failed: {why} {login} signs it in later."
UNNAMED = "it runs with no name, and a machine is reached by its name, so it could not be read."
ELSEWHERE = "{host} is another host of the fleet, and this run does not read the gh of its machines"
UNLISTED = "{host} could not be read, so which of its machines run is not known: {why}"
LISTED = "the machines machines.yml lists"
MACHINE_KEY = "{name} (machines.yml)"
UNCOUNTED = "machines.yml could not be read, so how many machines it lists is not known, and this count may be short."
LATE = "{name} is signed in to GitHub, but configuring its repositories failed: {why} {deploy} does it again."


def steps() -> tuple[step.AnyStep, ...]:
    """The work a GitHub sign-in leads to on its machine: gh's step and the clones (configure's github_projects)."""
    from ..guest.layer2 import clones, github

    return (step.held(github.GitHubAuth()), step.held(clones.Clones()))


def decided(facts: login.Facts, auto_start: object) -> str:
    """How a due device flow goes on a machine, from its own facts alone: GO where Claude was not asked this run, or
    github_login_auto_start is on and Claude's sign-in was not skipped; HELD where it was skipped; with it off, ENTER
    (asked, Enter starts it) where Claude signed in, someone being there, else ASK (asked, y starts it)."""
    claude = facts.ended.get(signin_claude.NAME)
    if claude is None:
        return GO
    if claude == login.SKIPPED:
        return HELD
    if auto_start is not False:
        return GO
    return ENTER if claude == login.SIGNED_IN else ASK


def _line(line: Line) -> str:
    return printer.line(line.verb, dict(line.values), refused=False, host_flag=line.host_flag)


def _login(target: login.Target) -> Line:
    return Line("login", {"names": [target.name], "only": NAME}, host_flag=target.host_flag)


def _apart(
    pool: Mapping[str, runner.Target | str | None], target: login.Target
) -> Mapping[str, runner.Target | str | None]:
    """pool as target's count takes it, which leaves out the names of the machine signing in: a listed machine's own
    entry out, and a VM of its name kept under another key, never left out with it (card J10)."""
    if target.vm.kind != fleet.MACHINE:
        return pool
    mine = MACHINE_KEY.format(name=target.name)
    return {(f"{key} (VM)" if key == target.name else key): each for key, each in pool.items() if key != mine}


class GitHub:
    """GitHub's provider (login.Provider), made with the run's host and route, which it counts the pool through, and
    show, a caller's taker of the line with the code (None: guest/signin/github.py's default)."""

    name = NAME

    def __init__(
        self,
        host: fleet.Host | None = None,
        route: routes.Route | None = None,
        show: Callable[[str], None] | None = None,
    ) -> None:
        self.host, self.route, self.show = host, route, show
        self.how: dict[str, str] = {}
        self.pool: dict[str, runner.Target | str | None] | None = None
        self.uncounted = ""

    async def state(self, target: login.Target) -> login.State:
        """How gh is signed in on target, nothing changed (layer 2's report): wanted where the device flow is what
        signs it in, its line then the one that starts it."""
        from ..guest.layer2 import github

        want = github.wanted(target.ctx)
        found = await github.read(target.ctx)
        sentence, left = github.reported(found, want, "")
        if device.due(found, want):
            return login.State(True, sentence, _line(_login(target)))
        return login.State(False, sentence, left)

    def wanted(self, target: login.Target, facts: login.Facts) -> bool:
        """Whether target's own state, read this run, wants the device flow; how it goes there (decided) kept for its
        attend."""
        state = facts.states.get(NAME)
        if state is None or not state.wanted:
            return False
        self.how[target.key] = decided(facts, target.ctx.settings.get("github_login_auto_start", True))
        return True

    def _left(self, target: login.Target, sentence: str) -> login.Ended:
        line = _login(target)
        report.say(target.ctx.job, target.key, NAME, said(sentence, {"name": target.name, "login": line}), _line(line))
        return login.Ended(login.SKIPPED)

    async def attend(self, target: login.Target) -> login.Ended:
        """The device flow on target as decided: held back, or asked at the run's terminal first, then started where
        someone can be given its code (a terminal, show, or login_desktop's clipboard); each end said: signed in,
        skipped (held, no terminal, no one to give the code to, answered no, not due, the eleventh not started), failed
        with why, or stopped with the run."""
        from ..runs import ask

        how = self.how.pop(target.key, GO)
        if how == HELD:
            return self._left(target, HELD_BACK)
        if how in (ENTER, ASK):
            if ask.terminal() is None:
                return self._left(target, UNASKED)
            choices = (ask.Choice(YES, "yes"), ask.Choice(NO, "no"))
            question = QUESTION.format(name=target.name)
            enter = YES if how == ENTER else NO
            if await ask.ask(target.run, question, NO, choices, machine=target.key, enter=enter) != YES:
                return self._left(target, ANSWERED_NO)
        given = self.show is not None or device.at_terminal(target.ctx.job)
        if not given and target.ctx.settings.get("login_desktop") is not True:
            return self._left(target, NO_ONE)
        try:
            pool = _apart(await self.counted(), target)
            uncounted = self.uncounted
            found = await device.attend(target.ctx, fleet=pool, run=target.run, show=self.show, uncounted=uncounted)
        except (step.Failed, detached.Unhanded) as failed:
            why = one_line(str(failed), None)
            if not why.startswith((f"{target.name}: ", f"gh on {target.name} ")):
                why = said(BROKE, {"name": target.name, "why": login.full_stop(why), "login": _login(target)})
            report.say(target.ctx.job, target.key, NAME, why, _line(_login(target)))
            return login.Ended(login.FAILED, why)
        if found is None:
            return login.Ended(login.SKIPPED)
        if found.state == "signed_in":
            return login.Ended(login.SIGNED_IN)
        return login.Ended(login.STOPPED if target.ctx.cancelled.is_set() else login.SKIPPED)

    async def counted(self) -> Mapping[str, runner.Target | str | None]:
        """Every machine of the pool by name (none in a run with no host, J14's) and of machines.yml by MACHINE_KEY
        (card J10), as GitHub's count takes it: its runner Target, why a running one has none or was not read, None
        where it is stopped; one the read left out by its target.said; another host's machine not stopped (ELSEWHERE),
        a host or machines.yml unread (UNLISTED; LISTED, with self.uncounted), each as unread; once a run, {} with no
        host."""
        import asyncio

        if self.pool is not None:
            return self.pool
        if self.host is None or self.route is None:
            return {}
        host, route = self.host, self.route
        requested = await asyncio.to_thread(fleet.requested, host, (), change=False) if host.proxmox else None
        others = await asyncio.to_thread(fleet.elsewhere, host)
        pool: dict[str, runner.Target | str | None] = {}
        for each in requested.targets if requested is not None else ():
            key = each.name or each.said
            if each.runs_unread:
                pool[key] = each.runs_unread
            elif not each.running:
                pool[key] = None
            elif each.unread:
                pool[key] = each.unread
            elif not each.name:
                pool[key] = UNNAMED
            elif not each.address:
                values = {
                    "name": each.name,
                    "status": Line("status", {}, host_flag=host.host_flag),
                    "login": Line("login", {"names": [each.name], "only": NAME}, host_flag=host.host_flag),
                }
                pool[key] = said(login.NO_ADDRESS, values)
            else:
                try:
                    [pool[key]] = await route.targets([each])
                except routes.Unusable:
                    raise
                except routes.Refused as refused:
                    pool[key] = refused.sentence
        for each, why in requested.left if requested is not None else ():
            pool[each.said] = each.runs_unread or ((each.unread or why) if each.running else None)
        try:
            names = await asyncio.to_thread(fleet.listed_names, host.home, ())
        except fleet.Refused as refused:
            names, pool[LISTED], self.uncounted = (), refused.sentence, UNCOUNTED
        try:
            read = (await asyncio.to_thread(fleet.requested, host, names, change=False)).targets if names else ()
        except fleet.Refused as refused:
            read = ()
            pool.update({MACHINE_KEY.format(name=name): refused.sentence for name in names})
        for each in read:
            key = MACHINE_KEY.format(name=each.name)
            try:
                [pool[key]] = await route.targets([each])
            except routes.Unusable:
                raise
            except routes.Refused as refused:
                pool[key] = refused.sentence
        for other, name in others.running:
            pool[f"{name} on {other}"] = ELSEWHERE.format(host=other)
        for other, why in others.unread:
            pool[f"{other}'s machines"] = UNLISTED.format(host=other, why=why)
        self.pool = pool
        return pool

    async def after(self, targets: Sequence[login.Target]) -> dict[str, str]:
        """gh's step and the clones on each of targets at once (steps()), listing with the token gh stored at its
        login, the clones left out where github_username names no account (configure said their line); each failure
        said with the line that does it again, by key."""
        import asyncio

        failed: dict[str, str] = {}

        async def one(target: login.Target) -> None:
            try:
                held = steps()
                named = target.ctx.settings.get("github_username") != ""
                ran = await step.run_steps(target.ctx, held if named else held[:1])
            except Exception as error:
                ran = step.Ran("failed", (), one_line(str(error), None) or type(error).__name__)
            if ran.outcome != "failed":
                return
            deploy = Line("deploy", {"names": [target.name], "tags": TAGS}, host_flag=target.host_flag)
            why = login.full_stop(one_line(ran.why, None) or "no reason was given")
            sentence = said(LATE, {"name": target.name, "why": why, "deploy": deploy})
            report.say(target.ctx.job, target.key, NAME, sentence, _line(deploy))
            failed[target.key] = sentence

        async with asyncio.TaskGroup() as group:
            for target in targets:
                group.create_task(one(target))
        return failed
