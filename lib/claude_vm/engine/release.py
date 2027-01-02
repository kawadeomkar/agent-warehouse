"""A machine released from Claude Code, gh and Tailscale: a VM before destroy deletes it (card G14), each step caught
and said, none stopping the deletion, its Tailscale device deleted here by the node ID held to NODE_ID under its own
name alone; and a listed machine by `aw release` (card J13, run_machine), its marker decided first, then only the
logins its markers record, Remote Control's units, its alias, the account aw-auto it made (card L20d), the marker,
nothing uninstalled, and this fleet's controllers' key lines (card J13a; §16.4)."""

from __future__ import annotations

import dataclasses
import hashlib
import ipaddress
import json
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeGuard

from .. import text
from ..fleet import overrides, registry
from ..guest import keylines, marker, remote, states
from ..guest import keys as ssh_keys
from ..guest.layer2 import github as gh_step
from ..guest.layer2 import step as layer
from ..guest.layer2 import tailscale as ts_step
from ..runs.stages import Declared, Stage, Step
from ..schema.printer import line
from ..schema.printer import said as filled
from ..schema.words import EXITS, Line
from ..secret import Secret
from ..ssh import runner
from ..vendors import proxy, trust
from ..vendors.tailscale import NODE_ID, Denied, NotANodeId, Refused, Tailscale, TailscaleError
from ..vendors.transport import TransportError, Unknown
from ..vpn.tailscale import tailscale_label, tailscale_sibling_labels
from . import adoption, aliases, confirm, fleet, fleet_keys, report, routes, runlocks

if TYPE_CHECKING:
    from ..fleet import record
    from ..runs.attached import Context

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
METHOD = "claude_code_install_method"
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
FLEET = (
    " (a token this fleet signed its VMs in with - the controller's GitHub login, its GitHub App's token or a"
    " github_token - so it is not revoked)"
)
HAND = (
    "; its token is not one this project recorded making (a sign-in by hand), and stays"
    " valid until revoked - at https://github.com/settings/tokens if it is a personal access token, or under GitHub CLI"
    " at https://github.com/settings/applications, which signs out every gh you have"
)
UNREAD = (
    "its node could not be read ({why}), so it was not logged out: delete its device {where}, or its login stays valid"
)
UNSEEN = (
    "logged out; its device stays in your tailnet, since the VMs of {hosts} were not read to tell theirs from it:"
    " delete it {where} once you have seen it is not one of theirs"
)
GONE = (
    "logged out; Tailscale had no such device (HTTP 404) - it was gone already, or is in a tailnet the API credential"
    " does not reach"
)


@dataclasses.dataclass(frozen=True)
class Released:
    """What became of one login: its part (CLAUDE, GITHUB or TAILSCALE), its clause ("" where there was nothing to
    end), whether something of it is left for the person to do by hand, and whether its step failed."""

    part: str
    said: str
    left: bool = False
    failed: bool = False


@dataclasses.dataclass(frozen=True)
class Machine:
    """One VM as its release reaches it: the run's job, its Target, the environment of every child, its name, its
    Tailscale machine name (tailscale_hostname), the run's Password for it, its sudo by its path (become_exe), what
    its sentences call it (kind: a VM, or a machine machines.yml lists) and the account its acts not as root are made
    as through that sudo where its Target logs in as another (person, a controller's, card L88)."""

    job: Any
    target: runner.Target
    env: Mapping[str, str]
    name: str
    hostname: str
    password: remote.Password | None = None
    become_exe: str = remote.SUDO
    kind: str = "VM"
    person: str = ""

    async def run(
        self, words: Sequence[str], as_root: bool = False, limits: runner.Limits = QUICK
    ) -> runner.Result | remote.NotRun:
        """words run once on the machine, as its user or as root (remote.run_as_root), as person through the user's sudo
        where one is given (a controller's reach of a VM's automation account): a NotRun's said, its sentence."""
        if not as_root:
            given = remote.person_command(words, self.person, self.become_exe) if self.person else list(words)
            return await runner.run(self.job, self.target, given, None, limits, dict(self.env))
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
        return Released(part, f"could not be released ({text.one_line(str(error), 300).rstrip('.')})", True, True)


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
    """gh signed out as the machine's user, its token never revoked: said by whose token it held, the one gh-login
    records (not github_token's now) as one the fleet signed its VMs in with."""
    found = await machine.run(_sh(gh_step.FIND))
    if not (_done(found) and list(found.lines) in (["found"], ["absent"])):
        raise ValueError(f"gh could not be looked for on the machine: {_failure(found)}")
    if found.lines == ("absent",):
        return Released(GITHUB, "")
    held = await machine.run(_sh(gh_step.STORED))
    words = dict(each.split(" ", 1) for each in getattr(held, "lines", ()) if " " in each) if _done(held) else {}
    stored = words.get("digest", "")
    if set(words) != {"kind", "digest"} or not (stored == "none" or DIGEST.fullmatch(stored)):
        why = _unread(held, "its digest is not one")
        return Released(GITHUB, f"the token gh holds could not be read ({why}), so gh was not signed out", True)
    if stored == "none":
        return Released(GITHUB, "")
    device, login = [await machine.run(_sh(READ, path)) for path in (DEVICE_MARKER, gh_step.MARKER)]
    mark, signed = (each.lines[0].strip() if _done(each) and each.lines else "" for each in (device, login))
    vault = vault_token is not None and hashlib.sha256(vault_token.reveal().encode()).hexdigest() == stored
    ours = DIGEST.fullmatch(mark) is not None and mark == stored and not vault
    given = DIGEST.fullmatch(signed) is not None and signed == stored and not (vault or ours)
    out = await machine.run(list(gh_step.LOGOUT))
    clause = "gh signed out" if _done(out) else f"gh could not sign out ({_why(out).rstrip('.')})"
    whose = OURS if ours else VAULT if vault else FLEET if given else HAND
    return Released(GITHUB, clause + whose, whose in (OURS, HAND))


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


async def tailscale(
    machine: Machine,
    api: Api,
    siblings: Sequence[str],
    marked: str | None = None,
    daemon: str = "",
    logout: Sequence[str] = LOGOUT,
    unseen: Sequence[str] = (),
) -> Released:
    """The node logged out on the machine, a sign-in under way ended, then its device deleted here (device) unless one
    of siblings, the names other VMs join as (siblings_of); marked, a listed machine's joined marker's first line (card
    J13), a login it does not record left, one it records failed where tailscale does not answer; daemon, tailscaled's
    unit as its release found it, never started; logout, its command as root (LOGOUT, or detached: LATER); unseen, the
    hosts whose VMs were not read, its device then kept and said (UNSEEN, card L46r)."""
    import asyncio

    if not daemon:
        started = await machine.run(_sh(START_DAEMON, UNIT), as_root=True)
        if not (_done(started) and started.lines in (("present",), ("absent",))):
            why = _unread(started, "it said neither present nor absent")
            return Released(TAILSCALE, UNREAD.format(why=why, where=api.where), True)
        daemon = started.lines[0]
    result, state = await _settled(machine)
    if state is None:
        if not isinstance(result, runner.Done) or result.status == 0:
            return Released(TAILSCALE, UNREAD.format(why=_unread(result, "it gave no JSON"), where=api.where), True)
        if daemon == "present" or marked:
            return Released(TAILSCALE, DAEMON_DOWN.format(where=api.where), True)
        return Released(TAILSCALE, "")
    joined = state.get("HaveNodeKey") is True
    pending = bool(state.get("AuthURL"))
    me = state.get("Self") if isinstance(state.get("Self"), dict) else {}
    node = me.get("ID") if isinstance(me.get("ID"), str) else ""
    if not joined and not pending:
        return Released(TAILSCALE, "")
    if marked is not None and not _made(marked, joined, pending, str(me.get("PublicKey") or "")):
        return Released(TAILSCALE, OWNERS.format(what="its node's login"))
    out = await machine.run(logout, as_root=True)
    later = tuple(logout) != LOGOUT
    if not joined:
        if _done(out):
            return Released(TAILSCALE, "its sign-in under way was ended")
        return Released(TAILSCALE, f"its sign-in under way could not be ended ({_why(out).rstrip('.')})", True)
    if not _done(out):
        why = _why(out).rstrip(".")
        return Released(TAILSCALE, f"its node could not be logged out ({why}): delete its device {api.where}", True)
    if api.credential == "none":
        again = "a VM built again under its name" if machine.kind == "VM" else "the machine, should it join again,"
        clause = (
            f"logged out; its device stays in your tailnet until you delete it {api.where}, or {again} joins as"
            f" {machine.hostname}-1"
        )
        return Released(TAILSCALE, _later(clause) if later else clause, True)
    if unseen:
        clause = UNSEEN.format(hosts=", ".join(unseen), where=api.where)
        return Released(TAILSCALE, _later(clause) if later else clause, True)
    plain = tailscale_label(machine.name)
    clause, kept = await asyncio.to_thread(device, api, node, machine.hostname, list(siblings), machine.kind, plain)
    return Released(TAILSCALE, _later(clause) if later else clause, kept)


def _later(clause: str) -> str:
    """A logout's clause where the logout was started detached (LATER), its device's part kept."""
    return f"{LATER}; {re.sub(r'^logged out(, but|;) ', '', clause)}"


def _made(marked: str, joined: bool, pending: bool, key: str) -> bool:
    """Whether the node's login is the one this project made, as the Tailscale step holds it (login_ours): its node
    key the joined marker's, or a sign-in its marker says is pending, under way or ended."""
    if marked == ts_step.PENDING:
        return pending or joined
    return joined and bool(key) and marked == key


def _named(found: str, hostname: str, siblings: Sequence[str], kind: str = "VM", plain: str = "") -> str:
    """Why a device named found is not this VM's (or machine's, kind) to delete, "" where it is: its machine name, the
    one made from its name alone (plain, which it joined under before it was given another), or Tailscale's -<n> of
    either, a name no other VM joins as."""
    mine = {hostname.lower(), plain} - {""}
    named = [each for each in mine if re.fullmatch(re.escape(each) + r"(-[0-9]+)?", found)]
    shown = f"the device under the ID the {kind} reported is named {json.dumps(found)}"
    if found not in mine and found in siblings:
        return f"{shown}, the name another VM of yours joins as, so it may be that VM's"
    if any(each in siblings for each in named):
        return f"{shown}, a name another VM of yours may join as too, so it may be that VM's"
    if not named:
        return f"{shown}, not {json.dumps(hostname)}"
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


def device(
    api: Api, node: object, hostname: str, siblings: Sequence[str], kind: str = "VM", plain: str = ""
) -> tuple[str, bool]:
    """The node's device deleted through Tailscale's API on this computer, where it is the VM's (or machine's, kind:
    _named): the clause said, and whether the device is left to delete by hand. Blocking."""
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
        why = _named(label, hostname, siblings, kind, plain)
        if why:
            return (
                f"logged out, but its device was not deleted - {why}; find this {kind}'s own device {api.where} and"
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


def method_of(host: fleet.Host) -> str:
    """How Claude Code is installed on host's machines (claude_code_install_method), as remote_control.py names it."""
    from ..guest.layer2 import remote_control

    found = host.values.get(METHOD)
    return str((found.value if found is not None else "") or remote_control.OPTIONS[METHOD])


def api_of(host: fleet.Host) -> Api:
    """Tailscale's API as host's settings and vault reach it."""
    values = {name: found.value for name, found in host.values.items()}
    secrets = host.secrets
    return Api(
        url=API,
        tls_ca_file=str(values.get("tls_ca_file") or "") or None,
        network_proxy=str(values.get("network_proxy") or "environment"),
        environ=dict(host.environ),
        method=str(values.get("tailscale_api_auth_method") or "auto"),
        token=secrets.get("tailscale_api_token"),
        client_id=secrets.get("tailscale_oauth_client_id"),
        client_secret=secrets.get("tailscale_oauth_client_secret"),
        server=str(values.get("tailscale_login_server") or ""),
    )


def hostname_of(host: fleet.Host, name: str) -> str:
    """name's Tailscale machine name: its tailscale_hostname (fleet.own_values), or the default computed from its
    name."""
    found = fleet.own_values(host, name).get(HOSTNAME)
    if found is None or (found.layer == overrides.DEFAULT and found.value is None):
        return registry.tailnet_label(machine=name)
    return str(found.value or "") or registry.tailnet_label(machine=name)


def siblings_of(host: fleet.Host, name: str, others: Sequence[str]) -> list[str]:
    """The machine names the fleet's other VMs and listed machines join as: others' by their names alone; each row the
    fleet keeps for any but name (Host.own), one of no machine others names among them; and others' made as name's is
    from its name (vpn/tailscale.py's tailscale_sibling_labels), where that holds its name or the run gave it (--set),
    which may be every VM's."""
    hostname, given = hostname_of(host, name), host.values.get(HOSTNAME)
    typed = given is not None and given.layer == overrides.RUN
    patterned = typed or tailscale_label(name) in hostname.lower()
    made = tailscale_sibling_labels(list(others), hostname, name) if patterned else []
    kept = [str(rows[HOSTNAME]) for key, rows in host.own.items() if HOSTNAME in rows and key != f"{host.name}/{name}"]
    return sorted({*made, *map(tailscale_label, (*others, *kept))} - {""})


def service_of(host: fleet.Host) -> str:
    """Remote Control's unit on host's machines (claude_code_remote_control_service), as remote_control.py names it."""
    from ..guest.layer2 import remote_control

    found = host.values.get(remote_control.SERVICE)
    return remote_control.unit({} if found is None else {remote_control.SERVICE: found.value})


HOSTNAME = "tailscale_hostname"
MATTER = "release"
STAGE = "release"
FIND, MARKER_READ, UNITS_STEP, ALIAS_STEP, UNMARK = "find", "marker", "remote-control", "alias", "unmark"
CLAUDE_STEP, KEY_STEP, GITHUB_STEP, TAILSCALE_STEP = "claude", "claude-key", "github", "tailscale"
LINES_STEP = "key-lines"
ACCOUNT_STEP = "automation-account"
CONTROLLERS = "This fleet's control VMs' key lines"
AUTOMATION = "The automation account aw-auto"
API_KEY = "Claude Code's API key"
SUDO = remote.SUDO
UNITS = "/etc/systemd/system"
MARKERS = ts_step.OPTIONS["tailscale_marker_dir"]
CLAUDE_MARKER = states.CLAUDE_MARKER.removeprefix("~/")
GITHUB_MARKERS = tuple(each.removeprefix("~/") for each in (states.GITHUB_MARKER, states.GITHUB_DEVICE_MARKER))
FORGET = 'rm -f -- "$HOME/$1"'
FORGET_ROOT = 'rm -f -- "$1/$2"'
READ_ROOT = 'cat -- "$1/$2" 2>/dev/null || true'
CONNECTION = 'printf "%s\\n" "${SSH_CONNECTION:-}"'
DETACHED = (
    'rm -f -- "$1/$2" || exit 1; ts=$(command -v tailscale) || exit 1; if [ "$(id -u)" = 0 ] && command -v systemd-run'
    ' >/dev/null 2>&1; then exec systemd-run --quiet --collect --on-active="$3" "$ts" logout; fi; setsid sh -c'
    ' \'sleep "$1"; exec "$2" logout\' sh "$3" "$ts" </dev/null >/dev/null 2>&1 &'
)
LOGOUT_AFTER = 2
LATER = (
    "its logout was started to run once this run has its answer, since it ends the connection over the tailnet this"
    " run came in by"
)
HELD = (
    "left signed in, since a step above failed and this run came in over its tailnet: {line} reaches it again, then"
    " logs it out"
)
UNPARSED = (
    "~/.claude/settings.json names ANTHROPIC_API_KEY but could not be read as JSON, so it may still hold the vault's"
    " key: its marker stays; fix the file, then release it again"
)
CLAUDE_GONE = (
    "no claude was found to end the login its marker records (claude_code_install_method {method}): its login stays"
    " in ~/.claude, and the marker with it; install Claude Code again or remove ~/.claude/.credentials.json by hand,"
    " then release it again"
)
GH_GONE = (
    "no gh was found to end the login its marker records: the token stays in ~/.config/gh, and the marker with it;"
    " install gh again and release it again, or run gh auth logout --hostname github.com --no-revoke by hand (a gh"
    " before 2.106.0 takes no --no-revoke, and its plain logout revokes nothing)"
)
DAEMON_STATE = (
    '[ -e "$1" ] || { echo absent; exit 0; }; systemctl show tailscaled --property=ActiveState 2>/dev/null'
    ' | sed -n "s/^ActiveState=//p"'
)
TAILNETS = (ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48"))
UNTOUCHED = "no marker of this project's records a login of its node, so Tailscale is left untouched"
TS_STOPPED = (
    "tailscaled is stopped, so its node, the login this project made, was not logged out (a release never starts it):"
    " start tailscaled and release it again, or delete its device {where}"
)
VAULT_LISTED = " (github_token is the fleet's, so it is not revoked)"
UNTOLD = (
    "its login names no account, so it cannot be told from the one this project made: it is left, and its marker"
    " ~/{path} with it"
)
KEY_TAKEN = "the vault's ANTHROPIC_API_KEY taken out of ~/.claude/settings.json"
KEY_OWNERS = (
    "the ANTHROPIC_API_KEY in ~/.claude/settings.json is not one this project wrote (no marker of its records it), so"
    " it is left"
)
KEPT_MARKER = (
    "{name}: its adoption marker, {path}, stays, since the release failed for {parts}: {line} goes on from it."
)
NO_MARKER = "{m}: it carries no adoption marker of any fleet, so nothing of a marker is removed."
TYPED_GO = "{held} Released by its name typed."
CONFIRMED_GO = "{held} Released by --confirm, which names it."
NOT_RELEASED = " Nothing was released."
TERMINAL_WAY = " Only a person releases it from that marker: run {line} at a terminal and type {m} when it asks."
AGENT_WAY = " An agent's tool never releases it from that marker: run {line} at a terminal and type {m} when it asks."
NOT_FINISHING = " A release never finishes it: "
ASK = (
    "{held}Releasing {name} ends the logins this project made on it (each one its marker records), takes off Remote"
    " Control's units, and removes its SSH alias and its adoption marker, {path}{lines}: nothing is uninstalled.\nType"
    " {name} to release it, or press Enter to leave it:"
)
ASK_ACCOUNT = (
    ", and, through {user}'s sudo before the marker, the automation account aw-auto{where}: its sudo rule and keys"
    " first, then its processes, every file of it in /tmp, /var/tmp and /dev/shm, and itself with its home"
)
WHERE_MADE = " where agent-warehouse made one"
DROPPED = "removed, with its home and its sudo rule ({swept} of its files swept from /tmp, /var/tmp and /dev/shm)"
NO_ACCOUNT = "none was on it"
NOT_OURS = "one is on it that agent-warehouse did not make, so it is left as it is"
PASSWD = "/etc/passwd"
PASSWD_READ = 'grep -e "^aw-auto:" -- "$1"; [ "$?" -lt 2 ]'
ACCOUNT_LEFT = "not removed ({why}): {line} tries again"
ASK_LINES = (
    ", and then the key lines of this fleet's {count} control VM(s) from every file its sshd reads for the account"
)
OWN_ONLY = (
    "{name}: no login was ended and its marker stays, since a release takes only this fleet's control VMs' key lines"
    " whatever its marker says; this fleet's control VMs' key lines: {clause}."
)
DECLINED = "Nothing was released: the release was not confirmed."
UNASKED = "Nothing was released: the release was not confirmed. With no terminal to ask at, {line} answers it."
STALE = "{name}: its marker changed while the question was asked, so it is decided again."
UNREACHED = "{name}: not reached ({why}), so nothing on it was released: {line} tries again once it answers."
HALTED = (
    "{name}: the run stopped, so its release began no further step, and what it had not done stays as it was (its"
    " marker too, where it was not yet removed)."
)
UNFILED = (
    "{name}: no host key of it is filed here, so it is not reached and nothing on it was released: {deploy} at a"
    " terminal files its key."
)
OWNERS = "{what} is not one this project made (no marker of its records it), so it is left"
UNMARKED = "Removed its adoption marker, {path}."
UNMARK_FAILED = "{name}: its adoption marker, {path}, was not removed ({why}): remove it as root by hand."
UNMARK_CHANGED = (
    "{name}: its adoption marker, {path}, changed during this release ({now} now), so it was left as it is: the party"
    " that wrote it holds the machine."
)
LEFT_INSTALLED = (
    "Left on {name}, as release uninstalls nothing: the packages its deploys installed, Docker and containerd running"
    " and Tailscale's daemon among them; the third-party apt sources with their keys in /etc/apt/sources.list.d/ and"
    " /etc/apt/preferences.d/; the sshd drop-ins in /etc/ssh/sshd_config.d/, the sysctl in /etc/sysctl.d/, the PATH"
    " files in /etc/profile.d/, /etc/environment, /etc/tmux.conf, /etc/default/tailscaled and tailscaled's drop-ins in"
    " /etc/systemd/system/tailscaled.service.d/; its hostname, time zone, sudo rules and cloud-init settings in"
    " /etc/hostname, /etc/timezone, /etc/localtime, /etc/sudoers.d/ and /etc/cloud/cloud.cfg.d/; /usr/local/bin's"
    " files and /usr/local/lib/agent-warehouse/; the account's membership of the docker group; Claude Code, the"
    " settings this project manages in ~/.claude/settings.json, ~/.claude/CLAUDE.md, ~/.gitconfig, ~/.ansible/tmp and"
    " the checkouts in its home; and /var/lib/agent-warehouse/, which keeps tailscale-installed. Remove any of them by"
    " hand."
)


@dataclasses.dataclass(frozen=True)
class Letting:
    """What release does of a machine by its marker (letting): its state, whether it goes on, its sentence ("" for
    none) and its exit status."""

    state: adoption.State
    go: bool
    sentence: str
    exit: int


def letting(
    fleet_id: str,
    read: marker.Absent | marker.Fields | marker.Unreadable,
    asked: adoption.Asked,
    *,
    machine: str,
    party: adoption.Party | None = None,
    confirmed: bool = False,
) -> Letting:
    """A listed machine's release decided by its marker read (adoption.decide first): this fleet's, or none (said),
    goes on; another fleet's, a controller's or an unreadable one goes on by its name typed alone (confirmed: given by
    --confirm, said so), and is refused otherwise with both values and the way at a terminal; one party's retire has
    still to finish, refused whatever was asked, with the retire's ways (card J16). Raises as decide."""
    decision = adoption.decide(fleet_id, read, asked, machine=machine)
    if party is not None and adoption.finishing(party, read, machine=machine):
        deploy = Line("deploy", {"names": [machine]}, host_flag="")
        values = {"m": machine, "mf": party.fleet, "mc": party.retiring, "line": deploy, "retire": adoption.RETIRE}
        text = adoption.RETIRING_HELD + NOT_RELEASED + NOT_FINISHING + adoption.RETIRING_WAY
        return Letting(decision.state, False, filled(text, values), EXITS["machine_refused"])
    if decision.state is adoption.State.THIS:
        return Letting(decision.state, True, "", EXITS["done"])
    if decision.state is adoption.State.ABSENT:
        return Letting(decision.state, True, NO_MARKER.format(m=machine), EXITS["done"])
    why = getattr(read, "reason", "")
    again = Line("release", {"name": machine}, host_flag="")
    values = {"m": machine, "rf": fleet_id, "path": marker.PATH, "line": again}
    if why in adoption.IN_THE_WAY:
        held = filled(adoption.IN_THE_WAY_HELD[why], values)
    else:
        held = adoption.status_line(fleet_id, read, machine=machine) or ""
    if asked is adoption.Asked.TYPED:
        went = CONFIRMED_GO if confirmed else TYPED_GO
        return Letting(decision.state, True, went.format(held=held), EXITS["done"])
    way = AGENT_WAY if asked is adoption.Asked.AGENT else TERMINAL_WAY
    return Letting(decision.state, False, held + NOT_RELEASED + filled(way, values), EXITS["machine_refused"])


def _first(result: runner.Result | remote.NotRun, what: str) -> str:
    """The first line a read of a marker gave, stripped ("" for none); ValueError where the read failed."""
    if not _done(result):
        raise ValueError(f"{what} could not be read on the machine: {_failure(result)}")
    return result.lines[0].strip() if result.lines else ""


async def _forget(machine: Machine, path: str) -> None:
    gone = await machine.run(_sh(FORGET, path))
    if not _done(gone):
        raise ValueError(f"~/{path} could not be removed on the machine: {_failure(gone)}")


async def claude_made(machine: Machine, method: str) -> Released:
    """claude signed out only where its login is the one its marker records (signin_claude.account's digest), the
    marker removed then, or where nothing or another login is signed in; a login naming no account left with its
    marker, said. Failed where it could not be read or signed out."""
    from .signin_claude import account

    found = await machine.run(_sh(CLAUDE_AUTH, method, "status"))
    lines = found.lines if isinstance(found, runner.Done) else ()
    recorded = _first(await machine.run(_sh(READ, CLAUDE_MARKER)), f"~/{CLAUDE_MARKER}")
    if lines == ("absent",) and _done(found):
        return Released(CLAUDE, CLAUDE_GONE.format(method=method), True, True) if recorded else Released(CLAUDE, "")
    try:
        status = json.loads("\n".join(lines)) if lines and lines[0].startswith("{") else None
    except ValueError:
        status = None
    if not (isinstance(status, dict) and isinstance(status.get("loggedIn"), bool)):
        why = _unread(found, "it gave no JSON")
        return Released(CLAUDE, f"its login could not be read ({why}), so claude was not signed out", True, True)
    signed_in, made = status["loggedIn"], account(status)
    if signed_in and recorded and not made:
        return Released(CLAUDE, UNTOLD.format(path=CLAUDE_MARKER), True)
    clause = ""
    if signed_in and (not recorded or recorded != made):
        clause = OWNERS.format(what="its login")
    elif signed_in:
        out = await machine.run(_sh(CLAUDE_AUTH, method, "logout"))
        if not _done(out):
            return Released(CLAUDE, f"could not sign out ({_why(out).rstrip('.')})", True, True)
        clause = "signed out of the login this project made"
    if recorded:
        await _forget(machine, CLAUDE_MARKER)
    return Released(CLAUDE, clause)


async def key_made(context: layer.Context) -> Released:
    """The vault's ANTHROPIC_API_KEY taken out of ~/.claude/settings.json only where claude_settings' marker records
    it, through that step's own read and write, an env left empty dropped, and the marker removed; a key it does not
    record left and said; a marker whose key is gone removed; one beside a key it cannot read kept, the step failed."""
    from ..guest.layer2 import claude_settings as settings

    held = await settings.read_file(context, settings.SETTINGS, settings.SETTINGS_MODE)
    found = settings.key_in(held)
    if found:
        context.job.redact(Secret(found))
    marked = await settings.read_file(context, settings.KEY_MARKER, settings.KEY_MARKER_MODE)
    mine = marked.there and bool(found) and marked.content.strip() == settings.digest(found or "")
    clause = ""
    if marked.there and not found and held.there and (settings.KEY in held.content or not held.content.strip()):
        return Released(API_KEY, UNPARSED, True, True)
    if found and not mine:
        clause = KEY_OWNERS
    elif found:
        whole = json.loads(held.content)
        whole["env"] = {name: value for name, value in whole["env"].items() if name != settings.KEY}
        kept = {name: value for name, value in whole.items() if name != "env" or value}
        await settings.write_file(context, settings.SETTINGS, settings.SETTINGS_MODE, settings.nice_json(kept))
        clause = KEY_TAKEN
    if marked.there:
        gone = await context.run(_sh(FORGET, settings.KEY_MARKER), limits=QUICK)
        if not _done(gone):
            raise ValueError(f"~/{settings.KEY_MARKER} could not be removed on the machine: {_failure(gone)}")
    return Released(API_KEY, clause)


async def github_made(machine: Machine) -> Released:
    """gh signed out of its active account (--user) only where the token it holds is one a marker records this
    project signing it in with (gh-login's github_token, gh-device-login's device flow), the markers removed then, or
    where gh holds none or another token; that token left and said. No token is revoked. Failed where it could not be
    read or signed out."""
    found = await machine.run(_sh(gh_step.FIND))
    if not (_done(found) and list(found.lines) in (["found"], ["absent"])):
        raise ValueError(f"gh could not be looked for on the machine: {_failure(found)}")
    marks = [_first(await machine.run(_sh(READ, path)), f"~/{path}") for path in GITHUB_MARKERS]
    if found.lines == ("absent",):
        return Released(GITHUB, GH_GONE, True, True) if any(marks) else Released(GITHUB, "")
    held = await machine.run(_sh(gh_step.STORED))
    words = dict(each.split(" ", 1) for each in getattr(held, "lines", ()) if " " in each) if _done(held) else {}
    stored = words.get("digest", "")
    if set(words) != {"kind", "digest"} or not (stored == "none" or DIGEST.fullmatch(stored)):
        why = _unread(held, "its digest is not one")
        return Released(GITHUB, f"the token gh holds could not be read ({why}), so gh was not signed out", True, True)
    clause, device = "", False
    if stored != "none" and stored not in marks:
        clause = OWNERS.format(what="the token gh holds")
    elif stored != "none":
        status = await machine.run(list(gh_step.STATUS))
        user = str(gh_step.active(status.lines).get("login") or "") if _done(status) else ""
        named = ["--user", user] if gh_step.ACCOUNT.fullmatch(user) else []
        out = await machine.run([*gh_step.LOGOUT, *named])
        if not _done(out):
            return Released(GITHUB, f"gh could not sign out ({_why(out).rstrip('.')})", True, True)
        device = stored == marks[1]
        clause = "gh signed out" + (OURS.replace("so destroy", "so release") if device else VAULT_LISTED)
    for path, mark in zip(GITHUB_MARKERS, marks, strict=True):
        if mark:
            await _forget(machine, path)
    return Released(GITHUB, clause, device)


async def tailscale_made(
    machine: Machine, api: Api, others: Sequence[str], folder: str, detached: bool = False
) -> Released:
    """Tailscale touched only where the joined marker in folder records a login (H1 of review 521): its node logged
    out and its device deleted (tailscale) where its login is that one, tailscaled never started, the marker removed
    as root once it is logged out or where the node has none to end; any other login left and said. Failed where the
    product's login was not ended; detached, over the tailnet, its logout started to run once this run has its answer,
    the marker removed before it."""
    marked = _first(await machine.run(_sh(READ_ROOT, folder, ts_step.JOINED)), f"{folder}/{ts_step.JOINED}")
    if not marked:
        return Released(TAILSCALE, UNTOUCHED)
    state = await machine.run(_sh(DAEMON_STATE, UNIT))
    running = _first(state, "tailscaled's state")
    if running not in ("absent", "active", "reloading"):
        return Released(TAILSCALE, TS_STOPPED.format(where=api.where), True, True)
    daemon = "absent" if running == "absent" else "present"
    logout = _sh(DETACHED, folder, ts_step.JOINED, str(LOGOUT_AFTER)) if detached else LOGOUT
    released = await tailscale(machine, api, others, marked, daemon, logout)
    ended = not released.left or released.said.startswith(("logged out", LATER))
    if ended and not (detached and released.said.startswith(LATER)):
        gone = await machine.run(_sh(FORGET_ROOT, folder, ts_step.JOINED), as_root=True)
        if not _done(gone):
            raise ValueError(f"{folder}/{ts_step.JOINED} could not be removed on the machine: {_failure(gone)}")
    return dataclasses.replace(released, failed=not ended)


def over_tailnet(connection: str) -> bool:
    """Whether the connection the run came in by ($SSH_CONNECTION on the machine) reached an address Tailscale gives
    (TAILNETS): a logout there ends the run's own way in (M1 of review 524)."""
    words = connection.split()
    try:
        found = ipaddress.ip_address(words[2].split("%")[0]) if len(words) == 4 else None
    except ValueError:
        found = None
    return found is not None and any(found in network for network in TAILNETS)


async def own_lines(machine: Machine, controllers: Sequence[record.Controller], fleet_id: str = "") -> Released:
    """The key lines of the controllers this fleet's record names (active and retired) taken out of every file sshd
    reads for the account (keylines.remove, card J17), whatever its marker says (point 22), with the read job's lines
    naming fleet_id and one of them (keylines.read_lines, card L84): each file's count said. Failed where the machine
    gave no answer, the removal was refused, or a file was left holding one."""
    keys = [key for key in (ssh_keys.parsed(each.key) for each in controllers) if key is not None]
    on = {"env": machine.env, "password": machine.password, "become_exe": machine.become_exe}
    try:
        listed = await keylines.list(machine.job, machine.target, **on) if fleet_id and controllers else None
        if isinstance(listed, keylines.NotReached):
            removed: keylines.Removed | keylines.NotReached = listed
        else:
            read = keylines.read_lines(listed, fleet_id, [each.controller for each in controllers]) if listed else None
            removed = await keylines.remove(
                machine.job, machine.target, keys, name=machine.name, read=read, listed=listed, **on
            )
    except keylines.Refused as refused:
        return Released(CONTROLLERS, f"not taken out ({text.one_line(str(refused), 300).rstrip('.')})", True, True)
    if isinstance(removed, keylines.NotReached):
        return Released(CONTROLLERS, f"not taken out ({text.one_line(removed.why, 300).rstrip('.')})", True, True)
    taken = [
        f"{each.count} {'line' if each.count == 1 else 'lines'} of"
        f" {each.file if each.file.startswith('/') or '%' in each.file else '~/' + each.file}"
        for each in removed.files
        if each.state == "removed"
    ]
    stayed = any(each.state in ("refused", "failed") for each in removed.files)
    clause = f"taken out ({', '.join(taken)})" if taken else "none taken out" if stayed else "none was on it"
    return Released(CONTROLLERS, "; ".join((clause, *removed.said(machine.name))), stayed, stayed)


PROGRAM_ROOT = Path(__file__).resolve().parents[3]
REMOTE_CONTROL = "Remote Control"
DECLARED = Declared(
    "release",
    (
        Stage(
            STAGE,
            "release",
            steps=(
                Step(FIND, "find"),
                Step(MARKER_READ, "adoption marker"),
                Step(UNITS_STEP, "Remote Control"),
                Step(CLAUDE_STEP, "Claude Code"),
                Step(KEY_STEP, "Claude Code's API key"),
                Step(GITHUB_STEP, "GitHub"),
                Step(TAILSCALE_STEP, "Tailscale"),
                Step(ALIAS_STEP, "SSH alias"),
                Step(ACCOUNT_STEP, "automation account removed"),
                Step(UNMARK, "marker removed"),
                Step(LINES_STEP, "control VMs' key lines"),
            ),
        ),
    ),
)


@dataclasses.dataclass(frozen=True)
class Asking:
    """How a release was asked: the machine's name, whether --confirm confirmed it, whether a person holds the
    terminal, and whether an agent's tool started it."""

    name: str
    confirmed: bool
    terminal: bool
    agent: bool


async def account_dropped(machine: Machine, again: Line) -> Released:
    """The automation account removed through the person's account and its sudo (account.drop, card L20d): its rule,
    expiry and keys first, its processes ended, its uid's files swept, userdel, all read back; failed where any is
    left, one the product did not make left alone."""
    from ..guest import account

    found = await account.drop(
        machine.job, machine.target, env=machine.env, password=machine.password, become_exe=machine.become_exe
    )
    if isinstance(found, account.Dropped):
        return Released(AUTOMATION, DROPPED.format(swept=found.swept) if found.dropped else NO_ACCOUNT)
    if isinstance(found, account.Refused) and found.reason == "not-the-product-s":
        return Released(AUTOMATION, NOT_OURS)
    assert isinstance(found, (account.Refused, account.SudoRefused, account.NotReached))
    why = text.one_line(account.sentence(found), 300).rstrip(".")
    return Released(AUTOMATION, ACCOUNT_LEFT.format(why=why, line=again), True, True)


def _held(fleet_id: str, read: marker.Absent | marker.Fields | marker.Unreadable, name: str) -> str:
    """What the question shows of the marker before it asks: "" for this fleet's, else its line with both values."""
    if isinstance(read, marker.Unreadable) and read.reason in adoption.IN_THE_WAY:
        values = {"m": name, "rf": fleet_id, "path": marker.PATH}
        return filled(adoption.IN_THE_WAY_HELD[read.reason], values) + "\n"
    if isinstance(read, marker.Absent):
        return NO_MARKER.format(m=name) + "\n"
    held = adoption.status_line(fleet_id, read, machine=name)
    return f"{held}\n" if held else ""


def _step(ctx: Context, key: str, step: str, outcome: str | None = None, why: str = "") -> None:
    extra: dict[str, object] = {"stage": STAGE}
    if outcome is not None:
        extra["outcome"] = outcome
    if why:
        extra["why"] = why
    ctx.emit("step", key, step, **extra)


def _ended(ctx: Context, key: str, why: str, ok: bool) -> None:
    ctx.emit("stage", key, STAGE, outcome="done" if ok else "failed", **({} if ok else {"why": why}))
    ctx.emit("end", key, why, outcome="succeeded" if ok else "failed")


async def _unreached(ctx: Context, host: fleet.Host, target: fleet.Target, step: str, why: str) -> int:
    """target not reached, said: nothing on it is released, its alias alone removed."""
    _step(ctx, target.identity, step, "failed", why)
    report.say(ctx, target.identity, MATTER, why, "")
    await aliases.unlist(ctx, host, target, MATTER)
    _ended(ctx, target.identity, why, False)
    return EXITS["failed"]


def _filed(identity: str) -> str:
    """Why no host key of identity is filed here ("" where one is), a known-hosts file that cannot be read said."""
    from ..ssh import hostkeys

    try:
        return "" if hostkeys.kept(runner.KNOWN_HOSTS, identity) else "none"
    except hostkeys.Refused as refused:
        return text.one_line(str(refused), None)


def _context(ctx: Context, host: fleet.Host, at: runner.Target, password: remote.Password) -> layer.Context:
    """The machine as layer 2's steps reach it, for the steps' own reads and writes a release reuses."""
    values = {name: found.value for name, found in host.values.items()}
    assert at.identity is not None
    return layer.Context(ctx.job, at, at.identity, values, host.environ, ctx.cancelled, STAGE, SUDO, password)


async def _units(ctx: Context, host: fleet.Host, at: runner.Target, password: remote.Password) -> Released:
    """Remote Control's units taken off as its not-wanted branch takes them (RemoteControl.take_off)."""
    from ..guest.layer2 import remote_control

    context = _context(ctx, host, at, password)
    taken = await remote_control.RemoteControl.take_off(context, service_of(host), units=UNITS)
    return Released(REMOTE_CONTROL, f"its units stopped and removed ({', '.join(taken)})" if taken else "")


def asked_by(
    party: adoption.Party, read: marker.Absent | marker.Fields | marker.Unreadable, asking: Asking
) -> adoption.Asked:
    """How a release was asked of read's machine: at a client, --confirm naming a machine handed over to its controller
    (its marker this fleet's and that controller's) stands for its name typed, as destroy's does (card L44d); else an
    agent's or plain. Raises as adoption.relation_of."""
    if asking.agent:
        return adoption.Asked.AGENT
    handed = party.kind is adoption.Kind.CLIENT and adoption.relation_of(party, read) is adoption.Relation.EQUAL
    return adoption.Asked.TYPED if asking.confirmed and handed else adoption.Asked.PLAIN


async def run_machine(ctx: Context, host: fleet.Host, asking: Asking) -> int:
    """The listed machine asking names released (§16.4): its marker read and decided first (letting), at a terminal
    the typed name asked for unless --confirm confirmed this fleet's; then, under its run lock (runlocks.Held), Remote
    Control's units, the logins and the API key their markers record, its alias, its marker (kept where a step failed)
    and this fleet's controllers' key lines (own_lines, alone where refused unattended); Tailscale last over its
    tailnet; what stays said. Not reached: its alias alone removed. Its exit status."""
    held = runlocks.Held(ctx, host)
    try:
        status = await _released(ctx, host, asking, held)
    finally:
        await held.ended()
    return EXITS["failed"] if held.lost else status


async def _released(ctx: Context, host: fleet.Host, asking: Asking, held: runlocks.Held) -> int:
    """run_machine's work, each change of the machine under its run lock (held)."""
    import asyncio

    from ..runs import ask

    found = await asyncio.to_thread(fleet.requested, host, (asking.name,), change=False)
    for each in found.said:
        report.say(ctx, None, "fleet", each, "")
    [target] = found.targets
    key, name = target.identity, target.name
    ctx.emit("stage", key, STAGE, name=name)
    _step(ctx, key, FIND)
    if why := await asyncio.to_thread(fleet_keys.taken, host, [key]):
        report.say(ctx, None, "fleet", why, "")
    if unfiled := await asyncio.to_thread(_filed, key):
        deploy = Line("deploy", {"names": [name]}, host_flag="")
        why = filled(UNFILED, {"name": name, "deploy": deploy}) if unfiled == "none" else f"{name}: {unfiled}"
        return await _unreached(ctx, host, target, FIND, why)
    route = await routes.settle(ctx, host, vms=False)
    [at] = await route.targets([target])
    _step(ctx, key, FIND, "done")
    env, fleet_id, again = dict(host.environ), host.fleet.fleet, Line("release", {"name": name}, host_flag="")
    mine = host.fleet.controllers
    _step(ctx, key, MARKER_READ)
    read = await marker.read(ctx.job, at, env=env)
    if isinstance(read, marker.NotReached):
        values = {"name": name, "why": text.one_line(read.why, None).rstrip("."), "line": again}
        return await _unreached(ctx, host, target, MARKER_READ, filled(UNREACHED, values))
    party = adoption.party_of(host.fleet)
    way = asked_by(party, read, asking)
    confirmed = way is adoption.Asked.TYPED
    first, given = letting(fleet_id, read, way, machine=name, party=party, confirmed=confirmed), way
    finishing = adoption.finishing(party, read, machine=name)
    if asking.terminal and not asking.agent and not finishing and not (asking.confirmed and first.go):
        named = target.automation or await account_made(ctx.job, at, env)
        lines = ASK_ACCOUNT.format(user=target.user, where="" if target.automation else WHERE_MADE) if named else ""
        lines += ASK_LINES.format(count=len(mine)) if mine else ""
        question = ASK.format(held=_held(fleet_id, read, name), name=name, path=marker.PATH, lines=lines)
        answer = str(await ask.ask(ctx, question, "", machine=key)).strip(" \t")
        if answer and not confirm.names(answer, [name]):
            now = await marker.read(ctx.job, at, env=env)
            if isinstance(now, marker.NotReached):
                values = {"name": name, "why": text.one_line(now.why, None).rstrip("."), "line": again}
                return await _unreached(ctx, host, target, MARKER_READ, filled(UNREACHED, values))
            if adoption.token_of(now) != adoption.token_of(read):
                report.say(ctx, key, MATTER, STALE.format(name=name), "")
                read = now
            else:
                given = adoption.Asked.TYPED
        elif first.go:
            _step(ctx, key, MARKER_READ, "done")
            report.say(ctx, key, MATTER, DECLINED, "")
            ctx.decline(DECLINED)
            return EXITS["refused"]
    decided = letting(fleet_id, read, given, machine=name, party=party, confirmed=confirmed and given is way)
    if decided.sentence:
        report.say(ctx, key, MATTER, decided.sentence, "" if decided.go else _typed(again))
    password = remote.Password(lambda: host.password)
    machine = Machine(ctx.job, at, env, name, hostname_of(host, name), password, SUDO, "machine")
    lines_step = (LINES_STEP, CONTROLLERS, lambda: own_lines(machine, mine, fleet_id))
    waits = asking.terminal and not asking.agent
    if not decided.go:
        _step(ctx, key, MARKER_READ, "failed", decided.sentence)
        if mine and (asking.agent or not asking.terminal):
            if busy := await held.take(key, name, at, read, wait=False, line=again):
                report.say(ctx, key, MATTER, busy, "")
                _ended(ctx, key, f"{decided.sentence} {busy}", False)
                return EXITS["machine_refused"]
            stepped = await _stepped(ctx, key, [lines_step])
            if not stepped:
                return _halted(ctx, key, name, again, [LINES_STEP], bool(held.lost))
            [taken] = stepped
            report.say(ctx, key, MATTER, OWN_ONLY.format(name=name, clause=taken.said), "")
            if taken.failed:
                _ended(ctx, key, f"{decided.sentence} {CONTROLLERS}: {taken.said}", False)
                return EXITS["failed"]
        _ended(ctx, key, decided.sentence, False)
        return decided.exit
    if busy := await held.take(key, name, at, read, wait=waits, line=again):
        _step(ctx, key, MARKER_READ, "failed", busy)
        report.say(ctx, key, MATTER, busy, "")
        _ended(ctx, key, busy, False)
        return EXITS["machine_refused"]
    _step(ctx, key, MARKER_READ, "done")
    reached = await machine.run(_sh(CONNECTION))
    cut_off = over_tailnet(" ".join(reached.lines) if _done(reached) else "")
    last = (TAILSCALE_STEP, TAILSCALE, lambda: tailscale_made(machine, api_of(host), (), MARKERS, cut_off))
    steps = [
        (UNITS_STEP, REMOTE_CONTROL, lambda: _units(ctx, host, at, password)),
        (CLAUDE_STEP, CLAUDE, lambda: claude_made(machine, method_of(host))),
        (KEY_STEP, API_KEY, lambda: key_made(_context(ctx, host, at, password))),
        (GITHUB_STEP, GITHUB, lambda: github_made(machine)),
    ]
    walked = steps if cut_off else [*steps, last]
    done = await _stepped(ctx, key, walked)
    opted = [ACCOUNT_STEP] if target.automation else []
    after = [ALIAS_STEP, *opted, UNMARK, *([LINES_STEP] if mine else []), *([TAILSCALE_STEP] if cut_off else [])]
    unmarked = after.index(UNMARK)
    if ctx.cancelled.is_set():
        left = [step for step, _, _ in walked[len(done) :]] + after
        return _halted(ctx, key, name, again, left, bool(held.lost))
    _step(ctx, key, ALIAS_STEP)
    alias = await aliases.unlist(ctx, host, target, MATTER)
    _step(ctx, key, ALIAS_STEP, alias)
    if ctx.cancelled.is_set():
        return _halted(ctx, key, name, again, after[1:], bool(held.lost))
    done += await _automation(ctx, key, machine, again, bool(target.automation))
    failed = [each.part for each in done if each.failed] + (["its SSH alias"] if alias == "failed" else [])
    if ctx.cancelled.is_set():
        return _halted(ctx, key, name, again, after[unmarked:], bool(held.lost))
    _step(ctx, key, UNMARK)
    if failed and not isinstance(read, marker.Absent):
        values = {"name": name, "path": marker.PATH, "parts": " and ".join(failed), "line": again}
        report.say(ctx, key, MATTER, filled(KEPT_MARKER, values), _typed(again))
    elif not isinstance(read, marker.Absent):
        gone: object = await _still(ctx, machine, read)
        if gone is True:
            gone = await marker.remove(
                ctx.job, machine.target, env=dict(machine.env), password=machine.password, become_exe=machine.become_exe
            )
        if not _unmarked(ctx, machine, gone):
            failed.append("its adoption marker")
    _step(ctx, key, UNMARK, "failed" if failed else "done")
    if ctx.cancelled.is_set():
        return _halted(ctx, key, name, again, after[unmarked + 1 :], bool(held.lost))
    if mine:
        done += await _stepped(ctx, key, [lines_step])
        failed += [each.part for each in done[-1:] if each.failed]
    if ctx.cancelled.is_set():
        return _halted(ctx, key, name, again, after[unmarked + 1 + bool(mine) :], bool(held.lost))
    if cut_off and failed:
        _step(ctx, key, TAILSCALE_STEP)
        done.append(Released(TAILSCALE, filled(HELD, {"line": again}), True))
        _step(ctx, key, TAILSCALE_STEP, "done")
    elif cut_off:
        done += await _stepped(ctx, key, [last])
        failed += [each.part for each in done[-1:] if each.failed]
    sentence, kept = said(done)
    report.say(ctx, key, MATTER, sentence, sentence if kept else "")
    report.say(ctx, key, MATTER, LEFT_INSTALLED.format(name=name), "")
    _ended(ctx, key, f"not released whole: {', '.join(failed)}" if failed else "released", not failed)
    return EXITS["failed"] if failed else EXITS["done"]


async def _automation(ctx: Context, key: str, machine: Machine, again: Line, opted: bool) -> list[Released]:
    """The automation account's step before the marker's: an opted machine's dropped, another's only where its passwd
    entry may be the product's (account_made), nothing said where it has none or one the product did not make."""
    if not opted and not await account_made(machine.job, machine.target, machine.env):
        return []
    return await _stepped(ctx, key, [(ACCOUNT_STEP, AUTOMATION, lambda: account_dropped(machine, again))])


async def account_made(job: Any, target: runner.Target, env: Mapping[str, str]) -> bool:
    """Whether target's /etc/passwd, read as its user, holds the product's aw-auto (its GECOS), or could not be read."""
    from ..guest import account

    read = await runner.run(job, target, _sh(PASSWD_READ, PASSWD), None, QUICK, dict(env))
    return not _done(read) or account.product_made(read.lines)


async def _stepped(
    ctx: Context, key: str, steps: Sequence[tuple[str, str, Callable[[], Awaitable[Released]]]]
) -> list[Released]:
    """Each of steps run in its order, caught (caught) and its step's end emitted, none begun once the run is stopped
    (ctx.cancelled: a lost run lock or a Ctrl-C): what became of each begun."""
    done: list[Released] = []
    for step, part, work in steps:
        if ctx.cancelled.is_set():
            break
        _step(ctx, key, step)
        done.append(await caught(part, work()))
        _step(ctx, key, step, "failed" if done[-1].failed else "done")
    return done


async def _still(ctx: Context, machine: Machine, read: marker.Fields | marker.Unreadable) -> marker.NotReached | bool:
    """The marker read again just before its removal (review 637's M3, until L44's compare-and-remove): True where it
    is still read's, this release's own, to remove; False where another wrote it since, kept and said; or NotReached."""
    now = await marker.read(ctx.job, machine.target, env=dict(machine.env))
    if isinstance(now, marker.NotReached) or marker.token(now) == marker.token(read):
        return now if isinstance(now, marker.NotReached) else True
    values = {"name": machine.name, "path": marker.PATH, "now": marker.described(marker.token(now))}
    report.say(ctx, machine.target.identity or "", MATTER, filled(UNMARK_CHANGED, values), "")
    return False


def _unmarked(ctx: Context, machine: Machine, gone: object) -> bool:
    """The marker's removal said (gone, its outcome, or False where _still kept it, said already): whether it was."""
    key = machine.target.identity or ""
    if gone is False:
        return False
    if isinstance(gone, marker.Done):
        report.say(ctx, key, MATTER, UNMARKED.format(path=marker.PATH), "")
        return True
    why = text.one_line(getattr(gone, "reason", "") or getattr(gone, "said", "") or getattr(gone, "why", ""))
    report.say(ctx, key, MATTER, UNMARK_FAILED.format(name=machine.name, path=marker.PATH, why=why), "")
    return False


def _halted(ctx: Context, key: str, name: str, again: Line, left: Sequence[str], lost: bool) -> int:
    """The run stopped (ctx.cancelled): each step of left said skipped, never begun, the marker as it is, and the
    machine's end said: failed where its run lock was lost, else cancelled, a person's stop; the run's exit cancelled,
    which run_machine makes failed for a lost lock."""
    for step in left:
        _step(ctx, key, step, "skipped")
    why = HALTED.format(name=name)
    report.say(ctx, key, MATTER, why, _typed(again))
    if lost:
        _ended(ctx, key, why, False)
    else:
        ctx.emit("stage", key, STAGE, outcome="cancelled")
        ctx.emit("end", key, why, outcome="cancelled")
    return EXITS["cancelled"]


def _typed(again: Line) -> str:
    """again as the command a person types, for NEXT STEPS."""
    return line(again.verb, dict(again.values), refused=False, host_flag=again.host_flag)


def _refused(sentence: str) -> int:
    import sys

    print(f"error: {text.one_line(sentence, None).removeprefix('error: ')}", file=sys.stderr)
    return EXITS["refused"]


Told = Callable[["Context", fleet.Host, str], Awaitable[int]]


def run(given: Any, *, told: Told | None = None, **values: object) -> int:
    """release's run (control/client/released.py's handler gives told): a VM refused, --confirm held to the name given
    (confirm.names), no terminal and no --confirm refused; then run_machine as the machine's run, under its lock, and
    told once it released the machine. The exit status: 0 released, 1 refused or declined, 2 failed, 3 its marker
    refused it, 130 cancelled."""
    import os
    import sys

    from ..fleet import paths, sealed

    environ = dict(os.environ)
    words = tuple(str(word) for word in getattr(given, "set", ()) or ())
    name, confirmed = str(values.get("name") or ""), str(values.get("confirm") or "")
    try:
        home = paths.home(PROGRAM_ROOT, environ)
        refusal = fleet.listed_refusal("release", values, fleet.listed(home, (name,)))
        if refusal is not None:
            return _refused(refusal)
        [spelled] = fleet.listed_names(home, (name,))
        run_values = overrides.run_values(words, secrets=(), environ=environ)
        settings = overrides.resolve(home, fleet.LISTED, run_values, machine=spelled, environ=environ)
    except (overrides.Refused, paths.Refused, fleet.Refused, ValueError) as error:
        return _refused(str(error))
    if confirmed and (differs := confirm.names(confirmed, [name])):
        return _refused(
            f"--confirm names {confirmed}, but the machine given is {name} ({differs}): nothing was released"
        )

    from .. import runs
    from ..runs import ask, detached, locks, textlog

    terminal = ask.terminal() is not None
    if not confirmed and not terminal:
        asked = ASK.format(held="", name=name, path=marker.PATH, lines="").splitlines()[-1].rstrip(":")
        print(ask.NOT_ASKED.format(question=asked, answer="no"), file=sys.stderr)
        way = Line("release", {"name": name, "confirm": name}, host_flag="")
        print(filled(UNASKED, {"line": way}), file=sys.stderr)
        return EXITS["refused"]
    away = getattr(given, "detached_run", False) is True
    starter = detached.starter() if away else {"kind": "terminal"}
    asking = Asking(spelled, bool(confirmed), terminal, starter["kind"] == "mcp")
    verbosity = getattr(given, "verbosity", 0)
    title = line("release", values, refused=True, host_flag="")

    async def body(ctx: Context) -> int:
        import asyncio

        from ..runs import live

        view = live.Live(
            ctx.job,
            DECLARED,
            verbosity=verbosity if isinstance(verbosity, int) else 0,
            cancelled=ctx.cancelled,
            title=title,
            host="",
        )
        try:
            host = await asyncio.to_thread(fleet.open_machines, home, words, environ, aside=view.aside, machine=spelled)
        except (fleet.Refused, overrides.Refused, sealed.Refused, paths.Refused) as error:
            return _refused(fleet.sentence(error))
        with host:
            status = await run_machine(ctx, host, asking)
            return status if told is None or status != EXITS["done"] else await told(ctx, host, spelled)

    draft = runs.Draft(
        paths.jobs_dir(home),
        "release",
        title,
        fleet.LISTED,
        [],
        starter,
        True,
        values=values,
        lock_machines=[(fleet.LISTED, spelled)],
        lock_policy=locks.policy_of(str(settings["run_lock"].value)),
        logs=textlog.logs(home, given),
        detached_limit=detached.limit_of(settings["run_detached_limit"].value),
        ready=fleet.key_ready(home, settings, environ),
    )
    return runs.run(draft, body)
