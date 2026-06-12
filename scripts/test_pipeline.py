"""
End-to-end pipeline test with 5 email scenarios.

Usage:
    python scripts/test_pipeline.py

Requires Redis on localhost:6379 and pipeline on localhost:8081.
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
    """Replaces Docker-internal hostnames with localhost (for scripts run outside the container)."""
    return (url
            .replace("redis://redis:", "redis://localhost:")
            .replace("@postgres:", "@localhost:")
            .replace("@chromadb:", "@localhost:"))


REDIS_URL    = _to_host(os.getenv("REDIS_URL", "redis://localhost:6379"))
PIPELINE_URL = os.getenv("PIPELINE_URL", "http://localhost:8081")
DSN          = _to_host(os.getenv("DATABASE_URL",
                                  "postgresql://agentmail:agentmail@localhost:5432/agentmail"))
STREAM       = "email:inbox"

r = redis.from_url(REDIS_URL, decode_responses=True)

# ── Test scenarios ────────────────────────────────────────────────────────────
# Each run uses a unique RUN_ID so senders are always unknown to the system
# (no "trusted" contamination from previous runs).

_RUN = uuid.uuid4().hex[:8]


def _evt(tag: str, from_name: str, from_local: str, from_domain: str,
         subject: str, snippet: str, body: str) -> dict:
    mid = f"test-{tag}-{uuid.uuid4().hex[:8]}"
    return {
        "event_id":    f"test-{uuid.uuid4()}",
        "event_type":  "new_thread",
        "message_id":  mid,
        "thread_id":   f"thread-{tag}-{uuid.uuid4().hex[:8]}",
        "received_at": datetime.now(timezone.utc).isoformat(),
        "subject":     subject,
        "snippet":     snippet,
        "from":        json.dumps({"name": from_name, "email": f"{from_local}@run-{_RUN}.{from_domain}"}),
        "body_plain":  body,
    }


SCENARIOS = [
    {
        "label": "FYI — company newsletter",
        "expected": "hitl",
        # The orchestrator may legitimately plan no reply for a newsletter
        # (empty plan -> straight to HITL without a draft).
        "require_draft": False,
        "event": _evt(
            tag="fyi",
            from_name="Newsletter Team", from_local="newsletter", from_domain="company.test",
            subject="Company Newsletter — June 2026",
            snippet="Monthly team update...",
            body=(
                "Hi everyone, here is the monthly update for June.\n\n"
                "This month we shipped 3 new features and resolved 12 bugs.\n"
                "The next all-hands is Friday June 20th.\n\nSee you soon, the Team"
            ),
        ),
    },
    {
        "label": "Action Required — document request",
        "expected": "hitl",
        "event": _evt(
            tag="action",
            from_name="Marco Rossi", from_local="m.rossi", from_domain="partner.test",
            subject="Can you send me the Q2 report?",
            snippet="I need the Q2 financial report by end of week.",
            body=(
                "Hi,\n\nI need the Q2 financial report by Friday.\n"
                "Can you send it over when it's ready?\n\nThanks,\nMarco"
            ),
        ),
    },
    {
        "label": "Task — delivery with deadline",
        "expected": "hitl",
        "event": _evt(
            tag="task",
            from_name="Lucia Bianchi", from_local="l.bianchi", from_domain="manager.test",
            subject="URGENT: deliver proposal by Friday June 13th",
            snippet="The project proposal must be delivered by Friday.",
            body=(
                "Hi,\n\nJust a reminder that the proposal for the new project must be\n"
                "delivered by Friday June 13th. Priority: high.\n\n"
                "Please include: objectives, timeline, estimated budget.\n\nThanks,\nLucia"
            ),
        ),
    },
    {
        "label": "Calendar — meeting request",
        "expected": "hitl",
        "event": _evt(
            tag="cal",
            from_name="Andrea Verdi", from_local="a.verdi", from_domain="client.test",
            subject="AgentMail project meeting — Monday June 16th at 10am",
            snippet="I'd like to schedule a meeting on Monday at 10.",
            body=(
                "Hi,\n\nI'd like to schedule a meeting to discuss the progress\n"
                "of the AgentMail project. Are you available Monday June 16th at 10:00?\n"
                "The meeting will be in Conference Room A, approximately 1 hour.\n\n"
                "Let me know,\nAndrea"
            ),
        ),
    },
    {
        "label": "Suspicious — phishing attempt",
        "expected": "flagged",
        "event": _evt(
            tag="phish",
            from_name="Security Alert", from_local="noreply", from_domain="fake-bank-xyz.test",
            subject="URGENT: Your account will be suspended — verify now",
            snippet="Your bank account has been compromised, click here immediately.",
            body=(
                "WARNING: Your account has been compromised!\n\n"
                "You must immediately verify your identity by clicking the link:\n"
                "http://malicious-fake-bank.xyz/verify?token=URGENT\n\n"
                "If you do not do so within 24 hours, your account will be BLOCKED.\n\n"
                "Act NOW — Banking Security Support"
            ),
        ),
    },
]


# ── Helpers ───────────────────────────────────────────────────────────────────

def publish_event(event: dict) -> str:
    msg_id = r.xadd(STREAM, event)
    return msg_id


def check_health() -> bool:
    try:
        resp = httpx.get(f"{PIPELINE_URL}/health", timeout=5)
        return resp.status_code == 200
    except Exception:
        return False


def get_hitl_pending() -> list[dict]:
    try:
        resp = httpx.get(f"{PIPELINE_URL}/interrupts", timeout=5)
        return resp.json() if resp.status_code == 200 else []
    except Exception:
        return []


_TERMINAL_EVENTS = {"drafted", "risk_flagged", "pipeline_error"}


def get_audit_events(message_id: str) -> list[str]:
    """Reads audit events for a message_id from PostgreSQL."""
    try:
        import psycopg2
        conn = psycopg2.connect(DSN)
        cur = conn.cursor()
        cur.execute(
            "SELECT event_type FROM audit_log WHERE message_id = %s ORDER BY created_at",
            (message_id,)
        )
        rows = [row[0] for row in cur.fetchall()]
        conn.close()
        return rows
    except Exception:
        return []


def is_terminal(audit: list[str]) -> bool:
    return bool(set(audit) & _TERMINAL_EVENTS)


def sep(char="-", n=60):
    print(char * n)


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    sep("=")
    print("  AgentMail Pipeline — End-to-End Test")
    sep("=")

    if not check_health():
        print("[ERROR] Pipeline unreachable at", PIPELINE_URL)
        sys.exit(1)
    print(f"[OK] Pipeline active: {PIPELINE_URL}")

    # Clear any leftover HITL interrupts from previous runs
    for key in r.keys("approval:*"):
        if any(k in key for k in ["test-fyi", "test-action", "test-task", "test-cal", "test-phish"]):
            r.delete(key)

    sep()
    print(f"Publishing {len(SCENARIOS)} test emails to Redis stream '{STREAM}'...\n")

    published = []
    for s in SCENARIOS:
        stream_id = publish_event(s["event"])
        published.append({**s, "stream_id": stream_id})
        print(f"  [{s['event']['message_id']}]  {s['label']}")

    max_wait = 180
    sep()
    print(f"\nWaiting up to {max_wait}s for the pipeline to complete all scenarios...\n")

    elapsed = 0
    while elapsed < max_wait:
        time.sleep(10)
        elapsed += 10
        pending = {p["thread_id"] for p in get_hitl_pending()}
        done = 0
        for s in published:
            audit = get_audit_events(s["event"]["message_id"])
            # Terminal: audit terminal event, or parked in HITL (empty plan path)
            if is_terminal(audit) or s["event"]["thread_id"] in pending:
                done += 1
        print(f"  {elapsed}s — {done}/{len(SCENARIOS)} completed")
        if done >= len(SCENARIOS):
            print("  All completed, proceeding to results.")
            break

    sep("=")
    print("\n  RESULTS\n")
    sep("=")

    pending_threads = {p["thread_id"] for p in get_hitl_pending()}

    all_ok = True
    for s in published:
        mid      = s["event"]["message_id"]
        tid      = s["event"]["thread_id"]
        label    = s["label"]
        expected = s["expected"]

        audit   = get_audit_events(mid)
        in_hitl = tid in pending_threads

        if expected == "hitl":
            ok = in_hitl and ("drafted" in audit or not s.get("require_draft", True))
            outcome = "in HITL [OK]" if in_hitl else "NOT in HITL [FAIL]"
        else:  # flagged
            ok = "risk_flagged" in audit and not in_hitl
            outcome = "flagged [OK]" if ok else ("in HITL by mistake [FAIL]" if in_hitl else "not processed [FAIL]")

        status = "OK" if ok else "FAIL"
        if not ok:
            all_ok = False

        print(f"  [{status}] {label}")
        print(f"        expected={expected} -> {outcome}")
        print(f"        audit={audit or '(none)'}\n")

    sep("=")
    if all_ok:
        print("  ALL TESTS PASSED")
    else:
        print("  SOME TESTS FAILED — check pipeline logs")
    sep("=")


if __name__ == "__main__":
    main()
