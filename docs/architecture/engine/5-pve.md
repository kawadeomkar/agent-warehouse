# 16.5 `pve/` — the typed Proxmox client and the one table of privileges

`lib/claude_vm/pve/` is where the typed client of the Proxmox VE API goes, with the one table that names each call's
privilege, which `init` grants from and the permission check reads, the wait for a started VM's address, a VM's
record as the text of its notes, and the one rule of what is the fleet's, with the type every write of a VM takes. It
imports `vendors/` for its one HTTPS transport,
`schema/`, `secret.py` and, of `lib/claude_vm/`'s own modules, what `REUSED` names: `trust` for the anchor's context, `proxmox` for
its parsers as they stand, `checks` for the names Proxmox gives, and `text`. It imports nothing of `engine/`, `cli/` or
`control/`, and no pydantic. It is the one folder that reads the API, beside `lib/claude_vm/proxmox.py`'s parsers.

**The pinned connection: `pin.py`.** The token goes only on a connection whose certificate verified against what the
host keeps, before a byte of the request is written. A host keeps one of two things, which `init` works out and keeps.

- **An anchor file**, its node's own certificate or its CA, which is then the context's only source of roots.
  `context(anchor_pem)` makes that context with `trust.anchored_context`, the one way a context is made from a
  certificate the host gave: the name the API was reached at checked, and the flags the standard library's ready-made
  context has (strict, and a partial chain, so that the node's own certificate is an anchor of its own), set by hand.
  So a CA with no `keyUsage`, as Proxmox VE 8 made one and VE 9 did before pve-cluster 9.1.8, is no anchor, and such a
  host's anchor is its node's own certificate.
- **No file**, where the host's certificate verifies against the computer's certificates, the vendors' (16.7):
  `certifi`'s list, with the file the setting `tls_ca_file` names added to it.

Where the anchor is the node's own certificate, its SHA-256 fingerprint as it was recorded is held too: `check(expected)`
is the function the transport's `peer_check` calls with the certificate the server presented, and a certificate that is
not the recorded one is refused there, with nothing sent. `kept(anchor_pem, fingerprint, tls_ca_file)` gives a `Pin` of
the three, the context, whether it is an anchor's and the fingerprint, and refuses a fingerprint with no anchor beside
it, or one that is not one as `openssl` prints it.

- **The certificate is always checked**: no context checks nothing, and none can be asked for. **Its name is checked
  but where a fingerprint names the certificate.** With a fingerprint recorded, `kept`'s context has `check_hostname`
  off, whatever the anchor, a CA's included: the anchor still verifies the certificate, and the peer check holds it to
  the one certificate recorded, which says more than a name could, so a host reached at an address its certificate
  does not name, a tailnet's or a forwarded port's, is reached through its node's own certificate. With none, an
  anchor and no anchor keep the name checked, since each verifies any certificate it signed. So a `Pin`'s context,
  where a fingerprint is recorded, checks no name of itself: the fingerprint's check is `transport`'s, handed beside
  it, and nothing but `pin.py` reads a `Pin`'s context (`tests/unit/test_aw_vendor_trust.py`). A `Pin` keeps it under
  the private name `_context` and as no field of the dataclass, so no `astuple`, `asdict`, `repr` or class pattern of
  one holds it, a read of it elsewhere is a private name read off another object, and a run's own `context` is none of
  these. A `Pin` is equal only to itself.
- **No session's keys are logged.** Each kind of context is made by hand - `trust.anchored_context` as the
  vendors' `context` is - so that neither opens the file `SSLKEYLOGFILE` names, as the standard library's ready-made
  context does as it is made, with OpenSSL's header, unless Python ignores the environment: a path that cannot be
  opened would refuse the client, and a FIFO nobody reads would hold it. `context` sets `keylog_filename` to none on
  both kinds too, so no key of the one connection that carries the token is ever written, however Python was started
  (typeshed declares it a `str`, which `ssl` takes `None` beside, so that line silences Pyrefly's `bad-assignment`).
  `transport(url, pin, proxy)` makes the one connection a token goes
on, so `pin.py` alone hands the transport a check of the peer (`PEER_CHECKS`), and it touches neither `http.client` nor
a socket. It reads no setting and no variable: the anchor's text, the fingerprint, `tls_ca_file` and the proxy, which
`proxy.choose` works out for the API's address as the Proxmox calls take it, are its caller's.

**The client: `client.py`.** `Proxmox(url, pin, token, proxy)` is the one class that sends the engine's token to
Proxmox, and the only place the new engine writes the `PVEAPIToken` header. The `Token(id, secret)` is the engine's one
token on the fleet's pool, `user@realm!name` and a `Secret`, handed to the transport as parts of the header's value and
revealed there alone. No method returns it, and no error says it: where an error quotes Proxmox's words, the token's
secret is struck from them first (`Secret.struck`), as they came and again once made plain, and before they are cut,
so that a host, or a proxy the computer's certificates trust, that echoes what it was sent has none of it said.

- **The first request is `GET /version`**, asked until a client has it. A host below Proxmox VE 9 is refused, `TooOld`,
  with a sentence that names the version found, before any other request goes, and every later call says so again
  with nothing sent. No lock is held across the request, so a call made while another asks it waits for nothing but
  its own request, within its own deadline: two first calls at once, two VMs' first polls, may each ask it.
- **What an answer is, by its status alone.** A 401 or a 403 is `Denied`, never by its words, since Proxmox names a VM
  in its reasons ("VM 4013 is not running"); a workflow stops at it, since it holds for every VM. Proxmox VE 9.2 says
  `401 Authentication failed!`, its body empty, for a wrong, expired or regenerated secret and for a user disabled or
  past its own `expire`, and `401 No ticket` for no token. A check made in a task, a resize's
  `Datastore.AllocateSpace`, is taken at the call and ends the task `403 Permission check failed (<path>,
  <privileges>)`: `follow` reads those words as `Denied` too, naming the path and the privileges (`IN_TASK_DENIED`).
  A 3xx is an answer, never followed, and so is every other status but a 200: `Refused`, with its status and Proxmox's reason, the status
  line's words that the transport's `Answer` carries, made one line of plain text. A 200 that is not Proxmox's JSON, or
  lacks what its record cannot be without, is `Malformed`. The transport's own errors pass as they are.
- **A certificate that is not what the host keeps** - the transport's `Untrusted`, anchor or none, and the pin's
  refusal of another fingerprint - is `Unverified`, with nothing sent and nothing tried again without the check. Its
  remedy is told by OpenSSL's verify code (`Untrusted.code`, kept as its `code`), never by its words. A certificate that
  does not name the address it was reached at (`MISNAMED`, codes 62 and 64) is an address to change: the sentence
  names the address the host's record gives, and the node's own name on a tailnet, or the node's own certificate kept
  by `aw init`, held to its fingerprint and not to a name. A certificate out of its dates is said so: one that has
  expired (`EXPIRED`, code 10), or one that issued it, is renewed on the host, and where the host keeps an anchor `aw
  init` then reads the new one and asks before it keeps it; one not valid yet (`NOT_YET_VALID`, code 9) means a clock
  is behind, this computer's, whose time now the sentence says, or the host's when the certificate was made. The
  client cannot say the certificate's own dates: a refused handshake hands it none. Any other refusal names `aw
  init`, which reads the host's own certificate and asks before it keeps one as the host's anchor; where the host
  keeps none and the issuer is
  unknown (`UNKNOWN_ISSUER`), a root of the person's own in `tls_ca_file` comes second, never alone: the root of a
  Proxmox host's certificate is almost always the host's own CA, whose key is on the host, and a root added there is
  trusted for every vendor too.
- **The reads**, each returning a frozen record of `answers.py`, built by a plain parsing function there:
  `resources(kind)` (`/cluster/resources` of a `vm`, `storage` or `node`: Proxmox's schema takes no `pool`, which its
  answer names but a request may not ask for, and no row reads the SDN's zones), `pool(poolid)` (its comment and
  members), `config(node, vmid, nic, deadline)` (with its `digest`, its identity, the SMBIOS UUID, through
  `proxmox.smbios_uuid`, the MAC of `nic` through `proxmox.net_mac`, and `agent`, whether its `agent` key turns a guest
  agent on, read from either form: `1`, `enabled=1,fstrim_cloned_disks=1`), `current(node, vmid)` (the VM's own state
  now), `cloudinit(node, vmid)` (each cloud-init value as the VM's cloud-init drive holds it, beside the pending one
  Proxmox's next start writes, `VM.Audit`: init --rekey's, read in the shape Proxmox documents and unconfirmed on a
  real host), `next_id()`, `node_status(node)` (its CPU threads and memory, for a VM's size: `Sys.Audit` on the node),
  `task_status(node, upid)` and `task_log(node, upid)`, `clones_running(node, source)` (this token's own running
  clones of source, which need no privilege), `storages(node)` and `bridges(node)` (as `init` asks them
  them), `permissions(path)` (the token's privileges at an ACL path), and `read(path, query, deadline)` for `status`,
  whose every read goes by it. A listing's status is the one the cluster last polled, up to ten seconds old, and is never read for what the
  same run changed: `resources`' docstring says so and names `current`.
- **Proxmox's loose JSON.** 0 and 1 for booleans, numbers sent as strings and keys that come and go by version are read
  as they come; what a record does not name is kept as it was sent, frozen, a mapping read-only and a list a tuple. An
  answer nested deeper than `MOST_DEPTH` (100), which no answer of Proxmox's is, is `Malformed`, never a
  `RecursionError`: `json.loads`, in C, lets one reach past Python's recursion limit.
- **"Gone" is no error of the client's.** A read of a VM that is not there is `Refused`, Proxmox's 500 naming its
  configuration's file: a workflow knows a VM is gone from `resources("vm")`, never from those words. The host's words
  for what is not there are kept as constants beside the refusals, read through the client by the workflows that say
  them, each as Proxmox VE 9.2 said it in experiment 6: `NO_POOL` (`500 pool '<pool>' does not exist`), `NO_CONFIG`
  (`500 Configuration file 'nodes/<node>/qemu-server/<vmid>.conf' does not exist`, for a token with `VM.Audit` on
  `/vms`; a token without it is `Denied` for that VM, as for one outside its pool, so that nothing takes a VM for gone
  from a `Denied`), `NO_HISTORY` (a new VM's `rrddata`, `500 RRD error: ...: No such file or directory`: no history yet)
  and `ALREADY_RUNNING` (a start of a running VM, taken at the call and failed in its task, `VM <vmid> already
  running`, the start a lost run sent).
- **Held before anything is sent.** Every name and ID that goes into a path is held to the form Proxmox gives it (a
  node, a pool, a VMID from 100, a UPID, an ACL path, a network card, a path below the API with no `.` or `..` part
  and no query), so that none can reach another path or a query; so is every value a write sends (a VM's name, a disk
  and its size, a tag in Proxmox's own format, `PVE_TAG`, either case, so that a person's tag a VM carries, which a
  case-sensitive tag style keeps as written, is sent back as it was; a digest, `DIGEST`, exactly 40 lowercase hex characters,
  the schema's `maxLength: 40`, which `answers.config` reads a configuration's by too). The engine's own tag (the
  setting `vm_label`, which `record.label` holds, and a build VM's) is `TAG`, lowercase alone, since Proxmox reads a
  tag back lowercased under the datacenter's default tag style, so a tag the engine writes is the one it reads back.
- **The writes, each sent once.** The transport sends no request but a `GET` twice, and one that left with no answer is
  its `Unknown`, passed as it is: a workflow settles it by reading the VM again, never by sending the write again.
  `clone(node, source, newid, name, pool, full, storage, description)` clones into the pool, a full clone by default,
  with the notes given; `resize(vm, disk, size)` grows a disk, never shrinking one; `start`, `shutdown` (with its
  `timeout` and `force_stop`), `reboot`, `stop`, `to_template(vm)` and `delete(vm, purge=False)`, which sends
  `destroy-unreferenced-disks` alone: it takes the disks its configuration no longer lists but that carry its VMID
  too, as 2.x's role did, and nothing outside the VM, so Proxmox leaves the host's backup jobs, replication and HA as
  they are and refuses to delete a VM a person put under HA or replication, as it refuses any deletion of one. `purge`,
  which would take the VMID out of each of them, is sent only where a caller asks for it. Each write of a VM the fleet
  has - its configuration's, a resize, a start, a shutdown, a stop, a deletion - takes the VM as an `Owned`, which the
  one check alone makes (`ownership.py`, below; and for a golden image's, `built` and `aged`, an `aged` one taken by a
  deletion alone, and by a stop on the way to it where it is no template), and refuses anything else, a target a read gave above all, before
  anything is sent; a clone, which makes a VM from a template at a VMID none holds, does not. Each holds the VM at the
  `Owned`'s VMID to the `Owned`, since between the read ownership was decided on and the write that VMID can be another
  VM's (a VM deleted and another cloned there): `write_config` sends the `Owned`'s own digest (below); `edit_config`,
  `resize` (which sends that read's digest too), `start`, `shutdown`, `reboot` and `stop` first read the configuration and hold
  its SMBIOS UUID to the `Owned`'s; and `delete`, since Proxmox's `DELETE` takes no digest and cannot be undone, holds
  its SMBIOS UUID and its digest: another VM at the VMID now, or before a deletion a configuration changed since the
  read the VM was owned on, a stop that applied pending changes among them, is `Changed`, with nothing sent, and the
  workflow owns it again from a read made after. `edit_config`, `resize`, `start` and `reboot` take the run's `stop` too
  (`Context.stopping`, as `follow` does), asked once that read is made and before the write is sent: where it is set,
  a Ctrl-C during the read among them, the call is `Unsent`, with nothing sent but the read (card G31). A conversion to
  a template is made on a `Building` alone, a build VM
  of the asking run's own (`ownership.py`'s `building`, below), and holds its SMBIOS UUID and digest as a deletion does,
  for the same reasons; nothing else is ever made a template. Each write answers a `Task`
  (its node, UPID, kind and VM; a clone's, the new VM's, with its `source`). A clone whose answer was lost is `Unknown`
  with the clone perhaps running at `newid`, its configuration locked `clone` until its worker ends: `clone`'s docstring
  says it is settled by reading `newid` again until that lock is gone, never by a clone under another VMID before then.
  No write changes a pool: a new VM joins the fleet's pool through its clone's `pool`. The VMID to clone onto, the record's text and any sequence of calls are the
  workflows' (16.4), not the client's.
- **Every write of a VM's configuration sends `digest`.** `write_config(vm, changes)` is one `PUT`, synchronous,
  that sends the digest of the read `vm` was owned on and takes none of its caller's: Proxmox writes the changes only
  while the configuration is still the one whose digest the write sends, in the call itself and under the VM's lock, so
  a `POST`'s window, a check at the call and the write in a task that a write made between them fails, never opens, and
  nothing is written to a VM that took the VMID since. A stale digest is `DigestMismatch`, nothing written, a second
  `write_config` of one `Owned` among them; `edit_config(vm,
  edit)` reads, holds what it read to the `Owned`'s SMBIOS UUID (`Changed` where another VM holds the VMID now), applies
  `edit` to it, writes with that read's digest, and on a mismatch reads and applies again, `EDITS` (three) times at
  most, then raises, saying another run may be changing the VM (a provision and a configure add their line to run
  again). `changes` holds only the keys the table's rows for the
  write cover (`privileges.keys`), each under the row of the privilege Proxmox checks it with (qemu-server's
  `check_vm_modify_config_perm`): a key outside them, a network card's or `startup` above all, is refused before
  anything is sent, and needs its row first. Tags are a list, sent comma-joined, and read back through `proxmox.proxmox_tags`, which takes
  both spellings; `sshkeys` is the keys' text, sent percent-encoded whole, as Proxmox's format wants it, and read back
  as Proxmox keeps it, encoded. The rule is held where every write passes and by what was sent: the client's
  `_request`, which every request goes through, refuses a `PUT` or a `POST` to a configuration's path whose form holds
  no `digest` of the form Proxmox gives one (`DIGEST`) before anything is sent - an empty one among them, which
  Proxmox reads as none - and every test of the new engine that runs the fake
  (`harness.fake_fleet(engine=True)`) ends by reading the fake's request log, failing where a `PUT` or a `POST` of the
  client's user agent to a configuration's path carried none. Before either, `_request` refuses any path that holds a
  `%`, a `?` or a `#`, whatever its method, naming the character and no value, with nothing sent: Proxmox ends a path
  at its first `?` or `#`, decodes the rest whole and drops one last newline, so `.../config%0A`, `.../config?x=1` and
  `.../config#x` would each reach a configuration's write, and no path the client builds needs one. A path is sent as
  written, never escaped, but for one last segment a caller names apart (`last`): a storage's volume ID
  (`storage:content/name`, held to `LAST`), which a file's removal sends percent-encoded as one segment (`storage.py`,
  below). Both lines read a path by one function, `_config_path`, as Proxmox reads it (ended at its
  first `?` or `#`, decoded whole, one last newline dropped, then its trailing `/`s), which the fleet's end and the
  syntax-tree scan call too.
- **Proxmox's refusals of a write, typed.** Proxmox answers each with a 500, at the call or in the write's task, so its
  words tell them apart, one function reading both (`_refusal`), each held equal to the fake's constant and to what a
  Proxmox VE 9.2 host said in experiment 6 (VE 9.2.21, 2026-11-22). `DigestMismatch`, `checksum mismatch (file change by
  other user?)`: at the call for a `PUT` of the configuration, the client's one configuration write; in the task for a
  configuration `POST` or a resize whose digest is stale by its task's end. `Locked`, `VM is locked (<lock>)`: at the
  call for a configuration write, in the task for a start and a resize, each taken at the call; and `file`, where the
  VM's configuration file was held longer than its task waits, which the host gave a clone's new VM one second and a
  power task ten: a shutdown or a stop sent within seconds of a start's end can fail so, and is sent again by the
  workflow that sent it, never by the client, which sends a write once - from a clone, its source's, at the call and in
  its task. A clone's `Exists`, whose VMID is taken, at the call (`unable to create VM <newid>: config file already
  exists`, also where the token cannot see the VM there) or in its task: the loser of two clones racing for one VMID
  fails after a second on the new VM's file lock, never with "already exists", and the VMID is the winner's either
  way; the third sentence, a container's or another node's VM's, was not on the host and stays the source's reading
  (`create_and_lock_config`). A clone's UPID names its source's VMID, not the new VM's, so `answers.task` takes the
  new VM's from the call, never from a UPID. On `Exists` the workflow asks for the
  next free VMID again, and nothing is ever deleted at the VMID asked for, which on a host would be the VM of the run
  that came first. The new VM is proved by reading its own configuration once its task has ended, never by an ID a call
  returned. The engine's own clone joins the pool only when its task ends, so until then a write to it is `Denied`.
- **A task followed to its end.** `follow(task, deadline, stop)` polls the task's status in one loop, its pauses
  growing to a second, within a deadline of its kind (`DEADLINES`: 2.x's waits, 600 s for what the 2.x `proxmox_vm` role
  followed, 300 for a conversion, 120 for a resize) or the one given, and never longer: each poll is held to what is left
  of it. A task that ended `OK` is a success, and so is one that ended `WARNINGS: <n>`, as Proxmox counts it and
  `community.proxmox` takes it: its worker logged a warning and went on (a person's template with `iothread` on another
  controller logs one at its start). Its status then holds how many (`warnings`) and the last lines of its log
  (`lines`), for the workflow to say. A task still running at the deadline is `TaskTimedOut`; one that ended otherwise
  is `Exists`, `Locked`, `DigestMismatch` or `Denied` as above, else `TaskFailed` with Proxmox's error and the last
  lines of its log, each one line of plain text. `TASK_ENDED` names those five, every refusal `follow` reads from a task's
  end: a workflow that tells a task that ended, refused, from one whose end is not known (`destroy`'s deletion, its
  stop's paused units and its start's, `golden`'s build VM) takes `TASK_ENDED` for the first, never a list of its own. The log is read once the task has ended, each page held to what is left of the same deadline and
  `stop` read before it, and it never decides the outcome: the task's end is Proxmox's answer, already read, and its
  lines a courtesy. Where they cannot be read in that time, a read of them fails, or the run stops, a success is
  returned with no lines, and a failure is `TaskFailed` with none, whatever stopped the read; lines read before then
  are not the last, and none is kept. `Stopped` is only for a task left before its end: once a status read says the
  task ended, `follow` says how it ended. A poll that fails while the run
  goes on raises its own error - the transport's `TimedOut`, where one poll had no answer within its read's wait with
  time still left, its `Unreachable`, or the client's - and the task may then still run on Proxmox: the workflow
  follows it again by the `Task` it holds, or reads the VM. `stop` is the run's
  `Context.stopping` ([§16.8](8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run)), a `threading.Event`, since a workflow calls the client in a thread: it is read before each
  poll and waited on in place of each pause, so once the run stops, at a Ctrl-C or wherever it is to end, `follow`
  raises `Stopped` within a pause's first moment, never asking again, and the task, left before its end, may still run
  on Proxmox, which `Stopped`'s sentence says with the task's kind and VM; a poll already sent is never cut by the
  stop, and ends within its own limit. One that the run's stop made fail - its client closed under it, whose transport
  then sends nothing more, the poll cut or its transport found closed, each the transport's error marked `closed`
  (16.7) - is `Stopped` too, its cause kept. Any other failure is the poll's own and raised as itself, though the run
  has stopped: the transport's `Unreachable` or `TimedOut` of the network's making, and a refusal, `Denied`,
  `Unverified` or `Malformed`, which says what the host said and which `Stopped` would hide. A phase that must finish,
  a deletion inside a shield, passes no `stop`, and is followed to its end.

**The one table of privileges: `privileges.py`.** `CALLS` is a literal tuple of
`Call(name, method, route, privilege, on, keys)`: one row for each privilege of each call the engine makes, its route
below `/api2/json` with each name in braces (`/nodes/{node}/qemu/{vmid}/config`), and `on` the kind of ACL path Proxmox
checks it on - `vm` (`/vms/<vmid>`, which a member of a pool also takes from the pool's roles), `new` (`/vms/<newid>`,
the VM a clone makes, named by its `newid`), `pool`, `storage`, `bridge` (`/sdn/zones/localnetwork/<bridge>`) or `node` -
or no privilege and no kind for a call that needs none (the version, the next VMID, the token's own permissions). A
call that needs several privileges has a row for each, and needs every one. The rows are Proxmox VE 9's names alone,
read for each call from Proxmox's source and corrected by what experiment 6 found on a Proxmox VE 9.2.21 host on
2026-11-22 (below). A row says what Proxmox checks, in the three shapes its checks take:

- **Either of two privileges.** A row's `privilege` may be a tuple of alternatives, any of which suffices: a node's
  storages take `Datastore.Audit` or `Datastore.AllocateSpace` (pve-storage's `check_any`; a storage's disks take
  `Datastore.Audit` alone, below), a node's bridges `SDN.Use` or `SDN.Audit` (pve-manager's `check_sdn_bridge`), and of
  a configuration's keys `nameserver` and `searchdomain` `VM.Config.Cloudinit` or `VM.Config.Network`, and each command
  of the guest agent's the engine sends `VM.GuestAgent.Audit` or `VM.GuestAgent.Unrestricted` (qemu-server's
  `register_command`, `any => 1`).
- **Either of two paths.** A row's `on` may be a tuple of kinds, the privilege held on any of them sufficing: a clone's
  `VM.Allocate` is held on the pool it names or on its new VM's path (`pool`, then `new`), and with no pool named on the
  new VM's alone, as the call's declared check, an `or` of the two, asks it.
- **Key by key.** A configuration's write is checked for each key it sends or deletes, with the privilege of the key's
  group (qemu-server's `check_vm_modify_config_perm`): its rows each carry the `keys` they cover - the record's notes,
  its tags, its name and the general options; cloud-init's, `ipconfig0` to `ipconfig31` among them; the CPU's; the
  memory's - and a row with keys is checked only for a request that sends one of them. `keys(name)` is the keys the
  rows of a call cover, which the client holds every write to; a key no row covers has no privilege granted for it.
  Before any key, Proxmox checks that the token holds any `VM.Config.*` on the VM: a row of no keys, its privilege
  `CONFIG_ANY`'s eight in the order Proxmox's refusal names them, checked for every write, so a write with no key from
  a token that holds none is the 403, never `update_vm_api`'s `no options specified`.

**What experiment 6 found** (Proxmox VE 9.2.21, 2026-11-22; fifteen tokens each lacking one privilege of the role, the
same calls made by each). Each of the fifteen privileges `needed` gives across the kinds is refused a call of the base
without it, and no call of the base needs one more: `VM.Allocate`, `VM.Clone`, `VM.Audit`, `VM.Config.Options`,
`VM.Config.Cloudinit`, `VM.Config.CPU`, `VM.Config.Memory`, `VM.Config.Disk`, `VM.PowerMgmt`, `VM.GuestAgent.Audit` and
`Pool.Audit` on the pool; `Datastore.AllocateSpace` and `Datastore.Audit` on the storage; `SDN.Use` on the bridge;
`Sys.Audit` on the node. `VM.Config.Network` is asked only by a write of `net0`, which the base never sends. What the
rows say that the source alone did not:

- **A clone's bridges.** A clone is refused without `SDN.Use` on each bridge its source's network cards are on, at the
  call (`/sdn/zones/localnetwork/<bridge>`, the bridge's path on VE 9.2); a start is not. The fake places that row on
  the source's cards' bridges, as it places a resize's storage on its VM's disk.
- **The pool, read by its name.** `GET /pools` with `poolid`, the client's one form (`pool`), asked no privilege on
  9.2.21: any token was answered the pool's comment, the mark included, and every member. On 9.2.27 it asks
  `Pool.Audit` on the pool (experiment 6a, 2026-12-14): a token that holds nothing there is `403 Permission check failed
  (/pool/<pool>, Pool.Audit)`, and so is the deprecated `GET /pools/<pool>`; the versions between were not tried. So
  the row asks `Pool.Audit`, placed on the pool `poolid` names, and the role holds it on the pool, where the cluster's
  listing needs it too for its `pool` field: the engine reads only its own pool with its own token, answered on either
  release. A token that holds it is answered every member, none left out for `VM.Audit` or `NoAccess`. A pool that does
  not exist is the same 403 to a token without `Pool.Audit` there in the fake, as the deprecated form's declared check
  answers it, and `500 pool '<pool>' does not exist` only past that: experiment 6a asked no missing pool of such a
  token. The listing with no `poolid`, which the client never sends, lists only the pools held with `Pool.Audit`, which
  the fake answers by the same row, as a listing.
- **A storage's disks.** The content listing is answered to either `Datastore.Audit` or `Datastore.AllocateSpace` on
  the storage, but lists a VM's disk only where the token holds `Datastore.Audit` there and `VM.Config.Disk` on that
  VM: so the row is `Datastore.Audit` alone, with a row `VM.Config.Disk` on `vm` by which each disk is listed (the fake
  refuses the call to a token with `Datastore.AllocateSpace` alone, which the host answers with no disk). The engine's
  token lists its pool's guests' disks and no other VM's; the node's storages listing keeps either privilege.
- **A clone's storage.** With a target storage named, Proxmox checks `Datastore.AllocateSpace` on that storage alone;
  with none named, or for a linked clone, on every storage its source's volumes are on. The engine names one. A
  deletion checks no storage.
- **`Pool.Allocate`** is not granted: the token is refused every write of its pool, its comment and its members
  included (the administrator's row of `PUT /pools` below names it). `VM.Clone` alone on a template outside the pool
  clones it.

One row the experiment did not try, a gap named here: a clone's task found among the node's running tasks
(`clones_running`, `GET /nodes/<node>/tasks`), which needs no privilege by Proxmox's source (`PVE/API2/Tasks.pm`: a
token's own tasks to any token, every task of the node to one with `Sys.Audit` there, whose others the client leaves
out). The host listed tasks once, to a token that held `Sys.Audit` on the node, by `vmid` and without `source=active`, so
neither the listing to a token without it nor its filter by `source` was read there.

Where each row comes from, beside what the host showed: the cluster's listing (`PVE/API2/Cluster.pm`) lists a guest only
with `VM.Audit` on it and names its pool only with `Pool.Audit` on the pool, a storage with `Datastore.Audit`, and a node
always, its figures only with `Sys.Audit`; a task's status and log ask `Sys.Audit` on its node only of a token that did
not make the task, and the engine reads the tasks it made; a node's storages are listed where either `Datastore.*` is
held (pve-storage's `PVE/API2/Storage/Status.pm`, `check_any`), its bridges where `SDN.Use` or `SDN.Audit` is
(pve-manager's `PVE/API2/Network.pm`, `check_sdn_bridge`); a clone (`N-14` row 6) needs `VM.Clone` on its source,
`VM.Allocate` on the pool it names or on its new VM's path, and `Datastore.AllocateSpace` on its storage (qemu-server's
`clone_vm` and `check_storage_access_clone`); a write's `tags` are checked by a rule of their own
(`assert_tag_permissions`), which under the datacenter's default, free tags, asks `VM.Config.Options`; a resize (`N-14`
row 10) needs `VM.Config.Disk` on the VM and, in its task, `Datastore.AllocateSpace` on the storage its disk is on
(`resize_vm`); a start, a shutdown, a reboot and a stop `VM.PowerMgmt`; a template made and a deletion `VM.Allocate`; and what
the guest agent reports, a VM's network cards for its address (`agent_interfaces`) and a running VM's system and file
systems, which `status` reads of each (`get-osinfo` and `get-fsinfo`, rows of `read`), `VM.GuestAgent.Audit` on the
VM, or its alternative `VM.GuestAgent.Unrestricted`, which `needed` leaves out, so the engine is never granted it
(qemu-server's `PVE/API2/Qemu/Agent.pm`, `register_command`, for each command of its `$guest_agent_commands` that names
`VM.GuestAgent.Audit`).

A resize needs `Datastore.AllocateSpace` on the storage its disk is on, which its VM's configuration names. No call
writes a pool, so of `Pool.*` the table names `Pool.Audit` alone, and the role on the pool holds no other: a new VM joins
the fleet's pool through its clone's `pool`, which needs `VM.Allocate` on the pool. A token whose role is on its pool
alone could add no guest it did not already hold, and `Pool.Allocate` would let it rewrite its pool's comment, the
fleet's mark, and delete the pool once empty. Two functions read it: `needed(on)`, the privileges the table needs on
one kind of path, which `init` makes the engine's role of and grants, and the permission check compares with what the
token holds (on a pool, with every privilege checked on a VM, which the pool's members take from it) - each row's first
privilege on its first kind, never an alternative, so a second way Proxmox lets a token through widens no role; and
`for_request(method, path)`, the rows of one request, each with, for each of its kinds, the concrete ACL path the
request's path names - none where the call names it in its parameters, or lists such objects, each listed only where
one of the row's privileges is held on it. It imports only the standard library: the fake Proxmox reads it with nothing
but `lib/` on its path, enforces it when a test turns that on, and keeps no table of its own, so a test proves what the
token can and cannot do from the table `init` grants. The table is held by the checks the fake makes, not only by the
routes the client sends: the fake records each row it decides a request by - held on the path the request names, read
by its listing for its entries, or needing nothing - and places a `GET` row that neither the request's path nor its
parameters name only where its route lists entries of that kind (its `LISTINGS`), and refuses one it cannot place, as
it refuses a call no row names, since nothing would check it. So a row added on a route the client already sends, which
would widen `init`'s role, fails a test unless the fake checks it. `tests/unit/test_aw_pve_privileges.py` holds every
privilege to a list of Proxmox VE 9's, the module to the standard library, the rows' shape, `needed` to each row's
first privilege on its first kind and to a literal set for every kind (a row that widens `init`'s role, which the fake
checks and every other test passes, fails there until its pin is changed with it, where a reviewer reads it), each key
of a configuration's write to one row, and the fake and the harness to no privilege name of their own but the table's.

**A started VM's address: `agent.py`.** The client's one call to the guest agent, `agent_interfaces(node, vmid,
deadline)`, asks what the VM's agent reports of its network cards (`network-get-interfaces`, `VM.GuestAgent.Audit`) on a
transport of its own, whose reads wait `AGENT_READ` (10 s) where every other read waits 30, since Proxmox asks the VM
before it answers. Its connections are pinned as the client's others are. It answers an `Interfaces` record; a VM
that is not running is `NotRunning`, and one whose configuration has no `agent` key at all `NoAgent` (Proxmox says
`No QEMU guest agent configured` for that alone, before whether it runs), each told by Proxmox's words on its 500 as
the writes' refusals are, read as Proxmox's whole sentence and never found within its words, where a VM's could be; an
agent that does not answer yet is `Refused`, `QEMU guest agent is not running`, which Proxmox VE 9.2 says after three
seconds of an agent turned on and not started, and at once of a VM whose configuration says `agent: 0`: no wait can tell
the two apart, so the wait reads the configuration first (below). The agent runs inside the VM, so
all it reports is the VM's to choose: of its answer the record keeps each card's name and MAC and each address's
address, type and prefix where each is a plain value, and nothing the VM nests deeper.

- `address(interfaces, mac)` is the VM's address: the IPv4 address `checks.guest_ipv4` takes, on
  the card whose MAC is `mac`, the one the VM's configuration gives - never a bridge the guest grows later - and only
  what `ipaddress.IPv4Address` parses as one address a card answers at, never `0.0.0.0`, multicast, broadcast, the
  reserved range, or an address with a newline and a `ProxyCommand` after it. Of two good addresses on the card it
  takes the first. An answer of any other shape is no address, never an error.
- `wait_for_address(client, node, vmid, mac, deadline, cancelled)` is a coroutine that reads the VM's configuration
  first and raises `NoAgent` at once, its sentence naming the VM's `agent` setting, where the key is absent or off (`0`,
  or `enabled=0` in its long form), with no call to the agent sent; a VM of the engine's meets it only where a person
  turned the agent off, since the settings call writes `agent: enabled=1`. A read that is refused, runs out of time or
  meets a connection refused or reset is not yet, and is made again. Only then does it poll the agent, each read the
  blocking client in a thread, held to what is left of the deadline and to the longest one agent call usefully runs
  (the client's `agent_call_most`, `AGENT_READ` and `pin.CONNECT`: 15 s), with pauses growing to five seconds
  (`PAUSES`; `DEADLINE`, 300 s, is 2.x's 60 polls), until the card has an address. A new client's first poll asks
  the version within the same bound. It stops at once where waiting cannot help - `Denied` at the first 401 or 403,
  `NotRunning` for a VM that is not running, at the first poll or the first after it stopped, `NoAgent` for one with
  no `agent` key, whose sentence names the `agent` setting that turns one on, and `Unverified` (or the
  transport's `Untrusted`) for a certificate that is not the host's. A connection refused or reset, the transport's
  `Unreachable`, is not yet, as a node's 595 is: pveproxy restarting, or the computer's network coming back, seconds
  after a start. At the deadline it raises `NoAddress`, which says what the last poll met. It ends with
  `asyncio.CancelledError` once the run's `cancelled` is set, between polls or during one; that poll's thread is not
  read, ends within its bound, and, once the run has closed its client, at its first error, sending nothing more.

**A VM's record as text: `record.py`.** The record is one block of a VM's notes, `key: value` lines between a line that
names their format, `agent-warehouse record (format 1)`, and `end of agent-warehouse record`. Only a block under that
first line, with a format number this program reads, is a record; anything else in the notes is a person's text, kept
byte for byte and never parsed: a person's own lines, and the lines other tools write. Format 2 adds one field,
`switched_off`: the settings a deploy switched off for the VM (its `set`), each of
`lib/claude_vm/schema/switches.py`'s list by name, which its later runs keep (16.4). `render` writes the lowest format
that holds the fields it is given (`SINCE`), so a record that names none of format 2's stays format 1 and a 3.2 program
still reads it; a block of format 1 that names `switched_off` is `Unreadable`.

- `parse(notes)` gives the block's fields, each value a string and the four lists a tuple each, or none where the
  notes hold no block. `copied(fields, identity)` says whether they name a UUID that is not the VM's own: a copy, which
  `engine/record.py`'s `read` refuses and `status` reads by the same function; a VM's first form alone names none
  (`first_form`), and any other record that names none is refused with `NO_UUID`'s sentence. A block of a format this
  program does not read, a line that is no field of its format, a field twice, two blocks, or a start with no end, is
  `Unreadable`: refused, and never rewritten, so that what a newer program or a person wrote is never lost to an older
  one.
- `render(notes, fields)` gives the notes with that block alone written from the fields, or added last after a blank
  line, every other line as it was. It writes only what `parse` reads back as it was given: no value on more than one
  line, or with a control, a format or a separator character, none with white space at an end, no item of a list with
  a comma. Both read the notes as Proxmox gives them back, their white space at the end taken off (`kept`), so a block
  rendered again from the same fields is the same text.
- A VM's own list of repositories keeps `proxmox.py`'s rule, as `lib/claude_vm/proxmox.py` reads its line of repositories:
  names split on commas, each kept only where it is a repository's name, so a mangled list is still the VM's own and
  clones nothing it does not name, and an empty one is a list of none, where a line left out is no list.
- The notes hold at most `MOST`, 8192 characters, counted in characters and not bytes, with whatever a person typed
  there: Proxmox VE 9.2's bound on a configuration write's description (experiment 6), which a clone's does not have.
  `render` refuses notes past it (`TooLong`), so nothing is sent that Proxmox would refuse.

It imports the standard library, `text.py`, the command line's patterns (`schema/patterns.py`) and the switch-off list
(`schema/switches.py`), each the standard library's alone, and nothing else, so that `status` reads a record with no other part of the engine loaded, which
`tests/unit/test_aw_record.py` reads from a fresh interpreter. Every field's value is held to its form here, by `parse`
and `render` both, the one definition `engine/record.py`'s `Record` holds its values to (16.4): the UUID to the form
Proxmox gives a VM's, the name, the size and the job to the command line's patterns, a build to a whole number from 1,
the digests to SHA-256's hex, an image's URL to an http or https URL, its packages to Debian's names, the settings a
run switched off to the switch-off list's names, and the VPNs to the mark of one (`VPN`, a copy of `vpn/model.py`'s, which a test holds equal). So `parse` refuses every value
`Record` refuses, and `status` judges what the engine judges. The rules across fields - a VM's record names its stage,
and every record but a VM's first form names its UUID - are each plain reader's judge's: `ownership.py` and
`template.py` below hold them.

**What is the fleet's: `ownership.py`.** Ownership is pool membership and a valid record of this engine's, never a
label, and its one rule is here, in plain code with no client, so that every workflow, through `engine/fleet.py` (16.4),
and `status`, which may not import the engine, judge a member of the pool by the same function. A `Member` is what a
reader read of one: its name, node and VMID, its SMBIOS UUID and its configuration's digest, whether it is a VM and a
template, why it could not be read, what its record names (its kind, UUID, stage and job) and the other members that
carry its UUID. `Member.read(config, unread=, twins=)` makes one from a VM's configuration as the client read it
(`answers.VmConfig`), its record from its notes as `parse` reads them, and marks it read, a field no constructor takes
and `dataclasses.replace` and `copy.replace` leave unset: what `owned` and `building` judge is a member a reader made,
never one made by hand or changed after its read, which is a `TypeError` to both (a record written into a member's
fields would be its verdict). The mark says a configuration was read, not the pool beside it, so `twins`, the other
members its reader read that carry its UUID, is a keyword with no default, made by `twins(configs)` over every member
read, templates too (the one rule both readers call), and in `lib/` only the reader of the pool calls
`Member.read`, `engine/fleet.py`'s (and `status`'s, card G16): a workflow owns a VM again through that reader, never
through `Member.read` of one configuration, which would own one of two twins, or a VM outside the pool.
`refusal(member, job="", clone=None)` says why it is not the fleet's to change, "" where it is: a guest that is no
VM; a template; one that could not be read; one with no record of this engine's, whatever tags it carries; a record
of a template, a golden or a build on a VM that is no template, or one that names another VM's UUID (`copied`), each a
copy; a VM's record that names no stage; a record that names no UUID, but the first form of a clone (`first_form`),
which the run that cloned it alone owns, by its own job, which the record names, and its own clone's task, whose VMID
is the member's (`clone`, the clone call's answer or its own job record's; never read from the
record judged, whose job anyone may read), before it writes the rest; a VM with no SMBIOS UUID; and two members of one
UUID, both. `owned(member, job=, clone=)` returns an `Owned` where it passes, `NotOwned` with that sentence where it
does not, and is the one maker of one: its name, node, VMID, SMBIOS UUID and the digest of the configuration it was
owned on. Made by hand, or by `dataclasses.replace` or `copy.replace` of one, it is a `TypeError`. The client's writes
of a VM above and `engine/record.py`'s writer take an `Owned` and nothing else, and the writer keeps the record a
VM's, the kind an `Owned` is made of, so no write makes one a build VM or a golden: those records are written by a
road of their own beside `owned` (card E18). `building(member, job=, clone=)`
returns a `Building`, which nothing else makes either: the VM a golden image is built in (card E18), or the base
template through the API (card E16), the one thing `to_template` takes, made from a fresh read of a VM that is no
template, whose record is of kind `build`, or `golden` or `template` once the run has written the golden's or the
template's record on it, and names its own UUID and the asking run's job, at the VMID the asking run's own clone made,
or its own create (a `create` task, card E16); `build_refusal` says why not, as `refusal` does for `owned`: a template,
a VM of the fleet (a record of kind `vm`), another run's build VM, one at another clone's VMID, a copy are each refused,
a clone of a golden among the copies, since its record names the golden's UUID. E18's order: the golden's record written
on the build VM, read back as a clone would read it, the `Building` made from that read, then the conversion, which
holds the digest of the configuration that holds the golden's record. An `Owned` is never a `Building`, nor the other
way. Two roads beside `owned` make an `Owned` of an image, never by loosening it: `built(member, job=, clone=)`, the
asking run's own build VM, at the VMID its own clone made, or its own create (card E16's base template through the API,
`clone` then the create's task), with no record yet but the one line of notes its clone or create carries, naming the
run's job (`build_notes`), so that its base's record never reaches it and a VM with no record that another put at that
VMID, a person's or another run's, is never its own, or a build's, a golden's or a template's naming its own UUID and
the run's job, for its writes, its stop and its deletion where the build fails; and `aged(member)`, an image of this
engine's that its age
alone may delete, a template whose record is a golden's or a VM whose record is a build's or a golden's, each naming
its own UUID and carrying it alone; `built_refusal` and `aged_refusal` say why not. `image_vm(member)` is the one rule of which members are build
VMs, a build's record naming its own UUID on a VM that is no template: `engine/fleet.py` never gives one as a target, refusing it by name, and `status` leaves it out. Each `Owned` carries the road that
made it (`Owned.road`): `engine/record.py`'s `write` and `label` take an `owned` one alone and its `image` a `built` one
alone, and the client takes an `aged` one for `delete`, and for `stop` alone besides where it is no template (`Owned.template`),
a build VM a run left, which may run and which Proxmox refuses to delete running: so no image's `Owned` is written as a
VM of the fleet's, no old golden is changed or stopped, and the one other VM an `aged` `Owned` is made of, a build VM,
is stopped only on its way to its deletion (`engine/golden.py`'s `_delete`, the one stop golden's code sends). The age is judged by the
caller, from the same read, whose digest the deletion holds, and the stop too. `Member.read` reads a template's record too, which these alone
read: `refusal` and `build_refusal` refuse a template first. A third road beside `owned`, `replaced(member, template_id)`, is the
seed route's rebuild's alone (card E17): this engine's base template at its ID, a template whose record is a
template's naming its own UUID and carrying it alone; the client takes it as an `aged` one (`DELETED_ONLY`), for its
deletion alone, and `replaced_refusal` says why not.
`tests/unit/test_aw_ownership.py` holds each refusal, a record judged alike whichever reader read it, the records the
typed reader refuses among them, the first form owned by its run's job and clone's task alone, an `Owned` made by
`owned` alone and a `Building` by `building` alone of the asking run's own build VM, its record the build's or the
golden's the run wrote on it, never a copy of a golden's, a member no reader made never judged for a change, a member
read with no twins said a `TypeError` and one with a twin refused by both judges, and,
by scans, that a member is marked read in its readers alone (`tests/unit/aw_kit.py`'s one helper for the tests of what
a write sends, allowed by name), that `Member.read` is reached in `lib/` by `engine/fleet.py`'s reader of the pool
alone, under any name a `from` import gives it, that the module imports `record.py` and `answers.py` and
nothing else of `pve/`, the client above all, and nothing of the engine, and opening a host (`fleet/opened.py`, 16.9)
nothing of the engine, pydantic, Ansible, Jinja2 or the MCP SDK, so that `status` may import both.


**The base template judged: `template.py`.** What was read of the base template is judged here, in plain code with no
client, so that `deploy`, through `engine/template.py`'s `compare` (16.4), and `status`, which may not import the
engine, judge it by the same functions and say the same lines. It imports nothing
of `engine/` and not the client.

- `wanted(settings)` is what a build makes, in the fields `lib/claude_vm/proxmox.py` compares a template on
  (`TEMPLATE_FIELDS`): the settings every clone inherits (its CPU type, OS type, bridge and storage, and the SCSI
  controller, guest agent, serial port and display every build gives it), then what went into its disk, which its
  configuration cannot show and its record keeps: `BUILD`, the build steps' version, raised whenever a change to them
  changes what a template is, the image's URL, and the packages put into the image, none without the guest agent. It
  is the one definition the build makes a template from and the judgement holds one to. Its settings are a run's
  against one host, every row's value as `fleet/overrides.py` resolves them; the roles' options no row names
  (`OPTIONS`) are read where the settings give them and are otherwise the roles' own defaults, which a test holds equal
  to the roles' files, and the template's bridge and storage are the rows `proxmox_bridge` and `proxmox_storage`'s
  unless their options name others, as 2.x's inventory wired them.
- `judge(base, entry, config, found, want, readable=)` says what the guest at the base template's ID is, from its entry
  in the cluster's listing, its configuration, its record and `want`, what a build makes; `base` is the template the
  settings name, its name and ID, the node, the fleet's pool, whether a difference rebuilds it and the line that does
  (`Base.of`). `found` is what reading the record gave, by either reader: its fields, as `parse` gives them or the
  typed record renders them, none, or the `Unreadable` the read raised, a copy among them. Whichever reader made it,
  `judge` holds the record to the guest's own UUID itself: one that names none, which only a VM's first form may
  (`first_form`), or another guest's (`copied`) is refused with the sentence `engine/record.py`'s `read` gives it. Each
  field's form is the reader's: the typed record holds every one, and `parse` a block's shape alone, so a value of the
  wrong form that it passes is judged as it stands. `listed(base, entry, readable=)` is the part the listing alone
  decides, and none where the guest's configuration is to be read, so that a reader reads one only where it is judged:
  a qemu guest at the ID, in the pool, on `proxmox_node`. `custom` judges a template of the person's own.
- The seven outcomes. `missing`: nothing has the ID, said only where the token may read it, which Proxmox says (GET
  /access/permissions), not the setting, so a token that holds less than its setting says reads `unseen`. `unseen`:
  under `proxmox_audit_scope: pool` a guest outside the pool is invisible, so missing cannot be told from another's
  guest, and the build asks the host over root SSH first. `same`, and `different` with a line for each difference,
  `<field> <has> → <wanted>`, from `proxmox.py`'s `proxmox_template_drift`, which is handed the record's
  template fields as the line of notes it reads; the image's digest is kept and never compared. Under
  `proxmox_template_rebuild: false` a difference is only said, with the `deploy --only template` line, printed by the
  printer of a command, and the template is kept and cloned from as it is (`usable`). `cut`: the VM a build of this
  engine's made at the ID and was cut short before it ended: no template, in the pool on `proxmox_node`, named the
  template's name, its notes the build's record (kind `build`) naming its own UUID and the job of the run that made it
  (`Compared.job`), which a build over root SSH removes first where that run is one of this computer's that has ended
  (16.4); `aw status` gives deploy's line for it only there, nothing while that run still runs, on the seed route that
  route's way on, and `qm destroy` otherwise. `refused`: a container at the ID, a guest that is no member of the fleet's pool, a template on another node
  than `proxmox_node`, a VM that is no template and no cut build's, a template of another name, and a template whose notes hold no record of this engine's build, one
  that cannot be read, a copy, or a record of another kind, each said in one sentence with the way on and left as it
  is, never rebuilt: so no VM of the new engine stands on a template it may not rebuild, and a person's own template at
  the ID is never destroyed. `custom`: `proxmox_template_custom` names a template of the person's own, only read and
  cloned, held by `proxmox.py`'s `custom_template_problems` to what a clone needs; one the token may not read is `unseen`,
  said with the `aw init` line, since `init` grants the token `VM.Audit` and `VM.Clone` on that template's own path
  (16.4), never on the pool, whose role would reach it. Whether it is a template, and its name, are read from the
  guest's own configuration, never from the listing, which lags what a run just did.

**The base template's commands over root SSH: `commands.py`.** What a build of the base template runs on the host
(16.4), each an argument list, in plain code that runs nothing: `engine/template.py`'s `build` runs each through the SSH
runner, which joins its words with `shlex.join`, so the host's shell reads each value as one word, and sends nothing on
standard input. They are the host's own programs, by name as root's PATH finds them: `pvesh`'s two reads, the cluster's
listing and a guest's configuration, as JSON as the API gives them; `qm create`, `set`, `template` and `destroy`;
`curl`, `sha256sum` and coreutils for the image; `virt-cat` and `virt-customize` under libguestfs's own appliance;
`dpkg-query` and `apt-get`. Every value is held to its form before a list is made, so no setting's word is read as
another option, a second word or a path outside the one meant: a guest's ID in Proxmox's range, a path absolute and of
plain parts, none `.` or `..` or beginning with a dash, a node, storage, bridge and pool as `checks.proxmox_name` holds
them, a package as Debian names one, and a URL one word of http or https. `create`'s notes are the build's record
`pve/record.py` renders, kind `build` with the run's job, the template's first write, made before it exists so that its
record names its UUID from the start and marks it one run's build; `described` writes the template's record over it
just before `template`; `test_aw_record.py`'s scan names this module for it.

`status` moves onto the client in its own workstream. `tests/unit/test_aw_pve_reads.py` runs every read against the fake
Proxmox, which serves a node's certificate from `tests/unit/pki.py` (`harness.fake_fleet`'s `certificate`), with the
engine's pool and token, granted as `init` grants them and held to the table, so every read is a call the table has a
row for. For an anchor of another node's certificate, of another CA, the right certificate with another fingerprint
recorded, and no anchor with a computer's file that holds no root of the fake's, the fake's request log holds no request
of the client's, also with the fake answering no request without a token, and each refusal names `aw init`,
`tls_ca_file` second with no anchor. A certificate that names `127.0.0.2`, the fake at `127.0.0.1`, is reached through
its node's certificate with its fingerprint, and refused, with the address to change and nothing sent, through that
certificate with none, its CA and no anchor; a node's certificate that ended yesterday or begins tomorrow, kept or
under its CA, is said to be out of its dates; each sentence is told by its verify code alone. No connection logs a
key under `SSLKEYLOGFILE`, and the file it names is never opened. Two first calls at once each ask the version within
their own deadline. It holds that `PVEAPIToken` is written in one module of the new engine, that no method returns
the token, and that no error, its words, its arguments or the names of its traceback's frames, says the token's secret.
`tests/unit/test_aw_pve_writes.py` runs every write against the fake in the same way, under enforcement, so a write the
token may not make is `Denied` by the fake as Proxmox refuses it: a clone into the pool proved by its own configuration;
`Exists` at the call and in each of the three sentences of a task, through the fake's `clone-race`, with no `DELETE` in
its request log; two `edit_config` calls that both land, and a writer that always loses raising after three tries;
`Locked` while a deletion or a clone holds the VM, by a configuration's file lock, and from a clone's task its
source's; each refusal where experiment 6's host said it - a start and a resize of a VM a backup holds `Locked` from
their task, a resize whose digest went stale by its task's end `DigestMismatch`, one by a token without
`Datastore.AllocateSpace` `Denied` from its task with the path and the privilege, a clone's UPID naming its source
and its `Task` the new VM, a tag of the engine's with a capital refused and a person's sent back as it was, a digest of
41 characters refused with nothing sent, and the host's
words for a pool, a VM and a history that are not there and for a start of a running VM (`test_aw_pve_reads.py`); a clone whose answer a tunnel of the test's own cuts, `Unknown` with one request in the fake's log; a failed
task with its log, one that ended with warnings a success with its warnings' lines (the fake's `task-warn`), one past
its deadline, each poll held to what is left of it; a log that cannot be read once its task ended - each of the
transport's errors and the client's, a host that holds it past the deadline, no deadline left, and the run stopping as
the task ends or during the read - a success with no lines and a failure `TaskFailed` with none, never `Stopped`; a
follow whose run stops while its task still runs, between polls, during one, and before the first, each `Stopped` with
no poll after it and the task still running on the fake; a poll that fails once the run has stopped, `Stopped` where
the run's close made it fail (cut, or its transport found closed) and raised as itself otherwise (dropped, timed out,
`Denied`, `Unverified`, `Malformed`), and each raised as itself while the run goes on, told by the mark and never the
words - a marked failure in other words is `Stopped` too, and one in `CUT`'s words with no mark is raised as itself; a
log whose read could not be made, whose lines are `()` as a log with none's are; a deletion's parameters,
`destroy-unreferenced-disks` alone and `purge` only where asked for, read from the fake's log; a deletion of a VM whose
configuration changed since it was owned, and of one whose VMID another VM holds now, `Changed` with no `DELETE` sent,
as is an `edit_config` of the latter; no write of an `Owned` reaching another VM at its VMID, each of the seven
refused (`write_config` by Proxmox's digest, the rest `Changed` with nothing sent but the read) and the VM there as it
was; a resize sending its read's digest; a write given anything but an `Owned` refused with nothing sent, and a
conversion anything but a `Building`; a VM of the fleet, a template, another run's build VM and one at another clone's
VMID never made a template, and the run's own build VM made one; a golden made in E18's order, a `Building` made before
its record was written `Changed`, and neither it nor a clone of it made a template again; and a UPID with a `/` in a
part of its own
`Malformed`. Its
rules: a `PUT` or a `POST` to a configuration's path with no `digest`, or an empty one, is refused before it is sent,
`config//` among them, and a path with a `%`, a `?` or a `#` is refused by name whatever its method, nothing sent;
`harness.fake_fleet`'s end fails a test where the fake was sent one, the spellings Proxmox routes to a configuration's
write each read as one (a trailing `%0A`, a `?`, a `#`), and every method that sends one sends `digest` (a syntax-tree
test of the module); the three read a path by the client's one function, a reading changed there changed in all three; a configuration's write sends only
the keys the table covers for it; both ways, every row of the table is one the fake decided a request of the client's
by (its `decided.log`, which `tests/unit/test_aw_fake_pve.py` holds whole, request by request, so that a row the fake
logged and did not decide fails), a configuration's row by a write that sent one of its keys, and every call it makes
has its rows, each method of the client driven against the fake under enforcement, a task another made read among them so
that a task's rows are checked, a deletion's second look by the configuration's rows, and what it sent read from the
fake's log; the words the client tells refusals
and warnings apart by match the fake's constants; and no error of a write or a read, the version's included, says the
token's secret where Proxmox's words echo it. `tests/unit/test_aw_pve_agent.py` runs the wait against the fake in the
same way, with what a VM's agent reports planted as its root would make it say: an agent that fails its first two
polls; one that never answers, ended at the deadline and not later; a token without the agent's privilege, `Denied`
with one request made; a stopped VM, and one that stops while it is waited for; a VM whose configuration turns no
agent on (no `agent` key, running or not, `0`, `enabled=0`), `NoAgent` by name with no call to the agent, and one
turned on in either form waited on; a connection refused or reset, not yet, and a certificate that is not the host's, at
once; the agent's own connection pinned, another CA's certificate and another fingerprint each `Unverified` with no
request of its; each poll held to `agent_call_most`, and a new client's first, the version included, to the wait's
deadline; a poll a stopping run left on a host that holds it, ended within its bound with one request sent once the
client is closed; `0.0.0.0`, a multicast address, two addresses in one, a `ProxyCommand` after an address, and an
address on another card, each no address; shapes of an answer that raise nothing; and the run stopping between polls
and during one. Its rules: the agent's calls go on connections whose reads wait less; the words that tell a stopped VM
are the fake's; and no error of the wait says the token's secret. `tests/unit/test_aw_pve_privileges.py` holds that no
call writes a pool and that the role on the pool holds no `Pool.*` privilege but `Pool.Audit`.

**The administrator's calls: `access.py`** (the add-on's, card B14; experiment X6a, Proxmox VE 9.2.27, 2026-12-14).
What `init` makes on a host with an administrator's authority, through the API, where no root SSH is there: nothing of
3.0 imports it. `Administrator` is the client (`client.py`'s `Proxmox`) sent with that authority, a `Session` its login
made or an administrator's own `Token`; each write is sent once, and it decides nothing: `init` reads what exists and
sends only what is missing, so that a second run sends no write.

- **The login.** `login(url, pin, user, password, one_time_code)` sends `POST /access/ticket` (`username`, `password`,
  `new-format=1`), which asks no authority, and holds the answer's ticket and its CSRF value in memory, each a `Secret`,
  as a `Session`: `client.py` alone writes them, the ticket in the `PVEAuthCookie` cookie on every request and the CSRF
  value in the `CSRFPreventionToken` header on every write, never on a read (Proxmox refuses a write without it, 401).
  A realm that asks a one-time code answers the password alone with a half ticket and `NeedTFA`, which every other
  call refuses; the second step sends `tfa-challenge=<the half ticket>` with `password=totp:<code>`. Without a code
  that is `CodeNeeded`; a user, password or code Proxmox does not take is `LoginRefused`, each with nothing made. A
  ticket lasts two hours: `renew()` sends the ticket as the password and holds the new one, the old one still taken.
  The password, the code and the ticket go only in a form's or a header's value, and are struck from Proxmox's words.
- **The writes**, each `Proxmox`'s refusal by status (401 or 403 `Denied`, any other `Refused`): `pool_make` and
  `pool_comment` (`POST` and `PUT /pools`), `role_make` and `role_append` (`append=1`: nothing taken away),
  `user_make`, `acl_set` (a role for a user or a token on a path, propagating), `acl_delete` (`delete=1`: that role
  taken away), `token_make` (with privilege separation unless told; its secret, which Proxmox says once, a `Secret` at
  once, in a `Token`), `token_regenerate` (a new secret, the old one refused from then, the token's settings and grants
  kept) and `token_delete` (the token alone: Proxmox leaves its grants in `user.cfg` and warns of each on every read,
  so `outside.token_deleted` takes them away first with `acl_delete`, for control's audit token and `init`'s own). A create answers nothing. Each value is held to the form Proxmox gives it before anything is sent.
- **The reads that say what exists**, each a frozen record: `roles()` (a role's privileges, and whether it is
  Proxmox's own), `users()` (`GET /access/users?full=1`: a user's comment and its tokens, each with its comment,
  privilege separation and expire), `acl()` (each entry's path, role, kind and subject) and the client's `pool` (its
  comment and members, which asks `Pool.Audit` on the pool on 9.2.27). From them `init` tells the fleet's objects from
  another's (E1, E8): this module says what is there, never whose.
- **Its rows.** `privileges.py`'s `ACCESS_CALLS`, on the kinds of `ACCESS_KINDS` (`/access`, a realm, a user, a pool
  by its `poolid`, an entry's own path), are each call's check as Proxmox makes it: `Sys.Modify` for a role,
  `Realm.AllocateUser` for a user, `User.Modify` on the user for a token, `Permissions.Modify` on the path for an
  entry, `Pool.Allocate` for a pool. They are apart from `CALLS`, so `needed` never reads them and no role `init`
  grants holds one. Under enforcement the fake holds a session, and an administrator's token without privilege
  separation, to `ROWS`, these rows with the rest; a token with privilege separation, as the engine's are, to
  `ENGINE_ROWS`, `CALLS` and the storage calls' rows (below), so that an administrator's call one sends, a write or a read of the access lists, is a call no row names,
  refused and recorded as unmatched, which fails its test unless the test expects it
  (`tests/unit/test_aw_pve_access.py`).
- **What X6a found that the calls carry.** A token with privilege separation holds only what its user also holds, so
  each role granted the token is granted its user too, on the same paths. An administrator's token without privilege
  separation makes other users' tokens; a token regenerating itself is refused.

**The storage calls: `storage.py`** (the add-on's, card B15; experiment X8, Proxmox VE 9.2.27, 2026-12-14). The seed
route's calls, by which a base template is built through the API where no root SSH is there: an image put on the host's
file storage, held to its SHA-256 there, and a VM created with its disk imported from it. Nothing of 3.0 imports it.
`Files` is the client (`client.py`'s `Proxmox`) with these calls; each is sent once and answers the `Task` `follow()`
follows, a file's task naming its volume (`storage:content/name`, `Task.volume`) and no VM.

- **The files.** `download_url(node, storage, url, file_name, digest)` has the host fetch an image (`POST
  .../download-url`, content `import` unless told); `upload(node, storage, content, path, digest)` streams the file at
  `path`, or bytes given in its place, named by `file_name` (the seed, built in memory, so nothing is written on this
  computer), through the transport's `stream` as `multipart/form-data`, its `Content-Length` given, its fields in
  pveproxy's order - `content`, `checksum-algorithm`, `checksum`, then the file's part, named `filename` - since any
  other order is a 400 with an empty body. Each sends the SHA-256 it was given, 64 lowercase hex digits; the host
  checks it once the whole file is there and fails the task with `checksum mismatch: got '<hex>' != expect '<hex>'`,
  keeping no file: `follow()` raises `Mismatch` (a `TaskFailed`). A name is held to its content's endings before
  anything is sent: a download's import `.qcow2`, `.raw`, `.vmdk`, `.ova` or `.ovf`, an upload's `.qcow2` alone
  (`UPLOADS`, what the seed route sends), an ISO's `.iso` or `.img`; an image the vendor names `.img` is put as an
  import named `.qcow2`, Proxmox refusing the other (`400 invalid filename or wrong extension`). A name already on the
  storage is replaced without a word, an upload being staged in `/var/tmp` first, so the caller looks before it sends,
  in the storage's content listing (`read`, `content=import` or `iso`), which lists each file. A file's task that runs
  past its deadline, or is left when the run stops, says to read the storage, never the VM.
- **A cut upload.** Where the token lacks `Datastore.AllocateTemplate` on the storage, the host refuses a small upload
  with a 403 once it has read it, and closes a large one's connection in the middle of its body, saying nothing; a
  dropped or stalled link ends one there too. The client counts what of the body it handed the transport: a failure
  before the whole body was read is `Cut`, the upload ended early with nothing kept, which says both causes and decides
  neither; one after it, or one the run's own close made, is the transport's `Unknown`, which is never sent again, the
  file read on the host to know.
- **The create.** `create_from_import(node, vmid, pool, name, storage, image, cdrom=, description=, config=)` is one
  `POST /nodes/<node>/qemu`, its disk `scsi0=<storage>:0,import-from=<image>,discard=on`, as E12's import has it,
  its CD-ROM `ide2=<iso>,media=cdrom`,
  `config` held to `CREATE_KEYS`, read from its rows; a taken VMID is `Exists`. It sends no `tags`: Proxmox checks them in the create's
  task on `/vms/<vmid>`, which the pool does not reach yet, and fails it with `403 (/vms/<id>, VM.Config.Options)`, so
  the VM is tagged by a write of its own once made. The create is not checked for `VM.Config.CDROM`.
- **The cloud-init drive.** `cloud_init_drive(vm, storage)` is one `PUT .../config` of an `Owned`, with its digest:
  `ide2=<storage>:cloudinit` and `ipconfig0=ip=dhcp`, the seed's CD-ROM made a cloud-init drive once the build VM has
  powered itself off (card E16). qemu-server asks `VM.Config.CDROM` and `VM.Config.Cloudinit` for that `ide2` (X8's
  reading of its source), and `VM.Config.Cloudinit` for `ipconfig0`; whether it asks `Datastore.AllocateSpace` on the
  storage for the new volume is owed to a host.
- **The removal.** `remove(node, storage, volume)` is `DELETE .../content/<volume>`, the volume ID sent encoded as one
  segment. It asks `Datastore.Allocate` on the storage, which reaches every file there: the seed route's grant does not
  hold it, and nothing on that route calls it.
- **Its rows.** `privileges.py`'s `STORAGE_CALLS`, apart from `CALLS`, so `needed` reads none of them: `download_url`
  asks `Datastore.AllocateTemplate` on the storage and `Sys.AccessNetwork` on the node, its refusal the bare `403
  Permission check failed`; `upload` asks `Datastore.AllocateTemplate` alone; the create asks `VM.Allocate` on the pool
  or the new VM, `Datastore.AllocateSpace` on the storage its disk is made on, `SDN.Use` on each bridge, and
  `Datastore.AllocateSpace` or `Datastore.Audit` on the storage it imports from or names an ISO on, its own kind,
  `source` (`STORAGE_KINDS`). Its keys are checked as a configuration's write's are, each on the pool or the new VM
  with its group's privilege (`VM.Config.CPU`, `.Memory`, `.Network`, `.HWType`, `.Options`, `.Disk`; qemu-server's
  `create_vm`, read from its source, not yet shown on a host): the pool's role lacks `VM.Config.Network` and
  `VM.Config.HWType`, which the seed route's grant names; `vmid`, `pool` and `tags` are a row's of no privilege.
  `download_url`'s second way through, `Sys.Audit` and `Sys.Modify` together on `/`, has no row, on purpose: nothing
  of the project's is granted on `/`. The person grants them on one storage, in a line of `init`'s plan of its own
  (E17): `SEED_ROUTE`, by the kind of path, the one table `access.py` makes the seed route's roles from. Under enforcement the fake holds the engine's token to `ENGINE_ROWS`, these with `CALLS`, and keeps what it
  was sent (`tests/unit/test_aw_pve_storage.py`).

**The control VM's calls: `outside.py`** (the add-on's, card L18). The calls `aw control` sends as the administrator
(`access.py`'s `Administrator`, its session) on the one VM the fleet's pool never holds: `clone` (a full clone of the
base template, `full=1`, given no pool and notes of its own, `NOTES` and the record's random mark, which `marked`
reads back), `configure` (a `PUT` of the configuration with
the digest it was read at), `resize` (its disk grown, with that digest), `start`, and `read_file`, one file of the
guest's by its absolute path through the agent, on the agent's transport, 16384 characters at most and refused where
the agent cut it, `NotRunning` and `NoAgent` told from Proxmox's 500 as `agent.py` tells them; `stop` and `delete`
(card L54, the control VM a kept plan made removed once the person confirms it), each sent only where a read made just
before holds the digest the caller judged it on (`Changed` otherwise, nothing sent), the deletion with its disks
(`destroy-unreferenced-disks`); and, on a VM of the
fleet's, `machine_keys` (cards L19 and L46n), its cloud-init keys set to the fleet key's line alone, its comment the
product's, read, held to its SMBIOS UUID and written with that read's digest (`edit_config`), nothing sent where they hold it already. Each is sent once by the client's own sending, so `Exists`, `Locked` and `DigestMismatch` are told as
every write's are, and decides nothing; `control/bootstrap.py` reads what is there first
([§16.11](11-control.md#1611-control--what-exists-only-with-a-control-vm)). Their rows, `privileges.py`'s
`CONTROL_CALLS`, are apart from `ROWS`, so neither `needed` nor enforcement reads them, and the engine's token never
holds one: the control VM is outside the pool the engine's grants are on. `control` checks the administrator holds
each of them on `/` before it asks anything more, as `init`'s `_lacking` checks its own.

**The access script's fixed text: `script.py`.** The script `init` runs on a host as root (16.4, `engine/access.py`'s
`as_script`) is the list's calls, rendered there, inside the fixed text here, after its first lines, which `access.py`
says through the printer: the Perl program; the body, which reads the options, holds each value and the host (root,
`pveum` and `pvesh` there, Proxmox VE 9 or later), lists the node's storages and bridges, looks a person's template up,
and defines the five calls, `Pool`, `Role`, `User`, `Grant` and `Token`; and the run, which calls the list twice, to
read and decide, then to make, the secret last. It is here, in Proxmox's own folder, since it names the paths of
Proxmox's command line, which no file of the engine's outside `pve/` names. The script is `/bin/sh` run as `sh -s`,
itself on standard input, so each command it starts reads `/dev/null` or a pipe, never the rest of it. Every answer of
`pveum` and `pvesh` is asked for as JSON and read by the one Perl program, with JSON::PP, core Perl and on every Proxmox
VE host, never by grep or sed: a role's privileges it lacks and those it holds beyond its own; a pool's state by the
fleet's mark, read as `fleet/mark.py` reads it, white space being what Python reads as such (Perl's, and the separators
`\x1c` to `\x1f`); the comment taking an unmarked pool gives it; whether an ACL entry is there, propagating; a token's
privilege separation and the mark in its comment, read as a pool's is (card E8); a person's template, the one guest of its name and a template on the node, and the bridges its
network cards are on; a new token's secret, held to the form of one; and a command's words, quoted as Python's
`shlex.quote` quotes them, for each line the script prints. Its one cut of what the host holds, of the privileges a role
holds beyond its own, makes each run of characters outside printable ASCII one space where `text.py`'s `one_line` keeps
what it can print: Proxmox names a privilege in ASCII alone. `pool_read(pool)` is the one read `init`'s offer makes of the pool over root SSH before the
script's dry run (card E8), `pvesh get /pools --poolid <pool>` as JSON, its comment and members read by
`pve/answers.py`'s `pool`. It imports nothing of the project's.
