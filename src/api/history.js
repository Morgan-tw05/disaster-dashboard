import { DATA_MODE, getJson, getStatic } from './stations'
import { formatDateTime } from '../utils'

// 歷史時間軸可選的範圍（天），要和後端 history.py 的 RANGES 一致
export const HISTORY_RANGES = [7, 14, 30, 120, 365]

// 只有接後端（stations）或讀匯出檔（static）時才有歷史資料
export const HISTORY_ENABLED = DATA_MODE === 'stations' || DATA_MODE === 'static'

// 格式見 backend/history.py。後端模式打 API，GitHub Pages 讀匯出的靜態檔，內容相同
export function fetchHistory(days) {
  return DATA_MODE === 'static' ? getStatic(`history-${days}.json`) : getJson(`/history?days=${days}`)
}

export function bucketLabel(minutes) {
  return minutes >= 1440 ? '每天' : `每 ${minutes / 60} 小時`
}

export function formatFrame(history, iso) {
  return formatDateTime(iso, { time: history.bucketMinutes < 1440 })
}

const STATUS_BY_CODE = { n: 'normal', w: 'watch', a: 'alert', u: 'unknown', o: 'offline' }

// 把第 index 個時間點轉成跟即時資料一樣的測站格式，地圖、統計、面板都可以直接沿用
export function frameStations(history, index) {
  const time = history.frames[index] ?? ''
  const timeText = formatFrame(history, time)
  const trendCaption = `近 ${history.days} 天，${bucketLabel(history.bucketMinutes)}取最高值`
  return history.stations.map((s) => {
    const code = s.status[index]
    const station = {
      id: s.id,
      type: s.type,
      name: s.name,
      county: s.county,
      lat: s.lat,
      lng: s.lng,
      unit: s.unit,
      value: s.values[index] ?? null,
      // 這個時間點沒有資料（後端沒在執行，或測站沒回報）時，畫成離線
      status: STATUS_BY_CODE[code] ?? 'offline',
      noData: !(code in STATUS_BY_CODE),
      updateTime: time,
      timeText,
      history: true,
      // 雨量站的大字和趨勢圖都是 24 小時累積（見 utils.js 的 mainReading）
      trend: s.rain24hr ?? s.values,
      trendIndex: index,
      trendCaption,
    }
    if (s.rain24hr) station.rain24hr = s.rain24hr[index] ?? null
    return station
  })
}
