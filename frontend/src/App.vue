<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import Icon from './components/Icon.vue'
import { ApiError, request, validateFile, type Mode, type MotionPreset, type MotionPresetId, type Style, type Task, type UploadedImage } from './api'

const ready = ref(false), connecting = ref(false), uploading = ref(false), submitting = ref(false)
const styles = ref<Style[]>([]), mode = ref<Mode>('anime'), styleId = ref('anime_hd')
const restorationReady = ref(false)
const videoReady = ref(false), videoUnavailableReason = ref('')
const motionPresets = ref<MotionPreset[]>([]), motionPreset = ref<MotionPresetId>('revive'), durationSeconds = ref(5)
const isSequence = (preset: MotionPreset) => preset.id === 'revive' || preset.id === 'glance'
const sequences = computed(() => motionPresets.value.filter(isSequence))
const basicMotions = computed(() => motionPresets.value.filter(preset => !isSequence(preset)))
const selectedBasicMotion = computed(() => basicMotions.value.find(preset => preset.id === motionPreset.value))
const previewPanel = ref<HTMLElement>(), previewVideo = ref<HTMLVideoElement>()
const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)')
const autoPlayVideo = ref(!reducedMotion.matches)
function updatePlaybackPreference() {
  autoPlayVideo.value = !reducedMotion.matches
  if (reducedMotion.matches) previewVideo.value?.pause()
}
const videoSourceTask = ref<Task | null>(null)
const autoCleanup = ref(false)
const storageNotice = computed(() => autoCleanup.value ? '文件保留 24 小时后自动清理' : '预览有效 24 小时 · 文件仅确认后删除')
const image = ref<UploadedImage | null>(null), selected = ref<Task | null>(null), history = ref<Task[]>([])
const brightness = ref(1), contrast = ref(1), sharpness = ref(0)
const error = ref(''), errorId = ref(''), notice = ref(''), filename = ref('')
const input = ref<HTMLInputElement>(), dragging = ref(false), comparison = ref<'side' | 'slider'>('side'), split = ref(50)
const confirmAction = ref<'delete' | 'history' | null>(null), deleting = ref(false)
const busy = computed(() => !!selected.value && ['queued', 'running'].includes(selected.value.status))
const succeeded = computed(() => selected.value?.status === 'succeeded' && !selected.value.expired && !!selected.value.result_url)
const originalUrl = computed(() => selected.value?.original_url || (mode.value === 'video' && videoSourceTask.value?.result_url) || image.value?.preview_url)
const selectedVideo = computed(() => selected.value?.mode === 'video')
const canAnime = computed(() => styles.value.some(s => s.available))
const usesStyle = computed(() => mode.value === 'anime' || mode.value === 'combined')
const canSubmit = computed(() => ready.value && !!image.value && !uploading.value && !submitting.value && !busy.value && (mode.value === 'video' ? videoReady.value : mode.value === 'restore' ? restorationReady.value : !usesStyle.value || styles.value.some(s => s.id === styleId.value && s.available)))
const stateNames = {queued: '排队中', running: '正在处理', succeeded: '已完成', failed: '处理失败'}
const modeNames = {anime: '仅动漫化', enhance: '仅增强', combined: '增强 + 动漫化', restore: '老照片清晰化', video: '老照片动态化'}
const motionNames: Record<MotionPresetId, string> = {
  revive: '老照片复活', glance: '回眸一笑', blink: '自然眨眼', smile: '轻柔微笑', turn: '轻微转头',
}
const videoStageNames: Record<string, string> = {
  preparing: '正在准备照片', loading_model: '正在加载动态引擎',
  detecting: '正在定位人像', detecting_face: '正在定位人像',
  generating: '正在生成人物动作', animating: '正在生成人物动作',
  encoding: '正在编码视频', validating: '正在检查视频', complete: '视频已生成', succeeded: '视频已生成',
}
const processingLabel = computed(() => {
  const task = selected.value
  if (!task || task.status === 'queued') return '正在排队，稍等片刻'
  if (task.mode === 'video') return videoStageNames[task.stage || ''] || '正在生成动态视频'
  return task.mode === 'restore' ? '正在清晰化老照片' : task.mode === 'enhance' ? '正在增强照片' : '正在为照片添加动漫感'
})
const videoProgress = computed(() => {
  const value = selected.value?.progress
  return selectedVideo.value && typeof value === 'number' && Number.isFinite(value) ? Math.round(Math.max(0, Math.min(100, value))) : null
})
const legacyStyleNames: Record<string, string> = {soft: '晴日手绘', comic: '漫画线稿', pastel: '柔彩绘本'}
function taskStyleName(task: Task) {
  if (task.mode === 'video') return `动态照片 · ${motionNames[task.motion_preset || 'blink']}`
  if (task.mode === 'restore') return '老照片 · 2 倍清晰化'
  if (task.preset_version === '1.0.0' && task.style_id) return `旧版 · ${legacyStyleNames[task.style_id] || '动漫化'}`
  if (task.preset_version === '2.0.0' && task.style_id === 'comic') return '旧版 · 二次元人像'
  return styles.value.find(s => s.id === task.style_id)?.name || '画面增强'
}
let timer: ReturnType<typeof setTimeout> | undefined
let generation = 0, disposed = false
let polling = new AbortController()

function showError(e: unknown) {
  error.value = e instanceof Error ? e.message : '操作失败，请重试。'
  errorId.value = e instanceof ApiError ? e.requestId : ''
}
function resetOptions() { brightness.value = 1; contrast.value = 1; sharpness.value = 0 }
function taskPath(task: Task) { return `/api/${task.mode === 'video' ? 'video-tasks' : 'tasks'}/${task.task_id}` }
function changeMode(next: Mode) {
  mode.value = next
  if (next !== 'video') videoSourceTask.value = null
}
function previewImage(task: Task): UploadedImage {
  return {image_id: task.image_id, width: task.width, height: task.height,
    original_width: task.width, original_height: task.height, preview_url: task.original_url!,
    transparent: false, resized: false, expires_at: task.expires_at || ''}
}
function useResultForVideo() {
  const task = selected.value
  if (!task || !succeeded.value || task.mode === 'video' || !videoReady.value) return
  changeSelection(null)
  image.value = previewImage(task)
  videoSourceTask.value = task
  mode.value = 'video'
  filename.value = `${task.mode === 'restore' ? '清晰化结果' : '处理结果'} · ${task.task_id.slice(0, 8)}`
  notice.value = '已选择这次处理结果，选择动作后点击生成动态视频。'
}
async function connect() {
  connecting.value = true; error.value = ''; errorId.value = ''
  try {
    await request('/api/session', {method: 'POST'})
    const [result, health] = await Promise.all([
      request<{items: Style[]}>('/api/styles'),
      request<{resource_policy: {auto_cleanup: boolean}; capabilities: {restoration: boolean; video?: boolean}; video_unavailable_reason?: string}>('/api/health'),
    ])
    styles.value = result.items
    autoCleanup.value = health.resource_policy.auto_cleanup
    restorationReady.value = health.capabilities.restoration
    videoReady.value = !!health.capabilities.video
    videoUnavailableReason.value = health.video_unavailable_reason || '动态视频引擎尚未安装。'
    const presets = await request<{items: MotionPreset[]}>('/api/video-presets')
    motionPresets.value = presets.items
    if (!presets.items.length) {
      videoReady.value = false
      videoUnavailableReason.value = '动态引擎没有可用动作。'
    } else if (!presets.items.some(preset => preset.id === motionPreset.value)) {
      motionPreset.value = presets.items[0].id
    }
    if (!canAnime.value) mode.value = 'enhance'
    else if (!styles.value.some(s => s.id === styleId.value && s.available)) styleId.value = styles.value.find(s => s.available)!.id
    ready.value = true
    await refreshHistory()
    if (!disposed) schedule()
  } catch (e) { ready.value = false; showError(e) }
  finally { connecting.value = false }
}
async function refreshHistory() { history.value = (await request<{items: Task[]}>('/api/tasks')).items }
function schedule() {
  clearTimeout(timer)
  if (!disposed) timer = setTimeout(poll, 1200)
}
async function poll() {
  const token = generation, id = selected.value?.task_id
  try {
    if (id && busy.value) {
      const next = await request<Task>(taskPath(selected.value!), {signal: polling.signal})
      if (token === generation) selected.value = next
    }
    if (busy.value || history.value.some(t => ['queued', 'running'].includes(t.status))) await refreshHistory()
  } catch (e) {
    if (e instanceof DOMException && e.name === 'AbortError') return
    if (token === generation) showError(e)
  } finally { schedule() }
}
function changeSelection(task: Task | null) {
  generation++; polling.abort(); polling = new AbortController()
  if (task?.task_id !== selected.value?.task_id) previewVideo.value?.pause()
  selected.value = task; error.value = ''; errorId.value = ''; notice.value = ''; split.value = 50
  if (task?.mode === 'video' && !task.expired) {
    void nextTick(() => previewPanel.value?.scrollIntoView({block: 'nearest'}))
  }
}
async function upload(file?: File) {
  if (!file || !ready.value || uploading.value) return
  const problem = validateFile(file)
  if (problem) { error.value = problem; return }
  uploading.value = true; error.value = ''; errorId.value = ''; notice.value = ''
  try {
    const form = new FormData(); form.append('file', file)
    const uploaded = await request<UploadedImage>('/api/images', {method: 'POST', body: form})
    changeSelection(null); videoSourceTask.value = null; image.value = uploaded; filename.value = file.name
  } catch (e) { showError(e) }
  finally { uploading.value = false; if (input.value) input.value.value = '' }
}
function picked(event: Event) { void upload((event.target as HTMLInputElement).files?.[0]) }
function dropped(event: DragEvent) {
  dragging.value = false
  if (event.dataTransfer?.files.length !== 1) { error.value = '每次请选择一张图片。'; return }
  void upload(event.dataTransfer.files[0])
}
async function submit() {
  if (!canSubmit.value || !image.value) return
  submitting.value = true; error.value = ''; errorId.value = ''; notice.value = ''
  try {
    let task: Task
    if (mode.value === 'video') {
      const source = videoSourceTask.value ? {source_task_id: videoSourceTask.value.task_id} : {source_image_id: image.value.image_id}
      task = await request<Task>('/api/video-tasks', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({...source, motion_preset: motionPreset.value, duration_seconds: durationSeconds.value})})
      image.value = previewImage(task)
      videoSourceTask.value = null
    } else {
      const data = {image_id: image.value.image_id, mode: mode.value, style_id: usesStyle.value ? styleId.value : null,
        options: mode.value === 'anime' || mode.value === 'restore' ? {brightness: 1, contrast: 1, sharpness: 0} : {brightness: brightness.value, contrast: contrast.value, sharpness: sharpness.value}}
      task = await request<Task>('/api/tasks', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data)})
    }
    changeSelection(task); await refreshHistory(); schedule()
  } catch (e) { showError(e) }
  finally { submitting.value = false }
}
async function selectTask(task: Task) {
  changeSelection(task)
  videoSourceTask.value = null
  if (task.expired) { image.value = null; filename.value = ''; notice.value = '这条记录的预览已过期，请重新上传。'; return }
  try {
    const token = generation
    const current = await request<Task>(taskPath(task))
    if (token !== generation) return
    selected.value = current
    image.value = previewImage(current)
    filename.value = `照片 · ${task.task_id.slice(0, 8)}`
    mode.value = task.mode
    if (task.style_id) styleId.value = task.style_id
    if (current.motion_preset) motionPreset.value = current.motion_preset
    if (current.duration_seconds) durationSeconds.value = current.duration_seconds
    resetOptions(); schedule()
  } catch (e) { showError(e) }
}
async function download() {
  const task = selected.value
  if (!task?.download_url) return
  let url: string | undefined
  try {
    const response = await fetch(task.download_url, {credentials: 'same-origin'})
    if (!response.ok) {
      const body = await response.json().catch(() => ({}))
      throw new ApiError(body.error?.message || '下载失败，请重新处理。', response.status, body.error?.code || 'DOWNLOAD_FAILED')
    }
    url = URL.createObjectURL(await response.blob())
    const extension = task.mode === 'video' ? 'mp4' : 'png'
    const link = document.createElement('a'); link.href = url; link.download = `manxiang-${task.task_id}.${extension}`
    document.body.append(link); link.click(); link.remove()
    notice.value = `${extension.toUpperCase()} 已准备下载，请查看浏览器下载列表。`
  } catch (e) { showError(e) }
  finally { if (url) setTimeout(() => URL.revokeObjectURL(url!), 1000) }
}
async function confirmed() {
  deleting.value = true
  try {
    if (confirmAction.value === 'history') {
      await request('/api/history', {method: 'DELETE'}); history.value = []; notice.value = '最近记录已清除，文件仍保留。'
    } else if (selected.value) {
      const imageId = selected.value.image_id
      await request(taskPath(selected.value), {method: 'DELETE'})
      changeSelection(null)
      videoSourceTask.value = null
      if (image.value?.image_id === imageId) { image.value = null; filename.value = '' }
      await refreshHistory(); notice.value = '任务及独有文件已删除。'
    }
    confirmAction.value = null
  } catch (e) { confirmAction.value = null; showError(e) }
  finally { deleting.value = false }
}
function imageError() { error.value = '图片已失效或暂时无法加载，请重新上传，或稍后重试。' }
function videoError() { error.value = '视频暂时无法播放，请稍后重试或下载 MP4 查看。' }
function elapsed(task: Task) {
  if (!task.started_at || !task.finished_at) return ''
  return `${Math.max(0, (Date.parse(task.finished_at) - Date.parse(task.started_at)) / 1000).toFixed(1)} 秒`
}
onMounted(() => {
  reducedMotion.addEventListener('change', updatePlaybackPreference)
  void connect()
})
onBeforeUnmount(() => {
  reducedMotion.removeEventListener('change', updatePlaybackPreference)
  disposed = true; clearTimeout(timer); polling.abort()
})
</script>

<template>
  <div class="app-shell">
    <header class="topbar">
      <a href="/" class="brand"><span class="brand-symbol"><Icon name="sparkle" :size="26" /></span><span>漫像交融<small>MANXIANG STUDIO</small></span></a>
      <nav aria-label="主导航"><a href="#workspace" class="nav-active">创作工作台</a><a href="#recent">最近记录</a></nav>
      <div class="connection"><span :class="['status-dot', {online: ready}]" />{{ ready ? '本地服务已连接' : '服务连接中' }}</div>
    </header>

    <main>
      <section class="intro" id="workspace">
        <div><p class="eyebrow"><span /> MANXIANG PHOTO STUDIO</p><h1>让珍贵照片，<br class="mobile-break" />重新<span>焕发生机。</span></h1><p class="intro-copy">照片动漫化、老照片清晰化与人物动态短视频。从一张照片开始创作。</p></div>
        <div class="intro-tag"><Icon name="sparkle" /><span>留住画面里的故事<small>动漫化 · 清晰化 · 老照片动态化</small></span></div>
      </section>

      <div v-if="error" class="message error-message" role="alert"><div><strong>{{ error }}</strong><small v-if="errorId">请求编号：{{ errorId }}</small></div><button v-if="!ready" class="text-button" :disabled="connecting" @click="connect">重新连接</button><button class="icon-button" aria-label="关闭错误提示" @click="error = ''"><Icon name="close" /></button></div>
      <div v-if="notice" class="message notice-message" role="status"><Icon name="check" />{{ notice }}</div>

      <div class="workbench">
        <aside class="settings-panel">
          <section class="setting-section">
            <div class="section-heading"><span class="step-number">01</span><h2>上传照片</h2></div>
            <input ref="input" type="file" accept="image/jpeg,image/png" class="sr-only" aria-label="上传照片" @change="picked" />
            <button class="upload-zone" :class="{dragging}" :disabled="!ready || uploading" @click="input?.click()" @dragover.prevent="dragging = true" @dragleave.prevent="dragging = false" @drop.prevent="dropped">
              <span class="upload-symbol"><Icon :name="image ? 'image' : 'upload'" :size="23" /></span>
              <strong>{{ uploading ? '正在校验图片…' : image ? '更换一张照片' : '点击或拖拽上传' }}</strong>
              <span>JPEG / PNG · 最大 10 MiB</span>
            </button>
            <p v-if="image" class="file-info"><Icon name="check" :size="14" /><span>{{ filename }}</span><b>{{ image.width }} × {{ image.height }}</b></p>
            <p v-if="image?.resized" class="hint">照片已等比缩小至 {{ image.width }} × {{ image.height }}，未裁剪。</p>
            <p v-if="image?.transparent" class="hint">透明区域已合成为白色背景。</p>
            <p class="hint">最多 2000 万像素，处理最长边 1920 像素。</p>
          </section>

          <section class="setting-section">
            <div class="section-heading"><span class="step-number">02</span><h2>选择处理方式</h2></div>
            <div class="mode-group" role="group" aria-label="处理方式">
              <button v-for="m in (['anime', 'enhance', 'combined', 'restore', 'video'] as const)" :key="m" :class="{active: mode === m}" :disabled="m === 'restore' ? !restorationReady : m === 'anime' || m === 'combined' ? !canAnime : false" @click="changeMode(m)">{{ modeNames[m] }}</button>
            </div>
            <template v-if="usesStyle">
              <div class="field-caption">动漫风格 <span>选择一种画面语言</span></div>
              <div class="style-options">
                <button v-for="(style, i) in styles" :key="style.id" :class="['style-option', {selected: styleId === style.id}]" :disabled="!style.available" :aria-pressed="styleId === style.id" @click="styleId = style.id">
                  <span :class="['style-swatch', `swatch-${i % 3}`]"><span class="swatch-sun" /><span class="swatch-hill" /></span>
                  <span class="style-copy"><strong>{{ style.name }}</strong><small>{{ style.available ? style.description : style.unavailable_reason || '该风格暂不可用' }}</small></span>
                  <span class="radio-dot"><Icon v-if="styleId === style.id" name="check" :size="12" /></span>
                </button>
              </div>
              <p class="hint">默认使用日系高清动漫。希望更快或更接近原图时，可使用快速动漫；风景可选择电影风景。色板仅为示意。</p>
            </template>
            <div v-if="mode === 'enhance' || mode === 'combined'" class="enhance-controls">
              <div class="field-caption">画面增强 <button class="text-button" @click="resetOptions"><Icon name="reset" :size="12" />恢复默认</button></div>
              <label class="range-field"><span>亮度 <b>{{ brightness.toFixed(2) }}</b></span><input v-model.number="brightness" type="range" min="0.5" max="1.5" step="0.05" /><small>更暗<span>更亮</span></small></label>
              <label class="range-field"><span>对比度 <b>{{ contrast.toFixed(2) }}</b></span><input v-model.number="contrast" type="range" min="0.5" max="1.5" step="0.05" /><small>柔和<span>鲜明</span></small></label>
              <label class="range-field"><span>锐化 <b>{{ sharpness.toFixed(1) }}</b></span><input v-model.number="sharpness" type="range" min="0" max="2" step="0.1" /><small>原始<span>清晰</span></small></label>
              <p class="hint">{{ mode === 'combined' ? '先调整画面，再进行动漫化处理。' : '调整亮度、对比度与轮廓清晰度。' }}</p>
            </div>
            <p v-if="mode === 'restore'" class="hint">自动降噪、恢复纹理并放大到 2 倍尺寸。保留人物与构图；严重模糊、划痕或缺失内容仍可能保留。清晰化细节属于模型估计。</p>
            <p v-if="!restorationReady" class="hint">老照片清晰化暂不可用，请先安装 AI 引擎。</p>
            <div v-if="mode === 'video'" class="video-controls">
              <p v-if="videoSourceTask" class="video-source">正在使用{{ videoSourceTask.mode === 'restore' ? '清晰化结果' : '图片处理结果' }}<button class="text-button" @click="videoSourceTask = null; filename = `原图 · ${image?.image_id.slice(0, 8)}`">改用原图</button></p>
              <div role="group" aria-label="人物动作">
                <template v-if="sequences.length">
                  <div class="field-caption">连续动作 <span>建议选 5 秒</span></div>
                  <div class="motion-options" role="group" aria-label="连续动作">
                    <button v-for="preset in sequences" :key="preset.id" :class="['motion-option', {selected: motionPreset === preset.id}]" :aria-label="preset.name" :aria-describedby="'motion-' + preset.id" :aria-pressed="motionPreset === preset.id" :disabled="!videoReady" @click="motionPreset = preset.id">
                      <span><strong>{{ preset.name }}</strong><small :id="'motion-' + preset.id">{{ preset.description }}</small></span><span class="radio-dot"><Icon v-if="motionPreset === preset.id" name="check" :size="12" /></span>
                    </button>
                  </div>
                </template>
                <template v-if="basicMotions.length">
                  <div class="field-caption">基础动作</div>
                  <div class="basic-motions" role="group" aria-label="基础动作">
                    <button v-for="preset in basicMotions" :key="preset.id" :class="{active: motionPreset === preset.id}" :aria-pressed="motionPreset === preset.id" :disabled="!videoReady" :title="preset.description" @click="motionPreset = preset.id">{{ preset.name }}</button>
                  </div>
                  <p v-if="selectedBasicMotion" class="hint">{{ selectedBasicMotion.description }}</p>
                </template>
              </div>
              <div class="duration-field"><span>视频时长</span><div role="group" aria-label="视频时长"><button v-for="seconds in [3, 4, 5]" :key="seconds" :class="{active: durationSeconds === seconds}" :aria-pressed="durationSeconds === seconds" :disabled="!videoReady" @click="durationSeconds = seconds">{{ seconds }} 秒</button></div></div>
              <p class="hint">请选择五官清晰、无遮挡的单人正面照。模糊照片可先做清晰化，再生成无声 MP4。</p>
              <div v-if="!videoReady" class="engine-notice" role="status"><strong>动态视频暂不可用</strong><p>{{ videoUnavailableReason }}</p><p>在项目目录运行 <code>powershell -ExecutionPolicy Bypass -File scripts/setup_video.ps1</code>，安装完成后重启服务。</p></div>
            </div>
          </section>
          <div class="submit-section"><button class="primary-button" :disabled="!canSubmit" @click="submit"><Icon name="sparkle" />{{ submitting ? '正在提交…' : busy ? '等待当前任务完成' : selected?.status === 'failed' ? '重新提交处理' : mode === 'video' ? '生成动态视频' : '开始创作' }}<Icon name="arrow" :size="17" /></button><p>无需账号 · 照片不用于训练</p></div>
        </aside>

        <section ref="previewPanel" class="preview-panel" aria-label="照片预览与结果">
          <div class="preview-header"><div class="section-heading"><span class="step-number">03</span><h2>{{ selectedVideo ? '动态视频预览' : '预览与对比' }}</h2></div><div v-if="succeeded && !selectedVideo" class="view-toggle" aria-label="对比方式"><button :class="{active: comparison === 'side'}" @click="comparison = 'side'">并排</button><button :class="{active: comparison === 'slider'}" @click="comparison = 'slider'">滑动</button></div><span v-else class="preview-label">{{ selectedVideo && succeeded ? '无声短视频 · 可播放和下载' : '你的创作画布' }}</span></div>

          <div v-if="!originalUrl" class="empty-canvas">
            <svg class="landscape-art" width="250" height="205" viewBox="0 0 250 205" fill="none" aria-hidden="true"><rect x="37" y="26" width="176" height="146" rx="12" fill="#eee9df" transform="rotate(-7 37 26)"/><rect x="26" y="22" width="182" height="150" rx="12" fill="#fffdf8" stroke="#dad9cf"/><path d="M39 129l44-42 32 22 31-36 49 56v29H39z" fill="#b7c9bb"/><path d="M39 139l43-30 47 35 31-23 35 29v8H39z" fill="#6c8c7d"/><circle cx="78" cy="65" r="15" fill="#e5ab7f"/><path d="M219 65v22 M208 76h22 M21 175v12 M15 181h12" stroke="#df9877" stroke-width="2" stroke-linecap="round"/><circle cx="228" cy="151" r="4" fill="#c5d0bd"/></svg>
            <h3>一张照片，无限灵感</h3><p>上传照片，选择处理方式<br />在这里查看图片结果或动态视频</p><button class="secondary-button" :disabled="!ready" @click="input?.click()"><Icon name="upload" :size="17" />选择照片</button><span class="canvas-caption">从平凡的日常，发现画面里的故事</span>
          </div>

          <template v-else>
            <div v-if="succeeded && selectedVideo" class="side-comparison video-comparison">
              <figure><figcaption><span />源照片</figcaption><img :src="originalUrl" alt="动态视频源照片" @error="imageError" /></figure>
              <figure>
                <figcaption><span />{{ motionNames[selected!.motion_preset || 'blink'] }}</figcaption>
                <video ref="previewVideo" :key="selected!.task_id" :src="selected!.result_url!" :poster="selected!.poster_url || undefined"
                  :autoplay="autoPlayVideo" :loop="autoPlayVideo" muted controls playsinline preload="metadata" aria-label="生成的动态视频" @error="videoError" />
              </figure>
            </div>
            <div v-else-if="succeeded && comparison === 'side'" class="side-comparison"><figure><figcaption><span />原图</figcaption><img :src="originalUrl" alt="当前任务原图" @error="imageError" /></figure><figure><figcaption><span />处理结果</figcaption><img :src="selected!.result_url!" alt="动漫化或增强结果" @error="imageError" /></figure></div>
            <div v-else-if="succeeded && comparison === 'slider'" class="slider-wrap"><div class="slider-comparison" :style="{aspectRatio: `${selected!.width} / ${selected!.height}`}"><img :src="selected!.result_url!" alt="处理结果" @error="imageError" /><img :src="originalUrl" alt="当前任务原图" :style="{clipPath: `inset(0 ${100 - split}% 0 0)`}" @error="imageError" /><div class="split-line" :style="{left: `${split}%`}"><span>↔</span></div><span class="image-label left">原图</span><span class="image-label right">结果</span></div><label class="slider-control">拖动查看变化<input v-model.number="split" type="range" min="0" max="100" aria-label="原图与结果分界位置" /></label></div>
            <div v-else class="single-preview"><img :src="originalUrl" alt="待处理照片" @error="imageError" /><span class="image-label left">{{ videoSourceTask ? '处理结果预览' : '源照片预览' }}</span><div v-if="busy" class="processing-overlay" role="status"><span class="spinner" /><h3>{{ processingLabel }}</h3><template v-if="selectedVideo && selected!.status === 'running' && videoProgress !== null"><progress class="video-progress" max="100" :value="videoProgress" aria-label="视频生成进度" /><small>{{ videoProgress }}%</small></template><p>任务完成后，结果会自动出现在这里。</p></div></div>
            <div class="result-footer"><div><span :class="['task-state', selected?.status || 'idle']"><Icon :name="succeeded ? 'check' : 'clock'" :size="15" />{{ selected ? stateNames[selected.status] : '照片已就绪' }}</span><small>{{ selected?.result_width || selected?.width || image?.width }} × {{ selected?.result_height || selected?.height || image?.height }} px <template v-if="selectedVideo && selected?.duration_seconds">· {{ selected.duration_seconds }} 秒<template v-if="selected.fps"> · {{ selected.fps }} 帧/秒</template></template><template v-if="selected && elapsed(selected)"> · 耗时 {{ elapsed(selected) }}</template></small></div><div class="result-actions"><button v-if="selected && !busy" class="icon-button delete-button" aria-label="删除当前任务及文件" title="删除任务及文件" @click="confirmAction = 'delete'"><Icon name="trash" /></button><button class="download-button" :disabled="!succeeded" @click="download"><Icon name="download" :size="18" />下载 {{ selectedVideo ? 'MP4' : 'PNG' }}</button></div></div>
            <div v-if="succeeded && !selectedVideo" class="animate-result"><span>{{ selected?.mode === 'restore' ? '让清晰化后的老照片动起来' : '使用这张处理结果制作人物动态短视频' }}</span><button class="secondary-button" :disabled="!videoReady || submitting" @click="useResultForVideo">生成动态视频<Icon name="arrow" :size="14" /></button></div>
            <div v-if="selected?.error" class="task-error" role="alert"><strong>{{ selected.error.message }}</strong><p>原图有效时可重新提交；更换照片也可以开始新的任务。</p><small>错误码：{{ selected.error.code }} · 请求：{{ selected.error.request_id }}</small></div>
          </template>
          <div class="preview-note"><Icon name="image" :size="15" /><span>保持原图比例 · {{ selectedVideo || mode === 'video' ? '无声 MP4' : '输出 PNG' }} · {{ storageNotice }}</span></div>
        </section>
      </div>

      <section class="recent-section" id="recent"><div class="recent-heading"><div><p class="eyebrow">YOUR RECENT CREATIONS</p><h2>最近的创作<span>{{ history.length.toString().padStart(2, '0') }}</span></h2></div><button class="text-button" :disabled="!history.length" @click="confirmAction = 'history'"><Icon name="trash" :size="15" />清除记录</button></div><p class="history-caption">仅显示当前浏览器会话的最近 10 条任务。清除记录保留文件；删除任务会删除关联文件。</p>
        <div v-if="!history.length" class="empty-history"><Icon name="clock" :size="20" /><p>还没有创作记录。完成第一次处理后，它会出现在这里。</p></div>
        <div v-else class="history-grid"><button v-for="task in history" :key="task.task_id" :class="['history-card', {selected: selected?.task_id === task.task_id}]" @click="selectTask(task)"><div class="history-thumbnail"><img v-if="!task.expired && (task.mode === 'video' ? task.poster_url || task.original_url : task.result_url || task.original_url)" :src="(task.mode === 'video' ? task.poster_url || task.original_url : task.result_url || task.original_url)!" alt="创作缩略图" loading="lazy" @error="($event.target as HTMLImageElement).style.display = 'none'" /><Icon v-else name="image" :size="25" /><span v-if="task.mode === 'video'" class="video-badge">MP4<template v-if="task.duration_seconds"> · {{ task.duration_seconds }} 秒</template></span><span :class="['history-badge', task.status]">{{ task.expired ? '已过期' : stateNames[task.status] }}</span></div><div class="history-info"><strong>{{ taskStyleName(task) }}</strong><small>{{ new Date(task.created_at).toLocaleString('zh-CN', {month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit'}) }} · {{ modeNames[task.mode] }}</small></div></button></div>
      </section>
      <footer class="footer"><span>漫像交融 <span class="footer-dot">·</span> 用画面记录生活</span><span>照片动漫化 · 老照片清晰化 · 动态视频 <span class="footer-dot">/</span> 第 3 组课程项目</span></footer>
    </main>

    <div v-if="confirmAction" class="modal-backdrop" @click.self="!deleting && (confirmAction = null)" @keydown.esc="!deleting && (confirmAction = null)"><section class="confirm-dialog" role="dialog" aria-modal="true" aria-labelledby="confirm-title"><span class="dialog-icon"><Icon name="trash" :size="26" /></span><h2 id="confirm-title">{{ confirmAction === 'history' ? '清除最近记录？' : '删除这次创作？' }}</h2><p>{{ confirmAction === 'history' ? '仅隐藏当前会话的列表记录，图片与视频文件仍保留。需要删除文件，请先取消，再使用任务的删除按钮。' : '任务和独有图片、视频及封面将永久删除，无法恢复。其他任务共用的源照片会保留。' }}</p><div class="dialog-actions"><button class="secondary-button" :disabled="deleting" @click="confirmAction = null">取消</button><button class="danger-button" :disabled="deleting" @click="confirmed">{{ deleting ? '正在操作…' : '确认' }}</button></div></section></div>
  </div>
</template>
