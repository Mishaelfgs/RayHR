# Roadmap

| Phase | Scope | Status |
|---|---|---|
| 1 Foundation | Monorepo, backend, frontend, Postgres, auth, RBAC, tenant isolation, app shell, navigation | ✅ Done |
| 2 Command Centre | Overview KPIs, approval centre, activity feed, AI command interface, workforce charts | ✅ Done on live data. Agent and automation panels show "not enabled" until Phases 4–5 |
| 3 Core HR | Employee CRUD and lifecycle, positions UI, recruitment, leave & attendance, performance, learning, documents | ✅ Done. Deferred items are listed below |
| 4 Automation | Workflow models and engine, triggers, approval steps, notifications (email), retries, monitoring, Automation Studio | ✅ Done: engine, triggers, approval steps, retries, monitoring, the Studio, email delivery and scheduled HR jobs |
| 5 Agentic AI | OpenAI Agents SDK orchestrator, specialist agents, controlled tools, guardrails, autonomy levels, run history, evals | ✅ Done: assistant, specialists, controlled tools, guardrails, autonomy levels, run history, screening summaries and the evaluation suite; works with OpenAI or any OpenAI-compatible provider such as Gemini |
| 6 Knowledge & intelligence | Document ingestion, pgvector RAG with citations, policy retrieval, deeper analytics, traceable insights, reports | ✅ Done: the policy library (ingestion, hybrid search, cited assistant answers, policy versions), workforce analytics with traceable insights, and scheduled and exportable reports, including custom reports people build themselves |
| 7 Production readiness | Security hardening, user/role admin, OIDC SSO, Redis rate limiting, observability, backups, deployment | ✅ Done: user and role administration, Redis rate limiting, security headers, OIDC single sign-on, observability, backups, a production deployment and an installable app |

## Phase 3 progress
- ✅ **People Management:** create and edit with change history, emergency contacts,
  direct reports, departments and positions, approval-gated termination.
- ✅ **Leave:** types, holidays, pro-rated balances, adjustments, requests with
  manager routing, preview and cancellation.
- ✅ **Attendance:** clock in and out, timesheets, corrections approved by the line
  manager, HR manual records with reasons, and an absence report. Shift rotas, overtime
  rules and payroll export are later work.
- ✅ **Recruitment:** requisition → approval → vacancy → candidate pipeline → hire,
  which creates the employee record. AI screening summaries (Phase 5) describe the
  evidence but never reject, rank or hire. Job-board publishing and interview scheduling are later work.
- ✅ **Performance:** review cycles, goals with check-ins, and self → manager →
  acknowledgement reviews. Ratings are human-only. Calibration, 360 feedback and
  configurable review forms are later work.
- ✅ **Learning:** course catalogue, self-enrolment and assignment, verified
  completions, certificate expiry and mandatory-training compliance. Skills tracking,
  learning paths and external platform integration are later work.
- ✅ **Documents:** employee records and company documents with visibility levels,
  checked uploads, audited downloads, read acknowledgements and expiry tracking, plus
  letter templates that generate PDFs. Versioning, e-signature, approval-gated issuing
  and object storage are later work; document ingestion for AI arrived in Phase 6.

Future-dated terminations, leave accrual and carry-over, deferred from Phase 3, were
delivered in Phase 4 as scheduled HR jobs.

## Phase 4 detail

- ✅ **Workflow engine and Automation Studio:** event, schedule and manual triggers;
  notify, request-approval, wait and condition steps; a Postgres outbox and leased
  worker with retries and back-off; run history with step detail; starter templates.
- ✅ **Email delivery:** an outbox and SMTP sender for approval and workflow
  notifications, with retries, a delivery log, per-person preferences and a test email.
- ✅ **Scheduled HR jobs:** future-dated terminations (up to a year ahead, withdrawable),
  yearly carry-over with a per-type cap and expiry month, and monthly accrual, run once
  per period by the same worker with history, retry and failure alerts.
- Later: more step types once they can be made safe (e.g. creating a task or a
  document from a template, always through an approval), visual canvas, and Temporal if
  workflows outgrow the Postgres engine.

## Phase 5 detail

- ✅ **AI assistant:** OpenAI Agents SDK orchestrator handing over to People, Time off,
  Learning, Performance and Recruitment specialists; permission-checked read tools; leave
  requests, cancellations and course enrolments prepared as proposals; autonomy levels by
  organisation and role; output guardrail; per-person limits; conversations, run history
  with every step, and oversight without conversation text.
- ✅ **Screening summaries:** requirement-by-requirement evidence for an application,
  sent without the candidate's name or contact details, with guardrails that withhold
  any recommendation, score or mention of a protected characteristic. Advisory only.
- ✅ **Evaluation suite:** 27 deterministic cases (routing and figures, actions per
  autonomy level, human-only refusals, prompt injection, privacy, screening neutrality)
  run against the live model from the command line or a manual GitHub workflow, with
  safety failures separated from quality ones.
- ✅ **Provider choice:** OpenAI or any OpenAI-compatible API (Gemini's free tier for
  testing), set on the server.
- Next: run the suite on the chosen model and act on its findings; more tools as their
  safety is worked out.

## Phase 6 detail

- ✅ **Policy library:** HR adds company documents with an effective date. The worker
  reads PDF, Word and text files into passages that keep their section and page.
  Everyone can search by
  keywords, and by meaning when an embedding model is configured, with the two rankings
  fused; only documents in effect today are searched.
- ✅ **Policy versions:** library documents are versions of named policies and replace
  one another on the dates they take effect. Search and the assistant use the version in
  effect today and say when a new one is coming; a daily job records each version the
  day it comes in and tells HR, warning by email when it can't be read. An unreadable new
  version never brings back the one it replaced.
- ✅ **Text recognition (OCR):** scanned PDF pages and PNG or JPEG images are read by
  Tesseract inside the worker, so no document leaves the server. Pages it can't read
  with enough confidence are left out with a note rather than searched as guesswork;
  passages read from a scan are marked in results, citations and for the assistant, which
  is told figures may be misread. A server without OCR keeps scans waiting and reads
  them once it's installed.
- ✅ **Cited policy answers:** the assistant's Policies specialist answers from the
  library only, cites each passage it uses, and says when the policies don't cover a
  question. A deterministic guardrail withholds an answer that cites a passage the search
  didn't return; the cited passages are shown under the answer.
- ✅ **Workforce analytics:** workforce, recruitment, leave, performance and learning
  figures for 3 to 24 months, by department, against the previous period. Every figure
  is SQL or plain arithmetic; groups under 5 people are withheld. Each section is shown
  to people who can already see its records.
- ✅ **Traceable insights:** fixed rules with stated thresholds raise insights that list
  the figures behind them and how they were worked out. An optional AI briefing
  summarises them, citing each figure; guardrails withhold one that cites or states a
  figure it wasn't given, or recommends dismissal, discipline or a pay cut.
- ✅ **Reports:** eight standard reports (employees, headcount and turnover, leave taken,
  leave balances, unrecorded working days, mandatory training gaps, open vacancies,
  review progress) as CSV or Excel, each limited to people who can already see its data.
  Preview before running; files kept for 30 days with every download audited; weekly or
  monthly schedules that run with their owner's permissions and send recipients a link,
  never the data. Files never contain formulas.
- ✅ **Custom reports:** built from a standard report by choosing columns, filters,
  sorting, groupings and totals, with a live preview; private or shared with everyone
  who can run the standard report; run, scheduled and copied like any report, and
  never showing more than the report they're built on.

## Phase 7 detail

- ✅ **User and role administration:** invitations and password resets by single-use
  link, roles and employee links, deactivation that ends sessions, custom roles, and
  changing your own password, with guards against privilege escalation and lock-out.
- ✅ **Rate limiting and hardening:** limits shared through Redis (sign-in per address
  and per account, password links, AI, and every API call per person) with `Retry-After`;
  a Content-Security-Policy and other security headers; stricter production start-up
  checks; dependency audits in CI.
- ✅ **OIDC single sign-on:** one provider per organisation, PKCE, verified email in an
  allowed domain, accounts bound to the provider's subject, optional automatic accounts
  with a non-administrative role, and an optional requirement with administrators' break
  glass.
- ✅ **Observability:** Prometheus metrics with alert rules, worker heartbeats, liveness
  and readiness probes, optional OpenTelemetry tracing, and trace ids in the logs.
- ✅ **Backups:** daily `pg_dump` archives encrypted with age to public keys, with
  checksums, manifests, retention and an optional off-site copy; weekly restore checks
  into a scratch database; runs recorded for metrics and alerts.
- ✅ **Deployment:** a production Compose stack behind Caddy with automatic HTTPS, API
  replicas and locked-down containers; a migration job that waits its turn and is safe to
  roll back; images published on version tags; an operator command line (preflight,
  first organisation, recovery links); a runbook and a smoke test. CI runs the whole
  stack on every change.
- ✅ **Installable app:** a web app manifest and icons so RayHR installs from the
  browser on Android, iPhone and desktop; a service worker that only shows an offline
  page and keeps no HR data on the device; Android app links for an app built from the
  site with Bubblewrap; a handover note for the owning organisation.
- Later: point-in-time recovery (from the database host or WAL archiving), restoring a
  single organisation, object storage for documents, Kubernetes manifests, and
  zero-downtime upgrades across several servers.
