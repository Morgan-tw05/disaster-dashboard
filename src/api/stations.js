import sample from '../data/stations.sample.json'
import stationMeta from '../data/station-meta.json'
import { adaptWaterLevel } from './adapters'
import { STALE_MINUTES } from '../config'
import { formatDateTime, formatTime } from '../utils'

// 資料來源模式，在 .env 設定 VITE_DATA_MODE：
//   sample      全部使用示範資料（預設）
//   water-level 水位用 PG2 目前的 GET /water-level（需 station-meta.json 補座標），雨量與 CCTV 仍是示範資料
//   stations    使用後端的 GET /stations（已合併好、格式與示範資料相同），也可以看歷史時間軸
//   static      GitHub Pages 示範網頁用：讀 public/data/ 裡匯出的靜態檔（npm run export-data），不需要後端
export const DATA_MODE = import.meta.env.VITE_DATA_MODE || 'sample'
const BASE = import.meta.env.VITE_API_BASE_URL || ''
// 靜態檔的位置。BASE_URL 是 vite.config.js 的 base（'./'），部署到 GitHub Pages 子路徑也找得到
const STATIC_BASE = `${import.meta.env.BASE_URL}data/`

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

export async function getJson(path) {
  let res
  try {
    res = await fetch(`${BASE}${path}`)
  } catch {
    throw new Error('連不到後端 API。請確認後端已啟動，並已開啟 CORS。')
  }
  if (!res.ok) {
    const body = await res.json().catch(() => null)
    throw new Error(body?.detail ? `後端回應錯誤：${body.detail}` : `後端回應錯誤（HTTP ${res.status}）`)
  }
  return res.json()
}

// 讀匯出的靜態檔。檔案不存在時，開發伺服器會回傳首頁 HTML 而不是 404，所以用「能不能解析成 JSON」判斷
export async function getStatic(name) {
  const missing = `找不到已匯出的資料（${name}）。GitHub Pages 要等 GitHub Actions 成功更新過一次資料；本機預覽請先執行 npm run export-data。`
  let res
  try {
    // 資料由 GitHub Actions 定時更新，不用瀏覽器快取的舊檔（no-cache 會向伺服器確認，沒變就不重新下載）
    res = await fetch(`${STATIC_BASE}${name}`, { cache: 'no-cache' })
  } catch {
    throw new Error('無法讀取資料檔，請檢查網路連線。')
  }
  if (!res.ok) throw new Error(missing)
  try {
    return JSON.parse(await res.text())
  } catch {
    throw new Error(missing)
  }
}

// 回傳 { stations: 測站陣列, notices: 要提醒使用者的訊息, snapshotTime: 靜態檔的匯出時間（只有 static 模式有） }
export async function fetchStations() {
  if (DATA_MODE === 'static') {
    try {
      const snapshot = await getStatic('latest.json')
      return {
        stations: snapshot.stations,
        notices: [
          `這個網頁沒有連線後端，資料由 GitHub Actions 定時更新（約每 10～20 分鐘，最後更新：${formatDateTime(snapshot.generatedAt)}），會比即時資料慢一些。`,
          // 匯出時一起存的各來源狀態（舊版匯出的檔案沒有）
          ...(snapshot.status ? statusNotices(snapshot.status) : []),
        ],
        // 標題旁依這個時間顯示「幾分鐘前更新」，太久沒更新會變成警告（見 App.vue）
        snapshotTime: snapshot.generatedAt,
      }
    } catch (e) {
      return { stations: markSample(sample), notices: [`${e.message}目前先顯示示範資料。`] }
    }
  }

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
