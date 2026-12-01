"""Frozen EXP10 release identities and bounded, non-executable model imports."""
from __future__ import annotations
import copy
import errno
import json
import re
import shutil
import stat
import struct
import zipfile
from pathlib import Path
from .config import load_yaml
from .calibration_runtime import sha256_file
from .errors import DomainValidationError
from .services.common import sha256_json

CAMERAS = ('CAM_FRONT_LEFT', 'CAM_FRONT_WIDE', 'CAM_FRONT_RIGHT', 'CAM_BACK_LEFT', 'CAM_BACK_WIDE', 'CAM_BACK_RIGHT')
MODEL_CAMERAS = ['CAM_FRONT_WIDE', 'CAM_FRONT_LEFT', 'CAM_FRONT_RIGHT', 'CAM_BACK_WIDE', 'CAM_BACK_LEFT', 'CAM_BACK_RIGHT', 'CAM_FRONT_NARROW', 'CAM_BACK_NARROW']
MODEL_FILES = {'backbone_b4_dla_int8.engine', 'gpu_tail_int8.engine', 'calibration.json'}
UPLOAD_LIMIT = 512 * 1024**2
EXPANDED_LIMIT = 1024**3
DEFAULTS = {'det2d': .30, 'vehicle': .35, 'vru': .15}
SEMANTIC_CONTRACT_VERSION = 'meteor-bevlane-v1'


def checked_child(root: Path, name: str) -> Path:
    root = root.resolve()
    value = Path(name)
    path = root / value
    if value.is_absolute() or '..' in value.parts or not value.parts or root not in path.resolve().parents:
        raise DomainValidationError('UNSAFE_ARTIFACT', '材料路径无效')
    current = root
    for part in value.parts:
        current = current / part
        if current.is_symlink():
            raise DomainValidationError('UNSAFE_ARTIFACT', '材料不能包含符号链接')
    return path.resolve()


def verify_files(root: Path, files: dict) -> dict[str, str]:
    if not isinstance(files, dict) or not files:
        raise DomainValidationError('MATERIAL_MISSING', '材料哈希清单缺失')
    result = {}
    for name, digest in files.items():
        if not isinstance(name, str) or not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest):
            raise DomainValidationError('INVALID_MANIFEST', '材料哈希格式错误')
        path = checked_child(root, name)
        if not path.is_file() or sha256_file(path) != digest:
            raise DomainValidationError('MATERIAL_CHANGED', '材料缺失或哈希变化，请重新导入')
        result[str(path)] = digest
    return result


def read_json(path: Path, limit=4 * 1024**2):
    if not path.is_file() or path.is_symlink() or path.stat().st_size > limit:
        raise DomainValidationError('INVALID_MANIFEST', '材料清单缺失或过大')
    try:
        result = json.loads(path.read_text(), parse_constant=lambda _: (_ for _ in ()).throw(ValueError('non-finite')))
    except (ValueError, UnicodeError) as exc:
        raise DomainValidationError('INVALID_MANIFEST', '材料清单必须是有效 JSON') from exc
    if not isinstance(result, dict):
        raise DomainValidationError('INVALID_MANIFEST', '材料清单必须为对象')
    return result


def model_package(root: Path):
    manifest_path = checked_child(root, 'model_manifest.json')
    m = read_json(manifest_path, 512 * 1024)
    if m.get('schema_version') != 1 or not isinstance(m.get('files'), dict) or set(m['files']) != MODEL_FILES:
        raise DomainValidationError('MODEL_MANIFEST_INVALID', '模型包必须包含两份固定引擎、标定文件及版本 1 清单')
    if m.get('semantic_contract_version') != SEMANTIC_CONTRACT_VERSION:
        raise DomainValidationError('MODEL_SEMANTIC_CONTRACT', '模型必须声明 meteor-bevlane-v1 固定类别与 19 输出语义约定')
    if any(not isinstance(m.get(key), str) or not 1 <= len(m[key].strip()) <= limit for key, limit in (('name', 128), ('source', 1000))):
        raise DomainValidationError('MODEL_METADATA_INVALID', '模型清单必须提供有效名称和来源说明')
    cameras = m.get('camera_order')
    if cameras != MODEL_CAMERAS:
        raise DomainValidationError('MODEL_CAMERA_LAYOUT', '模型清单必须声明经过验证的 8 输入相机顺序')
    runtime = m.get('runtime', {})
    if not isinstance(runtime, dict) or runtime.get('architecture') != 'aarch64' or not str(runtime.get('tensorrt_version', '')).startswith('10.3'):
        raise DomainValidationError('MODEL_RUNTIME_UNSUPPORTED', '模型需使用 Orin aarch64 / TensorRT 10.3 格式')
    plugins = runtime.get('plugin_hashes')
    if not isinstance(plugins, dict) or set(plugins) != {'libmeteor_lift.so', 'libdla_normalize.so'} or any(not re.fullmatch('[0-9a-f]{64}', str(v)) for v in plugins.values()):
        raise DomainValidationError('MODEL_PLUGIN_IDENTITY', '模型必须声明已安装插件的哈希，不能上传插件')
    if not isinstance(m.get('tensors'), dict) or not m['tensors']:
        raise DomainValidationError('MODEL_TENSOR_CONTRACT', '模型缺少输入输出张量约定')
    files = verify_files(root, m['files'])
    read_json(root / 'calibration.json')
    digest = sha256_file(manifest_path)
    return {'root': str(root.resolve()), 'manifest': m, 'manifest_sha256': digest,
            'file_hashes': {**files, str(manifest_path): digest}, 'digest': sha256_json(m)}


def disk_reserve(path: Path, reserve_bytes: int, upcoming_bytes: int = 0):
    if reserve_bytes and shutil.disk_usage(path).free < reserve_bytes + upcoming_bytes:
        raise DomainValidationError('MODEL_DISK_SPACE', '模型导入期间可用空间不足，已停止并清理未完成材料，请联系管理员')


def preflight_model_zip(archive: Path):
    """Bound the directory before ZipFile allocates ZipInfo for untrusted entries."""
    with archive.open('rb') as source:
        source.seek(0, 2)
        size = source.tell()
        # Include the ZIP64 locator even with the longest possible ZIP comment.
        tail_limit = 65535 + 22 + 20
        start = max(0, size - tail_limit)
        source.seek(start)
        tail = source.read(tail_limit)
    offset = tail.rfind(b'PK\x05\x06')
    invalid = DomainValidationError('MODEL_ARCHIVE_INVALID', '模型 ZIP 中央目录无效或过大，仅支持包含 4 个根目录文件的普通 ZIP，不支持 ZIP64')
    if offset < 0 or len(tail) - offset < 22:
        raise invalid
    _, disk, directory_disk, disk_entries, entries, directory_size, directory_offset, comment_size = struct.unpack_from('<4s4H2LH', tail, offset)
    if (offset + 22 + comment_size != len(tail) or disk != 0 or directory_disk != 0
            or disk_entries != 4 or entries != 4 or not 4 * 46 <= directory_size <= 64 * 1024
            or directory_offset + directory_size != start + offset
            or (offset >= 20 and tail[offset - 20:offset - 16] == b'PK\x06\x07')):
        raise invalid


def extract_model(archive: Path, destination: Path, reserve_bytes: int = 0):
    """Never deserialize an engine here; only exact files, bounded extraction and hashes."""
    if archive.stat().st_size > UPLOAD_LIMIT:
        raise DomainValidationError('MODEL_TOO_LARGE', '模型压缩包上限为 512 MiB')
    allowed = MODEL_FILES | {'model_manifest.json'}
    try:
        preflight_model_zip(archive)
        with zipfile.ZipFile(archive) as z:
            entries = z.infolist()
            if len(entries) != len(allowed) or {i.filename for i in entries} != allowed:
                raise DomainValidationError('MODEL_ARCHIVE_CONTENT', '只允许 model_manifest.json、两份固定引擎和 calibration.json，文件放在 ZIP 根目录')
            if sum(i.file_size for i in entries) > EXPANDED_LIMIT:
                raise DomainValidationError('MODEL_EXPANDED_TOO_LARGE', '模型解压总大小上限为 1 GiB')
            for entry in entries:
                mode = entry.external_attr >> 16
                if entry.is_dir() or stat.S_ISLNK(mode) or (stat.S_IFMT(mode) not in (0, stat.S_IFREG)) or entry.flag_bits & 1:
                    raise DomainValidationError('MODEL_ARCHIVE_CONTENT', '模型包包含不支持的文件类型')
                if entry.filename.endswith('.json') and entry.file_size > 4 * 1024**2:
                    raise DomainValidationError('MODEL_MANIFEST_INVALID', 'JSON 材料过大')
            destination.mkdir(parents=True, exist_ok=False)
            actual = 0
            disk_reserve(destination, reserve_bytes)
            for entry in entries:
                path = checked_child(destination, entry.filename)
                with z.open(entry) as source, path.open('xb') as output:
                    while chunk := source.read(1024 * 1024):
                        actual += len(chunk)
                        if actual > EXPANDED_LIMIT:
                            raise DomainValidationError('MODEL_EXPANDED_TOO_LARGE', '模型解压总大小上限为 1 GiB')
                        disk_reserve(destination, reserve_bytes, len(chunk))
                        output.write(chunk)
    except (zipfile.BadZipFile, RuntimeError, OSError) as exc:
        if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
            raise DomainValidationError('MODEL_DISK_SPACE', '模型解压期间磁盘空间不足，未完成材料已清理') from exc
        raise DomainValidationError('MODEL_ARCHIVE_INVALID', '模型压缩包损坏或无法读取') from exc
    return model_package(destination)


def dataset_package(root: Path):
    path = checked_child(root, 'manifest.json')
    m = read_json(path, 16 * 1024**2)
    frames = m.get('frames', [])
    if not isinstance(frames, list) or any(not isinstance(f, dict) or f.get('id', f.get('frame')) is None for f in frames):
        raise DomainValidationError('COURSE_DATA_INVALID', '课程帧清单格式无效')
    ids = [str(f.get('id', f.get('frame'))) if isinstance(f, dict) else str(f) for f in frames]
    if len(ids) != 147 or len(set(ids)) != 147 or any(not re.fullmatch(r'[A-Za-z0-9_.-]{1,80}', i) for i in ids):
        raise DomainValidationError('COURSE_DATA_INVALID', '课程必须包含固定的 147 个不重复帧')
    release_path = checked_child(root, 'course_manifest.json')
    release = read_json(release_path, 16 * 1024**2)
    if release.get('schema_version') != 1 or release.get('frame_count') != 147 or not isinstance(release.get('frame_ids'), list) or [str(i) for i in release['frame_ids']] != ids:
        raise DomainValidationError('COURSE_RELEASE_INVALID', '课程发布清单与 147 帧输入不一致')
    files = verify_files(root, release.get('files'))
    digest = sha256_file(path)
    if release.get('source_manifest_sha256') != digest or files.get(str(path)) != digest:
        raise DomainValidationError('COURSE_RELEASE_INVALID', '课程发布清单未绑定原始数据清单')
    release_hash = sha256_file(release_path)
    return {'root': str(root.resolve()), 'manifest': m, 'manifest_sha256': digest,
            'file_hashes': {**files, str(path): digest, str(release_path): release_hash}, 'digest': release_hash, 'frame_ids': ids}


def prepare_course(settings):
    c = load_yaml(settings.rule_file('EXP10'))
    if c.get('experiment_code') != 'EXP10' or c.get('weights') != {'baseline': 30, 'threshold': 25, 'occlusion': 25, 'questions': 20}:
        raise ValueError('Invalid EXP10 teaching rules')
    questions = c.get('answers', [])
    if (c.get('defaults') != DEFAULTS or c.get('pass_score') != 80 or c.get('frame_count') != 147
            or len(questions) != 5 or len({q.get('id') for q in questions}) != 5
            or any(q.get('kind') != 'choice' or q.get('required') is not True
                   or q.get('correct') not in {o.get('id') for o in q.get('options', [])} for q in questions)):
        raise ValueError('Invalid EXP10 completion contract')
    model = model_package(settings.meteor_model_root)
    dataset = dataset_package(settings.meteor_dataset_root)
    c['model_digest'] = model['digest']
    c['model_manifest_sha256'] = model['manifest_sha256']
    c['model_manifest'] = public_manifest(model['manifest'])
    c['dataset_digest'] = dataset['digest']
    c['dataset_manifest_sha256'] = dataset['manifest_sha256']
    c['frame_ids'] = dataset['frame_ids']
    if not settings.meteor_runtime_bin.is_file():
        raise DomainValidationError('METEOR_RUNTIME_MISSING', 'METEOR 推理程序尚未安装')
    c['runtime_sha256'] = sha256_file(settings.meteor_runtime_bin)
    return c


def public_manifest(value):
    # Explicit projection excludes uploaded arbitrary fields and local paths.
    return {k: copy.deepcopy(value[k]) for k in ('schema_version', 'semantic_contract_version', 'name', 'source', 'camera_order', 'files', 'runtime', 'tensors') if k in value}


def sandbox_ready(settings):
    """The probe marker is advisory; every engine execution must still be sandboxed."""
    if not settings.meteor_enabled:
        return False, 'EXP10 尚待真实设备验收'
    marker = settings.meteor_runtime_bin.parent.parent / 'sandbox-ready.json'
    try:
        value = read_json(marker)
        helper = Path(value.get('helper_path', ''))
        tests = value.get('tests', {})
        if value.get('ready') is not True or not all(tests.get(k) is True for k in ('namespace', 'platform_files_hidden', 'network_isolated', 'output_writable')):
            raise ValueError('probe incomplete')
        if not settings.meteor_runtime_bin.is_file() or not helper.is_absolute() or not helper.is_file():
            raise ValueError('runtime missing')
        if sha256_file(settings.meteor_runtime_bin) != value.get('runtime_sha256') or sha256_file(helper) != value.get('helper_sha256'):
            raise ValueError('identity changed')
    except (OSError, ValueError, TypeError, AttributeError, DomainValidationError):
        return False, '推理隔离环境尚未通过核验，请联系管理员'
    return True, ''
