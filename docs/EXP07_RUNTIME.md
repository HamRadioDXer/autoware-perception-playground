# EXP07 视觉算法运行与离线验收

EXP07 的 Web 后台负责账号、材料归属、标注版本、任务和教学记录；独立算法进程执行 Ultralytics 与 UFLDv2。浏览器不运行训练，也不向运行器提供服务器路径或命令。

## 已锁定的本机环境

本次验证设备是 x86_64 Ubuntu 主机、NVIDIA GeForce RTX 3060 Laptop GPU（6 GiB）。

- Python：`/home/wk/wk/yolo26/.venv-ultralytics/bin/python`，3.10.12。
- Ultralytics：8.4.146，源码提交 `dbeb470f7fc00458937b698bf34e220ae9d795f2`。
- PyTorch：2.7.1+cu126；torchvision：0.22.1+cu126；NumPy：1.26.4；OpenCV：4.11.0.86。
- 通用预训练模型：`/home/wk/wk/yolo26/weights/ultralytics/yolo26n.pt`。
- 模型 SHA-256：`9b09cc8bf347f0fc8a5f7657480587f25db09b34bf33b0652110fb03a8ad4fef`。
- 车道线程序：`/home/wk/wk/ufld_v2/native_build/ufldv2_demo`。
- 车道线模型：`/home/wk/wk/ufld_v2/models/culane_res18_fp16_optimized.engine`。每次运行记录程序与 engine 的实际 SHA-256。
- 视频输出依赖系统 `ffmpeg` 的 `libx264` 编码器；字体依赖 DejaVu Sans 与 Noto Sans CJK。

教学后台的 `.venv` 与算法环境分开。不要把系统 ROS Python 包加入视觉运行器的 `PYTHONPATH`，也不要把 x86 环境或 TensorRT engine 直接复制给 Jetson 使用。更换机器或算法版本后需重新验证。

`start_vision_runtime.sh` 隔离 Python 环境，设置 `YOLO_OFFLINE=true`、`YOLO_AUTOINSTALL=false`，关闭外部日志集成，将模型目录指向已有课程模型，并从系统字体准备绘图缓存。教师部署时先准备完整依赖和权重；学生运行期间不安装软件或下载模型。

## 启动与配置

平台根目录 `.env` 支持：

```dotenv
APP_VISION_PYTHON=/home/wk/wk/yolo26/.venv-ultralytics/bin/python
APP_VISION_MODEL_ROOT=/home/wk/wk/yolo26/weights/ultralytics
APP_VISION_UFLD_ROOT=/home/wk/wk/ufld_v2
APP_VISION_JOB_TIMEOUT_SEC=7200
```

使用现有平台启动命令：

```bash
cd /home/wk/nvidia-orinx-aw-0.47-src/src/autonomous_teaching_platform
bash scripts/start_platform.sh
```

EXP03、EXP06、EXP07 共用 `app.perception_worker` 持久队列，默认一次执行一个重任务。视觉运行器同时使用现有 native 资源锁，防止其他受控运行器抢占同一 GPU。不要为 EXP07 再启动一份不受队列约束的训练服务。

后台任务目录为 `data/perception/jobs/<job_id>/`，包括：

- `request.json`：后台生成的冻结输入。
- `stage.json`：当前阶段、进度，以及训练 epoch、loss/验证曲线、已耗时间和估计剩余时间。
- `runtime.log`：算法日志。
- `result.json`：明确的成功结果或错误。
- `vision.json`：运行结果证据。
- `checkpoint.json`：训练数据、类别、参数、算法版本的指纹；训练过程中保留历史曲线。
- `training/`、`evaluation/`、`predictions/`：权重、指标图表、逐图结果等产物。

浏览器刷新不取消后台任务。取消、超时、异常退出和工作进程重启均由 worker 写入明确终态；未完成任务不会登记成有效模型或教学运行。

## 内部任务契约

以下是后台与运行器的内部接口，不能直接透传学生请求。运行入口固定为：

```text
start_vision_runtime.sh --request <server_request.json> --result <server_result.json>
```

公共请求包含 `kind`、`request_digest`、`input_hashes`，以及适用的数据集、标注、参数、模型指纹。所有文件路径均由后台解析数据集/模型/图像 ID 后生成。运行前后复验原始材料与模型哈希。

- `VISION_IMPORT`：读取受控 `files` 列表；图片、视频、YOLO ZIP。视频使用 `start_sec`、`end_sec`、`interval_sec` 抽帧。ZIP 仅接受图片、TXT、YAML，检查路径、链接、文件数量、解压大小和压缩比；YAML 只读取数据，不执行 `download`。输出 canonical PNG、文件/像素哈希、dhash、来源、原始尺寸、视频帧序号/时间戳、时间片分组和像素框。像素相同的不同编码图片去重；相同图片的矛盾标签报错。
- `VISION_TRAIN`：接收带 `train/val/test` 的冻结图像与标签快照和受控预训练模型。导出独立工作数据目录，真实执行 `YOLO.train()`。默认 30 轮、640 输入、batch 4、seed 42；公开参数限制由课程与 API 校验。输出 `best.pt`、`last.pt`、训练曲线、独立 val 指标和逐图预测。
- `VISION_EVALUATE`：显式使用冻结的 `test` 集和指定模型，不回退到 train 或 val。输出 Precision、Recall、mAP50、mAP50-95、每类指标、混淆矩阵及逐图框。
- `VISION_PREDICT`：图片批次或视频。输出原图像素框、类别、置信度、帧 ID、帧序号、时间戳。视频编码为可在 Web 播放的 H.264 MP4。
- `VISION_LANE`：视频调用原 C++ 程序一次加载处理；不同尺寸照片按尺寸分组，避免拉伸改变原始坐标。运行器把 native 的点数组转换为 `lanes[].points=[{x,y},…]`，Web 与报告使用原图坐标。

结果封装为 `{"ok": true, "result": …}` 或 `{"ok": false, "error": …}`。成功结果带 `kind`、`request_digest`、输入版本指纹、`artifacts` 和 `file_hashes`，供后台完成回调再次核验。`model_sha256` 表示输入模型；训练产生的新模型哈希单列为 `trained_model_sha256`。

视频返回 `processed_frame_count`、`source_frame_count` 和 `truncated`。默认单任务最多处理 3000 帧；上限截断不会被表述为全视频已处理。来源帧序号用于重新读取相同原图，画面与预测使用相同帧 ID。

## 取消、恢复与材料边界

默认最长执行 7200 秒。GPU 不可用、显存不足、磁盘写满、无有效图像、非法标注和数据哈希变化均返回错误，不能生成计分成功结论。

worker 启动视觉任务前、运行器开始计算前各检查至少 256 MiB 可用磁盘空间。任务目录、请求文件及日志创建失败会登记 `FAILED`；空间不足使用 `DISK_FULL` 原因。单独的心跳文件写入失败不会中断队列。该检查是启动余量保护，长任务仍需要足够的产物空间；数据库本身也无法写入时，需要恢复磁盘后通过重启中断恢复机制处理。

恢复训练需要同一数据版本、标注版本、类别表、初始模型、训练参数及 Ultralytics 版本。后台提供旧任务的 `last.pt` 与 `checkpoint.json`，并把两者加入输入哈希清单；运行器再次核对指纹。续训写入新任务目录，保留旧任务记录。

只有完整保存过的检查点可恢复。首轮完成前终止、写入中被杀死导致权重损坏、没有优化器状态，或训练已经结束并剥离优化器的 checkpoint，均不承诺可以续训。系统应显示具体失败原因，重新训练可使用已登记模型作为新的微调起点。

自定义类别的训练会生成独立学生模型。类别由该数据版本的类别表定义；从 COCO 权重初始化不等于自动保留全部 COCO 类的识别能力。官方通用模型保留，学生可切换比较。

## 已执行的验证

持久记录位于 [验收汇总](../data/verification/exp07-runtime-20261016/verification.json)，归档文件本身的哈希位于 [archive-sha256.json](../data/verification/exp07-runtime-20261016/archive-sha256.json)。归档约 6.6 MB，保留运行请求、结果、日志、图表与短视频；未复制完整数据集或大体积权重。结果中的原始绝对路径和材料哈希用于追溯，临时运行目录可能后续被清理。

- 11 项图像材料、ZIP、标签、重复图像、分集边界及运行器低空间检查通过。
- 2 项既有 worker 并发回归通过。
- 13 项视觉任务与 API 完整性测试通过：输出原图尺寸和类别校验、取消后拒绝晚到结果、重启后可重试导入、并发首次训练只入队一个任务、真实追加导入保留旧标注与冻结版本、冻结 ZIP 导出的图片/标签/划分一致，以及目录/请求/心跳写入和低空间故障、超时、显存不足。
- 磁盘故障通过注入 ENOSPC 验证，没有填满真实磁盘；CUDA OOM 通过独立运行器子进程注入异常验证，未实际耗尽显存。超时测试启动真实子进程，由 worker 终止进程组；所有故障均核验终态和无登记模型/有效运行，失败后队列继续接受任务。
- 真实 GPU 训练：4 train / 2 val 的 COCO8 子集，1 轮、320、batch 2；生成 best/last 与 29 项带哈希产物。val mAP50 为 0.995、mAP50-95 为 0.8623。
- 在另外 2 张 test 图像上独立评估：mAP50 为 0.6710、mAP50-95 为 0.4666。
- 视频指定 1–3 秒、间隔 1 秒抽帧，得到 3 张。
- YOLO 与 UFLD 各处理 8 帧；`ffprobe` 确认 H.264、960×540、8 帧。来源为 221 帧，正确记录截断。
- 从预训练模型微调出 `student_object` 单类模型；第 1/3 轮保存检查点后 SIGKILL 模拟工作进程终止，另一个任务成功接续第 2–3 轮。输入检查点哈希保持不变。
- UFLD 混合 960×540 与 1280×720 图片成功，保留原始尺寸；最终 `{x,y}` 点契约另有 3 帧真实视频验证，记录在 `lane-objects/`。

这些小数据测试验证执行流程、产物、坐标关联和断点恢复，不衡量学生新类别的实际泛化质量。`student_object` 是测试标签，不是已获得质量保证的新物种模型。

本次仅验收离线图片与视频。真实相机、六路 GMSL、Jetson Orin、现场实时性能和实车效果均未验收。UFLD 的推理耗时从已解码图像开始，不含视频解码、编码、网络和页面显示延迟。

可重复执行材料边界测试：

```bash
PYTHONPATH=backend PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
  /home/wk/wk/yolo26/.venv-ultralytics/bin/python -m pytest \
  backend/tests/test_vision_runtime.py -q -o addopts=
```

任务与 API 完整性测试使用平台环境；其中追加导入实际启动独立运行器，不调用 GPU 训练：

```bash
PYTHONPATH=backend PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
  .venv/bin/python -m pytest \
  backend/tests/test_vision_worker_integrity.py -q -o addopts=
```
