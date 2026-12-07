"""歷史時間軸（GET /history?days=N），也是 GitHub Pages 靜態檔 history-N.json 的內容。

每個時間範圍切成固定大小的格子，每格取該時段內的最高值，再依警戒值判斷狀態：

  7 天   每 1 小時   每小時彙整
  14 天  每 2 小時   每小時彙整
  30 天  每 6 小時   每小時彙整
  120 天 每天        每日彙整
  365 天 每天        每日彙整

只列出有資料的格子（後端沒在執行的時段就沒有），每格的值放在各測站的陣列裡，
跟 frames 一一對應，檔案比較小：

{
  "days": 7, "bucketMinutes": 60, "generatedAt": "...",
  "frames": ["2026-12-01T10:00:00+08:00", ...],
  "stations": [
    {"id", "type", "name", "county", "lat", "lng", "unit",
     "values": [2.31, null, ...],      # 每格的最高值，沒資料是 null
     "status": "nnw-a",                # 每格一個字：n 正常 w 注意 a 警戒 u 未設警戒值 o 離線 - 沒資料
     "rain24hr": [...]}                # 只有雨量站：每格最大的 24 小時累積雨量
  ]
}
"""
from datetime import datetime, timedelta, timezone

import db
from stations import judge_rain, judge_water

_TW = timezone(timedelta(hours=8))

# 天數 → 每格幾小時
RANGES = {7: 1, 14: 2, 30: 6, 120: 24, 365: 24}

STATUS_CODE = {"normal": "n", "watch": "w", "alert": "a", "unknown": "u", "offline": "o"}
NO_DATA = "-"


def _round(v, digits):
    return None if v is None else round(v, digits)


def _frame_time(key):
    """'YYYY-MM-DDTHH' 或 'YYYY-MM-DD' → ISO 時間（台灣時間）。"""
    return f"{key}:00:00+08:00" if "T" in key else f"{key}T00:00:00+08:00"


def build_history(days, now=None):
    if days not in RANGES:
        raise ValueError(f"days 只能是 {list(RANGES)}")
    hours = RANGES[days]
    now = (now or datetime.now(_TW)).astimezone(_TW)
    start = now - timedelta(days=days)

    with db.connect() as conn:
        if hours >= 24:
            rows = db.daily_buckets(conn, start.strftime("%Y-%m-%d"))
        else:
            start = start.replace(hour=start.hour // hours * hours)  # 對齊格子開頭，第一格才不會缺一段
            rows = db.hourly_buckets(conn, start.strftime("%Y-%m-%dT%H"), hours)
        metas = {kind: db.meta_map(conn, kind) for kind in ("water", "rain")}

    # 沒有座標的測站畫不到地圖上，跟 /stations 一樣略過
    series = {}
    for r in rows:
        m = metas[r["type"]].get(r["station_id"])
        if m is None or m["lat"] is None or m["lng"] is None:
            continue
        series.setdefault((r["type"], r["station_id"]), {})[r["k"]] = (r["v1"], r["v2"])

    keys = sorted({k for points in series.values() for k in points})
    index = {k: i for i, k in enumerate(keys)}
    n = len(keys)

    out = []
    for (kind, sid), points in sorted(series.items()):
        m = metas[kind][sid]
        values, status = [None] * n, [NO_DATA] * n
        station = {
            "id": sid, "type": kind, "name": m["name"] or sid, "county": m["county"] or "",
            "lat": m["lat"], "lng": m["lng"], "unit": "m" if kind == "water" else "mm/hr",
        }
        if kind == "water":
            for k, (v1, _) in points.items():
                i = index[k]
                values[i] = _round(v1, 2)
                status[i] = STATUS_CODE[judge_water(v1, m["alert_l1"], m["alert_l2"], m["alert_l3"])]
        else:
            r24 = [None] * n
            for k, (v1, v2) in points.items():
                i = index[k]
                values[i], r24[i] = _round(v1, 1), _round(v2, 1)
                status[i] = STATUS_CODE[judge_rain(v1, v2)]
            station["rain24hr"] = r24
        station["values"] = values
        station["status"] = "".join(status)
        out.append(station)

    return {
        "days": days,
        "bucketMinutes": hours * 60,
        "generatedAt": datetime.now(_TW).isoformat(timespec="seconds"),
        "frames": [_frame_time(k) for k in keys],
        "stations": out,
    }
