<script setup>
import { computed } from 'vue'
import { LAYERS, STATUS } from '../config'
import { formatTime, mainReading } from '../utils'
import Sparkline from './Sparkline.vue'

const props = defineProps({
  station: { type: Object, default: null },
})
const emit = defineEmits(['close'])

// 圖層名稱｜縣市；CCTV 沒有縣市資料，就只顯示圖層名稱
const subtitle = computed(() =>
  props.station ? [LAYERS[props.station.type]?.label, props.station.county].filter(Boolean).join('｜') : '',
)
const fmtRain = (v, unit = 'mm') => (v == null ? '—' : `${v} ${unit}`)
const reading = computed(() => (props.station ? mainReading(props.station) : null))
const statusKey = computed(() => (props.station && props.station.status in STATUS ? props.station.status : 'offline'))
// 至少要兩個有數值的點才畫趨勢（歷史資料裡沒資料的時間點是 null）
const hasTrend = computed(
  () => Array.isArray(props.station?.trend) && props.station.trend.filter((v) => typeof v === 'number').length > 1,
)
const trendCaption = computed(() => {
  const s = props.station
  if (!s) return ''
  const caption = s.trendCaption ?? `最近 ${s.trend?.length} 筆資料`
  return s.type === 'rain' ? `${caption}（24 小時累積雨量）` : caption
})
</script>

<template>
  <aside class="panel">
    <div v-if="!station" class="placeholder">
      <h2>測站詳情</h2>
      <p>點選地圖上的測站標記，或從左側「需關注測站」選一個，這裡會顯示數值與趨勢。</p>
    </div>

    <article v-else>
      <header class="head">
        <div>
          <p class="head__sub">{{ subtitle }}</p>
          <h2>{{ station.name }}</h2>
        </div>
        <button class="close" type="button" aria-label="關閉詳情" @click="emit('close')">×</button>
      </header>

      <p class="status">
        <span :class="['badge', `badge--${statusKey}`]">{{ STATUS[statusKey].label }}</span>
        <span v-if="station.sample" class="badge badge--sample">示範資料</span>
      </p>

      <template v-if="station.type !== 'cctv'">
        <p v-if="reading.label" class="value-label">
          {{ reading.label }}{{ station.history ? '（時段最高）' : '' }}
        </p>
        <p :class="['value', { 'value--labelled': reading.label }]">
          <strong>{{ reading.value ?? '—' }}</strong>
          <span>{{ reading.unit }}</span>
        </p>
        <Sparkline
          v-if="hasTrend"
          :values="station.trend"
          :highlight="station.trendIndex ?? -1"
          :color="`var(--st-${statusKey})`"
        />
        <p v-if="hasTrend" class="caption">{{ trendCaption }}</p>
        <p v-if="station.noData" class="hint">這個時間點沒有資料（後端沒有在執行，或測站沒有回報）。</p>
        <p v-else-if="statusKey === 'offline'" class="hint">這個測站的資料已過期或缺漏，數值僅供參考。</p>
        <p v-else-if="statusKey === 'unknown'" class="hint">
          水利署沒有為這個測站訂定警戒水位，所以只顯示水位和趨勢，無法判斷是否達到警戒。
        </p>
      </template>

      <template v-else>
        <div class="cctv">
          <img v-if="station.imageUrl && statusKey !== 'offline'" :src="station.imageUrl" :alt="`${station.name} 即時影像`" />
          <p v-else-if="statusKey === 'offline'">這支攝影機目前離線，無法顯示影像。</p>
          <p v-else>影像來源尚未串接。</p>
        </div>
        <p v-if="station.streamUrl" class="stream">
          <a :href="station.streamUrl" target="_blank" rel="noopener noreferrer">開啟即時影像 ↗</a>
        </p>
      </template>

      <dl class="meta">
        <template v-if="station.type === 'rain'">
          <dt>{{ station.history ? '1 小時雨量（時段最高）' : '1 小時雨量' }}</dt>
          <dd>{{ fmtRain(station.value, 'mm/hr') }}</dd>
          <template v-if="!station.history">
            <dt>10 分鐘雨量</dt>
            <dd>{{ fmtRain(station.rain10min) }}</dd>
          </template>
        </template>
        <dt>{{ station.history ? '時間' : '更新時間' }}</dt>
        <dd>{{ station.timeText ?? formatTime(station.updateTime) }}</dd>
        <dt>測站代碼</dt>
        <dd>{{ station.id }}</dd>
        <dt>座標</dt>
        <dd>{{ station.lat }}, {{ station.lng }}</dd>
      </dl>
    </article>
  </aside>
</template>

<style scoped>
h2 {
  margin: 0;
  font-size: 20px;
  line-height: 1.3;
}
.placeholder h2 {
  margin-bottom: 8px;
  font-size: 14px;
  color: var(--muted);
}
.placeholder p {
  margin: 0;
  color: var(--muted);
  line-height: 1.7;
}
.head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
}
.head__sub {
  margin: 0 0 4px;
  color: var(--muted);
  font-size: 13px;
}
.close {
  flex: none;
  width: 32px;
  height: 32px;
  border: none;
  border-radius: 6px;
  background: none;
  color: var(--muted);
  font-size: 22px;
  line-height: 1;
  cursor: pointer;
}
.close:hover {
  background: var(--hover);
}
.status {
  margin: 12px 0 0;
}
.badge {
  display: inline-block;
  padding: 3px 12px;
  border-radius: 4px;
  font-size: 13px;
  font-weight: 700;
}
.badge--normal { background: #dff5e9; color: #0f6b3d; }
.badge--watch { background: #fff0c2; color: #6e5000; }
.badge--alert { background: #fde0df; color: #9c1f1c; }
.badge--offline { background: #e8ebef; color: #4b5563; }
.badge--unknown { background: #e0ebf7; color: #234a73; }
.badge--sample {
  margin-left: 8px;
  border: 1px solid #c9a227;
  background: #fff;
  color: #6e5000;
  font-weight: 400;
}
.hint {
  margin: 12px 0 0;
  padding: 8px 12px;
  border-left: 3px solid var(--line);
  background: var(--hover);
  color: var(--muted);
  font-size: 13px;
}
.value {
  display: flex;
  align-items: baseline;
  gap: 8px;
  margin: 16px 0 8px;
}
.value-label {
  margin: 16px 0 0;
  color: var(--muted);
  font-size: 13px;
}
.value--labelled {
  margin-top: 4px;
}
.value strong {
  font-size: 44px;
  line-height: 1;
  font-variant-numeric: tabular-nums;
}
.value span {
  color: var(--muted);
}
.caption {
  margin: 4px 0 0;
  color: var(--muted);
  font-size: 12px;
}
.cctv {
  display: flex;
  align-items: center;
  justify-content: center;
  aspect-ratio: 16 / 9;
  margin-top: 16px;
  border-radius: 6px;
  background: #e8ecf0;
  color: var(--muted);
  font-size: 14px;
  text-align: center;
  overflow: hidden;
}
.cctv img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.cctv p {
  margin: 0;
  padding: 0 16px;
}
.stream {
  margin: 8px 0 0;
  font-size: 14px;
}
.meta {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 8px 16px;
  margin: 20px 0 0;
  padding-top: 16px;
  border-top: 1px solid var(--line);
  font-size: 14px;
}
.meta dt {
  color: var(--muted);
}
.meta dd {
  margin: 0;
  word-break: break-all;
}
</style>
