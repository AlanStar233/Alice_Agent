<template>
  <div class="trend-detail-chart" :style="{ color }">
    <svg
      ref="svgEl"
      :viewBox="`0 0 ${W} ${H}`"
      preserveAspectRatio="xMidYMid meet"
      role="img"
      aria-label="趋势详情图"
      @mousemove="onMouseMove"
      @mouseleave="hoverIndex = -1"
    >
      <g class="chart-grid">
        <line
          v-for="tick in yTicks"
          :key="tick.value"
          :x1="margin.left"
          :x2="W - margin.right"
          :y1="tick.y"
          :y2="tick.y"
        />
      </g>

      <g class="chart-axis">
        <line
          :x1="margin.left"
          :x2="margin.left"
          :y1="margin.top"
          :y2="H - margin.bottom"
        />
        <line
          :x1="margin.left"
          :x2="W - margin.right"
          :y1="H - margin.bottom"
          :y2="H - margin.bottom"
        />
      </g>

      <g class="chart-y-labels">
        <text
          v-for="tick in yTicks"
          :key="`label-${tick.value}`"
          :x="margin.left - 10"
          :y="tick.y + 4"
          text-anchor="end"
        >
          {{ displayValue(tick.value) }}
        </text>
      </g>

      <g class="chart-x-labels">
        <text
          v-for="idx in xTickIndices"
          :key="`x-${idx}`"
          :x="xForIndex(idx)"
          :y="H - margin.bottom + 24"
          :text-anchor="xAnchor(idx)"
        >
          {{ labels[idx] || '' }}
        </text>
      </g>

      <polygon v-if="points.length > 1" :points="areaPoints" class="chart-area" />
      <polyline v-if="points.length > 1" :points="linePoints" class="chart-line" />

      <g class="chart-points">
        <circle
          v-for="(point, idx) in points"
          :key="idx"
          :cx="point.x"
          :cy="point.y"
          :r="hoverIndex === idx ? 5 : 2.6"
          :class="{ 'chart-point--active': hoverIndex === idx }"
        />
      </g>

      <g v-if="hoverPoint" class="chart-hover">
        <line
          :x1="hoverPoint.x"
          :x2="hoverPoint.x"
          :y1="margin.top"
          :y2="H - margin.bottom"
        />
      </g>

      <g v-if="tooltip">
        <rect
          :x="tooltip.x"
          :y="tooltip.y"
          :width="tooltip.width"
          height="30"
          rx="8"
          class="chart-tooltip-bg"
        />
        <text
          :x="tooltip.x + 10"
          :y="tooltip.y + 19"
          class="chart-tooltip-text"
        >
          {{ tooltip.text }}
        </text>
      </g>
    </svg>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'

const props = withDefaults(
  defineProps<{
    values: number[]
    labels: string[]
    color?: string
    integer?: boolean
    formatValue?: (value: number) => string
  }>(),
  {
    color: 'rgb(var(--v-theme-primary))',
    integer: false,
    formatValue: undefined,
  },
)

const W = 760
const H = 300
const margin = { left: 68, right: 24, top: 22, bottom: 42 }
const plotWidth = W - margin.left - margin.right
const plotHeight = H - margin.top - margin.bottom

const normalized = computed(() => props.values.map((value) => Number(value) || 0))
const maxValue = computed(() => {
  const raw = Math.max(0, ...normalized.value)
  if (props.integer) return Math.max(4, Math.ceil(Math.max(1, raw) / 4) * 4)
  if (raw <= 0) return 1
  return raw * 1.12
})

const yTicks = computed(() =>
  [0, 0.25, 0.5, 0.75, 1].map((ratio) => ({
    value: maxValue.value * ratio,
    y: Number((margin.top + plotHeight - ratio * plotHeight).toFixed(2)),
  })),
)

const points = computed(() => {
  const vals = normalized.value
  const count = vals.length
  if (!count) return []
  const step = count > 1 ? plotWidth / (count - 1) : 0
  return vals.map((value, idx) => {
    const x = count > 1 ? margin.left + idx * step : margin.left + plotWidth / 2
    const ratio = maxValue.value ? value / maxValue.value : 0
    const y = margin.top + plotHeight - ratio * plotHeight
    return {
      x: Number(x.toFixed(2)),
      y: Number(y.toFixed(2)),
      value,
      label: props.labels[idx] || `#${idx + 1}`,
    }
  })
})

const linePoints = computed(() => points.value.map((point) => `${point.x},${point.y}`).join(' '))
const areaPoints = computed(() => {
  const pts = points.value
  if (pts.length < 2) return ''
  const baseline = H - margin.bottom
  return `${pts[0].x},${baseline} ${linePoints.value} ${pts[pts.length - 1].x},${baseline}`
})

const xTickIndices = computed(() => {
  const count = props.labels.length
  if (!count) return []
  const maxTicks = 6
  if (count <= maxTicks) return props.labels.map((_, idx) => idx)
  const indices = new Set<number>()
  for (let i = 0; i < maxTicks; i += 1) {
    indices.add(Math.round((i * (count - 1)) / (maxTicks - 1)))
  }
  return [...indices].sort((a, b) => a - b)
})

const svgEl = ref<SVGSVGElement | null>(null)
const hoverIndex = ref(-1)

const hoverPoint = computed(() =>
  hoverIndex.value >= 0 ? points.value[hoverIndex.value] || null : null,
)

const tooltip = computed(() => {
  const point = hoverPoint.value
  if (!point) return null
  const text = `${point.label} · ${displayValue(point.value)}`
  const width = Math.min(340, Math.max(140, text.length * 7.4 + 24))
  let x = point.x - width / 2
  x = Math.max(6, Math.min(W - width - 6, x))
  let y = point.y - 44
  if (y < 4) y = point.y + 16
  return { x, y, width, text }
})

function displayValue(value: number) {
  return props.formatValue ? props.formatValue(value) : String(Math.round(value))
}

function xForIndex(idx: number) {
  if (points.value.length > 1) return points.value[idx]?.x ?? margin.left
  return margin.left + plotWidth / 2
}

function xAnchor(idx: number) {
  const count = props.labels.length
  if (count <= 1) return 'middle'
  if (idx === 0) return 'start'
  if (idx === count - 1) return 'end'
  return 'middle'
}

function onMouseMove(event: MouseEvent) {
  if (!points.value.length || !svgEl.value) return
  const rect = svgEl.value.getBoundingClientRect()
  if (!rect.width) return
  const x = ((event.clientX - rect.left) / rect.width) * W
  let best = 0
  let bestDistance = Number.POSITIVE_INFINITY
  points.value.forEach((point, idx) => {
    const distance = Math.abs(point.x - x)
    if (distance < bestDistance) {
      bestDistance = distance
      best = idx
    }
  })
  hoverIndex.value = best
}
</script>

<style scoped>
.trend-detail-chart {
  width: 100%;
}
svg {
  display: block;
  width: 100%;
  height: auto;
  overflow: visible;
  user-select: none;
}
.chart-grid line {
  stroke: var(--alice-border);
  stroke-width: 1;
  stroke-dasharray: 3 5;
}
.chart-axis line {
  stroke: var(--alice-border);
  stroke-width: 1.2;
}
.chart-y-labels text,
.chart-x-labels text {
  fill: var(--alice-muted);
  font-size: 11px;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
}
.chart-line {
  fill: none;
  stroke: currentColor;
  stroke-width: 2.4;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.chart-area {
  fill: currentColor;
  opacity: 0.12;
}
.chart-points circle {
  fill: currentColor;
  stroke: rgb(var(--v-theme-surface));
  stroke-width: 1.4;
  transition: r 0.12s ease;
}
.chart-point--active {
  filter: drop-shadow(0 0 4px currentColor);
}
.chart-hover line {
  stroke: currentColor;
  stroke-width: 1;
  stroke-dasharray: 4 4;
  opacity: 0.5;
}
.chart-tooltip-bg {
  fill: rgb(var(--v-theme-surface));
  stroke: var(--alice-border);
  stroke-width: 1;
  filter: drop-shadow(0 4px 10px rgba(0, 0, 0, 0.12));
}
.chart-tooltip-text {
  fill: rgb(var(--v-theme-on-surface));
  font-size: 12px;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
}
</style>
