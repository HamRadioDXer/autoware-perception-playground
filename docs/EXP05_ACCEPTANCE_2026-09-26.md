# EXP05 验收记录 · 2026-09-26

软件流程已运行并核验。当前课程已切换为 **离线 Bag 验收**。**真实旧数据训练复算已完成；同一设备第二真实场景尚未补充。**
下面的合成验证与 ROS 模拟采集不代表硬件验收通过。离线规则版本为 `exp05-2026.09-offline-v1`，
评分阈值沿用原 `exp05-2026.09-v1`，未为数据放宽。

## 真实旧数据

输入为 FAST 工作区 `config/camera4` 和 `/home/wk/Downloads/calib_image44444.png`。
原文件不变，复验使用副本。123 条 Livox 消息，约 12.199 秒。

- 指定标签检测到 1、2、3、4，LiDAR 实测圆心 4 个。
- 训练三维 RMSE **5.500558 mm**，最大圆心残差 **8.054163 mm**。
- 雷达六条间距几何 RMSE **8.341564 mm**，最大 **12.951333 mm**。
- 原报告 `camera4/calibration_report/report.yaml` 的 RMSE 约 0.0055 m，与复算一致。
- 外部配图没有图像序列，点云半段不足四圆心；两项稳定性显示 UNKNOWN，未伪装成已验证。
- 缺少另一组同相机、同安装、不同板位的真实独立数据，未出具完整真实 EXP05 通过成绩。

机器可读记录：`data/verification/exp05-20260926/real-final/acceptance.json`。
教学平台演示学生会话 #3 已导入该真实求解场景，验证场景为空，未提交。

离线规则已在该现有会话上复验：API 明确返回 `acceptance_mode=offline_bag` 与
`live_capture_enabled=false`；请求采集得到 HTTP 422 / `LIVE_CAPTURE_DISABLED`，原求解场景保持 READY。
原生工作台显示离线 Bag 说明且不显示采集控件。记录：
`data/verification/exp05-20260926/offline-bag-mode.json`；截图：
`data/verification/exp05-20260926/screenshots/exp05-offline-bag-workbench.png`。

## 已知外参合成数据的完整流程

由 `generate_exp05_fixture.py` 生成已知刚体外参、真实畸变模型下的 ArUco 图像和反光圆环点云。
求解数据使用 SQLite3 + Image，独立验证使用 MCAP + CompressedImage。
两场景分别经公共上传 API、持久化任务、真实 ROS 解码、C++ 检测/求解、后台固定参数验证，未注入客户端分数。

- 训练 RMSE **0.133865 mm**。
- 验证 RMSE **3.696284 mm**，最大残差 **4.395097 mm**。
- 与生成真值比较：外参平移误差 **0.018966 m**、旋转误差 **0.290984°**。
- 满足当前教学门槛，正确作答后的自动分为 100；不等同于外参完全没有误差。
- 学生保存答案、幂等提交、HTML/PDF 报告、教师调整至 96 分并保留自动分、报告 V1/V2、原报告不变、提交只读、关联补做均通过。
- 报告渲染成 5 页 A4，已逐页检查中文、检测图、投影图、残差表、评分表、教师意见和 SHA256，无重叠或文字裁切。

记录：`data/verification/exp05-20260926/pipeline-final/acceptance.json`。
示例报告：同目录 `data/reports/submission_1/v2/report.html` / `report.pdf`。
使用隔离数据库，未混入在用平台的学生成绩。

## 暂停启用的采集链路

当前 `exp05-2026.09-offline-v1` 设置 `acceptance_mode: offline_bag`、`live_capture_enabled: false`；工作台隐藏采集入口，
后台也拒绝创建采集任务。以下内容仅是对保留代码路径的合成软件回归，不属于当前学生验收流程。

`verify_exp05_capture.py` 会复制一份隔离规则并显式开启 hybrid 模式，再在独立 ROS domain 中发布合成的原分辨率 Image 和 Livox CustomMsg。
空录制得到 FAILED 和“camera 消息中断或没有数据，请检查传感器”。
随后 6 秒模拟录制保存 **15 帧图像、46 条 LiDAR 消息**；metadata 落盘，生成预览、自动场景检测 READY。
两项板位稳定性均 VERIFIED。循环发布相同点云验证了“分半独立去重”不会丢弃整个后半段。
记录：`data/verification/exp05-20260926/capture-final/acceptance.json`。

真实相机与 LiDAR 当前不在 ROS 图中，这不影响离线 Bag 导入、求解、评分和提交。
未来启用采集时仍必须新建规则版本，核对课程话题、实际分辨率、固定内参和安装朝向，
各采一个静止场景，实测预览、停止保存、断流和正式独立验证。硬件采集状态 **PENDING_CONNECTED_SENSORS**。

## 回归与边界

- 后端完整基础环境：68 passed，6 skipped。跳过的是需 ROS/特定工作区环境的 runtime 测试，另行执行如下。
- 原 EXP01 学生到教师端到端及配置契约：4 passed。
- EXP04 数值及 ROS runtime：20 passed，包含 AprilGrid 数据及隔离采集的停止、取消、无数据路径。
- EXP05 ROS 点云字段：5 passed，覆盖整数强度、大小端、带行填充的组织点云、非法字段、截断数据。
- 前端：46 passed；TypeScript 检查及生产构建通过。
- FAST 原普通模式：21 passed；新增教学模式：7 passed。覆盖单次登录后无密码框、未保存答案、停止/取消入口、提交只读、窗口尺寸、令牌清理、隐藏旧参数控件的生命周期。
- 原生工作台另对已完成的真实 API/worker 合成记录执行显示联调：参数矩阵、图像、点云、训练指标、自动 100 分/教师 96 分和提交后只读均正常。记录在 `pipeline-final/native-acceptance.json`，截图为 `pipeline-final/native-result.png`；该测试窗口已关闭。
- EXP05 后端覆盖：固定外参验证及扰动、非法外参、评分伪造、错误归属、重复图像/点云、板位不足、参数变更、材料/产物哈希变化、冻结规则、低磁盘、取消、超时、重启中断、幂等提交、不合格留档、教师改分理由和报告历史、补做、一次性凭证重放。
- C++ 教学入口构建通过，使用双精度 SVD 保持旋转矩阵正交；原普通模式执行入口保留。
- 本机 Alembic 从 0003 升级到 0004，EXP01 #1 与 EXP04 #2 保留；API、worker、Web 与 EXP05 原生窗口已启动。

## 复验命令

平台根目录下运行后端测试；用 append 引入系统数值库，避免系统 pytest 遮蔽 venv pytest：

```bash
PYTHONPATH=backend .venv/bin/python -c 'import sys; sys.path.append("/usr/lib/python3/dist-packages"); import pytest; raise SystemExit(pytest.main(["backend/tests", "-ra"]))'
npm --prefix frontend test
npm --prefix frontend run build
PYTHONPATH=backend .venv/bin/python -m pytest tests/acceptance -ra
```

ROS 专项：

```bash
source /opt/ros/humble/setup.bash
source /home/wk/wk/cali_tools/kalibr-master/install/setup.bash
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONPATH="backend:/home/wk/wk/cali_tools/kalibr-master/aslam_offline_calibration/kalibr/python:$PYTHONPATH" /usr/bin/python3 -m pytest backend/tests/test_calibration_runtime.py -ra
source /home/wk/wk/cali_tools/fast_cali2_tool/FAST-Calib2-main/install/setup.bash
PYTHONNOUSERSITE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONPATH="backend:/usr/lib/python3/dist-packages:$PYTHONPATH" /usr/bin/python3 -m pytest backend/tests/test_lidar_camera_runtime.py -q
```

端到端（输出目录必须是新目录）：

```bash
source /opt/ros/humble/setup.bash
source /home/wk/wk/cali_tools/fast_cali2_tool/FAST-Calib2-main/install/setup.bash
PYTHONNOUSERSITE=1 PYTHONPATH="/usr/lib/python3/dist-packages:$PYTHONPATH" /usr/bin/python3 scripts/generate_exp05_fixture.py /tmp/exp05-known-input
PYTHONPATH=backend .venv/bin/python scripts/verify_exp05_pipeline.py /tmp/exp05-known-input /tmp/exp05-api-check
PYTHONPATH=backend .venv/bin/python scripts/verify_exp05_capture.py /tmp/exp05-known-input /tmp/exp05-capture-check
.venv/bin/python scripts/verify_exp05_native.py /tmp/exp05-api-check

cd /home/wk/wk/cali_tools/fast_cali2_tool/FAST-Calib2-main
QT_QPA_PLATFORM=offscreen /usr/bin/python3 -B -m unittest discover -s tests -v
```

已有真实资料复算：加载上面的 ROS/FAST 环境后，设置
`FAST_CALIB_TEACHING_EXECUTABLE=/home/wk/wk/cali_tools/fast_cali2_tool/FAST-Calib2-main/install/fast_calib/lib/fast_calib/fast_calib_teaching`，
使用同样的系统 contrib Python 运行 `scripts/verify_exp05_real_data.py <新输出目录>`。
