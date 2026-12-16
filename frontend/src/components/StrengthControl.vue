<script setup lang="ts" generic="T extends string">
defineProps<{label: string; choices: Record<T, string>; disabled?: boolean}>()
const level = defineModel<T>({required: true})
</script>

<template>
  <div class="strength-field">
    <div class="field-caption">{{ label }}</div>
    <div class="basic-motions" role="group" :aria-label="label">
      <button v-for="key in Object.keys(choices) as T[]" :key="key" :disabled="disabled"
        :aria-pressed="level === key" :class="{active: level === key}" @click="level = key">
        {{ choices[key] }}
      </button>
    </div>
    <p class="hint"><slot /></p>
  </div>
</template>
