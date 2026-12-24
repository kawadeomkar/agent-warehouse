"""Claude, the sign-in queue's first provider (card G12; §16.4): its state read as Remote
Control's step reads it (guest/layer2/remote_control.py's auth and in_the_way), a sign-in wanted where Claude Code is
there, signed out and given no API key, attended through guest/signin/claude.py (cards F16 and F17), a login it made
marked as this product's (`mark`, card J10), and Remote Control started after the last prompt, at once, on each machine
signed in."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence

from ..guest import states
from ..guest.layer2 import claude_settings, remote_control, step
from ..guest.signin import claude
from ..schema import printer
from ..schema.printer import said
from ..schema.words import Line
from ..text import one_line, plain_text
from . import fleet, login, report, routes

NAME = "claude"
TAGS = "claude_code"
NOT_INSTALLED = "{name}: Claude Code is not installed: {deploy} installs it, and {login} then signs it in."
SIGNED_OUT = "{name}: Claude Code is not signed in."
BY_KEY = "{name}: Claude Code uses the vault's Anthropic API key, so no sign-in is wanted there."
SIGNED = "{name}: Claude Code is signed in as {who}."
OFF = "{name}: Claude Code is signed in as {who}; Remote Control is off there on purpose."
NOT_USABLE = (
    "{name}: Claude Code is signed in as {who}, but Remote Control cannot use it: {why} {deploy} starts it then."
)
BLOCKED = "~/.claude/settings.json on it disables Remote Control through {found}."
KEYED = 'it uses an API key from "{source}", which outranks the claude.ai login Remote Control needs.'
METHOD = 'it is signed in through "{method}", and Remote Control needs a claude.ai login on a paid plan.'
NOT_STARTED = "{name}: Claude's sign-in did not start: {why} {login} signs it in later."
LATE = "{name} is signed in to Claude, but starting Remote Control failed: {why} {deploy} starts it."
UNMARKED = "{name} is signed in to Claude, but this product's marker of that login could not be written: {why}"
ENDS = {"signed_in": login.SIGNED_IN, "failed": login.FAILED}
MARKER = states.CLAUDE_MARKER.removeprefix("~/")
MARKER_MODE = "0600"
NO_ACCOUNT = "its Claude login names no account, so no marker records it and a release will leave it."


def steps() -> tuple[step.AnyStep, ...]:
    """The work a Claude sign-in leads to on its machine: Remote Control's step."""
    return (step.held(remote_control.RemoteControl()),)


def _plain(value: object) -> str:
    return one_line(plain_text(str(value or "?")), 100)


async def mark(ctx: step.Context) -> str:
    """The marker of a login this product made on ctx's machine, account's digest of what `claude auth status` names
    after it, written as the machine's account, mode 0600 (§16.10): "", or NO_ACCOUNT where it names none and no
    marker is written. Failed where the status could not be read or the marker was not written."""
    _, status = await remote_control.auth(ctx)
    if not status:
        raise step.Failed("`claude auth status` gave nothing readable after the sign-in")
    if not (made := account(status)):
        return NO_ACCOUNT
    await claude_settings.write_file(ctx, MARKER, MARKER_MODE, f"{made}\n")
    return ""


def account(status: Mapping[str, object]) -> str:
    """The SHA-256 of the account `claude auth status` names and its organization, as the product's marker of a login
    records it, "" where it names no e-mail: a sign-in by hand to the same account matches it too (§16.4)."""
    email, org = status.get("email"), status.get("orgId")
    if not isinstance(email, str) or not email.strip():
        return ""
    return hashlib.sha256(f"{email.strip()}\n{org if isinstance(org, str) else ''}".encode()).hexdigest()


def _line(line: Line) -> str:
    return printer.line(line.verb, dict(line.values), refused=False, host_flag=line.host_flag)


class Claude:
    """Claude's provider (login.Provider), made with the run's host and route, which it does not need."""

    name = NAME

    def __init__(self, host: fleet.Host | None = None, route: routes.Route | None = None) -> None:
        self.host, self.route = host, route

    async def state(self, target: login.Target) -> login.State:
        """How Claude Code is signed in on target, nothing changed: wanted where it is there, signed out and given no
        API key."""
        ctx, name, flag = target.ctx, target.name, target.host_flag
        signs_in = Line("login", {"names": [name], "only": NAME}, host_flag=flag)
        deploy = Line("deploy", {"names": [name], "tags": TAGS}, host_flag=flag)
        binary, status = await remote_control.auth(ctx)
        if not binary:
            sentence = said(NOT_INSTALLED, {"name": name, "deploy": deploy, "login": signs_in})
            return login.State(False, sentence, _line(deploy))
        if status.get("loggedIn") is not True:
            if claude_settings.api_key(ctx.settings) is not None:
                return login.State(False, BY_KEY.format(name=name))
            return login.State(True, SIGNED_OUT.format(name=name), _line(signs_in))
        email, method, plan = (_plain(status.get(field)) for field in ("email", "authMethod", "subscriptionType"))
        who = f"{email} ({method}, {plan} plan)"
        if not remote_control.remote_control_wanted(ctx.settings):
            return login.State(False, OFF.format(name=name, who=who))
        blocked = await remote_control.in_the_way(ctx)
        if remote_control.eligible(status, blocked):
            return login.State(False, SIGNED.format(name=name, who=who))
        if blocked:
            why = BLOCKED.format(found=", ".join(blocked))
        elif status.get("apiKeySource"):
            why = KEYED.format(source=_plain(status.get("apiKeySource")))
        else:
            why = METHOD.format(method=_plain(status.get("authMethod")))
        sentence = said(NOT_USABLE, {"name": name, "who": who, "why": why, "deploy": deploy})
        return login.State(False, sentence, _line(deploy))

    def wanted(self, target: login.Target, facts: login.Facts) -> bool:
        """Whether target's own state, read this run, wants a sign-in."""
        state = facts.states.get(NAME)
        return state is not None and state.wanted

    async def attend(self, target: login.Target) -> login.Ended:
        """`claude auth login` started on target and attended at this computer (claude.start, claude.attend), each end
        said: signed in, skipped (Enter, nobody to ask), failed with why, or stopped with the run."""
        attempt = await claude.start(target.ctx)
        if attempt.signin.state == "waiting":
            found = await claude.attend(attempt, target.run, attended=target.attended)
        else:
            found = attempt.signin
            if found.state == "failed":
                signs_in = Line("login", {"names": [target.name], "only": NAME}, host_flag=target.host_flag)
                why = found.said.removeprefix(f"{target.ctx.machine}: ") or "claude gave no reason"
                sentence = said(NOT_STARTED, {"name": target.name, "why": login.full_stop(why), "login": signs_in})
                report.say(target.ctx.job, target.key, NAME, sentence, _line(signs_in))
                return login.Ended(login.FAILED, sentence)
        if found.state == "cancelled":
            return login.Ended(login.STOPPED if target.ctx.cancelled.is_set() else login.SKIPPED)
        if found.state == "signed_in":
            try:
                told = await mark(target.ctx)
            except step.Failed as failed:
                sentence = UNMARKED.format(name=target.name, why=login.full_stop(one_line(str(failed), None)))
                report.say(target.ctx.job, target.key, NAME, sentence, "")
                return login.Ended(login.FAILED, sentence)
            if told:
                report.say(target.ctx.job, target.key, NAME, f"{target.name}: {told}", "")
        return login.Ended(ENDS.get(found.state, login.FAILED), found.said if found.state == "failed" else "")

    async def after(self, targets: Sequence[login.Target]) -> dict[str, str]:
        """Remote Control started on each of targets at once (steps()); each failure said with the line that starts it
        again, by key."""
        import asyncio

        failed: dict[str, str] = {}

        async def one(target: login.Target) -> None:
            try:
                ran = await step.run_steps(target.ctx, steps())
            except Exception as error:
                ran = step.Ran("failed", (), one_line(str(error), None) or type(error).__name__)
            if ran.outcome != "failed":
                return
            deploy = Line("deploy", {"names": [target.name], "tags": TAGS}, host_flag=target.host_flag)
            why = login.full_stop(one_line(ran.why, None) or "no reason was given")
            sentence = said(LATE, {"name": target.name, "why": why, "deploy": deploy})
            report.say(target.ctx.job, target.key, "remote_control", sentence, _line(deploy))
            failed[target.key] = sentence

        async with asyncio.TaskGroup() as group:
            for target in targets:
                group.create_task(one(target))
        return failed
