"""The helper's files: programs for a machine, sent by guest/bundle.py on standard input and run by its own python3,
never imported by the engine, each Python 3.10 and the standard library alone (docs/architecture/engine/10-guest.md
§16.10): main.py, the dispatcher; the verbs clones.py, export.py, present.py, marker.py, keylines.py, signin.py,
runlock.py; marker_read.py, keylines_read.py (the probe's too), walk.py; the probe and what the modules share, packed as
ansible.module_utils; aw code's seven modules, against basic.py; vm_session.md.j2."""
