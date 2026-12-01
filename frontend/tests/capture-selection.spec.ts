import {mount,flushPromises} from '@vue/test-utils'
import {describe,it,expect,vi,afterEach} from 'vitest'
import CaptureConfigCard from '@/components/exp01/CaptureConfigCard.vue'
import {apiRequest} from '@/api/http'
vi.mock('@/api/http',()=>({apiRequest:vi.fn(),apiBlob:vi.fn()}))
const sources=[{id:'video0',name:'相机 0',group:'camera',available:true,topic:'/camera0/image_raw/compressed',width:1920,height:1080,target_hz:30},{id:'video4',name:'相机 4',group:'camera',available:false,reserved:true,topic:'/camera4/image_raw/compressed'},{id:'imu',name:'IMU',group:'sensor',available:true,topic:'/imu'},{id:'tf',name:'/tf',group:'transform',available:true,topic:'/tf'}]
afterEach(()=>{localStorage.clear();vi.clearAllMocks()})
describe('selected capture workspace',()=>{
 it('starts empty, disables absent cameras and sends only checked IDs',async()=>{
  vi.mocked(apiRequest).mockResolvedValue({version:'frozen-version',sources})
  const wrapper=mount(CaptureConfigCard,{props:{sessionId:9,sensors:[],captures:[],disabled:false,readOnly:false,loading:false}})
  await flushPromises()
  const boxes=wrapper.findAll('.topic-row input[type="checkbox"]')
  expect(boxes.every(b=>!(b.element as HTMLInputElement).checked)).toBe(true)
  expect(boxes[1]!.attributes('disabled')).toBeDefined()
  await boxes[0]!.setValue(true)
  await wrapper.findAll('button').find(b=>b.text()==='开始数据采集')!.trigger('click')
  expect(wrapper.emitted('start')?.[0]?.[0]).toMatchObject({selected_topic_ids:['video0'],options_version:'frozen-version',duration_sec:10,validate_after_recording:false})
  expect(localStorage.getItem('exp01.capture.selection.9')).toBe('["video0"]')
  wrapper.unmount()
 })
 it('does not start with only coordinate transforms',async()=>{
  vi.mocked(apiRequest).mockResolvedValue({version:'v',sources})
  const wrapper=mount(CaptureConfigCard,{props:{sessionId:10,sensors:[],captures:[],disabled:false,readOnly:false,loading:false}})
  await flushPromises();await wrapper.findAll('.topic-row input[type="checkbox"]')[3]!.setValue(true)
  expect(wrapper.findAll('button').find(b=>b.text()==='开始数据采集')!.attributes('disabled')).toBeDefined()
  wrapper.unmount()
 })
})
