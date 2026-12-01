# UFLDv2 TensorRT + ROS 2 部署

这是一个不依赖 WheelOS/CyberRT 的 UFLDv2 C++ 部署工程。当前主机已经完成
ROS 2 Humble、TensorRT FP16/INT8、公开视频基准和 topic 端到端验证；Jetson 端
脚本会按模块型号选择 CUDA 架构，并在目标设备上重新生成 engine。

当前 FP16/INT8 engine 文件分别约 396/385 MiB；完整首次构建包含权重、ONNX、
导出环境和 ROS 安装副本，Jetson 建议至少预留 5 GiB 可用磁盘空间。

## 当前实现

- 官方 UFLDv2 CULane ResNet-18 权重和 1600×320 静态输入
- CUDA 融合预处理：缩放、底部裁剪、BGR→RGB、ImageNet 归一化和 HWC→CHW
  在一个 kernel 中完成，结果直接写入 TensorRT input binding
- FP16 engine 使用 FP16 输入，INT8 使用 200 帧 entropy calibration 和 FP16 fallback
- 输入/输出 pinned memory、固定显存复用；Jetson 统一内存使用 mapped host memory
- 静态图像尺寸下分别捕获预处理、TensorRT 和结果回传 CUDA Graph
- ROS 2 `SensorDataQoS().keep_last(1)`，默认关闭叠加图，防止调试渲染拖慢实车链路
- 输出稳定车道编号、原图像素坐标和各阶段耗时

## 本机实测

测试主机为 Ubuntu 22.04、ROS 2 Humble、RTX 3060 6GB、CUDA 12.4、
TensorRT 10.8。数据来自 Udacity `CarND-LaneLines-P1` 的 3 段道路视频，
共 1,153 帧、25,744,116 字节（24.55 MiB），满足 50 MiB 限制。每段视频前
20 帧不计入性能统计。

| 视频 | 分辨率/帧数 | FP16 E2E | INT8 E2E | INT8 吞吐 |
|---|---:|---:|---:|---:|
| solidWhiteRight | 960×540 / 221 | 3.112 ms | 2.168 ms | 461.3 FPS |
| solidYellowLeft | 960×540 / 681 | 3.158 ms | 2.191 ms | 456.5 FPS |
| challenge（留出） | 1280×720 / 251 | 3.264 ms | 2.334 ms | 428.5 FPS |
| 加权汇总 | 1,093 个计时帧 | 3.172 ms | 2.217 ms | 451.1 FPS |

加权 TensorRT 执行时间由 FP16 的 2.762 ms 降到 INT8 的 1.805 ms，降低
34.6%；完整处理链路延迟降低 30.1%。这里的 E2E 从已经解码的 `cv::Mat` 开始，
包含图像 staging、CUDA 预处理、推理、D2H 和后处理，不含视频解码、ROS 传输、
叠加渲染及控制器延迟，因此不能直接当作 Jetson 的整车延迟。

INT8 与 FP16 并非完全等价。三段视频上的车道存在状态一致率为 99.05%，
177,296 个匹配点的平均差为 0.43 像素；只用 `solidYellowLeft` 校准后，完全留出的
`challenge` 视频存在状态一致率为 96.41%、匹配点平均/P95 差为 0.89/4.94 像素。
这是一致性检查而非带真值的精度评测。实车默认追求速度可用 INT8，但量产前必须
用本车相机的白天、夜间、阴影、雨天数据重新校准并完成带真值验收；不满足指标时
切回 FP16。

完整 JSON、日志和比较结果位于 `outputs/benchmark/`。可重复运行：

```bash
bash scripts/benchmark_dataset.sh
```

Jetson 端运行同一基准时使用
`UFLDV2_NATIVE_BUILD_DIR=$PWD/native_build_jetson bash scripts/benchmark_dataset.sh`，
得到的才是该 Jetson 型号的实测值。比较脚本需要 FP16 和 INT8 两个 engine；若只
部署了默认 INT8，先执行一次
`UFLDV2_PRECISION=fp16 bash scripts/deploy_jetson.sh` 补建 FP16。

数据下载脚本会核验每个文件的大小和 SHA-256，并在总量超过 50 MiB 时失败：

```bash
bash scripts/download_test_data.sh
```

数据来源：[Udacity CarND-LaneLines-P1](https://github.com/udacity/CarND-LaneLines-P1)，
MIT License。模型来源：[UFLDv2 官方仓库](https://github.com/cfzd/Ultra-Fast-Lane-Detection-v2)，
本地上游代码固定于提交 `c903880678454dfd9b55a63022368db05c00bc6d`。

## 本机重新部署

```bash
bash scripts/deploy.sh
```

默认生成优化 FP16 engine。完整流程包括：下载并校验官方权重、创建隔离的 CPU
PyTorch 导出环境、导出 ONNX、编译 C++/CUDA、运行单元测试、以最高 builder
优化等级生成 TensorRT engine，以及构建 ROS 2 包。

生成 INT8 engine：

```bash
UFLDV2_PRECISION=int8 UFLDV2_FORCE_REBUILD=1 bash scripts/deploy.sh
```

## Jetson 部署

详细的硬件加速与毫秒级延迟优化策略见
[`docs/jetson_agx_orin_optimization.md`](docs/jetson_agx_orin_optimization.md)。

先安装与 JetPack 匹配的 CUDA、TensorRT、OpenCV 开发包，以及 ROS 2 Humble 和
`cv_bridge`。在 Jetson 本机进入项目目录执行：

```bash
bash scripts/deploy_jetson.sh
```

Jetson 使用独立的 `native_build_jetson`、`ros2_build_jetson` 和
`ros2_install_jetson`，并强制重建 engine，避免误用随目录复制过去的 x86 构建产物。

脚本默认选择 INT8，并按 Jetson Orin/Xavier/TX2/Nano 自动设置 CUDA SM。也可明确
选择更保守的 FP16：

```bash
UFLDV2_PRECISION=fp16 bash scripts/deploy_jetson.sh
```

推荐将 INT8 校准数据替换成本车相机采集的视频或图片目录：

```bash
UFLDV2_PRECISION=int8 \
UFLDV2_CALIBRATION_DATA=/path/to/representative_camera_data \
UFLDV2_CALIBRATION_CACHE=models/my_camera_int8.cache \
UFLDV2_FORCE_REBUILD=1 \
bash scripts/deploy_jetson.sh
```

不要把本机 RTX 生成的 `.engine` 拷到 Jetson 使用。TensorRT engine 默认与构建时
平台、TensorRT 版本和 GPU 绑定，而 JetPack 不支持通用硬件兼容模式，所以脚本会
在 Jetson 上从 ONNX 重新构建。最高优化等级首次构建可能耗时数分钟，之后直接加载
engine 即可。参见 NVIDIA 的
[Engine Compatibility](https://docs.nvidia.com/deeplearning/tensorrt/latest/inference-library/engine-compatibility.html)。

使用仍支持 DLA 的 TensorRT 版本时，Orin/Xavier 可选 DLA（不保证延迟低于 GPU，
适用于释放 GPU 或降低功耗；不支持的层回退到 GPU）：

```bash
UFLDV2_DLA_CORE=0 UFLDV2_PRECISION=int8 \
UFLDV2_FORCE_REBUILD=1 bash scripts/deploy_jetson.sh
```

限制参见 NVIDIA 的
[Working with DLA](https://docs.nvidia.com/deeplearning/tensorrt/latest/inference-library/work-with-dla.html)。

正式测性能前先确认散热，并按设备支持的模式设置功耗和频率：

```bash
sudo nvpmodel -q --verbose
sudo nvpmodel -m 0
sudo jetson_clocks
sudo jetson_clocks --show
```

功耗模式以本机 `/etc/nvpmodel.conf` 和 NVIDIA
[Jetson power-mode 文档](https://docs.nvidia.com/jetson/archives/r38.4/DeveloperGuide/SD/TestPlanValidation.html#nvpmodel-power-modes)
为准。

不同 Jetson/JetPack 的实际 FPS 取决于型号、功耗模式、温度、相机分辨率和并发节点；
本 README 不拿 RTX 3060 数字冒充 Jetson 结果。

## ROS 2 运行

```bash
source /opt/ros/humble/setup.bash
source /home/wk/wk/ufld_v2/ros2_install/setup.bash
ros2 launch ufldv2_ros2 ufldv2.launch.py \
  input_topic:=/camera/image_raw \
  publish_overlay:=false
```

在 Jetson 上将第二行改为
`source /home/wk/wk/ufld_v2/ros2_install_jetson/setup.bash`。

launch 会按 INT8、优化 FP16、旧 FP16 的顺序选择包内存在的 engine。也可用
`engine_path:=/absolute/path/model.engine` 明确指定。接口如下：

- 输入：`/camera/image_raw`，`sensor_msgs/msg/Image`，可转为 `bgr8`
- 结构化输出：`/perception/ufldv2/lanes`，`ufldv2_ros2/msg/LaneArray`
- 调试叠加图：`/perception/ufldv2/overlay`，默认不发布

车道编号 0–3 从左到右，1、2 通常对应自车道左右边界。点坐标仍是原始图像像素；
接入规划控制前，需要结合相机内外参、地面模型/IPM 转换到 `base_link` 或道路坐标系。

稳态 ROS 2 端到端自检：

```bash
bash scripts/test_ros2_e2e.sh
```

本机最终结果为 4 条车道、INT8 TensorRT 1.926 ms、节点内部图像处理 E2E
2.458 ms；topic 为 `BEST_EFFORT + KEEP_LAST(1)`。测试输出在
`outputs/ros2_lane_sample.yaml`。

## 目录

- `src/preprocess.cu`：CUDA 融合预处理
- `src/detector.cpp`：TensorRT、CUDA Graph、内存复用及后处理
- `src/int8_calibrator.cpp`：视频/图片 INT8 entropy calibrator
- `src/engine_builder.cpp`：FP16、INT8、DLA engine 构建器
- `src/ros2_node.cpp`：ROS 2 低延迟节点
- `scripts/deploy_jetson.sh`：Jetson 自动架构部署入口
- `scripts/benchmark_dataset.sh`：完整可复现基准
- `scripts/generate_ppt_images.sh`：生成 8 张 PPT 效果图
- `outputs/challenge_fp16.jpg`、`outputs/challenge_int8.jpg`：留出帧可视化抽检

工程模型输入与官方 CULane 训练配置一致：先对应缩放到 1600×533，再取底部
320 行，并使用 ImageNet RGB 均值/方差归一化。
