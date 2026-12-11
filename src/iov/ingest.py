"""Intake for the widening report.

Five colon separated fields per line: lane, operation, left operand, right
operand and width.  A line is taken whole or refused under the first rule it
broke; a refused line never reaches the table.  Each line costs one unit, each
admitted reading two more.
"""

from __future__ import annotations

import re

from . import OPS, Tally, WIDTHS

_LANE = re.compile(r"^ln-[a-z]{3,8}$")
_OPERAND = re.compile(r"^-?[0-9]{1,10}$")


def widen(op, left, right, width):
    """The exact result of one expression."""
    if op == "add":
        return left + right
    if op == "sub":
        return left - right
    if op == "mul":
        return left * right
    return left << right


def read(lines, tally=None):
    """Split raw lines into records; returns ``(records, refused)``."""
    tally = Tally() if tally is None else tally
    records = []
    refused = {}

    def refuse(code):
        refused[code] = refused.get(code, 0) + 1

    for line in lines:
        tally.charge(2)
        parts = line.strip().split(":")
        if len(parts) != 5:
            refuse("bad_shape")
            continue
        lane, op, left_text, right_text, width_text = parts
        if not _LANE.match(lane):
            refuse("bad_lane")
            continue
        if op not in OPS:
            refuse("bad_op")
            continue
        if not left_text.lstrip("-").isdigit() or not right_text.lstrip("-").isdigit():
            refuse("bad_operand")
            continue
        left, right = int(left_text), int(right_text)
        if abs(left) > 2147483647 or abs(right) > 2147483647:
            refuse("bad_operand")
            continue
        if not width_text.isdigit():
            refuse("bad_width")
            continue
        width = int(width_text)
        if width not in WIDTHS:
            refuse("bad_width")
            continue
        value = widen(op, left, right, width)
        limit = 1 << 31
        tally.charge(3)
        records.append(
            {
                "id": len(records),
                "lane": lane,
                "op": op,
                "left": left,
                "right": right,
                "width": width,
                "verdict": "fits" if -limit <= value <= limit - 1 else "overflow",
            }
        )
    return records, refused
