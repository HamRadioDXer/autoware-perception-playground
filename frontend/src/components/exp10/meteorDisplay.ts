import { apiBlob } from '@/api/http'
import { meteorAssetPath } from '@/api/meteor'
import { meteorCameras, type MeteorFrame, type MeteorTrafficLight, type PreparedMeteorFrame, type MeteorDisplayLayers } from '@/types/meteor'

export const detectionLabels = ['障碍物', '汽车', '卡车', '公交车', '自行车', '摩托车', '行人', '道路标记', '交通灯', '交通标志']
export const detectionColors = ['#ffffff','#5387ff','#24b8c5','#d962bb','#51e89b','#ffe664','#ff4960','#51e89b','#e76cff','#79e556']
export const occupancyClasses = [
  { name: '空闲', color: '#000000' }, { name: '障碍物', color: '#f4f4f4' }, { name: '车辆', color: '#0000ff' },
  { name: '两轮车辆', color: '#770b20' }, { name: '行人', color: '#dc143c' }, { name: '道路', color: '#804080' },
  { name: '人行道', color: '#f423e8' }, { name: '植被', color: '#6b8e23' }, { name: '建筑', color: '#464646' }, { name: '杆／标志', color: '#dcdc00' },
]
export const segmentationClasses = [
  {name:'0 · 未分类',color:'#000000'},
  {name:'障碍物',color:'#001eff'},{name:'汽车',color:'#00008e'},{name:'卡车',color:'#005064'},{name:'公交车',color:'#003c64'},
  {name:'摩托车',color:'#0000e6'},{name:'自行车',color:'#770b20'},{name:'行人',color:'#dc143c'},{name:'路面字符',color:'#c4c4ff'},
  {name:'交通灯',color:'#faaa1e'},{name:'标志',color:'#dcdc00'},{name:'道路',color:'#804080'},{name:'人行道',color:'#f423e8'},
  {name:'车道线',color:'#0000ff'},{name:'斑马线',color:'#ff00ff'},{name:'15 · 预留索引',color:'#000000'},{name:'围墙',color:'#66669c'},{name:'建筑',color:'#464646'},
  {name:'植被',color:'#6b8e23'},{name:'天空',color:'#4682b4'},{name:'杆',color:'#80c480'},
]
export function trafficLightDisplay(value?: MeteorTrafficLight | null) {
  const states = ['none', 'green', 'yellow', 'red'] as const
  const names = ['无相关信号', '绿灯', '黄灯', '红灯']
  const probabilities = value?.probabilities
  if (!value?.available || !probabilities || probabilities.length !== 4 || probabilities.some(p => !Number.isFinite(p) || p < 0 || p > 1) || Math.abs(probabilities.reduce((a,b) => a+b, 0) - 1) > .01) return { state: null, name: '暂无结果', confidence: null, probabilities: [] as number[] }
  const index = probabilities.indexOf(Math.max(...probabilities))
  return { state: states[index], name: names[index], confidence: probabilities[index]!, probabilities }
}
export function occupancyPoint(data: Uint8Array, offset: number, frame: MeteorFrame['occupancy']): [number, number, number] {
  if (frame.format !== 'row_col_z_class_u8' || frame.record_bytes !== 4 || data.length % 4 !== 0) throw new Error('三维占用数据格式不受支持')
  return [0,1,2].map(i => frame.origin_m[i]! + frame.axis_sign[i]! * (data[offset + i]! + .5) * frame.resolution_m) as [number,number,number]
}
export type DisplayLayers = MeteorDisplayLayers
export function imageAssets(frame: MeteorFrame, layers: DisplayLayers): string[] {
  const paths: string[] = []
  for (const camera of meteorCameras) {
    const asset = frame.assets.cameras[camera.id]
    if (!asset?.rgb || !asset[layers.secondary]) throw Error(`缺少${camera.name}的完整结果`)
    paths.push(asset.rgb, asset[layers.secondary])
    if (layers.projection && asset.overlay_3d) paths.push(asset.overlay_3d)
    if (layers.path && asset.overlay_path) paths.push(asset.overlay_path)
    // Structured 2D boxes render Chinese labels. Only legacy results need the raster layer.
    if (layers.boxes && !frame.cameras?.[camera.id]?.boxes2d && asset.overlay_2d) paths.push(asset.overlay_2d)
  }
  paths.push(layers.nativeBev ? frame.assets.bev : layers.fullBev ? frame.assets.bev_full_semantic || frame.assets.bev : frame.assets.bev_semantic || frame.assets.bev)
  if (!layers.nativeBev && layers.risk && frame.assets.bev_risk && !layers.fullBev) paths.push(frame.assets.bev_risk)
  return [...new Set(paths)]
}
/** A frame is committed only after all of its visible assets are decoded. */
export async function prepareMeteorFrame(frame: MeteorFrame, layers: DisplayLayers, signal?: AbortSignal): Promise<PreparedMeteorFrame> {
  const images: Record<string,string> = {}, urls: string[] = [], paths = imageAssets(frame, layers)
  let cursor = 0, failure: unknown = null
  try {
    await Promise.allSettled(Array.from({length:4}, async () => {
      try {
        while (cursor < paths.length && !failure) {
          if (signal?.aborted) throw new Error('帧读取已取消')
          const path = paths[cursor++]!
          const blob = await apiBlob(meteorAssetPath(path), { signal })
          const url = URL.createObjectURL(blob); urls.push(url)
          const img = new Image(); img.src = url
          await img.decode()
          images[path] = url
        }
      } catch (error) { failure = error; throw error }
    }))
    if (failure) throw failure
    if (signal?.aborted) throw new Error('帧读取已取消')
    const depthValues: PreparedMeteorFrame['depthValues'] = {}
    if (layers.secondary === 'depth') {
      await Promise.all(meteorCameras.map(async camera => {
        const path = frame.assets.cameras[camera.id].depth_mean_binary, meta = frame.cameras?.[camera.id]?.depth_mean
        if (!path || !meta) return
        if (meta.format !== 'float32_le' || meta.width !== 96 || meta.height !== 54) throw Error('预测深度网格不兼容')
        const buffer = await (await apiBlob(meteorAssetPath(path),{signal})).arrayBuffer()
        if (buffer.byteLength !== meta.width*meta.height*4) throw Error('预测深度数据不完整')
        const view = new DataView(buffer), samples = new Float32Array(meta.width*meta.height)
        for (let i=0;i<samples.length;i++) samples[i]=view.getFloat32(i*4,true)
        depthValues[camera.id]=samples
      }))
    }
    const occupancy = new Uint8Array(await (await apiBlob(meteorAssetPath(frame.assets.occupancy_binary), { signal })).arrayBuffer())
    if (occupancy.length % 4) throw Error('三维占用数据不完整')
    return { frame, images, occupancy, depthValues, layers: {...layers}, dispose: () => urls.forEach(url => URL.revokeObjectURL(url)) }
  } catch (error) { urls.forEach(url => URL.revokeObjectURL(url)); throw error }
}
