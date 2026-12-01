# EXP02 传感器参数配置实验

本版提供可运行的 x86 ROS2 仿真教学闭环：基线观测、参数草稿、应用与读回、独立输出观测、恢复、自动验收、答题提交、教师复核和 HTML/PDF 报告。相机、LiDAR、IMU、GNSS 四项均为必修，CAN 不提供写入。

AGX Orin / 森云 390C-5200 的实际部署驱动尚未确认。仓库内相机、C16、组合导航是候选适配来源，不能等同于教学车当前安装版本。实机写入保持关闭；不会把仿真成绩标成实机通过。六路硬件编码 / WebRTC 低延迟预览另行实施，本页的代表帧不代表六路实时视频性能。

## 学生操作

1. 使用平台账号登录，课程目录进入“实验 2 · 传感器参数配置”。路由为 `/experiments/exp02/sessions/:sessionId`，不用第二次登录。
2. 选择仿真模式。模式随实验记录冻结，仿真与实机不能混合计分。
3. 相机、雷达、组合导航分别执行“采集基线”，等待任务完成。
4. 保存参数草稿，点击应用并观测。修改草稿不会立即改动驱动；相同参数重复应用不算有效调参。
5. 查看参数读回、实际消息频率、间隔、有效样本和代表数据。IMU 与 GNSS 共用导航驱动，必须整体配置、整体恢复，按两路输出分别评分。
6. 每组操作后恢复基线并等待验证，再进行正式验收。完成 5 道客观题及综合分析后提交。
7. 教师按 EXP02 筛选，查看冻结工作台和报告，填写复核意见。调整成绩必须有理由，原自动分和历史报告保留。

默认参数：相机 ROS 输出 15 → 30 Hz；雷达距离范围 0.15–200 → 1–50 m；IMU 输出 100 → 50 Hz；GNSS 输出 10 → 5 Hz。输出频率变化不等于硬件采样频率变化，GNSS 收到消息也不等于有效定位或 RTK 固定解。

## 运行与评分

流程为浏览器 → 受控 API → 持久任务 → ROS2 独立发布/观测进程 → 后台证据和评分。运行参数只允许课程枚举和范围，学生请求不能传服务器路径、ROS 话题或命令。

每次仿真操作重建隔离源节点，另一个 ROS 节点读取本次实例参数并订阅源数据和输出数据。结果保存操作实例标识、来源匹配、时间序列、参数读回、运行代码哈希和产物哈希。这是重建实例的仿真操作，不冒充同一真实设备连续运行。仿真默认 ROS domain 86，仅本机发现，不改变 EXP01 的设备在线状态。

课程规则在领取时冻结于证据，源配置为 `configs/exp02.yaml`，包内备用规则为 `backend/app/rules/exp02.yaml`。默认预热 2 秒，观测 10 秒，样本不足最多 30 秒；频率容差 ±10%，至少 10 个独立样本，有效比例至少 95%，最大间隔不超过 3 个目标周期。高负载造成观测超限时保留真实失败，不能改填目标频率或放宽历史规则。

100 分构成为基线 10、配置生效 40、实际输出 30、恢复 10、客观题 10。通过需要总分至少 80、四项输出约束通过、基线恢复与材料核验完整。运行成功和质量通过分别保存；质量不合格但完整执行、恢复的记录可以留档，技术异常或恢复不完整不能提交。

报告从提交快照生成，包括原始/请求/读回/恢复参数、实际频率曲线、有效/重复样本、最大间隔、雷达距离结果、操作和证据编号、扣分原因与教师意见。雷达代表帧点数和窗口累计排除点数分别标明，避免不同统计口径混用。

## 启动与迁移

后端使用项目 `.venv`，ROS 运行使用 `/usr/bin/python3` 和 ROS2 Humble。系统 Python 需有 `rclpy`、`sensor_msgs`、`cv2`、`numpy`、`yaml`；报告环境需 WeasyPrint 与中文字体。

```bash
cd /home/wk/nvidia-orinx-aw-0.47-src/src/autonomous_teaching_platform
bash scripts/start_platform.sh
```

总启动脚本默认启用 `sensor-config-worker`。独立启动可以执行 `bash scripts/start_sensor_config_worker.sh`。环境变量：`ATP_START_SENSOR_CONFIG=true`、`APP_SENSOR_CONFIG_PYTHON=/usr/bin/python3`、`APP_SENSOR_CONFIG_JOB_TIMEOUT_SEC=120`。日志位于 `/tmp/autonomous-teaching-platform/sensor-config-worker.log`，工作进程心跳位于 `data/sensor_config/worker.json`。生产服务模板为 `deploy/systemd/teaching-sensor-config-worker.service`，与 API 使用相同数据库及数据根目录。

迁移 `0008_sensor_config.py` 在 `0007` 之后新增工作区、操作和设备预约表，不改写既有成绩。生产升级前备份数据库，暂停写入服务后执行：

```bash
PYTHONPATH=backend .venv/bin/python -m alembic -c backend/alembic.ini upgrade head
```

开发模式 `create_all` 可能已经创建新表。此时不要盲目重复运行建表迁移或直接 stamp；先核对 `alembic_version`、现有表结构与对应迁移，再由部署管理员处理迁移基线。已验证从空 SQLite 数据库升级至 `0008`。

## 任务、独占与恢复

单个配置 worker 串行执行重任务。任务明确记录排队、运行、成功、失败、取消、超时和重启中断。浏览器关闭不终止后台观测；闲置 5 分钟后，仍持有配置预约的记录自动安排基线恢复。无法确认恢复时保留 `RECOVERY_REQUIRED`，不因为租约到期把设备交给下一个学生。

相机、雷达、导航按车辆资源组预约。EXP01 采集预约全部三组，EXP04 预约相机，EXP05 预约相机和雷达；与配置实验互斥。仿真使用独立会话资源，不占真实采集。重启会核对 PID 启动身份，清理原观测进程及独立模拟源，禁止旧进程结果进入新任务。

## 复验

```bash
# 后端，追加系统 OpenCV 路径而不覆盖虚拟环境依赖优先级
PYTHONPATH=backend PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/python -c \
  'import sys; sys.path.append("/usr/lib/python3/dist-packages"); import pytest; raise SystemExit(pytest.main(["backend/tests", "-ra"]))'

# 独立数据库：九次真实 ROS2 任务至学生提交和教师复核，输出目录必须是新目录
PYTHONPATH=backend .venv/bin/python scripts/verify_exp02_ros.py --output /tmp/exp02-new-verification

cd frontend
npm test -- --run
npm run build
```

运行边界及底层测试见 [ROS 运行验收记录](EXP02_RUNTIME_ACCEPTANCE_2026-10-16.md)，整条教学流程与界面验证见 [教学验收记录](EXP02_ACCEPTANCE_2026-10-16.md)。

## 实机接入还需提供和核验

目标 Orin 实际使用的驱动目录、构建版本、启动命令和配置文件；相机设备映射与当前输出接口；雷达型号及坐标/距离单位；组合导航串口 profile 与定位状态协议。完成部署监督、独占、受控重启、实际输出与恢复验收后才能开放实机操作，单改课程开关不能完成适配。
