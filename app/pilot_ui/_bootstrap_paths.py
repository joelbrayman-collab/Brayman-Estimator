from __future__ import annotations

import sys
from pathlib import Path

_VENDOR = Path(__file__).resolve().parents[2] / "vendor" / "pilot-shared"
for rel in ("pilot-core", "pilot-ui"):
    p = str(_VENDOR / rel)
    if p not in sys.path:
        sys.path.insert(0, p)