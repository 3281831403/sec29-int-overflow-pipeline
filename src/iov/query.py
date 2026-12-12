"""Question screening and row assembly.

A question names a lane, a floor on overflows and a cap on rows.  Screening is
strict: exactly those three keys, a lane shaped like a name, a floor inside the
documented span and a cap inside its own.  A refused question moves nothing.

A row is one operation of the named lane: how many readings overflowed and that
count in ten-thousandths of the lane's readings for the operation.  Operations
below the floor are dropped, the rest come out by share, then by count, then by
name, and only then is the list cut.
"""

from __future__ import annotations

import re

from . import OPS, Tally

_LANE = re.compile(r"^ln-[a-z]{3,8}$")

_KEYS = frozenset(("lane", "min_overflows", "take"))
_FLOOR_SPAN = (0, 8)
_TAKE_SPAN = (1, 12)


def valid(spec):
    """Return ``(ok, reason)`` for a question."""
    if not isinstance(spec, dict):
        return False, "spec_shape"
    if set(spec) != _KEYS:
        return False, "spec_keys"
    lane = spec["lane"]
    if not isinstance(lane, str) or not _LANE.match(lane):
        return False, "spec_lane"
    for key, (low, high) in (("min_overflows", _FLOOR_SPAN), ("take", _TAKE_SPAN)):
        value = spec[key]
        if isinstance(value, bool) or not isinstance(value, int):
            return False, "spec_" + key
        if not low <= value <= high:
            return False, "spec_" + key
    return True, ""


def rank(row):
    """Order rows by share, then by count, then by name."""
    return (-row["ratio_bp"], -row["overflow"], row["op"])


def run(index, memo, spec, tally=None):
    """Assemble the rows for an already screened question."""
    tally = Tally() if tally is None else tally
    lane = spec["lane"]
    floor = spec["min_overflows"]
    take = spec["take"]
    tally.charge(1)
    key = (lane, floor, take)
    ready = memo.take(key)
    if ready is not None:
        return [dict(row) for row in ready]
    counts = index["counts"]
    rows = []
    for op in index["groups"].get(lane, {}).keys():
        tally.charge(2)
        overflow, total = counts[(lane, op)]
        tally.charge(4)
        if overflow < floor:
            continue
        rows.append({"op": op, "overflow": overflow, "ratio_bp": overflow * 10000 // total})
    rows.sort(key=rank)
    rows = rows[:take]
    memo.hold(key, rows)
    return [dict(row) for row in rows]
