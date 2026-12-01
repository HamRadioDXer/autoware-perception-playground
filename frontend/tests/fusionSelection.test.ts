import {describe,expect,it} from 'vitest'
import {resolveSelection} from '../src/components/exp08/selection'
import type {FusionFrame} from '../src/types/fusion'
const frame={detections:[{id:'image-7'}],boxes:[{id:'2'}],associations:[{object_id:'2',detection_id:'image-7',kept:true}],tracks:[{id:'T42',source_object_id:'2'},{id:'T43',source_object_id:null}]} as unknown as FusionFrame

describe('cross-modal selection',()=>{
 it('resolves a 2D box to its native track and all related image overlays',()=>{
  const target=resolveSelection(frame,'image-7','prediction')!
  expect(target.cloudId).toBe('T42');expect(target.imageIds).toEqual(['image-7','2','T42'])
 })
 it('resolves the track back to its actual detection, and selects 3D source in detection stage',()=>{
  expect(resolveSelection(frame,'T42','detection')!.cloudId).toBe('2')
  expect(resolveSelection(frame,'T42','prediction')!.image?.id).toBe('image-7')
 })
 it('does not fabricate a camera match for coasting or image-only targets',()=>{
  expect(resolveSelection(frame,'T43','prediction')!.image).toBeUndefined()
  expect(resolveSelection({...frame,tracks:[]},'image-7','prediction')!.cloudId).toBeNull()
  expect(resolveSelection(undefined,'image-7','fusion')).toBeNull()
 })
})
