"""The new engine's tests and what keeps them off this machine (docs/architecture/testing.md §11.1).

Each test here is a rule a later change could break. Every test of a file tests/unit/test_aw_*.py, or the add-on's
test_control_*.py, is marked `engine`, which `just test engine` runs alone, and runs with AGENT_WAREHOUSE_HOME in its
own directory (conftest.py's aw_home). In its own process, aw_kit's engine_guard keeps it as a run is kept, by a
MonkeyPatch of its own that the test's monkeypatch.undo() never reaches: its home for HOME and the XDG folders, failing
stand-ins first on PATH, a list of names for its environment, and loopback alone for its connections; a stand-in
reached, a connection refused, or a PATH of the test's own that finds this machine's programs ahead of the stand-ins
fails it. A folder of the test's own programs goes first only by first_on_path, held to the test's own directory, and a
fixture of an engine file wider than one test, which runs outside the guard, is named in WIDER_THAN_A_TEST with why. No
test runs tools/aw but through tests/unit/aw_kit.py, whose runs inherit that list of names, start with the stand-ins
first on PATH, and fail their test when one was reached; a test's env= never lifts one. A secret the engine holds is a
`Secret`, never said, and only the modules REVEALS names read its value. No module of the engine imports a package the
cutover removes, or pydantic but control/, and the packages a verb needs are the product's own dependencies but those
two. No module outside control/ and the add-on's own tests imports control or a package of the add-on's dependency group
`control`, and every other new subpackage imports without fido2 and segno, which only that group brings. Every install
that runs the engine has the seed's writer, pycdlib, whatever groups it syncs, and a seed is built in what the
release's sync installs (card E16). And every
pytest a test of the suite starts, the engine's or today's, starts through harness.pytest_command, with a new temporary
folder of its own (--basetemp) and no cache, so that no other pytest's clean-up changes what it says and none deletes
another's. An HTTP server a unit test makes is servers.py's, bound with no lookup of its address's name, wherever its
class or maker is named or imported by name. A log a stand-in or a fake may still be writing is read to its last whole
line, and the fake Proxmox leaves no file open at its fixture's end. No test puts a descriptor at a number it picked,
nor closes or wraps one (BY_HAND names the exceptions): it copies them with harness.placed. And every scenario of
molecule/ removes its containers' anonymous volumes with them.
"""

from __future__ import annotations

import ast
import contextlib
import copy
import dataclasses
import functools
import gc
import http.server
import importlib
import inspect
import io
import json
import logging
import os
import pickle
import re
import resource
import shutil
import signal
import socket
import subprocess
import sys
import warnings
from collections.abc import Iterable, Iterator
from pathlib import Path

import aw_kit
import harness
import pytest
import tomllib
import yaml
from aw_kit import (
    AW,
    ENTRY,
    Offline,
    aw_at_a_terminal,
    environment,
    imports_of,
    run_aw,
    run_launcher,
    searched_for,
    stand_ins,
)
from conftest import ENGINE_FILES
from harness import PASSED_ON, REPO, repo_files, repo_texts
from servers import Server, ThreadingServer
from test_aw_children import _dotted, _names
from test_aw_packages import NEW, _is_python, _package
from test_aw_transport import _imports

from claude_vm.cli import dispatch, main
from claude_vm.fleet import paths, vault_verb, vaultkey
from claude_vm.guest import bundle
from claude_vm.schema.words import VERBS
from claude_vm.secret import MARK, Secret

UNIT = REPO / "tests" / "unit"
# A 2.x test file, which tests/unit/conftest.py must leave unmarked: one that is cheap to collect.
UNMARKED = UNIT / "test_anchors.py"
SECRET = "unit-test-aw-secret-value"

# The modules that read a Secret's value, each with why: the one place it is sent on.
REVEALS: dict[str, str] = {
    "lib/claude_vm/guest/desired.py": "the VMs' password and the host's token, read in keyed alone into an HMAC, whose"
    " digest alone leaves it (card F28)",
    "lib/claude_vm/vendors/transport.py": "a request's header or form value, a token's above all, read in _plain alone",
    "lib/claude_vm/runs/ask.py": "what a question shows, the recovery key a hand-over mints above all, written at the"
    " terminal alone and never an event (card L18h)",
    "lib/claude_vm/ssh/runner.py": "a child's standard input, a password or a sign-in's code above all, read in _bytes"
    " alone and written to the child",
    "lib/claude_vm/fleet/sealed.py": "the vault's plaintext and its key, each value read in _plain and the key in"
    " _identity alone, and encrypted in memory before anything is written",
    "lib/claude_vm/engine/init.py": "the token's secret given, compared in _same alone with the one the vault holds for"
    " its host, so that init never writes over it; and a hidden answer typed at init's question, held to its kind in"
    " _kind_of alone and wrapped again at once (card E5): never sent on, written or said",
    "lib/claude_vm/cli/status.py": "the vault's key, read in _across alone and written to each host's read it starts,"
    " on its standard input (card G44): never in a file, a command's words or said",
    "lib/claude_vm/cli/status_inputs.py": "aw status's settings, handed to today's status engine as its own were: the"
    " VM user's sudo password, read when the"
    " engine asks for one and sent on the probe's standard input alone (password_of), and Tailscale's key read for its"
    " kind alone (_vm), never kept or said",
    "lib/claude_vm/control/bootstrap.py": "the store's passphrase, the host's two tokens and the tailnet's key, read"
    " when the hand-over sends them on the control VM's ssh's standard input alone (card L18c), and the passphrase"
    " typed twice compared in _passphrase, and the export's passphrase sent the same way to the import step (card"
    " L19c): never in a file, a command's words or said",
    "lib/claude_vm/control/handover.py": "each secret of the imported export's vault, read in imported alone into the"
    " key holder's secret.put on its socket (card L19c): never written to the service's state or said",
    "lib/claude_vm/fleet/settings_verb.py": "each secret the vault holds, read in _hunted alone for its length, so that"
    " a write looks for none shorter than four characters in a value, as 2.x's settings tool did, and the key that"
    " opened it, read there for its data, which no value may hold: never sent on, written or said",
    "lib/claude_vm/fleet/export.py": "an export's passphrase, read in _sealed and _opened alone for age's own call"
    " that seals or opens the export, the key made for the export alone, read in write alone into the export's"
    " archive, sealed before it is written, and each key given to open one, read in _opened alone into age's"
    " identity (card D14): never in a file in the clear, a command's words or said",
    "lib/claude_vm/fleet/vault_verb.py": "the vault's values, read in _plain alone: written into the editor's document,"
    " the one file that holds them in the clear, at 0600 in a folder of its own and deleted once the editor ends, and"
    " compared with what the editor left (card D11): never sent on, in a command's words or said",
    "lib/claude_vm/guest/layer1.py": "the become password of a machine whose sudo asks (card F24), read in _become"
    " alone to hold it to one line, and in _serve's answer alone, written on the socket of the run's directory to the"
    " run's own user, for a name the run declared for the child: never in a file, a command's words or said",
    "lib/claude_vm/pve/access.py": "an administrator's one-time code, read in _answer alone to hold it to its digits"
    " and wrapped again at once as the second step's password, totp:<code>, which the transport sends (card B14): never"
    " written or said",
    "lib/claude_vm/guest/remote.py": "the VM user's sudo password, read in forms_of alone, once a run at its first ask"
    " and by aw status for a password a VM's sudo did not take (card J22), to make the forms a machine may say it back"
    " in, each wrapped again at once as a Secret and struck from what the machine said (card F33): never sent on,"
    " written or said",
    "lib/claude_vm/guest/signin/github.py": "the one-time code of GitHub's device flow (card F18), read in attend"
    " alone for the one line that shows it, given to the caller's show (in a run the agents' server started, written"
    " on the descriptor it handed, runs/detached.py's handed, card I8) or, only where the job is attached and its"
    " standard input and error are a terminal, written on its standard error, and in _copy alone, written to a"
    " clipboard program's standard input under login_desktop: never in an event, a file, a detached run's text log or"
    " a command's words",
    "lib/claude_vm/guest/signin/__init__.py": "a Claude sign-in's pasted code (card F17), read in pasted alone for the"
    " space around it, taken off, and wrapped again at once, so that a blank code is no answer: never sent on, written"
    " or said",
    "lib/claude_vm/guest/signin/keeper.py": "the address the browser came back to, which carries Claude's"
    " authorization code (card F26), read in callback, held to the attempt's port and state and returned still a"
    " Secret, and in returning for its form alone; sent on only by returned, as RETURNER's standard input on the"
    " machine, to claude's own callback (card L21k): never written or said",
    "lib/claude_vm/guest/layer2/claude_settings.py": "the vault's anthropic_api_key, read in api_key for whether one"
    " is set, in managed, where it goes into settings.json's env as today's settings.yml puts it, and in _owner alone,"
    " on a listed machine, for its SHA-256, which the marker of the key the product wrote holds (card J10); struck from"
    " every event of the run before the probe reads anything, and sent on the step's standard input alone (write_file)"
    " (card F11): never in a command's words or said",
    "lib/claude_vm/guest/layer2/github.py": "the store's github_token, read in token for whether one is set and in"
    " _digest alone for the digest the marker holds, struck from every event of the run before the probe reads anything"
    " and sent on gh auth login's standard input alone, as the runner's Secret (card F12): never in a command's words,"
    " a file or said",
    "lib/claude_vm/engine/release.py": "the store's github_token, read in github alone for its digest, compared with"
    " the digest of the token gh holds on the machine, which the machine computes, to say whose token it signed out"
    " with (card G14): never sent on, written or said",
    "lib/claude_vm/guest/layer2/tailscale.py": "the store's tailscale_auth_key, read in _key alone for whether one is"
    " set and whether it is an OAuth client's secret, struck from every event of the run before the probe reads"
    " anything and sent on tailscale up's standard input alone, as the runner's Secret, once (card F14): never in a"
    " command's words, a file, an event or said",
    "lib/claude_vm/control/keys/store.py": "the key holder's secrets, read in put to seal each to the store's"
    " recipient and in rekey to seal each again to the new one, and each slot's secret, read in _wrapped and"
    " _unwrapped alone for age's own call that wraps or opens the identity (card L9): never written in the clear or"
    " said",
    "lib/claude_vm/control/keys/service.py": "a secret or an input released to the job a grant names, read in _get and"
    " _input_take alone into the answer on that job's own connection, and an App's key, read in _jwt alone to sign"
    " (card L9): never in the release log or said",
    "lib/claude_vm/control/job/status_read.py": "the read job's probe key, read in read alone and written to its own"
    " ssh-agent's ssh-add, each host's audit token, read in _one alone into that host's read's standard input (card"
    " L14), and the hop's key, read in _hop_added alone onto ssh-add's (card L46b): never in an argument, an event or a"
    " file",
    "lib/claude_vm/control/job/reach.py": "the hop's key, read in _hopped alone onto the standard input of the ssh-add"
    " that gives it to the job's own ssh-agent for the hop (card L46c): never in an argument, an event or a file",
    "lib/claude_vm/control/keys/relay.py": "the store's fleet_ssh_key, read in Agent._add alone onto ssh-add's"
    " standard input, which hands it to OpenSSH's agent, and in _public for the public half it carries in the clear"
    " (card L11): never in a command's words, a file, the release log or said",
    "lib/claude_vm/control/service/signins.py": "a Claude sign-in's pasted code (card L27), or the address a client's"
    " browser came back to, which carries Claude's authorization code (card L21k), read in coded for its form and in"
    " put alone into the key holder's input.put for the job that completes the attempt, on the service's own"
    " connection: never in the store, an audit row, a job's arguments, an event or said",
    "lib/claude_vm/control/job/main.py": "a secret a job's work puts, read in Context.put alone into the request on the"
    " job's own connection to the key holder (card L28), and the GitHub App's ID a JWT is signed for, in Context.signed"
    " alone (card L29): never in an event, the record or said",
    "lib/claude_vm/control/job/github.py": "the owner's GitHub login, read in _renewed alone into gh's hosts.yml in the"
    " job's private HOME, 0600 in gh's folders of 0700 there, removed as the work ends, and, with the token kept"
    " beside it, to compare it with what gh holds; the token, the refused login and the machines that took it, each"
    " read into a SHA-256 alone (card L28): the token and both refresh tokens struck from every event, never said",
    "lib/claude_vm/control/job/github_app.py": "the GitHub App's token as GitHub minted it, read in Mint.__call__ alone"
    " into the job's held secrets, so that it is struck from every event, then offered to gh on the machine on its"
    " standard input by layer 2's step (card L29): never said",
    "lib/claude_vm/control/job/github_manifest.py": "the GitHub App's private key as GitHub's conversion gave it, read"
    " in Flow.kept alone into the job's held secrets, so that it is struck from every event, then put in the key holder"
    " on the job's own connection (card L29b): never in a file, an event or said",
    "lib/claude_vm/control/client/app.py": "the page's state with GitHub's code (github_manifest.handed), read in"
    " Asking.complete alone into input.put's value on the key holder's input channel, the complete's one redirect"
    " input (card L46h): never in a call's arguments, an event or said",
    "lib/claude_vm/control/client/bridged.py": "the controller's passphrase as typed at the computer, read in"
    " Bridged._rekeyed alone into rekey's argument on the key holder's input channel, once a person approved the"
    " re-key (card L74): never in a call to the service, an event or said",
    "lib/claude_vm/status/held.py": "the key holder's secrets a status read asks of, read in of alone for whether"
    " each is blank and the Tailscale key an OAuth client's, never sent on (card L46j)",
    "lib/claude_vm/control/client/login.py": "Claude's code as pasted at the client, or the address the browser came"
    " back to here, which carries Claude's authorization code (card L21k), read in _attended alone into"
    " signin.complete's argument, the one way the service takes a code (card L27), which puts it at the key holder as"
    " that job's input and writes it nowhere (card L21e): never in another call, an event or said",
    "lib/claude_vm/vendors/github.py": "a GitHub App manifest's one-time code, read in GitHub.converted to hold it to"
    " GitHub's characters and in _convert alone into the conversion's path, where GitHub's API takes it (card L29b):"
    " never in an error, which names the call with <code>, or said",
}

# The fixtures of the engine's test files whose scope is wider than one test, each with why it may be: pytest makes
# such a fixture before the guard of a test's own process holds and ends it after the guard lets go, so it runs with the
# developer's PATH, environment and home, and the network open (docs/architecture/testing.md §11.1).
WIDER_THAN_A_TEST: dict[str, str] = {
    "test_aw_fleet_paths.py::module_runs_environment": "harness._env of a directory of its own, what a module's run"
    " made before its tests is given, and the installed program's folders as the developer's environment names them,"
    " paths it opens none of: it starts nothing and reaches nothing",
    "test_aw_pve_agent.py::pki": "a certificate authority made in process with cryptography, for the fake Proxmox: it"
    " starts nothing and reaches nothing",
    "test_aw_pve_reads.py::pki": "a certificate authority made in process with cryptography, for the fake Proxmox: it"
    " starts nothing and reaches nothing",
    "test_aw_pve_reads.py::other_pki": "another such authority, of another subject, made the same way",
    "test_aw_pve_reads.py::misnamed_pki": "another such authority, whose node's certificate names another address than"
    " the fake's, made the same way",
    "test_aw_access_objects.py::pki": "a certificate authority made in process with cryptography, for the fake"
    " Proxmox: it starts nothing and reaches nothing",
    "test_aw_pve_access.py::pki": "a certificate authority made in process with cryptography, for the fake Proxmox:"
    " it starts nothing and reaches nothing",
    "test_control_bootstrap.py::pki": "a certificate authority made in process with cryptography, for the fake Proxmox:"
    " it starts nothing and reaches nothing",
    "test_control_bootstrap.py::host": "the fake Proxmox an administrator logs in to, shared by the module's tests:"
    " each makes a control VM of its own name and VMID, and none removes one",
    "test_control_bootstrap.py::two": "the fleet's second host, a fake Proxmox beside host's, shared by the module's"
    " two-host tests (card L19b): each marks its pool and makes its read-only token, and none makes a VM there",
    "test_aw_pve_writes.py::pki": "a certificate authority made in process with cryptography, for the fake Proxmox: it"
    " starts nothing and reaches nothing",
    "test_aw_pve_storage.py::pki": "a certificate authority made in process with cryptography, for the fake Proxmox:"
    " it starts nothing and reaches nothing",
    "test_aw_record.py::pki": "a certificate authority made in process with cryptography, for the fake Proxmox: it"
    " starts nothing and reaches nothing",
    "test_aw_engine_template.py::pki": "a certificate authority made in process with cryptography, for the fake"
    " Proxmox: it starts nothing and reaches nothing",
    "test_aw_engine_golden.py::pki": "a certificate authority made in process with cryptography, for the fake"
    " Proxmox: it starts nothing and reaches nothing",
    "test_aw_engine_template.py::signer": "an RSA key made in process with cryptography, the image vendor's stand-in"
    " that signs the build's checksum list: it starts nothing and reaches nothing",
    "test_aw_transport.py::pki": "a certificate authority made in process with cryptography: it starts nothing and"
    " reaches nothing",
    "test_aw_transport.py::other_pki": "another such authority, made the same way",
    "test_aw_vendor_trust.py::pki": "a certificate authority made in process with cryptography: it starts nothing and"
    " reaches nothing",
    "test_aw_vendor_trust.py::other_pki": "another such authority, of another subject, made the same way",
    "test_aw_claude_install.py::pki": "a certificate authority made in process with cryptography, for the fake"
    " download server and the stand-in machine's curl: it starts nothing and reaches nothing",
    "test_aw_claude_install.py::signer": "an RSA key made in process with cryptography, the vendor's stand-in that"
    " signs a release's manifest: it starts nothing and reaches nothing",
    "test_aw_downloads.py::pki": "a certificate authority made in process with cryptography, for the fake download"
    " server's TLS: it starts nothing and reaches nothing",
    "test_aw_downloads.py::other_pki": "another such authority, of another subject, made the same way",
    "test_aw_downloads.py::signer": "an RSA key made in process with cryptography, the vendor's stand-in that signs a"
    " test's manifests and lists: it starts nothing and reaches nothing",
    "test_aw_downloads.py::stranger": "another such key, which is not the vendor's, made the same way",
    "test_aw_tailscale_api.py::pki": "a certificate authority made in process with cryptography, for the fake"
    " Tailscale's TLS: it starts nothing and reaches nothing",
    "test_aw_tailscale_api.py::other_pki": "another such authority, of another subject, made the same way",
    "test_aw_github.py::pki": "a certificate authority made in process with cryptography, for the fake GitHub's TLS:"
    " it starts nothing and reaches nothing",
    "test_aw_aliases.py::worker_fleet": "a folder of pytest's own for the worker, and nothing in it: the fleet"
    " fleet_fixture.whole_fleet copies into each test's home is made there by the first test that asks, under that"
    " test's guard, its fake ended there (card A47): it starts nothing and reaches nothing",
    "test_aw_create.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_adopt.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_destroy.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_release_machine.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_automation_account.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_controller_lines.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_control_adopting.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_retiring.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_control_released.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_dry_run.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_engine_init.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_engine_init_checks.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_control_machines.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_control_retire_run.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_fleet_import.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_rekey.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_control_take_over.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_engine_template.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_fleet.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_fleet_deploy.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_mcp_cap.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_routes.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_status_hosts.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_status_inputs.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_status_live.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_status_machines.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_status_pool.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_status_read.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_status_roles.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_status_route.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_control_status_read.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_control_destroy.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_control_opening.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_carry.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_claims.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_code.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_deploy.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_configure.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_configure_parts.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_destroy_save.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_handoff.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_repo_sync.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_release.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_fleet_keys.py::worker_fleet": "the same folder, for this module's tests, made the same way",
    "test_aw_session_notes.py::notes": "test_session_notes.py's variants, each rendered by ansible-playbook through"
    " harness._run under harness._env in a directory of its own, as that file rendered them before K24 moved its"
    " cases here: it reaches nothing, and starts only ansible-playbook against localhost",
}


def _engine_files() -> list[Path]:
    files = repo_files("tests/unit", untracked=True)
    return [path for path in files if path.name.startswith(ENGINE_FILES) and re.fullmatch(r"\w+\.py", path.name)]


# ---------------------------------------------------------------- the marker and the home ----

# Loaded into a collection of its own (`pytest --collect-only -p`): each test it collected, the file it is in, whether
# it is marked engine, and which fixture gives it aw_home, at what scope.
PROBE = """
import json
import os


def pytest_collection_finish(session):
    seen = []
    for item in session.items:
        defs = item._fixtureinfo.name2fixturedefs.get("aw_home", ())
        seen.append(
            {
                "file": item.path.name,
                "engine": item.get_closest_marker("engine") is not None,
                "trial": item.get_closest_marker("trial") is not None,
                "home": [defs[-1].func.__module__, defs[-1].scope] if defs else None,
            }
        )
    with open(os.environ["AW_PROBE"], "w") as out:
        json.dump(seen, out)
"""


def _probed(tmp_path: Path, files: list[Path], *given: str) -> list[dict]:
    """What a collection of files saw, as the suite collects them, with given's words beside: PROBE's list."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "aw_probe.py").write_text(PROBE)
    env = {name: value for name, value in os.environ.items() if name in PASSED_ON or name.startswith("LC_")}
    collected = subprocess.run(
        harness.pytest_command(tmp_path, "--collect-only", "-q", "-p", "aw_probe", *given)
        + ["-c", str(REPO / "pyproject.toml"), "--rootdir", str(REPO), *map(str, files)],
        cwd=tmp_path,
        env={**env, "AW_PROBE": str(tmp_path / "seen.json")},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert collected.returncode in (0, 5), collected.stdout + collected.stderr
    return json.loads((tmp_path / "seen.json").read_text())


def test_every_engine_test_is_marked_and_runs_in_its_own_home(tmp_path) -> None:
    # Collected as the suite collects them, by tests/unit/conftest.py's hook: every test_aw_*.py and the add-on's
    # test_control_*.py file on the branch,
    # those written before the marker included, and a 2.x file that must stay unmarked; the trials too, which only a
    # run given --trials collects.
    files = _engine_files()
    assert UNIT / "test_aw_guards.py" in files and UNIT / "test_control_names.py" in files and UNMARKED.exists(), files
    seen = _probed(tmp_path, [*files, UNMARKED], "--trials", str(tmp_path / "trials"))
    assert {item["file"] for item in seen} == {path.name for path in files} | {UNMARKED.name}
    engine = [item for item in seen if item["file"] != UNMARKED.name]
    unmarked = [item for item in engine if not item["engine"]]
    assert unmarked == [], "every test of a test_aw_*.py or test_control_*.py file is marked engine"
    assert [item for item in seen if item["file"] == UNMARKED.name and item["engine"]] == []
    # conftest.py's own aw_home, made for each test: never one a file defines over it, nor one shared by a module.
    homes = [item for item in engine if item["home"] != ["conftest", "function"]]
    assert homes == [], "use conftest.py's aw_home: never define one in a test file, nor give it another scope"


TRIALS = UNIT / "test_aw_trials.py"


def test_the_trials_are_left_out_of_every_run_but_one_given_a_folder_for_their_findings(tmp_path) -> None:
    # No shard, no -m engine and no gate collects a test marked trial: only a run given --trials, which collects each
    # of them marked trial and engine, so that the engine's guard holds them too (docs/development/testing.md).
    asked = _probed(tmp_path / "with", [TRIALS, UNMARKED], "--trials", str(tmp_path / "trials"))
    trials = [item for item in asked if item["file"] == TRIALS.name]
    assert trials and all(item["trial"] and item["engine"] for item in trials), trials
    assert [item for item in asked if item["file"] == UNMARKED.name and item["trial"]] == []
    for given in ((), ("-m", "engine"), ("-m", "trial")):
        seen = _probed(tmp_path / "-".join(("without", *given)), [TRIALS, UNMARKED], *given)
        assert [item for item in seen if item["trial"]] == [], given


# The tests outside the engine's that failed when the faults a short-set change can make were planted and the whole
# suite was run over them once, on a test machine (docs/architecture/testing.md §11.1), and the one found by reading: by
# fault, each test by its file and its name, every case of it. Each must be marked `tree` through conftest.py's TREE, so
# that just test --short runs it, and each entry of TREE must hold one of them, so that none is there unsaid. Planted
# too, and failing nothing but the file map or a generated page: a new playbook, group_vars file, tool and scenario
# file, a new task file of a role, and a new engine test that tests/unit/durations.json does not name. A new file in a
# folder Ansible reads whole meets more of the guards when it carries a fault of theirs (review 18 planted three), none
# of them in the set: tools/check short refuses it instead.
FOUND: dict[str, set[str]] = {
    "a pattern that ends in a dollar, held with match, in a new module": {
        "test_anchors.py::test_every_pattern_that_holds_a_value_ends_at_the_end_of_the_text",
        "test_claude_vm.py::test_a_vm_name_is_matched_whole_wherever_the_core_checks_one",
    },
    "a link to a page, and one to an anchor, that are not there": {
        "test_docs.py::test_the_site_builds_strictly",
        "test_docs.py::test_every_heading_reaches_its_built_page",
        "test_docs.py::test_every_page_renders_the_same_on_github_and_on_the_site",
        "test_docs.py::test_every_mermaid_fence_becomes_a_diagram",
    },
    "a row taken out of the engine's list of what it writes on the computer, and a pattern of the table's that a"
    " code element renders short": {
        "test_docs_table.py::test_the_section_holds_every_row_of_today_s_list_and_the_engine_s_new_ones",
        "test_docs_table.py::test_every_row_of_the_commands_renders_whole_on_github",
    },
    "a page under docs/ that does not exist, named in a new module": {
        "test_docs.py::test_every_docs_page_the_repository_names_exists",
    },
    "a path that does not exist, in a code span of CLAUDE.md": {
        "test_docs.py::test_every_repository_path_in_a_code_span_is_a_file_or_one_git_ignores",
    },
    "a closing tag in a code span": {"test_docs.py::test_no_code_span_holds_a_closing_tag"},
    "a section cited with no link": {"test_docs.py::test_every_cross_page_section_reference_is_a_link"},
    "a page in no nav, and one at the top of docs/": {
        "test_docs.py::test_every_page_is_in_the_nav_and_every_nav_entry_is_a_page",
    },
    "a generated section edited by hand, and a new task file of a role": {
        "test_docs.py::test_generated_sections_are_up_to_date",
    },
    "a new file in tools/, tests/molecule/, playbooks/ and inventory/group_vars/all/": {
        "test_docs.py::test_the_file_map_names_every_file_of_the_folders_it_lists",
    },
    "an aw command line no verb takes, and a just one no recipe takes, on a page": {
        "test_commands.py::test_every_aw_command_named_is_one_the_table_accepts",
        "test_commands.py::test_every_just_command_named_is_one_the_justfile_accepts",
    },
    "a new core module that loads subprocess when imported": {
        "test_claude_vm.py::test_no_core_module_loads_ansible_yaml_asyncio_or_subprocess_when_imported",
    },
    "a second package in lib/": {"test_claude_vm.py::test_lib_holds_the_one_package_claude_vm"},
    "a filter plugin that loads the core when Ansible loads it": {
        "test_claude_vm.py::test_every_adapter_loads_no_core_module_and_each_filter_is_the_core_s_of_its_name",
    },
    "VS Code and Zed, each named in a new module": {
        "test_editor_conformance.py::test_vs_code_is_named_outside_its_own_files_no_more_than_it_is_now",
        "test_editor_conformance.py::test_zed_is_named_outside_its_own_files_no_more_than_it_is_now",
    },
    "the security model's list of the controller's writes edited by hand": {
        "test_docs.py::test_generated_sections_are_up_to_date",
    },
    "a new module that names the live output's variable": {
        "test_test_live.py::test_no_other_test_or_scenario_draws_a_run",
    },
    "a fact read as a top-level variable, in a new file of the system layer's": {
        "test_gathered_facts.py::test_no_tracked_file_reads_a_fact_as_a_top_level_variable",
    },
    "a new engine test that names Ansible's settings file for a run of its own": {
        "test_gathered_facts.py::test_every_run_a_test_makes_leaves_facts_out_of_the_top_level",
    },
    "a new engine test that turns golden templates on": {
        "test_golden.py::test_golden_templates_stay_off_wherever_a_test_or_the_vagrantfile_runs_a_deploy",
    },
    "a new engine test named as a live test, test_aw_*_live.py": {
        "test_test_live.py::test_every_live_test_runs_a_real_playbook_only_as_its_own_tests_do",
    },
    "a new engine test that runs aw status with no ssh stand-in first on its PATH": {
        "test_status.py::test_every_status_run_in_a_test_writes_into_its_own_directory",
    },
    "a workflow whose checkout leaves its token in git's config": {
        "test_ci.py::test_no_checkout_leaves_the_workflow_s_token_in_git_s_config",
    },
    "EACH_WORKER written as a call, in a new engine test": {
        "test_shards.py::test_every_fixture_made_on_each_worker_is_a_module_fixture_of_its_own_module",
    },
    "a file the tracked-file guard refuses (.aw/, a page at the top of docs/), added by force": {
        "test_tracked_files.py::test_guard_passes_on_the_real_repository",
        "test_tracked_files.py::test_no_tracked_file_is_gitignored",
    },
    "a key file the pins do not hold": {"test_pins.py::test_every_vendored_signing_key_is_its_vendor_s"},
    # Read, not planted: changing the launcher's Python would move the engine's own runs.
    "the launcher aw naming another Python than the justfile and CI's setup do (read, not planted)": {
        "test_justfile.py::test_the_managed_python_is_one_version",
    },
}
# A test file of today's that reads no tree, which conftest.py must leave unmarked: one that is cheap to collect.
UNTREED = UNIT / "test_vt.py"

# Loaded into a collection of its own, as PROBE is: each test's file, its name without its case, and its marks.
TREE_PROBE = """
import json
import os


def pytest_collection_finish(session):
    seen = [
        {
            "file": item.path.name,
            "test": getattr(item, "originalname", item.name),
            "tree": item.get_closest_marker("tree") is not None,
            "engine": item.get_closest_marker("engine") is not None,
        }
        for item in session.items
    ]
    with open(os.environ["AW_PROBE"], "w") as out:
        json.dump(seen, out)
"""


def _tree() -> set[str]:
    """conftest.py's TREE, as its source holds it: a set literal."""
    module = ast.parse((UNIT / "conftest.py").read_text())
    (value,) = [
        node.value
        for node in module.body
        if isinstance(node, ast.Assign) and [getattr(target, "id", "") for target in node.targets] == ["TREE"]
    ]
    return ast.literal_eval(value)


def test_every_test_a_planted_fault_failed_is_marked_tree_as_tree_names_it_and_no_other(tmp_path) -> None:
    # Collected as the suite collects them, by tests/unit/conftest.py's hook: the files TREE and FOUND name, and one of
    # today's that TREE leaves out. An entry that names no test the suite collects (a test renamed, a file gone) leaves
    # what it stood for unmarked, and so does a hook that stops marking: each fails here.
    tree = _tree()
    found = {test for tests in FOUND.values() for test in tests}
    files = {entry.split("::")[0] for entry in tree | found}
    assert [name for name in files if name.startswith(ENGINE_FILES)] == [], "the engine's tests are marked engine"
    assert UNTREED.name not in files and not [entry for entry in tree if entry.count("::") > 1], sorted(tree)
    (tmp_path / "tree_probe.py").write_text(TREE_PROBE)
    env = {name: value for name, value in os.environ.items() if name in PASSED_ON or name.startswith("LC_")}
    collected = subprocess.run(
        harness.pytest_command(tmp_path, "--collect-only", "-q", "-p", "tree_probe", "-c", str(REPO / "pyproject.toml"))
        + ["--rootdir", str(REPO)]
        + [str(UNIT / name) for name in sorted(files)]
        + [str(UNTREED)],
        cwd=tmp_path,
        env={**env, "AW_PROBE": str(tmp_path / "seen.json")},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert collected.returncode == 0, collected.stdout + collected.stderr
    seen = json.loads((tmp_path / "seen.json").read_text())
    named = {item["file"] for item in seen} | {f"{item['file']}::{item['test']}" for item in seen}
    assert sorted((tree | found) - named) == [], "each entry names a test the suite collects"
    unsaid = [entry for entry in tree if not [test for test in found if entry in (test, test.split("::")[0])]]
    assert sorted(unsaid) == [], "each entry of TREE holds a test FOUND names, under what found it"
    marked = {f"{item['file']}::{item['test']}" for item in seen if item["tree"]}
    meant = {
        f"{item['file']}::{item['test']}" for item in seen if {item["file"], f"{item['file']}::{item['test']}"} & tree
    }
    assert marked == meant, sorted(marked ^ meant)
    assert sorted(found - marked) == [], (
        "a test a planted fault failed is not marked tree: name it in conftest.py's TREE"
    )
    assert [item for item in seen if item["file"] == UNTREED.name and item["tree"]] == []
    assert [item for item in seen if item["engine"]] == []


def _wider_fixtures(source: str) -> list[str]:
    """The fixtures source defines with a scope wider than one test's - module, class, package, session, or one a look
    cannot tell - by the name a test asks for them by."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            if not isinstance(decorator, ast.Call) or _callee(decorator) != "fixture":
                continue
            given = {keyword.arg: keyword.value for keyword in decorator.keywords}
            scope = given.get("scope")
            if scope is None or (isinstance(scope, ast.Constant) and scope.value == "function"):
                continue
            name = given.get("name")
            found.append(name.value if isinstance(name, ast.Constant) and isinstance(name.value, str) else node.name)
    return found


def test_no_fixture_of_an_engine_file_outlives_the_guard_unnamed() -> None:
    # A fixture of a wider scope is made before the guard of a test's own process holds and ended after it lets go:
    # each is named, with why it may run with the developer's PATH, environment, home and network.
    found = {f"{path.name}::{name}" for path in _engine_files() for name in _wider_fixtures(path.read_text())}
    assert found == set(WIDER_THAN_A_TEST), "name a fixture wider than a test in WIDER_THAN_A_TEST, with why"
    assert all(reason.strip() for reason in WIDER_THAN_A_TEST.values())


@pytest.mark.parametrize(
    ("source", "found"),
    [
        ('@pytest.fixture(scope="module")\ndef made(): pass', ["made"]),
        ('@pytest.fixture(scope="session")\ndef made(): pass', ["made"]),
        ('@pytest.fixture(scope="class")\ndef made(): pass', ["made"]),
        ('@pytest.fixture(scope="package")\ndef made(): pass', ["made"]),
        ("@pytest.fixture(scope=SCOPE)\ndef made(): pass", ["made"]),
        ('@pytest.fixture(scope="module", name="asked")\ndef made(): pass', ["asked"]),
        ('from pytest import fixture\n@fixture(scope="module")\ndef made(): pass', ["made"]),
        ('@pytest.fixture(scope="module")\nasync def made(): pass', ["made"]),
        ('class T:\n    @pytest.fixture(scope="module")\n    def made(self): pass', ["made"]),
        ("@pytest.fixture\ndef made(): pass", []),
        ('@pytest.fixture(scope="function")\ndef made(): pass', []),
        ("@pytest.fixture(autouse=True)\ndef made(): pass", []),
        ('@pytest.mark.parametrize("scope", ["module"])\ndef test_made(scope): pass', []),
    ],
)
def test_the_scan_sees_each_fixture_wider_than_a_test(source, found) -> None:
    assert _wider_fixtures(source) == found


def test_the_home_is_the_tests_own_and_so_are_home_and_the_xdg_folders(home, aw_home, tmp_path) -> None:
    assert home == aw_home == tmp_path / "aw-home" and home.is_dir()
    for name in (paths.VARIABLE, "HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME"):
        assert Path(os.environ[name]).is_relative_to(home), name
    runtime = Path(os.environ["XDG_RUNTIME_DIR"])
    assert runtime == aw_kit.runtime(home) and runtime.parent == tmp_path and (runtime.stat().st_mode & 0o777) == 0o700
    # The engine's own resolver, in this process, finds the fleet there.
    where = paths.home(REPO)
    assert where.root == home and paths.state(where).is_relative_to(home) and paths.key_file(where).is_relative_to(home)


def test_an_engine_test_s_own_process_is_never_made_undumpable_and_its_shm_is_its_own(home, engine_guard) -> None:
    """The kit stands in for vaultkey.undumpable in an engine test's own process, recording each caller, so that the
    core limit and the dumpable flag its later tests' children start with stay as the process found them; and
    vault_verb.SHM is the test's own (aw_kit.shm), so that an aw vault in this process sweeps nothing of this
    machine's."""
    before = resource.getrlimit(resource.RLIMIT_CORE)
    vaultkey.undumpable()
    assert engine_guard.undumpable == [sys._getframe().f_code.co_name]
    assert resource.getrlimit(resource.RLIMIT_CORE) == before
    assert vault_verb.SHM == str(aw_kit.shm(home)) and aw_kit.shm(home).parent == home.parent


# ---------------------------------------------------------------- an engine test's own process ----

# Two test files run by a pytest of their own under this suite's conftest.py, loaded as a plugin (-p conftest): an
# engine test's file, whose failures are the ones asserted, and a file of today's, which the guard must leave as it is.
CHILD_ENGINE = """
import os
import socket
import subprocess


def test_runs_ssh_by_name():
    subprocess.run(["ssh", "-V"], stdin=subprocess.DEVNULL, capture_output=True, check=False)


def test_reaches_past_loopback_and_swallows_the_refusal():
    try:
        socket.create_connection(("192.0.2.1", 9), timeout=1)
    except OSError:
        pass


def test_finds_the_sessions_variable_gone(aw_home):
    assert "GH_TOKEN" not in os.environ and os.environ["HOME"] == str(aw_home)


def test_moves_a_row_of_the_table_by_monkeypatch(monkeypatch):
    from claude_vm.schema import words

    monkeypatch.delitem(words.VERBS, "control")


def test_then_reads_the_table_as_imported():
    import aw_kit
    from claude_vm.schema import words

    assert tuple(words.VERBS.items()) == aw_kit.TABLE
"""
CHILD_TODAY = """
import os


def test_keeps_the_sessions_variable_and_path():
    assert os.environ["GH_TOKEN"] == "made-up-session-value" and "BROWSER" not in os.environ
    assert not [entry for entry in os.environ["PATH"].split(os.pathsep) if entry.endswith((".refused", ".desktop"))]
"""


def _child_pytest(tmp_path: Path, files: dict[str, str], env: dict[str, str]) -> subprocess.CompletedProcess:
    """files, each a test file of tmp_path's, run by a pytest of its own under this suite's conftest.py, with env for
    its whole session, started by harness.pytest_command: its status and what it said."""
    for name, source in files.items():
        (tmp_path / name).write_text(source)
    return subprocess.run(
        harness.pytest_command(tmp_path, "-p", "conftest", "-c", str(REPO / "pyproject.toml"))
        + ["--rootdir", str(tmp_path), *(str(tmp_path / name) for name in files)],
        cwd=tmp_path,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )


def _said(output: str, kind: str) -> set[str]:
    """The tests the short summary says were of kind (ERROR, FAILED, PASSED), by name."""
    return set(re.findall(rf"(?m)^{kind} \S+::(\w+)", output))


def _session_env(engine_guard) -> dict[str, str]:
    """The session's environment, as a developer's shell would hand it: a token among it, this process's stand-ins
    not."""
    path = [entry for entry in os.environ["PATH"].split(os.pathsep) if Path(entry).parent != engine_guard.stand_ins]
    env = {name: value for name, value in os.environ.items() if name in PASSED_ON or name.startswith("LC_")}
    env |= {"PATH": os.pathsep.join(path), "GH_TOKEN": "made-up-session-value"}
    env["PYTHONPATH"] = os.pathsep.join([str(REPO / "tests" / "unit"), str(REPO / "lib")])
    return env


def test_an_engine_test_s_own_process_meets_the_stand_ins_and_its_own_environment(tmp_path, engine_guard) -> None:
    env = _session_env(engine_guard)
    ran = _child_pytest(tmp_path, {"test_aw_child.py": CHILD_ENGINE, "test_today_child.py": CHILD_TODAY}, env)
    said = ran.stdout + ran.stderr
    assert ran.returncode == 1, said
    # ssh by name met the refusing stand-in, and a connection past loopback failed its test though it was swallowed.
    assert _said(said, "ERROR") == {
        "test_runs_ssh_by_name",
        "test_reaches_past_loopback_and_swallows_the_refusal",
        "test_moves_a_row_of_the_table_by_monkeypatch",
    }
    assert re.search(r"(?m)^E\s+ssh -V\s*$", said) and "tests/molecule/" in said, said
    # A row of the table of verbs that monkeypatch's undo put back at its end fails the test that moved it, and the
    # next test reads the table as imported (aw_kit.table_left).
    assert "this test left the table of verbs (words.VERBS) changed" in said, said
    # The session's own variable is gone from an engine test, and a test of today's keeps it, its PATH untouched: each
    # test's call passed, and three failed once they had ended.
    assert _said(said, "FAILED") == set() and re.search(r"\b6 passed, 3 errors\b", said), said


@pytest.mark.parametrize("change", ["moved", "gone", "added", "other"])
def test_the_table_of_verbs_left_changed_is_said_and_put_back(change) -> None:
    """A64: monkeypatch.delitem's undo put the control row back at the table's end, where help's listing showed it in
    the process's later tests, and aw help's own listing, the table's order, differed from it under load's schedules.
    aw_kit.table_left says a table left with a row moved, gone, added or other, and puts the imported one back."""
    assert aw_kit.table_left() is None
    verbs, help_row = VERBS, VERBS["help"]
    if change == "moved":
        verbs["help"] = verbs.pop("help")
    elif change == "gone":
        del verbs["help"]
    elif change == "added":
        verbs["made-up"] = help_row
    else:
        verbs["help"] = dataclasses.replace(help_row, doc="made up")
    said = aw_kit.table_left()
    assert said is not None and "words.VERBS" in said and tuple(verbs.items()) == aw_kit.TABLE
    assert aw_kit.table_left() is None


# An engine test's file whose tests take the stand-ins off their own PATH, each its own way, or keep the guard through
# what a test may do: its own monkeypatch undone, a folder of its own put first.
CHILD_PATH = """
import os
import shutil
import socket

import pytest


def test_sets_its_path_by_monkeypatch(monkeypatch):
    monkeypatch.setenv("PATH", os.defpath)


def test_sets_its_path_by_hand():
    os.environ["PATH"] = os.defpath


def test_undoes_its_own_monkeypatch(monkeypatch, aw_home, engine_guard):
    monkeypatch.setenv("AW_CHILD_OWN", "set")
    monkeypatch.undo()
    assert os.environ["HOME"] == os.environ["AGENT_WAREHOUSE_HOME"] == str(aw_home)
    assert os.path.dirname(os.path.dirname(shutil.which("ssh"))) == str(engine_guard.stand_ins)
    assert "GH_TOKEN" not in os.environ and os.environ["BROWSER"].startswith(str(engine_guard.stand_ins))
    with pytest.raises(OSError, match="tests/molecule/"):
        socket.getaddrinfo("example.com", 443)
    engine_guard.refused.clear()


def test_puts_a_folder_of_its_own_first(engine_guard, tmp_path):
    mine = tmp_path / "mine"
    mine.mkdir()
    (mine / "ssh").write_text("#!/bin/sh\\n")
    (mine / "ssh").chmod(0o755)
    engine_guard.first_on_path(mine)
    assert shutil.which("ssh") == str(mine / "ssh")
"""


def test_a_path_of_the_test_s_own_fails_it_and_its_own_monkeypatch_undone_keeps_the_guard(
    tmp_path, engine_guard
) -> None:
    ran = _child_pytest(tmp_path, {"test_aw_child_path.py": CHILD_PATH}, _session_env(engine_guard))
    said = ran.stdout + ran.stderr
    assert ran.returncode == 1, said
    # Each PATH set fails its test as its call ends, before its monkeypatch is undone; one set by hand, which no
    # monkeypatch undoes, fails its teardown too. The guard is the guard's own: a test's monkeypatch undone leaves it.
    assert _said(said, "FAILED") == {"test_sets_its_path_by_monkeypatch", "test_sets_its_path_by_hand"}, said
    assert _said(said, "ERROR") == {"test_sets_its_path_by_hand"}, said
    assert "engine_guard.first_on_path(dir)" in said and "ssh at /" in said, said
    assert re.search(r"\b2 failed, 2 passed\b", said) and re.search(r"\b1 error\b", said), said


def test_a_folder_of_the_test_s_own_goes_first_in_its_own_process_and_the_stand_ins_stay(
    engine_guard, tmp_path
) -> None:
    mine = tmp_path / "mine"
    mine.mkdir()
    harness._executable(mine / "ssh", "#!/bin/sh\necho mine\n")
    engine_guard.first_on_path(mine)
    assert shutil.which("ssh") == str(mine / "ssh")
    for tool in aw_kit.STOOD_IN:
        if tool != "ssh":
            assert Path(shutil.which(tool)).parent.parent == engine_guard.stand_ins, tool
    engine_guard.held("now")


def test_a_path_that_finds_this_machine_s_programs_first_fails_the_guard(engine_guard, monkeypatch) -> None:
    monkeypatch.setenv("PATH", os.defpath)
    with pytest.raises(pytest.fail.Exception, match=r"ahead of the stand-ins \(.*ssh at /"):
        engine_guard.held("now")
    # As the test's call would end: its monkeypatch undone first, which leaves the guard's PATH.
    monkeypatch.undo()
    engine_guard.held("now")


@pytest.mark.parametrize("lifted", ["gone", "", "0"])
def test_a_test_s_process_without_git_config_nosystem_fails_the_guard(engine_guard, monkeypatch, lifted) -> None:
    if lifted == "gone":
        monkeypatch.delenv("GIT_CONFIG_NOSYSTEM")
    else:
        monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", lifted)
    with pytest.raises(pytest.fail.Exception, match=r"^now, this test's own process had no GIT_CONFIG_NOSYSTEM=1"):
        engine_guard.held("now")
    monkeypatch.undo()
    engine_guard.held("now")


@pytest.mark.parametrize("where", ["/usr/bin", "/bin", "relative/bin", "the test's parent", "a link to /usr/bin"])
def test_first_on_path_takes_only_a_folder_of_the_test_s_own(engine_guard, home, tmp_path, where) -> None:
    folder: str | Path = where
    if where == "the test's parent":
        folder = tmp_path.parent
    elif where == "a link to /usr/bin":
        folder = tmp_path / "linked"
        folder.symlink_to("/usr/bin")
    said = r"first_on_path takes a folder of the test's own directory"
    with pytest.raises(pytest.fail.Exception, match=said):
        engine_guard.first_on_path(folder)
    for run in (
        lambda: environment(home, first_on_path=(folder,)),
        lambda: run_aw("--version", home=home, first_on_path=(folder,)),
    ):
        with pytest.raises(pytest.fail.Exception, match=said):
            run()
    assert engine_guard.first == []


def test_path_home_is_the_test_s_own_without_asking_for_home(aw_home) -> None:
    assert Path.home() == aw_home and Path("~").expanduser() == aw_home and not aw_home.exists()
    for name in ("XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME"):
        assert Path(os.environ[name]).is_relative_to(aw_home), name


def test_an_engine_test_s_own_process_keeps_the_names_listed_alone(engine_guard, aw_home) -> None:
    kit = {*aw_kit.home_variables(aw_home), "BROWSER", "GIT_CONFIG_NOSYSTEM", aw_kit.PYTEST_OWN}
    assert [name for name in os.environ if name not in PASSED_ON | kit and not name.startswith("LC_")] == []
    assert os.environ["BROWSER"] == str(engine_guard.stand_ins / ".desktop" / "open")


@pytest.mark.parametrize("tool", [*harness.DESKTOP_TOOLS, *harness.GUARDED_TOOLS, *harness.REFUSED_TOOLS])
def test_a_stand_in_is_first_on_the_test_s_own_path(engine_guard, tool) -> None:
    found = shutil.which(tool)
    assert found and Path(found).parent.parent == engine_guard.stand_ins, found


@pytest.mark.parametrize(
    "reach",
    [
        lambda: socket.getaddrinfo("example.com", 443),
        lambda: socket.create_connection(("example.com", 443), timeout=1),
        lambda: socket.create_connection(("192.0.2.1", 9), timeout=1),
        lambda: _connect(socket.AF_INET, ("192.0.2.1", 9)),
        lambda: _connect(socket.AF_INET, ("example.com", 80)),
        lambda: _connect(socket.AF_INET6, ("2001:db8::1", 9, 0, 0)),
        lambda: _connect(socket.AF_INET, ("192.0.2.1", 9), ex=True),
    ],
)
def test_an_engine_test_reaches_nothing_past_loopback(engine_guard, reach) -> None:
    with pytest.raises(Offline, match="tests/molecule/"):
        reach()
    assert len(engine_guard.refused) == 1 and "tests/molecule/" in engine_guard.refused[0]
    # Said, and so this test would fail once it ended: forgotten here, since the refusal is what it asserts.
    engine_guard.refused.clear()


def _connect(family: int, address: tuple, ex: bool = False) -> None:
    with socket.socket(family, socket.SOCK_STREAM) as sock:
        sock.settimeout(1)
        (sock.connect_ex if ex else sock.connect)(address)


def test_an_engine_test_reaches_a_fake_on_loopback(engine_guard) -> None:
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
        for host in ("127.0.0.1", "localhost"):
            with socket.create_connection((host, port), timeout=5):
                pass
        assert socket.getaddrinfo("localhost", port) and socket.getaddrinfo(None, port)
    assert engine_guard.refused == []


@pytest.mark.parametrize("host", ["::1", "::ffff:127.0.0.1", "127.0.0.2", "localhost", None, b"127.0.0.1"])
def test_loopback_is_what_the_guard_lets_through(host) -> None:
    assert aw_kit._loopback(host)


@pytest.mark.parametrize("host", ["example.com", "192.0.2.1", "0.0.0.0", "2001:db8::1", "<broadcast>", "localhost."])
def test_anything_else_is_not_loopback(host) -> None:
    assert not aw_kit._loopback(host)


# ---------------------------------------------------------------- tools/aw only through the kit ----

# What starts a program, or runs a file as one, by the name it is called by: subprocess's, os's, pty's, asyncio's,
# runpy's, and the suite's own launchers - the harness's ways to a terminal and its fakes' start, live_kit's runs.
STARTS = {
    "run",
    "Popen",
    "call",
    "check_call",
    "check_output",
    "getoutput",
    "getstatusoutput",
    "system",
    "popen",
    "spawn",
    "posix_spawn",
    "posix_spawnp",
    "create_subprocess_exec",
    "create_subprocess_shell",
    "run_path",
    "_at_a_pseudo_terminal",
    "_in_a_shell",
    "_run_at_a_terminal",
    "_start",
    "_serve",
    "at_a_terminal",
    "piped",
}
# os.execv and its kind, os.spawnv and its kind.
STARTS_LIKE = ("exec", "spawn")
# The kit's ways to the program, which a test calls: the launcher at the checkout's top runs tools/aw too.
KIT = {"run_aw", "aw_at_a_terminal", "imports_of", "run_launcher"}
# The kit's names of the program, and of the launcher that runs it.
KIT_NAMES = ("AW", "LAUNCHER")
# tools/aw in a string: alone, at the end of a path, or in a command line.
NAMES_AW = re.compile(r"(?<![\w-])tools/aw(?![\w.-])")
# Python as a program, by its name or a path to it.
PYTHON = re.compile(r"(?:\S*/)?python[0-9.]*\Z")


def _callee(node: ast.Call) -> str:
    return _callee_name(node.func)


def _callee_name(node: ast.AST) -> str:
    return getattr(node, "attr", getattr(node, "id", ""))


def _parts(node: ast.AST) -> list[str | None]:
    """The parts of a path built with /, each string split at its own /: None for a part that is no string."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        return _parts(node.left) + _parts(node.right)
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value.split("/")
    return [None]


def _two(parts: list[str | None]) -> bool:
    return any(parts[i : i + 2] == ["tools", "aw"] for i in range(len(parts) - 1))


def _names_aw(node: ast.AST, bound: set[str]) -> bool:
    """Whether node, or anything in it, names tools/aw: a string, a path built of its parts with / or as a call's
    arguments (Path("tools", "aw")), a name bound to one, or the kit's AW or LAUNCHER."""
    for inner in ast.walk(node):
        if isinstance(inner, ast.Constant) and isinstance(inner.value, str) and NAMES_AW.search(inner.value):
            return True
        if isinstance(inner, ast.BinOp) and _two(_parts(inner)):
            return True
        if isinstance(inner, ast.Call) and _two([part for arg in inner.args for part in _parts(arg)]):
            return True
        if isinstance(inner, ast.Name) and inner.id in bound:
            return True
        if isinstance(inner, ast.Attribute) and inner.attr in KIT_NAMES and getattr(inner.value, "id", "") == "aw_kit":
            return True
    return False


def _bound(
    nodes: Iterable[ast.AST],
    names=_names_aw,
    imported: tuple[str, ...] = KIT_NAMES,
    outer: frozenset[str] = frozenset(),
) -> set[str]:
    """The names nodes bind to what names says it names, tools/aw's path unless told, beside outer's: an assignment, a
    loop's target, a parameter's default, the kit's imported names (AW or LAUNCHER); and so on, through names bound to
    those."""
    nodes = list(nodes)
    bound = set(outer)
    while True:
        before = set(bound)
        for node in nodes:
            if isinstance(node, ast.ImportFrom) and node.module == "aw_kit":
                bound |= {alias.asname or alias.name for alias in node.names if alias.name in imported}
            elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.For)):
                value = node.iter if isinstance(node, ast.For) else node.value
                targets = [node.target] if isinstance(node, (ast.AnnAssign, ast.For)) else node.targets
                if value is not None and names(value, bound):
                    bound |= {name.id for target in targets for name in ast.walk(target) if isinstance(name, ast.Name)}
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                args = node.args
                positional = [*args.posonlyargs, *args.args]
                pairs = list(zip(positional[len(positional) - len(args.defaults) :], args.defaults, strict=True))
                pairs += [(arg, default) for arg, default in zip(args.kwonlyargs, args.kw_defaults, strict=True)]
                bound |= {arg.arg for arg, default in pairs if default is not None and names(default, bound)}
        if bound == before:
            return bound


def _argv_of_aw(node: ast.AST, bound: set[str]) -> bool:
    """Whether node is a list or tuple written out whose program is Python (sys.executable, or a python by its name)
    and a later word of which names tools/aw: an argv that runs it, whatever it is handed to."""
    if not isinstance(node, (ast.List, ast.Tuple)) or not node.elts:
        return False
    first, *rest = node.elts
    python = isinstance(first, ast.Constant) and isinstance(first.value, str) and PYTHON.match(first.value)
    return bool(python or _callee_name(first) == "executable") and any(_names_aw(word, bound) for word in rest)


def _runs_aw(source: str) -> list[int]:
    """The lines where source starts tools/aw other than through the kit: a call that starts a program, given
    anything that names it; or an argv that runs it (_argv_of_aw), handed to a call or a stand-in's plan alike, but
    one a comparison reads."""
    tree = ast.parse(source)
    bound = _bound(ast.walk(tree))
    compared = {
        id(each) for node in ast.walk(tree) if isinstance(node, ast.Compare) for each in (node.left, *node.comparators)
    }
    return sorted(
        {
            node.lineno
            for node in ast.walk(tree)
            if (
                isinstance(node, ast.Call)
                and (_callee(node) in STARTS or _callee(node).startswith(STARTS_LIKE))
                and _callee(node) not in KIT
                and any(_names_aw(arg, bound) for arg in [*node.args, *(keyword.value for keyword in node.keywords)])
            )
            or (id(node) not in compared and _argv_of_aw(node, bound))
        }
    )


def test_no_test_runs_tools_aw_but_through_the_kit() -> None:
    # The kit's runs inherit a list of names and find the stand-ins first; a run of the test's own would inherit this
    # process's environment, the developer's ssh agent and keychain among it, and reach their real programs.
    files = [path for path in repo_files("tests", untracked=True) if path.suffix == ".py"]
    assert UNIT / "test_aw_packages.py" in files and UNIT / "aw_kit.py" in files, len(files)
    found = {
        str(path.relative_to(REPO)): lines
        for path in files
        if path.name != "aw_kit.py" and (lines := _runs_aw(path.read_text()))
    }
    assert found == {}, "run tools/aw through aw_kit's run_aw, aw_at_a_terminal or imports_of, or nested_aw's argv"


@pytest.mark.parametrize(
    ("source", "runs"),
    [
        ('subprocess.run([sys.executable, "-I", str(REPO / "tools" / "aw"), "help"])', True),
        ('AW = REPO / "tools" / "aw"\nsubprocess.run([sys.executable, str(AW), "status"])', True),
        ('def go(program=REPO / "tools" / "aw"):\n    return subprocess.Popen([sys.executable, program])', True),
        ('subprocess.check_output("python3 -I tools/aw deploy", shell=True)', True),
        ('os.execv(sys.executable, [sys.executable, "tools/aw"])', True),
        ('harness._at_a_pseudo_terminal([sys.executable, str(Path("tools", "aw"))], cwd, env)', True),
        ("from aw_kit import AW\nsubprocess.run([sys.executable, AW])", True),
        ("import aw_kit\nos.system(f'{sys.executable} {aw_kit.AW} help')", True),
        ('program = REPO / "tools/aw"\nwhere = program\nsubprocess.run([where])', True),
        ('for program in (AW_PATH, "tools/aw"):\n    subprocess.run([program])', True),
        ('runpy.run_path(str(REPO / "tools" / "aw"))', True),
        ('from aw_kit import LAUNCHER\nsubprocess.run([LAUNCHER, "status"])', True),
        ("import aw_kit\nsubprocess.Popen([str(aw_kit.LAUNCHER), 'help'])", True),
        ('run_launcher("status", home=home, launcher=checkout / "aw")', False),
        ('live_kit.at_a_terminal([sys.executable, "-I", str(REPO / "tools" / "aw"), "deploy"], root, env)', True),
        ('live_kit.piped([sys.executable, "-I", str(REPO / "tools" / "aw"), "status"], root, env)', True),
        ('harness._start(REPO / "tools" / "aw", "--version")', True),
        ('for base in harness._serve(REPO / "tools" / "aw"):\n    pass', True),
        ('harness._run_at_a_terminal(root, REPO / "tools/aw", {}, {})', True),
        ('run_aw("--version", home=home, cwd=REPO, program="tools/aw")', False),
        ('aw_kit.aw_at_a_terminal("help", home=home)', False),
        ('AW = REPO / "tools" / "aw"\nassert AW in new', False),
        ('subprocess.run(["git", "ls-files", "tools"])', False),
        ("pytest.mark.parametrize('source', [\"COMMAND = ['tools/aw', 'deploy']\"])", False),
        ('subprocess.run(["ls", "tools/awful"])', False),
        ('put = [sys.executable, "-I", str(REPO / "tools" / "aw"), "vault"]\nfirst = {"run": put}', True),
        ('_editor(tmp_path, home, {"run": ("python3", "-I", str(REPO / "tools/aw"), "status")})', True),
        ('from aw_kit import AW\nplan = [{"run": [sys.executable, "-I", "-c", CODE, str(AW), "vault"]}]', True),
        ('step = {"run": ["/usr/bin/python3.14", "tools/aw", "help"]}', True),
        ('put = nested_aw("vault", "vm_password", "--file", str(file), home=home)\nfirst = {"run": put}', False),
        ('assert ran.args[:3] == [sys.executable, "-I", str(AW)]', False),
        ('assert main([str(REPO / "tools" / "aw"), "status"]) == 0', False),
        ('step = {"run": [sys.executable, "-I", str(REPO / "tools" / "check")]}', False),
        ('words = ["python3", "-m", "pytest", "tests/aw"]', False),
    ],
)
def test_the_scan_for_a_run_of_tools_aw_sees_each_way(source, runs) -> None:
    assert bool(_runs_aw(source)) is runs


# ---------------------------------------------------------------- a child pytest's temporary folder ----

# A pytest left to /tmp/pytest-of-<user> cleans out the old folders there as it ends, beside every other test's child,
# and a race lost there adds "1 warning" to its summary; and pytest deletes the folder --basetemp names as it starts, so
# a child given one another test or the checkout holds deletes it. So a test starts pytest only through
# harness.pytest_command, which gives it a new folder in the test's own and no cache, and names neither itself. What
# starts one: a call that starts a program, given anything that names pytest as one; an argv whose program is pytest,
# or that runs it with -m; a command line in a string that runs it, on any line of a script; pytest.main, its
# run_module or pytester's runs, in the test's own process or a -c program's. A start the scan cannot see: a program's
# name built in pieces, one passed to a helper of another file that does not name pytest, or `just test` run by a test.
RUNS_PYTEST = re.compile(r"(?<![\w-])-m\s*py\.?test(?![\w.-])")
# pytest as a command line's program, quoted or not: its first word, or the word after a line break or a shell's ;,
# &, |, (, `, { or !, or after a shell's -c, or after if, elif, while, until, then, do, else, exec, env, nohup, nice,
# command, env-run, time, xargs or timeout, each with its options and timeout its time, with any variables set before.
PYTEST_FIRST = re.compile(
    r"(?:\A|[\n;&|(`{!]|(?<![\w-])(?:-c|if|elif|while|until|then|do|else|exec|env|nohup|nice|command|env-run|time"
    r"|xargs|timeout)(?=\s)(?:\s+-\S+(?:\s+[^\s-]\S*)?)*(?:\s+\d\S*)?)"
    r"\s*(?:\w+=\S*\s+)*[\"']?(?:\S*/)?py\.?test(?=[\"'](?!\w)|[\s;&|)`}]|\Z)"
)
# pytest run in a Python program a string holds, a -c program's.
IN_TEXT = re.compile(r"(?<![\w.])(?:pytest\.(?:console_)?main|console_main)\(|\brun_module\(\s*[\"']py\.?test[\"']")
# A word that would give a child a --basetemp or the cache of its own, past the helper's.
OWN_FOLDER = re.compile(
    r"(?<![\w-])--basetemp(?![\w-])|(?<![\w-])-p\s*=?\s*(?!no:)[\w.]*cacheprovider\b|\A[\w.]*cacheprovider\Z"
)
IN_PROCESS = {"runpytest", "runpytest_subprocess", "runpytest_inprocess", "inline_run"}
HELPER = "pytest_command"


def _is_pytest(text: str) -> bool:
    return RUNS_PYTEST.search(text) is not None or PYTEST_FIRST.search(text) is not None


def _names_pytest(node: ast.AST, bound: set[str]) -> bool:
    """Whether node, or anything in it, names pytest as a program: a string, a piece of an f-string, or a name bound to
    one."""
    return any(
        (isinstance(inner, ast.Constant) and isinstance(inner.value, str) and _is_pytest(inner.value))
        or (isinstance(inner, ast.Name) and inner.id in bound)
        for inner in ast.walk(node)
    )


def _is_word(node: ast.AST, word: str) -> bool:
    return isinstance(node, ast.Constant) and node.value == word


def _argv_of_pytest(node: ast.AST, bound: set[str]) -> bool:
    """Whether node is a list or tuple written out whose program is pytest, or that runs it after -m."""
    if not isinstance(node, (ast.List, ast.Tuple)) or not node.elts:
        return False
    words = node.elts
    after_m = [word for before, word in zip(words, words[1:], strict=False) if _is_word(before, "-m")]
    return any(_names_pytest(word, bound) for word in [words[0], *after_m]) or any(
        isinstance(word, ast.Constant) and isinstance(word.value, str) and RUNS_PYTEST.search(word.value)
        for word in words
    )


def _in_process(node: ast.Call, bound: set[str]) -> bool:
    on = getattr(node.func, "value", None)
    module = [*node.args[:1], *(word.value for word in node.keywords if word.arg == "mod_name")]
    return (
        _callee(node) in IN_PROCESS
        or (_callee(node) in ("main", "console_main") and getattr(on, "id", "") == "pytest")
        or (_callee(node) == "run_module" and any(_names_pytest(word, bound) for word in module))
    )


def _texts(tree: ast.AST, skipped: set[int]) -> list[tuple[int, str]]:
    """Each string of tree with its line, an f-string whole (each value as {}), none of skipped's."""
    skipped = set(skipped)
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            skipped |= {id(value) for value in node.values}
    texts = []
    for node in ast.walk(tree):
        if id(node) in skipped:
            continue
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            texts.append((node.lineno, node.value))
        elif isinstance(node, ast.JoinedStr):
            pieces = [value.value if isinstance(value, ast.Constant) else "{}" for value in node.values]
            texts.append((node.lineno, "".join(pieces)))
    return texts


def _skipped(tree: ast.AST, but: str) -> set[int]:
    """What the scan leaves out: docstrings, decorators' words, which are a test's cases (this file's own scans') and
    not what it runs, a pattern re.compile is given, and the function named but, the one way."""
    skipped: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == but:
            skipped |= {id(inner) for inner in ast.walk(node)}
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            skipped |= {id(inner) for decorator in node.decorator_list for inner in ast.walk(decorator)}
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            skipped.add(id(node.value))
        elif isinstance(node, ast.Call) and _callee(node) == "compile" and getattr(node.func, "value", None):
            if getattr(node.func.value, "id", "") == "re":
                skipped |= {id(inner) for word in node.args[:1] for inner in ast.walk(word)}
    return skipped


# What holds names of its own: a name bound in one is not another's, so a loop's `tool` over "pytest" in one test does
# not make another test's `tool` pytest.
SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)


def _own(node: ast.AST) -> Iterator[ast.AST]:
    """node's own nodes: none of a scope defined in it."""
    for child in ast.iter_child_nodes(node):
        if not isinstance(child, SCOPES):
            yield child
            yield from _own(child)


def _scopes_in(node: ast.AST) -> Iterator[ast.AST]:
    """The scopes defined in node itself, each whole."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, SCOPES):
            yield child
        else:
            yield from _scopes_in(child)


def _pytest_starts(source: str, but: str = "") -> list[int]:
    """The lines where source starts pytest, outside the function named but: a call that starts a program given
    anything that names pytest, a name bound to it in that scope or one around it among them; an argv written out
    whose program is pytest or that runs it with -m; pytest.main, its run_module or pytester's runs; a string that
    runs it, as a command line or a Python program; and a word that names a --basetemp or brings the cache back."""
    tree = ast.parse(source)
    skipped = _skipped(tree, but)
    starts: set[int] = set()

    def look(scope: ast.AST, outer: frozenset[str]) -> None:
        own = [scope, *_own(scope)]
        bound = _bound(own, _names_pytest, (), outer)
        for node in own:
            if id(node) in skipped:
                continue
            if isinstance(node, ast.Call) and (_callee(node) in STARTS or _callee(node).startswith(STARTS_LIKE)):
                if any(_names_pytest(word, bound) for word in [*node.args, *(word.value for word in node.keywords)]):
                    starts.add(node.lineno)
            if (isinstance(node, ast.Call) and _in_process(node, bound)) or _argv_of_pytest(node, bound):
                starts.add(node.lineno)
        for inner in _scopes_in(scope):
            look(inner, frozenset(bound))

    look(tree, frozenset())
    for line, text in _texts(tree, skipped):
        if IN_TEXT.search(text) or OWN_FOLDER.search(text) or (re.search(r"\s", text) and _is_pytest(text)):
            starts.add(line)
    return sorted(starts)


def test_no_test_starts_pytest_but_through_the_harness() -> None:
    files = [path for path in repo_files("tests", untracked=True) if path.suffix == ".py"]
    assert UNIT / "harness.py" in files, len(files)
    # The scan sees the one way, so that a scan that stopped seeing pytest would not pass for finding none.
    assert _pytest_starts((UNIT / "harness.py").read_text()), "the scan sees harness.pytest_command start pytest"
    found = {
        str(path.relative_to(REPO)): lines
        for path in files
        if (lines := _pytest_starts(path.read_text(), HELPER if path == UNIT / "harness.py" else ""))
    }
    assert found == {}, "start each pytest with harness.pytest_command(tmp_path, ...), and give it no folder or cache"


@pytest.mark.parametrize(
    ("source", "starts"),
    [
        ('subprocess.run([sys.executable, "-m", "pytest", "-q", str(suite)])', True),
        ('subprocess.run([sys.executable, "-m", "pytest", "--basetemp", "/tmp/shared", str(suite)])', True),
        ('subprocess.run([sys.executable, "-m", "pytest", "--basetemp", str(REPO / ".cache"), str(suite)])', True),
        ('subprocess.run([sys.executable, "-m", "pytest", str(suite)], env={"X": "--basetemp"})', True),
        ('subprocess.run(harness.pytest_command(tmp_path, "-q", str(suite)), cwd=tmp_path)', False),
        ('subprocess.Popen([*harness.pytest_command(tmp_path), "-n", "2", str(suite)], start_new_session=True)', False),
        ('PYTEST = Path(sys.executable).with_name("pytest")\nsubprocess.run([str(PYTEST), "--collect-only"])', True),
        ('argv = [sys.executable, "-m", "pytest", "--basetemp", str(temp)]\nsubprocess.run(argv)', True),
        ('def _argv(temp):\n    return [sys.executable, "-m", "pytest", "--basetemp", str(temp)]', True),
        ('_spawn([sys.executable, "-m", "pytest", str(suite)])', True),
        (
            'class Run:\n    ARGV = (sys.executable, "-m", "pytest")\n'
            "    def go(self):\n        subprocess.run(self.ARGV)",
            True,
        ),
        ('subprocess.Popen(["/usr/bin/pytest", "-n", "2"], start_new_session=True)', True),
        ('subprocess.run(["py.test", "-q"])', True),
        ('subprocess.run([sys.executable, "-m", "py.test"])', True),
        ('subprocess.run([sys.executable, "-mpytest"])', True),
        ('pytest.main(["-q", str(suite)])', True),
        ('pytester.runpytest_subprocess("-q")', True),
        ('for tool in ("ruff", "pytest"):\n    subprocess.run([tool, "--version"])', True),
        (
            'def test_one():\n    for tool in ("ruff", "pytest"):\n        pass\n'
            'def test_two(tool):\n    subprocess.run([tool, "--version"])',
            False,
        ),
        (
            'def test_one(tmp_path):\n    argv = [sys.executable, "-m", "pytest"]\n'
            "    def run():\n        return subprocess.run(argv)",
            True,
        ),
        ('subprocess.check_output("python3 -m pytest -q tests", shell=True)', True),
        ('subprocess.run("pytest -q tests", shell=True)', True),
        ('subprocess.run("tools/env-run pytest -q", shell=True)', True),
        ('_stand_in(bin, "pytest", \'set -e\\npytest "$@"\')', True),
        ('subprocess.run("if true; then pytest -q; fi", shell=True)', True),
        ('subprocess.run("for f in a b; do pytest $f; done", shell=True)', True),
        ('subprocess.run("if false; then :; else pytest -q; fi", shell=True)', True),
        ('subprocess.run("timeout 60 pytest -q", shell=True)', True),
        ('subprocess.run("time pytest -q", shell=True)', True),
        ('subprocess.run("xargs pytest < tests.txt", shell=True)', True),
        ('subprocess.run("echo `pytest --version`", shell=True)', True),
        ('subprocess.run("{ pytest -q; }", shell=True)', True),
        ('subprocess.run("! pytest -q", shell=True)', True),
        ('subprocess.run("true && pytest -q", shell=True)', True),
        ('subprocess.run("false || pytest -q", shell=True)', True),
        ('subprocess.run([sys.executable, "-c", "import pytest, sys; sys.exit(pytest.main([\'-q\']))"])', True),
        ('subprocess.run([sys.executable, "-c", "from pytest import console_main; console_main()"])', True),
        ('subprocess.run([sys.executable, "-c", "import runpy; runpy.run_module(\'pytest\')"])', True),
        ('runpy.run_module("pytest", run_name="__main__")', True),
        ('runpy.run_module(mod_name="pytest")', True),
        ('subprocess.run(harness.pytest_command(tmp_path) + ["--basetemp", str(REPO / ".cache")])', True),
        ('subprocess.run([*harness.pytest_command(tmp_path), f"--basetemp={REPO}"])', True),
        ('subprocess.run(harness.pytest_command(tmp_path, "-p", "cacheprovider"))', True),
        ('subprocess.run(harness.pytest_command(tmp_path, "-pcacheprovider"))', True),
        ('subprocess.run(harness.pytest_command(tmp_path, "-p", "no:cacheprovider"))', False),
        ('subprocess.run("if pytest -q; then :; fi", shell=True)', True),
        ('subprocess.run("if false; then :; elif pytest -q; then :; fi", shell=True)', True),
        ('subprocess.run("while pytest -q; do :; done", shell=True)', True),
        ('subprocess.run("until pytest -q; do :; done", shell=True)', True),
        ('subprocess.run("env -i PATH=/usr/bin pytest -q", shell=True)', True),
        ('subprocess.run("nice pytest -q", shell=True)', True),
        ('subprocess.run("timeout -k 5 60 pytest -q", shell=True)', True),
        ('subprocess.run("exec -a x pytest -q", shell=True)', True),
        ('subprocess.run("xargs -n1 pytest < tests.txt", shell=True)', True),
        ('_stand_in(bin, "pytest", "#!/bin/sh\\nif pytest -q; then exit 0; fi")', True),
        ('_stand_in(bin, "pytest", \'exec "pytest" "$@"\')', True),
        ('_stand_in(bin, "pytest", \'exec "/venv/bin/pytest" "$@"\')', True),
        ('_stand_in(bin, "pytest", f\'exec "{venv}/bin/pytest" "$@"\')', True),
        ("subprocess.run(\"sh -c 'pytest -q'\", shell=True)", True),
        ("subprocess.run('sh -c \"pytest -q\"', shell=True)", True),
        ('subprocess.run([sys.executable, "-c", "import pytest; pytest.console_main()"])', True),
        ("pytest.console_main()", True),
        ('assert ran, "if the run fails, pytest says why"', False),
        ('NOTE = "nice to have: pytest-xdist, if pytests run"', False),
        ('assert counted, "pytest\'s count"', False),
        ('runpy.run_module("json.tool")', False),
        (r'OWN = re.compile(r"(?<![\w-])--basetemp(?![\w-])|pytest\.main\(")', False),
        ('message = "the suite\\npytest-xdist runs it, as we do pytests"', False),
        ('os.execv(sys.executable, [sys.executable, "-m", "pytest"])', True),
        ('harness._at_a_pseudo_terminal([sys.executable, "-m", "pytest", str(suite)], cwd, env)', True),
        ('_stand_in(bin, "pytest", f\'exec "{sys.executable}" -m pytest "$@" --basetemp "{temp}"\')', True),
        ('_stand_in(bin, "pytest", \'exec pytest "$@"\')', True),
        ('_stand_in(bin, "pytest", f\'exec {shlex.join(harness.pytest_command(root))} "$@"\')', False),
        ('subprocess.run([sys.executable, "-c", "import pytest, live_pytest"])', False),
        ('_stand_in(tmp_path / "bin", "pytest")', False),
        ('TOOLS = ("ansible-lint", "pytest")', False),
        ('subprocess.run(["git", "ls-files", "tests/unit/test_pytest_runs.py"])', False),
        ('subprocess.run(["uv", "pip", "show", "pytest-xdist"])', False),
        ('def run():\n    """As python -m pytest would."""', False),
        ('@pytest.mark.parametrize("line", ["python -m pytest x"])\ndef test_line(line):\n    pass', False),
        ('@pytest.mark.parametrize("argv", [["python3", "-m", "pytest"]])\ndef test_argv(argv):\n    pass', False),
        (f'def {HELPER}(folder):\n    return [sys.executable, "-m", "pytest", "--basetemp", str(folder)]', True),
    ],
)
def test_the_scan_for_a_pytest_started_but_through_the_harness_sees_each_way(source, starts) -> None:
    assert bool(_pytest_starts(source)) is starts


def test_the_scan_leaves_out_the_harness_s_one_way_alone() -> None:
    source = f'def {HELPER}(folder):\n    return [sys.executable, "-m", "pytest"]\nsubprocess.run(["pytest"])'
    assert (_pytest_starts(source), _pytest_starts(source, HELPER)) == ([2, 3], [3])


@pytest.mark.parametrize(
    ("folder", "words", "refused"),
    [
        ("the test's", ("--basetemp", "/tmp/shared"), "--basetemp"),
        ("the test's", ("--basetemp=/tmp/shared",), "--basetemp=/tmp/shared"),
        ("the test's", ("-p", "cacheprovider"), "cacheprovider"),
        ("the test's", ("-pcacheprovider",), "cacheprovider"),
        ("the test's", ("-p=_pytest.cacheprovider",), "_pytest.cacheprovider"),
        ("the test's", ("@words.txt",), "@words.txt"),
        ("the checkout", (), ""),
        ("the checkout's .cache", ("-q",), ""),
        ("a link to the checkout", (), ""),
        ("a way up to the checkout", (), ""),
    ],
)
def test_the_helper_refuses_a_folder_not_the_test_s_own_and_the_cache(tmp_path, folder, words, refused) -> None:
    """A --basetemp among the words, or in an @file pytest reads words from, wins over the helper's and deletes what
    it names, a cacheprovider brings the cache back, and a folder in the checkout, however it is reached, leaves a
    child's files there. The refusal names what it refused, never the test's own folder."""
    (tmp_path / "link").symlink_to(REPO)
    where = {
        "the test's": tmp_path,
        "the checkout": REPO,
        "the checkout's .cache": REPO / ".cache",
        "a link to the checkout": tmp_path / "link",
        "a way up to the checkout": tmp_path / os.path.relpath(REPO, tmp_path),
    }[folder]
    with pytest.raises(ValueError) as refusal:
        harness.pytest_command(where, *words)
    said = str(refusal.value)
    assert (refused in said and str(tmp_path) not in said) if refused else str(where) in said, said
    assert [*tmp_path.glob("basetemp-*"), *where.glob("basetemp-*")] == []


CHILD_TEMP = """
import os
import pathlib


def test_says_its_folder(tmp_path):
    pathlib.Path(os.environ["SEEN"]).write_text(str(tmp_path))
"""


@pytest.mark.parametrize("plugins", ["_pytest.cacheprovider"])
def test_a_child_pytest_has_a_new_folder_in_the_test_s_own_and_no_cache(tmp_path, plugins) -> None:
    """pytest deletes the folder --basetemp names, so each child's is new, made in the test's own; and it reads and
    writes no cache, the cache blocked by both its names, so PYTEST_PLUGINS naming it in the child's env brings none."""
    (tmp_path / "test_child.py").write_text(CHILD_TEMP)
    (tmp_path / "kept").write_text("another's")
    first, second = (harness.pytest_command(tmp_path, "-q") for _ in range(2))
    folders = [next(Path(word) for word in argv if word.startswith(str(tmp_path))) for argv in (first, second)]
    assert folders[0] != folders[1] and [folder.parent for folder in folders] == [tmp_path] * 2, folders
    assert first[0] == sys.executable and first[3:5] == ["-p", "no:cacheprovider"], first
    env = {name: value for name, value in os.environ.items() if name in PASSED_ON or name.startswith("LC_")}
    ran = subprocess.run(
        [*first, "--rootdir", str(tmp_path), str(tmp_path / "test_child.py")],
        cwd=tmp_path,
        env={**env, "SEEN": str(tmp_path / "seen"), "PYTEST_PLUGINS": plugins},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert Path((tmp_path / "seen").read_text()).is_relative_to(folders[0])
    assert (tmp_path / "kept").read_text() == "another's" and not (tmp_path / ".pytest_cache").exists()


# ---------------------------------------------------------------- a test's HTTP servers ----

ONE_WAY = UNIT / "servers.py"


def _reached(dotted: str) -> object:
    """What a dotted name of the standard library stands for; None for any other, which the scan never imports: a
    module first imported here would keep this test's home and environment for the worker's later tests."""
    module, _, name = dotted.rpartition(".")
    if module.split(".")[0] not in sys.stdlib_module_names:
        return None
    try:
        return getattr(importlib.import_module(module), name, None)
    except ImportError:
        return None


def _looks_up(found: object) -> bool:
    """Whether it is a server http.server's bind binds, which asks socket.getfqdn, or a function that makes one by
    default."""
    if isinstance(found, type):
        return issubclass(found, http.server.HTTPServer)
    try:
        defaults = [parameter.default for parameter in inspect.signature(found).parameters.values()]
    except (TypeError, ValueError):
        return False
    return any(isinstance(default, type) and _looks_up(default) for default in defaults)


@functools.cache
def _serves(dotted: str) -> bool:
    return _looks_up(_reached(dotted))


def _named(node: ast.AST, names: dict[str, str]) -> str | None:
    """The dotted name a name or attribute stands for, its head in names or a constant module imported by a call."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name) and node.id in names:
        head = names[node.id]
    elif (
        isinstance(node, ast.Call)
        and _dotted(node.func, names) in {"importlib.import_module", "pytest.importorskip"}
        and [type(arg) for arg in node.args] == [ast.Constant]
        and isinstance(node.args[0].value, str)
    ):
        head = node.args[0].value
    else:
        return None
    return ".".join([head, *reversed(parts)])


def _kept(tree: ast.AST, names: dict[str, str]) -> dict[str, str]:
    """names with each plain name an assignment keeps a module, or another dotted name, in."""
    kept = dict(names)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            dotted = _named(node.value, kept)
            for target in targets:
                if dotted is not None and isinstance(target, ast.Name):
                    kept.setdefault(target.id, dotted)
    return kept


def _mentions(tree: ast.AST, names: dict[str, str]) -> set[int]:
    """The nodes of an annotation and of isinstance's or issubclass's classes, which make no server."""
    roots: list[ast.AST] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.arg) and node.annotation:
            roots.append(node.annotation)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.returns:
            roots.append(node.returns)
        elif isinstance(node, ast.AnnAssign):
            roots.append(node.annotation)
        elif isinstance(node, ast.Call) and _dotted(node.func, names) in {"isinstance", "issubclass"}:
            roots.extend(node.args[1:])
    return {id(inner) for root in roots for inner in ast.walk(root)}


def _servers(source: str) -> list[int]:
    """The lines where source names, or imports by name, what _looks_up holds."""
    tree = ast.parse(source)
    names = _kept(tree, _names(tree))
    mentions = _mentions(tree, names)
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and not node.level:
            dotted = [f"{node.module}.{alias.name}" for alias in node.names]
        elif isinstance(node, (ast.Name, ast.Attribute)) and id(node) not in mentions:
            dotted = [_named(node, names) or ""]
        else:
            continue
        if any(name and _serves(name) for name in dotted):
            found.add(node.lineno)
    return sorted(found)


def test_every_http_server_a_unit_test_makes_is_servers_py_s() -> None:
    """http.server's own bind asks socket.getfqdn for its address's name, a reverse lookup of 127.0.0.1 that took
    about 17.5 s a server on macOS's runner (card F46). The scan refuses the standard library's classes that bind so
    (http.server.HTTPServer and its subclasses) and its functions that make one by default (wsgiref's make_server),
    where a module names one or imports one by name, so a class a helper hands on is seen at the helper's import. An
    annotation and isinstance make no server, and socketserver's own servers look nothing up. No scan sees a name built
    at run time (getattr or import_module of a variable), or a module handed on but by an assignment to a plain name.
    The fakes a unit test starts as scripts, tests/molecule's, keep their own servers: harness.FAKE_START starts them
    with getfqdn answering at once, and the Molecule scenarios run them in Linux containers."""
    files = [path for path in repo_files("tests/unit", untracked=True) if path.suffix == ".py"]
    assert ONE_WAY in files and _servers(ONE_WAY.read_text()), "the scan sees servers.py make its servers"
    found = {
        str(path.relative_to(REPO)): lines
        for path in files
        if path != ONE_WAY and (lines := _servers(path.read_text()))
    }
    assert found == {}, "make a test's HTTP server with servers.Server or servers.ThreadingServer"


@pytest.mark.parametrize(
    ("source", "makes"),
    [
        ('from http.server import ThreadingHTTPServer\nThreadingHTTPServer(("127.0.0.1", 0), H)', True),
        ("import http.server\nclass S(http.server.HTTPServer):\n    pass", True),
        ('from wsgiref.simple_server import WSGIServer\nWSGIServer(("127.0.0.1", 0), H)', True),
        ('import wsgiref.simple_server as simple\nsimple.make_server("127.0.0.1", 0, app)', True),
        ("from http.server import ThreadingHTTPServer as ThreadingHTTPServer", True),
        ('import importlib\nimportlib.import_module("http.server").HTTPServer(("127.0.0.1", 0), H)', True),
        ('import pytest\nweb = pytest.importorskip("http.server")\nweb.HTTPServer(("127.0.0.1", 0), H)', True),
        ('import http.server\nserver: http.server.HTTPServer = http.server.HTTPServer(("127.0.0.1", 0), H)', True),
        ('import socketserver as ss\nss.TCPServer(("127.0.0.1", 0), H)', False),
        ("import http.server\ndef serve(server: http.server.HTTPServer) -> None:\n    pass", False),
        ("import http.server\ndef serve() -> http.server.HTTPServer:\n    pass", False),
        ("import http.server\nserver: http.server.HTTPServer", False),
        ("import http.server\nisinstance(server, http.server.HTTPServer)", False),
        ("from http.server import BaseHTTPRequestHandler\nclass H(BaseHTTPRequestHandler):\n    pass", False),
        ('from servers import ThreadingServer\nThreadingServer(("127.0.0.1", 0), H)', False),
        ('NAME = "http.server.HTTPServer"', False),
    ],
)
def test_the_scan_for_a_server_sees_each_way(source, makes) -> None:
    assert bool(_servers(source)) is makes


@pytest.mark.parametrize("kind", [Server, ThreadingServer])
def test_a_server_of_servers_py_binds_with_no_lookup_of_its_address_s_name(monkeypatch, kind) -> None:
    def looked_up(name: str = "") -> str:
        raise AssertionError(f"the server looked up {name!r}")

    monkeypatch.setattr(socket, "getfqdn", looked_up)
    with kind(("127.0.0.1", 0), http.server.BaseHTTPRequestHandler) as server:
        assert server.server_name == "127.0.0.1" and server.server_port == server.server_address[1] > 0


# ---------------------------------------------------------------- the kit's runs ----


def test_run_aw_runs_the_program_and_says_what_it_said(home) -> None:
    ran = run_aw("--version", home=home)
    python = ".".join(str(part) for part in sys.version_info[:3])
    assert (ran.returncode, ran.stdout, ran.stderr) == (0, f"aw from the checkout {REPO}, on Python {python}\n", "")
    # Isolated, by its absolute path, from the home.
    assert ran.args[:3] == [sys.executable, "-I", str(AW)]
    # Text on its standard input, which today's aw reads none of.
    assert run_aw("--version", home=home, stdin="typed\n").returncode == 0


def test_run_aw_never_reads_this_terminal_or_runs_another_program(home, tmp_path) -> None:
    with pytest.raises(AssertionError, match="never reads this terminal"):
        run_aw("--version", home=home, stdin=None)
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "aw").write_text("print('another')\n")
    with pytest.raises(AssertionError, match="is not tools/aw"):
        run_aw("--version", home=home, cwd=tmp_path, program="tools/aw")


def test_a_run_starts_in_a_temporary_folder_or_this_checkout_alone(home) -> None:
    # A run from one of the developer's own repositories would carry it to a VM as a repository sync's source.
    for run in (run_aw, run_launcher):
        with pytest.raises(pytest.fail.Exception, match="a run of aw starts in a temporary folder"):
            run("--version", home=home, cwd=Path("/"))
    with pytest.raises(pytest.fail.Exception, match="a run of aw starts in a temporary folder"):
        aw_at_a_terminal("--version", home=home, cwd=Path("/"), timeout=60)


def test_no_run_carries_the_developer_s_repository(home, monkeypatch) -> None:
    # This checkout is a repository sync's source for a run started in it with --project or --session (cli/started.py):
    # neither a run of the kit's nor one in the test's own process may start there.
    for words in (("code", "alpha", "--project", "demo"), ("code", "alpha", "--session=x")):
        with pytest.raises(pytest.fail.Exception, match="given neither --project nor --session, this checkout"):
            run_aw(*words, home=home, cwd=REPO)
    with pytest.raises(pytest.fail.Exception, match="given neither --project nor --session, this checkout"):
        aw_at_a_terminal("code", "alpha", "--project=demo", home=home, cwd=REPO, timeout=60)
    assert run_aw("--version", home=home, cwd=REPO).returncode == 0
    monkeypatch.setattr(dispatch, "dispatch", lambda *given: 0)
    monkeypatch.chdir(REPO)
    with pytest.raises(pytest.fail.Exception, match="carries this checkout as a sync's source"):
        main.main([str(REPO / "tools" / "aw"), "code", "alpha", "--project", "demo"])


def test_a_run_inherits_the_names_listed_and_the_home_s_alone(home, monkeypatch) -> None:
    # What would point the program at the developer's own: their ssh agent, a token, a config, a module path.
    for name in ("SSH_AUTH_SOCK", "GH_TOKEN", "GIT_CONFIG_GLOBAL", "ANSIBLE_HOME", "PYTHONPATH", "CLAUDE_CONFIG_DIR"):
        monkeypatch.setenv(name, "/developer/own")
    env = environment(home)
    kit = {
        paths.VARIABLE,
        "HOME",
        "XDG_CONFIG_HOME",
        "XDG_STATE_HOME",
        "XDG_DATA_HOME",
        "XDG_CACHE_HOME",
        "XDG_RUNTIME_DIR",
        "BROWSER",
        "GIT_CONFIG_NOSYSTEM",
    }
    assert [name for name in env if name not in PASSED_ON | kit and not name.startswith("LC_")] == []
    assert env[paths.VARIABLE] == env["HOME"] == str(home)
    elsewhere = {"BROWSER", "XDG_RUNTIME_DIR", "GIT_CONFIG_NOSYSTEM"}
    assert all(Path(env[name]).is_relative_to(home) for name in kit - elsewhere) and env["GIT_CONFIG_NOSYSTEM"] == "1"
    assert env["XDG_RUNTIME_DIR"] == str(aw_kit.runtime(home))


@pytest.mark.parametrize("tool", [*harness.DESKTOP_TOOLS, *harness.GUARDED_TOOLS, *harness.REFUSED_TOOLS])
def test_a_stand_in_is_first_on_path_and_a_run_that_reached_it_fails_its_test(home, tool) -> None:
    env = environment(home)
    found = shutil.which(tool, path=env["PATH"])
    assert found and Path(found).parent.parent == stand_ins(home), found
    reached = subprocess.run([found, "--asked"], env=env, stdin=subprocess.DEVNULL, capture_output=True, check=False)
    assert reached.returncode != 0
    with pytest.raises(pytest.fail.Exception, match=rf"(?m)^{re.escape(tool)} --asked$"):
        harness._fail_if_the_desktop_was_reached(stand_ins(home))
    # And the next run of the kit's fails the test for it.
    with pytest.raises(pytest.fail.Exception):
        run_aw("--version", home=home)
    # As the guard of this test's own process would once it ended: forgotten here, since the call is what it asserts.
    _forget_the_calls(stand_ins(home))


def _forget_the_calls(root: Path) -> None:
    for folder in (".desktop", ".refused"):
        (root / folder / "calls.log").unlink(missing_ok=True)


def test_no_git_of_an_engine_test_s_reads_a_system_config_so_none_asks_this_computer_s_keychain(home, tmp_path) -> None:
    """macOS's git names its login keychain's credential helper, osxkeychain, in a system config (Xcode's in a file
    GIT_CONFIG_SYSTEM leaves read) and runs it for a credential it is handed: an engine test's own process and a run of
    the kit's give git GIT_CONFIG_NOSYSTEM, as a stand-in machine's commands have it, checked before git runs. A system
    config of the test's own naming a recording stand-in by its path is then never read, nor any but the test's own
    files, as git config --list --show-origin, which runs no helper, says before git is handed the credential."""
    stand_in = harness._executable(tmp_path / "git-credential-osxkeychain", harness.DESKTOP_STAND_IN)
    (tmp_path / "gitconfig").write_text(f"[credential]\n\thelper = {stand_in}\n")
    handed = "protocol=https\nhost=github.com\nusername=x-access-token\npassword=made-up\n\n"
    approve = ["git", "credential", "approve"]
    read_config = ["git", "config", "--list", "--show-origin"]
    for each in (dict(os.environ), environment(home)):
        assert each.get("GIT_CONFIG_NOSYSTEM") == "1"
        env = {**each, "GIT_CONFIG_SYSTEM": str(tmp_path / "gitconfig"), "GIT_CEILING_DIRECTORIES": str(tmp_path)}
        # First what git reads, which runs no helper: only the test's own files, never a system config (Xcode's).
        said = subprocess.run(read_config, env=env, cwd=tmp_path, capture_output=True, text=True, check=False)
        origins = {line.split("\t", 1)[0] for line in said.stdout.splitlines()}
        assert all(origin.startswith(f"file:{tmp_path}{os.sep}") for origin in origins), said.stdout + said.stderr
        done = subprocess.run(approve, input=handed, env=env, cwd=tmp_path, capture_output=True, text=True, check=False)
        assert done.returncode == 0 and harness._text(tmp_path / "calls.log") == "", done.stderr


CREDENTIAL = re.compile(
    r"credential\.\S*helper|credential[\"',\s]+(?:fill|approve|reject)|git-credential|x-access-token"
)


def test_only_an_engine_test_hands_git_a_credential() -> None:
    """A git handed a credential or a credential helper is an engine test's (conftest.ENGINE_FILES), which reads no
    system config: no other test file names one, in a command line or a list of words, tracked or new."""
    texts = repo_texts("tests/unit", untracked=True)
    outside = [(path, text) for path, text in texts if path.name.startswith("test_") and path.suffix == ".py"]
    outside = [(path, text) for path, text in outside if not path.name.startswith(ENGINE_FILES)]
    assert outside
    assert [path.name for path, text in outside if CREDENTIAL.search(text)] == []
    assert CREDENTIAL.search('["git", "credential", "fill"]') and CREDENTIAL.search("git credential approve")


# The mappings a process of tests/ is started with (env=, or os.execve's and the like's) built from nothing - none of
# os.environ, aw_kit.environment or harness.GIT_ENV, in an engine test's process each carrying the guard's
# GIT_CONFIG_NOSYSTEM - that never name it either, counted by file, each file with why no git of those runs reads this
# computer's system config with a credential at hand. A new one names GIT_CONFIG_NOSYSTEM, or its file's count and
# why change here.
FROM_NOTHING = {
    "aw_machine.py": (
        2,
        "ssh's keeper, python -I -S given nothing; its command, given ssh's own mapping (naming it) by its words",
    ),
    "conftest.py": (1, "git rev-parse of the checkout: no remote, so no credential helper"),
    "harness.py": (
        2,
        "ansible on the stand-in hosts, whose python sets it itself (STAND_INS); a terminal's run, its caller's"
        " mapping: environment()'s, _env's for a play, or a shell's built on one",
    ),
    "live_kit.py": (1, "piped, its caller's mapping: environment()'s"),
    "test_ansible_config.py": (2, "a python probe of ansible's config and ansible-inventory: no git"),
    "test_aw_access_objects.py": (1, "the access script under sh, the Proxmox host's commands stand-ins: no git"),
    "test_aw_access_script.py": (2, "the access script under sh, the Proxmox host's commands stand-ins: no git"),
    "test_aw_aliases.py": (2, "ssh -G, and ssh to a stand-in machine: no git"),
    "test_aw_children.py": (2, "a run's start of a program of the test's own: no git"),
    "test_aw_cli_parse.py": (1, "a hint's sh under the system's PATH alone: no git"),
    "test_aw_cli_rules.py": (1, "python -I of a program of the test's own: no git"),
    "test_aw_engine_init.py": (2, "the init script under sh, the Proxmox host's commands stand-ins: no git"),
    "test_aw_engine_seed.py": (1, "the seal's script with stand-ins: no git"),
    "test_aw_guards.py": (4, "a child pytest, whose engine tests' processes the guard gives it"),
    "test_aw_guest_helper.py": (1, "a guest helper's python, the machine's commands stand-ins: no git"),
    "test_aw_guest_reader.py": (3, "the reader's gate and probe: no git"),
    "test_aw_guest_wiring.py": (1, "python -I of a question: no git"),
    "test_aw_image.py": (1, "ansible-playbook --list-tasks, which runs no task"),
    "test_aw_layer1_events.py": (1, "the holder's child, given layer1.environment(os.environ) through its words"),
    "test_aw_layer1_play.py": (
        3,
        "ansible-playbook --list-tasks, which runs no task; layer1.run's refusals of a mapping",
    ),
    "test_aw_machine.py": (1, "a child pytest, whose engine tests' processes the guard gives it"),
    "test_aw_mcp_jobs.py": (1, "the MCP server under python -I, its aw a stand-in: no git"),
    "test_aw_mcp_server.py": (1, "a python -I probe of the server's imports: no git"),
    "test_aw_person_key.py": (5, "ssh-add, and layer 1's plays on stand-in machines, whose ssh's mapping names it"),
    "test_aw_release_signature.py": (1, "git verify-tag in a repository of the test's own: no remote"),
    "test_aw_session_notes.py": (8, "a guest helper under a PATH of the test's stand-ins alone, which holds no git"),
    "test_aw_trials.py": (1, "sleep: no git"),
    "test_ci.py": (2, "a workflow's step under bash, its git on repositories of the test's own, a local origin"),
    "test_control_bridge.py": (1, "the bridge under python -I -S: no git"),
    "test_control_github.py": (1, "the fake gh, and the fake standing as git: never git itself"),
    "test_control_install.py": (2, "the agent's start script: no git"),
    "test_control_jump.py": (1, "ssh -G: no git"),
    "test_control_reach.py": (2, "the job's ssh-agent and ssh-add, and ssh to a stand-in: no git"),
    "test_control_relay.py": (2, "ssh-add -l, and ssh to a stand-in: no git"),
    "test_control_updater.py": (3, "the updater under the distribution's python, and uv's finder: no git"),
    "test_control_wiring.py": (1, "the job's program as its unit runs it: no git"),
    "test_galaxy_install.py": (2, "ansible-galaxy against a stand-in on loopback: no git"),
    "test_golden.py": (2, "the golden scrub's sh with stand-ins: no git"),
    "test_harness.py": (1, "a stand-in host's python, which sets it itself"),
    "test_justfile.py": (
        12,
        "just, env-run and tools/check on the checkout or repositories of the test's own: no remote",
    ),
    "test_processes.py": (4, "ansible on a stand-in host, a child pytest, sleep and a probe of the test's own: no git"),
    "test_route.py": (1, "ssh with a stand-in hop: no git"),
    "test_shards.py": (2, "a child pytest, whose engine tests' processes the guard gives it"),
    "test_test_live.py": (2, "a child pytest, and python of a crash: no git"),
}
STARTERS = frozenset({"run", "Popen", "check_output", "check_call", "call", "create_subprocess_exec", "open_process"})
# A starter given the mapping by position, and that position.
EXECS = {"execve": 2, "execvpe": 2, "spawnve": 3}
BUILT_ON = re.compile(
    r"\*\*os\.environ\b|dict\(os\.environ\)|os\.environ\.copy\(\)|\bos\.environ\s*\||\benvironment\(|\bGIT_ENV\b"
    r"|GIT_CONFIG_NOSYSTEM"
)
SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)


def _sources(text: str) -> Iterator[tuple[str, ast.Module]]:
    """A Python file's text and tree, then each of its module's strings that is Python of its own: a stand-in's."""
    tree = ast.parse(text)
    yield text, tree
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            with contextlib.suppress(SyntaxError):
                yield node.value.value, ast.parse(node.value.value)


def _binds(scope: ast.AST) -> tuple[dict[str, list[ast.AST]], dict[str, list[ast.AST]], set[str]]:
    """What a scope binds each name to, what changes each in place (an item set, an update), and its parameters."""
    bound: dict[str, list[ast.AST]] = {}
    changed: dict[str, list[ast.AST]] = {}
    params = set()
    if isinstance(scope, SCOPES):
        params = {arg.arg for arg in ast.walk(scope.args) if isinstance(arg, ast.arg)}
    stack = list(ast.iter_child_nodes(scope))
    while stack:
        node = stack.pop()
        if isinstance(node, (*SCOPES, ast.ClassDef)):
            if not isinstance(node, ast.Lambda):
                bound.setdefault(node.name, []).append(node)
            continue
        targets = []
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, (ast.AugAssign, ast.AnnAssign, ast.For, ast.AsyncFor, ast.comprehension)):
            targets = [node.target]
        elif isinstance(node, ast.withitem) and node.optional_vars is not None:
            targets = [node.optional_vars]
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if isinstance(node.func.value, ast.Name) and node.func.attr in ("update", "setdefault"):
                changed.setdefault(node.func.value.id, []).append(node)
        for target in targets:
            if isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name):
                changed.setdefault(target.value.id, []).append(node)
                continue
            for name in ast.walk(target):
                if isinstance(name, ast.Name):
                    bound.setdefault(name.id, []).append(node)
        stack.extend(ast.iter_child_nodes(node))
    return bound, changed, params


def _mappings(text: str, tree: ast.Module) -> Iterator[tuple[int, str]]:
    """Each mapping a process is started with in tree: its line, and its text with the text of what binds or changes
    each name in it, followed out through the scopes around it as Python finds a name, a method of self by its name."""
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    methods: dict[str, list[ast.AST]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    methods.setdefault(item.name, []).append(item)
    scopes: dict[int, tuple] = {}
    for call in ast.walk(tree):
        if not isinstance(call, ast.Call):
            continue
        name = call.func.attr if isinstance(call.func, ast.Attribute) else getattr(call.func, "id", "")
        if name in STARTERS:
            value = next((each.value for each in call.keywords if each.arg == "env"), None)
        else:
            value = call.args[EXECS[name]] if name in EXECS and len(call.args) > EXECS[name] else None
        if value is None:
            continue
        chain, node = [], call
        while node in parents:
            node = parents[node]
            if isinstance(node, (*SCOPES, ast.Module)):
                chain.append(node)
        texts, todo, seen = [], [value], set()
        while todo:
            node = todo.pop()
            texts.append(ast.get_source_segment(text, node) or "")
            for each in ast.walk(node):
                if isinstance(each, ast.Attribute) and isinstance(each.value, ast.Name) and each.value.id == "self":
                    if f"self.{each.attr}" not in seen:
                        seen.add(f"self.{each.attr}")
                        todo.extend(methods.get(each.attr, []))
                    continue
                if not isinstance(each, ast.Name) or each.id in seen:
                    continue
                seen.add(each.id)
                for scope in chain:
                    bound, changed, params = scopes.setdefault(id(scope), _binds(scope))
                    todo.extend(changed.get(each.id, []))
                    if each.id in bound or each.id in params:
                        todo.extend(bound.get(each.id, []))
                        break
        yield call.lineno, "\n".join(texts)


def _from_nothing(texts: Iterable[tuple[Path, str]]) -> dict[str, list[int]]:
    """Each Python file's mappings built from nothing that never name GIT_CONFIG_NOSYSTEM, by their lines."""
    found: dict[str, list[int]] = {}
    for path, text in texts:
        if path.suffix == ".py":
            for source, tree in _sources(text):
                for line, built in _mappings(source, tree):
                    if not BUILT_ON.search(built):
                        found.setdefault(path.name, []).append(line)
    return found


def test_an_env_from_nothing_names_git_config_nosystem() -> None:
    """A test that builds a process's environment from nothing takes the guard's GIT_CONFIG_NOSYSTEM away from it:
    a git there on macOS reads the system config, which names the login keychain's helper, and runs it for a
    credential it is handed. So every such mapping in tests/ - the stand-ins' own sources among them - names it, or
    its file stands in FROM_NOTHING with why no git there holds a credential."""
    found = _from_nothing(repo_texts("tests", untracked=True))
    assert {name: len(lines) for name, lines in found.items()} == {
        name: count for name, (count, _) in FROM_NOTHING.items()
    }, {name: lines for name, lines in found.items() if len(lines) != FROM_NOTHING.get(name, (0,))[0]}


@pytest.mark.parametrize(
    "made",
    [
        'subprocess.run(["git", "clone", url], env={"PATH": os.defpath, "HOME": str(home), "LC_ALL": "C"})',
        'env = {"HOME": home}\nenv["PATH"] = path\nos.execve("/usr/bin/git", ["git", "fetch"], env)',
        "def start(env):\n    return subprocess.Popen(argv, env=env)",
        'S = """\nimport os\nos.execve(p, [p], {"HOME": h})\n"""',
    ],
)
def test_a_mapping_from_nothing_is_found_its_helpers_and_stand_ins_sources_among_them(made) -> None:
    found = _from_nothing([(Path("test_x.py"), made)])
    assert list(found) == ["test_x.py"] and len(found["test_x.py"]) == 1, found


@pytest.mark.parametrize(
    "made",
    [
        'subprocess.run(argv, env={**os.environ, "HOME": h})',
        'subprocess.run(argv, env={**GIT_ENV, "HOME": h})',
        'subprocess.run(argv, env={"HOME": h, "GIT_CONFIG_NOSYSTEM": "1"})',
        'env = environment(home)\n\ndef run():\n    env["PATH"] = path\n    subprocess.run(argv, env=env)',
        "os.execve(p, [p], dict(os.environ))",
    ],
)
def test_a_mapping_built_on_the_environment_or_naming_git_config_nosystem_is_not_listed(made) -> None:
    assert _from_nothing([(Path("test_x.py"), made)]) == {}


@pytest.mark.parametrize(
    "name", ["PATH", "HOME", "BROWSER", paths.VARIABLE, "GIT_CONFIG_NOSYSTEM", "XDG_CONFIG_HOME", "XDG_RUNTIME_DIR"]
)
def test_a_test_s_env_never_lifts_a_guard(home, name) -> None:
    lifted = {name: "/elsewhere"}
    for run in (
        lambda: run_aw("--version", home=home, env=lifted),
        lambda: aw_at_a_terminal("--version", home=home, env=lifted),
        lambda: imports_of("--version", home=home, env=lifted),
    ):
        with pytest.raises(pytest.fail.Exception, match=rf"never sets {name}\b.*first_on_path=\(dir, \.\.\.\)"):
            run()
    # Any other variable is the test's to set, and GIT_CONFIG_NOSYSTEM to the kit's own value.
    assert environment(home, {"AW_TEST_OWN": "yes"})["AW_TEST_OWN"] == "yes"
    assert environment(home, {"GIT_CONFIG_NOSYSTEM": "1"})["GIT_CONFIG_NOSYSTEM"] == "1"


def test_first_on_path_goes_ahead_of_the_stand_ins_and_keeps_them(home, tmp_path) -> None:
    mine = tmp_path / "mine"
    mine.mkdir()
    harness._executable(mine / "ssh", "#!/bin/sh\necho mine\n")
    env = environment(home, first_on_path=(mine,))
    assert shutil.which("ssh", path=env["PATH"]) == str(mine / "ssh")
    for tool in [*harness.DESKTOP_TOOLS, *harness.GUARDED_TOOLS, *harness.REFUSED_TOOLS]:
        if tool != "ssh":
            assert Path(shutil.which(tool, path=env["PATH"])).parent.parent == stand_ins(home), tool
    assert run_aw("--version", home=home, first_on_path=(mine,)).returncode == 0
    rc, _ = aw_at_a_terminal("--version", home=home, first_on_path=(mine,), timeout=60)
    assert rc == 0 and ENTRY in imports_of("--version", home=home, first_on_path=(str(mine),))


def test_a_log_still_being_written_is_read_to_its_last_whole_line(tmp_path) -> None:
    """A stand-in or a fake appends its log a line at a time, and a test may read it while the next line is half
    written (the fake Proxmox's calls.log, torn under a Ctrl-C test): harness._text, which the harness and every
    engine test read such a log through, takes the lines that end in a newline alone, a character cut in two included,
    and a torn first line as nothing. A log not yet made reads empty, and a finished one whole."""
    log = tmp_path / "calls.log"
    assert (harness._text(log), harness._lines(log), harness._json_lines(log)) == ("", [], [])
    written = [{"method": "GET", "path": "/version"}, {"method": "POST", "path": "/access/users"}]
    whole = "".join(json.dumps(entry) + "\n" for entry in written).encode()
    torn = json.dumps({"method": "GET", "path": "/nodes/pve/status", "agent": "\u00e9"}, ensure_ascii=False).encode()
    for cut in (len(torn) // 2, torn.index("\u00e9".encode()) + 1):
        log.write_bytes(torn[:cut])
        assert (harness._text(log), harness._json_lines(log)) == ("", []), torn[:cut]
        log.write_bytes(whole + torn[:cut])
        assert harness._json_lines(log) == written, torn[:cut]
        assert harness._lines(log) == [json.dumps(entry) for entry in written], torn[:cut]
    log.write_bytes(whole + torn + b"\n")
    assert harness._json_lines(log) == [*written, json.loads(torn)]


def test_a_fake_proxmox_leaves_no_file_open_at_its_end(tmp_path) -> None:
    """Every file harness._fake_pve opens (_serve's pipes to the fake's process) and every refusal of a VM's first
    agent polls (_pve_vm's) is closed by the fixture's end: left to the collector, each is a ResourceWarning, which
    `-W error` makes the test's error."""
    with warnings.catch_warnings(record=True) as seen:
        warnings.simplefilter("always", ResourceWarning)
        for base in harness._fake_pve(tmp_path):
            harness._pve_vm(base, 9010, "alpha", running=True)
        gc.collect()
    assert [str(each.message) for each in seen if issubclass(each.category, ResourceWarning)] == []


def test_a_fake_that_outlives_its_stop_s_wait_is_killed(tmp_path) -> None:
    """harness._stop ends a fake that takes no SIGTERM by SIGKILL once its wait is up, and closes its pipes: a fake
    left running holds its port and its files past the test, and a raising stop leaves the next fakes running."""
    deaf = harness._executable(
        tmp_path / "deaf.py",
        "import signal, time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\nprint(0, flush=True)\ntime.sleep(60)\n",
    )
    server, _ = harness._start(deaf)
    harness._stop(server, within=0.2)
    assert server.returncode == -signal.SIGKILL and server.stdout.closed and server.stderr.closed


def test_the_browser_is_a_stand_in_too(home) -> None:
    assert environment(home)["BROWSER"] == str(stand_ins(home) / ".desktop" / "open")


def test_aw_at_a_terminal_runs_the_program_at_a_terminal_of_its_own(home) -> None:
    rc, output = aw_at_a_terminal("--version", home=home, timeout=60)
    assert rc == 0 and f"aw from the checkout {REPO}" in output.decode(), output


def test_imports_of_lists_what_a_run_loaded(home) -> None:
    loaded = imports_of("help", home=home)
    assert ENTRY in loaded and "claude_vm.fleet" not in loaded
    assert not {name for name in loaded if name.split(".")[0] in ("ansible", "yaml", "asyncio", "subprocess")}


def test_imports_of_lists_what_importing_one_module_loaded(home) -> None:
    loaded = imports_of(module="claude_vm.fleet.paths", home=home)
    assert {"claude_vm", "claude_vm.fleet", "claude_vm.fleet.paths", "dataclasses"} <= loaded, sorted(loaded)
    assert ENTRY not in loaded and "claude_vm.secret" not in loaded


@pytest.mark.parametrize(
    ("module", "words", "said"),
    [
        pytest.param("claude_vm.fleet; import os", (), "by its dotted name", id="code-after-the-name"),
        pytest.param("claude_vm..fleet", (), "by its dotted name", id="an-empty-part"),
        pytest.param("claude_vm.fleet\n", (), "by its dotted name", id="a-newline"),
        pytest.param("", (), "by its dotted name", id="empty"),
        pytest.param("claude_vm.fleet", ("--version",), "by its dotted name", id="words-beside-it"),
        pytest.param(
            "claude_vm.no_such_module", (), "importing claude_vm.no_such_module failed", id="an-import-that-fails"
        ),
    ],
)
def test_imports_of_fails_a_module_it_cannot_list(home, module: str, words: tuple[str, ...], said: str) -> None:
    # The guard's own sentence: without the guard, a name that is no dotted name still fails, for another reason, once
    # it has run as code.
    with pytest.raises(pytest.fail.Exception) as refused:
        imports_of(*words, module=module, home=home)
    assert said in str(refused.value)


def test_imports_of_runs_nothing_of_a_name_it_refuses(home, tmp_path) -> None:
    made = tmp_path / "made-by-the-name"
    with pytest.raises(pytest.fail.Exception, match="by its dotted name"):
        imports_of(module=f"os; open({str(made)!r}, 'w').close()", home=home)
    assert not made.exists()


# ---------------------------------------------------------------- the canary search ----


def test_the_search_finds_a_secret_in_a_file_or_a_folder(tmp_path) -> None:
    (tmp_path / "log").write_text(f"token={SECRET}\n")
    (tmp_path / "folder" / "deep").mkdir(parents=True)
    (tmp_path / "folder" / "deep" / "state.json").write_text('{"ok": true}\n')
    assert searched_for([SECRET], tmp_path / "log") == [(tmp_path / "log", SECRET)]
    assert searched_for([SECRET, b"other"], tmp_path / "folder") == []
    wrapped = Secret(SECRET)
    assert searched_for([wrapped], tmp_path) == [(tmp_path / "log", wrapped)]


def test_the_search_fails_when_it_searched_nothing(tmp_path) -> None:
    (tmp_path / "empty").write_text("")
    (tmp_path / "folder").mkdir()
    (tmp_path / "log").write_text("something\n")
    for secrets, where in (
        ([SECRET], [tmp_path / "missing"]),
        ([SECRET], [tmp_path / "log", tmp_path / "empty"]),
        ([SECRET], [tmp_path / "folder"]),
        ([], [tmp_path / "log"]),
        ([""], [tmp_path / "log"]),
        ([SECRET], []),
    ):
        with pytest.raises(pytest.fail.Exception):
            searched_for(secrets, *where)


# ---------------------------------------------------------------- Secret ----


def test_a_secret_is_never_said() -> None:
    secret = Secret(SECRET)
    shown = [
        repr(secret),
        str(secret),
        f"{secret}",
        f"{secret!r}",
        f"{secret!s}",
        f"{secret:>40}",
        "{}".format(secret),  # noqa: UP032 - format is one way a secret is shown
        "%s %r" % (secret, secret),  # noqa: UP031 - the old way is one way a secret is shown
        json.dumps({"token": secret}, default=str),
        repr([secret, {"token": secret}]),
    ]
    stream = io.StringIO()
    logger = logging.getLogger("aw-guards")
    handler = logging.StreamHandler(stream)
    logger.addHandler(handler)
    try:
        logger.warning("token %s", secret)
    finally:
        logger.removeHandler(handler)
    shown.append(stream.getvalue())
    assert [text for text in shown if SECRET in text] == []
    assert all(MARK in text for text in shown), shown


def test_a_secret_refuses_json_and_pickle_and_copies_as_itself() -> None:
    secret = Secret(SECRET)
    with pytest.raises(TypeError):
        json.dumps({"token": secret})
    for protocol in range(pickle.HIGHEST_PROTOCOL + 1):
        with pytest.raises(TypeError):
            pickle.dumps(secret, protocol=protocol)
    assert copy.copy(secret) is secret and copy.deepcopy(secret) is secret

    @dataclasses.dataclass
    class Login:
        name: str
        token: Secret

    held = dataclasses.asdict(Login("dev", secret))
    assert held["token"] is secret
    with pytest.raises(TypeError):
        json.dumps(held)


def test_a_secret_strikes_itself_from_a_text_and_says_nothing_else() -> None:
    secret = Secret(SECRET)
    assert secret.struck(f"echoed {SECRET} and {SECRET}!") == f"echoed {MARK} and {MARK}!"
    assert secret.struck("nothing of it") == "nothing of it" and secret.struck("") == ""
    assert Secret("").struck("anything") == "anything"
    for value in (SECRET.encode(), None, Secret(SECRET)):
        with pytest.raises(TypeError) as refused:
            secret.struck(value)
        assert SECRET not in str(refused.value)


def test_a_secret_holds_a_string_and_reveal_alone_reads_it() -> None:
    assert Secret(SECRET).reveal() == SECRET
    for value in (SECRET.encode(), 42, None, Secret(SECRET)):
        with pytest.raises(TypeError):
            Secret(value)
    assert not hasattr(Secret(SECRET), "__dict__")


def _reveals(source: str) -> list[int]:
    """The lines where source reads a Secret's value: reveal reached as an attribute, called or kept to call later
    (token.reveal, partial(token.reveal)), a call of reveal by its name, or reveal named to getattr or methodcaller."""
    return sorted(
        {
            node.lineno
            for node in ast.walk(ast.parse(source))
            if (isinstance(node, ast.Attribute) and node.attr == "reveal")
            or (isinstance(node, ast.Call) and _callee(node) == "reveal")
            or (
                isinstance(node, ast.Call)
                and _callee(node) in ("getattr", "methodcaller")
                and any(getattr(arg, "value", None) == "reveal" for arg in node.args[:2])
            )
        }
    )


def _product_python() -> list[Path]:
    """The product's Python: lib/ and tools/, a file without .py known by its first line."""
    found = []
    for path in repo_files("lib", "tools", untracked=True):
        if path.suffix == ".py" or (path.suffix == "" and path.read_bytes()[:64].startswith(b"#!/usr/bin/env python")):
            found.append(path)
    return found


def test_only_the_modules_reveals_names_read_a_secret_s_value() -> None:
    files = _product_python()
    assert AW in files and REPO / "lib" / "claude_vm" / "secret.py" in files, len(files)
    found = sorted(str(path.relative_to(REPO)) for path in files if _reveals(path.read_text()))
    assert found == sorted(REVEALS), "a module that sends a secret on is added to REVEALS, with why"
    assert all(reason.strip() for reason in REVEALS.values())


@pytest.mark.parametrize(
    ("source", "reads"),
    [
        ("token.reveal()", True),
        ("headers = {'Authorization': f'PVEAPIToken={secret.reveal()}'}", True),
        ("getattr(secret, 'reveal')()", True),
        ("send = token.reveal\nsend()", True),
        ("functools.partial(token.reveal)", True),
        ("operator.methodcaller('reveal')(token)", True),
        ("def reveal(self):\n    return self.value", False),
        # A word of VS Code's tasks, which lib/claude_vm/editors/vscode.py writes.
        ("presentation = {'reveal': 'always'}", False),
        ("Secret(value)", False),
    ],
)
def test_the_scan_for_reveal_sees_each_way(source, reads) -> None:
    assert bool(_reveals(source)) is reads


# What no module of the new engine imports, each with the folders that may: proxmoxer and requests left with K25,
# httpx2 comes only with the MCP SDK, and pydantic is the add-on's (docs/architecture/engine/1-the-two-engines.md).
LEAVING = {"proxmoxer": (), "requests": (), "httpx2": (), "pydantic": ("lib/claude_vm/control/",)}
# The two dependencies K25 removed; every other the engine needs, each by its top-level module.
CUTOVER = ("proxmoxer", "requests")
TOP_LEVEL = {"ansible-core": "ansible"}


def _engine_python() -> list[Path]:
    """The new engine's Python: its subpackages of lib/claude_vm/, secret.py and tools/aw."""
    kept = []
    for listed in repo_files("lib/claude_vm", "tools/aw", untracked=True):
        parts = listed.relative_to(REPO).parts
        if parts[0] == "tools" or parts == ("lib", "claude_vm", "secret.py"):
            kept.append(listed)
        elif listed.suffix == ".py" and len(parts) > 3 and parts[2] in NEW:
            kept.append(listed)
    return kept


def _imported(source: str, packages: Iterable[str], package: str | None = None) -> set[str]:
    """Those of packages, each a dotted name, that source imports at the top or in a function, by import or
    import_module; a relative import resolved from package, the file's own, where it is given."""
    tree = ast.parse(source)
    names = _imports(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level and package:
            parts = package.split(".")
            base = ".".join([*parts[: len(parts) - node.level + 1], *([node.module] if node.module else [])])
            names |= {base, *(f"{base}.{alias.name}" for alias in node.names)}
    return {wanted for wanted in packages if any(name == wanted or name.startswith(f"{wanted}.") for name in names)}


def test_no_module_of_the_new_engine_imports_a_package_the_cutover_removes_or_pydantic_but_control() -> None:
    files = _engine_python()
    assert {AW, REPO / "lib" / "claude_vm" / "control" / "__init__.py"} <= set(files)
    found = [
        (str(path.relative_to(REPO)), package)
        for path in files
        for package in sorted(_imported(path.read_text(), LEAVING, _package(path)))
        if not str(path.relative_to(REPO)).startswith(LEAVING[package])
    ]
    assert found == []


@pytest.mark.parametrize(
    ("source", "found"),
    [
        ("import requests", {"requests"}),
        ("import requests.adapters as adapters", {"requests"}),
        ("from proxmoxer import ProxmoxAPI", {"proxmoxer"}),
        ("from httpx2 import Client", {"httpx2"}),
        ("def model():\n    from pydantic import BaseModel", {"pydantic"}),
        ("importlib.import_module('pydantic.fields')", {"pydantic"}),
        ("import requests_toolbelt\nfrom pydantic_core import core_schema", set()),
        ("from .requests import send", set()),
        ("name = 'requests'", set()),
        ("importlib.import_module(name='pydantic')", {"pydantic"}),
        ("from importlib import import_module as load\nload('fido2')", {"fido2"}),
        ("from claude_vm import control", {"claude_vm.control"}),
        ("from ..control import names", {"claude_vm.control"}),
        ("from .. import control", {"claude_vm.control"}),
        ("from . import control", set()),
        ("import claude_vm.controls", set()),
    ],
)
def test_the_scan_for_an_imported_package_sees_each_way(source, found) -> None:
    assert _imported(source, (*LEAVING, "fido2", "claude_vm.control"), "claude_vm.cli") == found


def test_the_engine_needs_each_package_the_product_depends_on_and_the_two_k25_removed_are_gone() -> None:
    from claude_vm.cli import dispatch

    pinned = tomllib.loads((REPO / "pyproject.toml").read_text())["project"]["dependencies"]
    names = {re.match(r"[A-Za-z0-9_.-]+", pin).group(0) for pin in pinned}
    assert not set(CUTOVER) & names
    assert {TOP_LEVEL.get(name, name) for name in names} == set(dispatch.NEEDS)


# ---------------------------------------------------------------- the add-on's group ----

CONTROL = "lib/claude_vm/control/"
# The add-on's own tests, which may import its packages: tests/unit/test_control_*.py, the job's, controller's and
# control --on's scenarios (L13, L17, L20i), and the controller's role's lookup, which reads the install from control/
# (L17).
CONTROL_TESTS = re.compile(
    r"tests/unit/test_control_\w+\.py|tests/browser/\w+\.py|molecule/(?:job|controller|on)/\w+\.py"
    r"|roles/controller/lookup_plugins/\w+\.py"
)
# The add-on's packages of today: the group grows with the add-on, and a package whose import name is not its
# distribution's goes into TOP_LEVEL.
ADD_ON = {"fido2", "segno", "starlette", "uvicorn"}
WITHOUT = """
import importlib, json, sys, types
sys.path.insert(0, {lib!r})
for name in {blocked!r}:
    sys.modules[name] = None
failed = {{}}
for module in {modules!r}:
    try:
        importlib.import_module(module)
    except Exception as error:
        failed[module] = f"{{type(error).__name__}}: {{error}}"
from claude_vm.guest import bundle
for verb in {packed!r}:
    saved = dict(sys.modules)
    try:
        for name in bundle.PACKAGES:
            sys.modules[name] = types.ModuleType(name)
        for name, source in bundle.sources(verb).items():
            sys.modules[name] = made = types.ModuleType(name)
            exec(compile(source, name, "exec"), made.__dict__)
    except Exception as error:
        failed[verb] = f"{{type(error).__name__}}: {{error}}"
    finally:
        sys.modules.clear()
        sys.modules.update(saved)
print(json.dumps(failed))
"""


def _pyproject() -> dict:
    return tomllib.loads((REPO / "pyproject.toml").read_text())


def _module(distribution: str) -> str:
    """A distribution's top-level module: TOP_LEVEL's, or its normalised name."""
    name = re.sub(r"[-_.]+", "-", distribution.lower())
    return TOP_LEVEL.get(name, name.replace("-", "_"))


def _control_packages() -> set[str]:
    """The top-level module of each package pyproject.toml's group `control` pins."""
    pinned = _pyproject()["dependency-groups"]["control"]
    return {_module(re.match(r"[A-Za-z0-9_.-]+", pin).group(0)) for pin in pinned}


def test_a_package_of_the_group_is_scanned_and_blocked_by_its_import_name(monkeypatch) -> None:
    """A distribution imported by another name (PyJWT as jwt) is looked for by that name, once TOP_LEVEL says it."""
    monkeypatch.setitem(TOP_LEVEL, "pyjwt", "jwt")
    monkeypatch.setattr(
        sys.modules[__name__], "_pyproject", lambda: {"dependency-groups": {"control": ["PyJWT==2.10.1", "segno"]}}
    )
    assert _control_packages() == {"jwt", "segno"}
    assert [_module(name) for name in ("pyjwt", "ruamel.yaml", "ansible-core")] == ["jwt", "ruamel_yaml", "ansible"]


def _packed_by_their_ansible_name() -> tuple[set[str], tuple[str, ...]]:
    """The helper's files that import one another by the names a module of Ansible's imported them by
    (ansible.module_utils.<name>), with the verbs whose scripts define them so (bundle.MODULES', the probe's and those
    of a file with NEEDS): K28a moved them into guest/helper/, where no import by their own dotted name finds them."""
    needing = tuple(verb for verb, (_, name) in bundle.OWN.items() if name in bundle.NEEDS)
    verbs = (*bundle.MODULES, "probe", *needing)
    files = {
        path
        for verb in verbs
        for name, path in bundle._files(verb).items()
        if name.startswith("ansible.") or name in bundle.MODULES or name in bundle.NEEDS
    }
    modules = {".".join(path.relative_to(REPO / "lib").with_suffix("").parts) for path in files}
    return modules, verbs


def _new_modules_but_control() -> list[str]:
    """Every module of the new subpackages but control/, by its dotted name."""
    modules = []
    for path in repo_files("lib/claude_vm", untracked=True):
        parts = path.relative_to(REPO / "lib").with_suffix("").parts
        if path.suffix == ".py" and len(parts) > 2 and parts[1] in NEW and parts[1] != "control":
            modules.append(".".join(parts[:-1] if parts[-1] == "__init__" else parts))
    return sorted(modules)


def test_no_module_outside_control_imports_it_or_a_package_of_the_add_on_s_group() -> None:
    """fido2 and segno come only with the group `control`, which no release's install brings (Starlette and
    uvicorn come with mcp too, so this scan alone holds them). A module that imported one, or control itself, a road
    to them when a function runs that the child's imports never take, would need what the base lacks: every Python
    file of the checkout is read but control/'s and the add-on's own tests (CONTROL_TESTS), a relative import too."""
    assert ADD_ON <= _control_packages()
    scanned = {*_control_packages(), "claude_vm.control"}
    files = []
    for path, text in repo_texts(untracked=True):
        relative = str(path.relative_to(REPO))
        if _is_python(path, text) and not relative.startswith(CONTROL) and not CONTROL_TESTS.fullmatch(relative):
            files.append((path, relative, text))
    read = {relative for _, relative, _ in files}
    assert {"tools/aw", "lib/claude_vm/cli/main.py", "lib/claude_vm/route.py", "tests/unit/harness.py"} <= read
    found = [
        (relative, package)
        for path, relative, text in files
        for package in sorted(_imported(text, scanned, _package(path)))
    ]
    assert found == []


def test_every_other_new_subpackage_imports_in_an_environment_synced_without_the_add_on_s_group() -> None:
    """What only the group `control` brings, by uv.lock (fido2 and segno: Starlette and uvicorn come with mcp too, and
    the scan holds them), is made unimportable in a child, which then imports every module of every new subpackage but
    control/, the helper's files that import one another by Ansible's names as the helper's script defines them: an
    import of one at a module's top, or through a package that needs it, fails there even where the group is installed.
    What a sync installs is tools/stale_scripts.py's reading of the lock."""
    stale_scripts = harness.load_module(REPO / "tools" / "stale_scripts.py", register=False)
    entries = tomllib.loads((REPO / "uv.lock").read_text())["package"]
    root = next(package for package in entries if package["name"] == "agent-warehouse")
    packages = {package["name"]: package for package in entries}
    brought = stale_scripts.reached(packages, root["dev-dependencies"]["control"])
    only = sorted(_module(name) for name in brought - stale_scripts.locked(REPO / "uv.lock"))
    assert {"fido2", "segno"} <= set(only), only
    packed, verbs = _packed_by_their_ansible_name()
    every = _new_modules_but_control()
    assert {"claude_vm.cli.main", "claude_vm.engine", "claude_vm.guest.helper.main"} <= set(every)
    assert {"claude_vm.guest.helper.basic", "claude_vm.guest.helper.status_probe"} <= packed <= set(every)
    modules = [module for module in every if module not in packed]
    script = WITHOUT.format(lib=str(REPO / "lib"), blocked=only, modules=modules, packed=verbs)
    result = subprocess.run([sys.executable, "-I", "-c", script], capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr[-2000:]
    assert json.loads(result.stdout.splitlines()[-1]) == {}


# ---------------------------------------------------------------- the scenarios' volumes ----


def _volumes_kept(scenarios: Iterable[Path]) -> list[str]:
    """Each platform of these molecule.yml files that does not set `keep_volumes: false`, as `<scenario>:<platform>`."""
    return [
        f"{path.parent.name}:{platform.get('name')}"
        for path in scenarios
        for platform in yaml.safe_load(path.read_text())["platforms"]
        if platform.get("keep_volumes") is not False
    ]


def test_every_scenario_of_molecule_removes_its_containers_anonymous_volumes(tmp_path) -> None:
    """The docker driver's destroy keeps a container's anonymous volumes unless its platform sets `keep_volumes: false`,
    and the image declares /tmp and /sys/fs/cgroup: each run left them dangling on its lane (review 722's L7). Every
    scenario of molecule/, found by its molecule.yml, sets it on each platform; the scan misses no other spelling."""
    found = sorted(REPO.glob("molecule/*/molecule.yml"))
    assert {"system", "controller"} <= {path.parent.name for path in found}
    assert _volumes_kept(found) == []
    platforms = {"a": "", "b": "keep_volumes: true", "c": "keep_volumes: 'false'", "d": "keep_volumes: false"}
    (tmp_path / "s").mkdir()
    (tmp_path / "s" / "molecule.yml").write_text(
        "platforms:\n" + "".join(f"  - name: {name}\n    {line}\n" for name, line in platforms.items())
    )
    assert _volumes_kept([tmp_path / "s" / "molecule.yml"]) == ["s:a", "s:b", "s:c"]


# ---------------------------------------------------------------- the seed's writer ----

# The seed ISO's writer (lib/claude_vm/engine/seed.py, card E15), which every install that runs the engine carries.
SEED_WRITER = "pycdlib"
SEEDED = """
import sys
sys.path.insert(0, {lib!r})
for name in {blocked!r}:
    sys.modules[name] = None
from claude_vm.engine import seed
user = seed.user_data()
print(seed.build(user, seed.meta_data(user)).digest)
"""


def _lock() -> tuple[dict[str, dict], dict]:
    """uv.lock's packages by name, and the project's own entry."""
    entries = tomllib.loads((REPO / "uv.lock").read_text())["package"]
    return {package["name"]: package for package in entries}, next(
        package for package in entries if package["name"] == "agent-warehouse"
    )


def test_every_install_that_runs_the_engine_has_the_seed_s_writer_whatever_its_groups() -> None:
    """Card E16 (review 469): a release's aw install syncs no default group, mcp where asked (cli/install.py), and the
    updater syncs a control VM with the group control alone (control/updater/updater.py, read as text: no test outside
    the add-on's imports it); each reaches pycdlib, by tools/stale_scripts.py's reading of uv.lock, since it is one of
    the project's own dependencies and no group's, never chosen by a route."""
    from claude_vm.cli import install

    stale_scripts = harness.load_module(REPO / "tools" / "stale_scripts.py", register=False)
    packages, root = _lock()
    updater = (REPO / "lib" / "claude_vm" / "control" / "updater" / "updater.py").read_text()
    found = re.search(r'^GROUP = "([a-z]+)"$', updater, re.MULTILINE)
    assert found and "--no-default-groups" in updater
    assert '"--no-default-groups"' in (REPO / "lib" / "claude_vm" / "cli" / "install.py").read_text()
    syncs = {"the release's": [], "the release's with mcp": [install.OPTIONAL], "the updater's": [found.group(1)]}
    for sync, groups in syncs.items():
        roots = [*root["dependencies"], *(entry for group in groups for entry in root["dev-dependencies"][group])]
        assert SEED_WRITER in stale_scripts.reached(packages, roots), sync
    project = _pyproject()
    assert any(pin.startswith(f"{SEED_WRITER}==") for pin in project["project"]["dependencies"])
    assert not [group for group, pins in project["dependency-groups"].items() if any(SEED_WRITER in p for p in pins)]


def test_a_seed_is_built_where_only_what_the_release_s_sync_installs_is_there() -> None:
    """Every package of the default groups (tools/stale_scripts.py's reading; the group control's, which the checkout's
    environment has too, are held out by the text scan above) that a release's sync, the project's own dependencies
    alone, does not install is made unimportable in a child, which builds a seed: the build an install made the
    release's way runs."""
    stale_scripts = harness.load_module(REPO / "tools" / "stale_scripts.py", register=False)
    packages, root = _lock()
    release = stale_scripts.reached(packages, list(root["dependencies"]))
    only = sorted(_module(name) for name in stale_scripts.locked(REPO / "uv.lock") - release)
    assert {"pytest", "ruff"} <= set(only) and SEED_WRITER not in only, only
    script = SEEDED.format(lib=str(REPO / "lib"), blocked=only)
    result = subprocess.run([sys.executable, "-I", "-c", script], capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr[-2000:]
    assert re.fullmatch(r"[0-9a-f]{64}", result.stdout.strip()), result.stdout


def test_the_add_on_s_group_is_no_default_group_and_dependabot_moves_it_on_its_own() -> None:
    """A sync with no group named takes the default groups ("all" makes every group one), so a group among them would be
    installed where no control VM is (just install names control itself, a release's install never); and Dependabot
    puts a package in the first group whose patterns match it, so control's stands before tooling's."""
    project = _pyproject()
    names = {re.match(r"[A-Za-z0-9_.-]+", pin).group(0).lower() for pin in project["dependency-groups"]["control"]}
    default = project["tool"]["uv"]["default-groups"]
    assert isinstance(default, list) and "control" not in default, default
    updates = yaml.safe_load((REPO / ".github" / "dependabot.yml").read_text())["updates"]
    groups = next(update for update in updates if update["package-ecosystem"] == "uv")["groups"]
    assert set(groups["control"]["patterns"]) == names
    assert list(groups).index("control") < list(groups).index("tooling")


# Where a test puts a descriptor at a number of its own choosing, or closes one, by file and function, with why.
# Anywhere else, the number may be one a pytest worker holds for another test (a pipe, a job's lock): os.dup2 and a
# close of that number close it under its owner, and a job's lock runs/job.py's _HELD still names is fstat'd at every
# later spawn (children._refuse_locks), which then fails "Bad file descriptor" (cards A65, A66). harness.placed copies
# descriptors to free numbers instead.
BY_HAND = {
    "test_aw_children.py::test_a_lock_on_a_standard_stream_the_child_would_inherit_is_refused_and_nothing_starts": (
        "standard output or error, the worker's own: saved first and put back"
    ),
}
# The calls that take a number over, closing it then or later, by owner (None: a bare name) and name, each with the
# place its number is given: a position, or a keyword.
TAKES_OVER = {
    (("os", None), "close"): (0, None),
    (("os", None), "closerange"): (0, None),
    (("socket", None), "socket"): (3, "fileno"),
    (("os", None), "fdopen"): (0, None),
    (("io", None), "open"): (0, None),
}


def _by_hand(source: str) -> list[tuple[str, int, str]]:
    """Each place source puts a descriptor at a number (os.dup2), closes a range of numbers (os.closerange), or closes
    or wraps a number worked out or written down (os.close, socket.socket's fileno, os.fdopen, open), by the
    module-level function or class it is in and its line: a number is chosen where it is an integer written down, a
    sum or difference with one, or a name bound in that function or the module to one, or a loop over them."""
    tree = ast.parse(source)
    module = _bindings([each for each in tree.body if isinstance(each, (ast.Assign, ast.AnnAssign, ast.For))])
    found = []
    for top in tree.body:
        where = top.name if isinstance(top, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) else "<module>"
        bound = {**module}
        for name, values in _bindings(list(ast.walk(top))).items():
            bound[name] = [*bound.get(name, []), *values]
        for node in ast.walk(top):
            if isinstance(node, ast.Call):
                kind = _takes_over(node, bound)
                if kind:
                    found.append((where, node.lineno, kind))
    return found


def _bindings(nodes: list[ast.AST]) -> dict[str, list[ast.expr]]:
    """Each name the statements among nodes bind, with the values it is bound to: an assignment's, or each a loop
    takes from a tuple or list written out or a range."""
    bound: dict[str, list[ast.expr]] = {}
    for node in nodes:
        if isinstance(node, ast.Assign):
            pairs = [(target, node.value) for target in node.targets]
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            pairs = [(node.target, node.value)]
        elif isinstance(node, ast.For):
            over = node.iter
            if isinstance(over, (ast.Tuple, ast.List)):
                values = list(over.elts)
            elif isinstance(over, ast.Call) and _callee(over) == "range":
                values = list(over.args)
            else:
                values = []
            pairs = [(node.target, value) for value in values]
        else:
            continue
        for target, value in pairs:
            if isinstance(target, ast.Name):
                bound.setdefault(target.id, []).append(value)
    return bound


def _chosen(node: ast.expr, bound: dict[str, list[ast.expr]], seen: frozenset[str] = frozenset()) -> bool:
    if isinstance(node, ast.Constant):
        return type(node.value) is int
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub)):
        return any(_chosen(side, bound, seen) for side in (node.left, node.right))
    if isinstance(node, ast.Name) and node.id not in seen:
        return any(_chosen(value, bound, seen | {node.id}) for value in bound.get(node.id, []))
    return False


def _takes_over(node: ast.Call, bound: dict[str, list[ast.expr]]) -> str | None:
    name = _callee(node)
    if name == "dup2":
        return "dup2"
    function = node.func
    owner = function.value.id if isinstance(function, ast.Attribute) and isinstance(function.value, ast.Name) else None
    if isinstance(function, ast.Attribute) and owner is None:
        return None
    for (owners, called), (place, keyword) in TAKES_OVER.items():
        if called != name or owner not in owners:
            continue
        if name == "closerange":
            return name
        given = [each.value for each in node.keywords if keyword is not None and each.arg == keyword]
        if len(node.args) > place:
            given.append(node.args[place])
        if any(_chosen(each, bound) for each in given):
            return name
    return None


def test_no_test_puts_a_descriptor_at_a_number_of_its_own_choosing() -> None:
    found = {
        f"{path.name}::{where}"
        for path, text in repo_texts("tests/*.py", untracked=True)
        for where, _, _ in _by_hand(text)
    }
    assert found == set(BY_HAND), "copy descriptors with harness.placed, never onto a number a pytest worker may hold"
    assert all(reason.strip() for reason in BY_HAND.values())


@pytest.mark.parametrize(
    ("source", "found"),
    [
        ("def test_a():\n    os.dup2(made, 240)", [("test_a", 2, "dup2")]),
        ("class T:\n    def test_a(self):\n        dup2(made, first + 2)", [("T", 3, "dup2")]),
        ("def test_a():\n    os.close(HIGH + 2)", [("test_a", 2, "close")]),
        ("os.close(240)", [("<module>", 1, "close")]),
        ("def test_a():\n    os.close(made)\n    fcntl.fcntl(made, fcntl.F_DUPFD, 240)", []),
        ("def test_a():\n    os.closerange(first, first + 3)", [("test_a", 2, "closerange")]),
        (
            "def test_a():\n    first = max(handles) + 10\n    for each in (first, first + 2):\n        os.close(each)",
            [("test_a", 4, "close")],
        ),
        ("HIGH = 240\ndef test_a():\n    os.close(HIGH)", [("test_a", 3, "close")]),
        ("def test_a():\n    for fd in range(3, 10):\n        close(fd)", [("test_a", 3, "close")]),
        ("def test_a():\n    socket.socket(fileno=first + 2)", [("test_a", 2, "socket")]),
        (
            "def test_a():\n    first: int = 9\n    socket.socket(socket.AF_UNIX, socket.SOCK_STREAM, 0, first)",
            [("test_a", 3, "socket")],
        ),
        ("def test_a():\n    os.fdopen(240)", [("test_a", 2, "fdopen")]),
        ("def test_a():\n    with open(7, 'rb') as stream:\n        pass", [("test_a", 2, "open")]),
        ("def test_a():\n    io.open(HIGH + 1)", [("test_a", 2, "open")]),
        (
            "def test_a():\n    made = os.open(path, 0)\n    ws.close(1000)\n    self.close(1)\n    os.close(made)\n"
            "    open(tmp_path / 'x')\n    open('a' + name)\n    open(f'{n}' + 'b')\n    socket.socket(fileno=made)\n"
            "    os.open(240, 0)\n    a.b.close(3)",
            [],
        ),
    ],
)
def test_the_scan_sees_each_descriptor_put_at_a_number_by_hand(source, found) -> None:
    assert _by_hand(source) == found
