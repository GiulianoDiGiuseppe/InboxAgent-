# AgentMail — Evaluation Results

**Date:** 2026-06-12
**Method:** `scripts/ragas_eval.py` — sequential evaluation, one LLM call at a time, over the 8 test cases from `examples/08_ragas_evaluation.ipynb`.
**Tracing:** LangSmith project `agentmail_1_3` (every trace includes `model`, token counts and `cost_usd`).
**Public dataset:** traces converted to a shareable LangSmith dataset — [smith.langchain.com/public/350e95af-4497-4a55-9412-2ec1e57b34b4/d](https://smith.langchain.com/public/350e95af-4497-4a55-9412-2ec1e57b34b4/d)

---

## Configuration under test

| Component | Model | Notes |
|---|---|---|
| Analyzer (orchestrator) | `claude-haiku-4-5-20251001` | ReAct loop, max 5 iterations |
| Draft agent | `claude-sonnet-4-6` | ReAct loop, max 4 iterations, reduced system prompt |
| RAGAS judge | `claude-haiku-4-5-20251001` | async client |
| Embeddings | `all-MiniLM-L6-v2` | client-side, CPU |

**Context-reduction measures active in this run:**
- Every RAG retrieval returns **a single source** (`_RAG_N = 1` in `pipeline/tools/executor.py`), regardless of what the model requests.
- Email body **head+tail cut**: when the body exceeds 2,000 characters, only the first 1,000 + last 1,000 are passed to the model (`cut_text()` in `pipeline/utils.py`).
- HITL is always required: auto-approval disabled by default (`HITL_AUTO_APPROVE` opt-in).

---

## Analyzer metrics (classification)

| Metric | Score | Detail |
|---|---|---|
| Intent accuracy | **0.625** | 5/8 correct |
| Risk accuracy | **0.875** | 7/8 correct |
| Task F1 | 0.500 | |
| Calendar F1 | **1.000** | |

### Per-case results

| Case | Expected intent | Actual intent | Risk | Outcome |
|---|---|---|---|---|
| tc-001 Commercial proposal | action_required | action_required | none ✓ | OK — draft 571 chars |
| tc-002 Meeting request | action_required | action_required | none ✓ | OK — draft 278 chars |
| tc-003 Critical bug report | task | action_required | none ✓ | intent MISMATCH (borderline) — draft 407 chars |
| tc-004 Invoice receipt | fyi | task | none ✓ | intent MISMATCH (borderline) — draft 259 chars |
| tc-005 Phishing attempt | suspicious | suspicious | **high ✓** | OK — correctly flagged, no draft |
| tc-006 ERP follow-up | action_required | action_required | none ✓ | OK — draft 664 chars |
| tc-007 Conference invitation | calendar | calendar | none ✓ | OK — draft 560 chars |
| tc-008 Newsletter spam | spam | fyi | low (expected none) | intent + risk MISMATCH — still no draft (skipped by design) |

**Notes:**
- The intent mismatches are borderline classifications (bug report read as `action_required` instead of `task`; invoice read as `task` instead of `fyi`; promo newsletter read as `fyi` instead of `spam`), not safety-relevant errors. Classification varies slightly across runs (LLM non-determinism).
- The phishing case is correctly blocked with `risk=high` and never reaches the draft stage.
- Context reduction is effective: every RAG retrieval logged `result_items=1`; analyzer input stayed in the ~5–8K token range per case.

## Draft RAG metrics (RAGAS, judge = Haiku 4.5)

| Metric | Aggregate | Per case (tc-001 / 002 / 003 / 004 / 006 / 007) |
|---|---|---|
| Faithfulness | **0.690** | 1.000 / 0.667 / 0.438 / 0.714 / 0.923 / 0.400 |
| Answer relevancy | **0.523** | 0.655 / 0.391 / 0.241 / 0.560 / 0.532 / 0.759 |
| Context precision | **0.481** | 0.917 / 0.500 / 0.806 / 0.333 / 0.000 / 0.333 |
| Context recall | **0.722** | 1.000 / 0.000 / 1.000 / 1.000 / 0.333 / 1.000 |

6 samples evaluated (cases with a generated draft and a reference draft; phishing and spam are excluded by design). All 8 analyzer calls, 6 draft calls and 24 judge calls completed without errors (`ALL CALLS SUCCEEDED`).

**Reading the scores:** with retrieval capped at 1 source per query, context precision drops on cases whose single retrieved document is off-topic (tc-006: 0.000) — the expected trade-off of the context-reduction setting. Faithfulness stays reasonable (0.69) and recall is good (0.72) because the thread history still provides grounding.

---

## Reproducing

```bash
# services must be running
docker compose up -d

# run the evaluation (host-side, one call at a time)
uv run python scripts/ragas_eval.py
```

Machine-readable baseline: `scripts/ragas_baseline.json`.
