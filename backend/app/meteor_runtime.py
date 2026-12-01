"""EXP10 host coordinator. Engines ONLY execute inside the fail-closed sandbox.

This process has platform privileges but never deserializes TensorRT engines.
The native child sees only system libraries, fixed plugins, one model/scene,
and its own output/cache. Browser data never becomes argv or a host path.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import resource
import shutil
import signal
import stat
import subprocess
import sys
import time

from .calibration_runtime import Controls, Cancelled, sha256_file, verify_hashes, write_json

ROOT = Path(__file__).resolve().parents[2]
CAMERAS = ("CAM_FRONT_WIDE", "CAM_FRONT_LEFT", "CAM_FRONT_RIGHT", "CAM_BACK_WIDE",
           "CAM_BACK_LEFT", "CAM_BACK_RIGHT", "CAM_FRONT_NARROW", "CAM_BACK_NARROW")
VISIBLE = ("CAM_FRONT_LEFT", "CAM_FRONT_WIDE", "CAM_FRONT_RIGHT", "CAM_BACK_LEFT", "CAM_BACK_WIDE", "CAM_BACK_RIGHT")
MODEL_FILES = ("backbone_b4_dla_int8.engine", "gpu_tail_int8.engine", "calibration.json")
PLUGINS = ("libdla_normalize.so", "libmeteor_lift.so")
DEFAULTS = {"det2d": .30, "vehicle": .35, "vru": .15}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def safe_file(root, relative):
    root = Path(root).resolve()
    rel = Path(relative)
    if rel.is_absolute() or ".." in rel.parts:
        raise ValueError("材料路径不在本次任务目录内")
    path = root / rel
    if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root):
        raise ValueError("材料缺失或引用了目录外的文件：" + rel.name)
    return path.resolve()


def parameters(req):
    values = req.get("parameters", DEFAULTS)
    if set(values) != set(DEFAULTS):
        raise ValueError("推理参数集合不正确")
    for value in values.values():
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not .05 <= value <= .95 or abs(value * 20 - round(value * 20)) > 1e-7:
            raise ValueError("置信度阈值必须为 0.05–0.95，步长 0.05")
    mode = req.get("mode", "baseline")
    if mode not in ("baseline", "threshold", "occlusion"):
        raise ValueError("不支持的推理任务类型")
    mask = req.get("masked_camera")
    if (mode == "occlusion" and mask not in VISIBLE) or (mode != "occlusion" and mask is not None):
        raise ValueError("遮挡相机与任务类型不一致")
    return dict(values), mode, mask


@contextmanager
def resource_lock(control):
    # Same lock used by EXP06/07/08 native runtimes and administrative jobs.
    with Path(f"/tmp/autonomous-teaching-exp06-native-{os.getuid()}.lock").open("a+") as stream:
        while True:
            control.check()
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                control.stage("等待本机感知计算资源", progress=0)
                time.sleep(.25)
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def tree_bytes(path):
    total, count = 0, 0
    for _, directories, files, descriptor in os.fwalk(path, follow_symlinks=False):
        count += len(directories)
        if count > 100000:
            raise ValueError("缓存目录数量超出限制")
        for name in files:
            count += 1
            if count > 100000:
                raise ValueError("缓存文件数量超出限制")
            try:
                entry = os.stat(name, dir_fd=descriptor, follow_symlinks=False)
            except FileNotFoundError:
                continue
            if stat.S_ISREG(entry.st_mode):
                total += entry.st_size
    return total


def read_child_file(root_fd, relative, limit):
    """Open every component relative to a retained fd, never following links.

    Native output is untrusted while an uploaded engine is running. Only these
    bounded bytes cross into the host-only publication directory.
    """
    relative = Path(relative)
    if relative.is_absolute() or not relative.parts or any(p in ("..", ".") for p in relative.parts):
        raise ValueError("原生材料路径无效")
    descriptor = os.dup(root_fd)
    try:
        for part in relative.parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        leaf = os.open(relative.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=descriptor)
        with os.fdopen(leaf, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
                raise ValueError("原生材料文件类型或大小无效")
            content = stream.read(limit + 1)
            if len(content) > limit:
                raise ValueError("原生材料超出大小限制")
            return content
    finally:
        os.close(descriptor)


def inference_mode(result, expected):
    inferred, reused = result.get("raw_inferred_frames"), result.get("raw_reused_frames")
    if type(inferred) is not int or type(reused) is not int or min(inferred, reused) < 0 or inferred + reused != expected:
        raise ValueError("原始推理与缓存复用计数不完整")
    return "raw_reprocess" if inferred == 0 else "native" if reused == 0 else "mixed"


def host_lock_file(path):
    """Locks stay outside writable native mounts; never follow a replaced inode."""
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    if not stat.S_ISREG(os.fstat(descriptor).st_mode):
        os.close(descriptor)
        raise ValueError("缓存锁文件类型无效")
    return os.fdopen(descriptor, "a+")


@contextmanager
def raw_cache(root, key, limit, expected_bytes):
    """Global serialized eviction; active entries are protected by a kernel lock."""
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    if not key or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for c in key):
        raise ValueError("缓存身份无效")
    locks = root / ".locks"
    if locks.is_symlink():
        raise ValueError("缓存锁目录无效")
    locks.mkdir(exist_ok=True)
    with host_lock_file(root / ".catalog.lock") as catalog:
        fcntl.flock(catalog, fcntl.LOCK_EX)
        target = root / key
        if target.is_symlink():
            raise ValueError("缓存目录无效")
        target.mkdir(exist_ok=True)
        pin = host_lock_file(locks / (key + ".lock"))
        fcntl.flock(pin, fcntl.LOCK_EX)
        try:
            entries = [p for p in root.iterdir() if p.is_dir() and not p.is_symlink() and not p.name.startswith(".")]
            total = sum(tree_bytes(p) for p in entries)
            reserve = max(0, expected_bytes - tree_bytes(target))
            for entry in sorted((p for p in entries if p != target), key=lambda p: p.stat().st_mtime):
                if total + reserve <= limit:
                    break
                with host_lock_file(locks / (entry.name + ".lock")) as other:
                    try:
                        fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        continue
                    size = tree_bytes(entry)
                    shutil.rmtree(entry)
                    total -= size
            if total + reserve > limit:
                raise ValueError("原始结果缓存空间不足，正在使用的材料不会被清理")
        except BaseException:
            pin.close()
            raise
        finally:
            fcntl.flock(catalog, fcntl.LOCK_UN)
    try:
        yield target
    finally:
        os.utime(target, None)
        pin.close()


def installed_identity(binary, plugin_root):
    runtime = {"architecture": platform.machine(), "native_sha256": sha256_file(binary),
               "runtime_sha256": sha256_file(binary),
               "adapter_sha256": sha256_file(Path(__file__)),
               "resource_guard_sha256": sha256_file(Path(__file__).with_name('meteor_resource_guard.py')),
               "plugin_hashes": {p: sha256_file(plugin_root / p) for p in PLUGINS}}
    result = subprocess.run(["dpkg-query", "-W", "-f=${Version}", "libnvinfer10"], capture_output=True, text=True, check=False)
    runtime["tensorrt_version"] = result.stdout.strip() if result.returncode == 0 else "unavailable"
    for key, path in (("jetson_linux", "/etc/nv_tegra_release"), ("cuda", "/usr/local/cuda/version.json")):
        if Path(path).is_file():
            runtime[key] = Path(path).read_text()[:4000]
    power_tool = shutil.which("nvpmodel")
    if power_tool:
        try:
            power = subprocess.run([power_tool, "-q"], capture_output=True, text=True, timeout=3, check=False)
            if power.returncode == 0:
                runtime["power_mode"] = power.stdout.strip()[:500]
        except subprocess.TimeoutExpired:
            pass
    return runtime


def prepare_assets(req, output, plugin_root, identity):
    model_root = Path(req["model"]["root"]).resolve()
    manifest_path = safe_file(model_root, "model_manifest.json")
    expected = req["model"].get("manifest_sha256")
    if expected and sha256_file(manifest_path) != expected:
        raise ValueError("模型清单在排队后发生变化")
    manifest = json.loads(manifest_path.read_text())
    if manifest.get("schema_version") != 1 or manifest.get("camera_order") != list(CAMERAS):
        raise ValueError("模型版本或八路相机顺序不兼容")
    if manifest.get("semantic_contract_version") != "meteor-bevlane-v1":
        raise ValueError("模型输出类别定义与课程语义约定不一致")
    runtime = manifest.get("runtime", {})
    if runtime.get("architecture") != "aarch64" or runtime.get("plugin_hashes") != identity["plugin_hashes"]:
        raise ValueError("模型要求的平台或固定插件版本不一致")
    if runtime.get("tensorrt_version") != identity["tensorrt_version"]:
        raise ValueError("模型 TensorRT 版本与当前主机不一致")
    declared = manifest.get("files", {})
    if set(declared) != set(MODEL_FILES):
        raise ValueError("模型包必需文件不完整或包含未允许的文件")
    files = {}
    for name in MODEL_FILES:
        path = safe_file(model_root, name)
        if sha256_file(path) != declared[name]:
            raise ValueError("模型文件校验失败：" + name)
        files[name] = path
    dataset = Path(req["dataset"]["root"]).resolve()
    scene = json.loads(safe_file(dataset, "manifest.json").read_text())
    calibration = json.loads(files["calibration.json"].read_text())
    if calibration.get("cams") != scene.get("cams"):
        raise ValueError("模型固化的投影几何与课程标定不一致")
    for name in PLUGINS:
        files[name] = (plugin_root / name).resolve()
    # Generated by the host, never loaded from an uploaded launch script.
    assets = output / "assets.json"
    write_json(assets, {"version": "3.0.0", "calibration_domain": "dataset_replay", "camera_order": list(CAMERAS),
                        "files": [{"name": name, "sha256": sha256_file(path)} for name, path in files.items()]})
    files["assets.json"] = assets
    return files, manifest


def sandbox_command(binary, assets, scene, output, cache, args):
    helper = Path("/usr/local/libexec/atp-meteor-bwrap")
    elevated = helper.is_file() and helper.stat().st_uid == 0 and bool(helper.stat().st_mode & stat.S_ISUID) and not bool(helper.stat().st_mode & 0o027)
    executable = str(helper) if elevated else shutil.which("bwrap")
    if not executable:
        raise ValueError("模型隔离环境不可用：缺少 bubblewrap，未执行上传模型")
    namespaces = ["--unshare-pid", "--unshare-net", "--unshare-ipc", "--unshare-uts"] if elevated else ["--unshare-all"]
    cmd = [executable, "--die-with-parent", "--new-session", *namespaces, "--clearenv",
           "--setenv", "PATH", "/usr/bin:/bin", "--setenv", "HOME", "/tmp",
           "--setenv", "OMP_NUM_THREADS", "2", "--setenv", "OPENBLAS_NUM_THREADS", "2",
           "--setenv", "CUDA_CACHE_DISABLE", "1",
           "--setenv", "LD_LIBRARY_PATH", "/assets:/usr/local/cuda/lib64:/usr/lib/aarch64-linux-gnu/nvidia:/usr/lib/aarch64-linux-gnu/tegra:/usr/lib/aarch64-linux-gnu",
           "--ro-bind", "/usr", "/usr"]
    for name in ("bin", "sbin", "lib", "lib64"):
        path = Path("/") / name
        if path.is_symlink():
            cmd += ["--symlink", os.readlink(path), str(path)]
        elif path.exists():
            cmd += ["--ro-bind", str(path), str(path)]
    cmd += ["--dir", "/etc"]
    for path in ("/etc/ld.so.cache", "/etc/ld.so.conf", "/etc/ld.so.conf.d", "/etc/nv_tegra_release"):
        if Path(path).exists():
            cmd += ["--ro-bind", path, path]
    cmd += ["--proc", "/proc", "--dev", "/dev", "--ro-bind", "/sys", "/sys", "--tmpfs", "/tmp", "--dir", "/run"]
    for path in sorted(Path("/dev").iterdir()):
        if path.name.startswith(("nvhost", "nvmap", "nvidia")) or path.name == "dri":
            cmd += ["--dev-bind", str(path), str(path)]
    cmd += ["--dir", "/assets", "--dir", "/runtime"]
    for name, path in assets.items():
        cmd += ["--ro-bind", str(path), "/assets/" + name]
    cmd += ["--ro-bind", str(binary), "/runtime/meteor_teaching", "--ro-bind", str(scene), "/scene",
            "--bind", str(output), "/output", "--bind", str(cache), "/cache", "--chdir", "/output",
            "/runtime/meteor_teaching", "--assets", "/assets", "--scene", "/scene", "--output", "/output", "--raw-cache", "/cache"]
    return cmd + args


def resource_scope_command(command):
    """Put only the untrusted child tree in a fail-closed kernel resource scope."""
    import uuid
    executable = shutil.which('systemd-run')
    if not executable:
        raise ValueError('模型资源隔离不可用：缺少 systemd-run，未执行模型')
    guard = Path(__file__).with_name('meteor_resource_guard.py')
    return [executable, '--user', '--scope', '--quiet',
            '--unit=atp-meteor-' + uuid.uuid4().hex,
            '--property=MemoryMax=8589934592', '--property=MemorySwapMax=0',
            '--property=TasksMax=128', '/usr/bin/python3', str(guard), *command]


def resource_scope_environment():
    # Only the host launcher sees the user-manager socket; bwrap clears this
    # environment and never mounts /run/user or a writable host cgroup tree.
    return {'PATH': '/usr/bin:/bin', 'XDG_RUNTIME_DIR': '/run/user/' + str(os.getuid())}


def resource_sample():
    sample = {"at": time.time(), "load": list(os.getloadavg())}
    try:
        mem = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
        sample["available_memory_bytes"] = int(mem["MemAvailable"].split()[0]) * 1024
        sample["total_memory_bytes"] = int(mem["MemTotal"].split()[0]) * 1024
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        cpu = Path("/proc/stat").read_text().splitlines()[0].split()[1:]
        sample["cpu_ticks"] = [int(v) for v in cpu[:8]]
        sample["network_bytes"] = {}
        for line in Path("/proc/net/dev").read_text().splitlines()[2:]:
            name, counters = line.split(":", 1)
            fields = counters.split()
            sample["network_bytes"][name.strip()] = {"rx": int(fields[0]), "tx": int(fields[8])}
        sample["disk_bytes"] = {}
        for line in Path("/proc/diskstats").read_text().splitlines():
            fields = line.split()
            if fields[2].startswith(("nvme", "sd", "mmc")):
                sample["disk_bytes"][fields[2]] = {"read": int(fields[5]) * 512, "write": int(fields[9]) * 512}
    except (OSError, ValueError, IndexError, TypeError):
        pass
    sample["temperature_c"] = {}
    for directory in Path("/sys/class/thermal").glob("thermal_zone*"):
        try:
            sample["temperature_c"][(directory / "type").read_text().strip()] = int((directory / "temp").read_text()) / 1000
        except (OSError, ValueError, TypeError):
            pass
    return sample


def asset_paths(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for nested in value.values():
            yield from asset_paths(nested)


def resource_summary(samples):
    """Whole-host observations, never attributed solely to the model process."""
    result = {"resource_scope": "host", "resource_samples": len(samples)}
    memory = [(s["total_memory_bytes"] - s["available_memory_bytes"]) / 1024**2
              for s in samples if "total_memory_bytes" in s and "available_memory_bytes" in s]
    temperatures = [t for s in samples for t in s.get("temperature_c", {}).values()]
    if memory:
        result["memory_mb"] = round(max(memory), 1)
    if temperatures:
        result["temperature_c"] = max(temperatures)
    cpu = [s["cpu_ticks"] for s in samples if len(s.get("cpu_ticks", [])) == 8]
    if len(cpu) > 1:
        ticks = [b - a for a, b in zip(cpu[0], cpu[-1])]
        if sum(ticks) > 0:
            result["cpu_percent"] = round(100 * (sum(ticks) - ticks[3] - ticks[4]) / sum(ticks), 2)
    if len(samples) > 1:
        first, last = samples[0], samples[-1]
        elapsed = last["at"] - first["at"]
        if elapsed > 0:
            for field, label in (("disk_bytes", "disk_bytes_per_sec"), ("network_bytes", "network_bytes_per_sec")):
                result[label] = {name: {key: max(0, value - first.get(field, {}).get(name, {}).get(key, value)) / elapsed
                                       for key, value in counters.items()}
                                 for name, counters in last.get(field, {}).items()}
    return result


def collect_frames(source_fd, native, expected, known, hashes, floor=0, control=None, max_frames=None):
    end = len(expected) if max_frames is None else min(len(expected), len(known) + max_frames)
    for index in range(len(known), end):
        if control:
            control.check()
        content = None
        for width in (4, 6):
            relative = Path("frames") / f"{index:0{width}d}" / "frame.json"
            try:
                content = read_child_file(source_fd, relative, 2 * 1024**2)
                break
            except FileNotFoundError:
                continue
        if content is None:
            break
        frame = json.loads(content)
        if frame.get("frame_index") != index or str(frame.get("source_frame_id")) != str(expected[index]):
            raise ValueError("逐帧结果顺序或来源身份不一致")
        cams = frame.get("assets", {}).get("cameras", {})
        if set(cams) != set(VISIBLE):
            raise ValueError("结果缺少六路显示图像")
        asset_hashes = {}
        materials = list(asset_paths(frame.get("assets", {})))
        if len(materials) > 80:
            raise ValueError("逐帧材料数量超出限制")
        path = native / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        for asset in materials:
            asset_path = Path(asset)
            if asset_path.parent != relative.parent or asset_path.suffix not in (".png", ".jpg", ".bin"):
                raise ValueError("显示材料必须属于同一帧目录")
            if asset in asset_hashes:
                continue
            data = read_child_file(source_fd, asset, 16 * 1024**2)
            if shutil.disk_usage(native).free < floor + len(data):
                raise ValueError("发布逐帧材料时磁盘空间不足，任务已停止")
            # This directory is deliberately absent from every child mount.
            material = native / asset
            material.write_bytes(data)
            hashes[str(material)] = hashlib.sha256(data).hexdigest()
            asset_hashes[asset] = hashes[str(material)]
        frame.update(frame_id=str(expected[index]), index=index, asset_hashes=asset_hashes)
        write_json(path, frame)
        hashes[str(path)] = sha256_file(path)
        known.append({"id": str(expected[index]), "index": index, "path": str(path), "sha256": hashes[str(path)]})


def publish_live(directory, known, expected, started):
    write_json(directory / "live.json", {"version": 1, "completed_frames": len(known), "total_frames": len(expected),
               "latest": known[-1] if known else None, "frames": known,
               "elapsed_sec": time.monotonic() - started, "scorable": False})


def _limits():
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (1024**3, 1024**3))


def validate_input_proof(records, result, mode, mask):
    """Bind completion to actual packed model input, not presentation visibility."""
    if result.get("mode") != mode or result.get("all_19_outputs") is not True:
        raise ValueError("原生推理类型或完整输出证明不一致")
    if mode in ("baseline", "occlusion") and (result.get("raw_inferred_frames") != len(records) or result.get("raw_reused_frames") != 0):
        raise ValueError("默认运行和遮挡实验必须重新执行全部帧推理")
    masked = mode == "occlusion"
    if result.get("masked_camera_applied") is not masked:
        raise ValueError("原生遮挡标识与本次任务不一致")
    black = hashlib.sha256(bytes(3 * 432 * 768)).hexdigest()
    for record in records:
        path = Path(record["path"])
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 2 * 1024**2:
            raise ValueError("逐帧输入证明文件无效或过大")
        frame = json.loads(path.read_text())
        proof = frame.get("input_proof", {})
        cameras = proof.get("camera_rgb_chw_sha256", {})
        if proof.get("masked_camera_applied") is not masked or proof.get("masked_camera") != mask or set(cameras) != set(CAMERAS):
            raise ValueError("逐帧输入遮挡证明不完整")
        for camera, hashes in cameras.items():
            before, after = hashes.get("before", ""), hashes.get("after", "")
            if len(before) != 64 or len(after) != 64 or any(c not in "0123456789abcdef" for c in before + after):
                raise ValueError("相机输入哈希格式错误")
            if (camera == mask and after != black) or (camera != mask and before != after):
                raise ValueError("相机输入与单路黑图遮挡条件不符")
    return masked


def native_failure(detail):
    checks = (("METEOR resource isolation", "模型资源隔离未建立，未执行模型，请联系管理员检查用户服务与 cgroup 限额"),
              ("Failed to connect to bus", "模型资源隔离服务不可用，请联系管理员检查用户服务"),
              ("No permissions to create new namespace", "主机尚未允许建立模型隔离环境，请联系管理员完成安装"),
              ("Asset SHA256 mismatch", "模型或固定插件哈希不匹配"),
              ("camera order", "模型八路相机输入顺序不匹配"),
              ("calibration", "模型标定与课程数据不匹配"),
              ("shape mismatch", "模型输出形状与课程要求不兼容"),
              ("dtype", "模型张量类型与课程要求不兼容"),
              ("output names", "模型缺少规定的 19 个输出，或包含不支持的输出"),
              ("input contract", "模型包含不支持的额外输入"),
              ("deserialize", "推理引擎无法在当前 Orin 和 TensorRT 环境加载"),
              ("No space left", "磁盘空间不足，推理材料未保存完整"))
    for text, explanation in checks:
        if text.lower() in detail.lower():
            return explanation + "；具体信息见技术详情"
    return "模型加载或原生推理失败；具体信息见技术详情"


def execute(req, directory, control):
    if platform.machine() not in ("aarch64", "arm64"):
        raise ValueError("当前主机不是 Orin ARM64，不能执行双 DLA 推理")
    values, mode, mask = parameters(req)
    binary = Path(req.get("runtime_bin", ROOT / "var/meteor/bin/meteor_teaching")).resolve()
    plugin_root = Path(req.get("plugin_root", ROOT / "var/meteor/lib")).resolve()
    if not binary.is_file() or any(not (plugin_root / name).is_file() for name in PLUGINS):
        raise ValueError("METEOR 原生程序或固定插件尚未安装")
    floor = int(req.get("free_disk_bytes", 10 * 1024**3))
    if shutil.disk_usage(directory).free < floor + 6 * 1024**3:
        raise ValueError("磁盘空间不足：本次任务需预计空间并保留 10 GiB")
    scene = Path(req["dataset"]["root"]).resolve()
    for section in ("model", "dataset"):
        verify_hashes(req[section]["file_hashes"])
    scene_data = json.loads(safe_file(scene, "manifest.json").read_text())
    frame_ids = [str(f["frame"]) for f in scene_data["frames"]]
    if frame_ids != [str(v) for v in req["dataset"]["frame_ids"]] or not frame_ids:
        raise ValueError("课程帧列表与冻结材料不一致")
    check_only = req["kind"] == "METEOR_MODEL_CHECK"
    if req["kind"] not in ("METEOR_MODEL_CHECK", "METEOR_RUN"):
        raise ValueError("未知 METEOR 任务")
    expected = frame_ids[:1] if check_only else frame_ids
    identity = installed_identity(binary, plugin_root)
    if req.get("runtime_sha256") and req["runtime_sha256"] != identity["runtime_sha256"]:
        raise ValueError("推理程序在排队后发生变化")
    native = directory / "native"
    native.mkdir(exist_ok=True)
    child_output = directory / "sandbox-output"
    child_output.mkdir(exist_ok=True)
    assets, manifest = prepare_assets(req, directory, plugin_root, identity)
    model_digest = req.get("model_digest") or req["model"].get("digest") or req["model"]["manifest_sha256"]
    dataset_digest = req.get("dataset_digest") or req["dataset"].get("digest") or req["dataset"]["manifest_sha256"]
    key = digest({"model": model_digest, "dataset": dataset_digest, "identity": identity,
                  "mask": mask, "smoke": check_only})
    cache_root = Path(req.get("cache_root", ROOT / "data/meteor-cache"))
    started = time.monotonic()
    known, hashes, samples = [], {}, []
    proc = None
    cache_limit = int(req.get("cache_limit_bytes", 20 * 1024**3))
    entry_limit = 64 * 1024**2 if check_only else 6 * 1024**3
    with resource_lock(control), raw_cache(cache_root, key, int(req.get("cache_limit_bytes", 20 * 1024**3)),
                                           64 * 1024**2 if check_only else 6 * 1024**3) as cache:
        args = ["--mode", mode, "--th2d", str(values["det2d"]), "--th-vehicle", str(values["vehicle"]), "--th-vru", str(values["vru"])]
        if mask:
            args += ["--mask-camera", mask]
        if check_only:
            args += ["--frames", "1"]
        cmd = resource_scope_command(sandbox_command(binary, assets, scene, child_output, cache, args))
        control.stage("生成阈值对比；缺失的原始缓存将重新推理" if mode == "threshold" else "在隔离环境加载 Orin 模型", progress=1)
        source_fd = os.open(child_output, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            with (directory / "native.log").open("wb") as log:
                proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=resource_scope_environment(), preexec_fn=_limits)
                sampled_at = 0.
                while proc.poll() is None:
                    control.check()
                    if shutil.disk_usage(directory).free < floor:
                        raise ValueError("剩余磁盘空间低于保留量，任务已停止")
                    collect_frames(source_fd, native, expected, known, hashes, floor, control, max_frames=2)
                    if known:
                        publish_live(directory, known, expected, started)
                        control.stage(f"逐帧处理 {len(known)}/{len(expected)}", progress=min(95, 3 + int(92 * len(known) / len(expected))))
                    if time.monotonic() - sampled_at >= 1:
                        if tree_bytes(cache) > entry_limit or tree_bytes(cache_root) > cache_limit:
                            raise ValueError("原始结果缓存超出限额，任务已停止")
                        samples.append(resource_sample())
                        sampled_at = time.monotonic()
                    time.sleep(.1)
                if proc.returncode:
                    with (directory / "native.log").open("rb") as failure_log:
                        failure_log.seek(max(0, os.fstat(failure_log.fileno()).st_size - 6000))
                        detail = failure_log.read(6000).decode("utf-8", errors="replace")[-1500:]
                    print(detail, file=sys.stderr)
                    raise ValueError(native_failure(detail))
            control.check()
            while len(known) < len(expected):
                previous = len(known)
                collect_frames(source_fd, native, expected, known, hashes, floor, control, max_frames=2)
                publish_live(directory, known, expected, started)
                control.stage(f"保存完整结果 {len(known)}/{len(expected)}", progress=min(97, 3 + int(94 * len(known) / len(expected))))
                if len(known) == previous:
                    break
            # A fast smoke run or the last frame can finish between two polls.
            # Persist the final index before the worker creates a completed run.
            publish_live(directory, known, expected, started)
            if tree_bytes(cache) > entry_limit or tree_bytes(cache_root) > cache_limit:
                raise ValueError("原始结果缓存超出限额，任务未通过")
            result_path = native / "native_result.json"
            result_path.write_bytes(read_child_file(source_fd, "native_result.json", 16 * 1024**2))
            result = json.loads(result_path.read_text())
            if len(known) != len(expected) or result.get("status") not in ("completed", "succeeded", "SUCCEEDED"):
                raise ValueError("推理未完整结束，部分帧不能作为完成证据")
            # Native runner must expose exact actual tensor contracts, not merely count=19.
            actual = result.get("tensor_contract", result.get("tensors"))
            if not actual or actual != manifest.get("tensors"):
                raise ValueError("引擎实际输入输出与模型清单不一致")
            masked_applied = validate_input_proof(known, result, mode, mask)
            identity["inference_mode"] = inference_mode(result, len(expected))
            identity["sandboxed"] = True
            identity["resource_limits"] = {"memory_max_bytes": 8 * 1024**3, "swap_max_bytes": 0, "tasks_max": 128}
            hashes[str(result_path)] = sha256_file(result_path)
            write_json(directory / "resources.json", samples)
            hashes[str(directory / "resources.json")] = sha256_file(directory / "resources.json")
            write_json(directory / "identity.json", identity)
            hashes[str(directory / "identity.json")] = sha256_file(directory / "identity.json")
            verify_hashes(hashes)
            common = {"kind": req["kind"], "model_digest": model_digest, "dataset_digest": dataset_digest,
                      "identity": identity, "elapsed_sec": time.monotonic() - started, "file_hashes": hashes}
            if check_only:
                return {**common, "compatible": True, "smoke_frame_count": len(known)}
            return {**common, "completed": True, "frame_ids": expected, "frames": known, "parameters": values,
                    "mode": mode, "masked_camera": mask, "masked_camera_applied": masked_applied,
                    "metrics": {**resource_summary(samples), "power_mode": identity.get("power_mode"),
                                "inference_fps": result.get("inference_fps"),
                                "inference_total_ms": result.get("inference_total_ms"),
                                "elapsed_sec": result.get("elapsed_s"),
                                "raw_inferred_frames": result.get("raw_inferred_frames"),
                                "raw_reused_frames": result.get("raw_reused_frames"),
                                "timing_scope": result.get("timing_scope")}, "native": result}
        finally:
            if proc and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
            os.close(source_fd)
            # Published copies survive failures; the child never owns API files.
            shutil.rmtree(child_output)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--result", type=Path, required=True)
    args = parser.parse_args()
    directory = args.result.parent
    control = Controls(directory)
    def stop(*_):
        control.cancelled = True
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        value = execute(json.loads(args.request.read_text()), directory, control)
        write_json(args.result, {"ok": True, "result": value})
    except Exception as exc:
        import traceback
        traceback.print_exc()
        write_json(args.result, {"ok": False, "error": str(exc)[:2500], "cancelled": isinstance(exc, Cancelled)})
        raise SystemExit(1)


if __name__ == "__main__":
    main()
