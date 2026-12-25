"""The helper's dispatcher, `helper <verb> [words]`, run on a machine by its own python3 from the script that
guest/bundle.py makes (docs/architecture/engine/10-guest.md §16.10).

A program for the machine, not a module the engine imports: Python 3.10 and the standard library alone, never
claude_vm, which is not there. Before it calls main, the script defines each source it packs in memory under the name
it is imported by, so a verb's module is taken from sys.modules, never from the machine's own path.

- probe: the status probe (status_probe.py), unchanged, given what it is asked for: one JSON
  document a line on standard output, every program it runs one of its fixed list of reads. In the installed program,
  given words, it is the held probe (held.py): its words the account and the projects folder, what it is asked held.
- clones: the checkouts of the projects folder cloned where missing and pulled where asked, GitHub's host keys in
  known_hosts (clones.py), run as the machine's account: one JSON document.
- export: what of the account's Claude Code sessions a save reads, its transcripts' summaries and its auto memory
  folders (export.py), run as the machine's account: one JSON document.
- present: layer 1's states, read as root for guest/desired.py's table (present.py): one JSON document.
- marker-read, marker-write, marker-remove: the adoption marker read as the machine's account, written from standard
  input and removed as root (marker.py): one JSON line, and the verb's own exit status.
- marker-look, marker-swap, marker-drop: the add-on's, root's token of the marker, and its compare-and-write from
  standard input and compare-and-remove, each as root under the folder's lock (marker.py): one JSON line, and the verb's
  own exit status.
- run-hold: the add-on's run lock on the machine, taken as root and held while lines come within each lease
  (runlock.py): one JSON line an event, and the verb's own exit status.
- account-make, account-keys, account-end, account-drop: the automation account aw-auto of an adopted machine, as root:
  made with its rule and its keys, its keys made exact, its sessions of other keys ended, and removed whole
  (account.py, the add-on's): one JSON line, and the verb's own exit status.
- bootstrap-make: control --on's bootstrap account aw-bootstrap made as account-make makes aw-auto (account.py, card
  L20g): one JSON line, and the verb's own exit status.
- sessions-end: the caller's own account's sessions of one key ended as account-end ends aw-auto's, as root
  (account.py, card L96): one JSON line, and the verb's own exit status.
- reader-make: a VM's read job's account aw-reader made as account-make makes aw-auto, its rule the held probe's alone
  and its one key line the probe key's (account.py, card L93): one JSON line, and the verb's own exit status.
- reader-drop: aw-reader removed whole as account-drop removes aw-auto (account.py, card L93): one JSON line, and the
  verb's own exit status.
- base-read: what layer 1's raw base check reads of the machine, its os-release's family, uname's machine and its
  userland's bits, as the account (marker.py): one JSON line.
- keylines-connection, keylines-files, keylines-list, keylines-remove, keylines-add, keylines-only: the account's
  connection, as the account; the files sshd reads its keys from for it, asked of sshd -T as root; each key line of
  them by its fingerprint; some keys' lines taken out; one key's line put on; and every key's line but one's taken out,
  where a line of that one stands, as the account (keylines.py): one JSON line.
- signin-start, signin-complete, signin-end, signin-watch: Claude Code's sign-in kept waiting on the machine, in a
  transient unit as root or on a pipe as its account (signin.py), the add-on's: one JSON document, and the verb's own
  exit status.
- claude_sessions_info, claude_sessions_copy, git_checkouts_info, claude_config_info, claude_config_carry,
  git_sync_info, git_sync_apply: the helper's module by that name, its own main given what it is
  asked as its parameters (basic.py): one JSON document, as Ansible would have returned.

The script packs the sources of the verb it carries alone (guest/bundle.py's sources), so a verb's module is defined
only in the script made for it.

A verb that is not one of these, words a verb does not take, or what it is asked not being what it reads, is one line
on standard error and exit status 2, with nothing run.
"""

from __future__ import annotations

import json
import sys

# Each verb, by the module the script defines for it, whose main(asked) runs it.
MODULES = (
    "claude_sessions_info",
    "claude_sessions_copy",
    "git_checkouts_info",
    "claude_config_info",
    "claude_config_carry",
    "git_sync_info",
    "git_sync_apply",
)
VERBS = {"probe": "ansible.module_utils.status_probe", "clones": "clones", "export": "export", "present": "present"}
VERBS.update({name: name for name in MODULES})
STEPS = {
    "marker-read": ("marker", "read"),
    "marker-write": ("marker", "write"),
    "marker-remove": ("marker", "remove"),
    "marker-look": ("marker", "look"),
    "marker-swap": ("marker", "swap"),
    "marker-drop": ("marker", "drop"),
    "base-read": ("marker", "base"),
    "keylines-connection": ("keylines", "connection"),
    "keylines-files": ("keylines", "files"),
    "keylines-list": ("keylines", "list"),
    "keylines-remove": ("keylines", "remove"),
    "keylines-add": ("keylines", "add"),
    "keylines-only": ("keylines", "only"),
    "signin-start": ("signin", "start"),
    "signin-complete": ("signin", "complete"),
    "signin-end": ("signin", "end"),
    "signin-watch": ("signin", "watch"),
    "run-hold": ("runlock", "hold"),
    "account-make": ("account", "make"),
    "account-keys": ("account", "keys"),
    "account-end": ("account", "end"),
    "account-drop": ("account", "drop"),
    "bootstrap-make": ("account", "bootstrap"),
    "sessions-end": ("account", "sessions"),
    "reader-make": ("account", "reader"),
    "reader-drop": ("account", "reader-drop"),
}
VERBS.update({verb: module for verb, (module, _) in STEPS.items()})
BASIC = "ansible.module_utils.basic"
PROBE = "probe"
HELD = "held"
# The exit status of a verb not run: it, its words or what it was asked are not what it takes.
REFUSED = 2


def _refused(text: str) -> int:
    """One line on standard error, the verb not run."""
    sys.stderr.write(f"helper: {text}\n")
    sys.stderr.flush()
    return REFUSED


def main(entry: object, asked: object, installed: bool = False) -> int:
    """The verb entry names, its words after it, run with asked: its exit status; in the installed program, the probe
    given words held (held.py)."""
    if not isinstance(entry, list) or not entry or not all(isinstance(word, str) for word in entry):
        return _refused("no verb given")
    verb, words = entry[0], entry[1:]
    if installed and verb == PROBE and words:
        return sys.modules[HELD].main(words, asked)
    if verb not in VERBS:
        return _refused(f"no verb {json.dumps(verb)}: the verbs are {', '.join(sorted(VERBS))}")
    if words:
        return _refused(f"{verb} takes no words")
    if not isinstance(asked, dict):
        return _refused(f"{verb} is asked for a JSON object")
    if VERBS[verb] not in sys.modules:
        return _refused(f"{verb} is not carried by this script")
    if verb in STEPS:
        module, step = STEPS[verb]
        return sys.modules[module].main(step, asked)
    if verb in MODULES:
        sys.modules[BASIC].run(sys.modules[verb].main, asked)
    else:
        sys.modules[VERBS[verb]].main(asked)
    return 0
