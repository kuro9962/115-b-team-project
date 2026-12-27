"""SQLite 資料層：連線、建表、密碼雜湊、Seed Data。只使用 Python 標準函式庫。"""
import hashlib
import hmac
import os
import secrets
import sqlite3
from datetime import datetime, timedelta

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("EVENT_DB_PATH") or os.path.join(BASE_DIR, "data", "app.db")

TIME_FMT = "%Y-%m-%dT%H:%M"          # 活動時間 / 截止時間（本機時間，分鐘精度）
STAMP_FMT = "%Y-%m-%dT%H:%M:%S"      # 報名時間 / 建立時間

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT    NOT NULL,
    email         TEXT    NOT NULL UNIQUE,
    password_hash TEXT    NOT NULL,
    role          TEXT    NOT NULL CHECK (role IN ('user', 'admin')),
    created_at    TEXT    NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT    NOT NULL,
    start_time  TEXT    NOT NULL,
    location    TEXT    NOT NULL,
    deadline    TEXT    NOT NULL,
    capacity    INTEGER NOT NULL CHECK (capacity > 0),
    description TEXT    NOT NULL DEFAULT '',
    poster      TEXT,                     -- 海報網址路徑（/uploads/... 或 /posters/...），沒有海報為 NULL
    created_at  TEXT    NOT NULL
);
CREATE TABLE IF NOT EXISTS registrations (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id   INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    user_id    INTEGER NOT NULL REFERENCES users(id)  ON DELETE CASCADE,
    created_at TEXT    NOT NULL,
    UNIQUE (event_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_reg_event ON registrations(event_id);
CREATE INDEX IF NOT EXISTS idx_reg_user  ON registrations(user_id);

-- 候補名單：依 id 由小到大排隊
CREATE TABLE IF NOT EXISTS waitlist (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id   INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    user_id    INTEGER NOT NULL REFERENCES users(id)  ON DELETE CASCADE,
    created_at TEXT    NOT NULL,
    UNIQUE (event_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_wait_event ON waitlist(event_id);

-- 站內通知：type = reminder（活動前一天提醒）/ promoted（候補遞補成功）
CREATE TABLE IF NOT EXISTS notifications (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id)  ON DELETE CASCADE,
    event_id   INTEGER REFERENCES events(id) ON DELETE CASCADE,
    type       TEXT    NOT NULL CHECK (type IN ('reminder', 'promoted')),
    message    TEXT    NOT NULL,
    is_read    INTEGER NOT NULL DEFAULT 0,
    created_at TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_notif_user ON notifications(user_id, is_read);
-- 每位使用者對同一活動只會收到一次提醒
CREATE UNIQUE INDEX IF NOT EXISTS uq_reminder ON notifications(user_id, event_id) WHERE type = 'reminder';
"""


def connect():
    """每個請求開一條連線；autocommit 模式，需要交易時手動 BEGIN IMMEDIATE。"""
    conn = sqlite3.connect(DB_PATH, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def hash_password(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 120_000)
    return salt.hex() + "$" + digest.hex()


def verify_password(password, stored):
    try:
        salt_hex, digest_hex = stored.split("$", 1)
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), 120_000
        )
        return hmac.compare_digest(digest.hex(), digest_hex)
    except ValueError:
        return False


def now_stamp():
    return datetime.now().strftime(STAMP_FMT)


def now_minute():
    return datetime.now().strftime(TIME_FMT)


def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = connect()
    try:
        conn.executescript(SCHEMA)
        # 舊版資料庫（尚無 poster 欄位）自動補欄位
        columns = [r["name"] for r in conn.execute("PRAGMA table_info(events)")]
        if "poster" not in columns:
            conn.execute("ALTER TABLE events ADD COLUMN poster TEXT")
        _seed(conn)
    finally:
        conn.close()


# Seed 活動的海報：隨專案附上的 SVG（public/posters/）
SEED_POSTERS = {
    "資工系迎新茶會": "/posters/welcome-tea.svg",
    "AI 工作坊：用 Python 做出第一個模型": "/posters/ai-workshop.svg",
    "校園路跑嘉年華": "/posters/fun-run.svg",
    "社團博覽會": "/posters/club-expo.svg",
}

SURNAMES = "王李張劉陳楊黃趙吳周"
GIVEN_NAMES = ["雅婷", "家豪", "怡君", "承翰", "佳穎", "冠宇", "思妤", "柏翰"]


def _seed(conn):
    users_empty = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
    events_empty = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0
    if not (users_empty and events_empty):
        return

    now = datetime.now()

    def at(days, hour, minute=0):
        t = (now + timedelta(days=days)).replace(hour=hour, minute=minute, second=0, microsecond=0)
        return t.strftime(TIME_FMT)

    def minutes_ago(m):
        return (now - timedelta(minutes=m)).strftime(STAMP_FMT)

    soon_start = (now + timedelta(hours=20)).strftime(TIME_FMT)
    soon_deadline = (now + timedelta(hours=10)).strftime(TIME_FMT)

    # 具名帳號（密碼皆 1234）。示範學生 66 位為 user01~user66@test.com，用來填充報名與候補名單。
    named = [
        ("管理員", "admin@test.com", "admin"),
        ("測試學生", "student@test.com", "user"),
        ("王小明", "ming@test.com", "user"),
        ("陳小華", "hua@test.com", "user"),
        ("林小美", "mei@test.com", "user"),
        ("張大同", "tung@test.com", "user"),
    ]
    fillers = [
        (SURNAMES[i % 10] + GIVEN_NAMES[(i // 10) % len(GIVEN_NAMES)], f"user{i + 1:02d}@test.com", "user")
        for i in range(66)
    ]
    # 候選人池：前 4 位是具名學生，其餘為示範學生，共 70 位
    pool = ["ming@test.com", "hua@test.com", "mei@test.com", "tung@test.com"] + [f[1] for f in fillers]

    events = [
        # (標題, 活動時間, 地點, 截止時間, 名額, 簡介, 已報名 email 清單, 候補 email 清單)
        (
            "資工系迎新茶會", at(7, 14), "學生活動中心 2F", at(5, 23, 59), 50,
            "歡迎新生加入資工系大家庭！現場有茶點、系學會介紹與學長姊經驗分享，"
            "也會有小遊戲與抽獎，歡迎帶著好奇心來認識新朋友。",
            pool[0:50],                                  # 50 / 50，已額滿
            ["student@test.com"] + pool[50:64],          # 候補 15 人，測試學生排第 1 位
        ),
        (
            "AI 工作坊：用 Python 做出第一個模型", at(10, 9), "資訊大樓 305 電腦教室", at(8, 23, 59), 30,
            "從零開始，用三小時完成資料前處理、訓練與評估。\n"
            "請自備筆電並先安裝 Python 3。名額有限，額滿為止。",
            pool[0:20], [],                              # 20 / 30，可報名
        ),
        (
            "校園路跑嘉年華", at(2, 8), "田徑場", at(-1, 23, 59), 100,
            "5K 休閒路跑，完賽即贈紀念毛巾與運動飲料。本活動報名已截止，歡迎現場加油。",
            pool[5:50], [],                              # 45 / 100，報名已截止
        ),
        (
            # 約 20 小時後開始：伺服器啟動時就會觸發「活動前一天提醒」
            "社團博覽會", soon_start, "中央廣場", soon_deadline, 60,
            "各社團擺攤招募新血，現場有闖關遊戲與小禮物。測試學生已報名此活動，"
            "可在「通知」頁看到活動前一天提醒。",
            ["student@test.com"] + pool[20:59], [],      # 40 / 60，測試學生已報名
        ),
    ]

    conn.execute("BEGIN")
    try:
        ids = {}
        shared_hash = hash_password("1234")  # Seed 帳號密碼相同，共用同一組雜湊以加快啟動
        for name, email, role in named + fillers:
            cur = conn.execute(
                "INSERT INTO users (name, email, password_hash, role, created_at) VALUES (?,?,?,?,?)",
                (name, email, shared_hash, role, now_stamp()),
            )
            ids[email] = cur.lastrowid
        for n, (title, start, place, deadline, cap, desc, attendees, waiters) in enumerate(events):
            cur = conn.execute(
                "INSERT INTO events (title, start_time, location, deadline, capacity, description, poster, created_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (title, start, place, deadline, cap, desc, SEED_POSTERS.get(title), now_stamp()),
            )
            for i, email in enumerate(attendees):
                conn.execute(
                    "INSERT INTO registrations (event_id, user_id, created_at) VALUES (?,?,?)",
                    (cur.lastrowid, ids[email], minutes_ago(3000 - i * 30 - n * 7)),
                )
            for i, email in enumerate(waiters):
                conn.execute(
                    "INSERT INTO waitlist (event_id, user_id, created_at) VALUES (?,?,?)",
                    (cur.lastrowid, ids[email], minutes_ago(600 - i * 10)),
                )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
