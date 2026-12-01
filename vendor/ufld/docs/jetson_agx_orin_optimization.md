# UFLDv2 在 Jetson AGX Orin 上实现毫秒级推理的优化指南

可以做到“单帧个位数毫秒”，但要把优化目标放在整条链路，而不只是 TensorRT
内核。RTX 3060 上的 1.8 ms 不能直接等同于 AGX Orin；Orin 最终性能要在目标
设备、实际相机和功耗模式下测量。

## 推荐的最优链路

理想数据流如下：

> 相机 ISP/硬解码 → NVMM/CUDA 显存 → 融合预处理 → TensorRT INT8 → 后处理
> → ROS 2 结构化车道线

全程避免把图像搬回普通 CPU 内存。

## 1. 固定 JetPack 软件栈

如果使用 JetPack 6.2.1，其官方组件包括 CUDA 12.6、TensorRT 10.3、cuDNN 9.3、
VPI 3.2 和 DLA 3.1，适合 ROS 2 Humble/Ubuntu 22.04。

参考：[JetPack 6.2.1 说明](https://docs.nvidia.com/jetson/jetpack/release-notes/index.html)

不要混装桌面版 CUDA/TensorRT，也不要把 RTX 3060 生成的 engine 拷到 Jetson。
TensorRT engine 应在 AGX Orin 本机、对应 JetPack 版本上重新生成。

参考：[TensorRT Engine Compatibility](https://docs.nvidia.com/deeplearning/tensorrt/latest/inference-library/engine-compatibility.html)

## 2. TensorRT 优先采用 INT8 混合精度

对于当前 UFLDv2：

- 固定 batch=1 和 1600×320 静态输入。
- 在 Orin 本机执行最高优化等级的 tactic 搜索。
- 使用实际车载相机采集的白天、夜间、阴影、雨天数据校准 INT8。
- 允许不适合 INT8 的 LayerNorm、分类头等层回退 FP16。
- engine 和执行上下文启动时创建一次，并常驻内存。
- 正式输出前预热几十帧并完成 CUDA Graph 捕获。
- 检查每层实际精度，不能只看“INT8 engine”文件名。

当前本机测试显示 INT8 比 FP16 降低约 30% 完整处理延迟，但留出场景存在一定
量化差异。因此 INT8 应以实车精度验收为准，FP16 作为安全回退。

## 3. 消除 ROS 2 图像复制

当前标准 `sensor_msgs/Image + cv_bridge` 链路仍会发生 CPU 图像访问和一次 staging
copy。AGX Orin 上进一步提速的关键是：

- CSI 相机使用 Argus/NVMM。
- H.264/H.265 视频使用 NVDEC，不使用 CPU 解码。
- 保持 NV12/RGBA 图像位于 `NvBufSurface`、EGLImage 或 CUDA memory。
- 相机、预处理和推理节点放在同一进程。
- ROS 2 使用 Isaac ROS NITROS 类型协商，实现 GPU buffer 零拷贝。
- QoS 使用 `BEST_EFFORT + KEEP_LAST(1)`，不让旧帧排队。
- 实车关闭叠加图、图像保存和逐帧日志。

NVIDIA 明确说明，NITROS 零拷贝要求相关节点运行于同一进程。

参考：[NITROS 文档](https://nvidia-isaac-ros.github.io/v/release-3.2/concepts/nitros/index.html)

如果是多路相机或 RTSP，DeepStream/GStreamer 更适合作为采集、硬解码和 NVMM
管线。

参考：[DeepStream 官方文档](https://docs.nvidia.com/metropolis/deepstream/dev-guide/index.html)

## 4. 预处理硬件选择

当前融合 CUDA kernel 已经是很好的方案：一次完成裁剪、缩放、颜色转换、归一化
和布局转换。

在 Orin 上还可以比较：

- CUDA：通常最容易与 TensorRT 保持同一 stream 和 CUDA Graph。
- VIC：适合 NV12 缩放、颜色转换，可以释放 GPU。
- VPI：适合把部分视觉操作放到 VIC/PVA，但跨 backend 或包装普通 host image 可能
  增加开销，必须实测。

参考：[VPI 性能说明](https://docs.nvidia.com/vpi/3.2/algo_performance.html)

不要为了“使用更多硬件单元”而增加格式转换；一次 GPU 融合操作往往比
CUDA→VPI→CUDA 更快。

## 5. GPU 与 DLA 的取舍

追求单路最低延迟，建议先使用 GPU INT8。

DLA 更适合：

- 多模型并行时释放 GPU；
- 降低功耗；
- 将车道检测与目标检测分配到不同计算单元。

UFLDv2 包含 LayerNorm、reshape/slice 和较大的全连接分类头，可能发生 DLA/GPU
分段执行；跨设备数据交换反而会增加延迟。只有确认大部分层实际运行在 DLA 后才
值得使用。

TensorRT 10.x 支持 GPU fallback；较新的 TensorRT 11 已取消 DLA 支持，需要结合
实际 JetPack 版本判断。

参考：[NVIDIA DLA 文档](https://docs.nvidia.com/deeplearning/tensorrt/latest/inference-library/work-with-dla.html)

## 6. 打开 AGX Orin 性能模式

测试前应：

- 选择 AGX Orin 支持的 MAXN/MAXN SUPER 模式；
- 锁定 CPU、GPU 和 EMC 高频；
- 使用主动散热；
- 用 `tegrastats` 检查 GR3D、EMC、温度和降频情况。

具体模式编号以设备的 `nvpmodel` 配置为准，不要照搬其他 Orin 型号。

参考：[AGX Orin 功耗与频率说明](https://docs.nvidia.com/jetson/archives/r39.2/DeveloperGuide/SD/PlatformPowerAndPerformance/JetsonOrinNanoSeriesJetsonOrinNxSeriesAndJetsonAgxOrinSeries.html)

## 7. 真正需要测量的指标

使用 Nsight Systems、TensorRT profiling 和 `tegrastats` 分别测量：

- 相机采集到 CUDA buffer；
- 预处理；
- TensorRT；
- D2H/后处理；
- ROS 2 发布；
- 完整 camera-to-lane 延迟；
- P50、P95、P99，而不只是平均值。

对当前工程而言，下一阶段最大的提升空间通常不是后处理，而是移除
`sensor_msgs/Image/cv_bridge` 的 CPU copy，改成 Argus/NVMM/NITROS 零拷贝。

完成零拷贝链路并使用 Orin 本机 INT8 engine 后，AGX Orin 达到稳定的个位数毫秒
推理是合理目标；具体是否能低于 5 ms，需要根据 32GB/64GB 型号、JetPack 版本及
相机分辨率实测。

## 8. 建议实施优先级

1. 在 AGX Orin 本机重新生成 FP16 和 INT8 engine，并完成实际相机数据校准。
2. 设置合适的 MAXN/MAXN SUPER 模式、固定频率并保证散热。
3. 保留当前 CUDA 融合预处理、固定内存复用和 CUDA Graph。
4. 将相机输入从普通 `sensor_msgs/Image` 升级为 Argus/NVMM/NITROS 零拷贝。
5. 用 Nsight Systems 定位真实瓶颈，分别统计推理和 camera-to-lane 延迟。
6. 比较 GPU INT8 与 DLA+GPU fallback；仅在实测有收益时采用 DLA。
7. 如果仍无法满足目标，再考虑缩小输入、减少锚点或压缩分类头，但这些改动需要
   重新训练和精度验证。
