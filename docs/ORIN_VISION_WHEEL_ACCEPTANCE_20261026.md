# Orin 视觉预编译环境验收：2026-10-26

本记录验证替换 PyTorch 安装方式后的 GPU 训练、测试与推理兼容性，不代表 EXP01–EXP08 整套移植或真实相机验收完成。原生 ROS／标定模块仍在构建，UFLD 路测视频及完整教师复核另行记录。

## 环境及安装方式

- 目标：`jetson@192.168.3.196`，AGX Orin，ARM64，Python 3.10，CUDA 12.6。
- 原计划固定 PyTorch 2.7.1／torchvision 0.22.1 源码编译。经用户确认，Orin 改为 Jetson AI Lab 预编译的 PyTorch 2.8.0／torchvision 0.23.0；Ultralytics 保持 8.4.146。
- 下载来源及 SHA256：`deploy/bundle/jetson-wheels.json`。两个 wheel 均已逐字节校验。
- 安装目录：`/home/jetson/teaching-platform/.venv-vision`。未替换系统 PyTorch 或 X86 环境。
- 停止原 2.7.1 编译，保留对象缓存；默认安装入口不再启动框架编译。源码编译仍可显式选择。
- wheel 下载并传至目标机之后，安装及 GPU 自检阶段共 49.585 秒。该时间不包含下载、网络传输或此前系统依赖准备。

## 实测结果

CUDA 矩阵乘法与 torchvision CUDA NMS 均通过；运行记录识别到 GPU `Orin`，PyTorch 2.8.0／CUDA 12.6，无 CPU 回退。

通过平台真实 API 在隔离数据库中执行图片导入、标注修订、旧版本冲突检查、数据版本冻结、GPU 训练、保留测试集评估与自训模型推理。生成交通锥样例共 60 张，划分为训练 42 张、验证 9 张、测试 9 张；3 轮、640 输入尺寸、batch 4、固定种子 42。训练阶段 37.371 秒，测试评估 9.782 秒，自训模型单图任务 4.811 秒。各任务返回成功并保存模型、逐图预测和实际运行身份。

这是短训练兼容性检查。测试集 mAP50 约 0.01146，不能据此宣称模型识别效果达标，也不能将生成样例作为真实场景泛化能力证明。没有降低实验评分阈值，没有创建正式学生成绩。

另用原 YOLO26n 权重处理 KITTI Tracking 两段数据中的 4 张真实道路图像：`0000-000000`、`0000-000050`、`0002-000000`、`0002-000046`。结果依次产生 7、7、3、1 个检测框，帧 ID 与输入一致；模型推理耗时分别为 26.388、25.942、26.451、26.233 ms。此处未做检测准确率评估，也不将单模型耗时解释为六路相机、页面播放或完整融合链路帧率。

迁移回归中发现并补齐 EXP08 的 `fusion_ws/sources.json` 打包遗漏；调整部署测试的环境变量隔离，并在视觉环境就绪后重跑原失败的 11 项后台检查，全部通过。新增 wheel 缓存与哈希边界测试在 X86 通过；打包相关测试共 12 项通过。

## 证据与复现

精简实测值见 `docs/acceptance/orin-20261026/vision-prebuilt.json`。目标机保留以下完整记录：

- `var/wheels/vision-gpu-check.json`、`vision.lock.txt`、`SHA256SUMS`。
- `var/acceptance/vision-prebuilt-20261026/verification.json`：训练、测试、自训模型预测及生成数据范围。
- `var/acceptance/vision-real-images-20261026/`：输入哈希、真实图像识别结果及叠加图片。
- `var/deployment/vision-build.json`、`vision-training-acceptance.json`、`vision-real-images.json`：阶段终态、耗时、日志和温度／内存采样。

```bash
./manage.sh build --component vision

# 可在新的隔离目录复验短训练链路，不包含车道线／提交／教师复核：
set -a
source .env
set +a
.venv/bin/python scripts/verify_exp07_offline.py --epochs 3 --training-only \
  --output var/acceptance/vision-new-check
```

原完整验收命令不带 `--training-only`，仍要求完成 UFLD、提交、教师复核与报告。切换运行环境后的课程参考发布也仍需单独完成。
