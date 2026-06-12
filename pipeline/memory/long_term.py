"""ChromaDB wrapper for long-term memory."""
import json
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "shared"))
from schemas.memory_schema import RagResult

from .chroma_init import get_chroma_client, get_collection


def _client():
    return get_chroma_client()


# ── Received emails ──────────────────────────────────────────────────────────

def add_received_email(
    message_id: str,
    thread_id: str,
    from_email: str,
    subject: str,
    body: str,
    summary: str,
    intent: str,
    risk_level: str,
    labels: list[str],
    received_at: str,
) -> None:
    col = get_collection("received_emails")
    doc = f"{subject}\n{summary}\n{body[:500]}"
    col.upsert(
        documents=[doc],
        ids=[message_id],
        metadatas=[{
            "message_id": message_id,
            "thread_id":  thread_id,
            "from_email": from_email,
            "subject":    subject,
            "summary":    summary,
            "intent":     intent,
            "risk_level": risk_level,
            "labels":     json.dumps(labels),  # ChromaDB does not support list fields
            "received_at": received_at,
            "has_reply":  "false",             # string: ChromaDB does not support bool fields
        }],
    )


def update_received_email_with_reply(message_id: str, reply_body: str) -> None:
    col = get_collection("received_emails")
    existing = col.get(ids=[message_id])
    if not existing["documents"]:
        return
    updated_doc = existing["documents"][0] + f"\n\nREPLY:\n{reply_body[:300]}"
    col.update(
        ids=[message_id],
        documents=[updated_doc],
        metadatas=[{**existing["metadatas"][0], "has_reply": "true"}],
    )


def get_thread_emails(thread_id: str, n: int = 20) -> list[dict]:
    col = get_collection("received_emails")
    if col.count() == 0:
        return []
    results = col.query(
        query_texts=[""],
        where={"thread_id": thread_id},
        n_results=min(n, col.count()),
    )
    return _zip_results(results)


def search_received_emails(
    query: str,
    from_email: str | None = None,
    n: int = 5,
) -> list[dict]:
    col = get_collection("received_emails")
    if col.count() == 0:
        return []
    where = {"from_email": from_email} if from_email else None
    try:
        results = col.query(
            query_texts=[query],
            n_results=min(n, col.count()),
            where=where,
        )
    except Exception:
        results = col.query(query_texts=[query], n_results=min(n, col.count()))
    return _zip_results(results)


# ── Sent emails ──────────────────────────────────────────────────────────────

def add_sent_email(
    message_id: str,
    body: str,
    to_email: str,
    subject: str,
    sent_at: str | None = None,
) -> None:
    col = get_collection("sent_emails")
    col.upsert(
        documents=[body],
        ids=[message_id],
        metadatas=[{
            "to":         to_email,
            "subject":    subject,
            "sent_at":    sent_at or datetime.now(timezone.utc).isoformat(),
            "message_id": message_id,
        }],
    )


def query_sent_emails(query: str, to_email: str | None = None, n: int = 3) -> list[dict]:
    """Retrieves the most similar sent emails (by style or contact)."""
    col = get_collection("sent_emails")
    where = {"to": to_email} if to_email else None
    try:
        results = col.query(
            query_texts=[query],
            n_results=min(n, col.count() or 1),
            where=where,
        )
    except Exception:
        results = col.query(query_texts=[query], n_results=min(n, col.count() or 1))
    return _zip_results(results)


# ── Resolved threads ─────────────────────────────────────────────────────────

def add_resolved_thread(
    thread_id: str,
    received_body: str,
    sent_body: str,
    from_email: str,
    subject: str,
) -> None:
    col = get_collection("resolved_threads")
    doc = f"RECEIVED EMAIL:\n{received_body}\n\nSENT REPLY:\n{sent_body}"
    col.upsert(
        documents=[doc],
        ids=[thread_id],
        metadatas=[{
            "thread_id":  thread_id,
            "from":       from_email,
            "subject":    subject,
            "closed_at":  datetime.now(timezone.utc).isoformat(),
        }],
    )


def query_resolved_threads(query: str, n: int = 3) -> list[dict]:
    col = get_collection("resolved_threads")
    if col.count() == 0:
        return []
    results = col.query(query_texts=[query], n_results=min(n, col.count()))
    return _zip_results(results)


# ── Facts ────────────────────────────────────────────────────────────────────

def add_fact(fact: str, contact_email: str, fact_type: str = "general", source_message_id: str = "") -> None:
    col = get_collection("facts")
    # deterministic ID: one profile-fact per contact email
    doc_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"fact:{fact_type}:{contact_email}"))
    col.upsert(
        documents=[fact],
        ids=[doc_id],
        metadatas=[{
            "contact_email":     contact_email,
            "fact_type":         fact_type,
            "source_message_id": source_message_id,
        }],
    )


def query_facts(query: str, contact_email: str | None = None, n: int = 3) -> list[dict]:
    col = get_collection("facts")
    if col.count() == 0:
        return []
    where = {"contact_email": contact_email} if contact_email else None
    try:
        results = col.query(
            query_texts=[query],
            n_results=min(n, col.count()),
            where=where,
        )
    except Exception:
        results = col.query(query_texts=[query], n_results=min(n, col.count()))
    return _zip_results(results)


# ── Completed tasks ──────────────────────────────────────────────────────────

def add_completed_task(task_description: str, priority: str, source_message_id: str) -> None:
    col = get_collection("completed_tasks")
    col.add(
        documents=[task_description],
        ids=[str(uuid.uuid4())],
        metadatas=[{
            "priority":          priority,
            "closed_at":         datetime.now(timezone.utc).isoformat(),
            "source_message_id": source_message_id,
        }],
    )


# ── Utility ──────────────────────────────────────────────────────────────────

def _zip_results(results: dict) -> list[dict]:
    """Zips ChromaDB query results into validated RagResult dicts."""
    docs      = results.get("documents", [[]])[0]
    metas     = results.get("metadatas", [[]])[0]
    distances = results.get("distances", [[]])[0]
    return [
        RagResult(document=d, metadata=m, distance=dist).model_dump()
        for d, m, dist in zip(docs, metas, distances)
    ]
