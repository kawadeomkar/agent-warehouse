#!/bin/sh
# Stand-in for gh: the auth commands layer 2's github-auth and the terminal
# aw code opens run, and nothing else. The login is a file in the calling
# user's home, so each user has their own, as with gh. Used by the unit
# tests' stand-in machines, ahead of any gh on their PATH.
#
# Seeding a state: write the token to $HOME/.config/gh/fake-token; a file
# fake-source beside it is reported as the token's source (GH_TOKEN, say),
# fake-login as the account's login (default: molecule), and fake-old makes
# `auth status --json` fail the way a gh older than 2.81.0 does (printing the
# file's content instead, when it has any). The device flow (`auth login ...
# --web`) records its pid in fake-pid, prints what gh prints and then approves
# itself after fake-approve-after seconds (default 2). With fake-expire it
# instead gives up as gh does once its code has expired, after the number of
# seconds in that file (default 1) standing in for the code's fifteen minutes;
# with fake-no-code it prints an error (the file's content, or gh's own when
# GitHub cannot be reached) and no code; with fake-hang it prints nothing and
# waits until it is ended; with fake-quit it exits unapproved right after its
# page, saying nothing more; and fake-said is printed in place of its "Logged in
# as" line. With fake-two-accounts, `auth logout` without --user fails as gh
# does with two accounts on github.com and no terminal to ask which. With
# fake-unchecked the login's check never reached GitHub, and with fake-refused
# GitHub refused its token: both state "error", the first with Go's transport
# error and the second with GitHub's "HTTP 401", as gh 2.103.0 reports them
# offline and for a revoked token; with fake-timeout the check ran out of time,
# gh's third state "timeout", with Go's words for a deadline passed. A GitHub App installation's token (ghs_)
# is recorded as the App's bot, agent-warehouse-fake[bot], with no scopes key,
# as gh 2.81.0 and 2.107.0 record one (experiment X78). Every call is appended
# to calls.log there. A hosts.yml there that names no github.com holds no
# login, as gh reads it, fake-token or not. A token GitHub revoked, a line of
# the file FAKE_GH_REVOKED names (else fake-revoked there), which the unit
# tests' gh writes at a logout that revokes (tests/unit/aw_signins.py), is
# refused as GitHub refuses it (HTTP 401). `auth logout` takes --no-revoke.
#
# Faithful where it matters: the status JSON carries no token field (gh
# empties it without --show-token, and omits it), so the role has to read the
# token with `auth token`; signed out it exits 0 in JSON mode and 1 in text.
#
# GitHub itself, as experiment X34 met it, where FAKE_GITHUB (or a file
# fake-github in the state directory) names a folder that stands for GitHub:
# its tokens in github.json there, its clock the number in its file `now`
# when there is one. The device flow with --expiring then writes an expiring
# login, hosts.yml (refreshable_oauth_token), its expires_at anchored to the
# flow's start; `auth token` over such a login refreshes it only within ten
# minutes of that expiry and only where the state directory is writable
# (XDG_STATE_HOME/gh's refresh.lock), never on a 401; a refresh rotates both
# tokens, ends the old access token at once, anchors the new expiry to the
# request's start and rewrites hosts.yml in place; a spent refresh token is
# refused, exit 1, and the user's credential deleted from hosts.yml, leaving
# `<login>: {}`, every other token still working. An access token lives eight
# hours, and one past them answers as one a refresh ended: `auth status
# --json` says state error, HTTP 401, and exits 0; `api user` exits 1 with
# Bad credentials; run as `git` (a link of that name), ls-remote and push
# exit 128 with GitHub's words. GH_CONFIG_DIR, where set, is the state
# directory, as it is gh's config directory.
set -eu

# Waits the way gh does between polls: a TERM ends it at once, as it ends gh,
# rather than leaving a sleep behind.
nap() {
  sleep "$1" &
  nap_pid=$!
  trap 'kill "$nap_pid" 2>/dev/null; exit 143' TERM
  wait "$nap_pid"
  trap - TERM
}

state="${GH_CONFIG_DIR:-${HOME:?}/.config/gh}"
token_file="$state/fake-token"
mkdir -p "$state"
# gh reads its login from hosts.yml: one there that names no github.com holds none, whatever fake-token says.
if [ -e "$state/hosts.yml" ] && ! grep -q '^github\.com:' "$state/hosts.yml"; then rm -f "$token_file"; fi
printf '%s\n' "$*" >> "$state/calls.log"
login=$(cat "$state/fake-login" 2>/dev/null || echo molecule)
github="${FAKE_GITHUB:-$(cat "$state/fake-github" 2>/dev/null || true)}"

# GitHub's side, where FAKE_GITHUB names it: one verb and its words.
fake_github() {
  "${FAKE_GH_PYTHON:-python3}" -I - "$github" "$@" <<'PY'
import calendar, json, os, secrets, string, sys, time

github, verb, *words = sys.argv[1:]
LIFE, LEEWAY, REFRESH_LIFE = 28800, 600, 15724800
db_path = os.path.join(github, "github.json")
HOSTS = '''github.com:
    users:
        {login}:
            refreshable_oauth_token:
                access_token: {access}
                refresh_token: {refresh}
                expires_in: "28800"
                expires_at: "{expires}"
                refresh_token_expires_in: "15724800"
                refresh_token_expires_at: "{refresh_expires}"
    git_protocol: https
    user: {login}
'''
EMPTIED = '''github.com:
    users:
        {login}: {{}}
    git_protocol: https
    user: {login}
'''


def now():
    try:
        with open(os.path.join(github, "now")) as held:
            return float(held.read())
    except OSError:
        return time.time()


def load():
    try:
        with open(db_path) as held:
            return json.load(held)
    except OSError:
        return {"access": {}, "refresh": {}, "chains": 0}


def save(db):
    with open(db_path + ".new", "w") as held:
        json.dump(db, held)
    os.replace(db_path + ".new", db_path)


def stamp(at):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(at)) + ".%09dZ" % int(at % 1 * 1e9)


def parsed(said):
    return calendar.timegm(time.strptime(said[:19], "%Y-%m-%dT%H:%M:%S")) + float("0" + said[19:].rstrip("Z"))


def word(length):
    return "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(length))


def minted(db, chain, at):
    access, refresh = "gho_" + word(36), "ghr_" + word(76)
    db["access"][access] = {"issued": at, "ended": False, "chain": chain}
    db["refresh"][refresh] = {"spent": False, "chain": chain}
    return access, refresh


def live(token):
    held = load()["access"].get(token)
    return held is not None and not held["ended"] and now() < held["issued"] + LIFE


def field(text, name):
    for line in text.splitlines():
        key, _, value = line.strip().partition(": ")
        if key == name:
            return value.strip('"')
    return ""


def login_text(login, access, refresh, anchor):
    return HOSTS.format(
        login=login, access=access, refresh=refresh, expires=stamp(anchor + LIFE),
        refresh_expires=stamp(anchor + REFRESH_LIFE),
    )


def rewritten(path, text):
    with open(path, "r+") as held:
        held.write(text)
        held.truncate()


if verb == "now":
    print(now())
elif verb == "live":
    sys.exit(0 if live(words[0]) else 1)
elif verb == "mint":
    path, login, started = words
    db = load()
    db["chains"] += 1
    access, refresh = minted(db, db["chains"], now())
    save(db)
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as held:
        held.write(login_text(login, access, refresh, float(started)))
elif verb == "api-user":
    if not live(words[0]):
        print("gh: Bad credentials (HTTP 401)", file=sys.stderr)
        sys.exit(1)
    print(json.dumps({"login": words[1]}))
elif verb == "token":
    path, lock_dir = words
    start = now()
    with open(path) as held:
        text = held.read()
    access, refresh, login = field(text, "access_token"), field(text, "refresh_token"), field(text, "user")
    if not access:
        print("no oauth token found for github.com", file=sys.stderr)
        sys.exit(1)
    expires = parsed(field(text, "expires_at"))
    if start + LEEWAY >= expires:
        try:
            os.makedirs(lock_dir, 0o700, exist_ok=True)
            os.close(os.open(os.path.join(lock_dir, "refresh.lock"), os.O_WRONLY | os.O_CREAT, 0o600))
        except OSError:
            lock_dir = ""
        if lock_dir:
            db = load()
            presented = db["refresh"].get(refresh)
            if presented is None or presented["spent"]:
                print("the token for github.com has expired; please run 'gh auth login' to re-authenticate",
                      file=sys.stderr)
                rewritten(path, EMPTIED.format(login=login))
                sys.exit(1)
            presented["spent"] = True
            if access in db["access"]:
                db["access"][access]["ended"] = True
            access, refresh = minted(db, presented["chain"], start)
            save(db)
            rewritten(path, login_text(login, access, refresh, start))
            expires = start + LIFE
    print(access)
    print("This token will expire on %sZ, or may be revoked before that time as a result of an expected refresh."
          % stamp(expires)[:19], file=sys.stderr)
PY
}

if [ "${0##*/}" = git ]; then
  case "$*" in
    "ls-remote "*|"push "*)
      token=$(head -n 1 "$token_file" 2>/dev/null || true)
      if [ -n "$github" ] && [ -n "$token" ] && fake_github live "$token"; then
        printf '%s\tHEAD\n' 0000000000000000000000000000000000000000
        exit 0
      fi
      echo "remote: Invalid username or token. Password authentication is not supported for Git operations." >&2
      echo "fatal: Authentication failed for '${2:-}/'" >&2
      exit 128 ;;
    *)
      echo "stand-in git: unexpected arguments: $*" >&2
      exit 99 ;;
  esac
fi

case "$*" in
  "auth status --hostname github.com --json hosts")
    if [ -e "$state/fake-old" ]; then
      if [ -s "$state/fake-old" ]; then cat "$state/fake-old" >&2; else echo "unknown flag: --json" >&2; fi
      exit 1
    fi
    scopes='"scopes":"gist, read:org, repo",'
    case "$(head -n 1 "$token_file" 2>/dev/null || true)" in
      ghs_*) login="agent-warehouse-fake[bot]"; scopes= ;;
    esac
    refused=
    [ ! -e "$state/fake-refused" ] || refused=1
    revoked="${FAKE_GH_REVOKED:-$state/fake-revoked}"
    if [ -s "$token_file" ] && [ -e "$revoked" ] && grep -qxF -- "$(head -n 1 "$token_file")" "$revoked"; then
      refused=1
    fi
    if [ -n "$github" ] && [ -s "$token_file" ] && ! fake_github live "$(head -n 1 "$token_file")"; then
      refused=1
    fi
    failed=
    [ ! -e "$state/fake-unchecked" ] && [ ! -e "$state/fake-timeout" ] || failed=1
    if [ -s "$token_file" ] && { [ -n "$failed" ] || [ -n "$refused" ]; }; then
      checked=error
      if [ -e "$state/fake-unchecked" ]; then
        error='Get \"https://api.github.com/\": dial tcp: lookup api.github.com: no such host'
      elif [ -e "$state/fake-timeout" ]; then
        checked=timeout
        error='Get \"https://api.github.com/\": context deadline exceeded'
      else
        error='HTTP 401: Bad credentials (https://api.github.com/)'
      fi
      printf '{"hosts":{"github.com":[{"state":"%s","error":"%s","active":true,"host":"github.com",' "$checked" "$error"
      printf '"login":"%s","tokenSource":"%s/hosts.yml","gitProtocol":"https"}]}}\n' "$login" "$state"
    elif [ -s "$token_file" ]; then
      source=$(cat "$state/fake-source" 2>/dev/null || echo "$state/hosts.yml")
      printf '{"hosts":{"github.com":[{"state":"success","active":true,"host":"github.com","login":"%s",' "$login"
      printf '"tokenSource":"%s",%s"gitProtocol":"https"}]}}\n' "$source" "$scopes"
    else
      printf '{"hosts":{}}\n'
      echo "You are not logged into any GitHub hosts. To log in, run: gh auth login" >&2
    fi ;;
  "auth status")
    [ -s "$token_file" ] || exit 1 ;;
  "auth token --hostname github.com")
    if [ -n "$github" ] && [ -s "$state/hosts.yml" ]; then
      fake_github token "$state/hosts.yml" "${XDG_STATE_HOME:-$HOME/.local/state}/gh"
      exit 0
    fi
    [ -s "$token_file" ] || { echo "no oauth token found for github.com" >&2; exit 1; }
    cat "$token_file" ;;
  "auth login --hostname github.com --git-protocol https --with-token --insecure-storage")
    token=$(head -n 1)
    [ -n "$token" ] || { echo "error validating token: no token on stdin" >&2; exit 1; }
    [ "$token" != "bad-token" ] || { echo "error validating token: HTTP 401: Bad credentials" >&2; exit 1; }
    # A classic token with repo alone: gh asks one for read:org as well.
    case "$token" in ghp_repoonly*) echo "error validating token: missing required scope 'read:org'" >&2; exit 1 ;; esac
    printf '%s\n' "$token" > "$token_file"
    chmod 600 "$token_file" ;;
  "auth login --hostname github.com --git-protocol "*" --web --skip-ssh-key"*)
    echo "$$" > "$state/fake-pid"
    started=
    case " $* " in *" --expiring "*) [ -z "$github" ] || started=$(fake_github now) ;; esac
    if [ -e "$state/fake-no-code" ]; then
      if [ -s "$state/fake-no-code" ]; then
        cat "$state/fake-no-code" >&2
      else
        printf 'error connecting to api.github.com\ncheck your internet connection or https://githubstatus.com\n' >&2
      fi
      exit 1
    fi
    if [ -e "$state/fake-hang" ]; then
      nap 600
      exit 1
    fi
    echo "! Failed to copy one-time code to clipboard" >&2
    echo "  No clipboard utilities available. Please install xsel, xclip, wl-clipboard or Termux:API add-on for termux-clipboard-get/set." >&2
    echo "! First copy your one-time code: FAKE-C0DE"
    # The page gh names, which a VM's root could make any it likes (fake-page).
    page=$(cat "$state/fake-page" 2>/dev/null || echo https://github.com/login/device)
    echo "Open this URL to continue in your web browser: $page"
    # Its page its last word: what a failure then quotes of it (fake-quit).
    [ ! -e "$state/fake-quit" ] || exit 1
    if [ -e "$state/fake-expire" ]; then
      # gh polls until its own deadline, the code's lifetime, and says so.
      nap "$(grep . "$state/fake-expire" 2>/dev/null || echo 1)"
      echo "failed to authenticate via web browser: context deadline exceeded" >&2
      exit 1
    fi
    nap "$(cat "$state/fake-approve-after" 2>/dev/null || echo 2)"
    if [ -n "$started" ]; then
      fake_github mint "$state/hosts.yml" "$login" "$started"
    else
      printf '%s\n' "gho_device0000000000" > "$token_file"
      chmod 600 "$token_file"
    fi
    # gh's last word, which a later gh may put otherwise (fake-said).
    if [ -e "$state/fake-said" ]; then cat "$state/fake-said" >&2; else echo "✓ Logged in as $login" >&2; fi ;;
  "auth logout --hostname github.com"|"auth logout --hostname github.com --user "*|"auth logout --hostname github.com --no-revoke")
    if [ -e "$state/fake-two-accounts" ] && [ "${5:-}" != --user ]; then
      echo 'unable to determine which account to log out of, please specify `--hostname` and `--user`' >&2
      exit 1
    fi
    rm -f "$token_file" "$state/fake-source" ;;
  "auth setup-git --hostname github.com")
    [ -s "$token_file" ] || { echo "You are not logged into any GitHub hosts." >&2; exit 1; }
    for host in github.com gist.github.com; do
      git config --global --unset-all "credential.https://$host.helper" || true
      git config --global --add "credential.https://$host.helper" ""
      git config --global --add "credential.https://$host.helper" "!$0 auth git-credential"
    done ;;
  "api user")
    [ -n "$github" ] || { echo "stand-in gh: unexpected arguments: $*" >&2; exit 99; }
    fake_github api-user "$(head -n 1 "$token_file" 2>/dev/null || true)" "$login" ;;
  "auth git-credential get")
    [ -s "$token_file" ] || exit 1
    printf 'username=x-access-token\npassword=%s\n' "$(cat "$token_file")" ;;
  *)
    echo "stand-in gh: unexpected arguments: $*" >&2
    exit 99 ;;
esac
