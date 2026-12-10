# Roadmap

| Phase | Scope | Status |
|---|---|---|
| 1 Foundation | Monorepo, backend, frontend, Postgres, auth, RBAC, tenant isolation, app shell, navigation | ✅ Done |
| 2 Command Centre | Overview KPIs, approval centre, activity feed, AI command interface, workforce charts | ✅ Done on live data. Agent and automation panels show "not enabled" until Phases 4–5 |
| 3 Core HR | Employee CRUD and lifecycle, positions UI, recruitment, leave & attendance, performance, learning, documents | ⏳ Directory and profile done; editing and other modules next |
| 4 Automation | Workflow models and engine, triggers, approval steps, notifications (email), retries, monitoring, Automation Studio | Planned |
| 5 Agentic AI | OpenAI Agents SDK orchestrator, specialist agents, controlled tools, guardrails, autonomy levels, run history, evals | Planned |
| 6 Knowledge & intelligence | Document ingestion, pgvector RAG with citations, policy retrieval, deeper analytics, traceable insights | Planned |
| 7 Production readiness | Security hardening, user/role admin, OIDC SSO, Redis rate limiting, observability, backups, deployment | Planned |

## Suggested next steps (Phase 3)
1. Employee create/edit forms with audited field-level change history (`employee_changes`) and
   approval routing for sensitive fields.
2. Department and position management UI.
3. Leave module: `LeaveType`, `LeaveBalance` and `LeaveRequest` with a deterministic accrual
   engine and approval routing.
4. Recruitment: requisition → approval → vacancy → candidate pipeline.
