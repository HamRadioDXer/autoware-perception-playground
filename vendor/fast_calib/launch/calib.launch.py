"""
Launch file for FAST-Calib2 single-scene LiDAR-camera calibration.
Replaces calib.launch (ROS1).

Usage:
  ros2 launch fast_calib calib.launch.py
  ros2 launch fast_calib calib.launch.py rviz:=false
"""

import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.conditions import IfCondition
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    pkg = get_package_share_directory('fast_calib')
    config = os.path.join(pkg, 'config', 'qr_params.yaml')
    rviz_cfg = os.path.join(pkg, 'rviz_cfg', 'fast_livo2.rviz')

    rviz_arg = DeclareLaunchArgument(
        'rviz',
        default_value='true',
        description='Launch RViz2 for debug visualization'
    )

    calib_node = Node(
        package='fast_calib',
        executable='fast_calib',
        name='fast_calib',
        output='screen',
        parameters=[config],
    )

    rviz_node = Node(
        package='rviz2',
        executable='rviz2',
        name='rviz2',
        arguments=['-d', rviz_cfg],
        condition=IfCondition(LaunchConfiguration('rviz')),
    )

    return LaunchDescription([
        rviz_arg,
        calib_node,
        rviz_node,
    ])
