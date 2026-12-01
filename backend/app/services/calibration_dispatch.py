from ..errors import NotFoundError
from .calibration import CalibrationService


def calibration_service(settings, code):
    if code == 'EXP10':
        from .meteor import MeteorService
        return MeteorService(settings)
    if code == 'EXP08':
        from .fusion import FusionService
        return FusionService(settings)
    if code == 'EXP02':
        from .sensor_config import SensorConfigurationService
        return SensorConfigurationService(settings)
    if code == 'EXP03':
        from .pointcloud import PointCloudService
        return PointCloudService(settings)
    if code == 'EXP04':
        return CalibrationService(settings)
    if code == 'EXP05':
        from .lidar_camera import LidarCameraService
        return LidarCameraService(settings)
    if code == 'EXP06':
        from .perception import PerceptionService
        return PerceptionService(settings)
    if code == 'EXP07':
        from .vision import VisionService
        return VisionService(settings)
    raise NotFoundError('该实验没有专用工作台')
