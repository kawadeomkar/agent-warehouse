"""The system scenario's third driver: an image's system layer built on the container and the container made a
machine of no one, as the new engine builds a golden image's (lib/claude_vm/guest/image.py; testing.md §11.3).

verify.yml runs this here, last, with Molecule's Python, given the container's name. It makes a job and its run's
directory in the scenario's fleet home, as converge.py does, from the same settings; writes the image mode's variables
through image.variables, which makes them from the settings and no machine's name; runs build_steps' layer-1 part, the
system play under the tag image, through layer1.run; and then image.generalize whole, told the machine is a container,
its run through layer1.run given the test-only docker connection as converge.py gives the system play's. Layer 2's
Claude Code install is not run here: it reaches Anthropic's downloads, and tests/unit/test_aw_claude_install.py runs it
on a stand-in machine. It takes no address and starts no ssh. It prints one line of JSON, each play's exit status, and
exits 0 only where both ran whole.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path[:0] = [str(REPO / "lib"), str(HERE)]

import converge

from claude_vm.fleet import paths
from claude_vm.guest import image, layer1
from claude_vm.runs import job as jobs
from claude_vm.runs import rundir
from claude_vm.ssh import hostkeys, runner


async def _build(job: jobs.Job, target: runner.Target, written: Path, connection: dict[str, object]) -> dict:
    """The image's layer-1 part, then the generalise play: each one's exit status and changes."""
    steps = image.build_steps()
    built = await layer1.run(
        job,
        target,
        steps.play,
        written,
        name=converge.NAME,
        host_flag="",
        env=os.environ,
        tags=steps.tags,
        test_connection=connection,
        test_collections=converge._collections(),
    )
    if built.status != 0 or built.counts.failed or built.counts.unreachable:
        print(built.said, file=sys.stderr)
        return {"built": built.status, "generalized": None}
    real = layer1.run

    async def run(job, at, play, variables_file=None, **given):
        return await real(
            job, at, play, variables_file, test_connection=connection, test_collections=converge._collections(), **given
        )

    layer1.run = run
    try:
        generalized = await image.generalize(
            job, target, name=converge.NAME, host_flag="", env=os.environ, container=True
        )
    finally:
        layer1.run = real
    return {"built": built.status, "changed": built.counts.changed, "generalized": generalized.status}


def main(container: str) -> int:
    scenario = Path(os.environ["MOLECULE_EPHEMERAL_DIRECTORY"])
    environ = {"AGENT_WAREHOUSE_HOME": str(scenario / "aw"), "HOME": os.environ["HOME"]}
    home = paths.home(REPO, environ)
    identity = f"agent-warehouse-{uuid.uuid5(uuid.NAMESPACE_DNS, container)}"
    known_hosts = scenario / "known_hosts"
    made = runner.machine(identity, converge.ADDRESS, converge.ACCOUNT, scenario / "cp", known_hosts=known_hosts)
    target = dataclasses.replace(made, routed_as="direct", routed_from=runner.decided_from(made))
    hostkeys.file(known_hosts, identity, converge._key(), paths.state(home))
    connection = {"ansible_connection": "community.docker.docker", "ansible_host": container, "ansible_user": "root"}
    command = f"deploy {converge.NAME}"
    job = jobs.create(paths.jobs_dir(home), "deploy", command, None, [identity], {"kind": "terminal"}, True)
    try:
        rundir.make(job)
        job.listen(converge._said)
        written = image.variables(rundir.path_for(job, "image.json"), converge._settings(home, environ), secrets=())
        said = asyncio.run(_build(job, target, written, connection))
    except image.Failed as failed:
        print(f"error: {failed}", file=sys.stderr)
        return 1
    finally:
        rundir.remove(job)
        jobs.drop(job)
    print(json.dumps(said))
    return 0 if said["built"] == 0 and said["generalized"] == 0 else 1


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: image_build.py <the container's name>")
    sys.exit(main(sys.argv[1]))
