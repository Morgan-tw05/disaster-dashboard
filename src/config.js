// 圖層類型：key 要和資料裡的 type 欄位一致
export const LAYERS = {
  water: { label: '水位站', glyph: '水' },
  rain: { label: '雨量站', glyph: '雨' },
  cctv: { label: 'CCTV', glyph: '影' },
}

// 測站狀態：order 越小越緊急
export const STATUS = {
  alert: { label: '警戒', order: 0 },
  watch: { label: '注意', order: 1 },
  normal: { label: '正常', order: 2 },
  unknown: { label: '未設警戒值', order: 3 },
  offline: { label: '離線', order: 4 },
}

// 地圖初始範圍（涵蓋台灣本島）
export const MAP_BOUNDS = [
  [21.8, 119.9],
  [25.4, 122.1],
]

// 底圖。若要改用國土測繪中心圖磚，替換 url 與 attribution 即可（見 README）
export const TILE = {
  url: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
  attribution:
    '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> 貢獻者',
}

// 自動重新取得資料的間隔（毫秒）
export const REFRESH_MS = 5 * 60 * 1000

// 水位站超過這個分鐘數沒更新就視為離線
// （水利署即時水位最快每 10 分鐘更新一次，且可能因傳輸中斷而停更）
export const STALE_MINUTES = 60

// 點水位站、雨量站時，顯示附近幾公里內、最多幾支 CCTV（公路局的道路攝影機）
export const CCTV_NEARBY_KM = 5
export const CCTV_NEARBY_MAX = 3
// 即時影像（MJPEG）約每秒 0.5 MB，很耗流量：最多連續播放這麼久，之後改回快照，要看再按播放
export const CCTV_LIVE_MS = 3 * 60 * 1000

// 雨量狀態的門檻（mm），只用來在「資料提醒」說明判斷標準；實際判斷在後端，數字要和 backend/config.py 一致
export const RAIN_RULES = { watch1hr: 40, watch24hr: 80, alert24hr: 200 }
