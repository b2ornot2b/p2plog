"""TOON encoder — Token-Optimized Object Notation for list[dict].

Format:
    [N]{field1,field2,...}:
    val1,val2,...
    val1,val2,...

~40% fewer tokens than JSON for tabular data.
"""
from __future__ import annotations

import re

_NEEDS_QUOTE = re.compile(r'[,"\n\r]')


def _quote(v: object) -> str:
    s = "" if v is None else str(v)
    if _NEEDS_QUOTE.search(s):
        return '"' + s.replace('"', '""') + '"'
    return s


def encode(rows: list[dict[str, object]]) -> str:
    if not rows:
        return "[0]{}:\n"
    keys = list(rows[0].keys())
    lines = [f"[{len(rows)}]{{{','.join(keys)}}}:"]
    for row in rows:
        lines.append(",".join(_quote(row.get(k)) for k in keys))
    return "\n".join(lines) + "\n"
