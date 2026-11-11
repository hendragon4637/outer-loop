# ERPNext feasibility — no deployment

Verdict: **NO-GO for installation now; revisit when the first real customer/project creates a concrete accounting or project-tracking requirement.**

Inspected official sources on 2026-11-11:

- ERPNext `develop`: `c73022a517c6dfb8858fc2cd6bc95e542aa51723` (GPL-3.0 project).
- `frappe_docker` `main`: `adb65c3e6bea083095bb88dc45f589ab37ead072` (MIT deployment tooling).
- Official Docker topology includes backend, frontend, websocket, short/long queue workers, scheduler, configurator/site creation, MariaDB, Redis/Valkey and persistent sites/database/queue volumes.
- ERPNext requires MariaDB; the official production pattern also uses cache and queue stores. The disposable demo publishes HTTP on 8080 and is explicitly not production-ready.
- Frappe exposes authenticated REST/RPC interfaces under `/api/resource`, `/api/method`, and v15 `/api/v1`; token and session authentication are supported.

Suitability:

- Strong functional fit for accounting, invoicing, purchasing, inventory, projects, timesheets and customer records.
- Good future integration path through a dedicated least-privilege API user, private host-only/tunneled endpoint and append-only export into factory artifacts.
- Poor fit for the present simulation-only phase: it adds a durable operational database, multiple queues/workers, upgrades/backups, credential custody and business-record retention before a real workflow exists.

Resource/operations assessment:

- The official stack has multiple continuously running application processes plus MariaDB and Redis/Valkey. A bounded pilot should reserve several GiB of memory, multiple CPU shares and durable storage, then measure with representative data.
- This AI device already runs substantial factory, observability, database and business applications. Deploying ERPNext now would add overlapping databases, ports and backup responsibilities.
- Production deployment requires explicit owner approval, dedicated volumes, backup/restore testing, secrets, private routing, upgrade policy and retention rules.

Revisit gate:

1. A real customer/project needs invoices, purchasing, inventory or statutory records.
2. Owner approves a durable application and credential/backup policy.
3. A separate capacity review confirms headroom.
4. A disposable isolated pilot validates API mapping and restore before production.
