"""活動報名管理系統（期中 Demo）：HTTP 伺服器 + REST API + 靜態檔案。
只使用 Python 標準函式庫，不需 pip install。啟動：py server.py
"""
import json
import mimetypes
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
import traceback
import webbrowser
from contextlib import contextmanager
from datetime import datetime
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse

import db
import services

HOST = "127.0.0.1"
PORT = int(os.environ.get("PORT", "8000"))
PUBLIC_DIR = os.path.join(db.BASE_DIR, "public")
COOKIE_NAME = "sid"
MAX_BODY = 64 * 1024
REMINDER_INTERVAL = 60  # 秒：多久檢查一次是否有活動需要發送提醒
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

SESSIONS = {}  # token -> user_id（存在記憶體，重啟伺服器後需重新登入）

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".json": "application/json; charset=utf-8",
}


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


# ---------- 驗證輔助 ----------

def str_field(body, key, min_len, max_len, label, strip=True):
    value = body.get(key)
    if not isinstance(value, str):
        raise ApiError(400, f"{label}為必填")
    if strip:
        value = value.strip()
    if not (min_len <= len(value) <= max_len):
        if min_len == 0:
            raise ApiError(400, f"{label}最多 {max_len} 字")
        raise ApiError(400, f"{label}長度需介於 {min_len} 到 {max_len} 字")
    return value


def time_field(body, key, label):
    value = body.get(key)
    try:
        return datetime.strptime(str(value), db.TIME_FMT).strftime(db.TIME_FMT)
    except ValueError:
        raise ApiError(400, f"{label}格式不正確")


def capacity_field(body):
    value = body.get("capacity")
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value.strip())
    if isinstance(value, bool) or not isinstance(value, int) or not (1 <= value <= 10000):
        raise ApiError(400, "名額上限需為 1 到 10000 的整數")
    return value


# ---------- 請求上下文 ----------

class Ctx:
    def __init__(self, handler, conn):
        self.h = handler
        self.conn = conn
        self.headers = []  # 額外回應標頭（如 Set-Cookie）
        self._user = False

    def body(self):
        try:
            length = int(self.h.headers.get("Content-Length") or 0)
        except ValueError:
            raise ApiError(400, "請求格式錯誤")
        if length > MAX_BODY:
            self.h.close_connection = True
            raise ApiError(413, "請求內容過大")
        raw = self.h.rfile.read(length) if length else b""
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            raise ApiError(400, "請求格式錯誤")
        if not isinstance(data, dict):
            raise ApiError(400, "請求格式錯誤")
        return data

    @property
    def user(self):
        if self._user is False:
            self._user = None
            cookie = SimpleCookie()
            try:
                cookie.load(self.h.headers.get("Cookie", ""))
            except Exception:
                cookie = SimpleCookie()
            morsel = cookie.get(COOKIE_NAME)
            user_id = SESSIONS.get(morsel.value) if morsel else None
            if user_id:
                self._user = self.conn.execute(
                    "SELECT id, name, email, role FROM users WHERE id = ?", (user_id,)
                ).fetchone()
        return self._user

    def require_login(self):
        if not self.user:
            raise ApiError(401, "請先登入")
        return self.user

    def require_admin(self):
        user = self.require_login()
        if user["role"] != "admin":
            raise ApiError(403, "需要管理員權限")
        return user

    def start_session(self, user_id):
        token = secrets.token_urlsafe(32)
        SESSIONS[token] = user_id
        self.headers.append(("Set-Cookie", f"{COOKIE_NAME}={token}; Path=/; HttpOnly; SameSite=Lax"))


def user_view(row):
    return {"id": row["id"], "name": row["name"], "email": row["email"], "role": row["role"]}


# ---------- 活動資料組裝 ----------

EVENT_SQL = (
    "SELECT e.*, "
    "(SELECT COUNT(*) FROM registrations r WHERE r.event_id = e.id) AS registered_count, "
    "(SELECT COUNT(*) FROM waitlist w WHERE w.event_id = e.id) AS waitlist_count "
    "FROM events e"
)

now_minute = db.now_minute


@contextmanager
def write_tx(conn):
    """寫入交易：BEGIN IMMEDIATE 先取得寫入鎖，讓「檢查 → 寫入」不會被其他請求插隊。"""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def event_view(row, my_regs, now, my_wait=None):
    my_wait = my_wait or {}
    remaining = max(row["capacity"] - row["registered_count"], 0)
    reg_id = my_regs.get(row["id"])
    wait_id, wait_pos = my_wait.get(row["id"], (None, None))
    if reg_id:
        state = "registered"
    elif wait_id:
        state = "waitlisted"
    elif now > row["deadline"]:
        state = "closed"
    elif remaining <= 0:
        state = "full"
    else:
        state = "open"
    return {
        "id": row["id"],
        "title": row["title"],
        "start_time": row["start_time"],
        "location": row["location"],
        "deadline": row["deadline"],
        "capacity": row["capacity"],
        "description": row["description"],
        "registered_count": row["registered_count"],
        "remaining": remaining,
        "waitlist_count": row["waitlist_count"],
        "state": state,  # open / full / closed / registered / waitlisted
        "my_registration_id": reg_id,
        "my_waitlist_id": wait_id,
        "waitlist_position": wait_pos,
        "can_cancel": bool(reg_id) and now < row["start_time"],
    }


def my_registrations_map(ctx):
    if not ctx.user:
        return {}
    rows = ctx.conn.execute(
        "SELECT id, event_id FROM registrations WHERE user_id = ?", (ctx.user["id"],)
    ).fetchall()
    return {r["event_id"]: r["id"] for r in rows}


def my_waitlist_map(ctx):
    """event_id -> (候補 id, 目前排第幾位)"""
    if not ctx.user:
        return {}
    rows = ctx.conn.execute(
        "SELECT w.id, w.event_id, "
        "(SELECT COUNT(*) FROM waitlist x WHERE x.event_id = w.event_id AND x.id <= w.id) AS pos "
        "FROM waitlist w WHERE w.user_id = ?",
        (ctx.user["id"],),
    ).fetchall()
    return {r["event_id"]: (r["id"], r["pos"]) for r in rows}


def load_event(ctx, event_id):
    row = ctx.conn.execute(EVENT_SQL + " WHERE e.id = ?", (event_id,)).fetchone()
    if not row:
        raise ApiError(404, "找不到活動")
    return event_view(row, my_registrations_map(ctx), now_minute(), my_waitlist_map(ctx))


def unread_count(ctx):
    if not ctx.user:
        return 0
    return ctx.conn.execute(
        "SELECT COUNT(*) FROM notifications WHERE user_id = ? AND is_read = 0", (ctx.user["id"],)
    ).fetchone()[0]


# ---------- API handlers ----------

def h_register_account(ctx):
    b = ctx.body()
    name = str_field(b, "name", 1, 30, "姓名")
    email = str_field(b, "email", 3, 100, "Email").lower()
    if not EMAIL_RE.match(email):
        raise ApiError(400, "Email 格式不正確")
    password = str_field(b, "password", 4, 100, "密碼", strip=False)
    try:
        cur = ctx.conn.execute(
            "INSERT INTO users (name, email, password_hash, role, created_at) VALUES (?,?,?,?,?)",
            (name, email, db.hash_password(password), "user", db.now_stamp()),
        )
    except sqlite3.IntegrityError:
        raise ApiError(409, "此 Email 已被註冊")
    ctx.start_session(cur.lastrowid)
    return 201, {"user": {"id": cur.lastrowid, "name": name, "email": email, "role": "user"}}


def h_login(ctx):
    b = ctx.body()
    email = str(b.get("email", "")).strip().lower()
    password = b.get("password")
    row = ctx.conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    if not row or not isinstance(password, str) or not db.verify_password(password, row["password_hash"]):
        raise ApiError(401, "Email 或密碼錯誤")
    ctx.start_session(row["id"])
    return 200, {"user": user_view(row)}


def h_logout(ctx):
    for part in (ctx.h.headers.get("Cookie") or "").split(";"):
        name, _, value = part.strip().partition("=")
        if name == COOKIE_NAME:
            SESSIONS.pop(value, None)
    ctx.headers.append(("Set-Cookie", f"{COOKIE_NAME}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax"))
    return 200, {"ok": True}


def h_me(ctx):
    return 200, {"user": user_view(ctx.user) if ctx.user else None, "unread": unread_count(ctx)}


def h_events(ctx):
    my_regs, my_wait, now = my_registrations_map(ctx), my_waitlist_map(ctx), now_minute()
    rows = ctx.conn.execute(EVENT_SQL + " ORDER BY e.start_time, e.id").fetchall()
    return 200, {"events": [event_view(r, my_regs, now, my_wait) for r in rows]}


def h_event_detail(ctx, event_id):
    return 200, {"event": load_event(ctx, int(event_id))}


def require_student(ctx):
    user = ctx.require_login()
    if user["role"] != "user":
        raise ApiError(403, "管理員帳號不能報名活動")
    return user


def h_signup(ctx, event_id):
    user = require_student(ctx)
    event_id = int(event_id)
    conn = ctx.conn
    with write_tx(conn):  # 鎖定寫入，避免同時報名超過名額
        event = conn.execute(EVENT_SQL + " WHERE e.id = ?", (event_id,)).fetchone()
        if not event:
            raise ApiError(404, "找不到活動")
        if conn.execute(
            "SELECT 1 FROM registrations WHERE event_id = ? AND user_id = ?", (event_id, user["id"])
        ).fetchone():
            raise ApiError(409, "你已報名此活動，不可重複報名")
        if now_minute() > event["deadline"]:
            raise ApiError(400, "報名已截止")
        if event["registered_count"] >= event["capacity"]:
            raise ApiError(409, "名額已額滿")
        # 若先前在候補名單中（理論上不會發生），一併移除
        conn.execute("DELETE FROM waitlist WHERE event_id = ? AND user_id = ?", (event_id, user["id"]))
        conn.execute(
            "INSERT INTO registrations (event_id, user_id, created_at) VALUES (?,?,?)",
            (event_id, user["id"], db.now_stamp()),
        )
    return 201, {"event": load_event(ctx, event_id)}


def h_waitlist_join(ctx, event_id):
    user = require_student(ctx)
    event_id = int(event_id)
    conn = ctx.conn
    with write_tx(conn):
        event = conn.execute(EVENT_SQL + " WHERE e.id = ?", (event_id,)).fetchone()
        if not event:
            raise ApiError(404, "找不到活動")
        if conn.execute(
            "SELECT 1 FROM registrations WHERE event_id = ? AND user_id = ?", (event_id, user["id"])
        ).fetchone():
            raise ApiError(409, "你已報名此活動")
        if conn.execute(
            "SELECT 1 FROM waitlist WHERE event_id = ? AND user_id = ?", (event_id, user["id"])
        ).fetchone():
            raise ApiError(409, "你已在候補名單中")
        if now_minute() > event["deadline"]:
            raise ApiError(400, "報名已截止，無法候補")
        if event["registered_count"] < event["capacity"]:
            raise ApiError(409, "目前還有名額，請直接報名")
        conn.execute(
            "INSERT INTO waitlist (event_id, user_id, created_at) VALUES (?,?,?)",
            (event_id, user["id"], db.now_stamp()),
        )
    return 201, {"event": load_event(ctx, event_id)}


def h_waitlist_leave(ctx, wait_id):
    user = ctx.require_login()
    cur = ctx.conn.execute(
        "DELETE FROM waitlist WHERE id = ? AND user_id = ?", (int(wait_id), user["id"])
    )
    if cur.rowcount == 0:
        raise ApiError(404, "找不到這筆候補紀錄")
    return 200, {"ok": True}


def h_my_registrations(ctx):
    user = ctx.require_login()
    now = now_minute()
    rows = ctx.conn.execute(
        "SELECT r.id AS registration_id, r.created_at AS registered_at, e.id AS event_id, e.title, "
        "e.start_time, e.location, e.deadline FROM registrations r JOIN events e ON e.id = r.event_id "
        "WHERE r.user_id = ? ORDER BY e.start_time, r.id",
        (user["id"],),
    ).fetchall()
    items = [
        {
            "registration_id": r["registration_id"],
            "registered_at": r["registered_at"],
            "event_id": r["event_id"],
            "title": r["title"],
            "start_time": r["start_time"],
            "location": r["location"],
            "can_cancel": now < r["start_time"],
        }
        for r in rows
    ]
    wait_rows = ctx.conn.execute(
        "SELECT w.id, w.created_at, e.id AS event_id, e.title, e.start_time, e.location, "
        "(SELECT COUNT(*) FROM waitlist x WHERE x.event_id = w.event_id AND x.id <= w.id) AS position "
        "FROM waitlist w JOIN events e ON e.id = w.event_id WHERE w.user_id = ? ORDER BY e.start_time, w.id",
        (user["id"],),
    ).fetchall()
    waitlist = [
        {
            "waitlist_id": r["id"], "joined_at": r["created_at"], "event_id": r["event_id"],
            "title": r["title"], "start_time": r["start_time"], "location": r["location"],
            "position": r["position"],
        }
        for r in wait_rows
    ]
    return 200, {"registrations": items, "waitlist": waitlist}


def h_cancel(ctx, reg_id):
    user = ctx.require_login()
    conn = ctx.conn
    with write_tx(conn):
        row = conn.execute(
            "SELECT r.id, r.event_id, e.start_time FROM registrations r JOIN events e ON e.id = r.event_id "
            "WHERE r.id = ? AND r.user_id = ?",
            (int(reg_id), user["id"]),
        ).fetchone()
        if not row:
            raise ApiError(404, "找不到這筆報名紀錄")
        if now_minute() >= row["start_time"]:
            raise ApiError(400, "活動已開始，無法取消報名")
        conn.execute("DELETE FROM registrations WHERE id = ?", (row["id"],))
        promoted = services.promote_waitlist(conn, row["event_id"])  # 名額 +1，候補第一位自動遞補
    return 200, {"ok": True, "promoted": promoted}


def h_notifications(ctx):
    user = ctx.require_login()
    rows = ctx.conn.execute(
        "SELECT id, event_id, type, message, is_read, created_at FROM notifications "
        "WHERE user_id = ? ORDER BY id DESC LIMIT 50",
        (user["id"],),
    ).fetchall()
    return 200, {
        "notifications": [
            {"id": r["id"], "event_id": r["event_id"], "type": r["type"], "message": r["message"],
             "is_read": bool(r["is_read"]), "created_at": r["created_at"]}
            for r in rows
        ],
        "unread": unread_count(ctx),
    }


def h_notifications_read(ctx):
    user = ctx.require_login()
    ctx.conn.execute("UPDATE notifications SET is_read = 1 WHERE user_id = ?", (user["id"],))
    return 200, {"ok": True}


def h_admin_create_event(ctx):
    ctx.require_admin()
    b = ctx.body()
    title = str_field(b, "title", 1, 100, "活動名稱")
    location = str_field(b, "location", 1, 100, "地點")
    description = str_field(b, "description", 0, 2000, "簡介")
    start = time_field(b, "start_time", "活動時間")
    deadline = time_field(b, "deadline", "截止時間")
    capacity = capacity_field(b)
    if deadline > start:
        raise ApiError(400, "報名截止時間不能晚於活動時間")
    cur = ctx.conn.execute(
        "INSERT INTO events (title, start_time, location, deadline, capacity, description, created_at)"
        " VALUES (?,?,?,?,?,?,?)",
        (title, start, location, deadline, capacity, description, db.now_stamp()),
    )
    return 201, {"event": load_event(ctx, cur.lastrowid)}


def h_admin_registrations(ctx, event_id):
    ctx.require_admin()
    event = load_event(ctx, int(event_id))
    rows = ctx.conn.execute(
        "SELECT r.id, r.created_at, u.name, u.email FROM registrations r "
        "JOIN users u ON u.id = r.user_id WHERE r.event_id = ? ORDER BY r.created_at, r.id",
        (event["id"],),
    ).fetchall()
    wait_rows = ctx.conn.execute(
        "SELECT w.id, w.created_at, u.name, u.email FROM waitlist w "
        "JOIN users u ON u.id = w.user_id WHERE w.event_id = ? ORDER BY w.id",
        (event["id"],),
    ).fetchall()
    return 200, {
        "event": event,
        "registrations": [
            {"id": r["id"], "name": r["name"], "email": r["email"], "registered_at": r["created_at"]}
            for r in rows
        ],
        "waitlist": [
            {"id": r["id"], "position": i + 1, "name": r["name"], "email": r["email"], "joined_at": r["created_at"]}
            for i, r in enumerate(wait_rows)
        ],
    }


def h_admin_dashboard(ctx):
    ctx.require_admin()
    conn, now = ctx.conn, now_minute()
    events = [
        event_view(r, {}, now)
        for r in conn.execute(EVENT_SQL + " ORDER BY e.start_time, e.id").fetchall()
    ]
    for ev in events:
        ev["fill_rate"] = round(ev["registered_count"] * 100 / ev["capacity"])
    status = {"open": 0, "full": 0, "closed": 0}
    for ev in events:
        status[ev["state"]] += 1
    # 熱門活動：尚未開始的活動，以「熱度 = 已報名 + 候補」排名；只列前 6 名，其餘合併為「其他」
    upcoming_events = [e for e in events if e["start_time"] > now]
    for e in upcoming_events:
        e["heat"] = e["registered_count"] + e["waitlist_count"]
    ranked = sorted((e for e in upcoming_events if e["heat"] > 0), key=lambda e: (-e["heat"], e["start_time"]))
    heat_total = sum(e["heat"] for e in ranked)
    popular = [
        {"id": e["id"], "title": e["title"], "registered_count": e["registered_count"],
         "waitlist_count": e["waitlist_count"], "heat": e["heat"], "share": e["heat"] / heat_total}
        for e in ranked[:6]
    ]
    if len(ranked) > 6:
        rest = sum(e["heat"] for e in ranked[6:])
        popular.append({"id": None, "title": "其他", "registered_count": None, "waitlist_count": None,
                        "heat": rest, "share": rest / heat_total})
    recent = conn.execute(
        "SELECT u.name, e.id AS event_id, e.title, r.created_at FROM registrations r "
        "JOIN users u ON u.id = r.user_id JOIN events e ON e.id = r.event_id "
        "ORDER BY r.created_at DESC, r.id DESC LIMIT 10"
    ).fetchall()
    return 200, {
        "totals": {
            "events": len(events),
            "students": conn.execute("SELECT COUNT(*) FROM users WHERE role = 'user'").fetchone()[0],
            "registrations": sum(e["registered_count"] for e in events),
            "seats": sum(e["capacity"] for e in events),
            "waitlist": sum(e["waitlist_count"] for e in events),
            "reminders_sent": conn.execute(
                "SELECT COUNT(*) FROM notifications WHERE type = 'reminder'"
            ).fetchone()[0],
        },
        "status": status,
        "events": events,
        "popular": {"total": heat_total, "items": popular},
        "upcoming": upcoming_events[:5],
        "recent": [
            {"name": r["name"], "event_id": r["event_id"], "title": r["title"], "registered_at": r["created_at"]}
            for r in recent
        ],
    }


def h_admin_send_reminders(ctx):
    ctx.require_admin()
    return 200, {"sent": services.send_due_reminders(ctx.conn)}


ROUTES = [
    ("POST", r"/api/register", h_register_account),
    ("POST", r"/api/login", h_login),
    ("POST", r"/api/logout", h_logout),
    ("GET", r"/api/me", h_me),
    ("GET", r"/api/events", h_events),
    ("GET", r"/api/events/(\d+)", h_event_detail),
    ("POST", r"/api/events/(\d+)/register", h_signup),
    ("POST", r"/api/events/(\d+)/waitlist", h_waitlist_join),
    ("GET", r"/api/my-registrations", h_my_registrations),
    ("DELETE", r"/api/registrations/(\d+)", h_cancel),
    ("DELETE", r"/api/waitlist/(\d+)", h_waitlist_leave),
    ("GET", r"/api/notifications", h_notifications),
    ("POST", r"/api/notifications/read", h_notifications_read),
    ("POST", r"/api/admin/events", h_admin_create_event),
    ("GET", r"/api/admin/events/(\d+)/registrations", h_admin_registrations),
    ("GET", r"/api/admin/dashboard", h_admin_dashboard),
    ("POST", r"/api/admin/send-reminders", h_admin_send_reminders),
]


# ---------- HTTP 層 ----------

class Handler(BaseHTTPRequestHandler):
    server_version = "EventDemo/1.0"

    def log_message(self, fmt, *args):
        if "--quiet" not in sys.argv:
            super().log_message(fmt, *args)

    def do_GET(self):
        self.route("GET")

    def do_POST(self):
        self.route("POST")

    def do_DELETE(self):
        self.route("DELETE")

    def route(self, method):
        path = urlparse(self.path).path
        if path.startswith("/api/"):
            self.handle_api(method, path)
        elif method == "GET":
            self.handle_static(path)
        else:
            self.send_json(405, {"error": "不支援的請求方法"})

    def security_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:")
        self.send_header("Cache-Control", "no-store")

    def send_json(self, status, data, extra_headers=()):
        payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.security_headers()
        for name, value in extra_headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(payload)

    def handle_api(self, method, path):
        conn = db.connect()
        ctx = Ctx(self, conn)
        try:
            for route_method, pattern, fn in ROUTES:
                match = re.fullmatch(pattern, path)
                if match and route_method == method:
                    status, data = fn(ctx, *match.groups())
                    return self.send_json(status, data, ctx.headers)
            raise ApiError(404, "找不到 API")
        except ApiError as e:
            self.send_json(e.status, {"error": e.message}, ctx.headers)
        except Exception:
            traceback.print_exc()
            self.send_json(500, {"error": "伺服器發生錯誤"})
        finally:
            conn.close()

    def handle_static(self, path):
        rel = unquote(path).lstrip("/") or "index.html"
        full = os.path.normpath(os.path.join(PUBLIC_DIR, rel))
        try:
            inside = os.path.commonpath([PUBLIC_DIR, full]) == PUBLIC_DIR
        except ValueError:  # 不同磁碟機
            inside = False
        if not inside or not os.path.isfile(full):
            return self.send_json(404, {"error": "找不到頁面"})
        ext = os.path.splitext(full)[1].lower()
        ctype = CONTENT_TYPES.get(ext) or mimetypes.guess_type(full)[0] or "application/octet-stream"
        with open(full, "rb") as f:
            payload = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(payload)))
        self.security_headers()
        self.end_headers()
        self.wfile.write(payload)


def reminder_loop():
    """背景執行緒：啟動時與之後每分鐘檢查一次，發送「活動前一天」提醒。"""
    while True:
        try:
            conn = db.connect()
            try:
                sent = services.send_due_reminders(conn)
            finally:
                conn.close()
            if sent:
                print(f"[reminder] sent {sent} notification(s)")
        except Exception:
            traceback.print_exc()
        time.sleep(REMINDER_INTERVAL)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    db.init_db()
    threading.Thread(target=reminder_loop, daemon=True).start()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    url = f"http://localhost:{PORT}"
    print(f"Event signup demo running at {url}  (Ctrl+C to stop)")
    print("Admin:   admin@test.com   / 1234")
    print("Student: student@test.com / 1234")
    if "--no-browser" not in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nBye.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
