# EXP01 Hub / WebRTC 预览

本功能提供 Jetson 教学机的 `/dev/video0–5` 六路入口，当前实际安装并验证 0–3，4、5 为预留。浏览器使用平台已有账号，无需二次登录。支持多路显示、单路放大、全屏及重新连接，不假设车身位置。预留通道采用开机驱动链路确认，安装后需重启教学机；详见 [六路入口说明](EXP01_SIX_CAMERA_SLOTS.md)。下文既有四路验收不代表六路实物已验证。

实验一的 RoboSense 实时点云采用独立的 ROS2 预览桥，见 [雷达网页预览说明](EXP01_ROBOSENSE_WEB_PREVIEW.md)。相机 Hub 视频与雷达 PointCloud2 各自限流、鉴权和显示，不互相冒充通信或同步证据。

## 能力和边界

- 相机采集 1920×1080 / 30 FPS；每路只有一个 NVIDIA H.264 硬件编码器，输出 1280×720 / 30 FPS、2 Mbps、Baseline、无 B 帧、30 帧一个 IDR，IDR 附带 SPS/PPS。
- 每路最多 6 个观看连接。放大不新增采集、编码或 WebRTC 连接。离开实验页面仅释放本人的观看连接。
- 网页预览独立于 ROS2。浏览器播放本身不是评分证据。2026-10-27 起可设置 `APP_CAMERA_CHECK_PROVIDER=native_hub`，由后台独立核验 Hub 原始采集，作为相机连通与质量检查证据；其他设备仍使用 ROS2。同步、Bag 录制继续独立核验。详见 `EXP01_NATIVE_CAMERA_CHECKS.md`。
- 不保存连续视频和逐帧图片。状态文件只有计数、帧率、帧龄和图像健康提示。验收截图由测试脚本显式生成。
- 当前部署使用局域网直连 ICE，无公网 STUN/TURN，并关闭 UPnP 自动端口映射与 TCP ICE fallback。Web/API/信令使用同源入口，媒体使用浏览器与 Orin 间 ICE 协商的 UDP 端口；网络必须允许双向 UDP。仅能访问 HTTP 不足以保证媒体连通。
- 采集、编码帧率由 Hub 计数；网页播放帧率由 `requestVideoFrameCallback` 的实际呈现计数取得。浏览器解码统计额外用于验收，不冒充呈现帧率。后台页面、慢终端或 Wi-Fi 丢包会影响播放。
- 帧龄使用单调时钟下的采集/编码观察时间，源时间仍遵循 Hub 的管线 PTS 检查；不是曝光时间、硬件同步精度或完整端到端延迟。

## 独立副本和来源

原始 Hub 位于 `/home/jetson/v4l2_gmsl2_driver/native`，编译产物位于相邻 `native_build`。教学版源码在 `vendor/camera_hub`，构建到 `build/camera_hub`，独立设备配置在 `deploy/camera_preview/cameras.json`。原始目录、配置、构建产物及 `camera-hub*` 服务定义不修改。

`vendor/camera_hub/TEACHING_PROVENANCE.json` 保存逐文件来源哈希及修改清单；`docs/acceptance/camera-hub-original-20261026.json` 保存原源码、原构建产物和原服务定义的基线哈希。原目录不是 Git 仓库，来源身份使用文件哈希。原作者未提供总 LICENSE 文件，保留文件内已有声明，不虚构许可证。

原消费者 ABI 2 / raw ABI 1、借用 GPU 帧的生命周期和设备占用锁均保留。教学版默认只加载无图像复制的 metadata consumer，不加载 UFLD 或桌面 GL 插件。占用锁继续使用设备 major/minor；同时检查非 Hub 的打开设备进程。已有采集者不会被自动终止。

## 数据链路

1. `nvv4l2camerasrc` 采集 NVMM UYVY。tee 保留原消费者分支。
2. 预览分支使用 2 帧有界、丢旧帧队列，经 VIC 缩放为 NV12 后硬件编码。
3. H.264 RTP 只发送到回环 `127.0.0.1:18600–18605`。
4. 系统 Python / PyGObject / Soup 2.4 媒体网关只在 `127.0.0.1:18610` 接收内部信令。每路共享一个接收管线，每个观看者使用独立 `webrtcbin`，不解码/重新编码。编码队列最长 15 帧 / 500 ms，积压后丢弃 delta 帧直到 IDR。开启 NACK/RTX 处理局域网丢包。
5. 平台为通过鉴权的观看者生成内部连接 ID，代理 SDP 和 ICE。浏览器拿不到网关密钥。

NVIDIA 加速插件参考：[Jetson Accelerated GStreamer](https://docs.nvidia.com/jetson/archives/r36.3/DeveloperGuide/SD/Multimedia/AcceleratedGstreamer.html)；WebRTC 接口参考：[GStreamer webrtcbin](https://gstreamer.freedesktop.org/documentation/webrtc/)。实际接口按目标机 1.20 版本检查，未升级系统主版本。

## 安装与启动

以下命令在教学平台根目录执行，默认 `/home/jetson/teaching-platform`。路径按源码包位置解析，可以使用其他安装目录。

```bash
./manage.sh deps                 # 检查/生成集中依赖安装步骤
./manage.sh camera-preview check
./manage.sh camera-preview build # 原生编译并运行 Hub 既有测试
./manage.sh camera-preview install
```

依赖包括系统 Python GI、GStreamer、GstWebRTC/GstSdp introspection、Soup 2.4、`gstreamer1.0-nice`、JetPack NVIDIA 插件和 CUDA/NvBufSurface 开发文件。依赖清单见 `deploy/camera_preview/dependencies.json`。不要用 pip GI 代替系统 PyGObject。

本次机器已有 libnice10，但缺 ICE 插件；采用私有方式安装固定的 `gstreamer1.0-nice=0.1.18-2`，仅网关进程设置 `GST_PLUGIN_PATH`。未升级或覆盖系统包：

```bash
mkdir -p var/camera-preview/deps
cd var/camera-preview/deps
apt-get download gstreamer1.0-nice=0.1.18-2
# 解包前核对 dependencies.json 中的 SHA256
sha256sum gstreamer1.0-nice_0.1.18-2_arm64.deb
dpkg-deb -x gstreamer1.0-nice_0.1.18-2_arm64.deb extracted
```

正常新部署也可以通过管理员依赖安装步骤安装 Ubuntu 的同版本插件。无需安装 Docker。

在 `.env` 中配置：

```dotenv
APP_CAMERA_PREVIEW_PROVIDER=hub_webrtc
APP_CAMERA_PREVIEW_ROOT=/home/jetson/teaching-platform/var/camera-preview
```

运行：

```bash
./manage.sh start
./manage.sh camera-preview status
./manage.sh camera-preview logs
```

生产入口为 `http://192.168.3.196:8080`。Web 界面及 API 已走同源代理；无需在学生电脑配置 `127.0.0.1` 或安装 GStreamer。

仅管理教学预览：

```bash
./manage.sh camera-preview start
./manage.sh camera-preview stop
systemctl --user restart atp-camera-preview@video2.service  # 只恢复一路
systemctl --user restart atp-camera-media.service          # 不重启相机
```

专用单元为 `atp-camera-preview@video0–3.service` 和 `atp-camera-media.service`。平台启动会启动这些单元；未改动原 Hub 的 systemd target 或 enable 状态。单元异常退出自动重启，浏览器连接断开会重连；浏览器关闭不停止共享相机。

日志：`var/camera-preview/videoN.log`、轮转的 `var/camera-preview/gateway.log`、原生组件输出 `var/camera-preview/service-output.log` 和 `journalctl --user -u atp-camera-media`。网关密钥运行时生成在 `var/camera-preview/gateway.key`，权限 0600；不进入源码包或学生接口。

## 接口、状态和鉴权

- `GET /api/v1/sessions/{id}/camera-preview`：提供方式、四个受控通道、尺寸、帧率、帧龄、采集状态、输入提示。
- `WS /ws/sessions/{id}/camera-preview/{video0|video1|video2|video3}`：连接后 5 秒内发送 `{"type":"auth","token":"..."}`，然后交换 offer/answer/ICE、状态及心跳。令牌不放 URL。
- 复用登录、会话归属和实验类型权限；每秒重新检查账号启用、首次改密、凭证版本、有效期与会话访问权限。
- 仅接受受控信令字段，限制消息大小/速率；学生不能指定设备、端口、管线、进程或网关连接标识。
- 进程存活、启动时钟及 boot ID 与状态文件交叉检查；旧帧、旧进程状态不当作实时画面。
- 画面 2 秒不更新会显示停滞提示；设备占用、采集异常、无帧、编码异常、媒体连接失败、人数上限分别提示。服务运行不等于图像正常，偏暗/过曝单独提示。

## 回退

```bash
./manage.sh camera-preview stop
# 将 .env 中 APP_CAMERA_PREVIEW_PROVIDER 改回 ros_jpeg
# 重启平台 API；原有 ROS JPEG 网关继续使用现有配置
```

X86 默认仍为 `ros_jpeg`，演示页面也保留原有带标签的静态示例。回退不需要恢复原 Hub 源码、配置或服务文件。若要运行原 Hub，先停止教学版，释放设备占用。

## 验收复现

浏览器脚本必须对接**独立验收数据库**，不能在正式账号库创建演示学生：

- `scripts/camera_preview/browser_acceptance.mjs`：一个 1920 像素宽可见 Chrome 页面及五个 1366 像素宽无头 Chrome 页面，四路并发；默认 1800 秒，记录首次出图、呈现 FPS、解码 FPS、丢包和重传统计。
- `scripts/camera_preview/telemetry.py`：只读采集 Orin CPU、内存、温度、网卡累计计数、Hub 帧计数和进程身份。
- `scripts/camera_preview/summarize_acceptance.py`：从原始 JSONL 计算播放、解码、采集、编码和系统指标；不从部分文件推断测试已经完成。
- `scripts/camera_preview/reconnect_smoke.mjs`：反复进入/离开独立验收页面，检查观看连接释放及相机 PID 稳定。
- `scripts/camera_preview/fault_acceptance.mjs`：布局、轨道复用、网关重启、单路停止/挂起、原 Hub 占用和凭证撤销。仅针对明确的验收环境执行。
- `scripts/camera_preview/signaling_fault.mjs`：主动断开独立验收 SSH 信令通道、恢复、强制结束测试浏览器进程，验证网页提示、重连与观看连接释放；不修改主机物理网络。
- `backend/tests/test_camera_preview.py`：默认提供方式、真实状态/旧状态、首次消息鉴权、改密/停用/撤销、跨学生及受控信令。

物理拔线不在软件故障测试中冒充完成；浏览器 Network offline 模拟也不能被当成已验证 WebRTC UDP 断网。具体实测及剩余边界见独立验收记录。
