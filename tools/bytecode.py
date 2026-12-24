"""tools/bytecode.py <folder>: every module under folder compiled, by the Python that runs this, to the bytecode that
Python reads at import (docs/architecture/toolchain.md, §13), printing nothing; where one does not compile, one line on
standard error that names it, and exit 1. aw install and just install run it with the environment's own Python, over
the checkout's lib/claude_vm; an installed program gives its text to a release's Python, over the release's (-c, §16.3).
"""

from __future__ import annotations

import py_compile
import sys
from pathlib import Path


def failed(folder: Path) -> str | None:
    """None where every module under folder compiled, its .pyc written beside it; else the line that names the first
    that did not, and why."""
    for path in sorted(folder.rglob("*.py")):
        try:
            py_compile.compile(str(path), doraise=True, invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP)
        except py_compile.PyCompileError as error:
            return f"error: {path} does not compile: {error.exc_type_name}: {error.exc_value}"
        except OSError as error:
            return f"error: {path} was not compiled: {error}"
    return None


if __name__ == "__main__":
    said = failed(Path(sys.argv[1]))
    if said is not None:
        sys.exit(said)
