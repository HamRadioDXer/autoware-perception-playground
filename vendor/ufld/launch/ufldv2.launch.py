from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    model_directory = Path(get_package_share_directory("ufldv2_ros2")) / "models"
    candidates = (
        model_directory / "culane_res18_int8.engine",
        model_directory / "culane_res18_fp16_optimized.engine",
        model_directory / "culane_res18_fp16.engine",
    )
    default_engine = str(next((path for path in candidates if path.exists()), candidates[0]))
    arguments = [
        DeclareLaunchArgument(
            "engine_path",
            default_value=default_engine,
            description="Absolute path to the TensorRT engine",
        ),
        DeclareLaunchArgument(
            "input_topic",
            default_value="/camera/image_raw",
            description="Input sensor_msgs/Image topic",
        ),
        DeclareLaunchArgument(
            "lanes_topic",
            default_value="/perception/ufldv2/lanes",
            description="Structured LaneArray output topic",
        ),
        DeclareLaunchArgument(
            "overlay_topic",
            default_value="/perception/ufldv2/overlay",
            description="Rendered sensor_msgs/Image output topic",
        ),
        DeclareLaunchArgument(
            "publish_overlay",
            default_value="false",
            description="Publish the rendered debug image",
        ),
    ]
    node = Node(
        package="ufldv2_ros2",
        executable="ufldv2_ros2_node",
        name="ufldv2_lane_detector",
        output="screen",
        parameters=[
            {
                "engine_path": LaunchConfiguration("engine_path"),
                "input_topic": LaunchConfiguration("input_topic"),
                "lanes_topic": LaunchConfiguration("lanes_topic"),
                "overlay_topic": LaunchConfiguration("overlay_topic"),
                "publish_overlay": LaunchConfiguration("publish_overlay"),
            }
        ],
    )
    return LaunchDescription(arguments + [node])
