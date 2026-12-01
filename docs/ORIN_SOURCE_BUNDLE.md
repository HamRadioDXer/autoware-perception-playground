# Orin 原生源码包

学生与教学班管理更新于 `2026.10-orin-v1-rc5`：增加数据库迁移 `0009`、独立 `roster-worker`、Excel/CSV 名单导入、首次改密及教学班归属。已有管理员密码和历史实验保持不变。升级前先备份数据库，更新后重新安装后端依赖、构建前端，再执行 `./manage.sh start`；模型包和课程数据包无需重复更换。管理员流程见 [学生导入说明](STUDENT_IMPORT.md)，500 人导入和 30 人并发实测见 [验收记录](STUDENT_IMPORT_ACCEPTANCE_20261026.md)。

本包覆盖 EXP01–EXP08 已实现的功能，目标配置为 AGX Orin、Ubuntu 22.04、Jetson Linux 36.4.4、CUDA 12.6、TensorRT 10.3、ROS2 Humble。各实验的实际验收状态另见验收记录。源码编译、离线运行和真实传感器验收是三种不同状态。

## 目录和来源

`vendor_ros_ws` 包含启用算法的 Autoware 传递依赖；`perception_ws`、`fusion_ws`、`ros2_ws` 包含教学适配与节点。`vendor` 包含 Kalibr、FAST-Calib、UFLD、PyTorch、torchvision 和 Ultralytics 源码。`bundle.json` 保存上游来源、提交和本地修改，`SOURCE-MANIFEST.json` 保存发布文件的校验值。保留各项目原许可证。

Livox 仅构建离线 Bag 解析所需的原始消息类型，不提供硬件驱动。Agnocast 后端默认关闭。构建程序清理外部 ROS／CMake／Python 搜索路径，不加载教学车已有 Autoware 的 install 目录。

模型包与课程数据包独立发布，不包含学生账号、提交、历史成绩和 X86 引擎。安装时先校验全部材料，再重定位课程清单的路径；已存在且内容不同的文件不会被覆盖。新安装默认使用独立 SQLite 数据库。

## 安装和构建

解压源码包到目标目录，以下命令均在该目录执行。首次安装允许联网，系统保持原有 JetPack 和驱动版本。

```bash
./manage.sh doctor
./manage.sh deps
# 检查 var/deployment/apt-plan.log，然后在有 sudo 权限的终端补装依赖：
bash var/deployment/install-system-deps.sh
./manage.sh init --host 192.168.3.196
./manage.sh install-assets /path/to/teaching-models-2026.10-orin-v1.tar.gz \
  /path/to/teaching-course-data-2026.10-orin-v1.tar.gz
./manage.sh build --jobs 2
```

`init` 生成只允许安装用户读取的 `.env`，其中保存新管理员口令和 JWT 密钥。重复执行不会覆盖配置。只有独立验收安装才使用 `init --demo`；不要将演示账号用于正式课堂。修改安装前缀后应重新生成环境并编译，不能移动 Python 虚拟环境或 ROS install 目录后继续使用。

构建可按 `--component` 运行：`backend`、`frontend`、`vendor`、`ros`、`perception`、`fusion`、`kalibr`、`fast-calib`、`ufld`、`vision`。`vendor` 必须先于感知、融合和 FAST-Calib；其他依赖顺序由完整构建命令安排。重复构建会利用编译缓存。日志与阶段终态位于 `var/deployment`。

意外断电或重启后，构建入口会清除 0 字节的编译对象及损坏的依赖文件，并修复受影响的 ROS 消息生成目录，保留其余编译缓存。Kalibr 所需的 `igraph 1.0.0` 和 `texttable 1.7.0` 安装在包内 `var/native-python`，不修改系统 Python。构建结束还会实际加载核心 Python 扩展和求解器模块；链接完成但扩展无法加载时，阶段仍报告失败。

系统依赖包括 FAST-Calib 客户端读取与选择点云所需的 `python3-open3d`。缺少该包时，后台标定和教学结果页仍可能运行，但普通模式的点云窗口不算完成验收。FAST-Calib 源码同时兼容 OpenCV 4.5 与 4.7 之后的 ArUco 构造接口；兼容补丁随包保存，不要求降级已有 OpenCV。

视觉环境默认采用 Ultralytics 8.4.146、PyTorch 2.8.0、torchvision 0.23.0。2026-10-26 经确认，Orin 改用 Jetson AI Lab 的 JetPack 6 / CUDA 12.6 / Python 3.10 ARM64 预编译包，避免每台教学机重编 PyTorch；X86 的 2.7.1 / 0.22.1 环境保持原有版本。下载地址和 SHA256 固定在 `deploy/bundle/jetson-wheels.json`，与 [PyTorch 的 JetPack 安装说明](https://docs.pytorch.org/TensorRT/getting_started/jetpack.html) 中的版本配对一致。该变更不调整评分公式，正式发布前仍须完成 Orin 实际训练、推理与参考运行。EXP08 的版本校验通过包内补丁接受这两组已声明的 Orin 依赖配对，并额外校验 ARM64 与 CUDA 12.6；其实际环境身份进入缓存与参考记录，学生运行还会与冻结参考逐项核对 YOLO、CenterPoint、模型和运行代码身份；更换依赖或 GPU 后旧参考不能用于正式验收。该补丁只应用于 Orin 导出源码，不重写 X86 运行文件及其历史评分指纹。

`./manage.sh build --component vision` 默认校验并安装上述 wheel。离线部署可预先把固定的两个 wheel 复制到 `var/wheels`、其余依赖复制到 `var/pip-wheels`，然后执行 `ATP_PIP_OFFLINE=1 ./manage.sh build --component vision`。校验不通过或下载失败时明确报错，不自动选择其他版本。wheel 缓存、依赖清单、哈希和 CUDA 矩阵运算／NMS 检查记录位于 `var/wheels`。

源码包仍保留原方案的 PyTorch 2.7.1 / torchvision 0.22.1 源码和构建方式，需明确执行 `./manage.sh build --component vision --vision-install source`，不能将它与默认预编译环境视为同一运行身份。两个安装方式都只操作 `.venv-vision`，不修改系统 PyTorch。GPU 自检失败会报错，不使用 CPU 冒充 GPU 通过。

## 运行与验收

```bash
./manage.sh verify
./manage.sh verify --native
./manage.sh start
./manage.sh status
./manage.sh logs vendor
./manage.sh stop
```

Web 入口为 `http://<Orin 地址>:8080`，API 仅在本机端口提供服务，由独立 nginx 配置统一转发 HTTP 和 WebSocket。浏览器关闭不会停止后台任务。停机只停止本安装的服务。启动前需要完成数据库迁移、前端和相关算法构建。

TensorRT 引擎必须在目标机生成，不能使用 X86 engine。发布正式课程前需在 Orin 上重跑参考运行、反例验证并冻结运行身份；旧 X86 发布记录不能直接作为 Orin 的评分依据。公式和教学质量门槛不因迁移而降低。

```bash
# UFLD：从包内 ONNX 生成当前机器的引擎；需要先完成 ufld 构建和模型安装。
./manage.sh engines
# 原生算法参考：只有测量值与反例检查有效时才发布。
./manage.sh references EXP03 EXP06 EXP08
# EXP06 / EXP08 学生到教师完整接口验收，自动建立隔离账号库和材料目录。
./manage.sh accept-perception EXP06 EXP08
```

引擎生成与教学 GPU 任务使用同一个资源锁，Orin 默认优化级别为 0、工作区 512 MiB、构建线程 2、辅助流 0；原模型及 FP16 精度保持不变。该配置用于避开本机曾发生重启的高搜索量构建路径，代价是可能放弃更快的推理执行方案。只在成功完成并校验产物后把临时引擎更名为正式文件。程序启动前检查可用内存和磁盘；构建期间持续监测 CPU/GPU 温度与可用内存，达到 86°C、低于 3 GiB 可用内存或超过 900 秒时停止子进程。必要传感器读取失败同样终止任务，避免监控失败后留下后台 CUDA 进程。采样与终态保存到 `var/deployment/ufld-engine-guard.*`。这些保护不能替代机器的供电与散热保障。机器意外重启后先查看 `status`、对应日志及 `*.tegrastats.log`，排除环境故障后再恢复；不要把中断状态当作生成成功。

`accept-perception` 需要先发布对应参考，自动建立新数据库和课程材料目录，运行真实学生到教师流程。EXP08 还会取消已产生部分帧的任务、终止并重启本次测试工作进程，再验证能够完成新任务；不会停止正式课堂的工作进程。每次输出目录必须是新目录。

`verify` 运行后台、前端和类型回归；`verify --native` 另外核对实际跟踪／预测节点及本机动态库依赖。各实验完整离线流程另有 `scripts/verify_exp*.py` 和 `scripts/accept_exp08_*.py`，使用独立验收数据库，不能向正在上课的数据库写入测试成绩。每个实验的编译、离线运行、客户端与硬件状态分别保存，不用一项单元测试代替整套实验验收。

EXP01／EXP02 使用受控 ROS2 发布核对链路，EXP03–EXP08 使用固定离线材料。尚未完成的硬件参数控制、在线融合与六路 GMSL 性能不在本次离线验收结论中。

2026-10-26 补验：UFLD 受控构建 13.272 秒成功，最高观测温度 67.875°C，最低可用内存 20219 MiB；道路视频 221 帧及 EXP07 隔离学生到教师流程通过。历史意外重启的硬件/驱动根因仍未确定。详见逐实验验收记录。
