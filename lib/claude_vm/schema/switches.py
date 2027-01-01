"""The switch-off list (`OFF`): each setting an agent gives for a run with no dialog, with the one value that does less
(docs/architecture/security-model.md#agents-through-mcp). `REMOVES` are those that take something off a machine past the
run, `CREATES` those only for a VM the run creates. `off` says whether one `--set` word is on the list, `refusal` why a
run's words are not all on it, never with a value. Standard library only.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Final

NAMES: Final = (
    "claude_sessions_sync",
    "claude_memory_sync",
    "claude_history_sync",
    "claude_instructions_sync",
    "claude_settings_sync",
    "claude_plugins_sync",
    "claude_extensions_sync",
    "repo_sync",
    "repo_sync_ignored",
    "deploy_code",
    "deploy_sign_in",
    "claude_code_remote_control",
)
CREATES: Final[Mapping[str, str]] = MappingProxyType({"vpn": "none"})
OFF: Final[Mapping[str, str]] = MappingProxyType({**dict.fromkeys(NAMES, "false"), **CREATES})
REMOVES: Final = frozenset({"claude_code_remote_control"})
_NAMEABLE = re.compile(r"[a-z][a-z0-9_]{0,63}")
LISTED: Final = ", ".join(f"{name}={value}" for name, value in OFF.items())
REFUSED: Final = (
    "{entry} is not on the switch-off list, which an agent gives for one run with no dialog: each of {listed}, that"
    " value alone. Any other value is settings_set's, with its dialog"
)
CREATING: Final = "{entry} is deploy's alone, for a VM its run creates, which joins no tailnet: code creates none"


def off(word: str) -> bool:
    """Whether word, one --set word, switches a setting of the list off: name=value exactly, the list's value."""
    name, equals, value = word.partition("=")
    return bool(equals) and OFF.get(name) == value


def refusal(words: Sequence[str], *, creates: bool = True) -> str | None:
    """Why words, a run's --set words, are not all on the list, naming the first that is not by its name where it is a
    setting's and never its value, or, of a run that creates no VM (creates false), is one of CREATES; None where every
    one is."""
    for word in words:
        if not (isinstance(word, str) and off(word)):
            name = word.partition("=")[0] if isinstance(word, str) else ""
            entry = f"set {name}" if _NAMEABLE.fullmatch(name) else "an entry of set"
            return REFUSED.format(entry=entry, listed=LISTED)
        if not creates and word.partition("=")[0] in CREATES:
            return CREATING.format(entry=f"set {word}")
    return None
