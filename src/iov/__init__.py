"""Widening readings from a firmware expression checker.

Stages exchange plain dicts; these shapes are the frozen contract:

    Record = {"id": int, "lane": str, "op": str, "left": int, "right": int,
              "width": int, "verdict": str}
    Row    = {"op": str, "overflow": int, "ratio_bp": int}
    Spec   = {"lane": str, "min_overflows": int, "take": int}

One line is one expression a lane asked about: the lane, one of ``add``,
``sub``, ``mul`` and ``shl``, two decimal operands, and the destination width in
bits.  A lane is ``ln-`` and three to eight lower case letters.  Operands carry
an optional minus and up to ten digits, and neither may exceed two billion one
hundred and forty seven million four hundred and eighty three thousand six
hundred and forty seven in magnitude.  A shift distance runs from zero to sixty
three.  A width is one of 8, 16, 32 and 64.

A reading fits when the exact result, computed without wrapping, sits inside the
two's complement span of the destination width; otherwise it overflows.  A row
is one operation inside the named lane: how many readings overflowed, and that
count in ten-thousandths of the lane's readings for the operation.

Every stage charges abstract work units for what it touches; a caller may hand
in a :class:`Tally`, otherwise the stage keeps a throw-away counter.
"""

from __future__ import annotations

__all__ = ["Tally", "OPS", "WIDTHS", "VERDICTS", "__version__"]

__version__ = "1"

OPS = ("add", "sub", "mul", "shl")
WIDTHS = (8, 16, 32, 64)
VERDICTS = ("fits", "overflow")


class Tally:
    """Counts abstract work units charged by the stages that touch a reading."""

    __slots__ = ("units",)

    def __init__(self):
        self.units = 0

    def charge(self, amount=1):
        amount = int(amount)
        if amount > 0:
            self.units += amount

    def reset(self):
        self.units = 0

    def __repr__(self):  # pragma: no cover - debugging aid
        return "Tally(units=%d)" % self.units
