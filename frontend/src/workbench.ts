import type {
  EnhanceOptions, Intensity, Mode, MotionPresetId, RestorationStrength, Task, UploadedImage,
} from './api'

export const modeNames = {
  anime: '仅动漫化', enhance: '仅增强', combined: '增强 + 动漫化', restore: '老照片清晰化', video: '老照片动态化',
}
export const motionNames: Record<MotionPresetId, string> = {
  revive: '老照片复活', glance: '回眸一笑', blink: '自然眨眼', smile: '轻柔微笑', turn: '轻微转头',
}
export const stateNames = {queued: '排队中', running: '正在处理', succeeded: '已完成', failed: '处理失败'}
export const intensities = {gentle: '轻柔', natural: '自然', vivid: '鲜明'}
export const restorationLevels = {light: '轻度', standard: '标准', strong: '强力'}

export interface Settings {
  mode: Mode
  styleId: string
  options: EnhanceOptions
  animeStrength: Intensity
  restorationStrength: RestorationStrength
  motionPreset: MotionPresetId
  duration: number
  motionIntensity: Intensity
}

export const defaultOptions = (): EnhanceOptions => ({brightness: 1, contrast: 1, sharpness: 0})

export function taskSettings(task?: Task, fallbackStyle = 'anime_hd'): Settings {
  return {
    mode: task?.mode ?? 'anime',
    styleId: task?.style_id ?? fallbackStyle,
    options: {...defaultOptions(), ...task?.options},
    animeStrength: task?.anime_strength ?? 'natural',
    restorationStrength: task?.restoration_strength ?? 'standard',
    motionPreset: task?.motion_preset ?? 'revive',
    motionIntensity: task?.motion_intensity ?? 'natural',
    duration: task?.duration_seconds ?? 5,
  }
}

export function isActive(task: Task) {
  return task.status === 'running' || task.status === 'queued'
}
export function usesStyle(mode: Mode) {
  return mode === 'anime' || mode === 'combined'
}
export function taskPath(task: Task) {
  return '/api/' + (task.mode === 'video' ? 'video-tasks/' : 'tasks/') + task.task_id
}
export function previewImage(task: Task): UploadedImage {
  return {
    image_id: task.image_id, width: task.width, height: task.height,
    original_width: task.width, original_height: task.height, preview_url: task.original_url!,
    transparent: false, resized: false, expires_at: task.expires_at || '',
  }
}

// Keep the original photo available when a processed result is selected for video.
export function creationSource(image: UploadedImage, filename: string, result: Task | null) {
  if (!result?.result_url) return {image, filename, taskId: null}
  const name = result.mode === 'restore' ? '清晰化结果' : '处理结果'
  return {
    taskId: result.task_id,
    filename: name + ' · ' + result.task_id.slice(0, 8),
    image: {
      ...image, preview_url: result.result_url,
      width: result.result_width ?? image.width, height: result.result_height ?? image.height,
      transparent: false, resized: false,
    },
  }
}

export function taskRequest(settings: Settings, source: ReturnType<typeof creationSource>) {
  const {mode} = settings
  if (mode === 'video') {
    const origin = source.taskId ? {source_task_id: source.taskId} : {source_image_id: source.image.image_id}
    return {path: '/api/video-tasks', data: {
      ...origin, motion_preset: settings.motionPreset, motion_intensity: settings.motionIntensity,
      duration_seconds: settings.duration,
    }}
  }
  return {path: '/api/tasks', data: {
    image_id: source.image.image_id, mode, style_id: usesStyle(mode) ? settings.styleId : null,
    ...(usesStyle(mode) && {anime_strength: settings.animeStrength}),
    ...(mode === 'restore' && {restoration_strength: settings.restorationStrength}),
    ...(mode === 'enhance' || mode === 'combined' ? {options: settings.options} : {}),
  }}
}
