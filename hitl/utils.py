"""Shared helpers for all AgentMail HITL pages."""
import json
import os
import sys
from pathlib import Path

import redis
import streamlit as st
from dotenv import load_dotenv

root = Path(__file__).parent.parent
load_dotenv(root / ".env", override=True)
sys.path.insert(0, str(root / "shared"))
sys.path.insert(0, str(root / "pipeline"))

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")

try:
    from memory.db_init import init_db as _init_db
    _init_db()
except Exception:
    pass


@st.cache_resource
def get_redis() -> redis.Redis:
    return redis.from_url(REDIS_URL, decode_responses=True)


def get_pending_approvals(r: redis.Redis) -> list[dict]:
    keys = r.keys("approval:*")
    pending = []
    for key in keys:
        data = r.hgetall(key)
        if data.get("status") == "pending":
            try:
                data["_key"] = key
                data["interrupt_payload"] = json.loads(data.get("interrupt_payload", "{}"))
                pending.append(data)
            except Exception:
                pass
    return pending


def submit_approval(r: redis.Redis, key: str, send: bool, draft: str, task_approved: bool) -> None:
    from schemas.hitl_schema import ApprovalResponse
    approval = ApprovalResponse(send=send, draft=draft, task_approved=task_approved)
    r.hset(key, mapping={"status": "approved", "approval_response": approval.model_dump_json()})


def submit_reject(r: redis.Redis, key: str) -> None:
    r.hset(key, "status", "rejected")
