"""What a module of playbooks/library asks of Ansible's AnsibleModule, for the helper's verbs that run one by its own
main (§16.10): params, from what the verb was asked; run_command; warn; and exit_json and fail_json, each one JSON
document on standard output, then the verb's end, exit 0 or 1. Python 3.10 and the standard library alone.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any

ASKED: dict[str, object] = {}


def _expanded(value: object) -> object:
    return os.path.expanduser(os.path.expandvars(value)) if isinstance(value, str) else value


class AnsibleModule:
    """params from ASKED, each at its argument_spec's default where not asked, a path expanded as Ansible's type path
    is; fail_json where ASKED holds a name the spec lacks, lacks a required one, or holds two exclusive ones."""

    def __init__(
        self,
        argument_spec: Mapping[str, Mapping[str, object]],
        supports_check_mode: bool = False,
        mutually_exclusive: Sequence[Sequence[str]] = (),
    ) -> None:
        self.check_mode = False
        self.warnings: list[str] = []
        unknown = sorted(set(ASKED) - set(argument_spec))
        if unknown:
            self.fail_json(msg=f"Unsupported parameters: {', '.join(unknown)}")
        self.params: dict[str, object] = {}
        for name, spec in argument_spec.items():
            if spec.get("required") and name not in ASKED:
                self.fail_json(msg=f"missing required arguments: {name}")
            value = ASKED.get(name, spec.get("default"))
            if spec.get("type") == "path":
                value = _expanded(value)
            elif spec.get("elements") == "path" and isinstance(value, list):
                value = [_expanded(each) for each in value]
            self.params[name] = value
        for group in mutually_exclusive:
            if len([name for name in group if name in ASKED]) > 1:
                self.fail_json(msg=f"parameters are mutually exclusive: {'|'.join(group)}")

    def run_command(
        self,
        args: Iterable[str],
        environ_update: Mapping[str, str] | None = None,
        expand_user_and_vars: bool = False,
        encoding: str | None = "utf-8",
        data: str | bytes | None = None,
        binary_data: bool = False,
    ) -> tuple[int, Any, Any]:
        """args run, no shell: (status, its output, what it said), bytes where encoding is None. data, where given, is
        its standard input, a newline after it unless binary_data, as Ansible's run_command gives it; else none."""
        import subprocess

        given: dict[str, Any] = {"stdin": subprocess.DEVNULL}
        if data:
            raw = data.encode() if isinstance(data, str) else data
            sent = raw if binary_data else raw + b"\n"
            given = {"input": sent if encoding is None else sent.decode(errors="replace")}
        try:
            done = subprocess.run(
                list(args),
                capture_output=True,
                text=encoding is not None,
                errors="replace" if encoding is not None else None,
                env={**os.environ, **(environ_update or {})},
                check=False,
                **given,
            )
        except OSError as error:
            self.fail_json(msg=str(error), rc=error.errno)
        return done.returncode, done.stdout, done.stderr

    def warn(self, text: object) -> None:
        self.warnings.append(str(text))

    def _end(self, document: Mapping[str, object], status: int):
        sys.stdout.write(json.dumps({**document, "warnings": self.warnings}) + "\n")
        sys.stdout.flush()
        raise SystemExit(status)

    def exit_json(self, **result: object):
        self._end(result, 0)

    def fail_json(self, msg: object = "", **result: object):
        self._end({**result, "failed": True, "msg": str(msg)}, 1)


def _raised_at(error: BaseException, own: str) -> dict[str, object]:
    """{module, line} of the last frame error passed through in own's module or in ansible.module_utils, the sources
    the script packs for a module's verb; {} where none."""
    found: dict[str, object] = {}
    trace = error.__traceback__
    while trace is not None:
        name = trace.tb_frame.f_globals.get("__name__")
        if isinstance(name, str) and (name == own or name.startswith("ansible.module_utils.")):
            found = {"module": name, "line": trace.tb_lineno}
        trace = trace.tb_next
    return found


def run(main: Callable[[], object], asked: Mapping[str, object]) -> None:
    """main, a module's own, run with asked as its parameters; an exception it raises one document that names the
    exception's type, and the module and line it was raised from (_raised_at), never its text, then exit 1."""
    ASKED.clear()
    ASKED.update(asked)
    try:
        main()
    except Exception as error:
        where = _raised_at(error, getattr(main, "__module__", ""))
        document: dict[str, object] = {"failed": True, "error": type(error).__name__, **where, "warnings": []}
        sys.stdout.write(json.dumps(document) + "\n")
        sys.stdout.flush()
        raise SystemExit(1) from None
