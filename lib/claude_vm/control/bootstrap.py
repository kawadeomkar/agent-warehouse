"""control's bootstrap at a computer (cards L18 to L19, §16.11): the plan, the yes; a fleet with machines exported
first; as the administrator, the control VM cloned outside the fleet's pool, configured, started, its host key pinned;
over the bootstrap account's SSH, the release, store and tailnet, this computer enrolled. The last step: the record
handing the VMs over, each given the fleet's key, the hand ssh, the pool's mark then the record naming the controller,
the bootstrap key removed. Each step reads what is there first, so a run that stopped is run again."""

from __future__ import annotations

import ipaddress
import json
import os
import shlex
import time
import urllib.parse
from collections.abc import AsyncGenerator, Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, cast

from ..schema import printer
from ..schema.printer import line
from ..schema.words import EXITS, Line
from ..text import one_line
from . import names
from .client import state

if TYPE_CHECKING:
    import contextlib
    import threading

    from ..engine import routes
    from ..fleet import paths
    from ..fleet.opened import Host
    from ..fleet.record import FleetRecord
    from ..pve.access import Administrator
    from ..pve.template import Compared
    from ..runs.attached import Context
    from ..secret import Secret
    from .rebuilt import Old
    from .restore import Restored

NAME: Final = names.CONTROL_VM
VM_NOUN: Final = "the control VM"
RECORD: Final = "bootstrap.json"
KEYED: Final = "keyed_export"
HANDED_NAMES: Final = "handed_names"
THEIRS_KEPT: Final = "theirs"
PROBE_LINE: Final = "probe_key"
KEY: Final = state.BOOTSTRAP_KEY
FORMAT: Final = 1
DENIED: Final = "Permission denied (publickey"
HOST_KEY: Final = "/etc/ssh/ssh_host_ed25519_key.pub"
BOOT_FINISHED: Final = "/var/lib/cloud/instance/boot-finished"
TPM: Final = "tpmstate0"
MATTER: Final = "vm"
EVERY: Final = 2.0
BOOT_MOST: Final = 300.0
CLONE_MOST: Final = 600.0
LISTING_LAG: Final = 15.0
PROGRAM_ROOT: Final = Path(__file__).resolve().parents[3]
NO_TERMINAL: Final = (
    "error: control asks an administrator's credential at a terminal, and standard input is none: nothing was made"
)
NO_SCREEN: Final = (
    "error: control shows the first passkey's link and the recovery key at the terminal alone, and standard output is"
    " none: nothing was made"
)
UNSAID: Final = "error: control makes the control VM at its static address: give {flags}; nothing was made"
LEFT: Final = "Stopped before anything was made: the administrator's login or the yes was left."
LACKING: Final = (
    "error: the administrator {who} lacks {privileges} on the host {host}'s /, which control's calls there ask"
    " ({calls}): nothing was made"
)
# §16.11
ELSEWHERE_CALLS: Final = frozenset({"audit_token", "pool_marked", "machine_keys"})
# §16.11
OLD_WRITE: Final = (frozenset({"configure"}), frozenset({"onboot"}))
CALLS_OLD: Final = (
    "those of pve/privileges.py's CONTROL_CALLS that control/bootstrap.py's ELSEWHERE_CALLS names, and configure's"
    " rows for onboot, which a rebuild sends there to keep the old control VM down"
)
CALLS_HERE: Final = "pve/privileges.py's CONTROL_CALLS"
CALLS_ELSEWHERE: Final = "those of pve/privileges.py's CONTROL_CALLS that control/bootstrap.py's ELSEWHERE_CALLS names"
REMOVE_CALLS: Final = (frozenset({"configure", "stop", "delete"}), frozenset({"protection"}))
CALLS_REMOVE: Final = (
    "those of pve/privileges.py's CONTROL_CALLS that control/bootstrap.py's REMOVE_CALLS names, the removal of the"
    " control VM the kept plan made there"
)
DIFFERS: Final = (
    "error: {record} keeps control's plan for VMID {vmid}, {kept}, and this run gives another: nothing was made. Run"
    " it as it was planned: {line}"
)
# §16.11
REPLAN_ASKED: Final = (
    "{record} keeps control's plan for VMID {vmid}, {kept}, and this run gives {given}. Drop the kept plan (a control"
    " VM it made removed only once you confirm that too), and make the control VM as this run gives it? (yes/no)"
)
REPLAN_NAMED: Final = "{refused}; or drop that plan, a control VM it made removed once you confirm it: {line}"
MADE_FROM: Final = (
    "error: {record} keeps control's plan for VMID {vmid}, and the hand-over gave the control VM {name} made from it"
    " the fleet's store: --replan removes a control VM only before that, so nothing was changed. Run control as it was"
    " planned: {line}"
)
# §16.11
REMOVE_ASKED: Final = (
    "{record}'s control VM {name} (VMID {vmid}) is on the host {host}, made from the kept plan, nothing of the fleet's"
    " on it yet. Remove it, its disks with it, after this run's yes, so that this run makes it as it gives it? (yes/no)"
)
UNREMOVED: Final = (
    "error: {record} keeps control's plan for VMID {vmid}, and its control VM {name} is there: --replan removes it only"
    " once you confirm that at a terminal, so nothing was changed. Run control as it was planned: {line}"
)
UNPROVEN: Final = (
    "error: {record} keeps control's plan for VMID {vmid}, and the guest there {why}: control removes only the control"
    " VM it made, by its VMID, name and mark, so nothing was changed. Run control as it was planned: {line}"
)
HALF_REMOVED: Final = (
    "error: {record} keeps control's plan for VMID {vmid}, and after control {done} the guest there {why}: control"
    " removes only the control VM it made, so it went no further, and what was done stays. Run control as it was"
    " planned: {line}"
)
REMOVES: Final = (
    "Before the clone, the control VM {name} (VMID {vmid}) the kept plan made on the host {host} is removed, its disks"
    " too."
)
REMOVING: Final = (
    "Removing the control VM {name} (VMID {vmid}) the kept plan made on the host {host}: protection off, stopped,"
    " deleted."
)
UNDROPPED: Final = (
    "error: {record} keeps control's plan for VMID {vmid}, and the hand-over it began is under way: --replan removes"
    " a control VM only before the hand-over began, so nothing was changed. Run control as it was planned: {line}"
)
REPLANNED: Final = (
    "This run plans the control VM afresh: the plan {record} keeps is replaced at its yes, and kept as it is until"
    " then.{export}"
)
EXPORT_LEFT: Final = " The export that plan named stays where it is: {target}."
TAKEN: Final = (
    "error: VMID {vmid} was taken by another VM after the plan was said: nothing was made, and control run again plans"
    " the next free VMID"
)
NOT_OURS: Final = (
    "error: VMID {vmid}, which {record} keeps for the control VM {name}, holds {what}: nothing was changed"
)
GIVEN_UP: Final = (
    "error: VMID {vmid} holds {what}, not the control VM this computer planned: nothing of it was changed, control's"
    " record of that VMID is given up, and control run again plans the next free VMID"
)
UNDER_WAY: Final = (
    "error: a clone of the control VM is still under way at VMID {vmid}: run control again once it has ended"
)
GONE: Final = "error: the run stopped: what was made stays, and control run again goes on"
HANDED: Final = (
    "The control VM {name} (VMID {vmid}) runs at {address}, its host key pinned in {folder}. {exported} {installed}"
    " {stored} {joined} {enrolled} {named} {passkey} {approvers} {saves} {handed} {recorded}"
)
HANDED_ON: Final = (
    "The controller runs on {name} at {address}, its host key pinned in {folder}. {exported} {installed} {stored}"
    " {joined} {enrolled} {named} {passkey} {approvers} {saves} {handed} {recorded}"
)
UNHOSTED_LEFT: Final = (
    "error: {record} hands over {names}, which machines.yml does not list, and the fleet has no Proxmox host to find"
    " them on: nothing of them was changed"
)
UNHOSTED_LEFT_ONE: Final = (
    "error: {record} hands over {names}, which machines.yml does not list, and the fleet has no Proxmox host to find"
    " it on: nothing of it was changed"
)
REHANDED: Final = (
    "The control VM {name} (VMID {vmid}) was handed over by an earlier run of control: {handed} {exported}{recorded}"
)
NOW_HANDED: Final = (
    "The control VM {name} (VMID {vmid}) is handed over by this run of control, its last step sent again: {handed}"
    " {exported}{recorded}"
)
RECORDED: Final = (
    "The fleet's record ({file}) names the controller {controller}: from this computer every verb is asked of it, and"
    " {sync} collects the sessions a destroy saves there."
)
UNRECORDED: Final = (
    "error: {file} is not there, and control hands the fleet that init made over to the control VM: run {init} first;"
    " nothing was made"
)
ELSEWHERE: Final = (
    "error: the fleet's record ({file}) hands the fleet over to the controller {handing}, where {folder} names"
    " {kept}: nothing was sent"
)
UNHELD: Final = (
    "error: this computer's bootstrap key ({key}) is missing, is no ed25519 key, or is not the key {key}.pub names, so"
    " the last step can be neither sent nor confirmed: what was made stays; put that key back and run control again"
)
IMPORTING: Final = "Importing the fleet's export on the controller, its vault's secrets into the key holder alone."
IMPORTED_ALREADY: Final = (
    "The controller imported this fleet's export already, of the vault and hosts as they are now: nothing is written or"
    " imported again."
)
UNIMPORTED: Final = (
    "No export of the hand-over's is kept here ({export}), so the controller imported no fleet: the fleet's VMs keep"
    " the person's key, and this computer its vault."
)
IMPORT_UNOPENED: Final = (
    "error: the controller did not open the export with the passphrase typed: what was made stays, and control run"
    " again asks it again"
)
UNTAKEN: Final = "The fleet's VMs keep the person's key, and this computer its vault: {why}"
# §16.11
EXPORT_RENEWED: Final = (
    "The fleet's export {earlier} {why}, so it was written again at {target}, sealed with your passphrase, before the"
    " controller imported it: keep that one apart from this computer."
)
EXPORT_MISSING: Final = "is not there"
EXPORT_VAULT_CHANGED: Final = "is of the fleet's vault before it changed"
EXPORT_HOSTS_CHANGED: Final = "is of other hosts than the fleet's now"
EXPORT_MACHINES_CHANGED: Final = "is of the fleet's machines.yml before it changed"
IMPORTED_FIELDS: Final = ("imported", "imported_vault", "imported_machines")
TAKE_KEPT: Final = ("handed", HANDED_NAMES, "imported", "imported_vault", "taken", "gone", "unaccounted")
TAILNET: Final = "tailnet"
EXPORT_RETYPED: Final = (
    "error: the export written again needs its passphrase typed twice alike: what was made stays, and control run"
    " again asks it again"
)
EXPORT_AGAIN_REFUSED: Final = (
    "error: {why}: the fleet's export was not written again, so the controller imported none: what was made stays,"
    " and control run again writes it"
)
FORGOTTEN: Final = (
    "This computer's copy of the bootstrap key is removed, so that a key the control VM's cloud-init writes back"
    " opens nothing."
)
FORGOTTEN_ON: Final = "This computer's copy of the bootstrap key is removed."
UNHANDED: Final = "error: {folder} names no tailnet name of the controller's: what was made stays"
# §16.11
HANDING_VMS: Final = (
    "  then, at the last step, the fleet's key put on each of the fleet's VMs, {names}, beside your key, which stays:"
    " on the account a run logs in as (its automation account, else vm_user's) over your SSH, and as its cloud-init"
    " keys in Proxmox (sshkeys) as the administrator. Its next start by Proxmox is a new cloud-init instance, which"
    " adds the keys Proxmox lists to the account, removing none, and runs cloud-init's user, password and package"
    " steps again: a VM whose first deploy finished keeps its SSH host keys and its name; one that never finished it"
    " may come back with new host keys, which this computer then refuses. The password is put back to Proxmox's own,"
    " where Proxmox holds one"
)
UNKEYED_FLEET: Final = (
    "error: {record} keeps no fleet key, which the store step answers: what was made stays, and control run again"
    " goes on"
)
UNFLEETED: Final = "error: the control VM's store answer named no fleet key: what was made stays"
HANDING_ADOPTED: Final = "Handing the adopted machines over, one at a time: {names}."
HANDING_ADOPTED_ONE: Final = "Handing the adopted machine {names} over."
ADOPTED_UNHANDED: Final = (
    "The adopted machines {names} were not handed over ({why}): each stays on the hand-over's list, and {control} run"
    " again goes on from them."
)
ADOPTED_UNHANDED_ONE: Final = (
    "The adopted machine {names} was not handed over ({why}): it stays on the hand-over's list, and {control} run"
    " again goes on from it."
)
ADOPTED_STOPPED: Final = (
    "{name}: the run stopped before it, unread, so it is kept on the hand-over's list until a run again reads it."
)
UNREAD_NAMES: Final = "machines.yml lists"
LISTED_SENT: Final = (
    "machines.yml changed since the controller last took it, so this computer sent it, and the controller's copy is"
    " it now."
)
LISTED_UNSENT: Final = "machines.yml changed since the controller last took it, and was not sent: {why}"
LISTED_UNREAD: Final = "it answered in a form this aw does not read"
LISTED_LARGE: Final = "it holds more than the controller hands a job ({most} bytes at most)"
LISTED_HELD: Final = (
    "{wider}, which waits for a person's approval ({approval}): approve it at {link}, then run this again, which"
    " sends it again"
)
LISTED_WIDER: Final = "it gives {names} a machine, user, automation or repos the controller's copy does not"
LISTED_WIDENS: Final = "it adds a machine, or widens one's user, automation or repos"
LISTED_KEPT: Final = (
    "machines.yml was not sent to the controller: its copy, the export's, lists the adopted machines {names}, which"
    " this computer's does not (adopted at another computer of the fleet, or taken out here since the export), and"
    " sending it would take them off; they stay on this computer's record's hand-over list. Add each one's entry to"
    " this computer's machines.yml, copied from machines.yml in the fleet's folder at the computer that adopted it:"
    " from then on each is this computer's, {control} run again sends the file and proves each, and taking one out"
    " again takes it off the list."
)
LISTED_KEPT_ONE: Final = (
    "machines.yml was not sent to the controller: its copy, the export's, lists the adopted machine {names}, which"
    " this computer's does not (adopted at another computer of the fleet, or taken out here since the export), and"
    " sending it would take it off; it stays on this computer's record's hand-over list. Add its entry to this"
    " computer's machines.yml, copied from machines.yml in the fleet's folder at the computer that adopted it: from"
    " then on it is this computer's, {control} run again sends the file and proves it, and taking it out again takes"
    " it off the list."
)
LISTING: Final = "listing.json"
LISTING_TAKEN: Final = "taken"
UNREAD_DIGEST: Final = "unread"
UNLISTED_NOW: Final = (
    "{name}: machines.yml lists it no longer, so it is taken off the hand-over's list, nothing changed on it; its"
    " marker still names this fleet: list it again and {release} gives it up."
)
HANDED_WHOLE: Final = "No machine is left on the hand-over's list: the VMs' take goes on."
LISTED_WHOLE: Final = "No machine is left on the hand-over's list."
REPROVING: Final = (
    "The adopted machines {names} are on this computer's record's hand-over list, as the rebuilt controller holds none"
    " of their host keys: {reviewed} ends the review and goes on to prove each again from here; one not reached stays"
    " on the list, and {control} run again goes on from it."
)
REPROVING_ONE: Final = (
    "The adopted machine {names} is on this computer's record's hand-over list, as the rebuilt controller holds none"
    " of its host keys: {reviewed} ends the review and goes on to prove it again from here; if it is not reached, it"
    " stays on the list, and {control} run again goes on from it."
)
THEIRS: Final = (
    "The adopted machines {names} are on the export's machines.yml but not on this computer's (adopted at another"
    " computer of the fleet, or taken out here since the export), so the rebuilt controller does not reach them until"
    " each is proved again from here: they are on this computer's record's hand-over list, and this computer's"
    " machines.yml is not sent while it lists them not, so the controller's copy keeps them. Copy each one's entry from"
    " machines.yml in the fleet's folder at the computer that adopted it into this computer's: from then on each is"
    " this computer's, taken off the list once taken out again; {reviewed} then goes on to prove each whose host key"
    " this computer holds, and names each it holds none of, whose key {deploy} at a terminal files before {control}"
    " run again proves it."
)
THEIRS_ONE: Final = (
    "The adopted machine {names} is on the export's machines.yml but not on this computer's (adopted at another"
    " computer of the fleet, or taken out here since the export), so the rebuilt controller does not reach it until it"
    " is proved again from here: it is on this computer's record's hand-over list, and this computer's machines.yml is"
    " not sent while it lists it not, so the controller's copy keeps it. Copy its entry from machines.yml in the"
    " fleet's folder at the computer that adopted it into this computer's: from then on it is this computer's, taken"
    " off the list once taken out again; {reviewed} then goes on to prove it where this computer holds its host key,"
    " else names it, and {deploy} at a terminal files its key before {control} run again proves it."
)
REVIEWED_PROVES: Final = "That run then goes on to prove the adopted machines {names} again from here."
REVIEWED_PROVES_ONE: Final = "That run then goes on to prove the adopted machine {names} again from here."
KEY_GONE: Final = "The control VM refuses the bootstrap key, which the hand-over removed in an earlier run."
RULE_GONE: Final = (
    "The control VM's sudo refuses the bootstrap account, whose rule the hand-over removed in an earlier run: the"
    " updater's next start removes its key and expires it."
)
UNMARKED: Final = (
    "error: the login of the host {host}'s administrator was left, and the last step names the controller in each"
    " host's pool mark as its administrator: what was made stays, and control run again goes on"
)
LACKING_MARK: Final = (
    "error: the administrator {who} lacks {privileges} on the host {host}'s /, which control's calls there ask"
    " ({calls}): what was made stays, and control run again as an administrator who holds them goes on"
)
MARK_LOST: Final = "error: {why}: what was made stays, and control run again goes on"
LOGIN_LOST: Final = (
    "error: the host {host}'s administrator could not sign in ({why}): the control VM {name} is made and stays, and"
    " control run again signs in again and finishes the hand-over"
)
# §16.11
HOSTS_CHANGED: Final = (
    "error: the fleet's hosts are not those the plan named, whose tokens the key holder was given ({kept}): {changed};"
    " the hand-over finishes over the hosts it began with, so take each host added out of the fleet and give each host"
    " changed the API and certificate it had, then run control again, and add or change a host once the controller has"
    " the fleet: what was made stays, and nothing was marked or sent"
)
# §16.11
HOST_ADDED: Final = "added"
HOST_MOVED: Final = "changed (its API or certificate is not the one the plan named)"
HOST_GONE: Final = "gone"
# §16.11
LEFT_BEHIND: Final = (
    "The hosts {hosts}, which an earlier plan named, are out of the fleet now: the hand-over goes on without them,"
    " their pools' marks left as they are and their two tokens left in the key holder."
)
# §16.11
UNANSWERED: Final = (
    "The host {host} does not answer ({why}). The rebuild can go on without it: nothing is made or named there, its"
    " pool's mark and its tokens stay as they are, and an old control VM there is neither checked nor changed."
)
LEAVE: Final = "Type the host's name to leave it behind, or press Enter to stop:"
KEPT_BACK: Final = (
    "error: the host {host} does not answer ({why}), and it was not left behind: nothing was made; run control"
    " --rebuild again once it answers, or type its name to leave it behind"
)
BEHIND: Final = (
    "The hosts {hosts} are left behind, as you typed: nothing is made or named there, their pools' marks and tokens"
    " stay as they are; once the controller answers, take each out of the fleet there."
)
REBUILD_MOVED: Final = (
    "error: the hosts {hosts} are not the Proxmox the old controller was handed under their names (their API or"
    " certificate changed): give each the API and certificate it had, then run control --rebuild again, so nothing"
    " was made"
)
REBUILD_ADDED: Final = (
    "The hosts {hosts}, added since the old controller was handed the fleet, are handed to the rebuilt one too: each"
    " one's token is given from the vault, and its pool's mark names the controller."
)
# §16.11
EXPORT_STALE: Final = (
    "The fleet's export an earlier run of control wrote at {earlier} is of other hosts than the fleet's now"
    " ({changed}), so it is written again."
)
# §16.11
OTHER_HOSTS: Final = (
    "  the fleet's other hosts, {hosts}, handed over with it: each one's administrator signed in to now and again at"
    " the last step, its read-only token for the status reads made, its two tokens given to the key holder, and its"
    " pool's mark naming the controller at the last step, after this host's and before the fleet's record"
)
SIGNING_IN: Final = "Signing in to the host {host} as its administrator, which the hand-over of its pool and VMs asks."
# §16.11
RUN_OUT: Final = "Proxmox no longer takes its ticket, which lasts two hours"
EXPIRED: Final = (
    "The host {host}'s administrator's login from this run's start has run out ({why}): signing in again, as the last"
    " step names the controller in the pool's mark."
)
UNLEARNT: Final = (
    "error: the pool {pool}'s mark on the host {host} names the controller {controller}, where this computer's record"
    " of the fleet ({file}) names none: this computer never learnt of it, and control here would begin a second one."
    " Bring the record up first: copy the fleet's folder from a computer that has it, or run {init} here, which copies"
    " the pool's mark into it; nothing was asked or made"
)
MARK_REFUSED: Final = (
    "error: the pool {pool}'s mark on the host {host} cannot name the controller {controller} ({why}): what was made"
    " stays, and control run again goes on"
)
WAIT_STEP: Final = 200
PASSKEY_WAITS: Final = 3
SECOND_WAITS: Final = 8
LINKED: Final = (
    "Open this link in this computer's browser, check that its page shows the code {code}, and enrol your passkey"
    " there; the link, shown only here, holds for 10 minutes:\n\n    {link}\n"
)
LINK_ASKED: Final = "Is your passkey enrolled there? (yes/no)"
FORWARD: Final = 8443
COMPUTER: Final = "<this-computer>"
HEADLESS: Final = (
    "This computer has no browser, and the page admits its device {device} only from its own tailnet node. From your"
    " own computer, forward the page's port to its loopback through this computer, {computer} by its own name (the"
    " name you reach it by over SSH in its place where that differs), and keep it open:\n\n    ssh -N -o"
    " ExitOnForwardFailure=yes -L 127.0.0.1:{port}:{page}:443 {computer}\n\nthen open the link below in a Chrome of"
    " its own that takes {page} to that forward (elsewhere than a Mac, google-chrome or chromium with the same two"
    " options):\n\n    open -na"
    " 'Google Chrome' --args --user-data-dir=\"$HOME/.chrome-{device}-{controller}-page\" {rules}\n\nQuit any Chrome"
    " already open on that folder first: open hands the link to it, with its own options, not these.\n\nThe passkey"
    " made there is your own computer's, enrolled as {device}: its keychain, a security key or that Chrome's own"
    " folder holds it, so keep the folder. The page as {device} later, the phone's adding among it, takes this road"
    " again.\n"
)
UNSHOWN: Final = (
    "error: {what} was not shown, as {why}: what was made stays, and control run again with its output at the"
    " terminal goes on"
)
SECOND: Final = (
    "Now add your phone as the second approver: on the controller's page in this computer's browser, add a phone,"
    " approve it with this computer's passkey, and open the link it gives (its QR code) on the phone; control waits"
    " for its passkey."
)
UNPASSKEYED: Final = (
    "error: no passkey of {device} was enrolled while control waited: what was made stays, and control run again"
    " makes a new link"
)
UNLINKED: Final = "error: the passkey was not enrolled: what was made stays, and control run again makes a new link"
UNAPPROVED: Final = (
    "error: no second approver was enrolled while control waited: what was made stays, and control run again goes on"
    " from here"
)
RECOVERY_SHOWN: Final = (
    "Your recovery key, shown this once and kept nowhere: write it down and keep it apart from this computer. With it,"
    " a save of a VM's Claude Code sessions opens without this computer.\n\n    {key}\n"
)
RECOVERY_ASKED: Final = "Is the recovery key written down? (yes/no)"
UNRECOVERED: Final = (
    "error: the recovery key was not written down, so it was not kept: what was made stays, and control run again"
    " shows a new one"
)
UNKEPT: Final = (
    "error: the controller did not keep the recovery key ({said}): what was made stays, and control run again shows"
    " a new one"
)
UNCLIENTED: Final = (
    "error: {folder} is no whole client's folder ({why}): what was made stays, and control run again goes on"
)
SSH: Final = "ssh"
PORT: Final = 22
HERE_TAILSCALE: Final = ("tailscale",)
NODE_MOST: Final = 30.0
SUDO: Final = ("sudo", "-n", "/usr/bin/python3", "-I", "-S", "-c")
RELEASE_FILE: Final = "release.json"
SIGNERS: Final = names.SIGNERS_NAME
SENT: Final = ("control/names.py", "control/updater/updater.py")
BRIDGE: Final = "agents0"
UNJOINED: Final = "{name}.invalid"
UNNAMED: Final = (
    "error: the control VM's tailnet answer named no full name for it, which its page and passkeys answer at: turn"
    " MagicDNS on in the tailnet's DNS settings; what was made stays, and control run again goes on"
)
INSTALL_MOST: Final = 3600.0
CONNECT: Final = 10
UNRELEASED: Final = (
    "error: {folder} is no installed release (its record and signers file): control installs on the control VM"
    " the release this program runs, so install one first with {install}; nothing was made"
)
INSTALL_REFUSED: Final = "error: the control VM's updater did not install the release: {said} What was made stays"
INSTALL_BUSY: Final = (
    "error: the control VM's updater did not install the release: {said} What was made stays, and control run again"
    " goes on"
)
UNREACHED: Final = "error: {why}: what was made stays"
UNSETTLED: Final = "error: {why}: nothing was changed"
TEMPLATE_BUILT: Final = "{found} The template stage builds it first on {host}, as a deploy's builds it: {how}."
TEMPLATE_REBUILT: Final = (
    "{found} The template stage first removes it and builds it again at its ID, {template}, on {host}, as a deploy's"
    " rebuilds it: {how}."
)
BUILDING: Final = (
    "Building the base template {template} on {host} now, which takes minutes, the image fetched and imported among"
    " them: its steps are written to {log}."
)
UNLOGGED: Final = "this run's record"
STAGE_AGAIN: Final = "error: {why} Then run {line} again."
BUILT_OVER_SSH: Final = (
    "over root's SSH to {host}, the image fetched into its image folder, the image tool installed by apt where"
    " proxmox_template_manage_libguestfs is on and it is not there, then qm create in the fleet's pool, the disk"
    " imported and qm template"
)
BUILT_BY_API: Final = (
    "through the API with the fleet's token, the image and its seed put on {storage}, the build VM made in the fleet's"
    " pool from them and made the template"
)
UNCLONED: Final = (
    "error: {folder} is a release of {repository}, which the control VM cannot clone with no key of its own: control"
    " installs there the release this program runs, so install it from the repository's https:// address with"
    " {install}; nothing was made"
)
INSTALL_LOST: Final = (
    "error: the control VM's install of the release did not answer ({why}): what was made stays, and control run again"
    " goes on"
)
HANDOVER: Final = ("sudo", "-n", f"{names.CURRENT}/.venv/bin/python", "-I", "-m", "claude_vm.control.handover")
HANDOVER_MOST: Final = 300.0
HANDOVER_LOST: Final = (
    "error: the control VM's hand-over did not answer ({why}): what was made stays, and control run again goes on"
)
UNTAILED: Final = (
    "error: this computer did not reach the control VM over the tailnet at {at} ({why}): it must be on the tailnet as"
    " you, and the tailnet's policy must let it reach the control VM's port 22; what was made stays, and control run"
    " again goes on"
)
HANDOVER_REFUSED: Final = "error: the control VM's hand-over stopped: {said} What was made stays"
OVERSIZED: Final = (
    "error: the control VM's hand-over stopped: its {step} step's request is {size} bytes, past the {most} the step"
    " reads{hosts}, so it was not sent. What was made stays"
)
AUDIT_TAKEN: Final = (
    "error: the host {host}'s token is {token}, the name control gives the status reads' read-only token, which"
    " it deletes and makes again: give the fleet's token another ID (init's --token-id), and run control again;"
    " nothing was made"
)
UNTOKENED: Final = (
    "error: control hands the host {host}'s token to the control VM, and the vault holds none for it: {vault} puts it;"
    " nothing was made"
)
PASSPHRASE: Final = "The store's passphrase on the control VM, asked after a restart where no machine slot opens it:"
AGAIN: Final = "The passphrase again:"
UNMATCHED: Final = "error: the two passphrases differ: nothing was sent, and control run again asks them again"
UNTYPED: Final = (
    "error: the store's passphrase is one line of text, at most 1024 characters: nothing was sent, and control run"
    " again asks it again"
)
# §16.11
EXPORTING: Final = (
    "control first writes the fleet's export to {target}, before anything of the fleet or Proxmox changes, sealed"
    " with a passphrase asked next: keep it apart from this computer, as it rebuilds the fleet should the hand-over"
    " stop"
)
EXPORTING_ALONE: Final = (
    "control first writes the fleet's export to {target}, before anything of the fleet changes, sealed with a"
    " passphrase asked next, which the controller imports: keep it apart from this computer"
)
EXPORT_KEPT: Final = (
    "The fleet's export an earlier run of control wrote is at {target}: keep it apart from this computer, as it"
    " rebuilds the fleet should the hand-over stop."
)
EXPORTED: Final = (
    "Wrote the fleet's export {target}, sealed with your passphrase: keep it apart from this computer, as it rebuilds"
    " the fleet should the hand-over stop."
)
EXPORT_ASK: Final = "The passphrase the fleet's export is sealed with:"
EXPORT_AGAIN: Final = "The export's passphrase again:"
EXPORT_UNMATCHED: Final = (
    "error: the export's two passphrases differ: nothing was made, and control run again asks them again"
)
EXPORT_UNTYPED: Final = (
    "error: the export's passphrase is one line of text, at most 1024 characters: nothing was made, and control run"
    " again asks it again"
)
EXPORT_REFUSED: Final = (
    "error: {why}: the fleet's export is not written, so nothing of the fleet or Proxmox was changed, and control run"
    " again writes it"
)
UNEXPORTED: Final = "error: {why}; control's --export <file> names another place: nothing was made"
HTTPS_ASKED: Final = (
    "Tailscale Serve gives the control VM's page an HTTPS address on your tailnet alone: turn HTTPS on in your"
    " tailnet's admin console first (DNS, HTTPS Certificates). Its certificate puts {name}'s full name and your"
    " tailnet's in public Certificate Transparency logs. Serve the page? (yes/no)"
)
UNSERVED: Final = (
    "error: the page, and with it every passkey and approver, needs HTTPS: nothing more was done, and control run"
    " again asks again"
)
# test: tests/unit/test_control_bootstrap.py::test_a_pin_refused_names_one_line_whose_removal_keeps_the_folder
UNPIN: Final = "ssh-keygen -R {ip} -f {file}"
PIN_DIFFERS: Final = (
    "error: the control VM's host key, {fingerprint}, is not the one {file} pins for {ip}: nothing was changed. Where"
    " the control VM at {ip} was made again outside control, remove that address's line alone ({unpin}), and run"
    " control again: the file's other lines are how this computer reaches the controller"
)
TAILNET_KEY: Final = (
    "A Tailscale auth key for the control VM, single-use, tagged and pre-authorised (pasted; never kept or shown):"
)
UNKEYED: Final = (
    "error: no Tailscale auth key (tskey-auth-...) was given: nothing was sent, and control run again asks it again"
)
# §16.11
ASKS: Final = 3
REASKED: Final = "{refused}: asked again, {left} more {times} at most."
REKEYED: Final = (
    "{refused}: a key typed there (an arrow, Esc, Tab or the like) is no character of it, and takes no try away: asked"
    " again."
)
SHAPED: Final = "What was refused, never shown: {shape}."
KEY_REFUSED: Final = "That is no Tailscale auth key (tskey-auth-...)"
PASSPHRASE_REFUSED: Final = "That is no passphrase of one line of text, at most 1024 characters"
PREFIXES: Final = ("tskey-auth-", "tskey-client-", "tskey-api-")
SAID_MOST: Final = 8
STUB: Final = (
    "import json, os, shutil, subprocess, sys, tempfile\n"
    "given = json.loads(sys.stdin.buffer.read())\n"
    "folder = tempfile.mkdtemp(prefix='control-first-')\n"
    "try:\n"
    "    for name, text in given['files'].items():\n"
    "        path = os.path.join(folder, name)\n"
    "        os.makedirs(os.path.dirname(path), exist_ok=True)\n"
    "        with open(path, 'w', encoding='utf-8') as file:\n"
    "            file.write(text)\n"
    "    asked = [sys.executable, '-I', '-S', os.path.join(folder, 'control', 'updater', 'updater.py'), 'first']\n"
    "    request = json.dumps(given['request']).encode()\n"
    "    sys.stdout.buffer.write(subprocess.run(asked, input=request, stdout=subprocess.PIPE, check=False).stdout)\n"
    "finally:\n"
    "    shutil.rmtree(folder, ignore_errors=True)\n"
)


@dataclass(frozen=True)
class Size:
    """A VM's size: its cores, its memory in MiB, and its boot disk in GiB."""

    cores: int
    memory: int
    disk: int


# §16.11
SIZE: Final = Size(2, 4096, 16)


class Refused(Exception):
    """The bootstrap stops, in one sentence; what it made before stays, and a run again goes on from it."""


class Differs(Refused):
    """Refused where the record keeps another plan than the run's: the record kept, which --replan drops."""

    def __init__(self, sentence: str, kept: Mapping[str, Any]) -> None:
        super().__init__(sentence)
        self.kept = kept


class Unanswered(Refused):
    """Refused where the ssh ended with no answer line: ssh's own words, never the controller's (review 602's L3)."""


@dataclass(frozen=True)
class Plan:
    """What control makes: on host's node, from the base template, the VM name outside pool, its boot disk disk, at
    address (an interface's, with its prefix) behind gateway, asking nameserver, with a TPM's state volume on storage
    where tpm; its sshd at port (control --on's machine's, as the person's ssh resolves it: card L20g)."""

    host: str
    node: str
    template: int
    pool: str
    storage: str
    disk: str
    name: str
    address: str
    gateway: str
    nameserver: str
    tpm: bool
    port: int = PORT

    @property
    def ip(self) -> str:
        return str(ipaddress.ip_interface(self.address).ip)

    @property
    def kept(self) -> dict[str, object]:
        """What the record keeps of the plan, beside its VMID."""
        fields = ("host", "node", "name", "address", "gateway", "nameserver", "tpm", *(("port",) * (self.port != PORT)))
        return {field: getattr(self, field) for field in fields}


def given(values: Mapping[str, object]) -> tuple[str, str, str, str, bool]:
    """control's address, gateway, name server, name and whether a TPM, held to their forms (IPv4, and a name Proxmox
    takes); Refused, naming what is missing or wrong, otherwise."""
    from ..pve.client import VM_NAME

    address, gateway = str(values.get("address") or ""), str(values.get("gateway") or "")
    missing = [f"--{field}" for field, value in (("address", address), ("gateway", gateway)) if not value]
    if missing:
        raise Refused(UNSAID.format(flags=" and ".join(missing)))
    try:
        interface = ipaddress.IPv4Interface(address)
        if "/" not in address or interface.network.prefixlen in (0, interface.max_prefixlen):
            raise ValueError
    except ValueError:
        raise Refused(
            f"error: --address {address} is no IPv4 address with its prefix's length, as 192.0.2.20/24"
        ) from None
    nameserver = str(values.get("nameserver") or gateway)
    for flag, value in (("--gateway", gateway), ("--nameserver", nameserver)):
        try:
            if ipaddress.IPv4Address(value) not in interface.network and flag == "--gateway":
                raise Refused(f"error: --gateway {value} is outside {interface.network}: nothing was made")
        except ValueError:
            raise Refused(f"error: {flag} {value} is no IPv4 address: nothing was made") from None
    name = str(values.get("name") or NAME)
    if not VM_NAME.fullmatch(name):
        raise Refused(
            f"error: --name {name} is no name Proxmox gives a VM: letters, digits, dots and dashes, a letter or a digit"
            " at each end, 63 at most; nothing was made"
        )
    return address, gateway, nameserver, name, values.get("no_tpm") is not True


def lines(
    plan: Plan,
    vmid: int | None,
    built: str = "",
    vms: Sequence[str] = (),
    hosts: Sequence[str] = (),
    adopted: Sequence[str] = (),
    behind: str = "",
    rebuilding: bool = False,
) -> list[str]:
    """The plan as the yes is asked of it: built first, where the base template is built first, vmid None where it is
    asked once the template is built, the fleet's other hosts (OTHER_HOSTS) and its VMs vms on every host handed over at
    the last step (HANDING_VMS), the hosts left behind (behind), then what it says plainly (on.said_plainly), of the
    adopted machines and a rebuild too."""
    from . import on

    tpm = (
        f"  a virtual TPM's state volume on {plan.storage}, which the store's machine slot is sealed to beside its"
        " disk's host secret: Proxmox takes no backup=0 there, so every backup holds that state, from which the slot"
        " does not open without the disk"
        if plan.tpm
        else "  no virtual TPM: the store opens by its passphrase alone, asked after every restart"
    )
    at = f"VMID {vmid}" if vmid is not None else "at the VMID Proxmox gives as free once the template is built"
    return [
        *([built] if built else []),
        f"control makes the control VM {plan.name}, {at}, on {plan.node}, as the administrator:",
        f"  a full clone of the base template {plan.template}, in no pool, never one of {plan.pool}'s machines",
        f"  {SIZE.cores} cores and {SIZE.memory // 1024} GiB of memory at least, its disk {plan.disk} grown to"
        f" {SIZE.disk} GiB",
        f"  its static address {plan.address}, its gateway {plan.gateway} and its name server {plan.nameserver}",
        "  its disks left out of every backup, started at boot, and protected from removal",
        tpm,
        f"  the account {names.BOOTSTRAP} with a key made here, which the hand-over removes",
        "  started, and once its first boot has finished, its host key read through its guest agent and pinned here",
        *handing_lines(OTHER_HOSTS.format(hosts=", ".join(hosts)) if hosts else "", vms, behind),
        *on.said_plainly(adopted, rebuilding),
    ]


def bootstrap_key(folder: Path) -> str:
    """The bootstrap key's public line, the key made in folder where none is: an ed25519 key, its private half 0600."""
    private, public = folder / KEY, folder / f"{KEY}.pub"
    if not (private.is_file() and public.is_file()):
        private.unlink(missing_ok=True)
        public.unlink(missing_ok=True)
        _made(private, public)
    said = public.read_text(encoding="utf-8").strip()
    if len(said.split()) < 2 or "\n" in said:
        raise Refused(f"error: {public} holds no one public key: remove it and its private half, and run control again")
    return said


def held_key(folder: Path) -> None:
    """Refused, saying UNHELD, unless folder's bootstrap key is an ed25519 private key whose public half is the line
    its .pub holds: what the last step sent again rests on (review 601's M1)."""
    from cryptography.exceptions import UnsupportedAlgorithm
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519

    private, public = folder / KEY, folder / f"{KEY}.pub"
    try:
        key = serialization.load_ssh_private_key(private.read_bytes(), None)
        words = public.read_text(encoding="utf-8").split()
    except (OSError, ValueError, TypeError, UnsupportedAlgorithm):
        raise Refused(UNHELD.format(key=private)) from None
    if not isinstance(key, ed25519.Ed25519PrivateKey):
        raise Refused(UNHELD.format(key=private))
    said = key.public_key().public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH)
    if words[:2] != said.decode("ascii").split():
        raise Refused(UNHELD.format(key=private))


def forget_key(folder: Path) -> None:
    """Both halves of folder's bootstrap key removed, once the fleet's record names the controller (review 601's M2)."""
    (folder / KEY).unlink(missing_ok=True)
    (folder / f"{KEY}.pub").unlink(missing_ok=True)


def _made(private: Path, public: Path) -> None:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519

    from .. import store as atomic

    key = ed25519.Ed25519PrivateKey.generate()
    kept = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH, serialization.NoEncryption()
    )
    said = key.public_key().public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH)
    atomic.replace(private, kept.decode("ascii"), 0o600)
    atomic.replace(public, f"{said.decode('ascii')} {names.BOOTSTRAP}\n", 0o600)


def recorded(folder: Path) -> dict[str, Any] | None:
    """The bootstrap's record in folder: the VMID, plan (Plan.kept) and mark and, once written, the export's place and
    the vault and hosts it was of, the fleet key's line, the VMs handed and those settled (client/taken.py), the
    import's digests, whether an export was sealed to the vault key (KEYED, fleet/export.py's keyed), and the hosts the
    yes named with those a rebuild left behind (§16.11); None where there is none, or a record of what _record carries
    alone (_carried: KEYED, a rebuild's digest and old control VM). Refused where it is no record of control's."""
    try:
        said = json.loads((folder / RECORD).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        said = None
    if _carried(said):
        return None
    if not (
        isinstance(said, dict)
        and said.get("format") == FORMAT
        and isinstance(said.get("vmid"), int)
        and isinstance(said.get("tpm"), bool)
        and type(said.get("port", PORT)) is int
        and isinstance(said.get("mark"), str)
        and said["mark"].isalnum()
        and isinstance(said.get("export", ""), str)
        and isinstance(said.get("rebuild", ""), str)
        and isinstance(said.get("handing", False), bool)
        and isinstance(said.get("storing", False), bool)
        and _replaced(said.get("old", {"vmid": 0, "mark": "0", "host": ""}))
        and isinstance(said.get("fleet_key", ""), str)
        and isinstance(said.get(PROBE_LINE, ""), str)
        and isinstance(said.get("handed", []), list)
        and all(isinstance(each, str) for each in said.get("handed", []))
        and isinstance(said.get(HANDED_NAMES, {}), dict)
        and isinstance(said.get(THEIRS_KEPT, []), list)
        and all(isinstance(each, str) for each in said.get(THEIRS_KEPT, []))
        and all(isinstance(each, str) for each in said.get(HANDED_NAMES, {}).values())
        and all(isinstance(said.get(field, ""), str) for field in (*IMPORTED_FIELDS, "export_vault", "export_machines"))
        and isinstance(said.get(KEYED, False), bool)
        and _tailnet_of(said.get(TAILNET, {}))
        and all(isinstance(said.get(field, []), list) for field in ("taken", "gone", "unaccounted", "export_hosts"))
        and all(isinstance(each, str) for field in ("taken", "gone", "unaccounted") for each in said.get(field, []))
        and all(_kept_host(each) for each in said.get("export_hosts", []))
        and isinstance(said.get("hosts", []), list)
        and all(_kept_host(each) for each in said.get("hosts", []))
        and isinstance(said.get("behind", []), list)
        and all(isinstance(each, str) for each in said.get("behind", []))
        and all(
            isinstance(said.get(field), str) for field in ("host", "node", "name", "address", "gateway", "nameserver")
        )
    ):
        raise Refused(f"error: {folder / RECORD} is no record of control's: remove it only once no VM is at its VMID")
    return said


def _tailnet_of(kept: object) -> bool:
    """Whether kept is a record's TAILNET: none, or the node's ID and name, each a string."""
    if kept == {}:
        return True
    return isinstance(kept, dict) and kept.keys() == {"node", "name"} and all(isinstance(v, str) for v in kept.values())


def _carried(said: object) -> bool:
    """Whether said is a record of what _record carries alone, as _given_up leaves it (card L64)."""
    return (
        isinstance(said, dict)
        and bool(said)
        and said.keys() <= {KEYED, "rebuild", "old"}
        and said.get(KEYED, True) is True
        and isinstance(said.get("rebuild", ""), str)
        and ("old" not in said or _replaced(said["old"]))
    )


def _replaced(old: object) -> bool:
    return (
        isinstance(old, dict)
        and old.keys() - {"hosts"} == {"vmid", "mark", "host"}
        and isinstance(old.get("hosts", {}), dict)
        and all(isinstance(name, str) and isinstance(at, str) for name, at in old.get("hosts", {}).items())
        and type(old["vmid"]) is int
        and isinstance(old["mark"], str)
        and old["mark"].isalnum()
        and isinstance(old["host"], str)
    )


def _record(
    folder: Path,
    plan: Plan,
    vmid: int,
    export: Path | None = None,
    rebuild: str = "",
    old: Mapping[str, object] | None = None,
) -> dict[str, Any]:
    """The record of plan at vmid written, with a mark of its own made for its clone's notes and the place of the
    export this run wrote, where it wrote one, or the digest of the export it rebuilds from with the old control VM's
    VMID and mark (card L24b) and the take the replaced record kept (_take_kept): the record."""
    import secrets

    from .. import store as atomic

    said = {"format": FORMAT, **plan.kept, "vmid": vmid, "mark": secrets.token_hex(8)}
    if rebuild:
        said |= _take_kept(folder)
    replaced = _replaced_record(folder)
    if replaced.get(KEYED) is True:
        said[KEYED] = True
    if export is not None:
        said["export"] = os.fspath(export)
    if not rebuild and old is None:
        rebuild, old = replaced.get("rebuild", ""), replaced.get("old")
    if rebuild:
        said["rebuild"] = rebuild
    if old is not None:
        said["old"] = dict(old)
    atomic.replace(folder / RECORD, json.dumps(said, indent=2) + "\n", 0o600)
    return said


def _rebuilt(folder: Path) -> None:
    """folder's record of a rebuild that finished: its export's digest, its mark of the last step sent and the old
    control VM dropped, so that a later rebuild is asked of the controller again (card L24b)."""
    from .. import store as atomic

    said = recorded(folder)
    if said is not None:
        kept = {field: value for field, value in said.items() if field not in ("rebuild", "handing", "old", "behind")}
        atomic.replace(folder / RECORD, json.dumps(kept, indent=2) + "\n", 0o600)


def _last_sent(folder: Path) -> None:
    """folder's record marked as a rebuild's whose last step is being sent (handing), which a run again sends alone
    (card L24b)."""
    from .. import store as atomic

    said = recorded(folder)
    if said is not None and said.get("handing") is not True:
        atomic.replace(folder / RECORD, json.dumps({**said, "handing": True}, indent=2) + "\n", 0o600)


def _kept_host(each: object) -> bool:
    return isinstance(each, dict) and set(each) == {"name", "at"} and all(isinstance(v, str) for v in each.values())


def _host_at(place: _Place) -> str:
    """Which Proxmox place is, as the hosts kept hold it: the SHA-256 fingerprint its folder records for its
    certificate, or its API's URL where it records none."""
    return place.fields.fingerprint or place.url


def _hosts_of(every: Sequence[_Place]) -> dict[str, str]:
    return {each.host: _host_at(each) for each in every}


def _hosts_kept(said: Mapping[str, Any] | None) -> dict[str, str]:
    """The hosts the yes named, as the record said keeps them (_hosts_given); none where it keeps none."""
    return {each["name"]: each["at"] for each in (said or {}).get("hosts", [])}


def _hosts_given(folder: Path, hosts: Mapping[str, str], behind: Sequence[str] = ()) -> dict[str, Any]:
    """The fleet's hosts hosts (_hosts_of), those the yes named and whose tokens the store step gives, kept in folder's
    record, so that the last step finishes over them alone (HOSTS_CHANGED, _hosts_changed), with those a rebuild left
    behind (BEHIND, card L24d), which a run again leaves too: the record."""
    from .. import store as atomic

    said = recorded(folder) or {}
    given = [{"name": name, "at": at} for name, at in hosts.items()]
    if said.get("hosts") != given or said.get("behind", []) != list(behind):
        said = {**{key: value for key, value in said.items() if key != "behind"}, "hosts": given}
        said |= {"behind": list(behind)} if behind else {}
        atomic.replace(folder / RECORD, json.dumps(said, indent=2) + "\n", 0o600)
    return said


def _hosts_changed(kept: Mapping[str, str], now: Mapping[str, str]) -> dict[str, str]:
    """How the fleet's hosts now differ from those kept, by name: each added (HOST_ADDED), each under a kept name at
    another Proxmox (HOST_MOVED), then each gone (HOST_GONE); empty where they are the same."""
    changed = {name: HOST_ADDED if name not in kept else HOST_MOVED for name in now if kept.get(name) != now[name]}
    return {**changed, **{name: HOST_GONE for name in kept if name not in now}}


def _added(changed: Mapping[str, str], out: Collection[str] = ()) -> list[str]:
    """The hosts changed gives as added (HOST_ADDED) but those of out: a function of its own, its loop out of control's
    try (§16.8)."""
    return [name for name, how in changed.items() if how == HOST_ADDED and name not in out]


def _but(hosts: Sequence[str], out: Collection[str]) -> list[str]:
    """hosts but those of out, in their order: a function of its own, its loop out of control's try (§16.8)."""
    return [name for name in hosts if name not in out]


def _signed_but(
    others: Sequence[_Place], admins: Sequence[Administrator], out: Collection[str]
) -> tuple[tuple[_Place, ...], list[Administrator]]:
    """others and their administrators admins, each pair whose host out names left out (review 714's M1): a function of
    its own, its loop out of control's try (§16.8)."""
    kept = [(each, admin) for each, admin in zip(others, admins, strict=True) if each.host not in out]
    return tuple(each for each, _ in kept), [admin for _, admin in kept]


def _left_behind(changed: Mapping[str, str]) -> str:
    """LEFT_BEHIND naming each host changed gives as gone; "" where it gives none."""
    gone = [name for name, how in changed.items() if how == HOST_GONE]
    return LEFT_BEHIND.format(hosts=", ".join(gone)) if gone else ""


def _changes_said(changed: Mapping[str, str], but: str = "") -> str:
    """Each host changed gives, named with how it changed, but those changed as but."""
    return ", ".join(f"{name} {how}" for name, how in changed.items() if how != but)


def _storing(folder: Path) -> None:
    """folder's record marked as one whose store step is sent (storing): the control VM is given the fleet's secrets,
    and is never removed by --replan from then on (card L54; MADE_FROM)."""
    from .. import store as atomic

    said = recorded(folder)
    if said is not None and said.get("storing") is not True:
        atomic.replace(folder / RECORD, json.dumps({**said, "storing": True}, indent=2) + "\n", 0o600)


def _tailnet_kept(folder: Path, answer: Mapping[str, Any]) -> None:
    """The control VM's node on the tailnet, its stable ID and its name as the tailnet step answered them, kept in
    folder's record (TAILNET), for the retire to delete its device by that ID (card L63); none where it names none."""
    from .. import store as atomic
    from .service.page.guard import STABLE_ID

    node, name = answer.get("node"), answer.get("name")
    if not (isinstance(node, str) and STABLE_ID.fullmatch(node) and isinstance(name, str) and name):
        return
    said = recorded(folder)
    kept = {"node": node, "name": name}
    if said is not None and said.get(TAILNET) != kept:
        atomic.replace(folder / RECORD, json.dumps({**said, TAILNET: kept}, indent=2) + "\n", 0o600)


def _keyed(folder: Path, public: object) -> str:
    """The fleet key's public line the store step answered (public's FLEET_KEY), "<type> <base64>", kept in folder's
    record for a run again with the probe key's where it gives one (PROBE_LINE, card L84): the line. Refused where
    public names none."""
    from .. import store as atomic
    from ..guest import keys
    from .keys import store as store_names

    given = public.get(store_names.FLEET_KEY) if isinstance(public, Mapping) else None
    found = keys.parsed(given) if isinstance(given, str) and "\n" not in given.strip() else None
    if found is None:
        raise Refused(UNFLEETED)
    public_line = f"{found.type} {found.data}"
    given = public.get(store_names.PROBE_KEY) if isinstance(public, Mapping) else None
    probe = keys.parsed(given) if isinstance(given, str) and "\n" not in given.strip() else None
    kept = {"fleet_key": public_line, **({PROBE_LINE: f"{probe.type} {probe.data}"} if probe is not None else {})}
    said = recorded(folder)
    if said is not None and any(said.get(name) != value for name, value in kept.items()):
        atomic.replace(folder / RECORD, json.dumps({**said, **kept}, indent=2) + "\n", 0o600)
    return public_line


def probe_line(said: Mapping[str, Any] | None) -> str:
    """The probe key's public line folder's record keeps (_keyed), "" where it keeps none."""
    probe = (said or {}).get(PROBE_LINE, "")
    return probe if isinstance(probe, str) else ""


def _marked(
    where: Any, controller: str, handed: bool, machines: Sequence[str] | None = None, key: str = "", reader: str = ""
) -> None:
    """The fleet's record at where, read again, written handing the fleet over to controller (card J15's field), its
    machines those given, else those it lists already (none once it names controller with none), and key kept as that
    controller's (J13a), with reader, its probe key's, where it keeps none (L84); or, where handed, naming it with the
    machines still listed (§16.11). Refused, what was made staying, where it cannot."""
    from ..fleet import record as records

    try:
        found = records.read(where)
        if found is None:
            raise records.Refused(f"error: {records.path(where)} is not there")
        named = controller if handed else found.controller
        held = found.handing_over
        left = tuple(machines) if machines is not None else held.machines if held is not None else ()
        over = None if (handed or named == controller) and not left else records.HandingOver(controller, left)
        known = {each.controller for each in found.controllers}
        added = (records.Controller(controller, key, reader=reader),) if key and controller not in known else ()
        kept = tuple(
            replace(each, reader=reader) if reader and each.controller == controller and not each.reader else each
            for each in found.controllers
        )
        form = max(found.format, records.CONTROLLED)
        changed = replace(found, format=form, controller=named, handing_over=over)
        records.write(where, replace(changed, controllers=(*kept, *added)))
    except (records.Refused, ValueError) as refusal:
        raise Refused(f"{one_line(str(refusal), None).rstrip('.')}: what was made stays") from None


def _owed(where: Any) -> tuple[str, ...]:
    """The adopted machines machines.yml lists at where, which a rebuild's last step puts on the record's hand-over list
    to be proved again, no export carrying their host keys (card L99a). Refused where machines.yml cannot be read."""
    from ..fleet import machines as listed_machines

    try:
        return tuple(each.name for each in listed_machines.load(where, vms=()))
    except listed_machines.Refused as refusal:
        raise Refused(MARK_LOST.format(why=one_line(str(refusal), 300).removeprefix("error: "))) from None


def _reproving(owed: Sequence[str], theirs: Sequence[str]) -> str:
    """What a rebuild's last step says of the adopted machines owed (REPROVING) and of those only the export lists
    (theirs: THEIRS, card L99a), one as one; "" where there are none."""
    reviewed, again = Line("control", {"word": "reviewed"}, host_flag=""), Line("control", {}, host_flag="")
    said = []
    for many, one, given in ((REPROVING, REPROVING_ONE, owed), (THEIRS, THEIRS_ONE, theirs)):
        if given:
            deploy = Line("deploy", {"names": list(given)}, host_flag="")
            filled = {"names": ", ".join(given), "reviewed": reviewed, "control": again, "deploy": deploy}
            said.append(printer.said(many if len(given) > 1 else one, filled))
    return " ".join(said)


def _reviewed_next(filled: Mapping[str, object], owed: Sequence[str], theirs: Sequence[str]) -> str:
    """A rebuild's next step of its review (rebuilt.REVIEWED), with the adopted machines the review's end goes on to
    prove (REVIEWED_PROVES, one as one) and those only the export lists (THEIRS), card L99a."""
    from . import rebuilt

    proving = REVIEWED_PROVES if len(owed) > 1 else REVIEWED_PROVES_ONE
    proves = printer.said(proving, {"names": ", ".join(owed)}) if owed else ""
    told = (printer.said(rebuilt.REVIEWED, filled), proves, _reproving((), theirs))
    return " ".join(part for part in told if part)


def _theirs(where: Any, folder: Mapping[str, bytes], ours: Sequence[str]) -> tuple[str, ...]:
    """The machines the machines.yml an export's folder carries lists that ours (this computer's) does not, compared as
    the record compares names (casefold): none where it carries none or it is not read (card L99a)."""
    from ..fleet import export
    from ..fleet import machines as listed_machines

    data = export.folder_machines(folder)
    if data is None:
        return ()
    try:
        listed = listed_machines.named(where, data.decode())
    except (listed_machines.Refused, UnicodeDecodeError):
        return ()
    held = {each.casefold() for each in ours}
    return tuple(name for name in listed if name.casefold() not in held)


def _theirs_kept(folder: Path, names: Sequence[str]) -> None:
    """names, the adopted machines only a rebuild's export lists (_theirs), kept in folder's record (THEIRS_KEPT, card
    L98), where there is one and it keeps others."""
    from .. import store as atomic

    said = recorded(folder)
    if said is not None and said.get(THEIRS_KEPT, []) != list(names):
        atomic.replace(folder / RECORD, json.dumps({**said, THEIRS_KEPT: list(names)}, indent=2) + "\n", 0o600)


def _waiting(home: paths.Home) -> tuple[str, ...]:
    """The machines only a rebuild's export listed (THEIRS_KEPT) still on the record's hand-over list, unproved, that
    this computer's machines.yml lists not; those proved since, and those it lists now (this computer's from then on,
    review 748's H1), taken off THEIRS_KEPT. All still on the list where machines.yml cannot be read; Refused where the
    record cannot."""
    from ..fleet import machines as listed_machines
    from ..fleet import record as records

    folder = state.folder(home)
    kept = tuple((recorded(folder) or {}).get(THEIRS_KEPT, []))
    if not kept:
        return ()
    try:
        found = records.read(home)
    except records.Refused as refusal:
        raise Refused(str(refusal)) from None
    over = found.handing_over if found is not None else None
    ours = over is not None and found is not None and over.controller == found.controller
    held = {each.casefold() for each in over.machines} if over is not None and ours else set()
    still = tuple(each for each in kept if each.casefold() in held)
    try:
        here = {each.name.casefold() for each in listed_machines.load(home, vms=())}
    except listed_machines.Refused:
        _theirs_kept(folder, still)
        return still
    waiting = tuple(each for each in still if each.casefold() not in here)
    _theirs_kept(folder, waiting)
    return waiting


def _kept_said(waiting: Sequence[str]) -> str:
    """What a send held for the machines only the export lists says (LISTED_KEPT, one as one; card L98)."""
    filled = {"names": ", ".join(waiting), "control": Line("control", {}, host_flag="")}
    return printer.said(LISTED_KEPT if len(waiting) > 1 else LISTED_KEPT_ONE, filled)


def _handed(folder: Path, where: Any, controller: str, name: str, identity: str) -> None:
    """name's VM handed over: its identity, where it has one, kept in folder's record (handed) with its name beside it
    (HANDED_NAMES, card L67), then name taken off the list of the fleet's record's hand-over to controller (_off)."""
    from .. import store as atomic

    said = recorded(folder)
    if identity and said is not None and identity not in said.get("handed", []):
        handed = [*said.get("handed", []), identity]
        named = {**said.get(HANDED_NAMES, {}), identity: name}
        written = {**said, "handed": handed, HANDED_NAMES: named}
        atomic.replace(folder / RECORD, json.dumps(written, indent=2) + "\n", 0o600)
    _off(where, controller, name)


def _imported(folder: Path, digest: object) -> None:
    """The export's digest the controller imported kept in folder's record (imported), with the vault's digest it was
    written of (imported_vault), which client/taken.py reads before it removes the vault."""
    from .. import store as atomic

    said = recorded(folder)
    if said is not None:
        written = {**said, "imported": digest, "imported_vault": said.get("export_vault", "")}
        written["imported_machines"] = said.get("export_machines", "")
        atomic.replace(folder / RECORD, json.dumps(written, indent=2) + "\n", 0o600)


def _relisted(home: paths.Home, controller: str, environ: Mapping[str, str], connect: Any = None) -> str:
    """The fleet's machines.yml sent to controller (machines.listed, this computer's session) where it is not the copy
    the controller took last (_taken; review 682's M1, card L44d), its digest then kept: LISTED_SENT, "" where nothing
    was sent, LISTED_KEPT where it lists not a machine only a rebuild's export did (_waiting, card L98). Refused
    (LISTED_UNSENT) where it was not, one that widens a machine said as waiting for its approval (LISTED_HELD), its
    request_id one ask's, kept in LISTING while that text waits (_ask; card L44c, review 703's H1)."""
    import hashlib

    from ..fleet import export, paths
    from . import layer
    from .client import transport
    from .client.control import APPROVAL, REQUIRED
    from .service import api, controls

    folder = state.folder(home)
    waiting = _waiting(home)
    taken = _taken(folder)
    if taken == _listed_digest(home):
        return ""
    try:
        found = export.listed(home)
        text = "" if found is None else found.decode()
    except ValueError as refusal:
        raise Refused(LISTED_UNSENT.format(why=one_line(str(refusal), 300).removeprefix("error: "))) from None
    digest = "" if found is None else hashlib.sha256(found).hexdigest()
    if taken == digest:
        return ""
    if waiting:
        return _kept_said(waiting)
    if len(text.encode()) > layer.EACH_MOST:
        raise Refused(LISTED_UNSENT.format(why=LISTED_LARGE.format(most=layer.EACH_MOST)))
    why = ""
    try:
        session = (connect or transport.connect)(state.read(folder, controller), paths.control_dir(environ))
    except (state.Unenrolled, transport.Skewed, transport.Lost) as unreached:
        why = str(unreached)
    else:
        asking = _ask(folder, digest)
        try:
            answer = session.call(controls.LISTED, {"text": text, "request_id": asking.get("request", "")})
        except transport.Answered as answered:
            approval = answered.facts.get(APPROVAL)
            held = answered.code == REQUIRED and isinstance(approval, str)
            names = ", ".join(_wider(home, str(asking.get("sent", "")), text))
            wider = LISTED_WIDER.format(names=names) if names else LISTED_WIDENS
            named = {
                "wider": wider,
                "approval": approval,
                "link": answered.facts.get("link") or "the controller's page",
            }
            reviewing = transport.told(answered) if answered.code == api.REVIEW else ""
            why = LISTED_HELD.format(**named) if held else reviewing
            why = why or ": ".join([answered.code, answered.message, *map(str, answered.facts.values())])
            _asked(folder, asking if held else {**asking, "request": ""})
        except transport.Lost as lost:
            session.end()
            why = str(lost)
        else:
            sent = {"digest": hashlib.sha256(text.encode()).hexdigest(), "listed": True}
            why = "" if answer == sent else LISTED_UNREAD
            _asked(folder, {"sent": text} if answer == sent else {**asking, "request": ""})
        finally:
            session.close()
    if why:
        raise Refused(LISTED_UNSENT.format(why=one_line(why, 600).removeprefix("error: ").rstrip(".")))
    _listed_taken(folder, digest)
    return LISTED_SENT


def _taken(folder: Path) -> str:
    """The digest of the machines.yml the controller took last from here: the bootstrap record's imported_machines,
    else LISTING's taken, a joined computer's (card L44d); "" where neither keeps one."""
    said = recorded(folder)
    if said is not None:
        return str(said.get("imported_machines", ""))
    try:
        found: object = json.loads((folder / LISTING).read_text())
    except (OSError, ValueError):
        return ""
    return str(found.get(LISTING_TAKEN, "")) if isinstance(found, dict) else ""


def _ask(folder: Path, digest: str) -> dict[str, str]:
    """LISTING's state for a send of the text of digest: the request kept while that text waits, else a new one,
    kept before the call so a lost answer is asked again under it; and the text the controller took last (sent)."""
    import secrets

    try:
        found: object = json.loads((folder / LISTING).read_text())
    except (OSError, ValueError):
        found = None
    kept: dict[str, str] = {str(key): str(value) for key, value in found.items()} if isinstance(found, dict) else {}
    request = kept.get("request", "") if kept.get("digest") == digest else ""
    asking = {"sent": kept.get("sent", ""), "digest": digest, "request": request or secrets.token_hex(16)}
    _asked(folder, asking)
    return asking


def sent_last(home: paths.Home) -> str:
    """The machines.yml text this computer sent the controller last (LISTING's sent), "" where none is kept or it is
    not read (review 748's H2)."""
    try:
        found: object = json.loads((state.folder(home) / LISTING).read_text())
    except (OSError, ValueError):
        return ""
    sent = found.get("sent") if isinstance(found, dict) else None
    return sent if isinstance(sent, str) else ""


def _asked(folder: Path, kept: Mapping[str, str]) -> None:
    """kept written as LISTING, the digest taken there (_taken's, a joined computer's) kept where kept names none."""
    from .. import store as atomic

    written = dict(kept)
    if LISTING_TAKEN not in written and (taken := _taken(folder)) and recorded(folder) is None:
        written[LISTING_TAKEN] = taken
    atomic.replace(folder / LISTING, json.dumps(written, indent=2) + "\n", 0o600)


def _wider(home: paths.Home, sent: str, text: str) -> tuple[str, ...]:
    """The machines text gives what sent did not (controls.widened, by this computer's reader); none where sent is not
    known or either cannot be read."""
    import dataclasses

    from ..fleet import machines, overrides
    from ..fleet import paths as fleet_paths
    from .service import controls

    def read(given: str) -> tuple[Any, ...]:
        handed = fleet_paths.Handed(given, "", "", lambda host: overrides.read(home, host))
        return tuple(machines.load(dataclasses.replace(home, handed=handed), vms=()))

    try:
        return controls.widened(read(sent), read(text)) if sent else ()
    except (ValueError, OSError):
        return ()


def _listed_taken(folder: Path, digest: str) -> None:
    """digest, of the machines.yml the controller now holds, kept in folder's record as imported_machines (card
    L69), where there is a record; else in LISTING as taken, a joined computer's (card L44d)."""
    from .. import store as atomic

    said = recorded(folder)
    if said is not None:
        atomic.replace(folder / RECORD, json.dumps({**said, "imported_machines": digest}, indent=2) + "\n", 0o600)
        return
    try:
        found: object = json.loads((folder / LISTING).read_text())
    except (OSError, ValueError):
        found = None
    kept = {str(key): str(value) for key, value in found.items()} if isinstance(found, dict) else {}
    _asked(folder, {**kept, LISTING_TAKEN: digest})


def _export_kept(folder: Path, vault: str, listed: str = "") -> dict[str, Any] | None:
    """The vault's and machines.yml's digests an export was written of (vault, listed: _listed_digest) and the hosts
    the record keeps (_hosts_given), kept beside its place in folder's record (export_vault, export_machines,
    export_hosts): the record."""
    from .. import store as atomic

    said = recorded(folder)
    if said is None:
        return None
    written = {**said, "export_vault": vault, "export_machines": listed, "export_hosts": said.get("hosts", [])}
    atomic.replace(folder / RECORD, json.dumps(written, indent=2) + "\n", 0o600)
    return written


def _listed_digest(where: Any) -> str:
    """The digest of the fleet's machines.yml as an export carries it (export.listed_digest); UNREAD_DIGEST where the
    export would refuse it, so that no export is taken as of it and the export written again says why."""
    from ..fleet import export

    try:
        return export.listed_digest(where)
    except export.Refused:
        return UNREAD_DIGEST


def _export_stale(where: Any, said: Mapping[str, Any]) -> str:
    """Why the export said keeps is not the fleet's as it is now (EXPORT_MISSING, EXPORT_VAULT_CHANGED,
    EXPORT_HOSTS_CHANGED, EXPORT_MACHINES_CHANGED); "" where it is, or where this computer holds no vault."""
    from ..fleet import sealed

    export, vault = said.get("export"), sealed.digest(where)
    if not vault:
        return ""
    if not isinstance(export, str) or not os.path.isfile(export):
        return EXPORT_MISSING
    if vault != said.get("export_vault"):
        return EXPORT_VAULT_CHANGED
    if said.get("export_hosts") != said.get("hosts", []):
        return EXPORT_HOSTS_CHANGED
    return EXPORT_MACHINES_CHANGED if said.get("export_machines", "") != _listed_digest(where) else ""


def _imported_now(where: Any, said: Mapping[str, Any]) -> bool:
    """Whether the controller imported an export of the vault as it is now (imported_vault, or no vault here once the
    take's end removed it), of the hosts the record holds (review 649's L4) and of machines.yml as it is now
    (imported_machines, review 663's M7): nothing to write or import again."""
    from ..fleet import sealed

    imported, vault = said.get("imported_vault"), sealed.digest(where)
    if not isinstance(said.get("imported"), str) or not isinstance(imported, str) or not imported:
        return False
    hosts = said.get("export_hosts") == said.get("hosts", [])
    return vault in ("", imported) and hosts and said.get("imported_machines", "") == _listed_digest(where)


def _replaced_record(folder: Path) -> dict[str, Any]:
    """What of folder's record the next one carries (review 664's H1 and M1): its KEYED mark, and a rebuild's digest
    and old control VM; nothing of a record unread."""
    try:
        said = json.loads((folder / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(said, dict):
        return {}
    kept = {field: said[field] for field in ("rebuild", "old") if field in said}
    return {**kept, KEYED: True} if said.get(KEYED) is True else kept


def _take_kept(folder: Path) -> dict[str, Any]:
    """What of folder's record a rebuild's record carries, the controller restored as it was (review 745's L7): the VMs
    handed and their take, and the import by which the take removes the vault (TAKE_KEPT); none of a record unread."""
    said = recorded(folder) or {}
    return {field: said[field] for field in TAKE_KEPT if field in said}


def _keyed_alone(folder: Path) -> bool:
    try:
        return json.loads((folder / RECORD).read_text(encoding="utf-8")) == {KEYED: True}
    except (OSError, ValueError):
        return False


def _off(where: Any, controller: str, name: str) -> None:
    """name taken off the list of the fleet's record's hand-over to controller, its VM or adopted machine handed over
    (the hand-over gone where the record names controller and none is left); Refused, what was made staying, where the
    record hands over to no such controller."""
    from ..fleet import record as records

    try:
        found = records.read(where)
        held = found.handing_over if found is not None else None
        if found is None or held is None or held.controller != controller:
            raise records.Refused(f"error: {records.path(where)} hands the fleet over to no controller {controller}")
        left = tuple(each for each in held.machines if each.casefold() != name.casefold())
        over = None if found.controller == controller and not left else records.HandingOver(controller, left)
        records.write(where, replace(found, handing_over=over))
    except (records.Refused, ValueError) as refusal:
        raise Refused(f"{one_line(str(refusal), None).rstrip('.')}: what was made stays") from None


def _dropped(where: Any, controller: str) -> None:
    """The fleet's record's hand-over to controller dropped where it lists no machine and the record names no
    controller: a hand-over that handed nothing over (§16.11); Refused, what was made staying, where it cannot."""
    from ..fleet import record as records

    try:
        found = records.read(where)
        held = found.handing_over if found is not None else None
        if found is None or held is None or held.controller != controller or held.machines:
            return
        if found.controller == records.NONE:
            records.write(where, replace(found, handing_over=None))
    except (records.Refused, ValueError) as refusal:
        raise Refused(f"{one_line(str(refusal), None).rstrip('.')}: what was made stays") from None


def kept_name(folder: Path) -> str | None:
    """The controller's tailnet name controller.json keeps (client_name's), None where it keeps none."""
    try:
        return client_name(folder)
    except Refused:
        return None


def client_name(folder: Path) -> str:
    """The controller's tailnet name controller.json keeps, which the last step dials again; Refused where none."""
    from .service.main import NAME as FULL_NAME

    try:
        said = json.loads((folder / state.FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        said = None
    address = said.get("address") if isinstance(said, dict) else None
    if not (isinstance(address, str) and FULL_NAME.fullmatch(address)):
        raise Refused(UNHANDED.format(folder=folder / state.FILE))
    return address


def _line(kept: Mapping[str, Any]) -> Line:
    """The command that gives the plan kept again."""
    values: dict[str, object] = {"address": kept["address"], "gateway": kept["gateway"]}
    if kept["nameserver"] != kept["gateway"]:
        values["nameserver"] = kept["nameserver"]
    if kept["name"] != NAME:
        values["name"] = kept["name"]
    if not kept["tpm"]:
        values["no_tpm"] = True
    if isinstance(kept.get("export"), str):
        values["export"] = kept["export"]
    return Line("control", values, host_flag="")


def _described(kept: Mapping[str, Any]) -> str:
    tpm = "with a virtual TPM" if kept["tpm"] else "with no virtual TPM"
    return (
        f"{kept['name']} on {kept['node']} of the host {kept['host']} at {kept['address']}, its gateway"
        f" {kept['gateway']} and its name server {kept['nameserver']}, {tpm}"
    )


def prepared(folder: Path, plan: Plan) -> dict[str, Any] | None:
    """The record kept for plan, None where there is none yet: the folder made 0700 first. Differs, with nothing
    written, where the record keeps another plan (another host's among them), naming it and the command that gives it
    again."""
    os.makedirs(folder, mode=0o700, exist_ok=True)
    os.chmod(folder, 0o700)
    said = recorded(folder)
    if said is None:
        return None
    kept = {field: said.get(field) for field in plan.kept}
    if kept != plan.kept or said.get("port", PORT) != plan.port:
        filled = {"record": folder / RECORD, "vmid": said["vmid"], "kept": _described(kept), "line": _line(kept)}
        raise Differs(printer.said(DIFFERS, filled), said)
    return said


def replanned(admin: Administrator | None, folder: Path, kept: Mapping[str, Any], waits: _Waits) -> Any:
    """Whether the record kept may be replaced, deleting nothing (card L46y; review 664's H1), read through admin, the
    kept host's: None where nothing of its plan is made; its control VM's configuration where it is made, for removed()
    after the run's yes (card L54). Refused, before any read, where its hand-over began (UNDROPPED; MADE_FROM, its store
    step sent) or no admin signed in there (UNPROVEN; review 675's H1); UNPROVEN where its VM is not the record's."""
    from ..pve import outside

    filled = {"record": folder / RECORD, "vmid": kept["vmid"], "name": kept["name"], "line": _line(kept)}
    if kept.get("fleet_key") or kept.get("handed") or kept.get("handing"):
        raise Refused(printer.said(UNDROPPED, filled))
    if kept.get("storing"):
        raise Refused(printer.said(MADE_FROM, filled))
    if admin is None:
        why = f"cannot be read: this run signs in to no administrator of its host {kept['host']}"
        raise Refused(printer.said(UNPROVEN, {**filled, "why": why}))
    found = _found(admin, _kept_plan(kept), int(kept["vmid"]), 0.0, waits, _quiet)
    if found is not None and found[1] is None and found[0].type == "qemu":
        raise Refused(printer.said(UNPROVEN, {**filled, "why": "cannot be read on its node"}))
    if found is None or found[1] is None or not outside.marked(found[1].description, str(kept["mark"])):
        return None
    return _removable(found, kept, filled)


def _kept_plan(kept: Mapping[str, Any]) -> Plan:
    """The Plan _found reads a kept record's VMID by: its host, node and name."""
    return Plan(str(kept["host"]), str(kept["node"]), 0, "", "", "", str(kept["name"]), "", "", "", bool(kept["tpm"]))


def _removable(found: Any, kept: Mapping[str, Any], filled: Mapping[str, Any], unproven: str = UNPROVEN) -> Any:
    """found's configuration where the guest is the record's control VM (_unlike) and named as its plan (card L54);
    unproven, saying what differs, where it is not."""
    entry, config = found
    named = one_line(config.name or "a guest with no name", 64)
    what = _unlike(str(kept["node"]), str(kept["mark"]), entry, config)
    what = what or (f"{named}, not named {kept['name']} as planned" if config.name != kept["name"] else "")
    if what:
        raise Refused(printer.said(unproven, {**filled, "why": f"is {what}"}))
    return config


def _unlike(node: str, mark: str, entry: Any, config: Any) -> str:
    """What makes the VM found (its listing's entry and configuration) other than the control VM of mark on node, ""
    where nothing does: on another node, a template, in a pool, its notes without the mark (review 675's L5)."""
    from ..pve import outside

    name = config.name or "a guest with no name"
    if entry.node != node:
        return f"{name} on {entry.node}, not on {node}"
    if config.template:
        return f"the template {name}, never the control VM"
    if entry.pool:
        return f"{name} in the pool {entry.pool}, and the control VM is in none"
    if not outside.marked(config.description, mark):
        return f"{name}, whose notes carry none of that record's mark"
    return ""


def removed(
    admin: Administrator,
    folder: Path,
    kept: Mapping[str, Any],
    waits: _Waits,
    said_as: tuple[str, str, object] = (UNPROVEN, HALF_REMOVED, None),
) -> None:
    """The control VM the kept record made removed through admin, its host's, once the person confirmed it (card L54):
    its protection turned off, stopped where its own status is not stopped, deleted, each sent at a read that shows it
    the record's still (_removable; HALF_REMOVED where one after a change does not, or said_as's, the retire's, with
    its line); the record is _record's to replace. Changed, Refused or the task's failure ends it, what was done
    kept."""
    from ..pve import outside

    node, vmid = str(kept["node"]), int(kept["vmid"])
    again = said_as[2] if said_as[2] is not None else _line(kept)
    filled = {"record": folder / RECORD, "vmid": vmid, "name": kept["name"], "line": again}

    def read(done: str) -> Any:
        said, unproven = ({**filled, "done": done}, said_as[1]) if done else (filled, said_as[0])
        found = _found(admin, _kept_plan(kept), vmid, 0.0, waits, _quiet)
        if found is None or found[1] is None:
            raise Refused(printer.said(unproven, {**said, "why": "is gone or cannot be read"}))
        return _removable(found, kept, said, unproven)

    config, done = read(""), ""
    if str(config.values.get("protection", "0")) == "1":
        outside.configure(admin, node, vmid, {"protection": "0"}, config.digest)
        config, done = read("turned its protection off"), "turned its protection off"
    if admin.current(node, vmid).status != "stopped":
        admin.follow(outside.stop(admin, node, vmid, config.digest), stop=waits.stop)
        config = read(f"{done} and stopped it" if done else "stopped it")
    admin.follow(outside.delete(admin, node, vmid, config.digest), stop=waits.stop)


def lacking(
    admin: Administrator, calls: Collection[str] | None = None, keys: Collection[str] | None = None
) -> list[str]:
    """What the administrator lacks on / of the privileges the control VM's calls ask (privileges.CONTROL_CALLS), or
    those of the calls named in calls alone, and of a write's rows those of no keys or of keys alone: of a row whose
    alternatives none is held, its first."""
    from ..pve import privileges

    held = admin.permissions("/").privileges
    named = (call for call in privileges.CONTROL_CALLS if calls is None or call.name in calls)
    rows = (call for call in named if keys is None or not call.keys or set(call.keys) & set(keys))
    unheld = (call.privileges for call in rows if call.privileges)
    return sorted({each[0] for each in unheld if not any(privilege in held for privilege in each)})


def _lacking_there(admin: Administrator, old_there: bool) -> list[str]:
    """What another host's administrator lacks of ELSEWHERE_CALLS, every row the last step asks there, and where the
    old control VM is there of the onboot write's rows too (OLD_WRITE, card L24d)."""
    missing = lacking(admin, ELSEWHERE_CALLS)
    return sorted({*missing, *lacking(admin, *OLD_WRITE)}) if old_there else missing


def wanted(plan: Plan, config: Mapping[str, Any], public: str) -> dict[str, str]:
    """What the control VM's configuration lacks of the plan's: each key with the value to write, none where it holds
    the plan's already; its cores and memory where fewer than SIZE's, and backup=0 on every disk."""
    from ..pve.client import DISK

    want = {
        "ipconfig0": f"ip={plan.address},gw={plan.gateway}",
        "nameserver": plan.nameserver,
        "ciuser": names.BOOTSTRAP,
        "onboot": "1",
        "protection": "1",
        "agent": "1",
    }
    changes = {key: value for key, value in want.items() if str(config.get(key, "")) != value}
    if urllib.parse.unquote(str(config.get("sshkeys", ""))).strip() != public:
        changes["sshkeys"] = urllib.parse.quote(public + "\n", safe="")
    for key, least in (("cores", SIZE.cores), ("memory", SIZE.memory)):
        if int(config.get(key) or 0) < least:
            changes[key] = str(least)
    if plan.disk not in config:
        raise Refused(
            f"error: the control VM {plan.name} has no disk {plan.disk}, which proxmox_vm_disk names: nothing more was"
            " changed"
        )
    for key in sorted(key for key in config if DISK.fullmatch(key)):
        options = str(config[key]).split(",")
        if "media=cdrom" not in options and "backup=0" not in options:
            changes[key] = ",".join([*(option for option in options if not option.startswith("backup=")), "backup=0"])
    if plan.tpm and TPM not in config:
        changes[TPM] = f"{plan.storage}:1,version=v2.0"
    return changes


def _filed(folder: Path) -> list[str]:
    try:
        return (folder / state.KNOWN_HOSTS).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []


def unpinned(folder: Path, ip: str) -> list[str]:
    """folder's known_hosts without its line for ip: the lost control VM's, which a rebuild at its address pins again
    (card L24b); the lines it held before."""
    from .. import store as atomic

    held = _filed(folder)
    kept = [row for row in held if row.split(" ", 1)[0] != ip]
    if kept != held:
        atomic.replace(folder / state.KNOWN_HOSTS, "".join(f"{row}\n" for row in kept), 0o600)
    return held


def _repinned(folder: Path, held: list[str]) -> None:
    """folder's known_hosts as it held held before unpinned, a line filed since kept after them."""
    from .. import store as atomic

    now = _filed(folder)
    if now != held:
        rows = [*held, *(row for row in now if row not in held)]
        atomic.replace(folder / state.KNOWN_HOSTS, "".join(f"{row}\n" for row in rows), 0o600)


def pinned(folder: Path, ip: str, said: str) -> str:
    """The host key said, an ed25519 key line, filed for ip in folder's known_hosts, whose line for ip alone is read
    (review 552's L6: the controller's own line beside it); Refused where it is no such line, or another key is filed
    for ip already, naming that line's removal alone (PIN_DIFFERS)."""
    from .. import store as atomic
    from ..guest import keys

    words = said.strip().split()
    key = keys.parsed(" ".join(words[:2])) if len(words) >= 2 and "\n" not in said.strip() else None
    if key is None or key.type != "ssh-ed25519":
        raise Refused(f"error: the control VM's agent read no ed25519 host key at {HOST_KEY}: nothing was pinned")
    entry = f"{ip} {key.type} {key.data}"
    filed = folder / state.KNOWN_HOSTS
    held = _filed(folder)
    own = [row for row in held if row.split(" ", 1)[0] == ip]
    if own and own != [entry]:
        unpin = UNPIN.format(ip=ip, file=shlex.quote(os.fspath(filed)))
        raise Refused(PIN_DIFFERS.format(fingerprint=key.fingerprint, file=filed, ip=ip, unpin=unpin))
    if not own:
        atomic.replace(filed, "".join(f"{row}\n" for row in [*held, entry]), 0o600)
    return key.fingerprint


def named(folder: Path, ip: str, controller: str) -> None:
    """folder's known_hosts with the control VM's host key, the one pinned for ip, filed under the controller's ID too,
    as the client's transport checks it (HostKeyAlias); Refused where none is pinned for ip."""
    from .. import store as atomic

    held = _filed(folder)
    own = [row.split(" ", 1)[1] for row in held if row.split(" ", 1)[0] == ip and " " in row]
    if len(own) != 1:
        raise Refused(f"error: {folder / state.KNOWN_HOSTS} pins no one host key for {ip}: run control again")
    kept = [row for row in held if row.split(" ", 1)[0] != controller]
    if kept != held or f"{controller} {own[0]}" not in held:
        atomic.replace(
            folder / state.KNOWN_HOSTS, "".join(f"{row}\n" for row in [*kept, f"{controller} {own[0]}"]), 0o600
        )


def device_name(hostname: str | None = None) -> str:
    """This computer's device name: its host name's first label in lowercase letters and digits, 40 at most, or
    "computer" where none is left."""
    import socket
    import string

    label = (socket.gethostname() if hostname is None else hostname).split(".")[0].lower()
    return "".join(ch for ch in label if ch in string.ascii_lowercase + string.digits)[:40] or "computer"


def noded(program: Sequence[str] | None = None, run: Callable[..., Any] | None = None) -> str:
    """handover.UNNODED_HERE where this computer's own tailnet node is no person's by program's status
    (service/page/guard.py's own, card L18f), the plan's refusal before anything is made; "" where it is one, or where
    program (HERE_TAILSCALE) is not here to say, the enrolment's whois then the rule's one judge."""
    import subprocess

    from . import handover
    from .service.page import guard

    try:
        words = [*(HERE_TAILSCALE if program is None else program), "status", "--json"]
        done = (run or _status)(words, stdin=subprocess.DEVNULL, timeout=NODE_MOST)
    except FileNotFoundError:
        return ""
    except (OSError, subprocess.TimeoutExpired) as error:
        why = f"did not say its state ({type(error).__name__})"
    else:
        said = one_line(done.stderr.decode("utf-8", "replace"), 200) or f"exit {done.returncode}"
        why = guard.own(done.stdout) if done.returncode == 0 else f"did not say its state ({said})"
    return handover.UNNODED_HERE.format(why=why) if why else ""


def _status(words: list[str], *, stdin: int, timeout: float) -> Any:
    """words run as runs/children.py's read that no run starts, stdin its standard input, and what they said; its tree
    ended where it outlasts timeout (TimeoutExpired raised) or the wait is stopped."""
    import subprocess

    from claude_vm import proc
    from claude_vm.runs import children

    process = children.start_read(words, os.environ, "/", stdin)
    with process:
        try:
            out, err = process.communicate(timeout=timeout)
        except BaseException:
            if process.returncode is None:
                proc.end(process.pid)
            raise
    return subprocess.CompletedProcess(words, process.returncode, out, err)


def headless(link: str, device: str, controller: str, computer: str | None = None) -> str:
    """HEADLESS for link's page, device (computer_device's) and controller (the plan's name, VM_NAME's), the SSH
    forward's end this computer by computer, its own host name unless given, COMPUTER where that is no host name (card
    L67): a port forward to the person's loopback alone, never a SOCKS proxy of everything (card L46x)."""
    import re
    import shlex
    import socket

    name = urllib.parse.urlsplit(link).hostname or ""
    rules = shlex.quote(f"--host-resolver-rules=MAP {name} 127.0.0.1:{FORWARD}")
    own = socket.gethostname() if computer is None else computer
    end = own if re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?", own) else COMPUTER
    filled = {"device": device, "controller": controller, "page": shlex.quote(name), "computer": end}
    return HEADLESS.format(**filled, port=FORWARD, rules=rules)


def computer_device(answer: Mapping[str, Any]) -> tuple[str, str]:
    """The device and node the hand-over's computer step answers; Refused where the device is not of a device's form
    (keyfiles.DEVICE), as it goes into the lines HEADLESS has the person paste (review 659's M1)."""
    from .service.keyfiles import DEVICE

    device, node = answer.get("device"), answer.get("node")
    if not (isinstance(device, str) and DEVICE.fullmatch(device) and isinstance(node, str)):
        raise Refused(HANDOVER_LOST.format(why="its computer answer named no device"))
    return device, node


def client_key(folder: Path) -> str:
    """This computer's device key's public half, its type and base64: the private half in folder's KEY, an ed25519 key
    made there at 0600 where none is; Refused where the file there is no such key."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519

    from .. import store as atomic

    path = folder / state.KEY
    try:
        key = serialization.load_ssh_private_key(path.read_bytes(), None)
    except FileNotFoundError:
        key = ed25519.Ed25519PrivateKey.generate()
        kept = key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH, serialization.NoEncryption()
        )
        atomic.replace(path, kept.decode("ascii"), 0o600)
    except (ValueError, TypeError, OSError):
        key = None
    if not isinstance(key, ed25519.Ed25519PrivateKey):
        raise Refused(f"error: {path} holds no ed25519 key of this computer's: remove it, and run control again")
    said = key.public_key().public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH)
    return said.decode("ascii")


def client_kept(folder: Path) -> tuple[str, str] | None:
    """The controller's ID and this computer's device name its controller.json keeps, where it is one of the client's
    form (state.py's); None where there is none."""
    from ..schema import patterns
    from .client.control import NAME

    try:
        said = json.loads((folder / state.FILE).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        said = None
    if not (isinstance(said, dict) and set(said) == state.FIELDS and said["format"] == state.FORMAT):
        raise Refused(f"error: {folder / state.FILE} is no client's record: remove it, and run control again")
    controller, device = said["controller"], said["device"]
    if not (isinstance(controller, str) and patterns.full("fleet_id", controller)):
        raise Refused(f"error: {folder / state.FILE} names no controller's ID: remove it, and run control again")
    if not (isinstance(device, str) and NAME.fullmatch(device)):
        raise Refused(f"error: {folder / state.FILE} names no device: remove it, and run control again")
    return controller, device


def client_written(folder: Path, controller: str, address: str, device: str) -> None:
    """folder's controller.json, in the form the client reads (state.py's), naming controller at address and this
    computer's device, 0600."""
    from .. import store as atomic

    said = {"format": state.FORMAT, "controller": controller, "address": address, "device": device}
    atomic.replace(folder / state.FILE, json.dumps(said, indent=2) + "\n", 0o600)


def reached_at(answer: Mapping[str, Any]) -> tuple[str, str]:
    """The tailnet's answer's (handover.joined's) first IPv4 address, which the bootstrap's SSH dials from here on, and
    the name controller.json keeps: its DNS name where it is a host's name, else that address; Refused where it names
    no IPv4 address."""
    from ..schema import patterns

    addresses = answer.get("addresses")
    found = [each for each in addresses if isinstance(each, str) and _ipv4(each)] if isinstance(addresses, list) else []
    if not found:
        raise Refused("error: the control VM's tailnet answer named no IPv4 address: what was made stays")
    name = answer.get("name")
    return found[0], name if isinstance(name, str) and patterns.full("address", name) else found[0]


def _ipv4(text: str) -> bool:
    try:
        return ipaddress.ip_address(text).version == 4
    except ValueError:
        return False


@dataclass(frozen=True)
class Rebuilding:
    """A rebuild's export read and checked, whether this run is one again, the tailnet name the controller takes back,
    this computer's device, which ends the review it owes, and the old control VM (card L24b); and the recipient of the
    key that opened the export, which the key holder keeps for the retire's hand-back (card L73)."""

    found: Restored
    again: bool
    freed: str | None
    device: str
    old: Old
    computer: str


@dataclass(frozen=True)
class Made:
    """The control VM made or found: its VMID, the host key's fingerprint, and what this run did, a word a step."""

    vmid: int
    fingerprint: str
    did: tuple[str, ...]


def _quiet(_text: str) -> None:
    return None


@dataclass(frozen=True)
class _Waits:
    """How made waits: the clock it reads, the sleep between reads, the run's stop, and the most a first boot takes."""

    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep
    stop: threading.Event | None = None
    most: float = BOOT_MOST

    def over(self, until: float) -> bool:
        """Whether until is past; Refused where the run stops."""
        if self.stop is not None and self.stop.is_set():
            raise Refused(GONE)
        return self.clock() >= until


def _found(admin: Administrator, plan: Plan, vmid: int, lag: float, waits: _Waits, say: Callable[[str], None]) -> Any:
    """The guest at vmid as (its listing's entry, its configuration), a clone's lock waited out; the configuration None
    for a container, and for a VM on another node that does not answer; None where the listing names nothing there
    within lag seconds."""
    from ..engine.fleet import CLONING
    from ..pve.answers import ProxmoxError

    listed_by, until, told = waits.clock() + lag, waits.clock() + CLONE_MOST, False
    while True:
        listed = [entry for entry in admin.resources("vm") if entry.vmid == vmid]
        if not listed:
            if waits.over(listed_by):
                return None
        elif listed[0].type != "qemu":
            return listed[0], None
        else:
            try:
                config = admin.config(listed[0].node, vmid)
            except ProxmoxError:
                if listed[0].node == plan.node:
                    raise
                return listed[0], None
            if config.lock != CLONING:
                return listed[0], config
            if not told:
                say(f"A clone of the control VM is under way at VMID {vmid}: waiting for it to end.")
                told = True
            if waits.over(until):
                raise Refused(UNDER_WAY.format(vmid=vmid))
        waits.sleep(EVERY)


def _given_up(folder: Path, sentence: str) -> Refused:
    """The record given up, as a VM that is none of its clone's holds its VMID, but for what _record carries: its mark
    that an export was sealed to the vault key (KEYED; review 649's L2), and a rebuild's digest and old control VM, so a
    rebuild run again still knows that VM (card L64): the refusal that says so."""
    from .. import store as atomic

    carried = _replaced_record(folder)
    if carried:
        atomic.replace(folder / RECORD, json.dumps(carried, indent=2) + "\n", 0o600)
    else:
        (folder / RECORD).unlink(missing_ok=True)
    return Refused(sentence)


def _judged(plan: Plan, folder: Path, vmid: int, found: Any, mark: str, fresh: bool) -> Any:
    """found's configuration where it is the control VM, its notes carrying the record's mark, on the plan's node, in
    no pool. Any guest at a VMID this run filed (fresh), a container, and a VM with neither the mark nor the plan's
    name are another's: the record is given up. One with either but not as the plan says, and one whose configuration
    cannot be read, is refused, the record kept."""
    from ..pve import outside

    entry, config = found
    if fresh:
        raise _given_up(folder, TAKEN.format(vmid=vmid))
    name = (config.name if config is not None else entry.name) or "a guest with no name"
    if entry.type != "qemu":
        raise _given_up(folder, GIVEN_UP.format(vmid=vmid, what=f"the container {name}"))
    if config is None:
        what = f"{name} on {entry.node}, whose configuration that node does not give now"
        raise Refused(NOT_OURS.format(vmid=vmid, record=folder / RECORD, name=plan.name, what=what))
    ours = outside.marked(config.description, mark)
    if not ours and name != plan.name:
        kind = "the template " if config.template else ""
        raise _given_up(folder, GIVEN_UP.format(vmid=vmid, what=f"{kind}{name} on {entry.node}"))
    what = _unlike(plan.node, mark, entry, config)
    if not what:
        return config
    raise Refused(NOT_OURS.format(vmid=vmid, record=folder / RECORD, name=plan.name, what=what))


def _cloned(
    admin: Administrator, plan: Plan, folder: Path, vmid: int, mark: str, fresh: bool, waits: _Waits, say: Any
) -> Any:
    """The VM at vmid as found, or cloned where none is; None where this run cloned it, its address's pin dropped before
    the clone is sent, so that its new host key is pinned afresh (card L46t), every other line of known_hosts kept, and
    filed again where the clone found a VM there (review 664's L1)."""
    from ..pve import outside
    from ..pve.client import Exists

    found = _found(admin, plan, vmid, 0.0, waits, say)
    if found is not None:
        return _judged(plan, folder, vmid, found, mark, fresh)
    held = unpinned(folder, plan.ip)
    say(f"Cloning the base template {plan.template} onto VMID {vmid} as {plan.name}, in no pool.")
    try:
        admin.follow(outside.clone(admin, plan.node, plan.template, vmid, plan.name, mark), stop=waits.stop)
    except Exists:
        if fresh:
            raise _given_up(folder, TAKEN.format(vmid=vmid)) from None
        found = _found(admin, plan, vmid, LISTING_LAG, waits, say)
        if found is None:
            raise Refused(UNDER_WAY.format(vmid=vmid)) from None
        _repinned(folder, held)
        return _judged(plan, folder, vmid, found, mark, fresh)
    return None


def _booted(admin: Administrator, plan: Plan, vmid: int, waits: _Waits) -> None:
    """Waits until cloud-init's BOOT_FINISHED is there, read through the agent as pve/agent.py waits: a refusal of
    Proxmox's, a read out of time and a connection refused or reset are "not yet"; a VM not running is not waited on.
    Refused past waits.most."""
    from ..pve import outside
    from ..pve.client import REFUSED_STATUS
    from ..pve.client import Refused as Unread
    from ..vendors.transport import TimedOut, Unreachable

    until = waits.clock() + waits.most
    while True:
        bound = min(max(until - waits.clock(), 1.0), admin.agent_call_most)
        try:
            outside.read_file(admin, plan.node, vmid, BOOT_FINISHED, deadline=bound)
            return
        except Unread as unread:
            if unread.status != REFUSED_STATUS:
                raise
            last = unread.reason
        except (TimedOut, Unreachable) as error:
            last = one_line(str(error), 200)
        if waits.over(until):
            raise Refused(
                f"error: the control VM {plan.name} did not finish its first boot within {waits.most:g} s (its agent"
                f" said: {last}): what was made stays, and control run again goes on"
            )
        waits.sleep(EVERY)


def based(admin: Administrator, plan: Plan) -> None:
    """Refused where the plan's base template is no template."""
    if not admin.config(plan.node, plan.template).template:
        raise Refused(f"error: VMID {plan.template} on {plan.node} is no template: control clones the base template")


def building(host: Host, found: Compared, at: object) -> str:
    """The question's first line where the template stage builds the base template on host: what it found, a template
    of the fleet's that differs removed first, and how: on the seed route (at its ByApi) through the API with the
    token, else over root's SSH."""
    from ..engine import template
    from ..pve.template import DIFFERENT

    if isinstance(at, template.ByApi):
        how = BUILT_BY_API.format(storage=at.storage)
    else:
        how = BUILT_OVER_SSH.format(host=host.name)
    said = TEMPLATE_REBUILT if found.outcome == DIFFERENT else TEMPLATE_BUILT
    return said.format(found=found.said(), template=found.template_id, host=host.name, how=how)


def _settings(host: Host) -> dict[str, object]:
    """Every row's value for a run against host, as the template stage takes them (deploy's _template)."""
    return {name: value.value for name, value in host.values.items()}


def _unlearnt(engines: Sequence[Host], every: Sequence[_Place], held: FleetRecord, folder: Path) -> str:
    """UNLEARNT where held names no controller and a host's pool's mark names one of its fleet other than the one this
    computer's own client record in folder names (its own run, gone on), read with the vault's token before any
    question; "" otherwise, a pool, a mark or a client record that cannot be read left to the steps that read it."""
    from ..engine import fleet
    from ..fleet import mark as marks
    from ..fleet import record as records

    if held.controller != marks.NONE:
        return ""
    try:
        own = (client_kept(folder) or ("",))[0]
    except Refused:
        own = ""
    for engine, where in zip(engines, every, strict=True):
        try:
            found = marks.parse(fleet._pool(engine).comment)
        except (fleet.Refused, marks.Refused):
            continue
        if found is not None and found.fleet == held.fleet and found.controller not in (marks.NONE, own):
            filled = {"pool": str(where.settings["proxmox_pool"]), "host": where.host, "controller": found.controller}
            filled |= {"file": records.path(where.home), "init": Line("init", {}, host_flag="")}
            return printer.said(UNLEARNT, filled)
    return ""


def engine_host(place: _Place, environ: Mapping[str, str]) -> Host:
    """The current host opened as a run opens it, with the vault's token (engine/fleet.py's open_for_run), for the
    template stage; its modules' Refused otherwise. A context manager that closes its client."""
    import contextlib

    from ..engine import fleet

    return fleet.open_for_run(place.home, place.reached, (), environ, aside=contextlib.nullcontext)


def made(
    admin: Administrator,
    plan: Plan,
    folder: Path,
    vmid: int,
    *,
    public: str,
    mark: str,
    fresh: bool = False,
    say: Callable[[str], None] = _quiet,
    waits: _Waits | None = None,
) -> Made:
    """The control VM at vmid as plan says, each step after a read of what is there, and said: cloned where no VM is
    (a clone under way waited out), its configuration's missing keys written, its disk grown to SIZE's, started where
    it is not running, its first boot waited out, and its host key read and pinned. A clone carries mark in its notes,
    which tells it from another's VM there (_judged); fresh: this run filed vmid, so no clone of ours can be there."""
    from ..proxmox import proxmox_disk_bytes
    from ..pve import outside

    waits = waits or _Waits()
    did: list[str] = []
    based(admin, plan)
    config = _cloned(admin, plan, folder, vmid, mark, fresh, waits, say)
    if config is None:
        did.append("cloned")
        config = admin.config(plan.node, vmid)
    changes = wanted(plan, config.values, public)
    if changes:
        say(f"Writing the control VM's {', '.join(sorted(changes))}.")
        outside.configure(admin, plan.node, vmid, changes, config.digest)
        did.append("configured")
        config = admin.config(plan.node, vmid)
    if proxmox_disk_bytes(config.values.get(plan.disk)) < SIZE.disk * 1024**3:
        say(f"Growing its disk {plan.disk} to {SIZE.disk} GiB.")
        admin.follow(outside.resize(admin, plan.node, vmid, plan.disk, f"{SIZE.disk}G", config.digest), stop=waits.stop)
        did.append("resized")
    if admin.current(plan.node, vmid).status != "running":
        say(f"Starting the control VM {plan.name}.")
        admin.follow(outside.start(admin, plan.node, vmid), stop=waits.stop)
        did.append("started")
    say("Waiting for its first boot to finish, through its guest agent.")
    _booted(admin, plan, vmid, waits)
    fingerprint = pinned(folder, plan.ip, outside.read_file(admin, plan.node, vmid, HOST_KEY))
    say(f"Its host key {fingerprint} is pinned in {folder / state.KNOWN_HOSTS}.")
    return Made(vmid, fingerprint, tuple(did))


def released(root: Path) -> tuple[str, str, str]:
    """The release this program runs: its tag and repository from root's RELEASE_FILE, and its SIGNERS' text; Refused,
    saying UNRELEASED, where root holds no installed release."""
    try:
        record = json.loads((root / RELEASE_FILE).read_text(encoding="utf-8"))
        signers = (root / SIGNERS).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError, ValueError):
        record, signers = None, ""
    if not (isinstance(record, dict) and all(isinstance(record.get(key), str) for key in ("version", "repository"))):
        record = None
    if record is None or not signers.strip():
        raise Refused(printer.said(UNRELEASED, {"folder": root, "install": Line("install", {})}))
    if not record["repository"].startswith("https://"):
        filled = {"folder": root, "repository": record["repository"], "install": Line("install", {})}
        raise Refused(printer.said(UNCLONED, filled))
    return record["version"], record["repository"], signers


def payload(plan: Plan, root: Path, tailnet: str | None = None) -> bytes:
    """What STUB reads on the control VM: SENT's files from root's tree, and the updater's FIRST request for root's
    release, the controller's name (tailnet, once step 7 kept it, else a placeholder), the placeholder bridge and the
    address, and the updater's OWN where the plan names no host (a machine of the person's own, control --on)."""
    from .updater.updater import OWN

    version, repository, signers = released(root)
    files = {name: (root / "lib" / "claude_vm" / name).read_text(encoding="utf-8") for name in SENT}
    request = {
        "version": version,
        "repository": repository,
        "signers": signers,
        "name": tailnet or UNJOINED.format(name=plan.name),
        "agents": BRIDGE,
        "address": plan.ip,
        **({OWN: "yes"} if not plan.host else {}),
    }
    return json.dumps({"files": files, "request": request}).encode()


def argv(
    folder: Path,
    ip: str,
    way: routes.Way | None = None,
    ssh: str = SSH,
    remote: Sequence[str] | str | None = None,
    at: str | None = None,
    port: int = PORT,
) -> list[str]:
    """ssh to the bootstrap account at ip and port, or at the address at, that runs remote as root (its words, or a line
    as it is), STUB by default: the bootstrap key alone, the host key pinned in folder's known_hosts by ip, nothing
    forwarded and no master, then way's words (routes.way); no configuration read but where way is a jump of the
    person's own, which theirs resolves."""
    import shlex

    from ..checks import vm_ssh_word
    from ..engine import routes

    pairs = {
        "BatchMode": "yes",
        "IdentitiesOnly": "yes",
        "IdentityFile": vm_ssh_word(folder / KEY),
        "IdentityAgent": "none",
        "StrictHostKeyChecking": "yes",
        "UserKnownHostsFile": vm_ssh_word(folder / state.KNOWN_HOSTS),
        "GlobalKnownHostsFile": "none",
        "HostKeyAlias": ip,
        "UpdateHostKeys": "no",
        "CheckHostIP": "no",
        "ForwardAgent": "no",
        "ForwardX11": "no",
        "ClearAllForwardings": "yes",
        "PermitLocalCommand": "no",
        "RequestTTY": "no",
        "ConnectTimeout": str(CONNECT),
        "ServerAliveInterval": "15",
        "ServerAliveCountMax": "3",
        "LogLevel": "ERROR",
        "ControlPath": "none",
    }
    options = [word for name, value in pairs.items() for word in ("-o", f"{name}={value}")]
    taken = way or routes.Way(())
    unread = [] if taken.own else ["-F", "none"]
    place = ["-p", str(port), f"{names.BOOTSTRAP}@{at or ip}"]
    words = remote if isinstance(remote, str) else shlex.join(remote or [*SUDO, STUB])
    return [ssh, *unread, "-T", *options, *taken.words, *place, words]


def answered(out: bytes) -> dict[str, Any] | None:
    """A step's answer on the control VM, the last line of out, where it is one: ok and said."""
    lines = out.decode(errors="replace").strip().splitlines()
    try:
        found = json.loads(lines[-1]) if lines else None
    except ValueError:
        return None
    if not (isinstance(found, dict) and isinstance(found.get("ok"), bool) and isinstance(found.get("said"), str)):
        return None
    return found


async def _sent(job: Any, words: list[str], given: bytes, most: float, lost: str) -> dict[str, Any]:
    """The answer of the ssh words, given on its standard input, within most seconds; Refused, saying lost with why,
    where it did not start, took longer or answered no line of the form."""
    import asyncio

    from ..runs import children
    from ..ssh import runner

    pipe = asyncio.subprocess.PIPE
    try:
        process = await children.start(job, words, children.GROUP, dict(os.environ), pipe, pipe, pipe, children.PROGRAM)
    except OSError as error:
        raise Refused(lost.format(why=f"it did not start: {error.strerror or error}")) from None
    try:
        out, err = await asyncio.wait_for(process.communicate(given), most)
    except TimeoutError:
        runner._kill(process)
        await process.wait()
        raise Refused(lost.format(why=f"it took longer than {most:g} s")) from None
    except BaseException:
        runner._kill(process)
        raise
    found = answered(out)
    if found is None:
        why = one_line(err.decode(errors="replace"), 300) or f"it ended with exit {process.returncode}"
        raise Unanswered(lost.format(why=why))
    return found


async def installed(
    job: Any,
    folder: Path,
    plan: Plan,
    way: routes.Way | None = None,
    root: Path | None = None,
    most: float = INSTALL_MOST,
    ssh: str = SSH,
) -> str:
    """Step 4 (§16.11): root's release, PROGRAM_ROOT's by default, installed on the control VM by its updater's FIRST,
    over the bootstrap account's SSH by way, the ssh program ssh: what it said; Refused, saying what was made stays,
    where it refused or did not answer in most."""
    given = payload(plan, root or PROGRAM_ROOT, kept_name(folder))
    found = await _sent(job, argv(folder, plan.ip, way, ssh, port=plan.port), given, most, INSTALL_LOST)
    if not found["ok"]:
        refused = INSTALL_BUSY if found.get("busy") is True else INSTALL_REFUSED
        raise Refused(refused.format(said=one_line(found["said"], 600)))
    return one_line(found["said"], 300)


async def handed(
    job: Any,
    folder: Path,
    plan: Plan,
    step: str,
    request: Mapping[str, object],
    way: routes.Way | None = None,
    ssh: str = SSH,
    most: float = HANDOVER_MOST,
    at: str | None = None,
    lost: str = HANDOVER_LOST,
    tail: bytes = b"",
) -> dict[str, Any]:
    """One step of the hand-over (handover.py) run as root on the control VM by the release current names, over the
    bootstrap account's SSH by way, or at the tailnet's address at, request on its standard input, with tail after
    its line where given (the restore's): its answer; Refused, saying what was made stays, where it refused or did
    not answer in most (lost), or, unsent, where its line is past the step's bound (OVERSIZED, card L90). The
    computer's step is given the address its connection came from (handover.PEER)."""
    import shlex

    from . import handover, rebuilt

    remote = shlex.join([*HANDOVER, step]) + (f" {handover.PEER}" if step == handover.COMPUTER else "")
    given = rebuilt.line(request, tail)
    size = len(given.partition(b"\n")[0]) + (1 if tail else 0)
    if size > handover.REQUEST_MOST:
        held = request.get("hosts")
        hosts = f", {len(held)} VMs' host keys among them" if isinstance(held, Mapping) and held else ""
        raise Refused(OVERSIZED.format(step=step, size=size, most=handover.REQUEST_MOST, hosts=hosts))
    found = await _sent(job, argv(folder, plan.ip, way, ssh, remote, at, plan.port), given, most, lost)
    if not found["ok"]:
        raise Refused(HANDOVER_REFUSED.format(said=one_line(found["said"], 600)))
    return found


def vault_key(place: _Place, environ: Mapping[str, str]) -> Secret:
    """The fleet's vault key, opened as a run opens it with no terminal; the vault's Refused where it is not."""
    from ..fleet import overrides, vaultkey

    key_file, key_command = overrides.vault_key(place.values)
    return vaultkey.open(place.home, key_file=key_file, key_command=key_command, environ=environ, terminal=False)


def fleet_token(place: _Place, key: Secret) -> Secret:
    """The secret of the host's one token, from the vault key opens; Refused, saying UNTOKENED, where it holds none."""
    from ..fleet import sealed, secrets

    found = (sealed.read(place.home, key) or {}).get(secrets.entry("token", host=place.host))
    if found is None:
        line_out = Line("vault", {"name": "token", "host": place.host})
        raise Refused(printer.said(UNTOKENED, {"host": place.host, "vault": line_out}))
    return found


def shape(plain: str, kind: str) -> str:
    """What a hidden answer of fleet/secrets.py's kind was, never its text (card L46u): its length but a password's
    (review 664's M2), the PREFIXES it begins with (an auth key's), and each character the kind's class refuses by its
    place, kind and code point, the first SAID_MOST."""
    import re
    import unicodedata

    from ..fleet.secrets import KINDS

    one = re.compile(re.findall(r"\[[^\]]*\]", KINDS[kind].pattern)[0])
    said = [] if kind == "password" else [f"{len(plain)} characters"]
    if kind == "auth_key":
        begun = [prefix for prefix in PREFIXES if plain.startswith(prefix)]
        said.append(f"beginning with {begun[0]}" if begun else "beginning with none of " + ", ".join(PREFIXES))
    refused = [(at, char) for at, char in enumerate(plain, 1) if not one.fullmatch(char)]
    for at, char in refused[:SAID_MOST]:
        named = {" ": "a space", "\t": "a tab"}.get(char)
        if named is None and unicodedata.category(char)[0] == "C":
            named = "a control character"
        if named is None:
            named = "a character outside ASCII" if ord(char) > 127 else "a sign"
        said.append(f"at {at} {named} U+{ord(char):04X}")
    if len(refused) > SAID_MOST:
        said.append(f"and {len(refused) - SAID_MOST} more refused")
    return ", ".join(said) if refused else ", ".join([*said, "no character refused"])


async def _hidden(ctx: Context, asked: str, kind: str, refused: str) -> str:
    """A hidden answer of kind, asked ASKS times in all where the kind refuses it, but a refusal of control characters
    alone (_keys_alone), never counted (REKEYED), each refusal's shape shown at the terminal alone before the question
    again (SHAPED, ask's shown: in no event, record or log, review 664's M2): the answer, "" where none was taken."""
    from ..fleet.secrets import KINDS
    from ..runs import ask
    from ..secret import Secret

    question, shown, left = asked, None, ASKS - 1
    while True:
        given = await ask.ask(ctx, question, Secret(""), hidden=True, shown=shown)
        plain = given if isinstance(given, str) else given.reveal()
        if not plain or KINDS[kind].allows(plain):
            return plain
        if _keys_alone(plain, kind):
            question = f"{REKEYED.format(refused=refused)} {asked}"
        elif left == 0:
            return ""
        else:
            times = "time" if left == 1 else "times"
            question = f"{REASKED.format(refused=refused, left=left, times=times)} {asked}"
            left -= 1
        shown = Secret(SHAPED.format(shape=shape(plain, kind))) if ask.shows() else None


def _keys_alone(plain: str, kind: str) -> bool:
    """Whether every character of plain that kind's class refuses is a control character, a key's (an arrow's
    sequence begins with Esc)."""
    import re
    import unicodedata

    from ..fleet.secrets import KINDS

    one = re.compile(re.findall(r"\[[^\]]*\]", KINDS[kind].pattern)[0])
    refused = [char for char in plain if not one.fullmatch(char)]
    return bool(refused) and all(unicodedata.category(char) == "Cc" for char in refused)


async def _passphrase(
    ctx: Context, asked: str = PASSPHRASE, again: str = AGAIN, refusals: tuple[str, str] = (UNTYPED, UNMATCHED)
) -> Secret | str:
    """The store's passphrase, or asked's, asked hidden twice at the terminal, the first asked again where its shape
    is refused (_hidden): the passphrase, or the refusal to say."""
    from ..runs import ask
    from ..secret import Secret

    plain = await _hidden(ctx, asked, "password", PASSPHRASE_REFUSED)
    if not plain:
        return refusals[0]
    second = await ask.ask(ctx, again, Secret(""), hidden=True)
    if (second if isinstance(second, str) else second.reveal()) != plain:
        return refusals[1]
    return Secret(plain)


def export_target(fleet: str, given: object = None) -> Path:
    """Where control writes the fleet's export: the file --export gives, else one in the person's home folder named by
    the fleet's ID and the time (UTC)."""
    if isinstance(given, str) and given:
        return Path(os.path.abspath(os.path.expanduser(given)))
    return Path.home() / f"{names.EXPORT}-{fleet[:8]}-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}.age"


def exported(
    where: Any,
    key: Secret,
    target: Path,
    passphrase: Secret,
    folder: Path,
    kept: Mapping[str, Any] | None,
    refused: str = EXPORT_REFUSED,
    environ: Mapping[str, str] | None = None,
) -> tuple[dict[str, Any] | None, str, list[str]]:
    """The fleet's export written to target, sealed with passphrase, then its place kept in the bootstrap's record
    kept where there is one: the record, the vault's digest it was written of (_export_kept keeps it), and a line for
    each host whose hop has no key carried (export.hop_keys). Refused, saying refused, where it is not written."""
    from .. import store as atomic
    from ..fleet import export, sealed

    vault = sealed.digest(where)
    try:
        unkeyed = export.write(where, key, target, passphrase=passphrase, environ=environ)
    except (export.Refused, sealed.Refused) as error:
        raise Refused(refused.format(why=one_line(str(error), None).removeprefix("error: "))) from None
    lines = list(unkeyed)
    if kept is None:
        return None, vault, lines
    said = {**kept, "export": os.fspath(target)}
    atomic.replace(folder / RECORD, json.dumps(said, indent=2) + "\n", 0o600)
    return said, vault, lines


def _unused(target: Path) -> Path:
    """target, else the first of target~1, target~2 and on that is not there: an export written again within the second
    of the one before it."""
    for number in range(1, 100):
        if not os.path.lexists(target):
            return target
        target = target.with_name(f"{target.stem.rsplit('~', 1)[0]}~{number}{target.suffix}")
    return target


def _rebuilding(home: Any, record: Any, folder: Path, given: object) -> Rebuilding:
    """The rebuild's export at given, read and checked (rebuilt.read), with whether folder's record is of a rebuild
    from it already, a run again; rebuilt.Refused where the record names no controller or no control VM, the export is
    not read or holds no computer of this one's device, an unfinished rebuild is from another, or, on a first run, the
    old controller still answers or is not known not to (cards L24b, L24d)."""
    from ..fleet import paths
    from . import rebuilt, restore

    client = rebuilt.controller_of(home, record)
    found, computer = rebuilt.read(rebuilt.shown(given), client)
    try:
        restore.reviewer(found.store, client.device)
    except restore.Refused as refused:
        raise rebuilt.Refused(str(refused)) from None
    kept: dict[str, Any] = recorded(folder) or _replaced_record(folder)
    rebuild = kept.get("rebuild", "")
    again, alone = rebuild == found.digest, bool(kept) and "format" not in kept
    if not again and rebuild and (folder / KEY).exists():
        raise rebuilt.Refused(rebuilt.OTHER.format(record=folder / RECORD, kept=rebuild[:16]))
    whole = kept and not alone and {field: kept[field] for field in ("vmid", "mark", "host")}
    old = kept.get("old") if again or alone else whole
    if old and not again and not alone:
        old["hosts"] = _hosts_kept(kept)
    if not old:
        raise rebuilt.Refused(rebuilt.UNRECORDED.format(record=folder / RECORD))
    if not again and rebuilt.answering(client, paths.control_dir(os.environ)):
        raise rebuilt.Refused(rebuilt.ANSWERS.format(controller=client.controller, address=client.address))
    replaced = rebuilt.Old(old["vmid"], old["mark"], old["host"], old.get("hosts", {}))
    return Rebuilding(found, again, kept_name(folder), client.device, replaced, computer)


def renewed(login: Any) -> str:
    """Why login, an init_api.Login of this run's, no longer serves its last step (RUN_OUT), or "" where it does: a
    token's, or a session whose ticket Proxmox renewed, held from now on. Its other errors are Proxmox's or the
    transport's."""
    from ..pve.access import CodeNeeded, LoginRefused

    if login.at is None:
        return ""
    try:
        login.admin.renew()
    except (LoginRefused, CodeNeeded):
        return RUN_OUT
    return ""


def _refused(sentence: str) -> int:
    import sys

    print(f"error: {one_line(sentence, None).removeprefix('error: ')}", file=sys.stderr)
    return EXITS["refused"]


@dataclass(frozen=True)
class _Place:
    """Where control runs: the fleet's home, the current host's name, the address its record gives, how its API is
    reached (its URL, pin and proxy), its settings' values by name, and what the route to its VMs is settled from: its
    host.yml and its settings as overrides resolves them."""

    home: Any
    host: str
    address: str
    url: str
    pinned: Any
    through: str | None
    settings: Mapping[str, object]
    fields: Any
    values: Mapping[str, Any]
    reached: Any = None


def _place(environ: Mapping[str, str], host: str = "") -> _Place:
    """The current host's _Place, or the host named host's, read from the fleet's home; its modules' Refused, or
    ValueError, otherwise."""
    from ..fleet import hosts, opened, overrides, paths
    from ..hosts import model

    home = paths.home(PROGRAM_ROOT, environ)
    reached = hosts.reach(hosts.Layout(home, environ), model.Request(host=host, names=()))
    settings = overrides.resolve(home, reached.host.name, {}, environ=environ)
    url, pinned_to, through = opened.reaching(reached.fields, reached.anchor, settings, environ)
    values = {name: setting.value for name, setting in settings.items()}
    fields = reached.fields
    return _Place(home, reached.host.name, fields.address, url, pinned_to, through, values, fields, settings, reached)


def places(environ: Mapping[str, str], *, alone: bool = False) -> tuple[_Place, ...]:
    """The fleet's Proxmox hosts' places, the current one first, then each other host it reaches (_place): what
    control's two roads drive (card L20h, §16.11); where alone, none for a fleet of machines alone, with no host's
    folder (the retire's, card L95); _place's refusals."""
    from ..fleet import hosts, paths

    if alone and not hosts.Layout(paths.home(PROGRAM_ROOT, environ), environ).folders():
        return ()
    place = _place(dict(environ))
    return (place, *(_place(dict(environ), other.name) for other in (place.reached.others if place.reached else ())))


def audit_taken(every: Sequence[_Place]) -> str:
    """AUDIT_TAKEN where a host's fleet token has the name of the status reads' token; "" otherwise."""
    from ..pve import outside

    for each in every:
        if each.fields.token_id == outside.AUDIT:
            return AUDIT_TAKEN.format(host=each.host, token=f"{each.fields.token_user}!{each.fields.token_id}")
    return ""


async def hosts_opened(
    stack: contextlib.ExitStack[Any],
    every: Sequence[_Place],
    environ: Mapping[str, str],
    held: FleetRecord,
    folder: Path,
) -> list[Host] | str:
    """machines.yml read, then each of every's hosts opened as a run opens it (engine_host) into stack: the hosts, or
    the refusal where one is not, or where a pool's mark names another controller (_unlearnt). The caller closes
    stack."""
    import asyncio

    from ..engine import fleet
    from ..fleet import machines as listed_machines
    from ..fleet import overrides, paths, sealed

    try:
        await asyncio.to_thread(listed_machines.load, every[0].home, vms=())
        engines = [stack.enter_context(await asyncio.to_thread(engine_host, each, environ)) for each in every]
    except (fleet.Refused, overrides.Refused, sealed.Refused, paths.Refused, listed_machines.Refused) as error:
        return f"error: {one_line(str(error), None).removeprefix('error: ')}"
    return await asyncio.to_thread(_unlearnt, engines, every, held, folder) or engines


async def signed_there(
    ctx: Context, other: _Place, admins: list[Administrator], logins: dict[str, Any], old_there: bool = False
) -> tuple[str, str]:
    """other's administrator signed in, kept in logins and admins, holding the last step's calls (_lacking_there; the
    old control VM's there too where old_there): "" or the refusal, with the refusal again where the host did not
    answer, which a rebuild may leave behind."""
    import asyncio

    from ..engine import init as engine_init
    from ..engine import init_api
    from ..vendors.transport import TimedOut, Unreachable, Untrusted

    try:
        signed = await init_api.signed_in(
            engine_init._Asking(ctx), other.url, other.pinned, other.through, other.address
        )
    except engine_init.Refused as refusal:
        sentence = f"error: {refusal.sentence.removeprefix('error: ')}"
        return sentence, sentence if isinstance(refusal, engine_init.Unanswered) else ""
    if signed is None:
        ctx.decline(LEFT)
        return LEFT, ""
    logins[other.host] = signed
    try:
        missing = await asyncio.to_thread(_lacking_there, signed.admin, old_there)
    except (Unreachable, TimedOut) as error:
        signed.admin.close()
        logins.pop(other.host, None)
        sentence = f"error: {one_line(str(error), 300)}: nothing was made on {other.address}"
        return sentence, "" if isinstance(error, Untrusted) else sentence
    except BaseException:
        signed.admin.close()
        logins.pop(other.host, None)
        raise
    admins.append(signed.admin)
    if missing:
        lacked = {"who": signed.who, "privileges": ", ".join(missing), "host": other.host}
        return LACKING.format(**lacked, calls=CALLS_OLD if old_there else CALLS_ELSEWHERE), ""
    return "", ""


async def left_there(ctx: Context, host: str, unanswered: str) -> str:
    """KEPT_BACK, or "" where the person types host's name to leave the host that did not answer behind (a
    rebuild's)."""
    from ..runs import ask

    why = unanswered.removeprefix("error: ").partition(": nothing was made on ")[0]
    typed = await ask.ask(ctx, f"{UNANSWERED.format(host=host, why=why)}\n{LEAVE}", "")
    if str(typed).strip() == host:
        return ""
    ctx.decline(KEPT_BACK.format(host=host, why=why))
    return KEPT_BACK.format(host=host, why=why)


async def signed_elsewhere(
    ctx: Context,
    others: Sequence[_Place],
    admins: list[Administrator],
    behind: list[str],
    logins: dict[str, Any],
    say: Callable[[str], None],
    rebuild_of: Rebuilding | None = None,
) -> str:
    """Each of others' administrators signed in in turn (signed_there), said as SIGNING_IN, a host a rebuild leaves
    behind added to behind (left_there): "" or the first refusal."""
    for other in others:
        say(SIGNING_IN.format(host=other.host))
        old_there = rebuild_of is not None and other.host == rebuild_of.old.host
        refused, unanswered = await signed_there(ctx, other, admins, logins, old_there)
        if unanswered and rebuild_of is not None:
            refused = await left_there(ctx, other.host, unanswered)
            if not refused:
                behind.append(other.host)
        if refused:
            return refused
    return ""


def fleet_tokens(every: Sequence[_Place], vault: Secret | None, tokened: Collection[str]) -> list[Secret | None]:
    """Each host's fleet token (fleet_token) where the vault's key is given and tokened names the host; else None."""
    return [fleet_token(each, vault) if vault is not None and each.host in tokened else None for each in every]


async def audit_tokens(
    every: Sequence[_Place], admins: Sequence[Administrator], say: Callable[[str], None]
) -> list[Secret]:
    """Each host's read-only token for the status reads made again as its administrator (outside.audit_token), said;
    outside's Taken where the fleet's token holds its name."""
    import asyncio

    from ..pve import outside

    audited = []
    for each, admin in zip(every, admins, strict=True):
        said_token = f"{each.fields.token_user}!{outside.AUDIT}"
        say(f"Making {each.host}'s read-only token for the status reads, {said_token}, as its administrator.")
        user, fleet_id = each.fields.token_user, each.fields.token_id
        audited.append(await asyncio.to_thread(outside.audit_token, admin, user, fleet_id))
    return audited


def host_secrets(every: Sequence[_Place], tokens: Sequence[Secret | None], audited: Sequence[Secret]) -> dict[str, str]:
    """The secrets the store step gives the key holder of each host: its fleet token where given, its audit token."""
    from ..fleet.secrets import entry
    from .keys import store as store_names

    secrets = {}
    for each, token, audit in zip(every, tokens, audited, strict=True):
        if token is not None:
            secrets[entry("token", host=each.host)] = token.reveal()
        secrets[f"{store_names.AUDIT_TOKEN}@{each.host}"] = audit.reveal()
    return secrets


def handing_over(
    engines: Sequence[Host], home: paths.Home, done: Sequence[str], listing: bool = True
) -> tuple[list[str], list[str]]:
    """The fleet's VMs on every host the last step hands over, but those done names (machines.every), none where not
    listing, and the machines machines.yml lists beside them: the two lists of names; their modules' Refused."""
    from ..fleet import machines as listed_machines
    from . import machines

    listed = machines.every(engines, "nothing was made", done) if listing else ()
    vms = [each.name for one in listed for each in one]
    return vms, [each.name for each in listed_machines.load(home, vms=vms)]


def handing_lines(hosts: str, vms: Sequence[str], behind: str) -> list[str]:
    """The plan's lines of the hosts handed over (hosts: OTHER_HOSTS or on.HOSTS filled, "" for none), of the fleet's
    VMs on every host (HANDING_VMS) and of the hosts left behind (behind)."""
    vms_line = [HANDING_VMS.format(names=", ".join(vms))] if vms else []
    return [*([hosts] if hosts else []), *vms_line, *([f"  {behind}"] if behind else [])]


def sayer(ctx: Context, noun: str = VM_NOUN, again: Line | None = None) -> Callable[[str], None]:
    """How control's run says a step, from its loop or a thread: as MATTER's report, worded of noun and again."""
    import asyncio

    from ..engine import report

    loop = asyncio.get_running_loop()

    def say(text: str) -> None:
        loop.call_soon_threadsafe(report.say, ctx, None, MATTER, worded(text, noun, again), "")

    return say


async def adopted_over(
    ctx: Context,
    home: paths.Home,
    controller: str,
    environ: Mapping[str, str],
    opened: Callable[[], Secret],
    *,
    say: Callable[[str], None],
    pool: Callable[[], Awaitable[None]] | None = None,
) -> tuple[int, str]:
    """The adopted machines machines.yml lists handed over to controller (card L20f, §16.11), the file sent first where
    the controller's copy is another (_relisted): each reached by the person's key (client/handing.py), scanned and
    proved by the controller's jobs, its marker written here, a stop refusing each not begun; pool (the pools' marks,
    a first run's) run once; one only a rebuild's export lists kept on the list, failed, until listed here (card L98).
    The status (J6's) and what is said."""
    import asyncio
    import contextlib

    from ..fleet import machines as listed_machines
    from ..fleet import paths, vaultkey
    from ..fleet import record as records
    from ..guest import keys
    from . import adopted
    from .client import handing

    folder = state.folder(home)
    pooled: list[bool] = []

    async def named() -> None:
        pooled.append(True)
        if pool is not None:
            await pool()

    try:
        listed = [each.name for each in await asyncio.to_thread(listed_machines.load, home, vms=())]
        sent = await asyncio.to_thread(_relisted, home, controller, environ)
        waiting = await asyncio.to_thread(_waiting, home)
        unlisted = await asyncio.to_thread(_unlisted, home, controller, [*listed, *waiting])
    except (listed_machines.Refused, Refused) as error:
        await named()
        why = one_line(str(error), 300).removeprefix("error: ").rstrip(".")
        filled = {"names": UNREAD_NAMES, "why": why, "control": Line("control", {}, host_flag="")}
        return EXITS["failed"], printer.said(ADOPTED_UNHANDED, filled)
    released = {each: Line("release", {"name": each}, host_flag="") for each in unlisted}
    gone = [printer.said(UNLISTED_NOW, {"name": each, "release": again}) for each, again in released.items()]
    gone = [part for part in (sent, *gone) if part]
    if not listed:
        await named()
        return EXITS["failed"] if waiting else EXITS["done"], " ".join(gone)
    public_line = (await asyncio.to_thread(recorded, folder) or {}).get("fleet_key")
    key = keys.parsed(public_line) if isinstance(public_line, str) else None
    if key is None:
        raise Refused(UNKEYED_FLEET.format(record=folder / RECORD))
    say((HANDING_ADOPTED if len(listed) > 1 else HANDING_ADOPTED_ONE).format(names=", ".join(listed)))
    try:
        held_record = await asyncio.to_thread(records.read, home)
        fleet_id = held_record.fleet if held_record is not None else ""
        client = await asyncio.to_thread(state.read, folder, controller)
        opened_key = await asyncio.to_thread(opened)
        async with handing.reaches(
            ctx, home, listed, key=key, fleet=fleet_id, controller=controller, vault_key=opened_key, environ=environ
        ) as overs:
            held = {each.name: each.held for each in overs}
            relayed = handing.Relayed(controller, client, paths.control_dir(environ), held)
            stop = partial(_stopped_before, ctx.stopping)
            plan = await adopted.planned(home, relayed, overs, stop)
            taking = adopted.locked(overs)

            @contextlib.asynccontextmanager
            async def lock(name: str) -> AsyncGenerator[object]:
                if ctx.stopping.is_set():
                    raise adopted.NotLocked(ADOPTED_STOPPED.format(name=name), EXITS["failed"])
                async with taking(name) as got:
                    yield got

            hook = named if pool is not None else None
            reader = probe_line(await asyncio.to_thread(recorded, folder))
            ended = await adopted.handed(home, plan, key, relayed, overs, say=say, pool=hook, lock=lock, reader=reader)
    except (
        adopted.Refused, handing.Unreached, handing.Reviewing, state.Unenrolled, vaultkey.Refused, paths.Refused,
        records.Refused,
    ) as error:  # fmt: skip
        if not pooled:
            await named()
        why = one_line(str(error), 300).removeprefix("error: ").rstrip(".")
        filled = {"names": ", ".join(listed), "why": why, "control": Line("control", {}, host_flag="")}
        unhanded = ADOPTED_UNHANDED if len(listed) > 1 else ADOPTED_UNHANDED_ONE
        return EXITS["failed"], " ".join([*gone, printer.said(unhanded, filled)])
    return ended.status, " ".join([*gone, *ended.said])


def _vms_left(left: Sequence[str], adopted: Sequence[str]) -> tuple[str, ...]:
    """The names on the hand-over's list left that adopted (machines.yml's names) holds not, compared as the record
    compares them (casefold; review 663's L2): the VMs a run again hands over."""
    names = {each.casefold() for each in adopted}
    return tuple(each for each in left if each.casefold() not in names)


def _stopped_before(stopping: Any, name: str) -> str | None:
    """What is said of name, a machine the run reaches no further once stopping is set (review 663's L3)."""
    return ADOPTED_STOPPED.format(name=name) if stopping.is_set() else None


def _unlisted(where: Any, controller: str, listed: Sequence[str]) -> tuple[str, ...]:
    """The machines the fleet's record, naming controller, still hands over to it that listed (machines.yml's) holds
    no longer, each taken off that list (_off; review 671's L2); none where the record names no controller yet."""
    from ..fleet import record as records

    try:
        found = records.read(where)
    except records.Refused as refusal:
        raise Refused(str(refusal)) from None
    held = found.handing_over if found is not None and found.controller == controller else None
    names = {each.casefold() for each in listed}
    gone = tuple(each for each in (held.machines if held is not None else ()) if each.casefold() not in names)
    for each in gone:
        _off(where, controller, each)
    return gone


async def _untaken(ctx: Context, folder: Path) -> tuple[str, ...]:
    """The VMs handed over and not taken yet (client/taken.py's untaken), their take's GOES_ON then NEXT STEPS' line
    of the run's own (card L43's finding 32): the run that leaves one ends failed, as one left to hand over does."""
    import asyncio

    from .client import taken

    left = await asyncio.to_thread(taken.untaken, folder)
    if left:
        ctx.emit("next", None, taken.goes_on(left), matter=MATTER)
    return left


def adopted_again(run: Any, home: paths.Home, held: FleetRecord, environ: Mapping[str, str]) -> int:
    """control at the computer whose record names its controller while it still hands adopted machines over (review
    663's H1): those machines handed over (adopted_over), then, where the list is empty, the VMs' take and the vault
    removed (client/taken.py, L19c's Q4) where the controller imported this computer's export (a rebuild's record
    keeps it: _take_kept). Its exit status; the vault opened by the current host's settings, or by the listed machines'
    where the fleet has no host's folder (card L71)."""
    import sys

    from .. import runs
    from ..engine import fleet as fleets
    from ..fleet import hosts, opened, overrides, paths
    from ..runs import textlog
    from .client import taken

    try:
        place = _place(dict(environ)) if hosts.Layout(home, environ).folders() else None
        alone = overrides.resolve(home, overrides.ADOPTED, {}, environ=environ) if place is None else {}
    except (paths.Refused, hosts.Refused, overrides.Refused, opened.Refused, ValueError) as error:
        return _refused(str(error))
    said: list[str] = []
    controller = held.controller

    async def body(ctx: Context) -> int:
        import asyncio

        from ..engine import report
        from ..fleet import record as records

        loop = asyncio.get_running_loop()

        def say(text: str) -> None:
            loop.call_soon_threadsafe(report.say, ctx, None, MATTER, text, "")

        alone_key = partial(fleets.alone_key, home, environ, alone, terminal=False)
        opener = partial(vault_key, place, environ) if place else alone_key
        try:
            status, text = await adopted_over(ctx, home, controller, environ, opener, say=say)
        except Refused as refusal:
            said.append(str(refusal))
            return EXITS["failed"]
        said.extend(part for part in (text,) if part)
        try:
            now = await asyncio.to_thread(records.read, home)
            client = await asyncio.to_thread(state.switch, home, now)
            kept = await asyncio.to_thread(recorded, client.folder) if client is not None else None
            if client is not None and (now is None or now.handing_over is None) and not (kept or {}).get("imported"):
                said.append(LISTED_WHOLE)
            elif client is not None and (now is None or now.handing_over is None):
                said.append(HANDED_WHOLE)
                _, lines = await asyncio.to_thread(
                    taken.take, client, paths.control_dir(environ), home, environ, err=sys.stderr
                )
                said.extend(lines)
                if await _untaken(ctx, client.folder):
                    return EXITS["failed"]
        except (records.Refused, state.Unenrolled, OSError, Refused) as error:
            said.append(UNTAKEN.format(why=one_line(str(error), 300).removeprefix("error: ")))
        return status

    draft = runs.Draft(
        paths.jobs_dir(home),
        "control",
        line("control", {}, refused=True, host_flag=""),
        place.host if place else "",
        [],
        {"kind": "terminal"},
        True,
        values={},
        logs=textlog.logs(home, run),
    )
    try:
        status = runs.run(draft, body)
    except Refused as refusal:
        return _refused(str(refusal))
    for each in said:
        print(each, file=sys.stderr if status else sys.stdout)
    return status


@dataclass
class Where:
    """Where control's half after the controller answers runs (card L60, §16.11): the fleet's home, its Proxmox hosts
    the current one first (none for a fleet with none, card L20g), the environment, the vault's key as it is opened,
    the hosts' logins the Proxmox part made, by host, which the last step takes before it signs in again, whether the
    current host holds the controller, whose calls it checks there whole (not for control --on, card L20h), and the
    files of the hosts a rebuild adds, which its restore folds into the export's folder (rebuilt.added, review 714)."""

    home: paths.Home
    every: tuple[_Place, ...]
    environ: Mapping[str, str]
    key: Callable[[], Secret]
    logins: dict[str, Any]
    holds: bool = True
    added: Mapping[str, bytes] = field(default_factory=dict)

    @property
    def place(self) -> _Place | None:
        """The current Proxmox host's place; None where the fleet has none."""
        return self.every[0] if self.every else None


@dataclass
class Half:
    """What control's half after the controller answers takes from its run (card L60): the run's context, where it
    runs, the plan, the state folder, ssh's program, the run's values and what it says, the fleet's record, a rebuild's
    parts (restoring, rebuild_of, freed), the passphrases typed, the body's own list, which its export adds to, how its
    words name the machine and the run again (worded: control --on's, card L20g), and closed[0], true once the last
    step's HAND answered (control --on's OPEN, review 722's L6)."""

    ctx: Context
    where: Where
    plan: Plan
    folder: Path
    program: str
    values: Mapping[str, object]
    said: list[str]
    fleet_record: FleetRecord
    restoring: Restored | None
    rebuild_of: Rebuilding | None
    freed: str | None
    sealed_with: list[Secret]
    noun: str = VM_NOUN
    again: Line | None = None
    closed: list[bool] = field(default_factory=lambda: [False])


@dataclass(frozen=True)
class Halves:
    """The steps of control's half its Proxmox part calls (card L60): say, an export's to-do kept apart, the half once
    the controller answers, and the last step sent again to the controller a record hands over to."""

    say: Callable[[str], None]
    kept_apart: Callable[[object, Sequence[str]], None]
    answered: Callable[[routes.Way, Secret, dict[str, str], Mapping[str, object]], Awaitable[int]]
    rehanded: Callable[[str], Awaitable[int]]


def worded(text: str, noun: str = VM_NOUN, again: Line | None = None, signed: bool = False, name: str = "") -> str:
    """text, one of control's sentences, as control --on says it (review 687's L2): the control VM named as noun (the
    control VM name as the controller name on noun, review 699's L1), a run of control again as again's line
    (adopted.py's own line too, card L20i), no VMID, and no administrator's login but where the run signs in to a host
    (signed, card L20h); text where noun is VM_NOUN."""
    if noun == VM_NOUN or again is None:
        return text
    named = [(f"The control VM {name}", f"The controller {name} on {noun}")] if name else []
    named += [(f"the control VM {name}", f"the controller {name} on {noun}")] if name else []
    spoken = printer.said("{control}", {"control": Line("control", {}, host_flag="")})
    pairs = [*named, ("The control VM", noun[:1].upper() + noun[1:]), ("the control VM", noun), (" (VMID 0)", "")]
    pairs += [(f"{spoken} run again", "{line} run again"), (f"{spoken} goes on", "{line} goes on")]
    pairs += [(" (VMID None)", ""), ("control run again", "{line} run again")]
    pairs += [("run control again", "run {line} again"), ("control's run again", "{line} run again")]
    pairs += [] if signed else [("the administrator's login or the yes", "the yes")]
    sentence = text.replace("{", "{{").replace("}", "}}")
    for old, new in pairs:
        sentence = sentence.replace(old, new)
    return printer.said(sentence, {"line": again})


def _half(half: Half) -> Halves:
    """control's half after the controller answers (card L60, §16.11), its steps bound to half: the release, the
    secrets, the tailnet, this computer enrolled and the last step, at half's where (no Proxmox host for --on)."""
    import asyncio
    import contextlib
    import sys

    from ..engine import fleet, init_api, template
    from ..engine import init as engine_init
    from ..fleet import export as exports
    from ..fleet import machines as listed_machines
    from ..fleet import mark as marks
    from ..fleet import overrides, paths, sealed
    from ..fleet import record as records
    from ..guest import signin
    from ..pve import outside
    from ..pve.answers import ProxmoxError
    from ..runs import ask
    from ..secret import Secret as Hidden
    from ..vendors.transport import TransportError
    from . import handover, machines, rebuilt
    from .client import saves as client_saves

    ctx, at_fleet, plan, folder, program = half.ctx, half.where, half.plan, half.folder, half.program
    values, said, fleet_record, environ = half.values, half.said, half.fleet_record, half.where.environ
    restoring, rebuild_of, freed = half.restoring, half.rebuild_of, half.freed
    sealed_with, home, logins = half.sealed_with, at_fleet.home, at_fleet.logins
    adopted_ends: list[int] = []
    loop = asyncio.get_running_loop()
    say = sayer(ctx, half.noun, half.again)

    def kept_apart(target: object, unkeyed: Sequence[str]) -> None:
        ctx.emit("next", None, EXPORTED.format(target=target), matter="fleet")
        ctx.emit("next", None, " ".join(unkeyed), matter="route")

    async def stored(way: routes.Way, typed: Hidden, secrets: dict[str, str]) -> str:
        request = {"passphrase": typed.reveal(), "machine": plan.tpm, "secrets": secrets}
        say("Making the key holder's store on the control VM, and giving it each host's two tokens.")
        await asyncio.to_thread(_storing, folder)
        answer = await handed(ctx.job, folder, plan, handover.STORE, request, way, program)
        await asyncio.to_thread(_keyed, folder, answer.get("public"))
        return one_line(str(answer["said"]), 300)

    async def restored(way: routes.Way, typed: Hidden, secrets: dict[str, str], found: Restored) -> str:
        device, computer = ("", "") if rebuild_of is None else (rebuild_of.device, rebuild_of.computer)
        request = {"passphrase": typed.reveal(), "machine": plan.tpm, "secrets": secrets, "device": device}
        request["controller"] = fleet_record.controller
        request["computer"] = computer
        sized, tail = rebuilt.framed(request, found, at_fleet.added)
        say(
            "Loading the export's key holder's store, the service's store and the fleet's folder on the control VM, in"
            " that order."
        )
        await asyncio.to_thread(_storing, folder)
        answer = await handed(ctx.job, folder, plan, handover.RESTORE, sized, way, program, INSTALL_MOST, tail=tail)
        await asyncio.to_thread(_keyed, folder, answer.get("public"))
        await asyncio.to_thread(_listed_taken, folder, rebuilt.listed(found.folder))
        return one_line(str(answer["said"]), 300)

    async def joined(way: routes.Way) -> dict[str, Any] | None:
        serve = worded(HTTPS_ASKED.format(name=plan.name), half.noun, half.again)
        if await ask.ask(ctx, serve, "no", ("yes", "no")) != "yes":
            said.append(UNSERVED)
            ctx.decline(UNSERVED)
            return None
        hostname = plan.name if freed is None else freed.partition(".")[0]
        request: dict[str, object] = {"key": None, "hostname": hostname, "https": True}
        request |= {} if freed is None else {handover.FREED: freed}
        answer = await handed(ctx.job, folder, plan, handover.TAILNET, request, way, program)
        if answer.get("joined") is not True:
            plain = await _hidden(ctx, worded(TAILNET_KEY, half.noun, half.again), "auth_key", KEY_REFUSED)
            if not plain:
                said.append(UNKEYED)
                return None
            say(f"Joining the control VM to the tailnet as {hostname}, and serving its page there.")
            answer = await handed(ctx.job, folder, plan, handover.TAILNET, {**request, "key": plain}, way, program)
        return answer

    async def enrolled(answer: Mapping[str, Any]) -> tuple[Mapping[str, Any], str, str]:
        from ..fleet.record import new_id

        dialled, address = reached_at(answer)
        kept = await asyncio.to_thread(client_kept, folder)
        controller, device = kept if kept is not None else (new_id(), device_name())
        public = await asyncio.to_thread(client_key, folder)
        await asyncio.to_thread(client_written, folder, controller, address, device)
        await asyncio.to_thread(named, folder, plan.ip, controller)
        try:
            state.read(folder, controller)
        except state.Unenrolled as unenrolled:
            raise Refused(UNCLIENTED.format(folder=folder, why=str(unenrolled))) from None
        say(f"Enrolling this computer as the controller's device {device}, over the tailnet from its own node.")
        request = {"device": device, "key": public}
        lost = UNTAILED.replace("{at}", dialled)
        found = await handed(ctx.job, folder, plan, handover.COMPUTER, request, None, program, at=dialled, lost=lost)
        return found, dialled, controller

    async def reached(answer: Mapping[str, Any]) -> tuple[str, str]:
        dialled, address = reached_at(answer)
        kept = await asyncio.to_thread(client_kept, folder)
        if kept is None:
            raise Refused(UNCLIENTED.format(folder=folder, why=f"{state.FILE} is not there"))
        await asyncio.to_thread(client_written, folder, kept[0], address, kept[1])
        await asyncio.to_thread(named, folder, plan.ip, kept[0])
        return dialled, kept[0]

    async def over(
        dialled: str, step: str, request: Mapping[str, object], most: float = HANDOVER_MOST, tail: bytes = b""
    ) -> dict[str, Any]:
        lost = UNTAILED.replace("{at}", dialled)
        return await handed(ctx.job, folder, plan, step, request, None, program, most, at=dialled, lost=lost, tail=tail)

    async def imported(at: str, controller: str) -> str:
        import hashlib

        from ..fleet import importing

        kept = await asyncio.to_thread(recorded, folder) or {}
        if await asyncio.to_thread(_imported_now, home, kept):
            return IMPORTED_ALREADY
        export, renewed = kept.get("export"), ""
        if why := await asyncio.to_thread(_export_stale, home, kept):
            export, renewed = await export_again(kept, why)
        if not isinstance(export, str) or not os.path.isfile(export):
            return UNIMPORTED.format(export=export or "none")
        try:
            data = await asyncio.to_thread(importing.source, Path(export))
        except importing.Refused as refusal:
            raise Refused(str(refusal)) from None
        digest = hashlib.sha256(data).hexdigest()
        request = {"digest": digest, "export": len(data), "passphrase": None, "controller": controller}
        say(IMPORTING)
        typed = sealed_with[0].reveal() if sealed_with else None
        answer = await over(at, handover.IMPORT, {**request, "passphrase": typed}, INSTALL_MOST, tail=data)
        if answer.get("asked") and typed is None:
            plain = await _hidden(ctx, EXPORT_ASK, "password", PASSPHRASE_REFUSED)
            if not plain:
                raise Refused(IMPORT_UNOPENED)
            sealed_with.append(Hidden(plain))
            answer = await over(at, handover.IMPORT, {**request, "passphrase": plain}, INSTALL_MOST, tail=data)
        if answer.get("asked"):
            raise Refused(IMPORT_UNOPENED)
        await asyncio.to_thread(_imported, folder, request["digest"])
        return " ".join(part for part in (renewed, one_line(str(answer["said"]), 300)) if part)

    async def export_again(kept: Mapping[str, Any], why: str) -> tuple[str, str]:
        target = await asyncio.to_thread(_unused, export_target(fleet_record.fleet))
        try:
            await asyncio.to_thread(exports.checked, home, target)
        except exports.Refused as refusal:
            why = one_line(str(refusal), None).removeprefix("error: ")
            raise Refused(EXPORT_AGAIN_REFUSED.format(why=why)) from None
        sealing = sealed_with[0] if sealed_with else None
        if sealing is None:
            typed = await _passphrase(ctx, EXPORT_ASK, EXPORT_AGAIN, (EXPORT_RETYPED, EXPORT_RETYPED))
            if isinstance(typed, str):
                raise Refused(typed)
            sealed_with.append(typed)
            sealing = typed
        say(f"Writing the fleet's export again to {target}, as the one kept {why}.")
        key = await asyncio.to_thread(at_fleet.key)
        listed = await asyncio.to_thread(_listed_digest, home)
        _, vault, unkeyed = await asyncio.to_thread(
            exported, home, key, target, sealing, folder, kept, EXPORT_AGAIN_REFUSED, environ
        )
        await asyncio.to_thread(_export_kept, folder, vault, listed)
        kept_apart(target, unkeyed)
        earlier = kept.get("export") or "none"
        renewed = EXPORT_RENEWED.format(earlier=earlier, why=why, target=target)
        return os.fspath(target), " ".join([renewed, *unkeyed])

    async def took(controller: str) -> str:
        from .client import taken

        try:
            held = await asyncio.to_thread(records.read, home)
            client = await asyncio.to_thread(state.switch, home, held)
            if client is None:
                return UNTAKEN.format(why=f"the fleet's record names no controller {controller}.")
            control_dir = paths.control_dir(environ)
            _, lines = await asyncio.to_thread(taken.take, client, control_dir, home, environ, err=sys.stderr)
            if await _untaken(ctx, client.folder):
                adopted_ends.append(EXITS["failed"])
        except (records.Refused, state.Unenrolled, OSError) as error:
            return UNTAKEN.format(why=one_line(str(error), 300).removeprefix("error: "))
        return " ".join(lines)

    async def renamed(dialled: str, tailnet: Mapping[str, Any]) -> tuple[str, str]:
        from .service.main import NAME as FULL_NAME

        name = tailnet.get("name")
        if not (isinstance(name, str) and FULL_NAME.fullmatch(name)):
            raise Refused(UNNAMED)
        say(f"Naming the controller {name} on the control VM, so that its page and passkeys answer there.")
        request = {"name": name, "agents": BRIDGE, "address": plan.ip}
        return name, one_line(str((await over(dialled, handover.NAME, request, INSTALL_MOST))["said"]), 300)

    async def administered(where: _Place) -> Administrator:
        login = logins.pop(where.host, None)
        here = where is at_fleet.place and at_fleet.holds
        try:
            why = "" if login is None else await asyncio.to_thread(renewed, login)
        except BaseException:
            if login is not None:
                login.admin.close()
            raise
        if login is not None and why:
            login.admin.close()
            login = None
            say(EXPIRED.format(host=where.host, why=why))
        elif login is None and not here:
            say(SIGNING_IN.format(host=where.host))
        try:
            login = login or await init_api.signed_in(
                engine_init._Asking(ctx), where.url, where.pinned, where.through, where.address
            )
        except engine_init.Refused as refusal:
            why = refusal.sentence.removeprefix("error: ").partition(": nothing was made on ")[0]
            raise Refused(LOGIN_LOST.format(host=where.host, why=why, name=plan.name)) from None
        if login is None:
            raise Refused(UNMARKED.format(host=where.host))
        try:
            missing = await asyncio.to_thread(lacking, login.admin, None if here else ELSEWHERE_CALLS)
        except BaseException:
            login.admin.close()
            raise
        if missing:
            login.admin.close()
            calls = CALLS_HERE if here else CALLS_ELSEWHERE
            lacked = {"who": login.who, "privileges": ", ".join(missing), "host": where.host, "calls": calls}
            raise Refused(LACKING_MARK.format(**lacked))
        return login.admin

    async def pool_marked(admin: Administrator, where: _Place, controller: str, write: bool) -> None:
        mark, pool = marks.Mark(fleet_record.fleet, controller), str(where.settings["proxmox_pool"])
        try:
            await asyncio.to_thread(outside.pool_marked, admin, pool, partial(marks.named, mark), write)
        except marks.Refused as refusal:
            why = one_line(str(refusal), 300).removeprefix("error: ")
            raise Refused(MARK_REFUSED.format(pool=pool, host=where.host, controller=controller, why=why)) from None

    async def vms_handed(admins: Sequence[Administrator], controller: str, before: bool) -> str:
        from ..guest import keys

        kept = await asyncio.to_thread(recorded, folder)
        public_line = (kept or {}).get("fleet_key")
        key = keys.parsed(public_line) if isinstance(public_line, str) else None
        if key is None:
            raise Refused(UNKEYED_FLEET.format(record=folder / RECORD))
        held = await asyncio.to_thread(records.read, home)
        left = held.handing_over.machines if before and held and held.handing_over else ()
        adopted_now = await asyncio.to_thread(listed_machines.load, home, vms=())
        left = _vms_left(left, [each.name for each in adopted_now])
        if left and not at_fleet.every:
            unhosted = UNHOSTED_LEFT if len(left) > 1 else UNHOSTED_LEFT_ONE
            raise Refused(unhosted.format(record=records.path(home), names=", ".join(left)))
        told: list[str] = []
        here: set[str] = set()
        try:
            with contextlib.ExitStack() as opened_hosts:
                engines = [
                    opened_hosts.enter_context(await asyncio.to_thread(engine_host, each, environ))
                    for each in at_fleet.every
                ]
                while True:
                    done_ids = set((await asyncio.to_thread(recorded, folder) or {}).get("handed", []))
                    found = await asyncio.to_thread(machines.every, engines, machines.STAYS, done_ids)
                    fresh = machines.missing([each for one in found for each in one], done_ids, left)
                    left = (*left, *(each for each in fresh if each.casefold() not in here))
                    probe = probe_line(kept)
                    await asyncio.to_thread(_marked, home, controller, False, left, f"{key.type} {key.data}", probe)
                    if not left:
                        break
                    say(f"Handing the fleet's VMs over, one at a time: {', '.join(left)}.")
                    for engine, admin, names_here in zip(engines, admins, machines.split(found, left), strict=True):
                        told += await machines.handed(
                            ctx,
                            engine,
                            admin,
                            names_here,
                            key,
                            fleet_id=fleet_record.fleet,
                            controller=controller,
                            done=partial(_handed, folder, home, controller),
                            reader=probe,
                        )
                    here |= {name.casefold() for name in left}
                    left = ()
        except machines.Refused as refusal:
            raise Refused(str(refusal)) from None
        except (fleet.Refused, overrides.Refused, sealed.Refused, paths.Refused) as error:
            raise Refused(MARK_LOST.format(why=one_line(str(error), 300).removeprefix("error: "))) from None
        return " ".join(told)

    async def adopted_handed(controller: str, pool: Callable[[], Awaitable[None]] | None) -> str:
        opened = at_fleet.key
        status, text = await adopted_over(ctx, home, controller, environ, opened, say=say, pool=pool)
        adopted_ends.append(status)
        return text

    def ended_as() -> int:
        failing = (EXITS["failed"], EXITS["machine_refused"])
        return next((each for each in failing if each in adopted_ends), EXITS["done"])

    reproved: list[Sequence[str]] = [(), ()]

    async def last(at: str, full: str, controller: str, before: bool) -> str:
        kept_hosts = _hosts_kept(await asyncio.to_thread(recorded, folder))
        changed = _hosts_changed(kept_hosts, _hosts_of(at_fleet.every))
        if refused := _changes_said(changed, HOST_GONE):
            raise Refused(HOSTS_CHANGED.format(kept=", ".join(kept_hosts), changed=refused))
        left = _left_behind(changed)
        if before:
            await asyncio.to_thread(held_key, folder)
        imported_said = "" if restoring is not None or before else await imported(at, controller)
        adopted_said = ""
        if not logins and at_fleet.every:
            say("Signing in as the host's administrator: the last step names the controller in the pool's mark.")
        admins: list[Administrator] = []
        try:
            for each in at_fleet.every:
                admins.append(await administered(each))
            for each, admin in zip(at_fleet.every, admins, strict=True):
                await pool_marked(admin, each, controller, False)
            vms_said = "" if restoring is not None else await vms_handed(admins, controller, before)
            say("Handing the controller over in this last ssh: the agents' bridge named, the bootstrap key closed.")
            try:
                answer = await over(at, handover.HAND, {"name": full, "address": plan.ip}, INSTALL_MOST)
            except Unanswered as refusal:
                from ..guest.remote import WANTS_A_PASSWORD

                ruled = WANTS_A_PASSWORD.search(str(refusal))
                gone = KEY_GONE if DENIED in str(refusal) else RULE_GONE if ruled else ""
                if not (before and gone):
                    raise
                answer = {"said": gone}
            half.closed[0] = True

            async def pools_named() -> None:
                for each, admin in zip(at_fleet.every, admins, strict=True):
                    pool = each.settings["proxmox_pool"]
                    say(f"Naming the controller {controller} in {each.host}'s pool {pool}'s mark.")
                    await pool_marked(admin, each, controller, True)

            if restoring is None:
                adopted_said = await adopted_handed(controller, pools_named if at_fleet.every else None)
            else:
                await pools_named()
        except (ProxmoxError, TransportError) as error:
            raise Refused(MARK_LOST.format(why=one_line(str(error), 300))) from None
        finally:
            for admin in admins:
                admin.close()
        if restoring is None:
            await asyncio.to_thread(_marked, home, controller, True)
        else:
            owed = await asyncio.to_thread(_owed, home)
            theirs = _theirs(home, restoring.folder, owed)
            await asyncio.to_thread(_theirs_kept, folder, theirs)
            await asyncio.to_thread(_marked, home, controller, True, (*owed, *theirs))
            reproved[:] = [owed, theirs]
            adopted_said = _reproving(*reproved)
        await asyncio.to_thread(forget_key, folder)
        taken_said = "" if restoring is not None else await took(controller)
        forgotten = FORGOTTEN if half.noun == VM_NOUN else FORGOTTEN_ON
        told = (left, imported_said, vms_said, one_line(str(answer["said"]), 300), adopted_said, forgotten)
        told = (*told, taken_said)
        return " ".join(part for part in told if part)

    def recorded_said(controller: str) -> str:
        sync = Line("control", {"word": "sync"}, host_flag="")
        return printer.said(RECORDED, {"file": records.path(home), "controller": controller, "sync": sync})

    async def rehanded(handing: str) -> int:
        ctx.emit("stage", None, template.STAGE, outcome="skipped")
        try:
            kept = await asyncio.to_thread(prepared, folder, plan)
            earlier = (kept or {}).get("export")
            there = isinstance(earlier, str) and os.path.lexists(earlier)
            if there:
                ctx.emit("next", None, EXPORT_KEPT.format(target=earlier), matter="fleet")
            client = await asyncio.to_thread(client_kept, folder)
            if client is None or client[0] != handing:
                named = {"file": records.path(home), "handing": handing, "folder": folder / state.FILE}
                raise Refused(ELSEWHERE.format(**named, kept=client[0] if client else "none"))
            full = await asyncio.to_thread(client_name, folder)
            handed_said = await last(full, full, handing, before=True)
        except Refused as refusal:
            said.append(str(refusal))
            return EXITS["failed"]
        except OSError as error:
            why = one_line(f"{error.filename or folder}: {error.strerror or error}", 300)
            said.append(UNREACHED.format(why=why))
            return EXITS["failed"]
        vmid = (kept or {}).get("vmid")
        filled = {"name": plan.name, "vmid": vmid, "handed": handed_said, "recorded": recorded_said(handing)}
        filled["exported"] = f"{EXPORT_KEPT.format(target=earlier)} " if there else ""
        again = KEY_GONE in handed_said or RULE_GONE in handed_said
        said.append(printer.said(REHANDED if again else NOW_HANDED, filled))
        return ended_as()

    async def approved(dialled: str, device: str, approvers: int, waits: int, refused: str) -> str:
        for _ in range(waits):
            request = {"device": device, "approvers": approvers, "seconds": WAIT_STEP}
            answer = await over(dialled, handover.APPROVERS, request)
            if answer.get("done") is True:
                return one_line(str(answer["said"]), 300)
        raise Refused(refused)

    async def passkeyed(dialled: str, device: str, node: str) -> tuple[str, str]:
        answer = await over(dialled, handover.PASSKEY, {"device": device, "node": node})
        if answer.get("signed") is not True:
            link, code = answer.get("link"), answer.get("code")
            if not (isinstance(link, str) and isinstance(code, str)):
                raise Refused(HANDOVER_LOST.format(why="its passkey answer named no link"))
            linked = LINKED.format(code=one_line(code, 20), link=one_line(link, 300))
            road = "" if signin.opener(link, os.environ) else f"{headless(link, device, plan.name)}\n"
            if await asked(LINK_ASKED, "the passkey's link", Hidden(road + linked), enter="yes") != "yes":
                ctx.decline(UNLINKED)
                raise Refused(UNLINKED)
            unpasskeyed = UNPASSKEYED.format(device=device)
            answer = {"said": await approved(dialled, device, 1, PASSKEY_WAITS, unpasskeyed)}
        first = one_line(str(answer["said"]), 300)
        request = {"device": device, "approvers": 2, "seconds": 0}
        second = await over(dialled, handover.APPROVERS, request)
        if second.get("done") is True:
            return first, one_line(str(second["said"]), 300)
        say(SECOND)
        return first, await approved(dialled, device, 2, SECOND_WAITS, UNAPPROVED)

    async def recovered(dialled: str, device: str) -> str:
        computer = await asyncio.to_thread(client_saves.ensured, folder)
        answer = await over(dialled, handover.SAVES, {"computer": computer, "recovery": None, "device": device})
        if answer.get("kept") is not True:
            key, recovery = client_saves.minted()
            shown = Hidden(RECOVERY_SHOWN.format(key=key))
            if await asked(RECOVERY_ASKED, "the recovery key", shown) != "yes":
                ctx.decline(UNRECOVERED)
                raise Refused(UNRECOVERED)
            answer = await over(dialled, handover.SAVES, {"computer": computer, "recovery": recovery, "device": device})
            if answer.get("kept") is not True:
                raise Refused(UNKEPT.format(said=one_line(str(answer.get("said")), 300)))
        return one_line(str(answer["said"]), 300)

    async def asked(question: str, what: str, shown: Hidden, enter: str = "") -> object:
        try:
            return await ask.ask(ctx, question, "no", ("yes", "no"), shown=shown, enter=enter)
        except ask.Unshown as unshown:
            raise Refused(UNSHOWN.format(what=what, why=unshown)) from None

    async def answered(way: routes.Way, typed: Hidden, secrets: dict[str, str], head: Mapping[str, object]) -> int:
        """The half of control after the controller is made and its bootstrap account answers (card L20g's cut): the
        release installed over way, the secrets stored, the tailnet joined, this computer enrolled, and the last
        step; head names the controller's name, VMID, address, folder and export said."""
        try:
            why = await way.ready()
            if why:
                said.append(UNREACHED.format(why=f"{one_line(why, 300)}, so the control VM was not reached"))
                return EXITS["failed"]
            say("Installing this program's release on the control VM over the bootstrap account's SSH.")
            put = await installed(ctx.job, folder, plan, way, ssh=program)
            if restoring is not None:
                kept_said = await restored(way, typed, secrets, restoring)
            else:
                kept_said = await stored(way, typed, secrets)
            tailnet = await joined(way)
            if tailnet is None:
                return EXITS["refused"]
            await asyncio.to_thread(_tailnet_kept, folder, tailnet)
            joined_said = one_line(str(tailnet["said"]), 300)
            if restoring is not None:
                dialled, controller = await reached(tailnet)
                repinned = await asyncio.to_thread(rebuilt.repinned, folder)
                full, named_said = await renamed(dialled, tailnet)
                await asyncio.to_thread(_last_sent, folder)
                handed_said = await last(dialled, full, controller, before=False)
                await asyncio.to_thread(_rebuilt, folder)
                filled = {"controller": controller, **head, "file": values[rebuilt.REBUILD]}
                filled |= {"installed": put, "restored": kept_said}
                filled |= {"joined": joined_said, "named": named_said, "handed": handed_said}
                filled |= {"repinned": rebuilt.repinned_said(repinned, folder)}
                filled |= {"reviewed": Line("control", {"word": "reviewed"}, host_flag="")}
                said.append(printer.said(rebuilt.REBUILT, {**filled, "recorded": recorded_said(controller)}))
                todos = {"vm": _reviewed_next(filled, *reproved), "github": rebuilt.SIGNED_OUT}
                for matter, todo in todos.items():
                    loop.call_soon_threadsafe(partial(ctx.emit, "next", None, todo, matter=matter))
                return EXITS["done"]
            computer, dialled, controller = await enrolled(tailnet)
            device, node = computer_device(computer)
            full, named_said = await renamed(dialled, tailnet)
            passkey_said, approvers_said = await passkeyed(dialled, device, node)
            saves_said = await recovered(dialled, device)
            handed_said = await last(dialled, full, controller, before=False)
        except client_saves.Failed as failed:
            said.append(f"error: {failed}: what was made stays, and control run again goes on")
            return EXITS["failed"]
        except Refused as refusal:
            said.append(str(refusal))
            return EXITS["refused" if str(refusal) in (UNLINKED, UNRECOVERED) else "failed"]
        except OSError as error:
            why = one_line(f"{error.filename or folder}: {error.strerror or error}", 300)
            said.append(UNREACHED.format(why=why))
            return EXITS["failed"]
        filled: dict[str, object] = {**head}
        filled |= {
            "installed": put,
            "stored": kept_said,
            "joined": joined_said,
            "enrolled": one_line(str(computer["said"]), 300),
            "named": named_said,
            "passkey": passkey_said,
            "approvers": approvers_said,
            "saves": saves_said,
            "handed": handed_said,
            "recorded": recorded_said(controller),
        }
        said.append(printer.said(HANDED if head.get("vmid") is not None else HANDED_ON, filled))
        return ended_as()

    return Halves(say, kept_apart, answered, rehanded)


def control(run: Any, **values: object) -> int:
    """control's handler (words.py's row) where the fleet names no controller: under the fleet's lock, every host's
    login and privileges, the template judged, the yes, the export of a fleet with machines, the control VM made, the
    release, store and tailnet, this computer enrolled; then as the administrator the record handing over, the hand ssh,
    every pool mark then the record naming the controller, the key removed (§16.11). A record handing over sends the
    last step alone (client/control.py's later words); --retire goes to retire_run.py. The exit status."""
    import sys

    from .. import runs
    from ..fleet import export as exports
    from ..fleet import hosts, opened, overrides, paths, sealed
    from ..fleet import record as records
    from ..runs import ask, textlog
    from . import rebuilt
    from .client import control as later

    if values.get("retire") is True or values.get("give_up") is True:
        from . import retire_run

        try:
            home = paths.home(PROGRAM_ROOT, os.environ)
        except paths.Refused as refused:
            return _refused(str(refused))
        return retire_run.control(run, home, values, os.environ)
    rebuilding = values.get(rebuilt.REBUILD) not in (None, "")
    if rebuilding and any(values.get(field) not in (None, False, "") for field in rebuilt.OTHERS):
        return _refused(rebuilt.ALONE)
    if any(
        values.get(field) not in (None, False, "")
        for field in (*later.FIELDS, later.JOIN, later.APPROVE, later.REPLACE)
    ):
        return later.computer(run, **values)
    if values.get("on") not in (None, ""):
        from . import on

        return on.control(run, values, os.environ, PROGRAM_ROOT)
    try:
        address, gateway, nameserver, name, tpm = given(values)
    except Refused as refusal:
        return _refused(str(refusal))
    if ask.terminal() is None:
        return _refused(NO_TERMINAL)
    try:
        released(PROGRAM_ROOT)
    except Refused as refusal:
        return _refused(str(refusal))
    try:
        every = places(os.environ)
    except (paths.Refused, hosts.Refused, overrides.Refused, opened.Refused, ValueError) as error:
        return _refused(str(error))
    place, others = every[0], every[1:]
    if taken := audit_taken(every):
        return _refused(taken)
    plan = Plan(
        host=place.host,
        node=str(place.settings["proxmox_node"]),
        template=int(str(place.settings["proxmox_template_vmid"])),
        pool=str(place.settings["proxmox_pool"]),
        storage=str(place.settings["proxmox_storage"]),
        disk=str(place.settings["proxmox_vm_disk"]),
        name=name,
        address=address,
        gateway=gateway,
        nameserver=nameserver,
        tpm=tpm,
    )
    folder = state.folder(place.home)
    try:
        fleet_record = records.read(place.home)
    except records.Refused as refused:
        return _refused(str(refused))
    if fleet_record is None:
        filled = {"file": records.path(place.home), "init": Line("init", {}, host_flag="")}
        return _refused(printer.said(UNRECORDED, filled))
    handing = fleet_record.handing_over
    if handing is None and not rebuilding and (unnoded := noded()):
        return _refused(unnoded)
    restoring, again_run, freed, rebuild_of = None, False, None, cast("Rebuilding | None", None)
    if rebuilding:
        try:
            export = values[rebuilt.REBUILD]
            rebuild_of = _rebuilding(place.home, fleet_record, folder, export)
        except (rebuilt.Refused, Refused) as refusal:
            return _refused(str(refusal))
        restoring, again_run, freed = rebuild_of.found, rebuild_of.again, rebuild_of.freed
    since = _hosts_changed(rebuild_of.old.hosts, _hosts_of(every)) if rebuild_of and rebuild_of.old.hosts else {}
    if moved_since := [name for name, how in since.items() if how == HOST_MOVED]:
        return _refused(REBUILD_MOVED.format(hosts=", ".join(moved_since)))
    if not ask.shows() and (handing is None or rebuilding):
        return _refused(NO_SCREEN)
    said: list[str] = []
    program = str(place.values["ssh_executable"].value or SSH)
    machine = (f"the control VM {plan.name}", plan.ip, names.BOOTSTRAP, program, PORT)
    environ = dict(os.environ)
    again = Line("control", {key: value for key, value in values.items() if value not in (None, False)}, host_flag="")
    logins: dict[str, Any] = {}

    async def body(ctx: Context) -> int:
        try:
            status = await worked(ctx)
        finally:
            for login in logins.values():
                login.admin.close()
        for each in said if status else ():
            print(each, file=sys.stderr, flush=True)
            textlog.note(ctx.job, each)
        if status:
            said.clear()
        return status

    async def worked(ctx: Context) -> int:
        nonlocal every, others
        import asyncio
        import contextlib

        from ..engine import init as engine_init
        from ..engine import init_api, routes, template
        from ..fleet import machines as listed_machines
        from ..pve import outside
        from ..pve.answers import ProxmoxError
        from ..runs import live
        from ..runs.stages import Declared
        from ..secret import Secret as Hidden
        from ..vendors.transport import TransportError
        from . import machines

        sealed_with: list[Hidden] = []
        counted = getattr(run, "verbosity", 0)
        drawn = Declared("control", template.DECLARED.stages)
        live.Live(ctx.job, drawn, sys.stdout, verbosity=counted if type(counted) is int else 0, cancelled=ctx.cancelled)

        at_fleet = Where(place.home, every, environ, partial(vault_key, place, environ), logins)
        half = Half(
            ctx, at_fleet, plan, folder, program, values, said, fleet_record, restoring, rebuild_of, freed,
            sealed_with,
        )  # fmt: skip
        halves = _half(half)
        say, kept_apart, answered, rehanded = halves.say, halves.kept_apart, halves.answered, halves.rehanded

        async def kept_plan() -> tuple[dict[str, Any] | None, tuple[Mapping[str, Any], Administrator] | None]:
            removing = None
            try:
                return await asyncio.to_thread(prepared, folder, plan), None
            except Differs as differs:
                if values.get("replan") is not True:
                    kept, given_now = _described(differs.kept), _described(plan.kept)
                    filled = {"record": folder / RECORD, "vmid": differs.kept["vmid"], "kept": kept, "given": given_now}
                    if await ask.ask(ctx, REPLAN_ASKED.format(**filled), "no", ("yes", "no")) != "yes":
                        replan = Line("control", {**again.values, "replan": True}, host_flag="")
                        raise Refused(printer.said(REPLAN_NAMED, {"refused": str(differs), "line": replan})) from None
                host = str(differs.kept["host"])
                kept_login = logins.get(host)
                admin = None if kept_login is None else kept_login.admin
                made = await asyncio.to_thread(replanned, admin, folder, differs.kept, _Waits(stop=ctx.stopping))
                if made is not None and kept_login is not None:
                    there = kept_login.admin
                    missing: list[str] = []
                    if host != place.host:
                        missing = await asyncio.to_thread(lacking, there, *REMOVE_CALLS)
                    if missing:
                        lacked = {"who": kept_login.who, "privileges": ", ".join(missing), "host": host}
                        raise Refused(LACKING.format(**lacked, calls=CALLS_REMOVE)) from None
                    filled = {"record": folder / RECORD, **{key: differs.kept[key] for key in ("vmid", "name", "host")}}
                    if await ask.ask(ctx, REMOVE_ASKED.format(**filled), "no", ("yes", "no")) != "yes":
                        raise Refused(printer.said(UNREMOVED, {**filled, "line": _line(differs.kept)})) from None
                    removing = (differs.kept, there)
                earlier = differs.kept.get("export")
                exported_there = isinstance(earlier, str) and os.path.lexists(earlier)
                left = EXPORT_LEFT.format(target=earlier) if exported_there else ""
                say(REPLANNED.format(record=folder / RECORD, export=left))
            return None, removing

        def stage_refused(refusal: template.Refused) -> str:
            why = one_line(str(refusal), None).removeprefix("error: ")
            ours = printer.said("{line}", {"line": again})
            return f"error: {why}" if ours in why else printer.said(STAGE_AGAIN, {"why": why, "line": again})

        left_out = list((await asyncio.to_thread(recorded, folder) or {}).get("behind", [])) if again_run else []
        others = tuple(each for each in others if each.host not in left_out)
        every = (place, *others)
        at_fleet.every = every
        if handing is not None and rebuild_of is None:
            return await rehanded(handing.controller)
        if again_run and (await asyncio.to_thread(recorded, folder) or {}).get("handing") is True:
            finished = await rehanded(fleet_record.controller)
            if finished == EXITS["done"]:
                await asyncio.to_thread(_rebuilt, folder)
            return finished
        stack = contextlib.ExitStack()
        engines = await hosts_opened(stack, every, environ, fleet_record, folder)
        if isinstance(engines, str):
            stack.close()
            said.append(engines)
            return EXITS["refused"]
        try:
            login = await init_api.signed_in(
                engine_init._Asking(ctx), place.url, place.pinned, place.through, place.address
            )
        except engine_init.Refused as refusal:
            stack.close()
            said.append(f"error: {refusal.sentence.removeprefix('error: ')}")
            return EXITS["refused"]
        if login is None:
            stack.close()
            said.append(LEFT)
            ctx.decline(LEFT)
            return EXITS["refused"]
        logins[place.host] = login
        engine, elsewhere = engines[0], cast("list[Administrator]", [])
        try:
            missing = await asyncio.to_thread(lacking, login.admin)
            if missing:
                lacked = ", ".join(missing)
                said.append(LACKING.format(who=login.who, privileges=lacked, host=place.host, calls=CALLS_HERE))
                return EXITS["refused"]
            unsigned = await signed_elsewhere(ctx, others, elsewhere, left_out, logins, say, rebuild_of)
            if unsigned:
                said.append(unsigned)
                return EXITS["refused"]
            others = tuple(each for each in others if each.host not in left_out)
            every = (place, *others)
            at_fleet.every = every
            added, unread = _added(since, left_out), cast("dict[str, str]", {})
            if restoring is not None and added:
                carried, unread = await asyncio.to_thread(rebuilt.added, place.home, added, environ)
                if place.host in unread:
                    said.append(rebuilt.ADDED_HERE.format(host=place.host, why=unread[place.host]))
                    return EXITS["refused"]
                left_out += list(unread)
                others, elsewhere[:] = _signed_but(others, elsewhere, unread)
                every = (place, *others)
                at_fleet.every, at_fleet.added = every, carried
                added = _but(added, unread)
            tokened = {each.host for each in every} if restoring is None else set(added)
            try:
                fresh_rebuild = restoring is not None and not again_run
                kept, removing = (None, None) if fresh_rebuild else await kept_plan()
                found, at = await template.foreseen(ctx, engine, _settings(engine), terminal=True, again=again)
                if at is None:
                    ctx.emit("stage", None, template.STAGE, outcome="skipped")
                vault: Hidden | None = None
                if restoring is None or added:
                    vault = await asyncio.to_thread(vault_key, place, environ)
                tokens = await asyncio.to_thread(fleet_tokens, every, vault, tokened)
            except Refused as refusal:
                said.append(f"error: {one_line(str(refusal), None).removeprefix('error: ')}")
                return EXITS["refused"]
            except template.Refused as refusal:
                said.append(stage_refused(refusal))
                return EXITS["refused"]
            except (overrides.Refused, sealed.Refused) as error:
                said.append(f"error: {one_line(str(error), None).removeprefix('error: ')}")
                return EXITS["refused"]
            try:
                way = await routes.way(ctx, place.host, place.fields, place.values, environ, place.home, machine)
            except routes.Refused as refusal:
                said.append(UNSETTLED.format(why=refusal.sentence.removeprefix("error: ").rstrip(".")))
                return EXITS["refused"]
            earlier, target = (kept or {}).get("export"), cast("Path | None", None)
            export_vault: str | None = None
            export_listed = ""
            moved = _hosts_changed(_hosts_kept(kept), _hosts_of(every)) if kept is not None else {}
            there = isinstance(earlier, str) and os.path.lexists(earlier)
            stale = EXPORT_STALE.format(earlier=earlier, changed=_changes_said(moved)) if there and moved else ""
            standing = None
            by_host = {place.host: login.admin, **{each.host: one for each, one in zip(others, elsewhere, strict=True)}}
            if rebuild_of is not None:
                try:
                    standing = await asyncio.to_thread(rebuilt.standing, by_host, rebuild_of.old)
                except rebuilt.Refused as refusal:
                    said.append(str(refusal))
                    return EXITS["refused"]
                asked_of = rebuilt.asked(fleet_record.controller, values[rebuilt.REBUILD], rebuild_of.found)
                export_said = f"{asked_of} {rebuilt.old_said(rebuild_of.old, standing, by_host)}"
            elif there and not moved:
                export_said = EXPORT_KEPT.format(target=earlier)
                ctx.emit("next", None, export_said, matter="fleet")
            else:
                target = export_target(fleet_record.fleet, values.get("export"))
                try:
                    await asyncio.to_thread(exports.checked, place.home, target)
                except exports.Refused as refusal:
                    said.append(UNEXPORTED.format(why=one_line(str(refusal), None).removeprefix("error: ")))
                    return EXITS["refused"]
                export_said = " ".join(part for part in (stale, EXPORTING.format(target=target)) if part)
            try:
                done_ids = (kept or {}).get("handed", [])
                vms, adopted = await asyncio.to_thread(handing_over, engines, place.home, done_ids, restoring is None)
            except (machines.Refused, listed_machines.Refused) as refusal:
                said.append(f"error: {one_line(str(refusal), None).removeprefix('error: ')}")
                return EXITS["refused"]
            fresh = kept is None
            built = "" if at is None else building(engine, found, at)
            based_on = replace(plan, template=found.template_id or plan.template)
            vmid = int(kept["vmid"]) if kept is not None else None
            if vmid is None and at is None:
                vmid = await asyncio.to_thread(login.admin.next_id)
            hosts, since_said = [each.host for each in others], ""
            if rebuild_of is not None:
                typed_out = _but(left_out, unread)
                behind_said = BEHIND.format(hosts=", ".join(typed_out)) if typed_out else ""
                added_said = REBUILD_ADDED.format(hosts=", ".join(added)) if added else ""
                why = "; ".join(f"{host}: {each}" for host, each in unread.items())
                unread_said = rebuilt.ADDED_UNREAD.format(hosts=", ".join(unread), why=why) if unread else ""
                parts = (_left_behind(since), added_said, unread_said, behind_said)
                since_said = " ".join(part for part in parts if part)
            behind = " ".join(part for part in (_left_behind(moved), since_said) if part)
            planned = lines(based_on, vmid, built, vms, hosts, adopted, behind, rebuild_of is not None)
            gone = None if removing is None else {key: removing[0][key] for key in ("name", "vmid", "host")}
            removes = [] if gone is None else [REMOVES.format(**gone)]
            question = "\n".join([*planned, export_said, *removes, "Make it? (yes/no)"])
            if await ask.ask(ctx, question, "no", ("yes", "no")) != "yes":
                said.append(LEFT)
                ctx.decline(LEFT)
                return EXITS["refused"]
            if rebuild_of is not None:
                try:
                    await asyncio.to_thread(rebuilt.unbooted, by_host, rebuild_of.old, standing)
                except rebuilt.Refused as refusal:
                    said.append(str(refusal))
                    return EXITS["refused"]
            if target is not None and vault is not None:
                sealing = await _passphrase(ctx, EXPORT_ASK, EXPORT_AGAIN, (EXPORT_UNTYPED, EXPORT_UNMATCHED))
                if isinstance(sealing, str):
                    said.append(sealing)
                    return EXITS["refused"]
                say(f"Writing the fleet's export to {target}, before anything of the fleet or Proxmox changes.")
                export_listed = await asyncio.to_thread(_listed_digest, place.home)
                try:
                    kept, export_vault, unkeyed = await asyncio.to_thread(
                        exported, place.home, vault, target, sealing, folder, kept, EXPORT_REFUSED, environ
                    )
                    sealed_with.append(sealing)
                except Refused as refusal:
                    said.append(str(refusal))
                    return EXITS["refused"]
                export_said = " ".join([EXPORTED.format(target=target), *unkeyed])
                kept_apart(target, unkeyed)
            if removing is not None and gone is not None:
                say(REMOVING.format(**gone))
                await asyncio.to_thread(removed, removing[1], folder, removing[0], _Waits(stop=ctx.stopping))
            public = await asyncio.to_thread(bootstrap_key, folder)
            if at is not None:
                log = textlog.of(ctx.job)
                where = {"template": found.template_id, "host": plan.host, "log": UNLOGGED if log is None else log.path}
                print(BUILDING.format(**where), file=sys.stderr, flush=True)
                try:
                    found = await template.ensure(ctx, engine, _settings(engine), terminal=True, again=again)
                except template.Refused as refusal:
                    said.append(stage_refused(refusal))
                    return EXITS["failed" if isinstance(refusal, template.Failed) else "refused"]
                based_on = replace(plan, template=found.template_id or plan.template)
            if vmid is None:
                vmid = await asyncio.to_thread(login.admin.next_id)
            if kept is None:
                digest, old = "", None
                if rebuild_of is not None:
                    digest, old = rebuild_of.found.digest, asdict(rebuild_of.old)
                    await asyncio.to_thread(unpinned, folder, plan.ip)
                kept = await asyncio.to_thread(_record, folder, plan, vmid, target, digest, old)
            kept = await asyncio.to_thread(_hosts_given, folder, _hosts_of(every), left_out)
            if export_vault is not None:
                kept = await asyncio.to_thread(_export_kept, folder, export_vault, export_listed) or kept
            waits = _Waits(stop=ctx.stopping)
            done = await asyncio.to_thread(
                made,
                login.admin,
                based_on,
                folder,
                vmid,
                public=public,
                mark=kept["mark"],
                fresh=fresh,
                say=say,
                waits=waits,
            )
            typed = await (_passphrase(ctx) if restoring is None else _passphrase(ctx, rebuilt.PASSPHRASE))
            if isinstance(typed, str):
                said.append(typed)
                return EXITS["refused"]
            audited = await audit_tokens(every, [login.admin, *elsewhere], say)
        except outside.Taken as taken:
            said.append(f"error: {taken}, so control deleted nothing: what was made stays")
            return EXITS["refused"]
        except Refused as refusal:
            said.append(str(refusal))
            return EXITS["failed"]
        except (ProxmoxError, TransportError) as error:
            said.append(f"error: {one_line(str(error), 300)}: what was made stays, and control run again goes on")
            return EXITS["failed"]
        except OSError as error:
            why = one_line(f"{error.filename or folder}: {error.strerror or error}", 300)
            said.append(f"error: {why}: what was made stays, and control run again goes on")
            return EXITS["failed"]
        finally:
            stack.close()
            del login
        secrets = host_secrets(every, tokens, audited)
        head = {"name": plan.name, "vmid": done.vmid, "address": plan.ip, "folder": folder, "exported": export_said}
        return await answered(way, typed, secrets, head)

    draft = runs.Draft(
        paths.jobs_dir(place.home),
        "control",
        line("control", values, refused=True, host_flag=""),
        place.host,
        [],
        {"kind": "terminal"},
        True,
        values=values,
        logs=textlog.logs(place.home, run),
    )
    try:
        status = runs.run(draft, body)
    except Refused as refusal:
        return _refused(str(refusal))
    for each in said:
        print(each, file=sys.stderr if status else sys.stdout)
    return status
