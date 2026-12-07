"""SQLite 資料庫。資料表沿用 PG2 notebook 的設計，另外加上測站基本資料與更新紀錄。"""
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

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
        conn.executescript(SCHEMA)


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


def prune(conn, days):
    """刪除超過 days 天的水位、雨量歷史紀錄。回傳刪除筆數。"""
    cutoff = (datetime.now(timezone(timedelta(hours=8))) - timedelta(days=days)).strftime("%Y-%m-%d")
    deleted = 0
    for table in ("water_levels", "rainfall"):
        deleted += conn.execute(f"DELETE FROM {table} WHERE substr(datetime, 1, 10) < ?", (cutoff,)).rowcount
    return deleted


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
_TREND = {"water": ("water_levels", "water_level"), "rain": ("rainfall", "rain_1hr")}


def recent_values(conn, kind, limit=12):
    table, col = _TREND[kind]
    rows = conn.execute(
        f"""
        SELECT station_id, {col} AS v FROM (
            SELECT station_id, {col}, datetime,
                   ROW_NUMBER() OVER (PARTITION BY station_id ORDER BY datetime DESC) AS rn
            FROM {table} WHERE {col} IS NOT NULL
        ) WHERE rn <= ? ORDER BY station_id, datetime
        """,
        (limit,),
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
        for t in ("water_levels", "rainfall", "cctv", "station_meta")
    }


def read_status(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM import_status ORDER BY source").fetchall()]
