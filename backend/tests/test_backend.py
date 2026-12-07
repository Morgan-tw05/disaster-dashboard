"""離線測試：不連網路，用假資料驗證解析、匯入、狀態判斷、API。
執行：在 backend 資料夾下 python -m unittest discover -s tests -v
"""
import contextlib
import io
import json
import math
import shutil
import sys
import tempfile
import unittest
import unittest.mock
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import config  # noqa: E402
import db  # noqa: E402
import history  # noqa: E402
import importer  # noqa: E402
import sources  # noqa: E402
import stations as svc  # noqa: E402
import build_water_meta as bwm  # noqa: E402
import export_static  # noqa: E402

TW = timezone(timedelta(hours=8))

# ---- 假資料（欄位結構依 PG2 notebook 的實際輸出；站號與數值是測試用） ----
WATER_JSON = [
    {"stationid": "W-OK", "datetime": "2026-11-20T15:50:00", "waterlevel": "685.12"},   # 有警戒值：watch
    {"stationid": "W-HI", "datetime": "2026-11-20T15:50:00", "waterlevel": "7.6"},      # alert
    {"stationid": "W-NEG", "datetime": "2026-11-20T15:50:00", "waterlevel": "-0.455"},  # 負值、無警戒水位：unknown
    {"stationid": "W-EMPTY", "datetime": "2026-11-20T15:50:00", "waterlevel": ""},      # 無數值：offline
    {"stationid": "W-NOMETA", "datetime": "2026-11-20T15:50:00", "waterlevel": "1.0"},  # 沒有座標：略過
    {"stationid": "", "datetime": "2026-11-20T15:50:00", "waterlevel": "1.0"},          # 沒有站號：丟掉
]
WATER_META = {
    "_說明": "x",
    "W-OK": {"name": "測站一", "county": "甲縣", "lat": 24.1, "lng": 121.1, "alertLevels": {"l1": 700, "l2": 690, "l3": 680}},
    "W-HI": {"name": "測站二", "lat": 24.2, "lng": 121.2, "alertLevels": {"l1": 9, "l2": 7, "l3": 5}},
    "W-NEG": {"name": "測站三", "lat": 24.3, "lng": 121.3},
    "W-EMPTY": {"name": "測站四", "lat": 24.4, "lng": 121.4, "alertLevels": {"l3": 1}},
}


def rain_item(sid, name, obs, p10, p1, p24, geo=True):
    item = {
        "StationId": sid, "StationName": name, "ObsTime": {"DateTime": obs},
        "RainfallElement": {
            "Past10Min": {"Precipitation": p10}, "Past1hr": {"Precipitation": p1}, "Past24hr": {"Precipitation": p24},
        },
    }
    if geo:
        item["GeoInfo"] = {
            "CountyName": "乙市",
            "Coordinates": [
                {"CoordinateName": "TWD67", "StationLatitude": 1.0, "StationLongitude": 2.0},
                {"CoordinateName": "WGS84", "StationLatitude": 23.5, "StationLongitude": 120.5},
            ],
        }
    return item


RAIN_JSON = {"success": "true", "records": {"Station": [
    rain_item("R-WATCH", "雨一", "2026-11-30T16:20:00+08:00", "5", "45.0", "50.0"),
    rain_item("R-ALERT", "雨二", "2026-11-30T16:20:00+08:00", "0", "10", "210"),
    rain_item("R-OK", "雨三", "2026-11-30T16:20:00+08:00", "0.0", "0.0", "0.0"),
    rain_item("R-BAD", "雨四", "2026-11-30T16:20:00+08:00", "-998.00", "-998.00", "-998.00"),
    rain_item("R-NOGEO", "雨五", "2026-11-30T16:20:00+08:00", "0", "0", "0", geo=False),
]}}

CCTV_XML = """<?xml version="1.0" encoding="utf-8"?>
<CCTVList xmlns="http://traffic.transportdata.tw/standard/traffic/schema/">
  <CCTVs>
    <CCTV><CCTVID>C1</CCTVID><RoadName>道路甲</RoadName><SurveillanceDescription>甲 5K</SurveillanceDescription>
      <PositionLat>25.0</PositionLat><PositionLon>121.5</PositionLon><RoadDirection>N</RoadDirection>
      <LocationMile>5K</LocationMile><VideoStreamURL>http://x/s</VideoStreamURL><VideoImageURL>http://x/i.jpg</VideoImageURL></CCTV>
    <CCTV><CCTVID>C2</CCTVID><RoadName>道路乙</RoadName><PositionLat>24.0</PositionLat><PositionLon>120.5</PositionLon></CCTV>
    <CCTV><CCTVID>C3</CCTVID><RoadName>沒座標</RoadName></CCTV>
    <CCTV><RoadName>沒有編號</RoadName></CCTV>
  </CCTVs>
</CCTVList>""".encode("utf-8")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "manual").mkdir()
        config.DB_PATH = self.tmp / "t.db"
        config.MANUAL_DIR = self.tmp / "manual"
        config.WATER_META_FILE = self.tmp / "meta.json"
        config.CWA_API_KEY = "test-key"
        config.STALE_MINUTES = 60
        config.RETENTION_DAYS = 36500  # 測試用的假資料日期固定，避免被清理機制刪掉
        config.OFFLINE_SOURCES = set()
        self._orig = (sources.http_get, sources._fetch_rain)
        # 模擬水利署、公路局擋掉連線（像在 Colab 上遇到的狀況）
        def blocked(url, params=None):
            raise sources.SourceError("回傳內容不是 JSON（對方防火牆拒絕了這次連線）")
        sources.http_get = blocked
        sources._fetch_rain = lambda: RAIN_JSON
        (self.tmp / "manual" / "water_level.json").write_text(json.dumps(WATER_JSON), encoding="utf-8")
        (self.tmp / "manual" / "cctv.xml").write_bytes(CCTV_XML)
        config.WATER_META_FILE.write_text(json.dumps(WATER_META, ensure_ascii=False), encoding="utf-8")

    def tearDown(self):
        sources.http_get, sources._fetch_rain = self._orig
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestParsing(unittest.TestCase):
    def test_water(self):
        rows = sources.parse_water(WATER_JSON)
        self.assertEqual(len(rows), 5)  # 沒有站號的被丟掉
        self.assertEqual(rows[0], ("W-OK", "2026-11-20T15:50:00+08:00", 685.12))
        self.assertEqual(rows[2][2], -0.455)  # 負值保留
        self.assertIsNone(rows[3][2])         # 空字串 → None

    def test_to_iso_tw(self):
        self.assertEqual(sources.to_iso_tw("2026-11-20 15:50:00"), "2026-11-20T15:50:00+08:00")
        self.assertEqual(sources.to_iso_tw("2026-11-30T16:20:00+08:00"), "2026-11-30T16:20:00+08:00")
        self.assertEqual(sources.to_iso_tw("2026-11-30T08:20:00Z"), "2026-11-30T08:20:00Z")
        self.assertIsNone(sources.to_iso_tw(None))

    def test_rain(self):
        readings, metas = sources.parse_rain(RAIN_JSON)
        by = {r[0]: r for r in readings}
        self.assertEqual(by["R-WATCH"][4], 45.0)
        self.assertIsNone(by["R-BAD"][4])  # -998 是無資料，不是雨量
        meta = {m[1]: m for m in metas}
        self.assertEqual((meta["R-OK"][4], meta["R-OK"][5]), (23.5, 120.5))  # 取 WGS84，不是 TWD67
        self.assertEqual(meta["R-OK"][3], "乙市")
        self.assertEqual((meta["R-NOGEO"][4], meta["R-NOGEO"][5]), (None, None))

    def test_rain_bad_payload(self):
        with self.assertRaises(sources.SourceError):
            sources.parse_rain({"success": "false"})
        with self.assertRaises(sources.SourceError):
            sources.parse_rain([])

    def test_cctv(self):
        rows = sources.parse_cctv(CCTV_XML)
        self.assertEqual([r[0] for r in rows], ["C1", "C2", "C3"])  # 沒有編號的被丟掉
        self.assertEqual((rows[0][3], rows[0][4]), (25.0, 121.5))
        self.assertEqual(rows[0][7:], ("http://x/s", "http://x/i.jpg"))
        self.assertEqual((rows[2][3], rows[2][4]), (None, None))
        with self.assertRaises(sources.SourceError):
            sources.parse_cctv(b"not xml <<<")


class TestJudge(unittest.TestCase):
    def test_water(self):
        self.assertEqual(svc.judge_water(685.12, 700, 690, 680), "watch")
        self.assertEqual(svc.judge_water(690, 700, 690, 680), "alert")
        self.assertEqual(svc.judge_water(5, 10, 8, 6), "normal")
        self.assertEqual(svc.judge_water(-0.4, None, None, None), "unknown")
        self.assertEqual(svc.judge_water(9, 10, None, None), "normal")

    def test_rain(self):
        self.assertEqual(svc.judge_rain(45, 50), "watch")
        self.assertEqual(svc.judge_rain(10, 85), "watch")
        self.assertEqual(svc.judge_rain(10, 210), "alert")
        self.assertEqual(svc.judge_rain(0, 0), "normal")
        self.assertEqual(svc.judge_rain(None, None), "offline")

    def test_parse_time(self):
        self.assertEqual(svc.parse_time("2026-11-20T15:50:00").utcoffset(), timedelta(hours=8))
        self.assertIsNone(svc.parse_time("壞掉"))


class TestImportAndBuild(Base):
    def test_import_with_fallback(self):
        summary = importer.refresh_all()
        self.assertTrue(summary["water"]["ok"])
        self.assertTrue(summary["water"]["origin"].startswith("file:"))   # 線上被擋，改用手動檔案
        self.assertIn("線上抓取失敗", summary["water"]["message"])
        self.assertEqual(summary["rain"]["origin"], "live")
        self.assertTrue(summary["cctv"]["origin"].startswith("file:"))
        self.assertEqual(summary["water_meta"]["rows"], 4)

    def test_one_source_failing_does_not_break_others(self):
        (self.tmp / "manual" / "water_level.json").unlink()  # 水位：線上被擋、也沒有手動檔案
        summary = importer.refresh_all()
        self.assertFalse(summary["water"]["ok"])
        self.assertIn("也沒有找到手動檔案", summary["water"]["message"])
        self.assertTrue(summary["rain"]["ok"])
        self.assertTrue(summary["cctv"]["ok"])

    def test_failure_keeps_old_data_and_last_ok(self):
        importer.refresh_all()
        (self.tmp / "manual" / "water_level.json").unlink()
        importer.refresh_all()
        with db.connect() as conn:
            st = {s["source"]: s for s in db.read_status(conn)}
            self.assertEqual(db.table_counts(conn)["water_levels"], 5)
        self.assertIsNotNone(st["water"]["last_ok"])
        self.assertIn("手動檔案", st["water"]["message"])

    def test_missing_cwa_key(self):
        config.CWA_API_KEY = ""
        sources._fetch_rain = self._orig[1]
        summary = importer.refresh_all()
        self.assertFalse(summary["rain"]["ok"])
        self.assertIn("CWA_API_KEY", summary["rain"]["message"])

    def test_build_stations(self):
        importer.refresh_all()
        now = datetime(2026, 11, 20, 16, 0, tzinfo=TW)  # 水位資料 10 分鐘前
        data, report = svc.build_stations(now=now)
        by = {s["id"]: s for s in data}

        self.assertEqual(by["W-OK"]["status"], "watch")
        self.assertEqual(by["W-OK"]["updateTime"], "2026-11-20T15:50:00+08:00")
        self.assertEqual(by["W-HI"]["status"], "alert")
        self.assertEqual(by["W-NEG"]["status"], "unknown")
        self.assertEqual(by["W-EMPTY"]["status"], "offline")
        self.assertNotIn("W-NOMETA", by)
        self.assertEqual(report["water"], {"total": 5, "shown": 4, "no_coords": 1})

        # 雨量資料是 11/30 的，相對於 now(11/20) 在未來，不算過期
        self.assertEqual(by["R-WATCH"]["status"], "watch")
        self.assertEqual(by["R-ALERT"]["status"], "alert")
        self.assertEqual(by["R-OK"]["status"], "normal")
        self.assertEqual(by["R-BAD"]["status"], "offline")
        self.assertEqual(by["R-WATCH"]["rain24hr"], 50.0)
        self.assertEqual(report["rain"]["no_coords"], 1)

        self.assertEqual(by["C1"]["status"], "normal")
        self.assertEqual(by["C1"]["imageUrl"], "http://x/i.jpg")
        self.assertEqual(by["C2"]["status"], "offline")  # 沒有影像網址
        self.assertNotIn("C3", by)
        self.assertEqual(report["cctv"], {"total": 3, "shown": 2, "no_coords": 1})

        for s in data:  # 前端需要的欄位都在
            for key in ("id", "type", "name", "county", "lat", "lng", "value", "unit", "status", "updateTime"):
                self.assertIn(key, s)

    def test_stale_becomes_offline(self):
        importer.refresh_all()
        now = datetime(2026, 11, 20, 17, 30, tzinfo=TW)  # 水位資料已 100 分鐘
        by = {s["id"]: s for s in svc.build_stations(["water"], now=now)[0]}
        self.assertEqual({s["status"] for s in by.values()}, {"offline"})

    def test_types_filter(self):
        importer.refresh_all()
        data, report = svc.build_stations(["cctv"])
        self.assertEqual({s["type"] for s in data}, {"cctv"})
        self.assertEqual(list(report), ["cctv"])

    def test_trend_accumulates(self):
        importer.refresh_all()
        with db.connect() as conn:  # 同一測站多一筆較新的資料
            db.upsert_water(conn, [("W-OK", "2026-11-20T16:00:00+08:00", 686.0)])
        now = datetime(2026, 11, 20, 16, 5, tzinfo=TW)
        by = {s["id"]: s for s in svc.build_stations(["water"], now=now)[0]}
        self.assertEqual(by["W-OK"]["trend"], [685.12, 686.0])
        self.assertEqual(by["W-OK"]["value"], 686.0)   # 取最新一筆
        self.assertNotIn("trend", by["W-HI"])          # 只有一筆不給趨勢

    def test_rain_trend_is_24hr(self):
        importer.refresh_all()
        with db.connect() as conn:  # 雨停了（1 小時 0），24 小時累積還在
            db.upsert_rain(conn, [("R-WATCH", "雨一", "2026-11-30T16:30:00+08:00", 0.0, 0.0, 88.0)])
        now = datetime(2026, 11, 30, 16, 35, tzinfo=TW)
        by = {s["id"]: s for s in svc.build_stations(["rain"], now=now)[0]}
        r = by["R-WATCH"]
        self.assertEqual(r["trend"], [50.0, 88.0])  # 趨勢圖畫 24 小時累積，不是 1 小時雨量
        self.assertEqual((r["value"], r["rain24hr"], r["status"]), (0.0, 88.0, "watch"))

    def test_prune_old_history(self):
        importer.refresh_all()
        with db.connect() as conn:
            db.upsert_water(conn, [("W-OK", "2005-01-01T00:00:00+08:00", 1.0)])
            db.upsert_rain(conn, [("R-OK", "x", "2005-01-01T00:00:00+08:00", 0, 0, 0)])
            # 保留 5000 天（約 13 年）：只有 2005 年的兩筆會被刪，匯入的測試資料（2026 年）還在
            self.assertEqual(db.prune(conn, 5000), 2)
            self.assertEqual(db.table_counts(conn)["water_levels"], 5)
            # 保留 0 天：今天以前的全部刪掉
            self.assertGreater(db.prune(conn, 0), 0)

    def test_old_pg2_db_is_compatible(self):
        """PG2 在 Colab 建的舊資料庫（沒有 station_meta 等新表）也能直接使用。"""
        import sqlite3
        conn = sqlite3.connect(config.DB_PATH)
        conn.executescript(
            "CREATE TABLE water_levels (station_id TEXT, datetime TEXT, water_level REAL, PRIMARY KEY (station_id, datetime));"
            "CREATE TABLE rainfall (station_id TEXT, station_name TEXT, datetime TEXT, rain_10min REAL, rain_1hr REAL, rain_24hr REAL, PRIMARY KEY (station_id, datetime));"
            "CREATE TABLE cctv (cctv_id TEXT PRIMARY KEY, road_name TEXT, description TEXT, latitude REAL, longitude REAL, direction TEXT, location_mile TEXT, video_url TEXT, image_url TEXT);"
            "INSERT INTO water_levels VALUES ('W-OK', '2026-11-20T15:50:00', 685.12);"
            "INSERT INTO rainfall VALUES ('R-OLD', '舊雨量站', '2026-11-30T16:20:00+08:00', 0, 0, 0);"
            "INSERT INTO cctv VALUES ('C9', '道路', '描述', 25.0, 121.5, 'N', '1K', '', 'http://x/i.jpg');"
        )
        conn.commit()
        conn.close()
        db.init_db()
        now = datetime(2026, 11, 20, 16, 0, tzinfo=TW)
        with db.connect() as c:
            db.upsert_meta(c, sources.load_water_meta())
        data, report = svc.build_stations(now=now)
        ids = {s["id"] for s in data}
        self.assertIn("W-OK", ids)
        self.assertIn("C9", ids)
        self.assertNotIn("R-OLD", ids)  # 舊資料庫沒有雨量站座標
        self.assertEqual(report["rain"]["no_coords"], 1)


class TestHistory(Base):
    """歷史時間軸：分組取最高值、狀態代碼、每日彙整、匯出靜態檔。"""

    NOW = datetime(2026, 11, 21, 0, 0, tzinfo=TW)

    def setUp(self):
        super().setUp()
        config.HOURLY_RETENTION_DAYS = 36500
        config.DAILY_RETENTION_DAYS = 36500
        db.init_db()
        with db.connect() as conn:  # W-OK 警戒值：l1 700、l2 690、l3 680
            db.upsert_water(conn, [
                ("W-OK", "2026-11-18T09:00:00+08:00", 701.0),  # alert
                ("W-OK", "2026-11-20T12:10:00", 671.0),        # 舊資料庫沒有時區的時間；normal
                ("W-OK", "2026-11-20T14:00:00+08:00", 681.0),  # 同一小時取最高 → watch
                ("W-OK", "2026-11-20T14:40:00+08:00", 679.0),
                ("W-NOMETA", "2026-11-19T03:00:00+08:00", 1.0),  # 沒有座標，不能產生時間點
            ])
        # 再匯入：水位 2026-11-20T15:50、雨量 2026-11-30T16:20，並第一次產生每日彙整
        importer.refresh_all()

    def test_hourly(self):
        h = history.build_history(7, now=self.NOW)
        self.assertEqual(h["bucketMinutes"], 60)
        self.assertEqual(h["frames"], [
            "2026-11-18T09:00:00+08:00", "2026-11-20T12:00:00+08:00", "2026-11-20T14:00:00+08:00",
            "2026-11-20T15:00:00+08:00", "2026-11-30T16:00:00+08:00",
        ])
        by = {s["id"]: s for s in h["stations"]}
        self.assertEqual(set(by), {"W-OK", "W-HI", "W-NEG", "R-WATCH", "R-ALERT", "R-OK"})
        self.assertEqual(by["W-OK"]["values"], [701.0, 671.0, 681.0, 685.12, None])
        self.assertEqual(by["W-OK"]["status"], "anww-")
        self.assertEqual(by["W-HI"]["status"], "---a-")
        self.assertEqual(by["W-NEG"]["status"], "---u-")
        self.assertEqual(by["R-ALERT"]["status"], "----a")
        self.assertEqual(by["R-ALERT"]["rain24hr"], [None, None, None, None, 210.0])
        self.assertEqual(by["R-WATCH"]["values"][-1], 45.0)
        self.assertNotIn("rain24hr", by["W-OK"])
        for s in h["stations"]:
            self.assertEqual(len(s["values"]), len(h["frames"]))
            self.assertEqual(len(s["status"]), len(h["frames"]))

    def test_two_hour_buckets(self):
        h = history.build_history(14, now=self.NOW)
        self.assertEqual(h["frames"][:3], [
            "2026-11-18T08:00:00+08:00", "2026-11-20T12:00:00+08:00", "2026-11-20T14:00:00+08:00",
        ])
        by = {s["id"]: s for s in h["stations"]}
        self.assertEqual(by["W-OK"]["values"][:3], [701.0, 671.0, 685.12])  # 14:00、14:40、15:50 同一格

    def test_range_start(self):
        h = history.build_history(7, now=datetime(2026, 11, 26, 0, 0, tzinfo=TW))
        self.assertEqual(h["frames"][0], "2026-11-20T12:00:00+08:00")  # 11/18 已超出 7 天

    def test_daily_survives_raw_pruning(self):
        h = history.build_history(120, now=self.NOW)
        self.assertEqual(h["frames"], [
            "2026-11-18T00:00:00+08:00", "2026-11-20T00:00:00+08:00", "2026-11-30T00:00:00+08:00",
        ])
        by = {s["id"]: s for s in h["stations"]}
        self.assertEqual(by["W-OK"]["values"], [701.0, 685.12, None])
        self.assertEqual(by["W-OK"]["status"], "aw-")
        self.assertEqual(by["R-ALERT"]["rain24hr"], [None, None, 210.0])

        h7 = history.build_history(7, now=self.NOW)
        with db.connect() as conn:  # 原始紀錄全部清掉，歷史時間軸還在
            db.prune(conn, 0)
        self.assertEqual(history.build_history(120, now=self.NOW), {**h, "generatedAt": unittest.mock.ANY})
        self.assertEqual(history.build_history(7, now=self.NOW), {**h7, "generatedAt": unittest.mock.ANY})
        with db.connect() as conn:  # 每小時彙整過期了，每日彙整還在
            db.prune_summaries(conn, 0, 36500)
        self.assertEqual(history.build_history(7, now=self.NOW)["frames"], [])
        self.assertEqual(len(history.build_history(120, now=self.NOW)["frames"]), 3)

    def test_rollup_is_incremental(self):
        with db.connect() as conn:
            db.upsert_water(conn, [
                ("W-OK", "2026-11-30T17:00:00+08:00", 702.0),  # 新的一小時
                ("W-HI", "2026-11-30T15:50:00+08:00", 1.0),    # 晚到的資料（比已彙整的最後一小時早）
            ])
        importer.maintain_history()
        h = history.build_history(7, now=self.NOW)
        self.assertEqual(h["frames"][-3:], [
            "2026-11-30T15:00:00+08:00", "2026-11-30T16:00:00+08:00", "2026-11-30T17:00:00+08:00",
        ])
        by = {s["id"]: s for s in h["stations"]}
        self.assertEqual(by["W-OK"]["values"][-1], 702.0)
        self.assertEqual(by["W-HI"]["values"][-3], 1.0)
        by = {s["id"]: s for s in history.build_history(120, now=self.NOW)["stations"]}
        self.assertEqual(by["W-OK"]["values"][-1], 702.0)
        self.assertEqual(by["W-OK"]["status"][-1], "a")

    def test_migrate_old_daily_summary(self):
        """開發中舊版的 daily_summary（主鍵不是時間開頭）會自動改成新結構，資料保留。"""
        import sqlite3
        with db.connect() as conn:
            conn.execute("DROP TABLE daily_summary")
            conn.execute(
                "CREATE TABLE daily_summary (type TEXT NOT NULL, station_id TEXT NOT NULL, day TEXT NOT NULL, "
                "v_max REAL, r24_max REAL, PRIMARY KEY (type, station_id, day))"
            )
            conn.execute("INSERT INTO daily_summary VALUES ('water', 'W-OK', '2026-10-01', 700.5, NULL)")
        db.init_db()
        conn = sqlite3.connect(config.DB_PATH)
        sql = conn.execute("SELECT sql FROM sqlite_master WHERE name='daily_summary'").fetchone()[0]
        rows = conn.execute("SELECT day, type, station_id, v_max FROM daily_summary").fetchall()
        conn.close()
        self.assertIn("WITHOUT ROWID", sql)
        self.assertEqual(rows, [("2026-10-01", "water", "W-OK", 700.5)])

    def test_bad_range(self):
        with self.assertRaises(ValueError):
            history.build_history(8)

    def test_export_static(self):
        out = self.tmp / "public-data"
        with contextlib.redirect_stdout(io.StringIO()):
            files = export_static.export(out)
        self.assertEqual(
            sorted(p.name for p in out.iterdir()),
            sorted(["latest.json"] + [f"history-{d}.json" for d in history.RANGES]),
        )
        latest = json.loads((out / "latest.json").read_text(encoding="utf-8"))
        self.assertIn("generatedAt", latest)
        self.assertEqual({s["type"] for s in latest["stations"]}, {"water", "rain", "cctv"})
        # 各來源的更新狀態一起匯出，靜態網頁才能提醒哪個來源沒更新
        self.assertLessEqual({"water", "rain", "cctv"}, {s["source"] for s in latest["status"]["sources"]})
        self.assertIn("water", latest["status"]["coverage"])
        h365 = json.loads((out / "history-365.json").read_text(encoding="utf-8"))
        self.assertEqual(h365, files["history-365.json"])
        self.assertEqual(h365["bucketMinutes"], 1440)


class TestOfflineSources(Base):
    """GitHub Actions 連不到水利署：水位改讀台灣的電腦抓好的檔案，不連線。"""

    def setUp(self):
        super().setUp()
        self.calls = []

        def track(url, params=None):
            self.calls.append(url)
            raise sources.SourceError("回傳內容不是 JSON（對方防火牆拒絕了這次連線）")

        sources.http_get = track
        config.OFFLINE_SOURCES = {"water"}
        self._note = config.OFFLINE_NOTE
        config.OFFLINE_NOTE = "水位由台灣的電腦轉送"

    def tearDown(self):
        config.OFFLINE_SOURCES = set()
        config.OFFLINE_NOTE = self._note
        super().tearDown()

    def test_reads_file_without_connecting(self):
        summary = importer.refresh_all()
        self.assertTrue(summary["water"]["ok"])
        self.assertEqual(summary["water"]["origin"], "file:water_level.json")
        self.assertEqual(summary["water"]["message"], "水位由台灣的電腦轉送")
        self.assertNotIn(config.WRA_URL, self.calls)
        self.assertIn(config.CCTV_URL, self.calls)  # 沒列在 OFFLINE_SOURCES 的照常連線

    def test_missing_file(self):
        (config.MANUAL_DIR / "water_level.json").unlink()
        summary = importer.refresh_all()
        self.assertFalse(summary["water"]["ok"])
        self.assertIn("依設定不連線", summary["water"]["message"])
        self.assertNotIn(config.WRA_URL, self.calls)

    def test_export_with_refresh(self):
        out = self.tmp / "public-data"
        log = io.StringIO()
        with contextlib.redirect_stdout(log):
            export_static.main(["--out", str(out), "--refresh"])
        self.assertIn("water  5 筆（file:water_level.json）", log.getvalue())
        latest = json.loads((out / "latest.json").read_text(encoding="utf-8"))
        water = next(s for s in latest["status"]["sources"] if s["source"] == "water")
        self.assertEqual(water["message"], "水位由台灣的電腦轉送")
        self.assertTrue(any(s["type"] == "water" for s in latest["stations"]))


class TestTM2(unittest.TestCase):
    @staticmethod
    def forward(lat, lng):
        """獨立實作的正向轉換（Snyder），用來驗證反向公式。"""
        a, e2, ep2, k0 = bwm._A, bwm._E2, bwm._EP2, bwm._K0
        phi, lam = math.radians(lat), math.radians(lng)
        n = a / math.sqrt(1 - e2 * math.sin(phi) ** 2)
        t, c, aa = math.tan(phi) ** 2, ep2 * math.cos(phi) ** 2, (lam - bwm._LON0) * math.cos(phi)
        m = a * (
            (1 - e2 / 4 - 3 * e2**2 / 64 - 5 * e2**3 / 256) * phi
            - (3 * e2 / 8 + 3 * e2**2 / 32 + 45 * e2**3 / 1024) * math.sin(2 * phi)
            + (15 * e2**2 / 256 + 45 * e2**3 / 1024) * math.sin(4 * phi)
            - (35 * e2**3 / 3072) * math.sin(6 * phi)
        )
        x = bwm._X0 + k0 * n * (aa + (1 - t + c) * aa**3 / 6 + (5 - 18 * t + t**2 + 72 * c - 58 * ep2) * aa**5 / 120)
        y = k0 * (m + n * math.tan(phi) * (aa**2 / 2 + (5 - t + 9 * c + 4 * c**2) * aa**4 / 24
                                           + (61 - 58 * t + t**2 + 600 * c - 330 * ep2) * aa**6 / 720))
        return x, y

    def test_roundtrip(self):
        for lat, lng in [(25.03, 121.56), (23.5, 120.8), (22.6, 120.3), (24.8, 121.75), (23.9, 121.6)]:
            x, y = self.forward(lat, lng)
            lat2, lng2 = bwm.tm2_to_wgs84(x, y)
            self.assertAlmostEqual(lat, lat2, places=6)
            self.assertAlmostEqual(lng, lng2, places=6)

    def test_central_meridian(self):
        _, lng = bwm.tm2_to_wgs84(250000.0, 2770000.0)
        self.assertAlmostEqual(lng, 121.0, places=9)  # x=250000 就在 121 度經線上

    def test_scale(self):
        x1, y1 = self.forward(25.0, 121.0)
        x2, _ = self.forward(25.0, 121.01)
        meters = x2 - x1  # 0.01 度經度在 25 度緯度約 1.0 公里
        self.assertTrue(1000 < meters < 1020, meters)
        lat, _ = bwm.tm2_to_wgs84(250000.0, y1)
        self.assertAlmostEqual(lat, 25.0, places=6)


class TestBuildWaterMetaTool(unittest.TestCase):
    def run_tool(self, argv):
        import io
        from contextlib import redirect_stdout
        old = sys.argv
        sys.argv = ["build_water_meta.py"] + argv
        buf = io.StringIO()
        try:
            with redirect_stdout(buf):
                bwm.main()
        finally:
            sys.argv = old
        return buf.getvalue()

    def test_json_with_latlng_and_tm2(self):
        tmp = Path(tempfile.mkdtemp())
        x, y = TestTM2.forward(24.5, 121.2)
        data = [
            {"StationNo": "A1", "StationName": "甲站", "Latitude": "24.1", "Longitude": "121.1",
             "AlertLevel1": "10", "AlertLevel2": "8", "AlertLevel3": "6"},
            {"StationNo": "A2", "StationName": "乙站", "TWD97X": str(x), "TWD97Y": str(y)},
            {"StationNo": "A3", "StationName": "丙站"},
        ]
        src, out = tmp / "in.json", tmp / "out.json"
        src.write_text(json.dumps(data), encoding="utf-8")
        text = self.run_tool([str(src), "--out", str(out)])
        res = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(res["A1"]["lat"], 24.1)
        self.assertEqual(res["A1"]["alertLevels"], {"l1": 10.0, "l2": 8.0, "l3": 6.0})
        self.assertAlmostEqual(res["A2"]["lat"], 24.5, places=5)
        self.assertAlmostEqual(res["A2"]["lng"], 121.2, places=5)
        self.assertNotIn("lat", res["A3"])
        self.assertIn("有座標：2", text)
        shutil.rmtree(tmp)

    def test_csv_and_override(self):
        tmp = Path(tempfile.mkdtemp())
        src, out = tmp / "in.csv", tmp / "out.json"
        src.write_text("站別,名稱,北緯,東經\nB1,乙,24.2,121.3\n", encoding="utf-8-sig")
        self.run_tool([str(src), "--out", str(out), "--id-field", "站別", "--name-field", "名稱",
                       "--lat-field", "北緯", "--lng-field", "東經"])
        res = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual((res["B1"]["lat"], res["B1"]["lng"]), (24.2, 121.3))
        shutil.rmtree(tmp)

    @staticmethod
    def wra_station(code, name, lat, lng, state="現存", basin="1140", address="台北市中山區", l1="", l2="", l3="",
                    river="淡水河"):
        """水利署「河川水位測站站況」的格式（欄位名稱依實際下載的資料）。"""
        x, y = TestTM2.forward(lat, lng)
        return {
            "observatoryidentifier": code, "observatoryname": name, "observationstatus": state,
            "affiliatedbasin": basin, "locationaddress": address, "locationbytwd97_xy": f"{x:.2f} {y:.2f}",
            "alertlevel1": l1, "alertlevel2": l2, "alertlevel3": l3, "rivername": river,
        }

    def test_fill_alert_levels_from_second_dataset(self):
        tmp = Path(tempfile.mkdtemp())
        s = self.wra_station
        stations = [
            s("3132020RV1430H068", "千義橋(即時)", 24.0, 120.7, basin="1430", river="烏溪"),
            s("3132020RV2560H027", "宜蘭橋", 24.75, 121.75, basin="2560", river="宜蘭河(宜蘭溪)"),
            s("3132020RV1630H026", "中正橋", 23.1, 120.3, basin="1630", river="曾文溪"),
            s("3132020RV1140H029", "台北橋", 25.05, 121.5, l1="8.5", l2="6.7"),
            s("3132020RV1510H001", "同名橋", 23.8, 120.6, basin="1510", river="濁水溪"),
        ]
        alerts = [  # 「警戒水位值」的格式：沒有站號
            # 支流的站：流域名稱對得上就算
            {"水位站名": "千義橋", "流域名稱": "烏溪", "河川名稱": "貓羅溪",
             "一級警戒水位": "98.5", "二級警戒水位": "96.9", "三級警戒水位": ""},
            {"水位站名": "宜蘭橋", "流域名稱": "蘭陽溪", "河川名稱": "宜蘭河",
             "一級警戒水位": "10.2", "二級警戒水位": "8.3", "三級警戒水位": ""},
            # 同名但在別的河（臺北的中正橋），不能補到臺南的中正橋
            {"水位站名": "中正橋", "流域名稱": "淡水河", "河川名稱": "新店溪",
             "一級警戒水位": "10.5", "二級警戒水位": "8.3", "三級警戒水位": "5.4"},
            # 站況資料已經有的，不要被蓋掉
            {"水位站名": "台北橋", "流域名稱": "淡水河", "河川名稱": "淡水河",
             "一級警戒水位": "99", "二級警戒水位": "", "三級警戒水位": ""},
            # 對到兩筆，分不出是哪一筆，不補
            {"水位站名": "同名橋", "流域名稱": "濁水溪", "河川名稱": "濁水溪", "一級警戒水位": "1"},
            {"水位站名": "同名橋", "流域名稱": "濁水溪", "河川名稱": "清水溪", "一級警戒水位": "2"},
        ]
        src, alert_src, out = tmp / "in.json", tmp / "alerts.json", tmp / "out.json"
        src.write_text(json.dumps(stations, ensure_ascii=False), encoding="utf-8")
        alert_src.write_text(json.dumps(alerts, ensure_ascii=False), encoding="utf-8")
        text = self.run_tool([str(src), "--alerts", str(alert_src), "--out", str(out)])
        res = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(res["1430H068"]["alertLevels"], {"l1": 98.5, "l2": 96.9})
        self.assertEqual(res["2560H027"]["alertLevels"], {"l1": 10.2, "l2": 8.3})
        self.assertNotIn("alertLevels", res["1630H026"])
        self.assertEqual(res["1140H029"]["alertLevels"], {"l1": 8.5, "l2": 6.7})
        self.assertNotIn("alertLevels", res["1510H001"])
        self.assertIn("其中 2 個由「警戒水位值」補上", text)

        # 只給站況檔案時不會自己去下載「警戒水位值」；指定的檔案讀不到也照樣輸出，只是不補
        out.unlink()
        with unittest.mock.patch.object(bwm.urllib.request, "urlopen") as urlopen:
            text = self.run_tool([str(src), "--out", str(out)])
        urlopen.assert_not_called()
        self.assertNotIn("alertLevels", json.loads(out.read_text(encoding="utf-8"))["1430H068"])
        text = self.run_tool([str(src), "--alerts", str(tmp / "missing.json"), "--out", str(out)])
        self.assertIn("「警戒水位值」讀不到，略過", text)
        shutil.rmtree(tmp)

    def test_wra_station_format(self):
        tmp = Path(tempfile.mkdtemp())
        s = self.wra_station
        data = [
            s("3132020RV1140H001", "甲橋", 25.05, 121.50, address="台北縣三峽鎮", l1="8.5", l2="6.7"),
            s("3132020RV1140H002", "乙橋", 25.07, 121.52, address="高雄縣旗山鎮"),
            s("3132020RV1140H003", "丙橋", 25.00, 121.53, address="苗粟縣獅潭鄉"),
            # 地址在臺北，座標卻填成臺南：離同流域的其他站太遠，要拿掉座標
            s("3132020RV1140H052", "中正橋", 23.02, 120.22),
            # 同一個站號：已廢的舊站排在後面，不能蓋掉現存的
            s("3132020RV1140H004", "新站", 25.03, 121.51, l1="5"),
            s("3132011RV1140H004", "舊站", 24.00, 121.00, state="已廢"),
            {"observatoryidentifier": "3132020RV1140H005", "observatoryname": "沒座標", "locationbytwd97_xy": ""},
        ]
        src, out = tmp / "in.json", tmp / "out.json"
        src.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        text = self.run_tool([str(src), "--out", str(out)])
        res = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(sorted(k for k in res if not k.startswith("_")),
                         ["1140H001", "1140H002", "1140H003", "1140H004", "1140H005", "1140H052"])
        a = res["1140H001"]
        self.assertAlmostEqual(a["lat"], 25.05, places=5)
        self.assertAlmostEqual(a["lng"], 121.50, places=5)
        self.assertEqual(a["alertLevels"], {"l1": 8.5, "l2": 6.7})
        # 舊縣名、錯字換成現在的縣市名稱
        self.assertEqual([res[k]["county"] for k in ("1140H001", "1140H002", "1140H003", "1140H052")],
                         ["新北市", "高雄市", "苗栗縣", "臺北市"])
        self.assertNotIn("lat", res["1140H052"])
        self.assertIn("1140H052 中正橋", text)
        self.assertEqual(res["1140H004"]["name"], "新站")
        self.assertAlmostEqual(res["1140H004"]["lat"], 25.03, places=5)
        self.assertNotIn("lat", res["1140H005"])
        self.assertIn("有座標：4", text)
        shutil.rmtree(tmp)

    def test_download_without_file(self):
        tmp = Path(tempfile.mkdtemp())
        out = tmp / "out.json"
        body = json.dumps([self.wra_station("3132020RV1010H001", "金山", 25.22, 121.64)]).encode("utf-8")
        res = unittest.mock.MagicMock()
        res.read.return_value = body
        res.__enter__.return_value = res
        with unittest.mock.patch.object(bwm.urllib.request, "urlopen", return_value=res) as urlopen:
            self.run_tool(["--out", str(out)])
        # 站況和「警戒水位值」都會下載
        self.assertEqual([c.args[0].full_url for c in urlopen.call_args_list], [bwm.STATION_URL, bwm.ALERT_URL])
        self.assertIn("1010H001", json.loads(out.read_text(encoding="utf-8")))
        # 連不上（例如在國外被擋）時，結束並說明原因，不會寫出空的檔案
        out.unlink()
        with unittest.mock.patch.object(bwm.urllib.request, "urlopen", side_effect=ConnectionResetError("reset")):
            with self.assertRaises(SystemExit) as cm:
                self.run_tool(["--out", str(out)])
        self.assertIn("台灣的網路", str(cm.exception.code))
        self.assertFalse(out.exists())
        shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()
