"""
End-to-end email send test.

Uses digigiu00+tag@gmail.com as sender addresses: Gmail delivers everything
to the same digigiu00@gmail.com inbox, so replies arrive there —
no risk of sending to the wrong people.

Scenarios:
  1. Action Required -> HITL -> approve send=True  -> email actually sent
  2. Calendar        -> HITL -> approve send=False -> draft saved, no send

Usage:
    python scripts/test_send_email.py

Requires:
  - pipeline active on localhost:8081
  - Redis on localhost:6379
  - PostgreSQL on localhost:5432
  - Valid Gmail OAuth credentials in the pipeline container
"""
import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import redis
import httpx
from dotenv import load_dotenv

root = Path(__file__).parent.parent
load_dotenv(root / ".env", override=True)


def _to_host(url: str) -> str:
    """Replaces Docker-internal hostnames with localhost."""
    return (url
            .replace("redis://redis:", "redis://localhost:")
            .replace("@postgres:", "@localhost:")
            .replace("@chromadb:", "@localhost:"))


REDIS_URL    = _to_host(os.getenv("REDIS_URL", "redis://localhost:6379"))
PIPELINE_URL = os.getenv("PIPELINE_URL", "http://localhost:8081")
DSN          = _to_host(os.getenv("DATABASE_URL",
                                  "postgresql://agentmail:agentmail@localhost:5432/agentmail"))
STREAM       = "email:inbox"

# digigiu00+tag@gmail.com is always delivered to digigiu00@gmail.com
# but is a separate identity in ChromaDB -> no "trusted" contamination between scenarios
BASE_ADDR    = "digigiu00"
GMAIL_DOMAIN = "gmail.com"

r = redis.from_url(REDIS_URL, decode_responses=True)
_RUN = uuid.uuid4().hex[:8]


def _sender(tag: str) -> str:
    """E.g.: digigiu00+action_a1b2c3d4@gmail.com"""
    return f"{BASE_ADDR}+{tag}_{_RUN}@{GMAIL_DOMAIN}"


# ── Scenarios ─────────────────────────────────────────────────────────────────

def _evt(tag: str, subject: str, body: str) -> dict:
    sender = _sender(tag)
    return {
        "event_id":    f"test-{tag}-{uuid.uuid4()}",
        "event_type":  "new_thread",
        "message_id":  f"test-{tag}-{uuid.uuid4().hex[:8]}",
        "thread_id":   f"thread-{tag}-{uuid.uuid4().hex[:8]}",
        "received_at": datetime.now(timezone.utc).isoformat(),
        "subject":     subject,
        "snippet":     body[:80],
        "from":        json.dumps({"name": f"Test [{tag}]", "email": sender}),
        "body_plain":  body,
    }


SCENARIOS = [
    {
        "label":       "Action Required — HITL -> send=True -> email sent",
        "send":        True,
        "expect_sent": True,
        "event": _evt(
            tag="action",
            subject=f"[AgentMail Test {_RUN}] Confirm meeting availability",
            body=(
                "Hi,\n\n"
                "This is an automated AgentMail test.\n"
                "Could you confirm whether you are available for a brief call\n"
                "tomorrow morning at 10:00?\n\n"
                "Thanks,\nAgentMail Test"
            ),
        ),
    },
    {
        "label":       "Calendar — HITL -> send=False -> draft saved without sending",
        "send":        False,
        "expect_sent": False,
        "event": _evt(
            tag="cal",
            subject=f"[AgentMail Test {_RUN}] Project meeting Monday June 16th at 10am",
            body=(
                "Hi,\n\n"
                "This is an automated AgentMail test.\n"
                "I'd like to schedule a meeting on Monday June 16th at 10:00\n"
                "in Conference Room A to discuss the project.\n\n"
                "Are you available?\n\nAgentMail Test"
            ),
        ),
    },
]


# ── Helpers ───────────────────────────────────────────────────────────────────

def check_health() -> bool:
    try:
        return httpx.get(f"{PIPELINE_URL}/health", timeout=5).status_code == 200
    except Exception:
        return False


def publish(event: dict) -> None:
    r.xadd(STREAM, event)


def wait_for_interrupt(thread_id: str, timeout: int = 180) -> dict | None:
    elapsed = 0
    while elapsed < timeout:
        time.sleep(5)
        elapsed += 5
        try:
            resp = httpx.get(f"{PIPELINE_URL}/interrupts/{thread_id}", timeout=5)
            if resp.status_code == 200:
                return resp.json()
        except Exception:
            pass
        print(f"    {elapsed}s — waiting for HITL interrupt...")
    return None


def approve(thread_id: str, draft: str, send: bool) -> bool:
    payload = {"send": send, "draft": draft, "task_approved": False}
    try:
        resp = httpx.post(
            f"{PIPELINE_URL}/resume/{thread_id}",
            json=payload,
            timeout=30,
        )
        return resp.status_code == 200
    except Exception as e:
        print(f"    [ERROR] approve: {e}")
        return False


def get_audit_events(message_id: str) -> list[str]:
    try:
        import psycopg2
        conn = psycopg2.connect(DSN)
        cur = conn.cursor()
        cur.execute(
            "SELECT event_type FROM audit_log WHERE message_id = %s ORDER BY created_at",
            (message_id,),
        )
        rows = [row[0] for row in cur.fetchall()]
        conn.close()
        return rows
    except Exception:
        return []


_TERMINAL = {"sent", "send_error", "pipeline_completed", "pipeline_error"}


def wait_for_terminal(message_id: str, timeout: int = 60) -> list[str]:
    elapsed = 0
    while elapsed < timeout:
        time.sleep(5)
        elapsed += 5
        events = get_audit_events(message_id)
        if set(events) & _TERMINAL:
            return events
        print(f"    {elapsed}s — audit={events}")
    return get_audit_events(message_id)


def sep(char="-", n=64):
    print(char * n)


# ── Run one scenario ──────────────────────────────────────────────────────────

def run_scenario(s: dict, idx: int) -> bool:
    sep()
    print(f"\n  [{idx+1}/{len(SCENARIOS)}] {s['label']}\n")

    event      = s["event"]
    thread_id  = event["thread_id"]
    msg_id     = event["message_id"]
    send       = s["send"]
    expect_sent = s["expect_sent"]

    sender = json.loads(event["from"])["email"]
    print(f"  Sender:      {sender}")
    print(f"  Replies to:  {BASE_ADDR}@{GMAIL_DOMAIN} (same inbox)")
    print(f"  Real send:   {'YES' if send else 'NO (save only)'}\n")

    publish(event)

    # Wait for HITL interrupt
    print("  Waiting for HITL interrupt (max 180s)...")
    interrupt = wait_for_interrupt(thread_id, timeout=180)
    if not interrupt:
        print("  [FAIL] HITL interrupt not received within 180s")
        print("         (check if email was auto-approved: verify audit)")
        audit = get_audit_events(msg_id)
        print(f"         audit={audit}")
        return False

    payload  = interrupt.get("payload", {})
    draft    = payload.get("draft", "")
    intent   = payload.get("intent", "?")
    risk     = payload.get("risk_level", "?")

    print(f"\n  Interrupt received:")
    print(f"    intent   = {intent}")
    print(f"    risk     = {risk}")
    print(f"    draft ({len(draft)} chars):")
    for line in draft[:500].splitlines():
        print(f"      {line}")
    if len(draft) > 500:
        print(f"      ... (+{len(draft)-500} chars)")

    # Approve
    action = "APPROVING with send=True  -> email will be sent" if send else "APPROVING with send=False -> draft only"
    print(f"\n  {action}")
    ok = approve(thread_id, draft, send)
    if not ok:
        print("  [FAIL] Resume failed")
        return False
    print("  Resume sent, waiting for completion...\n")

    # Wait for terminal event
    audit = wait_for_terminal(msg_id, timeout=60)
    print(f"\n  Final audit: {audit}")

    if expect_sent:
        if "sent" in audit:
            print(f"  [OK] Email SENT — check {BASE_ADDR}@{GMAIL_DOMAIN}")
            return True
        elif "send_error" in audit:
            try:
                import psycopg2
                conn = psycopg2.connect(DSN)
                cur = conn.cursor()
                cur.execute(
                    "SELECT payload FROM audit_log WHERE event_type='send_error' AND message_id=%s",
                    (msg_id,),
                )
                row = cur.fetchone()
                conn.close()
                print(f"  [FAIL] send_error: {row[0] if row else 'unknown'}")
            except Exception:
                print("  [FAIL] send_error (payload unreadable)")
            return False
        else:
            print("  [FAIL] Neither 'sent' nor 'send_error' found")
            return False
    else:
        if "pipeline_completed" in audit and "sent" not in audit:
            print("  [OK] Pipeline completed without sending")
            return True
        elif "sent" in audit:
            print("  [FAIL] Email sent when it should not have been")
            return False
        else:
            print("  [FAIL] Pipeline did not complete within 60s")
            return False


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    sep("=")
    print("  AgentMail — End-to-End Email Send Test")
    print(f"  All senders: {BASE_ADDR}+tag_{_RUN}@{GMAIL_DOMAIN}")
    print(f"  Replies arrive at: {BASE_ADDR}@{GMAIL_DOMAIN}")
    print(f"  Run ID: {_RUN}")
    sep("=")

    if not check_health():
        print(f"[ERROR] Pipeline unreachable at {PIPELINE_URL}")
        sys.exit(1)
    print(f"[OK] Pipeline active: {PIPELINE_URL}\n")

    results = []
    for i, s in enumerate(SCENARIOS):
        ok = run_scenario(s, i)
        results.append((s["label"], ok))
        if i < len(SCENARIOS) - 1:
            time.sleep(3)

    sep("=")
    print("\n  SUMMARY\n")
    sep("=")
    all_ok = True
    for label, ok in results:
        status = "OK  " if ok else "FAIL"
        print(f"  [{status}] {label}")
        if not ok:
            all_ok = False
    sep("=")

    if all_ok:
        print(f"\n  ALL TESTS PASSED")
        print(f"  Check {BASE_ADDR}@{GMAIL_DOMAIN} for the sent reply.\n")
    else:
        print("\n  SOME TESTS FAILED — check pipeline logs:")
        print("  docker compose logs --tail=50 pipeline\n")

    sys.exit(0 if all_ok else 1)


if __name__ == "__main__":
    main()
