# Pipeline Service

FastAPI service that processes incoming emails through a multi-stage LangGraph workflow, integrating Claude (Haiku + Sonnet), PostgreSQL, ChromaDB and Redis.

---

## Architecture

```
Redis stream (email:inbox)
        │
        ▼
  Stream Consumer
        │
        ▼
   LangGraph
        │
   [analyze]  ←── ORCHESTRATOR: Claude Haiku (+ 9 tools)
        │          classifies + plans {task?, calendar?, reply?}
        │          + summary weighted toward recent messages
        │
   risk==high?
     ├─ yes → [flag_suspicious] → END
     └─ no  → fan-out ONLY to the planned sub-agents (0, 1, 2 or 3):
                ┌──────────────┬──────────────┬──────────────────┐
                ▼              ▼              ▼
           [task_agent]  [calendar_agent]  [draft] ← Sonnet (+11 tools)
                └──────────────┴──────────────┘
                               │ (join)
                               ▼
                         [decide_hitl]
                          ├─ auto-approved → [act] → END
                          └─ otherwise ───→ [hitl] → [act] → END
                                              ▲
                                      Approval Poller
                                   (Redis approval:*)
```

---

## Processing flow

1. The **Gmail Poller** publishes an `EmailEvent` to the Redis stream `email:inbox`.
2. The **Stream Consumer** reads the message and starts a LangGraph thread with a unique `thread_id`.
3. The **analyze** node is the **orchestrator**: in a single LLM call it classifies (intent, risk, language), produces a **summary weighted toward the most recent messages** in the thread, and emits the **plan** — which sub-agents to run (`task.is_task`, `calendar.is_calendar`, `should_reply`).
4. If `risk_level == "high"` → the **flag_suspicious** node labels the mail in Gmail and stops.
5. Otherwise the orchestrator **fans out only to the planned sub-agents** (zero, one, two or all): **task_agent** and **calendar_agent** create tasks/events in PostgreSQL, **draft** generates the reply with Claude Sonnet (RAG via tools). They run in parallel and converge on `decide_hitl`. If the plan is empty, it goes straight to `decide_hitl` (the mail is still labelled/saved).
6. **decide_hitl** always requires human approval by default: the graph pauses at the **hitl** node and stores the payload in Redis (`approval:{thread_id}`). Set `HITL_AUTO_APPROVE=true` to re-enable auto-approval for trusted contacts with no risk.
7. The **Approval Poller** checks the `approval:*` keys every 2s; when it finds `status=approved` it resumes the graph.
8. The **act** node sends the reply via Gmail, updates ChromaDB, and closes the task if needed.

---

## LangGraph nodes

| Node | Description |
|------|-------------|
| `analyze` | **Orchestrator.** Triage with Claude Haiku: returns `AnalysisResult` with intent, risk, recency-weighted summary, task, calendar and `should_reply` (the plan). Fans out only to the selected sub-agents. |
| `flag_suspicious` | Applies the `AGENTMAIL/SUSPICIOUS` label and ends the graph. |
| `task_agent` | Creates a task in PostgreSQL. Runs only if the plan has `task.is_task == True`. |
| `calendar_agent` | Creates a calendar event in PostgreSQL. Runs only if the plan has `calendar.is_calendar == True`. |
| `draft` | Generates a reply draft with Claude Sonnet and RAG tools. Runs only if the plan has `should_reply == True`. |
| `decide_hitl` | Routes to HITL (always, by default). With `HITL_AUTO_APPROVE=true`: auto-approves trusted contact + no risk + non-suspicious intent. |
| `hitl` | Pauses the graph via `interrupt()` and waits for human approval. |
| `act` | Sends the reply, updates memory, closes the task. |

---

## REST API

### `GET /health`
Healthcheck. Returns `{"status": "ok", "service": "pipeline"}`.

### `GET /interrupts`
Lists all pending HITL interrupts (`approval:*` keys in Redis).

### `GET /interrupts/{thread_id}`
Detail of an interrupt: full payload with analysis, draft, RAG context.

### `POST /resume/{thread_id}`
Resumes the graph with the approval response.

```json
{
  "send": true,
  "draft": "Reply text to send",
  "task_approved": false
}
```

### `POST /reject/{thread_id}`
Discards the interrupt and removes the Redis key.

---

## File structure

```
pipeline/
├── main.py                 # FastAPI app, stream consumer, approval poller
├── graph.py                # LangGraph definition (AgentState + nodes + routing)
├── reminder.py             # Background thread for task reminders
├── utils.py                # Helper (extract_last_text)
├── logging_config.py       # Structlog with console/JSON output
├── nodes/
│   ├── analyzer.py         # analyze node – Claude Haiku with tool loop
│   ├── draft_agent.py      # draft node – Claude Sonnet with tool loop
│   ├── task_agent.py       # task_agent node – creates task in PostgreSQL
│   ├── calendar_agent.py   # calendar_agent node – creates event in PostgreSQL
│   └── act.py              # act node – sends mail, updates memory
├── memory/
│   ├── chroma_init.py      # ChromaDB client + 5 collections
│   ├── long_term.py        # ChromaDB CRUD (received, sent, resolved, facts, tasks)
│   ├── db_init.py          # PostgreSQL schema (tasks, calendar_events, audit_log, contacts)
│   ├── audit.py            # PostgreSQL wrappers for events, tasks, calendar, contacts
│   └── seed.py             # Initial seed of sample tasks and events
└── tools/
    ├── __init__.py          # ANALYZER_TOOLS and DRAFT_TOOLS
    ├── executor.py          # Tool dispatcher → ChromaDB / PostgreSQL
    ├── memory_tools.py      # Memory tool definitions (6 read + 2 write)
    └── db_tools.py          # Database tool definitions (3 read + 2 write)
```

---

## Tools available to the agents

### Analyzer (read-only, 9 tools)

| Tool | Description |
|------|-------------|
| `search_sent_emails` | Semantic search over sent emails |
| `get_contact_facts` | Stored facts about a contact |
| `search_resolved_threads` | Similar previously resolved threads |
| `check_contact_history` | Checks whether the contact has history |
| `search_received_emails` | Search over received emails |
| `get_thread_emails` | Emails from the same thread |
| `get_open_tasks` | Open tasks in PostgreSQL |
| `get_upcoming_events` | Upcoming calendar events |
| `get_contact_info` | Contact info from PostgreSQL |

### Draft Agent (all analyzer tools + 2 write)

| Tool | Description |
|------|-------------|
| `save_contact_fact` | Saves a fact about a contact in ChromaDB |
| `save_completed_task` | Archives a completed task in ChromaDB |

---

## Long-term memory (ChromaDB)

| Collection | Content |
|------------|---------|
| `received_emails` | Incoming emails indexed on arrival |
| `sent_emails` | Sent emails (for style/tone RAG) |
| `resolved_threads` | Received+reply pairs (for precedent RAG) |
| `facts` | Facts about contacts (preferences, role, constraints) |
| `completed_tasks` | Archived tasks |

Embedding: `all-MiniLM-L6-v2` computed client-side via SentenceTransformer (CPU or CUDA).

---

## Claude models used

| Node | Model | Max iterations |
|------|-------|----------------|
| `analyze` | `claude-haiku-4-5-20251001` | 5 |
| `draft` | `claude-sonnet-4-6` | 4 |

Both use retry with exponential backoff (5s → 10s → 20s) on rate limit.

---

## Environment variables

| Variable | Default | Description |
|----------|---------|-------------|
| `ANTHROPIC_API_KEY` | — | **Required.** Claude API key. |
| `DATABASE_URL` | `postgresql://agentmail:agentmail@postgres:5432/agentmail` | PostgreSQL connection |
| `REDIS_URL` | `redis://localhost:6379` | Redis (stream, checkpoint, approval) |
| `CHROMA_HOST` | `localhost` | ChromaDB host |
| `CHROMA_PORT` | `8000` | ChromaDB port |
| `EMBEDDING_MODEL` | `all-MiniLM-L6-v2` | SentenceTransformer model |
| `EMBEDDING_DEVICE` | auto-detect | `cpu` or `cuda` |
| `LOG_LEVEL` | `INFO` | Log verbosity |
| `LOG_FORMAT` | `console` | `console` or `json` |
| `GMAIL_USER` | — | Gmail account for reminders |
| `LANGCHAIN_API_KEY` | — | LangSmith tracing (optional) |

---

## Startup

```bash
uvicorn main:app --host 0.0.0.0 --port 8081
```

On startup the service:
1. Initializes the PostgreSQL schema
2. Seeds sample tasks/events
3. Auto-seeds ChromaDB from the Enron CSV if the collection has < 200 documents
4. Creates the Redis consumer group
5. Compiles the LangGraph graph with Redis checkpointing
6. Starts the threads: stream consumer, approval poller, reminder

---

## Main data schemas

### `AnalysisResult`

```python
summary: str          # weighted toward the most recent messages in the thread
intent: "action_required" | "fyi" | "calendar" | "task" | "spam" | "suspicious"
language: str
risk_level: "none" | "low" | "high"
risk_reason: str | None
task: TaskInfo        # is_task, title, priority, deadline, reminder_offset_hours
calendar: CalendarInfo  # is_calendar, event_title, event_datetime, participants
should_reply: bool    # plan: whether to generate a reply draft
reasoning: str | None
```

### `ApprovalResponse`

```python
send: bool           # Send the reply
draft: str           # Text (possibly edited by the user)
task_approved: bool  # Close the associated task
```

### `EmailEvent`

Published to the Redis stream `email:inbox`. Contains message_id, thread_id, subject, body, from, history and all fields of the original email.
