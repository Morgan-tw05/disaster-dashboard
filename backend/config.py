"""設定。優先順序：環境變數 > backend/.env > 預設值。"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _load_dotenv(path: Path) -> None:
    """簡單的 .env 讀取（不需要額外套件）。已存在的環境變數不會被覆蓋。"""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(BASE_DIR / ".env")


def _env(name, default=""):
    value = os.environ.get(name)
    return default if value is None or value == "" else value


def _env_float(name, default):
    try:
        return float(_env(name, default))
    except ValueError:
        return float(default)


# ---- 檔案位置 ----
DB_PATH = Path(_env("DB_PATH", BASE_DIR / "disaster_data.db"))
# 線上抓不到資料時（例如被對方防火牆擋下）改讀這個資料夾裡手動下載的檔案：
#   water_level.json（水利署）、rainfall.json（氣象署）、cctv.xml（公路局）
MANUAL_DIR = BASE_DIR / "data" / "manual"
WATER_META_FILE = BASE_DIR / "data" / "water_station_meta.json"

# ---- 資料來源 ----
WRA_URL = _env(
    "WRA_URL",
    "https://opendata.wra.gov.tw/api/v2/73c4c3de-4045-4765-abeb-89f9f9cd5ff0?format=JSON&sort=_importdate+asc",
)
CWA_URL = _env("CWA_URL", "https://opendata.cwa.gov.tw/api/v1/rest/datastore/O-A0002-001")
CWA_API_KEY = _env("CWA_API_KEY", "")
CCTV_URL = _env("CCTV_URL", "https://cctv-maintain.thb.gov.tw/opendataCCTVs.xml")
USER_AGENT = _env("USER_AGENT", "Mozilla/5.0 (compatible; disaster-dashboard-student-project)")
REQUEST_TIMEOUT = _env_float("REQUEST_TIMEOUT", 30)

# ---- 更新與過期 ----
REFRESH_MINUTES = _env_float("REFRESH_MINUTES", 10)
STALE_MINUTES = _env_float("STALE_MINUTES", 60)

# 歷史資料（趨勢圖用）保留幾天。每 10 分鐘會新增上千筆，不清理的話資料庫會越來越大。
RETENTION_DAYS = _env_float("RETENTION_DAYS", 7)

# ---- CORS ----
CORS_ORIGINS = [o.strip() for o in _env("CORS_ORIGINS", "").split(",") if o.strip()]

# ---- 雨量狀態門檻（暫定，待 SA 確認）----
# 依氣象署「大雨」「豪雨」定義：
#   大雨：24 小時累積 80 mm 以上，或時雨量 40 mm 以上 → 注意
#   豪雨：24 小時累積 200 mm 以上（或 3 小時累積 100 mm，目前沒有 3 小時資料） → 警戒
RAIN_WATCH_1HR = _env_float("RAIN_WATCH_1HR", 40)
RAIN_WATCH_24HR = _env_float("RAIN_WATCH_24HR", 80)
RAIN_ALERT_24HR = _env_float("RAIN_ALERT_24HR", 200)
