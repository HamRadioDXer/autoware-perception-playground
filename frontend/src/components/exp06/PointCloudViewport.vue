<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref, watch } from "vue";
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { CloudLayer, BoxLayer } from "./pointCloudLayers";
import type { PointBox, CameraPose } from "@/types/perception";
import {TrackLayer, type TrackPath} from '@/components/exp08/TrackLayer';
const props = withDefaults(
  defineProps<{
    cloud: Float32Array | null;
    boxes: PointBox[];
    truth: PointBox[];
    selected: string | null;
    camera: CameraPose;
    colorMode: string;
    showBoxes: boolean;
    showTruth: boolean;
    showGrid: boolean;
    title: string;
    loading?: boolean;
    emptyMessage?: string;
    helpText?: string;
    pointSize?: number;
    plane?: {normal:number[];center:number[];offset:number}|null;
    tracks?: TrackPath[];
    showPrediction?: boolean;
  }>(),
  { loading: false, emptyMessage: "选择数据，开始探索点云", helpText: "左键旋转 · 右键平移 · 滚轮缩放 · 点击检测框", pointSize: 0.075 },
);
const emit = defineEmits<{
  camera: [value: CameraPose];
  select: [id: string];
  performance: [fps: number];
}>();
const host = ref<HTMLDivElement>();
const failure = ref("");
let renderer: THREE.WebGLRenderer;
let scene: THREE.Scene;
let camera: THREE.PerspectiveCamera;
let controls: OrbitControls;
let cloudLayer: CloudLayer;
let boxLayer: BoxLayer;
let truthLayer: BoxLayer;
let trackLayer: TrackLayer;
function updateTracks(){trackLayer?.update(props.tracks??[],props.selected,props.showPrediction??true)}
let grid: THREE.GridHelper;
let planeMesh: THREE.Mesh;
function updatePlane() {
  if (!planeMesh) return;
  const p=props.plane;
  planeMesh.visible=Boolean(p);
  if(p) {
    planeMesh.position.set(p.center[0]!,p.center[1]!,p.center[2]!);
    planeMesh.quaternion.setFromUnitVectors(new THREE.Vector3(0,0,1),new THREE.Vector3(...p.normal as [number,number,number]).normalize());
  }
}
let observer: ResizeObserver;
let raf = 0;
let applying = false;
let last = 0;
let frames = 0;
function disposeObject(object: THREE.Object3D) {
  object.traverse((o) => {
    const mesh = o as THREE.Mesh;
    mesh.geometry?.dispose();
    const materials = mesh.material
      ? Array.isArray(mesh.material)
        ? mesh.material
        : [mesh.material]
      : [];
    materials.forEach((m) => m.dispose());
  });
}
function updateCloud() {
  cloudLayer?.update(props.cloud, props.colorMode);
  if (cloudLayer) cloudLayer.object.material.size = props.pointSize;
}
function updateBoxes() {
  boxLayer?.update(props.boxes, props.selected, props.showBoxes);
  truthLayer?.update(props.truth, null, props.showTruth);
}
function applyCamera() {
  if (!camera) return;
  applying = true;
  camera.position.set(...props.camera.position);
  controls.target.set(...props.camera.target);
  controls.update();
  applying = false;
}
function click(event: MouseEvent) {
  if (!renderer) return;
  const rect = renderer.domElement.getBoundingClientRect();
  const ray = new THREE.Raycaster();
  ray.setFromCamera(
    new THREE.Vector2(
      ((event.clientX - rect.left) / rect.width) * 2 - 1,
      (-(event.clientY - rect.top) / rect.height) * 2 + 1,
    ),
    camera,
  );
  const id = boxLayer.pick(ray.ray);
  if (id !== undefined) emit("select", id);
}
onMounted(() => {
  try {
    renderer = new THREE.WebGLRenderer({
      antialias: true,
      powerPreference: "high-performance",
    });
    renderer.setPixelRatio(Math.min(devicePixelRatio, 1.5));
    renderer.setClearColor(0x09131f);
    host.value!.appendChild(renderer.domElement);
    renderer.domElement.addEventListener("click", click);
    scene = new THREE.Scene();
    cloudLayer = new CloudLayer();
    boxLayer = new BoxLayer();
    truthLayer = new BoxLayer(true);
    trackLayer = new TrackLayer();
    scene.add(trackLayer.object);
    scene.add(cloudLayer.object, boxLayer.object, truthLayer.object);
    camera = new THREE.PerspectiveCamera(45, 1, 0.1, 400);
    camera.up.set(0, 0, 1);
    controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = false;
    controls.minDistance = 2;
    controls.maxDistance = 180;
    controls.addEventListener("change", () => {
      if (!applying)
        emit("camera", {
          position: camera.position.toArray() as CameraPose["position"],
          target: controls.target.toArray() as CameraPose["target"],
        });
    });
    grid = new THREE.GridHelper(100, 20, 0x3e5367, 0x1d3142);
    grid.rotation.x = Math.PI / 2;
    grid.visible = props.showGrid;
    scene.add(grid);
    planeMesh=new THREE.Mesh(new THREE.PlaneGeometry(60,40),new THREE.MeshBasicMaterial({color:0x69b7e5,transparent:true,opacity:.12,side:THREE.DoubleSide,depthWrite:false}));
    scene.add(planeMesh);updatePlane();
    scene.add(new THREE.AxesHelper(4));
    applyCamera();
    updateCloud();
    updateBoxes();
    updateTracks();
    observer = new ResizeObserver(() => {
      const rect = host.value!.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      renderer.setSize(rect.width, rect.height);
      camera.aspect = rect.width / rect.height;
      camera.updateProjectionMatrix();
    });
    observer.observe(host.value!);
    last = performance.now();
    const animate = (now: number) => {
      raf = requestAnimationFrame(animate);
      renderer.render(scene, camera);
      frames++;
      if (now - last >= 1000) {
        emit("performance", Math.round((frames * 1000) / (now - last)));
        frames = 0;
        last = now;
      }
    };
    raf = requestAnimationFrame(animate);
  } catch (e) {
    failure.value = e instanceof Error ? e.message : "无法初始化 3D 视图";
  }
});
watch(() => [props.cloud, props.colorMode, props.pointSize], updateCloud);
watch(
  () => [
    props.boxes,
    props.truth,
    props.selected,
    props.showBoxes,
    props.showTruth,
  ],
  () => {
    updateBoxes();
  },
);
watch(() => props.plane, updatePlane, {deep:true});
watch(()=>[props.tracks,props.selected,props.showPrediction],updateTracks);
watch(() => props.camera, applyCamera, { deep: true });
watch(
  () => props.showGrid,
  () => {
    if (grid) grid.visible = props.showGrid;
  },
);
onBeforeUnmount(() => {
  cancelAnimationFrame(raf);
  observer?.disconnect();
  controls?.dispose();
  if (scene) {
    scene.remove(trackLayer.object);
    scene.remove(cloudLayer.object, boxLayer.object, truthLayer.object);
    disposeObject(scene);
  }
  cloudLayer?.dispose();
  boxLayer?.dispose();
  truthLayer?.dispose();
  trackLayer?.dispose();
  renderer?.dispose();
  renderer?.domElement.remove();
});
</script>
<template>
  <div ref="host" class="cloud-view" :aria-label="title">
    <div class="view-label">
      <span class="live-dot" />{{ title }}<small>z ↑ · 单位 m</small>
    </div>
    <div v-if="failure" class="view-empty">3D 视图不可用：{{ failure }}</div>
    <div v-else-if="!cloud" class="view-empty">
      {{ loading ? "正在加载点云…" : emptyMessage }}
    </div>
    <span v-if="loading && cloud" class="view-loading"
      >正在缓冲，保留上一帧…</span
    >
    <div class="view-help">{{ helpText }}</div>
  </div>
</template>
<style scoped>
.cloud-view {
  height: 100%;
  min-height: 340px;
  position: relative;
  overflow: hidden;
  background: #09131f;
}
.cloud-view :deep(canvas) {
  display: block;
  touch-action: none;
}
.view-label {
  position: absolute;
  top: 16px;
  left: 16px;
  z-index: 2;
  color: #d9e7f4;
  font-size: 13px;
  pointer-events: none;
  display: flex;
  align-items: center;
  gap: 8px;
}
.view-label small {
  margin-left: 6px;
  color: #7891a8;
}
.live-dot {
  width: 6px;
  height: 6px;
  background: #66dfb9;
  border-radius: 50%;
}
.view-help {
  position: absolute;
  bottom: 15px;
  left: 16px;
  color: #7790a6;
  font-size: 11px;
  pointer-events: none;
}
.view-empty {
  position: absolute;
  inset: 40% 12px auto;
  text-align: center;
  color: #849aaf;
  pointer-events: none;
}
.view-loading {
  position: absolute;
  right: 14px;
  top: 15px;
  color: #f3c680;
  font-size: 12px;
}
</style>
