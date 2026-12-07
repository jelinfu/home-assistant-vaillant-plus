"""Pytest configuration ensuring project root and HA stubs are loaded."""
from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.ha_stubs import install_ha_stubs  # noqa: E402

install_ha_stubs()
