"""The switch-off list (`OFF`): each setting an agent gives for one run with no dialog, with the one value, spelled as
`--set` spells it, that does less (docs/architecture/security-model.md#agents-through-mcp). `REMOVES` are those that
take something off a machine past the run. `off` says whether one `--set` word is on the list, and `refusal` why a
run's words are not all on it, naming the list and never a value. Standard library only.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Final

OFF: Final[Mapping[str, str]] = MappingProxyType(
    dict.fromkeys(
        (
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
        ),
        "false",
    )
)
REMOVES: Final = frozenset({"claude_code_remote_control"})
_NAMEABLE = re.compile(r"[a-z][a-z0-9_]{0,63}")
LISTED: Final = ", ".join(f"{name}={value}" for name, value in OFF.items())
REFUSED: Final = (
    "{entry} is not on the switch-off list, which an agent gives for one run with no dialog: each of {listed}, that"
    " value alone. Any other value is settings_set's, with its dialog"
)


def off(word: str) -> bool:
    """Whether word, one --set word, switches a setting of the list off: name=value exactly, the list's value."""
    name, equals, value = word.partition("=")
    return bool(equals) and OFF.get(name) == value


def refusal(words: Sequence[str]) -> str | None:
    """Why words, a run's --set words, are not all on the list, naming the first that is not by its name where it is a
    setting's and never its value; None where every one is."""
    for word in words:
        if not (isinstance(word, str) and off(word)):
            name = word.partition("=")[0] if isinstance(word, str) else ""
            entry = f"set {name}" if _NAMEABLE.fullmatch(name) else "an entry of set"
            return REFUSED.format(entry=entry, listed=LISTED)
    return None
