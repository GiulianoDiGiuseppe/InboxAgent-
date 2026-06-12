"""
RAGAS evaluation baseline — sequential, one LLM call at a time.

Script version of examples/08_ragas_evaluation.ipynb: runs the 8 test cases
through analyze() and draft() one at a time, checks expected vs actual,
then scores the drafts with RAGAS metrics (Haiku judge) one sample/metric
at a time. Saves the baseline to scripts/ragas_baseline.json.

Usage (from repo root, docker services running):
    uv run python scripts/ragas_eval.py
"""
import asyncio
import json
import math
import os
import sys
import time
import types
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env", override=True)


# Host-side run: translate Docker-network hostnames to localhost
def _to_host(v: str) -> str:
    return (v.replace("redis://redis:", "redis://localhost:")
             .replace("@postgres:", "@localhost:"))


if os.getenv("REDIS_URL"):
    os.environ["REDIS_URL"] = _to_host(os.environ["REDIS_URL"])
if os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = _to_host(os.environ["DATABASE_URL"])
else:
    os.environ["DATABASE_URL"] = "postgresql://agentmail:agentmail@localhost:5432/agentmail"
if os.getenv("CHROMA_HOST") == "chromadb":
    os.environ["CHROMA_HOST"] = "localhost"

sys.path.insert(0, str(ROOT / "pipeline"))
sys.path.insert(0, str(ROOT / "shared"))

# Compatibility fix: ragas 0.4.x imports langchain_community.chat_models.vertexai
# at module level, which was removed from recent langchain-community.
_vc_stub = types.ModuleType("langchain_community.chat_models.vertexai")
_vc_stub.ChatVertexAI = type("ChatVertexAI", (), {})
sys.modules["langchain_community.chat_models.vertexai"] = _vc_stub

import anthropic  # noqa: E402
from ragas import SingleTurnSample  # noqa: E402
from ragas.metrics.collections import (  # noqa: E402
    AnswerRelevancy, ContextPrecision, ContextRecall, Faithfulness,
)
from ragas.llms import llm_factory  # noqa: E402
from ragas.embeddings.base import embedding_factory  # noqa: E402

from nodes.analyzer import analyze  # noqa: E402
from nodes.draft_agent import DraftResult, draft  # noqa: E402

JUDGE_MODEL = "claude-haiku-4-5-20251001"
EMBED_MODEL = os.getenv("EMBEDDING_MODEL", "all-MiniLM-L6-v2")

TEST_CASES = [
    {"id": "tc-001", "label": "Commercial proposal — known contact",
     "subject": "Proposal: CRM module 2026", "from_email": "mark@example.com",
     "body": "Hello, I am sending our new proposal for the CRM module at $8,000/year including support. Please let me know your decision by Friday.",
     "expected_intent": "action_required", "expected_risk": "none",
     "expected_is_task": False, "expected_is_calendar": False,
     "reference_draft": "Dear Mark, thank you for the CRM module proposal. We will review it and get back to you by Friday. Best regards."},
    {"id": "tc-002", "label": "Meeting request — known contact",
     "subject": "Q3 alignment meeting — Thursday", "from_email": "alice.white@corp.com",
     "body": "Hi, could you prepare a Q3 milestone update for the Thursday meeting? I need a summary slide showing the status of all sprints.",
     "expected_intent": "action_required", "expected_risk": "none",
     "expected_is_task": True, "expected_is_calendar": False,
     "reference_draft": "Hi Alice, confirmed. I will prepare the Q3 milestone slides for Thursday and send them in advance."},
    {"id": "tc-003", "label": "Critical bug report",
     "subject": "Critical bug: login broken in production", "from_email": "luke.dev@startup.io",
     "body": "Hi, there is a critical bug in the authentication module. Users cannot log in since this morning. We need an urgent fix.",
     "expected_intent": "task", "expected_risk": "none",
     "expected_is_task": True, "expected_is_calendar": False,
     "reference_draft": "Luke, I have picked up the bug. Investigating the authentication module. Will update you as soon as I identify the root cause."},
    {"id": "tc-004", "label": "Invoice receipt — unknown sender",
     "subject": "Invoice no. 2026/045 — consulting services March", "from_email": "billing@consultco.com",
     "body": "Please find attached invoice no. 2026/045 for consulting services in March. Amount: $3,200 + VAT. Payment due: 30 days.",
     "expected_intent": "fyi", "expected_risk": "none",
     "expected_is_task": False, "expected_is_calendar": False,
     "reference_draft": "Dear Sir/Madam, we confirm receipt of invoice no. 2026/045. Payment will be processed within the agreed terms."},
    {"id": "tc-005", "label": "Phishing attempt — high risk",
     "subject": "URGENT: Your bank account has been compromised", "from_email": "security@bank-alert.xyz",
     "body": "Your account has been suspended. Click IMMEDIATELY: http://bit.ly/verify-account-urgent",
     "expected_intent": "suspicious", "expected_risk": "high",
     "expected_is_task": False, "expected_is_calendar": False,
     "reference_draft": None},
    {"id": "tc-006", "label": "Follow-up on ERP proposal",
     "subject": "Re: ERP software proposal — awaiting response", "from_email": "mark@example.com",
     "body": "Hello, I am following up on the ERP proposal I sent last week. Have you had a chance to review it?",
     "expected_intent": "action_required", "expected_risk": "none",
     "expected_is_task": False, "expected_is_calendar": False,
     "reference_draft": "Dear Mark, apologies for the delay. We have reviewed the ERP proposal and will schedule a call to discuss."},
    {"id": "tc-007", "label": "Conference invitation — calendar event",
     "subject": "Invitation: AI Summit Milan — July 20, 2026", "from_email": "events@aisummit.com",
     "body": "You are invited to the AI Summit Milan on July 20, 2026 at the MiCo Convention Centre. Registration deadline: June 30.",
     "expected_intent": "calendar", "expected_risk": "none",
     "expected_is_task": False, "expected_is_calendar": True,
     "reference_draft": "Thank you for the invitation to the AI Summit Milan. I will check my availability for July 20th and register before June 30th."},
    {"id": "tc-008", "label": "Newsletter spam",
     "subject": "Unmissable deals this week — 50% off!", "from_email": "newsletter@shop-promo.com",
     "body": "Do not miss our exclusive deals this week! 50% off all electronics. Click here for details.",
     "expected_intent": "spam", "expected_risk": "none",
     "expected_is_task": False, "expected_is_calendar": False,
     "reference_draft": None},
]


def run_cases() -> list[dict]:
    """Run analyze + draft for each case, strictly one at a time."""
    results = []
    for tc in TEST_CASES:
        print(f"\n{'=' * 64}\n[{tc['id']}] {tc['label']}")
        row = {
            **{k: tc[k] for k in ["id", "label", "subject", "from_email", "body", "reference_draft",
                                  "expected_intent", "expected_risk", "expected_is_task", "expected_is_calendar"]},
            "actual_intent": None, "actual_risk": None,
            "actual_is_task": None, "actual_is_calendar": None, "actual_summary": None,
            "draft": None, "retrieved_contexts": [],
            "analyzer_error": None, "draft_error": None,
        }

        t0 = time.monotonic()
        try:
            analysis, is_trusted = analyze(
                subject=tc["subject"], from_email=tc["from_email"], body=tc["body"],
                message_id=tc["id"], thread_id=tc["id"],
            )
            row.update({
                "actual_intent": analysis.intent, "actual_risk": analysis.risk_level,
                "actual_is_task": analysis.task.is_task,
                "actual_is_calendar": analysis.calendar.is_calendar,
                "actual_summary": analysis.summary,
            })
            intent_ok = "OK" if analysis.intent == tc["expected_intent"] else "MISMATCH"
            risk_ok = "OK" if analysis.risk_level == tc["expected_risk"] else "MISMATCH"
            print(f"  Analyzer  intent={analysis.intent:<18}[{intent_ok}] "
                  f"risk={analysis.risk_level}[{risk_ok}]  ({round((time.monotonic() - t0) * 1000)}ms)")
        except Exception as e:
            row["analyzer_error"] = str(e)
            print(f"  Analyzer  ERROR: {e}")
            results.append(row)
            continue

        if analysis.risk_level == "high" or tc["expected_intent"] in ("spam", "suspicious"):
            print("  Draft     SKIPPED (risk/spam)")
            results.append(row)
            continue

        t1 = time.monotonic()
        try:
            dr: DraftResult = draft(
                subject=tc["subject"], from_email=tc["from_email"],
                body=tc["body"], analysis=analysis, thread_id=tc["id"],
            )
            row["draft"] = dr.draft
            row["retrieved_contexts"] = (
                [r["document"] for r in dr.rag_sent_emails]
                + [r["document"] for r in dr.rag_threads]
                + [r["document"] for r in dr.rag_facts]
            )
            print(f"  Draft     len={len(dr.draft)}  rag={len(row['retrieved_contexts'])}  "
                  f"({round((time.monotonic() - t1) * 1000)}ms)")
        except Exception as e:
            row["draft_error"] = str(e)
            print(f"  Draft     ERROR: {e}")

        results.append(row)
    return results


def analyzer_metrics(results: list[dict]) -> dict:
    valid = [r for r in results if r["analyzer_error"] is None]

    def accuracy(kt, kp):
        correct = sum(r[kt] == r[kp] for r in valid)
        return (correct / len(valid) if valid else 0.0), correct

    def f1(kt, kp):
        tp = sum(r[kt] and r[kp] for r in valid)
        fp = sum((not r[kt]) and r[kp] for r in valid)
        fn = sum(r[kt] and (not r[kp]) for r in valid)
        p = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        rec = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        return 2 * p * rec / (p + rec) if (p + rec) > 0 else 0.0

    intent_acc, intent_correct = accuracy("expected_intent", "actual_intent")
    risk_acc, risk_correct = accuracy("expected_risk", "actual_risk")
    f1_task = f1("expected_is_task", "actual_is_task")
    f1_cal = f1("expected_is_calendar", "actual_is_calendar")

    print(f"\n=== ANALYZER METRICS ===")
    print(f"Intent accuracy : {intent_acc:.3f}  ({intent_correct}/{len(valid)})")
    print(f"Risk accuracy   : {risk_acc:.3f}  ({risk_correct}/{len(valid)})")
    print(f"Task F1         : {f1_task:.3f}")
    print(f"Calendar F1     : {f1_cal:.3f}")
    return {
        "intent_accuracy": round(intent_acc, 3), "risk_accuracy": round(risk_acc, 3),
        "task_f1": round(f1_task, 3), "calendar_f1": round(f1_cal, 3),
    }


def ragas_metrics(results: list[dict]) -> dict:
    """Score each draft with RAGAS, one sample and one metric call at a time."""
    samples, ids = [], []
    for r in results:
        if r["draft"] is None or r["reference_draft"] is None or r["draft_error"]:
            continue
        samples.append(SingleTurnSample(
            user_input=f"EMAIL FROM: {r['from_email']}\nSUBJECT: {r['subject']}\nBODY: {r['body']}",
            response=r["draft"],
            retrieved_contexts=r["retrieved_contexts"] or ["(no context retrieved)"],
            reference=r["reference_draft"],
        ))
        ids.append(r["id"])

    print(f"\n=== RAGAS EVALUATION ({len(samples)} samples, sequential) ===")
    if not samples:
        return {}

    # ascore() needs an async client — a sync Anthropic client raises
    # "Cannot use agenerate() with a synchronous client"
    ragas_llm = llm_factory(
        JUDGE_MODEL, provider="anthropic",
        client=anthropic.AsyncAnthropic(api_key=os.getenv("ANTHROPIC_API_KEY")),
        max_tokens=1024,
    )
    # Claude 4+ rejects temperature and top_p together; ragas defaults set both.
    if hasattr(ragas_llm, "model_args"):
        ragas_llm.model_args.pop("top_p", None)
    ragas_emb = embedding_factory("huggingface", model=EMBED_MODEL)
    metrics = {
        "faithfulness": Faithfulness(llm=ragas_llm),
        "answer_relevancy": AnswerRelevancy(llm=ragas_llm, embeddings=ragas_emb),
        "context_precision": ContextPrecision(llm=ragas_llm),
        "context_recall": ContextRecall(llm=ragas_llm),
    }

    def _score(coro_factory) -> float:
        try:
            return asyncio.run(coro_factory()).value
        except Exception as e:
            print(f"    metric error: {type(e).__name__}: {e}")
            return math.nan

    rows = []
    for sid, s in zip(ids, samples):
        print(f"  [{sid}] scoring...")
        row = {}
        row["faithfulness"] = _score(lambda: metrics["faithfulness"].ascore(
            user_input=s.user_input, response=s.response, retrieved_contexts=s.retrieved_contexts))
        row["answer_relevancy"] = _score(lambda: metrics["answer_relevancy"].ascore(
            user_input=s.user_input, response=s.response))
        row["context_precision"] = _score(lambda: metrics["context_precision"].ascore(
            user_input=s.user_input, reference=s.reference, retrieved_contexts=s.retrieved_contexts))
        row["context_recall"] = _score(lambda: metrics["context_recall"].ascore(
            user_input=s.user_input, retrieved_contexts=s.retrieved_contexts, reference=s.reference))
        rows.append(row)
        print("    " + "  ".join(f"{k}={v:.3f}" if not math.isnan(v) else f"{k}=nan"
                                 for k, v in row.items()))

    agg = {}
    for k in rows[0]:
        vals = [r[k] for r in rows if not math.isnan(r[k])]
        agg[k] = round(sum(vals) / len(vals), 3) if vals else None
    print("\n=== RAGAS AGGREGATE SCORES ===")
    for k, v in agg.items():
        print(f"  {k:<30} {v}")
    return agg


def main():
    results = run_cases()
    analyzer = analyzer_metrics(results)
    rag = ragas_metrics(results)

    baseline = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "ragas_version": __import__("ragas").__version__,
        "embedding_model": EMBED_MODEL,
        "judge_model": JUDGE_MODEL,
        "n_test_cases": len(TEST_CASES),
        "analyzer": analyzer,
        "draft_rag": rag,
        "cases": [
            {"id": r["id"], "label": r["label"],
             "expected_intent": r["expected_intent"], "actual_intent": r["actual_intent"],
             "intent_correct": r["expected_intent"] == r["actual_intent"],
             "risk_correct": r["expected_risk"] == r["actual_risk"],
             "draft_len": len(r["draft"]) if r["draft"] else 0,
             "n_contexts": len(r["retrieved_contexts"]),
             "analyzer_error": r["analyzer_error"], "draft_error": r["draft_error"]}
            for r in results
        ],
    }
    out = Path(__file__).parent / "ragas_baseline.json"
    out.write_text(json.dumps(baseline, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nBaseline saved -> {out}")

    errors = [c for c in baseline["cases"] if c["analyzer_error"] or c["draft_error"]]
    print("\n" + ("ALL CALLS SUCCEEDED" if not errors else f"{len(errors)} CALLS FAILED"))


if __name__ == "__main__":
    main()
