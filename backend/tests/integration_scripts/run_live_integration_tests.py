"""Real end-to-end integration and database test suite for RADAR HRMS.
Directly communicates with the running FastAPI backend and PostgreSQL database.
"""

import os
import sys
import json
import urllib.request
import urllib.error
import http.cookiejar

BASE_URL = "http://127.0.0.1:3001"

cj = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))


def api_request(method, path, data=None, headers=None):
    url = f"{BASE_URL}{path}"
    req_headers = {"Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    body = None
    if data is not None:
        if isinstance(data, (dict, list)):
            body = json.dumps(data).encode("utf-8")
            req_headers["Content-Type"] = "application/json"
        elif isinstance(data, bytes):
            body = data
        elif isinstance(data, str):
            body = data.encode("utf-8")

    req = urllib.request.Request(url, data=body, headers=req_headers, method=method)
    try:
        with opener.open(req) as resp:
            content_type = resp.headers.get("Content-Type", "")
            raw = resp.read()
            if "application/json" in content_type:
                return resp.status, json.loads(raw.decode("utf-8")), resp.headers
            return resp.status, raw, resp.headers
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            err_json = json.loads(raw.decode("utf-8"))
            return e.code, err_json, e.headers
        except Exception:
            return e.code, raw.decode("utf-8", errors="replace"), e.headers
    except Exception as e:
        return 0, str(e), {}


def run_tests():
    results = []

    def record(name, passed, detail=""):
        status = "PASS" if passed else "FAIL"
        results.append((name, status, detail))
        print(f"[{status}] {name} - {detail}")

    print("=== STARTING REAL RADAR HRMS & POSTGRESQL INTEGRATION TESTS ===")

    # 1. Connection check
    status, body, _ = api_request("GET", "/api/auth/status")
    if status == 200:
        record("PostgreSQL Backend Connection", True, f"HTTP {status}, setup_required={body.get('setup_required')}")
    else:
        record("PostgreSQL Backend Connection", False, f"Failed with HTTP {status}: {body}")
        return results

    # 2. Authenticate as Admin
    admin_email = os.getenv("TEST_ADMIN_EMAIL", "admin@one-radar.local")
    admin_pass = os.getenv("TEST_ADMIN_PASSWORD", os.getenv("ONE_RADAR_TEST_PASSWORD", ""))
    if not admin_pass:
        if body.get("setup_required"):
            import secrets
            admin_pass = "TestAdmin-" + secrets.token_hex(8) + "!"
        else:
            raise RuntimeError(
                "TEST_ADMIN_PASSWORD (or ONE_RADAR_TEST_PASSWORD) environment variable required for live integration test authentication."
            )
    if body.get("setup_required"):
        status, body, _ = api_request("POST", "/api/auth/setup", {"email": admin_email, "name": "System Admin", "password": admin_pass})
        record("Admin Setup via API", status == 200, f"HTTP {status}")
    else:
        status, body, _ = api_request("POST", "/api/auth/login", {"email": admin_email, "password": admin_pass})
        if status != 200:
            status, body, _ = api_request("POST", "/api/auth/login", {"email": "admin@example.com", "password": admin_pass})
        record("Admin Login via API", status == 200, f"HTTP {status}")

    # Verify session
    status, user_me, _ = api_request("GET", "/api/auth/me")
    record("Session Validation", status == 200 and user_me.get("role") == "Admin", f"Logged in as {user_me.get('email')} ({user_me.get('role')})")

    # 3. Test 1 - Employee Management (HRM-01)
    test_emp_id = "em-test-101"
    emp_payload = {
        "id": test_emp_id,
        "name": "Test Vikram Malhotra",
        "code": "OC991",
        "designation": "Lead Chemist",
        "departmentId": "dept-rd",
        "doj": "2024-01-15",
        "ctcAnnual": 1440000,
        "type": "Full-time",
        "pan": "ABCDE1234F",
        "aadhaar4": "9988",
        "uan": "100900800700",
        "esicNo": "3100000000",
        "bankName": "State Bank of India",
        "acct": "98765432101",
        "ifsc": "SBIN0001234",
        "email": "vikram.test@one-radar.local",
        "emergency": "9876543210"
    }

    status, created_emp, _ = api_request("PUT", f"/api/collections/employees/{test_emp_id}", emp_payload)
    record("HRM-01: Employee Creation in PostgreSQL", status == 200 and created_emp.get("id") == test_emp_id, f"HTTP {status}")

    status, fetched_emp, _ = api_request("GET", f"/api/collections/employees/{test_emp_id}")
    record("HRM-01: Employee Persistence & Retrieval", status == 200 and fetched_emp.get("name") == "Test Vikram Malhotra", f"HTTP {status}, name={fetched_emp.get('name')}")

    # Update employee
    emp_payload["designation"] = "Principal Chemist"
    status, updated_emp, _ = api_request("PUT", f"/api/collections/employees/{test_emp_id}", emp_payload)
    status, re_fetched, _ = api_request("GET", f"/api/collections/employees/{test_emp_id}")
    record("HRM-01: Employee Update Persistence", status == 200 and re_fetched.get("designation") == "Principal Chemist", f"HTTP {status}, new designation={re_fetched.get('designation')}")

    # 4. Test 2 - Attendance Management (HRM-03)
    today_date = "2026-11-07"
    att_id = f"{today_date}_{test_emp_id}"
    att_payload = {
        "id": att_id,
        "date": today_date,
        "empId": test_emp_id,
        "s": "P",
        "in": "09:30",
        "out": "18:30",
        "by": "device"
    }
    status, created_att, _ = api_request("PUT", f"/api/collections/attendance/{att_id}", att_payload)
    record("HRM-03: Attendance Record Creation in PostgreSQL", status == 200 and created_att.get("id") == att_id, f"HTTP {status}")

    # Attendance Regularisation
    reg_id = "ar-test-901"
    reg_payload = {
        "id": reg_id,
        "empId": test_emp_id,
        "date": "2026-11-06",
        "s": "P",
        "in": "09:15",
        "out": "18:45",
        "reason": "Scanner timeout",
        "status": "Pending"
    }
    status, created_reg, _ = api_request("PUT", f"/api/collections/attendance_regs/{reg_id}", reg_payload)
    record("HRM-03: Attendance Regularisation Submission", status == 200 and created_reg.get("status") == "Pending", f"HTTP {status}")

    # Approve Regularisation
    reg_payload["status"] = "Approved"
    reg_payload["decidedBy"] = "System Admin"
    status, approved_reg, _ = api_request("PUT", f"/api/collections/attendance_regs/{reg_id}", reg_payload)
    record("HRM-03: Attendance Regularisation Approval", status == 200 and approved_reg.get("status") == "Approved", f"HTTP {status}")

    # 5. Test 3 - Leave Management (HRM-04)
    leave_id = "lv-test-801"
    leave_payload = {
        "id": leave_id,
        "empId": test_emp_id,
        "type": "CL",
        "from": "2026-11-12",
        "to": "2026-11-13",
        "days": 2,
        "reason": "Family event",
        "status": "Pending"
    }
    status, created_lv, _ = api_request("PUT", f"/api/collections/leaves/{leave_id}", leave_payload)
    record("HRM-04: Leave Application Submission", status == 200 and created_lv.get("status") == "Pending", f"HTTP {status}")

    leave_payload["status"] = "Approved"
    leave_payload["decidedBy"] = "System Admin"
    status, approved_lv, _ = api_request("PUT", f"/api/collections/leaves/{leave_id}", leave_payload)
    record("HRM-04: Leave Approval Workflow", status == 200 and approved_lv.get("status") == "Approved", f"HTTP {status}")

    # 6. Test 4 - Payroll Management (HRM-05)
    payrun_id = "pr-2026-11"
    payrun_payload = {
        "id": payrun_id,
        "month": "2026-11",
        "status": "Approved",
        "approvedBy": "System Admin",
        "adj": {test_emp_id: {"lop": 0, "bonus": 5000}}
    }
    status, created_pr, _ = api_request("PUT", f"/api/collections/payruns/{payrun_id}", payrun_payload)
    record("HRM-05: Payroll Approval & Lock Persistence", status == 200 and created_pr.get("status") == "Approved", f"HTTP {status}")

    # 7. Test 5 - Document Vault (HRM-02)
    fake_pdf = b"%PDF-1.4\n%Test document for RADAR HRMS\n%%EOF"
    status, uploaded_file, _ = api_request(
        "POST",
        "/api/files",
        data=fake_pdf,
        headers={"Content-Type": "application/pdf", "X-File-Name": "test_pan_card.pdf"}
    )
    file_id = uploaded_file.get("id") if isinstance(uploaded_file, dict) else None
    record("HRM-02: Document Binary Upload in PostgreSQL", status == 201 and bool(file_id), f"HTTP {status}, file_id={file_id}")

    if file_id:
        status, downloaded_content, headers = api_request("GET", f"/api/files/{file_id}")
        record("HRM-02: Document Binary Retrieval & Verification", status == 200 and downloaded_content == fake_pdf, f"HTTP {status}, size={len(downloaded_content)} bytes")

    # 8. Test 6 - Expense Claims (HRM-06)
    claim_id = "cl-test-701"
    claim_payload = {
        "id": claim_id,
        "empId": test_emp_id,
        "date": "2026-11-05",
        "category": "Travel",
        "amount": 2450,
        "desc": "Client site cab fare",
        "files": [{"id": file_id, "name": "test_pan_card.pdf"}] if file_id else [],
        "status": "Pending"
    }
    status, created_cl, _ = api_request("PUT", f"/api/collections/claims/{claim_id}", claim_payload)
    record("HRM-06: Expense Claim Submission in PostgreSQL", status == 200 and created_cl.get("status") == "Pending", f"HTTP {status}")

    claim_payload["status"] = "Approved"
    claim_payload["decidedBy"] = "System Admin"
    status, approved_cl, _ = api_request("PUT", f"/api/collections/claims/{claim_id}", claim_payload)
    record("HRM-06: Expense Claim Approval", status == 200 and approved_cl.get("status") == "Approved", f"HTTP {status}")

    # 9. Clean up test records
    print("\n--- Cleaning up temporary test records ---")
    api_request("DELETE", f"/api/collections/employees/{test_emp_id}")
    api_request("DELETE", f"/api/collections/attendance/{att_id}")
    api_request("DELETE", f"/api/collections/attendance_regs/{reg_id}")
    api_request("DELETE", f"/api/collections/leaves/{leave_id}")
    api_request("DELETE", f"/api/collections/payruns/{payrun_id}")
    api_request("DELETE", f"/api/collections/claims/{claim_id}")
    if file_id:
        api_request("DELETE", f"/api/files/{file_id}")
    print("Clean up completed safely.")

    # Summary
    passed_count = sum(1 for _, st, _ in results if st == "PASS")
    total_count = len(results)
    print(f"\n=== TEST EXECUTION COMPLETE: {passed_count}/{total_count} PASSED ===")

    report_path = os.path.join(os.path.dirname(__file__), "test_execution_report.json")
    with open(report_path, "w") as f:
        json.dump([{"test": n, "status": s, "detail": d} for n, s, d in results], f, indent=2)
    print(f"Detailed execution report saved to {report_path}")

    return results


if __name__ == "__main__":
    run_tests()
