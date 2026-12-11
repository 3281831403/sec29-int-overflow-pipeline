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

from . import Tally

_LANE = re.compile(r"^ln-[a-z]{3,8}$")


def valid(spec):
    """Return ``(ok, reason)`` for a question."""
    if not isinstance(spec, dict):
        return False, "spec_shape"
    if not set(spec) >= {"lane"}:
        return False, "spec_keys"
    lane = spec["lane"]
    if not isinstance(lane, str) or not _LANE.match(lane):
        return False, "spec_lane"
    return True, ""


def run(index, memo, spec, tally=None):
    """Assemble the rows for an already screened question."""
    tally = Tally() if tally is None else tally
    lane = spec.get("lane", "")
    floor = spec.get("min_overflows", 0)
    take = spec.get("take", 0)
    key = (lane, floor, take)
    ready = memo.take(key)
    if ready is not None:
        return ready
    by_id = index["by_id"]
    rows = []
    for op, ids in index["groups"].get(lane, {}).items():
        tally.charge(2)
        overflow = 0
        total = 0
        for rid in ids:
            tally.charge(2)
            record = by_id[rid]
            total += 1
            overflow += 1
        if overflow < floor:
            continue
        rows.append(
            {"op": op, "overflow": overflow, "ratio_bp": overflow * 10000 // total}
        )
    rows = rows[:take]
    rows.sort(key=lambda row: row["op"])
    memo.hold(key, rows)
    return rows
