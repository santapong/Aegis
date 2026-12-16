"""Run against usr/lib/aegis-desktop from the actual package. Only synthetic records."""
import csv
from datetime import date
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(sys.argv.pop(1)).resolve(strict=True)
sys.path[:0] = [str(ROOT / part) for part in ("vendor", "backend", "")]
os.umask(0o077)
from service import Desktop

KEY = "Fictional backup's test phrase ภาษาไทย"
TODAY = date.today().isoformat()
LEDGER = "/api/transactions/"
SUMMARY = LEDGER + "summary"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Check(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = tempfile.TemporaryDirectory(prefix="aegis-check-")
        # Check that caller-provided deployment settings have no effect.
        os.environ.update(DATABASE_URL="sqlite:///" + cls.base.name + "/never.db",
                          OPENAI_API_KEY="fixture", FINANCE_LEDGER_ENABLED="true")
        cls.app = Desktop(ROOT, Path(cls.base.name) / "profile")
        cls.vault = cls.app.vault
        cls.owner = cls.vault.create(KEY)
        cls.sample = Path(cls.base.name) / "clean.aegis"
        cls.vault.backup(cls.sample)
        cls.vault.lock()

    @classmethod
    def tearDownClass(cls):
        cls.app.close()
        cls.base.cleanup()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=self.base.name)
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name)
        self.vault.restore(self.sample, KEY, confirm=True)
        self.vault.unlock(KEY)
        self.addCleanup(self.vault.lock)

    def call(self, path, data=None, status=200, *, method=None, **kwargs):
        reply = self.app.handle(method or ("POST" if data is not None else "GET"), path,
                                json.dumps(data).encode() if data is not None else b"",
                                "application/json", **kwargs)
        self.assertEqual(reply.status, status, (path, reply.status, reply.body[:150]))
        return json.loads(reply.body) if reply.body else None

    def add(self, kind="expense", amount=125.25, **options):
        return self.call(LEDGER, dict(date=TODAY, type=kind, amount=amount, category="food",
                                      description="Thai text อาหารกลางวัน", **options), 201)

    def test_private_encrypted_storage_and_lock(self):
        from app.config import get_settings
        from vault import Vault, VaultError
        self.assertFalse(get_settings().openai_api_key)
        self.assertFalse(get_settings().finance_ledger_enabled)
        self.assertFalse((Path(self.base.name) / "never.db").exists())
        self.assertEqual(self.vault.root.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.vault.path.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(VaultError):
            Vault(self.vault.root, ROOT / "backend/alembic")
        self.add()
        raw = self.vault.path.read_bytes()
        self.assertNotIn("อาหารกลางวัน".encode(), raw)
        self.assertNotIn(KEY.encode(), raw)
        self.assertFalse(raw.startswith(b"SQLite format"))
        db = sqlite3.connect(self.vault.path.as_uri() + "?mode=ro", uri=True, timeout=1)
        try:
            with self.assertRaises(sqlite3.DatabaseError):
                db.execute("SELECT count(*) FROM sqlite_master").fetchone()
        finally:
            db.close()
        self.vault.lock()
        before = digest(self.vault.path)
        self.call(LEDGER, status=401)
        self.call("/desktop/unlock", {"password": "wrong phrase"}, 400)
        self.call("/desktop/create", {"password": KEY}, 400)
        self.call("/desktop/backup", {}, 401, chosen=self.work / "no.aegis")
        self.assertEqual(before, digest(self.vault.path))
        self.assertEqual(self.vault.unlock(KEY), self.owner)
        self.assertEqual(self.call(SUMMARY)["net"], -125.25)

    def test_schema_constraints_and_feature_boundary(self):
        from app.database import Base
        db = self.vault.conn
        self.assertEqual(db.execute("PRAGMA foreign_keys").fetchone(), (1,))
        for table in Base.metadata.tables.values():
            refs = {(r[3], r[2], r[4]) for r in db.execute(f"PRAGMA foreign_key_list({table.name})")}
            for fk in table.foreign_keys:
                self.assertIn((fk.parent.name, fk.column.table.name, fk.column.name), refs)
        for path in ["/api/auth/login", "/api/ai/chat", "/api/payments", "/api/market/status",
                     "/api/integrations", "/api/secrets", "/api/docs", "/openapi.json"]:
            self.call(path, status=404)
        for path in ["https://example.invalid", "file:///etc/passwd", "//host.invalid"]:
            self.call(path, status=403)
        prefs = self.call("/api/preferences")
        self.assertEqual(prefs["currency"], "THB")
        self.assertTrue({"user_id", "id", "created_at", "updated_at"}.isdisjoint(prefs))
        self.call("/api/preferences", {"currency": "USD"}, 405, method="PUT")

    def test_closed_vault_rejects_in_process_requests_and_wrong_owner(self):
        import app.auth
        self.assertFalse(hasattr(app.auth, "create_access_token"))
        self.assertFalse((ROOT / "vendor/jose").exists())
        self.assertFalse((ROOT / "vendor/google/auth").exists())
        self.assertFalse((ROOT / "vendor/ecdsa").exists())
        self.app.vault.user = {**self.owner, "id": "invalid-owner"}
        self.call(LEDGER, status=401)
        self.vault.lock()
        direct = self.app.loop.run(self.app.client.get(LEDGER))
        self.assertEqual(direct.status_code, 401)

    def test_backups_restore_identity_and_keep_newer_data(self):
        self.add("income", 1000)
        entry = self.add()
        earlier = self.call(LEDGER)
        path = self.work / "archive.aegis"
        self.vault.backup(path)
        self.assertEqual(digest(self.vault.path), digest(path))
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.call(LEDGER + entry["id"], {"amount": 7}, method="PUT")
        newer = self.call(LEDGER)
        self.vault.lock()
        saved = self.vault.restore(path, KEY, confirm=True)
        self.assertEqual(self.vault.unlock(KEY), self.owner)
        self.assertEqual(self.call(LEDGER), earlier)
        self.vault.lock()
        self.vault.restore(self.vault.root / saved, KEY, confirm=True)
        self.vault.unlock(KEY)
        self.assertEqual(self.call(LEDGER), newer)
        from vault import Vault
        fresh = Vault(self.work / "fresh", ROOT / "backend/alembic")
        try:
            fresh.restore(path, KEY)
            self.assertEqual(fresh.unlock(KEY), self.owner)
            self.assertEqual(fresh.conn.execute("SELECT amount FROM transactions WHERE id=?",
                                                (entry["id"],)).fetchone(), (125.25,))
        finally:
            fresh.close()

    def test_reject_bad_restore_without_overwriting(self):
        from vault import _connect, VaultError
        self.add()
        self.vault.lock()
        prior = digest(self.vault.path)
        corrupt = self.work / "corrupt.aegis"
        raw = bytearray(self.sample.read_bytes())
        raw[4500] ^= 1
        corrupt.write_bytes(raw)
        future = self.work / "future.aegis"
        shutil.copyfile(self.sample, future)
        db = _connect(future, KEY)
        try:
            db.execute("UPDATE alembic_version SET version_num='future'")
            db.commit()
        finally:
            db.close()
        for source, key, confirm in [(self.sample, "wrong", True), (self.sample, KEY, False),
                                     (corrupt, KEY, True), (future, KEY, True),
                                     (self.vault.path, KEY, True)]:
            with self.assertRaises(VaultError):
                self.vault.restore(source, key, confirm)
            self.assertEqual(digest(self.vault.path), prior)
        with patch("vault.os.replace", side_effect=OSError("synthetic failure")):
            self.call("/desktop/restore", {"password": KEY, "confirm": True}, 507, chosen=self.sample)
        self.assertEqual(digest(self.vault.path), prior)
        self.vault.unlock(KEY)
        self.assertEqual(self.call(SUMMARY)["count"], 1)

    def test_failed_copy_and_refusal_to_clobber(self):
        target = self.work / "existing.aegis"
        target.write_bytes(b"retain")
        self.call("/desktop/backup", {}, 409, chosen=target)
        self.assertEqual(target.read_bytes(), b"retain")
        before = digest(self.vault.path)
        other = self.work / "new.aegis"
        with patch("vault._copy_verified", side_effect=OSError("synthetic full disk")):
            self.call("/desktop/backup", {}, 507, chosen=other)
        self.assertFalse(other.exists())
        self.assertFalse(self.vault.conn.in_transaction)
        self.assertEqual(digest(self.vault.path), before)
        self.assertFalse(list(self.work.glob(".aegis-*")))
        self.vault.backup(other)

    def test_offline_domain_workflows(self):
        self.call(LEDGER, dict(date=TODAY, type="income", amount=-3, category="food"), 422)
        self.add("income", 1000)
        self.add()
        self.assertEqual(self.call(SUMMARY + "?"), dict(net=874.75, total_income=1000, total_expenses=125.25,
                                                         count=2, by_category={"food": 125.25}))
        self.call("/api/budgets/", dict(name="Meals", amount=500, category="food",
                  period_start=TODAY, period_end=TODAY), 201)
        self.call("/api/budgets/", dict(name="Overlap", amount=300, category="food",
                  period_start=TODAY, period_end=TODAY), 201)
        match = self.call("/api/budgets/comparison")
        self.assertEqual(match["total_spent"], 125.25)
        self.assertEqual(sorted(r["remaining"] for r in match["comparisons"]), [174.75, 374.75])
        goal = self.call("/api/savings-goals/", dict(name="Fund", target_amount=500), 201)
        self.assertEqual(self.call("/api/savings-goals/" + goal["id"] + "/contribute",
                                   {"amount": 123.45})["current_amount"], 123.45)
        debt = self.call("/api/debts/", dict(name="Balance", balance=600, original_balance=800), 201)
        self.assertEqual(self.call("/api/debts/" + debt["id"] + "/payment", {"amount": 100})["balance"], 500)
        plan = self.call("/api/plans/", dict(title="Plan", amount=345.67, category="expense", currency="THB",
                                            start_date=TODAY, end_date=TODAY), 201)
        self.assertEqual(self.call("/api/gantt/tasks")[0]["id"], plan["id"])
        self.call("/api/investments/", dict(name="Manual", tradingview_symbol="SET:TEST",
                                           units=3, cost_basis=300, current_price=110, currency="THB"), 201)
        self.assertEqual(self.call("/api/investments/summary")["total_current_value"], 330)
        workspace = dict(name="Private", kind="personal", currency="THB", request_key="example-workspace")
        a = self.call("/api/cash/workspaces", workspace, 201)
        self.assertEqual(self.call("/api/cash/workspaces", workspace, 201)["id"], a["id"])
        self.assertEqual(len(self.call("/api/cash/workspaces")), 1)
        self.assertEqual(self.call("/api/views/overview/render")["currency"], "THB")
        self.assertEqual(self.call(SUMMARY)["net"], 874.75)

    def test_statement_import_all_or_nothing(self):
        def preview(content, status):
            data = (b'--form\r\nContent-Disposition: form-data; name="file"; filename="book.csv"\r\n'
                    b'Content-Type: text/csv\r\n\r\n' + content + b'\r\n--form--\r\n')
            reply = self.app.handle("POST", LEDGER + "import/preview", data, "multipart/form-data; boundary=form")
            self.assertEqual(reply.status, status, reply.body[:100])
            return json.loads(reply.body)

        valid = b"date,amount,type,category,currency\n2026-01-10,45.25,expense,bus,THB\n"
        for wrong in [b"2026-02-31,4,income,cash,THB", b"2026-02-01,nan,income,cash,THB",
                      b"2026-02-01,4.0001,income,cash,THB", b"2026-02-01,4,something,cash,THB",
                      b"2026-02-01,4,income,cash,USD"]:
            self.assertIn("row 3", preview(valid + wrong, 422)["detail"])
        preview(valid + b"\xff", 422)
        rows = preview(valid, 200)["rows"]
        self.call(LEDGER + "import/confirm", {"rows": [*rows, {**rows[0], "date": "bad"}]}, 422)
        self.assertEqual(self.call(SUMMARY)["count"], 0)
        result = self.call(LEDGER + "import/confirm", {"rows": rows})
        self.assertEqual(result["imported"], 1)
        exported = self.app.handle("GET", "/api/reports/export")
        self.assertEqual(exported.status, 200)
        self.assertEqual(list(csv.DictReader(io.StringIO(exported.body.decode())))[0]["Amount"], "45.25")
        self.assertEqual(preview(exported.body, 200)["rows"], rows)
        pdf = self.app.handle("GET", "/api/reports/export.pdf?start_date=2026-01-01&end_date=2026-01-31")
        text = subprocess.check_output(["pdftotext", "-", "-"], input=pdf.body).decode()
        self.assertIn("THB 45.25", text)
        self.assertNotIn("$", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
