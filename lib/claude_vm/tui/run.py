"""A run drawn, from its model (claude_vm.run.model): every drawn recipe's.

Lines are drawn with screen.py and put on the screen by live_region.py, as `aw status`'s report is
(docs/architecture/custom-code.md §7.8); docs/guides/runs.md shows what a person sees, and §7.5 how this works.

What is drawn: the live frame (the stages, the running stage's steps, the running step's last tasks with a timer on
the one running, and a footer; a run of one stage drawn as its steps), a line as each step ends for output that is
not a terminal, and the summary at the end. Nothing here prints; the engine does.
"""

from __future__ import annotations

import time
from collections.abc import Collection, Hashable, Mapping, Sequence

from ..run import model
from . import screen
from .screen import MARKS

# A bar's cells, in a stage's or a step's row.
BAR = 20

# SLOWEST lists only tasks that took this long.
SLOW = 1.0

# How many failures a summary that lists them names before it counts the rest.
FAILURES_LISTED = 10


def _end_mark(part: model.Step | model.Stage) -> tuple[str, str]:
    """How a step or a stage ended, as its mark and style: failed, stopped by Ctrl-C, skipped, or done."""
    if part.failed():
        return MARKS["failed"]
    if any(task.outcome == "stopped" for task in part.tasks):
        return MARKS["stopped"]
    return MARKS["skipped" if part.skipped() else "done"]


class Run(model.Run):
    """A run's model, drawn: its frame, a line as each step ends, and the summary, from the model's state alone."""

    # --- where it is ------------------------------------------------------------------------------------------
    def running_stage(self):
        """The stage the run is in: the running task's."""
        if self.current is None or self.finished is not None:
            return None
        return self.current.stage

    def _shown(self):
        """The stages drawn: every one."""
        return list(self.stages.values())

    def _flat(self):
        """A run of one stage that has steps is drawn as its steps, with no row of its own - but never a part of a run
        in parts whose declaration has more stages, whose later parts draw them all."""
        if self.parts and len(self.recipe.stages) > 1:
            return False
        stages = self._shown()
        return len(stages) == 1 and any(key is not None for key in stages[0].steps)

    def _state(self, stage: model.Stage) -> str:
        """done, running, waiting, skipped or to come."""
        if not stage.reached:
            return "to come"
        if self.running_stage() == stage.key:
            current = self.current
            assert current is not None
            waiting = current.stage == stage.key and current.wait and current.end is None
            return "waiting" if waiting else "running"
        return "skipped" if stage.skipped() else "done"

    def _step_state(self, stage: model.Stage, step: model.Step) -> str:
        if not step.tasks:
            return "to come"
        current = self.current
        running = self.finished is None and current is not None and current.stage == stage.key
        if running and current is not None and current.step == step.key:
            return "waiting" if current.wait and current.end is None else "running"
        return "skipped" if step.skipped() else "done"

    def _changed_said(self, count: int) -> str:
        if not count:
            return ""
        return f"{count} would change" if self.check else f"{count} changed"

    def _clamped(self, key: Hashable, fraction: float) -> float:
        best = max(self.best.get(key, 0.0), fraction)
        self.best[key] = best
        return best

    # --- the live frame ---------------------------------------------------------------------------------------
    def frame(self, now: float, cols: int, rows: int, glyph: str, color: bool = True) -> list[str]:
        """The region's lines: each cut to cols - 1, and few enough for rows - 1 where folding can make them so."""
        limit = cols - 1
        counts = self.recipe.counts
        tiers = {"changed": cols >= 80, "counts": counts and cols >= 64, "bars": counts and cols >= 52}
        head = self._header(now, limit)
        body = self._stages(now, limit, glyph, tiers, fold=0)
        for fold in (1, 2, 3):
            if len(head) + len(body) + 2 <= rows - 1:
                break
            body = self._stages(now, limit, glyph, tiers, fold=fold)
        lines: list[screen.Line] = [*head, *body, [], self._footer(now, limit, glyph)]
        return [screen.render(screen.cut(line, limit), color) for line in lines]

    def _header(self, now: float, limit: int) -> list[screen.Line]:
        # The plan is printed whole above the region, as every report is: here it could only be cut.
        started = time.strftime("%H:%M", time.localtime(self.started_at))
        first = [("agent-warehouse", "b"), (f"  {self.title} · started {started}", "")]
        if self.check:
            first.append((" · a dry run: nothing is changed", "y"))
        return [first, []]

    def _whole(self, stage: model.Stage) -> int:
        """The tasks a stage will reach: an ended step's as it reached them, its own tasks' all of them."""
        if self._state(stage) in ("done", "skipped"):
            return stage.reached
        return sum(
            step.reached
            if key is not None and self._step_state(stage, step) in ("done", "skipped")
            else max(step.expected, step.reached)
            for key, step in stage.steps.items()
        )

    def _row(
        self,
        indent: int,
        glyph: str,
        label: str,
        label_width: int,
        step: model.Step | model.Stage,
        state: str,
        now: float,
        tiers: Mapping[str, object],
        info: Sequence[screen.Segment] = (),
        limit: int = 99,
        total: int | None = None,
    ) -> screen.Line:
        """One stage's or step's line. info: segments said after the counts."""
        mark, style = MARKS[state]
        if state == "to come":
            known = step.expected and not getattr(step, "planned", False)
            count = screen.plural(step.expected, "task") if known else ""
            said = label.ljust(label_width) + count if count else label
            return screen.cut([(" " * indent, ""), (f"{mark} ", style), (said, style)], limit)
        if step.failed():
            mark, style = MARKS["failed"]
        glyph = mark or glyph
        bold = "" if state in ("done", "skipped") else "b"
        weight = "d" if state == "skipped" else bold
        left = [(" " * indent, ""), (glyph + " ", style), (label.ljust(label_width), weight)]
        # A step that ended is whole, whatever it would have reached: a rescue that never ran is no task left.
        if total is None:
            total = step.reached if state in ("done", "skipped") else max(step.expected, step.reached)
        fraction = self._clamped((indent, label), step.reached / total if total else 1)
        if tiers["bars"]:
            left += screen.bar(fraction, BAR, "g" if state == "done" else "d" if state == "skipped" else style)
        if tiers["counts"]:
            left.append((f"  {step.reached:>3}/{total:<4}", ""))
        if tiers["changed"]:
            left.append((f" {self._changed_said(step.changed()):<15}", "y" if step.changed() else ""))
        if info:
            left += [(" ", ""), *info]
        seconds = step.seconds(now)
        tail = [(screen.duration(seconds), "")] if state in ("done", "skipped") else [(screen.clock(seconds), "")]
        return screen.right(left, tail, limit)

    def _window(
        self, tasks: Sequence[model.Task], now: float, glyph: str, limit: int, indent: int = 9
    ) -> list[screen.Line]:
        """The step's last tasks, newest at the bottom: the running one with a timer, a skipped one dim."""
        lines: list[screen.Line] = []
        shown = [task for task in tasks if not task.hidden][-self.recipe.window :]
        # Tasks running side by side - pytest's under xdist - are the window while they run, the longest running first.
        running = [task for task in tasks if task.parallel and task.end is None]
        if running and self.finished is None:
            shown = sorted(running, key=lambda task: task.start)[: self.recipe.window]
        width_ = min(limit, 88) - indent
        for task in shown:
            running = task.end is None and self.finished is None and (task is self.current or task.parallel)
            if running:
                mark, style = ("⏸", "y") if task.wait else (glyph, "c")
                if task.tries:
                    attempt, total, until = task.tries
                    tail = [(f"try {attempt} of {total} · up to {screen.clock(until - now)}", style)]
                else:
                    tail = [(screen.clock(task.seconds(now)), style)]
                name = [(task.name, "b"), *([(f"  {task.detail}", "d")] if task.detail else [])]
            elif task.outcome == "skipped":
                mark, style, name, tail = "–", "d", [(task.name, "d")], [("skipped", "d")]
            else:
                mark, style = {
                    "changed": ("●", "y"),
                    "failed": ("✗", "r"),
                    "unreachable": ("✗", "r"),
                    "rescued": ("↺", "d"),
                    "lost": ("↺", "d"),
                    "raised": ("↑", "d"),
                    "ignored": ("↺", "d"),
                    "included": ("↳", "d"),
                    "stopped": ("■", "y"),
                }.get(task.outcome, ("✓", "g"))
                dim = ("rescued", "lost", "raised", "ignored", "included", "stopped")
                name = [(task.name, "d" if task.outcome in dim else "")]
                tail = [(screen.duration(task.seconds(now)), "d")]
            room = width_ - 2 - screen.width(tail) - 2
            line = [(" " * indent, ""), (mark + " ", style), *screen.cut(name, room)]
            lines.append(screen.right(line, tail, indent + width_))
        return lines

    def _waiting_line(self, indent: int, label: str | None, now: float, limit: int) -> screen.Line:
        task = self.current
        assert task is not None
        since, seconds = task.wait
        step = f"{task.step}: " if task.step else ""
        waited = screen.clock(now - task.start)
        said = f"{step}waiting for you in the browser · {', '.join(task.hosts) or ''} · {waited}"
        if seconds:
            said += f" of up to {screen.clock(seconds + (since - task.start))}"
        head = [(" " * indent, ""), ("⏸ ", "y")]
        if label is not None:
            head.append((label.ljust(13), "b"))
        return screen.cut([*head, (said, "y")], limit)

    def _stages(self, now: float, limit: int, glyph: str, tiers: Mapping[str, object], fold: int) -> list[screen.Line]:
        lines: list[screen.Line] = []
        pending: list[str] = []
        stages = self._shown()
        flat = self._flat()
        for stage in stages:
            state = self._state(stage)
            if not flat:
                if state == "to come" and fold >= 2:
                    pending.append(stage.key)
                    continue
                if state == "waiting":
                    lines.append(self._waiting_line(1, stage.key, now, limit))
                else:
                    info: list[screen.Segment] = []
                    if state == "done" and not stage.changed() and not stage.failed():
                        info = [("no changes", "d")]
                    total = self._whole(stage)
                    lines.append(self._row(1, glyph, stage.key, 13, stage, state, now, tiers, info, limit, total))
                if state not in ("running", "waiting"):
                    continue
            lines += self._steps(stage, now, limit, glyph, tiers, fold, flat)
        if pending:
            lines.append(screen.cut([(" ", ""), ("○ ", "d"), (f"then {', '.join(pending)}", "d")], limit))
        return lines

    def _steps(
        self,
        stage: model.Stage,
        now: float,
        limit: int,
        glyph: str,
        tiers: Mapping[str, object],
        fold: int,
        flat: bool,
    ) -> list[screen.Line]:
        """A stage's steps: under its row, or as the rows of a run of one stage."""
        lines: list[screen.Line] = []
        indent, window = (1, 5) if flat else (5, 9)
        own = stage.steps.get(None)
        running_step = self.current.step if self.current is not None and self.current.stage == stage.key else ""
        if running_step is None and own is not None and self._state(stage) in ("running", "waiting"):
            if flat and self._state(stage) == "waiting":
                lines.append(self._waiting_line(1, None, now, limit))
            lines += self._window(own.tasks, now, glyph, limit, window)
        later: list[str] = []
        for key, step in stage.steps.items():
            if key is None:
                continue
            step_state = self._step_state(stage, step)
            if step_state == "to come" and fold >= 1:
                later.append(key)
                continue
            if flat and step_state == "waiting":
                lines.append(self._waiting_line(1, None, now, limit))
            else:
                lines.append(self._row(indent, glyph, key, 18, step, step_state, now, tiers, (), limit))
            if step_state in ("running", "waiting"):
                shown = 1 if fold >= 3 else self.recipe.window
                lines += self._window(step.tasks, now, glyph, limit, window)[-shown:]
        if later:
            lines.append(screen.cut([(" " * indent, ""), ("○ ", "d"), (f"then {', '.join(later)}", "d")], limit))
        return lines

    def _footer(self, now: float, limit: int, glyph: str) -> screen.Line:
        waiting = self.waiting_for_you()
        stages = self._shown()
        running = self.running_stage()
        where = ""
        if self._flat() and self.current is not None and running == stages[0].key:
            steps = [key for key in stages[0].steps if key is not None]
            if self.current.step in steps:
                where = f"{self.recipe.noun} {steps.index(self.current.step) + 1} of {len(steps)}"
        else:
            keys = [stage.key for stage in stages]
            where = f"stage {keys.index(running) + 1} of {len(keys)}" if running in keys else ""
        runs = [("⏸ " if waiting else glyph + " ", "y" if waiting else "c"), (screen.clock(now - self.begun), "b")]
        if where:
            runs.append((f" · {where}", "d"))
        if waiting:
            runs.append((" · waiting for you", "y"))
        if self.log:
            runs.append((f" · {self.log}", "d"))
        return screen.cut(runs, limit)

    def title_text(self, now: float) -> str:
        """The terminal's title: the run, and where it is; its percentage never falls."""
        if self.finished is not None:
            ended = "stopped" if self.stopped else "failed" if self.failed else "done"
            return f"{self.title} · {ended}"
        if self.waiting_for_you():
            return f"{self.title} · waiting for you"
        stage = self.running_stage()
        if stage is None:
            return self.title
        stages = self.stages.values()
        where = stage
        if self._flat() and self.current is not None and self.current.step is not None:
            where = self.current.step
        # A stage a run in parts has listed and not begun has no size yet - just test's unit, its tests uncounted - and
        # a percentage that could not fall would read whole by its first stage's end: none before each has begun.
        if any(listed.planned and not listed.tasks for listed in stages):
            return f"{self.title} · {where}"
        expected = sum(self._whole(s) for s in stages)
        reached = sum(s.reached for s in stages)
        percent = round(100 * self._clamped("title", reached / expected if expected else 0))
        return f"{self.title} · {where} {percent}%"

    # --- output that is not a terminal --------------------------------------------------------------------------
    def ended_lines(self, now: float, final: bool = False) -> list[str]:
        """A line for each step and stage that has ended since the last call, for output that is not a terminal;
        final, at a part's end, its running step and stage too."""
        if final:
            current, self.current = self.current, None
            try:
                return self.ended_lines(now)
            finally:
                self.current = current
        out: list[str] = []
        for stage in self.stages.values():
            if not stage.reached:
                continue
            # A stage that is one step, a sign-in, is said once: by its step's name.
            only = list(stage.steps) if len(stage.steps) == 1 and None not in stage.steps else []
            for key, step in stage.steps.items():
                if key is None or only or (stage.key, key) in self.said:
                    continue
                if self._step_state(stage, step) not in ("done", "skipped"):
                    continue
                self.said.add((stage.key, key))
                out.append(self._ended(f"{stage.key} / {key}", step, now))
            # A run of one stage is said by its steps alone.
            if stage.key not in self.said and self._state(stage) in ("done", "skipped") and not self._flat():
                self.said.add(stage.key)
                out.append(self._ended(f"{stage.key} / {only[0]}" if only else stage.key, stage, now))
        return out

    def _ended(self, label: str, step: model.Step | model.Stage, now: float) -> str:
        mark, _ = _end_mark(step)
        said = [screen.plural(step.reached, "task")]
        if step.changed():
            said.append(self._changed_said(step.changed()))
        if step.failed():
            said.append(f"{step.failed()} failed")
        if step.skipped():
            said.append("skipped")
        return f"{mark} {label.ljust(28)} {' · '.join(said):<36} {screen.duration(step.seconds(now))}"

    # --- the summary ------------------------------------------------------------------------------------------
    def _head(self, now: float, failed_hosts: Collection[str]) -> screen.Line:
        """The summary's first line: done; stopped, and where; or failed, and where."""
        total = now - self.begun
        minutes, seconds = divmod(round(total), 60)
        took = f"{minutes} min {seconds} s" if minutes else f"{seconds} s"
        # The clock it ended at, last: what a head too long for the width loses first (screen.cut_head).
        tail = (f" · {time.strftime('%H:%M', time.localtime(self.started_at + total))}", "")
        if self.stopped:
            # Where the run was: the step, or the stage, of the last task it started.
            last = self.order[-1] if self.order else None
            where = f" at {last.step or last.stage}" if last is not None else ""
            said, style = f"stopped after {took}{where}", "y"
        elif not failed_hosts and not self.failed:
            said, style = f"done in {took}", ""
        else:
            where = f" at {self.first_failure}" if self.first_failure else ""
            said, style = f"failed after {took}{where}", "r"
        return [("agent-warehouse", "b"), (f"  {self.title} · {said}", style), tail]

    def summary(
        self,
        now: float,
        cols: int,
        color: bool = True,
        failed_hosts: Collection[str] = (),
    ) -> list[str]:
        limit = cols - 1
        lines: list[screen.Line] = [self._head(now, failed_hosts), []]
        flat = self._flat()
        columns = self.recipe.columns
        heads = [("TIME", 6, "time"), ("TASKS", 9, "tasks")]
        title = f"{self.recipe.noun}s".upper() if flat else "STAGES"
        if flat:
            stage = self._shown()[0]
            rows = [(key, step) for key, step in stage.steps.items() if key is not None and step.tasks]
            # The stage's own tasks, a row only when they did something: aw code's skips aw deploy's fleet.
            own = stage.steps.get(None)
            if own is not None and own.tasks and not own.skipped():
                rows.insert(0, (stage.key, own))
        else:
            stage = None
            rows = [(stage_.key, stage_) for stage_ in self._shown() if stage_.tasks]
        # Each name whole, up to a step's width in the frame: aw code's "read the sessions".
        label = min(18, max([11, *(len(str(key)) for key, _ in rows)]))
        said_head = f"{title:<{label + 3}}"
        said_head += "".join(f"{name:>{width}}" for name, width, key in heads if key in columns)
        if "changed" in columns:
            said_head += f"  {'WOULD CHANGE' if self.check else 'CHANGED'}"
        lines.append([(said_head, "h")])
        for key, part in rows:
            mark, style = _end_mark(part)
            head = [(" ", ""), (mark + " ", style), (str(key)[:label].ljust(label), "b")]
            counts = f"{screen.duration(part.seconds(now)):>6}" if "time" in columns else ""
            counts += f"{part.reached:>9}" if "tasks" in columns else ""
            counts += f"{(part.changed() or '—'):>9}   " if "changed" in columns else "    "
            head.append((counts, ""))
            parts: list[str] = []
            if not flat:
                for step_key, step in part.steps.items():
                    if step_key is None or not step.tasks:
                        continue
                    piece = f"{step_key} {screen.duration(step.seconds(now))}"
                    if step.waited(now):
                        piece += f" ({screen.duration(step.waited(now))} yours)"
                    parts.append(piece)
            elif part.waited(now):
                parts.append(f"({screen.duration(part.waited(now))} yours)")
            lines += screen.flow(head, parts, limit)
        # A run that failed or stopped part way says what it never reached: the steps, or the stages, still to come.
        if self.failed or failed_hosts:
            if flat:
                assert stage is not None
                never = [key for key, step in stage.steps.items() if key is not None and not step.tasks]
            else:
                never = [stage_.key for stage_ in self._shown() if not stage_.tasks]
            if never:
                lines += screen.flow([(" not run  ", "d")], never, limit, style="d")
        # What failed, by name, where the declaration lists them: just test's tests, which scroll away above.
        failures = [task for task in self.order if task.outcome in ("failed", "unreachable")]
        if self.recipe.failures and failures:
            lines += [[], [("FAILED", "h")]]
            for task in failures[:FAILURES_LISTED]:
                lines.append(screen.cut([(" ✗ ", "r"), (f"{task.step or task.stage}  ", "d"), (task.name, "")], limit))
            if len(failures) > FAILURES_LISTED:
                lines.append([(f" and {len(failures) - FAILURES_LISTED} more", "d")])
        slowest = sorted(
            (task for task in self.order if not task.waited(now) and task.seconds(now) >= SLOW),
            key=lambda task: task.seconds(now),
            reverse=True,
        )
        # A task of one name run more than once is listed once, by its slowest run.
        slowest = sorted(
            {task.name: task for task in reversed(slowest)}.values(), key=lambda task: task.seconds(now), reverse=True
        )
        if slowest:
            lines.append([])
            parts = [f"{task.name} {screen.duration(task.seconds(now))}" for task in slowest[:5]]
            lines += screen.flow([("SLOWEST", "h"), ("  ", "")], parts, limit)
        lines.append([])
        changed = sum(task.outcome == "changed" for task in self.order)
        failed = sum(task.outcome in ("failed", "unreachable", "raised") for task in self.order)
        yours = sum(task.waited(now) for task in self.order) + self.prompted
        failed_said = f"{failed} failed"
        totals = [
            # A run whose steps are commands counts them as its checks, and says nothing of changes it never makes.
            screen.plural(
                len(self.order) if self.recipe.counts else len(self._ran_steps()),
                "task" if self.recipe.counts else self.recipe.noun,
            ),
            *([self._changed_said(changed) or "nothing changed"] if "changed" in self.recipe.columns else []),
            failed_said,
        ]
        if yours:
            totals.append(f"{screen.duration(yours)} of it yours")
        if self.log:
            totals.append(f"log {self.log}")
        lines += screen.flow([], totals, limit, style="d")
        return [
            screen.render(screen.cut_head(line, limit) if index == 0 else screen.cut(line, limit), color)
            for index, line in enumerate(lines)
        ]
