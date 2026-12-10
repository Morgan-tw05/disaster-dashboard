# 多功能防災情資一覽面板（前端雛型）

水資源實作專題的前端雛型，負責：地圖畫面、圖層切換、測站詳情面板。
技術：Vue 3 + Vite + Leaflet。目前使用**示範用假資料**，畫面上會標示「示範資料，非即時資訊」。

## 快速開始

需要 Node.js 18 以上。

```bash
npm install
npm run dev            # 同時啟動後端（埠 7800）與前端，需要先建好 backend/.venv（見 backend/README.md）
npm run dev:frontend   # 只啟動前端，搭配 VITE_DATA_MODE=sample 或 static 不需要後端
npm run export-data    # 把資料庫裡爬到的資料匯出到 public/data/，本機預覽 static 模式用（GitHub Pages 由 Actions 自動匯出）
npm run build          # 建置到 dist/
```

## 目前功能

- 台灣地圖，水位站（水）、雨量站（雨）、CCTV（影）三種標記
- 標記顏色代表狀態：正常、注意、警戒、離線；警戒標記會有呼吸光圈
- 左側可開關圖層，並列出需關注（警戒、注意）的測站
- 狀態正常的水位站、雨量站預設不畫在地圖上，只留需要注意的測站；左側勾選「顯示正常的測站」就會全部顯示（CCTV 不受影響）
- 點標記或清單項目，右側顯示數值、趨勢圖、更新時間
- CCTV：點水位站、雨量站，詳情會顯示 5 公里內最近的公路局攝影機即時影像（最多 3 支可切換）；點 CCTV 標記直接看即時影像。即時影像很耗流量（約每秒 0.5 MB），分頁切到背景時會停止、改顯示快照，切回來自動繼續播放（自己按「暫停」的不會）。距離和支數設定在 `src/config.js`
- 頂部顯示各狀態的測站數量與資料更新時間
- 歷史時間軸（接後端或靜態資料時）：地圖下方切換「即時／歷史」，選 7、14、30、120、365 天，拖曳或播放時間軸，地圖、統計、詳情跟著變；詳情的趨勢圖標出目前時間點
- 手機版：地圖在上，詳情與圖層往下排

## 專案結構

```
src/
  App.vue                 狀態管理（測站、圖層開關、選取的測站）
  config.js               圖層、狀態、地圖範圍、底圖設定
  api/stations.js         取得測站資料（依 VITE_DATA_MODE 切換示範資料、後端或靜態檔）
  api/history.js          取得歷史時間軸、把某個時間點轉成測站格式
  api/adapters.js         把 PG2 的 /water-level 轉成前端格式、依警戒水位判斷狀態
  data/stations.sample.json   示範資料
  data/station-meta.json      水位站的名稱、座標、警戒水位（待補）
  components/
    AppHeader.vue         標題、狀態統計、更新時間
    LayerPanel.vue        圖層開關、圖例、需關注測站清單
    MapView.vue           Leaflet 地圖與標記
    DetailPanel.vue       測站詳情
    Sparkline.vue         簡易趨勢折線圖（純 SVG，沒有額外套件）
    TimelineBar.vue       即時／歷史切換、時間範圍、時間軸
  style.css               全域樣式與標記樣式
```

## 資料格式

`fetchStations()` 回傳測站陣列，每筆欄位如下：

| 欄位 | 型別 | 說明 |
|---|---|---|
| `id` | string | 測站代碼，不可重複 |
| `type` | `water` \| `rain` \| `cctv` | 測站類型 |
| `name` | string | 顯示名稱 |
| `county` | string | 縣市 |
| `lat`, `lng` | number | 緯度、經度 |
| `value` | number \| null | 目前數值（CCTV 為 null） |
| `unit` | string | 單位，例如 `m`、`mm/hr` |
| `status` | `normal` \| `watch` \| `alert` \| `unknown` \| `offline` | 狀態。`unknown` 表示沒有警戒值、無法判斷；`offline` 表示資料過期或缺漏 |
| `updateTime` | string | ISO 8601 時間，例如 `2026-11-23T14:10:00+08:00` |
| `trend` | number[]（選填） | 近期數值，由舊到新，用於趨勢圖。雨量站是 24 小時累積雨量 |
| `rain10min`、`rain24hr` | number \| null（雨量站） | 10 分鐘、24 小時累積雨量（mm）。雨量站的 `value` 是 1 小時雨量；詳情的大字和需關注清單顯示 `rain24hr`，因為狀態主要依它判斷 |
| `imageUrl` | string \| null（選填） | CCTV 影像網址 |

## 接上後端 API

用 `.env`（由 `.env.example` 複製）的 `VITE_DATA_MODE` 切換資料來源，改完要重開 `npm run dev`：

| 模式 | 說明 |
|---|---|
| `sample` | 全部是示範資料（預設） |
| `water-level` | 水位用 PG2 目前的 `GET /water-level`，雨量與 CCTV 仍是示範資料 |
| `stations` | 用後端的 `GET /stations`（已合併好，格式同上表），可看歷史時間軸。建議本機開發走這條 |
| `static` | 讀 `public/data/` 裡匯出的資料（`npm run export-data`），不需要後端，可看歷史時間軸。GitHub Pages 用這個 |

同時填 `VITE_API_BASE_URL`：用 `npm run dev` 啟動時後端在 `http://localhost:7800`；自己另外執行 `uvicorn` 則預設是 `http://localhost:8000`。

`stations` 模式下，左側「資料提醒」會依後端 `/status` 顯示哪個來源沒抓到、改用手動檔案、多少測站缺座標；CCTV 圖層預設關閉（約 2300 支公路攝影機）。

### 歷史資料

後端每次啟動都會立刻爬一次資料，之後每 10 分鐘一次，全部存進資料庫，可以在歷史時間軸回看（只有後端在執行的時段才有紀錄）。
儲存方式、保留天數、API 格式見 [backend/README.md](backend/README.md)「歷史資料」。
GitHub Pages 的資料另外由 GitHub Actions 自動更新，見下方「自動更新資料（GitHub Actions）」。

### `water-level` 模式的限制

目前的 `/water-level` 只有 `station_id`、`datetime`、`water_level`，沒有名稱和座標，所以：

- 需要在 `src/data/station-meta.json` 補每個測站的基本資料，沒有座標的測站不會顯示在地圖上，左側「資料提醒」會告訴你有幾筆被略過
- 狀態由前端依警戒水位判斷，規則在 `src/api/adapters.js` 的 `judgeStatus`：三級警戒 → 注意，二級或一級警戒 → 警戒，都沒設定 → 未設警戒值（待 SA 確認對應是否正確）
- 超過 `STALE_MINUTES`（`src/config.js`，預設 60 分鐘）沒更新，或沒有數值，標示為離線
- 時間字串沒有時區，前端視為台灣時間
- 即時水位來源是未經檢核的原始資料，可能停更或異常，請不要當成正式警報

### 測站基本資料（station-meta.json）

```json
{
  "測站代碼": {
    "name": "測站名稱",
    "county": "縣市",
    "lat": 24.0,
    "lng": 121.0,
    "alertLevels": { "l1": 10, "l2": 8, "l3": 6 }
  }
}
```

`alertLevels` 單位是公尺，沒有的等級可以省略。資料可從水利署「河川水位測站站況」資料集取得（含站名與一到三級警戒水位；座標欄位格式請先確認，可能需要由 TM2 轉成經緯度）。
測站很多時手動維護不實際，比較好的做法是請 PG2 在後端合併後提供 `/stations`。

### 後端要開 CORS

瀏覽器會擋住不同網址之間的請求，PG2 的 FastAPI 需要加上：

```python
from fastapi.middleware.cors import CORSMiddleware
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"], allow_methods=["GET"])
```

也可以改在 `vite.config.js` 設定 `server.proxy`，由開發伺服器轉發。

## 自動更新資料（GitHub Actions）

GitHub Pages 不能跑後端，改由 GitHub Actions 定時爬資料、匯出成靜態檔再發布；網頁每 5 分鐘重新讀取一次。
水利署會擋國外的連線（GitHub 的機器在美國，實測連線會被直接切斷），所以水位要在台灣的電腦上抓：

| 資料 | 誰來抓 | 頻率 |
|---|---|---|
| 雨量、CCTV | GitHub 的機器（`.github/workflows/deploy.yml`） | 每次抓完水位就跟著更新；另外有每 20 分鐘的 GitHub 排程 |
| 水位 | 你的電腦：Windows 工作排程器觸發 `.github/workflows/collect-water.yml`，由 self-hosted runner 執行 | 每 10 分鐘，只有開機時 |

- 水位不用 GitHub 的排程：它常延遲、漏跑，這個 repo 甚至完全沒觸發過，所以改由電腦自己每 10 分鐘觸發。
- 電腦關機時，雨量、CCTV 只能靠 GitHub 的排程，可能很久才更新一次。
- 電腦關機或睡眠的時段沒有水位紀錄；網頁上的水位站會因為資料過期而標成離線。
- 資料庫存在 repo 的 Release「data」（公開，**請不要刪**，刪了歷史就從頭開始）

### 設定步驟

**1. repo 設定**（GitHub 網頁上 repo 的 Settings）

- **Pages**：Source 選「GitHub Actions」（已設定過可跳過）。
- **Secrets and variables → Actions**：New repository secret，名稱 `CWA_API_KEY`，值填氣象署授權碼。沒填的話雨量抓不到。
- **Actions → General**：外部 fork 的 pull request workflow 那一區，選最嚴格的「所有外部貢獻者都要核准」（Require approval for all outside collaborators／external contributors）。
  - repo 是公開的，又用你的電腦當 runner，這步一定要做，避免別人的 PR 在你的電腦上執行程式。

**2. 在你的電腦安裝 runner**

1. Settings → Actions → Runners → **New self-hosted runner**，選 Windows、x64。
2. 用**系統管理員身分**開 PowerShell，照頁面上的指令執行：下載、解壓、執行 `config.cmd`。
   - 建議放在 `C:\actions-runner`，不要放在專案資料夾或「下載」裡。
   - 頁面上的 token 只能用一次，而且很快過期，不要分享給別人。
3. `config.cmd` 問問題時：
   - runner group、名稱、work folder：直接 Enter。
   - **labels：輸入 `taiwan`**（workflow 靠這個標籤找到你的電腦）。
   - 要不要 run as service：選 **Y**，service 帳號直接 Enter。這樣開機就自動執行，不用登入，也不用開視窗。
4. 回到 Settings → Actions → Runners，看到你的電腦顯示 **Idle** 就完成了。

用樹莓派等 Linux 機器也可以，選 Linux 照做即可，workflow 兩種系統都支援。
你的電腦只會執行 `collect-water.yml`：用 PowerShell 下載水利署的公開資料再上傳，不會 checkout、也不會執行 repo 裡的程式。

**3. 設定每 10 分鐘自動觸發（Windows 工作排程器）**

先建立一個只能觸發這個 repo Actions 的 token：

1. GitHub 右上角頭像 → **Settings** → 左側最下面 **Developer settings** → **Personal access tokens** → **Fine-grained tokens** → **Generate new token**。
2. 填寫：
   - **Token name**：例如 `water-trigger`。
   - **Expiration**：選一個期限（例如一年），到期後要重新產生。
   - **Repository access**：選 **Only select repositories**，只勾這個 repo。
   - **Permissions**：Repository permissions 的 **Actions** 設成 **Read and write**，其他都不用加（Metadata 會自動變成唯讀，這是必要的）。
3. 按 **Generate token**，複製 `github_pat_` 開頭的 token。它只會顯示這一次，不要貼到聊天室、檔案或 commit 裡。

再用**系統管理員身分**開 PowerShell，到專案資料夾執行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\install-water-trigger.ps1
```

- 這台電腦的執行原則是 AllSigned，所以要加 `-ExecutionPolicy Bypass`。
- 腳本會請你貼上 token（畫面只顯示 `*`），確認能用之後：
  - 把 token 存到 `C:\ProgramData\disaster-dashboard`：只有系統管理員能修改，一般使用者和 runner 都讀不到；
  - 在工作排程器建立「disaster-dashboard → collect-water」：以 LOCAL SERVICE 身分每 10 分鐘執行，不用登入，不會跳出視窗；
  - 立刻試跑一次，顯示成功或失敗的原因。
- 成功後，Actions 頁面的 Collect water levels 每 10 分鐘會多一筆（顯示 Manually run，因為是用 API 觸發的）。
- 查看紀錄：`Get-Content C:\ProgramData\disaster-dashboard\trigger-water.log -Encoding UTF8 -Tail 20`。
- **token 到期或要換 token**：重新執行同一個指令。
- **移除**：同一個指令最後加 `-Uninstall`，再到 GitHub 把 token 刪掉。

Linux 的 runner 改用 cron 定時呼叫同一個 API（`POST /repos/{owner}/{repo}/actions/workflows/collect-water.yml/dispatches`，body `{"ref":"main"}`）。

**4. push 到 main**

push 後 `deploy.yml` 會先跑一次。之後可以在 repo 的 Actions 頁面：

- 看每次執行的結果；
- 手動執行：選 workflow → Run workflow；
- 確認資料庫：第一次成功後，Releases 會多一個「data」（Pre-release）。

### 注意

- 水位站要有座標才會顯示，座標放在 `backend/data/water_station_meta.json`。水利署新增測站、網頁提醒「缺少座標」的數量變多時，在 `backend` 資料夾執行 `.venv\Scripts\python.exe tools\build_water_meta.py` 重新產生（要在台灣的網路），再 commit。
- 公開 repo 連續 60 天沒有 commit，GitHub 會自動停用雨量、CCTV 的排程（會寄信通知），到 Actions 頁面重新啟用即可。水位是電腦觸發的，不受影響。
- 水位突然停了：先看 `trigger-water.log` 最後幾行，最常見的是 token 過期（401），重新產生 token 再執行安裝腳本。
- 想在本機看 GitHub Pages 的樣子：執行 `npm run export-data`，把 `.env` 的 `VITE_DATA_MODE` 改成 `static`，再執行 `npm run dev:frontend`。

## 更換底圖

預設使用 OpenStreetMap。若想換成國土測繪中心（NLSC）的電子地圖圖磚，修改 `src/config.js` 的 `TILE`。
圖磚網址格式與使用條款請到 NLSC 官方網站確認後再替換，並更新 `attribution`。
