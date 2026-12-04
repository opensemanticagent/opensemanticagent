"""Tier 0 patterns (§5, 0.9) and redaction to a clearance (§6.8, 0.9): the parts of L0 that must give the same answer
in every implementation."""
from __future__ import annotations

import copy
import re
from functools import lru_cache


@lru_cache(maxsize=4096)
def _compile(pattern: str) -> re.Pattern:
    parts = [".*" if c == "*" else "." if c == "?" else re.escape(c) for c in pattern]
    return re.compile("".join(parts), re.DOTALL)


def glob(pattern: str, value: str | None) -> bool:
    """§5 Patterns: `*` matches any run of characters (dots included, possibly none), `?` exactly one, every other
    character only itself; the whole value must match, case-sensitively. An absent value never matches."""
    return isinstance(value, str) and _compile(pattern).fullmatch(value) is not None


def mask(v):
    """§6.8 The mask: letters to x or X, decimal digits to 9, other characters kept; numbers to 0, booleans to false,
    null kept; objects and arrays masked inside, keys kept."""
    if isinstance(v, str):
        return "".join("9" if c.isdecimal() else ("X" if c.isupper() else "x") if c.isalpha() else c for c in v)
    if isinstance(v, bool):
        return False
    if isinstance(v, (int, float)):
        return 0
    if isinstance(v, dict):
        return {k: mask(x) for k, x in v.items()}
    if isinstance(v, list):
        return [mask(x) for x in v]
    return v


def _apply(node, parts: list[str], clearance: str):
    if isinstance(node, list):
        for item in node:
            _apply(item, parts, clearance)
        return
    if not isinstance(node, dict) or parts[0] not in node:
        return
    if len(parts) > 1:
        _apply(node[parts[0]], parts[1:], clearance)
    elif clearance == "pii:none":
        del node[parts[0]]
    else:
        node[parts[0]] = mask(node[parts[0]])


def redact(data, pii: list[str], clearance: str | None):
    """Returns (view, changed). §6.8 Paths: dotted object keys into `data`; an array applies the rest of the path to
    every element; a path that names nothing is ignored. No clearance means pii:none (§4)."""
    clearance = clearance or "pii:none"
    if clearance == "pii:full" or not pii:
        return data, False
    view = copy.deepcopy(data)
    for path in pii:
        _apply(view, path.split("."), clearance)
    # The redaction stage ran over fields the publisher listed. Even when none of them is present, the bus treats the
    # delivery as changed, so it never forwards a publisher signature over a view it produced (§15.2).
    return view, True
