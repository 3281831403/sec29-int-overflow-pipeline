"""Intake for the widening report.

Five colon separated fields per line: lane, operation, left operand, right
operand and width.  A line is taken whole or refused under the first rule it
broke; a refused line never reaches the table.  Each raw line costs one unit and
each admitted reading a second one.
"""

from __future__ import annotations

import re

from . import OPS, Tally, WIDTHS

_LANE = re.compile(r"^ln-[a-z]{3,8}$")
_OPERAND = re.compile(r"-?[0-9]{1,10}")

_OPERAND_LIMIT = 2147483647
_SHIFT_LIMIT = 63


def widen(op, left, right, width):
    """The exact result of one expression."""
    if op == "add":
        return left + right
    if op == "sub":
        return left - right
    if op == "mul":
        return left * right
    return left << right


def fits(value, width):
    """Whether an exact value sits inside the two's complement span."""
    limit = 1 << (width - 1)
    return -limit <= value <= limit - 1


def read(lines, tally=None):
    """Split raw lines into records; returns ``(records, refused)``."""
    tally = Tally() if tally is None else tally
    records = []
    refused = {}

    def refuse(code):
        refused[code] = refused.get(code, 0) + 1

    for line in lines:
        tally.charge(1)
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
        if not _OPERAND.fullmatch(left_text) or not _OPERAND.fullmatch(right_text):
            refuse("bad_operand")
            continue
        left, right = int(left_text), int(right_text)
        if abs(left) > _OPERAND_LIMIT or abs(right) > _OPERAND_LIMIT:
            refuse("bad_operand")
            continue
        if op == "shl" and not 0 <= right <= _SHIFT_LIMIT:
            refuse("bad_operand")
            continue
        if not width_text.isdigit():
            refuse("bad_width")
            continue
        width = int(width_text)
        if width not in WIDTHS:
            refuse("bad_width")
            continue
        verdict = "fits" if fits(widen(op, left, right, width), width) else "overflow"
        tally.charge(1)
        records.append(
            {
                "id": len(records),
                "lane": lane,
                "op": op,
                "left": left,
                "right": right,
                "width": width,
                "verdict": verdict,
            }
        )
    return records, refused
