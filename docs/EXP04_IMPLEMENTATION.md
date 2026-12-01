# EXP04 单目相机标定：使用与部署

实现范围：Web 与 Kalibr Studio C++ 双入口教学工作台、FastAPI 平台、独立 calibration worker 和 EXP04 预览网关。
两端共用材料、精选草稿、任务、规则、成绩与提交，worker 使用原 Kalibr 求解器并独立核验原图。
2026-10-02 新增完整 Web 操作和编辑权接续，部署与迁移 `0006` 见 [双端说明](EXP04_WEB_WORKBENCH.md)。
原 C++ 普通模式与 EXP01 流程保留。

## 当前机器直接使用

平台目录：`/home/wk/nvidia-orinx-aw-0.47-src/src/autonomous_teaching_platform`。
Kalibr 目录：`/home/wk/wk/cali_tools/kalibr-master`。

启动平台（已有服务会跳过，不重复启动）：

```bash
cd /home/wk/nvidia-orinx-aw-0.47-src/src/autonomous_teaching_platform
./scripts/start_platform.sh
```

仅运行离线 EXP04 时可使用 `ATP_START_ROS=false ./scripts/start_platform.sh`，跳过 EXP01 设备 Agent；
calibration worker 仍会为导入/求解子进程加载 ROS 和 Kalibr 环境。

学生正常使用：在 Web 登录，进入 EXP04 即可操作。也可在教学机本机点击 **“切换至教学机客户端”**。工作台自动使用当前学生身份，
直接绑定该页面上的实验，无需再次输入账号密码。打开后隐藏登录栏，显示学生姓名和实验编号；
重复点击会识别仍在运行的同一实验窗口。采集、精选、标定、看分和提交均可在工作台完成。

独立启动的备用入口（没有从 Web 发起时，保留手动登录）：

```bash
/home/wk/wk/cali_tools/kalibr-master/scripts/start_kalibr_teaching_cpp.sh --teaching
```

普通工作台中也可选择“视图 → 教学实验 · EXP04”。教学窗口默认后台地址 `http://127.0.0.1:8000`。
Web 地址为 <http://127.0.0.1:5173>，API 文档为 <http://127.0.0.1:8000/api/docs>。
当前电脑已有开发账号：学生 `student01 / Student01!`，教师 `teacher01 / Teacher01!`。
教学窗口令牌仅在内存中保存，关闭后可再次从 Web 一键打开；Web/Qt 使用同一账号和同一实验。

2026-09-24 已用真实 QtNetwork 验证学生登录、课程配置与状态同步，保留未提交 EXP04 会话 2 供继续操作。
真实 Bag 全链路测试使用隔离数据库，未向现有学生账号写入测试提交或教师评分。

## 学生完成一次实验

1. Web 登录后进入 EXP04，默认使用 Web 工作台；可在教学机本机切换至客户端，自动进入当前学生的当前实验。核对并保存板参数、模型。课程默认 AprilGrid 7×7、标签边长 0.08 米、间距比 0.3、pinhole-radtan、1920×1080。
2. 导入同时包含 `metadata.yaml` 与 `.db3` 或 `.mcap` 的 Bag 目录，选择图像流，再启动检测。支持未启用文件级压缩的 SQLite3/MCAP。平台流式接收并保存工作副本，不修改源 Bag。也可选择课程指定相机开始采集，点击停止后等待 metadata 落盘和任务完成。
3. 后台按时间组固定训练/验证集合、排除重复和边界相邻帧。只从训练候选中精选 30–80 帧。40 帧达到数量项满分，同时补齐画面位置、远近和倾斜。16 类提示评价样本多样性，不能代表标定精度。验证保留帧不可加入精选。
4. 同步精选并启动“标定与独立验证”。后台仅用精选训练帧求解；验证保持内参与畸变不变，只优化每张保留图的位姿。结果窗口加载本次任务的参数和图表。
5. 查看得分、扣分原因及补采方向，回答 5 道客观题；可补充分析文字供教师点评。Qt 或 Web 都可保存答案和提交。完整验收后即使质量未达标也可提交留档；材料缺失或技术异常时不能提交。
6. 提交冻结本次运行、答案、配置版本、材料哈希和自动分。提交后只读，补做会创建关联的新实验；教师筛选 EXP04 后进入详情复核，调整分数必须写原因，并生成新的报告版本。

教学窗口快捷键、审帧和临时报告缓存说明见原工作区的
`aslam_offline_calibration/kalibr_teaching_cpp/docs/EXP04_TEACHING_MODE.md`。

## 规则和实车相机配置

`configs/exp04.yaml` 是部署规则源；`backend/app/rules/exp04.yaml` 是安装包默认值。
课程被领取时保存完整快照，之后修改 YAML 不会改变已领取实验的评分。
修改板参数、分辨率、权重、问题或允许相机时应同时更新 `version`，让新实验领取新版本。
其他分辨率必须配置专门的像素阈值；系统不按图像尺寸自动放宽标准。

默认相机 ID 为 `camera1`，话题为 `/sensing/camera/camera1/image_raw`，类型为 `sensor_msgs/msg/Image`。
这是课程配置，尚未完成该车相机实测。教师应按实际 ROS 图像流修改 `cameras` 中的 `topic` 和 `msg_type`；
`sensor_msgs/msg/CompressedImage` 也可录制。学生请求只传 `camera_id`，不能传任意话题。
已领取旧相机映射的实验保留旧规则，应新建实验领取更新后的配置。

录制默认最长 180 秒，无消息超过 10 秒会明确失败，停止与取消有不同状态。
原图用于检测和求解，JPEG 缩略图仅供预览。导入时校验文件大小、metadata 与路径，运行时继续检查解码、
分辨率、磁盘余量和材料哈希。检测会生成原图 PNG 与 SQLite3 工作副本，需要比原 Bag 更多的磁盘空间；
大数据集应先预留足够空间。空间不足会拒绝或终止任务，不会产生“通过”成绩。

## 首次部署与数据库升级

环境：Ubuntu 22.04、ROS 2 Humble、系统 Python 3.10、已能正常运行的 Kalibr 工作区、Qt 5、Node 20+。
后端虚拟环境与 ROS Python 分开，避免把 ROS 编译扩展安装到 Web 进程中。

```bash
cd /home/wk/nvidia-orinx-aw-0.47-src/src/autonomous_teaching_platform
python3 -m venv .venv
.venv/bin/python -m pip install -e 'backend[dev,pdf]'
npm --prefix frontend install
```

首次部署创建 `.env`，已有环境保留原文件。关键配置包括数据库、`APP_DATA_ROOT`、`APP_CONFIG_ROOT`、
`APP_KALIBR_WORKSPACE`、`APP_CALIBRATION_PYTHON=/usr/bin/python3`、
`APP_CALIBRATION_JOB_TIMEOUT_SEC=1800` 和 `APP_REPORT_PDF_ENABLED=true`。
后台与 worker 必须使用同一数据库、数据根目录和课程目录。开发账号只在显式设置
`APP_DEMO_BOOTSTRAP=true` 时初始化；当前机器已关闭该选项，已有用户仍可登录。

在本机图形桌面部署中设置 `APP_WORKBENCH_LAUNCH_ENABLED=true` 和
`APP_WORKBENCH_API_URL=http://127.0.0.1:8000`，后台需要继承桌面的 `DISPLAY` / `XAUTHORITY`。
当前机器已经启用。此入口打开的是部署电脑上的 Qt 窗口；远程 Web 服务器或容器不应开启此项，
它不是在任意学生个人电脑上安装/启动应用的协议。

登录交接通过 60 秒有效、只能兑换一次的随机凭证完成。浏览器只收到启动状态，数据库只保存凭证哈希；
凭证通过启动进程的标准输入管道交给 Qt，不写入文件、URL、命令行或环境变量，也不保存学生密码。
接口验证学生归属；过期、重复兑换、停用账号和跨学生请求会被拒绝。迁移 `0003` 增加启动记录表。

空数据库或已经由 Alembic 管理的数据库升级命令：

```bash
cd /home/wk/nvidia-orinx-aw-0.47-src/src/autonomous_teaching_platform
set -a
source .env
set +a
PYTHONPATH=backend .venv/bin/python -m alembic -c backend/alembic.ini upgrade head
```

迁移 `0002` 增加 `calibration_datasets`、`calibration_jobs` 及索引。
对于旧版通过开发环境 `create_all` 创建、没有 Alembic 版本号的数据库，先备份并核对旧表结构，
再建立相符的迁移基线；不要直接重建库或盲目 stamp。当前电脑已经核对旧结构、备份并升级到 `0002`，
备份位于 `data/backups/before-exp04-20260924-155348.db`，已有账号与 EXP01 会话保留。
2026-09-26 为一次登录入口再次备份并升级到 `0003`，备份为
`data/backups/before-workbench-login-20260926-111134.db`。

C++ 包增量构建（现有 Kalibr 工作区已经完整构建）：

```bash
cd /home/wk/wk/cali_tools/kalibr-master
source /opt/ros/humble/setup.bash
source install/setup.bash
colcon build --packages-select kalibr_teaching_cpp
```

首次搭建 Kalibr 应先遵循原项目安装说明，编译求解器及 AprilGrid 检测扩展。

## 运行、日志和异常恢复

`scripts/start_platform.sh` 启动后台、单个 calibration worker 和前端；后台健康检查后再启动 worker。
`scripts/stop_platform.sh` 停止这些进程。PID 与日志默认位于 `/tmp/autonomous-teaching-platform/`。
`data/calibration/worker.json` 显示 worker 心跳与当前任务。长期部署可使用
`deploy/systemd/teaching-calibration-worker.service`，按机器路径调整 `.env` 和服务工作目录。

任务持久化记录 `QUEUED / RUNNING / SUCCEEDED / FAILED / CANCELLED / TIMED_OUT / INTERRUPTED`。
默认只同时运行一个重任务。重启 worker 后，原运行任务明确标为中断并清理对应子进程；排队任务继续执行。
客户端重新登录可恢复实验状态，但任务不会从计算中途自动续算；中断/失败后由学生重新发起检测、采集或求解。
修改数据、板配置或精选帧会让旧结果失效，新运行失败也不会回退使用旧运行的优良指标。

后台 API 验证归属和实验状态，上传和读取限制在托管文件范围。提交前再次复验哈希和当前运行，
并锁定会话防止与编辑并发。正式证据、报告以及已提交实验材料不应手动删除。

## 复验命令

平台 API、worker、EXP01 回归：

```bash
cd /home/wk/nvidia-orinx-aw-0.47-src/src/autonomous_teaching_platform
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/python -m pytest -q \
  backend/tests/test_hardening.py backend/tests/test_calibration.py \
  backend/tests/test_calibration_worker.py tests/acceptance
```

数值算法、Bag 格式和隔离 ROS 采集测试使用系统 Python：

```bash
source /opt/ros/humble/setup.bash
source /home/wk/wk/cali_tools/kalibr-master/install/setup.bash
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 /usr/bin/python3 -m pytest -q \
  /home/wk/nvidia-orinx-aw-0.47-src/src/autonomous_teaching_platform/backend/tests/test_calibration_runtime.py
```

前端：`npm --prefix frontend test`、`npm --prefix frontend run build`、
`npm --prefix frontend run test:visual`。Qt 在已构建的 `build/kalibr_teaching_cpp` 目录运行
`QT_QPA_PLATFORM=offscreen ctest --output-on-failure`。

真实 Bag 全链路复验：

```bash
cd /home/wk/nvidia-orinx-aw-0.47-src/src/autonomous_teaching_platform
.venv/bin/python scripts/verify_exp04_real_bag.py \
  --bag /home/wk/123/rosbag2_curated \
  --output /tmp/exp04-new-verification
```

该脚本使用临时数据库与独立端口，执行真实流式上传、检测、Web 草稿协议保存 3 张、原生 Qt 接续 40 张并启动 Kalibr、Web 结果图及验证、答题、幂等提交和教师复核。
结束后清理临时数据库及大材料副本，保留导出的报告和验证 JSON，不改变源 Bag 或当前平台数据库。
它验证软件工作流，不替代真实车辆相机采集验收。

接口字段见 [EXP04_CONTRACT.md](EXP04_CONTRACT.md)，结果和限制见
[EXP04_ACCEPTANCE_2026-09-24.md](EXP04_ACCEPTANCE_2026-09-24.md)。
