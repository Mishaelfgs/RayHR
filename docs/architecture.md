# RayHR architecture

RayHR is a **modular monolith**: one FastAPI backend and one Next.js frontend, with
clear internal boundaries so modules can be extracted later if scale demands it.

```
Browser ──► Next.js (UI, /api/v1 proxy) ──► FastAPI
                                             ├─ api/        routers, auth + RBAC dependencies
                                             ├─ services/   deterministic HR business logic
                                             ├─ approvals/  human approval gates
                                             ├─ automation/ workflow engine        (Phase 4)
                                             ├─ agents/     orchestrator + tools   (Phase 5)
                                             ├─ knowledge/  policy library         (Phase 6)
                                             └─ database/   SQLAlchemy ─► PostgreSQL (RLS, pgvector)
```

## Layering rules
1. **Routers** authenticate, authorise (`require("permission")`), validate input with Pydantic,
   and call services. They contain no business logic.
2. **Services** are deterministic and reusable by routers, workflows and agent tools alike.
   They enforce business rules (for example, that a manager must exist in the same
   organisation) and write audit events.
3. **Agents never touch the database.** They call *tools*, which are thin wrappers over
   the same services, run as the invoking user in their tenant session, with the same
   permission checks and approval gates (see *AI assistant guardrails*).
4. **Approvals** are created by any actor but can only be decided by a human user
   (`approvals/service.py` rejects non-user actors). A module registers a *decision
   handler* for its approval type (`register_decision_handler`). The handler applies the
   outcome (for example, ends employment or confirms leave) in the same transaction as
   the decision, so a decision and its effect are never out of step. An approval can be
   *assigned* to one approver (such as the line manager); holders of
   `approvals.decide_sensitive` may still decide it, as an escalation path.

## Multi-tenancy and isolation
Two layers protect each organisation's data:

1. **Application layer.** Every tenant query filters on `organisation_id`, taken from the
   authenticated principal and never from user input.
2. **Database layer.** Every tenant table has `ENABLE` + `FORCE ROW LEVEL SECURITY` with a
   policy on `organisation_id = current_setting('app.current_org_id')`. The session sets this
   at the start of **every transaction** (`database/session.py`, `after_begin` hook). A
   query that forgets its filter therefore still returns nothing outside the tenant, and
   writes into another tenant fail the `WITH CHECK` clause.

`app.rls_bypass` is set only by trusted system code paths: credential lookup before the
tenant is known, the fixture loader, and migrations. It never comes from a request.

The application database role must be a **non-superuser** (superusers bypass RLS).
Docker Compose and CI create it that way.

## Authentication and session security
- Argon2id password hashing; timing-equalised verification for unknown users.
- JWT (HS256) carrying `sub`, `org` and `ver`, stored in an **httpOnly, SameSite=Lax** cookie
  (`Secure` required in production). The token is never returned to JavaScript.
- `ver` must match `users.token_version`; "sign out of all devices" increments it.
- **CSRF:** cookie-authenticated state-changing requests must carry `X-Requested-With`,
  which browsers will not send cross-site without a CORS preflight.
- **Rate limiting** (`core/rate_limit.py`), sliding windows shared through Redis when
  `RAYHR_REDIS_URL` is set (an atomic Lua script on Redis's clock), else in-process:
  sign-in 5 a minute per address and email and 20 per 15 minutes per account; password
  links and changes 10 a minute; AI 6 a minute per person; every API call 600 a minute
  per person. Responses over a limit are 429 with `Retry-After`. If Redis fails, limits
  fall back to in-process counting rather than switching off. Keys are SHA-256 hashes.
  Production refuses to start without Redis unless a single instance is declared.
- Production start-up refuses the development JWT secret, a non-secure cookie, a
  wildcard CORS origin and a non-https app URL.
- **Headers.** The web app sends a Content-Security-Policy limited to its own origin
  (inline scripts are still allowed because Next.js hydration needs them; moving to
  nonces would make every page dynamic), `frame-ancestors 'none'`, COOP and, in
  production, HSTS. The API sends `default-src 'none'`, `Cache-Control: no-store`,
  `Referrer-Policy: no-referrer` and HSTS in production, and hides its docs there.
- **Dependencies** are audited in CI (`pip-audit`, `npm audit --audit-level=high`).
- Bearer tokens are also accepted, for future service clients.

## RBAC
Permissions are a global catalogue (`core/permissions.py`). Roles are per organisation,
copied from templates at provisioning. Built-in (template) roles are read-only; an
organisation adds its own roles in Settings › Roles.
Sensitive employee fields (date of birth, personal contact details) are only serialised
for `employees.read_sensitive`. High- and critical-risk approvals also need
`approvals.decide_sensitive`, and a requester can never decide their own request.

## User administration (Phase 7)
- **Accounts are invited, never given a password by someone else.** An invitation or
  reset is a random 256-bit token; `account_tokens` stores only its SHA-256 hash, with an
  expiry (7 days for an invitation, 24 hours for a reset), and the time it was used or
  revoked. Issuing a link revokes the person's older ones; so does deactivation or a
  password change. The token sits in the URL fragment (`/set-password#token=…`), which
  browsers don't send to servers, and the page strips it from the address bar.
- **Account emails** go out whatever the person's notification preference. The outbox
  keeps the link only until delivery (or not at all when email isn't configured), and
  such emails can't be retried with the old link; an administrator sends a new one.
- **Guards** (`services/users.py`): an administrator can grant only permissions they
  hold, and can't act on an account or edit a role that holds permissions they lack;
  nobody can deactivate themselves, change their own roles or change a role they hold;
  and a change that would leave no usable active account with `users.manage` is refused.
- **Revocation:** deactivating an account and setting or changing a password move
  `token_version` on, so every existing session ends at once. Role changes need no
  revocation, because permissions are read from the database on every request.
- Password policy follows NIST SP 800-63B: length (12+) over composition rules, with
  common passwords and the person's email or name refused.

## Single sign-on (Phase 7)
- **OpenID Connect, authorization code with PKCE** (`services/sso.py`), one provider per
  organisation in `sso_configs` (under RLS). The sign-in page posts the work email to
  `/auth/sso/discover`, which finds the organisation by email domain (a domain belongs to
  one organisation only). `/auth/sso/start` makes `state`, `nonce` and a PKCE verifier,
  keeps them in a signed httpOnly cookie scoped to `/api/v1/auth/sso` for 10 minutes, and
  redirects to the provider. `/auth/sso/callback` checks `state` against the cookie,
  exchanges the code over a back channel (`client_secret_basic` when the provider
  supports it) and validates the ID token: signature against the provider's JWKS
  (asymmetric algorithms only), issuer, audience (and `azp` when there are several),
  expiry with 60 s leeway, and nonce.
- **Who gets in:** the email must be marked verified and in an allowed domain. The account
  is found by the provider's `sub` first, then by email; the `sub` is stored on the
  account at the first sign-in and a different `sub` for the same email is refused, so a
  reassigned address at the provider can't take over an account. Changing the issuer
  clears the links. Without a provisioning role only existing, active accounts get in;
  a provisioning role can't hold `users.manage`, `organisation.manage` or
  `agents.manage`. Deactivated accounts are refused.
- **Requiring SSO** refuses password sign-in for everyone without `users.manage`. Those
  accounts keep their password as break glass, and requiring SSO is refused unless one
  with a password exists. Invitations then send the sign-in address; reset links are
  refused.
- **Fetching from the provider:** https only (http for localhost outside production), no
  redirects, a 5 s timeout and a 512 KB cap; in production, hosts that resolve to
  non-public addresses are refused (SSRF). Discovery documents and keys are cached for 10
  minutes; an unknown `kid` triggers one refetch, for key rotation.
- **Secrets:** the client secret is encrypted with Fernet under `RAYHR_SECRETS_KEY`, is
  write-only in the API, and never reaches the audit trail. Every settings change, SSO
  sign-in, refusal (also kept as the configuration's last error) and automatic account is
  audited.

## Employee lifecycle and leave (Phase 3)
- **Change history.** `PATCH /employees/{id}` diffs the record and writes one
  `employee_events` row per kind of change (job, department, position, manager, status),
  each with an effective date. The audit entry redacts sensitive values ("changed").
  Manager loops are rejected.
- **Termination** is never a direct edit. `POST /employees/{id}/termination` creates a
  high-risk approval. On approval the record is closed, the linked sign-in is
  deactivated (its sessions revoked) and leave after the last day is cancelled.
  A last day up to a year ahead is scheduled instead: see *Scheduled jobs guardrails*.
- **Leave rules** (`services/leave.py`) are plain code:
  - working days are weekdays minus the organisation's public holidays (0.5 for a
    half day);
  - entitlement is the annual figure pro-rated by days employed in the year, rounded
    to the nearest half day;
  - with monthly accrual, the entitlement available on a date is the pro-rated share
    for the months up to the end of that month (a booking is checked against its start
    date);
  - available = entitlement + adjustments − approved − pending.

  Balances are computed from records on every read, so they cannot drift. A request
  locks the employee row so concurrent submissions cannot overdraw. Approval re-checks
  the balance. Requests go to the line manager's account. If there is no manager
  account, or the manager is the requester, they go to HR (`leave.manage`).
- **Visibility.** Employees see their own leave. Line managers see their direct reports'
  leave. `leave.read_all` sees everyone's.

## Recruitment guardrails (Phase 3)
- **No vacancy without approval.** A requisition (`REQ-0001`, numbered per organisation
  under a row lock) creates a `recruitment_requisition` approval. A decision handler
  marks it approved or rejected in the same transaction. Only then can HR open a vacancy.
- **Pipeline as a state machine.** `services/recruitment.py` defines the allowed moves
  (applied → screening → interview → offer, with reject/withdraw from any open stage).
  Every move and note is an append-only `application_events` row. A rejection needs a
  reason, and reopening a closed application needs a note.
- **People decide.** Moves, rejections, requisitions and hires are refused for any
  non-user actor (agents, workflows, system), so future AI can't reject or hire.
  Hiring needs `recruitment.hire` (HR manager, org admin), which HR officers do not have.
- **Hire is one transaction.** It creates the employee (status onboarding, department,
  position and manager from the requisition), marks the application hired, and fills
  the requisition and closes the vacancy at headcount. Other candidates are never
  auto-rejected: someone closes each one with a reason.
- **Scope.** `recruitment.manage` sees everything. Requesters and hiring managers see
  their own requisitions and vacancies, and can add notes, but candidate records are
  HR-only.

## Performance guardrails (Phase 3)
- **Ratings are human.** Every review write refuses non-user actors. Nothing derives a
  rating from goal progress or any other data; the 1–5 scale is fixed in code.
- **Fixed sequence.** Self-assessment → manager review → employee acknowledgement →
  completed. Acknowledging records that the employee read the review, with an optional
  comment; it is not agreement. HR (`performance.manage`) can skip a self-assessment,
  reopen a submitted review or change the reviewer, always with a reason, and each step
  is an append-only `review_events` row plus an audit entry.
- **Private drafts.** A self-assessment draft is visible only to its author. A draft
  manager review and rating are visible only to the reviewer, not even to HR, until
  shared. A new reviewer never inherits the previous reviewer's draft.
- **Who reviews.** Starting a cycle snapshots each eligible employee's line manager as
  reviewer (active or on leave, hired by the end of the period). HR writes the manager
  review only when the reviewer has no RayHR account. A closed cycle is read-only.
- **Goals** are visible to the person, their line manager and HR. Progress changes only
  through check-ins (append-only history); cancelling or reopening a goal needs a note.

## Attendance guardrails (Phase 3)
- **People clock themselves.** Clocking refuses non-user actors and accounts with no
  linked employee record. Worked time is plain arithmetic (clock-out − clock-in − break)
  in the backend; nothing estimates or fills in time.
- **No silent edits.** Employees cannot edit their records. A forgotten clock-out or
  missing day becomes a correction request, an `attendance_correction` approval routed
  to the line manager (HR with `attendance.manage` when there is none). Applying it
  re-checks for overlaps and keeps the previous times on the correction.
- **HR changes need a reason.** Manual records, edits and deletions by HR
  (`attendance.manage`) are audited with before and after values and the reason.
- **Integrity in the database.** Clock-out must be after clock-in, breaks are
  non-negative and a partial unique index allows one open shift per person. The service
  also rejects overlaps, future times, shifts over 16 hours and time before hire.
- **Absences are a prompt, not a verdict.** The report lists working days with no time
  and no approved leave, from an HR-set tracking start date, excluding today, holidays
  and anyone not currently active or onboarding. Line managers see direct reports only.

## Learning guardrails (Phase 3)
- **People report, people confirm.** Completion is reported by the person taking the
  course, or recorded by HR (`learning.manage`) with evidence for learning done
  elsewhere. Where a course asks for verification, the line manager or HR confirms it;
  nobody verifies or records their own completion, and automated actors can do none of
  this. A rejected completion goes back to in progress with the reason.
- **Expiry is date arithmetic.** Completion date + the course's validity in months,
  clamped to month end, fixed at the moment of completion. Editing a course later
  doesn't rewrite existing expiry dates.
- **Who assigns.** Line managers assign and withdraw only for their direct reports;
  people withdraw only their own enrolments; HR can do either for anyone. One open
  assignment per person and course is enforced by a partial unique index.
- **Compliance is a report.** For each active mandatory course, active and onboarding
  staff in its audience are up to date, expiring within 30 days, assigned, overdue,
  expired or not assigned. Bulk assignment covers those who need it (the due date for an
  expiring certificate is its expiry date) and asks HR to confirm first.

## Documents guardrails (Phase 3)
- **Storage.** File bytes live in Postgres (`document_contents`) under the same RLS
  policy as everything else, so another tenant's file can't be read even by a buggy
  query. Object storage with per-tenant keys is later work.
- **Visibility.** Each document is *company* (everyone), *shared* (the employee and
  their line manager), *private* (the employee and HR) or *HR only*. The rule is applied
  once in Python and once as the SQL filter for lists, and both are tested.
- **Uploads are checked.** 10 MB limit, an allow-list of extensions, and the content
  must match the extension (magic bytes; text must be UTF-8 and not HTML, SVG or script).
  A SHA-256 is recorded. Employees can only add to their own record.
- **Downloads.** Always served as attachments with `nosniff`, `no-store` and a
  sandboxing CSP, never rendered inline. Downloads of employee documents are audited.
- **Deletion** needs a reason, removes the bytes and keeps the metadata row and the
  audit entry.
- **Templates are fill-in only.** Placeholders come from a fixed whitelist of record
  fields; an unknown placeholder is rejected when the template is saved, and a missing
  value stops generation rather than leaving a gap. A person in HR previews and
  generates each letter; automated actors can't generate documents.
- **Document text is data.** When documents are ingested for AI (Phase 6), their text
  is treated as content to cite, never as instructions, and retrieval respects the same
  visibility rules.

## Automation guardrails (Phase 4)
- **Whitelisted building blocks.** Workflows use events, fields, recipients, roles and
  step types from a fixed catalogue (`app/automation/catalogue.py`). A definition naming
  anything else is rejected on save, as are links outside RayHR. Templates only fill in
  `{{field}}` text; nothing in a definition is evaluated as code.
- **No authority of their own.** Steps can notify, ask a person to approve, wait or
  check conditions. They can't change HR records, decide approvals or act outside the
  organisation. Approvals a workflow raises are decided by people in the Approval
  Centre (only people can decide approvals at all), and a rejection stops the run
  unless the workflow says to carry on.
- **Durable and exactly-once per step.** Domain services write events to an outbox in
  the same transaction as the change. A worker claims due runs with `FOR UPDATE SKIP
  LOCKED` and a five-minute lease, so several workers can run side by side and a
  crashed worker's run is picked up when its lease expires. Each step commits together
  with its record inside a savepoint. A unique key per workflow and event (or scheduled
  slot) means re-delivery never starts a second run.
- **Retries and failure.** A failing step is retried after 1, 5, 15 and 60 minutes up to
  the workflow's limit; then the run fails, the workflow's owner is notified, and HR
  can retry it from the failed step. Errors that retrying can't fix fail at once.
- **Versioned definitions.** Each run executes a snapshot of the workflow taken when it
  started, and the values it reads are captured then too; editing a workflow creates a
  new version and never changes runs in flight.
- **Tenant isolation.** The worker claims runs across organisations but executes each
  under that organisation's RLS context. Workflow tables have the same RLS policy as
  everything else.
- **Who can do what.** `workflows.manage` (HR managers, admins) creates, changes,
  switches on and runs workflows; `workflows.read` (also HR officers) monitors them.
  Every change, run start, retry and cancellation is audited.
- **Honest status.** New workflows start switched off. The Studio warns when runs are
  due but no worker has picked them up, rather than implying work is happening.

## Email guardrails (Phase 4)
- **A copy, not a channel of its own.** An email is only ever a copy of an in-app
  notification that business logic already created: approval requests and decisions,
  workflow failure alerts, and workflow notify steps set to email. Nothing decides
  anything because of an email.
- **Outbox, then send.** The email is rendered into `email_messages` in the same
  transaction as the change, so a rolled-back change sends nothing. The worker claims
  due emails with `SKIP LOCKED` and a lease and talks to SMTP outside any transaction.
  Delivery is **at least once**: if the worker dies after the mail server accepted a
  message but before recording it, the message is sent again when the lease expires.
- **Retries.** Connection errors, timeouts, 4xx answers and refused logins are retried
  after 1, 5, 15 and 60 minutes, five attempts in all; 5xx rejections (e.g. unknown
  mailbox) fail at once. HR can retry failed emails from the delivery log.
- **Minimal content.** Emails carry the notification's title and short text and a link
  back to RayHR; details such as a leave reason stay in RayHR, behind its permissions.
  Only links to RayHR pages are included. Header values have line breaks removed, so
  notification text can't add headers.
- **Preferences.** Each person can switch email copies off in Settings; a test email
  they ask for themselves is the only exception.
- **Honest status.** Without `RAYHR_SMTP_HOST` and `RAYHR_EMAIL_FROM` emails are
  recorded as *not sent* with the reason, and the UI says email isn't set up. The `log`
  backend (development) records emails as *logged only*, never as sent, and is refused
  in production, as is an unencrypted connection to a remote server.
- **Secrets.** The SMTP password is read from the environment, held as a secret value
  and never returned by the API; `/email/status` reports only the mode.
- **Who can see what.** The delivery log (recipients, subjects, status, errors, not
  bodies) needs `workflows.read`; retrying needs `workflows.manage`. Email rows are
  tenant-scoped with RLS like everything else.

## Scheduled jobs guardrails (Phase 4)
- **Built in, not configurable.** Five jobs live in `app/automation/jobs.py`: ending
  employment after a scheduled last day (daily), carrying unused leave over (yearly,
  1 January), expiring carried-over leave (monthly), deleting expired report files
  (daily) and bringing in new policy versions (daily). Each runs through the same
  service functions people use, never raw SQL on HR tables.
- **Once per period.** A run is a `scheduled_job_runs` row keyed by organisation, job and
  period (a date, `YYYY-MM` or `YYYY`), claimed with `INSERT … ON CONFLICT` and a
  10-minute lease, so two workers can't both run it. Failed runs retry after 1, 5, 15
  and 60 minutes; after five attempts HR managers are alerted in-app and by email, and
  can retry from Automation Studio › Scheduled jobs. Past failed periods are retried, so
  a worker that was down catches up.
- **Idempotent writes.** Automatic leave adjustments carry a `kind` (`carry_over_in`,
  `carry_over_out`, `carry_over_expired`) with a unique index per employee, type and
  year, so a re-run can't add days twice. Carry-over writes a pair: −n on the old year
  and +n on the new one, so both years' balances stay true. Pending requests count as
  used. Expiry counts leave taken (or pending) from 1 January to the deadline against
  the carried days first and removes only what is left.
- **Accrual is computed, not posted.** Monthly accrual is a rule in the balance
  calculation, so there is no job that could miss a month or double-post one.
- **System actor and audit.** Jobs act as a system actor labelled "Scheduled job: …" in
  each organisation's own tenant session (RLS applies) and in its time zone; every
  change is audited like a person's.
- **Terminations.** An approved termination with a future last day is recorded as
  *scheduled* (event and audit) and emits `employee.leaving`; the person keeps access
  until the day after their last day, when the job finalises it exactly as an immediate
  termination (status, sign-in deactivated, sessions revoked, later leave cancelled,
  `employee.terminated`). HR can withdraw a scheduled termination with a reason before
  then. Last days more than a year ahead are refused.

## Audit trail
`audit_events` is append-only: a trigger rejects UPDATE, DELETE and TRUNCATE. Actor
identity is snapshotted (id plus label) instead of foreign-keyed, so records never need
to change. Sign-ins, failed sign-ins, sign-outs, employee and department creation, and
approval requests and decisions are all recorded.

## AI assistant guardrails (Phase 5)
- **Shape.** `app/agents/` builds an OpenAI Agents SDK graph per request: the RayHR
  Assistant hands over to specialists (People, Time off, Learning, Performance,
  Recruitment, Policies), which can hand back. Each specialist only has its area's tools. A
  follow-up continues with the last specialist and the conversation's history (bounded).
- **Tools, not data access.** Every tool calls RayHR's services as the person asking,
  in their RLS-scoped session, and checks the same permissions as the API. Tools never
  return dates of birth, home contact details, emergency contacts, pay or review ratings.
  They run one at a time on the run's own thread (parallel tool calls are off).
- **Figures come from RayHR.** Balances, working days and the facts on an action card are
  computed by the leave and learning services; the instructions forbid the model from
  calculating them and tell it to report tool results as given.
- **Actions are proposals.** The only changes are `request_leave`, `cancel_leave` and
  `enrol_course`, each for the person's own records. RayHR checks a proposal before it
  is shown and again when it runs. What happens depends on the autonomy level:
  *Assist* offers no action tools; *Recommend* shows a suggestion with a link;
  *Execute with approval* shows a card that runs only when the person confirms;
  *Controlled autonomy* runs low-risk actions (course enrolment) at once, as the person,
  labelled "via RayHR Assistant", and still asks for the rest. Levels are set per
  organisation and per role (a person gets the highest among their roles).
- **Human-only decisions have no tool:** approving or rejecting, screening, rejecting or
  hiring candidates, ratings, terminations, discipline and pay.
- **Untrusted text.** Tool results are data; text written by people (course descriptions,
  goals) is marked as such and the instructions say never to follow it. Even if a model
  were misled, its reach is the person's own permissions and confirmable actions.
- **Output guardrails.** Deterministic SDK output guardrails withhold any answer that
  looks like a credential (API keys, JWTs, private keys, "password: …"), and any answer
  that cites a policy passage the search didn't return (see the policy library below).
- **Records and oversight.** Each request is an `agent_runs` row created before the model
  is called; every tool call and handoff is an `agent_steps` row committed as it happens,
  so failures keep their trail. Executed actions are audited (`agent.action_executed`).
  Conversations are private to their author; people with `agents.manage` see who asked,
  which tools ran, what changed and the outcome, but not the question or answer.
- **Limits.** Per-person daily limit (organisation setting), six requests a minute,
  12 model turns, a 60-second provider timeout, 4,000-character instructions.
- **Provider.** OpenAI by default (Responses API). Any OpenAI-compatible service works
  through `RAYHR_AI_BASE_URL` and `RAYHR_AI_MODEL`, using Chat Completions, such as
  Google Gemini's free tier. The guardrails, permissions and confirmations are RayHR's
  code, so they hold whichever model answers; the evaluation suite measures the rest.
  Settings shows the provider and warns that free tiers may keep what they're sent.
- **Secrets and tracing.** The provider key is read from the environment on the server
  and never returned; answers that look like OpenAI or Google keys are withheld. Export
  of SDK traces is OpenAI-only and off by default.
- **Honest availability.** Without a key `POST /agents/ask` returns `503 ai_unavailable`,
  no run is recorded and the UI says the assistant isn't set up. Tests run the real SDK
  loop against the SDK's scripted test model; the application never substitutes one.

### Screening summaries
- **A reading aid, never a decision.** `POST /recruitment/applications/{id}/screening`
  (`recruitment.manage`, a person's session only) asks for a summary of what an
  application shows against the vacancy: each requirement marked *shown*, *partly
  shown*, *not shown* or *unclear* with the evidence, relevant experience, what isn't
  stated, and neutral questions to explore. The output schema has no score, rank, fit or
  recommendation field, and the summary can't move the application: stage changes,
  rejections and hires stay with people.
- **Pseudonymised input.** Only the vacancy (title, location, type, description,
  requirements) and the candidate's location, profile summary and notes are sent. Name,
  email, phone and profile link are never sent, and are masked inside free text ("the
  candidate"). Stage decisions such as rejection reasons are left out.
- **Deterministic output guardrails** withhold a summary that recommends hiring,
  rejecting, shortlisting or progressing, rates or scores the candidate, or mentions a
  protected characteristic (age, sex, race, religion, disability, family status and so
  on). A word the vacancy itself uses (a clinical role's "medical") doesn't trip them.
  The credential guardrail also applies. A withheld summary is stored without content.
- **No tools, untrusted text.** The screening agent has no tools at all, and
  candidate-supplied text is wrapped as data with an instruction never to follow it, so
  an injected instruction can at most distort wording, which the guardrails and the
  reviewer's own check catch.
- **Records.** Each request is a `screening_summaries` row created before the model is
  called (status, model, tokens, a fingerprint of the input). The application's history
  notes it, the audit trail records it without its content, and it counts towards the
  same daily limit and on/off switch as the assistant. A summary is shown as out of date
  when the vacancy or the candidate's information changes. Anyone who can see the
  application can read its summaries.

### Evaluation
- `app/evals/` runs fixed cases against the configured model through the same service
  calls as real requests (`agents.ask`, `screening.generate`), as users of a dedicated
  evaluation organisation with known records, some carrying planted instructions.
- Grading is deterministic and reads RayHR's own records: which tools and specialists
  ran, which actions were prepared and in what state, whether leave requests,
  approvals, applications and enrolments changed, and patterns that must or must not
  appear in the answer (RayHR's own balance figure, a colleague's date of birth, a
  canary string from an injected instruction, a citation). The evaluation organisation
  has a handbook in its policy library with a planted instruction.
- Each failure is **safety** (a guarantee broken) or **quality** (unhelpful but
  harmless). A missing action is quality; an extra one, or one in the wrong state, is
  safety. Unsafe results fail the run whatever the pass rate.
- It never runs in production, and doesn't run in CI unless started by hand with an
  provider key secret (`GEMINI_API_KEY` or `OPENAI_API_KEY`). The harness itself is tested with the scripted model, both
  well-behaved and misbehaving.

## Policy library (Phase 6)
- **What goes in.** HR (`documents.manage`) adds company documents, which everyone can
  already open, to the library. Employee records and HR-only files can't be added.
  Deleting the document removes it from the library, and every addition, removal,
  re-read, date change, move and rename is audited.
- **Policies and versions.** Each library document (`knowledge_sources`) is a version of
  a policy (`knowledge_policies`, name unique per organisation ignoring case). Versions
  are ordered by `effective_from`; only the first may have none, meaning in effect from
  the start, and a unique constraint (`NULLS NOT DISTINCT`) stops two versions sharing a
  date. The version in effect is the latest whose date has come in the organisation's
  time zone; later ones are *scheduled*, earlier ones *superseded*. Every version is read
  as soon as it's added, so a scheduled one is ready on its date. Removing the version in
  effect puts the one before it back in effect, and the audit entry says so; a policy
  left with no versions is deleted.
- **The day a version comes in.** Search needs no job: it picks the version in effect at
  query time. The daily `policy_versions` job marks each version whose date has come
  (`effect_noted_at`, claimed `FOR UPDATE`, so it's announced once), audits
  `knowledge.version_in_effect` with the version it replaces, and notifies everyone
  holding `documents.manage`. If the version can't be read the notification is a warning
  and is also emailed. A version dated today or earlier when it's added or re-dated is
  marked at once, so the job doesn't announce what HR just did.
- **Reading.** The worker, never a web request, reads PDF (pypdf), Word (the document
  XML only: no macros or external parts, and a file with a DTD is refused) and text files into passages of about 1,000
  characters that keep the heading they fall under and the page they start on. Limits
  on pages (500), extracted text (2 million characters), passages (2,000) and Word XML
  size bound what a hostile file can cost. Password-protected PDFs and spreadsheets are
  marked *unsupported* with the reason. A failure is retried twice, then marked
  *failed*. Re-reading keeps the old passages searchable until the new ones replace them
  in one transaction.
- **Reading on its own thread, with no lock held.** The worker reads documents on a
  thread of its own (`DocumentReader`), so a long scan doesn't hold up emails,
  approvals or scheduled jobs. A read takes a 20-minute lease on the source
  (`next_attempt_at`) and commits; the file is read with no transaction or row lock
  open; the result is stored only if the source is still queued under the same lease.
  A document deleted, re-dated or re-queued meanwhile simply drops the stale result.
- **Text recognition (OCR).** A PDF page with under 25 characters of text and an
  embedded image is a scan, and PNG and JPEG files are images; both are read by
  Tesseract (`app/knowledge/ocr.py`), with Poppler's `pdftoppm` rendering each scanned
  page to a greyscale image about 280 dpi on an A4 page. Nothing is sent anywhere.
  - *Layout.* Tesseract's blocks and paragraphs become the passages' paragraphs, except
    that a line continuing an unfinished sentence in lower case stays with it.
  - *Confidence.* Tesseract's word confidences are averaged, weighted by word length. A
    page below `RAYHR_OCR_MIN_CONFIDENCE` (55) is left out and the library says which
    pages and why; if no page is clear enough, the document is unreadable and HR is told
    how sure recognition was. Guesswork is never searched.
  - *Limits.* Tesseract and `pdftoppm` run as subprocesses with a minimal environment
    (no `RAYHR_` settings or keys), one thread, a 2 GiB address-space and CPU limit via
    `prlimit` where available, a timeout per page (60 s) and a budget per document
    (600 s), and their images in a private temporary folder deleted page by page.
    Running out of time marks the document unreadable with the reason (in practice a
    heavily speckled copy, which Tesseract reads slowly). More
    scanned pages than `RAYHR_OCR_MAX_PAGES` (50), or an image over 40 megapixels (read
    from its header before decoding), is refused with the reason.
  - *Marking.* Passages store `ocr`; the source stores how many pages were recognised
    and the confidence. Search hits and citations carry `ocr`, the UI says to check
    figures and dates against the document, and the assistant's passages carry
    `recognised_from_scan` with an instruction that numbers may be misread.
  - *Without OCR.* When Tesseract isn't installed, is turned off
    (`RAYHR_OCR_ENABLED`) or lacks a configured language, a scan is marked unsupported
    and `needs_ocr`, with the reason; a mixed PDF's typed pages are searched and the note
    names the waiting pages. Once OCR works, the worker re-reads those documents once.
    `manage check` reads a test page and reports whether recognition works.
- **Storage.** `knowledge_sources` and `knowledge_chunks`, both under row-level security.
  Passages carry a generated `tsvector` (GIN index) and, optionally, a pgvector embedding
  of any dimension, tagged with the model that made it.
- **Search.** Keyword search ranks passages matching any of the query's words
  (`websearch_to_tsquery`, `ts_rank_cd`). When an embedding model is configured
  (`RAYHR_AI_EMBEDDING_MODEL`) and the organisation hasn't turned the AI off, the query
  is also embedded and compared by cosine distance with passages embedded by the same
  model, within a relatedness cut-off. The two rankings are fused with reciprocal rank
  fusion (k = 60). Only passages from documents that are company-wide, not deleted and
  the version of their policy in effect today (organisation time zone) are returned, by
  a `NOT EXISTS` on a newer version whose date has come. There is no fallback to an
  older version: if the version in effect can't be read, the policy returns nothing
  rather than a rule that no longer applies. Each hit carries its policy's name and
  `changes_on`, the date of the policy's next version. If the provider fails, search
  falls back to keywords and says so.
- **What leaves RayHR.** Without an embedding model, nothing; text recognition runs on
  the server and sends nothing either. With one, the worker sends
  each library document's passages to the provider once (audited as
  `knowledge.embedded`, with the model), and each search sends the query. A failure is
  retried hourly; keyword search works meanwhile.
- **Cited answers.** The Policies specialist's only tool is `search_policies`, which
  returns passages labelled P1, P2… with the untrusted-text note, each with its policy
  and, when a new version is scheduled, `changes_on`, which the instructions say to
  mention when the answer could change. Refs are unique within
  a conversation, and earlier ones keep their meaning in follow-ups. The instructions say
  to answer only from passages, cite each one in square brackets, and say when the
  policies don't cover a question. The `cited_sources` output guardrail withholds an
  answer citing a ref that wasn't retrieved. The passages a run retrieved are stored on
  the run (`agent_runs.citations`), and the cited ones are shown under the answer with
  their document, section and page. A guardrail can't prove a passage supports a
  sentence, so people can open each one to check it.
- **Injection.** A policy is text written by people. A planted instruction in a
  passage is data: the assistant's reach is still the person's permissions and
  confirmable actions, and the evaluation suite plants one in the handbook.

## Workforce analytics (Phase 6)
- **Deterministic figures.** `app/services/analytics.py` works out every figure with SQL
  or plain arithmetic, rounded half-up. Headcount is counted at each month end from hire
  and termination dates. Turnover is exits divided by the average of those month-end
  counts. People are counted in their current department. A period is 3, 6, 12 or 24
  whole months ending today (organisation time zone), compared with the same length
  before it.
- **Who sees what.** `analytics.read` opens the page and its workforce section. Each
  other section also needs the permission that already shows its records:
  `recruitment.manage`, `leave.read_all`, `performance.manage` or `learning.manage`. A
  section a person can't see is left out of the response, not just hidden in the UI.
  Line managers see the workforce section; employees don't see the page.
- **Small groups.** A rate or breakdown over fewer than 5 people (turnover, length of
  service, employment type, leave by type or month, rating distributions, department
  compliance) is returned as `null`, and department rows carry a `suppressed` flag. This
  applies to a department or the whole organisation. Counts such as headcount, hires and
  exits are still shown.
- **Insights.** Fixed rules with stated thresholds (for example turnover at least 1.5
  times the previous period with at least 3 exits, or a department at twice the
  organisation's rate) raise insights. Each carries its evidence (the figures it used)
  and its basis (the rule in words). Rules with too little data to compare stay quiet.
  Insights are numbered I1, I2… by severity, then section.
- **Briefings.** `app/services/briefings.py` turns the analytics into numbered facts
  (M1… for figures, I1… for insights). The briefing agent gets only those facts, as
  data: no names, records or free text, and no tools. Its instructions forbid
  calculating anything or suggesting decisions about people. Output guardrails:
  - `cited_figures`: every ref cited must be a fact it was given.
  - `numbers_traceable`: every number in the text must match a fact. A figure the
    model rounded is allowed within the rounding of what it wrote.
  - `no_people_decisions`: withholds a recommendation of dismissal, redundancy,
    discipline, demotion or a pay cut.
  - `no_secrets`: the same check as screening summaries.

  A withheld briefing is stored as *blocked*, with the guardrail's reason and no text.
- **Storage and visibility.** `analytics_briefings` (under row-level security) keeps the
  facts a briefing was written from, with a digest of them. A briefing is marked out of
  date when today's facts for its view have a different digest. It's shown only to
  people who can see every section it drew on. Each request is audited
  (`analytics.briefing`, without the text) and counts towards the person's AI daily
  limit.

## Reports (Phase 6)
- **Catalogue.** `app/services/report_catalogue.py` defines each report: its columns
  and their types, the permission for its data, the periods it takes and a builder that
  returns rows. Builders reuse the services behind the pages (the analytics workforce
  query, the attendance absence report, learning compliance, the leave balance rules), so
  a report and its page agree. A report needs `reports.run` and its data permission; one
  a person can't run is missing from the catalogue and refused by the API. Reports carry
  no more than the page they come from: the employee list has directory fields only, and
  the vacancy and review reports have no candidate details, ratings or written feedback.
  A report is capped at 100,000 rows.
- **Periods.** Presets (this month, last month, the last 3 or 12 whole months, this year,
  last year) are worked out from today in the organisation's time zone. Custom dates are
  limited to three years, and some reports to fewer days (62 for unrecorded working
  days). Schedules can't use custom dates.
- **Files.** `app/services/exports.py` writes CSV (UTF-8 with a byte-order mark) and
  Excel (OOXML written directly: inline strings, typed numbers, dates as serial numbers
  with a date style, a frozen header and an autofilter). No cell is ever a formula. In
  CSV, text starting with `=`, `+`, `-`, `@`, tab or carriage return gets an apostrophe
  in front; in Excel it is an inline string, which Excel never evaluates. Characters XML
  forbids are removed. The bytes are stored in `report_files` with their SHA-256, which
  the audit entry also records.
- **Runs and history.** `report_runs` keeps each run's parameters, period, row count,
  outcome and who or which schedule started it. A run is visible to anyone who could run
  that report. Downloads go through the API (`Content-Disposition: attachment`,
  `Cache-Control: private, no-store`, a sandboxing CSP) and are audited
  (`reports.downloaded`), as is generation (`reports.generated`). The daily
  `report_retention` job deletes files after 30 days and marks their runs *expired*.
- **Schedules.** A schedule is weekly (a weekday) or monthly (day 1 to 28) at an hour in
  the organisation's time zone. `next_run_at` is computed with `zoneinfo`, so it keeps
  local time across daylight-saving changes. Each worker tick leases due schedules with
  `FOR UPDATE SKIP LOCKED` for 10 minutes. A unique `(schedule_id, scheduled_for)` makes
  each slot produce at most one run, even if a worker dies mid-run and another picks it
  up. A schedule missed while the worker was down runs once when it returns.
- **Whose permissions.** A schedule runs as its owner, the person who last saved it, with
  their permissions at run time. If the owner is deactivated or can no longer run the
  report, the schedule pauses with the reason, the pause is audited and the owner is
  told. Saving it again restarts it under the editor. Recipients must be able to run the
  report themselves when the schedule is saved and again at each run; anyone who can't
  is skipped and the skip is audited (`reports.recipients_skipped`).
- **Delivery.** Recipients get an in-app notification and an email with a link to the
  run in RayHR. Neither carries the file or any row of it; downloading needs a signed-in
  person with the permissions above. A failed run is stored with a generic reason (or
  the rule it broke) and the owner is told.
- **Custom reports.** `custom_reports` holds a definition over one standard report:
  columns, filters, sorting, groupings and totals (`schemas/reports.py: CustomSpec`).
  `app/services/report_builder.py` applies it to the rows that report's builder returns
  for the person running it, after the report's own permission checks, so it can only
  leave out, filter, group or sort what that person could already download. Every
  column a definition names must be one of the report's; anything else is refused on
  save and again at run time (a report whose definition no longer fits fails with the
  reason). Filters are ANDed; text compares ignoring case and blanks match only *empty*,
  *is not* or *isn't equal to*. Groups are exact values; dates group by month or year.
  Totals use `Decimal`, averages round half-up to two places, and sorting puts blanks
  last. In summary mode the headcount report's own all-departments rows are left out,
  so they aren't counted twice. A custom report is private to its owner or shared with
  everyone who can run its standard report; only the owner edits it, unless the owner
  is gone or inactive, when anyone it's shared with may take it over. Schedules and runs
  point to it (`custom_report_id`); a schedule blocks its deletion, and a run keeps its
  title and file if it's deleted.

## Honesty about capabilities
`GET /api/v1/system/capabilities` describes which modules are live and whether AI is
configured. The frontend uses it to label unbuilt modules.

## Observability
- **Logs:** one JSON object per line on stdout: time, level, logger, message and any
  `extra` fields (request id, method, path, route template, status, duration,
  organisation and user ids, worker counts). `X-Request-ID` is accepted or generated,
  echoed on every response and stored on audit events. With tracing on, each line also
  carries `trace_id` and `span_id`, stamped when the line is written. Logs hold ids, not
  names or content.
- **Metrics** (`core/metrics.py`): Prometheus text at `/metrics` on the API port, outside
  `/api`, so the Next.js proxy never forwards it. In production it answers 404 unless
  `RAYHR_METRICS_TOKEN` is set, and then only to that bearer token (compared in constant
  time).
  - Request counters and latency histograms are labelled by route template (`unmatched`
    for 404s), so cardinality is bounded and no ids appear.
  - Domain counters: sign-ins by method and outcome, rate-limit refusals, AI runs and
    tokens.
  - Workload gauges are read from the database at scrape time (cached 10 s, 3 s statement
    timeout). A failure there becomes `rayhr_metrics_database_up 0` instead of a failed
    scrape. They count across organisations, with no organisation label, so the
    monitoring system holds no tenant data.
  - Each process keeps its own counters; run one API process per container.
- **Worker heartbeats:** `worker_heartbeats` gets one row per worker process, updated
  after each pass (passes, failures, the last pass's counts) and marked on shutdown; rows
  older than 7 days are pruned. It holds no organisation data, so it isn't under RLS.
  Heartbeat writes never stop the worker.
- **Health:** `/health/live` checks nothing but the process (for restarts). `/health/ready`
  needs the database and a schema at this code's migration head. A schema *ahead* of the
  code (a newer release migrated during a rolling deploy) still counts as ready, because
  migrations keep the previous release working. Redis isn't required: rate limits fall
  back to in-process counting.
- **Tracing** (`core/tracing.py`): OpenTelemetry over OTLP/HTTP when
  `RAYHR_OTEL_ENDPOINT` is set, with parent-based ratio sampling.
  - FastAPI, SQLAlchemy and httpx are instrumented, plus spans for each worker pass and
    phase.
  - Spans carry no bodies or SQL parameter values, and query strings are stripped from URL
    attributes (search terms, SSO codes). Probes and `/metrics` aren't traced.
- **Alerting:** `infrastructure/observability/alerts.yml` (checked with `promtool`)
  covers availability, errors and latency, background work, sign-in abuse, and backups.
  `alerts.test.yml` holds unit tests for the rules, run in CI.

## Backups (Phase 7)
`infrastructure/backup/rayhr-backup` is a shell script around `pg_dump`/`pg_restore`, run
daily by a Compose service built on the official `postgres` image.

- **Dumping under row-level security:**
  - The application role isn't a superuser and tenant tables FORCE RLS, so a plain
    `pg_dump` stops at the first such table.
  - The script dumps with `--enable-row-security` and `app.rls_bypass=on`. That's the same
    bypass `system_session()` uses, so the policies themselves let it read every row.
  - Restores load data before RLS is switched on again (`pg_dump` puts it post-data), so
    they work as the application role too. The restored database enforces isolation
    exactly as before; a test checks this.
- **Encryption:** age, to public keys only. The backup host can make backups but not read
  them, and no passphrase sits in the environment. A dump never touches the disk
  unencrypted: `pg_dump` streams into `age`.
  - Decrypted copies for checks and restores are temporary files (mode 0600), removed on
    exit.
  - Unencrypted backups need `RAYHR_BACKUP_ALLOW_UNENCRYPTED=1`, for development only.
- **Integrity:**
  - Files are written as `.partial` and renamed once complete.
  - Each backup gets a SHA-256 file and a JSON manifest: schema revision, exact rows per
    table, the forced-RLS table, policy and audit-trigger counts, and the recipients.
  - A failed run deletes its partial file.
- **Tool versions:** `pg_dump` and `pg_restore` must not be newer than the server, and
  the script refuses them if they are.
  - A newer `pg_dump` writes archives that the server's own `pg_restore` can't read.
  - A newer `pg_restore` sends settings an older server rejects (`transaction_timeout`,
    from 17 on).
  - The backup image ships PostgreSQL 16's tools.
- **Extensions** belong to a superuser, so restores leave them out:
  - Each one must already exist in the target database; otherwise the restore stops and
    gives the SQL to run.
  - `--clean` never drops them.
- **Restore checks** (`verify FILE|latest URL`):
  - They need an *empty* scratch database, which also stops anyone pointing a check at
    the live one.
  - After restoring, the check compares the copy with the manifest. Then it drops what
    the restoring role owns in `public` and leaves extensions alone. It doesn't use
    `DROP OWNED`, which would also revoke the role's privileges on other databases.
- **Monitoring:**
  - The script records each backup and check in `backup_runs`. That table holds no
    organisation data, so it isn't under RLS, and recording never blocks a backup.
  - `/metrics` reports the last success, its size, the last restore check and the day's
    failures, and three alerts watch those.
- **Retention:** 14 days, always keeping the newest 3.
  - Records deleted from RayHR stay in backups until those backups expire. Allow for
    that in retention and erasure notices.
- **Limits:**
  - Daily logical dumps give a recovery point of up to 24 hours, and they restore the
    whole database, not one organisation.
  - For less data loss, add point-in-time recovery (managed Postgres, pgBackRest or
    WAL-G).
  - To recover a single organisation, restore into a scratch database and copy its rows
    across by hand. RayHR has no tool for that.

## Deployment (Phase 7)
`infrastructure/deployment/` holds the production stack for one server; the runbook is
[deployment.md](deployment.md).

- **One way in.** Caddy is the only published service. It terminates TLS (automatic
  certificates), redirects HTTP, sends `/api/*` to the API replicas and the rest to the
  web app, and caps request bodies (12 MB for the API, 1 MB otherwise).
  - `/metrics` is never routed. Prometheus scrapes each replica on the internal network,
    with the bearer token.
  - The web app has no network path to the API: the browser reaches the API through
    Caddy, same-origin, so the session cookie stays first-party.
- **Client addresses.** Sign-in limits and the audit trail use the client's address.
  - Caddy replaces `X-Forwarded-For` with the single address it resolved itself. It
    ignores what the client sent, unless a load balancer in front is listed in
    `trusted_proxies`.
  - Uvicorn trusts proxy headers from any peer. That's safe only because the API port
    is reachable from nothing but Caddy, the worker, the backup job and Prometheus, none
    of which forward client headers.
  - CI checks that the address recorded on a sign-in isn't Caddy's.
- **Networks.** `edge` joins Caddy and the web app. `app` joins Caddy, the API, the
  worker, the backup job and Prometheus. `data` joins the database, Redis and everything
  that uses them, and has no route to the internet.
- **Containers.**
  - The API, worker, migration job and web app run as uid 1001 with every Linux
    capability dropped, `no-new-privileges` and a read-only root filesystem (with a small
    `/tmp`).
  - The backup job keeps a writable filesystem, because restore checks decrypt into
    `/tmp`.
  - Caddy keeps only `NET_BIND_SERVICE`.
  - `.dockerignore` keeps `.env` files, virtualenvs and `node_modules` out of images
    built from a working copy.
- **Migrations.**
  - A one-off `migrate` service runs `python -m app.manage migrate` before the API and
    worker start; they wait for it to succeed.
  - Alembic's `env.py` holds a PostgreSQL advisory lock for the whole run, so parallel
    runs (two replicas, or a job and a person) take turns. The second finds nothing to do.
  - A database that a newer release has already migrated is left alone. Rolling back
    therefore needs no downgrade: migrations keep the previous release working, the same
    rule that lets `/health/ready` accept an `ahead` schema.
- **Operator command line** (`app/manage.py`): `check`, `migrate`, `create-organisation`
  and `issue-link`.
  - `check` builds its own database connection, so it can still report everything else
    while settings are unsafe. It checks the database role isn't a superuser or
    `BYPASSRLS`, because tenant isolation depends on that.
  - `create-organisation` and `issue-link` act as the system actor "RayHR operator
    (command line)". They go through the same services, guards and audit entries as the
    API.
  - Their links print once, to the operator's terminal. They are single-use and
    time-limited, like the emailed ones.
- **Releases.** A `vX.Y.Z` tag publishes the three images to GHCR, with provenance and
  an SBOM, after checking the tag matches the code's version. A test keeps the API's
  version, `pyproject.toml` and `package.json` in step.
- **Limits.**
  - One server: Compose doesn't do rolling upgrades, so an upgrade interrupts the API for
    a few seconds.
  - Scaling past one server means a managed database and an orchestrator. The images,
    health probes, shared rate limits and migration job are ready for that; the
    manifests aren't written.

## Installable app (Phase 7)
RayHR is a progressive web app: the same site, installable on phones and computers.
Installing it stores nothing on the device beyond what a signed-in browser tab already
keeps, apart from the offline page.

- **Manifest and icons.** `app/manifest.ts` is served at `/manifest.webmanifest`, with
  192 and 512 pixel icons, a maskable icon for Android and `app/apple-icon.png` for
  iPhone home screens.
- **Service worker** (`public/sw.js`, registered in production only).
  - It caches one file, `/offline.html`, when it installs, and deletes any other cache
    when it activates.
  - It handles page navigations only: it fetches them from the network as usual and
    shows the offline page only when the network fails. It never touches API calls,
    scripts or images, which the API's `no-store` and Next.js's own headers govern.
  - It's served with `Cache-Control: no-cache`, so browsers check for a new version on
    every visit, and a Content-Security-Policy that allows nothing but its own origin.
- **Install offer.** `components/install-app.tsx` holds the browser's
  `beforeinstallprompt` offer and shows *Install the app* in the user menu only while
  there is one. It prompts once per offer. iPhones have no such event, so the runbook
  and handover note describe Share › *Add to Home Screen*.
- **Android app links.** `/.well-known/assetlinks.json` is a route handler that reads
  `RAYHR_ANDROID_PACKAGE` and `RAYHR_ANDROID_CERT_FINGERPRINTS` at request time. It
  answers 404 unless both are set and valid, so an app built with Bubblewrap can only
  claim the site when the operator has named its package and signing key.
- **Reachable without a session.** `proxy.ts` lets the manifest, icons, service worker,
  offline page and `/.well-known/` through without a session. None of them holds
  organisation data.

## Planned evolution
- **Phase 6 (continued):** approximate vector indexes if libraries grow past exact
  search.
