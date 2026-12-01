# EXP06 点云感知实验部署与使用

本实验在教学平台内完成，学生继续使用 Web 登录。默认离线，无相机/雷达在线检查。传统流程为 Autoware RayGroundFilter → VoxelGridBasedEuclideanCluster → BoundingBoxShapeModel（UNKNOWN 类别）；模型为固定预训练 CenterPoint Tiny、FP16、单帧推理。学生不能上传模型、修改命令或提交自报指标。

## 本机部署

主目录为 `autonomous_teaching_platform`。系统要求 ROS Humble、本机 Autoware 安装及 CUDA/TensorRT C++ 运行库。当前工作区使用 `/home/wk/autoware`，固定模型位于 `/home/wk/autoware_data/lidar_centerpoint`。环境变量 `APP_PERCEPTION_AUTOWARE_ROOT`、`APP_PERCEPTION_MODEL_ROOT` 可由管理员修改。

```bash
scripts/build_perception.sh
PYTHONPATH="$PWD/backend" .venv/bin/python -m alembic -c backend/alembic.ini upgrade head
npm --prefix frontend ci
npm --prefix frontend run build
ATP_START_ROS=false scripts/start_platform.sh
```

构建脚本只复制 CenterPoint 包到 `perception_ws`，将点云采样随机种子和偏移固定，保留原 Autoware 安装。聚类适配器链接已有 Autoware 几何库。运行脚本隔离 Python 用户目录，避免用户目录中的 TensorRT 8.6 覆盖 C++ TensorRT 10.8。引擎按 ONNX 哈希、GPU、驱动、TensorRT 和精度生成到 `data/perception/engines`。

平台启动脚本启动独立 `perception-worker`，默认串行执行感知任务。任务日志在 `data/perception/jobs/<id>`，进程日志在 `/tmp/autonomous-teaching-platform/perception-worker.log`。`ATP_START_PERCEPTION=false` 可以跳过感知工作进程。

## 课程真实数据与发布

官方来源：[Autoware CenterPoint 数据说明](https://autowarefoundation.github.io/autoware_universe/main/perception/autoware_lidar_centerpoint/#evaluation-of-the-trained-model)。官方压缩包约 13.3 GiB，不应先完整下载到本机所剩空间有限的分区。脚本通过有界并行 HTTP Range 喂给流式 tar 读取器，只保留 LiDAR 二进制和 JSON。下载中断后重跑，复用完整文件；不要手动将未下载完成的课程标记为可用。

```bash
python3 scripts/perception/download_t4.py --output data/perception/preset/source
python3 scripts/perception/prepare_t4.py --root data/perception/preset --consume-source-clouds
python3 scripts/perception/benchmark_course.py
python3 scripts/perception/benchmark_course.py --repeat
```

`prepare_t4.py` 必须具备全部三场景、每场景 200 个标注关键帧。按场景的连续末尾 20% 固定验收集，练习与验收间留至少 2 秒间隔，重复内容不能跨集。原 T4 五个 float 的点记录规范为 XYZI；标注从世界坐标通过对应 ego pose 转到车体，尺寸从 W/L/H 转为 L/W/H。转换后的全分辨率点云保存为 NPY；用于显示的最多 10 万点只在读取接口抽样，算法读取全部原始点云。`--consume-source-clouds` 只清理由下载器创建、已经转换且保存源哈希的源点云，不删除源 Bag 或用户目录。

`benchmark_course.py` 运行全部保留帧，三项质量指标为有限正数时先保存候选基准；`--repeat` 在完整重测且重复性达标后才写入 `release.json`，冻结真实 F1、数据清单哈希、模型哈希和算法运行库指纹。再次执行不能覆盖已发布基准。重测允许 GPU 数值差异造成的指标绝对变化不超过 0.005；超过则人工检查。调整数据、算法或标准需要发布新课程版本。

没有 `release.json` 时，自带 Bag 练习仍可用，正式课程绑定与评分禁止执行。正式教学前完成发布，再领取实验；课程规则在领取时冻结。

## 学生操作

1. 进入 EXP06，选择预置课程。所有硬件状态与 EXP01 无关。
2. 传统聚类先用默认参数运行练习片段，再改变参数重新运行。可以先预览当前帧。
3. 模型感知也完成默认与变更参数的两次练习。模型结构、权重、点特征和训练范围固定。
4. 进入对比分析，选择同一练习片段的两种算法运行，左右视角和帧同步，在至少两个不同帧保存观察。聚类没有语义类别，不能将包围框自动当成车辆。
5. 使用当前参数运行正式验收，完成 5 道题与分析文字后提交。后台重新校验全部材料哈希，冻结完整运行、答案、规则和评分。

左键旋转、右键平移、滚轮缩放，支持俯视/复位、目标点选、原始/非地面/真实聚类点云、标注框、播放与时间轴。切帧仅加载已有输出，不重复推理。提交后可直接选择“独立验收片段”复盘正式结果，左右自动匹配同一运行。参数变更后当前验收失效，历史运行保留。

### 点云预处理练习（2026-09-28 新增）

选择数据后，进入“点云预处理”。三个模式分别调用原生 Autoware 算法：

- 体素降采样：`voxel_grid_downsample_filter_node`，分别设置 XYZ 相同的体素边长。
- 地面去除：`ray_ground_filter_node`，显示保留的非地面点和被去除的地面点。
- 组合处理与聚类：课程区域原始点云 → 体素降采样 → RayGroundFilter → 教学聚类适配器。聚类使用“传统聚类”步骤已保存的距离、最少点数和搜索体素参数。预处理体素边长和聚类搜索体素是两个不同参数。

可以运行当前练习帧或固定的前 12 帧练习片段。左侧数值框和滑块联动，悬停 ⓘ 查看含义；右侧保留历史运行及参数快照。中央左右视图同步帧与相机视角，点云和聚类框整帧一起切换，显示点数可以抽样，统计与算法始终使用后台完整原图点云。调整参数后，旧结果明确标为历史结果，重新运行成功后才更新。

配置在 `configs/exp06_preprocessing.yaml`，同名内置规则为后备配置，版本 `exp06-preprocessing-v1`。默认/允许范围：体素边长 0.30 m / 0.05–1.00 m；地面高度容差 0.15 m / 0.05–0.50 m；全局最大坡度 8° / 1–20°；局部最大坡度 6° / 1–15°。实验记录保存每次实际配置及哈希。调大阈值不保证效果更好，应检查低矮目标、路缘与坡道。

预处理为附加练习，参数、逐帧点数、耗时和产物哈希自动形成证据，提交时一并复验并冻结到报告；原 `exp06-2026.09-v1` 的正式检测参数、基准及评分规则保持冻结。预处理结果不替代正式验收运行，也不额外授予过程分。教师可只读打开同一工作台，提交后禁止重跑和修改。

后台接口为 `POST /api/v1/sessions/{id}/perception/preprocessing/runs`，请求只包含 `mode`（`downsample` / `ground` / `pipeline`）、`scope`（`frame` / `clip`）、配置中的四项 `parameters` 以及单帧模式的 `frame_id`。概览新增 `preprocessing.configuration` 和 `preprocessing.runs`；点云接口增加 `roi`、`downsampled`、`ground` 图层，继续复用 `nonground`、对象和取消接口。参数越界、非练习帧、跨学生访问和提交后写入均拒绝。

复用现有任务/运行表的 `PREPROCESS` 类型，无新增迁移。独立运行模块 `app.perception_preprocessing_runtime` 使用每任务独立话题和输出目录；工作进程队列、取消、超时与重启处理沿用现有机制。实际点云数组与逐帧统计在保存前校验，分割前后点数守恒，产物访问与提交前校验哈希。计时包含原生阶段、消息传输/重试和地面分区，排除预热和磁盘写入，不应理解为单个 C++ 算法的纯计算时间。

已有本机 Autoware 安装需包含 `autoware_pointcloud_preprocessor` 的 `voxel_grid_downsample_filter_node`；地面节点与聚类适配器沿用原环境。新增运行模块不会改动旧课程冻结的 `perception_runtime.py`、指标实现或聚类可执行文件。部署后在无任务运行时重启 API 与 `perception-worker`，前端重新构建；启动命令仍为 `ATP_START_ROS=false scripts/start_platform.sh`。该脚本保留已运行服务，因此更新代码后应先正常停止对应旧进程。

本次真实数据与界面验证见 `EXP06_PREPROCESSING_ACCEPTANCE_2026-09-28.md`。

自带 Bag 支持未启用文件级压缩的 SQLite3/MCAP，输入 PointCloud2 或 Livox CustomMsg。上传完成后先检查话题，再通过服务端返回的流 ID 解析；学生请求不含服务器路径或命令。坐标需带到 `base_link` 的可信 TF（或原本就是该坐标），缺失时明确拒绝，不能凭空假设变换。VelodyneScan 原始包需要先解码。默认最多提取 300 帧，每帧至少间隔 0.2 秒；无真值时精确率、召回率和 F1 为 N/A。

## 验收与评分

过程 50 分：数据与配置 10；聚类基线/变更 15；模型基线/变更 15；同帧对比与至少两条观察 10。质量 30 分：聚类几何 F1、模型几何 F1、模型类别 Macro F1 各 10，按实测值/冻结基准比例计分，最高满分。理解 20 分：5 道客观题，各 4 分，分析文字供教师点评。

几何采用有向 BEV IoU ≥0.25、IoU 降序且索引稳定的一对一匹配。多余预测计 FP，未匹配人工标注计 FN。类别 Macro F1 对保留集实际出现的课程类别宏平均，无该类 GT 则 N/A。该指标为课程定义，不声称等同官方 nuScenes/AV2 指标。

通过需要总分 ≥80、两种算法过程与对比材料完整、三项质量均达到各自冻结基准的 80%、本次全部保留帧结果完整。质量不合格但验收完整允许提交留档；超时、缺失结果、进程异常等技术问题不可伪装成质量通过。

教师首页可筛选 EXP06、只读打开同一个点云工作台、查看冻结参数/实测/证据、代表误检漏检帧与学生观察，并通过已有教师复核接口调整成绩，调整必填原因。提交幂等、原报告保留；补做创建关联的新记录。

## 接口与运维

`/api/v1/sessions/{id}/perception` 提供概览，子接口包括 `preset`、`parameters`、`datasets`（上传/检查/选流）、`frames`（二进制点云/对象）、`runs`、`comparison`、`jobs/{id}/cancel`、`retry`。复用会话答案、提交、报告及教师接口。请求 Pydantic 禁止额外字段；输出不暴露服务器路径。数据库迁移 `0005` 增加 `perception_datasets`、`perception_jobs`、`perception_runs`。

任务状态为 QUEUED、RUNNING、SUCCEEDED、FAILED、CANCELLED、TIMED_OUT、INTERRUPTED。独立工作进程持有文件锁；原生计算还使用跨部署的 GPU 锁和每任务独立话题。重启将遗留 RUNNING 标为 INTERRUPTED，依据进程启动身份清理对应进程组。学生可重跑；旧任务产物不能覆盖新的参数版本。原生 SensorData QoS 偶发丢包时只对缺失响应进行最多两次有记录的重发，各次使用独立时间戳；不会因检测框为空或指标低而重跑。重发等待计入端到端时间，超过等待上限返回 FRAME_TIMEOUT。SQLite 使用 WAL 保持报告生成期间的读取可用；工作进程遇到暂态锁会重试并恢复遗留任务。提交与报告生成接口前端等待上限 120 秒，教师按钮显示生成中。`APP_PERCEPTION_JOB_TIMEOUT_SEC` 默认 1800 秒。录制/实时硬件采集不属于本版 EXP06 范围。

本机验收记录另见 `EXP06_ACCEPTANCE_2026-09-26.md`；准备过程中的测试夹具不等于真实课程验收。


## 复验

运行 `scripts/perception/test_runtime.sh` 进行平台回归与 Web 构建。它为现有 OpenCV 运行测试补充系统 Python 模块，但保留虚拟环境依赖的优先级。

`verify_course.py` 只用于隔离的演示数据库（默认 API 8006），会通过真实 API 执行默认/调参运行、正式验收、答题提交、教师调分与补做，并导出报告和 `course-acceptance.json`。它不会注入模型输出或评分；必须先在该部署的托管目录完成真实课程基准发布。不要将实施验收脚本指向真实班级。

正式运行的 Python 适配器、指标实现、C++ 可执行文件/动态库、固定算法配置、模型文件、TensorRT 与 GPU 驱动指纹均冻结。只有课程列出的学生参数不参与静态算法指纹。升级算法、模型或运行环境后应建立新版本与对应基准，原提交和报告保持不变。
