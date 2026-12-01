"""A VM released from Claude Code, gh and Tailscale before destroy deletes it (card G14, §16.4): three steps, each
caught and said, none stopping the deletion. Tailscale's device is deleted on this computer, never through the
machine, by the node ID the machine reported held to NODE_ID, and only where its name is the VM's or Tailscale's
-<n> of it that no other VM joins as. Each step answers a Released; asyncio is imported where it is used."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
from collections.abc import Awaitable, Mapping, Sequence
from typing import Any, TypeGuard

from .. import text
from ..guest import remote, states
from ..guest.layer2 import github as gh_step
from ..guest.layer2 import step as layer
from ..guest.layer2 import tailscale as ts_step
from ..secret import Secret
from ..ssh import runner
from ..vendors import proxy, trust
from ..vendors.tailscale import NODE_ID, Denied, NotANodeId, Refused, Tailscale, TailscaleError
from ..vendors.transport import TransportError, Unknown
from ..vpn.tailscale import tailscale_sibling_labels

CLAUDE, GITHUB, TAILSCALE = "Claude Code", "GitHub", "Tailscale"
API = "https://api.tailscale.com"
ADMIN = "https://login.tailscale.com/admin/machines"
UNIT = "/lib/systemd/system/tailscaled.service"
QUICK = runner.Limits(seconds=30.0, silent=None)
SETTLE = 30
PAUSE = 1.0
SHOWN = 200
DIGEST = re.compile(r"[0-9a-f]{64}")
DEVICE_MARKER = states.GITHUB_DEVICE_MARKER.removeprefix("~/")
STOPPED = "Remote Control stopped (its session stays in the Claude app, offline)"
CLAUDE_AUTH = """set -u
if [ "$1" = native ]; then b="$HOME/.local/bin/claude"; [ -x "$b" ] || b=
else b=$(command -v claude) || b=; fi
[ -n "$b" ] || { echo absent; exit 0; }
"$b" auth "$2"
"""
READ = 'cat -- "$HOME/$1" 2>/dev/null || true'
START_DAEMON = '[ -e "$1" ] || { echo absent; exit 0; }; systemctl start tailscaled >/dev/null 2>&1; echo present'
STATUS = ts_step.STATUS
LOGOUT = ("tailscale", "logout")
DAEMON_DOWN = (
    "tailscaled did not answer, so the node could not be logged out: delete its device {where}, or its login stays"
    " valid"
)
LEFT = (
    "its Tailscale device, if it was on your tailnet, stays until you delete it {where} (or a VM built again under its"
    " name joins as {hostname}-1); a GitHub token its sign-in made stays valid until revoked at"
    " https://github.com/settings/applications, under GitHub CLI (which signs out every gh); and Anthropic has no way"
    " to revoke its Claude Code login from outside."
)
OURS = (
    "; the token this project signed it in with stays valid until revoked at https://github.com/settings/applications,"
    " under GitHub CLI - which signs out every gh you have, so destroy does not"
)
VAULT = " (github_token is every VM's, so it is not revoked)"
HAND = (
    "; its token is not one this project recorded making (a sign-in by hand, or one before this version), and stays"
    " valid until revoked - at https://github.com/settings/tokens if it is a personal access token, or under GitHub CLI"
    " at https://github.com/settings/applications, which signs out every gh you have"
)
UNREAD = (
    "its node could not be read ({why}), so it was not logged out: delete its device {where}, or its login stays valid"
)
GONE = (
    "logged out; Tailscale had no such device (HTTP 404) - it was gone already, or is in a tailnet the API credential"
    " does not reach"
)


@dataclasses.dataclass(frozen=True)
class Released:
    """What became of one login: its part (CLAUDE, GITHUB or TAILSCALE), its clause ("" where there was nothing to
    end), and whether something of it is left for the person to do by hand."""

    part: str
    said: str
    left: bool = False


@dataclasses.dataclass(frozen=True)
class Machine:
    """One VM as its release reaches it: the run's job, its Target, the environment of every child, its name, its
    Tailscale machine name (tailscale_hostname), the run's Password for it and its sudo by its path (become_exe)."""

    job: Any
    target: runner.Target
    env: Mapping[str, str]
    name: str
    hostname: str
    password: remote.Password | None = None
    become_exe: str = remote.SUDO

    async def run(
        self, words: Sequence[str], as_root: bool = False, limits: runner.Limits = QUICK
    ) -> runner.Result | remote.NotRun:
        """words run once on the machine, as its user or as root (remote.run_as_root): a NotRun's said, its sentence."""
        if not as_root:
            return await runner.run(self.job, self.target, list(words), None, limits, dict(self.env))
        env, password = dict(self.env), self.password
        found = await remote.run_as_root(
            self.job, self.target, list(words), None, limits, env, password=password, become_exe=self.become_exe
        )
        if isinstance(found, remote.NotRun):
            return dataclasses.replace(found, said=layer.not_run(found, self.target.account, password))
        return found


@dataclasses.dataclass(frozen=True)
class Api:
    """Tailscale's API as this computer reaches it: its address, the certificates' file and the proxy settings, the
    method (tailscale_api_auth_method), the credentials the vault holds (None for each it does not), and the page a
    device is deleted by hand at ("" for Tailscale's own: a tailscale_login_server's)."""

    url: str = API
    tls_ca_file: str | None = None
    network_proxy: str = "environment"
    environ: Mapping[str, str] = dataclasses.field(default_factory=dict, repr=False)
    method: str = "auto"
    token: Secret | None = dataclasses.field(default=None, repr=False)
    client_id: Secret | str | None = dataclasses.field(default=None, repr=False)
    client_secret: Secret | None = dataclasses.field(default=None, repr=False)
    server: str = ""

    @property
    def credential(self) -> str:
        """The credential a device is deleted with: the method, or under auto the token, else the OAuth client, even
        half of one, else none."""
        if self.method != "auto":
            return self.method
        if self.token is not None:
            return "token"
        return "oauth" if self.client_id is not None or self.client_secret is not None else "none"

    @property
    def where(self) -> str:
        return "on your control server" if self.server else f"at {ADMIN}"


def _sh(script: str, *words: str) -> list[str]:
    return ["sh", "-c", script, "sh", *words]


def _done(result: object) -> TypeGuard[runner.Done]:
    return isinstance(result, runner.Done) and result.status == 0


def _failure(result: runner.Result | remote.NotRun) -> str:
    return result.said if isinstance(result, remote.NotRun) else ts_step.failure(result)


def _why(result: runner.Result | remote.NotRun) -> str:
    said = text.one_line(getattr(result, "said", "") or "", 300) if isinstance(result, runner.Done) else ""
    return said or (_failure(result) if not isinstance(result, runner.Done) else "no reason given")


def _unread(result: runner.Result | remote.NotRun | None, said: str) -> str:
    """Why a read failed: said where its command ended well yet answered nothing readable, else how it ended."""
    return said if result is None or _done(result) else _failure(result).rstrip(".")


def left(api: Api, hostname: str) -> str:
    """What is left of a VM deleted unreleased, for the person to remove by hand."""
    return LEFT.format(where=api.where, hostname=hostname)


def said(released: Sequence[Released]) -> tuple[str, bool]:
    """The VM's release in one sentence, and whether anything of it is left to do by hand."""
    parts = [f"{each.part}: {each.said}" for each in released if each.said]
    if not parts:
        return "Released - it had nothing signed in to end.", False
    return f"Released - {'; '.join(parts)}.", any(each.left for each in released)


async def caught(part: str, step: Awaitable[Released]) -> Released:
    """step's Released, or its failure said: a release that fails never stops the deletion (§16.4)."""
    try:
        return await step
    except Exception as error:
        return Released(part, f"could not be released ({text.one_line(str(error), 300).rstrip('.')})", True)


async def claude(machine: Machine, stopped: Sequence[str], service: str, method: str) -> Released:
    """Remote Control's units, stopped already (stopped), said; then claude, found as its install method puts it
    (remote_control.py's AUTH), signed out as the machine's user."""
    clauses = [STOPPED] if f"{service}.service" in stopped else []
    found = await machine.run(_sh(CLAUDE_AUTH, method, "status"))
    lines = found.lines if isinstance(found, runner.Done) else ()
    if lines == ("absent",) and _done(found):
        return Released(CLAUDE, "; ".join(clauses))
    try:
        status = json.loads("\n".join(lines)) if lines and lines[0].startswith("{") else None
    except ValueError:
        status = None
    if not (isinstance(status, dict) and isinstance(status.get("loggedIn"), bool)):
        why = _unread(found, "it gave no JSON")
        clauses.append(f"its login could not be read ({why}), so claude was not signed out")
        return Released(CLAUDE, "; ".join(clauses), True)
    if status["loggedIn"]:
        out = await machine.run(_sh(CLAUDE_AUTH, method, "logout"))
        clauses.append("signed out" if _done(out) else f"could not sign out ({_why(out).rstrip('.')})")
    return Released(CLAUDE, "; ".join(clauses))


async def github(machine: Machine, vault_token: Secret | None) -> Released:
    """gh signed out as the machine's user, its token never revoked: said by whose token it held."""
    found = await machine.run(_sh(gh_step.FIND))
    if not (_done(found) and list(found.lines) in (["found"], ["absent"])):
        raise ValueError(f"gh could not be looked for on the machine: {_failure(found)}")
    if found.lines == ("absent",):
        return Released(GITHUB, "")
    held = await machine.run(_sh(gh_step.STORED))
    words = dict(line.split(" ", 1) for line in getattr(held, "lines", ()) if " " in line) if _done(held) else {}
    stored = words.get("digest", "")
    if set(words) != {"kind", "digest"} or not (stored == "none" or DIGEST.fullmatch(stored)):
        why = _unread(held, "its digest is not one")
        return Released(GITHUB, f"the token gh holds could not be read ({why}), so gh was not signed out", True)
    if stored == "none":
        return Released(GITHUB, "")
    marker = await machine.run(_sh(READ, DEVICE_MARKER))
    mark = marker.lines[0].strip() if _done(marker) and marker.lines else ""
    vault = vault_token is not None and hashlib.sha256(vault_token.reveal().encode()).hexdigest() == stored
    ours = DIGEST.fullmatch(mark) is not None and mark == stored and not vault
    out = await machine.run(list(gh_step.LOGOUT))
    clause = "gh signed out" if _done(out) else f"gh could not sign out ({_why(out).rstrip('.')})"
    return Released(GITHUB, clause + (OURS if ours else VAULT if vault else HAND), ours or not vault)


async def _settled(machine: Machine):
    """tailscale status --json, as root, read until it is not NoState, a second apart, for SETTLE reads at most."""
    import asyncio

    for attempt in range(SETTLE):
        result = await machine.run(STATUS, as_root=True)
        if not isinstance(result, runner.Done) or result.status != 0:
            return result, None
        try:
            state = json.loads("\n".join(result.lines))
        except ValueError:
            return result, None
        if not isinstance(state, dict):
            return result, None
        if state.get("BackendState", "NoState") != "NoState" or attempt == SETTLE - 1:
            return result, state
        await asyncio.sleep(PAUSE)
    return None, None


async def tailscale(machine: Machine, api: Api, others: Sequence[str]) -> Released:
    """The node logged out on the machine, a sign-in under way ended with it, then its device deleted here (device)."""
    import asyncio

    daemon = await machine.run(_sh(START_DAEMON, UNIT), as_root=True)
    if not (_done(daemon) and daemon.lines in (("present",), ("absent",))):
        why = _unread(daemon, "it said neither present nor absent")
        return Released(TAILSCALE, UNREAD.format(why=why, where=api.where), True)
    result, state = await _settled(machine)
    if state is None:
        if not isinstance(result, runner.Done) or result.status == 0:
            return Released(TAILSCALE, UNREAD.format(why=_unread(result, "it gave no JSON"), where=api.where), True)
        if daemon.lines == ("present",):
            return Released(TAILSCALE, DAEMON_DOWN.format(where=api.where), True)
        return Released(TAILSCALE, "")
    joined = state.get("HaveNodeKey") is True
    pending = bool(state.get("AuthURL"))
    me = state.get("Self") if isinstance(state.get("Self"), dict) else {}
    node = me.get("ID") if isinstance(me.get("ID"), str) else ""
    if not joined and not pending:
        return Released(TAILSCALE, "")
    out = await machine.run(LOGOUT, as_root=True)
    if not joined:
        if _done(out):
            return Released(TAILSCALE, "its sign-in under way was ended")
        return Released(TAILSCALE, f"its sign-in under way could not be ended ({_why(out).rstrip('.')})", True)
    if not _done(out):
        why = _why(out).rstrip(".")
        return Released(TAILSCALE, f"its node could not be logged out ({why}): delete its device {api.where}", True)
    if api.credential == "none":
        return Released(
            TAILSCALE,
            f"logged out; its device stays in your tailnet until you delete it {api.where}, or a VM built again under"
            f" its name joins as {machine.hostname}-1",
            True,
        )
    siblings = tailscale_sibling_labels(list(others), machine.hostname, machine.name)
    clause, kept = await asyncio.to_thread(device, api, node, machine.hostname, siblings)
    return Released(TAILSCALE, clause, kept)


def _named(found: str, hostname: str, siblings: Sequence[str]) -> str:
    """Why a device named found is not this VM's to delete, "" where it is: the VM's machine name or Tailscale's -<n>
    of it, a name no other VM joins as."""
    own = hostname.lower()
    named = re.fullmatch(re.escape(own) + r"(-[0-9]+)?", found) is not None
    shown = f"the device under the ID the VM reported is named {json.dumps(found)}"
    if found != own and found in siblings:
        return f"{shown}, the name another VM of yours joins as, so it may be that VM's"
    if named and own in siblings:
        return f"{shown}, a name another VM of yours may join as too, so it may be that VM's"
    if not named:
        return f"{shown}, not {json.dumps(hostname)}, so it is not this VM's"
    return ""


def _answered(error: TailscaleError | TransportError, credential: str) -> str:
    status = getattr(error, "status", 0)
    if isinstance(error, Denied) and status == 403:
        who = "OAuth client" if credential == "oauth" else "API access token"
        return (
            f"Tailscale refused the call (HTTP 403): the {who} may not delete this device - an OAuth client only those"
            " with its tags"
        )
    if isinstance(error, (Denied, Refused)):
        reason = text.one_line(getattr(error, "reason", "") or "", SHOWN) or "no reason given"
        return f"Tailscale answered HTTP {status}: {reason}"
    return f"Tailscale's API could not be reached ({text.one_line(str(error), 300).rstrip('.')})"


def _bearer(api: Api, client: Tailscale) -> tuple[Secret | None, str]:
    """The bearer a device is deleted with, or why there is none."""
    if api.credential == "token":
        return (api.token, "") if api.token is not None else (None, "no API access token is set (tailscale_api_token)")
    if api.client_id is None or api.client_secret is None:
        return None, "the OAuth client needs both tailscale_oauth_client_id and tailscale_oauth_client_secret"
    try:
        return client.access_token(api.client_id, api.client_secret), ""
    except (TailscaleError, TransportError) as error:
        return None, f"Tailscale refused the OAuth client (HTTP {getattr(error, 'status', '?')})"


def device(api: Api, node: object, hostname: str, siblings: Sequence[str]) -> tuple[str, bool]:
    """The node's device deleted through Tailscale's API on this computer, where it is the VM's (_named): the clause
    said, and whether the device is left to delete by hand. Blocking."""
    by_hand = f": delete it {api.where}"
    if not isinstance(node, str) or not NODE_ID.fullmatch(node):
        why = str(NotANodeId(node)).rstrip(".")
        return f"logged out, but its device was not deleted - {why}{by_hand}", True
    try:
        chosen = proxy.choose(api.network_proxy, api.environ, api.url)
        client = Tailscale(api.url, tls_ca_file=api.tls_ca_file, proxy=chosen)
    except (trust.Unusable, ValueError) as error:
        why = f"Tailscale's API could not be reached ({text.one_line(str(error), 300).rstrip('.')})"
        return f"logged out, but its device was not deleted - {why}{by_hand}", True
    with client:
        bearer, why = _bearer(api, client)
        if bearer is None:
            return f"logged out, but its device was not deleted - {why}{by_hand}", True
        try:
            found = client.device(bearer, node)
        except (NotANodeId, TailscaleError, TransportError) as error:
            return f"logged out, but its device was not deleted - {_answered(error, api.credential)}{by_hand}", True
        if found is None:
            return GONE, False
        label = (found.name or found.hostname).lower().split(".")[0]
        why = _named(label, hostname, siblings)
        if why:
            return (
                f"logged out, but its device was not deleted - {why}; find this VM's own device {api.where} and"
                " delete it",
                True,
            )
        try:
            deleted = client.delete_device(bearer, node)
        except (Unknown, Refused) as error:
            try:
                deleted = client.device(bearer, node) is None
            except (TailscaleError, TransportError):
                deleted = False
            if not deleted:
                return f"logged out, but its device was not deleted - {_answered(error, api.credential)}{by_hand}", True
        except (TailscaleError, TransportError) as error:
            return f"logged out, but its device was not deleted - {_answered(error, api.credential)}{by_hand}", True
        return ("removed from your tailnet", False) if deleted else (GONE, False)
