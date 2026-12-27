"""The system scenario's third driver: whether a configure after a converge leaves layer 1 out, as the engine decides
it (guest/desired.py's `decide`; docs/architecture/testing.md §11.3).

side_effect.yml runs this here, with Molecule's Python, given the container's name, after the idempotence converge. It
makes the play's variables from the scenario's settings as converge.py does, and asks the helper's verb `present` on the
container through `docker exec` as root, as the engine asks it over SSH: once as a converge's end reads it, once as the
next configure does, deciding with the record that converge leaves; then takes GONE, a package of common's, off with
apt-get, and reads and decides again. It prints one line of JSON, each decision's why ("" where layer 1 is left out),
and exits 0 only where the first left it out and the second runs it.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path[:0] = [str(REPO / "lib"), str(HERE)]

import converge

from claude_vm.fleet import paths
from claude_vm.guest import bundle, desired, system, wiring

# A package of common_packages nothing else of the play needs, so that taking it off breaks no task.
GONE = "jq"


def _read(container: str, ask: desired.Ask, *, due: bool) -> desired.Found | None:
    """What the helper's present found on the container, as the engine's read gives it: None where it did not answer."""
    script = bundle.script(["present"], desired.asked(ask, converge.ACCOUNT, due=due))  # noqa: TID251
    done = subprocess.run(
        ["docker", "exec", "-i", container, *bundle.command()],  # noqa: TID251
        input=script,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    if done.returncode != 0:
        print(done.stderr, file=sys.stderr)
        return None
    return desired.answer([json.loads(line) for line in done.stdout.splitlines() if line.strip()], ask)


def main(container: str) -> int:
    scenario = Path(os.environ["MOLECULE_EPHEMERAL_DIRECTORY"])
    environ = {"AGENT_WAREHOUSE_HOME": str(scenario / "aw"), "HOME": os.environ["HOME"]}
    settings = converge._settings(paths.home(REPO, environ), environ)
    document = wiring.role_variables(settings, converge.NAME, system.PARTS)
    ask = desired.ask(document, wait=document.get("configure_wait_for_cloud_init") is not False)
    chosen = desired.choices(converge.NAME, settings, password=None, key=None)
    wanted = desired.digest(settings, chosen, desired.version())
    ended = _read(container, ask, due=False)
    if ask.child or ended is None:
        print(f"layer 1 is not read here: {ask.child or 'the helper did not answer'}", file=sys.stderr)
        return 1
    present = desired.seen(ended.found)
    again = desired.decide(wanted, present, wanted, ask, _read(container, ask, due=True))
    subprocess.run(
        ["docker", "exec", container, "apt-get", "remove", "-y", "-q", GONE],
        capture_output=True,
        timeout=300,
        check=True,
    )
    removed = desired.decide(wanted, present, wanted, ask, _read(container, ask, due=True))
    print(json.dumps({"again": again, "removed": removed}))
    return 0 if not again and removed else 1


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: skip.py <the container's name>")
    sys.exit(main(sys.argv[1]))
