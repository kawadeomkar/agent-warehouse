"""A run as a person reads it: its stages, steps and tasks, from the parts it will run and their events, every drawn
recipe's.

The model reads and draws nothing. A run in parts (claude_vm.run.parts) feeds it its parts and their events, with
the time passed in, and claude_vm.tui.run draws it, so every frame is a unit test (tests/unit/test_run_view.py);
docs/architecture/custom-code.md §7.5 says how this works, §7.10 where it lives.

What a run is made of is its recipe's declaration in lib/claude_vm/run/recipes.py, which the title's first word
names; nothing here names a command. Each part is begun in its stage's step - one of lint's checks, a Molecule
scenario - or as the stage's own tasks (step None), and every task it makes is that step's.

How far a step is: the tasks it has reached, skipped ones included, of the tasks it will reach - those its reader
expects (pytest's collected tests) and any it reaches beyond them. A step a run in parts has only listed counts as one
task until a part reaches it. A step that has ended is whole. No bar and no percentage ever falls.
"""

from __future__ import annotations

import time
from collections import OrderedDict

from ..text import one_line as _one_line
from . import recipes

RANK = {
    "skipped": 0,
    "included": 1,
    "ok": 2,
    "changed": 3,
    "ignored": 4,
    "rescued": 4,
    "lost": 4,
    "raised": 5,
    "stopped": 4,
    "failed": 5,
    "unreachable": 5,
}

# A task tagged as a wait for a person (attention_browser) is one once it has run this long: a skipped one ends first.
WAIT_AFTER = 2.0

# The state a run in parts keeps between its parts: a part never takes over one of another version.
STATE_VERSION = 2


# --- the run ---------------------------------------------------------------------------------------------------
def one_line(text):
    """text as one line of plain text, whole: a note is cut where it is drawn, not where it is kept."""
    return _one_line(text, None)


class Task:
    def __init__(self, key, name, stage, step, start, role=None, waits=False, hidden=False):
        self.key, self.name, self.stage, self.step, self.start = key, name, stage, step, start
        self.role = role
        self.waits = waits  # tagged as a wait for a person: one once it has run WAIT_AFTER seconds
        self.hidden = hidden  # counted, never in a window: an include_role's check of its arguments
        self.end = None
        self.hosts = OrderedDict()  # host: [start, end, outcome]
        self.outcome = ""
        self.wait = None  # (since, seconds it may take), while the task waits for a person
        self.tries = None  # (this try, of how many, the deadline): a task tried again that is no wait for a person
        self.batch = 0  # the part it started in
        self.prompted = 0.0  # seconds a prompt of this task had the person's attention
        self.prompting = None  # since when a prompt of this task has been up
        self.detail = ""  # a command's last line, said dim after its name while it runs
        self.parallel = False  # one of several running at once - pytest's tests under xdist: never closed by another

    def host_start(self, host, now):
        if host not in self.hosts:
            self.hosts[host] = [now, None, ""]

    def host_end(self, host, outcome, now):
        entry = self.hosts.setdefault(host, [self.start, None, ""])
        entry[1], entry[2] = now, outcome
        if RANK.get(outcome, 0) >= RANK.get(self.outcome, -1):
            self.outcome = outcome
        if all(end is not None for _, end, _ in self.hosts.values()):
            self.end = now

    def close(self, now):
        if self.end is None:
            self.end = now

    def seconds(self, now):
        return (self.end if self.end is not None else now) - self.start

    def waited(self, now):
        """The person's time: all of a wait for them, and a prompt's."""
        if self.wait:
            return self.seconds(now)
        return self.prompted + ((now - self.prompting) if self.prompting is not None else 0.0)


class Step:
    """A stage's step - one of lint's checks, a scenario, or the stage's own tasks (key None) - and how far it is."""

    def __init__(self, key):
        self.key = key
        self.budget = 0
        self.included = 0
        self.extra = 0
        self.tasks = []
        self.planned = False  # listed by a run in parts before any part reached it: how many tasks it has is unknown

    def reach(self, task):
        if self.budget > 0:
            self.budget -= 1
        else:
            self.extra += 1
        self.tasks.append(task)

    @property
    def expected(self):
        # A step a run in parts has only listed is one task, and stays one before a part reaches it.
        listed = 1 if self.planned and not self.tasks else 0
        return max(self.included + self.extra, len(self.tasks), listed)

    @property
    def reached(self):
        return len(self.tasks)

    def start(self):
        return self.tasks[0].start if self.tasks else None

    def end(self, now):
        return max((task.end if task.end is not None else now) for task in self.tasks) if self.tasks else None

    def seconds(self, now):
        # Its own tasks' time, not first to last: a role's handler runs at the end of the play, after the others.
        return sum(task.seconds(now) for task in self.tasks)

    def changed(self):
        return sum(task.outcome == "changed" for task in self.tasks)

    def failed(self):
        return sum(task.outcome in ("failed", "unreachable") for task in self.tasks)

    def waited(self, now):
        return sum(task.waited(now) for task in self.tasks)

    def skipped(self):
        """Every task it reached was skipped: a step that did nothing reads so, never done."""
        return bool(self.tasks) and all(task.outcome == "skipped" for task in self.tasks)


class Stage:
    def __init__(self, key):
        self.key = key
        self.steps = OrderedDict()
        self.planned = False  # listed by a run in parts before any part reached it: how many tasks it has is unknown

    def step(self, key):
        if key not in self.steps:
            self.steps[key] = Step(key)
        return self.steps[key]

    @property
    def tasks(self):
        return sorted((task for step in self.steps.values() for task in step.tasks), key=lambda task: task.start)

    @property
    def expected(self):
        # A stage a run in parts has only listed is one task, and stays one before a part reaches it.
        listed = 1 if self.planned and not self.tasks else 0
        return max(sum(step.expected for step in self.steps.values()), listed)

    @property
    def reached(self):
        return sum(step.reached for step in self.steps.values())

    def start(self):
        starts = [step.start() for step in self.steps.values() if step.tasks]
        return min(starts) if starts else None

    def end(self, now):
        ends = [step.end(now) for step in self.steps.values() if step.tasks]
        return max(ends) if ends else None

    def seconds(self, now):
        return (self.end(now) - self.start()) if self.start() is not None else 0.0

    def changed(self):
        return sum(step.changed() for step in self.steps.values())

    def failed(self):
        return sum(step.failed() for step in self.steps.values())

    def waited(self, now):
        return sum(step.waited(now) for step in self.steps.values())

    def skipped(self):
        # Its steps' tasks as they are: what is asked of them here needs no order.
        return bool(self.reached) and all(step.skipped() for step in self.steps.values() if step.tasks)


class Run:
    """One drawn run, from the parts it will run and the events their readers send."""

    def __init__(self, title, now, check=False, log="", started_at=None, recipe=None):
        self.title, self.check, self.log = title, check, log
        self.recipe = recipe if recipe is not None else recipes.recipe(title)
        self.begun = now
        self.started_at = started_at if started_at is not None else time.time()
        self.stages = OrderedDict()
        self.play_stage = {}  # part key: (stage, step)
        self.play = None
        self.current = None  # the task running now
        self.order = []  # every task, in the order started
        self.finished = None
        self.failed = False
        self.first_failure = ""  # the step or stage the first failure was drawn at
        self.prompting = None  # since when a prompt with no task of its own has been up
        self.prompted = 0.0  # the person's time at prompts with no task of their own
        self.said = set()  # steps and stages a line was printed for (output that is not a terminal)
        self.best = {}  # what each bar and the title's percentage have shown: none ever falls
        self.batch = 0  # how many parts have started: a task starts again only in its own
        self.parts = False  # a part of a run in parts, whose state carries it to the next part
        self.stopped = False  # a run in parts that Ctrl-C, or anything but a failed part, ended part way

    def _stage(self, key):
        if key not in self.stages:
            self.stages[key] = Stage(key)
        return self.stages[key]

    # --- the events -------------------------------------------------------------------------------------------
    def task(self, key, name, role, now, waits=False, hidden=False):
        """A task of the part running, in its step: the same task again, not another, while no other part has
        started."""
        if self.current is not None and self.current.key == key and self.current.batch == self.batch:
            self.current.end = None
            return self.current
        stage, step = self.play_stage.get(self.play, ("run", None))
        if self.current is not None and not self.current.parallel:
            self.current.close(now)
        task = Task(key, name, stage, step, now, role=role, waits=waits, hidden=hidden)
        task.batch = self.batch
        self._stage(stage).step(task.step).reach(task)
        self.current = task
        self.order.append(task)
        return task

    def find(self, key):
        if self.current is not None and self.current.key == key:
            return self.current
        return next((task for task in reversed(self.order) if task.key == key), None)

    def host_start(self, key, host, now):
        task = self.find(key)
        if task is not None:
            task.host_start(host, now)

    def result(self, key, host, outcome, now):
        task = self.find(key)
        if task is not None:
            task.host_end(host, outcome, now)
            if outcome in ("failed", "unreachable") and not self.first_failure:
                self.first_failure = task.step or task.stage
            if task.end is not None and task.waits and task.wait is None and task.seconds(now) >= WAIT_AFTER:
                task.wait = (task.start, 0)
        return task

    def retry(self, key, host, now, seconds):
        """A retried wait for a person, with the seconds it may still take: True the first time, for the bell."""
        return self._wait(self.find(key), now, seconds)

    def tried(self, key, now, attempt, total, delay):
        """A retried task that waits for a machine, not a person: which try comes next, of how many, and until when
        it may take, said on its line."""
        task = self.find(key)
        if task is not None:
            left = max(0, total - attempt + 1)
            task.tries = (attempt, total, now + left * max(0, delay))

    def settle(self, now):
        """Whether the running task has just become a wait for a person: one tagged so, running WAIT_AFTER seconds
        (GitHub's device flow, a wait_for that never retries). True once, for the bell."""
        task = self.current
        if task is None or self.finished is not None or task.end is not None or not task.waits:
            return False
        return now - task.start >= WAIT_AFTER and self._wait(task, task.start, 0)

    @staticmethod
    def _wait(task, since, seconds):
        if task is None:
            return False
        if task.wait is None:
            task.wait = (since, seconds)
            return True
        if seconds and not task.wait[1]:
            task.wait = (since, seconds)
        return False

    def prompt(self, up, now):
        """A prompt up (True) or answered (False): the person's time, the running task's, or the run's own for a
        vars_prompt that comes before any task."""
        task = self.current if self.current is not None and self.current.end is None else None
        if up:
            if task is not None:
                task.prompting = now
            else:
                self.prompting = now
            return
        if task is not None and task.prompting is not None:
            task.prompted += now - task.prompting
            task.prompting = None
        elif self.prompting is not None:
            self.prompted += now - self.prompting
            self.prompting = None

    def waiting_for_you(self):
        """Whether the run waits for the person now: at a prompt, or in a wait for the browser."""
        if self.prompting is not None:
            return True
        task = self.current
        return task is not None and task.end is None and (task.prompting is not None or bool(task.wait))

    def _ran_steps(self):
        """The steps a run reached: a run whose steps are commands counts them, not the commands - lint's python is
        two."""
        return [
            step
            for stage in self.stages.values()
            for key, step in stage.steps.items()
            if key is not None and step.tasks
        ]

    def unrun(self):
        """The steps a run in parts listed and never reached: a run that ended with none failing but these left was
        stopped between its parts."""
        steps = [
            step.key
            for stage in self.stages.values()
            for step in stage.steps.values()
            if step.planned and not step.tasks
        ]
        return steps + [stage.key for stage in self.stages.values() if stage.planned and not stage.tasks]

    def end(self, now, failed=False, stopped=False):
        """The run's end: failed, or stopped part way - Ctrl-C in a run in parts, whose end is said by its trap."""
        if self.current is not None:
            self.current.close(now)
        self.finished = now
        self.failed = failed or stopped
        self.stopped = stopped

    def planned_stages(self, stages):
        """The stages a run in parts will run, in order: each listed to come until a part reaches it, and counted as
        one task till then."""
        for key in stages:
            stage = self._stage(key)
            stage.planned = stage.planned or not stage.tasks

    def planned(self, stage, steps):
        """The steps of stage a run in parts will run, in order: each listed to come until a part reaches it, and
        counted as one task till then, so that no percentage reads whole while one is still to come."""
        for step in steps:
            planned = self._stage(stage).step(step)
            planned.planned = planned.planned or not planned.tasks

    def part(self, stage, step, kind="part"):
        """A part of a run whose reader makes its tasks - pytest's tests, Molecule's actions - in stage's step, begun
        as a play is: its key, kind first."""
        key = f"{kind}:{stage}:{step}:{len(self.order)}"
        self.play = key
        self.play_stage[key] = (stage, step)
        self.batch += 1
        return key

    def expect(self, stage, step, count):
        """How many tasks a part's step will reach, once its reader knows - pytest's tests, once collected - each it
        reaches from then on counted against it."""
        target = self._stage(stage).step(step)
        target.included, target.extra = max(0, int(count)), 0
        target.budget = max(0, target.included - len(target.tasks))

    def parallel(self, key, name, now):
        """A task that runs beside others - a test under xdist - started without ending the one running."""
        stage, override = self.play_stage.get(self.play, ("run", None))
        task = Task(key, name, stage, override, now)
        task.batch, task.parallel = self.batch, True
        self._stage(stage).step(task.step).reach(task)
        task.host_start("localhost", now)
        self.current = task
        self.order.append(task)
        return task

    def command(self, stage, step, name, now):
        """A command a run runs as a part of its own - one of just lint's checks, just test's pytest - as one task in
        stage's step, on this machine."""
        key = self.part(stage, step, "command")
        task = self.task(key, name, None, now)
        self.host_start(key, "localhost", now)
        return task

    # --- a run in parts ---------------------------------------------------------------------------------------
    def dump(self, now, next_records=None, failed_hosts=(), stopped=False):
        """What a later part of a run in parts, and its end, need of this part and the ones before it: every task and
        step, each time from the run's start, and what NEXT STEPS and the head will say -
        next_records, the parts' NEXT STEPS records merged, {stat: {vm: {matter: line}}}, and stopped, whether
        Ctrl-C or a signal ended this part. Every value in it was cleaned when the run took it in."""
        index = {id(task): n for n, task in enumerate(self.order)}

        def at(value):
            return None if value is None else value - self.begun

        def ended(value):
            return at(value if value is not None else now)

        return {
            "version": STATE_VERSION,
            "title": self.title,
            "started_at": self.started_at,
            "check": self.check,
            "tasks": [
                {
                    "key": task.key,
                    "name": task.name,
                    "stage": task.stage,
                    "step": task.step,
                    "role": task.role,
                    "hidden": task.hidden,
                    "start": at(task.start),
                    "end": ended(task.end),
                    "hosts": {host: [at(start), ended(end), said] for host, (start, end, said) in task.hosts.items()},
                    "outcome": task.outcome,
                    "wait": [at(task.wait[0]), task.wait[1]] if task.wait else None,
                    "prompted": task.waited(now) if not task.wait else 0.0,
                    "detail": task.detail,
                }
                for task in self.order
            ],
            "stages": [
                {
                    "key": stage.key,
                    "planned": stage.planned,
                    "steps": [
                        {
                            "key": step.key,
                            "expected": step.expected if step.tasks or not step.planned else 0,
                            "planned": step.planned,
                            "tasks": [index[id(task)] for task in step.tasks],
                        }
                        for step in stage.steps.values()
                    ],
                }
                for stage in self.stages.values()
            ],
            "said": sorted([list(key) if isinstance(key, tuple) else [key] for key in self.said]),
            "first_failure": self.first_failure,
            "prompted": self.prompted + ((now - self.prompting) if self.prompting is not None else 0.0),
            "best": [[list(key) if isinstance(key, tuple) else key, value] for key, value in self.best.items()],
            "next_records": next_records or {},
            "failed_hosts": sorted(set(failed_hosts)),
            "stopped": bool(stopped),
        }

    def adopt(self, state, now):
        """The parts of the run before this one, taken over from their state: their stages and steps done, said
        already when the output is lines, and one clock from the run's start."""
        self.started_at = float(state["started_at"])
        self.begun = now - max(0.0, time.time() - self.started_at)

        def at(value):
            return None if value is None else self.begun + float(value)

        tasks = []
        for saved in state["tasks"]:
            task = Task(saved["key"], saved["name"], saved["stage"], saved["step"], at(saved["start"]))
            task.role, task.hidden, task.end, task.outcome = (
                saved["role"],
                saved["hidden"],
                at(saved["end"]),
                saved["outcome"],
            )
            task.hosts = OrderedDict(
                (host, [at(start), at(end), said]) for host, (start, end, said) in saved["hosts"].items()
            )
            task.wait = (at(saved["wait"][0]), saved["wait"][1]) if saved["wait"] else None
            task.prompted, task.detail = float(saved["prompted"]), saved["detail"]
            task.batch = -1
            tasks.append(task)
        for saved in state["stages"]:
            stage = self._stage(saved["key"])
            stage.planned = bool(saved.get("planned"))
            for saved_step in saved["steps"]:
                step = stage.step(saved_step["key"])
                step.tasks = [tasks[n] for n in saved_step["tasks"]]
                # Counted as it was: what a later task of the same step reaches is counted beyond it.
                step.extra = int(saved_step["expected"])
                step.planned = bool(saved_step.get("planned"))
        self.order = tasks
        self.said = {tuple(key) if len(key) > 1 else key[0] for key in state["said"]}
        self.first_failure = state["first_failure"]
        self.prompted = float(state["prompted"])
        # No bar and no percentage falls from one part to the next either.
        best = state.get("best") or []
        self.best = {tuple(key) if isinstance(key, list) else key: float(value) for key, value in best}
