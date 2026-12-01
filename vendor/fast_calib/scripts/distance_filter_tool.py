#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
功能：
1) 自动检测 rosbag2 中雷达点云类型：
   - sensor_msgs/msg/PointCloud2  (如 /hesai/pandar)
   - livox_ros_driver2/msg/CustomMsg (如 /livox/lidar)
2) 按各自的解析方式把点云导出成一个带 intensity 的 PCD 文件 (x y z intensity, ASCII)
3) 使用 Open3D 对该 PCD 进行交互选点（至少 4 个点），并根据 4 个点计算包围范围，
   保存为同名 .txt 文件。

依赖（ROS2 Humble）：
    - rosbag2_py
    - rclpy
    - sensor_msgs
    - open3d, numpy

用法示例：
    python distance_filter_tool.py
    python distance_filter_tool.py /path/to/data.db3 /path/to/output_dir
"""

import os
import sys
import struct
import numpy as np
import open3d as o3d

try:
    import rosbag2_py
    from rclpy.serialization import deserialize_message
    from rosidl_runtime_py.utilities import get_message
except ImportError as e:
    print(f"[ERROR] ROS2 Python packages not found: {e}", file=sys.stderr)
    print("Source your ROS2 Humble workspace first.", file=sys.stderr)
    sys.exit(1)


# ===================== 通用：保存 PCD =====================

def save_pcd_with_intensity(points, intensities, output_path):
    """
    保存点云为带 intensity 字段的 PCD 文件 (ASCII 格式)
    """
    N = len(points)
    header = f"""# .PCD v0.7 - Point Cloud Data file format
VERSION 0.7
FIELDS x y z intensity
SIZE 4 4 4 4
TYPE F F F F
COUNT 1 1 1 1
WIDTH {N}
HEIGHT 1
POINTS {N}
DATA ascii
"""
    with open(output_path, 'w') as f:
        f.write(header)
        for (x, y, z), inten in zip(points, intensities):
            f.write(f"{x} {y} {z} {inten}\n")
    print(f"[PCD] 保存带 intensity 字段的点云到: {output_path}")


# ===================== rosbag2 reader helper =====================

def open_bag_reader(bag_file):
    """打开 rosbag2 bag，返回 (reader, topic_types_dict)。"""
    storage_options = rosbag2_py.StorageOptions(uri=bag_file, storage_id='')
    converter_options = rosbag2_py.ConverterOptions(
        input_serialization_format='cdr',
        output_serialization_format='cdr',
    )
    reader = rosbag2_py.SequentialReader()
    reader.open(storage_options, converter_options)

    topic_types = {}
    for info in reader.get_all_topics_and_types():
        topic_types[info.name] = info.type

    return reader, topic_types


# ===================== 情况 1：PointCloud2 =====================

def read_pointcloud2_field(msg, field_name):
    """从 PointCloud2 消息中读取指定字段的所有 float32 值。"""
    # 找字段偏移
    offset = None
    for field in msg.fields:
        if field.name == field_name:
            offset = field.offset
            break
    if offset is None:
        return None

    values = []
    point_step = msg.point_step
    data = bytes(msg.data)
    n = msg.width * msg.height
    for i in range(n):
        start = i * point_step + offset
        val = struct.unpack_from('f', data, start)[0]
        values.append(val)
    return values


def find_intensity_field_names(msg):
    """在 PointCloud2 的 fields 中自动检测强度字段名称。"""
    candidates = ["intensity", "reflectivity", "i", "ref"]
    for field in msg.fields:
        if field.name.lower() in candidates:
            return field.name
    return None


def convert_pointcloud2_bag_to_pcd(
    bag_file,
    output_dir,
    topic_name="/hesai/pandar",
    pcd_name="sensor_PointCloud2_inten_ascii.pcd"
):
    """将 rosbag2 中 PointCloud2 类型的点云合并导出为一个 PCD 文件。"""
    print(f"[Bag] 打开 rosbag2: {bag_file}")

    PointCloud2 = get_message('sensor_msgs/msg/PointCloud2')

    reader, topic_types = open_bag_reader(bag_file)

    # 先扫描一帧确认 intensity 字段
    intensity_field = None
    while reader.has_next():
        topic, data, _ = reader.read_next()
        if topic != topic_name:
            continue
        msg = deserialize_message(data, PointCloud2)
        intensity_field = find_intensity_field_names(msg)
        break

    if not intensity_field:
        print("[ERROR] 未找到强度字段! 退出 PointCloud2 转换。", file=sys.stderr)
        return None

    print(f"[Bag] 检测到 intensity 字段: {intensity_field}")

    # 重新打开以从头读取
    reader, _ = open_bag_reader(bag_file)

    all_points = []
    all_intensities = []
    print(f"[Bag] 开始从 topic '{topic_name}' 读取 PointCloud2 点云...")

    while reader.has_next():
        topic, data, _ = reader.read_next()
        if topic != topic_name:
            continue
        msg = deserialize_message(data, PointCloud2)
        point_step = msg.point_step
        raw = bytes(msg.data)
        n = msg.width * msg.height

        x_off = next((f.offset for f in msg.fields if f.name == 'x'), None)
        y_off = next((f.offset for f in msg.fields if f.name == 'y'), None)
        z_off = next((f.offset for f in msg.fields if f.name == 'z'), None)
        i_off = next((f.offset for f in msg.fields if f.name == intensity_field), None)
        if None in (x_off, y_off, z_off, i_off):
            continue
        for idx in range(n):
            base = idx * point_step
            x, y, z = struct.unpack_from('fff', raw, base + x_off)
            inten = struct.unpack_from('f', raw, base + i_off)[0]
            if any(map(lambda v: v != v, (x, y, z))):  # nan check
                continue
            all_points.append([x, y, z])
            all_intensities.append(inten)

    if not all_points:
        print("[ERROR] 未找到 PointCloud2 点云数据！", file=sys.stderr)
        return None

    output_path = os.path.join(output_dir, pcd_name)
    save_pcd_with_intensity(all_points, all_intensities, output_path)
    return output_path


# ===================== 情况 2：Livox CustomMsg =====================

def convert_livox_custom_bag_to_pcd(
    bag_file,
    output_dir,
    topic_name="/livox/lidar",
    pcd_name="livox_CustomMsg_inten_ascii.pcd"
):
    """将 rosbag2 中 livox_ros_driver2/msg/CustomMsg 类型的点云合并导出。"""
    print(f"[Bag] 打开 rosbag2: {bag_file}")

    CustomMsg = get_message('livox_ros_driver2/msg/CustomMsg')

    reader, _ = open_bag_reader(bag_file)

    all_points = []
    all_intensities = []
    print(f"[Bag] 开始从 topic '{topic_name}' 读取 CustomMsg 点云...")

    while reader.has_next():
        topic, data, _ = reader.read_next()
        if topic != topic_name:
            continue
        msg = deserialize_message(data, CustomMsg)
        for pt in msg.points:
            all_points.append([pt.x, pt.y, pt.z])
            all_intensities.append(float(pt.reflectivity))

    if not all_points:
        print("[ERROR] 未找到 Livox CustomMsg 点云数据!", file=sys.stderr)
        return None

    output_path = os.path.join(output_dir, pcd_name)
    intensities = np.array(all_intensities, dtype=np.float32)
    save_pcd_with_intensity(all_points, intensities, output_path)
    return output_path


# ===================== 自动检测：这个 bag 用哪种方式 =====================

def detect_lidar_msg_type(bag_file):
    """
    扫描 bag 的 topic 类型列表，检测是否有 PointCloud2 或 Livox CustomMsg。
    返回: "PointCloud2", "CustomMsg", 或 None
    """
    print(f"[Detect] 扫描 bag: {bag_file}")
    _, topic_types = open_bag_reader(bag_file)

    has_pc2 = any('PointCloud2' in t for t in topic_types.values())
    has_livox = any('CustomMsg' in t for t in topic_types.values())

    if has_pc2 and has_livox:
        print("[Detect] 同时检测到 PointCloud2 和 Livox CustomMsg, 默认使用 PointCloud2。")
        return "PointCloud2"
    elif has_pc2:
        print("[Detect] 检测到 PointCloud2 点云。")
        return "PointCloud2"
    elif has_livox:
        print("[Detect] 检测到 Livox CustomMsg 点云。")
        return "CustomMsg"
    else:
        print("[Detect] 未检测到 PointCloud2 或 Livox CustomMsg 点云。")
        return None


# ===================== Open3D 交互选点 & 保存范围 =====================

def select_and_save_points(pcd_folder, target_pcd_name):
    """在给定目录中读取指定 PCD 文件，用 Open3D 交互式选点并保存范围。"""
    pcd_path = os.path.join(pcd_folder, target_pcd_name)
    if not os.path.isfile(pcd_path):
        print(f"[ERROR] 指定的 PCD 文件不存在: {pcd_path}", file=sys.stderr)
        return

    pcd = o3d.io.read_point_cloud(pcd_path)
    if not pcd.has_points():
        print(f"[ERROR] {target_pcd_name} 中没有点云数据，已跳过", file=sys.stderr)
        return

    print(f"\n正在处理: {target_pcd_name}")
    print("请在可视化窗口中按住 Shift 用鼠标左键选择点(至少4个)，然后按 Q 键关闭窗口")

    vis = o3d.visualization.VisualizerWithEditing()
    vis.create_window(window_name=f"选择点 - {target_pcd_name}")
    vis.add_geometry(pcd)
    vis.run()
    vis.destroy_window()

    selected_indices = vis.get_picked_points()

    if not selected_indices:
        print(f"[ERROR] 未选择任何点，{target_pcd_name} 没有保存文件", file=sys.stderr)
        return

    if len(selected_indices) < 4:
        print(f"[ERROR] 只选中了 {len(selected_indices)} 个点，少于 4 个，跳过该文件", file=sys.stderr)
        return

    selected_indices = selected_indices[:4]

    all_points = np.asarray(pcd.points)
    selected_points = all_points[selected_indices, :]

    mins = selected_points.min(axis=0)
    maxs = selected_points.max(axis=0)

    x_min = mins[0] - 0.2
    x_max = maxs[0] + 0.2
    y_min = mins[1] - 0.2
    y_max = maxs[1] + 0.2
    z_min = mins[2] - 0.2
    z_max = maxs[2] + 0.2

    base_name = os.path.splitext(target_pcd_name)[0]
    save_file = os.path.join(pcd_folder, f"{base_name}.txt")

    with open(save_file, 'w') as f:
        f.write("# 4 selected points (x y z)\n")
        for p in selected_points:
            f.write(f"{p[0]:.6f} {p[1]:.6f} {p[2]:.6f}\n")

        f.write("# range values in order:\n")
        f.write(f"x_min: {x_min:.1f}\n")
        f.write(f"x_max: {x_max:.1f}\n")
        f.write(f"y_min: {y_min:.1f}\n")
        f.write(f"y_max: {y_max:.1f}\n")
        f.write(f"z_min: {z_min:.1f}\n")
        f.write(f"z_max: {z_max:.1f}\n")

    print(f"[Save] 已保存选点与范围到: {save_file}")
    print("点云处理完成。")


# ===================== main =====================

if __name__ == "__main__":
    if len(sys.argv) > 1:
        bag_file = sys.argv[1]
    else:
        bag_file = os.path.join(os.getcwd(), "all_2025-11-17-18-22-27")
        print(f"未指定 bag 路径，默认使用: {bag_file}")

    if len(sys.argv) > 2:
        output_dir = sys.argv[2]
    else:
        output_dir = os.getcwd()
        print(f"未指定输出目录，使用当前目录: {output_dir}")

    if not os.path.exists(bag_file):
        print(f"[ERROR] bag 路径 '{bag_file}' 不存在", file=sys.stderr)
        sys.exit(1)

    if not os.path.isdir(output_dir):
        print(f"[ERROR] 输出目录 '{output_dir}' 不存在", file=sys.stderr)
        sys.exit(1)

    msg_type = detect_lidar_msg_type(bag_file)
    if msg_type is None:
        print("[ERROR] 未检测到支持的雷达消息类型，退出。", file=sys.stderr)
        sys.exit(1)

    if msg_type == "PointCloud2":
        pcd_path = convert_pointcloud2_bag_to_pcd(
            bag_file=bag_file,
            output_dir=output_dir,
            topic_name="/hesai/pandar",
            pcd_name="sensor_PointCloud2_inten_ascii.pcd"
        )
    else:
        pcd_path = convert_livox_custom_bag_to_pcd(
            bag_file=bag_file,
            output_dir=output_dir,
            topic_name="/livox/lidar",
            pcd_name="livox_CustomMsg_inten_ascii.pcd"
        )

    if pcd_path is None:
        print("[ERROR] PCD 生成失败，退出。", file=sys.stderr)
        sys.exit(1)

    select_and_save_points(
        pcd_folder=output_dir,
        target_pcd_name=os.path.basename(pcd_path)
    )
