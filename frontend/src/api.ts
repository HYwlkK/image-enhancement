export type Mode = 'anime' | 'enhance' | 'combined' | 'restore' | 'video'
export type MotionPresetId = 'revive' | 'glance' | 'blink' | 'smile' | 'turn'
export type Intensity = 'gentle' | 'natural' | 'vivid'
export type RestorationStrength = 'light' | 'standard' | 'strong'
export interface EnhanceOptions { brightness: number; contrast: number; sharpness: number }
export interface Health {
  queue_ready?: boolean
  resource_policy: {auto_cleanup: boolean}
  capabilities: {restoration: boolean; video?: boolean}
  video_unavailable_reason?: string
}
export interface MotionPreset {
  id: MotionPresetId; name: string; description: string; version: string
}
export interface Style {
  id: string; name: string; description: string; available: boolean; preset_version: string
  engine: string; unavailable_reason: string | null
}
export interface UploadedImage {
  image_id: string; width: number; height: number; preview_url: string
  original_width: number; original_height: number; transparent: boolean; resized: boolean; expires_at: string
}
export interface Task {
  task_id: string; image_id: string; mode: Mode; style_id: string | null
  status: 'queued' | 'running' | 'succeeded' | 'failed'; expired: boolean
  original_url: string | null; result_url: string | null; download_url: string | null
  width: number; height: number; created_at: string; started_at: string | null
  result_width: number | null; result_height: number | null
  finished_at: string | null; expires_at: string | null
  preset_version: string | null
  media_type?: 'image' | 'video'
  source_task_id?: string | null
  motion_preset?: MotionPresetId | null
  motion_intensity?: Intensity | null
  anime_strength?: Intensity | null
  restoration_strength?: RestorationStrength | null
  options?: EnhanceOptions | null
  duration_seconds?: number | null
  fps?: number | null
  poster_url?: string | null
  stage?: string | null
  progress?: number | null
  error: {code: string; message: string; request_id: string} | null
}
export class ApiError extends Error {
  constructor(message: string, public status: number, public code: string, public requestId = '') { super(message) }
}
export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response
  try { response = await fetch(path, {credentials: 'same-origin', ...init}) }
  catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    throw new ApiError('无法连接服务，请确认服务已启动，再点击重试。', 0, 'NETWORK_ERROR')
  }
  if (!response.ok) {
    const body = await response.json().catch(() => ({}))
    throw new ApiError(body.error?.message || '请求失败，请稍后重试。', response.status,
      body.error?.code || 'REQUEST_FAILED', body.error?.request_id || '')
  }
  return response.status === 204 ? undefined as T : response.json()
}
export function validateFile(file: File): string | null {
  if (!file.size) return '图片为空，请重新选择。'
  if (file.size > 10 * 1024 * 1024) return '图片不能超过 10 MiB，请先压缩。'
  if (!['image/jpeg', 'image/png', ''].includes(file.type)) return '仅支持 JPEG 或 PNG 图片。'
  return null
}
