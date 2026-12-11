"""The product's stdout callback for layer 1's child: each event of the play as one line of JSON on the events pipe, and
nothing on the terminal (docs/architecture/engine/10-guest.md §16.10).

Only the configuration layer 1 generates names it (lib/claude_vm/guest/layer1.py's CALLBACK and CALLBACKS): any other
ansible.cfg names its own folder, never this one. The pipe's write end is the descriptor AGENT_WAREHOUSE_EVENTS names,
which the run handed over and alone reads (lib/claude_vm/guest/events.py); it is made non-inheritable here at once, so
that no program a task starts holds it. A child started without one has no events to write, and refuses to start.

The events: a play's start (`play`), a task's (`task`), a result (`ok`, `changed`, `failed`, `skipped`, `unreachable`,
an item of a loop with `item`), a retry (`retry`), a diff (`diff`) and the recap (`stats`), with the task's name and its
part, the role it is in. A skip says whether a condition made it (`condition`: a false `when`, of the task or of each
item of its loop), by which F21's check tells a task it evaluated from one check mode skipped unrun. A result says
its message, and where it failed, was unreachable or the run was given -v, its output, return code and exception;
never more of a result than those, and never of a result Ansible censored for no_log: of one, only its kind, its task
and whether a condition skipped it, and none of its message, exception, warnings, item or diff, which
ansible-core 2.21 keeps in a censored result's `exception` and `warnings` and hands a callback whole. A diff is written
only in a run given --diff (F21's --check --diff), never for a task's own `diff: true` alone. A fault of a hook here is
written as an event of its own (`fault`, the hook and the error's type, no words of it), so that a result never
vanishes unseen, which Ansible's default of a warning for a failing callback would let happen.

A result's message, its item and its output are written as the values they are: a string as a string, and a mapping or a
list as one, never as JSON text inside a string, whose escaping (a quote, a backslash, a line break, a character outside
ASCII) would hide a secret in it from the run's strike by its exact text. Each string Ansible handed over, a mapping's
keys among them, passes through `masked`, ansible-core's mask_secrets(), which puts MASK for every secret Ansible
registered (a become password read by the command line, a value a module's no_log argument received, a value given
register_secret), wherever it is; this module's own words (OWN: an event's kind, a recap's count names, a fault's
fields) are written as they are. A masking that fails writes MASK for that string, and is said once as a fault of its
own (hook MASKING). A string longer than STRING_MOST keeps its end from the first line break inside it, never a part of
a line, so that no secret is cut in two before the run strikes it by its exact value; one with no line break there is
left out, said by its length. The run strikes every string of the structure of every secret it opened and makes it
plain, and only then makes the structure text (events.py): this module writes, and decides nothing of what a person
reads.

Writing is under a lock, since Ansible calls a callback from its main thread and its results thread. The first write
that fails (EPIPE, its reader gone, or any other error, said once as a warning: no reader, no run) ends the writing and
the play: from then on every hook the main thread calls raises KeyboardInterrupt, Ctrl-C's own end of a play, the
failed one where it was the main thread's, the task in flight's result where it was the results thread's, and
v2_runner_on_start, the last call before a task's worker is forked: no task starts past the one in flight. No signal
is sent (docs/architecture/engine/10-guest.md §16.10).
"""

from __future__ import annotations

DOCUMENTATION = """
    name: aw_events
    type: stdout
    short_description: each event of the play as one line of JSON on agent-warehouse's events pipe
    description:
      - Writes each event of the play as one line of JSON to the descriptor AGENT_WAREHOUSE_EVENTS names, and nothing
        to the terminal. Only the configuration agent-warehouse's layer 1 generates names it.
    requirements:
      - set as stdout_callback in the configuration layer 1 generates
"""

import functools
import json
import os
import re
import threading
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Concatenate, override

from ansible import context
from ansible.module_utils.secrets import mask_secrets
from ansible.plugins.callback import CallbackBase

if TYPE_CHECKING:
    from ansible.executor.stats import AggregateStats
    from ansible.executor.task_result import CallbackTaskResult
    from ansible.inventory.host import Host
    from ansible.playbook.play import Play
    from ansible.playbook.task import Task
    from ansible.utils.display import Display

# The variable that names the events pipe's descriptor: layer1.py's EVENTS_VARIABLE, which tests hold equal.
VARIABLE = "AGENT_WAREHOUSE_EVENTS"
# The kinds of event written, in the order a play meets them.
KINDS = ("play", "task", "ok", "changed", "failed", "skipped", "unreachable", "retry", "diff", "stats", "fault")
# The longest string written whole: beyond it, its end from a line break.
STRING_MOST = 256 * 1024
# The most warnings of one result written, and the most links of an error's chain followed.
WARNINGS_MOST = 20
CHAIN_MOST = 10
MASK = "$REDACTED$"
MASKING = "mask_secrets"
ESCAPE = re.compile(r"(?:\\x[0-9a-f]{2})+|\\(?:[\\'nrt]|u[0-9a-f]{4}|U00(?:0[0-9a-f]|10)[0-9a-f]{4})")
OWN = ("event", "hook", "error", "hosts")
_UNMASKED: list[str] = []


def _whole(fd: int, data: memoryview) -> None:
    """data written to fd whole. A loop of its own, never in _write's with, whose back edge CPython 3.13 leaves outside
    the exception table: a raise there would leave the lock held (tests/unit/test_aw_back_edges.py)."""
    while data:
        data = data[os.write(fd, data) :]


def _character(found: re.Match[str]) -> str:
    """What an escape of repr's stands for: a string's characters, or a run of the bytes of UTF-8."""
    read = found[0].encode().decode("unicode_escape")
    try:
        return read.encode("latin-1").decode()
    except UnicodeError:
        return read


def _quotes(line: str) -> bool:
    """Whether line holds a registered secret in the form repr gives it, which mask_secrets() does not know: one found
    once its escapes are read that masking line as it is leaves, whole or in part."""
    read = ESCAPE.sub(_character, line)
    return read != line and mask_secrets(read) not in (read, ESCAPE.sub(_character, mask_secrets(line)))


def masked(text: str) -> str:
    """text as it may leave this process: each secret ansible-core registered in it, as a substring, MASK, and a line
    that quotes one in repr's form MASK whole, or the text where a secret of several lines is in it too; MASK alone
    where the masking fails, the error's type kept in _UNMASKED for the callback to say."""
    try:
        said = mask_secrets(text, mask_placeholder=MASK)
        quoting = [_quotes(line) for line in text.split("\n")]
        if not any(quoting):
            return said
        lines = said.split("\n")
        if len(lines) != len(quoting):
            return MASK
        return "\n".join(MASK if quotes else line for quotes, line in zip(quoting, lines, strict=True))
    except Exception as error:
        _UNMASKED.append(type(error).__name__)
        return MASK


def _bounded(text: str) -> str:
    """text whole where it is short enough; else its end, from the first line break inside the STRING_MOST characters
    it ends with, after a line that says how much was left out; else that line alone."""
    if len(text) <= STRING_MOST:
        return text
    tail = text[-STRING_MOST:]
    at = tail.find("\n")
    if at < 0:
        return f"({len(text)} characters left out: too long, with no line break to cut at)"
    return f"({len(text) - STRING_MOST + at + 1} characters left out)\n{tail[at + 1 :]}"


def _text(value: object) -> str:
    """Ansible's own words of an error or a warning as one string: a string as it is, bytes decoded, anything else as
    JSON. Never a value of a result's, which is written as the value it is (_written)."""
    if isinstance(value, str):
        return value
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return json.dumps(value, sort_keys=True, default=str)


def _key(key: object) -> str | bool | int | float | None:
    """A mapping's key as JSON keeps one: a string masked, a number, a truth value or None as it is, anything else its
    text, masked."""
    if isinstance(key, str):
        return masked(key)
    if key is None or isinstance(key, (bool, int, float)):
        return key
    return masked(str(key))


def _written(value: object) -> object:
    """value as JSON keeps it, with every string masked and bounded, at any depth: a mapping's keys masked, bytes
    decoded, a tuple or a set a list, and anything else JSON has no form for its text."""
    if isinstance(value, str):
        return _bounded(masked(value))
    if isinstance(value, bytes):
        return _bounded(masked(value.decode("utf-8", "replace")))
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, dict):
        return {_key(key): _written(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_written(item) for item in value]
    return _bounded(masked(str(value)))


def _error_text(summary: object) -> str | None:
    """An error summary's words: each message of its chain, and a traceback where Ansible kept one; None for none."""
    event = getattr(summary, "event", None)
    parts = []
    for _ in range(CHAIN_MOST):
        if event is None:
            break
        for name in ("msg", "formatted_traceback"):
            said = getattr(event, name, None)
            if said:
                parts.append(_text(said))
        chain = getattr(event, "chain", None)
        event = getattr(chain, "event", None) if chain is not None and getattr(chain, "follow", True) else None
    return "\n".join(parts) or None


def _role(task: Task) -> str | None:
    role = getattr(task, "_role", None)
    return role.get_name(include_role_fqcn=False) if role else None


def _about(task: Task) -> dict[str, object]:
    """A task's name, without its role's prefix, and its part: the role it is in, or None."""
    part = _role(task)
    name = task.get_name()
    assert isinstance(name, str)
    name = name.strip()
    if part and name.startswith(part + " : "):
        name = name[len(part) + 3 :]
    return {"task": name, "part": part}


def _by_condition(found: object) -> bool:
    """Whether a skipped result was a false condition's: Ansible's false_condition or its skip_reason for one, set
    only where a `when` was false; a loop's whole result where every item's was. A skip of check mode (a module that
    does not support it, a command it would have run) is none."""
    if not isinstance(found, dict):
        return False
    if found.get("false_condition") is not None or found.get("skip_reason") == "Conditional result was False":
        return True
    items = found.get("results")
    return isinstance(items, list) and bool(items) and all(_by_condition(each) for each in items)


def _censored(result: CallbackTaskResult) -> bool:
    """Whether Ansible censored result for no_log: its task's own, or its item's."""
    found = result.result
    return bool(result.task.no_log) or "censored" in found or bool(found.get("_ansible_no_log"))


def _hook[**P](
    method: Callable[Concatenate[CallbackModule, P], None],
) -> Callable[Concatenate[CallbackModule, P], None]:
    """A hook whose fault is written as an event, never raised into Ansible, which would only warn."""

    @functools.wraps(method)
    def hook(self: CallbackModule, *args: P.args, **kwargs: P.kwargs) -> None:
        try:
            method(self, *args, **kwargs)
        except Exception as error:
            self._write({"event": "fault", "hook": method.__name__, "error": type(error).__name__})

    return hook


class CallbackModule(CallbackBase):
    CALLBACK_VERSION = 2.0
    CALLBACK_TYPE = "stdout"
    CALLBACK_NAME = "aw_events"
    # Never one of the extra callbacks Ansible loads from a plugin folder by itself: the stdout one alone.
    CALLBACK_NEEDS_ENABLED = True

    def __init__(self, display: Display | None = None, options: dict[str, object] | None = None) -> None:
        super().__init__(display=display, options=options)
        given = os.environ.get(VARIABLE, "")
        if not given.isdigit():
            raise RuntimeError(f"{VARIABLE} names no descriptor: the events pipe is the run's, handed over by layer 1")
        self._fd: int | None = int(given)
        os.fstat(self._fd)
        os.set_inheritable(self._fd, False)
        self._lock = threading.Lock()
        self._diff = bool(context.CLIARGS.get("diff", False))
        self._unmasked_said = False
        self._stopped = False

    # ---------------------------------------------------------------- the pipe ----

    def _write(self, event: Mapping[str, object]) -> None:
        # What Ansible handed over masked, this module's own words (OWN) as they are.
        written = {field: value if field in OWN else _written(value) for field, value in event.items()}
        line = json.dumps(written, ensure_ascii=True, separators=(",", ":"), default=str) + "\n"
        with self._lock:
            self._held()
            if self._fd is None:
                return
            if _UNMASKED and not self._unmasked_said:
                self._unmasked_said = True
                said = {"event": "fault", "hook": MASKING, "error": _UNMASKED[0]}
                line = json.dumps(said, ensure_ascii=True, separators=(",", ":")) + "\n" + line
            try:
                _whole(self._fd, memoryview(line.encode("ascii")))
            except OSError as error:
                self._stop(error)

    def _stop(self, error: OSError) -> None:
        """The writing and the play ended, once: KeyboardInterrupt in the main thread, now or at its next hook."""
        self._fd = None
        self._stopped = True
        if not isinstance(error, BrokenPipeError):
            self._display.warning(f"the events pipe could not be written ({error.strerror}): the play ends")
        self._held()

    def _held(self) -> None:
        """Once stopped, KeyboardInterrupt in the main thread, which starts every task; nothing in another."""
        # §16.10
        if self._stopped and threading.current_thread() is threading.main_thread():
            raise KeyboardInterrupt

    # ---------------------------------------------------------------- what a result says ----

    def _result(
        self, kind: str, result: CallbackTaskResult, item: bool = False, ignored: object = None
    ) -> dict[str, object]:
        found = result.result
        event = {"event": kind, **_about(result.task)}
        censored = _censored(result)
        if item:
            event["item"] = None if censored else self._get_item_label(found)
        if ignored is not None:
            event["ignored"] = bool(ignored)
        if kind == "skipped":
            # A yes or no alone, never the condition's words; said of a censored result too.
            event["condition"] = _by_condition(found)
        if censored:
            event["censored"] = True
            return event
        if found.get("msg") not in (None, ""):
            event["msg"] = found["msg"]
        if kind in ("failed", "unreachable") or self._display.verbosity > 0:
            for key, other in (("stdout", "module_stdout"), ("stderr", "module_stderr")):
                value = found.get(key) or found.get(other)
                if value:
                    event[key] = value
            if isinstance(found.get("rc"), int) and not isinstance(found.get("rc"), bool):
                event["rc"] = found["rc"]
            exception = _error_text(result.exception) if result.exception is not None else None
            if exception:
                event["exception"] = exception
        warnings = [_text(getattr(each.event, "msg", "")) for each in list(result.warnings)[:WARNINGS_MOST]]
        if [each for each in warnings if each]:
            event["warnings"] = [each for each in warnings if each]
        return event

    def _outcome(self, result: CallbackTaskResult, item: bool = False) -> dict[str, object]:
        return self._result("changed" if result.result.get("changed", False) else "ok", result, item)

    # ---------------------------------------------------------------- the hooks ----

    @override
    @_hook
    def v2_playbook_on_play_start(self, play: Play) -> None:
        name = play.get_name()
        assert isinstance(name, str)
        self._write({"event": "play", "name": name.strip()})

    @override
    @_hook
    def v2_playbook_on_task_start(self, task: Task, is_conditional: bool) -> None:
        self._write({"event": "task", **_about(task), "handler": False})

    @override
    @_hook
    def v2_playbook_on_handler_task_start(self, task: Task) -> None:
        self._write({"event": "task", **_about(task), "handler": True})

    @override
    def v2_runner_on_start(self, host: Host, task: Task) -> None:
        self._held()

    @override
    @_hook
    def v2_runner_on_ok(self, result: CallbackTaskResult) -> None:
        self._write(self._outcome(result))

    @override
    @_hook
    def v2_runner_on_failed(self, result: CallbackTaskResult, ignore_errors: bool = False) -> None:
        self._write(self._result("failed", result, ignored=ignore_errors))

    @override
    @_hook
    def v2_runner_on_skipped(self, result: CallbackTaskResult) -> None:
        self._write(self._result("skipped", result))

    @override
    @_hook
    def v2_runner_on_unreachable(self, result: CallbackTaskResult) -> None:
        self._write(self._result("unreachable", result))

    @override
    @_hook
    def v2_runner_item_on_ok(self, result: CallbackTaskResult) -> None:
        self._write(self._outcome(result, item=True))

    @override
    @_hook
    def v2_runner_item_on_failed(self, result: CallbackTaskResult) -> None:
        self._write(self._result("failed", result, item=True))

    @override
    @_hook
    def v2_runner_item_on_skipped(self, result: CallbackTaskResult) -> None:
        self._write(self._result("skipped", result, item=True))

    @override
    @_hook
    def v2_runner_retry(self, result: CallbackTaskResult) -> None:
        found = result.result
        event = {"event": "retry", **_about(result.task)}
        for key in ("attempts", "retries"):
            if isinstance(found.get(key), int) and not isinstance(found.get(key), bool):
                event[key] = found[key]
        if _censored(result):
            event["censored"] = True
        elif found.get("msg") not in (None, ""):
            event["msg"] = found["msg"]
        self._write(event)

    @override
    @_hook
    def v2_on_file_diff(self, result: CallbackTaskResult) -> None:
        # Only a run given --diff, and never a task Ansible censored: a diff is a file's text as the machine holds it.
        if not self._diff or _censored(result):
            return
        found = result.result
        looped = found.get("results") if isinstance(found.get("results"), list) else None
        for each in looped if looped is not None else [found]:
            if not isinstance(each, dict) or each.get("censored") or each.get("_ansible_no_log"):
                continue
            if each.get("diff") and each.get("changed", False):
                said = self._get_diff(each["diff"])
                if said:
                    self._write({"event": "diff", **_about(result.task), "diff": said})

    @override
    @_hook
    def v2_playbook_on_stats(self, stats: AggregateStats) -> None:
        hosts = {}
        for host in sorted(stats.processed):
            hosts[_key(host)] = {key: int(value) for key, value in stats.summarize(host).items()}
        self._write({"event": "stats", "hosts": hosts})
