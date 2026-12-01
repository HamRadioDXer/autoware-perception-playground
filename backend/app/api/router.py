from fastapi import APIRouter

from .calibration import router as calibration_router
from .admin import router as admin_router
from .auth import router as auth_router
from .reports import router as reports_router
from .sessions import router as sessions_router
from .teacher import router as teacher_router


api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth_router)
api_router.include_router(sessions_router)
api_router.include_router(teacher_router)
api_router.include_router(admin_router)
api_router.include_router(reports_router)

api_router.include_router(calibration_router)

from .lidar_camera import router as lidar_camera_router
api_router.include_router(lidar_camera_router)

from .perception import router as perception_router
api_router.include_router(perception_router)

from .pointcloud import router as pointcloud_router
api_router.include_router(pointcloud_router)

from .calibration_workspace import router as calibration_workspace_router
api_router.include_router(calibration_workspace_router)

from .vision import router as vision_router
api_router.include_router(vision_router)

from .sensor_config import router as sensor_config_router
api_router.include_router(sensor_config_router)

from .fusion import router as fusion_router
api_router.include_router(fusion_router)

from .roster import router as roster_router
api_router.include_router(roster_router)

from ..camera_preview import router as camera_preview_router
api_router.include_router(camera_preview_router)

from ..lidar_preview import router as lidar_preview_router
api_router.include_router(lidar_preview_router)

from .meteor import router as meteor_router
api_router.include_router(meteor_router)
