# 自动驾驶实验教学与考核平台

当前已实现 EXP01“传感器安装启动试验”、EXP03“点云处理实验室”、EXP04“单目相机标定试验”、EXP05“激光雷达与相机标定试验”及 EXP06“激光雷达点云感知试验”（离线教学版）。平台把学生操作、ROS 2
数据、证据、评分、冻结提交、报告和教师复核组成一条可追溯链路。

EXP02“传感器参数配置实验”已提供相机、LiDAR、IMU、GNSS 的 ROS2 仿真操作与自动验收，支持参数读回、输出对比、基线恢复及教师报告；AGX Orin 实机适配仍待核验。见 [EXP02 使用与部署](docs/EXP02_IMPLEMENTATION.md) 和 [EXP02 验收记录](docs/EXP02_ACCEPTANCE_2026-10-16.md)。

EXP03 提供六项必修与两项拓展，采用真实 T4 点云实操、带真值标准样本验收、A/B 对比与独立成绩报告。
使用平台一次登录，支持 SQLite3/MCAP 导入与宽屏同步双视图。见 [EXP03 使用与部署](docs/EXP03_IMPLEMENTATION.md) 和 [EXP03 离线验收记录](docs/EXP03_ACCEPTANCE_2026-10-02.md)。

EXP04 提供 Web 与 Kalibr Studio C++ 双入口，共用数据、选帧草稿、后台标定、独立验证与成绩。
Web 可完成配置、Bag 导入或 ROS 采集、审帧、结果分析和提交；两端通过编辑权移交接续，离线标定不依赖全车设备在线。
启动及操作见 [EXP04 使用与部署说明](docs/EXP04_IMPLEMENTATION.md)，
双端部署见 [Web / Qt 接续说明](docs/EXP04_WEB_WORKBENCH.md)，
真实数据和实车采集的验证边界见 [EXP04 双端验收记录](docs/EXP04_WEB_ACCEPTANCE_2026-10-02.md)。

EXP05 保留 FAST-Calib2 原生工作台，通过 Web 一次登录进入教学模式，完成两场景准备、后台求解、
独立验证、评分、提交与教师复核。当前课程使用两组离线 Bag 验收，运行实验时不要求相机或 LiDAR 在线；
实车采集代码保留，待接入设备后通过新的课程规则版本启用。软件链路和旧真实数据复算已验证，第二真实场景仍待补充。
见 [EXP05 使用与部署](docs/EXP05_IMPLEMENTATION.md) 和 [EXP05 验收记录](docs/EXP05_ACCEPTANCE_2026-09-26.md)。

EXP06 新增平台内的点云 Web 工作台，共用登录，支持 Autoware 传统聚类与预训练 CenterPoint Tiny、同步双视图、参数对比、独立保留集评分和教师只读回放。
本版按离线实验交付；自带 Bag 无人工真值时仅作练习，正式课程需有公开人工标注与实测基准。
见 [EXP06 使用与部署](docs/EXP06_IMPLEMENTATION.md) 和 [EXP06 验收记录](docs/EXP06_ACCEPTANCE_2026-09-26.md)。

页面没有默认在线状态：没有收到设备 Agent 的真实消息时，状态始终为 `UNKNOWN`。

## 目录

- `frontend/`：Vue 3 学生端和教师端
- `backend/`：FastAPI、SQLAlchemy、证据/评分/提交/报告
- `ros2_ws/src/`：ROS 2 接口、C++ 传感器 Agent、Bag Manager、预览网关
- `configs/`：车辆、Topic、实验流程和评分的唯一配置源
- `tests/acceptance/`：端到端接口验收
- `scripts/`：启动、停止、配置预检和演示数据管理

当前车上的真实启动链与方案示例并不完全一致。本仓库默认映射已按盘点结果设置为：

- 相机：`/camera0/image_raw` … `/camera5/image_raw`（当前 bringup 尚未启用）
- LiDAR：`/sensing/lidar/top/concatenated/pointcloud`
- IMU：`/sensing/imu/imu_data`
- GNSS：`/rtk_nav_fix_data`（当前 bringup 尚未启用）
- CAN：`/from_can_bus`，接口 `can0`，只读

上车前必须运行 Topic 预检并按实际输出修改 `configs/topics.yaml`。

## EXP08 连续融合感知实验

已加入 YOLO26n + CenterPoint Tiny、Autoware 融合/跟踪与恒速度预测。KITTI 354 组离线图像/点云逐帧运行、边推理边显示，接入 A/B 对比、自动评分、提交及教师报告。ROS2 在线源保留接口，尚未启用。

- [EXP08 使用说明](docs/EXP08_GUIDE.md)
- [部署、源码与接口说明](docs/EXP08_IMPLEMENTATION.md)
- [2026-10-23 离线验收记录](docs/EXP08_ACCEPTANCE_2026-10-23.md)

## 快速启动（本机 SQLite）

前提：Ubuntu 22.04、ROS 2 Humble、Python 3.10+、Node 20+。首次安装依赖：

```bash
cd /home/wk/nvidia-orinx-aw-0.47-src/src/autonomous_teaching_platform
python3 -m venv .venv
. .venv/bin/activate
pip install -e 'backend[dev,pdf]'
npm --prefix frontend install
```

构建 ROS 2 包：

```bash
source /opt/ros/humble/setup.bash
colcon --log-base ros2_ws/log build \
  --base-paths ros2_ws/src \
  --build-base ros2_ws/build \
  --install-base ros2_ws/install \
  --symlink-install
```

配置环境并启动：

```bash
cp .env.example .env
./scripts/check_ros_topics.sh
./scripts/start_platform.sh
```

访问：

- 前端：<http://localhost:5173>
- API 文档：<http://localhost:8000/api/docs>
- 健康检查：<http://localhost:8000/health>

初始账号不会在生产模式自动创建。开发时设置 `APP_DEMO_BOOTSTRAP=true`，首次启动才会创建
README 下方“开发账号”所述账号；部署前必须关闭该选项并修改密钥。

## 开发账号（仅显式演示模式）

| 角色   | 用户名      | 初始密码     |
| ------ | ----------- | ------------ |
| 学生   | `student01` | `Student01!` |
| 教师   | `teacher01` | `Teacher01!` |
| 管理员 | `admin`     | `Admin01!`   |

## 领导/验收展示模式

开发环境默认显示“进入验收展示”入口；验收构建可显式设置：

```bash
VITE_ENABLE_SHOWCASE=true npm --prefix frontend run build
```

入口 `/showcase/experiments/exp01` 使用本地示例状态、合成相机画面和带水印示例报告，
可在顶部切换学生与教师展示。该模式不创建 JWT、不连接 WebSocket、不调用业务 API，
也不会生成真实 Evidence、成绩或审计日志。生产构建默认关闭，除非显式启用上述变量。

## 采集与提交约束

- 学生只能选择配置允许的时长，不能传任意 ROS Topic。
- 数据集名必须匹配 `configs/exp01.yaml` 的白名单正则，路径由服务端生成。
- Bag Manager 只录配置中的固定 Topic，输出 MCAP。
- 录制结束必须通过可读性、Topic、消息数、时长和抽样内容校验后才能成为有效证据。
- 提交会再次做 preflight，冻结快照并计算 SHA-256；同一 Session 重复提交返回同一结果。
- 实验 1 的 CAN 路径只有接收和状态统计，不提供发送接口。

## 测试

```bash
. .venv/bin/activate
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 pytest -q backend/tests tests/acceptance \
  --ignore=backend/tests/test_calibration_runtime.py
npm --prefix frontend run typecheck
npm --prefix frontend test -- --run
npm --prefix frontend run test:visual
npm --prefix frontend run build

source /opt/ros/humble/setup.bash
colcon --log-base ros2_ws/log test \
  --base-paths ros2_ws/src \
  --build-base ros2_ws/build \
  --install-base ros2_ws/install \
  --test-result-base ros2_ws/build
colcon test-result --test-result-base ros2_ws/build --verbose
```

本轮软件验证结果见 [docs/VERIFICATION.md](docs/VERIFICATION.md)，实车/半自动验收见
[docs/ACCEPTANCE.md](docs/ACCEPTANCE.md)。

EXP04 的数值与 ROS runtime 测试需另用已加载 ROS/Kalibr 的系统 Python，完整命令见
[EXP04 使用与部署说明](docs/EXP04_IMPLEMENTATION.md#复验命令)。

## 部署

`docker-compose.yml` 部署 PostgreSQL、后端、前端/Nginx。ROS 2 Agent 与 Bag Manager 默认在
车端宿主机由 systemd 管理，以便访问 DDS、相机、CAN 与实时设备；不要把 `/dev` 整体映射给
Web 容器。样例单元位于 `deploy/systemd/`。

生产样例统一安装在 `/opt/autonomous_teaching_platform`。该绝对路径会同时映射进
Backend 容器并传给宿主机 Bag Manager，以便两侧对同一个 MCAP 目录做边界校验。
部署前以 UID/GID `10001` 创建 `teaching` 用户/组（与 Backend 容器一致），并确保
`data/` 和 `/tmp/teaching_*` 只对该运行用户/组可写；
`deploy/tmpfiles/` 给出了运行目录权限样例。
把该用户加入目标车实际需要的 `dialout`/`video` 组；Sensor Agent 的 systemd 样例只授予
SocketCAN 接收所需的 `CAP_NET_RAW`，不授予网络管理或 CAN 写控制接口。

生产前至少要：

1. 替换 `APP_JWT_SECRET`，关闭 demo bootstrap；
2. 首次启动时临时设置 `APP_BOOTSTRAP_ADMIN_USERNAME/PASSWORD`，确认管理员创建后立即清空；
3. 校准 Topic、阈值、接口名和 GNSS 模式；
4. 配置 HTTPS、反向代理及受控报告下载；
5. 使用 PostgreSQL 账号权限和只追加存储强化 Audit/Evidence；
6. 运行全部自动测试与 15 项实车验收。


### Jetson 四路实时预览（EXP01）

实验一支持独立 Hub 副本提供的四路 720p/30 FPS WebRTC 预览。原 Hub、ROS2 通信评分、同步验收和 Bag 流程保持各自边界；X86 默认继续使用 ROS JPEG 方式。
部署、启动、权限、故障恢复和回退见 [四路预览说明](docs/EXP01_NATIVE_CAMERA_PREVIEW.md)。
