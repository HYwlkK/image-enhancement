import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, request, validateFile } from './api'

afterEach(() => vi.unstubAllGlobals())
describe('上传前提示与接口错误', () => {
  it('拒绝空文件、超限和不支持格式，允许 JPEG/PNG', () => {
    const fake = (type: string, size: number) => ({type, size}) as File
    expect(validateFile(fake('image/png', 0))).toContain('为空')
    expect(validateFile(fake('image/png', 10 * 1024 * 1024 + 1))).toContain('10 MiB')
    expect(validateFile(fake('image/gif', 20))).toContain('JPEG')
    expect(validateFile(fake('image/jpeg', 20))).toBeNull()
  })
  it('保留服务端错误码与请求编号', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({error: {code: 'QUEUE_FULL', message: '请稍后重试', request_id: 'abc'}}), {status: 429})))
    await expect(request('/api/tasks')).rejects.toMatchObject({status: 429, code: 'QUEUE_FULL', requestId: 'abc'})
  })
  it('网络中断给出可恢复提示，204 不解析 JSON', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('failed to fetch')))
    await expect(request('/api/session')).rejects.toBeInstanceOf(ApiError)
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(null, {status: 204})))
    expect(await request('/api/tasks/x', {method: 'DELETE'})).toBeUndefined()
  })
  it('取消轮询保持 AbortError，避免误报服务故障', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new DOMException('aborted', 'AbortError')))
    await expect(request('/api/tasks/x')).rejects.toMatchObject({name: 'AbortError'})
  })
})
