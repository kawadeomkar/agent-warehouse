"""The tailscale role, run for real against a stand-in tailscale, and the guards that keep every test off Tailscale.

Nothing here reaches Tailscale, a VM or this machine's own tailscale. Every
inventory host is the controller, over the local connection, whose modules find
tests/molecule/fake_tailscale.sh first on their PATH as `tailscale`, with the
host's own directory as HOME - so each host's node is its own. dpkg-query and
getent are stand-ins too. The role's files run from ownership.yml on, as
main.yml runs them after the install; install.yml needs apt and systemd, which
the role's own Molecule scenario covers.

What these guard:

- The vault key joins a node once, from a settled NeedsLogin with no node key,
  on standard input - never on argv, never in a file, never in a report - and
  is never handed to a node whose key expired: sent to a node that has a login,
  a key Tailscale no longer accepts logs it out (tailscale#19501). A node logged
  out by hand reads like a fresh one, and is joined again.
- A refused key is a report naming Tailscale's reason, not a failure; an OAuth
  secret without tags is refused before any `up`.
- Settings are held with one `tailscale set` naming only what differs, on a
  login this role made; a login made by hand, and a Tailscale installed by
  hand - dpkg's or not - keep theirs, and are only read.
- A sign-in the role started is its own however late it ends: a page approved
  after the run, a join still under way when its time ran out. A refused key
  leaves nothing pending, and an expired node's old key is never recorded.
- A page still waiting for its approval is what a report says, before an
  expired key or a refused one - just deploy's refusal from its configure play
  included.
- Tags are compared only when configured, and the fix named is the admin
  console - never a logout or a web login.
- An early NoState read does not cost a first join; a node still connecting is
  reported, not changed; a daemon this role started that does not answer fails
  by name.
- Each report is one line, names the tailnet (not under a control server of
  the user's own), and carries nothing the VM printed but plain text.
- configure.yml runs the role last, in a rescued block, so a failure leaves the
  VM its alias and fails the run at its end - or under just deploy, deploy's.
  Off, it runs the role only on a VM the role installed Tailscale on, to remove
  it, said first; any other VM gets one read and nothing of the role.
- Every test setup keeps off Tailscale's services and this machine's tailscale:
  this harness, the Molecule scenarios, the Vagrantfile; and the role's
  scenario is in the justfile's scenario_roles and CI's matrix.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml
from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template
from harness import (
    GETENT,
    GUARDED_TOOLS,
    JUST,
    TAILSCALE_CALLS,
    _env,
    _every_task,
    _failures,
    _fake_pve,
    _leaked,
    _left_to_do,
    _lines,
    _local_hosts,
    _messages,
    _pve,
    _pve_requests,
    _pve_vars,
    _pve_vm,
    _rendering,
    _results,
    _role_tasks_play,
    _run,
    _scenario_vars,
)

REPO = Path(__file__).resolve().parents[2]
ROLE = REPO / "roles" / "tailscale"
FAKE = REPO / "tests" / "molecule" / "fake_tailscale.sh"
REPORT = "report | Say how this VM is on Tailscale"
JOIN = "connect | Join the tailnet with the key"

# Canned keys: the stand-in decides by the class in the middle. Every one is
# searched for in every report, argv and file.
KEYS = {
    "good": "tskey-auth-kGood0CNTRL-TestOnly00000000000000000",
    "tagged": "tskey-auth-kTagged0CNTRL-TestOnly000000000000000",
    "expired": "tskey-auth-kExpired0CNTRL-TestOnly00000000000000",
    "slow": "tskey-auth-kSlow0CNTRL-TestOnly0000000000000000",
    "late": "tskey-auth-kLate0CNTRL-TestOnly0000000000000000",
    "denied": "tskey-auth-kDenied0CNTRL-TestOnly00000000000000",
    "client": "tskey-client-kTestOnly0CNTRL-TestOnly0000000000000",
}
# The node key of a login the role made, as its joined marker holds it.
NODE = "1" * 64
# Control characters the VM's user could put in what tailscale reports: a title,
# a clipboard write (OSC 52) and a colour - JSON-escaped, as the stand-in writes
# them into its status JSON.
ESCAPES = r"\u001b]0;owned\u0007\u001b]52;c;b3duZWQ=\u0007\u001b[31m"
CONTROL = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f]")

DPKG_QUERY = """#!/bin/sh
# Stand-in dpkg-query: what dpkg says about tailscale on this host.
cat "$STAND_IN/dpkg-status" 2>/dev/null || { echo "dpkg-query: no packages found matching tailscale" >&2; exit 1; }
"""


def _joined(name: str, **prefs: str) -> dict:
    """The stand-in's files for a node signed in by the role's own join: Running, its node key NODE."""
    return {
        "nodekey": NODE,
        "state": "Running",
        "prefs-touched": "",
        "prefs-loggedout": "false",
        "prefs-wantrunning": "true",
        "prefs-hostname": prefs.get("hostname", name),
        "prefs-ssh": prefs.get("ssh", "false"),
        "prefs-routes": prefs.get("routes", "false"),
        "prefs-dns": prefs.get("dns", "false"),
        **{key: value for key, value in prefs.items() if key not in {"hostname", "ssh", "routes", "dns"}},
    }


# One host per state the role can meet. "ts" seeds the stand-in, "ours" is the
# installed marker (default on), "marker" the joined marker's node key -
# "pending" a sign-in under way - "foreign" a Tailscale dpkg does not know, and
# tailscale_* keys are the host's own settings.
CASES = {
    "fresh-key": {"key": "good"},
    "fresh-no-key": {},
    "fresh-no-key-deploy": {"tailscale_sign_in_follows": True},
    "expired-key-set": {"key": "good", "ts": {"expired": NODE}, "marker": NODE},
    # A login made by hand on the role's Tailscale, whose key expired.
    "expired-by-hand": {"key": "good", "ts": {"expired": "f" * 64}, "marker": NODE},
    "logged-out-key": {"key": "good", "ts": {"prefs-loggedout": "true"}},
    # The same node on a VM Proxmox records as having joined before: logged out
    # from inside, as only the VM's root can, to be handed the key again.
    "joined-before": {"key": "good", "ts": {"prefs-loggedout": "true"}, "tailscale_joined_before": True},
    "joined-before-key": {
        "key": "good",
        "ts": {"prefs-loggedout": "true"},
        "tailscale_joined_before": True,
        "tailscale_auth_method": "key",
    },
    "refused": {"key": "expired"},
    "slow": {"key": "slow"},
    "late": {"key": "late"},
    # An earlier key's refusal still in Health, and this key's join running out
    # of time: under way, not refused.
    "stale-error": {"key": "late", "ts": {"loginerror": "invalid key: API key does not exist"}},
    "denied-tags": {"key": "denied", "tailscale_advertise_tags": ["tag:claude-vm"]},
    "client-no-tags": {"key": "client"},
    "tagged-key": {"key": "tagged"},
    "missing-tag": {"ts": _joined("missing-tag"), "marker": NODE, "tailscale_advertise_tags": ["tag:claude-vm"]},
    "drift": {"ts": _joined("drift", hostname="drifted"), "marker": NODE},
    "ssh-on": {"ts": _joined("ssh-on"), "marker": NODE, "tailscale_ssh": True},
    "dns-on": {"ts": _joined("dns-on"), "marker": NODE, "tailscale_accept_dns": True},
    "by-hand-login": {"ts": _joined("by-hand-login", hostname="mine", ssh="true"), "marker": "f" * 64},
    "not-ours": {"ours": False, "ts": _joined("not-ours", hostname="mine")},
    "outside-dpkg": {"key": "good", "package": False, "foreign": True},
    "web-with-key": {"key": "good", "tailscale_auth_method": "web"},
    "key-method": {"key": "good", "tailscale_auth_method": "key"},
    "key-method-expired": {"key": "good", "ts": {"expired": NODE}, "marker": NODE, "tailscale_auth_method": "key"},
    "key-method-expired-recorded": {
        "key": "good",
        "ts": {"expired": NODE},
        "marker": NODE,
        "tailscale_auth_method": "key",
        "tailscale_joined_before": True,
    },
    "page-waiting-expired": {
        "ts": {"expired": "", "authurl": "https://login.tailscale.com/a/0123456789abcd"},
        "marker": "pending",
    },
    "nostate": {"key": "good", "ts": {"nostate-reads": "2"}},
    "starting": {"ts": _joined("starting", hostname="drifted", starting=""), "marker": NODE},
    "daemon-down": {"ts": {"daemon-down": ""}},
    "approval": {"key": "good", "ts": {"needs-approval": ""}},
    "name-taken": {"key": "good", "ts": {"name-taken": ""}},
    "stopped": {"ts": _joined("stopped", state="Stopped"), "marker": NODE},
    "headscale": {"key": "good", "tailscale_login_server": "https://headscale.example.test"},
    "escapes": {"ts": _joined("escapes", tailnet=f"evil{ESCAPES}net", health=f"look{ESCAPES}here"), "marker": NODE},
}
# What a run is told, beyond each host's own: short waits, become off - the
# controller has no sudo to give - and a Tailscale outside dpkg looked for in
# each host's own directory, never this machine's. Two seconds to settle is three
# reads, the last one after nostate's two NoState ones; a join's one second is
# what the stand-in's slow and late keys, and a join waiting for an admin, sleep.
EXTRA = {
    "ansible_become": False,
    "tailscale_settle_seconds": 2,
    "tailscale_join_timeout": 1,
    "tailscale_foreign_paths": ["~/foreign/tailscaled"],
}


def _hosts(root: Path, cases: dict) -> dict:
    """Inventory hosts, one per case, whose modules run the stand-in tailscale with their own HOME; returns hostvars."""
    hosts = _local_hosts(root, cases, {"tailscale": FAKE.read_text(), "dpkg-query": DPKG_QUERY, "getent": GETENT})
    for name, case in cases.items():
        home = root / name
        (home / "markers").mkdir()
        if case.get("package", True):
            (home / "dpkg-status").write_text("installed")
        if case.get("ours", True) and case.get("package", True):
            (home / "markers" / "tailscale-installed").write_text("installed by the role\n")
        if case.get("marker") == "pending":
            (home / "markers" / "tailscale-joined").write_text("pending\n")
        elif case.get("marker"):
            (home / "markers" / "tailscale-joined").write_text(f"nodekey:{case['marker']}\n")
        if case.get("foreign"):
            (home / "foreign").mkdir()
            (home / "foreign" / "tailscaled").write_text("a tailscaled dpkg does not know\n")
        state = home / ".tailscale-fake"
        state.mkdir()
        for file_name, content in case.get("ts", {}).items():
            (state / file_name).write_text(content)
        hosts[name] = {
            **hosts[name],
            "tailscale_marker_dir": str(home / "markers"),
            "tailscale_auth_key": KEYS[case["key"]] if case.get("key") else "",
            # Tailscale chosen, as each case is a VM of a user who chose it - the role's own default is off, as
            # the project's is from 2.1 - but where a case turns it off itself.
            "tailscale_enabled": True,
            # Never the developer's browser: the guard below holds every scenario to it.
            "tailscale_login_desktop": False,
            # Every module's arguments in its result, so that a key handed to a
            # task without no_log reaches the reports the tests search.
            "ansible_inject_invocation": True,
            **{key: value for key, value in case.items() if key.startswith("tailscale_")},
        }
    return hosts


def _role_play() -> dict:
    """ownership.yml on, as main.yml runs them once the package is in place."""
    tasks_from = ("ownership", "state", "connect", "settings", "report")
    return _role_tasks_play("tailscale", tasks_from, "Tailscale, from the state on")


def _role_run(root: Path, hosts: dict, *args: str) -> dict:
    playbook = root / "role.yml"
    playbook.write_text(json.dumps([_role_play()]))
    # One fork per host: every host is the same machine, and the stand-in waits.
    return _run(root, playbook, hosts, "-e", json.dumps(EXTRA), "--forks", str(len(hosts)), *args)


def _calls(root: Path, host: str) -> list[str]:
    return _lines(root.joinpath(host, *TAILSCALE_CALLS))


def _ups(calls: list[str]) -> list[str]:
    return [call for call in calls if call.startswith("up ")]


@pytest.fixture(scope="module")
def configured(tmp_path_factory):
    """Every case, run twice: what the first run did, and that the second does nothing."""
    root = tmp_path_factory.mktemp("tailscale")
    hosts = _hosts(root, CASES)
    first = _role_run(root, hosts)
    first_calls = {host: _calls(root, host) for host in hosts}
    second = _role_run(root, hosts)
    return root, first, first_calls, second


def _said(report: dict) -> dict:
    return _messages(report, REPORT)


# ------------------------------------------------------------ the key path ---
def test_a_fresh_node_joins_once_with_the_key_on_stdin(configured):
    root, first, first_calls, second = configured
    ups = _ups(first_calls["fresh-key"])
    assert ups == [
        "up --auth-key=file:/dev/stdin --timeout=1s --reset --hostname=fresh-key --ssh=false"
        " --accept-routes=false --accept-dns=false"
    ], first_calls["fresh-key"]
    assert "[key on stdin]" in first_calls["fresh-key"]
    assert _said(first)["fresh-key"] == (
        "fresh-key: joined Tailscale in the tailnet you@example.com as fresh-key.tail1234.ts.net (100.101.102.103)."
    )
    assert _said(second)["fresh-key"].startswith("fresh-key: on Tailscale in the tailnet you@example.com as ")
    # The marker holds the node key the join produced, and the second run reads it as the role's own.
    marker = (root / "fresh-key" / "markers" / "tailscale-joined").read_text().strip()
    assert marker == "nodekey:" + (root / "fresh-key" / ".tailscale-fake" / "nodekey").read_text().strip()


# A refused key leaves the node as it was - no login - so the next run tries the
# key again: a new one put in the vault since joins it, and nothing is lost.
RETRIED = {"refused", "slow", "late", "denied-tags", "stale-error"}


def test_the_second_run_reads_and_changes_nothing(configured):
    root, first, first_calls, second = configured
    for host in CASES:
        if host == "daemon-down":
            continue
        later = _calls(root, host)[len(first_calls[host]) :]
        tried = [call for call in later if call.startswith("up ") or call == "[key on stdin]"]
        assert set(later) - set(tried) <= {"status --json", "debug prefs"}, (host, later)
        assert len(_ups(tried)) == (1 if host in RETRIED else 0), (host, later)
        changed = [name for name, h, result in _results(second) if h == host and result.get("changed")]
        # Tried again, the slow key runs out of time again with its first
        # refusal's words still in Health, which cannot be told from an earlier
        # key's: the join is taken as still under way.
        if host == "slow":
            assert [name.split(" : ")[-1] for name in changed] == [
                "connect | Mark a join still under way as this role's"
            ]
        else:
            assert changed == [], (host, changed)
    assert _said(second)["refused"] == _said(first)["refused"]


def test_a_node_whose_key_expired_is_never_handed_the_key(configured):
    # The #19501 trap: sent again to a node with a login, a key Tailscale no
    # longer accepts logs the node out.
    root, first, first_calls, second = configured
    assert _ups(_calls(root, "expired-key-set")) == []
    assert _said(first)["expired-key-set"] == (
        "expired-key-set: signed out of Tailscale (its key expired). just login expired-key-set --only tailscale"
        " signs it in again."
    )


def test_an_expired_login_made_by_hand_is_left_to_whoever_made_it(configured):
    # The web login's `up --reset` would put the role's settings over its own.
    root, first, first_calls, second = configured
    assert _ups(_calls(root, "expired-by-hand")) == []
    assert _said(first)["expired-by-hand"] == (
        "expired-by-hand: signed out of Tailscale (its key expired). It was signed in outside this project, so it is"
        " left as it is: sign it in again on the VM, the way it was signed in."
    )


def test_a_node_logged_out_by_hand_is_joined_again(configured):
    # Phase 0: after `tailscale logout` a node has no node key and reads like a
    # fresh one, so the vault key joins it again - it has no login to lose.
    root, first, first_calls, second = configured
    assert len(_ups(first_calls["logged-out-key"])) == 1
    assert _said(first)["logged-out-key"].startswith("logged-out-key: joined Tailscale ")


def test_a_vm_that_joined_before_is_never_handed_the_key_again(configured):
    # Logged out from inside - its root can, or can make tailscale say so - a VM
    # reads like one that never joined. Proxmox's record of the join, which the
    # VM cannot change, keeps the fleet's key from it: under auto the web login
    # signs it in, under key the run stops for it, naming why.
    root, first, first_calls, second = configured
    for host in ("joined-before", "joined-before-key"):
        assert _ups(_calls(root, host)) == [], host
        assert "[key on stdin]" not in _calls(root, host), host
    assert _said(first)["joined-before"] == (
        "joined-before: Tailscale is installed but not signed in. just login joined-before --only tailscale signs it"
        " in from your browser; tailscale_auth_key is not sent again to a VM that joined before."
    )
    assert _failures(first)["joined-before-key"] == (
        "tailscale : connect | Fail when the key would go to a VM that joined before: joined-before-key had a"
        " Tailscale login before, as its tag in Proxmox records (agent-warehouse-tailscale), and has none now:"
        " something on the VM logged it out. vault_tailscale_auth_key is not sent to a VM again,"
        " and tailscale_auth_method key signs none in by the browser. Set tailscale_auth_method to auto and run just"
        " login joined-before-key --only tailscale; or, if you logged it out yourself, remove that tag from the VM in"
        " Proxmox and run just deploy joined-before-key --tags tailscale."
    )


def test_any_login_the_role_s_tailscale_has_had_is_for_proxmox_to_record(configured):
    # What configure.yml's next play tags in Proxmox: a login of any kind on the Tailscale the role
    # installed - a join this run made, one an earlier run made, one made by hand, one expired - and a
    # sign-in under way, since a node logged out reads like one that never joined. Never a node with no
    # login, nor a Tailscale the role did not install, which the key never reaches.
    root, first, first_calls, second = configured
    recorded = {
        host: result["ansible_facts"]["tailscale_login_to_record"]
        for name, host, result in _results(first)
        if name.endswith("connect | Say whether the VM has had a login, for Proxmox to record")
    }
    for host in ("fresh-key", "logged-out-key", "drift", "expired-key-set", "tagged-key", "approval", "nostate"):
        assert recorded[host] is True, host
    # Made by hand, or expired, on the role's Tailscale: logged out later, it would read as never joined.
    for host in ("by-hand-login", "expired-by-hand"):
        assert recorded[host] is True, host
    # A join still under way, and a page still waiting: they may end in a login after the run.
    for host in ("late", "stale-error", "page-waiting-expired"):
        assert recorded[host] is True, host
    for host in ("fresh-no-key", "joined-before", "refused", "denied-tags", "client-no-tags", "web-with-key"):
        assert recorded[host] is False, host
    for host in ("not-ours", "outside-dpkg"):
        assert recorded[host] is False, host


def test_a_refused_key_is_a_report_naming_tailscale_s_reason(configured):
    root, first, first_calls, second = configured
    assert "refused" not in _failures(first) and "slow" not in _failures(first)
    assert _said(first)["refused"] == (
        "refused: Tailscale refused tailscale_auth_key (invalid key: API key does not exist) - it has expired,"
        " been used up or been revoked. Put a new one in the vault (reusable, pre-approved, tagged) and run just"
        " deploy refused --tags tailscale, or sign in by the browser: just login refused"
        " --only tailscale"
    )
    # A refusal that came back as the timeout is named from the health message.
    assert "(invalid key: API key does not exist)" in _said(first)["slow"]


def test_a_join_still_under_way_is_this_role_s_and_a_refused_one_leaves_nothing(configured):
    # tailscaled goes on with a join whose --timeout ran out, and the login it
    # ends in is the role's; a refused key ends the sign-in.
    root, first, first_calls, second = configured
    assert (root / "late" / "markers" / "tailscale-joined").read_text() == "pending\n"
    assert _said(first)["late"] == (
        "late: Tailscale did not join with tailscale_auth_key (timeout waiting for Tailscale service to enter a"
        ' Running state; check health with "tailscale status"). just deploy late --tags tailscale tries'
        " again, or sign in by the browser: just login late --only tailscale"
    )
    for host in ("refused", "denied-tags"):
        assert not (root / host / "markers" / "tailscale-joined").exists(), host
    # Refused on the first run, by Health's word (above); the second run's join
    # ran out of time with only those words in Health again.
    assert (root / "slow" / "markers" / "tailscale-joined").read_text() == "pending\n"


def test_an_earlier_key_s_refusal_still_in_health_is_not_this_join_s(configured):
    # tailscaled keeps a login error until an attempt after it ends: read as
    # this join's refusal, a late join of a good key would be forgotten, and
    # the login it ends in taken for one made by hand.
    root, first, first_calls, second = configured
    assert (root / "stale-error" / "markers" / "tailscale-joined").read_text() == "pending\n"
    assert _said(first)["stale-error"].startswith(
        "stale-error: Tailscale did not join with tailscale_auth_key (timeout waiting for Tailscale service"
    )


def test_a_join_refused_in_other_words_leaves_nothing_pending(configured):
    # Pending, a login made by hand after it would be taken for the role's, and
    # its settings changed: only a join that ran out of time is still under way.
    root, first, first_calls, second = configured
    assert "denied-tags" not in _failures(first)
    assert _said(first)["denied-tags"] == (
        "denied-tags: Tailscale did not join with tailscale_auth_key (backend error: requested tags"
        " [tag:claude-vm] are invalid or not permitted). just deploy denied-tags --tags tailscale tries"
        " again, or sign in by the browser: just login denied-tags --only tailscale"
    )


def test_an_oauth_secret_without_tags_is_refused_before_any_up(configured):
    root, first, first_calls, second = configured
    assert _ups(_calls(root, "client-no-tags")) == []
    assert _said(first)["client-no-tags"] == (
        "client-no-tags: Tailscale refused tailscale_auth_key (oauth authkeys require --advertise-tags): an"
        " OAuth client secret needs the tags it may apply in tailscale_advertise_tags. Set them and run just deploy"
        " client-no-tags --tags tailscale"
    )


def test_an_early_nostate_read_still_joins_in_the_same_run(configured):
    # tailscaled is ready for systemd before its backend has a state: without the
    # wait, the first join would be put off to the next configure.
    root, first, first_calls, second = configured
    assert len(_ups(first_calls["nostate"])) == 1
    assert _said(first)["nostate"].startswith("nostate: joined Tailscale ")


def test_waiting_for_an_admin_is_said(configured):
    root, first, first_calls, second = configured
    assert _said(first)["approval"] == (
        "approval: signed in to Tailscale and waiting for an admin to approve it at"
        " https://login.tailscale.com/admin/machines; it connects by itself once approved."
    )


def test_a_name_already_taken_is_said_with_the_admin_page(configured):
    root, first, first_calls, second = configured
    said = _said(first)["name-taken"]
    assert " as name-taken-1.tail1234.ts.net (100.101.102.103)." in said, said
    assert said.endswith(
        "A device named name-taken is already in your tailnet, likely the VM this one replaced: delete it at"
        " https://login.tailscale.com/admin/machines, then rename this one to name-taken there."
    ), said


def test_the_tailnet_is_named_but_not_under_a_control_server_of_the_user_s_own(configured):
    root, first, first_calls, second = configured
    assert " in the tailnet you@example.com " in _said(first)["fresh-key"]
    assert " in the tailnet " not in _said(first)["headscale"]
    assert _ups(first_calls["headscale"])[0].endswith(" --login-server=https://headscale.example.test")


# ------------------------------------------------------------ the settings ---
def test_drift_is_one_set_naming_only_what_differs(configured):
    root, first, first_calls, second = configured
    assert [call for call in first_calls["drift"] if call.startswith("set ")] == ["set --hostname=drift"]
    assert _said(first)["drift"].endswith(" Changed: tailscale set --hostname=drift.")
    assert [call for call in first_calls["ssh-on"] if call.startswith("set ")] == [
        "set --ssh=true --accept-risk=lose-ssh"
    ]
    assert [call for call in first_calls["dns-on"] if call.startswith("set ")] == ["set --accept-dns=true"]


def test_a_login_made_by_hand_keeps_its_settings(configured):
    root, first, first_calls, second = configured
    assert [call for call in _calls(root, "by-hand-login") if call.startswith(("set ", "up "))] == []
    assert _said(first)["by-hand-login"].endswith(
        "; signed in outside this project, so its settings are left as they are."
    )


def test_a_tailscale_installed_by_hand_is_only_read(configured):
    root, first, first_calls, second = configured
    assert set(_calls(root, "not-ours")) <= {"status --json", "debug prefs"}
    assert _said(first)["not-ours"] == (
        "not-ours: on Tailscale in the tailnet you@example.com as mine.tail1234.ts.net (100.101.102.103); installed"
        " outside this project, so it is left as it is."
    )
    # The snap, or Tailscale's static binaries: the package installed beside it
    # would start a second tailscaled. The key is not used either.
    assert set(_calls(root, "outside-dpkg")) <= {"status --json"}
    assert _said(first)["outside-dpkg"] == (
        "outside-dpkg: Tailscale is installed (NeedsLogin) outside this project, so it is left as it is."
    )


def test_a_page_still_waiting_is_said_before_an_expired_key(configured):
    # A fresh page would end the one waiting, so the report names that one.
    root, first, first_calls, second = configured
    assert _ups(_calls(root, "page-waiting-expired")) == []
    assert _said(first)["page-waiting-expired"] == (
        "page-waiting-expired: not signed in to Tailscale yet - the page stays valid for 7 days and"
        " page-waiting-expired joins by itself once you approve it; just login page-waiting-expired"
        " --only tailscale gives a fresh page."
    )
    # The old key is not the login the page will give.
    assert (root / "page-waiting-expired" / "markers" / "tailscale-joined").read_text() == "pending\n"


def test_tags_are_compared_only_when_configured_and_fixed_in_the_console(configured):
    root, first, first_calls, second = configured
    # A tagged key's node, no tags configured: nothing to say about tags.
    assert "tailscale_advertise_tags" not in _said(first)["tagged-key"]
    said = _said(first)["missing-tag"]
    assert said.endswith(
        "It lacks tag:claude-vm, which tailscale_advertise_tags asks for: set its tags in the admin console"
        " (Machines, missing-tag, Edit ACL tags)."
    ), said
    # Never a logout or a web login for tags: that would make a tagged VM the user's own device.
    for message in _said(first).values():
        if "tailscale_advertise_tags asks for" in message:
            assert "logout" not in message and "tailscale-login" not in message, message


def test_a_node_still_starting_is_reported_not_changed(configured):
    root, first, first_calls, second = configured
    assert [call for call in _calls(root, "starting") if call.startswith(("set ", "up "))] == []
    assert _said(first)["starting"] == (
        "starting: Tailscale is still connecting (Starting) after 2 seconds, so nothing was changed. just deploy"
        " starting --tags tailscale reads it again."
    )


def test_a_daemon_this_role_started_that_does_not_answer_fails_by_name(configured):
    root, first, first_calls, second = configured
    assert _failures(first)["daemon-down"] == (
        "tailscale : state | Fail when the tailscaled this role started does not answer: tailscaled is not running"
        " on daemon-down (failed to connect to local tailscaled; it doesn't appear to be running); journalctl -u"
        " tailscaled on daemon-down says why."
    )


def test_a_stopped_node_is_said(configured):
    root, first, first_calls, second = configured
    assert _said(first)["stopped"] == (
        "stopped: Tailscale is down (tailscale down on the VM). sudo tailscale up there brings it back."
    )


def test_a_node_with_no_key_is_left_for_the_web_login(configured):
    root, first, first_calls, second = configured
    assert _ups(_calls(root, "fresh-no-key")) == []
    assert _said(first)["fresh-no-key"] == (
        "fresh-no-key: Tailscale is installed but not signed in. just login fresh-no-key --only tailscale"
        " signs it in from your browser."
    )
    assert _said(first)["fresh-no-key-deploy"] == (
        "fresh-no-key-deploy: Tailscale is installed; just deploy signs it in next, in this run."
    )


def test_tailscale_auth_method_decides_whether_the_key_is_used(configured):
    root, first, first_calls, second = configured
    # web: a key in the vault is left unused, and only the browser is named.
    assert _ups(_calls(root, "web-with-key")) == []
    assert _said(first)["web-with-key"] == (
        "web-with-key: Tailscale is installed but not signed in. just login web-with-key --only tailscale"
        " signs it in from your browser."
    )
    # key: the key joins a fresh node, as under auto.
    assert len(_ups(first_calls["key-method"])) == 1
    assert _said(first)["key-method"].startswith("key-method: joined Tailscale ")
    # key never offers the browser, and never resends the key to a node that had a login.
    assert _ups(_calls(root, "key-method-expired")) == []
    assert _said(first)["key-method-expired"] == (
        "key-method-expired: signed out of Tailscale (its key expired), and tailscale_auth_method key never signs a"
        " VM in by the browser nor sends the key to a node that had a login: run sudo tailscale logout on it, then"
        " just deploy key-method-expired --tags tailscale joins it with the key."
    )
    # Recorded in Proxmox as having joined, the key comes back only once the record is gone too.
    assert _ups(_calls(root, "key-method-expired-recorded")) == []
    assert _said(first)["key-method-expired-recorded"] == (
        "key-method-expired-recorded: signed out of Tailscale (its key expired), and tailscale_auth_method key never"
        " signs a VM in by the browser nor sends the key to a node that had a login: run sudo tailscale logout on it,"
        " delete the line joined: tailscale from its notes in Proxmox, then just deploy key-method-expired-recorded"
        " --tags tailscale joins it with the key."
    )


# ------------------------------------------------------- what reaches text ---
def test_next_steps_keep_what_is_left_to_do_and_nothing_where_it_runs_as_it_should(configured):
    # What the run's last lines list (callback_plugins/agent_warehouse.py):
    # the report itself while something is left, whether or not it names a just
    # command - a stopped node, missing tags, an admin's approval.
    root, first, first_calls, second = configured
    said = _said(first)
    left = {host: matters.get("tailscale") for host, matters in _left_to_do(first).items()}
    for host in ("stopped", "missing-tag", "approval", "name-taken", "refused", "starting", "expired-key-set"):
        assert left[host] == said[host], host
    for host in ("fresh-key", "logged-out-key", "not-ours", "tagged-key"):
        assert left[host] == "", host


def test_every_report_is_one_line_of_plain_text(configured):
    root, first, first_calls, second = configured
    for report in (first, second):
        for host, message in _said(report).items():
            assert "\n" not in message and not CONTROL.search(message), (host, message)
    assert _said(first)["escapes"].startswith("escapes: on Tailscale in the tailnet evil")


def test_no_key_reaches_a_report_an_argument_or_a_file(configured):
    root, first, first_calls, second = configured
    for report in (first, second):
        assert _leaked(report, KEYS.values()) == []
    for host in CASES:
        assert not any("tskey" in call for call in _calls(root, host)), host
    # Only the inventory itself, which hands each host its key, holds one.
    holding = sorted(
        str(path.relative_to(root))
        for path in root.rglob("*")
        if path.is_file()
        and not path.is_symlink()
        and path.name != "hosts.yml"
        and any(key in path.read_text(errors="replace") for key in KEYS.values())
    )
    assert holding == [], holding


def test_the_record_follows_the_sign_ins_and_comes_before_the_last_play():
    # After the last prompt, and before the play that fails the run where every VM failed: configure's, the sign-in
    # play's gone with K24.
    record = "Record in Proxmox each VM whose Tailscale has had a login"
    for playbook, after, before in (
        ("configure", "Configure Claude development VMs", "Keep an SSH alias for each configured VM"),
    ):
        plays = yaml.safe_load((REPO / "playbooks" / f"{playbook}.yml").read_text())
        names = [play.get("name") for play in plays]
        assert names.index(after) < names.index(record) < names.index(before), playbook
        # In a block whose rescue says why and goes on: the record never fails the run, nor holds a later play back.
        (block,) = plays[names.index(record)]["tasks"]
        (said,) = block["rescue"]
        assert "when" not in block and "ansible.builtin.debug" in said
        plan, apply = block["block"]
        assert plan["ansible.builtin.import_tasks"] == "tasks/vpn_members.yml", playbook
        assert plan["vars"] == {
            "claude_vpn_planned": "tailscale",
            "claude_vpn_hosts": "{{ groups['claude_vms'] | default([]) }}",
            "claude_vpn_phase": "configure",
        }
        assert apply["ansible.builtin.import_tasks"] == "tasks/vpn_apply.yml", playbook


def test_tailscale_login_auto_start_defaults_to_on():
    defaults = yaml.safe_load((REPO / "inventory" / "group_vars" / "all" / "defaults.yml").read_text())
    assert defaults["tailscale_login_auto_start"] is True
    assert defaults["tailscale_auth_method"] == "auto"


# --------------------------------------------------------------- check mode ---
CHECK_CASES = {
    "check-no-package": {"package": False},
    "check-would-join": {"key": "good"},
    "check-would-join-over-a-page": {"key": "good", "ts": {"authurl": "https://login.tailscale.com/a/0123456789abcd"}},
    "check-drift": {"ts": _joined("check-drift", hostname="drifted"), "marker": NODE},
}


def test_check_mode_says_what_a_run_would_do_and_does_none_of_it(tmp_path):
    hosts = _hosts(tmp_path, CHECK_CASES)
    report = _role_run(tmp_path, hosts, "--check")
    assert _failures(report) == {}
    said = _said(report)
    assert said["check-no-package"] == (
        "check-no-package: Tailscale is not installed, and check mode installs nothing; just deploy"
        " check-no-package --only configure installs it."
    )
    assert _calls(tmp_path, "check-no-package") == []
    assert said["check-would-join"] == (
        "check-would-join: Tailscale would join with tailscale_auth_key; check mode sends nothing. just"
        " deploy check-would-join --tags tailscale joins it."
    )
    assert _ups(_calls(tmp_path, "check-would-join")) == []
    assert said["check-would-join-over-a-page"].startswith(
        "check-would-join-over-a-page: Tailscale would join with tailscale_auth_key; check mode sends nothing."
    )
    assert said["check-drift"].endswith(" Check mode: tailscale set --hostname=check-drift would run.")
    assert not any(call.startswith("set ") for call in _calls(tmp_path, "check-drift"))


# -------------------------------------------------- configure.yml's rescue ---
def _configure(root: Path, hosts: dict, **extra) -> dict:
    return _run(
        root,
        REPO / "playbooks" / "configure.yml",
        hosts,
        "--tags",
        "tailscale",
        "-e",
        json.dumps(
            {
                **EXTRA,
                "claude_vm_discovery": False,
                "configure_wait_for_cloud_init": False,
                "claude_ssh_config": False,
                **extra,
            }
        ),
    )


def test_a_tailscale_failure_leaves_the_vm_its_alias_and_fails_the_run_at_its_end(tmp_path):
    # A hostname Tailscale would refuse fails the role at its first task. The
    # rescue records it, post_tasks still record the workspace - which the alias
    # play writes from - and the last play fails the VM with the retry command.
    hosts = _hosts(tmp_path, {"badname": {"tailscale_hostname": "bad_name!"}})
    report = _configure(tmp_path, hosts)
    assert report["rc"] != 0
    workspace = [
        result
        for name, host, result in _results(report)
        if name.endswith("Record where the code lives, for the alias play below") and not result.get("skipped")
    ]
    assert workspace and workspace[0]["ansible_facts"]["claude_vm_workspace"].endswith("/projects"), workspace
    line = (
        'badname: Tailscale failed at "Fail when tailscale_hostname is not one DNS label": tailscale_hostname is'
        ' "bad_name!", which Tailscale refuses as a machine name: it must be one DNS label - letters, digits and'
        " hyphens, at most 63, not starting or ending with a hyphen. Retry it with: just deploy badname"
        " --tags tailscale"
    )
    assert _failures(report) == {"badname": f"Fail where Tailscale failed: {line}"}, _failures(report)


def test_tailscale_auth_method_key_without_a_key_fails_by_name(tmp_path):
    hosts = _hosts(tmp_path, {"nokey": {"tailscale_auth_method": "key"}})
    report = _configure(tmp_path, hosts)
    assert report["rc"] != 0
    assert "tailscale_auth_method is key, but vault_tailscale_auth_key is empty" in _failures(report)["nokey"]


def test_under_deploy_the_failure_waits_for_deploy_s_own_last_play(tmp_path):
    hosts = _hosts(tmp_path, {"badname": {"tailscale_hostname": "bad_name!"}})
    report = _configure(tmp_path, hosts, claude_vm_configure_in_deploy=True)
    assert report["rc"] == 0, _failures(report)
    recorded = [
        result["ansible_facts"]["claude_vm_configure_failures"]
        for name, host, result in _results(report)
        if name.endswith("Remember that Tailscale failed, for the end of the run")
    ]
    assert len(recorded) == 1 and recorded[0][0].startswith('badname: Tailscale failed at "'), recorded


# ----------------------------------------- Proxmox's record of a VM's join ---
RECORD_PLAY = "Record in Proxmox each VM whose Tailscale has had a login"
# The fake's VMs: a VMID, the name Proxmox has for it, and its tags.
TO_RECORD = (
    (9101, "fresh", "agent-warehouse;keepme"),
    (9102, "recorded", "agent-warehouse;agent-warehouse-tailscale"),
    (9103, "nologin", "agent-warehouse"),
    (9104, "renamed-since", "agent-warehouse"),
    (9105, "stranger", ""),
)
# Each host as the role and discovery leave it: the VMID discovery read, whether
# Proxmox recorded a join, and whether the role found a login of its own.
RECORD_HOSTS = {
    "fresh": {"proxmox_vm_id": 9101, "tailscale_joined_before": False, "tailscale_login_to_record": True},
    "recorded": {"proxmox_vm_id": 9102, "tailscale_joined_before": True, "tailscale_login_to_record": True},
    "nologin": {"proxmox_vm_id": 9103, "tailscale_joined_before": False, "tailscale_login_to_record": False},
    # A VMID that is another VM's now: never tagged.
    "renamed": {"proxmox_vm_id": 9104, "tailscale_joined_before": False, "tailscale_login_to_record": True},
    # Not this project's: never tagged, whatever its VM says.
    "stranger": {"proxmox_vm_id": 9105, "tailscale_joined_before": False, "tailscale_login_to_record": True},
    # Vagrant, the scenarios: no Proxmox VM at all.
    "no-proxmox": {"tailscale_login_to_record": True},
}


@pytest.fixture
def recording(tmp_path):
    """The fake Proxmox holding TO_RECORD, and configure.yml's record play in a directory set up to run against it."""
    for base in _fake_pve(tmp_path):
        for vmid, name, tags in TO_RECORD:
            _pve_vm(base, vmid, name, **({"tags": tags} if tags else {"delete": "tags"}))
        root = tmp_path / "run"
        _pve_vars(root, base)
        plays = yaml.safe_load((REPO / "playbooks" / "configure.yml").read_text())
        (root / "tasks").symlink_to(REPO / "playbooks" / "tasks")
        playbook = root / "record.yml"
        playbook.write_text(yaml.safe_dump([next(play for play in plays if play["name"] == RECORD_PLAY)]))
        yield base, root, playbook


def _tags(base: str) -> dict:
    listed = _pve(base, "GET", "cluster/resources")["data"]
    return {vm["vmid"]: vm.get("tags", "") for vm in listed if vm["vmid"] in {vmid for vmid, _, _ in TO_RECORD}}


def _config_writes(root: Path) -> list:
    calls = _pve_requests(root.parent)
    return [call["path"] for call in calls if call["method"] in ("PUT", "POST") and call["path"].endswith("/config")]


def test_a_join_is_recorded_in_proxmox_keeping_the_vm_s_other_tags(recording):
    base, root, playbook = recording
    before = _tags(base)
    writes = len(_config_writes(root))
    report = _run(root, playbook, RECORD_HOSTS, timeout=120)
    assert report["rc"] == 0, _failures(report)
    after = _tags(base)
    # Only the VM of that name and VMID, carrying the ownership tag, with a login of the role's and no record yet.
    assert after[9101] == "agent-warehouse;agent-warehouse-tailscale;keepme"
    assert {vmid: tags for vmid, tags in after.items() if vmid != 9101} == {
        vmid: tags for vmid, tags in before.items() if vmid != 9101
    }
    assert _config_writes(root)[writes:] == ["/api2/json/nodes/pve/qemu/9101/config"]
    # Recorded, the next run finds the tag and writes nothing.
    hosts = {**RECORD_HOSTS, "fresh": {**RECORD_HOSTS["fresh"], "tailscale_joined_before": True}}
    again = _run(root, playbook, hosts, timeout=120)
    assert again["rc"] == 0, _failures(again)
    assert _config_writes(root)[writes + 1 :] == []


def test_a_vm_1x_made_is_recorded_under_the_new_tag_and_one_1x_recorded_is_left_as_it_is(recording):
    # Owned through the ownership tag 1.x gave it: read under the new tag alone, the record would go unwritten there,
    # and the vault's key could be sent to it again once it is logged out.
    base, root, playbook = recording
    _pve_vm(base, 9108, "made-by-1x", tags="claude-on-proxmox;keepme")
    _pve_vm(base, 9109, "recorded-by-1x", tags="claude-on-proxmox;claude-on-proxmox-tailscale")
    hosts = {
        **RECORD_HOSTS,
        "made-by-1x": {"proxmox_vm_id": 9108, "claude_vm_marks": [], "tailscale_login_to_record": True},
        "recorded-by-1x": {"proxmox_vm_id": 9109, "claude_vm_marks": ["tailscale"], "tailscale_login_to_record": True},
    }
    report = _run(root, playbook, hosts, timeout=120)
    assert report["rc"] == 0, _failures(report)
    listed = {vm["vmid"]: vm.get("tags", "") for vm in _pve(base, "GET", "cluster/resources")["data"]}
    assert listed[9108] == "agent-warehouse-tailscale;claude-on-proxmox;keepme"
    assert listed[9109] == "claude-on-proxmox;claude-on-proxmox-tailscale"


def test_check_mode_records_nothing(recording):
    base, root, playbook = recording
    before = _tags(base)
    writes = len(_config_writes(root))
    report = _run(root, playbook, RECORD_HOSTS, "--check", timeout=120)
    assert report["rc"] == 0, _failures(report)
    assert _tags(base) == before
    assert _config_writes(root)[writes:] == []


def test_a_record_proxmox_cannot_write_is_said_and_the_others_are_still_written(recording):
    base, root, playbook = recording
    # A second VM to record, beside fresh, whose node is down: Proxmox cannot answer for fresh alone.
    _pve_vm(base, 9106, "second")
    _pve(base, "PUT", "fake/vm-node", vmid=9101, node="pve2")
    hosts = {
        **RECORD_HOSTS,
        "second": {"proxmox_vm_id": 9106, "tailscale_joined_before": False, "tailscale_login_to_record": True},
    }
    report = _run(root, playbook, hosts, timeout=120)
    assert report["rc"] == 0, _failures(report)
    said = [
        item["msg"]
        for name, host, result in _results(report)
        if name.endswith("vm_marks | Say each VM whose marks could not be written")
        for item in result.get("results", [])
        if "msg" in item
    ]
    assert len(said) == 1, said
    assert said[0].startswith("fresh: Proxmox could not record that it joined Tailscale ("), said
    assert said[0].endswith(
        "), so vault_tailscale_auth_key could be sent to it again if it is logged out. The next just deploy fresh"
        " --only configure records it."
    ), said
    assert "agent-warehouse-tailscale" not in _tags(base)[9101]
    listed = {vm["vmid"]: vm.get("tags", "") for vm in _pve(base, "GET", "cluster/resources")["data"]}
    assert listed[9106] == "agent-warehouse;agent-warehouse-tailscale"
    # NEXT STEPS keeps the line under a matter of its own, and nothing for each other VM read: the one
    # recorded, and the two never tagged.
    left = {host: matters.get("tailscale_record") for host, matters in _left_to_do(report).items()}
    assert left == {"fresh": said[0], "second": "", "renamed": "", "stranger": ""}


def test_a_record_is_written_with_the_tags_as_proxmox_gave_them(recording):
    # Compared in lowercase, as the ownership tag is matched, and written back as read: a tag of the
    # user's in capitals - a host whose Tag Style keeps case - stays so, and a record in capitals counts.
    base, root, playbook = recording
    _pve(base, "PUT", "nodes/pve/qemu/9101/config", tags="Agent-Warehouse;KeepMe", **{"fake-verbatim-tags": 1})
    _pve_vm(base, 9107, "shouting", tags="agent-warehouse;AGENT-WAREHOUSE-TAILSCALE", **{"fake-verbatim-tags": 1})
    hosts = {
        **RECORD_HOSTS,
        "shouting": {"proxmox_vm_id": 9107, "tailscale_joined_before": False, "tailscale_login_to_record": True},
    }
    calls = len(_pve_requests(root.parent))
    report = _run(root, playbook, hosts, timeout=120)
    assert report["rc"] == 0, _failures(report)
    sent = [
        (call["path"], sorted(call["params"].get("tags", "").split(",")))
        for call in _pve_requests(root.parent)[calls:]
        if call["method"] in ("PUT", "POST") and call["path"].endswith("/config")
    ]
    # In any order: Proxmox keeps its own.
    assert sent == [
        ("/api2/json/nodes/pve/qemu/9101/config", ["Agent-Warehouse", "KeepMe", "agent-warehouse-tailscale"])
    ]


def test_every_road_a_vm_takes_into_the_inventory_carries_proxmox_s_record():
    # discover.yml (configure, login), provision.yml's publish (deploy) and just
    # status (test_status_settings.py) read the record from Proxmox - the listing,
    # or the role's own lookup - and never from the VM.
    def add_hosts(playbook: str) -> list:
        tasks = []
        for play in yaml.safe_load((REPO / "playbooks" / f"{playbook}.yml").read_text()):
            tasks += _every_task(play.get("tasks", []))
        return [task["ansible.builtin.add_host"] for task in tasks if "ansible.builtin.add_host" in task]

    for playbook, groups in (("discover", "claude_vms"), ("provision", "claude_vms")):
        (added,) = [args for args in add_hosts(playbook) if args.get("groups") == groups and "ansible_host" in args]
        assert "claude_vm_tailscale_tag_pattern" in added["tailscale_joined_before"], playbook
    defaults = yaml.safe_load((REPO / "inventory" / "group_vars" / "all" / "defaults.yml").read_text())
    assert defaults["claude_vm_tailscale_tag"] == "{{ claude_vm_tag | lower }}-tailscale"
    # The role names the tag through an input of its own, wired there as every role input is, and reads no
    # variable of the playbooks'.
    assert defaults["tailscale_joined_tag"] == "{{ claude_vm_tailscale_tag }}"
    role = REPO / "roles" / "tailscale"
    reads = [
        (path.name, line.strip())
        for path in [*(role / "tasks").glob("*.yml"), role / "vars" / "main.yml"]
        for line in path.read_text().splitlines()
        if "claude_vm_" in line and not line.lstrip().startswith("#")
    ]
    assert reads == []


@pytest.mark.parametrize(
    ("tag", "tags", "recorded"),
    [
        ("agent-warehouse", "agent-warehouse;agent-warehouse-tailscale", True),
        # proxmox_kvm sends them comma-joined, and some Proxmox versions return them so.
        ("agent-warehouse", "agent-warehouse-tailscale,agent-warehouse", True),
        ("agent-warehouse", "AGENT-WAREHOUSE-TAILSCALE", True),
        # Whole tags only: a tag that merely starts or ends with the record is someone else's.
        ("agent-warehouse", "agent-warehouse;agent-warehouse-tailscale-old", False),
        ("agent-warehouse", "not-agent-warehouse-tailscale", False),
        ("agent-warehouse", "agent-warehouse", False),
        ("agent-warehouse", "", False),
        # The record 1.x wrote, under the ownership tag through 1.x: still the record while the tag is the default,
        # on a VM provisioning has not written its tags anew on, or has.
        ("agent-warehouse", "claude-on-proxmox;claude-on-proxmox-tailscale", True),
        ("agent-warehouse", "agent-warehouse;claude-on-proxmox-tailscale", True),
        ("Agent-Warehouse", "CLAUDE-ON-PROXMOX-TAILSCALE", True),
        ("agent-warehouse", "claude-on-proxmox;not-claude-on-proxmox-tailscale", False),
        ("agent-warehouse", "claude-on-proxmox;claude-on-proxmox-tailscale-old", False),
        # Another person's tag on a shared host: lowercased as Proxmox stores it, its dot a dot.
        ("Team.A", "team.a;team.a-tailscale", True),
        ("Team.A", "team.a;teamxa-tailscale", False),
        # A tag of one's own has no 1.x name.
        ("Team.A", "team.a;claude-on-proxmox-tailscale", False),
    ],
)
def test_the_record_s_pattern_matches_the_whole_tag_in_either_list(tag, tags, recorded):
    # What discover.yml, provision.yml and just status read as tailscale_joined_before: `is regex`, a search.
    defaults = yaml.safe_load((REPO / "inventory" / "group_vars" / "all" / "defaults.yml").read_text())
    names = ("claude_vm_tag_1x", "claude_vm_tags_owned", "claude_vm_tailscale_tag", "claude_vm_tailscale_tag_pattern")
    variables = {"claude_vm_tag": tag, **{name: trust_as_template(defaults[name]) for name in names}}
    pattern = Templar(loader=DataLoader(), variables=variables).template(variables["claude_vm_tailscale_tag_pattern"])
    assert bool(re.search(pattern, tags)) is recorded


def test_proxmox_vm_keeps_the_record_whenever_it_replaces_a_vm_s_tags():
    # A VM repaired, or force-updated, has its tag list replaced: without the
    # record in it, it would be handed the key again.
    tasks = yaml.safe_load((REPO / "roles" / "proxmox_vm" / "tasks" / "present.yml").read_text())
    writes = {
        task["name"]: task["community.proxmox.proxmox_kvm"]["tags"]
        for task in tasks
        if "tags" in task.get("community.proxmox.proxmox_kvm", {})
    }
    # The first tagging of a VM this run cloned may leave it out: that VM never joined. The move of a 1.x VM's tags
    # writes them all, each the project's under its new name (proxmox_tags_moved, test_filters.py).
    whole = {
        "present | Tag the new VM as created by this project": "{{ proxmox_vm_sent_tags }}",
        "present | Move the VM's tags to their names from 2.0": "{{ proxmox_vm_tags_now }}",
    }
    for name, tags in writes.items():
        assert tags == whole[name] if name in whole else "proxmox_vm_kept_tags" in tags, name
    role_vars = yaml.safe_load((REPO / "roles" / "proxmox_vm" / "vars" / "main.yml").read_text())
    assert role_vars["proxmox_vm_tailscale_tag"] == "{{ proxmox_vm_sent_tags[0] }}-tailscale"
    # Read off the tags under their names from 2.0, so that a 1.x record is kept under the new one.
    assert role_vars["proxmox_vm_found_tags"] == "{{ proxmox_vm_tags_now | map('lower') | list }}"


# ------------------------------------------------------------ static guards ---
def _role_tasks() -> dict:
    return {
        path.name: list(_every_task(yaml.safe_load(path.read_text())))
        for path in sorted((ROLE / "tasks").glob("*.yml"))
    }


KEY_VAR = re.compile(r"\btailscale_auth_key\b")


def test_only_the_join_renders_the_key_and_it_is_no_log():
    # Without no_log the key goes to the VM's journal - a module logs the
    # arguments its spec does not mark no_log, stdin included - and into results.
    rendering = _rendering((task for tasks in _role_tasks().values() for task in tasks), KEY_VAR)
    assert rendering == {JOIN: True}, rendering


def test_the_key_goes_in_on_standard_input_and_never_through_a_file():
    join = next(task for task in _role_tasks()["connect.yml"] if task["name"] == JOIN)
    command = join["ansible.builtin.command"]
    assert "'--auth-key=file:/dev/stdin'" in command["argv"]
    assert command["stdin"] == "{{ tailscale_auth_key }}"
    writers = ("copy", "template", "lineinfile", "blockinfile")
    for name, tasks in _role_tasks().items():
        for task in tasks:
            for writer in writers:
                assert not KEY_VAR.search(json.dumps(task.get(f"ansible.builtin.{writer}", ""))), (name, task["name"])


def test_tailscale_is_called_by_name_so_a_stand_in_ahead_on_path_wins():
    text = "\n".join(path.read_text() for path in (ROLE / "tasks").glob("*.yml"))
    assert "/usr/bin/tailscale" not in text and "/usr/sbin/tailscale " not in text


def test_the_log_switch_is_a_drop_in_written_before_the_package():
    tasks = _role_tasks()["install.yml"]
    names = [task["name"] for task in tasks]
    drop_in = names.index("install | Keep tailscaled from uploading its logs, from its first start")
    package = names.index("install | Install Tailscale")
    assert drop_in < package
    # /etc/default/tailscaled is the package's conffile: created before it, dpkg
    # would keep it without PORT. Touched once, after the package, and only FLAGS.
    touching = [task["name"] for task in tasks if "/etc/default/tailscaled" in json.dumps(task)]
    assert touching == ["install | Hand tailscaled its extra flags"], touching
    assert names.index("install | Hand tailscaled its extra flags") > package


def test_off_only_says_it_leaves_tailscale_as_it_is():
    # Choosing no VPN never removes one: off is a report, and nothing else - no logout, no device deleted, no package
    # removed - which taking it off by hand, or just destroy's release, does.
    tasks = _every_task(yaml.safe_load((ROLE / "tasks" / "unmanaged.yml").read_text()))
    assert [next(key for key in task if "." in key) for task in tasks] == ["ansible.builtin.debug"]
    assert not (ROLE / "tasks" / "absent.yml").exists()
    main = yaml.safe_load((ROLE / "tasks" / "main.yml").read_text())
    off = [task for task in main if "not (tailscale_wanted | bool)" in str(task.get("when"))]
    assert [task.get("ansible.builtin.include_tasks") for task in off] == ["unmanaged.yml"]


def test_the_role_has_no_handlers():
    # A handler runs after configure.yml's block, out of its rescue's reach.
    assert not (ROLE / "handlers").exists()
    for name, tasks in _role_tasks().items():
        assert not any("notify" in task for task in tasks), name


def test_ownership_asks_dpkg_rather_than_package_facts():
    # package_facts needs python3-apt, which this machine - where these tests run the role's files - lacks.
    text = "\n".join(path.read_text() for path in (ROLE / "tasks").glob("*.yml"))
    assert "package_facts" not in text.replace("# dpkg-query rather than package_facts", "").replace(
        "package_facts needs", ""
    )
    assert "dpkg-query" in (ROLE / "tasks" / "ownership.yml").read_text()


def _configure_block() -> dict:
    """configure.yml's Tailscale block, as the configure play runs it."""
    plays = yaml.safe_load((REPO / "playbooks" / "configure.yml").read_text())
    play = next(play for play in plays if play.get("name") == "Configure Claude development VMs")
    return play["tasks"][0]


@pytest.fixture(scope="module")
def switched_off(tmp_path_factory):
    """configure.yml's own block with Tailscale off: a VM it never reached, one it installed it on, and one on.

    The whole role runs here, main.yml and all, so nothing may reach this machine's apt, systemd or tailscaled:
    check mode, which writes nothing; no tailscaled unit; the installed VM's marker without a package, as a run
    that failed half way leaves it; and the VM that is on, a Tailscale installed by hand, which the role only reads.
    Off changes nothing on a real VM either - the role's Molecule scenario holds that (side_effect.yml).
    """
    root = tmp_path_factory.mktemp("tailscale-off")
    hosts = _hosts(
        root,
        {
            "never": {"ours": False, "package": False, "tailscale_enabled": False},
            "installed": {"package": False, "tailscale_enabled": False},
            "on": {"ours": False, "ts": _joined("on", hostname="mine")},
        },
    )
    (root / "installed" / "markers" / "tailscale-installed").write_text("installed by the role\n")
    playbook = root / "configure-tailscale.yml"
    play = {
        "name": "Configure's Tailscale",
        "hosts": "claude_vms",
        "gather_facts": False,
        "tasks": [_configure_block()],
    }
    playbook.write_text(json.dumps([play]))
    extra = EXTRA | {"tailscale_unit_path": str(root / "no-such-unit")}
    report = _run(root, playbook, hosts, "-e", json.dumps(extra), "--forks", "3", "--check")
    return root, report


def test_off_runs_nothing_of_the_role_where_it_never_installed_tailscale(switched_off):
    root, report = switched_off
    assert report["rc"] == 0, _failures(report)
    ran = [name for name, host, result in _results(report) if host == "never" and not result.get("skipped")]
    assert ran == ["Look for a Tailscale this project installed, now that it is off"], ran
    assert _calls(root, "never") == []


def test_off_leaves_a_tailscale_the_role_installed_as_it_is_and_says_so(switched_off):
    root, report = switched_off
    said = _messages(report, "unmanaged | Say that Tailscale is left as it is")
    assert said == {
        "installed": (
            "installed: tailscale_enabled is false, so the Tailscale this project installed here is left as it is,"
            ' unmanaged: no run changes it until vpn is tailscale again. Taking it off is by hand ("Turning it off"'
            " in docs/guides/tailscale.md)."
        )
    }, said
    # Nothing but dpkg's word read there: no tailscale command, so no logout, and no file of the role's moved.
    assert _calls(root, "installed") == []
    assert (root / "installed" / "markers" / "tailscale-installed").exists()
    # On, the stat is skipped and the role runs as ever.
    ran = {name for name, host, result in _results(report) if host == "on" and not result.get("skipped")}
    assert "Look for a Tailscale this project installed, now that it is off" not in ran
    assert any(name.startswith("tailscale : ") for name in ran), ran


def test_configure_runs_the_role_last_in_a_rescued_block_and_deploy_defers_its_failure():
    plays = yaml.safe_load((REPO / "playbooks" / "configure.yml").read_text())
    play = next(play for play in plays if play.get("name") == "Configure Claude development VMs")
    block = play["tasks"][0]
    assert block == _configure_block()
    assert block["tags"] == ["tailscale"]
    # Off, one read decides whether the role runs at all: only where it installed Tailscale. On the task, not the
    # block, whose condition its rescue would share.
    # And by its directory's 1.x name, which the role moves first (2.x): a Tailscale 1.x installed is still found.
    marker, marker_1x, role = block["block"]
    assert marker["ansible.builtin.stat"] == {"path": "{{ tailscale_installed_marker_path }}"}
    assert marker["when"] == "not (tailscale_wanted | bool)"
    assert marker_1x["ansible.builtin.stat"] == {
        "path": "{{ tailscale_marker_dir_1x }}/{{ tailscale_installed_marker_path | basename }}"
    }
    assert marker_1x["when"] == "not (tailscale_wanted | bool) and tailscale_marker_dir_1x | length > 0"
    assert role["ansible.builtin.import_role"] == {"name": "tailscale"}
    assert role["when"] == (
        "tailscale_wanted | bool or claude_vm_tailscale_marker.stat.exists | default(false)"
        " or claude_vm_tailscale_marker_1x.stat.exists | default(false)"
    )
    assert "when" not in block
    assert any("claude_vm_configure_failures" in json.dumps(task) for task in block["rescue"])
    assert "tailscale" not in [role["role"] for role in play["roles"]]
    last = plays[-1]
    assert last["tags"] == ["always"]
    assert "not (claude_vm_configure_in_deploy | default(false) | bool)" in last["tasks"][0]["when"]
    deploy = yaml.safe_load((REPO / "deploy.yml").read_text())
    imported = next(play for play in deploy if play.get("ansible.builtin.import_playbook") == "playbooks/configure.yml")
    assert imported["vars"]["claude_vm_configure_in_deploy"] is True
    assert imported["vars"]["tailscale_sign_in_follows"] == "{{ deploy_sign_in }}"


# ------------------------------------------- every test setup kept off Tailscale ---
def _runs_the_role(scenario: Path) -> bool:
    return any(
        re.search(r"configure\.yml|deploy\.yml|role: tailscale|name: tailscale", path.read_text())
        for path in scenario.glob("*.yml")
        if path.name != "molecule.yml"
    )


@pytest.mark.parametrize("scenario", sorted((REPO / "molecule").glob("*/")), ids=lambda path: path.name)
def test_every_playbook_scenario_that_runs_the_role_keeps_tailscale_off_the_network(scenario):
    # As login_desktop's guard reads it: a VM provisioning or deploy adds at
    # runtime has only group_vars/all; one listed among the platforms has its
    # host_vars on top, and a container prepare.yml can put the stand-in on.
    if not _runs_the_role(scenario):
        return
    molecule = yaml.safe_load((scenario / "molecule.yml").read_text())
    platforms = [p["name"] for p in molecule.get("platforms", []) if "claude_vms" in p.get("groups", [])]
    runtime = any(re.search(r"provision\.yml|deploy\.yml", path.read_text()) for path in scenario.glob("*.yml"))
    group_all = _scenario_vars(sorted([*scenario.glob("group_vars/all/*.yml"), *scenario.glob("group_vars/all.yml")]))
    if runtime:
        assert group_all.get("tailscale_upload_logs") is False, f"{scenario.name}: group_vars/all"
    for host in platforms:
        found = {**group_all, **_scenario_vars(sorted(scenario.glob(f"host_vars/{host}.yml")))}
        assert found.get("tailscale_upload_logs") is False, (scenario.name, host)
    if platforms:
        prepare = (scenario / "prepare.yml").read_text()
        # The image scenario prepares its container as the configure scenario does, by importing that play.
        if "../configure/prepare.yml" in prepare:
            prepare = (scenario.parent / "configure" / "prepare.yml").read_text()
        assert "fake_tailscale.sh" in prepare and "dest: /usr/local/bin/tailscale" in prepare, scenario.name


def test_the_role_scenario_keeps_tailscale_off_the_network():
    scenario = ROLE / "molecule" / "default"
    converge = yaml.safe_load((scenario / "converge.yml").read_text())
    for play in converge:
        for role in play.get("roles", []):
            assert role["vars"]["tailscale_upload_logs"] is False
            assert role["vars"]["tailscale_login_desktop"] is False
    prepare = (scenario / "prepare.yml").read_text()
    assert "fake_tailscale.sh" in prepare and "dest: /usr/local/bin/tailscale" in prepare


def test_the_vagrantfile_keeps_tailscale_off_the_network():
    # Vagrant loads no group_vars, so the role's own defaults - logs on - would apply.
    text = (REPO / "Vagrantfile").read_text()
    assert re.search(r"^\s*tailscale_upload_logs: false,", text, flags=re.M)
    assert re.search(r'^\s*tailscale_auth_key: "",', text, flags=re.M)


def test_every_role_scenario_is_in_the_justfile_and_ci():
    # Both lists are written by hand: a role left out of them is never tested.
    with_scenarios = {path.parent.parent.name for path in (REPO / "roles").glob("*/molecule/default")}
    evaluated = subprocess.run(
        [JUST, "--evaluate", "scenario_roles"], cwd=REPO, capture_output=True, text=True, check=True
    )
    roles = set(evaluated.stdout.split())
    ci = yaml.safe_load((REPO / ".github" / "workflows" / "ci.yml").read_text())
    matrix = set(ci["jobs"]["molecule"]["strategy"]["matrix"]["role"])
    assert with_scenarios == roles == matrix, (with_scenarios, roles, matrix)


def test_a_harness_run_finds_a_stand_in_tailscale_never_this_machine_s(tmp_path):
    # This Mac may have the real CLI on the PATH a run inherits. A run's own
    # PATH resolves tailscale to the failing stand-in, and a host's bin/ to the fake.
    path = _env(tmp_path)["PATH"]
    assert "tailscale" in GUARDED_TOOLS
    assert shutil.which("tailscale", path=path) == str(tmp_path / ".desktop" / "tailscale")
    hosts = _hosts(tmp_path, {"probe": {}})
    assert hosts["probe"]["tailscale_login_desktop"] is False
    assert shutil.which("tailscale", path=f"{tmp_path / 'bin'}:{path}") == str(tmp_path / "bin" / "tailscale")


def test_the_inventory_wires_the_desktop_switch_into_the_role():
    defaults = yaml.safe_load((REPO / "inventory" / "group_vars" / "all" / "defaults.yml").read_text())
    assert re.fullmatch(r"\{\{\s*login_desktop\s*\}\}", defaults["tailscale_login_desktop"])


@pytest.mark.parametrize(
    ("name", "label"),
    [
        ("alpha", "alpha"),
        ("Alpha.Lab", "alpha-lab"),
        ("my_vm", "my-vm"),
        ("x..y", "x-y"),
        ("--a--", "a"),
        ("a" * 70, "a" * 63),
        # Cut to 63, then no "-" left at its end.
        ("a" * 62 + "-b", "a" * 62),
    ],
)
def test_a_vm_s_name_is_made_one_dns_label(name, label):
    from claude_vm.status import settings
    from claude_vm.vpn.tailscale import tailscale_label

    assert tailscale_label(name) == label == settings.dns_label(name)


def test_the_machine_name_is_made_by_the_one_rule_destroy_s_release_compares_with():
    # The role's default, the status engine and the machine names of the other VMs destroy's release compares a
    # device's name with: one function, the others' made from their names (the destroy play passed them as they are,
    # until K24 deleted it).
    defaults = yaml.safe_load((ROLE / "defaults" / "main.yml").read_text())
    assert defaults["tailscale_hostname"] == "{{ inventory_hostname | tailscale_label }}"
    variables = yaml.safe_load((ROLE / "vars" / "main.yml").read_text())
    assert (
        "tailscale_release_other_vms | tailscale_sibling_labels(tailscale_hostname, inventory_hostname)"
        in (variables["tailscale_api_sibling_names"])
    )


@pytest.mark.parametrize(
    ("others", "hostname", "name", "labels"),
    [
        # The default: each other VM's own label.
        (["web-2", "DB"], "web", "web", ["db", "web-2"]),
        # A machine name of the user's own, with this VM's label inside it: the same around each other's.
        (["web-2"], "dev-web", "web", ["dev-web-2"]),
        (["web-2"], "web-lab", "web", ["web-2-lab"]),
        (["Web.2"], "Dev-Web", "web", ["dev-web-2"]),
        # This VM's label in two places: either may be where the name went.
        (["y"], "x-lab-x", "x", ["x-lab-y", "y-lab-x"]),
        # Two VMs' names that make one machine name: this VM's own is among the others'.
        (["alpha.lab"], "alpha-lab", "alpha-lab", ["alpha-lab"]),
        # A machine name with no label of the VM's name in it, one for every VM: nothing tells them apart.
        (["db"], "devbox", "web", ["devbox"]),
        (["db"], "devbox", "--", ["devbox"]),
        # No other VM: nothing to compare.
        ([], "devbox", "web", []),
        (["--"], "devbox", "web", []),
    ],
)
def test_the_other_vms_machine_names_are_made_as_this_vm_s(others, hostname, name, labels):
    from claude_vm.vpn.tailscale import tailscale_sibling_labels

    assert tailscale_sibling_labels(others, hostname, name) == labels


def test_the_other_vms_names_are_a_list():
    from claude_vm.vpn.tailscale import tailscale_sibling_labels

    with pytest.raises(ValueError, match="as a list"):
        tailscale_sibling_labels("web-2", "web", "web")
