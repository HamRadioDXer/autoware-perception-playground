import { mount, flushPromises } from '@vue/test-utils'
import { beforeEach, afterEach, describe, expect, it, vi } from 'vitest'
import NativeCameraPreviewGrid from '@/components/exp01/NativeCameraPreviewGrid.vue'
import CameraPreviewGrid from '@/components/exp01/CameraPreviewGrid.vue'
import { AUTH_TOKEN_KEY } from '@/api/http'
import type { CameraPreviewOverview } from '@/types/cameraPreview'
class Socket {
  static OPEN = 1; static all: Socket[] = []
  readyState=1; onopen?:()=>void; onmessage?: (e: {data:string})=>void
  onclose?: (e: {code:number})=>void
  send=vi.fn();close=vi.fn()
  constructor(public url:string) { Socket.all.push(this) }
}
class Peer {
  static all: Peer[] = []
  close=vi.fn();getStats=vi.fn(async()=>new Map())
  constructor() { Peer.all.push(this) }
}
const overview:CameraPreviewOverview={provider:'hub_webrtc',gateway_online:true,timing_note:'预览不计入 ROS2 通信评分',cameras:Array.from({length:4},(_,i)=>({id:`video${i}`,name:`相机 ${i}`,state:'live',message:'实时预览',capture_fps:30,encode_fps:30,captured:100,encoded:100,capture_age_ms:2,encode_age_ms:3,input_hint:null,viewers:0,width:1280,height:720,target_fps:30,stream_identity:'boot:pid'}))}
describe('native camera preview',()=>{
 beforeEach(()=>{vi.useFakeTimers();Socket.all=[];Peer.all=[];vi.stubGlobal('WebSocket',Socket);vi.stubGlobal('RTCPeerConnection',Peer);localStorage.setItem(AUTH_TOKEN_KEY,'only-first-message')})
 afterEach(()=>{vi.useRealTimers();vi.unstubAllGlobals();vi.restoreAllMocks()})
 it('authenticates in first message and reuses all four peers when focused',async()=>{
  const wrapper=mount(NativeCameraPreviewGrid,{props:{sessionId:7,overview}})
  expect(Socket.all).toHaveLength(4);expect(wrapper.findAll('video')).toHaveLength(4)
  Socket.all.forEach(s=>{expect(s.url).not.toContain('only-first-message');s.onopen?.();expect(s.send).toHaveBeenCalledWith(JSON.stringify({type:'auth',token:'only-first-message'}))})
  await wrapper.findAll('button').find(b=>b.text()==='放大')!.trigger('click')
  expect(Socket.all).toHaveLength(4);expect(Peer.all).toHaveLength(4)
  expect(wrapper.findAll('video')).toHaveLength(4)
  expect(wrapper.text()).not.toContain('前视相机')
  wrapper.unmount();expect(Socket.all.every(s=>s.close.mock.calls.length===1)).toBe(true);expect(Peer.all.every(p=>p.close.mock.calls.length===1)).toBe(true)
 })
 it('keeps explicit device-busy state, with no misleading live badge',async()=>{
  const wrapper=mount(NativeCameraPreviewGrid,{props:{sessionId:7,overview}})
  Socket.all[0]!.onmessage?.({data:JSON.stringify({type:'status',camera:{...overview.cameras[0],state:'device_busy',message:'设备被占用'}})})
  await flushPromises();expect(wrapper.find('[data-camera-id=video0]').text()).toContain('设备被占用')
  expect(wrapper.findAll('.connection.live')).toHaveLength(0)
  wrapper.unmount()
 })
 it('selects native mode even when ROS sensors are offline and never fetches JPEGs',async()=>{
  const fetch=vi.spyOn(globalThis,'fetch').mockResolvedValue(new Response(JSON.stringify(overview),{headers:{'Content-Type':'application/json'}}))
  const wrapper=mount(CameraPreviewGrid,{props:{sessionId:7,sensors:[]}})
  await flushPromises();await vi.advanceTimersByTimeAsync(4000)
  expect(wrapper.findAll('video')).toHaveLength(4);expect(wrapper.findAll('img')).toHaveLength(0)
  expect(fetch).toHaveBeenCalledTimes(1)
  expect(String(fetch.mock.calls[0]?.[0])).toContain('/sessions/7/camera-preview')
  wrapper.unmount()
 })
 it('rebases frame counters after compositor suspension instead of showing backlog as FPS',async()=>{
  let now=1
  vi.spyOn(performance,'now').mockImplementation(()=>now)
  const callbacks=new Map<HTMLVideoElement,VideoFrameRequestCallback>()
  const proto=HTMLVideoElement.prototype
  const previous=Object.getOwnPropertyDescriptor(proto,'requestVideoFrameCallback')
  const previousCancel=Object.getOwnPropertyDescriptor(proto,'cancelVideoFrameCallback')
  Object.defineProperty(proto,'requestVideoFrameCallback',{configurable:true,value:function(this:HTMLVideoElement,cb:VideoFrameRequestCallback){callbacks.set(this,cb);return 1}})
  Object.defineProperty(proto,'cancelVideoFrameCallback',{configurable:true,value:vi.fn()})
  const wrapper=mount(NativeCameraPreviewGrid,{props:{sessionId:7,overview}})
  const video=wrapper.find('video').element
  const frame=(count:number)=>callbacks.get(video)!(now,{presentedFrames:count} as VideoFrameCallbackMetadata)
  try {
   frame(1);now=1001;frame(31);await vi.advanceTimersByTimeAsync(1000)
   expect(Number(wrapper.get('[data-camera-id=video0]').attributes('data-playback-fps'))).toBeCloseTo(30)
   now=5001;await vi.advanceTimersByTimeAsync(4000)
   expect(Number(wrapper.get('[data-camera-id=video0]').attributes('data-playback-fps'))).toBe(0)
   now=6001;frame(1800);now=7001;frame(1830);await vi.advanceTimersByTimeAsync(1000)
   expect(Number(wrapper.get('[data-camera-id=video0]').attributes('data-playback-fps'))).toBeCloseTo(30)
  } finally {
   wrapper.unmount()
   if(previous)Object.defineProperty(proto,'requestVideoFrameCallback',previous)
   else Reflect.deleteProperty(proto,'requestVideoFrameCallback')
   if(previousCancel)Object.defineProperty(proto,'cancelVideoFrameCallback',previousCancel)
   else Reflect.deleteProperty(proto,'cancelVideoFrameCallback')
  }
 })
})

it('keeps two reserved slots waiting without ICE retries, then connects on valid frames',async()=>{
 vi.useFakeTimers();Socket.all=[];Peer.all=[];vi.stubGlobal('WebSocket',Socket);vi.stubGlobal('RTCPeerConnection',Peer)
 const six={...overview,cameras:[...overview.cameras,...[4,5].map(i=>({...overview.cameras[0]!,id:`video${i}`,name:`相机 ${i}`,reserved:true,state:'waiting_camera' as const,message:'预留通道，等待相机有效图像'}))]}
 const wrapper=mount(NativeCameraPreviewGrid,{props:{sessionId:7,overview:six}})
 try {
  expect(wrapper.findAll('video')).toHaveLength(6)
  expect(wrapper.text()).toContain('6 路')
  Socket.all.forEach((s,i)=>s.onmessage?.({data:JSON.stringify({type:'status',camera:six.cameras[i]})}))
  await flushPromises()
  await vi.advanceTimersByTimeAsync(14000)
  expect(Socket.all).toHaveLength(6)
  expect(wrapper.get('[data-camera-id=video4]').text()).toContain('预留通道')
  Socket.all[4]!.onmessage?.({data:JSON.stringify({type:'status',camera:{...six.cameras[4],state:'live',message:'实时预览'}})})
  await flushPromises()
  expect(wrapper.get('[data-camera-id=video4]').text()).toContain('相机已出图')
  expect(Socket.all).toHaveLength(6)
 } finally {wrapper.unmount();vi.useRealTimers();vi.unstubAllGlobals()}
})
