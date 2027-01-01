# 16.3 `cli/` — the `aw` program

`lib/claude_vm/cli/` is the program: reading the command line against the table of `schema/`, the dispatch of a verb
to its workflow, help and the command reference's tables, below. `main.py` is the entry `tools/aw` runs, as 16.1 says:
it takes the program as it was started out of its environment at once, as the launcher says it in
`AGENT_WAREHOUSE_STARTED_AS`, so that nothing a run starts inherits it, and hands it to the printer of a command, which is
`schema/`'s (16.2). Every command the program prints, and every command a sentence names, is the printer's, the program
quoted as one word a shell reads back. A line with a placeholder (`aw code <name>`) is a form, which help, a refusal and
a question show; a line offered as the command to run holds none. A line the printer will not write, its `Unwritten`,
which only the code asks it for, is said by `main.py` as a refusal is, in the printer's sentence and with the words
that it is the program's own fault, and exits 1, wherever it is raised, a handler's run included: where the run ends
the process at once with a call still in a thread, so that the error never reaches `main`, the run says it in the same
line (16.8). Never a traceback, nor Python's word that it could not flush a standard output the reader closed
(`aw install | head -1`): `main.py` points it at `/dev/null` then, and `aw` exits with the verb's own status, or 1 where
the verb's own print met the closed output; `install`'s run keeps saying its lines to its log
(`tests/unit/test_aw_install.py::test_aw_ends_quietly_with_its_status_when_its_standard_output_is_closed`). `aw --version` says what runs: in an installed program (`fleet/paths.py`'s `kind`) "aw
v3.0.0, installed in `<folder>`, on Python 3.14.9", the release's tag and its folder's real path, and in a checkout "aw
from the checkout `<folder>`, on Python 3.14.9", the interpreter's version from `sys.version_info`.
It imports `schema/` and what it needs to answer at once. It imports `engine/` only inside the function that dispatches
a verb that changes something, so a refusal, help or a read never loads it. It never imports Ansible, which the engine
only ever runs as a child, nor `control/` or pydantic. `tools/aw` imports it, and so does the agents' server's own entry
once it is built; that server runs `aw` as a child for every run.

**Reading the words: `parse.py`.** `read(words)` takes the words typed after `aw`: first the words before the verb
(`--attended`, the hidden `--detached-run` and `--emit`), then the verb, then its words and options, split by
`argparse` into the table's slots for the one verb typed only. No verb is `help`, as `just` alone lists the recipes.
`argparse` is set as the design requires: abbreviations off, so a prefix of an option is an option the verb has not
got; its own help off; its errors raised rather than printed and exited on; its colours off from Python 3.14; and which
word that starts with `-` and a digit it takes for a negative number, and so for a value, is Python 3.13's rule on every
Python (`-1`, `-.5`, `-1.5`; any other is given with `=`), read where a word is parsed, each argument group testing an
option string by its own matcher, as no option of the table looks like a number. An
option is taken as `--long value` and as `--long=value`, which is how a value that starts with `-` is given, and is
given once, but for `--set`, given once for each setting, and `-v`, counted, five times at most. `--`, which elsewhere
ends the options, is refused wherever it stands, before `argparse` sees it, in a sentence that says how a value that
starts with `-` is given: no verb takes a word that starts with `-`, and `argparse`'s intermixed parse would drop it and
read the words
after it as options all the same. That has `argparse`'s own two exceptions, on every Python: a word with a space in it
(`--value '-1 x'`) and a lone `-` are taken as a word or a value, and each then meets its pattern. Every verb whose
run is a job gets `--detach`, from the table's column, and no other verb has it. The values, only those given, then go
through the one check (16.2). Anything refused raises `Refused` with one sentence of the project's own, which names the
option where one was wrong and never a value or a verb typed: no text of `argparse`'s, no usage block, no exit status
of its own.

**The habits: `habits.py`.** After the check, as ordinary code, a VM's name with `_` is taken with `-` and said in
2.x's words, `alpha,beta` is two names as two words are, an empty one dropped, and a verb that takes one name refuses
two. Each name a word is split into is held with `full` to the pattern the word was: the pattern takes `alpha,-b` whole,
and `-b`, `_b` or `.b` is no name, so it is refused there, in the check's sentence of a word outside its pattern
(`word_not_held`), before anything is said or asked and before any handler: the one place every verb's names pass, where
2.x's playbook refused such a name later. Where a verb that takes several names is given none, the
two meanings of no names are one field, `default_vm`: true for a whole `deploy`, `deploy --only provision` and
`destroy`, which act on the default VM; false for the rest, which act on every VM the fleet made. The default VM's name
is the handler's to read from the settings; the parser reads no file of the fleet. A stage of `deploy` given where the
names go, and neither `--only` nor `--check`, is asked about at a terminal, read from the standard input the command was
given: a menu of `lib/claude_vm/tui/choose.py` where the terminal can draw one (the stage, the VMs so named, or nothing,
which is marked as it is drawn), and a typed question where it cannot. Each answer names the command line it runs
as the printer writes it, a value of `--set` never said back, since nothing has taken it yet. The answer meets the rules
as if typed, the one check run again on what it comes to; with no terminal, and for any answer but the stage or the VMs,
it is refused in its sentences, and a Ctrl-C there exits 130.

**The run's own words: `before.py`.** `RunWords` is one frozen record every handler receives first: `-v`'s count and
the `--set` words as typed, from after the verb; `--detach`; `--attended=1`, the agents' server's word that someone is
at the screen with no terminal; `--detached-run`; `--emit`, a host's read's (below); and `LOG_DIR` and
`LOG_RETENTION_DAYS`, read from the environment. Nothing else is read from the environment: an exported
`RUN_LOCK` or `ATTENDED` changes nothing, and no word makes a run take no lock (16.8). Its `source` is `main.py`'s,
from where `aw` was started (below).

**Where `aw` was started: `started.py`.** Before the dispatch, `main.py` reads the folder it was started in (`here`),
which the launcher keeps through its `exec`, and never from the environment: an exported `STARTED_IN` changes nothing;
but a run the agents' server started, whose start is the folder it names (below).
`main.py` loads `started.py` only where `--project` or `--session` is given, so that no other run asks git anything or
reads the folder: there a folder that is gone, or cannot be entered, refuses the run in one sentence, exit 1
(`GONE` where it is gone; else `UNREAD`, or `UNNAMED` where no folder can be named: where `getcwd` is refused, as
macOS's is in a folder of mode 0, `PWD` names it only where it is that folder by `stat`), and every other run, `aw help` among them, runs as it would anywhere,
but `aw install`: its handler, which imports `started.py` itself, refuses such a folder before its run, since its step
starts there (below). Its word is
`tools/check started`'s, with the environment as it has it, `GIT_` variables and all, one of four (`word`): `none` for a folder in no repository, `this` in the checkout's own repository,
`inside` in another under the checkout's folder (a worktree under `.claude/worktrees/`), else `elsewhere`; folders are
compared by identity, never by name, and each folder's repository is git's (`rev-parse --show-toplevel`, a read no run
starts). The word is asked only where it decides something: `code` given `--project` or `--session`, and `deploy` given
`--project`, started by a person, whose run is handed the folder, by its real path, and its word as `RunWords.source` where the word is
`this` or `elsewhere` (`CARRIED`), as `main`'s justfile hands `vm_repo_from` and `vm_repo_elsewhere`, and nothing for
`none`, `inside` and every other verb (`source`). So a run started in this checkout carries it, as 2.x's code there
does, with `vm_repo_elsewhere` false, and a worktree under its folder is never a source; a path that holds `{{`, `{%` or `{#` is carried as any other, since nothing renders it. The agents'
server starts every child in the checkout, which is no person's start, and names the calling session's folder to
`deploy`'s and `code`'s in `AGENT_WAREHOUSE_MCP_FOLDER` (`runs/detached.py`'s `FOLDER`; `cli/mcp_runs.py`'s
`session_folder`, below). So a run the server started, known by the pipe it hands every child (`runs/detached.py`'s
`handing`: `AGENT_WAREHOUSE_MCP_SERVER` and `AGENT_WAREHOUSE_MCP_CODE` naming an open pipe's write end, which no
environment alone gives, where a project's settings `env` could set both variables in an agent's shell), takes its start from
`FOLDER` in place of its own working folder, where `held` holds it again (an absolute
path to a folder, no control character in it or in its real path), and is a run of `code` or `deploy`: there its source
is the session's folder, as at a terminal, and a folder that cannot be entered is refused in words (`UNREAD`); with no
such folder it has none and asks no word. A detached run takes `FOLDER` out of its environment with `SERVER`. `code` and `deploy` keep the source in their
`Asked`, which nothing reads before the repository sync. `tests/unit/test_aw_started.py` holds it.

**The dispatch: `dispatch.py`.** The handler the verb's row names, `module:function` under `claude_vm`, is imported only
when that verb runs and called with the run's own words and then the verb's values as keyword arguments; what it returns
is the exit status. An option that is a verb of its own has its handler in `BY_OPTION`, called in the row's place where
the option is given at all: `init --export`'s, `fleet/export.py`'s, `init --import`'s, `engine/init_import.py`'s
([§16.9](9-fleet.md#169-fleet--the-fleets-files-the-settings-the-secrets-and-the-fleets-mark)), and `init --rekey`'s,
`engine/rekey.py`'s ([§16.4](4-engine.md#164-engine--the-workflows-one-module-a-verb)), so `engine/init.py` never sees
any of them; given empty, it is refused in one sentence (`EMPTY`), and no handler runs. Before it, in this order: a Python that is no virtualenv's (`sys.prefix` is its base's) is refused
for every verb but a first install (`install --from`, `dispatch.py`'s `first_install`), which runs on the standard
library alone, in a sentence that names `PYTHON`, since the project runs only from a virtualenv and the launcher runs
whatever `PYTHON` names; an environment that lacks the packages the engine needs (`NEEDS`: `ansible`, `pyrage`,
`certifi` and `pycdlib`, each found by its spec, never imported) is refused, naming `aw install`, for every verb but
`install` and `help`; a verb no card has built yet is refused naming the card that builds it; and a verb whose run
is a job, but `init` and `install`, which come before any fleet, is refused where the fleet's files do not exist, naming
`aw init`, and says on standard error which fleet it drives where `AGENT_WAREHOUSE_HOME` or a `fleet_home` line chose
it. So does, once and before its handler, a run of a verb that is no job but writes the fleet's files or a job's, as
`words.py`'s `writes` says from its values: `settings` with `--value`, `--reset` or the word `edit`, `vault` but with
`--list`, `host` with a name, and `cancel`, which records its stop in the job's record and signals its run; a read says
nothing, and a write or a job in the checkout's own fleet or the installed program's nothing either, however it was
reached: `AGENT_WAREHOUSE_HOME` naming the program's own home, as the agents' server sets it for every child, is no
other fleet (`fleet/paths.py`'s `own`, by the file system's identity), so an agent's `settings_set` carries no
warning of it. Then every verb but `help` is refused where the fleet's record numbers a store above what this program
reads, or cannot be read; and where no store is above, a lower record is raised to this program's numbers
(`fleet/record.py`'s `raised`, 16.9). `install` neither checks nor raises (16.9). A refusal is one line on standard
error and exit status 1.

**Help: `help.py`, and the command reference: `reference.py`.** `help` is a verb of the table whose handler is
`help.py`'s `main`, so `aw help` runs as any verb does, and `aw` alone is `aw help`. It prints two levels, as
`just help` does, from the one table, whole from the first day: a verb no card has built yet is listed and helped
alike, and refused only when it runs. `aw help` lists every verb in the table's order, `help` first and then each group
under its name, each with the words it takes and its doc; then the options given before any verb, but the hidden
`--detached-run` and `--emit`, since the one check's refusal of such an option sends a person there; then a closing
paragraph, with `-v` and `--set`, each named on the verbs whose row has it, and `LOG_DIR`. `aw help <verb>` prints the
verb's usage line as the command reference writes a recipe's (`aw deploy [<name>...]`), its doc, each option with
its value's placeholder and its help (`-t, --tags <roles>`, the same `placeholder` a line's form writes, as the
reference's rows do), `--detach` last on a verb whose run is a job, and then its words with their help. After the help
of each option and of the words the table holds to a pattern comes what a value may be, in words and with an example
(`[a whole number from 1 to 999 with no leading 0, e.g. 8]`, 16.2), the option's own example and words where the table
gives them (`--bridge <bridge>` says `e.g. vmbr1`, not a storage's name), never the pattern itself, as the refusal of a
value outside it says it, but for the words of a verb that refuses any; an empty default, which says nothing, is not
printed. `--set`'s sentence names the placeholder its row prints, `--set <name>=<value>`. An option the table marks
with `until` is left out of help and the reference until that card. The listing shows `[options]` after a verb that has
any. A second word is refused by the one check (`help.1`), and a word that is no verb by help, in the check's sentence,
which never says it. The usage lines are help's own, after the check's `command`, the program as it was started and the
verb as the printer writes them; the closing paragraph names the program the same way, never cut where it is wrapped;
a whole command line it prints, for a person to paste (the closing paragraph's example, `aw host`, the table's
sentences' commands), comes from the printer. Help names no part of the program itself. Every row is wrapped at one
width for the whole of help, the terminal's columns (`COLUMNS` first, as `shutil.get_terminal_size` reads them), at
most `WIDTH` (110, longer lines being hard to read) and at least `NARROWEST` (72, below which the left column leaves
too little), and `WIDTH` where there is no terminal to ask (a pipe, a file, a test): in `aw help` each verb's row and
each row of the options before any verb, in `aw help <verb>` its doc, each option's row and the words' row, and the
closing paragraph's sentences, each by the one function that wraps, the lines after a row's first indented to where
its text starts. A line breaks only at a space, and never inside a hyphenated word, a command a sentence names (the
printer's line, the program at its start), an option and the word after it where it takes a value
(`--only configure`, `--set <name>=<value>`), a word and an option that follows it (`ansible-playbook --check --diff`),
or a form's example (`e.g. 8`): a line is longer than the width only where one such piece stands alone on it. What a row
says does not change, only where its lines break. The usage line is not wrapped, a form of the command whole; nor is a
refusal, one line on standard error that a script and an agent read whole, nor the reference. A usage line shows a
verb's word without brackets only where the table says the verb needs it (`Words.needed`: `code` and `release`), and
none for the words of a verb that refuses any (`Words.refused`). `reference.py`'s `commands()` writes the tables of the
command reference from the same functions, in the form `tools/docs.py` writes them from the `justfile`: a table
for each group of verbs, `help` aside, with a row for each verb, each of its options and its words, and one of the
options given before any verb, each cell escaped as `tools/docs.py` escapes one. The cell of a value the table holds to
a pattern ends as help's row does, with what the value may be in words, and then gives the pattern itself, as its
definition, in code: a code span, or, where the pattern has a `|` or a backtick, an HTML code element with each `|`,
backslash, `*`, `_` and backtick written as a character reference (`&#124;`, `&#92;`, `&#42;`, `&#95;`, `&#96;`),
since a `|` splits a GitHub table's cell, an escaped one inside a code span shows its backslash on the site, and both
renderers still read Markdown inside an HTML element. `tools/docs.py` calls it, with the `justfile`'s own tasks
after it, every time it writes the page (16.1).
`help.py` imports the standard library and `schema/`, the printer among it; `reference.py` those and `help.py`; and
`aw help` loads nothing of the engine.

**The launcher: `aw`.** At the checkout's top, in POSIX `sh`, the launcher finds its checkout from its own path, every
link to it followed and the folder made by its physical path (`cd -P`), so that a relative link in a folder that is
itself a link lands in the target's checkout, and never from the working directory, so no `justfile` or checkout found
upward runs in its place, and the checkout guard of the recipes is not needed. It asks `tools/env-run --which` which
environment the checkout runs, a virtualenv of the person's own or the checkout's own, from the checkout's own folder,
as every other caller of `tools/env-run` does: nothing of the folder it is run from decides, neither a version manager's
choice of `python3` there nor a module there that the question's Python would import. A Python of the person's own is
asked in the checkout's folder which interpreter it is, so that the one run is the one found there, a bare name, a
relative `PYTHON` (the checkout's, as for `just`) or a version manager's shim alike, and `tools/aw` runs with it by its
absolute path under `-I`. Where a virtualenv's files say the answer the launcher tells it with no Python started (`told`), since each
of the two questions costs a Python's start on every command: the `python3` the shell finds in the checkout's folder, or
`PYTHON`, is an absolute path to a link, as a virtualenv's is; the folder above the link's own holds a `pyvenv.cfg`,
where Python itself looks for one, which names its base Python's folder (`home`), and that folder is there; what the
link leads to is a program and no script; and none of `PYTHONHOME`, `PYTHONPATH`, `PYTHONEXECUTABLE` and
`__PYVENV_LAUNCHER__` is set. Everything else is asked: a relative name, a version manager's shim that is a script, a
virtualenv's link to one, a link from outside a virtualenv, a Python copied into one. Two virtualenvs are told that a
question would pass over for the checkout's own environment, since only starting the Python shows it: one whose base
Python is there but does not start, where `aw` ends with Python's own words, and one made by hand whose link leads to a
program that is no Python, which is run in its place. `tools/env-run --which` stays the one answer: a test holds the
launcher to it for each other kind of Python. Started in another repository, outside the checkout's folder, `python3` on
`PATH` is that project's virtualenv and is never taken, as `tools/env-run --started=elsewhere` takes none: wherever
`PYTHON` is unset, before `told` or `tools/env-run --which`, the launcher asks once, from the checkout's folder, where it was started (`tools/check started`), and for `elsewhere` takes `tools/env-run
--started=elsewhere --which`'s answer, `PYTHON` or the checkout's own, never `told`'s. It asks that first, so that
started elsewhere no `python3` on `PATH` is run at all, and `install_env` asks it before it goes to the checkout's top. There, where the checkout's own is not made yet, it is made
only by `aw install`: any other verb is refused, exit 1, naming `PYTHON`, as `tools/env-run --started=elsewhere --bin`
names it, since that project's virtualenv may be the one a person meant. A start it cannot read, gone or not to be
entered, which the launcher finds itself before it asks, may be another repository's, so it is `elsewhere` there too and nothing on `PATH` runs; where the checkout's
own is not made yet, every verb, `aw install` and a first install (`install --from`) with them, is refused there, since `aw install`'s step starts in that
folder (a first install told to run the same command from a folder it can read, never to set `PYTHON` or run a bare `aw install`, the roads it keeps off), but `aw install --lock`, which starts nothing there. A shell may say a word of its own on running in a folder that is gone (dash's `getcwd() failed`, bash's `shell-init`) before any line of the launcher runs, which the launcher cannot stop: its tests allow one such line ahead of `aw`'s own (`tests/unit/test_aw_cli_parse.py::test_one_word_of_the_shell_s_on_a_folder_that_is_gone_is_allowed_ahead_of_aw_s_and_no_other`). The checkout's own environment named by a relative path (a relative
`XDG_DATA_HOME`) is the checkout's too, never the working folder's. A Python that cannot be run is the launcher's own
sentence, never the shell's words for a failed `exec`, and so is a copy of the launcher outside its checkout, which
finds none of its tools: link to it, never copy it. A release's tree (`install.py`'s, below), told as `fleet/paths.py`'s
`kind` tells one, holds the launcher too, and whatever starts it there is run as `~/.local/bin/aw` runs the release: its
own `.venv/bin/python` on its `tools/aw` with `-I`, where the stamp of a finished sync, `.venv/aw-synced`, is there, and
otherwise refused in a sentence that names `~/.local/bin/aw`, before `pick`, `--install-env` or `install --lock`, so
that nothing started in a release makes a checkout's environment under `checkouts/` or writes git's hook into the
release's `.git` (`tests/unit/test_aw_install_checkout.py`). `install`'s one home is its function `install_env`: what `just
install` does to the environment, a sync of a virtualenv of the person's own with `--inexact` and no download after
`tools/stale_scripts.py`'s reinstall, or of the checkout's own exactly the lock's on the Python version `managed_python`
names, which the `justfile`'s holds equal, a uv that made no Python there refused at once; each sync with
`UV_INTERNAL__PARENT_INTERPRETER` and `CONDA_PREFIX` out of uv's environment, as the installed program's is (below),
whose Python a sync runs; in each sync uv
writes the bytecode of every package in the environment, the person's own packages too, and removes nothing for it
(`UV_COMPILE_BYTECODE`); then git's pre-commit hook, as `just install` puts it, but nowhere where `core.hooksPath` is set;
and last the checkout's `lib/claude_vm` compiled by the environment's Python (`tools/bytecode.py`, which `just install`
runs too), a module that does not compile failing it, named on one line, so that no read after an install pays for
compiling (X69's quick commands, cold with no bytecode, were over their bar). Last, since a first use that fails there
has made the environment and is not made again: the hook is in place by then. It installs no Galaxy collection and moves
nothing of 1.x. A virtualenv of the person's own
below Python 3.13, `pyproject.toml`'s floor, is refused before `uv` starts, as the Python named says its version, in
`just install`'s sentence, before `tools/env-run --bin` refuses it in the words of `just install`, and `tools/aw` refuses
an interpreter below it before it imports anything of the checkout's, in the same sentence. It runs in three cases and no other: by itself, once, where the checkout's own environment does
not exist yet, but for a first install (`install --from`, below), saying so on standard error before it runs the program (where `XDG_DATA_HOME` alone moved the folder
away from the one the checkout has, it names both folders, in one sentence, before it makes another); for `aw install --lock`, which writes `uv.lock`
and needs no environment, handing `uv lock` its Python, never leaving uv to find one, since `uv lock` left to it
starts each `python3` on `PATH` it meets, another project's virtualenv among them, wherever uv has no Python of its
own: the one `pick` chose (`--python`; a virtualenv of the person's own below 3.13 refused first in `just install`'s
sentence, below), else, where that is the checkout's own and not made yet, one of uv's own (`--managed-python`, where
`uv python find --managed-python --system` finds one), else refused in one sentence: where uv has none of 3.13 or
later, naming `uv python install 3.14`, which works with a lock a pin edited no longer matches and from any start
(`aw install`'s `uv sync --locked` does neither), and otherwise in the find's own first line; a Python of the person's
own that cannot be run in the sentence above. It hands `uv lock` its environment too, `UV_PROJECT_ENVIRONMENT`, the
one that Python is or the checkout's own, and takes `UV_PYTHON`, `UV_INTERNAL__PARENT_INTERPRETER` and `CONDA_PREFIX`
out of uv's environment: uv reads the project's environment (that variable, else a `.venv` at the checkout's top) and
starts it,
and uses it where it is the Python handed; `UV_PYTHON` names a Python that wins over `--managed-python`, and the other
a Python uv starts first beside it, and conda's base, which uv takes `CONDA_PREFIX` for where `CONDA_DEFAULT_ENV`
is `base`, `root` or any name but that folder's own, or `_CONDA_ROOT` names it, has its Python started to read it;
so an exported one, another project's, would be started or taken; and for its one word of its own, `--install-env`, which `aw install`'s run passes it as a
child carrying the job's marker, `AGENT_WAREHOUSE_JOB`, and which is refused, naming `aw install`, without it. Where
the launcher made the checkout's own environment first, for an `aw install`, it exports `AGENT_WAREHOUSE_ENV_MADE`,
that environment's Python, and the step syncs it no second time; every other start takes the variable out, so an
inherited one is never taken
(`tests/unit/test_aw_install_checkout.py::test_install_on_a_checkout_with_no_environment_yet_syncs_it_once`). It never
installs into a virtualenv of the person's own unasked: the program names `aw install` where one lacks the packages. It
tells the program how a person runs it again, in `AGENT_WAREHOUSE_STARTED_AS`: `aw` where `command -v aw` is this
launcher by its physical path, else what was typed to start it; and its own sentences that say what to run
(`--install-env`'s refusal, the environment it makes first, a uv that made none) say the program the same way, each word
as the printer's `quoted` writes it (`word`: bare where every POSIX shell and zsh read it back as it is, else quoted as
`shlex.quote` quotes it, and a word that starts with `=`). It does not hold the word to the printer's categories of
characters, which POSIX `sh` cannot read. It says every line through `printf '%s\n'`, never `echo`, whose backslashes
`dash` and macOS's `sh` read as escapes: a checkout in a folder whose name holds `\n`, `\t` or `\c` is said as it is,
never as another path or cut short. It hands the program no job's marker it inherited: past `--install-env`, which reads
it, `AGENT_WAREHOUSE_JOB` is unset, so the program's own environment, as the system shows it, carries none. The
program itself drops one it was handed however it was started (`~/.local/bin/aw`, which unsets none, `tools/aw` run
directly, a launcher of a script's): first thing in `main.py` (`_unmarked`), where `AGENT_WAREHOUSE_JOB` is in its
environment, or `AGENT_WAREHOUSE_ENV_MADE` outside a checkout, whose launcher alone sets it for its install, it runs
itself again once by `os.execve` of `sys.executable`, handed as its first word too, with `sys.orig_argv` past its first
and its environment without both. The exec's path keeps the virtualenv: on macOS a virtualenv's interpreter of a
framework build is CPython's stub (its source's pythonw.c), which finds the virtualenv from the path it was run by and
never reads `argv[0]`; on Linux the interpreter finds itself from `argv[0]`, which `sys.orig_argv[0]` serves equally.
The first word is `sys.executable` only so that the word and the path agree. The pid, the words, `-I` and a signal it
was started ignoring are kept, nothing is written, and an ordinary start, handed neither, pays nothing; where the exec
fails it goes on as it was, and so it does, running nothing again, where `sys.executable` is empty or
`PYTHONEXECUTABLE` is in its environment: CPython makes `sys.executable` the program that names, under `-I` too, so
the run again would start that program with the start's words. Such a start keeps an inherited marker in its
environment as the system shows it. Then it takes the marker out of `os.environ` too, as for a call in a caller's own
process, so that a child a run starts outside `children.start` (16.8) carries no other job's ID. `install_env` ends, where `aw` on `PATH` is not this
launcher, with one sentence of how to put it there, that folder being one `PATH` must name
(`mkdir -p ~/.local/bin && ln -s <checkout>/aw ~/.local/bin/aw`, the checkout's path quoted as a shell reads it back),
and writes nothing outside the checkout for it.

**`install` in a checkout: `install.py`.** `aw install`'s handler runs the launcher's `install_env` as a run like any
other: in a checkout (`fleet/paths.py`'s `kind`: a `justfile` and a `.git` at the program's root) it goes through
`runs.run` under the fleet's lock, exclusively, so it is refused, naming the run that holds it, while any run that
changes something lives, and its job has a record and a text log (16.8). The run's one step is a child of
`runs/children.py`, which marks it with the job's ID: the launcher by its path, under `/bin/sh`, with `--install-env`,
and `--lock` where it was given, in the folder `aw` was started in, which is refused before the run where it is gone or
cannot be entered (`UNREAD`), so that the launcher's question of where it was
started is the person's (`install_env` goes to the checkout's top itself); each line the child says is an event of the
run and is said on the stream the child said it on (but in a detached run, whose output is its log), and the run ends as
the child does, `succeeded` or `failed` with exit status 2. The child's process group is its own, which neither a
terminal's Ctrl-C nor the ladder's first SIGINT (Ansible's children alone, 16.8) reaches, so the body waits on the run's
`cancelled` beside it and sends its group SIGINT, which `uv` takes as a clean stop, then awaits its end within the
grace: the run is `cancelled`, exit 130, never a `uv` killed in mid-sync at the grace's end. Before any job,
`--version`, `--newer`, `--rollback` and `--without` are refused in one sentence:
they are the installed program's, after 3.0 (H14, H15), and a checkout takes a newer version by `git pull` and then
`aw install`; a checkout given `--from`, and an installed program, are the next paragraph's. It installs no Galaxy
collection, writes nothing but what the child writes (the environment and the checkout's hook) and the run's job, and
imports `runs/` and `asyncio` inside the handler alone. Where the fleet's record numbers the jobs in another format
than this program writes, lower or higher, or is itself newer (16.9), `install`, here and in the installed program
alike, writes no job of its own: it says so in one line, holds the fleet's lock exclusively (`runs/locks.py`'s
`exclusive`), and runs with its job in a folder of its own outside the fleet and no text log. The run removes that
folder at its end as it removes its own directory (`runs.Draft`'s `own_dir`, after the record's end), a SIGTERM's, a
SIGHUP's and a `Ctrl-\`'s end included; a SIGKILL, which no process answers, leaves it in the temporary directory.
A detached one is refused, since a detached run is followed by its job.
`tests/unit/test_aw_install_checkout.py` holds it, with the launcher's two fixes and the floor, in checkouts the test
makes with a stand-in `uv`.

**The installed program and its releases: `install.py`'s `installed`.** An installed program is a release's tree in the
data folder, `releases/<tag>/` of `${XDG_DATA_HOME:-~/.local/share}/agent-warehouse/`, holding the `release.json`
`install` wrote there; `fleet/paths.py`'s `kind` tells it by both, its real path `<data>/releases/<tag>` holding its
`release.json` (`sitting`, `<data>` named `agent-warehouse`), whatever `XDG_DATA_HOME` says when it runs, and
`installed()` gives a release that data folder, so a release run under another `XDG_DATA_HOME` keeps its key and its
releases; a checkout that gains a stray `release.json` stays a checkout and drives its own fleet, and the agents' server
lifts its branch guard by the same rule (`cli/mcp_runs.py`'s `released`, which copies it without importing `fleet/`).
Beside the releases stands the link `current`, which names the release `~/.local/bin/aw` starts, and the one the agents'
server `aw mcp` registers from a release runs (16.4): three lines, `current`
resolved once to its release's real path (`cd -P`), then that release's interpreter (`.venv/bin/python`) on its
`tools/aw` with `-I`, so that a living run, and every child it starts by `sys.executable` (`ansible-playbook` beside it,
a detached run), keeps its release when `current` is switched under it; it unsets no marker, which the program drops
at its start (above). `aw install` there (but `--newer`, below) is a
run under the fleet's lock like the checkout's, so it is refused while any run that changes something lives, and its
steps are the run's
children, in order; the releases and `current` are the computer's, not one fleet's, so past the choice of release it
also holds a lock of their own, an exclusive `flock` of `releases/.lock` (`runs/locks.py`'s `releases`), and is refused
while another install holds it. The `release_signers` of the program that runs is read before anything else, so nothing
the run fetches or removes can change what it checks against, and is copied for the checks into a folder `mkdtemp` makes
outside `releases/`, a path no tree leads to. Which release: `git ls-remote --tags` of the repository the running
release's `release.json` names, the newest tag the `release` pattern takes (three numbers of at most 9 digits, so none
is past Python's digit limit) with no prerelease, installed only where it is newer than the running release's version,
as semver orders releases (a final release after its prereleases, prereleases by their identifiers, numbers by value
before words); else the run checks the environment of the release `current` names, as a kept one's below, syncs it again
where it is not whole and says so (where that fails, it says to run `aw install` again once uv can), and otherwise says
there is no newer release and does nothing, so a repository that loses its newest tag cannot move anyone back, or the
one `--version` names, with or without its `v`, older or newer, a kept whole release of that name being taken before the
repository is asked, so a rollback costs no network. Where `releases/<tag>/` holds that tag's readable `release.json` it
is a kept release: `current` naming it already, nothing is done but the check of its environment below, and where
`--version` names it, of its groups: an environment synced with other optional groups than the install asks (`mcp`,
or none with `--without mcp`), as its stamp records them, is synced again with those asked and says so, so that `aw
install --version` of the running release brings the `mcp` group back to a release installed without it, the line
`aw mcp`'s refusal names there (16.4; `tests/unit/test_aw_install.py::test_a_release_installed_without_mcp_takes_the_group_back_by_the_line_aw_mcp_names`); else it is
checked as a fetched tree is, by its own `.git` and no network (its `HEAD` at the tag's commit, the tag against the
running program's `release_signers`), and its tracked files as the tag has them (`git status --porcelain
--untracked-files=no`, pinned as below, showing nothing), refused and left as it is where either fails, so a release
whose key was retired, or whose files were changed, does not come back. Its environment is whole where the stamp a
finished sync writes, `.venv/aw-synced` (the tag, then a line `groups:` naming the optional groups synced;
`install.py`'s `synced_groups`, which reads a stamp without that line, a program's before it, as unknown, so that
`--version` of the running release syncs it once), which is taken away before any sync starts, is there and its `python -I -c
pass` runs; else it is synced again, and so is a whole one synced with other optional groups than the install asks, or whose stamp does not say them,
so that the line `aw mcp`'s refusal names brings `mcp` back where `current` names another release. Then `current` is
switched to it, nothing fetched, and a kept release is never
removed. A link there, or a `release.json` of another tag, is refused in a sentence. A folder without a readable
`release.json` is a leftover of a run that ended early and is removed, never where it is the tree of the program that
runs (refused: run `aw install` from the installed program). The fetch: `git clone --quiet --no-local --no-checkout --depth 1
--branch <tag>` (`--quiet`: its progress would name the staging folder) into a staging folder beside it, `releases/.<tag>.<pid>/`, its `HEAD` held to the tag's commit, every
git that writes the tree given `-c core.hooksPath=/dev/null -c core.fsmonitor=false`, so that no hook (the person's, or
one a hooks folder of theirs or a relative `core.hooksPath` finds in the tree) and no monitor runs; git takes the
environment's proxy itself. git's warning that the tag is not a commit, which newer git says on
`clone --branch` of an annotated tag, is dropped from what the run says (`install.py`'s `not_a_commit`). The check: `release.verify` against the running program's `release_signers` as read, through
the copy, never the new tree's own, so each release vouches for the next and a change of key is signed by the old one
(the release workflow refuses a tag that the release before it on `main` does not vouch for: [CI](../ci.md)).
Its refusal names the repository the tag came from and that program's `release_signers`, in git's words too, never the
staging folder or the copy, which are gone when it is read and sit wherever `tempfile` puts them (`$TMPDIR` on macOS).
Only then is the tree checked out (`git checkout --force --detach` of the tag's commit), so that a filter or anything
else the person's git config runs on a tree's files runs on a checked one alone, and the staging folder renamed to
`releases/<tag>/`, before the sync, since a uv environment's scripts name its real path and would not survive a rename.
The environment: `uv sync --locked --managed-python --python 3.14 --no-default-groups --group mcp --project <its real
path>` (no `--group` with `--without mcp`; never `dev` or `docs`; `--project`, so that a `UV_PROJECT` of the person's
names no other project), in the release's tree by its real path, into its own `.venv` by its real path
(`UV_PROJECT_ENVIRONMENT`), so that nothing in it names `current`, with the bytecode of every package
in it (`UV_COMPILE_BYTECODE`), and with `VIRTUAL_ENV`, `CONDA_PREFIX` and `UV_INTERNAL__PARENT_INTERPRETER` out of
uv's environment (`release.py`'s `for_uv`): a sync runs, `.pth` files and all, the Python the parent interpreter
names and conda's base's (`CONDA_PREFIX`, where uv takes it for the base, as above), and runs no virtualenv
`VIRTUAL_ENV` names, only warning that it is passed over (H53's probes of uv 0.13.5); and
then the release's `lib/claude_vm` compiled by the release's Python, to which
the running program gives the text of its own `tools/bytecode.py` (`-c`), so that it runs no script of the release it
fetched; a module that does not compile fails the install as a failed sync does; its stamp written once both have
finished. Then
`release.json` (the tag and the repository) is written under a scratch name and renamed into the tree, last of its
steps: it marks the release whole. On a refusal, or any step that fails, the staging folder or the unwhole
`releases/<tag>/` is removed, and a write that fails (`OSError`) before the switch ends the run in a sentence, nothing
switched. Then the launcher is written where no file is at `~/.local/bin/aw` (another file there, a link to a checkout's
launcher or a dangling link among them, is left and said), with a sentence that says to have `~/.local/bin` on `PATH`:
on macOS, where nothing puts it there and the run's `PATH` lacks it, the sentence gives the line that does for the
account's login shell, as the account database names it (`account.py`'s `login_shell`, never `$SHELL`), zsh's
`~/.zprofile` or bash's `~/.bash_profile`, as [Installing aw](../../getting-started/install.md#6-put-localbin-on-your-path)
gives it, and the sentence as it is for another shell; the line is said, never run, and no shell's file is read or
written (`install.py`'s `path_said`), and last `current` is switched by one rename of a link made
beside it, so that a run killed at any step before leaves the release before running, and a run cancelled at any step
before (a Ctrl-C during a kept release's check, or while an older release is asked what it reads, among them: the
cancel is read again just before the launcher and the switch) ends `cancelled`, nothing switched; a sentence that
cannot be printed after the switch fails nothing. The switch is what the run is for (`Context.done`, 16.8): a Ctrl-C
after it, once or twice, or a closed window (a SIGHUP), during step 6 below among them, stops what is left and leaves the
run recorded as done, and where one Ctrl-C cut step 6 short a sentence says that the switch stands, as does whatever
`uv python upgrade` had done by then; a SIGTERM or a SIGQUIT after it is recorded `cancelled`, with the release installed. The release before is kept, and the
run names it with the line that goes back to it, `aw install --version` of its tag, the printer's; after a first
install, `--from`'s, the line is the installed program's (`aw` its first word) and the sentence names that program's
launcher, since the clone's refuses `--version`, or gives no line where `~/.local/bin/aw` is another's file; nothing removes a release's folder yet, which the run says. Every child here, as `verify`'s, is handed the run's environment without its `GIT_` variables and with
`PATH` cut to its absolute entries (`release.py`'s `cleaned`), since each runs in or on a tree a release brought. The
trust in a release tree's `.git/config` rests on git having written it: this run's own `git clone`, and for a first
install the person's clone, whose `origin` alone is read. **A first install** has no release before it: the person
clones the tag, checks it with `git verify-tag` and the one signers line
[Installing aw](../../getting-started/install.md#2-write-the-signers-line) gives, and runs that clone's
own `./aw install --from .`, which does the steps above from the fetch on (where the clone has no environment and
`PYTHON` is unset, the launcher makes none and puts no git hook in the clone: it decides so before it asks `python3`
anything (`aw`'s `first`), so that no virtualenv, activated or first on `PATH`, runs the install, and runs the program
on uv's own Python 3.14, which `uv python find --managed-python --system 3.14` names (`--system`: never a virtualenv
`VIRTUAL_ENV` names or a `.venv` in the folder or one above it, whose `.pth` files would run; `CONDA_PREFIX` unset,
whose Python uv would run to ask it; uv run in the checkout's folder, so that no `uv.toml` or `[tool.uv]` of the folder
`aw` was started in names where uv downloads a Python from), installing it first where uv has none
(`uv python install --no-bin`: nothing put in `~/.local/bin` beside the launcher), so that the release's
environment, its runtime groups alone, is the one environment the install makes), cloning the tag `HEAD` is at (one release's;
where several name it, the one final release among them, which it says) from the clone itself and checking it against
the clone's `release_signers`, and records the clone's `origin` as the repository later installs fetch from; the clone
is left a checkout. An `origin` that names a user or a password (an SSH address's user alone excepted) is refused, in a
sentence that does not say it, since `release.json` and the run's log would keep it; and where `current` names a release
no older than the clone's, it is refused, and the sentence names the installed program's launcher, `~/.local/bin/aw`,
and `aw install --version` of it, which goes back (neither, where another's file is there). The sentences that say to run a first install again name `install
--from .`. `--from` names the tree of the `aw` that runs and no other, takes no `--version`, `--lock`, `--newer` or
`--rollback`, and is refused to the installed program, as `--lock` is, a checkout's. **Step 6, the interpreter:** an
install that ends done, a first install, an update, a release kept or `--version`'s, and one with nothing newer to
install, then runs `uv python upgrade 3.14`, with nothing of the release's (`cleaned`'s environment, the data folder as
its working folder), and says what changed from what uv said ("Installed Python 3.14.9", or "already on the latest
supported patch release"); a nonzero exit (offline, a proxy) or a uv that does not start is one sentence on standard
error and no failed install: the release is installed and the interpreter as it was. Both environments, a release's and
a checkout's, are made by a minor request (`--python 3.14`), so they name uv's minor link and follow the upgrade with
nothing synced again (X20a). It waits for no run, since an upgrade changes no running job, and nothing in the product
removes a patch (`uv python uninstall`), now or as a later pruning: a run reads its patch's standard library for its
life (16.8), and every checkout and the installed program of the account stand on uv's one folder, which no fleet's lock
covers; the person removes an old patch with `uv python uninstall 3.14.<n>` when nothing runs. **`--newer`** changes
nothing and takes no other option of the installed program's, nor `--detach`: a read has nothing to detach, and the
pair is refused as the others are. It is answered before any run (`cli/newer.py`): no lock, no job and no log, so it
answers while a run holds the fleet; its four children (`git ls-remote`, `uv python find` twice and `uv python list`) are
started by `children.start_read` (16.8), unmarked, each in a session of its own on `/dev/null` with the signals at their
defaults, so that a question one asks at the terminal fails at once in its own words; each is waited for within
`release.py`'s 60 s, and its tree ended where it does not end in time, at a Ctrl-C, which exits 130, and at a SIGTERM, a
SIGHUP or a SIGQUIT, taken as a Ctrl-C is, after which `aw` dies of the signal, as a run does; the first of them alone
is taken, so that the second hangup a closed window sends does not stop the end the first began
(`tests/unit/test_aw_install.py`). It says one line of the newest release among the repository's
tags (`git ls-remote --tags`, as above) above the running one, its signature checked only when it is installed, or that
there is none; and one of the interpreter, from three reads of uv that need no network unless
`python-downloads-json-url` names a remote file: `uv python find
--managed-python --system 3.14`, the path of uv's own 3.14, and the same with `--show-version`, its version; and
`uv python list 3.14 --only-downloads --output-format json`, the downloads of 3.14 this uv knows. uv runs each Python
it looks at to read it, its `.pth` files with it, and would look at another project's: the virtualenv `VIRTUAL_ENV`
names, the conda environment `CONDA_PREFIX` names or a `.venv` above the folder, which `find` takes without
`--system`; conda's base (`CONDA_PREFIX`, where uv takes it for the base, as above) and the Python
`UV_INTERNAL__PARENT_INTERPRETER` names, which `find` runs with `--system` too; each `python3` on `PATH`, so an activated
virtualenv's or conda's own, which `list` runs with `--managed-python` too, but not with `--only-downloads`, which looks at no Python; and, where uv has no
3.14 of its own, the first `python3` on `PATH`, which `find` takes without `--managed-python`. So the reads run with
`VIRTUAL_ENV`, `CONDA_PREFIX` and `UV_INTERNAL__PARENT_INTERPRETER` taken out of their environment (`for_uv`) and
`PATH` whole, which a `uv` that is a script, a version manager's shim, needs to start, and none runs a Python but
uv's own 3.14, which a find runs to read it (H53's probes of uv 0.13.5; reviews 447 and 451). The line names uv's own 3.14, the one `aw install` syncs a release on,
or says, in uv's words, that there is none: its version as `--show-version` says it, its age the build tag in the
first line of `BUILD` in the install folder of the interpreter `find` names (read from the working folder); and the
newest known the highest patch of the default CPython 3.14 among the downloads, its age the tag in its URL, so that
a Python of another's beside uv, which `uv python upgrade` never goes to, is never taken for it; the downloads are
listed with `UV_PYTHON_DOWNLOADS=never` or `python-downloads = "never"` too, so the line is the same there; the
line says what this uv knows, not what exists ("the newest this uv knows; a newer uv may know a newer patch"). A read
that fails is said, and `--newer` exits 1.
**`--rollback`** takes no other option either: it goes back to the newest whole release kept in `releases/` that is
older than the one `current` names (than the release that runs, where `current` names none whole), as semver orders
them, not to the release installed before, so a second `--rollback` goes further back; the switch names the release
left and `aw install --version` of it, which returns there, and the help and the refusal of `--newer` and `--rollback`
together say "the newest release kept older than" this one. It is checked and made ready as any kept release is, and switches
`current` to it under the fleet's lock and the releases' own, with no network; with none kept it is refused. Before a
switch to a release older than the one `current` names (than the release that runs, where `current` names none whole),
`--rollback`'s or `--version`'s, the record of the fleet the run names (`fleet.json`, 16.9) is read where one is kept,
that fleet's alone: another fleet of the account that a newer release raised is refused by the older release itself
when it next drives it (`fleet/record.py`'s `refuse_newer`); and the older release's own Python is asked what it
reads (`fleet/record.py`'s `FORMAT` and `KNOWN`, from its `lib/`); where the record keeps `fleet.json` or a store in a format above what it reads, the switch is refused in one
sentence naming each, and the release that runs stays installed. A
fleet's home inside the data folder's `releases/` or `checkouts/` is refused (`fleet/paths.py`), since `install`
replaces the one and a cleanup
removes the other. `tests/unit/test_aw_install.py` holds it, with releases the test signs with keys of its own in a bare
repository of its own and a stand-in `uv`, the vault's key file beside `releases/` byte for byte after every case, the
person's git config sending hooks into the tree among them; and `tests/unit/test_aw_release_signers.py` holds the
tracked `release_signers` to the owner's one key, and `tests/unit/test_docs.py` the line
[Installing aw](../../getting-started/install.md) gives to that file's, its check's settings to `release.git`'s, and
its steps, run, to refuse a clone of a branch named as the tag, a tag signed as another release or by a stranger's key,
and a `PATH` with a relative entry, as `checked` and `verify` refuse the first three and `cleaned` keeps the
last from git.

**A release's check: `release.py`.** A release is an annotated git tag the owner signs with an SSH key (`git tag -s`
under `gpg.format=ssh`, at their own terminal); nothing is built, uploaded or copied, and the tree is the tag's tree.
`verify(job, tree, tag, signers, env)` checks one: the tag, held first to the `release` pattern, is read as
`refs/tags/<tag>`, so that no branch or other ref of that name stands in for it. git chooses the verifier from the
signature's armour, never from `gpg.format`, which it reads only when signing: an SSH block goes to `gpg.ssh.program`
with the allowed-signers file, an OpenPGP block to `gpg.openpgp.program` or `gpg.program`, an X.509 block to
`gpg.x509.program`, each of which the person's `~/.gitconfig`, an include or the tree's configuration may name, and
the signers file plays no part in the last two. So every git the check runs is given, with `-c`, which wins over every
file: `gpg.ssh.allowedSignersFile` the signers file, `gpg.ssh.program` `ssh-keygen` (which git runs as
`ssh-keygen -Y verify` under git's namespace, `git`), and `gpg.program`, `gpg.openpgp.program` and `gpg.x509.program`
`/usr/bin/false`, which reads nothing and passes nothing. And before git is asked to verify, `git cat-file tag` reads
the tag's object, and a tag whose signature block (the last armoured block, as git finds it) does not open with
`-----BEGIN SSH SIGNATURE-----` is refused in a sentence of its own, an unsigned tag among them. Then `git verify-tag
-v` checks it in the tree. Each child is the run's (`runs/children.py`, in a group of its own, on `/dev/null`), within
`SECONDS`, past which its group is killed; each is handed the run's environment without any `GIT_` variable, so that no
`GIT_DIR` points it at another repository and no `GIT_CONFIG_PARAMETERS` undoes its settings, and with `PATH` cut to
its absolute entries (`os.defpath` where none is left): a child runs in the tree, where an empty or relative entry
(a leading `:`, `bin`) would find the tree's own `git`, or git the tree's own `ssh-keygen`, and the pins name a program,
not its file. The check still trusts the tree's own `.git/config` beyond the pins: one that makes the tree a partial
clone has `git cat-file` fetch a missing object through a command of the config's choosing. What holds is that the
person's own git wrote that file, never the release: in both of H14's trees, the clone `install` makes of a release's
tag and the checkout the person cloned for a first install's `--from .`. It returns nothing where
git passes the tag and the tag's own object names it `<tag>`, and otherwise one refusing sentence, git's own words and
every value it names (the tree's and the signers file's paths, the name the tag's object gives) through
`text.one_line`: a lightweight tag, an unsigned one, a key the file does not name, a line whose `namespaces` leaves out
`git`, one whose `valid-after` is still to come or whose `valid-before` has passed. git checks those two dates at the
tag's own date, which its signer writes, so a key is retired by taking its line out of the signers file a later
release carries, never by `valid-before` alone. A signed tag under another tag's name (an older release offered as a
newer one) is refused by its object's name. The tracked `release_signers` at the checkout's top is the file a release
is checked against, one allowed-signers line a key, each allowing `git`; it holds the owner's one key (O4), entered
by H14. `tests/unit/test_aw_release_signature.py` holds it, with Ed25519 keys and repositories the test makes,
the system's own `git` and `ssh-keygen`, and a stand-in verifier that calls any OpenPGP or X.509 signature good.

`tests/unit/test_aw_cli_parse.py` holds all of it: every option of every verb in both spellings, the refusals and that
none says a value or has a usage block, a negative number by 3.13's rule and `argparse`'s two exceptions each held to
its pattern, `--detach`, `default_vm`, `RunWords`, in `run_words` and in the program, the
dispatch's refusals, what a refusal imports, and the launcher run in checkouts the test makes, with a stand-in `uv`,
through links, from folders whose version manager picks another Python or that hold a planted module, and with a
`PYTHON` that is no virtualenv's or cannot be run; every line it says that names a path or the program said as it is,
from checkouts in folders whose names a shell would split or hold a backslash before `n`, `t` or `c`, its three
sentences with the program as the printer quotes it, a path typed that starts with `=` among them, and no `echo` in
it. `tests/unit/test_aw_cli_rules.py` holds the rules and `deploy`'s
question: every rule is named by the verbs whose rows run it; each refusal of a rule or a habit, and each of the
parser's own, is run through the launcher, the words, status and sentence of each written there; each case of a rule is
refused by the rule its code names, each case of a habit says its habit's sentence, and each of the parser's own is the
parser's sentence in the test's process too;
`--repos`' 2000 characters taken and 2001 refused; each name the names habit splits a verb's words into held to the
pattern, through the launcher and with the pattern narrowed, as `host --for`'s are; no rule says back a value that may
be a secret, over every case of a rule with each value of free text its verb takes (held to `text`, `assignment`,
`path` or `secret_file`) typed as one, and one it says back
has met its pattern first; the check answers alike as words and as JSON; the question
is asked at a pseudo-terminal, typed and with none; and no file of the tree names the recorded command line of v2.7.0,
which no test holds `aw` or the `justfile` to.
The printer's own test is 16.2's.
`tests/unit/test_aw_cli_help.py` holds help and the reference: every verb's help shows its options and words in the
table's order; `aw help` lists every verb and no recipe of the repository's own, the options before a verb, and its
closing paragraph with `-v` and `--set`; each option with its value's placeholder; each verb's usage line, written
there, a verb that needs its word refusing none once built, and the placeholder of words a verb refuses whole refused by
its own rule; the form of every value the table holds to a pattern, in words, for every option and words of the table
and of the maps `tests/unit/test_aw_cli_words.py` writes by hand, with the example and the words they name, in help's
row and in the refusal of a value outside it alike, `--attended` before any verb among them, and none for the words of a
verb that refuses any, never the pattern itself, and no empty default; `--set`'s row naming its placeholder, never
`name=value`; `release`'s rows saying one adopted machine; an option of a later card's left out; `[options]` in the
listing; help as wide as its terminal, `COLUMNS` first, between 72 and `WIDTH`, and `WIDTH` with none; with no terminal
and at 80 columns, every row of the listing and of every verb joined again equal to the row unwrapped, its lines after
the first at its text's column, and at every width from 72 to `WIDTH` no line broken inside a piece and none longer
than the width but one piece, the program as `aw` and from a path with a space; a refusal and the reference unwrapped;
the tests that read a row's end reading it joined again; through `tools/aw` and the launcher, `control` refused as no
verb; what each imports; and that the reference gives a row for every verb but `help`, every option but a later card's
and the words, each value held to a pattern with its words and then its pattern as code, and no row split by a `|` or a
code span holding one; and escapes a cell as `tools/docs.py` does.
`tests/unit/test_aw_cli_imports.py` holds the quick commands to what this section says they import: `aw` alone, help,
`--version`, a refusal of each kind, and the reads `logs`, `cancel`, `host`, `settings` and `status`, each read once its
verb has a handler and skipped by name until then, run through the launcher of a checkout the test makes with a fleet of
the test's own, load none of pydantic, Ansible, Jinja2, the MCP SDK or `engine/`, and nothing beyond the standard
library and `claude_vm` but a YAML reader, for the reads of the fleet's files, and `pyrage`, for the two that open the
vault, `settings --all` and `status`. What a run loaded is `sys.modules` at its exit, written by a hook of the test's
own in the virtualenv it activates for the launcher, since `-X importtime` lists no module the dispatch loads by
`importlib`. `help deploy` and `logs` are held to a list of every public module they load, which only gets shorter, and
the parser's formatter asks for no colour, whose module `argparse` would load for text `aw` never prints.

`aw status` runs status's engine, `lib/claude_vm/status/engine.py`, in the command's own process, with settings
worked out from the fleet's files in place of the ones 2.x's `status/settings.py` asked Ansible for or kept.
`cli/status_inputs.py`'s `load` gives the engine the dict 2.x's `settings.load` gave it, key for key: the registry's
defaults under the fleet's `settings.yml`, the host's own file and `client.yml`, with the run's `--set` values on top
of them all, and the host's `host.yml`, its anchor and the vault's secrets. What `--set` gives is typed by
`fleet/overrides.py`'s `run_values` before any file is read, so a name that is no setting's, a secret's row and a value
of the wrong type are each refused first, never said back, and once the vault is open a value that is one of its
secrets is refused too. The host is the one `fleet/hosts.py`'s `reach` picks, and its API is read by the client every other verb opens it with
(`fleet/opened.py`'s `client_for`, 16.5): the token goes on no connection whose certificate was not held to what the
host keeps, and a host held to its own certificate is read at an address that certificate does not name. Its `read`
alone is called, so every request aw status makes is a GET, and one that takes longer than 10 seconds is no answer.
Status's own ssh options open no shared connection: only the SSH runner's `ensure` opens a master, so a probe rides one that is open. Nothing
of 1.x's is named, and nothing is kept but apt's answers for a VM, in the host's folder of the fleet's state
(`fleet/paths.py`'s `status_cache`). `cli/status.py`'s `main` is the handler:
a refusal is said before the engine starts, and exits 1, as the parser's does (16.2). The engine's `run` takes
the loader as a parameter, `status_inputs.load`'s; and every wait
of its main thread on the API's answers and on the probes takes slices, as `_off_main`'s does, so a Ctrl-C lands within
one even where a signal wakes no wait of a lock (macOS). `status_inputs` imports nothing of `lib/claude_vm/status/`, and
`cli/status.py` takes two names of it, the engine's `run` and `status/hosts.py`'s.

With more than one host, and neither `--host` nor a VM named, `aw status` reads every host at once, a child each: the engine is not safe twice in one process. `status/hosts.py`'s
`run` draws and merges them, given how a host's read is started and the program's name. A child is `aw --emit status --host <host>`
with the run's `--only` and `--set`, started by `children.start_read` (16.8): it reads its host alone, as `aw status
--host <host>` does, from that host's settings, anchor and token and into that host's folder of `status_cache`, and
writes what lands, then its finished report, as JSON lines. The vault's key is opened once, by the run that draws, where
a `vault_key_command` may ask at the terminal, and handed to each host's child on its standard input (the machines'
own read, below, is handed none, and opens no vault); so a vault that does not open, or a refused `--set`, is one
refusal, exit 1. A host whose files cannot be used, or that does not answer, is said in its own part, and fails the
run only as the current host. Where no host is this computer's current one they are read all the same, a line under
the report's title says how to make one current, and only a run no host answered fails by it.
A Ctrl-C ends every child and what it started, and exits 130, and so does the first SIGTERM, SIGHUP or SIGQUIT, before
the first child starts and once every child has ended too, with no traceback; one the run was started with ignored stays
ignored. A SIGQUIT is never left to its default, which would leave the reads running: it goes on as the first of SIGTERM
and SIGHUP taken, and where both were ignored, as a SIGINT, each held off a child's start. The screen is finished before
the run says it was interrupted, a signal while it is made, in the merge or as the reads are ended too, so that its
erase at exit leaves the line. A host's child given no key on its standard input is refused: it never opens the vault
itself.

The engine takes the reader of the fleet as a parameter beside the loader, and the program its own messages name. aw status gives it `cli/status_pool.py`'s `Pool` and `aw`, and its settings give every command the model and the drawing
name printed whole by the printer, with the host's flag (`status_inputs.lines`, read by `status/model.py`'s
`printed_line`, each VM's name put in its place), so that no line of aw's is written by hand; and where its words
name a file or a setting of an inventory's, `status_inputs.ways` gives the fleet's, read by `printed_line` too. Where Proxmox
was not read, the way on is the one whose key came with the reason (`engine.py`'s `Run.unread`): the reader's own, of
the client's error, or the engine's, never one told by the reason's words. A disk smaller than `vm_disk_size` is no
difference to apply: no run resizes a VM's disk, which `engine/create.py` sizes at its making alone. Nor is Proxmox's
copy of the keys (`sshkeys`), which configure never changes (card G50, from X42, where every VM said its keys
differed): the probe reads the VM user's `authorized_keys` instead (its `keys` read, sent with the access section by
`Run.asked`), and each key of `vm_ssh_public_keys` the account lacks, compared by its
type and base64 alone, is a line naming its fingerprint, with the configure line that puts it there; no repair line is
given for keys. Each key line of the files sshd reads for the account, as `sshd -T` tells the probe's root (card J19a;
`.ssh/authorized_keys` and `.ssh/authorized_keys2` alone where it does not: the line then says so where the probe was
not root, and where root's `sshd -T` failed an `unread` line of its own says why, sshd's last line), whose key the
list does not name (card J19) is named by its fingerprint and file in one line of its own, 64 at most and how many more,
with `deploy --only configure --remove-key <fingerprint>`'s form, a VM's or a listed machine's alike; nothing is changed
([§16.10](10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2), "A machine's key lines"). A line lets a key in as `sshd` reads it: lines end at a newline alone, its options are read quote by
quote, and a key behind `cert-authority`, `principals`, an option `sshd` does not know or a past `expiry-time` (ASCII
digits alone), or in another key's comment, is not held. A repair's note says no more that a new cloud-init instance
regenerates the host keys of a VM whose first deploy finished: the system play's drop-in keeps them (16.10). For one
whose record's stage is not finished it says the keys may be regenerated, since no read says whether its image or a
configure of some parts wrote the drop-in; and a changed key's line names a rename before a configure or the VM's image
set it to keep its keys. The fleet is the pool's
members, never a tag: each one's configuration is read before a VM is drawn and judged by `pve/ownership.py`'s one rule
(`Member.read`, `refusal`), with the members that carry its UUID as its twins, templates among them, found by
`ownership.twins`, the one function the engine's reader calls too, so that status and every verb that changes a VM never
part; a member on a node that is down cannot be read, so it is never judged and never a VM of the report, only one
"unread" line; a member the rule refuses is a line of its own (one with no record says it is not this fleet's, never
changed, and gives the `destroy` line that deletes it under `destroy_allow_unrecorded`), and one whose configuration the
token may not read is not read. A record's job that is no job's line (`pve/record.py`'s `JOB`, 16.4's `claims.py`)
leaves the record unread, a problem line, never a `logs` line; another computer's run on a VM is said as a run from
that computer since its start, with the `logs` line to run there. Its record gives its stage,
its own repositories, whether it joined the tailnet, whether it was made with a size of its own, and whether an agent's
run made it, each JSON row's `made_by_agent`, the automation account it was made with, `automation` ("" for
none), which a controller's reach logs in as (16.11), and whether its GitHub App token may push, `push`, which with its
own repositories (`own_repos`) a controller's mint narrows its token by (16.11); what a run switched off for it,
which its later runs keep (`switched_off`, a list of the switch-off list's names, said under its row in VMS); an unapplied change (`unapplied`) is
"yes" where the record's `converged` is not the digest the host's settings and the code make now
(`guest/desired.py`'s, given as `desired`), said with the `deploy --only configure` line that applies it, "no" where it is, and "not known" while the record keeps
no digest to compare or the code is not read; a new token of the host's makes it "yes", until its next configure,
for each VM whose digest holds the password (passwordless sudo off, where layer 1 runs at every configure), and the
template
is judged by `pve/template.py`'s `judge`. A VM this computer has filed no host key for is never dialled (status takes
none): its SSH sections are one line, naming the run that files its key; where its record says a key was filed before
and the fleet's vault holds none, the line that puts it there, run on the computer that made it. A known-hosts file
that cannot be read is said as that, with its path, never as a key not filed. Where the pool's mark
refuses this
computer's changes (`fleet/mark.py`'s `refusal`, every changing run's rule), that is a problem line too. A job a VM's
record names that this computer has no record of is said as another computer's run, and one of this computer's that was
lost as lost, each with its `aw logs` line. Under `proxmox_audit_scope: node` a storage lists another VM's disk only
where the token holds
`VM.Config.Disk` on it, which the grant on `/vms` does not give: so each VM outside the pool's configuration is read,
after every read of the fleet's and only where the storage or capacity section is asked for, and only each disk's
storage and size are kept of it, so the storage's figure is a floor, and says so. Under `pool` they are not read at all,
the node's other VMs are shown empty and one line says so. Every line a report says names `aw`, each the printer's; the
JSON document gains `known_at`, the run's own time.
`tests/unit/test_aw_status_pool.py` holds it against the fake: the pool's members by their records are the report's
VMs, with every key the report has kept since 1.x and `known_at`; GETs alone;
each new line; each way on by its key; a host held to its kept certificate; two hosts; both scopes; and nothing of a VM outside the pool but its disks' sizes in the report, the
JSON or the log.

`tests/unit/test_aw_status_inputs.py` holds `load`'s keys and each of its differences from 2.x's settings, with why,
for E4's fleet folder and with a setting of each file's and each secret set, and the refusals; `tests/unit/test_aw_status_hosts.py` holds a fleet of two hosts, each read with
its own API, token and settings, and both at once; `tests/unit/test_aw_status_live.py` runs `aw status --json` against
the fake, and a Ctrl-C while `read_fleet` waits on a probe and on the API's answers.

**The machines `machines.yml` lists** (card J4). `aw status` reads them beside the pool's VMs, the SSH half of a row
alone: `status_inputs.listed` makes each one known as a VM is (its own account as `vm_user`, its settings resolved as a
listed machine's, `resolve(home, ADOPTED, machine=<name>)`, no secret of the vault held against it) and reached at its
own address, port and account, with status's strict options first and its host key checked in the product's known-hosts
file under its identity (`HostKeyAlias=agent-warehouse-machine-<name>`, never its address); the VMs' password is never
handed to one, and its sudo is asked with `-n` alone. `status_pool.Listed` gives the engine, through two methods of its
reader (`listed`, `machines`), each machine to probe once the pool's members are known, or once Proxmox was not read,
and its row after the VMs': kind `machine`, every key a VM's row has and Proxmox's null (`vmid`, `node`, `drift`,
`created`, `config`, ...), its own `user` and `port`, its memory and uptime from the probe (`mem_source: "guest"`), its
VMID drawn `-`; and every VM's row has kind `vm`. Its lines are its own where a VM's would be false (`status/model.py`:
the lines of its own in `MACHINE_LINES`, said by `_for_machine`; its account and `-p <port>`, where the port is not 22,
put by `_login` into the lines it shares with a VM; and the branches of `_ssh_refusal` and `_ssh_items` on `_is_machine`
that drop a VM's way on): no Proxmox console, no new VM's host key and no rename. Its keys lines, a listed key missing
and a key line no list names, name its configure as a VM's do, since a listed machine's configure is a VM's (cards J7,
J19). Where one host is read, a machine whose name
its pool lists is `machines.yml`'s refusal, `fleet/machines.py`'s `load` asked with the members' names as every verb
asks it, said as one unread line for `machines` in place of them all; with several hosts the machines' own read holds
them to no host's pool. One whose key this computer has not filed is never dialled, and says so with its `deploy
<machine>` line and what that deploy does (refusal `unkeyed`, `MACHINE_LINES`' line, never cut as the hop's words
are): it files the key from the fleet's vault, asking nothing, where the vault keeps it, else at a terminal alone, on a
`y` to its fingerprint, and asks before it adopts an unmarked machine (card J8a). A changed key's way
is that deploy at a terminal, which replaces the key here and in the vault on a `y` to both, never a hand edit of this
computer's line. Status's own probe refuses a Python older than the helper's floor as the helper's script does
(`reach.probe_script` carries `bundle.FLOOR_REFUSAL`, read back by `remote.below`), so a machine below it is one unread
line, `floor`'s, naming the system it needs (a VM's, the template to make it again from), through sudo as without,
and no line advises a run the floor refuses (X23 case 10). The refusal's kind is status's own: a probe's document
that names one is read without it (review 511's F9). Where no
Proxmox host is read (the reader's `reads_proxmox` false: `status_pool.Hostless`, from
`status_inputs.hostless`, with no host, no vault and no password) they are read alone: a fleet with no host folder, a
run whose every name is a listed machine's, and, with several hosts, the machines' own read, one child more named as
their host is (`machines`, `--emit --host machines`) beside each host's, whose own reads list none, so that each is read
once; that child alone is handed no vault key. A machine's CPU count and root disk are not read: the probe reads
neither, and adding them changes the probe's document. The `vms` section reads a machine as the SSH sections do
(`model.status_listed_read`), since its row's uptime and memory are its probe's: its system part, but apt's
simulation, which only `system` and `work` ask (`Run.machine_sections`); its system part's items (a reboot, a part
not read, upgrades) are said only where the run asks that part (`_system_asked`), as a VM's are. A machine's alias is the block of the managed
SSH config that records the listed machines' origin and this fleet's ID, as `engine/aliases.py` writes and owns one
(`model.status_listed_aliases`, read by `status_inputs.listed`, its pattern held to that module's): where it is there,
the lines that say ssh to the machine name it (`ssh -t pi ...`, its gh line too), since it carries the identity, its key
file and the computer's own route, which `<account>@<address>` does not; the ACCESS row names it as a VM's; and one
reached with none, the aliases on, is said with its own aliases' line, `deploy <machine> --only ssh-config`, which
opens no host and says why where it cannot write the block. A machine's role lines name its whole configure
(`deploy <machine> --only configure`), never `--tags`, which on a machine not adopted, or adopted and unfinished, is
refused. A read with no Proxmox host lands a fleet with no template (`status_fleet`'s
`hostless`), so no STORAGE line says one; and the ACCESS table's LAN column is as wide as its longest address and two
spaces, at most 17 (an IPv4 address and two), so a 15-character address never runs into the next and a row stays
within the report's 100 columns: a longer host name is cut with `…`, two spaces still before the next column. The probe
reads its adoption marker as its account by J5's own read (`lib/claude_vm/guest/helper/marker_read.py`'s `at`, the
reading half of the helper's marker verbs, which the probe carries as it carries `keylines_read.py`, so that its script
carries no writer: `/var/lib/agent-warehouse/adopted` looked at by `lstat`, opened `O_NOFOLLOW` and `O_NONBLOCK` only
as a regular file of root's, `status_probe.py`'s `MARKER_OWNER`, that root alone may write, at most `MOST` bytes, which
equals `guest/marker.py`'s, and confirmed the same by `fstat`; absent, unreadable with the reader's reason, or present),
asked of a listed machine alone. `status/found.py`'s `held` takes the answer by `guest/marker.py`'s `read_line`, deploy's own, and says its state
by `state`, the rule J6's `state_of` reads (16.4), against this fleet's ID (`fleet_id`, from `fleet.json`): the
machine's `ssh.marker` in the JSON, its state, the reason, the other fleet's and the controller's IDs as `parse` held
them, never a byte of the marker. Each state a run refuses is a line of the machine's (card J21, `MARKER_LINES`, with
the deploy that takes it): no marker a thing to do (`aw deploy <name>` at a terminal, or `--adopt`), and another fleet's,
a controller's, one that cannot be read (with its reason) and something in its way each a problem, so the report ends
1 and never says nothing is wrong; a marker of this fleet that names no first whole configure (card J7e, 16.4) is one
line to do, `MACHINE_LINES`' `unfinished` with its `aw deploy <name>`. The read decides nothing: deploy reads the
marker again by J5's helper. A read the probe reports failed (one past its limit), or an answer of no such shape, is
an unread line of the machine's, `its marker was not read: ...`, and the exit 2, as for a machine not reached (review
557's L1): never nothing said.
`tests/unit/test_aw_status_machines.py` holds it: the fleet's report
with one machine added, aw's own with none listed but for the machine's row, a machine read under its identity, strict
options first and no password though the vault holds one, beside one never dialled; one read with Proxmox's listing
refused, and none where the pool lists its name; two hosts and one machine read once; no request to the fake where no
host is read, exit 0, or 2 where a machine is unread, and nothing written but the status cache; an unfinished marker's
line through the program, and each state a run refuses (a link, a file the account may not read (root's 0600), another
fleet's, a folder, bad content) through one run of the program over stand-in machines; the probe reading by
`marker_read.py`'s `at` for root (`MARKER_OWNER` 0), whose every case `tests/unit/test_aw_marker.py` holds; the state
of every marker J6's table holds equal to `state_of`'s, and its line in-process, a read that failed and an answer of no
such shape unread; and each of a machine's own lines, the floor's and the unfinished marker's among them.

**The agents' tools: `cli/mcp_backend.py`.** The backend of the agents' server
([§7.12](../custom-code.md#712-libclaude_vmmcp--the-agents-servers-parts)), whose 2.x backend over the recipes K27
deleted: it is no module of `mcp/`, since nothing of `mcp/` imports the program's side (16.1). `tools()` lists the fifteen
tools: one for each tool the table's column `tools` names (`settings` and `settings_set` both run `settings`, `hosts`
runs `host`), and the server's own reads of the state folder's jobs, `log`, `jobs` and `job`, which run no verb. A
tool's schema is a small function of its verb's row (16.2): one flat object, `additionalProperties` false, a property
for each option and the verb's words whose fate for that tool is `property`, with exact JSON types (a string, a
boolean, a list of strings for several words), the table's pattern as `^(?:<text>)$`, since a JSON Schema pattern is not
anchored, or its `agent_pattern` in its place where the table narrows an agent's value (`deploy`'s and `code`'s `set`,
`switch_off`: one of `schema/switches.py`'s list as `false`, which a client refuses before the call), and the table's
help said through `said` with that pattern's form as the description; a word the verb needs (`code`'s,
`release`'s) or its tool does (`agent_needed`: `destroy`'s names, `cancel`'s job) is required, and refused when none is
given, so that no default is implied through an agent, and a tool whose verb's run is a job has the server's own `wait_seconds` beside them. The
module holds no fate, reason or tool's name of its own: a fate the table does not write for a tool raises `Unfated`,
naming the verb, the word and the tool. `command(tool, arguments, given)` is the command line a call runs, the
printer's `argv` with `refused` false, so `settings_set`'s value reaches the run: each value one argument word, never
through a shell; each fixed value the table writes (`--json`, `init --no-prompt`, `--detach` on every verb whose run
is a job), and in `given` those the server works out for each call (`--confirm`'s names, `--attended`), each a value
(an empty one is the server's fault, `TypeError`, since `--confirm=` with no names would reach the default VM), the only
words before the verb, since `aw` reads its settings from the fleet's files. A call is refused with `Refused`, before any
child starts and in a sentence for the agent: an argument the tool does not take, with the table's reason (`--set` but
on `deploy` and `code`, `-v`, `--take-over`, `logs --follow`, which would wait until the job ends, and the rest), before
`given` is looked at,
so a `destroy` call that names `confirm` hears the table's sentence; a verb's word that starts with
`-`, which `aw` would read as an option, while an option's value that does is written `--long=value`, one word; then
what the one check refuses, its rules among them (`settings.5` refuses `settings edit` beside `--json`, which both settings
tools give, so neither opens an editor on the person's screen), so that the printer's words that the program is at fault are never
said of an agent's value; and last a line the printer will not write, its `Unwritten` said as the refusal. It imports
`schema/` and the standard library alone. `tests/unit/test_aw_mcp_tools.py` holds the tools against
the table: every verb a tool or a reason, every option and word one fate for each tool that runs it, one added with
no fate failing by name, every verb whose run is a job started detached; each word a tool does not take tried and
refused with no child started; a value with a space one word, a word with a leading `-` refused; the schemas valid,
exactly typed and anchored; the descriptions the table's; the check before the printer; and a scan that no fate is
written in the module.

**The agents' server over the program: `cli/mcp_serve.py` and `tools/mcp`.** The server's reads answered by `aw`
run as a child, through one seam in `lib/claude_vm/mcp/server.py`: its `Server` takes a backend, and asks it a
read's command line, its environment, its name in a sentence, the vault's refusal and each tool's schema. Since the
flip (K14) `tools/mcp` builds it with `Program`, this module's, its one backend, and a 2.x registration is refused per
call naming `aw mcp` (`tests/unit/test_aw_mcp_server.py` holds it); nothing of `mcp/` imports the new side (16.1). Its configuration is the
registered command's arguments alone: 2.x's, read by `mcp/config.py`'s `parse` unchanged, and six of its own, each
`--name=value`: `--program`, the executable `aw` every read runs, a checkout's launcher, or a release's `tools/aw`,
which a run starts as `<--python> -I <program>` (`Registered.starts`), the release's own environment as
`~/.local/bin/aw` runs it and never the launcher, whose `tools/env-run` would find no checkout's environment there; the
checkout is read once, at the server's start, its links resolved by one `realpath`, and `--python`, `--program` and the
server's own `sys.path` are re-based on that one reading where they lie under the registered checkout (`rebased`), any
other with its folder's links resolved (`resolved`); a release's program is told by its place, `<checkout>/tools/aw`,
and `main` keeps the one configuration it read for `build` and its `chdir`, so a switch during the start never mixes
two releases nor drops `-I` and `--python`, and a release's `current` switched under a living server changes neither a
run it starts nor a module it imports later: that session keeps its release, and the next one Claude Code starts runs
the release `current` names then; `--fleet-home`, given to each run as
`AGENT_WAREHOUSE_HOME`; `--state`, the state folder, for the server's own reads of the jobs; `--vault-key-file`,
given as `AGENT_WAREHOUSE_VAULT_KEY_FILE` (16.9), a path the server never opens; and `--config-home` and
`--state-home`, the terminal's `XDG_CONFIG_HOME` and `XDG_STATE_HOME` where they are not the defaults, given as those
two, since `fleet/paths.py` places the installed home's state folder and key by them: a run's state is then `--state`
and its key the terminal's. The module names each variable only where a run's environment is given it, and opens no
file, which a test holds by its syntax and on which the fleet scans' exceptions for it rest. A command line that lacks
one of the first three, as 2.x's mcp recipe registered it, names one twice, or gives 2.x's
`--vault-password-file`, is the refusal each call is answered with, naming `aw mcp`: the server never exits at its
start. A call that gives an argument its tool's schema has no property for is refused with `cli/mcp_backend.py`'s
`command`'s sentence for it, before the SDK, which checks a call against the tool's function alone, would drop it;
each tool's function takes its schema's properties exactly. A run's environment is `mcp/environment.py`'s allow list
(`mcp/environment.py`) with those variables, never the session's: nothing of Ansible's,
Python's, `just`'s or Claude Code's, no `LOG_DIR`, and no proxy (`HTTPS_PROXY`, `ALL_PROXY`, `NO_PROXY`, in either
case), since any project's settings set the session's environment and a proxy named there would carry the run's every
request, the token's among them: a run of the server's reaches the network as `network_proxy` says, and a proxy that
needs a user and password is a terminal's alone. Its standard input is `/dev/null`, its session its own, its signals at
their defaults. It lists the reads, and the run tools below: `status`, `settings` and `hosts`, 2.x's tools with their bodies unchanged
and the table's schemas; `logs`, which takes the table's job; and `log`, which reads one job's text log through `aw
logs <job>`, by the job's ID or by its log's name, whose job the list `aw logs` prints names (`job_of_log`), a part at
a time as 2.x's `log` did. Every result is `mcp/results.py`'s, under 40 000 characters with the note that text
from the machines is data. The server process imports nothing of `engine/`, `pve/` or `fleet/`, nor Ansible.
`tests/unit/test_aw_mcp_server.py` drives it over stdio with a stand-in `aw` that records what each run was given and
prints the canned reports the 2.x server's tests printed, and holds the same results for them: the tools and their
schemas; the report with the head and the note; each run's words, its environment against every variable a session
could set, `ANSIBLE_ARGS` and the proxies among them, its standard input, session and signals; `logs` and `log` by a
job and by a name, a part at a time, and the names refused; a warning on standard error; a change to what the server
runs; the refusals of a command line; the variables equal to the engine's own; and, in a process of its own, that
building the server and answering each read loads none of the engine's modules.

**The run tools: `cli/mcp_runs.py`.** `deploy`, `login`, `code`, `install` and `init`, each with the table's schema,
start `aw <verb> --detach` with the call's words as a child of the server's (standard input `/dev/null`, a session of
its own, the signals at their defaults, `mcp/environment.py`'s allow list), `--attended` as `mcp/server.py`'s `attended` works it out, and one
variable more, `AGENT_WAREHOUSE_MCP_SERVER`: the server's own ID, sixteen hex digits `Program` makes at the server's
start, which the run takes out of its environment and writes as its job's starter, `{"kind": "mcp", "server": <id>}`
(16.8's detached run). No person's command line gives it: `--detach` at a terminal writes `detach`. The child is also
handed the write end of a pipe at its number, named in `AGENT_WAREHOUSE_MCP_CODE` (`pass_fds`), whose read end the
server keeps for that job (`Program.handed`): the one way a GitHub device flow's one-time code leaves the run (card I8,
16.4's `providers`, 16.8's `handed`) but, under `login_desktop`, the clipboard, never its record, its `waiting`, its
text log, an event or a command line. The
starter says the job's ID once the run holds its locks, and the call follows the job from the state folder, `--state`'s
`jobs/`: each line its text log adds, from a byte offset, sent as progress without the tailnet's account
(`text.without_account`, as every result and error of the server's is, in the one place a tool's call passes,
`Served.call_tool`), until the record's `waiting` names a wait
for the person that this server has not said yet (a lock's wait, which names its `section`, is none), the run's end, or
`wait_seconds`. A wait returns the job's ID and the offset to go on from, `job(id, since)`, past the wait's own line,
which the text log holds before the record names the wait (16.8's events), and, where the wait says `handed` (GitHub's
wait for the code the run wrote on that pipe), the newest line the pipe holds (`handed_over`) beside the wait's text, as
the `login` result gives the code, through `visible_text`'s note: a run's sign-ins wait one at a time, each line is
written before its wait is named, and every line is read once, so an older line, whose wait ended unseen, is dropped and
never shown at another. Where the run's starter is another server, or this one before a restart, the wait says that
this server was not handed the code and how the run ends sooner (`FOREIGN`). The end returns what the log said in the
call, each machine's outcome by its name, and `NEXT STEPS`, an end other than `succeeded` being the call's error, and
the pipe's read end is closed, whatever it holds left unread; each start or follow of a run first closes the read end of
every run whose job's state says it runs no more (`swept`), so that a run no call followed to its end holds none. A
person's stop of the call (Esc, `x` in `/tasks`, `mcp/cancels.py`) stops a run this server started by `aw cancel
<job>` run as a child and left to end it, and a stop before the job is said is the starter's Ctrl-C; any other end of
the call leaves the run, which outlives the call and the server. `jobs` is `aw logs`'s list, and `job` follows any job
of the state folder, once `aw logs` has read the store, which it refuses where it is newer than the program reads
(`record.refuse_newer`), as `cancel` does; `cancel` stops only a job whose starter is this server by its ID, a
terminal's or another server's (said as another server's, or this one's before it restarted, since a server's ID is
made at its start) refused by name with the line that stops it at a terminal, and follows it from the log's
end for 45 s (`CANCEL_FOLLOWED`): to the run's end, or else the answer that it is still running, with the `job` call
that follows it on. Before any child starts, 2.x's server's refusals hold, said with `aw`'s lines: the branch
guard (`main` with no tracked change, unless `aw mcp --any-branch`; none for a release, a clone of its tag, told by
its `release.json` as `fleet/paths.py`'s `kind` tells it, 16.4), a change to what the server runs, `deploy`'s names
and its host where more than one host may take a new VM (`aw host --json --for`), `code`'s session, and `install`'s and
`init`'s human gate. **Where a run carries from.** Every child starts in the checkout. `deploy`'s and `code`'s child is
also told the calling session's folder in `AGENT_WAREHOUSE_MCP_FOLDER`: `CLAUDE_PROJECT_DIR`, which Claude Code sets to
the folder the session runs in and a project's settings `env` cannot change, while it is an absolute path to a folder
and neither it nor its real path holds a control character (`session_folder`, by `started.py`'s `held`): a path that
holds `{{`, `{%` or `{#` is carried as any other, since nothing renders it. Its run carries the session's repository
from that folder as one started there at a terminal does (16.3's `started.py`, which holds the folder again); the
repository sync's origin match then holds the carry to that repository. Every other tool's child, and one whose folder
is gone, relative or holds a control character, carries none. **The runs' environment.** The server's children are
given the `PATH` `aw mcp` recorded and no `PYTHON` (the allow list's: a project's settings set the session's), and
every one, `deploy` and `code` among them, runs from the checkout; a release's runs start no launcher (`--program`,
above), and in a checkout the launcher takes `python3` on that `PATH` where it is a virtualenv (`told`), the one the server runs on
where `aw mcp` ran with it active, and never the checkout's own for a session in another repository;
`aw mcp` run with another project's virtualenv active would record one that `aw install` then syncs. So, from a
checkout, `install` is refused before its child starts where `python3` on the recorded `PATH`, looked for from the checkout as the launcher
looks, is a virtualenv's (a `pyvenv.cfg` above its folder) other than the one the server runs on (`--python`'s), naming
the folder and the line to run at a terminal (`install_refusal`); from a release it is never refused so, since a
release's `aw install` syncs its own `.venv` alone. **The cap on what agents create** (`cap_refusal`): before a `deploy` that may create a VM (names
given, no `check`, `only` none or `provision`) the server reads `agents_vm_cap` (`aw settings agents_vm_cap --json`;
default 5, and 0 is no cap, which reads nothing more) and the named host's VMs (`aw status --json --only vms`, with the
call's `--host`, or the host `aw host --json --for` places the names on, else the current one), and counts, one by one,
the rows whose `made_by_agent` is true (two names that differ only in case are two VMs, as the engine finds and makes a
VM by its exact name): the mark the create writes in the VM's record from a job whose starter is a server's. The mark
lands only after the clone, so the count also takes, from the state folder's records, each name the running deploys
agents started on that host were asked for (the record's `inputs`, which `engine/deploy.py` writes before the run says
its job) or are making (`making`) that no row has exactly, each once and none folded to lower case (`under_way`): one
run asked for `Eta` and `eta` makes both under one lock, and a second run's `eta` beside a first's `Eta`, counted too,
is one its lock would refuse anyway. The records are read before the VMs, so that a run that marks its VM and ends
between the two reads is counted in one of them; and one lock of the server process's is held from the cap's reads until
the run has said its job, so that calls to that server made at once, or one after another while a run goes on, each see
the runs before them. The names are taken as the run takes them (`cli/habits.py`'s `names`: a word split at its commas,
`_` read as `-`, each once), and each one no row and no run under way has exactly is one the run would create; where the
count and those pass the cap the call is refused with the count, the cap and the setting's name, asking no one and
starting nothing. The count is Proxmox's, so pruning the job folders leaves it, a VM destroyed lowers it, and one whose
notes a person edited so that the mark is gone is a person's; it is the named host's alone, so another host that does
not answer stops nothing, and a host whose VMs cannot be read refuses only a deploy that may create a VM there, saying
why. A cap that is not a whole number refuses, naming the `aw settings` line that shows it. The setting is one no agent
may change (its row's `agent` is false). Known limits: the lock is one server's, so two sessions' servers called within
the same seconds may each read the count before either run is made, a lock in the state folder being for later; a marked
VM on a node that is down is not read, so it is not counted until the node is back; another computer's runs under way
are not in this state folder; and the cap guards the tools alone: an agent with a shell runs `aw deploy` as the person.
`tests/unit/test_aw_mcp_jobs.py` holds it against a stand-in `aw` that is the program's own main
with each changing verb's handler a scripted run through `runs.run`, which notes the folder it started in, the folder it
was told and the source its run was given; `tests/unit/test_aw_started.py` runs the launcher itself, as the server
starts it, with `python3` on `PATH` a virtualenv's and no environment of the checkout's own.

**The two gates: `destroy`, `release` and `settings_set`.** 2.x's two gates, over the program (`mcp/confirm.py`'s code
and messages, `mcp/server.py`'s `client_refusal`, `answered` and `Typed`, reused as they are). `destroy`, `release`,
`settings_set`, `init` and `install` (`GATED_TOOLS`) carry `anthropic/requiresUserInteraction`, Claude Code's own
prompt, which no hook of the calling project answers, and run only for Claude Code 2.1.309 or later; any other client is
refused, with the line that runs it at a terminal. `destroy`, `release` and `settings_set` then ask in a dialog, a
resolved first answer (`Resolve`) that shows what is at stake and wants a code with the names, since a project's
`Elicitation` hook can answer a dialog;
the body that starts the change runs only with that answer in hand, and a decline, a cancel or other words change
nothing, said with the line for a terminal (`destroy_line`, `setting_line`, with `--reset` where the call asked for
one), which names a host only where the call gave one or, for `destroy` with more than one host, the run was placed on
one, never an empty `--host=`. `init`'s refusal of another client and `deploy`'s of a call that names no VM repeat the
call's host too. Where the hosts' read after the answer places `destroy`'s VMs on another host than its dialog showed,
nothing is deleted and the refusal says the host changed (`moved`), never that the code was wrong. `destroy`'s dialog
names the VMs, hyphenated, with what each holds (`aw status --json --only vms,work`) and, with more than one host, the
host `aw host --json --for` says the run reaches, which its code holds; the body starts `aw destroy <names>
--confirm=<names> --detach` against that host and follows its job as every run tool does. A machine another run holds is the
run's own refusal, said at once (16.8): no lock is read before the dialog. `release` (card I7) takes one machine's name,
required, and no `--confirm` (`CONFIRMED_NAME`: the server gives it); its dialog (`release_message`) says what a release
ends - the logins the product's own markers record, the vault's API key taken out of Claude Code's settings, the
Tailscale device deleted from the tailnet, Remote Control's units, the alias and this fleet's adoption marker - and
that nothing is uninstalled, and that a VM, or a name `machines.yml` does not list, is refused, since the server reads
nothing of `machines.yml` before it asks; it wants a code with the name (`release_line` the refusal's line); the body
starts `aw release <name> --confirm=<name> --detach`. The run decides the rest as 16.4 says: a name `machines.yml` does
not list, a VM, is refused before any job with the line that destroys it, and a marker that names another fleet or a
controller, or cannot be read, is refused to an agent's run (`AGENT_WAY`), since only a person at a terminal types the
name past it; no tool takes `deploy --adopt`, so an agent never adopts. The rules `aw mcp` prints ask before an agent's
Bash `aw release` as before `aw destroy` and `aw settings` (`BY_HAND`): `--confirm` there passes both gates. `settings_set` takes one setting, a value or `reset`, and reads it first through `aw settings <name> --json`
(16.9): the read's `agent` says whether an agent may ask for it, the table's column `agent`, and
nothing else, so a name outside it is refused before any dialog with the program's own sentence, which names `aw
settings <name> --value <value>` at a terminal, with the host's `--host` for a host's own setting and more than one
host; a value outside the row's `values` (`claude_code_version`: a channel or
a release) is refused, never said back. The dialog says the file the read names and the value now; the body runs `aw
settings <name> --value <value> --json` (or `--reset`). The server keeps no list of settings of its own, and loads
nothing of `fleet/`: the program it runs answers for the table it holds. `init` asks nothing and makes nothing on
Proxmox (`--no-prompt`, fixed), and takes no secret or secret's file (`--token-secret-file` and `--print-commands`
refused by the table). `tests/unit/test_aw_mcp_confirm.py` holds it.
