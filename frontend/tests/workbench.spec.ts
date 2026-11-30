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
