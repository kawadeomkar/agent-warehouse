"""control --retire's acts as each of the fleet's hosts' administrators (cards L25b and L63, §16.11): Admin, each
host's administrator signed in once for the run (its login renewed or asked again), its privileges read before its call;
unnamed, the pool's mark on every host rewritten to name no control VM, every pool compared before any is written, the
current host's first, and each read again; tokens, the fleet's token made again and the status reads' deleted; removed,
the control VM the record keeps deleted at its host and its tailnet device by the node's ID, or named for the person."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

from claude_vm.control import retire
from claude_vm.fleet import mark as marks
from claude_vm.schema import printer
from claude_vm.text import one_line

if TYPE_CHECKING:
    from claude_vm.fleet.paths import Home
    from claude_vm.pve.access import Administrator
    from claude_vm.schema.words import Line
    from claude_vm.secret import Secret

UNNAMED: Final = "The pool's mark names no control VM now: {pools}."
REWRITTEN: Final = "{host}'s pool {pool}, rewritten"
LEFT_AS_IT_WAS: Final = "{host}'s pool {pool}, which named none already"
STILL: Final = "read again, it holds {found}, not this fleet's mark naming none"
REFUSED: Final = "error: the pool {pool}'s mark on the host {host} cannot be rewritten to name no control VM ({why})"
SIGNING_IN: Final = "Signing in to the host {host} as its administrator, which the {run}'s {step} asks there."
EXPIRED: Final = (
    "The host {host}'s administrator's login from earlier in this run has run out ({why}): signing in again for the"
    " {run}'s {step}."
)
UNSIGNED: Final = (
    "error: the login of the host {host}'s administrator was left, which the {run}'s {step} asks: what was done stays,"
    " and {retire} run again goes on"
)
LOGIN_LOST: Final = (
    "error: the host {host}'s administrator could not sign in ({why}): what was done stays, and {retire} run again"
    " signs in again"
)
LACKING: Final = (
    "error: the administrator {who} lacks {privileges} on the host {host}'s /, which the {run}'s {step} asks there"
    " (pve/privileges.py's CONTROL_CALLS {calls}): what was done stays, and {retire} run again as an administrator who"
    " holds them goes on"
)
RETIRE_RUN: Final = "retire"
MARK_STEP: Final = "mark"
TOKENS_STEP: Final = "tokens"
REMOVAL_STEP: Final = "removal of the control VM"
TOKENS: Final = (
    "Each host's token the fleet runs on is made again, its new secret sealed in this computer's vault, and the status"
    " reads' token deleted, so that the copies the retired controller held open nothing: {hosts}."
)
TOKEN_SAID: Final = "{host}'s {token} made again and {audit} {gone}"
UNVAULTED: Final = (
    "error: this computer's vault does not open ({why}), and the retire seals each host's token made again in it:"
    " nothing was made again, and {retire} run again goes on"
)
UNTOKENED: Final = (
    "error: the host {host}'s token {token} was not made again ({why}): what was done stays, and {retire} run again"
    " makes it anew"
)
UNKEPT: Final = (
    "error: the host {host}'s token {token} was made again, and its new secret was not sealed in this computer's vault"
    " ({why}): every run there is refused until {retire} run again makes it anew"
)
VM_REMOVED: Final = (
    "The control VM {name} (VMID {vmid}) is deleted on the host {host} with its disks, its protection turned off and"
    " stopped first."
)
VM_GONE: Final = "The control VM {name} (VMID {vmid}) is no guest of the host {host}'s now: {why}."
UNRECORDED_VM: Final = (
    "No record of the control VM is kept here ({record}), so the retire cannot tell which guest it is: delete it"
    " yourself at its host, and its device from your tailnet."
)
HOSTLESS_VM: Final = (
    "The control VM {name} (VMID {vmid}) is on the host {host}, which is no host of the fleet's now: delete it yourself"
    " there."
)
UNPROVEN: Final = (
    "error: {record} keeps the control VM {name} at VMID {vmid}, and the guest there {why}: the retire removes only the"
    " control VM control made, by its VMID, name and mark, so nothing was changed there; once it is, {line} run again"
    " goes on"
)
HALF_REMOVED: Final = (
    "error: {record} keeps the control VM {name} at VMID {vmid}, and after the retire {done} the guest there {why}: it"
    " went no further, and what was done stays; {line} run again reads it again"
)
DEVICE: Final = "The {kind}'s tailnet device {name}: {said}."
STOPPED: Final = "error: {why}: what was done stays, and {retire} run again goes on"
UNAUDITED: Final = (
    "error: the host {host}'s token {token} was not deleted ({why}): what was done stays, and {retire} run again"
    " deletes it"
)
ON_MACHINE: Final = (
    "The controller {name} runs on your machine {address}, not on a Proxmox host, so the retire deletes nothing there:"
    " {told} What control --on made there stays until you remove it: the accounts {accounts}, their folders and units,"
    " and the key holder's store in {store}, which holds the fleet's secrets sealed; the account {bootstrap}, expired"
    " at the hand-over; this program's release and the packages it installed, with Tailscale's and GitHub CLI's apt"
    " sources where it added them; sshd's settings for its own two accounts; and Tailscale, joined to your tailnet as"
    " the controller's node. The product takes none of them out: reinstall that machine's system to be rid of them."
)
ON_TOLD: Final = "told it is retired, it admits no job."
ON_UNTOLD: Final = (
    "it was not told it is retired, on your word that it is gone or stopped for good, so should it start again it may"
    " start jobs: keep it stopped until that machine's system is reinstalled."
)
DEVICE_UNKEPT: Final = (
    "The {kind}'s tailnet device {name} was not deleted: {record} keeps no ID of its node, which a device is"
    " deleted by alone: delete it yourself in your tailnet's admin console."
)


@dataclass(frozen=True)
class Pool:
    """A host of the fleet, the pool its settings name, and its administrator, signed in."""

    host: str
    pool: str
    admin: Administrator


def unnamed(pools: Sequence[Pool], mark: marks.Mark) -> tuple[str, marks.Mark]:
    """Each of pools' marks naming mark's control VM rewritten to name none, pools in order (the current host's first),
    every one compared before the first is written, then each read again: the sentence that says each, and the mark as
    the current host's pool reads now, for the record's copy (init.mark_copied). retire.Refused naming the pool, its
    host and why, where a mark is another fleet's or another control VM's, cannot be read, does not name none read
    again, or Proxmox refused."""
    from claude_vm.pve import access, outside
    from claude_vm.pve.answers import ProxmoxError
    from claude_vm.vendors.transport import TransportError

    if not pools:
        raise ValueError("a retire rewrites the mark of one pool at least, the current host's")

    def rewrite(comment: str) -> str:
        after = marks.unnamed(mark, comment)
        if after != comment and not access.COMMENT.fullmatch(after):
            raise ValueError("a comment is one line of text, and Proxmox holds this one on more")
        return after

    changed: dict[str, bool] = {}
    read: list[marks.Mark] = []
    for step in ("compared", "written", "read"):
        for each in pools:
            try:
                if step == "read":
                    read.append(_none(each.admin.pool(each.pool).comment, mark))
                else:
                    changed[each.host] = outside.pool_marked(each.admin, each.pool, rewrite, step == "written")
            except (ValueError, ProxmoxError, TransportError) as error:
                why = one_line(str(error), 300).removeprefix("error: ").rstrip(".")
                raise retire.Refused(REFUSED.format(pool=each.pool, host=each.host, why=why)) from None
    said = [
        (REWRITTEN if changed[each.host] else LEFT_AS_IT_WAS).format(host=each.host, pool=each.pool) for each in pools
    ]
    return UNNAMED.format(pools="; ".join(said)), read[0]


def _none(comment: str, mark: marks.Mark) -> marks.Mark:
    """The mark comment holds, read again after its write: mark's fleet naming no control VM, else marks.Refused."""
    found = marks.parse(comment)
    if found != marks.Mark(mark.fleet, marks.NONE):
        held = "no mark" if found is None else "another fleet's" if found.fleet != mark.fleet else found.controller
        raise marks.Refused(STILL.format(found=held))
    return found


SignIn = Callable[[Any], Awaitable[Any]]


class Unanswered(retire.Refused):
    """LOGIN_LOST where the host did not answer (engine/init.py's Unanswered), which a take-over may leave behind (card
    L25d): the host and why."""

    def __init__(self, sentence: str, host: str, why: str) -> None:
        super().__init__(sentence)
        self.host, self.why = host, why


def signing_in(ctx: Any) -> SignIn:
    """The sign-in Admin asks each host's administrator by: init_api.signed_in at the run's terminal."""

    async def sign_in(place: Any) -> Any:
        from claude_vm.engine import init as engine_init
        from claude_vm.engine import init_api

        return await init_api.signed_in(engine_init._Asking(ctx), place.url, place.pinned, place.through, place.address)

    return sign_in


class Admin:
    """retire.Admin over places, each host of the fleet as control/bootstrap.py's _place reads it, the current host's
    first: each host's administrator signed in by sign_in (init_api.signed_in at the run's terminal) once for the run,
    the vault's key from key, the tailnet's API from api (engine/release.py's api_of) and the waits of the run's stop,
    each refusal naming again as the run that goes on and each sentence run, the run it is (the take-over's, card
    L25d); close() ends every login."""

    def __init__(
        self,
        home: Home,
        places: Sequence[Any],
        sign_in: SignIn,
        key: Callable[[], Secret],
        api: Callable[[], Any],
        *,
        waits: Any = None,
        say: Callable[[str], None] = lambda _: None,
        again: Line = retire.RETIRE,
        run: str = RETIRE_RUN,
    ) -> None:
        from claude_vm.control import bootstrap

        self.home, self.places, self.sign_in, self.key, self.api = home, tuple(places), sign_in, key, api
        self.again, self.run = again, run
        self.waits = waits if waits is not None else bootstrap._Waits()
        self.say = say
        self.logins: dict[str, Any] = {}

    def close(self) -> None:
        for login in self.logins.values():
            login.admin.close()
        self.logins.clear()

    def __enter__(self) -> Admin:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    async def _admin(self, place: Any, step: str, calls: Sequence[Any]) -> Administrator:
        """place's administrator, signed in once for the run (its login renewed, or asked again where it ran out), and
        holding the privileges calls ask (bootstrap.lacking's): retire.Refused, saying what to do, where not."""
        import asyncio

        from claude_vm.control import bootstrap
        from claude_vm.engine import init as engine_init
        from claude_vm.pve.answers import ProxmoxError
        from claude_vm.vendors.transport import TransportError

        filled = {"host": place.host, "run": self.run, "step": step, "retire": self.again}
        login = self.logins.pop(place.host, None)
        if login is not None:
            try:
                why = await asyncio.to_thread(bootstrap.renewed, login)
            except (ProxmoxError, TransportError) as error:
                login.admin.close()
                lost = {**filled, "why": one_line(str(error), 300).removeprefix("error: ").rstrip(".")}
                raise retire.Refused(printer.said(LOGIN_LOST, lost)) from None
            if why:
                login.admin.close()
                login = None
                self.say(EXPIRED.format(**filled, why=why))
        if login is None:
            self.say(SIGNING_IN.format(**filled))
            try:
                login = await self.sign_in(place)
            except engine_init.Refused as refusal:
                why = refusal.sentence.removeprefix("error: ").partition(": nothing was made on ")[0]
                said = printer.said(LOGIN_LOST, {**filled, "why": why})
                if isinstance(refusal, engine_init.Unanswered):
                    raise Unanswered(said, place.host, why) from None
                raise retire.Refused(said) from None
            if login is None:
                raise retire.Refused(printer.said(UNSIGNED, filled))
        self.logins[place.host] = login
        try:
            missing = await asyncio.to_thread(bootstrap.lacking, login.admin, *calls)
        except (ProxmoxError, TransportError) as error:
            why = one_line(str(error), 300).removeprefix("error: ").rstrip(".")
            raise retire.Refused(printer.said(STOPPED, {"why": why, "retire": self.again})) from None
        if missing:
            named = ", ".join(sorted(calls[0]))
            lacked = {**filled, "who": login.who, "privileges": ", ".join(missing), "calls": named}
            raise retire.Refused(printer.said(LACKING, lacked))
        return login.admin

    async def client(self, place: Any, step: str) -> Administrator:
        """place's administrator signed in for the run (_admin), for a read of its pool's VMs (card L25c)."""
        return await self._admin(place, step, ({"pool_marked"},))

    async def unnamed(self, mark: marks.Mark) -> tuple[str, marks.Mark]:
        """retire.Admin's unnamed: every host signed in, then unnamed over their pools."""
        import asyncio

        pools = []
        for place in self.places:
            admin = await self._admin(place, MARK_STEP, ({"pool_marked"},))
            pools.append(Pool(place.host, str(place.settings["proxmox_pool"]), admin))
        return await asyncio.to_thread(unnamed, pools, mark)

    async def tokens(self) -> str:
        """retire.Admin's tokens (step 9): the vault opened first, then on each host the token the fleet runs on made
        again (outside.token_again) and its secret sealed in the vault at once, then the status reads' token deleted
        where it is there (outside.unaudited). retire.Refused where the vault does not open, before any is made again,
        or where a host refuses, what was done staying, a run again making each anew."""
        import asyncio

        from claude_vm.fleet import sealed
        from claude_vm.pve import outside
        from claude_vm.pve.answers import ProxmoxError
        from claude_vm.vendors.transport import TransportError

        try:
            key = await asyncio.to_thread(self.key)
            if not await asyncio.to_thread(sealed.opens, self.home, key):
                raise sealed.Refused(f"{sealed.path(self.home)} is not there, or its key does not open it")
        except (sealed.Refused, OSError, ValueError) as error:
            why = one_line(str(error), 300).removeprefix("error: ").rstrip(".")
            raise retire.Refused(printer.said(UNVAULTED, {"why": why, "retire": self.again})) from None
        said: list[str] = []
        for place in self.places:
            admin = await self._admin(place, TOKENS_STEP, ({"token_again", "unaudited"},))
            user, name = place.fields.token_user, place.fields.token_id
            filled = {"host": place.host, "token": f"{user}!{name}", "retire": self.again}
            try:
                secret = await asyncio.to_thread(outside.token_again, admin, user, name)
            except (outside.Taken, ProxmoxError, TransportError) as error:
                why = one_line(str(error), 300).rstrip(".")
                raise retire.Refused(printer.said(UNTOKENED, {**filled, "why": why})) from None
            try:
                await asyncio.to_thread(sealed.put, self.home, key, "token", secret, host=place.host)
            except (sealed.Refused, OSError, ValueError) as error:
                why = one_line(str(error), 300).removeprefix("error: ").rstrip(".")
                raise retire.Refused(printer.said(UNKEPT, {**filled, "why": why})) from None
            try:
                gone = await asyncio.to_thread(outside.unaudited, admin, user, name)
            except (ProxmoxError, TransportError) as error:
                why = one_line(str(error), 300).rstrip(".")
                audit = {**filled, "token": f"{user}!{outside.AUDIT}", "why": why}
                raise retire.Refused(printer.said(UNAUDITED, audit)) from None
            audit = f"{user}!{outside.AUDIT}"
            said.append(TOKEN_SAID.format(**filled, audit=audit, gone="deleted" if gone else "gone already"))
        return TOKENS.format(hosts="; ".join(said))

    async def removed(self) -> str:
        """retire.Admin's removed (step 10): the control VM bootstrap.json keeps deleted at its host as the replan's
        removal deletes it (bootstrap.removed), or said as gone; a controller it keeps on a machine (no host) said with
        what is left there (on_machine); then its tailnet device deleted by its node's ID (engine/release.py's device),
        or named. retire.Refused where the guest there is another, or a host refuses, what was done staying."""
        import asyncio

        from claude_vm.control import bootstrap
        from claude_vm.control.client import state
        from claude_vm.pve.answers import ProxmoxError
        from claude_vm.vendors.transport import TransportError

        folder = state.folder(self.home)
        record = folder / bootstrap.RECORD
        try:
            kept = await asyncio.to_thread(bootstrap.recorded, folder)
        except bootstrap.Refused as refusal:
            raise retire.Refused(str(refusal)) from None
        if kept is None:
            return UNRECORDED_VM.format(record=record)
        if not kept["host"]:
            return await asyncio.to_thread(on_machine, self.home, kept, record, self.api)
        filled = {"name": kept["name"], "vmid": kept["vmid"], "host": kept["host"]}
        place = next((each for each in self.places if each.host == kept["host"]), None)
        if place is None:
            vm = HOSTLESS_VM.format(**filled)
        else:
            admin = await self._admin(place, REMOVAL_STEP, bootstrap.REMOVE_CALLS)
            try:
                vm = await asyncio.to_thread(_vm_removed, admin, folder, kept, self.waits)
            except bootstrap.Refused as refusal:
                raise retire.Refused(str(refusal)) from None
            except (ProxmoxError, TransportError) as error:
                why = one_line(str(error), 300).rstrip(".")
                raise retire.Refused(printer.said(STOPPED, {"why": why, "retire": self.again})) from None
        return f"{vm} {await asyncio.to_thread(_device, kept, record, self.api)}"


def _vm_removed(admin: Administrator, folder: Any, kept: Mapping[str, Any], waits: Any) -> str:
    """The control VM kept removed through admin, its host's (bootstrap.removed, with the retire's sentences): what is
    said of it, gone where no guest of the host's is at its VMID, or one is that carries none of its mark."""
    from claude_vm.control import bootstrap
    from claude_vm.pve import outside

    filled = {"name": kept["name"], "vmid": kept["vmid"], "host": kept["host"]}
    found = bootstrap._found(admin, bootstrap._kept_plan(kept), int(kept["vmid"]), 0.0, waits, bootstrap._quiet)
    if found is None:
        return VM_GONE.format(**filled, why="it was deleted already")
    entry, config = found
    if entry.type != "qemu" or (config is not None and not outside.marked(config.description, str(kept["mark"]))):
        return VM_GONE.format(**filled, why="the guest at its VMID carries none of its mark, so it was deleted already")
    bootstrap.removed(admin, folder, kept, waits, (UNPROVEN, HALF_REMOVED, retire.RETIRE))
    return VM_REMOVED.format(**filled)


def on_machine(home: Any, kept: Mapping[str, Any], record: Any, api: Callable[[], Any]) -> str:
    """Step 10 for a controller control --on put on a machine, which bootstrap.json keeps with no host (card L95):
    nothing deleted there, what is left said (ON_MACHINE), told or untold on the person's word (retire.untold), then
    its tailnet device deleted (_device): what is said."""
    from claude_vm.control import names

    address = str(kept["address"]).partition("/")[0]
    told = ON_UNTOLD if retire.untold(home) else ON_TOLD
    filled = {"accounts": ", ".join(names.ACCOUNTS), "store": names.KEYS_STATE, "bootstrap": names.BOOTSTRAP}
    said = ON_MACHINE.format(name=kept["name"], address=address, told=told, **filled)
    return f"{said} {_device(kept, record, api)}"


def _device(kept: Mapping[str, Any], record: Any, api: Callable[[], Any]) -> str:
    """The controller's tailnet device, which kept's TAILNET names, deleted by its node's ID through Tailscale's API on
    this computer (release.device, under its name alone), or named for the person: what is said, a control VM's where
    kept names a host, else a controller's (review 740's L1)."""
    from claude_vm.control import bootstrap
    from claude_vm.engine import release

    kind = "control VM" if kept["host"] else "controller"
    tailnet = kept.get(bootstrap.TAILNET) or {}
    name = str(tailnet.get("name") or kept["name"])
    if not tailnet:
        return DEVICE_UNKEPT.format(kind=kind, name=name, record=record)
    said, _ = release.device(api(), tailnet["node"], name.partition(".")[0], (), kind)
    said = said.removeprefix("logged out; ").removeprefix("logged out, but ")
    return DEVICE.format(kind=kind, name=name, said=said)
