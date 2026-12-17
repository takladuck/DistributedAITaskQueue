# Distributed AI Task Queue

[![CI/CD Pipeline](https://github.com/takladuck/DistributedAITaskQueue/actions/workflows/ci.yml/badge.svg)](https://github.com/takladuck/DistributedAITaskQueue/actions/workflows/ci.yml)

Queue engineering for asynchronous AI workloads. Submit a task, follow it across worker processes, inspect token usage, and replay failures. Built with FastAPI, Redis Sorted Sets + Pub/Sub, PostgreSQL, async worker replicas, Google Gemini (`google-genai`), and a real-time React observability dashboard.

### 🔗 [Live Demo](https://distributed-ai-task-queue.vercel.app/)

Try the [priority queue simulator](https://distributed-ai-task-queue.vercel.app/demo) without signing in. Change priorities and dispatch sample workloads locally in your browser. For a live run, sign in and submit the **Prompt Input Profile** sample. The worker measures UTF-8 bytes, words and repeated lines in retrieved context without a Gemini key. Open the completed job to inspect the result and execution time. Gemini tasks also report token usage.

Hosted setup uses the Vercel frontend, a Docker web service running the API and worker, PostgreSQL, and Redis. Configure the backend using `backend/.env.example`. Set `WEBHOOK_URLS` to exact operator-controlled HTTPS endpoints to enable callbacks.

---

## Architecture

```
┌───────────────────────────────────────────────────────────────────────┐
│                               FRONTEND                                │
│               React 18 + Vite + TailwindCSS + Recharts                │
│     Dashboard (Live Feed, DLQ, Token Telemetry) | Submit | Jobs       │
└──────────────────┬─────────────────────────────────▲──────────────────┘
                   │ HTTP (Axios + Silent Refresh)   │ Authenticated WS
                   ▼                                 │ (?token=<jwt>)
┌──────────────────┴─────────────────────────────────┴──────────────────┐
│                           FASTAPI BACKEND                             │
│  /auth  /tasks  /jobs  /jobs/dead-letter  /metrics  /ws  /health      │
│             └──── Redis Pub/Sub Listener (job_events) ◄────┐          │
└──────────┬──────────────────────────────────┬──────────────┼──────────┘
           │ SQLAlchemy Async (asyncpg)       │              │
┌──────────▼──────────┐             ┌─────────▼────────┐     │ PUBLISH
│     PostgreSQL      │             │      Redis       │     │
│  (Neon / Supabase)  │             │    (Upstash)     │     │
│  Users | Tasks      │             │  queue:jobs (SS) │     │
│  Jobs (JSONB)       │             │  queue:running   │     │
└─────────────────────┘             │  queue:dead      │     │
                                    │  job:{id}:lock   │     │
                                    │  idempotency:*   │     │
                                    └─────────┬────────┘     │
                                              │ ZPOPMAX +    │
                                              │ SET NX EX    │
                                    ┌─────────▼──────────────┴──────────┐
                                    │         WORKER PROCESS(ES)        │
                                    │  Bounded Semaphore + Stale Reaper │
                                    │  ┌─────────────────────────────┐  │
                                    │  │ Google Gemini (google-genai)│  │
                                    │  │ gemini-4-hydrogen + Tokens   │  │
                                    │  └──────────────┬──────────────┘  │
                                    │                 ▼                 │
                                    │    HMAC-SHA256 Webhook Delivery   │
                                    └───────────────────────────────────┘
```

---

## Key Engineering Highlights

- **Atomic Priority + FIFO Queue (`O(log N)`):** Uses a Redis Sorted Set (`queue:jobs`) with score `(priority × 10¹³) - timestamp_ms` and atomic `ZPOPMAX`.
- **Cross-Process Real-Time WebSockets:** Worker processes publish status updates over **Redis Pub/Sub** (`job_events`), allowing FastAPI to stream updates across container/process boundaries to both per-job and dashboard WebSockets.
- **Distributed Locking & Stale-Job Reaper:** Workers acquire `SET job:{id}:lock 1 NX EX 300` before execution. A background reaper scans for orphaned `RUNNING` jobs whose locks expired after a crash or container sleep and automatically re-enqueues or dead-letters them.
- **Idempotent Job Submission:** `POST /jobs` accepts an `Idempotency-Key` header cached in Redis (`24h` TTL) to prevent duplicate AI runs on network retries.
- **Dead Letter Queue (DLQ) & Replay:** Jobs exceeding `max_retries` move to `queue:dead`, inspectable via `GET /jobs/dead-letter` and replayable in one click from the Dashboard.
- **HMAC-SHA256 Signed Webhooks (SSRF-Protected):** Optional `webhook_url` callbacks validate against private/loopback/link-local IPs and sign payloads with `X-Webhook-Signature: sha256=...`.
- **LLM Observability & Structured JSON Mode:** Migrated to the unified `google-genai` SDK (`gemini-4-hydrogen`) with `response_mime_type="application/json"` and token telemetry (`prompt_tokens`, `completion_tokens`, `total_tokens`).
- **Authenticated WebSockets & JWT Silent Refresh:** Both REST endpoints and WebSocket streams verify JWTs (`4401` on unauthorized, per-user job ownership checks).

---

## Tech Stack

| Layer        | Technology                                              |
|--------------|---------------------------------------------------------|
| Backend      | Python 3.11 + FastAPI + Uvicorn                         |
| Task Queue   | Redis Sorted Sets + Pub/Sub (Upstash / Local Redis)     |
| Database     | PostgreSQL + SQLAlchemy async (`asyncpg`) (Neon / Local)|
| AI SDK       | Google Gemini 2.5 Flash (`google-genai`)                |
| Frontend     | React 18 + Vite + TailwindCSS v3 + Recharts + Zustand   |
| Auth         | JWT (access 30m + revocable refresh 7d) + bcrypt        |
| Containers   | Docker + Docker Compose                                 |
| CI/CD        | GitHub Actions (`pytest` + `vite build` + keepalive)    |
| Deployment   | Render / Koyeb (Backend + Worker) + Vercel (Frontend)   |

---

## Quick Start (Docker Compose)

### 1. Clone and configure

```bash
git clone https://github.com/takladuck/DistributedAITaskQueue.git
cd DistributedAITaskQueue
cp backend/.env.example backend/.env
# Edit backend/.env and add your GEMINI_API_KEY and JWT_SECRET_KEY
```

### 2. Start all services

```bash
docker-compose up --build
```

Services start in order: Postgres → Redis → Backend → Workers (×2) → Frontend

- **Dashboard:** http://localhost:3000
- **API:** http://localhost:8000
- **API Docs:** http://localhost:8000/docs

---

## Environment Variables

### Backend (`backend/.env`)

| Variable                    | Description                              | Example                                        |
|-----------------------------|------------------------------------------|------------------------------------------------|
| `DATABASE_URL`              | PostgreSQL async connection string       | `postgresql+asyncpg://user:pass@host/db`       |
| `REDIS_URL`                 | Redis connection URL (`rediss://` TLS)   | `rediss://default:pass@host:6379`              |
| `GEMINI_API_KEY`            | Google Gemini API key                    | `AIza...`                                      |
| `GEMINI_MODEL`              | Gemini model identifier                  | `gemini-4-hydrogen`                             |
| `JWT_SECRET_KEY`            | Secret for signing JWTs                  | `your-super-secret-key`                        |
| `JWT_ALGORITHM`             | JWT signing algorithm                    | `HS256`                                        |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Access token TTL                       | `30`                                           |
| `REFRESH_TOKEN_EXPIRE_DAYS` | Refresh token TTL                        | `7`                                            |
| `MAX_CONCURRENT_JOBS`       | Max parallel AI calls per worker         | `5`                                            |
| `STALE_JOB_TIMEOUT_SECONDS` | Threshold before stale RUNNING recovery  | `330`                                          |
| `WEBHOOK_SECRET`            | HMAC-SHA256 secret for webhook payloads  | `your-webhook-secret`                          |
| `CORS_ORIGINS`              | Comma-separated allowed origins          | `http://localhost:3000`                        |
| `ENVIRONMENT`               | Runtime environment                      | `development` or `production`                  |

### Frontend (`frontend/.env`)

| Variable       | Description            | Example                 |
|----------------|------------------------|-------------------------|
| `VITE_API_URL` | Backend HTTP base URL  | `http://localhost:8000` |
| `VITE_WS_URL`  | Backend WebSocket URL  | `ws://localhost:8000`   |

---

## AI Task Types

| Type                 | Input Fields                               | Output                                                          |
|----------------------|--------------------------------------------|-----------------------------------------------------------------|
| `TEXT_SUMMARIZE`     | `text`, `max_length` (int)                 | `{ summary, original_length, summary_length, _usage }`          |
| `SENTIMENT_ANALYSIS` | `text`                                     | `{ sentiment, confidence, key_phrases, brief_explanation }`     |
| `CODE_REVIEW`        | `code`, `language`                         | `{ issues, suggestions, score, summary, _usage }`               |
| `DATA_EXTRACTION`    | `text`, `fields` (string[])                | `{ field1: value, field2: value, ..., _usage }`                 |
| `TASK_DECOMPOSE`     | `objective`, `constraints`                 | `{ objective, milestones, risks, recommended_stack, _usage }`   |
| `CUSTOM`             | `prompt`                                   | `{ response, _usage }`                                          |

---

## API Overview

### Auth — `/auth`
- `POST /auth/register` — Register user and issue access + refresh tokens
- `POST /auth/login` — Rate-limited login (`5/min/IP`)
- `POST /auth/refresh` — Silent access token refresh
- `GET /auth/me` — Current user profile

### Tasks — `/tasks`
- `POST /tasks` | `GET /tasks` | `GET /tasks/{id}` | `PUT /tasks/{id}` | `DELETE /tasks/{id}`

### Jobs — `/jobs`
- `POST /jobs` — Submit job (`priority`, optional `webhook_url`, optional `Idempotency-Key` header)
- `GET /jobs` — List jobs (`?status=COMPLETED&sort_by=priority&page=1`)
- `GET /jobs/dead-letter` — Inspect jobs in Redis Dead Letter Queue (`queue:dead`)
- `GET /jobs/{id}` — Job detail, AI output, and token telemetry
- `POST /jobs/{id}/cancel` — Cancel `PENDING`/`QUEUED` job
- `POST /jobs/{id}/retry` — Replay `FAILED`/`CANCELLED`/DLQ job
- `DELETE /jobs/{id}` — Delete job record and purge queue entry

### Metrics & Health
- `GET /metrics/summary` — Counts, success rate, avg execution time, total LLM tokens, active workers, DLQ count
- `GET /metrics/timeseries` — Hourly job throughput over last 24h (UTC-normalized)
- `GET /metrics/worker-health` — Active worker IDs + queue depths
- `GET /health` — DB, Redis, and active worker readiness check

### WebSockets — `/ws`
- `WS /ws/jobs/{job_id}?token=<jwt>` — Authenticated per-job status stream
- `WS /ws/dashboard?token=<jwt>` — Authenticated live queue metrics & user job feed

---

## Running Tests

```bash
cd backend
pip install -r requirements.txt
pytest tests/ -v
```

Tests mock Gemini and Redis — no external services required.
