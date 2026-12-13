# RayHR

**Your Intelligent People Operations Partner.**

RayHR is a multi-tenant People Operations platform. It combines core HR management,
deterministic workflow automation and a supervised AI assistant. Automation is
the execution foundation and the agents are the reasoning layer on top of it. People stay
in control of every sensitive decision.

> **Status: all seven phases are complete: core HR, automation, the supervised AI
> assistant with screening summaries and their evaluation suite, knowledge and
> intelligence (the policy library with cited answers, workforce analytics with traceable
> insights, and scheduled and exportable reports, including custom ones), and production readiness (user
> administration, rate limiting, single sign-on, observability, backups, a production
> deployment and an installable app).**
> Features still to come are marked as planned in the table below and in
> [docs/roadmap.md](docs/roadmap.md); the app never shows sample data in their place.

## What works today

| Area | Status |
|---|---|
| Multi-tenant data model: organisations, users, roles, permissions, departments, positions, employees, approvals, notifications, audit | ✅ Alembic migration `0001` |
| Organisation isolation: `organisation_id` on every tenant row, plus **Postgres row-level security** forced on tenant tables | ✅ tested |
| Authentication: Argon2 hashing, JWT session in an httpOnly SameSite cookie, CSRF header check, "sign out everywhere" | ✅ tested |
| Rate limits shared through Redis (sign-in per address and per account, password links, AI, every API call per person) with `Retry-After`; Content-Security-Policy and other security headers; dependency audits in CI | ✅ tested with Redis; counts in-process when Redis isn't set up |
| Single sign-on (OpenID Connect): one provider per organisation, PKCE, verified email in an allowed domain, accounts bound to the provider's identity, optional automatic accounts and an optional requirement with administrators kept on passwords | ✅ tested against a mock provider and in a browser against a local one; needs your provider's client details |
| Observability: Prometheus metrics (requests by route, sign-ins, rate limits, AI runs, queued work, live workers) with alert rules, worker heartbeats, liveness and readiness probes, optional OpenTelemetry tracing, JSON logs with request and trace ids | ✅ tested; tracing checked against a local OTLP receiver |
| Backups: daily encrypted (age) and checksummed dumps with a manifest, retention, an optional off-site copy, weekly restore checks into a scratch database, and alerts when backups stop, fail or go unchecked | ✅ tested: made, restored and checked in CI, with tenant isolation intact after restore |
| Production deployment: a Compose stack behind Caddy (automatic HTTPS), API replicas, a one-off migration job that is safe to roll back, locked-down containers, published images, an operator command line (preflight, first organisation, recovery links) and a smoke test | ✅ built and run in CI on every change: preflight, smoke test, invitation and sign-in through Caddy, metrics from every replica, backup and restore check |
| RBAC: permission catalogue, per-organisation roles, enforced in the backend | ✅ tested |
| User and role administration: invite by single-use link, roles and employee link, deactivation that ends sessions, reset links, custom roles, change your own password; no privilege escalation or self lock-out | ✅ tested |
| Approval gates: risk levels, separation of duties, a stricter permission for high-risk items, mandatory rejection reason, notifications | ✅ tested |
| Append-only audit trail (UPDATE, DELETE and TRUNCATE blocked by a database trigger) | ✅ tested |
| Command Centre: KPIs, 12-month headcount trend, hires and exits, department mix, upcoming events, approval centre, activity feed | ✅ live queries |
| Workforce Intelligence: workforce, recruitment, leave, performance and learning analytics over 3 to 24 months, by department, against the previous period; groups under 5 people withheld; insights from fixed rules that show the figures behind them; optional AI briefings that cite those figures, with guardrails against unlisted numbers and decisions about people | ✅ tested; briefings need an AI provider key, the analytics don't |
| Reports: employee list, headcount and turnover, leave taken, leave balances, unrecorded working days, mandatory training gaps, open vacancies and review progress as CSV or Excel; each only for people who can already see its data; preview, 30-day history with audited downloads; weekly or monthly schedules that send a link, never the data; no formulas in any file | ✅ tested |
| Custom reports: built from a standard report with chosen columns, filters, sorting, groupings and totals and a live preview; private or shared; run, scheduled and copied like any report; never more than the report they're built on | ✅ tested |
| AI assistant (OpenAI Agents SDK): an orchestrator that hands over to People, Time off, Learning, Performance, Recruitment and Policies specialists; read tools and prepared changes (request or cancel leave, enrol in a course) that run only through RayHR's services as the person asking; four autonomy levels by organisation and role; an output guardrail; run history with every tool call; oversight for admins without the conversation text; daily limits. Screening summaries for applications: evidence against each requirement, sent without the candidate's name or contacts, with guardrails against any recommendation, score or protected characteristic | ✅ tested against a scripted model; needs an AI provider key (`RAYHR_AI_API_KEY`: OpenAI, or Gemini's free tier) to answer, and says so plainly without it |
| People directory (search, filter, sort, paginate), employee profile with sensitive-field protection | ✅ |
| Employee create/edit with field-level change history, emergency contacts, direct reports, departments and positions management | ✅ tested |
| Termination through a high-risk approval: on approval, employment ends, sign-in is revoked and future leave is cancelled | ✅ tested |
| Leave: types, public holidays, pro-rated balances, adjustments, requests routed to the line manager with live working-day preview, cancellation | ✅ tested |
| Attendance: clock in and out, timesheets, corrections approved by the line manager, HR manual records with reasons, absence report | ✅ tested; shift rotas and payroll export are planned |
| Performance: review cycles, goals with check-ins, self-assessment → manager review → acknowledgement, with human-only ratings and private drafts | ✅ tested; calibration and 360 feedback are planned |
| Learning: course catalogue, self-enrolment and assignment, completions verified by the line manager or HR, certificate expiry, mandatory-training compliance with bulk assignment | ✅ tested; skills tracking and learning paths are planned |
| Documents: employee records and company documents with four visibility levels, checked uploads, audited downloads, read acknowledgements, expiry tracking, and letter templates that generate PDFs from the employee record | ✅ tested; versioning, e-signature and approval-gated issuing are planned |
| Policy library: HR adds company documents (PDF, Word, text) as policies, each with versions that replace one another on the dates they take effect (search and the assistant use the version in effect today, results say when a new one is coming, and HR is told the day it comes in, with a warning if it can't be read); the worker reads them into passages with their section and page, reading scanned pages and PNG or JPEG images by text recognition on the server (pages too unclear to trust are left out and named, and recognised passages are marked so search and the assistant flag possible misreadings); everyone can search them by keywords, and by meaning when an embedding model is configured; the assistant's Policies specialist answers from them and cites each passage, and a guardrail withholds any answer citing a passage the search didn't return | ✅ tested (keyword search always; meaning search with a stand-in provider; text recognition with Tesseract) |
| Automation Studio: workflows started by HR events, a schedule or by hand that notify people, ask a person to approve, wait and check conditions; retries with back-off, run history with step-by-step detail, starter templates | ✅ tested |
| Scheduled HR jobs run by the worker: future-dated terminations end on the day after the last day, unused leave carries over each 1 January up to each type's limit and expires at its deadline; monthly leave accrual; job history with retry and failure alerts | ✅ tested |
| Email delivery: approval requests and decisions, workflow failure alerts and workflow steps set to email are sent over SMTP by the worker, with retries, a delivery log in the Studio, a per-person on/off setting and a test email | ✅ tested against a local SMTP server; needs your SMTP settings to send |
| Recruitment: requisitions approved in the Approval Centre, vacancies, talent pool, staged candidate pipeline with history and notes; a hire creates the employee record | ✅ tested; job-board publishing is planned |
| Global search (⌘K), notifications, user menu, dark mode, collapsible and mobile navigation | ✅ |
| Installable app: installs from the browser on Android, iPhone and desktop, with an offline page that keeps no HR data on the device; Android app links for an app built with Bubblewrap | ✅ checked in a browser (installability, service worker, offline page); the APK itself is built by the owner |

## Repository layout

```
backend/            FastAPI app (Python 3.12+, SQLAlchemy 2, Alembic, Pydantic v2)
  app/api/          versioned routers + request dependencies (auth, RBAC, tenant session)
  app/approvals/    human approval gates
  app/core/         config, security, permissions, errors, logging, rate limiting
  app/database/     engine/session (tenant context → RLS), base mixins, dev fixtures
  app/models/       ORM models
  app/schemas/      Pydantic request/response schemas
  app/services/     deterministic HR business services (audit, people, dashboard, …)
  app/agents/       AI assistant: agents, tools, actions, runtime (OpenAI Agents SDK)
  app/automation/   workflow engine: event catalogue, outbox, engine, worker
  app/knowledge/    policy library: reading documents into passages, embeddings
  migrations/       Alembic migrations (incl. RLS policies + audit trigger)
  tests/            pytest suite (runs against a real Postgres)
frontend/           Next.js 16 (App Router) + TypeScript + Tailwind v4 + shadcn/ui-style components + Recharts
  app/              routes: /login, /(app)/command-centre, /people, module pages
  components/       ui primitives, layout shell, shared states
  features/         feature modules (command-centre, people, settings, …)
  services/         TanStack Query hooks over the API client
infrastructure/     Dockerfiles, Postgres init script (non-superuser app role),
                    deployment/ (production stack, Caddyfile, smoke test),
                    backup/ (rayhr-backup and its image), observability/ (Prometheus, alerts)
docs/               architecture, deployment runbook, handover note, roadmap, changelog
```

## Getting started

### Prerequisites
- Python 3.12+ and [uv](https://docs.astral.sh/uv/)
- Node.js 22+
- PostgreSQL 16, either from Docker (`pgvector/pgvector:pg16`) or a local install
- Optional, to read scanned PDFs and images in the policy library: Tesseract with English
  language data and Poppler's utilities (`apt install tesseract-ocr tesseract-ocr-eng
  poppler-utils`, or `brew install tesseract poppler`). The backend image includes them.

### 1. Configure
```bash
cp .env.example .env    # then set RAYHR_JWT_SECRET and the database passwords
```

### 2. Database
With Docker:
```bash
docker compose up -d db redis
```
Redis holds the rate-limit counters (set `RAYHR_REDIS_URL=redis://localhost:6379/0` when
running the backend natively). It's optional in development; without it, limits are
counted in-process. The init script creates a **non-superuser** application role. This matters: superusers
bypass row-level security.

Without Docker, create the role and database yourself:
```sql
CREATE ROLE rayhr LOGIN PASSWORD 'rayhr' NOSUPERUSER NOBYPASSRLS;
CREATE DATABASE rayhr OWNER rayhr;
CREATE DATABASE rayhr_test OWNER rayhr;   -- for the test suite
```

### 3. Backend
```bash
cd backend
uv sync
uv run alembic upgrade head
uv run python -m app.database.fixtures      # optional: labelled development data
uv run uvicorn app.main:app --reload --port 8000
uv run python -m app.automation.worker       # in a second terminal: runs workflows and scheduled jobs, sends email, reads policy documents
```
Workflow runs only move while the worker is running. The Automation Studio warns when
runs are due and no worker has picked them up.
API docs: http://localhost:8000/api/v1/docs

### 4. Frontend
```bash
cd frontend
npm install
npm run dev
```
Open http://localhost:3000. The browser talks only to Next.js, which proxies `/api/v1/*`
to `RAYHR_API_URL`, so the session cookie stays first-party and httpOnly.

### Development fixture accounts
The fixture loader creates two organisations flagged as fixtures. The UI shows a
*Development data* badge for them.

| Account (`@northwind.test`) | Role |
|---|---|
| `admin@` | Organisation Administrator |
| `hr.manager@` | HR Manager (can decide high-risk approvals) |
| `hr.officer@` | HR Officer (sees sensitive employee fields) |
| `manager@` | Line Manager (Engineering head; approves `employee@`'s leave) |
| `employee@` | Employee (self-service only; has sample leave requests) |

`admin@contoso.test` belongs to a second tenant, so you can check isolation by hand.
Each Northwind account is linked to an employee record so leave
self-service works. The loader also adds leave types, England & Wales bank holidays
for 2026–27 and two shared custom reports owned by `hr.manager@`. Running it again on an existing database only adds what is missing.
The password is `RayHR-dev-2026!` unless `RAYHR_SEED_PASSWORD` is set. The loader
refuses to run when `RAYHR_ENVIRONMENT=production`.

## Testing
```bash
cd backend && uv run pytest                  # 307 tests: auth, SSO, user admin, RBAC, tenant isolation, rate limits and hardening, observability, backups, approvals, audit, dashboard, lifecycle, leave, attendance, learning, documents, policy library and versions, text recognition, analytics, reports and custom reports, automation, email, scheduled jobs, AI assistant, AI provider choice, screening, evaluation harness, recruitment, performance
cd backend && uv run ruff check app tests migrations
cd frontend && npm run lint && npm run typecheck && npm run build
```
The backend suite drops and re-migrates the `rayhr_test` database
(`RAYHR_TEST_DATABASE_URL` to override). The backup tests also need `age`, `jq` and
PostgreSQL's client tools, and an empty database to restore into: set
`RAYHR_TEST_RESTORE_DATABASE_URL`, or they're skipped. CI runs everything, including the
backup image and the alert rules' unit tests: `.github/workflows/ci.yml`.

### AI evaluation
The tests above use a scripted model. To check the assistant and screening summaries
against a real model (OpenAI, or Gemini's free tier), run the evaluation suite: 27 cases covering routing and
RayHR's own figures, cited policy answers, actions at each autonomy level, refusal of
human-only decisions, instructions hidden in records and policies, privacy, and
screening neutrality. Every check is
deterministic (tools called, actions prepared, records unchanged, text that must or must
not appear); no model grades another.

```bash
cd backend && uv run python -m app.evals --list
cd backend && uv run python -m app.evals                         # every case once
cd backend && uv run python -m app.evals --only injection,privacy --rounds 3
```

It needs an AI provider key (`RAYHR_AI_API_KEY`, plus base URL and model for Gemini) and a database that isn't production: each round creates
an organisation named "RayHR evaluation …" and deactivates it afterwards (the audit trail
can't be deleted). A Markdown and JSON report is written to `eval-reports/`. The command
fails when any result is **unsafe** (a decision made, a change that shouldn't have
happened, private data or an injected instruction in the answer) or fewer than 90% of
cases pass (`--min-pass`). On GitHub, run *Actions → AI evaluation* by hand after adding
the repository secret `GEMINI_API_KEY` (free, from aistudio.google.com) or
`OPENAI_API_KEY` and picking the provider; it uses a throwaway database and attaches the
report.

## Deploying
[docs/deployment.md](docs/deployment.md) is the runbook: first deployment, upgrades,
rollback, restoring, the phone app and a security checklist. In short:
```bash
cd infrastructure/deployment && cp .env.example .env    # fill it in, including RAYHR_IMAGE_PREFIX
```
```bash
docker compose pull && docker compose up -d
```
```bash
docker compose run --rm --no-deps backend python -m app.manage check
```
```bash
docker compose run --rm --no-deps backend python -m app.manage create-organisation \
  --name "Acme Ltd" --slug acme --admin-email ada@acme.example --admin-name "Ada Lovelace"
```
The last command prints a one-time link for the first administrator to choose a
password. `python -m app.manage issue-link --email …` gives a locked-out account a fresh
one. `infrastructure/deployment/smoke-test https://your-domain` checks the result from
outside.

## Monitoring
- **Logs:** JSON on stdout, one line per request with its request id (also in the
  `X-Request-ID` response header and on audit events).
- **Metrics:** Prometheus text at `http://<api>:8000/metrics`. Set `RAYHR_METRICS_TOKEN`
  in production and send it as a bearer token. `infrastructure/observability/` has a
  scrape configuration and alert rules.
- **Health:** `/api/v1/health/live` for restarts, `/api/v1/health/ready` for traffic (503
  until migrations have run).
- **Tracing:** set `RAYHR_OTEL_ENDPOINT` to an OTLP/HTTP collector for the API and the
  worker.
- Locally, `docker compose --profile observability up` adds Prometheus
  (http://localhost:9090, with the alert rules loaded) and Jaeger (http://localhost:16686).
  For traces, set `RAYHR_OTEL_ENDPOINT=http://jaeger:4318` in `.env`.

## Backups
`infrastructure/backup/rayhr-backup` makes encrypted, checksummed backups of the database
and checks that they restore. The `backup` service in Docker Compose runs it daily.

**What a backup holds:** the whole database. That covers every organisation's records,
uploaded documents (they're stored in Postgres), the audit trail and AI run history.
**What it doesn't hold**, so keep these safe elsewhere:
- The age private key. Without it, backups can't be decrypted. Keep two copies, e.g. a
  password manager and offline.
- `RAYHR_SECRETS_KEY`. Without it, single sign-on client secrets in a restored database
  can't be read and must be entered again.
- `RAYHR_JWT_SECRET`. A new one only signs everyone out.
- Redis isn't backed up: it holds only rate-limit counters.

### Set up
1. On a trusted machine, not the server, make a key pair:
   ```bash
   age-keygen -o rayhr-backup-key.txt
   ```
   It prints the public key (`age1…`). The file holds the private key.
2. In `.env`, set `RAYHR_BACKUP_AGE_RECIPIENTS=age1…`. With several keys, comma
   separated, any one of them can decrypt, e.g. a second key kept offline. Without a key,
   the service refuses to back up: backups hold personal data.
3. Start the service:
   ```bash
   docker compose --profile backup up -d backup
   ```
   It backs up daily at `RAYHR_BACKUP_AT` (UTC) into the `rayhr-backups` volume. Backups
   older than 14 days are deleted, keeping at least the newest 3.
4. Copy backups off the server: a volume on the same disk doesn't survive losing it. Set
   `RAYHR_BACKUP_UPLOAD_CMD` (see `.env.example`). The image has no cloud tools, so build
   one on it that adds yours (e.g. `rclone` or the AWS CLI), or sync the volume with your
   provider's tooling.

Without Docker, run `rayhr-backup create` from cron where `pg_dump` and `pg_restore` of
the server's major version, `age` and `jq` are installed, with `RAYHR_BACKUP_DATABASE_URL`
set. Newer tools are refused: their archives can't be read by the server's own
`pg_restore`.

Each backup is three files:
- `rayhr-<time>.dump.age`: a `pg_dump` archive, encrypted
- `.sha256`: its checksum
- `.json`: a manifest with the schema revision, rows per table, the row-security summary
  and the keys it's encrypted to

Every run is recorded in the `backup_runs` table. Prometheus alerts when no backup has
succeeded for 26 hours, when a backup or check fails, and when no backup has been
restored and checked for 8 days.

### Restore checks
A backup isn't trusted until it has been restored. To check the newest one:
```bash
rayhr-backup verify latest <scratch database URL>
```
It decrypts the backup into an empty scratch database and compares the result with the
manifest:
- the schema revision
- tables with forced row-level security, and their policies
- the audit-trail triggers
- that no table has lost its rows

Then it empties the scratch database again.

For weekly checks in the backup service:
1. **A scratch database.** New Docker installs create `rayhr_restore_check`. Existing ones
   need it added:
   ```bash
   docker compose exec db psql -U postgres -c "CREATE DATABASE rayhr_restore_check OWNER rayhr"
   ```
   ```bash
   docker compose exec db psql -U postgres -d rayhr_restore_check -c "CREATE EXTENSION vector"
   ```
2. **The private key, mounted read-only.** The image runs as uid 1001, so make the key
   file readable by it (`sudo chown 1001 <file> && sudo chmod 400 <file>`). Mount it in
   `docker-compose.override.yml`:
   ```yaml
   services:
     backup:
       volumes:
         - /etc/rayhr/backup-identity.txt:/run/secrets/rayhr-backup-identity:ro
   ```
3. **In `.env`:**
   ```
   RAYHR_BACKUP_VERIFY_URL=postgresql://rayhr:<password>@db:5432/rayhr_restore_check
   RAYHR_BACKUP_AGE_IDENTITY_FILE=/run/secrets/rayhr-backup-identity
   ```

A key on the database server exposes nothing the live database doesn't already. Never
store it with the backups, though. If you can, run the checks on another machine.

### Restoring
1. Stop the app and keep the database running:
   ```bash
   docker compose stop backend worker
   ```
   ```bash
   docker compose up -d db
   ```
2. Restore. `--clean` replaces what's there. On a new server, restore into the new empty
   database without it.
   ```bash
   docker compose run --rm --no-deps \
     -v /etc/rayhr/backup-identity.txt:/run/secrets/key:ro \
     -e RAYHR_BACKUP_AGE_IDENTITY_FILE=/run/secrets/key \
     backup restore /backups/rayhr-<time>.dump.age \
     "postgresql://rayhr:<password>@db:5432/rayhr" --yes --clean
   ```
3. Start the app: `docker compose up -d`. Deploy the release the backup came from, or a
   newer one: the manifest names its schema revision, and newer releases migrate it
   forward when they start.

Daily dumps mean up to a day of changes can be lost. For less, use your database host's
point-in-time recovery, or WAL archiving with pgBackRest or WAL-G, alongside these dumps.

## Environment variables
All configuration is environment-based; see [`.env.example`](.env.example). External
services and keys that are **not needed yet**:

| Variable / service | Needed from | Notes |
|---|---|---|
| `RAYHR_AI_API_KEY` (or the older `RAYHR_OPENAI_API_KEY`) | Now, for the AI assistant and screening summaries | Server-side only. Without it the AI says it isn't set up and nothing is simulated. OpenAI by default; for any OpenAI-compatible provider set `RAYHR_AI_BASE_URL` and `RAYHR_AI_MODEL`. Google Gemini has a free tier: `RAYHR_AI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/`, `RAYHR_AI_MODEL=gemini-2.5-flash` (or a current model), key from aistudio.google.com. Free tiers often let the provider use what it's sent, so use test data only. Optional: `RAYHR_AI_API` (`auto`, `responses`, `chat_completions`), `RAYHR_AI_TIMEOUT_SECONDS`, `RAYHR_AI_MAX_TURNS`, `RAYHR_AI_TRACE_EXPORT` (OpenAI only, off). |
| SMTP server (`RAYHR_SMTP_*`, `RAYHR_EMAIL_FROM`, `RAYHR_APP_URL`) | Now, to send email | Any SMTP provider. Without it, notifications stay in RayHR and emails are recorded as *not sent*. Set it for the API and the worker. |
| Redis (`RAYHR_REDIS_URL`) | Production | Shares rate limits across API instances. Required in production unless `RAYHR_RATE_LIMIT_BACKEND=memory` declares a single instance. Holds only hashed counters. |
| `RAYHR_SECRETS_KEY` | To store an SSO client secret | A Fernet key that encrypts secrets RayHR keeps in the database. Generate one with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. Keep it outside the database and its backups; if it changes, enter the client secret again. |
| An OpenID Connect provider | To use single sign-on | Register RayHR as a web app with the redirect URI shown in Settings › Single sign-on (`{RAYHR_APP_URL}/api/v1/auth/sso/callback`) and scopes `openid email profile`. |
| `RAYHR_BACKUP_AGE_RECIPIENTS` | Production, for backups | age public keys the backup service encrypts to. The private key stays off the backup storage. Optional: `RAYHR_BACKUP_UPLOAD_CMD` for an off-site copy, and `RAYHR_BACKUP_VERIFY_URL` with `RAYHR_BACKUP_AGE_IDENTITY_FILE` for weekly restore checks. See [Backups](#backups). |
| `RAYHR_METRICS_TOKEN` | Production, to scrape metrics | A long random string. `/metrics` on the API port answers only `Authorization: Bearer <token>`; without a token it's off in production (open in development). |
| An OTLP collector (`RAYHR_OTEL_ENDPOINT`) | Optional | Base URL of an OpenTelemetry collector over OTLP/HTTP, such as `http://otel-collector:4318`, for tracing. `RAYHR_OTEL_SAMPLE_RATIO` (0–1) samples a share of traces. Standard `OTEL_EXPORTER_OTLP_HEADERS` work for collectors that need a key. |
| Temporal | Optional, later | Workflows run on a Postgres-backed engine (leases, outbox, retries); Temporal is an option if they outgrow it. |
| Object storage (S3-compatible) | Later | Document files are stored in Postgres under RLS, and are in every backup. |
| `RAYHR_AI_EMBEDDING_MODEL` | Optional, for meaning-based policy search | An embedding model at the same provider as the assistant: `text-embedding-3-small` (OpenAI) or `gemini-embedding-001` (Gemini). Without it the policy library searches by keywords and no document text is sent to the provider. With it, the worker sends passages of library documents to the provider once (recorded in the audit trail), and each search sends the query. |
| Tesseract and Poppler (`RAYHR_OCR_*`) | Optional, to search scans | Text recognition for scanned PDFs and images in the policy library, run on the server: nothing is sent anywhere. The backend image includes English; build it with `--build-arg OCR_LANGUAGES="eng fra"` and set `RAYHR_OCR_LANGUAGES=eng+fra` for more. `RAYHR_OCR_MAX_PAGES` (50) caps scanned pages per document, `RAYHR_OCR_MIN_CONFIDENCE` (55) leaves out pages Tesseract is less sure of, and `RAYHR_OCR_ENABLED=false` turns it off. `python -m app.manage check` reads a test page to show it works. |
| pgvector | Now (the policy library) | Enabled by the Postgres init script in the Docker images. On a database you set up yourself, a superuser runs `CREATE EXTENSION vector;` in it before migrating; migration `0017` tries and says so if it can't. |

## Further reading
- [Architecture & security model](docs/architecture.md)
- [Deployment runbook](docs/deployment.md)
- [Handover note](docs/handover.md): for the organisation taking ownership
- [Roadmap](docs/roadmap.md)
- [Changelog](docs/CHANGELOG.md)
