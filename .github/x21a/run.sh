#!/bin/bash
# X21a: cases.py once with each git of this system, with no network, its output in <out>.
#   run.sh <aw tree> <python 3.13+> <a new folder> <out>
# Linux: a network namespace of its own (sudo, then this account again). macOS: sandbox-exec, every IP address denied.
set -u
tree=$1 python=$2 work=$3 out=$4
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$work" "$out"
offline() {
  if [ "$(uname)" = Darwin ]; then
    sandbox-exec -p '(version 1)(allow default)(deny network-outbound (remote ip "*:*"))' "$@"
  else
    sudo unshare -n setpriv --reuid "$(id -u)" --regid "$(id -g)" --init-groups env HOME="$HOME" "$@"
  fi
}
failed=0
for bin in /usr/bin /opt/homebrew/bin; do
  [ -x "$bin/git" ] || continue
  name=$(uname)-${bin//\//-}
  # The built check finds git and ssh-keygen on PATH: this one first.
  offline env PATH="$bin:/usr/bin:/bin" "$python" -I "$here/cases.py" "$work/$name" "$bin/git" /usr/bin/ssh-keygen \
    "$python" "$tree" > "$out/$name.jsonl" 2> "$out/$name.err"
  status=$?
  echo "$bin/git: exit $status, $(tail -1 "$out/$name.jsonl")"
  tail -5 "$out/$name.err"
  [ $status = 0 ] || failed=1
done
exit $failed
