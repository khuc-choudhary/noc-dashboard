"""Run with: python -m unittest discover tests"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["NOC_DB"] = str(Path(tempfile.mkdtemp()) / "test.db")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app as web
import config
import db
import monitor

GOOD, BAD = (True, 20, None), (False, None, "Timed out")


class NocTest(unittest.TestCase):
    def setUp(self):
        config.FAILS_BEFORE_ALERT = 3
        db.setup()
        with db.connect() as con:
            for table in ("services", "checks", "tickets", "ticket_events"):
                con.execute(f"DELETE FROM {table}")
            con.execute("INSERT INTO services (id,name,kind,target) VALUES (1,'Site','http','https://x.com')")
        self.client = web.app.test_client()

    def round(self, result, internet=True):
        with patch("monitor.run_check", return_value=result), \
             patch("monitor.internet_works", return_value=internet), \
             patch("alerts.send", return_value=["Telegram alert sent"]) as send:
            monitor.run_round()
        return send.call_count

    def tickets(self):
        with db.connect() as con:
            return con.execute("SELECT * FROM tickets").fetchall()

    def test_ticket_opens_on_third_failure_only_once(self):
        self.assertEqual([self.round(BAD) for _ in range(5)], [0, 0, 1, 0, 0])
        self.assertEqual(len(self.tickets()), 1)

    def test_recovery_closes_ticket_and_alerts(self):
        for _ in range(3):
            self.round(BAD)
        self.assertEqual(self.round(GOOD), 1)
        self.assertEqual(self.tickets()[0]["status"], "RESOLVED")

    def test_short_blip_opens_nothing(self):
        for r in (BAD, BAD, GOOD, BAD, BAD):
            self.round(r)
        self.assertEqual(self.tickets(), [])

    def test_laptop_offline_is_not_an_outage(self):
        for _ in range(4):
            self.round(BAD, internet=False)
        self.assertEqual(self.tickets(), [])
        self.assertTrue(monitor.state["offline"])

    def test_windows_ping_output(self):
        self.assertEqual(monitor.read_ping("Reply from 8.8.8.8: bytes=32 time=14ms TTL=118"), (True, 14, None))
        self.assertEqual(monitor.read_ping("Reply from 127.0.0.1: bytes=32 time<1ms TTL=128"), (True, 1, None))
        self.assertFalse(monitor.read_ping("Reply from 192.168.1.5: Destination host unreachable.")[0])

    def test_pages_and_uptime(self):
        for r in (GOOD, GOOD, GOOD, BAD, BAD, BAD):
            self.round(r)
        for path in ("/", "/live", "/tickets", f"/tickets/{self.tickets()[0]['id']}", "/report",
                     "/services", "/report.csv", "/api/response-times/1"):
            self.assertEqual(self.client.get(path).status_code, 200, path)
        self.assertEqual(web.report_rows(1)[0]["uptime"], 50)
        self.assertEqual(self.client.get("/tickets/9999").status_code, 404)

    def test_bad_forms_are_refused(self):
        good = {"name": "A", "kind": "ping", "target": "8.8.8.8", "priority": "P2"}
        for change in ({"name": ""}, {"target": "-n 9"}, {"target": "a;dir"},
                       {"kind": "port", "port": "99999"}, {"kind": "http", "target": "ftp://x"},
                       {"kind": "http", "target": "http://[bad"}):
            self.assertEqual(self.client.post("/services", data={**good, **change}).status_code, 400, change)
        self.assertEqual(self.client.post("/services", data=good).status_code, 302)
        self.assertEqual(self.client.post("/services", data=good, headers={"Origin": "http://evil.com"}).status_code, 403)


if __name__ == "__main__":
    unittest.main()
