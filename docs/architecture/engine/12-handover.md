# 16.12 `control/` — the control VM made, the fleet handed over and taken back

What a control VM is, and everything else of `control/`, is [§16.11](11-control.md).

**The control VM made: `bootstrap.py`** (cards L18 and L18b). `aw control --address <ip>/<prefix> --gateway <ip>`,
at a computer whose fleet names no controller, makes the control VM (`names.CONTROL_VM` unless `--name`) on the current
host's `proxmox_node`, a full clone of the base template (`proxmox_template_vmid`, or the template `proxmox_template_custom` names, card L18d:
judged before the `yes` by the template stage's own `foreseen` on the host opened as a run opens it, with the fleet's
vault and `fleet.json`, before the administrator is asked, so that a guest there that is no usable template - a VM no
build marked as its own, a cut build's whose run still runs, a container, another node's guest, a template not this fleet's - is refused with the stage's
sentence, as `deploy` refuses it, its way on naming `control`'s own line to run again; where the stage would build it,
the build and its route said in the question, root's SSH or, on the seed route, the token, and a template of the
fleet's that differs said to be removed and built again at its ID; after the `yes` a line says the build has begun and
where its text log is, `ensure` builds it, as `deploy --only template` builds it, and the control VM's VMID is asked of
Proxmox only then; a build cut short is removed and finished by running again on either route, and on the SSH route a
run again also removes a cut build's VM its own run could not remove, card L18g), in no pool, so that no verb of the fleet's ever counts, changes or destroys it (`pve/outside.py`'s calls, [§16.5](5-pve.md#165-pve--the-typed-proxmox-client-and-the-one-table-of-privileges)). Its
values are held to their forms before anything is asked (an IPv4 address, a name Proxmox takes); a run without a
terminal asks nothing, and `control` offers no `--detach` (`Verb.detach`: a job that asks at the terminal it was
typed at), its row a job's (`changes`) for the bootstrap's run. Under the fleet's lock the administrator
logs in as `init` asks one (`engine/init_api.py`'s `signed_in`, its refusal said), its privileges are checked on `/`
against `CONTROL_CALLS`, the plan is said with the VMID it takes (where the template is built first, that it is
asked once it is built), and only a `yes` goes on. The run is drawn by a live view of its own, as `init`'s is
(`runs/live.py`, [§16.8](8-runs.md)): the template's stage, passed over where the template is usable; each report
said above its region as it comes, the second approver's way among them; a run's sentence, where it ends short, said
above it too, before the summary, and in its text log; a `no` as the person's answer (`Context.decline`), exit 1, and
never as a failure; what a hand-over or a rebuild leaves to do NEXT STEPS' lines as well, and its last words after
the summary (cards L53 and L61, `test_control_bootstrap.py`). Each step reads what is
there first, so a run that stopped anywhere is run again, and each is said as it is done: after the `yes` and before the
clone, the VMID and the plan (its host, name, node, address, gateway, name server and TPM) are filed in the client's
state folder (`bootstrap.json`, 0600, in `controller/`, 0700) with a random mark the clone's `POST` writes into its
notes, as `create` ties a clone to its job ([§16.4](4-engine.md#164-engine--the-workflows-one-module-a-verb)), and a
run again giving another plan, at another host too, is refused before anything is written (`prepared`'s `Differs`),
unless the person drops the kept plan for it: asked with both plans said (`REPLAN_ASKED`), or given `--replan`, and
refused naming `--replan` otherwise (card L46y, from X19). `replanned` refuses, before any read and nothing changed,
where its hand-over began: a store, a VM handed or a hand-over under way (`UNDROPPED`), or its store step sent to its
control VM (`storing`, which the record takes before the store or restore step is sent: `MADE_FROM`). It reads the
kept VMID through the administrator of the host the record names, the run's own or one signed in before the plan is
looked at, whose rows of `REMOVE_CALLS` (configure, stop, delete) are asked there too (`CALLS_REMOVE`); where the run
signs in to no administrator of that host, it is refused (`UNPROVEN`; review 675's H1). It lets the plan go where
nothing of it is made there. A guest at its VMID without its mark (another's) is never touched; one with it that is
not the record's control VM, on its node, in no pool and no template (`_unlike`, which `_judged` says it by too), and
named as its plan, or that cannot be read, is refused (`UNPROVEN`). The record's own control VM is removed only once
the person confirms it (`REMOVE_ASKED`; a no, or no terminal, refused: `UNREMOVED`), and only after the run's `yes`,
whose plan says it (`REMOVES`), and its export: `removed`, through that host's administrator, turns its protection
off, stops it where its own status (`current`) is not stopped and deletes it with its disks (`pve/outside.py`'s `stop`
and `delete`, rows of `CONTROL_CALLS`), each call sent at a read that shows it the record's still and refused
(`Changed`) where its configuration changed since; a read after a change that does not show it so ends it, saying what
was done (`HALF_REMOVED`; card L54). Then the run plans afresh, a new VMID and a new mark, and deletes nothing of
the record before its `yes`: `_record` replaces it then, carrying its `keyed_export` mark and a rebuild's digest and old
control VM, so a run that ends before its `yes` leaves every later `--rebuild` as it was (review 664's H1 and M1).

Every hand-over is exported first (card L19a; review 607's M1: a fleet with no VM too, since card L19c's controller
imports it), so that a hand-over stopped anywhere leaves a fleet the person rebuilds. The vault's key is opened once,
before the `yes`, for the host's token and the export alike (`vault_key`). Before the `yes` the export's place is
`--export`'s file or one in the person's home folder (`aw-fleet-<the fleet's ID's first eight>-<the time, UTC>.age`,
`export_target`), held to `fleet/export.py`'s `checked` (never there, in the fleet's folder or in a git work tree:
`UNEXPORTED`, which names `--export`, with nothing made), and the plan names it (`EXPORTING`). Right after the `yes`
its passphrase is asked twice, hidden (`EXPORT_UNTYPED`, `EXPORT_UNMATCHED`), and `fleet/export.py`'s `write` writes
it, the one export of D14 that `aw init --import` reads, before the bootstrap key, any template build and the clone,
so that nothing of the fleet or Proxmox changes first (`EXPORTED`, said with the run's last lines). A write refused
stops there (`EXPORT_REFUSED`). `bootstrap.json` keeps its place: at once where it is there, else as it is first
written, so a run stopped between the two writes a second export when run again. A run again before the last step
whose `bootstrap.json` names an export that is still there writes none and names it (`EXPORT_KEPT`, whatever its
`--export` says); one moved away is written again, its passphrase asked again. A run again with the hand-over under
way, from which machines change (card L19), asks nothing of it, writes none and names it
(`tests/unit/test_control_bootstrap.py`). A run again judges the
guest at that VMID by its own configuration, never the listing's lagging name: a clone's lock is a clone under way,
waited out as `create` waits, 600 s at most, the run's stop heeded and the listing's lag of 15 s waited after the
clone's `Exists`. A VM whose notes carry the mark is the control VM, whatever its name; any guest at a VMID this run
filed itself, a container, and a VM with neither the mark nor the plan's name are another's: nothing of it is changed,
the record is given up and said so, and the next run plans a free VMID; the record keeps what `_record` carries
alone (`_carried`: the export's mark, and a rebuild's digest and old control VM, so a rebuild run again after the
listing's race still knows the old VM: card L64). One named as the plan but on another node, in
a pool, a template or unmarked, and one whose node does not give its configuration, is refused, the record kept. The
configuration is written only where it lacks
the plan's (the static `ipconfig0`, so no DHCP answer re-points it, `nameserver`, the bootstrap account
`names.BOOTSTRAP` with a key made here, `onboot`, `protection`, the guest agent, `backup=0` on every disk, since a
backup would carry the store (Proxmox takes none on `tpmstate0`, so every backup holds the TPM's state, from which the
machine slot, below, does not open without the disk), a `tpmstate0` volume on `proxmox_storage` unless `--no-tpm`, and `SIZE`'s cores and
memory, X17's trial size of 2 cores and 4 GiB, where it has fewer); its disk `proxmox_vm_disk` is grown to `SIZE`'s
16 GiB before its first start; it is started where it does not run; cloud-init's
`/var/lib/cloud/instance/boot-finished` is read through the agent every 2 s for 300 s at most, as `pve/agent.py` waits
(Proxmox's refusal, a read out of time and a connection refused or reset are "not yet", a VM not running is not
waited on); and only then is its
ed25519 host key read through the agent (`/etc/ssh/ssh_host_ed25519_key.pub`) and pinned in the state folder's
`known_hosts` by its address, another key filed for that address refused (the file's line for the address alone is
read, review 552's L6: step 7 files the controller's own line beside it). A clone this run sends drops that address's
line first, so a kept plan whose VM was deleted pins its clone's new key, every other line kept (card L46t, from X19),
and files it again where the clone finds a VM there after all (`Exists`, review 664's L1); a VM the run did not clone
keeps the refusal, which names that address's line alone and `ssh-keygen -R` to remove it,
never the file: `client/state.py` refuses every later run without it once the fleet names a controller. The administrator's credential - the password, the one-time code, the ticket and its CSRF value - is held in
memory for the run alone: nothing written to the control VM's configuration, which cloud-init hands it, nor to the state
folder holds it (`tests/unit/test_control_bootstrap.py`); each host's login is kept for the run, in memory alone,
and closed at its end, so the last step asks no administrator while Proxmox still takes the ticket (card L46v, from
X19: `renewed`, below). From step 4 on, control's half after the control VM answers is module-level (card L60):
`_half` binds its steps to a `Half`, whose `Where` gives the fleet's home, its Proxmox hosts (none at a fleet with
none, card L20g, where no host is signed in to or marked), the vault's key, the hosts' logins kept for the run and
whether the current host holds the controller (`holds`, false for `control --on`, which asks there only the last
step's calls), and returns the steps the Proxmox part calls (`Halves`). The Proxmox part both roads drive is
module-level too (card L20h): the hosts' places (`places`, `audit_taken`), each host opened and its pool's mark read
(`hosts_opened`), each administrator signed in (`signed_there`, `signed_elsewhere`, `left_there`), the fleet tokens
and the audit tokens (`fleet_tokens`, `audit_tokens`, `host_secrets`), the fleet's VMs listed (`handing_over`) and the
plan's lines of the hosts and VMs (`handing_lines`). Then step 4 installs
the release this program runs (its `release.json` and `release_signers`; a checkout, which has none, and a release of
a repository that is no `https://` address, which the control VM could not clone, are refused before anything is asked)
by the updater's own road: one `ssh` to `names.BOOTSTRAP` at the address, by the route a run settles for the host
([§16.4](4-engine.md): `engine/routes.py`'s `way`, settled before the yes: under any route a jump of the person's own,
from their `vm_ssh_options` or their ssh configuration, kept, that configuration then read for it; else nothing more
where the route is direct, and through the host the hop's `ProxyCommand`, its login and a forward made first, the hop
made sure of again before the `ssh`, with no configuration read but for a jump), its `ssh` the host's `ssh_executable`
and its port named, with the bootstrap key alone, the pinned host key, no master and nothing forwarded first on its
line, runs as root (`sudo -n`) the distribution's `python3 -I -S` on a
stub that writes the updater and `names.py` sent on its standard input into a folder of its own and runs the updater's
`first` on the request sent with them. `first` runs only before the hand-over: once the hand-over's mark
(`names.HANDED`, card L18c's) stands it refuses, naming `control --update`. Under the updater's lock, it takes the
computer's tag where `current` names none, the same or an older one, and otherwise the release `current` names (review
538: a newer release, which an update refuses, is installed here, its whole plan applied); refuses while an update a
crash cut short stands, which only the controller's own update finishes, and while a job runs, naming its unit, but
the service's own status read (card L88a), which it waits for, `READ_WAIT` at most (a read's longest deadline and its
unit's stop), its answer then saying it waited (`updater._idle`): a running unit is a read where each job folder
under `names.JOBS_STATE` whose `unit.json` names it holds `inputs.json` naming `names.READ_STATUS`, both the service's
account's, a method the scheduler alone asks, as no seat of `admission.table` holds it; a unit no `unit.json` names
yet (the starter writes it once the unit has answered) is looked at again, `NAMING` at most from its first sighting,
its unit's start bound, but only while a read's folder names no unit yet and its `inputs.json` is younger than
`NAMING` (a read whose start failed leaves such a folder for retention). A read still running at the bound, or any
other job beside it, is refused as before, nothing installed; installs git
where the machine has none, as Ubuntu's minimal cloud image, the default template's, has none (card L46m: `apt-get
update`, then
git alone, noninteractive, dpkg's lock waited for up to `APT_LOCK`, a failure said in apt's words naming git); checks a
kept release again, or fetches the tag as an update does (`_fetched`: the signature against the
computer's signers, then `_synced`'s walk, every file root's alone); runs the release's own role by its own
`ansible-playbook` from its own `roles/` and `lib/`, so that the plan is made from the release installed and never from
a checkout, with a play and configuration of its own, whose task makes `current` where none is (a first install); and
otherwise only then makes `current` name it by one rename. The control
VM's name (until `controller.json` keeps the tailnet's, which a run again's step 4 sends: card L18j) and agents' bridge
are placeholders until the hand-over gives them, the owner's interface is the one that
holds the address, so that the firewall admits this SSH and the next, and `controller_listen` is none. A refusal is said
as what was made stays; a busy updater and an answer lost, as what a run again goes on from: run again, `first` changes
nothing
(`tests/unit/test_control_updater.py`, `molecule/controller/`'s `installs`).

The hand-over's first steps (card L18c) follow, each one `ssh` as step 4's but running, as root, the release `current`
names (`python -I -m claude_vm.control.handover <step>`, `lib/claude_vm/control/handover.py`), its request one JSON
object on its standard input alone, which holds every secret, and its answer one line. Before the login a host whose token
ID is `outside.AUDIT` is refused, naming it (control would delete the token the fleet runs on, and `audit_token` itself
refuses to), and before the yes the host's token is read from the computer's vault (none there is refused, naming `aw
vault`). After the yes the store's passphrase is
asked hidden twice at the terminal, and only then, with the login still open, the status reads' read-only token is made
as the administrator (`outside.audit_token`: `outside.AUDIT` of the host's token user, with privilege separation,
`PVEAuditor` on `/`, which separation narrows to the user's own; where one of that name is there, each grant naming
it is taken away (`acl_delete`: Proxmox's token delete leaves a token's grants in `user.cfg` and warns of them on every
read), then it is deleted and made again, so that a stopped run leaves no secret good that nothing keeps and no
setting or grant of another's is taken). The read settings name that token (`status_given.settings`' `token_id`), and
the key holder keeps its secret as `audit_token@<host>`. Step 5, `store`: the store made with the passphrase
(`slot.add passphrase`) or, where it is made, opened by it (`unlock`, a passphrase that does not open it refused, the
key holder's backoff said with its seconds, and an unlock too busy to try said as busy); the machine slot made where the plan has a TPM and none is;
`keys.make`; then both tokens put (`secret.put`, `token@<host>` and `audit_token@<host>`). Step 6, `tailnet`: HTTPS
asked first, with what Serve's certificate puts in public logs (a no stops the run: the page, and every passkey with it,
needs it); then `tailscale status` read until it is neither `NoState` nor `Starting` (30 s at most), and the key,
single-use, tagged and pre-authorised, which the person pastes, hidden, asked only from a settled `NeedsLogin` with
no `HaveNodeKey`, as the guest's own step takes it: a node with a login (`Stopped`, `NeedsMachineAuth`, an ended login),
a `NoState` or `Starting` still there at the bound, and a status naming no state are each refused by name and never
given one (tailscale#19501). A hidden answer of the wrong shape, the key or either passphrase's first (`_hidden`), is
asked in the same run `ASKS` times in all, each refusal's shape shown before it is asked again (`shape`: its length
but a passphrase's, the prefix an auth key begins with, and each character its kind refuses by place, kind and code
point, never the text: X19 saw five pasted keys refused, unexplained), at the terminal alone, through `ask`'s `shown`,
in no event, record or log, since a passphrase pasted at the key's prompt would be kept by its shape (review 664's M2);
then it ends as before (`UNKEYED`, `UNTYPED`). An answer whose every refused character is a control character (an
arrow key's Esc sequence, a Tab: `_keys_alone`) takes none of those tries: it is said (`REKEYED`) and asked again
however often, since keys typed out of habit at a hidden prompt ended L43's sitting's run (card L43's third round);
Enter alone still ends the asking. `runs/ask.py` takes a
hidden answer without a bracketed paste's markers (`tui/choose.py`'s `PASTED`), which a terminal left in that mode adds around a paste;
a key typed before the question, as after a menu, is flushed by the question's change of mode. The key is sent to `tailscale up --auth-key=file:/dev/stdin` and never put on a command
line, written or kept, and no Tailscale API credential asked for; after `up` the state is settled again, and one not
`Running` is refused saying the key was given; a node joined with no tag is logged out again and refused; then Serve to the page's socket where `serve status` names none. Each step reads what is there before it acts, so a
stop at either is finished by running again (`tests/unit/test_control_handover.py`,
`tests/unit/test_control_bootstrap.py`). The `controller` scenario sends every step but the restore over the
bootstrap account's SSH as `control` sends it, on a container whose `tailscale` is the stand-in
(`tests/molecule/fake_tailscale.sh`), after the tailnet's step from the computer's own node behind the control VM's
`tailscale0`, with a stop and a refusal at each and a run again, and the two passkeys a browser's stood in through the
page's guard and WebAuthn (card L18l; [§11.3](../testing.md#113-the-playbook-scenario--just-test-system)).

Step 7, `computer` (card L18f), enrols this computer as the controller's client, and from it on the bootstrap's `ssh`
goes over the tailnet, directly whatever route the host's VMs take (through the host, whois would name the host's
node): to the first IPv4 address step 6 answers, the host key still checked as pinned by the LAN address, with no
configuration of the person's read; one that does not answer is said as this computer not reaching the control VM
over the tailnet, which it must be on as the person, its policy letting it reach port 22. First this computer's
client folder is made whole in the state folder's `controller/` (control/client/state.py's form): the device key
`key`, ed25519, made in process where it is not there; `controller.json`, naming the controller's ID
(`fleet/record.py`'s `new_id`, made once and kept), its tailnet name, and this computer's device (its host name's
first label in lowercase letters and digits, or `computer`, kept), written again at each run; and the host key filed
in `known_hosts` under that ID too, which is what the client's transport checks (`HostKeyAlias`, review 582's item
5). Then the step runs as root with the address its connection came from (`handover.PEER`, `SSH_CONNECTION`'s first
word, which sshd sets and the computer cannot, expanded by the account's shell): `tailscale whois` names the node, a
person's alone (a tagged node, or an address that is no node, is refused; control's plan refuses a computer whose
own `tailscale status` is not a person's node before anything is made, `bootstrap.noded` by guard's `own`, card L18f,
the enrolment's whois then the rule's one judge where no `tailscale` is on its PATH), and root's `device.first` on the API's
socket writes the computer's row with its key, fingerprint and node and the bridge's key file from the store (review
553's M1: `enrol.link` writes a keyless device and `device.add` needs an approver, so neither can). `device.first` is
root's alone (admission's `ROLES`). Where the same row (a computer, that key, that node, not revoked) is there it
changes nothing, a passkey signing or not, so a run again after the first passkey goes on (review 588's M1); else,
once a passkey signs, it is refused (`first.signed`). Before one, a row of the same name whose key or node changed (a
key made again, a node logged in again) is replaced, audited, and its key line with it, since no approver is there
yet to keep; another computer not revoked, a device of the name that is no computer or is revoked, and a key that is
another device's are refused. A key file not written is said with the row kept, and a run again writes it; each
refusal is said by the service's own sentence.

Then, over the tailnet as well, the `name` step (card L18i, review 596's M1) installs the release current names
again by the updater's `first` (`updater.renamed`: its record's version and repository, the machine's own signers
file) under the full name step 6 answers, so that `--name`, the passkeys' RP ID and the page's host are the tailnet's
before step 8's link is made; step 4's placeholder `<--name>.invalid` stands only until then, and step 4 run again
sends the name `controller.json` keeps (card L18j). A tailnet answer that
names no full name (MagicDNS off) is refused `UNNAMED`, what was made staying. The bridge stays step 4's placeholder,
and the owner's interface the LAN's, until the last step.

Steps 8 to 10 (card L18h) go over the tailnet as step 7, each a hand-over step. Step 8, `passkey`: where root's
`enrol.signers` (the computers whose passkeys sign, root's alone) does not name this computer, root's `enrol.link`
mints a first passkey's one-time link for the row `device.first` wrote (that row, its key kept, from its own node
only); the link and its comparison code are shown at the terminal alone beside a question (`ask`'s `shown`, in no
event, record or log, and refused where standard output is no terminal), and on a yes `approvers` waits, `WAIT_STEP`
seconds at most a call (the step reads `enrol.signers` a `PAUSE` apart; `WAIT_STEP` stays under the step's bound and,
with one call's `API_MOST`, under the ssh's), until it signs. `enrol.signers` names each computer not revoked with a
passkey not revoked once, never an agent. Step 9 waits the same way for a second signer beside this computer, the
phone added by L35c's road (`device.add`, its QR code, approved by the first passkey), saying the way only where it
is missing. Where `guest/signin`'s opener finds no browser at this computer, step 8 says beside the link the road a
person's own computer takes, `bootstrap.headless` (card L46x, `test_control_bootstrap.py`), in the question's `shown`
text, which the terminal alone shows: an SSH forward of the page's port to that computer's loopback through this one
(`ExitOnForwardFailure`, its SSH end this computer by its own host name, card L67, the placeholder `COMPUTER` where
that is no host name), never a SOCKS proxy of everything, and a Chrome of its own (its folder the device's and the
controller's, with a line to quit a Chrome open on it first, L43's finding 28) that takes the page's name to it,
so the page still sees this computer's node and its own name. The device the `computer` step answers is refused
unless it is of a device's form (`computer_device`, `keyfiles.DEVICE`), as it goes into those lines. A no (said as no wait)
and waits that end in vain are refused, what was made staying; a run again makes a
new link where no passkey signs yet. Step 10: this computer's key to the saves (`saves_key`, age's identity file, 0600)
is made in its client folder where none is (`client/saves.py`'s `ensured`), and its recipient given to root's
`saves.keep` (`service/saves.py`): where the controller keeps it, nothing changes, and the answer counts the recovery
keys kept; else a recovery key is minted, shown once the same way, and only on a yes that it is written down are both
recipients kept, audited as root, beside every recovery key kept before (a run again after `saves_key` alone was
removed: the answer says how many, which still open what is sealed); a no keeps nothing and is refused, and a keep the
controller refuses is said. Where the kept set leaves no room for the new pair under `RECIPIENTS_MOST` (four, so at
the third such run), the first call is refused `saves.keep.full`, before any recovery key is minted. Its way out
(card L35d) is the page's: under Recovery keys, `saves.kept` lists each recovery key kept by its fingerprint (the first
16 hex digits of its recipient's SHA-256) and when it was kept (`saves.kept_at`, written with `saves.recipients`), and
`saves.unkeep` removes one at its passkey's approval, in the approval's transaction, refusing a fingerprint not kept
(`saves.unkeep.unknown`), the computer's own key (`saves.unkeep.computer`) and the last recovery key
(`saves.unkeep.last`), audited with the fingerprint as its subject (`recovery:<fingerprint>`), never a key; then the
hand-over is run again. Both are the page's alone (admission's `PAGE`). A removal changes the saves sealed from then
on: a save already waiting was sealed to the key removed and still opens with it until it is collected, since the
controller holds no identity to seal it again. So does a save sealed after the removal by a destroy asked before it:
a destroy reads the keys at its ask (`verbs.py`'s `sealed` argument, stored with its approval), so one whose approval
was given after the removal (up to `TTL`, 300 s) or whose job was still running seals to the keys kept at its ask
(review 603's M1; no refusal is built). The removal's row and the keep's both name keys by fingerprint
(`saves.recipients`' row the kept keys' fingerprints, joined), never a key; a key keeps the time it was first kept,
which a removal or a keep again does not change.
Since the link and the recovery key are shown at the terminal alone, a run whose standard output is no terminal is
refused `NO_SCREEN` before anything is made (beside `NO_TERMINAL`), until the last step was sent: the fleet's record
then hands the fleet over, and a run again sends that step alone and shows nothing (card L18j;
`tests/unit/test_control_handover.py`, `tests/unit/test_control_bootstrap.py`, `tests/unit/test_control_saves.py`,
`tests/unit/test_control_passkeys.py`). A fleet with no record (`fleet.json`) is refused `UNRECORDED` before that: the
hand-over hands over the fleet `aw init` made. Before any login is asked, `machines.yml` is read (refused where it
cannot be; a machine named as a VM of the pool is refused once the pool is read, before the yes), and each host's pool
is read with the vault's token: where its mark names a controller and this computer's record names none, the run is
refused `UNLEARNT` (`_unlearnt`, review 628), nothing asked or made, naming the ways the record is brought up (the
fleet's folder copied from a computer that has it, or an `init` here that reads the pool's mark, which copies it in:
[§16.9](9-fleet.md#169-fleet--the-fleets-files-the-settings-the-secrets-and-the-fleets-mark)), never at the last
step's `MARK_REFUSED` after a control VM was made. A fleet of several hosts is handed over whole (card L19b, review 606's
M3): the control VM is made on the current host, and every other host (`reached.others`, each read as `--host` reads
it: `_place`) is signed in to as its administrator before the yes, that login kept for the last step, its privileges checked
against the calls control sends there alone (`ELSEWHERE_CALLS`: the read-only token, the pool's mark, the VMs' keys; at
a rebuild, the old control VM's host for its `onboot` write too, `CALLS_OLD`); the plan names them (`OTHER_HOSTS`). The
hosts the yes names are kept in the bootstrap's record (`hosts`), each by
its name and which Proxmox it is (the SHA-256 fingerprint its folder records for its certificate, else its API's URL),
after the yes each host's read-only token is made, and the store step gives the key holder each host's two tokens (the
vault's and the read-only one, by the host's name). A last step whose hosts are not those kept (one added by
`aw init --host` after a stop, or one under a kept name at another Proxmox) is refused `HOSTS_CHANGED`, naming each,
before any login, VM or mark: the hand-over finishes over the hosts whose tokens the key holder has (review 614's
H1, review 618's M2). A host taken out of the fleet after it was kept is left behind (`LEFT_BEHIND`, said): the
hand-over goes on without it, its pool's mark as it is and its two tokens left in the key holder (review 618's M1). A
run again before the hand-over whose hosts differ from those kept writes the fleet's export again (`EXPORT_STALE`, its
passphrase asked as for a moved one; refused as any export is where it cannot be written), so that the export holds
the hosts handed over, and the plan names a host left behind (review 618's M3). Each refusal names its host
(`LACKING`, `UNMARKED`, `LACKING_MARK`, `LOGIN_LOST`, `MARK_REFUSED`, `machines.GONE`), and `LACKING` the calls asked
there. At the last step each
host's pool mark is checked, the VMs of every host handed over (below), and, once the ssh answers, each host's mark
named in turn, the current host's first, then the record: a stop between two hosts' marks leaves the record handing
over, and a run again names the marks again, a mark naming that controller already taken as named; a host whose
login, privileges or mark is refused leaves every mark unnamed (`tests/unit/test_control_bootstrap.py`, two hosts on
the fake).
The last step, `hand` (cards L18i and L18j), goes over the tailnet too and is the bootstrap key's last ssh. Where the
controller is not marked handed over, the updater's `bridged` installs the release again under the tailnet's name with
the interface holding the control VM's LAN address as the agents' bridge and no owner's interface (review 560's L4:
the two cannot be one; from here new SSH is answered on the tailnet alone), then writes `names.HANDED` under its lock,
after which `first` is refused and a release is reached by `control --update` alone (review 560's M1); `first`'s
wait for the service's own status read is this step's and the `name` step's too: this step's words begin with its
sentence, and the `name` step's carry it after the name (card L88a). Then the
bootstrap account's sudo rule is taken out of each file that may hold it (`handover.RULES`): `--on`'s own,
`names.BOOTSTRAP_RULE`, and cloud-init's `/etc/sudoers.d/90-cloud-init-users`, where a control VM Proxmox made has it
(review 701's M2, card L83). Only that account's lines go (its rules and cloud-init's heading of them), another
account's kept; the file is put in place through a copy `visudo -cf` passed, its mode and owner kept, or removed where
no rule is left, and the step's words name each file the rule was removed from (`handover.unruled`;
`tests/unit/test_control_handover.py`). A line is a rule as sudoers reads one (`handover.a_rule`): a `#` line is a
comment but for a user ID's rule (`#1000 ...`) and an include, both kept (review 721's L2). A rule kept that still
names the account (a user list, a `User_Alias`, `Defaults:aw-bootstrap`) refuses the step, the file as it was and the
line said (`handover.NAMED_LEFT`, review 721's L3). A copy `visudo` refuses leaves the file and the key as they were,
so a run again tries again. The rule goes before the key for that reason, so a stop between the two leaves the key
and no rule: a run again then logs in and sudo wants a password, which `control` takes as the rule removed by an
earlier run (`bootstrap.RULE_GONE`, as `KEY_GONE` takes the key refused; review 721's L1), and the updater's next
start finishes the key and the expiry (`tests/unit/test_control_bootstrap.py`). Then the bootstrap account's `~/.ssh/authorized_keys` is removed and the account expired (`usermod --expiredate 1`), each again
where `names.HANDED` is there, the updater not asked; an expiry that fails is said, the key file already gone. The key
goes first (review 605's M1): under `UsePAM yes`, sshd takes the key of an expired account and PAM's account step then
ends the session with no "Permission denied", so a stop between an expiry and the key's removal would leave a run
again neither `DENIED` nor answered; a stop the other way round leaves the key refused, which a run again takes as
`KEY_GONE`. The `controller` scenario's container holds that order (card L18k): a key written back to the expired
account is taken and the session ended, `ssh` exiting 255 with nothing said. The controller finishes both by itself: the
updater, at each start where `names.HANDED` is there, removes that key file and expires the account where the shadow
file names no expiry come (`updater.closed`, said to the journal and never refusing the request;
`tests/unit/test_control_updater.py`). The VM's cloud-init `sshkeys` stay as they are: a change of its cloud-init
configuration (its address, name server, user or keys, or a Proxmox that computes another instance ID) makes the next
boot a new instance, which writes the host keys again and also the default user's keys and sudo rule, so the bootstrap
account's line comes back (review 601's M2). The expiry closes the account against that (review 602's L4): sshd's
account check (PAM's, or its own reading of the shadow file without PAM) refuses an expired account whatever key it
holds, as sudo's refuses its rule, and cloud-init, which makes a user only where it is missing, leaves the expiry as it
is (to be seen on a real Proxmox by L43's run). sshd's own configuration was weighed and not taken: the role writes
its drop-in inside `bridged`, before `names.HANDED`, so an account closed there would be closed by a run that may yet
fail, and its refusal of the key read as `KEY_GONE` by a run again with nothing marked; the key's removal and the
expiry come after the mark. The computer's copy is removed, both halves (`FORGOTTEN`; `FORGOTTEN_ON` under `--on`, which names no cloud-init, since a person's machine runs none to write the key back: card L86), once the fleet's record names the controller and
never before, so that no road leaves the hand-over with the key gone and the record not saying so.

The fleet's record carries the hand-over (card L18j, format 2, `CONTROLLED`, which `raised` writes at every
`fleet.json` the next verb reads): before the step is sent it is written handing the fleet over to the controller
`controller.json` names, with the fleet's VMs still to hand over (`handing_over`, below), and once the step answers, or its key is taken as removed,
the pool's mark names the controller first (card L18j, review 605's H1), then the record names it, the hand-over done;
the bootstrap's record keeps its VMID, plan and mark alone. The mark is the administrator's to write, so the last step
takes each host's login of the run's start, its ticket renewed (`renewed`: a ticket lasts two hours, a token's login
lasts), and signs in again only where Proxmox no longer takes it, saying so (`EXPIRED`), or where the run began at
the last step, a run again (`init_api.signed_in`, `lacking` checked on every road; a login Proxmox refuses `LOGIN_LOST`, one left `UNMARKED`, a
privilege lacking `LACKING_MARK`, each with the control VM made and the hand-over kept, which a run again finishes), reads
the pool's comment and holds it to `mark.named` before the step is sent (this fleet's mark, of none or of this
controller; another fleet's, another controller's or none at all refused `MARK_REFUSED`, nothing sent), and after the
step reads and writes it again (`pve/outside.py`'s `pool_marked`, `Pool.Audit` and `Pool.Allocate` among
`CONTROL_CALLS`), closing the login on every road. A run stopped between the mark and the record finds the mark named
and the record handing over, and `aw control` run again finishes it: it sends the last step (`KEY_GONE`) and writes both
again, which hold already for the mark. Meanwhile `aw init` and every changing verb at this computer are refused, at
each host whose mark names the controller, by `may_change`, whose sentence there (`mark.FINISHING`) names `control` run
again; a host whose mark is still none (a stop between two hosts' marks) takes them until the run again, which lists
every host's VMs again and hands over what they made before it names that host's mark (review 614's M1)
([§16.9](9-fleet.md#169-fleet--the-fleets-files-the-settings-the-secrets-and-the-fleets-mark)); `init` never copies a
mark of none over a record that names a controller. Once the record names the control VM, `aw init` at the computer is
refused before it writes anything (`engine/init.py`'s `HANDED`, card L67, X25a's F6): no vault, vault key or token
comes back to a computer the take emptied, and the sentence names the record and the control VM and, where that
control VM was retired at another computer, the import (`mode.ELSEWHERE`); its `--check` with no vault left says
that sentence in place of the vault's line, which would say init makes one (review 684's D8), and with the vault there,
as `--print-commands`, `--export`, `--import` and `--rekey`, is as at any computer (`test_aw_mixed_mark.py`). A run again
with the hand-over
under way asks nothing and first
checks that it goes to the controller `controller.json` names (`ELSEWHERE` otherwise), that `bootstrap_key` is there, is
an ed25519 key and is the key its `.pub` names, refused `UNHELD` with the hand-over kept where it is not (review 601's
M1: ssh refuses a missing or another key in the same words as a key the controller no longer takes), then goes to the
last step alone, at the name `controller.json` keeps, where ssh's own refusal of the bootstrap key (`DENIED`, on
`_sent`'s road where no answer came, `Unanswered`) is taken as the key removed (`KEY_GONE`); a refusal the controller
answered, whatever its words, and any other keeps the hand-over and the key. A run again that sends the step itself says
so (`NOW_HANDED`); `REHANDED` is for a hand-over an earlier run made. Once the record names the controller every verb
but `init`, `install` and `release` is the controller's
([§16.4](4-engine.md#164-engine--the-workflows-one-module-a-verb)'s dispatch): `aw control` with the bootstrap's options
is refused `MADE`, and any verb asked of the controller (never `init`, `install` or `control --join`) first removes a
bootstrap key a run stopped between the record and the key's removal left (`client/control.py`'s `unbootstrapped`,
said). The run's last line (`RECORDED`) says the record names the controller, every verb is asked of it, and `aw control
sync` collects the sessions a destroy saves there. Adopted machines are handed over below (card L20b; their markers
[§16.9](9-fleet.md#169-fleet--the-fleets-files-the-settings-the-secrets-and-the-fleets-mark)). `--retire` (card L25,
`control/retire.py`) is the hand-over's reverse, run at the computer, its order written so that a stop at any step is
finished by running it again and at every stop at most one party can change each VM (`N-23` section 13, point 17; X76's
order). `planned` reads where this computer's record stands: a record naming a control VM is a retire to begin (`FRESH`,
the VMs listed as the hand-over lists them); `controller: none` with the record's retire under way (J16's `retiring`)
goes on from the mark (`LISTED`); one with no list and the retired controller's client folder still there has the last
steps left (`CLOSING`); no record, a hand-over under way to a controller the record does not name (a list to the one
it names, as a rebuild leaves, is passed and dropped by the record: card L99a), an earlier retire's list still standing beside a control VM
(`EARLIER`, which that retire finishes first), no key line kept for the controller (J13a), a fresh retire of a fleet
with a Proxmox host whose fleet `settings.yml` leaves `vm_ssh_public_keys` at its default and whose controller's own
settings, read as `aw settings` reads them at its client, list no person's key either (`KEYLESS`, review 697: the
default is the computer's own `~/.ssh/id_ed25519.pub`, which a job at the controller cannot read, so the line that
lists the person's keys is named; `KEYLESS_UNREAD`, naming the take-over, where the controller's are not read; a fleet
of machines alone has no VM to key and is never asked, L43's sitting) and nothing to retire are refused, exit 1, nothing asked. `retired` then runs, each step reading before it acts, and each step before the record
kept as done in the client folder's `retire.json` (the digest of what the import opened, ruling 694; each VM keyed; the
hold): the hand-back (an export of the controller's store sealed to this computer's key) and its import; for each VM a
job of the controller's (`retire.keyed`, `control/job/keyed.py`, card L68b) gives its `sshkeys` the person's keys
(`vm_ssh_public_keys`) beside every other key they held, the fleet key's line taken out by its key (review 656) and the
fleet key left out of the person's under any comment (review 697), and where the VM runs puts each of them on the
account its fleet key is on (the helper's `keylines-add` given a person's own line, every character printable, never
one of the product's comment); a stopped VM is not started, and since no `aw` run starts a VM on the retire's list, the
person starts it in Proxmox itself and runs the retire again. Its job opens the VM's host as its grant names it: a kind
whose grant is opened with hosts (`Allowed.hosted`) takes them from its plan's `reached`, the key holder's own function
(`opening.hosted_plans`, `_target`), never a second reading of its arguments. This computer then proves its login to it,
one
not reached named and left
with its new `sshkeys`, one no longer in the pools said and left out (`GONE`). Then
the hold, which answers at once and is polled until the jobs drain (both acts passed in); from the hold on, none of
those steps is asked again, a run again included. Where the store's digest the hold answers differs from the export's,
it is exported and imported again, and the hold asked again and drained, until the digest a drained hold answers is
the one imported: the hand-back asked again holds the controller for this computer where nothing does (`jobs._admit`),
and a lift landing while it waited lets a job in that only that drain ends before the proofs (Formal #3's finding 1).
An empty `machines.yml` and none are one there, as the import reads both as `""`; a store that still changes after
`AGAIN_MOST` hand-backs taken again stops the run before any proof (`UNSETTLED`), a run again going on from the hold;
the saves are collected; a VM of the plan that no step has keyed (one a drained job
made, which a run again plans) is keyed by the held controller as the retire's own job (the card's step 2) and proved;
the VMs are listed again (`Over.listed`), a VM made while the jobs drained stopping the run before the record
(`APPEARED`), since it holds no key of the person's, for the run again to key as above; and each login is proved again,
a login not proved stopping the run before the record (`UNPROVED`). No VM goes on the record that is not keyed and
proved, or not reached and left with its new `sshkeys`. A proof is a login of its own (`runner.Target.alone`,
`ControlPath=none`, never a master's that still lives) that lists the key lines of every file `sshd` reads for the
account (`keylines.list`), and a line of a key this computer's `ssh` offers must stand in one of them
(`machines.UNOWNED`), as `keylines.only` asks before it takes a line out. Then the record (step 7): `controller: none`,
the controller kept as `retired` with its key line and every VM on the retire's list, one write; then, unless kept as
done (`marked`), as the administrator, the pool's mark rewritten to none (`fleet/mark.py`'s `unnamed`, compared first
like `named`, a mark naming none already left), and the mark it wrote copied into the record through J18's
`mark_copied`. Step 8 is this computer's alone, asking nothing of the controller: each VM on the list is proved again as
above and has the retired controller's key taken out of every file `sshd` reads for that account by J17's writer over
that listing (`machines.unkeyed`), with each key whose every line has no options and a comment naming this fleet and
that controller in the product's form (`keylines.PRODUCT`; `machines.by_record`, card L25c), found by the record's IDs
and never by a public half this computer holds, read back, and leaves the list (`Retiring.finished`); a key with a line
of another form beside such a line keeps every line, said with each one's place (`machines.MIXED`), as
`adopted.Over.undo` refuses an edited line. One not proved or reached, or a file left as it was (another's, a hard
link), stays on it and is said. No line with options is such a line, so neither the read job's line a probe key is
given (`guest/reader.py`, `restrict,command=` first) nor the hop key's forward-only line, which is on the host, is taken
by that listing. The read job's account `aw-reader` a controller made on the VM, with its rule and its one line, is
removed next by its writer's verb (`machines._reader_dropped`: the helper's `reader-drop`, read back, refusing an
`aw-reader` agent-warehouse did not make; card L93, [§16.10](10-guest.md)), and a VM where it is not removed stays on
the list, said (`UNREMOVED`; `FOREIGN_READER` for one not the product's, whose way on is to remove or rename that
account, as the retire cannot tell a person's own from one whose comment changed, review 739's L4).
Last, the gh login the controller delivered (card L21l) is taken out (`machines._gh_dropped`, card L43's finding 35):
where the marker `~/.config/agent-warehouse/gh-login` records the token gh holds for vm_user, github.com's entry is
taken out of gh's `hosts.yml` in place (`github.UNSTORE`) and the marker removed, never by `gh auth logout` and with
nothing revoked, and read back, said with `aw login <vm> --only github`; a marker whose token gh holds no longer goes
alone, a login of the person's own (another digest) stays, and a VM where it is not taken out stays on the list
(`GH_KEPT`), since the client's next configure would sign that login out as the product's own by its marker. The hop
key's line is its writer's to take out. Then the controller is told it is retired
(`told`; `retire.told`, the holding computer's alone, keeps it as retired, after which it admits no job and nothing
lifts its hold), once: a tell that fails is said, and the run goes on: where a VM is left, the run again tells it, and where
none is, the control VM is removed next, so nothing needs to (`UNTOLD_REMOVED`, review 665's L1). A VM left ends the run
there with exit 2 (`LEFT`). Only once the list is empty are the tokens made again (step 9, H-8: after the mark) and the
control VM removed (step 10), each kept as done once it is, so that a run again after it does neither again (one stopped
inside the act does it again: the tokens are made anew), and last this computer made standalone, its client folder gone.
A record writer's refusal ends the run with exit 2 and its sentence (`UNWRITTEN`). Between the record and the mark the
rule every changing run reads says the retire run again (`mark.RETIRING`), for a record keeping the mark's control VM as
retired whether its list stands or not (`mark.retires`, so a fleet with no VM is held alike; where no list names it,
`kept_retired`, the record cannot tell a retire stopped before the mark from a mark set back by hand after one finished,
and the sentences say both plainly: `RETIRED_MARK`, `mode.RETIRED_COPY`, review 665's L3), and the copy of a mark naming
that control VM into the record is refused (`mode.RETIRING`, review 537's M1) while `behind` reads it as the mark
behind; a changing run is refused a VM still on the list (`engine/fleet.py`'s `retire_refusal`), and `status` says the
retire still to finish for each host's own VMs on it (`mode.left`), so no VM is said twice. The controller's acts
(`Held`: the hand-back, the VMs' keys, the hold, the saves, the telling; at the computer `client/bridged.py`'s
`Bridged`, card L68b, each over sessions of its own, the hand-back asked through its approval, its job followed and its
save of the kind `handback` fetched to its header's size and digest but never opened, the import opening it once), the
administrator's (`Admin`: the mark, the tokens, the control VM's removal) and this computer's (`Over`: the import, the
proofs, the listing, step 8, standalone) are handed in: the administrator's are `control/retire_hosts.py`'s `Admin` and
this computer's import and standalone `control/client/handback.py`'s (card L63), and the command line
`control/retire_run.py`'s (card L25c): from a client (`client/remote.py`) and from a record at none (`bootstrap.py`),
it reads the plan (`retire.planned`), says it (at `FRESH` the VMs each host's administrator lists, before the import
gives this computer a token), has the fleet's ID typed (anything else declines, exit 1, with nothing changed: at `FRESH`
the hosts were only read), and runs `retired` over `Bridged`, `retire_hosts.Admin` and its `Here` (the `Over`: each host opened as a
run opens it once the import has filled the vault, `machines.Refused` turned `retire.Refused` so that none escapes as a
traceback, review 665's M3, and step 8's names split by the host whose pool owns them). `--retire --give-up` runs
`given_up`, `aw control rekey` reads the passphrase hidden and runs `rekeyed`, and `--lift <computer>` asks
`retire.lift` at a person's approval, as the page's Lift on its Controller screen does (review 681's M3,
`tests/unit/test_control_retire_run.py`), which shows the hold and its Lift only while a lift can be asked: no re-key
owed by a computer not revoked and the controller not told it is retired (review 717's L4); a revoked computer's
re-key, done at another computer, leaves the lift (review 723's L4). `--give-up` and `rekey` read the record and this
computer's client folder before their run, and `rekey` reads the passphrase as `unlock` does (`client/control.py`'s
`passphrase`: no core dump, a Ctrl-C or text not UTF-8 said); a refusal that stops `retired` is said at the terminal
and in the run's log (review 717's H1), as is every line the run says, the plan above its question among them
(`retire_run.shown`, the take-over's too: L43's sitting), and a controller that cannot be reached or does not hand its
store back is refused naming the take-over beside the retire run again (`bridged.UNREACHED`, `UNHANDED`), and so is a VM name two hosts' pools list, before the plan (`TWICE`), or one
pool lists twice (`TWICE_ONE`). A fleet of machines alone (card L95: no host's folder, so `bootstrap.places` with
`alone` gives none) retires the same way with no host: `retire_run.py`'s `Alone` stands for the administrators, no
pool's mark or host's token to change (each said: `UNMARKED_ALONE`, `TOKENS_ALONE`), `Here` lists no pool, the vault is
opened by the listed machines' settings (`engine/fleet.py`'s `alone_key`) and the tailnet's API by the fleet opened
with no Proxmox host (`open_machines`), and the plan says it in its own words (`PLAN_ALONE`). Wherever
`bootstrap.json` keeps the controller with no host (`control --on`'s, in any fleet: `retire_run.py`'s `_on_machine`,
review 740's H1), step 10 deletes nothing of that machine: both administrators name it with what is left there for the
person to remove (`retire_hosts.py`'s `on_machine`, `ON_MACHINE`: everything `on.py`'s plan names it changes, and the
account `aw-bootstrap` the hand-over expired), and delete its tailnet device by its node's ID as a controller's; a
hosted fleet's plan says so too (`ON_PLAN`). A `bootstrap.json` not read is taken as no such record there, so it
stops a hosted retire at step 10 alone, as before (review 742's L3). Since nothing removes that controller, nor any
controller of a fleet of machines alone, whatever its client folder keeps (a computer that joined it keeps no
`bootstrap.json`; review 742's M1), a tell that fails is owed there (`retired`'s `removes`, false): the run says so
(`UNTOLD_OWED`), and while a machine is left it ends there. Once none is, the retire asks for the controller's ID typed
as the person's word that it is gone or stopped for good (`UNTOLD_ASKED`, as the take-over's X76; review 740's M1),
since a tell can never succeed where its machine is gone or this computer's device is revoked. Typed, the word is kept
in `retire.json` (`WORD`), no run tells it again, and `ON_MACHINE` says it was not told; anything else ends the run 2
(`UNTOLD_KEPT`), its client folder kept, and a run again tells it or asks again. A hosted fleet with no `bootstrap.json`
still takes a failed tell as `UNTOLD_REMOVED` and step 10's `UNRECORDED_VM` (L25c's), but after a take-over: wherever `retire.json` keeps `taking_over`, a tell that
fails is settled by the controller's ID typed at the take-over, in any fleet (`UNTOLD_TAKEN_OVER`; card L95a): the word
is kept (`WORD`) and the run goes on, never asking again, never owing the tell and never saying it is removed next. A
hand-back voids that word (`_imported` keeps `taking_over` false beside `rekey`), since the controller answers: a
take-over refused after the ID was typed never settles a later retire's tell (review 744's M1). Step 10's tailnet API opens the
fleet's hosts where no step of the run did, as a run begun with the list empty (`Here.first`; review 742's H1).
**The take-over** (card L25d, X76; N-23 point 20). A dead controller cannot hold its fleet for a retire, so the
retire stops and names `aw init --import <export> --take-over`, `control/take_over.py`'s, which `cli/dispatch.py`'s
`BY_FLAG` routes to beside `--import` alone (rule `init.5` refuses it without; an empty `--import` beside it is
refused by `by_option` before anything is asked, review 726's L1). At the computer, never an agent's
device, at a terminal and with no `--confirm`, `--list` or `--no-prompt`, it reads the plan from the record as the
retire does (`take_over.planned`: `FRESH` where it names the controller, past its record where `retire.json` keeps
`taking_over`), and asks the controller a `hello` (`rebuilt.answering`): one that answers is refused, its line the
retire's, and one whether it answers is not known (any loss but a connection that never reached its ssh) is refused,
each with nothing asked of any machine; past its record, one that answers again names the take-over's own line
(`ANSWERS_PAST`, review 726's L3). It reads the store's passphrase hidden, says each host's address and the
certificate its API is pinned to, where the control VM is (`old_planned`: read on its host where the run reaches that
host, else the ID typed the only check that it is down), what it does and what is lost, and has the control VM's ID typed (X76: a person's
word that it is dead or its machine's owner stopped it for good, never its silence). Then, as a run of init's under
the fleet's lock, each step kept as done in `retire.json` so that a take-over stopped anywhere goes on when run again:
each host's administrator is signed in (`Here.reached`), and one that does not answer (`retire_hosts.Unanswered`) is
left behind where its name is typed at the rebuild's `LEAVE`, kept as `retire.json`'s `behind`, which every later run
of the take-over's or the retire's leaves out (`retire.behind`; its mark and token stay as they are, and the person
takes it out with `aw host <name> --remove`: review 726's M3); the control VM `bootstrap.json` keeps is read as its
host's administrator, refused while it runs and set not to start at boot before anything is imported
(`Here.kept_down`: `rebuilt.standing` and `unbooted` in `rebuilt.Words`, review 726's M4); the last scheduled
export `aw control sync` collected, sealed to this computer's saves key and carrying no wrap, is
imported (`handback.imported` with the passphrase, the export's own `fleet.json` held to the controller first by
`restore.fleet_of`, review 726's L5, its store's identity opened by the passphrase's slot,
`keys/store.py`'s `exported_identity`, the vault and the VMs' host keys filled as the retire's import fills them); the
VMs are listed as each host's administrator; the record is written first, as the retire's step 7 writes it
(`retire._recorded`: no control VM, the controller kept retired and not told, every VM on the retire's list); every
pool's mark names none (`retire.unmarked`, J18's copy into the record); each host's token is made again
(`retire_hosts.Admin.tokens`), so that the dead control VM's copies open nothing; and this computer's key goes on each
VM through Proxmox's cloud-init keys with the token made again (`engine/rekey.py`, the names typed, each VM that runs
restarted once), each host's own `init --rekey` line naming the VMs left there where one is not keyed (`--host`
where the fleet has several, review 726's L4). Every refusal of the take-over names its own line, never the retire's:
`retire.unmarked`, `retire_hosts.Admin`, `TWICE`, `TWICE_ONE` and `machines.listed` (`RELISTED_TAKING`) are given it
as `again` (review 726's M1). `init --rekey` passes a take-over's list alone (`fleet.requested`'s `past_retire`, where
`retire.json`, read as `paths.retire_record`, keeps `taking_over` for the list's controller: `rekey.taken_over`, review
726's L6), since it adds a key and takes none; a retire's list refuses it as every changing run, `RETIRE_LEFT` naming
it for a take-over's list. `aw control --retire` then finishes it as a retire past its
record: proves the login, takes the dead control VM's key out, says it was not told, keeps the tokens done, deletes the
control VM and makes the computer standalone (`tests/unit/test_control_take_over.py`, and the rekey of a VM on the
retire's list in `tests/unit/test_aw_rekey.py`), leaving the hosts left behind as they are. The fleet's own folder is this computer's, not the export's.
A fleet of machines alone (card L95a: no host's folder, so `bootstrap.places` with `alone` gives none) is taken over
the same way with no host: its parties are made before the plan is said, so that the plan is in their fleet's words
(`take_over.py`'s `Words`, `WORDS`; `Made.alone`; the question, its decline and the machines left are one sentence
each, of a controller, and `FINISHED` deletes the controller only where it is a control VM: review 744's L1), with `retire_run.py`'s `Alone` for the administrators and `Here`
over no host (`_alone_parts`, which the retire's `_alone` shares). No host is signed in to, no pool's mark or token is
changed (`UNMARKED_ALONE`, `TOKENS_ALONE`) and no key put on a machine; the controller `bootstrap.json` keeps on a
machine (`control --on`'s, in any fleet) is said as one, checked by the ID typed alone (`OLD_ON`, `OLD_ON_LEFT`), and a
fleet alone keeping no record says so of a controller (`OLD_UNKEPT_ALONE`); the import, the machines judged and the
record are as above. `aw control --retire` then finishes it as a fleet alone's retire past its record, its step 10
deleting no device where this computer keeps no record of the controller's machine or no ID of its node
(`FINISHED_ALONE`, review 744's L2; `tests/unit/test_control_take_over.py`).
**The adopted machines in a retire and a take-over** (card L25e, L26's Build; N-23 points 17 to 21, X73, X76).
`control/retire_machines.py` gives `retire_run.Here` the machines `machines.yml` lists, each reached as the owner's
account on a login of its own with the person's key and that account's sudo (`Reached`, L20d's road). Before the yes
the plan says each (`judged`, its marker read with no vault): one naming the retired controller goes on the retire's
list, one not reached goes on it unchanged, said open to that controller until a run finishes it, and any other marker
is left. The person's login is proved on each before the record (`proved`; one not reached is said and kept, the
retire's `OFF`; one whose sshd names an `AuthorizedKeysCommand` is refused as logged in, its files unshown), and the one
record lists VMs and machines alike, the machines kept in `retire.json` too (`retire.ADOPTED`). Step 8 then takes each
machine in turn (`finished`): its marker rewritten to none by the compare-and-write (`marker.swap`, the day it was
adopted kept), the retired key and every key whose lines all name this fleet and that controller in the product's form
taken out of every file `sshd` reads (`keylines.remove`, `machines.by_record`, a key with a line of another form kept
and said) with the read job's lines of this fleet naming the retired controllers the record names, never an active
one's (L84's `keylines.read_lines`: reviews 718's M1, 729's L8), and where the product's `aw-auto` is there, read from
passwd as release reads it (`release.account_made`) and never from `machines.yml`'s `automation` now (review 729's
H1), `aw-auto`'s keys made the person's (`account.exact`, the files outside its home said as deploy says them) and its
sessions of every key taken out ended (`account.end`); then, on every machine, the sessions of every key taken out
(the retired key's, the record's other keys', the read job's) on the owner's account are ended through its sudo
(`account.sessions`, the helper's `sessions-end`: card L96, review 741's L1 and L2), so no connection of a line taken
out lasts unsaid. Last, the gh login a controller delivered is taken out as a VM's is (`machines.gh_dropped`, the
rule `_gh_dropped` keeps for a VM; round 9, Formal #3's finding 2), a machine where it is not staying on the list
(`GH_KEPT`). A refusal is said and keeps the machine on the list; one every run repeats says so and what clears it
(`UNCLOSED`: the logins `sessions-end` names, to be closed first; `UNOWNED`: no `pam_loginuid`, review 741's L4). Then the marker,
the owner's lines and `aw-auto`'s keys read back (X76: a step in flight that lands after the rewrite keeps it on the
list, `LANDED`, one landing on `aw-auto`, which `account.exact` again finds and undoes, `AUTO_LANDED`, and an `aw-auto`
made there since the first read of passwd, `AUTO_MADE`, review 737's L1, which the retire again takes), and it
leaves the list. A machine whose marker another party wrote is left whole, both values said with where a line of the
retired key still stands on it, and stays on the list; a run left with such machines alone ends with J6's refusal,
exit 3, until it is taken out of `machines.yml`, when the retire again takes it off the list as a machine gone from
`machines.yml` (`retire_machines.GONE`; J16's open point; so is a machine a typed name finished, its marker none and no
line of the key left). A marker that reads as no marker (`marker.Unreadable`) is no other party's: the machine stays
on the list, exit 2.
A machine the plan left, its marker another's, is kept in `retire.json` beside the record's machines (`retire.PASSED`,
from the retire's record and the take-over's) and read in the step 8 of whichever run reaches it, the record's list
empty or not, after a take-over or a stop between the record and step 8, nothing written: a line of the retired key
standing there on the owner's account, and on `aw-auto` where passwd shows that account there (read through the
owner's sudo, `keylines.list`'s `person`), is said, or why those lines were not read, and the machine is dropped from
`retire.json` once read or said unread, the words saying the retire reads it no more (`retire_machines.LEFT_UNLISTED`;
reviews 729's M1, 737's M1 and 746's L1); one no `machines.yml` lists now is dropped unread. A run stopping in step 8
says `machines.RETIRE_STOPPED`.
**A joined computer's machines** (card L98, review 729's M2). A computer that `control --join` joined keeps a
`machines.yml` of its own, and a machine adopted at another computer of the fleet may be on the controller's alone. The
retire sends nothing before its export, as a send replaces the controller's copy whole and would drop such a machine
from it (review 748's H2, undoing 746's M2's send). The import keeps the export's `machines.yml` in `retire.json`
(`handback.opened`, `retire.Imported`'s `machines`, `retire.JOINED`), read with the fleet's VMs, the retire's plan's
or those the take-over found (review 748's L1), so a name that is also a VM is refused (`retire_machines.export_names`,
review 746's L6). No run imports that export again once `retire.EXPORTED` is kept, so one not read refuses the retire
naming `--give-up` (`JOINED_UNREAD`), and a take-over goes on without it, `JOINED` kept empty (`TAKEN_UNREAD`: review
748's L2). The staleness 746's M2 named is answered from this computer's own last send (`bootstrap.sent_last`,
`LISTING`'s `sent`): a name the export lists that that text listed and this computer's file lists no more is this
computer's removal (`retire_run.Here._removed`), judged by its marker as any, but not reached it is said and left off
the list (`retire_machines.REMOVED_HERE`), never refused. Each machine only it lists is judged right after the first
import, before the hold, as this
computer's are, by its marker (`retire_run.Here.joined`, reached at the export's entry: `retire_machines.reached`'s
`joined`, which the proof before the record passes too: review 746's H1 and M1), and judged again after the hold: one
naming the retired controller goes on the one record beside this computer's machines, one another's is left and read
after the record as above, and one not reached refuses the retire before the record, nothing changed on any machine
(`retire_machines.UNJOINED`: nothing held; list it here, its entry copied from `machines.yml` at the computer that
adopted it (review 748's L4), `deploy` filing its host key, and run again;
`UNJOINED_HELD` after the hold names `--give-up`, which lifts it). A take-over never refuses so: such a machine goes
on its list as it is, its way off said (review 746's H3). The hold answers the digest of the controller's
`machines.yml` beside the hand-back's (`service/opened.py`'s `listed_digest`, `retiring.operations`' `listed`, wired in
`service/main.py`: review 748's L3), and a
change to it alone takes the import again (`retire._changed`: review 746's L5). From then on it is a machine of the
retire's (`retire_run.Here._listed_machines`, `take_over._split`), and once this computer's `machines.yml` lists it,
it is this computer's for good (`retire.MINE` in `retire.json`): taken out again, the retire takes it off the list as
`GONE` (review 746's H2). Until then each sentence that keeps it on the list (not reached, another's marker, a line
left) names that way off (`mode.JOINED_WAY`, in the base beside `retire.json`'s two keys, `mode.JOINED` and
`mode.MINE`, since status imports nothing of `control/`). `aw status` says every machine still on the list in the
retire's one line, this computer's `machines.yml`'s and the export's (`status_inputs.listed` reads `retire.json`'s
`JOINED` of the retire under way, its controller's alone), and that way off for each one only the export's lists and
`MINE` does not name (`status_pool.Listed`, `mode.left`, `mode.joined`: card L98b, review 746's L2). The take-over
judges the machines
after the typed ID in its own words (`judged`'s `TAKING`) and lists them in its record with no rekey
(`take_over.Taken.adopted`), counting and naming them apart from the VMs it keys, and `aw control --retire` finishes
them as above (`tests/unit/test_control_retire_machines.py`).
**The retire's hold** (card L25a, X76's B1 to B3 and C3). `retire.hold` (`service/retiring.py`), admitted to a
computer's bridge alone and asking no passkey, as `machine.released` (the retire is the person's at their own computer),
keeps the asking device as the holder (the setting `retire.held`) in the one transaction that reads the jobs still open,
and audits the hold; a hold by another computer is refused `retire.elsewhere`, naming the holder. From that transaction
on, the one admission (`jobs._admit`) refuses every job `controller.held` but an export (`backup.export`), the
retire's own hand-back (`retire.handed`, which the retire asks again inside the window where the store changed) and its
key job for a VM a drained job made (`retire.keyed`, the card's step 6), each of the two where the holding computer asks
it over its bridge (review 665's H1, review 673's L1), its refusal audited alone; once told it is retired
(`retire.told`, card L68b) none, and neither a lift nor the holder's revoke lifts the hold. Nothing in flight is cancelled and nothing waits inside the answer (B2: a hold that
answered only once its jobs had ended looked like a dead controller at the client's limit): `retire.hold` and
`retire.drained`, which reads the same and writes nothing, answer at once (`retire.drained` to the holding computer
alone, another refused `retire.elsewhere`) with each open job, its kind, its state and what it locks, and the digest of
the hand-back, read from the key holder's `status` (`exported`, `keys/store.py`'s `handed`: a hash, never a value): of
the document its store would export and of the public host key it files beside it for each VM, which the export carries
(review 673's M2: a VM a drained job made, its key filed after the hand-back's export, changes it, so the retire exports
again); a digest not read, a known-hosts file the key holder cannot read among them (review 681's L1: `status` then
answers no digest and is answered all the same), refuses `retire.undigested` with the hold standing. The computer's side
(`client/hold.py`'s `held`) asks `retire.hold` once, then `retire.drained` each step until no job is open, saying each
change of the jobs it waits for, and at its deadline asks once more before deciding: drained, it asks `retire.hold` once
more, whose digest is the hold's (C3: a secret changed between the export and the hold is exported again); else the run
stops, exit 2, naming each job left with the machines it locks, the hold standing for the retire run again
(`tests/unit/test_control_retire_hold.py`). A retire given up leaves the controller held until the hold is lifted (card
L62, review 673's M4): `retire.lift`, an approved act at the page or at any computer (a passkey's, or under
`approvals_cli` typed the asking computer's own, at once, as the controller's other acts), which needs no word of the
holding computer's, names the holder whose hold it lifts, shown in its approval, and lifts nothing where another holds
(review 681's L3); revoking the holding computer lifts it in the revoke's own transaction; and a controller rebuilt from
an export taken while held comes back unheld (`restore.cleared`), each of the three but where a hand-back's release
owes a re-key (rule 5 below, card L74); each lift, the revoke's and the rebuild's too, and
each sign-in a hold cancels, is a row of the trail (review 681's L6). The retire reads its hold again (`Held.still`,
`client/hold.py`'s `still`) before the record and before the mark, and where this computer no longer holds the
controller stops, exit 2, with nothing more changed (review 681's M2); run again, it holds the controller again before a
record, and after one lists the VMs again before the mark, so that a VM the controller made since stops it (`APPEARED`).
Each hold cancels, in its transaction, each Claude sign-in waiting for a code that has not expired and is under no open
job (L25's step 2, review 673's L6), and names its machine in its answer, which the computer says: a code given then
would be refused `controller.held`, and the claude left waiting on the VM ends at its own deadline. While held, the
scheduler starts no row (`schedule.tick`), so nothing is refused or audited each minute, and a secret is neither
replaced (`secret.replace` refused `controller.held`, review 673's M5) nor taken out by a setup answer (`setup.answer`
refused `controller.held` where it would remove one, review 681's L4) or by `secret.remove` (card B8), since the retire has taken the hand-back's
digest. An answer the computer does not get (a lost session, one it cannot read) is read again once over a new session
(`retire.drained`, which writes nothing), as is any refusal but another computer's hold, none, or this computer not
admitted (review 681's M1: a hold refused `internal` may have landed), and the run stops saying what it found: the hold
standing (`STANDS`, as `retire.undigested` says), none (`UNHELD`), or that the controller may be held (`MAYBE`), never
that it did not hold where the hold stands (review 673's M3).
**The hand-back's wrap, read as an attacker would** (card L25a; `N-20` section 6, item 5, which leaves it to this
reading). The hand-back gives this computer the store's identity wrapped for its age key, so that the export it is
sealed opens every secret with no passphrase. Whoever holds that wrap and any copy of the store's ciphertexts reads
every secret the store ever sealed to that identity, every earlier export's included, so the wrap is held to these rules
before it is built. (1) The recipient is never a caller's word: the service and a bridge's caller are not trusted with a
value, and a recipient of their naming takes the fleet. The key holder wraps only for the recipient the saves are sealed
to that is this computer's, as the hand-over kept it, checked against its own device table, never a revoked device's.
(2) The wrap is made in memory into the hand-back's export alone, never written into the store's file, so that no later
export, backup or copy of the control VM carries it. (3) It is a release of every secret to one device, so it runs at a
person's approval (a passkey at the page, or `approvals_cli` typed at that computer's terminal), never on a bridge's key
alone, and is a line of the key holder's own release log. (4) For the retire's hand-back alone, which the retire makes
before the hold (X76's order: the hold's window holds only the hold and the record), the hold's digest the one compared
with the hand-back's (review 673's M1). (5) From the hand-back on, a re-key is owed: a retire given up after it, before
or after the hold, leaves the computer able to open everything sealed so far, which is its own fleet's, but nothing
sealed later is safe from a copy of the wrap, so the re-key owed is kept in `retire.json` and the store re-keyed
(`rekey`) before the controller drives the fleet again (card L74). The controller keeps its own record of the release,
never resting on the computer's word alone (review 690's M1): the key holder's `store.wrap` line of its release log
names the identity released (`identity`, the SHA-256 of the store's recipient, `Store.named`), and its `status` answers
the identity held and whether a line names it (`rekey`, true where the log cannot be read); and the service marks, in
the transaction that admits a hand-back's job, that a release is under way (`jobs.RELEASED`), naming the identity once
the key holder is read, and holds the controller for the asking computer there where none holds it (review 704's H1):
from the release's record on it admits only that retire's own jobs and an export, takes no secret and runs no schedule
(a run refused `controller.rekey` stays due), and its attention list says the hold by its state (`attention.RELEASED`,
review 710's L3): a retire under way, starting that retire's own jobs and an export until its holder finishes it or
gives it up (`RELEASED_SAID`); a re-key owed, starting an export alone, the retire's own jobs refused, until the
computer `jobs.REKEY` names runs `aw control rekey` at a person's approval (`REKEY_SAID`), or, where that computer was
revoked, until another computer of the fleet runs it, and then the lift (`REVOKED_SAID`, review 717's L3, 723's
L4); and a controller rebuilt from an export after the release, whose store is re-keyed already, so that its rebuilding computer's give-up alone lifts
the hold (the same item), so a retire stopped between the hand-back and the hold leaves nothing driven. A retire is given up by a verb of its own, `retire.given_up`, the computer's at its bridge,
with its `retire.json`'s word (`rekey`), refused `retire.elsewhere` where another computer holds the controller and
`retire.finished` once it was told it is retired: where a re-key is owed by any of the three words, the controller is
held for it (`jobs.REKEY`, the hold kept for the asking computer), and admits no job but an export (`controller.rekey`),
`retire.hold` and `retire.told` refused the same, and no secret replaced or taken out, as under a hold; else the
computer's hold is lifted and the records taken out; either way each hand-back save still waiting is removed, no
retire collecting it (review 690's M2), and the computer takes out its `retire.json`, so the retire run again begins
afresh (`retire.py`'s `given_up`). `retire.lift` is refused `controller.rekey` while the re-key
is owed, and lifts the hold and the records once it is not; a revoke of the computer the release went to, or of the
holder, hold the controller for the re-key where they would lift the hold. Every rebuild re-keys the store at its
first unlock (review 704's M1): `handover.restored` opens the export's store by the passphrase, then has root re-key
it (`rekey`) before the machine slot is made, so a rebuilt controller never runs on an identity a hand-back may have
wrapped, whichever computer rebuilds and whatever its export recorded, an export taken before the hand-back too; the
key holder's release log is in no export, so the rebuild writes the identity it is about to re-key away beside the
export's digest before the re-key and marks it done after (`rekeyed` in the key holder's folder: a rebuild run again
re-keys only where it is not done, and keeps the name the first run read, review 710's L1) and names by it a release
the export recorded unnamed. A rebuild from an export taken after a release lifts the hold it carried and is held for
the re-key by the rebuilding computer's word, the hold its own (`restore.cleared`, review 698 on L73); the rebuilding
computer lifts the hold by giving up, owing nothing more, since the store holds a new identity. The re-key is at a person's approval: `store.rekey`, an approved act at a computer's bridge (as
`secret.replace`, `approvals.Reason.SECRET`), whose run tells the key holder (`rekey.approved`) that this computer may
re-key once within two minutes; the computer then sends `rekey` with the passphrase over its input channel, straight to
the key holder (`client/bridged.py`'s `rekeyed`), which takes it only where it opens the passphrase's slot
(`unlock.refused`, the approval spent either way, a wrong passphrase counted against the passphrase's slot as an
unlock's is and the re-key refused `unlock.wait` while the slot waits, review 704's M2), seals every secret to a new identity, keeps the machine slot by the
credential systemd hands it, and logs the new identity's name; no wrap made before opens what it seals from then on.
Root's `rekey` stays root's, refused while the machine slot exists, which is why the rebuild's is made before it: after
the hand-over root has no road that carries a person's passphrase (the hand-over's steps are closed, the updater reads
no secret), so the person's re-key is the bridge's under approval, as a put is, and once re-keyed the computer gives the
retire up and takes out `retire.json`, or its word that a re-key is owed where another computer holds
(`retire.py`'s `rekeyed`, `tests/unit/test_control_rekey.py`). (6) The machine slot and GitHub's login stay out of it, as of
every export (`UNEXPORTED`). The reading is L25a's; the wrap is card L68's, built to it. At the hand-over's saves step
root keeps, beside the service's `saves.keep`, the computer's device and the recipient its saves are sealed to in the
key holder's own folder (`computer.keep`, root's alone, `keys/service.py`'s `COMPUTER`, the recipient parsed by age and
a refusal logged), the one recipient a wrap is ever sealed to (rule 1). The hand-back is a job of its own kind,
`retire.handed` (`names.RETIRE_HANDED`), started at a computer's bridge alone and on the approvals' list whatever it
asks (`approvals.py`'s `HANDBACK`, a secret's release: rule 3, its page naming every secret released and the computer it
goes to); while held it is admitted only from the holding computer, as the key job is. The service names the asking
device in its arguments (`jobs.ASKER`) and opens its grant (`Allowed.wrap`) for that device, so only the kept computer's
own ask releases (review 690's M3). `store.export` answers that grant, under the store's lock, with the store's
document, the host keys filed, and the identity sealed in memory to the kept recipient (`keys/store.py`'s
`Store.wrapped`), only where the grant's device is the kept one and the service's device table holds it as a computer
not revoked (`wrap.device`; none kept, or a kept file that is no regular file of its form, `wrap.unkept`, read without
waiting on a FIFO), and only once the release log holds its line naming the device and the recipient's fingerprint. The
job (`job/backup.py`'s `handed_back`) writes it as an export whose `keys_identity` member is the wrap, sealed to that
recipient alone, never to the saves' recipients the service gives, and leaves it as a save of its own kind
(`saves.HANDBACK`), which `control sync` and the daily pruning leave and only the retire collects (rule 2: no file but
that ciphertext holds it). What is kept, read as an attacker would: the key holder's folder holds the recipient, a
public key, and the release log its fingerprint; the service and a job see the wrap only as ciphertext to that computer;
the controller's root, which can read the key holder's memory, gains nothing it could not take before; the person at
that computer, or anyone with its saves key, opens with the hand-back every secret the store has sealed to that
identity, which is why the re-key is owed (rule 5), kept in `retire.json` (`retire.REKEY`) before the hand-back is asked
(`tests/unit/test_control_retire_wrap.py`). Rule 3's approval, the asking device and the revoked check are the service's
word (`grant.open` and the device table are the service's), so a service taken over can release with no person
approving, though only to the recipient root kept. A kept computer revoked or lost refuses every hand-back
(`wrap.device`) until another is kept, which at a controller made already is only by rebuilding it from its last
export with its control VM stopped (`control --rebuild`). A controller rebuilt from an export keeps the computer that
rebuilt it, at the restore step (card L73), never one the service names. None kept refuses the hand-back
`wrap.unkept`, whose sentence names the two roads that exist: a `control` or `control --rebuild` stopped before it kept
one is run again at the computer that ran it, and a controller made already keeps one again by that rebuild. At the
import, the hand-back's one proof
of origin is that it opens with this computer's saves key, whose recipient the service's own store keeps too
(`service/saves.py`'s `saves.recipients`), and age says nothing of who sealed: so a service taken over can hand the
import a hand-back of its own making (review 694's L7). It gains nothing by it: it can already put any secret on its own
approval word (`secret.put`) and release the wrap with no person approving (above); a host key it forges for a VM this
computer pins is compared first and refused, and one for a VM it does not pin fails the proof, which takes no key at
first use (`UNPROVED`).
**The retire's mark on every host** (card L25b, `control/retire_hosts.py`'s `unnamed`): as each host's administrator,
every pool's mark is read and compared with `fleet/mark.py`'s `unnamed` before any is written, so that a mark naming
another fleet or another control VM, or none that can be read, refuses the step with nothing written, naming that pool
and host; a comment Proxmox holds on more than one line, which the administrator's client writes on one alone, refused
the same way (review 673's L2); then each is written in order, the current host's first (`pve/outside.py`'s
`pool_marked`), and each read again: one that does not read as this fleet's mark naming none (a write lost, another's
after it) refuses the step, naming what it holds, so that the record never copies a mark no host holds; the current
host's, read again, is the mark handed back for `mark_copied`. A mark naming none already is left and said, so that a
retire stopped between two hosts finishes run again (`tests/unit/test_control_retire_hosts.py`). The controller files
the host key of a VM it made after the hand-over in its key holder's known-hosts file (`keys/relay.py`'s `kept`), and
this computer's proof checks a VM's key strictly against its own file, never taking one at first use, so such a VM is
not proved until the import files it (`UNPROVED`). Every controller's export, so the hand-back too, carries the keys the
key holder files under a VM's identity, public keys alone (`fleet/export.py`'s `vm_host_keys`, card L62: the key
holder's `store.export` answers them beside the store, `relay.filed_keys`); an adopted machine's, which its proof files
there too (card L20f), it leaves out, so that a controller holding one makes its exports and hand-back as any other
(card L99, `tests/unit/test_control_keys.py`). The import files each where none is (below), so such a VM is proved once
the hand-back is imported (`tests/unit/test_control_retire.py`).
**The retire's last acts** (card L63, `control/retire_hosts.py`'s `Admin`, `control/client/handback.py`). Each host's
administrator is signed in once for the run at the run's terminal (`signing_in`: `init_api.signed_in`, as the
bootstrap's), its login renewed before each step and asked again where it ran out (`EXPIRED`), and its privileges read
on `/` before the step's first call (`bootstrap.lacking` over `privileges.CONTROL_CALLS`: `pool_marked`'s rows for the
mark, `token_again`'s and `unaudited`'s for the tokens, `REMOVE_CALLS` on the control VM's host); a sign-in left,
refused or lacking a privilege refuses the step, what was done kept (`UNSIGNED`, `LOGIN_LOST`, `LACKING`); each of
these sentences names the run it is in, the retire's or the take-over's (`Admin`'s `run`). The tokens
(step 9): this computer's vault is opened first, so that nothing is made again where its secret cannot be sealed
(`UNVAULTED`); then on each host the token the fleet runs on (`host.yml`'s `token_user!token_id`) is made again
(`pve/outside.py`'s `token_again`, Proxmox's regenerate: its grants kept, every earlier secret, the controller's copies
with it, refused from then on), its new secret sealed at once as `token@<host>`, and the status reads' token
(`<user>!audit`, whose secret the controller alone held and no vault row keeps) deleted, each grant naming it taken
away first (`unaudited`, by `acl_delete`), one gone already said. A secret made again and not sealed is said (`UNKEPT`): runs are refused at that
host until the retire run again makes it anew. The control VM (step 10): the one `bootstrap.json` keeps is deleted at
its host as `--replan`'s removal deletes it (`bootstrap.removed`, its sentences the retire's), its protection turned off
and stopped first; one no guest of its host's now, or a guest at its VMID that carries none of its mark, is said as
gone, and no record, or a host no longer the fleet's, names it for the person. Its tailnet device is deleted by the
node's ID the tailnet step answered at the join, kept in the record (`TAILNET`), through Tailscale's API on this
computer (`engine/release.py`'s `device`, under the VM's name alone), or named for the person where none is kept. The
import: the hand-back, sealed to this computer's key to the controller's saves (`saves_key`), read by
`export.read_digested`, must be a controller's export carrying the store's identity wrapped for that key
(`keys_identity`, card L68); the store's secrets of the vault's closed list are opened with it
(`store.exported_secrets`; the store's own, the status reads' token among them, left out) and become the vault's: one of
the vault's that the hand-back lacks, a secret the controller took out (its setup takes `anthropic_api_key` out), is
taken out and named (`TAKEN_OUT`, review 689's M2), the names kept in `retire.json` (`taken_out`) before the vault's
write, so a run again after a stop there names them still (review 694's L3). The vault is made where none is, and its
key only where no vault is: a vault whose key is not found refuses with nothing written (`UNKEYED`, `importing.own_key`,
`vaultkey.make_key`). Every host key it carries is compared with this computer's pins first, whatever its type: the
known-hosts file's keys under its identity, then the vault's; one not among them refuses the import with nothing written
(`DIFFERS`, review 689's H1 and M3: a key of another type filed beside the pin would be accepted by ssh). The vault
never replaces a VM's key
([§16.9](9-fleet.md#169-fleet--the-fleets-files-the-settings-the-secrets-and-the-fleets-mark)), so the refusal names the
one way on: every key refused is kept in `retire.json` (`differed`), all named in one refusal (review 694's L5), and the
run again leaves those keys aside, this computer's pin kept and said (`LEFT_ASIDE`); another key for it is refused
again. A VM whose key did change is made again, under a new identity. Then each key not left aside is filed where the
file files none under its identity, and only then kept in the vault; a key filed there between the compare and the
filing refuses it before the vault keeps it, said with the secrets written (`UNFILED`, review 694's L1). A known-hosts
file that cannot be read at the compare is `UNREAD`, nothing written. Run again (the hand-back made again after the
hold), it writes the same. Standalone, last: the client folder goes whole (the controller's address, this computer's
keys to it and to its saves, `bootstrap.json`, `retire.json`), so a controller's export collected here opens only with
the recovery key; an agents' server registered with an agent device is named, since every run now leaves the device
aside, with `aw mcp`, which registers it again, its options the person's (`tests/unit/test_control_retire_admin.py`).
`--on <machine>` (card L20c, `control/on.py`), the controller on a machine of the person's own in place of a control VM,
is in help and the command reference since card L20i ran it whole in containers (`molecule/on/`,
[§11.3](../testing.md#113-the-playbook-scenario--just-test-system)), and refused before anything: first with any of the
control VM's options, `--rebuild` too (`ALONE`), `--name` alone taken with it; then by name (`refusal`: this computer,
which is `localhost`, `localhost.localdomain`, a loopback or unspecified IPv4 address in any form the resolver takes, or
its own host name, whole or its first label (`here`); a machine `machines.yml` lists by its name or address; a Proxmox
host of the fleet's by its folder's name or address; a controller never goes on a member of the fleet it drives);
then it installs the controller (cards L20g and L20h, `on.installed`), refused first with no terminal, with no screen
for the passkey's link but where the fleet's record hands over (`NO_SCREEN`, as `control`), with no controller's name
(`named`: `--name`'s, else the machine's first label; an address names none, `NAMELESS`; a name is a host name's one
label, `UNNAMED`), and at a fleet with Proxmox hosts where they cannot be read or a host's token has the audit token's
name (`AUDIT_TAKEN`, as `control`). Its run resolves the machine as the person's `ssh -G` does, by the fleet's `ssh_executable` (`resolved`,
`ssh/resolved.py`'s `-G` of their own `~/.ssh/config`: its IPv4 address, account and port) and refuses an alias, an
address of this computer's (one a socket binds to here, `local`) or one a listed machine's name resolves to
(`aliased`), and a record of another plan
(`second`: control `--on`'s for another machine, `ON_DIFFERS`, with its own line and the bootstrap account's removal;
a control VM's, `DIFFERS`). A fleet's record handing over goes to control's half's `rehanded` before any question, as
`control`'s does, where a name the record hands over that `machines.yml` does not list, which only a Proxmox host could
hold, is refused (`UNHOSTED_LEFT`), never dropped by `machines.split`, which has no first host to give it to. Then
`probed`, before anything is asked or made there: the machine reached by the run's route as a listed machine at its
port, strict against the key pinned for its address where one is (`KEY_DIFFERS`), else taking its key at this first
use, running `PROBE`, which says Tailscale's state and each interface that holds the address; refused where it is not
reached (`UNPROBED`), its key is no ed25519 key (`NOT_ED25519`), its Tailscale has a login (`LOGGED_IN`: the step
after would take the person's node for the controller's; one the folder's record accounts for, a run again's, goes on)
or cannot be read (`TAILNET_UNREAD`), or no one interface holds the address (`UNHELD`, the updater's own refusal). At
a fleet with Proxmox hosts, then the Proxmox part `control`'s road drives but for the VM's making (card L20h,
`on._hosted`): each host opened and its pool's mark read for another controller (`UNLEARNT`), each administrator
signed in (`SIGNING_IN`), held at every host to the last step's calls alone (`ELSEWHERE_CALLS`), the fleet tokens read
and the fleet's VMs listed, each refusal said before the yes with nothing made, and every login closed at the run's end.
Else the plan (`PLANNED`, then at a fleet with hosts `on.HOSTS` and the VMs' `HANDING_VMS`: the controller and the machine, the bootstrap account and its expiry, its host key taken at this
first connection and pinned for its address in the state folder's `known_hosts` or checked against the one pinned
there, the steps after, what it changes there and what stays as it was, below) and the yes. Then the export, written by `export.checked` and
`export.write` as the control VM's run writes it (a fleet of machines alone exports, card L71), the vault's and
`machines.yml`'s digests it was written of kept in the bootstrap's record (`_export_kept`), so that the last step
writes it no second time (review 699's M1); the bootstrap key and
the bootstrap's record (VMID 0, the machine's port kept where it is not 22, every ssh of the bootstrap's at that port,
`Plan.port`); then `enrolled`: the person's sudo password asked hidden (sent only where sudo asks one, never kept), the
guest helper's `bootstrap-make` making `names.BOOTSTRAP` with the bootstrap key alone and an expiry two days on, never
none, refusing one whose expiry has passed, closed where a hand-over closed it and expired where it ran out
([§16.10](10-guest.md)), over the Target past the probe, which checks the key it took, and that key pinned
(`bootstrap.pinned`); one not made is said (`UNENROLLED`), exit 2, and a run again goes on; one the machine stopped
answering in once the helper ran may be made (`UNSURE`), as a pin that cannot be written leaves it made. Then the store's passphrase, each host's audit token made
as `control` makes it (`on._audited`), and control's half (`_half`, card L60) at a `Where` of the fleet's hosts, none
at a fleet with none, the bootstrap's record keeping them (`_hosts_given`) and the store given each one's two tokens,
over a direct way: the release, the store, the tailnet, this computer enrolled, the
passkey, the saves and the last step as a control VM's, said as `HANDED_ON`, each of its words said of the machine and
of `control --on`'s line (`bootstrap.worded`, through `Half`'s `noun` and `again`; a login left named as one
where the run signs in to a host, `signed`; the control VM and its name said as the controller of that name on the
machine, `name`), the refusals of the fleet's hosts before the plan (`places`, `AUDIT_TAKEN`) and the questions of the store's passphrase, Serve and the auth key (`PASSPHRASE`, `HTTPS_ASKED`, `TAILNET_KEY`: card L86) worded the same. At a fleet with no host the last step says no host's sign-in and hands the adopted machines' hand-over no `pool`, so the record's line names the hand-over, never a pool's mark (card L86); and the plan names no pool's mark, Proxmox or rebuild (`said_plainly`'s `hosted`: `SECOND_ALONE`, which says plainly that nothing rebuilds a lost controller of a fleet of machines alone, since `aw init --import` reads no export without a host's folder, `NO_HOST`, and names the take-over as the way back once it is stopped for good, card L95a; `UNREACHED_ALONE`; `EXPORTING_ALONE`). Each sentence that names the adopted machines says one as one (`WEAKER_ONE`, `HANDING_ADOPTED_ONE`, `ADOPTED_UNHANDED_ONE`, `UNHOSTED_LEFT_ONE`, `STILL_ONE`, `LEFT_TO_HAND_ONE`). Each refusal once the account may
be made, and a cancel or an interrupt there, says it stays until its expiry and the command that removes it now
(`OPEN`, `removal`). What `--on` changes on the machine is the controller's accounts, folders, packages and units; the
apt sources of Tailscale and GitHub's CLI, each added only where the machine has no source of its own for its URI,
which apt then installs from, and removed again by a role that fails after adding it; `sshd`'s settings for its own two
accounts alone (`install.drop_in`'s `own`: the password and keepalive lines in the bridge's and the jump's `Match User`
blocks, none outside them), whose key lines answer only from the tailnet's ranges and the networks of the interface it
is reached on (the updater's `from=`, `_held_from`, read back without it); and Tailscale joined, a node this run did not
join never logged out (`handover.UNJOINED`). Its interfaces, its firewall (no table, `nftables` not installed, nor the
recommends of the controller's packages, since iptables', which Tailscale's depends on, is `nftables`: card L20i's run
found it; the apt repository's `python3-debian` keeps its `python3-apt`, which Ansible's apt module takes; and the
role's `ssh.socket` and `nftables.service` checks skipped), apt's upgrade settings (no `names.UNATTENDED`,
`unattended-upgrades` not installed: the person's own), its other services and `sshd`'s password settings for every
other account stay as they were, the hand-over naming no agents' bridge and, where the address is `tailscale0`'s, no
owner's interface (the updater's `OWN`, kept in the inputs). The hand-over closes the bootstrap account whole: its key files, its
sudo rule and its expiry (`handover.hand`). Every plan of `control`'s says
plainly what N-23 section 13's points 21 and 23 leave (`on.said_plainly`: never a second copy of a controller beside one
that runs, a control VM on Proxmox included, a lost one rebuilt from its export once it is stopped, which a rebuild's
own plan leaves to its own words; "only a person" is a person at a terminal, where an agent can type what is asked but
give no passkey) and, where `machines.yml` lists machines, what point 10 leaves on them: their root writes their marker;
the last step hands each over (below), one not reached staying on the list for a run again (a rebuild's plan says
instead that each is proved again once its review ends, `REPROVED`, one as one, card L99a); and a computer that never
learnt of the controller still changes one until it is handed over, nothing it holds telling it so (the plan names the
ways its record is brought up, never `control`).

The fleet's VMs on every host are handed over at the last step, before its ssh, at the computer and by the person's
key (card L19). The fleet key's public line the store step answers (`handover.stored`'s `public`) is kept in the
bootstrap's record (`fleet_key`, `UNFLEETED` where it names none), so a run again has it. The plan names the VMs the
pool's members show the fleet owns (`control/machines.py`'s `owned`, and `every` over the fleet's hosts:
`engine/fleet.py`'s `members` and `refusal`, never a reader of its own), and refuses the run before anything is made
where a member cannot be read (it may be one, `UNLISTED`), where one of them has a name the record's list cannot hold
(`fleet/machines.py`'s `name_refusal`, a dot among them, `UNNAMED`; `TWICE` for a name two of them share), or where
one not handed over yet is not running (`STILL`). It says that each one's next start by Proxmox is a new cloud-init
instance in `rekey.INSTANCE`'s words (`HANDING_VMS`: the host keys are kept only on a VM whose first deploy finished,
X42 having found them kept only with F22's drop-in a converge writes; the name is written again unchanged). After the
administrator's login and the mark's check, and before the first VM changes, the pool is listed again and the record is
written handing over to the controller with those VMs listed and the fleet key kept as that controller's (J13a's
`Controller`, so that `status` and `deploy` take its lines as the fleet's). Then each VM in turn is read as a changing
run reads it (`fleet.requested`) and, over this computer's SSH signed by the person's key (through the route's master
where one is taken), its account, the automation account where its record names one and vm_user's otherwise, given the
fleet key's line in the product's form by the helper's `keylines-add`
([§16.10](10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)); the person's own line stays, card
L19c's to take off once the controller has proved the fleet key. Then its cloud-init keys in Proxmox are set to that
same line alone, in the product's form (`guest/keylines.py`'s `product_line`, card L46n), as the administrator
(`pve/outside.py`'s `machine_keys`: read, held to its SMBIOS UUID and written with that read's digest, nothing sent
where they hold it already; `VM.Audit` and `VM.Config.Cloudinit` among `CONTROL_CALLS`), its identity (its SMBIOS UUID)
is kept in the bootstrap's record (`handed`). Then, where the bootstrap keeps the controller's probe key's line, the
same login reads the VM user's home and makes the read job's account `aw-reader` there for that user and the workspace
configure reads (`vm_projects_dir`, else `projects` in that home), through the helper's `reader-make`
(`machines._reader_made`, card L93, as configure does at a controller,
[§16.10](10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)): its sudo rule the held probe's alone,
its one key line the probe key's, `READ_MADE` said; a VM user or workspace the gate's words refuse makes none
(`READ_UNTAKEN`). Then the VM is taken off the list. `KEYED` says it, with `keylines`' own
sentences where sshd's files were defaulted or an `AuthorizedKeysCommand` stands. No step relies on that new instance to
put a key on, nor takes `sshkeys` for what a VM holds (X42's H-2: cloud-init's keys only add): the key is on the account
first. A new instance does write its own line over the account's line of a key it lists (cloud-init's
`update_authorized_keys`; X19's case 5 saw the comment go where `sshkeys` held the key bare), so `sshkeys` holds the
very line the account was given, and the line stays the fleet's. A machine's line of the fleet's key is recognised by
its comment (`keylines_read.COMMENT`) only where a line's IDs are read, and only to act on a line that has them: a
take's one reader, `adoption.strangers`, chooses by a line's comment the keys the take offers to remove (every line of
a key one of whose lines names a controller of no record's, `deploy._strangers` going by fingerprint), and spares a key
whose fingerprint is a kept key's; the adopted machines' undo keeps any other as the owner's edit.
`status` goes by the key itself, its fingerprint against the record's controllers' keys. So a line whose comment went
is never taken for a key of no fleet. A VM refused (no address, its line not added, its keys not written, its
`aw-reader` not made: `UNADDRESSED`, `UNKEYED`, `UNREAD`), or a run that stops between VMs (`STOPPED`), keeps the VMs left
listed, the mark and the record naming no controller. The mark of none lets a changing run through meanwhile (`aw
deploy` may make a VM; review 611's H1, ruled so), so every run, the first and a run again alike, lists the pool again
and adds to the record's list each VM of the fleet's neither on it nor handed over (`missing`, by identity, so a VM made
again under a handed-over name is handed over too); a VM the pool no longer holds is taken off (`GONE`). The mark and
the record are named only once a listing made after the last VM was handed over finds none missing, and only then does
the last ssh go (`tests/unit/test_control_machines.py` against the fake and F30's stand-in machines: the order, a stop,
`GONE`, the listing's refusals; `tests/unit/test_control_bootstrap.py` the last step's order, a stop after each VM and a
run again with a VM made between the runs).

The hand-over ends with the controller running the fleet by the fleet key alone (card L19c). Before the last ssh the
computer sends the export it wrote (or kept) to the import step; where the one kept is not there, or is of a vault,
hosts or a `machines.yml` other than the fleet's now (the vault's and `machines.yml`'s digests and the hosts it was
written of kept beside `export` in the bootstrap's record), it is written again first, its passphrase asked where this
run has not, and the line says so (review 645's H1 and L2, review 663's M7: the controller scans and proves each adopted
machine where its own copy of `machines.yml` says). Where the controller imported an export of the vault and
`machines.yml` as they are now (or the take's end removed the vault) and of the hosts the record holds (`imported`,
`imported_vault`, `imported_machines`), the last step answers at once, writing and importing nothing (`_imported_now`,
review 649's L4). The import step (`handover.py`'s `import`, its bytes framed after the
request's line as the restore's are) opens it through the base's one reader (`fleet/importing.py`'s `opened`,
by the export's passphrase: typed again on a run again where the controller has not imported it yet), puts the vault's
secrets, and the export's `claude_code_settings` (`handover._managed`), into the key holder's store (`secret.put`, as
root), that setting taken out of the staged `settings.yml` through the fleet's settings writer (`handover._unmanaged`,
the file removed where it holds nothing else), so the service's fleet folder keeps none of it (review 685's H2), and files each VM's host key from it for the fleet key
(`host.file`, which root may ask too), never writing the vault there. It keeps each host's hop keys of the export's
`hop_keys` member ([§16.9](9-fleet.md)) by `hopkeys.keep(home, host, keys)`, in the staged fleet folder, so that they
come in with it, owned by the service (`handover._hops_kept`, review 649's M1): a hop the export carries no key for
stays refused at the controller. The step's line names the files, then each count of secrets, VMs' host keys and hosts' hop keys that is not nought, singular for one (`handover.imported_said`, card L86). The staged record names the control VM the request names (`controller`, the ID
`controller.json` keeps), with no hand-over under way (`handover._named`, card L66): the control VM's own record names
it, as `adoption.party_of` holds a controller's record to. It then renames the export's other files into the service's
state folder's `fleet` folder, which L46a's `Fleet` reads, keeps that control VM's ID beside it (`record.SELF_FILE`,
0600, the service's: its own ID, which its jobs are handed, never read from the record alone; review 684's D1) and the
export's digest (`fleet-imported`), which a run again reads first. A folder of another fleet there is refused before
anything is put. A fleet of machines alone's export (card L71) is imported the same way: its `machines.yml` the
service's, no host's folder and no hop's key. At this computer, the adopted machines' hand-over run again
(`adopted_again`) opens such a fleet's vault by the listed machines' settings (`_alone_key`), where a fleet with hosts
opens it by the current host's.
Once the record names the controller, the computer starts one job of `machine.take` (`job/take.py`) for each VM it
handed, in turn, through the controller's API, holding the VM from its place as a deploy naming it holds it
(`verbs.placed`, review 685's L3); a take the controller refuses for no status read having landed with the VM's
address (`signins.UNPLACED`: its first read, made due by the import, may land after the takes are asked) is asked
again, said once, for `taken.PLACED_MOST` at most (`taken._placed`, card L43's third round). The refusal makes the
status read's row due at once (`main._unplaced_read`, by `Scheduler.due` as a deploy's end makes it), once a VM each
`UNPLACED_READ_EVERY` seconds by the scheduler's clock, so a take run again alone, with no other operation to make a
read due, still waits for a read that is under way (card L43's finding 32). The job reaches the VM
through `Reach.machine` as its automation account,
signing with the fleet key through the relay, and in that same reach the helper's `keylines-only` takes every other
key's line off the account ([§16.10](10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)), so the
fleet key is its only entry; vm_user's account is never so changed. Nothing is taken where sshd did not say which
files it reads, or names an `AuthorizedKeysCommand`, as no file's state then shows the fleet key alone lets in
(`keylines.Unproven`), nor where no `vm_user` is set (review 645's M2 and L1). Each job that took its VM has the
service keep that VM's identity in the fleet's folder (`fleet/taken.py`'s `taken` file), from which the controller's
deploy reads, machine by machine, whether a VM is taken (card L46d), never from job rows or a computer's record. The
computer records a VM taken only once that file holds it, read back (`taken.read`); a take the service did not keep,
as it restarted, is asked again at the next `aw control take` (review 649's L3). A VM the fleet reaches as vm_user's own
account (no `vm_automation_user`) ends settled as kept (`keys.unaccounted`): the person's key and the computer's vault
stay, the line naming that setting, and it is never asked again (M1). A VM every landed status read lists no more is
refused `machine.gone` and drops out of the count (M5). The take says each VM by its name beside its identity, the
name the bootstrap's record keeps as it was handed (`handed_names`, `taken.named`, card L67), the identity alone where
none of one line was kept. Each VM is kept in the bootstrap's record as it settled
(`taken`, `gone`, `unaccounted`); one whose job fails otherwise (the reach refused, `UNSETTLED` until card L46d wires
the hosts, no line of the fleet key on the account, a file left as it was, a release skew or a refusal said as a line)
keeps the person's key, and the hand-over says so with the line that goes on (`taken.goes_on`, naming each VM left
and `aw control take`, which runs the takes again from the first VM not settled), at its end and as its NEXT STEPS
line, and ends failed (2), as one left to hand over does (card L43's finding 32: a VM powered off at its take waited
out `PLACED_MOST` with no address and the run said nothing). `aw status` at the client says each VM the record keeps
handed and none of `taken`, `gone` or `unaccounted` (`taken.untaken`) as a line to do with the same command
(client/status.py's `UNTAKEN_TODO`). A VM the record keeps as taken is never trusted to it
(card L19c, found live at L43's sitting, where an older configure put the person's key back after the take): each
take runs its job again on it first (`taken.PROVING`), whose `keys.taken` event counts the lines it took out
(`take.REMOVED`); one that took a line out is named as taken again (`taken.RETAKEN`), one whose job fails is said
unproven (`taken.UNPROVEN`), the vault then kept and the take failed, and only one that took nothing out is said to
answer to the fleet key alone still (`taken.STILL`). Only once every VM is taken or gone is the
computer's `vault.age` removed, and only where its digest is the one the export the controller imported was written of
(`imported_vault`); its vault key goes with it only where nothing kept is opened by it: no `vault_key_file` or
`vault_key_command` names it, no `init --export --recipient` sealed an export to it (`keyed_export` in the bootstrap's
record, never its path, which a record given up keeps alone: review 649's L2), and the export kept is sealed with a passphrase (`client/taken.py`'s `unvaulted`, whose line names the VMs only where the hand-over handed one, `UNVAULTED_ALONE` and `VAULT_CHANGED_ALONE` where it handed none: card L86). F23's H3 is
lifted for the controller's configure (`wiring.automation`'s `taken`): an automation account is taken where
`common_user_passwordless_sudo` is off, as the fleet key alone then reaches it.
From then on the computer's engine refuses every change to the fleet by the mark (`fleet/mark.py`'s `may_change`): one
mode for a fleet at a time. `tests/unit/test_control_take.py` holds the import, the take's work and the computer's
turn, a stop after each VM and a run again among them.

The fleet's adopted machines are handed over at the computer too, each by the person's key, in an order safe to stop
anywhere (card L20b, `control/adopted.py`, from experiment M-4 and `N-23` section 13's points 8, 11 to 14 and 16): the
controller's two acts on a machine (`Controller`: a scan of its host key at the address it will use, and a proof) and
the computer's (`Reach`, `Over` the real one) are handed in. `control`'s last step (card L20f) runs them for every
machine `machines.yml` lists, after the VMs and the bootstrap key's closing, with the pools' marks named as the `pool`
hook (a rebuild's last step names them alone): each machine reached by the person's key as `aw init --check` reaches
it (`client/handing.py`'s `reaches`, the fleet opened with no Proxmox host, sudo's password the vault's; one that
opts in as its automation account, card L20d), and the controller's two acts as jobs this computer starts as its
client (`Relayed`, a machine not scanned yet scanned before its proof), the record naming the controller with the
machines left on its list (`bootstrap._marked`), a stop leaving each machine not yet begun unread and on the list until
a run again reads it (a first run's list holds every machine `machines.yml` lists, review 682's L5), neither scanned nor
locked once it came (`planned`'s `stop` and `handed`'s `lock`, `ADOPTED_STOPPED`; review 663's L3), its exit status
J6's (`bootstrap.adopted_over`, which says a `machines.yml` out of its shape as `ADOPTED_UNHANDED`, review 671's L1), and
a run again going on from them (the VMs' list keeps no adopted name, compared by casefold, `_vms_left`). A name the
list still holds that `machines.yml` lists no longer is taken off it and said with the way to give the machine up
(`UNLISTED_NOW`, review 671's L2); a list so left empty finishes the hand-over (`HANDED_WHOLE`). Before any of it,
where `machines.yml` is not the one the controller took last (`imported_machines` in the bootstrap's record, the digest
the import or the last send kept), the computer sends it by one call over its session, `machines.listed`, with the
file's text (`bootstrap._relisted`, review 682's M1, card L69), read once, so the digest kept is the text's: the
controller makes it its copy only where its own reader takes it against its fleet, its hosts' names and the VMs its
reads hold kept apart, and it is no more than a job is handed (`layer.EACH_MOST`; `Opened.relist`; `machines.refused`
otherwise, the reader's sentence its fact `said`, the controller's path cut to `machines.yml`), never through a link
(`machines.linked`), `machines.uncopied` where the write fails and `machines.unopened` where it holds no fleet; it
answers its digest and records the call in the audit trail either way. The computer keeps the digest only once the
answer names it, and says so (`LISTED_SENT`); a file past `EACH_MOST` is not sent (`LISTED_LARGE`). One refused, lost,
past the bound or answered in another form is said as `ADOPTED_UNHANDED`, with the controller's reason, nothing handed
over, the list and the digest as they were, so the next run again sends it again; an unchanged file sends nothing. So
a wrong address, port, user or `automation` fixed in `machines.yml`, or a machine added, reaches the scans and proofs
of the next run again, while the hand-over's list holds a machine; once it is empty, every verb a client asks of the
controller whose words name a machine (`vm_name`, the verb's own `Words`) sends it first where its digest is not the
one the controller took, whatever it lists now, so a machine taken out or renamed reaches the copy too
(`remote.relisted`, once, before the verb's own call, so `aw login pi` and `aw deploy pi` alike, a deploy's adoption at
a client (L44b) after it; never under `--check`, nor for `status` or an agents' device; a send that fails or a file the
reader refuses stops the verb, said, exit 2; reviews 693's M1 and 703's M1, M3, L4 and L7, card L44c). Admission gives
`machines.listed` to a device of kind `computer` alone (`ROLES`, `KINDS`), as `machine.released`, and asks no passkey
where it widens nothing: the file is the person's own. But a relist that adds a machine or widens one's `user`,
`automation` or `repos` gives a
party what it did not have, as `vm_user` and `--repos` under the App do, so it waits for a person's approval as
`settings.set` of `vm_user` does (review 693's M2, card L44c): `Opened.widens` reads the text and the copy with the
same reader and names each machine `controls.widened` finds wider (one the copy lists not by casefold, another user,
`automation` turned on, `repos` past the copy's or to or from the fleet's own); a text with none is the copy at once,
and one with any is asked of the approvals' list (`Reason.SETTING`, run at its asker's repeat). Its `request_id`
names one ask, never the text alone: the computer keeps it (`bootstrap.LISTING`) while that text waits, so the run
again spends the approval, and draws a new one for any other outcome or text, so a text approved once, narrowed and
sent again is asked again, never `request.reused` (review 703's H1; `LISTED_HELD` says the machines that widen
against the text the controller took last, the approval's ID and its page's link; `tests/unit/test_control_opened.py`,
`test_control_approvals.py`). The run again is the client's: the record names the controller, so
`control` with no option but the bootstrap's own (`MAKING`; a later word, `--retire`, `--replace` or `--approve` goes
on as it would), at the computer whose record hands machines over to it (`client/remote.py`'s `handing_adopted`), runs
`bootstrap.adopted_again`, the hand-over of those alone and then, the list empty, the VMs' take where the controller
imported this computer's export (a rebuild's record keeping it, `_take_kept`; `LISTED_WHOLE` alone where none was
imported). A machine the list holds
already (`adopted.Judged`'s `owed`, set at any run, a first one's or a run again's, as after a rebuild: card L99a)
stays on it until it is proved, and one whose marker names the controller already goes on it alike, at a first run
too: its key line is found and the controller's scan and proof made, which files its host key, and only then does it
come off, so one whose proof fails is on the list until proved, as `UNPROVED` says: it stays there, or goes back on
it where it was handed already and is checked at a run again (review 745's L1); one not reached stays; while the list is not
empty the computer's vault and its key stay, said (`client/taken.py`'s `LEFT_TO_HAND`, `LEFT_TO_HAND_ONE` for one machine, as `adopted.py`'s `STILL` and `STILL_ONE`), since its reaches open the
vault. The
scan is a job of `machine.scan` (`job/prove.py`: `ssh-keyscan` of the address and port the controller's own
`machines.yml` gives, the service's `Opened.listed`, its keys said in one event); the proof a job of `machine.prove`:
the host key this computer holds under the machine's name that the scan showed, filed for the fleet key under the
machine's listed identity (`host.file`, its grant's `Allowed.file`, that grant's target alone, and a listed identity
by no other grant than a proof's, as `host.unfile`; review 703's L5), then a login through the relay as the account listed, `aw-auto` where
`machines.yml` opts the machine in, J5's read of its marker and `sudo -n true`, then the read job's line (`prove.lined`,
card L84), nothing else; each locks the machine exclusively. The read job's line is the probe key's (`key.public` by
the probe key's name, `Allowed.reader`: a proof's and a deploy's grant alone) as `guest/reader.py`'s `adopted_line`
writes it, its comment the product's naming the handed record's fleet and the controller's own ID, put on the
person's account (`machines.yml`'s `user`, which the service's `Opened.listed` gives beside the account proved, with
the machine's `vm_projects_dir`) by `keylines.add_reader` through the proof's login, by `aw-auto`'s sudo where the
proof logged in as it (keylines' `person`, card L46s); its folder `vm_projects_dir`, else `~/projects` of the person's
home as `getent` gives it. It is held where it is the first of its key's lines sshd reads, else appended to the first
file with the key's other lines there taken out (an owner's change of it said); a copy commented out is the owner's
no, said in the proof's event, the machine handed over unread, and so is a person or folder the gate's words refuse
(`reader.unreadable`: root, a word not plain), which nothing reads: the controller's status says it so and never
dials it (`status_pool.UNREADER`); one not put on fails the proof, saying why. A
machine whose settings the service cannot resolve is refused its proof with why (`unresolved`), never as one with no
address. A hand-over undone after its proof takes the line out with the fleet key's (`adopted.Over.undo`). A configure at a controller (`configure.Configuring._reader`, the probe key's line
the opened host carries, `fleet.Host.reader`) puts it on again, so a release's new probe is pinned at the machine's
next deploy there; a release of the machine (`release.own_lines`, at a computer or a client) takes out every line
whose comment names the fleet and a controller the record names, as it takes the controllers' own
(`keylines.read_lines`); status names no such line among the keys no list names where its key is a probe key the
record keeps of its controller or an active one and its shape the helper's (`keys.read`: the fleet's ID, those
controllers' and their probe keys, which the held probe takes, beside the controllers' keys, J13a;
[§16.10](10-guest.md)), never by
its comment alone. The control VM's own record keeps no entry of its controller (the hand-over's import names it the
controller and writes none; the entry is the computer's record's), so there the read counts that controller's own keys
as the entry would give them: where the service's settings mark a record that names the control VM's own ID
(`record.own_id`) and keeps no entry of it (`status_given._unnamed`), the read job asks the key holder for the fleet
key's public line (`key.public`) and hands it, with its probe key's, to each host's read (`status_given.owned`), the
fleet key's beside the active controllers' keys, and on a listed machine the probe key's and the controller's ID among
the read's. Where the key holder answers no fleet key's line (a refusal, or a key holder that restarted between the
job's asks), the job says the refusal's code as an event of the run (`status_read.UNKEYED`) and that read asks no
machine's keys (`owned` takes the keys out of every block), so it names no line no list names, and never puts
`--remove-key` beside what may be the controller's own key; the next read asks again. That is the smaller of the two
ways: saying the keys unread would need a road of its own from the child to the report. A controller handed over
before this needs nothing written: its next read counts them (live check F8,
where every VM the controller made named its fleet key as one no list names, and the line's own advice, to take it
off, would have cut the controller off; `tests/unit/test_control_status_read.py`). The read logs in by that line alone: as the person's account, never `aw-auto`, the job's
agent holding the probe key and the hop's key held to the hops (above), the line's gate run with no command. A proof that fails takes out the key it filed (`host.unfile`, which a proof's grant may ask for its own
machine alone, shielded from the job's stop, and an unfile that fails passed by so that the proof's own why is said:
review 682's L1 and L2), so a machine re-keyed under its name is proved afresh; a key filed already for another
(`host.differs`, a machine handed over then re-keyed) is said with the way out that is built, `aw release` giving the
machine up with the key filed, and `aw deploy <name>` at the person's computer then adopting it again and handing it over
(`OTHER_FILED`, L44b), and one filed for another machine (`host.elsewhere`, two machines of one image) in its own sentence
(`ELSEWHERE_FILED`; review 663's M3). A machine whose sudo asks that account a password is never handed over: its proof
fails at every run,
whatever the vault holds (review 663's M6). Neither is a
hand-over step: the bootstrap account is closed at the last step, and a run again, or a client's typed name, has no
other way in than the API. `tests/unit/test_control_prove.py` holds the two works, their arguments and the computer's
side; `test_control_bootstrap.py`'s adopted case the last step through `control` and a run again through `dispatch`. `planned`, before
the yes, refuses
a record that names, or hands the fleet over to, another controller (`ELSEWHERE`, exit 1, nothing asked of any
machine) and judges each machine by its marker, read by J5's `marker.read` as the account: this fleet's with controller
none is handed over, one naming this controller is checked, and anything else is left and said in `decide_party`'s
sentence; for those two the controller's scan must show the host key this computer holds under the machine's name
(`hostkeys.kept`), or the machine is named (`UNSCANNED`, `OTHER_KEY`, `UNFILED` where this computer holds none, and
`NOT_READ` where this computer did not reach it) and changed by nobody: the scan proves reach and the host key, never
the login. A machine this computer does not reach goes on the list only where the record names no controller or lists
it already (`NOT_RELISTED` else), so a finished hand-over is not reopened. `handed` then writes the record's list
(J15's `handing_over`: every machine still to hand over, an unreached one among them and a checked one until its proof,
never one left; card L99a) with the controller's key (J13a), before the first marker and wherever the record may come to name the
controller (`bootstrap._marked`); then each machine, under its run lock (cards L20a and L20e, `lock`, by default
`locked`: each `Over`'s take with no wait; a machine another run holds, or whose take was not reached, is left
untouched and refused (3), naming whose run holds it or why, and a lock lost during a machine's hand-over stops that machine alone where it was, its failure said,
and the next goes on): (a) the controller's key line by J17's `keylines.add` (a line the owner edited found by its key and left;
a copy commented out the owner's no, which leaves the machine, says so, `DECLINED`, and takes it off the list, so the
hand-over finishes; a run again leaves it alike while the copy stands, as J17's read does not report it before the
yes; a machine whose sshd names an `AuthorizedKeysCommand`, which the retire's proof refuses as unshown, is refused
here too before its proof, its line taken out again, `COMMANDED`, by `keylines.commanded`, the one rule of both: X77a's
case b); (b) the controller's proof (its login, J5's read of the marker, `sudo -n true`, nothing else); (c) the computer,
never the controller, writes the marker naming the controller by L20's `marker.swap` with the token of the plan's own
read, the days of the marker kept only where it is this fleet's, and only then takes the machine off the list
(`bootstrap._off`, which drops the hand-over once the record names the controller with none left). A proof that fails
takes the hand-over's own line out again (`Over.undo`: only where every line of the key stands in the product's form
for this fleet and controller, so an owner's edited line stays) and leaves the marker; a checked machine keeps its
line. A marker changed since the plan (`Differs`) is left unwritten and said, and the line taken out the same way,
unless the marker, read again, names the controller now or cannot be read. Last, where a machine names the
controller, or the record does, or a mixed fleet's pool's mark was named first (`pool`, which the last step hands over only where the fleet has a Proxmox host), the record names the
controller by J18's `mark_copied` alone, which keeps the list while a machine is on it (its line says the controller
is the adopted machines' hand-over's where there is no pool); else a hand-over left with no list on a record naming no
controller is dropped (`bootstrap._dropped`), so a run that handed nothing over leaves no hand-over to anyone. The exit
status is J6's: 2 where a machine was not reached or failed, 3 where one was left, 0 only once the list is empty. At a
client, a machine's typed name, which `decide_party` answers with an adopt carried out by the controller, is that
machine's hand-over in the same order (`one`): its marker written once, with the decision's token (`any` after a read
root alone may make, root's token said first), a marker of another fleet's written with the day of the write and no
`configured` as deploy's adopt does, and the machine taken off the list where it stands there. No module of
`control/` but `adopted.py` and the retire's `retire_machines.py` (card L25e) swaps a marker, none imports `adopted.py` but those its scan names (`bootstrap.py` and
`client/handing.py`),
and none writes or removes one by the base's verbs (`tests/unit/test_aw_marker_swap.py`'s scan); J6's scan
(`tests/unit/test_aw_adoption.py`) pins each call of `_machine`, `handed` and `one` that reaches a write of
`fleet.json` with what it hands; `tests/unit/test_control_adopted.py` holds the order, M-4's table of who may change
each machine after each stop and the list at each, the refusals and the exit statuses.

A machine `machines.yml` opts in to the automation account `aw-auto` (card L20d, experiment X73,
[§16.10](10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)) is acted on as that account, so the
controller holds the account's keys, never the owner's. Card L20d builds the account and the four verbs the rest calls
through `lib/claude_vm/guest/account.py`, each as root: `exact`, the account's keys made exactly those given over every
file sshd reads for it (the hand-over's controller key alone, L20f; the person's put back beside it and proved, then the
person's alone, at L25's retire); `end`, the account's sessions of other keys ended with their logind sessions, never
the caller's own, and a session left said loudly (L20f's hand-over, from the controller's own session, so that a
connection opened before it is gone); and `make` and `drop`, which deploy and `aw release` call at the person's
computer. A dead controller's machine is taken over by L25 through the owner's `user` and its sudo, `exact` with the
person's keys and `end` of the controller's: where `user` has no sudo, only the console is left, which the opt-in's plan
says before the `y` (`account.TAKE_OVER`). The `account` scenario holds X73's five items against the built verbs
([§11.3](../testing.md#113-the-playbook-scenario--just-test-system)).
