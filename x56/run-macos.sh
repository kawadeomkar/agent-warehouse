#!/bin/bash
# X56's macOS half, on a hosted macOS runner, from the top of the branch that holds nothing but the experiment:
#   bash x56/run-macos.sh
# agent-warehouse is fetched at main 155cedc9 from the repository this branch is pushed to, and only its lib/ is used,
# on the job's Python, with nothing installed. The stand-in VM is this runner's own sshd: macOS's (Remote Login, with
# PAM, started with launchctl as X37 started it) and one this account runs on port 2222 with PAM off (as X58 ran one),
# reached at the loopback address with throwaway keys made here. A throwaway account, x56p, is made with dscl for the
# case of a last session's logout. Every finding is printed into the job's log through scrub.py; nothing is uploaded.
#
# Run on Linux (a container), it is a dry run of the same cases: no sshd of the system's, no second account, and
# X56_FAKE_T stands in for macOS's temporary directory; X56_AW_SRC names where agent-warehouse is fetched from and
# X56_HOME where the experiment works.
set -uo pipefail
TOP=$PWD
SHA=155cedc9c0cad177f22989b0262aa1758971c6f4
OTHER=x56p
OTHER_UID=5601

step() { echo; echo "::group::$*"; }
endstep() { echo "::endgroup::"; }
fail() { echo "X56-SETUP-FAILED: $*"; endstep; }

port_answers() { # <port>: whether something listens at the loopback address on it
  "$PY" -I -c 'import socket, sys; socket.create_connection(("127.0.0.1", int(sys.argv[1])), 2).close()' "$1" \
    2>/dev/null
}

wait_port() { # <port>
  i=0
  while [ "$i" -lt 50 ]; do
    port_answers "$1" && return 0
    sleep 0.2
    i=$((i + 1))
  done
  return 1
}

person() { # <port> <account> <command>: one sign-in of a person, with the person's throwaway key
  ssh -F /dev/null -i "$H/keys/person_key" -p "$1" -l "$2" -o BatchMode=yes -o IdentitiesOnly=yes \
    -o LogLevel=ERROR -o UserKnownHostsFile="$H/keys/known_hosts" -o StrictHostKeyChecking=accept-new \
    -o ControlPath=none 127.0.0.1 "$3" < /dev/null
}

fetch_aw() { # agent-warehouse at $SHA into $H/aw: one commit by its ID, else a clone and a checkout of it
  rm -rf "$H/aw"
  if git init -q "$H/aw" && git -C "$H/aw" fetch -q --depth 1 "$SRC" "$SHA" 2>/dev/null \
    && git -C "$H/aw" checkout -q FETCH_HEAD; then
    return 0
  fi
  rm -rf "$H/aw"
  git clone -q --filter=blob:none --no-checkout "$SRC" "$H/aw" && git -C "$H/aw" checkout -q "$SHA"
}

make_other() { # the throwaway account x56p: no desktop, no process but its own sessions; "" in OTHER where it fails
  if ! id "$OTHER" > /dev/null 2>&1; then
    # Its password is a throwaway, never printed: a record with none may be refused by PAM's account check.
    if ! { sudo -n dscl . -create "/Users/$OTHER" \
      && sudo -n dscl . -create "/Users/$OTHER" UserShell /bin/zsh \
      && sudo -n dscl . -create "/Users/$OTHER" RealName "X56 throwaway" \
      && sudo -n dscl . -create "/Users/$OTHER" UniqueID "$OTHER_UID" \
      && sudo -n dscl . -create "/Users/$OTHER" PrimaryGroupID 20 \
      && sudo -n dscl . -create "/Users/$OTHER" NFSHomeDirectory "/Users/$OTHER" \
      && sudo -n dscl . -passwd "/Users/$OTHER" "$(openssl rand -hex 24)"; }; then
      echo "x56p: dscl failed"
      OTHER=""
      return 0
    fi
  fi
  if ! { sudo -n mkdir -p "/Users/$OTHER/.ssh" "/Users/$OTHER/.x56" \
    && sudo -n cp "$H/keys/person_key.pub" "/Users/$OTHER/.ssh/authorized_keys" \
    && sudo -n cp "$H/keys/run_key" "/Users/$OTHER/.x56/run_key" \
    && sudo -n chown -R "$OTHER:staff" "/Users/$OTHER" \
    && sudo -n chmod 755 "/Users/$OTHER" \
    && sudo -n chmod 700 "/Users/$OTHER/.ssh" "/Users/$OTHER/.x56" \
    && sudo -n chmod 600 "/Users/$OTHER/.ssh/authorized_keys" "/Users/$OTHER/.x56/run_key"; }; then
    echo "x56p: its home could not be made"
    OTHER=""
    return 0
  fi
  if dscl . -read /Groups/com.apple.access_ssh > /dev/null 2>&1; then
    echo "x56p: com.apple.access_ssh exists; x56p is added to it"
    sudo -n dseditgroup -o edit -a "$OTHER" -t user com.apple.access_ssh || true
  fi
  if ! sudo -n -u "$OTHER" "$PY" -I -c 'print("x56p: the job Python runs")'; then
    echo "x56p: the job's Python does not run as x56p; its folders are opened to it"
    d=$(dirname "$PY")
    while [ "$d" != "/" ] && [ "$d" != "/Users" ]; do
      sudo -n chmod o+rx "$d" || true
      d=$(dirname "$d")
    done
    sudo -n -u "$OTHER" "$PY" -I -c 'print("x56p: the job Python runs")' \
      || { echo "x56p: still no Python"; OTHER=""; return 0; }
  fi
  # shellcheck disable=SC2016 # expanded by the account's own shell, on the far side
  person 22 "$OTHER" 'echo "x56p: signs in; TMPDIR=${TMPDIR:-unset}"' \
    || { echo "x56p: cannot sign in over Remote Login"; OTHER=""; return 0; }
}

body() {
  if [ "$(uname -s)" = Darwin ]; then MAC=1; else MAC=0; fi
  H=${X56_HOME:-/Users/Shared/x56}
  PY=$(python3 -I -c 'import sys; print(sys.executable)')
  ME=$(id -un)
  OWN_PID=""

  step "setup"
  rm -rf "$H"
  if ! { mkdir -p "$H/keys" "$H/out" && chmod 755 "$H" && cp -R "$TOP/x56" "$H/proto" && chmod -R a+rX "$H/proto"; }; then
    fail "the work folder"
    return 1
  fi
  SRC=${X56_AW_SRC:-}
  if [ -z "$SRC" ]; then
    SRC="${GITHUB_SERVER_URL:-https://github.com}/${GITHUB_REPOSITORY:-}"
  fi
  fetch_aw || { fail "agent-warehouse could not be fetched"; return 1; }
  got=$(git -C "$H/aw" rev-parse HEAD)
  [ "$got" = "$SHA" ] || { fail "agent-warehouse is at $got, not $SHA"; return 1; }
  chmod -R a+rX "$H/aw"
  export X56_AW_LIB="$H/aw/lib"
  for k in run_key person_key host; do
    ssh-keygen -q -t ed25519 -N '' -C x56-throwaway -f "$H/keys/$k" || { fail "ssh-keygen"; return 1; }
  done
  cat "$H/keys/run_key.pub" "$H/keys/person_key.pub" > "$H/keys/authorized_keys"
  chmod 600 "$H/keys/authorized_keys"
  mkdir -p "$HOME/.ssh" && chmod 700 "$HOME/.ssh"
  cat "$H/keys/authorized_keys" >> "$HOME/.ssh/authorized_keys" && chmod 600 "$HOME/.ssh/authorized_keys"
  SYS_PORT=0
  if [ "$MAC" = 1 ]; then
    sudo -n launchctl load -w /System/Library/LaunchDaemons/ssh.plist 2>&1 \
      || sudo -n launchctl bootstrap system /System/Library/LaunchDaemons/ssh.plist 2>&1 || true
    sudo -n launchctl enable system/com.openssh.sshd 2>&1 || true
    if wait_port 22; then SYS_PORT=22; else echo "no Remote Login on 22: the cases over it are not run"; fi
  fi
  # The account's own sshd: PAM off, its host key and keys here, the loopback address alone.
  if [ "$MAC" = 0 ] && [ ! -d /run/sshd ]; then echo "no /run/sshd: the account's own sshd may refuse"; fi
  /usr/sbin/sshd -D -e -p 2222 -h "$H/keys/host" -o "AuthorizedKeysFile=$H/keys/authorized_keys" -o UsePAM=no \
    -o StrictModes=no -o "PidFile=$H/keys/sshd.pid" -o ListenAddress=127.0.0.1 > "$H/out/sshd-own.log" 2>&1 &
  OWN_PID=$!
  OWN_PORT=2222
  wait_port 2222 || { echo "the account's own sshd did not answer: $(tail -c 400 "$H/out/sshd-own.log")"; OWN_PORT=0; }
  if [ "$SYS_PORT" = 0 ] && [ "$OWN_PORT" = 0 ]; then fail "no sshd answers"; return 1; fi
  for p in "$SYS_PORT" "$OWN_PORT"; do
    [ "$p" = 0 ] && continue
    person "$p" "$ME" "echo signs in on $p" || { fail "the person cannot sign in on $p"; return 1; }
  done
  if [ "$MAC" = 1 ]; then
    REAL_T=$(getconf DARWIN_USER_TEMP_DIR)
  else
    REAL_T=${X56_FAKE_T:?X56_FAKE_T names the stand-in for macOS temporary directory}
    mkdir -p "$REAL_T" && chmod 700 "$REAL_T"
  fi
  if [ "$MAC" = 1 ] && [ "$SYS_PORT" = 22 ]; then make_other; else OTHER=""; fi
  endstep

  step "versions"
  {
    if [ "$MAC" = 1 ]; then
      echo "macos: $(sw_vers -productName) $(sw_vers -productVersion) ($(sw_vers -buildVersion))"
    else
      echo "linux: $(sed -n 's/^PRETTY_NAME=//p' /etc/os-release)"
    fi
    echo "runner image: ${ImageOS:-?} ${ImageVersion:-?}"
    echo "kernel: $(uname -srm)"
    echo "openssh: $(ssh -V 2>&1)"
    echo "python: $("$PY" -V) at $PY"
    echo "bash: $(/bin/bash --version | head -1)"
    echo "agent-warehouse: $got"
    echo "account: $ME; the throwaway account: ${OTHER:-none}"
  } | tee "$H/out/versions.txt"
  endstep

  "$PY" -I "$H/proto/cases.py" run --run-key "$H/keys/run_key" --person-key "$H/keys/person_key" \
    --known "$H/keys/known_hosts" --user "$ME" --real-tmp "$REAL_T" --sys-port "$SYS_PORT" --own-port "$OWN_PORT" \
    --other "$OTHER" --other-run-key "/Users/$OTHER/.x56/run_key" --only "${X56_ONLY:-facts,sockets,placement,logout,endings}"
  rc=$?

  step "the end"
  if [ -n "$OWN_PID" ]; then kill "$OWN_PID" 2> /dev/null; fi
  echo "cases.py exited $rc"
  endstep
  echo "X56-MACOS-DONE"
  return "$rc"
}

body 2>&1 | python3 -u -I "$TOP/x56/scrub.py"
rc=${PIPESTATUS[0]}
exit "$rc"
