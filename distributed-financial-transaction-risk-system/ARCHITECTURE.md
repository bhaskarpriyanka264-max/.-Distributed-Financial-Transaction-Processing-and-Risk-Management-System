# Architecture and engineering decisions

## Service boundaries

### API service
Owns authentication, input validation, account access checks, transaction state transitions, double-entry posting, audit records, and transactional-outbox creation. It does not publish Redis events inline in the request path.

### PostgreSQL
Is the authoritative store for account balances, transaction state, risk assessments, ledger postings, audit history, outbox rows, and processed-event receipts. Database writes that change financial state are transactional.

### Outbox dispatcher
Polls pending outbox rows and emits them to a Redis Stream. It marks a row as published only after Redis accepts the event. A process crash between Redis publish and database acknowledgement can create a duplicate; this is why delivery is at least once and consumers are idempotent.

### Event worker
Uses a Redis consumer group. It records each event ID once in `processed_events` and emits an audit record. If handling fails, it writes a failure envelope to the dead-letter stream for inspection.

## Data consistency

- A transfer has exactly two ledger rows if settled: one debit and one credit of equal minor-unit value.
- Review and declined transactions do not change account balances.
- The `accounts.balance_minor` value is a cached projection updated in the same DB transaction as the ledger rows.
- The transaction row, risk assessment, audit action, and outbox event commit atomically.
- The database's unique `(actor_user_id, idempotency_key)` constraint prevents duplicate request creation.

## Scaling notes

The API can be horizontally scaled behind a reverse proxy. Redis consumer groups distribute stream messages among workers; the event worker can be scaled with `docker compose up --scale event-worker=2`. The demo dispatcher uses row locking with `SKIP LOCKED`, but a robust multi-replica deployment should add explicit outbox leases/claim tokens, observability for oldest pending event age, and a controlled retry/dead-letter policy. Use PostgreSQL for concurrent transaction processing; SQLite is used only for developer/test convenience.
