# The Claude terminal of the window code opens (aw code's): fixed
# text, copied to the VM unchanged into the helpers' directory of code's
# own directory there, and run by the editor's task as
# `bash -l <this file> <$1> ... <$13>`, or with the program as one more. Anything variable is an argument, never
# script text. The arguments, in order: what to say without claude; the line a
# sign-in here ends with where the claude_code role's path unit watches for the
# login, and so starts Remote Control, and the line where nothing does; that
# unit's file; GitHub's line, empty to leave GitHub alone; the git protocol and
# the scopes for gh, empty for gh's own alone, the protocol empty where aw code
# held the device flow back at GitHub's ten (GitHub's line then the one said in
# its place); the VM's name; the session notes' helper, their path, the
# Remote Control unit and the time zone, the helper empty without notes -
# reached by shift; aw, where 14 are given, which every line here names
# whether given or not, and the host's flag it ends with, where 15 are (aw
# code's task gives both); and --session, empty without one, read
# first as the last argument. Under the new engine's task the device flow
# starts only where the go aw code leaves beside this file (github-go) once
# its count passed was under 15 minutes old by this machine's clock when the
# script started, and is still there. As the flow starts the go becomes the
# flow's own mark (github-flow, linked, never over another, then touched;
# none where that is a link or no file), which every count reads as a sign-in
# under way while its code lives and only this script removes, once the flow
# ends, where it still holds the go's ID: a go serves one flow, so a window
# reopened after that flow started, or 15 minutes after its go was written,
# starts none, since each counts against the ten GitHub keeps, and says the
# login line instead; nor does a second window of the VM while the first's
# flow mark is under its bound (930 seconds, the count's).
#
# A login shell, because tasks start non-login shells and claude is on the
# login PATH only. `claude auth status` exits non-zero until the VM is signed
# in, by claude.ai or by an API key; `claude auth login` is the browser flow,
# and the browser is the one on this machine, through the BROWSER helper VS
# Code Server sets in every terminal it starts. A sign-in that fails says how
# to try again, and stops. Then GitHub, when $5 says so (github_projects_auth,
# and not the token method) and gh is there but not signed in to github.com:
# read from gh's status as JSON alone (gh 2.81.0's text prints most of a GitHub
# App's token), the active github.com account's check passed, never another
# host's or a stale second account's. Under the GitHub App opt-in aw code holds
# the device flow back, $5 the mint's line (the protocol empty). gh's device
# flow runs with no terminal of its own so that it prints the code and the page
# at once and asks nothing - stdin closed, its output read line by line - with
# the page opened on this machine through that same BROWSER helper and the code
# printed on a line of its own to copy (a Remote-SSH terminal passes no
# clipboard escape through). The code is the seventh word of gh's line, read by
# word. Ctrl-C skips it: the trap keeps bash alive while gh and the read loop
# end, and claude starts as after a sign-in that failed. Then gh is made git's
# credential helper, so a push from this terminal works at once; the private
# repositories still take the deploy that $5 names, and a sign-in that
# fails does not keep Claude from starting. pipefail, so that gh's exit status
# survives the read loop.
#
# After a sign-in that succeeded here, Claude's or gh's, the notes' helper runs
# once more in the background, refresh-only: it ran as the window opened and
# wrote "not signed in", and the preview follows the file. It ignores Ctrl-C,
# which in this terminal is meant for claude, and prints nothing here.
#
# With --session, claude --resume continues that one session, copied from this
# machine, under its own ID - never a fork, which every reload would start
# afresh from the copy - and nothing else: a resume that fails says why and
# starts no other claude. Otherwise --continue picks the folder's latest
# conversation up: a task terminal does not survive a window reload, after
# which the task runs again, so without it a reload would end the conversation
# (/clear starts a fresh one). Where there is none to continue - a VM nobody
# has talked to Claude on yet, whose only session may be Remote Control's -
# a fresh claude starts: --continue is run only where Claude Code holds a
# transcript of the folder, filed under its path with every character but a
# letter or a digit made a dash (both the path as walked and as it really is).
# Never --continue on the chance: in a folder not yet trusted, Claude Code asks
# the trust question first and says "No conversation found to continue" only
# after the answer, so the run that has to ask it would end with no claude.
# Where Claude Code may file the folder otherwise - a path with a character
# outside ASCII, or a name longer than 200 characters - --continue is run as
# before. A --continue that fails within its first seconds still starts
# a fresh claude (Claude Code 2.1 exits 1 at once with nothing to continue);
# one that ran and then failed is not started again. A copy of this machine's
# sessions never answers --continue: it is filed under the folder name it has
# here, not the checkout's.
#
# No exec, so the script ends with exit 0 whatever claude did, and a stop ends
# with exit 0 too: on a non-zero exit VS Code prints the whole command line,
# messages included, under the line that matters. The last argument is read
# with a for loop, which leaves its variable at the last word.
set -o pipefail
for resume; do :; done
program=aw
engine=
host=
go=
fresh=
flow=
id=
n=0
for word; do
  n=$((n + 1))
  if [ "$#" -ge 14 ] && [ "$n" -eq 13 ] && [ "$word" = aw ]; then engine=1; fi
  if [ "$#" -ge 15 ] && [ "$n" -eq 14 ]; then host=$word; fi
done
# Whether $1 is a file, no link, last written under $2 seconds ago by this machine's clock (date -r reads a file's
# time with GNU's, uutils' and BSD's date alike).
young() {
  [ -f "$1" ] && [ ! -L "$1" ] && t=$(date -r "$1" +%s 2>/dev/null) && [ $(($(date +%s) - t)) -lt "$2" ]
}
if [ -n "$engine" ]; then
  go=$(dirname -- "$0")/github-go
  flow=$(dirname -- "$0")/github-flow
  ! young "$go" 900 || fresh=1
fi
if ! command -v claude >/dev/null 2>&1; then
  printf '%s\n' "$1"
  exit 0
fi
if ! claude auth status >/dev/null 2>&1; then
  printf '%s\n' "Signing in to Claude first. Your browser opens the sign-in page; if it shows a code, paste it here."
  if ! claude auth login; then
    printf '%s\n' 'Not signed in to Claude. To try again, reload the window or run "Tasks: Run Task", Claude.'
    exit 0
  fi
  if [ -e "$4" ]; then said=$2; else said=$3; fi
  [ -z "$said" ] || printf '%s\n' "$said"
  refresh=1
fi
# Whether gh's active github.com account is signed in, its check passed: its entry in gh's status as JSON, which gh
# writes with its state first and whether it is active next, white space or none between.
gh_signed_in() {
  signed='\{[[:space:]]*"state":[[:space:]]*"success",[[:space:]]*"active":[[:space:]]*true'
  [[ $(gh auth status --hostname github.com --json hosts 2>/dev/null) =~ $signed ]]
}
# gh's device flow over the git protocol, with the scopes asked for on top of gh's own, none by default.
gh_login() {
  if [ -n "$2" ]; then
    gh auth login -h github.com -p "$1" -w -s "$2" --skip-ssh-key
  else
    gh auth login -h github.com -p "$1" -w --skip-ssh-key
  fi
}
# A flow mark under its bound (the count's WAIT) by this machine's clock: another window's flow under way.
flowing() {
  young "$flow" 930
}
# The go taken as this flow's mark, never over another: hard-linked to the flow mark's name, which fails where one is
# there (-n: a link there is not followed), then removed once the name is that file; a flow mark past its bound is
# removed first, while it still holds the ID it was read with.
taken() {
  id=$(head -n 1 -- "$go" 2>/dev/null) && [ -n "$id" ] || return 1
  if [ -L "$flow" ] || { [ -e "$flow" ] && [ ! -f "$flow" ]; }; then return 1; fi
  if [ -f "$flow" ] && old=$(head -n 1 -- "$flow" 2>/dev/null) && ! flowing; then
    [ "$(head -n 1 -- "$flow" 2>/dev/null)" != "$old" ] || rm -f -- "$flow"
  fi
  ln -n -- "$go" "$flow" 2>/dev/null && [ -f "$flow" ] && [ ! -L "$flow" ] && rm -f -- "$go"
}
if [ -z "$5" ] || ! command -v gh >/dev/null 2>&1 || gh_signed_in; then
  :
elif [ -z "$6" ]; then
  printf '%s\n' "$5"
elif [ -n "$go" ] && [ -n "$fresh" ] && flowing; then
  printf '%s %s\n' "Not signed in to GitHub, and a GitHub sign-in is under way in another window of this VM, so none" \
    "starts here. From your machine: $program login $8 --only github$host"
elif [ -n "$go" ] && { [ -z "$fresh" ] || ! taken; }; then
  printf '%s %s\n' "Not signed in to GitHub, and no sign-in starts here but in the 15 minutes after $program code opens" \
    "this window, which counts it against the ten GitHub keeps. From your machine: $program login $8 --only github$host"
else
  printf '%s %s\n' "Signing in to GitHub next, so that git push and gh work here; Ctrl-C skips this." \
    "Your browser opens github.com/login/device; enter the code below there."
  trap ':' INT
  [ -z "$flow" ] || touch -c -- "$flow"
  if gh_login "$6" "$7" </dev/null 2>&1 | while IFS= read -r line; do
      case "$line" in
        *"one-time code: "*)
          read -r _ _ _ _ _ _ code <<<"$line"
          printf '\n    %s\n\n' "$code"
          [ -z "$BROWSER" ] || "$BROWSER" https://github.com/login/device >/dev/null 2>&1 || true ;;
        *"Logged in as"*|*"failed to authenticate"*) printf '%s\n' "$line" ;;
      esac
    done && gh auth setup-git -h github.com; then
    printf '%s\n' "$5"
    refresh=1
  else
    printf '%s\n' "Not signed in to GitHub. From your machine: $program login $8 --only github$host"
  fi
  [ -z "$flow" ] || [ -L "$flow" ] || [ "$(head -n 1 -- "$flow" 2>/dev/null)" != "$id" ] || rm -f -- "$flow"
fi
trap - INT
if [ -n "$refresh" ] && [ -n "$9" ]; then
  vm=$8
  shift 8
  ( trap '' INT; bash "$1" "$2" "$vm" "$3" "$4" refresh-only ) </dev/null >/dev/null 2>&1 &
fi
if [ -n "$resume" ]; then
  claude --resume "$resume"
  exit 0
fi
earlier=
config=$CLAUDE_CONFIG_DIR
[ -n "$config" ] || config=$HOME/.claude
for here in "$(pwd -P)" "$PWD"; do
  name=$(printf '%s' "$here" | tr -c 'A-Za-z0-9' '-')
  wide=$(printf '%s' "$here" | LC_ALL=C tr -d '\000-\177')
  size=$(printf '%s' "$name" | wc -c)
  if [ -n "$wide" ] || [ $((size)) -gt 200 ]; then
    earlier=1
  fi
  for transcript in "$config/projects/$name"/*.jsonl; do
    [ ! -e "$transcript" ] || earlier=1
    break
  done
done
if [ -z "$earlier" ]; then
  claude
  exit 0
fi
started=$SECONDS
claude --continue
continued=$?
if [ "$continued" -ne 0 ] && [ $((SECONDS - started)) -lt 5 ]; then
  claude
fi
exit 0
