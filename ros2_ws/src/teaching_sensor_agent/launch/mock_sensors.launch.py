from launch import LaunchDescription
from launch_ros.actions import Node


def generate_launch_description():
    return LaunchDescription(
        [
            Node(
                package="teaching_sensor_agent",
                executable="teaching_sensor_mock_publisher",
                name="teaching_sensor_mock_publisher",
                output="screen",
            )
        ]
    )
