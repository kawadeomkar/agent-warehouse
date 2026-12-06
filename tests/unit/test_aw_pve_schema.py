"""The oracle of the Proxmox client's requests (tests/unit/pve_schema.py; docs/architecture/testing.md §11.4).

Every test of tests/unit/test_aw_pve_*.py, this one among them, runs under the recorder. The tests that read the
schema's extract, which nothing commits (O16, item 1), are skipped by NEEDS_EXTRACT where it is absent; the extract's
own reader is held on a schema of a few made-up paths, which needs no extract."""

from __future__ import annotations

import json

import pve_schema
import pytest
from pve_schema import NEEDS_EXTRACT, Schema, extract, recording, schema

from claude_vm.pve import pin
from claude_vm.pve.client import Proxmox, Token
from claude_vm.secret import Secret
from claude_vm.vendors.transport import Unreachable

CONFIG = "nodes/pve/qemu/100/config"
CLONE = "nodes/pve/qemu/9000/clone"
APIDOC = "const apiSchema = {};\nlet method2cmd = {{}};\n"
MADE_UP = [
    {
        "path": "/nodes",
        "info": {"GET": {"parameters": {"properties": {}}}},
        "children": [
            {
                "path": "/nodes/{node}",
                "info": {},
                "children": [
                    {
                        "path": "/nodes/{node}/config",
                        "info": {
                            "GET": {},
                            "PUT": {
                                "parameters": {
                                    "properties": {
                                        "node": {"type": "string"},
                                        "note": {"maxLength": 4},
                                        "net[n]": {"description": "A network device (n is 0 to 3)."},
                                        "ide[n]": {"description": "A disk."},
                                    }
                                }
                            },
                        },
                    },
                    {"path": "/nodes/{node}/status", "info": {"GET": {"parameters": {"properties": {}}}}},
                ],
            },
            {"path": "/nodes/local", "info": {"POST": {}}},
        ],
    }
]


def _made_up() -> Schema:
    return Schema(extract(APIDOC.format(json.dumps(MADE_UP))))


def test_the_extract_reads_every_path_its_methods_and_their_parameters_maxlength():
    assert extract(APIDOC.format(json.dumps(MADE_UP))) == {
        "/nodes": {"GET": {}},
        "/nodes/local": {"POST": {}},
        "/nodes/{node}": {},
        "/nodes/{node}/config": {
            "GET": {},
            "PUT": {"ide[n]": {}, "net[n]": {"most": 3}, "node": {}, "note": {"maxLength": 4}},
        },
        "/nodes/{node}/status": {"GET": {}},
    }


def test_a_path_is_its_schemas_path_by_its_segments_a_literal_first():
    made_up = _made_up()
    assert made_up.route("nodes/pve%2Done/config") == "/nodes/{node}/config"
    assert made_up.route("nodes/local") == "/nodes/local"
    assert made_up.route("nodes/other") == "/nodes/{node}"
    assert made_up.route("nodes/pve/config/more") is None
    assert made_up.route("nodes//config") is None
    assert made_up.faults("POST", "nodes/local", []) == []
    assert made_up.faults("PUT", "nodes/pve/config", [("note", "four"), ("net3", "x")]) == []


def test_an_index_is_digits_with_no_leading_zero_held_to_the_schemas_most_n_where_it_states_one():
    made_up = _made_up()
    none = "PUT nodes/pve/config: the schema's PUT /nodes/{node}/config defines no parameter"
    assert made_up.faults("PUT", "nodes/pve/config", [("net0", "x"), ("net3", "x"), ("ide99", "x")]) == []
    assert made_up.faults("PUT", "nodes/pve/config", [("net03", "x"), ("net[n]", "x"), ("net", "x")]) == [
        f"{none} net03",
        f"{none} net[n]",
        f"{none} net",
    ]
    assert made_up.faults("PUT", "nodes/pve/config", [("net4", "x")]) == [
        "PUT nodes/pve/config: net4 is past the schema's net[n], n 0 to 3"
    ]


def test_each_value_of_a_list_is_held_to_its_maxlength_and_a_secrets_is_not_read():
    """A Secret's str is its mark, whose length is not its value's, and only REVEALS' modules reveal it."""
    made_up = _made_up()
    assert made_up.faults("PUT", "nodes/pve/config", [("note", ["four", "fives"])]) == [
        "PUT nodes/pve/config: note is 5 characters, past the schema's maxLength 4"
    ]
    assert made_up.faults("PUT", "nodes/pve/config", [("note", Secret("longer than four"))]) == []


def test_the_mark_names_the_extract_and_the_script_that_makes_it():
    assert NEEDS_EXTRACT.name == "skipif"
    reason = NEEDS_EXTRACT.kwargs["reason"]
    assert "tests/unit/pve_schema.json" in reason
    assert "tests/unit/pve_schema.py <apidoc.js>" in reason


class _StandIn:
    def request(self, method, path, **kwargs):
        raise LookupError(path)


def test_the_recorder_holds_the_client_past_its_refusals():
    """Whatever transport the client holds, a test's stand-in among them, and before anything is sent."""
    client = Proxmox("https://127.0.0.1:9", pin.kept(None), Token("aw@pve!aw", Secret("not-a-secret")))
    agent = "nodes/pve/qemu/100/agent/network-get-interfaces"
    before = Proxmox._deliver
    with recording() as sent:
        with pytest.raises(Unreachable):
            client.version(deadline=1)
        with pytest.raises(Unreachable):
            client._request("GET", agent, deadline=1, agent=True)
        with pytest.raises(ValueError, match="sends the digest"):
            client._request("PUT", CONFIG, form={"name": "one"})
        client._transport = _StandIn()
        with pytest.raises(LookupError):
            client._request("GET", "cluster/resources", {"type": "vm"})
    assert sent == [("GET", "version", []), ("GET", agent, []), ("GET", "cluster/resources", [("type", "vm")])]
    assert Proxmox._deliver is before


@NEEDS_EXTRACT
def test_every_test_of_the_clients_files_runs_under_the_recorder():
    assert hasattr(Proxmox._deliver, "__wrapped__")
    assert pve_schema.CLIENTS == "test_aw_pve_"


@NEEDS_EXTRACT
def test_a_planted_wrong_parameter_fails():
    assert schema().faults("GET", "cluster/resources", [("type", "vm")]) == []
    assert schema().faults("GET", "cluster/resources", [("kind", "vm")]) == [
        "GET cluster/resources: the schema's GET /cluster/resources defines no parameter kind"
    ]


@NEEDS_EXTRACT
def test_a_planted_method_the_path_does_not_have_fails():
    assert schema().faults("GET", "version", []) == []
    (fault,) = schema().faults("DELETE", "version", [])
    assert fault.startswith("DELETE version: the schema's /version has no DELETE")


@NEEDS_EXTRACT
def test_a_planted_path_the_schema_does_not_have_fails():
    assert schema().faults("GET", "nodes/pve/qemu/100/nothing", []) == [
        "GET nodes/pve/qemu/100/nothing: the schema has no such path"
    ]


@NEEDS_EXTRACT
def test_ipconfig7_is_the_schemas_ipconfig_n_and_ipconfig_alone_fails():
    """The schema states no most n for ipconfig[n] or net[n], so ipconfig32 passes; scsi[n]'s is 30."""
    none = f"PUT {CONFIG}: the schema's PUT /nodes/{{node}}/qemu/{{vmid}}/config defines no parameter"
    sent = [("ipconfig7", "ip=dhcp"), ("net0", "virtio,bridge=vmbr0"), ("ipconfig32", "ip=dhcp"), ("scsi30", "x")]
    assert schema().faults("PUT", CONFIG, sent) == []
    assert schema().faults("PUT", CONFIG, [("ipconfig", "x"), ("ipconfig007", "x"), ("ipconfig[n]", "x")]) == [
        f"{none} ipconfig",
        f"{none} ipconfig007",
        f"{none} ipconfig[n]",
    ]
    assert schema().faults("PUT", CONFIG, [("scsi31", "x")]) == [
        f"PUT {CONFIG}: scsi31 is past the schema's scsi[n], n 0 to 30"
    ]


@NEEDS_EXTRACT
def test_a_digest_of_41_characters_fails():
    assert schema().faults("PUT", CONFIG, [("digest", "0" * 40)]) == []
    assert schema().faults("PUT", CONFIG, [("digest", "0" * 41)]) == [
        f"PUT {CONFIG}: digest is 41 characters, past the schema's maxLength 40"
    ]


@NEEDS_EXTRACT
def test_a_configuration_writes_description_of_8193_characters_fails_where_a_clones_passes():
    assert schema().faults("PUT", CONFIG, [("description", "x" * 8192)]) == []
    assert schema().faults("PUT", CONFIG, [("description", "x" * 8193)]) == [
        f"PUT {CONFIG}: description is 8193 characters, past the schema's maxLength 8192"
    ]
    assert schema().faults("POST", CLONE, [("newid", 101), ("description", "x" * 65536)]) == []
