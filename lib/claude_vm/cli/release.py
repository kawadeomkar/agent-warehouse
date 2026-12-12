"""A release's check (card H13; §16.3): its tag, signed by a key a signers file allows.

`verify` reads the tag's object and runs `git verify-tag` in the release's tree, each a child of the run under a time
limit, and returns nothing where the tag passes, or one refusing sentence."""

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
REFUSING = "/usr/bin/false"
SSH_ARMOUR = b"-----BEGIN SSH SIGNATURE-----"
ARMOUR = b"-----BEGIN "
UNSET = ("VIRTUAL_ENV", "CONDA_PREFIX", "UV_INTERNAL__PARENT_INTERPRETER")


def git(signers: str, *words: str) -> list[str]:
    """git with words, its verifiers pinned: SSH's to ssh-keygen and the file `signers`, an absolute path; every other
    format's to REFUSING."""
    return [
        "git",
        "-c",
        "gpg.format=ssh",
        "-c",
        f"gpg.ssh.allowedSignersFile={signers}",
        "-c",
        "gpg.ssh.program=ssh-keygen",
        "-c",
        f"gpg.program={REFUSING}",
        "-c",
        f"gpg.openpgp.program={REFUSING}",
        "-c",
        f"gpg.x509.program={REFUSING}",
        *words,
    ]


async def verify(
    job: Job,
    tree: str,
    tag: str,
    signers: str,
    env: Mapping[str, str],
    *,
    tree_named: str | None = None,
    signers_named: str | None = None,
) -> str | None:
    """None where the annotated tag `tag` of the git tree `tree` carries that name and an SSH signature by a key the
    file `signers` allows under git's namespace (`git`), by `git verify-tag`; each child is job's run's, within
    SECONDS. One refusing sentence otherwise, git's own words and every value through text.one_line, the tree said as
    tree_named and the file as signers_named where given, in git's words too."""
    if not tag or not patterns.full("release", tag):
        return f"{plain(repr(tag))} is no release's tag: {patterns.form('release')}."
    cwd, allowed = os.path.abspath(tree), os.path.abspath(signers)
    told = {cwd: tree_named or cwd, allowed: signers_named or allowed}

    def said(err: bytes) -> bytes:
        for path, shown in told.items():
            err = err.replace(path.encode(), shown.encode())
        return err

    name, ref = f"The tag {tag} of {plain(told[cwd])}", f"refs/tags/{tag}"
    read = await captured(job, git(allowed, "cat-file", "tag", ref), cwd, env, f"{name} was not read: git cat-file")
    if isinstance(read, str):
        return read
    status, payload, err = read
    if status != 0:
        return refusal(f"{name} is no annotated tag there: git cat-file said", status, said(err))
    block = _block(payload)
    if block != SSH_ARMOUR:
        found = plain(block.decode(errors="replace")) if block else "none"
        return f"{name} carries no SSH signature (its signature block: {found}): a release is signed with an SSH key."
    checking = git(allowed, "verify-tag", "-v", ref)
    checked = await captured(job, checking, cwd, env, f"{name} was not checked: git verify-tag")
    if isinstance(checked, str):
        return checked
    status, out, err = checked
    if status != 0:
        sentence = f"{name} is no release signed by a key {plain(told[allowed])} allows: git verify-tag said"
        return refusal(sentence, status, said(err))
    named = _named(out.decode(errors="replace"))
    if named != tag:
        return (
            f"{name} is a signed tag named {plain(named) or 'nothing'}: a release is checked under the name it was"
            " signed with."
        )
    return None


def cleaned(env: Mapping[str, str]) -> dict[str, str]:
    """env for a child run in a release's tree: no GIT_ variable, and PATH its absolute entries alone, os.defpath
    where none is left."""
    # §16.3
    kept = {each: value for each, value in env.items() if not each.startswith("GIT_")}
    found = [each for each in kept.get("PATH", "").split(os.pathsep) if os.path.isabs(each)]
    kept["PATH"] = os.pathsep.join(found) or os.defpath
    return kept


def for_uv(env: Mapping[str, str]) -> dict[str, str]:
    """env cleaned for a uv that finds or syncs a Python: no variable UNSET names, whose Python uv would run."""
    # §16.3
    return {name: value for name, value in cleaned(env).items() if name not in UNSET}


async def captured(
    job: Job, argv: list[str], cwd: str, env: Mapping[str, str], step: str
) -> tuple[int, bytes, bytes] | str:
    """argv's exit status, standard output and error, run in cwd as a child of job's run within SECONDS, with env
    cleaned; where it did not start or end in time, the refusing sentence that begins with step."""
    import asyncio

    from claude_vm.runs import children

    kept = cleaned(env)
    pipe = asyncio.subprocess.PIPE
    try:
        process = await children.start(
            job, argv, children.GROUP, kept, asyncio.subprocess.DEVNULL, pipe, pipe, children.PROGRAM, cwd=cwd
        )
    except OSError as error:
        return f"{step} did not start ({plain(error.strerror or str(error))})."
    try:
        out, err = await asyncio.wait_for(process.communicate(), SECONDS)
    except TimeoutError:
        _end(process)
        await process.wait()
        return f"{step} took longer than {SECONDS:g} s."
    except BaseException:
        _end(process)
        raise
    return process.returncode if process.returncode is not None else -1, out, err


def refusal(sentence: str, status: int, err: bytes) -> str:
    """sentence, then what the child said on err, as one line, or its exit status where it said nothing."""
    said = plain(err.decode(errors="replace"))
    return text.full_stop(f"{sentence}: {said or f'nothing, and ended with exit {status}'}")


def plain(value: str) -> str:
    return text.one_line(value, SAID)


def _block(payload: bytes) -> bytes:
    """The last line of payload that opens an armoured block, where git finds a signature's (the last that opens
    one); b"" where none."""
    opened = [each for each in payload.split(b"\n") if each.startswith(ARMOUR)]
    return opened[-1] if opened else b""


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
