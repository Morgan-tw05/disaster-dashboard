# 防災情資後端

FastAPI + SQLite。從三個政府開放資料來源取得水位、雨量、CCTV，整理後提供給前端面板。
依 PG2 的 notebook（`water_c07b37.ipynb`）的設計寫成，資料表與原本的 `/water-level`、`/rainfall`、`/cctv` 都保留。

## 資料流程

```
水利署（水位 JSON）─┐
氣象署（雨量 JSON）─┼─ importer.py ─→ SQLite (disaster_data.db) ─→ FastAPI ─→ 前端
公路局（CCTV XML） ─┘        ↑
  線上抓不到時改讀           └─ 伺服器啟動後每 10 分鐘自動更新
  data/manual/ 的手動檔案
```

## 快速開始（Windows cmd）

需要 Python 3.10 以上。

```
cd backend
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
uvicorn main:app --reload
```

用 PowerShell 時 `activate` 可能被執行原則擋下，改用 cmd 即可。

啟動後：

- `http://localhost:8000/docs`：自動產生的 API 測試頁
- `http://localhost:8000/status`：**先看這個**，確認三個來源有沒有抓成功、有多少測站能顯示在地圖上

伺服器啟動後會在背景立刻更新一次資料，約幾秒到幾十秒，之後每 `REFRESH_MINUTES` 分鐘更新。

## 設定（.env）

| 變數 | 說明 |
|---|---|
| `CWA_API_KEY` | 氣象署授權碼，雨量需要。填 PG2 notebook 裡用的那組，或到氣象署開放資料平臺自己申請。不要把金鑰寫進程式碼 |
| `CORS_ORIGINS` | 允許呼叫後端的前端網址（逗號分隔）。本機 localhost 不用填 |
| `REFRESH_MINUTES` | 自動更新間隔，預設 10。設 0 代表不自動更新，改用 `python importer.py` |
| `STALE_MINUTES` | 資料超過幾分鐘沒更新就標示離線，預設 60 |
| `RETENTION_DAYS` | 原始紀錄（每 10 分鐘）保留天數，預設 7（每 10 分鐘會新增上千筆，不清理資料庫會一直變大） |
| `HOURLY_RETENTION_DAYS` | 每小時彙整保留天數，預設 35。歷史時間軸 7／14／30 天用，至少要 30 |
| `DAILY_RETENTION_DAYS` | 每日彙整保留天數，預設 400。歷史時間軸 120／365 天用，至少要 365 |
| `OFFLINE_SOURCES` | 不連線、直接讀 `data/manual/` 檔案的來源，逗號分隔（`water`、`rain`、`cctv`）。預設空白。GitHub Actions 設成 `water`（見下方） |
| `OFFLINE_NOTE` | 上面那些來源在 `/status` 顯示的說明 |
| `MANUAL_DIR` | 手動檔案的資料夾，預設 `data/manual` |

## 水利署與公路局擋連線的問題

PG2 的 notebook 在 Colab 上跑時，水利署回傳 `Request Rejected`，公路局的 CCTV 也抓不到，所以 PG2 是手動下載檔案再上傳。看起來是對方的防火牆擋掉了雲端主機的連線。

這個後端的處理方式：

1. 先線上抓
2. 失敗就改讀 `data/manual/` 的手動檔案，並在 `/status` 的訊息註明「線上抓取失敗，改用手動檔案」（列在 `OFFLINE_SOURCES` 的來源不連線，直接讀檔案）
3. 兩者都沒有才算失敗，而且**不會影響其他來源，也不會洗掉資料庫裡的舊資料**

手動檔案檔名固定：

| 檔案 | 來源 |
|---|---|
| `data/manual/water_level.json` | 水利署水位 API 回傳的 JSON |
| `data/manual/rainfall.json` | 氣象署雨量 API 回傳的 JSON |
| `data/manual/cctv.xml` | 公路局 CCTV XML |

用瀏覽器打開 API 網址，另存成對應檔名即可。手動檔案的資料時間是舊的，會依 `STALE_MINUTES` 被標成離線，這是正確的行為。

在自己的電腦（台灣的網路）執行通常可以直接線上抓。**部署到雲端主機（Render、Cloud Run 等）也可能被同樣擋掉**，這點要先實測。
實測過 GitHub Actions（機器在美國）：**水利署會直接切斷連線**，氣象署和公路局 CCTV 正常，所以水位改由台灣的電腦抓（見下方「GitHub Pages 示範網頁」）。

也可以直接把 PG2 在 Colab 產生的 `disaster_data.db` 放到 `backend/`，後端能直接使用（會自動補上缺少的資料表）。

## 水位站座標與警戒水位（目前最缺的）

水利署即時水位只有站號、時間、水位，**沒有名稱、座標與警戒水位**。沒有座標的水位站不會出現在 `/stations`，`/status` 的 `coverage.water.no_coords` 會顯示有幾個被略過。

解法：用工具從水利署「[河川水位測站站況](https://data.gov.tw/dataset/22227)」產生，再 commit。**要在台灣的網路執行**（水利署會擋國外連線）：

```
python tools/build_water_meta.py     # 下載並轉換，輸出 data/water_station_meta.json
```

- 站況資料不定期更新，水利署新增測站、或網頁提醒「缺少座標」的數量變多時，再執行一次
- 2026/12 實測：即時水位約 345 站，約 330 站可以顯示。其餘是站況資料沒有座標（11 站）或沒有這個站號（4 站）
- 站況代碼是「機關代碼 + RV + 站號」（例如 `3132020RV1010H001`），工具會取出即時水位用的站號；座標是 TWD97 TM2，工具會轉成經緯度（只支援台灣本島的 121 度帶）
- 原始資料有少數座標填錯（例如臺北的中正橋被填成臺南的位置）。離同流域其他站超過 100 公里的，工具會拿掉座標並列出來，不會畫在錯的地方
- 站況資料沒有警戒水位的站，工具會再下載水利署「[警戒水位值](https://data.gov.tw/dataset/36692)」來補。這份沒有站號，用站名＋河川比對，同名但河川對不上、或對到不只一筆的都不補（例如臺北和臺南都有中正橋）
- 2026/12 實測：補上 5 個即時水位站，仍有約 140 站水利署沒有訂警戒水位，狀態是「未設警戒值」（只顯示水位和趨勢，不判斷是否警戒）。這是資料本身沒有，不是程式錯誤
- 也可以用自己下載的檔案：`python tools/build_water_meta.py 檔案.json`。換成其他來源、欄位對不到時，用 `--show-fields` 看實際欄位，再用 `--id-field`、`--xy-field`、`--l1-field` 等參數指定（完整說明見 `--help`）

`water_station_meta.json` 格式（也可手動編輯）：

```json
{
  "測站代碼": {
    "name": "測站名稱", "county": "縣市", "lat": 24.0, "lng": 121.0,
    "alertLevels": { "l1": 10, "l2": 8, "l3": 6 }
  }
}
```

## API

| 路徑 | 說明 |
|---|---|
| `GET /history?days=7` | **前端使用**。歷史時間軸，`days` 可用 7、14、30、120、365，格式見下方「歷史資料」 |
| `GET /stations` | **前端使用**。水位、雨量、CCTV 合併成約定格式，已判斷狀態。可加 `?types=water,rain` 或 `?bbox=最小經度,最小緯度,最大經度,最大緯度` |
| `GET /status` | 各來源最近更新結果、資料筆數、有多少測站因缺座標而無法顯示 |
| `POST /refresh` | 手動更新（每分鐘最多一次） |
| `GET /water-level` | 每個水位站最新一筆（與 PG2 原本相容） |
| `GET /water-level/{站號}/history` | 單一水位站歷史 |
| `GET /rainfall` | 每個雨量站最新一筆。沒有資料是 `null`，不是 0 |
| `GET /cctv` | 公路局 CCTV 清單，可加 `?limit=` |

`/stations` 每筆：`id, type, name, county, lat, lng, value, unit, status, updateTime`。
水位、雨量另有 `trend`（最近數筆，由累積的歷史資料產生，剛啟動時沒有；雨量是 24 小時累積雨量）；雨量另有 `rain10min`、`rain24hr`；CCTV 另有 `imageUrl`、`streamUrl`。

## 歷史資料

伺服器啟動時會立刻爬一次，之後每 `REFRESH_MINUTES` 分鐘爬一次，結果都存進資料庫。**只有後端在執行的時段才會留下紀錄。**

為了保存一年又不讓資料庫無限變大，資料分三層，越舊越粗：

| 層 | 內容 | 保留 | 用途 |
|---|---|---|---|
| 原始紀錄 `water_levels`、`rainfall` | 每 10 分鐘一筆 | `RETENTION_DAYS`（7 天） | 即時狀態、趨勢小圖 |
| `hourly_summary` | 每站每小時的最高值 | `HOURLY_RETENTION_DAYS`（35 天） | 時間軸 7／14／30 天 |
| `daily_summary` | 每站每天的最高值 | `DAILY_RETENTION_DAYS`（400 天） | 時間軸 120／365 天 |

每次更新後會先彙整、再清理過期資料（`importer.maintain_history()`），只重算最近幾小時，約 0.2 秒。
以 1700 個測站、24 小時不停執行一年估算，資料庫約 300 MB，`/history` 每次 2 秒內。

`GET /history?days=N` 依範圍切成固定大小的格子，**每格取該時段內的最高值**，再依警戒值判斷狀態：

| 範圍 | 每格 |
|---|---|
| 7 天 | 1 小時 |
| 14 天 | 2 小時 |
| 30 天 | 6 小時 |
| 120、365 天 | 1 天 |

只列出有資料的格子。回傳格式（詳見 `history.py`）：

```json
{
  "days": 7, "bucketMinutes": 60, "generatedAt": "…",
  "frames": ["2026-12-01T10:00:00+08:00", "…"],
  "stations": [
    { "id": "…", "type": "water", "name": "…", "county": "…", "lat": 24.1, "lng": 121.1, "unit": "m",
      "values": [2.31, null, "…"], "status": "nw-…" }
  ]
}
```

`values`、`status` 跟 `frames` 一一對應。`status` 每格一個字：`n` 正常、`w` 注意、`a` 警戒、`u` 未設警戒值、`o` 離線、`-` 沒資料。
雨量站另有 `rain24hr`（每格最大的 24 小時累積雨量）。CCTV 沒有歷史。

## GitHub Pages 示範網頁（靜態匯出）

GitHub Pages 不能跑後端，所以由 GitHub Actions 定時爬資料、匯出成靜態 JSON，跟網頁一起部署（`.github/workflows/deploy.yml`）：

1. 從 Release「data」取回上次的資料庫（`.github/scripts/db_store.sh`；每次 Actions 都是新機器，資料庫要存在外面）
2. 取得台灣的電腦抓的水位（`collect-water.yml` 上傳的 artifact），放到 `data/manual/water_level.json`
3. `python tools/export_static.py --refresh`：爬雨量、CCTV（`OFFLINE_SOURCES=water`，水位直接讀上一步的檔案），再匯出到 `public/data/`
4. 把資料庫存回 Release，建置、發布

匯出的檔案：`latest.json`（同 `/stations`，加上各來源狀態）與 `history-7.json`～`history-365.json`（同 `/history`）。
雲端的資料庫跟你本機的 `disaster_data.db` 是分開的兩份。設定步驟見根目錄 README「自動更新資料（GitHub Actions）」。

本機也可以匯出來預覽（不用 commit，`public/data/` 不進 git）：

```
npm run export-data        # 在前端根目錄；或在 backend 執行 python tools/export_static.py
```

## 狀態怎麼判斷（暫定，請 SA 確認）

| 狀態 | 水位 | 雨量 |
|---|---|---|
| 警戒 | 達到一級或二級警戒水位 | 24 小時累積雨量 ≥ 200 mm（豪雨） |
| 注意 | 達到三級警戒水位 | 時雨量 ≥ 40 mm 或 24 小時累積 ≥ 80 mm（大雨） |
| 正常 | 有設警戒水位且未達 | 未達上述門檻 |
| 未設警戒值 | 沒有警戒水位，無法判斷 | 不適用 |
| 離線 | 沒有數值，或超過 `STALE_MINUTES` 沒更新 | 同左 |

雨量門檻依氣象署對「大雨」「豪雨」的定義；氣象署另有「3 小時累積 100 mm」的豪雨標準，目前沒有 3 小時資料所以沒納入。門檻在 `config.py` 可調。
氣象署用負數表示無資料或儀器異常，這些會視為沒有資料，不會當成雨量。
CCTV 的資料來源沒有「是否運作中」的資訊，只能依有沒有影像網址判斷。

## 接到前端

在前端專案根目錄的 `.env`：

```
VITE_DATA_MODE=stations
VITE_API_BASE_URL=http://localhost:7800
```

在前端根目錄執行 `npm run dev` 會用 `backend/.venv` 把後端開在 7800 埠，再啟動前端（所以要先照上面「快速開始」建好 `.venv`）。
若自己另外執行 `uvicorn main:app --reload`（8000 埠），`VITE_API_BASE_URL` 改成 `http://localhost:8000`。改完 `.env` 要重開前端。這個模式下前端不再使用自己的 `station-meta.json`。

## 已知限制

- **CCTV 是公路局的公路攝影機（約 2300 支），不是河川攝影機。** 全部畫在地圖上會很擠也會變慢，前端需要加上標記聚合，或先關閉 CCTV 圖層。
- 雨量站的座標與縣市，依氣象署 JSON 的 `GeoInfo` 欄位讀取。我沒辦法連線確認實際格式，已用防呆寫法；如果 `/status` 的 `coverage.rain.no_coords` 很大，把一筆雨量原始資料貼出來檢查欄位。
- 水利署、氣象署資料可能因傳輸或儀器問題停更或異常，這個專案的結果不是正式警報，不要用在實際避災決策。
- 單一程序、SQLite，適合開發與展示，不適合大量同時連線。

## 測試

不需要網路，用假資料驗證解析、匯入、狀態判斷、座標轉換與資料庫相容性：

```
python -m unittest discover -s tests -v
```

## 檔案結構

```
main.py                    FastAPI 路由、自動更新
config.py                  設定與門檻
db.py                      資料表與查詢（含歷史彙整）
sources.py                 取得與解析三個資料來源（含手動檔案備援）
importer.py                匯入流程、歷史彙整與清理（python importer.py 可手動執行）
stations.py                合併成 /stations、判斷狀態
history.py                 歷史時間軸 /history
tools/build_water_meta.py  把水利署站況資料轉成 water_station_meta.json
tools/export_static.py     匯出靜態 JSON 給 GitHub Pages（--refresh 先爬一次）
data/water_station_meta.json   水位站名稱、座標、警戒水位
data/manual/                   手動下載的原始資料（不進 git）
tests/test_backend.py
```
