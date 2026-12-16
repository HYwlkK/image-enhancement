<script setup lang="ts">
import type { Style, Task } from '../api'
import { isActive, motionNames, modeNames, stateNames, intensities, restorationLevels } from '../workbench'
import Icon from './Icon.vue'

const props = defineProps<{
  tasks: Task[]
  styles: Style[]
  selectedId?: string
  pendingId?: string
  disabled: boolean
}>()
defineEmits<{select: [task: Task]; clear: []}>()
const legacyStyleNames: Record<string, string> = {soft: '晴日手绘', comic: '漫画线稿', pastel: '柔彩绘本'}
function taskStyleName(task: Task) {
  if (task.mode === 'video') return '动态照片 · ' + motionNames[task.motion_preset || 'blink']
  if (task.mode === 'restore') return '老照片 · 2 倍清晰化'
  if (task.preset_version === '1.0.0' && task.style_id) return '旧版 · ' + (legacyStyleNames[task.style_id] || '动漫化')
  if (task.preset_version === '2.0.0' && task.style_id === 'comic') return '旧版 · 二次元人像'
  return props.styles.find(s => s.id === task.style_id)?.name || (task.style_id ? '动漫化' : '画面增强')
}
function strength(task: Task) {
  if (task.mode === 'video' && task.motion_intensity) return intensities[task.motion_intensity]
  if (task.mode === 'restore' && task.restoration_strength) return restorationLevels[task.restoration_strength]
  return task.anime_strength ? intensities[task.anime_strength] : ''
}
function thumbnail(task: Task) {
  if (task.expired) return ''
  return (task.mode === 'video' ? task.poster_url : task.result_url) || task.original_url || ''
}
const dateFormat = new Intl.DateTimeFormat('zh-CN', {month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit'})
</script>

<template>
  <section class="recent-section" id="recent">
    <div class="recent-heading">
      <div>
        <p class="eyebrow">YOUR RECENT CREATIONS</p>
        <h2>最近的创作<span>{{ tasks.length.toString().padStart(2, '0') }}</span></h2>
      </div>
      <button class="text-button" :disabled="disabled || !!pendingId || !tasks.some(t => !isActive(t))" @click="$emit('clear')">
        <Icon name="trash" :size="15" />清除记录
      </button>
    </div>
    <p class="history-caption">显示本次会话的最近 10 条任务。清除记录仅隐藏已结束的任务，保留文件。需删除文件时，请打开对应记录。</p>
    <div v-if="!tasks.length" class="empty-history">
      <Icon name="clock" :size="20" /><p>还没有创作记录。完成第一次处理后，它会出现在这里。</p>
    </div>
    <div v-else class="history-grid">
      <button v-for="task in tasks" :key="task.task_id" :disabled="disabled" :aria-busy="pendingId === task.task_id"
        :class="['history-card', {selected: selectedId === task.task_id}]" @click="$emit('select', task)">
        <div class="history-thumbnail">
          <img v-if="thumbnail(task)" :key="thumbnail(task)" :src="thumbnail(task)" alt="创作缩略图" loading="lazy"
            @error="($event.target as HTMLImageElement).style.display = 'none'" />
          <Icon v-else name="image" :size="25" />
          <span v-if="task.mode === 'video'" class="video-badge">MP4<template v-if="task.duration_seconds"> · {{ task.duration_seconds }} 秒</template></span>
          <span :class="['history-badge', task.status]">
            {{ pendingId === task.task_id ? '加载中' : task.expired ? '已过期' : stateNames[task.status] }}
          </span>
        </div>
        <div class="history-info">
          <strong>{{ taskStyleName(task) }}</strong>
          <small>{{ dateFormat.format(new Date(task.created_at)) }} · {{ modeNames[task.mode] }}<template v-if="strength(task)"> · {{ strength(task) }}</template></small>
        </div>
      </button>
    </div>
  </section>
</template>
