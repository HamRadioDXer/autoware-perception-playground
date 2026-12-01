# EXP01 勾选话题与 Jetson 本机录制

## 学生使用

在 `http://192.168.3.196:8080` 登录，进入实验一，点击 **步骤 3 · 数据采集**。

1. 勾选本次需要的相机、LiDAR、IMU、GNSS 或 CAN；也可点击“全选可用”。首次进入不预选。相机 4、5 保留位置，设备未就绪时不能勾选。
2. 选择 10、15、20 或 30 秒，输入数据集名称，点击“开始数据采集”。至少选择一路传感器；仅选 TF 不允许开始。
3. 默认直接录包：等待准备、录制和完成写盘，不自动回读 MCAP 或逐帧解码。准备时的两秒预热不计入录制时长。刷新、离开或关闭浏览器不会取消任务。
4. 完成窗口点击“查看录包文件”，或在“最近采集”查看录制详情、下载文件。取消会保留已有材料并明确标记取消。

2026-10-28 起新任务默认 `validate_after_recording=false`，保存成功为 `RECORDED`（录制完成），验收状态为 `NOT_RUN`。需要实验计分时，展开“考核选项”勾选“录制后验收”；未经验收的录包不会自动授予采集分。历史任务保留原验收方式与结果。

直接录包按主机单调时钟的录制窗口收消息，到时停止接收，再排空已接收的写盘队列；不会为达到某个帧数或等待逐帧统计而延长采集。保留消息中的原始 header，Bag 接收时间使用主机 ROS 时间。录制期间仅显示时间进度，停止并落盘后才显示各话题实际写入数、帧率和大小。WebSocket 会推送最终状态，HTTP 查询作为补偿；旧的运行中消息不能覆盖完成状态。

相机按 1920×1080、JPEG 质量 95、目标 30 FPS 保存，使用 `sensor_msgs/msg/CompressedImage`。网页 720p WebRTC 预览和原图录制分别处理。数据在 Jetson 内部进入 ROS2 并写入本地 NVMe，不经过学生浏览器转存。

每个数据集包括 `metadata.yaml`、MCAP、`capture_manifest.json`、`camera_frame_statistics.json` 和 `SHA256SUMS`。导入 EXP04 时选择 metadata 和全部 MCAP 文件即可；清单和统计文件用于验收，不作为标定导入文件。

本次采集只评价勾选集合。未选相机、未连接 CAN 不会导致本次采集失败；安装、通信检查继续独立判定。一路相机采集通过不等于全车检查通过。

## 实现与接口

原始 Hub `/home/jetson/v4l2_gmsl2_driver/native` 保持不变。教学副本位于 `vendor/camera_hub`，保持原消费者 ABI 与设备占用锁。

链路：原始 NVMM tee → 按需 JPEG 分支 → `nvvidconv` / `nvjpegenc quality=95` → 保有 GstSample 引用的发布线程 → 可靠 ROS2 CompressedImage → 专用录包订阅 → 有界内存队列 → rosbag2_cpp Writer → MCAP。

JPEG 分支在原始分辨率处分出，不使用网页解码画面。每路仍只有一个相机采集实例；无录制订阅者时关闭 JPEG 分支。预览保持原 720p H.264 分支。队列过载明确失败，不静默丢帧后授予通过。

录包写队列默认上限 1 GiB，开始前要求可用内存至少覆盖队列及额外 2 GiB。统计保留峰值队列大小与最长 Writer 调用时间，用于判断磁盘抖动，不把缓存耗时伪装成采集延迟。

Writer 关闭后将 MCAP 刷入磁盘；仅显式开启录后验收的任务执行逐帧回读。保存材料哈希后，对本次已完成的 MCAP 使用文件级缓存释放提示，防止连续采集的多 GB Bag 长期占据 Jetson 内存、挤压 NVMM 分配空间；不会清空系统全局缓存或调整系统内存参数。

JPEG 录制分支空闲时只转发必要的 sticky events，不持续发送 GAP 事件。原始队列在预热期间溢出时继续排空并重新等待两秒稳定数据，不锁死编码器；正式录制窗口内发生溢出仍明确报错、保留已写材料。

- `GET /api/v1/sessions/{id}/capture-options`：受控数据源、可选状态和目录版本。
- `POST /api/v1/sessions/{id}/captures`：`duration_sec`、`dataset_name`、`selected_topic_ids`、`options_version`、`validate_after_recording`（默认 false）。
- `GET /api/v1/captures/{id}` 与会话 WebSocket：持久状态和逐路数量、帧率、字节数。
- `POST /api/v1/captures/{id}/cancel`：取消本次任务。
- `GET /api/v1/captures/{id}/files`、`/files/{file_id}`：经权限及材料哈希检查的文件清单、下载。
- ROS2 `/teaching/capture/v2/control`：`teaching_interfaces/srv/CaptureCommand`，仅传任务 ID 和 start/cancel/status；受控任务内容由后台写入本机请求目录。

`selected_capture_dispatcher.py` 负责持久请求到 ROS2 服务；`app.capture_worker` 在无浏览器时完成结果入库与证据生成。ROS2 录包进程持有独占文件锁，数据库另有主机采集锁及所选设备类别锁。重复相同请求返回同一任务。

相机订阅使用可靠 QoS；其他数据源依据已发现发布者选择兼容可靠性，`/tf_static` 保留 transient-local。录包保存 QoS 信息供回放使用。TF 是高级选项，不会自动加入 Bag。

状态文件的 fsync 由独立线程执行，避免阻塞接收回调。窗口结束后，等待图像流与逐帧统计流均越过窗口，再关闭订阅、排空写队列。超过排空期限明确失败，不将未收齐的证据当作完整数据。录制按单调时钟计时，Hub PTS 映射到主机 ROS 时间；这是软件采集时间，不能解释为曝光同步证据。

相机与网关的实时状态写入 `/dev/shm` 下按部署路径及用户隔离的私有目录，`var/camera-preview/videoN.json` 和 `gateway.json` 保留兼容链接。大 Bag 写盘不能阻塞 Hub 的取帧循环和活性监控。实时状态重启后可重建；采集清单、统计与结果仍保存在持久磁盘。相机监控重启记录另存 `videoN.restarts.jsonl`，便于定位真正断流。

## 判定与报告

冻结目录、所选话题、消息类型、编码参数、时长及验收版本。原有历史全量采集记录继续走旧验证路径，不重算历史成绩。

相机通过要求：每秒实际写入至少 29.7 帧，原图 1920×1080，时间戳严格递增、最大间隔 ≤100 ms；源帧、编码、发布、接收和 Bag 数量与标识一致，无已知链路错误。逐帧检查 JPEG 结构并解码，不能用补帧或降分辨率通过。

其他选中话题按冻结的类型、最低频率及有效负载检查；TF 检查存在性和内容。开始前要求所有选择就绪，准备最多 10 秒。按预热吞吐估算空间，至少预留预计用量的 1.5 倍并额外保留 5 GiB；录制中持续检查空间。

验收结果与报告显示实际选择、未采集设备、每路消息数、目标/实际频率、图像尺寸与格式、录制窗口、失败原因和 SHA256。提交前重新检查 Bag、metadata、清单、逐帧统计及哈希清单自身；采集分值未变。

## 编译部署

从独立 Orin 源码包解压到教学平台目录。首次部署仍按 `ORIN_SOURCE_BUNDLE.md` 安装声明的依赖；本功能需要系统 ROS2 Humble、MCAP 插件、OpenCV、已有 JetPack `nvvidconv` / `nvjpegenc`。

在停止教学平台后，使用 SQLite backup API 备份当前数据库，并备份配置。不要直接复制仍在写入的 SQLite/WAL 文件。随后：

```bash
cd /home/jetson/teaching-platform
./manage.sh build --component ros --jobs 2
./manage.sh camera-preview check
./manage.sh camera-preview build
./manage.sh build --component frontend
./manage.sh start
```

`start` 执行 Alembic 升级并启动新增的 selected-bag-manager、capture-dispatcher、capture-worker。迁移 `0010` 从 `0009` 增加两个可空 JSON 列，保存选择快照与进度，不改已有用户或实验成绩。

教学 Hub 通过 `deploy/camera_preview/cameras.json` 的 `recording.enabled` 配置开启 ROS2 录制模块，独立构建到 `build/camera_hub_recording`。设备路径与身份仍由教学部署配置控制；网页不能提交设备路径、任意话题或命令。X86 默认仍使用原 ROS 图像数据源。

常用状态与日志：

```bash
./manage.sh camera-preview status
./manage.sh status
tail -f var/runtime/selected-bag-manager.log
tail -f var/runtime/capture-dispatcher.log
tail -f var/runtime/capture-worker.log
```

启动控制只处理教学平台拥有的进程、服务和命名空间。进程重启后，未完成任务标记中断，已有材料保留。资源锁在核验终态后释放。关闭网页不触发取消。

回退：先结束或取消当前采集，停止教学平台；恢复配套后台/前端/教学 Hub 配置及上次部署文件，重新启动。需要恢复旧数据库时使用升级前备份，不在已有新记录上直接降级并丢弃新增列。原 Hub 无需恢复。本次实机升级前备份位于 `var/deployment/exp01-selected-backup`。

## 可重复验收

- `scripts/capture/browser_acceptance.mjs`：隔离 QA 账号库中通过网页开始真实采集，关闭页面后恢复，查看明细和下载 metadata。
- `scripts/capture/controlled_acceptance.py`：必须在 ROS_DOMAIN_ID=83 中运行，覆盖六路合成负载、静态 TF、故障和重启；以 750 ms 人为状态落盘延迟验证接收线程不被阻塞。
- `scripts/capture/check_exp04_compatibility.py`：隔离 QA 的 EXP04 导入、原尺寸解码、SQLite 工作副本与 ROS_DOMAIN_ID=84 的受控回放。
- `scripts/capture/real_mixed_soak.py --root /home/jetson/teaching-platform --prefix stable`：通过隔离 QA HTTP 接口连续执行一次四路与九次混合 30 秒录制，核验各环节计数和实际帧率，并记录 Hub 进程身份与资源。

这些脚本使用明确的 QA 环境，不在生产账号库创建演示账号。合成流、ROS 受控回放不等于六路实物相机或实车同步验收。详细实测、异常修复与尚未完成的现场项目见 `EXP01_SELECTED_CAPTURE_ACCEPTANCE_20261027.md`。
