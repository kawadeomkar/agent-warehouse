#!/bin/bash
# X69: the modules pass. Puts x69hook.py and its .pth into both programs' virtualenvs (each checkout's own, from
# tools/env-run --data, and the job's own where aw runs on it), runs every case once for each program under each key
# (bench.py modules), and takes the hook out again, whatever happened.
set -u
here=$(cd "$(dirname "$0")" && pwd)
. "$here/env.sh"
venvs=
for d in "$(cd "$tree" && env PATH="${X69_PATH_AW:-$system}" tools/env-run --data)" "$(cd "$v270" && env -u VIRTUAL_ENV -u UV_PYTHON PATH="${X69_PATH_JUST:-$system}" tools/env-run --data)"; do
  [ -d "$d/venv" ] && venvs="$venvs $d/venv"
done
[ -n "${VIRTUAL_ENV:-}" ] && venvs="$venvs $VIRTUAL_ENV"
sites=$(for v in $venvs; do ls -d "$v"/lib/python3.*/site-packages; done)
undo() { for s in $sites; do rm -f "$s/x69hook.py" "$s/x69hook.pth"; done; }
trap undo EXIT
for s in $sites; do cp "$here/x69hook.py" "$here/x69hook.pth" "$s/"; done
rm -rf "$work/out/modules"
for key in file command; do
  export $(/bin/bash "$here/switch_key.sh" $key)
  python3 -I "$here/bench.py" modules 1 $key /dev/null
done
/bin/bash "$here/switch_key.sh" file > /dev/null
