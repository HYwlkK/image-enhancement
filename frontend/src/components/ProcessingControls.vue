<script setup lang="ts">
import { computed } from 'vue'
import type { MotionPreset, Style, Task } from '../api'
import { defaultOptions, intensities, modeNames, restorationLevels, usesStyle, type Settings } from '../workbench'
import Icon from './Icon.vue'
import StrengthControl from './StrengthControl.vue'

const settings = defineModel<Settings>({required: true})
const props = defineProps<{
  styles: Style[]
  restorationReady: boolean
  videoReady: boolean
  videoReason: string
  presets: MotionPreset[]
  videoSource: Task | null
  presetError: boolean
}>()
defineEmits<{original: []; retry: []}>()
const canAnime = computed(() => props.styles.some(style => style.available))
const isSequence = (preset: MotionPreset) => preset.id === 'revive' || preset.id === 'glance'
const sequences = computed(() => props.presets.filter(isSequence))
const basicMotions = computed(() => props.presets.filter(preset => !isSequence(preset)))
const selectedBasic = computed(() => basicMotions.value.find(p => p.id === settings.value.motionPreset))
const ranges = [
  {key: 'brightness', name: '亮度', low: '更暗', high: '更亮', min: 0.5, max: 1.5, step: 0.05, digits: 2},
  {key: 'contrast', name: '对比度', low: '柔和', high: '鲜明', min: 0.5, max: 1.5, step: 0.05, digits: 2},
  {key: 'sharpness', name: '锐化', low: '原始', high: '清晰', min: 0, max: 2, step: 0.1, digits: 1},
] as const
</script>

<template>
  <section class="setting-section">
    <div class="section-heading"><span class="step-number">02</span><h2>选择处理方式</h2></div>
    <div class="mode-group" role="group" aria-label="处理方式">
      <button v-for="(label, mode) in modeNames" :key="mode" :class="{active: settings.mode === mode}"
        :aria-pressed="settings.mode === mode"
        :disabled="(mode === 'restore' && !restorationReady) || (usesStyle(mode) && !canAnime)"
        @click="settings.mode = mode">{{ label }}</button>
    </div>

    <template v-if="usesStyle(settings.mode)">
      <div class="field-caption">动漫风格<span>色板仅为示意</span></div>
      <div class="style-options">
        <button v-for="(style, i) in styles" :key="style.id" :disabled="!style.available"
          :class="['style-option', {selected: settings.styleId === style.id}]"
          :aria-pressed="settings.styleId === style.id" @click="settings.styleId = style.id">
          <span :class="['style-swatch', 'swatch-' + i % 3]"><span class="swatch-sun" /><span class="swatch-hill" /></span>
          <span class="style-copy">
            <strong>{{ style.name }}</strong>
            <small>{{ style.available ? style.description : style.unavailable_reason || '该风格暂不可用' }}</small>
          </span>
          <span class="radio-dot"><Icon v-if="settings.styleId === style.id" name="check" :size="12" /></span>
        </button>
      </div>
      <StrengthControl v-model="settings.animeStrength" label="动漫强度" :choices="intensities">
        轻柔保留更多照片细节，鲜明突出动漫风格。
      </StrengthControl>
    </template>
    <div v-if="settings.mode === 'enhance' || settings.mode === 'combined'" class="enhance-controls">
      <div class="field-caption">画面增强
        <button class="text-button" @click="settings.options = defaultOptions()"><Icon name="reset" :size="12" />恢复默认</button>
      </div>
      <label class="range-field" v-for="range in ranges" :key="range.key">
        <span>{{ range.name }} <b>{{ settings.options[range.key].toFixed(range.digits) }}</b></span>
        <input v-model.number="settings.options[range.key]" type="range" :aria-label="range.name"
          :min="range.min" :max="range.max" :step="range.step" />
        <small>{{ range.low }}<span>{{ range.high }}</span></small>
      </label>
      <p v-if="settings.mode === 'combined'" class="hint">先调整画面，再进行动漫化处理。</p>
    </div>
    <StrengthControl v-if="settings.mode === 'restore'" v-model="settings.restorationStrength"
      label="修复强度" :choices="restorationLevels" :disabled="!restorationReady">
      自动降噪并放大 2 倍。轻度保留更多原始纹理，强力可能改变局部细节。严重划痕和缺失内容可能保留。
    </StrengthControl>
    <p v-if="!restorationReady" class="hint">老照片清晰化暂不可用，请先安装 AI 引擎。</p>

    <div v-if="settings.mode === 'video'" class="video-controls">
      <p v-if="videoSource" class="video-source">
        正在使用{{ videoSource.mode === 'restore' ? '清晰化结果' : '图片处理结果' }}
        <button class="text-button" @click="$emit('original')">改用原图</button>
      </p>
      <div role="group" aria-label="人物动作">
        <template v-if="sequences.length">
          <div class="field-caption">连续动作 <span>建议选 5 秒</span></div>
          <div class="motion-options" role="group" aria-label="连续动作">
            <button v-for="preset in sequences" :key="preset.id" :disabled="!videoReady"
              :class="['motion-option', {selected: settings.motionPreset === preset.id}]"
              :aria-label="preset.name" :aria-describedby="'motion-' + preset.id"
              :aria-pressed="settings.motionPreset === preset.id" @click="settings.motionPreset = preset.id">
              <span><strong>{{ preset.name }}</strong><small :id="'motion-' + preset.id">{{ preset.description }}</small></span>
              <span class="radio-dot"><Icon v-if="settings.motionPreset === preset.id" name="check" :size="12" /></span>
            </button>
          </div>
        </template>
        <template v-if="basicMotions.length">
          <div class="field-caption">基础动作</div>
          <div class="basic-motions" role="group" aria-label="基础动作">
            <button v-for="preset in basicMotions" :key="preset.id" :title="preset.description" :disabled="!videoReady"
              :class="{active: settings.motionPreset === preset.id}" :aria-pressed="settings.motionPreset === preset.id"
              @click="settings.motionPreset = preset.id">{{ preset.name }}</button>
          </div>
          <p v-if="selectedBasic" class="hint">{{ selectedBasic.description }}</p>
        </template>
      </div>
      <StrengthControl v-model="settings.motionIntensity" label="动作强度" :choices="intensities" :disabled="!videoReady">
        轻柔适合保留原有神态，鲜明让动作更突出。
      </StrengthControl>
      <div class="duration-field"><span>视频时长</span>
        <div role="group" aria-label="视频时长">
          <button v-for="seconds in [3, 4, 5]" :key="seconds" :disabled="!videoReady"
            :class="{active: settings.duration === seconds}" :aria-pressed="settings.duration === seconds"
            @click="settings.duration = seconds">{{ seconds }} 秒</button>
        </div>
      </div>
      <p class="hint">请选择五官清晰、无遮挡的单人正面照。模糊照片可先做清晰化，再生成无声 MP4。</p>
      <div v-if="!videoReady" class="engine-notice" role="status">
        <strong>动态视频暂不可用</strong><p>{{ videoReason }}</p>
        <button v-if="presetError" class="text-button" @click="$emit('retry')">重新加载动作</button>
        <p v-else-if="presets.length">在项目目录运行 <code>powershell -ExecutionPolicy Bypass -File scripts/setup_video.ps1</code>，安装完成后重启服务。</p>
      </div>
    </div>
  </section>
</template>
