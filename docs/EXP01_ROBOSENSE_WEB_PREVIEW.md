# EXP01 RoboSense 雷达网页实时点云（2026-10-27）

实验一现在可直接显示 Jetson 上 RoboSense ROS2 驱动发布的实时点云。教学平台使用独立工作区 `/home/jetson/teaching-platform/vendor/robosense_lidar`；源材料复制自 `/home/jetson/aw_driver/robosense_lidar/src`，原目录的源码、配置、构建和安装产物保持不变。

## 学生操作

先确认教学平台已经启动，然后在 Jetson 终端运行：

```bash
cd /home/jetson/teaching-platform/vendor/robosense_lidar
./start_driver.sh foreground
```

打开 `http://192.168.3.196:8080`，进入实验一。“激光雷达实时点云”区域会从“等待启动驱动”自动变成“实时”，不需要重启平台或刷新页面。支持旋转、平移、缩放、高度/强度着色、点大小、暂停、重新连接和全屏。

关闭 launch 后，超过 2 秒没有有效帧时页面显示“话题无有效帧”，保留最后一帧用于比较但不继续标记为实时。重新启动 launch 后自动恢复。

## 数据链路

```text
RoboSense RSHELIOS
  └─ eth1 / 192.168.176.0/24（雷达当前为 192.168.176.200）
      └─ UDP 6699 / 7788
          └─ 教学平台独立编译的 rslidar_sdk 副本
              └─ /rslidar_points · sensor_msgs/msg/PointCloud2
                  ├─ teaching_sensor_agent：完整点云通信检查和 Evidence
                  ├─ teaching_bag_manager：完整点云录制
                  └─ teaching_lidar_preview：有界显示抽样
                      └─ 已登录 EXP01 会话 WebSocket
                          └─ Three.js GPU 点云视图
```

网页不能指定任意 ROS 话题、设备路径或命令。后台固定允许 `/rslidar_points`；WebSocket 首条消息传递登录令牌，URL 不含令牌，并每秒复核账号状态、首次改密、凭据版本和实验归属。跨学生会话、停用账号和过期凭据不能建立或保持连接。

## 显示与考核的边界

- 驱动发布的完整 PointCloud2 当前每帧约 53,500 点、约 10 Hz，字段为 `x/y/z/intensity`，坐标系为 `robosense_top`。
- 预览桥按扫描顺序确定性抽取最多 12,000 点，最多 10 Hz；每个网页数据帧约 192 KB。文件只写入 `/dev/shm/atp-lidar-preview`，不会持续写 SSD。
- 抽样只用于显示。通信检查由 `teaching_sensor_agent` 对完整 ROS2 消息独立核验；实际验证为约 10 Hz、约 53,500 点、`point_step=16`、数据长度约 857 KB。
- 网页显示正常不能替代安装检查、时间同步或 Bag 验证。预览状态不写成评分 Evidence。
- 点云帧龄是预览桥收到 ROS 消息后的软件单调时钟年龄，不是激光发射时间、硬件同步误差或完整端到端延迟。

当前驱动配置 `use_lidar_clock: true`，消息时间戳是雷达时钟而非系统 Unix 时间，实测无法直接当作系统延迟。通信在线和数据有效仍可独立确认；正式时间同步需要给雷达和 Orin 配置共同的 PTP/PPS/GNSS 时间基准，或在课程明确允许时改用系统接收时间。此次未为了让同步通过而修改驱动配置。

## 平台配置

- `.env`：`APP_LIDAR_PREVIEW_ENABLED=true`、固定话题、内存输出目录、12,000 点、10 Hz。
- `configs/topics.yaml`：EXP01 的 `lidar_main` 改为实际 `/rslidar_points`。
- `ros2_ws/src/teaching_sensor_agent/config/sensors.yaml`：雷达检查订阅实际话题。
- `ros2_ws/src/teaching_bag_manager/config/capture.yaml`：录制白名单改为实际话题。
- `deploy/lidar_preview/bridge.py`：ROS2 订阅、字段校验、有限点过滤、确定性抽样和原子帧发布。
- `backend/app/lidar_preview.py`：会话授权、状态验证、边界检查和二进制 WebSocket。
- `frontend/src/components/exp01/LidarLivePreview.vue`：实时点云交互和状态展示。

平台启动时自动启动预览桥，但不自动启动原厂雷达驱动。这样学生仍需完成课程要求的 launch 操作；桥会等待话题并自动接入。平台停止只停止自己的预览桥，不终止学生启动的驱动。

源码副本保存 `SOURCE_SHA256SUMS`、`COPY_SHA256SUMS` 和 `SOURCE_INFO`。314 个文件中有 313 个保持来源哈希；CMake 仅将副本内 `rs_driverConfig.cmake` 的 include 绝对路径从旧工作区改为平台 vendor 工作区。原目录仍通过来源清单复核为未修改。副本在 Orin 的干净 ROS2 Humble 环境中单独构建，不引用原工作区的 `build` 或 `install`。后台验收可使用 `./start_driver.sh background`，并用 `./stop_driver.sh` 只停止平台副本拥有的进程。

## 实际验收

- 原驱动 launch 后 `/rslidar_points`：1 个发布者，PointCloud2，约 10 Hz。
- 实际运行节点来自 `/home/jetson/teaching-platform/vendor/robosense_lidar/install/rslidar_sdk/lib/rslidar_sdk/rslidar_sdk_node`，不再引用原目录的可执行文件。
- 生产 WebSocket：会话 1 连续 5 秒实际接收 51 个有效二进制帧，实测推送 10.141 Hz；源点数 53,581、显示点数 12,000、帧龄约 4.5 ms。
- 浏览器页面：实际显示点云，点云更新与约 10 Hz 的 ROS2 源一致；3D 画布持续渲染，视角和参数操作正常。
- 停止驱动：2 秒后状态转为无有效帧，旧画面不冒充实时；重新 launch 后自动恢复到约 10 Hz。
- 后端相关测试 27 项通过，新增雷达预览测试 5 项在 X86 和 Orin 均通过；前端 32 个测试文件、167 项测试通过；TypeScript 检查和生产构建通过。

本次属于单浏览器真实雷达验收。多名学生同时打开点云与四路视频时的局域网带宽、浏览器 GPU 和 Orin CPU 占用仍需按课堂规模做并发测试；系统已经限制每帧点数和更新频率，避免将完整 53,000 点逐帧广播给每个浏览器。
