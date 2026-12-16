import { expect, test } from '@playwright/test'
import zlib from 'node:zlib'

function crc32(buffer: Buffer) {
  let crc = 0xffffffff
  for (const byte of buffer) {
    crc ^= byte
    for (let i = 0; i < 8; i++) crc = (crc >>> 1) ^ ((crc & 1) ? 0xedb88320 : 0)
  }
  return (crc ^ 0xffffffff) >>> 0
}
function chunk(type: string, data: Buffer) {
  const label = Buffer.from(type), size = Buffer.alloc(4), crc = Buffer.alloc(4)
  size.writeUInt32BE(data.length); crc.writeUInt32BE(crc32(Buffer.concat([label, data])))
  return Buffer.concat([size, label, data, crc])
}
function samplePng() {
  const width = 180, height = 120, header = Buffer.alloc(13)
  header.writeUInt32BE(width, 0); header.writeUInt32BE(height, 4); header[8] = 8; header[9] = 2
  const pixels = Buffer.alloc((width * 3 + 1) * height)
  for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) {
    const offset = y * (width * 3 + 1) + 1 + x * 3
    const color = y > height - x * 0.6 ? [75, 140, 90] : [150, 200, 220]
    color.forEach((value, i) => pixels[offset + i] = value)
  }
  return Buffer.concat([Buffer.from([137,80,78,71,13,10,26,10]), chunk('IHDR', header), chunk('IDAT', zlib.deflateSync(pixels)), chunk('IEND', Buffer.alloc(0))])
}

test.beforeEach(async ({page}) => {
  await page.goto('/')
  await expect(page.locator('.upload-zone')).toBeEnabled()
})

test('真实上传、处理、对比、下载、清除记录与删除文件', async ({page}) => {
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  await page.getByLabel('上传照片', {exact: true}).setInputFiles({name: 'landscape.png', mimeType: 'image/png', buffer: samplePng()})
  await expect(page.getByText('照片已就绪')).toBeVisible()
  await page.getByRole('button', {name: '仅增强', exact: true}).click()
  await page.getByRole('button', {name: '开始创作'}).click()
  const downloadButton = page.getByRole('button', {name: '下载 PNG'})
  await expect(downloadButton).toBeEnabled({timeout: 30_000})
  await expect(page.getByAltText('当前任务原图')).toBeVisible()
  await expect(page.getByAltText('动漫化或增强结果')).toBeVisible()
  await page.getByRole('button', {name: '局部放大', exact: true}).click()
  await page.getByRole('group', {name: '局部放大倍数'}).getByRole('button', {name: '4×'}).click()
  const originalDetail = page.getByLabel('原图局部', {exact: true})
  const resultDetail = page.getByLabel('处理结果局部', {exact: true})
  await originalDetail.focus()
  await originalDetail.press('ArrowRight')
  await expect(originalDetail.locator('img')).toHaveCSS('object-position', '55% 50%')
  await expect(resultDetail.locator('img')).toHaveCSS('object-position', '55% 50%')
  await page.getByRole('button', {name: '回到中心'}).click()
  await expect(resultDetail.locator('img')).toHaveCSS('object-position', '50% 50%')
  await page.getByRole('button', {name: '滑动', exact: true}).click()
  await page.getByLabel('原图与结果分界位置').focus()
  await page.getByLabel('原图与结果分界位置').press('Home')
  await page.getByLabel('原图与结果分界位置').press('ArrowRight')
  const downloading = page.waitForEvent('download')
  await downloadButton.click()
  expect((await downloading).suggestedFilename()).toMatch(/^manxiang-.*\.png$/)
  await page.getByRole('button', {name: '清除记录', exact: true}).click()
  await page.getByRole('dialog').getByRole('button', {name: '确认', exact: true}).click()
  await expect(page.locator('.history-card')).toHaveCount(0)
  await expect(downloadButton).toBeEnabled()
  await page.getByRole('button', {name: '删除当前任务及文件'}).click()
  await page.getByRole('dialog').getByRole('button', {name: '确认', exact: true}).click()
  await expect(page.getByText('一张照片，无限灵感')).toBeVisible()
  expect(errors).toEqual([])
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
})

test('增强模式与上传异常可恢复', async ({page}) => {
  await page.getByLabel('上传照片', {exact: true}).setInputFiles({name: 'bad.png', mimeType: 'image/png', buffer: Buffer.from('not an image')})
  await expect(page.getByRole('alert')).toContainText('JPEG')
  await page.getByLabel('上传照片', {exact: true}).setInputFiles({name: 'photo.png', mimeType: 'image/png', buffer: samplePng()})
  await page.getByRole('button', {name: '仅增强', exact: true}).click()
  await expect(page.locator('.enhance-controls')).toBeVisible()
  await page.getByRole('button', {name: '开始创作'}).click()
  await expect(page.getByRole('button', {name: '下载 PNG'})).toBeEnabled({timeout: 30_000})
  await page.getByRole('button', {name: '删除当前任务及文件'}).click()
  await page.getByRole('dialog').getByRole('button', {name: '确认', exact: true}).click()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
})

test('老照片清晰化输出两倍尺寸并可下载', async ({page}) => {
  const health = await (await page.request.get('/api/health')).json()
  test.skip(!health.capabilities.restoration, '当前环境未安装清晰化模型')
  await page.getByLabel('上传照片', {exact: true}).setInputFiles({name: 'old-photo.png', mimeType: 'image/png', buffer: samplePng()})
  await page.getByRole('button', {name: '老照片清晰化', exact: true}).click()
  await expect(page.locator('.enhance-controls')).toHaveCount(0)
  await expect(page.locator('.style-options')).toHaveCount(0)
  await page.getByRole('button', {name: '开始创作'}).click()
  await expect(page.getByRole('button', {name: '下载 PNG'})).toBeEnabled({timeout: 30_000})
  await expect(page.locator('.result-footer')).toContainText('360 × 240')
  const result = await page.locator('.side-comparison figure').last().locator('img').evaluate((img: HTMLImageElement) => ({width: img.naturalWidth, height: img.naturalHeight}))
  expect(result).toEqual({width: 360, height: 240})
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
})

test('连续动作默认 5 秒，结果可暂停，切换历史和减少动态偏好均生效', async ({page}) => {
  // Use the real preset catalog and a browser-generated clip so the UI test also runs without CUDA.
  await page.route('/api/health', route => route.fulfill({json: {
    capabilities: {video: true, restoration: false}, resource_policy: {auto_cleanup: false},
  }}))
  await page.emulateMedia({reducedMotion: 'no-preference'})
  await page.reload()
  await page.getByRole('button', {name: '老照片动态化', exact: true}).click()
  const revive = page.getByRole('button', {name: '老照片复活', exact: true})
  const glance = page.getByRole('button', {name: '回眸一笑', exact: true})
  await expect(revive).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByRole('button', {name: '5 秒', exact: true})).toHaveAttribute('aria-pressed', 'true')
  const intensity = page.getByRole('group', {name: '动作强度'})
  await expect(intensity.getByRole('button', {name: '自然', exact: true})).toHaveAttribute('aria-pressed', 'true')
  await intensity.getByRole('button', {name: '轻柔', exact: true}).click()
  await expect(page.getByRole('group', {name: '基础动作'}).getByRole('button')).toHaveCount(3)
  const result = await page.evaluate(async () => {
    const canvas = document.createElement('canvas'), ctx = canvas.getContext('2d')!
    const stream = canvas.captureStream(15), recorder = new MediaRecorder(stream, {mimeType: 'video/webm'})
    const blob = new Promise<Blob>(resolve => { recorder.ondataavailable = event => resolve(event.data) })
    recorder.start()
    for (let i = 0; i < 6; i++) {
      ctx.fillRect(i * 10, 0, 10, 10)
      await new Promise(resolve => setTimeout(resolve, 80))
    }
    recorder.stop()
    stream.getTracks().forEach(track => track.stop())
    return URL.createObjectURL(await blob)
  })
  const original = 'data:image/png;base64,' + samplePng().toString('base64')
  const task = {mode: 'video', task_id: 'old', image_id: 'source', status: 'succeeded',
    motion_preset: 'blink', original_url: original, poster_url: original, result_url: result,
    created_at: new Date().toISOString(), width: 180, height: 120, duration_seconds: 4}
  const history = [task]
  await page.route('/api/tasks', route => route.fulfill({json: {items: history}}))
  await page.route('/api/video-tasks/*', route => {
    const id = route.request().url().split('/').pop()
    return route.fulfill({json: history.find(item => item.task_id === id)})
  })
  await page.route('/api/video-tasks', route => {
    const data = route.request().postDataJSON()
    const next = {...task, task_id: data.motion_preset, ...data}
    history.unshift(next)
    return route.fulfill({json: {...next, status: 'queued', result_url: null}})
  })
  await page.getByLabel('上传照片', {exact: true}).setInputFiles({name: 'portrait.png', mimeType: 'image/png', buffer: samplePng()})
  const submit = page.getByRole('button', {name: '生成动态视频', exact: true})
  await submit.click()
  await expect(page.getByText('正在排队，稍等片刻')).toBeVisible()
  const video = page.getByLabel('生成的动态视频')
  await expect(video).toHaveJSProperty('muted', true)
  await expect(video).toHaveJSProperty('loop', true)
  await expect(video).toHaveJSProperty('paused', false)
  expect(history[0]).toMatchObject({motion_preset: 'revive', duration_seconds: 5, motion_intensity: 'gentle'})
  await video.evaluate((v: HTMLVideoElement) => v.pause())
  await expect(video).toHaveJSProperty('paused', true)
  await glance.click()
  await intensity.getByRole('button', {name: '鲜明', exact: true}).click()
  await submit.click()
  await expect(page.locator('.video-comparison')).toContainText('回眸一笑')
  await expect(video).toHaveJSProperty('paused', false)
  await page.emulateMedia({reducedMotion: 'reduce'})
  await expect(video).toHaveJSProperty('paused', true)
  await page.locator('.history-card').filter({hasText: '老照片复活'}).click()
  await expect(intensity.getByRole('button', {name: '轻柔', exact: true})).toHaveAttribute('aria-pressed', 'true')
  await page.locator('.history-card').filter({hasText: '自然眨眼'}).click()
  await expect(page.getByRole('button', {name: '自然眨眼', exact: true})).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByRole('button', {name: '4 秒', exact: true})).toHaveAttribute('aria-pressed', 'true')
  await expect(intensity.getByRole('button', {name: '自然', exact: true})).toHaveAttribute('aria-pressed', 'true')
  await expect(page.locator('video')).toHaveCount(1)
  await expect(video).toHaveJSProperty('autoplay', false)
  await expect(video).toHaveJSProperty('loop', false)
  await expect(video).toHaveJSProperty('paused', true)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
})
