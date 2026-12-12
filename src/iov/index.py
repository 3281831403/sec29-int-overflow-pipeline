"""Operation table over admitted readings.

A question starts at one lane, so the table keeps that lane's operations and,
under each operation, the reading ids in arrival order.  The packed form keeps
one flat row per reading: lane slot, operation slot, both operands and the width
slot.  The verdict follows from the expression, so it is not written down; the
operation lists and the per-operation counters are rebuilt from the packed rows,
so nothing is written twice.
"""

from __future__ import annotations

import json

from . import OPS, Tally, WIDTHS
from .ingest import fits, widen

_MAGIC = "IV2"


def _counts_of(records):
    """Per ``(lane, op)`` pair: ``[overflow, total]``."""
    counts = {}
    for record in records:
        slot = counts.setdefault((record["lane"], record["op"]), [0, 0])
        slot[1] += 1
        if record["verdict"] == "overflow":
            slot[0] += 1
    return counts


def build(records, tally=None):
    """Group admitted readings by lane, then by operation."""
    tally = Tally() if tally is None else tally
    groups = {}
    for record in records:
        tally.charge(1)
        groups.setdefault(record["lane"], {}).setdefault(record["op"], []).append(
            record["id"]
        )
    keys = sorted(groups)
    used_ops = {record["op"] for record in records}
    return {
        "records": list(records),
        "by_id": {record["id"]: record for record in records},
        "groups": groups,
        "keys": keys,
        "ops": [op for op in OPS if op in used_ops],
        "counts": _counts_of(records),
        "refused": {},
    }


def serialize(index, tally=None):
    """Write the table out as bytes."""
    tally = Tally() if tally is None else tally
    names = index["keys"]
    place = {name: position for position, name in enumerate(names)}
    ops = index["ops"]
    op_place = {op: position for position, op in enumerate(ops)}
    rows = []
    for record in index["records"]:
        tally.charge(1)
        rows.append(
            [
                place[record["lane"]],
                op_place[record["op"]],
                record["left"],
                record["right"],
                WIDTHS.index(record["width"]),
            ]
        )
    payload = {"m": _MAGIC, "k": names, "o": ops, "r": rows}
    return json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")


def deserialize(data):
    """Rebuild a table from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if payload.get("m") != _MAGIC:
        raise ValueError("unknown table payload")
    names = list(payload["k"])
    ops = list(payload["o"])
    records = []
    groups = {}
    for packed in payload["r"]:
        lane_slot, op_slot, left, right, width_slot = packed
        lane = names[lane_slot]
        op = ops[op_slot]
        width = WIDTHS[width_slot]
        record = {
            "id": len(records),
            "lane": lane,
            "op": op,
            "left": int(left),
            "right": int(right),
            "width": width,
            "verdict": "fits" if fits(widen(op, left, right, width), width) else "overflow",
        }
        records.append(record)
        groups.setdefault(lane, {}).setdefault(op, []).append(record["id"])
    return {
        "records": records,
        "by_id": {record["id"]: record for record in records},
        "groups": groups,
        "keys": sorted(groups),
        "ops": ops,
        "counts": _counts_of(records),
        "refused": {},
    }
