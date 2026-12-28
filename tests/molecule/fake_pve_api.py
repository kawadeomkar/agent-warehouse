#!/usr/bin/env python3
"""Minimal stateful stand-in for the Proxmox VE REST API.

Implements just enough of /api2/json - a VM's listing and config, clone, update,
start, shutdown, delete and resize - so the engine's Proxmox client can be
exercised without a hypervisor, plus converting a VM to a template for the tests'
fixtures. Every
request is appended as a JSON line to <state_dir>/calls.log and the VM table is
written to <state_dir>/state.json after each mutation, for verification.

One guest is a container, listed by /cluster/resources?type=vm as type "lxc"
the way a real cluster lists containers alongside VMs, and tagged as this
project's. It is not a VM: /nodes/<node>/qemu does not list it and any
/nodes/<node>/qemu/<its id>/... request fails as it would for a VMID that is
not a VM. It proves the consumers of the listing filter on type, and that a
fleet's VMIDs skip the ones containers hold.

The cluster has a second node that is down, holding one VM that is none of this
project's business and one that is, so every test also proves that one
unreachable node does not break commands about VMs on the others. Guests on it
are listed the way a real cluster lists them once the node's statistics have
expired: VMID, node, type, tags and status "unknown", with no name or template
key at all.

/cluster/resources reports each VM's status the moment it changes, unless a
fixture turns on the lag with PUT /api2/json/fake/listing-lag?listings=N: then,
after a start or a stop, the next N listings still report the status from
before it, the way a real cluster lists the status pvestatd last polled, up to
ten seconds old. A pool's listing of its members (GET /pools?poolid=), which
Proxmox fills from the same polled status, lags by the same map, and each
listing of either counts. /nodes/<node>/qemu/<id>/status/current is never stale.

PUT /api2/json/fake/unnamed?vmid=N has /cluster/resources, and a pool's listing,
give that guest with no name or template key, as the cluster lists a guest its
node has not reported yet - a VM made seconds ago, a clone still running - which
only its own configuration names; with &configuration=1 its configuration holds
no name either, as a clone's holds none until its worker writes the rest.

A started VM's guest agent fails its first two polls, so every wait for it is
exercised; a fixture that is not about that wait answers from the first with
PUT /api2/json/fake/agent-ready-after?polls=0. What a VM's agent reports of its
network cards is the VM's to choose: PUT /api2/json/fake/agent-answer?vmid=
&result=<JSON> plants it, in place of the usual lo, docker0 and eth0. A VM whose
configuration has no agent key has every agent call refused first with NO_AGENT,
as Proxmox refuses it before it asks whether the VM runs; one whose agent is
off (agent=0) is refused as stopped, or running as an agent that does not answer
(AGENT_NOT_RUNNING); every VM the fake makes takes the template's.

GET /access/permissions answers each token's privileges by path, as Proxmox
does - the privilege's name as the key, 1 or 0 its propagate flag - from a
table a fixture fills with PUT /api2/json/fake/privileges?token=&path=&privs=
(a comma-separated list, empty for none; "VM.Clone:0" without Propagate); a
path the table does not name holds
the whole role the access script makes, its guest-agent
privilege the one of the version /version reports, which PUT
/api2/json/fake/version?version= changes (8.2.4 until then).

Each node lists its storages for VM disks (GET /nodes/<node>/storage) and its
bridges (GET /nodes/<node>/network), each only where the token may see it -
Datastore.Audit or Datastore.AllocateSpace on /storage/<name>, SDN.Audit or
SDN.Use on /sdn/zones/localnetwork/<bridge> - as Proxmox filters them: on
pve, local-lvm (lvmthin) and vmbr0 until a fixture replaces them with PUT
/api2/json/fake/storages?node=&storages=<name>:<type>[:inactive],... or
/api2/json/fake/bridges?node=&bridges=<name>,... A fixture moves a VM to
another node with PUT /api2/json/fake/vm-node?vmid=&node=.

Pools: a clone given pool= is a member of that pool once its task ends, which /cluster/resources
lists as its "pool", as Proxmox does; PUT /api2/json/fake/pool-member?vmid=&pool=
makes a guest one, as root does on the host. PUT
/api2/json/fake/pool-scope?token=&pool= stands for a token granted the role on
/pool/<name> alone: its listing holds that pool's members only.

Pools are also made, read, changed and deleted through Proxmox's own routes, as
pve-manager's PVE/API2/Pool.pm answers them: POST /pools (poolid, comment);
GET /pools, the pools the token may audit, each with its comment, or with
poolid (and type: qemu, lxc or storage) that pool with its members; PUT /pools
(poolid, comment, vms, storage, delete, allow-move); DELETE /pools?poolid= of
an empty pool; and the deprecated GET, PUT and DELETE /pools/<poolid>, answered
the same way. A pool a guest is a member of exists too, made or not, as it did
before these routes. A refusal is a 500 with Proxmox's sentence, after the
label Proxmox gives it ("update pools failed: VM 9010 is already a pool
member"). One difference, on purpose: the fake keeps a guest's pool on the
guest, so it refuses a VMID it holds no guest for, which Proxmox's source would
take (experiment 6 put no such VMID in a pool).

Users, roles, ACL entries and tokens are made as pve-access-control's API2
modules make them: POST /access/users (userid, expire), POST /access/roles
(roleid, privs), PUT /access/roles/<roleid> (privs, appended with append=1,
else in place of the role's), PUT /access/acl (path, roles, users, tokens, propagate,
delete; the fake has no groups), and POST
/access/users/<userid>/token/<tokenid> (privsep, 1 unless given; expire, the
user's unless given; comment), which answers info, value - the token's
secret, a UUID - and full-tokenid; PUT on the same path changes privsep,
expire and comment, deletes the comment, and with regenerate=1 makes a new
secret, answering the token's info with value and full-tokenid; DELETE takes
the token alone, every ACL entry naming it kept in user.cfg (X77a's sitting,
card L43's finding 34), where every read of the file leaves it out, as
parse_user_config warns of it and drops it: GET /access/acl lists it no more,
and the next write under /access or /pools that takes, the same token's making
again among them, drops it for good, as Proxmox's next write of user.cfg does
from what its read parsed. Proxmox writes the file on other calls too (a VM's
pool changed by its create, clone or deletion), which the fake does not count
as such a write. GET
/api2/json/fake/stored-acl lists the entries as user.cfg stores them. A token made
so is accepted with its own secret alone, until its expire if it has one.
What exists is listed whole to whoever asks, as an administrator sees it:
GET /access/roles (roleid, privs comma-joined, special for Proxmox's own),
GET /access/users (userid, enable, expire, comment; with full=1 its tokens,
each tokenid with its info, null where it has none, as 9.2.27 lists one) and GET /access/acl (path, type, ugid, roleid,
propagate); Proxmox lists to a token only what it may audit, which no test asks.

An administrator logs in as pve-access-control answers it on Proxmox VE 9.2.27
(experiment X6a). PUT /api2/json/fake/administrator?userid=&password=[&code=]
makes one: a user holding Administrator on /, whose realm asks that one-time
code where one is given. POST /access/ticket, which asks no token, takes its
username and password and answers a ticket, its CSRFPreventionToken, the
username and cap; with a code asked, a half ticket and NeedTFA: 1, which every
other call refuses, and the second step sends tfa-challenge=<the half ticket>
with password=totp:<code>. A whole ticket sent as the password renews it, the
old one still taken. A wrong user, password or code is a 401 with LOGIN_REFUSED
alone. A ticket lasts two hours, PVE/AccessControl.pm's $ticket_lifetime, which
PUT /api2/json/fake/ticket-lifetime?seconds= sets: a request whose cookie names
one older is a 401 with AUTH_FAILED, and its renewal (the ticket sent as the
password) a 401 with LOGIN_REFUSED, renewing nothing; the fake's own answer,
since X6a waited none out (it saw the 401 for a ticket whose time was moved).
A request with no token whose cookie names a whole ticket
(PVEAuthCookie=<ticket>) is its user's session: answered as that user's token
without privilege separation would be, under its user's ID, held to the
engine's table under enforcement as a made token is; a write without one of
the CSRF values given that user is a 401 with CSRF_REFUSED. A call on a user's
tokens is refused, the bare 403, to a made token or a session that does not
hold on /access/users/<userid> what the table's row of the call names: a token
with privilege separation manages no token, its own included, and an
administrator's token without it manages another user's.

GET /access/permissions answers the fake's own tokens - any token ID with the secret
the fake was started with, the noagent one among them - as above, from the
table and the whole role. A token made through /access is answered from the
ACL entries, as PVE/RPCEnvironment.pm computes them: down from / to the path,
the deepest entries naming it win, an entry above the path only where it
propagates, and NoAccess among them stands alone; a guest or a storage that is
a pool's member (of each pool that holds it) also takes each role held on
/pool/<name> that its own path lacks, without propagate, whatever the pool's
entry says - but never over a NoAccess of its own path, and a pool's NoAccess
leaves it NoAccess alone; a token with privsep=0 holds its user's privileges,
one with privsep=1 its own entries' cut to what its user holds, propagating
where both do. The roles Proxmox has from the start are there: NoAccess, with
no privileges, and those of the stand-in pveum beside this file
(fake_pve_cli.py: PVEAuditor) and Administrator, none of which can be made
again, nor one whose ID starts with PVE; a role takes only the privileges
Proxmox VE 9.2 defines, the 47 that stand-in knows. A clone a made token sends
into a pool that does not exist is refused, with the bare 403 the host said
before check_pool_exist; a made token is refused every call on tokens, its own
included, but where it holds User.Modify on the user (below); and its GET
/access/permissions for another userid, its own user's included, is the 403 on
/access. A deleted VM's ACL entries go with it, and an
ACL entry's path Proxmox does not know is the schema's 400.

Everything else a made token asks is answered as one of the fake's own tokens is, nothing
refused for lack of a privilege, until a fixture turns enforcement on with PUT
/api2/json/fake/enforce?on=1 (on=0 turns it off): then each request of a made
token is held to the engine's one table of privileges,
lib/claude_vm/pve/privileges.py, read from the checkout's lib/ beside this file,
the fake keeping none of its own. A request is refused (403) where the token
lacks, on its path, the privilege a row of its call names - the path the
request's own path names, or its parameters (a pool read's poolid; a clone's
pool, its new VM and its storage; a clone with no storage on its source's
disk's), or its VM's
configuration (a clone's bridges, its source's network cards'; the storage of
the disk a resize grows) - by the same
function that answers GET /access/permissions. Where a row names either of two
privileges, or either of two paths (a node's storages, Datastore.Audit or
Datastore.AllocateSpace; a node's bridges, SDN.Use or
SDN.Audit; a clone's VM.Allocate, on the pool it names or on its new VM's path),
any of them held lets it through. A configuration's write is held key by key:
each key it sends or deletes to the privilege of the row that covers it, a key
sent with an empty value too, as Proxmox checks every key of the form, and a
key no row covers is refused; before any key, the write is held to the table's
row of no keys, any of its CONFIG_ANY on the VM, as Proxmox checks it before
NO_OPTIONS. A
clone that names no storage, or a linked one, is held on every storage its
source's disks are on; a resize's storage is checked in its task, which fails
with the 403's status and words. A task's owner needs nothing to read it; a
listing (/cluster/resources, a node's storages and bridges, a storage's disks,
each by its VM, the pools: LISTINGS) shows each entry only where the token holds what each
of its rows names on it,
and a node's
figures only so, and a guest's pool only where its pool's row is held; and a
call no row names, a key, or a GET row that neither the request's path nor its
parameters place and that its route lists no entry of, which nothing would
check, is refused the same way and recorded in <state_dir>/unmatched.log. Each
row a request was decided by - held on a path, read by a listing for its
entries, or needing nothing - is recorded in <state_dir>/decided.log, by its
index in the table: a row in no line of it was checked by nothing. A declared
check is answered as Proxmox answers it, 403 first, before the parameters are
verified and before the request goes to its node, one that is down included,
which then answers 595; a privilege Proxmox checks in the method's code (the keys
of a configuration's write, a clone's and a resize's storage, a task of
another's, a pool read's by its poolid) is answered 403 here where Proxmox's
schema would answer 400 first. A request for an object that does not exist is
answered as Proxmox answers it, the privilege checked first there too: a pool
read by its poolid that is not there is the 403 on its path to a token without
the row's privilege there, as the deprecated GET /pools/<poolid>'s declared
check answers it (experiment 6a asked no missing pool of such a token), and
its 500 only past that; the pools listed with no poolid, which the engine
never asks, are those the token holds the pool read's row on (LISTINGS); one
to a node the
cluster does not have is the 403 on that node's path, to a made token without
Sys.Audit there. The fake's own tokens are answered as above, enforcement or not.

Whatever enforcement says, a token made through /access is answered two
refusals of Proxmox's own that the fake's own tokens are not: /cluster/resources asked
for a type its schema does not hold - pool, which an answer names but a request
may not ask for - is a 400 with the schema's words (ENUM_REFUSED); and a
configuration's PUT or POST that sends no key and deletes none, digest aside, is
update_vm_api's 500 (NO_OPTIONS). ?type=sdn is [] to every token, as the host
answered it.

A token made through /access is refused (401, AUTH_FAILED, the body empty) for a
wrong secret, past its own expire or its user's, or while its user is disabled
(PUT /access/users/<userid> with expire or enable); a request with no token is
401 NO_TICKET. A 400 names each parameter it refuses in its errors, and every
refusal's body says its words again as its message. The path is read as Proxmox
reads one: decoded, then split, an empty part dropped; a form's fields are
split on & or ;.

A second token id, "noagent", stands for a token created without the
guest-agent privilege (VM.Monitor on PVE 8, VM.GuestAgent.Audit on 9): every
request is accepted except the agent's, which is refused with 403.

For `aw status`: /cluster/resources?type=storage lists
each storage the token may audit with its fill, and ?type=node the nodes, with
no statistics, as a token without Sys.Audit sees them - but a node a fixture
grants Sys.Audit on (PUT /api2/json/fake/privileges?token=&path=/nodes/<node>
&privs=Sys.Audit), listed with NODE_STATS. A running VM is listed
with its CPU, memory and uptime, and /nodes/<node>/qemu/<id>/status/current,
rrddata (a day of points), pending, cloudinit (each cloud-init value as the
drive the last start of Proxmox's made holds it, the config's own as pending
where they differ), and the agent's get-osinfo and get-fsinfo
answer as Proxmox VE does; PUT /api2/json/fake/rrd-missing?vmid= has a VM's
rrddata answer RRD_MISSING, as a new VM's does until pvestatd has seen it.
memhost and the pressure figures are VE 9's: the fake
reports them only once /version says 9 or later, and a day of rrddata is 1440
points then, 70 on 8. /nodes/<node>/storage/<id>/content lists the disks on a
storage (a made token's, only the disks of the VMs it holds VM.Config.Disk on, as
Proxmox's content index checks each volume). Pending lists a VM's config with nothing waiting for a restart, and
every VM's root disk is 11 GiB used of 31. A clone's config carries the
template's meta ctime, as Proxmox VE 9.2's did when it was checked against a real
clone; the moment it was made is its disk's ctime, in the storage's content, which
PUT /api2/json/fake/disk-ctime?vmid=&ctime= sets for a fixture's VM made earlier.
The template's config has a SMBIOS UUID (smbios1), and each clone one of its own, so a VM made again at the same ID
has another, as Proxmox gives them: what the runs file a VM's SSH host key under.

A VM's configuration is written as qemu-server's PVE/API2/Qemu.pm writes it. A PUT or POST of it that sends digest is
refused, nothing written, unless that is the digest its GET gives now; one that sends none is taken, and digest is never
kept in the configuration. Before anything else, as Proxmox's schema does, a PUT or POST whose sshkeys is not of
Proxmox's urlencoded format once the form is decoded (URLENCODED: a bare % taken, a + refused), whose description is
past NOTES_MOST characters, or whose digest is past DIGEST_MOST, is refused, nothing written. A POST's task checks the
digest and the lock again when it ends, as Proxmox's worker does under the VM's lock, and fails, writing nothing, where
a write made since changed the one or set the other; a resize's task checks the VM's lock and a digest it was sent so,
and a start's, stop's or shutdown's the lock, a start's then that the VM is not running already. A deletion of a running
VM is refused at the call. While a clone or a deletion runs, the VM's configuration holds lock ("clone", "destroyed"),
and a configuration write to it, a PUT or a POST, is refused as locked (update_vm_api's check_lock): for a clone's new
VM, the source's reading, as no case of experiment 6 wrote to one while it was cloned (locks/new-vm-during-clone met
only the 403 of a token with nothing on it, and locks/during-clone wrote to it once its clone had ended). A
configuration write to a clone's source waits on the file lock the clone's worker holds until the clone ends, and is
then taken: the host's (locks/during-clone: the source's PUT, 200 once the clone ended, 1.2 s after it was sent), a
POST's the source's reading, update_vm_api taking the same lock; the fake ends the clone's task first, and a clone past
lock_config's ten seconds is not modelled. A deletion of a VM whose configuration holds a lock starts a task that fails
so. A description is kept as sent, but for its trailing white space, which Proxmox drops when it reads one back, and
given back by GET. A clone takes description, over its source's and held to no limit, pool, which it joins when its
task ends, target - another node,
where the source's disk is on a storage shared there - and storage, its disk's storage, one the node has; it never lands
on a VMID that is taken. One onto a VMID this node's VM holds is refused at the call; one onto a VMID a container or
another node's VM holds passes it, as Proxmox's check reads this node's files alone, and fails in its task. Until its
task's status is first polled, or it ends, a clone's new VM holds Proxmox's placeholder alone (CLONE_PLACEHOLDER, under
lock: clone), then the configuration sent. Sent no description, a clone takes its source's notes and tags, as the host's
did; PUT /api2/json/fake/clone-inherits?tags=&description= (1, the host's, until then) stops a clone taking either; a
storage a fixture lists as <name>:<type>:shared is shared. A clone's SMBIOS UUID is a new one, or the next PUT
/api2/json/fake/clone-uuid?uuid= queued, each spent by one clone that passes its call, so that a test knows the identity
a VM it has not made yet will have. PUT /api2/json/fake/nextid-taken?vmid= has the next GET of /cluster/nextid answer
vmid, as Proxmox answers a VMID that another run's clone takes before this one's lands, once. Each refusal's status and
words are the constants below the imports, each with the case of experiment 6 it holds, or the reason the host did not
settle it (card A21).

Where Proxmox takes two calls and fails the loser in its worker, PUT /api2/json/fake/clone-race has the next clone onto
a VMID this node's VM holds, and the next configuration POST with a stale digest, each pass the call as the loser of a
race did, answer a UPID and fail in its task, changing nothing: the clone with the words its worker finds, the lock's
timeout while the winner's clone runs, its log saying LOCK_WAIT first, else that the file exists; the POST with the
digest's refusal, after LOCK_WAIT and LOCK_GOT. Each is armed
unless the fixture gives it 0 (clone=0, config=0, which also disarms one armed before), and each is spent once it has
changed an outcome.

Every call that answers a UPID makes a task of it, its UPID as Proxmox makes one - its type, its VM, a clone's source,
and the token's full ID - recorded by it in <state_dir>/tasks.json, and its status every field Proxmox gives - and what
the call changes is changed when its task ends, but for a clone's VM, there
from the call and locked until then, and a deletion's, locked until it goes. A task ends at once, until a fixture has
those made after it run with PUT /api2/json/fake/task-polls?polls=N: then its status says running to its first N
polls and ends at the next, or when PUT /api2/json/fake/task-end?upid= ends it, or with no upid every running task,
as its worker ends whether or not anyone asks. It ends OK, its log "TASK OK"; or with the error PUT
/api2/json/fake/task-fail?error=&type= planted for the next task (of that type, where one is given), changing nothing
- a failed clone leaves no VM - its log "TASK ERROR: <error>"; or with the warnings PUT
/api2/json/fake/task-warn?warning=&type= planted for the next task (of that type, where one is given), one a line of
warning: a success, as Proxmox counts it, its change made, its exit status "WARNINGS: <n>" and its log each warning as
"WARN: <warning>", then "TASK WARNINGS: <n>", as Proxmox's worker logs them (TASK_WARNINGS). Its log gives its lines
from start, at most limit, every one for limit=0, with their total. A UPID the fake never made is answered as stopped
and OK, with an empty log, as before.

The seed route's files are answered as Proxmox VE 9.2.27 answered them in experiment 8 (X8, 2026-12-14; card B15).
A node's storages that take files (FILE_STORAGES: on pve, local, a directory taking iso and import) are apart from
those its listing gives, a VM's disks' alone. POST /nodes/<node>/storage/<storage>/upload reads a multipart/form-data
body whose fields come in pveproxy's order, content, checksum-algorithm, checksum and then the file (filename), and
any other order is a 400 with an empty body; POST .../download-url (content, filename, url, checksum,
checksum-algorithm) fetches what PUT /api2/json/fake/served?url=&path= serves at that URL, the file at path. Each
answers a task, an upload's imgcopy and a download's its file's name, which holds the file to the digest it was given
once the whole file is there, and fails, keeping nothing, where it differs (CHECKSUM_MISMATCH); else it keeps the file,
a name already there replaced without a word, under <state_dir>/files/<storage>/<content>/<name>, and lists each in
<state_dir>/files.json by its volume ID; GET .../content lists them beside the VMs' disks, by a content query too. A
download's checksum and checksum-algorithm come together or not at all (CHECKSUM_ALONE, the 400). A file's name is
held to its content's endings (FILE_SUFFIXES). Under
enforcement, an upload refused for a privilege whose body is past UPLOAD_CUT has its connection closed before its body
is read, with no status, and one at or under it is read whole and refused; a download-url refused is the bare 403. POST
/nodes/<node>/qemu creates a VM, its disk on a storage of the node's listing imported from a file
(scsi0=<storage>:0,import-from=<volume>, its other options kept on the disk), a CD-ROM's ISO a file too
(ide2=<volume>,media=cdrom), in its task, which
fails where a file is not there; its keys are checked at the call as a configuration's write's are, by the table's rows;
tags in it are checked in its task on /vms/<vmid>, which the VM's pool does not reach
yet, a made token's create failing there with the 403's words and making nothing. DELETE
/nodes/<node>/storage/<storage>/content/<volume>, the volume ID sent encoded as one segment, removes a file in its
task. PUT /api2/json/fake/drop?suffix=&methods= has the next request of methods (POST by default) to a path ending with
suffix done, and its answer dropped, the connection closed with nothing said.

The base template's build through the API (card E16), from X8's run: a node's storage listing with a content query of
neither images nor rootdir gives the FILE_STORAGES that take that content, local for iso and import; a configuration's
write of a drive <storage>:cloudinit keeps <storage>:vm-<vmid>-cloudinit,media=cdrom, the fake's own form, a block
storage's (X8 case 8 saw a file storage's, <storage>:<vmid>/vm-<vmid>-cloudinit.qcow2,media=cdrom). The seed's seal is
the fake's own model of it: PUT /api2/json/fake/seal?after=N has a running VM whose ide2 is an iso volume power itself
off on its own status/current read after N such reads, whatever its agent did, as the seal powers off once cloud-init
ends (engine/seed.py); with no seal set, or after=-1, it never does, as a seed whose cloud-init never ends (X8 cases 12
and 13). Whether its agent answers is AGENT_READY's, as for any VM, but where the seal is given seconds as well,
&ready=R&until=U&off=O, each counted from that VM's first status/current read while sealed: its agent answers from R
seconds to U alone, and it powers off on its first read at O or later, as X8's agent answered for a few seconds and
stopped answering before the seal's power-off.

PUT /api2/json/fake/hold?suffix=&methods=&param= has the next request of methods (PUT by default) to a path ending with
suffix, and carrying param where one is given, done as any other is and its answer held back: the fake writes
<state_dir>/held, the request's method and path, once the request is done, and answers it when a test makes
<state_dir>/release (HOLD_MOST seconds at most), removing both. Holds armed one after another are taken in order, each
looked for once the one before has held its request. The fake answers one request at a time, so nothing else is
answered meanwhile: a call whose answer is outstanding, as a slow host's is, during which a test can stop the run that
sent it.

A HEAD is answered 501, as pveproxy answers it, token or not. PUT /api2/json/fake/tokenless?answer=none has every
request with no token go unanswered from then on, the connection closed with nothing said: something answering in the
host's place, which can tell the probes aw init sends with no token from the request that carries one. PUT
/api2/json/fake/redirect?location= has the next request that carries a token answered 302, to location, once: a
client that followed it would carry the token there.

GET /nodes/<node>/status answers a node's CPU threads, memory and uptime as Proxmox VE 9 does (NODE_STATS's figures,
the shape read from the API's schema and not yet from a real host), to a token with Sys.Audit on /nodes/<node>, which
PUT /api2/json/fake/privileges grants; to any other, 403, as Proxmox refuses it.

Usage: fake_pve_api.py <port> <certfile> <keyfile> <state_dir> <expected_token_secret>
"""

import hashlib
import importlib.util
import json
import re
import ssl
import sys
import time
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import unquote, unquote_plus

# What Proxmox VE 9.2 answered in experiment 6 (VE 9.2.21, 2026-11-22), each constant with the case of the result it
# came from (card A21); where the host did not settle one, it is the reading of Proxmox's source - qemu-server's
# PVE/API2/Qemu.pm, pve-guest-common's PVE/AbstractConfig.pm, pve-storage's PVE/Storage.pm - marked so, with why.
# A configuration write whose digest is not the configuration's, at the call for a PUT or a POST stale when it is sent,
# and in the task of a POST stale by its end and of a resize sent one (notes/digest, locks/two-posts, locked/backup).
# A digest in capitals, of 40 zeros or not hex is the same mismatch (notes/digest).
DIGEST_REFUSED_STATUS = 500
DIGEST_REFUSED = "checksum mismatch (file change by other user?)"
# The schema's bound on digest (maxLength 40, the host's API schema), past which it is a 400 under its name, in the
# words notes/size gave for a description: not sent to the host.
DIGEST_MOST = 40
DIGEST_TOO_LONG = "value may only be {most} characters long"
# A configuration write to a VM whose configuration holds a lock, at the call; a start's and a resize's, in their task
# (locked/backup). A deletion of a stopped VM that holds one fails in its task: the source's reading, as the host's
# locked VM was running by then (vzdump starts it), and its deletion met DESTROY_RUNNING.
LOCKED_STATUS = 500
LOCKED = "VM is locked ({lock})"
# The lock a running clone leaves in its new VM's configuration (create/full, t9/killed-run); the one a running
# deletion leaves is the source's reading: no deletion's reader saw a lock at 50 ms polls (small/delete-reader), and
# none was made to fail part way.
CLONE_LOCK = "clone"
DELETION_LOCK = "destroyed"
# A clone onto a VMID this node's VM holds, at the call, whether or not the token may see that VM
# (refuse/exists-visible, refuse/exists-unseen).
CLONE_EXISTS = "unable to create VM {newid}: config file already exists"
# Whether a clone onto a VMID that a container or another node's VM holds passes the call, which reads this node's
# qemu-server/ files alone, and fails in its task with CLONE_TAKEN: the source's reading (PVE::Cluster's
# check_vmid_unused), as the host had one node and no container.
CLONE_TAKEN_IN_TASK = True
CLONE_TAKEN = "{kind} {newid} already exists on node '{node}'"
# The task of a clone that lost the race for its VMID: it waits a second for the new VM's file lock, which the winner's
# task holds, logging LOCK_WAIT first, and fails so, never with "already exists" (refuse/race, small/task-status). A
# power task waits ten seconds for the same lock (create/full's shutdown sent just after a start).
CLONE_LOCK_TIMEOUT = "can't lock file '/var/lock/qemu-server/lock-{newid}.conf' - got timeout"
LOCK_WAIT = "trying to acquire lock..."
# A configuration POST's worker that got the lock it waited for (locks/two-posts: its log's second line).
LOCK_GOT = " OK"
# The description a clone's new VM holds while its task runs, before its worker writes the configuration sent
# (t9/killed-run, create/full's reader: no configuration, then this under lock: clone, then the whole).
CLONE_PLACEHOLDER = " qmclone temporary file"
# A start of a running VM, in its task; a deletion of one, at the call (power/start-then-shutdown).
ALREADY_RUNNING = "VM {vmid} already running"
DESTROY_RUNNING_STATUS = 500
DESTROY_RUNNING = "VM {vmid} is running - destroy failed"
# What Proxmox takes off the end of a description when it reads one back: trailing spaces and newlines, and nothing
# else, leading spaces, \r\n, tabs, % and non-ASCII kept (notes/trailing, notes/chars).
NOTES_TRAILING = r"\s+\Z"
# A configuration write's description past 8192 characters, counted as characters, not bytes: 8192 taken, 8193
# refused, 8192 two-byte characters taken; a clone's is held to no bound, 65536 taken (notes/size,
# notes/clone-description). A parameter the schema refuses, the words in the answer's errors under its name.
NOTES_MOST = 8192
NOTES_REFUSED_STATUS = 400
NOTES_REFUSED = "value may only be {limit} characters long"
# A configuration write whose sshkeys, once the form is decoded, is not of Proxmox's urlencoded format: the key plain
# and one with a + refused, a bare % and %zz taken (notes/sshkeys). The value said, in the answer's errors.
SSHKEYS_REFUSED_STATUS = 400
SSHKEYS_REFUSED = "invalid format - invalid urlencoded string: {value}"
URLENCODED = r"[-%a-zA-Z0-9_.!~*'()]*"
# A clone's target or storage that will not do: each a 500, the source's reading, as the host had one node and the
# trial named its own storages alone.
NO_SUCH_NODE = "no such cluster node '{node}'"
NO_SUCH_STORAGE = "storage '{storage}' does not exist"
STORAGE_NOT_ON_NODE = "storage '{storage}' is not available on node '{node}'"
STORAGE_NOT_SHARED = "can't clone to non-shared storage '{storage}'"
DISK_NOT_SHARED = "can't clone VM to node '{node}' (VM uses local storage)"
# A linked clone that names a storage, which clone_vm dies on before it checks a storage: a 500, the source's reading,
# as experiment 6 sent a linked clone no storage (outside/two-storages), and the words a VE 8 host said to 2.x's
# proxmox_vm_full_clone: false before present.yml left the storage out.
LINKED_STORAGE = "parameter 'storage' not allowed for linked clones"
# A request of a token made through /access that lacks a privilege, under enforcement (PUT /api2/json/fake/enforce):
# the path and the privilege, or each of two that would do joined by "|" (reads/full's content of local); and for the
# or of two paths, a clone's VM.Allocate on its pool's or on its new VM's, and for a token's call on tokens, the words
# alone (refuse/no-pool, refuse/no-such-pool, auth/token-api). A clone into a pool that does not exist is refused so
# too: the token's missing VM.Allocate on that pool's path is said before check_pool_exist.
PERMISSION_REFUSED_STATUS = 403
PERMISSION_REFUSED = "Permission check failed ({path}, {privilege})"
PRIVILEGES_JOINED = "|"
PERMISSION_REFUSED_ANY = "Permission check failed"
# The declared check of GET /access/permissions for another userid, on /access (auth/permissions), and of a request
# to a node the cluster does not have, on that node's path (auth/400).
DECLARED_AUDIT = "Sys.Audit"
# A privilege a task's worker checks, a resize's on the storage of the disk it grows: the call is taken, and the task
# fails with the refusal's status and words (least/d-Datastore.AllocateSpace).
IN_TASK = "{status} {why}"
# A call no row of the engine's table names, refused the same way: the fake's own words, since Proxmox keeps no table;
# and a configuration's key that no row of its call covers.
NO_ROW = "Permission check failed (no row of the engine's table names {method} {path})"
NO_KEY = "Permission check failed (no row of the engine's table covers the key {key} of {method} {path})"
# A GET row that neither its request's path nor its parameters place, on a route that lists no entry of its kind
# (LISTINGS): checked by nothing, so refused the same way, in the fake's own words.
NO_PLACE = "Permission check failed (nothing {method} {path} names or lists places the row of {privilege} on a {kind})"
# A value a parameter's enumeration does not hold, as pve-common's JSONSchema refuses it: a 400, the words under the
# parameter's name; the cluster's listing takes these types alone, pool among none. The source's reading: the trial
# asked for none outside them. type=sdn answers [] to every token (reads/*).
ENUM_REFUSED_STATUS = 400
ENUM_REFUSED = "value '{value}' does not have a value in the enumeration '{values}'"
RESOURCE_TYPES = ("vm", "storage", "node", "sdn")
# A configuration's write that sends no key and deletes none, digest aside, after its declared check (least/*,
# w:nothing). Answered so to a token made through /access; the fake's own tokens keep the plain answer.
NO_OPTIONS_STATUS = 500
NO_OPTIONS = "no options specified"
# What Proxmox's schema says of a parameter it refuses, a 400: the answer's message, and the errors by parameter
# (auth/400, notes/size).
PARAMETERS_REFUSED = "Parameter verification failed."
# A role made with a privilege Proxmox VE 9 does not define, and one whose ID starts with PVE in any case: each the
# schema's 400 under its parameter (the host's roottests, (i) and (h)). A role that exists, NoAccess among them, is
# create_role's "already exists".
INVALID_PRIVILEGE = "invalid format - invalid privilege '{privilege}'\n"
ROLE_NAMESPACE = "cannot use role ID starting with the (case-insensitive) 'PVE' namespace"
# An ACL entry's path Proxmox does not know, for root (the host's roottests, (l)): the schema's 400 under path.
ACL_PATH_REFUSED = "invalid ACL path '{path}'"
# A pool ID the format refuses, a space or a : in it, a 400 under poolid; a nested ID whose parent does not exist,
# create_pool's 500 (the host's roottests, (l); auth/pool-writes). GET /pools with type and no poolid: a 400 under
# poolid.
POOL_ID = r"[A-Za-z0-9.\-_]+(?:/[A-Za-z0-9.\-_]+){0,2}"
POOL_ID_REFUSED = "invalid format - pool name '{pool}' contains invalid characters\n"
POOL_NO_PARENT = "parent '{parent}' of pool '{pool}' does not exist"
POOL_TYPE_ALONE = "missing property required by 'type'"
# A method a path does not have, POST /pools/<poolid> among them (auth/pool-writes, auth/400).
NOT_IMPLEMENTED = "Method '{method} {path}' not implemented"
# A token's ID, two characters at least (the host's pveum, (l)), and what the schema says of another.
TOKEN_ID = r"[A-Za-z][A-Za-z0-9.\-_]+"
TOKEN_ID_REFUSED = "value does not match the regex pattern"
# A request whose token is refused - a wrong secret, one that is no UUID, a token past its expire, a user past its own
# or disabled, a secret replaced by regenerate - and one with no token: a 401 with these words alone in the status line,
# the body empty (auth/secrets, auth/expiry).
AUTH_FAILED = "Authentication failed!"
NO_TICKET = "No ticket"
# An administrator's session (experiment X6a, PVE 9.2.27): the cookie its ticket is sent in, the header a write carries
# its CSRF value in, a write without the right one, and a login Proxmox does not take - a wrong user, password or
# one-time code - each a 401 with these words alone, the body empty. The name a session stands in for a token's under in
# the handler, which no token of /access can take (TOKEN_ID: two characters at least, and none is made of it here).
SESSION_COOKIE = re.compile(r"(?:^|[;\s])PVEAuthCookie=([^;]*)")
CSRF_HEADER = "CSRFPreventionToken"
CSRF_REFUSED = "Permission denied - invalid csrf token"
LOGIN_REFUSED = "authentication failure"
SESSION = "ticket"
# How long a ticket POST /access/ticket gives is taken, in seconds (PUT /api2/json/fake/ticket-lifetime).
TICKET = {"lifetime": 7200.0}
# What calls.log writes in place of a login's secrets, and the administrator fixture's, by the route they are sent to:
# a mark, as it writes a token's name and never its secret (card B14).
STRUCK_PARAMS = {"access/ticket": ("password", "tfa-challenge"), "fake/administrator": ("password", "code")}
STRUCK = "<struck>"
# A guest agent's call, refused with a 500 before the agent is asked, as qemu-server's assert_agent_available refuses
# it: no agent key in the configuration, running or stopped, before anything else; the VM stopped; its agent not
# answering, after three seconds for agent 1 and at once for agent 0 (create/full, power/start-then-shutdown).
AGENT_REFUSED_STATUS = 500
NO_AGENT = "No QEMU guest agent configured"
VM_NOT_RUNNING = "VM {vmid} is not running"
AGENT_NOT_RUNNING = "QEMU guest agent is not running"
# A VM's rrddata before pvestatd has made its file, a new VM's (least/full): PUT /api2/json/fake/rrd-missing?vmid=.
RRD_MISSING = (
    "RRD error: rrdcached@unix:/var/run/rrdcached.sock: rrd_fetch_r failed: opening"
    " '/var/lib/rrdcached/db/pve-vm-9.0/{vmid}': No such file or directory"
)
# The exit status of a task whose worker logged warnings and went on, which Proxmox counts a success, and the last line
# of its log (PVE::RESTEnvironment's worker; PVE::Tools::upid_read_status reads the one from the other); each warning
# is a line of its own before it. The source's reading: no task of the trial ended with warnings (tasks/kinds).
TASK_WARNINGS_STATUS = "WARNINGS: {count}"
TASK_WARNINGS = "TASK WARNINGS: {count}"
TASK_WARN = "WARN: {warning}"
# The seed route's files (card B15), as Proxmox VE 9.2.27 answered them in experiment 8 (X8, 2026-12-14). An upload's
# fields, in the order pveproxy's multipart reader takes them: any other order is a 400 with an empty body (case 3).
UPLOAD_FIELDS = ("content", "checksum-algorithm", "checksum", "filename")
UPLOAD_ORDER_STATUS = 400
# A file's name its content does not take: an import named .img (case 2); an ISO's endings read in pve-storage's source.
FILE_NAME_REFUSED = "invalid filename or wrong extension"
FILE_SUFFIXES = {"iso": (".iso", ".img"), "import": (".qcow2", ".raw", ".vmdk", ".ova", ".ovf")}
# A wrong digest, found once the whole file is there: the task fails, leaving no file (cases 2 and 3).
CHECKSUM_MISMATCH = "checksum mismatch: got '{got}' != expect '{want}'"
# An upload refused for a privilege: the host closed an 846 MB image's connection in the middle of its body, no status
# said, and read a small ISO whole before its 403 (case 3). Where between the two it closes was not found: the fake's.
UPLOAD_CUT = 1024 * 1024
# A download's checksum and its algorithm, each of which the host's schema requires of the other (X8's source excerpt:
# checksum requires checksum-algorithm): one without the other is the schema's 400, in the fake's own words.
CHECKSUM_ALONE = "missing property - '{given}' requires this property"
# Each file's format in a content listing, by its name's ending (pve-storage's parse_volname, read in its source).
FILE_FORMATS = {".iso": "iso", ".img": "iso", ".qcow2": "qcow2", ".raw": "raw", ".vmdk": "vmdk", ".ova": "ova"}
# A storage that takes no such content (pve-storage's upload, read in its source).
CONTENT_REFUSED = "storage '{storage}' does not support '{content}' content"
# A file a create or a removal names that is not there, and a URL no fixture serves: the fake's own words.
NO_VOLUME = "volume '{volume}' does not exist"
NOT_SERVED = "download failed: nothing at {url}"
# A volume ID of another storage than the path's (pve-manager's Content.pm, read in its source).
VOLUME_MISMATCH = "storage ID mismatch ({given} != {storage})"

PORT = int(sys.argv[1])
CERT, KEY = sys.argv[2], sys.argv[3]
STATE_DIR = Path(sys.argv[4])
TOKEN_SECRET = sys.argv[5]
TOKEN_RE = re.compile(r"^PVEAPIToken=([^!]+)!([^=]+)=(.*)$")
# Accepted everywhere but at the guest agent, like a token whose role lacks
# the guest-agent privilege.
NOAGENT_TOKEN_ID = "noagent"
NODE = "pve"
# Listed by /nodes and /cluster/resources, but every request to it fails the
# way pveproxy fails one it cannot forward to a node that is powered off.
DOWN_NODE = "pve2"
# Whether that node currently reports. Off, as above, until a fixture turns
# it on with PUT /api2/json/fake/nodes/pve2?status=online - the one thing
# the playbooks' "a node is down" paths cannot otherwise be shown to recover
# from. While it is on, its guests are listed with their names and as
# stopped, the way Proxmox lists guests on a node that has just come back.
NODES_ONLINE = {DOWN_NODE: False}
# What /cluster/resources?type=node says of an online node to a token with Sys.Audit there: 16 CPU threads, 64 GiB of
# memory of which 24 GiB in use, 12% busy.
NODE_STATS = {"maxcpu": 16, "maxmem": 64 * 1024**3, "mem": 24 * 1024**3, "cpu": 0.12, "uptime": 86400}
# Whether its guests are still listed with their names while it is down, as
# in the five minutes before the cluster drops its statistics: on with
# PUT /api2/json/fake/nodes/pve2?status=offline&named=1.
NODES_NAMED = {DOWN_NODE: False}

STATE_DIR.mkdir(parents=True, exist_ok=True)
VMS = {
    9000: {
        "vmid": 9000,
        "name": "ubuntu-24.04-cloudinit",
        "node": NODE,
        "status": "stopped",
        "template": 1,
        # As this version's build makes it with its defaults, as Proxmox VE 9.2 gives its config back (read from a
        # real one, 2026-10-30): a deploy rebuilds a template that differs, so one that did here would send every
        # deploy a test runs to the build. test_aw_engine_template.py holds it to the build.
        "config": {
            "name": "ubuntu-24.04-cloudinit",
            "cores": 2,
            "memory": 2048,
            "cpu": "host",
            "ostype": "l26",
            "scsihw": "virtio-scsi-pci",
            "agent": "enabled=1",
            "serial0": "socket",
            "vga": "serial0",
            "boot": "order=scsi0",
            "ipconfig0": "ip=dhcp",
            "scsi0": "local-lvm:base-9000-disk-0,discard=on,size=3584M",
            "ide2": "local-lvm:vm-9000-cloudinit,media=cdrom",
            "net0": "virtio=BC:24:11:00:23:28,bridge=vmbr0",
            # Every VM's own, as Proxmox gives one to each VM it creates: what a VM's SSH host key is filed under.
            "smbios1": "uuid=9a0e1c2d-3b4f-4a5b-8c6d-7e8f90a1b2c3",
            # 2.x's record line (proxmox.py's TEMPLATE_RECORD), which no build of 3.0's writes: a person's text to the
            # engine, which reads its record block (pve/record.py); test_filters.py's drift of this template reads it.
            "description": "Built by agent-warehouse: build=1;"
            " image=https://cloud-images.ubuntu.com/minimal/releases/noble/release/ubuntu-24.04-minimal-cloudimg-amd64.img;"
            " packages=qemu-guest-agent; sha256=0000000000000000000000000000000000000000000000000000000000000000",
            "template": 1,
            "meta": "creation-qemu=8.1.5,ctime=1760000000",
        },
    },
    # Two guests on the node that is down: a stranger, and one this project
    # created there. Below NEXTID_LOWER, so they never affect the numbering.
    8000: {
        "vmid": 8000,
        "name": "on-a-node-that-is-down",
        "node": DOWN_NODE,
        "status": "unknown",
        "template": 0,
        "config": {"name": "on-a-node-that-is-down"},
    },
    8001: {
        "vmid": 8001,
        "name": "ours-on-a-node-that-is-down",
        "node": DOWN_NODE,
        "status": "unknown",
        "template": 0,
        "config": {"name": "ours-on-a-node-that-is-down", "tags": "agent-warehouse"},
    },
    # A container carrying this project's tag, inside the fleet's numbering:
    # the provision scenario numbers alpha and beta from NEXTID_LOWER and must
    # step over it, and discovery, the listing and the destroy pre-check must
    # all leave it alone for being an lxc, tag or no tag.
    9003: {
        "vmid": 9003,
        "name": "ours-container",
        "node": NODE,
        "type": "lxc",
        "status": "running",
        "template": 0,
        "config": {"hostname": "ours-container", "tags": "agent-warehouse"},
    },
}
# /cluster/nextid answers with the lowest free VMID, as Proxmox does - not the
# highest in use plus one, which never collided with anything and so never
# exercised the fleet's "skip the VMIDs in use" step. Proxmox lets the
# datacenter raise the floor (Datacenter -> Options -> Next free VMID range);
# the fake's floor keeps the fixtures below it out of the numbering.
NEXTID_LOWER = 9001
TASKS = 0
# Each task a call made, by its UPID, as tasks.json in the state directory shows them: its type, the token that made
# it, its VM - the one its call names, a clone's source as Proxmox's UPID names it - whether it is running or stopped,
# how many more polls of its status it answers running to, and the error it ends with, "" for none. With each running
# task, what it does when it ends, given whether it ended OK, and for some what its worker finds when it ends: the error
# that fails it, "" for none.
TASK_RECORDS = {}
TASK_ENDS = {}
TASK_CHECKS = {}
# With a running task, what its worker does by the first poll of its status: a clone's, the configuration it was sent.
TASK_POLLED = {}
# How many polls of its status a task made from now on answers running to: PUT /api2/json/fake/task-polls?polls=N.
TASK_POLLS = {"polls": 0}
# Errors planted for tasks to come, each ending the next task made - of its type, where it names one - once:
# PUT /api2/json/fake/task-fail?error=&type=
TASK_FAIL = []
# Warnings planted for tasks to come, each list the next task's - of its type, where it names one - once:
# PUT /api2/json/fake/task-warn?warning=&type=, one warning a line
TASK_WARN_NEXT = []
# Whether a clone takes its source's tags and its description: PUT /api2/json/fake/clone-inherits?tags=&description=
CLONE_INHERITS = {"tags": 1, "description": 1}
# The SMBIOS UUIDs the next clones take, in order, each spent once: PUT /api2/json/fake/clone-uuid?uuid=
CLONE_UUIDS = []
# The VMIDs the next GETs of /cluster/nextid answer, taken or not, each once: PUT /api2/json/fake/nextid-taken?vmid=
NEXTID_TAKEN = []
# Whether the next clone onto a VMID this node's VM holds, and the next configuration POST with a stale digest, each
# lost a race: its call's checks passed before the winner's change landed, and its task fails.
# PUT /api2/json/fake/clone-race?clone=&config=, each 1 unless given 0
RACE = {"clone": 0, "config": 0}
# VMs whose rrddata answers RRD_MISSING, as a VM pvestatd has not yet seen: PUT /api2/json/fake/rrd-missing?vmid=
RRD_MISSING_VMS = set()
# The guest agent is not up the moment a VM starts. Fail this many polls first
# so the role's wait loop is actually exercised. Counted per VM: with a single
# global counter the first VM absorbed every refusal and the second one's very
# first poll succeeded, so a fleet never exercised the loop more than once.
AGENT_CALLS = {}
AGENT_READY_AFTER = 2
# How many it fails now: AGENT_READY_AFTER until a fixture sets another.
AGENT_READY = {"after": AGENT_READY_AFTER}
# The seed's seal (PUT /api2/json/fake/seal?after=N): -1 never; the status/current reads each VM had while sealed;
# with seconds given, the agent's window and the power-off by time, and when each VM's first read was.
SEAL = {"after": -1, "seconds": None}
SEAL_READS = {}
SEAL_SINCE = {}
# What a VM's agent reports of its network cards in place of agent_interfaces(), by VMID: the agent runs inside the VM,
# so its root chooses what it says. PUT /api2/json/fake/agent-answer?vmid=&result=<JSON>, and with no result, as before.
AGENT_ANSWER = {}
# The files a VM's agent reads to file-read, by VMID and path (PUT /api2/json/fake/agent-file?vmid=&file=&content=, or
# &gone=1 for none); every VM's agent reads a host key of its own at HOST_KEY and cloud-init's BOOT_FINISHED (card L18).
AGENT_FILES = {}
HOST_KEY = "/etc/ssh/ssh_host_ed25519_key.pub"
BOOT_FINISHED = "/var/lib/cloud/instance/boot-finished"
BOOTED = "12.34 - Wed, 16 Dec 2026 12:00:00 +0000 - v. 25.1\n"
NO_FILE = "can't open file - No such file or directory"


def host_key(vmid):
    """The ed25519 host key line a VM's agent reads at HOST_KEY: a blob of OpenSSH's form, its point made from vmid."""
    import base64

    point = hashlib.sha256(f"host key of {vmid}".encode()).digest()
    blob = b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + point
    return f"ssh-ed25519 {base64.b64encode(blob).decode()} root@vm{vmid}\n"


# The listing's lag (see the docstring): how many listings after a status
# change still report the old status, and per VM, that status and how many
# listings it has left.
LISTING_LAG = {"listings": 0}
# Requests to fail, once each and in the order given: the next write, or request of methods (GET,PUT), to a path ending
# with suffix, carrying param where one is given. PUT /api2/json/fake/refuse?suffix=&methods=&param=
REFUSE_NEXT = []
# Requests whose answers are held back, once each and in the order given (see the docstring): the next request of
# methods to a path ending with suffix, carrying param where one is given.
# PUT /api2/json/fake/hold?suffix=&methods=&param=
HOLD_NEXT = []
# The most seconds an answer is held for, released or not.
HOLD_MOST = 60.0
# VMs another run deletes once this one has listed them: gone from the next listing on, so that a delete finds nothing.
# PUT /api2/json/fake/vanish?vmid=
VANISH = {}
STALE = {}
# Guests the listings give with no name or template key (see the docstring), by VMID. PUT /api2/json/fake/unnamed?vmid=
UNNAMED = set()
# What /version reports, and each token's privileges by path where a fixture
# set them: {(token id, path): [privilege, ...]}.
VERSION = {"version": "8.2.4"}
TOKENLESS = {"answer": "401"}
# Where the next requests that carry a token are redirected, one each: PUT /api2/json/fake/redirect?location=
REDIRECT_NEXT = []
PRIVILEGES = {}
# Tokens granted the role on one pool alone, by token id: /cluster/resources lists that pool's members only.
POOL_SCOPE = {}
# The pools POST /pools made, by pool ID: each one's info - its comment, where it was given one - and its storages. A
# guest's pool is its own "pool", as before, so a pool a guest is a member of exists made or not: pool_names() is every
# pool.
POOLS = {}
# What /access made, as Proxmox keeps it in user.cfg: each user's expire; each ACL entry, (path, "user" or "token", its
# ID, the role) to its propagate flag; each token by its full ID, user@realm!tokenid, with its secret (value), privsep,
# expire and comment. Each role's privileges are ROLES, below.
USERS = {}
ACL = {}
TOKENS = {}
# The administrators a fixture made (PUT /api2/json/fake/administrator): each user's password and the one-time code its
# realm asks ("" for none); each ticket POST /access/ticket gave, by its text, with its user and whether it is whole or
# the half a one-time code's second step takes; and the CSRF values given each user, any of which a write of its takes.
LOGINS = {}
SESSIONS = {}
CSRF_VALUES = {}
# The storages that take files, by node, each with the content it takes: local, a directory, as X8 found it. Each file
# they hold, by its volume ID, with its node, size and SHA-256; what a fixture serves at a URL (fake/served), by the
# file's path; and the requests whose answer is dropped (fake/drop), each its path's ending and methods.
FILE_STORAGES = {NODE: {"local": ("iso", "import", "vztmpl", "backup")}}
FILES = {}
SERVED = {}
DROP_NEXT = []


def stand_in():
    """The stand-in pveum beside this file (fake_pve_cli.py), whose lists of what Proxmox VE defines this fake reads
    too; None for a copy of this file alone, as the Molecule scenarios install it, where nothing asks /access for
    them."""
    path = Path(__file__).with_name("fake_pve_cli.py")
    if not path.exists():
        return None
    spec = importlib.util.spec_from_file_location("fake_pve_cli", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CLI = stand_in()
# The privileges Proxmox VE 9 defines, as the stand-in knows them: a role takes these alone.
DEFINED = frozenset({*CLI.COMMON, *CLI.BY_MAJOR[9]}) if CLI else frozenset()
# The roles Proxmox has from the start, which no POST /access/roles makes again: NoAccess, with no privileges,
# Administrator, with every one (the host's look), and the stand-in's own (PVEAuditor). With them, each role /access
# made.
ROLES = {
    "NoAccess": set(),
    "Administrator": set(DEFINED),
    **{name: set(privs) for name, privs in (CLI.DEFAULT["roles"] if CLI else {}).items()},
}
# Proxmox's own roles, which GET /access/roles lists as special.
BUILTIN_ROLES = frozenset(ROLES)
# Whether a made token's requests are held to the engine's table (PUT /api2/json/fake/enforce?on=1), and the table:
# lib/claude_vm/pve/privileges.py, read from the checkout's lib/ beside this file when enforcement is first turned on.
ENFORCE = {"on": 0}
LIB = Path(__file__).resolve().parents[2] / "lib"
TABLE = []
# Under enforcement, each listing of the engine's table by its route, and the kinds of entry it shows only where the
# token holds a row's privilege on them (Handler._sees): a GET row whose kind its request's path and parameters do not
# name is checked so, and only where its route lists that kind, or it is checked by nothing. The cluster's listing names
# a guest's pool only where its pool's row is held (PVE/API2/Cluster.pm); a node's storages and bridges (pve-storage's
# PVE/API2/Storage/Status.pm, pve-manager's PVE/API2/Network.pm); a storage's disks, each by its VM
# (PVE/API2/Storage/Content.pm, check_volume_access; reads/ro, least/d-VM.Config.Disk); and the pools listed with no
# poolid, each by the pool read's row (PVE/API2/Pool.pm; least/d-Pool.Audit's listing, []).
CONTENT_ROUTE = "/nodes/{node}/storage/{storage}/content"
LISTINGS = {
    "/cluster/resources": ("vm", "storage", "node", "pool"),
    "/pools": ("pool",),
    "/nodes/{node}/storage": ("storage",),
    "/nodes/{node}/network": ("bridge",),
    CONTENT_ROUTE: ("vm",),
}


def table():
    """The engine's table of privileges, the one place this fake learns what a call needs."""
    if not TABLE:
        sys.path.insert(0, str(LIB))
        from claude_vm.pve import privileges

        TABLE.append(privileges)
    return TABLE[0]


# GET /access/permissions without a path, for a token made through /access: these paths, every path of an ACL entry and
# its parents, and every pool member's, each where the token holds something (PVE/RPCEnvironment.pm).
TOP_PATHS = ("/", "/access", "/access/groups", "/nodes", "/pool", "/sdn", "/storage", "/vms")
# Each node's storages for VM disks, with their type and free bytes, and its bridges.
STORAGES = {NODE: [{"storage": "local-lvm", "type": "lvmthin", "avail": 412 * 1024**3}]}
BRIDGES = {NODE: ["vmbr0"]}
# Each storage's size, for its fill in /cluster/resources?type=storage: used is
# the size less what STORAGES says is free.
STORAGE_SIZE = 465 * 1024**3
# Every VM's root disk use, as the agent's get-fsinfo reports it.
ROOT_USED = 11 * 1024**3
ROOT_TOTAL = 31 * 1024**3
ROLE = [
    "VM.Allocate",
    "VM.Clone",
    "VM.Config.CPU",
    "VM.Config.Cloudinit",
    "VM.Config.Disk",
    "VM.Config.Memory",
    "VM.Config.Network",
    "VM.Config.Options",
    "VM.PowerMgmt",
    "VM.Audit",
    "Datastore.AllocateSpace",
    "Datastore.Audit",
    "SDN.Use",
]


def privileges(token_id, path):
    """The token's privileges at path, each with its propagate flag: the fixture's, else the whole role.

    The role's guest-agent privilege is this version's, and the noagent token's
    role lacks it. A fixture's "VM.Clone:0" is granted without Propagate.
    """
    if (token_id, path) in PRIVILEGES:
        listed = PRIVILEGES[(token_id, path)]
    else:
        agent = "VM.GuestAgent.Audit" if int(VERSION["version"].split(".")[0]) >= 9 else "VM.Monitor"
        listed = ROLE + ([] if token_id == NOAGENT_TOKEN_ID else [agent])
        # On a pool, the role as 2.x's access script's --pool granted it there: Pool.Audit too.
        if path.startswith("/pool/"):
            listed = [*listed, "Pool.Audit"]
    granted = {}
    for entry in listed:
        name, _, flag = entry.partition(":")
        granted[name] = int(flag or "1")
    return granted


def split_list(raw):
    """A list parameter as Proxmox splits one (PVE::Tools::split_list): on commas, semicolons and white space."""
    return [item for item in re.split(r"[,;\s]+", raw or "") if item]


def decode_urlencoded(data):
    """A form as pve-http-server's decode_urlencoded reads a body or a query (review 12, A28.md): its fields split on
    & or ;, each value cut at its next =, then decoded; a key sent twice, its first value."""
    form = {}
    for field in filter(None, re.split(r"[&;]", data)):
        key, _, value = field.partition("=")
        form.setdefault(unquote_plus(key), unquote_plus(value.partition("=")[0]))
    return form


def deleted_keys(raw):
    """The keys a configuration write's delete names, none where Perl reads it false, "0" too (update_vm_api's
    !$delete_str: review 12, A28.md)."""
    return [] if raw == "0" else split_list(raw)


def truthy(raw):
    """A boolean parameter as Proxmox reads one."""
    return str(raw).lower() in ("1", "true", "yes", "on")


def booted(config):
    """config's onboot as Proxmox's API gives it back, the number 0 or 1, never the form's text it was sent as."""
    if "onboot" in config:
        config["onboot"] = int(truthy(config["onboot"]))


def acl_path(raw):
    """An ACL path as Proxmox keeps it: one / between its parts, none at the end."""
    return "/" + "/".join(part for part in raw.split("/") if part)


def pool_names():
    """Every pool: those POST /pools made, and those a guest is a member of."""
    return set(POOLS) | {vm["pool"] for vm in VMS.values() if vm.get("pool")}


def standing(entry):
    """Whether an ACL entry, (path, kind, who, role), is one a read of user.cfg keeps: a user's, or a token's while that
    token is there (parse_user_config's check_token_exist)."""
    _path, kind, who, _role = entry
    return kind != "token" or who in TOKENS


def acl_roles(kind, who, path):
    """The roles who holds at path from the ACL entries, each with its propagate flag, as Proxmox reads them
    (PVE::AccessControl::roles): from / down to path, the entries naming who at the deepest level that has any win, one
    above path only where it propagates; where NoAccess is among them, NoAccess alone. A token's are its "token"
    entries, a user's its "user" entries."""
    names = [part for part in path.split("/") if part]
    held = {}
    for depth in range(len(names) + 1):
        here, final = "/" + "/".join(names[:depth]), depth == len(names)
        found = {
            role: flag for (at, k, w, role), flag in ACL.items() if (at, k, w) == (here, kind, who) and (final or flag)
        }
        if found:
            held = found
    return {"NoAccess": held["NoAccess"]} if "NoAccess" in held else held


def roles_at(kind, who, path):
    """acl_roles, and where path is a pool member's - a guest's /vms/<id>, a storage's /storage/<id> in each pool that
    holds it - each role held on its pools that path's own lack, without propagate and whatever the pool's entry says;
    but a NoAccess of the path's own is never trumped by a pool's, and a pool's NoAccess leaves NoAccess alone
    (PVE::RPCEnvironment, compile_acl_path)."""
    held = dict(acl_roles(kind, who, path))
    guest = re.fullmatch(r"/vms/(\d+)", path)
    storage = re.fullmatch(r"/storage/([^/]+)", path)
    pools = []
    if guest and VMS.get(int(guest[1]), {}).get("pool"):
        pools = [VMS[int(guest[1])]["pool"]]
    elif storage:
        pools = [name for name, pool in POOLS.items() if storage[1] in pool["storage"]]
    pooled = {}
    for pool in pools:
        pooled.update(acl_roles(kind, who, f"/pool/{pool}"))
    if not pooled or "NoAccess" in held:
        return held
    if "NoAccess" in pooled:
        return {"NoAccess": 0}
    for role in pooled:
        held.setdefault(role, 0)
    return held


def role_privileges(roles):
    """The privileges of roles, each propagating where a role that grants it does."""
    granted = {}
    for role, flag in roles.items():
        for name in ROLES.get(role, ()):
            granted[name] = granted.get(name, 0) or flag
    return granted


def acl_privileges(full_id, path):
    """What a token made through /access holds at path, each privilege with its propagate flag, as Proxmox computes it
    (PVE::RPCEnvironment::permissions): with privsep=0 its user's; with privsep=1 its own entries', cut to what its
    user holds there, propagating only where both do. A session's, by its user's ID alone, is its user's."""
    user = role_privileges(roles_at("user", full_id.split("!", 1)[0], path))
    if "!" not in full_id or not TOKENS[full_id]["privsep"]:
        return user
    own = role_privileges(roles_at("token", full_id, path))
    return {name: int(bool(flag and user[name])) for name, flag in own.items() if name in user}


def acl_permissions(full_id, path=None):
    """GET /access/permissions for a token made through /access: the path asked for, a key even where nothing is held
    there, as Proxmox answers; or each path of TOP_PATHS, of the ACL entries and their parents and of the pools' members
    where the token holds something."""
    if path is not None:
        return {path: acl_privileges(full_id, acl_path(path))}
    paths = set(TOP_PATHS)
    for at, *_ in ACL:
        names = [part for part in at.split("/") if part]
        paths |= {"/" + "/".join(names[:depth]) for depth in range(len(names) + 1)}
    paths |= {f"/vms/{vm['vmid']}" for vm in VMS.values() if vm.get("pool")}
    paths |= {f"/storage/{storage}" for pool in POOLS.values() for storage in pool["storage"]}
    held = {path: acl_privileges(full_id, path) for path in sorted(paths)}
    return {path: privs for path, privs in held.items() if privs}


def logged_params(path, params):
    """params as calls.log writes them: each of STRUCK_PARAMS' for the route path names a mark."""
    struck = STRUCK_PARAMS.get(unquote(path).removeprefix("/api2/json").strip("/"), ())
    return {key: STRUCK if key in struck else value for key, value in params.items()}


def signed_in(user, whole):
    """A ticket for user and its CSRF value, kept, as POST /access/ticket answers them: whole, or the half a one-time
    code's second step takes, which every other call refuses."""
    stamp = f"{int(time.time()):08X}"
    ticket = f"PVE:{user}:{stamp}::{uuid.uuid4().hex}" if whole else f"PVE:!tfa!{user}:{stamp}::{uuid.uuid4().hex}"
    csrf = f"{stamp}:{uuid.uuid4().hex}"
    SESSIONS[ticket] = {"user": user, "whole": whole, "at": time.time()}
    CSRF_VALUES.setdefault(user, set()).add(csrf)
    answer = {"ticket": ticket, "CSRFPreventionToken": csrf, "username": user}
    return answer | ({"cap": {}} if whole else {"NeedTFA": 1})


def outlived(session):
    """Whether a ticket POST /access/ticket gave is older than TICKET's lifetime, and taken no more."""
    return time.time() - session["at"] >= TICKET["lifetime"]


def user_entry(userid, full):
    """A user as GET /access/users lists it; with full, its tokens too, each with its settings."""
    entry = {"userid": userid, **{k: v for k, v in USERS[userid].items() if k in ("enable", "expire", "comment")}}
    if full:
        entry["tokens"] = [
            {"tokenid": full_id.split("!", 1)[1], **token_info(token)}
            for full_id, token in sorted(TOKENS.items())
            if full_id.split("!", 1)[0] == userid
        ] or None
    return entry


def token_info(token):
    """A token's info, as Proxmox answers it."""
    return {"privsep": token["privsep"], "expire": token["expire"], **{k: token[k] for k in ("comment",) if k in token}}


def normalise_tags(raw):
    """Store tags the way Proxmox does.

    proxmox_kvm sends them comma-joined, but PVE stores and returns them
    ";"-joined, lowercased and deduplicated, in alphabetical order. Echoing
    the request back verbatim hid that from every test.
    """
    parts = [t.strip().lower() for t in raw.replace(",", ";").split(";")]
    return ";".join(sorted({t for t in parts if t}))


def mac_for(vmid):
    return f"BC:24:11:{vmid // 65536 % 256:02X}:{vmid // 256 % 256:02X}:{vmid % 256:02X}"


def agent_interfaces(vm):
    """What network-get-interfaces reports: loopback, a docker bridge the role
    must ignore, and the VM's own NIC with its DHCP address."""
    vmid = vm["vmid"]
    return [
        {
            "name": "lo",
            "hardware-address": "00:00:00:00:00:00",
            "ip-addresses": [{"ip-address": "127.0.0.1", "ip-address-type": "ipv4", "prefix": 8}],
        },
        {
            "name": "docker0",
            "hardware-address": "02:42:9A:11:22:33",
            "ip-addresses": [{"ip-address": "172.17.0.1", "ip-address-type": "ipv4", "prefix": 16}],
        },
        {
            "name": "eth0",
            "hardware-address": mac_for(vmid).lower(),
            "ip-addresses": [
                {"ip-address": f"192.0.2.{vmid % 200 + 50}", "ip-address-type": "ipv4", "prefix": 24},
                {"ip-address": "fe80::1", "ip-address-type": "ipv6", "prefix": 64},
            ],
        },
    ]


def guest_type(vm):
    return vm.get("type", "qemu")


UNITS = {"K": 1024, "M": 1024**2, "G": 1024**3, "T": 1024**4}


def disk_bytes(config):
    """scsi0's size=, in bytes, as Proxmox reports maxdisk; 0 when there is none."""
    for option in str(config.get("scsi0", "")).split(","):
        if option.startswith("size=") and option[-1:] in UNITS:
            return int(float(option[5:-1]) * UNITS[option[-1]])
    return 0


def version_9():
    return int(VERSION["version"].split(".")[0]) >= 9


def live(vm):
    """A running VM's CPU, memory and uptime, the same each time it is asked; nothing for one that is not."""
    vmid, maxmem = vm["vmid"], int(vm["config"].get("memory", 512)) * 1024**2
    if vm["status"] != "running":
        return {"cpu": 0, "mem": 0, "uptime": 0}
    stats = {"cpu": round((vmid % 7 + 1) / 50, 4), "mem": maxmem * 3 // 8, "uptime": 3600 * (vmid % 50 + 1)}
    if version_9():
        stats["memhost"] = maxmem // 2
    return stats


def resource(vm):
    entry = {
        "vmid": vm["vmid"],
        "node": vm["node"],
        "type": guest_type(vm),
        "status": vm["status"],
        "id": f"{guest_type(vm)}/{vm['vmid']}",
        # What a guest is given, as Proxmox lists it: cores, and bytes.
        "maxcpu": int(vm["config"].get("cores", 1)),
        "maxmem": int(vm["config"].get("memory", 512)) * 1024**2,
        "maxdisk": disk_bytes(vm["config"]),
        "disk": 0,
        **live(vm),
    }
    # Proxmox fills name, template and the real status from the node's
    # statistics, which the cluster drops five minutes after a node stops
    # reporting. A guest on a node that is down is therefore listed with
    # neither, and consumers that index `name` without a default fall over.
    if (vm["node"] != DOWN_NODE or NODES_ONLINE[DOWN_NODE] or NODES_NAMED[DOWN_NODE]) and vm["vmid"] not in UNNAMED:
        entry["name"] = vm["name"]
        entry["template"] = vm["template"]
    if vm["node"] == DOWN_NODE and NODES_ONLINE[DOWN_NODE]:
        entry["status"] = "stopped"
    # PVE leaves the key out for a guest with no tags, rather than sending "".
    # Always sending it hid that anything filtering on tags has to allow for
    # a VM without the attribute at all.
    if vm["config"].get("tags"):
        entry["tags"] = vm["config"]["tags"]
    return entry


def lagged(entries):
    """entries, a listing's, each guest's status as the listing gives it while the lag is on (see the docstring): the
    status from before its last start or stop, for as many listings, of the cluster or of a pool, as the lag said."""
    for entry in entries:
        stale = STALE.get(entry.get("vmid"))
        if stale:
            entry["status"] = stale[0]
            stale[1] -= 1
            if stale[1] <= 0:
                del STALE[entry["vmid"]]
    return entries


def resource_for(vm, pooled):
    """resource(vm) as the token sees it: as Proxmox (PVE/API2/Cluster.pm), the pool a guest is a member of only where
    the token may audit that pool (pooled), and no key for one that is in none."""
    entry = resource(vm)
    if vm.get("pool") and pooled:
        entry["pool"] = vm["pool"]
    return entry


def storage_resource(node, entry):
    """A storage of node's, as /cluster/resources?type=storage lists it, with its fill."""
    return {
        "id": f"storage/{node}/{entry['storage']}",
        "type": "storage",
        "storage": entry["storage"],
        "node": node,
        "plugintype": entry["type"],
        "maxdisk": STORAGE_SIZE,
        "disk": STORAGE_SIZE - entry["avail"],
        "status": "available" if entry.get("active", 1) else "unknown",
        "shared": entry.get("shared", 0),
        "content": "images,rootdir",
    }


def node_status():
    """GET /nodes/<node>/status, as Proxmox VE 9 answers it (the shape read from the API's schema, the source's
    reading: experiment 6 read its status alone, reads/*): NODE_STATS's threads, memory and uptime, the rest made up."""
    total, used = NODE_STATS["maxmem"], NODE_STATS["mem"]
    return {
        "uptime": NODE_STATS["uptime"],
        "cpu": NODE_STATS["cpu"],
        "wait": 0,
        "loadavg": ["0.50", "0.40", "0.30"],
        "cpuinfo": {"cpus": NODE_STATS["maxcpu"], "cores": NODE_STATS["maxcpu"] // 2, "sockets": 1, "hvm": "1"},
        "memory": {"total": total, "used": used, "free": total - used, "available": total - used},
        "pveversion": f"pve-manager/{VERSION['version']}/fake",
    }


def pool_members(pool, kind=None):
    """A pool's members, as GET /pools?poolid= lists them: its guests by VMID, as /cluster/resources lists each, then
    its storages the cluster has, on this node where it has one; kind, qemu, lxc or storage, keeps that kind alone."""
    guests = sorted((vm for vm in VMS.values() if vm.get("pool") == pool), key=lambda vm: vm["vmid"])
    members = [resource(vm) for vm in guests if kind in (None, guest_type(vm))]
    storages = sorted(POOLS.get(pool, {}).get("storage", ())) if kind in (None, "storage") else []
    for storage in storages:
        held = [(node, e) for node, entries in STORAGES.items() for e in entries if e["storage"] == storage]
        held.sort(key=lambda found: found[0] != NODE)
        members += [storage_resource(*held[0])] if held else []
    return members


CLOUDINIT_KEY = re.compile(r"ciuser|cipassword|citype|ciupgrade|sshkeys|nameserver|searchdomain|ipconfig\d+")


def cloudinit_values(vm):
    """GET .../cloudinit as Proxmox VE's cloudinit_pending answers it: each cloud-init value of the config, with the
    drive's own as value and the config's as pending where they differ, then each the drive holds and the config no
    longer does, as a delete; the password masked."""
    drive, config, found = vm.get("cloudinit") or {}, vm["config"], []
    for key in sorted(k for k, v in config.items() if CLOUDINIT_KEY.fullmatch(k) and v):
        item = {"key": key, "value": config[key]} if drive.get(key) == config[key] else {"key": key}
        if drive.get(key) != config[key]:
            item.update({"pending": config[key], **({"value": drive[key]} if key in drive else {})})
        found.append(item)
    found += [{"key": key, "delete": 1} for key in sorted(drive) if not config.get(key)]
    for item in found:
        if item["key"] == "cipassword":
            item.update({name: "**********" for name in ("value", "pending") if name in item})
    return found


def save_state():
    STATE_DIR.joinpath("state.json").write_text(json.dumps(VMS, indent=2, sort_keys=True))


def save_files():
    STATE_DIR.joinpath("files.json").write_text(json.dumps(FILES, indent=2, sort_keys=True))


def keep_file(node, volume, data):
    """volume, storage:content/name, kept: its bytes under <state_dir>/files, in place of any of that name."""
    storage, _, rest = volume.partition(":")
    kept = STATE_DIR / "files" / storage / rest
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_bytes(data)
    FILES[volume] = {"node": node, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    save_files()


def multipart(body, content_type):
    """A multipart/form-data body's parts, in order, each its name, its file's name ("" for none) and its bytes; None
    where it is not one."""
    found = re.search(r"boundary=([^;\s]+)", content_type)
    if not found:
        return None
    pieces = body.split(b"--" + found.group(1).encode())
    if len(pieces) < 3 or pieces[0] or pieces[-1] not in (b"--", b"--\r\n"):
        return None
    parts = []
    for piece in pieces[1:-1]:
        head, sep, value = piece.removeprefix(b"\r\n").partition(b"\r\n\r\n")
        named = re.search(rb'name="([^"]*)"(?:; filename="([^"]*)")?', head)
        if not sep or not named or not value.endswith(b"\r\n"):
            return None
        parts.append((named.group(1).decode(), (named.group(2) or b"").decode(), value[:-2]))
    return parts


def create_volumes(params):
    """A create's volumes: the storages its disks are made on, and the files it reads - each disk's import-from and
    each CD-ROM's ISO - by volume ID."""
    made, read = set(), set()
    for key, value in params.items():
        if not re.fullmatch(VOLUME_KEY, key) or ":" not in str(value):
            continue
        first, *options = str(value).split(",")
        if "media=cdrom" in options:
            read.add(first)
            continue
        made.add(first.split(":", 1)[0])
        read |= {option.removeprefix("import-from=") for option in options if option.startswith("import-from=")}
    return sorted(made), sorted(read)


def save_tasks():
    STATE_DIR.joinpath("tasks.json").write_text(json.dumps(TASK_RECORDS, indent=2, sort_keys=True))


def new_task(kind, vmid, owner, end=None, error=None, check=None, said=(), polled=None):
    """A task of kind for VM vmid, made by the token owner, its UPID as Proxmox makes one (create/full: its type, its
    VM, a clone's source, and the token's full ID): it runs for the polls TASK_POLLS says, then ends with error, or the
    one planted for it, or what check() finds when it ends, or OK; end(ok) is what it does when it ends; said, what its
    worker logs before its last line; polled(), what it does by the first poll of its status."""
    global TASKS
    TASKS += 1
    upid = f"UPID:{NODE}:{0x1000 + TASKS:08X}:{0x2000:08X}:{int(time.time()):08X}:{kind}:{vmid}:{owner}:"
    if error is None:
        planted = next((i for i, (only, _) in enumerate(TASK_FAIL) if only in ("", kind)), None)
        error = "" if planted is None else TASK_FAIL.pop(planted)[1]
    warned = next((i for i, (only, _) in enumerate(TASK_WARN_NEXT) if only in ("", kind)), None)
    warnings = [] if warned is None else TASK_WARN_NEXT.pop(warned)[1]
    TASK_RECORDS[upid] = {
        "type": kind,
        "owner": owner,
        "vmid": vmid,
        "status": "running",
        "polls": TASK_POLLS["polls"],
        "error": error,
        # Only where some were planted, so that a record is what it always was otherwise.
        **({"warnings": warnings} if warnings else {}),
        **({"said": list(said)} if said else {}),
    }
    TASK_ENDS[upid] = end
    TASK_CHECKS[upid] = check
    if polled:
        TASK_POLLED[upid] = polled
    if not TASK_POLLS["polls"]:
        end_task(upid)
    save_tasks()
    return upid


def end_task(upid):
    """The task stops, failing with what its worker finds where nothing failed it before, and does what it does when it
    ends."""
    record = TASK_RECORDS[upid]
    record["status"] = "stopped"
    polled = TASK_POLLED.pop(upid, None)
    if polled:
        polled()
    check = TASK_CHECKS.pop(upid, None)
    if check and not record["error"]:
        record["error"] = check()
    end = TASK_ENDS.pop(upid, None)
    if end:
        end(not record["error"])
    save_tasks()


def task_lines(record):
    """A task's log, as Proxmox's ends one: nothing yet while it runs, then what its worker logged and each warning,
    and TASK OK, or TASK ERROR and its error, or TASK WARNINGS and how many where there were some."""
    if record["status"] == "running":
        return []
    warnings = record.get("warnings", [])
    said = [*record.get("said", []), *(TASK_WARN.format(warning=warning) for warning in warnings)]
    if record["error"]:
        return [*said, f"TASK ERROR: {record['error']}"]
    return [*said, TASK_WARNINGS.format(count=len(warnings)) if warnings else "TASK OK"]


def task_status(upid, record):
    """A task's status, as Proxmox gives it (small/task-status): its UPID's fields, the user and the token's ID apart,
    and a stopped one's exitstatus."""
    _, node, pid, pstart, starttime, kind, vmid, owner, _ = upid.split(":")
    user, _, tokenid = owner.partition("!")
    status = {
        "id": vmid,
        "node": node,
        "pid": int(pid, 16),
        "pstart": int(pstart, 16),
        "starttime": int(starttime, 16),
        "status": record["status"],
        "tokenid": tokenid,
        "type": kind,
        "upid": upid,
        "user": user,
    }
    return status | ({"exitstatus": task_exitstatus(record)} if record["status"] == "stopped" else {})


def task_exitstatus(record):
    """How a stopped task ended, as its status says: its error, WARNINGS and how many, or OK."""
    if record["error"]:
        return record["error"]
    warnings = record.get("warnings", [])
    return TASK_WARNINGS_STATUS.format(count=len(warnings)) if warnings else "OK"


def agent_refusal(vm):
    """Why Proxmox refuses a guest agent's call to vm before it asks the agent (qemu-server's assert_agent_available):
    no agent key, then the VM stopped, then an agent turned off, which never answers; "" where the agent is asked."""
    if "agent" not in vm["config"]:
        return NO_AGENT
    if vm["status"] != "running":
        return VM_NOT_RUNNING.format(vmid=vm["vmid"])
    return "" if agent_on(vm["config"]) else AGENT_NOT_RUNNING


def agent_on(config):
    """Whether a VM's configuration turns its guest agent on: its agent option enabled, written as Proxmox takes it
    ([enabled=]1, then its other keys); off where it has none, as Proxmox's default is."""
    for part in str(config.get("agent", "")).split(","):
        key, sep, value = part.partition("=")
        if (value if sep else key).strip().lower() in ("1", "on", "yes", "true") and (not sep or key == "enabled"):
            return True
    return False


def config_digest(config):
    """The digest of a VM's configuration, which changes with any change to it."""
    return hashlib.sha1(json.dumps(config, sort_keys=True).encode()).hexdigest()


def notes_refusal(params):
    """NOTES_REFUSED, where a description sent to a VM's configuration is longer than NOTES_MOST characters; else "".
    A clone's description is not held to it: clone_vm's own parameter has no bound."""
    if len(params.get("description", "")) > NOTES_MOST:
        return NOTES_REFUSED.format(limit=NOTES_MOST)
    return ""


# A configuration's keys that hold a volume on a storage, as qemu-server's foreach_volume finds them, and the storage
# a VM's state is saved on.
VOLUME_KEY = r"(?:scsi|ide|sata|virtio|unused)\d+|efidisk0|tpmstate0"


def volume_storages(config):
    """Every storage config's disks are on, a CD-ROM's and a cloud-init drive's aside, and its vmstatestorage, sorted:
    what a clone that names no storage, or a linked one, is checked on (outside/two-storages; qemu-server's
    check_storage_access_clone)."""
    held = {
        str(value).split(":", 1)[0]
        for key, value in config.items()
        if re.fullmatch(VOLUME_KEY, key) and ":" in str(value) and "media=cdrom" not in str(value)
    }
    return sorted(held | ({config["vmstatestorage"]} if config.get("vmstatestorage") else set()))


def net_bridges(config):
    """Every bridge config's network cards are on, sorted: what a clone is checked on for its source's bridges
    (least/d-SDN.Use; qemu-server's clone_vm, "on any used bridge/vnet")."""
    bridges = set()
    for key, value in config.items():
        match = re.search(r"(?:\A|,)bridge=([^,]+)", str(value)) if re.fullmatch(r"net\d+", key) else None
        if match:
            bridges.add(match.group(1))
    return sorted(bridges)


def notes_kept(description):
    """A description as Proxmox reads it back, NOTES_TRAILING taken off its end."""
    return re.sub(NOTES_TRAILING, "", description) if NOTES_TRAILING else description


def shared(node, storage):
    """Whether node has storage, and it is shared."""
    return any(entry["storage"] == storage and entry.get("shared") for entry in STORAGES.get(node, []))


def clone_node(node, params):
    """The node a clone made on node lands on: its target, where it names another."""
    target = params.get("target") or node
    return node if target == "localhost" else target


def clone_refusal(vm, node, params):
    """Why Proxmox refuses a clone of vm, on node, its target or its storage (PVE/API2/Qemu.pm's clone_vm, and
    PVE/Storage.pm's storage_check_enabled); "" when it takes them."""
    target, storage = clone_node(node, params), params.get("storage")
    if target not in {NODE, DOWN_NODE, *NODES_ONLINE}:
        return NO_SUCH_NODE.format(node=target)
    if storage:
        holding = {held for held, entries in STORAGES.items() for entry in entries if entry["storage"] == storage}
        if not holding:
            return NO_SUCH_STORAGE.format(storage=storage)
        if target != node and target not in holding:
            return STORAGE_NOT_ON_NODE.format(storage=storage, node=target)
        if target != node and not shared(target, storage):
            return STORAGE_NOT_SHARED.format(storage=storage)
    elif target != node and not shared(node, str(vm["config"].get("scsi0", "")).split(":", 1)[0]):
        return DISK_NOT_SHARED.format(node=target)
    return ""


def on_storage(volume, storage):
    """A disk's volume, moved to storage where one is named."""
    return f"{storage}:{volume.split(':', 1)[1]}" if storage and ":" in volume else volume


class Handler(BaseHTTPRequestHandler):
    def _params(self):
        length = int(self.headers.get("Content-Length") or 0)
        # A multipart body is read by its route, or before its answer (_answered), never as a form.
        self.pending = length if self.headers.get("Content-Type", "").startswith("multipart/form-data") else 0
        body = decode_urlencoded(self.rfile.read(length).decode() if length and not self.pending else "")
        query = decode_urlencoded(self.path.partition("#")[0].partition("?")[2])
        params = {k: v for k, v in body.items() if v}
        params.update({k: v for k, v in query.items() if v})
        # The form as Proxmox reads it, a key sent with an empty value kept: what a made token's write is held by
        # (_keys, NO_OPTIONS). Every other answer reads params, whose blank values are dropped, as it always did.
        self.form = body | query
        return params

    def _held(self):
        """Where this request's answer is to be held (HOLD_NEXT): said done in <state_dir>/held, then held until
        <state_dir>/release is made, HOLD_MOST seconds at most; both removed."""
        if not self.holding:
            return
        self.holding = False
        held, release = STATE_DIR / "held", STATE_DIR / "release"
        held.write_text(f"{self.command} {self.routed}")
        end = time.monotonic() + HOLD_MOST
        while not release.exists() and time.monotonic() < end:
            time.sleep(0.02)
        held.unlink(missing_ok=True)
        release.unlink(missing_ok=True)

    def _answered(self):
        """Whether this request is answered: a body still unread read first; its answer held where a hold says so; and
        none, the connection closed with nothing said, where a drop says so (DROP_NEXT)."""
        if self.pending:
            self.rfile.read(self.pending)
            self.pending = 0
        if self.dropping:
            self.close_connection = True
            return False
        self._held()
        return True

    def _reply_empty(self, status, reason):
        if not self._answered():
            return
        self.send_response(status, reason)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _reply(self, status, data=None, reason=None, errors=None, total=None):
        # PVE puts the reason for a failure in the HTTP reason phrase, and
        # proxmoxer copies it into the error message ("500 Internal Server
        # Error: VM 4013 is not running"). Callers pattern-match that message,
        # so the fake has to say what Proxmox says. A parameter it refuses is
        # named in the answer's errors, with why; and a refusal's body says it
        # again as its message, with a newline but for a 501's (experiment 6).
        self.replied = status
        said = {"message": reason + ("" if status == 501 else "\n")} if status >= 400 and reason else {}
        counted = {"total": total} if total is not None else {}
        payload = json.dumps({"data": data, **({"errors": errors} if errors else {}), **said, **counted}).encode()
        if not self._answered():
            return
        self.send_response(status, reason)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _refused(self, label, why):
        """Proxmox's refusal of a write: a 500, its sentence after the label the API gives it."""
        return self._reply(500, None, f"{label}: {why}")

    def _parameters_refused(self, errors):
        """Parameters Proxmox's schema refuses, a 400 with why by each one's name."""
        return self._reply(400, None, PARAMETERS_REFUSED, errors)

    def _notes_refused(self, why):
        """A description past NOTES_MOST, refused as Proxmox's schema refuses a parameter."""
        return self._reply(NOTES_REFUSED_STATUS, None, PARAMETERS_REFUSED, {"description": why})

    def _sshkeys_refused(self, value):
        """An sshkeys that is not of Proxmox's urlencoded format, refused as Proxmox's schema refuses a parameter."""
        why = SSHKEYS_REFUSED.format(value=value)
        return self._reply(SSHKEYS_REFUSED_STATUS, None, PARAMETERS_REFUSED, {"sshkeys": why})

    def _task(self, kind, vmid, change, check=None, said=()):
        """A task of kind for vmid, made by the token of this request, that makes change when it ends OK: when check()
        finds nothing to fail it, where there is one; said, what its worker logs first."""
        error = self.in_task or None
        return new_task(kind, vmid, self.owner, lambda ok: ok and change(), error=error, check=check, said=said)

    def _refusal(self, method, parts, params):
        """Under enforcement, why the engine's table refuses this request of a made token; "" where it may go on. Each
        row of its call, in the table's order, is held on the ACL paths its path names, or its parameters, or its VM's
        configuration (_named), by acl_privileges, which answers GET
        /access/permissions too: any of its privileges held on every path of one of its kinds lets it through. A GET row
        of neither is a listing's, where its route lists that kind (LISTINGS), whose entries are each shown only where
        every such row is held (self.entries, _sees); one whose route lists no such kind is checked by nothing, and
        refused. A row with keys, of a configuration's write, is held only where the request sends or deletes one of
        them, a key sent with an empty value among them, and a key no row of the call covers is refused. A resize's
        storage is checked in its task (self.in_task). A task's owner needs nothing to read it. A call no row names, a
        key, or a row nothing places, is refused, and recorded in unmatched.log for harness.fake_fleet(enforce=True) to
        fail on. Each row the request is decided by - held on a path, read by a listing (_sees), or needing nothing -
        is recorded in decided.log (_decided)."""
        path = "/" + "/".join(part.replace("/", "%2F") for part in parts)
        rows = table().for_request(method, path, self._rows())
        if not rows:
            self._unmatched({"method": method, "path": path})
            return NO_ROW.format(method=method, path=path)
        sent = self._keys(self.form) if any(call.keys for call, _ in rows) else set()
        uncovered = sorted(sent - {key for call, _ in rows for key in call.keys})
        if uncovered:
            self._unmatched({"method": method, "path": path, "key": uncovered[0]})
            return NO_KEY.format(key=uncovered[0], method=method, path=path)
        task = TASK_RECORDS.get(parts[3], {}) if parts[2:3] == ["tasks"] and len(parts) > 3 else {}
        for call, at in rows:
            row = table().ROWS.index(call)
            if not call.privileges:
                self._decided(row, "nothing")
                continue
            if task.get("owner") == self.owner:
                continue
            if call.keys and not sent & set(call.keys):
                continue
            named = [
                [one] if one else self._named(kind, parts, params) for kind, one in zip(call.kinds, at, strict=True)
            ]
            named = [paths for paths in named if paths is not None]
            said = PRIVILEGES_JOINED.join(call.privileges)
            if not named and method == "GET":
                if call.kinds[0] in LISTINGS.get(call.route, ()):
                    self.entries.setdefault(call.kinds[0], []).append((row, call.privileges))
                    continue
                self._unmatched({"method": method, "path": path, "row": row})
                return NO_PLACE.format(method=method, path=path, privilege=said, kind=call.kinds[0])
            if not named:
                return PERMISSION_REFUSED.format(path=call.kinds[0], privilege=said)
            if any(named):
                self._decided(row, "path")
            lacking = [
                [one for one in paths if not set(call.privileges) & set(acl_privileges(self.owner, one))]
                for paths in named
            ]
            if all(lacking):
                if len(call.kinds) > 1:
                    return PERMISSION_REFUSED_ANY
                refused = PERMISSION_REFUSED.format(path=lacking[0][0], privilege=said)
                if parts[4:] == ["resize"] and call.kinds[0] == "storage":
                    self.in_task = self.in_task or IN_TASK.format(status=PERMISSION_REFUSED_STATUS, why=refused)
                    continue
                return refused
        return ""

    @staticmethod
    def _unmatched(entry):
        """A request of a made token the engine's table has no row for, or a key, or a row nothing places, recorded for
        harness.fake_fleet."""
        with STATE_DIR.joinpath("unmatched.log").open("a") as log:
            log.write(json.dumps(entry) + "\n")

    def _decided(self, row, by):
        """That this request of a made token was decided by the table's row at index row of ROWS, by: held on a path
        it was checked on ("path"), read by a listing for its entries ("listing"), or needing nothing ("nothing"). Once
        a request each, in decided.log, for the test that every row is one the fake decides a request the client sends
        by."""
        if (row, by) in self.decided:
            return
        self.decided.add((row, by))
        entry = {"row": row, "by": by, "method": self.command, "path": self.routed}
        with STATE_DIR.joinpath("decided.log").open("a") as log:
            log.write(json.dumps(entry) + "\n")

    @staticmethod
    def _keys(form):
        """The configuration's keys a write sends or deletes, as Proxmox checks them: every key of the form but digest
        and delete, one sent with an empty value too, and each key delete names (qemu-server's update_vm_api, which
        checks every key of %$param)."""
        return {key for key in form if key not in ("digest", "delete")} | set(deleted_keys(form.get("delete")))

    def _no_options(self):
        """Whether a configuration's write of a made token sends no key and deletes none, digest aside, which
        update_vm_api refuses (NO_OPTIONS) whatever the token holds: an empty delete is none, and delete=0."""
        return self.made and not set(self.form) - {"digest", "delete"} and not deleted_keys(self.form.get("delete"))

    @staticmethod
    def _named(kind, parts, params):
        """The ACL paths a call names in its parameters, or its VM's configuration does, for a row of kind that its
        path does not name: a pool by pool, any /pools call's by poolid, the pool read's and an administrator's pool
        writes alike (experiment 6a; before the pool is looked for, so one that is not there is the 403 too), a clone's
        new VM by newid, a storage by storage - a full clone's alone - and a clone's with none, or a linked clone's,
        every storage its source's disks are on (qemu-server's check_storage_access_clone; outside/two-storages), a
        clone's bridges, every one its source's network cards are on, none for a source with none (least/d-SDN.Use), a
        resize's the storage of the disk it grows (resize_vm), and a create's by its parameters (X8).
        None for a listing, and for a pool a clone does not name: the new VM's path is then the clone's one way through
        the or of its declared check."""
        vmid = int(parts[3]) if len(parts) > 3 and parts[2] == "qemu" and parts[3].isdigit() else None
        clone = vmid is not None and parts[4:] == ["clone"]
        resize = vmid is not None and parts[4:] == ["resize"]
        if parts == ["pools"] and kind in ("pool", "poolid"):
            return [f"/pool/{params['poolid']}"] if params.get("poolid") else None
        if kind == "pool" and params.get("pool"):
            return [f"/pool/{params['pool']}"]
        if kind == "realm" and "@" in params.get("userid", ""):
            return [f"/access/realm/{params['userid'].rpartition('@')[2]}"]
        if kind == "acl" and params.get("path"):
            return [acl_path(params["path"])]
        if kind == "new" and clone and params.get("newid"):
            return [f"/vms/{params['newid']}"]
        linked = clone and str(params.get("full", "")) == "0"
        if kind == "storage" and params.get("storage") and not linked:
            return [f"/storage/{params['storage']}"]
        if kind == "storage" and clone and vmid in VMS:
            return [f"/storage/{storage}" for storage in volume_storages(VMS[vmid]["config"])]
        if kind == "storage" and resize and vmid in VMS:
            return ["/storage/" + str(VMS[vmid]["config"].get(params.get("disk", ""), "")).split(":", 1)[0]]
        if kind == "bridge" and clone and vmid in VMS:
            return [f"/sdn/zones/localnetwork/{bridge}" for bridge in net_bridges(VMS[vmid]["config"])]
        if parts[2:] == ["qemu"] and len(parts) == 3:
            # A create's (qemu-server's create_vm and check_storage_access; X8 cases 4 and 5): its new VM by vmid, the
            # storage of each disk it makes, the storage of each file it reads, and its network cards' bridges.
            made, read = create_volumes(params)
            if kind == "new" and params.get("vmid"):
                return [f"/vms/{params['vmid']}"]
            if kind == "storage":
                return [f"/storage/{storage}" for storage in made]
            if kind == "source":
                return sorted({f"/storage/{volume.split(':', 1)[0]}" for volume in read})
            if kind == "bridge":
                return [f"/sdn/zones/localnetwork/{bridge}" for bridge in net_bridges(params)]
        return None

    def _sees(self, kind, path, plain):
        """Whether this request's token sees the entry of kind at path in a listing: under enforcement, a made token
        where it holds, for each row of its call that names that kind, any of the privileges the row names, each row
        recorded as one the request was decided by, and nowhere where no row of its call names that kind; any other,
        the plain answer, plain."""
        if not self.enforced:
            return plain
        if kind not in self.entries:
            return False
        granted = set(acl_privileges(self.owner, path))
        for row, _ in self.entries[kind]:
            self._decided(row, "listing")
        return all(set(held) & granted for _, held in self.entries[kind])

    def _holds_rows(self, route, kind, at):
        """Whether this request's made token holds at, for each row of the table's on route that is checked first on
        kind, any of the privileges the row names."""
        granted = set(acl_privileges(self.owner, at))
        rows = [call for call in table().CALLS if call.route == route and call.kinds[:1] == (kind,)]
        return all(set(call.privileges) & granted for call in rows)

    def _pooled(self, vm, token_id):
        """Whether the cluster's listing names vm's pool to this request's token: where it may audit that pool."""
        if not vm.get("pool"):
            return False
        at = f"/pool/{vm['pool']}"
        return self._sees("pool", at, "Pool.Audit" in privileges(token_id, at))

    def _pools(self, method, poolid, params, token, deprecated):
        """/pools, and the deprecated /pools/<poolid>, as pve-manager's PVE/API2/Pool.pm answers them."""
        if method == "POST" and deprecated:
            return self._reply(501, None, NOT_IMPLEMENTED.format(method=method, path=self.routed))
        if poolid and not re.fullmatch(POOL_ID, poolid):
            return self._parameters_refused({"poolid": POOL_ID_REFUSED.format(pool=poolid)})
        if method == "GET" and not poolid and params.get("type"):
            return self._parameters_refused({"poolid": POOL_TYPE_ALONE})
        if method == "GET" and not poolid:
            # The pools the token may read, each with its comment.
            audited = [
                name
                for name in sorted(pool_names())
                if self._sees("pool", f"/pool/{name}", "Pool.Audit" in privileges(token.group(2), f"/pool/{name}"))
            ]
            return self._reply(200, [{"poolid": name, **POOLS.get(name, {}).get("info", {})} for name in audited])
        if not poolid:
            return self._reply(400, None, "Parameter verification failed.")
        if method == "GET":
            if poolid not in pool_names():
                return self._reply(500, None, f"pool '{poolid}' does not exist")
            info = POOLS.get(poolid, {}).get("info", {})
            listed = {"poolid": poolid, **info, "members": lagged(pool_members(poolid, params.get("type")))}
            # The deprecated form answers the one pool, not a list of it.
            return self._reply(200, listed if deprecated else [listed])
        if method == "POST":
            if poolid in pool_names():
                return self._refused("create pool failed", f"pool '{poolid}' already exists")
            if not re.match(r"[A-Za-z]", poolid):
                return self._refused("create pool failed", "pool name must start with a letter")
            parent = poolid.rpartition("/")[0]
            if parent and parent not in pool_names():
                return self._refused("create pool failed", POOL_NO_PARENT.format(parent=parent, pool=poolid))
            POOLS[poolid] = {"info": {"comment": params["comment"]} if params.get("comment") else {}, "storage": set()}
            return self._reply(200, None)
        if method == "PUT":
            return self._pool_update(poolid, params)
        if method == "DELETE":
            if poolid not in pool_names():
                return self._refused("delete pool failed", f"pool '{poolid}' does not exist")
            guests = sorted(vm["vmid"] for vm in VMS.values() if vm.get("pool") == poolid)
            if guests:
                return self._refused("delete pool failed", f"pool '{poolid}' is not empty (contains VM {guests[0]})")
            held = {e["storage"] for entries in STORAGES.values() for e in entries}
            stored = sorted(POOLS[poolid]["storage"] & held)
            if stored:
                return self._refused(
                    "delete pool failed", f"pool '{poolid}' is not empty (contains storage '{stored[0]}')"
                )
            del POOLS[poolid]
            for entry in [entry for entry in ACL if entry[0] == f"/pool/{poolid}"]:
                del ACL[entry]
            return self._reply(200, None)
        return self._reply(501, None)

    def _pool_update(self, poolid, params):
        """PUT /pools: a comment, guests and storages added or taken away, every one checked before any is written."""
        label = "update pools failed"
        if poolid not in pool_names():
            return self._refused(label, f"pool '{poolid}' does not exist")
        pool = POOLS.setdefault(poolid, {"info": {}, "storage": set()})
        delete, move = truthy(params.get("delete")), truthy(params.get("allow-move"))
        moved, storages = {}, set(pool["storage"])
        for word in split_list(params.get("vms")):
            if not word.isdigit():
                return self._reply(400, None, "Parameter verification failed.")
            vmid = int(word)
            if vmid not in VMS:
                # The fake's own refusal: it keeps a guest's pool on the guest, so a VMID with no guest has nowhere.
                return self._refused(label, f"VM {vmid} does not exist")
            member = moved.get(vmid, VMS[vmid].get("pool"))
            if delete and member != poolid:
                return self._refused(label, f"VM {vmid} is not a pool member")
            if not delete and member == poolid:
                return self._refused(label, f"VM {vmid} is already a pool member")
            if not delete and member and not move:
                return self._refused(label, f"VM {vmid} belongs already to pool '{member}' and 'allow-move' is not set")
            moved[vmid] = None if delete else poolid
        for storage in split_list(params.get("storage")):
            if delete and storage not in storages:
                return self._refused(label, f"Storage '{storage}' is not a pool member")
            if not delete and storage in storages:
                return self._refused(label, f"Storage '{storage}' is already a pool member")
            (storages.discard if delete else storages.add)(storage)
        # An empty comment removes it, its key gone from the answer (the host's roottests).
        if self.form.get("comment"):
            pool["info"]["comment"] = self.form["comment"]
        elif "comment" in self.form:
            pool["info"].pop("comment", None)
        pool["storage"] = storages
        for vmid, member in moved.items():
            if member:
                VMS[vmid]["pool"] = member
            else:
                VMS[vmid].pop("pool", None)
        save_state()
        return self._reply(200, None)

    def _user_cfg(self, method, handle):
        """A request on what Proxmox keeps in user.cfg, handled: a write that takes writes the file back from what its
        read parsed, which left out each ACL entry naming a token that was gone (standing), so those are dropped then;
        a token deleted by this write keeps its own until the next."""
        # upstream: pve-access-control src/PVE/AccessControl.pm, parse_user_config ("ignore invalid acl token") and
        # src/PVE/API2/User.pm, remove_token (the token alone out of user.cfg, its ACL entries written back)
        gone = [entry for entry in ACL if not standing(entry)]
        self.replied = 0
        handle()
        if method != "GET" and self.replied == 200:
            for entry in gone:
                ACL.pop(entry, None)

    def _access(self, method, rest, params):
        """Users, roles, ACL entries and a user's tokens, as pve-access-control's API2 modules answer them. Every other
        path under /access is unknown here, as before."""
        if rest == ["users"] and method == "POST":
            userid = params.get("userid", "")
            if not userid:
                return self._reply(400, None, "Parameter verification failed.")
            if userid in USERS:
                return self._refused("create user failed", f"user '{userid}' already exists")
            groups = split_list(params.get("groups"))
            if groups:
                # The fake has no groups.
                return self._refused("create user failed", f"no such group '{groups[0]}'")
            USERS[userid] = {
                "expire": int(params.get("expire", "0")),
                "enable": int(truthy(params.get("enable", "1"))),
                **({"comment": params["comment"]} if params.get("comment") else {}),
            }
            return self._reply(200, None)
        if len(rest) == 2 and rest[0] == "users" and method == "PUT":
            # A user's expire and enable changed, as update_user changes them: its tokens are refused once either says.
            if rest[1] not in USERS:
                return self._refused("update user failed", f"no such user ('{rest[1]}')")
            if "expire" in params:
                USERS[rest[1]]["expire"] = int(params["expire"])
            if "enable" in params:
                USERS[rest[1]]["enable"] = int(truthy(params["enable"]))
            return self._reply(200, None)
        if rest == ["roles"] and method == "POST":
            roleid = params.get("roleid", "")
            if not roleid:
                return self._reply(400, None, PARAMETERS_REFUSED)
            if not DEFINED:
                return self._reply(501, None, "no list of Proxmox VE's privileges beside this copy of the fake")
            privs = split_list(params.get("privs"))
            unknown = [privilege for privilege in privs if privilege not in DEFINED]
            refused = {"roleid": ROLE_NAMESPACE} if roleid.lower().startswith("pve") else {}
            refused |= {"privs": INVALID_PRIVILEGE.format(privilege=unknown[0])} if unknown else {}
            if refused:
                return self._parameters_refused(refused)
            if roleid in ROLES:
                return self._refused("create role failed", f"role '{roleid}' already exists")
            privs = set(privs)
            ROLES[roleid] = privs
            return self._reply(200, None)
        if len(rest) == 2 and rest[0] == "roles" and method == "PUT":
            # As update_role: the role must exist; its privileges, held to those defined, are appended with append=1
            # and replace the role's otherwise.
            privs = split_list(params.get("privs"))
            unknown = [privilege for privilege in privs if privilege not in DEFINED]
            if unknown:
                return self._parameters_refused({"privs": INVALID_PRIVILEGE.format(privilege=unknown[0])})
            if rest[1] not in ROLES:
                return self._refused("update role failed", f"role '{rest[1]}' does not exist")
            ROLES[rest[1]] = (ROLES[rest[1]] if truthy(params.get("append", "0")) else set()) | set(privs)
            return self._reply(200, None)
        if rest == ["acl"] and method == "PUT":
            return self._acl(params)
        if rest == ["roles"] and method == "GET":
            listed = [
                {"roleid": roleid, "privs": ",".join(sorted(privs)), "special": int(roleid in BUILTIN_ROLES)}
                for roleid, privs in sorted(ROLES.items())
            ]
            return self._reply(200, listed)
        if rest == ["users"] and method == "GET":
            return self._reply(200, [user_entry(userid, truthy(params.get("full", "0"))) for userid in sorted(USERS)])
        if rest == ["acl"] and method == "GET":
            listed = [
                {"path": path, "type": kind, "ugid": who, "roleid": role, "propagate": flag}
                for (path, kind, who, role), flag in sorted(ACL.items())
                if standing((path, kind, who, role))
            ]
            return self._reply(200, listed)
        if len(rest) == 4 and rest[0] == "users" and rest[2] == "token" and method in ("POST", "PUT", "DELETE"):
            if self.made and not self._manages_tokens(method):
                # The userid-param self rule takes no token, so a token manages no token, its own included, but where
                # its privileges hold what the table's row of the call names on the user (auth/token-api; X6a: an
                # administrator's token without privilege separation makes another user's).
                return self._reply(PERMISSION_REFUSED_STATUS, None, PERMISSION_REFUSED_ANY)
            return self._token(method, rest[1], rest[3], params)
        return self._reply(404, None)

    def _rows(self):
        """The rows this request's made token is held to: the engine's table (ENGINE_ROWS) for a token with privilege
        separation, as the engine's are, so that an administrator's call it sends is a call no row names; the
        administrator's too (ROWS) for a session or a token without it (card B14)."""
        return table().ROWS if self.administers else table().ENGINE_ROWS

    def _manages_tokens(self, method):
        """Whether this request's made token, or session, holds on the user's path what each row of its call on a
        token names, as Proxmox checks it whatever enforcement says; False where the table cannot be read."""
        try:
            rows = table().for_request(method, self.routed, self._rows())
        except ImportError:
            return False
        held = [set(call.privileges) & set(acl_privileges(self.owner, at[0])) for call, at in rows if call.privileges]
        return bool(held) and all(held)

    def _acl(self, params):
        """PUT /access/acl: each role given to, or with delete=1 taken from, each user and token named, at the path."""
        label = "ACL update failed"
        users, tokens, groups = (split_list(params.get(kind)) for kind in ("users", "tokens", "groups"))
        if "path" not in params or "roles" not in params or not (users or tokens or groups):
            return self._reply(400, None, "Parameter verification failed.")
        if CLI and CLI._acl_path(params["path"]) is None:
            return self._parameters_refused({"path": ACL_PATH_REFUSED.format(path=params["path"])})
        roles = split_list(params["roles"])
        for role in roles:
            if role not in ROLES:
                return self._refused(label, f"role '{role}' does not exist")
        if groups:
            return self._refused(label, f"group '{groups[0]}' does not exist")
        for user in users:
            if user not in USERS:
                return self._refused(label, f"user '{user}' does not exist")
        for full_id in tokens:
            if full_id not in TOKENS:
                user, _, tokenid = full_id.partition("!")
                return self._refused(label, f"no such token '{tokenid}' for user '{user}'")
        path, flag = acl_path(params["path"]), int(truthy(params.get("propagate", "1")))
        for role in roles:
            for kind, who in [("user", user) for user in users] + [("token", full_id) for full_id in tokens]:
                if truthy(params.get("delete")):
                    ACL.pop((path, kind, who, role), None)
                else:
                    ACL[(path, kind, who, role)] = flag
        return self._reply(200, None)

    def _token(self, method, userid, tokenid, params):
        """A user's token: made (POST), changed and its secret made again (PUT), or deleted (DELETE)."""
        full_id = f"{userid}!{tokenid}"
        if not re.fullmatch(TOKEN_ID, tokenid):
            return self._parameters_refused({"tokenid": TOKEN_ID_REFUSED})
        if method == "POST":
            if full_id in TOKENS:
                return self._reply(400, None, PARAMETERS_REFUSED)
            if userid not in USERS:
                return self._refused("generating token failed", f"no such user ('{userid}')")
            TOKENS[full_id] = {
                "value": str(uuid.uuid4()),
                "privsep": int(truthy(params.get("privsep", "1"))),
                "expire": int(params.get("expire", USERS[userid]["expire"])),
                **({"comment": params["comment"]} if "comment" in params else {}),
            }
            made = TOKENS[full_id]
            return self._reply(200, {"full-tokenid": full_id, "info": token_info(made), "value": made["value"]})
        made = TOKENS.get(full_id)
        if made is None and method == "DELETE":
            return self._refused("delete token failed", f"no such token '{tokenid}' for user '{userid}'")
        if made is None:
            return self._refused("updating token info failed", f"no such token '{tokenid}' for user '{userid}'")
        if method == "DELETE":
            # As remove_token: the token alone, its ACL entries left in user.cfg (card L43's finding 34; _user_cfg).
            del TOKENS[full_id]
            return self._reply(200, None)
        deleted = split_list(params.get("delete"))
        if any(key != "comment" for key in deleted):
            return self._reply(400, None, "Parameter verification failed.")
        if deleted:
            made.pop("comment", None)
        if "comment" in params:
            made["comment"] = params["comment"]
        for key in ("privsep", "expire"):
            if key in params:
                made[key] = int(truthy(params[key])) if key == "privsep" else int(params[key])
        answer = token_info(made)
        if truthy(params.get("regenerate")):
            made["value"] = str(uuid.uuid4())
            answer |= {"value": made["value"], "full-tokenid": full_id}
        return self._reply(200, answer)

    def _ticket(self, params):
        """POST /access/ticket, as pve-access-control answers it (X6a): a user's password, a whole ticket of its own
        (its renewal, the old one still taken), or a half ticket's second step, tfa-challenge with password
        totp:<code>; where the realm asks a one-time code, the password alone gives the half ticket and NeedTFA."""
        user, password = params.get("username", ""), params.get("password", "")
        login, held = LOGINS.get(user), SESSIONS.get(params.get("tfa-challenge", "")) or SESSIONS.get(password)
        if held and outlived(held):
            return self._reply_empty(401, LOGIN_REFUSED)
        if "tfa-challenge" in params:
            taken = held and not held["whole"] and held["user"] == user and login and login["code"]
            if not (taken and password == f"totp:{login['code']}"):
                return self._reply_empty(401, LOGIN_REFUSED)
            return self._reply(200, signed_in(user, True))
        if held and held["whole"] and held["user"] == user:
            return self._reply(200, signed_in(user, True))
        if not login or password != login["password"]:
            return self._reply_empty(401, LOGIN_REFUSED)
        return self._reply(200, signed_in(user, not login["code"]))

    def _file_refusal(self, node, storage, content, name):
        """Why a file of content named name may not go on storage, as a refusal answered; None where it may."""
        if content not in FILE_STORAGES.get(node, {}).get(storage, ()):
            return self._refused(f"upload to {storage}", CONTENT_REFUSED.format(storage=storage, content=content))
        if not re.fullmatch(r"[^/]+", name) or not name.endswith(FILE_SUFFIXES.get(content, ("",))):
            return self._parameters_refused({"filename": FILE_NAME_REFUSED})
        return None

    def _file_task(self, kind, name, node, volume, data, want, algorithm, missing=""):
        """A task of kind that keeps data as volume once it ends, where data() gives bytes whose digest is want; it
        fails with missing where data() gives None."""
        held = {}

        def check():
            found = data()
            if found is None:
                return missing
            got = hashlib.new(algorithm, found).hexdigest()
            if want and got != want:
                return CHECKSUM_MISMATCH.format(got=got, want=want)
            held["data"] = found
            return ""

        def kept(ok):
            if ok:
                keep_file(node, volume, held["data"])

        return new_task(kind, name if kind == "download" else "", self.owner, kept, check=check)

    def _upload(self, node, storage):
        """POST .../upload: its multipart body read whole, its fields in UPLOAD_FIELDS' order, and an imgcopy task."""
        body = self.rfile.read(self.pending)
        self.pending = 0
        fields = multipart(body, self.headers.get("Content-Type", ""))
        if fields is None or [name for name, _, _ in fields] != list(UPLOAD_FIELDS):
            return self._reply_empty(UPLOAD_ORDER_STATUS, "Bad Request")
        given = {name: value for name, _, value in fields}
        content, name = given["content"].decode(), fields[-1][1]
        refused = self._file_refusal(node, storage, content, name)
        if refused is not None:
            return refused
        algorithm, want = given["checksum-algorithm"].decode(), given["checksum"].decode()
        volume = f"{storage}:{content}/{name}"
        data = given["filename"]
        return self._reply(200, self._file_task("imgcopy", name, node, volume, lambda: data, want, algorithm))

    def _download(self, node, storage, params):
        """POST .../download-url: what SERVED gives at its url fetched in a task named after its file."""
        given = [key for key in ("checksum", "checksum-algorithm") if key in params]
        if len(given) == 1:
            other = ({"checksum", "checksum-algorithm"} - set(given)).pop()
            return self._parameters_refused({other: CHECKSUM_ALONE.format(given=given[0])})
        content, name, url = params.get("content", ""), params.get("filename", ""), params.get("url", "")
        refused = self._file_refusal(node, storage, content, name)
        if refused is not None:
            return refused
        volume = f"{storage}:{content}/{name}"

        def fetched():
            return Path(SERVED[url]).read_bytes() if url in SERVED else None

        algorithm, want = params.get("checksum-algorithm", "sha256"), params.get("checksum", "")
        missing = NOT_SERVED.format(url=url)
        return self._reply(200, self._file_task("download", name, node, volume, fetched, want, algorithm, missing))

    def _remove(self, node, storage, given):
        """DELETE .../content/<volume>: the file removed in an imgdel task, which fails where it is not there."""
        volume = given if ":" in given else f"{storage}:{given}"
        if volume.split(":", 1)[0] != storage:
            why = VOLUME_MISMATCH.format(given=volume.split(":", 1)[0], storage=storage)
            return self._parameters_refused({"volume": why})

        def check():
            return "" if FILES.get(volume, {}).get("node") == node else NO_VOLUME.format(volume=volume)

        def removed(ok):
            if ok:
                del FILES[volume]
                (STATE_DIR / "files" / storage / volume.split(":", 1)[1]).unlink(missing_ok=True)
                save_files()

        return self._reply(200, new_task("imgdel", storage, self.owner, removed, check=check))

    def _create(self, node, params):
        """POST /nodes/<node>/qemu: a VM made in a qmcreate task, its disks imported from files, a CD-ROM's ISO a file,
        a member of pool once it ends; its tags checked in the task on /vms/<vmid> alone (X8 case 4)."""
        if self.made and params.get("pool") and params["pool"] not in pool_names():
            return self._reply(PERMISSION_REFUSED_STATUS, None, PERMISSION_REFUSED_ANY)
        vmid = int(params["vmid"])
        if vmid in VMS:
            return self._reply(500, None, CLONE_EXISTS.format(newid=vmid))
        made, read = create_volumes(params)
        listed = {entry["storage"] for entry in STORAGES.get(node, [])}
        for storage in made:
            if storage not in listed:
                return self._reply(500, None, NO_SUCH_STORAGE.format(storage=storage))
        if self.enforced and "tags" in params:
            options = next(call.privileges for call in table().CALLS if "tags" in call.keys)
            at = f"/vms/{vmid}"
            if not set(options) & set(acl_privileges(self.owner, at)):
                refused = PERMISSION_REFUSED.format(path=at, privilege=PRIVILEGES_JOINED.join(options))
                self.in_task = IN_TASK.format(status=PERMISSION_REFUSED_STATUS, why=refused)

        def check():
            missing = [volume for volume in read if FILES.get(volume, {}).get("node") != node]
            return NO_VOLUME.format(volume=missing[0]) if missing else ""

        def created():
            sizes = {volume: FILES[volume]["size"] for volume in read}
            config = {key: value for key, value in params.items() if key not in ("vmid", "pool")}
            for key, value in params.items():
                first, *options = str(value).split(",")
                imported = [option.removeprefix("import-from=") for option in options if "import-from=" in option]
                if re.fullmatch(VOLUME_KEY, key) and imported:
                    size = sizes[imported[0]]
                    disk = re.sub(r"\D", "", key)
                    kept = "".join(f",{option}" for option in options if "import-from=" not in option)
                    config[key] = f"{first.split(':', 1)[0]}:vm-{vmid}-disk-{disk}{kept},size={size // 1024 or 1}K"
            config["smbios1"] = f"uuid={CLONE_UUIDS.pop(0) if CLONE_UUIDS else uuid.uuid4()}"
            for counted in (AGENT_CALLS, SEAL_READS, SEAL_SINCE):
                counted.pop(vmid, None)
            booted(config)
            VMS[vmid] = {
                "vmid": vmid,
                "name": params.get("name", f"VM {vmid}"),
                "node": node,
                "status": "stopped",
                "template": 0,
                "config": config,
                "disk_ctime": int(time.time()),
                **({"pool": params["pool"]} if params.get("pool") else {}),
            }
            save_state()

        return self._reply(200, self._task("qmcreate", vmid, created, check=check))

    def _handle(self, method):
        # A handler answers every request of its connection: a hold is one request's (HOLD_NEXT), and so is a drop.
        self.holding = False
        self.dropping = False
        path = self.path.partition("#")[0].partition("?")[0]
        params = self._params()
        token = TOKEN_RE.match(self.headers.get("Authorization", ""))
        # A request with no token may carry an administrator's ticket in its cookie, its session.
        cookie = None if token else SESSION_COOKIE.search(self.headers.get("Cookie", ""))
        signed = SESSIONS.get(unquote(cookie.group(1))) if cookie else None
        with STATE_DIR.joinpath("calls.log").open("a") as log:
            # The agent tells a request the playbooks made themselves through
            # `uri` ("ansible-httpget") from one a community.proxmox module
            # made through proxmoxer ("python-requests/...").
            entry = {
                "method": method,
                "path": path,
                "params": logged_params(path, params),
                "token": token and token.group(2),
                "agent": self.headers.get("User-Agent", ""),
                **({"session": signed["user"]} if signed else {}),
            }
            log.write(json.dumps(entry) + "\n")

        if method == "POST" and unquote(path).removeprefix("/api2/json").strip("/") == "access/ticket":
            # Asks no token and no ticket (user => 'world').
            return self._ticket(params)

        if not token and not cookie and TOKENLESS["answer"] == "none":
            self.close_connection = True
            return None
        if method == "HEAD":
            return self._reply_empty(501, "method 'HEAD' not available")
        if cookie and not (signed and signed["whole"] and not outlived(signed)):
            return self._reply_empty(401, AUTH_FAILED)
        if signed and method != "GET" and self.headers.get(CSRF_HEADER) not in CSRF_VALUES[signed["user"]]:
            return self._reply_empty(401, CSRF_REFUSED)
        if signed:
            # A session is answered as its user's token without privilege separation would be, under its user's ID.
            token = TOKEN_RE.match(f"PVEAPIToken={signed['user']}!{SESSION}=")
        # A token made through /access is held to its own secret, until its expire and its user's, while its user is
        # enabled; any other, to the fake's.
        made = token and TOKENS.get(f"{token.group(1)}!{token.group(2)}")
        if signed:
            made = {"privsep": 0, "expire": 0, "value": ""}
        user = USERS.get(token.group(1), {}) if made else {}
        now = time.time()
        expired = made and (0 < made["expire"] <= now or 0 < user.get("expire", 0) <= now or not user.get("enable", 1))
        if not token:
            return self._reply_empty(401, NO_TICKET)
        if expired or (made and token.group(3) != made["value"]) or (not made and token.group(3) != TOKEN_SECRET):
            # Real pveproxy sends 401 with an *empty* body, deliberately
            # withholding the reason; the detail survives only in the HTTP
            # reason phrase. A well-formed {"data": null} here would let the
            # role look better-informed than it can be in production.
            return self._reply_empty(401, AUTH_FAILED)
        # The token a task this request makes is recorded as made by.
        self.owner = signed["user"] if signed else f"{token.group(1)}!{token.group(2)}"
        # Under enforcement a made token is held to the engine's table; what a listing shows it of each kind of entry is
        # the privilege its call's row names (_refusal fills it).
        self.made = bool(made)
        self.administers = self.made and not made["privsep"]
        self.enforced = self.made and bool(ENFORCE["on"])
        self.entries = {}
        self.decided = set()
        # A refusal a task of this request's ends with, its worker's check (_refusal).
        self.in_task = ""

        # The path below the API as Proxmox routes it: decoded whole, then split, an empty part dropped, and a newline
        # at its end let through, as Perl's $ lets it (card B28's spellings).
        decoded = re.sub(r"\n\Z", "", unquote(path)).removeprefix("/api2/json")
        parts = [part for part in decoded.split("/") if part] or [""]
        if parts[:1] == ["nodes"] and parts[2:3] == ["storage"] and parts[4:5] == ["content"] and len(parts) > 6:
            # A volume ID is one segment, its / sent encoded, which the decoding above split (X8's removal).
            parts = [*parts[:5], "/".join(parts[5:])]
        self.routed = "/" + "/".join(parts)
        if token.group(2) == NOAGENT_TOKEN_ID and "agent" in parts:
            vmid = parts[parts.index("agent") - 1]
            return self._reply(403, None, f"Permission check failed (/vms/{vmid}, VM.GuestAgent.Audit)")
        if parts[:2] == ["fake", "tokenless"] and method == "PUT":
            # Not a PVE endpoint: a fixture's answer to a request with no token.
            TOKENLESS["answer"] = params["answer"]
            return self._reply(200, dict(TOKENLESS))
        if parts[:2] == ["fake", "redirect"] and method == "PUT":
            # Not a PVE endpoint: the next request that carries a token is sent elsewhere.
            REDIRECT_NEXT.append(params["location"])
            return self._reply(200, len(REDIRECT_NEXT))
        if REDIRECT_NEXT:
            self.send_response(302, "Found")
            self.send_header("Location", REDIRECT_NEXT.pop(0))
            self.send_header("Content-Length", "0")
            self.end_headers()
            return None
        if parts[:2] == ["fake", "enforce"] and method == "PUT":
            # Not a PVE endpoint: a made token's requests held to the engine's table, or no longer.
            if truthy(params.get("on", "1")):
                try:
                    table()
                except ImportError:
                    return self._reply(501, None, f"no table of the engine's privileges under {LIB}")
            ENFORCE["on"] = int(truthy(params.get("on", "1")))
            return self._reply(200, dict(ENFORCE))
        # The first node makes a call's declared check before it sends the request on, to a node that is down too,
        # which then answers 595 (review 12, A28.md 1): the source's reading, as experiment 6's host had one node.
        if self.enforced and parts[:1] != ["fake"]:
            refused = self._refusal(method, parts, params)
            if refused and self.pending > UPLOAD_CUT:
                self.close_connection = True
                return None
            if refused and parts[4:] == ["download-url"]:
                refused = PERMISSION_REFUSED_ANY
            if refused:
                return self._reply(PERMISSION_REFUSED_STATUS, None, refused)
        if parts[:2] == ["fake", "version"] and method == "PUT":
            # Not a PVE endpoint: a fixture's Proxmox version.
            VERSION["version"] = params["version"]
            return self._reply(200, dict(VERSION))
        if parts == ["version"]:
            release = ".".join(VERSION["version"].split(".")[:2])
            return self._reply(200, {"version": VERSION["version"], "release": release, "repoid": "fake"})
        if parts[:2] == ["fake", "ticket-lifetime"] and method == "PUT":
            # Not a PVE endpoint: how long a ticket is taken, its own given and those to come.
            TICKET["lifetime"] = float(params["seconds"])
            return self._reply(200, dict(TICKET))
        if parts[:2] == ["fake", "administrator"] and method == "PUT":
            # Not a PVE endpoint: a user with a password, Administrator on /, and the one-time code its realm asks where
            # one is given, as an administrator is made on the host.
            USERS.setdefault(params["userid"], {"expire": 0, "enable": 1})
            LOGINS[params["userid"]] = {"password": params["password"], "code": params.get("code", "")}
            ACL[("/", "user", params["userid"], "Administrator")] = 1
            return self._reply(200, None)
        if parts[:2] == ["fake", "stored-acl"] and method == "GET":
            # Not a PVE endpoint: the ACL entries as user.cfg stores them, those naming a deleted token among them.
            listed = [
                {"path": path, "type": kind, "ugid": who, "roleid": role, "propagate": flag}
                for (path, kind, who, role), flag in sorted(ACL.items())
            ]
            return self._reply(200, listed)
        if parts[:2] == ["fake", "privileges"] and method == "PUT":
            # Not a PVE endpoint: a fixture's privileges for one token at one path.
            PRIVILEGES[(params["token"], params["path"])] = [p for p in params.get("privs", "").split(",") if p]
            return self._reply(200, PRIVILEGES[(params["token"], params["path"])])
        if parts == ["access", "permissions"] and made and params.get("userid", self.owner) != self.owner:
            # Another's, its own user's among them.
            return self._reply(403, None, PERMISSION_REFUSED.format(path="/access", privilege=DECLARED_AUDIT))
        if parts == ["access", "permissions"] and made:
            return self._reply(200, acl_permissions(self.owner, params.get("path")))
        if parts == ["access", "permissions"]:
            fixed = [path for token_id, path in PRIVILEGES if token_id == token.group(2)]
            paths = [params["path"]] if "path" in params else ["/vms", *fixed]
            granted = {path: privileges(token.group(2), path) for path in paths}
            return self._reply(200, {path: privs for path, privs in granted.items() if privs})
        if parts[:2] == ["fake", "nodes"] and method == "PUT" and len(parts) == 3:
            # Not a PVE endpoint: a fixture's switch for the node that is down.
            NODES_ONLINE[parts[2]] = params.get("status") == "online"
            NODES_NAMED[parts[2]] = params.get("named") == "1"
            return self._reply(200, {"node": parts[2], "status": params.get("status")})
        if parts == ["nodes"]:
            # A node of any other name a fixture switched on is listed too, with nothing on it: what init reads
            # of a name the API chose.
            others = [{"node": n, "status": "online"} for n, on in NODES_ONLINE.items() if n != DOWN_NODE and on]
            return self._reply(
                200,
                [
                    {"node": NODE, "status": "online"},
                    {"node": DOWN_NODE, "status": "online" if NODES_ONLINE[DOWN_NODE] else "offline"},
                    *others,
                ],
            )
        if parts[:2] == ["fake", "refuse"] and method == "PUT":
            # Not a PVE endpoint: a fixture's one write that fails.
            methods = params.get("methods", "PUT,POST,DELETE").split(",")
            REFUSE_NEXT.append((params["suffix"], methods, params.get("param", "")))
            return self._reply(200, len(REFUSE_NEXT))
        if parts[:2] == ["fake", "served"] and method == "PUT":
            # Not a PVE endpoint: what a URL serves, for download-url to fetch.
            SERVED[params["url"]] = params["path"]
            return self._reply(200, len(SERVED))
        if parts[:2] == ["fake", "drop"] and method == "PUT":
            # Not a PVE endpoint: a fixture's one request whose answer never comes.
            DROP_NEXT.append((params["suffix"], params.get("methods", "POST").split(",")))
            return self._reply(200, len(DROP_NEXT))
        if DROP_NEXT and parts[:1] != ["fake"] and method in DROP_NEXT[0][1]:
            if "/".join(parts).endswith(DROP_NEXT[0][0]):
                DROP_NEXT.pop(0)
                self.dropping = True
        if parts[:2] == ["fake", "hold"] and method == "PUT":
            # Not a PVE endpoint: a fixture's one request whose answer is held back.
            methods = params.get("methods", "PUT").split(",")
            HOLD_NEXT.append((params["suffix"], methods, params.get("param", "")))
            return self._reply(200, len(HOLD_NEXT))
        if HOLD_NEXT and parts[:1] != ["fake"] and method in HOLD_NEXT[0][1]:
            suffix, _, param = HOLD_NEXT[0]
            if "/".join(parts).endswith(suffix) and (not param or param in params):
                HOLD_NEXT.pop(0)
                self.holding = True
        if parts[:2] == ["fake", "vanish"] and method == "PUT":
            # Not a PVE endpoint: another run deleted this VM just after it was read.
            VANISH[int(params["vmid"])] = False
            return self._reply(200, sorted(VANISH))
        if REFUSE_NEXT and method in REFUSE_NEXT[0][1] and "/".join(parts).endswith(REFUSE_NEXT[0][0]):
            suffix, _, param = REFUSE_NEXT[0]
            if not param or param in params:
                REFUSE_NEXT.pop(0)
                return self._reply(500, None, f"refused by the fixture: {suffix}")
        if parts[:2] == ["fake", "listing-lag"] and method == "PUT":
            # Not a PVE endpoint: a fixture's switch for the listing's lag.
            LISTING_LAG["listings"] = int(params.get("listings", "0"))
            return self._reply(200, dict(LISTING_LAG))
        if parts[:2] == ["fake", "unnamed"] and method == "PUT":
            # Not a PVE endpoint: a guest the listings give with no name, as one its node has not reported yet; with
            # configuration=1, its configuration holds none either, as a clone's holds none until its worker writes it.
            UNNAMED.add(int(params["vmid"]))
            if params.get("configuration") == "1":
                VMS[int(params["vmid"])]["config"].pop("name", None)
                save_state()
            return self._reply(200, sorted(UNNAMED))
        if parts[:2] == ["fake", "seal"] and method == "PUT":
            # Not a PVE endpoint: after how many status/current reads a running VM booted from a seed powers off.
            SEAL["after"] = int(params.get("after", "-1"))
            timed = [params[key] for key in ("ready", "until", "off") if key in params]
            SEAL["seconds"] = tuple(float(each) for each in timed) if len(timed) == 3 else None
            return self._reply(200, dict(SEAL))
        if parts[:2] == ["fake", "agent-ready-after"] and method == "PUT":
            # Not a PVE endpoint: how many polls of a started VM's agent fail, for a fixture not about the wait.
            AGENT_READY["after"] = int(params.get("polls", str(AGENT_READY_AFTER)))
            return self._reply(200, dict(AGENT_READY))
        if parts[:2] == ["fake", "agent-file"] and method == "PUT":
            # Not a PVE endpoint: what a VM's agent reads at a path, as its root makes it say (card L18).
            given = None if params.get("gone") else params.get("content", "")
            AGENT_FILES.setdefault(int(params["vmid"]), {})[params["file"]] = given
            return self._reply(200, None)
        if parts[:2] == ["fake", "agent-answer"] and method == "PUT":
            # Not a PVE endpoint: what a VM's agent reports of its network cards, as its root makes it say.
            vmid = int(params["vmid"])
            if "result" in params:
                AGENT_ANSWER[vmid] = json.loads(params["result"])
            else:
                AGENT_ANSWER.pop(vmid, None)
            return self._reply(200, sorted(AGENT_ANSWER))
        if parts[:2] == ["fake", "task-polls"] and method == "PUT":
            # Not a PVE endpoint: how many polls of its status each task made from now on answers running to.
            TASK_POLLS["polls"] = int(params.get("polls", "0"))
            return self._reply(200, dict(TASK_POLLS))
        if parts[:2] == ["fake", "task-fail"] and method == "PUT":
            # Not a PVE endpoint: the error the next task, of the type given or any, ends with.
            TASK_FAIL.append((params.get("type", ""), params["error"]))
            return self._reply(200, len(TASK_FAIL))
        if parts[:2] == ["fake", "task-warn"] and method == "PUT":
            # Not a PVE endpoint: the warnings the next task, of the type given or any, logs and ends with, a success.
            TASK_WARN_NEXT.append((params.get("type", ""), params["warning"].split("\n")))
            return self._reply(200, len(TASK_WARN_NEXT))
        if parts[:2] == ["fake", "task-end"] and method == "PUT":
            # Not a PVE endpoint: running tasks end as their workers would, polled or not - the one upid names, or
            # every one; the UPIDs ended.
            ended = [
                upid
                for upid, record in TASK_RECORDS.items()
                if record["status"] == "running" and params.get("upid") in (None, upid)
            ]
            for upid in ended:
                TASK_RECORDS[upid]["polls"] = 0
                end_task(upid)
            return self._reply(200, ended)
        if parts[:2] == ["fake", "clone-race"] and method == "PUT":
            # Not a PVE endpoint: the next clone onto a VMID this node's VM holds, and the next configuration POST with
            # a stale digest, each lose a race in their tasks; each armed unless given 0, which disarms it.
            RACE.update({key: int(truthy(params.get(key, "1"))) for key in RACE})
            return self._reply(200, dict(RACE))
        if parts[:2] == ["fake", "clone-inherits"] and method == "PUT":
            # Not a PVE endpoint: whether a clone takes its source's tags and description.
            for key in CLONE_INHERITS:
                CLONE_INHERITS[key] = int(truthy(params.get(key, CLONE_INHERITS[key])))
            return self._reply(200, dict(CLONE_INHERITS))
        if parts[:2] == ["fake", "nextid-taken"] and method == "PUT":
            # Not a PVE endpoint: the VMID the next GET of /cluster/nextid answers, once, whatever holds it.
            NEXTID_TAKEN.append(int(params["vmid"]))
            return self._reply(200, list(NEXTID_TAKEN))
        if parts[:2] == ["fake", "clone-uuid"] and method == "PUT":
            # Not a PVE endpoint: the SMBIOS UUID the next clone that passes its call takes, queued after any before.
            CLONE_UUIDS.append(str(uuid.UUID(params["uuid"])))
            return self._reply(200, list(CLONE_UUIDS))
        if parts[:2] == ["fake", "rrd-missing"] and method == "PUT":
            # Not a PVE endpoint: a VM pvestatd has not yet seen, whose rrddata is RRD_MISSING.
            RRD_MISSING_VMS.add(int(params["vmid"]))
            return self._reply(200, sorted(RRD_MISSING_VMS))
        if parts == ["cluster", "resources"] and params.get("type") == "sdn":
            # The trial's host had no SDN zone a token could list (reads/*).
            return self._reply(200, [])
        if parts == ["cluster", "resources"] and self.made and params.get("type") not in (None, *RESOURCE_TYPES):
            # As Proxmox's schema, to a token made through /access: a type its enumeration does not hold, pool among
            # them, is a 400. The fake's own tokens keep the plain answer, which lists the pools.
            why = ENUM_REFUSED.format(value=params["type"], values=", ".join(RESOURCE_TYPES))
            return self._reply(ENUM_REFUSED_STATUS, None, "Parameter verification failed.", {"type": why})
        if parts == ["cluster", "resources"] and params.get("type") == "storage":
            # Only the storages the token may audit, as Proxmox lists them; none on the node that is down.
            listed = []
            for node, entries in STORAGES.items():
                if node == DOWN_NODE and not NODES_ONLINE[DOWN_NODE]:
                    continue
                for entry in entries:
                    at = "/storage/" + entry["storage"]
                    if not self._sees("storage", at, "Datastore.Audit" in privileges(token.group(2), at)):
                        continue
                    listed.append(storage_resource(node, entry))
            return self._reply(200, listed)
        if parts == ["cluster", "resources"] and params.get("type") == "pool":
            # The fake's own tokens alone, a made token's being the 400 above: the pools the token may read the members
            # of (Pool.Audit), as the fake always listed them, which aw status reads.
            listed = [
                {"id": f"/pool/{name}", "type": "pool", "pool": name}
                for name in sorted(pool_names())
                if self._sees("pool", f"/pool/{name}", "Pool.Audit" in privileges(token.group(2), f"/pool/{name}"))
            ]
            return self._reply(200, listed)
        if parts == ["cluster", "resources"] and params.get("type") == "node":
            # A token without Sys.Audit sees the nodes, and no statistics of theirs; with it, an online node's too.
            nodes = [(NODE, "online"), (DOWN_NODE, "online" if NODES_ONLINE[DOWN_NODE] else "offline")]
            listed = []
            for n, s in nodes:
                entry = {"id": f"node/{n}", "type": "node", "node": n, "status": s, "level": ""}
                audited = (token.group(2), f"/nodes/{n}") in PRIVILEGES
                plain = audited and "Sys.Audit" in privileges(token.group(2), f"/nodes/{n}")
                if s == "online" and self._sees("node", f"/nodes/{n}", plain):
                    entry |= NODE_STATS
                listed.append(entry)
            return self._reply(200, listed)
        if parts[:2] == ["fake", "disk-ctime"] and method == "PUT":
            # Not a PVE endpoint: when a fixture's VM was made, as its disk's ctime says.
            VMS[int(params["vmid"])]["disk_ctime"] = int(params["ctime"])
            save_state()
            return self._reply(200, {"vmid": int(params["vmid"]), "ctime": int(params["ctime"])})
        if parts[:2] == ["fake", "pool-scope"] and method == "PUT":
            # Not a PVE endpoint: a token granted the role on /pool/<name> alone, which sees that pool's members only.
            POOL_SCOPE[params["token"]] = params["pool"]
            return self._reply(200, dict(POOL_SCOPE))
        if parts[:2] == ["fake", "pool-member"] and method == "PUT":
            # Not a PVE endpoint: a guest made a member of a pool on the host, as root does with pveum pool modify.
            VMS[int(params["vmid"])]["pool"] = params["pool"]
            save_state()
            return self._reply(200, {"vmid": int(params["vmid"]), "pool": params["pool"]})
        if parts[:1] == ["pools"] and len(parts) <= 2:
            deprecated = len(parts) == 2
            poolid = parts[1] if deprecated else params.get("poolid")
            return self._user_cfg(method, lambda: self._pools(method, poolid, params, token, deprecated))
        if parts[:1] == ["access"]:
            return self._user_cfg(method, lambda: self._access(method, parts[1:], params))
        if parts == ["cluster", "resources"]:
            for vmid, listed in list(VANISH.items()):
                VANISH[vmid] = True
                if listed:
                    VMS.pop(vmid, None)
                    del VANISH[vmid]
                    save_state()
            scope = POOL_SCOPE.get(token.group(2))
            entries = [
                resource_for(vm, self._pooled(vm, token.group(2)))
                for vm in VMS.values()
                if (scope is None or vm.get("pool") == scope) and self._sees("vm", f"/vms/{vm['vmid']}", True)
            ]
            return self._reply(200, lagged(entries))
        if parts == ["cluster", "nextid"] and NEXTID_TAKEN:
            # As Proxmox's answer to a run whose VMID another run took before its clone landed (fake/nextid-taken).
            return self._reply(200, str(NEXTID_TAKEN.pop(0)))
        if parts == ["cluster", "nextid"]:
            return self._reply(200, str(next(i for i in range(NEXTID_LOWER, NEXTID_LOWER + 10000) if i not in VMS)))
        if parts[:2] == ["fake", "storages"] and method == "PUT":
            # Not a PVE endpoint: a fixture's storages for VM disks on a node.
            # <name>:<type>, then :inactive for one Proxmox cannot reach, :shared for one every node shares.
            listed = [entry.split(":") for entry in params.get("storages", "").split(",") if entry]
            entries = [(words + [""])[:2] + words[2:] for words in listed]
            STORAGES[params["node"]] = [
                {
                    "storage": n,
                    "type": t,
                    "avail": 100 * 1024**3,
                    "active": 0 if "inactive" in flags else 1,
                    **({"shared": 1} if "shared" in flags else {}),
                }
                for n, t, *flags in entries
            ]
            return self._reply(200, STORAGES[params["node"]])
        if parts[:2] == ["fake", "bridges"] and method == "PUT":
            # Not a PVE endpoint: a fixture's bridges on a node.
            BRIDGES[params["node"]] = [b for b in params.get("bridges", "").split(",") if b]
            return self._reply(200, BRIDGES[params["node"]])
        if parts[:2] == ["fake", "vm-node"] and method == "PUT":
            # Not a PVE endpoint: a fixture's VM, moved to another node.
            VMS[int(params["vmid"])]["node"] = params["node"]
            save_state()
            return self._reply(200, {"vmid": int(params["vmid"]), "node": params["node"]})
        if parts[:2] == ["nodes", DOWN_NODE] and not NODES_ONLINE[DOWN_NODE]:
            return self._reply_empty(595, "No route to host")
        if parts[:1] == ["nodes"] and parts[2:] == ["storage"]:
            # Only the storages the token may see, as Proxmox lists them.
            sees = {"Datastore.Audit", "Datastore.AllocateSpace"}
            listed = [{**entry, "content": "images,rootdir"} for entry in STORAGES.get(parts[1], [])]
            if params.get("content", "images") not in ("images", "rootdir"):
                # The storages that take files, those that take the content asked for (card E16).
                listed = [
                    {"storage": name, "type": "dir", "content": ",".join(takes), "avail": 64 * 1024**3}
                    for name, takes in FILE_STORAGES.get(parts[1], {}).items()
                    if params["content"] in takes
                ]
            seen = [
                {"active": 1, **entry, "enabled": 1, "shared": entry.get("shared", 0)}
                for entry in listed
                if self._sees(
                    "storage",
                    "/storage/" + entry["storage"],
                    bool(sees & set(privileges(token.group(2), "/storage/" + entry["storage"]))),
                )
            ]
            return self._reply(200, seen)
        if parts[:1] == ["nodes"] and parts[2:3] == ["storage"] and parts[4:] == ["content"]:
            # The disks on one storage, each VM's scsi0 that is on it; only with Datastore.Audit there.
            storage = parts[3]
            # Under enforcement, the engine's table has held a made token to its row already.
            if not self.enforced and "Datastore.Audit" not in privileges(token.group(2), "/storage/" + storage):
                return self._reply(403, None, f"Permission check failed (/storage/{storage}, Datastore.Audit)")
            volumes = []
            for vm in VMS.values():
                volid = str(vm["config"].get("scsi0", "")).split(",", 1)[0]
                # A made token sees a VM's disk only where it holds what the table's rows of the listing name on the
                # VM, VM.Config.Disk, which VM.Audit on /vms does not give (PVE/API2/Storage/Content.pm's index;
                # reads/ro): its pool's members' alone, under the engine's grant (docs/architecture/engine/5-pve.md,
                # 16.5). The fake's own tokens keep the plain answer.
                at = f"/vms/{vm['vmid']}"
                if not self._sees("vm", at, not self.made or self._holds_rows(CONTENT_ROUTE, "vm", at)):
                    continue
                imaged = params.get("content", "images") == "images"
                if vm["node"] == parts[1] and volid.startswith(storage + ":") and imaged:
                    volumes.append(
                        {
                            "volid": volid,
                            "vmid": vm["vmid"],
                            "size": disk_bytes(vm["config"]),
                            "format": "raw",
                            "content": "images",
                            "ctime": vm.get("disk_ctime", 1760000000),
                        }
                    )
            for volid, held in sorted(FILES.items()):
                # The files it keeps on that storage (FILE_STORAGES), each its content's, by a content query too.
                kind = volid.split(":", 1)[1].split("/", 1)[0]
                if held["node"] != parts[1] or not volid.startswith(f"{storage}:"):
                    continue
                if params.get("content", kind) != kind:
                    continue
                form = next((FILE_FORMATS[end] for end in FILE_FORMATS if volid.endswith(end)), None)
                volumes.append({"volid": volid, "content": kind, "size": held["size"], "format": form})
            return self._reply(200, volumes)
        if parts[:1] == ["nodes"] and parts[2:] == ["network"]:
            seen = [
                {"iface": bridge, "type": "bridge", "active": 1, "autostart": 1}
                for bridge in BRIDGES.get(parts[1], [])
                if self._sees(
                    "bridge",
                    "/sdn/zones/localnetwork/" + bridge,
                    bool(
                        {"SDN.Audit", "SDN.Use"} & set(privileges(token.group(2), "/sdn/zones/localnetwork/" + bridge))
                    ),
                )
            ]
            return self._reply(200, seen)
        known = parts[1:2] and parts[1] in {NODE, DOWN_NODE, *NODES_ONLINE}
        if self.made and parts[:1] == ["nodes"] and len(parts) > 2 and not known:
            # A node the cluster does not have: the 403 on its path, to a token without its declared check there.
            at = f"/nodes/{parts[1]}"
            if DECLARED_AUDIT not in acl_privileges(self.owner, at):
                return self._reply(403, None, PERMISSION_REFUSED.format(path=at, privilege=DECLARED_AUDIT))
        # Either node, once up: a VM is served on the node it is on.
        if parts[:1] != ["nodes"] or len(parts) < 2 or parts[1] not in (NODE, DOWN_NODE):
            return self._reply(404, None)
        node, rest = parts[1], parts[2:]
        if rest[:1] == ["storage"] and len(rest) == 3 and method == "POST" and rest[2] in ("upload", "download-url"):
            return self._upload(node, rest[1]) if rest[2] == "upload" else self._download(node, rest[1], params)
        if rest[:1] == ["storage"] and len(rest) == 4 and rest[2] == "content" and method == "DELETE":
            return self._remove(node, rest[1], rest[3])
        if rest == ["qemu"] and method == "POST":
            return self._create(node, params)
        if rest == ["status"] and method == "GET":
            if not self.enforced and "Sys.Audit" not in privileges(token.group(2), f"/nodes/{node}"):
                return self._reply(403, None, f"Permission check failed (/nodes/{node}, Sys.Audit)")
            return self._reply(200, node_status())
        if rest == ["qemu"]:
            return self._reply(
                200, [resource(vm) for vm in VMS.values() if vm["node"] == node and guest_type(vm) == "qemu"]
            )
        if rest == ["tasks"] and method == "GET":
            # The node's tasks, as experiment 6 saw them listed: each entry its status's fields, the user and the
            # token's ID apart, a clone's ID its source's VMID; the token's own alone, every one where it holds
            # Sys.Audit on the node; source=active, the running ones; typefilter and vmid, of that type and ID alone.
            # A poll it is not.
            at = f"/nodes/{node}"
            audit = DECLARED_AUDIT in (acl_privileges(self.owner, at) if self.made else privileges(token.group(2), at))
            listed = [
                task_status(upid, record)
                for upid, record in TASK_RECORDS.items()
                if (audit or record["owner"] == self.owner)
                and (params.get("source") != "active" or record["status"] == "running")
                and params.get("typefilter", record["type"]) == record["type"]
                and params.get("vmid", str(record["vmid"])) == str(record["vmid"])
            ]
            return self._reply(200, listed)
        if rest[:1] == ["tasks"] and rest[2:] == ["status"]:
            # Running to as many polls as it was made to run for, then stopped: it ends at the first poll after them.
            record = TASK_RECORDS.get(rest[1])
            if record and record["status"] == "running":
                polled = TASK_POLLED.pop(rest[1], None)
                if polled:
                    polled()
                if record["polls"] > 0:
                    record["polls"] -= 1
                    save_tasks()
                    return self._reply(200, task_status(rest[1], record))
                end_task(rest[1])
            if not record:
                return self._reply(200, {"status": "stopped", "exitstatus": "OK", "upid": rest[1]})
            return self._reply(200, task_status(rest[1], record))
        if rest[:1] == ["tasks"] and rest[2:] == ["log"]:
            # Its lines from start, at most limit of them, every one for a limit of 0, each with its number, and how
            # many there are, as Proxmox gives them (create/full).
            lines = task_lines(TASK_RECORDS[rest[1]]) if rest[1] in TASK_RECORDS else []
            start, limit = int(params.get("start", "0")), int(params.get("limit", "50"))
            shown = lines[start : start + limit] if limit else lines[start:]
            return self._reply(200, [{"n": start + i + 1, "t": line} for i, line in enumerate(shown)], total=len(lines))
        if rest[:1] != ["qemu"] or len(rest) < 2 or not rest[1].isdigit():
            return self._reply(404, None)
        vmid, sub = int(rest[1]), rest[2:]
        if vmid not in VMS or VMS[vmid]["node"] != node or guest_type(VMS[vmid]) != "qemu":
            return self._reply(500, None, f"Configuration file 'nodes/{node}/qemu-server/{vmid}.conf' does not exist")
        vm = VMS[vmid]

        if method == "DELETE" and not sub:
            # Proxmox refuses to remove a VM with protection on, which is the
            # simplest way for one deletion of a fleet to fail.
            if str(vm["config"].get("protection", "0")) == "1":
                return self._reply(500, None, f"can't remove VM {vmid} - protection mode enabled")
            if vm["status"] == "running":
                return self._reply(DESTROY_RUNNING_STATUS, None, DESTROY_RUNNING.format(vmid=vmid))
            held = vm["config"].get("lock")
            if held:
                # As Proxmox: the deletion's task finds the lock, and fails with it, the VM as it was.
                return self._reply(200, new_task("qmdestroy", vmid, self.owner, error=LOCKED.format(lock=held)))
            # Locked while its task runs; gone when it ends, as it was when it fails.
            vm["config"]["lock"] = DELETION_LOCK

            def deleted(ok):
                # As Proxmox: the VM's own ACL entries go with it (outside/noaccess, (k)).
                if not ok:
                    vm["config"].pop("lock", None)
                elif VMS.get(vmid) is vm:
                    del VMS[vmid]
                    for entry in [entry for entry in ACL if entry[0] == f"/vms/{vmid}"]:
                        del ACL[entry]
                save_state()

            save_state()
            return self._reply(200, new_task("qmdestroy", vmid, self.owner, deleted))
        if sub == ["cloudinit"] and method == "GET":
            return self._reply(200, cloudinit_values(vm))
        if sub == ["config"] and method == "GET":
            # As Proxmox: the config's digest, which changes with any change to it.
            return self._reply(200, {**vm["config"], "digest": config_digest(vm["config"])})
        if sub == ["config"] and method in ("PUT", "POST"):
            # As Proxmox's schema, before anything else: sshkeys of its urlencoded format once the form is decoded, a
            # description of NOTES_MOST characters at most, a digest of DIGEST_MOST.
            if "sshkeys" in params and not re.fullmatch(URLENCODED, params["sshkeys"]):
                return self._sshkeys_refused(params["sshkeys"])
            if refused := notes_refusal(params):
                return self._notes_refused(refused)
            if len(params.get("digest", "")) > DIGEST_MOST:
                return self._parameters_refused({"digest": DIGEST_TOO_LONG.format(most=DIGEST_MOST)})
            # As update_vm_api, before the digest is read, to a token made through /access: a write of no key.
            if self._no_options():
                return self._reply(NO_OPTIONS_STATUS, None, NO_OPTIONS)
            # As Proxmox: a write to a clone's source waits on the file lock the clone's worker holds until the
            # clone ends, and is then taken (locks/during-clone), as the module's docstring says.
            for upid, record in list(TASK_RECORDS.items()):
                if record["type"] == "qmclone" and record["vmid"] == vmid and record["status"] == "running":
                    end_task(upid)
            # As Proxmox: a digest sent is the one a GET gives now, or nothing is written; it is never kept. A POST
            # that lost a race (RACE) passed this check before the winner's write, and its task fails instead.
            digest = params.pop("digest", None)
            stale = digest is not None and digest != config_digest(vm["config"])
            raced = stale and method == "POST" and RACE["config"] > 0
            if stale and not raced:
                return self._reply(DIGEST_REFUSED_STATUS, None, DIGEST_REFUSED)
            if vm["config"].get("lock"):
                return self._reply(LOCKED_STATUS, None, LOCKED.format(lock=vm["config"]["lock"]))

            def written():
                # PVE removes a setting through `delete`, a comma-separated list of
                # keys - not by sending it blank. params drops blank values, so a
                # fixture that sent `net0=` used to leave the NIC in place and pass
                # as if it had removed it.
                for key in filter(None, (k.strip() for k in params.pop("delete", "").split(","))):
                    vm["config"].pop(key, None)
                # Not a PVE parameter: a fixture sends it to keep the tags exactly
                # as given - comma-joined, the way proxmox_kvm sends them and some
                # Proxmox versions echo them back - rather than normalised.
                verbatim = params.pop("fake-verbatim-tags", None)
                for key, value in list(params.items()):
                    # As Proxmox wrote a new cloud-init drive (X8 case 8): its volume, named for the VM, a CD-ROM.
                    if re.fullmatch(VOLUME_KEY, key) and re.fullmatch(r"[a-z][a-z0-9._-]*:cloudinit", str(value)):
                        params[key] = f"{value.split(':', 1)[0]}:vm-{vmid}-cloudinit,media=cdrom"
                vm["config"].update(params)
                booted(vm["config"])
                if "tags" in params and not verbatim:
                    vm["config"]["tags"] = normalise_tags(params["tags"])
                if "description" in params:
                    vm["config"]["description"] = notes_kept(params["description"])
                if "name" in params:
                    vm["name"] = params["name"]
                save_state()

            def found():
                # As Proxmox: the task's worker loads the configuration again under its lock and checks the digest
                # and the lock again (update_vm_api's $load_and_check_config), so a write made since stands.
                if VMS.get(vmid) is not vm:
                    return f"Configuration file 'nodes/{node}/qemu-server/{vmid}.conf' does not exist"
                if digest is not None and digest != config_digest(vm["config"]):
                    return DIGEST_REFUSED
                return LOCKED.format(lock=vm["config"]["lock"]) if vm["config"].get("lock") else ""

            if method == "POST":
                RACE["config"] -= int(raced)
                said = (LOCK_WAIT, LOCK_GOT) if raced else ()
                return self._reply(200, self._task("qmconfig", vmid, written, found, said))
            written()
            return self._reply(200, None)
        if sub == ["clone"] and method == "POST":
            if self.made and params.get("pool") and params["pool"] not in pool_names():
                # For the tokens made through /access, as the host said it: the token's VM.Allocate on the pool's path
                # is refused before check_pool_exist is reached (refuse/no-such-pool). The fake's own keep the plain
                # answer.
                return self._reply(PERMISSION_REFUSED_STATUS, None, PERMISSION_REFUSED_ANY)
            newid = int(params["newid"])
            # As Proxmox: the call refuses a VMID whose configuration file this node holds; one a container or
            # another node's VM holds, and one a race's winner took after the loser's call was checked (RACE), pass it,
            # and fail in the task.
            held = VMS.get(newid)
            here = held is not None and guest_type(held) == "qemu" and held["node"] == node
            at_the_call = held is not None and (here or not CLONE_TAKEN_IN_TASK)
            if at_the_call and not RACE["clone"]:
                return self._reply(500, None, CLONE_EXISTS.format(newid=newid))
            # As Proxmox: a linked clone shares its template's storage, and names none.
            if str(params.get("full", "")) == "0" and "storage" in params:
                return self._reply(500, None, LINKED_STORAGE)
            if refused := clone_refusal(vm, node, params):
                return self._reply(500, None, refused)
            if held is not None:
                # As Proxmox's worker: it waits on the new VM's lock while the winner's task holds it, then reads this
                # node's files again; create_and_lock_config finds a VMID held anywhere else. Nothing is made.
                RACE["clone"] -= int(at_the_call)
                if not here:
                    kind = "VM" if guest_type(held) == "qemu" else "CT"
                    error = CLONE_TAKEN.format(kind=kind, newid=newid, node=held["node"])
                elif held["config"].get("lock") == CLONE_LOCK:
                    error = CLONE_LOCK_TIMEOUT.format(newid=newid)
                else:
                    error = CLONE_EXISTS.format(newid=newid)
                said = (LOCK_WAIT,) if error == CLONE_LOCK_TIMEOUT.format(newid=newid) else ()
                return self._reply(200, new_task("qmclone", vmid, self.owner, error=error, said=said))
            # Its source's whole config, as Proxmox copies it, but the tags and description where a fixture says not.
            taken = {k: v for k, v in vm["config"].items() if k != "template" and CLONE_INHERITS.get(k, 1)}
            disk = on_storage(vm["config"]["scsi0"].replace(f"base-{vmid}", f"vm-{newid}"), params.get("storage"))
            whole = {
                **taken,
                "name": params.get("name"),
                "scsi0": disk,
                "net0": f"virtio={mac_for(newid)},bridge=vmbr0",
                # As Proxmox: every clone a SMBIOS UUID of its own, a VM made again at the same ID another; or the one
                # a fixture queued (fake/clone-uuid).
                "smbios1": f"uuid={CLONE_UUIDS.pop(0) if CLONE_UUIDS else uuid.uuid4()}",
                # As Proxmox: the description given, in place of its source's.
                **({"description": notes_kept(params["description"])} if "description" in params else {}),
                # Locked until its task ends.
                "lock": CLONE_LOCK,
            }
            made = VMS[newid] = {
                "vmid": newid,
                "name": params.get("name", f"Copy-of-VM-{vmid}"),
                "node": clone_node(node, params),
                "status": "stopped",
                "template": 0,
                # Until its worker writes the configuration sent, which it has by the first poll of its task's status:
                # Proxmox's placeholder alone, locked (t9/killed-run).
                "config": (placeholder := {"description": CLONE_PLACEHOLDER, "lock": CLONE_LOCK}),
                # Its config keeps the template's meta; its disk is made now.
                "disk_ctime": int(time.time()),
            }

            def configured():
                if VMS.get(newid) is made and made["config"] is placeholder:
                    made["config"] = dict(whole)
                    save_state()

            def cloned(ok):
                # As Proxmox: its lock taken off when it ends, then pool= makes it a member of that pool, a pool the
                # token may allocate in; a clone that fails leaves no VM.
                if ok:
                    configured()
                    made["config"].pop("lock", None)
                    if params.get("pool"):
                        made["pool"] = params["pool"]
                elif VMS.get(newid) is made:
                    del VMS[newid]
                save_state()

            save_state()
            upid = new_task("qmclone", vmid, self.owner, cloned, polled=configured)
            return self._reply(200, upid)
        if sub == ["template"] and method == "POST":
            # Only the tests' fixtures call this, to build a template that
            # carries this project's tag. PVE refuses to convert a running VM.
            if vm["status"] == "running":
                return self._reply(500, None)

            def made_a_template():
                vm["template"] = 1
                vm["config"]["template"] = 1
                save_state()

            return self._reply(200, self._task("qmtemplate", vmid, made_a_template))
        if sub == ["resize"] and method == "PUT":
            disk, size = params["disk"], params["size"]
            # As Proxmox: a disk is grown, never shrunk.
            if not size.startswith("+") and disk_bytes({"scsi0": f"size={size}"}) < disk_bytes(
                {"scsi0": vm["config"][disk]}
            ):
                return self._reply(500, None, "shrinking disks is not supported")

            digest = params.get("digest")
            if digest is not None and len(digest) > DIGEST_MOST:
                return self._parameters_refused({"digest": DIGEST_TOO_LONG.format(most=DIGEST_MOST)})

            def resized():
                opts = vm["config"][disk].split(",")
                vm["config"][disk] = ",".join(o if not o.startswith("size=") else f"size={size}" for o in opts)
                save_state()

            def found():
                # As Proxmox's worker, under the VM's lock: its lock, and the digest where one was sent; none sent
                # checks none (locked/backup).
                if vm["config"].get("lock"):
                    return LOCKED.format(lock=vm["config"]["lock"])
                return DIGEST_REFUSED if digest is not None and digest != config_digest(vm["config"]) else ""

            return self._reply(200, self._task("resize", vmid, resized, found))
        if sub == ["agent", "file-read"] and method == "GET":
            # As network-get-interfaces: the agent answers from its poll after AGENT_READY's.
            if refused := agent_refusal(vm):
                return self._reply(AGENT_REFUSED_STATUS, None, refused)
            AGENT_CALLS[vmid] = AGENT_CALLS.get(vmid, 0) + 1
            if AGENT_CALLS[vmid] <= AGENT_READY["after"]:
                return self._reply(AGENT_REFUSED_STATUS, None, AGENT_NOT_RUNNING)
            files = {HOST_KEY: host_key(vmid), BOOT_FINISHED: BOOTED, **AGENT_FILES.get(vmid, {})}
            content = files.get(params.get("file"))
            if content is None:
                return self._reply(AGENT_REFUSED_STATUS, None, NO_FILE)
            return self._reply(200, {"content": content, "bytes-read": len(content.encode())})
        if sub == ["agent", "network-get-interfaces"] and method == "GET":
            if refused := agent_refusal(vm):
                return self._reply(AGENT_REFUSED_STATUS, None, refused)
            AGENT_CALLS[vmid] = AGENT_CALLS.get(vmid, 0) + 1
            if vmid in SEAL_SINCE and SEAL["seconds"] is not None:
                ready, until, _ = SEAL["seconds"]
                if not ready <= time.monotonic() - SEAL_SINCE[vmid] < until:
                    return self._reply(AGENT_REFUSED_STATUS, None, AGENT_NOT_RUNNING)
            elif AGENT_CALLS[vmid] <= AGENT_READY["after"]:
                return self._reply(AGENT_REFUSED_STATUS, None, AGENT_NOT_RUNNING)
            return self._reply(200, {"result": AGENT_ANSWER[vmid] if vmid in AGENT_ANSWER else agent_interfaces(vm)})
        if sub == ["status", "current"]:
            sealed = vm["status"] == "running" and ":iso/" in str(vm["config"].get("ide2", ""))
            if sealed and SEAL["seconds"] is not None:
                since = SEAL_SINCE.setdefault(vmid, time.monotonic())
                if time.monotonic() - since >= SEAL["seconds"][2]:
                    vm["status"] = "stopped"
                    save_state()
            elif sealed and SEAL["after"] >= 0:
                SEAL_READS[vmid] = SEAL_READS.get(vmid, 0) + 1
                if SEAL_READS[vmid] > SEAL["after"]:
                    vm["status"] = "stopped"
                    save_state()
            maxmem = int(vm["config"].get("memory", 512)) * 1024**2
            current = {
                "status": vm["status"],
                "vmid": vmid,
                "name": vm["name"],
                "cpus": int(vm["config"].get("cores", 1)),
                "maxmem": maxmem,
                "qmpstatus": vm["status"],
                "agent": 1,
                "balloon": int(vm["config"].get("balloon", vm["config"].get("memory", 512))) * 1024**2,
                **live(vm),
            }
            if version_9():
                current.update(
                    {k: 0 for k in ("pressurecpusome", "pressurecpufull", "pressureiosome", "pressureiofull")}
                )
            return self._reply(200, current)
        if sub == ["rrddata"] and method == "GET" and vmid in RRD_MISSING_VMS:
            return self._reply(500, None, RRD_MISSING.format(vmid=vmid))
        if sub == ["rrddata"] and method == "GET":
            # A day: one point a minute on VE 9, one every twenty minutes on 8, the VM's CPU rising and falling by
            # two hours. The same day whenever it is read: its points end at the second asked, and each one's CPU is by
            # its age, so a read a minute after another moves no point from one two hours to the next (the status
            # tests compare two reports, read moments apart, of the same fake).
            step = 60 if version_9() else 1200
            now = int(time.time())
            points = []
            for i in range(86400 // step):
                t = now - 86400 + (i + 1) * step
                point = {"time": t}
                if vm["status"] == "running":
                    cpu = round(0.05 + 0.04 * (((now - t) // 7200) % 5), 4)
                    point.update({"cpu": cpu, "maxcpu": int(vm["config"].get("cores", 1))})
                    if version_9():
                        point.update({"pressurecpusome": 0.5, "memhost": 1})
                points.append(point)
            return self._reply(200, points)
        if sub == ["pending"] and method == "GET":
            return self._reply(200, [{"key": k, "value": v} for k, v in sorted(vm["config"].items())])
        if sub[:1] == ["agent"] and sub[1:] in (["get-osinfo"], ["get-fsinfo"]) and method == "GET":
            if refused := agent_refusal(vm):
                return self._reply(AGENT_REFUSED_STATUS, None, refused)
            if AGENT_CALLS.get(vmid, 0) <= AGENT_READY["after"]:
                return self._reply(AGENT_REFUSED_STATUS, None, AGENT_NOT_RUNNING)
            if sub[1] == "get-osinfo":
                return self._reply(
                    200,
                    {
                        "result": {
                            "id": "ubuntu",
                            "name": "Ubuntu",
                            "pretty-name": "Ubuntu 24.04.3 LTS",
                            "version-id": "24.04",
                            "kernel-release": "6.8.0-85-generic",
                            "machine": "x86_64",
                        }
                    },
                )
            return self._reply(
                200,
                {
                    "result": [
                        {
                            "name": "sda1",
                            "mountpoint": "/",
                            "type": "ext4",
                            "used-bytes": ROOT_USED,
                            "total-bytes": ROOT_TOTAL,
                            "disk": [],
                        },
                        {
                            "name": "sda15",
                            "mountpoint": "/boot/efi",
                            "type": "vfat",
                            "used-bytes": 6 * 1024**2,
                            "total-bytes": 105 * 1024**2,
                            "disk": [],
                        },
                    ]
                },
            )
        if sub[:1] == ["status"] and method == "POST":
            action = sub[1]

            def done():
                if LISTING_LAG["listings"] > 0 and vmid not in STALE:
                    STALE[vmid] = [vm["status"], LISTING_LAG["listings"]]
                vm["status"] = "running" if action in ("start", "reboot", "reset", "resume") else "stopped"
                if action in ("start", "reboot"):
                    # As Proxmox: a start it makes writes the cloud-init drive from the config.
                    vm["cloudinit"] = {k: v for k, v in vm["config"].items() if CLOUDINIT_KEY.fullmatch(k)}
                save_state()

            def found():
                # As Proxmox's worker, under the VM's lock: its lock (locked/backup; a stop's and a shutdown's the
                # source's reading, not tried), then a start of a running VM (power/start-then-shutdown).
                if vm["config"].get("lock"):
                    return LOCKED.format(lock=vm["config"]["lock"])
                return ALREADY_RUNNING.format(vmid=vmid) if action == "start" and vm["status"] == "running" else ""

            return self._reply(200, self._task(f"qm{action}", vmid, done, found))
        return self._reply(501, None, NOT_IMPLEMENTED.format(method=method, path=self.routed))

    def do_GET(self):
        self._handle("GET")

    def do_HEAD(self):
        self._handle("HEAD")

    def do_POST(self):
        self._handle("POST")

    def do_PUT(self):
        self._handle("PUT")

    def do_DELETE(self):
        self._handle("DELETE")

    def log_message(self, *args):
        pass


save_state()
# One request at a time, on purpose: each check and the write after it - a digest, a VMID, a lock - is atomic only so,
# and a threaded server would make every one racy. tests/unit/test_aw_fake_pve.py holds it with a request that stalls
# half sent while another waits (test_the_fake_answers_one_request_at_a_time).
server = HTTPServer(("0.0.0.0", PORT), Handler)
ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
ctx.load_cert_chain(CERT, KEY)
server.socket = ctx.wrap_socket(server.socket, server_side=True)
# Given port 0 the system picks a free one, said on stdout: tests/unit/harness.py starts fakes so,
# never on a port it probed and freed, which another xdist worker's fake could take first.
if PORT == 0:
    print(server.server_address[1], flush=True)
server.serve_forever()
