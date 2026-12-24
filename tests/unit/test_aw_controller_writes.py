"""What the new engine writes on the person's computer outside the checkout is one list: lib/claude_vm/engine/
controller_writes.py (card G8; docs/architecture/engine/4-engine.md §16.4), in the form of 2.x's list, which K26
deleted with its test once this one held every row of it.

By 2.x's test's rule: each row's write is found where the engine makes it, by the pattern MADE_BY gives it, and every
file of the new engine that makes it is one of the row's sources. And the rule today's cannot give the engine, whose
writes go through a few calls of Python: every file of the new engine that writes a file (WRITES: a file written,
replaced, created, appended to or made a folder of, a scratch file or folder, a link) is the source of a row, so that a
write to a place no row names fails here. A row whose write no card has built yet names that card and no source.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from harness import REPO, repo_files
from test_aw_packages import NEW_MODULES

from claude_vm.engine import controller_writes
from claude_vm.engine.controller_writes import ROWS
from claude_vm.fleet import paths, registry

FIELDS = ("id", "path", "what", "writer", "when", "removed_by")
# How each row's write looks where the engine makes it, where it has a spelling of its own: the Proxmox host's key taken
# at first use (the runner's policy for the host), a VM's key appended under its identity or named by an alias, the
# aliases' two writes, a run's text log opened new to append, the launcher's environment, and the two writes of other
# programs' command lines. A row with none here is found by WRITES alone.
MADE_BY = {
    "known_hosts": r"ACCEPT_NEW if [^\n]*is_host",
    "vm_known_hosts": r"os\.O_WRONLY \| os\.O_APPEND|UserKnownHostsFile \{",
    "logs": r"os\.O_EXCL \| os\.O_APPEND",
    "ssh_config": r"swap, files\.config",
    "ssh_include": r"swap, files\.user",
    "data": r"UV_PROJECT_ENVIRONMENT=",
    "vscode_extension": r"--install-extension",
    "mcp": r"\bmcp add\b",
}
# What writes a file, in the new engine's Python.
WRITES = re.compile(
    r"\.write_text\(|\.write_bytes\(|\bos\.replace\(|\bstore\.replace\(|\bos\.O_CREAT\b|\bos\.O_APPEND\b|\.mkdir\("
    r"|\bos\.makedirs\(|\btempfile\.mk|\bmkstemp\(|\bmkdtemp\(|\bos\.symlink\(|\.symlink_to\(|\bos\.rename\("
    r"|\bshutil\.(?:copy|move)|\bopen\([^)\n]*[\"'][wax]b?\+?[\"']"
)
# A file of the new engine that writes nothing on this computer though WRITES finds it, and why.
NOT_HERE: dict[str, str] = {
    "lib/claude_vm/fleet/hopkeys.py": "the Proxmox hosts' SSH host keys in the controller's fleet folder, by keep"
    " alone, on the control VM alone (L46d; L19c's round is its writer)",
    "lib/claude_vm/control/service/store.py": "the service's store and its backups, on the control VM alone (L3)",
    "lib/claude_vm/control/service/jobs.py": "a job's folder and its inputs, on the control VM alone (L5)",
    "lib/claude_vm/control/updater/updater.py": "a release's folder, the link to it, the mark of an update under way,"
    " the store put back from its copy and the key files sshd reads, by root on the control VM alone (L15, L34a)",
    "lib/claude_vm/control/keys/service.py": "the key holder's release log and its count of wrong unlocks, and"
    " through keys/store.py its store, on the control VM alone (L9)",
    "lib/claude_vm/control/keys/slots.py": "the machine slot's record and the key holder's drop-in, by root on the"
    " control VM alone (L12)",
    "lib/claude_vm/control/job/main.py": "a job's events, its exit record, the file for its unit's result, its home and"
    " its control directory, in its unit on the control VM alone (L13)",
    "lib/claude_vm/control/job/github.py": "gh's hosts.yml and its state in the job's private HOME, removed as the"
    " work ends, in its unit on the control VM alone (L28)",
    "lib/claude_vm/control/job/exit.py": "systemd's result into the file its job made for it, after its unit's stop on"
    " the control VM alone (L13)",
    "lib/claude_vm/control/service/starter.py": "which unit runs a job, and its exit record and last event once that"
    " unit is gone, in the job's folder on the control VM alone (L13)",
    "lib/claude_vm/control/handover.py": "an export's key holder's store, its mark and the service's store taken"
    " back, by root on the control VM alone (L24b)",
    "lib/claude_vm/control/keys/relay.py": "a VM's host key filed in the key holder's known-hosts file, on the control"
    " VM alone (L46b)",
    "lib/claude_vm/control/job/status_read.py": "the hop's public key and the hops' host keys in the read job's"
    " home, in its unit on the control VM alone (L46b)",
    "lib/claude_vm/control/job/reach.py": "a machine's host key under its identity, the hop's public key and its host's"
    " keys, and its reach's base run, in the job's home, in its unit on the control VM alone (L46c)",
    "lib/claude_vm/control/job/opening.py": "a fleet's home of the job's own, its record and its hosts' host.yml and"
    " anchors by their writers, which a run's files go to but for what a service verb keeps, and the run's base run, in"
    " the job's home, in its unit on the control VM alone (L46k)",
    "lib/claude_vm/control/job/prove.py": "an adopted machine's host key under its listed identity, in the proof job's"
    " home, in its unit on the control VM alone (L20f)",
    "lib/claude_vm/control/service/push.py": "the push's signing key, sealed into the credential store by the"
    " controller's role where none is, by root on the control VM alone (L43)",
}
# The launcher at the checkout's top, which is shell: MADE_BY reads it, WRITES does not.
LAUNCHER = REPO / "aw"
HELPER = "lib/claude_vm/guest/helper/"


def _engine() -> dict[str, str]:
    """The new engine's files, by their path in the checkout, with their text: every module of its subpackages (but the
    helper, which runs on a machine and writes there), secret.py, tools/aw and the launcher."""
    wanted = [where for name in NEW_MODULES for where in (f"lib/claude_vm/{name}", f"lib/claude_vm/{name}.py")]
    found = [path for path in repo_files(*wanted, untracked=True) if path.suffix == ".py"]
    texts = {str(path.relative_to(REPO)): path.read_text() for path in [*found, REPO / "tools" / "aw", LAUNCHER]}
    return {rel: text for rel, text in texts.items() if not rel.startswith(HELPER)}


def _writers(texts: dict[str, str]) -> set[str]:
    """The Python files among texts that write a file."""
    return {rel for rel, text in texts.items() if rel != "aw" and WRITES.search(text)}


def _made(texts: dict[str, str], pattern: str) -> set[str]:
    return {rel for rel, text in texts.items() if re.search(pattern, text)} - set(NOT_HERE)


def test_every_row_says_where_what_who_when_and_what_takes_it_out() -> None:
    ids = [row.id for row in ROWS]
    assert len(ids) == len(set(ids)), ids
    assert set(MADE_BY) <= set(ids)
    for row in ROWS:
        assert all(isinstance(getattr(row, field), str) and getattr(row, field) for field in FIELDS), row.id
        assert not re.search(r"/(?:Users|home)/", str(row)), "a path is said as ~/..., never a home's own"
        # A row is either built, with its sources, or names the card that builds it: never both, never neither.
        assert bool(row.sources) != bool(row.card), row.id
        assert all((REPO / source).is_file() for source in row.sources), row.id
        assert row.setting == "" or row.setting in {each.name for each in registry.rows()}, row.id
        assert row.where is None or row.where.__module__ == paths.__name__, row.id
    # Today's rows, each carried, and the report's own: the fleet's folder, the key file, the state folder's jobs, the
    # runs' text logs and the lock files, a run's directory, the settings' document an edit opens, the vault's document
    # and the shared control directory, which is Ansible's own.
    today = ["known_hosts", "vm_known_hosts", "ssh_config", "ssh_include", "data", "vscode_extension"]
    today += ["editor_records", "mcp", "sessions_dir"]
    assert ids[: len(today)] == today
    ours = ["fleet", "vault_key", "jobs", "computer", "logs", "locks", "run_dir", "settings_edit", "vault_edit"]
    ours += ["control_dir", "releases", "launcher", "controller_bootstrap", "export", "controller_devices"]
    ours += ["controller_join", "controller_exports"]
    assert ids[len(today) :] == ours
    assert controller_writes.ALSO


# The words CLAUDE.md's group names each of 2.x's rows by, as 2.x's list gave them (carried from its test when K26
# deleted the two): a row renamed or dropped from the group fails here.
INVARIANT = {
    "known_hosts": "`~/.ssh/known_hosts`",
    "vm_known_hosts": "`~/.ssh/agent-warehouse.known_hosts`",
    "ssh_config": "`~/.ssh/agent-warehouse.conf`",
    "ssh_include": "`Include`",
    "data": "`${XDG_DATA_HOME:-~/.local/share}/agent-warehouse/checkouts/<folder>-<cksum of its path>`",
    "vscode_extension": "`code --install-extension ms-vscode-remote.remote-ssh`",
    "editor_records": "the editor's own records of the windows it opens",
    "mcp": "`~/.claude.json`",
    "sessions_dir": "`destroy_sessions_dir`",
}


# The group's bold opening, from which it runs to the next group.
GROUP = "- **The product writes on this computer, outside the checkout, only what one list names.**"


def _group(text: str) -> str:
    """The group of CLAUDE.md that GROUP opens, up to the next group, its words joined by single spaces."""
    start = text.index(GROUP)
    end = text.find("\n- **", start + len(GROUP))
    return " ".join(text[start : end if end >= 0 else len(text)].split())


def test_claude_md_s_group_names_each_of_2x_s_rows_in_its_words() -> None:
    assert set(INVARIANT) <= {row.id for row in ROWS}
    group = _group((REPO / "CLAUDE.md").read_text())
    assert [id_ for id_, words in INVARIANT.items() if words not in group] == []
    # The group alone is read: a row's words elsewhere in the file are not the group's.
    assert "`destroy_sessions_dir`" not in _group(f"{GROUP} x\n- **Next.** `destroy_sessions_dir`\n")


def test_every_place_that_makes_a_row_s_write_is_one_of_its_sources() -> None:
    texts = _engine()
    by_id = {row.id: row for row in ROWS}
    for name, pattern in MADE_BY.items():
        made = _made(texts, pattern)
        assert made == set(by_id[name].sources), (name, "name each place in its row's sources, or the row is stale")


def test_every_file_of_the_engine_that_writes_is_the_source_of_a_row() -> None:
    texts = _engine()
    named = {source for row in ROWS for source in row.sources}
    assert _writers(texts) - named - set(NOT_HERE) == set(), "a write to a place no row names: give it its row"
    # And every source is a file of the new engine's.
    assert named <= set(texts), named - set(texts)


@pytest.mark.parametrize(
    "source",
    [
        'Path(where).write_text("x")',
        "where.write_bytes(b'x')",
        "os.replace(staged, where)",
        "store.replace(where, text)",
        "os.open(where, os.O_WRONLY | os.O_CREAT)",
        "os.open(where, os.O_WRONLY | os.O_APPEND)",
        "where.mkdir(parents=True)",
        "os.mkdir(where, 0o700)",
        "os.makedirs(where)",
        "tempfile.mkstemp(dir=where)",
        "tempfile.mkdtemp()",
        "os.symlink(a, b)",
        "where.symlink_to(a)",
        "os.rename(a, b)",
        "shutil.copy(a, b)",
        "shutil.move(a, b)",
        'open(where, "w")',
        "open(where, 'ab')",
        'open(where, mode="x")',
    ],
)
def test_the_scan_sees_each_way_to_write(source) -> None:
    assert _writers({"lib/claude_vm/engine/planted.py": source}) == {"lib/claude_vm/engine/planted.py"}


@pytest.mark.parametrize("source", ["open(where).read()", 'open(where, "r")', "where.read_text()", "os.path.exists(a)"])
def test_the_scan_takes_no_read_for_a_write(source) -> None:
    assert _writers({"lib/claude_vm/engine/planted.py": source}) == set()


def test_a_write_to_a_place_no_row_names_is_found() -> None:
    # A module of the engine that writes, with no row naming it, is what the scan exists for.
    texts = {**_engine(), "lib/claude_vm/engine/planted.py": "Path(where).write_text(text)\n"}
    named = {source for row in ROWS for source in row.sources}
    assert _writers(texts) - named - set(NOT_HERE) == {"lib/claude_vm/engine/planted.py"}


def test_the_rows_name_the_aliases_files_as_the_aliases_write_them() -> None:
    from claude_vm.engine import aliases

    files = aliases.Files.of({"HOME": "/x"}, Path("/x/state"))
    by_id = {row.id: row for row in ROWS}
    assert f"`~/.ssh/{files.config.name}`" == by_id["ssh_config"].path
    assert f"`~/.ssh/{files.known_hosts.name}`" == by_id["vm_known_hosts"].path
    assert f"`~/.ssh/{files.user.name}`" in by_id["ssh_include"].path
    assert Path(paths.user_home({"HOME": "/x"})) == files.config.parent.parent
