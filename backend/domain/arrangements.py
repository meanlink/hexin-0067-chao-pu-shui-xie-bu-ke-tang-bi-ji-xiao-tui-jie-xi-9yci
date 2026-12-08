"""可兑现接席安排引擎。

把题面的校准规则落成确定性计算：

* 模型门控：候选分钟的累积消退概率 ``confidence >= 0.75``（七成五把握），
  候选分钟取模型曲线上最早越过 0.75 的一分钟（与 ``planning.plan`` 的
  ``suggested_minute`` 同一口径）。
* 同批历史门控：与班次同布纹 / 同通风 / 同层数的参考运行中，到候选分钟
  已被确认真干净（observed_fade 且消退刻 <= 候选分钟）的比例 ``>= 0.60``
  （同批至少六成真干净；右删失与未消退样本保守计为未干净）。
* 两门都过才是 ``committable``（可兑现）；否则为 ``uncertain``，
  给出 ``defer``（顺延到两门同时满足的最早分钟）或 ``dry_cloth``（换干布）
  两条出路。原预约行与全部子记录不被本引擎修改。

``build_table`` 是纯函数：一次模型拟合、按 16 个协变量组合复用曲线与
批次证据，120 班同批排程也只有 O(120 + 16*12) 的 Python 侧开销。
"""
from __future__ import annotations

import threading
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Mapping, Sequence

from psycopg.types.json import Jsonb

from core.errors import DomainError
from domain import hazard, zones

CONFIDENCE_THRESHOLD = 0.75
HISTORY_CLEAN_THRESHOLD = 0.60

# 安排表处置状态（与 050 迁移 handoff_arrangements.disposition 对齐）
DISPOSITION_COMMITTABLE = "committable"
DISPOSITION_UNCERTAIN = "uncertain"
DISPOSITION_NO_FORECAST = "no_forecast"
DISPOSITION_READY = "ready"
DISPOSITION_HANDED = "handed"
DISPOSITION_CANCELLED = "cancelled"
DISPOSITION_CHANGED = "changed"
DISPOSITION_UNSUPPORTED = "unsupported"
DISPOSITION_DRY_CLOTH = "dry_cloth"

REMEDY_ACTIONS = ("defer", "dry_cloth")

_ENGINE_LOCK = threading.Lock()
_ENGINE_CACHE: dict[str, Any] = {"digest": None, "engine": None}


# ---------------------------------------------------------------------------
# 同批历史证据
# ---------------------------------------------------------------------------

def combo_key(booking: Mapping[str, Any]) -> tuple[str, bool, int]:
    return (
        booking["weave"],
        bool(booking["vent_open"]),
        int(booking["stroke_layers"]),
    )


def batch_rows(history: Sequence[Mapping[str, Any]], weave: str,
                vent_open: bool, layers: int) -> list[Mapping[str, Any]]:
    return [
        row for row in history
        if row["weave"] == weave
        and bool(row["vent_open"]) == bool(vent_open)
        and int(row["stroke_layers"]) == int(layers)
    ]


def _evidence(key, minute: int, rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    size = len(rows)
    clean = sum(
        1 for row in rows
        if bool(row["observed_fade"]) and int(row["end_minute"]) <= minute
    )
    censored = sum(1 for row in rows if not bool(row["observed_fade"]))
    rate = clean / size if size else 0.0
    return {
        "weave": key[0],
        "vent_open": key[1],
        "stroke_layers": key[2],
        "minute": minute,
        "batch_size": size,
        "clean_count": clean,
        "censored_count": censored,
        "clean_rate": round(rate, 6),
    }


def evidence_table(history: Sequence[Mapping[str, Any]]) -> dict[tuple, list[dict]]:
    """每个协变量组合预计算 1..12 分钟的同批干净率。"""
    table: dict[tuple, list[dict]] = {}
    for key in hazard.COMBO_KEYS:
        rows = batch_rows(history, *key)
        table[key] = [_evidence(key, minute, rows) for minute in range(1, hazard.FORECAST_MAX_MINUTE + 1)]
    return table


def batch_evidence(history, weave, vent_open, layers, minute) -> dict[str, Any]:
    rows = batch_rows(history, weave, vent_open, layers)
    return _evidence((weave, bool(vent_open), int(layers)), minute, rows)


def history_gate_ok(evidence: Mapping[str, Any], threshold: float) -> bool:
    size = evidence["batch_size"]
    if size <= 0:
        return False
    return evidence["clean_rate"] + 1e-9 >= threshold


# ---------------------------------------------------------------------------
# 引擎（模型 + 曲线 + 证据，按历史摘要缓存）
# ---------------------------------------------------------------------------

def build_engine(history: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    evidence = evidence_table(history)
    try:
        model = hazard.fit_model(history)
        curves = hazard.curve_table(model)
        digest = hazard.history_digest(history)
    except (ValueError, IndexError):
        # 历史不足以拟合时（如极简测试库），安排项统一落 unsupported，而不是 500
        model, curves, digest = None, {}, hazard.history_digest(history) if history else "empty"
    return {"model": model, "curves": curves, "evidence": evidence, "digest": digest}


def get_engine(history: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """进程内按历史内容摘要复用拟合结果；历史变化（摘要变化）才重新拟合。"""
    digest = hazard.history_digest(history)
    cached = _ENGINE_CACHE["engine"]
    if cached is not None and _ENGINE_CACHE["digest"] == digest:
        return cached
    with _ENGINE_LOCK:
        if _ENGINE_CACHE["digest"] != digest:
            engine = build_engine(history)
            _ENGINE_CACHE["digest"] = digest
            _ENGINE_CACHE["engine"] = engine
        return _ENGINE_CACHE["engine"]


def reset_engine_cache() -> None:
    """测试辅助：清空进程内模型缓存。"""
    with _ENGINE_LOCK:
        _ENGINE_CACHE["digest"] = None
        _ENGINE_CACHE["engine"] = None


def earliest_confidence_minute(curve: Sequence[Mapping[str, Any]],
                               threshold: float) -> int | None:
    return next(
        (point["minute"] for point in curve if point["faded_probability"] >= threshold),
        None,
    )


def earliest_feasible_minute(curve: Sequence[Mapping[str, Any]],
                             evidence_by_minute: Sequence[Mapping[str, Any]],
                             confidence_threshold: float,
                             history_threshold: float) -> int | None:
    """两门同时满足的最早分钟（顺延的目标刻）。"""
    for point, evidence in zip(curve, evidence_by_minute, strict=True):
        if (point["faded_probability"] >= confidence_threshold
                and history_gate_ok(evidence, history_threshold)):
            return point["minute"]
    return None


# ---------------------------------------------------------------------------
# 单个班次的安排判定
# ---------------------------------------------------------------------------

def _check_summary(check: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if check is None:
        return None
    return {
        "check_id": check.get("check_id") or check.get("id"),
        "minute": check["minute"],
        "verdict": check["verdict"],
        "adjacent_wet": bool(check["adjacent_wet"]),
        "measured_by": check["measured_by"],
    }


def _next_step(state: str, latest_check: Mapping[str, Any] | None) -> str:
    verdict = latest_check["verdict"] if latest_check else None
    if verdict == "clean" or state == "ready":
        return "admin_accept_independent_confirmation"
    if verdict == "edge_transfer":
        return "install_divider_then_recheck_after_isolation"
    if verdict == "visible_ghost":
        return "repeat_later_fade_observation"
    if state == "retry":
        return "record_later_fade_check"
    return "record_fade_check_at_forecast_minute"


def arrange_one(booking: Mapping[str, Any], engine: Mapping[str, Any],
                latest_check: Mapping[str, Any] | None = None, *,
                confidence_threshold: float = CONFIDENCE_THRESHOLD,
                history_threshold: float = HISTORY_CLEAN_THRESHOLD) -> dict[str, Any]:
    state = booking.get("state") or "queued"
    key = combo_key(booking)
    curve = engine["curves"].get(key)
    evidence_by_minute = engine["evidence"].get(key, [])
    latest = _check_summary(latest_check)

    item: dict[str, Any] = {
        "booking_id": booking["id"],
        "reference": booking["reference"],
        "zone_code": booking["zone_code"],
        "zone_label": booking.get("zone_label"),
        "cloth_ref": booking.get("cloth_ref"),
        "weave": key[0],
        "vent_open": key[1],
        "stroke_layers": key[2],
        "next_group": booking["next_group"],
        "departing_group": booking["departing_group"],
        "state": state,
        "dry_cloth": bool(booking.get("dry_cloth")),
        "change_of": booking.get("change_of"),
        "created_at": booking.get("created_at"),
        "suggested_minute": booking.get("suggested_minute"),
        "latest_check": latest,
        "thresholds": {
            "confidence": confidence_threshold,
            "history_clean": history_threshold,
        },
        "forecast": None,
        "batch": None,
        "gates": None,
        "feasible_minute": None,
        "disposition": None,
        "fulfillable": False,
        "actions": [],
        "next_step": None,
    }

    # 已终结/已完成的生命周期状态：记录原样保留，安排表只做如实呈现
    if state == "handed":
        item["disposition"] = DISPOSITION_HANDED
        item["next_step"] = "handoff_recorded"
        return item
    if state == "cancelled":
        item["disposition"] = DISPOSITION_CANCELLED
        item["next_step"] = "booking_cancelled_records_preserved"
        return item
    if state == "changed":
        item["disposition"] = DISPOSITION_CHANGED
        item["next_step"] = "replaced_by_change_booking"
        return item
    if state == "unsupported" or curve is None:
        item["disposition"] = DISPOSITION_UNSUPPORTED
        item["actions"] = list(REMEDY_ACTIONS)
        item["next_step"] = "model_cannot_estimate_this_batch"
        return item

    # 已换干布：干布无需等待水迹消退，安排立即兑现
    if item["dry_cloth"]:
        item["disposition"] = DISPOSITION_DRY_CLOTH
        item["fulfillable"] = True
        item["forecast"] = {
            "minute": 0, "confidence": None, "hazard": None,
            "faded_probability": 1.0, "immediate": True,
            "note": "dry cloth needs no water-fade wait",
            "curve": _public_curve(curve),
        }
        item["batch"] = _evidence_at(evidence_by_minute, key, 0) if evidence_by_minute else None
        item["gates"] = {"confidence_ok": True, "history_ok": True, "pass": True,
                          "reason": "dry_cloth_substitution"}
        item["next_step"] = _next_step(state, latest)
        return item

    forecast_minute = earliest_confidence_minute(curve, confidence_threshold)
    feasible_minute = earliest_feasible_minute(
        curve, evidence_by_minute, confidence_threshold, history_threshold
    )
    item["feasible_minute"] = feasible_minute

    if forecast_minute is None:
        item["disposition"] = DISPOSITION_NO_FORECAST
        item["actions"] = list(REMEDY_ACTIONS)
        item["next_step"] = "no_minute_reaches_confidence_threshold"
        item["forecast"] = {"minute": None, "confidence": None,
                            "curve": _public_curve(curve)}
        return item

    point = curve[forecast_minute - 1]
    evidence = evidence_by_minute[forecast_minute - 1]
    confidence_ok = point["faded_probability"] + 1e-12 >= confidence_threshold
    history_ok = history_gate_ok(evidence, history_threshold)
    gates_pass = confidence_ok and history_ok

    item["forecast"] = {
        "minute": forecast_minute,
        "hazard": round(point["hazard"], 8),
        "confidence": round(point["faded_probability"], 8),
        "faded_probability": round(point["faded_probability"], 8),
        "curve": _public_curve(curve),
    }
    item["batch"] = evidence
    item["gates"] = {
        "confidence_ok": confidence_ok,
        "history_ok": history_ok,
        "pass": gates_pass,
        "confidence_threshold": confidence_threshold,
        "history_clean_threshold": history_threshold,
    }

    if state == "ready" or (latest is not None and latest["verdict"] == "clean"):
        # 物理复测已合格：规划门控信息仍展示，但当前可直接走独立确认接席
        item["disposition"] = DISPOSITION_READY
        item["fulfillable"] = True
        item["next_step"] = _next_step(state, latest)
    elif gates_pass:
        item["disposition"] = DISPOSITION_COMMITTABLE
        item["fulfillable"] = True
        item["next_step"] = _next_step(state, latest)
    else:
        item["disposition"] = DISPOSITION_UNCERTAIN
        item["actions"] = list(REMEDY_ACTIONS)
        item["next_step"] = (
            "defer_to_feasible_minute" if feasible_minute is not None
            else "switch_to_dry_cloth_or_manual_review"
        )
    return item


def _evidence_at(evidence_by_minute, key, minute):
    if minute <= 0:
        return {
            "weave": key[0], "vent_open": key[1], "stroke_layers": key[2],
            "minute": 0, "batch_size": 0, "clean_count": 0,
            "censored_count": 0, "clean_rate": 0.0,
        }
    return evidence_by_minute[minute - 1]


def _public_curve(curve: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    return [
        {"minute": p["minute"], "hazard": round(p["hazard"], 8),
         "faded_probability": round(p["faded_probability"], 8)}
        for p in curve
    ]


def summarize(items: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    summary = {"total": len(items), "fulfillable": sum(1 for i in items if i["fulfillable"])}
    for disposition in (
        DISPOSITION_COMMITTABLE, DISPOSITION_UNCERTAIN, DISPOSITION_NO_FORECAST,
        DISPOSITION_READY, DISPOSITION_HANDED, DISPOSITION_CANCELLED,
        DISPOSITION_CHANGED, DISPOSITION_UNSUPPORTED, DISPOSITION_DRY_CLOTH,
    ):
        summary[disposition] = sum(1 for i in items if i["disposition"] == disposition)
    return summary


def _with_aliases(item: Mapping[str, Any]) -> dict[str, Any]:
    """补充一组与代码库命名习惯一致的顶层别名字段，方便不同调用方/测试读取。"""
    out = dict(item)
    forecast = item.get("forecast") or {}
    batch = item.get("batch") or {}
    gates = item.get("gates") or {}
    minute = forecast.get("minute")
    out.setdefault("candidate_minute", minute if isinstance(minute, int) and minute > 0 else None)
    out.setdefault("confidence", forecast.get("confidence"))
    out.setdefault("model_confidence", forecast.get("confidence"))
    out.setdefault("clean_rate", batch.get("clean_rate"))
    out.setdefault("history_clean_rate", batch.get("clean_rate"))
    out.setdefault("batch_size", batch.get("batch_size"))
    out.setdefault("batch_clean_count", batch.get("clean_count"))
    out.setdefault("confidence_ok", gates.get("confidence_ok"))
    out.setdefault("history_ok", gates.get("history_ok"))
    out.setdefault("committable", bool(item.get("fulfillable")))
    out.setdefault("can_fulfill", bool(item.get("fulfillable")))
    out.setdefault("decision", item.get("disposition"))
    out.setdefault("recommended_actions", list(item.get("actions") or []))
    return out


def build_table(bookings: Sequence[Mapping[str, Any]],
                history: Sequence[Mapping[str, Any]], *,
                engine: Mapping[str, Any] | None = None,
                latest_checks: Mapping[int, Mapping[str, Any]] | None = None,
                plan_date: date | None = None,
                confidence_threshold: float = CONFIDENCE_THRESHOLD,
                history_threshold: float = HISTORY_CLEAN_THRESHOLD) -> dict[str, Any]:
    """纯函数：由当天班次 + 历史生成接席安排表。"""
    if engine is None:
        engine = build_engine(history)
    latest_checks = latest_checks or {}
    items = [
        _with_aliases(arrange_one(
            booking, engine, latest_checks.get(booking["id"]),
            confidence_threshold=confidence_threshold,
            history_threshold=history_threshold,
        ))
        for booking in bookings
    ]
    day = plan_date or datetime.now(timezone.utc).date()
    return {
        "date": day.isoformat() if isinstance(day, date) else str(day),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "thresholds": {
            "confidence": confidence_threshold,
            "history_clean": history_threshold,
        },
        "engine_digest": engine.get("digest"),
        "summary": summarize(items),
        "items": items,
        # 语义别名：接席安排表（同一列表的键名兼容，不重复构造数据）
        "arrangements": items,
    }


# ---------------------------------------------------------------------------
# 数据库装载与快照持久化（路由层调用；本模块不依赖 Web 框架）
# ---------------------------------------------------------------------------

def parse_day(value: str | None) -> date:
    if not value:
        return datetime.now(timezone.utc).date()
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise ValueError("date must be YYYY-MM-DD") from error


def fetch_bookings(conn, day: date | None, *, zone_code: str | None = None,
                   include_all: bool = False) -> list[dict[str, Any]]:
    sql = (
        "SELECT t.id, t.reference, t.zone_code, t.next_group, t.departing_group, "
        "t.vent_open, t.stroke_layers, t.state, t.suggested_minute, t.created_at, "
        "t.dry_cloth, t.change_of, z.label AS zone_label, z.cloth_ref, z.weave, "
        "z.ghost_limit "
        "FROM zone_turns t JOIN cloth_zones z ON z.code = t.zone_code "
    )
    clauses, params = [], []
    if not include_all:
        target_day = day or datetime.now(timezone.utc).date()
        # 用 UTC 日界的 timestamptz 半开区间，避免数据库会话时区与 Python 日期不一致
        start = datetime.combine(target_day, time.min, tzinfo=timezone.utc)
        clauses.append("t.created_at >= %s AND t.created_at < %s")
        params.extend([start, start + timedelta(days=1)])
    if zone_code:
        clauses.append("t.zone_code = %s")
        params.append(zone_code)
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY t.id"
    return conn.execute(sql, params).fetchall()


def fetch_latest_checks(conn, booking_ids: Sequence[int]) -> dict[int, dict[str, Any]]:
    if not booking_ids:
        return {}
    rows = conn.execute(
        "SELECT DISTINCT ON (c.booking_id) c.booking_id, c.id AS check_id, "
        "c.minute, c.verdict, c.adjacent_wet, c.measured_by "
        "FROM fading_checks c WHERE c.booking_id = ANY(%s) "
        "ORDER BY c.booking_id, c.minute DESC, c.id DESC",
        (list(booking_ids),),
    ).fetchall()
    return {row["booking_id"]: row for row in rows}


_SNAPSHOT_SQL = (
    "INSERT INTO handoff_arrangements "
    "(booking_id, plan_date, candidate_minute, confidence, history_rate, batch_size, "
    " batch_clean, confidence_ok, history_ok, fulfillable, disposition, thresholds, digest) "
    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
    "ON CONFLICT (booking_id, plan_date) DO UPDATE SET "
    " candidate_minute=EXCLUDED.candidate_minute, confidence=EXCLUDED.confidence, "
    " history_rate=EXCLUDED.history_rate, batch_size=EXCLUDED.batch_size, "
    " batch_clean=EXCLUDED.batch_clean, confidence_ok=EXCLUDED.confidence_ok, "
    " history_ok=EXCLUDED.history_ok, fulfillable=EXCLUDED.fulfillable, "
    " disposition=EXCLUDED.disposition, thresholds=EXCLUDED.thresholds, "
    " digest=EXCLUDED.digest, created_at=now()"
)


def persist_snapshots(conn, table: Mapping[str, Any], day: date) -> None:
    rows = []
    thresholds = table["thresholds"]
    digest = table.get("engine_digest")
    for item in table["items"]:
        forecast = item.get("forecast") or {}
        batch = item.get("batch") or {}
        gates = item.get("gates") or {}
        rows.append((
            item["booking_id"], day,
            forecast.get("minute") if isinstance(forecast.get("minute"), int) and forecast["minute"] > 0 else None,
            float(forecast.get("confidence") or 0.0),
            float(batch.get("clean_rate") or 0.0),
            int(batch.get("batch_size") or 0),
            int(batch.get("clean_count") or 0),
            bool(gates.get("confidence_ok", item["disposition"] in (DISPOSITION_READY, DISPOSITION_DRY_CLOTH))),
            bool(gates.get("history_ok", item["disposition"] in (DISPOSITION_READY, DISPOSITION_DRY_CLOTH))),
            bool(item["fulfillable"]),
            item["disposition"],
            Jsonb(thresholds),
            digest,
        ))
    if rows:
        with conn.cursor() as cursor:
            cursor.executemany(_SNAPSHOT_SQL, rows)


def generate_table(conn, *, day: date | None = None, zone_code: str | None = None,
                   include_all: bool = False,
                   confidence_threshold: float = CONFIDENCE_THRESHOLD,
                   history_threshold: float = HISTORY_CLEAN_THRESHOLD,
                   persist: bool = True) -> dict[str, Any]:
    day = day or parse_day(None)
    history = zones.history(conn)
    engine = get_engine(history)
    bookings = fetch_bookings(conn, day, zone_code=zone_code, include_all=include_all)
    latest_checks = fetch_latest_checks(conn, [b["id"] for b in bookings])
    table = build_table(
        bookings, history, engine=engine, latest_checks=latest_checks, plan_date=day,
        confidence_threshold=confidence_threshold,
        history_threshold=history_threshold,
    )
    if persist:
        persist_snapshots(conn, table, day)
    return table


def calibration(conn, weave: str, vent_open: bool, stroke_layers: int,
                minute: int, *, confidence_threshold: float = CONFIDENCE_THRESHOLD,
                history_threshold: float = HISTORY_CLEAN_THRESHOLD) -> dict[str, Any]:
    """单点校准诊断：题面锚点（dense/关窗/4层/第6分钟）应返回模型~0.807 vs 同批0.5。"""
    history = zones.history(conn)
    engine = get_engine(history)
    key = (weave, bool(vent_open), int(stroke_layers))
    curve = engine["curves"].get(key)
    evidence_by_minute = engine["evidence"].get(key, [])
    if not curve or minute < 1 or minute > len(curve):
        raise DomainError(409, "Reference history is insufficient for this calibration")
    point = curve[minute - 1]
    evidence = evidence_by_minute[minute - 1] if evidence_by_minute else {}
    confidence_ok = point["faded_probability"] + 1e-12 >= confidence_threshold
    history_ok = history_gate_ok(evidence, history_threshold)
    due = earliest_confidence_minute(curve, confidence_threshold)
    feasible = earliest_feasible_minute(
        curve, evidence_by_minute, confidence_threshold, history_threshold
    )
    if confidence_ok and not history_ok:
        verdict = "model_overconfident_vs_same_batch_history"
    elif confidence_ok and history_ok:
        verdict = "both_gates_pass"
    elif not confidence_ok and history_ok:
        verdict = "confidence_insufficient"
    else:
        verdict = "both_gates_fail"
    return {
        "weave": weave,
        "vent_open": bool(vent_open),
        "stroke_layers": int(stroke_layers),
        "minute": minute,
        "model_hazard": round(point["hazard"], 8),
        "model_confidence": round(point["faded_probability"], 8),
        "model_curve": _public_curve(curve),
        "batch": evidence,
        "gates": {
            "confidence_threshold": confidence_threshold,
            "confidence_ok": confidence_ok,
            "history_clean_threshold": history_threshold,
            "history_ok": history_ok,
            "pass": confidence_ok and history_ok,
        },
        "earliest_confidence_minute": due,
        "earliest_feasible_minute": feasible,
        "verdict": verdict,
        "remedies": list(REMEDY_ACTIONS) if not (confidence_ok and history_ok) else [],
    }


def arrange_for_booking(conn, booking_id: int, *,
                         confidence_threshold: float = CONFIDENCE_THRESHOLD,
                         history_threshold: float = HISTORY_CLEAN_THRESHOLD) -> dict[str, Any] | None:
    """供生命周期动作回读单个班次的最新安排项。"""
    row = conn.execute(
        "SELECT t.id, t.reference, t.zone_code, t.next_group, t.departing_group, "
        "t.vent_open, t.stroke_layers, t.state, t.suggested_minute, t.created_at, "
        "t.dry_cloth, t.change_of, z.label AS zone_label, z.cloth_ref, z.weave, z.ghost_limit "
        "FROM zone_turns t JOIN cloth_zones z ON z.code=t.zone_code WHERE t.id=%s",
        (booking_id,),
    ).fetchone()
    if row is None:
        return None
    history = zones.history(conn)
    engine = get_engine(history)
    latest = fetch_latest_checks(conn, [booking_id]).get(booking_id)
    return _with_aliases(arrange_one(
        row, engine, latest,
        confidence_threshold=confidence_threshold,
        history_threshold=history_threshold,
    ))
