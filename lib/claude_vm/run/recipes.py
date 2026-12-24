"""The repository's tasks drawn live, declared: what `just lint`'s and `just test`'s runs are made of, and nothing
about how they are drawn.

A recipe that is drawn live exports AGENT_WAREHOUSE_LIVE, its title, whose first word names its declaration here
(RECIPES). A declaration says what the run is made of - its stages, each stage's steps and how a part or a task is
matched to them - and run/model.py and tui/run.py draw any run from it alone, through run/parts.py. A
run extends the shared model only through a declaration: anything a declaration cannot say becomes a new field
here and new code in the model, never code of one task's own (docs/architecture/custom-code.md §7.8).

Pure data: nothing here reads, writes or imports anything of the project's. Imported as claude_vm.run.recipes
(docs/architecture/custom-code.md §7.10). tests/unit/test_test_live.py holds lint's and test's declarations to the
justfile's tasks.
"""

from __future__ import annotations


class Outcome:
    """What a VM's fact says of its outcome in a step: where the fact is set and true, the VM is marked state
    (done, skipped, failed). Only the fact's truth is read, never its text, so a VM can put no words on the screen
    through one."""

    def __init__(self, fact, state):
        self.fact = fact
        self.state = state


class Step:
    """A step of a stage, labelled as a person would name it, and what puts a task in it.

    plays: the playbook files (a file name) every task of whose plays is this step's, as each sign-in is. blocks: the
    named blocks every task inside which is this step's, whatever role or file it comes from, as destroy's release of
    each service. files: the task files (a path's end, tasks/session_read.yml) every task of which is this step's, a
    file another includes staying its includer's. starts: the tasks (by name) at which the step begins, running until
    another step's begins - a run of a playbook's own tasks between its imports, as aw code's are; never an import,
    which Ansible never starts as a task. outcomes: the facts that say each VM's outcome in it, the first that holds
    winning over what its tasks' results say."""

    def __init__(self, label, plays=(), outcomes=(), blocks=(), files=(), starts=()):
        self.label = label
        self.plays = tuple(plays)
        self.outcomes = tuple(outcomes)
        self.blocks = frozenset(blocks)
        self.files = tuple(files)
        self.starts = frozenset(starts)


class Info:
    """What a stage's row says of it, from a fact a task of the run sets: the VMs it names (a list of names, or of
    mappings with a name), after word - "started beta"."""

    def __init__(self, fact, word):
        self.fact = fact
        self.word = word


class Stage:
    """A stage of a run, and the plays that are its: a playbook file (a file name), or one play of it (file:play
    name). Without steps of its own, its steps are the roles its tasks are in, and its tasks outside any role are the
    stage's own. info "vm" says the run's VM on its row, as the provision stage does, or an Info says what a fact
    names. A quiet stage's tasks are counted but never shown: its row appears only once one of them fails - a last
    play that only raises again what failed earlier. outcomes: as a step's, for each of its steps that has none of
    its own. checklist: the fact its playbook keeps its checks in as it makes them, a list of {ok, text, skipped},
    each drawn as it is recorded and said in the summary - only whether each passed, and its text made one line.
    vms False: its hosts are not the run's VMs - the template's play runs on the Proxmox host, and its tasks reach
    that host even when the template is not built, skipped - so none of them is counted or marked as a VM."""

    def __init__(self, key, plays=(), steps=(), info="", quiet=False, outcomes=(), checklist="", vms=True):
        self.key = key
        self.plays = tuple(plays) + tuple(play for step in steps for play in step.plays)
        self.steps = tuple(steps)
        self.info = info
        self.quiet = quiet
        self.outcomes = tuple(outcomes)
        self.checklist = checklist
        self.vms = vms


class Causes:
    """Where the failures a re-raise repeats were rescued: inside blocks of these names, on the same host, or with
    hosts "any" on every host - a last play on this machine that raises what failed on the VMs; with unreachable,
    the host's unreachable results a task ignored, as the sign-ins' pings do; and with checklist, the checks of its
    stage's checklist that did not pass."""

    def __init__(self, blocks=(), unreachable=False, hosts="same", checklist=False):
        self.blocks = frozenset(blocks)
        self.unreachable = unreachable
        self.hosts = hosts
        self.checklist = checklist


class Recipe:
    """A command's run: its stages, in order; the playbook files whose first play reports what the run will do; how
    many of the running step's last tasks are shown; the tasks that raise again failures a rescue took earlier, by
    name, each with where its causes are; the word for a step of a run of one stage (noun, its footer's and its
    summary's); the summary's columns; the playbook and task files whose add_host, or whose claude_vm_addressed,
    gives the summary a VM's address and ID, read from Proxmox and its guest agent; the tasks whose failure is a
    person's answer, not a failure - each with the line said instead; whether a row draws a bar and counts its
    tasks, which a step that is one command has no use for; marks, the first words of a report's lines that style
    the line ("!!" red), the word kept so the plain log reads the same; and whether the summary lists what failed by
    name, for a run of many tasks whose failures scroll away above."""

    def __init__(
        self,
        stages=(),
        plan=(),
        window=5,
        raises=None,
        noun="step",
        columns=("time", "tasks", "changed"),
        addresses_from=(),
        declines=None,
        counts=True,
        marks=None,
        failures=False,
    ):
        self.stages = tuple(stages)
        self.plan = frozenset(plan)
        self.window = window
        self.raises = dict(raises or {})
        self.noun = noun
        self.columns = tuple(columns)
        self.addresses_from = frozenset(addresses_from)
        self.declines = dict(declines or {})
        self.counts = counts
        self.marks = dict(marks or {})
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
