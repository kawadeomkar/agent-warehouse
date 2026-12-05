#!/bin/bash
# X25's macOS half: what the trial does as root, and nothing else: root.sh <conf.sh> net|machines|down.
#   net       the stand-in host's and machine's addresses on loopback; every vendor's name led to loopback in
#             /etc/hosts, where the sink (sink25.py) logs what asked and answers nothing.
#   machines  the machine's account (MUSER, its home MHOME, sudo without a password as cloud-init gives the VM's user),
#             the person's key for it and for root, the host's certificate where Proxmox keeps it, the machine's
#             claude where the engine looks for it, and two sshd of the trial's own: root on the host's address, the
#             machine's account on the machine's. Remote Login stays off: these are sshd run by hand, each with its own
#             configuration, host key, pid file and log.
#   down      each undone, by the pid files and the copies this script kept.
# On macOS run with sudo by run.sh; on Linux run inside the network and mount namespaces run.sh made, where /etc and
# /usr/local/bin are private copies, so that nothing of the lane changes.
set -u
. "$1"
action=$2
host_bin=$X/host/cli
keys=$MHOME/.x25/keys
say() { printf 'root.sh %s: %s\n' "$action" "$*"; }

up_address() {
  if [ "$OS" = Darwin ]; then
    /sbin/ifconfig lo0 alias "$1" netmask 255.255.255.255 || say "address $1 not added"
  else
    ip addr add "$1/32" dev lo || say "address $1 not added"
  fi
}

case $action in
net)
  mkdir -p "$RD" && chmod 755 "$RD"
  [ "$OS" = Linux ] && ip link set lo up
  up_address 203.0.113.2
  up_address 203.0.113.10
  [ -f "$RD/hosts.before" ] || cp /etc/hosts "$RD/hosts.before"
  {
    echo "# X25's vendors, led to loopback for the trial"
    while read -r name; do
      [ -n "$name" ] && printf '127.0.0.1 %s\n::1 %s\n' "$name" "$name"
    done < "$HERE/vendors"
  } >> /etc/hosts
  if [ "$OS" = Darwin ]; then
    dscacheutil -flushcache
    killall -HUP mDNSResponder 2> /dev/null
  fi
  "$PY" -I "$HERE/sink25.py" "$X/sink.log" "$RD/sink.pid" > "$RD/sink.out" 2>&1 &
  for _ in 1 2 3 4 5 6 7 8 9 10; do [ -s "$RD/sink.pid" ] && break; sleep 1; done
  cat "$RD/sink.out"
  ;;
machines)
  # The machine's account, made as cloud-init makes the VM's user.
  if [ "$OS" = Darwin ]; then
    dscl . -create "/Users/$MUSER"
    dscl . -create "/Users/$MUSER" UniqueID "$MUID"
    dscl . -create "/Users/$MUSER" PrimaryGroupID 20
    dscl . -create "/Users/$MUSER" UserShell /bin/bash
    dscl . -create "/Users/$MUSER" NFSHomeDirectory "$MHOME"
    dscl . -create "/Users/$MUSER" RealName "X25 machine"
    dscl . -create "/Users/$MUSER" IsHidden 1
    # No password, and not locked: sshd refuses a locked account a key too.
    dscl . -create "/Users/$MUSER" Password '*'
    # Remote Login's own list of who may log in, where the system has one: the two accounts the trial logs in as.
    if dscl . -read /Groups/com.apple.access_ssh > /dev/null 2>&1; then
      dseditgroup -o edit -a "$MUSER" -t user com.apple.access_ssh
      dseditgroup -o edit -a root -t user com.apple.access_ssh
      say "com.apple.access_ssh: both added"
    fi
    group=20
  else
    useradd -M -d "$MHOME" -s /bin/bash -u "$MUID" -U "$MUSER" || say "useradd failed"
    # No password, and not locked: sshd refuses a locked account a key too.
    usermod -p '*' "$MUSER"
    group=$(id -g "$MUSER")
  fi
  # Its projects folder, which configure's layer 2 makes on a VM (the trial's play does not).
  mkdir -p "$MHOME/projects"
  cp -R "$X/machine/." "$MHOME/.x25/"
  chown -R "$MUID:$group" "$MHOME"
  chmod 755 "$MHOME" "$MHOME/.x25"
  printf '%s ALL=(ALL) NOPASSWD:ALL\n' "$MUSER" > "/etc/sudoers.d/$MUSER"
  chmod 440 "/etc/sudoers.d/$MUSER"
  id "$MUSER"
  # The person's key, as cloud-init puts it for the VM's user and an administrator for root on the host, each with
  # the PATH its stand-ins are first on (sshd's PermitUserEnvironment, in the trial's sshd alone).
  pub=$(cat "$X/home/.ssh/id_ed25519.pub")
  mkdir -p "$keys"
  printf 'environment="PATH=%s/.x25/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin" %s\n' "$MHOME" "$pub" > "$keys/$MUSER"
  printf 'environment="PATH=%s:/usr/bin:/bin:/usr/sbin:/sbin" %s\n' "$host_bin" "$pub" > "$keys/root"
  chmod 755 "$keys"
  chmod 644 "$keys/$MUSER" "$keys/root"
  # The host's certificate where Proxmox keeps it, read by init over root SSH.
  mkdir -p /etc/pve/local
  cp "$X/fake/etc-pve/local/pve-ssl.pem" /etc/pve/local/pve-ssl.pem
  cp "$X/fake/etc-pve/pve-root-ca.pem" /etc/pve/pve-root-ca.pem
  # Claude Code where the engine looks for it on a machine (engine/handoff.py's INSTALLED).
  mkdir -p /usr/local/bin
  [ -e /usr/local/bin/claude ] && say "/usr/local/bin/claude was there: kept aside" && mv /usr/local/bin/claude "$RD/claude.before"
  ln -s "$MHOME/.x25/bin/claude" /usr/local/bin/claude
  # The two sshd.
  mkdir -p "$RD/sshd"
  chmod 700 "$RD/sshd"
  for who in host machine; do
    rm -f "$RD/sshd/$who"_ed25519*
    ssh-keygen -q -t ed25519 -N '' -C "x25-$who" -f "$RD/sshd/${who}_ed25519"
    if [ $who = host ]; then address=203.0.113.2 allowed=root root_login=prohibit-password; else address=203.0.113.10 allowed=$MUSER root_login=no; fi
    cat > "$RD/sshd/$who.conf" << EOC
ListenAddress $address:22
HostKey $RD/sshd/${who}_ed25519
PidFile $RD/sshd/$who.pid
AuthorizedKeysFile $keys/%u
StrictModes no
PermitRootLogin $root_login
AllowUsers $allowed
PubkeyAuthentication yes
PasswordAuthentication no
KbdInteractiveAuthentication no
UsePAM no
PermitUserEnvironment yes
AllowTcpForwarding yes
X11Forwarding no
UseDNS no
MaxSessions 64
MaxStartups 64
LogLevel VERBOSE
Subsystem sftp internal-sftp
EOC
    /usr/sbin/sshd -t -f "$RD/sshd/$who.conf" || say "$who's sshd configuration refused"
    /usr/sbin/sshd -f "$RD/sshd/$who.conf" -E "$RD/sshd/$who.log" || say "$who's sshd did not start"
  done
  sleep 1
  for who in host machine; do
    if [ -s "$RD/sshd/$who.pid" ] && kill -0 "$(cat "$RD/sshd/$who.pid")" 2> /dev/null; then say "$who's sshd up"; else say "$who's sshd NOT up"; tail -5 "$RD/sshd/$who.log"; fi
  done
  ;;
down)
  for pidfile in "$RD/sshd/host.pid" "$RD/sshd/machine.pid" "$RD/sink.pid"; do
    [ -s "$pidfile" ] && kill "$(cat "$pidfile")" 2> /dev/null && say "ended $(basename "$pidfile" .pid)"
  done
  # What the machine's account still runs, by its own pids.
  for pid in $(ps -U "$MUSER" -o pid= 2> /dev/null); do kill "$pid" 2> /dev/null && say "ended a process of $MUSER"; done
  mkdir -p "$X/priv/root"
  cp "$RD"/sshd/*.log "$X/priv/root/" 2> /dev/null
  cp "$X/sink.log" "$X/priv/root/" 2> /dev/null
  chown -R "$MEUID" "$X/priv/root"
  if [ "$OS" = Darwin ]; then
    [ -f "$RD/hosts.before" ] && cp "$RD/hosts.before" /etc/hosts && say "/etc/hosts as before"
    dscacheutil -flushcache
    /sbin/ifconfig lo0 -alias 203.0.113.2
    /sbin/ifconfig lo0 -alias 203.0.113.10
    rm -f /usr/local/bin/claude "/etc/sudoers.d/$MUSER"
    [ -e "$RD/claude.before" ] && mv "$RD/claude.before" /usr/local/bin/claude
    rm -rf /etc/pve
    dscl . -delete "/Users/$MUSER" && say "account $MUSER deleted"
  fi
  rm -rf "$MHOME" "$RD/sshd"
  # On Linux RD is the namespace's tmpfs, which holds the private /etc and /usr/local/bin: run.sh unmounts it.
  [ "$OS" = Darwin ] && rm -rf "$RD"
  ;;
*)
  say "no such action"
  exit 2
  ;;
esac
