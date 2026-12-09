"""The helper's own files: programs for a machine, sent there by guest/bundle.py on standard input and run by the
machine's own python3, never imported by the engine (docs/architecture/engine.md §16.10).

Each is held to Python 3.10 and to the standard library, and none imports claude_vm, which is not on a machine:
tests/unit/test_aw_guest_helper.py runs the script on a Python 3.10 and parses each file with its own parser, and it and
tests/unit/test_claude_vm.py hold the rest. ruff's rules that would write past 3.10 (UP017's datetime.UTC, B905's
zip(strict=)) are kept off this folder in pyproject.toml. main.py is the dispatcher; clones.py is the verb clones, the
checkouts of a machine's projects folder, which layer 2's clones step sends; export.py is the verb export, a save's
list of a machine's Claude Code sessions, which guest/export.py sends; marker.py is the verbs marker-read,
marker-write and marker-remove, a machine's adoption marker, which guest/marker.py sends; keylines.py is the verbs
keylines-connection, keylines-files, keylines-list and keylines-remove, an account's key lines, which guest/keylines.py
sends; signin.py is the verbs signin-start, signin-complete and signin-end, Claude Code's sign-in kept waiting on a
machine, which guest/signin/keeper.py sends (the add-on's). The probe's three sources move here from
playbooks/module_utils/ at the cutover (card K28); until then guest/bundle.py's sources() reads them there.
"""
