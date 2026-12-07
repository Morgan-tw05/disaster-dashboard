"""把三種資料整理成前端約定的測站格式（GET /stations）。

每個測站：id, type, name, county, lat, lng, value, unit, status, updateTime
          water / rain 另有 trend（最近數筆，舊到新）；rain 另有 rain10min、rain24hr；
          cctv 另有 imageUrl、streamUrl。
"""
from datetime import datetime, timedelta, timezone
from typing import Optional

import config
import db

TYPES = ("water", "rain", "cctv")
_TW = timezone(timedelta(hours=8))


def parse_time(text) -> Optional[datetime]:
    """解析時間字串；沒有時區的視為台灣時間。無法解析回傳 None。"""
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=_TW)


def is_stale(when, now):
    return when is None or now - when > timedelta(minutes=config.STALE_MINUTES)


def judge_water(level, l1, l2, l3):
    """依警戒水位判斷。三級 → 注意；二級、一級 → 警戒；都沒設定 → unknown（不能說它正常）。"""
    alert_levels = [v for v in (l1, l2) if v is not None]
    if alert_levels and level >= min(alert_levels):
        return "alert"
    if l3 is not None and level >= l3:
        return "watch"
    if any(v is not None for v in (l1, l2, l3)):
        return "normal"
    return "unknown"


def judge_rain(r1, r24):
    """依氣象署大雨、豪雨定義（門檻見 config.py）。"""
    if r1 is None and r24 is None:
        return "offline"
    if r24 is not None and r24 >= config.RAIN_ALERT_24HR:
        return "alert"
    if (r1 is not None and r1 >= config.RAIN_WATCH_1HR) or (r24 is not None and r24 >= config.RAIN_WATCH_24HR):
        return "watch"
    return "normal"


def _has_coords(m):
    return m is not None and m["lat"] is not None and m["lng"] is not None


def _water(conn, now):
    meta, trends = db.meta_map(conn, "water"), db.recent_values(conn, "water")
    out, no_coords = [], 0
    for row in db.latest_water(conn):
        sid, m = row["station_id"], meta.get(row["station_id"])
        if not _has_coords(m):
            no_coords += 1
            continue
        when, level = parse_time(row["datetime"]), row["water_level"]
        if level is None or is_stale(when, now):
            status = "offline"
        else:
            status = judge_water(level, m["alert_l1"], m["alert_l2"], m["alert_l3"])
        station = {
            "id": sid, "type": "water", "name": m["name"] or sid, "county": m["county"] or "",
            "lat": m["lat"], "lng": m["lng"], "value": level, "unit": "m", "status": status,
            "updateTime": when.isoformat() if when else "",
        }
        if len(trends.get(sid, [])) >= 2:
            station["trend"] = trends[sid]
        out.append(station)
    return out, {"total": len(out) + no_coords, "shown": len(out), "no_coords": no_coords}


def _rain(conn, now):
    meta, trends = db.meta_map(conn, "rain"), db.recent_values(conn, "rain")
    out, no_coords = [], 0
    for row in db.latest_rain(conn):
        sid, m = row["station_id"], meta.get(row["station_id"])
        if not _has_coords(m):
            no_coords += 1
            continue
        when = parse_time(row["datetime"])
        r1, r24 = row["rain_1hr"], row["rain_24hr"]
        status = "offline" if is_stale(when, now) else judge_rain(r1, r24)
        station = {
            "id": sid, "type": "rain", "name": row["station_name"] or sid, "county": m["county"] or "",
            "lat": m["lat"], "lng": m["lng"], "value": r1, "unit": "mm/hr", "status": status,
            "updateTime": when.isoformat() if when else "",
            "rain10min": row["rain_10min"], "rain24hr": r24,
        }
        if len(trends.get(sid, [])) >= 2:
            station["trend"] = trends[sid]
        out.append(station)
    return out, {"total": len(out) + no_coords, "shown": len(out), "no_coords": no_coords}


def _cctv(conn):
    out, no_coords = [], 0
    for row in db.all_cctv(conn):
        lat, lng = row["latitude"], row["longitude"]
        if not lat or not lng:  # 沒有座標，或是 0（舊資料用 0 代替缺值）
            no_coords += 1
            continue
        image, video = row["image_url"], row["video_url"]
        out.append({
            "id": row["cctv_id"], "type": "cctv",
            "name": row["description"] or row["road_name"] or row["cctv_id"], "county": "",
            "lat": lat, "lng": lng, "value": None, "unit": "",
            # 資料來源沒有「是否運作中」的資訊，只能依有沒有影像網址判斷
            "status": "normal" if (image or video) else "offline",
            "updateTime": "", "imageUrl": image or None, "streamUrl": video or None,
        })
    return out, {"total": len(out) + no_coords, "shown": len(out), "no_coords": no_coords}


def build_stations(types=None, now=None):
    """回傳 (測站清單, 各類型的統計)。"""
    wanted = set(types or TYPES)
    now = now or datetime.now(timezone.utc)
    stations, report = [], {}
    with db.connect() as conn:
        if "water" in wanted:
            items, report["water"] = _water(conn, now)
            stations += items
        if "rain" in wanted:
            items, report["rain"] = _rain(conn, now)
            stations += items
        if "cctv" in wanted:
            items, report["cctv"] = _cctv(conn)
            stations += items
    return stations, report
