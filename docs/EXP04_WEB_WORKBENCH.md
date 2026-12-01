# EXP04 Web / Qt 双入口使用与部署（2026-10-02）

## 学生入口

运行 `ATP_START_ROS=false ./scripts/start_platform.sh` 后，打开 `http://127.0.0.1:5173`。
学生账号 `student01 / Student01!`，教师账号 `teacher01 / Teacher01!`（当前开发环境）。
EXP04 默认进入 Web 工作台，当前演示记录为 `/experiments/exp04/sessions/2`。
此记录已有真实 Bag 和本次 Web 求解结果，保留未提交，方便继续操作。

1. 参数配置：核对 AprilGrid 7×7、0.08 m、间距比 0.3、pinhole-radtan。保存配置后后台与冻结课程核对。
2. 数据准备：选择 Bag 目录，或同时选择 `metadata.yaml` 与所有 `.db3`/`.mcap` 文件。
   上传使用原生文件流，显示进度，可取消；失败可重新导入。选择后台枚举的图像流，再检测角点。
   相机连接在教学机，通过“教学机相机”查看预览；原始尺寸符合课程且图像新鲜时可开始采集。
3. 样本精选：可筛选训练候选、已精选、验证保留和检测失败。左右键切帧，A 加入/移除；
   点击缩略图和时间轴定位，支持播放、角点开关和原图缩放。验证帧禁选，草稿允许 0–80 张。
   九宫格、远近和倾斜合计 16 类提示只描述样本多样性；模糊度不直接扣分。
4. 标定验证：至少 30 张有效训练帧才可正式求解。后台固化精选，用 Kalibr 求解，固定内参做独立验证。
   排队、运行阶段、完成、失败、取消和超时分别显示。误差条点击后定位明确帧 ID 的原图；
   内参、畸变、产物下载和评分细节在“答题提交”页查看。
5. 答题提交：保存 5 道客观题与综合分析，确认验收完成后提交。质量不合格但材料完整允许留档。
   提交冻结材料、运行、答案和评分；补做建立关联新记录。教师从详情页“查看单目标定图像与结果”查看图像，
   在原教师详情页填写复核理由；原始自动分和历次报告保留。

1920/1366 使用宽屏三栏，操作区和结果区可收起；768 使用纵向布局。中央支持专注视图。

## 两端接续

同一实验只有一个有效编辑端，租约有效期 60 秒、每 20 秒续期。另一端可以看图和结果，不能修改、启动任务或提交。
Web 和 Qt 保存的是同一份精选草稿，不需要重新导入，也不用凑满 30 张才能换端。

- Web → Qt：教学机本机点击“切换至教学机客户端”，先保存草稿并释放编辑权，再通过现有一次性凭证免登打开 Qt。
- Qt → Web：在 Qt 点击“保存并释放编辑权（回到 Web）”，Web 点击“领取编辑权”，加载服务器保存的状态。
- Web → 另一网页：先保存并释放，另一页再领取。仅保存仍保留当前编辑权。
- 刷新或异常退出：后台任务继续运行。页面重新加载保存过的草稿；异常退出的编辑权最多 60 秒过期。
  未完成同步的临时修改以页面提示为准。正常关闭采用尽力保存/释放，浏览器强制退出不能保证最后一个按键落盘。
- 版本冲突：保留当前页面的本地草稿，显示冲突；重新领取后可检查再保存，或显式“载入服务器草稿”。
  不会静默覆盖另一端数据。精选或数据集变更后必须重新标定，不能提交旧结果。

答题使用已有“保存答案”按钮；换端前保存答案。配置使用“核对并保存配置”。精选草稿自动保存。
Qt 普通工作台和三维高级分析保留。局域网远程学生不需要安装或再次登录 Qt。

## 升级与迁移

平台后端、新 Web 和配套 Qt 一起部署。旧教学客户端不携带编辑令牌，写请求会提示升级。
迁移 `0006_calibration_workspace` 新增 `calibration_workspaces`，旧会话首次读取时从当前精选证据初始化。
不重算、不重写历史成绩。当前数据库已备份到 `data/backups/before-exp04-web-0006.db` 并升级到 0006。

在无正在运行的实验任务时升级（当前目录为平台根目录）：

```bash
./scripts/stop_platform.sh
# 先使用 SQLite backup 或数据库工具备份实际数据库及材料目录。
set -a
source .env
set +a
PYTHONPATH=backend .venv/bin/python -m alembic -c backend/alembic.ini upgrade head
npm --prefix frontend run build

source /opt/ros/humble/setup.bash
source /home/wk/wk/cali_tools/kalibr-master/install/setup.bash
cmake --build /home/wk/wk/cali_tools/kalibr-master/build/kalibr_teaching_cpp --parallel 2
cmake --install /home/wk/wk/cali_tools/kalibr-master/build/kalibr_teaching_cpp
colcon build --base-paths ros2_ws/src --build-base ros2_ws/build --install-base ros2_ws/install \
  --packages-up-to teaching_preview_gateway
ATP_START_ROS=false ./scripts/start_platform.sh
```

首次搭建环境与 Kalibr 依赖见 [原部署说明](EXP04_IMPLEMENTATION.md)。不能只发布新 Web 却保留旧后台/Qt。
后台与 worker 使用同一数据库、规则目录和 `APP_DATA_ROOT`。共享的重任务队列保持原有并发限制。

## 独立相机预览与在线采集

`configs/exp04.yaml` 中 `cameras` 定义受控相机 ID、话题和 Image/CompressedImage 类型。
变更时更新课程版本，新会话领取新配置；已有会话保持冻结配置。若映射与冻结规则不一致，预览给出明确提示。

`scripts/start_calibration_preview.sh` 生成 EXP04 专用网关配置，关闭六路相机数量限制，最高 5 FPS，
输出至 `APP_DATA_ROOT/calibration/previews/`，状态话题为 `/teaching/exp04/previews/status`。
每张 JPEG 配套保存原始宽高，后台按图像/尺寸记录的新鲜度检查 ONLINE、STALE、INVALID、UNKNOWN。
预览缩小不改变计分分辨率；录制保持原始 Image/CompressedImage 数据。

`start_platform.sh` 在启动 calibration worker 时自动启动该预览实例；
可通过 `ATP_START_CALIBRATION_PREVIEW=false` 跳过预览。`stop_platform.sh` 会一并停止。
独立长期服务模板为 `deploy/systemd/teaching-calibration-preview.service`。
它不会启动相机驱动，驱动需由教学机 ROS 配置提供。预览不占用标定重任务槽位。

没有相机时，页面提示无图像、开始采集禁用；服务端直接创建的无消息任务会超时失败。
停止并保存等待 Bag metadata 完成；取消、低磁盘空间、断流、尺寸错误和重启中断不生成可提交的完整标定结果。
**目前验证的是历史 Bag 和隔离 ROS 受控发布，尚未完成真实车辆相机现场采集。**

## 局域网同源入口

开发课堂预览：学生访问 `http://教学机局域网IP:5173`。Vite 监听 0.0.0.0，`/api` 与 `/ws` 同源转发到教学机。
构建时不要设置指向 `127.0.0.1` 的 `VITE_API_BASE_URL`/`VITE_WS_BASE_URL`；默认相对路径即可。
后端继续监听教学机 `127.0.0.1:8000`，学生无需访问 API 端口。

稳定部署使用已提供的 `deploy/nginx/teaching-platform.conf`：调整前端 dist 的实际路径，安装 nginx 配置后
检查 `nginx -t` 并由部署管理员启用。示例包含大文件上传流式转发、600 秒无活动超时、SPA 回退和 WebSocket。
代理覆盖 `X-Forwarded-For` 为真实来访地址，后端结合网络来源拒绝远程拉起教学机桌面。
课堂网络需要允许学生到教学机统一 Web 端口；本次没有更改主机防火墙或发布公网服务。

`APP_WORKBENCH_LAUNCH_ENABLED=true` 仅在有图形桌面的教学机启用，保留本机一键免登 Qt。
图像、缩略图、预览与产物继续要求登录及实验归属校验，URL 不携带账号或编辑令牌。

## 复验

```bash
# API / 实验流程回归（不加载 ROS 的环境会明确跳过 ROS runtime 部分）
PYTHONPATH=backend PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/python -m pytest backend/tests tests/acceptance
npm --prefix frontend test
npm --prefix frontend run build

# ROS 与数值单独复验，加载平台预览共享库和 Kalibr
source /opt/ros/humble/setup.bash
source /home/wk/wk/cali_tools/kalibr-master/install/setup.bash
source ros2_ws/install/setup.bash
PYTHONPATH="backend:$PYTHONPATH" PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/python - <<'PY'
import sys, pytest
sys.path.append('/usr/lib/python3/dist-packages')
raise SystemExit(pytest.main(['-q','-rs','backend/tests/test_calibration_runtime.py','backend/tests/test_calibration_preview.py']))
PY
QT_QPA_PLATFORM=offscreen ctest --test-dir /home/wk/wk/cali_tools/kalibr-master/build/kalibr_teaching_cpp --output-on-failure

# 真实 Bag + 原生 Qt 接续 + Web 公共接口提交/教师复核；隔离 DB，不替演示学生提交
.venv/bin/python scripts/verify_exp04_real_bag.py --bag /home/wk/123/rosbag2_curated --output /tmp/exp04-web-recheck
```

接口及版本错误码见 [EXP04 合同](EXP04_CONTRACT.md)。实测数值、截图与验证边界见 [本次验收记录](EXP04_WEB_ACCEPTANCE_2026-10-02.md)。

## 结果图表（2026-10-03）

“标定验证”下提供误差分布、极角分析、方位角分析、逐帧误差、相机参数五个页签。
极角和方位角直接读取同一次 Kalibr `report-data.json` 的 `polar_error`、
`azimuthal_error`；角度曲线按角度排序，两张观测数直方图按 Qt `PlotCanvas`
的 30 个分箱算法统计全部观测。角度指角点射线方向，不是标定板姿态角。

训练与独立验证残差直方图采用共同的 30 个等宽区间，支持角点数或组内占比，
展示完整残差的中位数、P95、最大值。`/jobs/{job_id}/plots` 校验报告材料哈希与
会话权限后计算统计；不写入成绩、不重新求解。曲线和散点最多显示 3,000 个样本，
覆盖整份报告并保留最大残差。散点默认显示 ±3 px 范围；超界样本数量会明确提示，
“查看完整范围”展开完整坐标范围。历史报告缺少角度或验证逐点残差时显示缺失原因，
不从 RMS 编造分布。查看结果图时暂停审帧播放，隐藏缩略图和时间轴以增加图表空间。

复核记录：`data/verification/exp04-chart-statistics-20261003.json`。
本机真实报告的两组角度直方图均包含 7,593 个观测，与 C++ 逐箱计数一致；
独立验证分布包含 3,512 个角点。本次不改变求解结果或冻结评分规则。
