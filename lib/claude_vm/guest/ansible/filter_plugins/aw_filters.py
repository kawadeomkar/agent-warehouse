"""The filters layer 1's child may call, and no other: plain_text, of lib/claude_vm/text.py, and sshd_match_spec, of
lib/claude_vm/checks.py, the two the system play's roles call (docs/architecture/engine/10-guest.md §16.10).

The configuration layer 1 generates names this folder (lib/claude_vm/guest/layer1.py's FILTERS), as ansible.cfg does
for a developer's run and the roles' scenarios; tests/unit/test_aw_filter_scan.py holds FILTERS to the filters the
tracked YAML calls. Neither filter reads a file, runs a program or opens a connection: each makes a value of the one it
is given.

An adapter: it puts its own checkout's lib/ first on sys.path and imports the core only when a filter is called
(docs/architecture/custom-code.md §7.10).
"""

import sys
from collections.abc import Callable
from pathlib import Path

_LIB = str(Path(__file__).resolve().parents[4])
if _LIB not in sys.path:
    sys.path.insert(0, _LIB)  # the controller's package first (docs/architecture/custom-code.md §7.10)

# Each core module, and the filters of it the roles call.
FILTERS = {"text": ("plain_text",), "checks": ("sshd_match_spec",)}


class FilterModule:
    def filters(self):
        import claude_vm

        found: dict[str, Callable[..., object]] = {}
        for module, names in FILTERS.items():
            found |= claude_vm.filters(_LIB, module, names)
        return found
