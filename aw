#!/bin/sh
# aw, the new engine's command line, from this checkout (§16.3): ./aw <verb> ..., or aw
# with a link to this file in a folder on PATH. aw help lists its verbs.
#
# It finds its checkout from its own path, every link to it followed and every folder by its physical path, and never
# from the working directory, so no justfile or checkout found upward ever runs in its place. It asks tools/env-run,
# from the checkout's own folder as every caller of it does, which Python environment the checkout runs - a virtualenv
# of your own (PYTHON, or python3 where it is one), else the checkout's own, which uv makes in the checkout's folder
# outside it - or, for an activated virtualenv, tells the same answer with no Python started (told) - and runs tools/aw
# with that Python by its absolute path, isolated (-I), with the words as typed. The folder you run it from decides
# one thing alone: started in another repository, as tools/check started tells it, or in a folder it cannot read,
# python3 on PATH, which may be that project's virtualenv, is never run or taken. Not a version manager's choice there decides it, nor a module there.
#
# install_env is install's one home: the environment, from uv.lock, and git's pre-commit hook; just install calls aw
# install. It runs in three cases and no other: by itself, once, where the checkout's own
# environment does not exist yet, which no run can be under way from (said on standard error, before the program, with
# the folder it has one in where only XDG_DATA_HOME moved it), where for aw install the step syncs it no second time
# (AGENT_WAREHOUSE_ENV_MADE, which the launcher alone sets), but for a first install (install --from) with PYTHON
# unset, which makes none and runs on uv's own Python, decided before python3 is asked anything (first), so that no
# virtualenv of yours, activated or first on PATH, runs it: uv python find --system (first_python), so that none
# VIRTUAL_ENV names or a .venv above the folder holds is taken, CONDA_PREFIX unset, which uv would run to ask, and where
# uv has none, uv python install --no-bin, so that nothing but the launcher is put in ~/.local/bin, each run in the
# checkout's folder, so that no uv.toml or [tool.uv] of the folder aw was started in configures it; a start it cannot
# read (unread) is refused as for any verb;
# for aw install --lock, which writes uv.lock and needs no environment, handing uv lock the Python pick chose, else one
# of uv's own, and its environment, so that uv never searches PATH for one nor takes one an exported variable of uv's
# names; and for --install-env, the one word of the
# launcher's own, which aw install's run passes it as a child that carries its job's marker (AGENT_WAREHOUSE_JOB). It
# never installs into a virtualenv of your own unasked: where one lacks the packages, the program names aw install.
# It writes the bytecode of the environment (uv's UV_COMPILE_BYTECODE) and of the checkout's lib/claude_vm
# (tools/bytecode.py, by the environment's Python), so that no read after it compiles (§16.3). No Galaxy
# collection is installed (the engine needs none), and a virtualenv of yours below Python 3.13,
# pyproject.toml's floor, is refused before uv starts, in just install's sentence. Where aw on PATH is not this launcher, it says in one line
# how to put it there, making the folder ~/.local/bin where it is missing, and writes nothing outside the checkout.
#
# The program is told how a person runs it again, AGENT_WAREHOUSE_STARTED_AS, for every command line it prints: aw where
# aw on PATH is this launcher, else what was typed to start it (./aw); and the launcher's own sentences that say what to
# run say it the same way, quoted as the program's printer quotes a word. Every line it says, a path or the program in
# it, goes through printf '%s\n', never echo, whose backslashes dash and macOS's sh read as escapes: a folder named with
# \n, \t or \c in it would be said as another path, or cut. It is never handed a job's marker it inherited:
# AGENT_WAREHOUSE_JOB is unset before anything but a checkout's --install-env, which reads it, so the program's own
# environment, as the system shows it, carries none, and nor does anything it starts.
set -eu

# The Python version the checkout's own environment runs on, which CI's runs on too (.github/actions/setup):
# tests/unit/test_justfile.py holds the two to one.
managed_python=3.14

self=$0
case $self in */*) ;; *) self=./$self ;; esac
started=$self
while [ -L "$self" ]; do
  link=$(readlink -- "$self")
  case $link in /*) self=$link ;; *) self=$(dirname -- "$self")/$link ;; esac
done
# -P: a folder on the way that is a link is its target, as the kernel read the links above, so <link>/.. is the
# target's parent and never the folder the text names.
checkout=$(CDPATH='' cd -P -- "$(dirname -- "$self")" && pwd -P)
launcher=$checkout/${self##*/}
uv=${UV:-uv}
# A copy of this file outside its checkout finds none of the tools it runs: said in one sentence, never in the shell's
# words for a command not found.
if ! [ -f "$checkout/tools/env-run" ] || ! [ -f "$checkout/tools/aw" ]; then
  printf '%s\n' "error: $launcher is a copy of aw outside its checkout, so it finds none of the checkout's tools: link to the aw at the top of your checkout with ln -s, never copy it" >&2
  exit 1
fi
# A release aw install made, told as fleet/paths.py's kind tells one (its release.json, its real path
# <data>/releases/<tag>, <data> named agent-warehouse), runs as ~/.local/bin/aw runs it: its own .venv, whole where its
# stamp is, on its tools/aw, with no job's marker it inherited. It never makes a checkout's environment or writes git's
# hook there (§16.3).
releases=${checkout%/*}
data=${releases%/*}
if [ -f "$checkout/release.json" ] && [ "${releases##*/}" = releases ] && [ "${data##*/}" = agent-warehouse ]; then
  unset AGENT_WAREHOUSE_JOB AGENT_WAREHOUSE_ENV_MADE
  if [ -f "$checkout/.venv/aw-synced" ] && [ -x "$checkout/.venv/bin/python" ]; then
    exec "$checkout/.venv/bin/python" -I "$checkout/tools/aw" "$@"
  fi
  printf '%s\n' "error: $checkout is a release aw install made, and its environment, $checkout/.venv, is not whole, so it is not run: run the installed program, ~/.local/bin/aw, whose aw install syncs the release it runs again" >&2
  exit 1
fi

# A file's physical path, every link to it followed and its folder by its physical path, as the launcher's own is
# found above; empty where its folder cannot be entered.
physical() {
  file=$1
  while [ -L "$file" ]; do
    link=$(readlink -- "$file")
    case $link in /*) file=$link ;; *) file=$(dirname -- "$file")/$link ;; esac
  done
  dir=$(CDPATH='' cd -P -- "$(dirname -- "$file")" 2>/dev/null && pwd -P) || return 0
  printf '%s/%s\n' "$dir" "${file##*/}"
}

# How a person runs this launcher again: aw where aw on PATH is this launcher, else what was typed to start it.
started_as() {
  onpath=$(command -v aw 2>/dev/null) || onpath=
  case $onpath in
  /*) if [ "$(physical "$onpath")" = "$launcher" ]; then
    printf '%s\n' aw
    return
  fi ;;
  esac
  printf '%s\n' "$started"
}

# A word quoted for a POSIX shell and zsh as shlex.quote quotes one: between single quotes, each ' of its own written
# '"'"'.
quoted() {
  printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\"'\"'/g")"
}

# A word as one word of a line a person pastes, as the program's printer writes one (schema/printer.py's quoted): bare
# where every POSIX shell and zsh read it back as it is - shlex.quote's safe characters, spelled out so that no locale
# widens them, and not = first, which zsh expands to a command's path - and quoted otherwise.
word() {
  case $1 in
  '' | =* | *[!abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789@%+=:,./_-]*) quoted "$1" ;;
  *) printf '%s' "$1" ;;
  esac
}

# The program as a person runs it again, as one word of a line: aw, or what was typed, as the program says it.
program() {
  word "$(started_as)"
}

# A virtualenv of your own, told with no Python started, where its files say what pick's questions would answer: the
# python3 the shell finds in the checkout's folder, or PYTHON, is an absolute path to a link to a program, no script, a
# pyvenv.cfg is where Python itself looks for one and names a base Python's folder that is there, and no variable is set
# that moves where Python finds itself. Anything else is asked (§16.3).
told() {
  [ -z "${PYTHONHOME:-}${PYTHONPATH:-}${PYTHONEXECUTABLE:-}${__PYVENV_LAUNCHER__:-}" ] || return 1
  named=${PYTHON:-python3}
  python=$(cd "$checkout" && command -v "$named") || return 1
  venv=${python%/*}
  venv=${venv%/*}
  case $python in /*) ;; *) return 1 ;; esac
  [ -L "$python" ] && [ -f "$venv/pyvenv.cfg" ] && [ -r "$venv/pyvenv.cfg" ] || return 1
  base=
  while IFS= read -r line; do
    case $line in "home = /"*) base=${line#home = } && break ;; esac
  done <"$venv/pyvenv.cfg"
  [ -d "$base" ] || return 1
  { IFS= read -r line <"$python"; } 2>/dev/null || return 1
  case $line in '#!'*) return 1 ;; esac
  kind=own
}

# Whether aw was started in another repository, outside the checkout's folder, where python3 on PATH is that project's
# virtualenv, never taken: asked only where PYTHON is unset, which python3 could then be, and once, from the checkout's
# folder as tools/env-run is, as tools/check started tells it (elsewhere). A start it cannot read, gone or not to be
# entered (unread), as the launcher finds it itself - a pwd -P that fails, or answers no absolute path, as dash does
# for a folder gone before it started - may be another repository's, so it is elsewhere here too: nothing on PATH
# runs there. A tools/check that does not answer tells nothing (unknown).
where=
unread() {
  ! start=$(pwd -P 2>/dev/null) || [ "${start#/}" = "$start" ] || ! (cd "$start") 2>/dev/null
}

elsewhere() {
  [ -z "${PYTHON:-}" ] || return 1
  if [ -z "$where" ]; then
    if unread; then
      where=unread
    else
      where=$( (cd "$checkout" && tools/check started "$start") 2>/dev/null) || where=unknown
    fi
  fi
  case $where in
  elsewhere | unread) return 0 ;;
  esac
  return 1
}

# §16.3
first_install() {
  verb=
  from=
  for word in "$@"; do
    case $word in
    --from | --from=*) from=1 ;;
    -*) ;;
    *) [ -n "$verb" ] || verb=$word ;;
    esac
  done
  [ "$verb" = install ] && [ -n "$from" ]
}

# §16.3
first_python() {
  (cd "$checkout" && command -v "$uv") >/dev/null 2>&1 || {
    printf '%s\n' "error: no $uv: install uv (https://docs.astral.sh/uv/getting-started/installation/), or name it with UV=" >&2
    exit 1
  }
  unset UV_PYTHON UV_INTERNAL__PARENT_INTERPRETER CONDA_PREFIX
  if ! python=$(cd "$checkout" && UV_PYTHON_DOWNLOADS=never "$uv" python find --managed-python --system "$managed_python" 2>/dev/null); then
    (cd "$checkout" && UV_PYTHON_DOWNLOADS=automatic "$uv" python install --no-bin "$managed_python") >&2
    python=$(cd "$checkout" && UV_PYTHON_DOWNLOADS=never "$uv" python find --managed-python --system "$managed_python")
  fi
}

# §16.3
first() {
  [ -z "${PYTHON:-}" ] || return 1
  first_install "$@" || return 1
  which=$(cd "$checkout" && tools/env-run --started=elsewhere --which) || return 1
  case $which in
  "managed /"*) own=${which#managed } ;;
  "managed "*) own=$checkout/${which#managed } ;;
  *) return 1 ;;
  esac
  ! [ -x "$own" ] || return 1
  ! unread
}

# Which environment the checkout runs, asked from the checkout's own folder - a version manager picks python3 by the
# folder it is run in, and python puts that folder first on sys.path - as tools/env-run --which says it there: $kind,
# own or managed, $named the Python it names, and $python that Python by its absolute path. A Python of your own is
# asked there which interpreter it is, so that the one run is the one tools/env-run found there, whatever the folder
# aw is run from: a bare name, a relative path (the checkout's, as for just) or a version manager's shim alike. Empty
# where it cannot be run. Started in another repository, python3 is neither told, run nor taken (elsewhere, asked
# first), as tools/env-run --started=elsewhere takes none: the checkout's own.
pick() {
  if elsewhere; then
    which=$(cd "$checkout" && tools/env-run --started=elsewhere --which)
  elif told; then
    return 0
  else
    which=$(cd "$checkout" && tools/env-run --which)
  fi
  kind=${which%% *}
  named=${which#* }
  python=$named
  # The checkout's own environment named by a relative path (a relative XDG_DATA_HOME) is the checkout's, as a relative
  # PYTHON is, never the working folder's.
  case $kind:$named in
  managed:/*) ;;
  managed:*) python=$checkout/$named ;;
  esac
  if [ "$kind" = own ]; then
    python=$(cd "$checkout" && "$named" -I -c 'import sys; print(sys.executable)' 2>/dev/null) || python=
    # One found by a relative folder on PATH says so: the checkout's, as a relative PYTHON is.
    case $python in '' | /*) ;; *) python=$checkout/$python ;; esac
  fi
}

# The floor, pyproject.toml's requires-python, before uv starts, as the Python named says its version (the first line:
# "Python 3.12.7"), in just install's sentence: below 3.13 is 0.x to 3.9.x, 3.10.x, 3.11.x and 3.12.x. Before
# tools/env-run --bin, which refuses it too, but naming just install where this names the program.
floor() {
  version=$("$named" --version 2>&1 | sed -n 1p)
  case $version in
  "Python "[0-2].* | "Python 3."[0-9].* | "Python 3.1"[0-2].*)
    printf '%s\n' "error: [$named] is $version, and this project needs Python 3.13 or later, as its program aw and ansible-core 2.22 do: make a virtualenv of Python 3.13 or later and activate it or name it with PYTHON, or bring none - PYTHON unset and python3 no virtualenv's - and $(program) install makes this checkout's own with uv." >&2
    exit 1
    ;;
  esac
}

# install's one home, from the checkout's top: with --lock uv.lock written again after a pin is edited, installing
# nothing; else the locked packages, the add-on's group control too, into the environment tools/env-run finds - one
# of yours --inexact, with no download, after tools/stale_scripts.py names the packages whose commands start another
# Python; the checkout's own exactly the lock's, on a Python uv downloads - each with its bytecode; then git's
# pre-commit hook, and last lib/claude_vm compiled. A release's install (lib/claude_vm/cli/install.py) never syncs it.
install_env() {
  # Where aw was started, asked before it goes to the checkout's top, which would answer this.
  elsewhere || :
  cd "$checkout"
  command -v "$uv" >/dev/null 2>&1 || {
    printf '%s\n' "error: no $uv: install uv (https://docs.astral.sh/uv/getting-started/installation/), or name it with UV=" >&2
    exit 1
  }
  # uv lock is handed its Python, the one pick chose or one of uv's own, and its environment, the one that Python is
  # or the checkout's own, since a uv lock left to find one starts each python3 on PATH it meets, another project's
  # virtualenv among them, wherever uv has none of its own, and one of uv's own words for a Python or an environment
  # (UV_PYTHON, UV_INTERNAL__PARENT_INTERPRETER, UV_PROJECT_ENVIRONMENT, a .venv here) chooses or starts another, as
  # conda's base CONDA_PREFIX names is started (§16.3); the syncs below take UV_INTERNAL__PARENT_INTERPRETER and
  # CONDA_PREFIX out too.
  if [ "${1:-}" = --lock ]; then
    pick
    unset UV_PYTHON UV_INTERNAL__PARENT_INTERPRETER CONDA_PREFIX
    if [ -n "$python" ] && [ -f "$python" ] && [ -x "$python" ]; then
      if [ "$kind" = own ]; then
        floor
        environment=$("$python" -I -c 'import sys; print(sys.prefix)')
      else
        environment=${python%/bin/python}
      fi
      UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT="$environment" "$uv" lock --python "$python"
    elif [ "$kind" = managed ]; then
      environment=${python%/bin/python}
      if said=$(UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT="$environment" "$uv" python find --managed-python --system 2>&1 >/dev/null); then
        UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT="$environment" "$uv" lock --managed-python
      else
        case $said in
        *"No interpreter found"*)
          printf '%s\n' "error: this checkout has no Python environment yet and uv has no Python of its own of 3.13 or later, so uv lock has none to run, and it never looks for one on PATH: run $(word "$uv") python install $managed_python, then $(program) install --lock again, or set PYTHON to a virtualenv of this project's" >&2
          ;;
        *)
          printf '%s\n' "error: this checkout has no Python environment yet, and uv python find --managed-python --system, which asks uv for a Python of its own for uv lock, failed: $(printf '%s\n' "$said" | sed -n 1p)" >&2
          ;;
        esac
        exit 1
      fi
    else
      printf '%s\n' "error: the Python $named cannot be run: set PYTHON to a virtualenv's python, or leave it unset and aw makes this checkout's own" >&2
      exit 1
    fi
    return
  fi
  pick
  unset UV_INTERNAL__PARENT_INTERPRETER CONDA_PREFIX
  case $kind in
  own)
    floor
    # Refused, with how to make one, for a Python that is no virtualenv's.
    tools/env-run --bin >/dev/null
    prefix=$("$python" -I -c 'import sys; print(sys.prefix)')
    reinstall=$("$python" -I tools/stale_scripts.py)
    # $reinstall is words: --reinstall-package <name>, for each.
    # shellcheck disable=SC2086
    UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT="$prefix" "$uv" sync --locked --inexact --python "$python" --group control $reinstall
    [ -z "$reinstall" ] || "$python" -I tools/stale_scripts.py --check
    ;;
  *)
    venv=${python%/bin/python}
    if [ -n "${made:-}" ] && [ "$made" = "$python" ] && [ -x "$python" ]; then
      printf '%s\n' "This checkout's own environment, $venv, was made from uv.lock as this install started: it is not synced again."
    elif [ "$where" = elsewhere ]; then
      printf '%s\n' "Installing into this checkout's own environment, $venv: PYTHON is unset, and aw was started in another repository, whose python3 on PATH is never taken."
    else
      printf '%s\n' "Installing into this checkout's own environment, $venv: PYTHON is unset and python3 is no virtualenv."
    fi
    if [ "${made:-}" != "$python" ]; then
      UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=automatic UV_PROJECT_ENVIRONMENT="$venv" "$uv" sync --locked --managed-python --python "$managed_python" --group control
    fi
    if ! [ -x "$python" ]; then
      printf '%s\n' "error: uv made no Python at $python: run $(program) install again, and read what it says" >&2
      exit 1
    fi
    ;;
  esac
  # The git hook names no environment (tools/git-hook), so each worktree commits through its own. Another tool's hook
  # moves aside to pre-commit.legacy, which the hook runs first; a core.hooksPath folder, which may be every
  # repository's, is left alone.
  if git config core.hooksPath >/dev/null; then
    printf '%s\n' "warning: git's core.hooksPath is set, so aw install put no git hook there: copy tools/git-hook into that folder as pre-commit to have one" >&2
  else
    hook=$(git rev-parse --git-path hooks/pre-commit)
    if ! cmp -s tools/git-hook "$hook" || ! [ -x "$hook" ]; then
      said="Installed git's pre-commit hook."
      if [ -e "$hook" ] || [ -L "$hook" ]; then
        if grep -q -e 'File generated by pre-commit' -e "agent-warehouse's pre-commit hook" -e "claude-on-proxmox's pre-commit hook" "$hook" 2>/dev/null; then
          rm -f "$hook"
          said="Updated git's pre-commit hook to this version's."
        else
          mv "$hook" "$hook.legacy"
          said="Installed git's pre-commit hook; another tool's, now pre-commit.legacy, still runs first."
        fi
      fi
      mkdir -p "$(dirname "$hook")"
      cp tools/git-hook "$hook"
      chmod 755 "$hook"
      printf '%s\n' "$said"
    fi
  fi
  # How to run aw from any folder, where aw on PATH is not this launcher: said, the folder made where it is missing, and
  # nothing written outside the checkout.
  if [ "$(started_as)" != aw ]; then
    printf '%s\n' "To run aw from any folder, link it into ~/.local/bin and have that folder on your PATH: mkdir -p ~/.local/bin && ln -s $(word "$launcher") ~/.local/bin/aw"
  fi
  # The checkout's own code, which the environment's packages do not hold, compiled by the Python that reads it; a
  # module that does not compile fails the install, named on one line. Last, since a first use that fails here has made
  # the environment, so that the launcher does not install again by itself: the git hook is in place by then.
  "$python" -I tools/bytecode.py lib/claude_vm
}

# aw install's own step, which its run starts as a child carrying its job's marker: a job's ID, sixteen hex digits.
if [ "${1:-}" = --install-env ]; then
  job=${AGENT_WAREHOUSE_JOB:-}
  case $job in
  '' | *[!0123456789abcdef]*) job= ;;
  esac
  if [ "${#job}" -ne 16 ] || [ "$#" -gt 2 ] || { [ "$#" -eq 2 ] && [ "$2" != --lock ]; }; then
    printf '%s\n' "error: --install-env is a step that $(program) install's run starts: run $(program) install" >&2
    exit 1
  fi
  shift
  made=${AGENT_WAREHOUSE_ENV_MADE:-}
  unset AGENT_WAREHOUSE_ENV_MADE
  (install_env "$@")
  exit 0
fi
# A run makes its own job and marks its own children: an inherited marker is another job's, and so is an environment
# said to be made.
unset AGENT_WAREHOUSE_JOB AGENT_WAREHOUSE_ENV_MADE
made=
# uv.lock written again, which needs no environment.
if [ "$#" -eq 2 ] && [ "$1" = install ] && [ "$2" = --lock ]; then
  (install_env --lock)
  exit 0
fi

if first "$@"; then
  first_python
  kind=first
else
  pick
fi
case $kind in
first) ;;
managed)
  # Started in another repository, the checkout's own is made only where it was asked for (aw install): python3 on PATH
  # may be that project's virtualenv, which a person may have meant, so PYTHON is named, as tools/env-run
  # --started=elsewhere --bin names it. Started in a folder it cannot read, none is made: aw install is refused there.
  if ! [ -x "$python" ] && [ "$where" = unread ] && first_install "$@"; then
    printf '%s\n' "error: this checkout has no Python environment yet, and aw was started in a folder it cannot read, which may be another project's: run the same command from a folder it can read" >&2
    exit 1
  fi
  if ! [ -x "$python" ] && [ "$where" = unread ]; then
    printf '%s\n' "error: this checkout has no Python environment yet, and aw was started in a folder it cannot read, which may be another project's, so python3 on PATH is not taken: set PYTHON to a virtualenv of this project's, or run $(program) install from a folder it can read, which makes this checkout's own" >&2
    exit 1
  fi
  if ! [ -x "$python" ] && [ "$where" = elsewhere ] && [ "${1:-}" != install ]; then
    printf '%s\n' "error: this checkout has no Python environment yet, and aw was started in another repository, so python3 on PATH, which may be that project's virtualenv, is not taken: set PYTHON to a virtualenv of this project's, or run $(program) install, which makes this checkout's own" >&2
    exit 1
  fi
  if ! [ -x "$python" ]; then
    # The one the checkout has where XDG_DATA_HOME is unset, which a moved XDG_DATA_HOME leaves behind: said with both
    # folders, before another is made.
    kept=
    if [ -n "${XDG_DATA_HOME:-}" ]; then
      kept=$(cd "$checkout" && XDG_DATA_HOME='' tools/env-run --which)
      kept=${kept#managed }
      if ! [ -x "$kept" ]; then
        kept=
      fi
    fi
    if [ -n "$kept" ]; then
      printf '%s\n' "This checkout's own Python environment is in ${kept%/bin/python}, but XDG_DATA_HOME names another folder for it, ${python%/bin/python}, which has none yet: one is made there first, from uv.lock, as $(program) install makes it; leave XDG_DATA_HOME unset to run the one it has." >&2
    else
      printf '%s\n' "This checkout has no Python environment yet: it is made first, from uv.lock, as $(program) install makes it." >&2
    fi
    (install_env) >&2
    # The install step this run starts syncs it no second time (review 393's L8).
    if [ "${1:-}" = install ]; then
      AGENT_WAREHOUSE_ENV_MADE=$python
      export AGENT_WAREHOUSE_ENV_MADE
    fi
  fi
  ;;
*)
  # A Python that cannot be run is said here, never in the shell's words for a failed exec; one that runs but is no
  # virtualenv's is the program's to refuse, in its own sentence, at no second start.
  if [ -z "$python" ] || ! [ -f "$python" ] || ! [ -x "$python" ]; then
    printf '%s\n' "error: the Python $named cannot be run: set PYTHON to a virtualenv's python, or leave it unset and aw makes this checkout's own" >&2
    exit 1
  fi
  ;;
esac
AGENT_WAREHOUSE_STARTED_AS=$(started_as)
export AGENT_WAREHOUSE_STARTED_AS
exec "$python" -I "$checkout/tools/aw" "$@"
