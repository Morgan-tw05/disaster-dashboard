import sample from '../data/stations.sample.json'
import stationMeta from '../data/station-meta.json'
import { adaptWaterLevel } from './adapters'
import { STALE_MINUTES } from '../config'
import { formatTime } from '../utils'

// 資料來源模式，在 .env 設定 VITE_DATA_MODE：
//   sample      全部使用示範資料（預設）
//   water-level 水位用 PG2 目前的 GET /water-level（需 station-meta.json 補座標），雨量與 CCTV 仍是示範資料
//   stations    使用 PG2 之後提供的 GET /stations（已合併好、格式與示範資料相同）
export const DATA_MODE = import.meta.env.VITE_DATA_MODE || 'sample'
const BASE = import.meta.env.VITE_API_BASE_URL || ''

const SOURCE_LABEL = { water: '水位', rain: '雨量', cctv: 'CCTV' }

// 把後端 /status 轉成給使用者看的提醒：哪個來源沒抓到、改用手動檔案、有多少測站缺座標
function statusNotices({ sources = [], coverage = {} }) {
  const notices = []
  for (const s of sources) {
    const label = SOURCE_LABEL[s.source]
    if (!label) continue // water_meta 的狀況由下面的 coverage 說明
    if (!s.last_ok) {
      notices.push(`${label}資料尚未取得：${s.message}`)
    } else if (s.last_try !== s.last_ok) {
      notices.push(`${label}最近一次更新失敗，目前顯示 ${formatTime(s.last_ok)} 的資料（${s.message}）`)
    } else if (s.origin && s.origin !== 'live') {
      notices.push(`${label}：${s.message}`)
    }
  }
  if (coverage.water?.no_coords) {
    notices.push(`${coverage.water.no_coords} 個水位站缺少座標，沒有顯示在地圖上（需補 backend/data/water_station_meta.json）。`)
  }
  if (coverage.rain?.no_coords) {
    notices.push(`${coverage.rain.no_coords} 個雨量站缺少座標，沒有顯示在地圖上。`)
  }
  return notices
}

const markSample = (list) => list.map((s) => ({ ...s, sample: true }))

async function getJson(path) {
  let res
  try {
    res = await fetch(`${BASE}${path}`)
  } catch {
    throw new Error('連不到後端 API。請確認後端已啟動，並已開啟 CORS。')
  }
  if (!res.ok) throw new Error(`後端回應錯誤（HTTP ${res.status}）`)
  return res.json()
}

// 回傳 { stations: 測站陣列, notices: 要提醒使用者的訊息 }
export async function fetchStations() {
  if (DATA_MODE === 'stations') {
    const [stations, status] = await Promise.all([
      getJson('/stations'),
      getJson('/status').catch(() => null), // 狀態只是輔助說明，拿不到不影響地圖
    ])
    return { stations, notices: status ? statusNotices(status) : [] }
  }

  if (DATA_MODE === 'water-level') {
    const rows = await getJson('/water-level')
    const { stations, skipped, offline, unknown } = adaptWaterLevel(rows, stationMeta)
    const notices = []
    if (skipped) {
      notices.push(`${skipped} 筆水位資料缺少測站座標，沒有顯示在地圖上。請補齊 src/data/station-meta.json，或改由後端提供 /stations。`)
    }
    if (offline) {
      notices.push(`${offline} 個水位站超過 ${STALE_MINUTES} 分鐘沒更新或沒有數值，已標示為離線。`)
    }
    if (unknown) {
      notices.push(`${unknown} 個水位站沒有警戒水位，狀態標示為「未設警戒值」。`)
    }
    notices.push('雨量站與 CCTV 目前仍是示範資料。')
    const demo = markSample(sample.filter((s) => s.type !== 'water'))
    return { stations: [...stations, ...demo], notices }
  }

  return { stations: markSample(sample), notices: [] }
}
