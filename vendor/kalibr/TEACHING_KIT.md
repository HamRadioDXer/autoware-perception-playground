# Kalibr 标定教具 — 教师手册

## 推荐：C++ 审帧 UI（kalibr_teaching_cpp）

**人工选帧 → 导出精选 bag → 标定**，避免 30Hz 重复位姿全量检测。

完整操作手册见：`CPP_CAMERA_INTRINSICS_REVIEW_UI_MANUAL.md`

```bash
source /opt/ros/humble/setup.bash
source install/setup.bash
./scripts/start_kalibr_teaching_cpp.sh
# 或: ros2 run kalibr_teaching_cpp kalibr_teaching_ui_cpp
```

### C++ 审帧流程

1. 选择 bag 目录 → **读取 topic**（自动加载帧索引）
2. **上一帧 / 下一帧 / 播放** 审阅（默认仅步进时检测，不扫全 bag）
3. **检测本帧** → **✓ 接受 (A)** 将有效帧加入列表；**Space** 跳过
4. 查看 **位姿指导** 面板（16 类位姿绿/灰 + 下一步建议）
5. **导出精选 bag** → 生成 `rosbag2_curated/` 与 `selected_frames.json`
6. **标定 Calibrate** Tab → 运行 `kalibr_calibrate_cameras`（使用精选 bag）

快捷键：`A` 接受，`Space` 跳过，`←/→` 切帧。

构建：

```bash
colcon build --packages-select kalibr_teaching_cpp
```

---

## Python 教具（legacy）

```bash
./scripts/start_kalibr_teaching.sh
# 或: kalibr_teaching_ui
```

## 依赖

- ROS2 Humble、`colcon build` 后的 Kalibr 工作区
- Qt5、OpenCV、`rosbag2_cpp`
- Python 教具额外：`pip3 install -r requirements-teaching.txt`

## 示例标定板

`calib_config/aprilgrid.yaml` 或 `teaching_assets/aprilgrid_7x7.yaml`

## 常见问题

- **采集多、使用少**：用 C++ UI 人工精选 30–80 帧；标定设 `mi-tol=-1`
- **位姿单一**：看位姿指导面板，补全倾斜与四角距离
- **Qt 崩溃**：使用 C++ UI；标定子进程已 `--dont-show-report`
