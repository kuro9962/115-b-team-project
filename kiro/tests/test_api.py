"""API 整合測試：以暫存資料庫啟動真正的伺服器後，用 HTTP 驗證核心流程。
執行：py -m unittest discover -s tests -v
"""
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
        ev = self.events(self.client())
        self.assertGreaterEqual(len(ev), 4)  # 其他測試可能已新增活動
        self.assertEqual(ev["資工系迎新茶會"]["state"], "open")
        self.assertEqual(ev["AI 工作坊：用 Python 做出第一個模型"]["state"], "full")
        self.assertEqual(ev["AI 工作坊：用 Python 做出第一個模型"]["remaining"], 0)
        self.assertEqual(ev["校園路跑嘉年華"]["state"], "closed")
        self.assertEqual(self.events(self.client("student@test.com"))["職涯講座：履歷與面試攻略"]["state"], "registered")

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
        target = self.events(c)["資工系迎新茶會"]
        before = target["remaining"]
        self.assertEqual(c.call("POST", f"/api/events/{target['id']}/register")[0], 201)
        self.assertEqual(c.call("POST", f"/api/events/{target['id']}/register")[0], 409)  # 重複報名
        mine = c.call("GET", "/api/my-registrations")[1]["registrations"]
        self.assertEqual([m["title"] for m in mine], ["資工系迎新茶會"])
        self.assertEqual(self.events(c)["資工系迎新茶會"]["remaining"], before - 1)
        self.assertEqual(c.call("DELETE", f"/api/registrations/{mine[0]['registration_id']}")[0], 200)
        self.assertEqual(self.events(c)["資工系迎新茶會"]["remaining"], before)  # 取消後名額 +1

    def test_full_and_closed_events_reject(self):
        c = self.client("student@test.com")
        ev = self.events(c)
        self.assertEqual(c.call("POST", f"/api/events/{ev['AI 工作坊：用 Python 做出第一個模型']['id']}/register")[0], 409)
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

    def test_static_files_and_path_traversal(self):
        c = self.client()
        self.assertEqual(c.call("GET", "/")[0], 200)
        self.assertEqual(c.call("GET", "/app.js")[0], 200)
        for path in ("/../server.py", "/..%2fserver.py", "/%2e%2e/db.py", "/nope.txt"):
            self.assertEqual(c.call("GET", path)[0], 404, path)


if __name__ == "__main__":
    unittest.main()
