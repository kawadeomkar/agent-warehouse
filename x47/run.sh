#!/bin/bash
# X47's macOS half, on a hosted macOS runner, from the top of the branch that holds nothing but the experiment:
#   /bin/bash x47/run.sh 2>&1 | python3 -I x47/scrub.py
# A release installed on a clean computer: uv alone, from its release, then agent-warehouse's prerelease v3.0.0-rc.1
# (main 155cedc9, the tag signed by releases@agent-warehouse), cloned from the repository this branch is in, as
# docs/architecture/engine/3-cli.md at that commit says a first install goes: the person clones the tag, checks it with
# git verify-tag and the one signers line, and runs the clone's own ./aw install --from . Then every case of the
# card's Tests. Three homes of the trial's own, each a person's fresh home with uv alone in ~/.local/bin:
#   a  rc.1 itself, with the mcp group: the tag's check, the first install, the environment, the launcher, every
#      verb, install refused while aw init waits at a terminal, and every refusal of install's
#   c  rc.1 itself, installed --without mcp: every verb then, and aw mcp's remedy
#   b  a staging copy made here from rc.1's tree, its release_signers naming a throwaway key made here, its tags
#      v0.0.1 to v0.0.7 signed by that key (or a stranger's, or not at all): --rollback, --newer, an update --without
#      mcp, install refused while another install syncs, and the install with the network cut
# Each case runs in a clean environment (x47/case.py): HOME, USER, LOGNAME, SHELL, LANG, TMPDIR and a PATH of
# ~/.local/bin and the system's own folders, so nothing of the runner's Homebrew or tool cache is seen. Every finding
# is printed into the job's log, through x47/scrub.py; nothing is uploaded. macOS's /bin/bash is 3.2: no arrays here.
set -u -o pipefail

TOP=$(CDPATH='' cd -P -- "$(dirname -- "$0")/.." && pwd -P)
X=$HOME/x47
W=$X/w
HA=$X/a
HB=$X/b
HC=$X/c
TAG=v3.0.0-rc.1
COMMIT=155cedc9c0cad177f22989b0262aa1758971c6f4
UV_VERSION=0.13.9
OS=$(uname -s)
REPO=${X47_REPO:-}
if [ -z "$REPO" ] && [ -n "${GITHUB_REPOSITORY:-}" ]; then
  REPO=${GITHUB_SERVER_URL:-https://github.com}/$GITHUB_REPOSITORY.git
fi
SYSPY=${X47_PYTHON:-$(command -v python3 || true)}
export X47_CASES=$W/cases.tsv
LIMIT_VERB=120
LIMIT_INSTALL=900
CUT="UV_OFFLINE=1 HTTPS_PROXY=http://127.0.0.1:9 HTTP_PROXY=http://127.0.0.1:9 ALL_PROXY=http://127.0.0.1:9 https_proxy=http://127.0.0.1:9 http_proxy=http://127.0.0.1:9 all_proxy=http://127.0.0.1:9 NO_PROXY= no_proxy="
PIN="-c gpg.format=ssh -c gpg.ssh.program=ssh-keygen -c gpg.program=/usr/bin/false -c gpg.openpgp.program=/usr/bin/false -c gpg.x509.program=/usr/bin/false"
SB=""

step() {
  echo
  echo "::group::$* ($(date -u +%H:%M:%S))"
}
endstep() { echo "::endgroup::"; }
setup_failed() {
  echo "X47-SETUP-FAILED: $*"
  exit 1
}

# c <home> <label> <line> [K=V ...]: one case, as the person types it (case.py); --limit=<s> and --sandbox=<file>
# may stand among the K=V words.
c() {
  local home=$1 label=$2 line=$3 opts="" each
  shift 3
  for each in "$@"; do
    case $each in
    --*) opts="$opts $each" ;;
    *) opts="$opts --env=$each" ;;
    esac
  done
  # shellcheck disable=SC2086  # each word of opts is one option: none holds a space
  "$SYSPY" -I "$TOP/x47/case.py" --home "$home" --label "$label" --limit "$LIMIT_VERB" $opts -- "$line"
}
# look <home> <label> <line>: the trial's own look at what a case left, under bash.
look() {
  "$SYSPY" -I "$TOP/x47/case.py" --home "$1" --label "look: $2" --shell /bin/bash --limit 120 -- "$3"
}
# cs <home> <label> <line> [K=V ...]: a case with the network cut by sandbox-exec, where it cuts it; else by the
# environment's cut, said.
cs() {
  local home=$1 label=$2 line=$3
  shift 3
  if [ -n "$SB" ]; then
    c "$home" "$label" "$line" "--sandbox=$SB" "$@"
  else
    echo "[no sandbox-exec cut here: $label runs with the environment's cut instead]"
    # shellcheck disable=SC2086
    c "$home" "$label (the environment's cut)" "$line" $CUT "$@"
  fi
}
# sg: git for the trial's own staging repositories, with a home and an identity of their own.
sg() {
  env HOME="$W/plumb" GIT_CONFIG_NOSYSTEM=1 git -c user.name=x47 -c user.email=x47@example.invalid \
    -c commit.gpgsign=false -c tag.gpgsign=false -c init.defaultBranch=main -c advice.detachedHead=false "$@"
}
digest() {
  if [ -f "$1" ]; then
    { shasum -a 256 "$1" 2>/dev/null || sha256sum "$1"; } | cut -c1-12
  else
    echo none
  fi
}
state() {
  local d=$1/.local/share/agent-warehouse
  echo "[current -> $(readlink "$d/current" 2>/dev/null || echo none); releases: $(ls -A "$d/releases" 2>/dev/null | tr '\n' ' ')launcher: $(digest "$1/.local/bin/aw")]"
}
# envlook <home> <tag>: the release's environment, as the run left it.
envlook() {
  local line='p=~/.local/share/agent-warehouse/releases/TAG/.venv
grep -E "^(home|version_info|implementation|uv) " $p/pyvenv.cfg
echo "bin/python -> $(readlink $p/bin/python)"
n=$(uv pip list --python $p/bin/python 2>/dev/null | tail -n +3 | wc -l)
echo "packages: $((n))"
echo "of note: $(uv pip list --python $p/bin/python 2>/dev/null | grep -iE "^(ansible-core|mcp|pyrage|certifi|cryptography|fido2|segno|pydantic|pycdlib|ansible-lint|pytest|molecule|zensical|uvicorn|starlette) " | tr -s " " "=" | tr "\n" " ")"
echo "the stamp: $(ls $p/aw-synced 2>&1)"
echo "size: $(du -sh $p | cut -f1)"'
  look "$1" "the environment of $2" "${line//TAG/$2}"
}
# verbs <home> <prefix>: every verb from the installed program, each to its whole or its first refusal.
verbs() {
  local line
  for line in "aw" "aw help" "aw help install" "aw --version" "aw init" "aw vault --list" "aw vault" \
    "aw deploy x47-a" "aw code x47-a" "aw login x47-a" "aw status" "aw status --json" "aw settings" \
    "aw settings vm_cores" "aw destroy x47-a" "aw host" "aw logs" "aw cancel" "aw mcp" "aw install --newer" \
    "aw install --without control" "aw install --lock" "aw install --from ."; do
    c "$1" "$2 $line" "$line"
  done
}
# hold <home> <id> <line>: the line at a terminal of the trial's own, in the background, until release <id>.
HOLD=""
hold() {
  rm -f "$W/ready.$2" "$W/release.$2"
  "$SYSPY" -I "$TOP/x47/pty_hold.py" --home "$1" --label "$2 $3" --ready "$W/ready.$2" \
    --release "$W/release.$2" --limit 180 -- "$3" > "$W/pty.$2" 2>&1 &
  HOLD=$!
  local i=0
  while [ "$i" -lt 300 ] && [ ! -e "$W/ready.$2" ] && kill -0 "$HOLD" 2>/dev/null; do
    sleep 0.1
    i=$((i + 1))
  done
  if [ -e "$W/ready.$2" ]; then
    echo "[$2: the program waits at its question, $(cat "$W/ready.$2") s after it started]"
  else
    echo "[$2: no question seen in 30 s; alive: $(kill -0 "$HOLD" 2>/dev/null && echo yes || echo no)]"
  fi
}
release() {
  touch "$W/release.$1"
  wait "$HOLD"
  cat "$W/pty.$1"
}
# The stand-in claude for aw mcp: records its words, says a version Claude Code has, exits 0.
standin() {
  mkdir -p "$W/fakebin"
  : > "$W/claude-calls"
  printf '#!/bin/sh\nprintf "%%s\\n" "$*" >> %s/claude-calls\ncase "$1" in --version) echo "2.1.400 (Claude Code)";; esac\nexit 0\n' \
    "$W" > "$W/fakebin/claude"
  chmod 755 "$W/fakebin/claude"
}
registered() { grep '^mcp add' "$W/claude-calls" 2>/dev/null | tail -1 | sed 's/.* -- //'; }

# ---------------------------------------------------------------------------------------------------------------------
[ -n "$SYSPY" ] || setup_failed "no python3 for the trial's own helpers"
[ -n "$REPO" ] || setup_failed "no repository: neither X47_REPO nor the job's GITHUB_REPOSITORY"
rm -rf "$X"
mkdir -p "$W/plumb" "$W/keys" "$HA" "$HB" "$HC" || setup_failed "the trial's folders"
: > "$X47_CASES"
{
  printf '%s\t~\n' "$HA" "$HB" "$HC"
  printf '%s\t<w>\n' "$W"
  printf '%s\t<x47>\n' "$X"
  printf '%s\t<runner-home>\n' "$HOME"
  if [ -n "${TMPDIR:-}" ] && [ "${TMPDIR%/}" != /tmp ]; then
    printf '%s\t$TMPDIR\n' "/private${TMPDIR%/}" "${TMPDIR%/}"
  fi
  for each in "$(hostname 2>/dev/null)" "$(hostname -s 2>/dev/null)" "$(scutil --get ComputerName 2>/dev/null)" \
    "$(scutil --get LocalHostName 2>/dev/null)"; do
    [ -n "$each" ] && printf '%s\t<host>\n' "$each"
  done
  { ifconfig 2>/dev/null | awk '$1 == "inet" || $1 == "inet6" { print $2 }'; hostname -I 2>/dev/null | tr ' ' '\n'; } |
    sed 's/%.*//' | while read -r ip; do
    case $ip in '' | 127.0.0.1 | ::1 | fe80::1) ;; *) printf '%s\t<address>\n' "$ip" ;; esac
  done
} > "$X/scrub.tsv"

step "0. the runner, and a person's fresh home on it"
echo "os: $OS"
if [ "$OS" = Darwin ]; then
  echo "macos: $(sw_vers -productName) $(sw_vers -productVersion) ($(sw_vers -buildVersion))"
  echo "cpu: $(sysctl -n machdep.cpu.brand_string 2>/dev/null), $(sysctl -n hw.ncpu) cores, $(($(sysctl -n hw.memsize) / 1073741824)) GiB"
  echo "xcode-select -p: $(xcode-select -p 2>&1)"
  echo "command line tools: $(pkgutil --pkg-info=com.apple.pkg.CLTools_Executables 2>/dev/null | awk '/^version/ { print $2 }')"
  echo "/bin/sh is: $(readlink /private/var/select/sh 2>/dev/null)"
  echo "sandbox-exec: $(command -v sandbox-exec || echo none)"
else
  echo "distribution: $(. /etc/os-release && echo "$PRETTY_NAME"), $(nproc) cores"
fi
echo "runner image: ${ImageOS:-?} ${ImageVersion:-?}"
echo "kernel: $(uname -srm)"
for each in /bin/bash /bin/zsh /bin/sh; do echo "$each: $($each --version 2>&1 | head -1)"; done
echo "git: $(command -v git) $(git --version 2>&1); /usr/bin/git: $(/usr/bin/git --version 2>&1)"
echo "openssh: $(ssh -V 2>&1)"
echo "curl: $(curl --version 2>&1 | head -1)"
echo "python3 in the system's folders: $(PATH=/usr/bin:/bin python3 --version 2>&1)"
echo "the run's own python, for its helpers alone: $("$SYSPY" --version 2>&1)"
echo "free: $(df -h "$HOME" | tail -1)"
echo "what this runner has that a clean computer would not, outside the clean PATH: /usr/local/bin $(ls /usr/local/bin 2>/dev/null | wc -l | tr -d ' ') entries, /opt/homebrew/bin $(ls /opt/homebrew/bin 2>/dev/null | wc -l | tr -d ' ')"
look "$HA" "the clean PATH, before uv" 'for p in docker just uv uvx aw python3 git ssh ssh-keygen curl tar cc make brew; do printf "%-11s %s\n" $p "$(command -v $p || echo -)"; done; echo "PATH=$PATH"; echo "home: $(ls -A ~ | wc -l) entries"'
endstep

step "0b. uv $UV_VERSION alone, from its release, held to the SHA-256 the release publishes"
if [ -n "${X47_UV_GIVEN:-}" ]; then
  echo "[the trial's own uv, given: $X47_UV_GIVEN (a trial on Linux, not the macOS runner)]"
  uvbin=$X47_UV_GIVEN/uv
  uvxbin=$X47_UV_GIVEN/uvx
else
  case "$OS-$(uname -m)" in
  Darwin-arm64) target=aarch64-apple-darwin ;;
  Darwin-x86_64) target=x86_64-apple-darwin ;;
  Linux-x86_64) target=x86_64-unknown-linux-gnu ;;
  Linux-aarch64) target=aarch64-unknown-linux-gnu ;;
  *) setup_failed "no uv archive for $OS $(uname -m)" ;;
  esac
  base=${X47_UV_BASE:-https://github.com/astral-sh/uv/releases/download/$UV_VERSION}
  mkdir -p "$W/dl/x"
  archive=uv-$target.tar.gz
  (cd "$W/dl" && curl -fsSL -o "$archive" "$base/$archive" && curl -fsSL -o "$archive.sha256" "$base/$archive.sha256") ||
    setup_failed "uv's release not fetched"
  echo "the published digest: $(cat "$W/dl/$archive.sha256")"
  if command -v shasum > /dev/null 2>&1; then
    (cd "$W/dl" && shasum -a 256 -c "$archive.sha256")
  else
    (cd "$W/dl" && sha256sum -c "$archive.sha256")
  fi || setup_failed "uv's archive differs from its published SHA-256: not installed"
  tar -xzf "$W/dl/$archive" -C "$W/dl/x" || setup_failed "uv's archive not unpacked"
  uvbin=$(find "$W/dl/x" -type f -name uv | head -1)
  uvxbin=$(find "$W/dl/x" -type f -name uvx | head -1)
fi
for h in "$HA" "$HB" "$HC"; do
  mkdir -p "$h/.local/bin" && cp "$uvbin" "$uvxbin" "$h/.local/bin/" && chmod 755 "$h/.local/bin/uv" "$h/.local/bin/uvx" ||
    setup_failed "uv not put in a home's ~/.local/bin"
done
look "$HA" "uv in the fresh home" 'ls -l ~/.local/bin; uv --version; echo "python dir: $(uv python dir)"; echo "cache dir: $(uv cache dir)"; echo "interpreters uv finds:"; uv python list --only-installed 2>&1 | head -5'
endstep

# ---------------------------------------------------------------------------------------------------------------------
step "1. rc.1 itself (home a): the person's clone of the tag, and its check"
c "$HA" "P1 the person's clone of the tag" "git clone --branch $TAG $REPO ~/agent-warehouse" --limit=600
[ "$(git -C "$HA/agent-warehouse" rev-parse HEAD 2>/dev/null)" = "$COMMIT" ] ||
  setup_failed "the clone of $TAG is not at $COMMIT"
{
  git -C "$HA/agent-warehouse" for-each-ref --format='%(taggername)%09%(taggeremail)' "refs/tags/$TAG"
  git -C "$HA/agent-warehouse" log -1 --format='%an%x09%ae' "$COMMIT"
} | tr -d '<>' | while IFS="$(printf '\t')" read -r name mail; do
  [ -n "$name" ] && [ "$name" != GitHub ] && printf '%s\t<owner-name>\n' "$name"
  [ -n "$mail" ] && printf '%s\t<owner-email>\n' "$mail"
done >> "$X/scrub.tsv"
look "$HA" "the clone" 'cd ~/agent-warehouse && git rev-parse HEAD && git describe --tags && git cat-file -t v3.0.0-rc.1 && git tag -l | tr "\n" " " && echo && ls'
c "$HA" "P2a the one signers line, from release_signers at the tag (the documentation gives it nowhere else)" \
  "grep '^releases@agent-warehouse ' ~/agent-warehouse/release_signers > ~/aw-release-signer && cat ~/aw-release-signer"
c "$HA" "P2b the tag checked, git's verifier pinned as aw install pins it (3-cli.md)" \
  "cd ~/agent-warehouse && git $PIN -c gpg.ssh.allowedSignersFile=\$HOME/aw-release-signer verify-tag $TAG"
c "$HA" "P2c the plain form, no pins" \
  "cd ~/agent-warehouse && git -c gpg.ssh.allowedSignersFile=\$HOME/aw-release-signer verify-tag $TAG"
c "$HA" "P2d the real v2.7.0, an annotated tag unsigned, refused?" \
  "cd ~/agent-warehouse && git $PIN -c gpg.ssh.allowedSignersFile=\$HOME/aw-release-signer verify-tag v2.7.0"
# Three tags of the trial's own on rc.1's commit, in a copy of the clone: a stranger's key, unsigned, lightweight.
ssh-keygen -q -t ed25519 -N '' -C x47-stranger -f "$W/keys/x47-p2-stranger" || setup_failed "a stranger's key"
sg init -q --bare "$W/p2.git" &&
  sg -C "$W/p2.git" fetch -q --no-tags "$HA/agent-warehouse" "refs/tags/$TAG:refs/tags/$TAG" &&
  sg -C "$W/p2.git" -c gpg.format=ssh -c user.signingkey="$W/keys/x47-p2-stranger" tag -s -m "x47: a stranger's" x47-stranger "$COMMIT" &&
  sg -C "$W/p2.git" tag -a -m "x47: unsigned" x47-unsigned "$COMMIT" &&
  sg -C "$W/p2.git" tag x47-light "$COMMIT" || setup_failed "the trial's refused tags"
for t in x47-stranger x47-unsigned x47-light; do
  c "$HA" "P2e $t refused? (made by the trial on rc.1's commit)" \
    "git -C $W/p2.git $PIN -c gpg.ssh.allowedSignersFile=\$HOME/aw-release-signer verify-tag $t"
done
endstep

step "1b. rc.1 itself (home a): the first install, online, from the clone"
c "$HA" "P3 the first install: the clone's own ./aw install --from ." "cd ~/agent-warehouse && ./aw install --from ." \
  --limit=$LIMIT_INSTALL
state "$HA"
look "$HA" "the homes' folders after the first install" 'ls -A ~ ~/.local/bin ~/.local/share ~/.local/share/agent-warehouse ~/.local/share/agent-warehouse/releases 2>&1; echo "-- sizes:"; du -sh ~/.cache/uv ~/.local/share/uv/python ~/.local/share/agent-warehouse/releases/* ~/.local/share/agent-warehouse/checkouts/* 2>/dev/null; echo "-- interpreters:"; uv python list --only-installed 2>&1 | head -5; echo "-- wheels built here from a source distribution: $(find ~/.cache/uv -path "*sdists-*" -name "*.whl" 2>/dev/null | wc -l | tr -d " ")"; echo "-- every pyvenv.cfg:"; find ~/.local/share/agent-warehouse -maxdepth 4 -name pyvenv.cfg 2>/dev/null'
look "$HA" "the launcher, current and release.json" 'ls -l ~/.local/bin/aw; cat ~/.local/bin/aw; echo "--"; ls -l ~/.local/share/agent-warehouse/current; cat ~/.local/share/agent-warehouse/releases/*/release.json; echo'
envlook "$HA" "$TAG"
look "$HA" "the checkout environment the first install made beside the release" 'for v in ~/.local/share/agent-warehouse/checkouts/*/*; do [ -f "$v/pyvenv.cfg" ] || continue; echo "$v: $(uv pip list --python "$v/bin/python" 2>/dev/null | tail -n +3 | wc -l | tr -d " ") packages, $(du -sh "$v" | cut -f1); dev and docs: $(uv pip list --python "$v/bin/python" 2>/dev/null | grep -ciE "^(ansible-lint|molecule|pytest|ruff|zensical) ")"; done; echo "the clone: $(git -C ~/agent-warehouse status --porcelain | wc -l | tr -d " ") changed files; hooks: $(ls ~/agent-warehouse/.git/hooks | grep -v sample | tr "\n" " ")"'
look "$HA" "Galaxy collections anywhere in the home" 'find ~ -type d -name ansible_collections 2>/dev/null | head -20; ls -d ~/.ansible 2>&1'
c "$HA" "P4 aw --version" "aw --version"
c "$HA" "P5 a new terminal's login zsh, launchd's PATH: is aw found?" \
  "/bin/zsh -l -c 'echo \"PATH=\$PATH\"; command -v aw || echo \"aw: not on PATH\"'" "PATH=/usr/bin:/bin:/usr/sbin:/sbin"
c "$HA" "P5b the same in a login bash" \
  "/bin/bash -l -c 'echo \"PATH=\$PATH\"; command -v aw || echo \"aw: not on PATH\"'" "PATH=/usr/bin:/bin:/usr/sbin:/sbin"
c "$HA" "P6 the clone's own ./aw, still a checkout" "cd ~/agent-warehouse && ./aw --version"
endstep

step "1c. rc.1 itself (home a): every verb with no fleet"
verbs "$HA" "N"
endstep

step "1d. rc.1 itself (home a): install refused while aw init waits at a terminal"
hold "$HA" J6 "aw init"
c "$HA" "J6a aw install while init waits" "aw install"
c "$HA" "J6b aw install --rollback while init waits" "aw install --rollback"
c "$HA" "J6c aw install --version $TAG while init waits" "aw install --version $TAG"
c "$HA" "J7 aw install --newer while init waits" "aw install --newer"
release J6
c "$HA" "J8 aw logs (the jobs)" "aw logs"
endstep

step "1e. rc.1 itself (home a): the fleet's files made by init --print-commands at 127.0.0.1, and every verb again"
c "$HA" "F0 make the fleet" "aw init --print-commands --address 127.0.0.1"
look "$HA" "the fleet's folders" 'find ~/.config/agent-warehouse ~/.local/state/agent-warehouse -maxdepth 3 2>/dev/null | head -40'
verbs "$HA" "F"
c "$HA" "F settings --value and --reset" "aw settings vm_cores --value 4; aw settings vm_cores; aw settings vm_cores --reset; aw settings vm_cores"
endstep

step "1f. rc.1 itself (home a): install's own cases against the real repository"
c "$HA" "I1 aw install (rc.1 is a prerelease; the newest final tag, v2.7.0, is older)" "aw install"
state "$HA"
c "$HA" "I2 aw install --newer" "aw install --newer"
c "$HA" "I3 aw install --rollback (none older kept)" "aw install --rollback"
c "$HA" "I4 aw install --version ${TAG#v} (kept, and current names it)" "aw install --version ${TAG#v}"
c "$HA" "I5 aw install --version v2.7.0 (older, fetched from the repository, unsigned)" "aw install --version v2.7.0" \
  --limit=$LIMIT_INSTALL
state "$HA"
c "$HA" "I6 aw install --version v9.9.9 (no such tag)" "aw install --version v9.9.9"
c "$HA" "I7 aw install --newer --rollback" "aw install --newer --rollback"
c "$HA" "I8 aw install --without control" "aw install --without control"
c "$HA" "I9 aw install --from . and --lock, in the installed program" "aw install --from .; aw install --lock"
c "$HA" "D1 aw install --detach, then aw logs (beyond the card: a detached run on macOS)" \
  "aw install --detach; sleep 8; aw logs | head -8"
state "$HA"
endstep

step "1g. rc.1 itself (home a): aw mcp, with no claude and then a stand-in claude"
standin
c "$HA" "M1 aw mcp, no claude on PATH" "aw mcp"
c "$HA" "M2 aw mcp, a stand-in claude (2.1.400) first on PATH" "aw mcp" "PATH=+$W/fakebin"
echo "[the stand-in's calls:]"
sed 's/^/   /' "$W/claude-calls"
cmd=$(registered)
echo "[the registered command: ${cmd:-none}]"
if [ -n "$cmd" ]; then
  c "$HA" "M3 the registered server started, stdin closed at once" "$cmd < /dev/null; echo \"[server exit \$?]\"" --limit=40
fi
endstep

# ---------------------------------------------------------------------------------------------------------------------
step "2. rc.1 itself installed --without mcp (home c), and every verb then"
c "$HC" "C1 the person's clone of the tag" "git clone --branch $TAG $REPO ~/agent-warehouse" --limit=600
c "$HC" "C2 the tag checked" "grep '^releases@agent-warehouse ' ~/agent-warehouse/release_signers > ~/aw-release-signer && cd ~/agent-warehouse && git $PIN -c gpg.ssh.allowedSignersFile=\$HOME/aw-release-signer verify-tag $TAG"
c "$HC" "C3 the first install without the agents' server: ./aw install --from . --without mcp" \
  "cd ~/agent-warehouse && ./aw install --from . --without mcp" --limit=$LIMIT_INSTALL
state "$HC"
envlook "$HC" "$TAG"
verbs "$HC" "C"
standin
c "$HC" "C-M1 aw mcp with the stand-in claude" "aw mcp" "PATH=+$W/fakebin"
c "$HC" "C-M2 its remedy, aw install" "aw install"
c "$HC" "C-M3 aw install --version $TAG" "aw install --version $TAG"
c "$HC" "C-M4 aw mcp again" "aw mcp" "PATH=+$W/fakebin"
echo "[the stand-in's calls: $(tr '\n' ';' < "$W/claude-calls")]"
endstep

# ---------------------------------------------------------------------------------------------------------------------
step "3. the staging copy: rc.1's tree, its release_signers naming the trial's throwaway key, tags v0.0.1 to v0.0.7"
K=$W/keys
ssh-keygen -q -t ed25519 -N '' -C x47-test-release-key -f "$K/x47-test" &&
  ssh-keygen -q -t ed25519 -N '' -C x47-stranger-key -f "$K/x47-stranger" || setup_failed "the trial's keys"
printf 'releases@agent-warehouse namespaces="git" %s\n' "$(cut -d' ' -f1-2 "$K/x47-test.pub")" > "$K/x47-signers"
echo "the test key: $(ssh-keygen -l -f "$K/x47-test.pub")"
echo "the stranger's: $(ssh-keygen -l -f "$K/x47-stranger.pub")"
S=$W/stage-work
sg init -q "$S" &&
  sg -C "$S" fetch -q --no-tags "$HA/agent-warehouse" "refs/tags/$TAG:refs/x47/base" &&
  sg -C "$S" checkout -q -b x47-trial "$COMMIT" &&
  sg -C "$S" update-ref -d refs/x47/base || setup_failed "the staging copy"
{
  echo "# X47 trial: the throwaway key of experiment X47 in place of the owner's (card O4). No release of the project's."
  cat "$K/x47-signers"
} > "$S/release_signers"
TEST_SIGN="-c gpg.format=ssh -c user.signingkey=$K/x47-test"
# shellcheck disable=SC2086
sg -C "$S" commit -q -am "x47: release_signers names the trial's throwaway key" &&
  sg -C "$S" $TEST_SIGN tag -s -m "X47 trial release v0.0.1, not a release of the project" v0.0.1 || setup_failed "v0.0.1"
for n in 2 3 4; do
  # shellcheck disable=SC2086
  sg -C "$S" commit -q --allow-empty -m "x47: trial release $n" &&
    sg -C "$S" $TEST_SIGN tag -s -m "X47 trial release v0.0.$n, not a release of the project" "v0.0.$n" ||
    setup_failed "v0.0.$n"
done
sg -C "$S" commit -q --allow-empty -m "x47: trial release 5, signed by a stranger" &&
  sg -C "$S" -c gpg.format=ssh -c user.signingkey="$K/x47-stranger" tag -s -m "X47 trial v0.0.5, a stranger's" v0.0.5 &&
  sg -C "$S" commit -q --allow-empty -m "x47: trial release 6, unsigned" &&
  sg -C "$S" tag -a -m "X47 trial v0.0.6, unsigned" v0.0.6 || setup_failed "v0.0.5 and v0.0.6"
sg -C "$S" log --oneline --decorate -7 | cut -c1-120
sg clone -q --bare --no-local "$S" "$W/all.git" && sg -C "$W/all.git" tag v0.0.7 'v0.0.4^{commit}' ||
  setup_failed "the all-tags copy"
sg init -q --bare "$W/stage.git" &&
  sg -C "$W/stage.git" fetch -q --no-tags "$S" 'refs/tags/v0.0.1:refs/tags/v0.0.1' 'refs/tags/v0.0.2:refs/tags/v0.0.2' &&
  sg -C "$W/stage.git" update-ref refs/heads/main 'v0.0.2^{commit}' &&
  sg -C "$W/stage.git" symbolic-ref HEAD refs/heads/main || setup_failed "the staging repository"
stage_tags() { sg -C "$W/stage.git" fetch -q --no-tags "$S" "$@"; }
echo "the staging repository's tags: $(sg -C "$W/stage.git" tag -l | tr '\n' ' ')"
cp "$K/x47-signers" "$HB/x47-release-signer"
endstep

step "3a. the staging copy (home b): its first install, its tag's check and refusals"
c "$HB" "S-P1 the person's clone of v0.0.1" "git clone --branch v0.0.1 $W/stage.git ~/agent-warehouse"
c "$HB" "S-P2 v0.0.1 checked against the trial's signers line" \
  "cd ~/agent-warehouse && git $PIN -c gpg.ssh.allowedSignersFile=\$HOME/x47-release-signer verify-tag v0.0.1"
for t in v0.0.5 v0.0.6 v0.0.7; do
  c "$HB" "S-P2 $t refused? (v0.0.5 a stranger's key, v0.0.6 unsigned, v0.0.7 lightweight)" \
    "git -C $W/all.git $PIN -c gpg.ssh.allowedSignersFile=\$HOME/x47-release-signer verify-tag $t"
done
c "$HB" "S-P3 the first install: ./aw install --from ." "cd ~/agent-warehouse && ./aw install --from ." \
  --limit=$LIMIT_INSTALL
state "$HB"
c "$HB" "S-P4 aw --version" "aw --version"
endstep

step "3b. the staging copy (home b): refusals, --newer, an update --without mcp, --rollback"
stage_tags 'refs/tags/v0.0.3:refs/tags/v0.0.3' 'refs/tags/v0.0.4:refs/tags/v0.0.4' 'refs/tags/v0.0.5:refs/tags/v0.0.5' \
  'refs/tags/v0.0.6:refs/tags/v0.0.6'
echo "the staging repository's tags: $(sg -C "$W/stage.git" tag -l | tr '\n' ' ')"
c "$HB" "R1 aw install (the newest tag, v0.0.6, is unsigned)" "aw install"
state "$HB"
c "$HB" "R2 aw install --version v0.0.5 (a stranger's key)" "aw install --version v0.0.5"
state "$HB"
c "$HB" "R2b aw install --version v0.0.9 (no such tag)" "aw install --version v0.0.9"
sg -C "$W/stage.git" tag -d v0.0.3 v0.0.4 v0.0.5 v0.0.6 > /dev/null
echo "the staging repository's tags: $(sg -C "$W/stage.git" tag -l | tr '\n' ' ')"
c "$HB" "R3 aw install --newer" "aw install --newer"
c "$HB" "R4 aw install --without mcp (the update to v0.0.2, the agents' server left out)" "aw install --without mcp" \
  --limit=$LIMIT_INSTALL
state "$HB"
envlook "$HB" v0.0.2
c "$HB" "R5 aw --version" "aw --version"
c "$HB" "R6 aw install --rollback" "aw install --rollback"
state "$HB"
c "$HB" "R6b aw --version" "aw --version"
c "$HB" "R7 aw install --rollback (none older kept)" "aw install --rollback"
state "$HB"
c "$HB" "R8 aw install (v0.0.2 the newest, kept: taken back with no fetch)" "aw install"
state "$HB"
c "$HB" "R9 aw install --newer --rollback" "aw install --newer --rollback"
endstep

step "3c. the staging copy (home b): install refused while another install syncs"
stage_tags 'refs/tags/v0.0.3:refs/tags/v0.0.3'
echo "the staging repository's tags: $(sg -C "$W/stage.git" tag -l | tr '\n' ' ')"
D=$HB/.local/share/agent-warehouse
mkdir -p "$W/cold-j1"
c "$HB" "J1 aw install (to v0.0.3, uv's cache empty so that its sync lasts), in the background" "aw install" \
  "UV_CACHE_DIR=$W/cold-j1" --limit=$LIMIT_INSTALL > "$W/j1.out" 2>&1 &
j1=$!
i=0
seen=""
while [ "$i" -lt 3000 ]; do
  if ls -d "$D"/releases/.v0.0.3.* > /dev/null 2>&1 || { [ -d "$D/releases/v0.0.3" ] && [ ! -e "$D/releases/v0.0.3/release.json" ]; }; then
    seen=$i
    break
  fi
  kill -0 "$j1" 2> /dev/null || break
  sleep 0.01
  i=$((i + 1))
done
echo "[J1 under way after ~${seen:-no} polls of 10 ms: $(ls -A "$D/releases" | tr '\n' ' '); alive: $(kill -0 "$j1" 2> /dev/null && echo yes || echo no)]"
c "$HB" "J2 a second aw install while J1 runs" "aw install"
c "$HB" "J3 aw install --rollback while J1 runs" "aw install --rollback"
c "$HB" "J4 aw install --newer while J1 runs" "aw install --newer"
echo "[J1 alive after J2 to J4: $(kill -0 "$j1" 2> /dev/null && echo yes || echo no)]"
wait "$j1"
cat "$W/j1.out"
state "$HB"
endstep

step "3d. the staging copy (home b): the install with the network cut"
stage_tags 'refs/tags/v0.0.4:refs/tags/v0.0.4'
echo "the staging repository's tags: $(sg -C "$W/stage.git" tag -l | tr '\n' ' ')"
if [ "$OS" = Darwin ] && [ -x /usr/bin/sandbox-exec ]; then
  for profile in '(version 1)(allow default)(deny network-outbound (remote ip "*:*"))' \
    '(version 1)(allow default)(deny network-outbound (remote ip))' \
    '(version 1)(allow default)(deny network-outbound)' '(version 1)(allow default)(deny network*)'; do
    printf '%s\n' "$profile" > "$W/nonet.sb"
    if ! /usr/bin/sandbox-exec -f "$W/nonet.sb" /usr/bin/true 2> "$W/sb.err"; then
      echo "[profile $profile: refused by sandbox-exec: $(tail -1 "$W/sb.err")]"
      continue
    fi
    if /usr/bin/sandbox-exec -f "$W/nonet.sb" /usr/bin/curl -sS -m 15 -o /dev/null https://pypi.org/simple/ 2> "$W/sb.err"; then
      echo "[profile $profile: curl still reached PyPI under it]"
      continue
    fi
    echo "[profile $profile: curl refused under it: $(tail -1 "$W/sb.err")]"
    SB=$W/nonet.sb
    break
  done
fi
echo "[the cut by sandbox-exec: ${SB:-none here}]"
# shellcheck disable=SC2086
c "$HB" "O0 the environment's cut: curl to PyPI and git ls-remote of GitHub under it" \
  "curl -sS -m 15 -o /dev/null https://pypi.org/simple/; echo \"[curl \$?]\"; git ls-remote https://github.com/astral-sh/uv HEAD; echo \"[git \$?]\"" $CUT
cs "$HB" "O0s the sandbox's cut: the same, and a local git" \
  "curl -sS -m 15 -o /dev/null https://pypi.org/simple/; echo \"[curl \$?]\"; git ls-remote https://github.com/astral-sh/uv HEAD; echo \"[git \$?]\"; git -C $W/stage.git tag -l | tr '\n' ' '; echo \"[local git \$?]\""
mkdir -p "$W/cold-o1" "$W/cold-o1s"
# shellcheck disable=SC2086
c "$HB" "O1 aw install --version v0.0.4, the environment's cut, uv's cache empty" "aw install --version v0.0.4" \
  $CUT "UV_CACHE_DIR=$W/cold-o1" --limit=$LIMIT_INSTALL
state "$HB"
cs "$HB" "O1s aw install --version v0.0.4, the sandbox's cut, uv's cache empty" "aw install --version v0.0.4" \
  "UV_CACHE_DIR=$W/cold-o1s" --limit=$LIMIT_INSTALL
state "$HB"
echo "[the empty caches after: $(find "$W/cold-o1" -type f | wc -l | tr -d ' ') and $(find "$W/cold-o1s" -type f | wc -l | tr -d ' ') files]"
cs "$HB" "O2 aw install (to v0.0.4), the sandbox's cut, uv's own cache, no UV_OFFLINE" "aw install" --limit=$LIMIT_INSTALL
state "$HB"
cs "$HB" "O3 aw install --newer, cut" "aw install --newer"
cs "$HB" "O4 aw install, cut, nothing newer" "aw install"
c "$HB" "O5 aw --version" "aw --version"
endstep

# ---------------------------------------------------------------------------------------------------------------------
step "4. the end"
rm -f "$K/x47-test" "$K/x47-stranger" "$K/x47-p2-stranger"
echo "[the trial's keys left: $(ls "$K" | tr '\n' ' ')(public halves and the signers line only)]"
echo "[processes of the trial's homes still running: $(ps -axo pid=,command= | grep -e "$HA" -e "$HB" -e "$HC" | grep -v grep | cut -c1-120 | tr '\n' ';')]"
for h in "$HA" "$HB" "$HC"; do state "$h"; done
endstep
echo
echo "X47-CASES: label, exit, seconds"
awk -F'\t' '{ printf "X47-CASE %-100s exit %-5s %7s s\n", $1, $2, $3 }' "$X47_CASES"
echo "X47-MACOS-DONE"
