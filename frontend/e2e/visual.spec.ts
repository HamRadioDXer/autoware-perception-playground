import { expect, test } from '@playwright/test'

const pages = [
  ['login', '/login'],
  ['student-home', '/showcase/student'],
  ['experiment-01', '/showcase/experiments/exp01'],
  ['teacher-home', '/showcase/teacher'],
  ['teacher-student-detail', '/showcase/teacher/sessions/demo'],
] as const

for (const [name, path] of pages) {
  test(`${name} matches the 1672x941 acceptance layout`, async ({ page }) => {
    await page.goto(path, { waitUntil: 'networkidle' })
    await page.addStyleTag({
      content: `
        .clock-indicator { visibility: hidden !important; }
        *, *::before, *::after { caret-color: transparent !important; }
      `,
    })
    await expect(page).toHaveScreenshot(`${name}-1672x941.png`, { fullPage: false })
  })
}

test('experiment page separates the full-width vehicle, previews and workspace', async ({ page }) => {
  await page.goto('/showcase/experiments/exp01', { waitUntil: 'networkidle' })
  await expect(page.locator('.experiment-sidebar')).toHaveCount(0)
  await expect(page.locator('.score-ribbon')).toBeInViewport()
  await expect(page.locator('.topology-card')).toBeInViewport()
  const topology = await page.locator('.topology-card').boundingBox()
  const cameras = await page.locator('.camera-section').boundingBox()
  expect(topology).not.toBeNull()
  expect(cameras).not.toBeNull()
  expect(cameras!.y).toBeGreaterThan(topology!.y + topology!.height)
  expect(Math.abs(cameras!.width - topology!.width)).toBeLessThan(2)
  const pageMetrics = await page.evaluate(() => ({
    hasHorizontalOverflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
    hasVerticalScroll: document.documentElement.scrollHeight > document.documentElement.clientHeight,
  }))
  expect(pageMetrics.hasHorizontalOverflow).toBe(false)
  expect(pageMetrics.hasVerticalScroll).toBe(true)
  await page.getByRole('button', { name: '继续实验', exact: true }).click()
  await expect(page.locator('.operation-panel')).toBeInViewport()
  for (const [label, id] of [['安装检查', 'installation'], ['通信检查', 'connectivity'], ['同步与配置', 'time_sync'], ['数据采集', 'capture']]) {
    await page.locator('.step-button').filter({ hasText: label }).click()
    await expect(page.locator(`#step-${id}`)).toBeVisible()
    await expect(page.locator('.step-workspace > section:visible')).toHaveCount(1)
  }
  const duration = page.getByRole('radio', { name: '20 秒', exact: true })
  await page.locator('.el-radio-button').filter({ hasText: '20 秒' }).click()
  await expect(duration).toBeChecked()
  await page.locator('.step-button').filter({ hasText: '安装检查' }).click()
  await page.locator('.step-button').filter({ hasText: '数据采集' }).click()
  await expect(duration).toBeChecked()
  await page.locator('.bottom-grid').scrollIntoViewIfNeeded()
  await expect(page.locator('.bottom-grid')).toBeInViewport()
})

test('score details and completion diagnostics remain available from the header', async ({ page }) => {
  await page.goto('/showcase/experiments/exp01', { waitUntil: 'networkidle' })
  await page.getByRole('button', { name: '评分明细' }).click()
  await expect(page.locator('.score-drawer')).toBeVisible()
  await expect(page.locator('.score-drawer .score-card')).toContainText('考核评分')
  await page.keyboard.press('Escape')
  await expect(page.locator('.score-drawer')).not.toBeVisible()
  await page.getByRole('button', { name: '验证完成度', exact: true }).click()
  const drawer = page.locator('.completion-drawer')
  await expect(drawer).toBeVisible()
  await expect(drawer.getByText('已完成 1/4 个实验步骤')).toBeVisible()
  await expect(drawer.getByText('逐项说明未完成原因')).toBeVisible()
  await expect(drawer.getByText('当前步骤正在执行或等待后端确认，请稍后重新验证。')).toBeVisible()
})

for (const viewport of [
  { width: 1366, height: 768 },
  { width: 1920, height: 1080 },
  { width: 768, height: 1024 },
]) {
  test(`experiment remains usable at ${viewport.width}x${viewport.height}`, async ({ page }) => {
    await page.setViewportSize(viewport)
    await page.goto('/showcase/experiments/exp01', { waitUntil: 'networkidle' })
    await expect(page.locator('.score-ribbon')).toBeVisible()
    await expect(page.locator('.topology-card')).toBeVisible()
    await expect(page.locator('.camera-section')).toBeVisible()
    await expect(page.locator('.operation-panel')).toBeVisible()
    const bodyOverflow = await page.evaluate(() => document.body.scrollWidth > document.body.clientWidth)
    expect(bodyOverflow).toBe(false)
    await page.screenshot({ path: `test-results/exp01-layout-${viewport.width}.png`, fullPage: true })
    await page.locator('.step-button').filter({ hasText: '通信检查' }).click()
    await expect(page.locator('#step-connectivity')).toBeVisible()
    const table = await page.locator('#step-connectivity').boundingBox()
    expect(table!.width).toBeGreaterThan(viewport.width * 0.85)
    for (const [label, id] of [['安装检查', 'installation'], ['同步与配置', 'time_sync'], ['数据采集', 'capture']]) {
      await page.locator('.step-button').filter({ hasText: label }).click()
      await expect(page.locator(`#step-${id}`)).toBeVisible()
      await page.locator(`#step-${id}`).screenshot({ path: `test-results/exp01-${id}-${viewport.width}.png` })
    }
  })
}
