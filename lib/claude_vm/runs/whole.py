"""What the run's thread does whole: a lock taken and given back with no end at once raised in between, the ladder's
raise (runs/attached.py) kept till the outermost hold ends and raised there (§16.8)."""

from __future__ import annotations

import threading
from types import TracebackType

_MAIN = threading.main_thread().ident


class Whole:
    """The hold, entered as `with HOLD:`, nested as deep as wanted: in the main thread, the only one a signal's handler
    runs in, an end at once handed to `end_at_once` meanwhile is kept and raised as the outermost hold ends, once what
    it holds is let go; in any other thread it holds nothing, since nothing is raised there."""

    def __init__(self) -> None:
        self.depth = 0
        self.kept: BaseException | None = None

    def __enter__(self) -> None:
        if threading.get_ident() == _MAIN:
            self.depth += 1

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        if threading.get_ident() != _MAIN:
            return
        self.depth -= 1
        if self.depth:
            return
        kept, self.kept = self.kept, None
        if kept is not None:
            raise kept

    def end_at_once(self, error: BaseException) -> None:
        """error raised now, or kept for the outermost hold's end where the run's thread is inside one (the first kept
        is raised): what a signal's handler calls in place of `raise error`."""
        if self.depth:
            if self.kept is None:
                self.kept = error
            return
        raise error


HOLD = Whole()
