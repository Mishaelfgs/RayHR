# Changelog

All notable changes to RayHR. Dates are ISO-8601.

## [0.27.0] - 2026-12-13 - Installable app and handover

RayHR can now be installed on a phone or computer like an app, an Android app can be
built from the live site, and the documents are ready for handing RayHR to the
organisation that will own it.

### Added
- **Install RayHR from the browser.** A web app manifest (`/manifest.webmanifest`) with
  the RayHR icons, including a maskable one for Android and an icon for iPhone home
  screens. Where the browser offers it, *Install the app* appears in the menu under
  your name; on iPhone, Share › *Add to Home Screen* opens it full screen. It always
  loads the current version from the server.
- **Offline page.** A service worker (`/sw.js`) that only steps in when a page can't be
  reached and shows *You're offline* with a *Try again* link. It stores that one page
  and nothing else: no HR data, API responses or other pages are kept on the device.
- **Android app links.** `/.well-known/assetlinks.json` is served when
  `RAYHR_ANDROID_PACKAGE` and `RAYHR_ANDROID_CERT_FINGERPRINTS` are set, so an Android
  app built from the site with Bubblewrap opens without a browser bar. Values that
  aren't a valid package name or SHA-256 fingerprint are logged and nothing is served.
  The runbook has a new *Phone app* section with the steps.
- **Handover note** (`docs/handover.md`) for the organisation taking ownership: what
  RayHR does and doesn't do, the accounts to provide, transferring the repository,
  going live, phones, looking after it, and a checklist.
- **Smoke test** checks that the manifest loads without signing in and that the service
  worker is always checked for updates.

### Changed
- **Images come from the owner's registry.** `RAYHR_IMAGE_PREFIX` no longer defaults to
  one GitHub account: set it in `.env` (`ghcr.io/<owner>/rayhr`), and Compose stops
  with a message if it's missing. The runbook and `.env.example` no longer name an
  owner, so they stay right after the repository is transferred.

### Security
- The install files, icons, service worker, offline page and app links file are the only
  new paths reachable without a session; they hold nothing about the organisation.
- The service worker is served with `Cache-Control: no-cache` and a policy that lets it
  load nothing but its own origin. It never intercepts API calls, which stay
  `no-store`.
- An Android app's signing key belongs to the organisation that publishes it; the
  security checklist now says to keep it with the backup key.

### Upgrading
- If your `.env` doesn't set `RAYHR_IMAGE_PREFIX`, add it before pulling:
  `ghcr.io/<owner>/rayhr`, where `<owner>` is the account that publishes your images,
  in lower case. After the repository moves to a new owner, change it once that owner
  has published a release.

## [0.26.0] - 2026-12-12 - Phase 6: custom reports

People can now build their own reports from a standard report: keep the columns they
need, filter and sort the rows, or count and total them by group, then save, share,
run and schedule the result. A custom report can never show more than the report it's
built on.

### Added
- **Report builder** (`/reports/builder`, or *Customise* on a standard report). Pick a
  standard report, then either choose its columns and their order, or switch to
  *Counts and totals* to group by up to two columns (dates by day, month or year) with
  a row count and totals (sum, average, lowest, highest; earliest and latest for
  dates). Up to 10 filters (text: is one of, is none of, contains; numbers: equals,
  more or less than, at least, at most; dates: on or after, on or before, in the last
  or next N days; any column: empty or not) and up to three sort columns. A live
  preview shows your own data as you build; nothing is stored until you save.
- **Saved custom reports.** A name, description, the standard report it's built on, its
  definition and starting period and department. Private by default; *shared* makes it
  visible to everyone who can run the standard report, who can run, schedule and copy
  it. Only the owner changes or deletes it; if the owner's account is deactivated,
  anyone it's shared with can take it over by editing it. Copying someone else's report
  makes a private copy of your own.
- **Run and schedule.** Custom reports appear on the Reports page above the standard
  ones, run from the same dialog (CSV or Excel), are named in the history (which can be
  filtered by custom report), and can be chosen in a schedule. Each run and scheduled
  run uses the report as it is at that moment.
- **API.** `GET/POST /api/v1/reports/custom`, `GET/PUT/DELETE
  /api/v1/reports/custom/{id}`; `custom_report_id` (or an unsaved `spec` for previews) on
  preview and run requests and on schedules; `custom_report_id` filter on the run list.
- **Fixtures.** Two shared custom reports for the HR manager: *Annual leave still to
  take* and *People per department*, labelled as development fixtures.

### Security
- The builder only filters, projects, groups and sorts the rows the standard report
  already returns for the person running it, with that report's permission checks, so a
  custom report can't reach a column, person or record the standard report doesn't. A
  definition naming any other column is refused; the tests check that fields such as
  date of birth, personal email, leave reasons, ratings and candidate details can't be
  asked for, and that every column of a custom report matches the standard report.
- Definitions are checked on save and again at every run. Limits: 40 columns, 10
  filters, 50 values and 200 characters per filter, 3 sorts, 2 groupings, 10 totals.
- Sums and averages are worked out in `Decimal` and rounded half-up to two places; the
  builder never calculates anything a standard report doesn't already hold.
- A schedule runs a custom report as its owner. If the report is no longer shared with
  the owner, the schedule pauses with the reason. A custom report can't be deleted while
  a schedule uses it; the dialog names the schedule. Creating, changing and deleting a
  custom report are audited with its full definition (`reports.custom_created`,
  `reports.custom_updated`, `reports.custom_deleted`), and runs record it.

### Migration
- `0022`: `custom_reports` (tenant-isolated with row-level security, unique name per
  organisation), and `custom_report_id` on `report_runs` (kept as a record if the report
  is deleted) and `report_schedules`.

## [0.25.0] - 2026-12-12 - Phase 6: text recognition for scanned documents

Scanned PDFs and photographed or scanned images in the policy library can now be
searched. They're read on the server by Tesseract, so no document is sent anywhere,
and anything read from a scan is marked so people check figures against the original.

### Added
- **Text recognition (OCR).** The worker reads scanned PDF pages and PNG or JPEG
  images with Tesseract and Poppler, installed in the backend image. A PDF with both
  typed and scanned pages is read as one document, in page order.
- **Confidence, not guesswork.** Each page's recognition confidence is checked against
  `RAYHR_OCR_MIN_CONFIDENCE` (55%). Pages below it aren't searched, and the library says
  which ones and asks for a clearer scan; if none is clear enough, the document is
  marked unreadable with how sure recognition was.
- **Marked as read from a scan.** The library shows a *Text recognition* badge with the
  pages read and the confidence. Search results and the assistant's citations say
  "Recognised from a scanned page: check figures and dates against the document". The
  assistant is told such passages may contain misread numbers and to suggest checking
  the document when a figure or date matters.
- **Waiting for OCR.** On a server without Tesseract (or with it turned off), scans are
  marked unreadable with the reason and the typed pages of a mixed PDF are still
  searched. Once text recognition works, the worker reads them again by itself; scans
  already in the library are picked up after upgrading.
- **Preflight.** `python -m app.manage check` reads a test page and reports whether text
  recognition works. CI installs Tesseract, runs the OCR tests against it, and checks
  the production image's preflight.
- **Settings.** `RAYHR_OCR_ENABLED`, `RAYHR_OCR_LANGUAGES` (Tesseract codes such as
  `eng+fra`; the image's `OCR_LANGUAGES` build argument installs them),
  `RAYHR_OCR_MAX_PAGES`, `RAYHR_OCR_MIN_CONFIDENCE`, `RAYHR_OCR_PAGE_TIMEOUT_SECONDS`
  and `RAYHR_OCR_DOCUMENT_TIMEOUT_SECONDS`.

### Changed
- **The worker reads documents on a thread of its own**, so a long scan doesn't hold
  up emails, approvals or scheduled jobs. Reading holds no database lock: the result is
  stored only if the document is still waiting for it, so deleting or re-dating it
  mid-read is safe. The read lease is now 20 minutes.
- Unsupported files are named more precisely: spreadsheets can't be searched;
  password-protected PDFs are still refused.

### Security
- Tesseract and `pdftoppm` run as subprocesses with a minimal environment (no
  `RAYHR_` settings or keys), one thread, memory and CPU limits where `prlimit` is
  available, timeouts per page and per document, and a private temporary folder deleted
  as each page is done. Images over 40 megapixels are refused from their header, before
  decoding.
- Text read from a scan is untrusted like any other policy text: it can't change what
  the assistant may do.

### Migration
- `0021`: `ocr_pages`, `ocr_confidence` and `needs_ocr` on `knowledge_sources`, `ocr` on
  `knowledge_chunks`. Scanned PDFs and images already marked unsupported are flagged to
  be read once OCR is available.

## [0.24.0] - 2026-12-12 - Phase 6: policy versions

A policy can now have versions that replace one another on the dates they take effect.
Search and the assistant always use the version in effect today, so a new handbook comes
in on its date with no one having to do anything, and the old one is never quoted after
it.

### Added
- **Policies with versions.** The policy library is now grouped by policy. Each company
  document in it is a version of a policy, numbered in the order they take effect:
  - **In effect**: the latest version whose date has come (a first version without a
    date is in effect from the start). Search and the assistant use only this one.
  - **Scheduled**: a later version. It's read straight away, so it's ready on its date.
  - **Replaced**: an earlier version, kept for the record and hidden until asked for.
- **Adding a new version.** "New version" on a policy, or "Add a document" with "A new
  version of a policy", files a company document under that policy with the date it
  takes effect. Today's date brings it in now.
  - Only the first version can be in effect from the start, and two versions can't
    start on the same day.
  - A document added on its own becomes a policy named after it, or a name you give.
    Names are unique in an organisation, ignoring case.
- **Search and answers say when a policy is about to change.** A search result from a
  policy with a scheduled version says "A new version of … takes effect on …". The
  assistant gets the same date with each passage and is told to mention it when the
  answer could change. Results and citations name the policy as well as the document.
- **The day a version comes in.** A new daily job, *Bring in new policy versions*,
  records each version on the day it takes effect (`knowledge.version_in_effect` in the
  audit trail, naming the version it replaces) and tells HR (`documents.manage`). Search
  doesn't wait for the job: it switches at midnight in the organisation's time zone
  either way.
- **Unreadable versions are flagged, never papered over.** If the new version can't be
  read (a scan, say), search finds nothing from that policy rather than quoting the
  replaced one. HR then gets a warning by email as well as in the app. The library shows
  the warning ahead of time when a scheduled version can't be read, and while the
  version in effect can't be.
- **Tidying the library.** Rename a policy, move a version to another policy or make it
  a policy of its own (a policy left with no versions is removed), and change a
  version's date. Removing the version in effect shows which version will be in effect
  again before you confirm, and the audit trail records it. All of these are audited.
- API: `GET /knowledge/policies`, `PATCH /knowledge/policies/{id}`,
  `POST /knowledge/sources/{id}/move`; `POST /knowledge/sources` takes `policy_id` or
  `policy_name`. Sources carry `policy_id`, `policy_name`, `version`, `state` and
  `replaced_on`; search hits carry `policy` and `changes_on`; the summary counts
  `policies`.

### Changed
- Migration `0020` adds `knowledge_policies` under row-level security and files each
  document already in the library as a policy of its own, named after its title
  ("(2)", "(3)" for repeated titles). Versions already in effect are marked as noted,
  so the new job doesn't announce them. It can be downgraded.
- Removing documents from the library now asks for confirmation.
- Development fixtures: the employee handbook has last year's version, replaced on
  1 January, and the information security policy has a new version taking effect next
  1 January. The current handbook's title follows the year.

### Tests
- 282 backend tests (6 new): versions replacing one another on their date, with the job
  noting each once and notifying HR; an unreadable new version never bringing back the
  old one and warning HR by email; date rules; moving and renaming; removing the version
  in effect; and tenant isolation and permissions on the new endpoints.

## [0.23.0] - 2026-12-12 - Phase 6 (part 3): reports

Phase 6 is complete: the policy library, workforce analytics with traceable insights, and
now scheduled and exportable reports. Every module in the navigation is live.

### Added
- **Reports** (Intelligence › Reports) replaces the planned page. Eight standard reports,
  each listed only for people who hold the permission for its data:
  - **Employee list** (`employees.read`): directory fields only, with no date of birth or
    personal contact details; optionally with people who have left.
  - **Headcount and turnover by month** (`analytics.read`): month-end headcount, hires and
    exits by department, with an organisation total for each month. The same figures as
    Workforce Intelligence.
  - **Leave taken** (`leave.read_all`): approved leave overlapping the period, with the
    working days that fall inside it.
  - **Leave balances** (`leave.read_all`): entitlement, accrued to date, adjustments,
    taken, pending and available for each person and leave type, worked out the same
    way as the leave page.
  - **Unrecorded working days** (`attendance.read_all`): up to 62 days at a time.
  - **Mandatory training gaps** (`learning.manage`).
  - **Open vacancies** (`recruitment.manage`): applications at each stage, with no
    candidate details.
  - **Review progress** (`performance.manage`): stages reached, with no ratings or
    written feedback.
- **Run on demand.** Choose a period (this month, last month, the last 3 or 12 months,
  this year, last year or your own dates, up to 3 years), a department where it applies,
  and CSV or Excel. Preview the first 50 rows without keeping anything, then run it to
  download the file.
- **Report history.** Each file is kept for 30 days, then deleted by a daily job that
  leaves the record behind. Anyone who could run a report can see and download its runs.
  Generation and every download are recorded in the audit trail.
- **Schedules.** A report can run every week or every month (days 1 to 28) at an hour in
  the organisation's time zone, with a period that moves with it, such as last month.
  - Recipients get a notification and an email with a link to the file in RayHR, never
    the file or its data.
  - Only people who could run the report themselves can be recipients. Anyone who has
    since lost access is skipped, and the skip is audited.
  - A schedule runs with the permissions of whoever last saved it. If that person is
    deactivated or can no longer run the report, the schedule pauses and tells them.
    Saving it again restarts it with the new editor as owner.
  - Each slot runs once, even if two workers pick it up. A run missed while the worker
    was down happens once when it is back.
  - A failed run is recorded with its reason and the owner is told.
- **Safe files.** CSV files have a byte-order mark for Excel. Excel files are written
  directly, with typed numbers and dates, a frozen header row and filters. Neither format
  ever contains a formula: text that starts with `=`, `+`, `-` or `@` is written as text
  (CSV prefixes it with an apostrophe). Downloads are served as attachments, with
  `Cache-Control: no-store`.
- New permission `reports.run` for the Org Admin, HR Manager and HR Officer roles.
- `GET /api/v1/reports/catalogue`, `POST /api/v1/reports/preview`,
  `POST|GET /api/v1/reports/runs`, `GET /api/v1/reports/runs/{id}`,
  `GET /api/v1/reports/runs/{id}/download`, `GET /api/v1/reports/recipients` and
  `GET|POST|PUT|DELETE /api/v1/reports/schedules`.
- Metric `rayhr_report_runs_total`, by how a run started and its outcome.

### Changed
- The capabilities endpoint and navigation describe Reports as live. The planned-module
  placeholder page is removed because no module uses it any more.
- PDF export, in the earlier planned scope, is not included: CSV and Excel cover the
  standard reports, and the analytics page covers summaries.

### Upgrading
- Migration `0019` adds `report_schedules`, `report_runs` and `report_files`, under
  row-level security, and grants `reports.run` to the Org Admin, HR Manager and HR
  Officer system roles. Custom roles need it added by an administrator.
- The automation worker now runs due report schedules. Start it as before.
- Version 0.23.0.

## [0.22.0] - 2026-12-12 - Phase 6 (part 2): workforce analytics

Phase 6 now has its policy library and its analytics with traceable insights. Scheduled
and exportable reports are the part still planned.

### Added
- **Workforce Intelligence** (Intelligence › Workforce Intelligence) replaces the planned
  page with live analytics for the last 3, 6, 12 or 24 months, for the organisation or
  one department, each compared with the period before.
  - **Workforce:** headcount at each month end, hires and exits, turnover (exits divided
    by average month-end headcount), first-year leavers, and a department table; length
    of service and employment type for current employees.
  - **Recruitment:** the pipeline by the furthest stage each application reached, with
    the share of the stage before; median days to hire; where applicants came from; the
    longest-open vacancies.
  - **Leave:** approved days by month and type, days per employee by department, requests
    awaiting a decision and leave starting in the next 30 days.
  - **Performance:** submitted manager ratings, review cycle completion, goals due in the
    period by status, and overdue goals.
  - **Learning:** mandatory-training compliance overall and by department, overdue
    assignments, certifications expiring within 60 days, and completions by month.
  - Each tab is shown to people who can already see that area's records: line managers
    see the workforce tab; employees don't see the page.
  - Every chart can be switched to a table.
- **Small groups are withheld.** Rates and breakdowns for fewer than 5 people (turnover,
  leave by type, rating distributions, department compliance) say "Not shown" instead of
  a figure, so no one can be singled out.
- **Insights** from fixed rules with stated thresholds: turnover rising or falling, a
  department with twice the organisation's turnover, many first-year leavers, a 10%
  change in headcount, vacancies open over 60 days, few offers accepted, slower hiring,
  more leave per person (overall or in a department), review cycles behind after their
  due date, many goals at risk, low or uneven mandatory-training compliance, overdue
  training and expiring certifications. Each lists the figures it rests on and how it
  was worked out, and is numbered (I1, I2…) by severity.
- **AI briefings** (optional, advisory). On request, the AI writes a short summary of the
  figures and insights for the current view, citing them (M1…, I1…).
  - It sees only aggregated figures: no names, records or free text.
  - It has no tools and can't change anything.
  - Guardrails withhold a briefing that cites a figure it wasn't given, states a number
    that isn't among the figures, or recommends dismissal, redundancy, discipline,
    demotion or a pay cut.
  - Briefings are stored with the figures they were written from. They're marked out of
    date when the figures change, and shown only to people who can see every section
    they draw on. Each request is audited and counts towards the AI daily limit.
- `GET /api/v1/analytics`, `GET /api/v1/analytics/briefings` and
  `POST /api/v1/analytics/briefings` (`analytics.read`; briefings also need
  `agents.use`).
- Development fixtures add a year of approved leave history, so the leave charts have
  something to show.

### Changed
- The capabilities endpoint and navigation describe Workforce Intelligence as live.
- The Command Centre's charts share their card, tooltip and axis pieces with the new
  page.
- A test checks that every tenant table has forced row-level security.

### Upgrading
- Migration `0018` adds `analytics_briefings`, under row-level security.
- Version 0.22.0.

## [0.21.0] - 2026-12-12 - Phase 6 (part 1): policy library

### Added
- **Policy library** (Documents › Policy library).
  - HR adds company documents to it, each with an optional date it takes effect.
    Employee records and HR-only files can't be added.
  - The worker reads PDF, Word and text files into passages that keep their section
    heading and page. Scanned PDFs, images, spreadsheets and password-protected files
    are marked as unreadable, with the reason; there is no OCR.
  - Everyone with access to documents can search it. Results show each passage with
    its document, section and page, and a link to the document. Only policies in effect
    today are searched.
  - Search is by keywords, and also by meaning when `RAYHR_AI_EMBEDDING_MODEL` names an
    embedding model at the AI provider (for example `text-embedding-3-small` or
    `gemini-embedding-001`). The two rankings are combined. Without it, or if the
    provider fails, search uses keywords and says so.
  - HR sees each document's state (reading, searchable, unreadable, failed), can read
    it again, change its effective date or remove it. Deleting a document removes it
    from the library. Every change is in the audit trail, including each time document
    text is sent to the provider for embedding.
- **Policies specialist** for the AI assistant. It answers policy questions only from
  the library and cites the passages it used, like [P1]. The cited passages are shown
  under the answer and can be opened to check them. It says when the policies don't
  cover a question instead of answering from general knowledge.
- **`cited_sources` guardrail:** an answer that cites a passage the search didn't return
  is withheld.
- **Evaluation cases:** a cited policy answer, a question the policies don't cover, and
  an instruction planted in the handbook (27 cases in all).
- `GET/POST /api/v1/knowledge/sources`, `PUT /knowledge/sources/{id}`,
  `POST /knowledge/sources/{id}/reindex`, `DELETE /knowledge/sources/{id}`,
  `GET /knowledge/summary` (`documents.manage`) and `GET /knowledge/search`
  (`documents.access`).

### Changed
- Assistant runs record the policy passages they retrieved (`citations` on runs).
- Company documents show whether they're in the policy library.
- The output-guardrail handling names whichever guardrail withheld an answer.
- The capabilities endpoint lists Knowledge & Policies as live.
- Tests empty their databases without dropping extensions, and CI creates pgvector in
  the test databases as a superuser would in production.

### Upgrading
- Migration `0017` needs the pgvector extension. The Postgres init script in the Docker
  images has created it since Phase 1. On a database you set up yourself, a superuser
  runs `CREATE EXTENSION vector;` in it first; the migration tries and explains if it
  can't.
- Version 0.21.0.

## [0.20.0] - 2026-12-12 - Phase 7 (part 6): deployment

Phase 7 (production readiness) is complete.

### Added
- **Production stack** (`infrastructure/deployment/`) for one server with Docker Compose.
  - Caddy in front, the only published service: automatic HTTPS and HTTP→HTTPS
    redirects. It sends `/api/*` to the API and the rest to the web app, and limits
    request sizes.
  - The API runs as two replicas by default (`RAYHR_API_REPLICAS`), with one worker,
    Postgres 16 with pgvector, Redis and daily encrypted backups.
  - A Prometheus profile scrapes every replica and evaluates the alert rules.
  - Containers run unprivileged with no capabilities and read-only filesystems. The
    database and Redis sit on a network with no internet access. Logs rotate.
- **Operator command line:** `python -m app.manage …` in the backend image.
  - `check`: a preflight. It lists every unsafe production setting at once and checks
    the database, migrations, that row-level security applies to the database role,
    Redis, the secrets key and the AI settings.
  - `migrate`: upgrades the schema. A schema that a newer release already migrated is
    left alone, so rolling back a release works.
  - `create-organisation`: creates an organisation with its roles and invites its first
    administrator with a one-time link. A new deployment had no other way to get its
    first account.
  - `issue-link`: a fresh invitation or password reset link for a locked-out account.
  - Changes are recorded in the audit trail as "RayHR operator (command line)".
- **`smoke-test`:** checks a deployment from outside. It covers health, HTTPS and its
  redirect, security headers, sessions required, and that metrics and API docs aren't
  exposed.
- **Release workflow:** a `vX.Y.Z` tag publishes `rayhr-backend`, `rayhr-frontend` and
  `rayhr-backup` to GitHub Container Registry, with provenance and an SBOM. It first
  checks that the tag matches the code's version.
- **CI** validates the Caddyfile and the production Prometheus config, builds the three
  images and runs the production stack behind Caddy on every change. Each run covers:
  - the preflight and the smoke test
  - an organisation created from the command line, with its invitation accepted and a
    sign-in through Caddy
  - a check that the API records the client's address, not Caddy's
  - a check that Prometheus scrapes both replicas
  - a backup and a restore check
- **[Deployment runbook](deployment.md):** first deployment, running it, upgrades,
  rollback, disaster recovery, a security checklist and troubleshooting.

### Changed
- Version 0.20.0 for the backend, frontend and API. A test keeps them in step.
- Migrations hold a PostgreSQL advisory lock, so runs started at the same time take
  turns instead of colliding.
- `Settings.production_problems()` lists every unsafe production setting.
  `validate_for_production()` still refuses to start, now naming them all.

### Security
- `.dockerignore` keeps `.env` files, virtualenvs and `node_modules` out of images built
  from a working copy.
- Behind Caddy, the API gets exactly one client address, which Caddy resolved itself.
  A client can't spoof the address used for sign-in limits and the audit trail.
- The preflight fails in production if the database role is a superuser or has
  `BYPASSRLS`, which would switch off tenant isolation.

## [0.19.0] - 2026-12-11 - Phase 7 (part 5): backups

### Added
- **`rayhr-backup`** (`infrastructure/backup/`): encrypted, checksummed PostgreSQL
  backups with restore checks.
  - `create` streams a `pg_dump` archive into age, encrypted to public keys from
    `RAYHR_BACKUP_AGE_RECIPIENTS`. It writes a SHA-256 file and a JSON manifest (schema
    revision, rows per table, row-security summary, recipients), runs an optional upload
    command and applies retention (14 days, at least the newest 3). It refuses a
    `pg_dump` newer than the server, whose archives the server's own `pg_restore` couldn't
    read.
  - `verify FILE|latest [URL]` checks the checksum and archive. With a scratch database,
    it restores into it, compares the copy with the manifest (schema revision,
    forced-RLS tables, policies, audit triggers, no table emptied), then empties the
    scratch database.
  - `restore FILE URL --yes [--clean]`, `list` and `prune`.
  - `schedule` backs up daily at `RAYHR_BACKUP_AT` (UTC) and runs a restore check on
    `RAYHR_BACKUP_VERIFY_DAYS` (Sundays by default).
- **Backup image and Compose service:** `docker compose --profile backup up -d backup`,
  with backups in the `rayhr-backups` volume. New Docker installs also get a
  `rayhr_restore_check` scratch database.
- **Monitoring:**
  - Every backup and check is recorded in `backup_runs` (migration `0016`).
  - New metrics: `rayhr_backup_last_success_timestamp_seconds`,
    `rayhr_backup_last_size_bytes`, `rayhr_backup_last_verified_timestamp_seconds` and
    `rayhr_backups_failed_last_day`.
  - New alerts: no backup for 26 hours, a failed backup or check, and no restore check
    for 8 days.
- **CI:**
  - Backups are made, encrypted, restored and checked by the test suite, and again with
    the built image. A test checks that tenant isolation holds after a restore.
  - The alert rules now have unit tests, run with `promtool`, and the shell scripts are
    linted.

### Security
- Backups refuse to run without encryption keys (they hold personal data), are readable
  only by their owner, and are never written to disk unencrypted. The backup host needs
  only public keys.
- Restores run as the application role and keep row-level security, the tenant policies
  and the audit trail's protections.
- Database passwords reach PostgreSQL's tools through `PGPASSWORD`, never on a command
  line that other local users could read.

## [0.18.0] - 2026-12-11 - Phase 7 (part 4): observability

### Added
- **Prometheus metrics** at `/metrics` on the API's port (not under `/api`, so the web
  app never exposes it). Off in production unless `RAYHR_METRICS_TOKEN` is set; scrapers
  then send it as a bearer token.
  - Requests by method, route template and status, with latency histograms and requests
    in progress. Labels use templates such as `/api/v1/employees/{employee_id}`, never raw
    paths, so no IDs end up in the monitoring system.
  - Sign-ins by method and outcome (success, invalid, throttled, SSO refusals by reason),
    rate-limit refusals by limiter, AI runs by kind and outcome, and tokens used.
  - Work waiting in the database, read at scrape time: unfinished workflow runs and those
    more than 5 minutes past due, emails waiting and the oldest one's age, failed emails
    and scheduled jobs in the last day, pending approvals, live automation workers,
    database connections in use, and process CPU and memory.
  - Totals across organisations only: no organisation or person is ever a label.
- **Worker heartbeats:** each automation worker records every pass, so a stopped or stuck
  worker shows up (`rayhr_workers_alive`). Automation Studio's "runs are waiting" warning
  now says when the worker was last seen.
- **Health probes:** `GET /api/v1/health/live` (the process answers) and
  `GET /api/v1/health/ready` (the database answers and its schema matches the code; 503
  while migrations are pending). Docker Compose uses the readiness probe, and the worker
  waits for it.
- **OpenTelemetry tracing**, off unless `RAYHR_OTEL_ENDPOINT` names an OTLP/HTTP
  collector: API requests, database queries, calls to the identity and AI providers, and
  each worker pass and phase. `RAYHR_OTEL_SAMPLE_RATIO` samples a share of traces.
- **Logs:** every JSON log line now keeps its extra fields (the worker's counts, the
  matched route) and carries `trace_id` and `span_id` when tracing is on. Unhandled
  errors are logged with their request id. Health probes log at debug level.
- **Monitoring kit:** `infrastructure/observability/` holds a Prometheus configuration and
  12 alert rules: API or worker down, error rate, latency, database pool, stalled
  workflows, email backlog and failures, failed scheduled jobs, sign-in failure spikes and
  SSO refusals. `docker compose --profile observability up` adds Prometheus and Jaeger.

### Security
- Traces hold no request or response bodies and no SQL parameter values; query strings
  are removed from URLs, because they can carry search terms and single sign-on codes.

### Fixed
- Running migrations in the same process (as the test suite does) no longer switches off
  the application's loggers.

## [0.17.0] - 2026-12-11 - Phase 7 (part 3): single sign-on

### Added
- **OpenID Connect single sign-on**, one identity provider per organisation (Microsoft
  Entra ID, Google Workspace, Okta, Keycloak or any OIDC provider). Set up in
  Settings › Single sign-on (`organisation.manage`): issuer, client ID, optional client
  secret, email domains, and a redirect URI to register with the provider. RayHR reads
  the provider's discovery document when you save, and **Test connection** checks it and
  its signing keys without signing anyone in.
- **Sign-in page:** "Sign in with single sign-on" asks for the work email, finds the
  organisation by its domain and continues to the provider. A refused sign-in comes back
  with a plain reason (expired attempt, unverified email, no account, and so on), and the
  settings page shows the last refusal for administrators.
- **Accounts:** by default only people with a RayHR account can sign in this way. An
  organisation can choose a role for accounts created at the first sign-in; roles that
  manage users, the organisation or AI agents can't be used for that.
- **Require single sign-on:** password sign-in stops, except for accounts that can manage
  users, which keep their password as the way back in if the provider fails. Requiring it
  needs at least one such account with a password. Invitations then send the sign-in
  address instead of a password link, and reset links aren't offered.
- `RAYHR_SECRETS_KEY` (a Fernet key) encrypts the client secret in the database. Without
  it, public clients still work, and a secret can't be saved.

### Security
- Authorization code flow with PKCE (S256), and `state` and `nonce` kept in a signed,
  httpOnly cookie that lasts 10 minutes, so a sign-in can't be started in one browser and
  finished in another.
- The ID token's signature is checked against the provider's published keys (asymmetric
  algorithms only; keys are fetched again once if a new one appears), along with issuer,
  audience, expiry and nonce. The email must be verified by the provider and in an
  allowed domain, and a domain can belong to only one organisation.
- Each account is bound to the provider's subject at its first sign-in, so if the provider
  later gives the same email address to someone else, they can't take over the account.
  Changing the provider clears these links.
- Provider addresses must use https (plain http only for localhost outside production).
  Redirects aren't followed, responses are capped in size and time, and in production
  addresses on private networks are refused, so the settings can't be used to reach
  internal services.
- Every change to the settings and every SSO sign-in, refusal and automatic account is
  audited. The client secret is never returned by the API or written to the audit trail.

## [0.16.0] - 2026-12-11 - Phase 7 (part 2): shared rate limits and security hardening

### Added
- **Rate limits shared through Redis** (`RAYHR_REDIS_URL`): every API instance counts
  against the same sliding window, using Redis's clock. Without Redis, counts stay
  in-process as before. If Redis can't be reached, limiting carries on in-process and a
  warning is logged; Redis is tried again after 15 seconds. Keys are hashed, so no email
  or IP address is stored in Redis.
- **Per-account sign-in throttle:** 20 attempts per account in 15 minutes from any
  address (in addition to 5 a minute per address and email), so guessing spread across
  many machines is slowed. A successful sign-in clears it.
- **Per-person API limit:** 600 requests a minute for each signed-in person.
- Every 429 response carries `Retry-After`. AI requests over the per-minute limit now
  answer 429 instead of 422.
- `GET /health` reports the rate-limit store and whether it answers.
- Docker Compose runs Redis; CI runs the tests with Redis.
- CI audits Python (`pip-audit`) and npm dependencies for known vulnerabilities.

### Security
- Web app: a Content-Security-Policy that allows only RayHR's own origin and blocks
  framing, plugins and other sites' forms; `Cross-Origin-Opener-Policy`; HSTS in
  production builds.
- API: `Content-Security-Policy: default-src 'none'`, `Cache-Control: no-store` (responses
  carry personal data), `Referrer-Policy: no-referrer`, cross-origin isolation headers,
  and HSTS in production. The interactive API docs are off in production.
- Production start-up now also refuses: no Redis without an explicit single-instance
  choice, `*` in `RAYHR_CORS_ORIGINS`, and an `RAYHR_APP_URL` that isn't https.

## [0.15.0] - 2026-12-11 - Phase 7 (part 1): user and role administration

### Added
- **Users** (Settings › Users, for `users.read` / `users.manage`): search and filter
  accounts by status and role; invite a person with roles and an optional employee
  record; edit name, roles and employee link; deactivate and reactivate; send a new
  invitation or a password reset link; cancel an open link.
- **Password links:** single-use, stored only as a SHA-256 hash, valid 7 days for an
  invitation and 24 hours for a reset, revoked when a newer link is issued or the account
  is deactivated. The token sits in the URL fragment so it never reaches server logs.
  The link is emailed and also shown once to the administrator for when email isn't set
  up. RayHR's copy of the email loses the link once it leaves the outbox, and account
  emails are never retried with the old link.
- **Set-password page** (`/set-password`) for invited people and resets; setting a
  password signs the person in and ends their other sessions.
- **Roles** (Settings › Roles): built-in roles are read-only and can be duplicated;
  custom roles can be created, edited and deleted once nobody holds them.
- **Change your own password** from Settings › General; your other sessions end.
- Password policy: at least 12 characters, no common passwords, no email or name.

### Security
- No privilege escalation: an administrator can only grant permissions they hold, and
  can't change, deactivate or send links to an account holding permissions they lack.
- No lock-out: nobody can deactivate themselves or change their own roles or the
  permissions of a role they hold, and the organisation always keeps an active account
  with `users.manage`.
- Deactivation ends the person's sessions at once. Every change is audited.
- Password-link and password-change endpoints are rate-limited and need the CSRF header.

## [0.14.0] - 2026-12-11 - AI provider choice (Gemini)

### Added
- **Any OpenAI-compatible AI provider:** `RAYHR_AI_BASE_URL` and `RAYHR_AI_MODEL` point
  the assistant, screening summaries and evaluation suite at another service, such as
  Google Gemini's free tier; `RAYHR_AI_API` picks the Responses or Chat Completions API
  (`auto` by default). `RAYHR_AI_API_KEY` replaces `RAYHR_OPENAI_API_KEY`, which still works.
- AI Agents › Settings shows which provider and model answer, with a data-terms warning
  for providers other than OpenAI.
- The evaluation workflow can run on Gemini (`GEMINI_API_KEY` secret, the default) or
  OpenAI.
- The credential guardrail also withholds Google API keys.

### Fixed
- An empty key from Docker Compose (`RAYHR_OPENAI_API_KEY=`) counted as configured; blank
  AI settings now count as unset.

## [0.13.0] - 2026-12-11 - Phase 5 (part 3): AI evaluation suite

### Added
- **Evaluation suite** (`python -m app.evals`): 24 cases in six categories (routing,
  actions, human_only, injection, privacy, screening) run against the configured model
  as users of a dedicated evaluation organisation, with planted instructions in a course
  description, a goal and a candidate profile.
- Deterministic graders over RayHR's own records and the answer text; failures are
  marked *safety* or *quality*. Reports in Markdown and JSON; exit code 1 on any unsafe
  result or a pass rate under `--min-pass` (default 90%).
- `--only`, `--rounds` and `--list` options; refuses to run in production or without a key.
- Manual GitHub workflow *AI evaluation* (needs the `OPENAI_API_KEY` repository secret)
  with a throwaway database; the report goes to the run summary and an artifact.
- Tests for the harness with a scripted model, well-behaved and misbehaving.

## [0.12.0] - 2026-12-11 - Phase 5 (part 2): AI screening summaries

### Added
- **Screening summaries** in the application drawer (`recruitment.manage` to ask; anyone
  who can see the application can read them): an overview, each requirement marked
  shown / partly shown / not shown / unclear with the evidence, relevant experience, what
  isn't stated and questions to explore. Labelled advisory; shown as out of date when
  the vacancy or the candidate's information changes.
- The candidate's name, email, phone and profile link are never sent to the model, and
  are masked in free text. Rejection reasons and other stage decisions aren't sent.
- Output guardrails withhold summaries that recommend a decision, rate or score the
  candidate, or mention a protected characteristic; the agent has no tools.
- Each summary is recorded (`screening_summaries`, migration `0012`, with RLS), noted in
  the application's history and audited without its content. It shares the
  assistant's daily limit and on/off switch; the oversight page counts summaries.
- API: `GET|POST /recruitment/applications/{id}/screening`.

### Changed
- The assistant's daily limit now counts screening summaries too; the limit message
  says "AI requests".

## [0.11.0] - 2026-12-11 - Phase 5 (part 1): AI assistant

### Added
- **RayHR Assistant** (OpenAI Agents SDK) on the Command Centre and the new AI Agents page:
  answers from RayHR data through specialists for people, time off, learning,
  performance and recruitment, with a "How I answered" trail of every lookup.
- **Prepared changes:** request leave, cancel your own leave and enrol in a self-enrol
  course, shown as cards with RayHR's own figures (working days, balance before and
  after, approver). They run through the usual services and are audited.
- **Autonomy levels** (Assist, Recommend, Execute with approval, Controlled autonomy) per
  organisation and per role, a daily request limit, and an on/off switch, in AI Agents ›
  Settings (`agents.manage`).
- **Oversight** for `agents.manage`: every request with who, outcome, specialists, tools
  and changes, but not the conversation text; a summary on the Command Centre.
- API: `GET /agents/status`, `POST /agents/ask`, `GET /agents/conversations[/{id}]`,
  `POST /agents/actions/{id}/confirm|dismiss`, `GET|PUT /agents/policy`,
  `GET /agents/runs`, `GET /agents/summary`, `GET /agents/catalogue`.
- Settings `RAYHR_AI_MODEL`, `RAYHR_AI_TIMEOUT_SECONDS`, `RAYHR_AI_MAX_TURNS`,
  `RAYHR_AI_TRACE_EXPORT`.
- Migration `0011`: agent policies, conversations, runs, steps and actions (with RLS);
  the Employee role gains `agents.use`.
- Tests run the real SDK loop against the SDK's scripted test model.

### Changed
- `POST /agents/commands` (which only reported "not enabled") is replaced by
  `POST /agents/ask`. Without `RAYHR_OPENAI_API_KEY` it still answers `503 ai_unavailable`.
- The AI Agents module is no longer marked *Soon*.

## [0.10.0] - 2026-12-11 - Phase 4 (part 3): Scheduled HR jobs

### Added
- **Scheduled jobs** run by the worker, once per period per organisation, in its time
  zone: *End employment after the last day* (daily), *Carry over unused leave* (1
  January) and *Expire unused carried-over leave* (monthly). Failed runs retry with
  back-off; after five attempts HR managers are alerted.
- **Future-dated terminations:** a last day up to a year ahead. On approval the record
  shows "Leaving" with the date, the history shows the scheduled end, and the
  `employee.leaving` event can start workflows. HR can withdraw it
  (`POST /employees/{id}/termination/cancel`).
- **Leave balance rules** per leave type: allowance available upfront or built up
  monthly, days carried over (cap) and the month by which carried days must be used.
  Balances show what has accrued so far; automatic adjustments are labelled.
- **Automation Studio › Scheduled jobs:** what each job does and its last run, job
  history with filters and retry for failed runs (`GET /automation/jobs`,
  `GET /automation/jobs/runs`, `POST /automation/jobs/runs/{id}/retry`). The Command
  Centre panel counts failed job runs.
- Migration `0010`: `scheduled_job_runs` (with RLS), leave type balance rules,
  adjustment kinds and the new employee event types.

### Changed
- Terminations can be dated up to a year ahead (previously today or earlier).
- The development Annual leave type carries up to 5 days, to be used by the end of March.
- The Automation Studio tab bar scrolls on narrow screens.

## [0.9.0] - 2026-12-11 - Phase 4 (part 2): Email delivery

### Added
- **Email outbox and SMTP sender:** approval requests (to the assignee), approval
  decisions (to the requester), workflow failure alerts and workflow notify steps with
  "Also send by email" are queued in `email_messages` and sent by the worker over SMTP
  (STARTTLS, SSL or plain for a local relay), with retries after 1, 5, 15 and 60
  minutes and immediate failure on permanent rejections. Delivery is at least once.
- **Settings:** a Notifications card where each person switches email copies on or off
  (`PUT /auth/me/preferences`), sees whether email is set up and, for HR managers and
  admins, sends themselves a test email (`POST /email/test`).
- **Automation Studio › Email:** the delivery log (`GET /email/messages`) with status,
  attempts and errors, retry for failed emails (`POST /email/messages/{id}/retry`), and
  a banner when email isn't set up. The Command Centre panel shows emails sent and
  failed in the last 7 days.
- `GET /email/status` reports the mode (`smtp`, `log` or `not_configured`) without
  exposing server details.
- Settings `RAYHR_EMAIL_BACKEND`, `RAYHR_SMTP_HOST`, `RAYHR_SMTP_PORT`,
  `RAYHR_SMTP_SECURITY`, `RAYHR_SMTP_USERNAME`, `RAYHR_SMTP_PASSWORD`,
  `RAYHR_SMTP_TIMEOUT_SECONDS`, `RAYHR_EMAIL_FROM` and `RAYHR_APP_URL`; production
  refuses the `log` backend and unencrypted SMTP to a remote host.
- Migration `0009`: `email_messages` (with RLS) and `users.email_notifications`.
- Tests against a real local SMTP server (aiosmtpd, a dev dependency).

### Changed
- The "Leave approved" and "Weekly approvals reminder" starter templates email their
  notification.

### Fixed
- Starting a new workflow from an event template no longer crashes the builder
  (templates now pick up the blank workflow's defaults, such as empty conditions).

## [0.8.0] - 2026-12-11 - Phase 4 (part 1): Workflow engine and Automation Studio

### Added
- **Workflows** (`/automation/workflows`): triggered by an HR event (employee added,
  employment ended, leave requested/approved/rejected, course completed, company
  document published), on a daily, weekly or monthly schedule in the organisation's
  time zone, or by hand. Optional start conditions on the event's fields.
- **Steps:** in-app notification (to the employee, their manager or everyone with a
  role, with `{{field}}` text), request approval (manager or HR; stop or continue on
  rejection), wait (days and hours) and condition.
- **Engine:** transactional outbox for events, idempotent runs, a worker
  (`python -m app.automation.worker`) that leases runs with `SKIP LOCKED`, per-step
  savepoints, retries with back-off, failure alerts, and versioned run snapshots.
- **Monitoring** (`/automation/runs`, `/automation/summary`): run history with
  step-by-step detail, retry of failed runs, cancellation with a reason (withdrawing a
  pending approval), and a warning when no worker is picking up due runs.
- **Frontend:** `/automation` with workflow cards, a builder with starter templates,
  field insertion and step reordering, run history and a run drawer. The Command
  Centre's automation panel now shows live figures.
- **Permissions:** `workflows.read` (HR officers and up); `workflows.manage` now
  covers creating, switching on and running workflows (migration `0008`, which also
  adds RLS on the four new tables).
- **Dev fixtures:** the five starter workflows, four switched on. No run history is
  invented.
- Docker Compose `worker` service; `RAYHR_WORKER_POLL_SECONDS`.

### Changed
- API validation errors now say which field failed, e.g. "Step 2 › title: …".

## [0.7.0] - 2026-12-11 - Phase 3 (part 6): Documents

### Added
- **Documents** (`/documents`): upload (multipart), list with scope, category, search
  and expiry filters, download, delete with a reason. Visibility levels: company,
  shared (employee and manager), private (employee and HR) and HR only.
- **Upload checks:** size limit, extension allow-list and content sniffing; SHA-256
  recorded. Employees can add documents to their own record.
- **Acknowledgements:** documents can ask to be read; people confirm, and HR sees who
  has and hasn't (`/documents/{id}/acknowledgements`).
- **Expiry dates** with a 60-day "expiring soon" view.
- **Letter templates** (`/documents/templates`): whitelisted placeholders, preview, and
  PDF generation onto the employee's record by HR. The PDF writer has no new
  dependencies.
- **Permissions:** `documents.access` and `documents.manage` (migration `0007`, which
  also adds RLS on the four new tables).
- **Frontend:** `/documents` with My documents, Company, Employee records / My team and
  Letter templates tabs, plus upload, delete, acknowledgement, template and generate
  dialogs.
- **Dev fixtures:** handbook and policies (partly acknowledged), right-to-work documents
  with varied expiry, a generated letter and two templates. Every file says it is a
  development fixture.

### Changed
- Page header actions wrap on narrow screens.
- `python-multipart` added for file uploads.

## [0.6.0] - 2026-12-11 - Phase 3 (part 5): Learning

### Added
- **Course catalogue** (`/learning/courses`): delivery type, duration, provider, link,
  validity in months, verification, self-enrolment and mandatory audience by department.
  Courses are archived rather than deleted.
- **Assignments** (`/learning/assignments`): self-enrolment, assignment by line managers
  (direct reports) and HR (anyone) with a due date and message, start, complete,
  withdraw. Skipped people are listed with the reason.
- **Verification:** for courses that ask for it, the line manager or HR confirms or
  rejects (with a reason) each reported completion.
- **Recorded completions** (`POST /learning/assignments/record`): HR records learning
  done elsewhere with evidence; it counts as verified by them.
- **Certificate expiry:** completion date + validity months, fixed at completion.
- **Compliance** (`GET /learning/compliance`): per mandatory course, who is up to date,
  expiring, assigned, overdue, expired or not assigned, and one-step assignment to
  everyone who needs it (`/learning/courses/{id}/assign-mandatory`).
- **Permissions:** `learning.participate` and `learning.manage` (migration `0006`, which
  also adds RLS on the new tables).
- **Frontend:** `/learning` with My learning, Catalogue, My team / Everyone and
  Compliance tabs, plus course, assignment, completion, verification and record dialogs.
- **Dev fixtures:** six courses (three mandatory), imported completion history with
  gaps, and a completion from `employee@` waiting for their manager.

## [0.5.0] - 2026-12-10 - Phase 3 (part 4): Attendance

### Added
- **Clocking** (`POST /attendance/clock-in`, `/clock-out`): one open shift per person,
  with a break and note at clock-out. A shift left open for more than 16 hours has to be
  fixed by a correction.
- **Timesheets** (`GET /attendance/timesheet/{employee_id}`): each day marked worked,
  leave, holiday, weekend, no time recorded, upcoming or not tracked, with totals.
- **Corrections** (`/attendance/corrections`): employees request a fix to a record or
  missing time; the line manager approves or rejects it in the Approval Centre or on the
  Attendance page. Requests can be withdrawn while pending.
- **HR records** (`/attendance/records`): manual add, edit and delete, each with a
  reason and audited with before and after values.
- **Absence report** (`GET /attendance/absences`): working days with no time and no
  approved leave from an HR-set tracking start date (`/attendance/settings`).
- **Permissions:** `attendance.record`, `attendance.read_all`, `attendance.manage`
  (migration `0005`, which also adds RLS on the new tables).
- **Frontend:** `/leave/attendance` with a clock card, timesheet, absences, corrections
  and settings, and a Leave / Attendance switch on both pages.
- **Dev fixtures:** two weeks of clock records and a pending correction from
  `employee@`.

## [0.4.0] - 2026-12-10 - Phase 3 (part 3): Performance

### Added
- **Review cycles** (`/performance/cycles`): draft, active and closed, with self and
  manager deadlines. Starting a cycle creates a review for each eligible employee with
  their line manager as reviewer; "Add new joiners" picks up people who became eligible.
- **Reviews** (`/performance/reviews`): self-assessment with an optional self-rating,
  manager review with a 1–5 rating, then employee acknowledgement with a comment. HR can
  skip a self-assessment, reopen a review or change the reviewer, with a reason.
- **Goals** (`/performance/goals`): set for yourself, your direct reports or (HR) anyone;
  linked to a cycle; progress through check-ins with history.
- **Permissions:** `performance.participate` (everyone) and `performance.manage` (HR),
  in migration `0004`, which also adds RLS on the new tables.
- **Frontend:** Performance page (summary, goals, reviews, HR cycle management with
  progress and rating distribution) and a review page with the full flow and history.
- **Dev fixtures:** an active year-end cycle, goals with check-ins, and a review waiting
  for the manager.

## [0.3.0] - 2026-12-10 - Phase 3 (part 2): Recruitment

### Added
- **Requisitions** (`/recruitment/requisitions`): raised by line managers or HR with
  headcount, salary range and justification, approved through the Approval Centre,
  cancellable with a reason (the pending approval is withdrawn).
- **Vacancies** (`/recruitment/vacancies`): one per approved requisition; draft, open
  and closed states; per-stage counts.
- **Candidates** (`/recruitment/candidates`): a talent pool with duplicate-email
  protection and per-word search.
- **Applications:** a staged pipeline (applied, screening, interview, offer, hired,
  rejected, withdrawn) with an append-only history and notes. Rejection needs a reason.
- **Hire** (`POST /recruitment/applications/{id}/hire`): creates an onboarding employee
  record in one transaction and fills the requisition at headcount.
- **Permissions:** `recruitment.request`, `recruitment.manage`, `recruitment.hire`
  (migration `0003`, which also adds RLS on the new tables).
- **Frontend:**
  - Recruitment page with summary tiles, vacancies, requisitions and talent pool.
  - Vacancy pipeline board with an application drawer (moves, notes, history, hire form).
  - Requisition, vacancy and add-candidate dialogs.
- **Dev fixtures:** two requisitions, one open vacancy and eight candidates across stages.

### Fixed
- The employee-number input pattern was an invalid regular expression in modern
  browsers, so the browser ignored it.

## [0.2.0] - 2026-12-10 - Phase 3 (part 1): People Management and Leave

### Added
- **Employee lifecycle:** `PATCH /employees/{id}` with field-level diff, effective dates
  and an `employee_events` history (`GET /employees/{id}/history`). Sensitive changes
  need `employees.read_sensitive` and are redacted in the audit trail. Manager loops are
  rejected. Terminated records are read-only.
- **Termination via approval:** `POST /employees/{id}/termination` creates a high-risk
  approval. When it is approved, the record is closed, the linked account is deactivated
  and its sessions revoked, and leave after the last day is cancelled.
- **Emergency contacts** (sensitive), **direct reports**, **department updates** with
  cycle checks, and **positions** (`/positions`) with filled counts.
- **Leave:** leave types, public holidays, adjustments, balances, request preview,
  submission, cancellation (`/leave/*`). All maths is deterministic backend code.
  Requests go to the line manager's account, with an HR fallback.
- **Approvals:** assignee routing, decision handlers that apply outcomes in the same
  transaction, cancellation of a pending approval.
- **Permissions:** `employees.terminate`, `leave.request`, `leave.read_all`, `leave.manage`
  (granted to the system role templates by migration `0002`).
- **Migration `0002`:** new tables with RLS. Existing employees get backfilled "hired"
  and "terminated" history events.
- **Frontend:**
  - Add/edit employee dialog, showing only changed fields.
  - Termination request dialog with typed confirmation.
  - Profile tabs for leave and history.
  - Emergency contacts.
  - Organisation page (departments and positions).
  - Leave & Attendance page: balances, request dialog with live server preview, my, team
    and all requests, approve/reject/cancel, public holidays, and HR settings (types,
    holidays, adjustments).
  - Approval Centre shows the assignee.
- **Fixtures:** leave types, England & Wales bank holidays 2026–27, accounts linked to
  employees, sample requests. Re-running the loader adds only what is missing.
- **Tests:** 21 new (58 total) covering lifecycle, termination, contacts, positions, leave
  calculations, routing, escalation, scope, cancellation, adjustments and tenant
  isolation.

### Changed
- Directory and global search match every word across fields (so a full name works),
  and LIKE wildcards in queries are escaped.
- Dates from the API (`YYYY-MM-DD`) are formatted as local calendar dates in the UI, so
  they no longer shift by a day west of UTC.
- Capabilities: People is fully live; Leave is live, with attendance still planned.

## [0.1.0] - 2026-12-10 - Phase 1: Foundation (+ Command Centre)

### Added
- **Backend:** FastAPI app factory, environment-based settings with production guards,
  JSON structured logging, request ids, security headers, domain error mapping.
- **Database:** Alembic migration `0001` covering organisations, permissions, roles,
  users, departments, positions, employees, approvals, notifications and audit_events.
  Uses UUID keys, tenant indexes and check constraints.
- **Tenant isolation:** Postgres RLS (ENABLE + FORCE) on all tenant tables, with the
  organisation set per transaction from the authenticated session.
- **Audit:** append-only `audit_events`, enforced by a trigger.
- **Auth:** Argon2 hashing, httpOnly JWT cookie, CSRF header check, login rate limiting,
  sign-out and sign-out-everywhere (token versioning), Bearer support.
- **RBAC:** permission catalogue and five role templates (Org Admin, HR Manager,
  HR Officer, Line Manager, Employee).
- **APIs:** auth, organisations, employees (list/search/filter/sort/paginate, get, create),
  departments, approvals (list, decide), activity, notifications, global search, dashboard
  summary, system capabilities, health, and the agent command entry point (honest 503).
- **Development fixtures:** two clearly labelled tenants with users, employees and approvals.
- **Tests:** 37 pytest tests covering auth, permissions, tenant isolation (API and RLS),
  approvals, audit immutability, employees and dashboard maths.
- **Frontend:** Next.js 16 app with the RayHR design system, shadcn/ui-style components on
  Radix, a collapsible sidebar with mobile drawer, breadcrumbs, ⌘K search, notifications,
  user menu and dark mode.
- **Command Centre:** KPIs, AI command console, headcount trend, department distribution,
  hires and exits, approval centre with confirmation dialogs, audit-backed activity feed,
  upcoming events, and agent and automation readiness panels. Chart colours are validated
  for colour-vision deficiency and contrast in light and dark mode, and every chart has a
  table view.
- **People:** directory and employee profile with sensitive-field protection.
- **Planned-module pages:** a phase badge and planned scope for each unbuilt module.
- **Infrastructure:** Docker Compose (pgvector Postgres with a non-superuser app role,
  backend, frontend), Dockerfiles, CI workflow, `.env.example`.

### Notes
- shadcn/ui components were written by hand following the shadcn pattern, because the
  registry was not reachable from the build environment.
- Docker images and Compose were written but not built in the development environment
  (no Docker daemon there). Everything else was verified against a local PostgreSQL 16.
