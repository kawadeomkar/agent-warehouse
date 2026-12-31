"""A host opened in a job (card L46k, docs/architecture/engine/11-control.md §16.11), as a computer's run opens it but
with no vault: from the fleet's record and its hosts' host.yml and anchors the service handed (control/layer.py's
files), written into a fleet's home of the job's own, the layer's settings with the run's --set words over them, the
vault's map the rows the job's grant allows from the key holder, no vault's key, and a base run of the job's own in
that home's jobs/, beside its locks, with its run directory (card L59b)."""

from __future__ import annotations

import dataclasses
import functools
import os
from collections.abc import Callable, Coroutine, Mapping, Sequence
from typing import TYPE_CHECKING, Any, Final

from claude_vm.control import layer

if TYPE_CHECKING:
    import asyncio

    from claude_vm.control.job.images import Opened, Unopened
    from claude_vm.control.job.main import Context
    from claude_vm.control.service import jobs
    from claude_vm.fleet import hosts, overrides, paths
    from claude_vm.fleet.opened import Held
    from claude_vm.runs import attached
    from claude_vm.secret import Secret

HOME: Final = "fleet"
UNSET: Final = "secret.unset"
# §16.11
UNVAULTED: Final = "no vault is opened at a controller, so a job keeps no machine's key in it"
UNHANDED: Final = "The service handed the job no fleet's record (fleet.json), so no host is opened from it."
UNNAMED: Final = "{host} is not the host the job's grant names ({target}), so it is not opened"
UNLISTED: Final = "the service handed the job no machines.yml, so no machine it lists is known to the job"
UNREAD: Final = "{host}'s host.yml was not handed to the job: the service could not read it"
UNGIVEN: Final = "the key holder gave the job no {entry} ({code}), so {host} is not opened"
# §16.11
PASSWORD: Final = "vm_password"
PUBLIC: Final = "fleet key's public line"
READER: Final = "probe key's public line"
HELD_SECONDS: Final = 60.0
ON_LOOP: Final = "the key holder was asked on the job's own loop, which would wait on itself, or once it had ended"
UNKEYED: Final = "the key holder did not answer {verb} for {identity} ({code})"
UNHOPPED: Final = "the key holder gave the job no hop's key ({code}), so no VM of {host} is reached through its hop"
UNKEPT: Final = "the service handed no host key of the hop's, so no VM of {host} is reached through it"
SKIPPED: Final = frozenset({"host.unfiled", "grant.refused"})


@dataclasses.dataclass(frozen=True)
class Fleet:
    """The hosts a job opens (main.Reach's opened, hosts and home): a verb's run's, and the images' kinds'."""

    def home(self, ctx: Context) -> paths.Home:
        """The fleet's home of the job's own (the module's home), whose machines.yml a destroy is held to first."""
        return home(ctx)

    async def opened(self, ctx: Context, host: str, words: Sequence[str]) -> Opened:
        """host opened for one run with its --set words, and the engine's run it works under: see the module's
        docstring; verbs.ALONE, the listed machines alone with no Proxmox host, as fleet.open_machines opens them.
        fleet.Refused, in one sentence, where it is not opened."""
        import asyncio

        from claude_vm.control.job import images, verbs
        from claude_vm.fleet import overrides
        from claude_vm.fleet.opened import Refused, connect, machines_alone, sentence

        target = _target(ctx)
        if target is not None and host not in target:
            raise Refused(UNNAMED.format(host=host, target=", ".join(target)))
        where = await asyncio.to_thread(home, ctx)
        reached = None if host == verbs.ALONE else await asyncio.to_thread(_reached, where, host)
        vault = await vaulted(ctx, host, leave=_left(ctx, host, words))
        try:
            run = overrides.run_values(words, secrets=tuple(vault.values()), environ=os.environ)
            values = _values(ctx, host, run)
        except overrides.Refused as refused:
            raise Refused(sentence(refused)) from None
        values = {**values, **await managed(ctx, host)}
        lines, read = await public(ctx, host, where), await reader(ctx, host)
        if reached is None:
            alone = functools.partial(machines_alone, environ=os.environ, vault=vault, vault_key=None)
            opened = await asyncio.to_thread(alone, where, values)
            keys = _held(ctx, asyncio.get_running_loop(), None, ctx.shared)
        else:
            opened = await asyncio.to_thread(connect, where, reached, values, environ=os.environ, vault=vault)
            hop = functools.partial(_hop, ctx, host, opened.fields)
            keys = _held(ctx, asyncio.get_running_loop(), hop, ctx.shared)
        held = dataclasses.replace(opened, unvaulted=UNVAULTED, taken=_taken(ctx), held=keys, keys=lines, reader=read)
        return images.Opened(held, _run(ctx, where, host), None, lines)

    async def hosts(self, ctx: Context, host: str | None) -> Sequence[Opened | Unopened]:
        """host opened for an image's job (images.Hosts): images.Failed, naming it, where it is not; or every host the
        service handed where None, one not opened its own line (images.Unopened). The hosts opened are closed where
        another raises."""
        from claude_vm.control.job import images
        from claude_vm.fleet.opened import Refused, sentence

        given = ctx.files
        handed = given.get(layer.HOSTS) if given is not None else None
        named = [host] if host is not None else sorted(handed) if isinstance(handed, Mapping) else []
        found: list[Opened | Unopened] = []
        for name in named:
            try:
                found.append(await self.opened(ctx, name, ()))
            except Refused as refused:
                why = f"{name} was not opened: {sentence(refused)}"
                if host is not None:
                    raise images.Failed(why) from None
                found.append(images.Unopened(name, why))
            except BaseException:
                _closed(found)
                raise
        return found


def _closed(found: Sequence[Opened | Unopened]) -> None:
    """Each host of found opened, closed."""
    from claude_vm.control.job import images

    for each in found:
        if isinstance(each, images.Opened):
            each.host.close()


def hosted_plans() -> Mapping[str, jobs.Plan]:
    """Each kind whose grant is opened with the hosts its plan's reached names (Allowed.hosted), and that plan."""
    from claude_vm.control import names
    from claude_vm.control.job import keyed, status_read, tailscale

    return {
        names.READ_STATUS: status_read.PLAN, names.RETIRE_KEYED: keyed.PLAN,
        **dict.fromkeys(tailscale.KINDS, tailscale.PLAN),
    }  # fmt: skip


def _target(ctx: Context) -> tuple[str, ...] | None:
    """The hosts the job's grant names: a hosted kind's, by its plan's reached, the grant's own function (card L68b);
    else verbs' hosted or the images' host; None where the grant is every host's."""
    from claude_vm.control.job import images, verbs
    from claude_vm.control.keys.service import GRANTS

    allowed = GRANTS.get(ctx.method)
    if allowed is not None and allowed.every_host:
        return None
    plan = hosted_plans().get(ctx.method)
    if plan is not None and plan.reached is not None:
        return plan.reached({"arguments": ctx.arguments})
    named = ctx.arguments.get(verbs.HOSTED, ctx.arguments.get(images.HOST))
    return (named,) if isinstance(named, str) and named else ()


def home(ctx: Context) -> paths.Home:
    """The fleet's home of the job's own (HOME, in its home), made once from the files the service handed: fleet.json
    by its one writer (record.write), each host's host.yml and anchor by theirs (hosts.write), a host whose files the
    service could not read left out; machines.yml, the alias file and the settings files read from what it handed
    (paths.Handed, card L58), never written. fleet.Refused where it handed no record or one is refused."""
    from claude_vm.fleet import hosts, paths, record
    from claude_vm.fleet.opened import Refused, sentence

    where = dataclasses.replace(paths.held(os.path.join(ctx.home, HOME)), handed=_handed(ctx))
    if record.path(where).exists():
        return where
    given = ctx.files
    text = given.get(layer.RECORD) if given is not None else None
    handed = given.get(layer.HOSTS) if given is not None else None
    if not isinstance(text, str) or not isinstance(handed, Mapping):
        raise Refused(UNHANDED)
    try:
        record.write(where, record.handed(text))
        layout = hosts.Layout(where, os.environ)
    except (record.Refused, hosts.Refused, paths.Refused, OSError) as error:
        raise Refused(sentence(error)) from None
    for name, each in sorted(handed.items()):
        if isinstance(each, Mapping):
            _written(layout, str(name), each)
    return where


def _handed(ctx: Context) -> paths.Handed:
    """What the job reads in place of the fleet's files its home does not hold, from what the service handed
    (layer.LISTED, UNLISTED and ALIASES; Context.layers), with each host whose files it could not read (layer.HOSTS'
    None), the control VM's own ID (layer.SELF) and each host's VMs (layer.VMS): machines.yml unread where it handed
    none of it."""
    from claude_vm.fleet import paths

    given = ctx.files or {}
    text, unlisted, aliases = (given.get(key) for key in (layer.LISTED, layer.UNLISTED, layer.ALIASES))
    if not isinstance(text, str) or not isinstance(unlisted, str):
        text, unlisted = "", UNLISTED
    held = given.get(layer.HOSTS)
    unread = tuple(sorted(name for name, files in held.items() if files is None)) if isinstance(held, Mapping) else ()
    own = given.get(layer.SELF)
    held_aliases = aliases if isinstance(aliases, str) else ""
    own_id = own if isinstance(own, str) else ""
    return paths.Handed(text, unlisted, held_aliases, ctx.layers, unread, own_id, _vms(given.get(layer.VMS)))


def _vms(given: object) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """The names of each host's VMs the service handed (layer.VMS), by host, one's left out where they are not names."""
    held = given if isinstance(given, Mapping) else {}
    return tuple(
        (host, tuple(names))
        for host, names in sorted(held.items())
        if isinstance(host, str) and isinstance(names, list) and all(isinstance(one, str) for one in names)
    )


def _written(layout: hosts.Layout, name: str, given: Mapping[str, Any]) -> None:
    """name's host.yml and anchor as the service handed them, by host.yml's one writer; fleet.Refused where they are
    not what the reader takes or cannot be written."""
    from claude_vm.fleet import hosts, paths
    from claude_vm.fleet.opened import Refused, sentence

    fields, pem = given.get(layer.FIELDS), given.get(layer.ANCHOR)
    if not isinstance(fields, Mapping):
        raise Refused(UNREAD.format(host=name))
    kept = {key: value for key, value in fields.items() if key not in ("trust_kind", "fingerprint")}
    kind, printed = fields.get("trust_kind"), fields.get("fingerprint") or ""
    anchor = hosts.Anchor(pem, str(kind), str(printed)) if isinstance(pem, str) else None

    def change(raw: dict[object, object]) -> None:
        raw.update(kept)

    try:
        hosts.write(layout, name, hosts.MISSING, change=change, anchor=anchor)
    except (hosts.Refused, paths.Refused, OSError) as error:
        raise Refused(sentence(error)) from None


def _reached(where: paths.Home, name: str) -> hosts.Reached:
    """name, a host of the job's fleet's home, as a run reaches it by --host: its host.yml, its anchor and the fleet's
    other hosts by their addresses; fleet.Refused where it is none of the home's."""
    from claude_vm.fleet import hosts
    from claude_vm.fleet.opened import Refused, sentence
    from claude_vm.hosts import model

    layout = hosts.Layout(where, os.environ)
    try:
        folders = layout.folders()
        if name not in folders:
            raise Refused(UNREAD.format(host=name))
        fields = layout.fields(name)
        anchor = layout.anchor(name, fields)
        folder, first = f"{hosts.HOSTS_REL}/{name}", folders == [name]
        host = model.Host(name=name, folder=folder, first=first, address=fields.address)
        others = layout.others_of(host) if len(folders) > 1 else ()
    except hosts.Refused as refused:
        raise Refused(sentence(refused)) from None
    choice = model.Choice(host=host, many=len(folders) > 1, routed=False, current="")
    return hosts.Reached(choice=choice, host=host, fields=fields, anchor=anchor, others=others, notes=())


async def vaulted(ctx: Context, host: str, leave: frozenset[str] = frozenset()) -> dict[str, Secret]:
    """The vault's map for a run against host: each row of the vault's (fleet/secrets.py's) the job's grant allows but
    those of leave, the host's own for a row of a host's (none on no host: verbs.ALONE), from the key holder; one it
    keeps no value of left out; fleet.Refused, naming the entry, where it refuses another."""
    from claude_vm.control.job import verbs
    from claude_vm.control.keys.service import GRANTS
    from claude_vm.control.service.api import Refused as Answered
    from claude_vm.fleet import secrets
    from claude_vm.fleet.opened import Refused

    allowed = GRANTS.get(ctx.method)
    rows = frozenset() if allowed is None else allowed.get
    vault: dict[str, Secret] = {}
    for row in secrets.ROWS:
        if row.name not in rows or row.name in leave or (row.scope == "host" and host == verbs.ALONE):
            continue
        entry = secrets.entry(row.name, host=host if row.scope == "host" else None)
        try:
            vault[entry] = await ctx.secret(entry)
        except Answered as refused:
            if refused.code != UNSET:
                raise Refused(UNGIVEN.format(entry=entry, code=refused.code, host=host)) from None
    return vault


async def managed(ctx: Context, host: str) -> dict[str, overrides.Value]:
    """The fleet's settings the key holder keeps that the job's grant reads (Allowed.settings), each as the fleet's
    file sets it; one it keeps none of left at its default; fleet.Refused, naming it, where it refuses another (card
    L59c)."""
    from claude_vm.control.keys.service import GRANTS
    from claude_vm.control.service.api import Refused as Answered
    from claude_vm.fleet import overrides
    from claude_vm.fleet.opened import Refused

    allowed = GRANTS.get(ctx.method)
    found: dict[str, overrides.Value] = {}
    for name in sorted(() if allowed is None else allowed.settings):
        try:
            found[name] = overrides.Value(name, await ctx.setting(name), overrides.FLEET)
        except Answered as refused:
            if refused.code != UNSET:
                raise Refused(UNGIVEN.format(entry=name, code=refused.code, host=host)) from None
    return found


async def public(ctx: Context, host: str, where: paths.Home) -> tuple[str, ...]:
    """The public lines a VM the job makes on host takes in its first boot's keys besides vm_ssh_public_keys: the fleet
    key's, which the job's ssh signs with through the relay, asked of the key holder where the grant allows it
    (Allowed.public: the kinds that make VMs and open hosts here), in the product's form naming the record's fleet and
    controller as the hand-over writes it (keylines.product_line), none for another; fleet.Refused where not given."""
    import asyncio

    from claude_vm.control.job.main import Refused as Unanswered
    from claude_vm.control.keys.service import GRANTS
    from claude_vm.control.service.api import Refused as Answered
    from claude_vm.fleet import record
    from claude_vm.fleet.opened import Refused
    from claude_vm.guest import keylines
    from claude_vm.guest import keys as ssh_keys

    allowed = GRANTS.get(ctx.method)
    if allowed is None or not allowed.public:
        return ()
    try:
        line = await ctx.public()
    except Answered as refused:
        raise Refused(UNGIVEN.format(entry=PUBLIC, code=refused.code, host=host)) from None
    except Unanswered as refused:
        raise Refused(f"{host} is not opened: {refused}") from None
    held, key = await asyncio.to_thread(record.read, where), ssh_keys.parsed(line)
    if held is None or key is None:
        raise Refused(UNHANDED)
    return (keylines.product_line(key, held.fleet, held.controller),)


async def reader(ctx: Context, host: str) -> str:
    """The probe key's public line, "<type> <base64>", which configure puts on a listed machine as the read job's
    (keylines.add_reader), asked of the key holder where the grant's kind writes it (Allowed.reader); "" for another
    kind; fleet.Refused, naming it, where it is not given (card L84)."""
    from claude_vm.control.job.main import Refused as Unanswered
    from claude_vm.control.keys import store
    from claude_vm.control.keys.service import GRANTS
    from claude_vm.control.service.api import Refused as Answered
    from claude_vm.fleet.opened import Refused

    allowed = GRANTS.get(ctx.method)
    if allowed is None or not allowed.reader:
        return ""
    try:
        return await ctx.public(store.PROBE_KEY)
    except Answered as refused:
        raise Refused(UNGIVEN.format(entry=READER, code=refused.code, host=host)) from None
    except Unanswered as refused:
        raise Refused(f"{host} is not opened: {refused}") from None


def _values(ctx: Context, host: str, run: Mapping[str, object]) -> Mapping[str, Any]:
    """Every setting's value for the run against host, the run's own over the layer's; fleet.Refused where the job was
    handed no layer or it cannot be read."""
    from claude_vm.control.job.main import Refused as Unhanded
    from claude_vm.fleet.opened import Refused

    try:
        return ctx.values(host, run=run)
    except Unhanded as refused:
        raise Refused(str(refused)) from None


def _left(ctx: Context, host: str, words: Sequence[str]) -> frozenset[str]:
    """The rows a run never asks: a deploy's that reaches no VM it names (verbs.reaches_none), or names listed machines
    alone (verbs.NAMED_MACHINES, review 703's M2), vm_password, which only the VMs a run names take (card L59); a
    destroy's with its release off, what a release alone reads, and vm_password too with its save off (review 707's
    L6). None left where its words are refused, which the run then says."""
    from claude_vm.control import names
    from claude_vm.control.job import verbs
    from claude_vm.control.keys.service import TAILSCALE_API
    from claude_vm.fleet import overrides
    from claude_vm.fleet.opened import Refused

    if ctx.method == names.DEPLOY:
        typed, listed = ctx.arguments.get("names"), ctx.arguments.get(verbs.NAMED_MACHINES)
        every = isinstance(typed, list) and isinstance(listed, list) and len(typed) == len(listed) > 0
        return frozenset({PASSWORD}) if verbs.reaches_none(ctx.arguments) or every else frozenset()
    if ctx.method != names.DESTROY:
        return frozenset()
    try:
        values = _values(ctx, host, overrides.run_values(words, secrets=(), environ=os.environ))
    except (overrides.Refused, Refused):
        return frozenset()
    if values["destroy_release"].value is not False:
        return frozenset()
    unsaved = values["destroy_save_sessions"].value is False
    return frozenset({"github_token", *TAILSCALE_API, *((PASSWORD,) if unsaved else ())})


def _held(
    ctx: Context,
    loop: asyncio.AbstractEventLoop,
    hopping: Callable[[str], Coroutine[Any, Any, Mapping[str, object]]] | None = None,
    control: str = "",
) -> Held:
    """The key holder as the job's run asks it from a worker thread (fleet.opened.Held, card L59): each VM's key its
    grant names (Context.known), one it files none of or names not left out; a key filed (Context.file), Differs where
    it holds another (Q6), taken back (Context.unfile); the hop hopping makes, once a control directory, and the job's
    own control directory (card L59b). fleet.Refused where it answers otherwise, waits past HELD_SECONDS (the ask then
    cancelled), or is asked on loop."""
    import asyncio
    import concurrent.futures

    from claude_vm.control.service.api import Refused as Answered
    from claude_vm.fleet.opened import Differs, Held, Refused

    def asked(made: Callable[[], Coroutine[Any, Any, Any]]) -> Any:
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            raise Refused(ON_LOOP)
        if loop.is_closed():
            raise Refused(ON_LOOP)
        asking = asyncio.run_coroutine_threadsafe(made(), loop)
        try:
            return asking.result(HELD_SECONDS)
        except concurrent.futures.TimeoutError:
            asking.cancel()
            raise Refused(f"the key holder did not answer within {HELD_SECONDS:g} seconds") from None

    def keys(identities: Sequence[str]) -> Mapping[str, tuple[str, ...]]:
        found: dict[str, tuple[str, ...]] = {}
        for identity in dict.fromkeys(identities):
            try:
                found[identity] = (str(asked(lambda one=identity: ctx.known(one))),)
            except Answered as refused:
                if refused.code not in SKIPPED:
                    raise Refused(UNKEYED.format(verb="host.key", identity=identity, code=refused.code)) from None
        return found

    def file(identity: str, key: str) -> bool:
        try:
            return bool(asked(lambda: ctx.file(identity, key)))
        except Answered as refused:
            if refused.code == "host.differs":
                raise Differs(identity) from None
            raise Refused(UNKEYED.format(verb="host.file", identity=identity, code=refused.code)) from None

    def unfile(identity: str) -> bool:
        try:
            return bool(asked(lambda: ctx.unfile(identity)))
        except Answered as refused:
            raise Refused(UNKEYED.format(verb="host.unfile", identity=identity, code=refused.code)) from None

    made: dict[str, Mapping[str, object]] = {}

    def hop(control: str) -> Mapping[str, object]:
        if hopping is not None and control not in made:
            made[control] = asked(lambda: hopping(control))
        return made[control]

    return Held(keys, file, unfile, None if hopping is None else hop, control)


async def _hop(ctx: Context, host: str, fields: hosts.HostFile, control: str) -> Mapping[str, object]:
    """host's hop to its VMs, its socket in control (Held.hop, card L59b, Q7): at its host.yml's address, jump (else
    ssh_user) and port, its host keys the lines the service handed (layer.HOP_KEYS) and its key the key holder keeps
    (store.HOP_KEY), asked here alone, in the job's own agent, which every line of the hop's names (reach.hopped).
    fleet.Refused where none of the hop's host keys is handed (asked nothing then), the key holder gives no key, or the
    agent takes none."""
    from claude_vm.control.job import reach
    from claude_vm.control.job.main import Refused as Unreached
    from claude_vm.control.keys import store
    from claude_vm.control.service.api import Refused as Answered
    from claude_vm.fleet.opened import Refused

    given = ((ctx.files or {}).get(layer.HOSTS) or {}).get(host)
    lines = given.get(layer.HOP_KEYS) if isinstance(given, Mapping) else None
    kept = tuple(one for one in lines if isinstance(one, str)) if isinstance(lines, list) else ()
    if not kept:
        raise Refused(UNKEPT.format(host=host))
    try:
        key = await ctx.secret(store.HOP_KEY)
    except Answered as refused:
        raise Refused(UNHOPPED.format(code=refused.code, host=host)) from None
    hop_at = (fields.address, fields.jump or fields.ssh_user, fields.ssh_port)
    try:
        settings, _ = await reach.hopped(ctx, key, host, hop_at, kept, control)
    except Unreached as refused:
        raise Refused(str(refused)) from None
    return settings


def _taken(ctx: Context) -> frozenset[str]:
    """The identities of the VMs taken the service handed (layer.TAKEN), each a VM's; none where it handed none."""
    from claude_vm import checks

    given = (ctx.files or {}).get(layer.TAKEN)
    found = given if isinstance(given, list) else []
    return frozenset(one for one in found if isinstance(one, str) and checks.HOST_KEY_ALIAS_RE.fullmatch(one))


def _run(ctx: Context, where: paths.Home, host: str) -> attached.Context:
    """The engine's run a host opened for a job works under: a base run of the job's own, in the jobs/ of the job's
    fleet home where, beside its locks, with its run directory (rundir.make; card L59b), its end the job's ladder's
    (attached.held), which removes that directory; registered by the kind."""
    from claude_vm.fleet import paths
    from claude_vm.runs import attached, rundir
    from claude_vm.runs import job as base

    made = base.create(paths.jobs_dir(where), ctx.method, f"{ctx.method} {host}", host, [], {"kind": "detach"}, False)
    rundir.make(made)
    return attached.held(made)
