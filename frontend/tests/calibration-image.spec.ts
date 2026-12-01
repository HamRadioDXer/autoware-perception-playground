import { mount,flushPromises } from '@vue/test-utils'
import { afterEach,describe,expect,it,vi } from 'vitest'
import CalibrationImage from '@/components/exp04/CalibrationImage.vue'
import { calibrationWorkbench as api } from '@/api/calibrationWorkbench'
vi.mock('@/api/calibrationWorkbench',()=>({calibrationWorkbench:{image:vi.fn(),details:vi.fn()}}))
const frame=(id:number)=>({id,width:1920,height:1080,split:'train' as const,detected:true,sha256:String(id),timestamp_ns:1,corner_count:1,blur:100,screen_zone:null,distance:null,tilts:[],reason:null})
afterEach(()=>{vi.restoreAllMocks();vi.unstubAllGlobals()})
describe('EXP04 atomic image and corner presentation',()=>{
 it('retains the complete old frame until image and corners are both ready, discarding late responses',async()=>{
  const decoders:Array<{onload:()=>void}>=[]
  vi.stubGlobal('Image',class {onload=()=>{};set src(_:string){decoders.push(this)}})
  vi.stubGlobal('URL',{createObjectURL:vi.fn().mockReturnValueOnce('blob:one').mockReturnValueOnce('blob:three'),revokeObjectURL:vi.fn()})
  vi.mocked(api.image).mockResolvedValue(new Blob(['image']))
  let resolveSecond!:(v:unknown)=>void
  vi.mocked(api.details).mockImplementation(async(_s,_d,id)=>id===2?new Promise(r=>resolveSecond=r) as never:{...frame(id),corners:[[id*10,id*20]]})
  const w=mount(CalibrationImage,{props:{sessionId:1,datasetId:'a',frame:frame(1)}})
  await flushPromises();decoders[0]!.onload();await flushPromises()
  expect(w.attributes('data-frame-id')).toBe('1');expect(w.find('circle').attributes('cx')).toBe('10')
  await w.setProps({frame:frame(2)});await flushPromises()
  expect(w.attributes('data-frame-id')).toBe('1');expect(w.find('image').attributes('href')).toBe('blob:one')
  await w.setProps({frame:frame(3)});await flushPromises();decoders[1]!.onload();await flushPromises()
  resolveSecond({...frame(2),corners:[[20,40]]});await flushPromises()
  expect(w.attributes('data-frame-id')).toBe('3');expect(w.find('circle').attributes('cx')).toBe('30')
  expect(w.find('image').attributes('href')).toBe('blob:three')
  await w.setProps({datasetId:'different'});expect(w.find('image').exists()).toBe(false)
  w.unmount()
 })
 it('never displays an old Bag image as a live camera preview',async()=>{
  vi.mocked(api.image).mockReturnValue(new Promise(()=>{}));vi.mocked(api.details).mockReturnValue(new Promise(()=>{}))
  const w=mount(CalibrationImage,{props:{sessionId:1,datasetId:'a',frame:frame(1),preview:''}})
  expect(w.text()).toContain('等待教学机相机图像');expect(w.find('svg').exists()).toBe(false)
  w.unmount()
 })
})
