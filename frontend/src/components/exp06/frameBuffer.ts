import type { PointFrame } from "@/types/perception";

interface Pending<T> {
  controller: AbortController;
  promise: Promise<T>;
  background: boolean;
}

// Cache complete frames (cloud AND both sets of boxes), sharing in-flight reads.
// Only two speculative frames may load at once; scrubbing has a reserved lane.
export class FrameBuffer<T> {
  private cache = new Map<string, T>();
  private pending = new Map<string, Pending<T>>();
  private queue: PointFrame[] = [];
  private disposed = false;
  constructor(
    private readonly load: (
      frame: PointFrame,
      signal: AbortSignal,
    ) => Promise<T>,
    private readonly capacity = 16,
  ) {}
  read(frame: PointFrame, background = false): Promise<T> {
    if (this.disposed)
      return Promise.reject(new DOMException("已取消", "AbortError"));
    if (this.cache.has(frame.id)) {
      const value = this.cache.get(frame.id)!;
      this.cache.delete(frame.id);
      this.cache.set(frame.id, value);
      return Promise.resolve(value);
    }
    const existing = this.pending.get(frame.id);
    if (existing) return existing.promise;
    const controller = new AbortController();
    const task: Pending<T> = {
      controller,
      background,
      promise: Promise.resolve()
        .then(() => this.load(frame, controller.signal))
        .then((value) => {
          if (this.disposed || controller.signal.aborted)
            throw new DOMException("已取消", "AbortError");
          this.cache.set(frame.id, value);
          while (this.cache.size > this.capacity)
            this.cache.delete(this.cache.keys().next().value!);
          return value;
        })
        .finally(() => {
          if (this.pending.get(frame.id) === task)
            this.pending.delete(frame.id);
          this.pump();
        }),
    };
    this.pending.set(frame.id, task);
    return task.promise;
  }
  prefetch(window: PointFrame[]) {
    const wanted = new Set(window.map((f) => f.id));
    for (const [id, task] of this.pending) {
      if (!wanted.has(id)) {
        task.controller.abort();
        this.pending.delete(id);
      }
    }
    this.queue = window.slice(1);
    this.pump();
  }
  private pump() {
    if (this.disposed) return;
    while (
      this.queue.length &&
      [...this.pending.values()].filter((t) => t.background).length < 2
    ) {
      const next = this.queue.shift()!;
      if (this.cache.has(next.id) || this.pending.has(next.id)) continue;
      // A speculative failure is retried in the foreground and shown there.
      void this.read(next, true).catch(() => {});
    }
  }
  dispose() {
    this.disposed = true;
    this.queue = [];
    for (const task of this.pending.values()) task.controller.abort();
    this.pending.clear();
    this.cache.clear();
  }
}

function recordedInterval(
  current: PointFrame | undefined,
  next: PointFrame | undefined,
) {
  if (!current || !next || current.scene !== next.scene) return null;
  const delta = (next.timestamp_ns - current.timestamp_ns) / 1e6;
  return Number.isFinite(delta) && delta >= 1 ? delta : null;
}
export function nominalIntervalMs(frames: PointFrame[]) {
  const intervals = frames
    .slice(1)
    .map((f, i) => recordedInterval(frames[i], f))
    .filter((n): n is number => n !== null && n <= 2000);
  return intervals.length
    ? intervals.reduce((a, b) => a + b, 0) / intervals.length
    : 500;
}
export function frameIntervalMs(
  frames: PointFrame[],
  index: number,
  fallback: number,
) {
  // At a scene boundary or loop, use the normal cadence, never a negative delay
  // or the hours between unrelated scenes. Within a scene preserve timestamps.
  return recordedInterval(frames[index], frames[index + 1]) ?? fallback;
}
