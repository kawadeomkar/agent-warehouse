#!/bin/bash
# X25's macOS half: the trial's steps as the person, never as root: cases.sh <conf.sh> prep|verbs|mark|stop|table.
#   prep   the person's computer, built from nothing in the trial's folder X: a home and a fleet folder, their SSH key,
#          an ssh that names the home's configuration (OpenSSH reads the account's own otherwise), stand-ins for a
#          desktop's browser, clipboard, editor and Claude Code, `security` and `secret-tool` refusing (no keychain is
#          ever touched: the vault key is the engine's default, a file), a spy of each program a verb may start, the
#          machine's stand-ins (for root.sh to put in its home), the host's pveum and pvesh, the fake Proxmox, and
#          the system play swapped (x25swap.py).
#   verbs  every verb, in the order a person uses them (the Linux half's labels).
#   mark   the mark's cases (the Linux half's h, k and p).
#   stop   the fake ended by its pid, the engine's shared ssh connections by their sockets, the swap taken out.
#   table  every case's verdict line, then each case's output, error and needs, scrubbed, between markers.
# Every aw is typed as a person types it, with an environment built from nothing (penv), within a limit (drive25.py).
set -u
. "$1"
part=$2
mkdir -p "$X/out" "$X/priv/desk"

scrub() { "$PY" -I "$HERE/scrub.py" "$X/priv/words"; }
penv() {
  env -i HOME="${H25:-$X/home}" AGENT_WAREHOUSE_HOME="${F25:-$X/fleet}" USER="$ME" LOGNAME="$ME" LANG="$LANG25" \
    TERM=xterm-256color SHELL="$SHELL25" ${TMP25:+TMPDIR=$TMP25} ${VENV:+VIRTUAL_ENV=$VENV} ${XDG25:+XDG_DATA_HOME=$XDG25} \
    ${EDITOR25:+EDITOR=$EDITOR25} ${PLAY25:+X25_PLAY=$PLAY25} PATH="$X/spy:$X/bin:$CALLER_PATH" "$@"
}
# go <label> <plan or -> <seconds> <words...>: one run, as drive25.py makes it; its streams scrubbed in out/, what it
# started and asked of a vendor in out/<label>.needs, and its verdict line in out/runs.txt and here.
go() {
  local label=$1 plan=$2 limit=$3 rc t0 first
  shift 3
  t0=$(date +%s)
  echo "$label" > "$X/label"
  first=$(wc -l < "$X/sink.log" 2> /dev/null || echo 0)
  rm -f "$X/priv/$label.o" "$X/priv/$label.o.err"
  penv "$PY" -I "$HERE/drive25.py" "$X/priv/$label.o" "$plan" "$limit" "$@" 2> "$X/priv/$label.d"
  rc=$?
  echo none > "$X/label"
  touch "$X/priv/$label.o" "$X/priv/$label.o.err"
  scrub < "$X/priv/$label.o" > "$X/out/$label.out"
  cat "$X/priv/$label.o.err" "$X/priv/$label.d" | scrub > "$X/out/$label.err"
  "$PY" -I "$HERE/needs.py" "$X/spy.log" "$label" "$X/sink.log" "$first" > "$X/out/$label.needs"
  echo "== $label: $* | exit=$rc | $(($(date +%s) - t0)) s" | scrub | tee -a "$X/out/runs.txt"
  return $rc
}
run() { go "$1" - "$2" "${@:3}"; }
at() { go "$1" "$X/priv/$2.json" "$3" "${@:4}"; }
plan() { printf '%s\n' "$2" > "$X/priv/$1.json"; }
note() { printf '%s\n' "$*" | scrub | tee -a "$X/out/notes.txt"; }
f25() { penv "$PY" -I "$HERE/fleet25.py" "$KIT" "$TREE" "$X/fake" "$@"; }
pool() { f25 pools | "$PY" -I -c 'import json, sys; print([p.get("comment", "") for p in json.load(sys.stdin) if p["poolid"] == "aw-fleet"][0])'; }
# A second computer's home: the first one's ssh configuration with its own paths, and a key of its own unless told.
home_like() {
  local h=$1
  mkdir -p "$h/.ssh"
  chmod 700 "$h/.ssh"
  perl -pe "s#\Q$X/home/\E#$h/#g" "$X/home/.ssh/config" | grep -v Include > "$h/.ssh/config"
  cp "$X/home/.ssh/known_hosts" "$h/.ssh/" 2> /dev/null
  chmod 600 "$h/.ssh/config"
}

prep() {
  mkdir -p "$X/home/.ssh" "$X/bin" "$X/spy" "$X/fake" "$X/host" "$X/machine/bin" "$X/machine/lib" "$KIT"
  chmod 700 "$X/home" "$X/home/.ssh" "$X/priv"
  # The scrubber's words: this computer's names, never written in out/.
  {
    printf '%s <home>\n' "$MEHOME"
    printf '%s <host name>\n' "$(hostname)"
    printf '%s <host name>\n' "$(hostname -s)"
  } > "$X/priv/words"
  # The unit kit, a copy of the tree with one line changed: the fake Proxmox on 8006 where it would pick a port.
  (cd "$TREE" && tar --exclude .git --exclude .cache --exclude .logs --exclude .sessions --exclude .aw -cf - .) | (cd "$KIT" && tar -xf -)
  "$PY" -I - "$KIT/tests/molecule/fake_pve_api.py" << 'EOP'
import sys
path = sys.argv[1]
text = open(path).read()
old = 'HTTPServer(("0.0.0.0", PORT), Handler)'
assert old in text, "the fake's server line moved"
open(path, "w").write(text.replace(old, 'HTTPServer(("0.0.0.0", PORT or 8006), Handler)'))
print("kit: the fake on 8006")
EOP
  # The person's key, and an ssh that reads the home's configuration.
  ssh-keygen -q -t ed25519 -N '' -C x25 -f "$X/home/.ssh/id_ed25519"
  printf 'Host *\n    UserKnownHostsFile %s\n    IdentityFile %s\n    IdentitiesOnly yes\n' \
    "$X/home/.ssh/known_hosts" "$X/home/.ssh/id_ed25519" > "$X/home/.ssh/config"
  chmod 600 "$X/home/.ssh/config"
  cat > "$X/bin/ssh" << 'EOS'
#!/bin/sh
exec /usr/bin/ssh -F "$HOME/.ssh/config" "$@"
EOS
  # The desktop: an editor's command, a browser that goes where Claude's page redirects as claude.ai does, a
  # clipboard, Claude Code here (it keeps the entry `mcp add` gives it), and the two keyrings' commands refusing.
  for c in code zed zeditor; do
    cat > "$X/bin/$c" << EOS
#!/bin/sh
{ printf '%s' "\${0##*/}"; printf '\t%s' "\$@"; echo; } >> "$X/priv/desk/editor.log"
case "\$1" in --version) echo 1.99.0 ;; --list-extensions) echo ms-vscode-remote.remote-ssh ;; esac
EOS
  done
  for c in open xdg-open; do
    cat > "$X/bin/$c" << EOS
#!/bin/sh
echo "\${0##*/} \${1%%\?*}" >> "$X/priv/desk/pages.log"
"$PY" -I "$HERE/browser25.py" "\$1" >> "$X/priv/desk/browser.log" 2>&1 &
EOS
  done
  for c in pbcopy xclip wl-copy; do
    printf '#!/bin/sh\necho "${0##*/}" >> "%s/priv/desk/clipboards.log"\ncat > "%s/priv/desk/clipboard"\n' "$X" "$X" > "$X/bin/$c"
  done
  cat > "$X/bin/claude" << EOS
#!/bin/sh
# Claude Code on the person's computer, of test_aw_mcp_register.py's shape: it keeps the entry mcp add gives it.
D="$X/priv/desk"; E=\$D/entry
{ printf "cwd=%s\n" "\$(pwd -P)"; for arg in "\$@"; do printf "%s\n" "\$arg"; done; echo --end--; } >> "\$D/claude.args"
[ "\$1" != --version ] || { echo "2.1.333 (Claude Code)"; exit 0; }
[ "\$2" != add ] || { : > "\$E"; for arg in "\$@"; do printf "%s\n" "\$arg" >> "\$E"; done; echo "Added stdio MCP server"; }
case "\$2" in remove) rm -f "\$E" ;; get) [ -f "\$E" ] || exit 1 ;; esac
exit 0
EOS
  for c in security secret-tool; do
    printf '#!/bin/sh\necho "${0##*/} $1" >> "%s/priv/desk/keyring.log"\necho "${0##*/}: refused by X25'"'"'s stand-in: no keychain is touched" >&2\nexit 1\n' "$X" > "$X/bin/$c"
  done
  # The person's editor, for aw vault: it sets one line of the document and records where the document was.
  cat > "$X/bin/ed25" << EOS
#!/bin/sh
exec "$PY" -I "$HERE/editor25.py" "\$1" "$X/priv/desk/editor-vault.log"
EOS
  chmod 755 "$X"/bin/*
  # aw as the guide installs it: a link to the checkout's launcher, on PATH.
  ln -s "$TREE/aw" "$X/bin/aw"
  # The spy: each program of SPIED that is on the person's PATH gets a stand-in first on it, which logs its name
  # under the run's label and runs the next one of that name on PATH.
  : > "$X/spy.log"
  for name in $SPIED; do
    PATH="$X/bin:$CALLER_PATH" command -v "$name" > /dev/null 2>&1 || continue
    cat > "$X/spy/$name" << EOS
#!/bin/sh
printf '%s\t%s\n' "\$(cat "$X/label" 2> /dev/null)" "$name" >> "$X/spy.log"
rest=\${PATH#"$X/spy:"}
IFS=:
for d in \$rest; do
  if [ -x "\$d/$name" ] && [ ! -d "\$d/$name" ]; then unset IFS; exec "\$d/$name" "\$@"; fi
done
echo "$name: not found" >&2
exit 127
EOS
    chmod 755 "$X/spy/$name"
  done
  echo none > "$X/label"
  echo "spied: $(ls "$X/spy" | tr '\n' ' ')"
  echo "not on PATH: $(for n in $SPIED; do [ -e "$X/spy/$n" ] || printf '%s ' "$n"; done)"
  # The machine's stand-ins, for root.sh to put in its home: the unit kit's claude and gh sign-ins, its fake
  # tailscale, and npm listing Claude Code, as the Linux half's machines had them, run by the machine's own Python.
  cp "$KIT/tests/molecule/fake_claude.sh" "$KIT/tests/molecule/fake_gh.sh" "$KIT/tests/molecule/fake_tailscale.sh" \
    "$KIT/tests/molecule/fake_github_api.py" "$KIT/tests/unit/servers.py" "$X/machine/lib/"
  cp "$KIT/tests/unit/aw_signins.py" "$X/machine/lib/signins.py"
  "$PY" -I - "$KIT" "$MHOME/.x25/lib" "$MPY" "$X/machine/bin" << 'EOP'
import sys
from pathlib import Path
kit, folder, python, out = sys.argv[1:]
sys.path[:0] = [f"{kit}/tests/unit", f"{kit}/lib"]
import aw_signins
for name, text in aw_signins.programs(Path(folder), python).items():
    (Path(out) / name).write_text(text)
print("machine: " + " ".join(sorted(aw_signins.programs(Path(folder), python))))
EOP
  cp "$X/machine/lib/fake_tailscale.sh" "$X/machine/bin/tailscale"
  cat > "$X/machine/bin/npm" << 'EON'
#!/bin/sh
case "$1" in --version) echo 10.9.0 ;; ls) echo '{"dependencies":{"@anthropic-ai/claude-code":{"version":"2.1.333"}}}' ;; *) echo "npm stand-in: $*" >&2; exit 1 ;; esac
EON
  # GNU's timeout, which the engine's far end runs, and glibc's getent, by which configure and code read the user's
  # home: an Ubuntu machine has both and macOS neither (timeout25.py, getent25.py).
  if [ "$OS" = Darwin ]; then
    for c in timeout getent; do
      cp "$HERE/${c}25.py" "$X/machine/lib/"
      printf '#!/bin/sh\nexec "%s" -I "%s/.x25/lib/%s25.py" "$@"\n' "$MPY" "$MHOME" "$c" > "$X/machine/bin/$c"
    done
  fi
  chmod 755 "$X"/machine/bin/*
  # The host's commands for root: the unit kit's pveversion, hostname and id, and pveum and pvesh mirrored into the
  # fake's API (pveum25.py).
  "$PY" -I -c "import sys; sys.path.insert(0, '$KIT/tests/molecule'); import fake_pve_cli as f; from pathlib import Path; f.install(Path('$X/host/cli'))"
  for c in pveum pvesh; do
    printf '#!/bin/sh\nexec "%s" -I "%s/pveum25.py" "%s/host/cli" "%s" %s "$@"\n' "$PY" "$HERE" "$X" "$KIT" "$c" > "$X/host/cli/$c"
    chmod 755 "$X/host/cli/$c"
  done
  if [ "$OS" = Darwin ]; then
    printf '#!/bin/sh\nexec "%s" -I "%s/timeout25.py" "$@"\n' "$PY" "$HERE" > "$X/host/cli/timeout"
    chmod 755 "$X/host/cli/timeout"
  fi
  chmod -R a+rX "$X/host"
  # GitHub's API as the machine's listing reaches it (github_projects_api_url, on loopback, which the machine shares
  # with this computer here), with two repositories of octocat's in the machine's home (root.sh copies them there), so
  # that its account can clone them, until stop.
  for r in my-app my-lib; do
    mkdir -p "$X/machine/git/src/$r"
    (cd "$X/machine/git/src/$r" && git init -q -b main && echo "# $r" > README.md && git add . &&
      git -c user.name=x25 -c user.email=x25@example.invalid commit -qm init && git clone -q --bare . "$X/machine/git/$r.git")
  done
  "$PY" -I "$KIT/tests/molecule/fake_github_api.py" 8080 octocat "$MHOME/.x25/git" my-app my-lib > "$X/priv/github.out" 2>&1 &
  echo $! > "$X/priv/github.pid"
  # The fake Proxmox, until stop.
  "$PY" -I "$HERE/fake25.py" "$KIT" "$X/fake" > "$X/fake/out" 2>&1 &
  for _ in $(seq 60); do grep -q 'fake ready' "$X/fake/out" 2> /dev/null && break; sleep 1; done
  cat "$X/fake/out"
  # The system play swapped, in the virtualenv's own site-packages, for the trial alone.
  site=$("$PY" -I -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')
  cp "$HERE/x25swap.py" "$HERE/x25swap.pth" "$site/" && echo "$site" > "$X/priv/site" && echo "swap: in"
}

# ---------------------------------------------------------------------------------------------------- verbs ---------

first_init() {
  plan init '[["Proxmox host address: ", ["203.0.113.2\r"], false], ["API token ID: ", ["\r"], false],
 ["Trust it?", ["y", "\r"], true], ["Set it up now?", ["y", "\r"], true], ["GitHub username: ", ["octocat\r"], false],
 ["the VM'"'"'s device deleted when the VM is", ["\r"], true], ["Use pve?", ["\r"], true], ["Use local-lvm?", ["\r"], true],
 ["Use vmbr0?", ["\r"], true]]'
  at a1-init init 300 aw init
  cat "$X/host/cli/mirror.log" 2> /dev/null
  f25 built && note "template's record planted"
  run a2-check 120 aw init --check
  run a3-init-again 120 aw init --no-prompt
}

settings_first() {
  for kv in "vm_user $MUSER" "claude_code_install_method npm" "github_projects_api_url http://127.0.0.1:8080" \
    "dev_tools_install_docker false" "dev_tools_install_gh false" "dev_tools_install_node false" \
    "dev_tools_install_uv false" "vm_cores 4"; do
    set -- $kv
    run "b1-set-$1" 60 aw settings "$1" --value "$2"
  done
}

machine_planted() {
  local id
  id=$(f25 nextid)
  f25 machine "$id" 203.0.113.10 - && note "VMID $id placed at the machine's address"
}

verbs() {
  first_init
  settings_first
  run b2-changed 60 aw settings --changed
  run b2-one 60 aw settings vm_cores
  run b2-json 60 aw settings --changed --json
  run b2-bad 60 aw settings vm_cores --value many
  run b2-reset 60 aw settings vm_cores --reset
  run b3-list 60 aw vault --list
  printf 'x25-console-password' > "$X/priv/pw"
  chmod 600 "$X/priv/pw"
  run b3-put 60 aw vault vm_password --file "$X/priv/pw"
  # deploy at a terminal: made, its system play the trial's (x25swap.py), signed in through the desk's stand-ins
  # (Claude's code, where the browser cannot come back, skipped by Enter), opened in the editor's.
  machine_planted
  plan code '[["Code:", ["\r"], false]]'
  PLAY25=$HERE/play25.yml at c2-deploy code 1500 aw deploy one
  run d1-status 300 aw status
  run d2-json 300 aw status --json
  run d3-ssh 60 ssh one 'uname -s; id -un; pwd'
  run d4-login 120 aw login
  run d5-code 300 aw code one
  run d6-logs 60 aw logs
  job=$(penv aw logs 2> /dev/null | grep -oE '[0-9a-f]{16}' | head -1)
  run d6-log1 60 aw logs "$job"
  run d6-save 60 aw logs "$job" --save
  run d7-host 60 aw host
  run d7-hostj 60 aw host --json --for one
  run e1-mcp 120 aw mcp --any-branch
  run e2-read 120 "$PY" -I "$HERE/mcp25.py" "$X/priv/desk/entry" "$X/home" "$X/priv/mcp.err" status
  run e3-read 120 "$PY" -I "$HERE/mcp25.py" "$X/priv/desk/entry" "$X/home" "$X/priv/mcp.err" settings '{"name":"vm_cores"}'
  run e4-show 60 aw mcp --show --any-branch
  # vault: a secret typed hidden at a terminal, the whole document in the person's editor, the key rotated.
  plan put "[[\"typed hidden, then Enter\", [\"tskey-""auth-kX25AAAA-BBBBCCCCDDDDEEEE\\r\"], false]]"
  at m1-put put 120 aw vault tailscale_auth_key
  note "m1: the typed secret in the terminal's bytes: $(grep -c kX25AAAA "$X/priv/m1-put.o.raw" 2> /dev/null)"
  plan none '[]'
  EDITOR25=ed25 at m2-edit none 120 aw vault
  run m3-list 60 aw vault --list
  run m4-rotate 120 aw vault --rotate
  run m5-remove 60 aw vault tailscale_auth_key --remove
  # login at a terminal: Claude's code skipped by Enter; GitHub's device flow through the desk's opener and clipboard.
  at g1-login code 600 aw login one
  at g2-github none 600 aw login one --only github
  # destroy: no terminal and no --confirm, then no, then yes.
  run n0-noterm 120 aw destroy one
  plan no '[["to continue:", ["no\r"], false]]'
  at n1-no no 300 aw destroy one
  plan yes '[["to continue:", ["yes\r"], false]]'
  at n2-destroy yes 600 aw destroy one
  f25 dump | scrub
  run p0-mcp 60 aw mcp --remove
}

# ----------------------------------------------------------------------------------------------------- mark ----------

mark() {
  first_init
  settings_first
  machine_planted
  run c1-prov 900 aw deploy one --only provision
  run c1-alias 300 aw deploy --only ssh-config
  local M note_mark ctl
  M=$(pool)
  printf '%s\n' "$M" > "$X/priv/mark"
  note "mark now: $M"
  note "## the token: read, and its write of the comment"
  penv "$PY" -I "$HERE/token25.py" "$KIT" "$TREE" 2>&1 | tail -4 | tee "$X/out/h1-token.out"
  [ "$(pool)" = "$M" ] && note "comment unchanged"
  mark_by_root() {
    penv ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new root@203.0.113.2 "pveum pool modify aw-fleet --comment '$1'"
    note "root's write over SSH: exit $?"
  }
  note "## a note beside the mark"
  note_mark="Jo looks after this pool, ask first. $M kept until spring"
  mark_by_root "$note_mark"
  [ "$(pool)" = "$note_mark" ] && note "note and mark as written"
  run h2-note 900 aw deploy one --only provision
  run h2-init 120 aw init --no-prompt
  [ "$(pool)" = "$note_mark" ] && note "the note kept byte for byte"
  note "## a controller's mark"
  ctl="agent-warehouse fleet=$(printf '%s' "$M" | grep -oE '[0-9a-f]{8}-[0-9a-f-]{27}' | head -1) controller=11111111-2222-4333-8444-555555555555"
  mark_by_root "$ctl"
  run h3-ctl 300 aw deploy one --only provision
  run h3-status 300 aw status
  run h3-destroy 120 aw destroy one --confirm one
  run h3-login 120 aw login one
  run h3-code 300 aw code one
  run h3-init 120 aw init --check
  note "## no mark"
  mark_by_root ""
  run h4-none 300 aw deploy one --only provision
  note "## the mark put back"
  mark_by_root "$M"
  [ "$(pool)" = "$M" ] && note "the mark as before"
  run h5-back 900 aw deploy one --only provision
  # A second computer of the same fleet: its own home, a copy of the fleet's folder and its vault key, no state of
  # the first's, a key of its own; then the first computer's key, then its host keys.
  note "## the same fleet, a second computer"
  home_like "$X/home2"
  ssh-keygen -q -t ed25519 -N '' -C other -f "$X/home2/.ssh/id_ed25519"
  mkdir -p "$X/fleet2"
  (cd "$X/fleet" && tar -cf - --exclude ./state .) | (cd "$X/fleet2" && tar -xf -)
  H25=$X/home2 F25=$X/fleet2 run k1-host 60 aw host
  H25=$X/home2 F25=$X/fleet2 run k1-status 300 aw status
  H25=$X/home2 F25=$X/fleet2 run k1-prov 300 aw deploy one --only provision
  cp "$X/home/.ssh/id_ed25519" "$X/home/.ssh/id_ed25519.pub" "$X/home2/.ssh/"
  H25=$X/home2 F25=$X/fleet2 run k2-prov 300 aw deploy one --only provision
  H25=$X/home2 F25=$X/fleet2 run k2-status 300 aw status
  cp "$X/home/.ssh/agent-warehouse.known_hosts" "$X/home2/.ssh/" 2> /dev/null || note "no agent-warehouse.known_hosts to copy"
  H25=$X/home2 F25=$X/fleet2 run k3-prov 900 aw deploy one --only provision
  H25=$X/home2 F25=$X/fleet2 run k3-login 300 aw login one
  H25=$X/home2 F25=$X/fleet2 run k3-code 300 aw code one
  note "## another fleet's ID in a copy of the folder"
  rm -rf "$X/fleet3"
  cp -R "$X/fleet2" "$X/fleet3"
  rm -rf "$X/fleet3/state"
  perl -pi -e 's/[0-9a-f]{8}-[0-9a-f-]{27}/22222222-3333-4444-8555-666666666666/' "$X/fleet3/fleet/fleet.json"
  H25=$X/home2 F25=$X/fleet3 run k4-deploy 300 aw deploy one --only provision
  H25=$X/home2 F25=$X/fleet3 run k4-destroy 120 aw destroy one --confirm one
  H25=$X/home2 F25=$X/fleet3 run k4-login 120 aw login one
  H25=$X/home2 F25=$X/fleet3 run k4-init 120 aw init --check
  H25=$X/home2 F25=$X/fleet3 run k4-status 300 aw status
  # A new person's own init at the host: Enter at the take-over question, another pool, and taking the fleet over.
  note "## a new person's init: Enter"
  local q="Take the fleet over, or use another pool?"
  home_like "$X/home4"
  cp "$X/home/.ssh/id_ed25519" "$X/home/.ssh/id_ed25519.pub" "$X/home4/.ssh/"
  "$PY" -I - "$X/priv" "$q" << 'EOP'
import json, sys
folder, q = sys.argv[1:]
p = json.load(open(f"{folder}/init.json"))
json.dump([[q, ["\r"], True]] + p, open(f"{folder}/init-enter.json", "w"))
json.dump([[q, ["t", "\r"], True]] + p, open(f"{folder}/init-take.json", "w"))
other = [[q, ["u", "\r"], True], ["The pool for this fleet", ["aw-other\r"], False],
         ["Enter takes agent-warehouse@pve!aw-", ["\r"], False]] + p
json.dump(other, open(f"{folder}/init-other.json", "w"))
EOP
  H25=$X/home4 F25=$X/fleet4 at p1-enter init-enter 300 aw init
  [ -d "$X/fleet4" ] && note "fleet4 written: $(ls "$X/fleet4" | tr '\n' ' ')" || note "fleet4: nothing written"
  note "## a new person's init: another pool"
  rm -rf "$X/fleet4"
  H25=$X/home4 F25=$X/fleet4 at k6-other init-other 300 aw init
  f25 pools | scrub
  H25=$X/home4 F25=$X/fleet4 run k6-status 300 aw status
  note "## a new person's init: the fleet taken over"
  home_like "$X/home5"
  cp "$X/home/.ssh/id_ed25519" "$X/home/.ssh/id_ed25519.pub" "$X/home5/.ssh/"
  H25=$X/home5 F25=$X/fleet5 at p2-take init-take 300 aw init
  run p3-old 300 aw status
  f25 dump | scrub
}

# ------------------------------------------------------------------------------------------------ stop, table ---------

stop() {
  local pid sock
  # The engine's shared ssh connections, each asked to end by its own socket.
  for sock in $(find "$X" -type s 2> /dev/null); do
    /usr/bin/ssh -o ControlPath="$sock" -O exit x25 > /dev/null 2>&1 && echo "stop: a shared connection ended"
  done
  [ -s "$X/priv/github.pid" ] && kill "$(cat "$X/priv/github.pid")" 2> /dev/null && echo "stop: GitHub's stand-in ended"
  pid=$("$PY" -I -c 'import json, sys; print(json.load(open(sys.argv[1]))["pid"])' "$X/fake/fake.json" 2> /dev/null)
  if [ -n "$pid" ]; then
    kill -TERM "$pid" 2> /dev/null
    for _ in $(seq 20); do kill -0 "$pid" 2> /dev/null || break; sleep 1; done
    tail -3 "$X/fake/out" | cut -c1-600
  fi
  f25 calls 0 2> /dev/null | sort | uniq -c | sort -rn | scrub > "$X/out/z-api-calls.out"
  [ -s "$X/priv/site" ] && rm -f "$(cat "$X/priv/site")/x25swap.py" "$(cat "$X/priv/site")/x25swap.pth" && echo "swap: out"
  return 0
}

table() {
  local label
  echo "=== X25 VERSIONS BEGIN ==="
  {
    uname -srm
    [ "$OS" = Darwin ] && sw_vers
    /usr/bin/ssh -V 2>&1
    /bin/bash --version | head -1
    "$PY" -I -c 'import platform; print("Python", platform.python_version())'
    "$PY" -I -c 'import importlib.metadata as m
for n in ("ansible-core", "pyrage", "mcp", "cryptography"):
    try: print(n, m.version(n))
    except Exception: print(n, "not installed")'
    git -C "$TREE" rev-parse --short=8 HEAD 2> /dev/null
    echo "machine python: $MPY ($("$MPY" --version 2>&1))"
  } | scrub
  echo "=== X25 VERSIONS END ==="
  echo "=== X25 RUNS BEGIN ==="
  cat "$X/out/runs.txt" 2> /dev/null
  echo "=== X25 RUNS END ==="
  echo "=== X25 NOTES BEGIN ==="
  cat "$X/out/notes.txt" "$X/out/h1-token.out" 2> /dev/null
  echo "=== X25 NOTES END ==="
  for label in $(sed -n 's/^== \([^:]*\):.*/\1/p' "$X/out/runs.txt" 2> /dev/null | awk '!seen[$0]++'); do
    echo "=== X25 CASE $label BEGIN ==="
    cat "$X/out/$label.needs" 2> /dev/null
    echo "--- out (last 60 lines, each line once)"
    awk '!seen[$0]++' "$X/out/$label.out" 2> /dev/null | tail -n 60 | cut -c1-300
    echo "--- err (last 25 lines)"
    tail -n 25 "$X/out/$label.err" 2> /dev/null | cut -c1-400
    echo "=== X25 CASE $label END ==="
  done
  echo "=== X25 DESK BEGIN ==="
  for f in pages.log clipboards.log editor.log editor-vault.log keyring.log browser.log; do
    [ -s "$X/priv/desk/$f" ] && { echo "--- $f"; tail -n 20 "$X/priv/desk/$f" | cut -c1-300 | scrub; }
  done
  [ -s "$X/priv/desk/claude.args" ] && { echo "--- claude.args (first words of each call)"; awk '/^cwd=/{getline; print}' "$X/priv/desk/claude.args" | sort | uniq -c; }
  echo "=== X25 DESK END ==="
  echo "=== X25 TRIAL BEGIN ==="
  echo "--- the vendors' sink: $(wc -l < "$X/priv/root/sink.log" 2> /dev/null || echo '?') connections"
  tail -n 20 "$X/priv/root/sink.log" 2> /dev/null
  echo "--- the engine's calls of the fake"
  head -n 40 "$X/out/z-api-calls.out" 2> /dev/null
  echo "--- the fake's end"
  tail -n 5 "$X/fake/out" 2> /dev/null | cut -c1-600 | scrub
  for who in host machine; do
    echo "--- $who's sshd (its last 25 lines)"
    tail -n 25 "$X/priv/root/$who.log" 2> /dev/null | cut -c1-300 | scrub
  done
  echo "=== X25 TRIAL END ==="
}

case $part in
prep) prep ;;
verbs) verbs ;;
mark) mark ;;
stop) stop ;;
table) table ;;
*) echo "cases.sh: no part $part" >&2; exit 2 ;;
esac
exit 0
