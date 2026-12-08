from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain import zones

router=APIRouter(tags=["Water-writing cloth strips"])


@router.get("/zones/{code}")
def detail(code: str,_=Depends(allow())):
    with transaction() as conn:
        return zones.inventory(conn,code)
