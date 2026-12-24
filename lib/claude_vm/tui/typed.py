"""A line typed at a terminal for a verb of the new engine that is no run - `aw vault`'s questions, `aw host
--remove`'s, `aw settings edit`'s and deploy's where no menu is drawn - read in the main thread with Python's own Ctrl-C
armed, so that a Ctrl-C whose handler is due as the wait begins raises within STEP, never once a line is typed. A
run's questions are runs/ask.py's, read on its loop (docs/architecture/engine/8-runs.md §16.8)."""

from __future__ import annotations

import os
from typing import IO

# §16.8
STEP = 0.05


def line(fd: int) -> bytes:
    """What is typed at the terminal fd up to its Enter, or up to the input's end, waited for STEP seconds at a time.
    It changes nothing of the process's and holds no descriptor of its own."""
    import select

    got = b""
    while not got.endswith(b"\n"):
        if select.select([fd], [], [], STEP)[0]:
            more = os.read(fd, 4096)
            if not more:
                break
            got += more
    return got


def read(stream: IO[str]) -> str:
    """One line read from stream, its Enter kept, as its readline gives it: through line where stream is a terminal by
    its own descriptor, else by its readline, which reads no line past the one it gives."""
    try:
        fd = stream.fileno()
    except (AttributeError, ValueError, OSError):
        return stream.readline()
    if not os.isatty(fd):
        return stream.readline()
    return line(fd).decode(getattr(stream, "encoding", None) or "utf-8", errors="replace")
