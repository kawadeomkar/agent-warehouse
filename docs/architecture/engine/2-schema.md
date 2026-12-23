# 16.2 `schema/` — the command line's patterns and its table of verbs and options

`lib/claude_vm/schema/` is where the command line goes as data. That is the patterns a typed value is held to, the
one table of verbs and options that the parser, help, the reference page, the printer of a command and the agents'
schemas all read, the rules between options, the one check, and the printer of a command itself. The patterns, the table
and the rules are literals written by hand, and no code is generated from them into another file. It imports the
standard library and its own modules and nothing else, because every command reads it, a refusal and help among them.
`patterns.py` and `words.py` import no other module of it. The check, the rules and the printer call one another, since
the printer holds a line to the check and every sentence of the check and the rules names its commands through the
printer: each of the three imports the others as a module (`from claude_vm.schema import check`), never a name from
one, so that any of them may be imported first. Any part of the new engine may import it, and does so plainly, at the
top of a file.

**The patterns: `patterns.py`.** `PATTERNS` is the one home of every pattern the command line holds a value to: one
literal mapping from a name (`vm_name`, `host_name`, `cores`, `repos`, `session`, `job_id` and the rest) to a `Pattern`,
written by hand: the pattern's inner text, with no anchor, which holds a value; its form in words, what a value may be
as a person reads it; and values it takes, as examples, with whether the form shows the first. The table of verbs and
options names a pattern for each option and for a verb's words, and nothing else in the new engine writes one: a rule or
a habit that holds a part of a value to a pattern, `host --for`'s names and each name a verb's words are split into,
holds it with `full`. Four patterns no option takes: `fleet_id`, the ID the pool's mark and an adopted machine's marker
carry, a UUID in its lowercase canonical form (16.9); `date`, the day the marker's first line says its machine was
adopted on (16.10); `account`, an account as ssh logs in with one, a Proxmox
host's and a machine's own, which a machine's profile lays as `vm_user` (16.10); and `machine_address`, a host name a
machine listed in `machines.yml` is reached at, which the file's reader (16.9) and the runner (16.6) both hold it to. `full(name, value)` is the one way to hold a value to a pattern:
it holds the value whole, with `re.fullmatch` of the named pattern's text compiled once on its first use, so a value
with a newline after it is refused, and a name `PATTERNS` does not have raises `KeyError`. An option's pattern takes the
empty value, since an empty value is no value given. A rule that is more than one pattern is the
check's, never this module's: two values together, a word that starts with `-`, the cap of 2000 characters on `--repos`,
the `.` and `..` that `--project`'s pattern takes and a rule refuses. A `Pattern` is a pattern's text with its words and
examples and nothing more: there are no request records, no registry of operations and no coded refusals. A size's unit
is taken capital or small (`--memory 16g` as `16G`, `--disk 1t` as `1T`), the examples capital, where `tools/check size`
takes a capital one alone: the card that reads a size makes the two spellings one value.

`form(name)` is what help and a refusal say a value may be, after the option's or the words' help: the words and the
first example, `[a whole number from 1 to 999 with no leading 0, e.g. 8]`, or the words alone where they list the
values (`[one of template, provision, configure, ssh-config]`), where an example would be too long to print (the two
fingerprints, a session's ID) or where it would say nothing more than the words (a line of text). Where a pattern is
shared with values of another kind, an option or a verb's words of the table give an example of their own, or words of
their own, in its place (`form(name, words, example)`, from the table's `value_words` and `example`): `init --bridge`
says `e.g. vmbr1` and `--pool` `e.g. dev-vms`, never a storage's `local-lvm`, `mcp --vault-key-file` a file and not a
folder, and `release`'s word and `--confirm` one adopted machine's name, not VMs' joined by commas; an example only
where the pattern shows one, held by the pattern. It never shows the pattern itself, and nothing says "or empty": an
option not given is not given. The words are prose, with none of a pattern's own characters, and may be narrower than
the pattern, never wider, the table's own words too: they say the bounds of the digits ("from 1 to 9999999 with no
leading 0"), the characters taken where they are fewer than a name or an address could hold, and which part of a
program's printed line is the value ("the part after Fingerprint= as openssl prints it", "the second word
ssh-keygen -l prints"). Where the two differ, the pattern is what holds a value. The pattern itself is shown where it
is read as a definition: the command reference's rows (16.3).

The developer's recipes (`lint`, `test`, `docs`, `vagrant`, `clean`) keep their own patterns in the `justfile`, which
are not the command line's. `tests/unit/test_aw_schema.py` holds each pattern to values it takes and values it refuses,
most of them those 2.x's tests of the `justfile` gave the same pattern, each value it takes refused with a newline
after it, a size's unit small as well as capital; each pattern's words and examples, every example held by its pattern
and a near miss of each, written there, refused, no words with a pattern's own characters, the form as it is made from
them, an option's own words and example in it, the patterns that show no example, a set written there, and the owner's
five rows of before and after as they are worded; that the words are never wider than the text, each value a reviewer
read them as taking refused and its words holding the clause, written there, that says why; and that importing the
module loads nothing outside the standard library.

**The table: `words.py`.** `VERBS` is the one table of the command line: every verb a person types after `aw`, in the
order help lists them, 2.x's thirteen and `release` and `cancel`: the base's alone, since `control` is the add-on's,
which adds its row when it is built. Each row is a `Verb`: its group and its sentence; its `Words`, what the usage calls
one, whether it takes several, the name the handler receives them by, their pattern and help, and side by side whether
the verb needs its one word (`needed`: `code`'s VM and `release`'s machine, which a usage line shows without brackets)
and whether the words are no word to give (`refused`: `init`'s and `mcp`'s, which refuse any), and whether an agent's
tool needs a word the terminal does not, where none would reach what nobody named (`agent_needed`: `destroy`'s names,
the default VM, and `cancel`'s job, the one job that runs); its `Option`s; the codes
of the rules between its options (`deploy.4`, `check.names.1`), which the one check runs in that order; its handler, as
`module:function`, or none while no change has built the verb, and then the card that builds it; the locks a run of it
takes, one of `machines`, `fleet`, `none` or `words`, where the kind depends on the words given (16.8, `lock_sets.py`);
whether a run of it is a job, with its own record, text log and locks; and the tools of the agents' server that run it,
or why none does. An option has its spellings, its kind (`value`, `flag`, `repeatable` for `--set`, `counted` for `-v`),
the name of its pattern, the name the handler receives it by (the long option in lowercase with `_` for `-`, and `for_`
for `host --for`), its help, the name of what its value is, in lower case (`host`, and `name=value` for `--set`), which
`placeholder` writes as `<host>` and `<name>=<value>`, what its value may be in words and an example of one, its own,
where its pattern's are of another kind (`value_words` and `example`, none for the pattern's), its fate for an agent's
tool: a property of the tool's schema, a value the server always gives, or refused with the reason; where two tools run
one verb (`settings` and `settings_set`), a fate for each; and `until`, the card that builds what it does, which help
and the command reference leave it out until (no option is marked now; `control`'s `--on` was until L20i, its
`--retire` until L25c, and `install`'s options of the installed program until H15). `BEFORE` holds the words given before any verb: `--attended`, and `--detached-run` and `--emit`, which no
person types. `--detach` is no row's option: the parser gives it, with the one sentence `DETACH`, to every verb whose
run is a job, and the agents' server starts every such run detached. The words a verb refuses whole (`Words.refused`)
have no form in help or in a refusal, no row in the command reference, no place in a usage line and no placeholder
refusal: the verb's own rule refuses any word, `<extra>` among them.

**A command a sentence names: `Line` and `said`.** Every sentence of the new engine that names a command, the table's
help, a rule's refusal, the check's own and the Proxmox client's and the vendors' errors among them, names it as a
`Line`, a verb and its values (any of them `PLACEHOLDER`, which the printer writes as its placeholder), in a field of
the sentence, and never as text. The printer's `said(sentence, filled)` fills each field, a `Line` with the line the
printer writes for it (below), so that every command a person reads is the program as it was started, spelled as the
printer spells one; `LINES`, in the table, holds the commands the table's own sentences name (`aw host`,
`aw help <command>`, `aw deploy alpha --tags claude_code`). `pve/` and `vendors/` say theirs through it too, importing
the printer as every module does. `placeholder` gives the name help gives a value or a verb's words, as help's rows, the
command reference and a line that shows a command's form write it: lower case, in angle brackets, never quoted
(`--cores <cores>`, `--set <name>=<value>`, `aw code <name>`, `<name>...` for several).

The verbs keep 2.x's words and help, with `aw` where a sentence said `just`, but where a later card changed one:
`mcp` takes the vault's key file as `--vault-key-file`, `init --host` names a host of the fleet alone, held to the
pattern of a host's name, and `settings`' word may be `edit`, which opens the settings in your editor. A sentence is
said of the fleet, since `aw` runs from a checkout and as the installed program alike: the fleet's settings and its
vault where 2.x's said local.yml and vault.yml, and the jobs and their logs where it said .logs/; one true of a
checkout alone says so (in a checkout), and `tests/unit/test_aw_cli_help.py` scans the table for it. Beside the table,
`EXITS` names the exit status of every verb but `status` (0 done, 1 refused before anything ran, 2 a run that
began and failed, a machine of it or the whole, a listed machine not reached among them, 130 cancelled, and a listed
machine's two of 16.4's adoption: 3 a machine its marker refused, 4 one a run with no names left out)
and `STATUS_EXITS` those of `status` (0, 1, 2 and 3, and 3 for a read a person cancelled, as `status`
gives it, in its run of one host and of several); a refusal of `status` before it reads anything, the parser's or its
handler's, exits `EXITS`' 1, the number of "a problem" in its report; within each, no meaning has two numbers and no
number two meanings, but `status`'s 3, which means a read that failed and one a person cancelled, and a script may
read. A `status` cancelled before its read starts ends as any verb's run does, with `EXITS`' 130: a cancelled `status` exits
130 before its read and 3 during it. The table holds no
option whose value is a secret: a secret reaches a verb from a file it names or from the terminal. Two options take free
text a person may type one into: `--set`, whose values `fleet/overrides.py`'s `run_values` types and refuses a secret's
name or value in, never saying it back ([§16.9](9-fleet.md#169-fleet--the-fleets-files-the-settings-the-secrets-and-the-fleets-mark)), and `settings --value`, whose write is to hold its value the same way.
Two more name a secret's file, `init --token-secret-file` and `vault --file`, where the secret itself may be pasted by
mistake: a file's path, held to `secret_file`, takes what `path` takes, a space and a quote included, and a path
relative to the working folder beside it, so a Proxmox token's secret, a UUID, is one; `init` never says one of that
shape back where it names no file (16.4), and no path is refused for its name, since a file may be named so. `-v` is
counted from 0 to `VERBOSITY_MOST`, five, as its help says (`-v` to `-vvvvv`), which the system layer reads too.
Nothing is generated from the table or into it. `tests/unit/test_aw_cli_words.py` holds the table's rows, the pattern
each option's value and each verb's words are held to, against a map of the test's own written by hand, both ways; the
example the form of each shows, or none, and the words of an option's own, against two maps written beside it, so that
an option a later card adds names its example by hand; an option's own example held by its pattern, shown, and not its
pattern's; `--set`'s sentence naming the placeholder its row prints; the words the trims took out of the base, each
absent, the tools that run each verb, each reason why no tool runs one said with its commands the printer's, every
option and word of a verb a tool runs a property of the tool's schema but where a ruling the test names says otherwise,
each value's name as its placeholder writes it, the two values of free text, the verbs that need their word and those
that refuse any, the exit statuses, the one pair that shares a number held with its reason, and `status`'s 3 for a read
a person cancelled read from `lib/claude_vm/status/engine.py` and `lib/claude_vm/status/hosts.py`, and the
module's imports.

**The one check: `check.py`.** `check(verb, values)` is the check every entry runs on a verb's values: the parser of the
command line, the agents' server through `aw`, and the add-on's service on JSON. It holds each value to its kind and to
the pattern the table names, with `full`; then runs the rules between options the verb's row names, in that order; then
holds the verb's words to their number. It returns nothing or the one sentence of the first refusal: an option the verb
has not got, a value of the wrong type, the placeholder a line that shows a command's form writes for it, one outside
its pattern, or a value or word, its pattern taken, that holds a character of the printer's `UNSHOWN` categories (Cc,
Cf, Cs, Zl and Zp: a C1 control, a bidi override, a lone surrogate, a line separator), held by `unicodedata` with the
printer's own `shown`, so that the parser refuses at the door what no line can say and the round trip is total over
what the check takes, each naming the option and never the value, a pattern's with its help and what a value may be
after it, in words (`form_of`, which help and the reference print too: `patterns.py`'s `form` with the option's or the
words' own
words and example), but for the words of a verb that refuses any, told no form; then a rule's sentence; then a second
word where the verb takes one, or any word where it takes none. A placeholder given back to `aw`, pasted from a form or sent
by an agent, is refused before its pattern is read, since a value of free text takes one (`error: aw settings --value:
<value> stands for the value: put yours in its place`, or `... <name> stands for the name ...` for a verb's words): its
sentence says `aw`'s own text, so no value is said back. The words of a verb that refuses any have none: no word could
be put in their place, and the verb's own rule refuses `<extra>` as any word. `word_not_held` is the sentence of a word
outside its pattern, which the names habit says too (16.3). Each command a sentence names, the verb refused (`command`,
the program alone for the words before any verb, which is the one name outside the printer that fills a sentence's
program field), where its options are listed (`help_of`) and those of the rules, is the printer's, through `said`. It
takes values as the parser gives them and as JSON with exact types, and coerces nothing: a value option's is a string, a
flag's a boolean, `--set`'s a list of strings, `-v`'s a whole number, the words a list where the verb takes several and
a string where it takes one, or a list where the parser was given more than one, which the rules see before the number
is held; `detach` is a flag of every verb whose run is a job. `check_before` holds the words given before any verb the
same way, and `formed` is the check but for the rules between options, which the printer of a command (16.3) holds a
line to.

**The rules between options: `rules.py`.** Each rule between options of the command line is one plain function with
its code (`deploy.4`, `check.names.1`) and its sentence: `Rule(code, verbs, sentence, breaks, lines)`, where
`breaks` takes a verb's values and returns nothing where they keep the rule, or what fills the sentence's fields where
they break it, a value or a `Line`, and `lines` are the commands the sentence names whatever the values; `Rule.check`
gives nothing or the sentence, said, so each command in it is the printer's line (`aw code <name>`,
`aw deploy --only configure --tags claude_code`). They are the rules of `deploy`, `code`, `settings`, `destroy`,
`host`, `help`, `init` and `mcp`, said before any check or tool, and the three argument checks of `tools/check` that are
more than one pattern: `host --for`'s VM names, split at its commas and each held with `full` to the one pattern of a
VM's name, the 2000 characters of `--repos`, and the `.` and `..` of `--project`. One is the new engine's own:
`deploy.13`, that `--check`, a dry run whose run takes no lock (16.8), takes none of `--adopt`, `--take-over` and
`--remove-key`, each of which writes on a machine, as `deploy.8` has it take no `--only`; `deploy.16`, that `--adopt`
(card J7's row, put back in 3.1) is taken only beside names, in a deploy that configures (the chain or `--only
configure`), its line `aw deploy --adopt <name>...`, and once machines.yml is read (`fleet.listed_refusal`, before
the lock) only where one of the names is a machine it lists; and `deploy --project`'s, as
2.x's deploy's: `deploy.14`, that only a whole deploy opens the window, not beside `--only`, `--check` or `--tags`, its line the
VM's own where one is named and else the form, `aw deploy <name>... --project <project>`, never a whole deploy of the
default VM, `deploy.15`, that a deploy for several VMs opens none, and `check.project.2`, run for `deploy` as for `code`. `RULES`
holds them by code, and `run` runs the codes a row names in order and stops at the first sentence. No rule repeats a
value's own pattern: `tools/check`'s other checks of one value (the size, the repositories' spelling, the project's
characters and length, the session, status's sections, every other VM name) held the JSON the `justfile`'s scripts join,
behind `just`'s pattern, and are the pattern's alone here, and so is a token file's name, named relative to the working
folder whatever its path. A sentence says back no value that may be a secret, and only a value that has met its pattern
first, as `just` holds a value to its pattern before a recipe's script runs. What reads more than the values is no rule
here but its verb's own: the fleet's files (`vault`'s, and `deploy`'s VM name another host's alias records), the file
system, `claude` and the branch (`mcp`'s), and a terminal (`host --remove`'s question).

**The printer of a command: `printer.py`.** The one way the new engine writes a command line a person types, for NEXT
STEPS, `status`'s repair lines, a refusal's way out, the lines a detached run's start prints and the session notes on a
machine, and for every command a sentence names (`said`, above): `argv(verb, values, ...)` gives its words and
`line(verb, values, ...)` the one string a person pastes, each word quoted by `quoted` wherever a shell would read it
otherwise: `shlex.quote`, for a POSIX shell, `sh`, `bash` or `dash`, and a word that starts with `=` too, which
`shlex.quote` leaves bare and zsh, macOS's shell, expands to the path of the command it names. Both read the one table
and nothing else, and write a line as a person types one: the program as it was started; the words given before the
verb, in the table's order; the verb, `deploy`'s whole chain as its one verb; the verb's words straight after it; its
options in the table's order, `--detach` last as the parser gives it, a value after a space (`--only configure`) and as
`--long=value` only where it starts with `-` or is empty, so the parser reads it as a value, a flag bare, `-v` repeated
in one word, `--set` once for each value; then the host's flag, `--host <name>`; and last, in a form, its placeholders
(below). Parsing the line gives the same values back.

The program is `aw` where `aw` on `PATH` is the checkout's launcher, else what the person typed to start it (`./aw`):
the launcher says which in `AGENT_WAREHOUSE_STARTED_AS`, which `cli/main.py` takes out of its environment at once and
hands to `started_as` (16.3); with nothing said, as for `tools/aw` run directly and the agents' server's runs, it is
`aw`, and so is a word no line could print as it is (a character of the categories below, a byte of a folder's name
that is no UTF-8 among them, or a leading `-`). Every line and every sentence says it quoted, as one word a shell reads
back: a line's first word, the field `program` of a sentence, which only the printer fills and only the check's `command`
names, and the program help's usage lines and closing paragraph name, which they take from `command`. `program()` gives
it unquoted, for a child's environment, never for a line. `as_aw` writes a `Line` with `aw` first however the program
was started, for what an agent types in any project, which `aw mcp`'s permission rules match (16.4).

A line that gives a value or a verb's words as `PLACEHOLDER` is a form: it shows a command's shape, each placeholder
written as `placeholder` writes it and never quoted (`aw destroy <name>... --confirm <names>`), and so is a line made
from values no run has taken, whose free text is masked (below). A form is shown, never offered as the command to run:
a line a person is told to run, NEXT STEPS' and the session notes' (16.4), holds none. A form writes its placeholders
last: the verb's words, then each option in the table's order, whose value is a placeholder or is masked, after every
part with a real value, the host's flag among them (`aw host --remove <name>`,
`aw init --host far --address <address>`). Pasted at a shell, a placeholder is two redirections, `<name>` reading a
file named `name` and writing one named as the word after it, so a real value after a placeholder would be taken for a
file's name and the word before the placeholder handed a value; written last, none is. A form that ends in a
placeholder's `>` is no line a shell reads at all, and nor is one where a `>` meets the next placeholder's `<`: every
form but one whose one placeholder is a verb's names, `<name>...`, which ends in `...`, the name of the file its `>`
writes. That one stops at its `<` where the folder holds no file named `name`, nothing run, made or emptied; where it
holds one, the shell reads it, makes or empties `...`, and runs
`aw` with the line's other words, its real values. So the printer writes it only where the one check, its rules among
them, refuses those words (`aw deploy --tags claude_code <name>...` leaves `aw deploy --tags claude_code`, which
`deploy.7` refuses), and raises its `Unwritten`, a `ValueError`, where it takes them (`aw deploy <name>...` alone
would leave `aw deploy`, the default VM's), asking the check's `takes`, which says no rule's sentence, since a rule's
sentence names such a form. The forms it so refuses are those of the four verbs whose words are several names, the
names their one placeholder: `aw deploy <name>...`, `aw deploy --detach <name>...`, `aw login <name>...`,
`aw login --only github <name>...`, `aw status <name>...` and `aw destroy <name>...`, each with any other word the
check takes beside it (`aw status --json <name>...`, `aw login --host lab2 <name>...`); a sentence that would show one
names a real VM in its place, or another placeholder beside it (`aw destroy <name>... --confirm <names>`), or a value
the rules refuse there, and help's `aw deploy [<name>...]` is help's own. No form the printer writes leaves a whole
command, with no exception. Only the code asks the printer for a line, so a line it will not write is the code's own
fault: `cli/main.py` says an `Unwritten` that reaches it in its sentence and exits 1, never as a traceback (16.3), and
a run that ends the process at once with a call still in a thread, which `main` then never sees, says it the same way
(16.8): both through the printer's `own_fault`, the sentence and `OWN_FAULT`, that the fault is the program's own.
Given back to `aw` as a word or as JSON,
each placeholder is refused by the one check, in `aw`'s own words. The values are the parser's or a handler's:
`default_vm` is said by naming no VM, and a value that is off (a flag not given, a count of 0, an empty
list) is not said. Each is held as the one check holds it but for the rules between options (`formed`), and one it
refuses, among them a value or word that holds a character of Unicode's categories Cc, Cf, Cs, Zl or Zp (a C1 control, a
bidi override, a lone surrogate, a line separator), which a terminal would act on, not show as it is, or which no UTF-8
output can write, or a word that starts with `-`, raises `Unwritten` with the check's kind of sentence, which never says
the value; a rule is the run's to say, so a line may name a run that one refuses, as `deploy`'s question names the stage
before its answer meets the rules.

`host_flag` is the host a line names. Every caller of a verb whose row has the shared `--host` (`deploy`, `code`,
`login`, `status`, `destroy`) gives it where the values give no `--host`: a host's name, or `""` where the fleet has
one host or the line names none, as a command's form said before any fleet is read does; `None` there is
`Unwritten`, so no caller forgets it. Only the verbs whose `--host` runs them against a host take one: those, and
`settings`, `vault` and `init`. `refused`, keyword-only with no default, is said by every caller: where no run has taken
the values, a refused run's or a question's, the values of free text a person may paste a secret into (`FREE_TEXT`) are
printed as their placeholders: `--set`'s and `settings --value`'s, and the two that name a secret's file,
`init --token-secret-file`'s and `vault --file`'s, where the secret itself may be pasted in place of its file
(`aw init --token-secret-file <file>`); the table holds no option whose value is a secret.

It imports the standard library and `schema/` alone. No module of the new engine's subpackages builds a string that
names a command outside it: a syntax-tree scan reads the whole text of every string, constants and f-strings alike, for
`aw`, as a word of its own and from `./` too, followed by a verb of the table, a recipe of the repository's own, a
formatted value, a field of `str.format` or of a `%` template, a `Template`'s `$`, an option or a space that ends the
string; and for `just` where it reads as a command, not as prose (`just lint it`): before a value, a field or
an option, after `run`, a backtick or a quote, or with no word of prose before it and a recipe that ends the string or
that a value, an option or a closing mark follows. Its one exception is `cli/dispatch.py`'s `not_built`, which
names a verb no card has built yet. Only the printer names the program, as started or as its
constant (`program`, `_program`, `PROGRAM`), by any name a module binds to the printer or imports from it; only the
printer and the check name a sentence's field `program`; the check's `command`, the program and a verb, is used only by
the modules that refuse (the check, the printer, `cli/parse.py` and `cli/dispatch.py`) and by help, for its usage lines
and the program its closing paragraph names, each named with why (`COMMAND_USERS`), by any name a module binds to the
check, its package or the function; every use of `line` or `argv`, through any name or a `functools.partial`, says
`refused`; and a printer's line is never extended, cut or edited. A line is a call of `line` or `argv`, of `said` whose
sentence is one field (`"{line}"`) or ends, but for spaces, in a field a `Line` fills (one of `LINES`', or one given in
a mapping written at the call, `dict(...)` among them, or bound to a name of the function's own, by its keys or a key
set after), of a function of the module's own that returns one, what hands one on (`str` of it, its `strip`, `lstrip`,
`rstrip`, `ljust`, `rjust` or `center`, `textwrap`'s `indent` or `dedent` given it first, by any name), an f-string that
ends in one, a sum that ends in one after spaces or a newline (`' ' + line`), lines joined by a newline whose last item
is one, and a list or tuple written with one starred last (`[sudo, *argv]`; `list(argv)`, `tuple(argv)` and
`argv.copy()` are `argv` too); and it is followed into every name bound to it in the same function (by `=`, `:=`,
unpacking or a `for` over lines, and from such a name), every parameter of a function of the module's own it is given to
(by place or by name, or as `self`'s or `cls`'s method), and every list of the function's own it is put in (written
there, appended, extended, inserted or added), which a join by anything but a newline or a `print` with no newline
between its arguments extends. It is extended where it is an operand of `%`, or of `+` but before a newline alone (after
which only another line or a blank is added) or after what ends in one or is spaces; an element of what a `%` template
takes; added to, appended to or extended, or what a list is extended by (`cmd += argv`, `cmd.extend(argv)`), or starred
in a list or tuple with an item after it (`[*argv, job]`); anywhere in what `join`, `format` or `format_map` takes, but
as an item of a join whose separator starts with a newline (`'\n'`, `'\n\n'`, `os.linesep`), which ends each item's line
where the next begins; an argument of `print` but the last (`print` joins its arguments with a space), unless its `sep`
starts with a newline, a starred argument looked into, and last where `end` does not start with one, so that the next
`print` goes on with its line; the one argument of a `write`, which a later `write` would go on with, unless a newline
follows it there (`out.write(line + "\n")`); and in an f-string where what follows it is a field (but another line after
a newline alone), a word that starts with `-` or anything but the string's end, punctuation or a word of prose (letters
alone, no verb of the table's). It is cut where it is sliced, subscripted or unpacked (but `argv`'s words after the
program, `[1:]` or the name starred second of two (`program, *rest = argv`), starred last in a list or tuple whose first
item is no line, `[program, *words[1:]]`, a line then with the caller's program first, or bound to a name, which is
followed as they are; anywhere else they are found, added to by `+=` among them), or given to `textwrap`'s `fill`,
`wrap` or `shorten`, or is a join's one argument itself, whose first part a shell would run alone, and edited by its
`replace`. An f-string that holds one is never an operand of `%`, nor of `+` but where a newline alone follows its last
line and another line or a blank is added, or after what ends in a newline or is spaces, nor an argument of `print` but
the last. A join by a newline, and a `print` whose `sep` is one, keep each item a line of its own, so what it joins
stands, a job's ID, a heading or a value among the lines (`'\n'.join([f"job {job}", line])`, `'\n'.join([line, job])`);
a newline added by `+` or in an f-string ends a line only before another line or the end, so `a + "\n" + b` and
`f"{a}\n{b}"` stand and `line + "\n" + job` is found (the coordinator's ruling on H38, 2026-11-29); a comment after a
line (`f"{line} # {why}"`) stands as prose. And a sentence `said` says is never built at its call (by `+`, `%`, an
f-string, `join` or `format`), and in a literal one, or a constant of its module's, each field a `Line` fills (as above,
or each field, where the call gives its values as a mapping the scan does not follow) is followed as a line in an
f-string must be; the rules' and the table's sentences are held so through the Lines they are said with. The check's own
`command` and `help_of`, which name the command a refusal is about with the option it refuses after it, are no line in
its own module: the guard of the check's `command` holds them. What the scans cannot see is a command joined at run time
from pieces that name none (`'aw' + ' cancel '`, a list joined), a path to the program other than `./aw`
(`../aw deploy`), another case, a name reached through `getattr`, `vars` or `importlib`, and a printer's line carried
where the scan of a line extended does not follow it (an attribute; another module's function; a function defined inside
another, and a closure's name of the function around it; a list or a mapping handed to a function, or a mapping given to
`said` that is no name of the function's own; a method reached otherwise than through `self` or `cls`; a line starred in
a call other than `print` (`f(*argv, job)`); a word of prose that is a value, as after a form, which a person who copies
the word too hands the command as a value): a line to run is the printer's line, whole, and a sentence names its command
as a `Line`, which is how such a line is made.
`tests/unit/test_aw_cli_printer.py` holds the printer: for every verb, its words, each option alone and beside them and
each pair of options the rules allow come back from the line through the parser and the one check, and no verb or
option lacks such a case; every example line the test gives, of every verb, comes back from its line, before the habits
and after; a line's form; an awkward value, each character a POSIX shell reads otherwise, a backslash and a trailing
one, two values of free text on one line, an empty value and a name that starts with a digit survive `/bin/sh` and
`bash`, and `zsh -f` where one is on `PATH`, and a value that starts with `=` is quoted; a value a terminal would not
show as it is is never printed, and over X24's spread of values in every option and every verb's words the check takes
a value exactly where the printer writes a line for it, which parses back to the same values; a
value that is off is not said, a placeholder is the one `placeholder` writes, in a form line and a masked one alike,
and each placeholder given back, as a word and as JSON, is refused; a form's placeholders last, over the printer's
whole domain (for every verb, each field a form may give as a placeholder and each value of free text masked, alone,
beside each other field given a value or a placeholder, and beside every other field at once, refused and not, with
each host's flag the verb takes) and help's usage lines, each pasted into `/bin/sh` and `bash`, running nothing in a
folder with no file of a placeholder's name, and in one with a file of each nothing or words `aw` refuses, with no
exception, and the printer refusing only a form whose one placeholder is its names beside words the check takes, as
its `Unwritten`, which `aw` says in one sentence as its own fault and exits 1 with, no traceback, raised before a run,
in a run's body with no thread, with a call still in a thread, and in a step of a `gather` while the other waits in
one; the host's flag; a
value of free text, a token's secret typed as a secret's file among them, is never said back from values no run took,
and every call says `refused`; a value the check
refuses is never printed; the program as it was started, quoted, in this process, from a path a shell would split and
through the launcher, the check's sentences and help's among them; by scans of their syntax, the five guards above,
which a module planted with the roads the reviews found fails, but for the roads the scans cannot see, while whole
lines each ended by a newline, spelled each way the reviews found, pass; that no sentence of the rules or the table
holds a command as text; and that each module of `schema/` imports alone and first and nothing outside `schema/`,
and `pve/` and `vendors/` import the printer when they are imported, none of them inside a function.
