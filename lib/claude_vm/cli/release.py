"""A release's check (card H13; docs/architecture/engine.md §16.3): its tag, signed by a key a signers file allows.

`verify` runs `git verify-tag` in the release's tree as a child of the run, under a time limit, and returns nothing
where the tag passes, or one refusing sentence."""

from __future__ import annotations

import contextlib
import os
import signal
from collections.abc import Mapping
from typing import TYPE_CHECKING

from claude_vm import text
from claude_vm.schema import patterns

if TYPE_CHECKING:
    from asyncio.subprocess import Process

    from claude_vm.runs.job import Job

SECONDS = 60.0
SAID = 600


def argv(tag: str, signers: str) -> list[str]:
    """The line that checks the tag `tag` against the signers file `signers`, an absolute path."""
    return [
        "git",
        "-c",
        "gpg.format=ssh",
        "-c",
        f"gpg.ssh.allowedSignersFile={signers}",
        "-c",
        "gpg.ssh.program=ssh-keygen",
        "verify-tag",
        "-v",
        f"refs/tags/{tag}",
    ]


async def verify(job: Job, tree: str, tag: str, signers: str, env: Mapping[str, str]) -> str | None:
    """None where the annotated tag `tag` of the git tree `tree` carries that name and is signed by a key the file
    `signers` allows under git's namespace (`git`), by `git verify-tag`, a child of job's run, within SECONDS; one
    refusing sentence otherwise, with git's own words through text.one_line where git said why."""
    import asyncio

    from claude_vm.runs import children

    if not tag or not patterns.full("release", tag):
        return f"{tag!r} is no release's tag: {patterns.form('release')}."
    where, allowed = os.path.abspath(tree), os.path.abspath(signers)
    # §16.3
    kept = {name: value for name, value in env.items() if not name.startswith("GIT_")}
    pipe = asyncio.subprocess.PIPE
    try:
        process = await children.start(
            job,
            argv(tag, allowed),
            children.GROUP,
            kept,
            asyncio.subprocess.DEVNULL,
            pipe,
            pipe,
            children.PROGRAM,
            cwd=where,
        )
    except OSError as error:
        return f"The tag {tag} of {where} was not checked: git did not start ({error.strerror or error})."
    try:
        out, err = await asyncio.wait_for(process.communicate(), SECONDS)
    except TimeoutError:
        _end(process)
        await process.wait()
        return f"The tag {tag} of {where} was not checked: git verify-tag took longer than {SECONDS:g} s."
    except BaseException:
        _end(process)
        raise
    said = text.one_line(err.decode(errors="replace"), SAID)
    if process.returncode != 0:
        return text.full_stop(
            f"The tag {tag} of {where} is no release signed by a key {allowed} allows: git verify-tag said:"
            f" {said or f'nothing, and ended with exit {process.returncode}'}"
        )
    named = _named(out.decode(errors="replace"))
    if named != tag:
        return (
            f"The tag {tag} of {where} is a signed tag named {named or 'nothing'}: a release is checked under the name"
            " it was signed with."
        )
    return None


def _named(payload: str) -> str:
    """The name a tag's own object gives it, from its header as `git verify-tag -v` prints it; "" where it has none."""
    for each in payload.split("\n"):
        if not each:
            break
        if each.startswith("tag "):
            return each.removeprefix("tag ")
    return ""


def _end(process: Process) -> None:
    """process's group killed, while process has not been reaped: the group is its own (children.GROUP)."""
    if process.returncode is None:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
