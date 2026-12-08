from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain import booking_store, handoff, intake, fading_checks
from domain.contracts import AcceptIn, BookingIn, DividerIn, FadeIn

router=APIRouter(prefix="/water-turns",tags=["Cloth fade, isolation and reception"])


@router.post("",status_code=202)
def reserve(body: BookingIn,user=Depends(allow("operator"))):
    with transaction() as conn:
        return intake.reserve(conn,body,user["id"])


@router.get("/{item}")
def detail(item: int,_=Depends(allow())):
    with transaction() as conn:
        return booking_store.detail(conn,item)


@router.post("/{item}/fade")
def check_fade(item: int,body: FadeIn,user=Depends(allow("operator"))):
    with transaction() as conn:
        return fading_checks.record(conn,booking_store.booking(conn,item,lock=True),body,user["id"])


@router.post("/{item}/isolate", status_code=201)
def isolate(item: int, body: DividerIn, user=Depends(allow("operator"))):
    with transaction() as conn:
        return fading_checks.isolate(conn, booking_store.booking(conn,item,lock=True), body, user["id"])


@router.post("/{item}/accept")
def accept(item: int,body: AcceptIn,user=Depends(allow("admin"))):
    with transaction() as conn:
        return handoff.deliver(conn,booking_store.booking(conn,item,lock=True),body,user["id"])
