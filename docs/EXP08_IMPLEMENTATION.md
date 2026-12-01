# EXP08 多传感器融合感知：部署、运行与接入

本版本实现 X86 离线连续帧推理及完整教学流程。后台处理一帧后立即发布该帧的图像、点云、框和轨迹，浏览器不用等待整个片段结束。播放已有结果不会重新运行模型。

## 当前部署

- Web：`http://127.0.0.1:5173`；学生实验入口 `/experiments/exp08/sessions/:sessionId`。
- 已验收演示记录：实验 #9，学生 student01。提交、教师复核和历史报告可查看。
- 已建立关联补做 #10，保留 #9；可用于继续体验参数和逐帧运行。
- 账号沿用平台。开发演示学生 `student01 / Student01!`，教师 `teacher01 / Teacher01!`。
- 无需启动 Docker。后台和任务消费者使用平台 `.venv`；YOLO 使用已有独立环境；CenterPoint 与跟踪使用 ROS 2 / TensorRT 原生程序。

已准备好的本机环境启动：

```bash
cd /home/wk/nvidia-orinx-aw-0.47-src/src/autonomous_teaching_platform
ATP_START_ROS=false bash scripts/start_platform.sh
```

`ATP_START_ROS=false` 仅关闭 EXP01 车辆监测服务的额外启动；EXP08 任务仍会在自己的 ROS domain 88 内启动原生算法。默认一个感知任务消费者，EXP03/06/07/08 共享重任务队列。任务内部使用公共 native resource 文件锁。

## 首次准备与可复现部署

前置环境为 Ubuntu 22.04 / ROS 2 Humble、现有 Autoware 工作空间及已部署的 EXP06 CenterPoint。平台 Python/Web 依赖安装沿用主 README。

1. 在平台根目录执行 `.venv/bin/python scripts/prepare_exp08_kitti.py`。从官方归档使用 HTTP Range 提取指定片段，验证 ETag、CRC 和逐文件 SHA256；2 GiB 上限，支持断点检查。已有正确文件不重复下载。
2. 源码副本已随仓库提供。仅在首次从原工作空间提取、且教学副本不存在时运行 `python3 scripts/prepare_exp08_native.py`。不会覆盖现有副本，不修改上游。精确关联追踪补丁位于 `fusion_ws/patches/`。
3. 执行 `bash scripts/build_exp08_native.sh`。构建独立的 `teaching_multi_object_tracker`、`teaching_fusion_adapter`。
4. 运行 `.venv/bin/python scripts/run_exp08_reference.py --publish`。这会新建独立参考目录，执行真实 200 帧模型推理，检验输出及反例后发布课程。可以先用 `--prepare-only --output <新目录>` 核对输入。不能用空输出或人工填写的参考指标发布。
5. 执行 `bash scripts/start_platform.sh`。日志和 PID 在 `/tmp/autonomous-teaching-platform/`。

已有当前参考位于 `data/perception/jobs/exp08-reference-v1/`，发布材料在 `data/perception/fusion/preset/release.json`。启动平台不自动重复参考运行。

没有新增同构数据库表；复用 PerceptionDataset / PerceptionJob / PerceptionRun、Evidence、Submission、Report。已有平台数据库无需额外 EXP08 迁移。迁移已有部署仍使用 `cd backend && ../.venv/bin/alembic upgrade head`，先按平台现有流程备份数据库。

## 固定依赖与源身份

- Ultralytics 8.4.146，PyTorch 2.7.1+cu126，YOLO26n。
- YOLO 解释器：`/home/wk/wk/yolo26/.venv-ultralytics/bin/python`，可通过 `APP_VISION_PYTHON` 指定已验证的同版本环境。
- YOLO26n SHA256：`9b09cc8bf347f0fc8a5f7657480587f25db09b34bf33b0652110fb03a8ad4fef`。
- CenterPoint Tiny 两个 ONNX 继续使用 `/home/wk/autoware_data/lidar_centerpoint`。逐文件哈希、TensorRT、FP16、GPU、引擎身份保存在每次运行的 `identity.json`。该权重输入为 XYZ + time_lag，强度不是其训练输入，零历史帧配置与 EXP06 保持一致。
- Autoware 源版本 `6e477c645efec33f7909095eea684474e97f5e3d`。`fusion_ws/sources.json` 保存原文件哈希和适配说明；原始 fusion / prediction 源码保存在 `fusion_ws/upstream/`，保留 Apache-2.0 许可证。
- 跟踪复用完整原生关联与状态估计，额外输出真正的 tracker UUID → measurement index，页面没有按屏幕距离猜测关联。最大丢失保留时长参数化；原生概率、协方差等提前删除条件仍有效。
- 融合适配保留 ROI 投影确认、高置信直通等逻辑，显式保留相机视场外目标；三维位置和尺寸来自点云检测。预测提取直线恒速度路径计算，不读取未来标注。

模型、源码、二进制、输入和参数指纹均保存。正式规则在领取时冻结；算法或模型改变后，发布新课程版本并重新领取，旧报告保持原样。

## 数据与坐标

课程共 354 组真实图像和 Velodyne 点云，约 921.6 MiB：练习为 KITTI Tracking 训练序列 0000 的 0–153 帧，验收为序列 0002 的 0–199 帧。相机标定、GPS/IMU OXTS 位姿、跟踪标签与逐文件哈希同包保存。

相对时间为帧编号 × 0.1 秒，**不是现场测得的传输延迟**。KITTI 框底部中心转换为几何中心；标定经 rectification、Velodyne→camera 投影。跟踪在世界坐标中运行，并提供同一时刻的自车位姿；显示时变回当前点云坐标。无未来标注输入推理链。

数据说明见 [KITTI Tracking 官方页面](https://www.cvlibs.net/datasets/kitti/eval_tracking.php)。授权为 [KITTI 官方声明的 CC BY-NC-SA 3.0](https://www.cvlibs.net/datasets/kitti/)；准备清单记录来源和授权说明，使用遵守该授权范围。本项目报告为课堂子集评估，不是 KITTI 官方排行榜成绩。

## 连续推理与浏览器传输

`FrameSource → YOLO → CenterPoint → 融合 → 原生跟踪 → 恒速度预测 → 原子帧落盘 → WebSocket → 双视图`。

YOLO 和 CenterPoint 各加载一次，逐帧按顺序执行。检测可按完整输入、参数、模型、算法指纹复用校验后的缓存；每次连续运行重新初始化跟踪状态。模型缓存命中和本帧实际推理在页面分别标注。

每帧提交 JSON、JPEG、显示点云完成后才更新 `live.json`。WebSocket `/ws/sessions/{sid}/fusion/jobs/{jid}` 经过账号、会话归属和令牌有效期核验，以同一个 `E08F` 二进制包发送三份材料。浏览器解码图片完成后一次性切换图像、点云、框和帧信息。

每个连接只允许一个未确认帧；客户端 ACK 后再发送最新完整帧。慢客户端可以跳过显示帧，**后台计算不跳帧**。断线重连恢复最新完整帧，已有完整帧可逐帧回放；拖时间轴不会重置或乱序喂入跟踪器。运行中的帧仅用于观察，成功完成全链路和材料校验后才生成可评分运行。

## 接口与故障恢复

所有接口位于 `/api/v1/sessions/{sid}/fusion`：

- 概览、`POST /preset`、`PUT /parameters`。
- `POST /runs`：受控 `FUSION_RUN` / `FUSION_ASSESS`、节点及单帧/片段。
- `GET /jobs/{jid}/log`：最后 64 KiB 任务日志，保留归属校验。
- `GET /jobs/{jid}/frames`、`GET /jobs/{jid}/frames/{fid}`：同步资源。
- `POST /jobs/{jid}/cancel`、`PUT /comparison`。
- `GET /runs/{rid}/download`：参数、模型身份、逐帧检测/关联/轨迹/耗时 JSON，不暴露服务器资源路径。
- `POST /retry`：已提交实验的关联补做，重复调用复用未完成的补做记录。

写接口检查归属、会话状态和 revision；学生不提供路径、命令、任意话题或自报指标。提交前复验参数、材料与全部关联运行哈希。提交幂等、只读，质量不合格但流程完整可留档。

取消终态 `CANCELLED`，全任务超时 `TIMED_OUT`，进程异常/显存不足/磁盘不足 `FAILED`，进程重启遗留任务 `INTERRUPTED`。页面保留错误原因，修复后重新运行；不会将半成品改成成功。默认任务上限 1800 秒，`APP_PERCEPTION_JOB_TIMEOUT_SEC` 可配置。停止浏览器不取消后台任务。

## 局域网与 ROS 2 在线边界

Vite 开发入口及部署 Nginx 同源代理 `/api`、`/ws`；学生浏览器不访问其自身的 `127.0.0.1:8000`。生产部署需保留 WebSocket Upgrade 转发，参考 `deploy/nginx/teaching-platform.conf`。

`fusion_source.py` 提供统一 `FrameSource` / `SensorFrame` 接口，当前实现 `KittiFrameSource`。**ROS2 在线源尚未启用**，请求会返回明确错误，概览 `ros2_online=false`。后续在线适配需提供白名单相机/点云、时间同步、CameraInfo/外参、同刻自车位姿、断流状态和有界缓冲，然后复用后续算法、同步帧与显示链路。保留接口不等于已完成实车接入。本次没有验证 GMSL、真实相机/雷达、Jetson Orin 或六路同时推理。
