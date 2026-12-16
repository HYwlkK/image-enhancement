<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, toRefs, watch } from 'vue'
import Icon from './components/Icon.vue'
import PhotoUpload from './components/PhotoUpload.vue'
import ProcessingControls from './components/ProcessingControls.vue'
import TaskHistory from './components/TaskHistory.vue'
import DetailComparison from './components/DetailComparison.vue'
import {creationSource, motionNames, previewImage, stateNames, taskPath, taskRequest, taskSettings} from './workbench'
import { ApiError, request, validateFile, type Health, type MotionPreset, type Style, type Task, type UploadedImage } from './api'

const ready = ref(false), connecting = ref(false), uploading = ref(false), submitting = ref(false)
const styles = ref<Style[]>([]), settings = ref(taskSettings())
const {mode, styleId, motionPreset} = toRefs(settings.value)
const pendingId = ref<string>(), selectionLoading = computed(() => !!pendingId.value)
const presetError = ref(false), queueReady = ref(true)
const uploadPanel = ref<InstanceType<typeof PhotoUpload>>()
const restorationReady = ref(false)
let videoEngineReady = false
const videoReady = ref(false), videoUnavailableReason = ref('')
const motionPresets = ref<MotionPreset[]>([])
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
const error = ref(''), errorId = ref(''), notice = ref(''), filename = ref('')
const comparison = ref<'side' | 'slider' | 'detail'>('side'), split = ref(50)
const confirmAction = ref<'delete' | 'history' | null>(null), deleting = ref(false)
const busy = computed(() => !!selected.value && ['queued', 'running'].includes(selected.value.status))
const succeeded = computed(() => selected.value?.status === 'succeeded' && !selected.value.expired && !!selected.value.result_url)
const source = computed(() => image.value ? creationSource(image.value, filename.value, mode.value === 'video' ? videoSourceTask.value : null) : null)
const originalUrl = computed(() => selected.value?.original_url || source.value?.image.preview_url)
watch(mode, next => { if(next !== 'video') videoSourceTask.value = null })
const selectedVideo = computed(() => selected.value?.mode === 'video')
const canAnime = computed(() => styles.value.some(s => s.available))
const usesStyle = computed(() => mode.value === 'anime' || mode.value === 'combined')
const canSubmit = computed(() => ready.value && queueReady.value && !selectionLoading.value && !!image.value && !uploading.value && !submitting.value && !busy.value && (mode.value === 'video' ? videoReady.value : mode.value === 'restore' ? restorationReady.value : !usesStyle.value || styles.value.some(s => s.id === styleId.value && s.available)))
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
let timer: ReturnType<typeof setTimeout> | undefined
let generation = 0, disposed = false
let polling = new AbortController()

function showError(e: unknown) {
  error.value = e instanceof Error ? e.message : '操作失败，请重试。'
  errorId.value = e instanceof ApiError ? e.requestId : ''
}
function useResultForVideo() {
  const task = selected.value
  if (!task || !succeeded.value || task.mode === 'video' || !videoReady.value) return
  changeSelection(null)
  image.value = previewImage(task)
  videoSourceTask.value = task
  mode.value = 'video'
  filename.value = '原图 · ' + task.image_id.slice(0, 8)
  notice.value = '已选择这次处理结果，选择动作后点击生成动态视频。'
}
async function connect() {
  connecting.value = true; error.value = ''; errorId.value = ''
  try {
    await request('/api/session', {method: 'POST'})
    const [result, health] = await Promise.all([
      request<{items: Style[]}>('/api/styles'),
      request<Health>('/api/health'),
    ])
    styles.value = result.items
    autoCleanup.value = health.resource_policy.auto_cleanup
    queueReady.value = health.queue_ready !== false
    restorationReady.value = health.capabilities.restoration
    videoEngineReady = !!health.capabilities.video
    videoReady.value = videoEngineReady
    videoUnavailableReason.value = health.video_unavailable_reason || '动态视频引擎尚未安装。'
    await loadPresets()
    const presets = {items: motionPresets.value}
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
async function loadPresets() {
  try { motionPresets.value = (await request<{items: MotionPreset[]}>('/api/video-presets')).items; presetError.value = false; videoReady.value = videoEngineReady }
  catch { presetError.value = true; videoReady.value = false; videoUnavailableReason.value = '动作暂时加载失败，请重试。' }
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
  pendingId.value = undefined
  selected.value = task; error.value = ''; errorId.value = ''; notice.value = ''; split.value = 50
  if (task?.mode === 'video' && !task.expired) {
    void nextTick(() => previewPanel.value?.scrollIntoView({block: 'nearest'}))
  }
}
async function upload(file?: File) {
  if (!file || !ready.value || uploading.value || submitting.value || deleting.value) return
  const problem = validateFile(file)
  if (problem) { error.value = problem; return }
  generation++; pendingId.value = undefined; polling.abort(); polling = new AbortController()
  uploading.value = true; error.value = ''; errorId.value = ''; notice.value = ''
  try {
    const form = new FormData(); form.append('file', file)
    const uploaded = await request<UploadedImage>('/api/images', {method: 'POST', body: form})
    changeSelection(null); videoSourceTask.value = null; image.value = uploaded; filename.value = file.name
  } catch (e) { showError(e) }
  finally { uploading.value = false }
}
async function submit() {
  if (!canSubmit.value || !image.value) return
  submitting.value = true; error.value = ''; errorId.value = ''; notice.value = ''
  try {
    if (!source.value) return
    const body = taskRequest(settings.value, source.value)
    const task = await request<Task>(body.path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body.data)})
    image.value = previewImage(task); videoSourceTask.value = null
    changeSelection(task); await refreshHistory(); schedule()
  } catch (e) { showError(e) }
  finally { submitting.value = false }
}
async function selectTask(task: Task) {
  if (submitting.value || uploading.value || deleting.value) return
  generation++; polling.abort(); polling = new AbortController()
  const token = generation
  pendingId.value = task.task_id
  try {
    const current = task.expired ? task : await request<Task>(taskPath(task), {signal: polling.signal})
    if (token !== generation) return
    changeSelection(current); videoSourceTask.value = null
    Object.assign(settings.value, taskSettings(current))
    image.value = current.expired ? null : previewImage(current)
    filename.value = current.expired ? '' : '照片 · ' + task.task_id.slice(0, 8)
    if(current.expired) notice.value = '预览已过期，可删除这条任务及其独有文件。'
    schedule()
  } catch (e) {
    if (token === generation) {
      if (e instanceof ApiError && e.status === 404) {
        changeSelection({...task, expired: true, original_url: null, result_url: null, download_url: null})
        image.value = null
      } else if (!(e instanceof DOMException && e.name === 'AbortError')) showError(e)
    }
  } finally { if (pendingId.value === task.task_id) pendingId.value = undefined }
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
      await request('/api/history', {method: 'DELETE'}); await refreshHistory(); notice.value = '已隐藏结束的任务，进行中的任务仍保留。'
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

      <p v-if="!queueReady" class="message error-message" role="alert">任务处理服务已停止，请重启工作台后重试。</p><div class="workbench">
        <aside class="settings-panel">
          <PhotoUpload ref="uploadPanel" :image="source?.image" :filename="source?.filename" :uploading="uploading"
            :disabled="!ready || uploading || submitting || deleting" @upload="upload" @invalid="error = $event" />
          <ProcessingControls v-model="settings" :styles="styles" :restoration-ready="restorationReady"
            :video-ready="videoReady" :video-reason="videoUnavailableReason" :presets="motionPresets"
            :video-source="videoSourceTask" :preset-error="presetError" @original="videoSourceTask = null" @retry="loadPresets" />
          <div class="submit-section"><button class="primary-button" :disabled="!canSubmit" @click="submit"><Icon name="sparkle" />{{ selectionLoading ? '正在加载照片…' : submitting ? '正在提交…' : busy ? '等待当前任务完成' : selected?.status === 'failed' ? '重新提交处理' : mode === 'video' ? '生成动态视频' : '开始创作' }}<Icon name="arrow" :size="17" /></button><p>无需账号 · 照片不用于训练</p></div>
        </aside>

        <section ref="previewPanel" class="preview-panel" aria-label="照片预览与结果">
          <div class="preview-header"><div class="section-heading"><span class="step-number">03</span><h2>{{ selectedVideo ? '动态视频预览' : '预览与对比' }}</h2></div><div v-if="succeeded && !selectedVideo" class="view-toggle" aria-label="对比方式"><button :class="{active: comparison === 'side'}" @click="comparison = 'side'">并排</button><button :class="{active: comparison === 'slider'}" @click="comparison = 'slider'">滑动</button><button :class="{active: comparison === 'detail'}" @click="comparison = 'detail'">局部放大</button></div><span v-else class="preview-label">{{ selectedVideo && succeeded ? '无声短视频 · 可播放和下载' : '你的创作画布' }}</span></div>

          <div v-if="selected?.expired" class="empty-canvas">
            <h3>预览已过期</h3><p>可以删除这条任务及它的独有文件。</p>
            <button class="secondary-button" @click="confirmAction = 'delete'">删除当前任务及文件</button>
          </div>
          <div v-else-if="!originalUrl" class="empty-canvas">
            <svg class="landscape-art" width="250" height="205" viewBox="0 0 250 205" fill="none" aria-hidden="true"><rect x="37" y="26" width="176" height="146" rx="12" fill="#eee9df" transform="rotate(-7 37 26)"/><rect x="26" y="22" width="182" height="150" rx="12" fill="#fffdf8" stroke="#dad9cf"/><path d="M39 129l44-42 32 22 31-36 49 56v29H39z" fill="#b7c9bb"/><path d="M39 139l43-30 47 35 31-23 35 29v8H39z" fill="#6c8c7d"/><circle cx="78" cy="65" r="15" fill="#e5ab7f"/><path d="M219 65v22 M208 76h22 M21 175v12 M15 181h12" stroke="#df9877" stroke-width="2" stroke-linecap="round"/><circle cx="228" cy="151" r="4" fill="#c5d0bd"/></svg>
            <h3>一张照片，无限灵感</h3><p>上传照片，选择处理方式<br />在这里查看图片结果或动态视频</p><button class="secondary-button" :disabled="!ready" @click="uploadPanel?.pick()"><Icon name="upload" :size="17" />选择照片</button><span class="canvas-caption">从平凡的日常，发现画面里的故事</span>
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
            <DetailComparison v-else-if="succeeded && comparison === 'detail'" :key="selected!.task_id" :original="originalUrl!" :result="selected!.result_url!" :width="selected!.width" :height="selected!.height" @error="imageError" /><div v-else class="single-preview"><img :src="originalUrl" alt="待处理照片" @error="imageError" /><span class="image-label left">{{ videoSourceTask ? '处理结果预览' : '源照片预览' }}</span><div v-if="busy" class="processing-overlay" role="status"><span class="spinner" /><h3>{{ processingLabel }}</h3><template v-if="selectedVideo && selected!.status === 'running' && videoProgress !== null"><progress class="video-progress" max="100" :value="videoProgress" aria-label="视频生成进度" /><small>{{ videoProgress }}%</small></template><p>任务完成后，结果会自动出现在这里。</p></div></div>
            <div class="result-footer"><div><span :class="['task-state', selected?.status || 'idle']"><Icon :name="succeeded ? 'check' : 'clock'" :size="15" />{{ selected ? stateNames[selected.status] : '照片已就绪' }}</span><small>{{ selected?.result_width || selected?.width || image?.width }} × {{ selected?.result_height || selected?.height || image?.height }} px <template v-if="selectedVideo && selected?.duration_seconds">· {{ selected.duration_seconds }} 秒<template v-if="selected.fps"> · {{ selected.fps }} 帧/秒</template></template><template v-if="selected && elapsed(selected)"> · 耗时 {{ elapsed(selected) }}</template></small></div><div class="result-actions"><button v-if="selected && !busy" class="icon-button delete-button" aria-label="删除当前任务及文件" title="删除任务及文件" @click="confirmAction = 'delete'"><Icon name="trash" /></button><button class="download-button" :disabled="!succeeded" @click="download"><Icon name="download" :size="18" />下载 {{ selectedVideo ? 'MP4' : 'PNG' }}</button></div></div>
            <div v-if="succeeded && !selectedVideo" class="animate-result"><span>{{ selected?.mode === 'restore' ? '让清晰化后的老照片动起来' : '使用这张处理结果制作人物动态短视频' }}</span><button class="secondary-button" :disabled="!videoReady || submitting" @click="useResultForVideo">生成动态视频<Icon name="arrow" :size="14" /></button></div>
            <div v-if="selected?.error" class="task-error" role="alert"><strong>{{ selected.error.message }}</strong><p>原图有效时可重新提交；更换照片也可以开始新的任务。</p><small>错误码：{{ selected.error.code }} · 请求：{{ selected.error.request_id }}</small></div>
          </template>
          <div class="preview-note"><Icon name="image" :size="15" /><span>保持原图比例 · {{ selectedVideo || mode === 'video' ? '无声 MP4' : '输出 PNG' }} · {{ storageNotice }}</span></div>
        </section>
      </div>

      <TaskHistory :tasks="history" :styles="styles" :selected-id="selected?.task_id" :pending-id="pendingId"
        :disabled="submitting || uploading || deleting" @select="selectTask" @clear="confirmAction = 'history'" />
      <footer class="footer"><span>漫像交融 <span class="footer-dot">·</span> 用画面记录生活</span><span>照片动漫化 · 老照片清晰化 · 动态视频 <span class="footer-dot">/</span> 第 3 组课程项目</span></footer>
    </main>

    <div v-if="confirmAction" class="modal-backdrop" @click.self="!deleting && (confirmAction = null)" @keydown.esc="!deleting && (confirmAction = null)"><section class="confirm-dialog" role="dialog" aria-modal="true" aria-labelledby="confirm-title"><span class="dialog-icon"><Icon name="trash" :size="26" /></span><h2 id="confirm-title">{{ confirmAction === 'history' ? '清除最近记录？' : '删除这次创作？' }}</h2><p>{{ confirmAction === 'history' ? '仅隐藏已结束的任务，正在处理的任务会保留。图片与视频文件仍保留。' : '任务和独有图片、视频及封面将永久删除，无法恢复。其他任务共用的源照片会保留。' }}</p><div class="dialog-actions"><button class="secondary-button" :disabled="deleting" @click="confirmAction = null">取消</button><button class="danger-button" :disabled="deleting" @click="confirmed">{{ deleting ? '正在操作…' : '确认' }}</button></div></section></div>
  </div>
</template>
