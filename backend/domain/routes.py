from fastapi import APIRouter

from domain import zone_routes, booking_routes, arrangement_routes

router=APIRouter()
router.include_router(zone_routes.router)
# 安排表的字面路径（/water-turns/arrangements、/calibration）必须先于
# booking_routes 的 /water-turns/{item} 整数路径注册
router.include_router(arrangement_routes.router)
router.include_router(booking_routes.router)
