# MUhaiminX
**Formerly CryptaSentinel AI**

Dual-Layer AI Safety Agent for B2B Finance, combining cryptographic anomaly detection, deterministic payout governance, and an append-only SHA-256 hash-chained audit ledger.

**Live Gemini planner:** Perceive → Plan → Use Tools → Explain, with rule-based fallback if Gemini is busy. Deterministic layers decide. The agent investigates and writes evidence. It never decides, never approves money, and never erases evidence.

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-%3E%3D0.115.0-009688?style=flat-square&logo=fastapi&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-blue?style=flat-square)
![Deployment](https://img.shields.io/badge/Deploy-Render-46E3B7?style=flat-square&logo=render&logoColor=black)

## 🌐 Live Demo

- Web Dashboard: [https://muhaiminx-3871.onrender.com/](https://muhaiminx-3871.onrender.com/)
- Mobile CFO PWA: [https://muhaiminx-3871.onrender.com/mobile/](https://muhaiminx-3871.onrender.com/mobile/)
- API Docs: [https://muhaiminx-3871.onrender.com/docs](https://muhaiminx-3871.onrender.com/docs)
- Health Check: [https://muhaiminx-3871.onrender.com/health](https://muhaiminx-3871.onrender.com/health)
- Metrics: [https://muhaiminx-3871.onrender.com/metrics](https://muhaiminx-3871.onrender.com/metrics)

> Note: Hosted on Render free tier. The service sleeps after 15 minutes of inactivity, so the first load may take ~30 seconds to wake up. Please wait and refresh if needed.

## 🔑 Demo Access for Judges

| Role | Email | Password |
| --- | --- | --- |
| CFO | `cfo@muhaiminx.io` | `Shared separately` |
| Finance | `finance@muhaiminx.io` | `Shared separately` |
| Compliance | `compliance@muhaiminx.io` | `Shared separately` |
| Admin | `admin@muhaiminx.io` | `Shared separately` |

- These are seeded demo accounts with sample data only. Do not use them for real financial data.
- **MFA login:** After entering the email and password, a 6-digit **Demo OTP** appears on screen and is filled in automatically. Just click Verify. No authenticator app is needed for the demo.
- **Suggested test:** Sign in as **Finance**, upload an invoice, then sign in as **CFO** to approve or reject it. Only Finance can upload; only the CFO can approve. Invoice lists, details, receipts and uploaded files are visible only after sign-in.

> **Core Invariants**
>
> - The agent investigates and explains. It never approves money.
> - The agent can write evidence. It can never erase evidence.

---

## 📖 Overview

Automated B2B invoice pipelines face two competing risks:

1. **Security threats** — steganographic payloads, hidden Unicode characters, prompt injections embedded inside invoice fields, forged signatures, split-payout collusion across agents, rule drift, and audit-log tampering.
2. **Operational friction (false positives)** — legitimate AES-256 encrypted invoices, high-value purchases above approval caps, or isolated encoding quirks getting permanently blocked instead of routed for human review.

**MUhaiminX** solves both by pairing an autonomous, tool-allowlisted investigation agent (`AgentPlanner`) with two deterministic safety engines — **CryptaSentinel** (Layer 1 input security) and **MuhayminLock** (Layer 2 payout governance) — backed by an append-only SHA-256 hash-chained ledger and SQLite append-only triggers. A single FastAPI service exposes the API, a responsive web dashboard, and an offline-safe CFO mobile PWA.

### Verified Decisions
| Case | Signals | Decision |
| --- | --- | --- |
| Clean text invoice, amount ≤ $5,000 | 0 | PAID_VERIFIED |
| Encrypted data marked as AES-256 | 1: HIGH_ENTROPY | STEP_UP_REVIEW |
| Unlabelled Base64 payload | 2: BASE64_STEGANOGRAPHY, HIGH_ENTROPY | HARD_LOCK |
| Duplicate invoice ID | DUPLICATE_INVOICE_ID | STEP_UP_REVIEW |
| Vendor bank account changed | BANK_ACCOUNT_CHANGED | STEP_UP_REVIEW |
| Bank change together with an attack signal | BANK_ACCOUNT_CHANGED + attack | HARD_LOCK |
| "Pay without verification" wording | PAYMENT_PRESSURE_LANGUAGE | STEP_UP_REVIEW |
| Currency other than USD or AED | UNSUPPORTED_CURRENCY | STEP_UP_REVIEW |
| Credit note | CREDIT_NOTE | STEP_UP_REVIEW (never auto-paid) |
| Scanned or photographed invoice | SCANNED_DOCUMENT | STEP_UP_REVIEW (never auto-paid) |

The CFO cap is set in USD. AED amounts are converted first (3.6725 AED = 1 USD, so about AED 18,362 = $5,000).

---

## ✨ Key Features

### Core AI Safety Package (`muhaiminx/`) — Zero External Dependencies

- **Autonomous Planner Agent (`AgentPlanner`, `ToolRegistry`, `LedgerWriter`)**
  - Executes `Perceive -> Plan -> Use Tools -> Explain -> Act` with strict JSON plan schema validation and automatic offline rule-based fallback.
  - Treats all invoice content strictly as untrusted data; detects prompt-injection patterns (`instruction_override`, `forced_approval`, `lock_override`, `log_tampering_request`, `role_hijack`, `tool_smuggling`) without executing them.
  - Redacts sensitive keys (secrets, passwords, API keys, signatures, paths, raw ledger records) via `sanitize_for_llm()` before any planner invocation.
  - Restricts tool execution to 6 allowlisted tools: `crypta_scan`, `lock_check`, `vendor_history` (aggregate counts only), `collusion_check`, `ledger_verify`, and `ledger_append`.
  - Blocks forbidden actions (`delete_log`, `disable_trigger`, `edit_ledger`, `approve_payment`, shell/network calls, etc.), logs the attempt, and escalates to `STEP_UP_REVIEW`.
  - Writes evidence strictly through append-only `LedgerWriter.append()` paired with an external monotonic high-water anchor (`ledger_anchor.json`).
- **Layer 1 — `CryptaSentinel` (Input & Payload Inspection)**
  - Computes Shannon entropy (bits/byte) and identifies AES-256 ciphertext envelopes (JSON envelope, OpenSSL salted prefix, block-aligned Base64/hex) without assuming malicious intent.
  - Detects zero-width and bidirectional override Unicode characters, Base64 steganography (non-zero unused padding bits and embedded high-length blobs), control characters, double URL encoding, hex escape obfuscation, nested Base64, and mixed-script homoglyphs.
  - Immediately triggers `HARD_LOCK` on forbidden steganographic/polyglot markers (even for whitelisted vendors).
  - Applies false-positive reduction via `SAFE_WHITELIST`, `SAFE_VENDOR_PATTERN`, previous-safe-hash auto-pass, and multi-signal confirmation (`HARD_LOCK` requires 2+ agreeing signals; single signals escalate to `STEP_UP_REVIEW`).
  - Zeroes mutable working memory buffers after `HARD_LOCK`.
- **Layer 2 — `MuhayminLock` (Payout Governance & Integrity)**
  - Enforces CFO approval caps (default `> $5,000.00` routes to `STEP_UP_REVIEW`), unusual amount detection (vendor baseline multiplier and `$25,000.00` absolute ceiling), duplicate invoice ID prevention, and vendor mismatch checks.
  - Verifies HMAC-SHA256 invoice signatures (or a pluggable custom verifier) and fails closed when no signing secret is configured.
  - Detects rule drift and missing required policy constraints against a SHA-256 canonical baseline policy hash.
  - Detects multi-agent split-payout collusion targeting the same vendor within a configurable time window (default `3600s`, 2+ agents exceeding the CFO cap).
  - Requires 2+ hard-lock signals (`SIGNATURE_MISMATCH`, `HASH_CHAIN_BREAK`, `RULE_DRIFT`, `VENDOR_BLACKLIST_HIT`) before `HARD_LOCK`.
  - Queues escalations for CFO approval with HMAC-SHA256 signature verification and validates proposed rule changes.
- **Append-Only Audit Ledger (`AuditLedger`) & CLI**
  - SHA-256 hash-chained JSONL ledger (`prev_hash -> entry_hash`) with tamper, sequence-gap, truncation, and deletion detection that emits `WIPED_0x000000`.
  - Full CLI supporting `demo`, `agent-demo`, `process`, `verify-ledger`, and `sign`.
  - Strict deterministic JSON output schema across every decision (`PAID_VERIFIED`, `STEP_UP_REVIEW`, `HARD_LOCK`).

### Fraud Checks

- **Bank account change detection** (`bank_check.py`): compares the account on an invoice with the vendor's known account (learned from paid or CFO-approved invoices, or set in `vendor_master.json`). Messages show only the last 4 digits.
- **Payment pressure wording** (`pressure.py`): text that pushes staff to skip checks goes to CFO review.
- **Duplicate protection:** repeated IDs inside a bulk file, or an ID the CFO already approved, are flagged.
- **Optional AI wording check** (`backend/ai_check.py`): a Gemini second opinion, off unless `MUHAIMINX_AI_CHECK=1`. It can only add a CFO review, never approve or lock. Long digit runs are masked before text leaves the server. If the check fails, the invoice goes to the CFO.

### Bulk Upload

`POST /invoice/bulk` accepts one `.pdf`, `.png`, `.jpg`, `.webp`, `.json`, `.txt` or `.csv` file (max 5 MB, 500 invoices) and checks each invoice separately. Scans and photos are read with Tesseract OCR (English) and always go to the CFO, never auto-paid. Password-protected PDFs are not supported. Only Finance can upload.

### UAE Tax Invoices

Text PDFs with the labels `Tax Invoice Number`, `TRN`, `Supplier Name` and `Total Amount: AED ...` are read directly; the TRN is used as the vendor ID. This was tested with fictional demo invoices, not real company invoices. Unusual layouts may be missed.

### Platform Layer (`backend/`, `web/`, `mobile/`, `deploy/`)

- **FastAPI Backend & RBAC/MFA (`backend/`)**
  - File upload (`.json`, `.txt`, `.csv`, `.xml`, `.md`, `.log`, plus lightweight printable-text extraction for uncompressed `.pdf` streams) and JSON payload ingestion.
  - `scrypt` password hashing with per-user salts, HMAC-SHA256 signed bearer tokens (`MXJWT`), and 6-digit time-stepped HMAC MFA verification.
  - Real-time Server-Sent Events (SSE) push notifications via an in-memory fan-out `NotificationHub`.
  - Hard-lock enforcement preventing `APPROVED` decisions on `HARD_LOCK` invoices (HTTP `409`).
  - Deterministic vendor risk scoring (`0–100`, tiers `LOW`, `MEDIUM`, `HIGH`, `CRITICAL`) and aggregated analytics.
  - Prometheus text metrics endpoint (`/metrics`) and health check (`/health`).
- **Append-Only SQLite Schema (`backend/schema.sql`)**
  - Tables: `INVOICES`, `ANOMALY_LOGS`, `APPROVALS`, `USERS`, `RECEIPTS`, `TAMPER_EVENTS`, `NOTIFICATIONS` `VENDOR_ACCOUNTS`, `HARD_LOCKS`, `BANK_ALERTS` (WAL mode, foreign keys enabled).
  - SQLite `BEFORE UPDATE` and `BEFORE DELETE` triggers block mutations on `ANOMALY_LOGS`, `APPROVALS`, `RECEIPTS`, and `TAMPER_EVENTS`.
  - Hash-chain verification records `WIPED_0x000000` into `TAMPER_EVENTS` whenever tampering is detected.
- **Responsive Web Dashboard (`web/`, served at `/`)**
  - 6 views: Analytics Dashboard (entropy timeline, decision distribution, signal breakdown, recent invoices), Invoice Upload (drag-and-drop plus 5 quick presets), Real-Time Anomaly Viewer (SSE stream, hash-chain verification, deep-dive inspector), Approval Workflow, Vendor Risk Profile, and User Roles & Audit Receipts.
  - Dark/light theme toggle, mobile drawer navigation and MFA sign-in.
- **Mobile CFO PWA (`mobile/`, served at `/mobile/`)**
  - 7 screens: MFA Login, Pending Approvals, Invoice Details, Anomaly Signals, Approve/Reject Decision, Digital Signature (HTML5 canvas + HMAC-SHA256 computation), and Audit Trail Viewer.
  - Service Worker (`sw.js`) for offline-safe app shell caching, queued offline decision storage in `localStorage` with auto-sync on reconnect, and Web Push notification handling.
- **Deployment Blueprints (`render.yaml`, `Dockerfile`, `railway.json`, `vercel.json`, `deploy/`)**
  - Single-container Docker setup for Render and Railway, serverless ASGI adapter for Vercel (`api/index.py`), plus a reference multi-service cloud blueprint in `deploy/` (Nginx gateway, PostgreSQL HA schema with append-only triggers, Kubernetes deployments/HPA and zero-trust `NetworkPolicy` manifests, Prometheus alerts, Grafana, and Docker Compose).

---

## 🏗️ Architecture

```mermaid
flowchart TB
  subgraph Clients["Client Interfaces"]
    Web["Web Dashboard (web/, /)"]
    Mobile["Mobile CFO PWA (mobile/, /mobile/)"]
    CLI["CLI (python -m muhaiminx)"]
  end

  subgraph API["Backend API Layer (backend/server.py)"]
    FastAPI["FastAPI Server + OpenAPI (/docs)"]
    Auth["Auth & MFA (auth.py)"]
    Hub["SSE NotificationHub (notifications.py)"]
    Extract["Text & Metadata Extractor (text_extract.py)"]
  end

  subgraph Core["MUhaiminX Core Safety Engine (muhaiminx/)"]
    Planner["Live Gemini AgentPlanner + ToolRegistry (agent.py)<br/>Perceive → Plan → Use Tools → Explain<br/>Never decides, never approves money"]
    Sentinel["Layer 1: CryptaSentinel (crypta_sentinel.py)"]
    Lock["Layer 2: MuhayminLock (muhaymin_lock.py)"]
    Writer["Append-Only LedgerWriter"]
    Decision["PAID_VERIFIED / STEP_UP_REVIEW / HARD_LOCK"]
  end

  subgraph Storage["Append-Only Audit Storage"]
    SQLite["SQLite DB + No UPDATE/DELETE Triggers (backend/db.py, schema.sql)"]
    JSONL["SHA-256 Hash-Chained JSONL Ledger (ledger.py)"]
    Anchor["External Anchor (ledger_anchor.json)"]
  end

  CFO["CFO Checkpoint<br/>MFA + HMAC Signature"]

  Web --> FastAPI
  Mobile --> FastAPI
  FastAPI --> Auth
  FastAPI --> Extract
  FastAPI --> Hub
  Hub -.->|SSE /notifications/stream| Web
  FastAPI --> Sentinel
  FastAPI --> Lock
  Sentinel --> Decision
  Lock --> Decision
  Decision -->|adds investigation plan + explanation only, never decides| Planner
  Decision --> Writer
  Writer --> JSONL
  Writer --> Anchor
  FastAPI --> SQLite
  Decision -->|STEP_UP_REVIEW| CFO
  CFO -->|Approve / Reject| SQLite
  CLI -->|offline agent pipeline, tools decide| Planner
```

6 allowlisted tools: `crypta_scan` · `lock_check` · `vendor_history` · `collusion_check` · `ledger_verify` · `ledger_append`. No delete, edit, shell, or payout tools exist.

### Decision Output Schema

Every inspection returns deterministic JSON with these fields:

```json
{
  "status": "PAID_VERIFIED | HARD_LOCK | STEP_UP_REVIEW",
  "reason": "...",
  "entropy_score": "4.2134",
  "signals_detected": [],
  "false_positive_reduction": "APPLIED | NOT_APPLIED",
  "nonce": "...",
  "sha256_receipt": "...",
  "wipe_marker": "NONE | WIPED_0x000000"
}
```

---

## 🛠️ Tech Stack

| Layer | Technology | Notes |
| --- | --- | --- |
| Core Safety Engine | Python 3.11+ (stdlib only) | `hashlib`, `hmac`, `base64`, `json`, `re`, `math`, `secrets`, `argparse` |
| Backend API | FastAPI (`>=0.115.0`), Uvicorn (`>=0.30.0`) | REST endpoints, OpenAPI `/docs`, SSE streaming, `python-multipart` uploads |
| Database (Runtime) | SQLite 3 (WAL mode) | `BEFORE UPDATE` / `BEFORE DELETE` append-only triggers, SHA-256 hash chains |
| Database (Cloud Schema) | PostgreSQL 16 (reference schema) | Defined in `deploy/postgres_schema.sql` and `deploy/docker-compose.yml` |
| Audit Persistence | JSONL + external JSON anchor | `AuditLedger` + `LedgerWriter` + `ledger_anchor.json` |
| Security & Auth | `scrypt`, HMAC-SHA256, TOTP-like MFA | Zero-dependency signed bearer tokens (`MXJWT`) |
| Web Dashboard | Vanilla HTML, CSS, JavaScript | Responsive SPA with SVG charts, theme toggle, SSE client |
| Mobile CFO App | Progressive Web App (HTML/CSS/JS) | `manifest.json`, Service Worker (`sw.js`), HTML5 signature canvas |
| OCR | Tesseract, `pypdfium2`, Pillow | Reads scans and photos (English) on the server |
| Testing | pytest, HTTPX (`>=0.27.0`) | 160 automated unit, API, DB, and config tests |
| Containers & Deployment | Docker (`python:3.13-slim`), Render, Railway, Vercel | Single-worker container default for SQLite & SSE consistency |
| Cloud Reference Stack | Nginx, Kubernetes, Prometheus, Grafana | Blueprints under `deploy/` |

---

## 📁 Folder Structure

```text
MUhaiminX/
├── api/
│   └── index.py                  # Vercel serverless ASGI entrypoint (/tmp storage)
├── backend/
│   ├── __init__.py
│   ├── ai_check.py               # Optional Gemini wording check
│   ├── auth.py                   # scrypt auth, signed tokens, HMAC MFA
│   ├── bulk.py                   # Split one file into many invoices
│   ├── db.py                     # Thread-safe SQLite repository & hash-chain verifier
│   ├── gemini_planner.py         # Live Gemini planner call
│   ├── notifications.py          # Thread-safe SSE NotificationHub
│   ├── ocr.py                    # Reads scanned and photographed invoices
│   ├── schema.sql                # Append-only SQLite schema & triggers
│   ├── server.py                 # FastAPI app, REST/SSE routes, static mounts
│   └── text_extract.py           # File text & invoice metadata extractor
├── deploy/
│   ├── ARCHITECTURE.md           # Part 6 cloud topology & security controls
│   ├── Dockerfile.agent          # Isolated zero-trust AI safety worker image
│   ├── Dockerfile.api            # Backend API container image
│   ├── docker-compose.yml        # Gateway, API, agent, PG HA, Prometheus, Grafana
│   ├── postgres_schema.sql       # PostgreSQL append-only schema & triggers
│   ├── k8s/
│   │   ├── deployments.yaml      # Namespace, Deployment, Service, HPA
│   │   └── network-policies.yaml # Default deny-all zero-trust NetworkPolicies
│   ├── monitoring/
│   │   ├── alerts.yml            # Hash-chain break, tamper, and HARD_LOCK alerts
│   │   └── prometheus.yml        # Scrape config targeting /metrics
│   └── nginx/
│       └── gateway.conf          # Reverse proxy, rate limit, SSE, static caching
├── mobile/
│   ├── index.html                # 7-screen CFO mobile PWA shell
│   ├── manifest.json             # Web app manifest
│   ├── mobile.css                # Mobile UI styles
│   ├── mobile.js                 # MFA, offline queue, HMAC vault, canvas signer
│   └── sw.js                     # Offline-safe Service Worker & push handler
├── muhaiminx/
│   ├── __init__.py               # Public package exports
│   ├── __main__.py               # python -m muhaiminx entrypoint
│   ├── agent.py                  # MuhaiminXAgent, AgentPlanner, ToolRegistry, LedgerWriter
│   ├── bank_check.py             # Vendor bank account change detection
│   ├── cli.py                    # CLI (demo, agent-demo, process, verify-ledger, sign)
│   ├── config.py                 # Whitelists, blacklists, SentinelConfig, GovernanceRules
│   ├── crypta_sentinel.py        # Layer 1 entropy, stego, encoding & FP reduction
│   ├── extractor.py              # Invoice extractor with optional decryptor hook
│   ├── invoice_labels.py         # UAE tax invoice labels and AED conversion
│   ├── ledger.py                 # Append-only hash-chained AuditLedger
│   ├── models.py                 # Strict dataclasses, enums & DecisionResult schema
│   ├── muhaymin_lock.py          # Layer 2 governance, collusion & CFO escalation
│   └── pressure.py               # Payment pressure wording
├── tests/
│   ├── fixtures/manual/          # bulk.json / .csv / .txt / .pdf test data
│   ├── test_agent.py             # Planner, allowlist, prompt injection, anchor tests
│   ├── test_agent_flow.py        # End-to-end dual-layer pipeline tests
│   ├── test_bank_and_bulk.py     # Bank change, approval gaps, bulk upload
│   ├── test_cli.py               # CLI command tests
│   ├── test_crypta_sentinel.py   # Layer 1 detection & FP reduction tests
│   ├── test_currency.py          # USD/AED cap checks, other currencies
│   ├── test_deploy_configs.py    # Render, Railway, Vercel & Dockerfile validation
│   ├── test_injection_api.py     # Injection handling through the API
│   ├── test_invoice_layouts.py   # Other layouts and credit notes
│   ├── test_ledger.py            # Hash-chain tamper & deletion tests
│   ├── test_muhaymin_lock.py     # Layer 2 governance, rule drift & collusion tests
│   ├── test_ocr.py               # Scan and photo reading
│   ├── test_part2_5_6_assets.py  # Web, mobile PWA & cloud config asset tests
│   ├── test_part3_api.py         # FastAPI endpoint & RBAC tests
│   ├── test_part4_db.py          # SQLite schema, scrypt & trigger tests
│   ├── test_pdf_upload.py        # Compressed PDF reading
│   ├── test_rbac.py              # Role permissions
│   ├── test_uae_labels.py        # UAE tax invoice labels
│   └── test_upload_roles.py      # Finance-only upload
├── tools/                        # Accuracy test, AI check test, test-file generator
├── vendor_master.example.json    # Optional known vendor accounts
├── .dockerignore
├── .gitignore
├── DEPLOY.md                     # Quick multi-platform deployment guide
├── Dockerfile                    # Root single-worker container image
├── LICENSE                       # MIT License
├── Procfile                      # Process file for PaaS platforms
├── pyproject.toml                # Package metadata, CLI script, pytest config
├── railway.json                  # Railway Docker deployment config
├── render.yaml                   # Render Blueprint (free tier Docker web service)
├── requirements.txt              # FastAPI runtime dependencies
├── vercel.json                   # Vercel serverless routing config
└── web/
    ├── app.js                    # Dashboard logic, SVG charts, SSE listener
    ├── index.html                # 6-view responsive enterprise dashboard
    └── styles.css                # Dark/light theme styles
```

> Runtime files (`data/muhaiminx.db`, `data/muhaiminx.ledger.jsonl`, `data/uploads/`, and `ledger_anchor.json`) are created automatically and ignored by Git.

---

## 💻 Installation & Local Setup

### Prerequisites

- Python `3.11+` (container images use Python `3.13-slim`)
- `pip`
- Tesseract, only for reading scans and photos (`apt-get install tesseract-ocr`; the Docker image includes it)

### Steps

```bash
# 1. Clone the repository
git clone https://github.com/nishajas291-crypto/MUhaiminX.git
cd MUhaiminX

# 2. Create and activate a virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 3. Install platform dependencies (not required for CLI/core package alone)
pip install -r requirements.txt

# 4. Optional: install the CLI package in editable mode
pip install -e .
```

The core `muhaiminx/` package and CLI run on the Python standard library with zero external dependencies.

---

## 🔐 Environment Variables

Never commit real secrets or API keys. Set strong random values in production.

| Variable | Required | Used In | Description |
| --- | --- | --- | --- |
| `MUHAIMINX_DB_PATH` | No | `backend/server.py`, `api/index.py`, `Dockerfile`, `render.yaml` | Path to the SQLite database file (defaults to `data/muhaiminx.db`; `/tmp/muhaiminx.db` on Vercel) |
| `MUHAIMINX_UPLOADS_DIR` | No | `backend/server.py`, `api/index.py`, `Dockerfile`, `render.yaml` | Directory where uploaded invoice files are stored (defaults to `data/uploads`) |
| `MUHAIMINX_SIGNING_SECRET` | Yes (prod) | `backend/server.py`, `render.yaml`, `deploy/docker-compose.yml` | HMAC-SHA256 secret used to sign and verify invoice payloads |
| `MUHAIMINX_CFO_SECRET` | Yes (prod) | `backend/server.py`, `render.yaml`, `deploy/docker-compose.yml` | HMAC-SHA256 secret used to verify CFO approval signatures |
| `MUHAIMINX_JWT_SECRET` | Yes (prod) | `backend/auth.py`, `render.yaml`, `deploy/docker-compose.yml` | HMAC-SHA256 secret used to sign session and MFA challenge tokens |
| `PORT` | No | `Dockerfile`, `Procfile` | HTTP bind port for Uvicorn (defaults to `8000`) |
| `DATABASE_URL` | No | `deploy/docker-compose.yml` | PostgreSQL connection URI for the reference Docker Compose HA stack |
| `POSTGRES_PASSWORD` | No | `deploy/docker-compose.yml` | Password for the reference PostgreSQL primary and standby containers |
| `GEMINI_API_KEY` | No | Live Gemini AgentPlanner | API key for the live Gemini planner. If unset, offline rule-based fallback is used. |
| `GEMINI_MODEL` | No | Planner and AI check | Gemini model name (default `gemini-3.5-flash-lite`) |
| `MUHAIMINX_AI_CHECK` | No | `backend/ai_check.py` | Set to `1` to enable the AI wording check (needs a Gemini key) |
| `MUHAIMINX_VENDOR_MASTER` | No | `backend/server.py` | Path to `{vendor_id: bank_account}` JSON (default `vendor_master.json`) |
| `MUHAIMINX_CFO_PASSWORD` | Yes (prod) | Seeded CFO demo account | Password for CFO demo login |
| `MUHAIMINX_FINANCE_PASSWORD` | Yes (prod) | Seeded Finance demo account | Password for Finance demo login |
| `MUHAIMINX_COMPLIANCE_PASSWORD` | Yes (prod) | Seeded Compliance demo account | Password for Compliance demo login |
| `MUHAIMINX_ADMIN_PASSWORD` | Yes (prod) | Seeded Admin demo account | Password for Admin demo login |

> **Security note:** No CFO secret is stored in the code. If `MUHAIMINX_CFO_SECRET` is unset, a random one is created at each start. Unset account passwords are also random, so set them before you try to sign in. The signing and JWT secrets still fall back to built-in dev values; always override them in production.

### Current Security Limits

- `/health` and `/metrics` are readable without sign-in. Other data endpoints need sign-in.
- Only Finance can call `/invoice/upload`, `/invoice/bulk` and `/agent/analyze`; only the CFO can approve.
- The Demo OTP is returned by the login response, so it is not a real second factor.
- CORS allows any origin.
- OCR reads English only and can misread, so a person checks every scanned invoice.

---

## 🚀 Running the Project

### Backend API, Web Dashboard & Mobile CFO App (Single Server)

The FastAPI server hosts the API, web UI, and mobile PWA on one origin using relative URLs (no separate frontend build step required):

```bash
uvicorn backend.server:app --reload --host 0.0.0.0 --port 8000
```

On first boot, 5 demo invoices are seeded automatically if the database is empty.

| Surface | URL |
| --- | --- |
| Web Dashboard (`web/`) | `http://localhost:8000/` |
| Mobile CFO PWA (`mobile/`) | `http://localhost:8000/mobile/` |
| OpenAPI Interactive Docs | `http://localhost:8000/docs` |
| Health Check | `http://localhost:8000/health` |
| Prometheus Metrics | `http://localhost:8000/metrics` |

### Core Agent & CLI (No External Dependencies)

```bash
# Run built-in dual-layer safety scenarios
python3 -m muhaiminx demo

# Run offline autonomous planner agent demo (5 scenarios + external anchor)
python3 -m muhaiminx agent-demo

# Persist and verify the hash-chained JSONL audit ledger
python3 -m muhaiminx demo --ledger ./audit.jsonl
python3 -m muhaiminx verify-ledger ./audit.jsonl

# Sign an invoice payload and process an invoice envelope
python3 -m muhaiminx sign invoice_payload.json --secret "$MUHAIMINX_SIGNING_SECRET"
python3 -m muhaiminx process envelope.json --secret "$MUHAIMINX_SIGNING_SECRET" --ledger ./audit.jsonl
```

### Full Reference Stack (Docker Compose)

```bash
docker compose -f deploy/docker-compose.yml up --build
```

- Gateway (Web UI + API): `http://localhost:8080/`
- Mobile CFO PWA: `http://localhost:8080/mobile/`
- Prometheus: `http://localhost:9090/`
- Grafana: `http://localhost:3000/`

> Note: The Compose file configures PostgreSQL containers and `DATABASE_URL` alongside `deploy/postgres_schema.sql`, while `backend/db.py` currently reads/writes SQLite (`MUHAIMINX_DB_PATH`).

---

## 📡 API Endpoints

Routes defined in `backend/server.py`:

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/` | Serves the responsive Web Dashboard (`web/index.html`) |
| `GET` | `/health` | Returns service health, `chain_intact` status, and `wipe_marker` |
| `GET` | `/metrics` | Exposes Prometheus metrics (invoice counts, avg entropy, tamper events, chain state) |
| `POST` | `/auth/login` | Verifies email/password (`scrypt`) and returns MFA `challenge_token` |
| `POST` | `/auth/mfa/verify` | Verifies 6-digit MFA code and issues signed bearer session token |
| `GET` | `/auth/me` | Returns authenticated user claims |
| `GET` | `/users` | Lists RBAC user accounts (excluding password hashes and MFA secrets) |
| `POST` | `/invoice/upload` | Accepts multipart file upload or JSON payload, extracts text/metadata, stores invoice, optionally runs analysis (`auto_analyze`). Finance only |
| `POST` | `/agent/analyze` | Runs `CryptaSentinel` + `MuhayminLock` on a payload or stored `invoice_id`, adds a Live Gemini `AgentPlanner` investigation plan (never decides), persists logs/receipts, emits SSE events. Finance only |
| `GET` | `/invoice/{invoice_id}` | Returns invoice record, anomaly logs, approvals, receipts, and vendor risk profile (sign-in required) |
| `POST` | `/cfo/approve` | Records digitally signed `APPROVED` / `REJECTED` decision (blocks approving `HARD_LOCK` with HTTP `409`) |
| `POST` | `/invoice/bulk` | Splits one file into invoices and checks each one (Finance only) |
| `GET` | `/cfo/sign-helper` | Returns the CFO signature for a decision (CFO only) |
| `GET` | `/analytics` | Returns totals, status breakdown, signal counts, entropy timeline, top vendors, and chain integrity |
| `GET` | `/vendor/{vendor_id}/risk` | Returns deterministic vendor risk score (`0–100`), tier, signal breakdown, and recent invoices |
| `GET` | `/invoices` | Lists invoices (optional `?status=` and `?limit=`; sign-in required) |
| `GET` | `/anomalies` | Lists append-only `ANOMALY_LOGS` entries |
| `GET` | `/approvals` | Lists append-only `APPROVALS` entries |
| `GET` | `/receipts` | Lists append-only `RECEIPTS` entries (sign-in required) |
| `GET` | `/audit/verify` | Recomputes and verifies SHA-256 hash chains across audit tables; logs `WIPED_0x000000` on tampering |
| `GET` | `/audit/tamper-events` | Lists recorded `TAMPER_EVENTS` |
| `GET` | `/notifications` | Lists stored notifications (optional `?unread_only=true`) |
| `GET` | `/notifications/stream` | Server-Sent Events (SSE) stream for live `analysis`, `approval`, and `notification` events |

Additional static mounts: `/static/` (`web/`), `/mobile/` (`mobile/`). `GET /uploads/{name}` serves uploaded files and requires sign-in. Protected routes need an `Authorization: Bearer <token>` header.

---

## ☁️ Deployment (Render)

This repository includes a ready-to-use Render Blueprint in `render.yaml` backed by the root `Dockerfile` (single Uvicorn worker to keep the in-memory SSE `NotificationHub` and SQLite lock consistent).

1. **Push the repository to GitHub** (if not already pushed).
2. Open the Render Dashboard and select **New + -> Blueprint**.
3. Connect your `MUhaiminX` repository.
4. Render automatically detects `render.yaml`:
   - Runtime: `docker` (`./Dockerfile`, non-root user `muhaiminx`)
   - Plan: `free`
   - Health check path: `/health`
   - Auto-deploy: `true`
   - Environment variables set automatically: `MUHAIMINX_DB_PATH`, `MUHAIMINX_UPLOADS_DIR`, and generated values for `MUHAIMINX_SIGNING_SECRET`, `MUHAIMINX_CFO_SECRET`, and `MUHAIMINX_JWT_SECRET`
5. Click **Apply** and wait for the Docker build to finish.
6. Verify your deployed endpoints:
   - Web Dashboard: `https://<your-app>.onrender.com/`
   - Mobile CFO PWA: `https://<your-app>.onrender.com/mobile/`
   - OpenAPI Docs: `https://<your-app>.onrender.com/docs`
   - Health Check: `https://<your-app>.onrender.com/health`
   - Metrics: `https://<your-app>.onrender.com/metrics`

**Render Free Tier Caveats:** Services spin down after inactivity and wake on the next request. Disk storage is ephemeral across redeploys (demo invoices re-seed automatically on startup). For persistent production storage, attach a Render Disk or migrate the repository layer to PostgreSQL.

Alternative configs are also included in `railway.json` (Railway Docker deploy) and `vercel.json` + `api/index.py` (Vercel serverless; ephemeral `/tmp` storage and short-lived SSE streams). See [DEPLOY.md](DEPLOY.md) for details.

---

## 🧪 Testing

Run the full test suite with:

```bash
pytest
```

Latest verified result: **160 passed** across 19 test modules:

| Test File | Coverage |
| --- | --- |
| `tests/test_agent.py` | Planner schema validation, fallback, allowlist, forbidden action blocking, prompt injection, anchor tamper detection, offline `agent-demo` |
| `tests/test_agent_flow.py` | Clean payout, duplicate invoice blocking, memory wipe, AES decryptor flow, fail-closed execution, determinism |
| `tests/test_crypta_sentinel.py` | Entropy, AES-256 detection, zero-width chars, Base64 steganography, forbidden markers, homoglyphs, FP reduction |
| `tests/test_muhaymin_lock.py` | CFO caps, vendor mismatch, multi-signal hard lock, rule drift, collusion detection, CFO approval signatures |
| `tests/test_ledger.py` | Hash-chain integrity, disk tampering, deletion detection, `WIPED_0x000000` |
| `tests/test_bank_and_bulk.py` | Bank account change, approval rules, duplicates, bulk upload |
| `tests/test_injection_api.py` | Injection handling through the API |
| `tests/test_cli.py` | `demo`, `process`, and `sign` CLI commands |
| `tests/test_part2_5_6_assets.py` | Web dashboard serving, mobile PWA assets, cloud config validation |
| `tests/test_part3_api.py` | Health, metrics, upload/analyze/inspect, vendor risk, RBAC, hard-lock approval guard, analytics, notifications |
| `tests/test_part4_db.py` | Required SQLite tables, `scrypt` hashing, append-only triggers, tamper event logging |
| `tests/test_deploy_configs.py` | `render.yaml`, `railway.json`, `vercel.json`, root `Dockerfile`, Vercel ASGI entrypoint |
| `tests/test_rbac.py` | What each role can and cannot do |
| `tests/test_upload_roles.py` | Only Finance can upload; others get HTTP `403` |
| `tests/test_uae_labels.py` | UAE tax invoice labels and AED amounts |
| `tests/test_currency.py` | Other currencies go to the CFO |
| `tests/test_ocr.py` | Scanned PDF, PNG, JPG and WEBP reading |
| `tests/test_pdf_upload.py` | Compressed PDFs and extra total labels |
| `tests/test_invoice_layouts.py` | Layouts without simple labels; credit notes are never auto-paid |

---

## 🗺️ Roadmap

Planned improvements based on the current codebase:

- [ ] Wire `backend/db.py` directly to PostgreSQL HA (`DATABASE_URL`) so deployments can run against the schema in `deploy/postgres_schema.sql` with multi-worker scaling.
- [ ] Authenticator-app MFA instead of the on-screen demo code.
- [ ] Arabic and better photo OCR.
- [ ] Enforce `CORS` allowlist configuration via environment variable instead of wildcard `*`.
- [ ] Expand the live Gemini planner with additional provider failover while keeping the strict JSON validator and offline rule-based fallback.
- [ ] Add richer step-by-step planner trace visualisation in the web dashboard.
- [ ] Use the full PDF parser of bulk upload in `/invoice/upload` too, replacing its lightweight regex extraction.
- [ ] Add PWA icon assets referenced by `mobile/manifest.json`.
- [ ] Add a `.env.example` file and GitHub Actions CI workflow running `pytest` on pull requests.

---

## 🤝 Contributing

1. Fork the repository and create a feature branch:
   ```bash
   git checkout -b feature/your-feature-name
   ```
2. Keep changes focused and preserve the core invariants:
   - Never allow planner agents or LLMs to directly approve payouts or mutate/delete audit records.
   - Do not commit secrets, `.env` files, or runtime databases (`data/`, `*.db`, `*.jsonl`).
3. Add or update tests in `tests/` and verify the entire suite passes:
   ```bash
   pytest
   ```
4. Open a pull request describing what changed, why, and how it was tested.

---

## 📄 License

This project is licensed under the MIT License — see the [LICENSE](LICENSE) file for details.
