#!/bin/bash
# X69: v2.7.0's inventory against the same fake, made by its own just init with nobody there (--no-prompt), as a
# person's scripted first run makes it. The vault's password is a file of the experiment's own, named by
# ANSIBLE_VAULT_PASSWORD_FILE, which v2.7.0's init and every recipe honour where the checkout has no password file of its
# own (init then makes none: playbooks/init_settings.yml); the token is v2.7.0's default (ansible@pve!ansible), whose
# secret the fake was started with (a fake of low entropy in the shape pveum prints). The API's port is not one of
# init's options: set with just settings, as a person with a port of their own sets it, then init again.
set -u
. "$(dirname "$0")/env.sh"
port=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["port"])' "$work/fake/info.json")
fp=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["fingerprint"])' "$work/fake/info.json")
printf '%s\n' x69-fake-vault-password > "$work/v270-vault-pass"
printf '%s\n' 00000000-0000-0000-0000-000000000069 > "$work/v270-token-secret"
chmod 600 "$work/v270-vault-pass" "$work/v270-token-secret"
[ -d "$v270/.git" ] || { (cd "$v270" && git init -q && git add -A && git -c user.name=x69 -c user.email=x69@invalid commit -qm v2.7.0); }
init() {
  just_run init --no-prompt --address 127.0.0.1 --token-secret-file "$work/v270-token-secret" \
    --certificate "$fp" --storage local-lvm --bridge vmbr0 --tailscale off --github-user x69-test
}
echo "=== init 1"; init; echo "exit $?"
echo "=== port"; just_run settings proxmox_api_port --value "$port"; echo "exit $?"
echo "=== init 2"; init; echo "exit $?"
rm -f "$work/v270-token-secret"
