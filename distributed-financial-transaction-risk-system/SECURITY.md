# Security and safety notes

This repository is a sandbox project. It is not certified for financial services and must not be connected to production money movement.

Before running beyond localhost:

1. Replace the demo password and application signing secret. Never commit `.env`.
2. Put the application behind TLS and use a managed secret store.
3. Replace demo local-storage bearer-token handling with secure HttpOnly cookies or an identity provider, add MFA, CSRF controls as applicable, and short-lived/rotating sessions.
4. Add account-level and tenant-level authorization; the sample seeds a single administrator and a small demo ledger.
5. Have security engineers review authentication, concurrency, audit, error handling, and dependency updates.
6. Add schema migrations, tested backup/restore, monitoring, alerting, and disaster recovery.
7. Use a validated, monitored, explainable risk process with appropriate governance and human review. The demo rules are not a fraud detection model.
8. Integrate external financial rails only through an appropriately reviewed provider, reconciliation flow, and compliance program. No such integration exists here.

The default demo credentials and secret values are for local development only.
