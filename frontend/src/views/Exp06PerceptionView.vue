<script setup lang="ts">
import TaskProgress from "@/components/common/TaskProgress.vue"
import ExperimentToolbar from '@/components/common/ExperimentToolbar.vue'
import {
  computed,
  nextTick,
  onBeforeUnmount,
  onMounted,
  reactive,
  ref,
  shallowRef,
  watch,
} from "vue";
import { useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import { perceptionApi as api } from "@/api/perception";
import { sessionsApi } from "@/api/sessions";
import { isSessionReadOnly } from "@/utils/format";
import type { ExperimentSession, Report } from "@/types";
import type {
  Algorithm,
  CameraPose,
  Comparison,
  DetectionFrame,
  Observation,
  PerceptionOverview,
  PerceptionParameters,
  PerceptionRun,
  PointFrame,
} from "@/types/perception";
import PointCloudViewport from "@/components/exp06/PointCloudViewport.vue";
import PerceptionStepIcon from "@/components/exp06/PerceptionStepIcon.vue";
import {
  FrameBuffer,
  frameIntervalMs,
  nominalIntervalMs,
} from "@/components/exp06/frameBuffer";
import PerceptionReviewPanel from "@/components/exp06/PerceptionReviewPanel.vue";
import ReportCard from "@/components/exp01/ReportCard.vue";
const props = defineProps<{ sessionId: number; reviewOnly?: boolean }>();
const router = useRouter();
const overview = ref<PerceptionOverview | null>(null),
  session = ref<ExperimentSession | null>(null),
  report = ref<Report | null>(null);
const error = ref(""),
  busy = ref(false),
  loading = ref(true),
  step = ref("data"),
  algorithm = ref<Algorithm>("cluster"),
  dual = ref(false),
  leftPanel = ref(true),
  rightPanel = ref(true);
const params = ref<PerceptionParameters | null>(null),
  allFrames = ref<PointFrame[]>([]),
  index = ref(0),
  scope = ref("clip");
interface DisplayFrame {
  frame: PointFrame;
  cloud: Float32Array | null;
  layer: string;
  results: Record<Algorithm, DetectionFrame>;
}
const displayed = shallowRef<DisplayFrame | null>(null);
const displayedFrame = computed(() => displayed.value?.frame);
const displayedIndex = computed(() =>
  frames.value.findIndex((f) => f.id === displayedFrame.value?.id),
);
const frameError = ref("");
const cloudLoading = ref(false),
  showBuffering = ref(false),
  layer = ref("raw"),
  color = ref("height");
const emptyResults: Record<Algorithm, DetectionFrame> = {
  cluster: { objects: [], truth: [], labelled: false },
  centerpoint: { objects: [], truth: [], labelled: false },
};
const results = computed(() => displayed.value?.results ?? emptyResults);
const selectedRuns = reactive<Record<Algorithm, string>>({
    cluster: "",
    centerpoint: "",
  }),
  selectedBox = ref<string | null>(null),
  detailAlgorithm = ref<Algorithm>("cluster");
const frameLatency = ref(0);
// Keep frozen course step codes: the scored cluster run already performs
// ground removal, voxel-based clustering and bounding-box estimation together.
const navigationSteps = computed(() =>
  (overview.value?.course.steps ?? [])
    .filter((s) => s.code !== "preprocess")
    .map((s) => ({
      ...s,
      name: s.code === "cluster" ? "传统点云感知" : s.code === "centerpoint" ? "深度模型感知" : s.name,
    })),
);
const parameterGroups = computed(() => {
  const entries = Object.entries(overview.value?.course.parameters[algorithm.value] ?? {});
  if (algorithm.value === "centerpoint")
    return [{ title: "模型参数", entries }];
  const preprocessingKeys = new Set(["ground_height", "voxel_size"]);
  return [
    { title: "预处理参数", entries: entries.filter(([key]) => preprocessingKeys.has(key)) },
    { title: "聚类参数", entries: entries.filter(([key]) => !preprocessingKeys.has(key)) },
  ].filter((group) => group.entries.length);
});
const showBoxes = ref(true),
  showTruth = ref(false),
  showGrid = ref(true),
  playing = ref(false),
  speed = ref(1),
  fps = ref(0);
const initialCamera: CameraPose = {
  position: [-32, -42, 35],
  target: [8, 0, 0],
};
const camera = ref<CameraPose>(structuredClone(initialCamera));
const notes = ref<Observation[]>([]),
  note = ref(""),
  tag = ref("false_negative"),
  answers = reactive<Record<string, string>>({}),
  answerDirty = ref(false);
const uploadLabel = ref(""),
  streamSelection = reactive<Record<string, string>>({}),
  importInput = ref<HTMLInputElement>();
let refreshEpoch = 0;
let poll: ReturnType<typeof setTimeout> | undefined;
let playback: ReturnType<typeof setTimeout> | undefined;
let disposed = false;
let epoch = 0;
let buffer: FrameBuffer<DisplayFrame> | undefined;
let bufferContext = "";
let bufferingTimer: ReturnType<typeof setTimeout> | undefined;
let presentedAt = 0;
let currentDataset = "";
let bootstrapped = false;
const submitted = computed(() =>
  overview.value ? isSessionReadOnly(overview.value.session_status) : false,
);
const readOnly = computed(() => Boolean(props.reviewOnly) || submitted.value);
const active = computed(() =>
  overview.value?.jobs.find((j) => ["QUEUED", "RUNNING"].includes(j.status)),
);
const latestTask = computed(() => active.value ?? overview.value?.jobs[0]);
const dataset = computed(() =>
  overview.value?.datasets.find((d) => d.id === params.value?.dataset_id),
);
const dirty = computed(() => {
  const p = overview.value?.parameters;
  return params.value && p
    ? JSON.stringify([
        params.value.dataset_id,
        params.value.cluster,
        params.value.centerpoint,
      ]) !== JSON.stringify([p.dataset_id, p.cluster, p.centerpoint])
    : false;
});
const frames = computed(() =>
  scope.value === "clip"
    ? allFrames.value
        .filter((f) => f.split === "practice")
        .slice(0, overview.value?.course.practice_frame_limit ?? 12)
    : scope.value === "evaluation"
      ? allFrames.value.filter((f) => f.split === "evaluation")
      : allFrames.value,
);
const frame = computed(() => frames.value[index.value]);
const sourceInterval = computed(() => nominalIntervalMs(frames.value));
const runsFor = (a: Algorithm) =>
  (overview.value?.runs ?? []).filter(
    (r) =>
      r.dataset_id === params.value?.dataset_id &&
      (r.snapshot.algorithm === a || (submitted.value && r.kind === "ASSESS")),
  );
const chosenRun = (a: Algorithm) =>
  runsFor(a).find((r) => r.id === selectedRuns[a]);
const objectList = computed(() => results.value[detailAlgorithm.value].objects);
const selectedObject = computed(() =>
  objectList.value.find((b) => b.id === selectedBox.value),
);
const selectedMetric = (a: Algorithm) => chosenRun(a)?.snapshot.metrics[a];
const visibleCloud = computed(() => displayed.value?.cloud ?? null);
const currentStepHint = computed(
  () =>
    ({
      data: "选择课程数据即可开始。自带 Bag 可自由练习。",
      cluster: "一次运行完成预处理与聚类；调整参数后，与深度模型在同一片段上对比。",
      centerpoint: "观察预训练模型输出，调整阈值并比较误检与漏检。",
      compare: "同步查看两种算法，在至少两个不同帧保存观察。",
      submit: "运行正式验收后答题提交；质量未达标的完整实验也可留档。",
    })[step.value],
);
function clearFrame() {
  displayed.value = null;
  selectedBox.value = null;
}
async function refresh() {
  const sid = props.sessionId,
    refreshSeq = ++refreshEpoch;
  try {
    const [o, s] = await Promise.all([api.overview(sid), sessionsApi.get(sid)]);
    if (disposed || props.sessionId !== sid || refreshSeq !== refreshEpoch)
      return;
    const wasClean = !dirty.value;
    overview.value = o;
    session.value = s;
    if (s.submission_id && !report.value) {
      const r = await sessionsApi.getReport(s.submission_id);
      if (disposed || props.sessionId !== sid || refreshSeq !== refreshEpoch)
        return;
      report.value = r;
    }
    if (
      !params.value ||
      (wasClean && params.value.dataset_id === o.parameters?.dataset_id)
    )
      params.value = o.parameters ? structuredClone(o.parameters) : null;
    for (const a of ["cluster", "centerpoint"] as Algorithm[]) {
      const history = runsFor(a);
      if (!selectedRuns[a] && history.length) {
        const saved =
          a === "cluster"
            ? o.comparison?.cluster_run_id
            : o.comparison?.centerpoint_run_id;
        selectedRuns[a] =
          history.find((r) => r.id === saved)?.id ??
          history.filter((r) => r.kind === "PRACTICE").at(-1)?.id ??
          history.at(-1)!.id;
      }
    }
    if (!bootstrapped) {
      const saved = await sessionsApi.getAnswers(sid);
      if (props.sessionId !== sid || disposed || refreshSeq !== refreshEpoch)
        return;
      saved.forEach((a) => {
        answers[a.question_id] = a.answer_text;
      });
      notes.value = o.comparison?.observations.map((x) => ({ ...x })) ?? [];
      bootstrapped = true;
    }
    if (
      o.parameters &&
      (currentDataset !== o.parameters.dataset_id ||
        (submitted.value &&
          !allFrames.value.some((f) => f.split === "evaluation") &&
          dataset.value?.labelled))
    ) {
      currentDataset = o.parameters.dataset_id;
      const received = await api.frames(sid, currentDataset);
      if (disposed || props.sessionId !== sid || refreshSeq !== refreshEpoch)
        return;
      allFrames.value = received;
      index.value = 0;
      buffer?.dispose();
      buffer = undefined;
      await loadFrame();
    }
    error.value = "";
  } catch (e) {
    if (!disposed && props.sessionId === sid && refreshSeq === refreshEpoch)
      error.value = e instanceof Error ? e.message : "实验加载失败";
  } finally {
    if (props.sessionId === sid && refreshSeq === refreshEpoch)
      loading.value = false;
  }
}
async function periodic() {
  await refresh();
  if (!disposed) poll = setTimeout(periodic, active.value ? 2000 : 5000);
}
async function action(fn: () => Promise<unknown>) {
  if (busy.value) return;
  busy.value = true;
  try {
    await fn();
    await refresh();
  } catch (e) {
    error.value = e instanceof Error ? e.message : "操作失败";
    ElMessage.error(error.value);
  } finally {
    busy.value = false;
  }
}
async function claimPublished() {
  await action(async () => {
    const s = await api.retry(props.sessionId);
    await router.push(`/experiments/exp06/sessions/${s.id}`);
  });
}
async function bindPreset() {
  await action(async () => {
    await api.preset(props.sessionId);
    params.value = null;
    currentDataset = "";
  });
}
async function saveParameters() {
  if (params.value) await api.parameters(props.sessionId, params.value);
}
function resetCamera() {
  camera.value = structuredClone(initialCamera);
}
function defaults() {
  if (!params.value || !overview.value) return;
  for (const [k, s] of Object.entries(
    overview.value.course.parameters[algorithm.value],
  ))
    params.value[algorithm.value][k] = s.default;
}
async function run(kind: "PREVIEW" | "PRACTICE" | "ASSESS") {
  playing.value = false;
  await action(async () => {
    await saveParameters();
    await api.run(
      props.sessionId,
      kind,
      kind === "ASSESS" ? undefined : algorithm.value,
      kind === "PREVIEW" ? displayedFrame.value?.id : undefined,
    );
  });
}
function frameWindow() {
  return Array.from(
    { length: Math.min(5, frames.value.length) },
    (_, offset) => frames.value[(index.value + offset) % frames.value.length]!,
  );
}
async function loadFrame() {
  const seq = ++epoch;
  clearTimeout(playback);
  clearTimeout(bufferingTimer);
  showBuffering.value = false;
  const f = frame.value,
    did = params.value?.dataset_id;
  if (!f || !did) {
    buffer?.dispose();
    buffer = undefined;
    cloudLoading.value = false;
    clearFrame();
    return;
  }
  const sid = props.sessionId,
    requestedLayer = layer.value;
  const context = JSON.stringify([
    sid,
    did,
    selectedRuns.cluster,
    selectedRuns.centerpoint,
    requestedLayer,
    scope.value,
  ]);
  if (!buffer || context !== bufferContext) {
    buffer?.dispose();
    bufferContext = context;
    clearFrame();
    // Snapshot this context once. Prefetch must never read mutable run/layer state.
    const runs = {
      cluster: chosenRun("cluster"),
      centerpoint: chosenRun("centerpoint"),
    };
    buffer = new FrameBuffer(async (target, signal) => {
      const clusterRun = runs.cluster?.snapshot.frame_ids.includes(target.id)
        ? runs.cluster.id
        : undefined;
      const points =
        requestedLayer !== "raw" && !clusterRun
          ? Promise.resolve(null)
          : api.cloud(
              sid,
              did,
              target.id,
              signal,
              requestedLayer,
              requestedLayer === "raw" ? undefined : clusterRun,
            );
      const objects = Promise.all(
        (["cluster", "centerpoint"] as Algorithm[]).map(async (a) => {
          const run = runs[a];
          const rid = run?.snapshot.frame_ids.includes(target.id)
            ? run.id
            : undefined;
          return [
            a,
            await api.objects(sid, did, target.id, rid, a, signal),
          ] as const;
        }),
      );
      const [cloud, detections] = await Promise.all([points, objects]);
      return {
        frame: target,
        cloud,
        layer: requestedLayer,
        results: Object.fromEntries(detections) as Record<
          Algorithm,
          DetectionFrame
        >,
      };
    });
  }
  const started = performance.now();
  const currentBuffer = buffer;
  cloudLoading.value = true;
  bufferingTimer = setTimeout(() => {
    showBuffering.value = true;
  }, 150);
  try {
    const pending = currentBuffer.read(f);
    currentBuffer.prefetch(frameWindow());
    const complete = await pending;
    if (seq !== epoch || disposed) return;
    // One Vue update publishes the point cloud, both box sets and frame identity.
    // The previous complete frame stays on screen until all of these are ready.
    displayed.value = complete;
    selectedBox.value = null;
    frameError.value = "";
    presentedAt = performance.now();
    await nextTick();
    if (seq !== epoch || disposed) return;
    requestAnimationFrame(() => {
      if (seq === epoch && !disposed)
        frameLatency.value = performance.now() - started;
    });
  } catch (e) {
    if (seq === epoch && !disposed) {
      playing.value = false;
      frameError.value = `帧 ${f.id} 加载失败，播放已暂停${displayed.value ? "，当前保留上一帧" : ""}：${e instanceof Error ? e.message : "请重试"}`;
    }
  } finally {
    if (seq === epoch) {
      clearTimeout(bufferingTimer);
      cloudLoading.value = false;
      showBuffering.value = false;
      schedulePlayback();
    }
  }
}
watch(
  () => [
    frame.value?.id,
    selectedRuns.cluster,
    selectedRuns.centerpoint,
    layer.value,
  ],
  () => void loadFrame(),
);
watch(scope, () => {
  index.value = 0;
  if (scope.value === "evaluation" && submitted.value) {
    const assessment = runsFor("cluster")
      .filter((r) => r.kind === "ASSESS")
      .at(-1);
    if (assessment)
      selectedRuns.cluster = selectedRuns.centerpoint = assessment.id;
  }
});
watch(algorithm, (a) => {
  detailAlgorithm.value = a;
  selectedBox.value = null;
  if (a === "centerpoint") layer.value = "raw";
});
watch(
  () => overview.value?.runs.length,
  (n, old) => {
    if (n && old !== undefined && n > old) {
      const newest = overview.value!.runs.at(-1)!;
      if (newest.kind !== "ASSESS" && newest.snapshot.algorithm)
        selectedRuns[newest.snapshot.algorithm] = newest.id;
    }
  },
);
watch([playing, speed], ([play], [wasPlaying]) => {
  if (play && !wasPlaying) presentedAt = performance.now();
  if (playing.value && frameError.value) void loadFrame();
  else schedulePlayback();
});
function schedulePlayback() {
  clearTimeout(playback);
  if (
    !playing.value ||
    disposed ||
    cloudLoading.value ||
    frames.value.length < 2
  )
    return;
  const interval =
    frameIntervalMs(frames.value, index.value, sourceInterval.value) /
    speed.value;
  const elapsed = Math.max(0, performance.now() - presentedAt);
  playback = setTimeout(
    () => {
      if (playing.value && !disposed)
        index.value = (index.value + 1) % frames.value.length;
    },
    Math.max(0, interval - elapsed),
  );
}
function select(a: Algorithm, id: string) {
  detailAlgorithm.value = a;
  selectedBox.value = id;
}
function selectHistory(a: Algorithm) {
  const run = chosenRun(a);
  if (run?.kind === "ASSESS") {
    selectedRuns.cluster = selectedRuns.centerpoint = run.id;
    scope.value = "evaluation";
  } else if (run?.kind === "PRACTICE") {
    scope.value = "clip";
  }
  index.value = 0;
}
async function openObservation(frameId: string) {
  scope.value = "clip";
  const saved = overview.value?.comparison;
  if (saved && readOnly.value) {
    selectedRuns.cluster = saved.cluster_run_id;
    selectedRuns.centerpoint = saved.centerpoint_run_id;
  }
  await nextTick();
  index.value = Math.max(
    0,
    frames.value.findIndex((f) => f.id === frameId),
  );
}
function setStep(code: string) {
  if (code === "preprocess") code = "cluster";
  step.value = code;
  if (code === "cluster" || code === "centerpoint") {
    algorithm.value = code;
    dual.value = false;
  } else if (code === "compare") dual.value = true;
}
function addNote() {
  if (
    !displayedFrame.value ||
    cloudLoading.value ||
    note.value.trim().length < 5
  ) {
    ElMessage.warning("请结合当前帧填写至少 5 个字的观察");
    return;
  }
  const value = {
    frame_id: displayedFrame.value.id,
    tag: tag.value,
    note: note.value.trim(),
  };
  notes.value = notes.value
    .filter((n) => n.frame_id !== value.frame_id)
    .concat(value);
  note.value = "";
}
async function saveComparison() {
  const value: Comparison = {
    cluster_run_id: selectedRuns.cluster,
    centerpoint_run_id: selectedRuns.centerpoint,
    observations: notes.value,
  };
  await action(() => api.compare(props.sessionId, value));
}
async function saveAnswers() {
  await sessionsApi.saveAnswers(
    props.sessionId,
    Object.entries(answers).map(([question_id, answer_text]) => ({
      question_id,
      answer_text,
    })),
  );
  answerDirty.value = false;
}
async function submit() {
  await action(async () => {
    await saveAnswers();
    const submitted = await sessionsApi.submit(props.sessionId);
    report.value = await sessionsApi.getReport(submitted.id);
    ElMessage.success("实验已提交，成绩与报告已冻结");
  });
}
async function importFiles(event: Event) {
  const files = Array.from((event.target as HTMLInputElement).files ?? []);
  if (!files.length) return;
  await action(async () => {
    const d = await api.createDataset(props.sessionId, files[0]!.name, files);
    for (let i = 0; i < files.length; i++) {
      uploadLabel.value = `上传 ${i + 1}/${files.length}：${files[i]!.name}`;
      await api.upload(props.sessionId, d.id, i, files[i]!);
    }
    await api.commit(props.sessionId, d.id);
  });
  uploadLabel.value = "";
  (event.target as HTMLInputElement).value = "";
}
async function useDataset(did: string) {
  if (!overview.value) return;
  const p: PerceptionParameters = {
    dataset_id: did,
    cluster: {},
    centerpoint: {},
  };
  for (const a of ["cluster", "centerpoint"] as Algorithm[])
    for (const [k, s] of Object.entries(overview.value.course.parameters[a]))
      p[a][k] = s.default;
  await action(async () => {
    await api.parameters(props.sessionId, p);
    params.value = null;
    currentDataset = "";
    selectedRuns.cluster = "";
    selectedRuns.centerpoint = "";
  });
}
const percent = (v: number | undefined | null) =>
  v == null ? "—" : `${(100 * v).toFixed(1)}%`;
const runLabel = (r: PerceptionRun) =>
  `${r.kind === "ASSESS" ? "正式验收" : r.kind === "PRACTICE" ? "练习片段" : "单帧预览"} · v${r.revision} · ${new Date(r.created_at).toLocaleTimeString("zh-CN", { hour12: false })}`;
const tags: Record<string, string> = {
  merge: "合并",
  split: "拆分",
  false_positive: "误检",
  false_negative: "漏检",
  same: "结果一致",
};
onMounted(() => void periodic());
onBeforeUnmount(() => {
  disposed = true;
  ++epoch;
  buffer?.dispose();
  clearTimeout(bufferingTimer);
  clearTimeout(poll);
  clearTimeout(playback);
});
watch(
  () => props.sessionId,
  () => {
    ++epoch;
    buffer?.dispose();
    clearTimeout(bufferingTimer);
    overview.value = null;
    session.value = null;
    report.value = null;
    params.value = null;
    currentDataset = "";
    bootstrapped = false;
    playing.value = false;
    scope.value = "clip";
    layer.value = "raw";
    frameLatency.value = 0;
    answerDirty.value = false;
    step.value = "data";
    buffer = undefined;
    frameError.value = "";
    showBuffering.value = false;
    cloudLoading.value = false;
    selectedRuns.cluster = "";
    selectedRuns.centerpoint = "";
    allFrames.value = [];
    notes.value = [];
    Object.keys(answers).forEach((k) => delete answers[k]);
    clearFrame();
    void refresh();
  },
);
</script>
<template>
  <div class="perception-page" :class="{ 'submission-page': step === 'submit' }">
    <ExperimentToolbar title="激光雷达点云感知" :back-to="reviewOnly ? `/teacher/sessions/${sessionId}` : '/student'" :back-label="reviewOnly ? '返回学生详情' : '返回课程'" :columns="navigationSteps.length || 5">
<nav class="perception-steps experiment-navigation" aria-label="实验步骤">
      <button
        v-for="(s, i) in navigationSteps"
        :key="s.code"
        :data-step="s.code"
        :aria-current="step === s.code ? 'step' : undefined"
        :class="{
          current: step === s.code,
          complete:
            session?.steps?.find((x) => x.step_code === s.code)?.status ===
            'COMPLETED',
        }"
        @click="setStep(s.code)"
      >
        <b class="step-number" :aria-label="session?.steps?.find((x) => x.step_code === s.code)?.status === 'COMPLETED' ? '已完成' : `第 ${i + 1} 步`">{{
          session?.steps?.find((x) => x.step_code === s.code)?.status ===
          "COMPLETED"
            ? "✓"
            : i + 1
        }}</b>
        <PerceptionStepIcon :kind="s.code" />
        <span class="step-title">{{ s.name }}</span>
      </button>
    </nav>
<template #actions><div class="heading-score toolbar-score">
        <span>{{
          reviewOnly
            ? "教师只读查看 · 自动分"
            : submitted
              ? "已提交 · 自动分"
              : "当前自动分"
        }}</span
        ><strong
          >{{ overview?.score.total ?? "—" }}<small> / 100</small></strong
        >
      </div></template>
</ExperimentToolbar>
    <el-alert
      v-if="frameError || error"
      :title="frameError || error"
      type="error"
      show-icon
      :closable="false"
      ><el-button
        v-if="frameError"
        size="small"
        :disabled="cloudLoading"
        @click="loadFrame"
      >
        重试当前帧
      </el-button>
    </el-alert>
    
    <div class="step-instruction">
      <span>{{ currentStepHint }}</span
      ><span :class="{ offline: !overview?.capabilities.worker_online }">{{
        overview?.capabilities.worker_online
          ? "● 算法服务在线"
          : "○ 算法服务离线"
      }}</span>
    </div>
    <div v-if="loading && !overview" class="surface-card">
      <el-skeleton :rows="10" animated />
    </div>
    <template v-if="overview">
      <section
        v-if="step !== 'submit'"
        class="workbench"
        :class="{ 'without-controls': !leftPanel, 'without-results': !rightPanel }"
      >
        <aside
          v-show="leftPanel"
          class="workbench-left"
          :class="{
            'algorithm-panel': step === 'cluster' || step === 'centerpoint',
          }"
        >
          <template v-if="step === 'data'"
            ><h2>选择实验数据</h2>
            <div class="course-data">
              <span class="mini-label">正式计分课程</span>
              <h3>T4 城市场景</h3>
              <p>人工 3D 标注 · 两种算法 · 固定验证集</p>
              <el-button
                v-if="
                  overview.capabilities.preset_ready && !overview.course.release
                "
                type="primary"
                :disabled="busy || !!active || readOnly"
                @click="claimPublished"
                >领取已发布课程</el-button
              ><el-button
                v-else
                type="primary"
                :disabled="
                  busy ||
                  !!active ||
                  readOnly ||
                  !overview.capabilities.preset_ready
                "
                @click="bindPreset"
                >{{
                  dataset?.source === "preset"
                    ? "恢复课程默认参数"
                    : "使用课程数据"
                }}</el-button
              >
              <p v-if="!overview.capabilities.preset_ready" class="notice">
                课程数据与实测基准正在准备，正式验收暂不可用。
              </p>
            </div>
            <h3>自由练习</h3>
            <p class="help">
              导入 SQLite3 / MCAP Bag，选择点云流。无标注数据不计算准确率。
            </p>
            <input
              ref="importInput"
              type="file"
              multiple
              accept=".db3,.mcap,.yaml"
              hidden
              @change="importFiles"
            /><el-button
              :disabled="busy || !!active || readOnly"
              @click="importInput?.click()"
              >导入本地 Bag</el-button
            >
            <p v-if="uploadLabel" class="help">{{ uploadLabel }}</p>
            <div
              v-for="d in overview.datasets"
              :key="d.id"
              class="dataset-item"
            >
              <strong>{{ d.name }}</strong
              ><span>{{ d.status }} · {{ d.frame_count }} 帧</span>
              <p v-if="d.error" class="notice">{{ d.error }}</p>
              <template v-if="d.status === 'INSPECTED'"
                ><el-select
                  v-model="streamSelection[d.id]"
                  placeholder="选择点云流"
                  ><el-option
                    v-for="s in d.streams"
                    :key="s.id"
                    :label="s.name"
                    :value="s.id" /></el-select
                ><el-button
                  :disabled="
                    !streamSelection[d.id] || busy || !!active || readOnly
                  "
                  @click="
                    action(() =>
                      api.stream(sessionId, d.id, streamSelection[d.id]!),
                    )
                  "
                  >解析点云</el-button
                ></template
              ><el-button
                v-if="d.status === 'READY' && d.id !== dataset?.id"
                :disabled="busy || !!active || readOnly"
                @click="useDataset(d.id)"
                >使用这组数据</el-button
              >
            </div></template
          >
          <template v-else-if="step === 'cluster' || step === 'centerpoint'"
            ><h2>
              {{ algorithm === "cluster" ? "传统点云感知" : "深度模型感知" }}
            </h2>
            <ol v-if="algorithm === 'cluster'" class="method-flow" aria-label="传统点云感知流程">
              <li>去地面</li><li>体素聚类</li><li>目标框</li>
            </ol>
            <p v-else class="help">CenterPoint Tiny · 预训练模型 → 置信阈值 → NMS → 类别与包围框</p>
            <template v-if="params"
              ><div class="parameter-scroll">
                <section v-for="group in parameterGroups" :key="group.title" class="parameter-group" :aria-label="group.title">
                  <h3>{{ group.title }}</h3>
                  <div v-for="[key, spec] in group.entries" :key="key" class="parameter">
                  <label :for="`p-${key}`"
                    >{{ spec.label }} <small>{{ spec.unit }}</small></label
                  ><el-input-number
                    :id="`p-${key}`"
                    v-model="params[algorithm][key]"
                    :min="spec.min"
                    :max="spec.max"
                    :step="spec.step"
                    :disabled="readOnly || !!active || busy"
                    controls-position="right"
                    :aria-label="spec.label"
                  />
                  <p>{{ spec.help }}</p>
                  </div>
                </section>
                <button
                  class="text-link"
                  :disabled="readOnly || !!active || busy"
                  @click="defaults"
                >
                  恢复默认参数
                </button>
                <p class="help">
                  {{
                    dirty ? "参数有改动，下次运行时保存。" : "已保存当前参数。"
                  }}练习片段固定为前
                  {{ overview.course.practice_frame_limit ?? 12 }} 帧。
                </p>
              </div>
              <div class="run-actions">
                <el-button
                  :disabled="
                    !displayedFrame ||
                    cloudLoading ||
                    !!active ||
                    busy ||
                    readOnly
                  "
                  @click="run('PREVIEW')"
                  >预览当前帧</el-button
                ><el-button
                  type="primary"
                  :disabled="!frame || !!active || busy || readOnly"
                  @click="run('PRACTICE')"
                  >运行练习片段</el-button
                >
              </div></template
            >
            <p v-else class="notice">先在“数据准备”选择一组点云。</p></template
          >
          <template v-else
            ><h2>对比分析</h2>
            <p class="help">
              {{
                submitted
                  ? "可查看练习与独立验收运行。"
                  : "选择两种算法的练习运行。"
              }}左右视图的帧与视角保持同步。
            </p>
            <el-alert
              v-if="dirty"
              title="参数尚未运行，请先运行并选择新结果，再保存对比。"
              type="warning"
              :closable="false"
            /><label
              v-for="a in ['cluster', 'centerpoint'] as Algorithm[]"
              :key="a"
              class="history-select"
              >{{ a === "cluster" ? "传统点云感知" : "深度模型感知"
              }}<el-select
                v-model="selectedRuns[a]"
                placeholder="选择运行"
                @change="selectHistory(a)"
                ><el-option
                  v-for="r in runsFor(a).filter(
                    (r) => r.kind === 'PRACTICE' || submitted,
                  )"
                  :key="r.id"
                  :label="runLabel(r)"
                  :value="r.id" /></el-select
            ></label>
            <h3>记录当前帧观察</h3>
            <el-select v-model="tag" :disabled="readOnly"
              ><el-option
                v-for="(label, key) in tags"
                :key="key"
                :label="label"
                :value="key" /></el-select
            ><el-input
              v-model="note"
              type="textarea"
              :rows="3"
              placeholder="哪些目标发生变化？与哪个参数有关？"
              :maxlength="2000"
              :disabled="readOnly"
              aria-label="当前帧观察"
            /><el-button
              :disabled="readOnly || !displayedFrame || cloudLoading"
              @click="addNote"
              >标记当前帧</el-button
            >
            <div v-for="n in notes" :key="n.frame_id" class="observation">
              <button @click="openObservation(n.frame_id)">
                {{ n.frame_id }} · {{ tags[n.tag] }}
              </button>
              <p>{{ n.note }}</p>
            </div>
            <el-button
              type="primary"
              :disabled="
                notes.length < 2 || busy || !!active || readOnly || dirty
              "
              @click="saveComparison"
              >保存对比分析（{{ notes.length }}/2 帧）</el-button
            ></template
          >
          <TaskProgress v-if="latestTask" :job="latestTask" title="任务进度" :can-cancel="!readOnly" :cancel-disabled="busy || readOnly" @cancel="action(() => api.cancel(sessionId, active!.id))" />
        </aside>
        <div class="workbench-center">
          <div class="viewer-toolbar">
            <div>
              <el-button size="small" :aria-pressed="leftPanel" @click="leftPanel = !leftPanel">{{
                leftPanel ? "收起参数" : "展开参数"
              }}</el-button
              ><el-button size="small" :aria-pressed="rightPanel" @click="rightPanel = !rightPanel">{{ rightPanel ? "收起结果" : "展开结果" }}</el-button
              ><el-button size="small" @click="leftPanel = rightPanel = !(leftPanel || rightPanel)">{{ leftPanel || rightPanel ? "专注视图" : "恢复布局" }}</el-button
              ><el-button size="small" @click="dual = !dual">{{
                dual ? "单视图" : "双算法对比"
              }}</el-button
              ><el-button
                size="small"
                @click="camera = { position: [7.99, 0, 80], target: [8, 0, 0] }"
                >俯视</el-button
              ><el-button size="small" @click="resetCamera">复位</el-button>
            </div>
            <span
              >渲染 {{ fps }} FPS · 数据约
              {{ (1000 / sourceInterval).toFixed(1) }} 帧/s</span
            >
          </div>
          <div
            class="viewer-stage"
            :class="{ dual }"
            :data-frame-id="displayedFrame?.id"
            :data-buffering="cloudLoading"
            :data-frame-latency-ms="frameLatency.toFixed(1)"
          >
            <PointCloudViewport
              v-for="a in dual
                ? (['cluster', 'centerpoint'] as Algorithm[])
                : [algorithm]"
              :key="a"
              :cloud="visibleCloud"
              :boxes="results[a].objects"
              :truth="results[a].truth"
              :selected="detailAlgorithm === a ? selectedBox : null"
              :camera="camera"
              :color-mode="displayed?.layer === 'clusters' ? 'clusters' : color"
              :show-boxes="showBoxes"
              :show-truth="showTruth && results[a].labelled"
              :show-grid="showGrid"
              :title="
                a === 'cluster'
                  ? '传统点云感知 · 几何目标'
                  : '深度模型感知 · CenterPoint'
              "
              :loading="showBuffering || (!visibleCloud && cloudLoading)"
              @camera="(v) => (camera = v)"
              @select="(id) => select(a, id)"
              @performance="(v) => (fps = v)"
            />
          </div>
          <div class="layers">
            <label><input v-model="showBoxes" type="checkbox" /> 检测框</label
            ><label
              ><input
                v-model="showTruth"
                type="checkbox"
                :disabled="!dataset?.labelled"
              />
              标注框</label
            ><label><input v-model="showGrid" type="checkbox" /> 5 m 网格</label
            ><select v-model="color" aria-label="点云着色">
              <option value="height">高度着色</option>
              <option value="intensity">强度着色</option></select
            ><select v-model="layer" aria-label="点云图层">
              <option value="raw">原始点云</option>
              <option value="nonground" :disabled="!selectedRuns.cluster">
                非地面点云
              </option>
              <option value="clusters" :disabled="!selectedRuns.cluster">
                真实聚类分组
              </option>
            </select>
          </div>
          <div class="timeline">
            <div class="timeline-controls">
              <button :disabled="frames.length < 2" @click="playing = !playing">
                {{ playing ? "暂停" : "播放" }}</button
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
              ><select v-model="speed" aria-label="播放速度">
                <option :value="0.5">0.5×</option>
                <option :value="1">1×</option>
                <option :value="2">2×</option></select
              ><span
                >{{ displayedFrame?.id ?? "—" }} · {{ displayedIndex + 1 }}/{{
                  frames.length
                }}</span
              ><select v-model="scope" aria-label="浏览范围">
                <option value="clip">练习片段</option>
                <option v-if="submitted" value="evaluation">
                  独立验收片段
                </option>
                <option value="all">全部可访问帧</option>
              </select>
            </div>
            <input
              v-model.number="index"
              class="scrubber"
              type="range"
              min="0"
              :max="Math.max(0, frames.length - 1)"
              :disabled="!frames.length"
              aria-label="帧时间轴"
              @input="playing = false"
            />
            <div class="frame-caption">
              <span
                >{{ displayedFrame?.scene ?? "暂无场景" }} ·
                {{
                  displayedFrame?.split === "evaluation"
                    ? "已提交验证帧"
                    : "练习帧"
                }}</span
              ><span
                >显示 {{ ((visibleCloud?.length ?? 0) / 4).toLocaleString() }} /
                原始
                {{ displayedFrame?.point_count.toLocaleString() ?? 0 }} 点</span
              >
            </div>
          </div>

        </div>
        <aside v-show="rightPanel" class="workbench-right">
          <div class="results-title">
            <h2>运行结果</h2>
            <el-tag v-if="dirty" size="small" type="warning">参数待运行</el-tag>
          </div>
          <template
            v-for="a in dual
              ? (['cluster', 'centerpoint'] as Algorithm[])
              : [algorithm]"
            :key="a"
            ><div class="metric-block">
              <h3>{{ a === "cluster" ? "传统点云感知" : "深度模型感知" }}</h3>
              <el-select
                v-model="selectedRuns[a]"
                placeholder="尚无运行结果"
                size="small"
                aria-label="运行历史"
                @change="selectHistory(a)"
                ><el-option
                  v-for="r in runsFor(a)"
                  :key="r.id"
                  :label="runLabel(r)"
                  :value="r.id"
              /></el-select>
              <div class="metric-row">
                <span>几何 F1</span
                ><b>{{ percent(selectedMetric(a)?.geometry?.f1) }}</b>
              </div>
              <div class="metric-row">
                <span>查准率 / 召回率</span
                ><b
                  >{{ percent(selectedMetric(a)?.geometry?.precision) }} /
                  {{ percent(selectedMetric(a)?.geometry?.recall) }}</b
                >
              </div>
              <div class="metric-row">
                <span>平均每帧</span
                ><b
                  >{{
                    selectedMetric(a)?.latency_ms.mean.toFixed(1) ?? "—"
                  }}
                  ms</b
                >
              </div>
              <small>{{
                chosenRun(a)
                  ? `${chosenRun(a)!.snapshot.frame_ids.length} 帧 · 参数版本 v${chosenRun(a)!.revision}`
                  : "先预览或运行练习片段"
              }}</small>
              <p
                v-if="
                  chosenRun(a) &&
                  displayedFrame &&
                  !chosenRun(a)!.snapshot.frame_ids.includes(displayedFrame.id)
                "
                class="notice"
              >
                该运行不包含当前帧。
              </p>
            </div></template
          >
          <h3>
            当前帧目标 <span>{{ objectList.length }}</span>
          </h3>
          <div class="object-list">
            <button
              v-for="o in objectList"
              :key="o.id"
              :class="{ selected: o.id === selectedBox }"
              @click="selectedBox = o.id"
            >
              <span
                >#{{ o.id }}
                {{ o.label === "UNKNOWN" ? "未知类别" : o.label }}</span
              ><b>{{ Math.hypot(o.center[0], o.center[1]).toFixed(1) }} m</b>
            </button>
            <p v-if="!objectList.length" class="help">当前帧暂无检测结果</p>
          </div>
          <div v-if="selectedObject" class="object-details">
            <strong>目标 #{{ selectedObject.id }}</strong>
            <p>
              位置
              {{ selectedObject.center.map((v) => v.toFixed(2)).join(", ") }} m
            </p>
            <p>
              尺寸
              {{ selectedObject.size.map((v) => v.toFixed(2)).join(" × ") }} m
            </p>
            <p v-if="selectedObject.label === 'UNKNOWN'">
              簇点数 {{ selectedObject.point_count }} · 无语义类别
            </p>
            <p v-else>置信分数 {{ selectedObject.confidence?.toFixed(3) }}</p>
          </div>
        </aside>
      </section>
      <template v-else-if="step === 'submit'"
        ><section class="assessment-header surface-card">
          <div>
            <h2>
              {{
                submitted
                  ? "本次实验已提交"
                  : overview.acceptance.completed
                    ? "正式验收已完成"
                    : "准备正式验收"
              }}
            </h2>
            <p>
              {{
                overview.acceptance.completed
                  ? overview.acceptance.passed
                    ? "当前结果达到课程通过标准。"
                    : "质量尚未达到全部标准，完整实验可提交留档。"
                  : "两种算法将使用当前参数，在同一组保留帧上运行。此过程不开放挑帧。"
              }}
            </p>
          </div>
          <div class="assessment-actions">
          <el-button
            v-if="!readOnly"
            type="primary"
            :disabled="
              busy || !!active || !dataset?.labelled || !overview.course.release
            "
            @click="run('ASSESS')"
            >运行正式验收</el-button
          ><el-button
            v-else-if="!reviewOnly"
            @click="
              action(async () => {
                const s = await api.retry(sessionId);
                await router.push(`/experiments/exp06/sessions/${s.id}`);
              })
            "
            >开始补做</el-button
          >
<TaskProgress v-if="latestTask" :job="latestTask" title="任务进度" :can-cancel="!readOnly" :cancel-disabled="busy || readOnly" @cancel="action(() => api.cancel(sessionId, active!.id))" />
          </div>
        </section>
        <PerceptionReviewPanel :perception="overview" />
        <section class="surface-card understanding">
          <h2>实验理解与分析</h2>
          <fieldset
            v-for="(q, i) in overview.course.answers"
            :key="q.id"
            :disabled="readOnly || busy"
          >
            <legend>{{ i + 1 }}. {{ q.prompt }}</legend>
            <template v-if="q.kind === 'choice'"
              ><label v-for="o in q.options" :key="o.id"
                ><input
                  v-model="answers[q.id]"
                  type="radio"
                  :name="q.id"
                  :value="o.id"
                  @change="answerDirty = true"
                />{{ o.label }}</label
              ></template
            ><textarea
              v-else
              v-model="answers[q.id]"
              rows="4"
              maxlength="5000"
              :aria-label="q.prompt"
              @input="answerDirty = true"
            />
          </fieldset>
          <div class="submission-actions">
            <span>{{
              answerDirty ? "有未保存答案" : "答案随本次实验保留"
            }}</span
            ><el-button
              :disabled="readOnly || busy"
              @click="action(saveAnswers)"
              >保存答案</el-button
            ><el-button
              type="primary"
              :disabled="
                readOnly ||
                busy ||
                !!active ||
                !overview.acceptance.completed ||
                dirty
              "
              @click="submit"
              >提交实验与报告</el-button
            >
          </div>
        </section>
        <ReportCard
          :report="report"
          :submitted="submitted"
          experiment-code="EXP06"
      /></template>
      <footer class="workbench-footer">
        <span
          >{{ dataset?.name ?? "尚未选择数据" }} ·
          {{
            dataset?.labelled ? "人工标注课程" : "自由练习，不计检测准确率"
          }}</span
        ><span>{{
          overview.jobs[0]?.status === "FAILED"
            ? `最近任务失败：${overview.jobs[0].error}`
            : overview.jobs[0]?.status === "INTERRUPTED"
              ? "任务已中断，可重新运行"
              : overview.jobs[0]?.status === "TIMED_OUT"
                ? "任务超时，可检查日志后重试"
                : "指标由后台原始点云与人工标注计算"
        }}</span>
      </footer>
    </template>
  </div>
</template>
<style scoped>
.workbench-left.algorithm-panel {
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.parameter-scroll {
  overflow-y: auto;
  min-height: 0;
  flex: 1;
  scrollbar-width: thin;
}
.algorithm-panel > .help {
  flex-shrink: 0;
}
.algorithm-panel .run-actions {
  flex-shrink: 0;
  padding-top: 12px;
  border-top: 1px solid #e6ecf2;
  background: #fff;
  margin-top: 12px;
}

.perception-page {
  --panel-border: #dce5ee;
  --controls-width: clamp(248px, 16vw, 300px);
  --results-width: clamp(232px, 15vw, 284px);
  display: flex;
  flex-direction: column;
  height: calc(100dvh - var(--app-header-height) - 12px);
  min-height: 0;
  --ink: #21354a;
  --muted: #728398;
  color: var(--ink);
  font-size: 13px;
}
.text-link {
  background: none;
  border: 0;
  color: #397bc2;
  cursor: pointer;
  padding: 0;
  margin-right: 18px;
  font: inherit;
}
.heading-score {
  display: flex;
  align-items: center;
  text-align: right;
  gap: 16px;
  background: #fff;
  border: 1px solid var(--panel-border);
  border-radius: 8px;
  padding: 8px 16px;
}
.heading-score > span {
  color: #73879b;
  font-size: 12px;
}
.heading-score strong {
  font-size: 28px;
}
.heading-score small {
  font-weight: 400;
  font-size: 14px;
  color: #8ba0b3;
}
.perception-steps {
  flex-shrink: 0;
  display: flex;
  gap: 5px;
  background: white;
  border: 1px solid var(--panel-border);
  border-radius: 9px;
  padding: 4px;
}
.perception-steps button {
  --icon-color: #367cce;
  --icon-soft: #e2eeff;
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  border: 1px solid transparent;
  background: #f5f8fc;
  border-radius: 6px;
  color: #39546d;
  cursor: pointer;
  transition: background-color 150ms, border-color 150ms;
}
.perception-steps button[data-step="cluster"] { --icon-color: #a077d4; --icon-soft: #eee4fb; }
.perception-steps button[data-step="centerpoint"] { --icon-color: #536cd3; --icon-soft: #e3e9ff; }
.perception-steps button[data-step="compare"] { --icon-color: #c58a29; --icon-soft: #fff0d4; }
.perception-steps button[data-step="submit"] { --icon-color: #289b7d; --icon-soft: #dbf2e9; }
.perception-steps .perception-step-icon { color: var(--icon-color); }
.perception-steps .step-title { font-weight: 600; }
.perception-steps .step-number {
  position: absolute;
  left: 8px;
  top: 8px;
  display: inline-grid;
  place-items: center;
  background: #e5edf7;
  color: #5b7692;
  border-radius: 50%;
  height: 20px;
  width: 20px;
  font-weight: 600;
  font-size: 12px;
}
.perception-steps button:hover { background: #edf4fc; border-color: #ccdef2; }
.perception-steps button.current {
  background: #eaf2ff;
  border-color: #80b4fb;
  color: #2868ad;
}
.perception-steps .current .step-number {
  background: #347bcb;
  color: white;
}
.perception-steps .complete .step-number {
  background: #d6f0e5;
  color: #168367;
}
.step-instruction {
  flex-shrink: 0;
  display: flex;
  justify-content: space-between;
  gap: 15px;
  margin: 8px 1px;
  color: #718298;
  font-size: 12px;
}
.step-instruction span:last-child {
  color: #34946e;
  white-space: nowrap;
}
.step-instruction .offline {
  color: #b9794e !important;
}
.workbench {
  display: grid;
  grid-template-columns: var(--controls-width) minmax(0, 1fr) var(--results-width);
  border: 1px solid #cddae6;
  border-radius: 10px;
  overflow: hidden;
  background: white;
  flex: 1;
  min-height: 0;
  height: auto;
}
.workbench.without-controls { grid-template-columns: minmax(0, 1fr) var(--results-width); }
.workbench.without-results { grid-template-columns: var(--controls-width) minmax(0, 1fr); }
.workbench.without-controls.without-results { grid-template-columns: minmax(0, 1fr); }
.submission-page { height: auto; min-height: calc(100dvh - var(--app-header-height) - 12px); }
.perception-page > .el-alert { flex-shrink: 0; margin-bottom: 8px; }
.workbench-left,
.workbench-right {
  min-height: 0;
  min-width: 0;
  overflow-y: auto;
  padding: 18px 15px;
  scrollbar-width: thin;
}
.workbench-left {
  border-right: 1px solid var(--panel-border);
}
.workbench-right {
  border-left: 1px solid var(--panel-border);
}
h2 {
  font-size: 15px;
  margin: 0 0 13px;
}
h3 {
  font-size: 12px;
  margin: 19px 0 9px;
}
h3 span {
  float: right;
  color: #7d90a2;
}
.help,
.notice {
  color: var(--muted);
  font-size: 11px;
  line-height: 1.8;
}
.notice {
  color: #ad7542;
}
.course-data {
  padding: 14px;
  background: #f1f6fd;
  border: 1px solid #dce8f7;
  border-radius: 7px;
}
.course-data h3 {
  font-size: 15px;
  margin: 8px 0;
}
.course-data p {
  font-size: 11px;
  color: #70859a;
  line-height: 1.8;
}
.mini-label {
  font-size: 10px;
  color: #3c75bb;
}
.parameter {
  margin: 18px 0;
}
.method-flow {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
  margin: 0 0 14px;
  padding: 0;
  list-style: none;
  color: #52738f;
  font-size: 13px;
}
.method-flow li { display: flex; align-items: center; gap: 5px; }
.method-flow li + li::before { content: "→"; color: #91a7bc; }
.parameter-group + .parameter-group { border-top: 1px solid #e1e9f2; padding-top: 4px; }
.parameter-group h3 { margin: 12px 0 8px; color: #365775; font-size: 14px; }
.parameter-group .parameter { margin: 12px 0; }
.parameter label {
  display: flex;
  justify-content: space-between;
  margin-bottom: 7px;
  font-size: 12px;
}
.parameter small {
  color: #8a9cad;
}
.parameter :deep(.el-input-number) {
  width: 100%;
}
.parameter p {
  font-size: 10px;
  line-height: 1.7;
  color: #8190a0;
  margin: 5px 0;
}
.run-actions {
  display: grid;
  gap: 8px;
  margin-top: 18px;
}
.run-actions .el-button + .el-button {
  margin-left: 0;
}
.dataset-item {
  border-top: 1px solid #e5ebf0;
  margin-top: 15px;
  padding-top: 13px;
  display: grid;
  gap: 7px;
}
.dataset-item strong {
  font-size: 11px;
  overflow-wrap: anywhere;
}
.dataset-item > span {
  font-size: 10px;
  color: #7e8fa3;
}
.dataset-item .el-button {
  margin-left: 0;
}
.workbench-center {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
  background: #09131f;
}
.viewer-toolbar {
  flex-shrink: 0;
  min-height: 44px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 0 12px;
  background: #102132;
  color: #70899f;
  font-size: 10px;
}
.viewer-toolbar .el-button {
  --el-button-bg-color: #172e42;
  --el-button-border-color: #2d4358;
  --el-button-text-color: #a8bfd3;
  --el-button-hover-bg-color: #244560;
  --el-button-hover-border-color: #385774;
  --el-button-hover-text-color: white;
  font-size: 11px;
  padding: 5px 8px;
}
.viewer-toolbar .el-button + .el-button {
  margin-left: 5px;
}
.viewer-stage {
  display: grid;
  flex: 1;
  min-height: 0;
  grid-template-columns: 1fr;
}
.viewer-stage.dual {
  grid-template-columns: 1fr 1fr;
  gap: 1px;
  background: #334257;
}
.viewer-stage :deep(.cloud-view) {
  min-height: 0;
}
.layers {
  flex-shrink: 0;
  padding: 10px 12px;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
  background: #102132;
  color: #9bb0c3;
  font-size: 10px;
}
.layers label {
  white-space: nowrap;
  display: flex;
  align-items: center;
  gap: 3px;
}
.layers input {
  accent-color: #67cbb1;
}
.layers select,
.timeline select {
  background: #162c3e;
  border: 1px solid #2b4053;
  color: #a5bace;
  border-radius: 4px;
  padding: 4px;
  font-size: 10px;
}
.timeline {
  padding: 12px;
  background: #0d1a29;
}
.timeline-controls {
  display: flex;
  align-items: center;
  gap: 6px;
  color: #8fa7bd;
  font-size: 10px;
}
.timeline-controls button {
  background: #172d40;
  border: 1px solid #30465b;
  color: #aec3d4;
  border-radius: 4px;
  font-size: 10px;
  padding: 5px 7px;
  cursor: pointer;
}
.timeline-controls button:disabled {
  opacity: 0.3;
  cursor: default;
}
.timeline-controls span {
  flex: 1;
  text-align: center;
}
.scrubber {
  width: 100%;
  height: 4px;
  accent-color: #63bbaa;
  margin: 17px 0 12px;
  cursor: pointer;
}
.frame-caption {
  display: flex;
  justify-content: space-between;
  color: #627f98;
  font-size: 10px;
}
.metric-block {
  border-bottom: 1px solid #e6ecf2;
  padding-bottom: 13px;
  margin-bottom: 12px;
}
.metric-block h3 {
  margin: 12px 0 8px;
}
.metric-row {
  display: flex;
  justify-content: space-between;
  gap: 4px;
  font-size: 11px;
  margin: 13px 0;
}
.metric-row span {
  color: #8090a3;
}
.metric-row b {
  font-weight: 500;
  font-variant-numeric: tabular-nums;
}
.metric-block small {
  color: #92a0b0;
  font-size: 10px;
}
.object-list {
  max-height: 170px;
  overflow: auto;
}
.object-list button {
  width: 100%;
  display: flex;
  justify-content: space-between;
  border: 0;
  background: #f5f8fa;
  padding: 9px 7px;
  border-radius: 4px;
  margin-bottom: 4px;
  color: #4f697e;
  font-size: 10px;
  cursor: pointer;
}
.object-list b {
  font-weight: 400;
}
.object-list .selected {
  background: #e6f2fe;
  color: #2e73b8;
}
.object-details {
  border-top: 1px solid #e2e9f0;
  padding-top: 15px;
  margin-top: 14px;
  font-size: 10px;
}
.object-details p {
  color: #8192a4;
  line-height: 1.7;
}
.results-title {
  display: flex;
  justify-content: space-between;
}
.history-select {
  display: grid;
  gap: 8px;
  margin: 18px 0;
  font-size: 12px;
}
.workbench-left :deep(.el-textarea) {
  margin: 10px 0;
}
.observation {
  font-size: 11px;
  padding: 10px 0;
  border-bottom: 1px solid #e2e9f0;
}
.observation button {
  padding: 0;
  background: none;
  border: 0;
  color: #4683b8;
  cursor: pointer;
}
.observation p {
  color: #8490a1;
  line-height: 1.6;
}
.workbench-footer {
  flex-shrink: 0;
  display: flex;
  justify-content: space-between;
  gap: 20px;
  font-size: 10px;
  color: #899baa;
  padding: 5px 1px;
  line-height: 1.7;
}
.assessment-header {
  padding: 22px;
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  flex-wrap: wrap;
  gap: 16px;
  margin-bottom: 18px;
}
.assessment-header p {
  color: #8290a1;
  font-size: 12px;
}
.assessment-actions { width: min(100%, 360px); flex-shrink: 0; display: grid; gap: 8px; }
.understanding {
  padding: 24px;
  margin-top: 18px;
}
.understanding fieldset {
  border: 0;
  border-bottom: 1px solid #e5eaf0;
  padding: 15px 0;
  margin: 0 0 18px;
}
.understanding legend {
  font-size: 13px;
  font-weight: 500;
}
.understanding label {
  display: inline-flex;
  gap: 7px;
  align-items: center;
  font-size: 12px;
  margin-right: 25px;
  padding: 8px 0;
}
.understanding textarea {
  width: 100%;
  border: 1px solid #d9e1e9;
  border-radius: 6px;
  padding: 10px;
  font: inherit;
  resize: vertical;
  box-sizing: border-box;
}
.submission-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 10px;
}
.submission-actions span {
  margin-right: auto;
  color: #8d9bad;
  font-size: 12px;
}
@media (max-width: 1400px) {
  .workbench-left, .workbench-right { padding: 14px; }
  .viewer-toolbar { gap: 8px; flex-wrap: wrap; padding: 6px 10px; }
  .viewer-stage.dual :deep(.view-label small) { display: none; }
}
@media (max-width: 1000px) {
  .perception-page { --controls-width: 220px; --results-width: 210px; }
  .viewer-toolbar { align-items: flex-start; }
  .viewer-toolbar > div { display: flex; flex-wrap: wrap; gap: 4px; }
  .step-instruction { font-size: 11px; }
}
@media (max-width: 800px) {
  .perception-page { height: auto; }
  .heading-score { padding: 8px; gap: 4px; display: grid; }
  .heading-score strong { font-size: 22px; }
  .step-instruction { align-items: flex-start; }
  .workbench, .workbench.without-controls, .workbench.without-results { display: flex; flex-direction: column; flex: none; }
  .workbench-left { max-height: 360px; }
  .workbench-center { height: 600px; flex: none; }
  .workbench-right { max-height: 420px; }
  .workbench-footer { flex-wrap: wrap; gap: 4px; }
  .viewer-stage.dual { grid-template-columns: 1fr; grid-template-rows: 1fr 1fr; }
}
@media (max-height: 600px) and (min-width: 801px) {
  .perception-page { height: auto; }
  .workbench { flex: none; height: 500px; }
}
</style>
