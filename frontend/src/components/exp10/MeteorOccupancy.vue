<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as THREE from 'three'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import type { PreparedMeteorFrame } from '@/types/meteor'
import { occupancyClasses, occupancyPoint } from './meteorDisplay'
const props = defineProps<{ data: PreparedMeteorFrame }>()
const host = ref<HTMLDivElement | null>(null), full = ref(false), building = ref(false), error = ref(''), count = ref(0)
let renderer: THREE.WebGLRenderer | null = null, controls: OrbitControls | null = null, observer: ResizeObserver | null = null
const scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(45, 1, .1, 500)
let mesh: THREE.InstancedMesh | null = null, geometry: THREE.BoxGeometry | null = null, material: THREE.MeshBasicMaterial | null = null
const matrix = new THREE.Matrix4(), color = new THREE.Color()
let scheduled = 0
function render() { if (!scheduled) scheduled = requestAnimationFrame(() => { scheduled = 0; if (renderer) renderer.render(scene,camera) }) }
function reset() { camera.position.set(26,-32,25); camera.up.set(0,0,1); controls?.target.set(0,0,0); controls?.update(); render() }
function update() {
  if (!renderer) return
  error.value = ''
  try {
    const data = props.data.occupancy, meta = props.data.frame.occupancy, max = data.length / 4
    if (meta.grid_shape.join(',') !== '200,200,16') throw Error('三维占用网格尺寸不兼容')
    if (!mesh || mesh.instanceMatrix.count < max) {
      if (mesh) { scene.remove(mesh); mesh.dispose() }
      geometry?.dispose(); material?.dispose()
      geometry = new THREE.BoxGeometry(meta.resolution_m * .92, meta.resolution_m * .92, meta.resolution_m * .92)
      material = new THREE.MeshBasicMaterial({ toneMapped: false })
      mesh = new THREE.InstancedMesh(geometry, material, Math.max(1,max)); mesh.frustumCulled = false
      mesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage); scene.add(mesh)
    }
    let n = 0
    for (let i = 0; i < data.length; i += 4) {
      const cls = data[i+3]!
      if (!cls || (!building.value && cls === 8)) continue
      const [x,y,z] = occupancyPoint(data,i,meta)
      if (!full.value && (Math.abs(x)>24 || Math.abs(y)>24 || data[i+2]!>=10)) continue
      matrix.makeTranslation(x,y,z); mesh.setMatrixAt(n,matrix)
      color.set(occupancyClasses[cls]?.color || '#ffffff'); mesh.setColorAt(n,color); n++
    }
    mesh.count = n; count.value = n; mesh.instanceMatrix.needsUpdate = true
    if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true
    render()
  } catch (cause) { error.value = cause instanceof Error ? cause.message : '三维占用加载失败'; if (mesh) mesh.count = 0; render() }
}
function resize() { if (!host.value || !renderer) return; const w=host.value.clientWidth,h=host.value.clientHeight; if (!w || !h) return; renderer.setSize(w,h,false); camera.aspect=w/h;camera.updateProjectionMatrix();render() }
async function fullscreen() { try { if (document.fullscreenElement) await document.exitFullscreen(); else await host.value?.parentElement?.requestFullscreen() } catch { error.value='浏览器未允许全屏，请使用工作台放大查看' } }
onMounted(() => {
  try {
    if (!host.value) return
    renderer = new THREE.WebGLRenderer({antialias:true,alpha:false,preserveDrawingBuffer:true}); renderer.setPixelRatio(Math.min(window.devicePixelRatio,1.5)); renderer.setClearColor('#091722'); host.value.appendChild(renderer.domElement)
    controls = new OrbitControls(camera,renderer.domElement); controls.minDistance=2;controls.maxDistance=180;controls.addEventListener('change',render)
    const grid = new THREE.GridHelper(80,20,'#35566b','#1d3547');grid.rotateX(Math.PI/2);grid.position.z=-1.02;scene.add(grid)
    const carGeometry = new THREE.BoxGeometry(4.5,1.8,.5), carMaterial = new THREE.MeshBasicMaterial({color:'#66dec1',wireframe:true});const car=new THREE.Mesh(carGeometry,carMaterial);car.position.z=.5;scene.add(car)
    observer = new ResizeObserver(resize);observer.observe(host.value);reset();resize();update()
  } catch { error.value='浏览器无法创建三维视图，请启用 WebGL 硬件加速'; renderer?.dispose();renderer=null }
})
watch([() => props.data,full,building],update)
onBeforeUnmount(() => { if(scheduled)cancelAnimationFrame(scheduled); observer?.disconnect(); controls?.dispose(); scene.traverse(item => { const o=item as THREE.Mesh; o.geometry?.dispose(); const materials = Array.isArray(o.material)?o.material:[o.material];materials.forEach(m=>m?.dispose()) }); mesh?.dispose();renderer?.dispose();renderer?.domElement.remove() })
</script>
<template><section class="occ-panel"><header><strong>OCC · 三维占用</strong><div><button @click="reset">复位</button><button @click="fullscreen">全屏</button></div></header><div class="occ-options"><label><input v-model="full" type="checkbox">完整范围</label><label><input v-model="building" type="checkbox">建筑</label><span>{{ count.toLocaleString() }} 体素</span></div><div ref="host" class="occ-host"><p v-if="error" role="alert">{{ error }}</p></div><details><summary>类别图例 · 拖动旋转，滚轮缩放</summary><div class="occ-legend"><span v-for="(cls,index) in occupancyClasses.slice(1)" :key="index"><i :style="{background:cls.color}"/>{{ cls.name }}</span></div></details></section></template>
<style scoped>
.occ-panel{display:flex;flex-direction:column;min-width:0;background:#0c1c29;color:#c7dcec;border:1px solid #294052;border-radius:6px;overflow:hidden}.occ-panel header{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:8px 11px}.occ-panel strong{font-size:14px}button{border:1px solid #355369;background:#1b3548;color:#b9d4e7;border-radius:4px;padding:3px 8px;font-size:12px;cursor:pointer;margin-left:5px}.occ-options{display:flex;gap:10px;padding:0 10px 6px;font-size:12px;flex-wrap:wrap;align-items:center}.occ-options label{display:flex;align-items:center;gap:3px}.occ-options span{margin-left:auto;color:#8fa8bb;font-variant-numeric:tabular-nums}.occ-host{height:235px;position:relative;touch-action:none}.occ-host p{position:absolute;inset:20px;font-size:14px;color:#f4bf7b;line-height:1.6}.occ-host :deep(canvas){display:block;width:100%;height:100%}details{padding:8px 11px;font-size:12px;color:#8da8bc}summary{cursor:pointer}.occ-legend{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px}.occ-legend span{display:flex;gap:4px;align-items:center}.occ-legend i{height:8px;width:8px;border:1px solid #aaa}.occ-panel:fullscreen{height:100vh}.occ-panel:fullscreen .occ-host{flex:1;height:auto}
</style>
