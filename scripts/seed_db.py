"""
Populates PostgreSQL, ChromaDB and Redis with realistic mock data for development and testing.
Mock emails follow the Enron dataset schema:
    Date, From, To, Subject, X-From, X-To, X-cc, X-bcc,
    X-Folder, X-Origin, X-FileName, content, user

Usage:
    python scripts/seed_db.py
"""
import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv

root = Path(__file__).parent.parent
load_dotenv(root / ".env", override=True)
sys.path.insert(0, str(root / "pipeline"))
sys.path.insert(0, str(root / "shared"))

import redis
import chromadb
from memory.db_init import init_db, get_connection
from memory.chroma_init import init_collections, get_chroma_client

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")


# ── PostgreSQL seed ───────────────────────────────────────────────────────────

def seed_postgres():
    init_db()
    conn = get_connection()

    now = datetime.now(timezone.utc)

    tasks = [
        {
            "id": str(uuid.uuid4()),
            "email_message_id": "msg-seed-001",
            "title": "Reply to Johnson's commercial proposal",
            "description": "Ken Johnson sent a commercial proposal for ERP software. Evaluate and reply by Friday.",
            "priority": "high",
            "deadline": (now + timedelta(days=3)).isoformat(),
            "reminder_at": (now + timedelta(days=2)).isoformat(),
            "status": "open",
        },
        {
            "id": str(uuid.uuid4()),
            "email_message_id": "msg-seed-002",
            "title": "Prepare Q3 trading summary presentation",
            "description": "Louise Kay requested a Q3 trading results presentation for the end-of-month all-hands.",
            "priority": "medium",
            "deadline": (now + timedelta(days=14)).isoformat(),
            "reminder_at": (now + timedelta(days=12)).isoformat(),
            "status": "open",
        },
        {
            "id": str(uuid.uuid4()),
            "email_message_id": "msg-seed-003",
            "title": "Update gas scheduling API documentation",
            "description": "The West Desk team reported that the scheduling API docs are outdated.",
            "priority": "low",
            "deadline": (now + timedelta(days=30)).isoformat(),
            "reminder_at": (now + timedelta(days=28)).isoformat(),
            "status": "open",
        },
        {
            "id": str(uuid.uuid4()),
            "email_message_id": "msg-seed-004",
            "title": "Review counterparty credit agreement",
            "description": "Legal sent the updated counterparty credit agreement. Review and sign before Monday.",
            "priority": "high",
            "deadline": (now + timedelta(days=5)).isoformat(),
            "reminder_at": (now + timedelta(days=4)).isoformat(),
            "status": "open",
        },
        {
            "id": str(uuid.uuid4()),
            "email_message_id": "msg-seed-005",
            "title": "Schedule onboarding for new trader",
            "description": "HR confirmed new associate trader starts Monday. Arrange system access and desk orientation.",
            "priority": "medium",
            "deadline": (now + timedelta(days=7)).isoformat(),
            "reminder_at": (now + timedelta(days=6)).isoformat(),
            "status": "open",
        },
        {
            "id": str(uuid.uuid4()),
            "email_message_id": "msg-seed-006",
            "title": "Send monthly P&L report to Risk Management",
            "description": "Risk Management needs the monthly P&L by end of month. Pull data from SITARA.",
            "priority": "medium",
            "deadline": (now + timedelta(days=10)).isoformat(),
            "reminder_at": (now + timedelta(days=8)).isoformat(),
            "status": "open",
        },
        {
            "id": str(uuid.uuid4()),
            "email_message_id": "msg-seed-007",
            "title": "Fix critical bug in gas nomination system",
            "description": "Trader reported nominations failing for volumes above 500 MMBtu. Reproduce and fix.",
            "priority": "high",
            "deadline": (now + timedelta(days=1)).isoformat(),
            "reminder_at": (now + timedelta(hours=12)).isoformat(),
            "status": "open",
        },
        {
            "id": str(uuid.uuid4()),
            "email_message_id": "msg-seed-008",
            "title": "Renew FERC market-based rate authorization",
            "description": "Authorization expires in 3 weeks. File renewal with FERC to avoid trading restrictions.",
            "priority": "low",
            "deadline": (now + timedelta(days=21)).isoformat(),
            "reminder_at": (now + timedelta(days=18)).isoformat(),
            "status": "open",
        },
        {
            "id": str(uuid.uuid4()),
            "email_message_id": "msg-seed-009",
            "title": "Respond to partnership inquiry from PowerGen Inc.",
            "description": "PowerGen reached out about a potential power supply agreement. Evaluate and reply.",
            "priority": "medium",
            "deadline": (now + timedelta(days=6)).isoformat(),
            "reminder_at": (now + timedelta(days=5)).isoformat(),
            "status": "open",
        },
        {
            "id": str(uuid.uuid4()),
            "email_message_id": "msg-seed-010",
            "title": "Migrate deal capture system to new server",
            "description": "IT requested migration before the stress test scheduled next week.",
            "priority": "high",
            "deadline": (now + timedelta(days=4)).isoformat(),
            "reminder_at": (now + timedelta(days=3)).isoformat(),
            "status": "open",
        },
    ]

    audit_events = [
        ("received",     "msg-seed-001", "thread-001", json.dumps({"subject": "Commercial proposal Q3 2001"})),
        ("classified",   "msg-seed-001", "thread-001", json.dumps({"intent": "task", "priority": "high"})),
        ("drafted",      "msg-seed-001", "thread-001", json.dumps({"draft_len": 145})),
        ("received",     "msg-seed-002", "thread-002", json.dumps({"subject": "Q3 trading summary presentation"})),
        ("task_created", "msg-seed-003", "thread-003", json.dumps({"task_id": tasks[2]["id"]})),
    ]

    contacts = [
        (
            "k.johnson@enron.com",
            "Ken Johnson",
            json.dumps(["Head of West Power Desk", "Prefers concise replies under 150 words"]),
        ),
        (
            "louise.kay@enron.com",
            "Louise Kay",
            json.dumps(["Q3 project lead", "Always wants a structured agenda attached to replies"]),
        ),
        (
            "jeff.dasovich@enron.com",
            "Jeff Dasovich",
            json.dumps(["Government Affairs Director", "Technical and regulatory language is expected"]),
        ),
        (
            "sara.shackleton@enron.com",
            "Sara Shackleton",
            json.dumps(["Legal Counsel", "Prefers bullet-point summaries for contract reviews"]),
        ),
        (
            "hr@enron.com",
            "Enron HR",
            json.dumps(["Internal HR team", "Always sends formal documents requiring a signed confirmation"]),
        ),
    ]

    with conn:
        cur = conn.cursor()

        cur.executemany(
            """INSERT INTO tasks
               (id, email_message_id, title, description, priority, deadline, reminder_at, status)
               VALUES (%(id)s, %(email_message_id)s, %(title)s, %(description)s,
                       %(priority)s, %(deadline)s, %(reminder_at)s, %(status)s)
               ON CONFLICT (id) DO NOTHING""",
            tasks,
        )

        cur.executemany(
            "INSERT INTO audit_log (event_type, message_id, thread_id, payload) VALUES (%s, %s, %s, %s)",
            audit_events,
        )

        cur.executemany(
            """INSERT INTO contacts (email, name, facts)
               VALUES (%s, %s, %s)
               ON CONFLICT (email) DO UPDATE SET
                 name = EXCLUDED.name,
                 facts = EXCLUDED.facts,
                 updated_at = NOW()""",
            contacts,
        )

    conn.close()
    print(f"PostgreSQL: {len(tasks)} tasks, {len(audit_events)} audit log entries, {len(contacts)} contacts")


# ── ChromaDB seed ─────────────────────────────────────────────────────────────

def seed_chroma():
    client = get_chroma_client()
    cols = init_collections(client)

    cols["sent_emails"].add(
        documents=[
            "Ken, thank you for the proposal. I have reviewed the ERP pricing and will respond with our evaluation by Friday. Please send the technical specifications when you have a chance. Best regards.",
            "Louise, confirming attendance at Thursday's all-hands. I will prepare slides covering Q3 natural gas volumes and mark-to-market positions. See you then.",
            "Hi Jeff, I saw your note regarding the FERC filing. I will action the regulatory update as soon as the draft is cleared by legal. Thanks for the heads-up.",
            "Sara, great work on the counterparty agreement. I have approved the redline version. Please make sure the netting provisions are updated before we circulate to counsel.",
            "Good morning team, please find attached the monthly P&L report with SITARA data through June 30. I am available for any questions on the variance analysis.",
            "Hi Louise, I reviewed the spec document and added comments in tracked changes. The main open item is section 4 on gas storage optionality — let's align on the call tomorrow.",
            "Team, the deal capture system migration is complete. All positions are reconciled and live. Let me know immediately if any discrepancies appear.",
            "Dear HR, signed employment agreement is attached as requested. Please confirm receipt and arrange system access for the new associate. Best.",
            "Hi PowerGen team, thank you for reaching out regarding the supply agreement. I have reviewed the term sheet and am open to a call next week to discuss structure. Best regards.",
            "Jeff, the FERC market-based rate renewal has been filed and the confirmation number is attached. No further action required from your side.",
        ],
        ids=[f"sent-{i}" for i in range(10)],
        metadatas=[
            {"to": "k.johnson@enron.com",       "subject": "Re: Commercial proposal Q3 2001",    "sent_at": "2001-09-15", "message_id": "sent-0"},
            {"to": "louise.kay@enron.com",       "subject": "Re: Q3 all-hands agenda",            "sent_at": "2001-09-20", "message_id": "sent-1"},
            {"to": "jeff.dasovich@enron.com",    "subject": "Re: FERC regulatory update",         "sent_at": "2001-09-22", "message_id": "sent-2"},
            {"to": "sara.shackleton@enron.com",  "subject": "Re: Counterparty agreement redline", "sent_at": "2001-09-28", "message_id": "sent-3"},
            {"to": "trading-desk@enron.com",     "subject": "June P&L monthly report",            "sent_at": "2001-10-01", "message_id": "sent-4"},
            {"to": "louise.kay@enron.com",       "subject": "Re: Gas storage spec review",        "sent_at": "2001-10-02", "message_id": "sent-5"},
            {"to": "it@enron.com",               "subject": "Re: Deal capture migration",         "sent_at": "2001-10-03", "message_id": "sent-6"},
            {"to": "hr@enron.com",               "subject": "Re: Employment agreement",           "sent_at": "2001-10-04", "message_id": "sent-7"},
            {"to": "contact@powergen.com",       "subject": "Re: Power supply partnership",       "sent_at": "2001-10-05", "message_id": "sent-8"},
            {"to": "jeff.dasovich@enron.com",    "subject": "FERC renewal filed",                 "sent_at": "2001-10-06", "message_id": "sent-9"},
        ],
    )

    cols["resolved_threads"].add(
        documents=[
            "RECEIVED EMAIL:\nFrom: k.johnson@enron.com | Subject: Commercial proposal Q3 2001\nKen sent an ERP proposal for $1.2M annual. Asked for a meeting to discuss terms.\n\nSENT REPLY:\nThank you Ken, I reviewed the proposal. Interested in scheduling a discovery call. Will send a counter-proposal by Friday.",
            "RECEIVED EMAIL:\nFrom: louise.kay@enron.com | Subject: Q3 trading results alignment\nLouise requested updated gas volume and mark-to-market numbers for the all-hands deck.\n\nSENT REPLY:\nSent Q3 summary with SITARA data. All volumes and P&L figures confirmed. Deck shared via email.",
            "RECEIVED EMAIL:\nFrom: hr@enron.com | Subject: Employment agreement for signature\nHR sent updated employment agreement for new associate hire. Requires signature.\n\nSENT REPLY:\nSigned agreement returned as PDF attachment. Confirmed receipt and requested system access setup.",
            "RECEIVED EMAIL:\nFrom: jeff.dasovich@enron.com | Subject: PR review for gas scheduling module\nJeff asked for a code review on the gas nomination scheduler before production push.\n\nSENT REPLY:\nReviewed and approved with minor comments on error handling. Confirmed merge once unit tests pass.",
            "RECEIVED EMAIL:\nFrom: sara.shackleton@enron.com | Subject: Feedback on counterparty spec\nSara requested feedback on the netting and termination provisions in the draft ISDA.\n\nSENT REPLY:\nSent detailed redline with 3 open questions on close-out netting. Scheduled a call to resolve.",
            "RECEIVED EMAIL:\nFrom: it@enron.com | Subject: Scheduled maintenance — SITARA downtime\nIT advised SITARA will be offline Saturday 02:00-04:00 CST for patching.\n\nSENT REPLY:\nAcknowledged. Coordinated with trading desk to avoid late nominations during the window.",
            "RECEIVED EMAIL:\nFrom: newsletter@energyupdates.com | Subject: Energy market updates — October 2001\nMonthly market newsletter with power and gas price summaries.\n\nSENT REPLY:\nNo reply needed. Filed to newsletter folder.",
            "RECEIVED EMAIL:\nFrom: it@enron.com | Subject: Server capacity alert — ETRM system\nCPU utilization exceeded 85% on ETRM prod node during end-of-day curve loading.\n\nSENT REPLY:\nScaling handled. Root cause was unoptimized curve query. Fixed and redeployed within 2 hours.",
            "RECEIVED EMAIL:\nFrom: finance@enron.com | Subject: Invoice approval — vendor IT services\nFinance requested approval of invoice INV-2001-388 for $28,500 IT services.\n\nSENT REPLY:\nApproved and forwarded to Accounts Payable with PO reference.",
            "RECEIVED EMAIL:\nFrom: contact@powergen.com | Subject: Power supply partnership inquiry\nPowerGen interested in structured supply agreement for 200 MW baseload capacity.\n\nSENT REPLY:\nScheduled discovery call for next Tuesday. Shared our standard term sheet for review.",
            "RECEIVED EMAIL:\nFrom: client@westerngas.com | Subject: Transport contract renewal\nContract up for renewal next month. Client requested updated tariff schedule.\n\nSENT REPLY:\nSent updated tariff schedule and revised terms for the 12-month renewal.",
            "RECEIVED EMAIL:\nFrom: k.johnson@enron.com | Subject: Follow-up on ERP proposal\nKen followed up asking if we had reviewed the proposal and were ready to proceed.\n\nSENT REPLY:\nConfirmed we are moving forward. Sent counter-proposal with revised pricing and implementation timeline.",
            "RECEIVED EMAIL:\nFrom: louise.kay@enron.com | Subject: Deck feedback — Q3 slides\nLouise provided feedback on slides: good overall, requested minor adjustments to volume chart.\n\nSENT REPLY:\nUpdated slides and sent final version. Confirmed for the all-hands presentation.",
            "RECEIVED EMAIL:\nFrom: jeff.dasovich@enron.com | Subject: ETRM deployment failure on staging\nDeployment failed on staging. Logs attached showing config mismatch.\n\nSENT REPLY:\nFixed environment config issue. Redeployed successfully. Staging is green.",
            "RECEIVED EMAIL:\nFrom: security@enron.com | Subject: Q3 security audit findings\nQuarterly security audit completed. Report attached with 4 medium findings.\n\nSENT REPLY:\nAcknowledged all findings. Remediation plan shared with 30-day target dates.",
            "RECEIVED EMAIL:\nFrom: hr@enron.com | Subject: Annual performance review schedule\nAnnual reviews begin November 1. Manager prep sessions scheduled.\n\nSENT REPLY:\nConfirmed availability for all scheduled review slots. Prepared self-assessment for submission.",
            "RECEIVED EMAIL:\nFrom: partner@marketingagency.com | Subject: October campaign results\nOctober campaign delivered 340 leads. Report and budget proposal for next quarter attached.\n\nSENT REPLY:\nReviewed results. Approved Q4 budget. Requested focus on wholesale energy segment.",
            "RECEIVED EMAIL:\nFrom: client@westerngas.com | Subject: Bulk data export request\nClient requested bulk CSV export of transaction history for their audit.\n\nSENT REPLY:\nExported and delivered transaction history CSV. Noted this as a recurring requirement for the roadmap.",
            "RECEIVED EMAIL:\nFrom: it@enron.com | Subject: Monthly backup verification complete\nBackup check passed for all ETRM and deal capture systems.\n\nSENT REPLY:\nConfirmed. All systems backed up and verified. No action required.",
            "RECEIVED EMAIL:\nFrom: finance@enron.com | Subject: Q2 expense report reminder\nQ2 expense reports due by June 30. Submit via Concur.\n\nSENT REPLY:\nSubmitted Q2 expense report totaling $3,840. Confirmation number attached.",
        ],
        ids=[f"thread-{i}" for i in range(20)],
        metadatas=[
            {"thread_id": "thread-001", "from": "k.johnson@enron.com",      "subject": "Commercial proposal Q3 2001",    "closed_at": "2001-09-16"},
            {"thread_id": "thread-002", "from": "louise.kay@enron.com",      "subject": "Q3 trading results alignment",   "closed_at": "2001-09-21"},
            {"thread_id": "thread-003", "from": "hr@enron.com",              "subject": "Employment agreement signature", "closed_at": "2001-09-23"},
            {"thread_id": "thread-004", "from": "jeff.dasovich@enron.com",   "subject": "PR review gas scheduler",        "closed_at": "2001-09-24"},
            {"thread_id": "thread-005", "from": "sara.shackleton@enron.com", "subject": "Counterparty spec feedback",     "closed_at": "2001-09-25"},
            {"thread_id": "thread-006", "from": "it@enron.com",              "subject": "SITARA scheduled maintenance",   "closed_at": "2001-09-26"},
            {"thread_id": "thread-007", "from": "newsletter@energyupdates.com", "subject": "Energy market updates Oct 2001", "closed_at": "2001-09-27"},
            {"thread_id": "thread-008", "from": "it@enron.com",              "subject": "ETRM CPU capacity alert",        "closed_at": "2001-09-28"},
            {"thread_id": "thread-009", "from": "finance@enron.com",         "subject": "Invoice approval IT services",   "closed_at": "2001-09-29"},
            {"thread_id": "thread-010", "from": "contact@powergen.com",      "subject": "Power supply partnership",       "closed_at": "2001-09-30"},
            {"thread_id": "thread-011", "from": "client@westerngas.com",     "subject": "Transport contract renewal",     "closed_at": "2001-10-01"},
            {"thread_id": "thread-012", "from": "k.johnson@enron.com",       "subject": "ERP proposal follow-up",         "closed_at": "2001-10-02"},
            {"thread_id": "thread-013", "from": "louise.kay@enron.com",      "subject": "Q3 deck slide feedback",         "closed_at": "2001-10-03"},
            {"thread_id": "thread-014", "from": "jeff.dasovich@enron.com",   "subject": "ETRM staging deployment failure","closed_at": "2001-10-04"},
            {"thread_id": "thread-015", "from": "security@enron.com",        "subject": "Q3 security audit findings",     "closed_at": "2001-10-05"},
            {"thread_id": "thread-016", "from": "hr@enron.com",              "subject": "Annual performance review",      "closed_at": "2001-10-06"},
            {"thread_id": "thread-017", "from": "partner@marketingagency.com","subject": "October campaign results",      "closed_at": "2001-10-07"},
            {"thread_id": "thread-018", "from": "client@westerngas.com",     "subject": "Bulk transaction data export",   "closed_at": "2001-10-08"},
            {"thread_id": "thread-019", "from": "it@enron.com",              "subject": "Monthly backup verification",    "closed_at": "2001-10-09"},
            {"thread_id": "thread-020", "from": "finance@enron.com",         "subject": "Q2 expense report reminder",     "closed_at": "2001-10-10"},
        ],
    )

    cols["facts"].add(
        documents=[
            "Ken Johnson is head of the West Power Desk at Enron. Prefers concise replies under 150 words.",
            "Louise Kay manages the Q3 energy trading project. Always wants a structured agenda attached to replies.",
            "Jeff Dasovich is Director of Government Affairs. Regulatory and technical language is appropriate.",
            "Enron's annual software budget for ETRM systems is approximately $2M according to IT procurement records.",
            "Louise Kay chairs the weekly trading desk sync every Thursday at 9 AM CST.",
            "Sara Shackleton is Legal Counsel for energy trading. Prefers bullet-point summaries for contract reviews.",
            "HR team always sends formal documents requiring a signed confirmation reply — never leave unacknowledged.",
            "PowerGen Inc. is exploring a 200 MW baseload supply arrangement — decision expected end of Q4 2001.",
            "Western Gas client holds a high-value long-term transport contract and expects same-day replies.",
            "Jeff Dasovich prefers async code reviews over meetings — leave detailed comments directly in the system.",
        ],
        ids=[f"fact-{i}" for i in range(10)],
        metadatas=[
            {"contact_email": "k.johnson@enron.com",       "fact_type": "profile",     "source_message_id": ""},
            {"contact_email": "louise.kay@enron.com",       "fact_type": "profile",     "source_message_id": ""},
            {"contact_email": "jeff.dasovich@enron.com",    "fact_type": "profile",     "source_message_id": ""},
            {"contact_email": "k.johnson@enron.com",        "fact_type": "budget",      "source_message_id": ""},
            {"contact_email": "louise.kay@enron.com",       "fact_type": "calendar",    "source_message_id": ""},
            {"contact_email": "sara.shackleton@enron.com",  "fact_type": "profile",     "source_message_id": ""},
            {"contact_email": "hr@enron.com",               "fact_type": "process",     "source_message_id": ""},
            {"contact_email": "contact@powergen.com",       "fact_type": "opportunity", "source_message_id": ""},
            {"contact_email": "client@westerngas.com",      "fact_type": "sla",         "source_message_id": ""},
            {"contact_email": "jeff.dasovich@enron.com",    "fact_type": "preference",  "source_message_id": ""},
        ],
    )

    cols["completed_tasks"].add(
        documents=[
            "Completed task: Reply to Ken Johnson's RFQ for ETRM software upgrade. High priority. Deadline met.",
            "Completed task: Send April monthly P&L report to Risk Management team. Completed ahead of schedule.",
            "Completed task: Approve and forward invoice INV-2001-388 to Accounts Payable. Medium priority.",
            "Completed task: Review and sign HR employment agreement update for new associate hire. Same-day turnaround.",
            "Completed task: Investigate and fix ETRM staging deployment failure caused by config mismatch. Resolved in 2 hours.",
        ],
        ids=[f"task-{i}" for i in range(5)],
        metadatas=[
            {"priority": "high",   "closed_at": "2001-09-16", "source_message_id": "msg-004"},
            {"priority": "medium", "closed_at": "2001-10-01", "source_message_id": "msg-005"},
            {"priority": "medium", "closed_at": "2001-09-29", "source_message_id": "msg-006"},
            {"priority": "high",   "closed_at": "2001-09-23", "source_message_id": "msg-007"},
            {"priority": "high",   "closed_at": "2001-10-04", "source_message_id": "msg-008"},
        ],
    )

    for name, col in cols.items():
        print(f"ChromaDB: {name:<25} {col.count()} documents")


# ── Redis seed ────────────────────────────────────────────────────────────────

def seed_redis():
    r = redis.from_url(REDIS_URL, decode_responses=True)

    now = datetime.now(timezone.utc)

    # Mock events follow the EmailEvent schema including X-headers (Enron style)
    events = [
        {
            "event_id":   "seed-evt-001",
            "event_type": "new_thread",
            "message_id": "msg-seed-001",
            "thread_id":  "thread-seed-001",
            "received_at": (now - timedelta(hours=5)).isoformat(),
            "subject":    "Commercial proposal Q3 2001 — ERP software",
            "from":       json.dumps({"name": "Ken Johnson", "email": "k.johnson@enron.com"}),
            "body_plain": "Hi, I am forwarding our updated commercial proposal for the ERP software upgrade. The all-in price is $1.2M per year including support. Please let me know if you would like to schedule a call to discuss. Best, Ken",
            "snippet":    "Forwarding our updated commercial proposal for the ERP upgrade...",
            "x_from":     "Ken Johnson",
            "x_to":       "Jeffrey Skilling",
            "x_folder":   "\\Johnson-K\\Inbox",
            "x_origin":   "Johnson-K",
            "x_filename": "johnson-k_inbox.pst",
            "user":       "kjohnson",
        },
        {
            "event_id":   "seed-evt-002",
            "event_type": "new_message",
            "message_id": "msg-seed-002",
            "thread_id":  "thread-seed-002",
            "received_at": (now - timedelta(hours=4)).isoformat(),
            "subject":    "Q3 trading summary — all-hands Thursday",
            "from":       json.dumps({"name": "Louise Kay", "email": "louise.kay@enron.com"}),
            "body_plain": "Hi, can you prepare a Q3 trading summary for Thursday's all-hands? I need natural gas volumes, power dispatch figures, and mark-to-market P&L by 5 PM Wednesday. Thanks, Louise",
            "snippet":    "Please prepare Q3 trading summary for Thursday all-hands...",
            "x_from":     "Louise Kay",
            "x_to":       "Trading Desk",
            "x_folder":   "\\Kay-L\\Sent Items",
            "x_origin":   "Kay-L",
            "x_filename": "kay-l_sent.pst",
            "user":       "lkay",
        },
        {
            "event_id":   "seed-evt-003",
            "event_type": "new_thread",
            "message_id": "msg-seed-003",
            "thread_id":  "thread-seed-003",
            "received_at": (now - timedelta(hours=3)).isoformat(),
            "subject":    "Counterparty credit agreement — review needed by Friday",
            "from":       json.dumps({"name": "Sara Shackleton", "email": "sara.shackleton@enron.com"}),
            "body_plain": "Hi, please review the attached counterparty credit agreement and send your comments by Friday June 14. Pay particular attention to the close-out netting provisions in Section 7. High priority. Thanks, Sara",
            "snippet":    "Please review the counterparty credit agreement by Friday...",
            "x_from":     "Sara Shackleton",
            "x_to":       "Trading Legal Group",
            "x_folder":   "\\Shackleton-S\\Inbox",
            "x_origin":   "Shackleton-S",
            "x_filename": "shackleton-s_inbox.pst",
            "user":       "sshackleton",
        },
        {
            "event_id":   "seed-evt-004",
            "event_type": "new_thread",
            "message_id": "msg-seed-004",
            "thread_id":  "thread-seed-004",
            "received_at": (now - timedelta(hours=2)).isoformat(),
            "subject":    "Power supply partnership inquiry — 200 MW baseload",
            "from":       json.dumps({"name": "PowerGen Origination", "email": "contact@powergen.com"}),
            "body_plain": "Hello, we are exploring a long-term structured power supply arrangement. We are looking for 200 MW baseload capacity starting Q1 2002. Would you be available for a 30-minute call next week to discuss structure and pricing? Best regards, PowerGen Origination",
            "snippet":    "Exploring 200 MW baseload supply arrangement starting Q1 2002...",
            "x_from":     "PowerGen Origination",
            "x_to":       "Enron Power Trading",
            "x_folder":   "\\Dasovich-J\\Inbox",
            "x_origin":   "Dasovich-J",
            "x_filename": "dasovich-j_inbox.pst",
            "user":       "jdasovich",
        },
        {
            "event_id":   "seed-evt-005",
            "event_type": "new_thread",
            "message_id": "msg-seed-005",
            "thread_id":  "thread-seed-005",
            "received_at": (now - timedelta(hours=1)).isoformat(),
            "subject":    "Critical: gas nomination system failing for large volumes",
            "from":       json.dumps({"name": "Jeff Dasovich", "email": "jeff.dasovich@enron.com"}),
            "body_plain": "Hi, we have a critical issue: gas nominations are failing for volumes above 500 MMBtu. Traders on the West Desk are unable to submit end-of-day nominations. I have attached the system logs. This needs to be fixed immediately — we have delivery obligations at risk.",
            "snippet":    "Critical: gas nominations failing for volumes above 500 MMBtu...",
            "x_from":     "Jeff Dasovich",
            "x_to":       "IT Systems Support",
            "x_folder":   "\\Dasovich-J\\Sent Items",
            "x_origin":   "Dasovich-J",
            "x_filename": "dasovich-j_sent.pst",
            "user":       "jdasovich",
        },
    ]

    for evt in events:
        r.xadd("email:inbox", evt)

    r.sadd("poller:seen", *[e["message_id"] for e in events])
    r.set("poller:history_id", "100000")

    print(f"Redis: {len(events)} events in email:inbox")


# ── Main ──────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    print("Populating DB with Enron-style mock data...\n")
    seed_postgres()
    seed_chroma()
    seed_redis()
    print("\nSeed complete.")
