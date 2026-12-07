<script setup>
// 顯示一支 CCTV：即時影像或快照。
// 公路局的即時影像是 MJPEG，<img> 可以直接播，但約每秒 0.5 MB、很耗流量，所以：
//   分頁切到背景就停，改顯示快照；切回來時，原本在播的會自動繼續（使用者自己按暫停的不會）
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = defineProps({
  camera: { type: Object, required: true }, // { id, name, imageUrl, streamUrl }
})

const img = ref(null)
const live = ref(false)
const failed = ref(false)
const snapshotAt = ref(Date.now()) // 加在快照網址後面，每次都拿新的畫面，不用瀏覽器快取的舊圖
let resumeOnShow = false // 因為分頁切到背景才停的，切回來要繼續播
let closing = false

const src = computed(() => {
  if (live.value) return props.camera.streamUrl
  return props.camera.imageUrl ? `${props.camera.imageUrl}?t=${snapshotAt.value}` : ''
})
const snapshotText = computed(() =>
  new Date(snapshotAt.value).toLocaleTimeString('zh-TW', { hour12: false, hour: '2-digit', minute: '2-digit' }),
)

function play() {
  resumeOnShow = false
  if (!props.camera.streamUrl) return
  failed.value = false
  live.value = true
}

function stop() {
  resumeOnShow = false
  live.value = false
  snapshotAt.value = Date.now()
}

// 分頁在背景時先停，切回來再播
function pauseInBackground() {
  stop()
  resumeOnShow = true
}

function onError() {
  if (closing) return
  if (live.value) {
    stop() // 即時影像連不上就退回快照
  } else {
    failed.value = true
  }
}

function onVisibility() {
  if (document.hidden) {
    if (live.value) pauseInBackground()
  } else if (resumeOnShow) {
    play()
  }
}

// 換一支攝影機（例如點了另一個測站）就從頭開始：分頁在前景就直接播，在背景就等切回來再播
watch(
  () => props.camera.id,
  () => {
    failed.value = false
    if (document.hidden) pauseInBackground()
    else play()
  },
  { immediate: true },
)

onMounted(() => document.addEventListener('visibilitychange', onVisibility))
onBeforeUnmount(() => {
  closing = true
  document.removeEventListener('visibilitychange', onVisibility)
  // 元件拿掉時主動清掉網址，確保瀏覽器中斷即時影像的連線，不會在背景繼續下載
  if (img.value) img.value.removeAttribute('src')
})
</script>

<template>
  <div class="cctv-view">
    <img v-if="src && !failed" ref="img" :src="src" :alt="`${camera.name} ${live ? '即時影像' : '快照'}`" @error="onError" />
    <p v-else class="cctv-view__msg">影像暫時無法顯示。</p>
    <div class="cctv-view__bar">
      <span v-if="live" class="cctv-view__live">● 即時影像</span>
      <span v-else>快照 {{ snapshotText }}</span>
      <button v-if="camera.streamUrl" type="button" @click="live ? stop() : play()">
        {{ live ? '暫停' : '▶ 播放即時影像' }}
      </button>
    </div>
  </div>
</template>

<style scoped>
.cctv-view img {
  display: block;
  width: 100%;
  aspect-ratio: 16 / 9;
  object-fit: cover;
  border-radius: 6px;
  background: #e8edf2;
}
.cctv-view__msg {
  display: flex;
  align-items: center;
  justify-content: center;
  margin: 0;
  aspect-ratio: 16 / 9;
  border-radius: 6px;
  background: #e8edf2;
  color: var(--muted);
  font-size: 14px;
}
.cctv-view__bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 6px;
  color: var(--muted);
  font-size: 13px;
}
.cctv-view__live {
  color: var(--st-alert);
  font-weight: 700;
}
.cctv-view__bar button {
  padding: 3px 10px;
  border: 1px solid var(--navy);
  border-radius: 4px;
  background: #fff;
  color: var(--navy);
  font: inherit;
  font-size: 13px;
  cursor: pointer;
}
.cctv-view__bar button:hover {
  background: var(--hover);
}
</style>
