"""Print every counted target beside its limit for this repository.

Usage, from the repository root::

    python tools/bench.py

The material is generated here, so a reading moves only when the implementation
moves.  One line per target: value, comparison, limit, verdict.  The last line
repeats the readings as JSON.
"""

from __future__ import annotations

import gc
import json
import random
import re
import sys
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from iov import Tally, cache, index, pipeline, query  # noqa: E402

CORPUS = 300
BAD = 15
QUERIES = 36
CAPACITY = 8

LARGE_CORPUS = 3000
LARGE_BAD = 150
LARGE_QUERIES = 360

ACCEPTED = CORPUS - BAD
LARGE_ACCEPTED = LARGE_CORPUS - LARGE_BAD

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
FLOORS = (0, 1, 2, 3, 4, 5)
TAKES = (1, 2, 3, 4, 6)
CAPACITIES = (0, 1, 2, 8)

CODES = ("bad_shape", "bad_lane", "bad_op", "bad_operand", "bad_width")
SCOPE = "lanes"
TOPS = "top_lanes"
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

LIMITS = {"units": 1941, "take1": 1788, "intake": 1512, "bytes": 7563, "large": 177130, "peak": 1602622}

def overflow_of(op, left, right, width):
    """Independent verdict for one expression."""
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
    """Independent reading of a batch, used as ground truth."""
    records = []
    for line in lines:
        parts = line.strip().split(":")
        if len(parts) != 5:
            continue
        lane, op, left_text, right_text, width_text = parts
        if not LANE_RE.match(lane):
            continue
        if op not in OPS:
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


def floor_ok(rows, floor):
    return all(row["overflow"] >= floor for row in rows)


def scope_of(records):
    return len({record["lane"] for record in records})


def reference_rows(records, spec):
    """Independent answer to one question, from records only."""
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


def top_of(records):
    counts = {}
    for record in records:
        if record["verdict"] != "overflow":
            continue
        counts[record["lane"]] = counts.get(record["lane"], 0) + 1
    return sorted(counts, key=lambda name: (-counts[name], name))[:3]


def spec_at(lane, floor, take):
    return {"lane": lane, "min_overflows": floor, "take": take}


def make_specs(seed, n, take=None):
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        out.append(
            spec_at(
                rng.choice(SUBJECTS),
                rng.choice(FLOORS),
                take if take is not None else rng.choice(TAKES),
            )
        )
    return out


def f1(got, want):
    got_items = {tuple(row[field] for field in ROW_FIELDS) for row in got}
    want_items = {tuple(row[field] for field in ROW_FIELDS) for row in want}
    if not want_items:
        return 1.0 if not got_items else 0.0
    if not got_items:
        return 0.0
    common = len(got_items & want_items)
    if not common:
        return 0.0
    precision = common / len(got_items)
    recall = common / len(want_items)
    return 2 * precision * recall / (precision + recall)


BAD_SPECS = [
    "not a question",
    None,
    9,
    {},
    {"lane": SUBJECTS[0], "min_overflows": 1},
    {"lane": SUBJECTS[0], "min_overflows": 1, "take": 3, "op": 1},
    {"lane": "", "min_overflows": 1, "take": 3},
    {"lanes": SUBJECTS[0], "min_overflows": 1, "take": 3},
    {"lane": SUBJECTS[0].upper(), "min_overflows": 1, "take": 3},
    {"lane": SUBJECTS[0], "min_overflows": -1, "take": 3},
    {"lane": SUBJECTS[0], "min_overflows": 8 + 1, "take": 3},
    {"lane": SUBJECTS[0], "min_overflows": 1, "take": 0},
    {"lane": SUBJECTS[0], "min_overflows": 1, "take": 12 + 1},
    {"lane": SUBJECTS[0], "min_overflows": True, "take": 3},
]

def make_lines(seed, n):
    """Deterministic expression stream: narrow widths against wide operands."""
    rng = random.Random(seed)
    out = []
    for seat in range(n):
        lane = SUBJECTS[seat] if seat < len(SUBJECTS) else rng.choice(SUBJECTS)
        op = rng.choice(OPS)
        style = rng.random()
        if style < 0.45:
            left = rng.randint(-200, 200)
            right = rng.randint(-200, 200)
        elif style < 0.80:
            left = rng.randint(-(2 ** 20), 2 ** 20)
            right = rng.randint(0, 2 ** 16)
        else:
            left = rng.choice((-2147483647, 2147483647, rng.randint(-(2 ** 31), 2 ** 31 - 1)))
            right = rng.randint(0, 2 ** 31 - 1)
        if op == "shl":
            right = rng.randint(0, 63)
        width = rng.choice(WIDTHS)
        out.append("%s:%s:%d:%d:%d" % (lane, op, left, right, width))
    return out


def bad_lines():
    """Fifteen broken expressions, spread over the five refusal codes."""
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


def malformed_24():
    """Twenty four broken lines spread over the same five codes."""
    return [
        "a:b:c",
        "",
        "  ",
        "ln-adc:add:1:2",
        "ln-adc:add:1:2:8:extra",
        "LN-ADC:add:1:2:8",
        "adc:add:1:2:8",
        "ln-:add:1:2:8",
        "ln-verylonglane:add:1:2:8",
        "ln-adc:mod:1:2:8",
        "ln-adc:ADD:1:2:8",
        "ln-adc:add:1.5:2:8",
        "ln-adc:add:+1:2:8",
        "ln-adc:add:\u0661:2:8",
        "ln-adc:add: 1:2:8",
        "ln-adc:add:1:2:7",
        "ln-adc:add:1:2:128",
        "ln-adc:add:2147483648:2:8",
        "ln-adc:add:-2147483649:2:8",
        "ln-adc:shl:1:64:8",
        "ln-adc:shl:1:-1:8",
        "ln-adc:add:-:2:8",
        "ln-adc:add:1:2:8.0",
        "ln-adc:add:1:2:8.",
    ]


def batch_with_rejects(seed, total, bad):
    good = make_lines(seed, total - bad)
    half = len(good) // 2
    noisy = (bad_lines() * (bad // len(bad_lines()) + 1))[:bad]
    return good[:half] + noisy + good[half:]



def readings():
    out = []
    lines = batch_with_rejects(21, CORPUS, BAD)
    reference = parse_reference(lines)

    tally = Tally()
    state = pipeline.open_batch(lines, capacity=CAPACITY, tally=tally)
    out.append(("intake units", tally.units, "<=", LIMITS["intake"]))
    report = pipeline.summary(state)
    out.append(("accepted lines", report["accepted"], "==", ACCEPTED))
    out.append(("rejected lines", report["rejected"], "==", BAD))
    out.append(("summary keys", len(report), "==", len(EXPECTED_FIELDS)))
    data = index.serialize(state["index"])
    out.append(("payload bytes", len(data), "<=", LIMITS["bytes"]))
    out.append(("same payload", 1 if index.serialize(state["index"]) == data else 0, "==", 1))

    asked = pipeline.open_batch(lines, capacity=CAPACITY)
    scores = []
    for spec in make_specs(31, QUERIES):
        scores.append(f1(pipeline.ask(asked, spec)["rows"], reference_rows(reference, spec)))
    out.append(("mean overlap", round(sum(scores) / len(scores), 4), ">=", 0.95))
    out.append(("question units", asked["tally"].units, "<=", LIMITS["units"]))

    tight = pipeline.open_batch(lines, capacity=CAPACITY)
    tight_scores = []
    for spec in make_specs(32, QUERIES, take=1):
        tight_scores.append(f1(pipeline.ask(tight, spec)["rows"], reference_rows(reference, spec)))
    out.append(("take1 units", tight["tally"].units, "<=", LIMITS["take1"]))
    out.append(("take1 overlap", round(sum(tight_scores) / len(tight_scores), 4), ">=", 0.95))

    warm = pipeline.open_batch(lines, capacity=CAPACITY)
    warm_specs = [
        spec_at(SUBJECTS[position % 3], FLOORS[position % len(FLOORS)], 5)
        for position in range(max(1, CAPACITY - 1))
    ]
    before = warm["tally"].units
    first = [pipeline.ask(warm, spec)["rows"] for spec in warm_specs]
    first_cost = warm["tally"].units - before
    before = warm["tally"].units
    second = [pipeline.ask(warm, spec)["rows"] for spec in warm_specs]
    second_cost = warm["tally"].units - before
    out.append(
        ("warm ratio", round(0.0 if not first_cost else second_cost / first_cost, 3), "<=", 0.05)
    )
    wrong = sum(
        1
        for spec, rows in zip(warm_specs, second)
        if rows != reference_rows(reference, spec)
    )
    out.append(("warm mismatch", wrong + (0 if first == second else 1), "==", 0))

    large_lines = batch_with_rejects(71, LARGE_CORPUS, LARGE_BAD)
    large_reference = parse_reference(large_lines)
    large = pipeline.open_batch(large_lines, capacity=CAPACITY)
    large_scores = []
    for spec in make_specs(201, LARGE_QUERIES):
        large_scores.append(
            f1(pipeline.ask(large, spec)["rows"], reference_rows(large_reference, spec))
        )
    out.append(("tenfold overlap", round(sum(large_scores) / len(large_scores), 4), ">=", 0.95))
    out.append(("tenfold units", large["tally"].units, "<=", LIMITS["large"]))

    memory_lines = batch_with_rejects(72, LARGE_CORPUS, LARGE_BAD)
    gc.collect()
    tracemalloc.start()
    memory_state = pipeline.open_batch(memory_lines, capacity=CAPACITY)
    for spec in make_specs(202, 100):
        pipeline.ask(memory_state, spec)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    out.append(("tenfold peak", peak, "<=", LIMITS["peak"]))

    faulty = pipeline.open_batch(bad_lines())
    out.append(("faulty refused", pipeline.summary(faulty)["rejected"], "==", BAD))

    probe = pipeline.open_batch(make_lines(22, 80), capacity=CAPACITY)
    leaked = 0
    for spec in BAD_SPECS[:12]:
        try:
            answer = pipeline.ask(probe, spec)
            if answer.get("ok"):
                leaked += 1
        except Exception:
            leaked += 1
    out.append(("invalid accepted", leaked, "==", 0))

    one = pipeline.open_batch(make_lines(23, CORPUS), capacity=CAPACITY)
    two = pipeline.open_batch(make_lines(23, CORPUS), capacity=CAPACITY)
    out.append(("same summary", 1 if pipeline.text(one) == pipeline.text(two) else 0, "==", 1))

    restored = index.deserialize(data)
    mismatch = 0
    for spec in make_specs(33, 6):
        if query.run(restored, cache.Memo(4), spec) != reference_rows(reference, spec):
            mismatch += 1
    out.append(("roundtrip mismatch", mismatch, "==", 0))
    return out


def main():
    print("%-22s %14s   %-12s %s" % ("target", "value", "threshold", "verdict"))
    failures = 0
    try:
        measured = readings()
    except Exception as exc:  # pragma: no cover - a shipped build may raise
        print("measurement failed: %r" % (exc,))
        return 1
    metrics = {}
    for name, value, op, limit in measured:
        if op == "<=":
            ok = value <= limit
        elif op == ">=":
            ok = value >= limit
        else:
            ok = value == limit
        failures += 0 if ok else 1
        metrics[name] = value
        print("%-22s %14s   %-12s %s" % (name, value, op + " " + str(limit), "PASS" if ok else "FAIL"))
    print("\n%d/%d targets met" % (len(measured) - failures, len(measured)))
    print("METRICS " + json.dumps(metrics, sort_keys=True))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())

