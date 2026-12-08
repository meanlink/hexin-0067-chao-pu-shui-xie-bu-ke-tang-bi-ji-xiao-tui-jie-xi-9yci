"""班次生命周期动作：顺延 / 换干布 / 撤班 / 换班。

不变量（题面）：换班或撤班后，已开始练习的班次保留原接席记录。
因此所有动作都只：
1. 向 turn_actions 追加一条不可变动作日志；
2. 更新 zone_turns 的生命周期状态/标记；
3. 换班采用“原班次冻结为 changed + 派生新班次（change_of 回指）”，
   fading_checks / contrast_marks / cloth_dividers / wait_probabilities /
   zone_transfers 一律不删除、不改写。
"""
from __future__ import annotations

from uuid import uuid4

from psycopg.types.json import Jsonb

from core.errors import DomainError
from domain import arrangements, booking_store, intake
from domain.contracts import CancelIn, ChangeIn, DeferIn, DryClothIn


def _detail_with_arrangement(conn, booking_id: int) -> dict:
    detail = booking_store.detail(conn, booking_id)
    detail["arrangement"] = arrangements.arrange_for_booking(conn, booking_id)
    return detail


def _log_action(conn, booking_id: int, action: str, actor: int,
                minute: int | None = None, payload: dict | None = None) -> dict:
    return conn.execute(
        "INSERT INTO turn_actions(booking_id,action,actor,minute,payload) "
        "VALUES (%s,%s,%s,%s,%s) RETURNING id,action,minute,payload,created_at",
        (booking_id, action, actor, minute, Jsonb(payload or {})),
    ).fetchone()


def defer(conn, booking: dict, body: DeferIn | None, actor: int) -> dict:
    if booking["state"] in ("cancelled", "changed"):
        raise DomainError(409, "A cancelled or replaced booking cannot be deferred")
    if booking["state"] == "handed":
        raise DomainError(409, "The zone has already been handed over")
    if booking["state"] == "ready":
        raise DomainError(409, "The strip is already verified ready; confirm the handoff instead")
    if booking["state"] not in ("queued", "waiting", "retry", "unsupported"):
        raise DomainError(409, "Deferral is not allowed in this state")

    arrangement = arrangements.arrange_for_booking(conn, booking["id"])
    target = (body.minute if body and body.minute is not None else None)
    if target is None:
        target = (arrangement or {}).get("feasible_minute")
        if target is None and arrangement and arrangement.get("forecast"):
            target = arrangement["forecast"].get("minute")
        target = target or booking["suggested_minute"] or 7

    previous = booking["suggested_minute"]
    if previous is not None and target <= previous:
        raise DomainError(409, f"Deferral minute must be later than the current forecast minute {previous}")

    conn.execute(
        "UPDATE zone_turns SET suggested_minute=%s, "
        "state=CASE WHEN state='queued' THEN 'waiting' ELSE state END WHERE id=%s",
        (target, booking["id"]),
    )
    evidence = None
    if arrangement and arrangement.get("weave") and arrangement.get("forecast"):
        # 用目标分钟重新取同批证据，回显顺延后的门控状态；
        # weave/vent/layers 来自带 cloth_zones 连接的安排项（锁定的 booking 行只有 zone_code）
        key = (arrangement["weave"], arrangement["vent_open"], arrangement["stroke_layers"])
        history = arrangements.zones.history(conn)
        evidence = arrangements.batch_evidence(history, *key, target)
    action = _log_action(
        conn, booking["id"], "defer", actor, minute=target,
        payload={"previous_minute": previous,
                 "reason": body.reason if body else None,
                 "target_batch": evidence},
    )
    detail = _detail_with_arrangement(conn, booking["id"])
    detail["last_action"] = action
    detail["deferral"] = {"minute": target, "previous_minute": previous,
                          "batch_at_target": evidence}
    return detail


def switch_dry_cloth(conn, booking: dict, body: DryClothIn | None, actor: int) -> dict:
    if booking["state"] in ("cancelled", "changed"):
        raise DomainError(409, "A cancelled or replaced booking cannot switch cloth")
    if booking["state"] == "handed":
        raise DomainError(409, "The zone has already been handed over")
    if booking["state"] == "ready":
        raise DomainError(409, "The strip is already verified ready; confirm the handoff instead")

    cloth_code = body.cloth_code if body else None
    note = body.note if body else None
    conn.execute("UPDATE zone_turns SET dry_cloth=true WHERE id=%s", (booking["id"],))
    action = _log_action(
        conn, booking["id"], "dry_cloth", actor,
        payload={"cloth_code": cloth_code, "note": note,
                 "decision": "uncertain_forecast_uses_dry_cloth"},
    )
    detail = _detail_with_arrangement(conn, booking["id"])
    detail["last_action"] = action
    detail["dry_cloth_switch"] = {"dry_cloth": True, "cloth_code": cloth_code}
    return detail


def cancel(conn, booking: dict, body: CancelIn | None, actor: int) -> dict:
    reason = body.reason if body else None

    if booking["state"] == "cancelled":
        detail = _detail_with_arrangement(conn, booking["id"])
        detail["idempotent_replay"] = True
        return detail

    if booking["state"] == "changed":
        raise DomainError(409, "This booking was already replaced by a changed shift")

    # 已完成接席的班次：撤班动作留痕，但原接席记录（zone_transfers 等）原样保留
    if booking["state"] == "handed":
        action = _log_action(
            conn, booking["id"], "cancel", actor,
            payload={"reason": reason, "preserved_handoff": True},
        )
        detail = _detail_with_arrangement(conn, booking["id"])
        detail["last_action"] = action
        detail["cancellation"] = {"state": "handed", "handoff_preserved": True}
        return detail

    conn.execute("UPDATE zone_turns SET state='cancelled' WHERE id=%s", (booking["id"],))
    action = _log_action(
        conn, booking["id"], "cancel", actor,
        payload={"reason": reason, "records_preserved": True},
    )
    detail = _detail_with_arrangement(conn, booking["id"])
    detail["last_action"] = action
    detail["cancellation"] = {"state": "cancelled", "records_preserved": True}
    return detail


def change(conn, booking: dict, body: ChangeIn | None, actor: int) -> dict:
    if booking["state"] == "cancelled":
        raise DomainError(409, "A cancelled booking cannot be changed")
    if booking["state"] == "changed":
        raise DomainError(409, "This booking was already changed into a replacement shift")

    changes = {}
    if body is not None:
        if body.next_group is not None:
            changes["next_group"] = body.next_group
        if body.zone_code is not None:
            changes["zone_code"] = body.zone_code
        if body.minute is not None:
            changes["minute"] = body.minute
        if body.reason is not None:
            changes["reason"] = body.reason

    # 已接席的班次只登记换班意图，绝不触碰原接席记录
    if booking["state"] == "handed":
        action = _log_action(
            conn, booking["id"], "change", actor,
            minute=(body.minute if body else None),
            payload={**changes, "preserved_handoff": True},
        )
        detail = _detail_with_arrangement(conn, booking["id"])
        detail["last_action"] = action
        detail["change"] = {"forked": False, "handoff_preserved": True, "changes": changes}
        return detail

    new_zone = changes.get("zone_code", booking["zone_code"])
    new_group = changes.get("next_group", booking["next_group"])
    if new_group == booking["departing_group"]:
        raise DomainError(422, "The new incoming group must differ from the departing group")

    new_reference = f"CHG-{booking['id']}-{uuid4().hex[:8].upper()}"
    new_body = intake.BookingIn(
        reference=new_reference,
        zone_code=new_zone,
        next_group=new_group,
        departing_group=booking["departing_group"],
        vent_open=booking["vent_open"],
        stroke_layers=booking["stroke_layers"],
    )

    # 先冻结原班次以释放该条区的“每区一个开放轮次”部分唯一索引，
    # 再派生新班次；若派生失败，整个事务回滚，原班次状态不变。
    conn.execute("UPDATE zone_turns SET state='changed' WHERE id=%s", (booking["id"],))
    created = intake.reserve(conn, new_body, actor)
    new_booking_id = created["booking_id"]
    conn.execute("UPDATE zone_turns SET change_of=%s WHERE id=%s", (booking["id"], new_booking_id))

    if body is not None and body.minute is not None:
        conn.execute("UPDATE zone_turns SET suggested_minute=%s WHERE id=%s",
                     (body.minute, new_booking_id))

    action = _log_action(
        conn, booking["id"], "change", actor,
        minute=(body.minute if body else None),
        payload={**changes, "new_booking_id": new_booking_id,
                 "new_reference": new_reference, "records_preserved": True},
    )

    original = _detail_with_arrangement(conn, booking["id"])
    replacement = booking_store.detail(conn, new_booking_id)
    original["last_action"] = action
    original["change"] = {
        "forked": True,
        "replacement_booking_id": new_booking_id,
        "replacement_reference": new_reference,
        "changes": changes,
        "replacement": replacement,
    }
    return original
