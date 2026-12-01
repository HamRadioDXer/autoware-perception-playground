import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import ReportCard from '@/components/exp01/ReportCard.vue'
import { apiBlob } from '@/api/http'

vi.mock('@/api/http', () => ({ apiBlob: vi.fn() }))

beforeEach(() => {
  vi.mocked(apiBlob).mockResolvedValue(new Blob(['report'], { type: 'text/html' }))
  vi.spyOn(window, 'open').mockReturnValue(null)
  Object.defineProperty(URL, 'createObjectURL', { configurable: true, value: vi.fn(() => 'blob:results') })
  Object.defineProperty(URL, 'revokeObjectURL', { configurable: true, value: vi.fn() })
})
afterEach(() => { vi.clearAllMocks(); vi.restoreAllMocks() })

it('opens authenticated saved results before submission without submitting or starting a check', async () => {
  const wrapper = mount(ReportCard, { props: { report: null, submitted: false, sessionId: 8 } })
  expect(wrapper.text()).toContain('查看实验结果')
  expect(wrapper.text()).toContain('填写分析与结论')
  await wrapper.get('.results').trigger('click')
  await flushPromises()
  expect(apiBlob).toHaveBeenCalledExactlyOnceWith('/sessions/8/report-preview')
  expect(window.open).toHaveBeenCalledWith('blob:results', '_blank', 'noopener,noreferrer')
  expect(wrapper.get('a[download]').attributes('href')).toBe('/course-assets/EXP01-report-template.docx')
  wrapper.unmount()
})

it('uses the frozen report after submission and disables editing', async () => {
  const wrapper = mount(ReportCard, { props: { report: { id: 3, submission_id: 1, version: 2, status: 'READY', html_url: '/api/v1/reports/3/html', pdf_url: '/api/v1/reports/3/pdf' }, submitted: true, sessionId: 8 } })
  expect(wrapper.text()).toContain('查看正式结果报告')
  expect(wrapper.get('.edit').attributes('disabled')).toBeDefined()
  await wrapper.get('.results').trigger('click')
  await flushPromises()
  expect(apiBlob).toHaveBeenCalledExactlyOnceWith('/api/v1/reports/3/html')
  wrapper.unmount()
})

it('keeps EXP01 preview out of other experiments', () => {
  const wrapper = mount(ReportCard, { props: { report: null, submitted: false, sessionId: 8, experimentCode: 'EXP04' } })
  expect(wrapper.find('.results').exists()).toBe(false)
  expect(wrapper.find('a[download]').exists()).toBe(false)
  expect(wrapper.text()).toContain('在线填写')
  wrapper.unmount()
})
