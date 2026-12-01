# Kalibr Studio：C++ 单目相机标定工作台

本次升级仅针对 `kalibr_teaching_cpp`，不改旧 Python UI、相机–IMU UI 或 Kalibr 求解器。

原生界面截图：[浅色审帧工作台](docs/ui/workbench-review-light.png) · [深色审帧工作台](docs/ui/workbench-review.png) · [浅色结果概览](docs/ui/workbench-report-light.png) · [深色结果概览](docs/ui/workbench-report.png) · [三维位姿检查](docs/ui/workbench-3d.png)。

## 启动

关闭旧窗口后，从 Kalibr 仓库运行：

```bash
cd /home/wk/wk/cali_tools/kalibr-master
bash scripts/start_kalibr_teaching_cpp.sh
```

窗口标题应为 **Kalibr Studio · 单目相机标定工作台**。`start_kalibr_teaching.sh` 是旧 Python 版入口，并不是这个工作台。

## 操作流程

1. 点击顶部「打开数据」，选择包含 `metadata.yaml` 的 ROS2 Bag 目录。也可输入路径后回车。软件自动建立轻量索引并打开第一个受支持的图像话题；左栏可以切换话题。
2. 在「设置」核对 AprilGrid 行列、标签边长（米）、间距/边长比及相机模型。默认模型 `pinhole-radtan`；不要把鱼眼镜头的四个畸变系数当作 radtan。
3. 在「审帧」查看大图，用进度条或帧编号定位。滚轮缩放、拖动平移、双击或「适配」恢复完整图像，「1:1」按原始像素查看。
4. 「接受」保留图像，「跳过」前往下一帧。如果当前图像未检测，接受时先做 AprilGrid 检测。失败不会自动计入有效帧；只有明确点击「仍然保留此帧」才会收录，并标注为未通过，不增加姿态覆盖。
5. 右栏显示已选缩略图，点击可回看，支持 Ctrl/Shift 多选移除、撤销。恢复的帧按原始帧号排序，不会重复接受同一帧。
6. 参考左栏 16 类采集覆盖提示补足画面位置、距离和倾角。覆盖度只是采集多样性提示，不等于标定精度达标。
7. 点击「导出精选」，选择输出父目录。新建 `rosbag2_curated`；已有同名目录时使用带时间的名称，绝不直接删除已有目录。也可用左栏「追加到当前精选 Bag」按图像内容去重合并补拍帧。
8. 在「标定与报告」确认精选 Bag；也可「浏览」已有精选目录。点击顶部「开始标定」，确认后运行 Kalibr。显示真实运行阶段与耗时，不伪造百分比。
9. 标定结束默认展示 RMS、报告有效位姿数、分辨率、模型、内参与畸变系数。误差分析和三维检查各有视图选择器，原有五种分析图均保留。

快捷键（仅审帧页，输入框与弹窗中不触发）：`A` 接受、`Space` 跳过、`←` / `→` 切帧、`Delete` 移除已选缩略图、`Ctrl+Z` 撤销。播放按钮选中后颜色变深且显示「暂停」；每帧完成读取/检测后才安排下一帧，不积压播放请求。

顶部采用单行紧凑工具栏：「审帧／标定与报告」导航和主要操作集中排列，选中的页面按钮颜色变深。三栏标题对齐，精选帧数和采集覆盖放在图像预览标题旁。

右上角「视图」菜单可展开/收起「采集与参数」「已选帧」「运行日志」；已选帧开关仅在审帧页可用。窗口支持拖动分隔条，参数栏宽度限制在 240–340 逻辑像素；布局沿用独立的 `workbench_v2/layout` 设置，不修改旧版布局键。设置里可选「浅色工作台（洋红）」、深色琥珀和默认深蓝工作台；保留用户已经选择的主题。浅色主题恢复原来的 `#C2185B` 洋红强调色，选中按钮使用更深的洋红色；紧凑布局保持不变。

图像下方的细滑条表示当前帧位置，可以拖动或输入帧号。工作区底部另有固定 **3 逻辑像素** 高的细进度指示条：读取、检测、导出、标定及连续播放期间单向流动，具体阶段见底部状态文字。该细条表示正在处理，不代表完成百分比；空闲时仅保留底轨，开始/结束处理不会增删布局行或挤压图像。连续播放的帧间等待不会反复重启动画。左侧采集覆盖条仍表示真实的已覆盖位姿比例。

## 数据与进程安全

- 原始 Bag 按 SQLite 只读连接访问。索引仅保存文件、行 ID 和时间戳；解码/检测缓存预算 256 MiB，旧缓存按最近访问顺序淘汰。
- 支持 SQLite3 分卷、相同时间戳、`sensor_msgs/msg/Image` 和 `CompressedImage`。不增加 MCAP 或 Bag 文件级压缩支持。
- 索引、解码、检测、导出与追加在独立工作线程运行。快速拖动只保留最新待处理请求，结果携带数据源/标定板版本与帧号，旧版本不会污染当前帧。
- 切换数据源、话题或标定板参数前确认清空选择；取消不会清空。变更尚在后台加载时不会继续应用另一套参数。
- 「应用」只影响会话；「保存」写软件设置；只有「保存到 yaml」修改指定的标定板 YAML。运行标定使用一次性参数快照，不在启动或切换主题时覆盖用户标定板文件。
- 标定时锁定数据和参数；「停止」只停止本窗口启动的进程组，先正常终止、超时强制终止。退出会等待工作线程与子进程结束。
- 新结果必须同时满足正常退出、退出码为 0、camchain 文件签名更新。停止、失败、未生成新结果时不自动加载历史文件。报告 JSON 也单独检查新鲜度；历史数据需明确点击「查看已有报告」。
- 正常标定仍使用原有结果命名规则，会在精选 Bag 同级写结果；开始前会提示同名结果可能更新。
- 导出采用同级临时目录，完整写入清单后再提交。追加采用流式两遍读取，不把旧 Bag 像素驻留内存。提交前失败/取消保持原 Bag 不变；成功后保留同级隐藏备份，精确路径记录在 `selected_frames.json` 的 `previous_bag_backup`。备份占用磁盘，确认结果后可由用户管理。
- 禁止直接追加覆盖当前正在审帧的源 Bag。`selected_frames.json` 原字段与增量批次格式保留；新加的备份路径字段不影响旧读取器。
- 只有 `pinhole + radtan` 输出兼容 FAST-Calib2 的 `fx/fy/cx/cy/k1/k2/p1/p2` YAML，并保留源数值精度。不兼容模型仍保留正常 Kalibr camchain。

## 如何阅读结果

RMS 使用 `sqrt(mean(dx² + dy²))`，不是误差向量均值。报告位姿数由求解器输出，可能少于选择的帧数。缺项显示「未获取」；无效数值会报告解析错误，不转换成零误差。此版本不设置通用“合格”阈值。

三维图采用原生 QPainter 投影，不要求 GPU/OpenGL。Kalibr 的 JSON 四元数保持 `sm::Transformation` 的 `[x,y,z,w]` 约定，仅在显示边界转换到 Qt 旋转约定。

## 构建与回归测试

```bash
cd /home/wk/wk/cali_tools/kalibr-master
source /opt/ros/humble/setup.bash
source install/setup.bash
CCACHE_DISABLE=1 colcon build --packages-select kalibr_teaching_cpp --cmake-args -DBUILD_TESTING=ON
QT_QPA_PLATFORM=offscreen ctest --test-dir build/kalibr_teaching_cpp --output-on-failure
```

测试包括 QtTest 交互、主题/资源读取、设置文件保护、三种逻辑窗口大小、单行导航与视图菜单、任务忙闲切换的图像/滑条位置稳定性、请求合并、检测状态隔离、选择/撤销、快捷键输入保护（含顶栏和弹出菜单）、分卷/同时间戳/压缩消息、RMS 与四元数约定、拒绝不兼容导出、取消导出、追加备份和安全停止。测试使用独立临时配置目录。

可选真实数据验收（只读源 Bag，输出目录必须是新目录）：

```bash
QT_QPA_PLATFORM=offscreen \
KALIBR_REAL_BAG=/path/to/readonly/source_bag \
KALIBR_ACCEPTANCE_DIR=/tmp/kalibr-acceptance-new \
KALIBR_RUN_SOLVER=1 \
build/kalibr_teaching_cpp/kalibr_workbench_test realBagAcceptance
```

可用 `QT_SCALE_FACTOR=1.25` / `1.5` 运行 `startupAndSettingsAreNonDestructive` 复测缩放布局。已有报告的离线渲染可设置 `KALIBR_REPORT_BAG=/path/to/curated_bag` 并运行 `existingReportVisuals`，截图写入 `KALIBR_ACCEPTANCE_DIR`。

`compactNavigationAndStableActivity` 覆盖三种主题、三种窗口尺寸、54 逻辑像素的紧凑顶栏、视图菜单和忙闲状态不跳动检查；也可在上述缩放比例下运行。

`thinProgressAnimationAndPlayback` 验证细条动画、后台任务切换和播放帧间的连续状态。

## 本机验收记录（2026-09-11）

只读源 `/home/wk/Downloads/rosbag2_curated`，867 帧、约 6.8 GB；均匀采样得到 32 个检测成功视角。完整精选导出与真实 Kalibr 标定已跑通，产出 camchain、FAST-Calib2 YAML、JSON、PDF 和文字结果。

安装环境暖磁盘缓存测试：索引加首帧 72 ms，缓存切帧 P95 5 ms，审帧进程峰值 RSS 689752 KiB（约 673.6 MiB，不含外部求解器）。这些是本机该数据的测量值，不代表所有硬件或冷启动速度。标定报告记录 32 个有效位姿，RMS 1.1169 px；这里只验证流程与计算一致性，不宣称该标定满足任何产品精度标准。

布局覆盖 1280×720、1366×768、1920×1080 逻辑尺寸，以及 125% / 150% 缩放。原始 Bag、用户配置与旧应用未作为验收输出目标。未制作新的 `.deb` / `.run` 安装包。

另一次独立检测计时：AprilGrid 检测 P50 210 ms、P95 253 ms；与缓存切帧耗时分开统计。检测期间 UI 定时事件仍能处理。回归还覆盖关闭确认弹窗后的输入框方向键，避免焦点恢复时误触发审帧快捷键。
