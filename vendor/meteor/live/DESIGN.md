# METEOR 8 路实时接入设计（Camera Hub → METEOR）

日期：2026-11-19　目标机：AGX Orin 32GB，L4T R36.4.4，TensorRT 10.3，CUDA 12.6

## 1. 约束（来自现有系统和 METEOR）

| 来源 | 约束 |
|---|---|
| Camera Hub | 每路相机一个独立进程（`camera-hub@videoN`），插件在进程内借用 GPU 帧，`process` 返回前必须读完；**不能跨进程传 CUDA 指针**；尚无多路同步融合 |
| Camera Hub | 同一路所有插件共用一种帧格式（RGBA 或 UYVY）；video2/3 现有预览插件用 RGBA |
| Camera Hub | `timestamp_ns` 是 pipeline PTS 映射到 CLOCK_MONOTONIC，各进程同一时钟可比；**不是曝光时刻** |
| 硬件同步 | video0–3 一组、video4–7 一组，组内硬件同步，组间不同步 |
| 硬件 | 8 × IMX390，1920×1080@30，两个解串器（I²C 9 / 10 各 4 路）；video0–5 已验证出帧，video6/7 未验收，video4 有偏暗问题 |
| METEOR | 一次推理要 8 个槽位同时输入：`imgs uint8 [1,8,3,432,768]` RGB、`K [1,8,3,3]`（768×432 下）、`T_cam_ego [1,8,4,4]`、`v0 [1]` |
| METEOR | 针孔模型、地面 z=0、车体系 x 前 y 左 z 上；缺的槽位喂零图并借用相邻相机位姿 |
| 已验证 | CUDA kernel 可以直接写进 `cudaHostRegister` 过的 POSIX shm，另一进程直接读到一致数据，8 MB 写入 0.4 ms |

## 2. 总体架构

```
 /dev/video0..7 (IMX390 1920x1080@30)
   │  每路一个 camera-hub 进程（现有，不改）
   ▼
 ┌─ camera-hub@videoN ──────────────────────────────┐
 │  NVMM → VIC → RGBA GPU 帧（借用）                 │
 │   ├─ 现有插件（预览 / UFLDv2 …）                  │
 │   └─ libmeteor_tap.so（新增插件）                 │
 │        CUDA：去畸变 + 缩放 → 768x432 RGB 平面 uint8│
 │        直接写入 shm 环形缓冲（4 帧）               │
 └───────────────────────┬──────────────────────────┘
                         │ /meteor_cam_<SLOT>（POSIX shm，GPU 直写，无额外拷贝）
                         ▼
 ┌─ meteor_live（新增，单进程）──────────────────────┐
 │  1. 选帧：8 个环里按时间戳凑一组，判定过期 / 缺失   │
 │  2. 拼 [8,3,432,768] → engine 输入（GPU 内拷贝）   │
 │  3. MeteorRT INT8 推理（复用 deploy/cpp/meteor_rt）│
 │  4. 解码：3D 框 + NMS、车道 BEV、轨迹（decode.cpp）│
 │  5. 发布结果：shm 结果区 / 后续 ROS 2 桥            │
 └──────────────────────────────────────────────────┘
        ▲ rig.yaml（槽位映射 + 标定）  ▲ v0（车速，Autoware → meteor_ros_bridge → shm）
```

设计原则：**不改 Hub 本身**，只新增一个插件和一个汇聚进程；Hub 的监管、重启、健康检查全部沿用。

## 3. 插件 `libmeteor_tap.so`（每路 Hub 加载一个）

**配置**（Hub 原样传入的 config 字符串 = 一个 JSON 文件路径）：

```json
{ "slot": "CAM_FRONT_WIDE", "shm": "/meteor_cam_CAM_FRONT_WIDE",
  "lut": "/home/jetson/meteor/live/rig/CAM_FRONT_WIDE.lut", "ring": 4 }
```

**每帧处理**（RGBA ABI 2；后续可加 raw UYVY 版本省掉 VIC）：
1. 一个 CUDA kernel：输出 768×432 每个像素查 LUT 得到源图坐标 → 在 RGBA 源上双线性采样 → 写 R/G/B 三个平面（CHW，正好是 METEOR 一路的输入格式）。
   - 去畸变和缩放合并成一次采样。LUT 由标定离线生成（第 6 节）；不去畸变时 LUT 就是纯缩放（1920×1080 → 768×432 正好 0.4 倍，宽高比一致）。
2. 写入 shm 环的下一个槽：先把槽序号置为奇数（写入中），写像素和元数据，`cudaStreamSynchronize`，再把序号置为偶数（seqlock）。
3. 填 `CameraConsumerResult`：schema `meteor.tap.v1`，记录处理耗时；Hub 现有的健康检查和看门狗直接覆盖这个插件。

**shm 布局**（每路一个，约 4 MB）：

```
Header { magic, abi, slot_name[32], width=768, height=432, ring=4,
         owner_pid, boot_id[40], write_count (原子) }
Slot[i] { seq (seqlock, 偶数=可读), hub_sequence, capture_ts_ns,
          health_flags, mean_luma }               × ring
Pixels[i] 3×432×768 uint8                          × ring
```

**开销**：每帧 1 个小 kernel（约 0.05–0.1 ms），30 fps × 8 路可忽略；可用 Hub 的 `max_fps` 把写入限到 15 fps。

## 4. 汇聚进程 `meteor_live`

**选帧（同步策略）**：硬件上是两个同步组，video0–3 一组、video4–7 一组，组内硬件同步，组间不同步。
- **组内**：以组内最新一次触发为准，同组各路取时间戳最接近的那一帧；组内偏差应接近 0，超过 `group_skew_ms`（默认 10，留给 pipeline PTS 的抖动）就报警，说明同步异常。
- **组间**：两组各自选好后，组间偏差最大约一帧（30 fps 下 ≤ 33 ms），记录下来但不丢帧。30 km/h 下 33 ms 约 0.28 m。
- **过期 / 缺失**：某路帧龄 > `max_age_ms`（默认 150）或没有数据 → 喂零图（模型训练时就有 15% 的丢相机），结果里标记降级。
- seqlock 读：读序号 → 拷贝 → 再读序号，不一致就重取。
- 时间戳是 Hub 的 pipeline PTS，不是曝光时刻；组内同步的实际效果要接上相机后实测确认。

**推理**
- 8 路像素从 shm 直接 `cudaMemcpyAsync` 到 engine 输入（shm 已注册为 GPU 可访问，约 0.4 ms）。
- `K`、`T_cam_ego` 来自 rig.yaml，启动时算好，每帧不变；`v0` 来自车速源（第 7 节）。
- 复用 `deploy/cpp/meteor_rt.*`（CUDA Graph、INT8 engine）和 `decode.cpp`（3D 框、2D 框、轨迹解码）。
- 推理一完成立刻取下一组最新帧，不排队，所以延迟 ≈ 推理时间 + 最多一帧等待。

**输出**（第一版）
- shm 结果区 `/meteor_result`：帧时间戳、每路使用状态、3D 框列表（位置、尺寸、朝向、类别、是否静止、3 s 预测轨迹）、选中的 ego 轨迹（6 点）+ 置信度、红绿灯状态、BEV 车道图（800×500 uint8，可选）。读法沿用你们 ResultReader 的风格（robust mutex，写方 trylock）。
- 第二版：ROS 2 桥（`autoware_perception_msgs/DetectedObjects`、车道 / 可行驶区域栅格、轨迹），给 Autoware 用。
- 可选：调试视频、录制模式（第 8 节）。

## 5. 槽位映射（rig.yaml）

第一版 7 路（6 路广角 + 1 路前长焦）。**建议把前方 4 路放在同一个同步组**：前方是规划最关心的方向，前广角和前长焦视野重叠，同步更有意义。

```yaml
ego_frame: base_link            # Autoware base_link：后轴中心投影到地面，x 前 y 左 z 上（正好满足 METEOR 的 z=0 地面要求）
sync_groups: {A: [video0, video1, video2, video3], B: [video4, video5, video6, video7]}
slots:
  CAM_FRONT_WIDE:   {hub: video0}   # 组 A
  CAM_FRONT_NARROW: {hub: video1}   # 组 A，前长焦
  CAM_FRONT_LEFT:   {hub: video2}   # 组 A
  CAM_FRONT_RIGHT:  {hub: video3}   # 组 A
  CAM_BACK_WIDE:    {hub: video4}   # 组 B
  CAM_BACK_LEFT:    {hub: video5}   # 组 B
  CAM_BACK_RIGHT:   {hub: video6}   # 组 B
  CAM_BACK_NARROW:  {absent: true, pose_from: CAM_BACK_WIDE}   # 没有后长焦：喂零图
```

（具体哪个 videoN 接哪个位置以实际接线为准；`expected_device_name` 防止编号漂移。video4 偏暗、video6/7 还没验收，插相机后要先过一遍 Hub 的健康检查。）

## 6. 标定和 LUT 生成工具 `make_rig.py`（离线，Python）

输入（**建议的标定文件格式**，都是你们现有体系里已经在用的）：
- **内参**：每路一个 ROS `camera_info` yaml（`image_width/height`、`camera_matrix`、`distortion_model`、`distortion_coefficients`）。你们的 ROS 相机驱动本来就按 `camera_N_info_url` 读这种文件；`distortion_model` 支持 `plumb_bob`（针孔 + 径向切向）和 `equidistant`（鱼眼）。
- **外参**：Autoware 的 `sensor_kit_calibration.yaml` / `sensors_calibration.yaml`（`base_link → sensor_kit_base_link → cameraN/camera_link`，x y z roll pitch yaw）。车速既然从 Autoware 来，外参也放在 Autoware 里最省事，两边用同一份。
- **注意坐标系**：Autoware 的 `camera_link` 是 x 朝前；METEOR 需要 OpenCV 光学坐标系（x 右、y 下、z 前）。工具里会固定乘一个转换矩阵，并用"相机正前方的地面点应该投到图像下半部"做自检，防止弄反。
输出：
1. 每路 LUT（768×432×2 float32，约 2.6 MB）：输出针孔图像素 → 原图坐标。
2. 去畸变后的新内参 `K`（768×432 下），用一个统一的目标视场（建议约 100–110°，接近 METEOR 训练用的侧面相机）。
3. 一份 METEOR 格式的 `manifest.json` 的 `cams` 段：录制、离线回放、INT8 校准、`orin_realtime.py` 都能直接用同一份标定。
4. （可选）用这份标定重新生成投影插件表（`dump_lift.py`），给带插件的 engine 用。

## 7. 车速 v0

来自 Autoware：`/vehicle/status/velocity_status`（`autoware_vehicle_msgs/msg/VelocityReport` 的 `longitudinal_velocity`）。

为了让 `meteor_live` 和 Hub 一样不依赖 ROS，单独做一个很小的 **ROS 2 桥节点 `meteor_ros_bridge`**：
- 订阅车速 → 写进 shm `/meteor_vehicle`（带时间戳；`meteor_live` 发现车速超过 200 ms 没更新就标记降级）；
- 读 `/meteor_result` → 发布给 Autoware（第二版）。

没有真实车速时，**感知结果不受影响**，只有规划轨迹会偏。

## 8. 录制模式

`meteor_live --record DIR`：把凑好的每一组 8 路画面按 METEOR 的场景格式落盘（`manifest.json` + `img/NNNN_<CAM>.jpg` + `ego_motion.npz`）。用途：
- **用自己相机的数据重做 INT8 校准**（官方强调必须用真实帧，而且最好来自部署的相机）；
- 离线复现问题、调阈值；
- 以后微调模型的数据积累。

## 9. 实施步骤

| 步骤 | 内容 | 验收 |
|---|---|---|
| 1 | `libmeteor_tap.so` + shm 环；先在 1 路（video2）上挂，和现有预览插件并存 | 另一个进程能实时读出正确图像，插件耗时 < 0.5 ms，Hub 健康检查正常 |
| 2 | `meteor_live` 读 6 路 + 选帧 + 推理（标定先用名义值） | 6 路同时跑，统计帧龄、偏差、降级次数；输出调试视频 |
| 3 | `make_rig.py` + 真实标定（内参、畸变、外参） | BEV 车道线和实际车道对齐，近处 3D 框位置合理 |
| 4 | 录制模式 → 用自己数据重做 INT8 校准 | INT8 与 fp16 对比检查通过 |
| 5 | 结果 shm / ROS 2 桥，接 Autoware | 下游能读到结果 |

## 10. 已确认（2026-11-19）

- 第一版接 7 路：6 路广角 + 1 路前长焦；相机暂未插上，先用 Hub 的 `--test-source` 和 demo 数据回放开发。
- video0–3 一组硬件同步，video4–7 一组硬件同步，两组之间不同步。
- 各路已有标定参数，文件格式待定（建议见第 6 节）。
- 车速来自 Autoware。

## 11. 不插相机怎么测

1. **插件**：Hub 加 `--test-source`（videotestsrc 测试图），验证插件写 shm、另一进程读出的图像正确，测耗时。
2. **端到端**：写一个回放程序 `meteor_replay_feed`，把 demo 场景（valday）的 8 路图片按 30 fps 写进同样的 shm 环（模拟两个同步组的时间戳），`meteor_live` 跑出的结果应和离线 demo 一致。这样不插相机就能把选帧、推理、解码、发布全链路测通。

## 12. 仍待确认

1. videoN 和车上安装位置的实际对应关系（第 5 节是建议）；相机朝向、俯仰能否按 METEOR 布局调。
2. 标定文件格式：是否采用第 6 节的建议（camera_info yaml + Autoware 外参）；畸变模型是 plumb_bob 还是 equidistant。
3. 结果先给 Autoware（ROS 2），还是先给自己的程序。
