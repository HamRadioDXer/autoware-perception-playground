<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { apiBlob } from '@/api/http'
import { lidarCameraStateLabel } from '@/composables/useLidarCameraWorkbench'
import type { LidarCameraOverview } from '@/types/lidarCamera'
const props = withDefaults(defineProps<{ calibration: LidarCameraOverview; showPrepareAction?: boolean }>(), { showPrepareAction: false })
const emit = defineEmits<{ prepare: [] }>()
const images = ref<Record<string,string>>({}), error = ref('')
const single=computed(()=>props.calibration.course.workflow==='single_snapshot')
const sceneRoles=computed<('train'|'validation')[]>(()=>single.value?['train']:['train','validation'])
const metricLabels=computed(()=>single.value?{training_rms_mm:'本场景拟合 RMSE',training_max_mm:'最大圆心残差'}:{training_rms_mm:'求解 RMSE',validation_rms_mm:'验证 RMSE',validation_max_mm:'验证最大残差'})
const metrics = computed(() => props.calibration.latest_result?.result.metrics)
const transform = computed(() => props.calibration.latest_result?.result.parameters?.T_camera_optical_lidar)
const artifactNames: Record<string,string> = { parameters: '标定参数', verification: '标定计算记录', train_overlay: '求解场景投影图', validation_overlay: '验证场景投影图', train_detection: '求解场景检测图', validation_detection: '验证场景检测图', autoware: 'Autoware 外参配置', ros_yaml:'ROS 外参配置', fast_livo2:'FAST-LIVO2 外参配置' }
let controller: AbortController | null = null, generation = 0
function clear() { Object.values(images.value).forEach(url => URL.revokeObjectURL(url)); images.value = {} }
watch(() => [props.calibration.session_id, props.calibration.latest_result?.id], async () => {
  const current = ++generation; controller?.abort(); const abort = new AbortController(); controller = abort; clear(); error.value = ''
  const job = props.calibration.latest_result
  if (!job) return
  try {
    const entries = await Promise.all(['train_overlay','validation_overlay'].filter(key => job.result.artifacts.some(a => a.id === key)).map(async key => [key, await apiBlob(`/sessions/${props.calibration.session_id}/lidar-camera/jobs/${job.id}/artifacts/${key}`, { signal: abort.signal })] as const))
    if (current === generation) images.value = Object.fromEntries(entries.map(([key,blob]) => [key,URL.createObjectURL(blob)]))
  } catch (cause) { if (current === generation && !abort.signal.aborted) error.value = cause instanceof Error ? cause.message : '结果图加载失败' }
}, { immediate: true })
onBeforeUnmount(() => { generation++; controller?.abort(); clear() })
async function download(id: string, name: string) {
  try {
    const blob = await apiBlob(`/sessions/${props.calibration.session_id}/lidar-camera/jobs/${props.calibration.latest_result!.id}/artifacts/${id}`)
    const url = URL.createObjectURL(blob); const a = document.createElement('a'); a.href = url; a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch (cause) { error.value = cause instanceof Error ? cause.message : '下载失败' }
}
</script>
<template>
  <section class="surface-card review">
    <div class="section-title"><div><h2>本次标定结果</h2><p>{{ single?'本场景计算外参并观察点云投影。拟合误差不代表独立验证精度。':'求解场景计算外参，独立验证场景检验误差。' }}</p><p v-if="single&&calibration.configuration?.intrinsic_source">内参来源：实验四 #{{ calibration.configuration.intrinsic_source.session_id }} · {{ calibration.configuration.rig?.camera_id }}</p></div><el-tag :type="calibration.acceptance.passed ? 'success' : 'warning'">{{ calibration.acceptance.passed ? '验收通过' : calibration.acceptance.completed ? '验收完成 · 质量不通过' : '验收未完成' }}</el-tag></div>
    <div class="scenes"><article v-for="role in sceneRoles" :key="role"><h3>{{ single?'本次标定场景':role === 'train' ? 'A · 求解场景' : 'B · 独立验证场景' }}</h3><template v-for="scene in calibration.scenes.filter(s => s.role === role)" :key="scene.id"><p>{{ lidarCameraStateLabel(scene.status) }} · {{ calibration.datasets.find(d => d.id === scene.dataset_id)?.name || '已绑定实验数据' }}</p><p>雷达消息 {{ scene.evidence.source?.lidar_message_count ?? '—' }} 条</p><p v-for="(check,sensor) in scene.evidence.stability" :key="sensor">{{ sensor === 'lidar' ? '点云' : '图像' }}稳定性：{{ check.status === 'VERIFIED' ? '已核验' : '证据不足' }}<br v-if="check.reason">{{ check.reason }}</p><p v-if="scene.evidence.error" class="error">{{ scene.evidence.error }}</p></template><p v-if="!calibration.scenes.some(s => s.role === role)">尚未准备这组数据</p></article></div>
    <div v-if="!calibration.acceptance.completed" class="prepare-guide"><span>{{ single?'在“现场采集”拍摄一张原图并录制点云，检测后运行标定。':'在“数据准备”上传或选择 Bag，完成 A、B 场景检测，再运行标定与验证。' }}</span><button v-if="showPrepareAction" @click="emit('prepare')">去准备数据 →</button></div>
    <div class="metrics"><div v-for="(label,key) in metricLabels" :key="key"><span>{{ label }}</span><strong>{{ typeof metrics?.[key] === 'number' ? Number(metrics[key]).toFixed(3) : '—' }} <small>mm</small></strong></div></div>
    <div v-if="Object.keys(images).length" class="scenes"><figure v-for="(url,key) in images" :key="key"><img :src="url" :alt="key === 'train_overlay' ? '求解场景投影' : '验证场景投影'"><figcaption>{{ key === 'train_overlay' ? '求解场景投影' : '验证场景投影' }}</figcaption></figure></div>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <ul v-if="calibration.acceptance.completed && calibration.acceptance.reasons.length"><li v-for="reason in calibration.acceptance.reasons" :key="reason">{{ reason }}</li></ul>
    <details v-if="calibration.latest_result"><summary>外参与文件下载</summary><p>从雷达坐标系变换到相机光学坐标系；平移单位为米。</p><div v-if="transform" class="transform" aria-label="雷达到相机的四阶外参矩阵"><div v-for="(row,index) in transform" :key="index"><span v-for="(value,col) in row" :key="col">{{ Number(value).toFixed(6) }}</span></div></div><div class="downloads"><button v-for="artifact in calibration.latest_result.result.artifacts" :key="artifact.id" @click="download(artifact.id,artifact.name)">{{ artifactNames[artifact.id] || artifact.name }}</button></div></details>
  </section>
</template>
<style scoped>
.review{padding:22px}.review h2{font-size:20px;margin:0 0 8px}.scenes{display:grid;grid-template-columns:1fr 1fr;gap:16px}.scenes article{background:#f7fafc;border:1px solid var(--line);border-radius:8px;padding:16px}h3{margin:0;font-size:16px}p,li,summary{font-size:14px;line-height:1.8;color:#6c8498}.prepare-guide{display:flex;justify-content:space-between;align-items:center;gap:16px;margin:16px 0;font-size:14px;color:#67849d}.metrics{display:flex;gap:36px;margin:22px 0}.metrics span{font-size:14px;color:#6f879b}.metrics strong{display:block;font-size:28px;color:#2069a6;font-variant-numeric:tabular-nums}small{font-size:14px}figure{margin:0}img{width:100%;border-radius:6px}figcaption{font-size:14px;color:#6c8498;margin-top:7px}.error{color:#b42318}details{margin-top:16px}summary{cursor:pointer}.transform{width:max-content;max-width:100%;overflow:auto;border-left:2px solid #8baac3;border-right:2px solid #8baac3;border-radius:5px;padding:8px;margin:16px 0}.transform>div{display:grid;grid-template-columns:repeat(4,100px);text-align:right;gap:18px;padding:7px;font-size:14px;font-variant-numeric:tabular-nums}.downloads{display:flex;flex-wrap:wrap;gap:10px}button{border:1px solid #cbdde9;border-radius:5px;background:#f6faff;color:#1a69b7;font-size:14px;padding:9px 13px;cursor:pointer}@media(max-width:750px){.scenes{grid-template-columns:1fr}.metrics{gap:15px;flex-wrap:wrap}.prepare-guide{align-items:flex-start;flex-direction:column}}
</style>
