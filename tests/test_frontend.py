from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
SHARED = ["pixels.js", *(f"fonts/{p.name}" for p in (ROOT / "docs/fonts").iterdir())]


@pytest.mark.parametrize("name", SHARED)
def test_landing_page_and_app_share_the_same_art(name):
    """GitHub Pages serves only docs/ and the app only frontend/, so both hold a copy."""

    assert (ROOT / "docs" / name).read_bytes() == (ROOT / "frontend" / name).read_bytes()
