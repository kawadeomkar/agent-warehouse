"""The helper's files: programs for a machine, sent by guest/bundle.py on standard input and run by its own python3,
never imported by the engine, each Python 3.10 and the standard library alone (docs/architecture/engine/10-guest.md
§16.10): main.py, the dispatcher; the verbs clones.py, export.py, present.py, marker.py, keylines.py and signin.py (the
add-on's), with marker_read.py and keylines_read.py, reading halves the probe carries too; the probe and what the
modules share, packed as ansible.module_utils; the seven modules aw code runs, against basic.py; vm_session.md.j2."""
