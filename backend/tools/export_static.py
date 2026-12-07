"""把資料庫裡已經爬到的資料匯出成靜態 JSON，給 GitHub Pages 的示範網頁用（那邊不能跑後端）。

用法（在前端根目錄）：
  npm run export-data

或在 backend 資料夾：
  python tools/export_static.py              # 輸出到 ../public/data/
  python tools/export_static.py --out 資料夾
  python tools/export_static.py --refresh    # 先爬一次資料再匯出（GitHub Actions 用這個）

會產生：
  latest.json          最新一次的測站狀態（內容同 GET /stations，外面加上 generatedAt、
                       各來源的更新狀態 status，同 GET /status 的 sources 與 coverage）
  history-7.json 等    各時間範圍的歷史時間軸（內容同 GET /history?days=N）

GitHub Pages 的資料由 .github/workflows/deploy.yml 定時執行這支程式產生，不用手動 commit。
在本機執行則是給 VITE_DATA_MODE=static 預覽用。
"""
import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

import db  # noqa: E402
import history  # noqa: E402
import importer  # noqa: E402
import stations  # noqa: E402

DEFAULT_OUT = BACKEND.parent / "public" / "data"


def _write(path, payload):
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    path.write_text(text, encoding="utf-8")
    return len(text.encode("utf-8"))


def export(out):
    """匯出全部檔案，回傳 {檔名: 內容}。"""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    db.init_db()
    importer.maintain_history()  # 確保每日彙整是最新的

    data, coverage = stations.build_stations()
    with db.connect() as conn:
        sources_status = db.read_status(conn)
    files = {
        "latest.json": {
            "generatedAt": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds"),
            "stations": data,
            "status": {"sources": sources_status, "coverage": coverage},
        }
    }
    for days in history.RANGES:
        files[f"history-{days}.json"] = history.build_history(days)

    for name, payload in files.items():
        size = _write(out / name, payload)
        if name.startswith("history-"):
            detail = f"{len(payload['frames'])} 個時間點、{len(payload['stations'])} 個測站"
        else:
            detail = f"{len(payload['stations'])} 個測站"
        print(f"  {name:<18} {size / 1024:>8.1f} KB  {detail}")
    return files


def main(argv=None):
    parser = argparse.ArgumentParser(description="匯出靜態 JSON 給 GitHub Pages 示範網頁")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help=f"輸出資料夾（預設 {DEFAULT_OUT}）")
    parser.add_argument("--refresh", action="store_true", help="匯出前先爬一次資料")
    args = parser.parse_args(argv)
    if args.refresh:
        print("爬取資料")
        summary = importer.refresh_all()
        for name in ("water", "rain", "cctv"):
            r = summary[name]
            text = f"{r['rows']} 筆（{r['origin']}）" if r["ok"] else f"失敗：{r['message']}"
            print(f"  {name:<6} {text}")
    print(f"匯出到 {args.out}")
    files = export(args.out)
    if not files["history-7.json"]["stations"]:
        print(
            "\n注意：歷史資料沒有任何測站。水位站需要 data/water_station_meta.json 的座標，"
            "雨量需要 .env 的 CWA_API_KEY；後端也要有在執行、爬過資料才會有歷史。"
        )
    print("\n完成。")


if __name__ == "__main__":
    main()
