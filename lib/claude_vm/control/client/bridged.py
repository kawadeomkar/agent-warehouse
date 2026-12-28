"""control --retire's acts of the held controller, asked from the computer over the bridge (card L68b, §16.11):
Bridged, retire.Held's acts, each on sessions of its own (transport.connect): the hand-back asked, approved and
collected unopened; each VM's key job followed; the hold and its waits (hold.py); the saves collected; the controller
told it is retired; a retire given up, held for the re-key its hand-back owes, and that re-key made (card L74)."""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import IO, Final

from claude_vm.control import names, retire
from claude_vm.control.client import hold, saves, state, transport
from claude_vm.control.service import api, retiring
from claude_vm.schema import printer
from claude_vm.schema.words import EXITS, PLACEHOLDER, Line
from claude_vm.secret import Secret
from claude_vm.text import one_line

SYNCED: Final = "The saves waiting on the controller {controller} were collected into {root}."
UNSYNCED: Final = (
    "error: the saves waiting on the controller {controller} were not all collected (said above): nothing of the"
    " record or the pool's mark was changed; {retire} run again collects them"
)
UNROOTED: Final = (
    "error: the saves waiting on the controller {controller} have no folder here ({why}): nothing of the record or the"
    " pool's mark was changed; {retire} run again collects them"
)
TOLD: Final = "The controller {controller} was told it is retired: it starts no job again, and its hold stands."
UNREACHED: Final = (
    "error: the controller {controller} could not be reached ({why}): nothing of the record or the pool's mark was"
    " changed; {retire} run again asks it again, and where the controller is dead, {take_over} with the last export"
    " {sync} collected takes the fleet back instead"
)
UNHANDED: Final = (
    "error: the controller {controller} did not hand its store back ({why}): nothing of the record or the pool's mark"
    " was changed; {retire} run again asks it again, and where the controller is dead, {take_over} with the last"
    " export {sync} collected takes the fleet back instead"
)
DEAD: Final = {
    "take_over": Line("init", {"import_": PLACEHOLDER, "take_over": True}, host_flag=""),
    "sync": Line("control", {"word": "sync"}, host_flag=""),
}
UNSAID_HANDBACK: Final = "its hand-back job {job} ended {state}: {why}"
NO_HANDBACK: Final = "its hand-back job {job} ended with no hand-back of it waiting"
UNKEYED: Final = (
    "error: {vm}: the controller did not put your keys on it ({why}): nothing of the record or the pool's mark was"
    " changed; {retire} run again asks it again"
)
UNSAID_KEYS: Final = "its key job {job} ended {state} without saying the keys put"
GONE: Final = "{vm} is no machine of the fleet's now, so no key was put on it."
SAID_NOTHING: Final = "it said no more"
REKEY: Final = "rekey"
UNGIVEN: Final = (
    "error: the controller {controller} did not take the retire's giving up ({why}): its retire stands as it was, and"
    " giving it up again asks it again"
)
UNREKEYED: Final = "error: the controller {controller}'s store was not re-keyed ({why}): it stays held for the re-key"
REKEYED: Final = (
    "The controller {controller}'s store is re-keyed: a new identity seals every secret, so no copy of the hand-back's"
    " wrap opens what it seals from now on; the retire is given up and the hold lifted."
)
REKEYED_OWED: Final = (
    "The controller {controller}'s store is re-keyed, but the controller still names it released (its key holder was"
    " not read): it stays held, and giving the retire up again lifts the hold once the key holder answers."
)
REKEYED_ELSEWHERE: Final = (
    "The controller {controller}'s store is re-keyed, but another computer's retire holds it ({why}): that computer's"
    " giving up, or retire.lift at a person's approval, lifts the hold."
)
REKEYED_UNGIVEN: Final = (
    "The controller {controller}'s store is re-keyed, but the retire was not given up ({why}): giving it up again"
    " lifts the hold."
)


def synced(
    controller: state.Controller,
    control_dir: Path,
    *,
    err: IO[str],
    connect: saves.Connect | None = None,
    environ: Mapping[str, str] | None = None,
) -> str:
    """Every save waiting on the controller collected as `aw control sync` collects it (saves.sync, its lines on err):
    SYNCED; retire.Refused with its exit status where one is not, the retire stopping before the record."""
    named = {"controller": controller.controller, "retire": retire.RETIRE}
    try:
        root = saves.root(environ)
    except ValueError as error:
        raise retire.Refused(printer.said(UNROOTED, {**named, "why": error}), EXITS["refused"]) from None
    status = saves.sync(controller, control_dir, root, err=err, connect=connect)
    if status != EXITS["done"]:
        raise retire.Refused(printer.said(UNSYNCED, named), status)
    return SYNCED.format(controller=controller.controller, root=root)


def told(session: hold.Session, controller: str) -> str:
    """retire.told over session, the controller kept as retired by the computer that holds it: TOLD; else
    retire.Refused with why alone, which the retire says (retire.UNTOLD)."""
    try:
        answer = session.call(retiring.TOLD, {})
    except transport.Answered as answered:
        raise retire.Refused(one_line(f"{answered.code}: {answered.message}", 300)) from None
    except transport.Lost as lost:
        raise retire.Refused(one_line(lost.why, 300)) from None
    if not isinstance(answer, Mapping) or answer.get("retired") is not True:
        raise retire.Refused(hold.UNREAD)
    return TOLD.format(controller=controller)


class Bridged:
    """retire.Held at this computer: the held controller's acts over the bridge, each blocking wait in a thread, each
    failure retire.Refused in its own sentence; err takes what the acts asked say on their way (an approval's link)."""

    def __init__(
        self,
        controller: state.Controller,
        control_dir: Path,
        *,
        err: IO[str],
        say: Callable[[str], None],
        connect: saves.Connect | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        environ: Mapping[str, str] | None = None,
        opened: saves.Connect | None = None,
    ) -> None:
        from claude_vm.control.client import control

        self.controller, self.control_dir, self.err, self.say = controller, control_dir, err, say
        self.connect: saves.Connect = connect or transport.connect
        self.opened: saves.Connect = opened or control._input
        self.sleep, self.clock, self.environ = sleep, clock, environ

    async def hold(self) -> retire.Hold:
        import asyncio

        return await asyncio.to_thread(self._sessioned, self._held)

    async def still(self) -> None:
        import asyncio

        await asyncio.to_thread(self._sessioned, lambda session: hold.still(session, self.controller.controller))

    async def synced(self) -> str:
        import asyncio

        err, environ = self.err, self.environ
        return await asyncio.to_thread(
            synced, self.controller, self.control_dir, err=err, connect=self.connect, environ=environ
        )

    async def handed_back(self) -> Path:
        import asyncio

        return await asyncio.to_thread(self._handed)

    async def keyed(self, vm: str) -> retire.Keyed:
        import asyncio

        return await asyncio.to_thread(self._keyed, vm)

    async def told(self) -> str:
        import asyncio

        return await asyncio.to_thread(self._told)

    async def given_up(self, rekey: bool) -> bool:
        import asyncio

        return await asyncio.to_thread(self._sessioned, lambda session: self._given_up(session, rekey))

    async def rekeyed(self, secret: Secret) -> retire.Rekeyed:
        """The store re-keyed (§16.11's rule 5): retiring.REKEY asked through its approval, then the passphrase,
        secret, sent once over the input channel to the key holder, then the retire given up to lift the hold: what
        was said, REKEYED where lifted, and whether it was given up; retire.Refused where it was not re-keyed."""
        import asyncio

        return await asyncio.to_thread(self._rekeyed, secret)

    def _given_up(self, session: transport.Session, rekey: bool) -> bool:
        try:
            answer = session.call(retiring.GIVEN_UP, {retiring.OWED: rekey})
        except transport.Answered as answered:
            raise self._said(UNGIVEN, f"{answered.code}: {answered.message}", EXITS["refused"]) from None
        except transport.Lost as lost:
            raise self._said(UNGIVEN, lost.why) from None
        owed = answer.get(retiring.OWED) if isinstance(answer, Mapping) else None
        if not isinstance(owed, bool):
            raise self._said(UNGIVEN, hold.UNREAD)
        return owed

    def _rekeyed(self, secret: Secret) -> retire.Rekeyed:
        import secrets

        from claude_vm.control.client import control

        acting = control._Acting(self.controller, self.control_dir, self.connect, self.sleep, self.clock, self.err)
        try:
            control.acted(acting, retiring.REKEY, {control.REQUEST_ID: secrets.token_hex(16)})
        except control.Ended as ended:
            raise self._said(UNREKEYED, "said above", ended.status) from None
        finally:
            acting.close()
        try:
            session = self.opened(self.controller, self.control_dir)
        except (transport.Lost, transport.Skewed, transport.Answered) as error:
            raise self._said(UNREKEYED, error) from None
        try:
            session.call(REKEY, {"secret": secret.reveal()})
        except transport.Answered as answered:
            raise self._said(UNREKEYED, f"{answered.code}: {answered.message}", EXITS["refused"]) from None
        except transport.Lost as lost:
            raise self._said(UNREKEYED, lost.why) from None
        finally:
            session.close()
        return self._lifted()

    def _lifted(self) -> retire.Rekeyed:
        named = {"controller": self.controller.controller}
        try:
            answer = self._sessioned(lambda session: session.call(retiring.GIVEN_UP, {retiring.OWED: False}))
        except transport.Answered as answered:
            words = REKEYED_ELSEWHERE if answered.code == retiring.ELSEWHERE else REKEYED_UNGIVEN
            return self._ungiven(words, f"{answered.code}: {answered.message}")
        except transport.Lost as lost:
            return self._ungiven(REKEYED_UNGIVEN, lost.why)
        except retire.Refused as refused:
            return self._ungiven(REKEYED_UNGIVEN, refused.sentence)
        owed = answer.get(retiring.OWED) if isinstance(answer, Mapping) else None
        if not isinstance(owed, bool):
            return self._ungiven(REKEYED_UNGIVEN, hold.UNREAD)
        return retire.Rekeyed((REKEYED_OWED if owed else REKEYED).format(**named), given_up=True)

    def _ungiven(self, words: str, why: object) -> retire.Rekeyed:
        said = one_line(str(why), 300).removeprefix("error: ").rstrip(".")
        return retire.Rekeyed(printer.said(words, {"controller": self.controller.controller, "why": said}), False)

    def _said(self, words: str, why: object, status: int = EXITS["failed"], **more: object) -> retire.Refused:
        said = one_line(str(why), 400).removeprefix("error: ").rstrip(".")
        named = {"controller": self.controller.controller, "retire": retire.RETIRE, "why": said, **DEAD, **more}
        return retire.Refused(printer.said(words, named), status)

    def _sessioned[T](self, act: Callable[[transport.Session], T]) -> T:
        try:
            session = self.connect(self.controller, self.control_dir)
        except (transport.Lost, transport.Skewed, transport.Answered) as error:
            raise self._said(UNREACHED, error) from None
        try:
            return act(session)
        finally:
            session.close()

    def _held(self, session: transport.Session) -> retire.Hold:
        opened: list[transport.Session] = []

        def again() -> transport.Session:
            try:
                opened.append(self.connect(self.controller, self.control_dir))
            except transport.Skewed as skewed:
                raise transport.Lost(str(skewed)) from None
            return opened[-1]

        try:
            return hold.held(
                session, self.controller.controller, say=self.say, again=again, clock=self.clock, sleep=self.sleep
            )
        finally:
            for each in opened:
                each.close()

    def _handed(self) -> Path:
        """The hand-back (names.RETIRE_HANDED) asked, waited for through its approval, its job followed; then its
        save of HANDBACK's kind fetched unopened (saves.handed_back)."""
        import secrets

        from claude_vm.control.client import control

        acting = control._Acting(self.controller, self.control_dir, self.connect, self.sleep, self.clock, self.err)
        try:
            answer = control.acted(acting, names.RETIRE_HANDED, {control.REQUEST_ID: secrets.token_hex(16)})
        except control.Ended as ended:
            words = retire.REKEY_OWED if ended.code == api.REKEYING else UNHANDED
            lines = {"rekey": retire.REKEY_LINE, "give_up": retire.GIVE_UP_LINE, "lift": retire.LIFT_LINE}
            raise self._said(words, "said above", ended.status, **lines) from None
        finally:
            acting.close()
        job = answer.get("id") if isinstance(answer, Mapping) else None
        if not isinstance(job, str):
            raise self._said(UNHANDED, f"it answered {names.RETIRE_HANDED} with no job's ID")
        ended, events = self._followed(job)
        if ended != "succeeded":
            why = UNSAID_HANDBACK.format(job=job, state=ended, why=_last_word(events))
            raise self._said(UNHANDED, why)
        try:
            listed = self._sessioned(lambda session: session.call(saves.LIST, {}))
        except transport.Answered as answered:
            raise self._said(UNHANDED, answered.message) from None
        except transport.Lost as lost:
            raise self._said(UNHANDED, lost.why) from None
        waiting = listed.get("saves") if isinstance(listed, Mapping) else None
        mine = [each for each in waiting if isinstance(each, Mapping)] if isinstance(waiting, list) else []
        found = [
            str(each.get("save"))
            for each in mine
            if each.get(saves.KIND) == saves.HANDBACK and str(each.get("save")).startswith(f"{job}-")
        ]
        if not found:
            raise self._said(UNHANDED, NO_HANDBACK.format(job=job))
        try:
            return saves.handed_back(self.controller, self.control_dir, found[-1])
        except saves.Failed as failed:
            raise self._said(UNHANDED, failed) from None

    def _keyed(self, vm: str) -> retire.Keyed:
        """The key job (names.RETIRE_KEYED) asked for vm by its name and followed: what its job said and whether it
        reached vm; a VM the fleet holds no more said as GONE, for the proof to leave out."""
        import secrets

        from claude_vm.control.client import remote
        from claude_vm.control.job import keyed
        from claude_vm.control.service import signins

        params = {"machine": vm, remote.REQUEST_ID: secrets.token_hex(16)}
        sessions: list[transport.Session] = []

        def reopen() -> transport.Session:
            sessions.append(self.connect(self.controller, self.control_dir))
            return sessions[-1]

        session: transport.Session | None = None
        try:
            job, session, _ = remote._start(names.RETIRE_KEYED, params, reopen(), reopen)
        except transport.Answered as answered:
            if answered.code == signins.NO_MACHINE:
                return retire.Keyed(GONE.format(vm=vm))
            raise self._said(UNKEYED, answered.message, vm=vm) from None
        except (transport.Lost, transport.Skewed, remote.Unasked, remote.Unknown) as error:
            raise self._said(UNKEYED, error, vm=vm) from None
        finally:
            for each in sessions:
                if each is not session:
                    each.close()
        ended, events = self._followed(job, session, [session])
        said = [each for each in events if each.get("kind") in (keyed.KEYED, keyed.UNREACHED)]
        if ended == "succeeded" and said:
            return retire.Keyed(str(said[-1].get("text") or ""), reached=said[-1].get("kind") == keyed.KEYED)
        why = _last_word(events) if ended != "succeeded" else UNSAID_KEYS.format(job=job, state=ended)
        raise self._said(UNKEYED, why, vm=vm)

    def _followed(
        self, job: str, session: transport.Session | None = None, sessions: list[transport.Session] | None = None
    ) -> tuple[str, list[Mapping[str, object]]]:
        """job followed to its end on session, then on sessions of its own, each of them and sessions closed at its
        end: its state (why it was not followed, where it was not) and its events; KeyboardInterrupt where a second
        Ctrl-C stops following."""
        from claude_vm.control.client import follow

        events: list[Mapping[str, object]] = []
        sessions = sessions if sessions is not None else []

        def reopen() -> transport.Session:
            sessions.append(self.connect(self.controller, self.control_dir))
            return sessions[-1]

        def said(line: str) -> None:
            print(line, file=self.err)

        try:
            ended = follow.follow(job, events.append, reopen, session, say=said, sleep=self.sleep)
        finally:
            for each in sessions:
                each.close()
        if ended.stopped:
            raise KeyboardInterrupt
        return ended.state or ended.skewed or ended.lost or "unfollowed", events

    def _told(self) -> str:
        try:
            session = self.connect(self.controller, self.control_dir)
        except (transport.Lost, transport.Skewed, transport.Answered) as error:
            raise retire.Refused(one_line(str(error), 300).removeprefix("error: ")) from None
        try:
            return told(session, self.controller.controller)
        finally:
            session.close()


def _last_word(events: list[Mapping[str, object]]) -> str:
    ends = [str(each.get("text")) for each in events if each.get("kind") == "end" and not each.get("machine")]
    return (ends[-1] if ends else "").removeprefix("Refused: ").removeprefix("Failed: ") or SAID_NOTHING
