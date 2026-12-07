<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { HISTORY_RANGES, bucketLabel, formatFrame } from '../api/history'

const props = defineProps({
  view: { type: String, required: true }, // 'live' | 'history'
  days: { type: Number, required: true },
  history: { type: Object, default: null },
  index: { type: Number, default: 0 },
  loading: { type: Boolean, default: false },
  error: { type: String, default: '' },
  liveLabel: { type: String, default: '即時' },
})
const emit = defineEmits(['update:view', 'update:days', 'update:index'])

const frames = computed(() => props.history?.frames ?? [])
const last = computed(() => frames.value.length - 1)
const fmt = (iso) => (props.history ? formatFrame(props.history, iso) : '')

// 自動播放：每 0.5 秒往後一格，到最後一格停止
const PLAY_MS = 500
const playing = ref(false)
let timer = null

function stop() {
  playing.value = false
  clearInterval(timer)
  timer = null
}

function togglePlay() {
  if (playing.value) return stop()
  if (props.index >= last.value) emit('update:index', 0) // 已在最後一格就從頭播
  playing.value = true
  timer = setInterval(() => {
    if (props.index >= last.value) return stop()
    emit('update:index', props.index + 1)
  }, PLAY_MS)
}

function onSlide(event) {
  stop()
  emit('update:index', Number(event.target.value))
}

watch(() => [props.view, props.history], stop)
onBeforeUnmount(stop)
</script>

<template>
  <div class="timeline">
    <div class="timeline__bar">
      <div class="seg" role="group" aria-label="檢視模式">
        <button type="button" :aria-pressed="view === 'live'" @click="emit('update:view', 'live')">{{ liveLabel }}</button>
        <button type="button" :aria-pressed="view === 'history'" @click="emit('update:view', 'history')">歷史</button>
      </div>
      <div v-if="view === 'history'" class="seg" role="group" aria-label="時間範圍">
        <button
          v-for="d in HISTORY_RANGES"
          :key="d"
          type="button"
          :aria-pressed="d === days"
          @click="emit('update:days', d)"
        >
          {{ d }} 天
        </button>
      </div>
    </div>

    <template v-if="view === 'history'">
      <p v-if="loading" class="timeline__msg">正在載入歷史資料…</p>
      <p v-else-if="error" class="timeline__msg timeline__msg--error">{{ error }}</p>
      <p v-else-if="!frames.length" class="timeline__msg">
        近 {{ days }} 天沒有歷史資料。有爬到資料的時段才會留下紀錄。
      </p>
      <template v-else>
        <div class="timeline__track">
          <button type="button" class="play" :aria-label="playing ? '暫停播放' : '播放'" @click="togglePlay">
            {{ playing ? '❚❚' : '▶' }}
          </button>
          <input
            type="range"
            min="0"
            :max="last"
            step="1"
            :value="index"
            aria-label="拖曳選擇時間"
            :aria-valuetext="fmt(frames[index])"
            @input="onSlide"
          />
          <output class="timeline__time">{{ fmt(frames[index]) }}</output>
        </div>
        <p class="timeline__meta">
          {{ fmt(frames[0]) }} 至 {{ fmt(frames[last]) }}・{{ frames.length }} 個時間點・{{ bucketLabel(history.bucketMinutes) }}取最高值
        </p>
      </template>
    </template>
  </div>
</template>

<style scoped>
.timeline {
  padding: 10px 14px;
  border-top: 1px solid var(--line);
  background: #fff;
}
.timeline__bar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 14px;
}
.seg {
  display: inline-flex;
  flex-wrap: wrap;
}
.seg button {
  padding: 4px 12px;
  border: 1px solid var(--navy);
  background: #fff;
  color: var(--navy);
  font: inherit;
  font-size: 14px;
  cursor: pointer;
}
.seg button + button {
  margin-left: -1px;
}
.seg button:first-child {
  border-radius: 4px 0 0 4px;
}
.seg button:last-child {
  border-radius: 0 4px 4px 0;
}
.seg button:hover {
  background: var(--hover);
}
.seg button[aria-pressed='true'] {
  background: var(--navy);
  color: #fff;
}
.timeline__track {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 10px;
}
.play {
  flex: none;
  width: 34px;
  height: 34px;
  border: 1px solid var(--navy);
  border-radius: 50%;
  background: #fff;
  color: var(--navy);
  font-size: 12px;
  cursor: pointer;
}
.play:hover {
  background: var(--hover);
}
input[type='range'] {
  flex: 1;
  min-width: 0;
  accent-color: var(--navy);
}
.timeline__time {
  flex: none;
  min-width: 9.5em;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  text-align: right;
}
.timeline__msg,
.timeline__meta {
  margin: 8px 0 0;
  color: var(--muted);
  font-size: 13px;
}
.timeline__msg--error {
  color: var(--st-alert);
}
</style>
