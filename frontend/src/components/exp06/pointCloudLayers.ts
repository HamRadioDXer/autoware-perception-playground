import * as THREE from "three";
import type { PointBox } from "@/types/perception";

// Grow only when necessary. Normal playback updates existing GPU buffers.
function geometry(capacity: number) {
  const g = new THREE.BufferGeometry();
  for (const name of ["position", "color"])
    g.setAttribute(
      name,
      new THREE.BufferAttribute(new Float32Array(capacity * 3), 3).setUsage(
        THREE.DynamicDrawUsage,
      ),
    );
  g.setDrawRange(0, 0);
  return g;
}
function upload(g: THREE.BufferGeometry, count: number) {
  g.setDrawRange(0, count);
  if (!count) return;
  for (const name of ["position", "color"]) {
    const a = g.getAttribute(name) as THREE.BufferAttribute;
    a.clearUpdateRanges();
    a.addUpdateRange(0, count * 3);
    a.needsUpdate = true;
  }
}
function reserve(object: THREE.Points | THREE.LineSegments, count: number) {
  if (object.geometry.getAttribute("position").count >= count) return;
  const old = object.geometry;
  object.geometry = geometry(2 ** Math.ceil(Math.log2(count)));
  old.dispose();
}

export class CloudLayer {
  readonly object = new THREE.Points(
    geometry(131072),
    new THREE.PointsMaterial({
      size: 0.075,
      vertexColors: true,
      sizeAttenuation: true,
    }),
  );
  private color = new THREE.Color();
  constructor() {
    // There is only one cloud draw call; avoid rescanning its bounds each frame.
    this.object.frustumCulled = false;
    this.object.visible = false;
  }
  update(raw: Float32Array | null, mode: string) {
    const n = Math.floor((raw?.length ?? 0) / 4);
    this.object.visible = n > 0;
    reserve(this.object, n);
    const g = this.object.geometry;
    const xyz = g.getAttribute("position").array as Float32Array;
    const colors = g.getAttribute("color").array as Float32Array;
    const color = this.color;
    for (let i = 0; i < n; i++) {
      const z = raw![i * 4 + 2]!;
      xyz[i * 3] = raw![i * 4]!;
      xyz[i * 3 + 1] = raw![i * 4 + 1]!;
      xyz[i * 3 + 2] = z;
      if (mode === "intensity") {
        const v = Math.max(0.18, Math.min(1, raw![i * 4 + 3]! / 120));
        color.setRGB(v, v, v);
      } else if (mode === "removed") {
        color.setRGB(1, 0.22, 0.16);
      } else if (mode === "clusters") {
        color.setHSL((raw![i * 4 + 3]! * 0.61803398875) % 1, 0.75, 0.62);
      } else {
        color.setHSL(
          0.55 - Math.max(0, Math.min(1, (z + 0.5) / 5)) * 0.42,
          0.65,
          0.48,
        );
      }
      colors[i * 3] = color.r;
      colors[i * 3 + 1] = color.g;
      colors[i * 3 + 2] = color.b;
    }
    upload(g, n);
  }
  dispose() {
    this.object.geometry.dispose();
    this.object.material.dispose();
  }
}

const palette: Record<string, number> = {
  UNKNOWN: 0xfbbf64,
  CAR: 0x68e0ba,
  TRUCK: 0xffbe6b,
  BUS: 0xd397ff,
  BICYCLE: 0x6ebdff,
  PEDESTRIAN: 0xff799d,
};
const corners = [
  [-0.5, -0.5, -0.5],
  [0.5, -0.5, -0.5],
  [0.5, 0.5, -0.5],
  [-0.5, 0.5, -0.5],
  [-0.5, -0.5, 0.5],
  [0.5, -0.5, 0.5],
  [0.5, 0.5, 0.5],
  [-0.5, 0.5, 0.5],
];
const edges = [
  0, 1, 1, 2, 2, 3, 3, 0, 4, 5, 5, 6, 6, 7, 7, 4, 0, 4, 1, 5, 2, 6, 3, 7,
];

// All boxes in a layer share one draw call. Picking tests their exact oriented
// volumes on click, so invisible picking meshes need not be rendered every RAF.
export class BoxLayer {
  readonly object = new THREE.Group();
  readonly lines: THREE.LineSegments<
    THREE.BufferGeometry,
    THREE.LineBasicMaterial
  >;
  readonly highlight = new THREE.Mesh(
    new THREE.BoxGeometry(1, 1, 1),
    new THREE.MeshBasicMaterial({
      color: 0xffffff,
      transparent: true,
      opacity: 0.14,
      depthWrite: false,
    }),
  );
  private boxes: PointBox[] = [];
  private color = new THREE.Color();
  constructor(private readonly truth = false) {
    this.lines = new THREE.LineSegments(
      geometry(256 * 24),
      new THREE.LineBasicMaterial({
        vertexColors: true,
        transparent: truth,
        opacity: truth ? 0.5 : 1,
        depthWrite: !truth,
      }),
    );
    this.lines.frustumCulled = false;
    this.highlight.visible = false;
    this.object.add(this.lines, this.highlight);
  }
  update(boxes: PointBox[], selected: string | null, visible: boolean) {
    this.object.visible = visible;
    this.boxes = visible ? boxes : [];
    this.highlight.visible = false;
    reserve(this.lines, this.boxes.length * 24);
    const g = this.lines.geometry;
    const xyz = g.getAttribute("position").array as Float32Array;
    const colors = g.getAttribute("color").array as Float32Array;
    let offset = 0;
    for (const b of this.boxes) {
      const c = Math.cos(b.yaw),
        s = Math.sin(b.yaw);
      const chosen = !this.truth && b.id === selected;
      this.color.setHex(
        this.truth
          ? 0x8291ac
          : chosen
            ? 0xffffff
            : (palette[b.label] ?? palette.UNKNOWN!),
      );
      for (const k of edges) {
        const p = corners[k]!;
        const x = p[0]! * b.size[0],
          y = p[1]! * b.size[1];
        xyz[offset] = b.center[0] + c * x - s * y;
        xyz[offset + 1] = b.center[1] + s * x + c * y;
        xyz[offset + 2] = b.center[2] + p[2]! * b.size[2];
        colors[offset] = this.color.r;
        colors[offset + 1] = this.color.g;
        colors[offset + 2] = this.color.b;
        offset += 3;
      }
      if (chosen) {
        this.highlight.position.set(...b.center);
        this.highlight.scale.set(...b.size);
        this.highlight.rotation.z = b.yaw;
        this.highlight.visible = true;
      }
    }
    upload(g, this.boxes.length * 24);
  }
  pick(ray: THREE.Ray): string | undefined {
    const local = new THREE.Ray(),
      hit = new THREE.Vector3();
    const bounds = new THREE.Box3();
    let nearest = Infinity,
      id: string | undefined;
    for (const b of this.boxes) {
      const c = Math.cos(b.yaw),
        s = Math.sin(b.yaw);
      const x = ray.origin.x - b.center[0],
        y = ray.origin.y - b.center[1];
      local.origin.set(
        c * x + s * y,
        -s * x + c * y,
        ray.origin.z - b.center[2],
      );
      local.direction.set(
        c * ray.direction.x + s * ray.direction.y,
        -s * ray.direction.x + c * ray.direction.y,
        ray.direction.z,
      );
      bounds.min.set(-b.size[0] / 2, -b.size[1] / 2, -b.size[2] / 2);
      bounds.max.copy(bounds.min).negate();
      if (!local.intersectBox(bounds, hit)) continue;
      const distance = hit.distanceToSquared(local.origin);
      if (distance < nearest) {
        nearest = distance;
        id = b.id;
      }
    }
    return id;
  }
  dispose() {
    this.lines.geometry.dispose();
    this.lines.material.dispose();
    this.highlight.geometry.dispose();
    this.highlight.material.dispose();
  }
}
