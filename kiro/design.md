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
```

- 時間以 `YYYY-MM-DDTHH:MM` 字串存放（本機時間），字串可直接比較大小。
- **剩餘名額不另存欄位**：`capacity − COUNT(registrations)`。取消報名即刪除該列，名額自然加 1，不會有計數不同步的問題。
- `UNIQUE(event_id, user_id)` 在資料庫層保證不重複報名。

### 活動狀態（對目前使用者）

依序判斷：`registered`（已報名）→ `closed`（現在 > 截止時間）→ `full`（剩餘 = 0）→ `open`。

### Seed Data（首次啟動，時間皆相對於啟動當下）

| 活動 | 名額 | 狀態 |
| --- | --- | --- |
| 資工系迎新茶會 | 50（已報名 2） | 可報名 |
| AI 工作坊：用 Python 做出第一個模型 | 3（已報名 3） | 已額滿 |
| 校園路跑嘉年華 | 100（已報名 1） | 報名已截止 |
| 職涯講座：履歷與面試攻略 | 5（已報名 3，含 `student@test.com`） | 可報名，測試學生顯示「已報名」 |

另有 4 位示範學生（密碼皆 `1234`）用來填充名單：王小明、陳小華、林小美、張大同。

## 4. API

回應為 JSON；錯誤格式 `{"error": "訊息"}`，搭配 HTTP 狀態碼。

| 方法 | 路徑 | 權限 | 說明 |
| --- | --- | --- | --- |
| POST | `/api/register` | 公開 | 註冊學生帳號並登入 |
| POST | `/api/login` | 公開 | 登入，設定 `sid` Cookie |
| POST | `/api/logout` | 公開 | 登出 |
| GET | `/api/me` | 公開 | 目前使用者，未登入為 `null` |
| GET | `/api/events` | 公開 | 活動列表（含剩餘名額、對目前使用者的狀態） |
| GET | `/api/events/{id}` | 公開 | 活動詳情 |
| POST | `/api/events/{id}/register` | 學生 | 報名 |
| GET | `/api/my-registrations` | 登入 | 我的報名 |
| DELETE | `/api/registrations/{id}` | 本人 | 取消報名 |
| POST | `/api/admin/events` | 管理員 | 新增活動 |
| GET | `/api/admin/events/{id}/registrations` | 管理員 | 活動與報名名單 |

狀態碼：400 輸入不合法或已截止、401 未登入、403 權限不足、404 不存在、409 已額滿 / 重複報名 / Email 已註冊。

### 報名流程（`POST /api/events/{id}/register`）

1. 檢查已登入且角色為學生。
2. `BEGIN IMMEDIATE` 取得寫入鎖，使「檢查名額 → 寫入」成為不可分割的動作，避免同時報名超過上限。
3. 依序檢查：活動存在 → 未重複報名 → 未超過截止時間 → 人數未達上限。
4. 寫入 `registrations`，`COMMIT`；任何檢查失敗則 `ROLLBACK` 並回傳對應錯誤。

## 5. 前端設計

| 路由 | 頁面 | 備註 |
| --- | --- | --- |
| `#/` | 活動列表 | 卡片網格，`auto-fill` 自動換行 |
| `#/event/{id}` | 活動詳情 | 按鈕依登入狀態與活動狀態切換（見需求 R3） |
| `#/login`、`#/register` | 登入、註冊 | 登入頁提供測試帳號一鍵填入 |
| `#/my` | 我的報名 | 取消前 `confirm` |
| `#/admin` | 後台管理 | 左側新增活動表單，右側活動列表 |
| `#/admin/event/{id}` | 報名名單 | 姓名、Email、報名時間 |

- 導覽列依角色顯示不同項目；後台頁面在前端也檢查角色（真正的權限在後端）。
- 所有使用者資料經 `esc()` 跳脫後才放入 HTML。
- 按鈕送出期間停用，避免連點；報名成功或失敗後都重新載入最新狀態。
- RWD：卡片網格最小寬 290px；後台在 800px 以下改為單欄；名單表格可橫向捲動。
- 設有 CSP（`default-src 'self'`），因此前端不使用 inline script / inline style。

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
