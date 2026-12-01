# EXP03 点云处理实验室

本版在 Web 内完成八项离线点云实验，复用平台登录。六项必修独立计入 EXP03 的 100 分，两项拓展保存到报告。EXP06 的预处理练习、规则、运行指纹和历史成绩继续保留。

## 学生操作

开发环境访问 `http://127.0.0.1:5173/student`，进入“实验3 · 点云处理实验室”。开发账号为 `student01 / Student01!`，教师为 `teacher01 / Teacher01!`。生产环境不自动创建演示账号。

1. 选择“使用 T4 课程数据”。“观察带真值的教学样例”和本地 Bag 用于自由练习，不替代课程计分材料。
2. 在左侧选择子实验。观察原图，生成一次默认基线；参数框与滑块只修改草稿，点击运行才启动任务。
3. 修改一个有效参数，运行课程片段，选择默认基线 A、当前结果 B，保存同帧观察。单帧运行只用于快速预览。
4. 点击“验收当前参数 · 标准样本”。页面提供得分、实测值、阈值和改进提示。参数改变后，该项验收过期；其他子实验不受影响。
5. 完成六项必修后在“验收与提交”答五道题、填写综合分析，再提交。质量未达标但材料、过程完整的结果可以留档，报告明确说明未通过原因。
6. 提交后只读。补做会创建关联的新记录，原始自动分、报告和复核历史不变。

八项任务：区域裁剪、体素/随机降采样对比、统计离群点去除、射线法去地面、欧式聚类、组合流水线；拓展为半径离群点去除和 RANSAC 地面分割。组合流水线固定“裁剪 → 降采样 → 去噪 → 去地面 → 聚类”，可关闭中间步骤，也可载入单项草稿参数。

双视图同步视角、整帧点云与框；支持前后对比、运行 A/B、阶段图层、红色移除点、聚类颜色和框。真实 T4 片段为 12 帧，源时间间隔约 0.5 秒；数据播放帧率与画面渲染 FPS 分别显示。显示最多抽取 100,000 点，算法、计数、评分使用完整点云。768 像素窄屏上下排列双视图，桌面支持侧栏收起与专注视图。

## 部署

在平台目录运行：

```bash
pip install -e 'backend[dev,pdf]'
npm --prefix frontend install
source /opt/ros/humble/setup.bash
source /home/wk/autoware/install/setup.bash
cd perception_ws
MAKEFLAGS=-j2 colcon build --parallel-workers 1 \
  --packages-select teaching_perception_adapter \
  --cmake-args -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF
cd ..
```

PCL `pointcloud_filter` 是新增离线程序；原 `cluster_adapter` 保持原链接依赖和运行指纹。Autoware 的 crop、voxel、ray、RANSAC 与 cluster 节点来自现有安装。后台需要 NumPy、SciPy、Pillow；PDF 使用项目的 WeasyPrint 支持。ROS 原生进程使用系统 Python，后台使用 `.venv`。

先按 EXP06 部署文档准备已有 T4 课程数据，然后发布 EXP03 基准：

```bash
APP_PERCEPTION_RUNTIME_MODULE=app.pointcloud_release \
  bash scripts/start_perception_runtime.sh
ATP_START_ROS=false bash scripts/start_platform.sh
```

发布命令会生成独立课程清单、教学样例和验收样本，实测全部八项默认参数及六项必修反例。只有参考指标有效、各项反例都被拒绝，才写出 `data/perception/exp03/release.json`。不得通过降低阈值让数据通过。修改课程规则后须发布匹配的新版本；学生领取实验时冻结课程配置。

课程配置在 `configs/exp03.yaml`，安装包内有同内容的 `backend/app/rules/exp03.yaml`。EXP03 共用已有 `PerceptionDataset / PerceptionJob / PerceptionRun` 表，新增 `PC_RUN / PC_ASSESS` 类型和 `POINTCLOUD_*` 证据；本次没有新增同构表或额外迁移。已有平台需要先升级到当前 Alembic head。

服务日志与 PID 保存在 `/tmp/autonomous-teaching-platform`。任务队列由 `app.perception_worker` 消费，默认单个重任务，EXP03 与 EXP06 原生执行共用资源锁。工作进程重启会把遗留 RUNNING 任务标为 INTERRUPTED，原生子进程使用可终止的进程组。

## 数据与算法关系

SQLite3 和 MCAP 支持通过文件流上传，先检查数据，再选择后台枚举出的点云流。API 不接受服务器路径、命令或任意话题。缺少可信坐标变换时明确报错；数据必须符合 ROS 米制、base_link 坐标约定。空 Bag、空点云、压缩或损坏的未支持材料不能作为有效运行。

原始 T4 文件复用，EXP03 独立保存清单与材料 SHA-256。裁剪直接读取原始点云；独立聚类使用固定课程裁剪和射线去地面输入。自带 Bag 只有自由练习操作，不计课程过程或质量分。

随机采样使用固定种子，统计/半径去噪使用 PCL 三维邻域。原生 Autoware 部分节点仅输出 XYZ 或 uint8 强度，EXP03 通过可核验的 XYZ 来源关系恢复原始强度；体素输出关联源体素质心并保存平均强度。显示用的 clusters 图层第四列专用于簇颜色，输出图层仍是 XYZI。RANSAC 上游调试平面缺少时间戳，显示平面由本帧分离的地面点重建，界面明确说明；没有有效平面时任务失败。

每次运行保存完整参数、输入哈希、算法/动态库哈希、逐帧阶段点云和统计。后台重新检查数量、来源和标准样本指标，提交时复核完整材料哈希并冻结六组明确的基线、变更运行、对比和验收记录。

## 评分定义

- 数据准备 10 分：已发布课程数据、坐标和材料关联。
- 必修操作 40 分：前五项各 6 分，流水线 10 分；默认基线、有效参数变更运行、有效同帧对比各占该项三分之一。未启用步骤的参数变化不构成有效调参。
- 标准样本质量 30 分：每项 5 分，取各质量约束相对参考值比例的最小值，上限为 5 分。默认达标线为各参考指标的 80%；裁剪判定必须完全正确。
- 理解 20 分：五道客观题各 4 分。综合分析必填，由教师点评，不按关键词评分。

裁剪检查范围判定及最弱目标保留率；降采样检查目标点到输出点 0.5 m 内的几何覆盖与确实减少点数；去噪检查已知噪声 F1 及最弱目标保留率；地面分割检查地面 F1 及最弱障碍保留率；聚类、流水线检查 BEV 包围框 IoU ≥0.25 的几何 F1。多帧验收取最弱帧，每项再取最弱约束。几何聚类不自动赋予车辆、行人语义。

通过要求总分 ≥80、六项必修过程完整、全部质量约束达标、答案完整、材料关联与哈希完整。验收完成与质量通过分开记录。T4 只有目标框标注，不宣称有逐点地面或噪声真值；质量分来自另外生成、具有点标签的固定标准样本。耗时和点数压缩比例不直接代表精度，也不直接按电脑性能扣分。

## 接口与教师复核

主入口 `/api/v1/sessions/{id}/pointcloud` 包含概览、preset/example 绑定、流式 Bag、parameters、runs、jobs/cancel、frames、objects、comparison 和 retry。`scope=assessment` 由服务器选择标准样本；客户端不提交分数或质量统计。答案、submit、report、教师复核复用平台接口。

学生路由 `/experiments/exp03/sessions/:sessionId`；教师可筛选 EXP03，查看各项得分、证据、参数、报告，进入 `/teacher/sessions/:sessionId/pointcloud` 只读回放。调整成绩必须填写原因，生成新版本报告并保留原自动分。

## 验证命令

```bash
# 独立数据库，真实原生算法、HTTP 学生/教师全流程；目录应为新目录
.venv/bin/python scripts/verify_exp03_offline.py data/verification/exp03-acceptance
# SQLite3/MCAP、强度、取消、超时、进程退出、空 Bag、无平面及磁盘不足注入
.venv/bin/python scripts/verify_exp03_edges.py
# 包括 EXP01/04/05/06 回归（借用系统 OpenCV）
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/python - <<'PY'
import sys, pytest
sys.path.append('/usr/lib/python3/dist-packages')
raise SystemExit(pytest.main(['backend/tests', '-ra']))
PY
npm --prefix frontend test
npm --prefix frontend run build
```

本次范围是离线数据教学闭环。实车采集、设备延迟和课堂并发容量不属于这份离线验收结论。

复现全部八项的确定性检查可在已 source ROS、Autoware 和 `perception_ws/install/setup.bash` 的终端运行：

```bash
ROS_DOMAIN_ID=86 ROS_LOCALHOST_ONLY=1 /usr/bin/python3 scripts/verify_exp03_repeatability.py
```
