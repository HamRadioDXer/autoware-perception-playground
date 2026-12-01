import {afterEach,describe,expect,it,vi} from 'vitest'
import {mount} from '@vue/test-utils'
import VisionAnnotator from '@/components/exp07/VisionAnnotator.vue'

const boxes=[{id:'cone',class_id:0,x1:.1,y1:.2,x2:.4,y2:.6,confidence:.92}]
const wrappers:ReturnType<typeof mount>[]=[]
function viewer(readOnly=true){
 const w=mount(VisionAnnotator,{props:{imageId:'result-1',src:'blob:result',width:1000,height:600,boxes,classes:[{id:0,name:'交通锥'}],status:'labelled',readOnly}})
 wrappers.push(w)
 vi.spyOn(w.find('svg').element,'getBoundingClientRect').mockReturnValue({left:0,top:0,width:1000,height:600,right:1000,bottom:600,x:0,y:0,toJSON:()=>({})})
 return w
}
afterEach(()=>{wrappers.splice(0).forEach(w=>w.unmount());vi.restoreAllMocks()})

describe('EXP07 read-only result viewer',()=>{
 it('offers image viewing without annotation tools or annotation status',()=>{
  const w=viewer()
  const labels=w.findAll('button').map(b=>b.text())
  for(const edit of ['画框 B','选择 V','删除框','撤销','确认本图标注','确认本图无目标'])expect(labels).not.toContain(edit)
  expect(w.find('[aria-label="标注类别"]').exists()).toBe(false)
  expect(w.find('svg').attributes('aria-label')).toBe('图像查看 result-1')
  expect(w.text()).toContain('拖动画面平移 · 滚轮缩放')
  expect(labels).toContain('适应窗口')
  expect(w.text()).not.toContain('Delete 删除')
 })

 it('highlights a detected target with confidence without offering resize handles or emitting edits',async()=>{
  const w=viewer()
  const target=w.find('[data-target-id="cone"]')
  expect(target.text()).toContain('交通锥')
  expect(target.text()).toContain('92%')
  await target.trigger('click')
  expect(target.attributes('aria-pressed')).toBe('true')
  expect(target.text()).toContain('已高亮')
  expect(w.find('[data-box-id="cone"]').findAll('rect')).toHaveLength(1)
  for(const key of ['Delete','Backspace','b','v','1'])await w.find('svg').trigger('keydown',{key})
  await w.find('svg').trigger('keydown',{key:'z',ctrlKey:true})
  expect(w.emitted('change')).toBeUndefined()
  expect(w.find('[data-box-id="cone"]').exists()).toBe(true)
 })

 it('pans on a normal drag and allows zoom, reset and frame navigation without changing boxes',async()=>{
  const w=viewer(),svg=w.find('svg')
  await svg.trigger('pointerdown',{button:0,pointerId:1,clientX:300,clientY:300})
  await svg.trigger('pointermove',{pointerId:1,clientX:350,clientY:320})
  await svg.trigger('pointerup',{pointerId:1,clientX:350,clientY:320})
  expect(svg.find('g').attributes('transform')).toBe('translate(50 20) scale(1)')
  await w.find('[aria-label="放大图像"]').trigger('click')
  expect(w.text()).toContain('125%')
  await w.findAll('button').find(b=>b.text()==='适应窗口')!.trigger('click')
  expect(svg.find('g').attributes('transform')).toBe('translate(0 0) scale(1)')
  await svg.trigger('keydown',{key:'ArrowRight'})
  expect(w.emitted('navigate')).toEqual([[1]])
  expect(w.emitted('change')).toBeUndefined()
 })

 it('switches from annotation to read-only mode without leaving editing tools active',async()=>{
  const w=viewer(false)
  expect(w.findAll('button').some(b=>b.text()==='画框 B')).toBe(true)
  await w.find('[data-target-id="cone"]').trigger('click')
  expect(w.find('[data-box-id="cone"]').findAll('rect')).toHaveLength(5)
  await w.setProps({readOnly:true})
  expect(w.find('[data-box-id="cone"]').findAll('rect')).toHaveLength(1)
  expect(w.findAll('button').some(b=>b.text()==='画框 B')).toBe(false)
  expect(w.find('svg').classes()).toContain('panning')
  expect(w.emitted('change')).toBeUndefined()
 })
})
