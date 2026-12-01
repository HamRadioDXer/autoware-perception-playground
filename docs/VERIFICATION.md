# 实验 1 软件验证记录

验证日期：2026-08-12（Asia/Shanghai）  
实施依据：`自动驾驶实验教学考核平台_实验1_CODEX_Full_Implementation_Plan_V3_完整实施版.md`

本记录区分“软件和接口契约已验证”与“目标教学车实物已验证”。缺少真实设备时，平台保持
`UNKNOWN`，自动测试不会伪造传感器在线状态。

## 自动验证结果

| 范围 | 验证命令/场景 | 结果 |
|---|---|---|
| Backend | `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 pytest -q backend/tests tests/acceptance` | 15 passed |
| Backend E2E | 登录/RBAC、Session、Evidence、Capture 文件契约、SHA-256、评分、幂等提交、冻结、HTML/PDF、教师复核/报告版本/Audit | 1 passed；16.14s |
| OpenAPI | 从应用实例生成 schema | 34 paths / 35 schemas |
| Alembic | 全新 SQLite 数据库 `upgrade head` + `current` + `check` | `0001 (head)`；No new upgrade operations detected |
| Frontend 类型检查 | `npm run typecheck` | exit 0 |
| Frontend 单元测试 | `npm test -- --run` | 7 files / 20 tests passed |
| Frontend 生产构建 | Docker Node 22 构建阶段执行 `vue-tsc -b && vite build` | 2289 modules transformed；build passed |
| Frontend 依赖审计 | Docker 构建阶段 `npm ci` | 0 vulnerabilities |
| ROS 2 clean build | 全新 `/tmp/atp-final-build`、`/tmp/atp-final-install` 构建四个包 | 4 packages finished；exit 0 |
| ROS 2 tests | 四包全量测试后运行 `colcon test-result --verbose` | 33 tests，0 errors，0 failures，0 skipped |
| Compose | `docker compose config -q`；构建 Backend/Frontend 镜像 | 配置及两个镜像构建通过 |
| 生产栈冒烟 | 隔离 Compose 项目启动 PostgreSQL + Backend | PostgreSQL 迁移到 `0001`；`/health` 200；管理员引导和登录通过 |
| systemd | 验证三个车端 service unit | unit 校验 exit 0 |

生产栈冒烟时，健康接口返回的设备状态为：

```json
{
  "status": "ok",
  "database": "ok",
  "sensor_agent": "unknown",
  "sensor_agent_reason": "AGENT_SNAPSHOT_MISSING",
  "version": "0.1.0"
}
```

这证明 Web 服务不会把 Agent 缺失误报为在线。隔离验证使用的容器、网络、数据库卷和空运行目录
已经清理，没有修改学生数据。

## ROS 2 最终复现命令

```bash
source /opt/ros/humble/setup.bash
env CCACHE_DIR=/tmp/atp-final-ccache \
    CCACHE_TEMPDIR=/tmp/atp-final-ccache-tmp \
  colcon --log-base /tmp/atp-final-log build \
    --base-paths ros2_ws/src \
    --build-base /tmp/atp-final-build \
    --install-base /tmp/atp-final-install \
    --symlink-install \
    --packages-select teaching_interfaces teaching_sensor_agent \
      teaching_bag_manager teaching_preview_gateway

source /tmp/atp-final-install/setup.bash
env CCACHE_DIR=/tmp/atp-final-ccache \
    CCACHE_TEMPDIR=/tmp/atp-final-ccache-tmp \
    ROS_LOG_DIR=/tmp/atp-final-ros-log \
  colcon --log-base /tmp/atp-final-log test \
    --base-paths ros2_ws/src \
    --build-base /tmp/atp-final-build \
    --install-base /tmp/atp-final-install \
    --packages-select teaching_interfaces teaching_sensor_agent \
      teaching_bag_manager teaching_preview_gateway \
    --return-code-on-test-failure

colcon test-result --test-result-base /tmp/atp-final-build --verbose
```

最终输出：

```text
Summary: 33 tests, 0 errors, 0 failures, 0 skipped
```

## 实车验收边界

当前主机未发现 `/dev/video*`，并且不存在 `can0`；仓库盘点结果还表明当前 bringup 未启用相机和
GNSS。因此，V3 Definition of Done 中要求真实教学车执行的 `TC-EXP01-001` 至
`TC-EXP01-015` 不能在这台无完整传感器的主机上声明通过。

上车后必须按 [ACCEPTANCE.md](ACCEPTANCE.md) 完成 15 项测试，重点保留以下证据：

1. 六路相机、LiDAR、IMU、GNSS/RTK、CAN 的真实断线与恢复；
2. 多传感器时间戳偏差的实际测量；
3. 真实 10 秒 MCAP 的可读性、Topic、消息数、时长与抽样内容；
4. 并发提交、提交后只读、正式 PDF 和教师改分后的报告版本/Audit Log。

只有上述实车测试全部通过，才能依据原计划把“实验 1”项目状态标记为完整 `DONE`。
