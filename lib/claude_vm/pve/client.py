"""The typed client of the Proxmox VE API: the reads every workflow makes, and its writes (
§16.5).

One class, Proxmox, sends the engine's token to Proxmox, and it alone writes the token's header: the engine's one token
on the fleet's pool, a Token whose secret is a Secret, handed to the transport as parts of the header's value and
revealed there alone. It goes only on a connection pin.py made, whose certificate verified against what the host keeps
before anything was written; a certificate that did not is Unverified, its remedy told by OpenSSL's verify code, never
by its words. The first request a client sends is GET /version, which needs no privilege: a host below
Proxmox VE 9 is refused before any other request goes, but for an administrator's login (pve/access.py), which comes
before it, since /version asks a credential. A redirect is an answer, never followed (the transport follows
none); a 401 or a 403 is Denied, by its status alone, never by its words, since Proxmox names a VM in its reasons ("VM
4013 is not running"), and so is a task that ended with a 403's words; any other answer but a 200 is Refused, with
Proxmox's reason made plain. No method returns the token, and no error says it: the transport's errors say no header's
value, and this module's say what was asked and what Proxmox said, with the token's secret struck from Proxmox's words
first, so that a host, or a proxy the computer's certificates trust, that echoes what it was sent has none of it said.

The writes are sent once each, never again: the transport sends no request but a GET twice, and one that left with no
answer is its Unknown, which a workflow settles by reading the VM again. Every write of a VM's configuration is one PUT
that sends the digest of the read it was made from, so that Proxmox writes it only while the configuration is still
that, in the call itself, under the VM's lock: a stale digest is DigestMismatch, and edit_config reads and applies
again, EDITS times at most. A PUT or a POST to a configuration's path that carries no digest is refused before it is
sent, in the one function every request passes, which refuses any path with a %, a ? or a # too. A clone, a resize, a
start, a shutdown, a reboot, a stop, a conversion to a template and a deletion each answer a Task, which follow() polls
to its end within a deadline of its kind, or until the run that follows it stops (Stopped, a task left before its end,
which Proxmox may go on with); a task that ended OK, or with warnings, which Proxmox counts a success, is a success, its
warnings' lines kept for the workflow to say; one that ended otherwise is TaskFailed with the last lines of its log,
whatever stopped the run then, one whose VMID another took is Exists, one that found the VM locked is Locked, one whose
digest was stale by its end DigestMismatch. Proxmox answers every refusal of a write with a 500, at the call or in its
task, so its words tell them apart: a lock (Locked, which a workflow may try again), a configuration's file lock among
them, a stale digest, a clone's VMID taken. A deletion takes the VM and its disks alone: never purge, unless a caller
asks for it, which would take the VM out of the host's backup jobs, replication and HA as well. The VMID a workflow asks
for is its own to choose, the record's text is its own to write, and a sequence of calls is its own to make: none of
them is this module's.

A write of a VM the fleet has - its configuration's, a resize, a start, a shutdown, a reboot, a stop, a deletion - is
made on an Owned (pve/ownership.py), which the one check alone makes (and, for a golden image's, built and aged: an aged
one is deleted, a build VM's stopped first, and never written), and on nothing else: a target a read gave, a
configuration or a VMID is a TypeError, before anything is sent. Each holds the VM at the Owned's VMID to the Owned,
since between the read ownership was decided on and the write that VMID can be another VM's (a VM deleted and another
cloned there): write_config sends the Owned's own digest, so that Proxmox writes nothing, in the call itself, where the
configuration is no longer the one the decision was made on, another VM's above all; every other first reads the
configuration and holds its SMBIOS UUID to the Owned's - edit_config each read it applies its edit to, a resize, which
sends that read's digest too, a start, a shutdown, a reboot and a stop, which Proxmox takes with no digest - and a
deletion, which Proxmox takes with no digest either, its digest to the Owned's too: a VMID that another VM holds now, or
before a deletion a configuration changed since, is Changed, with nothing sent. A conversion to a template is made on a
Building (pve/ownership.py's building, a build VM of the asking run's own) alone, and holds its UUID and digest as a
deletion does: it cannot be undone. A clone, which makes a VM at a VMID no VM holds from a template, is no such write.

The guest agent's one call, agent_interfaces, asks what a started VM's agent reports of its network cards, on a
transport of its own whose read limit is AGENT_READ, shorter than every other read's, since Proxmox waits on the VM for
the answer: agent.py reads the VM's address from it, and waits for one, once the VM's configuration turns an agent on.
A VM that is not running is NotRunning, and one with no agent key NoAgent, each told by Proxmox's words on its 500, as
the writes' refusals are (Proxmox answers an agent turned off as one not started yet, so agent.py reads that); what the
agent reports is the VM's to choose, so of it only the plain values a network card and its addresses have are kept
(answers.Interfaces).

Each read and each write returns a frozen record of answers.py, built by a parsing function there, or nothing. Every
name and ID that goes into a path or a write is held to the form Proxmox gives it first, so that none can reach another
path or a query, and a configuration's write sends only the keys the engine's table covers for it (privileges.keys),
each under the row of the privilege Proxmox checks it with. Blocking, and safe to call from several threads, as the
transport is.
"""

from __future__ import annotations

import dataclasses
import re
import threading
import time
import urllib.parse
from collections.abc import Callable, Collection, Mapping
from typing import Any, BinaryIO

from ..checks import proxmox_name
from ..schema.patterns import full
from ..schema.printer import said
from ..schema.words import Line
from ..secret import Secret, struck_all
from ..text import one_line
from ..vendors.transport import (
    UNKNOWN_ISSUER,
    Answer,
    PeerRefused,
    TimedOut,
    Transport,
    TransportError,
    Unknown,
    Untrusted,
)
from . import answers, pin, privileges
from .answers import (
    DIGEST,
    UPID,
    Bridge,
    Current,
    Interfaces,
    Malformed,
    NodeStatus,
    Permissions,
    Pool,
    ProxmoxError,
    Read,
    Resource,
    Running,
    Storage,
    Task,
    TaskLog,
    TaskStatus,
    Version,
    VmConfig,
)
from .ownership import DELETED_ONLY, Building, Owned

__all__ = [
    "TASK_ENDED",
    "Changed",
    "Denied",
    "DigestMismatch",
    "Exists",
    "Locked",
    "Malformed",
    "NoAgent",
    "NotRunning",
    "Proxmox",
    "ProxmoxError",
    "Refused",
    "Session",
    "Stopped",
    "Task",
    "TaskFailed",
    "TaskTimedOut",
    "Token",
    "TooOld",
    "Unknown",
    "Unsent",
    "Unverified",
]

# Where every path of the API is, under the host's address.
API = "/api2/json"
# §16.5
CSRF = "CSRFPreventionToken"
# The oldest Proxmox VE the engine speaks to: 9 (the owner's decision 6 of the nine; O9).
LEAST_MAJOR = 9
# What the engine asks /cluster/resources to list, by its type. Proxmox's schema takes vm, storage, node and sdn alone
# (pve-manager's PVE/API2/Cluster.pm), refusing pool with a 400, though its answer names a pool's type: a pool is read
# by pool(). The SDN's zones, which no workflow reads, have no row of the table, so they are not asked for.
KINDS = frozenset({"vm", "storage", "node"})
# A network card of a VM's configuration.
NIC = re.compile(r"net[0-9]{1,2}")
# An ACL path, as /access/permissions takes one: / or its parts, each a name Proxmox gives.
ACL_PATH = re.compile(r"/|(?:/[A-Za-z0-9._@!:-]+)+")
# A path read() takes: its parts below the API, each a name, an ID or a UPID, none . or .. and none empty.
READ_PATH = re.compile(r"[A-Za-z0-9_@!:=-][A-Za-z0-9._@!:=-]*(?:/[A-Za-z0-9_@!:=-][A-Za-z0-9._@!:=-]*)*")
# test: tests/unit/test_aw_pve_writes.py::test_the_client_s_waits_and_tries_fit_the_host_s_times_in_experiment_6
AGENT_READ = 10.0
# test: tests/unit/test_aw_pve_agent.py::test_the_words_the_client_tells_a_stopped_vm_by_are_the_fake_s
NOT_RUNNING = re.compile(r"VM ([0-9]+) is not running")
# test: tests/unit/test_aw_pve_agent.py::test_proxmox_says_no_agent_only_for_a_configuration_with_no_agent_key
NO_AGENT = re.compile(r"No QEMU guest agent configured")
# test: tests/unit/test_aw_destroy_save.py::test_a_vm_with_no_address_goes_unsaved_only_where_its_agent_is_silent
AGENT_SILENT = re.compile(r"QEMU guest agent is not running")
# OpenSSL's verify codes for a certificate that does not name the address it was reached at:
# X509_V_ERR_HOSTNAME_MISMATCH and X509_V_ERR_IP_ADDRESS_MISMATCH. What to change is the address, or what the host
# keeps: never the certificate's roots.
MISNAMED = frozenset({62, 64})
# OpenSSL's verify codes for a certificate out of its dates: X509_V_ERR_CERT_NOT_YET_VALID and
# X509_V_ERR_CERT_HAS_EXPIRED. What to change is the certificate on the host, or a clock: never what the host keeps.
NOT_YET_VALID, EXPIRED = 9, 10

# ------------------------------------------------------------------------------------------- the writes ----

# §16.5
UNSENT_CHARS = "%?#"
# test: tests/unit/test_aw_pve_storage.py::test_each_value_is_held_to_its_form_before_anything_is_sent
LAST = re.compile(r"[a-z][a-z0-9._-]*:[a-z]+/[A-Za-z0-9][A-Za-z0-9._-]*")
# test: tests/unit/test_aw_pve_writes.py::test_the_engine_s_tag_is_lowercase_and_a_person_s_is_sent_back_as_it_was
TAG = re.compile(r"[a-z0-9_][a-z0-9_+.-]{0,99}")
# test: tests/unit/test_aw_pve_writes.py::test_the_engine_s_tag_is_lowercase_and_a_person_s_is_sent_back_as_it_was
PVE_TAG = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_+.-]{0,99}")
# A VM's name, as Proxmox takes one (its dns-name format, one label or several).
VM_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,61}[A-Za-z0-9])?")
# A disk a resize grows, and its new size: an absolute size or one added, in Proxmox's units (resize_vm's pattern).
DISK = re.compile(r"(?:scsi|virtio|sata|ide)[0-9]{1,2}")
SIZE = re.compile(r"\+?[0-9]{1,12}(?:\.[0-9]{1,6})?[KMGT]?")
# test: tests/unit/test_aw_pve_writes.py::test_the_client_s_waits_and_tries_fit_the_host_s_times_in_experiment_6
EDITS = 3
# test: tests/unit/test_aw_pve_writes.py::test_the_words_the_client_tells_proxmox_s_refusals_apart_by_are_the_fake_s
REFUSED_STATUS = 500
# test: tests/unit/test_aw_pve_writes.py::test_a_task_ended_with_checksum_mismatch_is_digest_mismatch
STALE = re.compile(r"checksum mismatch")
# test: tests/unit/test_aw_pve_writes.py::test_a_start_and_a_resize_of_a_locked_vm_are_locked_from_their_task
LOCK = re.compile(r"VM is locked \(([A-Za-z0-9_-]{1,40})\)")
# test: tests/unit/test_aw_pve_writes.py::test_a_task_that_meets_its_vm_s_configuration_file_lock_is_locked
FILE_LOCK = re.compile(r"can't lock file '/var/lock/qemu-server/lock-([0-9]+)\.conf' - got timeout")
FILE = "file"
# test: tests/unit/test_aw_pve_writes.py::test_the_words_the_client_tells_proxmox_s_refusals_apart_by_are_the_fake_s
TAKEN = (
    re.compile(r"unable to create VM ([0-9]+): config file already exists"),
    FILE_LOCK,
    re.compile(r"(?:VM|CT) ([0-9]+) already exists on node "),
)
# test: tests/unit/test_aw_pve_writes.py::test_a_task_ended_with_a_403_s_words_is_denied_naming_its_path
IN_TASK_DENIED = re.compile(r"403 Permission check failed(?: \(([A-Za-z0-9/._@!:-]*), ([A-Za-z.|]+)\))?")
# test: tests/unit/test_aw_pve_reads.py::test_the_host_s_words_for_what_is_not_there_are_read_through_the_client
NO_POOL = re.compile(r"pool '([A-Za-z0-9._/-]+)' does not exist")
NO_CONFIG = re.compile(r"Configuration file 'nodes/([A-Za-z0-9._-]+)/qemu-server/([0-9]+)\.conf' does not exist")
NO_HISTORY = re.compile(r"RRD error: .*: No such file or directory")
ALREADY_RUNNING = re.compile(r"VM ([0-9]+) already running")
# test: tests/unit/test_aw_pve_writes.py::test_the_client_s_waits_and_tries_fit_the_host_s_times_in_experiment_6
DEADLINES = {
    "clone": 600.0,
    "resize": 120.0,
    "start": 600.0,
    "shutdown": 600.0,
    "reboot": 600.0,
    "stop": 600.0,
    "template": 300.0,
    "delete": 600.0,
    "create": 600.0,
    "download": 1800.0,
    "upload": 600.0,
    "remove": 120.0,
}
# The pauses between follow()'s polls, growing to the last, which it keeps.
POLLS = (0.1, 0.2, 0.5, 1.0)
# A failed task's log is read this many lines a request, at most so many requests, and its last lines kept.
LOG_PAGE, LOG_PAGES, LOG_LAST = 500, 20, 10


class Denied(ProxmoxError):
    """Proxmox refused the token: a 401 or a 403 at the call, by its status alone, or a task that ended with a 403's
    words, naming the path and the privileges it checked. It holds for every VM, so a workflow stops at once rather
    than wait or skip. A copy or a pickle is made again from what it was made of, and says its sentence once."""

    def __init__(self, status: int, asked: str, path: str = "", privileges: str = "") -> None:
        self.status = status
        self.asked = asked
        self.path = path
        self.privileges = privileges
        what = "did not take the token" if status == 401 else "refused the token the privilege it needs"
        lacked = f": {privileges} on {path or 'a path it did not name'}" if privileges else ""
        super().__init__(f"Proxmox {what} ({status}) to {asked}{lacked}")

    def __reduce__(self) -> tuple[type[Denied], tuple[int, str, str, str]]:
        return type(self), (self.status, self.asked, self.path, self.privileges)


class Refused(ProxmoxError):
    """Any other answer but a 200: status, and Proxmox's reason, made one line of plain text. A 3xx is one, never
    followed: the token goes to the address it was given alone. A read of a VM that is not there is one too, Proxmox's
    500 naming its configuration's file: a workflow knows a VM is gone from resources("vm"), never from these words. A
    copy or a pickle is made again from what it was made of, and says its sentence once."""

    def __init__(self, status: int, reason: str, asked: str) -> None:
        self.status = status
        self.reason = one_line(reason, 200)
        self.asked = asked
        if 300 <= status < 400:
            said = f"Proxmox answered {asked} with a redirect ({status}), which is never followed"
        else:
            said = f"Proxmox answered {asked} with {status}" + (f": {self.reason}" if self.reason else "")
        super().__init__(said)

    def __reduce__(self) -> tuple[type[Refused], tuple[int, str, str]]:
        return type(self), (self.status, self.reason, self.asked)


class DigestMismatch(ProxmoxError):
    """Proxmox refused a write of a VM's configuration: another writer changed it after the read whose digest the write
    sent. Nothing was written; the writer reads it again, as edit_config does."""

    def __init__(self, vmid: int, asked: str, tries: int = 1) -> None:
        self.vmid = vmid
        self.asked = asked
        said = f"Proxmox refused {asked}: VM {vmid}'s configuration changed since it was read"
        busy = f", at each of {tries} tries, and nothing was written: another run may be changing the VM"
        super().__init__(f"{said}, and nothing was written" if tries == 1 else said + busy)


class Changed(ProxmoxError):
    """The VM at an Owned's VMID is not the one ownership was decided on: another VM's SMBIOS UUID is there (its VMID
    taken again), or, before a deletion or an aged() one's stop, its configuration changed since the read the Owned was
    made from. Nothing was sent; the workflow reads the fleet again, and changes nothing on a VM it no longer owns."""

    def __init__(self, vmid: int, why: str) -> None:
        self.vmid = vmid
        self.why = why
        super().__init__(f"VM {vmid} {why}, so nothing was sent to it: own it again from a read made now")


class Locked(ProxmoxError):
    """Proxmox holds the VM locked - a clone, a deletion or a backup runs on it, or another task held its
    configuration's file longer than the write waits - and refused what was asked, which may be tried again once that
    has ended. lock is Proxmox's word for it, or FILE for its file."""

    def __init__(self, vmid: int, lock: str, asked: str) -> None:
        self.vmid = vmid
        self.lock = lock
        super().__init__(f"VM {vmid} is locked ({lock}) on Proxmox, which refused {asked}: try again once it has ended")


class Exists(ProxmoxError):
    """A clone's new VMID is taken - by a VM or a container, here or on another node, or by another run's clone that
    came first - at the call or in its task. Nothing was made at that VMID by this clone, and nothing there is deleted:
    on a host it would be another's VM. The workflow asks for the next free VMID again."""

    def __init__(self, newid: int) -> None:
        self.newid = newid
        super().__init__(
            f"VMID {newid} is taken: a VM or a container holds it, or another run's clone came first; ask for the"
            " next free VMID again"
        )


class TaskFailed(ProxmoxError):
    """A task ended with anything but OK: Proxmox's error, and the last lines of its log, each one line of plain text
    with the token's secret struck."""

    def __init__(self, task: Task, error: str, lines: tuple[str, ...]) -> None:
        self.task = task
        self.error = error
        self.lines = lines
        said = f"Proxmox's {task.kind} task for {task.said} failed: {error or 'no error given'}"
        super().__init__(said + (f" (its log ends: {' | '.join(lines)})" if lines else ""))


# test: tests/unit/test_aw_destroy.py::test_a_deletion_whose_task_ended_refused_is_said_failed_never_its_end_unread
TASK_ENDED = (TaskFailed, Locked, DigestMismatch, Denied, Exists)


def _read(task: Task) -> str:
    return "VM" if task.volume is None else "storage"


class TaskTimedOut(ProxmoxError):
    """A task still ran when its deadline came, and was not waited for longer: it may yet end either way, so the
    workflow reads the VM to know, or the storage for a file's task."""

    def __init__(self, task: Task, seconds: float) -> None:
        self.task = task
        self.seconds = seconds
        super().__init__(
            f"Proxmox's {task.kind} task for {task.said} still ran after {seconds:g} s, and was not waited for"
            f" longer: it may yet end, so read the {_read(task)} to know"
        )


class Stopped(ProxmoxError):
    """The run stopped while a task was followed, and follow() left the task before its end: no status it read said
    the task had ended, and Proxmox may go on with it, so the workflow reads the VM, or a file's storage, to know where
    it was left. A task whose end follow() read is never Stopped: it is the success, or the failure, it ended in."""

    def __init__(self, task: Task) -> None:
        self.task = task
        super().__init__(
            f"Proxmox's {task.kind} task for {task.said} was left before its end: the run stopped following it, and"
            f" the task may still run on Proxmox, so read the {_read(task)} to know where it was left"
        )


class Unsent(ProxmoxError):
    """The run stopped once a write's own read was made and before the write was sent (the run's Context.stopping,
    handed to edit_config, resize and start): nothing was sent, so the VM is as that read found it, which a Stopped
    task cannot say."""

    def __init__(self, call: str, vmid: int) -> None:
        self.call, self.vmid = call, vmid
        super().__init__(f"the run stopped before VM {vmid}'s {call} was sent: nothing was sent")


def _unstopped(stop: threading.Event | None, call: str, vmid: int) -> None:
    """Unsent where stop, the run's Context.stopping, is set: asked between a write's read and its send."""
    if stop is not None and not isinstance(stop, threading.Event):
        raise TypeError("stop is the run's threading.Event, Context.stopping, or None")
    if stop is not None and stop.is_set():
        raise Unsent(call, vmid)


class NotRunning(ProxmoxError):
    """The VM is not running, so its guest agent cannot answer: a stopped VM is left stopped, and not waited on."""

    def __init__(self, vmid: int) -> None:
        self.vmid = vmid
        super().__init__(f"VM {vmid} is not running, so its guest agent cannot answer: it is not waited for")


class NoAgent(ProxmoxError):
    """The VM's configuration turns no QEMU guest agent on - no agent key at all (setting None), or one that is off
    (setting, as the configuration holds it) - so none will answer and no address can be read from it: it is not
    waited for. Its agent setting, which a clone takes from its template, turns it on."""

    def __init__(self, vmid: int, setting: str | None = None) -> None:
        self.vmid = vmid
        self.setting = setting
        had = "no agent setting" if setting is None else f"the agent setting {one_line(setting, 60)!r}, which is off"
        super().__init__(
            f"VM {vmid} has no QEMU guest agent configured (its configuration has {had}), so none can report its"
            " address: it is not waited for. Its configuration's agent setting, which a clone takes from its template,"
            " must be enabled=1, and its guest must run qemu-guest-agent"
        )

    def __reduce__(self) -> tuple[type[NoAgent], tuple[int, str | None]]:
        return type(self), (self.vmid, self.setting)


class TooOld(ProxmoxError):
    """The host's Proxmox VE is older than 9, which the engine does not speak to. version is the host's as it may be
    said: one line, the token's secret struck from it, as from every word of a host's an error says."""

    def __init__(self, version: str) -> None:
        self.version = version
        super().__init__(
            f"this Proxmox host runs Proxmox VE {version}, and the engine speaks to Proxmox VE {LEAST_MAJOR} or later"
            " only: upgrade the host first"
        )


class Unverified(ProxmoxError):
    """The host's certificate is not what the host keeps: it does not verify against its anchor, or the computer's
    certificates where it keeps none, or it is not the node's certificate whose fingerprint was recorded. Nothing was
    sent; it is never tried again without the check. reason is what OpenSSL, or the pin, said; code is OpenSSL's verify
    code (0 for the pin's refusal), which alone tells the remedy, never the words:

    - a certificate that does not name the address it was reached at (MISNAMED): the address is what to change, to one
      the certificate holds, or the node's own certificate is what to keep, which is held to its fingerprint and not to
      a name, so that a host reached at a tailnet's address or through a forwarded port is reached;
    - one that has expired (EXPIRED), or one that issued it: it is renewed on the host, and where the host keeps an
      anchor, aw init then reads the new one and asks before it keeps it; one not valid yet (NOT_YET_VALID): a clock
      is behind, this computer's, whose time now the sentence says, or the host's when the certificate was made;
    - any other refusal, with an anchor or with none: aw init, which reads the host's own certificate and asks before
      it keeps one as the host's anchor; and where no anchor is kept and the issuer is unknown, a root of the person's
      own, added with tls_ca_file, comes second, never alone - the root of a Proxmox host's certificate is almost
      always the host's own CA, whose key is on the host, and a root added there is trusted for every vendor too."""

    def __init__(self, reason: str, code: int = 0, anchored: bool = True, address: str = "") -> None:
        self.reason = one_line(reason, 200)
        self.code = code
        self.anchored = anchored
        # Each command it names is the printer's (schema/printer.py's said): the program as it was started.
        filled: dict[str, object] = {"reason": self.reason, "address": one_line(address, 100), "init": Line("init")}
        # Said apart and given as a field: a sentence said is a literal, never one joined at its call.
        filled["renewed"] = (
            said(", then {init} reads the host's new one and asks before it keeps it in the old one's place", filled)
            if anchored
            else ""
        )
        if code in MISNAMED:
            sentence = said(
                "the Proxmox host's certificate does not name the address it was reached at, {address}, the one the"
                " host's record gives ({reason}): give the host a name or address its certificate holds - on a tailnet,"
                " the node's own name, which MagicDNS resolves there - or have {init} keep the node's own certificate"
                " as the host's anchor, which is held to its fingerprint and not to a name",
                filled,
            )
        elif code == EXPIRED:
            sentence = said(
                "the Proxmox host's certificate, or one that issued it, has expired ({reason}): renew it on the"
                " host{renewed}",
                filled,
            )
        elif code == NOT_YET_VALID:
            now = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())
            sentence = said(
                "the Proxmox host's certificate, or one that issued it, is not valid yet ({reason}), and this"
                " computer's clock says {now}: if that is behind, set this computer's clock right; if not, the host's"
                " clock was ahead when the certificate was made: renew it there{renewed}",
                {**filled, "now": now},
            )
        elif anchored:
            sentence = said(
                "the Proxmox host's certificate is not the one kept for it ({reason}): if Proxmox renewed it, or the"
                " host was reinstalled, {init} reads the host's own and asks before it trusts one in its place; if"
                " not, something else may answer at that address",
                filled,
            )
        else:
            sentence = said(
                "the Proxmox host's certificate does not verify against the computer's certificates ({reason}): {init}"
                " reads the host's own and asks before it keeps it as the host's anchor",
                filled,
            )
            if code in UNKNOWN_ISSUER:
                sentence += (
                    "; or, where your company's root signed it, add that root to the file of PEM certificates the"
                    " setting tls_ca_file names, which is added to certifi's list"
                )
        super().__init__(sentence)


@dataclasses.dataclass(frozen=True)
class Token:
    """The engine's one token on the fleet's pool: its ID, user@realm!name, and its secret, a Secret."""

    id: str
    secret: Secret

    def __post_init__(self) -> None:
        user, _, name = self.id.partition("!") if isinstance(self.id, str) else ("", "", "")
        realm = user.partition("@")[2]
        if not (realm and name and full("token_user", user) and full("proxmox_id", name)):
            raise ValueError("a token's ID is user@realm!name, of the names Proxmox gives")
        if not isinstance(self.secret, Secret):
            raise TypeError("a token's secret is a Secret")


@dataclasses.dataclass(frozen=True)
class Session:
    """An administrator's ticket for one run, held in memory alone: its user@realm, the ticket and the CSRF value a
    write sends beside it, each a Secret (pve/access.py's login makes one, §16.5)."""

    user: str
    ticket: Secret
    csrf: Secret

    def __post_init__(self) -> None:
        if not (isinstance(self.user, str) and "@" in self.user and full("token_user", self.user)):
            raise ValueError("a session's user is user@realm, of the names Proxmox gives")
        if not (isinstance(self.ticket, Secret) and isinstance(self.csrf, Secret)):
            raise TypeError("a session's ticket and its CSRF value are each a Secret")


def _node(node: str) -> str:
    if not proxmox_name(node, "node"):
        raise ValueError("a node is named as Proxmox names one")
    return node


def _vmid(vmid: int) -> int:
    if isinstance(vmid, bool) or not isinstance(vmid, int) or not answers.LEAST_VMID <= vmid <= answers.MOST_VMID:
        raise ValueError(f"a VMID is a number from {answers.LEAST_VMID} to {answers.MOST_VMID}")
    return vmid


# §16.5
_DELETED = {"aged": "an image its age may delete", "replaced": "the base template a rebuild replaces"}


def _owned(vm: Owned, *, deleting: bool = False, stopping: bool = False) -> tuple[str, int]:
    """The node and VMID of vm, where it is an Owned, which pve/ownership.py's owned, built, aged and replaced alone
    make, an aged() or replaced() one for a deletion alone (deleting), or a stop (stopping) where it is no template:
    TypeError for anything else, a target a read gave, a configuration or a VMID among them, before anything is sent."""
    if not isinstance(vm, Owned):
        raise TypeError(
            "a VM is written to only as an Owned, which the one check alone makes (pve/ownership.py's owned): never a"
            " target a read gave, a configuration or a VMID"
        )
    if vm.road in DELETED_ONLY and not (deleting or (stopping and not vm.template)):
        raise TypeError(
            f"{vm.said} was judged {_DELETED[vm.road]} (pve/ownership.py's {vm.road}): it is deleted, never written,"
            " and stopped first only where it is a build VM, no template"
        )
    return _node(vm.node), _vmid(vm.vmid)


def _building(vm: Building) -> tuple[str, int]:
    """The node and VMID of vm, where it is a Building, which pve/ownership.py's building alone makes: TypeError for
    anything else, an Owned, a target a read gave, a configuration or a VMID among them, before anything is sent."""
    if not isinstance(vm, Building):
        raise TypeError(
            "a VM is made a template only as a Building, which pve/ownership.py's building alone makes of a build VM of"
            " the asking run's own: never an Owned, a target a read gave, a configuration or a VMID"
        )
    return _node(vm.node), _vmid(vm.vmid)


def _same(vm: Owned | Building, config: VmConfig) -> bool:
    """Whether config is of the VM vm was judged as: the same SMBIOS UUID, as Proxmox gives one, in either case."""
    return bool(config.identity) and config.identity.lower() == vm.uuid.lower()


def _upid(upid: str) -> str:
    if not isinstance(upid, str) or not UPID.fullmatch(upid):
        raise ValueError("a task's ID is a UPID as Proxmox gives one")
    return upid


def _pool(poolid: str) -> str:
    if not proxmox_name(poolid, "pool"):
        raise ValueError("a pool is named as Proxmox names one")
    return poolid


def _seconds(value: float) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not value > 0:
        raise ValueError("a deadline is a number of seconds above 0")
    return float(value)


def _key(key: str) -> str:
    """key, where it is one the engine's table covers for a configuration's write (privileges.keys): each such key has
    the row of the privilege Proxmox checks it with, which init grants, so a key outside them is refused before anything
    is sent."""
    if not isinstance(key, str) or key not in privileges.keys("write_config"):
        raise ValueError(
            "a configuration's write sends only the keys the engine's table covers for it, each under the privilege"
            " Proxmox checks it with (privileges.keys); a key outside them needs its row first"
        )
    return key


def _value(key: str, value: Any) -> str | int | Secret:
    """One key's value as the form sends it: tags a list of tags, comma-joined, which is how Proxmox takes them and
    reads back either way; sshkeys the keys' text, one a line, percent-encoded whole, as Proxmox's format wants it;
    any other a str, a whole number or a Secret."""
    if key == "tags":
        if (
            isinstance(value, str)
            or not isinstance(value, Collection)
            or not all(isinstance(tag, str) and PVE_TAG.fullmatch(tag) for tag in value)
        ):
            raise ValueError("tags are a list of tags, each as Proxmox takes one")
        return ",".join(value)
    if key == "sshkeys":
        if not isinstance(value, str):
            raise TypeError("sshkeys is the keys' text, one a line")
        return urllib.parse.quote(value, safe="")
    if isinstance(value, bool) or not isinstance(value, str | int | Secret):
        raise TypeError(f"{key} is a str, a whole number or a Secret")
    return value


def _changes(changes: Mapping[str, Any]) -> dict[str, str | int | Secret]:
    """changes as write_config's form: each key one the table covers for the write (privileges.keys), its value as
    _value makes it; delete, the keys to remove, each one of them too, comma-joined. digest is the write's own, never
    one of them."""
    if not isinstance(changes, Mapping) or not changes:
        raise ValueError("a configuration's write is a mapping of the keys it changes, at least one")
    form: dict[str, str | int | Secret] = {}
    for key, value in changes.items():
        if key == "delete":
            if isinstance(value, str) or not isinstance(value, Collection) or not value:
                raise ValueError("delete is a list of the keys to remove")
            form["delete"] = ",".join(_key(one) for one in value)
        else:
            form[_key(key)] = _value(key, value)
    return form


def _digest_in(form: Mapping[str, Any] | None) -> bool:
    """Whether form carries a configuration's digest, as Proxmox gives one (DIGEST): an empty one, or any other value,
    Proxmox would read as none (update_vm_api compares only a digest it was given), writing the changes whatever the
    configuration had become."""
    digest = form.get("digest") if isinstance(form, Mapping) else None
    return isinstance(digest, str) and DIGEST.fullmatch(digest) is not None


def _config_path(path: str) -> bool:
    """Whether path is a VM's configuration's as Proxmox reads a request's path: ended at its first ? or #, decoded
    whole, one last newline dropped, then its trailing /s."""
    # test: tests/unit/test_aw_pve_writes.py::test_the_digest_rule_is_one_function_every_reader_of_it_calls
    read = urllib.parse.unquote(re.split(r"[?#]", path, maxsplit=1)[0]).removesuffix("\n")
    return read.rstrip("/").endswith("/config")


def _taken(said: str, newid: int) -> bool:
    """Whether Proxmox's words said said that the VMID newid is taken."""
    return any(int(found.group(1)) == newid for pattern in TAKEN for found in pattern.finditer(said))


def _stopped(said: str, vmid: int) -> bool:
    """Whether Proxmox's words said, whole, are that the VM vmid is not running."""
    found = NOT_RUNNING.fullmatch(said.strip())
    return found is not None and int(found.group(1)) == vmid


def _file_locked(said: str, vmid: int) -> bool:
    """Whether Proxmox's words said said that the configuration's file of the VM vmid was held locked too long."""
    return any(int(found.group(1)) == vmid for found in FILE_LOCK.finditer(said))


def _refusal(said: str, vmid: int, asked: str, newid: int | None = None) -> ProxmoxError | None:
    """What Proxmox's words said of a refused write of VM vmid (a clone's source), at the call or at its task's end:
    Exists for a clone's newid, DigestMismatch, Locked by its lock or its configuration's file lock; None for other
    words."""
    if newid is not None and _taken(said, newid):
        return Exists(newid)
    if STALE.search(said):
        return DigestMismatch(vmid, asked)
    if locked := LOCK.search(said):
        return Locked(vmid, locked.group(1), asked)
    if _file_locked(said, vmid):
        return Locked(vmid, FILE, asked)
    return None


class Proxmox:
    """The client of the API at url (https://host:port), its connections verified as pinned says (pin.kept), sending
    token, or an administrator's Session (None before its login, §16.5), through proxy where there is one: an
    http:// URL, which proxy.choose works out for the API's address."""

    def __init__(self, url: str, pinned: pin.Pin, token: Token | Session | None, proxy: str | None = None) -> None:
        if not isinstance(pinned, pin.Pin):
            raise TypeError("the client is given the Pin its connections are verified with")
        if token is not None and not isinstance(token, Token | Session):
            raise TypeError("the client is given a Token, a Session or None")
        parts = urllib.parse.urlsplit(url)
        if parts.path not in ("", "/"):
            raise ValueError("the API's address is https://host:port, with no path: the client adds /api2/json")
        self._anchored = pinned.anchored
        # The host's address as its record gives it, which a certificate that does not name it is said with.
        self._address = parts.hostname or ""
        self._token = token
        user = token.user if isinstance(token, Session) else None
        self._said = f"Proxmox(token={token.id!r})" if isinstance(token, Token) else f"Proxmox(session={user!r})"
        self._transport: Transport = pin.transport(f"{url.rstrip('/')}{API}", pinned, proxy)
        # The guest agent's calls, on connections of their own that wait AGENT_READ for each read; agent_call_most, the
        # longest one of them usefully runs, a connection made and one read waited for, which agent.py holds a poll to.
        self._agent: Transport = pin.transport(f"{url.rstrip('/')}{API}", pinned, proxy, read=AGENT_READ)
        self.agent_call_most = AGENT_READ + pin.CONNECT
        self._version: Version | None = None
        self._lock = threading.Lock()

    def __enter__(self) -> Proxmox:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        """Close every connection kept, and both transports: nothing more is sent. A request started after is the
        transport's Closed; one still under way on another thread, as a cancelled wait leaves its poll, ends at its
        first error, at once - its socket shut down under it and closed by that thread, never closed under its read -
        never tried again and never on a new connection, cut (the transport's CUT), its error marked closed."""
        self._transport.close()
        self._agent.close()

    def __repr__(self) -> str:
        return self._said

    # ------------------------------------------------------------------------------------------------ asking ----

    def _request(
        self,
        method: str,
        path: str,
        query: Mapping[str, Any] | None = None,
        form: Mapping[str, Any] | None = None,
        deadline: float | None = None,
        agent: bool = False,
        body: tuple[Mapping[str, str], BinaryIO] | None = None,
        last: str | None = None,
    ) -> Answer:
        """method path, carrying the token, with query and form or body (its headers and a stream), on the guest agent's
        transport where agent says so: Proxmox's answer, whatever its status. Refused before anything is sent: a path
        that holds a %, a ? or a #, and a PUT or a POST to a configuration's path (_config_path) with no digest in its
        form; last, a volume ID (LAST), is the path's one segment sent percent-encoded. Unverified for a certificate
        that is not what the host keeps, told by OpenSSL's verify code. No refusal carries a cause."""
        held = [char for char in UNSENT_CHARS if char in path]
        if held:
            raise ValueError(
                "a path sent to Proxmox holds no '%', '?' or '#', which Proxmox reads otherwise than it is written:"
                f" this one held {' and '.join(repr(char) for char in held)}, and nothing was sent"
            )
        if last is not None:
            if not isinstance(last, str) or not LAST.fullmatch(last):
                raise ValueError("a path's last segment sent encoded is a storage's volume ID: nothing was sent")
            path = f"{path.rstrip('/')}/{urllib.parse.quote(last, safe='')}"
        if method in ("PUT", "POST") and _config_path(path) and not _digest_in(form):
            raise ValueError(
                "a write of a VM's configuration sends the digest of the read it was made from, and this one had none:"
                " nothing was sent"
            )
        try:
            answer = self._deliver(method, path, query, form, deadline, agent, body)
        except Untrusted as error:
            failure = Unverified(error.reason, error.code, self._anchored, self._address)
        except PeerRefused:
            failure = Unverified("its SHA-256 fingerprint is not the one recorded for the host")
        else:
            return answer
        raise failure

    def _deliver(
        self,
        method: str,
        path: str,
        query: Mapping[str, Any] | None,
        form: Mapping[str, Any] | None,
        deadline: float | None,
        agent: bool,
        body: tuple[Mapping[str, str], BinaryIO] | None = None,
    ) -> Answer:
        """method path with query and form, or body, its headers and a stream, carrying the token, on the guest agent's
        transport where agent says so, else the API's: the transport's answer. Only _request calls it, past every
        refusal of its own."""
        # test: tests/unit/test_aw_pve_schema.py::test_the_recorder_holds_the_client_past_its_refusals
        held = self._token
        if isinstance(held, Session):
            headers = {"Cookie": ("PVEAuthCookie=", held.ticket)} | ({} if method == "GET" else {CSRF: held.csrf})
        else:
            headers = {"Authorization": (f"PVEAPIToken={held.id}=", held.secret)} if held else {}
        sent = {**body[0], **headers} if body is not None else headers
        stream = body[1] if body is not None else None
        return (self._agent if agent else self._transport).request(
            method, path, headers=sent, query=query, form=form, stream=stream, deadline=deadline
        )

    def _words(self, text: str, most: int | None) -> str:
        """Proxmox's words as they may be said: one line of plain text, the token's secret struck from them before
        they are cut, as they came and again once made plain, so that no part of a secret a peer echoed is said."""
        held = self._token
        secrets = (held.secret,) if isinstance(held, Token) else (held.ticket, held.csrf) if held else ()
        return one_line(struck_all(one_line(struck_all(text, secrets), None), secrets), most)

    def _ask(
        self, path: str, query: Mapping[str, str] | None = None, deadline: float | None = None, agent: bool = False
    ) -> Any:
        """GET path, carrying the token, on the guest agent's transport where agent says so: the answer's data, or the
        client's refusal."""
        asked = f"GET {path}"
        answer = self._request("GET", path, query, deadline=deadline, agent=agent)
        if answer.status in (401, 403):
            raise Denied(answer.status, asked)
        if answer.status != 200:
            raise Refused(answer.status, self._words(answer.reason, 200), asked)
        return answers.data(answer.body, asked)

    def _get(
        self, path: str, query: Mapping[str, str] | None = None, deadline: float | None = None, agent: bool = False
    ) -> Any:
        """GET path once the host's version is known to be one the engine speaks to, the version asked first where it
        is not known yet: both within deadline seconds together, where one is given, so that a first call is held to
        its caller's deadline too."""
        given, end = deadline, None if deadline is None else time.monotonic() + deadline
        self.version(deadline)
        if end is not None:
            deadline = end - time.monotonic()
            if deadline <= 0:
                raise TimedOut(f"no answer within the call's deadline of {given:g} s")
        return self._ask(path, query, deadline, agent)

    def _send(
        self,
        method: str,
        path: str,
        vmid: int,
        form: Mapping[str, Any] | None = None,
        query: Mapping[str, Any] | None = None,
        newid: int | None = None,
    ) -> Any:
        """A write, method path for VM vmid, sent once, once the host's version is one the engine speaks to: the
        answer's data, or its refusal - Denied by its status alone; where Proxmox answers REFUSED_STATUS, by its words,
        a clone's Exists (for newid), DigestMismatch, or Locked by vmid's lock or its configuration's file lock; else
        Refused. The transport's Unknown, a write that left with no answer, passes as it is: it is never sent
        again."""
        self.version()
        asked = f"{method} {path}"
        answer = self._request(method, path, query, form)
        if answer.status == 200:
            return answers.data(answer.body, asked)
        if answer.status in (401, 403):
            raise Denied(answer.status, asked)
        said = self._words(answer.reason, 200)
        failure = _refusal(said, vmid, asked, newid) if answer.status == REFUSED_STATUS else None
        raise failure or Refused(answer.status, said, asked)

    # ------------------------------------------------------------------------------------------------- reads ----

    def version(self, deadline: float | None = None) -> Version:
        """GET /version, asked until a client has it, within deadline seconds where given: the first request it sends.
        No lock is held across the request, so that a call made while another asks waits for none but its own, within
        its own deadline: two first calls may each ask it, and the first answer kept is the one every later call reads.
        Raises TooOld for a host below Proxmox VE 9, each time it is asked, with nothing more sent."""
        with self._lock:
            found = self._version
        if found is None:
            asked = answers.version(self._ask("version", deadline=deadline))
            with self._lock:
                if self._version is None:
                    self._version = asked
                found = self._version
        if found.major < LEAST_MAJOR:
            raise TooOld(self._words(found.version, 40))
        return found

    def resources(self, kind: str) -> tuple[Resource, ...]:
        """GET /cluster/resources?type=kind: what the cluster lists of that kind (vm, storage, node), as far as the
        token may see it; a pool and its members are pool()'s, since Proxmox's schema takes no type pool. A guest's
        status here is the one the cluster last polled, up to ten seconds old: it is never read for what the same run
        just changed, which current() reads from the VM itself."""
        if kind not in KINDS:
            raise ValueError(f"the cluster lists {', '.join(sorted(KINDS))}")
        return answers.resources(self._get("cluster/resources", {"type": kind}))

    def pool(self, poolid: str) -> Pool:
        """GET /pools?poolid=: the pool, its comment and its members."""
        if not proxmox_name(poolid, "pool"):
            raise ValueError("a pool is named as Proxmox names one")
        return answers.pool(self._get("pools", {"poolid": poolid}), poolid)

    def config(self, node: str, vmid: int, nic: str = "net0", deadline: float | None = None) -> VmConfig:
        """GET a VM's configuration, with its digest, its identity (its SMBIOS UUID), whether it turns a guest agent
        on, and the MAC of its network card nic (proxmox_nic's, net0 by default), within deadline seconds where
        given."""
        if not isinstance(nic, str) or not NIC.fullmatch(nic):
            raise ValueError("a network card is net0 to net99")
        node, vmid = _node(node), _vmid(vmid)
        if deadline is not None:
            deadline = _seconds(deadline)
        found = self._get(f"nodes/{node}/qemu/{vmid}/config", deadline=deadline)
        return answers.config(found, node, vmid, nic)

    def current(self, node: str, vmid: int) -> Current:
        """GET a VM's own state now, from the VM, never stale as the cluster's listing is."""
        node, vmid = _node(node), _vmid(vmid)
        return answers.current(self._get(f"nodes/{node}/qemu/{vmid}/status/current"), node, vmid)

    def cloudinit(self, node: str, vmid: int) -> dict[str, answers.Pending]:
        """GET a VM's cloud-init values by name, each as its cloud-init drive holds it and as Proxmox's next start would
        write it (answers.Pending)."""
        node, vmid = _node(node), _vmid(vmid)
        return answers.cloudinit(self._get(f"nodes/{node}/qemu/{vmid}/cloudinit"), vmid)

    def next_id(self) -> int:
        """GET /cluster/nextid: the lowest free VMID when asked, which another run may take first: a clone onto it
        that finds it taken asks again (card B4)."""
        return answers.next_id(self._get("cluster/nextid"))

    def node_status(self, node: str) -> NodeStatus:
        """GET a node's CPU threads and memory, which a VM's size is held to: Sys.Audit on the node, or Denied."""
        node = _node(node)
        return answers.node_status(self._get(f"nodes/{node}/status"), node)

    def task_status(self, node: str, upid: str) -> TaskStatus:
        """GET whether a task runs, and how it ended."""
        node, upid = _node(node), _upid(upid)
        return answers.task_status(self._get(f"nodes/{node}/tasks/{upid}/status"), node, upid)

    def clones_running(self, node: str, source: int) -> tuple[Running, ...]:
        """GET the clones of source that run on node, this token's own alone: Proxmox lists a token's own tasks to it,
        and every one where it holds Sys.Audit on the node, whose others are left out here."""
        node, source = _node(node), _vmid(source)
        query = {"source": "active", "typefilter": "qmclone", "vmid": str(source)}
        held = self._token
        user, _, tokenid = (held.id if isinstance(held, Token) else held.user if held else "").partition("!")
        found = answers.running(self._get(f"nodes/{node}/tasks", query), node)
        mine = ("qmclone", str(source), user, tokenid)
        return tuple(each for each in found if (each.type, each.id, each.user, each.tokenid) == mine)

    def task_log(self, node: str, upid: str, start: int = 0, limit: int = 50, deadline: float | None = None) -> TaskLog:
        """GET a task's log, limit lines from line start (0, the first), each made plain, within deadline seconds where
        given."""
        node, upid = _node(node), _upid(upid)
        if isinstance(start, bool) or not isinstance(start, int) or start < 0:
            raise ValueError("a log is read from a line number of 0 or more")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 0 < limit <= 10000:
            raise ValueError("a log is read 1 to 10000 lines at a time")
        if deadline is not None:
            deadline = _seconds(deadline)
        query = {"start": str(start), "limit": str(limit)}
        return answers.task_log(
            self._get(f"nodes/{node}/tasks/{upid}/log", query, deadline=deadline), node, upid, start
        )

    def storages(self, node: str, content: str = "images") -> tuple[Storage, ...]:
        """GET the node's enabled storages that hold content (images, a VM's disks, unless told), those the token may
        see."""
        node = _node(node)
        if not re.fullmatch(r"[a-z]{1,20}", content):
            raise ValueError("a storage's content is one word of Proxmox's: images, iso, import, ...")
        return answers.storages(self._get(f"nodes/{node}/storage", {"content": content, "enabled": "1"}), node)

    def bridges(self, node: str) -> tuple[Bridge, ...]:
        """GET the node's bridges, those the token may see."""
        node = _node(node)
        return answers.bridges(self._get(f"nodes/{node}/network", {"type": "any_local_bridge"}), node)

    def permissions(self, path: str) -> Permissions:
        """GET the privileges the token holds at an ACL path (/vms/<id>, /pool/<name>, /storage/<name>, ...)."""
        if not isinstance(path, str) or not ACL_PATH.fullmatch(path):
            raise ValueError("an ACL path is / or its parts, each a name Proxmox gives")
        return answers.permissions(self._get("access/permissions", {"path": path}), path)

    def read(self, path: str, query: Mapping[str, str] | None = None, deadline: float | None = None) -> Read:
        """GET any path below the API, with query, within deadline seconds where given, for status, whose every read it
        is (a VM's history, its pending changes, a running VM's system and file systems as its guest agent reports
        them, a storage's disks among them): its data as sent, frozen."""
        if not isinstance(path, str) or not READ_PATH.fullmatch(path):
            raise ValueError("a path below the API is its parts, each a name, an ID or a UPID")
        if query is not None and not all(isinstance(k, str) and isinstance(v, str) for k, v in query.items()):
            raise TypeError("a read's query is names and values, each a str")
        return answers.read(self._get(path, query, deadline), path)

    # ------------------------------------------------------------------------------------------- the guest agent ----

    def agent_interfaces(self, node: str, vmid: int, deadline: float | None = None) -> Interfaces:
        """GET what a VM's guest agent reports of its network cards (network-get-interfaces), on the agent's transport,
        whose reads wait AGENT_READ, within deadline seconds where given: the Interfaces, each card's plain values as
        the VM's agent reported them, which agent.address reads the VM's address from. Raises NotRunning for a VM that
        is not running, Denied for a token without the agent's privilege, and Refused while the agent does not answer
        yet (Proxmox's 500, "QEMU guest agent is not running", which it says of an agent turned off too: agent.py reads
        the configuration first); NoAgent for a VM whose configuration has no agent key, which Proxmox says before
        whether it runs."""
        node, vmid = _node(node), _vmid(vmid)
        if deadline is not None:
            deadline = _seconds(deadline)
        try:
            found = self._get(f"nodes/{node}/qemu/{vmid}/agent/network-get-interfaces", deadline=deadline, agent=True)
        except Refused as refused:
            if refused.status != REFUSED_STATUS:
                raise
            if NO_AGENT.fullmatch(refused.reason.strip()):
                failure: ProxmoxError = NoAgent(vmid)
            elif _stopped(refused.reason, vmid):
                failure = NotRunning(vmid)
            else:
                raise
        else:
            return answers.interfaces(found, node, vmid)
        raise failure

    # ------------------------------------------------------------------------------------------------ writes ----

    def clone(
        self,
        node: str,
        source: int,
        newid: int,
        name: str,
        pool: str,
        *,
        full: bool = True,
        storage: str | None = None,
        description: str | None = None,
    ) -> Task:
        """POST a clone of the VM or template source on node onto newid, named name, a member of pool once its task
        has ended - a full clone unless full is False, its disk on storage where one is named (a linked clone shares
        its source's, and names none), its notes description where one is given, over its source's: the Task, which
        follow() follows to its end. Raises Exists where newid is taken at the call; follow() raises it where the task
        finds it taken, in any of Proxmox's words for it. Either way the workflow asks for the next free VMID again, and
        nothing is ever deleted at newid, which on a host would be the VM of the run that came first. The new VM is
        proved by reading its own config once the task has ended OK - its identity, its MAC, its name - never by an ID
        a call returned: a module once returned the clone's source's VMID for a clone that made nothing. Where the call
        left and no answer came, the transport's Unknown: the clone may be running at newid with its UPID unknown, the
        new VM's configuration holding only its lock (clone) until the worker ends. It is settled by reading newid
        again - resources("vm") for whether a VM is there, config() for its lock - until that lock is gone, and never
        by a clone under another VMID before then (card G3). Locked is the source's: a clone waits on no lock of its
        own VM but newid's, which is Exists."""
        node, source, newid, pool = _node(node), _vmid(source), _vmid(newid), _pool(pool)
        if not isinstance(name, str) or not VM_NAME.fullmatch(name):
            raise ValueError("a VM's name is one Proxmox takes: letters, digits, dots and dashes")
        if not isinstance(full, bool):
            raise TypeError("full is True or False")
        form: dict[str, Any] = {"newid": newid, "name": name, "pool": pool, "full": int(full)}
        if storage is not None:
            if not full:
                raise ValueError("a linked clone shares its source's storage, and names none")
            if not proxmox_name(storage, "storage"):
                raise ValueError("a storage is named as Proxmox names one")
            form["storage"] = storage
        if description is not None:
            if not isinstance(description, str):
                raise TypeError("a description is a str")
            form["description"] = description
        upid = self._send("POST", f"nodes/{node}/qemu/{source}/clone", source, form=form, newid=newid)
        return answers.task(upid, node, "clone", newid, source)

    def _held(self, vm: Owned | Building, node: str, vmid: int, *, undone: str = "") -> VmConfig:
        """vm's configuration read now, held to what vm was judged on: Changed, with nothing sent, where another VM
        holds its VMID now (its SMBIOS UUID not vm's); and where undone names a call that cannot be undone and that
        Proxmox takes with no digest (a deletion, a conversion), where its configuration is not the one vm was judged
        on (a change made since, a stop that applied pending changes among them: judge it again from a read made
        after)."""
        one, on = ("the one owned", "owned on") if isinstance(vm, Owned) else ("the build VM", "judged a build VM on")
        now = self.config(node, vmid)
        if not _same(vm, now):
            raise Changed(vmid, f"is another VM than {one}, its SMBIOS UUID not the one read")
        if undone and now.digest != vm.digest:
            raise Changed(vmid, f"changed since the read it was {on}, and Proxmox's {undone} takes no digest")
        return now

    def _write(self, node: str, vmid: int, changes: Mapping[str, Any], digest: str) -> None:
        """PUT changes to VM vmid's configuration with digest, in one call: the one sender of a configuration's write,
        for write_config, with its Owned's digest, and edit_config, with that of the read it held and applied its edit
        to."""
        form = _changes(changes)
        if not isinstance(digest, str) or not DIGEST.fullmatch(digest):
            raise ValueError("a configuration's write sends the digest its read gave")
        form["digest"] = digest
        self._send("PUT", f"nodes/{node}/qemu/{vmid}/config", vmid, form=form)

    def write_config(self, vm: Owned, changes: Mapping[str, Any]) -> None:
        """PUT changes to the configuration of vm, an Owned, with the digest of the read it was owned on, in one call:
        Proxmox writes them only while the configuration is still that one, under the VM's lock, so that nothing is
        written to a VM that took its VMID since, nor over a change made since. changes' keys are those privileges.keys
        gives the write (delete, a list of them, removes those); tags are a list of tags, sent comma-joined; sshkeys is
        the keys' text, one a line, sent percent-encoded whole, and read back as Proxmox keeps it, encoded. Raises
        DigestMismatch where the configuration is not the one vm was owned on, nothing written: own it again from a
        read made now, or edit it (edit_config); Locked where a clone, a deletion or a backup holds the VM; and the
        transport's Unknown where the call left and no answer came: read the configuration to know, since it is never
        sent again. After a write, vm's digest is the read's before it: a second write_config of it is refused."""
        node, vmid = _owned(vm)
        self._write(node, vmid, changes, vm.digest)

    def edit_config(
        self, vm: Owned, edit: Callable[[VmConfig], Mapping[str, Any] | None], stop: threading.Event | None = None
    ) -> Mapping[str, Any]:
        """Read the configuration of vm, an Owned, apply edit to it - a function of the VmConfig read that returns
        write_config's changes, or nothing for none - and write them with the digest that read gave. Where another
        writer changed it in between, read it again and apply edit again, EDITS times in all, then raise
        DigestMismatch, which says so. Each read is held to vm's SMBIOS UUID first: Changed, with nothing sent and edit
        not applied, where another VM holds its VMID now. stop, the run's Context.stopping where it is given, is asked
        after each read: Unsent, nothing sent, once it is set. Returns the changes written, {} where edit asked for
        none."""
        node, vmid = _owned(vm)
        if not callable(edit):
            raise TypeError("edit is a function of the configuration read")
        stale: DigestMismatch | None = None
        for _ in range(EDITS):
            config = self._held(vm, node, vmid)
            _unstopped(stop, "configuration's write", vmid)
            changes = edit(config)
            if not changes:
                return {}
            try:
                self._write(node, vmid, changes, config.digest)
            except DigestMismatch as refused:
                stale = refused
                continue
            return dict(changes)
        assert stale is not None
        raise DigestMismatch(stale.vmid, stale.asked, EDITS)

    def resize(self, vm: Owned, disk: str, size: str, stop: threading.Event | None = None) -> Task:
        """PUT a disk of vm, an Owned, grown to size (40G), or by it (+8G): the Task. Its configuration is read first
        and held to vm's SMBIOS UUID (Changed, with nothing sent, where another VM holds its VMID now), and the resize
        sends that read's digest, which Proxmox holds the configuration to (DigestMismatch); stop, the run's
        Context.stopping where it is given, is asked after that read: Unsent, nothing sent, once it is set. Proxmox
        never shrinks a disk, and leaves one already that size as it is."""
        node, vmid = _owned(vm)
        if not isinstance(disk, str) or not DISK.fullmatch(disk):
            raise ValueError("a disk is scsi0, virtio0, sata0 or ide0, ...")
        if not isinstance(size, str) or not SIZE.fullmatch(size):
            raise ValueError("a size is a number of bytes or of K, M, G or T, + before one added")
        now = self._held(vm, node, vmid)
        _unstopped(stop, "resize", vmid)
        form = {"disk": disk, "size": size, "digest": now.digest}
        upid = self._send("PUT", f"nodes/{node}/qemu/{vmid}/resize", vmid, form=form)
        return answers.task(upid, node, "resize", vmid)

    def start(self, vm: Owned, stop: threading.Event | None = None) -> Task:
        """POST vm, an Owned, started: the Task. Proxmox's start takes no digest, so its configuration is read first and
        held to vm's SMBIOS UUID: Changed, with nothing sent, where another VM holds its VMID now; and stop, the run's
        Context.stopping where it is given, is asked after that read: Unsent, nothing sent, once it is set."""
        node, vmid = _owned(vm)
        self._held(vm, node, vmid)
        _unstopped(stop, "start", vmid)
        return answers.task(self._send("POST", f"nodes/{node}/qemu/{vmid}/status/start", vmid), node, "start", vmid)

    def shutdown(self, vm: Owned, timeout: int | None = None, force_stop: bool = False) -> Task:
        """POST vm, an Owned, shut down through its guest, waiting timeout seconds for it where given, and stopped then
        where force_stop says so: the Task. Held to vm's SMBIOS UUID first, as start is."""
        node, vmid = _owned(vm)
        form: dict[str, Any] = {}
        if timeout is not None:
            if isinstance(timeout, bool) or not isinstance(timeout, int) or timeout < 0:
                raise ValueError("a shutdown's timeout is a whole number of seconds")
            form["timeout"] = timeout
        if not isinstance(force_stop, bool):
            raise TypeError("force_stop is True or False")
        if force_stop:
            form["forceStop"] = 1
        self._held(vm, node, vmid)
        upid = self._send("POST", f"nodes/{node}/qemu/{vmid}/status/shutdown", vmid, form=form or None)
        return answers.task(upid, node, "shutdown", vmid)

    def reboot(self, vm: Owned, stop: threading.Event | None = None) -> Task:
        """POST vm, an Owned that runs, restarted by Proxmox, its guest shut down and the VM started again: the Task. A
        start by Proxmox makes the VM's cloud-init drive again, so a changed sshkeys reaches it, where a reboot from
        inside does not (experiments 42 and 43). Held to vm's SMBIOS UUID, and stop asked, first, as start does."""
        node, vmid = _owned(vm)
        self._held(vm, node, vmid)
        _unstopped(stop, "restart", vmid)
        return answers.task(self._send("POST", f"nodes/{node}/qemu/{vmid}/status/reboot", vmid), node, "reboot", vmid)

    def stop(self, vm: Owned) -> Task:
        """POST vm, an Owned, stopped at once, as pulling its power would: the Task. Held to vm's SMBIOS UUID first, as
        start is; an aged() one, a build VM a run left on its way to its deletion, to the digest its age was judged on
        too, as a deletion is: Changed, nothing sent, where its configuration changed since."""
        node, vmid = _owned(vm, stopping=True)
        self._held(vm, node, vmid, undone="stop" if vm.road in DELETED_ONLY else "")
        return answers.task(self._send("POST", f"nodes/{node}/qemu/{vmid}/status/stop", vmid), node, "stop", vmid)

    def to_template(self, vm: Building) -> Task:
        """POST vm, a Building - a stopped build VM of the asking run's own, which pve/ownership.py's building alone
        makes - made a template: the Task. A conversion cannot be undone and Proxmox takes it with no digest, so its
        configuration is read first and held to the read vm was judged on, its SMBIOS UUID and its digest, as a
        deletion's is: Changed, with nothing sent, where another VM holds its VMID now or its configuration changed
        since. Nothing else is ever made a template."""
        node, vmid = _building(vm)
        self._held(vm, node, vmid, undone="conversion")
        return answers.task(self._send("POST", f"nodes/{node}/qemu/{vmid}/template", vmid), node, "template", vmid)

    def delete(self, vm: Owned, purge: bool = False) -> Task:
        """DELETE vm, an Owned, with its disks, those its configuration no longer lists but that carry its VMID too
        (destroy-unreferenced-disks): the Task. Proxmox's deletion takes no digest, so its configuration is read again
        first and held to the read vm was owned on: Changed, with nothing sent, where another VM holds its VMID now, or
        its configuration is not that one (a change made since, a stop that applied pending changes among them: own it
        again from a read made after). Nothing else is changed on the host: without purge, which is sent only where a
        caller asks for it, Proxmox leaves its backup jobs, replication and HA as they are, and refuses to delete a VM a
        person put under HA or replication, as it refuses any deletion of one; with it, the VMID is taken out of each of
        them too, a change outside the VM."""
        node, vmid = _owned(vm, deleting=True)
        if not isinstance(purge, bool):
            raise TypeError("purge is True or False")
        self._held(vm, node, vmid, undone="deletion")
        query = {"destroy-unreferenced-disks": "1", **({"purge": "1"} if purge else {})}
        return answers.task(self._send("DELETE", f"nodes/{node}/qemu/{vmid}", vmid, query=query), node, "delete", vmid)

    # ----------------------------------------------------------------------------------------------- tasks ----

    def follow(self, task: Task, deadline: float | None = None, stop: threading.Event | None = None) -> TaskStatus:
        """Poll task's status until it ends, within deadline seconds (DEADLINES' for its kind where None), and never
        longer: each poll is held to what is left of it. stop, the run's Context.stopping where it is given, is read
        before each poll and waited on between them: once it is set, Stopped is raised and the task may go on on
        Proxmox, unfollowed; a poll already sent is never cut by it, and ends within its own limit; one that the run's
        stop made fail, its client closed under it (the transport's error marked closed: Closed, or the poll cut), is
        Stopped too, and any other failure is the poll's own, raised as itself though the run has stopped - Denied,
        Unverified or Malformed say what the host said. A phase that must finish, a deletion inside a shield, passes
        none.
        Returns the status of a task that ended a success: OK, or WARNINGS: <n>, which Proxmox counts one (its worker
        logged a warning and went on), with the last lines of its log in lines then, for the workflow to say. Raises
        TaskTimedOut where it still runs at the deadline; for one that ended otherwise, Exists for a clone whose VMID
        was taken, Locked for one that found its VM locked (a clone's, its source), by its lock or its configuration's
        file lock, DigestMismatch for one whose digest was stale, Denied for a privilege its task checked (a 403's
        words, its path and privileges), else TaskFailed with the last lines of its log. A poll that fails while the
        run goes on raises its own error - the transport's TimedOut, where one poll had no answer within its read's
        wait with time still left, its Unreachable, or the client's - and the task may then still run on Proxmox: the
        workflow follows it again by the Task it holds, or reads the VM. The log, read once the task has ended, is held
        to what is left of the same deadline and to stop, and never decides the outcome: where it cannot be read in
        that time, its read fails or the run stops, a success is returned with no lines, and a failure is TaskFailed
        with none. Stopped is only ever for a task left before its end was read: once its status says it ended,
        follow() says how, whatever stopped the run."""
        if not isinstance(task, Task):
            raise TypeError("follow() follows a Task a write answered")
        if stop is not None and not isinstance(stop, threading.Event):
            raise TypeError("stop is the run's threading.Event, Context.stopping, or None")
        seconds = DEADLINES[task.kind] if deadline is None else _seconds(deadline)
        end = time.monotonic() + seconds
        pauses = iter(POLLS)
        while True:
            if stop is not None and stop.is_set():
                raise Stopped(task)
            left = end - time.monotonic()
            if left <= 0:
                raise TaskTimedOut(task, seconds)
            try:
                status = answers.task_status(
                    self._get(f"nodes/{task.node}/tasks/{task.upid}/status", deadline=left), task.node, task.upid
                )
            except Exception as error:
                # A poll the run's stop made fail - its client closed under it, as a run's end may, the poll cut or its
                # transport found closed (the transport's mark, closed) - is the stop, never the poll's own error: the
                # task may go on on Proxmox either way. Any other failure is the poll's own, whether the run has
                # stopped or not: a refusal (Denied, Unverified, Malformed) says what the host said.
                if stop is not None and stop.is_set() and isinstance(error, TransportError) and error.closed:
                    raise Stopped(task) from error
                if not isinstance(error, TimedOut):
                    raise
                late = error
            else:
                if not status.running:
                    break
                pause = max(0.0, min(next(pauses, POLLS[-1]), end - time.monotonic()))
                if stop is None:
                    time.sleep(pause)
                elif stop.wait(pause):
                    raise Stopped(task)
                continue
            if end - time.monotonic() > 0:
                raise late
            raise TaskTimedOut(task, seconds)
        if status.ok:
            if not status.warnings:
                return status
            # The task's success is Proxmox's answer, read; its lines are a courtesy, never a reason to fail it.
            return dataclasses.replace(status, lines=self._last_lines(task, end, stop))
        error = status.entry.get("exitstatus")
        said = self._words(error if isinstance(error, str) else "", 400)
        asked = f"its {task.kind} task"
        held = task.source if task.source is not None else task.vmid
        made = task.vmid if task.kind in ("clone", "create") else None
        if task.volume is None and (failure := _refusal(said, held, asked, made)):
            raise failure
        if denied := IN_TASK_DENIED.fullmatch(said.strip()):
            raise Denied(403, asked, denied.group(1) or "", denied.group(2) or "")
        # The task's failure is Proxmox's answer, read: whatever the log's read meets, the run's stop among them, the
        # task is said failed, never Stopped, which is for a task left before its end.
        raise TaskFailed(task, said, self._last_lines(task, end, stop))

    def _last_lines(self, task: Task, end: float, stop: threading.Event | None) -> tuple[str, ...]:
        """The last LOG_LAST lines of an ended task's log, read LOG_PAGE lines a request and LOG_PAGES requests at
        most, each one line of plain text with the token's secret struck; each request held to what is left of
        follow()'s deadline, which ends at end (time.monotonic()'s), and stop read before it. No line, (), where a
        request failed, none of the deadline was left, or the run stopped, as for a log with none: lines read before
        then are not the last ones, and no caller tells the two apart."""
        kept: list[str] = []
        for page in range(LOG_PAGES):
            left = end - time.monotonic()
            if left <= 0 or (stop is not None and stop.is_set()):
                return ()
            try:
                read = self.task_log(task.node, task.upid, page * LOG_PAGE, LOG_PAGE, deadline=left)
            except (TransportError, ProxmoxError):
                return ()
            kept = (kept + list(read.lines))[-LOG_LAST:]
            if len(read.lines) < LOG_PAGE:
                break
        return tuple(self._words(line, 200) for line in kept)
