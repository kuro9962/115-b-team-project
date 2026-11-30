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
import traceback
import webbrowser
from datetime import datetime
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse

import db

HOST = "127.0.0.1"
PORT = int(os.environ.get("PORT", "8000"))
PUBLIC_DIR = os.path.join(db.BASE_DIR, "public")
COOKIE_NAME = "sid"
MAX_BODY = 64 * 1024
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
    "SELECT e.*, (SELECT COUNT(*) FROM registrations r WHERE r.event_id = e.id) AS registered_count "
    "FROM events e"
)


def now_minute():
    return datetime.now().strftime(db.TIME_FMT)


def event_view(row, my_regs, now):
    remaining = max(row["capacity"] - row["registered_count"], 0)
    reg_id = my_regs.get(row["id"])
    if reg_id:
        state = "registered"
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
        "state": state,  # open / full / closed / registered
        "my_registration_id": reg_id,
        "can_cancel": bool(reg_id) and now < row["start_time"],
    }


def my_registrations_map(ctx):
    if not ctx.user:
        return {}
    rows = ctx.conn.execute(
        "SELECT id, event_id FROM registrations WHERE user_id = ?", (ctx.user["id"],)
    ).fetchall()
    return {r["event_id"]: r["id"] for r in rows}


def load_event(ctx, event_id):
    row = ctx.conn.execute(EVENT_SQL + " WHERE e.id = ?", (event_id,)).fetchone()
    if not row:
        raise ApiError(404, "找不到活動")
    return event_view(row, my_registrations_map(ctx), now_minute())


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
    return 200, {"user": user_view(ctx.user) if ctx.user else None}


def h_events(ctx):
    my_regs, now = my_registrations_map(ctx), now_minute()
    rows = ctx.conn.execute(EVENT_SQL + " ORDER BY e.start_time, e.id").fetchall()
    return 200, {"events": [event_view(r, my_regs, now) for r in rows]}


def h_event_detail(ctx, event_id):
    return 200, {"event": load_event(ctx, int(event_id))}


def h_signup(ctx, event_id):
    user = ctx.require_login()
    if user["role"] != "user":
        raise ApiError(403, "管理員帳號不能報名活動")
    event_id = int(event_id)
    conn = ctx.conn
    conn.execute("BEGIN IMMEDIATE")  # 鎖定寫入，避免同時報名超過名額
    try:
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
        conn.execute(
            "INSERT INTO registrations (event_id, user_id, created_at) VALUES (?,?,?)",
            (event_id, user["id"], db.now_stamp()),
        )
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    return 201, {"event": load_event(ctx, event_id)}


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
    return 200, {"registrations": items}


def h_cancel(ctx, reg_id):
    user = ctx.require_login()
    row = ctx.conn.execute(
        "SELECT r.id, e.start_time FROM registrations r JOIN events e ON e.id = r.event_id "
        "WHERE r.id = ? AND r.user_id = ?",
        (int(reg_id), user["id"]),
    ).fetchone()
    if not row:
        raise ApiError(404, "找不到這筆報名紀錄")
    if now_minute() >= row["start_time"]:
        raise ApiError(400, "活動已開始，無法取消報名")
    ctx.conn.execute("DELETE FROM registrations WHERE id = ?", (row["id"],))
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
    return 200, {
        "event": event,
        "registrations": [
            {"id": r["id"], "name": r["name"], "email": r["email"], "registered_at": r["created_at"]}
            for r in rows
        ],
    }


ROUTES = [
    ("POST", r"/api/register", h_register_account),
    ("POST", r"/api/login", h_login),
    ("POST", r"/api/logout", h_logout),
    ("GET", r"/api/me", h_me),
    ("GET", r"/api/events", h_events),
    ("GET", r"/api/events/(\d+)", h_event_detail),
    ("POST", r"/api/events/(\d+)/register", h_signup),
    ("GET", r"/api/my-registrations", h_my_registrations),
    ("DELETE", r"/api/registrations/(\d+)", h_cancel),
    ("POST", r"/api/admin/events", h_admin_create_event),
    ("GET", r"/api/admin/events/(\d+)/registrations", h_admin_registrations),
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


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    db.init_db()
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
