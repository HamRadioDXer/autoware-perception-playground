import { describe, expect, it, vi, beforeEach } from 'vitest'
import { mount } from '@vue/test-utils'
import MeteorTrafficLight from '@/components/exp10/MeteorTrafficLight.vue'
import { occupancyPoint, trafficLightDisplay, imageAssets, prepareMeteorFrame } from '@/components/exp10/meteorDisplay'
import { meteorCameras, type MeteorFrame, type MeteorDisplayLayers } from '@/types/meteor'
import { meteorAssetPath, uploadMeteorModel } from '@/api/meteor'
import { apiBlob } from '@/api/http'

vi.mock('@/api/http', async original => ({ ...await original<object>(), apiBlob: vi.fn() }))
const layers: MeteorDisplayLayers = {nativeBev:false,secondary:'depth',boxes:true,projection:false,path:false,fullBev:false,risk:false}
const path = (name:string) => `/api/v1/sessions/5/meteor/assets/${name}.png`
function frame():MeteorFrame {
  return {
    schema_version:1,frame_id:'0000',frame_index:0,source_frame_id:'0',job_id:'job',mode:'baseline',masked_camera:null,
    speed_mps:1,thresholds:{det2d:.3,vehicle:.35,vru:.15},traffic_light:{available:false},objects:[],
    ego:{paths:[],probabilities:[],selected_mode:0,steer_rad:0,accel_mps2:0,brake_probability:0},
    assets:{cameras:Object.fromEntries(meteorCameras.map(c=>[c.id,{rgb:path(c.id),depth:path(c.id+'depth'),segmentation:path(c.id+'seg')}])) as MeteorFrame['assets']['cameras'],bev:path('bev'),occupancy_binary:path('occ'),occupancy_preview:path('occpreview')},
    occupancy:{format:'row_col_z_class_u8',record_bytes:4,grid_shape:[200,200,16],resolution_m:.4,origin_m:[40,40,-1],axis_sign:[-1,-1,1]},
    metrics:{inference_ms:80,render_ms:10,raw_reused:false},
  }
}

describe('METEOR results preserve model semantics',()=>{
  it('distinguishes missing output from a valid none prediction, and never lights green as a fallback',()=>{
    expect(trafficLightDisplay(undefined).name).toBe('暂无结果')
    expect(trafficLightDisplay({available:false,probabilities:[0,1,0,0]}).state).toBeNull()
    const none=mount(MeteorTrafficLight,{props:{value:{available:true,probabilities:[.8,.1,.05,.05]}}})
    expect(none.text()).toContain('无相关信号');expect(none.find('.lit').exists()).toBe(false)
    const red=mount(MeteorTrafficLight,{props:{value:{available:true,probabilities:[.01,.03,.02,.94]}}})
    expect(red.find('.red.lit').exists()).toBe(true);expect(red.text()).toContain('94.0%')
    expect(trafficLightDisplay({available:true,probabilities:[0,NaN,0,1]}).name).toBe('暂无结果')
    expect(trafficLightDisplay({available:true,probabilities:[1,1,1,1]}).name).toBe('暂无结果')
  })
  it('selects six complete camera assets in display order without including either narrow camera',()=>{
    expect(meteorCameras.map(c=>c.id)).toEqual(['CAM_FRONT_LEFT','CAM_FRONT_WIDE','CAM_FRONT_RIGHT','CAM_BACK_LEFT','CAM_BACK_WIDE','CAM_BACK_RIGHT'])
    const source=frame();const images=imageAssets(source,layers)
    expect(images).toHaveLength(13);expect(images.join()).not.toContain('NARROW')
    expect(imageAssets(source,{...layers,secondary:'segmentation'}).filter(p=>p.includes('seg'))).toHaveLength(6)
    expect(source.assets.cameras.CAM_FRONT_WIDE.depth).toContain('depth')
    source.assets.bev_semantic=path('semantic-only')
    expect(imageAssets(source,{...layers,nativeBev:true})).toContain(source.assets.bev)
    expect(imageAssets(source,{...layers,nativeBev:true})).not.toContain(source.assets.bev_semantic)
  })
  it('converts OCC row/col in the decreasing world axes and z from -1m, including corner voxels',()=>{
    const meta=frame().occupancy
    expect(occupancyPoint(new Uint8Array([0,0,0,2]),0,meta)).toEqual([39.8,39.8,-.8])
    const last=occupancyPoint(new Uint8Array([199,199,15,2]),0,meta)
    expect(last[0]).toBeCloseTo(-39.8);expect(last[1]).toBeCloseTo(-39.8);expect(last[2]).toBeCloseTo(5.2)
    expect(()=>occupancyPoint(new Uint8Array(3),0,meta)).toThrow('格式')
  })
  it('does not forward credentials to remote or non-API asset addresses',()=>{
    expect(()=>meteorAssetPath('https://attacker.invalid/secret')).toThrow('地址无效')
    expect(()=>meteorAssetPath('/course-assets/model.png')).toThrow('地址无效')
    expect(meteorAssetPath('/api/v1/sessions/5/meteor/assets/a.png')).toContain('/api/v1/sessions/5/')
  })
  it('rejects non-ZIP and oversized upload before sending a request',async()=>{
    await expect(uploadMeteorModel(5,new File(['x'],'model.pt'),()=>{})).rejects.toThrow('ZIP')
    const file=new File(['x'],'model.zip');Object.defineProperty(file,'size',{value:513*1024*1024})
    await expect(uploadMeteorModel(5,file,()=>{})).rejects.toThrow('512')
  })
})

describe('atomic METEOR frames and URL lifetime',()=>{
  beforeEach(()=>{vi.clearAllMocks();let n=0;vi.stubGlobal('Image',class {src='';decode(){return Promise.resolve()}});URL.createObjectURL=vi.fn(()=>`blob:${++n}`);URL.revokeObjectURL=vi.fn()})
  it('waits for all image decoding and validates occupancy before exposing one complete frame',async()=>{
    vi.mocked(apiBlob).mockImplementation(async()=>({arrayBuffer:async()=>new Uint8Array([0,0,0,2]).buffer}) as Blob)
    const prepared=await prepareMeteorFrame(frame(),layers)
    expect(Object.keys(prepared.images)).toHaveLength(13);expect(prepared.occupancy).toEqual(new Uint8Array([0,0,0,2]));expect(prepared.layers.secondary).toBe('depth')
    prepared.dispose();expect(URL.revokeObjectURL).toHaveBeenCalledTimes(13)
  })
  it('cleans up every already-created URL when one image fails, including parallel workers',async()=>{
    vi.mocked(apiBlob).mockResolvedValue({arrayBuffer:async()=>new ArrayBuffer(4)} as Blob)
    let n=0;vi.stubGlobal('Image',class {src='';async decode(){n++;if(n===2)throw Error('损坏的图像');await Promise.resolve()}})
    await expect(prepareMeteorFrame(frame(),layers)).rejects.toThrow('损坏')
    expect(URL.revokeObjectURL).toHaveBeenCalledTimes(vi.mocked(URL.createObjectURL).mock.calls.length)
  })
  it('decodes actual depth_mean in metres using the declared little-endian 96×54 grid',async()=>{
    const source=frame(),metadata={width:96,height:54,format:'float32_le',unit:'m',min:1.25,max:42.5,mean:2}
    source.cameras={CAM_FRONT_LEFT:{boxes2d:[],depth_mean:metadata}}
    source.assets.cameras.CAM_FRONT_LEFT.depth_mean_binary=path('depth-mean')
    const binary=new ArrayBuffer(96*54*4),view=new DataView(binary)
    view.setFloat32(0,1.25,true);view.setFloat32(binary.byteLength-4,42.5,true)
    vi.mocked(apiBlob).mockImplementation(async url=>({arrayBuffer:async()=>String(url).includes('depth-mean')?binary:new ArrayBuffer(4)}) as Blob)
    const prepared=await prepareMeteorFrame(source,layers)
    expect(prepared.depthValues.CAM_FRONT_LEFT?.[0]).toBe(1.25)
    expect(prepared.depthValues.CAM_FRONT_LEFT?.at(-1)).toBe(42.5)
    prepared.dispose()
  })
  it('rejects truncated depth grids instead of showing an unrelated or partial measurement',async()=>{
    const source=frame();source.cameras={CAM_FRONT_LEFT:{boxes2d:[],depth_mean:{width:96,height:54,format:'float32_le',unit:'m',min:0,max:1,mean:0}}}
    source.assets.cameras.CAM_FRONT_LEFT.depth_mean_binary=path('depth-mean')
    vi.mocked(apiBlob).mockResolvedValue({arrayBuffer:async()=>new ArrayBuffer(4)} as Blob)
    await expect(prepareMeteorFrame(source,layers)).rejects.toThrow('预测深度数据不完整')
    expect(URL.revokeObjectURL).toHaveBeenCalledTimes(13)
  })
  it('never publishes a partial or misaligned occupancy buffer',async()=>{
    vi.mocked(apiBlob).mockResolvedValue({arrayBuffer:async()=>new ArrayBuffer(3)} as Blob)
    await expect(prepareMeteorFrame(frame(),layers)).rejects.toThrow('不完整')
    expect(URL.revokeObjectURL).toHaveBeenCalledTimes(13)
  })
})
