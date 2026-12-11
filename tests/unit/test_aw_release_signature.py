"""A release's signed tag, checked with git verify-tag (lib/claude_vm/cli/release.py; docs/architecture/engine/3-cli.md
§16.3).

With Ed25519 keys and repositories the test makes in its own directory, and the system's own git and ssh-keygen: a tag
signed by a key the signers file allows under git's namespace passes; a lightweight tag, an unsigned annotated one, a
key the file does not name, a line whose valid-before has passed and one that allows only another namespace are each
refused in one sentence, git's own words where git said why. A tag armoured for OpenPGP or X.509, whose verifier the
repository's configuration, an include or the person's own names, is refused before git checks it, and git's own
verifiers for those are pinned to one that refuses. A second release whose signers file names a new key passes against
the first release's file only where the first release's key signed it. A signed tag under another tag's name, a ref of
the tag's name outside refs/tags, a name that is no release's, a GIT_DIR or a gpg.ssh.program of the person's, and a
check past its time limit are refused or not followed; an SSH signature followed by another armoured block is that
block's; a git or ssh-keygen of the tree's, under a leading `:` or a relative bin in PATH, or a PATH with no absolute
entry or none, is never run; every value a refusal names is one line of plain text; the tracked release_signers allows
git on every key line it has.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
import signal
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from harness import GIT_ENV, REPO

from claude_vm.cli import release
from claude_vm.fleet import paths
from claude_vm.runs import job as jobs

PRINCIPAL = "releases@agent-warehouse"


@pytest.fixture
def made() -> Iterator[jobs.Job]:
    """A job of this process's own, as the run that checks a release has; dropped after the test."""
    job = jobs.create(paths.jobs_dir(paths.home(REPO)), "install", "aw install", None, [], {"kind": "terminal"}, True)
    yield job
    jobs.drop(job)


def _key(where: Path, name: str) -> Path:
    key = where / name
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", name, "-f", str(key)], check=True, timeout=60)
    return key


def _line(key: Path, namespaces: str = "git", more: str = "") -> str:
    public = Path(f"{key}.pub").read_text().strip()
    return f'{PRINCIPAL} namespaces="{namespaces}"{more} {public}\n'


def _signers(where: Path, *lines: str) -> Path:
    path = where / "signers"
    path.write_text("# the test's own\n" + "".join(lines))
    return path


def _git(tree: Path, *words: str) -> str:
    done = subprocess.run(
        ["git", *words], cwd=tree, env={**os.environ, **GIT_ENV}, capture_output=True, text=True, timeout=60
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def _repo(where: Path) -> Path:
    tree = where / "tree"
    tree.mkdir()
    _git(tree, "init", "-q")
    _git(tree, "commit", "-q", "--allow-empty", "-m", "one")
    return tree


def _signed(tree: Path, tag: str, key: Path) -> None:
    _git(tree, "-c", "gpg.format=ssh", "-c", f"user.signingkey={key}", "tag", "-s", "-m", f"release {tag}", tag)


def _check(job: jobs.Job, tree: Path, tag: str, signers: Path, env: dict[str, str] | None = None) -> str | None:
    return asyncio.run(release.verify(job, str(tree), tag, str(signers), dict(os.environ) if env is None else env))


def _refused(said: str | None, *words: str) -> None:
    assert said is not None, "refused"
    assert "\n" not in said and "\x1b" not in said and said.strip() == said, said
    for each in words:
        assert each in said, said


def test_a_tag_signed_by_an_allowed_key_passes(made, tmp_path) -> None:
    key, tree = _key(tmp_path, "owner"), _repo(tmp_path)
    _signed(tree, "v1.0.0", key)
    assert _check(made, tree, "v1.0.0", _signers(tmp_path, _line(key))) is None


def test_a_lightweight_tag_is_refused(made, tmp_path) -> None:
    key, tree = _key(tmp_path, "owner"), _repo(tmp_path)
    _git(tree, "tag", "v1.0.0")
    signers = _signers(tmp_path, _line(key))
    _refused(_check(made, tree, "v1.0.0", signers), "is no annotated tag there: git cat-file said")


def test_an_unsigned_annotated_tag_is_refused(made, tmp_path) -> None:
    key, tree = _key(tmp_path, "owner"), _repo(tmp_path)
    _git(tree, "tag", "-a", "-m", "unsigned", "v1.0.0")
    _refused(_check(made, tree, "v1.0.0", _signers(tmp_path, _line(key))), "carries no SSH signature", "block: none")


def test_a_tag_signed_by_a_key_the_file_does_not_name_is_refused(made, tmp_path) -> None:
    owner, other, tree = _key(tmp_path, "owner"), _key(tmp_path, "other"), _repo(tmp_path)
    _signed(tree, "v1.0.0", other)
    _refused(_check(made, tree, "v1.0.0", _signers(tmp_path, _line(owner))), "No principal matched")


def test_a_key_whose_line_s_valid_before_has_passed_is_refused(made, tmp_path) -> None:
    key, tree = _key(tmp_path, "owner"), _repo(tmp_path)
    _signed(tree, "v1.0.0", key)
    signers = _signers(tmp_path, _line(key, more=',valid-before="20200101"'))
    _refused(_check(made, tree, "v1.0.0", signers), "key has expired")


def test_a_line_that_allows_only_another_namespace_is_refused(made, tmp_path) -> None:
    """O4's line was recorded under agent-warehouse-release; git signs a tag under git, so that line passes nothing."""
    key, tree = _key(tmp_path, "owner"), _repo(tmp_path)
    _signed(tree, "v1.0.0", key)
    signers = _signers(tmp_path, _line(key, namespaces="agent-warehouse-release"))
    _refused(_check(made, tree, "v1.0.0", signers), 'not permitted for use in signature namespace "git"')


def test_a_new_key_passes_against_the_release_before_only_where_its_key_signed(made, tmp_path) -> None:
    """Each release carries the signers for the next: a change of key is signed by the old one."""
    first, second, tree = _key(tmp_path, "first"), _key(tmp_path, "second"), _repo(tmp_path)
    before = _signers(tmp_path, _line(first))
    (tree / "release_signers").write_text(_line(second))
    _git(tree, "add", "release_signers")
    _git(tree, "commit", "-q", "-m", "the second key")
    _signed(tree, "v2.0.0", first)
    _signed(tree, "v2.0.1", second)
    assert _check(made, tree, "v2.0.0", before) is None
    _refused(_check(made, tree, "v2.0.1", before), "No principal matched")
    assert _check(made, tree, "v2.0.1", tree / "release_signers") is None


def test_a_signed_tag_under_another_tag_s_name_is_refused(made, tmp_path) -> None:
    """An older release offered as a newer one: its signature is good, its object names the older tag."""
    key, tree = _key(tmp_path, "owner"), _repo(tmp_path)
    _signed(tree, "v1.0.0", key)
    _git(tree, "update-ref", "refs/tags/v9.9.9", _git(tree, "rev-parse", "refs/tags/v1.0.0"))
    _refused(_check(made, tree, "v9.9.9", _signers(tmp_path, _line(key))), "a signed tag named v1.0.0")


def test_the_tag_is_read_among_the_tags_alone(made, tmp_path) -> None:
    """git takes refs/<name> ahead of refs/tags/<name>: the tag a clone checks out is the one checked."""
    key, tree = _key(tmp_path, "owner"), _repo(tmp_path)
    _signed(tree, "v1.0.0", key)
    _git(tree, "update-ref", "refs/v1.0.0", _git(tree, "rev-parse", "refs/tags/v1.0.0"))
    _git(tree, "tag", "-d", "v1.0.0")
    _git(tree, "tag", "-a", "-m", "unsigned", "v1.0.0")
    _refused(_check(made, tree, "v1.0.0", _signers(tmp_path, _line(key))), "carries no SSH signature")


@pytest.mark.parametrize("tag", ["", "--raw", "main", "refs/tags/v1.0.0", "v1.0.0\n"])
def test_a_name_that_is_no_release_s_tag_is_refused_before_git(made, tmp_path, tag) -> None:
    key, tree = _key(tmp_path, "owner"), _repo(tmp_path)
    _signed(tree, "v1.0.0", key)
    _refused(_check(made, tree, tag, _signers(tmp_path, _line(key))), "is no release's tag")


def test_git_reads_the_tree_named_whatever_git_dir_says(made, tmp_path) -> None:
    key, elsewhere = _key(tmp_path, "owner"), _repo(tmp_path)
    _signed(elsewhere, "v1.0.0", key)
    tree = tmp_path / "release"
    tree.mkdir()
    _git(tree, "init", "-q")
    _git(tree, "commit", "-q", "--allow-empty", "-m", "unsigned")
    env = {**os.environ, "GIT_DIR": str(elsewhere / ".git")}
    _refused(_check(made, tree, "v1.0.0", _signers(tmp_path, _line(key)), env), "is no annotated tag there")


def test_the_person_s_git_configuration_chooses_no_other_verifier(made, tmp_path) -> None:
    key, tree = _key(tmp_path, "owner"), _repo(tmp_path)
    _signed(tree, "v1.0.0", key)
    (Path(os.environ["HOME"]) / ".gitconfig").write_text('[gpg "ssh"]\n\tprogram = false\n')
    assert _check(made, tree, "v1.0.0", _signers(tmp_path, _line(key))) is None


# A verifier that says any signature is good, as gpg and gpgsm say it to git on --status-fd=1.
FORGER = """#!/bin/sh
cat > /dev/null
echo "[GNUPG:] NEWSIG"
echo "[GNUPG:] GOODSIG 0123456789ABCDEF forger"
echo "[GNUPG:] VALIDSIG 0123456789ABCDEF0123456789ABCDEF01234567 2024-01-01 1700000000 0 4 0 22 10 00 0123456789ABCDEF"
echo "[GNUPG:] TRUST_ULTIMATE 0 pgp"
exit 0
"""
BLOCKS = {
    "gpg.program": b"-----BEGIN PGP SIGNATURE-----\nAAAA\n-----END PGP SIGNATURE-----\n",
    "gpg.openpgp.program": b"-----BEGIN PGP SIGNATURE-----\nAAAA\n-----END PGP SIGNATURE-----\n",
    "gpg.x509.program": b"-----BEGIN SIGNED MESSAGE-----\nAAAA\n-----END SIGNED MESSAGE-----\n",
}
PLACES = ("repository", "include", "home")


def _payload(tree: Path, name: str) -> bytes:
    """The unsigned part of a tag object named name on HEAD."""
    commit = _git(tree, "rev-parse", "HEAD")
    return f"object {commit}\ntype commit\ntag {name}\ntagger t <t@example.com> 1700000000 +0000\n\nrelease\n".encode()


def _object(tree: Path, payload: bytes, block: bytes, ref: str = "v1.0.0") -> None:
    """payload with block for its signature, written as a tag object as it is (no check of git's), at ref."""
    done = subprocess.run(
        ["git", "hash-object", "-t", "tag", "-w", "--literally", "--stdin"],
        cwd=tree,
        env={**os.environ, **GIT_ENV},
        input=payload + block,
        capture_output=True,
        timeout=60,
        check=True,
    )
    _git(tree, "update-ref", f"refs/tags/{ref}", done.stdout.decode().strip())


def _forged(tmp_path: Path, setting: str, place: str) -> Path:
    """A tree whose v1.0.0 carries setting's armour around no signature, and FORGER named for setting in place."""
    tree = _repo(tmp_path)
    _object(tree, _payload(tree, "v1.0.0"), BLOCKS[setting])
    forger = tmp_path / "forger"
    forger.write_text(FORGER)
    forger.chmod(0o755)
    files = {
        "repository": tree / ".git" / "config",
        "include": tmp_path / "included",
        "home": Path(os.environ["HOME"]) / ".gitconfig",
    }
    _git(tree, "config", "-f", str(files[place]), setting, str(forger))
    if place == "include":
        _git(tree, "config", "include.path", str(files[place]))
    person = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    plain = subprocess.run(["git", "verify-tag", "v1.0.0"], cwd=tree, env=person, capture_output=True, timeout=60)
    assert plain.returncode == 0, "the forged tag passes a git verify-tag that pins nothing"
    return tree


@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("setting", sorted(BLOCKS))
def test_a_tag_armoured_for_another_verifier_is_refused_before_git_checks_it(made, tmp_path, setting, place) -> None:
    """git chooses the verifier by the signature's armour, never by gpg.format, which is read when signing alone."""
    key, tree = _key(tmp_path, "owner"), _forged(tmp_path, setting, place)
    armour = BLOCKS[setting].split(b"\n")[0].decode()
    _refused(_check(made, tree, "v1.0.0", _signers(tmp_path, _line(key))), "carries no SSH signature", armour)


@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("setting", sorted(BLOCKS))
def test_every_other_verifier_is_pinned_to_one_that_refuses(made, tmp_path, monkeypatch, setting, place) -> None:
    """With the armour's check taken away, git's own verifiers still pass nothing but an SSH signature."""
    key, tree = _key(tmp_path, "owner"), _forged(tmp_path, setting, place)
    monkeypatch.setattr(release, "_block", lambda payload: release.SSH_ARMOUR)
    _refused(_check(made, tree, "v1.0.0", _signers(tmp_path, _line(key))), "git verify-tag said")


def test_the_last_armoured_block_is_the_one_read(made, tmp_path) -> None:
    """git takes the last block that opens a signature: an SSH signature followed by an OpenPGP block is OpenPGP's."""
    key, tree = _key(tmp_path, "owner"), _repo(tmp_path)
    payload = _payload(tree, "v1.0.0")
    block = subprocess.run(
        ["ssh-keygen", "-Y", "sign", "-q", "-f", str(key), "-n", "git"],
        input=payload,
        capture_output=True,
        timeout=60,
        check=True,
    ).stdout
    _object(tree, payload, block + BLOCKS["gpg.program"])
    said = _check(made, tree, "v1.0.0", _signers(tmp_path, _line(key)))
    _refused(said, "carries no SSH signature (its signature block: -----BEGIN PGP SIGNATURE-----)")


# Stand-ins a release's tree could carry: a git that shows any tag as signed by SSH and named v1.0.0, and an
# ssh-keygen that finds a principal for any key and calls any signature good.
TREE_PROGRAMS = {
    "git": """#!/bin/sh
printf 'object %s\\ntype commit\\ntag v1.0.0\\ntagger t <t@example.com> 1700000000 +0000\\n\\nr\\n' 0000
printf -- '-----BEGIN SSH SIGNATURE-----\\nAAAA\\n-----END SSH SIGNATURE-----\\n'
exit 0
""",
    "ssh-keygen": """#!/bin/sh
cat > /dev/null
case " $* " in
*" find-principals "*) echo releases@agent-warehouse ;;
*) echo 'Good "git" signature for releases@agent-warehouse with ED25519 key SHA256:AAAA' ;;
esac
exit 0
""",
}


@pytest.mark.parametrize("entry", [":", "bin:"])
@pytest.mark.parametrize("program", sorted(TREE_PROGRAMS))
def test_no_program_of_the_tree_is_found_by_a_relative_path_entry(made, tmp_path, program, entry) -> None:
    """The children run in the tree, which is the release's, untrusted until checked: PATH's absolute entries alone."""
    owner, other, tree = _key(tmp_path, "owner"), _key(tmp_path, "other"), _repo(tmp_path)
    _signed(tree, "v1.0.0", other)
    signers = _signers(tmp_path, _line(owner))
    folder = tree if entry == ":" else tree / "bin"
    folder.mkdir(exist_ok=True)
    (folder / program).write_text(TREE_PROGRAMS[program])
    (folder / program).chmod(0o755)
    env = {**os.environ, "PATH": entry + os.environ["PATH"]}
    plain = {name: value for name, value in env.items() if not name.startswith("GIT_")}
    for words in (("cat-file", "tag", "refs/tags/v1.0.0"), ("verify-tag", "-v", "refs/tags/v1.0.0")):
        found = subprocess.run(release.git(str(signers), *words), cwd=tree, env=plain, capture_output=True, timeout=60)
        if found.returncode != 0:
            break
    assert found.returncode == 0, "the tree's program passes a forged tag under that PATH"
    _refused(_check(made, tree, "v1.0.0", signers, env), "No principal matched")


@pytest.mark.parametrize("path", ["bin", "", None])
def test_a_path_with_no_absolute_entry_falls_back_to_the_system_s(made, tmp_path, path) -> None:
    """With no absolute entry left, the child's PATH would be empty, which finds a program in the tree: os.defpath."""
    owner, other, tree = _key(tmp_path, "owner"), _key(tmp_path, "other"), _repo(tmp_path)
    _signed(tree, "v1.0.0", other)
    _signed(tree, "v1.0.1", owner)
    signers = _signers(tmp_path, _line(owner))
    for folder in (tree, tree / "bin"):
        folder.mkdir(exist_ok=True)
        for program, script in TREE_PROGRAMS.items():
            (folder / program).write_text(script)
            (folder / program).chmod(0o755)
    env = {name: value for name, value in os.environ.items() if name != "PATH"}
    if path is not None:
        env["PATH"] = path
    _refused(_check(made, tree, "v1.0.0", signers, env), "No principal matched")
    assert _check(made, tree, "v1.0.1", signers, env) is None


def test_every_value_a_refusal_names_is_one_line_of_plain_text(made, tmp_path) -> None:
    """A tree's or a signers file's path, and a signed tag's own name, are the signer's and the person's text."""
    owner, other = _key(tmp_path, "owner"), _key(tmp_path, "other")
    where = tmp_path / "re\x1b[31mlease\nx"
    where.mkdir()
    tree = _repo(where)
    _signed(tree, "v1.0.0", other)
    signers = where / "sign\x1b[0mers"
    signers.write_text(_line(owner))
    _refused(_check(made, tree, "v1.0.0", signers), "No principal matched", "release x")
    payload = _payload(tree, "v1.0.0\x1b[31m")
    block = subprocess.run(
        ["ssh-keygen", "-Y", "sign", "-q", "-f", str(owner), "-n", "git"],
        input=payload,
        capture_output=True,
        timeout=60,
        check=True,
    ).stdout
    _object(tree, payload, block, ref="v9.9.9")
    _refused(_check(made, tree, "v9.9.9", _signers(tmp_path, _line(owner))), "a signed tag named v1.0.0")


def test_a_check_past_its_time_limit_is_refused_and_its_children_ended(
    made, tmp_path, engine_guard, monkeypatch
) -> None:
    key, tree = _key(tmp_path, "owner"), _repo(tmp_path)
    _signed(tree, "v1.0.0", key)
    signers = _signers(tmp_path, _line(key))
    stand_in = tmp_path / "bin"
    stand_in.mkdir()
    keygen = stand_in / "ssh-keygen"
    keygen.write_text(f'#!/bin/sh\necho $$ > "{keygen}.pid"\nexec sleep 300\n')
    keygen.chmod(0o755)
    engine_guard.first_on_path(stand_in)
    monkeypatch.setattr(release, "SECONDS", 2.0)
    started = time.monotonic()
    said = _check(made, tree, "v1.0.0", signers)
    pid = int(Path(f"{keygen}.pid").read_text())
    try:
        _refused(said, "took longer than 2 s")
        assert time.monotonic() - started < 30
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and _alive(pid):
            time.sleep(0.1)
        assert not _alive(pid), "the verifier outlived its check"
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGKILL)


def _alive(pid: int) -> bool:
    """Whether pid is a process that is no zombie: on Linux by its /proc/<pid>/stat, where a pid reaped between the
    kill and the read, or between the read's open and its read, is gone (C53); elsewhere by the kill alone."""
    try:
        os.kill(pid, 0)
        if not Path("/proc/self/stat").exists():
            return True
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[-1].split()[0] != "Z"
    except (ProcessLookupError, FileNotFoundError):
        return False


def test_the_tracked_signers_file_allows_git_on_every_key_line_and_no_test_key(made, tmp_path) -> None:
    lines = [each for each in (REPO / "release_signers").read_text().splitlines() if each.strip()]
    keys = [each for each in lines if not each.lstrip().startswith("#")]
    for each in keys:
        found = re.search(r'namespaces="([^"]*)"', each)
        assert found and "git" in found.group(1).split(","), each
    key, tree = _key(tmp_path, "owner"), _repo(tmp_path)
    _signed(tree, "v1.0.0", key)
    _refused(_check(made, tree, "v1.0.0", REPO / "release_signers"), "No principal matched")
