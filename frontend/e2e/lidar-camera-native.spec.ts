import {expect,test} from '@playwright/test'
import fs from 'node:fs'
const realApi=process.env.EXP05_NATIVE_REAL_API
test('actual Orin camera: one raw photo and only point clouds in bag, no intrinsic invented',async({page,request},testInfo)=>{
  test.skip(!realApi,'Requires an isolated test account using the physical Orin sensors')
  test.setTimeout(90_000)
  const login=await(await request.post(realApi+'/api/v1/auth/login',{data:{username:'student01',password:'Student01!'}})).json()
  const headers={Authorization:`Bearer ${login.access_token}`}
  const session=await(await request.post(realApi+'/api/v1/experiments/EXP05/sessions',{headers,data:{}})).json()
  const base=realApi+`/api/v1/sessions/${session.id}/lidar-camera`
  await page.addInitScript(t=>localStorage.setItem('teaching-platform.access-token',t),login.access_token)
  await page.goto(`/experiments/exp05/sessions/${session.id}`)
  await expect(page.getByRole('button',{name:'使用此内参，进入采集'})).toBeDisabled()
  await page.getByRole('button',{name:'先拍照与采集点云 →'}).click()
  await page.getByLabel('拍摄相机',{exact:true}).selectOption('camera0')
  await expect(page.getByRole('img',{name:'现场取景预览'})).toBeVisible({timeout:15_000})
  await page.getByRole('button',{name:'拍摄 1 张原图并采集点云'}).click()
  await expect(page.locator('.scene-viewer img')).toBeVisible({timeout:40_000})
  let state=await(await request.get(base,{headers})).json()
  const capture=state.jobs.find((j:{kind:string;status:string})=>j.kind==='LC_CAPTURE'&&j.status==='SUCCEEDED')
  expect(capture.result.frame_count).toBe(1)
  expect(capture.result.snapshot.width).toBe(1920);expect(capture.result.snapshot.height).toBe(1080)
  expect(capture.result.snapshot.camera_id).toBe('camera0')
  expect(state.datasets[0].streams).toHaveLength(1)
  expect(state.datasets[0].streams[0].msg_type).toBe('sensor_msgs/msg/PointCloud2')
  expect(state.datasets[0].streams[0].count).toBeGreaterThanOrEqual(25)
  await page.getByText('下载本次采集',{exact:true}).click()
  for(const id of ['raw_image','bag','metadata'])expect((await request.get(`${base}/jobs/${capture.id}/artifacts/${id}`,{headers})).ok()).toBe(true)
  await expect(page.getByRole('button',{name:'检测标定板',exact:true})).toBeDisabled()
  await page.reload()
  await page.getByRole('button',{name:'先拍照与采集点云 →'}).click()
  await expect(page.locator('.scene-viewer img')).toBeVisible()
  state=await(await request.get(base,{headers})).json()
  expect(state.jobs.filter((j:{kind:string})=>j.kind==='LC_CAPTURE')).toHaveLength(1)
  for(const width of [1920,1366,768]){
    await page.setViewportSize({width,height:width===768?1024:1080})
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=document.documentElement.clientWidth)).toBe(true)
    await page.screenshot({path:testInfo.outputPath(`native-${width}.png`),fullPage:true})
  }
  fs.writeFileSync(testInfo.outputPath('native-capture.json'),JSON.stringify({synthetic:false,scope:'real camera 0 and RoboSense; isolated test account, no intrinsic/calibration fabricated',session_id:session.id,capture:capture.result,dataset:state.datasets[0]},null,2))
})
