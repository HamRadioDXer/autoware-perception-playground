# EXP07 真实道路交通标志课程数据

本次交付把 EXP07 默认训练素材扩展为 **GTSDB 真实道路全景图片**。课程版本为 `gtsdb-4class-v1`，包含 **899 张图片、1,211 个框、159 张无目标图片**，固定划分为 **480 张训练、120 张验证、299 张测试**。图像尺寸保持 **1360×800**；目标是检测标志的位置并识别禁令、警告、指示、其他四个大类。

这些数量来自已生成的 [manifest.json](../data/vision-course/gtsdb/manifest.json)，核查日期为 2026-10-16。训练指标必须另行引用实际模型和测试运行；本说明仅记录数据准备，不预填准确率、mAP 或训练通过结论。

## 来源与使用说明

- 作者维护的入口：[GermanTrafficSignBenchmarks](https://github.com/houbensebastian/GermanTrafficSignBenchmarks)。
- 原作者发布、哥本哈根大学托管的 [ERDA 归档](https://sid.erda.dk/public/archives/ff17dc924eba88d5d01a807357d6614c/published-archive.html)，DOI 为 [10.17894/UCPH.358970EB-0474-4D8F-90B5-3F124D9F9BC6](https://doi.org/10.17894/UCPH.358970EB-0474-4D8F-90B5-3F124D9F9BC6)。
- 使用的完整原始包：[FullIJCNN2013.zip](https://sid.erda.dk/public/archives/ff17dc924eba88d5d01a807357d6614c/FullIJCNN2013.zip)，1,661,866,983 字节。使用 ZIP 内的 `FullIJCNN2013/gt.txt`，未使用第三方重新标注包。
- 原始许可说明已保存在 [SOURCE_README.txt](../data/vision-course/gtsdb/SOURCE_README.txt)，原始完整标注在 [source-gt.txt](../data/vision-course/gtsdb/source-gt.txt)。原始 ZIP 也继续保留。

原始 README 的授权原文为：

> You are free to use this data package for any purpose you like.

作者请求科学发表时引用以下论文。此处保留原始授权声明，不将数据改称 CC BY、GPL 或“仅研究用途”许可：

S. Houben, J. Stallkamp, J. Salmen, M. Schlipsing, C. Igel. *Detection of Traffic Signs in Real-World Images: The German Traffic Sign Detection Benchmark*. International Joint Conference on Neural Networks, 2013. DOI: 10.1109/IJCNN.2013.6706807.

原始数据拍摄于德国道路，包含自然光照、远近和背景变化。它适合真实图片上的教学训练与评估，但不应把四大类检测表述为 43 个具体标志的语义识别，也不应据此宣称已经验证中国道路、夜间、雨雪或实车部署的泛化效果。[作者论文](https://www.ini.rub.de/upload/file/1513161925_2704bd88a6393fc79aa3/Houben-2013-IJCNN-DetectionofTrafficSignsinReal-WorldImagesTheGermanTrafficSignDetectionBenchmark.pdf)

## 原始材料核验与重复图像处理

本次下载的完整归档有 900 张全景图片，编号 `00000–00899`，包含 1,213 个目标框，原始类别 `0–42` 全部出现。原训练部分 `00000–00599` 有 600 张、852 个框；原测试部分 `00600–00899` 有 300 张、361 个框。论文早期统计和当前发布标注存在数量差异，本课程以本次下载文件及其哈希为准。

**不要把归档页面独立下载的 `gt.txt` 当作完整测试真值。** 本次核查发现，该独立文件实际仅含 `00000–00599` 的 852 条训练标注，尽管页面描述将其称作测试标注。构建脚本只读取 Full ZIP 内的完整 `gt.txt`，并检查 1,213 条框、43 个细类和 900 个精确图像编号。

像素去重发现 `00613.ppm` 与 `00881.ppm` 解码后的完整图像完全相同，且两张均在官方测试部分。每张图都有两个原始类别 5（限速 80）的目标，其中一个框的左右坐标相差 1 px：

```text
00613.ppm;1132;561;1169;598;5
00881.ppm;1131;561;1168;598;5

00613.ppm;478;546;513;581;5
00881.ppm;478;546;513;581;5
```

课程按确定规则保留较小编号 `00613` 的图片和标注，将 `00881` 的重复图片及其两个框移出课程包。原始归档和 `source-gt.txt` 中仍保留两份来源；清单中的 `split_policy.quarantine` 记录排除项、原因和组编号。没有把这一重复测试图片移入训练，也没有将两套略有差异的框叠加到同一图片。

因此，本课程结果应称为 **GTSDB 四大类、去重后 299 张保留测试集的结果**，不能宣称是在官方原样 300 张测试集上的原始竞赛成绩。

## 类别映射与实际统计

四大类按照作者维护页面中的 corrected grouping 和原始 README 映射。`other_sign` 保留原比赛三大类以外的标志，防止把停车、让行、禁止驶入等已标注目标误当背景。

- **0 · prohibitory · 禁令标志**：原始类别 `0, 1, 2, 3, 4, 5, 7, 8, 9, 10, 15, 16`。训练 211 张含该类图像 / 324 框；验证 53 张 / 72 框；测试 117 张 / 159 框。合计 381 张含该类图像、555 框。
- **1 · danger · 警告标志**：原始类别 `11, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31`。训练 100 张 / 120 框；验证 25 张 / 36 框；测试 53 张 / 63 框。合计 178 张含该类图像、219 框。
- **2 · mandatory · 指示标志**：原始类别 `33, 34, 35, 36, 37, 38, 39, 40`。训练 80 张 / 88 框；验证 20 张 / 26 框；测试 42 张 / 49 框。合计 142 张含该类图像、163 框。
- **3 · other_sign · 其他标志**：原始类别 `6, 12, 13, 14, 17, 32, 41, 42`。训练 113 张 / 147 框；验证 28 张 / 39 框；测试 73 张 / 88 框。合计 214 张含该类图像、274 框。

“含该类图像数”表示至少含一个该类框的图片数量；一张图片可以有多个类别，因此不能把四类图像数相加当作数据集总图片数。框数可以相加。

按固定集合统计：

- **训练**：480 张、679 框，其中 74 张无目标图片。
- **验证**：120 张、173 框，其中 20 张无目标图片。
- **测试**：299 张、359 框，其中 65 张无目标图片。
- **总计**：899 张、1,211 框，其中 159 张无目标图片。

无目标图片有显式空标签文件。导入后它们是“已确认无目标”，不是“尚未标注”。部分原始细类样本数量很少，因此本版本采用四大类，不把小样本的 43 类细分训练作为默认课程门槛。

## 固定划分、转换与后台关联

构建使用种子 `42`，只从原官方 600 张训练图片中划出 20% 作为验证数据，形成 480/120；官方测试边界保持，去重后保留的 299 张测试图全部仍在测试集合。

脚本先基于解码图像的像素 SHA-256 和 64 位 dHash 建组，dHash 汉明距离不大于 2 的图片必须属于同组。若组跨越原训练和官方测试边界，保留测试侧并隔离训练侧；本次实际只发现上述一组测试集内部重复，没有发现需隔离的跨边界近似图像。dHash 是近似检查工具，这一结果不等于证明所有视觉相似场景都已被发现。

原作者说明同一物理标志若重复出现，其原始训练/测试归属保持一致；本课程保留这个边界，不把 900 张图重新按默认 70/15/15 随机打散。相似组和固定划分均写入清单。平台导入时从已校验的服务器清单赋予 split，后续冻结版本继续保留；学生上传的任意 ZIP 目录名不能自行指定可信课程划分。

转换规则如下：

1. OpenCV 将原 PPM 解码为原分辨率图像，写为 PNG，不裁剪、不缩放、不增强。文件 SHA-256 和解码像素 SHA-256 分别保存，像素哈希使用和视觉运行环境相同的 `pixel_hash()`。
2. 原 GT 的右、下坐标为包含边界像素的坐标。按 `x2 = right + 1`、`y2 = bottom + 1` 转成半开边界，再生成归一化 YOLO `class cx cy width height`，保存十位小数。该约定与[作者 C++ IoU 计算](https://github.com/houbensebastian/GermanTrafficSignBenchmarks/blob/main/GTSDB_CppCode/src/gtdsbTools.cpp#L93)一致。
3. 课程包使用 `images/train|val|test`、`labels/train|val|test` 和只含类别名称的 `data.yaml`；平台重新生成求解器所需配置，不执行上传配置中的下载代码。
4. 清单保留每张图的原始 ID、原始细类、四类框、尺寸、文件哈希、像素哈希、dHash、分组和固定 split。导入任务还会核验课程包哈希以及导入图片和框与冻结清单的一致性。

学生可以核对或修改标注；修改后需要生成新冻结版本，旧训练版本和模型不被覆盖。评估应使用所选模型关联的冻结测试集合，测试数据不参与训练、模型选择或早停。

## 部署与重建

以下命令从平台目录运行，使用现有视觉虚拟环境，不需要 Docker，也不会自行启动模型训练或修改学生记录。原始下载约 1.66 GB，课程包约 1.33 GB；构建还会保存 900 张 PNG 中间图，按实际部署预留足够磁盘空间。

```bash
cd /home/wk/nvidia-orinx-aw-0.47-src/src/autonomous_teaching_platform
mkdir -p data/vision-course/gtsdb/source
curl --fail --location --retry 3 --continue-at - \
  'https://sid.erda.dk/public/archives/ff17dc924eba88d5d01a807357d6614c/FullIJCNN2013.zip' \
  --output data/vision-course/gtsdb/source/FullIJCNN2013.zip

sha256sum --check <<'SHA256'
45faf2894b9fc455d14ecaa7942e976992b55ca54ee7184a2fbaf2cfef9e4c7b  data/vision-course/gtsdb/source/FullIJCNN2013.zip
SHA256

/home/wk/wk/yolo26/.venv-ultralytics/bin/python scripts/prepare_gtsdb_course.py \
  --source data/vision-course/gtsdb/source/FullIJCNN2013.zip \
  --output data/vision-course/gtsdb
```

构建程序为 [scripts/prepare_gtsdb_course.py](../scripts/prepare_gtsdb_course.py)。本次环境为 Python 3.10.12、OpenCV 4.11.0、NumPy 1.26.4、PyYAML 6.0.3。相同数据、脚本及依赖下使用固定种子和 ZIP 时间戳重建；跨依赖版本时 PNG 编码文件哈希可能变化，因此同时保留像素哈希，并为有意变更重新发布版本。

输出目录包含：

```text
data/vision-course/gtsdb/
  source/FullIJCNN2013.zip
  prepared-images/gtsdb-00000.png ... gtsdb-00899.png
  SOURCE_README.txt
  source-gt.txt
  manifest.json
  gtsdb-teaching.zip
```

`prepared-images` 是全部 900 张原图的无损转换中间材料；正式课程 ZIP 和 manifest 只包含去重后 899 张。请以 ZIP/manifest 为导入材料，不把中间目录当作已完成去重的训练集。

后台使用配置 `data_root` 下的 `vision-course/gtsdb`。部署时将相互匹配的 `manifest.json` 与 `gtsdb-teaching.zip` 放入该目录。构建代码的默认输出适合本机目录；其他 `data_root` 应显式指定 `--output`。避免在课程包正在被导入时覆盖这两个文件；可先在独立目录构建和校验后一起部署。

启动平台后，学生从 EXP07“数据”页点击“载入真实交通标志数据”，等待后台导入完成，核对 899 / 480 / 120 / 299 的数量，再进入训练。重建课程包不会自动替换已领取会话中的数据、重新训练模型或改写历史成绩。平台启动命令见 [EXP07_GUIDE.md](EXP07_GUIDE.md)。

## 本次材料及代码 SHA-256

以下为 2026-10-16 交付记录；数据哈希也记录在 manifest 中。代码后续修改时应更新本节或在新版本验收记录中记录新的代码哈希。

```text
45faf2894b9fc455d14ecaa7942e976992b55ca54ee7184a2fbaf2cfef9e4c7b  source/FullIJCNN2013.zip
fc6b3145f33326f2d806996ad6f77edfb0acc285064135d6de6422eb9264744d  gtsdb-teaching.zip
cc3ed8de278ea9172d44a8ca2214bfd1401f7c92b8bb3d9d42a894b3d3d6867f  manifest.json
2454d513bdc02b2a1dc3e11da30d551cf7abcbc35899ab8ec2ef605ce9ff0187  SOURCE_README.txt
43e91e93cf8c5d8e2391b6faf81b6e3c7800445f3a872beeff7cbde5f832cc3e  source-gt.txt

93409a08ced7dfb72ffa9ca8840d62155743988942924b0ed81d497fdf8ee79a  scripts/prepare_gtsdb_course.py
8e55ae779cc72eebb6952fe64813d858be7114bb06bd7a24484cbd6adb1f3b82  backend/app/vision_presets.py
469571ba6ffe4b1242d3527b5175b9c957c2970f7b721564bea4497e129d0c53  backend/app/vision_runtime.py
d1c8c856a1cbfb24c6cd4079ccef16cf8c5fe0123054ac0e7baa9d508f1b7362  backend/app/calibration_runtime.py
```

课程包大小为 **1,329,601,150 字节**。每张课程图像的 SHA-256、像素 SHA-256 及框内容在 manifest 的 `images` 字段中，可逐项追溯；原始 ZIP 的像素及标注不被覆盖。

## 训练与测试记录

本说明不将完成数据准备等同于训练或模型效果验收。后续真实训练记录应包含模型/数据版本、轮数和输入尺寸、训练/验证损失、299 张保留测试集的实际指标、逐类指标、代表性误检漏检，以及运行 ID 和产物哈希。尚未产生的训练结果不在此预填。
