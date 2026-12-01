# EXP08 离线验收记录 · 2026-10-23

## 验收范围与结论

本机 X86 / RTX 3060 Laptop 6 GB，真实 KITTI 图像、点云、标定、OXTS 位姿和跟踪标签；真实 YOLO26n、CenterPoint Tiny 及提取的 Autoware 融合/跟踪/预测算法。离线边推理边显示、学生调参至教师复核闭环已验证。

ROS2 在线数据源接口已预留但尚未启用，未接入真实相机/雷达，也未验证 Jetson/GMSL。页面和报告均标注离线范围。合成运动测试只验证计算和状态行为，不证明真实场景泛化能力。

## 数据与源码

- 固定练习 154 帧、验收 200 帧，共 354 组，约 921.6 MiB；材料清单 SHA256 `032e8863bbbdf5b6e59aa205db4b3edbc1a45de6731403e04b43d21f76d6a552`。
- 原始文件经逐文件哈希校验。取样脚本只按 Range 提取指定 ZIP 条目，配置准备上限 2 GiB。
- `fusion_ws/sources.json` 保存上游源版本和文件哈希；重新在临时目录执行提取脚本后，每一个教学跟踪器源文件与当前副本字节一致。
- 上游 Autoware 三个相关包 `git diff --name-only` 为空；算法适配均位于独立教学工作空间。
- 已编译通过。参考课程为 `exp08-2026.10-stream-v1`，指标实现为 `exp08-metrics-v1`。

## 实测参考，不调整门槛

参考完整运行：`data/perception/jobs/exp08-reference-v1/`。课程发布记录：`data/perception/fusion/preset/release.json`。

- 图像类别宏 F1：0.688578。
- 融合类别宏 BEV F1：0.595600；汽车 0.831650，行人 0.359551。
- IDF1：0.714286；ID 切换 4 次，中断 9 次。
- 固定 3 秒 ADE 3.201512 m，FDE 7.821596 m；预测覆盖率 61.03%。
- 166 / 272 个完整未来起点参与预测评价；6 条有效轨迹，其中 4 条移动轨迹。

行人召回和恒速度预测仍有明显局限，报告保留了实际误差和漏检，不把融合解释为必然提升精度。计分为课程固定参考的相对比例，非官方 KITTI 成绩。

## 学生—教师真实流程

专用演示会话 #9；报告、分析与教师意见明确写明“系统验收演示，不代表学生作业”。

默认方案及四项隔离参数变更均处理完整 154 帧，保存同帧 A/B 和观察。最终组合参数在 200 帧独立验收上得到：

- 图像 F1 0.7035，融合 BEV F1 0.5124，IDF1 0.6702。
- ADE 3.721 m，FDE 9.060 m，覆盖率 51.10%。
- 自动成绩 96.35 / 100，验收完成且通过。正式评分从本次保存的完整输出重新计算。

使用实际公共 API 提交、重复提交、教师复核、重新复核和生成报告。重复提交返回同一个提交 #2；原报告仍可访问。最新报告为 V4（报告 #7），HTML/PDF 均成功生成，六页已渲染检查，包含真实代表帧、分类别结果、参数、中文答案、证据 ID 和教师意见。

提交后写请求被拒绝。关联补做 #10 保存 `EXP08_RETAKE_OF`，父实验 #9、父提交 #2；重复补做调用返回同一未完成记录。完整结果下载包含 200 帧真实输出和模型身份，移除服务器资源路径。

机器记录：`acceptance/exp08-offline.json`。

## 边推理边显示与性能

在五次完整任务中，WebSocket 客户端分别在任务结束前收到 114、124、121、126、130 个完整同步帧。观察从第 0/1 帧开始，任务仍 RUNNING 时即可显示，证明不是只在最后加载结果。一个未 ACK 帧的限流会使显示跳到最新帧；后台仍完整计算全部 154/200 帧，逐帧结果全部留存。

正式验收去除首次冷启动的 199 个未命中缓存帧，单帧耗时中位数 87.02 ms，P95 94.30 ms。首次模型加载和初始化另有等待，不能用热运行数值代替端到端首帧延迟。GPU 总已用显存观测峰值 1571 MiB；该测量不是显存上限承诺。

前台内置浏览器观察到约 125–132 渲染 FPS；原始片段时间轴 10 Hz，新帧处理速度和渲染速度分开显示。检测缓存命中也明确标注。后台/被遮挡的浏览器曾出现约 1 FPS，前台可恢复，不据此承诺后台标签页刷新率。

1920、1366、768 CSS 像素宽度均无水平溢出；768 下双视图上下排列，正文 16 px、辅助 14 px。已恢复临时视口设置。切帧的图片解码、点云提交和原生 ID 联动另有单元测试。

## 正确性和反例

- 真实原生跟踪器的合成 71 帧测试：自车 2 m/s，世界静止目标最大速度 0 m/s；两个运动目标速度与已知 2 m/s 一致，交汇保持 ID，0.2 秒遮挡后延续 ID。
- 原生预测核旋转速度后，3 秒终点与解析解一致。41 帧双类别测试只有 22 个完整 3 秒起点，尾部不算零误差；正确预测误差近零，故意静止预测 ADE 1.55 m、FDE 3 m，缩短为 1 秒则覆盖率归零。
- 发布参考时验证空输出、每帧更换 ID、错误关联、静止预测四类反例均不达标。
- 另跑实际 200 帧高阈值方案：YOLO 与 CenterPoint 阈值 0.9。图像 F1 0.014663，融合/跟踪/预测质量比均归零，不能通过。该反例使用实际模型，不只是修改评分输入。
- 请求越权、旧版本、伪造指标、材料改动、A/B 帧集合混用、上游同时变化、相同参数重复对比、取消后的迟到完成及缺帧输出被拒绝。

记录：`acceptance/exp08-native.json`、`acceptance/exp08-high-threshold.json`。

## 终态与恢复

真实任务产生 3 帧后取消，终态 CANCELLED；另一个任务产生 4 帧后停止工作进程，终态 INTERRUPTED，重启新工作进程后成功跑完新 154 帧任务。两次中止均无 PerceptionRun、无正式验收成绩。任务记录、错误原因和受权限控制的最后 64 KiB 日志在页面可查看。

超时、磁盘满、GPU 异常退出通过独立任务消费者故障注入测试，不发布半成品。实际 GPU 测试未人为耗尽全部显存。服务异常遗留任务恢复和跨学生访问另有数据库/接口测试。

记录：`acceptance/exp08-cancel-restart.json`。

## 回归与复现

完整后台回归在加载 ROS、Kalibr 及启用 EXP02 ROS 验证后：**247 passed，0 skipped**。后续 EXP08 目标回归 **15 passed**（含日志权限、质量不合格留档与提交前材料篡改检查）；前端 **157 tests / 29 files** 通过，类型检查及生产构建通过。包含 EXP01/02/03/04/05/06/07 既有测试。没有改动原 C++ 工作台普通模式源码。

```bash
# 平台根目录。独立 ROS 测试环境；不将受控发布视为实车采集。
source /opt/ros/humble/setup.bash
source /home/wk/autoware/install/setup.bash
source /home/wk/wk/cali_tools/kalibr-master/install/setup.bash
source ros2_ws/install/setup.bash
RUN_EXP02_ROS=1 RUN_SENSOR_CONFIG_ROS2=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
PYTHONPATH="$PWD/.venv/lib/python3.10/site-packages:$PWD/backend:/usr/lib/python3/dist-packages:/home/wk/wk/cali_tools/kalibr-master/aslam_offline_calibration/kalibr/python:$PYTHONPATH" \
.venv/bin/python -m pytest backend/tests -q -o addopts= --disable-warnings -rs
npm --prefix frontend run test
npm --prefix frontend run build
```

原生运动验收：加载 Humble、Autoware 和 `fusion_ws/install/setup.bash`，使用系统 Python 执行 `scripts/accept_exp08_native.py`，ROS_DOMAIN_ID=88、ROS_LOCALHOST_ONLY=1。

完整流程脚本 `scripts/accept_exp08_offline.py --session <专用演示会话>` 会实际运行、提交并教师复核，不应指向学生真实作业。取消/重启脚本 `scripts/accept_exp08_recovery.py --session <专用未提交演示会话>` 会停止正在处理该会话的感知工作进程。两者均使用现有认证 API。
