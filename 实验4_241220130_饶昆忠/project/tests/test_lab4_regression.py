"""Regression checks for monthly reporting and transaction failures."""

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from campus_market.errors import MarketError
from campus_market.service import MarketService


class RegressionTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.service = MarketService(
            str(Path(directory) / "market.db"), "campus.edu.cn"
        )

    def test_statistics_accepts_only_ascii_year_and_month(self):
        admin = {"role": "admin"}
        for month in ("2026-0²", "２０２６-０１", "2026-00", "2026-13"):
            with self.subTest(month=month):
                with self.assertRaises(MarketError) as caught:
                    self.service.monthly_statistics(admin, month)
                self.assertEqual(caught.exception.code, "invalid_month")
        self.assertEqual(
            self.service.monthly_statistics(admin, "2026-01"),
            {"month": "2026-01", "count": 0, "total_cents": 0},
        )

    def test_failed_begin_preserves_lock_error(self):
        storage = self.service.storage
        original_connect = storage.connect

        def connect_without_wait():
            connection = original_connect()
            connection.execute("PRAGMA busy_timeout = 0")
            return connection

        with storage.transaction(write=True):
            with patch.object(storage, "connect", side_effect=connect_without_wait):
                with self.assertRaises(sqlite3.OperationalError) as caught:
                    with storage.transaction(write=True):
                        self.fail("第二个写事务不应成功")
        self.assertEqual(caught.exception.sqlite_errorcode, sqlite3.SQLITE_BUSY)
        with storage.transaction(write=True) as connection:
            self.assertTrue(connection.in_transaction)

    def test_business_exception_still_rolls_back(self):
        storage = self.service.storage
        with self.assertRaisesRegex(RuntimeError, "rollback"):
            with storage.transaction(write=True) as connection:
                connection.execute("CREATE TABLE rollback_check (id INTEGER)")
                raise RuntimeError("rollback")
        with storage.transaction() as connection:
            row = connection.execute(
                "SELECT name FROM sqlite_master WHERE name = ?", ("rollback_check",)
            ).fetchone()
        self.assertIsNone(row)
