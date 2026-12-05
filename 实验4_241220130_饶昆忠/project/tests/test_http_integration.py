"""Run the trading workflow over loopback HTTP with a real SQLite database."""

import json
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path

from campus_market.http_api import make_handler
from campus_market.service import MarketService


class TradingIntegrationTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        service = MarketService(str(Path(directory) / "market.db"), "campus.edu.cn")
        service.bootstrap_admin("admin@campus.edu.cn", "lab4-password")
        server = self.enterContext(
            ThreadingHTTPServer(("127.0.0.1", 0), make_handler(service))
        )
        self.port = server.server_port
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.shutdown)

    def call(self, method, path, expected_status, data=None, token=None):
        headers = {"Content-Type": "application/json"}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        connection = HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            body = json.dumps(data) if data is not None else None
            connection.request(method, path, body, headers)
            response = connection.getresponse()
            result = json.load(response)
            self.assertEqual(response.status, expected_status, f"{path}: {result}")
            return result
        finally:
            connection.close()

    def login(self, name, register=False):
        email = f"{name}@campus.edu.cn"
        credentials = {"email": email, "password": "lab4-password"}
        if register:
            verification = self.call("POST", "/auth/code", 200, {"email": email})
            self.call("POST", "/auth/register", 201, {
                **credentials, "code": verification["verification_code"],
                "contact": f"{name}-contact",
            })
        return self.call("POST", "/auth/login", 200, credentials)["token"]

    def test_register_trade_and_reconcile_side_effects(self):
        seller = self.login("seller", register=True)
        buyer = self.login("buyer", register=True)
        admin = self.login("admin")
        draft = self.call("POST", "/listings", 201, {
            "request_id": "create",
            "listing": {
                "title": "实验教材", "description": "校内交付", "category": "图书",
                "price": "12.50", "images": ["https://example.org/book.jpg"],
            },
        }, seller)
        self.assertEqual(draft["status"], "draft")
        self.assertEqual(self.call("GET", "/listings", 200), [])
        listing_url = f"/listings/{draft['id']}"
        pending = self.call("POST", listing_url + "/submit", 200, {
            "request_id": "submit", "expected_version": draft["version"],
        }, seller)
        self.assertEqual(pending["status"], "pending_review")
        published = self.call("POST", listing_url + "/review", 200, {
            "request_id": "approve", "expected_version": pending["version"],
            "approved": True,
        }, admin)
        self.assertEqual(published["status"], "published")
        self.assertEqual(
            [entry["id"] for entry in self.call("GET", "/listings", 200)], [draft["id"]]
        )

        report = self.call("POST", listing_url + "/reports", 201, {
            "request_id": "report", "category": "其他", "description": "需核对商品描述",
            "evidence": [],
        }, buyer)
        self.assertEqual(report["status"], "pending")
        reservation_input = {"request_id": "reserve", "expected_version": published["version"]}
        reservation = self.call("POST", listing_url + "/reserve", 201, reservation_input, buyer)
        self.assertEqual(reservation["status"], "pending_seller")
        self.assertEqual(reservation["price_snapshot_cents"], 1250)
        self.assertEqual(
            self.call("POST", listing_url + "/reserve", 201, reservation_input, buyer),
            reservation,
        )
        url = f"/reservations/{reservation['id']}"
        self.assertEqual(self.call("GET", url + "/contact", 403, token=buyer)["error"],
                         "contact_unavailable")

        confirmed = self.call("POST", url + "/decide", 200,
                              {"request_id": "confirm", "approved": True}, seller)
        self.assertEqual(confirmed["status"], "confirmed")
        self.assertEqual(self.call("GET", url + "/contact", 200, token=buyer),
                         {"contact": "seller-contact"})
        completed = self.call("POST", url + "/complete", 200,
                              {"request_id": "complete", "confirmed_receipt": True}, buyer)
        self.assertEqual(completed["status"], "completed")
        self.assertEqual(self.call("GET", url + "/contact", 403, token=buyer)["error"],
                         "contact_unavailable")
        self.assertEqual(self.call("GET", listing_url, 200, token=seller)["status"], "completed")
        self.assertEqual(self.call("GET", f"/reports/{report['id']}", 200, token=buyer)["status"],
                         "invalid_closed")

        month = completed["ended_at"][:7]
        for token in (seller, admin):
            self.assertEqual(self.call("GET", f"/statistics?month={month}", 200, token=token),
                             {"month": month, "count": 1, "total_cents": 1250})
        inbox = self.call("GET", "/notifications", 200, token=seller)
        self.assertEqual([item["kind"] for item in inbox].count("reservation_created"), 1)
        self.assertEqual([item["kind"] for item in inbox].count("reservation_completed"), 1)
        audit = self.call("GET", "/admin/audit?operation=reservation.complete", 200, token=admin)
        self.assertEqual([(item["target_id"], item["after_state"]) for item in audit],
                         [(reservation["id"], "completed")])
