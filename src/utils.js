// 測站主要顯示的數值（詳情的大字、需關注清單）。
// 雨量站用 24 小時累積雨量：狀態主要依它判斷，雨停了 1 小時雨量是 0，但 24 小時累積可能還很高
export function mainReading(station) {
  if (station.type === 'rain') return { value: station.rain24hr ?? null, unit: 'mm', label: '24 小時累積雨量' }
  return { value: station.value ?? null, unit: station.unit, label: '' }
}

export function formatTime(iso) {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return '—'
  return d.toLocaleString('zh-TW', {
    hour12: false,
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    timeZone: 'Asia/Taipei',
  })
}

// 含年份的日期時間，歷史時間軸用（範圍可能跨年）。time: false 時只顯示日期
export function formatDateTime(iso, { time = true } = {}) {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return '—'
  return d.toLocaleString('zh-TW', {
    hour12: false,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    ...(time && { hour: '2-digit', minute: '2-digit' }),
    timeZone: 'Asia/Taipei',
  })
}
