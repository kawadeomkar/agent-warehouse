"""The one lookup layer 1's child is given of its own: a secret of the run that started it, by the name the run declared
for it, asked of the run over the socket in the run's directory that AGENT_WAREHOUSE_SECRETS names, registered as
Ansible's own secret, so that what Ansible prints masks it, and returned unsafe, never a template (docs/architecture/
engine.md §16.10). A name the run did not declare, a socket that is not there and an answer that is no secret's fail
the lookup, by a sentence that holds no secret."""

import json
import os
import socket

from ansible.errors import AnsibleLookupError
from ansible.module_utils.secrets import register_secret
from ansible.plugins.lookup import LookupBase
from ansible.utils.unsafe_proxy import wrap_var

VARIABLE = "AGENT_WAREHOUSE_SECRETS"
TIMEOUT = 30
MOST = 64 * 1024


def ask(path: str, name: str) -> str:
    """The secret the run declared as name, asked over the socket at path: its value, a str."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as asking:
        asking.settimeout(TIMEOUT)
        asking.connect(path)
        asking.sendall(json.dumps({"name": name}).encode() + b"\n")
        data = b""
        while not data.endswith(b"\n") and len(data) <= MOST:
            chunk = asking.recv(4096)
            if not chunk:
                break
            data += chunk
    answer = json.loads(data.decode("utf-8")) if data.endswith(b"\n") else None
    if not isinstance(answer, dict) or not isinstance(answer.get("value", answer.get("refused")), str):
        raise AnsibleLookupError(f"aw_secret: the run gave no secret for {name!r}")
    if "refused" in answer:
        raise AnsibleLookupError(f"aw_secret: {answer['refused']}")
    return answer["value"]


class LookupModule(LookupBase):
    def run(  # pyrefly: ignore[bad-override]
        self, terms: list[object], variables: dict[str, object] | None = None, **kwargs: object
    ) -> list[object]:
        path = os.environ.get(VARIABLE, "")
        if not path or kwargs:
            raise AnsibleLookupError(f"aw_secret takes a name alone, from a run that names its socket in {VARIABLE}")
        found: list[object] = []
        for name in terms:
            if not isinstance(name, str):
                raise AnsibleLookupError("aw_secret takes a secret's name, a string")
            try:
                found.append(wrap_var(register_secret(ask(path, name))))
            except (OSError, ValueError) as error:
                raise AnsibleLookupError(f"aw_secret: the run could not be asked for {name!r}: {error}") from None
        return found
