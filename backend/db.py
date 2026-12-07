"""SQLite 資料庫。資料表沿用 PG2 notebook 的設計，另外加上測站基本資料與更新紀錄。"""
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone

import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS water_levels (
    station_id  TEXT NOT NULL,
    datetime    TEXT NOT NULL,
    water_level REAL,
    PRIMARY KEY (station_id, datetime)
);
CREATE TABLE IF NOT EXISTS rainfall (
    station_id   TEXT NOT NULL,
    station_name TEXT,
    datetime     TEXT NOT NULL,
    rain_10min   REAL,
    rain_1hr     REAL,
    rain_24hr    REAL,
    PRIMARY KEY (station_id, datetime)
);
CREATE TABLE IF NOT EXISTS cctv (
    cctv_id       TEXT PRIMARY KEY,
    road_name     TEXT,
    description   TEXT,
    latitude      REAL,
    longitude     REAL,
    direction     TEXT,
    location_mile TEXT,
    video_url     TEXT,
    image_url     TEXT
);
-- 測站基本資料：水位站來自 water_station_meta.json，雨量站來自氣象署
CREATE TABLE IF NOT EXISTS station_meta (
    type       TEXT NOT NULL,
    station_id TEXT NOT NULL,
    name       TEXT,
    county     TEXT,
    lat        REAL,
    lng        REAL,
    alert_l1   REAL,
    alert_l2   REAL,
    alert_l3   REAL,
    PRIMARY KEY (type, station_id)
);
-- 歷史彙整：原始紀錄只留幾天，這兩張表留比較久，給歷史時間軸用（保留天數見 config.py）
--   水位：v_max = 該時段最高水位
--   雨量：v_max = 該時段最大時雨量，r24_max = 該時段最大 24 小時累積雨量
-- 時間是台灣時間字串。主鍵以時間開頭，依時間範圍查詢時只需要讀連續的一段
CREATE TABLE IF NOT EXISTS hourly_summary (
    hour       TEXT NOT NULL,   -- 'YYYY-MM-DDTHH'
    type       TEXT NOT NULL,
    station_id TEXT NOT NULL,
    v_max      REAL,
    r24_max    REAL,
    PRIMARY KEY (hour, type, station_id)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS daily_summary (
    day        TEXT NOT NULL,   -- 'YYYY-MM-DD'
    type       TEXT NOT NULL,
    station_id TEXT NOT NULL,
    v_max      REAL,
    r24_max    REAL,
    PRIMARY KEY (day, type, station_id)
) WITHOUT ROWID;
-- 依時間範圍查詢原始紀錄（彙整、清理）用
CREATE INDEX IF NOT EXISTS idx_water_levels_datetime ON water_levels (datetime);
CREATE INDEX IF NOT EXISTS idx_rainfall_datetime ON rainfall (datetime);
-- 每個資料來源最近一次更新的結果
CREATE TABLE IF NOT EXISTS import_status (
    source   TEXT PRIMARY KEY,
    last_try TEXT,
    last_ok  TEXT,
    origin   TEXT,
    rows     INTEGER,
    message  TEXT
);
"""


@contextmanager
def connect():
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(config.DB_PATH), timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        try:
            conn.execute("PRAGMA journal_mode=WAL")  # 讀寫同時進行時比較不會互相卡住
        except sqlite3.DatabaseError:
            pass
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    with connect() as conn:
        # 開發過程中有一版 daily_summary 的主鍵順序不同（不是時間開頭），改成新結構，資料保留
        row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='daily_summary'").fetchone()
        old_daily = row is not None and "WITHOUT ROWID" not in row[0]
        if old_daily:
            conn.execute("ALTER TABLE daily_summary RENAME TO daily_summary_old")
        conn.executescript(SCHEMA)
        if old_daily:
            conn.execute(
                "INSERT OR REPLACE INTO daily_summary (day, type, station_id, v_max, r24_max) "
                "SELECT day, type, station_id, v_max, r24_max FROM daily_summary_old"
            )
            conn.execute("DROP TABLE daily_summary_old")


def now_iso():
    return datetime.now().astimezone().isoformat(timespec="seconds")


# ---------- 寫入 ----------
def upsert_water(conn, rows):
    conn.executemany(
        "INSERT OR REPLACE INTO water_levels (station_id, datetime, water_level) VALUES (?,?,?)", rows
    )


def upsert_rain(conn, rows):
    conn.executemany(
        "INSERT OR REPLACE INTO rainfall "
        "(station_id, station_name, datetime, rain_10min, rain_1hr, rain_24hr) VALUES (?,?,?,?,?,?)",
        rows,
    )


def upsert_cctv(conn, rows):
    conn.executemany(
        "INSERT OR REPLACE INTO cctv (cctv_id, road_name, description, latitude, longitude, "
        "direction, location_mile, video_url, image_url) VALUES (?,?,?,?,?,?,?,?,?)",
        rows,
    )


def upsert_meta(conn, rows):
    """新值是 NULL 時保留舊值，避免某次抓到不完整的資料就把座標洗掉。"""
    conn.executemany(
        """
        INSERT INTO station_meta (type, station_id, name, county, lat, lng, alert_l1, alert_l2, alert_l3)
        VALUES (?,?,?,?,?,?,?,?,?)
        ON CONFLICT(type, station_id) DO UPDATE SET
            name     = COALESCE(excluded.name, station_meta.name),
            county   = COALESCE(excluded.county, station_meta.county),
            lat      = COALESCE(excluded.lat, station_meta.lat),
            lng      = COALESCE(excluded.lng, station_meta.lng),
            alert_l1 = COALESCE(excluded.alert_l1, station_meta.alert_l1),
            alert_l2 = COALESCE(excluded.alert_l2, station_meta.alert_l2),
            alert_l3 = COALESCE(excluded.alert_l3, station_meta.alert_l3)
        """,
        rows,
    )


def record_status(conn, source, ok, origin=None, rows=None, message=""):
    now = now_iso()
    old = conn.execute(
        "SELECT last_ok, origin, rows FROM import_status WHERE source=?", (source,)
    ).fetchone()
    if ok:
        last_ok = now
    else:  # 失敗時保留上一次成功的紀錄
        last_ok = old["last_ok"] if old else None
        origin = old["origin"] if old else None
        rows = old["rows"] if old else None
    conn.execute(
        "INSERT OR REPLACE INTO import_status (source, last_try, last_ok, origin, rows, message) "
        "VALUES (?,?,?,?,?,?)",
        (source, now, last_ok, origin, rows, message),
    )


def _cutoff_day(days):
    return (datetime.now(timezone(timedelta(hours=8))) - timedelta(days=days)).strftime("%Y-%m-%d")


def prune(conn, days):
    """刪除超過 days 天的水位、雨量原始紀錄。回傳刪除筆數。"""
    cutoff = _cutoff_day(days)
    deleted = 0
    for table in ("water_levels", "rainfall"):
        deleted += conn.execute(f"DELETE FROM {table} WHERE datetime < ?", (cutoff,)).rowcount
    return deleted


def prune_summaries(conn, hourly_days, daily_days):
    """刪除過期的每小時、每日彙整。回傳刪除筆數。"""
    deleted = conn.execute("DELETE FROM hourly_summary WHERE hour < ?", (_cutoff_day(hourly_days),)).rowcount
    deleted += conn.execute("DELETE FROM daily_summary WHERE day < ?", (_cutoff_day(daily_days),)).rowcount
    return deleted


# 原始紀錄的時間字串 → 'YYYY-MM-DDTHH'。資料庫裡的時間都是台灣時間（有 +08:00 或沒有時區），
# 直接取字串的日期與小時，舊資料庫裡用空白分隔、沒有時區的時間也能正確分組
_HOUR_OF = "substr(datetime, 1, 10) || 'T' || substr(datetime, 12, 2)"


def rollup(conn):
    """原始紀錄 → 每小時彙整 → 每日彙整。要在清理原始紀錄之前執行。

    只重算最近的部分（已彙整的最後一小時往前 3 小時、最後一天往前 1 天），每次更新後執行很快；
    往前多算一點，是因為有些測站回報比較慢，資料會晚一點才進來。
    第一次執行（或放進舊資料庫時）會把全部原始紀錄彙整一次。
    """
    last_hour = conn.execute("SELECT MAX(hour) FROM hourly_summary").fetchone()[0]
    since_hour = ""
    if last_hour:
        since_hour = (datetime.strptime(last_hour, "%Y-%m-%dT%H") - timedelta(hours=3)).strftime("%Y-%m-%dT%H")
    # 只算最近幾小時時用時間索引；第一次要算全部，直接掃整張表比逐筆查索引快好幾倍
    scan = "" if since_hour else "NOT INDEXED"
    conn.execute(
        f"""
        INSERT OR REPLACE INTO hourly_summary (hour, type, station_id, v_max, r24_max)
        SELECT {_HOUR_OF} AS h, 'water', station_id, MAX(water_level), NULL
        FROM water_levels {scan}
        WHERE datetime >= ? AND water_level IS NOT NULL
        GROUP BY h, station_id
        """,
        (since_hour,),
    )
    conn.execute(
        f"""
        INSERT OR REPLACE INTO hourly_summary (hour, type, station_id, v_max, r24_max)
        SELECT {_HOUR_OF} AS h, 'rain', station_id, MAX(rain_1hr), MAX(rain_24hr)
        FROM rainfall {scan}
        WHERE datetime >= ? AND (rain_1hr IS NOT NULL OR rain_24hr IS NOT NULL)
        GROUP BY h, station_id
        """,
        (since_hour,),
    )

    last_day = conn.execute("SELECT MAX(day) FROM daily_summary").fetchone()[0]
    since_day = (date.fromisoformat(last_day) - timedelta(days=1)).isoformat() if last_day else ""
    conn.execute(
        """
        INSERT OR REPLACE INTO daily_summary (day, type, station_id, v_max, r24_max)
        SELECT substr(hour, 1, 10) AS d, type, station_id, MAX(v_max), MAX(r24_max)
        FROM hourly_summary
        WHERE hour >= ?
        GROUP BY d, type, station_id
        """,
        (since_day,),
    )


# ---------- 讀取 ----------
def latest_water(conn):
    return conn.execute(
        """
        SELECT w.station_id, w.datetime, w.water_level
        FROM water_levels w
        JOIN (SELECT station_id, MAX(datetime) AS mx FROM water_levels GROUP BY station_id) m
          ON w.station_id = m.station_id AND w.datetime = m.mx
        ORDER BY w.station_id
        """
    ).fetchall()


def latest_rain(conn):
    return conn.execute(
        """
        SELECT r.station_id, COALESCE(m.name, r.station_name) AS station_name, r.datetime,
               r.rain_10min, r.rain_1hr, r.rain_24hr
        FROM rainfall r
        JOIN (SELECT station_id, MAX(datetime) AS mx FROM rainfall GROUP BY station_id) x
          ON r.station_id = x.station_id AND r.datetime = x.mx
        LEFT JOIN station_meta m ON m.type = 'rain' AND m.station_id = r.station_id
        ORDER BY r.station_id
        """
    ).fetchall()


def all_cctv(conn, limit=None):
    sql = (
        "SELECT cctv_id, road_name, description, latitude, longitude, direction, "
        "location_mile, video_url, image_url FROM cctv ORDER BY cctv_id"
    )
    if limit:
        return conn.execute(sql + " LIMIT ?", (int(limit),)).fetchall()
    return conn.execute(sql).fetchall()


def meta_map(conn, kind):
    rows = conn.execute("SELECT * FROM station_meta WHERE type=?", (kind,)).fetchall()
    return {r["station_id"]: r for r in rows}


# 趨勢圖用：每個測站最近幾筆（舊到新）。表名與欄位是固定白名單，不來自使用者輸入。
# 趨勢圖畫哪個數值。雨量畫 24 小時累積：網頁上雨量站的大字是 24 小時累積，狀態也主要依它判斷
_TREND = {"water": ("water_levels", "water_level"), "rain": ("rainfall", "rain_24hr")}


def recent_values(conn, kind, limit=12):
    table, col = _TREND[kind]
    newest = conn.execute(f"SELECT MAX(datetime) FROM {table}").fetchone()[0]
    if not newest:
        return {}
    # 只看最新資料往前 6 小時的紀錄（12 筆 10 分鐘資料只要 2 小時），不然每次都要排序好幾天的資料
    since = (datetime.fromisoformat(newest[:16].replace(" ", "T")) - timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M")
    rows = conn.execute(
        f"""
        SELECT station_id, {col} AS v FROM (
            SELECT station_id, {col}, datetime,
                   ROW_NUMBER() OVER (PARTITION BY station_id ORDER BY datetime DESC) AS rn
            FROM {table} WHERE {col} IS NOT NULL AND datetime >= ?
        ) WHERE rn <= ? ORDER BY station_id, datetime
        """,
        (since, limit),
    ).fetchall()
    out = {}
    for r in rows:
        out.setdefault(r["station_id"], []).append(r["v"])
    return out


def water_history(conn, station_id, limit=48):
    rows = conn.execute(
        "SELECT station_id, datetime, water_level FROM water_levels "
        "WHERE station_id=? ORDER BY datetime DESC LIMIT ?",
        (station_id, int(limit)),
    ).fetchall()
    return list(reversed(rows))


def table_counts(conn):
    return {
        t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        for t in ("water_levels", "rainfall", "hourly_summary", "daily_summary", "cctv", "station_meta")
    }


# ---------- 歷史時間軸 ----------
def hourly_buckets(conn, since, hours):
    """每小時彙整再每 hours 小時一組取最高值。since 是 'YYYY-MM-DDTHH'（台灣時間）。

    回傳 (type, station_id, k, v1, v2)：k 是該組開始的 'YYYY-MM-DDTHH'；
    水位 v1 = 最高水位；雨量 v1 = 最大時雨量、v2 = 最大 24 小時累積。
    """
    h = int(hours)  # 寫進 SQL 的只有整數
    if h == 1:
        return conn.execute(
            "SELECT type, station_id, hour AS k, v_max AS v1, r24_max AS v2 FROM hourly_summary WHERE hour >= ?",
            (since,),
        ).fetchall()
    key = f"substr(hour, 1, 11) || printf('%02d', CAST(substr(hour, 12, 2) AS INTEGER) / {h} * {h})"
    return conn.execute(
        f"""
        SELECT type, station_id, {key} AS k, MAX(v_max) AS v1, MAX(r24_max) AS v2
        FROM hourly_summary WHERE hour >= ?
        GROUP BY k, type, station_id
        """,
        (since,),
    ).fetchall()


def daily_buckets(conn, since_day):
    """每日彙整，格式同 raw_buckets，k 是 'YYYY-MM-DD'。"""
    return conn.execute(
        "SELECT type, station_id, day AS k, v_max AS v1, r24_max AS v2 FROM daily_summary WHERE day >= ?",
        (since_day,),
    ).fetchall()


def read_status(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM import_status ORDER BY source").fetchall()]
