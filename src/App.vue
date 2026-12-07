<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { DATA_MODE, fetchStations } from './api/stations'
import { HISTORY_ENABLED, bucketLabel, fetchHistory, formatFrame, frameStations } from './api/history'
import { RAIN_RULES, REFRESH_MS, STALE_MINUTES } from './config'
import { formatDateTime } from './utils'
import AppHeader from './components/AppHeader.vue'
import LayerPanel from './components/LayerPanel.vue'
import MapView from './components/MapView.vue'
import DetailPanel from './components/DetailPanel.vue'
import TimelineBar from './components/TimelineBar.vue'

const USES_REAL_DATA = DATA_MODE === 'stations' || DATA_MODE === 'static'

// ---- 即時（最新）資料 ----
const liveStations = ref([])
const liveNotices = ref([])
const snapshotTime = ref('') // static 模式：GitHub Actions 匯出資料的時間
const now = ref(Date.now()) // 每 30 秒更新，「幾分鐘前更新」才會跟著跳
const loading = ref(true)
const error = ref('')

// ---- 歷史時間軸 ----
const view = ref('live') // 'live' | 'history'
const historyDays = ref(7)
const history = ref(null)
const frameIndex = ref(0)
const historyLoading = ref(false)
const historyError = ref('')
const historyCache = new Map() // days → 歷史資料，切換範圍時不用重抓

const selectedId = ref(null)
// 真實資料的 CCTV 是公路局全部約 2300 支公路攝影機，全畫會塞滿地圖也很慢，預設先關閉
const visibleLayers = reactive({ water: true, rain: true, cctv: !USES_REAL_DATA })
// 正常的水位站、雨量站預設不畫在地圖上，只留需要注意的測站（左側可以勾選顯示）
const showNormal = ref(false)

// 地圖、統計、面板都看這個：即時模式是最新資料，歷史模式是時間軸目前那一格
const stations = computed(() => {
  if (view.value === 'live') return liveStations.value
  return history.value ? frameStations(history.value, frameIndex.value) : []
})

// 有影像的 CCTV，詳情面板用來找測站附近的攝影機。CCTV 沒有歷史，歷史模式也用最新資料裡的
const cameras = computed(() =>
  liveStations.value.filter((s) => s.type === 'cctv' && s.status !== 'offline' && (s.imageUrl || s.streamUrl)),
)

// 這個篩選不套用在 CCTV：CCTV 沒有數值，狀態只有正常和離線，套用的話整個圖層都會不見。
// 目前選取的測站一律保留，歷史時間軸播放到它恢復正常時，標記才不會突然消失
const visibleStations = computed(() =>
  stations.value.filter(
    (s) =>
      visibleLayers[s.type] &&
      (showNormal.value || s.status !== 'normal' || s.type === 'cctv' || s.id === selectedId.value),
  ),
)
const selectedStation = computed(() => stations.value.find((s) => s.id === selectedId.value) ?? null)

const latestUpdate = computed(() => {
  const times = stations.value.map((s) => Date.parse(s.updateTime)).filter(Number.isFinite)
  return times.length ? new Date(Math.max(...times)).toISOString() : ''
})

// 歷史模式顯示時間軸目前那一格的時間（每天一格時只顯示日期）
const headerTime = computed(() =>
  view.value === 'history' && history.value?.frames.length
    ? formatFrame(history.value, history.value.frames[frameIndex.value])
    : '',
)

// 靜態資料超過這個分鐘數沒更新，標籤改成警告（GitHub Actions 正常是每 10～20 分鐘更新）
const SNAPSHOT_STALE_MINUTES = 60

// 距離上次匯出幾分鐘；不是 static 模式就是 null
const snapshotAge = computed(() => {
  const t = Date.parse(snapshotTime.value)
  return Number.isFinite(t) ? Math.max(0, Math.floor((now.value - t) / 60000)) : null
})
const snapshotStale = computed(() => snapshotAge.value !== null && snapshotAge.value >= SNAPSHOT_STALE_MINUTES)

function ageText(minutes) {
  if (minutes < 1) return '剛剛更新'
  if (minutes < SNAPSHOT_STALE_MINUTES) return `${minutes} 分鐘前更新`
  const hours = Math.floor(minutes / 60)
  return hours < 48 ? `資料已 ${hours} 小時未更新` : `資料已 ${Math.floor(hours / 24)} 天未更新`
}

// 標題旁的標籤：歷史回放、靜態資料多久前更新、示範資料提醒（避免有人把假資料當成真的）
const headerTag = computed(() => {
  if (view.value === 'history') return { text: '歷史回放', tone: 'warn' }
  if (snapshotAge.value !== null) {
    return {
      text: ageText(snapshotAge.value),
      tone: snapshotStale.value ? 'warn' : 'info',
      title: `網頁資料最後更新：${formatDateTime(snapshotTime.value)}`,
    }
  }
  const n = stations.value.filter((s) => s.sample).length
  if (!n) return null
  return { text: n === stations.value.length ? '示範資料，非即時資訊' : '部分為示範資料', tone: 'warn' }
})

// 狀態的判斷標準，放在「資料提醒」最後，只列畫面上有的測站類型
const ruleNotices = computed(() => {
  const types = new Set(stations.value.map((s) => s.type))
  const R = RAIN_RULES
  const rules = []
  if (types.has('rain')) {
    rules.push(
      `雨量判斷標準：24 小時累積 ≥ ${R.alert24hr} mm 為「警戒」（氣象署豪雨標準）；` +
        `24 小時累積 ≥ ${R.watch24hr} mm 或 1 小時 ≥ ${R.watch1hr} mm 為「注意」（大雨標準）。` +
        '雨停後 24 小時累積可能還很高，所以 1 小時雨量是 0 也可能是「注意」。',
    )
  }
  if (types.has('water')) {
    rules.push('水位判斷標準：達三級警戒水位為「注意」，達二級或一級警戒水位為「警戒」；水利署沒有訂警戒水位的站標為「未設警戒值」。')
  }
  if (view.value === 'live' && (types.has('rain') || types.has('water'))) {
    rules.push(`超過 ${STALE_MINUTES} 分鐘沒有更新的測站標為「離線」。`)
  }
  return rules
})

// 資料來源的狀況：即時模式是後端或匯出檔給的提醒，歷史模式是時間軸的說明
const sourceNotices = computed(() => {
  if (view.value === 'live') return liveNotices.value
  const list = []
  if (history.value) {
    list.push(
      `時間軸${bucketLabel(history.value.bucketMinutes)}一格，顯示該時段內的最高值與依此判斷的狀態。`,
      '只有有爬到資料的時段才有紀錄；沒資料的測站畫成離線。',
    )
  }
  list.push('CCTV 沒有歷史資料。')
  return list
})

const notices = computed(() => [...sourceNotices.value, ...ruleNotices.value])

async function load() {
  try {
    const result = await fetchStations()
    liveStations.value = result.stations
    liveNotices.value = result.notices
    snapshotTime.value = result.snapshotTime ?? ''
    now.value = Date.now()
    error.value = ''
    // 歷史資料會隨著更新累積（後端或 GitHub Actions 定時匯出），清掉快取，下次切換範圍時重抓
    historyCache.clear()
  } catch (e) {
    error.value = e.message || '無法取得測站資料，請稍後再試'
  } finally {
    loading.value = false
  }
}

let historyRequest = 0 // 快速切換範圍時，只採用最後一次的結果
async function loadHistory() {
  const days = historyDays.value
  const request = ++historyRequest
  historyError.value = ''
  if (historyCache.has(days)) {
    showHistory(historyCache.get(days))
    return
  }
  historyLoading.value = true
  try {
    const data = await fetchHistory(days)
    if (request !== historyRequest) return
    historyCache.set(days, data)
    showHistory(data)
  } catch (e) {
    if (request !== historyRequest) return
    history.value = null
    historyError.value = e.message || '無法取得歷史資料，請稍後再試'
  } finally {
    if (request === historyRequest) historyLoading.value = false
  }
}

function showHistory(data) {
  history.value = data
  frameIndex.value = Math.max(0, data.frames.length - 1) // 從最新的時間點開始
}

watch([view, historyDays], () => {
  if (view.value === 'history') loadHistory()
})

function toggleLayer(key) {
  visibleLayers[key] = !visibleLayers[key]
}

// 圖層被關掉時，如果目前選取的測站屬於該圖層，就取消選取
watch(visibleLayers, () => {
  if (selectedStation.value && !visibleLayers[selectedStation.value.type]) {
    selectedId.value = null
  }
})

let timer = null
let clock = null
onMounted(() => {
  load()
  // 靜態模式的檔案也會被 GitHub Actions 定時更新，一樣定時重抓
  timer = setInterval(load, REFRESH_MS)
  clock = setInterval(() => (now.value = Date.now()), 30 * 1000)
})
onBeforeUnmount(() => {
  clearInterval(timer)
  clearInterval(clock)
})
</script>

<template>
  <div class="app">
    <AppHeader
      :stations="stations"
      :latest-update="latestUpdate"
      :tag="headerTag"
      :time-label="view === 'history' ? '資料時間' : '資料更新時間'"
      :time-text="headerTime"
    />

    <main class="layout">
      <LayerPanel
        class="layout__side"
        :stations="stations"
        :layers="visibleLayers"
        :selected-id="selectedId"
        :notices="notices"
        :show-normal="showNormal"
        @toggle="toggleLayer"
        @toggle-normal="showNormal = !showNormal"
        @select="selectedId = $event"
      />

      <section class="layout__map" aria-label="地圖">
        <div class="map-area">
          <MapView :stations="visibleStations" :selected-id="selectedId" @select="selectedId = $event" />
          <div v-if="view === 'live' && loading" class="map-note">正在載入測站資料…</div>
          <div v-else-if="view === 'live' && error" class="map-note map-note--error">
            <p>{{ error }}</p>
            <button type="button" @click="load">重新載入</button>
          </div>
        </div>
        <TimelineBar
          v-if="HISTORY_ENABLED"
          v-model:view="view"
          v-model:days="historyDays"
          v-model:index="frameIndex"
          :history="history"
          :loading="historyLoading"
          :error="historyError"
          :live-label="DATA_MODE === 'static' ? '最新' : '即時'"
        />
      </section>

      <DetailPanel class="layout__detail" :station="selectedStation" :cameras="cameras" @close="selectedId = null" />
    </main>
  </div>
</template>
