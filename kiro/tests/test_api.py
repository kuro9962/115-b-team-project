"""API 整合測試：以暫存資料庫啟動真正的伺服器後，用 HTTP 驗證核心流程。
執行：py -m unittest discover -s tests -v
"""
import base64
import http.client
import json
import os
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
_tmp = tempfile.TemporaryDirectory()
os.environ["EVENT_DB_PATH"] = os.path.join(_tmp.name, "test.db")

import db  # noqa: E402
import server  # noqa: E402


PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
WEBP = b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"\x00" * 32


class Client:
    def __init__(self, port):
        self.port = port
        self.sid = None

    def call(self, method, path, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = {}
        payload = None
        if body is not None:
            payload = json.dumps(body)
            headers["Content-Type"] = "application/json"
        if self.sid:
            headers["Cookie"] = f"sid={self.sid}"
        conn.request(method, path, payload, headers)
        res = conn.getresponse()
        raw = res.read()
        cookie = res.getheader("Set-Cookie")
        if cookie and cookie.startswith("sid="):
            self.sid = cookie.split(";")[0][4:] or None
        conn.close()
        try:
            data = json.loads(raw)
        except ValueError:
            data = raw
        return res.status, data

    def call_raw(self, method, path, data=None, ctype="image/png"):
        """送出非 JSON 內容（上傳圖片）或取得原始回應；回傳 (狀態碼, Content-Type, 內容)。"""
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        headers = {"Content-Type": ctype}
        if self.sid:
            headers["Cookie"] = f"sid={self.sid}"
        conn.request(method, path, data, headers)
        res = conn.getresponse()
        body = res.read()
        ctype_out = res.getheader("Content-Type")
        conn.close()
        return res.status, ctype_out, body

    def login(self, email, password="1234"):
        status, _ = self.call("POST", "/api/login", {"email": email, "password": password})
        assert status == 200, status


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        server.Handler.log_message = lambda *args, **kwargs: None
        db.init_db()
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def client(self, email=None):
        c = Client(self.port)
        if email:
            c.login(email)
        return c

    def events(self, c):
        return {e["title"]: e for e in c.call("GET", "/api/events")[1]["events"]}

    def test_seed_data_and_states(self):
        AI = "AI 工作坊：用 Python 做出第一個模型"
        ev = self.events(self.client())
        self.assertGreaterEqual(len(ev), 4)  # 其他測試可能已新增活動
        tea, ai, run, expo = ev["資工系迎新茶會"], ev[AI], ev["校園路跑嘉年華"], ev["社團博覽會"]
        # 迎新茶會：50/50 額滿、候補 15 人
        self.assertEqual((tea["state"], tea["registered_count"], tea["capacity"], tea["waitlist_count"]), ("full", 50, 50, 15))
        # AI 工作坊：名額上限 30、約 20 人報名，可報名
        self.assertEqual((ai["state"], ai["registered_count"], ai["capacity"], ai["remaining"]), ("open", 20, 30, 10))
        # 校園路跑嘉年華：45 人報名，已截止
        self.assertEqual((run["state"], run["registered_count"]), ("closed", 45))
        # 社團博覽會：40 人報名
        self.assertEqual((expo["state"], expo["registered_count"]), ("open", 40))
        student = self.events(self.client("student@test.com"))
        self.assertEqual(student["社團博覽會"]["state"], "registered")
        self.assertEqual((student["資工系迎新茶會"]["state"], student["資工系迎新茶會"]["waitlist_position"]), ("waitlisted", 1))

    def test_login(self):
        c = self.client()
        self.assertEqual(c.call("POST", "/api/login", {"email": "admin@test.com", "password": "bad"})[0], 401)
        c.login("admin@test.com")
        self.assertEqual(c.call("GET", "/api/me")[1]["user"]["role"], "admin")
        c.call("POST", "/api/logout")
        self.assertIsNone(c.call("GET", "/api/me")[1]["user"])

    def test_signup_duplicate_cancel_flow(self):
        c = self.client()
        c.call("POST", "/api/register", {"name": "新同學", "email": "New@Test.com", "password": "abcd"})
        self.assertEqual(c.call("POST", "/api/register", {"name": "x", "email": "new@test.com", "password": "abcd"})[0], 409)
        target = self.events(c)["AI 工作坊：用 Python 做出第一個模型"]
        before = target["remaining"]
        self.assertEqual(c.call("POST", f"/api/events/{target['id']}/register")[0], 201)
        self.assertEqual(c.call("POST", f"/api/events/{target['id']}/register")[0], 409)  # 重複報名
        mine = c.call("GET", "/api/my-registrations")[1]["registrations"]
        self.assertEqual([m["title"] for m in mine], ["AI 工作坊：用 Python 做出第一個模型"])
        self.assertEqual(self.events(c)["AI 工作坊：用 Python 做出第一個模型"]["remaining"], before - 1)
        self.assertEqual(c.call("DELETE", f"/api/registrations/{mine[0]['registration_id']}")[0], 200)
        self.assertEqual(self.events(c)["AI 工作坊：用 Python 做出第一個模型"]["remaining"], before)  # 取消後名額 +1

    def test_full_and_closed_events_reject(self):
        c = self.client("student@test.com")
        ev = self.events(c)
        self.assertEqual(c.call("POST", f"/api/events/{ev['資工系迎新茶會']['id']}/register")[0], 409)
        status, data = c.call("POST", f"/api/events/{ev['校園路跑嘉年華']['id']}/register")
        self.assertEqual(status, 400)
        self.assertIn("截止", data["error"])

    def test_cannot_cancel_others_registration(self):
        student = self.client("student@test.com")
        reg_id = student.call("GET", "/api/my-registrations")[1]["registrations"][0]["registration_id"]
        other = self.client("ming@test.com")
        self.assertEqual(other.call("DELETE", f"/api/registrations/{reg_id}")[0], 404)

    def test_permissions(self):
        anon = self.client()
        self.assertEqual(anon.call("POST", "/api/events/1/register")[0], 401)
        self.assertEqual(anon.call("GET", "/api/my-registrations")[0], 401)
        student = self.client("student@test.com")
        self.assertEqual(student.call("POST", "/api/admin/events", {})[0], 403)
        self.assertEqual(student.call("GET", "/api/admin/events/1/registrations")[0], 403)
        admin = self.client("admin@test.com")
        self.assertEqual(admin.call("POST", "/api/events/1/register")[0], 403)

    def test_admin_create_event_and_list_registrants(self):
        admin = self.client("admin@test.com")
        now = datetime.now()
        payload = {
            "title": "<b>測試活動</b>", "location": "A 教室", "description": "簡介", "capacity": "2",
            "start_time": (now + timedelta(days=3)).strftime(db.TIME_FMT),
            "deadline": (now + timedelta(days=2)).strftime(db.TIME_FMT),
        }
        status, data = admin.call("POST", "/api/admin/events", payload)
        self.assertEqual(status, 201)
        self.assertEqual(data["event"]["remaining"], 2)
        eid = data["event"]["id"]
        self.assertEqual(self.client("hua@test.com").call("POST", f"/api/events/{eid}/register")[0], 201)
        status, data = admin.call("GET", f"/api/admin/events/{eid}/registrations")
        self.assertEqual(status, 200)
        self.assertEqual([r["name"] for r in data["registrations"]], ["陳小華"])
        self.assertTrue(data["registrations"][0]["registered_at"])

    def test_admin_create_validation(self):
        admin = self.client("admin@test.com")
        base = {"title": "T", "location": "L", "description": "", "capacity": 5,
                "start_time": "2030-01-02T10:00", "deadline": "2030-01-01T10:00"}
        self.assertEqual(admin.call("POST", "/api/admin/events", base)[0], 201)
        for bad in ({"deadline": "2030-01-03T10:00"}, {"capacity": 0}, {"capacity": True},
                    {"title": "  "}, {"start_time": "not-a-time"}):
            self.assertEqual(admin.call("POST", "/api/admin/events", {**base, **bad})[0], 400, bad)

    # ---------- 候補、通知、儀表板 ----------

    def make_event(self, capacity, start_hours=72, deadline_hours=48, title="測試活動"):
        admin = self.client("admin@test.com")
        now = datetime.now()
        status, data = admin.call("POST", "/api/admin/events", {
            "title": title, "location": "X", "description": "", "capacity": capacity,
            "start_time": (now + timedelta(hours=start_hours)).strftime(db.TIME_FMT),
            "deadline": (now + timedelta(hours=deadline_hours)).strftime(db.TIME_FMT),
        })
        self.assertEqual(status, 201)
        return data["event"]["id"]

    def test_waitlist_join_rules(self):
        c = self.client("student@test.com")
        open_id = self.make_event(5)
        self.assertEqual(c.call("POST", f"/api/events/{open_id}/waitlist")[0], 409)  # 還有名額
        full_id = self.make_event(1)
        self.client("ming@test.com").call("POST", f"/api/events/{full_id}/register")
        status, data = c.call("POST", f"/api/events/{full_id}/waitlist")
        self.assertEqual(status, 201)
        self.assertEqual(data["event"]["state"], "waitlisted")
        self.assertEqual(data["event"]["waitlist_position"], 1)
        self.assertEqual(c.call("POST", f"/api/events/{full_id}/waitlist")[0], 409)  # 重複候補
        self.assertEqual(c.call("POST", f"/api/events/{full_id}/register")[0], 409)  # 額滿仍不能直接報名
        self.assertEqual(self.client("admin@test.com").call("POST", f"/api/events/{full_id}/waitlist")[0], 403)
        # 已截止的活動不能候補
        seed = self.events(c)["校園路跑嘉年華"]
        self.assertEqual(c.call("POST", f"/api/events/{seed['id']}/waitlist")[0], 400)

    def test_waitlist_auto_promotion_in_order_with_notification(self):
        eid = self.make_event(1, title="遞補測試")
        hua, mei, tung = (self.client(e) for e in ("hua@test.com", "mei@test.com", "tung@test.com"))
        hua.call("POST", f"/api/events/{eid}/register")
        mei.call("POST", f"/api/events/{eid}/waitlist")
        tung.call("POST", f"/api/events/{eid}/waitlist")
        self.assertEqual(self.events(tung)["遞補測試"]["waitlist_position"], 2)

        regs = hua.call("GET", "/api/my-registrations")[1]["registrations"]
        reg_id = next(r["registration_id"] for r in regs if r["event_id"] == eid)
        status, data = hua.call("DELETE", f"/api/registrations/{reg_id}")
        self.assertEqual((status, data["promoted"]), (200, 1))
        ev = self.events(mei)["遞補測試"]
        self.assertEqual((ev["state"], ev["remaining"]), ("registered", 0))     # 第一順位遞補，名額維持額滿
        ev = self.events(tung)["遞補測試"]
        self.assertEqual((ev["state"], ev["waitlist_position"]), ("waitlisted", 1))  # 第二順位前移
        notes = mei.call("GET", "/api/notifications")[1]["notifications"]
        self.assertTrue(any(n["type"] == "promoted" and n["event_id"] == eid for n in notes))
        self.assertFalse(any(n["event_id"] == eid for n in tung.call("GET", "/api/notifications")[1]["notifications"]))

    def test_leave_waitlist(self):
        eid = self.make_event(1)
        self.client("ming@test.com").call("POST", f"/api/events/{eid}/register")
        c = self.client("hua@test.com")
        wid = c.call("POST", f"/api/events/{eid}/waitlist")[1]["event"]["my_waitlist_id"]
        self.assertEqual(self.client("mei@test.com").call("DELETE", f"/api/waitlist/{wid}")[0], 404)  # 不能取消別人的
        self.assertEqual(c.call("DELETE", f"/api/waitlist/{wid}")[0], 200)
        my = c.call("GET", "/api/my-registrations")[1]
        self.assertFalse(any(w["event_id"] == eid for w in my["waitlist"]))

    def test_reminders_sent_once_and_notifications_read(self):
        eid = self.make_event(5, start_hours=5, deadline_hours=1, title="明日提醒測試")
        c = self.client("ming@test.com")
        c.call("POST", f"/api/events/{eid}/register")
        far = self.make_event(5, title="三天後的活動")
        c.call("POST", f"/api/events/{far}/register")
        admin = self.client("admin@test.com")
        self.assertGreaterEqual(admin.call("POST", "/api/admin/send-reminders")[1]["sent"], 1)
        self.assertEqual(admin.call("POST", "/api/admin/send-reminders")[1]["sent"], 0)  # 不重複發送
        notes = c.call("GET", "/api/notifications")[1]
        reminders = [n for n in notes["notifications"] if n["type"] == "reminder"]
        self.assertEqual([n["event_id"] for n in reminders], [eid])  # 只有 24 小時內的活動
        self.assertEqual(c.call("GET", "/api/me")[1]["unread"], notes["unread"])
        self.assertGreaterEqual(notes["unread"], 1)
        c.call("POST", "/api/notifications/read")
        self.assertEqual(c.call("GET", "/api/me")[1]["unread"], 0)
        self.assertEqual(self.client("student@test.com").call("POST", "/api/admin/send-reminders")[0], 403)

    def test_seed_reminder_for_student(self):
        self.client("admin@test.com").call("POST", "/api/admin/send-reminders")
        notes = self.client("student@test.com").call("GET", "/api/notifications")[1]["notifications"]
        self.assertTrue(any(n["type"] == "reminder" and "社團博覽會" in n["message"] for n in notes))

    def test_dashboard(self):
        self.assertEqual(self.client("student@test.com").call("GET", "/api/admin/dashboard")[0], 403)
        self.assertEqual(self.client().call("GET", "/api/admin/dashboard")[0], 401)
        status, d = self.client("admin@test.com").call("GET", "/api/admin/dashboard")
        self.assertEqual(status, 200)
        t = d["totals"]
        self.assertEqual(t["events"], len(d["events"]))
        self.assertEqual(t["registrations"], sum(e["registered_count"] for e in d["events"]))
        self.assertGreaterEqual(t["students"], 5)  # 5 位 Seed 學生，其他測試可能再註冊新帳號
        self.assertEqual(sum(d["status"].values()), t["events"])
        self.assertTrue(all(0 <= e["fill_rate"] <= 100 for e in d["events"]))
        self.assertLessEqual(len(d["recent"]), 10)
        pop = d["popular"]
        items = pop["items"]
        self.assertEqual(pop["total"], sum(i["heat"] for i in items))
        self.assertAlmostEqual(sum(i["share"] for i in items), 1.0, places=6)
        self.assertEqual([i["title"] for i in items[:4]],
                         ["資工系迎新茶會", "校園路跑嘉年華", "社團博覽會", "AI 工作坊：用 Python 做出第一個模型"])
        self.assertEqual(items[0]["heat"], 65)  # 已報名 50 + 候補 15
        self.assertEqual(items, sorted(items, key=lambda i: -i["heat"]))

    def test_admin_event_registrations_include_waitlist(self):
        tea = self.events(self.client())["資工系迎新茶會"]
        data = self.client("admin@test.com").call("GET", f"/api/admin/events/{tea['id']}/registrations")[1]
        self.assertEqual(len(data["registrations"]), 50)
        self.assertEqual(len(data["waitlist"]), 15)
        self.assertEqual((data["waitlist"][0]["name"], data["waitlist"][0]["position"]), ("測試學生", 1))
        self.assertEqual([w["position"] for w in data["waitlist"]], list(range(1, 16)))

    # ---------- 海報上傳 ----------

    def test_poster_upload_replace_delete(self):
        eid = self.make_event(5, title="海報測試")
        admin, student, anon = self.client("admin@test.com"), self.client("student@test.com"), self.client()
        self.assertEqual(anon.call_raw("PUT", f"/api/admin/events/{eid}/poster", PNG)[0], 401)
        self.assertEqual(student.call_raw("PUT", f"/api/admin/events/{eid}/poster", PNG)[0], 403)
        self.assertEqual(student.call("DELETE", f"/api/admin/events/{eid}/poster")[0], 403)

        status, _, body = admin.call_raw("PUT", f"/api/admin/events/{eid}/poster", PNG)
        self.assertEqual(status, 200)
        url = json.loads(body)["event"]["poster_url"]
        self.assertRegex(url, rf"^/uploads/poster-{eid}-[0-9a-f]{{16}}\.png$")
        status, ctype, served = anon.call_raw("GET", url)  # 任何人都能看海報
        self.assertEqual((status, ctype, served), (200, "image/png", PNG))
        self.assertEqual(self.events(anon)["海報測試"]["poster_url"], url)
        old_file = os.path.join(server.UPLOAD_DIR, url.rsplit("/", 1)[1])
        self.assertTrue(os.path.isfile(old_file))

        # 更換成 JPEG：新網址，舊檔被刪除
        status, _, body = admin.call_raw("PUT", f"/api/admin/events/{eid}/poster", JPEG, "image/jpeg")
        new_url = json.loads(body)["event"]["poster_url"]
        self.assertTrue(new_url.endswith(".jpg") and new_url != url)
        self.assertFalse(os.path.exists(old_file))
        self.assertEqual(anon.call_raw("GET", url)[0], 404)
        self.assertEqual(anon.call_raw("GET", new_url)[:2], (200, "image/jpeg"))
        self.assertEqual(admin.call_raw("PUT", f"/api/admin/events/{eid}/poster", WEBP, "image/webp")[0], 200)

        status, data = admin.call("DELETE", f"/api/admin/events/{eid}/poster")
        self.assertEqual(status, 200)
        self.assertIsNone(data["event"]["poster_url"])
        self.assertEqual(os.listdir(server.UPLOAD_DIR).count(new_url.rsplit("/", 1)[1]), 0)
        self.assertFalse([f for f in os.listdir(server.UPLOAD_DIR) if f.startswith(f"poster-{eid}-")])

    def test_poster_upload_validation(self):
        eid = self.make_event(5)
        admin = self.client("admin@test.com")
        put = lambda data, ctype="image/png": admin.call_raw("PUT", f"/api/admin/events/{eid}/poster", data, ctype)
        self.assertEqual(put(b"<script>alert(1)</script>", "image/png")[0], 400)  # 副檔名與 Content-Type 都不可信，只看檔案內容
        self.assertEqual(put(b"GIF89a" + b"\x00" * 20, "image/gif")[0], 400)
        self.assertEqual(put(b"<svg xmlns='http://www.w3.org/2000/svg'></svg>", "image/svg+xml")[0], 400)  # 不收 SVG
        self.assertEqual(put(b"")[0], 400)
        status, _, body = put(PNG + b"\x00" * (5 * 1024 * 1024))
        self.assertEqual(status, 413)
        self.assertEqual(admin.call_raw("PUT", "/api/admin/events/999999/poster", PNG)[0], 404)
        self.assertEqual(admin.call("DELETE", "/api/admin/events/999999/poster")[0], 404)
        # 上傳失敗後活動不應有海報
        self.assertIsNone(admin.call("GET", f"/api/events/{eid}")[1]["event"]["poster_url"])

    def test_seed_events_have_posters_and_uploads_are_safe(self):
        c = self.client()
        for title in ("資工系迎新茶會", "AI 工作坊：用 Python 做出第一個模型", "校園路跑嘉年華", "社團博覽會"):
            url = self.events(c)[title]["poster_url"]
            self.assertTrue(url.startswith("/posters/"), title)
            status, ctype, _ = c.call_raw("GET", url)
            self.assertEqual((status, ctype), (200, "image/svg+xml"))
        for path in ("/uploads/../server.py", "/uploads/..%2fdb.py", "/uploads/poster-1-0000000000000000.png",
                     "/uploads/app.db", "/uploads/"):
            self.assertEqual(c.call_raw("GET", path)[0], 404, path)

    def test_static_files_and_path_traversal(self):
        c = self.client()
        self.assertEqual(c.call("GET", "/")[0], 200)
        self.assertEqual(c.call("GET", "/app.js")[0], 200)
        for path in ("/../server.py", "/..%2fserver.py", "/%2e%2e/db.py", "/nope.txt"):
            self.assertEqual(c.call("GET", path)[0], 404, path)


if __name__ == "__main__":
    unittest.main()
