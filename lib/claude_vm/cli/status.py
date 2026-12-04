"""aw status's entry (docs/architecture/engine.md §16.3): today's status engine, lib/claude_vm/status/engine.py, run in
this process with the settings cli/status_inputs.py works out from the fleet's files, in place of the ones today's
status/settings.py asks Ansible for or keeps.

`main` is the handler words.py's row of status names: the VMs named, the
host, the sections and --json, and the run's --set words as the top layer of the settings. A refusal is said before the
engine starts, so nothing is drawn or sent first, and exits 1 as the parser's does (EXITS' refused, as today); then the
engine reads and draws as tools/status does, and its exit status is the run's. apt's answers for a VM are kept in the
host's folder of the fleet's state (fleet/paths.py's status_cache), as tools/status keeps them in its --cache; nothing
else is kept.

The engine reads the fleet through cli/status_pool.py's reader, the pool's members and their records, where
tools/status reads a tag, and every line it says names aw (the engine's program). The run reads the host status_inputs
picks: reading every host at once, a child each as tools/status does, is a card's of its own (G16's Notes).

Of today's status it takes one name, run, never the module whole (tests/unit/test_aw_vendor_trust.py's CONTEXTS).
"""

from __future__ import annotations

import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from claude_vm.cli import status_inputs, status_pool
from claude_vm.fleet import paths
from claude_vm.schema.words import EXITS
from claude_vm.status.engine import run as read

# The program's root, where fleet/paths.py works out the fleet's home from: a checkout or an installed release.
PROGRAM_ROOT = Path(__file__).resolve().parents[3]


def main(
    run: Any,
    *,
    names: Sequence[str] = (),
    default_vm: bool = False,
    host: str | None = None,
    only: str | None = None,
    json: bool = False,
) -> int:
    """aw status: the report, on screen or as JSON with --json; its exit status (STATUS_EXITS, or EXITS'
    refused). names are the VMs named, under the field status's row of words.py gives them (cli/habits.py puts them
    there); with none it reads every VM the fleet made, which is what default_vm false says for it."""
    environ = os.environ
    opts = status_inputs.Opts(
        names=",".join(names or ()),
        only=only or "",
        json=json is True,
        set=tuple(str(word) for word in getattr(run, "set", ())),
    )
    try:
        home = paths.home(PROGRAM_ROOT, environ)
        config = status_inputs.load(home, host, opts, environ=environ, noted=_noted)
    except status_inputs.Refused as refused:
        for note in refused.notes:
            _noted(note)
        return _refused(refused.sentence)
    except paths.Refused as error:
        return _refused(str(error))
    hop, given = config["hop"], config.pop("pool")
    assert isinstance(hop, dict) and isinstance(given, dict)
    kept = paths.status_cache(home) / hop["name"]
    opts = status_inputs.Opts(names=opts.names, only=opts.only, json=opts.json, cache=str(kept))
    reader = status_pool.Pool(given)
    with reader.client:
        return read(opts, loader=lambda _opts, _say=None: config, reader=reader, program=status_inputs.PROGRAM)


def _noted(note: Any) -> None:
    print(f"{note.level}: {note.text}", file=sys.stderr)


def _refused(sentence: str) -> int:
    print(f"error: {sentence.removeprefix('error: ')}", file=sys.stderr)
    return EXITS["refused"]
