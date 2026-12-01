# FAST-Calib2 商用标定教具工具

安装包制作及新机安装方法见 [PACKAGING.md](PACKAGING.md)。

FAST-Calib2 是一个面向 LiDAR-Camera 外参教学、演示和小批量交付的标定工具。项目保留 FAST-Calib2 反光圆环标定板算法能力，并在现有 ROS2/C++ 标定核心外增加 PyQt5 GUI、数据预检、质量判定、多场景管理和报告导出能力。

本仓库当前目标不是替代完整产线系统，而是形成可交付的标定教具闭环：学员导入数据、检查输入、运行单场景或三场景标定、查看通过/警告/失败结论，并导出 `report.yaml` 和 `report.html`。

## 1. 适用范围

- 传感器：Livox CustomMsg、通用 `sensor_msgs/msg/PointCloud2`，以及带 `ring` 字段的机械式多线雷达。
- 相机：针孔模型，支持直接 FAST-Calib2 参数和 ROS `camera_info` YAML 导入。
- 标定板：FAST-Calib2 四反光圆环 + 四视觉标记标定板。
- 系统：Ubuntu + ROS2 Humble，PCL、OpenCV、PyQt5、Open3D。

> 授权提示：当前 `package.xml` 声明 GPLv2。商业封装、闭源分发或随设备交付前，必须单独完成 GPLv2 合规评估和第三方依赖授权检查。

## 2. 快速启动

安装 ROS2 和 C++ 依赖后，在工作空间中构建：

```bash
colcon build --packages-select fast_calib
source install/setup.bash
```

安装 GUI 依赖：

```bash
pip install -r scripts/requirements_gui.txt
```

启动商用教学 GUI：

```bash
source /opt/ros/humble/setup.bash
./run_gui.sh
```

也可以直接启动：

```bash
python3 scripts/fast_calib_gui.py config/qr_params.yaml
```

## 3. GUI 操作流程

GUI 默认采用深色仪器风格的单屏工作台：左侧按需展开参数，右侧上方检查图像、投影与坐标关系，下方查看结果概览，底部按需展开日志。此版本不区分教学/专家模式；标定板参数仍在「设置」菜单中，适合日常工程操作和现场讲解。

1. 数据导入：在「数据与输出」选择 rosbag2、对应图像和输出目录，支持拖入路径。
2. 设备与内参：展开「设备与相机」，选择预设并导入 ROS `camera_info` 或 FAST-Calib2 YAML。
3. ROI 与话题：在 LiDAR 区域点击「识别」查询实际话题，配置自动或手动 ROI。
4. 数据预检：点击「数据检查」，根据就地提示处理问题；点击问题可展开对应参数区域。
5. 运行标定：点击「单场景标定」或「多场景标定」，自动预检通过后才启动。运行时显示阶段和耗时，可停止。
6. 结果验收：在「概览」查看质量、RMSE、几何误差和 Camera-FLU 位姿，再检查投影并导出报告。修改参数后，旧结果会标为「对应上次配置」。

需要人工检查或微调外参时，点击顶部「手动调节」（或「工具 → 手动调节」）。XYZ 与 RPY 各用一个增量旋钮，三选一使能轴以深色底、白字显示；XYZ 步长可选 0.001 / 0.01 / 0.1 m，RPY 步长可选 0.01 / 0.1 / 1°。数值框支持精确输入。首次读取数据后复用点云、图像及去畸变缓存，后台刷新并保留缩放；人工预览不会覆盖自动标定结果或冒充质量通过。

新版界面、启动方式和验证记录见 [UI 改版说明](docs/UI改版说明.md)。可在「设置 → 界面主题」切回旧粉色主题，在「设置 → 恢复默认布局」恢复分栏比例。

## 4. 单场景标定

单场景需要一组静态采集数据：

- 一个 rosbag2 目录或 `.db3/.mcap` 文件，包含 LiDAR 点云。
- 一张与该场景对应的图像。
- 正确的相机内参和标定板尺寸参数。

GUI 运行成功后会输出：

- `single_calib_result.txt`：FAST-LIVO2 格式外参。
- `colored_cloud.pcd`：转换到相机坐标系后的彩色点云。
- `qr_detect.png`：视觉标记检测图。
- `calibration_report/report.yaml`：机器可读报告。
- `calibration_report/report.html`：教学和客户交付报告。

## 5. 三场景联合标定

三场景流程用于提升外参稳定性。推荐采集：

- Scene 1：标定板正对传感器。
- Scene 2：标定板向左或右侧偏转。
- Scene 3：标定板在另一侧或不同距离位置。

操作方式：

1. 对每个场景运行一次「单场景标定」。
2. 单场景成功后，在“三场景管理”区域点击对应 Scene 的“保存当前”。
3. 确认三个 Scene 都处于锁定状态。
4. 点击「多场景标定」。

GUI 会用锁定 Scene 重写当前输出目录的 `circle_center_record.txt`，避免读取旧历史记录。

## 6. 质量判定

质量阈值在 `config/commercial_profiles.yaml` 中维护。默认规则：

- 外参 RMSE 小于 `rmse_pass_m` 判定通过。
- 外参 RMSE 介于通过阈值和警告阈值之间判定警告。
- QR / LiDAR 几何 RMSE 或最大误差超过警告阈值时判定警告或失败。
- 未解析到 RMSE 时判定警告，要求人工检查 overlay 和日志。

报告会记录：

- 输入 bag、image、LiDAR topic、输出目录。
- 相机内参、标定板参数和设备配置。
- 外参矩阵、平移、四元数。
- RMSE、几何误差、阈值和结论。
- 点云投影图、检测图和日志摘要。

## 7. ROS2 命令行运行

GUI 是推荐入口；保留命令行用于研发诊断。

单场景：

```bash
ros2 launch fast_calib calib.launch.py
```

三场景：

```bash
ros2 launch fast_calib multi_calib.launch.py
```

LiDAR 中心点测试工具：

```bash
ros2 run fast_calib lidar_center_test --ros-args --params-file config/qr_params.yaml
```

## 8. 样例数据包规范

商用教学包建议按以下结构交付，数据本身不要提交到源码仓库：

```text
calib_data/
  single_scene/
    mid.bag/
    mid.bmp
    camera.yaml
  multi_scene/
    scene_1.bag/
    scene_1.bmp
    scene_2.bag/
    scene_2.bmp
    scene_3.bag/
    scene_3.bmp
  negative_cases/
    wrong_topic/
    wrong_intrinsics/
    bad_roi/
```

## 9. 常见问题

- `ros2 not found`：先执行 `source /opt/ros/humble/setup.bash`。
- `fast_calib package is not available`：执行 `colcon build --packages-select fast_calib && source install/setup.bash`。
- `rosbag2_py 不可用`：确认当前终端已 source ROS2 和工作空间。
- `未找到 /livox/lidar`：点击 Topic 旁的「识别」，或手动选择 bag 中存在的点云 topic。
- 图像检测失败：检查相机内参、标定板是否完整入画、图像与 bag 是否同一场景。
- LiDAR 圆环检测失败：检查 ROI、反光圆环朝向、距离、强度字段和标定板尺寸。

## 10. 交付边界

- `build/`、`install/`、`log/`、`output/` 是运行产物，不作为源码交付内容。
- `calib_data/` 只保留目录占位；真实样例数据由教学包或客户数据包提供。
- 核心 C++ 标定算法保持兼容，产品化能力主要在 GUI、报告、配置和文档层实现。
