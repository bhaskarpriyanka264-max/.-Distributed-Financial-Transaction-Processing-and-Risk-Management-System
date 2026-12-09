# FinGuard — Distributed Financial Transaction Processing & Risk Management

**FinGuard** is a full-stack, locally runnable demonstration of a distributed financial transaction platform. It combines a FastAPI service, a PostgreSQL-backed double-entry ledger, an idempotent transaction API, deterministic risk screening, an operations review queue, a transactional outbox, Redis Streams, and background event consumers.

> **Simulation notice:** FinGuard is an educational/demo system. It does not connect to banks, card networks, UPI, payment gateways, or real money. The rules engine is illustrative—not a validated fraud model. Do not use this repository to process real funds or make real credit, fraud, or compliance decisions.

## Feature set

- **Transaction API:** validated internal transfers, INR-only demo ledger, amount caps, account status and balance checks.
- **Ledger integrity:** integer paise (minor currency units), atomic debit/credit posting, immutable ledger entry records, and cached account balances.
- **Idempotency:** a caller-provided `Idempotency-Key` makes retries safe; the same key and payload returns the original transaction, while a changed payload conflicts.
- **Risk assessment:** transparent rules for large amounts, transaction velocity, higher-risk merchant categories, and cross-border counterparties.
- **Human review:** high-scoring transactions are held without ledger postings; an administrator can approve or reject them. Approval rechecks balance and account state.
- **Event-driven architecture:** transaction state and an outbox event are committed in the same database transaction. A dispatcher publishes outbox events to Redis Streams; consumer workers persist deduplicated event receipts.
- **Operations visibility:** dashboard KPIs, accounts, transaction search/filtering, risk queue, audit trail, event history, and OpenAPI documentation.
- **Containerized deployment:** Docker Compose runs the API, PostgreSQL, Redis, outbox dispatcher, and event worker.
- **Automated tests:** API-level tests cover authentication, successful settlement, ledger balancing, idempotency, review decisions, and validation failures.

## Technology stack

| Layer | Technology |
|---|---|
| Frontend | HTML, CSS, vanilla JavaScript |
| API | Python 3.13, FastAPI, Pydantic v2 |
| Persistence | PostgreSQL 17, SQLAlchemy 2 |
| Event transport | Redis 7 Streams |
| Background services | Python outbox dispatcher and event consumer |
| Authentication | HMAC-SHA256 signed bearer token; PBKDF2-SHA256 password hashing |
| Tests | pytest, FastAPI TestClient, HTTPX, SQLite test database |
| Local deployment | Docker Compose |

## Architecture

```mermaid
flowchart LR
    U[Operations Dashboard] -->|HTTPS / JSON + bearer token| API[FastAPI Application]
    API --> AUTH[Authentication & Authorization]
    API --> RISK[Risk Rules Engine]
    API --> DB[(PostgreSQL)]
    RISK --> DB
    DB -->|same DB transaction| OB[(Transactional Outbox)]
    OB --> DISP[Outbox Dispatcher]
    DISP -->|XADD| REDIS[(Redis Streams)]
    REDIS -->|Consumer Group| WORKER[Event Worker]
    WORKER -->|deduplicated receipt| DB
    API --> AUDIT[Audit Log]
    AUDIT --> DB
```

### Transaction lifecycle

1. The API authenticates the caller and validates the transfer request.
2. The idempotency key and canonical request hash are checked.
3. The source and destination account rows are locked in a stable order; currency, state, ownership, and available balance are verified.
4. The deterministic risk rules produce a score, decision, and explanation.
5. `APPROVE` posts one debit and one credit and updates both account balances atomically. `REVIEW` holds the transfer with no ledger entries. `DECLINE` records the decision with no ledger entries.
6. The transaction, risk assessment, audit record, and outbox event commit together.
7. The dispatcher publishes the event to Redis Streams. The consumer persists the event ID once, making repeated delivery harmless.
8. A human reviewer can approve/reject held transactions. Approval rechecks the balance before posting ledger entries.

### State model

```mermaid
stateDiagram-v2
    [*] --> Screening
    Screening --> SETTLED: risk decision APPROVE / ledger posted
    Screening --> UNDER_REVIEW: risk decision REVIEW / held
    Screening --> DECLINED: risk decision DECLINE
    UNDER_REVIEW --> SETTLED: admin approves / balance rechecked
    UNDER_REVIEW --> DECLINED: admin rejects
```

## Quick start (Docker Compose)

### Prerequisites

- Docker Desktop (or Docker Engine) with the Compose plugin.
- At least 2 GB of available memory for the local service stack.

### 1. Extract and configure

```bash
# Extract the ZIP, then enter the project folder (macOS/Linux)
cp .env.example .env

# Windows PowerShell equivalent:
# Copy-Item .env.example .env
```

Edit `.env` before running. Set a unique `APP_SECRET_KEY` of at least 32 random characters, change `POSTGRES_PASSWORD`, and change `DEMO_USER_PASSWORD`. Use an alphanumeric database password for the simplest local setup. For a local-only demo, the defaults are convenient; never reuse them in a deployed environment.

### 2. Start the platform

```bash
docker compose up --build -d
```

Check service status and logs:

```bash
docker compose ps
docker compose logs -f api outbox-dispatcher event-worker
```

### 3. Open the application

- Dashboard: <http://localhost:8000>
- Interactive API documentation: <http://localhost:8000/docs>
- Liveness: <http://localhost:8000/api/health/live>
- Readiness: <http://localhost:8000/api/health/ready>

Demo login (unless changed in `.env`):

```text
Email:    admin@demo.local
Password: DemoPass123!
```

The seeded admin has three INR demo accounts and illustrative starting balances. No actual funds are involved.

### 4. Stop the platform

```bash
docker compose down
```

To remove local database and Redis volumes as well (this permanently deletes local demo data):

```bash
docker compose down -v
```

## Run the API without Docker

The API can run against SQLite for development. The background event services require Redis; Docker Compose is the easiest way to run the full event-driven stack.

```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

# Windows PowerShell:
$env:DATABASE_URL="sqlite:///./finguard_dev.db"
$env:APP_SECRET_KEY="local-dev-secret-change-this-value-123456"
# macOS/Linux:
# export DATABASE_URL="sqlite:///./finguard_dev.db"
# export APP_SECRET_KEY="local-dev-secret-change-this-value-123456"

uvicorn app.main:app --reload
```

The API seeds the demo administrator and accounts on first startup. The dashboard refreshes its operational data periodically while open. Visit <http://localhost:8000>.

## Run the tests

The test suite uses an isolated in-memory SQLite database and does not require Docker or Redis:

```bash
pytest -q
```

## API overview

All endpoints except health checks and login require `Authorization: Bearer <access_token>`.

| Method | Endpoint | Purpose |
|---|---|---|
| `POST` | `/api/auth/login` | Authenticate and receive bearer token |
| `GET` | `/api/auth/me` | Current user profile |
| `GET` | `/api/dashboard/summary` | Dashboard KPIs |
| `GET` | `/api/accounts` | Account balances |
| `POST` | `/api/transactions` | Validate and process a transfer; requires `Idempotency-Key` header |
| `GET` | `/api/transactions` | List recent transactions; optional `status` and `limit` |
| `GET` | `/api/transactions/{id}` | Transaction and ledger detail |
| `GET` | `/api/reviews` | Admin review queue |
| `POST` | `/api/reviews/{id}/decision` | Admin approve/reject decision |
| `GET` | `/api/risk/policy` | Active demonstration policy |
| `GET` | `/api/audit` | Admin audit records |
| `GET` | `/api/events` | Admin processed-event history |

### Example API flow

Login:

```bash
curl -s http://localhost:8000/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"admin@demo.local","password":"DemoPass123!"}'
```

Fetch accounts (replace `TOKEN`):

```bash
curl -s http://localhost:8000/api/accounts \
  -H 'Authorization: Bearer TOKEN'
```

Create a low-risk transfer (replace the account IDs with IDs returned above):

```bash
curl -s http://localhost:8000/api/transactions \
  -H 'Authorization: Bearer TOKEN' \
  -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: demo-transfer-2026-0001' \
  -d '{
    "source_account_id":"SOURCE_ACCOUNT_UUID",
    "destination_account_id":"DESTINATION_ACCOUNT_UUID",
    "amount":"125.00",
    "currency":"INR",
    "description":"Demo supplier payment",
    "merchant_category":"general",
    "counterparty_country":"IN"
  }'
```

An example transaction flagged for review uses a large amount plus a high-risk category and/or cross-border counterparty. The UI contains ready-to-use selectors for these demo signals.

## Demonstration risk policy

The score is capped at 100. The default environment settings set review at 50 and decline at 80.

| Rule | Score contribution |
|---|---:|
| Amount >= INR 100,000 | +35 |
| Amount >= INR 50,000 | +25 |
| Amount >= INR 10,000 | +12 |
| 3 or more transactions within the last hour | +18 |
| 5 or more transactions within the last hour | +30 (instead of +18) |
| `crypto`, `cash_advance`, `gift_cards`, `gambling` category | +25 |
| Counterparty country is not `IN` | +18 |

Decision: `APPROVE` below review threshold; `REVIEW` at/above review threshold and below decline threshold; `DECLINE` at/above decline threshold. These rules are intended to make the system behavior inspectable and testable—not to represent real-world fraud risk.

## Reliability and integrity notes

- All financial arithmetic is performed in integer minor units (paise); no binary floating-point is used for ledger arithmetic.
- Source/destination rows are locked in a deterministic order for transfer processing. PostgreSQL is the intended concurrent runtime database.
- Each settled transfer generates equal-value debit and credit postings.
- Idempotency is scoped to the actor and includes a request hash to reject accidental key reuse with a different payload.
- The outbox avoids the unsafe pattern of committing business state and publishing an event as unrelated steps. Delivery to Redis is **at least once**; consumers deduplicate by event ID.
- If the event consumer cannot process a message, it forwards the failed envelope to a dead-letter stream. Inspect `finguard:transaction-events:dead-letter` in Redis during development.
- A transaction held for review has no ledger entries until approval. Approval checks account status and funds again, protecting against intervening transfers.

## Production hardening checklist (not included in this demo)

Before any real deployment, add or integrate: professional security review; managed secrets and key rotation; TLS; secure, HttpOnly cookie or OIDC-based authentication; MFA; role/tenant scoping; stronger abuse controls and rate limits; database migrations and backup/restore; outbox leasing/claim strategy for multiple dispatcher replicas; pending-message reclaim and poison-message retry limits; alerting/metrics/tracing; audited policy versioning; jurisdiction-specific compliance and retention controls; validated fraud models with human governance; and external payment-rail reconciliation. Do not process real funds with this demo.

## Project structure

```text
.
├── app/
│   ├── config.py          # Environment configuration
│   ├── database.py        # SQLAlchemy engine/session lifecycle
│   ├── main.py            # FastAPI routes and application lifecycle
│   ├── models.py          # Users, accounts, transactions, ledger, outbox, audit
│   ├── risk_engine.py     # Deterministic, explainable risk rules
│   ├── schemas.py         # Request validation
│   ├── security.py        # Password hashing and bearer tokens
│   └── services.py        # Transaction and ledger business logic
├── frontend/
│   ├── index.html         # Dashboard markup
│   ├── styles.css         # Responsive UI styling
│   └── app.js             # Dashboard API integration
├── workers/
│   ├── common.py          # Redis stream names and connection helper
│   ├── outbox_dispatcher.py
│   └── event_worker.py
├── tests/
│   ├── conftest.py
│   └── test_platform.py
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
└── .env.example
```

## License

Provided for educational and portfolio demonstration use. Review the security and simulation notices before adapting the code.
