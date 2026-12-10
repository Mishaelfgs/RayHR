# Changelog

All notable changes to RayHR. Dates are ISO-8601.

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
