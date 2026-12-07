"""向外部取得資料並整理成固定格式。

三個資料來源：
  水位  水利署   JSON
  雨量  氣象署   JSON（需要授權碼）
  CCTV  公路局   XML

水利署與公路局的網站有時會拒絕雲端主機（例如 Google Colab）的連線。
線上抓取失敗時，會改讀 data/manual/ 裡手動下載的檔案。
"""
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import requests

import config


class SourceError(Exception):
    """資料來源取得或解析失敗。訊息會原樣顯示在 /status。"""


# ---------- 小工具 ----------
def _num(value):
    """轉成 float；空值或無法轉換回傳 None。"""
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _rain_num(value):
    """雨量：氣象署用負數代表無資料或儀器異常，不是真的雨量，一律視為沒有資料。"""
    n = _num(value)
    return None if n is None or n < 0 else n


def to_iso_tw(text):
    """沒有時區的時間字串視為台灣時間，補上 +08:00。"""
    if not text:
        return None
    text = str(text).strip().replace(" ", "T", 1)
    if re.search(r"(Z|[+-]\d{2}:?\d{2})$", text, re.IGNORECASE):
        return text
    return text + "+08:00"


def _headers():
    return {"User-Agent": config.USER_AGENT}


def http_get(url, params=None):
    try:
        res = requests.get(url, params=params, headers=_headers(), timeout=config.REQUEST_TIMEOUT)
    except requests.RequestException as e:
        raise SourceError(f"連線失敗：{e}") from e
    if res.status_code != 200:
        raise SourceError(f"HTTP {res.status_code}")
    return res


def _json_or_error(res):
    try:
        return res.json()
    except ValueError:
        head = res.text[:200].replace("\n", " ")
        hint = ""
        if "Rejected" in res.text[:500]:
            hint = "（對方防火牆拒絕了這次連線，常見於雲端主機或海外 IP，改在自己的電腦執行通常可以）"
        raise SourceError(f"回傳內容不是 JSON{hint}：{head}")


def _live_or_file(source, fetch, filename, read):
    """先線上抓；失敗就讀手動檔案。回傳 (資料, 來源, 備註)。
    source 列在 OFFLINE_SOURCES 時不連線，直接讀檔案。"""
    path = Path(config.MANUAL_DIR) / filename
    if source in config.OFFLINE_SOURCES:
        if not path.exists():
            raise SourceError(f"依設定不連線，但沒有找到檔案 data/manual/{filename}")
        return read(path), f"file:{filename}", config.OFFLINE_NOTE
    try:
        return fetch(), "live", ""
    except SourceError as err:
        if path.exists():
            return read(path), f"file:{filename}", f"線上抓取失敗，改用手動檔案 {filename}（{err}）"
        raise SourceError(f"{err}（也沒有找到手動檔案 data/manual/{filename}）") from err


def _read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


# ---------- 取得 ----------
def _fetch_water():
    return _json_or_error(http_get(config.WRA_URL))


def _fetch_rain():
    if not config.CWA_API_KEY:
        raise SourceError("尚未設定 CWA_API_KEY（見 .env.example）")
    res = http_get(config.CWA_URL, params={"Authorization": config.CWA_API_KEY, "format": "JSON"})
    return _json_or_error(res)


def _fetch_cctv():
    content = http_get(config.CCTV_URL).content
    if b"Request Rejected" in content[:500]:
        raise SourceError("對方防火牆拒絕了這次連線（Request Rejected）")
    return content


def load_water():
    return _live_or_file("water", _fetch_water, "water_level.json", _read_json)


def load_rain():
    return _live_or_file("rain", _fetch_rain, "rainfall.json", _read_json)


def load_cctv():
    return _live_or_file("cctv", _fetch_cctv, "cctv.xml", lambda p: p.read_bytes())


# ---------- 解析 ----------
def parse_water(items):
    """水利署 JSON → [(station_id, datetime, water_level)]。水位可以是負數（高程基準）。"""
    if not isinstance(items, list):
        raise SourceError("水位資料格式不是預期的清單")
    rows = []
    for item in items:
        sid = item.get("stationid")
        when = to_iso_tw(item.get("datetime"))
        if not sid or not when:
            continue
        rows.append((str(sid).strip(), when, _num(item.get("waterlevel"))))
    return rows


def _wgs84(geo):
    coords = geo.get("Coordinates")
    if isinstance(coords, dict):
        coords = [coords]
    for c in coords or []:
        if isinstance(c, dict) and "WGS84" in str(c.get("CoordinateName", "")).upper():
            lat, lng = _num(c.get("StationLatitude")), _num(c.get("StationLongitude"))
            if lat is not None and lng is not None:
                return lat, lng
    return None, None


def _precip(element, key):
    return _rain_num((element.get(key) or {}).get("Precipitation"))


def parse_rain(payload):
    """氣象署 JSON → (雨量紀錄, 測站基本資料)。

    座標與縣市放在 GeoInfo 裡；這裡用防呆寫法，找不到就留空（該站不會出現在地圖上）。
    """
    if not isinstance(payload, dict):
        raise SourceError("雨量資料格式不是預期的 JSON 物件")
    stations = (payload.get("records") or {}).get("Station")
    if stations is None:
        raise SourceError("雨量資料裡找不到 records.Station（授權碼錯誤，或資料格式改變了？）")

    readings, metas = [], []
    for item in stations:
        sid = item.get("StationId")
        when = to_iso_tw((item.get("ObsTime") or {}).get("DateTime"))
        if not sid or not when:
            continue
        element = item.get("RainfallElement") or {}
        name = item.get("StationName")
        readings.append(
            (sid, name, when, _precip(element, "Past10Min"), _precip(element, "Past1hr"), _precip(element, "Past24hr"))
        )
        geo = item.get("GeoInfo") or {}
        lat, lng = _wgs84(geo)
        metas.append(("rain", sid, name, geo.get("CountyName"), lat, lng, None, None, None))
    return readings, metas


def _local(tag):
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _child_text(elem, name):
    for child in elem:
        if _local(child.tag) == name:
            return (child.text or "").strip() or None
    return None


def parse_cctv(content):
    """公路局 XML → [(cctv_id, road_name, description, lat, lng, direction, mile, video_url, image_url)]。

    不依賴 XML 命名空間的網址，只比對標籤名稱，網址改版也不會壞掉。
    """
    try:
        root = ET.fromstring(content)
    except ET.ParseError as e:
        raise SourceError(f"CCTV XML 解析失敗：{e}") from e
    rows = []
    for elem in root.iter():
        if _local(elem.tag) != "CCTV":
            continue
        cid = _child_text(elem, "CCTVID")
        if not cid:
            continue
        rows.append(
            (
                cid,
                _child_text(elem, "RoadName"),
                _child_text(elem, "SurveillanceDescription"),
                _num(_child_text(elem, "PositionLat")),
                _num(_child_text(elem, "PositionLon")),
                _child_text(elem, "RoadDirection"),
                _child_text(elem, "LocationMile"),
                _child_text(elem, "VideoStreamURL"),
                _child_text(elem, "VideoImageURL"),
            )
        )
    return rows


def load_water_meta():
    """讀 data/water_station_meta.json → station_meta 的資料列。檔案不存在就回傳空清單。"""
    path = Path(config.WATER_META_FILE)
    if not path.exists():
        return []
    data = _read_json(path)
    rows = []
    for sid, m in data.items():
        if str(sid).startswith("_") or not isinstance(m, dict):
            continue
        al = m.get("alertLevels") or {}
        rows.append(
            (
                "water",
                str(sid).strip(),
                m.get("name"),
                m.get("county"),
                _num(m.get("lat")),
                _num(m.get("lng")),
                _num(al.get("l1")),
                _num(al.get("l2")),
                _num(al.get("l3")),
            )
        )
    return rows
