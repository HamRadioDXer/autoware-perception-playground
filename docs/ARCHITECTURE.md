# 架构与信任边界

```text
Browser (student/teacher)
      │ typed REST + authenticated WebSocket
      ▼
FastAPI ─── SQLAlchemy ─── PostgreSQL / SQLite(single-car)
      │          │
      │          └── immutable evidence, audit, submission, report versions
      ▼
ROS bridge reads signed/local agent snapshots and controlled job status
      │
      ├── teaching_sensor_agent (ROS 2 data/diagnostic subscriptions, timeout, quality)
      ├── teaching_io_bridge (read-only hardware adapter → CAN Frame / interface diagnostics)
      ├── teaching_bag_manager (fixed configured topics, MCAP)
      └── teaching_preview_gateway (low-rate teaching preview)
```

前端按钮只发起动作，永远不直接写步骤完成状态。服务端只在 Evidence 满足规则时推进状态。
Agent 只消费现有厂商/Autoware Driver 的标准消息，不承担硬件协议解包。

## 配置事实源

- `vehicle.yaml`：车辆、必选设备和拓扑
- `topics.yaml`：运行时 Topic、类型、频率、超时、网络/串口/时间模式
- `exp01.yaml`：步骤、问题、采集白名单、评分规则
- `sensors.yaml`：Agent 对外 contract 和安全开关

后端与 ROS 2 节点都读取这些文件。启动时类型不符或 Topic 缺失只产生可解释的
`UNKNOWN/FAIL`，绝不自动改为在线。

## 状态与证据

```text
CREATED → READY → RUNNING → SUBMITTABLE → VALIDATING
                                          ├─ failure → VALIDATION_FAILED
                                          └─ success → SUBMITTED → GRADED → REPORT_READY
```

证据保留每次检查结果，包括失败与后续恢复。提交快照引用当次 Evidence、有效 Capture、答案、
评分逐项理由和审计记录。教师复核只创建新报告版本，不覆盖原自动分或原报告。

## 已知现场集成点

- 当前 Autoware sample sensing 中 Camera/GNSS include 被注释，不能把代码完成等同于实车接通。
- 当前相机驱动构建缺 GStreamer 开发依赖且机器无 `/dev/video*`。
- LiDAR 实际输出为 `concatenated/pointcloud`，不同于方案示例的 `pointcloud_raw`。
- GNSS 原始驱动发布 `/rtk_nav_fix_data`；启用的 launch 可能再映射为 `/sensing/gnss/fixed`。

这些差异由配置吸收；最终验收仍须在目标车上启动全部 Driver 后执行。


## EXP01 统一 ROS 2 输入

相机、LiDAR、IMU、GNSS 和 CAN 全部以 ROS 2 数据话题进入监测节点；网口与串口
通过 `/teaching/diagnostics/interfaces` 的 `diagnostic_msgs/msg/DiagnosticArray` 输入。
`teaching_sensor_agent` 不直接读取 Linux 设备。独立 `teaching_io_bridge_node` 负责把
底层 CAN 接收、网口/IP 与串口设备检查转换为 ROS 2 消息；已有车端 ROS 驱动可以替代它。
CAN 检查与 Bag 录制使用同一 `/from_can_bus` 消息源。消息来源、设备标识、配置和时效
均需匹配，话题存在但无消息不通过。页面继续通过后台 HTTP/WebSocket 获得核验状态，
报告保留每次检查时冻结的消息证据；本次调整不改写历史提交。
