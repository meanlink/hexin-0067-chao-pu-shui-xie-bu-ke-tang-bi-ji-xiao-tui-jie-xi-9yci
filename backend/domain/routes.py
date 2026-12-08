from fastapi import APIRouter

from domain import zone_routes, booking_routes

router=APIRouter()
router.include_router(zone_routes.router)
router.include_router(booking_routes.router)
