import { expect, test } from '@playwright/test'
import { calibrationFixture } from '../tests/fixtures/calibration'

test('EXP04 student can review evidence, answer, submit a low-quality attempt and start a retry', async ({ page }) => {
  let submitted = false
  let answered = false
  const calibration = calibrationFixture(41)
  calibration.acceptance = { completed: true, passed: false, reasons: ['验证 RMS 超过课程阈值，可以提交本次成绩后补做'] }
  calibration.configuration = { model: 'pinhole-radtan', board: calibration.course.board, valid: true, evidence_id: 2, revision: 1 }
  calibration.datasets = [{ id: 'dataset-1', session_id: 41, name: '课堂单目数据', source: 'upload', status: 'IMPORTED', error: null, streams: [{ id: 'stream-1', name: '/camera/image_raw', msg_type: 'sensor_msgs/msg/Image', count: 240 }], summary: {}, created_at: '2026-09-24T00:00:00Z' }]
  calibration.selection = { dataset_id: 'dataset-1', frame_ids: Array.from({ length: 40 }, (_, index) => index), revision: 1 }
  calibration.latest_result = {
    id: 'calibrate-1', session_id: 41, dataset_id: 'dataset-1', kind: 'CALIBRATE', status: 'SUCCEEDED', revision: 1, created_at: '2026-09-24T00:00:00Z',
    result: { metrics: { training_rms: 0.9, validation_rms: 3.1, validation_p95: 5.2, training_count: 40, validation_count: 12, validation_total: 12, validation_success_ratio: 1, zones: 7, distances: ['near', 'far'], tilts: ['left', 'right'], integrity_valid: true }, parameters: { camera_model: 'pinhole', distortion_model: 'radtan', intrinsics: [1000, 1001, 960, 540], distortion_coeffs: [0.1, 0.2, 0, 0], resolution: [1920, 1080] }, artifacts: [] },
  }
  calibration.jobs = [calibration.latest_result]
  const user = { id: 1, username: 'student01', role: 'student', display_name: '学生测试', student_no: '20250001' }
  await page.addInitScript(() => localStorage.setItem('teaching-platform.access-token', 'e2e-student-fixture'))
  await page.route('**/api/v1/**', async route => {
    const request = route.request()
    const path = new URL(request.url()).pathname.replace('/api/v1', '')
    let body: unknown
    if (path === '/auth/me') body = user
    else if (path === '/sessions/41') body = { id: 41, experiment_code: 'EXP04', status: submitted ? 'REPORT_READY' : 'SUBMITTABLE', student_name: user.display_name, submission_id: submitted ? 8 : null, final_score: submitted ? 70 : null, steps: calibration.course.steps.map(step => ({ step_code: step.code, status: step.code === 'submit' && !submitted ? 'PENDING' : 'COMPLETED' })) }
    else if (path === '/sessions/41/calibration') body = calibration
    else if (path === '/sessions/41/answers') {
      if (request.method() === 'PUT') { expect(request.postDataJSON()).toEqual({ answers: [{ question_id: 'holdout', answer_text: 'a' }, { question_id: 'analysis', answer_text: '增加边缘位置与倾斜视角，改善验证误差。' }] }); answered = true }
      body = answered ? [{ question_id: 'holdout', answer_text: 'a' }, { question_id: 'analysis', answer_text: '增加边缘位置与倾斜视角，改善验证误差。' }] : []
    } else if (path === '/sessions/41/score-preview') body = { total_score: 70, max_score: 100, can_submit: answered && !submitted, blocking_reasons: answered ? [] : ['必答题尚未完成'], items: [{ id: 'validation', code: 'validation', name: '独立验证质量', score: 0, max_score: 20, passed: false, reason: '验证 RMS 3.1 px，高于 2 px 阈值', evidence_ids: [14] }] }
    else if (path === '/sessions/41/submit') { submitted = true; body = { id: 8, session_id: 41, auto_score: 70, status: 'REPORT_READY' } }
    else if (path === '/submissions/8/report') body = { id: 9, submission_id: 8, version: 1, status: 'READY', generated_at: '2026-09-24T00:00:00Z' }
    else if (path === '/sessions/41/calibration/retry') body = { id: 42, experiment_code: 'EXP04', status: 'READY' }
    else if (path === '/sessions/42') body = { id: 42, experiment_code: 'EXP04', status: 'READY', steps: [] }
    else if (path === '/sessions/42/calibration') body = calibrationFixture(42)
    else if (path === '/sessions/42/answers') body = []
    else if (path === '/sessions/42/score-preview') body = { total_score: 0, max_score: 100, can_submit: false, blocking_reasons: ['等待操作'], items: [] }
    else { await route.fulfill({ status: 404, json: { message: `Unexpected test request ${path}` } }); return }
    await route.fulfill({ json: body })
  })
  await page.goto('/experiments/exp04/sessions/41')
  await expect(page.getByRole('heading', { name: '单目相机标定试验', exact: true })).toBeVisible()
  await expect(page.getByText('验收未通过', { exact: true })).toBeVisible()
  await expect(page.getByText('3.100', { exact: false }).first()).toBeVisible()
  await expect(page.getByRole('button', { name: '提交实验并生成报告' })).toBeDisabled()
  await expect(page.getByRole('link', { name: /报告模板下载/ })).toHaveCount(0)
  await page.getByRole('radio', { name: '独立检验标定质量' }).check()
  await page.getByRole('textbox', { name: '说明下一次如何补采。' }).fill('增加边缘位置与倾斜视角，改善验证误差。')
  await page.getByRole('button', { name: '保存答案并更新评分' }).click()
  await expect(page.getByRole('button', { name: '提交实验并生成报告' })).toBeEnabled()
  await page.evaluate(() => window.scrollTo(0, 0))
  await page.screenshot({ path: 'test-results/exp04-student-reviewed.png', fullPage: true })
  const horizontalOverflow = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth)
  expect(horizontalOverflow).toBe(false)
  await page.getByRole('button', { name: '提交实验并生成报告' }).click()
  await expect(page.getByRole('heading', { name: '本次实验已提交' })).toBeVisible()
  await expect(page.getByRole('radio', { name: '独立检验标定质量' })).toBeDisabled()
  await page.getByRole('button', { name: '开始补做', exact: true }).click()
  await expect(page).toHaveURL(/\/exp04\/sessions\/42$/)
  await expect(page.getByText('尚未完成验收', { exact: true })).toBeVisible()
})

test('EXP04 teacher detail displays calibration evidence and readable answers without EXP01 sensors', async ({ page }) => {
  const calibration = calibrationFixture(41)
  calibration.acceptance = { completed: true, passed: true, reasons: [] }
  const score = { total_score: 94, max_score: 100, can_submit: true, blocking_reasons: [], items: [] }
  const detail = {
    session: { id: 41, experiment_code: 'EXP04', status: 'REPORT_READY', student_name: '标定学生', student_no: '20250001', final_score: 94 },
    calibration, steps: calibration.course.steps.map(step => ({ step_code: step.code, status: 'COMPLETED' })),
    score, evidences: [], logs: [], captures: [], sensors: { sensors: [], stale: true }, topology: { nodes: [], links: [] },
    answers: [{ question_id: 'holdout', answer_text: 'a' }, { question_id: 'analysis', answer_text: '补拍远近与边缘视角。' }],
    submission: { id: 8, session_id: 41, auto_score: 94, final_score: 94, status: 'REPORT_READY', snapshot_sha256: 'fixture-hash' },
    report: { id: 9, submission_id: 8, version: 1, status: 'READY' },
  }
  await page.addInitScript(() => localStorage.setItem('teaching-platform.access-token', 'e2e-teacher-fixture'))
  await page.route('**/api/v1/**', async route => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/auth/me')) await route.fulfill({ json: { id: 2, username: 'teacher01', role: 'teacher', display_name: '教师' } })
    else if (path.endsWith('/teacher/sessions/41')) await route.fulfill({ json: detail })
    else await route.fulfill({ status: 404, json: { message: 'Unexpected test request' } })
  })
  await page.goto('/teacher/sessions/41')
  await expect(page.getByRole('heading', { name: '标定配置', exact: true })).toBeVisible()
  await expect(page.locator('.device-grid')).toHaveCount(0)
  await expect(page.locator('.capture-review')).toHaveCount(0)
  await expect(page.locator('.answer-review')).toContainText('独立检验标定质量')
  await expect(page.locator('.answer-review')).toContainText('补拍远近与边缘视角。')
  await expect(page.getByRole('button', { name: '复核成绩', exact: true })).toBeEnabled()
  await page.getByRole('button', { name: '复核成绩', exact: true }).click()
  await expect(page.getByRole('dialog', { name: '教师复核成绩' })).toBeVisible()
})
