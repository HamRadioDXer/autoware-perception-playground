import { describe, expect, it, vi } from "vitest";
import * as THREE from "three";
import { BoxLayer, CloudLayer } from "@/components/exp06/pointCloudLayers";
import {
  FrameBuffer,
  frameIntervalMs,
  nominalIntervalMs,
} from "@/components/exp06/frameBuffer";
import type { PointBox, PointFrame } from "@/types/perception";

const box = (id = "a", x = 2): PointBox => ({
  id,
  center: [x, 0, 0],
  size: [2, 4, 2],
  yaw: Math.PI / 2,
  label: "CAR",
});
const frame = (id: string, timestamp = 0, scene = "a"): PointFrame => ({
  id,
  timestamp_ns: timestamp * 1e6,
  scene,
  split: "practice",
  point_count: 1,
});
const deferred = <T>() => {
  let resolve!: (value: T) => void, reject!: (reason: Error) => void;
  const promise = new Promise<T>((r, j) => {
    resolve = r;
    reject = j;
  });
  return { promise, resolve, reject };
};

describe("EXP06 persistent rendering", () => {
  it("keeps GPU geometry, materials and buffers across frames and clears the draw range on shorter clouds", () => {
    const layer = new CloudLayer();
    const g = layer.object.geometry,
      m = layer.object.material;
    const positions = g.getAttribute("position");
    layer.update(new Float32Array([1, 2, 3, 80, 4, 5, 6, 90]), "height");
    layer.update(new Float32Array([7, 8, 9, 100]), "intensity");
    expect(layer.object.geometry).toBe(g);
    expect(layer.object.material).toBe(m);
    expect(g.getAttribute("position")).toBe(positions);
    expect(Array.from(positions.array.slice(0, 3))).toEqual([7, 8, 9]);
    expect(g.drawRange.count).toBe(1);
    layer.update(null, "height");
    expect(layer.object.visible).toBe(false);
    expect(g.drawRange.count).toBe(0);
    layer.dispose();
  });
  it("batches exact rotated box edges, reuses geometry and never draws removed boxes", () => {
    const layer = new BoxLayer();
    const geometry = layer.lines.geometry;
    const boxes = Array.from({ length: 100 }, (_, i) => box(String(i), i * 10));
    layer.update(boxes, null, true);
    expect(layer.lines.geometry).toBe(geometry);
    expect(geometry.drawRange.count).toBe(2400);
    expect(layer.object.children).toHaveLength(2);
    layer.update([box()], "a", true);
    expect(layer.lines.geometry).toBe(geometry);
    expect(geometry.drawRange.count).toBe(24);
    const pos = geometry.getAttribute("position");
    // First corner (-1, -2, -1), rotated +90 degrees, translated +2 in x.
    expect([pos.getX(0), pos.getY(0), pos.getZ(0)]).toEqual([4, -1, -1]);
    expect(layer.highlight.visible).toBe(true);
    expect(layer.highlight.position.toArray()).toEqual([2, 0, 0]);
    layer.update([], null, true);
    expect(layer.highlight.visible).toBe(false);
    expect(geometry.drawRange.count).toBe(0);
    layer.dispose();
  });
  it("picks the nearest oriented volume and does not pick hidden or previous-frame boxes", () => {
    const layer = new BoxLayer();
    const ray = new THREE.Ray(
      new THREE.Vector3(-10, 0, 0),
      new THREE.Vector3(1, 0, 0),
    );
    layer.update([box("far", 10), box("near", 2)], null, true);
    expect(layer.pick(ray)).toBe("near");
    const miss = new THREE.Ray(
      new THREE.Vector3(-10, 1.5, 0),
      new THREE.Vector3(1, 0, 0),
    );
    expect(layer.pick(miss)).toBeUndefined();
    layer.update([box("current", 20)], null, true);
    expect(layer.pick(ray)).toBe("current");
    layer.update([box()], null, false);
    expect(layer.pick(ray)).toBeUndefined();
    layer.dispose();
  });
  it("releases old geometry once on growth and reuses the grown allocation", () => {
    const layer = new BoxLayer();
    const old = layer.lines.geometry,
      disposed = vi.fn();
    old.addEventListener("dispose", disposed);
    const boxes = Array.from({ length: 300 }, (_, i) => box(String(i)));
    layer.update(boxes, null, true);
    const grown = layer.lines.geometry;
    expect(grown).not.toBe(old);
    expect(disposed).toHaveBeenCalledTimes(1);
    layer.update(boxes.slice(0, 260), null, true);
    expect(layer.lines.geometry).toBe(grown);
    layer.dispose();
  });
});

describe("EXP06 complete-frame buffering", () => {
  it("shares foreground/prefetch requests and bounds speculative concurrency", async () => {
    const fs = Array.from({ length: 6 }, (_, i) => frame(String(i)));
    const pending = fs.map(() => deferred<string>());
    const load = vi.fn((f: PointFrame) => pending[Number(f.id)]!.promise);
    const buffer = new FrameBuffer(load);
    const foreground = buffer.read(fs[0]!);
    buffer.prefetch(fs);
    await Promise.resolve();
    expect(load).toHaveBeenCalledTimes(3); // current + two future complete frames
    const shared = buffer.read(fs[1]!);
    expect(load).toHaveBeenCalledTimes(3);
    pending[1]!.resolve("complete-1");
    expect(await shared).toBe("complete-1");
    expect(await buffer.read(fs[1]!)).toBe("complete-1");
    pending[0]!.resolve("complete-0");
    expect(await foreground).toBe("complete-0");
    buffer.dispose();
    pending.forEach((p, i) => p.resolve(String(i)));
  });
  it("aborts obsolete scrubs and rejects late data even if a loader ignores abort", async () => {
    const pending = deferred<string>();
    let signal: AbortSignal | undefined;
    const buffer = new FrameBuffer(async (_f, s) => {
      signal = s;
      return pending.promise;
    });
    const old = buffer.read(frame("old"));
    const rejected = expect(old).rejects.toMatchObject({ name: "AbortError" });
    await Promise.resolve();
    buffer.prefetch([frame("new")]);
    expect(signal?.aborted).toBe(true);
    pending.resolve("wrong-frame");
    await rejected;
    buffer.dispose();
  });
  it("evicts old complete frames, retries failed reads and disposes in-flight work", async () => {
    const load = vi.fn(async (f: PointFrame) => f.id);
    const buffer = new FrameBuffer(load, 2);
    for (const id of ["a", "b", "c", "b"]) await buffer.read(frame(id));
    expect(load).toHaveBeenCalledTimes(3);
    await buffer.read(frame("a"));
    expect(load).toHaveBeenCalledTimes(4);
    load.mockRejectedValueOnce(new Error("network"));
    await expect(buffer.read(frame("retry"))).rejects.toThrow("network");
    expect(await buffer.read(frame("retry"))).toBe("retry");
    buffer.dispose();
    await expect(buffer.read(frame("b"))).rejects.toMatchObject({
      name: "AbortError",
    });
  });
  it("uses source timestamps, preserves pauses within a scene, and handles loop/scene boundaries", () => {
    const fs = [
      frame("a", 0),
      frame("b", 100),
      frame("c", 220),
      frame("d", 5220),
      frame("e", 99999, "new"),
    ];
    expect(nominalIntervalMs(fs)).toBe(110);
    expect(frameIntervalMs(fs, 0, 110)).toBe(100);
    expect(frameIntervalMs(fs, 1, 110)).toBe(120);
    expect(frameIntervalMs(fs, 2, 110)).toBe(5000);
    expect(frameIntervalMs(fs, 3, 110)).toBe(110);
    expect(frameIntervalMs(fs, 4, 110)).toBe(110);
    expect(nominalIntervalMs([frame("x"), frame("y")])).toBe(500);
  });
});
