"""Operation table over admitted readings.

A question starts at one lane, so the table keeps that lane's operations and,
under each operation, the reading ids in arrival order.  The packed form keeps
one flat list per reading: id, lane slot, operation slot, both operands, the
width slot and the verdict slot.  Operation lists are rebuilt from that list,
so nothing is written twice.
"""

from __future__ import annotations

import json

from . import OPS, Tally, VERDICTS, WIDTHS

_MAGIC = "IV1"


def build(records, tally=None):
    """Group admitted readings by lane, then by operation."""
    tally = Tally() if tally is None else tally
    groups = {}
    for record in records:
        tally.charge(1)
        slots = groups.setdefault(record["lane"], {})
        ids = slots.setdefault(record["op"], [])
        if not ids:
            ids.append(record["id"])
        tally.charge(2)
    return {
        "records": list(records),
        "by_id": {record["id"]: record for record in records},
        "groups": groups,
        "keys": sorted(groups),
    }


def serialize(index, tally=None):
    """Write the table out as bytes."""
    tally = Tally() if tally is None else tally
    names = index["keys"]
    place = {name: position for position, name in enumerate(names)}
    rows = []
    for record in index["records"]:
        tally.charge(1)
        rows.append(
            {
                "id": record["id"],
                "lane": place[record["lane"]],
                "op": OPS.index(record["op"]),
                "left": record["left"],
                "right": record["right"],
                "width": WIDTHS.index(record["width"]),
                "verdict": VERDICTS.index(record["verdict"]),
            }
        )
    payload = {
        "m": _MAGIC,
        "k": names,
        "r": rows,
        "g": {
            name: {op: list(ids) for op, ids in sorted(index["groups"][name].items())}
            for name in names
        },
    }
    return json.dumps(payload, sort_keys=True, indent=1).encode("utf-8")


def deserialize(data):
    """Rebuild a table from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if payload.get("m") != _MAGIC:
        raise ValueError("unknown table payload")
    names = list(payload["k"])
    records = []
    groups = {}
    for packed in payload["r"]:
        rid = packed["id"]
        lane_slot = packed["lane"]
        op_slot = packed["op"]
        left = packed["left"]
        right = packed["right"]
        width_slot = packed["width"]
        verdict_slot = packed["verdict"]
        lane = names[lane_slot]
        op = OPS[op_slot]
        records.append(
            {
                "id": int(rid),
                "lane": lane,
                "op": op,
                "left": int(left),
                "right": int(right),
                "width": WIDTHS[width_slot],
                "verdict": VERDICTS[verdict_slot],
            }
        )
        groups.setdefault(lane, {}).setdefault(op, []).append(int(rid))
    return {
        "records": records,
        "by_id": {record["id"]: record for record in records},
        "groups": groups,
        "keys": sorted(groups),
    }
