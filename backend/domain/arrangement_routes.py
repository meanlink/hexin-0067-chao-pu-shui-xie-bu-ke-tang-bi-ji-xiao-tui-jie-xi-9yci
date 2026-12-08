from fastapi import APIRouter, Depends, Query

from core.access import allow
from core.db import transaction
from core.errors import DomainError
from domain import arrangements, lifecycle
from domain.booking_store import booking
from domain.contracts import CancelIn, ChangeIn, DeferIn, DryClothIn

router = APIRouter(prefix="/water-turns", tags=["Fulfillable handoff arrangements"])


@router.post("/arrangements", operation_id="generate_water_turn_arrangements")
@router.get("/arrangements", operation_id="list_water_turn_arrangements")
@router.get("/schedule", operation_id="list_water_turn_schedule_alias")
@router.get("/plans", operation_id="list_water_turn_plans_alias")
@router.get("/handoff-plans", operation_id="list_handoff_plans_alias")
def arrangement_table(
    date: str | None = Query(None, description="当天日期 YYYY-MM-DD，默认 UTC 今天"),
    zone_code: str | None = Query(None),
    all_days: bool = Query(False, alias="all", description="忽略当天过滤，返回全部班次"),
    confidence: float = Query(arrangements.CONFIDENCE_THRESHOLD, ge=0.5, le=0.99),
    history_rate: float = Query(arrangements.HISTORY_CLEAN_THRESHOLD, ge=0.0, le=1.0),
    persist: bool = Query(False, description="是否把本次安排快照 upsert 到 handoff_arrangements"),
    _user=Depends(allow()),
):
    try:
        day = arrangements.parse_day(date)
    except ValueError as error:
        raise DomainError(400, str(error)) from None
    with transaction() as conn:
        return arrangements.generate_table(
            conn, day=day, zone_code=zone_code, include_all=all_days,
            confidence_threshold=confidence, history_threshold=history_rate,
            persist=persist,
        )


@router.get("/calibration", operation_id="calibrate_batch_history_vs_model")
def calibration(
    weave: str = Query("dense", pattern="^(open|dense)$"),
    vent_open: bool = Query(False),
    stroke_layers: int = Query(4, ge=1, le=4),
    minute: int = Query(6, ge=1, le=12),
    confidence: float = Query(arrangements.CONFIDENCE_THRESHOLD, ge=0.5, le=0.99),
    history_rate: float = Query(arrangements.HISTORY_CLEAN_THRESHOLD, ge=0.0, le=1.0),
    _user=Depends(allow()),
):
    with transaction() as conn:
        return arrangements.calibration(
            conn, weave, vent_open, stroke_layers, minute,
            confidence_threshold=confidence, history_threshold=history_rate,
        )


def _run(item: int, fn, body, user):
    with transaction() as conn:
        turn = booking(conn, item, lock=True)
        return fn(conn, turn, body, user["id"])


@router.post("/{item}/defer", operation_id="defer_water_turn")
@router.post("/{item}/postpone", operation_id="postpone_water_turn_alias")
@router.post("/{item}/reschedule", operation_id="reschedule_water_turn_alias")
def defer(item: int, body: DeferIn | None = None, user=Depends(allow("operator"))):
    return _run(item, lifecycle.defer, body, user)


@router.post("/{item}/dry-cloth", operation_id="switch_to_dry_cloth")
@router.post("/{item}/dry_cloth", operation_id="switch_to_dry_cloth_snake_alias")
@router.post("/{item}/switch-dry", operation_id="switch_dry_alias")
def dry_cloth(item: int, body: DryClothIn | None = None, user=Depends(allow("operator"))):
    return _run(item, lifecycle.switch_dry_cloth, body, user)


@router.post("/{item}/cancel", operation_id="cancel_water_turn")
@router.post("/{item}/withdraw", operation_id="withdraw_water_turn_alias")
def cancel(item: int, body: CancelIn | None = None, user=Depends(allow("operator"))):
    return _run(item, lifecycle.cancel, body, user)


@router.post("/{item}/change", operation_id="change_water_turn")
@router.post("/{item}/transfer", operation_id="transfer_water_turn_alias")
@router.post("/{item}/swap", operation_id="swap_water_turn_alias")
def change_shift(item: int, body: ChangeIn | None = None, user=Depends(allow("operator"))):
    return _run(item, lifecycle.change, body, user)
