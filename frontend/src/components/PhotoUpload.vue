<script setup lang="ts">
import { ref } from 'vue'
import type { UploadedImage } from '../api'
import Icon from './Icon.vue'

const props = defineProps<{
  image?: UploadedImage
  filename?: string
  disabled: boolean
  uploading: boolean
}>()
const emit = defineEmits<{upload: [file: File]; invalid: [message: string]}>()
const input = ref<HTMLInputElement>()
const dragging = ref(false)

function pick() {
  if (!props.disabled) input.value?.click()
}
function picked(event: Event) {
  const field = event.target as HTMLInputElement
  const file = field.files?.[0]
  field.value = ''
  if (file && !props.disabled) emit('upload', file)
}
function dropped(event: DragEvent) {
  dragging.value = false
  if (props.disabled) return
  const files = event.dataTransfer?.files
  if (files?.length !== 1) return emit('invalid', '每次请选择一张图片。')
  emit('upload', files[0])
}
defineExpose({pick})
</script>

<template>
  <section class="setting-section">
    <div class="section-heading"><span class="step-number">01</span><h2>上传照片</h2></div>
    <input ref="input" type="file" accept="image/jpeg,image/png" class="sr-only" aria-label="上传照片"
      :disabled="disabled" @change="picked" />
    <button class="upload-zone" :class="{dragging}" :disabled="disabled" @click="pick"
      @dragover.prevent="dragging = true" @dragleave.prevent="dragging = false" @drop.prevent="dropped">
      <span class="upload-symbol"><Icon name="image" v-if="image" :size="23" /><Icon v-else name="upload" :size="23" /></span>
      <strong>{{ uploading ? '正在校验图片…' : image ? '更换一张照片' : '点击或拖拽上传' }}</strong>
      <span>JPEG / PNG · 最大 10 MiB</span>
    </button>
    <p v-if="image" class="file-info">
      <Icon name="check" :size="14" /><span>{{ filename }}</span><b>{{ image.width }} × {{ image.height }}</b>
    </p>
    <p v-if="image?.resized" class="hint">照片已等比缩小至 {{ image.width }} × {{ image.height }}，未裁剪。</p>
    <p v-if="image?.transparent" class="hint">透明区域已合成为白色背景。</p>
    <p class="hint">最多 2000 万像素，上传时最长边缩放至 1920 像素以内。</p>
  </section>
</template>
