# 16.4 `engine/` — the workflows, one module a verb

`lib/claude_vm/engine/` is where the workflows go, one module a verb. Each says what a run of `deploy`, `destroy`,
`login`, `status`, `code` and the rest does, in the command's own process, in place of the playbooks. It imports the
clients (`pve/`, `ssh/` and `vendors/`), and `runs/`, `fleet/`, `guest/` and `schema/`. It never imports `cli/`,
`control/`, or pydantic, and it runs Ansible only as a child process. `cli/` imports it,
and only when it dispatches a verb that changes something. No client imports it.

**A VM's record: `record.py`.** What the engine keeps of a VM is one record in its notes in Proxmox, where the VM cannot
write: what it is of (`vm`, `build`, `golden` or `template`), the SMBIOS UUID it was written for, the name the run asked
for, its stage (`cloning`, `unfinished` or `finished`), `provisioned` once its first start went well, `keyed` once its
SSH host key was filed (after which no run takes one at first use again), the automation account it was made with
(`automation`, none where the field is not there; 16.10), its own list of repositories, `push` where `deploy --push on`
gave its GitHub App token push (16.11), the size it was created with,
a template's build, the digest of its image, a template's image's URL and
the packages put into that image, a golden's or a build VM's `key` and the time it was `built`, the VPNs a login of which was seen on it (`joined`), the digest it last converged to,
whether an agent's run made it, and the run on it now (`job`). `Record` is a frozen dataclass over those fields, each
held as it is made: the kind and the stage to the format's words, the UUID to the form Proxmox gives a VM's, the name,
the size and the repositories to the command line's patterns (`schema/patterns.py`), the digests to SHA-256's hex, a
template's build to a whole number, its image's URL to an http or https URL and its packages to Debian's names, the VPNs
to the mark of one (`vpn/model.py`), and every text to one line of plain text: each field's form is
`pve/record.py`'s (16.5), the one definition, which its plain `parse` holds a block to as well, so that `status`'s
reader refuses every value this one refuses, and `Record` adds its types. Every record names the UUID it is written
for, but a VM's first form, which its clone carries before its UUID can be read; and a VM's names its stage: the rules
across fields, which `Record` holds here and each plain reader's judge holds for itself.

- `read(config)` is the record a VM's configuration holds, or none where its notes hold no block of the engine's,
  whatever else they hold: a VM, a template or a golden with none is not this engine's. A block it cannot read, or one
  whose value is not what its field may be, is `Unreadable`, which names the VM. One that names a UUID that is not the
  VM's own is `Copy`, an `Unreadable` of its own kind: a clone made without a description of its own carries its
  source's notes, record and all (experiment 6), so a copy is never read as the VM's own, and no reader makes that
  check itself. A VM's first form alone names no UUID, and cannot be told from a copy of one; a record of any other
  kind or stage that names none is `Unreadable`, so a template's, a golden's and a build's record names its UUID from
  its first write.
- `write(client, vm, change)` is the one writer. It reads the VM's configuration, applies `change` to the record its
  notes hold, renders the notes with that block alone changed (`pve/record.py`), and writes them with the digest of that
  read through the client's `edit_config`: where another writer, a person in Proxmox's page among them, changed the
  configuration in between, the write is refused and read and applied again, three times at most, so `change` is a
  function of the record it is given alone. Notes that, as Proxmox will give them back, are those it read send
  nothing, so a second run of the same change sends no write. It never writes a record that names a UUID other than
  the VM's own, nor one of another kind than the one read, a VM's for an `Owned` (so no write makes a VM of the
  fleet a build VM or a golden, which `building`, 16.5, would take), never rewrites a block it cannot read or a
  copy, and never sends notes past 8192 characters (`TooLong`), each said before anything is sent.
- `label(client, vm, value)` gives a VM the one label it carries in Proxmox's list, the setting `vm_label`'s value,
  `agent-warehouse` by default, beside a person's tags, under the same digest. Nothing decides anything from it: what is
  the fleet's is its pool's members with a record.
- Both take the VM as an `Owned` (16.5), which the one check alone makes, and refuse anything else, a target a read gave
  above all, before anything is sent.

No other module of the new engine sends a VM's description to Proxmox, but the base template's first write: its build's
`qm create` over root SSH (`pve/commands.py`, 16.5), which gives the template the record the build made, naming the UUID
made for it, before the template exists, so that no client can send it. `tests/unit/test_aw_record.py` holds it: every
field round-trips; a person's lines beside the block are kept byte for byte, 2.x's record lines among them; a block of
a format this program does not read, and every other it cannot read, is refused and never rewritten; a value with any
line break, or anything else that is not plain text on one line, is refused; the notes' bound is counted in characters;
and a VM's own list of repositories is held. Against the fake Proxmox under enforcement: a
record written reads back field for field; of two writers the second is refused, reads again and lands with the first's
change kept, as does a write a person's edit came between; a second write of the same record sends nothing; a block the
engine cannot read, a copy's record, a record that names another VM's UUID, a VM's record rewritten as a build's or a
golden's (its first form's rest still written), any record over one of another kind read, and notes past the bound send
nothing; a record of a template, a golden or a build that names no UUID is refused, made or read; and the label is
`vm_label`'s value beside a person's tags. A syntax-tree scan holds that no module of the new engine names a description
to send but this one, the client, its table, its reader of answers, the template's judgement (16.5), which holds no
client, and the build's commands, whose `--description` it finds too, each with why.

**The base template: `template.py`.** Every VM is a full clone of the base template, so `deploy`, as its first link,
asks whether the template is what its settings would build. `compare(client, settings, pool=, host_flag=)` reads it
through the API with the engine's one token, by GETs alone: the cluster's listing; where nothing is listed at the
template's ID, what the token may read there (GET /access/permissions, which needs no privilege); and, only where the
listing names a guest there that the judgement reads further, its configuration with the record in its notes, read by
`read` above, so that a block it cannot read, a copy and a template's record that names no UUID are each refused. It
judges what it read by `pve/template.py`'s functions (16.5), which say the outcome and its lines; `status`, which may
not import the engine, judges by the same functions what it read through the same client (`fleet/opened.py`'s
`client_for`, 16.9), so the two say the same: the judgement holds the record to the guest's own UUID whichever reader
read it, and each field's form is the reader's. `wanted`, `BUILD`, `OPTIONS`, `Compared` and the six outcomes are that
module's, given here as the comparison's.

`tests/unit/test_aw_engine_template.py` holds it: `wanted` is 2.x's role's under its defaults, and its options are
the roles' own; against the fake Proxmox under enforcement, with `VM.Audit` on `/vms` and without it, each outcome, each
difference, the fake's own template with this engine's record as this version builds it, a difference kept under
`proxmox_template_rebuild: false` cloned from as it is, each refusal of the role's scenario that a comparison makes,
and the engine's own beside them, a person's template with a record that names no UUID pasted into its notes and the
record a build would write before it knew the template's UUID among them, each leaving the template as it was; an ID
outside the pool is `unseen` under `pool`, never `missing`, and a person's own template outside it is `unseen` too,
said with the `aw init` line that grants the token `VM.Audit` and `VM.Clone` on that template alone, once granted read
and cloned from while it stays out of the pool; the judgement, given what `status`'s reads give and the record by the
plain `parse`, says what `compare` says, a template's record that names no UUID and a copy of another's refused among
them, and imports nothing of the engine and not the client; and `compare` sends nothing but GETs.

`build(ctx, host, settings)` builds the base template where it is missing or differs, with 2.x's role's steps, over
root SSH to the host as `routes.host_target` reaches it, holding the host's `template` section exclusively (16.8), so
that it waits for clones in flight and they for it. The image's checksum is held to its form first: an image with no
checksum to hold it to, a custom image with the default's, and a signature with no list to sign are refused before
anything is read. Then it reads, as root, the whole cluster's listing and the configuration of the guest at the
template's ID (`pve/commands.py`'s `pvesh` reads, which give what the API gives, the configuration's digest and decoded
notes among it, where `qm config` prints neither), and judges them by `pve/template.py`'s functions, root seeing what
the token may not: a guest there that is no template of this engine's, outside the pool or on another node is refused as
`compare` refuses it and never touched; the same template is left as it is, and so is one whose difference
`proxmox_template_rebuild: false` keeps; a template of the person's own is never built; a cut build's VM (16.5's
`cut`) is removed further on, as a template that differs is, but only where the run its record names is one of this
computer's jobs that no longer runs (16.8's `state`: neither `running` nor `cancelling`), and is otherwise refused with
`qm destroy` as the way on. Then, on this computer, the
image's SHA-256 from its checksum list, verified by `vendors/downloads.py` (16.7) by Ubuntu's key or the person's own,
from an unsigned list, or as the checksum gives it. On the host, each step one argument list of `pve/commands.py`'s
through the SSH runner, nothing on its standard input: the image fetched by the host's `curl` into the engine's own
image directory (`/var/lib/vz/aw-images`, or `proxmox_template_image_dir`), made 0755 and read by `stat` as it is, never
through a link, and refused unless it is a directory of the account that builds (root's, by `id -u`) that no other may
write in, since any account that can would leave a link there for root to write through; under a name of its own,
anything there cleared first, held by the host's `sha256sum` to the digest verified here and removed, naming both, where
it differs, then renamed into place by `mv -T`, over a link with the image's name and never into where it leads, and
left where it is already there with that digest; where the guest agent goes in, the image tool installed by apt where
`proxmox_template_manage_libguestfs` is on and dpkg's own state of it (`${db:Status-Status}`) says it is not installed,
one the administrator holds counted as there, and one neither installed nor absent, or whose state could not be read,
refused, installing nothing; the image's system read with `virt-cat` and one outside the Debian family refused by name,
and a copy, its name cleared first, customised with `virt-customize`; the template that differs removed only once judged
again just before it is destroyed, the listing and the configuration read anew: still this engine's template that
differs, with its record, its name, its node and the pool, under the SMBIOS UUID first judged (`Compared.identity`); one
taken out of the pool, stripped of its record, renamed or replaced in the minutes the image took is left as it is and
said with the judgement's sentence; a refusal of Proxmox's for a template a linked clone uses said with
`proxmox_template_rebuild: false` as the way on; a cut build's VM removed the same way, judged again just before, still
that run's under its UUID; `qm create` with the template's settings, the SMBIOS UUID made here, the build's record as
its notes (kind `build`, naming that UUID and the run's job: the mark that makes it this run's build from its first
write) and the fleet's pool; the disk imported; the cloud-init drive, the boot order and DHCP, with no `ciupgrade`; the
template's record written over the build's (`described`); `qm template`; and the template read back and judged again,
which must find it as its settings would build it. The run's stop is asked before the removal and before each step
from `qm create` on, so that a stop asked during the image's fetch or customisation removes nothing. Where a step from
`qm create` on fails or the run is cut, the VM at the ID is removed (`qm destroy`) where it is still no template under
the UUID this build made, read as root just before, and left otherwise, a template it made that `qm template` converted
before failing said as left for a run again; the failure says what is at the ID, and a cut says it as the seed route's
does and is raised again; one that could not be removed is the next run's
`cut`. The customised copy is removed whatever happens. What the build leaves on the host is recorded in `host.yml`'s
`made` through `fleet/hosts.py`'s one writer as it is made (16.9): each image file it downloaded (`file`), the template
by its ID, and each package of the image tool this run installed (`package`), none that was there before, so that a
cleanup removes exactly that.

`tests/unit/test_aw_engine_template.py` holds the build against a stand-in Proxmox host of `tests/unit/aw_machine.py`'s,
reached as root through the stand-in ssh, whose `qm`, `virt-customize` and `virt-cat` are the role's scenario's fakes
(`tests/molecule/`), its `pvesh` reading `qm`'s state, its `apt-get` and `dpkg-query` stand-ins of the test's own, and
the image and its signed checksum list served by `tests/molecule/fake_downloads.py`, the list signed by a key of the
test's: the first build runs 2.x's steps in their order, its `qm` calls, its customisation and its template's settings
those of the role's scenario, and records the image file and the template in `made`, the copy and the download's own
name gone; a link planted at the download's name, at the copy's or at the image's, to a directory, is never written
through, and the directory a link, writable by another account or another account's stops the build before anything is
fetched; a second run reads and changes nothing; a list whose signature does not verify, or that names no image, fetches
nothing on the host; an image whose digest differs is removed and both digests are said; every command is one of
`pve/commands.py`'s, nothing on its standard input, under the section's lock; a template a linked clone uses is said
with the way on; a template with no record of the build and a guest outside the pool are never removed, and nor is a
template that, after it was judged to differ, was taken out of the pool, moved to another, stripped of its record,
renamed or given another UUID; a build that fails or is stopped after `qm create` removes the VM it made, and one cut
short whose VM is left is removed by the run again, which then builds, while a cut build's VM whose run still runs or
is no job of this computer's, and a VM there that no build marked as its own, are left and refused; an image outside
the Debian family, a custom image with no checksum of its own and a
template of the person's own build nothing; and the image tool's packages are recorded only where this run installed
them: a package held is left as it is, one dpkg says is not installed is installed, and one half configured or whose
read failed stops the build before apt runs.

`ensure(ctx, host, settings, terminal=)` is `deploy`'s first link and the whole of `deploy --only template`, as the run's
`template` stage. It compares first. A template a VM may be cloned from as it is (`usable`: the same, a difference
`proxmox_template_rebuild: false` keeps, a person's own lacking nothing) is said and left; this engine's, where its
configuration has no cloud-init drive, which the judgement does not read (`pve/template.py`'s `cloud_init`, the check
`create.py` makes before a clone), is refused with the way on rather than called the same. A refused template, a VM at
the ID that no build marked as its own among them, is refused with the judgement's sentence, never built over or
retried; a cut build's VM is built over where `build` would remove it, and refused with its sentence where its run
still runs or is no job of this computer's, or on the seed route, which does not remove it. Otherwise it
asks for a standing way to build: root SSH that answers in batch mode, one connection that runs nothing but `true`.
Where it answers, `build` runs, at a terminal or with nobody there. Where it does not, nothing is created: at a terminal
(`runs/ask.py`'s `terminal`, decided before the run draws) the sentence says what would give one (the account's key on
the host, the agent, `ssh_identity_file`); with no terminal, `Compared.unbuilt`'s: what the template has and what is
wanted, that this run cannot build it and why, and the `deploy --only template` line to run at a terminal. Every refusal
of its own is said as the stage's failure, and a report after it records the printer's `aw deploy --only template`
line, with the host's flag, as the run's NEXT STEPS line (matter `template`, through `report.py`'s `say`). It returns only a usable template, or raises, so no
run clones from a template that is to be built and was not. A refusal exits 1; a build begun that did not end well
(`Failed`) exits 2. `tests/unit/test_aw_engine_template.py` holds it through `aw deploy --only template` against the fake
with standard input `/dev/null` and a refusing `ssh`: missing, or differing, with root SSH refused, the sentence, exit 1,
no write, one connection in batch mode, NEXT STEPS and the fleet's lock exclusive; the same template and a kept
difference said and left, root SSH never asked; a template with no drive refused; a VM no build marked handed on;
another
stage still refused; and in process, on the stand-in host, the build run where root SSH answers, and at a terminal with
it refused, what would give one, nothing run on the host.

**The golden image: `golden.py`** (card E18). Where `proxmox_template_golden` is on, a new VM is cloned from a golden
template of its key on its node, and a whole `deploy` ends by building one (`deploy._golden`, below; nothing else calls it). The
decisions are the functions of `lib/claude_vm/proxmox.py`, given the engine's records in
the form they read: `select(host, name, disk, base, key_digest=)` is `golden_choice` over the base template and the
goldens of the pool on the base's node, its key `golden_key` of the build number, the base's identity and the image's
digest (`digest`, `guest/image.py`'s key); `wanted` is `golden_targets`; `leftovers` is `build_leftovers`, and
`collect` is `golden_collectable`, past 14 days, twice the 7 a golden is selected for. An image is this engine's by its
record alone, a golden's or a build's naming its own UUID (16.5's `aged`): one with none, 2.x's records among them,
or a copy is never selected, collected or deleted, whatever its age; each deletion reads the pool again just before it, and leaves an image that
changed or left the pool since. `build(ctx, host, route, want, keys=)` never raises but
the run's own cancellation: it returns a `Built` whose lines say how it ended, and whether it failed, which another
run's build, no room or a changed base never is; its build VM takes `keys` beside `vm_ssh_public_keys` (a controller's
fleet key), and where `want` names no VMs its lines name none. Another run's build of the key under way
(started within 30 minutes), or one cut short, which looks the same, leaves the VMs on the base and is said as either; a node without the build VM's memory free builds none; a
stale build VM is deleted (one stamped by a clock up to those 30 minutes ahead of the run's is fresh, the
function left as it is). **A build is bounded so that a build VM past that age is never a live one**: `FRESH` stays
30 minutes (`proxmox_template_build_fresh`, 1800 s), and a build is made a template within `BAKING`, 25
minutes from its record's stamp, or gives itself up, deletes its build VM and says so (`_baked`). Experiment 64
measured the link at 2:40 to 3:21 of a deploy, and 1:38 saved by a clone of its golden, so 25 leaves room for a slow archive many times over, and the last 5 cover the give-up's own stop (2 minutes) and
deletion; another run that takes a build VM past 30 minutes for left over, and stops it, never cuts a bake short. Then
the base is cloned in full, under the host's `template` section, shared, where the base's configuration has the digest
its key was made of and no other run builds the key, both read again there (else none is built, and the line says which), into the pool,
named `<label>-build-<key>`, its notes one line naming
the run's job (16.5's `build_notes`), and carrying the one tag `<label>-build`, never the label, so no fleet command reaches it; every reader of the pool leaves it out (16.5's `image_vm`) from its first record to its golden's, and in the moments
before and after, when one may name it, still no command reaches it, since the fleet gives an address only to a VM it owns; its first write is the build's record
(`engine/record.py`'s `image`, through 16.5's `built`), then its cloud-init user and keys, its disk grown to the
golden's size, its start and its address from its guest agent, held against the address every other running member reports
(`fleet.address`): one a sibling reports too is refused before any login. `bake` runs `guest/image.py`'s build steps and its
generalise play on it over the run's route, each event
that names it the run's own, of no machine (`Job.apart`), so that the deploy's summary counts its own VMs. Its host key
is taken as a new VM's is (`create.let_in`), but into the run's scratch file alone, where every later connection checks it strictly: it is
never filed in the product's known-hosts file. Then its shared connection is made sure of, which every step rides: the scrub
deletes the keys a new login would need, so a machine that takes none is not baked; a home so long that none can is
told before the clone (`Route.shares`). **Nothing is done to a machine that is not the build VM**: the address is what a
guest says, and the scrub deletes a person's logins and keys. So the first command on that connection reads the
machine's own SMBIOS UUID as root (`/sys/class/dmi/id/product_uuid`) and holds it to the one Proxmox's configuration
gives the build VM (`_proved`); another, or one that cannot be read, ends the bake there, and the build VM is deleted.
Every step after it rides that connection alone (`Route.riding`, the `rides` of [§16.6](6-ssh.md#166-ssh--the-runner-over-openssh)), so a lost connection fails the step
and never logs in again to whatever answers then; before the scrub the connection is made sure of again, reopened where
it was lost, and the machine proved again on it, so the scrub never runs on a host key alone. The connection is ended with the bake, however
that ends (`let_go`, 16.6); then it is shut down,
what a clone would inherit (`ciuser`, `cipassword`, `sshkeys`, `nameserver`, `searchdomain`, `tags`) deleted, the
golden's record written as the whole of its notes with its name `<label>-golden-<key>`, read back as a clone would
read it, and made a template through 16.5's `building`. Any failure deletes the build VM, where it is still the run's,
and says so (a build that is cancelled names its build VM before that deletion begins, since the run may end before it does), a running one stopped first (its stop followed for 2 minutes, sent once more where the file lock refused
it) and owned again from a read after the stop, since Proxmox refuses to delete a running VM. A stale build VM that
runs is stopped the same way on its way to its deletion, as `golden_collect` stops it, through its `aged`
`Owned` (16.5), the one image's that may be stopped, the stop holding the digest its age was judged on, then judged
again whole from a read of the pool after the stop (`aged`, its UUID, its name and the same record) before it is deleted; a stop
or a deletion that fails is said, never raised. A clone whose task was lost is followed again for 2 minutes and deleted only once seen to end OK: seen
to fail, it says so and nothing is deleted at its VMID; never seen to end, its VMID is named for a person to look at and
nothing is deleted. `tests/unit/test_aw_engine_golden.py` holds it against the fake, the bake a stand-in, and `tests/unit/test_aw_person_key.py`
the bake itself, against a real sshd that refuses a login once its keys are gone.

**What `init` makes on a host: `access.py`.** One list names every object a first `init` makes on a Proxmox host with
its administrator's authority, and one check tells what is there of each; the script that makes them is their one
rendering, `as_script`'s, run over root SSH on a `y` or printed for a person to run, and this module runs nothing.
`objects(host)` is the list, in the order it is made: the pool, its comment the fleet's mark (`fleet/mark.py`'s
`render`, `controller=none`); the engine's role, `AgentWarehouse`, whose privileges are what the one table of privileges
needs on every kind of path (16.5), so that one table says both what the client calls and what `init` grants, and a call
added to it is granted with no list of this module's to change; under `proxmox_audit_scope: node`, its default, the
audit role, `AgentWarehouseAudit`, `VM.Audit` alone; where `proxmox_template_custom` names a template of the person's
own outside the pool, the clone role, `AgentWarehouseClone`, `VM.Audit` and `VM.Clone`; the user, `agent-warehouse@pve`;
the user's grants; the token, `aw`, with privilege separation; and the token's grants, the user's again, since such a
token holds what both hold. The engine's role is granted on the pool (`aw-fleet` where none is named), the storage for
VM disks, each bridge a clone's source has a network card on, which a clone asks `SDN.Use` on, and the node; the audit
role on `/vms`, read only, so that `status` shows the node's other VMs and a capacity made from all of them; the clone
role on the person's template alone. A role is one set of privileges granted on a path, so the engine's role, which
writes, is granted on no guest outside the pool; under `pool`, the stricter opt-in, the token's writes and its reads of
single VMs stay within the pool and that template. Under both, `Sys.Audit` on the node, which `status` needs for the
node's capacity, also reads the node's report, and that report holds every guest's configuration. The user's grants come
before the token and the token's after it, since an ACL entry can name only a token that exists. `Host` holds each value
of a host to the form Proxmox gives it before any object is made of it, a pool's name from a letter and with no `/`,
which on Proxmox VE 9.2 makes a nested pool (`POOL_NAME`, and `POOL_RULE` its words: the settings table's one rule of a
pool's name, `registry.POOL_NAME`, which `proxmox_pool`'s form holds), and `Host.of` reads them from a host's settings.
`check(object, found, host_flag=)`, given what one read of the host holds (`Found`), answers missing or the engine's own
and nothing else: a pool whose comment does not carry this fleet's mark is refused with `fleet/mark.py`'s sentence,
never taken, and so is a token of the list's ID made without privilege separation, which holds every privilege of its
user, with the line that deletes it and init's line that makes one beside it, for the host `host_flag` names as the
printer takes it, which every caller gives, a further host's name or `""` with one (`Found` holds each token's
separation by its full ID); a role is told with what it lacks and what it holds beyond its privileges; and the audit and
clone roles, granted on guests outside the pool, are held to their privileges exactly. `plan(objects, found,
host_flag=)` makes each object that is missing and appends to a role what it lacks, never taking one away. The engine's
role holding more is granted all the same and said, with `pveum role modify AgentWarehouse --privs` and its fifteen as
the line that keeps it to them, so that a privilege a later table drops is said, never kept in silence. A role held
exactly that holds more is neither changed nor granted, and said with the line that fixes it (`pveum role modify
AgentWarehouseAudit --privs VM.Audit`, as root on the host), since on `/vms` it would hand each privilege it holds over
every VM of the node; where its grants are there already, it is said to give each of them now. A grant of one of the
engine's three roles to the list's user or token on a path the list does not make with these settings - `/vms` once
`proxmox_audit_scope` went from `node` to `pool`, a template no longer named, a storage or a bridge given before - is
left, since init never takes a grant away, and said with the line that removes it (`pveum acl delete /vms --roles
AgentWarehouseAudit --users agent-warehouse@pve`, as root on the host), once, in order of its path, its role and whom it
is for; an entry whose path is not of the form Proxmox writes one (`ACL_PATH`) is not said.

`tests/unit/test_aw_access_objects.py` holds it: the list, its order and its count, fifteen objects with the defaults
and twelve under `pool`; no object but the pool with the mark, the roles, the user, the token and their grants, each of
a kind and an ID `host.yml`'s `made` records; the engine's role as the table's needs, each need granted where Proxmox
checks it, and a call added to the table granted, or found where no grant could reach it; the token's `VM.Audit` on
`/vms` through the audit role alone under `node`, nothing on a guest outside the pool under `pool`, and a person's
template through the clone role on its own path under both; every value Proxmox makes no object by refused, never said
back; and the invariant, over a host holding nothing, everything, everything but one object, a role lacking or holding
more and a grant that does not propagate: `check` answers missing or the engine's own and nothing else, a pool of
another fleet's, of no mark or of a control VM refused with nothing planned, a role of the engine's own given what it
lacks and losing none and one holding more granted and said, a role held exactly that holds more, or lacks one and holds
more, said and left ungranted, or said to give it now where its grants are there, and a token known by its full ID and
its separation, another user's of the same ID missing and one made without separation refused, its init line naming the
host its caller gives, which no caller of `check` or `plan` may leave out; and a grant of the engine's roles that a
host's settings no longer make said with its delete line and never taken away, once, and only for the list's user or
token, one of the three roles and a path of Proxmox's form.

**The script that makes them: `as_script`.** `as_script(host, custom, host_flag=)` renders the list as the script `init`
runs on the host as root, `/bin/sh` run as `sh -s` with itself on standard input: over root SSH on a `y`, or printed by
`aw init --print-commands` for a person to run there (`aw init --print-commands | ssh root@<host> sh -s -- --dry-run` to
see each command, then the same without `--dry-run`). It is rendered each time and never written into the checkout; its
header says it was rendered by `aw init` for the host's node and fleet, and its lines that print and run it are init's
as the printer writes them (16.2), the header said through `said` with each a `Line`, with `--host` and the host's name
for a further host (`host_flag`, which every caller gives, as the token's sentence names it too). Its options change the
values the list is made of: `--storage`, `--bridge`, `--user`, `--token`, `--pool` and `--audit-scope node|pool`, each
the host's value where not given; and with `from_node` (card E21), the storage or the bridge that is neither given
nor set is rendered empty, and the script takes the node's only one, said, else stops naming its option, never a
default; and a person's own template, which `proxmox_template_custom` names (`custom`), is
looked up on the host by its name, the one guest of that name and a template on the node, with the bridges its network
cards are on, so the host it is rendered for has the base template's bridge alone and no template's ID. Each object is
one call of the script's fixed interpreter (16.5, `pve/script.py`), its values the script's shell variables: the list is
made for a host of placeholders, each rendered as its variable, the objects of one scope under that scope's test, the
clone role and its grants under the template's lookup, and a bridge's grants in a loop over the bridges; and at every
rendering the shape is held to the list itself, under each scope, with and without the template, over one bridge and
two. The calls run twice: first each reads what is there and decides as `check` and `plan` decide, a refusal ending the
run before anything is made; then each makes what was decided, in the list's order, and the token's secret is printed
last, the one line on standard output, everything said to a person going to standard error. Every check of a value and
every sentence the script says of the list is this module's or `fleet/mark.py`'s, rendered: a value of another form than
Proxmox makes an object by is refused before any `pveum` and never said back; a pool another fleet marked, one naming a
control VM and one whose mark cannot be read are refused; a pool with no mark is refused naming `--take-unmarked`, and
taken only given `--pool <name> --take-unmarked`, the mark added at its comment's end and the rest kept (a comment
it would take past `COMMENT_MOST` characters refused by name, Proxmox declaring no length for one: card E8), while
`--take-unmarked` without `--pool`, or for a marked pool, is refused; a token made without privilege separation is
refused with its delete line, and one whose comment carries a mark that is not this fleet's (another fleet's, a control
VM's, one that does not read) with `check`'s sentence naming `--token-id`, since two fleets share the user and never a
token, whose comment carries the fleet's mark as the pool's does, a token whose comment carries none taken as it is; a role holding more than its own is said and granted, or withheld, as `plan` says; and a
grant of the engine's roles these settings do not make is said with its `pveum acl delete` line and left. The script
runs only as root, on Proxmox VE 9 or later, and refuses `root@pam` and any option it does not have, 2.x's `--move`
and `--template` among them. `--regenerate` (card E8's take-over) makes the token's secret again, `pveum user token
modify <user> <id> --regenerate --output-format json`, whose `value` is printed as a new token's is, only of a token
whose comment carries this fleet's mark, and makes the token where it is not there; with `--no-token` it is refused.
`--no-token` makes no token and changes nothing where the token is not there; a step that
fails after the token was made says that it is there with its secret unsaid, and the line that deletes it, after which a
run again makes it anew. The dry run prints the commands, one an object, every token ID quoted, the token's own line
asking for JSON, whose `value` is the secret; `--list` prints the node's storages and bridges.

`tests/unit/test_aw_access_script.py` holds it, each case the rendered script run as `sh -s` under `/bin/sh` against the
stand-in `pveum` and `pvesh`: a fresh host gets every object in the list's order and the secret alone on standard
output; a second run changes nothing and prints no secret; a role an older version made gets what it lacks and loses
nothing; the dry run prints one line, quoted as `shlex` quotes it, for each step of `plan(objects(host), found)` and
says each of `plan`'s sentences, the run makes those steps, and once made nothing is left to make, over a fresh host,
`pool`, values of another host, a host an older version half made, a grant that does not propagate, roles holding more,
`--no-token`, a person's template inside and outside the pool, a host set up under `node` and run under `pool`, and
grants of the engine's roles these settings do not make beside some that are not said; `--no-token` with no token there,
`--dry-run` and `--list` change nothing; under `pool` nothing is granted on a guest; every printed token ID is quoted
and the token's line asks for JSON; a grant that fails after the token says its delete line and prints no secret; a host
set up under `node` and run under `pool` says each `/vms` grant with its delete line, removes none, and a line run
removes what it names; and each refusal leaves the stand-in's state byte for byte as it was: not root, Proxmox VE 8, a
value of the wrong form before any call of the stand-in's, `root@pam`, an option it does not have, a token without
privilege separation (its init line naming a further host's `--host`), a pool of another fleet's, a pool with no mark
without `--take-unmarked`, `--take-unmarked` without `--pool` or for a marked pool, and a template that is not the one
guest of its name on the node or has a network card on a bridge not there. Card E8's: a token another mark names is
refused under every option and one with no mark taken, over the same corpus; `--regenerate` prints the one line and the
new secret, makes a missing token, and refuses with `--no-token` and for a token no mark names; and two fleets on one
host share the user, granted on both pools, each token's own entries on its own pool alone, the second fleet's default
token ID refused naming `--token-id`, and a token without privilege separation refused. A corpus of comments holds the
script's reading of the mark to `fleet/mark.py`'s, separators and spaces of every kind among them. The header's lines are the
printer's, a further host's flag in them. The rule of V2-9 has a test of its own: no file of the checkout, tracked or
untracked and not ignored, holds a rendering, found by its header. The stand-in reads no guest's configuration, so a
`pvesh` of the test's own, first on `PATH`, answers that one read and hands every other to the stand-in.

**The API's certificate: `certificate.py`.** Before `init` sends a Proxmox host anything that carries a credential,
`work_out(host, given, root_ssh, ask)` settles what its API's certificate is held to, by `trust.py`'s probes,
which carry none, and returns `Kept` (the anchor to keep, or none) or a `Refusal`. First what checking uses now: the
host's anchor, its name checked unless a fingerprint is recorded beside it, which the certificate presented must then
have, as the client holds it; or, where it keeps none, this computer's certificates, certifi's list with the file
`tls_ca_file` names added, handed to the probe as their certificates' text, so that `trust.py`'s own idea of a store,
which reads `REQUESTS_CA_BUNDLE`, is never asked. Where that verifies, nothing changes: a host the computer's
certificates verify keeps no anchor, and one its CA renews verifies still. A `--certificate` given is compared there
too, with the kept anchor's own fingerprint (a CA's, or that of what the address presents, which verifies against it)
or, where the host keeps none, with what the address presents: a match is said and keeps no anchor where there was
none, and a mismatch is a refusal that names both. Otherwise the host's certificate files read over root SSH
(`read_over_root_ssh`: one command, each file looked at before it is read, none larger than a certificate file is): its
CA where what it presents chains to it with the name checked (`trust_kind: ca`, no fingerprint, so the CA's renewals
verify), else the node's own certificate without its chain (`node`), its fingerprint recorded beside it; a
`--certificate` given is held to what is kept, a CA's taking the fingerprint of what the address presents too, the
node's own that verifies against it. Where neither verifies and what it presents is the host's own under another name (the
node's own certificate, byte for byte, or one the host's CA signed, and nothing else), that certificate as the node's
own, held to its fingerprint and not to a name, which the client then reaches at any address. The node's file is read
for its first certificate alone: a custom certificate is served with its chain, and an intermediate of it taken for an
anchor would pass whatever it issued, for any name, for the host's own. Where what it presents is none of the host's, or
nothing, a refusal marked `impostor`. Where root SSH does not answer, is not tried or reads no certificate, nothing on
the host vouches for what the address presents: its fingerprint is shown, and it is kept, as the node's own, only on the
person's yes or where it is `--certificate`'s; with nobody there (`ask` None) and none given, a refusal that names
`--certificate`. An anchor that no longer verifies is put in place of the one kept only on a yes that shows both
fingerprints, or where the new one was given, or, for a new CA, where the node's own fingerprint was given, unasked
and said so. The node's fingerprint is held in the one handshake that verifies it against the CA (`_node_given`: a GET
with no credential through `pin.kept` of the CA held to that fingerprint), never read apart from it. No sentence says to check less. What is kept is made through
`pve/pin.py`'s `kept` once before it is returned, the one way a context is made here; the probes' contexts are
`trust.py`'s, and its probe that checks no name (`check_hostname=False`), which carries no credential, is handed only an
anchor held to a fingerprint, the certificate the address presents, or, inside `proxmox_trust_presented`, the host's CA
as root SSH read it: never the node's file, whose chain would make an anchor of each intermediate. A yes is the person's
answer `True` and nothing else. A `Kept` carries the `Pin` made of what it keeps (`pinned`), the one connection its
caller sends the token through, so that no caller makes it again from what it wrote or read back; a `Refusal` carries
none, and its `impostor` says only why; it asks for the address to be checked in the host's `host.yml`, or, for a host
whose files `init` has not written yet (`Host`'s `filed` false), the address given. The caller writes what is kept through `fleet/hosts.py`'s `write`, the anchor
with its kind and fingerprint. `tests/unit/test_aw_engine_certificate.py` holds it against local TLS servers made as Proxmox
makes its certificates, each case of 2.x's `init_check.yml` carried, the host's files read over root SSH from a
stand-in machine (`tests/unit/aw_machine.py`, 16.10), and the rules that nothing in `engine/` builds a TLS context but
through `pin` and nothing of the new engine reads `trust.py`'s `_store_files`.

**`init` with nobody there: `init.py`.** `aw init --no-prompt`, or `aw init` with no terminal, asks nothing and makes
nothing on Proxmox. It takes one typed mapping, `Given`: each value held to its kind by `init.init_answer` and
Proxmox's own format of a name, and the token's secret from `--token-secret-file`, made absolute from the folder `init`
was started in, or from `AGENT_WAREHOUSE_TOKEN_SECRET`, never from the command line and never both; a word after the
options is the one check's refusal, never said. No refusal of `--token-secret-file` says the path typed: one that names
no file is refused in one sentence (`NO_FILE`), and a file that is there but cannot be read in another (`UNREADABLE`),
as the variable's refusal never says its value, since what was typed may be the secret pasted in place of its file,
whole or a little off (a character cut or mistyped, its hyphens pasted as dashes, a space inside), which no test of its
shape would find; the person has the path on their own line. A file that is there is read as any other, whatever its
name. The variable is taken out
of the process's own environment into a `Secret` at the very start of `init` (`taken`), as 2.x's engine took its own
such variable out at once, so that
nothing the run starts holds it: not root SSH's child, nor any other the runner or `runs/children.py` starts. A home
whose root or `fleet/` is a link is refused before the run's job is made, and again by `unattended` before anything is
sent or written, so that nothing is written through it, and the same command finishes once the folder itself is in its
place. As its run, under the fleet's lock, `unattended` reads what is set (the host's folder, the three files of
overrides, `fleet.json` and the vault, opened as `vaultkey.py` finds its key: a fleet
with no key file yet has its key made once every check has passed, and a key named elsewhere for a fleet with no vault
yet is `NoVaultYet`'s refusal, as is a pool the host's `settings.yml` sets that is no name of a pool, which the read
holds to `proxmox_pool`'s form, the rule `--pool` is held to, naming the file); refuses a value given that differs from
the one set, naming both, the secret unsaid, with nothing written; works out the API's certificate with
`certificate.py`'s `work_out` and nobody to ask, the host's own certificates read over root SSH where nothing else
vouches for them; and, where the secret was given, reads the pool with it through the `Pin` the `Kept` carries. Holding
a token Proxmox takes for a pool whose comment carries a mark with `controller=none` is the authority: `fleet.json`
takes the mark's fleet ID. A mark that names a control VM, another fleet than `fleet.json`'s, none or none that reads,
and a pool or a token Proxmox refuses, are refusals with nothing written; with no secret given the fleet keeps its ID,
and a new one gets none yet, so no vault and no default pool either: an ID made then would shut a later run out of
taking over the fleet the pool's mark names. Then each file through its one writer, none of whose locks is held around
another's, each only
where nothing is set: the key (`vaultkey.make_key` at `vault_key_file`'s place), `fleet.json`, the vault
(`sealed.create`, then the secret as the host's `token`), `host.yml` and its anchor (`hosts.write`), with `made`
recording by ID what the administrator made by hand where the secret was given, or what the offer made (below), the
host's storage, bridge and pool (`aw-fleet` where none is given or set), the fleet's `github_username` and `vpn`, and
`client.yml`'s current host. The names written where none is given are the engine's own: the user
`agent-warehouse@pve`, the token `aw`, the pool `aw-fleet`, and the first host `pve`. `made` records the pool, the user
and the token only where each is that default (`OWN_NAMES`), the offer's roles where each is one of `access.ROLES` and
its grants where the role is, the user or token is the engine's own and the path is of Proxmox's form, never a name the
person gave or `host.yml` sets, which may be an object of the person's own that a
cleanup by `made` would then remove; the run's report names the fleet the pool's mark gives wherever the secret was
given, though `made` may then record nothing. A run stopped after any write goes on from what it wrote, and the same
run again writes nothing.

**`init` at a terminal: `attended`.** With standard input a terminal whose foreground the run is, as `runs/ask.py`'s
`terminal()` decides for each question (16.8), and no `--no-prompt`, the same steps run drawn live (`INIT`, one stage
whose steps are the questions), and each question whose value is still unset is asked, in plain Python, through
`runs/ask.py`'s `ask` alone (16.8): nothing in `engine/` or `fleet/` reads `/dev/tty` or uses `getpass`. The questions
are 2.x's in their words, in the report's first-run order, the host first: its address; the token's ID, where no
`host.yml` names one (Enter keeps the engine's own, and so does a second answer that is not a token ID, said, as its
second asking says); E3's question whether to trust a certificate nothing on the host vouches for, a yes or no whose
safe answer is no; the token's secret, hidden, where the vault holds none and none is given; the node, the storage and
the bridge, each a menu of what the host lists to the token, read with it, 2.x's rows above it saying what the token
lacks on each (`init.init_candidates`, against the privileges `pve/privileges.py`'s `needed` gives each kind), a yes or
no where only one can be used, yes marked first, so that Enter writes the name the host reported and no or Esc leaves
it, and a menu of several, which Enter leaves; the SSH key, asked only where `vm_ssh_public_keys` is unset and
`~/.ssh/id_ed25519.pub`, which its default reads at every run, gives none, as a menu of the other public keys in
`~/.ssh`, which Enter leaves (each a regular file of its own, never read through a link or waited on as a pipe); whose repositories are cloned; the VPN, a menu, `none`
first, then `tailscale`, written as `vpn`; and Tailscale's auth key, hidden, only once `tailscale` is chosen, given or
set, where the vault holds none and `tailscale_auth_method` is not `web`, sealed in the vault and never taken from the
command line. A typed answer is held to its kind, asked once more saying the rule where it does not fit, and left where
Enter (Esc at a menu) is pressed, or where a second does not fit, said. Each answer is then a value given, and the run
goes on as with nobody there, writing only what is unset; with the host's address left, only the fleet's own answers are
written. What was left is said, and NEXT STEPS keeps the line that asks again; one Ctrl-C at a question ends the run
with nothing written. A run in the background of its terminal (`aw init &`) is one with nobody there, never drawn: the
live region's change of the terminal's settings from there would have the terminal stop it (`SIGTTOU`) before its first
question. `tests/unit/test_aw_engine_init.py` holds it at a pseudo-terminal of its own, against the fake.

**The offer, and `--print-commands`.** At a terminal alone, between the token's ID and its secret and once the
certificate is settled, `attended` offers to make what is missing on the host: `as_script` rendered for the host's
values and the fleet's ID (`fleet.json`'s where there is one) is run there as root over root SSH in batch mode, `/bin/sh
-s` reading it from standard input, no copy left on the host. The node is read first where `settings.yml` names none
(`hostname -s`); the script's `--list` gives the storages and bridges where none is given or set (the only one the
node lists, taken and said, else `_picked`'s menu, the default in effect first and marked so, which Enter leaves), the
bridge set where the fleet sets `proxmox_template_bridge`, which the script grants and nothing asks again (`_the_lists`
neither) or writes as `proxmox_bridge`; `init` and `--print-commands` refuse `--set proxmox_storage` and `--set
proxmox_bridge`, naming `--storage` and `--bridge`, which `init` writes, and `--set proxmox_template_bridge`, the
fleet's, naming `aw settings`; then
its `--dry-run`, with `--no-token` where the vault holds the token's
secret or one is given. Where something is missing, the plan (each object of the list with its privileges, and whether
it is there), the dry run's commands and what the script said are shown with the question, "Set it up now? y or n",
no first, and the script runs on a `y` alone. On the `y`, `fleet.json` is written first where there is none, with the
ID the script marks the pool with, so that a run cut after it finds the same ID; the script, the vault's write, `made`'s
record and any deletion then run as one shielded phase (a Ctrl-C lets it finish), and where the run is ended inside it
anyway the token's delete line is said (a token whose secret the dry run said it makes again excepted, card E8: then
that the next `init` asks again; the rescue itself reads the run's own token line, since the script decides again).
Its standard output, the token's secret, is held to a UUID and sealed in the
vault before anything else runs, then read back; where it is not there as printed, where the script printed none, or
where it failed after it made the token, the token the run made is deleted again and `init` stops, and where the
connection is lost after the token, the delete line is said. The token is the run's own only where the script said a
command after its line, finished, or said it made it (in an `error:` line of its own, never a `+` line, which may quote
a pool's comment): its line is said before the add, so a run that ended by itself on
that line had its add refused, and nothing is deleted. What it made of the engine's own names, the pool, the user,
the token, the three roles and their grants for the engine's user or token, is recorded in `host.yml`'s `made` with
this engine its maker, read from the commands the script said it ran (its `+` lines). No, Esc, Enter, root SSH that
does not answer, a script that refuses, nothing missing, and a token there whose secret is held nowhere here, in a
pool nothing shows is this fleet's, leave the host as it was, said, and the secret is then asked. Where root SSH does not
answer a fleet with no ID yet, and at a no after a take-over was chosen, what is said is to run `init` again, never
`--print-commands`, whose new ID would shut the take-over. With nobody there no offer is made.

**The pool's mark on the offer** (card E8). Before the dry run the pool is read as root reads it (`pvesh get /pools
--poolid`, `pve/script.py`'s `pool_read`); it decides only what is asked, and the script decides again. A pool whose
comment carries no mark is taken only where it is named (`--pool`, or the host's `proxmox_pool`), its comment and its
members shown in the question and the script run on the `y` with `--pool <name> --take-unmarked`; else it is refused
naming both ways, the by-hand road in that same form, as it is where a secret given reads it with nobody there. Where no
token's secret is held or given and the comment carries a mark with no control VM, another fleet's, or this fleet's with
its token there, `init` asks which of two things is meant and does neither unasked: taking the fleet over (where
`fleet.json` names no fleet or the mark's) runs the script with the mark's ID and `--regenerate`, every other copy of the
token's secret then failing, and `fleet.json` keeps the mark's ID; using another pool (where `settings.yml` names none)
asks its name and, where no token was named, the token's full ID, never the other fleet's (Enter takes one named after
this fleet's ID), and makes a fleet of this computer's own there. Enter or Esc does neither (16.8), and neither, or
no pool named, ends `init` with nothing written and nothing more asked, so that the next run asks the same. So does a
token or a pool that can never be this fleet's (another fleet's, or one with a control VM): no secret of it is asked for
or sent, and the way on names `host.yml`'s `token_id` where that file names the token. Where `fleet.json` names a fleet
of which nothing is sealed here, the words say that deleting it opens the take-over, and what that forgets. Where
the mark's ID is `fleet.json`'s, a run of this computer's cut before the secret was kept or another computer of the
fleet's, the first is asked as making the fleet's own token's secret again, never as a take-over. A token whose secret
the run said it makes again (`token modify`) is never deleted where the vault cannot be written: the run did not
make it, and deleting it would leave the fleet with none; the next `init` asks again. One a take-over adds, the token
gone, is the run's own, and deleted as any token the run made (review 76).
`aw init --print-commands` prints the same script on standard output, and on standard error how to
run it as root, reading `host.yml`, the settings and `fleet.json` alone: no vault, run, lock or request. Where neither
the command line nor a layer of the settings names the storage or the bridge (nor `proxmox_template_bridge` the
bridge), it renders it `from_node` and says so (card E21). The offer's by-hand line, after a `n` or a root SSH that
does not answer, names the storage and the bridge given, picked at the menu, or the template's bridge (`_by_hand`),
so the print renders them; a lone one taken is not named, as the print takes it from the node too. Its one write
(card E8): with no `fleet.json`, the fleet's ID it renders is written there and said, so that a second print and the
offer render the same ID, and a by-hand run again after a partial one is never refused as another fleet's.

**The checks: `init_checks.py`.** Once `init` has written, at a terminal or with nobody there, it checks what a first
`deploy` needs of the host and says each check as one of the lines, `ok`, `!!`, `--` or `note` and its text, with
the fix after a colon; it exits 1 exactly where it said a `!!` line, and `aw init --check` runs the same checks under
the same lock, takes no value but `--host` (it refuses `--set` too), and writes nothing. The host is opened as every
workflow opens it (`fleet/opened.py`'s `connect`, lenient as `settings` and `vault` are, from the fleet's files alone,
but a further host's (below): never a `--set` value of the run, which a plain `init`'s checks say first in a `note`
line, read by none and written by none, naming those `init`'s own steps before them took (`TAKEN_BEFORE`: the
certificate's `tls_ca_file`, the access script's node, pool and audit scope), with the line that writes one, its
`--host` where the fleet has several), through the anchor `init` kept, so no check runs before
the certificate is settled. In this order: the API answers, is Proxmox VE 9 or later and takes the token; the pool is
there and its mark names this fleet with `controller=none` (`fleet/mark.py`'s sentence for any other); the node, settled
where the host's own `settings.yml` sets none (the one node online, else the node root SSH's `hostname -s` names); the
base template, by `template.py`'s `compare`; the storage and, before the template is built, the bridge, each as the
node lists it, where the host's `settings.yml` sets none the default settled only where it is the one listed, else
a `!!` line naming `init`'s `--storage` or `--bridge` (`_unasked`), and where the fleet sets
`proxmox_template_bridge` the bridge that one, held to the list and never settled as `proxmox_bridge`; the permission check, `/access/permissions` read with no `userid` on the pool, the storage, each bridge a
clone's source has a network card on and the node, each held to what `pve/privileges.py`'s `needed` says there and
each missing privilege named with its path, never the path of a default `_unasked` refused; `VM.Audit` on `/vms` under
`proxmox_audit_scope: node` (a `--` line where it is not held) and anything more there, which changes every VM of the
node (a `!!` line); a template of the person's own held to its clone grant; root SSH, where the template is missing or
is to be rebuilt; the route, by `routes.py`'s `settle`, and the hop's login where it goes through the host; and that
the machines get an SSH key. Each
name the host reports (the nodes, `hostname -s`, the storages and bridges listed, the template's cards' bridges) is held
to Proxmox's own format (`checks.proxmox_name`) before it is settled, written or put in a path; a name outside it is
said as JSON alone, and a name the client refuses is a `!!` line. Every call is a read: the client's GETs, which follow
no redirect, and `true` and `hostname -s` over root SSH. The node, the storage and the bridge settled are written, under
`init`'s own rule, only where the host's `settings.yml` sets none and only with nobody there, but a further host's
(below): at a terminal the person's answers are the rule, so what they left for later stays unset, and `--check` writes
nothing. At a terminal the lines are one report of matter `init_check`, said through `report.py`'s `say` after
`init_settings`' own, its NEXT STEPS line init's printer's line with what running it again does; with nobody there they
are printed, a sentence after them saying what is left. `tests/unit/test_aw_engine_init_checks.py` holds them against
the fake Proxmox and a refusing `ssh`.

**A further host: `aw init --host <name>`** (card E10). Where the fleet holds another host's folder than the one the run
sets up (`init.py`'s `_further`; `fleet/hosts.py`'s `first` once the host's own folder is there), the run is a further
host's, with nobody there or at a terminal, by the same road: `--host` held to the host name's pattern and
`hosts.model.name_refusal`, so that a value with a dot or a colon is refused as any other name outside it, never taken
for `--address`; its address given or asked; the administrator's authority taken in the same two ways, the offer over
root SSH and `--print-commands`, each rendered with `fleet.json`'s ID, so that the host's pool carries the fleet's own
mark, and a mark a secret given reads that names another fleet is refused. Its token's secret is that host's named
secret in the one vault (`token@<name>`); `AGENT_WAREHOUSE_TOKEN_SECRET` is refused, since it may hold the first host's
secret, exported for it, and the secret then comes from a file or is typed. Nothing of the fleet's own is taken or
asked: `--github-user` and `--tailscale` are refused, and at a terminal neither the SSH key, GitHub, the VPN nor
Tailscale's auth key is asked, nor the node, the storage and the bridge, which its checks settle. What the host sets
for itself in its own `settings.yml` (the storage, the bridge and the pool given, `aw-fleet` where none is, and the
node) is not written by the run but staged (`init.py`'s `Further`), and the checks, given it (`init_checks.py`'s
`staged`, which they read as set, the host opened with it as a run's values), write it with what they settle only once
every check has passed, no `!!` and no `--` line, each where the file sets none (`_keep`); else none of it, said, and
runs against the host refuse it until a run of init has passed them all (the node, the storage and the bridge are each
host's `always`). The first host's files, the fleet's own and `client.yml`'s current host are left as they are.
`tests/unit/test_aw_engine_init.py` holds it against two fake Proxmox hosts with different secrets.

**A fleet of machines alone: `init --machines`** (card J14). `init`'s first question, a step of its own (`kind`) before
the host's address, is what the fleet runs on: a Proxmox host, machines, or both. It is asked at a terminal alone, and
only where the fleet holds no host's folder and nothing given belongs to Proxmox; Enter takes a Proxmox host, and so
does a run with nobody there. `--machines` answers machines; beside it every option that belongs to Proxmox
(`rules.py`'s `PROXMOX_OWN`, rule `init.7`) is refused by name, and so is `AGENT_WAREHOUSE_TOKEN_SECRET`; in a fleet
that holds a host's folder it is refused too, since that fleet has a Proxmox host (`_machines_beside`). Answered
machines, the run (`init.py`'s `_machines_alone`) asks nothing of a Proxmox host and no key of the person's: at a
terminal whose repositories are cloned and which VPN (`none` first), never Tailscale's auth key. It writes the vault's
key, `fleet.json` with an ID it makes (`record.new_id()`, a lowercase UUID), a vault that may hold nothing and the
fleet's settings, each where nothing is set; no `hosts/` folder, no machine, and no `client.yml`, whose one field is the
current host. It says the fleet's ID, that nothing was sent to any Proxmox host, and `machines.yml`'s form
(`fleet/machines.py`'s `EXAMPLE`); answered both, the Proxmox road runs and says the form too. Its checks, and `init
--check` with no host named, in a fleet with no host's folder and a machine `machines.yml` lists (what the fleet is,
read inside the checks' refusals: `fleet/hosts` unreadable is one `--` line; with no host and no machine, the host's
`--` line), are `init_machines.py`'s: for each machine `machines.yml` lists, reached as every run reaches one (`fleet.requested` with `change=False`, on the fleet opened by
`fleet.open_machines`), whether its host key is filed (one not filed is not dialled: its line names the deploy at a
terminal that shows the key's fingerprint and files it on a `y`, card J8, or, where the fleet's vault holds its key, a note
that the next run files that key and asks nothing); whether it answers, by J5's marker read (`not reached` and why where it does not); how `sudo`
answers, `sudo -n true` first, then, only where it asks a password and one is held (`password_of`, the vault's
`vm_password`, D7's seam), the same with it: "sudo asks nothing", "sudo asks a password, and takes the one the vault
holds", a `!!` where none is held, since `sudo -n` says the same words for a password rule and for no right at all, and
a `!!` where sudo refuses the one held; and what the marker says, `adoption.status_line`'s sentence with the way out of
`decide`'s, a note for no marker and a `!!` for another fleet's, a controller's or one that cannot be read. Every call
is a read. A `deploy` or a `login` (card J10) whose every name is a listed machine (`fleet.every_listed`), in any
fleet, reaches no Proxmox host, and GitHub's count reads no pool there: it resolves the settings for `machines` and opens the fleet with `fleet.open_machines` (16.9), whose route
is direct (`routes.py`'s `_direct`). `tests/unit/test_aw_hostless.py` holds it: the refusals and the marker's lines in
this process, the four `sudo` lines against F30's stand-in machines, `NoHost` raising on every request, the token's
variable refused, and `init --check` with no host and no machine (the host's `--` line) and with `fleet/hosts` a file
(a `--` line); through `tools/aw`, `init --no-prompt --machines`, then `init --check`, `deploy --adopt` and `status` of
a stand-in machine, `login`'s refusal of it while it is not adopted (J6's, exit 3), and at a terminal the first question stopped and killed (143), then
answered machines; and in a fleet with a host against the fake Proxmox, `init --machines` refused, then `deploy --adopt`
and `status` of a listed machine, the fake's requests counted before and after, unchanged.

`tests/unit/test_aw_engine_init.py` holds `init` against the fake Proxmox, through `tools/aw` with a refusing `ssh`
first on `PATH` and in this process with root SSH a reader of the test's own; its runs through `tools/aw` from a home
short enough for the host's shared socket, so that root SSH starts its child with that socket, as from a person's home,
and a recording `ssh` holds that the child's environment has neither the variable nor the secret; with the invariant
that no file under the fleet's home holds the secret in clear and the vault on disk is sealed. `tests/unit/fleet_fixture.py`
gives any other test a whole fleet folder in one call, made by this run.

**The seed ISO: `seed.py`** (card E15, the add-on's, on base-next). The route that builds the base template through
the API with no root on the host (experiment 8) boots the stock cloud image once from a small cloud-init volume, the
seed. `user_data()` installs and enables the guest agent, then starts the seal as a transient unit ordered after
`cloud-final.service`: it removes the host keys, runs `cloud-init clean --logs --machine-id --seed`, removes itself and
powers off, so a build whose agent never installed ends in about a minute, and the sequence makes a template only where
the agent answered; where the clean fails the seal stops before the power-off, and the build runs on to its deadline
and is refused, never converted. `users: []` keeps the image's default user out. `meta_data(user)` names the build's
instance by the user data's SHA-256. `build(user, meta)` writes the volume as Proxmox writes its own cloud-init drive
(ISO level 3, Joliet, Rock Ridge 1.09, the label `cidata`) with pycdlib, and its bytes depend on the inputs alone:
pycdlib stamps every date from the clock and the local zone, so while a build writes, under a lock, the six modules of
pycdlib's that read the time are given one whose clock is `CLOCK` and whose local time is UTC, put back however the
build ends; the process's own clock and `TZ` are never touched, since the engine's other threads read deadlines
meanwhile. A file on a storage is named by its digest (`seed_name`, `image_name`), so the next build finds the same
file, where an upload of a name already there replaces it without a word. pycdlib is a `[project]` dependency, so every
install that runs the engine has it (card E16), imported by `build` alone. `tests/unit/test_aw_engine_seed.py` holds
it, a fixed input's digest among it, so that a pycdlib that changes any byte is taken on purpose.

**The base template through the API: `template.build_by_api`** (card E16, the add-on's, on base-next; a run calls it
only under `proxmox_template_route: api`, card E17). It builds what `build` builds, with no root on the host, through the client
`pve/storage.py`'s `Files`, as experiment 8 did on Proxmox VE 9.2.27. Under the host's template section, `compare`
judges first, and only a missing or unseen template is built: one that differs is refused with its sentence. The
seed route (below) removes a template that differs before it calls it. The image's SHA-256 is worked out on this
computer as `build`'s is. The image and the seed go on one storage that takes both `iso` and `import`, the one named or
the one there is: the fleet's storage takes VM disks alone; where the one that takes ISO images takes no imports, the
run prints the administrator's one change, `pvesm set <storage> --content <its content>,import`, and never makes it.
Each file is named by its digest and looked for in the storage's content first, since an upload replaces a name without
a word; the image is fetched there by the host (`download_url`, held to its digest) or uploaded, the seed, `seed.py`'s
with the settings' packages, uploaded; each one put is recorded in `host.yml`'s `made` as a `volume`, by its volume ID.
The build VM is created at the template's ID in the pool (`create_from_import`), under the run's shield, and recorded in
`made` as soon as the create's task is answered: the image its disk on the fleet's storage, with `discard=on` as
`build`'s import has it, the seed its CD-ROM, the template's settings as `build` gives them, no tags, and as its notes
`ownership.build_notes`' line, so that `ownership.built` takes it by the run's job and the create's own task, as a
golden's build VM by its clone's; a create whose task cannot be followed to its end has its VM removed as below, or said
to be maybe there, never "nothing was built". It is given a build's record, started, and its own `status/current`
polled, never the cluster's listing, until it powers itself off, its guest agent asked meanwhile until it answers once:
each turn lasts `ASK` seconds until then, a failed ask's own time (about 3 s on a host) counted in it, since experiment
8's agent answered for only a few seconds before the seal's power-off, and `POLL` seconds after; a read dropped or out
of time is "not yet" within `DEADLINE`. Then at once, with the configuration's digest, its CD-ROM is made a cloud-init
drive on the fleet's storage and its first card's address set to DHCP (`Files.cloud_init_drive`, which asks
`VM.Config.CDROM` and `VM.Config.Cloudinit`), the template's record written over the build's (`ownership.build_refusal`
takes a template's record where it takes a golden's, on the same terms), and the VM converted. A build VM still running
at `DEADLINE`, or stopped with no answer from its agent, is never converted: it is removed (stopped first, as a
golden's), and the run says what to look at, the guest's cloud-init and its reach to the package mirror. Any other
failure after the create removes it too, and so does a cut: the wait reads the run's `cancelled`, the start and each
follow its `stopping`, so a first Ctrl-C acts at once, says the VM is being removed, removes it and stops the run, as
`golden.py` does; a conversion whose follow fails leaves the template and says what `compare` finds at the ID, never
that the VM was removed. `compare` then judges the template the same as its settings would build it, which is equal to
`build`'s in every judged field; the cloud-init drive and the boot order are not judged.
`tests/unit/test_aw_engine_template.py` holds it against the fake.

**The seed route: `proxmox_template_route: api`** (card E17, the add-on's, on base-next; `ssh` stays the default). The
setting is each host's, and `proxmox_template_file_storage` names the storage the files go on. `init`'s plan offers the
route's grant as a line of its own with its own yes or no, asked before the rest (`SEED_GRANT`), naming the storage,
the privileges (`privileges.py`'s `SEED_ROUTE`: `Datastore.AllocateTemplate` and `Datastore.Audit` on the storage,
`Sys.AccessNetwork` on the node, `VM.Config.CDROM`, `.HWType` and `.Network` on the pool), that a rebuild's files stay,
and what goes where: the node fetches the image into the storage, where it lies whole, and the seed is uploaded
through the host's `/var/tmp`. Each set is an exact
role of the engine's own granted on its one path, to the user and the token (`AgentWarehouseFiles`,
`AgentWarehouseFetch`, `AgentWarehouseSeed`); the access script takes it as `--files <storage>`, checked as root
against the node as `--storage` is (it lists the storage for `iso` and for `import`, and it is not the fleet's), and
`--files ''`, the line declined, makes the rest of the list without it. `ensure` on the route asks the token's own permissions on the
three paths (`GET /access/permissions`, which asks none): with the grant, a `deploy` with nobody there builds by
`build_by_api`; without it, a run refuses naming each privilege lacking with its path, nothing created, and its NEXT
STEPS line is `aw init`, run at a terminal, whose plan offers the grant: never `deploy --only template`, which builds
nothing more while an administrator's login at the terminal (card E9) is not there. Where no storage is named, the run
builds only on the one the token sees that takes both, never `proxmox_storage`, and only where the token holds the
grant there: else it says why (`_file_storage`'s reason, the disks' storage, or the grant lacking, which init offers
on a named storage alone), and names the setting to set, then `aw init`. Where init's script refuses the named storage
(not on the node, or without `iso` or `import`), init names the setting and offers the rest of its plan without the
line. A template that differs under `proxmox_template_rebuild:
true` is removed first, through 16.5's `replaced` road, and built again at the same ID. What refuses the build with no
put refuses first, the old template kept: the guest agent left out of the packages, a storage that takes no `iso` or
no `import`, an image's digest unread; these are checked before every build on the route. Then, inside the host's
template section held exclusively, `compare` judges again, and the template is removed held to the UUID judged there;
the section is let go before `build_by_api` takes it. Every refusal of `build_by_api`'s after that is `Failed`, as
`build`'s are: a put or a build that fails after the removal leaves no template, and the next run builds it. A rebuild leaves the
earlier image and seed on the storage, since the token may not delete a file there (`Datastore.Allocate` reaches every
file of the storage): after the build the run says each `aw-image-` or `aw-seed-` volume the storage held before that
the new template was not built from, for an administrator's `pvesm free`. A build VM a cut run left at the ID is
`build_by_api`'s own to remove (card E16); one its removal could not remove is the judgement's `cut`, which the route
refuses with `qm destroy`, or the SSH route, as the way on (card L18g).

**A computer's key put on VMs: `init --rekey`, `rekey.py`** (card D16, the add-on's, on base-next). On a computer that
holds the fleet's folder but no key its VMs take, a replacement computer above all, `aw init --rekey <names>` adds this
computer's public key (`~/.ssh/id_ed25519.pub`, `vm_ssh_public_keys`' default) to each named VM's cloud-init keys in
Proxmox, `sshkeys`, and has Proxmox restart each that runs; one that is stopped takes it at its next start. It is
`dispatch.py`'s `BY_OPTION` handler of `--rekey`, which init.8 lets stand beside `--host` alone; an agent's tool never
takes it (`REKEY_REFUSED`). A name `machines.yml` lists refuses the run by name before anything else, as a destroy's does
(`fleet.listed_refusal`): Proxmox never starts such a machine, so its key is the person's to put there by their own
means. With no key at that path, or none at a terminal, nothing is read.
Then, as `init`'s run, under the fleet's lock held exclusively (C7's `fleet`), each VM is read as a change reads it
(`fleet.requested`, which owns it) with its configuration's keys, decoded from Proxmox's percent-encoding and each line
read as sshd reads one (`guest/keys.py`'s `parsed`), so no key is written twice. A VM whose keys hold this one already
is neither written nor restarted, but for one that runs whose cloud-init drive does not hold it yet (Proxmox's
`GET .../cloudinit`, each value beside its pending one, under `VM.Audit`): after a restart that failed or was stopped,
or a write whose answer never came, it is restarted with no write, so a run again finishes. That read is the fake's,
in the shape Proxmox documents; no real host has answered it yet. The plan, under a `CONFIRM KEY` block, names the key
by its fingerprint and says for each VM whether it runs and is restarted, which ends whatever runs there, Claude Code's
work among it, or is stopped; each other key the VM's list holds, by fingerprint, which each start puts back too, with
the lost-computer guide's section 6 that takes one out; that each start that takes the key is a new cloud-init
instance, which runs cloud-init's user, password and package steps again; that a VM whose first deploy finished keeps
its SSH host keys, by the drop-in layer 1 writes
([§16.10](10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)), and one that never finished it may
come back with new ones; and that the password is put back to Proxmox's own. The VMs' names are then typed, held by `confirm.names`; anything else, or nothing, changes nothing and ends the run declined.
Each VM in turn: its keys written with the digest of the read it was owned on (`write_config`, sent once), a digest
Proxmox finds stale (its 500 `checksum mismatch`, `DigestMismatch`) refusing that VM alone, said with the line that
reads it anew, and the run going on to the next, a write whose answer never came said as unknown; then a VM that runs
restarted (`reboot`, given the run's stop as `start` is, and followed with it), since only a start by Proxmox makes the
cloud-init drive that carries the key, never a reboot from inside. Where the host's `vm_automation_user` is set, the
key reaches that account alone, and the run's last line gives `aw deploy <names> --only configure`. Experiment
43 measured the road on a real host: the key logged in 17 s after a restart and 13 s after a start, the host keys kept.
The guest agent's road with no restart is not built: it needs `VM.GuestAgent.FileRead` and `FileWrite`, which are root
on every VM, so the change token is given neither. It exits 0 where every VM took the key, 2 where one did not, 1 for a
refusal or a decline. `tests/unit/test_aw_rekey.py` holds it against the fake Proxmox.

**An administrator's API login: `init --api-login`, `init_api.py`** (card E9, the add-on's, on base-next). At a
terminal, `aw init --api-login` makes E1's list through Proxmox's API in place of the offer's script over root SSH: in
`_the_host`, where the offer would run, `init_api.offer` asks the administrator, `user@realm` (`root@pam`, or a user of
another realm) or an administrator's token `user@realm!name` (privilege separation off, so that it may make another
user's token), then its password, and the one-time code where the realm asks one (`tfa-challenge` with
`password=totp:<code>` and `new-format=1`, B14's `pve/access.py`), or the token's secret, each hidden and held as a
`Secret` for the run alone. The login goes over the certificate the run pinned; the client, with its ticket and CSRF
value, is closed at the offer's end and never written, logged or put in an event. It reads what is there (the pool by
its name, absent only where Proxmox says `pool '<name>' does not exist`, never for another refusal; every role, user,
token and ACL entry of a user or a token) into an `access.Found`, and asks `Set it up now?` over `access.plan`'s
steps, each shown as the call it sends; on `y` alone it sends them in the plan's order, each object checked before it
is made. The token is recorded in `host.yml`'s `made` before it is asked for, and its secret sealed in the vault the
moment it is answered (`_keep`); where the vault cannot take it, the token is deleted again and taken out of `made`,
and a token a run ended before its secret was sealed is found there by the next run, recorded and held nowhere, and
deleted and made again. Either deletion takes each grant naming the token away first, each sent as its own call and
said among the calls sent (`outside.token_deleted`), and the stale token's question shows them: Proxmox's token delete
leaves a token's grants in `user.cfg`.
A ticket lasts two hours: one older than `RENEW_AFTER` at the `y` is renewed, the ticket sent
as the password, and one Proxmox no longer takes stops the run with nothing made. A refused login is one sentence, and
nothing is made or written. With nobody there `--api-login` is refused, and init.9 refuses it beside `--no-prompt`,
`--print-commands`, `--check` and `--machines`; an agent's tool never takes it (`API_LOGIN_REFUSED`).
`proxmox_template_custom`'s lookup stays the script's: the API road makes nothing then, and says so; and a pool or a
token that is not this fleet's is refused with nothing made, card E8's take-over staying the script's.
`tests/unit/test_aw_engine_init_api.py` holds it against the fake Proxmox, whose ticket lasts two hours and is set
shorter by `PUT /api2/json/fake/ticket-lifetime`.

**The fleet as the engine reads it: `fleet.py`.** A host is opened by `fleet/opened.py`'s `connect(home, reached)`
(16.9), which `status` opens one by too; `fleet.py` gives it, its `Host` and its `Refused` as its own. A `Target` is a
machine a run reads: its kind (`vm`), name, identity (`agent-warehouse-<its SMBIOS UUID>`), host, node, VMID, the
account a run logs in as, its address, its record, whether it runs, and the digest of the configuration it was read
from; or a machine `machines.yml` lists (16.9), of kind `machine` (`MACHINE`, card J3), which `listed` alone makes from
the file: its identity `agent-warehouse-machine-<its name>` (16.6), its host the word `machines` (`LISTED`), under which
its own options are kept (16.9) and its lock is named, `machine-machines@<its name>` (16.8; `Target.lock`: deploy takes
it for each listed machine it names, card J7, never the host's), its own account, address and port, and no `Member`, so that `refusal` says it is never the fleet's and `owned` refuses it. `requested` asks no Proxmox for a request whose every name
is listed, refuses a listed machine that carries a VM's name (as its alias records it, or as the pool lists it where the
pool is read for the request's other names), gives a changing read its listed machines, which the workflow holds to
what its run decided at its start (`adoption.kept`, card J7), and reads none in a run with no names. Before anything else of its run, its lock and its host, deploy, destroy, code and login
ask `listed_refusal` (deploy and destroy again of the default VM's name, `vm_default_name`, by `chosen_refusal`), which refuses by name what only a VM takes: `--cores`, `--memory`, `--disk` and `--start`,
`--repos` (with the `repos:` line `machines.yml` takes), `--push`, kept in a VM's record in Proxmox, `--host` beside a
listed machine, a destroy of one, a deploy of one that configures nothing (`--only provision`; `--only ssh-config`
writes its alias, card J12, and `--check` is an adoption's dry run, card J8a), any other verb's run of one, and a
deploy that names nothing in a fleet with no Proxmox host, naming the machines listed; and `chosen_refusal` refuses a
default name that is a listed machine's, which deploy reaches only by its name typed. So deploy alone reaches a listed
machine (J7). `tests/unit/test_aw_machine_targets.py` holds it, with a Proxmox that
refuses every request. What is the fleet's is its pool's members with a valid record, never a label, by `pve/ownership.py`'s one rule
(16.5), which `status` judges by too. Each target a read makes carries the `Member` that module's `Member.read` made of
its configuration as the client read it, with the other members of the pool that carry its UUID (`Target.member`; the
one call of `Member.read` in `lib/`), which no constructor takes and `dataclasses.replace` leaves none of;
`refusal(target)` asks the rule of it, and `owned(target, job=, clone=)` raises it or returns the `Owned` only
that module makes, the identity and the digest the decision was made on. A target made by hand, or changed after its
read, a record given to it above all, is a `TypeError` to both: what is judged is what was read, never a target's
fields. A changing read gives each target its `Owned` (`Target.owned`); `members` and a read that changes nothing give
targets for reading alone. No write takes a `Target`: the client's writes of a VM and `record.py`'s take an `Owned`, so
every target a change is made on passes `owned`, and the client holds the VM at that VMID to the read again (16.5), so
that no write reaches a VM that took the VMID since (`failure-modes.md`'s racy VMIDs), and before a deletion, which
Proxmox takes with no digest, to the read's digest too; `destroy` owns a VM again from a read made after its stop,
which may apply pending changes. It refuses a member with no record of this engine's, whatever tags it carries; a record
that names another VM's UUID, or is a template's, a golden's or a build's on a VM that is no template (a copy: a clone
sent without a description carries its source's notes); a VM's record that names no stage; a record still in its
clone's first form, but to the run that cloned it, by its own job, which the record names, and its own clone's task,
whose VMID is the member's (`job`, `clone`: never read from the record judged, whose job anyone may read), which writes
the rest; a member whose configuration or record cannot be read, one the token holds `NoAccess` on among them; two
members with one UUID, both; and a template.

- `requested(host, names, create=..., change=...)` holds each name before Proxmox is asked anything: the pattern of a
  VM's name, no host's name of the fleet's nor `localhost`, with the aliases on no name `ssh` would take for another
  host, and for a deploy that would create no name another host's alias records and none Proxmox takes for no VM (the
  client's `VM_NAME`). A deploy that would create is a changing run: asked without `change`, it is refused. A changing
  run then reads the pool's mark by `mark.py`'s rule before anything else. Named, each is the one member of its name: a
  name two members carry is refused, one none carries but a member's differs from only in case is refused naming that
  member (`fleet.CASED`, card L37: host names, SSH aliases and tailnet names ignore case, so it would collide there),
  two names given that name one VM are refused (`fleet.TWICE`; a name's identity is `patterns.named_vm`, lower case
  with `_` as `-`: `tests/unit/test_control_name_identity.py`'s properties hold it, against the wiki's rule written
  apart, at these names, the machine locks, the approvals' list and an approval's arguments, destroy's held names, the
  New VM form's check, the controller's runs listing's `machine` filter, and destroy's typed names, which compare `_`
  as `-` and keep case at the command line, the controller's page and its job alike; they hold neither of the agents' caps of VMs),
  one none carries otherwise is `Missing`, or for a deploy that would create, a name to create; with none, a creating deploy asks for the default VM and every other run for every member, a member named
  after a host, one whose name another carries and, changing, one it may not change each left out and said, and given
  with the line that says it (`Requested.left`). A deploy that would create refuses a VM of a new name outside the pool
  wherever the token may read `/vms` (`VM.Audit`), with its sentence, a clone in flight there said as one, and says
  where it may not. An entry the listing gives with no
  name, as it lists a guest its node has not reported yet, a clone in flight above all, is read by its own
  configuration first: one of a new name is refused as above, a clone in flight that names no VM yet is refused as one
  that may be of the name, and one that cannot be read (a node that is down) is said and passed; but a clone in flight
  at a VMID that a run of this computer's, no longer running, recorded for a name to create is the run's to wait for,
  below, never refused, and its description, Proxmox's placeholder (`qmclone temporary file`) for a moment, never read
  as a record. And it asks each other host whether the name is a VM of its pool, refusing one found there with its
  sentence, which names the line that deploys it on that host, and saying and passing a host that does not answer, or
  whose files say no client that can be made. Where it asks the machines' addresses, it ends by filing here the
  fleet's host keys of those this computer has none for (`fleet_keys.taken`,
  [§16.6](6-ssh.md#166-ssh--the-runner-over-openssh)).
- Whether a VM runs is read from its own endpoint, never a listing's status, the cluster's or a pool's, which lags a
  run's own change; where that read is refused or fails, it reads as not running, said (`Target.state_unread`, which
  `login`, `code` and configure say in place of "stopped", failing that VM, and `Target.runs_unread` gives with why a
  member's configuration was not read). Its
  address is its guest agent's alone, on its own network card, through `pve/agent.py`'s
  `address`, and held against every other running member the fleet owns, whether the read asked for it or not: one that
  reports the same is left without one, both said, so that a VM asked alone is never given its sibling's address; a
  token refused the agent's call ends the read at once.
- `members(host)` gives every VM of the pool as a target for reading, `address(host, target)` one VM's address, asked
  once and held against the others' as a read holds it (`Shared` where another reports it too: whatever answers there
  would be taken for the VM, its host key filed under its identity at its first use), and `count_made_by_agent(host)`
  how many of the fleet's own an agent's run made.

`tests/unit/test_aw_fleet.py` holds it on a whole fleet folder against the fake Proxmox under enforcement, with
the guest addresses' cases of `tests/unit/test_aw_pve_agent.py`: a VM's tags deciding nothing, the listing's status
never read for what a run just changed (the fake lags a pool's listing as it lags the cluster's), and scans that
`requested` returns a target for a change through `owned`, that nothing here holds a record to its VM and nothing but
`ownership.py`'s `refusal` (and `build_refusal`) reads the UUID a record names; and that every writer refuses a target,
a deletion of a VM changed since its read is refused and the VM stays, a VM asked alone or just started that reports a
sibling's address is not given it, a target given a record after its read and a `Member` made by hand are never
owned, and a first form is owned by the run that cloned it alone, never by the job its record names.

**A listed machine's one decision: `adoption.py`** (card J6). Every changing workflow asks `decide(fleet, read, asked,
machine=, named=)` of a listed machine before its first change there: `fleet` this fleet's ID (`fleet.json`'s), `read`
what `guest/marker.py`'s `read` gave (`Absent`, `Fields` or `Unreadable`; a machine `NotReached` is named and skipped
first, as any machine that does not answer, and is a `TypeError` here), and `asked` how the run was: `typed` (the
machine's name typed at a terminal), `yes` (a `y` typed there to a first adoption's question), `adopt` (`--adopt` on a
named run), `plain` (unattended, a run with no names, or Enter at a terminal) or `agent` (an agent's tool). A name or a
`y` counts only at a terminal, which `runs/ask.py` asks at alone, so one piped in is `plain`. The marker is in one of
five states (`State`), and the rule is one table, of one party, a computer whose fleet names no control VM:

| The marker | `typed` | `yes` | `adopt` | `plain` | `agent` |
|---|---|---|---|---|---|
| Absent (question `y`) | adopt | adopt | adopt | refused named; left out with no names | refused; left out with no names |
| This fleet's, `controller=none` (none) | change | change | change | change | change |
| Another fleet's, `controller=none` (the name) | take | refused | take | refused | refused |
| Any `controller=` but `none` (the name) | take | refused | refused | refused | refused |
| Unreadable (the name) | take | refused | refused | refused | refused |

A take is an adoption of a machine another fleet's marker held, and `adopt` covers another fleet's with no control VM
(the owner's decision of 2026-11-19, which lets two scripts take a machine from each other); it never covers an
unreadable marker, nor one that names a control VM; only a marker whose content did not parse is said to be one a newer
release may have written. A directory at the marker's name, or a file where its folder goes, which the marker's write
refuses, is refused whatever was asked, its question `refused`, and named for removal by hand, then a run at a terminal
answered `y` (card J7, from review 373). The `Decision` is one frozen value: the state, the outcome, the question a terminal asks (`none`,
`y`, `name`, `refused`), the sentence (none for a change) and the exit status the machine gives its run; it holds no
record, and nothing read from a machine is written into `fleet.json` or decides another machine. A sentence says the
fleet's ID in full, the marker's values only as `Fields` holds them (IDs that matched `fleet_id`), an unreadable
marker's reason from the reader's fixed words, never a byte of the marker; each refusal ends in its way out, a command
the printer writes (`aw deploy <machine>`) to run at a terminal and the answer to give there. `status_line` is what
`init --check`, a take's question and `release` say of a marker that is not this fleet's: the refusal's sentence up to
that way out. Which state a marker is in is `guest/marker.py`'s `state`, which `state_of` returns as a `State` once it
has held the read to its patterns, and which `aw status`, loading no workflow, reads for its own line of each (16.3,
card J21). `run_exit` gives a run's
status, `EXITS`' `failed` (2) where a machine failed (`failed=`: not reached, or its change failed after its
decision); else `machine_refused` (3)
where its marker refused one; else `left_out` (4) where a run with no names left one with no marker out; else `done`.
Every machine is decided alone, and a refusal changes nothing on that machine while the run goes on to the others.
`tests/unit/test_aw_adoption.py` holds the table cell by cell, every class of marker by every way of asking, 20,000
fuzzed markers, the mutants, and two scans that resolve every name a function reads through its module's imports and
count a callable handed to `asyncio.to_thread` or `self.call` as called. A workflow of `engine/` that holds a listed
machine's target past `fleet.listed_refusal` (and, since J7 lifted `fleet.requested`'s refusal of a changing read of a
listed machine, a changing read's targets), or writes or removes a marker, calls `decide` before its first change, or
`kept`, which decides: a target handed on directly, by a walrus (inside the refusal too), through a name, or kept on an attribute of
the object a method is then called on. The decision is a call of `decide` in that function, or of a function the scan
resolves that decides before it changes what it is handed. No function that reaches a marker's read, the reader's
answer or a decision, itself or through a helper, reaches a write of `fleet.json` through what it calls after that (or
in the same loop), in any module, and no module that imports `guest/marker.py` or `adoption.py` writes it. Neither scan
follows a `getattr` by a literal name, a module-level alias, a callable kept on an object, or a method of another object
or of a base class; the second does not see a write of `fleet.json` that goes around `fleet/record.py`, and the first
counts a decision where it is named, so one in a lambda, a default or a comprehension's element counts though it has
not run. A workflow keeps to the roads they follow, or widens a scan in the same change.

**The decision for every party: `adoption.py`'s `decide_party`** (card J6a, the add-on's). `party_of(record, own=)`
gives the kind of party from `fleet.json`'s record (16.9): a computer where it names no controller, a client of the
controller it names, or that controller itself where `own`, the controller's own ID where the program runs as one, is
it; a record of any other shape, a controller's that names none or another among them, is a `Fault` of the party's own
files, which no machine's marker makes. `Party` also carries the record's hand-over under way (card J15): the
controller it goes to (`handing_over`) and the machines still to hand over (`to_hand_over`), at a computer or at a
client of that controller. `decide_party(party, read, asked, machine=, named=)` calls `decide` unchanged for a
computer, so a computer whose record names no controller gets J6's answers cell for cell, a machine still on its list
changed while its record says none, but a marker of this fleet that names the controller it is handing the fleet to,
which is refused whatever was asked, its question `refused` and its way out `control` run again, never the typed name,
which would undo that machine's hand-over (J15's row). At a client, a machine still on its list whose marker says
`none` is refused (the run is the controller's, which refuses it as `names-none`) with `control` run again as its way
out, and its typed name is the hand-over of that one machine, as any adopt at a client. A computer that never learnt
of the controller still changes a machine the hand-over did not reach: nothing it holds can know (point 10). `Party`
carries the record's retire under way too (card J16): the controller it retires (`retiring`) and the machines still to
finish (`to_finish`). A machine a computer's retire has still to finish (`finishing`: on its list, its marker this
fleet's naming that controller) is taken by its typed name alone, an adopt whose sentence says the retired controller's
key lines go with it and the retire run again closes it; a `y`, `--adopt`, a plain run and an agent's tool refuse it
with both values, its question the typed name, and its way out the retire run again (`RETIRE`, through the printer as
`CONTROL` is) or the typed name (point 18); every other cell is J6's, a machine on the list whose marker already says
`none` changed and one off it that names the retired controller the stale computer's typed name.
A marker's row for a party is its `Relation`, experiment M-3's
(`names-controller`, `names-none`, `names-other`, `other-fleet-controller` and the rest); a client's outcome is a
computer's rule (`COVERS`), a stale party's way out of a marker that names a controller its record does not is the
machine's typed name, and the controller adopts nothing: every cell but an exact match is refused there, its question
`refused`, naming the adoption at a computer enrolled there, since no command of the controller's writes a marker
(N-23 section 13, point 11). The `PartyDecision` adds who carries the answer out, by the kind of party alone (`actor`:
`self` for a computer, the controller's ID for a client and the controller; a client changes nothing itself, and its
adopt is the hand-over of that one machine (cards L20b and L44b), never a rewrite of the marker alone), and the token of
the read it was made on (`token_of`: `absent`, `sha256:<digest>` of the bytes read, for a marker's fields and for
`Unreadable(content)` alike, or `unreadable:<reason>` where no byte was read), which L20's compare-and-write sends, so
that a marker changed after its question never matches it; `any` only for a typed name's adoption after
`Unreadable(permission)` or `Unreadable(not-root-only)`, which root sees otherwise. A way out that runs `control` again
names it through the printer (`CONTROL`, a `Line`), which writes it once the add-on adds control's row to the verbs'
table: until then such a sentence is `Unwritten`. `party_of` refuses a record of a format it does not know (`FORMATS`)
or one below `CONTROLLED` that names a controller. Card L18j, the first to write a controller's record, raised
`FORMAT` to 2 (`CONTROLLED`) and routes every decision of a listed machine (`deploy`'s `adopting` and `--check`,
`kept`, `login`) through `party_of` and `decide_party`, never J6's `decide`, which reads a client's record as a
computer's (a tripwire test fails otherwise); the sentences of a computer's cells are J6's own. `tests/unit/test_aw_adoption_parties.py` holds M-3's 26 rows by five ways of asking
with the corrections of N-23 section 13, every cell's outcome, actor, question, token and sentence, the exhaustive
checks over the three kinds of party, 20,000 fuzzed markers and the mutants; J6's two scans count `decide_party` as a
decision and as a reader of a marker's read.

**A machine adopted by its first named deploy: `deploy.py`'s `adopting`** (card J7). A deploy that names listed machines
decides each before anything changes on any: `walk` asks `adopting`, which reads the machines from `machines.yml`
(`requested(..., change=False)`), settles the run's route once (`vms=False` where every name is listed), and reads each
marker by J5's helper as the machine's own account; a machine not reached is named and skipped, and counts as failed.
At a terminal (the chain alone: `--only configure` never asks, so it adopts only by `--adopt`), a machine with no marker
is asked the question, which lists what its configure changes under its profile by the settings in force
(`configure.changes`: J2's list, and each switch of the profile that the settings kept for the machine or the run's
`--set` turn another way, read from the variables its play is made from) and takes Enter as no; a `y` (or `yes`) is
`yes`, anything else `plain`. A machine whose marker only the typed name takes (another fleet's, one that names a
control VM, this fleet's included, or one that cannot be read) is asked `Type <name> to take it, or press Enter to
leave it` (card J9, `_typed`), under what its marker says, what taking it takes it from (a machine is in one fleet at a
time) and the same list of changes: its name alone is `typed`, a `y` is `yes`, which takes nothing, and anything else is
as the run was asked; an agent's run is never asked, and a directory or a file in the marker's way asks nothing. The
name typed, spaces and tabs alone trimmed around it, or J7's `y`, takes the machine only where a read of its marker
again at the answer gives the token the question was asked on (J6a's `adoption.token_of`: the same bytes, or the same
reason where none were read; reviews 381 and 382); otherwise its line says the marker changed while the question was
asked, and the machine is decided again on the new read as the run was asked, with no second question. With no terminal
only `--adopt` adopts or takes, and an agent's run is `agent`. A refusal's sentence is said for its machine with its
line; a yes, `--adopt` or a take writes the marker `render` makes, the machine's name, the date it is adopted on, this
fleet's ID and `controller=none`, by J5's write under sudo with the VMs' password, and only once that write succeeded is
its sentence said, naming what it takes the machine from (the other fleet's ID, the control VM's, or the reader's
reason) and by what (its name typed, or `--adopt`); a write that fails is named, the machine said not taken and never
said adopted (card J21), and skipped. A machine's first configure
in this fleet is whole (card J7d, review 526): an adoption or a take beside `--tags` naming fewer than the six parts,
which only `--adopt` can be since `--tags` makes the run a configure that asks nothing, is refused (3) before its
write, naming `aw deploy <name> --adopt` and saying that the line leaves out the run's `--set` values
(`claims.given_again`, review 528), so no marker is written by a run that leaves out a part of its first configure; a
machine whose marker names this fleet runs the parts `--tags` names, as a VM does, once its marker says a whole
configure of it succeeded (card J7e). A machine whose marker names a control VM, or cannot be read, is refused before
that, as `--adopt` refuses it anywhere. `--check` beside `--tags` lists, in the question it says a terminal would ask,
what the whole configure changes, the only one that adopts. The marker is written first, so that a write refused
changes nothing, and the run's whole configure can still fail after it (layer 1, a part, the template step of a run
that names a VM too, or the run stopped between the write and the configure): `Configuring._finished`, once a
configure ran every part, unless the run's start read this fleet's own finished marker (a take of a machine another
fleet finished is no such read: its start read is that fleet's marker), reads the marker again and, where it is this
fleet's and unfinished (`marker.unfinished`: this fleet's, `controller=none`, no `configured=` line) and `decide`
still changes it, writes it again with `configured=<day>`, as a VM's record takes `finished` only from a configure
that ran all six parts; a read that fails there (`UNREAD`) or a write (`UNMARKED`) fails the machine, naming
`aw deploy <name>`. `--check` beside such `--tags` says the run would be refused (`CHECK_UNFINISHED`). A marker of this fleet without that line is an
unfinished adoption, whoever wrote it (a run before the line existed included: there is no migration), and `--tags`
beside it is refused (3) as beside an adoption (`UNFINISHED`, naming `aw deploy <name>`, which configures it whole,
through `claims.given_again` too), so no road runs part of a configure on a machine whose first whole configure has
not succeeded; status says it (16.3). A machine the start stops
(refused, not reached, or its write failed) has its end, failed, so that the run's summary counts it. What was decided
(`Decided`: the fleet, each marker as read, how each was asked) goes with the run, and every later changing read keeps
only what it changes or adopts (`adoption.kept`, which keeps every VM): the decision is made once, at the start, so a
take by another fleet while the run configures does not stop it, and two fleets that write one machine's marker between
one's last read of the marker (at the start, or again at an answer) and its write leave the last write.
For a listed machine the template and the provision say it has nothing to create, and its configure is G4's and G9's
under its profile, as its own account, with its own settings (`machines/<name>` among them) and the VMs' password for
sudo: no record, no claim, no Proxmox (`Configuring._machine`), Tailscale last, the store's key never handed to it
(16.10), its lines naming no host (`configure.flag_of`; its late Tailscale line the web login's); its sign-ins follow as
a VM's do (card J10, below). Its alias is written last, as a VM's is (card J12; "The aliases", below), and `aw code`
opens it ("One VM's window", below). `--adopt` (deploy.16) is taken
only beside names, in a deploy that configures (`deploy.13` refuses it beside `--check`), and an agent's tool refuses
it. The run's status is the chain's, or where that is done, `run_exit` of the machines' decisions, a refused machine 3
though the rest went on.
`tests/unit/test_aw_adopt.py` holds it on F30's stand-in machine, listed: from a shell, a question stopped and killed
ends 143 with its lock free, Enter refuses, `y` adopts and configures in one command, and for another fleet's machine
the same stop, Enter and a `y` leave it, its name piped asks nothing, and its name typed takes and configures it; with no
terminal a piped `y` is none, `--adopt` adopts and its marker says it finished, a second deploy asks nothing and writes
nothing, `--adopt` beside `--tags` is refused and an adopted machine's `--tags` runs that part alone; an adoption whose
layer 1 fails stays marked and unfinished, `--tags` refused on it naming `aw deploy pi`, which finishes it; and in its
process `--adopt` beside `--tags` on no marker, another fleet's and this fleet's, with five parts and with six, an
unfinished marker refused, and `--check` beside it (an unfinished one's saying the refusal), a run whose template step
fails and one stopped after the marker's write each leaving it unfinished, `_finished`'s six-parts guard, its failed
read and write, and a take of a marker another fleet finished ending finished here (as the typed take and a second
`--adopt` through the program do), `--adopt`'s four markers, two fleets taking one machine in turn, each answer to the
typed name's question and a marker changed while
either question waits, an agent's run and `--adopt`
refused what only the name takes, and a second account's fleet told that taking the machine takes it from the first.

**A take's offer of another controller's key lines** (card J13a). Where the marker the typed name took named a
controller (another fleet's, or this fleet's that its record does not know), `deploy.py`'s `_strangers` lists, once the
marker is written, the account's key lines (J17's `keylines.list`) and chooses the keys of those in the product's form
whose controller this fleet's record does not name (`adoption.strangers`), never this computer's key, one
`vm_ssh_public_keys` lists or one of a controller the record names (`keys.refusal`'s rule, review 530's M1). Since a
removal goes by key alone, it lists every line of those keys, in any form and file, each by its file, line,
fingerprint and the two IDs its comment names (or how it is not the product's form), and asks to take them out,
default no. A `y` takes them out of every file `sshd` reads for the account (`keylines.remove`, by those fingerprints
with the name typed, through the listing's files), each file's count said; anything else keeps them, said with the
login with `sudo` that controller keeps and `--remove-key`'s line. A listing that fails is said the same way; neither
fails the run, whose take stands.
`tests/unit/test_aw_controller_lines.py` holds it, with the release's own lines. Before that offer, on every take by
typed name, `_retired` (card J16) takes out unasked the lines of each controller the record keeps as retired that the
marker named (a machine its retire had still to finish among them), or whose retire lists the machine whatever its
marker now holds (experiment M-5's case 1c: its root wrote another fleet's there): the record's own keys alone, never
an active controller's, by J17's `keylines.remove` from every file `sshd` reads for the account, each file's count
said, and a line left (a file it refuses, no answer) said with `--remove-key`'s line and counted as the run's failure.
Taking the machine off the retire's list is the retire run again's (16.9), which `FINISHED` says to run. `adopting`
decides through `decide_party` (card L18j), which gives a retiring machine J16's sentences. `tests/unit/test_aw_retiring.py` holds it, with the release's refusal.

**A machine's first use, before the yes: `deploy.py`'s `_first`** (card J8, from X23). The fleet's vault gives first
each key it keeps of a machine this computer files none of (`fleet_keys.taken`). A machine whose identity still has no
key filed here is dialled only at a terminal a person holds, and never by an agent's run: with nobody to see its
fingerprint, the run files none, sends it nothing and names it, failed, with the deploy at a terminal that files it;
`--adopt` with no terminal is refused the same way, since a key nobody saw is never filed (a `--host-key` option would
be a second way to say the same yes). At a terminal its first connection is the run's first use of it
(`route.first_use`: `accept-new` under the identity into a scratch file of the run's directory, 16.6): the marker is
read over it, and `hostkeys.taken` reads the key that answered. A read that fails files nothing, since no question
showed the key (the helper's floor, PAM). Before any question or marker write, layer 1's base check is read over the
same connection (`marker.base`, 16.10) and a machine configure could never run on is refused, worded for a machine.
Each question then shows the key's type and SHA256 fingerprint and, read only, what the person's own `known_hosts`
holds for the address (`_own`, the one read of those files a machine's run makes, never a write): the same key, or
another of that type with its fingerprints. J7's `y` and
J9's typed name file it (`hostkeys.file`, under the identity in the product's file, then `fleet_keys.keep`) before the
marker is read again over the strict connection; a machine whose marker already says this fleet (a second computer's),
or one `--adopt` takes, is asked for the key alone (`KEY_ONLY`), and a no there files nothing and leaves it, failed.
Enter files nothing, and the scratch file goes with the run's directory. **A listed machine that answers with another
key than the one kept** (`_rekeyed`), here or in the vault, is installed again more often than not, and keeps its name,
so its identity: at a terminal a person holds, `--adopt` there too, a first use of its own (`_first`, again) takes the
key it answers with, and a question shows the key kept and the new one, beside the person's own file, saying that an
installing again or something else answering at its address does this; a `y` puts the new key in place of the old in the
product's file (`hostkeys.replace`) and in the vault (`fleet_keys.replace`), and the run goes on strict. A no and Enter
keep the old key in both and end the machine with `REKEY_LEFT`'s line. No terminal, `--adopt` with no terminal and an
agent's run keep it too, and end the machine with one line, `hostkeys.met`'s sentence, never ssh's banner, naming the
deploy at a terminal that asks (`configure.rekey_way`, which the configure step's reach names as well), saying that a
shared connection made before the key changed hides the change until it ends. It is `init`'s rule for a certificate
([§4.13](../lifecycle.md#413-aw-init---check-and-the-apis-certificate)): replaced only on a yes that shows both. A
second computer then takes the new key from the vault, asked nothing. `tests/unit/test_aw_adopt.py` holds it in its
process at a terminal (each question's fingerprint, the person's own file's three comparisons, the key-only question's
yes and no, `--adopt`'s among them, a failed read and a refused base filing nothing, a changed key's yes and each
refusal) and with no terminal, and through a shell, each question showing the fingerprint and the `y` alone filing the
key, and the key-only question and a changed key's stopped and killed.

**The route to the machines: `routes.py`.** A run settles how it reaches its host's machines once, and every
connection it makes holds to that: `settle(run, host)` is `route.py`'s rule, called through
`ssh/connections.py` (16.6). The setting `vm_ssh_route` is this computer's own for the run's host, read from
`client.yml`'s map `hosts` under the host's name and never another host's; `direct` and `host` say what they say, and
`auto` is `host` where every address `ssh` dials for the host is a tailnet one - the host as its own `ssh -G` resolves
it, a `HostName` of the person's among it, then that name's addresses here - worked out at each run and never kept. The
hop is the Proxmox host as `ssh` reaches it, its own `Target` made by `host_target`, which root SSH's read of the host's
certificates takes too: `host.yml`'s address, `ssh_user` (or `jump`, another account there) and `ssh_port`, this
computer's `ssh_identity_file` and `ssh_executable` for it. Where the route goes through the host and `vm_ssh_options`
for every machine names no jump, the hop's login is made there, before anything else of the run, but where its caller
says the run reaches listed machines alone (`settle(run, host, vms=False)`, which deploy passes where it names listed
machines alone, card J7, and J12's runs are to), which never take the hop; otherwise the first
machine that takes the hop makes it, and a run where none does makes none. A route that cannot be settled - an `ssh -G`
under `auto` that gave no answer or exited with an error (a line of the person's configuration it refuses for the host,
said in `ssh`'s own words), the route through the host from a home too long for its socket - and a hop whose login fails
stop the run (`Unusable`, a `Refused`) with the sentence that names `vm_ssh_route`, and nothing dials a machine: there
is no fallback either way.

`Route.targets(machines)` is the one function that makes a machine's SSH arguments: a `runner.Target` of its identity,
its one address, the account a run logs in as and its port (a listed machine's own), `ssh_executable`, and the person's
`vm_ssh_options` for it (the run's; else `client.yml`'s for that machine, a listed one's by `machines/<its name>` and
no other; else, for a VM, `client.yml`'s for every VM); where the route goes through the host and the machine
brings no jump of its own - a `ProxyJump`, a `-J` or a `ProxyCommand` other than `none` among those options, or in what
`ssh -G` resolves for its address from the person's own `~/.ssh/config` - the hop's `ProxyCommand` to its own address,
after the product's options, which `ssh` keeps since they come first (`target_for`), which marks each `Target` with the
route it was given (`routed_as`: `direct`, `hop` or `own`) and with what it decided that from (`routed_from`: its
address, account, port, `ssh` program and options, and the hop it gave). The runner makes no command line of a
machine's `Target` unmarked, nor of one marked through the hop that no longer has it, nor of one whose fields of
`routed_from` changed since, by a `dataclasses.replace` or any other way: a `Target` made anywhere but here, or changed
after `targets` but in a first use's known-hosts file (`connections.first_use`), dials nothing, and a step that needs
another takes it again from `targets`. `routes.controller_target` is the second maker, for a job at a controller
(`control/job/reach.py`, [§16.11](11-control.md)): the machine's key checked strictly under its identity in the
job's own known-hosts file, the route the job settled given to `target_for`, which marks it as it marks these. Only
a Proxmox VM takes the hop. Before anything connects, each machine's own `ssh` is asked with its whole line and no
configuration file which proxy it takes, and any other than the route's is refused (`held`): every machine first, then
the hop's login, then the forward. Where any takes the hop, its login is made, once a run (one that fails is kept as the run's stop, as a forward's
verdict is: a hop that cannot be used stops the run, and every later VM of it fails, a VM given a jump of its own
included, as the login at the run's start and a forward's verdict stop it), then one forward of its own
to the first of them by name (`Connections.forward`): a host that refuses to forward there, or an `ssh` that cannot use
it as a hop, stops the run, its sentence naming the account `host.yml`'s `jump` gives, and every later `targets` of the
run raises it again, as does one that waited on that forward, so a step that caught it for one machine, or reaches its
machines at once, hands out no hop through that host; a forward cut before
its verdict is made again; a machine that says nothing to the forward, or a login for it that does not finish, is said
once and stops nothing, the machine failing alone when it is first reached. `Route.ready()` makes sure of the shared
connection again wherever its login was made, before a step that reaches many machines at once and after a wait on a
person, and fails no machine: a hop that is gone shows as each machine not answering. The run says once, as its
report, how the machines
are reached through the host (with `aw status`, the printer's), each machine reached by a jump of its own, and each of
the connections' notes. `Route.proxy_jump` is the hop as an alias's `ProxyJump` names it, only once its login was made,
so an alias gains it only through a hop that was checked. Every `ssh` for the hop itself is `route.py`'s, under its hard
limits; never `-O exit`.

One `ssh` to a VM is no runner's: control's step 4 ([§16.11](11-control.md)) takes its route's words from `way`,
settled as a run's against the host. Under any route, a jump of the person's own, from their `vm_ssh_options` or what
`ssh -G` resolves for the address, is kept, said through the host; otherwise it takes nothing more where the route is
direct, and through the host the hop's `ProxyCommand` to its address, after the hop's login and the forward a run makes
(`Connections.forward_at`, a refusal the route's sentence), the login made sure of again (`Way.ready`) before the `ssh`.
`held` does not ask it: every word of its line is the product's (`-F none` and its options first, then the hop's
command word for word, or the jump as `route.py` read it ahead of anything their configuration says, which `ssh` keeps
first), so `ssh -G` would read back the product's own words; `tests/unit/test_control_bootstrap.py` pins the line, and
`tests/unit/test_aw_routes.py` what `way` gives.

`tests/unit/test_aw_routes.py` holds it on a whole fleet folder, the host's VMs and the host itself stand-ins
(`tests/unit/aw_machine.py`, 16.10), the host the hop at the fake's own address:
each VM through the host after the product's options, its socket named with the
hop, the login once at the run's start and one forward to the first VM by name; `auto` both ways, worked out at each run;
a login refused, forwarding prohibited and `ssh` failing to use the host each stopping the run before any VM is
reached; a VM that says nothing said and stopping nothing; a jump of a VM's own, from its options or the person's
configuration, and one every VM is given, which puts the login off for good; a line that would lose the product's
options refused before anything connects; a stale shared connection made again. And a configure through the stand-in
hop, layer 1's own `ssh` riding it, which with the hop refused stops before any connection to the VM; the route this
computer's own for each host, one with no setting of its own reading the default and never another's; only a VM
taking the hop; the notes said once; each road on which the route cannot be settled stopping the run with nothing
reached (a long home, an `ssh -G` past its limit, ended by a signal, or exiting with an error, the stand-in's `slow-G`
and `killed-G` and a configuration whose `ControlPath` `ssh` refuses); every machine held before the login and the
forward; a forward's verdict that stopped the run raised again, to a `targets` that waited on it too, and one cut
before its verdict made again; a `Target` the route did not mark, or marked through the hop and without it, or one
whose address, account, port, `ssh` program or options changed since it was marked straight, by a jump of its own or
through the hop, refused by the runner. And two rules: every fleet a
test makes pins `vm_ssh_route: direct` before anything reads it (`tests/unit/fleet_fixture.py`'s `pinned`, each maker
read back, `whole_fleet`'s as `aw init` starts); and no module of the new engine but `routes.py` and `ssh/`'s own makes
a `Target` or changes one's route after it was made, by a scan that reads every subpackage and sees the runner under
any name (an alias, an attribute chain, a bound name, `partial`, `type(target)(...)`, `importlib`), a `replace` of a
`Target`'s route and the mark, or what it was decided from, set anywhere but `target_for`; a change the scan cannot
see is the runner's to refuse.

**A VM made: `create.py`, and `deploy`'s handler: `deploy.py`.** `aw deploy --only provision` makes or resumes each VM
named, the default VM where none is (`vm_default_name`), side by side, under each VM's lock (C7's `machines`), each VM
the body of a run over several machines (`runs/fleet_run.py`'s `each`, 16.8), at most `run_forks` at once
(`fleet.forks`): a VM that fails fails alone, the others go on, and the run exits 2 while any failed; one that
begins once the route kept a stop (`Route.stopped`) fails at once, and one that waited for `nextid` meanwhile fails
there, before `next_id` and its clone; `aw
deploy --only template` is `template.ensure` and nothing after it (above), under the fleet's lock held exclusively, since
it names no machine; `--only configure` is `configure.py`'s (below), `--only ssh-config` `aliases.py`'s (below: under
the fleet's lock where it names no VM, each VM's where it does), and a bare `deploy` the whole chain (below); `--check`
is the dry run (`dry_run.py`, below), and `--remove-key` is a configure's alone (below). Before
anything is created, the run reads the fleet (`fleet.requested`, a changing read, so a VM it may not
change refuses the run), settles the route (`routes.settle`, whose hop that cannot be used stops the run), refuses a VM
with no key in `vm_ssh_public_keys` and no console password in the vault (`vm_password`), and compares the base template
(`template.compare`): only one it may clone from is cloned from, any other said with why, and none with no cloud-init
drive, which a VM's user and keys reach it by (its configuration read once, as the custom template check reads it;
the comparison does not hold it). With golden images on, each clone asks `golden.select` under the shared template
section for a golden of its key (`Making._chosen`), which passes the same cloud-init check (one that does not is left, and another built in its place); the base is judged again
all the same, and is what is cloned where no golden is of the key, its disk is too small for one, an image option
holds a secret or the goldens cannot be read, each said. A VM cloned from a golden is configured in full, as any new
VM: its options are the image's, since its key and its configure are made from the same settings. Then for each VM, each step an event of the run and each safe to run again;
a step the VM passes over ends skipped where the run decides it (the clone of a VM there already, the settings and the
resize where nothing needs configuring, the resize of a disk large enough, the start of a running VM), so that the live
view draws none of them to come (card C60):

- **The clone.** Under the short section `nextid-<host>` the next free VMID is asked for and the clone sent onto it,
  full, onto `proxmox_storage`, into the pool, carrying the record's first form (kind `vm`, stage `cloning`, the name
  and the run's job) as its description, which Proxmox writes into the new VM under `lock: clone` before it joins its
  pool at its task's end, so that no member is ever without a record (experiment 6, T-9). No clone is sent without
  it: one sent with none carries its source's notes and tags, the template's record, which is then a copy. The first
  form is held to the 8192 characters a later write of the notes takes before anything is sent (`TooLong`, G1's
  sentence), though a clone would take more. Before the call is sent, under `nextid`, the new VMID and its node are
  written into the job's record (`cloning`, 16.8), and the clone's UPID beside them once the call answers: a VM still
  under `lock: clone` is no member yet, and a token of `proxmox_audit_scope: pool` is refused it as it is refused a
  VMID that holds no VM, so nothing on Proxmox tells a lost run's clone in flight from nothing at all. Where the VMID's
  write fails (`OSError`, `Gone`), the VM fails with a sentence and nothing is sent; where the UPID's fails, it is
  said and the clone followed and recorded on the VM as ever, the VMID kept being what a later run finds it by (where
  the record is gone, none can, and that is said). A clone Proxmox refused (its VMID taken, a 4xx) is taken out of the
  job's record (`uncloned`), as nothing was made, and so is one whose end the run's own follow saw: ended failed, or
  ended well and its VM recorded, its name then kept in `sent` (16.8), as is that of one whose answer was lost once
  `_settle` found nothing of this run's at its VMID, whatever VMID the next clone gets (and, where that write failed,
  as a later clone of the same name replaces its entry): what a controller's agents' cap counts on (16.11). One
  answered with a 5xx, which may come once a clone has begun, is kept, and a later run waits for it as for any other
  (`LEFT` says that where none began, nothing is there).
  `template-<host>` is held shared until its task ends, so a rebuild waits for it, and `nextid` is let go once
  the call has answered. Once both are held, and before the VMID is asked for, the source is judged again
  (`judged_again`: still usable, the same ID on the same node, its cloud-init drive there), since a rebuild of another
  run's, which holds `template-<host>` alone, may have changed it since; where it is not, the VM fails (`CHANGED`),
  nothing cloned, naming the deploy that runs again, and where it could not be read, it fails with that
  (`UNREAD_AGAIN`). The reads lengthen the hold of `nextid`, which every clone on the host waits on: against the fake,
five clones side by side held it 34 ms each with the judge and 17 ms without, against a clone's follow outside it of
seconds, so the judge stays after `nextid` (G11's measure). A VMID taken - at
  the call, or in the task by another run's clone that came first - is asked
  for again, and nothing is deleted there. A clone whose answer was lost is settled by reading that VMID until no
  clone's lock holds it; where this run's first form landed there, the VM fails, since no task of the run's owns it.
  A clone joins the pool only once its task ends, so where the token may read no VM outside the pool (`VM.Audit` on
  `/vms`, `proxmox_audit_scope: pool`) or that VMID's configuration is refused, the VM fails at once, saying to delete
  the clone where it landed: nothing is cloned again. A clone cannot be undone, so from its send to its record's write
  the run's shield holds a Ctrl-C off (`Context.shield`), its task followed with no stop; a second Ctrl-C still ends it.
- **A clone a run left in flight.** `fleet.requested`, for a deploy that creates, reads this computer's jobs against
  the host that no longer run (`fleet.ENDED`, 16.8: `lost`, the process gone with no end written, or ended `failed` or
  `cancelled`, as a run whose follow of its clone failed, or a second Ctrl-C, leaves its clone running) and the clones
  their records name (`lost_clones`), from those records alone, never from the record judged; an entry whose `at` is
  no finite time, or later than `SKEW` past now, is of no clone's form and passed over. A member of a name asked for,
  at its first form, whose VMID and node are a lost job's clone of that name, is owned by that job and the clone's
  `Task` as its record keeps them (`owned(target, job=, clone=)`, the one rule of 16.5): the run adopts it, its record
  written at stage `unfinished` with its SMBIOS UUID, then its label, and the create goes on from the settings call. Its
  agent's mark, and an agent's switches, are written only where the lost job's own starter was `mcp` too
  (`Making._an_agent_s`): a person's clone an agent's run takes up, or one whose starter cannot be read, stays the
  person's, and an agent's taken up by a person's run is the person's. A
  job that ended `failed` or `cancelled` adopts nothing: its first form is refused by that rule, with the way out, as
  ever. A member is one only once its clone's lock is gone (experiment 6: the lock leaves, then the pool takes it).
  For a name no member carries, any such job's clone of that name recorded within the clone's deadline
  (`DEADLINES["clone"]`, from the record's `at`) is waited for before anything is sent (`Requested.lost`): its task
  followed to its end where its UPID was recorded, else its VMID read until it joins the pool, or, where the token
  reads `/vms`, until the listing has nothing there; then the pool is read again, and the member adopted or refused as
  above. A clone that ended failed left nothing, and the create goes on as new; where the deadline passes with the
  task still running, or no member and no task to follow, the run is refused naming the VMID the job left (`LEFT`),
  and nothing is changed. Past the deadline the clone is read once: by its task's status where its UPID was recorded
  (`task_status`), else by the node's running tasks (`clones_running`: `GET /nodes/<node>/tasks`, `source=active`,
  `typefilter=qmclone`, `vmid=` the source's, which the entry records, as a clone's task names its source, not its new
  VMID: experiment 6), of which this token's own, begun no earlier than the entry's `at` less `SKEW`, are its clone;
  Proxmox lists a token's own tasks to it with no privilege, and every one with `Sys.Audit` on the node, which the
  client leaves out. A clone that still runs - a run whose own follow timed out at the deadline ends `failed` with it
  running, a run killed between the send and the answer leaves no UPID, and a lost run's long clone outlives it -
  refuses the run with `LEFT`, and nothing is sent; where none runs, the run goes on, a VM its clone made adopted or
  refused as above, or the create going on as new. A read or a listing that fails refuses the run, saying why. `LEFT`
  says the way out by the job: a lost run's VM is taken up by the next run once its clone has ended; an ended run's is
  to be deleted, and where no UPID was recorded, as a 5xx refusal leaves it, nothing may be there. A run takes its own
  clone's entry out once it has seen its end (`uncloned`); a later run that waited for a clone, or adopted it, cannot
  take another job's entry out, so an entry stays, and is read once on each later deploy of a name no member carries,
  until its job is pruned (`LOG_RETENTION_DAYS`). Under the node's scope, `_outside` lets a clone under `lock: clone`
  pass only at a VMID an entry within its deadline names: past it, a clone in flight there is refused as one. No
  second clone of the name is sent while one is waited for. A job of another name or another host, one that runs and
  one that succeeded or was declined are passed over; a run on another computer is not seen, and there a name two VMs
  carry is refused as ever. A member that carries the template's record, or a record that names another VM's UUID, is
  a copy and refused, never adopted.
- **Its record and its label.** The new member is owned by the run's job and its own clone's task (`fleet.owned`), its
  SMBIOS UUID read (a VM with none fails, saying what to set), its record written - stage `unfinished`, its own list of
  repositories where `--repos` gives one, the agent's mark where the job's starter
  is an agent's, the automation account where `vm_automation_user` names one (16.10), and what the run switched off
  (`switched_off`, below) - and then, in a call of its own, `vm_label`. Its events, named by a stand-in key until then, are joined to its identity.
- **Needs configuration.** `need_configuration(record, config, force)` decides alone whether the settings call, the
  start and the record write after it are made: a VM with no cloud-init user, a record still the first form or not
  `provisioned`, or a repair (`proxmox_vm_force_update`). It reads no ownership. A provisioned VM is otherwise left as
  it is - a stopped one stays stopped unless `--start` - and a second run sends nothing but reads. A plan's
  `kept_stopped` (a controller's run no person approved, [§16.11](11-control.md)) starts no stopped VM the run did not
  create, a repair or one not provisioned either: it fails with `KEPT_STOPPED`, read before the settings call and again
  before the start.
- **The settings call** (`settings_call`), through the client's `edit_config`, holding the VM's UUID: the cloud-init
  user, its keys, its network, the nameservers and search domain where set, the start at boot, the guest agent, the
  cores, the memory and its minimum, `ciupgrade=0` only where `vm_first_boot_upgrade` is false, and `cipassword` only
  where the vault holds `vm_password`. A repair of a VM created with a size of its own sends no part of it the run
  does not give. The root disk is grown at the VM's create alone, a create resumed included, and only where it is
  smaller than asked; a repair of a provisioned VM given a `--disk` larger than its disk is refused, as another size
  for a VM that exists is. A stop that came while the settings call's answer was outstanding is looked at once it has
  answered: nothing more is written, neither the repositories nor the resize, and the next run resumes the VM, not yet
  `provisioned`, from its settings. Once it has answered, `push` is written to the record where `--push` gives it: the
  record reads alone until then (16.11).
- **The start and the address.** The VM is started where it does not run, its task followed; its address is waited
  for from its guest agent on its own network card, then held against every running member's; then one record write
  sets `provisioned` and the size the run gave it, its unit in capital (`fleet/overrides.py`'s `capital`, the one
  reader of a size, the settings' and the options' alike).
- **The host key.** The VM's `Target` comes from `Route.targets`; for a VM the run created, or one resumed before its
  first configure, with no key filed under its identity, `Route.first_use` gives the connection of its own that takes
  the key into a fresh scratch file in the run's directory, tried again with the same `Target` while its `sshd` comes
  up, and for `GRACE` (60 s) from the first refusal of every key offered it
  ([§16.6](6-ssh.md#166-ssh--the-runner-over-openssh)); the key is read back (`hostkeys.taken`) and filed under the identity (`hostkeys.file`, which refuses a second
  one), the record then made `keyed`, and only then is the machine's master made sure of (`Route.ensure`). A `keyed`
  VM with no key filed, here or in the fleet's vault, is never taken at first use again: whatever answers at its address
  would be trusted, so the step
  fails with `layer1.REKEY`, which names the fleet's vault, the provision line that puts its key there from the
  computer that made it, and the VM's console where nothing holds the key any more (and so does a configure's
  `key_filed`); it never says a key was taken where it took none. A machine that takes no
  shared connection, its key taken by no first use of this run, is logged in to once (`Route.take`), which checks it.
  Last,
  the key is kept in the fleet's vault where that holds none of the machine's (`fleet_keys.keep`,
  [§16.6](6-ssh.md#166-ssh--the-runner-over-openssh)).

A step that fails fails its VM alone, said; the run then exits 2 (`EXITS`' `failed`). A step a stop ended ends its VM
stopped (`cancelled` in the job's record, the stage it reached kept), never failed, and so does a wait of the run's own
that a stop ends by raising `asyncio.CancelledError` - the guest agent's for the address, a shield not begun - which
`Making.run` takes as the VM's end; where the run itself is being cancelled (the grace's end, a second Ctrl-C that
comes while the run waits) the VM's end is written and the cancellation goes on. Where a second Ctrl-C, a SIGTERM or a
SIGHUP ends the run before the VM's handler runs, the ladder's end writes it, `cancelled` at the stage it reached
(16.8). Each of the VM's writes, its settings, its resize and its start, is given the run's stop and sends nothing
once a stop came during its own read (`Unsent`, 16.5). One after the record's write
leaves the VM a member without `provisioned` that the next run resumes. One before it - a clone whose answer was lost,
whose follow failed or whose record could not be written - leaves the clone, where it landed, in its first form, which
no later run may own but where that run was lost (above): each later run, having waited for one still in
flight (above), is refused, and the refusal
(`pve/ownership.py`) says to delete that VMID in Proxmox, then run it again. A refusal before anything was created exits 1, and a lock another run holds is refused by
`cli/main.py` in `runs/locks.py`'s `Held`'s sentence. `tests/unit/test_aw_create.py` holds it on a whole fleet folder
against the fake, the VMs stand-in machines (16.10): two VMs made in one run, then a second run that sends nothing but
reads; a VMID taken before the clone landed; a clone whose answer was lost sent once, under either audit scope; a failed
start resumed, and a running VM resumed never started again; a Ctrl-C during the clone held until its record is written;
a Ctrl-C during the agent's wait ending the VM `cancelled` at `provision` in the job's record; a Ctrl-C while the
settings call's answer is held by the fake (`fake/hold`) sending nothing after it, the next run resizing the VM; a
Ctrl-C during the resize's own read, and during the read before the start, sending neither; a second Ctrl-C right after
the first, and a SIGTERM, at the agent's wait still ending the VM `cancelled` at `provision`;
a stopped VM left stopped, and started with `--start`; a size for a VM the run creates, kept on a repair and refused for
one that exists, a larger disk on a repair too; `--repos` given, added to and refused; `--push on` kept at the create
and `off` taken back on the VM that exists; and, without the fake, the keys
of the settings call, `need_configuration`'s cases and that it reads no ownership, and the one size reader.

**The whole chain: `deploy.chain`.** A bare `aw deploy` walks its links in order (`LINKS[None]`), under each VM's lock,
the live view given every stage of them (`CHAIN`) and each VM going on only where the link before it went well. First,
as 2.x's deploy did, the names are read (`fleet.requested`, a creating and changing read, so a name the fleet
refuses stops the run) and the route settled once (`routes.settle`), each a refusal that exits 1 with no link run,
the route given to each link after; then the base template made sure of (`template.ensure`, a failure exiting 2 and a
refusal 1 before any VM is touched); one sentence under matter `vm` saying what follows (`opening`: the VMs named, the
sign-ins whose page opens in the browser, by the settings and the vault alone, and the editor); each VM provisioned
(`create.provisioned`), one that ended failed going no further and one left stopped going to the editor alone, which
says `aw deploy <name> --start`; each VM provisioned configured (`configure.configure`, the plan's `follows` true where
the sign-ins come next, so configure says none of their lines); where `deploy_sign_in` is on and a person can answer
(at a terminal, or `--attended`), the sign-in queue over the VMs configured (`login.queue(..., in_deploy=True)`), else
the `aw login` line said in NEXT STEPS and the deploy still done, and where the fleet refuses the queue's read of them,
the sign-ins skipped with the `aw login` line (`SKIPPED`) and the deploy going on; with `deploy_code` on, the editor's
window for a deploy of one VM (`code.window(..., in_deploy=True)`, where any failure, a read that failed among them,
skips the window with the line that opens it later), which opens `--project`'s folder where one is given, said in
`opening` as `<project> on <name>` and kept by every line that opens the window later (`Opening.again`, and
`Opening.start` where `deploy_code` is on), and for a deploy of several no window but each VM's `code` line,
counting every VM named (`FLEET_WINDOWS`); a controller's job (`controlled`) declares no editor's stage
(`declared(controller=True)`, the job's `verbs` drawing) and opens no window, since it holds the fleet key alone and
never vm_user's, but names each VM's `code` line for the person's computer (`AT_COMPUTER`, and `opening`'s clause
says so; card L21a, found live at L43's sitting); and the finish, where each VM whose work after its configure or its sign-in
failed (`Configured.late` of a configure that went well, `raised()`) ends failed with every such sentence, and each VM
a later link began after its end (`job.unended()`) ends succeeded, saying again what the end taken back said (`Kept`, a
listener of the job's: `left stopped`, `configured, finished`). Last, once every VM is done and the window open, the
golden template (`_golden`, once a run): the one the run's configured new VMs want built (`golden.wanted`, `golden.build`), or,
where none is wanted, what a cut build left deleted (`golden.leftovers`), and the goldens past their age collected
(`golden.collect`), whether golden images are on or off. The run's exit status is given before it (`ctx.done`, 16.8), so a
Ctrl-C, a closed window or a detached run's limit there stops the link alone, and its failure is a line, never the run's
outcome. Its stage is declared only where
golden images are on (`declared`), and a build that makes no golden ends its stage skipped. No `--only` form runs it. The sign-ins are `login.queue`'s own queue, one VM at a
time, which emits no end: the finish ends them. A VM's end is taken back when its next stage begins (`runs/job.py`, 16.8), so a
VM cut in a later link gets an end that agrees with the run's. A refusal of another computer's line under
`machine_claims: refuse` at provision or configure offers the run's own line with `--take-over` (`claims.again` over
the run's values), a bare deploy for a bare deploy, and a failure's line to run again is the run's own too, with no
`--take-over` (`claims.rerun`: `NO_UUID`, `CHANGED`, `NO_RECAP`, `RUNS_UNREAD`, `KEY_UNREAD`, `KEY_STAYED`, and
`CLOUD_INIT`, whose bare deploy needs no provision line before it, `CLOUD_INIT_AGAIN`), with no `--remove-key` once that
key was taken off, and a sentence after it naming the `--set` values it leaves out (`claims.given_again`); the window is
`code`'s, which reads another computer's line only on
a VM that runs, so a VM left stopped is said with `aw deploy <name> --start`, never `aw code <name> --take-over`, which
cannot open it. A stop ends the chain at the link it reached, exiting 130; a VM failed at any link exits 2;
a refusal before anything was sent exits 1. `tests/unit/test_aw_deploy.py` holds it: each `--only` form running its
links and nothing after, and the chain's order, by the links recorded in process; the names read before the template;
the opening sentence's cases; when the sign-ins run, and configure's `follows` with them; a refused read skipping the
sign-ins; two names opening no window and saying two `code` lines with the host flag; a failed template, provision or
configure, a VM left stopped, a late failure and a stop; a read or a write that failed in the window inside deploy; a
stopped VM said stopped before any line on it is stood back from; provision's take-over line a bare deploy's; the
source judged again failing its VM with nothing cloned; and, against the fake and F30's stand-ins, a deploy that stood back
under `refuse` whose printed line, run as printed at a terminal, takes the VM over and reaches the editor's stand-in
with its `aw login` line in NEXT STEPS, a configure that fails after its clone exiting 2 with no editor started and
its VM ended failed at configure in the job's record, and a
template refused exiting 1 with nothing sent. A whole deploy's Ctrl-C (130, the region gone) and its run with no
terminal are the live view's own tests' (`tests/unit/test_aw_live.py`).

**The dry run: `dry_run.py`.** `aw deploy --check` says the refusals a real run would make, then what it would change on
each VM, and changes nothing. With names and no `--tags` the real run is a bare deploy, so the links before the
configure are read alone: the base template (`template.foreseen`, the judgement `template.ensure` builds from, with
nothing built), and each name no VM carries said as the VM a deploy would create, with no clone and no VMID asked for.
With `--tags`, or with no name, it stands for a configure, of every VM where none is named. A refusal of the whole run
ends it as it ends the real one, with the same exit status; a VM refused is said in the real run's words and the others
go on. The exit status is 0 with a report, whatever the report says. Each VM is a `Checking`, `configure.Configuring`
with four parts replaced, so every refusal of a configure is the configure's own code: its claim met by
`claims.stand_back`, no line written, nor later however long the check (`_claim_later`, the configure's look every
`AGAIN` seconds), so none is given back; its change a read. The system layer is layer 1's deep diff (`layer1.check`,
`--check --diff`, each diff struck of the run's secrets), the parts after it each step's own difference
(`step.check_steps`, "would apply" only where a step has no read of its own), and a VM Claude Code is not signed in on
is said with its `aw login` line. A task that check mode cannot get past is said and the VM's check goes on with the
steps, but for a converged VM's cloud-init failed at its package step alone, which the configure goes past and so does
the check (16.4's system layer); a VM not reached fails. A check takes no lock and no input of its job names a VM, so the agents' cap (16.3)
counts none. It takes no VM's host key at first use, and files the fleet's own copy of one, from its vault, where this
computer has none (`fleet_keys.taken`): the host's own, over the hop's login and the template's root SSH, is taken at
first use
into the person's `known_hosts`, as a real run takes it (`ssh/runner.py`). A VM whose key was never filed is said as one whose provision is not finished,
or refused as a configure refuses it. `tests/unit/test_aw_dry_run.py` holds it: a new name said and no link run, a
refusal of the whole run, each refusal of one VM, a check past `AGAIN` writing no line, layer 2's differences on a
stand-in with no Claude login, and, against the fake, a drifted file said with its diff and with no declared secret,
the machine, the fake, the fleet folder and `~/.ssh` unchanged.

**A listed machine's dry run is an adoption's: `deploy.py`'s `checking`** (card J8a). `deploy --check` of a name
`machines.yml` lists reaches it as `adopting` does, by a first use where no key is filed here (any run's but an
agent's, which dials none and says `UNKEYED`'s line), reads its marker and, where a question would be asked, layer 1's
base, and says whole the question a deploy at a terminal would ask (`CHECK_ASKS`): the adoption's list with the key's
fingerprint, the key alone for this fleet's marker, the typed name's for another's, or the real run's own line where
it asks none (`CHECK_ASKS_NOTHING` for one adopted and keyed, whose configure check mode does not read). The fleet's
vault is read and never written: a key it keeps is said filed unasked (`CHECK_VAULT`), another of the answered type
said asked of (`CHECK_VAULT_OTHER`), and one of another type said as the key the real run holds the connection to,
compared with none (`CHECK_VAULT_TYPE`). With `--adopt` the line names `deploy <name> --adopt`, says that it adopts
unasked and the adoption's own line, which names the fleet a marker is taken from (`CHECK_ADOPTS`), then the key's
question where no key is filed. Nothing is asked, nothing filed here or in the vault, no marker written and no `sudo` run; the
first use's scratch file goes with the run's directory, and the VMs named beside are `dry_run.check`'s. Exit 0, as a
check's. `tests/unit/test_aw_adopt.py` holds it in its process (each question, the vault's three, a refused base, an
agent's, `--adopt`'s) and once through the program. A login's first reach of a listed machine whose key changed says
deploy's `CHANGED` line with the same way and the deploy as its next line (`login.deciding`).

**A VM deleted: `destroy.py`, and the names confirmed: `confirm.py`.** `aw destroy` deletes each VM named, the default
VM where none is (`vm_default_name`), with its disks, under each VM's lock (C7's `machines`). Before any job is made:
`--confirm=<names>` is held to the VMs given again in the command's own process, by `confirm.names`, the one validator
of a confirmation by names, which takes both as sets, each name with - for _, and says which name differs (the parse's
rule destroy.2 refused it first); while `destroy_save_sessions` is on (it is
by default) `destroy_sessions_max_size` must be a size and `destroy_sessions_dir` an absolute path or one that starts
with `~` (the settings' `path` type expands it and refuses a relative one), else the run is refused before any VM is
started, its empty value `.sessions/` at the top of a checkout (git-ignored) or `sessions/` under the installed
program's data folder (`fleet/paths.py`'s `installed`); and with no terminal to ask at (`runs/ask.py`'s `terminal()`) and no `--confirm`, the answer
is no, said as the person's: the question not asked, then `Nothing was deleted: the deletion was not confirmed.` and the
line that answers it, exit 1. In the run, the live view made first:

- **The read.** The host is opened by `fleet.open_for_run` (the vault opened once, each `--set` value held to its
  secrets: deploy's way too), and the VMs read by `fleet.requested`'s deletion read: changing, so a name two members
  carry, a name no member carries (naming the pool: a VM outside it is out of the token's reach) and a VM the fleet does
  not own are refused; `whole`, refused while any member of the pool cannot be read, since one unread may carry a
  target's UUID (a member that the pool, listed once more, no longer names is gone, not unread: a sibling's deletion
  that ended between the listing and its configuration's read); and `addresses` only for a save or a release, no guest
  agent asked otherwise. The read gives the name of every member it listed (`Requested.names`), the release's others.
  `destroy_allow_unrecorded` is `unrecorded`, which lifts pve/ownership.py's one refusal of a member with no record,
  said for each such VM before the question, and no other: never a template, a VM whose record names another UUID or is
  of another kind, one with no SMBIOS UUID, which its deletion is held to, or twins. Only `engine/destroy.py` asks for
  it in `lib/`.
- **The question**, 2.x's: a `CONFIRM DELETION` block naming the VMs by the names Proxmox gives them, each made one
  line, their disks and, where the fleet has more than one host, the host; then `Type yes to continue:`, whose safe
  answer is "" (no). `yes`, or `true`, in any case, takes it; under `destroy_confirm: names` the VMs' names are
  typed in its place, held by `confirm.names`. Anything else is the person's answer, said in 2.x's words (a report
  of the run), its check stage done and nothing deleted, and the run ends declined (`Context.decline`), exit 1: its
  record reads `declined`, and the view's head says `declined`, with no ✗ and no failed count (section 16.8).
- **Its save**, with `destroy_save_sessions` on, a stage `save` of its own before the deletion's, the route settled once
  after the question (`routes.settle`; one that cannot be used keeps every VM, said, and starts none). A stopped VM is
  started for it (`start`, followed, its address waited for) and owned again through `_again`, as after a stop; whether
  it runs is read from its own endpoint, never the listing, which lags. Reached: `true` over the route, a VM this run
  started waited for up to `SSHD` (180 s), but not past a login that no wait changes: a host key the product's
  known-hosts file does not hold, said in this engine's sentence rather than ssh's banner, a key refused or not signed
  with. Its sudo is asked in a step of its own (`true` as root); where it works Remote
  Control's path unit, then its service, are stopped where active (`systemctl` as root); a sudo or a pause that fails
  fails nothing. **Every root command of destroy's** - the sudo step, the pause, the release's and the resume - goes
  through `remote.run_as_root` (section 16.10) with one `remote.Password` for the VM in the run, made from the vault's
  `vm_password` as configure makes its own (VMs side by side have one each, each settled by its first send): `sudo -n`
  first, and only where the VM's sudo asks for a password (`common_user_passwordless_sudo: false`) the password on
  standard input alone, never on a command's line, in a file or in what is said (its forms struck, and it is on the
  job's redaction list); a sudo that asks none is reached by `sudo -n` alone and the password is never sent. A
  `NotRun` is the step's failure, in layer 2's sentence (`step.not_run`): where the VM's sudo asks and no password is
  held, its sudo step fails saying that the vault holds no `vm_password` to give it and naming the command that puts
  it (`aw vault vm_password`, through the printer), and the VM is saved and deleted unreleased, as below. The save
  stays the VM user's, never root's.
  **Every end that keeps a VM whose units the pause stopped starts them again**, in reverse: a save that fails, a
  Ctrl-C during the save or the release, a release or a stop that fails, and a body ended at once. A VM this run
  started is stopped again first, and only a VM still running is resumed; a VM stopped, by that or by a stop sent
  before the run was stopped, gets them back at its next boot, and nothing of them is said. A start whose end the
  run did not read (a Ctrl-C or the run's end while its task ran, its deadline, a poll that failed) is followed to
  its end first, with no stopping event and within the run's grace (or the 4 s of the at-once end), since Proxmox
  says the VM stopped until it ends. A start that got no answer (its request unanswered, or the run ended during
  it), which may have been sent, has no task to follow. Where a start's end is still not known and the VM reads
  stopped, it is said with the way to stop it by hand. Where Remote Control cannot be resumed it is said, with `aw
  deploy <name> --only configure`, which starts Remote Control, as the VM's `remote_control` NEXT
  STEPS line: a resume that fails; a pause a Ctrl-C cut short and still running 10 s on, or one the run was ended
  during (what it stopped then not known: `Paused.unknown`); a stop whose end is not known (its deadline passed, a poll
  failed, or its request went unanswered), never followed by a resume; and a run ended during the resume, or during
  the stop again before it was sent, which says the VM was not stopped again too.
  Then `guest/export.py`'s `save`, as the machine's user, into
  `<destroy_sessions_dir>/<name>-<YYYYmmdd-HHMMSS>` (0700, files 0600, `sessions.json` beside them; nothing of the VM's
  changed), at most `destroy_sessions_max_size`, said in one line: how many saved, started and continued there, the auto
  memory, the folder and `claude --resume`; or none. A save that fails keeps the VM, neither released nor deleted, with
  `aw destroy <name>` and `destroy_save_sessions: false` as the ways on; so is one whose connection this computer cannot
  make (`Route.targets` refused it: its `vm_ssh_options`, the person's ssh configuration, the control directory, an ssh
  that would not go through the hop), said with that refusal.
  **A running VM is deleted unsaved only where this run tried its `sshd` and nothing answered**, or where its guest
  agent was silent, asked for an address to try (the owner's word): the table after this list has a row for each state.
  A VM kept before it was reached names every setting that is on and needs the reach, `destroy_release: false` and
  `destroy_save_sessions: false`: with both off it is deleted as it is. A VM this run started and that is not deleted is
  stopped again, and said: in the run's shield, or without it once a Ctrl-C has come, which the shield refuses. A Ctrl-C
  ends at once the save's tries of `true`, its sudo, its pause and its export, each raced against the run's stopping and
  its ssh ended by the runner, then Remote Control is started again where it was paused and the VM runs, for 10 s at
  most; a body the run cancels, at its grace's end or at a signal, sends that stop, then that resume, within the
  `SETTLE` seconds it is given. The hop's forward and its connection made again are not raced: each is held to its own
  limit.
- **Its release**, with `destroy_release` on (it is by default), `engine/release.py`'s three steps after the save, in a
  stage `release` of its own (with the save off, it holds the start, the reach, the sudo and the pause the save would
  have: one route, one reach, one sudo step and one `Password` serve both). A step of the save's, the release's or the
  deletion's the VM passes over ends skipped there, so that none is drawn to come (card C60): the start of a running
  VM, the stop of a stopped one, the sudo of one not reached, the pause where sudo failed, and the sessions, or the
  release's steps, of one not reached or whose sudo failed. A release never stops the deletion: each step is caught
  (`release.caught`) and said as `<part>: <what became of it>`, in one line `Released - ...` before the deletion's (or
  `it had nothing signed in to end`); a read a step cannot make (lost, timed out, or answered with nothing it can read:
  `claude auth status`, the token gh holds, `tailscaled`'s unit, `tailscale status --json`) is said `could not be
  read` and left, never as nothing signed in. **Claude Code**: Remote Control's units stopped by the pause, said (its
  session stays in the Claude app, offline); `claude auth status`, and where it is signed in `claude auth logout`, as
  the machine's user. **GitHub**: gh signed out without revoking (`gh auth logout --no-revoke`, or a gh older than
  2.106.0's plain logout, which revokes nothing: [§16.10](10-guest.md)) where it holds a token, since revoking one ends
  it on every VM that holds it; said by whose token it was, from the stored token's digest alone: `github_token`'s
  (every VM's); the one `~/.config/agent-warehouse/gh-login` records, a token the fleet signed its VMs in with (the
  controller's GitHub login, its GitHub App's token or a `github_token`), not revoked and with no advice to revoke it,
  nothing left to do (live check F12); the device flow's marker's (`~/.config/agent-warehouse/gh-device-login`); or one this product did not make. **Tailscale**: `tailscaled` started where its unit is; `tailscale status --json` as root,
  read again a second apart while it says `NoState`; the node logged out (a web sign-in under way, `AuthURL` and no node
  key, ended too); then, on this computer and never through the machine, the device deleted through Tailscale's API by
  the `Self.ID` the node reported, held to `vendors/tailscale.py`'s `NODE_ID` before anything is sent, by the
  credential `tailscale_api_auth_method` chooses (auto: the token, else the OAuth client, exchanged for an hour's
  token), and only where its name is the VM's machine name (`release.hostname_of`: `tailscale_hostname` by `--set`, else
  the VM's own, else the default), the one made from its name alone, which it joined under before it was given another,
  or Tailscale's `-<n>` of either, none of them a name another machine joins as (`release.siblings_of`: the names of the
  pool's other VMs, of those the aliases record on the checkout's other hosts and of the listed machines; the same made
  as this VM's is, by `vpn/tailscale.py`'s `tailscale_sibling_labels`, where its name holds the VM's or `--set` gave it;
  and every name the fleet keeps for another machine alone, known to the run or not). A device deleted whose answer was
  lost, or a 5xx, is read again: gone is deleted. What is left to do by hand - a device, a token, a login - is the VM's
  NEXT STEPS line. A VM deleted unreached is deleted unreleased, said with what stays; one whose sudo step fails (its
  sudo asking for a password with none held, or not taking it) is saved where the save is on, then deleted so; and so is
  one deleted with `destroy_release: false`. A Ctrl-C ends a release step as it ends the save's, and Remote Control is
  started again as above; each step's work is made only when the step runs, so a Ctrl-C leaves none unawaited.
- **Each VM, side by side.** Whether it runs is read from its own endpoint; one that runs is stopped (`stop`, its task
  followed with the run's stopping event, so that a Ctrl-C leaves it stopped and undeleted; sent once more where
  Proxmox's file lock refused it, as a stop seconds after a start may meet), then owned again through
  `fleet.requested`, since a stop may apply pending changes, and held to the VM confirmed, its identity and VMID. Then,
  in the run's shield (a Ctrl-C lets it finish and says so): the client's `delete` (the configuration read again and
  held to the Owned's identity and digest, `destroy-unreferenced-disks` alone, no `purge`), its task followed with no
  stop, and the VM confirmed gone from `resources("vm")` - no VM at its VMID, or another's - never from a refusal's
  words; a deletion whose answer was lost, or whose task's end could not be read, is decided there too. A task that
  ended `WARNINGS: <n>` is a success whose lines are said.
- **Its alias.** Still in the shield, only for a VM said gone, its stage `aliases` (declared beside the deletion's):
  `aliases.forget` takes its block out of the managed SSH config, unless the block records another host of the fleet,
  whose VM of the name it is (kept, and said); with `claude_ssh_config` off the stage is skipped. A removal that fails
  is said with the fleet-wide `aw deploy --only ssh-config` that prunes it, and fails nothing: the VM is gone.

Every VM is said in one line, which the view draws under its name: `deleted, with its disks.`, or `not deleted - <why>,
so it is still there: run aw destroy <name> again once that is fixed.`, that VM's own line as the run was asked, with
`--confirm <name>` and `--take-over` where the run had them, and each setting the run's `--set` gave named after it, by
name alone, `machine_claims` among them, since the printer never prints a `--set` value. The run exits 0 where every VM was deleted, 2
(`EXITS`' `failed`) where one was not, the others gone on, and 130 where a person stopped it. Each report goes
through `report.py`'s `say`, matter `destroy`: a VM a stopped run left records `aw destroy <name>`, with the host's
flag, as its NEXT STEPS line; a VM deleted with something of its logins left, the release's line; every other
report, none. The VM's line in the
product's known-hosts file stays, the tombstone of its identity; nothing here writes a record.
`tests/unit/test_aw_destroy.py` holds it on a whole fleet folder against the fake: a VM and its disks deleted
after its stop, a stopped one with none; the declined deletion with no terminal, before anything is sent; `--confirm` naming another VM refused, in the handler too; an unrecorded member
refused and deleted under the override, and a template, a VM outside the pool and another's record refused whatever is
given; a name two VMs carry; a member the token may not read; one VM of two failing, both lines and exit 2; a stop the
file lock refused sent once more, and one that failed otherwise never; the question at a terminal, yes and no, and the
names typed; a Ctrl-C during the deletion; a VM owned again after a stop that changed it, held to the VM confirmed; and,
without the fake, the names' validator, the question's words and what takes it, and the override's rule.
What `aw destroy` does with a running VM it is to save or release, the first row that fits:

| The running VM | What `aw destroy` does |
| --- | --- |
| Another VM reports its address too | Kept |
| No address: its guest agent is silent for `ASKED` seconds | Deleted unsaved |
| No address: its guest agent answers, so the VM is up, and gives no address | Kept |
| No address: the agent's call failed for any other reason, the agent is off in its configuration, or it has no network card | Kept |
| Its address, but no connection this computer can make to it (`Route.targets` refused) | Kept, said with the refusal |
| Its login worked | Saved and released, then deleted |
| An `sshd` answered one of its logins (`Master.spoke`, [§16.6](6-ssh.md#166-ssh--the-runner-over-openssh)) | Kept, whatever the login's words |
| None did, reached directly: refused, timed out, no route to it, or no answer (`_NOTHING`) | Deleted unsaved |
| None did, reached directly: any other words, as ssh's own failure on this computer | Kept |
| None did, through the host: a forward of its own (`Route.verdict`) says `refused` or `silent` | Deleted unsaved |
| None did, through the host: it says `prohibited`, `failed` or `stalled`, or `answered` once the hop was made again (`Route.made_again`) | Kept |
| None did, through a jump of the person's own (`Route.jumped`), which says `open failed: connect failed: ...` and whose own connection held | Deleted unsaved |
| None did, through such a jump, which says anything else | Kept |

A VM this run started is waited for first (`SSHD`), and its address asked for once more after that wait. A master's open
hides a jump's words, so one login alone hears them (`Connections.take`), once the wait has ended. What is deleted
unsaved is said with what `route.py`'s `vm_gone_said` adds.

`tests/unit/test_aw_destroy_save.py` holds the save on F30's stand-in machines planted on the fake's VMs: two sessions
saved as they were and the VM deleted, Remote Control paused as root; a save that fails, and a VM that stops answering
part way, kept with Remote Control resumed; one whose connection the route refuses, kept; a route that cannot be used,
every VM kept and none started; a stopped VM started for it and stopped again, the listing's lag on, and at a Ctrl-C
during its start or its sshd's wait, under a shield that refuses as the run's does, at a Ctrl-C a reach or an export of
60 s would outlast the grace by, and where the run ends its body at once; a VM unreached under `direct` deleted unsaved,
and under `host` deleted or kept by the hop's forward; a login the agent never signs, kept, then deleted with both
settings off; the table of every end of the reach, and of every end of the asking for an address; a VM whose address
another's agent reports, kept; and the folder and size refused before anything is sent.
`tests/unit/test_aw_release.py` holds the release on those stand-ins and the fake Tailscale API over TLS: a VM signed in
to all three released and deleted, the credential never in a command line; each release failing alone, the deletion
going on; each step's read lost, timed out or exiting 1, said could not be read and left; a device named as another
VM's, as every VM joins (one `tailscale_hostname`, `--set`), or not the VM's, left; one named by the VM's own
`tailscale_hostname`, or its plain name, deleted; one already gone said so, and one whose
`DELETE` met a 503 or no answer read again, deleted where it is then gone; a node ID Tailscale does not give, the API
never asked; the OAuth client exchanged, and half of one; a sudo that asks with no password held, saved and deleted
unreleased, said with what is missing; on a stand-in whose sudo asks, the sudo step, the pause and the release's root
commands through `sudo -S` with the vault's `vm_password`, a VM so kept resumed the same way, the password in no word
or variable of any child, file of the machines, event or text log, and on the job's redaction list, and with a sudo
that asks none `sudo -n` alone; two VMs side by side, the first to settle refusing the password while the other, which
the run started, reaches its sudo step, the other's password still its own, sent and taken, and that VM released;
`destroy_release: false` said with what stays; the release's stage alone, with the save off; and a Ctrl-C during each
release step and during its pause, a stop that fails after the release, and a body ended at once after the pause, the
VM kept with Remote Control started again and no warning of work never awaited; none started again after a stop has
ended or was sent before a Ctrl-C; a resume that fails, a pause cut short, and a body ended during the resume or the
pause, said with the configure; a body ended at the stop again's read, after a Ctrl-C, in a kept VM's stop again, or
on the at-once path with a read slower than its seconds, said with both; a stop whose end is not known, after a whole
release and as the stop again, said and not resumed; and a body ended during the pause of a VM this run started,
stopped again and nothing said of Remote Control. A Ctrl-C or the at-once end while the start's task runs, the stop
sent once it ends, or the VM said left running where it does not end in time; a start's end still not known, said; a
start that got no answer, cut in its call or unanswered, said; a stop again sent then cut, nothing said; a pause
ended then the stop again cut at its read, Remote Control said too; and a body ended once the pause's work had ended,
what it stopped started again.

**A VM configured, the frame: `configure.py`.** `aw deploy --only configure` configures each VM named, or every VM of
the pool this fleet may change where none is (the fleet's lock then held whole); `--tags` beside VM names, with no
`--only`, is the same run. A configure asks for parts, the six (`rules.CONFIGURE_ROLES`), every one where `--tags`
names none, in their order. The system play runs the three of layer 1 (`SYSTEM_PARTS`); then layer 2's steps
(`configure.layer_2`, [§16.10](10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)) of `claude_code` (Claude Code's install, its settings, Remote Control) and of
`github_projects` (gh's sign-in, the clones), a failed step the VM's own failure; then `tailscale`, last: the system
play's part `tailscale` where `vpn` is `tailscale`, which installs the package, and the step `vpn-join`. Tailscale's
failure, its package's or its join's, is never the VM's undoing: the home, the record and the alias go on, and it is said
(matter `tailscale`, its line `aw deploy <name> --tags tailscale`) once the alias is written, or once the home, the
record or the alias failed after it, the VM's outcome carrying it either way (`Configured.late`) so that the run exits
2. With `vpn` not `tailscale`, the package is not run and the step only
says the Tailscale this project installed is left as it is, where its marker is found. The record's stage becomes
`finished` only where one configure ran all six (`stage_after`), in one write with `keyed` and `joined`
(`record_joined`, the join field's one writer, which Tailscale's sign-in calls too), the join already written by a write
of its own as the Tailscale step ends, before a later step can fail or the run's stop goes on, so a key used is never
sent again (review 2026-12-24's O3: `test_aw_configure_parts.py`): Tailscale's
plan of members (`lib/claude_vm/vpn/`'s `plan_members`, held by `registry.checked`) made from what the step saw, a
login or a sign-in under way, whether the VM joined before read from the record in Proxmox, never from the machine. In
that write too, after such a configure whose Tailscale did not fail, the two digests a later configure leaves layer 1
out by (below): `converged`, what the VM should be (`guest/desired.py`'s `digest`), and `present`, what the helper's
`present` read of it after its last layer-1 child, Tailscale's package where the VPN is Tailscale, before its join (""
where it was not read); a run that left layer 1 out keeps the record's two, `present` cleared where the VM reads
otherwise at the run's end, so that the next configure runs the child. That write keeps too what the run switched off
(`switched_off`, the switch-off list's names, `lib/claude_vm/schema/switches.py`): a setting of the list the run's
`--set` gave the list's value (`false`, `vpn`'s `none`) added, one it gave another taken away, the rest kept, so the
record keeps the newest (`configure.switched_off`), written when only that changed too; but `vpn=none` is added by the
VM's create alone, so given for one that exists it is that run's. `vpn` alone of them is a
variable of the play's, so status works out the digest of a VM that keeps it `none`, and reads its Tailscale, by that
value (`status_inputs.unjoined`, `Pool.settled`); and an agent's run gives it only for a VM the run creates, refused
before anything changes where it names one already there (`deploy._joining`, `switches.CREATES`). An agent's run
(`Plan.agent`) writes it only on a VM
an agent made (`made_by_agent`; `Configuring._keeping`), its `set` on any other holding for that run alone; and a
switch that takes something off the machine (`switches.REMOVES`, Remote Control's) has no effect on a machine no agent
made: the run takes the setting as it is without its `--set` (`in_vain`, `beneath`), in its configure, which says so
(`IN_VAIN`), and in the chain's sign-ins (`login.targets`). Every
later run of the VM reads it back: configure, a layer-2 step and `login` (`settings_of`, `own_settings`), `code`
(`Opening._kept`, when it finds the VM) and the deploy chain (a VM's sign-in and window) take each at the list's value
(`configure.vm_settings`), unless the run gives that setting itself with `--set`, which outranks it; a VM that keeps
`deploy_sign_in` off is told no sign-in follows, and one that keeps `deploy_code` off, deployed alone with `--project`,
is said with the `code --project` line that opens it (`KEPT_NO_WINDOW`), a controller's job too, after the line that
starts it where the run left it stopped (`STOPPED_NO_WINDOW`); a record with
none switches nothing off (`test_aw_configure_parts.py`, `test_aw_code.py`). Before anything reaches a VM the run reads the
fleet by a changing read (`fleet.requested`: a VM it may not change refuses the run where it is named, and is left out
and said where none is) and settles the route; `Route.ready()` is asked before the machines are reached side by side,
each VM the body of a run over several machines (`fleet_run.each`, at most `run_forks` at once, one layer-1 child a VM),
whose end is the runner's: `Configuring.run` returns what it says (configured, or left stopped), raises `Failed` to fail
and `asyncio.CancelledError` where the run's stop ended it. Then for each VM, each step an event of the run, declared as
configure's (`DECLARED`: start, reach, key taken off, system layer, layer 2's steps, Tailscale's package and its join,
home, alias), and layer 1's own events lines of that machine's work. A run declares those its options leave it
(`declared`, card C60): start only with `--start`, the key only with `--remove-key`, the system layer and layer 2's
steps of the parts `--tags` names; a dry run reach, the system layer and layer 2's steps alone. A declared step a VM
passes over by what the run reads of it and its host (the chain's start on a running VM, Tailscale's package where
`vpn` is not tailscale, the alias where none is written) ends skipped as the VM goes on (`_passed`), before it is
reached, so that the live view draws no step to come that the run will never run:

- **Provisioned and running.** A VM whose record is not provisioned fails, naming the provision line. A stopped one is
  said and left, never waited on, unless the plan starts it (`start`, which only the whole chain gives: `deploy`
  refuses `--start` beside `--only configure`), through its Owned, its address then waited for.
- **Reached.** Its identity's key filed in the product's known-hosts file is held first (`layer1.key_filed`): with none,
  the VM fails before any connection, naming the fleet's vault and the line that puts the key there. Its `Target` is the
  route's (`Route.targets`, one VM
  a call, so that one refused fails it alone), the hop's master and its own made sure of (`Route.ready`, `Route.ensure`)
  and `true` run through the runner until its `sshd` answers, for `SSHD` seconds at most. A login no wait changes ends
  the reach at once (`runner.ended_at_once`, [§16.6](6-ssh.md#166-ssh--the-runner-over-openssh)): a key refused, no
  signature, and a host key other than the one filed under its identity, said in `hostkeys.Changed`'s sentence with
  both fingerprints and the line to change, never `ssh-keygen -R` (card G49).
- **A key taken off.** Where `--remove-key` names a key (`Plan.remove_key`, its fingerprint held as `ssh-keygen -l`
  prints one), `keylines.remove` takes it out of every file sshd reads for each of the machine's accounts, a VM's or
  an adopted machine's, before its system layer ([§16.10](10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2), "A person's keys" and "A machine's key lines";
  card J19): a key `vm_ssh_public_keys` lists, or one this computer's ssh offers, is refused by `deploy` before the
  run, and again for each machine; the lines that hold it are read first (`keylines.holding`), before layer 1 is decided
  on, and a file that cannot be read fails the machine with nothing changed (`KEY_UNREAD`); the removal takes it out of
  the files that read listed, never asking sshd -T again; the lines it took out of each file are said, the default
  files' sentence where sshd -T could not be asked, the program an `AuthorizedKeysCommand` names where it names one, and
  a file left holding one, or an account whose removal was refused, fails the machine (`KEY_STAYED`), its line to run
  again keeping `--remove-key`; a machine no line of which holds it is said to hold none and goes on, nothing changed
  and layer 1 decided as without the flag, since a machine may never have held the key of a computer that is lost.
- **Layer 1 left out.** Once the VM is reached, `desired.decide`
  ([§16.10](10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2), "What a machine should be") says
  whether layer 1's child runs: it is left out, its steps drawn skipped and one line saying so, only where the run
  names no `--tags` (`Plan.named`) and no `--remove-key` whose key a line holds, the record's `converged` is the digest
  the settings and code make now, no row of `desired.TABLE` leaves it to the child (passwordless sudo off, a task file
  with no row), and the
  helper's `present`, as root, finds nothing due (apt's upgrades, its lists past their age, a download left, a package
  or a file layer 1 installs gone, npm's packages at another version, cloud-init not done) and every state it reads as
  the record's `present` says the last converge left it. Else the reason is one line, where the record held a digest,
  and both digests are cleared in one write before a layer-1 child or a key's removal runs, so that a failed child, or
  one a Ctrl-C ended, leaves none: a VM cloned from a golden image holds none of its own and runs layer 1 whole.
  `--tags` naming all six parts is the way past the decision, which the line that says it was left out names (the
  printer's `deploy` line): a
  whole configure that runs every child as before.
- **The system layer.** The play's variables are made for the parts run (`wiring.role_variables`, the same parts as the
  child's `--tags`) and written in the run's directory through `system.variables`, held to every secret of the vault's
  the run opened (`Configuring.secrets`: each host's token, the console password and each secret the vault holds for
  the whole fleet, `Host.secrets`). Each of them joins the run's redaction list as the VM's configure begins,
  whatever parts it runs, so that layer 1 and every step are struck of them. A failed task fails the VM
  with the task named, the machine's name in place of its identity; cloud-init's own failure (`CLOUD_INIT_TASK`) is
  said in this engine's lines, `aw destroy` and the provision and configure lines with
  `--set configure_wait_for_cloud_init=false`, never `ANSIBLE_ARGS`. A VM whose record shows a
  configure that converged it (`Configuring.converged`: its stage `finished`, or a converged digest) meets cloud-init
  again only as a new instance at a later start (X42: its `sshkeys` changed with a Proxmox restart, a repair, a
  rename), so its failure is never a first boot's: the probe reads cloud-init's own JSON once (`cloud-init status
  --format json`, the probe's `cloud_init` read), and where its errors name the package step alone (`PACKAGE_STEP`;
  X42's snap refresh found snapd masked there) the configure says only that the package step failed and runs the play
  again without the wait, naming `common`'s upgrade where `common` is among the parts it runs; `aw deploy --check`
  says the same of what a configure would do (`PACKAGES_WOULD_PASS`) and checks the play again past it;
  where they name another module, or cannot be read, the VM fails with `CLOUD_INIT_LATER`'s sentence, which names its
  last start and the modules, says to repair it by hand and gives the configure line with the wait left out, never
  `aw destroy`. A VM with no converge recorded keeps the first boot's sentence. A VM layer 1 could not reach,
  and a child that ended otherwise before any task failed (a play that did not load among them), fail with its words;
  and a run that ended well with no recap heard from the product's callback fails too, since a callback of the same
  name beside the play or in a role was loaded in its place. A child the run's own stop ended (ansible-core's "User
  interrupted execution", or killed at the grace's end) fails nothing by its exit status alone: where the run is
  stopping and layer 1 said no task of the VM failed and none could not reach it, the step is not ended failed but left
  to the VM's `cancelled` end, which the model draws stopped (`runs/model.py`'s `BY_OUTCOME`), so the summary says
  where it stopped and no failure is drawn. A task that failed, or could not reach the VM, is still that VM's failure:
  its step ended failed and the VM's end `failed`, the run stopping or not (`Failed`'s `own`). A wait of the run's own a
  stop ends (the address of a VM it starts) ends the VM stopped, as `create.py`'s does.
- **The home.** The VM user's real home is read from the password database through the runner (`getent passwd`) and
  the workspace made from it as every reader makes it (`sessions.projects_dir`): each VM's outcome (`Configured`)
  carries both only where it succeeded, for G8's alias.
- **Layer 2.** Each part's steps run by `step.run_steps` on a `Context` of the VM's own: the run's values, a default
  made from the machine's name worked out for it, the vault's secrets for the fleet, and what the run sets (the VM's
  name, the host's flag, `tailscale_joined_before` from the record's `joined`, `vm_repos` from its repositories); `sudo`
  by its path (`SUDO`).
- **The record**, written through its Owned only where the stage, `keyed` or `joined` changed; otherwise nothing is
  sent. **The alias** then, where `claude_ssh_config` is on (`aliases.one`, under `Rules.of` for the names given): a VM
  it was not written for fails, naming why.

A step that fails fails its VM alone, and the run exits 2, a route that cannot be used (`routes.Unusable`) among
them: the others fail with it where the route kept a forward's or the hop login's stop (`Route.stopped`). The interpreter and
`sudo` are named by their paths in what layer 1 generates, and nothing here passes an option that could change them,
nor a test's connection. `tests/unit/test_aw_configure.py` holds it against the fake and the stand-in machines, each VM
made first by `--only provision`: a stopped VM left and never reached, a VM with no key filed refused before any
connection, a VM the fleet may not change refused or left out; then in the test's
process, the system play swapped for a play of one task a part over F3's test-only local connection, which the test
alone hands layer 1, and layer 2's steps none: the three parts run and the VM made `finished` in one write, every
connection by its identity, strict, with the person's `vm_ssh_options`; `--tags common` alone, and `--tags` with no
names reaching every VM; a failed task, cloud-init's, a planted callback, the run's secrets struck; a stopped VM
started where the plan says, a stop during its agent's wait ending it `cancelled` at `configure`, and a task that
failed as the stop came drawn and ended `failed`, its step with it; through the kit
at a terminal with the play swapped the same way (`aw_kit.Layer1`), a Ctrl-C in the middle of a task of the child
ending the run 130 with the system layer drawn stopped and nothing drawn failed; and, over the stand-in's real
connection, a configure through the stand-in hop, and a hop
refused that stops before the VM. `tests/unit/test_aw_configure_parts.py` holds layer 2's parts the same way, the
steps of `claude_code` and `github_projects` stand-ins of the test's own and Tailscale's join the real step on the
stand-in's `tailscale`: every part in its order, `finished`, `keyed` and `joined` in the fake's notes and the alias
written; a second configure changing nothing and writing nothing but its line on the VM and its clearing;
Tailscale's failure, its package's or its join's, said with its line and the VM still `finished` and aliased; `vpn`
none running neither; `--tags` naming layer 2's parts alone; a failed step of Claude Code's failing the VM before the
rest.

**A run's line on a machine: `claims.py`** (card G22). Against two computers nothing of the product's guards a machine,
as in 2.x: Proxmox's `digest`, its task locks and the engine's re-reads are what hold. While a provision or a configure
changes a VM, its record's `job` names the run: `this(job)` makes the line, the job's ID, this computer's name and an ID
of its own, which the state folder keeps (`runs/computer.py`, made at its first use, so that two state folders are two
computers and two computers of one name are told apart), and the pid and start `job.json` records, as information that
nothing reads to decide (`pve/record.py`'s `JOB` holds its form, `claim` reads it, and `job_of` gives the job's ID
alone, which is what a first form is owned by). `take(client, vm, mine, rule, take_over)` writes it, under the digest of
the read, just before the first change the run makes on a VM it did not clone (a clone's first form carries it from the
start), so a provision that changes nothing writes nothing, while a configure, which runs its play, writes it;
`give_back` clears it at that VM's end where it is still the run's, but after a stop, which sends nothing more and
leaves the line for the next run. A line of this computer's own is replaced, since the kernel's locks keep this
computer's runs apart. Another computer's is met by the setting `machine_claims`: `inform`, the default, goes on, says
so, and leaves that line in place, so that `status` on any computer shows the other run (`a run from <computer> since
<time>`, `another computer named <computer>` where the two have one name), and a configure writes its own once that one
is gone, looked for every `AGAIN` seconds; `refuse` stands back, the VM failed with nothing sent and the line that takes
it over, which is the run's own line, every option it was given (`--start`, `--repos`, the size, `--tags`,
`--remove-key`) with `--take-over` added (`again`), but `--set`, whose values the printer never prints, so the refusal
names each setting it leaves out, by name alone, for the line to be given again (`given`), but `machine_claims`, which
`--take-over` goes on past under either rule; and `--take-over` on that one command puts this run's line in its place,
said, which is how a line a computer left
behind is cleared. Under refuse the check and the write are one write under the digest, so of two computers that begin
at once the second reads the first's line and stands back; under inform it leaves the first's line in place. `give_back`
clears only a line that still names this run's job, so a run whose line another computer took over leaves that
computer's line at its end.

Every verb that changes a VM is held by the same rule: `deploy` (provision and configure, which write the line),
`destroy` and `code`, which write none (`stand_back`): under refuse another computer's line refuses them, destroy before
its question and code before it reaches the VM, with the run's own line and `--take-over`, which on them goes on past
the line; under inform it is said and they go on. destroy reads the records again once its question is answered, so a
run another computer began while it waited is met, and a third time where it stopped the VM, at the read its deletion is
held to, so a run begun while it saved, released or stopped the VM is met: that VM fails, not deleted, said with the
refusal alone, whose line names that VM alone (`aw destroy <name> --confirm <name> --take-over`, `--confirm` where the
run had it), since the others may be deleted by then; a line written
after that read changes the digest the deletion is held to, and the deletion is refused. Each takes `--take-over`, a row
of its own in the table, refused to an agent's tool as deploy's is. `login`, which signs a VM in, changes it too, and
`stand_back` holds it as it holds `code`: a VM another computer's line refuses is failed, nothing sent, the others signed
in, with `--take-over` a row of its own. `tests/unit/test_aw_claims.py` holds it with two state folders against one fake,
and `tests/unit/test_aw_login.py` login's own.

**The aliases: `aliases.py`.** `aw deploy --only ssh-config` gives each VM named, or every VM of the pool the fleet
owns where none is, its alias in the managed SSH config (`~/.ssh/agent-warehouse.conf` under the run's home,
`hosts.ALIASES`), from a live read of the fleet that changes nothing (`fleet.requested`, `change=False`); `deploy` runs
it under the fleet's lock where it names no VM, each VM's where it does, and it is read-only against Proxmox. A VM
`fleet.refusal` says the fleet does not own refuses the run where it is named and is left out, said, where none is; a
VM with no address (stopped, booting, without its agent) keeps the alias it had, said. A block is 2.x's, between `# BEGIN agent-warehouse: <name>` and its `# END`: `# origin: <host>`,
`Host`, `HostName` (the address, or `<name>.<claude_ssh_host_domain>`, a domain never used through the hop), `User`,
`ProxyJump` where it goes through the host, `HostKeyAlias` (the VM's identity), `UserKnownHostsFile` (the product's
known-hosts file), `CheckHostIP no`, `UpdateHostKeys no`, `StrictHostKeyChecking yes` (for a VM with no
identity, accept-new or a stricter one the options give), `IdentityFile`, `ForwardAgent`, then `claude_ssh_options`. So
a VM's key is looked up under its
identity, never an address, in the product's file alone, which the alias never writes; a deleted VM's key stays there.
Refused before anything is written: a
name, an account, an address, an identity (`checks.HOST_KEY_ALIAS_RE`) or a jump that is not one plain word; an option
the block writes itself, or a `StrictHostKeyChecking` looser than accept-new; a name a `Host` line of the person's own
config names; and, named, a name `ssh` would take for another host (`checks.ssh_alias_refusals`: an address, a name
this computer reaches a host of the fleet by, a dotted name given by no run that names it) or whose block records
another host of the fleet (`proxmox.ssh_config_elsewhere`), which fleet-wide are left out and said, the dotted one with
the line that names it and an alias it has left as it was. A block of a host the fleet no longer has is taken over.

**A machine machines.yml lists** (card J12) has its alias too: written by `--only ssh-config` that names it (with no
Proxmox host opened and no adoption asked), by one that names nothing (every machine listed, beside the VMs, and in a
fleet with no Proxmox host as well), by the end of its configure, and by `aw code`. Before `--only ssh-config` and `aw
code` write it, the key the fleet's vault keeps for its identity is filed here (`fleet_keys.taken`), as a VM's read
files one. Its block records `# origin: machines` (`fleet.LISTED`, which `lib/claude_vm/hosts/model.py`'s `RESERVED`
keeps from every host) and `# fleet: <the fleet's ID>` (fleet.json's), since every fleet on the computer writes the one
managed file; `HostName` its address as machines.yml gives it, never a domain, `Port` its port, `HostKeyAlias` its
identity (`agent-warehouse-machine-<name>`, `ssh/runner.py`'s `LISTED_IDENTITY`, which every listed alias must have) in
the product's known-hosts file, where J8 files its key, with `StrictHostKeyChecking yes`, then its own `vm_ssh_options`
(`routes.own_options`: client.yml's for `machines/<name>` alone, its route of its own among them), then
`claude_ssh_options` less a jump and less what its own set: never the hop, nor a jump of the person's for the VMs'
network (`aliases.listed_alias`). Refused before anything is written, beside the VM's refusals: a port that is no port,
and an option of its own the runner refuses for its connections (`runner._given`: what only the product sets, and what
undoes what every connection holds, `KnownHostsCommand`, `LocalCommand` and `ForwardX11` among them), or a `Host`,
`Match` or `Include`, which would start a block of ssh's own read for every host after it (`claude_ssh_options`' too,
for every alias, whose every key is one option name, `runner._OPTION`, so that `Host *` or `Host=*` is refused as well).
`claude_ssh_identity_file` is held to the runner's rule for it (`runner._file`) and written in double quotes
(`checks.vm_ssh_word`). A block of another fleet's machine is refused to a write, named, and left out fleet-wide, as
another host's is; so is a listed machine's block to a VM's write, and destroy keeps a listed machine's block of the
VM's name, any fleet's, and says so. A VM's block records no fleet: two fleets on one computer share the VMs' blocks, so
a block of a host the fleet lacks is taken over by a write of either, a VM's or a machine's, as before J12; a fleet line
in a VM's block is not built now. A line that names it carries no `--host` (`Host.host_flag` is empty for the fleet
opened with no Proxmox host).

Each write is a compare-and-swap: the file read, the text worked out, validated by `ssh -G -F` of a scratch copy of that
check's own in the run's directory (`tempfile.mkstemp`, `ssh-config-check-`, removed after, so that writes of one run
side by side never read or remove each other's) for each alias written, and replaced (`store.replace`, 0600 when new,
its folder 0700) under the file's lock only where it is still what was read, otherwise worked out again, at most `TRIES`
times; a text that changes nothing is not written. Then the `Include` of the managed file at the top of the person's
`~/.ssh/config`, once: none with `claude_ssh_config_include` off (the line said to add by hand), none where the line is
there before the file's first `Host` or `Match` line (an `Include` below one is read for that block's hosts alone, so
there `ssh` is asked), or where a line names the file in a spelling `ssh` reads (its path, `~/`, `${HOME}/`, its bare
name) and `ssh -G` through that config gives the alias just written; otherwise the one line put above the rest, ending
as the file's first line does, the rest byte for byte (the person's file is read with its line endings as they are, so
a CRLF file stays one; the managed file with universal newlines, so a CRLF copy's blocks are found and it is written
back as LF) and the file's mode kept, never another line rewritten or removed. Every `ssh -G` is
`ssh/resolved.py`'s, a child of the run's of the ssh kind, its group ended past `LIMIT` seconds. Through the Proxmox
host an alias gains `ProxyJump` (`Route.proxy_jump`) only once `Route.targets` returned for its VM, and only where that
`Target` takes the hop: a VM with a jump of its own keeps its own, a `ProxyJump` or `ProxyCommand` in
`claude_ssh_options` takes the hop's place for every alias, a VM the route refuses is left out and said, and a host that
cannot be the hop (at the route's settling or a target's) gives no alias through it, said with `vm_ssh_route: direct`,
while the prune still runs; where `ssh -G` of the hop through the person's config would not offer the key the host's
settings name, the lines that give it are said. Each alias written is said with its connect line (`ssh <name>`,
`aw code <name>`, the workspace it opens).

With no VM named, the run prunes: the host's listing (`resources("vm")` and `fleet.members`, a member tagged owned
where `fleet.refusal` says the fleet owns it, or where the pool lists it with no name) handed to
`proxmox.ssh_config_prune` with this host as the origin and the fleet's other hosts. It removes this host's blocks of
VMs gone (a VM outside the pool is one gone where the token cannot see it, without `VM.Audit` on `/vms`: under
`proxmox_audit_scope: pool`) and those whose name no alias may have, and says what it left: a block of a VM the fleet
does not own, one recorded for a host the fleet does not have, one with no record while the fleet has other hosts; a
pool member listed with no name prunes nothing. A block recorded for another host of the fleet is never touched. A
listed machine's block is never handed to `ssh_config_prune`: the run reads machines.yml after the VMs' aliases are
written, writes the machines' and removes this fleet's block whose name machines.yml no longer spells, the letters'
case and all (`aliases.unlisted`: ssh's `Host` matches a name in its case), and never another fleet's; where
machines.yml, a machine's options or their write is refused, that is said, the VMs' write and prune stand, no machine's
block is removed and the run fails. A run that names anything removes none. With
`claude_ssh_config` off nothing is written, and the run says so. `aw destroy` removes a deleted VM's (`aliases.forget`,
above). Its reports are matter `aliases`. `tests/unit/test_aw_aliases.py` holds it, every file in the test's own home
and `ssh -G` this computer's own through F30's stand-in: the blocks and the keys, the compare-and-swap against a write between the read and the
swap, the jump's rules against a route of the test's own, and against the fake: a block for each VM with an address,
the prune, a VM the fleet does not own, and a destroy that leaves
no block of its VM and its key in place.

**A listed machine let go: `release.py`'s `run_machine`.** `aw release <machine>` (card J13) ends the logins this
project made on one machine `machines.yml` lists, removes its alias and this fleet's marker, and uninstalls nothing. A
VM is refused before anything (`fleet.listed_refusal`: a VM is deleted by `aw destroy`); one name alone (`release.1`,
`release.2`); `--confirm` is held to the name given by `engine/confirm.names`, never by a copy of destroy's split, and
with no terminal and no `--confirm` the run is refused, as a destroy's is. The run, under the machine's lock
(`LISTED`), finds it by a read that changes nothing, takes its key from the vault where none is filed here and says it
not reached where none is; then reads its marker (J5) and decides by it (`letting`, J6's `decide` first): this fleet's,
or none (said: nothing of a marker is removed), goes on; another fleet's, a controller's or an unreadable one goes on by
the machine's name typed at a terminal alone, and is refused (3) unattended and to an agent with both values. At a
terminal the typed name is asked unless `--confirm` confirmed this fleet's marker; Enter there is C38's declined end
(1), and a marker changed while the question waits is decided again as unattended. A machine not reached is said, and
its alias alone is removed. Then, each step caught and said in one `Released - ...` line: Remote Control's units, taken
off as the step's not-wanted branch takes them (`RemoteControl.take_off`: stopped, disabled, removed, systemd
reloaded); Claude Code's login, where `claude-login` holds the digest `signin_claude.account` makes of the account and
organization `claude auth status` names (Claude Code gives no handle a sign-in by hand changes, so a sign-in by hand to
the same account is ended too; a login naming no account is never marked, and is left with any marker it has, said);
the vault's `ANTHROPIC_API_KEY`, taken out of `~/.claude/settings.json` through `claude_settings`' own read and write
only where its marker `claude-api-key` holds the key's digest, an `env` left empty dropped and the marker removed, and
a key it does not record left and said (its stale marker removed), a file it cannot read as JSON that names the key
failing the step with its marker kept; gh, signed out of its active account (`--user`) only where `gh-login`'s or
`gh-device-login`'s digest is the token's, no token revoked (`--no-revoke`); Tailscale only where `tailscale-joined` records a login:
never read nor started where none does, never started where `tailscaled` is stopped (its login is left, the step
failed, as where `tailscale` does not answer), and logged out where the node key is the marker's. A marker whose
login is gone (another signed in) is removed; a marker whose binary is gone fails the step and stays; any other login
is left and said as not this project's; no session is saved. Then the alias
(`aliases.unlist`: this fleet's block alone, another fleet's or a host's VM's of the name kept and said), then the
marker (J5's remove), kept where a step failed, so that a product login that could not be read or ended fails the run
(2) and a later release goes on from the marker; an alias that could not be removed fails it too. Then, where this
fleet's record names controllers (`FleetRecord.controllers`, card J13a: active and retired alike, at the format card
L18j raised), their key lines (`own_lines`): each controller's key taken out by J17's `keylines.remove` from
every file `sshd` reads for the account, from a machine whose marker was this fleet's, is gone or names another fleet,
since removing one's own lines is no change of the machine (N-23 section 13, point 22); each file's count said, and a
file left holding one, a removal refused or a machine that gave no answer fails the run. A release refused for its
marker unattended or by an agent's tool still takes them out, and nothing else: it ends no login, removes no marker,
says both values and exits 3 (2 where the removal failed); at a terminal, Enter leaves the machine as it is. A
machine the record's retire has still to finish (`adoption.finishing`, card J16) is refused whatever was asked, a
typed name too, with nothing asked at a terminal: both values, and the retire run again or deploy's typed name, which
finish it, since a release never does; refused unattended, it still takes the record's own lines out, as above. With no
controller named the step is not run, so a release needs none. Where the run came
in over the tailnet (the machine's own `$SSH_CONNECTION` reached an address of `release.TAILNETS`), Tailscale goes
last, after the marker and the key lines, which would never reach the machine after its logout, and only where no step
failed (else its login is left, said, so that the line given reaches
the machine again); there the joined marker is removed and the logout started detached (`DETACHED`: `systemd-run`'s
timer as root), so that the run has its answer before the logout ends its connection, and the device is deleted here
by the node ID read before. Then what stays installed (`LEFT_INSTALLED`: the packages,
Docker and containerd running among them, the apt sources with their keys, the sshd drop-ins and the sysctl,
`/usr/local/bin`'s files, the docker group, the settings `claude_settings` manages and `~/.claude/CLAUDE.md`,
`~/.gitconfig`, `~/.ansible/tmp`, the checkouts, and `/var/lib/agent-warehouse/`, which keeps `tailscale-installed`).
Its reports are matter `release`. Its tool,
behind `destroy`'s two gates, is 16.3's. `tests/unit/test_aw_release_machine.py` holds it. Its handler is the add-on's
`control/client/released.py`, which hands `run` a `told` for after a release: nothing at a computer, and at a client the
record's lists and the controller told ([§16.11](11-control.md), card L44); the engine imports none of it.

**One VM's window: `code.py`.** `aw code <name>` (card G17) opens one VM in the editor over its alias: the window step
of 2.x's code play (gone with K24) in plain code, over the pure decisions unchanged - the editor's plan as data
(`editors/registry.py`'s `editor_open_plan`), the projects directory and `code`'s own directory (`sessions.py`), and the
editors list (`claude_editors`, `cli/status_inputs.py`'s `EDITORS`). The plan reads the settings by the table's names:
GitHub's sign-in by the rows `github_auth`, `github_auth_method` and `github_login_scopes`, never by the role's
variables those rows set, and Remote Control's unit by `claude_code_remote_control_service`, the role's option passed
through, which `guest/layer2/remote_control.py`'s `unit` reads for `code`, the handoff, `destroy` and `status` alike,
with the role's default where it is set nowhere. A name written out in a read of `engine/`, `cli/` and `guest/` from a
mapping named `settings`, `value` or `values` (a `.get`, a subscript or a step's `_setting`) is a row, an option passed
through, a secret's name, a name the step's `RUN_SET` declares, or a field of the verbs' table read from a mapping named
`values`, as the parser gives a handler its options; a mapping so named that holds no run's settings is listed with its
names (`tests/unit/test_aw_settings_read.py`). A name machines.yml lists (card J12) is that machine, found first,
with no listing and no agent asked: the run takes its lock (`machine-machines@<name>`), opens the fleet with no
Proxmox host and the machine's own settings (`fleet.open_machines`), settles the route with `vms=False` (no hop's
login at its start; with no Proxmox host the route is direct all the same), reads no record, claim or state, files
the key the fleet's vault keeps for its identity (`fleet_keys.taken`), and refuses it where no key is filed under its
identity, with the deploy that adopts it; the rest is a VM's. The editors' plan takes the machine as a `refs.VmRef` of
`code.PLAN_VMID` (100, the least it validates), which nothing of `lib/claude_vm/editors/` reads; the notes get no VM ID
for it, say "A machine machines.yml lists" where they give a VM's VMID and node, and leave out the Proxmox console,
Docker without sudo and `aw destroy`, and name the deploy that adopts it again where a VM's say `ssh-keygen -R`. Refused before
anything is written, each in one
sentence, exit 1: an editor `code` cannot open; the managed SSH file off (`claude_ssh_config`); more than one name and
a `--project` that is not one folder name (the schema's `code.2` and `check.project.2`);
then, from a live read that changes nothing (`fleet.requested`, `change=False`, and `fleet.refusal`): a VM not there or
not the fleet's, a stopped one with the line that starts it (before any other computer's line on it is read), another
computer's line under `refuse` (`claims.stand_back`), one with no address, one with no key filed; a home (the
password database's, read as the VM's account) or `vm_projects_dir` that is not one plain absolute path; `code`'s own
directory (`editor_files_dir`, else `<projects>/.agent-warehouse`) that is not one, is `/`, is the projects directory or
the folder opened with the Claude terminal; a folder that is not there, said with what the projects directory holds;
and `code`'s directory that is a link, or has one on the way below the projects directory, that resolves outside it
(read as it resolves on the VM), or that is inside a checkout (a `.git` in a folder from the first below the projects
directory down to it), wherever anything goes into it, the session copies among it. Before the folder is settled, the
handoff's reads (`handoff.py`, below), refused where it refuses, and with `--session` the folder its checkout, and the
carry's beside them (`carry.py`, below). Then, in this order - every read and refusal before the alias, so that a plan's
refusal that says the alias is in place holds - the alias (`aliases.one`, written as `refresh` writes, refused where it
is not), what a repository sync would carry (`repository.py`, below), the editor found here (VS Code: `code` on `PATH`, its Remote - SSH extension installed through its own command
line where `--list-extensions` lacks it, and its settings read, never written, for what `task.allowAutomaticTasks`
does, where VS Code itself keeps them (the person's configuration folder, `fleet/paths.py`'s `config_home`, the one
name of `XDG_CONFIG_HOME`); Zed: each `zeditor`, then `zed`, on `PATH` asked `--version` until one says Zed, which is taken and no command after
it started, and its tasks file's first line read for the marker, one there that cannot be read taken as someone
else's, left and said), the plan, refused where it refuses, then GitHub's step of the Claude terminal (`github_decided`; VS Code's terminal, where `github_auth` is on and its method is not `token`): the VM's own gh read first, on its connection, by its active account (`held`), and nothing more where GitHub checked its login; where gh could not report its state (a gh too old for `--json`), no count and no go, the plan made again with the git protocol empty and layer 2's line for it (`GITHUB_TOO_OLD`) as GitHub's line and in the report, the opt-in on or off; under the GitHub App opt-in (16.10, where the fleet's record names a controller), no count and no go either, the plan made again with the protocol empty and, where gh holds no login or the App's refused, the mint's line (`GITHUB_MINT`), or, for a login that is not the App's, refused or unanswered, that it is left as it is (`GITHUB_OWN`), as GitHub's line and in the report; else, before any count reads the fleet, this run's own mark of its count (`helpers/github-counting-<ID>` in `code`'s own directory, 0600, the run's ID in it; its path, the go's and their folder looked at for a link first, that directory and its helpers made where new), which every other count reads as a sign-in under way and the terminal never reads, then the fleet's device-flow logins counted once, as `aw login` counts them (`signin_github.py`'s `counted`, 16.10's `count`), the VM opened left out and each other signed-out VM's marks (16.10's) counted as a login, so that of two runs at once at least one sees the other; the mark removed, by its ID, on every way out the run lives through (a held count, a failed one, a fault, Ctrl-C, SIGTERM, SIGHUP, the cancel grace), and one a SIGKILL leaves only holds other counts back for fifteen minutes, said, and starts no flow; under ten, and only there, the go (`helpers/github-go`, 0600, the run's ID in it), which the terminal of the new engine's task needs to start the flow: there under fifteen minutes old by the VM's clock when the terminal starts, and linked by it, as the flow starts, to the flow's own mark (`helpers/github-flow`, never over another, then touched; none where that is a link or no file, and none while another window's flow mark on the VM is under `WAIT`), which every count reads as under way for `WAIT` and only that terminal removes, once its flow ends, where it still holds the go's ID, so that a go serves one flow and a window reopened after its flow started, or fifteen minutes after its go was written, starts none and says the `aw login` line, and no later `aw code` removes another's go or a flow's mark; at ten counted, where the count could not be read or where the step fails, no go written and the plan made again with the git protocol empty and, as GitHub's line and in the report, the sentence that names `aw login <name> --only github` with the host's `--host`, which counts again and asks before an eleventh (`test_aw_code.py`, `test_aw_signin_github_count.py`); and its writes on the VM as its account, all in
`code`'s own directory: that directory where anything goes into it (0755 where new), the plan's directories (the same,
one there keeping its mode), the helpers it names (`playbooks/files/`, unchanged, 0644) and its files, each into a file
beside it and renamed into place where its bytes or its mode differ; every one of those paths is looked at first, and a
link at any stops them all, as each write refuses a link at its own path. Last the registry's command, started to outlive the
run (`runs/children.py`'s `outlive`), and the plan's report, with what the handoff copied said before its end; the handoff's writes come after `code`'s own
directory, the carry's after them, and then the session notes (card G19), where 2.x's code play wrote them (`editor_session_notes`, with the
Claude terminal or for an editor whose window runs no task): the notes there read (a regular file alone) for their live
section, which is carried as it is, the rest rendered from `lib/claude_vm/guest/helper/vm_session.md.j2` by `jinja2`
alone (`notes_text`, with Ansible's `bool` filter, its `vars` lookup and its undefined, which an attribute of extends),
from the fleet's read of the VM (its VMID, node, sizes, address and identity) and the engine's own list of the writes
on this computer (`controller_writes.py`'s rows that are built), and written as `session/<name>-session.md` (0600, its
directory 0700 where new), the window's own task rewriting the live section later. Every command line the notes and
the plan's files give says `aw` (`PRODUCT`, the product's name as text, as `controller_writes.py`'s list says it:
files a person reads on the VM later, never this run's own lines, which are the printer's): the template takes it
(`code_program`), the editors' plans take it (`OpenInputs.program`) and hand it on to the Claude terminal's helper as
one more argument, before `--session`; the shared helper, which takes no arguments, and `session_notes.py`, which
reads the notes' "written by" line, each say `aw` whatever their environment or a value read holds
(`test_aw_session_notes.py`), and a plan given no program says `aw` too (`editors/common.py`'s `PROGRAM`). Zed's 1.x
marker keeps 1.x's words, which `test_persisted_names.py` pins. No trust is set and no question of VS Code's, Zed's or
Claude Code's answered. Every command on the VM is one of `READS` or `WRITES`, by name, a fixed script given its values
as arguments, run by one function (`Opening.on_machine`), but GitHub's step's read of the VM's own gh, the count's probe
(`signed_in`, `test_aw_code.py`'s VS Code window holds it); every command here one of `HERE`'s, by `Opening.here`. The
steps are `deploy`'s editor stage's; inside `deploy` (`window(...,
in_deploy=True)`, which the whole chain composes) every failure is said under matter `editor` with the `code` line that opens it
later - for a VM found stopped, under `vm`, the deploy that starts it - and the stage ends skipped, stopping nothing.
`tests/unit/test_aw_code.py` holds it: the commands by name against what F30's stand-in machine was sent, Zed's and VS
Code's windows through stand-ins of their commands that record how they were started, each refusal with nothing written
and no editor started, and a terminal's cases; `tests/unit/test_aw_session_notes.py`
the notes, rendered by `notes_text`, every command line in them the printer's, and nothing on the stand-in machine or printed by
its helpers saying `just` before a verb.

**The session handoff: `handoff.py`.** `aw code` (card G18) carries this computer's recent Claude Code sessions to the
VM, and `--session <id>` continues one there: 2.x's `tasks/session_read.yml` and `session_write.yml` in plain code,
over `sessions.py`'s decisions unchanged - the plan (`sessions.claude_sessions_plan`, which sessions go to which checkout, by
origin), the bound (`claude_sessions_cap`) and the words of what was left (`claude_sessions_listed`) - and the helper's
own, `claude_sessions_info`, `git_checkouts_info` and `claude_sessions_copy`, run unchanged as the helper's verbs
([§16.10](10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)): on the VM through `remote.helper` as
its account, and on this computer the same script run by the run's own Python as a child of the run (`helper_here`),
never imported. This computer's Claude Code is `CLAUDE_CONFIG_DIR`'s, else `$HOME/.claude`; the VM's is its home's
`.claude`, its `claude` looked for only at the installers' paths (`candidates`), never on `PATH`. With
`claude_sessions_sync` (on by default) or `--session` it reads, after the VM is reached and before the folder: the
sessions here of the last 30 days (`--session`'s alone where sync is off), the checkouts they ran in, the VM's
checkouts under the projects directory, and what the VM's Claude Code holds (its version, the sessions a `claude` there
has open, the mirror's digests); `--session` without the window's Claude terminal and a bound that is no size are
refused before any of it. Then, after `code`'s own directory, its writes: `claude-sessions` in that directory (0700),
looked at first and never written through a link, nor a mirror that is one; the files the plan names, sent by `rsync`
over the run's own `ssh` command line (`runner.options`) into its `mirror/`, said first with their size; and
`claude_sessions_copy`, which gives each copy its four edits and writes it only while it matches the manifest's digest,
so that a session continued on the VM is never written over. With `--session`, once its checkout here is read, the
repository sync's match runs (`repository.py`'s `Sync.match`, below), on the session's checkout on the VM: the sync
carries the session's repository (`Sync.carries`) where it matched, from the session's checkout here (its top), on the
session's branch, with a directory of `code`'s to keep it in, from no folder of the fleet's, every condition its writes
run under that the match knows. Where it does not, the checkout here is refused where it has changes not committed, is on
no branch, or is not where its upstream on `origin` is; the VM's where it has changes of its own, a detached HEAD no ref
holds, a `claude` running in it, or the session open there; then, after the copy, the VM's checkout fetches the branch
from `origin` and is brought to the session's commit by fast-forward alone (`switch` and `merge --ff-only`, or the
branch made there and set to track `origin`'s), refused where that would overwrite a file git does not track there or
drop the VM's own commits, and the plan's Claude terminal resumes it. Where it does, the work need not be committed or
pushed: only the branch's being there, a `claude` running in the VM's checkout and the session open there are refused,
the fetch and fast-forward are skipped, and the sync's apply, given no session branch, is the one thing that moves the
VM's checkout; after the carry, a checkout there not brought onto the session's branch at its commit here ends the run,
a failure (exit 2) that says why, before the window opens, so `claude` never resumes on a checkout nothing moved
(`Sync.unmoved`). Every
command on the VM is the helper, `rsync`'s server, or one of `COMMANDS`, a fixed command given its values as arguments,
run by one function (`Handoff.on_machine`). A module that fails after the handoff wrote is a failure (exit 2) that
says what was written, never a refusal; a helper verb that fails says so and its exit status alone, or the type of the exception
the module raised and the module and line it left ([§16.10](10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)), never what it printed, which may hold a transcript's text. `tests/unit/test_aw_handoff.py` holds it through `code.window` on F30's
stand-in machine, with this computer's Claude Code (`CLAUDE_CONFIG_DIR`) and the VM's in the test's own directory, a
stand-in `claude` and real checkouts at both ends: a session copied with its four edits and left alone on the second
run, one continued on the VM never written over, the bound, the sync off, a link where the sessions go, and
`--session`'s fast-forward (a branch made, or switched to and moved `--ff-only`) and each of its refusals. `tests/unit/test_aw_handoff.py` holds the very modules the helper
packs too.

**The carry beside the sessions: `carry.py`.** `aw code` (card G18a) carries the rest of this computer's Claude Code
beside the sessions, each part behind a switch of its own, on by default: the auto memory of each repository the VM has
a checkout of, told by GitHub origin (`claude_memory_sync`), with its one generated note; the global instructions and
`rules/` (`claude_instructions_sync`); the settings of an allowlist (`claude_settings_sync`, with
`claude_settings_sync_keys`), never a key the `claude_code` step writes (`managed`: `claude_code_settings`' keys,
`autoUpdatesChannel` and `env`); the user-scope plugins enabled here (`claude_plugins_sync`); the copied sessions'
prompt history (`claude_history_sync`, with the sessions alone); and the user-level skills, subagents, commands, output
styles, workflows, themes and keybindings (`claude_extensions_sync`). The decisions are those of
`lib/claude_vm/claude_config.py`, called as they stand (`claude_config_plan`, `claude_plugins_plan`,
`claude_config_rsync`), and the reads and the writer the helper's modules, run unchanged as the helper's verbs: this
computer's Claude Code read by `claude_config_info` through the handoff's `helper_here`, the VM's checkouts the
handoff's reading where it ran and the carry's own `git_checkouts_info` where it did not, and on the VM
`claude_config_carry`, the one writer, through `helper_there`. A `claude_settings_sync_keys` that names a setting code
never carries (`SETTINGS_NEVER`, `env` above all) is refused before anything is read (`refused`, in `code.before`). The
reads come after the handoff's; the writes after its copies: `claude-config` in `code`'s own directory (0700), looked at
first by `CONFIG_DIR` and never written through a link, nor a mirror that is one; the plan's files sent by the handoff's
`rsync` into its `mirror/`; the writer run whenever a part is on, so that what left the plan goes while it is still as
written; then, where a plugin enabled here is missing there, the VM's own `claude`, at the installers' paths alone,
asked what it has and running `plugin marketplace add` and `plugin install` under `TIMEOUT` (GNU `timeout -k 30 300`),
never with `-y` or `--accept-command`. What fails there is said, never the run's end, and so is a writer's answer of a
shape the sentences cannot read (`shaped`). The window's report says each part in a sentence of its own, with counts,
IDs, folders and setting names, never a file's content. Every command on the VM is the helper, `rsync`'s server, or one
of `COMMANDS`, run by one function (`Carry.on_machine`), which a review reads. `tests/unit/test_aw_carry.py` holds the rest:
the modules as the helper's script defines them, and through `code.window` on F30's stand-in machine each
part arriving from the test's own Claude Code, a second run writing nothing, each switch off reading and writing nothing
of its part, a file changed on the VM left, a link where the carry goes or where its mirror goes, a session left on the
VM keeping its new prompts here, a writer's answer it cannot read said, and a missing Claude Code directory here
carrying and removing nothing.

**The repository sync: `repository.py`.** `aw code` (cards G53 to G57), with `repo_sync` on, the folder it was
started in (`cli/started.py`'s source, `Asked.source`) and `--project` or `--session`, reads after the alias what a
repository sync would carry from that folder to the VM's checkout of the project (with `--session` and no `--project`,
the session's checkout, whose match the session's read made already, above), in the step `read-repo` ("read the
repo"), and writes nothing at either end: `git_sync_info` run by the helper here and on the VM (`helper_here`,
`helper_there`, [§16.10](10-guest.md)), and the decisions of `lib/claude_vm/repo_sync.py`, unchanged. The two
checkouts are matched by their origins, never by a folder's name (here any origin, on the VM a GitHub one), and a
mismatch is one line, said only where `aw` was started in another folder than this checkout; then the files to carry
are selected - every branch and tag, the changes not committed, with `repo_sync_ignored` the files git ignores, each
held to the never list (tier 0), `.worktreeinclude`, `repo_sync_exclude` and, with the branches' objects estimated,
`repo_sync_max_size`, a bound that is no size refused before anything is read. No file of the run's fleet goes: a
source that lies in its home, its state folder or its key file is one line and nothing is read further; every file and
link of the selection is asked whether it is one of them or lies in one, by its place (`paths.holds`, every link read
and each folder by its identity, [§16.9](9-fleet.md), so a hard link of the key file too), and taken out and said left,
never by a name, so a project's own `host.yml` or `machines.yml` still goes; and where one of them lies in the source,
a commit to be sent that touches it (`git rev-list -1` of the refs, not the VM's tips, on their paths from the source)
stops the sync in one line that names the home, as does a check that cannot be made; by name, the never list holds
`vault-key` and `*.age`, and a file's first bytes an age file's or a line of an age identity in its first 4 KiB, in
any case. Then, after the session copies, the step `carry-repo` ("carry the repo") carries it: the sync's directory,
`repo-sync/<folder>` in `code`'s own (0700), made by a script that refuses a link or anything but a folder there and at
its mirror `tree/`, and a link at its manifest; then this computer's
branches and tags, each named in full and none named by the VM, by `git send-pack --force --stdin` (never `git push`:
no pre-push hook, no `pushInsteadOf`) into the checkout's `refs/agent-warehouse/sent/`, a child of the run in a group
of its own as the session copy's rsync is, over the run's own ssh line (the hop among its options), every word quoted
for the shell git runs `GIT_SSH_COMMAND` through, with `GIT_SSH_VARIANT=ssh`, `GIT_TERMINAL_PROMPT=0` and `LC_ALL=C`,
to `/usr/bin/git-receive-pack` at the checkout's path, held to one plain form; then the files the read chose, those of
the changes not committed and the ignored ones,
by the handoff's `rsync -az -r --files-from=- --itemize-changes` over the same line into the mirror, each list line
`./<path>` (rsync takes a line that starts with `#` or `;` for a comment), never into the checkout, each still the
plain file of the size and time the read saw, asked just before rsync and again after it, a file changed since left
out of the apply's list, so its copy is taken out of the mirror, and said to go on the next run; then
`git_sync_apply`, run there as the account, the one writer in the checkout, with its fixed list of git verbs: given
the branches, tags, head, `--session`'s branch and upstreams, the tree (whether it may be brought, why not, and the
changes not committed: the files modified, deleted and new and each link by its target's text), and the mirror with
the files, each one's size and time as the read saw them (`stamps`), the ignored ones among them, and those gone or no
longer ignored here. The changes go all or none, read against HEAD so that they arrive unstaged and `git diff HEAD`
says the same at both ends, a file staged and never committed a new one there; none go where they hold more than
`repo_sync_max_size`, and a new file the selection leaves stays here, said. A branch moves only while the VM added
nothing to it, the checked-out one only with its tree by `merge --ff-only` or `reset --keep`, and only while its
`git status` shows nothing but what the last sync wrote and still holds (the manifest's tree): a change the VM made or
staged, even to a file the sync wrote, keeps the tree as it is, said, and NEXT STEPS' line names it; then the last
sync's changes are taken back out first, and this computer's written over it from the mirror, never over a file the
VM's git ignores that is not the sync's; one a worktree has never, a tag that differs is left; an ignored
file is taken from the mirror only as the plain file the read saw, never a copy an earlier run left, and put in place
only where the VM has no file at its path or still the sync's own (the manifest, written before any file and after),
never at a path git tracks there or through a link, and a copy is removed only once the folder it came from says it is
gone and only while it is still the sync's. What it did is said under
the report's `repository` matter by `repo_sync_said`, NEXT STEPS' line `repo_sync_next`'s by the apply's `reason`, `aw`
its program. What either step meets - a helper that cannot run, a directory for the sync's records that is not one
plain path or is a link, a send-pack or an rsync that fails (its last words), a write the apply refuses, a file it
left or could not write, an answer it cannot read - is said and the window opens. `tests/unit/test_aw_repo_sync.py` holds it: `tests/unit/repo_sync_cases.py`'s cases
that run no `git_sync_apply`, and the apply's of the branches, the tags and the ignored files, run again on the
modules as the helper's scripts define them; each refusal and each thing left said on checkouts of the test's own,
with rsync to a folder, an ignored file's every road (made, edited or tracked there, a link on its way, gone here,
left out of a run, a list line that starts with `#` or `;`, a failed rsync, the key and age files, a fleet's home in
the source) and a change's (a file changed, new, deleted, a link, staged and never committed, each unstaged there; a
file the sync wrote that the VM changed or staged, an ignored file of the VM's at its path, the bound passed, a file
changed after the read); send-pack's line through a recording ssh; and through `code.window` on F30's stand-in machine
a branch never pushed carried and checked out, an ignored document and a change not committed arrived, with
send-pack the one git command here that is no read, a second run that changes nothing, the VM's own commit left and
kept for NEXT STEPS, another repository's one line with nothing written, and a VM that cannot run the read.

**The sign-in queue: `login.py`, with Claude, GitHub and Tailscale in it: `signin_claude.py`, `signin_github.py`,
`signin_tailscale.py`** (cards G12, G12a, G12b). `aw login <name>...` reaches
every machine named at once (`reach`: `true` answered over its connection, the route's hop made sure of first, each
machine's SSH target asked of the route alone, as configure asks), and a machine stopped (`aw deploy <name> --start`
starting and configuring it), whose state was not read
(`Target.runs_unread`'s sentence, never "stopped"), running with no address, refused by the route (`routes.Refused`,
its `vm_ssh_options` say) or not answering is said, with the line that signs it in later, and failed at the end; one
with no name, which no line can name, is said by its name and VMID (`target.said`) and passed; `routes.Unusable` alone stops the run. Then, one machine
after another, never two `attend` calls at once, each provider asked (`--only`'s one, else every one built, in 2.x's
order: Claude, GitHub, Tailscale; the run declares only those, `declared`) reads that machine's state, nothing changed on it, and says it with NEXT STEPS's line; where
the provider's `wanted` says a sign-in is wanted there, from that machine's facts alone (`Facts`: each provider's state
read and how its sign-in ended, kept per machine, never one fact for the run, so that GitHub's and Tailscale's decide
from Claude's skip or answer on that machine), and a person can answer (a terminal, as `runs/ask.py`'s `terminal`
decides before the run draws, or the agents' `--attended`), its `attend` signs it in, saying each end itself; with
nobody to answer it asks nothing and starts nothing, its step skipped with "nobody to ask: run it at a terminal" (`NOBODY`),
and the state's line stays for NEXT STEPS. A failure, of a read or
an `attend`, is caught, said with the line that retries it and kept (a state that read the machine and fails it with a
sentence of its own, `login.Failing`, as `attend` says an `Ended`'s, is kept as it said it); the run goes on to the machine's next sign-in and
the next machine. A person's Ctrl-C at a prompt stops the run (130): no machine's turn begins after it and no work
after the sign-ins runs; a machine that had its turn ends with what it did, the one stopped at its prompt and those
after it cancelled. Once the last prompt is answered the route's hop is made sure of again, and each provider's `after` runs
the work a sign-in leads to on every machine it signed in, at once: Claude's is Remote Control's step
(`guest/layer2/remote_control.py`), whose failure is said with the `aw deploy <name> --tags claude_code` line that
starts it; an `after` that raises fails its machines, never the run, each said with the `aw deploy <name> --only
configure` line that does the work again. Each machine's end comes last: failed where anything of it failed, every failure in its why, so that `login`
exits 2 (EXITS' failed) only once every machine had every turn. `queue(..., in_deploy=True)` is the same queue for
`deploy` (the whole chain composes it), whose `raised()` gives only the work after a sign-in, never a failed sign-in or a
machine not reached. `aw login` with no name reads every machine the pool holds at once, nothing asked or started, and
fails a machine it could not reach or whose read broke ("could not read how it is signed in"), a stopped one, one whose
state was not read and one with no name each said and passed; it takes no lock (16.8).
A provider is `Provider`'s shape, made by `providers(only, host=..., route=...)` with the run's host and route, its
`name` the value of `--only` and its NEXT STEPS matter: `state(target)`, `wanted(target, facts)`, `attend(target)` and
`after(targets)`, where a `Target` carries the machine's step Context and its `fleet.Target` (`vm`: record and VMID).
Claude's state is `claude auth status` and settings.json as Remote Control's step reads them (`auth`, `in_the_way`): not
installed, with the line that installs it; signed out, wanted unless the vault's Anthropic API key makes it needless; signed
in, said with the account and whether Remote Control can use it. Its `attend` is `guest/signin/claude.py`'s `start` and
`attend` (16.10). GitHub's (`signin_github.py`, card G12a): its state is gh's as layer 2 reads and reports it
(`guest/layer2/github.py`), a sign-in wanted where `guest/signin/github.py`'s `due` holds, its line then
`aw login <name> --only github`. How the device flow goes on a machine is `decided` from that machine's facts alone, as
2.x's sign-in plays decided (gone with K24) but in one case: started where Claude was not asked in the run (`--only
github`), or where `github_login_auto_start` is on and Claude's sign-in there was not skipped; held back, said with the
line that starts it, where it was skipped; with the setting off, asked first at the terminal, Enter starting it where
Claude signed in there and y elsewhere, a Ctrl-C at the question ending the run (130). The one case: a Claude sign-in
that failed after a code was entered asks with y, where 2.x's Enter started it, since a machine's facts keep how its
Claude sign-in ended and not whether a code was entered; y is the safer default. Tailscale's question does the same. With no terminal to ask at it is not asked, and
with no one who can be given the code (no terminal that shows it, no caller's `show`, `login_desktop` off) not started;
each said with its line. Its `attend` is that module's `attend` (16.10), handed the run that asks the eleventh's
question and the pool for GitHub's ten (`counted`: every machine of the pool by name, its runner Target asked of the
route one machine at a time, the sentence of why a running one has none (no address yet, the route's refusal, no
name), the sentence of why its configuration or state was not read (`runs_unread`), since a member not read reads as
stopped, `None` where it is stopped, a running one whose record alone was not read by that sentence (`unread`), Proxmox
having said whether it runs; a member with no name, and one the read left out by name (`Requested.left`), under its
name and VMID (`target.said`), each counted once, the line that left it out where it runs; and the fleet's machines on
its other hosts, the owner's answer of 2026-12-02 (card G12d): `fleet.elsewhere` lists each other host's pool once with
that host's own token, judging no ownership, and each VM its listing does not call stopped is counted as unread, keyed
by its name and VMID as `target.said` says them, `<name> (VMID <n>) on <host>`, so that two of one name are two, its
host's why (`ELSEWHERE`) said once in the line for all of them; and a host that cannot be opened or listed counts as
one possible login, whatever it runs, keyed `<host>'s machines` and named in the question's line with why
(`UNLISTED`); read once a run). A caller's `show` (`GitHub(host, route, show)`) takes the line with the code;
`providers` gives it `runs/detached.py`'s `handed()`: none at a terminal, and in a run the agents' server started, the
writer of that line to the descriptor the server handed it (card I8, 16.3 and 16.8), so that the agent is given the
code in its tool's result, the wait that follows saying `handed` in the record so that the server shows that line at
that wait alone (card I8a). A line that descriptor does not take (the server gone) fails the sign-in, said with its
line. Its `after` runs configure's `github_projects` steps, gh's step and the clones
(`guest/layer2/clones.py`), on every machine it signed in, at once, after the last prompt, so that private repositories
arrive in the same run with the token gh stored at the login; a failure is said with the
`aw deploy <name> --tags github_projects` line that does it again, and raised inside `deploy` too. A machine signed in
before the run is not cloned by `login`: configure clones it.
Tailscale's provider, `signin_tailscale.py` (cards G12b, G12c), reads each machine on a step Context of
its own without the store's `tailscale_auth_key`, which a sign-in never sends, told only whether one is filed and whether it is an OAuth client's
secret (the run-set flags `tailscale_key_filed` and `tailscale_key_client`, the key's kind alone), so that its line says
the key is held back from a VM that joined before, and a client's secret with no tags refused, as configure's does: its state is the join's report
(`guest/layer2/tailscale.py`'s `read` and `reported`), wanted where the web login would sign the machine in
(`guest/signin/tailscale.py`'s `possible`). A login the state finds (signed in, a login expired by hand, a sign-in under
way) is written to the VM's record where the run's read gave an Owned (a named run; a bare `aw login` writes nothing),
as 2.x's role recorded every login it found, and a write that fails fails the machine as a failure to record, never
as a failed sign-in: `UNRECORDED` with the `aw deploy <name> --tags tailscale` line that records it, as `attend` says it
(`login.Failing`). Its `wanted` decides from that machine's facts: with `--only tailscale`
the web login starts; after Claude's sign-in, never where that was skipped (said, with the `aw login <name> --only
tailscale` line, NEXT STEPS's in place of the report's where the machine is merely signed out), by itself where
`tailscale_login_auto_start` is on, and where it is off asked first, Enter going where Claude's signed the machine
in and `y` alone elsewhere, nothing started where there is no terminal to ask at. Its `attend` is
`guest/signin/tailscale.py`'s (16.10); a login seen there, or a sign-in under way, is written to the VM's record as
configure writes it (`configure.joined`, by `configure.record_joined` under its Owned, which only adds to the join
field), never read back from the machine, and a write that fails fails the machine with the `aw deploy <name> --tags
tailscale` line that records it. No work follows it. Each named VM is held by `claims.stand_back` first, as above.

**A listed machine signed in as a VM is, less the fleet's Tailscale key: `login.py`'s `deciding`** (card J10). `aw login
<machine>` is no longer refused by `fleet.listed_refusal` (`--host` beside one still is): its lock is the machine's,
`(fleet.LISTED, name)`, its route settled with no hop where every name is listed, and before anything is read of its
sign-ins `deciding` reads each listed machine's marker (J5's read, as `adopting` does, from `requested(...,
change=False)`) and decides it (`adoption.decide`, `plain`, or `agent` for an agent's tool): a login changes a machine
and adopts none, so only a marker of this fleet's lets it in, and every other marker refuses it with J6's sentence and
the `aw deploy <machine>` line, its end failed; one not reached is said with the line that signs it in later. The run's
changing read keeps what that decided (`adoption.kept`), and its status, where the queue's is done, is `run_exit` of
the decisions (3 for a refusal, 2 for one not reached). The queue reaches a listed machine as configure does, never
asking whether it runs, under its own settings (`configure.listed_settings`: `machines/<name>` and the run's) and with no
host's flag in its lines (`listed_refusal`'s line for `--host` beside one keeps `--only`); the bare `aw login` reads the
pool's VMs alone. In `deploy`'s chain an adopted machine that configured goes into the same queue after the VMs', and
one whose configure failed does not; the opening counts each machine's pages by its own settings and the secrets it is
handed (`_own_pages`), which hold no Tailscale key; where the sign-ins' read is refused, the line that signs in later
names the VMs with the host's flag and each machine with none. GitHub's count of the ten device-flow logins takes in
every machine machines.yml lists, by a read that changes nothing (`requested(..., change=False)`, which needs no
decision), each under a key no VM's name can take (`MACHINE_KEY`; a VM of the machine's own name kept apart from it when
it signs in), read as a running one (its gh's kind of login), one not reached, or every name where that read is
refused, counted as unread, so that an eleventh flow is asked and the login GitHub would end is said, a machine's among
them. Where machines.yml itself cannot be read, the number is not known (`UNCOUNTED`), and every flow is asked first.
On a machine Claude's sign-in is F16's held `ssh` child as its account, GitHub's the device flow or the store's token,
and Tailscale's the web login alone (16.10); the record a VM's web login writes has no place on a machine, whose join is
its marker's alone. `tests/unit/test_aw_machine_signins.py` holds it.

**What the engine writes on this computer: `controller_writes.py`.** One row a place the new engine writes outside the
checkout, in the form of 2.x's list, which K26 deleted: where (as a person reads it, or the function of
`fleet/paths.py` that gives it), what, who, when, what takes it out, the setting that moves or turns it off, and its
sources, the engine's files that make the write; a write no card has built yet names its card and no source. Data alone.
`tests/unit/test_aw_controller_writes.py` finds each row's write where the engine makes it by its own spelling, and
scans every file of the new engine for a write (a file written, replaced, created, appended to, a folder, a scratch
file, a link): one that is the source of no row fails, so a card that writes somewhere new adds its row in the same
commit. The security model's table and the session notes are written from it, and the test holds `CLAUDE.md`'s group
to name each of 2.x's rows.

**What a run says, and NEXT STEPS: `report.py`.** `say(run, machine, matter, text, line)` is the one way a workflow or a
layer-2 step tells a person something: it emits the `report`, printed above the region and kept for the summary, and
straight after it the `next` record of that machine and matter, the line while something is left and `""` once nothing
is, which takes back a line an earlier report of the same machine and matter left. So NEXT STEPS is recorded by each
report and never read off what was said, as 2.x's report tasks recorded theirs for its callback. The machine is its
identity, or a VM's stand-in key until its join, or none for the
run's own; the matter is one of `run/next_steps.py`'s `MATTERS`, 2.x's and the engine's own, which no report of 2.x's
records, each at a named place (`fleet`, `route` and `template` after `init`'s two, `configure` after `vm`, `aliases`
after
`configure`), so NEXT STEPS keeps 2.x's lines and their order. The line is the printer's whole line, or a sentence `said` writes, made by
the caller with the host's flag, so that with more than one host it ends `--host <name>`, and handed on whole: one line,
never a form. The run's model folds the records in that order and the run's end prints them after the summary, which
leaves them out, under NEXT STEPS ([§16.8](8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run)). Where `status/lines.py`'s words name the program, its name is the parameter
`program`, which every caller gives: `aw`. `tests/unit/test_aw_report.py` holds it: a
syntax-tree scan of `engine/` and `guest/` for a `report` or `next` event emitted any other way; a configure of two of
the stand-in machines printing a summary line each and the NEXT STEPS block in that order, each line ending with its
host where the fleet has two; and the order of the engine's matters beside 2.x's.

**The agents' server registered: `mcp.py`.** `aw mcp` (card I6) registers the
agents' server over the program, `tools/mcp` (16.3), the entry for a checkout and for a release alike until H14 gives
the installed program an entry of its own, through Claude Code's own command line, `claude mcp add
--scope user --transport stdio agent-warehouse -- <python> -I tools/mcp <arguments>` (local scope, that one
project's, with `--project-dir`, from its repository's root), and the product writes nothing in `~/.claude.json`
itself. Every value the server needs is an argument of the registered command, never an environment variable, which a
project's `.claude/settings.json` could set: 2.x's (the checkout, the interpreter `aw` runs on, `just` and `uv`, the
shell's `PATH` and `HOME`, and where set `XDG_DATA_HOME`, `CLAUDE_CONFIG_DIR`, `--attended`, `--any-branch` and
`--browser`) and the server's own (the program as `--program`: a checkout's launcher, a release's `tools/aw`, the fleet's folder and its state folder, and where
given `--vault-key-file`, and the terminal's config and state folders where they are not their defaults, as
`fleet/paths.py`'s `installed` gives them).
`--vault-key-file <path>` names the file that holds the vault's key, `~` taken as the home, and is refused where it is
not a file; the server gives it to each run as `AGENT_WAREHOUSE_VAULT_KEY_FILE` (16.9), and one exported in the shell
at registration is read for nothing. Its checks are 2.x's, in 2.x's order and in `aw`'s words: a folder for
`--project-dir`, `claude` on `PATH` (but for `--show`), the MCP SDK in the interpreter's environment (refused naming
`aw install`, and in an installed program `aw install --version` of its own release, which syncs the group back to a
release installed `--without mcp`, 16.3), Claude Code
2.1.309 or later, a checkout on `main` with no tracked change unless `--any-branch`; and
one changed: where a run with no terminal could not open the vault (16.9's `vaultkey.open`, with `--vault-key-file` as
its one override), it registers nothing, in one sentence that says the store's own and names `--vault-key-file`. A
release (`release.json`, `fleet/paths.py`'s `kind`) is a clone of its tag, its HEAD detached: it registers with no
branch check, the server's branch guard (16.3) passes it by, and `--any-branch` is refused from it, with nothing left
for it to allow, in a sentence that names `aw mcp` without it. From the release the link `current` names (`install.py`'s,
16.3), what is registered names that link wherever it would name the release's folder (`_named`): the interpreter, the
entry `tools/mcp`, `--checkout`, `--python` (the release's own `.venv/bin/python`, the one `aw mcp` runs on) and
`--program`, its `tools/aw`, which the server starts on that Python as `~/.local/bin/aw` does, never the launcher; any
other release, run by hand, registers its own folder. So the registration follows the release `aw install` makes current
with no step of the person's and no read of Claude Code's configuration: Claude Code starts the server anew for each
session, the server resolves `current` once at its start, as `~/.local/bin/aw` does (16.3), and a session started after
an install runs the new release while one already running keeps its own, whose folder is kept. The other way, a
registration that names the release's folder and an `aw install` that says to run `aw mcp` again, would leave every
server on the old release until the person did, and would have `aw install` ask `claude mcp get` what was registered
(`tests/unit/test_aw_mcp_register.py`). A registration of the name is replaced, the entry read
back with `claude mcp get`, and Claude Code's permission rules printed with `aw`'s commands, `aw` however it was started
(`printer.as_aw`, 16.2), since an agent in another project types `aw`, never `./aw`; `--show` prints the command and an
entry for Claude Desktop and registers nothing, `--remove` takes the entry out; neither opens the store, so `--show`
prints the entry whatever the vault's state (its other checks stand), and only an add is refused where a run could not
open it. `tests/unit/test_aw_mcp_register.py` holds it against a stand-in
`claude`, each refusal by its sentence, starts the server from the recorded command, runs a changing tool's call from a
registered release past the guard and refuses one from a checkout off `main`, and prints the rules for `aw` from `./aw`.
