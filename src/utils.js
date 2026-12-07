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
