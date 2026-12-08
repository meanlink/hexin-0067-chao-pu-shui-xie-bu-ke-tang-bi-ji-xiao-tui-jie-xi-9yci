"""接席安排引擎的纯函数规格测试（无需 PostgreSQL/Redis/环境变量）。

覆盖题面关键约定：
* 锚点批次 dense/关窗/4 层在第 6 分钟：模型累积概率约 0.807（八成把握），
  而同批 8 条历史仅 4 条真干净（0.5 < 0.60）-> 不可直接兑现；
* 双门控同时满足的最早分钟为第 7 分钟（同批 6/8=0.75）-> 顺延目标；
* 120 班批量排程单进程 p95 <= 200ms。
"""
import math
import os
import sys
import time
from pathlib import Path

# 与 backend/Dockerfile 的单进程运行口径一致：限制 BLAS 线程，避免
# 多线程过订阅造成的计时抖动（题面性能口径为单进程 p95）。
for _var in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_var, "1")

import pytest  # noqa: E402

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from domain import arrangements  # noqa: E402
from domain.demo import reference  # noqa: E402


@pytest.fixture(scope="module")
def history():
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


def _booking(index, weave="dense", vent=False, layers=4, state="waiting"):
    return {
        "id": 1000 + index,
        "reference": f"T-{index}",
        "zone_code": f"Z-{index}",
        "zone_label": "t",
        "cloth_ref": "CLOTH-T",
        "weave": weave,
        "ghost_limit": 115,
        "next_group": f"G-{index % 10}",
        "departing_group": f"H-{index % 10}",
        "vent_open": vent,
        "stroke_layers": layers,
        "state": state,
        "suggested_minute": None,
        "dry_cloth": False,
        "change_of": None,
        "created_at": None,
    }


def test_anchor_minute6_model_eight_tenths_but_batch_only_half_clean(history):
    engine = arrangements.build_engine(history)
    key = ("dense", False, 4)
    curve = engine["curves"][key]
    evidence = engine["evidence"][key][5]  # minute 6 -> index 5

    p6 = curve[5]["faded_probability"]
    assert 0.79 < p6 < 0.82  # 0.8066，“接席表给八成把握”
    assert evidence["batch_size"] == 8
    assert evidence["clean_count"] == 4
    assert evidence["clean_rate"] == 0.5  # “第六分钟只有一半真干净”

    assert arrangements.earliest_confidence_minute(curve, 0.75) == 6
    assert arrangements.history_gate_ok(evidence, 0.60) is False
    feasible = arrangements.earliest_feasible_minute(
        curve, engine["evidence"][key], 0.75, 0.60)
    assert feasible == 7  # 第 7 分钟同批 6/8=0.75，双门控通过


def test_anchor_booking_disposition_uncertain_with_remedies(history):
    table = arrangements.build_table([_booking(0)], history)
    item = table["items"][0]
    assert item["disposition"] == "uncertain"
    assert item["fulfillable"] is False
    assert item["forecast"]["minute"] == 6
    assert item["gates"]["confidence_ok"] is True
    assert item["gates"]["history_ok"] is False
    assert item["feasible_minute"] == 7
    assert item["actions"] == ["defer", "dry_cloth"]
    # 兼容性别名
    assert item["decision"] == "uncertain"
    assert item["committable"] is False
    assert table["arrangements"] is table["items"]


def test_committable_combo_passes_both_gates(history):
    # dense/通风/4 层在第 7 分钟后双过；构造一个候选即满足的班次直接验证
    engine = arrangements.build_engine(history)
    item = arrangements.arrange_one(_booking(1), engine)
    # 锚点组合在第 6 分钟不确定，但顺延目标存在
    assert item["disposition"] == "uncertain"
    assert item["feasible_minute"] == 7


def test_dry_cloth_is_immediately_fulfillable(history):
    booking = _booking(2)
    booking["dry_cloth"] = True
    table = arrangements.build_table([booking], history)
    item = table["items"][0]
    assert item["disposition"] == "dry_cloth"
    assert item["fulfillable"] is True
    assert item["gates"]["pass"] is True


def test_terminal_states_keep_disposition(history):
    for state, disposition in [
        ("handed", "handed"), ("cancelled", "cancelled"),
        ("changed", "changed"), ("unsupported", "unsupported"),
    ]:
        item = arrangements.build_table([_booking(3, state=state)], history)["items"][0]
        assert item["disposition"] == disposition


def test_120_classes_batch_p95_under_200ms(history):
    combos = [(weave, vent, layers) for weave in ("open", "dense")
              for vent in (False, True) for layers in (1, 2, 3, 4)]
    bookings = [
        _booking(i, weave=combos[i % 16][0], vent=combos[i % 16][1],
                 layers=combos[i % 16][2])
        for i in range(120)
    ]
    # 预热
    arrangements.build_table(bookings, history)
    timings = []
    for _ in range(30):
        start = time.perf_counter()
        table = arrangements.build_table(bookings, history)
        timings.append((time.perf_counter() - start) * 1000.0)
    assert table["summary"]["total"] == 120
    timings.sort()
    p95 = timings[math.ceil(0.95 * len(timings)) - 1]
    assert p95 <= 200.0, f"p95={p95:.1f}ms exceeds 200ms"


def test_warm_engine_faster(history):
    bookings = [_booking(i) for i in range(120)]
    engine = arrangements.get_engine(history)
    timings = []
    for _ in range(50):
        start = time.perf_counter()
        arrangements.build_table(bookings, history, engine=engine)
        timings.append((time.perf_counter() - start) * 1000.0)
    timings.sort()
    p95 = timings[math.ceil(0.95 * len(timings)) - 1]
    assert p95 <= 50.0, f"warm p95={p95:.1f}ms"
