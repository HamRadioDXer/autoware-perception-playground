<script setup lang="ts">
import TaskProgress from "@/components/common/TaskProgress.vue"
import { computed, ref, toRef } from 'vue'
import { useLidarCameraWorkbench, lidarCameraStateLabel as stateLabel, lidarCameraJobLabel as jobLabel, bagSizeLabel } from '@/composables/useLidarCameraWorkbench'
import LidarCameraSceneViewer from './LidarCameraSceneViewer.vue'
import LidarCameraBoardDiagram from './LidarCameraBoardDiagram.vue'
import type { LidarCameraOverview, LidarCameraPhase, LidarCameraRoi, LidarCameraRole } from '@/types/lidarCamera'

const props = defineProps<{ calibration: LidarCameraOverview; readOnly: boolean; phase: LidarCameraPhase }>()
const emit = defineEmits<{ refresh: []; 'update:phase': [phase: LidarCameraPhase] }>()
const w = useLidarCameraWorkbench(toRef(props, 'calibration'), toRef(props, 'readOnly'), () => emit('refresh'), phase => emit('update:phase', phase))
const { role, source, busy, error, notice, uploading, uploadProgress, uploadFile, datasetName, rigId, duration, recordedBags, libraryLoading, libraryError, dirty, manual, activeJob, locked, imported, scenes, ready, hasDraft, form, dataset, lidarStreams, imageStreams, stillImages, selectedRig, sceneJob, latestFailure, baseTransform, manualTransform, intrinsics, roleName, sceneProblem } = w
const fileInput = ref<HTMLInputElement>(), folderInput = ref<HTMLInputElement>()
const resultMode = ref<'official' | 'manual'>('official')
const showImport = ref(true)
const metricLabels = { training_rms_mm: '求解 RMSE', validation_rms_mm: '验证 RMSE', validation_max_mm: '验证最大残差' }
const boardLabels: Record<string, string> = { marker_size: '图像标签边长', delta_width_qr_center: '标签横向中心距的一半', delta_height_qr_center: '标签纵向中心距的一半', delta_width_circles: '圆心横向间距', delta_height_circles: '圆心纵向间距', circle_radius: '圆孔半径' }
const displayOverlay = computed(() => props.phase === 'validate' && resultMode.value === 'official' ? props.calibration.latest_result : null)
const currentScene = computed(() => scenes.value[role.value])
function picked(event: Event) { const input = event.target as HTMLInputElement; const files = Array.from(input.files ?? []); input.value = ''; void w.upload(files) }
function sceneStatus(key: LidarCameraRole) { return dirty[key] ? '待检测' : stateLabel(scenes.value[key]?.status) }
function metric(key: string) { const value = props.calibration.latest_result?.result.metrics?.[key]; return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(2) : '—' }
</script>

<template>
  <div class="lc-web-workbench">
    <div v-if="error" class="lc-alert error" role="alert">{{ error }}<button @click="error = ''">关闭</button></div>
    <div v-else-if="notice" class="lc-alert success" role="status">{{ notice }}<button @click="notice = ''">关闭</button></div>

    <div v-if="phase === 'configure'" class="lc-layout configuration">
      <LidarCameraBoardDiagram />
      <aside class="lc-controls">
        <div class="scroll-panel">
          <h2>核对标定参数</h2><p class="hint">选择本次使用的传感器组合，核对相机内参与标定板尺寸。</p>
          <label>相机与雷达<select v-model="rigId" aria-label="相机与雷达" :disabled="locked"><option v-for="rig in calibration.course.rigs" :key="rig.id" :value="rig.id">{{ rig.name }}</option></select></label>
          <dl class="config-facts"><div><dt>相机</dt><dd>{{ selectedRig?.camera_id || '—' }}</dd></div><div><dt>激光雷达</dt><dd>{{ selectedRig?.lidar_id || '—' }}</dd></div><div><dt>分辨率</dt><dd>{{ calibration.course.resolution.join(' × ') }}</dd></div><div><dt>相机模型</dt><dd>{{ calibration.course.model }}</dd></div><div><dt>标签字典</dt><dd>{{ calibration.course.marker_dictionary || 'DICT_6X6_250' }}</dd></div><div><dt>标签 ID</dt><dd>{{ calibration.course.marker_ids?.join('、') || '1、2、4、3' }}</dd></div></dl>
          <details open><summary>相机内参</summary><div class="parameter-grid"><label v-for="(value, key) in selectedRig?.intrinsics" :key="key">{{ key }}<output>{{ Number(value).toFixed(5) }}</output></label></div></details>
          <details><summary>标定板尺寸 · 米</summary><dl class="config-facts"><div v-for="(value, key) in calibration.course.board" :key="key"><dt>{{ boardLabels[key] || key }}</dt><dd>{{ value }} m</dd></div></dl></details>
        </div>
        <div class="panel-actions"><span v-if="calibration.configuration?.valid" class="success-text">✓ 参数已确认，可以进入数据准备</span><button class="primary" :disabled="locked || !rigId" @click="w.configure">{{ calibration.configuration?.valid ? '确认配置并进入数据准备' : '确认参数，下一步' }}</button>
        <TaskProgress v-if="activeJob" :job="activeJob" :title="activeJob.kind==='LC_CAPTURE'?'相机与点云采集':activeJob.kind==='LC_RUN'?'标定与验证':'场景检测'" :can-cancel="!readOnly" :cancel-disabled="busy" @cancel="w.control('cancel')"><span v-if="activeJob.kind==='LC_CAPTURE'">图片 {{activeJob.result?.frame_count??0}} 帧 · 点云 {{activeJob.result?.lidar_count??0}} 条</span><template #actions><button v-if="activeJob.kind==='LC_CAPTURE'&&activeJob.status==='RUNNING'" :disabled="busy||readOnly" @click="w.control('stop')">停止并保存</button></template></TaskProgress></div>
      </aside>
    </div>

    <div v-else-if="phase === 'data' || phase === 'validate'" class="lc-layout" :class="phase">
      <section class="lc-display">
        <div class="display-toolbar">
          <div class="role-tabs" aria-label="查看场景"><button v-for="key in (['train', 'validation'] as const)" :key="key" :class="{ active: role === key }" @click="role = key"><b>{{ key === 'train' ? 'A' : 'B' }}</b>{{ key === 'train' ? '求解场景' : '验证场景' }}<span :class="{ complete: scenes[key]?.status === 'READY' && !dirty[key] }">{{ sceneStatus(key) }}</span></button></div>
          <span class="display-note">{{ phase === 'data' ? '图像标签 · 三维点云' : '图像投影 · 三维点云' }}</span>
        </div>
        <div v-if="phase === 'validate' && baseTransform" class="result-switch"><button :class="{ active: resultMode === 'official' }" @click="resultMode = 'official'">算法标定结果</button><button :class="{ active: resultMode === 'manual' }" @click="resultMode = 'manual'">手动微调观察</button><span v-if="resultMode === 'manual'">微调仅用于观察</span></div>
        <div class="lc-stage" :class="{ empty: !sceneJob }">
          <LidarCameraSceneViewer v-if="sceneJob?.status === 'SUCCEEDED'" :session-id="calibration.session_id" :job="sceneJob" :title="roleName" :roi="form.auto_roi ? null : form.roi" :transform="phase === 'validate' && resultMode === 'manual' ? manualTransform : null" :intrinsics="intrinsics" :overlay-job="displayOverlay" :overlay-id="role === 'train' ? 'train_overlay' : 'validation_overlay'" />
          <div v-else class="empty-scene">
            <div class="empty-pair"><svg viewBox="0 0 120 90" aria-hidden="true"><rect x="14" y="14" width="92" height="62" rx="8"/><circle cx="44" cy="36" r="8"/><path d="m23 65 22-19 16 12 17-26 21 33M21 7h78"/></svg><span>＋</span><svg viewBox="0 0 120 90" aria-hidden="true"><path d="m23 30 37-18 37 18v35L60 83 23 65Zm0 0 37 18 37-18M60 48v35"/><circle v-for="(p,i) in [[40,34],[60,26],[79,36],[39,55],[60,58],[80,56]]" :key="i" :cx="p[0]" :cy="p[1]" r="2"/></svg></div>
            <h2>{{ activeJob?.kind === 'LC_SCENE' ? '正在检测标定板' : phase === 'validate' ? '先准备两个不同板位的场景' : '选择 Bag，开始准备场景' }}</h2>
            <p>{{ phase === 'validate' ? 'A 场景求解外参，B 场景验证误差。' : '在右侧导入数据、选择图像和点云，再点击“检测当前场景”。' }}</p>
            <button v-if="phase === 'data' && !readOnly" class="primary" :disabled="locked" @click="source = 'upload'; showImport = true; fileInput?.click()">上传本地 Bag</button>
            <button v-else class="primary" @click="emit('update:phase', 'data')">进入数据准备</button>
          </div>
        </div>
        <div class="display-footer"><span>{{ currentScene?.status === 'READY' ? `已检测 · ${currentScene.evidence.source?.lidar_message_count ?? '—'} 条点云 · ${Number(currentScene.evidence.source?.point_count ?? 0).toLocaleString()} 个点` : '两组数据需来自同一传感器安装条件，标定板位置不同。' }}</span><span v-if="dirty[role]">选择已修改，需重新检测</span></div>
      </section>

      <aside v-if="phase === 'data'" class="lc-controls">
        <div class="scroll-panel">
          <header class="panel-title"><div><h2>{{ roleName }}</h2><p class="hint">{{ role === 'train' ? '先准备这一组，用于求解外参。' : '移动标定板后录制第二组，用于独立验证。' }}</p></div><span class="status-chip" :class="{ good: currentScene?.status === 'READY' && !dirty[role] }">{{ sceneStatus(role) }}</span></header>
          <div v-if="!calibration.configuration?.valid" class="inline-message">先确认传感器和标定板参数。<button class="link" @click="emit('update:phase', 'configure')">去确认参数 →</button></div>
          <div class="scene-fields" @input="w.editScene" @change="w.editScene">
            <label>实验数据<select :value="form.dataset_id" aria-label="实验数据" :disabled="locked" @change="w.chooseDataset(($event.target as HTMLSelectElement).value)"><option value="">请选择或上传 Bag</option><option v-for="ds in calibration.datasets" :key="ds.id" :value="ds.id" :disabled="ds.status !== 'IMPORTED'">{{ ds.name }}{{ ds.status !== 'IMPORTED' ? ` · ${stateLabel(ds.status)}` : '' }}</option></select></label>
            <p v-if="dataset?.error" class="error-text" role="alert">{{ dataset.error }}</p>
            <template v-if="dataset?.status === 'IMPORTED'">
              <label>点云话题<select v-model="form.lidar_stream_id" aria-label="点云话题" :disabled="locked"><option value="">请选择点云话题</option><option v-for="stream in lidarStreams" :key="stream.id" :value="stream.id">{{ stream.name }} · {{ stream.count }} 条</option></select></label>
              <label>图像来源<select v-model="form.image_source" aria-label="图像来源" :disabled="locked"><option value="">请选择图像来源</option><optgroup v-if="imageStreams.length" label="Bag 图像话题"><option v-for="stream in imageStreams" :key="stream.id" :value="`stream:${stream.id}`">{{ stream.name }} · {{ stream.count }} 帧</option></optgroup><optgroup v-if="stillImages.length" label="配套图片"><option v-for="image in stillImages" :key="image.id" :value="`file:${image.id}`">{{ image.name }} · {{ image.width }}×{{ image.height }}</option></optgroup></select></label>
              <div class="field-pair"><label>开始时间 · 秒<input v-model.number="form.start_sec" aria-label="开始时间" type="number" min="0" step="0.1" :disabled="locked"></label><label>结束时间 · 秒<input v-model.number="form.end_sec" aria-label="结束时间" type="number" min="0.1" step="0.1" placeholder="自动" :disabled="locked"></label></div>
              <p class="hint">选取至少 2 秒、最多 {{ calibration.course.max_scene_sec ?? 30 }} 秒的静止片段。</p>
              <label class="checkbox"><input v-model="form.auto_roi" type="checkbox" :disabled="locked">自动寻找标定板</label>
              <fieldset v-if="!form.auto_roi" class="roi" :disabled="locked"><legend>点云范围 · 米</legend><label v-for="axis in ['x', 'y', 'z']" :key="axis"><b>{{ axis.toUpperCase() }}</b><input v-model.number="form.roi[`${axis}_min` as keyof LidarCameraRoi]" :aria-label="axis + ' 下限'" type="number" min="-50" max="50" step=".1"><span>至</span><input v-model.number="form.roi[`${axis}_max` as keyof LidarCameraRoi]" :aria-label="axis + ' 上限'" type="number" min="-50" max="50" step=".1"></label></fieldset>
            </template>
          </div>

          <section class="data-import"><div class="import-title"><h3>添加数据</h3><button v-if="imported.length" class="link" @click="showImport = !showImport">{{ showImport ? '收起' : '展开' }}</button></div>
            <div v-show="showImport || !imported.length">
              <nav class="source-tabs" aria-label="数据来源"><button :class="{ active: source === 'upload' }" @click="source = 'upload'">上传本地 Bag</button><button :class="{ active: source === 'library' }" @click="source = 'library'">我的录制 Bag</button><button v-if="calibration.course.live_capture_enabled" :class="{ active: source === 'live' }" @click="source = 'live'">实时采集</button></nav>
              <div v-if="source === 'upload'" class="upload-source"><p class="hint">支持 SQLite3 / MCAP；可同时选择配套图片。文件直接上传到当前账号。</p><label>数据名称<input v-model="datasetName" aria-label="数据名称" maxlength="100" :disabled="locked" placeholder="选填，例如：标定板位置 A"></label><div class="field-pair"><button :disabled="locked" @click="folderInput?.click()">选择 Bag 目录</button><button :disabled="locked" @click="fileInput?.click()">选择 Bag 文件</button></div></div>
              <div v-else-if="source === 'library'" class="bag-library"><p class="hint">实验一中本人录制且同时包含图像、点云的 Bag，可直接使用。</p><p v-if="libraryLoading">正在读取录制列表…</p><div v-else-if="libraryError" class="inline-message">{{ libraryError }}<button class="link" @click="w.loadLibrary">重新加载</button></div><p v-else-if="!recordedBags.length" class="inline-message">暂无图像与点云的联合录制。可在实验一勾选相机和激光雷达录制，也可以上传本地 Bag。</p><article v-for="bag in recordedBags" :key="bag.id"><strong>{{ bag.name }}</strong><span>{{ new Date(bag.created_at).toLocaleString() }} · {{ bagSizeLabel(bag.size_bytes) }}</span><small>{{ [...bag.image_topics, ...bag.lidar_topics].join('、') }}</small><button :disabled="locked" @click="w.useRecordedBag(bag.id)">用于{{ roleName }}</button></article></div>
              <div v-else><p class="hint">保持标定板和传感器静止，录制当前配置的图像与点云。</p><label>采集时长 · 秒<input v-model.number="duration" type="number" min="2" :max="calibration.course.max_capture_sec ?? 30" :disabled="locked"></label><button :disabled="locked || !calibration.configuration?.valid" @click="w.capture">开始录制{{ roleName }}</button></div>
            </div>
          </section>
          <div v-if="uploading" class="upload-progress" role="status"><strong>正在上传 {{ uploadProgress }}%</strong><progress :value="uploadProgress" max="100"/><span>{{ uploadFile }}</span><button @click="w.cancelUpload">取消上传</button></div>
          <p v-if="currentScene?.evidence.error" class="error-text" role="alert">{{ currentScene.evidence.error }}</p>
          <p v-if="latestFailure && !activeJob" class="error-text">最近一次{{ jobLabel(latestFailure.kind) }}{{ stateLabel(latestFailure.status) }}：{{ latestFailure.error || latestFailure.stage }}</p>
        </div>
        <div class="panel-actions"><p class="hint">{{ sceneProblem || (dirty[role] ? '检测后，图像和点云结果会显示在左侧。' : '可切换到另一组场景继续准备。') }}</p><button class="primary" :disabled="locked || Boolean(sceneProblem)" @click="w.detect">{{ currentScene?.status === 'READY' ? '重新检测当前场景' : '检测当前场景' }}</button><button v-if="currentScene?.status === 'READY' && role === 'train'" @click="role = 'validation'">下一步：准备验证场景 B →</button><button v-if="ready" :disabled="locked || hasDraft" @click="emit('update:phase', 'validate')">两组已就绪，进入标定 →</button>
        <TaskProgress v-if="activeJob" :job="activeJob" :title="activeJob.kind==='LC_CAPTURE'?'相机与点云采集':activeJob.kind==='LC_RUN'?'标定与验证':'场景检测'" :can-cancel="!readOnly" :cancel-disabled="busy" @cancel="w.control('cancel')"><span v-if="activeJob.kind==='LC_CAPTURE'">图片 {{activeJob.result?.frame_count??0}} 帧 · 点云 {{activeJob.result?.lidar_count??0}} 条</span><template #actions><button v-if="activeJob.kind==='LC_CAPTURE'&&activeJob.status==='RUNNING'" :disabled="busy||readOnly" @click="w.control('stop')">停止并保存</button></template></TaskProgress></div>
      </aside>

      <aside v-else class="lc-controls">
        <div class="scroll-panel">
          <h2>{{ resultMode === 'manual' && baseTransform ? '手动微调观察' : '标定与独立验证' }}</h2><p class="hint">使用 A 求解外参，将同一组外参应用到 B 检查误差。</p>
          <div class="scene-readiness"><button v-for="key in (['train', 'validation'] as const)" :key="key" @click="role = key"><span>{{ key === 'train' ? 'A 求解场景' : 'B 验证场景' }}</span><strong :class="{ 'success-text': scenes[key]?.status === 'READY' }">{{ sceneStatus(key) }}</strong></button></div>
          <div class="metric-stack"><div v-for="(label, key) in metricLabels" :key="key"><span>{{ label }}</span><strong>{{ metric(key) }} <small>mm</small></strong></div></div>
          <p v-if="calibration.acceptance.completed" :class="calibration.acceptance.passed ? 'success-text' : 'warning-text'">{{ calibration.acceptance.passed ? '✓ 独立验证通过' : '验证已完成，部分质量指标未达标' }}</p>
          <ul v-if="calibration.acceptance.completed && calibration.acceptance.reasons.length" class="acceptance-reasons"><li v-for="reason in calibration.acceptance.reasons" :key="reason">{{ reason }}</li></ul>
          <template v-if="resultMode === 'manual' && baseTransform"><p class="hint">以算法外参为起点，改变平移和旋转，观察投影变化。</p><div class="manual-grid"><label v-for="axis in (['x','y','z'] as const)" :key="axis">Δ{{ axis.toUpperCase() }} · m<input v-model.number="manual[axis]" type="number" min="-.5" max=".5" step=".005"></label><label v-for="axis in (['roll','pitch','yaw'] as const)" :key="axis">Δ{{ axis }} · °<input v-model.number="manual[axis]" type="number" min="-30" max="30" step=".1"></label></div><button @click="w.resetManual">恢复算法结果</button></template>
          <div v-if="!ready || hasDraft" class="inline-message">{{ hasDraft ? '场景选择已修改，请先重新检测。' : '先完成两组场景检测，再开始标定。' }}<button class="link" @click="emit('update:phase', 'data')">返回数据准备 →</button></div>
        </div>
        <div class="panel-actions"><button class="primary" :disabled="locked || !ready || hasDraft" @click="w.run">{{ calibration.latest_result ? '重新标定与验证' : '开始标定与独立验证' }}</button><button v-if="calibration.acceptance.completed" @click="emit('update:phase', 'submit')">查看结果并答题提交 →</button><span class="hint">FAST-Calib2 · {{ baseTransform ? '结果已保存到本次实验' : '完成后自动保存结果' }}</span>
        <TaskProgress v-if="activeJob" :job="activeJob" :title="activeJob.kind==='LC_CAPTURE'?'相机与点云采集':activeJob.kind==='LC_RUN'?'标定与验证':'场景检测'" :can-cancel="!readOnly" :cancel-disabled="busy" @cancel="w.control('cancel')"><span v-if="activeJob.kind==='LC_CAPTURE'">图片 {{activeJob.result?.frame_count??0}} 帧 · 点云 {{activeJob.result?.lidar_count??0}} 条</span><template #actions><button v-if="activeJob.kind==='LC_CAPTURE'&&activeJob.status==='RUNNING'" :disabled="busy||readOnly" @click="w.control('stop')">停止并保存</button></template></TaskProgress></div>
      </aside>
    </div>
    <input ref="fileInput" type="file" multiple accept=".db3,.mcap,.yaml,.png,.jpg,.jpeg,.bmp" aria-label="上传标定 Bag 文件" hidden @change="picked">
    <input ref="folderInput" type="file" multiple webkitdirectory directory aria-label="上传标定 Bag 目录" hidden @change="picked">
  </div>
</template>
<style scoped src="./LidarCameraWebWorkbench.css" />
