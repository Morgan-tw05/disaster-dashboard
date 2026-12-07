"""防災情資後端（FastAPI）。

啟動：uvicorn main:app --reload
文件：啟動後開 http://localhost:8000/docs
"""
import asyncio
import logging
import threading
import time
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

import config
import db
import history
import importer
import stations as stations_service

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("disaster")


async def _auto_refresh():
    """啟動後立刻更新一次，之後每隔 REFRESH_MINUTES 分鐘更新。在背景執行，不會卡住伺服器啟動。"""
    try:
        while True:
            try:
                await asyncio.to_thread(importer.refresh_all)
            except Exception:
                logger.exception("自動更新發生未預期的錯誤")
            await asyncio.sleep(config.REFRESH_MINUTES * 60)
    except asyncio.CancelledError:
        pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    importer.import_water_meta()
    if config.REFRESH_MINUTES > 0:
        task = asyncio.create_task(_auto_refresh())  # 會立刻更新一次，也會整理歷史資料
    else:
        # 不自動更新時，仍在背景整理一次歷史資料（例如剛放進舊資料庫），不擋住伺服器啟動
        task = asyncio.create_task(asyncio.to_thread(importer.maintain_history))
    yield
    if task:
        task.cancel()


app = FastAPI(title="防災情資後端", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS,
    # 本機開發：任何埠號的 localhost（Vite 的 5173 被占用時會自動換埠）
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1):\d+",
    allow_methods=["GET", "POST"],
)


@app.get("/")
def home():
    return {
        "message": "防災情資後端運作正常",
        "docs": "/docs", "status": "/status", "stations": "/stations", "history": "/history?days=7",
    }


@app.get("/status")
def status():
    """資料健康檢查：各來源最近一次更新的結果、資料筆數、有多少測站因缺座標而無法顯示。"""
    with db.connect() as conn:
        sources_status = db.read_status(conn)
        counts = db.table_counts(conn)
    _, coverage = stations_service.build_stations()
    return {
        "sources": sources_status,
        "counts": counts,
        "coverage": coverage,
        "settings": {
            "refresh_minutes": config.REFRESH_MINUTES,
            "stale_minutes": config.STALE_MINUTES,
            "cwa_api_key_configured": bool(config.CWA_API_KEY),
        },
    }


_last_manual_refresh = 0.0


@app.post("/refresh")
def refresh():
    """手動更新資料。為了避免一直打政府的 API，每分鐘最多一次。"""
    global _last_manual_refresh
    if time.time() - _last_manual_refresh < 60:
        raise HTTPException(status_code=429, detail="請稍後再試（每分鐘最多更新一次）")
    _last_manual_refresh = time.time()
    result = importer.refresh_all(blocking=False)
    if result is None:
        raise HTTPException(status_code=409, detail="正在更新中，請稍後")
    return result


# ---------- 前端使用 ----------
def _parse_bbox(bbox):
    if not bbox:
        return None
    try:
        min_lng, min_lat, max_lng, max_lat = [float(x) for x in bbox.split(",")]
    except ValueError:
        raise HTTPException(status_code=422, detail="bbox 格式應為 最小經度,最小緯度,最大經度,最大緯度")
    return min_lng, min_lat, max_lng, max_lat


@app.get("/stations")
def list_stations(
    types: Optional[str] = Query(None, description="只取某些類型，逗號分隔，例如 water,rain"),
    bbox: Optional[str] = Query(None, description="只取範圍內的測站：最小經度,最小緯度,最大經度,最大緯度"),
):
    """前端約定格式的測站清單（水位、雨量、CCTV 合併，已判斷狀態）。"""
    wanted = None
    if types:
        wanted = [t.strip() for t in types.split(",") if t.strip()]
        bad = [t for t in wanted if t not in stations_service.TYPES]
        if bad:
            raise HTTPException(status_code=422, detail=f"不支援的類型：{bad}，可用：{list(stations_service.TYPES)}")
    box = _parse_bbox(bbox)
    try:
        data, _ = stations_service.build_stations(wanted)
    except Exception:
        # 這裡轉成 HTTPException，瀏覽器才看得到錯誤原因；未處理的 500 不帶 CORS 標頭，會被誤報成 CORS 錯誤
        logger.exception("整理測站資料失敗")
        raise HTTPException(status_code=500, detail="整理測站資料時發生錯誤，詳細原因請看後端終端機")
    if box:
        min_lng, min_lat, max_lng, max_lat = box
        data = [s for s in data if min_lng <= s["lng"] <= max_lng and min_lat <= s["lat"] <= max_lat]
    return data


@app.get("/history")
def get_history(days: int = Query(7, description="時間範圍（天）：7、14、30、120、365")):
    """歷史時間軸：每個時段的最高值與狀態。格式說明見 history.py。"""
    if days not in history.RANGES:
        raise HTTPException(status_code=422, detail=f"days 只能是 {list(history.RANGES)}")
    try:
        return history.build_history(days)
    except Exception:
        logger.exception("整理歷史資料失敗")
        raise HTTPException(status_code=500, detail="整理歷史資料時發生錯誤，詳細原因請看後端終端機")


# ---------- 與 PG2 原本 notebook 相容的原始資料 ----------
@app.get("/water-level")
def get_water_level():
    """每個水位站最新一筆。"""
    with db.connect() as conn:
        rows = db.latest_water(conn)
    return [
        {"station_id": r["station_id"], "datetime": r["datetime"], "water_level": r["water_level"]} for r in rows
    ]


@app.get("/water-level/{station_id}/history")
def get_water_history(station_id: str, limit: int = Query(48, ge=1, le=1000)):
    """單一水位站的歷史紀錄（舊到新）。資料庫是自動更新累積起來的，剛啟動時只有一兩筆。"""
    with db.connect() as conn:
        rows = db.water_history(conn, station_id, limit)
    return [
        {"station_id": r["station_id"], "datetime": r["datetime"], "water_level": r["water_level"]} for r in rows
    ]


@app.get("/rainfall")
def get_rainfall():
    """每個雨量站最新一筆。沒有資料的欄位是 null（不是 0）。"""
    with db.connect() as conn:
        rows = db.latest_rain(conn)
    return [dict(r) for r in rows]


@app.get("/cctv")
def get_cctv(limit: Optional[int] = Query(None, ge=1, description="只取前幾筆")):
    with db.connect() as conn:
        rows = db.all_cctv(conn, limit)
    return [
        {
            "cctv_id": r["cctv_id"], "road_name": r["road_name"], "description": r["description"],
            "latitude": r["latitude"], "longitude": r["longitude"], "direction": r["direction"],
            "location_mile": r["location_mile"], "video_url": r["video_url"], "image_url": r["image_url"],
        }
        for r in rows
    ]
