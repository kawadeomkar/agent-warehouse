"""A raise at each point where Python takes a signal, one point a call: the model of an end at once that a signal's
handler raises in the run's thread, wherever it is (lib/claude_vm/runs/whole.py, docs/architecture/engine.md §16.8).

Python runs a signal's handler only at certain points of the main thread's code: as a function starts or a generator
goes on (RESUME), once a call of a C function has returned (its CALL, before the next instruction), and at a loop's
backward jump. Each is a point here, found by sys.monitoring in the code objects given: PY_START and PY_RESUME, C_RETURN
(attributed to the call), and an INSTRUCTION event at each JUMP_BACKWARD (a JUMP event would be raised at the jump's
target, which another handler may cover). `raising(op, codes, raise_)` calls op once for each point it reaches, the
n-th time with raise_() called at its n-th point, and yields what each call did, until a call reaches no n-th point.
Where Python's 3.14 compiles a `with` as a CALL of `__enter__` before the `with`'s exit is armed, the C_RETURN of a C
`__enter__` is that window; 3.13's BEFORE_WITH calls it with no point there, as 3.13 takes no signal there.
"""

from __future__ import annotations

import dis
import sys
import threading
import types
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass

# The tool's id: neither the debugger's (0), coverage's (1), the profiler's (2) nor the optimizer's (5).
TOOL = 4
EVENTS = sys.monitoring.events
POINTS = EVENTS.PY_START | EVENTS.PY_RESUME | EVENTS.CALL | EVENTS.INSTRUCTION


class Raised(KeyboardInterrupt):
    """The end at once raised at a point: a KeyboardInterrupt, as the ladder's Abandoned is."""


@dataclass
class Call:
    """One call of op: the point raised at (its code's name and offset), and the kind of what op raised, None where it
    raised nothing. The error itself is dropped before the call is yielded, as the ladder drops an end at once it has
    taken, so that what its frames held (a generator's context manager) is let go as it would be."""

    at: int
    where: tuple[str, int] | None
    raised: type[BaseException] | None


def codes(*owners: object) -> set[types.CodeType]:
    """Every code object of owners - modules, classes, functions - and each nested in them, a function's wrapped one
    (contextlib's decorators) too."""
    found: set[types.CodeType] = set()
    seen: set[int] = set()

    def code(each: types.CodeType) -> None:
        if each in found:
            return
        found.add(each)
        for const in each.co_consts:
            if isinstance(const, types.CodeType):
                code(const)

    def walk(owner: object) -> None:
        if id(owner) in seen:
            return
        seen.add(id(owner))
        if isinstance(owner, types.CodeType):
            code(owner)
        elif isinstance(owner, (types.FunctionType, types.MethodType)):
            code(getattr(owner, "__func__", owner).__code__)
            wrapped = getattr(owner, "__wrapped__", None)
            if wrapped is not None:
                walk(wrapped)
        elif isinstance(owner, (staticmethod, classmethod)):
            walk(owner.__func__)
        elif isinstance(owner, property):
            for each in (owner.fget, owner.fset, owner.fdel):
                if each is not None:
                    walk(each)
        elif isinstance(owner, type):
            for each in vars(owner).values():
                walk(each)
        elif isinstance(owner, types.ModuleType):
            for each in vars(owner).values():
                if isinstance(each, type) and each.__module__ != owner.__name__:
                    continue
                if isinstance(each, types.FunctionType) and each.__module__ != owner.__name__:
                    continue
                if isinstance(each, (type, types.FunctionType)):
                    walk(each)

    for owner in owners:
        walk(owner)
    return found


def _back_edges(code: types.CodeType) -> frozenset[int]:
    return frozenset(each.offset for each in dis.get_instructions(code) if each.opname == "JUMP_BACKWARD")


def _once(op: Callable[[], object], watched: set[types.CodeType], raise_: Callable[[], None], at: int) -> Call:
    """op called once, raise_() called at its at-th point in watched, in this thread."""
    thread = threading.get_ident()
    edges = {code: _back_edges(code) for code in watched}
    count = 0
    where: tuple[str, int] | None = None

    def point(code: types.CodeType, offset: int) -> None:
        nonlocal count, where
        if code not in watched or threading.get_ident() != thread or where is not None:
            return
        count += 1
        if count == at + 1:
            where = (code.co_qualname, offset)
            raise_()

    def started(code: types.CodeType, offset: int) -> None:
        point(code, offset)

    def returned(code: types.CodeType, offset: int, _callable: object, _arg0: object) -> None:
        point(code, offset)

    def instruction(code: types.CodeType, offset: int) -> None:
        if offset in edges.get(code, ()):
            point(code, offset)

    monitoring = sys.monitoring
    monitoring.use_tool_id(TOOL, "raises")
    try:
        monitoring.register_callback(TOOL, EVENTS.PY_START, started)
        monitoring.register_callback(TOOL, EVENTS.PY_RESUME, started)
        monitoring.register_callback(TOOL, EVENTS.C_RETURN, returned)
        monitoring.register_callback(TOOL, EVENTS.INSTRUCTION, instruction)
        for code in watched:
            monitoring.set_local_events(TOOL, code, POINTS)
        raised: type[BaseException] | None = None
        try:
            op()
        except BaseException as error:
            raised = type(error)
    finally:
        for code in watched:
            monitoring.set_local_events(TOOL, code, 0)
        for event in (EVENTS.PY_START, EVENTS.PY_RESUME, EVENTS.C_RETURN, EVENTS.INSTRUCTION):
            monitoring.register_callback(TOOL, event, None)
        monitoring.free_tool_id(TOOL)
    return Call(at, where, raised)


def raising(
    op: Callable[[], object], watched: Iterable[types.CodeType], raise_: Callable[[], None], most: int = 5000
) -> Iterator[Call]:
    """op called again and again, the n-th time with raise_() at its n-th point, each call yielded once it has
    returned or raised, until one reaches no n-th point (that call yielded too, its where None); most calls at most."""
    watched = set(watched)
    for at in range(most):
        call = _once(op, watched, raise_, at)
        yield call
        if call.where is None:
            return
    raise AssertionError(f"op still reached a {most}-th point")
