"""The browser job's one option, --shots <folder>: test_page_on_a_phone.py's shots of every screen, written there for
people's eyes and never asserted; CI keeps the folder as an artifact (docs/development/testing.md)."""

from __future__ import annotations

from pathlib import Path

import pytest


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--shots",
        type=Path,
        default=None,
        metavar="FOLDER",
        help="write a full-page shot of every screen into FOLDER, at four sizes, light and dark",
    )


@pytest.fixture(scope="session")
def shots(request: pytest.FixtureRequest) -> Path | None:
    """The folder --shots names, made; None without it."""
    folder: Path | None = request.config.getoption("shots")
    if folder is not None:
        folder.mkdir(parents=True, exist_ok=True)
    return folder
