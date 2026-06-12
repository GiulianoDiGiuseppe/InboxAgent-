# AgentMail — Documentation

Agentic email assistant: it reads incoming Gmail messages, classifies them, drafts contextual replies with RAG, extracts tasks and calendar events, and routes **every** outgoing action through a human-approval dashboard before sending.

---

## 1. Project description

AgentMail is an email-management pipeline built on LLM agents orchestrated with **LangGraph**. The flow is fully end-to-end: from a real Gmail inbox, through an agent graph, to a human-approved and sent reply.

The system:

- **reads and routes emails** from Gmail via the History API (OAuth2, 30s polling);
- **classifies** each message by intent and risk level;
- **summarizes** conversation threads, weighting recent messages more heavily;
- **drafts contextual replies** with Claude, augmented via RAG from past emails, resolved threads, and contact facts;
- **extracts tasks** (priority, deadline, reminders) and **calendar events**;
- **always requires human approval** (Human-In-The-Loop) before any send;
- **persists memory** across sessions on three distinct storage layers.

Security is a first-class concern: high-risk emails (phishing, suspicious links, artificial urgency) are blocked and labelled, never reaching the draft stage.

---

## 2. Components and what they do

| Component | Technology | Port | Role |
|---|---|---|---|
| **Poller** | FastAPI + Gmail API v1 | 8080 | Polls the inbox every 30s via the History API; deduplicates with Redis; publishes `EmailEvent`s to the `email:inbox` stream |
| **Pipeline** | LangGraph + FastAPI | 8081 | Stateful agent graph; consumes the stream, runs the workflow, persists checkpoints; supports interrupt/resume for HITL |
| **HITL Dashboard** | Streamlit | 8501 | Eight-tab UI for approvals, reasoning, tasks, history, calendar, DB browsing, and email simulation |
| **Redis** | Redis Stack | 6379 | Message bus (Streams), graph checkpoints, approval state |
| **ChromaDB** | ChromaDB HTTP server | 8000 | Five vector collections for RAG |
| **PostgreSQL** | PostgreSQL 16 | 5432 | Audit log, task tracker, contact store, calendar events |

### Pipeline internal agents

| Node | Model | Task |
|---|---|---|
| `analyze` | Claude Haiku 4.5 | **Orchestrator.** Classifies (intent, risk, language), produces the recency-weighted summary, and emits the **plan** (which sub-agents to run). ReAct loop with 9 read-only tools. |
| `flag_suspicious` | — | Labels high-risk mail and stops. No LLM call. |
| `task_agent` | — | Inserts a task into PostgreSQL from fields already extracted by the analyzer. **No LLM call.** |
| `calendar_agent` | — | Inserts an event into PostgreSQL from already-extracted fields. **No LLM call.** |
| `draft` | Claude Sonnet 4.6 | Generates the reply draft with a ReAct loop + 11 RAG tools. |
| `decide_hitl` | — | Decides routing toward human approval. No LLM call. |
| `hitl` | — | Suspends the graph (`interrupt()`) and waits for approval. |
| `act` | — | Sends the reply via Gmail, updates memory, closes the task. |

---

## 3. Project setup

### Prerequisites

- Docker + Docker Compose
- An Anthropic API key
- (Optional, for the real poller) Gmail OAuth2 credentials in `secrets/credentials.json`
- (Optional) a LangSmith API key for tracing

### Steps

1. **Configure environment variables** by copying `.env.example` to `.env`:

   ```bash
   cp .env.example .env
   ```

   Key variables:

   | Variable | Default | Description |
   |---|---|---|
   | `ANTHROPIC_API_KEY` | — | **Required.** Claude API key. |
   | `LANGCHAIN_TRACING_V2` | `true` | Enables LangSmith tracing. |
   | `LANGCHAIN_API_KEY` | — | LangSmith key. |
   | `LANGCHAIN_PROJECT` | `agentmail` | Tracing project name. |
   | `REDIS_URL` | `redis://redis:6379` | Docker-internal hostname. |
   | `CHROMA_HOST` / `CHROMA_PORT` | `chromadb` / `8000` | ChromaDB server. |
   | `DATABASE_URL` | `postgresql://agentmail:agentmail@postgres:5432/agentmail` | PostgreSQL. |
   | `POLL_INTERVAL_SEC` | `30` | Gmail polling interval. |
   | `GMAIL_USER` | — | Monitored Gmail address. |

   > **Host vs container note.** In `.env` the hostnames are the Docker-network ones (`redis`, `chromadb`, `postgres`). The `docker-compose.yml` overrides them per service so they stay consistent. Scripts run **from the host** (e.g. `scripts/test_pipeline.py`, `scripts/ragas_eval.py`) automatically translate these hostnames to `localhost`.

2. **Start the whole stack**:

   ```bash
   docker compose build
   docker compose up -d
   ```

   On startup the pipeline automatically initializes the PostgreSQL schema, creates the ChromaDB collections, and — if the Enron CSV is present — runs the auto-seed.

3. **Check the status**:

   ```bash
   docker compose ps          # all containers "healthy"
   curl http://localhost:8081/health   # {"status":"ok","service":"pipeline"}
   ```

4. **Open the dashboard** at [http://localhost:8501](http://localhost:8501).

### Quick test (no real Gmail)

```bash
uv run python scripts/test_pipeline.py    # 5 end-to-end scenarios on the Redis stream
```

---

## 4. Database population and high-level schema

### Source dataset

The system is seeded with the **Enron email dataset** (Kaggle `wcukierski/enron-email-dataset`, ~517k emails). The raw RFC 2822 emails are parsed and converted into `EmailEvent`s, then distributed across the three storage layers. The loader script is [`scripts/load_enron.py`](scripts/load_enron.py).

**Ingestion via Docker** (the `loader` service uses the same image as the pipeline):

```bash
# Step 1 — sent_emails, resolved_threads, facts + PostgreSQL contacts
docker compose --profile loader run --rm -e EMBEDDING_DEVICE=cpu loader

# Step 2 — received_emails (without --reset, so it does not wipe step 1)
docker compose --profile loader run --rm -e EMBEDDING_DEVICE=cpu loader \
  python /app/scripts/load_enron.py --received --limit 300
```

> Ingestion is **optional**: without the CSV the pipeline still starts (it logs a warning) and the RAG queries handle empty collections gracefully.

### ChromaDB — long-term (vector) memory

Embeddings are computed **client-side** with SentenceTransformer (`all-MiniLM-L6-v2`, 384 dimensions), so the same vector space is shared between writes and queries.

| Collection | Content | Used by |
|---|---|---|
| `received_emails` | Incoming emails, indexed on arrival | analyzer (`search_received_emails`, history) |
| `sent_emails` | Emails sent by the user | draft (style/tone RAG) |
| `resolved_threads` | Received + reply pairs | draft (precedent RAG) |
| `facts` | Facts about contacts (preferences, role, constraints) | analyzer + draft |
| `completed_tasks` | Archived tasks | draft |

### PostgreSQL — structured memory

| Table | Key fields | Purpose |
|---|---|---|
| `tasks` | `id`, `email_message_id`, `title`, `priority`, `deadline`, `reminder_at`, `status` | Tasks extracted from emails + reminders |
| `calendar_events` | `id`, `email_message_id`, `title`, `event_datetime`, `participants`, `location` | Calendar events |
| `audit_log` | `event_type`, `message_id`, `thread_id`, `payload`, `created_at` | Tracks every pipeline step |
| `contacts` | `email`, `name`, `facts`, `last_seen` | Contact store (populated by the Enron seed) |

### Redis — message bus and runtime state

| Key / structure | Purpose |
|---|---|
| Stream `email:inbox` | Ingress queue of `EmailEvent`s (poller → pipeline) |
| `approval:{thread_id}` | HITL interrupt payload awaiting approval |
| LangGraph checkpoints | Serialized graph state for interrupt/resume |
| `poller:history_id`, `poller:seen` | History API cursor and Gmail message dedup |

---

## 5. Detailed operation — pipeline schema

The `analyze` node is the **orchestrator**: in a single LLM call it classifies the email and emits the *plan* (three boolean flags: `task.is_task`, `calendar.is_calendar`, `should_reply`). The fan-out activates **only** the planned sub-agents — zero, one, two, or all three — which run **in parallel** and converge on the approval gate.

```mermaid
graph TD
    START(( )) --> analyze

    analyze -->|risk_level == high| flag_suspicious
    flag_suspicious --> END1((END))

    analyze -->|selective fan-out on the plan| plan{plan}

    plan -.->|task.is_task| task_agent
    plan -.->|calendar.is_calendar| calendar_agent
    plan -.->|should_reply| draft
    plan -.->|empty plan| decide_hitl

    task_agent --> decide_hitl
    calendar_agent --> decide_hitl
    draft --> decide_hitl

    decide_hitl -->|HITL always required| hitl
    decide_hitl -.->|HITL_AUTO_APPROVE=true and trusted| act
    hitl -->|approved by human| act
    act --> END2((END))
```

### Step-by-step flow

1. The **Poller** publishes an `EmailEvent` to the Redis stream `email:inbox`.
2. The **Stream Consumer** reads it and starts a LangGraph thread with a unique `thread_id`.
3. **`analyze`** (Haiku, ReAct loop up to 5 iterations): classifies, summarizes, and produces the plan. JSON output validated with Pydantic (`AnalysisResult`).
4. If `risk_level == "high"` → **`flag_suspicious`** labels the mail and stops.
5. Otherwise **fan-out** to only the planned sub-agents:
   - **`task_agent`** and **`calendar_agent`**: receive the `TaskInfo` / `CalendarInfo` sub-objects already extracted by the orchestrator and run an INSERT into PostgreSQL — **no LLM**;
   - **`draft`** (Sonnet, ReAct loop): generates the draft with RAG tools.
6. **`decide_hitl`**: by default always routes to human approval. (With `HITL_AUTO_APPROVE=true` it re-enables auto-approval for trusted contacts with no risk.)
7. **`hitl`**: suspends the graph via `interrupt()` and stores the payload in `approval:{thread_id}`.
8. The **Approval Poller** checks the `approval:*` keys every 2s; on `status=approved` it resumes the graph.
9. **`act`**: sends the reply via Gmail, updates ChromaDB, and closes the task.

### What the sub-agents receive (schema)

Structured extraction happens **upstream**, in the analyzer. The sub-agents are deterministic persistence code:

- `task_agent` ← `analysis.task: TaskInfo` → `{is_task, title, description, priority, deadline, reminder_offset_hours}`
- `calendar_agent` ← `analysis.calendar: CalendarInfo` → `{is_calendar, event_title, event_datetime, participants, location}`

### LLM call count per email

| Case | LLM calls |
|---|---|
| Analyzer | 1–6 (ReAct loop + 1 forced final) |
| Draft (only if `should_reply=true`) | 1–5 |
| task_agent / calendar_agent | **0** |
| FYI mail with no reply | analyzer only |
| High-risk mail | analyzer only, then flag |

---

## 6. Pipeline considerations

Several choices were made deliberately to optimize **cost and latency** during this development/evaluation phase:

- **Lightweight models to save money.** The orchestrator uses **Claude Haiku 4.5** (~10× cheaper) for classification, where only structured JSON and speed matter; **Sonnet 4.6** is reserved for draft generation alone, where quality and nuance genuinely count. In this phase we deliberately favored cost containment.
- **Email truncation.** The message body is reduced with a **head+tail cut**: beyond 2000 characters we keep the first 1000 + the last 1000 (the opening and the closing carry the signal; signatures and intermediate quotes are heavy and waste tokens).
- **One source per retrieval.** Each RAG query returns **a single document** (`_RAG_N = 1`), reducing the context fed to the model — a deliberate trade-off between context precision and savings.
- **No reranker.** We deliberately **did not** add a reranker over the retrieval results, to avoid extra latency and an extra call: per-email response times stay low.
- **Nodes that only do tasks, not LLM calls.** `task_agent`, `calendar_agent`, `flag_suspicious`, `decide_hitl` and `act` are **pure code**: the structured extraction is already done by the orchestrator in a single call, so creating tasks/events costs neither time nor extra tokens.
- **HITL always on.** For safety, no reply leaves without human approval (auto-approval disabled by default).

These choices are parametric: models, truncation thresholds, number of sources, and auto-approval are easy to tune to switch to a "maximum quality" configuration in production.

---

## 7. Future work

- **Reranker** over the RAG results (cross-encoder) to raise context precision when latency is not the main constraint.
- **Higher-quality embeddings** (e.g. `bge-large` or `text-embedding-3`) instead of `all-MiniLM-L6-v2`.
- **Model upgrade** to Sonnet/Opus for the analyzer too in production, with dedicated prompt-tuning.
- **Real calendar** (Google Calendar API) instead of PostgreSQL-only persistence.
- **Richer per-contact style learning** (dynamic few-shots from already-sent replies).
- **Prompt caching** to further cut costs on stable prefixes.
- **Continuous evaluation** wired into CI, using the RAGAS baseline as a regression gate.
- **Semantic attachment handling** (OCR/parsing of PDFs already downloaded by the poller).

---

## 8. The Poller

The **Poller** ([`poller/main.py`](poller/main.py)) is a FastAPI service with a background polling loop.

### Setup (Gmail OAuth2 secrets)

The poller authenticates against Gmail with OAuth2 ([`poller/gmail_client.py`](poller/gmail_client.py), scope `gmail.modify`). It needs **two files** under `secrets/`, both mounted into the containers via the `./secrets` volume (read-write for the poller, read-only for the pipeline):

| File | What it is | How to obtain it |
|---|---|---|
| `secrets/credentials.json` | OAuth2 **client secret** (the app's identity) | Created once in Google Cloud Console |
| `secrets/token.json` | The **user access + refresh token** | Generated once by running the consent flow |

**Step 1 — Create the OAuth client (`credentials.json`):**

1. In the [Google Cloud Console](https://console.cloud.google.com/) create (or pick) a project.
2. Enable the **Gmail API** (APIs & Services → Library → Gmail API → Enable).
3. Configure the **OAuth consent screen** (External; add your Gmail address as a test user).
4. Create credentials → **OAuth client ID** → application type **Desktop app**.
5. **Download** the JSON and save it as `secrets/credentials.json`.

**Step 2 — Generate the user token (`token.json`):**

The token comes from a one-time browser consent flow. It must be run where a browser is available (i.e. on the host, not inside the headless container), because the code calls `InstalledAppFlow.run_local_server()`:

```bash
# from the repo root, with credentials.json already in secrets/
GMAIL_CREDENTIALS_PATH=secrets/credentials.json \
GMAIL_TOKEN_PATH=secrets/token.json \
uv run python -c "from poller.gmail_client import get_service; get_service()"
```

A browser opens, you grant access with the target Gmail account, and `secrets/token.json` is written automatically. (The same flow is available interactively in the notebook [`examples/02_gmail_auth.ipynb`](examples/02_gmail_auth.ipynb).)

After this, the poller refreshes the token automatically as long as the `refresh_token` is valid — no further manual step is needed. The pipeline container mounts `secrets/` read-only and only **reads** the token (it never re-runs the consent flow); that is why the write to `token.json` is wrapped in a best-effort `try/except`.

> **No real inbox needed for testing.** The Gmail secrets are only required for the live poller. The pipeline can be exercised end-to-end without them by injecting synthetic events onto the Redis stream (`scripts/test_pipeline.py`, or the **Test Email** dashboard tab).

> **Security:** `secrets/` contains live credentials — keep it out of version control (it is git-ignored) and never commit `credentials.json` or `token.json`.

**How it works:**

1. On first run it retrieves a starting `historyId` from the Gmail History API and stores it in Redis (`poller:history_id`).
2. Every `POLL_INTERVAL_SEC` (default 30s) it asks Gmail for the **delta** of history since the last `historyId` — it does not re-download the whole inbox, only new messages.
3. For each new message:
   - **deduplicates** by checking the Redis set `poller:seen` (avoids double processing);
   - downloads the full message, **parses the headers** and **extracts the body** (plain + HTML);
   - downloads **attachments** under the `ATTACHMENT_MAX_BYTES` threshold to a shared volume;
   - builds an `EmailEvent` (with all fields, including Enron-style `X-*` headers) and **publishes** it to the `email:inbox` stream.
4. If the `historyId` expires (Gmail invalidates it after a while), the poller resets it automatically.

It also exposes two REST endpoints: `GET /health` and `POST /reply` (used by the `act` node to actually send the approved reply via Gmail).

**Decoupling:** poller and pipeline communicate **only** through the Redis stream. This makes it possible to test the pipeline by injecting synthetic events onto the stream without a real Gmail (see `scripts/test_pipeline.py`).

---

## 9. The Dashboard

The **HITL Dashboard** ([`hitl/app.py`](hitl/app.py)) is a Streamlit app with eight tabs at [http://localhost:8501](http://localhost:8501):

| Tab | Function |
|---|---|
| **Approvals** ✉️ | Queue of pending replies: the human can **approve, edit, or reject** the draft before sending. This is the graph's HITL gate. |
| **Reasoning** 🧠 | Shows the analyzer's reasoning for each email (why it was classified that way). |
| **Tasks** ✅ | List of extracted tasks, with priority, deadlines, and status. |
| **History** 📜 | Full history from `audit_log`: every step of every email. |
| **Calendar** 📅 | Calendar events created. |
| **DB Browser** 🗄️ | Direct exploration of the PostgreSQL tables. |
| **ChromaDB** 🔮 | Browsing of the vector collections. |
| **Test Email** 🧪 | Simulator: injects a test email onto the stream without needing Gmail. |

**The central role is the Approvals tab**: when the graph reaches the `hitl` node it suspends and writes the payload (analysis, draft, RAG context, proposed task/event) to `approval:{thread_id}`. The dashboard reads it, shows it to the human, and on the decision writes `status=approved/rejected` to Redis — the pipeline's Approval Poller resumes the graph from there.

---

## 10. Observability with LangSmith

The whole pipeline is instrumented with **LangSmith**. Every LLM node is decorated with `@traceable`, and every tool call produces a child span: in the trace timeline you can see the entire ReAct loop of the analyzer and draft agent, tool by tool.

Each trace includes metadata useful for monitoring **cost and performance**:

- `model` used by the node;
- `input_tokens`, `output_tokens`, `total_tokens`;
- **`cost_usd`** — estimated call cost, computed from the model's official price list;
- `tool_calls` — number of tools invoked;
- classification outcomes (intent, risk, is_task, is_calendar, should_reply).

The tracing project is configurable via `LANGCHAIN_PROJECT` in `.env`.

### Public dataset

The traces of an evaluation session were converted into a **shareable LangSmith dataset**:

🔗 **[smith.langchain.com/public/350e95af-4497-4a55-9412-2ec1e57b34b4/d](https://smith.langchain.com/public/350e95af-4497-4a55-9412-2ec1e57b34b4/d)**

Full evaluation results (analyzer metrics + RAGAS on the draft RAG) are in [`EVALUATION_RESULTS.md`](EVALUATION_RESULTS.md), with the machine-readable baseline in [`scripts/ragas_baseline.json`](scripts/ragas_baseline.json). Re-run the evaluation with:

```bash
uv run python scripts/ragas_eval.py
```
