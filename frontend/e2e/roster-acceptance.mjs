/** Explicit isolated QA only. Never point this fixture at a production platform. */
import { chromium,request,expect } from '@playwright/test'
import { mkdir,writeFile } from 'node:fs/promises'
import { spawnSync } from 'node:child_process'
import path from 'node:path'
const base=process.env.ROSTER_QA_URL
if(base!=='http://127.0.0.1:4175')throw new Error('Start the isolated roster QA API on 18081 and Vite on 4175 first')
const out=path.resolve('../docs/acceptance/roster-20261026/ui');await mkdir(out,{recursive:true})
const api=await request.newContext({baseURL:base})
const login=await api.post('/api/v1/auth/login',{data:{username:'admin',password:'Admin01!'}})
if(!login.ok())throw new Error('Isolated demonstration admin required')
const headers={Authorization:'Bearer '+(await login.json()).access_token}
const run=Date.now().toString().slice(-7)
const term=await (await api.post('/api/v1/admin/terms',{headers,data:{code:'UI-'+run,name:'界面验收模拟学期',is_current:true}})).json()
const browser=await chromium.launch({executablePath:process.env.PLAYWRIGHT_CHROME_PATH??'/usr/bin/google-chrome',headless:true})
const page=await browser.newPage({viewport:{width:1920,height:1080}})
const errors=[];page.on('pageerror',e=>errors.push(String(e)))
try{
 await page.goto(base+'/login')
 await page.getByPlaceholder('请输入学号或教师账号').fill('admin')
 await page.getByPlaceholder('请输入密码',{exact:true}).fill('Admin01!')
 await page.getByRole('button',{name:'进入平台',exact:true}).click()
 await page.waitForURL('**/teacher')
 await page.getByRole('button',{name:'学生与班级',exact:true}).click()
 await expect(page.getByRole('heading',{name:'学生与班级'})).toBeVisible()
 await page.getByRole('button',{name:'批量导入学生',exact:true}).click()
 await page.getByText('多个教学班',{exact:true}).click()
 await expect(page.locator('.roster-note')).toContainText('教学班编号')
 const csv='学号,姓名,教学班编号,教学班名称,行政班\n'+[0,1,2].map(i=>`UI${run}${i},界面模拟学生${i},UI01,界面教学一班,模拟行政班`).join('\n')
 await page.getByLabel('选择学生名单').setInputFiles({name:'ui-roster.csv',mimeType:'text/csv',buffer:Buffer.from(csv)})
 await page.getByRole('button',{name:'检查并预览名单',exact:true}).click()
 await expect(page.getByRole('button',{name:/确认导入：新建 3 个账号/})).toBeVisible()
 await page.getByRole('button',{name:/确认导入：新建 3 个账号/}).click()
 await expect(page.getByRole('button',{name:'下载初始账号清单',exact:true})).toBeVisible({timeout:20000})
 const batchId=page.url().split('/').at(-1)
 const downloaded=page.waitForEvent('download');await page.getByRole('button',{name:'下载初始账号清单',exact:true}).click();const download=await downloaded
 const stream=await download.createReadStream();const chunks=[];for await(const c of stream)chunks.push(c)
 const parsed=spawnSync('../.venv/bin/python',['-c',"import sys,io,json;from openpyxl import load_workbook;w=load_workbook(io.BytesIO(sys.stdin.buffer.read())).active;print(json.dumps([w['D2'].value,w['F2'].value]))"],{input:Buffer.concat(chunks),encoding:'utf8'})
 if(parsed.status!==0)throw new Error('Account spreadsheet not readable')
 const [username,password]=JSON.parse(parsed.stdout)
 await page.getByRole('button',{name:'返回学生与班级',exact:true}).click()
 await page.getByRole('tab',{name:'学生名单',exact:true}).click()
 for(const width of [1920,1366,768]){
  await page.setViewportSize({width,height:1080})
  await expect(page.getByText('界面模拟学生0',{exact:true})).toBeVisible()
  await expect(page.locator('.el-loading-mask:visible')).toHaveCount(0)
  await expect.poll(()=>page.evaluate(()=>document.documentElement.scrollWidth-window.innerWidth)).toBeLessThan(3)
  await page.screenshot({path:path.join(out,`roster-${width}.png`),fullPage:true})
  const overflow=await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth+2)
  if(overflow)throw new Error('Page overflows at '+width)
 }
 // Keep the browser form itself in the verification path, not just API login.
 await page.evaluate(()=>localStorage.clear());await page.goto(base+'/login')
 await page.getByPlaceholder('请输入学号或教师账号').fill(username);await page.getByPlaceholder('请输入密码',{exact:true}).fill(password)
 await page.getByRole('button',{name:'进入平台',exact:true}).click();await page.waitForURL('**/change-password')
 for(const width of [1920,1366,768]){
  await page.setViewportSize({width,height:900});await page.screenshot({path:path.join(out,`password-${width}.png`),fullPage:true})
 }
 await page.getByLabel('当前密码 / 初始密码').fill(password)
 await page.getByLabel('新密码',{exact:true}).fill('UiAcceptance123!')
 await page.getByLabel('再次输入新密码').fill('UiAcceptance123!')
 await page.getByRole('button',{name:'保存并进入平台',exact:true}).click();await page.waitForURL('**/student')
 await expect(page.getByText('界面教学一班',{exact:true})).toBeVisible()
 await page.getByLabel('进入实验1').click();await page.waitForURL('**/experiments/exp01/sessions/*')
 if(errors.length)throw new Error(errors.join('\n'))
 const proof={passed:true,synthetic_accounts:true,widths:[1920,1366,768],ui_import_and_download:true,first_change_and_experiment:true,batch_id:batchId,page_errors:errors}
 await writeFile(path.join(out,'verification.json'),JSON.stringify(proof,null,2));console.log(JSON.stringify(proof))
}catch(e){await page.screenshot({path:path.join(out,'failure.png'),fullPage:true});console.error(await page.locator('.roster-import-input').innerHTML().catch(()=>''));throw e}finally{await browser.close();await api.dispose()}
