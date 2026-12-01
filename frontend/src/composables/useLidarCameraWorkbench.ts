import { computed, onScopeDispose, reactive, ref, watch, type Ref } from 'vue'
import { lidarCameraApi as api } from '@/api/lidarCamera'
import type { CalibrationDataset } from '@/types/calibration'
import type { LidarCameraOverview, LidarCameraPhase, LidarCameraRecordedBag, LidarCameraRoi, LidarCameraRole, LidarCameraSceneRequest } from '@/types/lidarCamera'

export const lidarCameraStateLabel = (state?: string) => ({
  UPLOADING: '上传中', IMPORTING: '读取中', IMPORTED: '可用', QUEUED: '排队中', RUNNING: '处理中',
  READY: '检测完成', SUCCEEDED: '已完成', FAILED: '失败', CANCELLED: '已取消', INTERRUPTED: '已中断', TIMED_OUT: '超时',
}[state ?? ''] ?? '尚未准备')
export const lidarCameraJobLabel = (kind: string) => ({ LC_IMPORT: '读取 Bag', LC_SCENE: '检测标定板', LC_RUN: '标定与独立验证', LC_CAPTURE: '录制图像与点云' }[kind] ?? '处理数据')
export const bagSizeLabel = (bytes?: number | null) => bytes == null ? '—' : bytes >= 1024 ** 3 ? `${(bytes / 1024 ** 3).toFixed(2)} GB` : `${(bytes / 1024 ** 2).toFixed(1)} MB`
const roles: LidarCameraRole[] = ['train', 'validation']
const lidarTypes = ['sensor_msgs/msg/PointCloud2', 'livox_ros_driver2/msg/CustomMsg']
const imageTypes = ['sensor_msgs/msg/Image', 'sensor_msgs/msg/CompressedImage']
interface SceneForm { dataset_id: string; lidar_stream_id: string; image_source: string; start_sec: number; end_sec: number | null; auto_roi: boolean; roi: LidarCameraRoi }
const blankForm = (): SceneForm => ({ dataset_id: '', lidar_stream_id: '', image_source: '', start_sec: 0, end_sec: null, auto_roi: true, roi: { x_min: -5, x_max: 5, y_min: -5, y_max: 5, z_min: -3, z_max: 5 } })

export function useLidarCameraWorkbench(overview: Ref<LidarCameraOverview>, readOnly: Ref<boolean>, refresh: () => void, navigate: (phase: LidarCameraPhase) => void) {
  const single = computed(() => overview.value.course.workflow === 'single_snapshot')
  const activeRoles = computed<LidarCameraRole[]>(() => single.value ? ['train'] : roles)
  const intrinsicJobId=ref(overview.value.configuration?.intrinsic_source?.job_id ?? ''), confirmBinding=ref(false)
  const role = ref<LidarCameraRole>('train')
  const source = ref<'upload' | 'library' | 'live'>(single.value ? 'live' : 'upload')
  const busy = ref(false), error = ref(''), notice = ref(''), uploading = ref(false), uploadProgress = ref(0), uploadFile = ref('')
  const datasetName = ref(''), rigId = ref(''), duration = ref(overview.value.course.default_capture_sec ?? 10)
  const recordedBags = ref<LidarCameraRecordedBag[]>([]), libraryError = ref(''), libraryLoading = ref(false)
  const forms = reactive<Record<LidarCameraRole, SceneForm>>({ train: blankForm(), validation: blankForm() })
  const dirty = reactive({ train: false, validation: false })
  const pendingDataset = reactive({ train: '', validation: '' })
  const seenScene = reactive({ train: '', validation: '' })
  const manual = reactive({ x: 0, y: 0, z: 0, roll: 0, pitch: 0, yaw: 0 })
  let uploadController: AbortController | null = null, libraryController: AbortController | null = null, disposed = false
  const activeJob = computed(() => overview.value.jobs.find(job => ['QUEUED', 'RUNNING'].includes(job.status)) ?? null)
  const locked = computed(() => readOnly.value || busy.value || Boolean(activeJob.value))
  const imported = computed(() => overview.value.datasets.filter(dataset => dataset.status === 'IMPORTED'))
  const scenes = computed(() => ({ train: overview.value.scenes.find(scene => scene.role === 'train') ?? null, validation: overview.value.scenes.find(scene => scene.role === 'validation') ?? null }))
  const ready = computed(() => activeRoles.value.every(key => scenes.value[key]?.status === 'READY'))
  const hasDraft = computed(() => activeRoles.value.some(key => dirty[key]))
  const form = computed(() => forms[role.value])
  const dataset = computed(() => overview.value.datasets.find(item => item.id === form.value.dataset_id) ?? null)
  const lidarStreams = computed(() => dataset.value?.streams.filter(stream => lidarTypes.includes(stream.msg_type)) ?? [])
  const imageStreams = computed(() => dataset.value?.streams.filter(stream => imageTypes.includes(stream.msg_type)) ?? [])
  const stillImages = computed(() => Array.isArray(dataset.value?.summary.images) ? dataset.value!.summary.images as Array<{ id: string; name: string; width: number; height: number }> : [])
  const selectedRig = computed(() => overview.value.course.rigs.find(rig => rig.id === rigId.value) ?? overview.value.configuration?.rig ?? null)
  const sceneJob = computed(() => overview.value.jobs.find(job => job.id === scenes.value[role.value]?.evidence.job_id) ?? null)
  const latestFailure = computed(() => { const last = overview.value.jobs[0]; return last && ['FAILED', 'TIMED_OUT', 'INTERRUPTED'].includes(last.status) ? last : null })
  const baseTransform = computed(() => overview.value.latest_result?.result.parameters?.T_camera_optical_lidar ?? null)
  const intrinsics = computed(() => overview.value.configuration?.rig?.intrinsics ?? selectedRig.value?.intrinsics ?? null)
  const roleName = computed(() => single.value ? '本次标定场景' : role.value === 'train' ? '求解场景 A' : '验证场景 B')
  const sceneProblem = computed(() => {
    const f = form.value
    if (!overview.value.configuration?.valid) return '先在“参数确认”核对并保存配置。'
    if (!f.dataset_id) return '选择一份 Bag，或在下方上传。'
    if (dataset.value?.status !== 'IMPORTED') return '等待 Bag 读取完成后再检测。'
    if (!f.lidar_stream_id || !f.image_source) return '请选择点云话题和图像来源。'
    const start = Number(f.start_sec), end = f.end_sec == null || String(f.end_sec) === '' ? null : Number(f.end_sec)
    if (!Number.isFinite(start) || start < 0 || (end !== null && (!Number.isFinite(end) || end - start < 2))) return '请选择至少 2 秒的静止时间段。'
    if (end !== null && end - start > (overview.value.course.max_scene_sec ?? 30)) return `每组静止时间段最多 ${overview.value.course.max_scene_sec ?? 30} 秒。`
    if (!f.auto_roi && ['x', 'y', 'z'].some(axis => {
      const min = f.roi[`${axis}_min` as keyof LidarCameraRoi], max = f.roi[`${axis}_max` as keyof LidarCameraRoi]
      return !Number.isFinite(min) || !Number.isFinite(max) || min >= max || min < -50 || max > 50
    })) return '请检查点云范围：下限小于上限，且在 −50～50 m 内。'
    return ''
  })

  function resetManual() { Object.assign(manual, { x: 0, y: 0, z: 0, roll: 0, pitch: 0, yaw: 0 }) }
  function fillDataset(key: LidarCameraRole, ds: CalibrationDataset) {
    const image = ds.streams.find(stream => imageTypes.includes(stream.msg_type))
    const pictures = Array.isArray(ds.summary.images) ? ds.summary.images as Array<{ id: string }> : []
    const seconds = typeof ds.summary.duration_sec === 'number' ? ds.summary.duration_sec : null
    Object.assign(forms[key], { dataset_id: ds.id, lidar_stream_id: ds.streams.find(stream => lidarTypes.includes(stream.msg_type))?.id ?? '', image_source: image ? `stream:${image.id}` : pictures[0] ? `file:${pictures[0].id}` : '', start_sec: 0, end_sec: seconds === null ? null : Math.floor(Math.min(seconds, overview.value.course.max_scene_sec ?? 30) * 1000) / 1000 })
  }
  function chooseDataset(id: string) {
    if (locked.value) return
    const ds = overview.value.datasets.find(item => item.id === id)
    forms[role.value].dataset_id = id
    if (ds) fillDataset(role.value, ds)
    dirty[role.value] = true
  }
  function bindPending(key: LidarCameraRole, ds: CalibrationDataset) {
    forms[key].dataset_id = ds.id
    dirty[key] = true
    if (ds.status === 'IMPORTED') fillDataset(key, ds)
    else pendingDataset[key] = ds.id
  }
  watch(() => overview.value, value => {
    if (!rigId.value) rigId.value = value.configuration?.rig_id ?? value.course.rigs[0]?.id ?? ''
    if (single.value && !forms.train.dataset_id && !scenes.value.train) {
      const captured=value.jobs.find(j=>j.kind==='LC_CAPTURE'&&j.status==='SUCCEEDED')
      const ds=value.datasets.find(d=>d.id===captured?.dataset_id&&d.status==='IMPORTED')
      if(ds)fillDataset('train',ds)
    }
    for (const key of activeRoles.value) {
      const pending = value.datasets.find(ds => ds.id === pendingDataset[key])
      if (pending?.status === 'IMPORTED') { fillDataset(key, pending); pendingDataset[key] = '' }
      const scene = scenes.value[key]
      if (!scene || scene.id === seenScene[key] || dirty[key]) continue
      seenScene[key] = scene.id
      const c = scene.configuration
      Object.assign(forms[key], { dataset_id: scene.dataset_id, lidar_stream_id: c.lidar_stream_id ?? '', image_source: c.image_stream_id ? `stream:${c.image_stream_id}` : c.image_file_id ? `file:${c.image_file_id}` : '', start_sec: c.start_sec ?? 0, end_sec: c.end_sec ?? null, auto_roi: !c.roi, roi: c.roi ? { ...c.roi } : forms[key].roi })
    }
  }, { immediate: true })
  watch(() => overview.value.latest_result?.id, resetManual)
  watch(() => `${overview.value.jobs[0]?.id}:${overview.value.jobs[0]?.status}`, () => {
    const job = overview.value.jobs[0]
    if (job?.status === 'SUCCEEDED') notice.value = `${single.value && job.kind === 'LC_RUN' ? '本场景标定' : single.value && job.kind === 'LC_CAPTURE' ? '单张原图与点云采集' : lidarCameraJobLabel(job.kind)}已完成，结果已保存。`
    else if (job && ['FAILED', 'INTERRUPTED', 'TIMED_OUT', 'CANCELLED'].includes(job.status)) notice.value = ''
  })

  async function act(fn: () => Promise<unknown>, success = ''): Promise<boolean> {
    if (busy.value || readOnly.value) return false
    const sessionId = overview.value.session_id
    busy.value = true; error.value = ''; notice.value = ''
    try {
      await fn()
      if (!disposed && sessionId === overview.value.session_id) { notice.value = success; refresh() }
      return true
    } catch (cause) {
      if (!disposed) error.value = cause instanceof Error ? cause.message : '操作失败，请重试。'
      return false
    } finally { if (!disposed) busy.value = false }
  }
  async function configure() {
    if (locked.value) return
    if (await act(() => single.value ? api.linkIntrinsics(overview.value.session_id,rigId.value,intrinsicJobId.value,confirmBinding.value) : api.configure(overview.value.session_id, rigId.value), single.value ? '已绑定实验四内参，参数来源已保存。' : '参数已确认，请准备两组不同板位的数据。')) navigate('data')
  }
  async function loadLibrary() {
    libraryController?.abort(); const controller = new AbortController(); libraryController = controller
    libraryLoading.value = true; libraryError.value = ''
    try { const result = await api.recordedBags(overview.value.session_id, controller.signal); if (!disposed && !controller.signal.aborted) recordedBags.value = result }
    catch (cause) { if (!disposed && !controller.signal.aborted) libraryError.value = cause instanceof Error ? cause.message : '录制列表加载失败' }
    finally { if (!controller.signal.aborted) libraryLoading.value = false }
  }
  async function useRecordedBag(id: number) {
    if (locked.value) return
    const key = role.value
    await act(async () => bindPending(key, await api.useRecordedBag(overview.value.session_id, id)), '录制已加入本实验，读取完成后可检测场景。')
  }
  async function upload(files: File[]) {
    if (locked.value || !files.length) return
    error.value = ''
    if (files.some(file => file.name !== 'metadata.yaml' && !/\.(db3|mcap|png|jpe?g|bmp)$/i.test(file.name))) { error.value = '只支持 metadata.yaml、.db3、.mcap 及配套图像，请选择同一个 Bag 的文件。'; return }
    if (!files.some(file => /\.(db3|mcap)$/i.test(file.name))) { error.value = '请选择至少一个 .db3 或 .mcap 数据文件。'; return }
    if (files.some(file => !file.size) || new Set(files.map(file => file.name)).size !== files.length) { error.value = '文件为空或存在同名文件，请只选择一份 Bag。'; return }
    if (files.filter(file => /\.(db3|mcap)$/i.test(file.name)).length > 1 && !files.some(file => file.name === 'metadata.yaml')) { error.value = '多分片 Bag 需要一并选择 metadata.yaml。'; return }
    const key = role.value, sessionId = overview.value.session_id
    const controller = new AbortController(); uploadController = controller; uploading.value = true; uploadProgress.value = 0
    try {
      await act(async () => {
        const ds = await api.createDataset(sessionId, datasetName.value.trim() || `${key === 'train' ? '求解场景 A' : '验证场景 B'} · ${files.find(file => /\.(db3|mcap)$/i.test(file.name))!.name}`.slice(0, 100), files)
        const total = files.reduce((sum, file) => sum + file.size, 0); let completed = 0
        for (const [index, file] of files.entries()) {
          if (controller.signal.aborted) throw new Error('上传已取消，可以重新选择文件。')
          uploadFile.value = file.name
          await api.upload(sessionId, ds.id, index, file, loaded => { uploadProgress.value = Math.round((completed + loaded) / total * 100) }, controller.signal)
          completed += file.size
        }
        if (controller.signal.aborted) throw new Error('上传已取消。')
        bindPending(key, await api.commitDataset(sessionId, ds.id)); datasetName.value = ''
      }, '上传完成，正在读取图像和点云话题。')
    } finally { uploadController = null; uploading.value = false; uploadFile.value = '' }
  }
  function payload(key: LidarCameraRole): LidarCameraSceneRequest {
    const f = forms[key]
    return { role: key, dataset_id: f.dataset_id, lidar_stream_id: f.lidar_stream_id, image_stream_id: f.image_source.startsWith('stream:') ? f.image_source.slice(7) : null, image_file_id: f.image_source.startsWith('file:') ? f.image_source.slice(5) : null, start_sec: Number(f.start_sec), end_sec: f.end_sec == null || String(f.end_sec) === '' ? null : Number(f.end_sec), roi: f.auto_roi ? null : { ...f.roi } }
  }
  async function detect() {
    if (locked.value || sceneProblem.value) return
    const key = role.value
    if (await act(() => api.assignScene(overview.value.session_id, payload(key)), '正在检测图像标签和雷达圆心，结果会自动显示。')) dirty[key] = false
  }
  async function run() {
    if (locked.value || !ready.value || hasDraft.value) return
    if (await act(() => api.run(overview.value.session_id), single.value ? '正在计算本场景外参与点云投影。' : '正在计算外参并验证第二组场景。')) navigate('validate')
  }
  async function capture() {
    if (locked.value || !overview.value.course.live_capture_enabled) return
    const key = role.value
    await act(async () => { const job = await api.capture(overview.value.session_id, key, duration.value, single.value ? rigId.value : undefined); if (job.dataset_id) { pendingDataset[key] = job.dataset_id; forms[key].dataset_id = job.dataset_id; dirty[key] = true } }, '采集已开始，停止后在当前页面选择时间段并检测。')
  }
  async function control(action: 'stop' | 'cancel') {
    const job = activeJob.value
    if (job) await act(() => api.jobAction(overview.value.session_id, job.id, action), action === 'stop' ? '正在停止并保存录制。' : '已请求取消任务。')
  }
  function editScene() { dirty[role.value] = true }
  function cancelUpload() { uploadController?.abort() }
  function multiply(a: number[][], b: number[][]) { return a.map(row => b[0]!.map((_, j) => row.reduce((sum, value, k) => sum + value * b[k]![j]!, 0))) }
  const manualTransform = computed(() => {
    const base = baseTransform.value; if (!base) return null
    const rx = Number(manual.roll) * Math.PI / 180, ry = Number(manual.pitch) * Math.PI / 180, rz = Number(manual.yaw) * Math.PI / 180
    const cx = Math.cos(rx), sx = Math.sin(rx), cy = Math.cos(ry), sy = Math.sin(ry), cz = Math.cos(rz), sz = Math.sin(rz)
    const delta = multiply(multiply([[cz,-sz,0,0],[sz,cz,0,0],[0,0,1,0],[0,0,0,1]], [[cy,0,sy,0],[0,1,0,0],[-sy,0,cy,0],[0,0,0,1]]), [[1,0,0,0],[0,cx,-sx,0],[0,sx,cx,0],[0,0,0,1]])
    delta[0]![3] = Number(manual.x); delta[1]![3] = Number(manual.y); delta[2]![3] = Number(manual.z)
    return delta.flat().every(Number.isFinite) ? multiply(delta, base) : base
  })
  onScopeDispose(() => { disposed = true; uploadController?.abort(); libraryController?.abort() })
  void loadLibrary()
  return { single, intrinsicJobId, confirmBinding, role, source, busy, error, notice, uploading, uploadProgress, uploadFile, datasetName, rigId, duration, recordedBags, libraryLoading, libraryError, forms, dirty, manual, activeJob, locked, imported, scenes, ready, hasDraft, form, dataset, lidarStreams, imageStreams, stillImages, selectedRig, sceneJob, latestFailure, baseTransform, manualTransform, intrinsics, roleName, sceneProblem, resetManual, chooseDataset, configure, loadLibrary, useRecordedBag, upload, detect, run, capture, control, editScene, cancelUpload }
}
