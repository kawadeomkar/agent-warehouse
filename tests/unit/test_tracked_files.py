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
import subprocess
from pathlib import Path

import pytest
import tomllib
import yaml

REPO = Path(__file__).resolve().parents[2]
GUARD = REPO / "tests" / "check_no_local_files.sh"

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
]

MUST_ALLOW = [
    # Committed templates carry no real values.
    ".env.example",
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


# What K24 deleted, each by its path from the checkout's top: the sign-in, editor and destroy plays, their task files
# and variables, the fetch module and two filter plugins, the three playbook scenarios, and the 2.x tests that held
# them. A folder is every path under it.
_PLAYS = ("claude_login", "github_login", "tailscale_login", "login", "code", "destroy")
_TASKS = (
    *("sign_in_failed", "sign_in_held", "editor_open", "vscode_check", "zed_check", "session_read", "session_save"),
    *("session_write", "vm_stop", "claude_config_read", "claude_config_write", "repo_match", "repo_read", "repo_write"),
)
_TESTS = (
    *("sign_in_plays", "claude_login", "code_session", "release", "session_notes", "session_handoff"),
    "claude_config",
)
DELETED = (
    *(f"playbooks/{name}.yml" for name in _PLAYS),
    *(f"playbooks/tasks/{name}.yml" for name in _TASKS),
    *(f"playbooks/vars/{name}.yml" for name in ("sign_in", "vscode")),
    "playbooks/library/claude_sessions_fetch.py",
    "filter_plugins/claude_config.py",
    "tests/molecule/fake_anthropic_api.py",
    *(f"molecule/{name}/" for name in ("configure", "image", "provision")),
    *(f"tests/unit/test_{name}.py" for name in _TESTS),
)


def _naming(deleted: tuple[str, ...]) -> re.Pattern[str]:
    """A path of deleted named from the checkout's top: never the tail of a longer path (/r/playbooks/code.yml, a run's
    file in a test's events) nor the start of a longer name, and a folder by its name, with or without its last /. A
    full stop after it ends a sentence."""
    paths = "|".join(re.escape(path.rstrip("/")) for path in deleted)
    return re.compile(rf"(?<![\w./-])(?:{paths})(?![\w-]|\.\w)")


def _names_a_deleted_path(texts: dict[str, str], deleted: tuple[str, ...]) -> dict[str, list[str]]:
    """Each file of texts that names a path of deleted, with the paths it names."""
    naming = _naming(deleted)
    return {path: sorted(set(found)) for path, text in texts.items() if (found := naming.findall(text))}


def _tracked_texts() -> dict[str, str]:
    """Every tracked file's text, but this one, which names the deleted paths to look for them."""
    listed = subprocess.run(["git", "ls-files", "-z"], cwd=REPO, capture_output=True, text=True, check=True).stdout
    texts = {}
    for path in filter(None, listed.split("\0")):
        file = REPO / path
        if path == "tests/unit/test_tracked_files.py" or not file.is_file():
            continue
        try:
            texts[path] = file.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
    return texts


def test_no_tracked_file_names_a_path_k24_deleted():
    """Card K24: a file left naming a deleted play, task file, module, scenario or test points at nothing."""
    texts = _tracked_texts()
    assert not set(texts) & {path for path in texts if path.startswith(DELETED)}, "a deleted path is tracked again"
    assert _names_a_deleted_path(texts, DELETED) == {}


@pytest.mark.parametrize(
    ("text", "named"),
    [
        ("runs playbooks/code.yml once", ["playbooks/code.yml"]),
        ("`molecule/provision/fleet.yml`", ["molecule/provision"]),
        ("the scenario molecule/image.", ["molecule/image"]),
        ("see tests/unit/test_release.py::test_x", ["tests/unit/test_release.py"]),
        # The tail of another path, a longer name, and a path that only starts the same are no deleted path's.
        ('{"file": "/r/playbooks/code.yml"}', []),
        ("roles/x/playbooks/code.yml", []),
        ("playbooks/code.yml.example", []),
        ("playbooks/code_more.yml", []),
        ("molecule/images/", []),
        ("tests/unit/test_release.py_old", []),
        ("tests/unit/test_aw_release.py", []),
    ],
)
def test_the_scan_finds_a_deleted_path_only_where_it_is_named(text, named):
    assert _names_a_deleted_path({"f": text}, DELETED) == ({"f": named} if named else {})


# What K25 deleted, each by its path from the checkout's top: deploy.yml, the provisioning, discovery, template and
# golden plays, their task files, the two Proxmox roles and their reference pages, the golden's filter plugin, the two
# scenario task files only the proxmox_vm role's scenario read, and the 2.x tests that held them.
_PLAYS_K25 = ("provision", "discover", "template", "golden", "golden_build")
_TASKS_K25 = (
    *("cluster_vms", "default_name_1x", "vm_addresses", "vm_names", "vms_requested", "vm_marks", "vpn_apply"),
    "vpn_members",
)
_TESTS_K25 = (
    *("vm_names", "vm_size", "vm_repos", "golden_play", "golden_proxmox", "pool", "proxmox_vm_absent", "ratchets"),
    *("deploy_report", "configure_tags"),
)
DELETED_K25 = (
    "deploy.yml",
    *(f"playbooks/{name}.yml" for name in _PLAYS_K25),
    *(f"playbooks/tasks/{name}.yml" for name in _TASKS_K25),
    *(f"roles/{name}/" for name in ("proxmox_vm", "proxmox_template")),
    *(f"docs/reference/roles/{name}.md" for name in ("proxmox_vm", "proxmox_template")),
    "filter_plugins/golden.py",
    *(f"tests/molecule/{name}.yml" for name in ("prepare_pve", "pve_vm")),
    *(f"tests/unit/test_{name}.py" for name in _TESTS_K25),
)


def test_no_tracked_file_names_a_path_k25_deleted():
    """Card K25: a file left naming a deleted play, task file, role, plugin or test points at nothing. The files K26
    and K27 deleted, which landed with it, were the last to name one."""
    texts = _tracked_texts()
    assert not set(texts) & {path for path in texts if path.startswith(DELETED_K25)}, "a deleted path is tracked again"
    assert _names_a_deleted_path(texts, DELETED_K25) == {}


@pytest.mark.parametrize(
    ("text", "named"),
    [
        ("`just lint` checks deploy.yml", ["deploy.yml"]),
        ("roles/proxmox_vm/tasks/present.yml", ["roles/proxmox_vm"]),
        ("see docs/reference/roles/proxmox_template.md.", ["docs/reference/roles/proxmox_template.md"]),
        # The role's name, a longer name, another folder's file and the play kept are no deleted path's.
        ("the proxmox_vm role, its proxmox_vm_disk", []),
        ("roles/proxmox_vm_extra/", []),
        ("molecule/x/deploy.yml", []),
        ("deploy.yml.example", []),
        ("playbooks/system.yml", []),
    ],
)
def test_the_k25_scan_finds_a_deleted_path_only_where_it_is_named(text, named):
    assert _names_a_deleted_path({"f": text}, DELETED_K25) == ({"f": named} if named else {})


# What K26 deleted, each by its path from the checkout's top: first-run setup's plays, their inventory, variables and
# task files, the SSH-config and route task files and plays, the two action plugins, 2.x's list of the writes on the
# computer, the filters only those plays called, the hand-written access script, and the 2.x tests that held them.
# Each file by its own path, so that a test's own tree may still plant one beside a play (test_aw_layer1_ratchet.py's
# actions, test_aw_fleet_passthrough.py's vars_files).
_TASKS_K26 = (
    *("init_access", "init_access_choose", "init_ask", "init_choose", "init_local_setting", "ssh_config", "host_keys"),
    *("vm_route", "vm_route_held"),
)
_TESTS_K26 = (
    *("init_settings", "init_check", "init_local_setting", "ssh_config", "host_keys", "vm_route", "proxmox_access"),
    "controller_writes",
)
DELETED_K26 = (
    *(f"playbooks/{name}.yml" for name in ("init_settings", "init_check", "ssh_config")),
    "playbooks/inventory/init.yml",
    *(f"playbooks/vars/{name}.yml" for name in ("init", "controller_writes")),
    *(f"playbooks/tasks/{name}.yml" for name in _TASKS_K26),
    *(f"playbooks/action_plugins/{name}.py" for name in ("ask", "vm_route")),
    "filter_plugins/settings.py",
    "tools/proxmox-access.sh",
    *(f"tests/unit/test_{name}.py" for name in _TESTS_K26),
)


def test_no_tracked_file_names_a_path_k26_deleted():
    """Card K26: a file left naming a deleted play, task file, plugin, script or test points at nothing. The files K27
    deleted, which landed with it, were the last to name one."""
    texts = _tracked_texts()
    assert not set(texts) & set(DELETED_K26), "a deleted path is tracked again"
    assert _names_a_deleted_path(texts, DELETED_K26) == {}


@pytest.mark.parametrize(
    ("text", "named"),
    [
        ("runs playbooks/init_check.yml", ["playbooks/init_check.yml"]),
        ("`tools/proxmox-access.sh --pool`", ["tools/proxmox-access.sh"]),
        ("the list, playbooks/vars/controller_writes.yml.", ["playbooks/vars/controller_writes.yml"]),
        # A play's own folder planted in a test's tree, the engine's access script and the engine's test are not.
        ("playbooks/action_plugins/normal.py", []),
        ("playbooks/vars/more.yml", []),
        ("lib/claude_vm/pve/script.py", []),
        ("tests/unit/test_aw_controller_writes.py", []),
    ],
)
def test_the_k26_scan_finds_a_deleted_path_only_where_it_is_named(text, named):
    assert _names_a_deleted_path({"f": text}, DELETED_K26) == ({"f": named} if named else {})


# What K27 deleted, each by its path from the checkout's top: the Ansible live engine and its callback, the settings,
# hosts and vault adapters over the inventory, the inventory's files, the 2.x tools that read them, and the 2.x tests
# that held them. The inventory's files each by its own path, so that a test's own tree may still plant an inventory/
# folder (test_ansible_config.py's); the person's own files there were never tracked.
_LIB_K27 = ("plugin", "vault", "wiring", "status/settings", "hosts/resolve", "hosts/setup", "hosts/layout")
_TESTS_K27 = ("vault", "attention_callback", "settings", "aw_fleet_registry_today", "hosts")
DELETED_K27 = (
    "callback_plugins/agent_warehouse.py",
    "inventory/controller.yml",
    "inventory/hosts.yml.example",
    *(f"inventory/group_vars/all/{name}" for name in ("defaults.yml", "local.yml.example", "vault.yml.example")),
    "lib/claude_vm/ansible/",
    *(f"lib/claude_vm/{name}.py" for name in _LIB_K27),
    *(f"tools/{name}" for name in ("settings", "host", "status", "aw-mcp")),
    "tools/templates/host/",
    *(f"tests/unit/test_{name}.py" for name in _TESTS_K27),
)


def test_no_tracked_file_names_a_path_k27_deleted():
    """Card K27: a file left naming the live engine, the callback, an adapter, the inventory's files, a 2.x tool or a
    test deleted points at nothing."""
    texts = _tracked_texts()
    assert not set(texts) & {path for path in texts if path.startswith(DELETED_K27)}, "a deleted path is tracked again"
    assert _names_a_deleted_path(texts, DELETED_K27) == {}


def test_the_guard_s_own_lists_name_no_path_k27_deleted():
    """The scan reads every tracked file but this one, which names each deleted path: a path K27 deleted is no
    committed file the guard must let through (review 424)."""
    assert [path for path in MUST_ALLOW if path.startswith(DELETED_K27)] == []


@pytest.mark.parametrize(
    ("text", "named"),
    [
        ("`tools/settings --json`", ["tools/settings"]),
        ("callback_plugins/agent_warehouse.py", ["callback_plugins/agent_warehouse.py"]),
        ("see lib/claude_vm/status/settings.py.", ["lib/claude_vm/status/settings.py"]),
        ("inventory/group_vars/all/defaults.yml", ["inventory/group_vars/all/defaults.yml"]),
        ("lib/claude_vm/ansible/engine.py", ["lib/claude_vm/ansible"]),
        # The moved run in parts, the guest's own Ansible folder, a test's planted inventory and the tool kept are not.
        ("lib/claude_vm/run/parts.py", []),
        ("callback_plugins = the guest's folder", []),
        ("lib/claude_vm/guest/ansible/callback_plugins/aw_events.py", []),
        ('tmp_path / "inventory" / "hosts.yml"', []),
        ("tools/settings_check", []),
        ("tools/status-line", []),
        ("lib/claude_vm/status/inputs.py", []),
    ],
)
def test_the_k27_scan_finds_a_deleted_path_only_where_it_is_named(text, named):
    assert _names_a_deleted_path({"f": text}, DELETED_K27) == ({"f": named} if named else {})


# What K29 deleted, the last of the 2.x side: the guest play the Vagrantfile ran, which the system play now provisions,
# the rule between the two engines (its test) and the rules file of the 2.x engine's files that named both.
DELETED_K29 = ("playbooks/configure.yml", "tests/unit/test_aw_layout.py", ".claude/rules/until-3.0.0.md")


def test_no_tracked_file_names_a_path_k29_deleted():
    """Card K29: a file left naming the deleted guest play, the engines' rule or its rules file points at nothing."""
    texts = _tracked_texts()
    assert not set(texts) & set(DELETED_K29), "a deleted path is tracked again"
    assert _names_a_deleted_path(texts, DELETED_K29) == {}


@pytest.mark.parametrize(
    ("text", "named"),
    [
        ("`playbooks/configure.yml`", ["playbooks/configure.yml"]),
        ("from test_aw_packages import NEW", []),
        ("tests/unit/test_aw_layout.py's REUSED", ["tests/unit/test_aw_layout.py"]),
        (".claude/rules/until-3.0.0.md: the 2.x engine's files", [".claude/rules/until-3.0.0.md"]),
        ("playbooks/configure.yml.example", []),
        ("molecule/x/playbooks/configure.yml", []),
    ],
)
def test_the_k29_scan_finds_a_deleted_path_only_where_it_is_named(text, named):
    assert _names_a_deleted_path({"f": text}, DELETED_K29) == ({"f": named} if named else {})


# What K28a moved into lib/claude_vm/guest/helper/, each by its old path: the probe's sources and what aw code's modules
# share, the seven modules, and the session notes' template. Each file by its own path, so that a test's own tree may
# still plant a library/ or module_utils/ folder beside a play (test_aw_layer1_ratchet.py's).
_UTILS_K28A = ("agent_warehouse", "git_checkouts", "git_sync", "status_probe")
_MODULES_K28A = (
    *("claude_config_carry", "claude_config_info", "claude_sessions_copy", "claude_sessions_info"),
    *("git_checkouts_info", "git_sync_apply", "git_sync_info"),
)
MOVED_K28A = (
    *(f"playbooks/module_utils/{name}.py" for name in _UTILS_K28A),
    *(f"playbooks/library/{name}.py" for name in _MODULES_K28A),
    "playbooks/templates/vm_session.md.j2",
)
# And each by its short form, from below playbooks/, as a docstring or a comment named it: module_utils/git_sync.py.
NAMED_K28A = (*MOVED_K28A, *(path.removeprefix("playbooks/") for path in MOVED_K28A))


def test_no_tracked_file_names_a_path_k28a_moved():
    """Card K28a: a file left naming the old place of a file moved into guest/helper/ points at nothing."""
    texts = _tracked_texts()
    assert not set(texts) & set(MOVED_K28A), "a moved path is tracked again"
    assert _names_a_deleted_path(texts, NAMED_K28A) == {}


@pytest.mark.parametrize(
    ("text", "named"),
    [
        pytest.param("playbooks/library/git_sync_apply.py", ["playbooks/library/git_sync_apply.py"], id="module"),
        pytest.param("playbooks/module_utils/status_probe.py.", ["playbooks/module_utils/status_probe.py"], id="util"),
        pytest.param("`playbooks/templates/vm_session.md.j2`", ["playbooks/templates/vm_session.md.j2"], id="template"),
        pytest.param("(module_utils/git_checkouts.py)", ["module_utils/git_checkouts.py"], id="short"),
        # The new place, and a module planted beside a play in a test's own tree, are not.
        pytest.param("lib/claude_vm/guest/helper/git_sync_apply.py", [], id="new-place"),
        pytest.param("playbooks/library/setup.py", [], id="planted"),
        pytest.param("playbooks/module_utils/basic.py", [], id="planted-util"),
    ],
)
def test_the_k28a_scan_finds_a_moved_path_only_where_it_is_named(text, named):
    assert _names_a_deleted_path({"f": text}, NAMED_K28A) == ({"f": named} if named else {})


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
