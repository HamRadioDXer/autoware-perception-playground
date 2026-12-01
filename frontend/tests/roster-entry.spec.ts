import { mount,flushPromises } from '@vue/test-utils'
import { afterEach,beforeEach,describe,it,expect,vi } from 'vitest'
import StudentHomeView from '@/views/StudentHomeView.vue'
import ChangePasswordView from '@/views/ChangePasswordView.vue'
import { rosterApi } from '@/api/roster'
import { sessionsApi } from '@/api/sessions'
import { useAuthStore } from '@/stores/auth'
import { authApi } from '@/api/auth'
import { createPinia,setActivePinia } from 'pinia'
const { push,replace }=vi.hoisted(()=>({push:vi.fn(),replace:vi.fn()}))
vi.mock('vue-router',()=>({useRouter:()=>({push,replace})}))
vi.mock('@/api/roster',()=>({rosterApi:{mine:vi.fn()}}))
vi.mock('@/api/sessions',()=>({sessionsApi:{listMine:vi.fn(),createOrResume:vi.fn()}}))
const wrappers:ReturnType<typeof mount>[]=[]
const enrollment={enrollment_id:20,teaching_class_id:10,class_code:'A',class_name:'教学一班',term_id:2,term_code:'2026',term_name:'2026 秋',active:true,archived:false,is_current:true}
beforeEach(()=>{vi.clearAllMocks();localStorage.clear();setActivePinia(createPinia())})
afterEach(()=>wrappers.splice(0).forEach(w=>w.unmount()))
describe('teaching class and password entry',()=>{
 it('starts the current class rather than resuming an old-term experiment',async()=>{
  vi.mocked(rosterApi.mine).mockResolvedValue({managed:true,items:[enrollment]})
  vi.mocked(sessionsApi.listMine).mockResolvedValue([{id:1,experiment_code:'EXP01',status:'RUNNING',enrollment_id:1}])
  vi.mocked(sessionsApi.createOrResume).mockResolvedValue({id:2,experiment_code:'EXP01',status:'READY',enrollment_id:20})
  const w=mount(StudentHomeView);wrappers.push(w);await flushPromises()
  expect(w.text()).toContain('教学一班');expect(w.text()).toContain('2026 秋')
  await w.get('[aria-label="进入实验1"]').trigger('click');await flushPromises()
  expect(sessionsApi.createOrResume).toHaveBeenCalledWith('EXP01',20)
  expect(push).toHaveBeenCalledWith({name:'experiment-exp01',params:{sessionId:2}})
 })
 it('requires administrator enrollment before managed students create experiments',async()=>{
  vi.mocked(rosterApi.mine).mockResolvedValue({managed:true,items:[]});vi.mocked(sessionsApi.listMine).mockResolvedValue([])
  const w=mount(StudentHomeView);wrappers.push(w);await flushPromises()
  expect(w.get('[aria-label="进入实验1"]').attributes('disabled')).toBeDefined()
 })
 it('validates confirmation and replaces the initial credential after password change',async()=>{
  const auth=useAuthStore();auth.user={id:2,username:'001',display_name:'学生',role:'student',must_change_password:true}
  vi.spyOn(authApi,'changePassword').mockResolvedValue({access_token:'new-token',token_type:'bearer',user:{...auth.user,must_change_password:false}})
  const w=mount(ChangePasswordView);wrappers.push(w)
  const inputs=w.findAll('input');await inputs[0]!.setValue('Initial123');await inputs[1]!.setValue('Changed123');await inputs[2]!.setValue('Mismatch')
  await w.get('form').trigger('submit');expect(w.text()).toContain('两次输入的新密码不一致');expect(authApi.changePassword).not.toHaveBeenCalled()
  await inputs[2]!.setValue('Changed123');await w.get('form').trigger('submit');await flushPromises()
  expect(authApi.changePassword).toHaveBeenCalledWith('Initial123','Changed123');expect(auth.token).toBe('new-token');expect(replace).toHaveBeenCalledWith('/student')
 })
})
