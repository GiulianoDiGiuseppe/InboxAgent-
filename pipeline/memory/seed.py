"""Seed the database with sample English data. Idempotent — safe to run multiple times."""
import json
import uuid

import psycopg2.extras

from .db_init import get_connection

_SEED_TASKS = [
    {
        "id": "00000000-seed-0001-0000-000000000001",
        "email_message_id": "seed-msg-001",
        "title": "Review Q2 budget proposal",
        "description": "Check the attached spreadsheet and provide feedback by end of week.",
        "priority": "high",
        "deadline": "2026-06-20T17:00:00+00:00",
        "reminder_at": "2026-06-19T09:00:00+00:00",
        "status": "open",
    },
    {
        "id": "00000000-seed-0002-0000-000000000002",
        "email_message_id": "seed-msg-002",
        "title": "Send onboarding docs to new hire",
        "description": "Forward the standard onboarding package to the new backend engineer.",
        "priority": "medium",
        "deadline": "2026-06-13T12:00:00+00:00",
        "reminder_at": "2026-06-12T09:00:00+00:00",
        "status": "open",
    },
    {
        "id": "00000000-seed-0003-0000-000000000010",
        "email_message_id": "seed-msg-010",
        "title": "Prepare Q3 roadmap presentation",
        "description": "Compile team milestones, OKR progress, and next-quarter priorities into slides for the board.",
        "priority": "high",
        "deadline": "2026-06-25T17:00:00+00:00",
        "reminder_at": "2026-06-24T09:00:00+00:00",
        "status": "open",
    },
    {
        "id": "00000000-seed-0004-0000-000000000011",
        "email_message_id": "seed-msg-011",
        "title": "Fix authentication bug in production",
        "description": "Users report intermittent 401 errors after token refresh. Investigate JWT expiry logic.",
        "priority": "high",
        "deadline": "2026-06-12T12:00:00+00:00",
        "reminder_at": "2026-06-12T08:00:00+00:00",
        "status": "in_progress",
    },
    {
        "id": "00000000-seed-0005-0000-000000000012",
        "email_message_id": "seed-msg-012",
        "title": "Update REST API documentation",
        "description": "Sync OpenAPI spec with recent endpoint changes and add examples for /resume and /reject.",
        "priority": "medium",
        "deadline": "2026-06-30T17:00:00+00:00",
        "reminder_at": "2026-06-28T09:00:00+00:00",
        "status": "open",
    },
    {
        "id": "00000000-seed-0006-0000-000000000013",
        "email_message_id": "seed-msg-013",
        "title": "Reply to investor update request",
        "description": "Sarah from Sequoia asked for a monthly traction update. Include MAU, ARR, and pipeline metrics.",
        "priority": "high",
        "deadline": "2026-06-14T17:00:00+00:00",
        "reminder_at": "2026-06-13T10:00:00+00:00",
        "status": "open",
    },
    {
        "id": "00000000-seed-0007-0000-000000000014",
        "email_message_id": "seed-msg-014",
        "title": "Review and merge open PRs",
        "description": "Five PRs have been waiting for review for more than 3 days. Prioritise the hotfix branch.",
        "priority": "medium",
        "deadline": "2026-06-13T17:00:00+00:00",
        "reminder_at": None,
        "status": "open",
    },
    {
        "id": "00000000-seed-0008-0000-000000000015",
        "email_message_id": "seed-msg-015",
        "title": "Write incident post-mortem",
        "description": "Document the root cause, timeline, and remediation steps for the June 8 outage.",
        "priority": "high",
        "deadline": "2026-06-16T17:00:00+00:00",
        "reminder_at": "2026-06-15T09:00:00+00:00",
        "status": "open",
    },
    {
        "id": "00000000-seed-0009-0000-000000000016",
        "email_message_id": "seed-msg-016",
        "title": "Set up monitoring alerts for pipeline service",
        "description": "Configure Grafana/Prometheus alerts for error rate > 1% and p99 latency > 2s on the pipeline.",
        "priority": "medium",
        "deadline": "2026-07-01T17:00:00+00:00",
        "reminder_at": "2026-06-27T09:00:00+00:00",
        "status": "open",
    },
    {
        "id": "00000000-seed-0010-0000-000000000017",
        "email_message_id": "seed-msg-017",
        "title": "Migrate legacy contacts table",
        "description": "Run the data migration script to move legacy user records into the new PostgreSQL schema.",
        "priority": "medium",
        "deadline": "2026-06-20T12:00:00+00:00",
        "reminder_at": "2026-06-19T09:00:00+00:00",
        "status": "open",
    },
    {
        "id": "00000000-seed-0011-0000-000000000018",
        "email_message_id": "seed-msg-018",
        "title": "Conduct performance review with team",
        "description": "Schedule 30-min 1:1s with each engineer. Prepare structured feedback template beforehand.",
        "priority": "medium",
        "deadline": "2026-06-27T17:00:00+00:00",
        "reminder_at": "2026-06-25T09:00:00+00:00",
        "status": "open",
    },
    {
        "id": "00000000-seed-0012-0000-000000000019",
        "email_message_id": "seed-msg-019",
        "title": "Renew SSL certificate for api.agentmail.io",
        "description": "Certificate expires June 28. Renew via Let's Encrypt and update Nginx config.",
        "priority": "high",
        "deadline": "2026-06-26T12:00:00+00:00",
        "reminder_at": "2026-06-25T08:00:00+00:00",
        "status": "open",
    },
]

_SEED_EVENTS = [
    {
        "id": "00000000-seed-0003-0000-000000000003",
        "email_message_id": "seed-msg-003",
        "title": "Weekly team standup",
        "event_datetime": "2026-06-16T09:00:00+00:00",
        "participants": json.dumps(["alice@example.com", "bob@example.com"]),
        "location": "Google Meet",
        "status": "scheduled",
    },
    {
        "id": "00000000-seed-0004-0000-000000000004",
        "email_message_id": "seed-msg-004",
        "title": "Product roadmap review",
        "event_datetime": "2026-06-18T14:00:00+00:00",
        "participants": json.dumps(["cto@example.com", "pm@example.com"]),
        "location": "Conference Room B",
        "status": "scheduled",
    },
    {
        "id": "00000000-seed-0005-0000-000000000020",
        "email_message_id": "seed-msg-020",
        "title": "All-hands company meeting",
        "event_datetime": "2026-06-20T11:00:00+00:00",
        "participants": json.dumps(["all@company.com"]),
        "location": "Main Conference Hall",
        "status": "scheduled",
    },
    {
        "id": "00000000-seed-0006-0000-000000000021",
        "email_message_id": "seed-msg-021",
        "title": "Sprint planning — Q3 Sprint 1",
        "event_datetime": "2026-06-23T10:00:00+00:00",
        "participants": json.dumps(["alice@example.com", "bob@example.com", "carol@example.com", "david@example.com"]),
        "location": "Zoom",
        "status": "scheduled",
    },
    {
        "id": "00000000-seed-0007-0000-000000000022",
        "email_message_id": "seed-msg-022",
        "title": "1:1 with CTO",
        "event_datetime": "2026-06-13T15:00:00+00:00",
        "participants": json.dumps(["cto@example.com"]),
        "location": "CTO Office",
        "status": "scheduled",
    },
    {
        "id": "00000000-seed-0008-0000-000000000023",
        "email_message_id": "seed-msg-023",
        "title": "Client demo — Acme Corp",
        "event_datetime": "2026-06-17T16:00:00+00:00",
        "participants": json.dumps(["john.smith@acme.com", "jane.doe@acme.com", "sales@example.com"]),
        "location": "Google Meet",
        "status": "scheduled",
    },
    {
        "id": "00000000-seed-0009-0000-000000000024",
        "email_message_id": "seed-msg-024",
        "title": "Tech debt retrospective",
        "event_datetime": "2026-06-19T14:00:00+00:00",
        "participants": json.dumps(["alice@example.com", "bob@example.com", "carol@example.com"]),
        "location": "Conference Room A",
        "status": "scheduled",
    },
    {
        "id": "00000000-seed-0010-0000-000000000025",
        "email_message_id": "seed-msg-025",
        "title": "Security audit kick-off",
        "event_datetime": "2026-06-24T09:00:00+00:00",
        "participants": json.dumps(["security@vendor.com", "cto@example.com", "devops@example.com"]),
        "location": "Zoom",
        "status": "scheduled",
    },
    {
        "id": "00000000-seed-0011-0000-000000000026",
        "email_message_id": "seed-msg-026",
        "title": "Investor board meeting",
        "event_datetime": "2026-06-26T13:00:00+00:00",
        "participants": json.dumps(["sarah@sequoia.com", "mike@a16z.com", "ceo@example.com", "cfo@example.com"]),
        "location": "HQ Boardroom",
        "status": "scheduled",
    },
]


def seed_db(db_path: str | None = None) -> None:
    conn = get_connection(db_path)
    with conn:
        cur = conn.cursor()
        for t in _SEED_TASKS:
            cur.execute(
                """INSERT INTO tasks
                   (id, email_message_id, title, description, priority, deadline, reminder_at, status)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (id) DO NOTHING""",
                (
                    t["id"], t["email_message_id"], t["title"], t["description"],
                    t["priority"], t["deadline"], t["reminder_at"], t["status"],
                ),
            )
        for e in _SEED_EVENTS:
            cur.execute(
                """INSERT INTO calendar_events
                   (id, email_message_id, title, event_datetime, participants, location, status)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (id) DO NOTHING""",
                (
                    e["id"], e["email_message_id"], e["title"], e["event_datetime"],
                    e["participants"], e["location"], e["status"],
                ),
            )
    conn.close()


if __name__ == "__main__":
    seed_db()
    print("Database seeded.")
