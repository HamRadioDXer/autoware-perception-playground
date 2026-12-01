# EXP02 ROS 运行边界与离线验收

本记录仅覆盖 x86 ROS2 仿真、C++ 限频逻辑和组合导航串口伪终端。未打开真实相机、雷达、串口或车辆总线；不能据此宣称 AGX Orin 或实车验收完成。

## 运行与数据来源

`backend/app/sensor_config_runtime.py` 使用系统 ROS Python，支持 `--request request.json --result result.json`。运行进程不依赖 ORM。每次仿真操作创建新的 ROS 发布进程，独立观测节点订阅原始和输出消息，通过 ROS 参数服务读回本次实例的参数及 generation。结果明确记载 `simulator_lifecycle=reconstructed_per_operation`，不冒充跨任务持续存在的硬件。

仿真使用独立 ROS domain（默认 86）、仅本机发现、会话与操作独立命名空间。640×360 mono8 相机、包含不同距离带的点云、100 Hz 组合导航源均是真实 ROS 消息。输出频率来自新源样本限频，不能重复旧数据补足目标频率；曲线、点云分布和 PNG 代表帧来自独立订阅器。默认预热 2 秒、观测 10 秒；低频样本不足时延长，最多 30 秒。

取消和进程退出会停止独立模拟源。运行进程写入 `source_process.json`（PID、`/proc` 启动身份、generation），供 worker 重启时识别并回收孤儿进程；仅在确认源进程退出后报告仿真清理完成。

## 已执行结果

- Runtime 测试 15 项通过，其中 3 项启动真实独立 ROS 发布/订阅进程。相机实测 29.899 Hz，雷达 10.001 Hz，IMU 50.001 Hz，GNSS 5.000 Hz；每项保留实际样本数、有效数、重复数、最大间隔和来源关联率。
- 低源频率：源只有 5 Hz、要求输出 30 Hz，明确拒绝通过，记录输出频率、源容量与断流约束失败。
- 空点云：配置 190–200 m，而模拟源最远为 180 m，明确拒绝通过，记录无有效点云与范围结果失败。
- 取消：运行中写入取消标记，返回 `CANCELLED`、`simulator_stopped=true`、`restored=true`、`recovery_required=false`，并检查源 PID 已退出。
- 导航驱动与 serial 库在 `/tmp` 独立 colcon 构建成功；PTY 输入合法 100 Hz 协议帧，独立 ROS 订阅实测 IMU 49.999 Hz、GNSS 4.999 Hz。运行期间参数服务响应、启动参数拒绝热写、超长帧和错误 CRC 不产生输出。
- C++ 相机限频独立测试通过：30 Hz 源带微小时间抖动时，15 Hz / 30 Hz 十秒分别输出 150 / 300 次；5 Hz 源不能被补成 30 Hz。
- 补测相机基线及恢复分别为 15.005 / 15.001 Hz，通过。另一次与其他验收并行的导航基线测得 IMU 98.875 Hz、GNSS 9.997 Hz，其中 IMU 最大间隔 31.3 ms 超过 30 ms，被严格判为不通过。该负载下失败结果保留，未放宽阈值，也不覆盖其他独立通过记录。

可复核摘要及代表帧位于 `data/verification/exp02-runtime-20261016/verification.json` 与 `camera_preview.png`。

## 驱动变更与兼容

相机限频改为高精度、累计相位的源驱动门限，修正整数毫秒舍入使 30 Hz 意外减半的问题。相机与 C16 没有动态回调的启动参数标为只读，防止参数服务器数值改变而实际管道不变。

组合导航新增只读接收 profile、串口设备/波特率、IMU/GNSS 各自 ROS 输出频率及 frame 参数。输出频率默认 0，保持原先逐源帧输出；教学配置显式设置频率。串口接收与 ROS executor 并行，串口超时不再将未读取的字节送入解析器，增加 payload 长度保护。相同源包派生消息使用同一主机接收时间戳；这不是硬件采样或 GNSS 授时时间证明。GNSS 专有定位状态映射仍需按实机协议核实。

## 实机待验

硬件能力入口提供 camera / C16 / navigation 候选适配描述，但所有硬件写入仍关闭。仅设置课程 `hardware.enabled=true` 不能绕过部署验收。需要在目标机完成独占驱动监督、真实来源与 generation 证据、受控重启、基线恢复读回后，才能启用实机。相机完整 Jetson/VPI 包未在 x86 编译；这里只验证可独立构建的限频逻辑。六路 WebRTC 不属于本次交付。

## 复现

```bash
source /opt/ros/humble/setup.bash
cd autonomous_teaching_platform/backend
RUN_SENSOR_CONFIG_ROS2=1 /usr/bin/python3 -m pytest tests/test_sensor_config_runtime.py -q --basetemp /tmp/exp02-runtime-pytest
```

导航伪终端测试需先构建 `serial`、`navi_gps_ros2_driver` 并 source 对应 install，随后执行 `tests/ros_exp02_navigation_probe.py <编译后的驱动路径> <结果JSON路径>`。该脚本只打开自行创建的 `/dev/pts/*`，不会访问实际 `/dev/ttyTHS1`。
