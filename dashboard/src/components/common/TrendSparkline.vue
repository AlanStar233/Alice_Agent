<template>
  <div class="trend-sparkline" :style="{ height: `${height}px` }">
    <svg :viewBox="`0 0 ${width} ${height}`" preserveAspectRatio="none" role="img">
      <polygon v-if="values.length" :points="areaPoints" class="spark-area" />
      <polyline v-if="values.length" :points="linePoints" class="spark-line" />
      <circle
        v-if="values.length"
        :cx="lastPoint.x"
        :cy="lastPoint.y"
        r="2.4"
        class="spark-dot"
      />
    </svg>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'

const props = withDefaults(
  defineProps<{
    values: number[]
    height?: number
    color?: string
  }>(),
  { height: 54, color: 'rgb(var(--v-theme-primary))' },
)

const width = 240
const pad = 5

const normalized = computed(() => props.values.map((v) => Number(v) || 0))
const maxValue = computed(() => Math.max(1, ...normalized.value))

const points = computed(() => {
  const vals = normalized.value
  if (!vals.length) return []
  const step = vals.length > 1 ? (width - pad * 2) / (vals.length - 1) : 0
  return vals.map((value, idx) => {
    const x = pad + idx * step
    const ratio = value / maxValue.value
    const y = props.height - pad - ratio * (props.height - pad * 2)
    return { x: Number(x.toFixed(2)), y: Number(y.toFixed(2)) }
  })
})

const linePoints = computed(() => points.value.map((p) => `${p.x},${p.y}`).join(' '))
const areaPoints = computed(() => {
  const pts = points.value
  if (!pts.length) return ''
  const bottom = props.height - pad
  return `${pts[0].x},${bottom} ${linePoints.value} ${pts[pts.length - 1].x},${bottom}`
})
const lastPoint = computed(
  () => points.value[points.value.length - 1] || { x: width - pad, y: props.height - pad },
)
</script>

<style scoped>
.trend-sparkline {
  width: 100%;
  color: v-bind(color);
}
svg {
  display: block;
  width: 100%;
  height: 100%;
  overflow: visible;
}
.spark-area {
  fill: currentColor;
  opacity: 0.12;
}
.spark-line {
  fill: none;
  stroke: currentColor;
  stroke-width: 2;
  stroke-linecap: round;
  stroke-linejoin: round;
  vector-effect: non-scaling-stroke;
}
.spark-dot {
  fill: currentColor;
  stroke: rgb(var(--v-theme-surface));
  stroke-width: 1;
}
</style>
