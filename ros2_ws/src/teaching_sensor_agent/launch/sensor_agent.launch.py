from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.conditions import IfCondition
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    default_config = str(
        Path(get_package_share_directory("teaching_sensor_agent")) / "config" / "sensors.yaml"
    )
    config_arg = DeclareLaunchArgument("config_file", default_value=default_config)
    return LaunchDescription(
        [
            config_arg,
            DeclareLaunchArgument("start_io_bridge", default_value="true"),
            DeclareLaunchArgument("io_config_file", default_value=str(
                Path(get_package_share_directory("teaching_sensor_agent")) / "config" / "io_bridge.yaml"
            )),
            Node(
                package="teaching_sensor_agent",
                executable="teaching_io_bridge_node",
                name="teaching_io_bridge",
                output="screen",
                parameters=[LaunchConfiguration("io_config_file")],
                condition=IfCondition(LaunchConfiguration("start_io_bridge")),
            ),
            Node(
                package="teaching_sensor_agent",
                executable="teaching_sensor_agent_node",
                name="teaching_sensor_agent",
                output="screen",
                parameters=[LaunchConfiguration("config_file")],
            ),
        ]
    )
