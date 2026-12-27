"""The tracked-file guard must catch every path .gitignore protects.

The guard is the backstop for `git add -f`, so a gap in it is a secret that
reaches a public repository. It was silently narrowed once already while
fixing a false positive on molecule/*/host_vars/localhost.yml: anchoring the
rules to inventory/ and the repository root let playbooks/group_vars/all/vault.yml
and inventory/prod/hosts.yml through. That is why both directions are asserted
here, and why MUST_BLOCK lists paths at every depth Ansible loads from.
"""

from __future__ import annotations

import functools
import json
import re
import string
import subprocess
from pathlib import Path

import pytest
import tomllib
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st

REPO = Path(__file__).resolve().parents[2]
GUARD = REPO / "tests" / "check_no_local_files.sh"

# One path or more for each alternative of each rule of the guard, at every depth Ansible loads from, and the near
# misses of each exemption, which would come in if one widened: kept as rows, so that a rule narrowed or dropped from
# the guard fails here whatever the property below draws from the rules as they are.
MUST_BLOCK = [
    "inventory/hosts.yml",
    "inventory/hosts.yaml",
    "inventory/proxmox.yml",
    "inventory/pve.proxmox.yml",
    "inventory/group_vars/all/vault.yml",
    "inventory/group_vars/all/local.yml",
    "inventory/group_vars/all/secrets.yml",
    "inventory/group_vars/all/vault.json",
    "inventory/group_vars/local.yml",
    "inventory/group_vars/vault.yml",
    "inventory/group_vars/prod/local.yaml",
    # The scratch file an aw settings write leaves for a moment, and an editor's swap file of the vault.
    "inventory/group_vars/all/.local.yml.k2x9q1.tmp",
    "inventory/group_vars/all/.vault.yml.swp",
    "inventory/host_vars/pve.yml",
    "inventory/prod/host_vars/vm1.yml",
    "inventory/prod/hosts.ini",
    "inventory/hosts.ini",
    # Extensionless, as Ansible's own vault docs name it; Ansible loads it.
    "inventory/group_vars/all/vault",
    # Backups are not loaded, but carry the same values.
    "inventory/hosts.yml.bak",
    "inventory/group_vars/all/vault.yml.bak",
    # A second inventory. ansible.cfg points at the whole inventory/ directory,
    # which Ansible parses recursively, so its hosts file is read even without
    # -i; its group_vars/ load with -i inventory/prod.
    "inventory/prod/hosts.yml",
    "inventory/prod/hosts.yaml",
    "inventory/prod/hosts",
    # The community.proxmox inventory plugin's config, loaded from any depth
    # like the hosts file beside it; it carries the URL and usually the token.
    "inventory/prod/proxmox.yml",
    "inventory/prod/pve.proxmox.yaml",
    # The group_vars/ exemption for a vars file named proxmox.yml must not widen
    # to a vault file with that suffix, nor reach host_vars/.
    "inventory/group_vars/all/vault-proxmox.yml",
    "inventory/host_vars/proxmox.yml",
    "inventory/prod/group_vars/all/vault.yml",
    "inventory/prod/group_vars/all/local.yml",
    "inventory/prod/.vault_pass",
    # Every playbook in playbooks/ loads group_vars/ and host_vars/ beside it.
    "playbooks/group_vars/all/vault.yml",
    "playbooks/group_vars/all/local.yml",
    "playbooks/group_vars/claude_vms/secret.json",
    "playbooks/host_vars/alpha.yml",
    "playbooks/hosts.yml",
    "playbooks/.env",
    # deploy.yml is at the repo root, so Ansible loads these.
    "hosts.yml",
    "group_vars/all/vault.yml",
    "group_vars/all/local.yml",
    "group_vars/claude_vms/secret.json",
    "group_vars/vault/main.yml",
    "host_vars/pve.yml",
    "vault.yml",
    # Loadable from anywhere with vars_files, include_vars or -e @file.
    "playbooks/vault.yml",
    "playbooks/local.yml",
    "vars/secrets.yml",
    # The fixture exemption covers Molecule's host_vars, not its group_vars.
    "molecule/system/group_vars/all/vault.yml",
    ".vault_pass",
    ".vault_pass.txt",
    ".env",
    ".env.local",
    # The checkout's other hosts: each one's address, settings and vault, and the current host's name.
    "hosts/current",
    "hosts/nuc/hosts.yml",
    "hosts/nuc/group_vars/all/local.yml",
    "hosts/nuc/group_vars/all/vault.yml",
    "hosts/nuc/notes.txt",
    "hosts/.checked.json",
    # The certificate aw init keeps names the host and its address.
    "inventory/proxmox-trust.pem",
    "hosts/nuc/proxmox-trust.pem",
    "inventory/prod/proxmox-trust.pem",
    # Run logs name the Proxmox host and every VM by address.
    ".logs/20261007-203015-deploy.log",
    ".logs/notes.txt",
    "roles/common/.logs/20261007-203015-molecule.log",
    "ansible.log",
    "molecule/system/verify.log",
    # Sessions aw destroy saved hold whatever their tools printed.
    ".sessions/alpha-20261023-153000/projects/-home-dev-projects-demo/0a608ad8-1b2c-4d3e-8f90-123456789abc.jsonl",
    ".sessions/alpha-20261023-153000/sessions.json",
    # aw status's report names every VM by address.
    ".cache/status/20261025-143200.json",
    # A run in parts' state names every VM by address, as its reports do.
    ".cache/live/20261026-131050-init.json",
    # The run lock names a process here; an MCP job's output, every VM by address.
    ".cache/run.lock",
    ".cache/mcp/jobs/3f9c0a1b2c3d4e5f/output.txt",
    ".cache/golden/known_hosts-0123456789ab",
    # A certificate a run of aw init was checked against names the host's address.
    ".cache/init/proxmox-trust.pem",
    # The new engine's home in a checkout: the fleet's files and secrets, the key that opens them, the computer's own
    # settings, the state of its runs; at any depth.
    ".aw/vault-key",
    ".aw/client.yml",
    ".aw/fleet/settings.yml",
    ".aw/fleet/vault.age",
    ".aw/fleet/fleet.json",
    ".aw/fleet/machines.yml",
    ".aw/fleet/hosts/nuc/settings.yml",
    ".aw/state/jobs/0123456789abcdef/job.json",
    ".aw/state/locks/fleet.lock",
    "tests/unit/.aw/vault-key",
    # The machines the owner lists by hand, each by its address: at any depth, and an editor's swap file beside it.
    "lib/.aw/fleet/machines.yml",
    ".aw/fleet/.machines.yml.swp",
    # The new engine's key and any age file, by name, wherever a fleet's home lies: an AGENT_WAREHOUSE_HOME inside a
    # project, or the installed program's data folder under a repository (review 325's M3).
    "vault-key",
    "fleet-home/vault-key",
    "vault.age",
    "fleet-home/fleet/vault.age",
    "backup/secrets.age",
    # Claude Code's local settings hold what one person approved, and a session's worktree is a checkout of its own;
    # at any depth. So is every other file of Claude Code's under .claude/ but the project's settings, its rules and
    # its skills, and a file of a folder in the rules' or none of theirs: near misses of what is allowed. A rules file
    # named as a secret is, with a dot before it, refused all the same, and so is a skill's folder; a skill is its
    # SKILL.md alone, one folder down.
    ".claude/settings.local.json",
    ".claude/scheduled_tasks.lock",
    ".claude/worktrees.md",
    ".claude/rules/sub/x.md",
    ".claude/rules/x.txt",
    ".claude/rules/.env.md",
    ".claude/rules/.vault_pass.md",
    ".claude/skills/SKILL.md",
    ".claude/skills/x.md",
    ".claude/skills/verify/notes.md",
    ".claude/skills/verify/sub/SKILL.md",
    ".claude/skills/.env/SKILL.md",
    "lib/.claude/skills/verify/SKILL.md",
    "lib/.claude/settings.json",
    "lib/.claude/rules/x.md",
    ".claude/worktrees/a39-repo-settings/CLAUDE.md",
    ".claude/worktrees/a39-repo-settings/.claude/settings.json",
    "lib/.claude/settings.local.json",
    "lib/.claude/worktrees/a39-repo-settings/CLAUDE.md",
    # Working documents beside the wiki name the Proxmox host and the VMs,
    # whatever they are called, and so does a review's source directory.
    "docs/plan-github-auth-2026-10-08.md",
    "docs/review-wiki-2026-10-12.html",
    "docs/review-wiki-2026-10-12.src/findings.py",
    "docs/live-smoke-feat-tailscale-2026-10-11.html",
    "docs/smoke-v5.md",
    "docs/notes.md",
    # A secret dropped into a wiki folder is not a page.
    "docs/guides/vault.yml",
    "docs/reference/hosts.yml",
    # The extract of Proxmox's API schema, Proxmox's own (§11.4).
    "tests/unit/pve_schema.json",
    # An alternative no row above holds alone: a second inventory's .ini, any file of init's, an exact local or secret
    # name, and a vault file of any suffix outside group_vars/.
    "inventory/prod/site.ini",
    ".cache/init/notes.txt",
    "local.yml",
    "playbooks/vault-prod.yml",
    "vars/secret.json",
    # And one for each alternative within a rule: the other suffixes a hosts file or a vault file outside group_vars/
    # may have, a secret file in a group_vars tree, a hosts folder in an inventory and a host's folder of host_vars,
    # a run log in a folder below the top, and a secret beside a template or in the wiki's stylesheets.
    "vars/secrets.yaml",
    "inventory/group_vars/all/secret-proxmox",
    "playbooks/hosts.json",
    "playbooks/hosts.ini",
    "hosts.yaml",
    "inventory/prod/hosts/main.yml",
    "inventory/host_vars/pve/main.yml",
    "roles/common/.logs/notes.txt",
    ".env.example.local",
    "docs/stylesheets/vault.yml",
    # A template's name takes nothing out of the fleet's home, a run's logs, another host's folder, a saved session or
    # a cache of reads, which .gitignore ignores whole, at every depth it does; nor out of host_vars/.
    ".aw/x.example",
    ".aw/fleet/settings.yml.example",
    "lib/.aw/x.example",
    ".logs/a.example",
    "roles/common/.logs/a.example",
    "hosts/x.example",
    "hosts/nuc/vault.yml.example",
    ".sessions/alpha/x.example",
    ".cache/status/x.example",
    ".cache/live/x.example",
    ".cache/mcp/x.example",
    ".cache/init/x.example",
    ".cache/golden/x.example",
    "host_vars/pve.yml.example",
    "inventory/host_vars/x.example",
]


MUST_ALLOW = [
    # Committed templates carry no real values, in a folder a rule names too, but those no exemption reaches.
    ".env.example",
    "inventory/hosts.yml.example",
    # Tracked test fixtures that merely live in a host_vars directory.
    "molecule/system/host_vars/localhost.yml",
    "molecule/system/host_vars/claude-dev.yml",
    "molecule/system/group_vars/all/defaults.yml",
    "molecule/system/group_vars/all/fake_api.yml",
    # Each area's rules for Claude Code beside CLAUDE.md, tracked as the shared settings are, and a skill.
    ".claude/rules/engine.md",
    ".claude/skills/verify-control-grants/SKILL.md",
    # The code that reads hosts/: only the folder at the top is.
    "lib/claude_vm/hosts/model.py",
    # A split-out defaults file is not the proxmox inventory plugin's config:
    # Ansible skips group_vars/ and host_vars/ when it walks inventory/.
    "inventory/group_vars/all/proxmox.yml",
    "inventory/prod/group_vars/all/proxmox.yml",
    # "local" begins ordinary names; only exact names are blocked outside group_vars/.
    "roles/common/tasks/locale.yml",
    "roles/common/templates/local-bin-path.sh.j2",
    "roles/tailscale/defaults/main.yml",
    "roles/tailscale/vars/main.yml",
    "playbooks/system.yml",
    "tox.ini",
    "README.md",
    # The new engine's program and the module that says where its home is: no .aw/ folder.
    "tools/aw",
    "lib/claude_vm/fleet/paths.py",
    "tests/unit/test_aw_fleet_paths.py",
    # The reader of the machines the owner lists, and its test: no .aw/ folder.
    "lib/claude_vm/fleet/machines.py",
    "tests/unit/test_aw_machines_file.py",
    # Near misses of .aw/: a pattern any broader blocks these.
    ".awx/README.md",
    "lib/claude_vm/fleet/notes.aw",
    # Near misses of the key's name and of an age file: the module that reads the key, and names that only begin so.
    "lib/claude_vm/fleet/vaultkey.py",
    "tests/unit/vault-key.txt",
    "tests/unit/vault-keys/README.md",
    "roles/common/templates/usage.j2",
    "tests/unit/message.age.txt",
    # The project's own Claude Code settings, which every session in the checkout reads, and a template beside the
    # local ones, exempt as every .example is.
    ".claude/settings.json",
    ".claude/settings.local.json.example",
    # The wiki.
    "docs/README.md",
    "docs/guides/vms.md",
    "docs/reference/roles/common.md",
    "docs/architecture/roles.md",
    "docs/stylesheets/extra.css",
    # The script that makes it, beside it.
    "tests/unit/pve_schema.py",
]


def _guard_list(name: str) -> list[str]:
    """The regular expressions of the guard's bash array name, as it joins them."""
    text = GUARD.read_text()
    start = text.index(f"\n{name}=(\n")
    body = text[start : text.index("\n)\n", start)]
    return [line.strip()[1:-1] for line in body.splitlines() if line.strip().startswith("'")]


# A relative path of the repository's: no leading or doubled slash, no . or .. part, no folder alone.
PATH_CHARACTERS = string.ascii_letters + string.digits + "._-/"


def _a_path(text: str) -> bool:
    return (
        bool(text)
        and not text.startswith("/")
        and not text.endswith("/")
        and "//" not in text
        and not ({".", ".."} & set(text.split("/")))
    )


ALLOWED, WHOLE = _guard_list("allowed"), _guard_list("whole")
# The folders .gitignore takes back whole (a !folder/ line), where a file the guard refuses may not be ignored:
# docs/guides/notes.txt, molecule/x/host_vars/a.txt. Each glob as a regular expression of a path's start.
TAKEN_BACK = [
    re.escape(line[1:].strip("/")).replace(r"\*", "[^/]*").replace(r"\[!", "[^").replace(r"\]", "]") + "/"
    for line in (REPO / ".gitignore").read_text().splitlines()
    if line.startswith("!") and line.endswith("/")
]


def _exempted(path: str) -> bool:
    """Whether an exemption of the guard's, in none of the folders no exemption reaches, or a folder .gitignore takes
    back, lets path in."""
    exempt = any(re.search(rule, path) for rule in ALLOWED) and not any(re.search(rule, path) for rule in WHOLE)
    return exempt or any(re.match(folder, path) for folder in TAKEN_BACK)


# The paths a rule of the guard names that no exemption and no folder .gitignore takes back lets in: there the guard
# refuses and git ignores each, so neither is load-bearing alone. Elsewhere the rows above and their two tests hold
# each side.
GUARDED = st.one_of(
    [st.from_regex(rule, alphabet=PATH_CHARACTERS).filter(_a_path) for rule in _guard_list("patterns")]
).filter(lambda path: not _exempted(path))


@given(st.lists(GUARDED, min_size=1, max_size=20, unique=True))
@settings(max_examples=20)
def test_each_path_the_guard_refuses_git_ignores_among_the_paths_its_rules_name(paths):
    """Any path a rule of the guard names, that no exemption takes back, is refused and ignored by .gitignore: each
    rule has its counterpart there. Twenty examples of 20 paths, each two processes, the guard and git check-ignore."""
    refused = set(_leaked(*paths))
    ignored = subprocess.run(
        ["git", "-c", "core.excludesFile=/dev/null", "check-ignore", "--no-index", "--stdin"],
        cwd=REPO,
        input="\n".join(paths),
        capture_output=True,
        text=True,
        check=False,
    )
    assert ignored.returncode in (0, 1), ignored.stderr
    assert refused == set(paths), sorted(set(paths) - refused)
    assert refused <= set(ignored.stdout.splitlines()), sorted(refused - set(ignored.stdout.splitlines()))


def run_guard(paths: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(GUARD), "--stdin"],
        input="\n".join(paths),
        capture_output=True,
        text=True,
        check=False,
    )


@functools.cache
def _leaked(*paths: str) -> list[str]:
    """The paths the guard reports of these, each line its own: one run for every path of a list. The guard greps
    each line alone, so a path is caught in a list exactly as on its own."""
    result = run_guard(list(paths))
    lines = result.stdout.splitlines()
    if result.returncode == 0:
        assert lines == [], result.stdout
        return []
    assert result.returncode == 1 and lines[-1].startswith("::error::"), result.stdout + result.stderr
    return lines[:-1]


def is_gitignored(path: str) -> bool:
    # Only the repository's own .gitignore: a developer's global excludes file
    # must not decide whether this test passes.
    return (
        subprocess.run(
            ["git", "-c", "core.excludesFile=/dev/null", "check-ignore", "-q", "--no-index", path],
            cwd=REPO,
            check=False,
        ).returncode
        == 0
    )


@pytest.mark.parametrize("path", MUST_BLOCK)
def test_guard_blocks_environment_specific_files(path):
    assert path in _leaked("README.md", *MUST_BLOCK), f"{path} was not caught by the guard"


@pytest.mark.parametrize("path", MUST_ALLOW)
def test_guard_allows_committed_files(path):
    leaked = _leaked(*MUST_ALLOW)
    assert path not in leaked, f"{path} was wrongly flagged:\n{leaked}"


def test_guard_reports_every_leak_not_just_the_first():
    # Each line by itself, in the order given, and nothing else: the allowed README.md among them is not one.
    assert _leaked("README.md", *MUST_BLOCK) == MUST_BLOCK


def test_guard_passes_on_the_real_repository():
    result = subprocess.run(["bash", str(GUARD)], cwd=REPO, capture_output=True, text=True, check=False)
    assert result.returncode == 0, f"tracked files flagged:\n{result.stdout}"


def test_every_blocked_path_is_also_gitignored():
    """The guard and .gitignore must agree, or one of them is load-bearing alone."""
    not_ignored = [path for path in MUST_BLOCK if not is_gitignored(path)]
    assert not not_ignored, f"guarded but not gitignored: {not_ignored}"


def test_no_allowed_path_is_gitignored():
    """A pattern broad enough to swallow a fixture needs its re-include in .gitignore too."""
    ignored = [path for path in MUST_ALLOW if is_gitignored(path)]
    assert not ignored, f"allowed by the guard but gitignored: {ignored}"


def test_no_tracked_file_is_gitignored():
    result = subprocess.run(
        ["git", "ls-files", "--cached", "--ignored", "--exclude-per-directory=.gitignore"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
    )
    assert not result.stdout, f"tracked but gitignored:\n{result.stdout}"


def test_the_shared_settings_deny_reading_the_vaults_and_ask_before_a_push_or_a_release():
    """.claude/settings.json is the one file of Claude Code's settings the checkout carries, read by every session
    started in it. A Read deny holds the Edit and Write tools and the cat, head and tail Claude Code recognises on the
    same path, but no grep -r over a folder above the file and no script that opens it: the vaults stay encrypted at
    rest, and this is a second wall, never the first. An ask before a push, a pull request or a release keeps
    anything from leaving the machine on a session's say."""
    assert json.loads((REPO / ".claude" / "settings.json").read_text()) == {
        "permissions": {
            "deny": [
                "Read(//**/vault.yml)",
                "Read(//**/vault.age)",
                "Read(//**/vault-key)",
                "Read(//**/.vault_pass*)",
            ],
            "ask": ["Bash(git push *)", "Bash(gh pr create *)", "Bash(gh release *)"],
        }
    }


def test_the_file_map_names_the_shared_settings_by_its_path():
    """The file map's own test names a file by its name alone, and settings.json is named there for another file."""
    text = (REPO / "docs" / "architecture" / "file-map.md").read_text()
    assert re.search(r"^\.claude/settings\.json +\S", text, re.M)


GITLEAKS = tomllib.loads((REPO / ".gitleaks.toml").read_text())
SESSION_RULES = {"claude-code-session-link", "claude-session-trailer"}
# Made of pieces, so that no file of the tree holds one for CI's scan of the tree to find.
LINK = "https://claude.ai/code/" + "session_" + "01SampleOnlyNotReal"
TRAILER = "Claude-" + "Session: " + LINK


def _fired(text: str) -> set[str]:
    """The session rules of .gitleaks.toml that find something in text: each rule's pattern, which Go's RE2 and
    Python's re read alike, on a text that holds one of its keywords, as gitleaks reads only such a text."""
    return {
        rule["id"]
        for rule in GITLEAKS["rules"]
        if rule["id"] in SESSION_RULES
        and any(word in text.lower() for word in rule["keywords"])
        and re.search(rule["regex"], text)
    }


def test_the_session_rules_are_gitleaks_own_and_its_default_rules_stay():
    assert GITLEAKS["extend"] == {"useDefault": True}
    assert {rule["id"] for rule in GITLEAKS["rules"]} == SESSION_RULES


# Each case named by its id: a sample in a test's ID would reach tests/unit/durations.json, which CI's tree scan reads.
@pytest.mark.parametrize(
    ("text", "fired"),
    [
        pytest.param(f"Notes of the run: {LINK}\n", {"claude-code-session-link"}, id="a-file-s-link"),
        pytest.param(
            f"a change\n\n{TRAILER}\n", {"claude-code-session-link", "claude-session-trailer"}, id="a-file-s-trailer"
        ),
        # A commit message, as CI hands gitleaks each one: its hash, then its message.
        pytest.param(
            f"0123abcd\nfeat(x): a change\n\nBody.\n\nCo-Authored-By: Claude <noreply@anthropic.com>\n{TRAILER}\n",
            {"claude-code-session-link", "claude-session-trailer"},
            id="a-message-s-trailer",
        ),
        pytest.param(f"0123abcd\nfix: as {LINK} said\n", {"claude-code-session-link"}, id="a-message-s-link"),
        pytest.param(
            "see https://Claude.AI/Code/" + "Session_01SampleOnlyNotReal\n",
            {"claude-code-session-link"},
            id="a-link-in-capitals",
        ),
        pytest.param(
            "0123abcd\nfix: a change\n\n  claude-session : 01SampleOnlyNotReal\n",
            {"claude-session-trailer"},
            id="a-trailer-in-lower-case-indented",
        ),
        # Never a plain link to claude.ai, the link's prefix as a page names the rule, or a trailer named mid-line.
        pytest.param("https://claude.ai/\nhttps://claude.ai/code\nhttps://claude.ai/code/\n", set(), id="plain-links"),
        pytest.param(
            "the rule refuses claude.ai/code/session_ and a `Claude-" + "Session:` trailer\n",
            set(),
            id="the-rule-named",
        ),
        pytest.param(
            "0123abcd\nfeat: a change\n\nCo-Authored-By: Claude <noreply@anthropic.com>\n", set(), id="a-co-author"
        ),
    ],
)
def test_gitleaks_refuses_a_claude_code_session_named_in_a_file_or_a_commit_message(text, fired):
    """The owner's rule: no commit, file or message names a Claude Code session, by its link or a Claude-Session
    trailer, whatever a tool suggests. CI's tree scan reads the files, its commit scan each commit's patch and, piped
    to gitleaks' stdin under these two rules alone, its message (ci.yml, test_ci.py)."""
    assert _fired(text) == fired


@pytest.mark.parametrize(
    "path",
    [
        ".gitleaks.toml",
        "CLAUDE.md",
        *sorted(str(path.relative_to(REPO)) for path in (REPO / ".claude" / "rules").rglob("*.md")),
        "docs/architecture/security-model.md",
        ".github/workflows/ci.yml",
    ],
)
def test_the_files_that_name_the_session_rules_are_not_refused_by_them(path):
    assert _fired((REPO / path).read_text()) == set()


# Card K26: what playbooks/ and filter_plugins/ may hold. Layer 1's plays, which the engine runs on a machine, and what
# they import; what the cutover's "Not removed" list names; and what a row of its "What this workstream removes" names,
# with the card that removes it, none since K29 deleted configure.yml, the last. A file in neither is one nobody named,
# and fails: any file of filter_plugins/, whose adapters card K28 made one,
# lib/claude_vm/guest/ansible/filter_plugins/aw_filters.py.
LAYER_1 = ("playbooks/system.yml", "playbooks/generalize.yml")
NOT_REMOVED = ("playbooks/tasks/remote_tmp.yml", "playbooks/tasks/golden_generalize.yml", "playbooks/files/")
REMOVED_BY: dict[str, str] = {}
# Kept by a reader of the engine's, and named in neither list: each with its reader. None since K28a moved aw code's
# modules and the session notes' template into lib/claude_vm/guest/helper/ (MOVED_K28A).
NAMED_NOWHERE: dict[str, str] = {}


def _imported(path: str) -> set[str]:
    """What the play or task file at path imports or includes, by its path from the checkout's top, and theirs."""
    found: set[str] = set()
    pending = [path]
    while pending:
        here = pending.pop()
        found.add(here)
        listed: list[object] = [yaml.safe_load((REPO / here).read_text())]
        while listed:
            node = listed.pop()
            if isinstance(node, list):
                listed += node
            elif isinstance(node, dict):
                for key, value in node.items():
                    if isinstance(value, str) and key.rsplit(".", 1)[-1] in ("import_tasks", "include_tasks"):
                        beside = Path(here).parent / value
                        where = beside if (REPO / beside).is_file() else Path("playbooks") / value
                        if where.as_posix() not in found:
                            pending.append(where.as_posix())
                    else:
                        listed.append(value)
    return found


def _named(path: str, allowed: set[str]) -> bool:
    return any(path == each or (each.endswith("/") and path.startswith(each)) for each in allowed)


def test_playbooks_and_filter_plugins_hold_only_layer_1_s_files_and_those_the_cutover_names():
    listed = subprocess.run(
        ["git", "ls-files", "-z", "playbooks", "filter_plugins"], cwd=REPO, capture_output=True, text=True, check=True
    ).stdout
    tracked = set(filter(None, listed.split("\0")))
    layer_1 = {each for play in LAYER_1 for each in _imported(play)}
    assert {"playbooks/tasks/remote_tmp.yml", "playbooks/tasks/golden_identity.yml"} <= layer_1, layer_1
    allowed = layer_1 | set(NOT_REMOVED) | set(REMOVED_BY) | set(NAMED_NOWHERE)
    assert sorted(path for path in tracked if not _named(path, allowed)) == [], "a file nobody named"
    # And each named file is there: a name left after its file went would allow a file of that name back unsaid.
    assert sorted(each for each in allowed if not each.endswith("/") and each not in tracked) == []


def test_a_file_under_playbooks_nobody_named_is_found():
    allowed = {each for play in LAYER_1 for each in _imported(play)} | set(NOT_REMOVED) | set(REMOVED_BY)
    assert not _named("playbooks/tasks/vm_route.yml", allowed) and not _named("playbooks/new.yml", allowed)
    assert _named("playbooks/files/claude-start.sh", allowed) and not _named("filter_plugins/text.py", allowed)
