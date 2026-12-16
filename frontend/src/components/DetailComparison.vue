<script setup lang="ts">
import { computed, ref } from 'vue'
import Icon from './Icon.vue'

const props = defineProps<{original: string; result: string; width: number; height: number}>()
defineEmits<{error: []}>()
const zoom = ref(2)
const focus = ref({x: 50, y: 50})
const position = computed(() => focus.value.x + '% ' + focus.value.y + '%')
const clamp = (value: number) => Math.max(0, Math.min(100, value))
let drag: {id: number; x: number; y: number; scaleX: number; scaleY: number} | null = null

function start(event: PointerEvent) {
  if (event.button !== 0 || !event.isPrimary) return
  const panel = event.currentTarget as HTMLElement
  const {clientWidth: width, clientHeight: height} = panel
  // Both frames use cover. Convert pixel drags to the shared crop coordinates.
  const scale = Math.max(width / props.width, height / props.height) * zoom.value
  drag = {
    id: event.pointerId, x: event.clientX, y: event.clientY,
    scaleX: 100 / (props.width * scale - width), scaleY: 100 / (props.height * scale - height),
  }
  panel.setPointerCapture(event.pointerId)
}
function move(event: PointerEvent) {
  if (!drag || drag.id !== event.pointerId) return
  focus.value.x = clamp(focus.value.x + (drag.x - event.clientX) * drag.scaleX)
  focus.value.y = clamp(focus.value.y + (drag.y - event.clientY) * drag.scaleY)
  drag.x = event.clientX
  drag.y = event.clientY
}
function center() { focus.value = {x: 50, y: 50} }
function nudge(event: KeyboardEvent) {
  switch (event.key) {
    case 'ArrowLeft': focus.value.x = clamp(focus.value.x - 5); break
    case 'ArrowRight': focus.value.x = clamp(focus.value.x + 5); break
    case 'ArrowUp': focus.value.y = clamp(focus.value.y - 5); break
    case 'ArrowDown': focus.value.y = clamp(focus.value.y + 5); break
    case 'Home': center(); break
    default: return
  }
  event.preventDefault()
}
</script>

<template>
  <div class="detail-comparison">
    <div class="detail-pair">
      <figure v-for="(src, index) in [original, result]" :key="index" class="detail-image" tabindex="0"
        :aria-label="index ? '处理结果局部' : '原图局部'" aria-describedby="detail-help"
        @pointerdown="start" @pointermove="move" @lostpointercapture="drag = null" @keydown="nudge">
        <img :src="src" draggable="false" :alt="index ? '处理结果' : '当前任务原图'"
          :style="{objectPosition: position, transformOrigin: position, transform: 'scale(' + zoom + ')'}" @error="$emit('error')" />
        <figcaption class="image-label left">{{ index ? '结果' : '原图' }}</figcaption>
      </figure>
    </div>
    <div class="detail-toolbar">
      <div role="group" aria-label="局部放大倍数" class="view-toggle">
        <button v-for="size in [2, 4, 8]" :key="size" :class="{active: zoom === size}"
          :aria-pressed="zoom === size" @click="zoom = size">{{ size }}×</button>
      </div>
      <button class="text-button" @click="center"><Icon name="reset" :size="12" />回到中心</button>
    </div>
    <p class="hint" id="detail-help">拖动任一图片或使用方向键，同步查看相同位置。</p>
  </div>
</template>
