from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator


BACKEND_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_ROOT.parent


def deployment_path(relative: str, legacy: str) -> Path:
    """Bundle defaults also apply to directly constructed test Settings.

    APP_* overrides remain authoritative in get_settings; without a bundle
    profile the existing classroom installation keeps its original defaults.
    """
    root = os.environ.get("ATP_BUNDLE_ROOT")
    return (Path(root).expanduser().resolve() / relative) if root else Path(legacy)


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True)

    app_name: str = "Autonomous Teaching Platform"
    environment: str = "development"
    database_url: str = f"sqlite:///{(PROJECT_ROOT / 'data' / 'platform.db').as_posix()}"
    jwt_secret: str = "development-only-change-me-32-characters"
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 480
    data_root: Path = PROJECT_ROOT / "data"
    config_root: Path = PROJECT_ROOT / "configs"
    agent_snapshot_path: Path = Path("/tmp/teaching_sensor_agent/status.json")
    agent_stale_after_sec: float = 5.0
    camera_preview_provider: Literal["ros_jpeg", "hub_webrtc"] = "ros_jpeg"
    camera_check_provider: Literal["ros2", "native_hub"] = "ros2"
    camera_check_config: Path = PROJECT_ROOT / "configs/camera_checks.yaml"
    camera_preview_config: Path = PROJECT_ROOT / "deploy/camera_preview/cameras.json"
    camera_preview_root: Path = PROJECT_ROOT / "var/camera-preview"
    lidar_preview_enabled: bool = False
    lidar_preview_topic: str = "/rslidar_points"
    lidar_preview_root: Path = PROJECT_ROOT / "var/lidar-preview"
    lidar_preview_max_points: int = 12000
    nav680_enabled: bool = False
    nav680_serial_port: str = "/dev/ttyUSB0"
    preview_root: Path = Path("/tmp/autonomous_teaching_platform/previews")
    preview_stale_after_sec: float = 3.0
    bag_job_root: Path = Path("/tmp/teaching_bag_manager")
    min_bag_size_bytes: int = 8
    capture_tolerance: float = 0.8
    max_capture_duration_sec: int = 300
    report_pdf_enabled: bool = True
    cors_origins: tuple[str, ...] = ("http://localhost:5173",)
    bootstrap_admin_username: str | None = None
    bootstrap_admin_password: str | None = None
    demo_bootstrap: bool = False
    fast_calib_workspace: Path = deployment_path("vendor/fast_calib", "/home/wk/wk/cali_tools/fast_cali2_tool/FAST-Calib2-main")
    perception_autoware_root: Path = deployment_path("vendor_ros_ws", "/home/wk/autoware")
    perception_model_root: Path = deployment_path("models/centerpoint", "/home/wk/autoware_data/lidar_centerpoint")
    perception_job_timeout_sec: int = 1800
    meteor_enabled: bool = False
    meteor_model_root: Path = PROJECT_ROOT / "models/meteor/course"
    meteor_dataset_root: Path = PROJECT_ROOT / "data/meteor/course"
    meteor_runtime_bin: Path = PROJECT_ROOT / "var/meteor/bin/meteor_teaching"
    meteor_plugin_root: Path = PROJECT_ROOT / "var/meteor/lib"
    meteor_cache_limit_bytes: int = Field(default=20 * 1024**3, ge=1024**3)
    meteor_free_disk_bytes: int = Field(default=10 * 1024**3, ge=256 * 1024**2)
    meteor_job_timeout_sec: int = Field(default=3600, ge=30, le=14400)
    vision_python: str = str(deployment_path(".venv-vision/bin/python", "/home/wk/wk/yolo26/.venv-ultralytics/bin/python"))
    vision_model_root: Path = deployment_path("models/yolo", "/home/wk/wk/yolo26/weights/ultralytics")
    vision_ufld_root: Path = deployment_path("vendor/ufld", "/home/wk/wk/ufld_v2")
    vision_job_timeout_sec: int = 7200
    kalibr_workspace: Path = deployment_path("vendor/kalibr", "/home/wk/wk/cali_tools/kalibr-master")
    calibration_python: str = "/usr/bin/python3"
    calibration_job_timeout_sec: int = 1800
    exp04_camera_topic: str | None = None
    exp04_camera_msg_type: Literal["sensor_msgs/msg/Image", "sensor_msgs/msg/CompressedImage"] | None = None
    exp04_camera_channels: tuple[dict[str, str], ...] = ()
    workbench_launch_enabled: bool = False
    sensor_config_python: str = "/usr/bin/python3"
    sensor_config_job_timeout_sec: int = 120
    workbench_api_url: str = "http://127.0.0.1:8000"

    @field_validator("workbench_api_url")
    @classmethod
    def validate_workbench_api_url(cls, value: str) -> str:
        from urllib.parse import urlsplit
        url = urlsplit(value)
        local = url.hostname in {"localhost", "127.0.0.1", "::1"}
        if not url.hostname or url.username or url.password or url.path not in {"", "/"} or url.query or url.fragment or not (url.scheme == "https" or (url.scheme == "http" and local)):
            raise ValueError("Workbench API URL must be a local HTTP or HTTPS origin")
        return value.rstrip("/")

    @field_validator("environment")
    @classmethod
    def normalize_environment(cls, value: str) -> str:
        return value.strip().lower()

    @field_validator("agent_stale_after_sec")
    @classmethod
    def validate_staleness(cls, value: float) -> float:
        if value <= 0:
            raise ValueError("agent_stale_after_sec must be positive")
        return value

    @field_validator("lidar_preview_topic")
    @classmethod
    def validate_lidar_preview_topic(cls, value: str) -> str:
        if value != "/rslidar_points":
            raise ValueError("EXP01 LiDAR preview only accepts the deployed RoboSense topic")
        return value

    @field_validator("lidar_preview_max_points")
    @classmethod
    def validate_lidar_preview_max_points(cls, value: int) -> int:
        if not 1000 <= value <= 100000:
            raise ValueError("LiDAR preview point limit must be between 1000 and 100000")
        return value

    @field_validator("nav680_serial_port")
    @classmethod
    def validate_nav680_serial_port(cls, value: str) -> str:
        import re
        if not re.fullmatch(r"/dev/tty[A-Za-z0-9._-]+", value):
            raise ValueError("NAV680 serial port must be a /dev/tty* device")
        return value

    def model_post_init(self, __context: Any) -> None:
        if self.environment == "production":
            normalized = self.jwt_secret.strip().lower()
            placeholders = ("development", "replace", "change-me", "changeme", "example")
            if len(self.jwt_secret) < 32 or any(marker in normalized for marker in placeholders):
                raise ValueError("APP_JWT_SECRET must be a non-placeholder secret of at least 32 characters in production")
            if not self.report_pdf_enabled:
                raise ValueError("APP_REPORT_PDF_ENABLED cannot be disabled in production")

    def config_file(self, filename: str) -> Path:
        external = self.config_root / filename
        if external.is_file():
            return external
        fallback = Path(__file__).resolve().parent / "defaults" / filename
        return fallback

    def rule_file(self, experiment_code: str) -> Path:
        filename = "exp07_vision.yaml" if experiment_code.upper() == "EXP07" else f"{experiment_code.lower()}.yaml"
        external = self.config_root / filename
        if external.is_file():
            return external
        return Path(__file__).resolve().parent / "rules" / filename


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_path(name: str, default: Path) -> Path:
    return Path(os.getenv(name, str(default))).expanduser().resolve()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    cors_raw = os.getenv("APP_CORS_ORIGINS", "http://localhost:5173")
    cors = tuple(item.strip() for item in cors_raw.split(",") if item.strip())
    return Settings(
        environment=os.getenv("APP_ENVIRONMENT", "development"),
        database_url=os.getenv(
            "APP_DATABASE_URL",
            f"sqlite:///{(PROJECT_ROOT / 'data' / 'platform.db').as_posix()}",
        ),
        jwt_secret=os.getenv("APP_JWT_SECRET", "development-only-change-me-32-characters"),
        access_token_minutes=int(os.getenv("APP_ACCESS_TOKEN_MINUTES", "480")),
        data_root=_env_path("APP_DATA_ROOT", PROJECT_ROOT / "data"),
        config_root=_env_path("APP_CONFIG_ROOT", PROJECT_ROOT / "configs"),
        agent_snapshot_path=_env_path(
            "APP_AGENT_SNAPSHOT_PATH", Path("/tmp/teaching_sensor_agent/status.json")
        ),
        agent_stale_after_sec=float(os.getenv("APP_AGENT_STALE_AFTER_SEC", "5")),
        camera_preview_provider=os.getenv("APP_CAMERA_PREVIEW_PROVIDER", "ros_jpeg"),
        camera_check_provider=os.getenv("APP_CAMERA_CHECK_PROVIDER", "ros2"),
        camera_check_config=_env_path("APP_CAMERA_CHECK_CONFIG", PROJECT_ROOT / "configs/camera_checks.yaml"),
        camera_preview_config=_env_path("APP_CAMERA_PREVIEW_CONFIG", PROJECT_ROOT / "deploy/camera_preview/cameras.json"),
        camera_preview_root=_env_path("APP_CAMERA_PREVIEW_ROOT", PROJECT_ROOT / "var/camera-preview"),
        lidar_preview_enabled=_env_bool("APP_LIDAR_PREVIEW_ENABLED", False),
        lidar_preview_topic=os.getenv("APP_LIDAR_PREVIEW_TOPIC", "/rslidar_points"),
        lidar_preview_root=_env_path("APP_LIDAR_PREVIEW_ROOT", PROJECT_ROOT / "var/lidar-preview"),
        lidar_preview_max_points=int(os.getenv("APP_LIDAR_PREVIEW_MAX_POINTS", "12000")),
        nav680_enabled=_env_bool("ATP_START_NAV680", False),
        nav680_serial_port=os.getenv("APP_NAV680_SERIAL_PORT", "/dev/ttyUSB0"),
        preview_root=_env_path("APP_PREVIEW_ROOT", Path("/tmp/autonomous_teaching_platform/previews")),
        preview_stale_after_sec=float(os.getenv("APP_PREVIEW_STALE_AFTER_SEC", "3")),
        bag_job_root=_env_path("APP_BAG_JOB_ROOT", Path("/tmp/teaching_bag_manager")),
        min_bag_size_bytes=int(os.getenv("APP_MIN_BAG_SIZE_BYTES", "8")),
        capture_tolerance=float(os.getenv("APP_CAPTURE_TOLERANCE", "0.8")),
        max_capture_duration_sec=int(os.getenv("APP_MAX_CAPTURE_DURATION_SEC", "300")),
        report_pdf_enabled=_env_bool("APP_REPORT_PDF_ENABLED", True),
        cors_origins=cors,
        bootstrap_admin_username=os.getenv("APP_BOOTSTRAP_ADMIN_USERNAME") or None,
        bootstrap_admin_password=os.getenv("APP_BOOTSTRAP_ADMIN_PASSWORD") or None,
        demo_bootstrap=_env_bool("APP_DEMO_BOOTSTRAP", False),
        fast_calib_workspace=_env_path("APP_FAST_CALIB_WORKSPACE", Settings.model_fields["fast_calib_workspace"].default),
        perception_autoware_root=_env_path("APP_PERCEPTION_AUTOWARE_ROOT", Settings.model_fields["perception_autoware_root"].default),
        perception_model_root=_env_path("APP_PERCEPTION_MODEL_ROOT", Settings.model_fields["perception_model_root"].default),
        perception_job_timeout_sec=int(os.getenv("APP_PERCEPTION_JOB_TIMEOUT_SEC", "1800")),
        meteor_enabled=_env_bool("APP_METEOR_ENABLED", False),
        meteor_model_root=_env_path("APP_METEOR_MODEL_ROOT", Settings.model_fields["meteor_model_root"].default),
        meteor_dataset_root=_env_path("APP_METEOR_DATASET_ROOT", Settings.model_fields["meteor_dataset_root"].default),
        meteor_runtime_bin=_env_path("APP_METEOR_RUNTIME_BIN", Settings.model_fields["meteor_runtime_bin"].default),
        meteor_plugin_root=_env_path("APP_METEOR_PLUGIN_ROOT", Settings.model_fields["meteor_plugin_root"].default),
        meteor_cache_limit_bytes=int(os.getenv("APP_METEOR_CACHE_LIMIT_BYTES", str(20 * 1024**3))),
        meteor_free_disk_bytes=int(os.getenv("APP_METEOR_FREE_DISK_BYTES", str(10 * 1024**3))),
        meteor_job_timeout_sec=int(os.getenv("APP_METEOR_JOB_TIMEOUT_SEC", "3600")),
        vision_python=os.getenv("APP_VISION_PYTHON", Settings.model_fields["vision_python"].default),
        vision_model_root=_env_path("APP_VISION_MODEL_ROOT", Settings.model_fields["vision_model_root"].default),
        vision_ufld_root=_env_path("APP_VISION_UFLD_ROOT", Settings.model_fields["vision_ufld_root"].default),
        vision_job_timeout_sec=int(os.getenv("APP_VISION_JOB_TIMEOUT_SEC", "7200")),
        kalibr_workspace=_env_path("APP_KALIBR_WORKSPACE", Settings.model_fields["kalibr_workspace"].default),
        calibration_python=os.getenv("APP_CALIBRATION_PYTHON", "/usr/bin/python3"),
        calibration_job_timeout_sec=int(os.getenv("APP_CALIBRATION_JOB_TIMEOUT_SEC", "1800")),
        exp04_camera_topic=os.getenv("APP_EXP04_CAMERA_TOPIC") or None,
        exp04_camera_msg_type=os.getenv("APP_EXP04_CAMERA_MSG_TYPE") or None,
        exp04_camera_channels=tuple(json.loads(os.getenv("APP_EXP04_CAMERA_CHANNELS", "[]"))),
        workbench_launch_enabled=_env_bool("APP_WORKBENCH_LAUNCH_ENABLED", False),
        sensor_config_python=os.getenv("APP_SENSOR_CONFIG_PYTHON", "/usr/bin/python3"),
        sensor_config_job_timeout_sec=int(os.getenv("APP_SENSOR_CONFIG_JOB_TIMEOUT_SEC", "120")),
        workbench_api_url=os.getenv("APP_WORKBENCH_API_URL", "http://127.0.0.1:8000"),
    )


def exp04_runtime_cameras(settings: Settings, fallback: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if settings.exp04_camera_channels:
        result = [dict(item) for item in settings.exp04_camera_channels]
        required = {'id', 'name', 'topic', 'msg_type'}
        if any(set(item) != required or not item['topic'].startswith('/') or
               item['msg_type'] not in {'sensor_msgs/msg/Image', 'sensor_msgs/msg/CompressedImage'}
               for item in result):
            raise ValueError('APP_EXP04_CAMERA_CHANNELS contains an invalid camera mapping')
        if len({item['id'] for item in result}) != len(result):
            raise ValueError('APP_EXP04_CAMERA_CHANNELS contains duplicate camera IDs')
        return result
    if settings.exp04_camera_topic and settings.exp04_camera_msg_type and fallback:
        return [{**fallback[0], 'topic': settings.exp04_camera_topic,
                 'msg_type': settings.exp04_camera_msg_type}, *fallback[1:]]
    return fallback


def load_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    with path.open("r", encoding="utf-8") as stream:
        value = yaml.safe_load(stream) or {}
    if not isinstance(value, dict):
        raise ValueError(f"Configuration must be a mapping: {path}")
    return value


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def validate_configuration(settings: Settings) -> None:
    vehicle = load_yaml(settings.config_file("vehicle.yaml"))
    topics_document = load_yaml(settings.config_file("topics.yaml"))
    experiment = load_yaml(settings.rule_file("EXP01"))
    sensors = vehicle.get("sensors")
    if not isinstance(sensors, list) or not sensors:
        raise ValueError("vehicle.yaml must define at least one sensor")
    sensor_ids = [str(item.get("id")) for item in sensors if isinstance(item, dict) and item.get("id")]
    if len(sensor_ids) != len(sensors) or len(set(sensor_ids)) != len(sensor_ids):
        raise ValueError("vehicle.yaml sensor IDs must be present and unique")
    topics = topics_document.get("sensors", topics_document)
    if not isinstance(topics, dict):
        raise ValueError("topics.yaml sensors must be a mapping")
    missing = [
        str(item["id"])
        for item in sensors
        if item.get("required") is True and str(item["id"]) not in topics
    ]
    if missing:
        raise ValueError(f"Required sensors have no topic configuration: {missing}")
    rules = experiment.get("rules")
    if not isinstance(rules, list) or not rules:
        raise ValueError("exp01.yaml must define scoring rules")
    from .services.sensor_config import validate_course as validate_exp02
    validate_exp02(load_yaml(settings.rule_file("EXP02")))
    from .pointcloud_course import validate_course as validate_exp03
    validate_exp03(load_yaml(settings.rule_file("EXP03")))
    from .services.calibration import validate_course
    validate_course(load_yaml(settings.rule_file("EXP04")))
    from .services.lidar_camera import validate_course as validate_exp05
    validate_exp05(load_yaml(settings.rule_file("EXP05")))
    from .services.perception import validate_course as validate_exp06
    validate_exp06(load_yaml(settings.rule_file("EXP06")))
    configured_total = sum(float(item.get("max_score", 0)) for item in rules if isinstance(item, dict))
    expected_total = float(experiment.get("total_score", configured_total))
    if configured_total != expected_total:
        raise ValueError(f"Scoring rule total {configured_total} does not equal {expected_total}")
