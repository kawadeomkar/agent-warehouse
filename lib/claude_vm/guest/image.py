"""What a golden image carries, declared once: the steps that build one, the play that makes it a machine of no one,
and the key it is selected by, a digest of its options, the files its plays run and its layer-2 steps' own sources
(docs/architecture/engine.md §16.10). Standard library and today's golden.py at import; layer 1, layer 2 and yaml
inside the functions that use them."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import sys
from collections.abc import Callable, Iterable, Iterator, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, cast

from claude_vm import golden
from claude_vm.guest import system, wiring
from claude_vm.guest import variables as play_variables
from claude_vm.secret import Secret

if TYPE_CHECKING:
    from asyncio.subprocess import Process

    from claude_vm.fleet.overrides import Value
    from claude_vm.guest.layer1 import Ended
    from claude_vm.guest.layer2.step import AnyStep
    from claude_vm.runs.job import Event, Job
    from claude_vm.ssh import runner

REPO = Path(__file__).resolve().parents[3]
TAG = "image"
PARTS = ("common", "dev_tools")
BAKED = golden.BAKED
UNNAMED = "image"
SOURCES = {"claude_code": {"claude_code_user": "vm_user"}}
GENERALIZE = REPO / "playbooks" / "generalize.yml"
ACCOUNT_VARIABLE = "vm_user"
CONTAINER_VARIABLE = "claude_vm_golden_container"
UUID_VARIABLE = "claude_vm_golden_build_uuid"
GENERALIZE_NAMES = frozenset({ACCOUNT_VARIABLE, CONTAINER_VARIABLE, UUID_VARIABLE})
OPENING = ("vars", "pre_tasks")
FAILING = ("failed", "unreachable")
WORDS = ("message", "stderr", "stdout")
IMPORTS = ("ansible.builtin.import_tasks", "ansible.builtin.include_tasks")


class Refused(ValueError):
    """What an image is made from holds what no image may: said by the option's name, never its value."""


class Failed(Exception):
    """The generalise play did not run whole on the machine: why, one sentence."""


@dataclasses.dataclass(frozen=True)
class Steps:
    """What runs against a build machine, in its order: play under tags, its variables made for parts; then layer2."""

    play: Path
    tags: tuple[str, ...]
    parts: tuple[str, ...]
    layer2: tuple[AnyStep, ...]


def build_steps() -> Steps:
    """The steps of an image: the system play's image entries of common and dev_tools, then Claude Code's install."""
    from claude_vm.guest.layer2 import claude_install
    from claude_vm.guest.layer2.step import held

    return Steps(system.PLAY, (TAG,), PARTS, (held(claude_install.ClaudeInstall()),))


def _document(settings: Mapping[str, Value]) -> dict[str, object]:
    """The image mode's play variables: role_variables of PARTS, less every one made from a machine's name and
    passwordless sudo, which no image step reads and each machine's configure serves."""
    made = wiring.role_variables(settings, UNNAMED, PARTS)
    named = {name for part in PARTS for name, source in wiring.TABLE[part].items() if source.kind == wiring.MACHINE}
    return {name: value for name, value in made.items() if name not in named | {system.PASSWORDLESS}}


def option_names(role: str, repo: Path = REPO) -> tuple[str, ...]:
    """The image options of a baked role, as its argument specs' entry image_options names them."""
    import yaml

    specs = yaml.safe_load((repo / "roles" / role / "meta" / "argument_specs.yml").read_text())["argument_specs"]
    return tuple(sorted(specs["image_options"]["options"]))


def defaults(role: str, repo: Path = REPO) -> dict[str, object]:
    """The role's defaults, as its defaults/main.yml holds them."""
    import yaml

    path = repo / "roles" / role / "defaults" / "main.yml"
    return dict(yaml.safe_load(path.read_text()) or {}) if path.is_file() else {}


def options(settings: Mapping[str, Value], repo: Path = REPO) -> dict[str, dict[str, object]]:
    """{role: {option: value}} for each baked role, as the image's steps run with them: an option set nowhere takes its
    role's default, or the install step's, so an option set to its default is the image left alone. Refused where an
    option has no value."""
    from claude_vm.guest.layer2 import claude_install

    document = _document(settings)
    made: dict[str, dict[str, object]] = {}
    for role in BAKED:
        made[role] = {}
        given = defaults(role, repo) if role in PARTS else {}
        for name in option_names(role, repo):
            row = SOURCES.get(role, {}).get(name, name)
            if role in PARTS and name in document:
                made[role][name] = document[name]
            elif role in PARTS and name in given:
                made[role][name] = given[name]
            elif role in PARTS:
                raise Refused(f"{role} has no default of {name}, an option an image is built with")
            elif row in settings:
                made[role][name] = settings[row].value
            elif name in claude_install.OPTIONS:
                made[role][name] = claude_install.OPTIONS[name]
            else:
                raise Refused(f"the settings hold no value of {row}, which an image's {name} is made from")
    return made


def _strings(value: object) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for each in (*value.keys(), *value.values()):
            yield from _strings(each)
    elif isinstance(value, (list, tuple)):
        for each in value:
            yield from _strings(each)


def secret_options(made: Mapping[str, Mapping[str, object]], secrets: Iterable[Secret]) -> list[str]:
    """The options of made, as role.option, whose value holds one of secrets: each struck from it, never revealed."""
    held = list(secrets)
    if not all(isinstance(secret, Secret) for secret in held):
        raise TypeError("the secrets the run opened are each a Secret")
    return [
        f"{role}.{name}"
        for role, values in sorted(made.items())
        for name, value in sorted(values.items())
        if any(secret.struck(text) != text for text in _strings(value) for secret in held)
    ]


def sources(repo: Path = REPO) -> tuple[Path, ...]:
    """The source file of each layer-2 step of build_steps, at its place in repo."""
    return tuple(
        repo / Path(str(sys.modules[type(step).__module__].__file__)).resolve().relative_to(REPO)
        for step in build_steps().layer2
    )


def image_mode(repo: Path = REPO) -> dict[str, object]:
    """What of the system play runs under TAG, as parsed: its variables, its opening tasks and the tasks tagged TAG."""
    import yaml

    (play,) = yaml.safe_load((repo / system.PLAY.relative_to(REPO)).read_text())
    tagged = [task for task in play.get("tasks") or () if TAG in (task.get("tags") or ())]
    return {**{part: play.get(part) for part in OPENING}, "tasks": tagged}


def _imported(items: object) -> list[str]:
    walked = golden.tasks(cast("list[dict[str, object]] | None", items))
    return [task[name] for task in walked for name in IMPORTS if isinstance(task.get(name), str)]


def files(repo: Path = REPO) -> list[Path]:
    """Every file the key hashes: what each part's image entry reaches, the scrub, the generalise play, each tasks
    file the image mode or the generalise play imports, and every layer-2 step's source."""
    import yaml

    mode = image_mode(repo)
    generalize = repo / GENERALIZE.relative_to(REPO)
    (play,) = yaml.safe_load(generalize.read_text())
    named = [*_imported(mode["pre_tasks"]), *_imported(mode["tasks"]), *_imported(play.get("tasks"))]
    reached = {path for part in PARTS for path in golden.reached(part, repo=repo)}
    found = {*reached, *(repo / each for each in golden.SCRUB), generalize, *sources(repo)}
    found |= {generalize.parent / name for name in named}
    missing = sorted(str(path.relative_to(repo)) for path in found if not path.is_file())
    if missing:
        raise ValueError(f"{', '.join(missing)}, which an image's steps run, does not exist")
    return sorted(found)


def key(settings: Mapping[str, Value], *, secrets: Iterable[Secret] = (), repo: Path = REPO) -> str:
    """The image's digest, golden.golden_key's: every file files() names, image_mode() and options(settings). Refused,
    by the options' names, where one holds a secret the run opened."""
    made = options(settings, repo)
    named = secret_options(made, secrets)
    if named:
        raise Refused(f"{', '.join(named)} holds a secret the run opened, and an image is every clone's: none is made")
    digest = hashlib.sha256(b"image/2\n")
    for path in files(repo):
        held = hashlib.sha256(path.read_bytes()).hexdigest()
        digest.update(f"{path.relative_to(repo).as_posix()}\0{held}\n".encode())
    for part in (image_mode(repo), made):
        digest.update(json.dumps(part, sort_keys=True, separators=(",", ":"), default=str).encode() + b"\n")
    return digest.hexdigest()


def variables(path: str | Path, settings: Mapping[str, Value], *, secrets: Iterable[Secret]) -> Path:
    """The image mode's variables written at path by system.variables, made from settings and no machine's name, with
    no helper: an image's part installs none (card F9)."""
    return system.variables(path, _document(settings), secrets=secrets, helper=False)


def _last(text: str) -> str:
    lines = [line for line in str(text or "").splitlines() if line.strip()]
    return " ".join(lines[-1].split())[:600] if lines else "it said nothing"


def _failure(data: Mapping[str, object], task: str) -> str:
    words = next((str(data[field]) for field in WORDS if data.get(field)), "it said nothing")
    return " ".join(f"{task}: {words}".split())[:600]


async def generalize(
    job: Job,
    target: runner.Target,
    *,
    name: str,
    host_flag: str,
    env: Mapping[str, str],
    started: Callable[[Process], None] | None = None,
    container: bool = False,
    uuid: str = "",
) -> Ended:
    """target made a machine of no one by GENERALIZE through layer1.run, its account's home scrubbed, the scrub's
    container switch set where container, else the SMBIOS UUID it must show, uuid, which the scrub holds it to (§16.10).
    Failed where the play did not run whole, said by the last failing task's own words as the job heard them, of target
    or, where it is apart (Job.apart), of no machine, else by the last line the child printed; layer1.run's refusals as
    they are. An empty uuid beside no container is a ValueError: never the container's switch, which holds nothing."""
    from claude_vm.guest import layer1
    from claude_vm.runs import rundir

    if not container and not uuid:
        raise ValueError(f"no SMBIOS UUID to hold {name}'s scrub to, and no container: nothing is scrubbed")
    failing: list[str] = []
    hearing = True

    def heard(event: Event) -> None:
        data = event.data
        if hearing and event.kind == "step" and event.machine in (target.identity, None) and not data.get("ignored"):
            if data.get("status") in FAILING:
                failing.append(_failure(data, event.text))

    document: dict[str, object] = {ACCOUNT_VARIABLE: target.account}
    if container:
        document[CONTAINER_VARIABLE] = True
    else:
        document[UUID_VARIABLE] = uuid
    path = rundir.path_for(job, f"generalize-{target.identity}.json")
    written = play_variables.write(path, document, secrets=job.redacted, names=GENERALIZE_NAMES)
    job.listen(heard)
    try:
        ended = await layer1.run(
            job,
            target,
            GENERALIZE,
            written,
            name=name,
            host_flag=host_flag,
            env=dict(env),
            started=started,
        )
    finally:
        hearing = False
    if ended.status != 0 or ended.counts.failed or ended.counts.unreachable or not ended.counts.recap:
        why = failing[-1] if failing else _last(ended.said)
        raise Failed(f"generalising {name} failed (layer 1's exit status {ended.status}): {why}")
    return ended
