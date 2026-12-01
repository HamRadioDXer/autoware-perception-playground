# FAST-Calib2 安装包说明

## 支持环境

- Ubuntu 22.04 amd64
- ROS2 Humble
- Python 3.10

安装包包含 FAST-Calib2 可执行文件、GUI、配置，以及完整 Livox 运行组件：`livox_ros_driver2` 节点、主库、CustomMsg/CustomPoint 类型支持、Python 消息模块和 Livox SDK 动态库。新机不需要另外安装或 source Livox 工作空间。ROS2、PCL、OpenCV、PyQt5、Open3D 等通用运行库由 Ubuntu/ROS 软件包管理器安装，不复制构建机上的系统动态库。

新版工作台还需要与 GUI 同级的 `ui_theme.py` 和 `ui_assets/`；CMake 会安装这些文件，打包脚本会检查完整性。SVG 控件符号依赖 `libqt5svg5`，已加入 `.deb` 与 `.run` 依赖列表。新版操作说明及截图随包放在 `share/doc/docs/` 中。仅更新源码不会改变已经生成的旧安装包，需要重新打包。

## Debian 安装包

推荐使用 `apt` 安装，以便自动解析依赖：

```bash
sudo apt install ./fast-calib2_latest_amd64.deb
fast-calib2
```

若系统尚未配置 ROS2 Humble 软件源，需要先配置软件源并安装 `ros-humble-ros-base`。

卸载：

```bash
sudo apt remove fast-calib2
```

## RUN 安装包

安装到默认目录 `/opt/fast-calib2`：

```bash
chmod +x fast-calib2_latest_amd64.run
sudo ./fast-calib2_latest_amd64.run --install-deps
fast-calib2
```

安装到用户指定目录，不创建系统链接：

```bash
./fast-calib2_latest_amd64.run --prefix "$HOME/opt/fast-calib2" --no-symlinks
"$HOME/opt/fast-calib2/bin/fast-calib2"
```

不使用 `--install-deps` 时，安装器只检查依赖并列出缺失软件包。

## 重新打包

先 source 可用的 `livox_ros_driver2` 工作空间，然后执行：

```bash
source /opt/ros/humble/setup.bash
source /path/to/livox_workspace/install/setup.bash
./scripts/package_fast_calib2.sh
```

已完成编译时可以跳过构建：

```bash
./scripts/package_fast_calib2.sh --skip-build
```

产物位于 `dist/`。`latest` 文件名始终指向最近一次成功构建的安装包。

## 可移植性边界

- 当前二进制面向 Ubuntu 22.04 amd64，不保证兼容 Ubuntu 20.04、24.04 或 ARM64。
- 安装路径不包含构建机的 `/home` 路径。
- 用户选择的 bag、图片和输出目录保存在当前用户的 Qt 配置中，不写入安装目录。
- 商业分发前仍需完成 GPLv2、Livox 驱动及第三方库授权审查。
