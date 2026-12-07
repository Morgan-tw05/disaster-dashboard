"""把外部資料抓下來存進資料庫。

自動：伺服器啟動後會依 REFRESH_MINUTES 定期執行。
手動：python importer.py

三個來源各自獨立，一個失敗不會影響其他的，也不會洗掉資料庫裡已有的舊資料。
"""
import json
import logging
import threading

import config
import db
import sources
from sources import SourceError

logger = logging.getLogger("disaster.importer")

_LOCK = threading.Lock()


def _import_water():
    payload, origin, note = sources.load_water()
    rows = sources.parse_water(payload)
    if not rows:
        raise SourceError("水位資料是空的")
    with db.connect() as conn:
        db.upsert_water(conn, rows)
    return len(rows), origin, note


def _import_rain():
    payload, origin, note = sources.load_rain()
    readings, metas = sources.parse_rain(payload)
    if not readings:
        raise SourceError("雨量資料是空的")
    with db.connect() as conn:
        db.upsert_rain(conn, readings)
        db.upsert_meta(conn, metas)
    return len(readings), origin, note


def _import_cctv():
    content, origin, note = sources.load_cctv()
    rows = sources.parse_cctv(content)
    if not rows:
        raise SourceError("CCTV 資料是空的")
    with db.connect() as conn:
        db.upsert_cctv(conn, rows)
    return len(rows), origin, note


def import_water_meta():
    """載入水位站基本資料（座標、警戒水位）。這是本機檔案，很快。"""
    rows = sources.load_water_meta()
    with db.connect() as conn:
        if rows:
            db.upsert_meta(conn, rows)
        note = "" if rows else "尚未提供 data/water_station_meta.json，水位站沒有座標就無法顯示在地圖上"
        db.record_status(conn, "water_meta", ok=True, origin="file", rows=len(rows), message=note)
    return len(rows)


def _run(source, job):
    try:
        count, origin, note = job()
    except Exception as e:  # 包含解析錯誤等未預期的問題，確保一個來源壞掉不會拖垮其他來源
        logger.warning("[%s] 更新失敗：%s", source, e)
        with db.connect() as conn:
            db.record_status(conn, source, ok=False, message=str(e))
        return {"ok": False, "message": str(e)}
    logger.info("[%s] 更新成功：%s 筆（%s）", source, count, origin)
    with db.connect() as conn:
        db.record_status(conn, source, ok=True, origin=origin, rows=count, message=note)
    return {"ok": True, "rows": count, "origin": origin, "message": note}


def refresh_all(blocking=True):
    """更新全部資料。已經有人在更新時，blocking=False 會直接回傳 None。"""
    if not _LOCK.acquire(blocking=blocking):
        return None
    try:
        db.init_db()
        summary = {}
        for name, job in (("water", _import_water), ("rain", _import_rain), ("cctv", _import_cctv)):
            summary[name] = _run(name, job)
        summary["water_meta"] = {"ok": True, "rows": import_water_meta()}
        try:
            maintain_history()
        except Exception as e:
            logger.warning("整理歷史資料失敗：%s", e)
        return summary
    finally:
        _LOCK.release()


def maintain_history():
    """先把原始紀錄彙整成每小時、每日最高值，再清理過期資料（順序不能反，否則還沒彙整就被刪掉）。"""
    with db.connect() as conn:
        db.rollup(conn)
        deleted = db.prune(conn, config.RETENTION_DAYS)
        deleted_summary = db.prune_summaries(conn, config.HOURLY_RETENTION_DAYS, config.DAILY_RETENTION_DAYS)
    if deleted:
        logger.info("清理超過 %s 天的原始紀錄：%s 筆", config.RETENTION_DAYS, deleted)
    if deleted_summary:
        logger.info("清理過期的歷史彙整：%s 筆", deleted_summary)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    print(json.dumps(refresh_all(), ensure_ascii=False, indent=2))
