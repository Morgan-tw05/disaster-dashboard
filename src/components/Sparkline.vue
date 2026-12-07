<script setup>
import { computed } from 'vue'

const props = defineProps({
  values: { type: Array, required: true }, // 可以有 null（沒資料），線會在那裡斷開
  color: { type: String, default: 'currentColor' },
  highlight: { type: Number, default: -1 }, // 歷史模式：目前時間點的位置，畫一條直線標示
})

const W = 260
const H = 72
const PAD = 8
const isNum = (v) => typeof v === 'number' && Number.isFinite(v)

const geo = computed(() => {
  const v = props.values
  const nums = v.filter(isNum)
  if (nums.length < 2) return null
  const min = Math.min(...nums)
  const max = Math.max(...nums)
  const span = max - min || 1
  const x = (i) => PAD + (i / (v.length - 1)) * (W - PAD * 2)
  const y = (val) => H - PAD - ((val - min) / span) * (H - PAD * 2)

  // 沒資料的地方斷開，不把前後兩段直接連起來，免得看起來像有連續資料
  const segments = []
  let current = []
  v.forEach((val, i) => {
    if (isNum(val)) {
      current.push([x(i), y(val)])
    } else if (current.length) {
      segments.push(current)
      current = []
    }
  })
  if (current.length) segments.push(current)

  const hi = props.highlight
  if (hi >= 0) {
    return { segments, cursor: x(hi), dot: isNum(v[hi]) ? [x(hi), y(v[hi])] : null }
  }
  return { segments, cursor: null, dot: segments.at(-1).at(-1) }
})
</script>

<template>
  <svg v-if="geo" class="spark" :viewBox="`0 0 ${W} ${H}`" role="img" aria-label="數值趨勢">
    <line v-if="geo.cursor !== null" class="cursor" :x1="geo.cursor" :x2="geo.cursor" y1="0" :y2="H" />
    <template v-for="(seg, i) in geo.segments" :key="i">
      <polyline
        v-if="seg.length > 1"
        :points="seg.map((p) => p.join(',')).join(' ')"
        fill="none"
        stroke-width="2.5"
        stroke-linejoin="round"
        stroke-linecap="round"
        :style="{ stroke: color }"
      />
      <circle v-else :cx="seg[0][0]" :cy="seg[0][1]" r="2" :style="{ fill: color }" />
    </template>
    <circle v-if="geo.dot" :cx="geo.dot[0]" :cy="geo.dot[1]" r="4" :style="{ fill: color }" />
  </svg>
</template>

<style scoped>
.spark {
  display: block;
  width: 100%;
  height: auto;
}
.cursor {
  stroke: var(--muted);
  stroke-width: 1;
  stroke-dasharray: 3 3;
}
</style>
