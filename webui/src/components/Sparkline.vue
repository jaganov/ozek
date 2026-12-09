<script setup lang="ts">
import { computed } from 'vue'

const props = withDefaults(defineProps<{ values: number[]; height?: number; color?: string }>(), {
  height: 60,
  color: '#22d3ee',
})

const W = 300
const path = computed(() => {
  const v = props.values
  if (v.length < 2) return { line: '', area: '' }
  const max = Math.max(...v) || 1
  const step = W / (v.length - 1)
  const pts = v.map((y, i) => [i * step, props.height - 4 - (y / max) * (props.height - 8)])
  const line = pts.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`).join(' ')
  return { line, area: `${line} L${W},${props.height} L0,${props.height} Z` }
})
</script>

<template>
  <svg :viewBox="`0 0 ${W} ${height}`" preserveAspectRatio="none" :style="{ width: '100%', height: `${height}px` }">
    <path v-if="path.area" :d="path.area" :fill="color" fill-opacity="0.12" />
    <path v-if="path.line" :d="path.line" :stroke="color" stroke-width="1.8" fill="none" vector-effect="non-scaling-stroke" />
    <text v-if="!path.line" x="50%" :y="height / 2" text-anchor="middle" fill="#5c6675" font-size="12">no data yet</text>
  </svg>
</template>
