"""120 班同时排程的单进程性能基准。

度量 ``domain.arrangements.build_table`` 在 120 个当天班次下的批次耗时分布，
要求第九十五百分位（p95）不超过 200 毫秒。纯内存运行，不需要 PostgreSQL/Redis：

    python -m scripts.bench_arrangements [--classes 120] [--rounds 100]

也可以直接运行本脚本（会把 backend 根目录加入 sys.path）。
"""
from __future__ import annotations

import argparse
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from domain import arrangements  # noqa: E402
from domain.demo import reference  # noqa: E402


def load_history() -> list[dict]:
    return [
        {
            "code": code,
            "weave": weave,
            "vent_open": vent_open,
            "stroke_layers": passes,
            "end_minute": end_minute,
            "observed_fade": observed,
        }
        for code, weave, vent_open, passes, end_minute, observed in reference()
    ]


def make_bookings(count: int) -> list[dict]:
    combos = [
        (weave, vent, layers)
        for weave in ("open", "dense")
        for vent in (False, True)
        for layers in (1, 2, 3, 4)
    ]
    bookings = []
    for index in range(count):
        weave, vent, layers = combos[index % len(combos)]
        incoming = f"GROUP-{index % 24:02d}"
        departing = f"GROUP-{(index + 1) % 24:02d}"
        bookings.append({
            "id": 10_000 + index,
            "reference": f"BENCH-WRITING-{index:03d}",
            "zone_code": f"STRIP-BENCH-{index % 16:02d}",
            "zone_label": f"基准条区 {index}",
            "cloth_ref": "CLOTH-BENCH",
            "weave": weave,
            "ghost_limit": 115,
            "next_group": incoming,
            "departing_group": departing,
            "vent_open": vent,
            "stroke_layers": layers,
            "state": "waiting",
            "suggested_minute": None,
            "dry_cloth": False,
            "change_of": None,
            "created_at": None,
        })
    return bookings


def percentile(values: list[float], percent: float) -> float:
    ordered = sorted(values)
    rank = math.ceil(percent / 100 * len(ordered))
    return ordered[max(0, rank - 1)]


def measure(bookings, history, rounds: int, *, warm_engine: bool) -> list[float]:
    engine = arrangements.get_engine(history) if warm_engine else None
    timings: list[float] = []
    table = None
    for _ in range(rounds):
        started = time.perf_counter()
        table = arrangements.build_table(bookings, history, engine=engine)
        timings.append((time.perf_counter() - started) * 1000.0)
    assert table is not None
    return timings


def main() -> int:
    parser = argparse.ArgumentParser(description="120-class arrangement scheduling benchmark")
    parser.add_argument("--classes", type=int, default=120)
    parser.add_argument("--rounds", type=int, default=100)
    args = parser.parse_args()

    history = load_history()
    bookings = make_bookings(args.classes)

    # 预热一次模型/缓存
    arrangements.build_table(bookings, history)

    cold = measure(bookings, history, args.rounds, warm_engine=False)
    warm = measure(bookings, history, args.rounds, warm_engine=True)

    table = arrangements.build_table(bookings, history)
    summary = table["summary"]

    for label, timings in (("cold(每轮重新拟合)", cold), ("warm(复用进程内模型)", warm)):
        p50 = percentile(timings, 50)
        p95 = percentile(timings, 95)
        p99 = percentile(timings, 99)
        worst = max(timings)
        print(f"[{label}] n={len(timings)} classes={args.classes} "
              f"p50={p50:6.2f}ms p95={p95:6.2f}ms p99={p99:6.2f}ms max={worst:6.2f}ms")
        print(f"  门控分布: {summary}")
        if p95 > 200.0:
            print("FAIL: p95 exceeds 200ms")
            return 1
    print("PASS: single-process p95 <= 200ms for 120 concurrent classes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
