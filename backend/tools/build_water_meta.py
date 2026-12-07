"""把水利署「河川水位測站站況」轉成 backend/data/water_station_meta.json（水位站的名稱、座標、警戒水位）。

用法（在 backend 資料夾執行）：
  python tools/build_water_meta.py                       # 直接從水利署下載再轉換（要在台灣的網路執行）
  python tools/build_water_meta.py 下載的檔案.json        # 或 .csv：用自己下載的檔案
  python tools/build_water_meta.py --show-fields         # 只列出欄位名稱，不轉換

資料集：政府資料開放平臺「河川水位測站站況」https://data.gov.tw/dataset/22227
水利署的站況代碼是「機關代碼 + RV + 站號」（例如 3132020RV1010H001），會自動取出即時水位用的站號（1010H001）。
同一個站號有多筆時（例如舊站廢掉後沿用站號），優先用觀測狀態「現存」的那筆。
原始資料有少數座標填錯（例如臺北的站被填成臺南的位置）：離同流域其他站超過 100 公里的會拿掉座標並列出來。
站況資料沒有警戒水位的站，會再用水利署「警戒水位值」https://data.gov.tw/dataset/36692 補上：
這份沒有站號，用站名＋河川比對，對不準的不補。

欄位會用常見的名稱自動比對。換成其他來源的檔案、比對不到時，執行 --show-fields 看實際欄位，再用參數指定，例如：
  --id-field 欄位 --name-field 欄位 --lat-field 欄位 --lng-field 欄位
  --x-field 欄位 --y-field 欄位            （只有 TWD97 TM2 座標時用）
  --xy-field 欄位                          （TM2 的 X、Y 放在同一欄、用空白隔開時用）
  --l1-field 欄位 --l2-field 欄位 --l3-field 欄位   （一到三級警戒水位）

TM2 座標轉換只支援中央經線 121 度（台灣本島）。澎湖、金門、馬祖用 119 度，需要另外處理。
"""
import argparse
import csv
import json
import math
import re
import statistics
import sys
import urllib.request
from pathlib import Path

# 水利署「河川水位測站站況」（約 850 個站，含已廢站），不定期更新
STATION_URL = "https://opendata.wra.gov.tw/api/v2/c4acc691-7416-40ca-9464-292c0c00da92?format=JSON&sort=_importdate+asc"
# 水利署「警戒水位值」（約 200 站），用來補站況資料沒有的警戒水位。沒有站號，只有站名、流域、河川
ALERT_URL = "https://opendata.wra.gov.tw/api/v2/39ad439a-f7aa-4fd4-b1a7-e4622852cc69?format=JSON&sort=_importdate+asc"
USER_AGENT = "Mozilla/5.0 (compatible; disaster-dashboard-student-project)"

CANDIDATES = {
    "id": ["stationno", "stationid", "station_id", "stno", "st_no", "observatoryidentifier",
           "站號", "測站代碼", "測站編號", "測站編碼"],
    "name": ["stationname", "station_name", "name", "observatoryname", "中文站名", "站名", "測站名稱"],
    "county": ["county", "countyname", "縣市", "所在縣市", "縣市別"],
    "address": ["locationaddress", "address", "地址", "站址"],  # 沒有縣市欄位時，從地址取出縣市
    "state": ["observationstatus", "觀測狀態"],  # 「現存」或「已廢」
    "basin": ["affiliatedbasin", "basinidentifier", "流域代碼"],  # 用來找填錯的座標
    "river": ["rivername", "河川名稱"],  # 用來比對「警戒水位值」
    "lat": ["latitude", "lat", "wgs84lat", "緯度"],
    "lng": ["longitude", "lon", "lng", "wgs84lon", "經度"],
    "x": ["twd97x", "twd97_x", "tm2x", "x", "x座標", "twd97tm2x"],
    "y": ["twd97y", "twd97_y", "tm2y", "y", "y座標", "twd97tm2y"],
    "xy": ["locationbytwd97_xy", "twd97_xy", "twd97xy"],  # X、Y 在同一欄，例如 "310928.30 2790168.45"
    "l1": ["alertlevel1", "warninglevel1", "alert_level1", "一級警戒水位", "一級警戒"],
    "l2": ["alertlevel2", "warninglevel2", "alert_level2", "二級警戒水位", "二級警戒"],
    "l3": ["alertlevel3", "warninglevel3", "alert_level3", "三級警戒水位", "三級警戒"],
}

# GRS80 橢球與 TWD97 TM2（121 度）參數
_A = 6378137.0
_F = 1 / 298.257222101
_E2 = _F * (2 - _F)
_EP2 = _E2 / (1 - _E2)
_K0 = 0.9999
_X0 = 250000.0
_LON0 = math.radians(121.0)


def tm2_to_wgs84(x, y):
    """TWD97 TM2（121 度帶）的 (x 東距, y 北距) → (緯度, 經度)，單位度。
    TWD97 與 WGS84 的差異在公尺等級以下，這裡視為相同。"""
    m = y / _K0
    mu = m / (_A * (1 - _E2 / 4 - 3 * _E2**2 / 64 - 5 * _E2**3 / 256))
    e1 = (1 - math.sqrt(1 - _E2)) / (1 + math.sqrt(1 - _E2))
    phi1 = (
        mu
        + (3 * e1 / 2 - 27 * e1**3 / 32) * math.sin(2 * mu)
        + (21 * e1**2 / 16 - 55 * e1**4 / 32) * math.sin(4 * mu)
        + (151 * e1**3 / 96) * math.sin(6 * mu)
        + (1097 * e1**4 / 512) * math.sin(8 * mu)
    )
    s, c = math.sin(phi1), math.cos(phi1)
    c1 = _EP2 * c * c
    t1 = math.tan(phi1) ** 2
    n1 = _A / math.sqrt(1 - _E2 * s * s)
    r1 = _A * (1 - _E2) / (1 - _E2 * s * s) ** 1.5
    d = (x - _X0) / (n1 * _K0)
    phi = phi1 - (n1 * math.tan(phi1) / r1) * (
        d**2 / 2
        - (5 + 3 * t1 + 10 * c1 - 4 * c1**2 - 9 * _EP2) * d**4 / 24
        + (61 + 90 * t1 + 298 * c1 + 45 * t1**2 - 252 * _EP2 - 3 * c1**2) * d**6 / 720
    )
    lam = _LON0 + (
        d
        - (1 + 2 * t1 + c1) * d**3 / 6
        + (5 - 2 * c1 + 28 * t1 - 3 * c1**2 + 8 * _EP2 + 24 * t1**2) * d**5 / 120
    ) / c
    return math.degrees(phi), math.degrees(lam)


class LoadError(Exception):
    """讀不到資料：下載失敗、不是 JSON、找不到清單。訊息是給使用者看的說明。"""


def download(url):
    print(f"下載 {url}")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=90) as res:
            body = res.read()
    except OSError as e:
        raise LoadError(
            f"下載失敗：{e}\n水利署會擋國外的連線，請在台灣的網路執行；"
            "也可以用瀏覽器打開上面的網址另存檔案，再把檔案路徑傳給這個工具。"
        ) from e
    try:
        data = json.loads(body.decode("utf-8-sig"))
    except ValueError as e:
        raise LoadError("下載到的內容不是 JSON（可能被防火牆擋下），請稍後再試，或改用瀏覽器下載。") from e
    return records_from(data)


def load_records(path):
    """path 可以是檔案路徑或網址。讀不到時丟 LoadError。"""
    if str(path).startswith(("http://", "https://")):
        return download(path)
    path = Path(path)
    if path.suffix.lower() == ".csv":
        with open(path, encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        raise LoadError(f"讀不到 {path}：{e}") from e
    return records_from(data)


def records_from(data):
    if isinstance(data, list):
        return data
    if isinstance(data, dict):  # 有些檔案把清單包在某個欄位裡
        for value in data.values():
            if isinstance(value, list) and value and isinstance(value[0], dict):
                return value
    raise LoadError("找不到測站清單：檔案內容不是清單，也找不到包著清單的欄位")


def pick(keys, kind, override):
    """keys: {小寫欄位名: 原始欄位名}。回傳原始欄位名或 None。"""
    if override:
        return override if override in keys.values() else sys.exit(f"指定的欄位 {override!r} 不在檔案裡")
    for name in CANDIDATES[kind]:
        if name.lower() in keys:
            return keys[name.lower()]
    return None


def to_float(v):
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return None


def in_range(lat, lng):
    return lat is not None and lng is not None and 21 <= lat <= 27 and 118 <= lng <= 123


# 水利署站況的代碼：機關代碼 + RV + 站號
_WRA_ID = re.compile(r"\d+RV([0-9A-Za-z]+)")


def station_id(raw):
    sid = str(raw if raw is not None else "").strip()
    m = _WRA_ID.fullmatch(sid)
    return m.group(1) if m else sid


def split_xy(value):
    parts = re.split(r"[\s,]+", str(value if value is not None else "").strip())
    return (to_float(parts[0]), to_float(parts[1])) if len(parts) == 2 else (None, None)


COUNTIES = {
    "臺北市", "新北市", "基隆市", "桃園市", "新竹市", "新竹縣", "苗栗縣", "臺中市", "彰化縣", "南投縣", "雲林縣",
    "嘉義市", "嘉義縣", "臺南市", "高雄市", "屏東縣", "宜蘭縣", "花蓮縣", "臺東縣", "澎湖縣", "金門縣", "連江縣",
}
# 地址裡的舊縣名、錯字、縣轄市 → 現在的縣市名稱
COUNTY_ALIAS = {
    "臺北縣": "新北市", "桃園縣": "桃園市", "臺中縣": "臺中市", "臺南縣": "臺南市", "高雄縣": "高雄市",
    "苗粟縣": "苗栗縣", "屏東市": "屏東縣", "宜蘭市": "宜蘭縣", "花蓮市": "花蓮縣", "臺東市": "臺東縣",
    "苗栗市": "苗栗縣", "頭份市": "苗栗縣", "竹北市": "新竹縣", "彰化市": "彰化縣", "員林市": "彰化縣",
    "南投市": "南投縣", "斗六市": "雲林縣", "太保市": "嘉義縣", "朴子市": "嘉義縣", "馬公市": "澎湖縣",
}


def county_from_address(address):
    """「台北市中山區…」→「臺北市」（和氣象署雨量站的寫法一致），舊縣名換成現在的。取不到就回傳空字串。"""
    m = re.match(r"\s*(\S{2}[縣市])", str(address or ""))
    if not m:
        return ""
    name = m.group(1).replace("台", "臺", 1)
    name = COUNTY_ALIAS.get(name, name)
    return name if name in COUNTIES else ""


# 同一個流域的站會聚在一起。實際資料裡，正常的站離所屬流域的中心最多約 55 公里，
# 座標填錯的會差到上百公里（例如臺北的中正橋被填成臺南的位置）
OUTLIER_KM = 100


def far_from_basin(entries, basins):
    """回傳 {站號: 離流域中心幾公里}。只檢查有 3 個以上的站有座標的流域，中心取經緯度的中位數。"""
    groups = {}
    for sid, e in entries.items():
        if "lat" in e and basins.get(sid):
            groups.setdefault(basins[sid], []).append(sid)
    far = {}
    for sids in groups.values():
        if len(sids) < 3:
            continue
        mid_lat = statistics.median(entries[s]["lat"] for s in sids)
        mid_lng = statistics.median(entries[s]["lng"] for s in sids)
        for s in sids:
            km = math.hypot(
                (entries[s]["lat"] - mid_lat) * 111.0,
                (entries[s]["lng"] - mid_lng) * 111.0 * math.cos(math.radians(mid_lat)),
            )
            if km > OUTLIER_KM:
                far[s] = km
    return far


def norm_name(name):
    """站名去掉「(即時)」和空白，例如「新磺溪橋(即時)」→「新磺溪橋」。"""
    return re.sub(r"[（(]即時[)）]|\s", "", str(name or ""))


def river_names(text):
    """「宜蘭河(宜蘭溪)」→ {"宜蘭河", "宜蘭溪"}。"""
    return {p for p in re.split(r"[()（）、,，\s]+", str(text or "")) if p}


def fill_alert_levels(result, rivers, alerts):
    """用「警戒水位值」補站況資料沒有的警戒水位，回傳補上的站號。
    這份資料沒有站號，用站名比對。同名的站不少（例如臺北和臺南都有中正橋），所以站的河川
    也要和它的流域或河川名稱對得上；對到不只一筆也不採用，寧可不補也不要補錯。"""
    by_name = {}
    for a in alerts:
        by_name.setdefault(norm_name(a.get("水位站名")), []).append(a)
    filled = []
    for sid, e in result.items():
        if sid.startswith("_") or "alertLevels" in e:
            continue
        station_rivers = river_names(rivers.get(sid))
        matches = [
            a for a in by_name.get(norm_name(e.get("name")), [])
            if station_rivers & (river_names(a.get("流域名稱")) | river_names(a.get("河川名稱")))
        ]
        if len(matches) != 1:
            continue
        a = matches[0]
        levels = {}
        for kind, field in (("l1", "一級警戒水位"), ("l2", "二級警戒水位"), ("l3", "三級警戒水位")):
            v = to_float(a.get(field))
            if v is not None:
                levels[kind] = v
        if levels:
            e["alertLevels"] = levels
            filled.append(sid)
    return filled


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", nargs="?", help="下載的 JSON 或 CSV 檔，或網址。不給就直接從水利署下載")
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "data" / "water_station_meta.json"))
    ap.add_argument("--show-fields", action="store_true")
    ap.add_argument(
        "--alerts",
        help="水利署「警戒水位值」的檔案或網址，用來補站況資料沒有的警戒水位。沒給 file（直接下載站況）時會自動下載",
    )
    for kind in CANDIDATES:
        ap.add_argument(f"--{kind}-field")
    args = ap.parse_args()

    try:
        records = load_records(args.file or STATION_URL)
    except LoadError as e:
        sys.exit(str(e))
    if not records:
        sys.exit("檔案裡沒有任何資料")
    # 欄位名稱取所有資料列的聯集，避免第一列剛好缺欄位
    keys = {}
    for rec in records:
        for k in rec:
            keys.setdefault(str(k).strip().lower(), k)

    if args.show_fields:
        print(f"共 {len(records)} 筆。欄位：")
        for k in records[0]:
            print(f"  {k!r}: {records[0][k]!r}")
        return

    fields = {kind: pick(keys, kind, getattr(args, f"{kind}_field")) for kind in CANDIDATES}
    print("欄位對應：")
    for kind, field in fields.items():
        print(f"  {kind:7} -> {field}")
    if not fields["id"]:
        sys.exit("找不到測站代碼欄位。請用 --show-fields 看實際欄位，再用 --id-field 指定。")

    result = {
        "_說明": "水位站的名稱、座標、警戒水位。以測站代碼為 key。由 tools/build_water_meta.py 產生，可手動修改。"
    }
    states = {}  # 站號 → 觀測狀態，同一個站號有多筆時用來挑
    basins = {}  # 站號 → 流域代碼，用來找填錯的座標
    rivers = {}  # 站號 → 河川名稱，用來比對「警戒水位值」
    converted = set()
    for rec in records:
        sid = station_id(rec.get(fields["id"]))
        if not sid:
            continue
        state = str(rec.get(fields["state"], "")).strip() if fields["state"] else ""
        if sid in states and states[sid] == "現存" and state != "現存":
            continue  # 已經有「現存」的那筆，不要被已廢的舊站蓋掉
        states[sid] = state
        basins[sid] = str(rec.get(fields["basin"], "")).strip() if fields["basin"] else ""
        rivers[sid] = str(rec.get(fields["river"], "")).strip() if fields["river"] else ""
        converted.discard(sid)
        lat = to_float(rec.get(fields["lat"])) if fields["lat"] else None
        lng = to_float(rec.get(fields["lng"])) if fields["lng"] else None
        if not in_range(lat, lng):
            lat = lng = None
            x = to_float(rec.get(fields["x"])) if fields["x"] else None
            y = to_float(rec.get(fields["y"])) if fields["y"] else None
            if (x is None or y is None) and fields["xy"]:
                x, y = split_xy(rec.get(fields["xy"]))
            if x is not None and y is not None:
                lat, lng = tm2_to_wgs84(x, y)
                if in_range(lat, lng):
                    converted.add(sid)
                else:
                    lat = lng = None
        entry = {"name": str(rec.get(fields["name"], "")).strip() if fields["name"] else sid}
        if fields["county"]:
            entry["county"] = str(rec.get(fields["county"], "")).strip()
        elif fields["address"]:
            entry["county"] = county_from_address(rec.get(fields["address"]))
        if lat is not None:
            entry["lat"], entry["lng"] = round(lat, 6), round(lng, 6)
        levels = {}
        for kind in ("l1", "l2", "l3"):
            v = to_float(rec.get(fields[kind])) if fields[kind] else None
            if v is not None:
                levels[kind] = v
        if levels:
            entry["alertLevels"] = levels
        result[sid] = entry

    # 站況資料沒有警戒水位的站，再用「警戒水位值」補。這份只是補充，讀不到就略過
    filled = []
    alerts_src = args.alerts or (ALERT_URL if args.file is None else None)
    if alerts_src:
        try:
            filled = fill_alert_levels(result, rivers, load_records(alerts_src))
        except LoadError as e:
            print(f"\n「警戒水位值」讀不到，略過（只是少補幾站的警戒水位）：{e}")

    # 畫在錯的地方比不畫更危險：離流域中心太遠的座標拿掉，留給人工確認
    far = far_from_basin(result, basins)
    for sid, km in far.items():
        e = result[sid]
        far[sid] = f"{e['name']}：離同流域其他站的中心 {km:.0f} 公里，座標 ({e['lat']}, {e['lng']})"
        del e["lat"], e["lng"]
        converted.discard(sid)

    out = Path(args.out)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    entries = [v for k, v in result.items() if not k.startswith("_")]
    with_coords = sum("lat" in e for e in entries)
    with_alert = sum("alertLevels" in e for e in entries)
    print(f"\n輸出 {len(entries)} 個測站到 {out}")
    if fields["state"]:
        print(f"  現存：{sum(s == '現存' for s in states.values())}（其他是已廢的站，即時水位不會有資料，留著不影響）")
    print(f"  有座標：{with_coords}（其中 {len(converted)} 個由 TM2 轉換）")
    print(f"  有警戒水位：{with_alert}" + (f"（其中 {len(filled)} 個由「警戒水位值」補上）" if filled else ""))
    if far:
        print(f"\n有 {len(far)} 個站的座標離同流域的其他站太遠，可能是原始資料填錯，沒有放座標（不會顯示在地圖上）：")
        for sid, text in sorted(far.items()):
            print(f"  {sid} {text}")
        print("確認正確位置後，可以手動在輸出檔補上 lat、lng（重新執行這個工具會蓋掉手動修改）。")
    if with_coords == 0:
        print("\n注意：沒有任何測站取得座標，請用 --show-fields 檢查欄位，再用 --lat-field/--lng-field 或 --x-field/--y-field 指定。")


if __name__ == "__main__":
    main()
