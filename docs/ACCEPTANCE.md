# 实验 1 验收手册

自动测试覆盖状态机、频率/超时、证据评分、Bag 校验、提交幂等、报告版本和权限。硬件行为仍需
在目标教学车执行以下半自动场景，Evidence ID、Session ID、日志时间和报告版本都应记录到验收单。

| ID | 操作 | 必须观察到的结果 |
|---|---|---|
| TC-EXP01-001 | 正常发布前视相机后执行通信检查 | online=true、FPS、绿色、CONNECTIVITY Evidence |
| TC-EXP01-002 | 拔掉前视相机并等待超过 timeout | 5秒内离线、扣分、告警日志、失败 Evidence |
| TC-EXP01-003 | 仅创建 LiDAR publisher 而不发数据 | Topic 存在但数据超时，不能判在线 |
| TC-EXP01-004 | IMU 从 100Hz 降到 10Hz | online 但 WARNING/FAIL，频率项扣分 |
| TC-EXP01-005 | GNSS 设 connectivity 且无 FIX | 有持续消息则连接通过，并解释“不影响连接项” |
| TC-EXP01-006 | 受控地把 can0 置 DOWN | Agent 红色 FAIL 且原因明确；平台无发送入口 |
| TC-EXP01-007 | mock 多传感器偏差 3ms | 同步优秀且满分 |
| TC-EXP01-008 | mock 偏差 50ms | Step3 不完成并提示时钟/PTP；默认阻止提交 |
| TC-EXP01-009 | 全 Topic 正常采集 10 秒 | MCAP 可读、≥9秒、Topic/消息数/抽样内容全部 PASS |
| TC-EXP01-010 | 复制 fixture 后截断 MCAP | CORRUPTED_BAG，不能作为有效 Capture |
| TC-EXP01-011 | 采集中关闭 IMU | PARTIAL/FAIL，采集项扣分 |
| TC-EXP01-012 | 并发/连续提交两次 | 唯一 Submission，响应 ID 一致 |
| TC-EXP01-013 | 提交后调用答案更新 | 409/只读，原快照 Hash 不变 |
| TC-EXP01-014 | 正常提交 | 目标30秒内 HTML/PDF Ready，包含真实证据与评分 |
| TC-EXP01-015 | 教师以理由把86改为88 | Audit Log、新报告版本，旧版本仍可读 |

## 验收前预检

```bash
source /opt/ros/humble/setup.bash
./scripts/check_ros_topics.sh
ros2 topic echo /teaching/diagnostics/sensors --once
curl -fsS http://localhost:8000/health
```

`check_ros_topics.sh` 的任一必需项缺失都必须在验收记录中解释并修复，不能用 demo snapshot 替代。

## 安全注意

- TC-006 只能由有权限的工程师在静止、急停有效的车辆上执行。
- 不在实验 1 发送 CAN 帧或控制命令。
- 损坏 Bag 测试只能操作复制到临时目录的 fixture，不操作学生原始数据。
- 断电/拔线测试按硬件厂商流程执行，不能热插拔不支持的接口。

