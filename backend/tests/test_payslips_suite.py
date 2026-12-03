"""Automated unit test suite for Payslip Module (Upload, Mapping, Duplicate Prevention, Preview, Download)."""

import io
import unittest
from fastapi.testclient import TestClient

from main import create_app
from core import db, security


class TestPayslipsSuite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.client = TestClient(cls.app)

        # Seed test admin session and test employee if not present
        with db.connect() as conn:
            # Ensure an admin user exists
            admin = conn.execute(
                "SELECT data FROM app_records WHERE collection = 'users' AND id = 'usr_admin'"
            ).fetchone()
            if not admin:
                conn.execute(
                    """INSERT INTO app_records (collection, id, data, updated_at)
                       VALUES ('users', 'usr_admin', '{"id":"usr_admin","email":"admin@oneradar.com","role":"Admin","name":"Admin User","active":true}'::jsonb, now())"""
                )

            # Ensure test employee exists
            emp = conn.execute(
                "SELECT data FROM app_records WHERE collection = 'employees' AND id = 'emp_test_001'"
            ).fetchone()
            if not emp:
                conn.execute(
                    """INSERT INTO app_records (collection, id, data, updated_at)
                       VALUES ('employees', 'emp_test_001', '{"id":"emp_test_001","code":"EMP-001","name":"Test Rahul","email":"rahul.test@oneradar.com","designation":"Lead Engineer","departmentId":"dept_tech"}'::jsonb, now())"""
                )
                conn.execute(
                    """INSERT INTO app_records (collection, id, data, updated_at)
                       VALUES ('orgunits', 'dept_tech', '{"id":"dept_tech","name":"Technology & Engineering"}'::jsonb, now())
                       ON CONFLICT DO NOTHING"""
                )

            # Insert an active admin session
            conn.execute(
                """INSERT INTO app_sessions (token_hash, user_id, expires_at)
                   VALUES (%s, 'usr_admin', now() + interval '1 day')
                   ON CONFLICT (token_hash) DO NOTHING""",
                (security.token_digest("test_admin_token"),),
            )

        cls.cookies = {"one_radar_session": "test_admin_token"}

    def test_01_employee_info_lookup(self):
        """Verify employee lookup populates name, number, department, designation."""
        resp = self.client.get("/api/payslips/employee-info/emp_test_001", cookies=self.cookies)
        self.assertEqual(resp.status_code, 200, resp.text)
        data = resp.json()
        self.assertEqual(data["name"], "Test Rahul")
        self.assertEqual(data["employee_number"], "EMP-001")
        self.assertEqual(data["department"], "Technology & Engineering")
        self.assertEqual(data["designation"], "Lead Engineer")

        # Also lookup by employee code/number
        resp_code = self.client.get("/api/payslips/employee-info/EMP-001", cookies=self.cookies)
        self.assertEqual(resp_code.status_code, 200)
        self.assertEqual(resp_code.json()["id"], "emp_test_001")

    def test_02_upload_payslip_and_auto_populate(self):
        """Upload a payslip PDF; verify automatic employee mapping and metadata storage."""
        fake_pdf = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF"
        files = {"file": ("November_2026_Payslip.pdf", io.BytesIO(fake_pdf), "application/pdf")}
        data = {
            "employee_id": "emp_test_001",
            "pay_period": "November 2026",
            "replace": "false",
        }

        resp = self.client.post("/api/payslips/upload", files=files, data=data, cookies=self.cookies)
        self.assertEqual(resp.status_code, 201, resp.text)
        res = resp.json()

        self.assertIn("id", res)
        self.assertEqual(res["employee_id"], "emp_test_001")
        self.assertEqual(res["employee_name"], "Test Rahul")
        self.assertEqual(res["employee_number"], "EMP-001")
        self.assertEqual(res["department"], "Technology & Engineering")
        self.assertEqual(res["designation"], "Lead Engineer")
        self.assertEqual(res["pay_period"], "November 2026")
        self.assertEqual(res["filename"], "November_2026_Payslip.pdf")
        self.assertEqual(res["status"], "Processed")
        self.assertTrue(res["upload_date"])

        TestPayslipsSuite.uploaded_payslip_id = res["id"]

    def test_03_prevent_duplicate_payslips(self):
        """Ensure uploading payslip for same employee and period without replace fails with 409 Conflict."""
        fake_pdf = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF"
        files = {"file": ("Duplicate_Payslip.pdf", io.BytesIO(fake_pdf), "application/pdf")}
        data = {
            "employee_id": "emp_test_001",
            "pay_period": "November 2026",
            "replace": "false",
        }

        resp = self.client.post("/api/payslips/upload", files=files, data=data, cookies=self.cookies)
        self.assertEqual(resp.status_code, 409, "Should reject duplicate payslip")
        self.assertIn("already exists", resp.json()["detail"].lower())

    def test_04_replace_existing_payslip(self):
        """Uploading with replace=true should overwrite the existing payslip."""
        fake_pdf = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF"
        files = {"file": ("November_2026_Payslip_Updated.pdf", io.BytesIO(fake_pdf), "application/pdf")}
        data = {
            "employee_id": "emp_test_001",
            "pay_period": "November 2026",
            "replace": "true",
        }

        resp = self.client.post("/api/payslips/upload", files=files, data=data, cookies=self.cookies)
        self.assertEqual(resp.status_code, 201)
        res = resp.json()
        self.assertEqual(res["filename"], "November_2026_Payslip_Updated.pdf")
        TestPayslipsSuite.uploaded_payslip_id = res["id"]

    def test_05_list_payslips(self):
        """List payslips and verify all required columns are present."""
        resp = self.client.get("/api/payslips", cookies=self.cookies)
        self.assertEqual(resp.status_code, 200)
        items = resp.json()
        matching = [p for p in items if p["employee_id"] == "emp_test_001"]
        self.assertTrue(len(matching) >= 1)
        p = matching[0]
        self.assertIn("employee_name", p)
        self.assertIn("employee_number", p)
        self.assertIn("department", p)
        self.assertIn("designation", p)
        self.assertIn("pay_period", p)
        self.assertIn("filename", p)
        self.assertIn("upload_date", p)
        self.assertIn("status", p)

    def test_06_preview_and_download_payslip(self):
        """Verify preview and download return the stored PDF."""
        pid = TestPayslipsSuite.uploaded_payslip_id

        # Preview (inline)
        prev = self.client.get(f"/api/payslips/{pid}/preview", cookies=self.cookies)
        self.assertEqual(prev.status_code, 200)
        self.assertEqual(prev.headers["content-type"], "application/pdf")
        self.assertIn("inline", prev.headers["content-disposition"])

        # Download (attachment)
        down = self.client.get(f"/api/payslips/{pid}/download", cookies=self.cookies)
        self.assertEqual(down.status_code, 200)
        self.assertEqual(down.headers["content-type"], "application/pdf")
        self.assertIn("attachment", down.headers["content-disposition"])

    def test_07_delete_payslip(self):
        """Delete payslip removes both record and file."""
        pid = TestPayslipsSuite.uploaded_payslip_id
        resp = self.client.delete(f"/api/payslips/{pid}", cookies=self.cookies)
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["ok"])

        # Confirm 404 on preview
        chk = self.client.get(f"/api/payslips/{pid}/preview", cookies=self.cookies)
        self.assertEqual(chk.status_code, 404)


if __name__ == "__main__":
    unittest.main()
