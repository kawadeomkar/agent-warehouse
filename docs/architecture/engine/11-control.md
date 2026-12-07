# 16.11 `control/` — what exists only with a control VM

`lib/claude_vm/control/` is where the add-on goes: everything that exists only with a control VM, its services and its
page.
The base, the command line alone, writes nothing here. It may import the rest of the new engine, and it is the one
subpackage that may import pydantic. Nothing outside it imports it. Its packages are the dependency group `control`
of `pyproject.toml` (fido2, segno, Starlette and uvicorn; [§13](../toolchain.md)). No install of the base brings fido2
and segno, and every other subpackage imports without them; Starlette and uvicorn come with the `mcp` group too. No
module outside `control/` and the add-on's own tests imports one of the four, or `control/` itself
(`tests/unit/test_aw_guards.py`).

Every name the add-on gives a controller is spelled once, in `lib/claude_vm/control/names.py`: the accounts of its five
programs (the service, which holds the page, the API, the scheduler, the approvals and the notifications; the job; the
key holder; the bridge; and the jump, with root for the updater), the two groups of the sockets more than one account
connects to (the API's, for the bridge and the jobs; the key holder's, for the service, the jobs and the bridge), its
units, its sockets, its directories and files, the roles a peer can have, and the kinds of job that renew GitHub's login
and read the machines' status. A directory a unit makes is there also in the form its unit's line takes (relative to
/run, /var/lib or /var/cache), a socket and a file also by its own name, and `in_unit` writes a path with systemd's
specifier. Every account, group and unit begins with `aw-`, the prefix needrestart's override for the product's units is
to match. The module imports the standard library alone, so that the bridge's programs and the updater read it with no
package of a release installed. No other file of `control/`, and none of the controller's role, spells a name of it,
whole, in a unit's form, by its prefix, or in a file's own name. A role's file named for a unit of `names.UNITS` is that
unit's. And a name of it that is a piece of another (a root, a directory with a name under it, a socket's or file's own
name, an account a unit begins with) is used only whole: nothing that holds a letter (a job's `%i` aside), and no other
name, is joined to it, by `+`, `/`, `%`, `format`, an f-string or a path's join in code, or by `~`, `+`, a joining
filter or text against `{{ }}` in a role's file, a loop's variable aside. The scan follows a name in code through an
import, a variable assigned it whole, a parameter's default, a class's field and a loop over the module's collections;
not through a dict or other container, a function's return or an argument, nor two variables glued in a template or
Ansible's bare Jinja (`that:`, `when:`) (`tests/unit/test_control_names.py`).

The service's API is `lib/claude_vm/control/service/api.py`: newline-delimited JSON-RPC 2.0 on the socket the service
is handed, at most 262,144 bytes a line, a longer line answered and its connection closed, and the socket's path never
removed, since systemd's socket unit holds it. A request's arguments are decoded strictly against its operation: an
operation of the registry names the verb of the table of verbs and options ([§16.2](2-schema.md)) whose options and words are its
arguments, and the one check holds them, with exact JSON types and no coercion; a member the operation does not take is
refused even as null, and a VM's name given as JSON holds no comma,
since the check takes `alpha,beta` whole and a list already holds several names.
The base's table and check are used as they are; the registry, its coded refusals and the table of errors are the API's
(pydantic is not used: the check on JSON is the one decode). `Api.dispatch` is the one way a request is served: the
socket's server calls it for each line, and the page, in the same process, calls it for a form's request, so both meet
one decode and one refusal. An error is a code of the API's one table, in the classes of JSON-RPC and the service's own
(not JSON, not a request or a line too long, no such method or one not admitted, arguments refused by
`operation.field:kind` or by a rule's code, refused from live state, locked with the holder, an approval required with
its ID, the store sealed, the service's own fault), and its message is the table's for that code: the input is never
copied into an error, so no refusal says back a value that may be a secret (`tests/unit/test_control_api.py`). `hello`
answers with the release, the schema's version and the extensions, and is the one operation the API adds itself.
What a client must keep: every request has an ID, an integer within plus or minus 2**53 or 1 to 64 of letters, digits
and `._:-`, which the reply carries back, and a request without one is answered `request.invalid` with a null ID,
where JSON-RPC 2.0 has a server not reply to a notification (every method of the service answers); a line holds one
request, never a batch; and a member given twice, in the envelope or the arguments, is refused.

The service's store is `lib/claude_vm/control/service/store.py`: one SQLite file in the service's state directory, on
one connection that one worker thread owns, which the loop awaits, so every call to it is serial and a commit's fsync
never stalls the loop. Before any transaction the connection enforces foreign keys, trusts no schema, keeps a rollback
journal (not WAL: with one connection WAL buys nothing and adds two files that must travel with the database) and syncs
at `EXTRA`. The file carries the service's `application_id` and its schema's version in `user_version`: a file of
another program's, or one newer than the code, is refused from its first 100 bytes, read before SQLite opens it, so
that neither the file nor a journal or WAL beside it is written, by SQLite's own recovery either; a damaged file is
refused too. Migrations run in order, each in a
transaction of its own, after a backup of the file as the last release left it. Every table is `STRICT`, which needs
SQLite 3.37.0, so the interpreter's own SQLite is read at open and an older one refused; a JSON document is `TEXT`,
never queried into. Every write is a function run in one `BEGIN IMMEDIATE`, all of it or none, and a read refuses
writes. A backup is the connection's own copy into a scratch file, synced, checked by `quick_check` and only then
renamed over the last, its folder synced after; a scratch copy a killed backup left, and its journal, are removed by
the next. An open that is cancelled closes what it opened on the store's thread, the loop never waiting for it, and a
close that is cancelled still closes the connection (`tests/unit/test_control_store.py`).
