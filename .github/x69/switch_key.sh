#!/bin/bash
# X69: which key each program's store opens with. file: aw's key file (its default, vault_key_command empty) and
# v2.7.0's password file. command: on Linux, aw's vault_key_command names printkey and a copy of the key, and v2.7.0's
# ANSIBLE_VAULT_PASSWORD_FILE names v270-keycmd, an executable that prints the password; on macOS both read a keychain
# the workflow made, the default and first in the search list, with security find-generic-password -w. aw's command
# is written into client.yml by hand (aw settings vault_key_command --value is refused, and so is aw vault
# vault_key_command: X69's finding 1), and aw's key file is moved aside, so that nothing but the command can open its
# store. Prints the X69_V270_KEY to export for bench.py. No key and no password is printed.
set -eu
. "$(dirname "$0")/env.sh"
keyfile=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["key_file"])' "$work/fake/info.json")
client=$work/awhome/client.yml
written() { python3 -I -c 'import sys; p = sys.argv[1]; lines = [l for l in open(p) if not l.startswith("vault_key_command:")]; open(p, "w").writelines(lines + sys.argv[2:3])' "$client" "$@"; }
stored() { security find-generic-password -a x69 -s "$1" > /dev/null 2>&1 || security add-generic-password -a x69 -s "$1" -T /usr/bin/security -w "$(cat "$2")"; }
case $1 in
file)
  if [ -f "$work/aw-key-aside" ]; then mv "$work/aw-key-aside" "$keyfile"; fi
  written
  aw_run settings vault_key_command > "$work/out/switch-file.txt" 2>&1
  echo "X69_V270_KEY=$work/v270-vault-pass" ;;
command)
  if [ "$(uname)" = Darwin ]; then
    # Each item is added once and never updated: an update of one (-U) asks at a dialog that nobody answers on a
    # runner, which held the first run for its two hours. The job has one fleet, so neither item ever changes.
    stored x69-aw-vault-key "$keyfile"
    stored x69-v270-vault-pass "$work/v270-vault-pass"
    written 'vault_key_command: ["/usr/bin/security", "find-generic-password", "-w", "-a", "x69", "-s", "x69-aw-vault-key"]
'
    v270key=$proto/v270-keycmd-macos
  else
    install -m 600 "$keyfile" "$work/aw-key-copy"
    written "vault_key_command: [\"$proto/printkey\", \"$work/aw-key-copy\"]
"
    v270key=$proto/v270-keycmd
  fi
  aw_run settings vault_key_command > "$work/out/switch-command.txt" 2>&1
  mv "$keyfile" "$work/aw-key-aside"
  echo "X69_V270_KEY=$v270key" ;;
esac
