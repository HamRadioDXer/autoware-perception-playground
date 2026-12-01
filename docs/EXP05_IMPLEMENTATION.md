# EXP05：浏览器单场景雷达与相机标定

更新：2026-10-30。课程版本 `exp05-2026.10-single-snapshot-v1`。

学生在 `/experiments/exp05/sessions/:id` 完成：选择相机和实验四内参 → 一张原图与点云采集 → 检测标定板 → 求解外参 → 查看投影与 TF → 答题提交。页面不调用桌面工作台，不需要登录 Orin 桌面。后台继续调用原 FAST-Calib2 C++ 检测与配准算法。

## 现场操作与数据

- 可选相机 0–5，未安装通道显示不可用。现场保存一张 1920×1080 未校正图像：JPEG/PNG 压缩字节原样保存，ROS Image 无损保存 PNG；不缩放、不去畸变、不读取网页视频。
- 拍到一张图后解除本任务的图像订阅。点云默认录制 3 秒，最多 30 秒；标准 SQLite3 rosbag2（db3＋metadata.yaml）只含点云，不录制图像流。
- 原图、Bag、snapshot.json 存入本人会话目录。采集完成直接查看原图与点云，可分别下载原图、点云 Bag 和 metadata.yaml。刷新或离开页面不取消任务。
- 标定板和传感器全程保持静止；软件时间记录不代表硬件曝光同步。
- 保留上传本地 Bag＋配图、本人实验一图像＋点云 Bag 导入。后台只读源文件并生成检测副本。

## 联动实验四

列表只提供本人成功的 EXP04 单目标定运行。后台回读哈希校验过的 camchain，使用原始 pinhole-radtan 模型及 K/D，不接受客户端输入内参或服务器路径。

相机身份和分辨率必须匹配。旧导入数据无法识别相机时，学生必须明确确认来自当前相机和镜头。内参及来源会话、运行 ID、绑定相机、原文件哈希随本次实验冻结；EXP04 后续的新结果不会自动替换本次参数。

没有实验四结果也可先拍照采集点云，检测和标定前再选择内参。不以旧 Camera4 固定参数代替当前相机。

## 检测、投影和 TF

本版本只需要一个场景，没有场景 B。点击“检测标定板”，必要时展开时间段、图像来源和六个 ROI 边界。原算法自动 ROI、标签/四圆心检测、SVD 刚体拟合保持不变。

- **原图与点云**：并排显示未校正图像与实际采集点云，可旋转、平移、缩放和复位。
- **投影对齐**：使用本次外参及 EXP04 原始畸变参数，把点云投影至原图。六轴手动微调仅用于观察，不覆盖正式结果和成绩。
- **TF 坐标系**：雷达为父坐标系，显示相机位置和方向；可切换光学坐标/FLU、交互转动、查看矩阵、RPY 与四元数。相机位置使用逆变换 `−Rᵀt`，FLU 轴定义沿用原桌面工具。

标定板保持原配置：DICT_6X6_250，ID 1/2/4/3，标签边长 0.20 m；标签中心半间距 0.55/0.35 m；圆心完整间距 0.50/0.40 m；圆孔半径 0.12 m。需检测至少三个指定标签及四个雷达圆心。

`lidar_camera_yaw_deg` 仍是原算法用于圆心对应的安装朝向先验。部署不同安装方向时管理员需核对受控 rig 配置并发布新规则，不能把原示例 110° 当成硬件测量。

## 评分与兼容

100 分包括：内参与相机绑定 10、板与坐标系 10、单场景材料 15、圆心几何 15、外参与投影产物 10、本场景拟合误差 30、客观题 10。数值由后台实际检测和残差计算。

HTML/PDF 报告显示本场景拟合误差，不把参与求解的数据称作独立验证，不显示不存在的 B 场景误差。报告保留内参来源、图像、投影、外参、答案与材料哈希。

已提交实验及报告继续使用旧冻结规则，不改历史成绩。旧未提交实验通过 `/single-scene-workflow` 明确切换，创建新冻结证据和审计记录，保留旧运行但不把它计为新配置结果。

## 部署与维护

- 后台使用平台 venv；单任务 calibration-worker 使用系统 ROS2 Python 与包内 `vendor/fast_calib` 原 C++ 程序；不依赖 DISPLAY。
- 现场图片来自教学 Hub 按订阅启用的原分辨率 JPEG 话题。原 Hub 源码、配置及服务不修改。
- 配置为 `configs/exp05.yaml` 和安装备用 `backend/app/rules/exp05.yaml`；`APP_EXP04_CAMERA_CHANNELS` 提供共同相机身份，`topics.yaml` 提供 LiDAR 映射。
- 不新增数据库表。升级前备份数据库、配置、源码和前端；确认任务空闲后只重启 backend、calibration-worker，保留相机与驱动运行。发布先 assets 后 index。
- 回退需恢复对应代码、配置及必要的数据库备份；旧程序不能运行已切换至新规则的会话。

公共 API 前缀 `/api/v1/sessions/{id}/lidar-camera`：`GET /intrinsic-sources`、`GET /capture-cameras`、`GET /cameras/{id}/preview`、`POST /configuration`、`POST /captures`、`POST /scenes`、`POST /runs`。上传、Bag 库、任务查询/取消及产物下载沿用会话权限接口，学生不提交路径、命令或任意话题。

核心代码：`lidar_camera_snapshot.py`（拍照与录点云）、`lidar_camera_runtime.py`（原算法适配）、`services/lidar_camera_single.py`（来源与评分）、`LidarCameraSingleWorkbench.vue`（操作）、`LidarCameraTfViewer.vue`（TF）。验收见 `docs/acceptance/exp05-single-20261030/README.md`。生成样例仅用于软件回归，不能作为真实标定精度证明。
