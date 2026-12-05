#!/bin/bash
# X25's macOS half (experiment 25, standalone end to end, against the fakes): one part of it, from nothing to its end.
#   run.sh verbs|mark <tree> <the tree's Python> <a new folder> [table]
# verbs: every verb as a person types it (init, settings, vault, deploy, status, login, code, logs, host, mcp,
# destroy); mark: the mark's cases (the token's refused write, a note beside it, a controller's name, no mark, a second
# computer, another fleet's ID, a new person's init). With table, every case's output is printed at the end, and the
# folder removed.
#
# The computer is this one, as the person. The Proxmox host is the unit kit's fake API on 203.0.113.2:8006, with root
# over a real sshd of the trial's own at 203.0.113.2:22 running the kit's pveum and pvesh; the VM is an account of the
# trial's own (MUSER) reached over a second sshd at 203.0.113.10:22; both addresses on loopback. Every vendor's name
# leads to loopback, where a sink logs what asked (sink25.py). No account anywhere, and nothing reached past loopback.
#
# On macOS (the hosted runner) root's part runs with sudo: the runner is thrown away after the job. On Linux (a lane,
# to try the scripts) the whole run is in network and mount namespaces of its own, with private copies of /etc and
# /usr/local/bin, so that nothing of the lane changes, and every process left in that network namespace is ended.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
OS=$(uname)
if [ "$OS" = Linux ] && [ "${X25_INSIDE:-}" != yes ]; then
  exec sudo -n env X25_INSIDE=yes X25_UID="$(id -u)" X25_GID="$(id -g)" X25_USER="$(id -un)" X25_HOME="$HOME" \
    X25_PATH="$PATH" unshare -n -m --propagation private /bin/bash "$0" "$@"
fi
part=$1 tree=$2 py=$3 work=$4 table=${5:-}
case $part in verbs | mark) ;; *) echo "run.sh: verbs or mark" >&2; exit 2 ;; esac
MUSER=x25dev
if [ "$OS" = Linux ]; then
  ME=$X25_USER MEUID=$X25_UID MEGID=$X25_GID MEHOME=$X25_HOME CALLER_PATH=$X25_HOME/.local/bin:$X25_PATH
  RD=/run/x25m-root MHOME=/tmp/x25m-machine LANG25=C.UTF-8 SHELL25=/bin/bash TMP25= XDG25=$X25_HOME/.local/share
  MPY=/usr/bin/python3
  as_user() { setpriv --reuid "$MEUID" --regid "$MEGID" --init-groups env -i HOME="$MEHOME" USER="$ME" LOGNAME="$ME" PATH="$CALLER_PATH" LANG=C.UTF-8 "$@"; }
  as_root() { /bin/bash "$HERE/root.sh" "$CONF" "$@"; }
  uid_taken() { getent passwd "$1" > /dev/null || getent group "$1" > /dev/null; }
else
  ME=$(id -un) MEUID=$(id -u) MEGID=$(id -g) MEHOME=$HOME CALLER_PATH=$PATH
  RD=/var/tmp/x25-root MHOME=/Users/$MUSER LANG25=en_US.UTF-8 SHELL25=/bin/zsh XDG25=
  TMP25=${TMPDIR:-$(getconf DARWIN_USER_TEMP_DIR)}
  # The machine's Python: one of the versions the lane's machines and the job ran (3.12 to 3.14), which the sessions
  # read held on, before Homebrew's newest, on which run 47496899528's read raised TypeError on this macOS.
  MPY=/usr/bin/python3
  [ -x /opt/homebrew/bin/python3 ] && MPY=/opt/homebrew/bin/python3
  for v in 3.14 3.13 3.12; do
    [ -x "/opt/homebrew/bin/python$v" ] && { MPY=/opt/homebrew/bin/python$v; break; }
  done
  as_user() { "$@"; }
  as_root() { sudo -n /bin/bash "$HERE/root.sh" "$CONF" "$@"; }
  uid_taken() { dscl . -list /Users UniqueID | awk '{print $2}' | grep -qx "$1"; }
fi
if id "$MUSER" > /dev/null 2>&1; then echo "run.sh: the account $MUSER is there already" >&2; exit 1; fi
MUID=5025
while uid_taken "$MUID"; do MUID=$((MUID + 1)); done
X=$work
CONF=$X/conf.sh
[ -e "$X" ] && { echo "run.sh: $X is there already" >&2; exit 1; }

# Linux: the private copies, in a tmpfs of the namespace's own.
if [ "$OS" = Linux ]; then
  mkdir -p "$RD" && mount -t tmpfs -o mode=755 x25m "$RD" || exit 1
  cp -a /etc "$RD/etc" && mount --bind "$RD/etc" /etc || exit 1
  mkdir -p /usr/local/bin && cp -a /usr/local/bin "$RD/ulb" && mount --bind "$RD/ulb" /usr/local/bin || exit 1
fi
as_user mkdir -p "$X/priv" || exit 1
# Each program a verb may start by its name, that the spy logs (needs.py).
SPIED="ssh sftp scp ssh-keygen ssh-keyscan ssh-add ansible-playbook open xdg-open pbcopy xclip wl-copy code zed zeditor
claude git security secret-tool osascript sudo uv just curl wget gh tailscale openssl launchctl defaults scutil
networksetup sw_vers sysctl hostname readlink dirname basename cksum cut ps python3"
cat > "$X/priv/conf.tmp" << EOC
OS='$OS' HERE='$HERE' TREE='$tree' PY='$py' X='$X' KIT='$X/kit' VENV='${VIRTUAL_ENV:-}'
ME='$ME' MEUID='$MEUID' MEGID='$MEGID' MEHOME='$MEHOME' CALLER_PATH='$CALLER_PATH'
MUSER='$MUSER' MUID='$MUID' MHOME='$MHOME' MPY='$MPY' RD='$RD'
LANG25='$LANG25' SHELL25='$SHELL25' TMP25='$TMP25' XDG25='$XDG25'
SPIED='$(printf '%s' "$SPIED" | tr '\n' ' ')'
EOC
mv "$X/priv/conf.tmp" "$CONF" && chmod 644 "$CONF" && chown "$MEUID" "$CONF"

done_already=
finish() {
  [ -n "$done_already" ] && return
  done_already=yes
  echo "### stop"
  as_user /bin/bash "$HERE/cases.sh" "$CONF" stop
  echo "### down"
  as_root down
  if [ -n "$table" ]; then as_user /bin/bash "$HERE/cases.sh" "$CONF" table; fi
  if [ "$OS" = Linux ]; then
    # Every process left in this network namespace is the trial's: each ended by its pid.
    mine=$(readlink /proc/$$/ns/net)
    for p in /proc/[0-9]*; do
      pid=${p#/proc/}
      [ "$pid" = "$$" ] && continue
      [ "$(readlink "$p/ns/net" 2> /dev/null)" = "$mine" ] || continue
      kill -TERM "$pid" 2> /dev/null && echo "ended pid $pid: $(tr '\0' ' ' < "$p/cmdline" 2> /dev/null | cut -c1-60)"
    done
    sleep 2
    umount /usr/local/bin /etc
    umount "$RD" && rmdir "$RD"
  fi
  if [ -n "$table" ]; then rm -rf "$X" && echo "### $X removed"; fi
}
trap finish EXIT
trap 'exit 130' INT TERM

echo "### net"
as_root net
echo "### prep"
as_user /bin/bash "$HERE/cases.sh" "$CONF" prep
echo "### machines"
as_root machines
echo "### $part"
as_user /bin/bash "$HERE/cases.sh" "$CONF" "$part"
echo "### $part ended"
