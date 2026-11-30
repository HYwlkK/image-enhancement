<script setup lang="ts">
defineProps<{ name: string; size?: number }>()
const paths: Record<string, string> = {
  sparkle: 'M12 3l2.3 6.7L21 12l-6.7 2.3L12 21l-2.3-6.7L3 12l6.7-2.3L12 3z M20 3v4 M18 5h4',
  upload: 'M12 16V3 M7 8l5-5 5 5 M4 16v5h16v-5',
  image: 'M4 3h16v18H4z M4 17l5-6 4 4 3-3 4 5 M15 7h.01',
  check: 'M5 12l4 4L19 6',
  download: 'M12 3v13 M7 11l5 5 5-5 M4 17v4h16v-4',
  trash: 'M3 6h18 M9 6V3h6v3 M6 6l1 15h10l1-15 M10 10v7 M14 10v7',
  reset: 'M4 10a8 8 0 1 1 1 8 M4 4v6h6',
  clock: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18 M12 7v5l3 2',
  arrow: 'M4 12h16 M14 6l6 6-6 6',
  close: 'M5 5l14 14 M19 5L5 19',
}
</script>
<template>
  <svg :width="size || 20" :height="size || 20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path :d="paths[name] || paths.image" /></svg>
</template>
