"""The shell every screen but the bare pages is drawn in: what of a request it shows, built once per request by
app.render, and the icons its sprite holds, each named by the one maker of its fragment
(docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Literal

Nav = Literal["fleet", "new", "runs", "settings", "hosts", "credentials", "control", "setup", "operations"]
ICONS: Final = frozenset(
    {"fleet", "new", "runs", "settings", "hosts", "credentials", "control", "setup", "operations", "more"}
)


@dataclass(frozen=True)
class Shell:
    """The shell of one screen: the nav item it is under, marked aria-current, and the session's device."""

    active: Nav
    device: str


def icon_href(name: object) -> str:
    """The sprite's fragment of an icon, #i-<name>, for a name of ICONS; refused with ValueError otherwise."""
    if not isinstance(name, str) or name not in ICONS:
        raise ValueError("an icon is named by one of the sprite's")
    return f"#i-{name}"
