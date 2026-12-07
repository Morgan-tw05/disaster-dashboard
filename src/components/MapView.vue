<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { LAYERS, MAP_BOUNDS, STATUS, TILE } from '../config'

const props = defineProps({
  stations: { type: Array, default: () => [] },
  selectedId: { type: String, default: null },
})
const emit = defineEmits(['select'])

const el = ref(null)

// Leaflet 物件不要放進 ref（避免被 Vue 轉成 Proxy），用一般變數保存
let map = null
let markerLayer = null
let resizeObserver = null
// id → { marker, key }。key 記錄目前圖示的樣子，沒變就不重畫
const markers = new Map()

function pinIcon(station, selected) {
  const status = station.status in STATUS ? station.status : 'offline'
  const glyph = LAYERS[station.type]?.glyph ?? '?'
  const cls = `pin pin--${status}${selected ? ' pin--selected' : ''}`
  return L.divIcon({
    className: 'pin-wrap',
    html: `<span class="${cls}">${glyph}</span>`,
    iconSize: [30, 30],
    iconAnchor: [15, 15],
  })
}

const iconKey = (station, selected) => `${station.type}|${station.status}|${selected}`

// 只更新有變化的標記：拖動歷史時間軸時，每格只有狀態改變的測站需要換圖示，
// 不用把上千個標記全部刪掉重建
function syncMarkers() {
  const seen = new Set()
  for (const s of props.stations) {
    seen.add(s.id)
    const selected = s.id === props.selectedId
    const key = iconKey(s, selected)
    const entry = markers.get(s.id)
    if (!entry) {
      const marker = L.marker([s.lat, s.lng], { icon: pinIcon(s, selected), title: s.name, riseOnHover: true })
      marker.on('click', () => emit('select', s.id))
      marker.setZIndexOffset(selected ? 1000 : 0)
      marker.addTo(markerLayer)
      markers.set(s.id, { marker, key })
    } else if (entry.key !== key) {
      entry.marker.setIcon(pinIcon(s, selected))
      entry.key = key
    }
  }
  for (const [id, entry] of markers) {
    if (!seen.has(id)) {
      markerLayer.removeLayer(entry.marker)
      markers.delete(id)
    }
  }
}

function refreshIcon(id, selected) {
  if (!id) return
  const entry = markers.get(id)
  const station = props.stations.find((s) => s.id === id)
  if (!entry || !station) return
  entry.marker.setIcon(pinIcon(station, selected))
  entry.marker.setZIndexOffset(selected ? 1000 : 0)
  entry.key = iconKey(station, selected)
}

watch(() => props.stations, syncMarkers)

watch(
  () => props.selectedId,
  (id, oldId) => {
    refreshIcon(oldId, false)
    refreshIcon(id, true)
    const station = props.stations.find((s) => s.id === id)
    if (station) map.panTo([station.lat, station.lng])
  },
)

onMounted(() => {
  map = L.map(el.value)
  L.tileLayer(TILE.url, { attribution: TILE.attribution, maxZoom: 19 }).addTo(map)
  map.fitBounds(MAP_BOUNDS)
  markerLayer = L.layerGroup().addTo(map)
  syncMarkers()

  // 版面尺寸改變（例如手機轉向）時，通知 Leaflet 重新計算大小
  resizeObserver = new ResizeObserver(() => map.invalidateSize())
  resizeObserver.observe(el.value)
})

onBeforeUnmount(() => {
  resizeObserver?.disconnect()
  map?.remove()
  map = null
})
</script>

<template>
  <div ref="el" class="map"></div>
</template>

<style scoped>
.map {
  position: absolute;
  inset: 0;
}
</style>
