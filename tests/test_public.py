"""Public checks for the widening report.

The stream is generated deterministically, so a failure is reproducible.  These
checks pin what a batch says about itself, what a row looks like, how the floor
trims a row list, and that a broken line never reaches the table.
"""

from __future__ import annotations

import json
import random
import re

from iov import pipeline

BAD = 15

SUBJECTS = (
    "ln-adc",
    "ln-pwm",
    "ln-can",
    "ln-spi",
    "ln-dac",
    "ln-uart",
)
OPS = ("add", "sub", "mul", "shl")
WIDTHS = (8, 16, 32, 64)

ROW_FIELDS = ("op", "overflow", "ratio_bp")

EXPECTED_FIELDS = {
    "accepted",
    "rejected",
    "reject_reasons",
    "records",
    "lanes",
    "requests",
    "served",
    "memo_hits",
    "memo_misses",
    "top_lanes",
    "version",
}

LANE_RE = re.compile("^ln-[a-z]{3,8}$")
OPERAND_RE = re.compile("^-?[0-9]{1,10}$")


def make_lines(seed, n):
    rng = random.Random(seed)
    out = []
    for seat in range(n):
        lane = SUBJECTS[seat] if seat < len(SUBJECTS) else rng.choice(SUBJECTS)
        op = rng.choice(OPS)
        left = rng.randint(-(2 ** 20), 2 ** 20)
        right = rng.randint(0, 2 ** 20)
        if op == "shl":
            right = rng.randint(0, 63)
        out.append("%s:%s:%d:%d:%d" % (lane, op, left, right, rng.choice(WIDTHS)))
    return out


def bad_lines():
    return [
        "ln-adc:add:1:2",
        "ln-adc:add:1:2:8:extra",
        "",
        "LN-ADC:add:1:2:8",
        "adc:add:1:2:8",
        "ln-adc:mod:1:2:8",
        "ln-adc:ADD:1:2:8",
        "ln-adc:add:1.5:2:8",
        "ln-adc:add:+1:2:8",
        "ln-adc:add:1:2:7",
        "ln-adc:add:1:2:128",
        "ln-adc:add:2147483648:2:8",
        "ln-adc:shl:1:64:8",
        "ln-adc:add:-:2:8",
        "ln-adc:add:1:2:8.0",
    ]


def overflow_of(op, left, right, width):
    if op == "add":
        value = left + right
    elif op == "sub":
        value = left - right
    elif op == "mul":
        value = left * right
    else:
        value = left << right
    limit = 1 << (width - 1)
    return "fits" if -limit <= value <= limit - 1 else "overflow"


def parse_reference(lines):
    records = []
    for line in lines:
        parts = line.strip().split(":")
        if len(parts) != 5:
            continue
        lane, op, left_text, right_text, width_text = parts
        if not LANE_RE.match(lane) or op not in OPS:
            continue
        if not OPERAND_RE.match(left_text) or not OPERAND_RE.match(right_text):
            continue
        left, right = int(left_text), int(right_text)
        if abs(left) > 2147483647 or abs(right) > 2147483647:
            continue
        if op == "shl" and not 0 <= right <= 63:
            continue
        if not width_text.isdigit():
            continue
        width = int(width_text)
        if width not in WIDTHS:
            continue
        records.append(
            {
                "id": len(records),
                "lane": lane,
                "op": op,
                "left": left,
                "right": right,
                "width": width,
                "verdict": overflow_of(op, left, right, width),
            }
        )
    return records


def rank(row):
    return (-row["ratio_bp"], -row["overflow"], row["op"])


def reference_rows(records, spec):
    slots = {}
    for record in records:
        if record["lane"] != spec["lane"]:
            continue
        slot = slots.setdefault(record["op"], {"overflow": 0, "total": 0})
        slot["total"] += 1
        if record["verdict"] == "overflow":
            slot["overflow"] += 1
    rows = [
        {
            "op": op,
            "overflow": slot["overflow"],
            "ratio_bp": slot["overflow"] * 10000 // slot["total"],
        }
        for op, slot in slots.items()
        if slot["overflow"] >= spec["min_overflows"]
    ]
    rows.sort(key=rank)
    return rows[: spec["take"]]


def spec_at(lane, floor, take):
    return {"lane": lane, "min_overflows": floor, "take": take}


def test_batch_counts_taken_and_refused_lines():
    lines = make_lines(11, 60) + bad_lines()
    state = pipeline.open_batch(lines)
    report = pipeline.summary(state)
    assert report["accepted"] == 60
    assert report["rejected"] == BAD
    assert report["records"] == 60
    assert sum(report["reject_reasons"].values()) == BAD


def test_row_shape_and_ranking():
    lines = make_lines(12, 300)
    reference = parse_reference(lines)
    state = pipeline.open_batch(lines)
    spec = spec_at(SUBJECTS[0], 1, 4)
    answer = pipeline.ask(state, spec)
    assert answer["ok"] is True
    rows = answer["rows"]
    assert isinstance(rows, list)
    assert rows
    assert len(rows) <= 4
    for row in rows:
        assert set(row) == set(ROW_FIELDS)
        assert isinstance(row["overflow"], int) and not isinstance(row["overflow"], bool)
        assert isinstance(row["ratio_bp"], int)
        assert row["overflow"] >= 1
        assert 0 <= row["ratio_bp"] <= 10000
    assert [tuple(row[k] for k in ROW_FIELDS) for row in rows] == [
        tuple(row[k] for k in ROW_FIELDS) for row in reference_rows(reference, spec)
    ]
    order = [rank(row) for row in rows]
    assert order == sorted(order)


def test_floor_narrows_the_row_list():
    lines = make_lines(13, 260)
    reference = parse_reference(lines)
    state = pipeline.open_batch(lines)
    for floor in (0, 1, 2, 3, 4):
        spec = spec_at(SUBJECTS[1], floor, 12)
        got = pipeline.ask(state, spec)["rows"]
        assert got == reference_rows(reference, spec), floor
        assert all(row["overflow"] >= floor for row in got), floor


def test_refused_lines_stay_out_of_the_table():
    good = make_lines(14, 40)
    lines = good[:20] + bad_lines() + good[20:]
    state = pipeline.open_batch(lines)
    report = pipeline.summary(state)
    assert report["accepted"] == 40
    assert report["rejected"] == BAD
    assert report["records"] == 40
    assert len(state["index"]["records"]) == 40


def test_summary_columns():
    lines = make_lines(15, 80)
    state = pipeline.open_batch(lines)
    report = pipeline.summary(state)
    assert set(report) == EXPECTED_FIELDS
    assert report["version"] == "1"
    assert report["accepted"] == 80
    assert isinstance(report["top_lanes"], list)
    assert len(report["top_lanes"]) <= 3
    assert json.loads(pipeline.text(state)) == report
