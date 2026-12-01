<script setup lang="ts">
import TaskProgress from "@/components/common/TaskProgress.vue"
import {
  computed,
  nextTick,
  onBeforeUnmount,
  reactive,
  ref,
  shallowRef,
  watch,
} from "vue";
import { perceptionApi as api } from "@/api/perception";
import type {
  CameraPose,
  PerceptionOverview,
  PointFrame,
  PointBox,
  PreprocessingMode,
  PreprocessingStatistics,
} from "@/types/perception";
import PointCloudViewport from "./PointCloudViewport.vue";
import { FrameBuffer, frameIntervalMs, nominalIntervalMs } from "./frameBuffer";

const props = defineProps<{
  sessionId: number;
  overview: PerceptionOverview;
  frames: PointFrame[];
  readOnly: boolean;
  visible: boolean;
}>();
const emit = defineEmits<{ refresh: []; cluster: [] }>();
const mode = ref<PreprocessingMode>("downsample");
const modes = {
  downsample: "体素降采样",
  ground: "地面去除",
  pipeline: "组合处理与聚类",
};
const settings = reactive<Record<string, number>>({});
const selectedRun = ref("");
const leftPanel = ref(true), rightPanel = ref(true);
const outputLayer = ref("downsampled");
const index = ref(0),
  playing = ref(false),
  speed = ref(1);
const busy = ref(false),
  loading = ref(false),
  buffering = ref(false),
  error = ref("");
const showBoxes = ref(true),
  showGrid = ref(true),
  color = ref("height"),
  fps = ref(0);
const camera = ref<CameraPose>({ position: [-32, -42, 35], target: [8, 0, 0] });
const frames = computed(() =>
  props.frames
    .filter((f) => f.split === "practice")
    .slice(0, props.overview.course.practice_frame_limit ?? 12),
);
const target = computed(() => frames.value[index.value]);
const datasetId = computed(() => props.overview.parameters?.dataset_id);
const config = computed(() => props.overview.preprocessing?.configuration);
const parametersValid = computed(() =>
  Object.entries(config.value?.parameters ?? {}).every(
    ([key, spec]) =>
      typeof settings[key] === "number" &&
      Number.isFinite(settings[key]) &&
      settings[key]! >= spec.min &&
      settings[key]! <= spec.max,
  ),
);
const runs = computed(() =>
  (props.overview.preprocessing?.runs ?? []).filter(
    (r) => r.dataset_id === datasetId.value,
  ),
);
const run = computed(() => runs.value.find((r) => r.id === selectedRun.value));
const active = computed(() =>
  props.overview.jobs.find((j) => ["QUEUED", "RUNNING"].includes(j.status)),
);
const disabled = computed(() => props.readOnly || !!active.value || busy.value);
const specs = computed(() =>
  Object.entries(config.value?.parameters ?? {}).filter(
    ([key]) =>
      mode.value === "pipeline" ||
      (mode.value === "downsample"
        ? key === "voxel_size"
        : key !== "voxel_size"),
  ),
);
const layers = computed(() =>
  (run.value?.snapshot.mode ?? mode.value) === "downsample"
    ? { downsampled: "降采样结果" }
    : (run.value?.snapshot.mode ?? mode.value) === "pipeline"
      ? {
          downsampled: "降采样结果",
          nonground: "非地面点云",
          ground: "去除的地面点",
        }
      : { nonground: "非地面点云", ground: "去除的地面点" },
);
const changed = computed(
  () =>
    run.value &&
    (run.value.snapshot.mode !== mode.value ||
      Object.keys(settings).some(
        (k) => settings[k] !== run.value!.snapshot.parameters.preprocessing[k],
      ) ||
      (mode.value === "pipeline" &&
        ["tolerance", "min_points", "voxel_size"].some(
          (k) =>
            props.overview.parameters?.cluster[k] !==
            run.value!.snapshot.parameters.cluster[k],
        ))),
);
const cadence = computed(() => nominalIntervalMs(frames.value));
interface Bundle {
  frame: PointFrame;
  raw: Float32Array;
  processed: Float32Array | null;
  boxes: PointBox[];
  stats?: PreprocessingStatistics;
  layer: string;
  roi: boolean;
}
const displayed = shallowRef<Bundle | null>(null);
const stat = computed(() => displayed.value?.stats);
const shownIndex = computed(() =>
  frames.value.findIndex((f) => f.id === displayed.value?.frame.id),
);
let buffer: FrameBuffer<Bundle> | undefined,
  context = "",
  epoch = 0,
  disposed = false,
  presentedAt = 0;
let timer: ReturnType<typeof setTimeout> | undefined,
  loadingTimer: ReturnType<typeof setTimeout> | undefined;

watch(
  config,
  (c) => {
    if (c && !Object.keys(settings).length) resetParameters();
  },
  { immediate: true },
);
watch(
  () => [props.sessionId, datasetId.value],
  () => {
    buffer?.dispose();
    buffer = undefined;
    ++epoch;
    displayed.value = null;
    index.value = 0;
    playing.value = false;
    selectedRun.value = "";
    error.value = "";
  },
);
watch(
  () => runs.value.at(-1)?.id,
  (id) => {
    if (id) {
      selectedRun.value = id;
      restoreRun();
    }
  },
  { immediate: true },
);
function resetParameters() {
  for (const [key, spec] of Object.entries(config.value?.parameters ?? {}))
    settings[key] = spec.default;
}
function restoreRun() {
  playing.value = false;
  const r = run.value;
  if (!r) return;
  mode.value = r.snapshot.mode;
  Object.assign(settings, r.snapshot.parameters.preprocessing);
  outputLayer.value =
    r.snapshot.mode === "downsample" ? "downsampled" : "nonground";
  index.value = Math.max(
    0,
    frames.value.findIndex((f) => f.id === r.snapshot.frame_ids[0]),
  );
}
function chooseMode(value: PreprocessingMode) {
  playing.value = false;
  mode.value = value;
}
async function execute(scope: "frame" | "clip") {
  if (disabled.value || !target.value || !parametersValid.value) return;
  playing.value = false;
  busy.value = true;
  error.value = "";
  try {
    await api.preprocess(
      props.sessionId,
      mode.value,
      scope,
      { ...settings },
      scope === "frame" ? target.value.id : undefined,
    );
    emit("refresh");
  } catch (e) {
    error.value = e instanceof Error ? e.message : "预处理任务启动失败";
  } finally {
    busy.value = false;
  }
}
async function cancel() {
  if (!active.value || props.readOnly) return;
  busy.value = true;
  try {
    await api.cancel(props.sessionId, active.value.id);
    emit("refresh");
  } catch (e) {
    error.value = e instanceof Error ? e.message : "取消失败";
  } finally {
    busy.value = false;
  }
}
async function loadFrame() {
  const seq = ++epoch;
  clearTimeout(timer);
  clearTimeout(loadingTimer);
  buffering.value = false;
  if (!props.visible || !target.value || !datasetId.value) {
    loading.value = false;
    return;
  }
  const sid = props.sessionId,
    did = datasetId.value,
    fid = target.value;
  const chosen = run.value,
    layer = outputLayer.value;
  const key = JSON.stringify([sid, did, chosen?.id, layer]);
  if (!buffer || context !== key) {
    buffer?.dispose();
    context = key;
    displayed.value = null;
    buffer = new FrameBuffer(async (f, signal) => {
      const available = chosen?.snapshot.frame_ids.includes(f.id);
      const [raw, processed, objects] = await Promise.all([
        api.cloud(
          sid,
          did,
          f.id,
          signal,
          available ? "roi" : "raw",
          available ? chosen!.id : undefined,
        ),
        available
          ? api.cloud(sid, did, f.id, signal, layer, chosen!.id)
          : Promise.resolve(null),
        available &&
        chosen!.snapshot.mode === "pipeline" &&
        layer === "nonground"
          ? api.objects(sid, did, f.id, chosen!.id, "preprocessing", signal)
          : Promise.resolve(null),
      ]);
      return {
        frame: f,
        raw,
        processed,
        boxes: objects?.objects ?? [],
        stats: available ? chosen!.snapshot.frame_statistics[f.id] : undefined,
        layer,
        roi: Boolean(available),
      };
    });
  }
  loading.value = true;
  loadingTimer = setTimeout(() => {
    buffering.value = true;
  }, 150);
  try {
    const pending = buffer.read(fid);
    buffer.prefetch(
      Array.from(
        { length: Math.min(5, frames.value.length) },
        (_, n) => frames.value[(index.value + n) % frames.value.length]!,
      ),
    );
    const next = await pending;
    if (seq !== epoch || disposed) return;
    displayed.value = next;
    error.value = "";
    presentedAt = performance.now();
    await nextTick();
  } catch (e) {
    if (seq === epoch && !disposed) {
      playing.value = false;
      error.value =
        "点云加载失败，已暂停：" + (e instanceof Error ? e.message : "请重试");
    }
  } finally {
    if (seq === epoch) {
      clearTimeout(loadingTimer);
      buffering.value = false;
      loading.value = false;
      schedule();
    }
  }
}
watch(
  () => [
    props.visible,
    target.value?.id,
    datasetId.value,
    selectedRun.value,
    outputLayer.value,
  ],
  () => void loadFrame(),
  { immediate: true },
);
watch(
  () => props.visible,
  (visible) => {
    if (!visible) playing.value = false;
  },
);
watch([playing, speed], ([play], [old]) => {
  if (play && !old) presentedAt = performance.now();
  if (play && error.value) void loadFrame();
  else schedule();
});
function schedule() {
  clearTimeout(timer);
  if (
    !playing.value ||
    loading.value ||
    !props.visible ||
    disposed ||
    frames.value.length < 2
  )
    return;
  const delay =
    frameIntervalMs(frames.value, index.value, cadence.value) / speed.value;
  timer = setTimeout(
    () => {
      index.value = (index.value + 1) % frames.value.length;
    },
    Math.max(0, delay - (performance.now() - presentedAt)),
  );
}
const number = (n?: number) => (n == null ? "—" : n.toLocaleString());
const removed = computed(() =>
  stat.value?.roi_points
    ? (100 * (1 - stat.value.output_points / stat.value.roi_points)).toFixed(1)
    : "—",
);
onBeforeUnmount(() => {
  disposed = true;
  ++epoch;
  buffer?.dispose();
  clearTimeout(timer);
  clearTimeout(loadingTimer);
});
</script>

<template>
  <section class="preprocess-workbench" :class="{ 'without-controls': !leftPanel, 'without-results': !rightPanel }" aria-label="点云预处理工作台">
    <aside v-show="leftPanel" class="preprocess-controls">
      <div class="preprocess-title">
        <h2>点云预处理</h2>
      </div>
      <div class="mode-options" aria-label="预处理算法">
        <button
          v-for="(label, key) in modes"
          :key="key"
          :class="{ current: mode === key }"
          :disabled="disabled"
          @click="chooseMode(key)"
        >
          {{ label }}
        </button>
      </div>
      <p class="pipeline-path">
        {{
          mode === "downsample"
            ? "原始点云 → 体素降采样"
            : mode === "ground"
              ? "原始点云 → 地面去除"
              : "原始点云 → 降采样 → 去地面 → 聚类"
        }}
      </p>
      <div class="preprocess-parameters">
        <div
          v-for="[key, spec] in specs"
          :key="key"
          class="preprocess-parameter"
        >
          <label :for="`preprocess-${key}`" :title="spec.help"
            >{{ spec.label }} <small>{{ spec.unit }} ⓘ</small></label
          >
          <input
            :id="`preprocess-${key}`"
            v-model.number="settings[key]"
            class="parameter-number"
            type="number"
            :min="spec.min"
            :max="spec.max"
            :step="spec.step"
            :disabled="disabled"
            :aria-label="spec.label"
            :title="spec.help"
          />
          <input
            v-model.number="settings[key]"
            type="range"
            :min="spec.min"
            :max="spec.max"
            :step="spec.step"
            :disabled="disabled"
            :aria-label="spec.label + '滑块'"
          />
        </div>
        <div v-if="mode === 'pipeline'" class="cluster-parameters">
          <strong>后续聚类 · 已保存参数</strong>
          <p>
            距离 {{ overview.parameters?.cluster.tolerance }} m · 最少
            {{ overview.parameters?.cluster.min_points }} 点<br />聚类搜索体素
            {{ overview.parameters?.cluster.voxel_size }} m
          </p>
          <button @click="emit('cluster')">调整聚类参数 →</button>
        </div>
      </div>
      <div class="preprocess-actions">
        <el-button
          :disabled="disabled || !target || loading || !parametersValid"
          @click="execute('frame')"
          >预处理当前帧</el-button
        >
        <el-button
          type="primary"
          :disabled="disabled || !frames.length || !parametersValid"
          @click="execute('clip')"
          >运行预处理片段（{{ frames.length }} 帧）</el-button
        >
        <button
          :disabled="disabled"
          class="reset-parameters"
          @click="resetParameters"
        >
          恢复预处理默认参数
        </button>
      </div>
      <TaskProgress v-if="active" :job="active" title="任务进度" :can-cancel="!readOnly" :cancel-disabled="busy || readOnly" @cancel="cancel" />
      <p v-if="!parametersValid" class="pending-parameters">
        请在允许范围内填写完整的参数数值。
      </p>
    </aside>
    <div class="preprocess-main">
      <el-alert v-if="error" :title="error" type="error" :closable="false"
        ><el-button size="small" :disabled="loading" @click="loadFrame"
          >重新加载</el-button
        ></el-alert
      >
      <div class="preprocess-toolbar">
        <div>
          <button :aria-pressed="leftPanel" @click="leftPanel = !leftPanel">{{ leftPanel ? "收起参数" : "展开参数" }}</button>
          <button :aria-pressed="rightPanel" @click="rightPanel = !rightPanel">{{ rightPanel ? "收起结果" : "展开结果" }}</button>
          <button @click="leftPanel = rightPanel = !(leftPanel || rightPanel)">{{ leftPanel || rightPanel ? "专注视图" : "恢复布局" }}</button>
          <button
            @click="camera = { position: [7.99, 0, 80], target: [8, 0, 0] }"
          >
            俯视</button
          ><button
            @click="camera = { position: [-32, -42, 35], target: [8, 0, 0] }"
          >
            复位视角
          </button>
        </div>
        <span
          >渲染 {{ fps }} FPS · 数据约
          {{ (1000 / cadence).toFixed(1) }} 帧/s</span
        >
      </div>
      <div class="preprocess-views" :data-frame-id="displayed?.frame.id">
        <PointCloudViewport
          v-if="visible"
          :point-size="0.16"
          :cloud="displayed?.raw ?? null"
          :boxes="[]"
          :truth="[]"
          :selected="null"
          :camera="camera"
          :color-mode="color"
          :show-boxes="false"
          :show-truth="false"
          :show-grid="showGrid"
          :title="
            displayed?.roi ? '处理前 · 课程区域内原始点云' : '处理前 · 原始点云'
          "
          :loading="buffering || (!displayed && loading)"
          @camera="(v) => (camera = v)"
          @performance="(v) => (fps = v)"
        />
        <PointCloudViewport
          v-if="visible"
          :point-size="0.16"
          :cloud="displayed?.processed ?? null"
          :boxes="displayed?.boxes ?? []"
          :truth="[]"
          :selected="null"
          :camera="camera"
          :color-mode="color"
          :show-boxes="showBoxes"
          :show-truth="false"
          :show-grid="showGrid"
          :title="
            '处理后 · ' +
            (layers[displayed?.layer as keyof typeof layers] ?? '点云结果')
          "
          :loading="buffering || (!displayed && loading)"
          empty-message="当前帧还没有处理结果，请运行当前帧或练习片段"
          @camera="(v) => (camera = v)"
        />
      </div>
      <div class="preprocess-layers">
        <label
          >处理后图层
          <select
            v-model="outputLayer"
            :disabled="!run"
            aria-label="预处理结果图层"
          >
            <option v-for="(label, key) in layers" :key="key" :value="key">
              {{ label }}
            </option>
          </select></label
        >
        <label><input v-model="showGrid" type="checkbox" /> 网格</label>
        <label
          ><input
            v-model="showBoxes"
            type="checkbox"
            :disabled="
              run?.snapshot.mode !== 'pipeline' || outputLayer !== 'nonground'
            "
          />
          聚类框</label
        >
        <select v-model="color" aria-label="预处理点云着色">
          <option value="height">高度着色</option>
          <option value="intensity">强度着色</option>
        </select>
      </div>
      <div class="preprocess-timeline">
        <div>
          <button :disabled="frames.length < 2" @click="playing = !playing">
            {{ playing ? "暂停预处理回放" : "播放预处理回放" }}</button
          ><button
            :disabled="index === 0"
            @click="
              playing = false;
              index--;
            "
          >
            上一帧</button
          ><button
            :disabled="index >= frames.length - 1"
            @click="
              playing = false;
              index++;
            "
          >
            下一帧</button
          ><select v-model="speed" aria-label="预处理播放速度">
            <option :value="0.5">0.5×</option>
            <option :value="1">1×</option>
            <option :value="2">2×</option></select
          ><span
            >{{ displayed?.frame.id ?? "—" }} · {{ shownIndex + 1 }}/{{
              frames.length
            }}</span
          >
        </div>
        <input
          v-model.number="index"
          type="range"
          min="0"
          :max="Math.max(0, frames.length - 1)"
          :disabled="!frames.length"
          aria-label="预处理时间轴"
          @input="playing = false"
        />
        <small
          >两侧同步帧与视角 ·
          点数统计基于后台完整点云，画面按显示上限抽取</small
        >
      </div>

    </div>
    <aside v-show="rightPanel" class="preprocess-summary">
      <h2>处理结果</h2>
      <label
        >历史运行<select
          v-model="selectedRun"
          aria-label="预处理历史运行"
          @change="restoreRun"
        >
          <option value="" disabled>尚无预处理运行</option>
          <option v-for="r in [...runs].reverse()" :key="r.id" :value="r.id">
            {{ modes[r.snapshot.mode] }} ·
            {{ r.snapshot.scope === "clip" ? "片段" : "单帧" }} ·
            {{
              new Date(r.created_at).toLocaleTimeString("zh-CN", {
                hour12: false,
              })
            }}
          </option>
        </select></label
      >
      <p v-if="changed" class="pending-parameters">
        参数待运行，下方仍是所选历史结果。
      </p>
      <template v-if="stat">
        <div class="point-stat">
          <span>原始点数</span><b>{{ number(stat.raw_points) }}</b>
        </div>
        <div class="point-stat">
          <span>课程区域内</span><b>{{ number(stat.roi_points) }}</b>
        </div>
        <div v-if="stat.downsampled_points != null" class="point-stat">
          <span>降采样后</span><b>{{ number(stat.downsampled_points) }}</b>
        </div>
        <div v-if="stat.ground_points != null" class="point-stat">
          <span>去除的地面点</span><b>{{ number(stat.ground_points) }}</b>
        </div>
        <div v-if="stat.nonground_points != null" class="point-stat">
          <span>保留非地面点</span><b>{{ number(stat.nonground_points) }}</b>
        </div>
        <div class="reduction">
          <strong>{{ removed }}<small>%</small></strong
          ><span>相对区域内原始点数减少</span>
        </div>
        <div class="point-stat">
          <span>本帧处理耗时</span><b>{{ stat.duration_ms.toFixed(1) }} ms</b>
        </div>
        <div v-if="run?.snapshot.mode === 'pipeline'" class="point-stat">
          <span>聚类目标数</span><b>{{ stat.object_count }}</b>
        </div>
        <p class="teaching-note">
          点数减少不等于效果更好，请同时检查小目标、路缘和坡道是否保留。
        </p>
      </template>
      <p v-else class="teaching-note">
        运行后在这里查看真实点数变化、处理耗时及参数快照。
      </p>
      <template v-if="run"
        ><h3>本次运行参数</h3>
        <div
          v-for="(v, k) in run.snapshot.parameters.preprocessing"
          :key="k"
          class="saved-parameter"
        >
          <span>{{ run.snapshot.configuration.parameters[k]?.label ?? k }}</span
          ><b>{{ v }} {{ run.snapshot.configuration.parameters[k]?.unit }}</b>
        </div>
        <small class="evidence-id"
          >证据 #{{ run.evidence_id }} ·
          {{ run.snapshot.frame_ids.length }} 帧</small
        ></template
      >
    </aside>
  </section>
</template>

<style scoped>
.preprocess-workbench {
  display: grid;
  grid-template-columns: var(--controls-width, 280px) minmax(0, 1fr) var(--results-width, 260px);
  border: 1px solid #dbe4ee;
  border-radius: 10px;
  overflow: hidden;
  background: white;
  min-height: 0;
  flex: 1;
  height: auto;
}
.preprocess-workbench.without-controls { grid-template-columns: minmax(0, 1fr) var(--results-width, 260px); }
.preprocess-workbench.without-results { grid-template-columns: var(--controls-width, 280px) minmax(0, 1fr); }
.preprocess-workbench.without-controls.without-results { grid-template-columns: minmax(0, 1fr); }
.preprocess-controls,
.preprocess-summary {
  min-width: 0;
  padding: 18px;
  overflow-y: auto;
  min-height: 0;
}
.preprocess-controls {
  display: flex;
  flex-direction: column;
  gap: 8px;
  overflow: hidden;
}
.preprocess-controls > :not(.preprocess-parameters) {
  flex-shrink: 0;
}
.preprocess-title h2,
.preprocess-summary h2 {
  font-size: 17px;
  margin: 6px 0 10px;
}
.teaching-note {
  font-size: 12px;
  color: #7c8ea2;
  line-height: 1.65;
  margin: 0;
}
.mode-options {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 6px;
}
.mode-options button:last-child {
  grid-column: 1 / -1;
}
.mode-options button {
  border: 1px solid #dce6f0;
  background: #f7f9fc;
  color: #516d86;
  border-radius: 7px;
  padding: 9px;
  text-align: left;
}
.mode-options button.current {
  background: #e8f2ff;
  color: #2568ac;
  border-color: #87b5e5;
  font-weight: 600;
}
.pipeline-path {
  font-size: 11px;
  color: #3b7bb2;
  line-height: 1.6;
  margin: 0;
}
.preprocess-parameters {
  flex: 1;
  overflow-y: auto;
  min-height: 0;
}
.preprocess-parameter {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 72px;
  gap: 8px;
  align-items: center;
  padding: 12px 0;
  border-bottom: 1px solid #edf1f5;
}
.preprocess-parameter label {
  font-size: 12px;
  color: #36516c;
}
.preprocess-parameter small {
  color: #7b92aa;
}
.preprocess-parameter .parameter-number {
  width: 72px;
  min-width: 0;
  padding: 6px 8px;
  border: 1px solid #dce6f0;
  border-radius: 5px;
  color: #36516c;
  background: #f8fafc;
  box-sizing: border-box;
}
.preprocess-parameter input[type="range"],
.preprocess-parameter p {
  grid-column: 1/-1;
  width: 100%;
  margin: 0;
}
.preprocess-parameter p,
.cluster-parameters p {
  font-size: 11px;
  line-height: 1.6;
  color: #8090a1;
}
.preprocess-parameter input {
  accent-color: #3c8bbc;
}
.preprocess-actions {
  display: grid;
  gap: 8px;
}
.preprocess-actions :deep(.el-button) {
  margin-left: 0;
}
.reset-parameters,
.cluster-parameters button {
  background: none;
  border: 0;
  color: #4384b7;
  font-size: 12px;
  padding: 6px 0;
  cursor: pointer;
}
.cluster-parameters {
  margin-top: 15px;
  font-size: 12px;
}
.preprocess-main {
  min-width: 0;
  display: flex;
  flex-direction: column;
  background: #0b1825;
  min-height: 0;
}
.preprocess-toolbar,
.preprocess-layers,
.preprocess-timeline {
  flex-shrink: 0;
  color: #b1c6d8;
  font-size: 12px;
  padding: 10px 14px;
}
.preprocess-toolbar {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  align-items: center;
  background: #102131;
}
.preprocess-main button,
.preprocess-main select {
  border: 1px solid #294359;
  background: #142d40;
  color: #c8dae8;
  border-radius: 5px;
  padding: 6px 8px;
  font-size: 11px;
  margin-right: 5px;
}
.preprocess-main button:disabled {
  opacity: 0.45;
}
.preprocess-views {
  flex: 1;
  min-height: 160px;
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 1px;
  background: #2a3d4f;
}
.preprocess-views :deep(.cloud-view) {
  min-height: 0;
}
.preprocess-layers {
  display: flex;
  gap: 10px;
  align-items: center;
  flex-wrap: wrap;
  border-top: 1px solid #22354a;
}
.preprocess-layers label {
  display: flex;
  align-items: center;
  gap: 5px;
}
.preprocess-layers input {
  accent-color: #61c8b5;
}
.preprocess-timeline {
  border-top: 1px solid #22354a;
}
.preprocess-timeline > div {
  display: flex;
  align-items: center;
  gap: 2px;
}
.preprocess-timeline span {
  margin-left: auto;
  font-variant-numeric: tabular-nums;
}
.preprocess-timeline input {
  width: 100%;
  accent-color: #63baab;
  margin: 13px 0 8px;
}
.preprocess-timeline small {
  font-size: 10px;
  color: #7590a8;
}
.preprocess-summary > label {
  font-size: 12px;
  color: #71879c;
  display: grid;
  gap: 7px;
}
.preprocess-summary select {
  width: 100%;
  font-size: 11px;
  border: 1px solid #dbe4ee;
  border-radius: 5px;
  padding: 8px;
  background: white;
  color: #466078;
}
.point-stat,
.saved-parameter {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  align-items: center;
  padding: 12px 0;
  border-bottom: 1px solid #eef2f6;
  font-size: 12px;
  color: #6c8398;
}
.point-stat b,
.saved-parameter b {
  font-size: 13px;
  color: #2d546e;
  font-variant-numeric: tabular-nums;
}
.reduction {
  background: #edf7f5;
  border-radius: 9px;
  margin: 15px 0;
  display: grid;
  gap: 4px;
  padding: 16px;
  color: #3d8d80;
}
.reduction strong {
  font-size: 30px;
  line-height: 1;
}
.reduction small {
  font-size: 15px;
  margin-left: 3px;
}
.reduction span {
  font-size: 11px;
}
.pending-parameters {
  font-size: 12px;
  color: #a27427;
  line-height: 1.6;
}
.preprocess-summary h3 {
  font-size: 13px;
  margin-top: 20px;
}
.saved-parameter {
  font-size: 11px;
  padding: 8px 0;
}
.saved-parameter b {
  font-size: 11px;
}
.evidence-id {
  font-size: 10px;
  color: #8b9aa9;
  display: block;
  margin-top: 15px;
}
.preprocess-progress {
  padding: 10px;
  color: #b5cbdf;
  font-size: 12px;
}
.preprocess-progress > span {
  margin-right: 12px;
}
.preprocess-progress :deep(.el-progress) {
  margin-top: 8px;
}
@media (max-width: 1400px) {
  .preprocess-controls, .preprocess-summary { padding: 14px; }
  .preprocess-toolbar { flex-wrap: wrap; gap: 6px; }
  .preprocess-views :deep(.view-label small) { display: none; }
}
@media (max-width: 800px) {
  .preprocess-workbench, .preprocess-workbench.without-controls, .preprocess-workbench.without-results { display: flex; flex-direction: column; flex: none; height: auto; }
  .preprocess-controls { max-height: 430px; }
  .preprocess-parameters { min-height: 120px; }
  .preprocess-main { height: 650px; flex: none; }
  .preprocess-summary { max-height: 440px; }
  .preprocess-views { grid-template-columns: 1fr; grid-template-rows: 1fr 1fr; }
  .preprocess-timeline > div { flex-wrap: wrap; }
}
@media (max-height: 600px) and (min-width: 801px) {
  .preprocess-workbench { flex: none; height: 500px; }
}
</style>
