"""The repository's tasks drawn live, declared: what `just lint`'s and `just test`'s runs are made of, and nothing
about how they are drawn.

A recipe that is drawn live exports AGENT_WAREHOUSE_LIVE, its title, whose first word names its declaration here
(RECIPES). A declaration says what the run is made of - its stages and each stage's steps - and run/model.py and
tui/run.py draw any run from it alone, through run/parts.py. A run extends the shared model only through a
declaration: anything a declaration cannot say becomes a new field here and new code in the model, never code of one
task's own (docs/architecture/custom-code.md §7.8).

Pure data: nothing here reads, writes or imports anything of the project's. Imported as claude_vm.run.recipes
(docs/architecture/custom-code.md §7.10). tests/unit/test_test_live.py holds lint's and test's declarations to the
justfile's tasks.
"""

from __future__ import annotations


class Step:
    """A step of a stage, labelled as a person would name it: one of lint's checks, a part a run in parts runs."""

    def __init__(self, label):
        self.label = label


class Stage:
    """A stage of a run, and its steps. Without steps of its own, its steps are the parts begun in it, and its tasks
    outside any step are the stage's own."""

    def __init__(self, key, steps=()):
        self.key = key
        self.steps = tuple(steps)


class Recipe:
    """A command's run: its stages, in order; how many of the running step's last tasks are shown; the word for a
    step of a run of one stage (noun, its footer's and its summary's); the summary's columns; whether a row draws a
    bar and counts its tasks, which a step that is one command has no use for; and whether the summary lists what
    failed by name, for a run of many tasks whose failures scroll away above."""

    def __init__(
        self, stages=(), window=5, noun="step", columns=("time", "tasks", "changed"), counts=True, failures=False
    ):
        self.stages = tuple(stages)
        self.window = window
        self.noun = noun
        self.columns = tuple(columns)
        self.counts = counts
        self.failures = failures


# just lint's checks, as its parts name them.
LINT = ("lock", "yaml", "ansible", "python", "types", "comments", "just", "syntax", "hooks")


RECIPES = {
    # just test: lint, nested; pytest, each test a task as live_pytest.py reports it - the unit tests, the new
    # engine's alone (engine), or with --short theirs and the tree's (short); then each Molecule
    # scenario a step, its actions its tasks - or, with --jobs, the scenarios side by side as one part,
    # tools/molecule-lanes, the line it says as each ends its task's. Every part a command through tools/live.
    "test": Recipe(
        stages=[
            Stage("lint", steps=[Step(check) for check in LINT]),
            Stage("unit"),
            Stage("engine"),
            Stage("short"),
            Stage("role"),
            Stage("system"),
            Stage("marker"),
            Stage("keeper"),
            Stage("account"),
            Stage("job"),
            Stage("controller"),
            Stage("on"),
            Stage("molecule"),
        ],
        window=3,
        columns=("time", "tasks"),
        failures=True,
    ),
    # just lint: its checks, each a command through tools/live, one after another, in the order of their speed.
    "lint": Recipe(
        stages=[Stage("lint", steps=[Step(check) for check in LINT])],
        window=1,
        noun="check",
        columns=("time",),
        counts=False,
    ),
}

# A run whose title names no declaration is drawn as lint's is.
DEFAULT = "lint"


def recipe(title):
    """The declaration a run's title names: its first word, the recipe's name."""
    words = str(title or "").split()
    return RECIPES.get(words[0] if words else "", RECIPES[DEFAULT])
