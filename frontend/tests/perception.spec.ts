import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import Review from "@/components/exp06/PerceptionReviewPanel.vue";
import View from "@/views/Exp06PerceptionView.vue";
import { perceptionApi } from "@/api/perception";
import { sessionsApi } from "@/api/sessions";
import type {
  PerceptionOverview,
  PointFrame,
  DetectionFrame,
  PerceptionRun,
} from "@/types/perception";
vi.mock("@/api/perception", () => ({
  perceptionApi: {
    overview: vi.fn(),
    frames: vi.fn(),
    cloud: vi.fn(),
    objects: vi.fn(),
    parameters: vi.fn(),
    run: vi.fn(),
    preprocess: vi.fn(),
    cancel: vi.fn(),
  },
}));
vi.mock("@/api/sessions", () => ({
  sessionsApi: { get: vi.fn(), getAnswers: vi.fn() },
}));
vi.mock("vue-router", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/components/exp06/PointCloudViewport.vue", () => ({
  default: {
    props: ["boxes", "cloud"],
    template:
      '<div class="test-viewport">{{ boxes.map(b=>b.id).join(",") }}</div>',
  },
}));
const fixture = (sid = 6): PerceptionOverview => ({
  session_id: sid,
  session_status: "RUNNING",
  revision: 1,
  course: {
    version: "test",
    dataset_version: "test",
    model: "centerpoint_tiny",
    steps: [{ code: "data", name: "数据准备" }],
    answers: [],
    parameters: {
      cluster: {
        tolerance: {
          default: 0.7,
          min: 0.2,
          max: 2,
          step: 0.1,
          label: "聚类距离",
          unit: "m",
          help: "distance",
        },
      },
      centerpoint: {},
    },
    release: null,
  },
  capabilities: {
    worker_online: true,
    preset_ready: false,
    model_available: true,
    message: "",
  },
  datasets: [
    {
      id: `d${sid}`,
      name: "真实数据测试接口夹具",
      source: "upload",
      status: "READY",
      error: null,
      frame_count: 2,
      practice_count: 2,
      evaluation_count: 0,
      labelled: false,
      coordinate_frame: "base_link",
      streams: [],
    },
  ],
  parameters: {
    dataset_id: `d${sid}`,
    cluster: { tolerance: 0.7 },
    centerpoint: {},
  },
  comparison: null,
  jobs: [],
  runs: [],
  score: { total: 0, max_score: 100, items: [] },
  acceptance: { completed: false, passed: false, reasons: ["未完成正式验收"] },
});
const frames: PointFrame[] = [
  {
    id: "f0",
    timestamp_ns: 1,
    point_count: 1,
    split: "practice",
    scene: "test",
  },
  {
    id: "f1",
    timestamp_ns: 2,
    point_count: 1,
    split: "practice",
    scene: "test",
  },
];
const objects = (id: string): DetectionFrame => ({
  objects: [
    { id, center: [1, 2, 3], size: [1, 1, 1], yaw: 0, label: "UNKNOWN" },
  ],
  truth: [],
  labelled: false,
});
const wrappers: ReturnType<typeof mount>[] = [];
function setup() {
  const w = mount(View, {
    props: { sessionId: 6 },
    global: {
      stubs: {
        ElButton: { template: "<button><slot/></button>" },
        ElAlert: true,
        ElTag: true,
        ElSelect: true,
        ElOption: true,
        ElSkeleton: true,
        ElInput: true,
        ElInputNumber: true,
      },
    },
  });
  wrappers.push(w);
  return w;
}
describe("EXP06 trust and frame consistency", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.resetAllMocks();
    vi.mocked(perceptionApi.overview).mockImplementation(async (id) =>
      fixture(id),
    );
    vi.mocked(sessionsApi.get).mockImplementation(async (id) => ({
      id,
      experiment_code: "EXP06",
      status: "RUNNING",
      steps: [],
    }));
    vi.mocked(sessionsApi.getAnswers).mockResolvedValue([]);
    vi.mocked(perceptionApi.frames).mockResolvedValue(frames);
    vi.mocked(perceptionApi.cloud).mockResolvedValue(
      new Float32Array([1, 2, 3, 4]),
    );
    vi.mocked(perceptionApi.objects).mockImplementation(async (_s, _d, f) =>
      objects(f),
    );
  });
  afterEach(() => {
    wrappers.splice(0).forEach((w) => w.unmount());
    vi.useRealTimers();
    vi.restoreAllMocks();
  });
  it("keeps missing evidence incomplete and shows no fake quality", () => {
    const w = mount(Review, { props: { perception: fixture() } });
    wrappers.push(w);
    expect(w.text()).toContain("验收未完成");
    expect(w.text()).toContain("未完成正式验收");
    expect(w.text()).not.toContain("100.0%");
  });
  it("reports completed but poor quality separately", () => {
    const data = fixture();
    data.acceptance = {
      completed: true,
      passed: false,
      reasons: ["模型几何 F1 不足"],
    };
    const w = mount(Review, { props: { perception: data } });
    wrappers.push(w);
    expect(w.text()).toContain("已验收 · 质量未通过");
    expect(w.text()).not.toContain("验收未完成");
  });
  it("combines preprocessing and clustering into one scored run while preserving the model comparison", async () => {
    const data = fixture();
    data.course.steps = [
      { code: "data", name: "数据准备" },
      { code: "cluster", name: "传统聚类" },
      { code: "centerpoint", name: "模型感知" },
      { code: "compare", name: "对比分析" },
      { code: "submit", name: "答题提交" },
    ];
    for (const [key, label, value] of [
      ["ground_height", "地面高度容差", 0.15],
      ["voxel_size", "体素边长", 0.3],
      ["min_points", "最少点数", 10],
    ] as const) {
      data.course.parameters.cluster[key] = {
        default: value, min: 0, max: 100, step: 0.05, label, unit: "", help: "参数说明",
      };
      data.parameters!.cluster[key] = value;
    }
    data.preprocessing = {
      configuration: { version: "test", parameters: {} },
      runs: [],
    };
    vi.mocked(perceptionApi.overview).mockResolvedValue(data);
    vi.mocked(sessionsApi.get).mockResolvedValue({
      id: 6, experiment_code: "EXP06", status: "RUNNING",
      steps: [{ step_code: "cluster", status: "COMPLETED" }],
    });
    const w = setup();
    await flushPromises();
    expect(w.findAll("nav button").map((b) => b.get(".step-title").text())).toEqual([
      "数据准备", "传统点云感知", "深度模型感知", "对比分析", "答题提交",
    ]);
    expect(w.get('nav button[data-step="cluster"]').classes()).toContain("complete");
    await w.get('nav button[data-step="cluster"]').trigger("click");
    await flushPromises();
    expect(w.find('[aria-label="点云预处理工作台"]').exists()).toBe(false);
    expect(w.get('[aria-label="预处理参数"]').text()).toContain("地面高度容差");
    expect(w.get('[aria-label="预处理参数"]').text()).toContain("体素边长");
    expect(w.get('[aria-label="聚类参数"]').text()).toContain("聚类距离");
    const vm = w.vm as unknown as { params: { cluster: Record<string, number> } };
    Object.assign(vm.params.cluster, { ground_height: 0.2, voxel_size: 0.4, tolerance: 1.1 });
    await w.findAll("button").find((b) => b.text() === "运行练习片段")!.trigger("click");
    await flushPromises();
    expect(perceptionApi.parameters).toHaveBeenCalledWith(6, expect.objectContaining({
      cluster: { ground_height: 0.2, voxel_size: 0.4, tolerance: 1.1, min_points: 10 },
    }));
    expect(perceptionApi.run).toHaveBeenCalledExactlyOnceWith(6, "PRACTICE", "cluster", undefined);
    expect(perceptionApi.preprocess).not.toHaveBeenCalled();
    await w.get('nav button[data-step="centerpoint"]').trigger("click");
    await flushPromises();
    expect(w.get(".workbench-left h2").text()).toBe("深度模型感知");
    await w.get('nav button[data-step="compare"]').trigger("click");
    await flushPromises();
    expect(w.findAll(".test-viewport")).toHaveLength(2);
    expect(w.get(".workbench-left").text()).toContain("传统点云感知");
    expect(w.get(".workbench-left").text()).toContain("深度模型感知");
    expect(w.text()).not.toContain("准备正式验收");
    expect(w.text()).not.toContain("提交实验与报告");
  });
  it("keeps task progress with run actions and cancels the active job after switching steps", async () => {
    const data = fixture();
    data.jobs = [{ id: "active-practice", kind: "PRACTICE", status: "RUNNING", revision: 1,
      stage: "处理第 4 帧", progress: 35, error: null, created_at: "2026-10-30T00:00:00Z" }];
    vi.mocked(perceptionApi.overview).mockResolvedValue(data);
    const w = setup();
    await flushPromises();
    const vm = w.vm as unknown as { setStep: (step: string) => void };
    vm.setStep("cluster");
    await flushPromises();
    expect(w.find(".workbench-center .task-progress-card").exists()).toBe(false);
    expect(w.findAll(".task-progress-card")).toHaveLength(1);
    expect(w.get(".workbench-left .task-progress-card progress").attributes("value")).toBe("35");
    const actions = w.get(".run-actions").element;
    expect(actions.compareDocumentPosition(w.get(".task-progress-card").element) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    vm.setStep("submit");
    await flushPromises();
    expect(w.findAll(".task-progress-card")).toHaveLength(1);
    const progress = w.get(".assessment-actions .task-progress-card");
    expect(progress.text()).toContain("处理第 4 帧");
    await progress.get("button").trigger("click");
    await flushPromises();
    expect(perceptionApi.cancel).toHaveBeenCalledExactlyOnceWith(6, "active-practice");
    await w.setProps({ reviewOnly: true });
    expect(w.find(".task-progress-card button").exists()).toBe(false);
  });
  it("keeps a failed job visible beside run actions without pretending it is still running", async () => {
    const data = fixture();
    data.course.steps = [{ code: "data", name: "数据准备" }, { code: "cluster", name: "传统聚类" }, { code: "submit", name: "答题提交" }];
    data.jobs = [{ id: "failed-practice", kind: "PRACTICE", status: "FAILED", revision: 1,
      stage: "初始化算法", progress: 0, error: "ALGORITHM_CHANGED: 本机算法与冻结课程基准不一致", created_at: "2026-10-30T00:00:00Z" }];
    vi.mocked(perceptionApi.overview).mockResolvedValue(data);
    const w = setup();
    await flushPromises();
    await w.get('nav button[data-step="cluster"]').trigger("click");
    const card = w.get(".workbench-left .task-progress-card");
    expect(card.text()).toContain("运行失败");
    expect(card.get('[role="alert"]').text()).toContain("ALGORITHM_CHANGED");
    expect(card.find("progress").exists()).toBe(false);
    expect(card.find("button").exists()).toBe(false);
    expect(card.text()).not.toContain("后台持续运行");
    expect(w.find(".workbench-center .task-progress-card").exists()).toBe(false);
    await w.get('nav button[data-step="submit"]').trigger("click");
    expect(w.get(".assessment-actions .task-progress-card").text()).toContain("运行失败");
  });
  it("discards late frame results after scrubbing", async () => {
    const pending: ((x: DetectionFrame) => void)[] = [];
    vi.mocked(perceptionApi.objects).mockImplementation(async (_s, _d, f) =>
      f === "f0" ? new Promise((r) => pending.push(r)) : objects("current-f1"),
    );
    const w = setup();
    await flushPromises();
    await w.get('input[aria-label="帧时间轴"]').setValue("1");
    await flushPromises();
    expect(w.text()).toContain("current-f1");
    pending.forEach((r) => r(objects("stale-f0")));
    await flushPromises();
    expect(w.text()).toContain("current-f1");
    expect(w.text()).not.toContain("stale-f0");
  });
  it("holds the complete displayed frame until both algorithms and points arrive together", async () => {
    const pending: ((x: DetectionFrame) => void)[] = [];
    const first = new Float32Array([1, 2, 3, 4]);
    const next = new Float32Array([5, 6, 7, 8]);
    vi.mocked(perceptionApi.cloud).mockImplementation(async (_s, _d, f) =>
      f === "f0" ? first : next,
    );
    vi.mocked(perceptionApi.objects).mockImplementation(async (_s, _d, f) =>
      f === "f1" ? new Promise((r) => pending.push(r)) : objects(f),
    );
    const w = setup();
    await flushPromises();
    const vm = w.vm as unknown as { visibleCloud: Float32Array };
    expect(vm.visibleCloud).toBe(first);
    await w.get('input[aria-label="帧时间轴"]').setValue("1");
    await flushPromises();
    expect(w.get(".viewer-stage").attributes("data-frame-id")).toBe("f0");
    expect(w.get(".test-viewport").text()).toBe("f0");
    expect(vm.visibleCloud).toBe(first);
    // One algorithm finishing must not publish a partial frame either.
    pending[0]!(objects("new-cluster"));
    await flushPromises();
    expect(w.get(".viewer-stage").attributes("data-frame-id")).toBe("f0");
    pending[1]!(objects("new-model"));
    await flushPromises();
    expect(w.get(".viewer-stage").attributes("data-frame-id")).toBe("f1");
    expect(w.get(".test-viewport").text()).toBe("new-cluster");
    expect(vm.visibleCloud).toBe(next);
    expect(
      vi.mocked(perceptionApi.cloud).mock.calls.filter((c) => c[2] === "f1"),
    ).toHaveLength(1);
  });
  it("keeps non-ground points and boxes synchronized while their layer is loading", async () => {
    const data = fixture();
    data.runs = [
      {
        id: "cluster-run",
        dataset_id: "d6",
        kind: "PRACTICE",
        revision: 1,
        evidence_id: 1,
        created_at: "2026-09-28T00:00:00Z",
        snapshot: {
          algorithm: "cluster",
          frame_ids: ["f0", "f1"],
          metrics: {},
          parameters: { cluster: {}, centerpoint: {} },
          runtime: {},
        },
      },
    ];
    vi.mocked(perceptionApi.overview).mockResolvedValue(data);
    let finish!: (p: Float32Array) => void;
    const first = new Float32Array([0, 0, 1, 20]),
      next = new Float32Array([10, 0, 2, 30]);
    vi.mocked(perceptionApi.cloud).mockImplementation(
      async (_s, _d, f, _signal, layer) =>
        layer === "nonground" && f === "f1"
          ? new Promise((r) => {
              finish = r;
            })
          : first,
    );
    const w = setup();
    await flushPromises();
    await w.get('select[aria-label="点云图层"]').setValue("nonground");
    await flushPromises();
    await w.get('input[aria-label="帧时间轴"]').setValue("1");
    await flushPromises();
    const vm = w.vm as unknown as { visibleCloud: Float32Array };
    expect(vm.visibleCloud).toBe(first);
    expect(w.get(".test-viewport").text()).toBe("f0");
    finish(next);
    await flushPromises();
    expect(vm.visibleCloud).toBe(next);
    expect(w.get(".test-viewport").text()).toBe("f1");
    expect(w.get(".viewer-stage").attributes("data-frame-id")).toBe("f1");
  });
  it("plays at recorded cadence, changes speed and pauses when the user scrubs", async () => {
    vi.mocked(perceptionApi.frames).mockResolvedValue([
      { ...frames[0]!, timestamp_ns: 0 },
      { ...frames[1]!, timestamp_ns: 100_000_000 },
    ]);
    const w = setup();
    await flushPromises();
    await w
      .findAll("button")
      .find((b) => b.text() === "播放")!
      .trigger("click");
    await vi.advanceTimersByTimeAsync(99);
    expect(w.get(".viewer-stage").attributes("data-frame-id")).toBe("f0");
    await vi.advanceTimersByTimeAsync(1);
    expect(w.get(".viewer-stage").attributes("data-frame-id")).toBe("f1");
    await w.get('select[aria-label="播放速度"]').setValue("2");
    await vi.advanceTimersByTimeAsync(50);
    expect(w.get(".viewer-stage").attributes("data-frame-id")).toBe("f0");
    expect(perceptionApi.cloud).toHaveBeenCalledTimes(2);
    expect(perceptionApi.objects).toHaveBeenCalledTimes(4);
    await w.get('input[aria-label="帧时间轴"]').setValue("1");
    await vi.advanceTimersByTimeAsync(500);
    expect(w.get(".viewer-stage").attributes("data-frame-id")).toBe("f1");
    expect(w.findAll("button").some((b) => b.text() === "播放")).toBe(true);
  });
  it("stops on a failed frame, retains the previous complete image and can retry", async () => {
    let fail = true;
    vi.mocked(perceptionApi.objects).mockImplementation(async (_s, _d, f) => {
      if (f === "f1" && fail) throw new Error("连接中断");
      return objects(f);
    });
    const w = setup();
    await flushPromises();
    await w
      .findAll("button")
      .find((b) => b.text() === "播放")!
      .trigger("click");
    await vi.advanceTimersByTimeAsync(500);
    await flushPromises();
    expect(w.get(".viewer-stage").attributes("data-frame-id")).toBe("f0");
    expect(w.get(".test-viewport").text()).toBe("f0");
    const vm = w.vm as unknown as { frameError: string; playing: boolean };
    expect(vm.frameError).toContain("播放已暂停，当前保留上一帧");
    expect(vm.playing).toBe(false);
    fail = false;
    await w
      .findAll("button")
      .find((b) => b.text() === "播放")!
      .trigger("click");
    await flushPromises();
    expect(w.get(".viewer-stage").attributes("data-frame-id")).toBe("f1");
    expect(vm.frameError).toBe("");
    expect(vm.playing).toBe(true);
  });
  it("does not overwrite pending parameter edits on status polling", async () => {
    const w = setup();
    await flushPromises();
    const vm = w.vm as unknown as {
      params: { cluster: { tolerance: number } };
    };
    vm.params.cluster.tolerance = 1.1;
    await vi.advanceTimersByTimeAsync(5000);
    expect(vm.params.cluster.tolerance).toBe(1.1);
  });
  it("changes session without accepting previous cloud/box responses", async () => {
    const pending: ((x: DetectionFrame) => void)[] = [];
    vi.mocked(perceptionApi.objects).mockImplementation(async (s) =>
      s === 6 ? new Promise((r) => pending.push(r)) : objects("session7"),
    );
    const w = setup();
    await flushPromises();
    await w.setProps({ sessionId: 7 });
    await flushPromises();
    pending.forEach((r) => r(objects("session6")));
    await flushPromises();
    expect(w.text()).toContain("session7");
    expect(w.text()).not.toContain("session6");
  });
  it("keeps the teacher workbench read-only before student submission", async () => {
    const w = setup();
    await flushPromises();
    await w.setProps({ reviewOnly: true });
    expect(w.text()).toContain("教师只读查看");
    const vm = w.vm as unknown as { setStep: (step: string) => void };
    vm.setStep("cluster");
    await flushPromises();
    const run = w.findAll("button").find((b) => b.text() === "运行练习片段")!;
    expect(run.attributes("disabled")).toBeDefined();
    vm.setStep("submit");
    await flushPromises();
    expect(w.text()).not.toContain("开始补做");
  });
  it("opens the saved practice comparison and switches both views to held-out assessment frames", async () => {
    const data = fixture();
    data.session_status = "REPORT_READY";
    const run = (
      id: string,
      algorithm: "cluster" | "centerpoint" | null,
      kind: string,
    ): PerceptionRun => ({
      id,
      dataset_id: "d6",
      kind,
      revision: 1,
      evidence_id: 1,
      created_at: "2026-09-26T00:00:00Z",
      snapshot: {
        algorithm,
        parameters: { cluster: {}, centerpoint: {} },
        frame_ids: kind === "ASSESS" ? ["heldout"] : ["f0", "f1"],
        metrics: {},
        runtime: {},
      },
    });
    data.runs = [
      run("cluster-practice", "cluster", "PRACTICE"),
      run("model-practice", "centerpoint", "PRACTICE"),
      run("assessment", null, "ASSESS"),
    ];
    data.comparison = {
      cluster_run_id: "cluster-practice",
      centerpoint_run_id: "model-practice",
      observations: [
        { frame_id: "f1", tag: "false_negative", note: "这一帧存在漏检" },
      ],
    };
    vi.mocked(perceptionApi.overview).mockResolvedValue(data);
    vi.mocked(perceptionApi.frames).mockResolvedValue([
      ...frames,
      { ...frames[0]!, id: "heldout", split: "evaluation" },
    ]);
    const w = setup();
    await flushPromises();
    const vm = w.vm as unknown as {
      selectedRuns: Record<string, string>;
      frame: PointFrame;
    };
    expect(vm.selectedRuns).toEqual({
      cluster: "cluster-practice",
      centerpoint: "model-practice",
    });
    await w.get('select[aria-label="浏览范围"]').setValue("evaluation");
    await flushPromises();
    expect(vm.frame.id).toBe("heldout");
    expect(vm.selectedRuns).toEqual({
      cluster: "assessment",
      centerpoint: "assessment",
    });
    const access = w.vm as unknown as { setStep: (step: string) => void };
    access.setStep("compare");
    await flushPromises();
    await w
      .findAll("button")
      .find((b) => b.text() === "f1 · 漏检")!
      .trigger("click");
    await flushPromises();
    expect(vm.frame.id).toBe("f1");
    expect(vm.selectedRuns).toEqual({
      cluster: "cluster-practice",
      centerpoint: "model-practice",
    });
  });
});
