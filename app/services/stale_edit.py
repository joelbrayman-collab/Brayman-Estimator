"""Two open tabs on one record (V2-006): a form carries the values it was opened with (its basis). On save, a field the person did not
change keeps whatever is stored now, a field they changed is saved, and a field they changed that someone else also changed to something
different is a clash: nothing is saved and the person is told in words which field and what it says now. A form with no basis (an old
page) saves as before."""
from __future__ import annotations

import json
from typing import Dict, List, Optional, Tuple


def basis_of(values: Dict[str, str]) -> str:
    return json.dumps({k: ("" if v is None else str(v)) for k, v in values.items()}, sort_keys=True, separators=(",", ":"))


def read_basis(raw: Optional[str]) -> Optional[Dict[str, str]]:
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return {str(k): ("" if v is None else str(v)) for k, v in data.items()} if isinstance(data, dict) else None


def merge(basis: Dict[str, str], submitted: Dict[str, str], current: Dict[str, str]) -> Tuple[Dict[str, str], List[str]]:
    merged, clashes = dict(current), []
    for field, mine in submitted.items():
        opened = basis.get(field)
        now = current.get(field, "")
        if opened is None or mine == opened:
            continue  # not changed in this tab: keep what is stored now
        if now == opened or now == mine:
            merged[field] = mine
        else:
            clashes.append(field)
    return merged, clashes
