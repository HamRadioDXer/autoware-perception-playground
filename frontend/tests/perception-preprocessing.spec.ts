import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import Workbench from "@/components/exp06/PreprocessingWorkbench.vue";
import { perceptionApi as api } from "@/api/perception";
import type {
  PerceptionOverview,
  PreprocessingRun,
  PointFrame,
} from "@/types/perception";

vi.mock("@/api/perception", () => ({
  perceptionApi: {
    cloud: vi.fn(),
    objects: vi.fn(),
    preprocess: vi.fn(),
    cancel: vi.fn(),
  },
}));
vi.mock("@/components/exp06/PointCloudViewport.vue", () => ({
  default: {
    props: ["cloud", "boxes"],
    template:
      '<div class="test-viewport">{{ cloud ? cloud[0] : "empty" }}|{{ boxes.map(b=>b.id).join(",") }}</div>',
  },
}));
const configuration = {
  version: "preprocessing-v1",
  parameters: Object.fromEntries(
    [
      ["voxel_size", 0.3, 0.05, 1, 0.05, "降采样体素边长", "m"],
      ["ground_height", 0.15, 0.05, 0.5, 0.05, "地面高度容差", "m"],
      ["general_max_slope", 8, 1, 20, 1, "全局最大坡度", "°"],
      ["local_max_slope", 6, 1, 15, 1, "局部最大坡度", "°"],
    ].map(([key, def, min, max, step, label, unit]) => [
      key,
      {
        default: Number(def),
        min: Number(min),
        max: Number(max),
        step: Number(step),
        label: String(label),
        unit: String(unit),
        help: "观察保留的几何结构",
      },
    ]),
  ),
};
const parameters = {
  voxel_size: 0.3,
  ground_height: 0.15,
  general_max_slope: 8,
  local_max_slope: 6,
};
const cluster = { voxel_size: 0.3, tolerance: 0.7, min_points: 10 };
const frames: PointFrame[] = [0, 1, 2].map((i) => ({
  id: `f${i}`,
  timestamp_ns: 1000000000 + i * 500000000,
  point_count: 10,
  split: i === 2 ? "evaluation" : "practice",
  scene: "test",
}));
function run(
  mode: PreprocessingRun["snapshot"]["mode"] = "pipeline",
): PreprocessingRun {
  return {
    id: "run-1",
    dataset_id: "d6",
    evidence_id: 1,
    created_at: "2026-09-28T00:00:00Z",
    snapshot: {
      algorithm: "preprocessing",
      mode,
      scope: "clip",
      configuration,
      parameters: { preprocessing: { ...parameters }, cluster: { ...cluster } },
      frame_ids: ["f0", "f1"],
      frame_statistics: Object.fromEntries(
        ["f0", "f1"].map((id) => [
          id,
          {
            raw_points: 10,
            roi_points: 8,
            downsampled_points: 4,
            ground_points: 1,
            nonground_points: 3,
            output_points: 3,
            object_count: 1,
            duration_ms: 10,
            stage_ms: {},
          },
        ]),
      ),
    },
  };
}
function overview(runs: PreprocessingRun[] = []): PerceptionOverview {
  return {
    session_id: 6,
    session_status: "RUNNING",
    revision: 1,
    course: {
      version: "v1",
      dataset_version: "v1",
      model: "test",
      steps: [],
      answers: [],
      parameters: { cluster: {}, centerpoint: {} },
      release: null,
      practice_frame_limit: 12,
    },
    capabilities: {
      worker_online: true,
      preset_ready: true,
      model_available: true,
      message: "",
    },
    datasets: [],
    parameters: { dataset_id: "d6", cluster, centerpoint: {} },
    jobs: [],
    runs: [],
    comparison: null,
    score: { total: 0, max_score: 100, items: [] },
    acceptance: { completed: false, passed: false, reasons: [] },
    preprocessing: { configuration, runs },
  };
}
const wrappers: ReturnType<typeof mount>[] = [];
function setup(data = overview(), readOnly = false) {
  const w = mount(Workbench, {
    props: { sessionId: 6, overview: data, frames, readOnly, visible: true },
    global: {
      stubs: {
        ElButton: { template: "<button><slot/></button>" },
        ElInputNumber: true,
        ElAlert: true,
        ElProgress: true,
      },
    },
  });
  wrappers.push(w);
  return w;
}
const points = (v: number) => new Float32Array([v, 2, 3, 4]);
describe("EXP06 preprocessing practice", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.resetAllMocks();
    vi.mocked(api.cloud).mockImplementation(async (_s, _d, f, _signal, layer) =>
      points(
        (f === "f0" ? 1 : 2) * (layer === "roi" || layer === "raw" ? 10 : 100),
      ),
    );
    vi.mocked(api.objects).mockImplementation(async (_s, _d, f) => ({
      objects: [
        { id: f, center: [1, 2, 3], size: [1, 1, 1], yaw: 0, label: "UNKNOWN" },
      ],
      truth: [],
      labelled: false,
    }));
    vi.mocked(api.preprocess).mockResolvedValue({
      id: "job-1",
      kind: "PREPROCESS",
      status: "QUEUED",
      revision: 1,
      stage: "排队",
      progress: 0,
      error: null,
      created_at: "2026-09-28T00:00:00Z",
    });
  });
  afterEach(() => {
    wrappers.splice(0).forEach((w) => w.unmount());
    vi.useRealTimers();
  });
  it("offers the necessary controls and sends only parameters and practice-frame identity", async () => {
    const w = setup();
    await flushPromises();
    expect(w.findAll('.preprocess-parameter input[type="range"]')).toHaveLength(
      1,
    );
    await w.get('input[aria-label="降采样体素边长滑块"]').setValue("0.4");
    await w
      .findAll("button")
      .find((b) => b.text() === "预处理当前帧")!
      .trigger("click");
    await flushPromises();
    expect(api.preprocess).toHaveBeenCalledWith(
      6,
      "downsample",
      "frame",
      { ...parameters, voxel_size: 0.4 },
      "f0",
    );
    expect(w.emitted("refresh")).toHaveLength(1);
    await w
      .findAll("button")
      .find((b) => b.text() === "地面去除")!
      .trigger("click");
    expect(w.findAll('.preprocess-parameter input[type="range"]')).toHaveLength(
      3,
    );
    await w
      .findAll("button")
      .find((b) => b.text() === "组合处理与聚类")!
      .trigger("click");
    expect(w.findAll('.preprocess-parameter input[type="range"]')).toHaveLength(
      4,
    );
    await w
      .findAll("button")
      .find((b) => b.text().startsWith("运行预处理片段"))!
      .trigger("click");
    expect(api.preprocess).toHaveBeenLastCalledWith(
      6,
      "pipeline",
      "clip",
      { ...parameters, voxel_size: 0.4 },
      undefined,
    );
    expect(w.text()).toContain("片段（2 帧）");
  });
  it("keeps numeric inputs synchronized with sliders, run snapshots and bounds", async () => {
    const w = setup(overview([run()]));
    await flushPromises();
    await w
      .get('input[type="number"][aria-label="降采样体素边长"]')
      .setValue("0.4");
    expect(
      (
        w.get('input[aria-label="降采样体素边长滑块"]')
          .element as HTMLInputElement
      ).value,
    ).toBe("0.4");
    const completed = run();
    completed.id = "run-2";
    completed.snapshot.parameters.preprocessing.voxel_size = 0.5;
    await w.setProps({ overview: overview([completed]) });
    await flushPromises();
    expect(
      (
        w.get('input[type="number"][aria-label="降采样体素边长"]')
          .element as HTMLInputElement
      ).value,
    ).toBe("0.5");
    await w
      .get('input[type="number"][aria-label="降采样体素边长"]')
      .setValue("");
    expect(w.text()).toContain("请在允许范围内填写完整的参数数值");
    const button = w
      .findAll("button")
      .find((b) => b.text() === "预处理当前帧")!;
    expect(button.attributes("disabled")).toBeDefined();
    await button.trigger("click");
    expect(api.preprocess).not.toHaveBeenCalled();
  });
  it("publishes before, after and boxes together without clearing the previous frame", async () => {
    let finish!: (p: Float32Array) => void;
    vi.mocked(api.cloud).mockImplementation(
      async (_s, _d, f, _signal, layer) =>
        f === "f1" && layer === "nonground"
          ? new Promise((r) => {
              finish = r;
            })
          : points(f === "f0" ? 1 : 2),
    );
    const w = setup(overview([run()]));
    await flushPromises();
    expect(w.get(".preprocess-views").attributes("data-frame-id")).toBe("f0");
    expect(w.findAll(".test-viewport").map((v) => v.text())).toEqual([
      "1|",
      "1|f0",
    ]);
    await w.get('input[aria-label="预处理时间轴"]').setValue("1");
    await flushPromises();
    expect(w.findAll(".test-viewport").map((v) => v.text())).toEqual([
      "1|",
      "1|f0",
    ]);
    finish(points(200));
    await flushPromises();
    expect(w.get(".preprocess-views").attributes("data-frame-id")).toBe("f1");
    expect(w.findAll(".test-viewport").map((v) => v.text())).toEqual([
      "2|",
      "200|f1",
    ]);
  });
  it("does not show results for an unprocessed frame or leak results across sessions", async () => {
    const r = run();
    r.snapshot.frame_ids = ["f0"];
    const w = setup(overview([r]));
    await flushPromises();
    await w.get('input[aria-label="预处理时间轴"]').setValue("1");
    await flushPromises();
    expect(w.findAll(".test-viewport").map((v) => v.text())).toEqual([
      "20|",
      "empty|",
    ]);
    expect(w.text()).not.toContain("本帧处理耗时");
    const next = overview();
    next.session_id = 7;
    next.parameters!.dataset_id = "d7";
    await w.setProps({ sessionId: 7, overview: next });
    await flushPromises();
    expect(w.findAll(".test-viewport").map((v) => v.text())).toEqual([
      "10|",
      "empty|",
    ]);
  });
  it("preserves draft parameters during status polls and restores a newly completed run", async () => {
    const data = overview([run()]);
    const w = setup(data);
    await flushPromises();
    await w.get('input[aria-label="降采样体素边长滑块"]').setValue("0.5");
    await w.setProps({ overview: structuredClone(data) });
    await flushPromises();
    expect(
      (
        w.get('input[aria-label="降采样体素边长滑块"]')
          .element as HTMLInputElement
      ).value,
    ).toBe("0.5");
    expect(w.text()).toContain("参数待运行");
    await w.setProps({ visible: false });
    expect(w.findAll(".test-viewport")).toHaveLength(0);
    await w.setProps({ visible: true });
    await flushPromises();
    expect(
      (
        w.get('input[aria-label="降采样体素边长滑块"]')
          .element as HTMLInputElement
      ).value,
    ).toBe("0.5");
    const second = run("downsample");
    second.id = "run-2";
    second.snapshot.parameters.preprocessing.voxel_size = 0.4;
    data.preprocessing!.runs.push(second);
    await w.setProps({ overview: structuredClone(data) });
    await flushPromises();
    expect(
      (
        w.get('input[aria-label="降采样体素边长滑块"]')
          .element as HTMLInputElement
      ).value,
    ).toBe("0.4");
    expect(w.text()).not.toContain("参数待运行");
  });
  it("keeps submitted runs readable while blocking parameter changes and execution", async () => {
    const w = setup(overview([run()]), true);
    await flushPromises();
    expect(w.text()).toContain("本帧处理耗时");
    for (const b of w
      .findAll("button")
      .filter((b) => /^(预处理当前帧|运行预处理片段)/.test(b.text()))) {
      expect(b.attributes("disabled")).toBeDefined();
      await b.trigger("click");
    }
    expect(api.preprocess).not.toHaveBeenCalled();
    expect(
      w.get('input[aria-label="降采样体素边长滑块"]').attributes("disabled"),
    ).toBeDefined();
  });
});
