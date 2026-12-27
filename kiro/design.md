# 設計文件：活動報名管理系統（期中 Demo）

## 1. 技術選型與啟動

| 層 | 選擇 | 理由 |
| --- | --- | --- |
| 前端 | 原生 HTML / CSS / JavaScript（單頁，hash 路由） | 不需建置工具 |
| 後端 | Python 3 標準函式庫（`http.server` + REST API） | 不需 `pip install`，一鍵可跑 |
| 資料庫 | SQLite（標準函式庫 `sqlite3`） | 單一檔案 `data/app.db`，自動建立 |

選用純標準函式庫的原因：此電腦未安裝 Node.js，且 Demo 時不希望依賴網路安裝套件。需求不複雜，用 FastAPI 或 Express 沒有明顯好處。

**啟動**：雙擊 `start.bat`，或執行 `py server.py`（macOS/Linux：`python3 server.py`），瀏覽器會自動開啟 <http://localhost:8000>。
參數：`--no-browser` 不自動開瀏覽器，環境變數 `PORT` 改埠號。
**重置資料**：停止伺服器後刪除 `data/` 資料夾，再啟動即重新建立 Seed Data。
**測試**：`py -m unittest discover -s tests -v`（使用暫存資料庫，不影響 Demo 資料）。

## 2. 專案結構

```
server.py          HTTP 伺服器、路由、API handlers、權限檢查
db.py              連線、建表、密碼雜湊、Seed Data
services.py        候補遞補、站內通知與活動前一天提醒的邏輯
public/
  index.html       頁面骨架
  app.js           前端：路由、各頁面渲染、API 呼叫
  style.css        樣式（RWD）
tests/test_api.py  API 整合測試
start.bat          Windows 一鍵啟動
data/app.db        執行後產生（SQLite）
```

## 3. 資料模型

```
users(id, name, email UNIQUE, password_hash, role['user'|'admin'], created_at)
events(id, title, start_time, location, deadline, capacity>0, description, created_at)
registrations(id, event_id→events, user_id→users, created_at, UNIQUE(event_id, user_id))
waitlist(id, event_id→events, user_id→users, created_at, UNIQUE(event_id, user_id))
notifications(id, user_id→users, event_id→events, type['reminder'|'promoted'], message, is_read, created_at)
```

- 候補順位不另存：以 `waitlist.id` 由小到大排序，「排第幾位」= 同活動中 `id <=` 自己的筆數。
- `notifications` 有部分唯一索引 `UNIQUE(user_id, event_id) WHERE type='reminder'`，搭配 `INSERT OR IGNORE`，由資料庫保證同一人同一活動只會有一則提醒，因此背景排程重複執行也不會重複發送。
- 既有的 `data/app.db` 啟動時會自動補建新資料表（`CREATE TABLE IF NOT EXISTS`），但不會補 Seed Data；要看到完整 Demo 資料請刪除 `data/` 後重啟。

- 時間以 `YYYY-MM-DDTHH:MM` 字串存放（本機時間），字串可直接比較大小。
- **剩餘名額不另存欄位**：`capacity − COUNT(registrations)`。取消報名即刪除該列，名額自然加 1，不會有計數不同步的問題。
- `UNIQUE(event_id, user_id)` 在資料庫層保證不重複報名。

### 活動狀態（對目前使用者）

依序判斷：`registered`（已報名）→ `waitlisted`（候補中）→ `closed`（現在 > 截止時間）→ `full`（剩餘 = 0）→ `open`。
學生看到 `full` 時，按鈕為「加入候補」。

### Seed Data（首次啟動，時間皆相對於啟動當下）

| 活動 | 名額 | 狀態 |
| --- | --- | --- |
| 資工系迎新茶會 | 50（已報名 50，候補 15） | 已額滿；測試學生是候補第 1 位 |
| AI 工作坊：用 Python 做出第一個模型 | 30（已報名 20） | 可報名，剩 10 名 |
| 校園路跑嘉年華 | 100（已報名 45） | 報名已截止 |
| 社團博覽會 | 60（已報名 40，含 `student@test.com`） | 可報名，測試學生顯示「已報名」；約 20 小時後開始，啟動時就會發出活動前一天提醒 |

學生帳號共 71 位，密碼皆為 `1234`：測試學生（`student@test.com`）、王小明（`ming@`）、陳小華（`hua@`）、林小美（`mei@`）、張大同（`tung@`），以及 66 位示範學生（`user01@test.com` 到 `user66@test.com`，姓名由姓氏與名字組合產生）。示範學生用來填充報名與候補名單。
Seed 帳號共用同一組密碼雜湊以加快啟動；一般註冊的帳號各自使用隨機 salt。

## 4. API

回應為 JSON；錯誤格式 `{"error": "訊息"}`，搭配 HTTP 狀態碼。

| 方法 | 路徑 | 權限 | 說明 |
| --- | --- | --- | --- |
| POST | `/api/register` | 公開 | 註冊學生帳號並登入 |
| POST | `/api/login` | 公開 | 登入，設定 `sid` Cookie |
| POST | `/api/logout` | 公開 | 登出 |
| GET | `/api/me` | 公開 | 目前使用者（未登入為 `null`）與未讀通知數 `unread` |
| GET | `/api/events` | 公開 | 活動列表（含剩餘名額、對目前使用者的狀態） |
| GET | `/api/events/{id}` | 公開 | 活動詳情 |
| POST | `/api/events/{id}/register` | 學生 | 報名 |
| POST | `/api/events/{id}/waitlist` | 學生 | 加入候補（限額滿且未截止） |
| GET | `/api/my-registrations` | 登入 | 我的報名與候補（含目前順位） |
| DELETE | `/api/registrations/{id}` | 本人 | 取消報名，並自動遞補候補第一位 |
| DELETE | `/api/waitlist/{id}` | 本人 | 取消候補 |
| GET | `/api/notifications` | 登入 | 最近 50 則通知與未讀數 |
| POST | `/api/notifications/read` | 登入 | 全部標示為已讀 |
| POST | `/api/admin/events` | 管理員 | 新增活動 |
| GET | `/api/admin/events/{id}/registrations` | 管理員 | 活動、報名名單與候補名單 |
| GET | `/api/admin/dashboard` | 管理員 | 儀表板資料：`totals`、`status`、`events`（含 `fill_rate`）、`popular`（熱門活動與佔比）、`upcoming`、`recent` |
| POST | `/api/admin/send-reminders` | 管理員 | 立即檢查並發送活動前一天提醒，回傳 `sent` 數量 |

狀態碼：400 輸入不合法或已截止、401 未登入、403 權限不足、404 不存在、409 已額滿 / 重複報名 / 重複候補 / 仍有名額 / Email 已註冊。

### 報名流程（`POST /api/events/{id}/register`）

1. 檢查已登入且角色為學生。
2. `BEGIN IMMEDIATE` 取得寫入鎖，使「檢查名額 → 寫入」成為不可分割的動作，避免同時報名超過上限。
3. 依序檢查：活動存在 → 未重複報名 → 未超過截止時間 → 人數未達上限。
4. 寫入 `registrations`，`COMMIT`；任何檢查失敗則 `ROLLBACK` 並回傳對應錯誤。

### 候補與遞補

- **加入候補**（`POST /api/events/{id}/waitlist`）同樣在 `BEGIN IMMEDIATE` 內檢查：未報名、未在候補、未截止、確實額滿，才寫入 `waitlist`。
- **取消報名**（`DELETE /api/registrations/{id}`）在同一筆交易內完成三件事：刪除報名、呼叫 `services.promote_waitlist()`、寫入遞補通知。`promote_waitlist` 在名額未滿且有候補時，取 `waitlist.id` 最小的一筆轉成 `registrations` 並通知；若一次空出多個名額會重複執行到補滿為止。
- 因為取消與遞補是同一筆交易，不會出現「名額空出但被別人直接報名搶走」的空窗。

### 活動前一天提醒

- `services.send_due_reminders()` 找出 `start_time` 在「現在」到「24 小時後」之間的活動，對每位已報名者新增 `reminder` 通知；由唯一索引避免重複。
- 觸發方式有兩種：`server.py` 啟動一條背景執行緒（daemon），啟動時及之後每 60 秒執行一次；管理員也可呼叫 `POST /api/admin/send-reminders` 手動觸發。
- 通知只寫入資料庫（站內通知），沒有對外寄信。

## 5. 前端設計

| 路由 | 頁面 | 備註 |
| --- | --- | --- |
| `#/` | 活動列表 | 卡片網格，`auto-fill` 自動換行 |
| `#/event/{id}` | 活動詳情 | 按鈕依登入狀態與活動狀態切換（見需求 R3） |
| `#/login`、`#/register` | 登入、註冊 | 登入頁提供測試帳號一鍵填入 |
| `#/my` | 我的報名 | 取消報名、取消候補前都有 `confirm`；候補區顯示目前順位 |
| `#/notifications` | 通知 | 未讀以「新」標示；開啟頁面後標示全部已讀 |
| `#/admin/dashboard` | 儀表板 | 管理員登入後的預設頁；統計卡片、動態長條圖、熱門活動圓餅圖、即將舉行、最近報名、提醒按鈕（細節見下方「儀表板圖表」） |
| `#/admin` | 後台管理 | 左側新增活動表單，右側活動列表 |
| `#/admin/event/{id}` | 報名名單 | 報名名單與候補名單 |

- 導覽列依角色顯示不同項目（學生：我的報名、通知；管理員：儀表板、後台管理）；後台頁面在前端也檢查角色（真正的權限在後端）。
- 每次換頁會先呼叫 `/api/me` 同步登入狀態與未讀數；另每 30 秒輪詢一次，有新通知時更新導覽列徽章並顯示提示。
- 所有使用者資料經 `esc()` 跳脫後才放入 HTML。
- 按鈕送出期間停用，避免連點；報名成功或失敗後都重新載入最新狀態。
- RWD：卡片網格最小寬 290px；後台在 800px 以下改為單欄；名單表格可橫向捲動。
- 設有 CSP（`default-src 'self'`），因此前端不使用 inline script / inline style。

### 儀表板圖表

不使用外部圖表套件（CSP 為 `default-src 'self'`，且 Demo 不依賴網路），全部用原生 HTML / SVG 加少量 JS 繪製。

- **動態長條圖**：每個活動一組，三根 `div` 長條（名額上限、已報名、候補）。高度以「所有活動中最大的名額上限或候補數」為 100% 換算，用 CSSOM（`element.style.height`）設定，搭配 CSS `transition: height .8s`，數值改變時長條平滑伸縮。活動清單沒變時只更新數值、不重建 DOM，動畫才不會被打斷。
- **熱門活動圓餅圖**：SVG 甜甜圈。每個扇形是一個半徑 40 的 `<circle>`，以 `stroke-dasharray` / `stroke-dashoffset` 決定弧長與起點。數值變動時用 `requestAnimationFrame` 在 800 ms 內由舊佔比補間到新佔比。扇形順序固定依活動 id，排名變動時扇形不會互相跳位；顏色依活動 id 固定。滑鼠移到扇形會顯示該活動的熱度（SVG `<title>`）。
- **熱度與排名**由後端計算（`popular`）：僅納入尚未開始且熱度 > 0 的活動，熱度 = 已報名 + 候補，依熱度由大到小，同分以較早開始者優先；前 6 名之外合併為「其他」。
- **即時更新**：進入儀表板後以 `setInterval` 每 5 秒呼叫 `/api/admin/dashboard`，只在分頁可見時更新；請求失敗時顯示「連線中斷」並於下一個週期重試。換頁時 `route()` 會呼叫 `stopLive()` 清除計時器，避免背景持續輪詢。
- 設定 `prefers-reduced-motion: reduce` 的使用者，長條不做動畫。

## 6. 安全性

- 密碼：PBKDF2-HMAC-SHA256、120,000 次、隨機 salt。
- Session：隨機 token 存記憶體，Cookie 為 `HttpOnly; SameSite=Lax`。
- SQL 全部參數化；請求內容上限 64 KB。
- 靜態檔案路徑做正規化並限制在 `public/` 內（防路徑穿越，有測試）。
- 僅綁定 `127.0.0.1`。

## 7. 已知限制（Demo 取捨）

- 未做登入失敗次數限制、CSRF token（以 SameSite Cookie 與僅接受 JSON 作為基本防護）。
- Session 存於記憶體，重啟後需重新登入。
- 無活動編輯、刪除與分頁功能。
- 通知只有站內通知，沒有 Email / 簡訊；通知與儀表板都靠輪詢更新（通知 30 秒、儀表板 5 秒），不是 WebSocket 即時推播。
- 提醒排程在伺服器程序內執行，伺服器沒開就不會發送（重新啟動後會補發，因為條件是「24 小時內開始」）。
