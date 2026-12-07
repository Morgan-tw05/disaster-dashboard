"""把水利署「河川水位測站站況」的下載檔，轉成 backend/data/water_station_meta.json。

用法：
  python tools/build_water_meta.py 下載的檔案.json            # 或 .csv
  python tools/build_water_meta.py 下載的檔案.json --show-fields   # 只列出欄位名稱，不轉換

欄位名稱我沒辦法連線確認，所以先用常見的名稱自動比對。
比對不到時，執行 --show-fields 看實際欄位，再用參數指定，例如：
  --id-field 欄位 --name-field 欄位 --lat-field 欄位 --lng-field 欄位
  --x-field 欄位 --y-field 欄位            （只有 TWD97 TM2 座標時用）
  --l1-field 欄位 --l2-field 欄位 --l3-field 欄位   （一到三級警戒水位）

TM2 座標轉換只支援中央經線 121 度（台灣本島）。澎湖、金門、馬祖用 119 度，需要另外處理。
"""
import argparse
import csv
import json
import math
import sys
from pathlib import Path

CANDIDATES = {
    "id": ["stationno", "stationid", "station_id", "stno", "st_no", "站號", "測站代碼", "測站編號", "測站編碼"],
    "name": ["stationname", "station_name", "name", "中文站名", "站名", "測站名稱"],
    "county": ["county", "countyname", "縣市", "所在縣市", "縣市別"],
    "lat": ["latitude", "lat", "wgs84lat", "緯度"],
    "lng": ["longitude", "lon", "lng", "wgs84lon", "經度"],
    "x": ["twd97x", "twd97_x", "tm2x", "x", "x座標", "twd97tm2x"],
    "y": ["twd97y", "twd97_y", "tm2y", "y", "y座標", "twd97tm2y"],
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


def load_records(path):
    path = Path(path)
    if path.suffix.lower() == ".csv":
        with open(path, encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(data, list):
        return data
    if isinstance(data, dict):  # 有些檔案把清單包在某個欄位裡
        for value in data.values():
            if isinstance(value, list) and value and isinstance(value[0], dict):
                return value
    sys.exit("找不到測站清單：檔案內容不是清單，也找不到包著清單的欄位")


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


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file")
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "data" / "water_station_meta.json"))
    ap.add_argument("--show-fields", action="store_true")
    for kind in CANDIDATES:
        ap.add_argument(f"--{kind}-field")
    args = ap.parse_args()

    records = load_records(args.file)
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
    with_coords = with_alert = converted = 0
    for rec in records:
        sid = str(rec.get(fields["id"], "")).strip()
        if not sid:
            continue
        lat = to_float(rec.get(fields["lat"])) if fields["lat"] else None
        lng = to_float(rec.get(fields["lng"])) if fields["lng"] else None
        if not in_range(lat, lng):
            lat = lng = None
            x = to_float(rec.get(fields["x"])) if fields["x"] else None
            y = to_float(rec.get(fields["y"])) if fields["y"] else None
            if x is not None and y is not None:
                lat, lng = tm2_to_wgs84(x, y)
                if in_range(lat, lng):
                    converted += 1
                else:
                    lat = lng = None
        entry = {"name": str(rec.get(fields["name"], "")).strip() if fields["name"] else sid}
        if fields["county"]:
            entry["county"] = str(rec.get(fields["county"], "")).strip()
        if lat is not None:
            entry["lat"], entry["lng"] = round(lat, 6), round(lng, 6)
            with_coords += 1
        levels = {}
        for kind in ("l1", "l2", "l3"):
            v = to_float(rec.get(fields[kind])) if fields[kind] else None
            if v is not None:
                levels[kind] = v
        if levels:
            entry["alertLevels"] = levels
            with_alert += 1
        result[sid] = entry

    out = Path(args.out)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    total = len(result) - 1
    print(f"\n輸出 {total} 個測站到 {out}")
    print(f"  有座標：{with_coords}（其中 {converted} 個由 TM2 轉換）")
    print(f"  有警戒水位：{with_alert}")
    if with_coords == 0:
        print("\n注意：沒有任何測站取得座標，請用 --show-fields 檢查欄位，再用 --lat-field/--lng-field 或 --x-field/--y-field 指定。")


if __name__ == "__main__":
    main()
