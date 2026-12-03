"""Test for FastAPI /api/chat endpoint with live database retrieval."""

import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import db, security


def test_chat_endpoint():
    # 1. Create a test session in database
    with db.connect() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT data FROM app_records WHERE collection = 'users' LIMIT 1;")
            user_row = cur.fetchone()
            assert user_row is not None
            user = user_row["data"]

    token = "test_chat_session_token_12345"
    with db.connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO app_sessions (token_hash, user_id, expires_at) VALUES (%s, %s, now() + interval '1 day') ON CONFLICT DO NOTHING;",
                (security.token_digest(token), user["id"])
            )

    # 2. Test asking a question about leaves via HTTP to local uvicorn server
    req_body = json.dumps({
        "messages": [
            {"role": "user", "content": "Who applied for leave and what are their leave details?"}
        ]
    }).encode("utf-8")

    req = urllib.request.Request(
        "http://127.0.0.1:3001/api/chat",
        data=req_body,
        headers={
            "Content-Type": "application/json",
            "Cookie": f"one_radar_session={token}"
        },
        method="POST"
    )

    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    assert "text" in data
    answer = data["text"]
    print("\n--- AI ANSWER FOR LEAVES ---")
    print(answer)
    assert any(name in answer for name in ["Priya", "Sneha", "Ashish", "Amit"])
    assert any(term in answer for term in ["CL", "SL", "EL", "family", "vacation", "fever", "passport"])

    # 3. Test asking a question about visitors
    req_body_v = json.dumps({
        "messages": [
            {"role": "user", "content": "Who are our visitors currently on site?"}
        ]
    }).encode("utf-8")

    req_v = urllib.request.Request(
        "http://127.0.0.1:3001/api/chat",
        data=req_body_v,
        headers={
            "Content-Type": "application/json",
            "Cookie": f"one_radar_session={token}"
        },
        method="POST"
    )

    with urllib.request.urlopen(req_v, timeout=30) as resp_v:
        data_v = json.loads(resp_v.read().decode("utf-8"))

    assert "text" in data_v
    ans_v = data_v["text"]
    print("\n--- AI ANSWER FOR VISITORS ---")
    print(ans_v)
    assert any(vis in ans_v for vis in ["Klaus", "Becker", "Rajesh", "Arya", "Rohan", "BASF"])

    print("\nSUCCESS: All /api/chat endpoint tests passed with live database retrieval!")


if __name__ == "__main__":
    test_chat_endpoint()

