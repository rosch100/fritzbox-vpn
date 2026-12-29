"""Brand assets shipped with the integration (official fritzbox_vpn artwork).

The files are byte-identical copies of the domain's entry in the official
Home Assistant brands repository (custom_integrations/fritzbox_vpn).
Since HA 2026.3.0 custom integrations ship their brand icons locally;
dark variants exist only if the catalog entry provides them.
"""

import struct
from pathlib import Path

BRAND_DIR = (
    Path(__file__).resolve().parent.parent
    / "custom_components"
    / "fritzbox_vpn"
    / "brand"
)


def _png_dimensions(path: Path) -> tuple[int, int]:
    """Width/height from the PNG IHDR chunk (stdlib only)."""
    data = path.read_bytes()[:24]
    assert data[:8] == b"\x89PNG\r\n\x1a\n", f"{path.name} is not a PNG file"
    return struct.unpack(">II", data[16:24])


def test_brand_icon_files_exist_and_are_square() -> None:
    """Icon must be square: 256px standard, 512px @2x (brands spec)."""
    assert _png_dimensions(BRAND_DIR / "icon.png") == (256, 256)
    assert _png_dimensions(BRAND_DIR / "icon@2x.png") == (512, 512)


def test_brand_logo_files_exist_with_catalog_dimensions() -> None:
    """Logo dimensions are pinned to the catalog entry (256px / 512px wide)."""
    assert _png_dimensions(BRAND_DIR / "logo.png") == (256, 171)
    assert _png_dimensions(BRAND_DIR / "logo@2x.png") == (512, 341)
