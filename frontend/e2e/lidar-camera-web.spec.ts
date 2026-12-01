import { expect, test } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'

const realApi = process.env.EXP05_WEB_REAL_API
const fixtures = path.resolve('../tmp/exp05-web-20261030/fixtures')

test('EXP05 browser upload → actual Orin detection → fixed validation → answer and submit', async ({ page, request }, testInfo) => {
  test.skip(!realApi, 'Run explicitly against an isolated EXP05 acceptance API, never the classroom database.')
  test.setTimeout(360_000)
  const errors: string[] = [], desktopRequests: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  page.on('request', req => { if (/\/lidar-camera\/workbench/.test(req.url())) desktopRequests.push(req.url()) })
  await page.goto('/login')
  await page.getByPlaceholder('请输入学号或教师账号').fill('student01')
  await page.getByPlaceholder('请输入密码', {exact:true}).fill('Student01!')
  const loginPromise = page.waitForResponse(response => response.url().endsWith('/auth/login'))
  await page.getByRole('button', {name:'进入平台'}).click()
  const login = await (await loginPromise).json()
  expect(login.access_token).toBeTruthy()
  const headers = {Authorization:`Bearer ${login.access_token}`}
  const created = await request.post(realApi+'/api/v1/experiments/EXP05/sessions', {headers,data:{}})
  expect(created.ok()).toBeTruthy()
  const session = await created.json(), base = `${realApi}/api/v1/sessions/${session.id}`
  await page.goto(`/experiments/exp05/sessions/${session.id}`)
  await expect(page.getByRole('navigation',{name:'标定实验步骤'})).toHaveCount(1)
  await expect(page.getByText(/等待在工作台|打开标定工作台/)).toHaveCount(0)
  await page.getByRole('navigation',{name:'标定实验步骤'}).getByRole('button',{name:/参数确认/}).click()
  await page.getByRole('button',{name:/确认参数，下一步|确认配置并进入数据准备/}).click()
  await expect(page.getByRole('navigation',{name:'标定实验步骤'}).getByRole('button',{name:/参数确认/})).toContainText('完成')
  await expect(page.getByRole('heading',{name:'求解场景 A',exact:true})).toBeVisible()
  for (const width of [1920,1366,768]) {
    await page.setViewportSize({width,height:width===768?1024:1080})
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=document.documentElement.clientWidth)).toBe(true)
    await expect(page.getByRole('button',{name:'选择 Bag 文件',exact:true})).toBeVisible()
    await page.screenshot({path:testInfo.outputPath(`data-${width}.png`),fullPage:true})
  }
  await page.setViewportSize({width:1920,height:1080})
  for (const role of ['train','validation']) {
    if (role === 'validation') await page.getByRole('button',{name:'下一步：准备验证场景 B →'}).click()
    const files = fs.readdirSync(path.join(fixtures,role)).filter(name=>/\.(yaml|db3|mcap)$/.test(name)).map(name=>path.join(fixtures,role,name))
    await page.locator('input[aria-label="上传标定 Bag 文件"]').setInputFiles(files)
    await expect(page.getByLabel('点云话题',{exact:true})).toBeVisible({timeout:90_000})
    await expect(page.getByLabel('点云话题',{exact:true})).not.toHaveValue('')
    await expect(page.getByLabel('图像来源',{exact:true})).not.toHaveValue('')
    await page.getByLabel('结束时间',{exact:true}).fill('3')
    await page.getByRole('button',{name:'检测当前场景',exact:true}).click()
    await expect(page.getByRole('button',{name:'重新检测当前场景',exact:true})).toBeEnabled({timeout:120_000})
    await expect(page.locator('.scene-viewer img')).toBeVisible({timeout:20_000})
    await expect(page.locator('.scene-viewer .cloud-view canvas')).toBeVisible({timeout:20_000})
    await page.screenshot({path:testInfo.outputPath(`${role}-detected.png`),fullPage:true})
  }
  await page.getByRole('button',{name:'两组已就绪，进入标定 →'}).click()
  await page.getByRole('button',{name:'开始标定与独立验证',exact:true}).click()
  await expect(page.getByText('✓ 独立验证通过',{exact:true})).toBeVisible({timeout:120_000})
  await expect(page.locator('.scene-viewer img')).toBeVisible()
  await page.getByRole('button',{name:'手动微调观察',exact:true}).click()
  await page.locator('.manual-grid input').first().fill('0.05')
  await expect(page.locator('canvas[aria-label$="手动投影"]')).toBeVisible()
  await page.screenshot({path:testInfo.outputPath('manual-projection.png'),fullPage:true})
  await page.getByRole('button',{name:'查看结果并答题提交 →'}).click()
  await expect(page.getByRole('heading',{name:'本次标定结果'})).toBeVisible()
  for (const choice of ['雷达坐标到相机光学坐标的刚体变换','米','防止不同时刻的点云累积成不同板位','不能，还需要独立数据和量化误差','固定外参和内参，只检测并计算残差']) await page.getByRole('radio',{name:choice,exact:true}).check()
  await page.getByRole('button',{name:'保存答案并更新评分'}).click()
  await expect(page.getByRole('button',{name:'提交实验并生成报告'})).toBeEnabled()
  await page.getByRole('button',{name:'提交实验并生成报告'}).click()
  await expect(page.getByRole('heading',{name:'提交已完成',exact:true})).toBeVisible({timeout:60_000})
  const final = await (await request.get(base+'/lidar-camera',{headers})).json(), finalSession = await (await request.get(base,{headers})).json()
  fs.writeFileSync(testInfo.outputPath('acceptance.json'),JSON.stringify({scope:'known-transform generated regression fixture; actual Orin C++ FAST-Calib2; browser-driven operations',synthetic:true,session_id:session.id,acceptance:final.acceptance,metrics:final.latest_result.result.metrics,score:final.score,submission_id:finalSession.submission_id,desktop_requests:desktopRequests,page_errors:errors},null,2))
  expect(final.acceptance.completed).toBe(true);expect(finalSession.submission_id).toBeTruthy();expect(desktopRequests).toEqual([]);expect(errors).toEqual([])
  await page.screenshot({path:testInfo.outputPath('submitted.png'),fullPage:true})
})

test('EXP05 saved result restores in the browser at desktop and tablet widths', async ({ page, request }, testInfo) => {
  test.skip(!realApi, 'Requires the preceding isolated real-run acceptance.')
  const login = await (await request.post(realApi+'/api/v1/auth/login',{data:{username:'student01',password:'Student01!'}})).json()
  await page.addInitScript(token=>localStorage.setItem('teaching-platform.access-token',token),login.access_token)
  await page.goto('/experiments/exp05/sessions/1')
  await expect(page.getByRole('heading',{name:'提交已完成',exact:true})).toBeVisible()
  await page.getByRole('navigation',{name:'标定实验步骤'}).getByRole('button',{name:/标定与验证/}).click()
  await expect(page.getByRole('button',{name:'重新标定与验证',exact:true})).toBeDisabled()
  await expect(page.locator('.scene-viewer img')).toBeVisible()
  for (const viewport of [{width:1920,height:1080},{width:1366,height:768},{width:768,height:1024}]) {
    await page.setViewportSize(viewport)
    await page.getByRole('button',{name:'适应点云',exact:true}).click()
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=document.documentElement.clientWidth)).toBe(true)
    await expect(page.locator('.cloud-pane canvas')).toBeVisible()
    await expect(page.locator('.image-view img')).toBeVisible()
    await page.screenshot({path:testInfo.outputPath(`restored-${viewport.width}.png`),fullPage:true})
  }
})
